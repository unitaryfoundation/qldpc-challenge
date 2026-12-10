#!/usr/bin/env python3
"""Stage the confirmed board-advancing candidates of frontier-pilot-2026-12-10.

Reads the close-out lane records, keeps the codes the evidence supports
(two-seed holds, 8k holds, and the as-is d<30 queue members), packages each
through research/kit/submit.make_submission and staging via
coordination.save_submission (unique per code, witnesses embedded), and
prints the staged paths for the gate (research/kit/coordination.py gate).
No PR is opened here: staging is unattended-safe, filing is the maintainer's
authorization.
"""

import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHALLENGE = os.environ.get("QLDPC_CHALLENGE_DIR", os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
sys.path[:0] = [os.path.join(CHALLENGE, "research", "kit"), os.path.join(CHALLENGE, "verify")]

import coordination  # noqa: E402
import submit  # noqa: E402

RUN_NOTE = "frontier-pilot-2026-12-10 full-inventory search"


def evidence_rank(rec):
    seed1 = rec.get("seed1") or {}
    corroborated = seed1.get("d") is not None and rec.get("claimed_d") is not None and seed1["d"] == rec["claimed_d"]
    if rec.get("holds_two_seeds") or (corroborated and rec.get("seed2")):
        return 3
    if rec.get("holds_8k") or (corroborated and not rec.get("seed2")):
        return 2
    if rec.get("no_deep_check"):
        return 1
    return 0


def main():
    # the matrices live in the candidate store, keyed by point
    store = {}
    store_path = os.path.join(HERE, "candidates-full.jsonl")
    with open(store_path) as fh:
        for line in fh:
            rec = json.loads(line)
            if rec.get("status") == "promising" and rec.get("checks"):
                store[(rec["n"], rec["k"], rec["d"], rec["w"])] = rec["checks"]
    print("store promising records with checks:", len(store), flush=True)

    # best record per point, ranked as in close_out
    best = {}
    for path in sorted(glob.glob(os.path.join(HERE, "lane-*-*.json"))):
        with open(path) as fh:
            rec = json.load(fh)
        key = tuple(rec["point"])
        if key not in best or evidence_rank(rec) > evidence_rank(best[key]):
            best[key] = rec

    staged, skipped = [], []
    for key, rec in sorted(best.items()):
        rank = evidence_rank(rec)
        if rank == 0:
            skipped.append((key, "no supporting evidence (cut or unchecked)"))
            continue
        n, k, d, w = key
        checks = store.get(key) or rec.get("checks") or {}
        HX = checks.get("X") or []
        HZ = checks.get("Z") or []
        if not HX or not HZ:
            skipped.append((key, "no checks in the store for this point"))
            continue

        def dense(rows, qubits):
            out = []
            for row in rows:
                r = [0] * qubits
                for q in row:
                    r[q] = 1
                out.append(r)
            return out

        HX, HZ = dense(HX, n), dense(HZ, n)
        lin = rec.get("lineage") or {}
        wit = rec.get("witnesses") or {}
        for s in ("seed1", "seed2"):
            sw = (rec.get(s) or {}).get("witnesses") or {}
            for side, sup in sw.items():
                if side in ("X", "Z") and sup and side not in wit:
                    wit[side] = sup
        wx, wz = wit.get("X"), wit.get("Z")
        precomputed = (len(wx), wx, len(wz), wz) if (wx and wz) else None
        doc = submit.make_submission(
            HX,
            HZ,
            name="[[%d,%d,%d]] frontier-pilot %s" % (n, k, d, rec.get("source")),
            construction=(
                "code-calculus frontier search (frontier-pilot-2026-12-10): "
                "source %s, parent %s, %d step(s)" % (rec.get("source"), lin.get("root"), rec.get("steps", 0))
            ),
            authors=("@code-calculus",),
            trials=rec.get("trials") or 8000,
            seed=20261210,
            witnesses=precomputed,
            notes=(
                "staged from frontier-pilot-2026-12-10; %s"
                % json.dumps(
                    {
                        k2: rec[k2]
                        for k2 in ("holds_two_seeds", "holds_8k", "no_deep_check", "engine", "trials")
                        if k2 in rec
                    }
                )
            ),
        )
        path = coordination.unique_path(os.path.join(coordination.staging_dir(), "%d-%d-%d.json" % (n, k, d)), doc)
        submit.save_submission(doc, path)
        staged.append(
            (
                key,
                path,
                {k2: rec.get(k2) for k2 in ("holds_two_seeds", "holds_8k", "no_deep_check", "trials", "engine")},
            )
        )
        print(
            "staged [[%d,%d,%d]] w=%d -> %s (evidence: %s)"
            % (
                n,
                k,
                d,
                w,
                path,
                json.dumps(
                    {k2: v for k2, v in rec.items() if k2 in ("holds_two_seeds", "holds_8k", "no_deep_check", "engine")}
                ),
            ),
            flush=True,
        )
    print("staged %d, skipped %d" % (len(staged), len(skipped)))
    for key, why in skipped:
        print("  skipped [[%d,%d,%d]]: %s" % (key[0], key[1], key[2], why))


if __name__ == "__main__":
    main()
