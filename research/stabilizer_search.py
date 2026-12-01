"""Randomized backtracking search for non-CSS stabilizer codes on a 1D/2D grid.

Targets small n, d=3, weight<=4, single-layer honest layouts, g>=1.
Stages nothing by itself; prints found generator sets. Use with make_submission.
"""

import itertools
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "verify"))
import numpy as np
from qldpc_verify import is_css_up_to_local_clifford

N = 8
# positions: 1D line embedded in 2D
POS = [(i, 0) for i in range(N)]
RADIUS = 3.0  # max support diameter
M = 5  # generators => k = N-M = 3
D = 3
WMAX = 4
MAX_TRIALS = 200000


def popcount(x):
    return bin(x).count("1")


def pauli_weight_and_radius(xs, zs):
    sup = [i for i in range(N) if (xs >> i) & 1 or (zs >> i) & 1]
    if not sup:
        return 0, 0.0
    w = len(sup)
    diam = max(math.dist((POS[i]), (POS[j])) for i in sup for j in sup)
    return w, diam


def random_pauli():
    # random support size 2..WMAX
    w = random.randint(2, WMAX)
    sup = random.sample(range(N), w)
    xs = zs = 0
    for i in sup:
        # random non-identity Pauli on i: 1=X,2=Z,3=Y
        t = random.choice([1, 2, 3])
        if t & 1:
            xs |= 1 << i
        if t & 2:
            zs |= 1 << i
    # ensure non-identity
    if xs == 0 and zs == 0:
        return None
    # radius
    _, diam = pauli_weight_and_radius(xs, zs)
    if diam > RADIUS + 1e-9:
        return None
    return xs, zs


def commute(a, b):
    # a,b: (xs,zs)
    xa, za = a
    xb, zb = b
    # symplectic: sum (xa&zb)^(za&xb) mod2
    p = (xa & zb) ^ (za & xb)
    return (popcount(p) % 2) == 0


def to_int(p):
    xs, zs = p
    v = xs | (zs << N)
    return v


def span_membership(vecs, target):
    # vecs: list of ints (2N bits), target int
    # brute force subsets
    m = len(vecs)
    for mask in range(1 << m):
        x = 0
        for i in range(m):
            if (mask >> i) & 1:
                x ^= vecs[i]
        if x == target:
            return True
    return False


def rank_vecs(vecs):
    # gaussian elimination over GF(2) on 2N-bit ints
    basis = []
    for v in vecs:
        x = v
        for b in basis:
            x = min(x, x ^ b)  # not standard; do properly
        # simpler: use bit positions
    # Use standard
    basis = []
    for v in vecs:
        x = v
        for b in basis:
            x = min(x, x ^ b)
        if x:
            basis.append(x)
            basis.sort(reverse=True)
    return len(basis)


def search_one():
    gens = []  # list of (xs,zs)
    gen_ints = []
    trials = 0
    while len(gens) < M and trials < MAX_TRIALS:
        trials += 1
        if trials % 2000 == 0:
            print(f"trials={trials} gens={len(gens)}", flush=True)
        p = random_pauli()
        if p is None:
            continue
        # commute with all
        ok = True
        for g in gens:
            if not commute(p, g):
                ok = False
                break
        if not ok:
            continue
        # independence
        new_int = to_int(p)
        if span_membership(gen_ints, new_int):
            continue
        # add
        gens.append(p)
        gen_ints.append(new_int)
    if len(gens) < M:
        return None, trials
    # distance check: no weight<3 logical
    # build list of all Paulis weight 1,2
    all_ps = []
    for w in (1, 2):
        for sup in itertools.combinations(range(N), w):
            # assign non-identity types
            for types in itertools.product([1, 2, 3], repeat=w):
                xs = zs = 0
                for idx, t in zip(sup, types):
                    if t & 1:
                        xs |= 1 << idx
                    if t & 2:
                        zs |= 1 << idx
                all_ps.append((xs, zs))
    for xs, zs in all_ps:
        # commute with all gens?
        comm = True
        for g in gens:
            if not commute((xs, zs), g):
                comm = False
                break
        if not comm:
            continue
        # not in span?
        if not span_membership(gen_ints, to_int((xs, zs))):
            # found logical weight<3
            return None, trials
    # non-CSS check
    m = len(gens)
    A = np.zeros((m, N), dtype=np.int8)
    B = np.zeros((m, N), dtype=np.int8)
    for i, (xs, zs) in enumerate(gens):
        for q in range(N):
            A[i, q] = (xs >> q) & 1
            B[i, q] = (zs >> q) & 1
    res = is_css_up_to_local_clifford(A, B)
    if res is not None:
        return None, trials  # locally CSS -> reject
    # find witness weight 3
    witness = None
    for sup in itertools.combinations(range(N), 3):
        for types in itertools.product([1, 2, 3], repeat=3):
            xs = zs = 0
            for idx, t in zip(sup, types):
                if t & 1:
                    xs |= 1 << idx
                if t & 2:
                    zs |= 1 << idx
            if xs == 0 and zs == 0:
                continue
            comm = True
            for g in gens:
                if not commute((xs, zs), g):
                    comm = False
                    break
            if not comm:
                continue
            if span_membership(gen_ints, to_int((xs, zs))):
                continue
            witness = (xs, zs, sorted(sup))
            break
        if witness:
            break
    return (gens, witness), trials


def main():
    random.seed(12345)
    found = 0
    total_trials = 0
    attempts = 0
    while found < 5:
        attempts += 1
        if attempts % 10 == 0:
            print(f"attempts={attempts} found={found} total_trials={total_trials}", flush=True)
        res, tr = search_one()
        total_trials += tr
        if res is None:
            continue
        gens, wit = res
        found += 1
        print(f"FOUND #{found} after {total_trials} total trials", flush=True)
        print("generators (xs,zs):")
        for xs, zs in gens:
            print(f"  X={xs:0{N}b} Z={zs:0{N}b}")
        if wit:
            xs, zs, sup = wit
            print(f"witness X={xs} Z={zs} support={sup}")
        print()
    print("done")


if __name__ == "__main__":
    main()
