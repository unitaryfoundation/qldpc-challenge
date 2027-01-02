#!/usr/bin/env python3
"""Report what a distance correction reopens on the board.

A board entry blocks every candidate it dominates on (n, k, d, w) in its track
cell. When its claimed distance is lowered, or the entry is removed, some of
those candidates stop being dominated. This script names them. It lists:

* the staged candidates that a retired claim dominated and that no entry on the
  current board dominates;
* the board entries that are back on their cell's frontier for the same reason;
* the (n, k, d) points each retired claim closed that are open again.

    # corrections landed since a date or a commit (default: the last 7 days)
    uv run python research/audits/reopened.py --since 2026-12-20

    # what lowering an entry's distance would reopen, before filing it
    uv run python research/audits/reopened.py --what-if 144-12-12:10

    # an entry that used to claim a higher distance
    uv run python research/audits/reopened.py --was 664-83-50:71

The board is read from a git ref (``--board``, default ``upstream/main``, then
``origin/main``), not from the working tree. The script never fetches, so run
``git fetch`` first; the commit it used is printed.

Dominance is ``research/kit/frontier.novelty``, which mirrors the gate's rule.
The report is triage and no verdict: a candidate's distance is its own claim,
and only an exact copy of a board entry's checks is recognized as one. Run
``research/kit/coordination.py gate`` on a candidate before submitting it. An
open point says that nothing on the board rules it out, not that a code exists.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, os.path.join(ROOT, "research", "kit"))

import board_index  # noqa: E402
import bounds  # noqa: E402
import frontier  # noqa: E402
import qldpc_verify as qv  # noqa: E402

STAGING = os.path.join(ROOT, "research", "candidates")
SIDE_FILES = (".verdict.json", ".preflight.json", ".recipe.json")
CACHE_VERSION = 2
USABLE = ("passed", "ungated")


# --- the rule -------------------------------------------------------------


def covers(a, b):
    """Return True when ``a`` is in ``b``'s cell and no worse than it on any axis."""
    return a["n"] <= b["n"] and a["k"] >= b["k"] and a["d"] >= b["d"] and a["w"] <= b["w"] and frontier.in_cell(b, a)


def same_code(a, b):
    """Return True when two rows carry the same checks, so one is a revision or a copy of the other."""
    return a.get("checks") is not None and a.get("checks") == b.get("checks")


def loosened(retired, board):
    """Return the distinct retired rows that blocked something the board does not.

    A retired row that a current entry covers blocks nothing extra: dominance
    and cell nesting are both transitive, so that entry dominates whatever the
    row dominated. Rows that differ only in their checks are kept apart, since
    a code is never blocked by its own old claim.
    """
    out, seen = [], set()
    for r in retired:
        key = tuple(r.get(f) for f in ("n", "k", "d", "w", "code_type", "weight_class", "locality_class", "checks"))
        if key not in seen and not any(covers(b, r) for b in board):
            seen.add(key)
            out.append(r)
    return out


def reopened(rows, retired, board):
    """Return ``[(row, blockers, ties)]`` for the rows a retired claim dominated and no current entry does."""
    out = []
    for row in rows:
        blockers = [r for r in retired if covers(r, row) and not same_code(r, row) and frontier.dominators(row, [r])]
        if not blockers:
            continue
        now = frontier.novelty(row, board)
        if now["board_advancing"]:
            out.append((row, blockers, now["ties"]))
    return out


def open_points(row, board, n_max):
    """Return, per distance, the points ``row`` closed at its own weight that no current entry covers.

    ``{d: {"count", "k_min", "n_max"}}``: at the row's n, every k from ``k_min``
    to the row's k is open; at the row's k, every n from the row's n to
    ``n_max``. ``count`` is over all (n, k) with n up to the cap and only sizes
    the board accepts (``qldpc_verify.admissible``). Distances with nothing
    open are left out.
    """
    rivals = [b for b in board if b["w"] <= row["w"] and b["n"] <= max(n_max, row["n"]) and frontier.in_cell(row, b)]
    rivals.sort(key=lambda b: b["d"])
    out = {}
    best = {}  # n -> largest k covered from that n on, by the rivals of distance d or more
    for d in range(row["d"], 0, -1):
        while rivals and rivals[-1]["d"] >= d:
            b = rivals.pop()
            n = max(b["n"], row["n"])
            best[n] = max(best.get(n, 0), b["k"])
        covered, count, k_min, last_n = 0, 0, None, None
        for n in range(row["n"], max(n_max, row["n"]) + 1):
            if not qv.admissible(n, row["w"], d):
                break
            covered = max(covered, best.get(n, 0))
            if covered >= row["k"]:
                break
            count += row["k"] - covered
            last_n = n
            if k_min is None:
                k_min = covered + 1
        if count:
            out[d] = {"count": count, "k_min": k_min, "n_max": last_n}
    return out


# --- git ------------------------------------------------------------------


def git(*args):
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, check=True).stdout


def resolves(ref):
    cmd = ["git", "-C", ROOT, "rev-parse", "--verify", "--quiet", ref + "^{commit}"]
    return subprocess.run(cmd, capture_output=True, check=False).returncode == 0


def default_board():
    for ref in ("upstream/main", "origin/main"):
        if resolves(ref):
            return ref
    return "HEAD"


class Rows:
    """Summary rows of code blobs, cached on disk by blob id."""

    def __init__(self):
        base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
        self.path = os.path.join(base, "qldpc", "reopened", "rows.json")
        self.version = [CACHE_VERSION, board_index.VERSION]
        self.rows, self.skipped = {}, []
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if data["version"] == self.version:
                self.rows = data["rows"]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def load(self, blobs):
        """Return the rows of ``[(slug, oid)]``; unreadable entries are recorded in ``skipped``."""
        todo = sorted({oid for _, oid in blobs if oid not in self.rows})
        if todo:
            proc = subprocess.Popen(
                ["git", "-C", ROOT, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
            )
            for oid in todo:
                proc.stdin.write(f"{oid}\n".encode())
                proc.stdin.flush()
                header = proc.stdout.readline().split()
                if len(header) != 3:
                    continue
                raw = proc.stdout.read(int(header[2]) + 1)
                try:
                    self.rows[oid] = summarize(json.loads(raw))
                except Exception:  # noqa: BLE001 - reported by the caller, not fatal
                    continue
            proc.stdin.close()
            proc.wait()
            self.save()
        out = []
        for slug, oid in blobs:
            if oid in self.rows:
                out.append({**self.rows[oid], "slug": slug})
            else:
                self.skipped.append(slug)
        return out

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": self.version, "rows": self.rows}, f, separators=(",", ":"))
        os.replace(tmp, self.path)


def slim(row):
    return {f: row[f] for f in ("n", "k", "d", "w", "code_type", "weight_class", "locality_class")}


def summarize(doc):
    """Return a code document's row, with a digest of its checks that ignores their order."""
    sides = {side: sorted(json.dumps(c) for c in checks) for side, checks in doc["checks"].items()}
    digest = hashlib.sha256(json.dumps(sides, sort_keys=True).encode()).hexdigest()[:16]
    return {**slim(board_index.summarize("", doc)), "checks": digest}


def slug_of(path):
    return os.path.basename(path)[: -len(".json")]


def board_blobs(ref):
    out = []
    for line in git("ls-tree", "-r", ref, "--", "codes/").splitlines():
        meta, path = line.split("\t")
        if path.endswith(".json"):
            out.append((slug_of(path), meta.split()[2]))
    return out


def replaced_blobs(since, ref):
    """Return ``[(slug, oid)]`` for every entry version edited, renamed or removed since ``since``.

    Renames are read as a removal and an addition, which is all the rule needs.
    ``since`` is a commit when it resolves to one, and a date otherwise.
    """
    if re.fullmatch(r"\d{4}-\d\d-\d\d", since):
        since += " 00:00"  # git reads a bare date as that day at the current time of day
    span = [f"{since}..{ref}"] if resolves(since) else [f"--since={since}", ref]
    log = git("log", "--first-parent", "-m", "--raw", "--no-abbrev", "--no-renames", "--format=", *span, "--", "codes/")
    out = []
    for line in log.splitlines():
        meta, path = line.split("\t")
        _, _, old, _, status = meta.split()
        if status in ("M", "D") and path.endswith(".json"):
            out.append((slug_of(path), old))
    return out


# --- candidates -----------------------------------------------------------


def candidate_paths(root):
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != "rejected" and not d.startswith("."))  # dot folders are caches
        for name in sorted(names):
            if name.endswith(".json") and not name.endswith(SIDE_FILES):
                yield os.path.join(base, name)


def gate_status(path):
    """Return ``passed``, ``refused`` or ``ungated`` from the verdict beside a candidate."""
    try:
        with open(path[: -len(".json")] + ".verdict.json", encoding="utf-8") as f:
            verdict = json.load(f)
    except (OSError, ValueError):
        return "ungated"
    return "passed" if verdict.get("submittable", verdict.get("passed")) else "refused"


def load_candidates(roots, retired):
    """Return ``(rows, read)``: the staged codes some retired row could have dominated.

    The class and weight of a code take a pass over its checks, so a file is
    summarized only once its n, k and d fall under some retired row.
    """
    rows, read = [], 0
    for path in (p for root in roots for p in candidate_paths(root)):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
            doc["checks"]
        except (OSError, ValueError, KeyError, TypeError):
            continue  # a recipe, certificate or log, not a code
        read += 1
        if not any(r["n"] <= n and r["k"] >= k and r["d"] >= d for r in retired):
            continue
        row = summarize(doc)
        rows.append({**row, "slug": slug_of(path), "path": path, "gate": gate_status(path)})
    return rows, read


# --- report ---------------------------------------------------------------


def label(row):
    return f"[[{row['n']},{row['k']},{row['d']}]] w={row['w']}"


def cell(row):
    kind = "" if row["code_type"] == "CSS" else f"{row['code_type']} / "
    return f"{kind}{row['weight_class']}/{row['locality_class']}"


def build(retired, board, candidates, n_max):
    """Return the report as plain data."""
    loose = loosened(retired, board)
    regions = []
    for r in loose:
        points = open_points(r, board, n_max)
        regions.append({**r, "open": points, "open_total": sum(p["count"] for p in points.values())})
    regions.sort(key=lambda r: -r["open_total"])
    on_board = {b["checks"]: b["slug"] for b in board if b.get("checks")}
    groups = {}
    for row, blockers, ties in reopened(candidates, loose, board):
        key = tuple(row[f] for f in ("n", "k", "d", "w", "code_type", "locality_class"))
        g = groups.setdefault(
            key,
            {
                **slim(row),
                "bound": bounds.screen(row["n"], row["k"], row["d"], row["code_type"])["status"],
                "blocked_by": [frontier.describe(b) for b in blockers],
                "ties": ties,
                "files": [],
            },
        )
        gate = "on the board" if row.get("checks") in on_board else row["gate"]
        g["files"].append({"path": row["path"], "gate": gate})
    back = [
        {**row, "blocked_by": [frontier.describe(b) for b in blockers]}
        for row, blockers, _ in reopened(board, loose, board)
    ]
    return {"retired": regions, "candidates": sorted(groups.values(), key=lambda g: (g["n"], -g["k"])), "back": back}


def show(report, top):
    print(f"\nRetired claims that no current entry covers: {len(report['retired'])}")
    for r in report["retired"][:top]:
        ds = sorted(r["open"])
        print(f"  {label(r)} {r['slug']} ({cell(r)}): {r['open_total']} open points, d {ds[0]}..{ds[-1]}")
        for d in sorted({ds[0], ds[-1]}):
            p = r["open"][d]
            print(f"      d={d}: k {p['k_min']}..{r['k']} at n={r['n']}; n {r['n']}..{p['n_max']} at k={r['k']}")
    more(report["retired"], top)

    usable = [g for g in report["candidates"] if not g["ties"] and any(f["gate"] in USABLE for f in g["files"])]
    print(f"\nStaged candidates reopened: {len(usable)} distinct parameter sets")
    for g in usable[:top]:
        files = [f for f in g["files"] if f["gate"] in USABLE]
        files.sort(key=lambda f: f["gate"] != "passed")
        notes = [files[0]["gate"]]
        if g["bound"] not in ("ok", None):
            notes.append(f"distance bound {g['bound']}")
        print(f"  {label(g)} ({cell(g)}; {', '.join(notes)}), was blocked by {g['blocked_by'][0]}")
        extra = f"  (+{len(files) - 1} more)" if len(files) > 1 else ""
        print(f"      {os.path.relpath(files[0]['path'], ROOT)}{extra}")
    more(usable, top)
    refused = len(report["candidates"]) - len(usable)
    if refused:
        print(
            f"  left out: {refused} already on the board, tied with an entry (CI refuses a tie), or refused by the gate"
        )

    print(f"\nBoard entries back on their cell's frontier: {len(report['back'])}")
    for r in report["back"][:top]:
        print(f"  {label(r)} {r['slug']} ({cell(r)}), was blocked by {r['blocked_by'][0]}")
    more(report["back"], top)


def more(items, top):
    if len(items) > top:
        print(f"  ... and {len(items) - top} more (--top, or --json-out for all)")


def parse_pair(text):
    slug, sep, d = text.rpartition(":")
    if not sep or not d.isdigit() or int(d) < 1:
        raise argparse.ArgumentTypeError(f"expected SLUG:D with D a positive integer, got {text!r}")
    return slug, int(d)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--since", default="7 days ago", help="commit or date to read corrections from")
    mode.add_argument("--what-if", type=parse_pair, action="append", metavar="SLUG:D", help="lower SLUG to D")
    mode.add_argument("--was", type=parse_pair, action="append", metavar="SLUG:D", help="SLUG once claimed D")
    ap.add_argument("--board", default=None, help="git ref of the board (default: upstream/main, then origin/main)")
    ap.add_argument(
        "--candidates", action="append", metavar="DIR", help="staging root, repeatable (default: research/candidates)"
    )
    ap.add_argument("--n-max", type=int, default=1000, help="largest n counted in the open points")
    ap.add_argument("--top", type=int, default=15, help="rows printed per section")
    ap.add_argument("--json-out", help="write the full report here")
    args = ap.parse_args(argv)

    ref = args.board or default_board()
    if not resolves(ref):
        ap.error(f"--board {ref} is not a commit in this clone")
    commit = git("log", "-1", "--format=%h, %cs", ref).strip()
    rows = Rows()
    board = rows.load(board_blobs(ref))
    print(f"board: {ref} ({commit}), {len(board)} entries")

    pairs = args.what_if or args.was
    if pairs:
        by_slug = {b["slug"]: b for b in board}
        retired = []
        for slug, d in pairs:
            row = by_slug.get(slug)
            if row is None:
                ap.error(f"no entry {slug} on {ref}")
            if args.what_if and d >= row["d"]:
                ap.error(f"{slug} claims d = {row['d']}; --what-if takes a lower one")
            if args.was and d <= row["d"]:
                ap.error(f"{slug} claims d = {row['d']}; --was takes a higher one")
            if args.what_if:
                retired.append(dict(row))
                row["d"] = d
            else:
                retired.append({**row, "d": d})
    else:
        retired = rows.load(replaced_blobs(args.since, ref))
        print(f"since {args.since}: {len(retired)} entry versions edited, renamed or removed")
    if rows.skipped:
        print(f"skipped {len(rows.skipped)} unreadable entries: {', '.join(rows.skipped[:5])}")

    loose = loosened(retired, board)
    candidates, read = load_candidates(args.candidates or [STAGING], loose) if loose else ([], 0)
    if loose:
        print(f"staged codes read: {read}")
    report = build(retired, board, candidates, args.n_max)
    show(report, args.top)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump({"schema": "qldpc-reopened/1", "board": commit, **report}, f, indent=1)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
