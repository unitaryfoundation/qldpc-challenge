#!/usr/bin/env python3
r"""Search board entries for logicals lighter than their claimed distance with Distcert's upper mode.

Runs outside the gate. Each find is re-checked by the board's validator
(``research/kit/distcert.py``) and written with its support, so a refutation
is never kept as a weight alone. It revises nothing: a lighter logical goes
through ``./qldpc revise``.

    uv run python research/audits/distcert_upper.py codes/<slug>.json ... --distcert /path/to/venv \
        --seconds 60 --seeds 0 1 --out <record>.json [--shard I/N]

A find is compared with the claim of its own side (``distance.X.value`` or
``distance.Z.value``, else ``d``), so a logical lighter than that side's claim
is kept even when it is not below ``d``. ``--out`` is read first when it
exists: the runs it already holds are skipped and kept, so a killed sweep
resumes where it stopped and a rerun never erases a find. ``--shard I/N``
takes every N-th entry from the I-th (0-based), for N machines sharing one
list, each with its own ``--out``.
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "verify"))
sys.path.insert(0, os.path.join(ROOT, "research", "kit"))
import distcert as DC  # noqa: E402


def side_claim(doc, side):
    """Return the distance claimed for ``side``: its own value when the entry states one, else ``d``."""
    return int((doc["distance"].get(side) or {}).get("value", doc["distance"]["d"]))


def audit(path, *, python, seconds, seed, runner=None):
    """Return one row: refuted (lighter than its side's claim), reached, missed, killed or error."""
    slug = os.path.splitext(os.path.basename(path))[0]
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    row = {"slug": slug, "seed": seed, "seconds": seconds, "claimed": doc["distance"]["d"]}
    try:
        rec = (runner or DC.run)(doc, "upper", python=python, tlim=seconds, seed=seed)
    except (ValueError, DC.DistcertError) as e:
        return {**row, "status": "error", "error": str(e)}
    if rec["upper"] is None:
        return {**row, "status": "killed" if rec["status"] == "killed" else "missed", "wall": rec["wall"]}
    side, support = rec["logical"]
    found, claimed = rec["upper"], side_claim(doc, side)
    row.update(side=side, side_claimed=claimed, found=found, found_at=rec["timeline"][-1][0], wall=rec["wall"])
    row["cpu"] = rec.get("cpu_seconds")
    row["status"] = "refuted" if found < claimed else "reached" if found == claimed else "missed"
    if found < claimed:
        row["witness"] = sorted(support)
    return row


def shard(paths, spec):
    """Return the paths of shard ``I/N``: every N-th from the I-th."""
    try:
        i, n = (int(x) for x in spec.split("/"))
    except ValueError:
        raise ValueError(f"--shard takes I/N, got {spec!r}") from None
    if not 0 <= i < n:
        raise ValueError(f"--shard {spec}: I must be at least 0 and below N")
    return paths[i::n]


def load(out):
    """Return the record already at ``out``, or None."""
    if not os.path.exists(out):
        return None
    with open(out, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+")
    ap.add_argument(
        "--distcert", default=None, help=f"the venv or Python that has Distcert (default: ${DC.ENV_PYTHON})"
    )
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--seeds", type=int, nargs="+", default=[0])
    ap.add_argument("--out", required=True, help="the record, rewritten after every run; an existing one is resumed")
    ap.add_argument("--shard", default=None, metavar="I/N", help="take every N-th entry from the I-th (0-based)")
    a = ap.parse_args(argv)
    try:
        paths = shard(a.paths, a.shard) if a.shard else list(a.paths)
    except ValueError as e:
        ap.error(str(e))
    try:
        python = DC.find_python(a.distcert)
    except DC.DistcertError as e:
        ap.error(str(e))
    if python is None:
        ap.error(DC.INSTALL)
    problem = DC.pin_problem(python)
    if problem:
        print(f"warning: {problem.splitlines()[0]}", file=sys.stderr)
    tool = DC.solver_string(python)
    record = load(a.out) or {"tool": tool, "rows": []}
    if record.get("tool") != tool:
        ap.error(f"{a.out} holds runs of {record.get('tool')}, not {tool}; give another --out")
    done = {(r["slug"], r["seed"], r["seconds"]) for r in record["rows"] if r["status"] not in ("error", "killed")}
    for seed in a.seeds:
        for path in paths:
            if (os.path.splitext(os.path.basename(path))[0], seed, a.seconds) in done:
                continue
            row = audit(path, python=python, seconds=a.seconds, seed=seed)
            record["rows"].append(row)
            with open(a.out + ".tmp", "w", encoding="utf-8") as f:
                json.dump(record, f, indent=1)
            os.replace(a.out + ".tmp", a.out)
            print({k: v for k, v in row.items() if k != "witness"}, flush=True)
    return 1 if any(r["status"] == "refuted" for r in record["rows"]) else 0


if __name__ == "__main__":
    sys.exit(main())
