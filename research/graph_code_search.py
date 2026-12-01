"""Enumerate graph codes on a 2D grid (systematic non-CSS family)."""

import itertools
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "verify"))
import numpy as np
from qldpc_verify import is_css_up_to_local_clifford

# Grid dimensions
ROWS, COLS = 3, 3
N = ROWS * COLS
POS = [(c, r) for r in range(ROWS) for c in range(COLS)]  # (x,y)
# edges: nearest-neighbor pairs (i,j) with i<j
edges = []
for r in range(ROWS):
    for c in range(COLS):
        i = r * COLS + c
        if c + 1 < COLS:
            edges.append((i, i + 1))
        if r + 1 < ROWS:
            edges.append((i, i + COLS))
print("num edges", len(edges))


def idx(r, c):
    return r * COLS + c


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


def gen_for_vertex(v, adj, input_set):
    # generator K_v for non-input v: X_v * prod_{u in N(v)} Z_u
    xs = 1 << v
    zs = 0
    for u in adj[v]:
        zs |= 1 << u
    return xs, zs


def build_code(edge_subset, input_set):
    adj = [[] for _ in range(N)]
    for eidx in edge_subset:
        u, v = edges[eidx]
        adj[u].append(v)
        adj[v].append(u)
    gens = []
    for v in range(N):
        if v in input_set:
            continue
        xs, zs = gen_for_vertex(v, adj, input_set)
        # weight
        # X acts on v and Z on its neighbors; the graph has no self-loops.
        w = popcount(xs | zs)
        if w > 4 or w == 0:
            return None
        gens.append((xs, zs))
    return gens, adj


def radius_of(gens, adj, input_set):
    # radius = max over generators of diameter of support {v} ∪ N(v)
    maxr = 0.0
    for v in range(N):
        if v in input_set:
            continue
        sup = [v] + list(adj[v])
        ps = [POS[q] for q in sup]
        diam = max(math.dist(a, b) for a in ps for b in ps)
        maxr = max(maxr, diam)
    return maxr


def distance_at_least(gens, D):
    gen_ints = [to_int(xs, zs) for xs, zs in gens]
    # check all Paulis of weight < D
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
                    return False  # logical of weight < D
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


def witness(gens, D):
    gen_ints = [to_int(xs, zs) for xs, zs in gens]
    for w in range(D, D + 1):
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
                if span_membership(gen_ints, to_int(xs, zs)):
                    continue
                return xs, zs, sup
    return None


results = []
for k in [2, 3, 4]:
    for edge_subset in itertools.combinations(range(len(edges)), 0):  # placeholder
        pass
    # enumerate all subsets of edges
    for r in range(len(edges) + 1):
        for edge_subset in itertools.combinations(range(len(edges)), r):
            for input_qubits in itertools.combinations(range(N), k):
                input_set = set(input_qubits)
                built = build_code(edge_subset, input_set)
                if built is None:
                    continue
                gens, adj = built
                # weight already checked
                rad = radius_of(gens, adj, input_set)
                if rad > 4.0 + 1e-9:
                    continue
                if not distance_at_least(gens, 3):
                    continue
                if not non_css(gens):
                    continue
                # g
                dclaim = 3
                # try to find actual min distance up to maybe 4? keep 3 as claim if d>=3; witness weight3
                wit = witness(gens, 3)
                if wit is None:
                    # maybe distance >3; skip for now (need witness)
                    continue
                g = k * 3 * 3 / N
                # dominance check against existing records (approx)
                results.append((k, rad, g, edge_subset, sorted(input_set), gens, wit))
                print(f"FOUND k={k} rad={rad:.3f} g={g:.3f} edges={edge_subset} inputs={sorted(input_set)}", flush=True)

print("total found", len(results))
if results:
    # pick highest g
    results.sort(key=lambda x: -x[2])
    r = results[0]
    print("BEST", r[0], r[1], r[2])
    print("gens", r[5])
    print("witness", r[6])
