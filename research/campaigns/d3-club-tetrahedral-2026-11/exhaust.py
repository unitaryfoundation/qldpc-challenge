"""Exact SAT over unit-tetrahedral clusters for a d >= 3 CSS code above the D=3 bar (issue #5840).

Is there one with kd/n >= 1/(2 sqrt 2) beyond Steane?

Clusters: every way of gluing up to T unit regular tetrahedra face to face
that keeps all points >= 1 apart, up to congruence (pairwise-distance
multiset). Checks: all unit 4-cliques, 3-cliques, 2-cliques of the cluster.
Code: X and Z subsets with even pairwise overlaps, every point in an X and a
Z check, and d >= 3 exactly: every pair either split by an opposite-side
check or an own-side stabilizer (encoded with selection variables and XOR
clauses). Rows: at most n - k_min on both sides together (rank <= rows), so
a model is a candidate and k is recomputed exactly; the search then blocks
that model and continues until UNSAT or a code with k >= k_min appears.
"""

import itertools
import json
import math
import os
import sys
import time

import numpy as np
from clusters import base, distance_leq2_free, k_of, reflect, rows_matrix, unit_cliques
from pycryptosat import Solver

BAR = 1 / (2 * math.sqrt(2))
TOL = 1e-6


def canon(points):
    d = sorted(round(float(np.linalg.norm(p - q)), 4) for p, q in itertools.combinations(points, 2))
    return (len(points), tuple(d))


def all_clusters(max_tets):
    """BFS over face gluings; returns {canon: (points, tets)} for 1..max_tets tetrahedra."""
    pts, tets = base()
    seen = {canon(pts): (pts, tets)}
    frontier = [(pts, tets)]
    for _ in range(max_tets - 1):
        nxt = []
        for pts, tets in frontier:
            for t in tets:
                for apex in t:
                    face = [i for i in t if i != apex]
                    q = reflect(pts[apex], *(pts[i] for i in face))
                    if any(np.linalg.norm(q - p) < 1 - TOL for p in pts):
                        continue
                    if any(np.linalg.norm(q - p) < TOL for p in pts):
                        continue
                    new_pts = pts + [q]
                    new_tets = tets + [tuple(face) + (len(pts),)]
                    key = canon(new_pts)
                    if key in seen:
                        continue
                    seen[key] = (new_pts, new_tets)
                    nxt.append((new_pts, new_tets))
        frontier = nxt
    return seen


def solve_cluster(points, d_target=3, time_limit=60.0):
    n = len(points)
    edges, tris, tets = unit_cliques(points)
    shapes = [tuple(s) for s in tets + tris + edges]
    S = len(shapes)
    k_min = math.ceil(BAR * n / d_target - 1e-9)
    max_rows = n - k_min
    if max_rows < 2 or S < 2:
        return {"n": n, "shapes": S, "k_min": k_min, "result": "trivial"}
    var = itertools.count(1)
    x = {s: next(var) for s in shapes}
    z = {s: next(var) for s in shapes}
    sol = Solver(threads=1)
    # commutation: an X shape and a Z shape overlap evenly
    for s in shapes:
        for t in shapes:
            if len(set(s) & set(t)) % 2:
                sol.add_clause([-x[s], -z[t]])
    # coverage
    for p in range(n):
        sol.add_clause([x[s] for s in shapes if p in s])
        sol.add_clause([z[s] for s in shapes if p in s])
    # d >= 3: for each pair (a,b) and each side: split by an opposite check, or an own-side stabilizer
    for a, b in itertools.combinations(range(n), 2):
        for own, opp in ((x, z), (z, x)):
            split = next(var)  # split <-> OR of opp shapes containing exactly one of a, b
            splitters = [opp[s] for s in shapes if (a in s) != (b in s)]
            sol.add_clause([-split] + splitters)
            for v in splitters:
                sol.add_clause([split, -v])
            stab = next(var)
            # selection y_s <= own_s, XOR over shapes containing p of y_s == [p in {a,b}] when stab
            y = {s: next(var) for s in shapes}
            for s in shapes:
                sol.add_clause([-y[s], own[s]])
            for p in range(n):
                members = [y[s] for s in shapes if p in s]
                rhs = p in (a, b)
                # stab -> XOR(members) == rhs : encode via an aux g with g <-> XOR(members), then (-stab or g==rhs)
                g = next(var)
                sol.add_xor_clause(members + [g], False)  # XOR(members) xor g = 0  -> g = XOR(members)
                sol.add_clause([-stab, g if rhs else -g])
            sol.add_clause([split, stab])
    # row budget: at most max_rows shapes chosen on both sides together (rank <= rows)
    from pysat.card import CardEnc, EncType

    chosen = [x[s] for s in shapes] + [z[s] for s in shapes]
    top = next(var)
    card = CardEnc.atmost(lits=chosen, bound=max_rows, top_id=top, encoding=EncType.seqcounter)
    for cl in card.clauses:
        sol.add_clause(cl)
    var = itertools.count(max(card.nv, top) + 1)
    t0 = time.time()
    best = None
    models = 0
    while time.time() - t0 < time_limit:
        sat, model = sol.solve()
        if not sat:
            return {
                "n": n,
                "shapes": S,
                "k_min": k_min,
                "result": "unsat",
                "models": models,
                "best": best,
                "seconds": round(time.time() - t0, 1),
            }
        X = [s for s in shapes if model[x[s]]]
        Z = [s for s in shapes if model[z[s]]]
        HX, HZ = rows_matrix(X, n), rows_matrix(Z, n)
        k = k_of(HX, HZ)
        models += 1
        assert distance_leq2_free(HX, HZ), "encoding error: a model has a weight <= 2 logical"
        if best is None or k > best["k"]:
            best = {"k": k, "X": X, "Z": Z}
        if k >= k_min:
            return {
                "n": n,
                "shapes": S,
                "k_min": k_min,
                "result": "found",
                "k": k,
                "X": X,
                "Z": Z,
                "models": models,
                "seconds": round(time.time() - t0, 1),
            }
        # block this exact model (both sides)
        sol.add_clause(
            [-x[s] if model[x[s]] else x[s] for s in shapes] + [-z[s] if model[z[s]] else z[s] for s in shapes]
        )
    return {
        "n": n,
        "shapes": S,
        "k_min": k_min,
        "result": "timeout",
        "models": models,
        "best": best,
        "seconds": round(time.time() - t0, 1),
    }


if __name__ == "__main__":
    max_tets = int(sys.argv[1])
    limit = float(sys.argv[2]) if len(sys.argv) > 2 else 60
    clusters = all_clusters(max_tets)
    print(f"{len(clusters)} clusters up to {max_tets} tetrahedra", flush=True)
    out = []
    for key, (pts, tets) in sorted(clusters.items(), key=lambda kv: kv[0][0]):
        res = solve_cluster(pts, time_limit=limit)
        res["tets_glued"] = len(tets)
        res["points"] = [list(map(float, p)) for p in pts]
        out.append(res)
        flag = res["result"]
        if flag == "found":
            flag += f" k={res['k']}"
        elif res.get("best"):
            flag += f" (best k {res['best']['k']})"
        print(
            f"  n={res['n']:2d} tets={len(tets)} shapes={res['shapes']:3d} k_min={res['k_min']}: "
            f"{flag} {res.get('seconds', '')}s",
            flush=True,
        )
    out_dir = sys.argv[3] if len(sys.argv) > 3 else os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(out_dir, f"exhaust-T{max_tets}.json"), "w") as f:
        json.dump(out, f, indent=1)
