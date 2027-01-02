"""Bivariate-bicycle (BB) codes on the torus Z_l x Z_m -- the canonical entry
family (the IBM "gross code" family, Bravyi et al., arXiv:2308.07915).

This is the *periodic* construction, and the simplest place to start: CSS
commutation is automatic because all circulants over the abelian group
Z_l x Z_m commute, so any choice of monomials gives a valid CSS code.

Conventions
-----------
  x = S_l (x) I_m     (cyclic shift of order l)
  y = I_l (x) S_m     (cyclic shift of order m)
A monomial x^a y^b is the permutation matrix S_l^a (x) S_m^b on the l*m
group-algebra qubits (index = i*m + j for cell (i mod l, j mod m)).

  A = sum_{(a,b) in A_terms} x^a y^b
  B = sum_{(c,d) in B_terms} x^c y^d
  H_X = [A | B],  H_Z = [B^T | A^T],   n = 2*l*m

Targets the ``bivariate bicycle (periodic)`` track; checks have weight
|A_terms| + |B_terms| (filtered by the w slider on the board, not a track).

The 2D-local tracks (issue #7918). A torus code enters them only through a
layout the verifier measures, never from the monomials alone. The canonical
layout puts qubit (i, j) of block 0 and qubit (i, j) of block 1 on the same
grid site (i, j), one per layer, so ``layers = 2`` and the best class a BB
code can earn is ``local-2d-bilayer``, never ``local-2d-single``. The class is
set by the largest check diameter in those coordinates (caps 4.0 single, 7.0
bilayer; TRACKS.md), and a check ``H_X = [A | B]`` spans both blocks, so its
diameter is that of the union of A's and B's monomial offsets on the open
grid, not the larger of the two and not a torus distance: A = {x^0, x^1, x^2}
with B = {y^0, y^3} spans offsets (0..2, 0..3), diameter sqrt(13) = 3.61,
under both caps; move B to y^5 and the diameter is sqrt(29) = 5.39, bilayer
only. ``research/local2d/torus_grid.py`` reads this layout off the index
convention and measures the radius exactly (``scan``), and
``research/local2d/layout_sweep.py`` anneals one when the canonical grid
misses.
"""

import math

import numpy as np


def _shift(r):
    """R x r cyclic shift matrix S with S[i, (i+1) % r] = 1 (int8)."""
    S = np.zeros((r, r), dtype=np.int8)
    idx = np.arange(r)
    S[idx, (idx + 1) % r] = 1
    return S


def _monomial(l, m, a, b):
    """x^a y^b = S_l^a (x) S_m^b as an (l*m) x (l*m) int8 permutation matrix."""
    Sl = np.linalg.matrix_power(_shift(l), a % l).astype(np.int8)
    Sm = np.linalg.matrix_power(_shift(m), b % m).astype(np.int8)
    return np.kron(Sl, Sm).astype(np.int8)


def poly_matrix(l, m, terms):
    """Sum of monomials (mod 2) for ``terms`` = list of (a, b) exponent pairs."""
    M = np.zeros((l * m, l * m), dtype=np.int8)
    for a, b in terms:
        M = (M + _monomial(l, m, a, b)) % 2
    return M.astype(np.int8)


def build_bb(l, m, A_terms, B_terms):
    """Build the periodic BB code on Z_l x Z_m.

    Parameters
    ----------
    l, m : int
        Torus dimensions (orders of x and y).
    A_terms, B_terms : list of (a, b)
        Monomial exponent pairs for the two circulant blocks.

    Returns
    -------
    HX, HZ : int8 arrays of shape (l*m, 2*l*m). CSS commutation is guaranteed.
    """
    A = poly_matrix(l, m, A_terms)
    B = poly_matrix(l, m, B_terms)
    HX = np.concatenate([A, B], axis=1).astype(np.int8)
    HZ = np.concatenate([B.T, A.T], axis=1).astype(np.int8)
    return HX, HZ


# ---------------------------------------------------------------------------
# Canonical BB presentations (sound duplicate filter for sweeps)
# ---------------------------------------------------------------------------
def _normalise_terms(terms, ell, m):
    """Reduce monomial exponents modulo (ell, m), cancelling repeated terms mod 2."""
    parity = {}
    for a, b in terms:
        point = (int(a) % ell, int(b) % m)
        parity[point] = parity.get(point, 0) ^ 1
    points = sorted(point for point, odd in parity.items() if odd)
    if not points:
        raise ValueError("a BB support must contain at least one monomial mod 2")
    return points


def _automorphisms(ell, m):
    """All group automorphisms of Z_ell x Z_m as an (|Aut|, ell*m) int32 array.

    A hom is fixed by the images of the two generators. With cell
    (i, j) represented as i*e1 + j*e2 (id = i*m + j), a hom has the form
    (i, j) -> (p*i + r*j mod ell, q*i + s*j mod m), where ell*q = 0 mod m and
    m*r = 0 mod ell. A hom whose image has size ell*m is injective, hence an
    automorphism.
    """
    g = math.gcd(ell, m)
    ii, jj = np.meshgrid(np.arange(ell), np.arange(m), indexing="ij")
    ii = ii.ravel()
    jj = jj.ravel()
    n = ell * m
    out = []
    for p in range(ell):
        for q in range(0, m, m // g):
            for r in range(0, ell, ell // g):
                for s in range(m):
                    ni = (ii * p + jj * r) % ell
                    nj = (ii * q + jj * s) % m
                    idx = ni * m + nj
                    if np.unique(idx).size == n:
                        out.append(idx)
    if not out:
        return np.zeros((0, n), dtype=np.int32)
    return np.asarray(out, dtype=np.int32)


class _PresentationCanon:
    """Vectorised canonical presentation operations for one ordered torus ell <= m."""

    def __init__(self, ell, m):
        if ell > m:
            raise ValueError("_PresentationCanon takes the ordered torus ell <= m")
        self.ell, self.m = ell, m
        self.n = ell * m
        self.bits = max(1, (self.n - 1).bit_length())
        self.add = np.zeros((self.n, self.n), dtype=np.int32)
        self.neg = np.zeros(self.n, dtype=np.int32)
        for a in range(self.n):
            ai, aj = divmod(a, m)
            self.neg[a] = ((-ai) % ell) * m + ((-aj) % m)
            for b in range(self.n):
                bi, bj = divmod(b, m)
                self.add[a, b] = ((ai + bi) % ell) * m + ((aj + bj) % m)
        self.autos = _automorphisms(ell, m)

    def _encode(self, arr):
        """Pack sorted ids along the last axis into int64, most significant first."""
        out = np.zeros(arr.shape[:-1], dtype=np.int64)
        for j in range(arr.shape[-1]):
            out = (out << self.bits) | arr[..., j].astype(np.int64)
        return out

    def _norm_py(self, ids):
        best_t = None
        best_c = None
        for x in ids:
            translated = tuple(sorted(int(self.add[y, self.neg[x]]) for y in ids))
            code = 0
            for v in translated:
                code = (code << self.bits) | v
            if best_t is None or translated < best_t:
                best_t, best_c = translated, code
        return best_t, best_c

    def _norm(self, ids):
        """Canonical translation class of a support: (sorted ids, packed code)."""
        ids = np.asarray(ids, dtype=np.int64)
        s = ids.size
        if self.bits * s > 63:
            return self._norm_py([int(x) for x in ids])
        shifts = self.neg[ids]
        cand = self.add[ids[None, :], shifts[:, None]]
        cand = np.sort(cand, axis=1)
        codes = self._encode(cand)
        best = int(np.argmin(codes))
        row = cand[best]
        return tuple(int(x) for x in row), int(codes[best])

    def _norm_many(self, imgs):
        """Translation-normalise every row of an (A, s) array; return codes (A,)."""
        _, s = imgs.shape
        best = None
        for k in range(s):
            shifts = self.neg[imgs[:, k]].astype(np.int64)
            trans = self.add[imgs.astype(np.int64), shifts[:, None]]
            trans = np.sort(trans, axis=1)
            codes = self._encode(trans)
            if best is None:
                best = codes
            else:
                np.minimum(best, codes, out=best)
        return best

    def canonical(self, idsA, idsB):
        """Return canonical (A ids, B ids, code A, code B) for this torus."""
        tA, _cA = self._norm(idsA)
        tB, _cB = self._norm(idsB)
        sa, sb = len(tA), len(tB)
        if self.bits * max(sa, sb) + max(sa, sb).bit_length() + 1 > 63:
            best_key = None
            best = None
            for phi in self.autos:
                u, cu = self._norm([int(phi[x]) for x in tA])
                v, cv = self._norm([int(phi[x]) for x in tB])
                if (len(u), cu) <= (len(v), cv):
                    key = (len(u), cu, len(v), cv)
                    candidate = (u, v, cu, cv)
                else:
                    key = (len(v), cv, len(u), cu)
                    candidate = (v, u, cv, cu)
                if best_key is None or key < best_key:
                    best_key, best = key, candidate
            return best
        shift = self.bits * max(sa, sb) + 1
        imgsA = self.autos[:, np.asarray(tA, dtype=np.int64)].astype(np.int64)
        imgsB = self.autos[:, np.asarray(tB, dtype=np.int64)].astype(np.int64)
        u_codes = self._norm_many(imgsA)
        v_codes = self._norm_many(imgsB)
        su = (sa << shift) | u_codes
        sv = (sb << shift) | v_codes
        lo = np.minimum(su, sv)
        hi = np.maximum(su, sv)
        order = np.lexsort((hi, lo))
        best_idx = int(order[0])
        phi = self.autos[best_idx]
        u, cu = self._norm([int(phi[x]) for x in tA])
        v, cv = self._norm([int(phi[x]) for x in tB])
        if (len(u), cu) <= (len(v), cv):
            return u, v, cu, cv
        return v, u, cv, cu


_CANON_CACHE = {}


def _presentation_canon(ell, m):
    key = (min(ell, m), max(ell, m))
    canon = _CANON_CACHE.get(key)
    if canon is None:
        canon = _PresentationCanon(*key)
        _CANON_CACHE[key] = canon
    return canon


def canonical_presentation(ell, m, A_terms, B_terms):
    """Return a canonical representative ``(ell, m, A, B)`` of a BB presentation.

    The orbit is generated by transformations that are all qubit permutations
    (with a possible global X/Z swap) of the stabilizer code, so two
    presentations with the same return value are isomorphic codes::

      * translating the two supports independently on Z_ell x Z_m;
      * applying one group automorphism of Z_ell x Z_m to both supports;
      * swapping the two blocks A <-> B (swapping the two qubit halves);
      * swapping the torus factors (``ell, m``) <-> (``m, ell``), canonicalized
        to ``ell <= m`` with the coordinates swapped.

    The return value is the canonical ``(ell, m)`` followed by sorted tuples of
    exponent pairs for A and B, ordered by support size and packed translation
    orbit code. Support terms are reduced modulo ``(ell, m)`` and repeated
    terms cancel mod 2. This is a sound duplicate filter: equal results mean
    the same code (up to the group above), but different results do not prove
    inequivalence; use the permutation audit when a proof is required.

    The automorphism table is cached per torus and its size grows quickly when
    ``gcd(ell, m)`` is large (for example 288 for 6x6, 2880 for 10x10, 4608
    for 12x12), so this option targets the kit's default-size tori and dense
    small-torus sweeps rather than very large symmetric grids.
    """
    ell, m = int(ell), int(m)
    if ell <= 0 or m <= 0:
        raise ValueError("torus dimensions must be positive")
    pointsA = _normalise_terms(A_terms, ell, m)
    pointsB = _normalise_terms(B_terms, ell, m)
    if ell > m:
        ell, m = m, ell
        pointsA = [(b, a) for a, b in pointsA]
        pointsB = [(b, a) for a, b in pointsB]
    canon = _presentation_canon(ell, m)
    idsA = [a * canon.m + b for a, b in pointsA]
    idsB = [a * canon.m + b for a, b in pointsB]
    u, v, _cu, _cv = canon.canonical(idsA, idsB)
    termsA = tuple((cell // canon.m, cell % canon.m) for cell in u)
    termsB = tuple((cell // canon.m, cell % canon.m) for cell in v)
    return canon.ell, canon.m, termsA, termsB


# Known records (Bravyi et al.) for validation / as starting points.
# term lists use (x-exponent, y-exponent).
KNOWN = {
    "[[72,12,6]]": dict(l=6, m=6, A=[(3, 0), (0, 1), (0, 2)], B=[(0, 3), (1, 0), (2, 0)]),
    "[[90,8,10]]": dict(l=15, m=3, A=[(9, 0), (0, 1), (0, 2)], B=[(0, 0), (2, 0), (7, 0)]),
    "[[108,8,10]]": dict(l=9, m=6, A=[(3, 0), (0, 1), (0, 2)], B=[(0, 3), (1, 0), (2, 0)]),
    "[[144,12,12]]": dict(l=12, m=6, A=[(3, 0), (0, 1), (0, 2)], B=[(0, 3), (1, 0), (2, 0)]),
    "[[288,12,18]]": dict(l=12, m=12, A=[(3, 0), (0, 2), (0, 7)], B=[(0, 3), (1, 0), (2, 0)]),
}


if __name__ == "__main__":
    from css import compute_k, verify_css
    from surrogate import distance_rand

    print(f"{'code':>16}  {'n':>4} {'k':>3}  css  {'d<=':>5}")
    for name, p in KNOWN.items():
        HX, HZ = build_bb(p["l"], p["m"], p["A"], p["B"])
        n = HX.shape[1]
        css = verify_css(HX, HZ)
        k = compute_k(HX, HZ)
        trials = 400 if n <= 150 else 150  # d_rand is an upper bound; cap for big n
        d = distance_rand(HX, HZ, trials=trials, seed=0)
        print(f"{name:>16}  {n:>4} {k:>3}  {str(css):>4}  {d:>5}")
