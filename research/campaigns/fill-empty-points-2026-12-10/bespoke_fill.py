#!/usr/bin/env python3
"""Bespoke filler search for the CSS board's empty (n, k) points.

Campaign: research/campaigns/fill-empty-points-2026-12-10 (unattended
autoresearch: stage under research/candidates/, never write codes/).

For each eligible empty point the route table fixes the bar a filler must
clear to advance the board: some route (d, w_max) with a filler whose
distance >= d and whose heaviest check row <= w_max. This script searches
directly for a coupled CSS construction at the point within that weight
budget, verifies every condition the gate checks (commutation, ranks/k,
both-side column coverage -> d >= 2, Tanner connectivity -> not a direct
sum), computes per-side lightest-logical witnesses, and stages gate-ready
documents for the survivors.

Construction family ("parity glue"):
  - the X side is a rows that are unions of whole blocks (a chain of
    block-pair rows plus one block row when the weights allow, otherwise
    plain block rows), so every Z row that is even on each block commutes
    with the whole X side;
  - the Z side is b independent even-per-block rows (block rows, pairs, and
    cross-block rows for connectivity) chosen to cover every column;
  - full column coverage on both sides proves there is no weight-1 logical,
    so d >= 2; the lightest logical on each side is then measured exactly up
    to weight 3 (column-class pairs and a pair-sum dictionary for triples)
    and beyond that left to the packaging search's honest upper bound.
"""

import itertools
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))  # campaign/<id>/.. -> repo root? no:
# this file sits at <repo>/research/campaigns/<id>/bespoke_fill.py
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "research", "kit"), os.path.join(ROOT, "verify")]

from prescreen import block_structure  # noqa: E402

ROUTE_TABLE = "/tmp/opencode/boardq/route_table_all126.json"
AUTHOR = "@mathysrennela"
MODEL = "GLM-5.3-Flash"
FAMILY = "other"


# ---------------------------------------------------------------- GF(2) utils
def rref(M):
    """Return (R, rank, pivots) for the mod-2 RREF of M."""
    R = (np.asarray(M, dtype=np.uint8) % 2).copy()
    m, n = R.shape
    r = 0
    piv = []
    for c in range(n):
        if r >= m:
            break
        nz = np.nonzero(R[r:, c])[0]
        if nz.size == 0:
            continue
        p = r + int(nz[0])
        if p != r:
            R[[r, p]] = R[[p, r]]
        rows = np.nonzero(R[:, c])[0]
        for i in rows:
            if i != r:
                R[i] ^= R[r]
        piv.append(c)
        r += 1
    return R, r, piv


def rank(M):
    return rref(M)[1]


def in_rowspace(R, piv, v):
    """Return whether V lies in the row space of the RREF R."""
    v = (np.asarray(v, dtype=np.uint8) % 2).copy()
    for i, c in enumerate(piv):
        if v[c]:
            v ^= R[i]
    return not v.any()


def tanner_components(HX, HZ):
    """Return the number of connected components of the Tanner graph."""
    n = HX.shape[1]
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        x, y = find(x), find(y)
        if x != y:
            parent[x] = y

    for H in (HX, HZ):
        for row in H:
            qs = np.nonzero(row)[0]
            for q in qs[1:]:
                union(int(qs[0]), int(q))
    return len({find(q) for q in range(n)})


def random_partition(n, parts, lo, hi, rng):
    """Random sizes: `parts` values in [lo, hi] summing to n, or None."""
    if parts * lo > n or parts * hi < n:
        return None
    sizes = [lo] * parts
    left = n - parts * lo
    while left > 0:
        i = rng.integers(parts)
        room = hi - sizes[i]
        if room <= 0:
            continue
        give = int(rng.integers(1, min(room, left) + 1))
        sizes[i] += give
        left -= give
    return sizes


# ------------------------------------------------------------------ witnesses
def lightest_logical_exact(HA, HB, max_w=2):
    """Return the lightest A-side logical, exhaustively up to max_w.

    Min weight over ker(HB) excluding rows(HA), searched exhaustively
    (None, None) when nothing at weight <= max_w was found. ker(HB) holds
    the vectors v with HB v = 0, i.e. v supported where columns cancel.
    """
    n = HA.shape[1]
    # weight 1: zero columns of HB
    zero_cols = [q for q in range(n) if HB[:, q].sum() == 0]
    R, r, piv = rref(HA)
    for q in zero_cols:
        if not in_rowspace(R, piv, np.eye(n, dtype=np.uint8)[q]):
            return 1, [q]
    # weight 2: equal column pairs of HB, grouped by column class
    _, inv = np.unique(HB.T, axis=0, return_inverse=True)
    classes = {}
    for q, c in enumerate(inv):
        classes.setdefault(int(c), []).append(q)
    for c, qs in classes.items():
        if len(qs) < 2:
            continue
        for i, j in itertools.combinations(qs, 2):
            v = np.zeros(n, dtype=np.uint8)
            v[i] = v[j] = 1
            if not in_rowspace(R, piv, v):
                return 2, [i, j]
    if max_w < 3:
        return None, None
    # weight 3: pair-sum dictionary over HB columns (packed-bit keys)
    cols = HB.T
    packed = np.packbits(cols, axis=1)
    pairmap = {}
    for i, j in itertools.combinations(range(n), 2):
        key = int.from_bytes(np.bitwise_xor(packed[i], packed[j]).tobytes(), "big")
        pairmap.setdefault(key, []).append((i, j))
    for ell in range(n):
        key = int.from_bytes(packed[ell].tobytes(), "big")
        for i, j in pairmap.get(key, ()):
            if ell in (i, j):
                continue
            v = np.zeros(n, dtype=np.uint8)
            v[i] = v[j] = v[ell] = 1
            if not in_rowspace(R, piv, v):
                return 3, [i, j, ell]
    return None, None


def both_sides_lightest(HX, HZ, max_w=3):
    wx, xwit = lightest_logical_exact(HX, HZ, max_w)  # X logicals: ker(HZ)\rows(HX)
    wz, zwit = lightest_logical_exact(HZ, HX, max_w)
    return wx, xwit, wz, zwit


# --------------------------------------------------------------- construction
def build_U(sizes, wcap, rng):
    """Build the chunk-union X checks.

    Try the connected chain design, else singletons. Returns
    """
    a = len(sizes)
    # blocks as column sets
    bounds = np.cumsum([0] + list(sizes))
    blocks = [list(range(bounds[i], bounds[i + 1])) for i in range(a)]
    orders = []
    idx = sorted(range(a), key=lambda i: -sizes[i])
    # alternating large/small orders keep adjacent sums small
    orders.append(idx)
    alt = []
    lo, hi = 0, len(idx) - 1
    while lo <= hi:
        alt.append(idx[hi])
        if lo != hi:
            alt.append(idx[lo])
        lo += 1
        hi -= 1
    orders.append(alt)
    rng_order = list(range(a))
    rng.shuffle(rng_order)
    orders.append(rng_order)
    for order in orders:
        rows = []
        ok = True
        for t in range(a - 1):
            i, j = order[t], order[t + 1]
            if sizes[i] + sizes[j] > wcap:
                ok = False
                break
            sup = list(blocks[i]) + list(blocks[j])
            rows.append(sup)
        if not ok:
            continue
        rows.append(list(blocks[order[-1]]))  # rank fix: the last block alone
        HX = np.zeros((a, sum(sizes)), dtype=np.uint8)
        for r, sup in enumerate(rows):
            HX[r, sup] = 1
        assert rank(HX) == a
        return HX, True
    # fallback: singletons (disconnected; V must cross-connect)
    HX = np.zeros((a, sum(sizes)), dtype=np.uint8)
    for i, b in enumerate(blocks):
        HX[i, b] = 1
    return HX, False


def build_V(n, sizes, b, HX, wcap, rng, tries=400):
    """Build b independent even-per-block rows at rank exactly b.

    The rows have weight <= wcap, cover all n columns, and are
    Tanner-connected with HX.

    Assembly is rank-aware: rows are added only while the running rank stays
    at or below b, span-membership rows are preferred when they cover what is
    needed, and cross-block rows (required when HX is a disconnected singleton
    design) are placed first so they do their share of the covering.
    """
    a = len(sizes)
    bounds = np.cumsum([0] + list(sizes))
    blocks = [list(range(bounds[i], bounds[i + 1])) for i in range(a)]
    R_U, r_U, piv_U = rref(HX)
    assert r_U == a
    hx_connected = tanner_components(HX, np.zeros((1, n), dtype=np.uint8)) == 1
    need_cross = 0 if hx_connected else a - 1
    if b < need_cross:
        return None

    def rows_to_mat(rows):
        M = np.zeros((len(rows), n), dtype=np.uint8)
        for i, sup in enumerate(rows):
            M[i, sup] = 1
        return M

    for _ in range(tries):
        rows = []
        covered = np.zeros(n, dtype=bool)
        span = np.zeros((0, n), dtype=np.uint8)
        r_span, piv_span = 0, []

        def try_add(sup):
            """Add the row if it keeps rank <= b, preferring span members.

            Span members cannot raise the rank. Returns True when the row
            landed.
            """
            nonlocal span, r_span, piv_span
            v = np.zeros(n, dtype=np.uint8)
            v[sup] = 1
            if in_rowspace(span, piv_span, v):
                rows.append(sup)
                covered[sup] = True
                return True
            if r_span < b:
                rows.append(sup)
                covered[sup] = True
                span, r_span, piv_span = rref(rows_to_mat(rows))
                return True
            return False

        # 1. cross rows: random spanning tree over the blocks; each row joins
        #    a new block to an earlier one, with even halves on both sides
        ok = True
        if not hx_connected:
            order = list(range(a))
            rng.shuffle(order)
            for t in range(1, a):
                j = order[t]
                u = order[int(rng.integers(t))]
                sj, su = sizes[j], sizes[u]
                # attached block: prefer covering it fully when even and cheap
                gj_full = sj - sj % 2
                gj = min(gj_full, wcap - 2) if rng.integers(2) or gj_full > wcap - 2 else 2
                gj = max(2, gj)
                if gj % 2:
                    gj -= 1  # even-per-block: an odd half breaks commutation
                if gj < 2:
                    ok = False
                    break
                g0_max = min(su - su % 2, wcap - gj)
                if g0_max < 2:
                    ok = False
                    break
                gu = int(rng.integers(1, g0_max // 2 + 1)) * 2
                sup = [int(q) for q in rng.choice(np.arange(bounds[j], bounds[j] + sj), size=gj, replace=False)]
                sup += [int(q) for q in rng.choice(np.arange(bounds[u], bounds[u] + su), size=gu, replace=False)]
                if not try_add(sup):
                    ok = False
                    break
        if not ok:
            continue

        # 2. coverage: finish every block (odd blocks need two rows)
        ok = True
        for j in range(a):
            s = sizes[j]
            missing = [q for q in blocks[j] if not covered[q]]
            if not missing:
                continue
            if len(missing) == s and s % 2 == 0 and s <= wcap:
                if try_add(list(blocks[j])):
                    continue
                # fall through: the whole-block row was rejected (rank cap);
                # smaller even subsets may still land
            # even-subset rows until the block is covered
            for _ in range(60):
                missing = [q for q in blocks[j] if not covered[q]]
                if not missing:
                    break
                m = int(rng.integers(1, min(len(missing), wcap) + 1))
                m -= m % 2  # even size
                if m == 0:
                    m = 2
                qs = list(rng.choice(missing, size=min(m, len(missing)), replace=False))
                if len(qs) % 2:
                    # pull in one already-covered q to keep even weight
                    done = [q for q in blocks[j] if covered[q]]
                    if not done:
                        ok = False
                        break
                    qs.append(int(rng.choice(done)))
                if not try_add([int(q) for q in qs]):
                    continue
            if [q for q in blocks[j] if not covered[q]]:
                ok = False
                break
        if not ok:
            continue

        # 3. rank fill with random pairs
        guard = 0
        while r_span < b and guard < 4000:
            guard += 1
            j = int(rng.integers(a))
            base = bounds[j]
            qs = rng.choice(np.arange(base, base + sizes[j]), size=2, replace=False)
            sup = [int(q) for q in qs]
            v = np.zeros(n, dtype=np.uint8)
            v[sup] = 1
            if in_rowspace(span, piv_span, v):
                continue
            rows.append(sup)
            span, r_span, piv_span = rref(rows_to_mat(rows))
        if r_span != b:
            continue

        # 4. coverage must be complete at rank b (span members only now)
        for j in range(a):
            for _ in range(40):
                missing = [q for q in blocks[j] if not covered[q]]
                if not missing:
                    break
                cand = None
                for _ in range(30):
                    base = bounds[j]
                    qs = rng.choice(np.arange(base, base + sizes[j]), size=2, replace=False)
                    sup = [int(q) for q in qs]
                    if any(q in missing for q in sup):
                        v = np.zeros(n, dtype=np.uint8)
                        v[sup] = 1
                        if in_rowspace(span, piv_span, v):
                            cand = sup
                            break
                if cand is None or not try_add(cand):
                    break
            if [q for q in blocks[j] if not covered[q]]:
                ok = False
                break
        if not ok:
            continue

        HV = rows_to_mat(rows)
        if not HV.sum(axis=0).astype(bool).all():
            continue
        if HV.max() > wcap or rank(HV) != b:
            continue
        if (HX @ HV.T % 2).any() or tanner_components(HX, HV) != 1:
            continue
        # the stabilizer GROUP must not split: a connected generator graph is
        # not enough -- the row spaces can still decompose along a coarser
        # partition (caught at packaging as a direct sum, issue #3620)
        if not block_structure(HX, HV)["connected"]:
            continue
        return HV
    return None


def attempt(n, k, wcap, rng, deadline):
    """Search one (n, k, wcap) point. Returns (HX, HV) or None."""
    for a in range(1, n - k):
        if time.time() > deadline:
            return None
        b = n - k - a
        if b < 1:
            continue
        lo_parts = math.ceil(n / wcap)
        if a < lo_parts or a > n // 2:
            continue
        for _ in range(60):
            if time.time() > deadline:
                return None
            sizes = random_partition(n, a, 2, wcap, rng)
            if sizes is None:
                continue
            HX, hx_connected = build_U(sizes, wcap, rng)
            HV = build_V(n, sizes, b, HX, wcap, rng)
            if HV is None:
                continue
            if tanner_components(HX, HV) != 1:
                continue
            return HX, HV
    return None


# -------------------------------------------------------------------- driver
def main():
    routes = json.load(open(ROUTE_TABLE))
    only = sys.argv[1:] if len(sys.argv) > 1 else None
    rng = np.random.default_rng(20261210)
    results = []
    # resume: keep advancing constructions from earlier runs
    out_path = os.path.join(HERE, "bespoke_attempts.json")
    if os.path.exists(out_path):
        try:
            prev = json.load(open(out_path))
            # keep only advancing records whose stabilizer group does not
            # split -- the split ones are refused at packaging (issue #3620)
            results = [
                r
                for r in prev
                if r.get("ok")
                and r.get("advances")
                and block_structure(np.array(r["HX"], dtype=np.uint8) % 2, np.array(r["HZ"], dtype=np.uint8) % 2)[
                    "connected"
                ]
            ]
        except Exception:  # noqa: BLE001
            results = []
    done_points = {r["point"] for r in results}
    for key, rts in sorted(routes.items()):
        if not rts or key in done_points:
            continue
        n, k = (int(x) for x in key.split("-"))
        if only and key not in only:
            continue
        # one attempt per distinct weight cap, cheapest first; a construction
        # advances iff some route admits its (d_found, w): d_route <= d_found
        # and w <= w_max -- checked globally, not per route.
        wcaps = sorted({min(32, w_max) for (_, w_max, _) in rts if w_max >= 2})
        for wcap in wcaps:
            t0 = time.time()
            budget = min(20.0, 4.0 + n / 40.0)
            got = attempt(n, k, wcap, rng, time.time() + budget)
            if got is None:
                print(f"  miss [[{n},{k}]] wcap={wcap}", flush=True)
                continue
            HX, HV = got
            wu, wz = int(HX.sum(axis=1).max()), int(HV.sum(axis=1).max())
            wx, xwit, wz2, zwit = both_sides_lightest(HX, HV, max_w=3)
            d_found = min([w for w in (wx, wz2) if w is not None] or [99])
            w = max(wu, wz)
            # no honest claim at weight <= 3: drop the construction (packaging
            # would claim some sampled upper bound we have not measured here)
            if d_found == 99:
                print(f"  built [[{n},{k}]] but no witness <= 3; dropped", flush=True)
                continue
            advances = any(d_route <= d_found and w <= w_max for (d_route, w_max, _) in rts)
            rec = {
                "point": key,
                "route": [r0[:2] for r0 in rts if r0[0] <= d_found and r0[1] >= w][:1] or [rts[0][:2]],
                "ok": True,
                "n": n,
                "k": k,
                "a": HX.shape[0],
                "b": HV.shape[0],
                "w_x": wu,
                "w_z": wz,
                "w": w,
                "wx": wx,
                "wz": wz2,
                "d": d_found,
                "xwit": xwit,
                "zwit": zwit,
                "advances": bool(advances),
                "seconds": round(time.time() - t0, 1),
                "HX": HX.tolist(),
                "HZ": HV.tolist(),
            }
            results.append(rec)
            print(f"  built [[{n},{k}]] d={d_found} w={w} advancing={advances}", flush=True)
            # persist incrementally so a restart resumes
            with open(out_path, "w") as f:
                json.dump(results, f)
            if advances:
                break
    with open(out_path, "w") as f:
        json.dump(results, f)
    ok = [r for r in results if r.get("advances")]
    print(f"advancing constructions: {len(ok)}")
    for r in ok:
        print(f"  [[{r['n']},{r['k']},d>={r['d']}]] w={r['w']}")
    print("(misses are in the run log only; successes are persisted above)")


if __name__ == "__main__":
    main()
