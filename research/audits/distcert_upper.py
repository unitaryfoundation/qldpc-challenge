#!/usr/bin/env python3
r"""Search board entries for logicals lighter than their claimed distance with Distcert's upper mode.

Runs outside the gate. Each find is re-checked by the board's validator
(``research/kit/distcert.py``) and written with its support, so a refutation
is never kept as a weight alone. It revises nothing: a lighter logical goes
through ``./qldpc revise``.

    uv run python research/audits/distcert_upper.py codes/<slug>.json ... --distcert /path/to/venv \
        --seconds 60 --seeds 0 1 --out <record>.json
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


def audit(path, *, python, seconds, seed, runner=None):
    """Return one row: refuted (lighter than the claim), reached, missed, killed or error."""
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
    found, claimed = rec["upper"], row["claimed"]
    row.update(found=found, found_at=rec["timeline"][-1][0], wall=rec["wall"], cpu=rec.get("cpu_seconds"))
    row["status"] = "refuted" if found < claimed else "reached" if found == claimed else "missed"
    if found < claimed:
        row["side"], row["witness"] = rec["logical"][0], sorted(rec["logical"][1])
    return row


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+")
    ap.add_argument(
        "--distcert", default=None, help=f"the venv or Python that has Distcert (default: ${DC.ENV_PYTHON})"
    )
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--seeds", type=int, nargs="+", default=[0])
    ap.add_argument("--out", required=True, help="the record, rewritten after every run")
    a = ap.parse_args(argv)
    try:
        python = DC.find_python(a.distcert)
    except DC.DistcertError as e:
        ap.error(str(e))
    if python is None:
        ap.error(DC.INSTALL)
    record = {"tool": DC.solver_string(python), "rows": []}
    for seed in a.seeds:
        for path in a.paths:
            row = audit(path, python=python, seconds=a.seconds, seed=seed)
            record["rows"].append(row)
            with open(a.out + ".tmp", "w", encoding="utf-8") as f:
                json.dump(record, f, indent=1)
            os.replace(a.out + ".tmp", a.out)
            print({k: v for k, v in row.items() if k != "witness"}, flush=True)
    return 1 if any(r["status"] == "refuted" for r in record["rows"]) else 0


if __name__ == "__main__":
    sys.exit(main())
