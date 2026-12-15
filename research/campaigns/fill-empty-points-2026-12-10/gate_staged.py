#!/usr/bin/env python3
"""Gate every staged bespoke candidate (campaign fill-empty-points-2026-12-10).

Runs research/kit/coordination.gate_and_record on each staged path: the
unchanged trusted gate plus the trial ladder, verdict written beside the
candidate. One process so the board memo is paid once.
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "research", "kit"), os.path.join(ROOT, "verify")]

from coordination import gate_and_record  # noqa: E402


def main():
    staged = [p for p in json.load(open(os.path.join(HERE, "bespoke_staged.json"))) if p]
    out = []
    for path in staged:
        print(f"gate {path}", flush=True)
        try:
            verdict, out_path = gate_and_record(path)
        except Exception as e:  # noqa: BLE001
            print(f"  ERROR {type(e).__name__}: {e}", flush=True)
            out.append({"path": path, "error": str(e)})
            continue
        keep = {
            "path": path,
            "passed": verdict.get("passed"),
            "submittable": verdict.get("submittable"),
            "board_advancing": (verdict.get("gates", {}).get("novelty", {}) or {}).get("board_advancing"),
            "duplicate": verdict.get("duplicate"),
            "dominated_by": verdict.get("dominated_by"),
            "distance": verdict.get("distance") or (verdict.get("gates", {}).get("distance") or {}),
        }
        out.append(keep)
        print(
            f"  -> passed={keep['passed']} advancing={keep['board_advancing']} dominated={keep['dominated_by']}",
            flush=True,
        )
    with open(os.path.join(HERE, "bespoke_gate.json"), "w") as f:
        json.dump(out, f, indent=1)
    print("gate phase done", flush=True)


if __name__ == "__main__":
    main()
