import json
import random
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from structural_census_core import analyze, apply, basis, census, mask, rem


def brute(n, A, B, limit):
    b = basis(B)
    for w in range(1, limit + 1):
        s = {
            mask(c)
            for c in combinations(range(n), w)
            if all(sum(a >> i & 1 for i in c) % 2 == 0 for a in A) and len(basis(B + [mask(c)])) > len(b)
        }
        if s:
            return (w, s)


def mitm(n, A, B):
    g = defaultdict(list)
    for w in range(4):
        for c in combinations(range(n), w):
            s = mask(c)
            g[mask((j for j, a in enumerate(A) if (a & s).bit_count() % 2))].append(s)
    b = basis(B)
    S = {x ^ y for bucket in g.values() for x, y in combinations(bucket, 2) if rem(x ^ y, b)}
    if S:
        w = min((s.bit_count() for s in S))
        return (w, {s for s in S if s.bit_count() == w})


rng = random.Random(7903)
for _ in range(250):
    n = rng.randrange(2, 10)
    X = [rng.randrange(1 << n) for i in range(rng.randrange(n))]
    Z = [s for s in (rng.randrange(1 << n) for i in range(n)) if all((not (x & s).bit_count() % 2 for x in X))]
    for A, B in [(X, Z), (Z, X)]:
        assert census(n, A, B, n)[0] == brute(n, A, B, n)
    v = analyze(n, X, Z, limit=n)
    assert v["status"] in ("no logical qubits", "complete within minimum-weight objective")
for args in [(3, [3], [1], ()), (3, [1], [], [(1, 0, 2)]), (3, [], [], [(0, 0, 2)])]:
    try:
        analyze(*args)
        raise AssertionError("accepted invalid input")
    except ValueError:
        pass
assert analyze(3, [1, 2, 4], [])["status"] == "no logical qubits"
assert analyze(3, [3, 6], [], limit=1)["status"] == "incomplete"
assert analyze(3, [], [], cap=1)["status"] == "incomplete"
results = {}
for name in ["72-12-6", "36-2-6", "7-1-3"]:
    d = json.load(open(Path(__file__).resolve().parents[2] / "codes" / (name + ".json")))
    n = d["n"]
    print(name, d["code_type"])
    if d["code_type"] != "CSS":
        continue
    X, Z = ([mask(s) for s in d["checks"][k]] for k in ("X", "Z"))
    gens = []
    if n == 72:
        gens = [
            tuple(i // 36 * 36 + (i % 36 // 6 + u) % 6 * 6 + (i % 6 + v) % 6 for i in range(n))
            for u, v in [(1, 0), (0, 1)]
        ]
    for A, B in [(X, Z), (Z, X)]:
        assert census(n, A, B, 6)[0] == mitm(n, A, B)
    r = analyze(n, X, Z, gens)
    assert r["status"].startswith("complete")
    p = list(range(n))
    rng.shuffle(p)
    inv = [p.index(i) for i in range(n)]
    rr = analyze(
        n,
        [apply(s, p) for s in X],
        [apply(s, p) for s in Z],
        [tuple(p[g[inv[i]]] for i in range(n)) for g in gens],
    )
    for key in ("X", "Z"):
        for m in ("supports", "geometric_orbits", "logical_orbits", "classes", "multiplicity", "span", "distance"):
            assert r[key][m] == rr[key][m]
    results[name] = r
    print(r)
json.dump(results, open("results.json", "w"), indent=2)
print("PASS 500 random sector comparisons; 6 controls; public codes and relabeling")
assert analyze(3, [], [], [(1, 2, 0)], cap=1)["status"] == "incomplete"
print("PASS symmetry expansion cap")
