"""Deterministic backtracking search for non-CSS stabilizer codes."""

import itertools
import math
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "verify"))
import numpy as np
from qldpc_verify import is_css_up_to_local_clifford

N = 8
POS = [(i, 0) for i in range(N)]
RADIUS = 3.0
M = 5  # k = N-M = 3
D = 3
WMAX = 4
TIME_LIMIT = 300


def popcount(x):
    return bin(x).count("1")


def weight_radius(xs, zs):
    sup = [i for i in range(N) if (xs >> i) & 1 or (zs >> i) & 1]
    if not sup:
        return 0, 0.0
    diam = max(math.dist(POS[i], POS[j]) for i in sup for j in sup)
    return len(sup), diam


def commute(a, b):
    xa, za = a
    xb, zb = b
    p = (xa & zb) ^ (za & xb)
    return (popcount(p) % 2) == 0


def to_int(p):
    xs, zs = p
    return xs | (zs << N)


def span_membership(vecs, target):
    m = len(vecs)
    for mask in range(1 << m):
        x = 0
        for i in range(m):
            if (mask >> i) & 1:
                x ^= vecs[i]
        if x == target:
            return True
    return False


# precompute valid paulis
valid = []
for w in range(2, WMAX + 1):
    for sup in itertools.combinations(range(N), w):
        for types in itertools.product([1, 2, 3], repeat=w):
            xs = zs = 0
            for idx, t in zip(sup, types):
                if t & 1:
                    xs |= 1 << idx
                if t & 2:
                    zs |= 1 << idx
            if xs == 0 and zs == 0:
                continue
            _, diam = weight_radius(xs, zs)
            if diam > RADIUS + 1e-9:
                continue
            valid.append((xs, zs))
# dedup
seen = set()
uniq = []
for p in valid:
    key = to_int(p)
    if key in seen:
        continue
    seen.add(key)
    uniq.append(p)
valid = uniq
print("num valid paulis", len(valid), flush=True)


# map for quick commute
def backtrack(chosen, chosen_ints, start_idx, deadline):
    if time.time() > deadline:
        return None
    if len(chosen) == M:
        # distance check
        for w in (1, 2):
            for sup in itertools.combinations(range(N), w):
                for types in itertools.product([1, 2, 3], repeat=w):
                    xs = zs = 0
                    for idx, t in zip(sup, types):
                        if t & 1:
                            xs |= 1 << idx
                        if t & 2:
                            zs |= 1 << idx
                    if xs == 0 and zs == 0:
                        continue
                    comm = True
                    for g in chosen:
                        if not commute((xs, zs), g):
                            comm = False
                            break
                    if not comm:
                        continue
                    if not span_membership(chosen_ints, to_int((xs, zs))):
                        return None  # low logical
        # non-CSS check
        m = len(chosen)
        A = np.zeros((m, N), dtype=np.int8)
        B = np.zeros((m, N), dtype=np.int8)
        for i, (xs, zs) in enumerate(chosen):
            for q in range(N):
                A[i, q] = (xs >> q) & 1
                B[i, q] = (zs >> q) & 1
        if is_css_up_to_local_clifford(A, B) is not None:
            return None
        # witness
        wit = None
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
                for g in chosen:
                    if not commute((xs, zs), g):
                        comm = False
                        break
                if not comm:
                    continue
                if span_membership(chosen_ints, to_int((xs, zs))):
                    continue
                wit = (xs, zs, sup)
                break
            if wit:
                break
        return (list(chosen), wit)
    for i in range(start_idx, len(valid)):
        p = valid[i]
        # commute
        ok = True
        for g in chosen:
            if not commute(p, g):
                ok = False
                break
        if not ok:
            continue
        ni = to_int(p)
        if span_membership(chosen_ints, ni):
            continue
        chosen.append(p)
        chosen_ints.append(ni)
        res = backtrack(chosen, chosen_ints, i + 1, deadline)
        if res is not None:
            return res
        chosen.pop()
        chosen_ints.pop()
    return None


def main():
    deadline = time.time() + TIME_LIMIT
    res = backtrack([], [], 0, deadline)
    if res is None:
        print("no solution found")
    else:
        chosen, wit = res
        print("FOUND")
        for xs, zs in chosen:
            print(f"  X={xs:0{N}b} Z={zs:0{N}b}")
        if wit:
            xs, zs, sup = wit
            print(f"witness X={xs} Z={zs} support={sup}")


if __name__ == "__main__":
    main()
