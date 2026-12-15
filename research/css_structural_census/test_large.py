import json
import random
from pathlib import Path

from structural_census_core import analyze, apply, mask

d = json.load(open(Path(__file__).resolve().parents[2] / "codes" / "144-12-12.json"))
n = d["n"]
X, Z = ([mask(s) for s in d["checks"][k]] for k in ("X", "Z"))
gens = [
    tuple(i // 72 * 72 + (i % 72 // 6 + u) % 12 * 6 + (i % 6 + v) % 6 for i in range(n)) for u, v in [(1, 0), (0, 1)]
]
r = analyze(n, X, Z, gens, limit=12)
assert r["status"].startswith("complete")
for s in ("X", "Z"):
    assert (r[s]["distance"], r[s]["supports"], r[s]["geometric_orbits"], r[s]["logical_orbits"], r[s]["classes"]) == (
        12,
        1884,
        30,
        9,
        246,
    )
    assert r[s]["multiplicity"] == {2: 144, 20: 72, 8: 18, 1: 12}
p = list(range(n))
random.Random(42).shuffle(p)
inv = [p.index(i) for i in range(n)]
q = analyze(
    n,
    [apply(s, p) for s in X],
    [apply(s, p) for s in Z],
    [tuple(p[g[inv[i]]] for i in range(n)) for g in gens],
    limit=12,
)
for s in ("X", "Z"):
    for key in ("distance", "supports", "geometric_orbits", "logical_orbits", "classes", "multiplicity", "span"):
        assert r[s][key] == q[s][key]
assert r["pairing_rank"] == q["pairing_rank"] == 12
assert analyze(n, X, Z, gens, limit=11)["status"] == "incomplete"
json.dump(r, open("144-results.json", "w"), indent=2)
print("PASS gross code census, relabeling, insufficient depth")
