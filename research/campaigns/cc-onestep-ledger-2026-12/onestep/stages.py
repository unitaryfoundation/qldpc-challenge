"""The pipeline, one function per stage.

Each stage reads the one before it, writes rows keyed by (parent, move, args), skips what is already written,
and shards by a hash of the key.

    screen    every parent, every live move, one child per Tanner-graph class, rung 1 (cheap random-witness search)
    rescreen  the survivors that clear the board threshold, rung 2 (deeper, fresh seed)
    plan      which survivors to gate: drop what the board or another child already dominates
    gate      package, deduplicate and gate the planned children (staging only)
    deep      the kit's trial ladder on the gated, board-advancing children; a claim that falls is restaged
    finalize  the mutually non-dominating, submittable, board-advancing set, as a manifest

Staging only: nothing is written to ``codes/``. Distances are witness-backed upper bounds, never certified.
"""

import collections
import glob
import json
import os
import re
import sys
import time
from types import SimpleNamespace

import numpy as np

from . import calculus, moves
from .board import LORD, WORD
from .ledger import Stage, canon, row_key, shard_of
from .moves import Child, Parent


def kit(cfg):
    """Import the repository kit (stim-backed) on demand, so the pure modules import without it."""
    for p in (os.path.join(cfg.root, "research", "kit"), os.path.join(cfg.root, "verify")):
        if p not in sys.path:
            sys.path.insert(0, p)
    import coordination
    import dedup_oracle
    import frontier
    import qldpc_verify
    import submit
    import surrogate  # noqa: E402

    return SimpleNamespace(
        coordination=coordination,
        dedup_oracle=dedup_oracle,
        frontier=frontier,
        qldpc_verify=qldpc_verify,
        submit=submit,
        surrogate=surrogate,
    )


def _mat(rows, n):
    M = np.zeros((len(rows), n), dtype=np.uint8)
    for i, v in enumerate(rows):
        for q in moves.support(v):
            M[i, q] = 1
    return M


def _search(K, child, trials, seed):
    t0 = time.perf_counter()
    res = K.surrogate.distance_rand_witness(
        _mat(child.X, child.n), _mat(child.Z, child.n), trials=trials, seed=seed, backend="auto"
    )
    found = None if res.weight == float("inf") else int(res.weight)
    return (
        found,
        (res.side or None),
        (list(res.support) if res.support is not None else None),
        round(time.perf_counter() - t0, 4),
    )


def child_of(board_parents, row):
    """Rebuild a child from a ledger row; refuses a row whose parent changed under it."""
    p = board_parents[row["parent"]]
    if p.sha != row["parent_sha"]:
        raise ValueError(f"parent {p.slug} changed since the row was written")
    X2, Z2, n2 = moves.rebuild(p, row["move"], row["args"])
    w2 = max(moves.wt(v) for v in X2 + Z2)
    return Child(p.slug, p.sha, row["move"], row["args"], n2, row["k"], w2, tuple(X2), tuple(Z2), row.get("U", 0))


def parents_of(board):
    return {r["slug"]: Parent.from_pool(r) for r in board.parents if r.get("w") is not None}


# ------------------------------------------------------------------------------------------- screen
def screen(cfg, board, shard=0, nshards=1):
    """Run rung 1: a reading below max(min_d, d*) *proves* the child cannot advance, whatever the board does later."""
    K = kit(cfg)
    led = Stage(cfg.work, "screen")
    done = led.done_keys()
    stats = collections.Counter()
    t0 = time.time()
    for p in sorted(parents_of(board).values(), key=lambda p: (p.n, p.slug)):
        if p.n > cfg.n_max or shard_of(p.slug, nshards) != shard or "marker|" + p.slug in done:
            continue
        if cfg.only_parents and p.slug not in cfg.only_parents:
            continue
        for ch in moves.propose(p, set(cfg.lanes), cfg.w_max, stats):
            lc = board.child_locality(ch, K.qldpc_verify)
            ds = board.d_star(ch.n, ch.k, ch.w, lc)
            if ch.ceiling < max(cfg.min_d, ds):
                stats[f"{ch.move} pruned by ceiling"] += 1
                continue
            found, side, wit, secs = _search(K, ch, cfg.screen_trials, cfg.screen_seed)
            pruned = found is not None and found < max(cfg.min_d, ds)
            stats[f"{ch.move} screened"] += 1
            stats[f"{ch.move} {'killed' if pruned else 'survived'} at rung 1"] += 1
            led.append(
                dict(
                    parent=p.slug,
                    parent_sha=p.sha,
                    family=p.family,
                    move=ch.move,
                    args=ch.args,
                    n=ch.n,
                    k=ch.k,
                    w=ch.w,
                    U=ch.ceiling,
                    dstar=ds,
                    locality=lc,
                    trials=cfg.screen_trials,
                    seed=cfg.screen_seed,
                    found=found,
                    side=side,
                    witness=wit,
                    seconds=secs,
                    pruned=bool(pruned),
                    margin=None if found is None else found - ds,
                    board=board.snapshot,
                ),
                shard,
            )
        led.append(dict(parent=p.slug, done=True), shard)
    return dict(stats), round(time.time() - t0)


# ------------------------------------------------------------------------------------------ rescreen
def rescreen(cfg, board, shard=0, nshards=1):
    """Run rung 2 on the rung-1 survivors strictly above d*, with a fresh seed.

    Re-checks that the child rebuilds to the recorded (n, w) and that the rung-1 witness still validates on it.
    """
    K = kit(cfg)
    parents = parents_of(board)
    src = [
        r
        for r in Stage(cfg.work, "screen").read().values()
        if not r.get("done")
        and not r["pruned"]
        and r["margin"] is not None
        and r["margin"] > 0
        and r["found"] >= cfg.rescreen_min_found
    ]
    src = [r for r in src if shard_of(row_key(r), nshards) == shard]
    led = Stage(cfg.work, "rescreen")
    seen = led.done_keys()
    cnt = collections.Counter()
    t0 = time.time()
    for r in sorted(src, key=lambda r: (r["n"], r["parent"], r["move"], canon(r["args"]))):
        if row_key(r) in seen:
            continue
        ch = child_of(parents, r)
        ok = ch.n == r["n"] and ch.w == r["w"]
        if ok and r["witness"] is not None:
            try:
                ok = bool(
                    K.surrogate.validate_logical(
                        _mat(ch.X, ch.n), _mat(ch.Z, ch.n), r["side"], r["found"], r["witness"]
                    )
                )
            except Exception:
                ok = False
        if not ok:
            cnt["mismatch"] += 1
            led.append(dict(parent=r["parent"], move=r["move"], args=r["args"], mismatch=True), shard)
            continue
        f2, side2, wit2, secs = _search(K, ch, cfg.rescreen_trials, cfg.rescreen_seed)
        best = min(x for x in (r["found"], f2) if x is not None)
        pruned = best < max(cfg.min_d, r["dstar"])
        cnt["killed" if pruned else "kept"] += 1
        take2 = f2 is not None and f2 <= r["found"]
        led.append(
            dict(
                parent=r["parent"],
                parent_sha=r["parent_sha"],
                family=r["family"],
                move=r["move"],
                args=r["args"],
                n=r["n"],
                k=r["k"],
                w=r["w"],
                U=r["U"],
                dstar=r["dstar"],
                rung1=dict(trials=r["trials"], seed=r["seed"], found=r["found"]),
                rung2=dict(
                    trials=cfg.rescreen_trials, seed=cfg.rescreen_seed, found=f2, side=side2, witness=wit2, seconds=secs
                ),
                best=best,
                margin=best - r["dstar"],
                pruned=bool(pruned),
                witness=wit2 if take2 else r["witness"],
                witness_side=side2 if take2 else r["side"],
            ),
            shard,
        )
    return dict(cnt), round(time.time() - t0)


# --------------------------------------------------------------------------------------------- plan
def candidates(cfg):
    """Return every unpruned survivor with its best reading.

    That is the rung-2 rows plus the rung-1 rows light enough to skip rung 2. Corrections from the deep ladder
    (a lighter logical found later) lower ``best`` here, so a replan sees them.
    """
    recs = {k: r for k, r in Stage(cfg.work, "rescreen").read().items() if "best" in r and not r["pruned"]}
    for k, a in Stage(cfg.work, "screen").read().items():
        if (
            a.get("done")
            or a["pruned"]
            or a["margin"] is None
            or a["margin"] <= 0
            or a["found"] >= cfg.rescreen_min_found
            or k in recs
        ):
            continue
        recs[k] = dict(a, best=a["found"], witness_side=a["side"], rung2=dict(trials=a["trials"]), pruned=False)
    for k, d in Stage(cfg.work, "deep").read().items():
        cd = d.get("corrected_d") or d.get("new_d")
        if k in recs and cd is not None and cd < recs[k]["best"]:
            recs[k]["best"] = int(cd)
    return recs


def plan(cfg, board):
    """Choose which survivors to gate.

    We submit mutually non-dominating board-advancing codes, so a child the board already
    dominates is dropped, and one that another child's claimed point dominates (n, k, d, w and a cell no looser) is
    deferred behind it. Claimed d is an upper bound, so a deferred child is released when its dominator falls at depth.
    """
    K = kit(cfg)
    parents = parents_of(board)
    pts = []
    for r in candidates(cfg).values():
        ch = child_of(parents, r)
        c = dict(board.point(ch, r["best"], K.qldpc_verify), code_type="CSS")
        if K.frontier.novelty(c, board.entries)["board_advancing"]:
            pts.append((r, c))
    pts.sort(
        key=lambda t: (
            t[1]["n"],
            -t[1]["k"],
            -t[1]["d"],
            t[1]["w"],
            LORD[t[1]["locality_class"]],
            WORD[t[1]["weight_class"]],
        )
    )
    keep, deferred = [], []
    for r, c in pts:
        dom = next(
            (
                kr
                for kr, kc in keep
                if kc["n"] <= c["n"]
                and kc["k"] >= c["k"]
                and kc["d"] >= c["d"]
                and kc["w"] <= c["w"]
                and WORD[kc["weight_class"]] <= WORD[c["weight_class"]]
                and LORD[kc["locality_class"]] <= LORD[c["locality_class"]]
            ),
            None,
        )
        (deferred.append((r, dom)) if dom else keep.append((r, c)))
    total = len(candidates(cfg))
    doc = dict(
        board=board.snapshot,
        total=total,
        board_dominated=total - len(pts),
        gate=[
            dict(
                parent=r["parent"],
                parent_sha=r["parent_sha"],
                family=r["family"],
                move=r["move"],
                args=r["args"],
                n=c["n"],
                k=c["k"],
                d=c["d"],
                w=c["w"],
                cell=[c["weight_class"], c["locality_class"]],
                witness=r["witness"],
                witness_side=r["witness_side"],
                trials=r["rung2"]["trials"],
            )
            for r, c in keep
        ],
        deferred=[
            dict(
                parent=r["parent"],
                move=r["move"],
                args=r["args"],
                d=r["best"],
                dominated_by=dict(parent=d["parent"], move=d["move"], args=d["args"]),
            )
            for r, d in deferred
        ],
    )
    n = len(glob.glob(os.path.join(cfg.work, "plan-*.json"))) + 1
    path = os.path.join(cfg.work, f"plan-{n}.json")  # plans are never overwritten
    json.dump(doc, open(path, "w"))
    return dict(path=path, total=total, board_dominated=doc["board_dominated"], deferred=len(deferred), gate=len(keep))


def latest_plan(cfg):
    paths = sorted(
        glob.glob(os.path.join(cfg.work, "plan-*.json")), key=lambda p: int(re.search(r"plan-(\d+)", p).group(1))
    )
    if not paths:
        raise SystemExit("no plan: run `plan` first")
    return json.load(open(paths[-1]))


# --------------------------------------------------------------------------------------------- gate
def gate(cfg, board, shard=0, nshards=1):
    """Package each planned child, deduplicate it and run the gate without the deep ladder.

    Packaging is the kit's ``make_submission`` with the rung witness passed in; deduplication is against the board and
    open PRs. Staging only.
    """
    K = kit(cfg)
    parents = parents_of(board)
    led = Stage(cfg.work, "gate")
    shelf = os.path.join(cfg.work, "staged")
    os.makedirs(shelf, exist_ok=True)
    seen = led.done_keys()
    index = K.dedup_oracle.combined_index() if hasattr(K.dedup_oracle, "combined_index") else []
    cnt = collections.Counter()
    for g in latest_plan(cfg)["gate"]:
        k = row_key(g)
        if k in seen or shard_of(k, nshards) != shard:
            continue
        t0 = time.time()
        out = dict(
            parent=g["parent"],
            move=g["move"],
            args=g["args"],
            n=g["n"],
            k=g["k"],
            w=g["w"],
            best=g["d"],
            cell=g["cell"],
        )
        try:
            ch = child_of(parents, dict(g, U=0))
            t, q = g["args"]["sector"], g["args"]["q"]
            layout = board.parent_layout(g["parent"])
            coords = [c for i, c in enumerate(layout["coordinates"]) if i != q] if layout else None
            doc = K.submit.make_submission(
                _mat(ch.X, ch.n),
                _mat(ch.Z, ch.n),
                name=f"{g['n']}-{g['k']}-{g['d']}-{g['move']}-{g['parent']}-q{q}",
                construction=(
                    f"{'E-GRAFT' if g['move'] == 'graft' else 'E-PEEL'} q={q} {t} from codes/{g['parent']}.json "
                    "(code-calculus, campaign cc-onestep-ledger-2026-12)"
                ),
                authors=list(cfg.authors),
                family=g["family"],
                witness=dict(
                    side=g["witness_side"],
                    weight=g["d"],
                    support=g["witness"],
                    trials=g["trials"],
                    tool="research/kit/surrogate.distance_rand_witness",
                ),
                trials=cfg.screen_trials,
                seed=cfg.screen_seed,
                coordinates=coords,
                layers=(layout or {}).get("layers") if layout else None,
            )
            out["claimed_d"] = doc["distance"]["d"]
            path = K.coordination.unique_path(
                os.path.join(shelf, f"{doc['n']}-{doc['k']}-{doc['distance']['d']}-{g['parent']}-{g['move']}-q{q}.json")
            )
            errs = K.submit.save_submission(
                doc,
                path,
                spec=dict(
                    parent=g["parent"],
                    parent_sha=g["parent_sha"],
                    move=g["move"],
                    args=g["args"],
                    campaign="cc-onestep-ledger-2026-12",
                ),
            )
            out["path"] = path
            if errs:
                out.update(status="save-errors", errors=[str(e) for e in errs][:5])
            else:
                ident, fail = K.dedup_oracle.identity_doc(doc)
                if ident is None:
                    raise RuntimeError(f"identity failed: {fail}")
                ck = K.dedup_oracle.check(ident, index)
                out["dup_exact"] = [e.get("name") for e in ck["exact"]][:3]
                if ck["exact"]:
                    out["status"] = "duplicate-of"
                else:
                    verdict, vpath = K.coordination.gate_and_record(path, deep=False)
                    nov = (verdict.get("gates") or {}).get("novelty") or {}
                    out.update(
                        status="gated",
                        passed=bool(verdict.get("passed")),
                        board_advancing=bool(nov.get("board_advancing")),
                        dominated_by=nov.get("dominated_by"),
                        verdict=vpath,
                    )
        except K.coordination.PreflightFailure as e:
            out.update(status="preflight-failed", errors=str(e)[:300])
        except Exception as e:  # the ledger records every failure
            out.update(status="error", errors=f"{type(e).__name__}: {e}"[:300])
        out["seconds"] = round(time.time() - t0, 2)
        cnt[out["status"]] += 1
        led.append(out, shard)
    return dict(cnt)


# --------------------------------------------------------------------------------------------- deep
def _lighter_witness(K, row, doc):
    """Return a logical lighter than the claim, from the ladder's reading or the gate's refutation label."""
    v = json.load(open(row["verdict"]))
    dv = v.get("deep_verify") or {}
    if dv.get("witness"):
        return dv["witness"]
    lab = next((x for x in v.get("labels", []) if "witness=" in x), None)
    if lab is None:
        return None
    sup = [int(q) for q in re.search(r"witness=\[([^\]]*)\]", lab).group(1).split(",")]
    HX, HZ = (np.zeros((len(doc["checks"][s]), doc["n"]), dtype=np.int8) for s in ("X", "Z"))
    for M, s in ((HX, "X"), (HZ, "Z")):
        for i, chk in enumerate(doc["checks"][s]):
            M[i, chk] = 1
    side = next(sd for sd in ("X", "Z") if K.surrogate.validate_logical(HX, HZ, sd, len(sup), sup)[0])
    return dict(side=side, weight=len(sup), support=sup)


def _ladder(K, path, cap):
    verdict, vpath = K.coordination.gate_and_record(path, deep=True, trials=cap)
    rec = json.load(open(vpath))
    dv = rec.get("deep_verify") or {}
    nov = (verdict.get("gates") or {}).get("novelty") or {}
    return dict(
        status=dv.get("status"),
        submittable=bool(rec.get("submittable")),
        passed=bool(verdict.get("passed")),
        corrected_d=dv.get("corrected_d"),
        reason=dv.get("reason"),
        rungs=[(x["trials"], x["weight"], round(x.get("seconds", 0), 1)) for x in dv.get("rungs", [])],
        board_advancing=bool(nov.get("board_advancing")),
        dominated_by=(nov.get("dominated_by") or [])[:3],
        verdict=vpath,
    )


def deep(cfg, board, shard=0, nshards=1, full=False, max_restage=3):
    """Run the kit's trial ladder; ``full`` runs the final cap (``deep_cap_full``) on codes that already passed it.

    When a ladder or the gate finds a lighter logical the claim is restaged at the corrected distance, gated again
    (novelty is re-tested at the lower d) and laddered again, up to ``max_restage`` times. One row per child; its
    ``history`` lists each document tried, so a code that fell and stood again is visible as such.
    """
    K = kit(cfg)
    src = Stage(cfg.work, "deep" if full else "gate").read()
    led = Stage(cfg.work, "deepfull" if full else "deep")
    seen = led.done_keys()
    cnt = collections.Counter()
    rows = [
        r
        for r in src.values()
        if (r.get("submittable") if full else r.get("status") == "gated" and r.get("board_advancing"))
    ]
    rows.sort(key=lambda r: ((r.get("claimed_d") or 0) > cfg.low_d, r["n"]))
    for r in rows:
        k = row_key(r)
        if k in seen or shard_of(k, nshards) != shard:
            continue
        t0 = time.time()
        path = r["path"]
        out = dict(
            parent=r["parent"],
            move=r["move"],
            args=r["args"],
            n=r["n"],
            k=r["k"],
            w=r["w"],
            claimed_d=r["claimed_d"],
            history=[],
        )
        try:
            for attempt in range(max_restage + 1):
                doc = json.load(open(path))
                d = doc["distance"]["d"]
                cap = cfg.deep_cap_full if full else (cfg.deep_cap_low if d <= cfg.low_d else cfg.deep_cap_high)
                res = _ladder(K, path, cap)
                out["history"].append(
                    dict(
                        path=path,
                        d=d,
                        cap=cap,
                        **{x: res[x] for x in ("status", "submittable", "corrected_d", "reason")},
                    )
                )
                out.update(res, path=path, cap=cap)
                if res["submittable"] or attempt == max_restage:
                    break
                wit = _lighter_witness(K, res, doc) if res.get("verdict") else None
                if wit is None:
                    break
                path = K.coordination.restage_tightened(path, doc, dict(witness=wit))
                out["new_d"] = json.load(open(path))["distance"]["d"]
        except Exception as e:
            out.update(status="error", errors=f"{type(e).__name__}: {e}"[:300])
        out["seconds"] = round(time.time() - t0, 1)
        cnt["submittable" if out.get("submittable") else out.get("status") or "none"] += 1
        led.append(out, shard)
    return dict(cnt)


# ------------------------------------------------------------------------------------------- finalize
def finalize(cfg, board):
    """Write the set to submit: submittable, board-advancing, then mutually non-dominating (ties keep both).

    The full-ladder rows replace the deep rows where they exist. Cells come from the gate rows (the real class).
    """
    K = kit(cfg)
    cells = {k: r["cell"] for k, r in Stage(cfg.work, "gate").read().items() if r.get("cell")}
    rows = {**Stage(cfg.work, "deep").read(), **Stage(cfg.work, "deepfull").read()}
    full = set(Stage(cfg.work, "deepfull").read())
    pool = {p["slug"]: p for p in board.parents}
    cand = []
    for k, r in rows.items():
        if not (r.get("submittable") and r.get("board_advancing")):
            continue
        doc = json.load(open(r["path"]))
        par = pool[r["parent"]]
        cand.append(
            dict(
                parent=r["parent"],
                move=r["move"],
                args=r["args"],
                n=doc["n"],
                k=doc["k"],
                d=doc["distance"]["d"],
                w=r["w"],
                path=r["path"],
                ladder=r.get("rungs", []),
                family=par["family"],
                cell=cells[k],
                parent_params=[par["n"], par["k"], par["d"], par["w"]],
                parent_name=par["name"],
                full_ladder=k in full,
            )
        )

    def point(c):
        return dict(
            n=c["n"],
            k=c["k"],
            d=c["d"],
            w=c["w"],
            code_type="CSS",
            weight_class=c["cell"][0],
            locality_class=c["cell"][1],
            name=c["path"],
            slug=c["path"],
        )

    final = [c for c in cand if K.frontier.novelty(point(c), [point(o) for o in cand if o is not c])["board_advancing"]]
    final.sort(key=lambda c: (c["n"], c["k"], c["d"]))
    for c in final:
        c["calculus_commit"] = calculus.info().get("commit")
    path = os.path.join(cfg.work, "final_manifest.json")
    json.dump(final, open(path, "w"), indent=1)
    return dict(path=path, candidates=len(cand), final=len(final), full_ladder=sum(c["full_ladder"] for c in final))
