"""SAT-based search for non-CSS stabilizer codes (post-filters distance & non-CSS)."""

import itertools
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "verify"))
import numpy as np
from pysat.card import CardEnc, EncType
from pysat.formula import CNF, IDPool
from pysat.solvers import Cadical153
from qldpc_verify import is_css_up_to_local_clifford

N = 7
M = 4
WMAX = 4
RADIUS = 3.0
POS = [(i, 0) for i in range(N)]


def dist(q, r):
    return math.dist(POS[q], POS[r])


def popcount(x):
    return bin(x).count("1")


def build_cnf():
    cnf = CNF()
    pool = IDPool()
    # variable helpers
    X = [[pool.id(f"x_{i}_{q}") for q in range(N)] for i in range(M)]
    Z = [[pool.id(f"z_{i}_{q}") for q in range(N)] for i in range(M)]
    Y = [[pool.id(f"y_{i}_{q}") for q in range(N)] for i in range(M)]

    # y = X OR Z
    for i in range(M):
        for q in range(N):
            cnf.append([-X[i][q], Y[i][q]])
            cnf.append([-Z[i][q], Y[i][q]])
            cnf.append([-Y[i][q], X[i][q], Z[i][q]])

    # weight <= WMAX
    for i in range(M):
        cnf.extend(CardEnc.atmost(Y[i], WMAX, vpool=pool, encoding=EncType.seqcounter))

    # radius constraints
    for i in range(M):
        for q in range(N):
            for r in range(q + 1, N):
                if dist(q, r) > RADIUS + 1e-9:
                    cnf.append([-Y[i][q], -Y[i][r]])

    # each generator non-identity
    for i in range(M):
        cnf.append([X[i][q] for q in range(N)] + [Z[i][q] for q in range(N)])

    # commutation for pairs i<j
    for i in range(M):
        for j in range(i + 1, M):
            # aux a_q = X_iq & Z_jq ; b_q = Z_iq & X_jq ; c_q = a_q XOR b_q
            a = [pool.id(f"a_{i}_{j}_{q}") for q in range(N)]
            b = [pool.id(f"b_{i}_{j}_{q}") for q in range(N)]
            c = [pool.id(f"c_{i}_{j}_{q}") for q in range(N)]
            for q in range(N):
                # a = X_iq AND Z_jq
                cnf.append([-X[i][q], -Z[j][q], a[q]])
                cnf.append([-a[q], X[i][q]])
                cnf.append([-a[q], Z[j][q]])
                # b = Z_iq AND X_jq
                cnf.append([-Z[i][q], -X[j][q], b[q]])
                cnf.append([-b[q], Z[i][q]])
                cnf.append([-b[q], X[j][q]])
                # c = a XOR b
                cnf.append([-a[q], -b[q], -c[q]])
                cnf.append([a[q], b[q], -c[q]])
                cnf.append([a[q], -b[q], c[q]])
                cnf.append([-a[q], b[q], c[q]])
            # parity of c_q = 0
            if N == 1:
                cnf.append([-c[0]])
            else:
                p = [pool.id(f"p_{i}_{j}_{q}") for q in range(N)]
                # p[0] = c[0]
                cnf.append([-p[0], c[0]])
                cnf.append([p[0], -c[0]])
                for q in range(1, N):
                    # p[q] = p[q-1] XOR c[q]
                    cnf.append([-p[q - 1], -c[q], -p[q]])
                    cnf.append([p[q - 1], c[q], -p[q]])
                    cnf.append([p[q - 1], -c[q], p[q]])
                    cnf.append([-p[q - 1], c[q], p[q]])
                cnf.append([-p[N - 1]])

    # independence: for each nonempty subset S of generators, combined Pauli != identity
    subsets = []
    for r in range(1, M + 1):
        for S in itertools.combinations(range(M), r):
            subsets.append(S)
    for S in subsets:
        # parity px_q = XOR_{i in S} X_iq ; pz_q = XOR_{i in S} Z_iq
        px = [pool.id(f"px_{'_'.join(map(str, S))}_{q}") for q in range(N)]
        pz = [pool.id(f"pz_{'_'.join(map(str, S))}_{q}") for q in range(N)]
        for q in range(N):
            # px = xor of X_iq
            # build by chaining
            if len(S) == 1:
                i = S[0]
                cnf.append([-px[q], X[i][q]])
                cnf.append([px[q], -X[i][q]])
                cnf.append([-pz[q], Z[i][q]])
                cnf.append([pz[q], -Z[i][q]])
            else:
                # chain
                # px
                acc = X[S[0]][q]
                for idx, i in enumerate(S[1:], start=1):
                    new = pool.id(f"pxacc_{'_'.join(map(str, S))}_{q}_{idx}")
                    # new = acc XOR X_iq
                    cnf.append([-acc, -X[i][q], -new])
                    cnf.append([acc, X[i][q], -new])
                    cnf.append([acc, -X[i][q], new])
                    cnf.append([-acc, X[i][q], new])
                    acc = new
                cnf.append([-px[q], acc])
                cnf.append([px[q], -acc])
                # pz
                acc = Z[S[0]][q]
                for idx, i in enumerate(S[1:], start=1):
                    new = pool.id(f"pzacc_{'_'.join(map(str, S))}_{q}_{idx}")
                    cnf.append([-acc, -Z[i][q], -new])
                    cnf.append([acc, Z[i][q], -new])
                    cnf.append([acc, -Z[i][q], new])
                    cnf.append([-acc, Z[i][q], new])
                    acc = new
                cnf.append([-pz[q], acc])
                cnf.append([pz[q], -acc])
        # clause: at least one px_q or pz_q true
        cnf.append(px + pz)

    return cnf, pool, X, Z


def to_gens(model, pool, X, Z):
    val = {}
    for lit in model:
        val[abs(lit)] = lit > 0
    gens = []
    for i in range(M):
        xs = zs = 0
        for q in range(N):
            if val[X[i][q]]:
                xs |= 1 << q
            if val[Z[i][q]]:
                zs |= 1 << q
        gens.append((xs, zs))
    return gens


def rank_vecs(vecs):
    basis = []
    for v in vecs:
        x = v
        for b in basis:
            x = min(x, x ^ b)
        if x:
            basis.append(x)
            basis.sort(reverse=True)
    return len(basis)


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


def commute(a, b):
    xa, za = a
    xb, zb = b
    p = (xa & zb) ^ (za & xb)
    return (popcount(p) % 2) == 0


def distance_at_least_3(gens):
    gen_ints = [(xs | (zs << N)) for xs, zs in gens]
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
                for g in gens:
                    if not commute((xs, zs), g):
                        comm = False
                        break
                if not comm:
                    continue
                if not span_membership(gen_ints, xs | (zs << N)):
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


def witness_weight3(gens):
    gen_ints = [xs | (zs << N) for xs, zs in gens]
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
            if span_membership(gen_ints, xs | (zs << N)):
                continue
            return xs, zs, sup
    return None


def main():
    cnf, pool, X, Z = build_cnf()
    print("CNF built", cnf.nv, "vars", len(cnf.clauses), "clauses", flush=True)
    solver = Cadical153(bootstrap_with=cnf)
    count = 0
    while True:
        sat = solver.solve()
        if not sat:
            print("UNSAT")
            break
        model = solver.get_model()
        gens = to_gens(model, pool, X, Z)
        count += 1
        # filter zero gens?
        # compute rank
        vecs = [xs | (zs << N) for xs, zs in gens]
        r = rank_vecs(vecs)
        # distance
        okd = distance_at_least_3(gens)
        okn = non_css(gens) if okd else False
        print(f"sol {count}: gens={gens} rank={r} d>=3={okd} nonCSS={okn}", flush=True)
        if okd and okn:
            wit = witness_weight3(gens)
            print("FOUND candidate", gens, "witness", wit, flush=True)
            # save
            import json

            out = {"gens": gens, "witness": wit, "n": N}
            with open("research/candidates/stab_sat_candidate.json", "w") as f:
                json.dump(out, f, indent=2)
            break
        # block this solution
        # block by at least one differing y? simpler: block exact gen assignment
        block = []
        val = {abs(lit): (lit > 0) for lit in model}
        for i in range(M):
            for q in range(N):
                lit = X[i][q]
                block.append(-lit if val[lit] else lit)
        # This blocks only if all x same; also need z. Add a second blocking clause for z?
        # Use a combined blocking: require at least one variable differ among all X/Z.
        # Cadical supports assumptions? We'll just append a clause with all negated literals of X/Z.
        clause = []
        for i in range(M):
            for q in range(N):
                clause.append(-X[i][q] if val[X[i][q]] else X[i][q])
                clause.append(-Z[i][q] if val[Z[i][q]] else Z[i][q])
        cnf.append(clause)
        solver.append_formula(cnf)
        # rebuild? append_formula ok
    solver.delete()


if __name__ == "__main__":
    os.makedirs("research/candidates", exist_ok=True)
    main()
