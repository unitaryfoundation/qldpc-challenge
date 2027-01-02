"""Say what a weekly proof replay covered, and since when the rest is waiting.

`replay_proofs.py` runs in shards, and each shard only knows its own part.
This script lists the sides that need a replay on its own, from certs/, and
holds the shards' reports against that list: a side that no shard reported,
that two reported, or that was replayed against another formula is not
covered. Only the outcome `verified` counts.

    # last job of proof-replay.yml: one coverage file; exit 1 unless complete
    python verify/replay_coverage.py merge --reports DIR --out coverage.json

    # proof-replay-report.yml: the text of the tracking issue
    python verify/replay_coverage.py report --coverage DIR --run-id N --out body.md

`report` reads one coverage file per past run, named <run id>.json, and gives
each uncovered side the date it was last verified with the same formula.
"""

import argparse
import collections
import datetime
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

VERIFIED = "verified"
# The outcomes that speak against a certificate, as in replay_proofs.py.
# Everything else that is not `verified` means that the run gave no answer.
CONTRADICTED = ("hash_mismatch", "satisfiable", "proof_rejected")
CROWDED = 0.7  # share of its budget a shard may use before the run warns
MAX_ROWS = 60  # per list in the issue, which GitHub caps at 65,536 characters


def merge(expected, shards, commit):
    """Give each expected side one outcome.

    ``expected`` maps (slug, side) to the formula hash in the tree, and
    ``shards`` are the documents ``replay_proofs.py --report`` wrote.
    """
    seen = collections.defaultdict(list)
    for doc in shards:
        for unit in doc["units"]:
            seen[unit["slug"], unit["side"]].append((doc, unit))
    units = []
    for (slug, side), sha in sorted(expected.items()):
        found = seen.pop((slug, side), [])
        against = [u for _, u in found if u["outcome"] in CONTRADICTED]
        if against:
            unit = dict(against[0])
        elif not found:
            unit = {"outcome": "not_reported", "detail": "no shard reported this side"}
        elif len(found) > 1:
            unit = {"outcome": "not_reported", "detail": f"{len(found)} shards reported this side"}
        elif found[0][0].get("commit") != commit or found[0][1].get("cnf_sha256") != sha:
            unit = {"outcome": "not_reported", "detail": "the report is for another commit or formula"}
        else:
            unit = dict(found[0][1])
        units.append(unit | {"slug": slug, "side": side, "cnf_sha256": sha})
    # A shard that reports a side the tree does not have ran on something else.
    for (slug, side), found in sorted(seen.items()):
        units.append(
            dict(found[0][1]) | {"outcome": "not_reported", "detail": "not a side of this commit's certificates"}
        )
    return units


def split(units):
    """Return the contradicted sides and the ones without an answer."""
    against = [u for u in units if u["outcome"] in CONTRADICTED]
    return against, [u for u in units if u["outcome"] != VERIFIED and u["outcome"] not in CONTRADICTED]


def name(unit):
    """Name a side the way the replay takes it."""
    return f"`{unit['slug']}` {unit['side']}"


def summary(units, shards, budget_minutes):
    """Markdown for the run's summary page."""
    against, open_ = split(units)
    lines = [
        f"{len(units) - len(against) - len(open_)} of {len(units)} sides verified, "
        f"{len(against)} contradicted, {len(open_)} without an answer.",
        "",
    ]
    lines += [f"- {name(u)}: `{u['outcome']}` {u.get('detail', '')}".rstrip() for u in against + open_[:MAX_ROWS]]
    if len(open_) > MAX_ROWS:
        lines.append(f"- and {len(open_) - MAX_ROWS} more, all in the coverage file")
    minutes = {d.get("shard"): sum(u.get("secs") or 0 for u in d["units"]) / 60 for d in shards}
    if minutes:
        shard = max(minutes, key=minutes.get)
        total = sum(minutes.values()) / 60
        lines += [
            "",
            f"{total:.1f} runner-hours of replay; the longest shard ({shard}) took "
            f"{minutes[shard]:.0f} of its {budget_minutes:g} minutes.",
        ]
    return "\n".join(lines) + "\n"


def last_verified(history):
    """Map (slug, side, formula hash) to the date of its newest verified replay."""
    out = {}
    for doc in history:
        for u in doc["units"]:
            if u["outcome"] == VERIFIED:
                key = (u["slug"], u["side"], u["cnf_sha256"])
                out[key] = max(out.get(key, ""), doc["date"])
    return out


def issue_body(history, current, run_url, conclusion):
    """Text of the tracking issue, or None when the run verified every side.

    ``history`` holds every coverage document at hand, ``current`` the one of
    the run being reported, or None when that run left none.
    """
    if current is not None and conclusion == "success" and not any(split(current["units"])):
        return None
    lines = [
        "The weekly run of `proof-replay.yml` solves and checks every `proof_log` certificate again. "
        f"The latest run did not verify them all: {run_url} (ended in `{conclusion}`).",
        "",
    ]
    shown = current
    if shown is None:
        lines += ["**That run left no coverage file, so it shows nothing about any certificate.**", ""]
        shown = max(history, key=lambda d: d["date"], default=None)
        if shown is None:
            return "\n".join(lines + ["No earlier run left one either.", ""])
        lines += [f"The lists below are from the run of {shown['date']}.", ""]
    dates = last_verified(history)
    first = min(d["date"] for d in history)

    def rows(units):
        when = {id(u): dates.get((u["slug"], u["side"], u["cnf_sha256"]), "") for u in units}
        ordered = sorted(units, key=lambda u: (when[id(u)], u["slug"], u["side"]))
        out = ["| Side | Outcome | Last verified |", "|---|---|---|"]
        for u in ordered[:MAX_ROWS]:
            out.append(f"| {name(u)} | `{u['outcome']}` | {when[id(u)] or f'in no run since {first}'} |")
        if len(units) > MAX_ROWS:
            out.append(f"\nand {len(units) - MAX_ROWS} more, all verified as recently as the last one shown or later.")
        return [*out, ""]

    against, open_ = split(shown["units"])
    if against:
        lines += [f"## Contradicted: {len(against)}", "", "These replays speak against the certificate.", ""]
        lines += rows(against)
    if open_:
        lines += [
            f"## No answer: {len(open_)}",
            "",
            "The run neither confirmed nor contradicted these. The one waiting longest comes first.",
            "",
        ]
        lines += rows(open_)
    if not against and not open_:
        lines += ["Every side was verified in the run the lists come from; a job failed for another reason.", ""]
    lines += [
        "To replay one entry: `python verify/replay_proofs.py <slug>`. A run of `proof-replay` started by hand on "
        "`main` replays all of them. This issue is updated after each such run and closed by one that verifies "
        "every side.",
        "",
    ]
    return "\n".join(lines)


def _load(paths):
    docs = {}
    for path in sorted(paths):
        with open(path, encoding="utf-8") as f:
            docs[os.path.splitext(os.path.basename(path))[0]] = json.load(f)
    return docs


def main(argv=None):
    """Run one of the two commands."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("merge", help="hold the shards' reports against the certificates in the tree")
    m.add_argument("--reports", required=True, help="directory with one JSON report per shard")
    m.add_argument("--out", required=True, help="write the coverage file here")
    m.add_argument("--commit", default=os.environ.get("GITHUB_SHA"), help="the commit the shards ran on")
    m.add_argument("--budget-minutes", type=float, default=330, help="each shard's replay budget")
    r = sub.add_parser("report", help="write the tracking issue's text; nothing when all is verified")
    r.add_argument("--coverage", required=True, help="directory with one <run id>.json per past run")
    r.add_argument("--run-id", required=True)
    r.add_argument("--run-url", required=True)
    r.add_argument("--conclusion", required=True)
    r.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "report":
        docs = _load(glob.glob(os.path.join(a.coverage, "*.json")))
        body = issue_body(list(docs.values()), docs.get(a.run_id), a.run_url, a.conclusion)
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(body or "")
        return 0

    from replay_proofs import _hashes, replayable, sides_of

    certs = replayable()
    expected = {(slug, side): _hashes(certs[slug])[side] for slug, side in sides_of(certs)}
    shards = list(_load(glob.glob(os.path.join(a.reports, "**", "*.json"), recursive=True)).values())
    units = merge(expected, shards, a.commit)
    today = datetime.datetime.now(datetime.UTC).date().isoformat()
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"commit": a.commit, "date": today, "units": units}, f, indent=1, sort_keys=True)
        f.write("\n")
    print(summary(units, shards, a.budget_minutes))
    longest = max((sum(u.get("secs") or 0 for u in d["units"]) / 60 for d in shards), default=0)
    if longest > CROWDED * a.budget_minutes:
        # On stderr: stdout is the summary page. Actions reads commands from both.
        print(
            f"::warning title=proof replay is running out of room::the longest shard took {longest:.0f} of "
            f"{a.budget_minutes:g} minutes; raise SHARDS in proof-replay.yml",
            file=sys.stderr,
        )
    return 1 if any(split(units)) or not units else 0


if __name__ == "__main__":
    raise SystemExit(main())
