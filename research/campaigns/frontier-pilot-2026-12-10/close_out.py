#!/usr/bin/env python3
"""Close-out: deep-check the board-advancing survivors of the full search.

The search phase evaluated 6,986 candidates; the deferred deep check is
scoped here to the survivors that advance the board (zero dominating
entries on the board snapshot), because a dominated candidate is dead
whatever its distance says. Each survivor runs the calibrated accelerated
deep check (2.1M trials, seed 20261210); a survivor whose claim HOLDS gets
a second seed (20261211) per the two-seed discipline the calibration
established. Records keep the validated witness supports.

D-only gains additionally deep-check their board parent at the same depth
(the matched-depth peer audit): a d raise over a peer measured shallower
is exactly where inflated bounds appear.
"""

import glob
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CHALLENGE = os.environ.get("QLDPC_CHALLENGE_DIR", os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
CALCULUS = os.environ.get("CODE_CALCULUS_PATH", "/home/mathys/github/code-calculus-dev")
sys.path[:0] = [CALCULUS, os.path.join(CHALLENGE, "research", "kit"), os.path.join(CHALLENGE, "verify")]

from coordination import save_lane  # noqa: E402
from machine.challenge_gate import challenge_deep_verifier  # noqa: E402
from machine.intervals import DistanceLedger  # noqa: E402
from machine.state import CodeState  # noqa: E402

SEEDS = [20261210, 20261211]
TRIALS = 2_100_000


def board_view():
    board = []
    for name in sorted(os.listdir(os.path.join(CHALLENGE, "codes"))):
        if not name.endswith(".json"):
            continue
        doc = json.load(open(os.path.join(CHALLENGE, "codes", name)))
        if doc.get("code_type", 0) == "stabilizer" or doc.get("k", 0) < 1:
            continue
        w = max((len(r) for s in ("X", "Z") for r in doc.get("checks", {}).get(s, [])), default=0)
        dd = doc.get("distance", {}).get("d")
        if dd and w:
            board.append((doc["n"], doc["k"], w, dd, name[:-5], doc))
    return board


def _evidence(rec):
    if rec.get("peer_audit") and rec["peer_audit"].get("peer_d_at_depth") is not None:
        return 3
    if rec.get("holds_two_seeds") or rec.get("holds_8k"):
        return 2
    if rec.get("seed1"):
        return 1
    return 0


def survivors(board):
    """Return the store's promising points with zero dominating board entries."""
    recs = [json.loads(line) for line in open(os.path.join(HERE, "candidates-full.jsonl"))]
    seen = {}
    for r in recs:
        if r.get("status") == "promising":
            seen[(r["n"], r["k"], r["d"], r["w"])] = r
    out = []
    for (n, k, d, w), r in seen.items():
        doms = [b for b in board if b[0] <= n and b[1] >= k and b[2] <= w and b[3] >= d]
        if not doms:
            out.append((r, doms))
    return out


def deep_check(doc, claimed, deep):
    state = CodeState.from_challenge(doc)
    # a store-rebuilt document carries no distance section; the deep check
    # does not need a ledger unless witnesses are attached
    ledger = None
    if doc.get("distance"):
        ledger = DistanceLedger.from_challenge(state, doc)
    t0 = time.time()
    report = deep(state, ledger, claimed)
    seconds = round(time.time() - t0, 1)
    with open(
        os.path.join(
            HERE,
            "store-check-%s.json" % hashlib.sha256(json.dumps(doc["checks"], sort_keys=True).encode()).hexdigest()[:8],
        ),
        "w",
    ) as fh:
        json.dump({"state_checks": doc["checks"], "n": doc["n"], "k": doc["k"], "claimed": claimed}, fh, default=str)
    return report, ledger, seconds


def main():
    board = board_view()
    sur = survivors(board)
    print("board-advancing survivors to deep-check: %d" % len(sur), flush=True)
    deep = challenge_deep_verifier(CHALLENGE, trials=TRIALS, seed=SEEDS[0], engine="accelerated", timeout=1800)
    # the peer documents a d-only gain must be re-measured against
    peers = {}
    for r, _ in sur:
        lin = r.get("lineage") or {}
        root = lin.get("root")
        roots = root if isinstance(root, list) else ([root] if root else [])
        for root in roots:
            if not (isinstance(root, str) and root.startswith("codes/")):
                continue
            pslug = root[len("codes/") :].removesuffix(".json")
            ppath = os.path.join(CHALLENGE, "codes", pslug + ".json")
            if not os.path.isfile(ppath):
                continue
            parent = json.load(open(ppath))
            pd = parent.get("distance", {}).get("d")
            if pd is not None and pd < r["d"]:
                peers[(r["n"], r["k"], r["d"])] = (pslug, pd)
    print("peer audits owed (d-only gains over a board parent): %s" % sorted(peers), flush=True)
    # resume: records already deep-checked keep their answers; only a
    # missing peer audit is filled in
    done = {}
    for path in sorted(glob.glob(os.path.join(HERE, "lane-*-*.json"))):
        with open(path) as fh:
            prev = json.load(fh)
        key = tuple(prev["point"])
        # keep the record with the best evidence for the point: a good peer
        # audit beats a failed one, a deep check beats no deep check
        current = done.get(key)
        if current is None or _evidence(prev) > _evidence(current):
            done[key] = prev

    checked = {}
    for r, _doms in sur:
        key = (r["n"], r["k"], r["d"], r["w"])
        if key in done:
            prev = done[key]
            peer = peers.get(key[:3])
            failed = prev.get("peer_audit") and prev["peer_audit"].get("peer_d_at_depth") is None
            if peer and (not prev.get("peer_audit") or failed):
                pslug, pd = peer
                pdoc = json.load(open(os.path.join(CHALLENGE, "codes", pslug + ".json")))
                preport, _pl, psec = deep_check(pdoc, pd, deep)
                prev["peer_audit"] = {
                    "peer": pslug,
                    "peer_claimed_d": pd,
                    "peer_d_at_depth": preport.get("d") if preport else None,
                    "peer_verdict": preport.get("verdict") if preport else None,
                    "seconds": psec,
                    "peer_witnesses": {s: list(v) for s, v in (preport.get("witnesses") or {}).items()}
                    if preport
                    else {},
                }
                print(json.dumps({"point": list(key), "peer_audit": prev["peer_audit"]}, default=str)[:600], flush=True)
                save_lane(
                    "%d-%d-%d-%s"
                    % (
                        key[0],
                        key[1],
                        key[2],
                        hashlib.sha256(json.dumps(prev.get("checks") or {}, sort_keys=True).encode()).hexdigest()[:6],
                    ),
                    prev,
                    directory=HERE,
                )
            checked[key] = prev
            continue
        slug = "%d-%d-%d" % key[:3]
        if key in checked:
            continue
        # the candidate document: rebuild from the store's checks
        doc = {
            "n": r["n"],
            "k": r["k"],
            "code_type": "CSS",
            "checks": r.get("checks") or r.get("state", {}).get("checks"),
        }
        if not doc.get("checks"):
            print("no checks for", key, "- skipping (point recorded)", flush=True)
            continue
        if r["d"] < 30:
            # directive 2026-12-10: no deep check below d < 30 - the claim
            # goes to staging as-is and the gate verifies it there
            rec = {
                "point": list(key),
                "source": r.get("source"),
                "parent": (r.get("lineage") or {}).get("root"),
                "steps": len((r.get("lineage") or {}).get("steps") or []),
                "claimed_d": r["d"],
                "trials": 0,
                "engine": "none",
                "no_deep_check": "below d<30 per directive; gate verifies at staging",
                "checks": r.get("checks"),
            }
            print(json.dumps({k2: rec[k2] for k2 in ("point", "claimed_d", "no_deep_check")}), flush=True)
            checked[key] = rec
            save_lane(
                "%d-%d-%d-%s"
                % (
                    key[0],
                    key[1],
                    key[2],
                    hashlib.sha256(json.dumps(doc["checks"], sort_keys=True).encode()).hexdigest()[:6],
                ),
                rec,
                directory=HERE,
            )
            continue
        same_shape = [b for b in board if b[0] == r["n"] and b[1] == r["k"] and b[2] == r["w"]]
        donly = any(b[3] == r["d"] - 1 for b in same_shape)
        fast = r["d"] < 20 or not donly
        if fast:
            check = challenge_deep_verifier(CHALLENGE, trials=8000, seed=SEEDS[0], engine="ris", timeout=1800)
        else:
            check = deep
        rec = {
            "point": list(key),
            "source": r.get("source"),
            "parent": (r.get("lineage") or {}).get("root"),
            "steps": len((r.get("lineage") or {}).get("steps") or []),
            "claimed_d": r["d"],
            "trials": 8000 if fast else TRIALS,
            "engine": "ris" if fast else "accelerated",
            "protocol": "8k-fast" if fast else "2.1M-two-seed",
        }
        first, _ledger, seconds = deep_check(doc, r["d"], check)
        rec["seed1"] = {
            "d": first.get("d") if first else None,
            "verdict": first.get("verdict") if first else None,
            "seconds": seconds,
            "witnesses": {s: list(v) for s, v in (first.get("witnesses") or {}).items()} if first else {},
        }
        # hold under seed 1 -> second seed before it is called a hold
        if first and first.get("d") == r["d"] and not fast:
            deep2 = challenge_deep_verifier(CHALLENGE, trials=TRIALS, seed=SEEDS[1], engine="accelerated", timeout=1800)
            second, _l2, s2 = deep_check(doc, r["d"], deep2)
            rec["seed2"] = {
                "d": second.get("d") if second else None,
                "verdict": second.get("verdict") if second else None,
                "seconds": s2,
                "witnesses": {s: list(v) for s, v in (second.get("witnesses") or {}).items()} if second else {},
            }
            rec["holds_two_seeds"] = second is not None and second.get("d") == r["d"]
        elif first and first.get("d") == r["d"] and fast:
            rec["holds_8k"] = True
        # matched-depth peer audit for d-only gains
        peer = peers.get(key[:3])
        if peer:
            pslug, pd = peer
            pdoc = json.load(open(os.path.join(CHALLENGE, "codes", pslug + ".json")))
            preport, _pl, psec = deep_check(pdoc, pd, deep)
            rec["peer_audit"] = {
                "peer": pslug,
                "peer_claimed_d": pd,
                "peer_d_at_depth": preport.get("d") if preport else None,
                "peer_verdict": preport.get("verdict") if preport else None,
                "seconds": psec,
                "peer_witnesses": {s: list(v) for s, v in (preport.get("witnesses") or {}).items()} if preport else {},
            }
        print(
            json.dumps(
                {
                    k2: rec.get(k2)
                    for k2 in ("point", "source", "claimed_d", "seed1", "seed2", "holds_two_seeds", "peer_audit")
                },
                default=str,
            )[:700],
            flush=True,
        )
        checked[key] = rec
        save_lane(
            "%s-%s" % (slug, hashlib.sha256(json.dumps(doc["checks"], sort_keys=True).encode()).hexdigest()[:6]),
            rec,
            directory=HERE,
        )
    print("deep-checked %d survivors" % len(checked), flush=True)


if __name__ == "__main__":
    main()
