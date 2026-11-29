r"""Irregular pair-partition CPM codes over Z_m, the construction of issue #6184's first family.

The pair-partition commutation rule of Okada and Kasai (arXiv:2607.14091) on a
J x L template: H_X is the J x L block matrix of circulant permutation
matrices C(E[i][l]) over Z_m and H_Z the block matrix of C(D[j][l]), with a
block present only where the template mask is set. The X-check row i and the
Z-check row j commute when, over the columns l both rows occupy, the
multiset of differences E[i][l] - D[j][l] (mod m) has every value an even
number of times. The pair-partition rule asks for a perfect matching of those
common columns per cell (i, j) with equal differences on paired columns,
which is a linear system over Z_m in the exponents.

Irregular templates keep the check weight at or under 9 (a full 4 x 10 row has
weight 10): ``weight-8`` gives each of the four rows a distinct missing pair
of columns (eight columns of block degree 3, two of degree 4; every pair of
rows shares six columns), ``weight-9`` gives each row a distinct missing
column (pairs of rows share eight). The same mask is used for both sectors,
as in the board's irregular entries.

Exponents are drawn as random integer combinations of a rational nullspace
basis of the pairing equations, reduced mod m, so any m works (the board's
pair-partition entries use primes; the composite 81 of codes/972-166-34.json
was a rank-deficiency design). A draw is kept when no two block columns are
equal in either sector, the block Tanner graph has no 4-cycles on either side,
and the code is one connected block. ``build(spec)`` rebuilds a code from its
spec.
"""

import itertools
import random
from fractions import Fraction

import numpy as np

TEMPLATES = ("weight-8", "weight-9")


def masks(template, J=4, L=10):
    """Return the (X mask, Z mask), each J x L 0/1, of a template.

    ``weight-8``: both sectors share one mask in which row i misses columns
    2i and 2i + 1, so the two rows of any cell share six columns and the
    two columns 2J .. L - 1 have full degree. ``weight-9``: X row i misses
    column i and Z row j misses column J + j, so every cell shares eight
    columns (a shared mask would give the diagonal cells nine, which the
    pairing rule cannot match).
    """
    MX = np.ones((J, L), dtype=np.int64)
    MZ = np.ones((J, L), dtype=np.int64)
    if template == "weight-8":
        if 2 * J > L:
            raise ValueError("weight-8 needs 2J <= L")
        for i in range(J):
            MX[i, 2 * i] = MX[i, 2 * i + 1] = 0
        MZ = MX.copy()
    elif template == "weight-9":
        if 2 * J > L:
            raise ValueError("weight-9 needs 2J <= L")
        for i in range(J):
            MX[i, i] = 0
            MZ[i, J + i] = 0
    else:
        raise ValueError(template)
    return MX, MZ


def column_patterns(MX, MZ):
    """Return each column's (X mask, Z mask) pattern; columns with equal patterns can lift to equal columns."""
    J, L = MX.shape
    return [tuple(int(MX[i, col]) for i in range(J)) + tuple(int(MZ[i, col]) for i in range(J)) for col in range(L)]


def pairing_equations(MX, pairings):
    """Rows of the linear system over the unknowns (E flattened, then D flattened)."""
    J, L = MX.shape
    rows = []
    for (i, j), pairs in pairings.items():
        for u, v in pairs:
            r = [0] * (2 * J * L)
            r[i * L + u] += 1
            r[i * L + v] -= 1
            r[J * L + j * L + u] -= 1
            r[J * L + j * L + v] += 1
            rows.append(r)
    return rows


def random_pairings(MX, MZ, rng, *, max_tries=1000):
    """Return a perfect matching of the common columns of every cell (i, j), never pairing two columns of one pattern.

    Pairing two columns with the same mask pattern forces their exponents
    to differ by one shift in every row of the cell, and across the cells
    that makes the two lifted block columns equal: a weight-2 logical, as
    `research/build_halved_pp.py` notes for its sigma pairs.
    """
    J, L = MX.shape
    pattern = column_patterns(MX, MZ)
    out = {}
    for i in range(J):
        for j in range(J):
            common = [col for col in range(L) if MX[i, col] and MZ[j, col]]
            if len(common) % 2:
                raise ValueError(f"cell ({i},{j}) has an odd number of common columns")
            for _ in range(max_tries):
                perm = list(common)
                rng.shuffle(perm)
                pairs = [(min(perm[t], perm[t + 1]), max(perm[t], perm[t + 1])) for t in range(0, len(perm), 2)]
                if all(pattern[u] != pattern[v] for u, v in pairs):
                    break
            else:
                raise ValueError(f"cell ({i},{j}): no matching avoids the same-pattern pairs")
            out[(i, j)] = pairs
    return out


def rational_nullspace(rows, ncols):
    """Integer vectors spanning the rational nullspace of ``rows``."""
    A = [[Fraction(x) for x in r] for r in rows]
    pivots = []
    r = 0
    for c in range(ncols):
        piv = next((i for i in range(r, len(A)) if A[i][c] != 0), None)
        if piv is None:
            continue
        A[r], A[piv] = A[piv], A[r]
        inv = 1 / A[r][c]
        A[r] = [x * inv for x in A[r]]
        for i in range(len(A)):
            if i != r and A[i][c] != 0:
                f = A[i][c]
                A[i] = [a - f * b for a, b in zip(A[i], A[r])]
        pivots.append(c)
        r += 1
        if r == len(A):
            break
    free = [c for c in range(ncols) if c not in pivots]
    basis = []
    for fc in free:
        v = [Fraction(0)] * ncols
        v[fc] = Fraction(1)
        for ri, pc in enumerate(pivots):
            v[pc] = -A[ri][fc]
        den = 1
        for x in v:
            den = den * x.denominator // _gcd(den, x.denominator)
        basis.append([int(x * den) for x in v])
    return basis


def _gcd(a, b):
    while b:
        a, b = b, a % b
    return a


def circulant_blocks(Exp, M, m):
    """Dense H from a J x L exponent array and mask over Z_m: block (i, l) is C(Exp[i][l]) when M[i][l]."""
    J, L = M.shape
    H = np.zeros((J * m, L * m), dtype=np.int8)
    for i in range(J):
        for col in range(L):
            if not M[i, col]:
                continue
            s = int(Exp[i, col]) % m
            for r in range(m):
                H[i * m + r, col * m + (r - s) % m] = 1
    return H


def equal_block_columns(Exp, M, m):
    """Return True when two block columns lift to equal columns of H.

    Block columns a and b of the lift coincide (up to one cyclic shift, so
    H has two equal columns and a weight-2 logical) exactly when they have
    the same mask pattern and ``Exp[i][a] - Exp[i][b]`` is the same for every
    row present in both.
    """
    J, L = M.shape
    pattern = [tuple(int(M[i, c]) for i in range(J)) for c in range(L)]
    for a in range(L):
        for b in range(a + 1, L):
            if pattern[a] != pattern[b]:
                continue
            present = [i for i in range(J) if M[i, a]]
            if not present:
                return True
            if len({(int(Exp[i, a]) - int(Exp[i, b])) % m for i in present}) == 1:
                return True
    return False


def has_block_4cycle(Exp, M, m):
    """Return True when two rows and two columns of the masked exponent array close a 4-cycle in the lift."""
    J, L = M.shape
    for i, j in itertools.combinations(range(J), 2):
        cols = [col for col in range(L) if M[i, col] and M[j, col]]
        diffs = [(int(Exp[i, c]) - int(Exp[j, c])) % m for c in cols]
        if len(set(diffs)) < len(diffs):
            return True
    return False


def draw(template, m, seed, *, max_attempts=60, draws_per_pairing=1500, J=4, L=10):
    """Return ``(spec, HX, HZ)`` for one random instance, or None when no attempt passed the screens."""
    rng = random.Random(seed)
    MX, MZ = masks(template, J, L)
    for attempt in range(max_attempts):
        pairings = random_pairings(MX, MZ, rng)
        rows = pairing_equations(MX, pairings)
        basis = rational_nullspace(rows, 2 * J * L)
        if not basis:
            continue
        for _ in range(draws_per_pairing):
            coeff = [rng.randrange(m) for _ in basis]
            vec = [sum(c * b[t] for c, b in zip(coeff, basis)) % m for t in range(2 * J * L)]
            E = np.array(vec[: J * L], dtype=np.int64).reshape(J, L)
            D = np.array(vec[J * L :], dtype=np.int64).reshape(J, L)
            if equal_block_columns(E, MX, m) or equal_block_columns(D, MZ, m):
                continue
            if has_block_4cycle(E, MX, m) or has_block_4cycle(D, MZ, m):
                continue
            HX = circulant_blocks(E, MX, m)
            HZ = circulant_blocks(D, MZ, m)
            if ((HX.astype(np.int64) @ HZ.T.astype(np.int64)) % 2).any():
                raise RuntimeError("pairing equations did not give commuting checks")
            spec = {
                "family": "pair-partition-cpm",
                "constructor": "pp_irregular.build",
                "template": template,
                "J": J,
                "L": L,
                "m": m,
                "E": E.tolist(),
                "D": D.tolist(),
                "pairings": {f"{i},{j}": pairs for (i, j), pairs in pairings.items()},
                "seed": seed,
                "attempt": attempt,
            }
            return spec, HX, HZ
    return None


def build(spec):
    """Rebuild ``(HX, HZ)`` from a spec."""
    MX, MZ = masks(spec["template"], spec["J"], spec["L"])
    E = np.array(spec["E"], dtype=np.int64)
    D = np.array(spec["D"], dtype=np.int64)
    return circulant_blocks(E, MX, spec["m"]), circulant_blocks(D, MZ, spec["m"])


if __name__ == "__main__":
    import sys

    sys.path.insert(0, "research/kit")
    from css import compute_k, verify_css

    for template in TEMPLATES:
        got = draw(template, 13, seed=1)
        if got is None:
            print(template, "no instance")
            continue
        spec, HX, HZ = got
        print(
            template,
            "m=13: n",
            HX.shape[1],
            "k",
            compute_k(HX, HZ),
            "w",
            int(HX.sum(1).max()),
            "css",
            verify_css(HX, HZ),
        )


def draw_with_pairings(template, m, pairings, seed, *, draws=1500, J=4, L=10):
    """Return ``(spec, HX, HZ)`` for one exponent draw over fixed pairings, or None when no draw passed the screens."""
    rng = random.Random(seed)
    MX, MZ = masks(template, J, L)
    rows = pairing_equations(MX, pairings)
    basis = rational_nullspace(rows, 2 * J * L)
    if not basis:
        return None
    for _ in range(draws):
        coeff = [rng.randrange(m) for _ in basis]
        vec = [sum(c * b[t] for c, b in zip(coeff, basis)) % m for t in range(2 * J * L)]
        E = np.array(vec[: J * L], dtype=np.int64).reshape(J, L)
        D = np.array(vec[J * L :], dtype=np.int64).reshape(J, L)
        if equal_block_columns(E, MX, m) or equal_block_columns(D, MZ, m):
            continue
        if has_block_4cycle(E, MX, m) or has_block_4cycle(D, MZ, m):
            continue
        HX = circulant_blocks(E, MX, m)
        HZ = circulant_blocks(D, MZ, m)
        if ((HX.astype(np.int64) @ HZ.T.astype(np.int64)) % 2).any():
            raise RuntimeError("pairing equations did not give commuting checks")
        return (
            {
                "family": "pair-partition-cpm",
                "constructor": "pp_irregular.build",
                "template": template,
                "J": J,
                "L": L,
                "m": m,
                "E": E.tolist(),
                "D": D.tolist(),
                "pairings": {f"{i},{j}": [list(p) for p in pairs] for (i, j), pairs in pairings.items()},
                "seed": seed,
            },
            HX,
            HZ,
        )
    return None


def random_pairings_disjoint(MX, MZ, rng, *, max_tries=4000):
    """Return pairings in which no pair repeats within a Z row or within an X row, and no pair joins one pattern.

    If cells (i, j) and (i', j) pair the same columns (a, b) then the
    equations give E[i][a] - E[i][b] = E[i'][a] - E[i'][b], a 4-cycle of
    H_X on rows i, i' and columns a, b (and a pair repeated along an X row
    gives one in H_Z), so a non-degenerate pairing never repeats a pair in a
    row or a column of cells.
    """
    J, L = MX.shape
    pattern = column_patterns(MX, MZ)
    for _ in range(max_tries):
        used_row = {j: set() for j in range(J)}
        used_col = {i: set() for i in range(J)}
        out = {}
        ok = True
        cells = [(i, j) for j in range(J) for i in range(J)]
        rng.shuffle(cells)
        for i, j in cells:
            common = [c for c in range(L) if MX[i, c] and MZ[j, c]]
            if len(common) % 2:
                raise ValueError(f"cell ({i},{j}) has an odd number of common columns")
            found = None
            for _t in range(200):
                perm = list(common)
                rng.shuffle(perm)
                pairs = [(min(perm[t], perm[t + 1]), max(perm[t], perm[t + 1])) for t in range(0, len(perm), 2)]
                if all(
                    pattern[u] != pattern[v] and (u, v) not in used_row[j] and (u, v) not in used_col[i]
                    for u, v in pairs
                ):
                    found = pairs
                    break
            if found is None:
                ok = False
                break
            out[(i, j)] = found
            used_row[j].update(found)
            used_col[i].update(found)
        if ok:
            return out
    raise ValueError("no pairing with distinct pairs per row and column found")
