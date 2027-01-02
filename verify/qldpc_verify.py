"""
qldpc-challenge submission verifier (Phase 0: structural + cheap semantic +
self-certifying distance upper bounds).

Usage:
    python verify/qldpc_verify.py codes/your-code.json

Exit code 0 if every required check passes, 1 otherwise. Prints a JSON report
to stdout. This covers the *trustless* tier: everything here is either a hard
arithmetic fact (CSS commutation, rank/k, witness validity) or a layout
measurement. It does NOT attempt to prove distance lower bounds / exactness;
that is the server-certification tier (Phase 5, separate solver stack).

What "verified" means per field:
  n           matches the qubit count implied by the checks
  k           = n - rank(H_X) - rank(H_Z), matches the claim exactly
  CSS         H_X H_Z^T = 0 over GF(2)
  distance    each provided side witness is a nontrivial logical operator of
              the claimed Pauli type and weight -> certifies d_side <= value
              as an UPPER BOUND. 'exact' claims are downgraded to upper_bound
              here and flagged for server certification.
  stabilizer  (code_type "stabilizer") the generators are one
              binary symplectic matrix S = (A | B), generator i being
              X^{A_i} Z^{B_i} with a qubit in both supports carrying Y. The
              checks are the general-stabilizer versions of the CSS ones:
              isotropy A B^T + B A^T = 0 in place of CSS commutation,
              k = n - rank S, check weight |A_i union B_i|, and one distance
              side P whose witness is a Pauli operator (x | z) commuting with
              every generator, outside the row space of S, of Pauli weight
              |supp x union supp z| equal to the claim; d = P.value. A code
              whose every generator is pure X or pure Z is CSS and is rejected
              with the instruction to type it CSS, so the 500-plus CSS entries
              keep their per-side semantics. The fingerprint is rref(S) and
              the WL signature carries X/Z/Y edge labels. A stabilizer code
              that is CSS up to single-qubit Cliffords on some qubits
              (is_css_up_to_local_clifford) is rejected with the fix spelled
              out, like the all-pure case: it carries nothing its CSS image
              does not, and that image belongs on the CSS board. CSS and
              stabilizer codes rank on separate leaderboards; nothing here
              compares across the two.
  locality    for a 2d-local-* track: a layout (coordinates for all n qubits
              plus the number of physical `layers`) is required; at most
              `layers` qubits per site and distinct sites
              >= 1 apart (no cramming a small radius); measured interaction
              radius (max check diameter) within the track cap. Coordinates
              are planar or 3D (one dimension per layout); a 3D layout gets
              the same honesty checks but no 2D-local class. Reports layout
              diagnostics (dimension, radius, qubits/site, spacing, density,
              bbox) and, for every accepted layout, a heuristic routing cost:
              the nearest-neighbor SWAPs an MST lower bound says each check
              needs to become connected on that layout (total and max over
              checks).
  modules     optional per-qubit module ids in the layout: every qubit must
              carry one; reports the checks spanning more than one module,
              the ports (distinct neighboring modules) per module, and the
              qubits per module, and earns the Layer-3 flag `modular`. No
              track or score reads it.
  diagnostics computed, never ranked (issue #1844): per side, the Tanner-graph
              girth, row and column weight profiles, and bounded trapping-set
              counts and, for CSS codes, the row-space intersection dimension,
              all read off H; for a laid-out code, the Euclidean support
              diameter of each stored distance witness. Reported under
              computed.diagnostics as evidence; no verdict depends on them.
"""

import collections
import glob
import hashlib
import itertools
import json
import math
import os
import re
import secrets
import sys

import numpy as np

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import family_rules
import gf2

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCHEMA_PATH = os.path.join(_HERE, "..", "schema", "code.schema.json")
try:
    import jsonschema

    with open(_SCHEMA_PATH) as _f:
        _SCHEMA = json.load(_f)
    _VALIDATOR = jsonschema.Draft202012Validator(_SCHEMA)
except Exception:
    jsonschema = None
    _SCHEMA = None
    _VALIDATOR = None

# minimal required structure, used when jsonschema is unavailable
_REQUIRED = ["schema_version", "name", "code_type", "n", "k", "checks", "distance", "provenance"]

# Layer-2 family vocabulary. Self-declared (not recoverable from H), used only as
# a filterable tag. Validated here too, so enforcement holds even when jsonschema
# is unavailable and the minimal structure check runs instead.
_FAMILIES = family_rules.FAMILIES
_NOVELTY = {"unknown", "known_parameters", "new_parameters"}

# Tier B benchmark metadata (issues #4601, #4603): optional and non-scoring.
# The schema holds the vocabulary and ranges; benchmark_checks() below holds
# the cross-field half. The required set is mirrored here so the minimal
# structure check still enforces the shape when jsonschema is unavailable.
_BENCHMARK_REQUIRED = (
    "hardware_track",
    "noise_model",
    "surface_baseline",
    "decoder",
    "resources",
    "logical_error_rate",
    "status",
    "method",
)
_BENCHMARK_SCHEMA_VERSIONS = ("0.6", "0.7", "0.8")

# Tier C architecture metadata (issues #4601, #4674): optional, non-scoring,
# and carried only together with a benchmark block, whose track, noise model,
# decoder, and baseline it inherits. architecture_checks() below holds the
# cross-field half; the required set, the parts, and the versions are
# mirrored here for the minimal structure check.
_ARCHITECTURE_REQUIRED = ("status", "method")
_ARCHITECTURE_PARTS = ("gadgets", "magic_states", "algorithm_estimate")
_ARCHITECTURE_SCHEMA_VERSIONS = ("0.7", "0.8")

# Top-level verified transversal-gate claims (schema 0.8, issues #1850 and #11082).
_TRANSVERSAL_SCHEMA_VERSIONS = ("0.8",)

# Public CI resource limits. Finite by design so malformed or hostile JSON
# cannot force unbounded work. The blocklength cap is a verification-budget
# rule: above it the distance gate cannot stand behind a claim. It has two
# tiers, see admissible(): any code up to BASE_MAX_N, and up to MAX_N only for
# sparse checks (weight <= EXT_MAX_CHECK_WEIGHT) with a claimed distance the
# gate's search can reach (d <= EXT_MAX_D). Raise-only, as the tooling improves.
MAX_SUBMISSION_BYTES = 5_000_000
BASE_MAX_N = 700
MAX_N = 1000
EXT_MAX_CHECK_WEIGHT = 8
EXT_MAX_D = 40
MAX_CHECKS_PER_SIDE = 10_000
MAX_CHECK_WEIGHT = 32
MAX_TOTAL_SUPPORT = 200_000
MAX_COORDINATES = MAX_N
MAX_DENSE_MATRIX_CELLS = 50_000_000
MAX_COMMUTATION_CELLS = 50_000_000


def admissible(n, max_check_weight, claimed_d):
    """The blocklength contract as one boolean: n <= BASE_MAX_N, or n <= MAX_N
    with max check weight <= EXT_MAX_CHECK_WEIGHT and claimed d <= EXT_MAX_D.
    Call it before searching, with the parameters a candidate would have, to
    know whether the board can accept it at all.
    """
    if n <= BASE_MAX_N:
        return True
    return n <= MAX_N and max_check_weight <= EXT_MAX_CHECK_WEIGHT and claimed_d <= EXT_MAX_D


def file_size_error(path):
    """Return a validation error string if a JSON submission file is too large."""
    try:
        size = os.path.getsize(path)
    except OSError as e:
        return f"could not stat file: {e}"
    if size > MAX_SUBMISSION_BYTES:
        return f"file has {size} bytes, limit is {MAX_SUBMISSION_BYTES}"
    return ""


def is_stabilizer(doc):
    """Report whether this is a general (non-CSS) stabilizer submission.

    An absent code_type means CSS, the only type before schema 0.4.
    """
    return isinstance(doc, dict) and doc.get("code_type") == "stabilizer"


def sides(doc):
    """Return the distance sides a document carries.

    ("X", "Z") for a CSS code; ("P",) for a general stabilizer code, whose
    single side is the Pauli weight.
    """
    return ("P",) if is_stabilizer(doc) else ("X", "Z")


def generator_supports(doc):
    """Return one qubit-index list per check, whatever the code type.

    The X rows then the Z rows of a CSS code, or the union of the X and Z
    supports of every generator of a stabilizer code (so a Y factor counts
    one qubit). This is the support every structural rule reads: check
    weight, Tanner connectivity, layout radius, module crossings, routing
    cost.
    """
    ck = doc["checks"]
    if is_stabilizer(doc):
        return [sorted(set(g["X"]) | set(g["Z"])) for g in ck["S"]]
    return ck["X"] + ck["Z"]


def stabilizer_matrices(doc):
    """Return (A, B) of a stabilizer submission.

    m x n int8 indicator matrices of the X and Z parts, so S = (A | B) is the
    binary symplectic check matrix.
    """
    n = doc["n"]
    S = doc["checks"]["S"]
    A = _matrix([g["X"] for g in S], n)
    B = _matrix([g["Z"] for g in S], n)
    return A, B


def witness_pauli(witness, n):
    """Return the (x, z) int8 vectors of a Pauli witness {"X": [...], "Z": [...]}."""
    return _vec(witness["X"], n), _vec(witness["Z"], n)


def pauli_weight(x, z):
    """Count the qubits a Pauli operator (x | z) acts on: a Y counts once."""
    return int((np.asarray(x) | np.asarray(z)).sum())


def symplectic_commutes(x, z, A, B):
    """Report whether the Pauli operator (x | z) commutes with every generator.

    The symplectic product of row i of S = (A | B) with (x | z) is
    A_i . z + B_i . x over GF(2), so this is (B | A) (x | z)^T = 0.
    """
    return not bool(((B @ x + A @ z) % 2).any())


def is_css_up_to_local_hadamard(A, B):
    """Find the qubits whose Hadamard conjugation makes every generator pure.

    Returns the sorted list of qubits whose Hadamard turns every generator of
    S = (A | B) into a pure-X or pure-Z operator, or None when no such subset
    exists.

    A Hadamard on qubit q swaps the X and Z parts of every generator on q. A
    Y factor (a qubit in both parts) stays Y, so any Y rules the map out at
    once. Otherwise each qubit of a generator carries one type t in {X, Z},
    and the generator is pure after the Hadamards h iff h_q xor h_r =
    t_q xor t_r for every two qubits q, r in its support: a system of parity
    constraints, solved exactly by union-find with parities in near-linear
    time. The solution is unique up to complementing a connected component
    (which swaps X and Z on that component's generators), so for a connected
    code there are exactly two: the one returned and its complement.

    Only a defense for the dedup gate: every CSS board code becomes a
    "non-CSS" code with the same parameters under a Hadamard on some qubits,
    and the stabilizer WL signature cannot see through that. The CSS code the
    subset maps to is what gets fingerprinted and compared with the board.
    """
    A = _as_int8(A)
    B = _as_int8(B)
    if (A & B).any():
        return None
    n = A.shape[1]
    parent = list(range(n))
    parity = [0] * n  # h_q xor h_parent[q]

    def find(q):
        """Return (root, h_q xor h_root), compressing the path.

        Iterative: n can be 1000 and the default recursion limit is not far
        above that.
        """
        path = []
        while parent[q] != q:
            path.append(q)
            q = parent[q]
        root, acc = q, 0
        for v in reversed(path):
            acc ^= parity[v]
            parity[v] = acc
            parent[v] = root
        return root, (parity[path[0]] if path else 0)

    for i in range(A.shape[0]):
        sup = np.nonzero(A[i] | B[i])[0]
        if len(sup) < 2:
            continue
        q0 = int(sup[0])
        t0 = int(B[i, q0])
        for qq in sup[1:]:
            q = int(qq)
            want = t0 ^ int(B[i, q])  # h_q0 xor h_q
            ra, pa = find(q0)
            rb, pb = find(q)
            if ra == rb:
                if pa ^ pb != want:
                    return None
            else:
                parent[rb] = ra
                parity[rb] = pa ^ pb ^ want
    # every root takes h = 0; the complement of a component is the other
    # solution and is handled by the caller (hadamard_css_images)
    return sorted(q for q in range(n) if find(q)[1])


def is_css_up_to_local_clifford(A, B):
    """Find single-qubit Cliffords that make every generator pure X or pure Z.

    Returns None when no such local Clifford exists, else (types, ops):
    types[i] is "X" or "Z", the letter generator i becomes, and ops maps each
    qubit whose Clifford is not the identity to the images of (X, Y, Z) under
    it, e.g. "ZYX" for a Hadamard, "YXZ" for S, "XZY" for sqrt(X).

    A single-qubit Clifford permutes the letters X, Y, Z on its qubit, so a
    local Clifford sends generator i to a pure operator iff every letter it
    carries lands on one target t_i in {X, Z}. The permutation on qubit q is
    injective, so two generators sharing q must get the same target when they
    carry the same letter there and different targets when they carry
    different letters; a qubit carrying all three letters rules the map out.
    That is a system of parity constraints on the t_i, solved exactly by
    union-find with parities, as is_css_up_to_local_hadamard solves the
    Hadamard case on the qubits. The solution is again unique up to
    complementing a connected component (the X/Z swap of its generators);
    per component this returns the side with fewer non-identity Cliffords,
    so the report names the smaller qubit set (a tie keeps the root typed X).

    Subsumes the Hadamard solver: a Hadamard is the local Clifford that fixes
    Y, so whatever that finds, this finds too.
    """
    A = _as_int8(A)
    B = _as_int8(B)
    m, n = A.shape
    # letter of generator i on qubit q: 1 = X, 2 = Z, 3 = Y
    letter = A.astype(np.int8) + 2 * B.astype(np.int8)
    parent = list(range(m))
    parity = [0] * m  # t_i xor t_parent[i]

    def find(i):
        path = []
        while parent[i] != i:
            path.append(i)
            i = parent[i]
        root, acc = i, 0
        for v in reversed(path):
            acc ^= parity[v]
            parity[v] = acc
            parent[v] = root
        return root, (parity[path[0]] if path else 0)

    def unite(i, j, want):
        """Impose t_i xor t_j = want; False on a contradiction."""
        ri, pi = find(i)
        rj, pj = find(j)
        if ri == rj:
            return pi ^ pj == want
        parent[rj] = ri
        parity[rj] = pi ^ pj ^ want
        return True

    present = {}  # qubit -> {letter: first generator carrying it}
    for q in range(n):
        gens = np.nonzero(letter[:, q])[0]
        if len(gens) == 0:
            continue
        first = {}
        for ii in gens:
            i = int(ii)
            L = int(letter[i, q])
            if L in first:
                if not unite(first[L], i, 0):
                    return None
            else:
                first[L] = i
        if len(first) > 2:
            return None
        if len(first) == 2:
            i, j = first.values()
            if not unite(i, j, 1):
                return None
        present[q] = first
    roots = [find(i) for i in range(m)]
    types = ["Z" if p else "X" for _, p in roots]
    name = {1: "X", 2: "Z", 3: "Y"}
    swap = {"X": "Z", "Z": "X"}

    def perm_on(first, flip):
        """Images of (X, Y, Z) on a qubit carrying the letters in `first`.

        With this component's types as found or (flip) swapped. The letters
        q carries go to their generators' targets; whatever is left goes to
        Y (two letters present) or stays put where it can.
        """
        img = {name[L]: (swap[types[i]] if flip else types[i]) for L, i in first.items()}
        if len(img) == 1:
            ((L, t),) = img.items()
            if L != t:
                other = ({"X", "Y", "Z"} - {L, t}).pop()
                img[t] = L  # swap the two, fix the third
                img[other] = other
        else:
            rest = ({"X", "Y", "Z"} - set(img)).pop()
            img[rest] = "Y"
        return "".join(img.get(L, L) for L in "XYZ")

    # every generator on a qubit sits in one component, so the choice of
    # side is per component: take the one with fewer non-identity Cliffords
    by_comp = {}
    for q, first in present.items():
        r = roots[next(iter(first.values()))][0]
        by_comp.setdefault(r, []).append((q, perm_on(first, False), perm_on(first, True)))
    ops = {}
    for r, rows in by_comp.items():
        flip = sum(p1 != "XYZ" for _, _, p1 in rows) < sum(p0 != "XYZ" for _, p0, _ in rows)
        if flip:
            for i in range(m):
                if roots[i][0] == r:
                    types[i] = swap[types[i]]
        for q, p0, p1 in rows:
            perm = p1 if flip else p0
            if perm != "XYZ":
                ops[q] = perm
    return types, ops


def clifford_css_images(doc, types):
    """Return the CSS documents a stabilizer code maps to under local Cliffords.

    `types` comes from is_css_up_to_local_clifford: generator i becomes a pure
    operator of that letter on its full support (a Y counts as one qubit).
    The result is the mapped code and its X/Z swap, as hadamard_css_images
    returns, each shaped so signature() and the fingerprint apply.
    """
    X, Z = [], []
    for g, t in zip(doc["checks"]["S"], types):
        (X if t == "X" else Z).append(sorted(set(g["X"]) | set(g["Z"])))
    base = {"n": doc["n"], "k": doc["k"], "distance": {"d": doc["distance"]["d"]}}
    return [dict(base, code_type="CSS", checks={"X": X, "Z": Z}), dict(base, code_type="CSS", checks={"X": Z, "Z": X})]



def _lc_positions(v):
    while v:
        b = v & -v
        yield b.bit_length() - 1
        v ^= b


def _lc_rref(rows, width, track=False):
    work = list(rows)
    coeff = [1 << i for i in range(len(work))]
    pivots = []
    for j in range(width):
        k = len(pivots)
        p = next((i for i in range(k, len(work)) if (work[i] >> j) & 1), None)
        if p is None:
            continue
        work[k], work[p] = work[p], work[k]
        coeff[k], coeff[p] = coeff[p], coeff[k]
        for i in range(len(work)):
            if i != k and (work[i] >> j) & 1:
                work[i] ^= work[k]
                if track:
                    coeff[i] ^= coeff[k]
        pivots.append(j)
    if track:
        return work[:len(pivots)], pivots, coeff[:len(pivots)]
    return work[:len(pivots)], pivots


def _lc_factors(g, n):
    parent = list(range(n))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for row in g:
        support = sorted({j // 2 for j in _lc_positions(row)})
        for j in support[1:]:
            parent[root(j)] = root(support[0])
    components = {}
    for i in range(n):
        components.setdefault(root(i), []).append(i)
    return sorted(components.values(), key=lambda c: c[0])


def _lc_restrict(row, component):
    return sum(((row >> (2 * i)) & 3) << (2 * j) for j, i in enumerate(component))


def _lc_preserving_equations(g, pivots, n):
    nonpivots = [j for j in range(2 * n) if j not in set(pivots)]
    contributors = [[p for row, p in zip(g, pivots) if (row >> j) & 1] for j in nonpivots]
    for row in g:
        gp = []
        for i in range(n):
            x = (row >> (2 * i)) & 1
            z = (row >> (2 * i + 1)) & 1
            gp.append((x << (3 * i)) ^ (z << (3 * i + 2)))
            gp.append((x << (3 * i + 1)) ^ (z << (3 * i)) ^ (z << (3 * n)))
        for j, used in zip(nonpivots, contributors):
            equation = gp[j]
            for p in used:
                equation ^= gp[p]
            yield equation


def _lc_reduce(equations, width, piv=None):
    piv = {} if piv is None else dict(piv)
    mask = (1 << width) - 1
    for value in equations:
        while value & mask:
            p = ((value & mask) & -(value & mask)).bit_length() - 1
            if p not in piv:
                piv[p] = value
                break
            value ^= piv[p]
        else:
            if (value >> width) & 1:
                return None
    return piv


def _lc_backsub(piv, width):
    answer = 0
    for p in sorted(piv, reverse=True):
        rhs = ((piv[p] >> width) & 1) ^ ((piv[p] & answer).bit_count() & 1)
        answer |= rhs << p
    return answer


def _lc_solve(equations, width):
    piv = _lc_reduce(equations, width)
    if piv is None:
        return None, 0
    return _lc_backsub(piv, width), len(piv)


def _lc_witness(a, b, c):
    assert b * c == 0

    def left(v):
        x, z = v
        return (a * x ^ b * z, c * x ^ (1 ^ a) * z)

    vectors = [(1, 0), (0, 1), (1, 1)]
    u = next(v for v in vectors if left(v) == v)
    w = next(v for v in vectors if left(v) == (0, 0))
    return u[0], w[0], u[1], w[1]


def _lc_act(rows, qs):
    out = []
    for row in rows:
        value = 0
        for i, (a, b, c, d) in enumerate(qs):
            x = (row >> (2 * i)) & 1
            z = (row >> (2 * i + 1)) & 1
            value |= (x * a ^ z * c) << (2 * i)
            value |= (x * b ^ z * d) << (2 * i + 1)
        out.append(value)
    return out


def _lc_recognize(rows, n):
    g, g_pivots = _lc_rref(rows, 2 * n)
    qs = [None] * n
    components = _lc_factors(g, n)
    for component in components:
        size = len(component)
        if size == n and component == list(range(n)):
            local, pivots = g, g_pivots
        else:
            local, pivots = _lc_rref([_lc_restrict(row, component) for row in g], 2 * size)
        base_piv = _lc_reduce(_lc_preserving_equations(local, pivots, size), 3 * size)
        if base_piv is None:
            return None
        answer = None
        for anchor in (1, 2):
            piv = _lc_reduce((1 << anchor,), 3 * size, piv=base_piv)
            if piv is not None:
                answer = _lc_backsub(piv, 3 * size)
                break
        if answer is None:
            return None
        for j, i in enumerate(component):
            qs[i] = _lc_witness(
                (answer >> (3 * j)) & 1,
                (answer >> (3 * j + 1)) & 1,
                (answer >> (3 * j + 2)) & 1,
            )
    transformed = _lc_act(rows, qs)
    xmask = sum(1 << (2 * i) for i in range(n))
    zmask = xmask << 1
    pure_x = list(dict.fromkeys(row & xmask for row in transformed if row & xmask))
    pure_z = list(dict.fromkeys(row & zmask for row in transformed if row & zmask))
    return {"q": qs, "pure_rows": pure_x + pure_z, "x_count": len(pure_x), "rank": len(g)}


def _lc_letter(x, z):
    if x and not z:
        return "X"
    if z and not x:
        return "Z"
    if x and z:
        return "Y"
    return "I"


def group_lc_css(A, B):
    """Test whether the stabilizer group spanned by (A | B) is CSS up to local Cliffords.

    A ``dict`` return is self-certifying: every per-qubit map is an invertible
    single-qubit Clifford and the transformed X/Z projections satisfy
    ``rank(H_X) + rank(H_Z) == rank(S)`` with ``H_X @ H_Z^T == 0``. The
    nonlinear ``b*c == 0`` constraint is anchored only at the first qubit of
    each connected component, and a solution violating it elsewhere falls back
    to ``None``; that is a completeness gap, not a soundness one.
    """
    A = _as_int8(A)
    B = _as_int8(B)
    m, n = A.shape
    rows = []
    for i in range(m):
        val = 0
        for q in range(n):
            x = int(A[i, q]) & 1
            z = int(B[i, q]) & 1
            if x:
                val |= 1 << (2 * q)
            if z:
                val |= 1 << (2 * q + 1)
        rows.append(val)
    try:
        rec = _lc_recognize(rows, n)
    except (AssertionError, StopIteration):
        return None
    if rec is None:
        return None
    qs = rec["q"]
    ops = {}
    for i, q in enumerate(qs):
        a, b, c, d = q
        imgX = _lc_letter(a, b)
        imgY = _lc_letter(a ^ c, b ^ d)
        imgZ = _lc_letter(c, d)
        s = imgX + imgY + imgZ
        if s != "XYZ":
            ops[i] = s
    pure_X = []
    pure_Z = []
    for row in rec["pure_rows"]:
        xbits = 0
        zbits = 0
        for q in range(n):
            if (row >> (2 * q)) & 1:
                xbits |= 1 << q
            if (row >> (2 * q + 1)) & 1:
                zbits |= 1 << q
        if zbits == 0 and xbits != 0:
            pure_X.append(sorted(q for q in range(n) if (xbits >> q) & 1))
        elif xbits == 0 and zbits != 0:
            pure_Z.append(sorted(q for q in range(n) if (zbits >> q) & 1))
    S = np.hstack([A, B]) if m > 0 else np.zeros((0, 2 * n), dtype=np.int8)
    r = int(gf2.rank(S)) if m > 0 else 0
    HX = _matrix(pure_X, n)
    HZ = _matrix(pure_Z, n)
    if int(gf2.rank(HX)) + int(gf2.rank(HZ)) != r:
        return None
    if len(pure_X) > 0 and len(pure_Z) > 0:
        if (HX @ HZ.T % 2).any():
            return None
    return {"ops": ops, "pure_X": pure_X, "pure_Z": pure_Z, "rank": r}


def group_clifford_css_images(doc, conv):
    n = doc["n"]
    X = [sorted(s) for s in conv["pure_X"]]
    Z = [sorted(s) for s in conv["pure_Z"]]
    base = {"n": n, "k": doc["k"], "distance": {"d": doc["distance"]["d"]}}
    return [dict(base, code_type="CSS", checks={"X": X, "Z": Z}),
            dict(base, code_type="CSS", checks={"X": Z, "Z": X})]


def hadamard_css_images(doc, hadamard_qubits):
    """Return the CSS documents a stabilizer code maps to under local Hadamards.

    `hadamard_qubits` comes from is_css_up_to_local_hadamard. The result is a
    list of two shape-minimal CSS docs, the mapped code and its X/Z swap (the
    complement subset gives exactly the swap), each carrying n, k, d, checks
    so signature() and the fingerprint apply to it as to a board entry.
    """
    n = doc["n"]
    h = set(hadamard_qubits)
    X, Z = [], []
    for g in doc["checks"]["S"]:
        xs, zs = set(g["X"]), set(g["Z"])
        xs, zs = (xs - h) | (zs & h), (zs - h) | (xs & h)
        if xs and zs:
            raise ValueError("Hadamard subset does not make every generator pure")
        (X if xs else Z).append(sorted(xs or zs))
    base = {"n": n, "k": doc["k"], "distance": {"d": doc["distance"]["d"]}}
    return [dict(base, code_type="CSS", checks={"X": X, "Z": Z}), dict(base, code_type="CSS", checks={"X": Z, "Z": X})]


def css_local_hadamard_images(doc, max_images=1024):
    """Return the CSS images of a CSS code under local Hadamards, identity aside.

    A Hadamard on a qubit subset h sends a pure-X generator with support S to
    X-part ``S - h`` and Z-part ``S & h``, so the image is CSS only when every
    generator's support lies wholly inside or wholly outside h. Two qubits
    sharing a generator must therefore fall on the same side, which makes h a
    union of connected components of the graph joining qubits that share a
    generator. For a connected code the only choices are the empty set and
    everything, so the sole image is the X/Z swap; a code of c components has
    2^c choices and this returns all of them but the identity.

    Each image carries n, k, d and checks, so signature() and css_fingerprint()
    apply to it as they do to a board entry. Returns (images, capped) where
    capped is True when 2^c exceeded max_images and the enumeration was cut.
    """
    n = doc["n"]
    X = [sorted(r) for r in doc["checks"]["X"]]
    Z = [sorted(r) for r in doc["checks"]["Z"]]

    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for rows in (X, Z):
        for r in rows:
            if not r:
                continue
            a = find(r[0])
            for q in r[1:]:
                b = find(q)
                if a != b:
                    parent[b] = a
    comps = {}
    for q in range(n):
        comps.setdefault(find(q), []).append(q)
    comp_list = list(comps.values())

    capped = len(comp_list) > 20 or (1 << len(comp_list)) > max_images
    if capped:
        # every code on the board today is connected, so this is a guard
        # rather than a path: fall back to the swap, which is always admissible
        comp_list = [list(range(n))]

    base = {"n": n, "k": doc["k"], "distance": {"d": doc["distance"]["d"]}}
    out, seen = [], set()
    for mask in range(1, 1 << len(comp_list)):
        h = set()
        for i, comp in enumerate(comp_list):
            if mask >> i & 1:
                h |= set(comp)
        nx = [r for r in X if not (set(r) & h)] + [r for r in Z if set(r) <= h]
        nz = [r for r in X if set(r) <= h] + [r for r in Z if not (set(r) & h)]
        key = (tuple(sorted(map(tuple, nx))), tuple(sorted(map(tuple, nz))))
        if key in seen:
            continue
        seen.add(key)
        out.append(dict(base, code_type="CSS", checks={"X": nx, "Z": nz}))
    return out, capped


def css_fingerprint(HX, HZ, *, rref_x=None, rref_z=None):
    """Exact-duplicate fingerprint of a CSS code (see _verify_semantic)."""
    import hashlib

    rx_mat = gf2.rref(HX)[0] if rref_x is None else rref_x
    rz_mat = gf2.rref(HZ)[0] if rref_z is None else rref_z
    fp = rx_mat.tobytes() + b"|" + rz_mat.tobytes()
    return hashlib.sha256(fp).hexdigest()[:16]


def css_row_space_intersection_dimension(HX, HZ, rank_HX=None, rank_HZ=None):
    """Return dim(row(HX) intersection row(HZ)) over GF(2).

    This is invariant under generator-basis changes, qubit permutations, and
    exchanging X and Z. Different values therefore rule out equivalence under
    those transformations; equal values do not establish equivalence.

    Precomputed ranks may be supplied by verifier callers that already have
    them; standalone callers get the same result with ranks computed here.
    """
    rx = gf2.rank(HX) if rank_HX is None else rank_HX
    rz = gf2.rank(HZ) if rank_HZ is None else rank_HZ
    return int(rx + rz - gf2.rank(np.vstack((HX, HZ))))


def _as_int8(M):
    return (np.asarray(M, dtype=np.int8) % 2).astype(np.int8)


def resource_errors(doc):
    """Resource caps checked before dense matrices are allocated."""
    n = doc["n"]
    supports = generator_supports(doc)
    errs = []
    max_weight = max((len(s) for s in supports), default=0)
    claimed = (doc.get("distance") or {}).get("d")
    claimed = claimed if isinstance(claimed, int) else 0
    if not admissible(n, max_weight, claimed):
        if n > MAX_N:
            errs.append(f"n={n} exceeds the blocklength cap {MAX_N}")
        else:
            errs.append(
                f"n={n} is above {BASE_MAX_N}, where the cap admits only "
                f"max check weight <= {EXT_MAX_CHECK_WEIGHT} and claimed "
                f"d <= {EXT_MAX_D} (found weight {max_weight}, claimed "
                f"d {claimed})"
            )
    if is_stabilizer(doc):
        # one matrix S = (A | B), m x 2n; isotropy is the m x m product
        m = len(doc["checks"]["S"])
        blocks = [("checks.S", m)]
        dense = [("S", m * 2 * n)]
        comm_label, comm_cells = "A B^T + B A^T isotropy", m * m
    else:
        X, Z = doc["checks"]["X"], doc["checks"]["Z"]
        blocks = [("checks.X", len(X)), ("checks.Z", len(Z))]
        dense = [("H_X", len(X) * n), ("H_Z", len(Z) * n)]
        comm_label, comm_cells = "H_X H_Z^T commutation", len(X) * len(Z)
    for label, rows in blocks:
        if rows > MAX_CHECKS_PER_SIDE:
            errs.append(f"{label} has {rows} rows, limit is {MAX_CHECKS_PER_SIDE}")
    total_support = sum(len(s) for s in supports)
    if total_support > MAX_TOTAL_SUPPORT:
        errs.append(f"total support entries {total_support} exceeds limit {MAX_TOTAL_SUPPORT}")
    if max_weight > MAX_CHECK_WEIGHT:
        errs.append(f"max check weight {max_weight} exceeds limit {MAX_CHECK_WEIGHT}")
    for label, cells in dense:
        if cells > MAX_DENSE_MATRIX_CELLS:
            errs.append(f"{label} dense allocation would have {cells} cells, limit is {MAX_DENSE_MATRIX_CELLS}")
    if comm_cells > MAX_COMMUTATION_CELLS:
        errs.append(f"{comm_label} check would have {comm_cells} cells, limit is {MAX_COMMUTATION_CELLS}")
    loc = doc.get("locality") or {}
    coords = loc.get("coordinates") or []
    if len(coords) > MAX_COORDINATES:
        errs.append(f"locality.coordinates has {len(coords)} points, limit is {MAX_COORDINATES}")
    modules = loc.get("modules") or []
    if len(modules) > MAX_COORDINATES:
        errs.append(f"locality.modules has {len(modules)} entries, limit is {MAX_COORDINATES}")
    return errs


def _checkout_codes_dir():
    """Return this checkout's codes/: where verify() reads the entries a document names."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "codes")


def renamed_codes(gone, added):
    """Return {old slug: new slug} for the removed entries whose code comes back under one new name.

    ``gone`` and ``added`` map the slugs a change removes and adds to their
    documents (None for one that could not be read). An entry is renamed when
    exactly one added entry has its n, k, code_type and checks. Reading the
    documents rather than git's similarity score is the point: a deletion next
    to some other new code is not a rename, however alike the two files look.

    check_authorship.py (who may repoint a reference) and gate_changed.py
    (what the reference may resolve to) both ask this function, so a repoint
    the first accepts is one the second can follow.
    """

    def code_of(doc):
        if not isinstance(doc, dict) or not doc.get("checks"):
            return None
        return [doc.get(key) for key in ("n", "k", "code_type", "checks")]

    new_codes = {slug: code_of(doc) for slug, doc in added.items()}
    out = {}
    for old, doc in gone.items():
        code = code_of(doc)
        matches = [new for new, new_code in new_codes.items() if code is not None and new_code == code]
        if len(matches) == 1:
            out[old] = matches[0]
    return out


def _board_code(slug, renamed=None):
    """Return the board entry a document names as ``slug``, or None if there is none.

    That is codes/<slug>.json in this checkout. When the file is absent it is
    the document ``renamed`` holds under the slug: an entry this checkout has
    under an older name, which the change being verified moves to this one
    with its code unchanged (gate_changed.renamed_entry_docs builds the map). A
    pull request's submission is verified from the base branch's checkout,
    which does not have the new name until the merge.
    """
    path = os.path.join(_checkout_codes_dir(), f"{slug}.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return (renamed or {}).get(slug)
    except (OSError, ValueError):
        return None


def _resource_total(block):
    """Physical qubits of one memory experiment: the stated total, else data plus ancillas."""
    return block.get("total_qubits", block["data_qubits"] + block["ancilla_qubits"])


def benchmark_checks(doc, record, renamed=None):
    """Check the optional ``benchmark`` block against the entry and the board.

    Issues #4601 and #4603. Records the cross-field checks through ``record``
    and returns the summary kept under ``report["computed"]["benchmark"]``.
    The block is non-scoring, so nothing
    here moves a verdict on the code; a block that contradicts the entry (the
    candidate's data qubits are not ``n``, a total that is not its data plus
    ancillas, a baseline that is not on the board or encodes fewer logical
    qubits than this entry, a baseline count that is not the baseline's) fails
    the document, the way a layout that does not cover the qubits does. The
    schema holds the types and ranges; this is the cross-field half.
    """
    b = doc["benchmark"]
    n, k = doc["n"], doc["k"]
    cand, base = b["resources"]["candidate"], b["resources"]["baseline"]
    record(
        "benchmark_candidate_data_qubits",
        cand["data_qubits"] == n,
        f"benchmark.resources.candidate.data_qubits={cand['data_qubits']}, n={n}",
    )
    bad_totals = [
        side
        for side, blk in (("candidate", cand), ("baseline", base))
        if "total_qubits" in blk and blk["total_qubits"] != blk["data_qubits"] + blk["ancilla_qubits"]
    ]
    record(
        "benchmark_qubit_totals",
        not bad_totals,
        "total_qubits = data_qubits + ancilla_qubits"
        + (f"; violated by {', '.join(bad_totals)}" if bad_totals else ""),
    )
    sb = b["surface_baseline"]
    bn = None
    if "slug" in sb:
        bdoc = _board_code(sb["slug"], renamed)
        on_board = isinstance(bdoc, dict) and all(isinstance(bdoc.get(f), int) for f in ("n", "k"))
        record(
            "benchmark_baseline_on_board",
            on_board,
            f"codes/{sb['slug']}.json" + ("" if on_board else " is not a board entry"),
        )
        baseline = {"slug": sb["slug"]}
        if on_board:
            bn, bk = bdoc["n"], bdoc["k"]
            record(
                "benchmark_baseline_k",
                bk >= k,
                f"baseline k={bk}, entry k={k}: the baseline must encode at least as many logical qubits",
            )
            baseline.update(n=bn, k=bk)
    else:
        d = sb["patches"]["d"]
        bn = k * d * d
        baseline = {"patches": {"count": k, "d": d}, "n": bn, "k": k}
    if bn is not None:
        record(
            "benchmark_baseline_data_qubits",
            base["data_qubits"] == bn,
            f"benchmark.resources.baseline.data_qubits={base['data_qubits']}, baseline data qubits={bn}",
        )
    ler = b["logical_error_rate"]
    ct, bt = _resource_total(cand), _resource_total(base)
    meets = ler["candidate"] <= ler["target"]
    return {
        "status": b["status"],
        "hardware_track": b["hardware_track"],
        "noise": {"kind": b["noise_model"]["kind"], "p": b["noise_model"]["p"]},
        "baseline": baseline,
        "candidate_total_qubits": ct,
        "baseline_total_qubits": bt,
        "qubit_ratio": round(bt / ct, 4) if ct else None,
        "meets_target": bool(meets),
        "fewer_qubits": bool(ct < bt),
        "beats_baseline": bool(meets and ct < bt),
    }


def _baseline_block(doc, renamed=None):
    """Return (n, k) of one block of the benchmark baseline.

    The entry's own n and k for a slug, (d^2, 1) for rotated patches, and
    None when the slug is not on the board (benchmark_baseline_on_board has
    failed already).
    """
    sb = doc["benchmark"]["surface_baseline"]
    if "slug" in sb:
        bdoc = _board_code(sb["slug"], renamed)
        if isinstance(bdoc, dict) and all(isinstance(bdoc.get(f), int) for f in ("n", "k")):
            return bdoc["n"], bdoc["k"]
        return None
    d = sb["patches"]["d"]
    return d * d, 1


def architecture_checks(doc, record, renamed=None):
    """Check the optional ``architecture`` block against the entry and the board.

    Issues #4601 and #4674. The block is non-scoring, so nothing here moves a
    verdict on the code; a block that contradicts the entry fails the
    document, as a benchmark block does: a gadget cannot claim a fault
    distance above ``d`` or act on b blocks with fewer than b n data qubits,
    a partner code must be on the board, each side of the algorithm estimate
    must hold its logical qubits in enough blocks and count at least their
    data qubits, the factories must fit in the candidate's qubits, and a
    distillation or cultivation protocol must deliver a lower error rate
    than it consumes. The schema holds the types and ranges, and its rule
    that ties the block to ``benchmark`` has already held when this runs.
    """
    a = doc["architecture"]
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
    out = {"status": a["status"]}
    gadgets = a.get("gadgets") or []
    if gadgets:
        over = [g["operation"] for g in gadgets if g["fault_distance"] > d]
        record(
            "architecture_gadget_fault_distance",
            not over,
            f"every gadget fault distance <= d={d}" + (f"; above it: {', '.join(over)}" if over else ""),
        )
        short = [g["operation"] for g in gadgets if g["resources"]["data_qubits"] < g["blocks"] * n]
        record(
            "architecture_gadget_data_qubits",
            not short,
            f"every gadget counts at least blocks x n={n} data qubits"
            + (f"; short: {', '.join(short)}" if short else ""),
        )
        bad_totals = [
            g["operation"]
            for g in gadgets
            if "total_qubits" in g["resources"]
            and g["resources"]["total_qubits"] != g["resources"]["data_qubits"] + g["resources"]["ancilla_qubits"]
        ]
        record(
            "architecture_qubit_totals",
            not bad_totals,
            "total_qubits = data_qubits + ancilla_qubits"
            + (f"; violated by {', '.join(bad_totals)}" if bad_totals else ""),
        )
        partners = sorted({g["partner"] for g in gadgets if "partner" in g})
        if partners:
            missing = [s for s in partners if not isinstance(_board_code(s, renamed), dict)]
            record(
                "architecture_partner_on_board",
                not missing,
                ", ".join(f"codes/{s}.json" for s in partners)
                + (f"; not a board entry: {', '.join(missing)}" if missing else ""),
            )
        out["gadgets"] = [
            {
                "kind": g["kind"],
                "operation": g["operation"],
                "blocks": g["blocks"],
                "fault_distance": g["fault_distance"],
                "total_qubits": _resource_total(g["resources"]),
            }
            for g in gadgets
        ]
    ms = a.get("magic_states")
    if ms is not None:
        if ms["protocol"] in ("distillation", "cultivation") and "input_error_rate" in ms:
            record(
                "architecture_magic_state_gain",
                ms["output_error_rate"] < ms["input_error_rate"],
                f"{ms['protocol']} delivers {ms['output_error_rate']} from {ms['input_error_rate']}",
            )
        out["magic_states"] = {
            "protocol": ms["protocol"],
            "state": ms["state"],
            "output_error_rate": ms["output_error_rate"],
        }
    est = a.get("algorithm_estimate")
    if est is not None:
        base_nk = _baseline_block(doc, renamed)
        if "baseline_patch_distance" in est:
            pd = est["baseline_patch_distance"]
            base_nk = (pd * pd, 1)
        sides = [("candidate", est["candidate"], n, k)]
        if base_nk is not None:
            sides.append(("baseline", est["baseline"], base_nk[0], base_nk[1]))
        held = {side: blk.get("logical_qubits", est["logical_qubits"]) for side, blk, _, _ in sides}
        short = [
            f"{side}: {blk['code_blocks']} blocks x k={kk} < {held[side]}"
            for side, blk, _, kk in sides
            if blk["code_blocks"] * kk < held[side]
        ]
        record(
            "architecture_blocks_cover_logical_qubits",
            not short,
            f"code_blocks x k >= logical qubits held, {est['logical_qubits']} in the workload"
            + (f"; short: {'; '.join(short)}" if short else ""),
        )
        short = [
            f"{side}: {blk['physical_qubits']} < {blk['code_blocks']} blocks x n={nn}"
            for side, blk, nn, _ in sides
            if blk["physical_qubits"] < blk["code_blocks"] * nn
        ]
        record(
            "architecture_physical_qubits_cover_blocks",
            not short,
            "physical_qubits >= code_blocks x n of the code" + (f"; short: {'; '.join(short)}" if short else ""),
        )
        cand = est["candidate"]
        if ms is not None and "factories" in cand and "qubits_per_factory" in ms:
            footprint = cand["factories"] * ms["qubits_per_factory"]
            record(
                "architecture_factory_footprint",
                footprint <= cand["physical_qubits"],
                f"{cand['factories']} factories x {ms['qubits_per_factory']} qubits = "
                f"{footprint} within candidate.physical_qubits={cand['physical_qubits']}",
            )
        cp, bp = cand["physical_qubits"], est["baseline"]["physical_qubits"]
        summary = {
            "workload": est["workload"],
            "logical_qubits": est["logical_qubits"],
            "target": est["logical_error_rate_target"],
            "baseline_block": ({"n": base_nk[0], "k": base_nk[1]} if base_nk else None),
            "candidate_physical_qubits": cp,
            "baseline_physical_qubits": bp,
            "qubit_ratio": round(bp / cp, 4),
            "fewer_qubits": bool(cp < bp),
        }
        cv, bv = cand.get("spacetime_volume"), est["baseline"].get("spacetime_volume")
        if cv and bv:
            summary["spacetime_ratio"] = round(bv / cv, 4)
            summary["less_spacetime"] = bool(cv < bv)
        out["algorithm_estimate"] = summary
    return out


def structure_errors(doc):
    """Return a list of human-readable structural problems, or [] if the doc
    conforms. Uses jsonschema when installed, else a minimal key/type check.
    """
    if not isinstance(doc, dict):
        return ["top-level value is not a JSON object"]
    if _VALIDATOR is not None:
        errs = [
            f"{'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}"
            for e in sorted(_VALIDATOR.iter_errors(doc), key=lambda e: list(e.path))
        ]
    else:
        errs = [f"missing field: {k}" for k in _REQUIRED if k not in doc]
        if is_stabilizer(doc):
            if "checks" in doc and not (isinstance(doc["checks"], dict) and "S" in doc["checks"]):
                errs.append("checks must have an S generator list")
            if "distance" in doc and not (
                isinstance(doc["distance"], dict) and all(k in doc["distance"] for k in ("d", "P"))
            ):
                errs.append("distance must have d and a P witness block")
            if "circuit" in doc and (
                isinstance(doc.get("circuit"), dict)
                and ("gates" in doc["circuit"] or "logicals" in doc["circuit"])
            ):
                errs.append("transversal gate claims are not accepted on a stabilizer entry")
            if "transversal_gates" in doc:
                errs.append("transversal gate claims are not accepted on a stabilizer entry")
        else:
            if "checks" in doc and not (
                isinstance(doc["checks"], dict) and "X" in doc["checks"] and "Z" in doc["checks"]
            ):
                errs.append("checks must have X and Z support lists")
            if "distance" in doc and not (
                isinstance(doc["distance"], dict) and all(k in doc["distance"] for k in ("d", "X", "Z"))
            ):
                errs.append("distance must have d, X, and Z witness blocks")
            if "transversal_gates" in doc:
                tg = doc.get("transversal_gates")
                if not isinstance(tg, dict):
                    errs.append("transversal_gates must be an object")
                elif "gates" not in tg:
                    # logicals is optional: basis-free claims (no
                    # logical_action) need no basis, and transversal_gates.py
                    # refuses an explicit action declared without one
                    errs.append("transversal_gates requires gates")
                if isinstance(doc.get("circuit"), dict) and (
                    "gates" in doc["circuit"] or "logicals" in doc["circuit"]
                ):
                    errs.append("transversal_gates and circuit.gates/circuit.logicals cannot both be declared")
                if doc.get("schema_version") not in _TRANSVERSAL_SCHEMA_VERSIONS:
                    errs.append("transversal_gates requires schema_version 0.8")
        if "locality" in doc and not (
            isinstance(doc["locality"], dict) and "coordinates" in doc["locality"] and "layers" in doc["locality"]
        ):
            errs.append("locality must have coordinates and layers")
        if "benchmark" in doc:
            if not isinstance(doc["benchmark"], dict):
                errs.append("benchmark must be an object")
            else:
                errs += [f"benchmark missing field: {k}" for k in _BENCHMARK_REQUIRED if k not in doc["benchmark"]]
                if doc.get("schema_version") not in _BENCHMARK_SCHEMA_VERSIONS:
                    errs.append("benchmark requires schema_version 0.6 or later")
        if "architecture" in doc:
            if not isinstance(doc["architecture"], dict):
                errs.append("architecture must be an object")
            else:
                errs += [
                    f"architecture missing field: {k}" for k in _ARCHITECTURE_REQUIRED if k not in doc["architecture"]
                ]
                if not any(k in doc["architecture"] for k in _ARCHITECTURE_PARTS):
                    errs.append("architecture needs gadgets, magic_states, or algorithm_estimate")
                if "benchmark" not in doc:
                    errs.append("architecture requires a benchmark block")
                if doc.get("schema_version") not in _ARCHITECTURE_SCHEMA_VERSIONS:
                    errs.append("architecture requires schema_version 0.7 or later")
    if errs:
        return errs
    return resource_errors(doc)


def _computed_k(doc):
    """K from the matrices, so the signature cannot depend on a claim."""
    n = doc["n"]
    HX = _matrix(doc["checks"]["X"], n)
    HZ = _matrix(doc["checks"]["Z"], n)
    return n - gf2.rank(HX) - gf2.rank(HZ)


def signature(doc, *, computed_k=None):
    """Permutation-invariant fingerprint via Weisfeiler-Leman color refinement
    on the Tanner graph (qubits + X-checks + Z-checks). Two codes equal up to a
    qubit permutation must share this hash; differing hashes are provably
    inequivalent. A collision only FLAGS a possible duplicate (WL is a strong
    necessary condition, not a complete equivalence test). Much finer than a
    plain degree multiset: it propagates neighborhood structure several hops.

    A stabilizer code takes the labeled variant (_signature_stabilizer); the
    CSS path below is unchanged, so every existing entry keeps its hash.
    """
    import hashlib

    if is_stabilizer(doc):
        return _signature_stabilizer(doc)
    n = doc["n"]
    X, Z = doc["checks"]["X"], doc["checks"]["Z"]
    mx = len(X)
    # node ids: qubit q -> q; X-check i -> n+i; Z-check j -> n+mx+j
    nbr = [[] for _ in range(n + mx + len(Z))]
    for i, s in enumerate(X):
        for q in s:
            nbr[q].append(n + i)
            nbr[n + i].append(q)
    for j, s in enumerate(Z):
        for q in s:
            nbr[q].append(n + mx + j)
            nbr[n + mx + j].append(q)
    # initial colors by node type: qubit=0, X-check=1, Z-check=2
    color = [0] * n + [1] * mx + [2] * len(Z)
    for _ in range(min(6, len(nbr))):
        keyed = [(color[v], tuple(sorted(color[u] for u in nbr[v]))) for v in range(len(nbr))]
        order = {k: idx for idx, k in enumerate(sorted(set(keyed)))}
        newc = [order[k] for k in keyed]
        if newc == color:
            break
        color = newc
    cert = sorted(color)  # permutation-invariant multiset of final colors
    # The payload must be a function of the CODE, not of what an entry claims
    # about it. It used to carry doc["distance"]["d"], so tightening a distance
    # changed the hash of matrices that had not moved, and two equivalent codes
    # submitted at different claimed distances never collided (issue #1650).
    # k is recomputed rather than read, for the same reason; the check-weight
    # profile replaces the discrimination that d was accidentally providing,
    # since WL refinement on a regular Tanner graph is close to trivial and the
    # claim was doing most of the separating.
    weights = sorted(collections.Counter(len(set(r)) for r in X + Z).items())
    k_val = _computed_k(doc) if computed_k is None else computed_k
    payload = json.dumps([n, k_val, weights, cert])
    return {"hash": hashlib.sha256(payload.encode()).hexdigest()[:16], "n": n, "k": doc["k"], "d": doc["distance"]["d"]}


def _signature_stabilizer(doc):
    """Compute the WL signature of a stabilizer code.

    The same color refinement on the graph of qubits and generators, with
    every edge labeled X, Z, or Y by the Pauli the generator applies to that
    qubit. Without the labels two codes with the same supports but different
    Pauli letters (the toric code and XZZX, say) would share a hash; with
    them, relabeling the letters changes the multiset a vertex sees. The
    payload is tagged so a stabilizer hash can never equal a CSS one.
    """
    import hashlib

    n = doc["n"]
    gens = doc["checks"]["S"]
    m = len(gens)
    nbr = [[] for _ in range(n + m)]  # (edge label, neighbor)
    for i, g in enumerate(gens):
        xs, zs = set(g["X"]), set(g["Z"])
        for q in xs | zs:
            lab = 3 if (q in xs and q in zs) else 1 if q in xs else 2
            nbr[q].append((lab, n + i))
            nbr[n + i].append((lab, q))
    color = [0] * n + [1] * m

    def refine(color):
        return [(color[v], tuple(sorted((lab, color[u]) for lab, u in nbr[v]))) for v in range(len(nbr))]

    keyed = refine(color)
    for _ in range(min(6, len(nbr))):
        order = {k: idx for idx, k in enumerate(sorted(set(keyed)))}
        newc = [order[k] for k in keyed]
        if newc == color:
            break
        color = newc
        keyed = refine(color)
    # The certificate is the multiset of final labeled keys, not of color
    # indices: on a vertex-transitive code (the [[5,1,3]] code, a toric
    # lattice) refinement is stable after one round and the indices alone
    # would be the same for every letter pattern on the same supports.
    cert = sorted(keyed)
    payload = json.dumps(["stabilizer", n, doc["k"], doc["distance"]["d"], cert])
    return {"hash": hashlib.sha256(payload.encode()).hexdigest()[:16], "n": n, "k": doc["k"], "d": doc["distance"]["d"]}


def _matrix(support_list, n):
    H = np.zeros((len(support_list), n), dtype=np.int8)
    for r, sup in enumerate(support_list):
        for q in sup:
            H[r, q] ^= 1
    return H


def _vec(support, n):
    v = np.zeros(n, dtype=np.int8)
    for q in support:
        v[q] ^= 1
    return v


def _tanner_component_count(checks, n):
    """Count connected components of the combined qubit/check Tanner graph.

    `checks` is a CSS checks block ({"X": ..., "Z": ...}) or a plain list of
    supports (a stabilizer code's generator supports).
    """
    rows = checks["X"] + checks["Z"] if isinstance(checks, dict) else checks
    neighbors = [[] for _ in range(n + len(rows))]
    for i, support in enumerate(rows):
        check_vertex = n + i
        for qubit in support:
            neighbors[qubit].append(check_vertex)
            neighbors[check_vertex].append(qubit)

    seen = bytearray(len(neighbors))
    components = 0
    for start in range(len(neighbors)):
        if seen[start]:
            continue
        components += 1
        seen[start] = 1
        stack = [start]
        while stack:
            vertex = stack.pop()
            for neighbor in neighbors[vertex]:
                if not seen[neighbor]:
                    seen[neighbor] = 1
                    stack.append(neighbor)
    return components


def _stabilizer_block_count(HX, HZ, n, *, rref_x=None, rref_z=None):
    """Count the disjoint qubit blocks the stabilizer GROUP splits into.

    ``_tanner_component_count`` looks at the submitted rows, so one linearly
    dependent check spanning two otherwise disjoint blocks (row_A XOR row_B)
    joins the Tanner graph without changing the code. The reduced row echelon
    form is canonical for the row space and block-diagonal whenever the row
    space is a direct sum over disjoint qubit sets, so counting components of
    the Tanner graph built from the RREF rows (both sides combined, isolated
    qubits included) is exact: it equals the number of independent blocks of
    the stabilizer group, whatever redundant rows the submission carries.
    Returns (block_count, sorted block sizes, descending).
    """
    rows = []
    for H, pre in ((HX, rref_x), (HZ, rref_z)):
        R = gf2.rref(H)[0] if pre is None else pre
        rows.extend([int(q) for q in np.nonzero(r)[0]] for r in np.asarray(R))
    return _block_count_from_rows(rows, n)


def _symplectic_block_count(S, n, *, rref_s=None):
    """Count the disjoint qubit blocks of a general stabilizer group.

    _stabilizer_block_count for S = (A | B): the RREF of the symplectic
    matrix is canonical for the stabilizer group, and a row's qubit support
    is the union of its X and Z halves.
    """
    R = gf2.rref(S)[0] if rref_s is None else rref_s
    R = np.asarray(R)
    rows = [[int(q) for q in np.nonzero(r[:n] | r[n:])[0]] for r in R]
    return _block_count_from_rows(rows, n)


def _block_count_from_rows(rows, n):
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for sup in rows:
        for q in sup[1:]:
            parent[find(q)] = find(sup[0])
    sizes = {}
    for q in range(n):
        r = find(q)
        sizes[r] = sizes.get(r, 0) + 1
    return len(sizes), sorted(sizes.values(), reverse=True)


def lattice_steps(a, b, step):
    """Nearest-neighbor hops between two layout points: their Euclidean
    distance in units of ``step`` (the layout's minimum site spacing), rounded
    up. Two qubits stacked on one site (a flip-chip pair) count as adjacent,
    so the result is never below 1.
    """
    return max(1, math.ceil(math.dist(a, b) / step - 1e-9))


def check_routing_cost(support, coords, step):
    """Heuristic SWAP cost of one check on a layout (issue #1847): the length
    of a minimum spanning tree over the check's support, in lattice steps of
    size ``step``, minus (|support| - 1). Each MST edge of s steps needs at
    least s - 1 nearest-neighbor SWAPs before its two qubits touch, and the
    MST is the cheapest tree to make the support connected, so this is a
    lower bound on any SWAP schedule, not an optimal one. A check whose
    support already forms a connected nearest-neighbor cluster costs 0.
    """
    m = len(support)
    if m <= 1:
        return 0
    pts = [coords[q] for q in support]
    # Prim's algorithm; supports are bounded-weight, so quadratic is fine.
    in_tree = [False] * m
    best = [lattice_steps(pts[0], p, step) for p in pts]
    in_tree[0] = True
    total = 0
    for _ in range(m - 1):
        j = min((i for i in range(m) if not in_tree[i]), key=lambda i: best[i])
        in_tree[j] = True
        total += best[j]
        for i in range(m):
            if not in_tree[i]:
                best[i] = min(best[i], lattice_steps(pts[j], pts[i], step))
    return total - (m - 1)


def routing_cost(checks, coords, step):
    """Total and max ``check_routing_cost`` over all X and Z checks."""
    costs = [check_routing_cost(sup, coords, step) for sup in checks]
    return sum(costs), max(costs, default=0)


# Diagnostics (issue #1844). Decoder-friendliness is read off each side's
# Tanner graph and logical-operator locality off the layout plus the stored
# witnesses, so every submission already carries the data. Side "X" means the
# Tanner graph of H_X (X-type checks against qubits), the graph a decoder of Z
# errors runs on; "Z" mirrors. Everything here is reported, never ranked, and
# no verdict depends on it. The trapping-set enumeration is bounded twice: by
# set size and by a cap on the candidate sets it may build, so a large or dense
# submission stops early (reported as incomplete) instead of stalling the gate.
TS_MAX_SIZE = 3
TS_MAX_CANDIDATES = 2_000_000


def _side_graph(checks, n):
    """Build the adjacency lists of one side's Tanner graph.

    Qubit q is vertex q, check i is vertex n + i, one edge per support entry.
    """
    nbr = [[] for _ in range(n + len(checks))]
    for i, s in enumerate(checks):
        c = n + i
        for q in s:
            nbr[q].append(c)
            nbr[c].append(q)
    return nbr


def tanner_girth(checks, n):
    """Return the girth of one side's Tanner graph, or None when it is acyclic.

    The girth is the length of the shortest cycle. Exact. A forest is
    recognized first by counting edges against vertices and connected
    components. Otherwise a BFS from every check vertex (every cycle
    passes through one) records the shortest cycle its non-tree edges close,
    and the minimum over start vertices is the girth. Because the graph is
    bipartite a vertex at depth t can only close a cycle of length >= 2t, so
    each BFS stops once 2t reaches the best cycle so far; for the small girths
    typical of LDPC codes (4 to 8) that keeps every BFS to a few dozen
    vertices, and the whole computation to milliseconds.
    """
    from collections import deque

    nbr = _side_graph(checks, n)
    nv = len(nbr)
    nedges = sum(len(s) for s in checks)
    seen = bytearray(nv)
    components = 0
    for start in range(nv):
        if seen[start]:
            continue
        components += 1
        seen[start] = 1
        stack = [start]
        while stack:
            u = stack.pop()
            for v in nbr[u]:
                if not seen[v]:
                    seen[v] = 1
                    stack.append(v)
    if nedges == nv - components:
        return None
    best = nv + 1
    dist = [-1] * nv
    parent = [-1] * nv
    for start in range(n, nv):
        touched = [start]
        dist[start] = 0
        queue = deque([start])
        while queue:
            u = queue.popleft()
            du = dist[u]
            if 2 * du >= best:
                break
            for v in nbr[u]:
                if dist[v] < 0:
                    dist[v] = du + 1
                    parent[v] = u
                    touched.append(v)
                    queue.append(v)
                elif v != parent[u]:
                    best = min(best, du + dist[v] + 1)
        for v in touched:
            dist[v] = -1
            parent[v] = -1
        if best == 4:
            break
    return best


def weight_profile(checks, n):
    """Return the row (check) and column (qubit) weight profiles of one side.

    Each profile is min, max, and mean. A qubit that no check of this side
    touches has column weight 0.
    """
    rows = [len(s) for s in checks]
    cols = [0] * n
    for s in checks:
        for q in s:
            cols[q] += 1

    def prof(ws):
        if not ws:
            return {"min": 0, "max": 0, "mean": 0.0}
        return {"min": min(ws), "max": max(ws), "mean": round(sum(ws) / len(ws), 3)}

    return {"row": prof(rows), "column": prof(cols)}


def _in_check_subsets(checks, r):
    """Return every sorted r-subset of qubits lying inside one check.

    One row per (check, subset), as an int64 array of shape (count, r), with
    repeats when several checks contain the same subset. Vectorized per check
    weight so the Python loop runs over distinct weights, not over checks.
    """
    from itertools import combinations

    by_weight = {}
    for s in checks:
        qs = sorted(set(s))
        if len(qs) >= r:
            by_weight.setdefault(len(qs), []).append(qs)
    out = []
    for w, rows in by_weight.items():
        idx = np.asarray(list(combinations(range(w), r)), dtype=np.int64)
        out.append(np.asarray(rows, dtype=np.int64)[:, idx].reshape(-1, r))
    if not out:
        return np.zeros((0, r), dtype=np.int64)
    return np.concatenate(out)


def trapping_sets(checks, n, max_size=TS_MAX_SIZE, max_candidates=TS_MAX_CANDIDATES):
    """Count the small connected (a, b) trapping sets of one side.

    An (a, b) trapping set is a set S of a qubits such that exactly b checks
    meet S an odd number of times, i.e. the error pattern S has syndrome
    weight b. Only connected sets are counted (any two qubits of S joined by a
    path through checks inside S): a disconnected set is a union of smaller
    ones with b adding up, so the connected ones are the primitives. The
    census covers sizes 1..max_size; size 2 is read off the pair-overlap
    counts (two qubits sharing c checks form a (2, deg + deg' - 2c) set) and
    size 3 by generating each connected triple from its center qubit and
    reading the pair and triple overlaps, all vectorized. Before the size-3
    stage the number of candidate triples is estimated, and if it exceeds
    max_candidates the stage is skipped, so the cost is bounded and the report
    says how far it got.

    Returns {"complete_through_size": s, "counts": [[a, b, count], ...]}
    sorted by (a, b); sizes above s were not enumerated. Note that on the
    quantum side a (w, 0) set of this census can be a stabilizer of the
    opposite type (a harmless, degenerate error), so b = 0 is not by itself a
    defect; the census is the classical Tanner-graph notion, reported as such.
    """
    from itertools import combinations

    col = np.zeros(n, dtype=np.int64)
    for s in checks:
        for q in s:
            col[q] += 1
    counts = []
    for b, c in zip(*np.unique(col, return_counts=True)):
        counts.append([1, int(b), int(c)])
    if max_size < 2:
        return {"complete_through_size": 1, "counts": counts}
    pairs = _in_check_subsets(checks, 2)
    if not len(pairs):  # no two qubits share a check: nothing connected above size 1
        return {"complete_through_size": max_size, "counts": counts}
    key = pairs[:, 0] * n + pairs[:, 1]
    ukey, ov = np.unique(key, return_counts=True)  # ov = checks shared by the pair
    u, v = ukey // n, ukey % n
    b2 = col[u] + col[v] - 2 * ov
    for b, c in zip(*np.unique(b2, return_counts=True)):
        counts.append([2, int(b), int(c)])
    if max_size < 3:
        return {"complete_through_size": 2, "counts": counts}
    # connected triples, each generated once from its center: a qubit b and
    # two of its neighbors a < c in the qubit graph (qubits sharing a check).
    # A path a-b-c has one center; a triangle is generated from all three of
    # its vertices and is weighted 1/3, so no deduplication pass is needed.
    deg = np.bincount(np.concatenate([u, v]), minlength=n)
    in_check_triples = sum(len(s) * (len(s) - 1) * (len(s) - 2) // 6 for s in checks)
    if int((deg * (deg - 1) // 2).sum()) + in_check_triples > max_candidates:
        return {"complete_through_size": 2, "counts": counts}
    src = np.concatenate([u, v])
    dst = np.concatenate([v, u])
    order = np.argsort(src, kind="stable")
    dst = dst[order]
    first = np.zeros(n + 1, dtype=np.int64)
    np.cumsum(deg, out=first[1:])
    # dense pair-overlap matrix, n * n int32 cells (4 MB at MAX_N = 1000). The
    # blocklength cap is what keeps it small, so refuse anything above it here
    # rather than rely on the caller having enforced the cap.
    if n > MAX_N:
        raise ValueError(
            f"trapping_sets: n={n} exceeds MAX_N={MAX_N}; the dense pair-overlap matrix is sized for the cap"
        )
    pair_over = np.zeros((n, n), dtype=np.int32)
    pair_over[u, v] = ov
    pair_over[v, u] = ov
    centers, ends_a, ends_c = [], [], []
    for g in np.unique(deg[deg >= 2]):
        bs = np.nonzero(deg == g)[0]
        nb = dst[first[bs][:, None] + np.arange(g)[None, :]]  # (len(bs), g)
        idx = np.asarray(list(combinations(range(int(g)), 2)), dtype=np.int64)
        pairs = np.sort(nb[:, idx], axis=2).reshape(-1, 2)  # a < c
        centers.append(np.repeat(bs, len(idx)))
        ends_a.append(pairs[:, 0])
        ends_c.append(pairs[:, 1])
    if not centers:
        return {"complete_through_size": 3, "counts": counts}
    b = np.concatenate(centers)
    a = np.concatenate(ends_a)
    c = np.concatenate(ends_c)
    o_ac = pair_over[a, c]
    tri = o_ac > 0
    # checks containing all three qubits: only possible for a triangle
    triple_over = np.zeros(len(b), dtype=np.int64)
    if tri.any():
        in3 = _in_check_subsets(checks, 3)
        if len(in3):
            tk, tc = np.unique((in3[:, 0] * n + in3[:, 1]) * n + in3[:, 2], return_counts=True)
            t = np.sort(np.stack([a[tri], b[tri], c[tri]], axis=1), axis=1)
            key = (t[:, 0] * n + t[:, 1]) * n + t[:, 2]
            pos = np.minimum(np.searchsorted(tk, key), len(tk) - 1)
            triple_over[tri] = np.where(tk[pos] == key, tc[pos], 0)
    # a check meeting the triple once or three times is odd: by inclusion and
    # exclusion the count of such checks is sum(col) - 2 sum(pair) + 4 triple.
    b3 = col[a] + col[b] + col[c] - 2 * (pair_over[a, b] + pair_over[b, c] + o_ac) + 4 * triple_over
    weight = np.where(tri, 1.0 / 3.0, 1.0)
    for bb, cnt in enumerate(np.bincount(b3, weights=weight)):
        if cnt > 0.5:
            counts.append([3, int(bb), int(round(cnt))])
    return {"complete_through_size": 3, "counts": counts}


# Layer-1 locality classes, tightest first: (name, max layers, max interaction radius).
LOCALITY_CLASSES = [
    ("local-2d-single", 1, 4.0),
    ("local-2d-bilayer", 2, 7.0),
]


def weight_class_of(wmax):
    """Return the Layer-1 weight class of a maximum check weight."""
    return "weight-4" if wmax <= 4 else "weight-6" if wmax <= 6 else "weight-8" if wmax <= 8 else "weight-9plus"


def layout_measures(coords, supports):
    """Return (interaction radius, {site: qubits}, minimum distinct-site spacing)."""
    from collections import Counter

    def diam(sup):
        ps = [coords[q] for q in sup]
        return max((math.dist(a, b) for a in ps for b in ps), default=0.0)

    radius = max((diam(s) for s in supports), default=0.0)
    mult = Counter(tuple(c) for c in coords)
    sites = sorted(mult)
    min_spacing = min((math.dist(a, b) for i, a in enumerate(sites) for b in sites[i + 1 :]), default=float("inf"))
    return radius, mult, min_spacing


def locality_class_for(dim, layers, radius, max_mult, min_spacing):
    """Return the locality class of a measured layout; "unrestricted" unless honest, planar and within a cap."""
    if dim == 2 and max_mult <= layers and min_spacing >= 1.0 - 1e-9:
        for cls, max_layers, cap in LOCALITY_CLASSES:
            if layers <= max_layers and radius <= cap + 1e-9:
                return cls
    return "unrestricted"


def comparison_report(doc):
    """Return what the novelty gate reads about a board entry, without verifying it.

    The identity keys plus ``computed.{max_check_weight, weight_class,
    locality_class}``, from the functions verify() itself calls, so for an
    entry that passes verification the values are the ones a full report
    carries. It judges nothing: there is no ``ok``. It is for entries whose
    verdict is already the base branch's.
    """
    n = doc["n"]
    supports = generator_supports(doc)
    wmax = max((len(s) for s in supports), default=0)
    locality_class = "unrestricted"
    loc = doc.get("locality")
    if loc is not None:
        coords = loc["coordinates"]
        dims = {len(c) for c in coords}
        if len(coords) == n and len(dims) == 1:
            radius, mult, min_spacing = layout_measures(coords, supports)
            locality_class = locality_class_for(
                next(iter(dims)), loc.get("layers", 1), radius, max(mult.values()), min_spacing
            )
    report = identity_keys(doc)
    report["computed"] = {
        "max_check_weight": wmax,
        "weight_class": weight_class_of(wmax),
        "locality_class": locality_class,
    }
    return report


def support_diameter(coords, support):
    """Return the largest Euclidean distance between two qubits of `support`.

    `coords` is the layout, one [x, y] per qubit; a single qubit has
    diameter 0.0.
    """
    ps = [coords[q] for q in support]
    return max((math.dist(a, b) for i, a in enumerate(ps) for b in ps[i + 1 :]), default=0.0)


def checks_sha256(doc):
    """Return the hash that binds a formal or partial certificate to one code.

    sha256 over the compact JSON of {"X": rows, "Z": rows} with every row's
    support sorted and the rows of each side sorted, so the hash names the
    stabilizer presentation (the set of check rows on the labeled qubits)
    and nothing about file formatting or row order. A formal proof is about
    a matrix pair defined inside a proof development; this is what ties
    that pair to codes/<slug>.json, and a certificate whose hash is not this
    entry's is a proof about some other code. A stabilizer entry (checks.S,
    one X and Z support per generator) hashes {"S": rows} with each
    generator's two supports sorted and the generators sorted (issue #4718);
    the CSS form is unchanged, so every committed hash still matches.
    """
    checks = doc["checks"]
    if "S" in checks and "X" not in checks:
        canon = {
            "S": sorted(
                [sorted(int(q) for q in row.get("X", [])), sorted(int(q) for q in row.get("Z", []))]
                for row in checks["S"]
            )
        }
    else:
        canon = {side: sorted(sorted(int(q) for q in row) for row in checks[side]) for side in ("X", "Z")}
    blob = json.dumps(canon, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(blob.encode("ascii")).hexdigest()


def sector_distances(doc, earned, refutation=None):
    """Per-side distance intervals from what this check established (issue #6812).

    ``earned`` is ``report["earned_distance"]``: the sides whose witness
    verified, each with the witness weight. ``refutation`` is
    ``{"side", "weight", "witness"}`` when the refuter found a logical lighter
    than the claimed d (``side`` is None when the found operator is of neither
    side, which only a bogus refuter can produce). Returns, for each side the
    code has ("X" and "Z", or "P" for a stabilizer code) and for "d":
    ``upper`` (the verified witness weight, lowered to the refuter's find on
    that side), ``lower`` (None: a trustless check proves nothing below the
    witness; apply_certificate() fills it), ``exact`` (lower == upper, proved),
    and per side ``witness_weight`` and ``refuted_to``. A side without a valid
    witness has ``upper`` None, and so does d.
    """
    sides = ("P",) if is_stabilizer(doc) else ("X", "Z")
    out, uppers = {}, []
    for side in sides:
        e = earned.get(side) if earned else None
        wt = int(e["value"]) if e else None
        entry = {"upper": wt, "lower": None, "exact": False, "witness_weight": wt, "refuted_to": None}
        if refutation and refutation.get("side") == side and wt is not None and refutation["weight"] < wt:
            entry["upper"] = entry["refuted_to"] = int(refutation["weight"])
        out[side] = entry
        uppers.append(entry["upper"])
    d_up = min(uppers) if uppers and all(u is not None for u in uppers) else None
    if refutation and d_up is not None and refutation["weight"] < d_up:
        d_up = int(refutation["weight"])  # a lighter logical bounds d whatever its side
    out["d"] = {"upper": d_up, "lower": None, "exact": False}
    return out


def _cert_consistent(cert, doc):
    """Return whether an exact certificate agrees with the entry's current distance.

    Overall and per side: a stale certificate left behind by a distance edit
    proves nothing about the edited claim.
    """
    dist = doc["distance"]
    if cert.get("d") is not None and cert["d"] != dist["d"]:
        return False
    for side in ("X", "Z", "P"):
        cv = ((cert.get("sides") or {}).get(side) or {}).get("value")
        dv = (dist.get(side) or {}).get("value")
        if cv is not None and dv is not None and cv != dv:
            return False
    return True


def apply_certificate(sector, doc, cert):
    """Return a copy of a sector_distances() block with the lower bounds a
    certificate (certs/<slug>.json) proves for this entry (issue #6812).

    An exact certificate consistent with the entry proves each side's upper
    bound, so lower = upper and exact is set, except on a side it marks
    ``"exact": false``: there it proves only that no logical is lighter than
    d, the minimum over sides (issue #8461). A partial certificate (issue
    #4230) proves ``d_lower`` overall and ``sides.<side>.proved_min`` per
    side; it is honored by its binding hash (``verification.checks_sha256``
    must be this entry's canonical checks), never above the verified witness
    (that contradiction is check_certs.py's to report), and only when its
    sides are the entry's. A bound of 1 is the trivial one and stays None.
    Nothing is read from disk: the caller pairs the entry with its file.
    """
    out = {k: dict(v) for k, v in sector.items()}
    if not cert:
        return out
    sides = [k for k in out if k != "d"]
    if cert.get("d_exact"):
        if not _cert_consistent(cert, doc):
            return out
        for key in sides + ["d"]:
            up = out[key]["upper"]
            val = doc["distance"]["d"] if key == "d" else (doc["distance"].get(key) or {}).get("value")
            if up is not None and val is not None and up == val:
                if ((cert.get("sides") or {}).get(key) or {}).get("exact") is False:
                    d = int(doc["distance"]["d"])
                    if d >= 2:  # a bound of 1 is the trivial one and stays None
                        out[key].update(lower=d, exact=(d == up))
                else:
                    out[key].update(lower=int(val), exact=True)
        return out
    lb = cert.get("d_lower")
    if not isinstance(lb, int) or lb < 2:
        return out
    if set(cert.get("sides") or {}) != set(sides):
        return out
    if (cert.get("verification") or {}).get("checks_sha256") != checks_sha256(doc):
        return out
    d_up = out["d"]["upper"]
    if d_up is not None and lb <= d_up:
        out["d"].update(lower=lb, exact=(lb == d_up))
    for side in sides:
        pm = ((cert.get("sides") or {}).get(side) or {}).get("proved_min")
        up = out[side]["upper"]
        if isinstance(pm, int) and pm >= 2 and up is not None and pm <= up:
            out[side].update(lower=pm, exact=(pm == up))
    return out


def verify(doc, refute=False, seed=None, cert=None, renamed=None):
    """Verify a submission. If ``refute`` is set, run the distance refutation with
    ``seed`` -- when ``seed is None`` a fresh RANDOM seed is drawn, so the gate is
    non-deterministic by design (an over-claim cannot reliably evade one fixed
    search). The seed used is reported in the ``distance_not_refuted`` detail, so a
    failing run is reproducible (re-run with that seed). Pass an explicit ``seed``
    to reproduce a run or for a deterministic test. ``cert`` is the entry's
    certificate (certs/<slug>.json) when the caller has one; it fills the lower
    bounds of ``computed.sector_distances`` and changes no check (issue #6812).
    ``renamed`` maps slugs to the documents of the entries the change being
    verified renames; a reference to another entry may resolve to one of them
    (_board_code). Only gate_changed.renamed_entry_docs builds it.
    """
    report = {
        "name": doc.get("name") if isinstance(doc, dict) else None,
        "checks": [],
        "ok": True,
        "computed": {},
        "earned_distance": {},
    }

    def record(label, ok, detail=""):
        report["checks"].append({"check": label, "ok": bool(ok), "detail": detail})
        if not ok:
            report["ok"] = False

    # structural validation first: a malformed doc fails cleanly here rather
    # than crashing the arithmetic below.
    serr = structure_errors(doc)
    record("schema_valid", not serr, "; ".join(serr[:4]))
    if serr:
        return report
    # index bounds, gated before anything that indexes by qubit (signature,
    # matrix building) so an out-of-range index is reported here, cleanly,
    # rather than crashing into the generic guard below.
    n = doc["n"]
    sup = generator_supports(doc)
    max_idx = max((max(s) for s in sup if s), default=-1)
    in_range = 0 <= max_idx < n
    record("qubit_indices_in_range", in_range, f"max index {max_idx}, n={n}")
    if not in_range:
        return report
    try:
        return _verify_semantic(doc, report, record, refute, seed, cert, renamed)
    except Exception as e:  # never crash on a hostile submission
        record("verifier_ran", False, f"{type(e).__name__}: {e}")
        return report


def _verify_semantic(doc, report, record, refute=False, seed=None, cert=None, renamed=None):

    n = doc["n"]
    stab = is_stabilizer(doc)
    code_type = "stabilizer" if stab else "CSS"
    report["computed"]["code_type"] = code_type
    # the qubit support of every check, whatever the type (a Y counts once)
    supports = generator_supports(doc)
    # index bounds already gated in verify(); safe to build matrices.
    if stab:
        A, B = stabilizer_matrices(doc)
        S = np.concatenate([A, B], axis=1)  # m x 2n, S = (A | B)
        HX = HZ = None
        R_S, piv_S = gf2.rref(S)
        rs = len(piv_S)
        k_computed = n - rs
        report["signature"] = signature(doc)
    else:
        HX = _matrix(doc["checks"]["X"], n)
        HZ = _matrix(doc["checks"]["Z"], n)
        R_X, piv_X = gf2.rref(HX)
        R_Z, piv_Z = gf2.rref(HZ)
        rx, rz = len(piv_X), len(piv_Z)
        k_computed = n - rx - rz
        report["signature"] = signature(doc, computed_k=k_computed)

    # exact-duplicate fingerprint: the reduced row echelon forms pin the
    # stabilizer GROUP (invariant to row recombination/reordering, sensitive
    # to qubit relabeling). Equal fingerprint => identical code, not just
    # equivalent. Permuted copies are caught by the WL signature instead.
    # A stabilizer code has one matrix, so its fingerprint is rref(S).
    import hashlib

    if stab:
        report["fingerprint"] = hashlib.sha256(R_S.tobytes()).hexdigest()[:16]
    else:
        report["fingerprint"] = css_fingerprint(HX, HZ, rref_x=R_X, rref_z=R_Z)

    # checks have distinct supports per row (no repeated qubit within a row
    #    would have been XORed away; flag any that collapsed). For a
    #    stabilizer generator the X list and the Z list are each checked; a
    #    qubit in both is a Y, not a repeat.
    if stab:
        empty_rows = [
            i
            for i, g in enumerate(doc["checks"]["S"])
            if len(set(g["X"])) != len(g["X"]) or len(set(g["Z"])) != len(g["Z"])
        ]
    else:
        empty_rows = [i for i, s in enumerate(supports) if len(set(s)) != len(s)]
    record("no_repeated_qubits_in_a_check", not empty_rows, f"rows with repeats: {empty_rows[:5]}")

    # The challenge rule applies to the combined X/Z Tanner graph. Count all
    # qubit and check vertices, including isolated vertices, so a disconnected
    # direct sum or an unused qubit cannot pass by construction.
    ncomponents = _tanner_component_count(supports, n)
    record("tanner_connected", ncomponents == 1, f"Tanner graph has {ncomponents} connected component(s)")
    # The same rule applied to the stabilizer group rather than the submitted
    # rows: a direct sum padded with a redundant cross-block check, or a qubit
    # frozen by a weight-1 stabilizer hiding in the row space, has a connected
    # Tanner graph but is still not one code.
    if stab:
        nblocks, block_sizes = _symplectic_block_count(S, n, rref_s=R_S)
    else:
        nblocks, block_sizes = _stabilizer_block_count(HX, HZ, n, rref_x=R_X, rref_z=R_Z)
    shown = ", ".join(map(str, block_sizes[:6])) + (", ..." if nblocks > 6 else "")
    record(
        "stabilizer_group_connected",
        nblocks == 1,
        f"stabilizer group splits into {nblocks} independent block(s) on disjoint qubit sets (sizes {shown})",
    )

    # 3. commutation. CSS: H_X H_Z^T = 0. Stabilizer: the symplectic product
    #    of every pair of generators vanishes, A B^T + B A^T = 0 (isotropy),
    #    which is exactly the CSS commutation of the doubled code
    #    H'_X = (A | B), H'_Z = (B | A) of arXiv:2609.30069, Sec. IV.A.
    if stab:
        Af = A.astype(np.float64, copy=False)
        Bf = B.astype(np.float64, copy=False)
        css = not bool((np.rint(Af @ Bf.T + Bf @ Af.T).astype(np.int64) & 1).any())
        record("stabilizer_commutation", css, "A B^T + B A^T = 0 over GF(2) (every pair of generators commutes)")
        # A stabilizer submission must genuinely need the general format. If
        # every generator is pure X or pure Z the code is CSS, and typing it
        # "stabilizer" would drop it out of the CSS board and its per-side
        # semantics, so it is rejected with the fix spelled out.
        pure = all(not g["X"] or not g["Z"] for g in doc["checks"]["S"])
        record(
            "stabilizer_code_is_not_css",
            not pure,
            "every generator is pure X or pure Z, so this is a CSS code: "
            'set code_type to "CSS" and give the generators as checks.X '
            "and checks.Z with distance.X and distance.Z witnesses"
            if pure
            else f"{sum(1 for g in doc['checks']['S'] if g['X'] and g['Z'])} of "
            f"{len(doc['checks']['S'])} generators mix X and Z",
        )
    else:
        css = not bool(
            (np.rint(HX.astype(np.float64, copy=False) @ HZ.astype(np.float64, copy=False).T).astype(np.int64) & 1).any()
        )
        record("css_commutation", css, "H_X H_Z^T = 0 over GF(2)")

    # 4. logical dimension k
    if stab:
        report["computed"].update(n=n, rank_S=rs, k=k_computed)
    else:
        report["computed"].update(n=n, rank_HX=rx, rank_HZ=rz, k=k_computed)
    record("k_matches_claim", k_computed == doc["k"], f"computed k={k_computed}, claimed {doc['k']}")
    # A code must encode at least one logical qubit; k<=0 is degenerate (nothing
    # to protect) and has no distance, so reject it outright.
    record("k_at_least_1", k_computed >= 1, f"computed k={k_computed}; a submission must encode >= 1 logical qubit")

    # 5. check weights (for the weight-bounded tracks); for a stabilizer
    #    generator this is |A_i union B_i|, the number of qubits it acts on
    wmax = max((len(s) for s in supports), default=0)
    report["computed"]["max_check_weight"] = wmax
    # Layer-1 weight class (computed, nested: weight-4 < weight-6 < weight-8).
    # The tightest cap the max check weight fits under; ">8" for anything heavier
    # so every code still has a home on the weight axis.
    report["computed"]["weight_class"] = weight_class_of(wmax)
    # Sparsity backstop: LDPC means a bounded, small check weight. The cap is far
    # above any plausible qLDPC code on this board (weights run to ~10), so it
    # only rejects a dense matrix submitted as a "code", not a real entry.
    record(
        "check_weight_is_ldpc",
        wmax <= MAX_CHECK_WEIGHT,
        f"max check weight {wmax} far exceeds LDPC sparsity (cap {MAX_CHECK_WEIGHT})"
        if wmax > MAX_CHECK_WEIGHT
        else f"max check weight {wmax}",
    )

    # 5a. decoder-friendliness diagnostics (issue #1844), read off each side's
    #     Tanner graph: girth, weight profiles, and a bounded trapping-set
    #     census. Reported under computed.diagnostics; nothing here is ranked
    #     and no verdict depends on it. See tanner_girth and trapping_sets.
    #     A stabilizer code has one Tanner graph, over the generator
    #     supports, reported under the side key "S".
    diag = {
        "tanner_girth": {},
        "weight_profile": {},
        "trapping_sets": {"max_size": TS_MAX_SIZE, "candidate_cap": TS_MAX_CANDIDATES},
    }
    if not stab:
        diag["row_space_intersection_dimension"] = css_row_space_intersection_dimension(R_X, R_Z, rx, rz)
    diag_sides = (("S", supports),) if stab else (("X", doc["checks"]["X"]), ("Z", doc["checks"]["Z"]))
    for side, rows in diag_sides:
        g = tanner_girth(rows, n)
        diag["tanner_girth"][side] = "acyclic" if g is None else g
        diag["weight_profile"][side] = weight_profile(rows, n)
        diag["trapping_sets"][side] = trapping_sets(rows, n)
    report["computed"]["diagnostics"] = diag

    # The model field is self-reported and unverifiable, but if one is claimed it
    # must name a specific version, not a bare vendor name: "Claude" tells a reader
    # nothing reproducible, "Claude Opus 4.8" does. The verifier accepts an absent
    # field for legacy/baseline documents; new submissions are required to record
    # it by the CLI and merge gate, and "human" is the explicit non-model sentinel.
    model = (doc.get("provenance") or {}).get("model")
    if isinstance(model, (list, tuple)):
        # an ensemble of models: every named member must carry a version
        model = ", ".join(str(x) for x in model)
    if model and model.strip() and model.strip().lower() != "human":
        specific = all(any(ch.isdigit() for ch in part) for part in model.split(",") if part.strip())
        record(
            "model_version_specified",
            specific,
            model
            if specific
            else f"'{model}' names no version; give the exact model+version, e.g. 'Claude Opus 4.8', or 'human' only when a person produced the code",
        )

    # Layer-2 family tag: optional, but if present must be from the vocabulary.
    family = doc.get("family")
    if family is not None:
        known = family in _FAMILIES
        # A genuinely new construction should not be forced into "other" just
        # because the vocabulary has not caught up. Accept a well-formed new tag
        # and flag it for review; the family is a filter, never a ranking input.
        wellformed = bool(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", str(family)))
        record(
            "family_in_vocabulary",
            known or wellformed,
            family
            if known
            else f"'{family}' is a new family tag, accepted but not yet in "
            "the vocabulary; please open an issue so the tracks and the "
            "site labels can follow"
            if wellformed
            else f"'{family}' is malformed; use a lowercase-hyphenated tag, e.g. one of {sorted(_FAMILIES)}",
        )

    novelty = (doc.get("provenance") or {}).get("novelty")
    if novelty is not None:
        record(
            "novelty_in_vocabulary",
            novelty in _NOVELTY,
            novelty
            if novelty in _NOVELTY
            else f"'{novelty}' is not a known novelty status; use one of {sorted(_NOVELTY)}",
        )

    # A declared Clifford relabeling (issue #2802). A Clifford on blocks of
    # qubits maps a board entry to a code with the same n, k and code space
    # whose d was bought with check weight; the single-qubit case is detected
    # (is_css_up_to_local_clifford), the block case is not tractable, so it is
    # declared. What is checked is what can be: the parent is on the board,
    # it has the same n and k, it is not this entry, and the entry does not
    # also claim new parameters it shares with its parent.
    parent = (doc.get("provenance") or {}).get("clifford_relabel_of")
    if parent is not None:
        pdoc = _board_code(parent, renamed)
        record(
            "clifford_relabel_parent_on_board",
            pdoc is not None,
            f"codes/{parent}.json"
            if pdoc is not None
            else f"clifford_relabel_of names codes/{parent}.json, which is not "
            "on the board; a relabeling of an entry that does not exist "
            "declares nothing",
        )
        if pdoc is not None:
            same = pdoc.get("n") == doc.get("n") and pdoc.get("k") == doc.get("k")
            record(
                "clifford_relabel_same_n_k",
                same,
                f"parent [[{pdoc.get('n')},{pdoc.get('k')}]], this "
                f"[[{doc.get('n')},{doc.get('k')}]]"
                + (
                    ""
                    if same
                    else "; a Clifford image has its parent's n and k, so this is not a relabeling of that entry"
                ),
            )
            self_ref = pdoc.get("checks") == doc.get("checks")
            record(
                "clifford_relabel_is_not_itself",
                not self_ref,
                "parent differs"
                if not self_ref
                else "the named parent has identical checks; a code is not a relabeling of itself",
            )
        record(
            "clifford_relabel_not_new_parameters",
            novelty != "new_parameters",
            "novelty is not new_parameters"
            if novelty != "new_parameters"
            else "a Clifford image shares its parent's [[n,k,d]] up to the "
            "relabeling, so it cannot also claim new_parameters",
        )

    # 6. distance witnesses (self-certifying upper bounds)
    dist = doc["distance"]
    earned_d = []
    earned_sides = set()
    if stab:
        # One side, P. The witness is a Pauli operator (x | z); it must
        # commute with every generator (lie in the normalizer N(S) =
        # ker(B | A)), lie outside the row space of S (not a stabilizer), and
        # have Pauli weight |supp x union supp z| equal to the claim. Hamming
        # weight over the 2n bits is NOT the distance: a Y counts once.
        side_specs = [("P", None, None)]
    else:
        side_specs = [("X", HZ, HX), ("Z", HX, HZ)]
    for side, opp_H, own_H in side_specs:
        if side not in dist:
            record(
                f"distance_{side}_present",
                False,
                "a P distance witness is required" if stab else "both X and Z distance witnesses are required",
            )
            continue
        sd = dist[side]
        if stab:
            x, z = witness_pauli(sd["witness"], n)
            wt = pauli_weight(x, z)
            in_ker = symplectic_commutes(x, z, A, B)
            nontrivial = not gf2.in_rowspace_rref(np.concatenate([x, z]), R_S, piv_S)
            hamming = int(x.sum() + z.sum())
            extra = f", hamming={hamming} (Y factors: {hamming - wt})" if hamming != wt else ""
        else:
            v = _vec(sd["witness"], n)
            wt = int(v.sum())
            in_ker = gf2.commutes(v, opp_H)  # commutes with opposite checks
            own_R, own_piv = (R_X, piv_X) if side == "X" else (R_Z, piv_Z)
            nontrivial = not gf2.in_rowspace_rref(v, own_R, own_piv)  # not a stabilizer product
            extra = ""
        good = (wt == sd["value"]) and in_ker and nontrivial
        record(
            f"distance_{side}_witness",
            good,
            f"weight={wt} (claim {sd['value']}), in_ker={in_ker}, nontrivial={nontrivial}{extra}",
        )
        if good:
            tier = "upper_bound"  # 'exact' must be earned by server cert
            report["earned_distance"][side] = {"value": sd["value"], "tier": tier}
            earned_d.append(sd["value"])
            earned_sides.add(side)
            if sd["confidence"] == "exact":
                record(
                    f"distance_{side}_exact_flagged",
                    True,
                    "exact claim accepted as upper_bound pending server certification"
                    if not stab
                    else "exact claim accepted as upper_bound: the Pauli-weight "
                    "certifier (verify/certify.py for stabilizer codes) is "
                    "not available yet",
                )

    # 7. code distance consistency
    if stab and earned_sides == {"P"}:
        matches = dist["P"]["value"] == dist["d"]
        record("d_matches_pauli_side", matches, f"earned P = {dist['P']['value']}, claimed d = {dist['d']}")
        if matches:
            report["earned_distance"]["d"] = {"value": dist["d"], "tier": "upper_bound"}
    elif earned_sides == {"X", "Z"}:
        d_earned = min(earned_d)
        matches = d_earned == dist["d"]
        record("d_matches_min_side", matches, f"min earned side = {d_earned}, claimed d = {dist['d']}")
        if matches:
            report["earned_distance"]["d"] = {"value": dist["d"], "tier": "upper_bound"}
    else:
        record(
            "distance_global_earned",
            False,
            "a valid P witness is required to earn a distance"
            if stab
            else "valid X and Z witnesses are required to earn a global distance",
        )

    # 7a. local-Clifford equivalence. A CSS code with a single-qubit
    #     Clifford on some qubits (a Hadamard, an S, any of the six) is a
    #     stabilizer code with the same [[n, k, d]] and weight, and neither
    #     rref(S) nor the labeled WL signature matches the original. It
    #     carries nothing its CSS image does not, so it is rejected with the
    #     fix spelled out, exactly as the all-pure case is in step 3: typed
    #     CSS, the image ranks on the CSS board under the per-side semantics,
    #     and the board's own dedup then sees it. Before this the check was
    #     informational and searched Hadamards only, so a rotated copy of a
    #     CSS code that was not on the board was admitted as "non-CSS". The
    #     CSS image's fingerprint and signature are still reported, so a
    #     reader can match it against the board by hand.
    if stab:
        found = is_css_up_to_local_clifford(A, B)
        if found is not None and not found[1]:
            # No Clifford needed: every generator is already pure, which is
            # the CSS code step 3 rejects with its own instruction. A second
            # rejection naming zero qubits would only confuse the submitter.
            record(
                "stabilizer_code_is_not_locally_css",
                True,
                "every generator is already pure, see stabilizer_code_is_not_css",
            )
        elif found is not None:
            types, ops = found
            images = clifford_css_images(doc, types)
            qubits = sorted(ops)
            kinds = sorted({v for v in ops.values()})
            report["css_equivalent"] = {
                "clifford_qubits": qubits,
                "clifford_ops": {str(q): ops[q] for q in qubits},
                "x_type_generators": [i for i, t in enumerate(types) if t == "X"],
                "fingerprints": [
                    css_fingerprint(_matrix(im["checks"]["X"], n), _matrix(im["checks"]["Z"], n)) for im in images
                ],
                "signatures": [signature(im)["hash"] for im in images],
            }
            if kinds == ["ZYX"]:
                report["css_equivalent"]["hadamard_qubits"] = qubits
                what = f"a Hadamard on {len(qubits)} qubit(s)"
            else:
                what = f"single-qubit Cliffords on {len(qubits)} qubit(s) (X,Y,Z -> {', '.join(kinds)})"
            shown = ", ".join(map(str, qubits[:12])) + (", ..." if len(qubits) > 12 else "")
            nx = sum(1 for t in types if t == "X")
            record(
                "stabilizer_code_is_not_locally_css",
                False,
                f"{what} [{shown}] makes every generator pure, so this is "
                f"a CSS code up to a local Clifford: set code_type to "
                f'"CSS" and submit that image, generator supports as '
                f"checks.X ({nx} generators) and checks.Z "
                f"({len(types) - nx}) with distance.X and distance.Z "
                f"witnesses (css_equivalent in this report names the "
                f"X-type generators and the Clifford per qubit)",
            )
        else:
            conv = group_lc_css(A, B)
            if conv is not None:
                ops = conv["ops"]
                images = group_clifford_css_images(doc, conv)
                qubits = sorted(ops)
                report["css_equivalent"] = {
                    "clifford_qubits": qubits,
                    "clifford_ops": {str(q): ops[q] for q in qubits},
                    "fingerprints": [
                        css_fingerprint(_matrix(im["checks"]["X"], n), _matrix(im["checks"]["Z"], n)) for im in images
                    ],
                    "signatures": [signature(im)["hash"] for im in images],
                }
                nx = len(conv["pure_X"])
                nz = len(conv["pure_Z"])
                if not ops:
                    record(
                        "stabilizer_code_is_not_locally_css",
                        False,
                        f"no Clifford needed: the stabilizer group is CSS (its "
                        f"generators can be regrouped into pure X and pure Z "
                        f"checks), so this is a CSS code up to a local "
                        f"Clifford: set code_type to \"CSS\" and submit that "
                        f"image, checks.X ({nx} generators) and checks.Z "
                        f"({nz}) with distance.X and distance.Z witnesses "
                        f"(css_equivalent in this report names the Clifford "
                        f"per qubit)",
                    )
                else:
                    kinds = sorted({v for v in ops.values()})
                    if kinds == ["ZYX"]:
                        report["css_equivalent"]["hadamard_qubits"] = qubits
                        what = f"a Hadamard on {len(qubits)} qubit(s)"
                    else:
                        what = f"single-qubit Cliffords on {len(qubits)} qubit(s) (X,Y,Z -> {', '.join(kinds)})"
                    shown = ", ".join(map(str, qubits[:12])) + (", ..." if len(qubits) > 12 else "")
                    record(
                        "stabilizer_code_is_not_locally_css",
                        False,
                        f"{what} [{shown}] makes the stabilizer group CSS, so "
                        f"this is a CSS code up to a local Clifford: set "
                        f"code_type to \"CSS\" and submit that image, checks.X "
                        f"({nx} generators) and checks.Z ({nz}) with "
                        f"distance.X and distance.Z witnesses "
                        f"(css_equivalent in this report names the Clifford "
                        f"per qubit)",
                    )
            else:
                record(
                    "stabilizer_code_is_not_locally_css",
                    True,
                    "no single-qubit Cliffords make the stabilizer group CSS: "
                    "the code is non-CSS under any local Clifford",
                )
    else:
        # A CSS entry is filed under its own local-Hadamard images too, so the
        # two families are deduped up to the same relation. Without
        # this the verdict depended on the submitter's code_type: a Hadamard
        # relabelling of a board entry was caught when typed `stabilizer` and
        # missed when typed `CSS`. Informational, like the branch above: it
        # widens what the gate recognises, never fails an entry.
        images, capped = css_local_hadamard_images(doc)
        if images:
            def _css_image_fp(im):
                if im["checks"]["X"] == doc["checks"]["Z"] and im["checks"]["Z"] == doc["checks"]["X"]:
                    return css_fingerprint(HZ, HX, rref_x=R_Z, rref_z=R_X)
                return css_fingerprint(_matrix(im["checks"]["X"], n), _matrix(im["checks"]["Z"], n))

            report["css_equivalent"] = {
                "of": "css",
                "images": len(images),
                "enumeration_capped": capped,
                "fingerprints": [_css_image_fp(im) for im in images],
                "signatures": [signature(im, computed_k=k_computed)["hash"] for im in images],
            }
            record(
                "local_hadamard_css_images",
                True,
                f"{len(images)} local-Hadamard image(s) of this CSS code "
                f"filed with it, so a Hadamard-relabelled copy collides "
                f"with it whichever code_type it is submitted under"
                + (" (enumeration capped; the X/Z swap was used)" if capped else ""),
            )

    # 8. independent distance refutation. A bounded RIS search must not find a
    #    logical lighter than the claimed distance. This is SOUND -- any hit is a
    #    checkable lighter logical, so a real over-claim -- but not complete (a
    #    clean pass is "no over-claim found at this budget", not a proof). Opt-in
    #    (`refute=True`): the per-submission gate runs it; fast/non-gate callers
    #    (site build, verify_all, research recipes) pass refute=False.
    #
    #    NON-DETERMINISTIC BY DESIGN: the seed is random unless one is passed, so an
    #    over-claim cannot reliably evade a single fixed search -- a re-run draws a
    #    new seed and gets another chance to catch it. The trade-off is that a
    #    re-run can change the verdict; the seed is always reported so a failing run
    #    is reproducible (verify(doc, refute=True, seed=<that seed>)).
    #
    #    FAILS CLOSED: if the refuter cannot run, that is recorded as a FAILURE, not
    #    a silent pass -- a gate that fails open is no gate.
    found = None
    if refute and "d" in report["earned_distance"]:
        run_seed = seed if seed is not None else secrets.randbelow(2**31)
        try:
            import heuristic_distance

            refuted, d_found, wit, ntr = heuristic_distance.refute_check(doc, seed=run_seed)
            pure = heuristic_distance.pure_type_coverage(doc)  # None for a CSS code
            record(
                "distance_not_refuted",
                not refuted,
                (
                    f"found weight-{d_found} logical < claimed {dist['d']} (seed {run_seed}); witness={wit}"
                    if refuted
                    else f"no lighter logical in {ntr} RIS trials (seed {run_seed})"
                    + (f"; {pure['note']}" if pure else "")
                ),
            )
            if refuted:
                found = (d_found, wit)
        except Exception as e:
            record(
                "distance_not_refuted",
                False,
                f"refutation could not run ({type(e).__name__}: {e}; seed "
                f"{run_seed}); failing closed -- manual review required",
            )

    # 8a. sector distances (issue #6812): the per-side intervals, under
    #     computed so a gate verdict and a memoized board report carry them. A
    #     campaign that selects parents or judges a sector swap reads these
    #     rather than a ledger's carried bound. The refuter reports the lighter
    #     logical it found but not its side; the side is read off the operator
    #     here, so the bound lands on the sector it belongs to.
    refutation = None
    if found is not None:
        d_found, wit = found
        side_found = None
        if stab:
            side_found = "P"
        elif isinstance(wit, list):
            v = _vec(wit, n)
            if gf2.commutes(v, HZ) and not gf2.in_rowspace_rref(v, R_X, piv_X):
                side_found = "X"
            elif gf2.commutes(v, HX) and not gf2.in_rowspace_rref(v, R_Z, piv_Z):
                side_found = "Z"
        refutation = {"side": side_found, "weight": int(d_found), "witness": wit}
    report["computed"]["sector_distances"] = sector_distances(doc, report["earned_distance"], refutation)
    if cert:
        report["computed"]["sector_distances"] = apply_certificate(report["computed"]["sector_distances"], doc, cert)

    # 9. locality / geometric 2D embedding. The locality CLASS is computed from
    #    the layout, never trusted from a self-declared track. A class is earned
    #    only by an honest layout:
    #      (a) a coordinate for every qubit;
    #      (b) no cramming: at most `layers` qubits may share a site (the
    #          flip-chip stack) and any two distinct sites are >= 1 apart, so a
    #          check of diameter r genuinely spans r grid units and a small
    #          radius cannot be faked by collapsing qubits onto a point;
    #      (c) short range: the measured interaction radius (largest check
    #          diameter) is within the class cap.
    #    A layout that fails (b) FAILS VERIFICATION: attaching coordinates is a
    #    locality claim, and a dishonest layout that merges green while earning
    #    nothing is a silent footgun for batch layout submissions. Codes that
    #    pass (b) but miss every cap in (c), or carry no layout at all, are
    #    simply `unrestricted` (an honest long-range layout is legitimate --
    #    unrestricted g is well defined); the computed class is surfaced as a
    #    named check either way, so demotion is never silent.
    #    "Short range" means a bounded,
    #    n-independent check diameter. The bilayer cap admits the weight-8 planar
    #    (tile-code) family: bulk checks span ~5.83, open-boundary corners ~6.71,
    #    both constant in n; 7.0 covers the family while rejecting layouts whose
    #    range grows with the code. Nesting: local-2d-single < local-2d-bilayer <
    #    unrestricted (the tighter class also qualifies for the looser ones; the
    #    site derives that). See TRACKS.md.
    #    Coordinates are planar or 3D (issue #1849), one dimension per layout;
    #    a mixed layout is rejected. The honesty checks (a) and (b) and the
    #    radius are dimension-free. The class caps are planar: a 3D layout is
    #    checked the same way, reported with dimension 3, and lands in
    #    `unrestricted`, where the site prices it by the D = 3 geometric
    #    efficiency (TRACKS.md).
    locality_class = "unrestricted"
    loc = doc.get("locality")
    if loc is not None:
        coords = loc["coordinates"]
        layers = loc.get("layers", 1)
        cover = len(coords) == n
        record("coordinates_cover_all_qubits", cover, f"{len(coords)} coords, n={n}")
        dims = {len(c) for c in coords}
        dim = next(iter(dims)) if len(dims) == 1 else None
        if cover:
            record(
                "coordinates_uniform_dimension",
                dim in (2, 3),
                f"D = {dim}"
                if dim in (2, 3)
                else f"points of dimension {sorted(dims)}; every point in a layout must be [x, y] or [x, y, z]",
            )
        if cover and dim in (2, 3):
            pts = [tuple(c) for c in coords]
            # radius over the generator supports (X and Z rows of a CSS
            # code, the qubit support of each stabilizer generator otherwise)
            radius, mult, min_spacing = layout_measures(coords, supports)
            max_mult = max(mult.values())
            bbox = [round(max(axis) - min(axis), 4) for axis in zip(*pts)]
            extent = math.prod(bbox)
            density_key = "qubits_per_unit_area" if dim == 2 else "qubits_per_unit_volume"
            report["computed"]["locality"] = {
                "dimension": dim,
                "interaction_radius": round(radius, 4),
                "layers": layers,
                "max_qubits_per_site": max_mult,
                "min_site_spacing": (round(min_spacing, 4) if min_spacing != float("inf") else None),
                density_key: round(len(pts) / extent, 4) if extent else None,
                "bbox": bbox,
            }
            # logical-operator locality (issue #1844): the Euclidean support
            # diameter of each stored distance witness in this layout. The
            # witnesses are upper bounds on the logical weight, so this is an
            # upper bound on how far the exhibited logicals spread, not a
            # minimum over all logicals (that would be a co-design search).
            ldiam = {}
            for side in sides(doc):
                wit = (doc["distance"].get(side) or {}).get("witness") or []
                if isinstance(wit, dict):  # Pauli witness: its qubit support
                    wit = sorted(set(wit["X"]) | set(wit["Z"]))
                if wit and all(0 <= q < n for q in wit):
                    ldiam[side] = round(support_diameter(coords, wit), 4)
            report["computed"]["diagnostics"]["logical_diameter"] = ldiam
            if "interaction_radius" in loc:
                record(
                    "interaction_radius_within_claim",
                    radius <= loc["interaction_radius"] + 1e-9,
                    f"measured {radius:.4f} <= claim {loc['interaction_radius']}",
                )
            record(
                "site_occupancy_within_layers", max_mult <= layers, f"max {max_mult} qubit(s) per site, layers={layers}"
            )
            record(
                "site_spacing_at_least_one",
                min_spacing >= 1.0 - 1e-9,
                "single occupied site"
                if min_spacing == float("inf")
                else f"min spacing between distinct sites {min_spacing:.4f} (>= 1.0 required)",
            )
            honest = max_mult <= layers and min_spacing >= 1.0 - 1e-9
            if honest:
                # Heuristic routing cost (issue #1847), computed from every
                # accepted layout, cap-exceeding ones included: how many
                # nearest-neighbor SWAPs an MST lower bound says each check
                # needs before its support is connected on this layout.
                # "Nearest neighbor" is one lattice step, the layout's minimum
                # site spacing (1.0 when only one site is occupied). A
                # diagnostic, never a rank; a code without a layout gets none.
                step = min_spacing if min_spacing != float("inf") else 1.0
                total, worst = routing_cost(supports, coords, step)
                report["computed"]["routing_cost"] = {
                    "heuristic": "mst-lower-bound",
                    "total_swaps": total,
                    "max_swaps_per_check": worst,
                    "lattice_step": round(step, 4),
                }
            if honest and dim == 2:
                locality_class = locality_class_for(dim, layers, radius, max_mult, min_spacing)
                caps = ", ".join(f"{c} <= {cap} at <= {ml} layer(s)" for c, ml, cap in LOCALITY_CLASSES)
                record(
                    "locality_class_computed",
                    True,
                    locality_class
                    if locality_class != "unrestricted"
                    else f"unrestricted: radius {radius:.4f} at {layers} layer(s) meets no class cap ({caps})",
                )
            elif honest:
                record(
                    "locality_class_computed",
                    True,
                    f"unrestricted: 3D layout (radius {radius:.4f} at "
                    f"{layers} layer(s)); the 2D-local classes need planar "
                    "coordinates, and the layout is priced by the D = 3 "
                    "geometric efficiency",
                )

    # 10. module structure (issue #1846). `locality.modules` assigns every
    #     qubit to a hardware module (one integer per qubit). It is the same
    #     kind of cheap, checkable layout evidence as the coordinates and is
    #     read independently of them: module membership says nothing about
    #     distance, and coordinates say nothing about which chip a qubit sits
    #     on. A partial assignment is rejected (a layout claim covers every
    #     qubit or it is not a layout claim). From a full assignment the
    #     verifier reports what a modular machine pays for: the checks whose
    #     support crosses a module boundary, the ports each module needs (the
    #     number of distinct modules it shares a check with), and the qubits
    #     per module. Earns the Layer-3 flag `modular`; the locality class and
    #     the efficiency scores never read it.
    modular = False
    modules = loc.get("modules") if loc is not None else None
    if modules is not None:
        cover_m = len(modules) == n
        record("modules_cover_all_qubits", cover_m, f"{len(modules)} module ids, n={n}")
        if cover_m:
            from collections import Counter

            ids = sorted(set(modules))
            per_module = Counter(modules)
            # crossings are reported by side for a CSS code (row index into
            # checks.X / checks.Z) and under "S" for a stabilizer code
            mod_sides = (("S", supports),) if stab else (("X", doc["checks"]["X"]), ("Z", doc["checks"]["Z"]))
            crossing = {side: [] for side, _ in mod_sides}
            neighbors = {m: set() for m in ids}
            for side, rows in mod_sides:
                for i, sup in enumerate(rows):
                    touched = {modules[q] for q in sup}
                    if len(touched) > 1:
                        crossing[side].append(i)
                        for m in touched:
                            neighbors[m] |= touched - {m}
            ports = {m: len(neighbors[m]) for m in ids}
            n_cross = sum(len(v) for v in crossing.values())
            report["computed"]["modules"] = {
                "count": len(ids),
                "qubits_per_module": {str(m): per_module[m] for m in ids},
                "cross_module_checks": n_cross,
                "cross_module_check_indices": crossing,
                "ports_per_module": {str(m): ports[m] for m in ids},
                "max_ports": max(ports.values()),
            }
            modular = True
            record(
                "modules_computed",
                True,
                f"{len(ids)} module(s), {n_cross} cross-module check(s), max {max(ports.values())} port(s) per module",
            )

    # 11. transversal logical gates (issue #1850, stage 1; top-level form in
    #     schema 0.8, issue #11082). Optional claims in `transversal_gates`
    #     (top-level, no circuit tier required) or the legacy in-circuit
    #     `circuit.gates` / `circuit.logicals`: a qubit permutation, possibly
    #     with H or S on every qubit, or a block-to-block CX, each with its
    #     claimed action on the logical operators of the accompanying
    #     logical basis. Pure GF(2): the gate must map every stabilizer
    #     generator into the stabilizer group and induce exactly the claimed
    #     action modulo stabilizers (transversal_gates.py documents the phase
    #     condition S additionally needs). A `diagonal` layer (issue #19939)
    #     may be non-Clifford and is checked on its phases mod 8 instead, with
    #     its level and width recomputed. A claim may omit its action
    #     (basis-free): it is then checked to preserve the stabilizers and to
    #     move some logical operator, and the block may omit the basis.
    #     Witness-backed and penalty-only: a verified gate is recorded in the computed block and listed on the
    #     code page, never ranked; a wrong claim fails the entry. Entries
    #     without the field are untouched.
    #     Gate claims remain CSS-only (the schema forbids them on stabilizer
    #     entries, whose circuit block carries gadget memories); a
    #     stabilizer entry claiming them fails here rather than passing
    #     unchecked on a schema-less fallback path.
    top_level_gates = isinstance(doc.get("transversal_gates"), dict)
    circuit_gates = isinstance(doc.get("circuit"), dict) and (
        "gates" in doc["circuit"] or "logicals" in doc["circuit"]
    )
    if stab and (top_level_gates or circuit_gates):
        record(
            "transversal_gates",
            False,
            "transversal gate claims are not accepted on a stabilizer entry",
        )
    if not stab:
        import transversal_gates

        gchecks, gcomputed = transversal_gates.verify_gates(doc, HX, HZ)
        for label, ok, detail in gchecks:
            record(label, ok, detail)
        if gcomputed is not None:
            report["computed"]["transversal_gates"] = gcomputed
    # 12. Tier B benchmark metadata (issues #4601, #4603). Optional and
    #     non-scoring: the schema holds the vocabulary and ranges, this checks
    #     the block against the entry and the board and records what the
    #     comparison says. Entries without the field are untouched, so no
    #     committed verdict moves.
    if "benchmark" in doc:
        report["computed"]["benchmark"] = benchmark_checks(doc, record, renamed)
    # 13. Tier C architecture metadata (issues #4601, #4674), carried only
    #     together with a benchmark block (schema rule). Same contract:
    #     optional, non-scoring, checked against the entry and the board,
    #     recorded under computed.architecture.
    if "architecture" in doc:
        report["computed"]["architecture"] = architecture_checks(doc, record, renamed)
    # Layer-1 locality class (computed) + Layer-3 flags (verifier-proven only;
    # the exact-d flag is added at site-build time from certs/, since exactness
    # is certified separately, not by this trustless check). `css` is the
    # verified CSS commutation; a stabilizer code carries `stabilizer` (its
    # verified isotropy) instead, and the two never share a board.
    report["computed"]["locality_class"] = locality_class
    report["computed"]["flags"] = {
        "css": bool(
            not stab and report["checks"] and all(c["ok"] for c in report["checks"] if c["check"] == "css_commutation")
        ),
        "stabilizer": bool(stab and css),
        "locality_class": locality_class,
        "modular": modular,
    }

    return report


def identity_keys(doc):
    """Return the keys the board's duplicate scan files an entry under, and nothing else.

    ``{"fingerprint", "signature", "css_equivalent"}`` as verify() records
    them: the stabilizer-group fingerprint, the Weisfeiler-Leman signature,
    and the fingerprints and signatures of the entry's local-Clifford CSS
    images (None when it has none). Computed by the same functions
    _verify_semantic calls, in the same order, so the values are the ones a
    full report would carry.

    For verify_all.py --board-base (issue #5578, change C): a sweep that
    leaves an unchanged entry's structural verdict to the base branch still
    has to scan it for collisions with the entries that changed, and this is
    what that scan reads. It raises on an entry it cannot read; the caller
    then verifies that entry in full.
    """
    import hashlib

    n = doc["n"]
    if is_stabilizer(doc):
        sig = signature(doc)
        A, B = stabilizer_matrices(doc)
        S = np.concatenate([A, B], axis=1)
        R_S, _ = gf2.rref(S)
        fp = hashlib.sha256(R_S.tobytes()).hexdigest()[:16]
        images = []
        found = is_css_up_to_local_clifford(A, B)
        if found is not None and found[1]:
            images = clifford_css_images(doc, found[0])
        k_val = None
    else:
        HX = _matrix(doc["checks"]["X"], n)
        HZ = _matrix(doc["checks"]["Z"], n)
        R_X, piv_X = gf2.rref(HX)
        R_Z, piv_Z = gf2.rref(HZ)
        k_val = n - len(piv_X) - len(piv_Z)
        sig = signature(doc, computed_k=k_val)
        fp = css_fingerprint(HX, HZ, rref_x=R_X, rref_z=R_Z)
        images, _capped = css_local_hadamard_images(doc)
    ceq = None
    if images:
        def _img_fp(im):
            if (
                not is_stabilizer(doc)
                and im["checks"]["X"] == doc["checks"]["Z"]
                and im["checks"]["Z"] == doc["checks"]["X"]
            ):
                return css_fingerprint(HZ, HX, rref_x=R_Z, rref_z=R_X)
            return css_fingerprint(_matrix(im["checks"]["X"], n), _matrix(im["checks"]["Z"], n))

        ceq = {
            "fingerprints": [_img_fp(im) for im in images],
            "signatures": [signature(im, computed_k=k_val)["hash"] for im in images],
        }
    return {"fingerprint": fp, "signature": sig, "css_equivalent": ceq}


def _board_entry(path, data, renamed=None):
    """Verify one board file from the bytes already read (None = oversize).

    ``renamed`` is verify()'s. A report made with it is not one the memo may
    hold, since its key (_memo_path) does not cover those documents;
    board_reports, the memo's only writer, never passes it.
    """
    entry = {
        "path": path,
        "slug": os.path.splitext(os.path.basename(path))[0],
        "doc": None,
        "report": None,
        "size_error": file_size_error(path) or None,
        "load_error": None,
    }
    if entry["size_error"] is None and data is not None:
        try:
            entry["doc"] = json.loads(data)
            # the keyword only when asked, so a caller's stand-in for verify()
            # that takes the document alone keeps working
            entry["report"] = verify(entry["doc"], renamed=renamed) if renamed else verify(entry["doc"])
        except Exception as e:  # noqa: BLE001 -- recorded, caller decides
            entry["load_error"] = f"{type(e).__name__}: {e}"
    return entry


# One snapshot per process: {"dir", "key", "reports"}. The board only moves
# forward within a process, so more slots would only retain memory (a
# 619-entry snapshot measured ~62 MB; see issue #966).
_BOARD_CACHE = {}

# Where the per-entry disk memo lives, a sibling of the verdict cache under
# the already-gitignored research/candidates/ (issue #2582). Overridable so a
# caller can point it at a scratch directory; empty disables it, and CI has
# none unless a job names a directory of its own (board_cache_dir).
BOARD_CACHE_ENV = "QLDPC_BOARD_CACHE"
BOARD_CACHE_DIRNAME = os.path.join("research", "candidates", ".boardcache")
_CLOSURE_DIGEST = {}

# The pinned files a structural report is computed from: what verify() with
# refute=False imports or opens, and the two files that fix the versions of
# numpy and jsonschema. The board memo keys on these pins rather than on the
# whole manifest, so re-pinning the site, a workflow or a checker script does
# not discard reports it cannot have changed. heuristic_distance.py is not
# here because only refute=True reaches it. test_board_memo.py follows the
# imports and traces the files opened, and fails when this list is not exact.
STRUCTURAL_CLOSURE = (
    "pyproject.toml",
    "schema/code.schema.json",
    "uv.lock",
    "verify/family_rules.py",
    "verify/gf2.py",
    "verify/qldpc_verify.py",
    "verify/transversal_gates.py",
)


def validator_closure_digest(manifest_path=None, only=None):
    """Digest the pinned validation closure, or the pins named in ``only``, as one hex string.

    The per-process memo could key on the board alone because a running
    process cannot change its own code underneath itself. A memo that
    outlives the process loses exactly that: codes/ can be byte-identical
    while verify/qldpc_verify.py is not, through a branch switch, a re-pin or
    an unmerged local edit, and a board-only key would then answer with
    reports produced by a verifier that is no longer the one being asked.
    That would let unmerged logic inside the hash-pinned gate decide dedup
    and novelty, which is the one thing the pin exists to prevent.

    verify/validator_manifest.json is already the reviewed list of every file
    the gate's behavior depends on: this module, gf2.py, the GF(2)
    accelerator, schema/code.schema.json, pyproject.toml and uv.lock. Keying
    on a digest of that mapping covers all of them at once and moves
    automatically whenever the closure is re-pinned, so nothing has to
    remember to extend this list. That is the digest for a verdict of the
    gate, which runs most of the closure.

    ``only`` narrows it to the named files, for a result computed from those
    alone: the board memo passes STRUCTURAL_CLOSURE. A named file the
    manifest does not pin still counts, as absent, so dropping or renaming
    one moves the digest.

    Returns "no-manifest" when the file is missing or unreadable, which is a
    distinct key rather than an error: a checkout without a manifest gets its
    own cache namespace instead of sharing a pinned one.
    """
    path = os.path.abspath(
        manifest_path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "validator_manifest.json")
    )
    import hashlib

    memo = (path, only)
    if memo in _CLOSURE_DIGEST:
        return _CLOSURE_DIGEST[memo]
    try:
        with open(path, "rb") as f:
            files = json.loads(f.read()).get("files") or {}
    except (OSError, ValueError, AttributeError):
        _CLOSURE_DIGEST[memo] = "no-manifest"
        return _CLOSURE_DIGEST[memo]
    h = hashlib.sha256()
    for name in sorted(files if only is None else only):
        h.update(name.encode("utf-8"))
        h.update(b"\0" + str(files.get(name)).encode("utf-8") + b"\0")
    _CLOSURE_DIGEST[memo] = h.hexdigest()
    return _CLOSURE_DIGEST[memo]


def board_cache_dir():
    """Return the disk-memo directory, or None when it is turned off.

    A directory named in QLDPC_BOARD_CACHE is the memo wherever the process
    runs, and an empty value turns the memo off. With the variable unset, a
    checkout gets research/candidates/.boardcache and CI gets nothing.

    CI has no memo by default, deliberately. The argument that the default
    one is safe is that a local memo's trust level equals the local
    checkout's, which is already total: anyone who can write it can edit
    verify/validate_candidate.py directly. That argument does not extend to
    a runner, so a runner is never answered from a directory it happened to
    find.

    A job may name one of its own (issue #5578). The reason the memo used to
    be off in CI without exception was that a fresh runner's cache is cold,
    so it gained nothing. That held while a job made one pass. A job now
    starts several processes that each need the whole board: the sweep, then
    the gate, and in the self-tests every gate subprocess and every test
    whose own small board evicted the in-process snapshot. Each paid for the
    pass again, 3.6 to 6.3 minutes a time on a hosted runner at 3,366
    entries, twice per code submission and eight times per suite run. A
    directory the job creates empty and that only its own verifier writes
    holds nothing but reports that verifier computed in this job. Nothing
    crosses from one run to the next. Keeping the directory that way is the
    job's to arrange: verify.yml wipes it in the step that first writes it.

    A report is filed under its entry's bytes, the pins of the files a
    structural verdict is computed from (STRUCTURAL_CLOSURE), and the
    bytes of every other entry verify() reads for it from its own
    checkout's codes/ (_memo_path; _partner_slugs names them: a benchmark's
    baseline, an architecture's partners, the parent of a declared
    relabeling). That is everything a structural verdict depends on, so a
    memo may be carried from one state of the board to another: an entry
    whose own bytes, partners and verifier are unchanged can only get the
    report it got before. Runs on main do carry one (issue #7253, the
    structural counterpart of verify_all's circuit record): verify.yml
    restores it only on a push to main, saves it only from a run on main,
    and the weekly run starts from an empty directory, so no line of it is
    more than a week from a verification made from scratch; site.yml reads
    and saves the same cache, so a site rebuild verifies the merge and not
    the board. No pull request step is handed it, and GitHub scopes a cache
    to the ref that wrote it, so a pull request can neither write what main
    reads nor be answered from it.
    """
    override = os.environ.get(BOARD_CACHE_ENV)
    if override is not None:
        return override or None
    if os.environ.get("CI"):
        return None
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, BOARD_CACHE_DIRNAME)


# The byte patterns that mark an entry as one verify() reads another entry
# for. An entry without any of them is keyed on its own bytes alone, so the
# common case costs no parse.
_PARTNER_MARKERS = (b"surface_baseline", b"clifford_relabel_of", b'"partner"')


def _partner_slugs(doc):
    """Return the slugs of the board entries verify() reads for ``doc``, sorted.

    The three places a document names another entry: the benchmark block's
    surface baseline (benchmark_checks), the partner of an architecture
    gadget (architecture_checks), and the parent of a declared Clifford
    relabeling (_verify_semantic). verify() reads each through _board_code,
    so the verdict depends on those entries' bytes as well as on the
    document's own. A field of the wrong shape names nothing: verify()
    fails it on its own terms and the report is keyed on the bytes that
    produced that failure.
    """
    out = set()
    if not isinstance(doc, dict):
        return []
    sb = ((doc.get("benchmark") or {}) if isinstance(doc.get("benchmark"), dict) else {}).get("surface_baseline")
    if isinstance(sb, dict) and isinstance(sb.get("slug"), str):
        out.add(sb["slug"])
    arch = doc.get("architecture")
    if isinstance(arch, dict):
        for g in arch.get("gadgets") or []:
            if isinstance(g, dict) and isinstance(g.get("partner"), str):
                out.add(g["partner"])
    prov = doc.get("provenance")
    if isinstance(prov, dict) and isinstance(prov.get("clifford_relabel_of"), str):
        out.add(prov["clifford_relabel_of"])
    return sorted(out)


def _partner_bytes(data):
    """Return (slug, bytes-or-None) for every entry verify() would read for these bytes.

    What _board_code reads: codes/<slug>.json in this checkout. An absent
    partner is part of the key too, since its absence is part of the
    verdict (the partner-on-board checks fail).
    """
    if not any(marker in data for marker in _PARTNER_MARKERS):
        return []
    try:
        doc = json.loads(data)
    except ValueError:
        return []
    out = []
    for slug in _partner_slugs(doc):
        try:
            with open(os.path.join(_checkout_codes_dir(), f"{slug}.json"), "rb") as f:
                out.append((slug, f.read()))
        except OSError:
            out.append((slug, None))
    return out


def _memo_path(cache_dir, data):
    """Where the cached report for these exact entry bytes lives.

    Per entry, not per board. The whole-board digest is why the in-process
    memo cannot amortise across a campaign: one merged submission changes one
    byte and re-arms all 1,782 entries. Keyed per entry, that merge
    re-verifies one.

    The key is the pins of STRUCTURAL_CLOSURE, the entry's bytes, and the bytes
    of every entry verify() reads for it (_partner_bytes), so a memo answers
    only when nothing the verdict was computed from has changed, whichever
    state of the board it was written under (issue #7253).
    """
    import hashlib

    h = hashlib.sha256()
    h.update(validator_closure_digest(only=STRUCTURAL_CLOSURE).encode("utf-8"))
    h.update(b"\0")
    h.update(data)
    for slug, partner in _partner_bytes(data):
        h.update(b"\0partner\0" + slug.encode("utf-8") + b"\0")
        h.update(partner if partner is not None else b"<absent>")
    key = h.hexdigest()
    return os.path.join(cache_dir, key[:2], key[2:] + ".json")


def _memo_read(cache_dir, path, data):
    """Return a board entry rebuilt from the memo, or None.

    None on anything unexpected, since a miss costs a re-verification and a
    wrong hit costs correctness. doc is parsed here rather than stored: it is
    json.loads of bytes already in hand, which is microseconds against the
    verification the memo is actually saving.
    """
    try:
        with open(_memo_path(cache_dir, data), encoding="utf-8") as f:
            memo = json.load(f)
    except (OSError, ValueError):
        return None
    if memo.get("memo_version") != _BOARD_MEMO_VERSION:
        return None
    report, load_error = memo.get("report"), memo.get("load_error")
    if report is None and load_error is None:
        return None
    entry = {
        "path": path,
        "slug": os.path.splitext(os.path.basename(path))[0],
        "doc": None,
        "report": report,
        "size_error": None,
        "load_error": load_error,
    }
    if load_error is None:
        try:
            entry["doc"] = json.loads(data)
        except ValueError:
            return None
    return entry


def _memo_write(cache_dir, data, entry):
    """Store one entry's report. A cache that cannot be written is not an error."""
    memo = {
        "memo_version": _BOARD_MEMO_VERSION,
        "closure": validator_closure_digest(only=STRUCTURAL_CLOSURE),
        "report": entry["report"],
        "load_error": entry["load_error"],
    }
    path = _memo_path(cache_dir, data)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(memo, f)
        os.replace(tmp, path)
    except OSError:
        pass


_BOARD_MEMO_VERSION = 2  # 2: partner bytes in the key (issue #7253)


def _read_board(code_dir):
    """Return ``([(path, bytes)], key)`` for <code_dir>/*.json.

    The key is a digest of the file names and the bytes read, what both
    in-process board memos are keyed on. An oversize file is not read and has
    None for its bytes.
    """
    import hashlib

    raw, h = [], hashlib.sha256()
    for p in sorted(glob.glob(os.path.join(code_dir, "*.json"))):
        data = None
        if not file_size_error(p):  # never read an oversize file
            with open(p, "rb") as f:
                data = f.read()
        h.update(os.path.basename(p).encode())
        h.update(b"\0" + (data if data is not None else b"<oversize>") + b"\0")
        raw.append((p, data))
    return raw, h.hexdigest()


def board_reports(code_dir, jobs=1):
    """Verify every <code_dir>/*.json structurally, memoized on the bytes read.

    ``jobs``: processes for the entries the memos do not answer, 0 for one
    per CPU, 1 (the default) for this process alone. The verdicts are the
    serial ones: a worker runs _board_entry on one file's bytes, which reads
    nothing a sibling worker writes, and this process assembles the results
    in path order and writes the memo as it does serially. On a four-core
    runner the structural pass over 3,400 entries is about a quarter of its
    serial 5.5 minutes (issue #5578).

    One process pays for the pass once, whoever asks: the site builder, the
    candidate validator and several tests each used to rescan and re-verify
    the whole board, all producing identical reports.

    The pass costs what the board costs, so the figure here goes stale as the
    board grows: it was "~15-20 s locally" when written, and measured 141 s
    over 1,560 entries on 2026-10-01 (issue #2328). Treat it as minutes, not
    seconds, when sizing anything that starts a fresh process.

    There is a second memo on disk, so a new process does not pay the pass
    again (issue #2582). It is keyed per entry rather than per board, which
    is what lets it amortise across a campaign: the in-process key is a
    digest of every board byte, so one merged correction re-arms all 1,778
    entries, while a per-entry key re-verifies the one that changed. Measured
    over 1,778 entries: 116.9 s with the memo off, 115.9 s cold, 0.70 s warm,
    and 0.72 s after one entry's bytes changed. Each key also covers the
    pinned files a structural verdict is computed from (STRUCTURAL_CLOSURE),
    because codes/ can be byte-identical while this file is not. It lives
    under the gitignored research/candidates/.boardcache. CI has none by
    default, so a runner cannot be answered by something other than the board
    in front of it; a job whose processes would each pay the pass points them
    at one directory it created empty (board_cache_dir).

    The memo key is a digest of the file names and the exact bytes the pass
    verifies, so a changed file re-verifies the board however it was written
    -- an edit that preserves size and mtime (cp -p, rsync -t, touch -r)
    cannot serve a stale report, and the key describes the content that was
    read rather than metadata sampled beside it. Hashing the board costs
    milliseconds against the tens of seconds the pass takes. Structural
    verification (refute=False) is deterministic, so the cached report is
    exactly what a fresh call would compute.

    Returns a tuple of dicts {path, slug, doc, report, size_error,
    load_error}: doc/report are None when size_error (file_size_error) or
    load_error (a parse or verify exception, recorded as text) is set. The
    entries are SHARED between callers: treat doc and report as read-only.
    """
    code_dir = os.path.abspath(code_dir)
    raw, key = _read_board(code_dir)
    if _BOARD_CACHE.get("dir") == code_dir and _BOARD_CACHE.get("key") == key:
        return _BOARD_CACHE["reports"]
    cache_dir = board_cache_dir()
    workers = (os.cpu_count() or 1) if jobs == 0 else int(jobs)
    entries = []
    if workers <= 1:
        for p, data in raw:
            hit = None
            if cache_dir and data is not None:
                hit = _memo_read(cache_dir, p, data)
            if hit is not None:
                entries.append(hit)
                continue
            entry = _board_entry(p, data)
            if cache_dir and data is not None and entry["size_error"] is None:
                _memo_write(cache_dir, data, entry)
            entries.append(entry)
    else:
        # The misses are verified in a pool, one per distinct byte string, so
        # two entries with the same bytes cost one verification as they do
        # serially (the second is a memo hit there); each path then gets its
        # own entry around the shared doc and report, as _memo_read builds one.
        import concurrent.futures

        misses = {}
        for p, data in raw:
            hit = None
            if cache_dir and data is not None:
                hit = _memo_read(cache_dir, p, data)
            entries.append(hit)
            if hit is None:
                misses.setdefault(data, []).append(len(entries) - 1)
        work = [(ps[0], data) for data, ps in misses.items()]
        with concurrent.futures.ProcessPoolExecutor(max_workers=max(1, min(workers, len(work)))) as pool:
            computed = pool.map(_board_entry, [raw[i][0] for i, _ in work], [data for _, data in work], chunksize=8)
            # Each report goes to the memo as it arrives, as in the serial
            # pass, so a build that is cut off keeps what it finished and the
            # next one starts from there (issue #16877).
            for (first, data), entry in zip(work, computed):
                if cache_dir and data is not None and entry["size_error"] is None:
                    _memo_write(cache_dir, data, entry)
                for i in misses[data]:
                    p = raw[i][0]
                    copy = dict(entry, path=p, slug=os.path.splitext(os.path.basename(p))[0])
                    if copy["size_error"] is not None:
                        copy["size_error"] = file_size_error(p) or None
                    entries[i] = copy
    reports = tuple(entries)
    _BOARD_CACHE.clear()
    _BOARD_CACHE.update(dir=code_dir, key=key, reports=reports)
    return reports


_COMPARISON_CACHE = {}


def _comparison_entry(path, data):
    """Like _board_entry, with comparison_report() for the report.

    An entry the light read cannot handle is verified in full, so the failure
    mode costs time and never drops an entry from the duplicate scan.
    """
    if data is not None and not file_size_error(path):
        try:
            doc = json.loads(data)
            report = comparison_report(doc)
        except Exception:  # noqa: BLE001 -- fail closed: verify it
            pass
        else:
            slug = os.path.splitext(os.path.basename(path))[0]
            return {"path": path, "slug": slug, "doc": doc, "report": report, "size_error": None, "load_error": None}
    return _board_entry(path, data)


def board_for_comparison(code_dir, jobs=1):
    """Return the board as the novelty gate reads it: board_reports entries, or lighter ones.

    Where full reports are to hand (a disk memo, or a pass this process has
    made) this is board_reports. Where they are not, as on a pull request's
    runner, each report is comparison_report() instead: the entries here are
    the base branch's, which verified them when they merged.

    Memoized on the bytes read, as board_reports is, so an entry added,
    changed or removed is seen by the next call. ``jobs`` is as for
    board_reports, and reaches it: a cold full pass made through here uses as
    many processes as the light read would.
    """
    code_dir = os.path.abspath(code_dir)
    if board_cache_dir() or _BOARD_CACHE.get("dir") == code_dir:
        return board_reports(code_dir, jobs=jobs)
    raw, key = _read_board(code_dir)
    if _COMPARISON_CACHE.get("dir") == code_dir and _COMPARISON_CACHE.get("key") == key:
        return _COMPARISON_CACHE["entries"]
    paths, blobs = [p for p, _ in raw], [data for _, data in raw]
    workers = (os.cpu_count() or 1) if jobs == 0 else int(jobs)
    if workers > 1 and len(paths) > 1:
        import concurrent.futures

        with concurrent.futures.ProcessPoolExecutor(max_workers=min(workers, len(paths))) as pool:
            entries = tuple(pool.map(_comparison_entry, paths, blobs, chunksize=16))
    else:
        entries = tuple(_comparison_entry(p, d) for p, d in raw)
    _COMPARISON_CACHE.clear()
    _COMPARISON_CACHE.update(dir=code_dir, key=key, entries=entries)
    return entries


def main(path):
    ferr = file_size_error(path)
    if ferr:
        print(
            json.dumps(
                {
                    "name": None,
                    "checks": [{"check": "file_size_within_limit", "ok": False, "detail": ferr}],
                    "ok": False,
                    "computed": {},
                    "earned_distance": {},
                },
                indent=2,
            )
        )
        return 1
    try:
        with open(path) as f:
            doc = json.load(f)
    except FileNotFoundError:
        print(f"could not open {path}: file not found", file=sys.stderr)
        return 2
    except json.JSONDecodeError as e:
        print(f"could not parse {path}: not valid JSON ({e})", file=sys.stderr)
        return 2
    report = verify(doc, refute=True)  # the per-submission CLI runs the gate
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python qldpc_verify.py <submission.json>", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))

