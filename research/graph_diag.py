import itertools
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "verify"))
import numpy as np
from qldpc_verify import is_css_up_to_local_clifford

ROWS, COLS = 3, 3
N = ROWS * COLS
POS = [(c, r) for r in range(ROWS) for c in range(COLS)]
edges = []
for r in range(ROWS):
    for c in range(COLS):
        i = r * COLS + c
        if c + 1 < COLS:
            edges.append((i, i + 1))
        if r + 1 < ROWS:
            edges.append((i, i + COLS))
        if r + 1 < ROWS and c + 1 < COLS:
            edges.append((i, i + COLS + 1))


def popcount(x):
    return bin(x).count("1")


def commute(a, b):
    xa, za = a
    xb, zb = b
    p = (xa & zb) ^ (za & xb)
    return (popcount(p) % 2) == 0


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


def to_int(xs, zs):
    return xs | (zs << N)


def build(edge_subset, input_set):
    adj = [[] for _ in range(N)]
    for eidx in edge_subset:
        u, v = edges[eidx]
        adj[u].append(v)
        adj[v].append(u)
    gens = []
    for v in range(N):
        if v in input_set:
            continue
        xs = 1 << v
        zs = 0
        for u in adj[v]:
            zs |= 1 << u
        w = popcount(xs | zs)
        if w > 4 or w == 0:
            return None
        gens.append((xs, zs))
    return gens, adj


def radius(gens, adj, input_set):
    maxr = 0.0
    for v in range(N):
        if v in input_set:
            continue
        sup = [v] + list(adj[v])
        ps = [POS[q] for q in sup]
        diam = max(math.dist(a, b) for a in ps for b in ps)
        maxr = max(maxr, diam)
    return maxr


def dist_ok(gens, D):
    gen_ints = [to_int(xs, zs) for xs, zs in gens]
    for w in range(1, D):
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
                for g in gens:
                    if not commute((xs, zs), g):
                        comm = False
                        break
                if not comm:
                    continue
                if not span_membership(gen_ints, to_int(xs, zs)):
                    return False
    return True


def non_css(gens):
    m = len(gens)
    A = np.zeros((m, N), dtype=np.int8)
    B = np.zeros((m, N), dtype=np.int8)
    for i, (xs, zs) in enumerate(gens):
        for q in range(N):
            A[i, q] = (xs >> q) & 1
            B[i, q] = (zs >> q) & 1
    return is_css_up_to_local_clifford(A, B) is None


random.seed(1)
counts = {"total": 0, "weight": 0, "radius": 0, "dist": 0, "noncss": 0}
for it in range(200000):
    r = random.randint(1, len(edges))
    edge_subset = random.sample(range(len(edges)), r)
    k = random.choice([2, 3, 4])
    input_set = set(random.sample(range(N), k))
    built = build(edge_subset, input_set)
    if built is None:
        continue
    gens, adj = built
    counts["total"] += 1
    rad = radius(gens, adj, input_set)
    if rad > 4.0 + 1e-9:
        counts["radius"] += 1
        continue
    if not dist_ok(gens, 3):
        counts["dist"] += 1
        continue
    if not non_css(gens):
        counts["noncss"] += 1
        continue
    counts["weight"] += 1  # all passed
print(counts)
