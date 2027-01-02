#!/usr/bin/env python3
"""Make sure every search campaign ends with a retrospective, in any agent harness.

Standard library only, so any harness (or a person) can run it with python3.

    campaign_review.py start <id>     mark a campaign as owing a review
    campaign_review.py close <id>     record that the run ended, print the reviewer brief
    campaign_review.py brief <id>     print the reviewer brief again
    campaign_review.py audit <id>     check the summary against the campaign folder and the board
    campaign_review.py check [<id>]   fail if a finished campaign has no valid RETRO.md

Only campaigns marked by ``start`` are tracked; older campaigns are left alone.
This script judges the shape of a retrospective, never whether it is right.

``close`` and ``audit`` also check the close-out itself (issues #10055 and
#10057). They refuse a summary that cites artifacts the folder does not hold or
a progress log with nothing in it, whose counts do not add up, whose status and
budget disagree, or that names a board snapshot other than the one the run read.
These are facts a script can check. Whether the numbers are right is still the
reviewer's call.
"""

import argparse
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
DEFAULT_ROOT = SKILL_DIR.parents[2]
MARKER = "review.json"
RETRO = "RETRO.md"
SUMMARY = "summary.json"
MANIFEST = "manifest.json"
ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{1,63}")
END_STATUSES = ("completed", "paused", "abandoned", "failed")
MAX_SUGGESTIONS = 3
REVIEWERS = ("fresh-session", "same-session")
FIELDS = ("Evidence", "Expected effect", "Done when", "Already tracked")
# section title -> the bodies allowed instead of suggestions
SUGGESTION_SECTIONS = {
    "Suggestions: qldpc-challenge": ("None.",),
    "Suggestions: code-calculus": ("None.", "Not applicable."),
}


class ReviewError(Exception):
    """A request this script refuses, with the reason as its message."""


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def campaigns_dir(root):
    return Path(root) / "research" / "campaigns"


def campaign_dir(root, campaign_id):
    if not ID_PATTERN.fullmatch(campaign_id):
        raise ReviewError(f"{campaign_id!r} is not a campaign id: use lowercase letters, digits and hyphens")
    return campaigns_dir(root) / campaign_id


def read_marker(home):
    path = home / MARKER
    try:
        marker = json.loads(path.read_text(encoding="utf-8"))
        marker["started"], marker["ended"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ReviewError(f"{path}: unreadable marker ({e!r}); was the campaign started with `start`?") from None
    return marker


def write_marker(home, marker):
    (home / MARKER).write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")


def retro_problems(text):
    """Return what is wrong with a RETRO.md, as a list of sentences (empty when valid)."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    problems = []
    reviewer = re.search(r"^Reviewer:[ \t]*(\S+)[ \t]*$", text, flags=re.M)
    if not reviewer or reviewer.group(1) not in REVIEWERS:
        problems.append(f"needs a line 'Reviewer: {' | '.join(REVIEWERS)}' naming one of the two")
    parts = re.split(r"^## +(.+?)[ \t]*$", text, flags=re.M)
    sections = {title: body.strip() for title, body in zip(parts[1::2], parts[2::2])}
    if not sections.get("What happened"):
        problems.append("needs a non-empty section '## What happened'")
    for title, empty_bodies in SUGGESTION_SECTIONS.items():
        body = sections.get(title)
        if body is None:
            problems.append(f"needs a section '## {title}'")
            continue
        if body in empty_bodies:
            continue
        chunks = re.split(r"^### +(.+?)[ \t]*$", body, flags=re.M)
        names, bodies = chunks[1::2], chunks[2::2]
        if not names or chunks[0].strip():
            allowed = " or ".join(repr(b) for b in empty_bodies)
            problems.append(f"'{title}' must be {allowed}, or only '### <title>' suggestions")
            continue
        if len(names) > MAX_SUGGESTIONS:
            problems.append(f"'{title}' has {len(names)} suggestions; the limit is {MAX_SUGGESTIONS}")
        for name, suggestion in zip(names, bodies):
            for field in FIELDS:
                found = re.search(rf"^- {field}:(.*(?:\n[ \t]+.*)*)", suggestion, flags=re.M)
                if not found or not found.group(1).strip():
                    problems.append(f"suggestion '{name}' needs a filled '- {field}:' line")
    return problems


def state(home):
    """Return (state, problems): 'running', 'owed' or 'reviewed'."""
    marker = read_marker(home)
    retro = home / RETRO
    if retro.is_file():
        problems = retro_problems(retro.read_text(encoding="utf-8"))
        if marker.get("closeout_audit") and marker.get("end_status") != "failed":
            problems += [f"close-out: {p}" for p in audit(home.parents[2], home.name)]
        return ("owed", problems) if problems else ("reviewed", [])
    summary = home / SUMMARY
    started = datetime.datetime.fromisoformat(marker["started"]).timestamp()
    # A summary written since the start means the run ended, whether or not
    # anyone ran `close`. One second of slack covers coarse file timestamps.
    ended = marker["ended"] or (summary.is_file() and summary.stat().st_mtime >= started - 1)
    return ("owed", [f"no {RETRO}"]) if ended else ("running", [])


def tracked(root):
    return sorted(p.parent for p in campaigns_dir(root).glob(f"*/{MARKER}"))


def owed(root, *, besides=None):
    out = []
    for home in tracked(root):
        if home.name != besides:
            status, problems = state(home)
            if status == "owed":
                out.append((home.name, problems))
    return out


def start(root, campaign_id, *, allow_owed=None):
    home = campaign_dir(root, campaign_id)
    waiting = owed(root, besides=campaign_id)
    if waiting and not allow_owed:
        names = ", ".join(name for name, _ in waiting)
        raise ReviewError(
            f"review still owed for: {names}. Run `brief <id>` and write the review, or pass --allow-owed '<reason>'"
        )
    home.mkdir(parents=True, exist_ok=True)
    now = _now()
    retro = home / RETRO
    if retro.exists():
        retro.rename(home / f"RETRO-{now.strftime('%Y%m%dT%H%M%S%fZ')}.md")
    marker = {
        "campaign_id": campaign_id,
        "started": now.isoformat(),
        "ended": None,
        "end_status": None,
        # `check` runs the close-out audit only on campaigns started with it,
        # so the ones reviewed before it existed are not failed after the fact
        "closeout_audit": True,
    }
    if waiting:
        marker["started_while_owed"] = {"campaigns": [n for n, _ in waiting], "reason": allow_owed}
    write_marker(home, marker)
    return home


def close(root, campaign_id, *, status="completed"):
    home = campaign_dir(root, campaign_id)
    marker = read_marker(home)
    if status != "failed":
        path = home / SUMMARY
        try:
            summary = json.loads(path.read_text(encoding="utf-8"))
            found = summary["campaign_id"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise ReviewError(
                f"{path}: no usable summary ({e!r}). Write it with research/kit/campaign.py "
                "write_summary, or close with --status failed if the run broke"
            ) from None
        if found != campaign_id:
            raise ReviewError(f"{path}: campaign_id is {found!r}, not {campaign_id!r}")
        problems = audit(root, campaign_id, status=status)
        if problems:
            raise ReviewError(
                "the close-out does not check out; fix the summary or the folder, then close again:\n"
                + "\n".join(f"  - {p}" for p in problems)
            )
    marker.update(ended=_now().isoformat(), end_status=status)
    write_marker(home, marker)
    return home


# -- close-out audit (issues #10055, #10057) -----------------------------------

# A file name a report cites as an artifact: a relative path ending in one of
# the extensions campaign output comes in. A path right after "/" or "]" is the
# tail of an external citation ("github.com/a7b/yarn @ 82fb695, .../Hx.npy") and
# is not matched; one whose first segment is a host name is skipped below.
ARTIFACT = re.compile(
    r"(?<![\w/.\]\-])((?:[\w.-]+/)*[\w-][\w.-]*\.(?:jsonl|json|log|py|sh|md|csv|tsv|txt|npz|npy))(?![\w/])"
)
# Board entries come and go (a refuted entry is removed), so a report may name
# one that is no longer there; check_prose.py owns those references.
NOT_ARTIFACTS = ("codes/",)
# "board snapshot 7a82ef8fe", "board commit: `7a82ef8fe...`", "board_commit=7a82ef8fe";
# a run of digits alone (a date) is not a commit
BOARD_CLAIM = re.compile(
    r"\bboard[ _-](?:snapshot|commit)\b[^0-9a-f\n]{0,12}?\b((?=[0-9]*[a-f])[0-9a-f]{7,40})\b",
    flags=re.I,
)


def _git_out(root, *args):
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    except OSError:
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _texts(value):
    """Every string inside a JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _texts(v)
    elif isinstance(value, list):
        for v in value:
            yield from _texts(v)


def _report_texts(home, root, summary):
    """Collect the summary's prose: its report (inline, or the file it names), negatives and errors."""
    texts = []
    report = summary.get("report")
    if isinstance(report, str):
        texts.append(report)
        name = report.strip()
        # a report is inline prose or the path of a file holding it
        if name and len(name) < 256 and not any(c.isspace() for c in name):
            for path in (home / name, Path(root) / name):
                if path.is_file():
                    texts.append(path.read_text(encoding="utf-8", errors="replace"))
                    break
    texts += list(_texts(summary.get("negative_results") or []))
    texts += list(_texts(summary.get("errors") or []))
    texts += list(_texts((summary.get("stopped_by") or {}).get("detail") or ""))
    return texts


def _artifact_exists(name, home, root):
    if (home / name).exists() or (Path(root) / name).exists():
        return True
    # a bare or partial path, resolved anywhere under the campaign folder
    if any(p.as_posix().endswith("/" + name) for p in home.rglob(Path(name).name)):
        return True
    # a bare tool name ("leader_audit.py") the repository tracks somewhere
    return "/" not in name and bool(_git_out(root, "ls-files", "--", f"*/{name}", name))


def missing_artifacts(home, root, texts):
    """Return the file names the prose cites that neither the folder nor the repository holds."""
    missing = []
    for text in texts:
        for name in ARTIFACT.findall(text):
            first = name.split("/", 1)[0]
            if "/" in name and "." in first and not first.startswith("."):
                continue  # github.com/..., an external citation
            if name.startswith(NOT_ARTIFACTS) or name in missing:
                continue
            if not _artifact_exists(name, home, root):
                missing.append(name)
    return missing


def _empty(value):
    if isinstance(value, dict):
        return all(_empty(v) for v in value.values())
    if isinstance(value, list):
        return all(_empty(v) for v in value)
    return value is None or value == ""


def hollow_logs(home):
    """Return the .jsonl logs in the folder that hold no record with a value in it."""
    out = []
    for path in sorted(home.rglob("*.jsonl")):
        lines = [x for x in path.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
        try:
            hollow = all(_empty(json.loads(x)) for x in lines)
        except ValueError:
            hollow = False  # malformed is not empty; the reviewer reads it
        if hollow:
            out.append(path.relative_to(home).as_posix())
    return out


def count_problems(summary):
    """Where the summary's own counts disagree with its rows, or its status with its stop."""
    problems = []
    survivors = summary.get("survivors") or []
    experiments = summary.get("experiments") or []
    frontier = sum(1 for r in survivors if r.get("advanced_frontier"))
    for field, want in (
        ("frontier_advances", frontier),
        ("non_frontier_survivors", len(survivors) - frontier),
        ("aborted_experiments", sum(1 for e in experiments if e.get("aborted"))),
    ):
        if field in summary and summary[field] != want:
            problems.append(f"{field} is {summary[field]}, but the rows count {want}")
    counts = (summary.get("discovery") or {}).get("counts") or {}
    funnel = [(f, counts[f]) for f in ("screened", "gate_passed", "board_advancing") if f in counts]
    if "new_slugs" in counts:
        funnel.append(("new_slugs", len(counts["new_slugs"])))
    for (a, x), (b, y) in zip(funnel, funnel[1:]):
        if y > x:
            problems.append(f"discovery counts {b} ({y}) exceeds {a} ({x})")
    if survivors and counts.get("board_advancing", 0) > frontier:
        problems.append(
            f"discovery counts board_advancing {counts['board_advancing']}, but only {frontier} "
            "survivor row(s) advanced the frontier"
        )
    status = summary.get("status")
    stopped = (summary.get("stopped_by") or {}).get("type")
    if status == "completed" and not stopped:
        problems.append(
            "status is 'completed' but stopped_by names no stopping condition (the ledger says it was still running)"
        )
    consumed = (summary.get("budget") or {}).get("consumed") or {}
    ran = [e for e in experiments if not e.get("aborted")]
    if ran and not consumed:
        problems.append(f"{len(ran)} experiment(s) ran but budget.consumed is empty")
    if survivors and not experiments:
        problems.append(
            f"{len(survivors)} survivor(s) but no experiment rows: the phases that found them are not in the "
            "ledger or its budget"
        )
    return problems


def _recorded_board(home, summary):
    for doc in (summary, _load_json(home / MANIFEST) or {}):
        tree = ((doc.get("snapshot") or {}).get("board") or {}).get("codes_tree")
        if tree:
            return tree
    return None


def _load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def board_claims(root, campaign_id, home, summary):
    """Every board commit the campaign asserts: (where, commit)."""
    claims = []
    board_commit = (summary.get("discovery") or {}).get("board_commit")
    if board_commit:
        claims.append(("summary.json discovery.board_commit", board_commit))
    for text in _report_texts(home, root, summary):
        claims += [("the summary's report", c) for c in BOARD_CLAIM.findall(text)]
    # the notes and fieldnotes filed from the campaign name it
    for folder in ("notes", "fieldnotes"):
        for path in sorted((Path(root) / folder).glob("*.md")):
            text = path.read_text(encoding="utf-8", errors="replace")
            if campaign_id in text:
                claims += [(f"{folder}/{path.name}", c) for c in BOARD_CLAIM.findall(text)]
    return list(dict.fromkeys(claims))


def board_problems(root, campaign_id, home, summary, *, require=False):
    """Board snapshots the campaign asserts that are not the board its run read (issue #10055)."""
    tree = _recorded_board(home, summary)
    claims = board_claims(root, campaign_id, home, summary)
    if not tree:
        if require or claims:
            return [
                "the summary records no board tree (snapshot.board.codes_tree): write it with a "
                "research/kit/campaign.py Ledger, which records the board the run reads"
            ]
        return []
    problems = []
    for where, commit in claims:
        claimed = _git_out(root, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}:codes")
        if claimed is None:
            problems.append(f"{where} names board {commit[:12]}, which this checkout cannot resolve (fetch it)")
        elif claimed != tree:
            problems.append(
                f"{where} names board {commit[:12]} (codes/ tree {claimed[:12]}), but the run read codes/ tree "
                f"{tree[:12]}"
            )
    return problems


def audit(root, campaign_id, *, status=None):
    """Return what is wrong with a campaign's close-out, as sentences (empty when it checks out)."""
    home = campaign_dir(root, campaign_id)
    summary = _load_json(home / SUMMARY)
    if not isinstance(summary, dict):
        return [f"no readable {SUMMARY}"]
    problems = []
    if status and summary.get("status") != status:
        problems.append(f"the campaign is closed as {status!r}, but {SUMMARY} says status {summary.get('status')!r}")
    problems += count_problems(summary)
    problems += [
        f"the summary cites {name}, which is not in the campaign folder or the repository"
        for name in missing_artifacts(home, root, _report_texts(home, root, summary))
    ]
    problems += [f"{name} holds no record with a value in it" for name in hollow_logs(home)]
    problems += board_problems(root, campaign_id, home, summary, require=True)
    return problems


def brief(root, campaign_id, *, calculus_root=None):
    home = campaign_dir(root, campaign_id)
    marker = read_marker(home)
    root = Path(root).resolve()
    files = sorted(
        p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file() and "__pycache__" not in p.parts
    )
    calculus = (
        f"A code-calculus checkout is at: {Path(calculus_root).resolve()}"
        if calculus_root
        else "No code-calculus checkout was given."
    )
    return "\n".join(
        [
            (SKILL_DIR / "REVIEW.md").read_text(encoding="utf-8").rstrip(),
            "",
            "## This campaign",
            "",
            f"- id: {campaign_id}",
            f"- repository root: {root}",
            f"- folder: {home.resolve()}",
            f"- review tracking started: {marker['started']}",
            f"- closed: {marker['ended'] or 'not recorded'} (status: {marker['end_status'] or 'not recorded'})",
            f"- {calculus}",
            f"- write the review to: {(home / RETRO).resolve()}",
            "- check the format with: "
            + shlex.join(["python3", str(SKILL_DIR / "campaign_review.py"), "--root", str(root), "check", campaign_id]),
            "- files in the folder:",
            *[f"  - {name}" for name in files],
            "",
        ]
    )


def run_reviewer(command, text, root):
    """Run a command-line agent on the brief: on stdin, or as a file named by {prompt_file}."""
    argv = shlex.split(command)
    if not argv:
        raise ReviewError("--reviewer-cmd is empty")
    with tempfile.TemporaryDirectory() as tmp:
        prompt = Path(tmp) / "brief.md"
        prompt.write_text(text, encoding="utf-8")
        uses_file = any("{prompt_file}" in a for a in argv)
        argv = [a.replace("{prompt_file}", str(prompt)) for a in argv]
        try:
            done = subprocess.run(argv, cwd=root, input=None if uses_file else text, text=True, check=False)
        except OSError as e:
            raise ReviewError(f"could not run the reviewer: {e}") from None
    if done.returncode:
        raise ReviewError(f"the reviewer exited with status {done.returncode}")


def check(root, campaign_id=None):
    """Print each tracked campaign's state; return 1 if a review is owed."""
    homes = [campaign_dir(root, campaign_id)] if campaign_id else tracked(root)
    failed = False
    for home in homes:
        status, problems = state(home)
        failed = failed or status == "owed"
        print(f"{home.name}: {status}")
        for problem in problems:
            print(f"  - {problem}")
    if not homes:
        print("no campaigns are tracked")
    return 1 if failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=DEFAULT_ROOT, help="repository root (default: the one holding this skill)")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("start")
    p.add_argument("id")
    p.add_argument("--allow-owed", metavar="REASON", help="start although another campaign is unreviewed")
    p = sub.add_parser("close")
    p.add_argument("id")
    p.add_argument("--status", choices=END_STATUSES, default="completed")
    p.add_argument("--reviewer-cmd", help="command-line agent to run on the brief, e.g. for unattended runs")
    p.add_argument("--calculus-root", default=os.environ.get("CODE_CALCULUS_ROOT"))
    p = sub.add_parser("brief")
    p.add_argument("id")
    p.add_argument("--calculus-root", default=os.environ.get("CODE_CALCULUS_ROOT"))
    p = sub.add_parser("audit")
    p.add_argument("id")
    p = sub.add_parser("check")
    p.add_argument("id", nargs="?")
    args = ap.parse_args(argv)
    try:
        if args.command == "start":
            home = start(args.root, args.id, allow_owed=args.allow_owed)
            print(f"started: {home}")
        elif args.command == "close":
            close(args.root, args.id, status=args.status)
            text = brief(args.root, args.id, calculus_root=args.calculus_root)
            if not args.reviewer_cmd:
                print(text)
                return 0
            run_reviewer(args.reviewer_cmd, text, args.root)
            return check(args.root, args.id)
        elif args.command == "audit":
            problems = audit(args.root, args.id)
            for problem in problems:
                print(f"- {problem}")
            print(f"{args.id}: {'close-out does not check out' if problems else 'close-out checks out'}")
            return 1 if problems else 0
        elif args.command == "brief":
            print(brief(args.root, args.id, calculus_root=args.calculus_root))
        else:
            return check(args.root, args.id)
    except ReviewError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
