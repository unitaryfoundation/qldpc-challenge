"""Upper bound on the distance of any finite D-dimensional Layer code.

Claim tested: does a Layer code (arXiv:2612.02151) or its Cartesian nesting
(arXiv:2612.02133) fit under the verifier's n <= 1000 cap with a distance that
clears the board bar?  This script answers with a bound that does not depend on
the unpublished constant in d(Theta) = Omega(L) d(C).

Two ingredients, both from the papers:

1. Qubit count (Eq. 254 of arXiv:2612.02151), exact:

       N = sum_x E_x(L_Z) + sum_z E_z(L_X) + n [ L_X L_Z + (L_X-1)(L_Z-1) ]

   with E_s(T) = T e_s + (T-1) v_s + b_s - e_s >= 0 and L_X, L_Z >= max_j L_j
   = L = n^(1/(D-2)).  Dropping the check-layer sums is a *lower* bound:

       N >= n [ L^2 + (L-1)^2 ]                                   (A)

2. Distance ceiling: the Layer code is the input code C concatenated with a
   surface-code patch in a lattice-surgery realisation, so a logical wraps one
   patch of side at most max(L_X, L_Z) once per input-qubit layer:

       d <= d(C) * max(L_X, L_Z) =: d(C) * Ls                     (B)

(A) and (B) together bound d in terms of N, n and d(C) alone.  For each board
input and each D we pack Ls up to the cap, compute the largest admissible
distance, and compare it with the board bar at (N, k, w) where w = 3(D-1) is
the Layer-code check weight (Theorem 36).

Run from the repository root:

    .venv/bin/python research/campaigns/layer-nesting-2612/ceiling.py
"""

import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "research", "kit"), os.path.join(ROOT, "research"), os.path.join(ROOT, "verify")]

from board_bar import bar, load_board  # noqa: E402

N_CAP = 1000  # verify/qldpc_verify.py MAX_N
HERE = os.path.dirname(os.path.abspath(__file__))


def lower_bound_N(n, ls):
    """Eq. (A): the qubit-layer part of Eq. (254), which is a lower bound."""
    return n * (ls * ls + (ls - 1) * (ls - 1))


def largest_patch(n, dim):
    """Largest Ls with lower_bound_N(n, Ls) <= N_CAP, floored at L."""
    l_min = n ** (1.0 / (dim - 2))
    lo, hi = l_min, l_min
    while lower_bound_N(n, hi) <= N_CAP:
        hi *= 1.5
        if hi > 10 * N_CAP:
            break
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if lower_bound_N(n, mid) <= N_CAP:
            lo = mid
        else:
            hi = mid
    return lo


def evaluate(board):
    css = [e for e in board if e[4] == "CSS"]
    rows = []
    for n, k, d, w, _, name in css:
        if k < 1 or d < 2 or n < 3:
            continue
        for dim in (3, 4, 5, 6):
            ls = largest_patch(n, dim)
            if ls < 1:
                continue
            N = int(lower_bound_N(n, ls))
            if N > N_CAP:
                continue
            d_ceiling = ls * d  # Eq. (B), constant 1
            w_out = 3 * (dim - 1)  # Theorem 36
            threshold, setters = bar(board, N, k, w_out)
            rows.append(
                {
                    "D": dim,
                    "n_in": n,
                    "k": k,
                    "d_in": d,
                    "N": N,
                    "Ls": round(ls, 3),
                    "w_out": w_out,
                    "d_ceiling": round(d_ceiling, 1),
                    "bar": threshold,
                    "margin": round(d_ceiling - threshold, 1),
                    "multiplier_needed": round(threshold / d_ceiling, 2),
                    "bar_setter": (setters[0][:40] if setters else None),
                    "input": name[:40],
                }
            )
    return rows


def main():
    board = load_board(ROOT)
    rows = evaluate(board)
    rows.sort(key=lambda r: r["multiplier_needed"])
    clearing = [r for r in rows if r["margin"] > 0]
    best_per_cell = {}
    for r in rows:
        key = f"D{r['D']}-k{r['k']}-w{r['w_out']}"
        if key not in best_per_cell or r["multiplier_needed"] < best_per_cell[key]["multiplier_needed"]:
            best_per_cell[key] = r
    result = {
        "configurations": len(rows),
        "clearing_bar": len(clearing),
        "min_multiplier_needed": rows[0]["multiplier_needed"] if rows else None,
        "best_per_cell": {k: best_per_cell[k] for k in sorted(best_per_cell)},
        "closest": rows[:15],
    }
    with open(os.path.join(HERE, "ceiling.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
        f.write("\n")

    print(f"configurations under the n<={N_CAP} cap: {len(rows)}")
    print(f"clearing the bar at the concatenation distance: {len(clearing)}")
    print(f"smallest multiplier over d_in*Ls that would be needed: {result['min_multiplier_needed']}")
    print()
    print(f"{'need':>6} {'D':>2} {'nin':>4} {'k':>3} {'din':>3} {'N':>5} {'Ls':>6} {'dceil':>6} {'bar':>4}  input")
    for r in rows[:12]:
        print(
            f"{r['multiplier_needed']:6.2f} {r['D']:2d} {r['n_in']:4d} "
            f"{r['k']:3d} {r['d_in']:3d} {r['N']:5d} {r['Ls']:6.2f} "
            f"{r['d_ceiling']:6.1f} {r['bar']:4d}  {r['input']}"
        )
    return result


if __name__ == "__main__":
    main()
