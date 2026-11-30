"""Unit-tetrahedral clusters in R^3 and the CSS codes whose checks are their tetrahedra (issue #5840).

A cluster is grown by gluing unit regular tetrahedra face to face (each new
tetrahedron adds one point, the reflection of the opposite vertex through
the shared face); only gluings that keep every pair of points at least 1
apart are kept, so the cluster is a valid layout at spacing 1. Its unit
tetrahedra (all 4-cliques at unit distance, not only the glued ones) are the
weight-4 check candidates; unit triangles and edges are the weight-3 and
weight-2 candidates. A CSS code picks X and Z checks among them with even
overlaps; d >= 3 is tested exactly from the matrices.
"""

import itertools
import math
import os
import sys

import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(_ROOT, "verify"))
import gf2

H = math.sqrt(2.0 / 3.0)  # height of a unit regular tetrahedron


def reflect(p, a, b, c):
    """Reflect point p through the plane of a, b, c."""
    nrm = np.cross(b - a, c - a)
    nrm /= np.linalg.norm(nrm)
    return p - 2 * np.dot(p - a, nrm) * nrm


def base():
    a = np.array([0.0, 0.0, 0.0])
    b = np.array([1.0, 0.0, 0.0])
    c = np.array([0.5, math.sqrt(3) / 2, 0.0])
    d = np.array([0.5, math.sqrt(3) / 6, H])
    return [a, b, c, d], [(0, 1, 2, 3)]


def grow(points, tets, rng, steps, tol=1e-6):
    """Glue `steps` tetrahedra at random faces, keeping spacing >= 1."""
    points = [np.array(p) for p in points]
    tets = list(tets)
    tries = 0
    while steps > 0 and tries < 400:
        tries += 1
        t = tets[rng.randrange(len(tets))]
        face = list(t)
        apex = face.pop(rng.randrange(4))
        q = reflect(points[apex], *(points[i] for i in face))
        if all(np.linalg.norm(q - p) >= 1 - tol for p in points):
            # an existing point may already sit there
            if any(np.linalg.norm(q - p) < tol for p in points):
                continue
            points.append(q)
            tets.append(tuple(face) + (len(points) - 1,))
            steps -= 1
    return points, tets


def unit_cliques(points, tol=1e-6):
    n = len(points)
    adj = {
        (i, j) for i, j in itertools.combinations(range(n), 2) if abs(np.linalg.norm(points[i] - points[j]) - 1) < tol
    }
    edges = sorted(adj)
    tris = [
        t for t in itertools.combinations(range(n), 3) if all((a, b) in adj for a, b in itertools.combinations(t, 2))
    ]
    tets = [
        t for t in itertools.combinations(range(n), 4) if all((a, b) in adj for a, b in itertools.combinations(t, 2))
    ]
    return edges, tris, tets


def rows_matrix(rows, n):
    M = np.zeros((len(rows), n), dtype=np.int8)
    for i, r in enumerate(rows):
        for q in r:
            M[i, q] = 1
    return M


def distance_leq2_free(HX, HZ):
    """Return True iff no logical of weight <= 2 exists on either side (d >= 3)."""
    n = HX.shape[1]
    for Hown, Hopp in ((HX, HZ), (HZ, HX)):
        rank = gf2.rank(Hown)
        for q in range(n):
            if not Hopp[:, q].any():
                return False  # weight-1 logical (no weight-1 stabilizer possible with weight>=2 checks)
        for a, b in itertools.combinations(range(n), 2):
            col = (Hopp[:, a] + Hopp[:, b]) % 2
            if col.any():
                continue  # split by some opposite check
            v = np.zeros(n, dtype=np.int8)
            v[a] = v[b] = 1
            if gf2.rank(np.vstack([Hown, v])) > rank:
                return False  # commutes and is not a stabilizer
    return True


def k_of(HX, HZ):
    return HX.shape[1] - gf2.rank(HX) - gf2.rank(HZ)
