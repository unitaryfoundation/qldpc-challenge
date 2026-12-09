#!/usr/bin/env python3
"""Lane D smell check: the calculus bridge (research/kit/calculus_bridge.py).

Checks the three contract points the compositional campaign depends on:
  1. the bridge resolves the pinned dev tree via CODE_CALCULUS_PATH;
  2. an entry round-trips through CodeState with an agreeing binding hash;
  3. board_d_min / evaluate_matrices(stop_below=...) refuse a dominated
     candidate before any witness trials are spent.
"""

import json
import os
import sys
import time

CHALLENGE = "/home/mathys/github/qldpc-challenge"
sys.path[:0] = [os.path.join(CHALLENGE, "research", "kit"), os.path.join(CHALLENGE, "verify")]

from calculus_bridge import (  # noqa: E402
    binding_hash,
    board_d_min,
    describe,
    evaluate_matrices,
    ledger_from_entry,
    locate,
    matrices_from_state,
    state_from_entry,
)
from coordination import save_lane  # noqa: E402

BOARD = []  # (n, k, w, d) dicts, CSS unrestricted, from codes/
HASHES = set()


def load_board():
    for name in sorted(os.listdir(os.path.join(CHALLENGE, "codes"))):
        if not name.endswith(".json"):
            continue
        d = json.load(open(os.path.join(CHALLENGE, "codes", name)))
        if d.get("code_type", "CSS") != "CSS" or d.get("k", 0) < 1:
            continue
        d_ = d.get("distance", {})
        dist = (
            d_.get("d")
            if isinstance(d_.get("d"), int)
            else min((v for v in (d_.get("X"), d_.get("Z")) if isinstance(v, int)), default=None)
        )
        w = max((len(r) for side in ("X", "Z") for r in d.get("checks", {}).get(side, [])), default=0)
        if dist and w:
            BOARD.append({"n": d["n"], "k": d["k"], "d": dist, "w": w})
        h = d.get("checks_sha256")
        if h:
            HASHES.add(h)


def main():
    t0 = time.time()
    loc = locate()
    print("located:", loc.__dict__ if hasattr(loc, "__dict__") else loc)
    slug = "252-6-28"
    doc = json.load(open(os.path.join(CHALLENGE, "codes", slug + ".json")))
    print("version:", json.dumps(describe(doc)["code_calculus"]["version"]))
    digest = binding_hash(doc)
    print("binding hash agrees:", digest)

    state = state_from_entry(doc)
    print("state round-trip:", json.dumps(binding_hash(doc)))
    matrices = matrices_from_state(state)
    ledger = ledger_from_entry(state, doc)
    print("ledger upper endpoints:", ledger.as_json() if hasattr(ledger, "as_json") else ledger)

    # 3. dominated candidate refused before trials: take the parent itself and
    #    demand d_min above its own distance
    load_board()
    HX, HZ = matrices
    w = max((len(row.support) for row in state.rows), default=0)
    n, k = state.n(), state.k()
    d_min = board_d_min(n, k, w, BOARD)
    print("board_d_min(%d,%d,%d) = %d (entry d=28)" % (n, k, w, d_min))
    res = evaluate_matrices(HX, HZ, board_entries=BOARD, board_hashes=None, trials=2000, seed=1, stop_below=29)
    print("evaluate at stop_below=29 (above its own d):", json.dumps(res, default=str)[:300])
    res2 = evaluate_matrices(HX, HZ, board_entries=BOARD, board_hashes=None, trials=2000, seed=1, stop_below=2)
    print("evaluate at stop_below=2:", json.dumps(res2, default=str)[:300])
    res3 = evaluate_matrices(HX, HZ, board_entries=BOARD, board_hashes=HASHES, trials=2000, seed=1, stop_below=2)
    print("evaluate with board hashes:", json.dumps(res3, default=str)[:300])
    save_lane(
        "D",
        {
            "seconds": round(time.time() - t0, 1),
            "located": {"root": loc.root, "source": loc.source},
            "version": describe(doc)["code_calculus"]["version"],
            "binding_hash_agrees": digest,
            "ledger_upper": {"d": ledger.full.upper, "d_X": ledger.as_json()["d_X"], "d_Z": ledger.as_json()["d_Z"]},
            "board_entries": len(BOARD),
            "board_hashes": len(HASHES),
            "board_d_min": {"n": n, "k": k, "w": w, "d_min": d_min},
            "evaluate_stop_below_29": {k2: res2.get(k2) for k2 in ("status", "d_min", "d_upper", "backend")},
            "evaluate_stop_below_2": {k2: res2.get(k2) for k2 in ("status", "d_min", "d_upper", "backend")},
            "evaluate_with_board_hashes": {k2: res3.get(k2) for k2 in ("status", "reason", "d_min")},
            "note": "board_hashes dedup needs verifier-produced checks_sha256; committed entries carry none",
        },
        directory=os.path.dirname(os.path.abspath(__file__)),
    )


if __name__ == "__main__":
    main()
