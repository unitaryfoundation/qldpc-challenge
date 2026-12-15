#!/usr/bin/env python3
"""Stage the bespoke filler's advancing constructions as gate-ready candidates.

Reads bespoke_attempts.json, packages every advancing construction with
research/kit/submit.make_submission (exact per-side witnesses when the search
measured them, one-side witness otherwise so packaging searches the rest),
saves under this run's staging directory, and prints the staged paths for the
gate phase.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "research", "kit"), os.path.join(ROOT, "verify")]

import numpy as np  # noqa: E402

routes_table = json.load(open("/tmp/opencode/boardq/route_table_all126.json"))
from coordination import staging_dir, unique_path  # noqa: E402
from submit import make_submission, save_submission  # noqa: E402

AUTHOR = "@mathysrennela"
MODEL = "GLM-5.3-Flash"


def main():
    attempts_path = os.path.join(HERE, "bespoke_attempts.json")
    results = json.load(open(attempts_path))
    staged = []
    for r in results:
        if not (r.get("ok") and r.get("advances")):
            continue
        n, k, d = r["n"], r["k"], r["d"]
        HX = np.array(r["HX"], dtype=np.int8) % 2
        HZ = np.array(r["HZ"], dtype=np.int8) % 2
        routes_here = [(dd, wm) for (dd, wm, _) in routes_table.get(r["point"], [])]
        match = [rw for rw in routes_here if rw[0] <= d and rw[1] >= r["w"]]
        d_route, w_max = match[0] if match else routes_here[0]
        wx, xwit, wz, zwit = r.get("wx"), r.get("xwit"), r.get("wz"), r.get("zwit")
        kwargs = {}
        if wx is not None and wz is not None:
            kwargs["witnesses"] = (wx, xwit, wz, zwit)
        elif wx is not None:
            kwargs["witness"] = {"side": "X", "weight": wx, "support": xwit}
        elif wz is not None:
            kwargs["witness"] = {"side": "Z", "weight": wz, "support": zwit}
        try:
            doc = make_submission(
                HX,
                HZ,
                name=f"[[{n},{k},{d}]] parity-glue filler at an empty board point",
                construction=(
                    f"Coupled parity-glue CSS construction searched for the empty "
                    f"(n, k) = ({n}, {k}) coordinate: {HX.shape[0]} X checks that are "
                    f"unions of whole blocks (chain of block-pair rows plus block rows, "
                    f"row weight <= {r['w_x']}), {HZ.shape[0]} independent even-per-block "
                    f"Z checks (row weight <= {r['w_z']}, including cross-block rows so the "
                    f"Tanner graph is connected), both sides covering every qubit, so no "
                    f"weight-1 logical exists and d >= 2. Bespoke randomized search recorded "
                    f"in the campaign folder fill-empty-points-2026-12-10; route bar "
                    f"(d >= {d_route}, w <= {w_max}) from the board's own "
                    f"domination order at board state {r.get('board', '16de22995')}."
                ),
                authors=[AUTHOR],
                family="other",
                confidence="upper_bound",
                model=MODEL,
                **kwargs,
            )
        except Exception as e:  # noqa: BLE001 - record the refusal, keep staging
            print(f"REFUSED {n}-{k}-{d}: {type(e).__name__}: {str(e)[:160]}", flush=True)
            staged.append(None)
            continue
        path = unique_path(os.path.join(staging_dir(), f"{n}-{k}-{d}.json"), doc)
        try:
            save_submission(doc, path)
            staged.append(path)
            print(f"staged {path}", flush=True)
        except Exception as e:  # noqa: BLE001 - report, keep staging the rest
            print(f"REFUSED {n}-{k}-{d}: {type(e).__name__}: {e}", flush=True)
            staged.append(None)
    with open(os.path.join(HERE, "bespoke_staged.json"), "w") as f:
        json.dump(staged, f, indent=1)
    print(f"staged {sum(1 for p in staged if p)} / {sum(1 for r in results if r.get('ok') and r.get('advances'))}")


if __name__ == "__main__":
    main()
