"""How close CI's own distance searches came to each entry's claimed distance.

A board distance is a witness-backed upper bound: the submitter exhibits a
logical of weight d. CI's refutation searches (the weekly sweep,
``refute_board.py``: RIS, the stabilizer-word check and, from 250 qubits,
the Sisyphus stage of ``gate_changed.py``) try to find a lighter one. When
none of them ever comes down to weight d on an entry, nothing independent of
the submitter has shown that a search can reach that weight on that code, and
"no lighter logical found" says little there. Claims of d >= 40 are where
this happens and where about half of the claims were later lowered.

This module keeps the record that says which is which, one row per entry:

    "<slug>": [d, lightest, runs, digest]

``d`` is the claimed distance the searches ran against, ``lightest`` the
lightest logical weight any of them found (``null`` when nothing at or below
d was found and no heavier weight was reported), ``runs`` how many sweep runs
searched the entry at that d, and ``digest`` a short hash of the entry's
checks and distance (``code_digest``), so a row is read only for the code it
was made on. A row folded from the recapture table (``seed_from_table``)
has no digest: the table does not keep one, and such a row is read on d
alone until the next sweep replaces it.

``status`` turns a row into one of:

* ``reached``: a search found a logical of weight exactly d;
* ``unreached``: searches ran, and their lightest find was above d;
* ``refuted``: a search found one lighter than d (the sweep's tracking issue
  carries it; the entry is due a correction);
* ``None``: no row for this code and d.

It is a label and a record, never a gate input: nothing under ``verify/``
consults it to pass or fail an entry, and the board never ranks by it.

The file is ``receipts/search_reach.json``. The weekly sweep's summary job
runs ``update``: it reads the shard reports (their ``lightest`` block), folds
them into the committed file, or, the first time, into rows seeded from the
recapture table on the ``recapture-data`` branch, and hands the file to
``land-on-main.yml``. A row is reset when the entry's d or checks change.

Usage:
  python verify/search_reach.py update --reports GLOB... [--table DIR] [--out PATH] [--codes DIR]
  python verify/search_reach.py report [--file PATH] [--codes DIR] [--json OUT]
"""

import argparse
import datetime
import glob
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REACH_PATH = os.path.join("receipts", "search_reach.json")
FILE_VERSION = 1
# run seeds already folded; the newest are kept so a re-run of the same
# sweep's summary job is not counted twice
MAX_FOLDED = 400
STATUSES = ("reached", "unreached", "refuted")


def code_digest(doc):
    """Short hash of ``doc``'s checks and claimed distance: what a row binds to."""
    payload = json.dumps({"checks": doc.get("checks"), "d": int(doc["distance"]["d"])}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def new_file():
    return {"file_version": FILE_VERSION, "updated": None, "folded_seeds": [], "entries": {}}


def load(path):
    """Return the record at ``path``, or an empty one when there is none."""
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
    except FileNotFoundError:
        return new_file()
    if rec.get("file_version") != FILE_VERSION:
        raise ValueError(f"{path}: file_version {rec.get('file_version')!r}, want {FILE_VERSION}")
    return rec


def dump(rec):
    """Serialise with one entry per line, so a weekly change diffs by entry."""
    head = {k: v for k, v in rec.items() if k != "entries"}
    lines = ["{"]
    for k in sorted(head):
        lines.append(f" {json.dumps(k)}: {json.dumps(head[k], separators=(',', ':'))},")
    lines.append(' "entries": {')
    rows = [
        f"  {json.dumps(slug)}: {json.dumps(row, separators=(',', ':'))}"
        for slug, row in sorted(rec["entries"].items())
    ]
    lines.append(",\n".join(rows))
    lines.append(" }")
    lines.append("}")
    return "\n".join(line for line in lines if line) + "\n"


def save(rec, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(dump(rec))
    os.replace(tmp, path)
    return path


def _lightest(a, b):
    vals = [v for v in (a, b) if isinstance(v, int) and not isinstance(v, bool) and v > 0]
    return min(vals) if vals else None


def fold_row(row, d, lightest, digest):
    """Return ``row`` with one more run at claimed distance ``d``; a new row when d or the code changed."""
    if row is None or row[0] != d or (row[3] is not None and digest is not None and row[3] != digest):
        return [d, _lightest(lightest, None), 1, digest]
    return [d, _lightest(row[1], lightest), row[2] + 1, digest if digest is not None else row[3]]


def fold_reports(rec, reports):
    """Fold sweep reports (``refute_board.py --report``) into ``rec`` in place; return the runs folded.

    A report's ``lightest`` block maps an entry's path to ``{"d", "digest",
    "ris", "words", "sisyphus"}``: the claimed distance it was searched
    against, the code's digest, and the lightest weight each search reported
    (``null`` when it reported none). A report whose run seed was folded
    already, or that has no such block, adds nothing.
    """
    seen = set(rec["folded_seeds"])
    added = 0
    for rep in reports:
        block = rep.get("lightest")
        key = f"{rep.get('seed')}:{rep.get('shard')}"
        if not block or key in seen:
            continue
        seen.add(key)
        rec["folded_seeds"].append(key)
        added += 1
        for rel, found in block.items():
            slug = os.path.splitext(os.path.basename(rel))[0]
            lightest = None
            for k in ("ris", "words", "sisyphus"):
                lightest = _lightest(lightest, found.get(k))
            rec["entries"][slug] = fold_row(rec["entries"].get(slug), int(found["d"]), lightest, found.get("digest"))
    rec["folded_seeds"] = rec["folded_seeds"][-MAX_FOLDED:]
    if added:
        rec["updated"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    return added


def seed_from_table(table_dir, current):
    """Return rows from the recapture incidence table (``research/audits/recapture.py``).

    The table keeps, per entry, side and battery, the claimed distance the
    weekly RIS search ran against, its runs, and every weight class at or
    below that distance in which it found a logical. ``current`` maps a slug
    to the entry's distance now; only strata at that distance are read. The
    rows carry no digest and no weight above d: the table keeps neither.
    """
    rows = {}
    if not table_dir or not os.path.isdir(table_dir):
        return rows
    for name in sorted(os.listdir(table_dir)):
        if not name.endswith(".json") or name.startswith("_"):
            continue
        slug = name[:-5]
        d = current.get(slug)
        if d is None:
            continue
        with open(os.path.join(table_dir, name), encoding="utf-8") as f:
            sides = json.load(f)
        runs, lightest = set(), None
        for strata in sides.values():
            for st in strata.values():
                if st.get("claimed_d") != d:
                    continue
                runs.update(st.get("runs") or [])
                for w, cls in (st.get("classes") or {}).items():
                    if int(cls.get("runs_with") or 0) > 0:
                        lightest = _lightest(lightest, int(w))
        if runs:
            rows[slug] = [d, lightest, len(runs), None]
    return rows


def status(row, d, digest=None):
    """Return ``reached``, ``unreached``, ``refuted`` or None for an entry of distance ``d``.

    None when there is no row, the row was made at another distance, or it
    was made on other checks (a row without a digest is read on d alone).
    """
    if not row or row[0] != d or row[2] < 1:
        return None
    if digest is not None and row[3] is not None and row[3] != digest:
        return None
    w = row[1]
    if w is None or w > d:
        return "unreached"
    return "reached" if w == d else "refuted"


def board_docs(codes_dir):
    """Yield ``(slug, doc)`` for every entry under ``codes_dir``."""
    for p in sorted(glob.glob(os.path.join(codes_dir, "*.json"))):
        with open(p, encoding="utf-8") as f:
            yield os.path.splitext(os.path.basename(p))[0], json.load(f)


def band(d):
    return "d<20" if d < 20 else "20<=d<40" if d < 40 else "d>=40"


def census(rec, docs, proved=None):
    """Count entries by (code type, d band, status).

    ``proved`` maps a slug to its certificate's exact distance; an entry whose
    d it equals is counted as ``certified`` and not labelled, as on the board.
    """
    out = {}
    proved = proved or {}
    for slug, doc in docs:
        d = int(doc["distance"]["d"])
        if proved.get(slug) == d:
            st = "certified"
        else:
            st = status(rec["entries"].get(slug), d, code_digest(doc)) or "no record"
        key = (doc.get("code_type", "CSS"), band(d))
        out.setdefault(key, {}).setdefault(st, 0)
        out[key][st] += 1
    return out


def _certified_slugs(root):
    """Map each slug with an exact certificate under ``certs/`` to its certified distance."""
    out = {}
    for p in glob.glob(os.path.join(root, "certs", "*.json")):
        try:
            with open(p, encoding="utf-8") as f:
                cert = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(cert, dict) and cert.get("d_exact") and isinstance(cert.get("d"), int):
            out[os.path.splitext(os.path.basename(p))[0]] = cert["d"]
    return out


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("update", help="fold sweep reports into the record")
    up.add_argument("--reports", nargs="+", required=True, metavar="GLOB")
    up.add_argument("--table", help="recapture table directory, read only when the record does not exist yet")
    up.add_argument("--out", default=os.path.join(ROOT, REACH_PATH))
    up.add_argument("--codes", default=os.path.join(ROOT, "codes"))
    rp = sub.add_parser("report", help="count entries by code type, d band and status")
    rp.add_argument("--file", default=os.path.join(ROOT, REACH_PATH))
    rp.add_argument("--table", help="count from rows seeded from this recapture table instead of the file")
    rp.add_argument("--codes", default=os.path.join(ROOT, "codes"))
    rp.add_argument("--json", dest="json_out")
    args = ap.parse_args(argv)

    if args.cmd == "update":
        fresh = not os.path.exists(args.out)
        rec = load(args.out)
        if fresh and args.table:
            current = {slug: int(doc["distance"]["d"]) for slug, doc in board_docs(args.codes)}
            rec["entries"] = seed_from_table(args.table, current)
            print(f"seeded {len(rec['entries'])} row(s) from the recapture table")
        files = sorted({f for g in args.reports for f in glob.glob(g)})
        reports = []
        for f in files:
            with open(f, encoding="utf-8") as fh:
                reports.append(json.load(fh))
        added = fold_reports(rec, reports)
        save(rec, args.out)
        print(f"folded {added} of {len(reports)} report(s); {len(rec['entries'])} row(s) in {args.out}")
        return 0

    if args.table:
        docs = list(board_docs(args.codes))
        rec = new_file()
        rec["entries"] = seed_from_table(args.table, {s: int(doc["distance"]["d"]) for s, doc in docs})
    else:
        rec = load(args.file)
        docs = board_docs(args.codes)
    counts = census(rec, docs, proved=_certified_slugs(os.path.dirname(os.path.abspath(args.codes))))
    cols = ("reached", "unreached", "refuted", "no record", "certified")
    print("| type | band | " + " | ".join(cols) + " |")
    print("|---|---|" + "---|" * len(cols))
    for (ct, b), row in sorted(
        counts.items(), key=lambda kv: (kv[0][0], ("d<20", "20<=d<40", "d>=40").index(kv[0][1]))
    ):
        print(f"| {ct} | {b} | " + " | ".join(str(row.get(c, 0)) for c in cols) + " |")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump({f"{ct}|{b}": row for (ct, b), row in counts.items()}, f, indent=1, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
