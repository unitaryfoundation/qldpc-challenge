"""Index, dedup, and prune the staging root ``research/candidates/`` (issue #7552).

    uv run --extra research python research/kit/staging.py index [--root DIR] [--codes DIR] [--json FILE] \
        [--no-digests] [--no-board]
    uv run --extra research python research/kit/staging.py dedup [--root DIR] [--apply]
    uv run --extra research python research/kit/staging.py prune [--root DIR] [--apply]

The staging root is gitignored working output, and every session makes a
shelf of its own under it (``coordination.staging_dir``), so after a few
months it holds a hundred directories named by hand, tens of thousands of
candidate files, and nothing that says which campaign made which, which were
gated, which landed on the board, and which are the same code staged twice.
This module reads that back without a database: each shelf's ``run.json``
marker (written by ``staging_dir``, stamped with the campaign id when a
``campaign.Ledger`` journals into it), the candidate files under it (named
``<n>-<k>-<d>*.json`` and holding ``checks``), and the ``.verdict.json``
sidecars the gate leaves beside them.

``index`` is read-only. ``dedup`` removes a candidate file only when another
file holds byte-for-byte the same verdict-relevant content
(``coordination.content_digest``: the same code, the same claim, the same
witnesses), keeping the copy that has a verdict, and takes its sidecars with
it. ``prune`` removes a shelf only when it holds nothing but its marker. Both
are dry runs unless ``--apply`` is given, and both append what they removed
to ``<root>/.staging-actions.jsonl``. Nothing else is ever deleted: a staged
candidate carries a witness, and a witness is the most expensive thing a
session produces.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import coordination  # noqa: E402

CODES = os.path.join(_ROOT, "codes")
ACTIONS_LOG = ".staging-actions.jsonl"
CANDIDATE_RE = re.compile(r"^\d+-\d+-\d+(?:[-_.][\w.-]*)?\.json$")
SIDECAR_SUFFIXES = (".verdict.json", ".recipe.json", ".preflight.json")
SKIP_DIRS = ("__pycache__", "rejected")


# -- what counts as a candidate ---------------------------------------------


def is_candidate_name(name):
    """Return True when ``name`` is shaped like a staged candidate file.

    ``25-11-3.json``, ``25-11-3-7f3a9c.json`` (a ``unique_path`` suffix) and
    ``25-11-3.b.json`` qualify; the gate's and the kit's sidecars
    (``.verdict.json``, ``.recipe.json``, ``.preflight.json``) do not, nor
    does anything not named by its parameters. A date-named report such as
    ``2026-11-05-run.json`` passes this filter and is dropped by
    :func:`read_candidate` for lacking ``checks``.
    """
    return bool(CANDIDATE_RE.match(name)) and not name.endswith(SIDECAR_SUFFIXES)


def sidecars(path):
    """Return the sidecar files that exist beside the candidate at ``path``."""
    stem = path[:-5] if path.endswith(".json") else path
    out = []
    for suffix in SIDECAR_SUFFIXES:
        for p in (stem + suffix, path + suffix):
            if os.path.isfile(p) and p not in out:
                out.append(p)
    return out


def matrix_key(doc):
    """Return a digest of the check matrices alone: the code, not the claim.

    Two files with one key hold the same stabilizers in some row order; they
    may differ in the claimed distance, the witnesses, or the packaging. The
    stabilizer form hashes each generator's X and Z supports; the CSS form
    hashes the X rows and the Z rows. None when the document has no checks.
    """
    checks = doc.get("checks")
    if not isinstance(checks, dict):
        return None
    n = doc.get("n")
    if doc.get("code_type") == "stabilizer":
        rows = checks.get("S") or []
        gens = []
        for r in rows:
            if isinstance(r, dict):
                gens.append((tuple(sorted(r.get("X") or ())), tuple(sorted(r.get("Z") or ()))))
            else:
                gens.append((tuple(sorted(r)), ()))
        body = ("stabilizer", n, tuple(sorted(gens)))
    else:
        rows_x = checks.get("X") or checks.get("Hx") or []
        rows_z = checks.get("Z") or checks.get("Hz") or []
        body = (
            "CSS",
            n,
            tuple(sorted(tuple(sorted(r)) for r in rows_x)),
            tuple(sorted(tuple(sorted(r)) for r in rows_z)),
        )
    return hashlib.sha1(repr(body).encode("utf-8")).hexdigest()


def read_candidate(path, *, digests=True):
    """Return the index row of the candidate file at ``path``, or None when it is not one."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return {"path": path, "unreadable": True}
    if not isinstance(doc, dict) or "checks" not in doc or "n" not in doc:
        return None
    dist = doc.get("distance")
    d = dist.get("d") if isinstance(dist, dict) else dist
    row = {
        "path": path,
        "n": doc.get("n"),
        "k": doc.get("k"),
        "d": d,
        "code_type": doc.get("code_type", "CSS"),
        "family": doc.get("family"),
        "size": os.path.getsize(path),
        "mtime": os.path.getmtime(path),
        "key": matrix_key(doc),
        "digest": coordination.content_digest(doc) if digests else None,
        "sidecars": sidecars(path),
    }
    row["verdict"] = read_verdict(row["sidecars"])
    row["recipe"] = any(p.endswith(".recipe.json") for p in row["sidecars"])
    return row


def read_verdict(paths):
    """Return the gate's reading from a ``.verdict.json`` among ``paths``, or None."""
    for p in paths:
        if not p.endswith(".verdict.json"):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                v = json.load(f)
        except (OSError, ValueError):
            return {"path": p, "unreadable": True}
        nov = (v.get("gates") or {}).get("novelty") or {}
        return {
            "path": p,
            "passed": bool(v.get("passed")),
            "board_advancing": bool(nov.get("board_advancing")),
            "dominated_by": len(nov.get("dominated_by") or []),
            "recorded": v.get("recorded"),
            "submittable": v.get("submittable"),
        }
    return None


# -- one shelf -----------------------------------------------------------------


def _walk(shelf):
    for dirpath, dirnames, filenames in os.walk(shelf):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS)
        for name in sorted(filenames):
            yield dirpath, name


def campaign_of(shelf, marker):
    """Return the campaign id a shelf served: its marker's, else the first its ledger journals name."""
    if marker and marker.get("campaign_id"):
        return marker["campaign_id"]
    for dirpath, name in _walk(shelf):
        if not (name.endswith(".jsonl") and "ledger" in name):
            continue
        try:
            with open(os.path.join(dirpath, name), encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        cid = json.loads(line).get("campaign_id")
                        if cid:
                            return cid
                        break
        except (OSError, ValueError):
            continue
    return None


FLAT = "(root)"


def scan_shelf(shelf, *, digests=True, recursive=True):
    """Return the index row of one shelf: its marker, candidates, verdicts, size, and flags.

    With ``recursive`` off only the files directly in ``shelf`` are read: that
    is how the candidates left at the staging root itself by the flat layout
    that predates per-run shelves are indexed, as the pseudo-shelf ``(root)``.
    """
    flat = not recursive
    marker = None if flat else coordination.read_run(shelf)
    rows, unreadable, rejected = [], 0, 0
    size, newest, files = 0, 0.0, 0
    for dirpath, dirnames, filenames in os.walk(shelf):
        if flat:
            dirnames[:] = []
        elif os.path.basename(dirpath) == "rejected":
            rejected += sum(1 for f in filenames if is_candidate_name(f))
            dirnames[:] = []
            continue
        else:
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "__pycache__"]
        for name in filenames:
            p = os.path.join(dirpath, name)
            try:
                st = os.stat(p)
            except OSError:
                continue
            files += 1
            size += st.st_size
            newest = max(newest, st.st_mtime)
            if is_candidate_name(name):
                row = read_candidate(p, digests=digests)
                if row is None:
                    continue
                if row.get("unreadable"):
                    unreadable += 1
                    continue
                base = shelf if flat else os.path.dirname(shelf)
                row["path"] = os.path.relpath(p, base)
                row["sidecars"] = [os.path.relpath(s, base) for s in row["sidecars"]]
                rows.append(row)
    verdicts = [r["verdict"] for r in rows if r.get("verdict") and not r["verdict"].get("unreadable")]
    rec = {
        "run_id": FLAT if flat else os.path.basename(shelf),
        "marker": marker,
        "campaign_id": None if flat else campaign_of(shelf, marker),
        "created_at": (marker or {}).get("created_at"),
        "git_head": (marker or {}).get("git_head"),
        "candidates": len(rows),
        "gated": len(verdicts),
        "passed": sum(1 for v in verdicts if v["passed"]),
        "board_advancing": sum(1 for v in verdicts if v["passed"] and v["board_advancing"]),
        "recipes": sum(1 for r in rows if r["recipe"]),
        "rejected": rejected,
        "unreadable": unreadable,
        "files": files,
        "size_bytes": size,
        "newest": datetime.fromtimestamp(newest, timezone.utc).isoformat(timespec="seconds") if newest else None,
        "rows": rows,
    }
    flags = []
    if flat:
        flags.append("flat")
    elif marker is None:
        flags.append("unregistered")
    if not rows and rejected == 0:
        flags.append("empty" if (flat or is_marker_only(shelf)) else "no-candidates")
    if rec["campaign_id"] is None and rows:
        flags.append("no-campaign")
    if unreadable:
        flags.append("unreadable")
    rec["flags"] = flags
    return rec


def is_marker_only(shelf):
    """Return True when the shelf holds nothing but its ``run.json`` marker and filesystem noise."""
    for dirpath, _dirnames, filenames in os.walk(shelf):
        for name in filenames:
            if name == coordination.RUN_MARKER and dirpath == shelf:
                continue
            if name in (".DS_Store",) or name.endswith((".pyc", ".tmp")):
                continue
            return False
    return True


# -- the root --------------------------------------------------------------------


def shelves(root):
    """Return the shelf directories of the staging root: its visible top-level directories."""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [
        os.path.join(root, n)
        for n in names
        if not n.startswith(".") and n not in SKIP_DIRS and os.path.isdir(os.path.join(root, n))
    ]


def board_keys(codes_dir=CODES):
    """Return ``{matrix_key: slug}`` over the board, so a staged code already filed is named."""
    out = {}
    try:
        names = sorted(os.listdir(codes_dir))
    except OSError:
        return out
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(codes_dir, name), encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        key = matrix_key(doc) if isinstance(doc, dict) else None
        if key:
            out.setdefault(key, name[:-5])
    return out


def choose_keeper(rows):
    """Return the row to keep among byte-identical duplicates: the gated one, else the oldest.

    A passed verdict beats a failed one, any verdict beats none, and among
    equals the earliest file is the original. The path breaks the last tie.
    """

    def rank(r):
        v = r.get("verdict") or {}
        return (
            0 if v.get("passed") else 1 if v and not v.get("unreadable") else 2,
            0 if r.get("recipe") else 1,
            r.get("mtime") or 0,
            r["path"],
        )

    return min(rows, key=rank)


def index(root=None, *, codes_dir=CODES, digests=True, board=True):
    """Return the index of the staging root: one record per shelf, plus the cross-shelf readings."""
    root = os.path.abspath(root or coordination.CANDIDATES)
    runs = [scan_shelf(s, digests=digests) for s in shelves(root)]
    if os.path.isdir(root) and any(is_candidate_name(n) for n in os.listdir(root)):
        runs.append(scan_shelf(root, digests=digests, recursive=False))
    keys = board_keys(codes_dir) if board else {}
    by_digest, by_key = {}, {}
    for rec in runs:
        rec["on_board"] = 0
        for row in rec["rows"]:
            slug = keys.get(row["key"]) if row["key"] else None
            row["on_board"] = slug
            if slug:
                rec["on_board"] += 1
            if row.get("digest"):
                by_digest.setdefault(row["digest"], []).append(row)
            if row.get("key"):
                by_key.setdefault(row["key"], []).append(row)
    duplicates = []
    for digest, rows in sorted(by_digest.items()):
        if len(rows) < 2:
            continue
        keep = choose_keeper(rows)
        duplicates.append(
            {
                "digest": digest,
                "n": keep["n"],
                "k": keep["k"],
                "d": keep["d"],
                "keep": keep["path"],
                "remove": sorted(r["path"] for r in rows if r is not keep),
                "remove_sidecars": sorted(s for r in rows if r is not keep for s in r["sidecars"]),
            }
        )
    dup_paths = {p for g in duplicates for p in g["remove"]}
    for rec in runs:
        rec["duplicate_files"] = sum(1 for r in rec["rows"] if r["path"] in dup_paths)
    variants = []
    for key, rows in sorted(by_key.items()):
        digests_here = {r.get("digest") for r in rows if r.get("digest")}
        if len(digests_here) < 2:
            continue
        variants.append(
            {
                "key": key,
                "n": rows[0]["n"],
                "files": sorted(r["path"] for r in rows),
                "claims": sorted({(r["k"], r["d"]) for r in rows}),
            }
        )
    stray = (
        sorted(
            n
            for n in os.listdir(root)
            if not n.startswith(".")
            and os.path.isfile(os.path.join(root, n))
            and not is_candidate_name(n)
            and not n.endswith(SIDECAR_SUFFIXES)
        )
        if os.path.isdir(root)
        else []
    )
    totals = {
        "shelves": len(runs),
        "candidates": sum(r["candidates"] for r in runs),
        "gated": sum(r["gated"] for r in runs),
        "passed": sum(r["passed"] for r in runs),
        "board_advancing": sum(r["board_advancing"] for r in runs),
        "on_board": sum(r["on_board"] for r in runs),
        "duplicate_files": len(dup_paths),
        "variant_groups": len(variants),
        "marker_only_shelves": sum(1 for s in shelves(root) if is_marker_only(s)),
        "flat_candidates": sum(r["candidates"] for r in runs if r["run_id"] == FLAT),
        "unregistered": sum(1 for r in runs if "unregistered" in r["flags"]),
        "size_bytes": sum(r["size_bytes"] for r in runs),
    }
    return {
        "version": 1,
        "root": root,
        "codes_dir": os.path.abspath(codes_dir) if board else None,
        "scanned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "runs": runs,
        "duplicates": duplicates,
        "variants": variants,
        "stray_files": stray,
        "totals": totals,
    }


# -- the two cleanups ------------------------------------------------------------


def _log_actions(root, actions):
    if not actions:
        return
    with open(os.path.join(root, ACTIONS_LOG), "a", encoding="utf-8") as f:
        for a in actions:
            f.write(json.dumps(a, sort_keys=True) + "\n")


def dedup(rec, *, apply=False):
    """Remove the byte-identical copies ``index`` found, keeping each group's keeper; dry run unless ``apply``.

    Returns the actions, one per removed file (sidecars included), each with
    the keeper it defers to. A copy is removed only when the keeper still
    exists at that moment, so a run against a stale index removes nothing it
    cannot point at.
    """
    root = rec["root"]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    actions = []
    for g in rec["duplicates"]:
        keep = os.path.join(root, g["keep"])
        if not os.path.isfile(keep):
            continue
        for rel in list(g["remove"]) + list(g["remove_sidecars"]):
            p = os.path.join(root, rel)
            if not os.path.isfile(p):
                continue
            act = {
                "action": "dedup",
                "removed": rel,
                "kept": g["keep"],
                "digest": g["digest"],
                "at": now,
                "applied": apply,
            }
            if apply:
                os.remove(p)
            actions.append(act)
    if apply:
        _log_actions(root, actions)
    return actions


def prune(root=None, *, apply=False):
    """Remove the shelves that hold nothing but their marker; dry run unless ``apply``."""
    root = os.path.abspath(root or coordination.CANDIDATES)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    actions = []
    for shelf in shelves(root):
        if not is_marker_only(shelf):
            continue
        marker = coordination.read_run(shelf)
        act = {
            "action": "prune",
            "removed": os.path.basename(shelf),
            "created_at": (marker or {}).get("created_at"),
            "campaign_id": (marker or {}).get("campaign_id"),
            "at": now,
            "applied": apply,
        }
        if apply:
            shutil.rmtree(shelf)
        actions.append(act)
    if apply:
        _log_actions(root, actions)
    return actions


# -- the table -------------------------------------------------------------------


def _human(nbytes):
    for unit in ("B", "K", "M", "G"):
        if nbytes < 1024 or unit == "G":
            return f"{nbytes:.0f}{unit}" if unit == "B" else f"{nbytes:.1f}{unit}"
        nbytes /= 1024
    return f"{nbytes:.1f}G"


def format_table(rec):
    """Return the index as a text table, one shelf per line, totals last."""
    head = ("run", "campaign", "created", "cands", "gated", "passed", "adv", "board", "dups", "size", "flags")
    lines = []
    for r in rec["runs"]:
        lines.append(
            (
                r["run_id"],
                r["campaign_id"] or "-",
                (r["created_at"] or "-")[:10],
                str(r["candidates"]),
                str(r["gated"]),
                str(r["passed"]),
                str(r["board_advancing"]),
                str(r["on_board"]),
                str(r["duplicate_files"]),
                _human(r["size_bytes"]),
                ",".join(r["flags"]) or "-",
            )
        )
    widths = [max(len(h), *(len(line[i]) for line in lines)) if lines else len(h) for i, h in enumerate(head)]
    right = {3, 4, 5, 6, 7, 8, 9}

    def fmt(cells):
        return "  ".join(c.rjust(widths[i]) if i in right else c.ljust(widths[i]) for i, c in enumerate(cells))

    out = [fmt(head), fmt(tuple("-" * w for w in widths))]
    out += [fmt(line) for line in lines]
    t = rec["totals"]
    out.append("")
    out.append(
        f"{t['shelves']} shelves, {t['candidates']} candidates, {t['gated']} gated, {t['passed']} passed, "
        f"{t['board_advancing']} board-advancing, {t['on_board']} already on the board, "
        f"{t['duplicate_files']} duplicate files, {t['variant_groups']} same-code variant groups, "
        f"{t['marker_only_shelves']} marker-only shelves, {t['unregistered']} unregistered, "
        f"{t['flat_candidates']} candidates at the root itself, {_human(t['size_bytes'])}"
    )
    if rec["stray_files"]:
        out.append(f"stray files at the root: {', '.join(rec['stray_files'])}")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_ in (
        ("index", "one row per shelf: campaign, candidates, verdicts, board matches, duplicates, size"),
        ("dedup", "remove byte-identical candidate copies and their sidecars (dry run without --apply)"),
        ("prune", "remove shelves that hold nothing but their run.json marker (dry run without --apply)"),
    ):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--root", default=None, help="the staging root (default research/candidates/)")
        if name in ("index", "dedup"):
            p.add_argument("--codes", default=CODES, help="the board to match staged codes against")
            p.add_argument("--no-board", action="store_true", help="skip the board match")
            p.add_argument("--json", help="write the full index record here")
        if name == "index":
            p.add_argument(
                "--no-digests", action="store_true", help="skip the content digests (no duplicate detection)"
            )
        else:
            p.add_argument("--apply", action="store_true", help="remove; without it, list what would be removed")
    a = ap.parse_args(argv)
    if a.cmd == "prune":
        actions = prune(a.root, apply=a.apply)
        for act in actions:
            print(("removed " if a.apply else "would remove ") + act["removed"] + "/")
        print(f"{len(actions)} marker-only shelves" + ("" if a.apply else " (dry run; --apply removes them)"))
        return 0
    rec = index(a.root, codes_dir=a.codes, digests=not getattr(a, "no_digests", False), board=not a.no_board)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1, sort_keys=True)
            f.write("\n")
    if a.cmd == "index":
        print(format_table(rec))
        return 0
    actions = dedup(rec, apply=a.apply)
    for act in actions:
        print(("removed " if a.apply else "would remove ") + f"{act['removed']}  (kept {act['kept']})")
    print(f"{len(actions)} files" + ("" if a.apply else " (dry run; --apply removes them)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
