#!/usr/bin/env python3
"""Turn an audited run and its findings into a report, and update the findings ledger.

    report.py --run ID --findings findings.json --reviewer fresh-context|self

findings.json is a list (possibly empty) of objects:

    {"key": "stable-kebab-case-id", "title": "...",
     "category": "docs|tooling|compute|correctness|process",
     "evidence": [3, 4], "problem": "...", "fix": "...",
     "paths": ["research/kit/x.py"], "saving_seconds": 120}

List them in order of impact on the task. `evidence` lists event numbers from
the run; `saving_seconds` is optional.

    report.py --ledger    print the findings merged across runs
"""

import argparse
import json
import os
import sys

from run import die, events, load_run, repo_root, runs_dir, write_json

CATEGORIES = ("docs", "tooling", "compute", "correctness", "process")
REQUIRED = ("key", "title", "category", "evidence", "problem", "fix")


def is_critical(path):
    """Ask the repository's own classifier; None when it cannot be loaded."""
    sys.path.insert(0, os.path.join(repo_root(), "verify"))
    try:
        from check_submission_scope import is_critical as critical
    except Exception:
        return None
    return critical(path)


def tier(paths):
    verdicts = [is_critical(p) for p in paths]
    if any(v is True for v in verdicts):
        return "Tier 1, needs a maintainer"
    if not paths or any(v is None for v in verdicts):
        return "tier unknown"
    return "Tier 0"


def load_findings(path):
    """Read the findings file: a JSON list, or an empty file, which means no findings (issue #7720)."""
    try:
        with open(path) as f:
            text = f.read()
    except OSError as e:
        die(f"cannot read findings file {path}: {e.strerror}")
    if not text.strip():
        return []
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        die(f"{path} is not JSON ({e.msg} at line {e.lineno}); it must hold a JSON list of findings, [] for none")


def validate(findings, known):
    if not isinstance(findings, list):
        die("findings must be a JSON list")
    seen = set()
    for i, item in enumerate(findings, 1):
        missing = [k for k in REQUIRED if not item.get(k)]
        if missing:
            die(f"finding {i} is missing {missing}")
        if item["category"] not in CATEGORIES:
            die(f"finding {i}: category must be one of {CATEGORIES}")
        unknown = [e for e in item["evidence"] if e not in known]
        if unknown:
            die(f"finding {i} cites events that do not exist: {unknown}")
        if item["key"] in seen:
            die(f"finding key {item['key']!r} appears twice")
        seen.add(item["key"])


def load_ledger():
    path = os.path.join(runs_dir(), "ledger.json")
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


def duration(seconds):
    if seconds < 90:
        return f"{seconds:.0f} s"
    return f"{seconds / 60:.1f} min"


def one_line(text, limit=100):
    text = " ".join(str(text).split()).replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def print_ledger():
    ledger = load_ledger()
    if not ledger:
        print("The ledger is empty.")
        return
    for key, item in sorted(ledger.items(), key=lambda kv: (-len(kv[1]["runs"]), kv[0])):
        print(f"{len(item['runs'])} run(s)  {key}  [{item['category']}, {item['tier']}]  {item['title']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run")
    parser.add_argument("--findings")
    parser.add_argument("--reviewer", choices=("fresh-context", "self"))
    parser.add_argument("--ledger", action="store_true")
    args = parser.parse_args()
    if args.ledger:
        print_ledger()
        return
    if not (args.run and args.findings and args.reviewer):
        parser.error("--run, --findings and --reviewer are required")

    run, meta = load_run(args.run)
    log = events(run)
    outcome_path = os.path.join(run, "outcome.json")
    if not os.path.exists(outcome_path):
        die("no outcome yet: run `run.py check` first")
    with open(outcome_path) as f:
        outcome = json.load(f)
    findings = load_findings(args.findings)
    validate(findings, {e["id"] for e in log})

    ledger = load_ledger()
    # Re-reporting a run replaces its earlier contribution.
    for key in list(ledger):
        if args.run in ledger[key]["runs"]:
            ledger[key]["runs"].remove(args.run)
            if not ledger[key]["runs"]:
                del ledger[key]
    for item in findings:
        entry = ledger.setdefault(item["key"], {"runs": []})
        entry.update(title=item["title"], category=item["category"], fix=item["fix"])
        entry["tier"] = tier(item.get("paths") or [])
        entry["runs"].append(args.run)

    work = [e for e in log if e["type"] == "command" and e["label"] != "check"]
    failed = [e for e in work if e["exit"] != 0]
    repeats = len(work) - len({e["command"] for e in work})
    reads = [e for e in log if e["type"] == "read" and not e.get("missing")]
    wall = outcome["t"] - meta["started"]
    checking = sum(e["seconds"] for e in log if e["type"] == "command" and e["label"] == "check")
    commands = sum(e["seconds"] for e in work)
    other = max(0.0, wall - commands - checking)

    lines = [
        f"# Pipeline audit {meta['id']}",
        "",
        f"- Task: {meta['task']}",
        f"- Outcome: **{outcome['status']}**. {outcome['detail']}",
        f"- Agent: {meta['agent']}; model: {meta['model']}; review: {args.reviewer}",
        f"- Repository: {meta['commit'][:9]} ({meta['commit_date']}); accelerator {meta['accelerator']}",
        "",
        "## Measurements",
        "",
        "| measure | value |",
        "|---|---|",
        f"| wall time, start to outcome | {duration(wall)} (budget {meta['budget_minutes']:g} min) |",
        f"| checkout setup, before the clock | {duration(meta['setup_seconds'])} |",
        f"| in logged commands | {duration(commands)} |",
        f"| in outcome checks | {duration(checking)} |",
        f"| outside logged commands (agent time and unlogged work) | {duration(other)} |",
        f"| logged commands / failed / exact repeats | {len(work)} / {len(failed)} / {repeats} |",
        f"| documentation read, as logged | {len(reads)} file(s), {sum(e['lines'] for e in reads)} lines |",
        "",
        "Only work routed through the audit scripts is counted.",
    ]
    by_label = {}
    for e in work:
        by_label[e["label"]] = by_label.get(e["label"], 0) + e["seconds"]
    if by_label:
        lines += ["", "| step | command time |", "|---|---|"]
        lines += [f"| {k} | {duration(v)} |" for k, v in sorted(by_label.items(), key=lambda kv: -kv[1])]
    slow = sorted(work, key=lambda e: -e["seconds"])[:5]
    if slow:
        lines += ["", "## Slowest commands", "", "| # | time | exit | command |", "|---|---|---|---|"]
        lines += [f"| {e['id']} | {duration(e['seconds'])} | {e['exit']} | {one_line(e['command'])} |" for e in slow]

    lines += ["", "## Suggested improvements", ""]
    if not findings:
        lines.append("None recorded.")
    # Stable sort: within the same run count, the reviewer's order stands.
    ranked = sorted(findings, key=lambda f: -len(ledger[f["key"]]["runs"]))
    for n, item in enumerate(ranked, 1):
        entry = ledger[item["key"]]
        saving = item.get("saving_seconds")
        lines += [
            f"### {n}. {item['title']}",
            "",
            f"{item['category']}; {entry['tier']}; seen in {len(entry['runs'])} run(s)"
            + (f"; estimated saving {duration(saving)} (an estimate)" if saving else "")
            + f"; evidence: events {', '.join(map(str, item['evidence']))}",
            "",
            f"Problem: {item['problem']}",
            "",
            f"Proposed change: {item['fix']}",
            "",
        ]

    report = os.path.join(run, "report.md")
    with open(report, "w") as f:
        f.write("\n".join(lines).rstrip() + "\n")
    write_json(os.path.join(run, "findings.json"), findings)
    write_json(os.path.join(runs_dir(), "ledger.json"), ledger)
    print(report)


if __name__ == "__main__":
    main()
