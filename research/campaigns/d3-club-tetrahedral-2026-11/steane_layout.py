"""The Steane code as four unit regular tetrahedra: the one D=3 club member within reach (issue #5840).

The three weight-4 checks {3,4,5,6}, {1,2,5,6}, {0,2,4,6} (X and Z alike)
pairwise share an edge, so each can be a unit regular tetrahedron: place one,
reflect its apex through its base to get the fourth point of the cluster,
and the other two checks are the tetrahedra glued to the two remaining faces
through that point. Solved numerically here (unit edges inside the checks,
every other pair at least 1 apart), then scaled so the smallest spacing is
exactly 1. The verifier accepts the layout (class ``unrestricted``, since a
3D layout earns no planar class) and the site's D=3 score is
g = 2 sqrt(2) k d / (n rho r^3) = 2 sqrt(2) * 3 / 7 = 1.21 at r = 1.
Writes steane-tetrahedral.json beside this file; nothing is filed.
"""

import itertools
import json
import os
import sys

import numpy as np
from scipy.optimize import minimize

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for p in (os.path.join(_ROOT, "verify"), os.path.join(_ROOT, "site")):
    if p not in sys.path:
        sys.path.insert(0, p)


def embed(checks, n, seed=1, restarts=40):
    unit = {tuple(sorted(e)) for c in checks for e in itertools.combinations(c, 2)}
    others = [e for e in itertools.combinations(range(n), 2) if e not in unit]

    def energy(x):
        P = x.reshape(n, 3)
        e = sum((np.linalg.norm(P[a] - P[b]) - 1.0) ** 2 for a, b in unit)
        return e + sum(4 * max(0.0, 1.0 - np.linalg.norm(P[a] - P[b])) ** 2 for a, b in others)

    rng = np.random.default_rng(seed)
    best = None
    for _ in range(restarts):
        res = minimize(energy, rng.normal(size=3 * n), method="L-BFGS-B", options={"maxiter": 4000})
        if best is None or res.fun < best.fun:
            best = res
        if best.fun < 1e-16:
            break
    P = best.x.reshape(n, 3)
    P -= P.mean(axis=0)
    spacing = min(np.linalg.norm(P[a] - P[b]) for a, b in itertools.combinations(range(n), 2))
    return P / spacing * (1 + 1e-9), best.fun


def main():
    import qldpc_verify
    from build import geo_score

    with open(os.path.join(_ROOT, "codes", "7-1-3.json"), encoding="utf-8") as f:
        doc = json.load(f)
    checks = doc["checks"]["X"]
    P, residual = embed(checks, doc["n"])
    coords = [[round(float(v), 10) for v in p] for p in P]
    r = max(
        np.linalg.norm(np.array(coords[a]) - np.array(coords[b]))
        for c in checks
        for a, b in itertools.combinations(c, 2)
    )
    doc["locality"] = {"coordinates": coords, "layers": 1, "interaction_radius": round(r + 1e-6, 6)}
    report = qldpc_verify.verify(doc, refute=False)
    cls = report["computed"].get("locality_class")
    g, gr, rho = geo_score(doc, doc["n"], doc["k"], doc["distance"]["d"], cls)
    print(f"embedding residual {residual:.1e}, r = {r:.6f}, verifier ok = {report['ok']}, class {cls}, g = {g:.4f}")
    with open(os.path.join(_HERE, "steane-tetrahedral.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    return 0 if report["ok"] and g >= 1 else 1


if __name__ == "__main__":
    sys.exit(main())
