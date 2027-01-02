"""
Transversal-gate claims (issue #1850, stage 1): the GF(2) check behind
`circuit.gates` and the schema-0.8 top-level `transversal_gates.gates` form.

A transversal gate on a CSS code is a qubit permutation, optionally composed
with one single-qubit Clifford applied to every qubit (H or S), or a CX from
each qubit of one code block to a qubit of a second block. Every type but the
`diagonal` of stage 4 below, which has its own check, maps Paulis to Paulis, so
its action is a linear map on symplectic vectors (x | z) over GF(2), and the two
facts a claim rests on are linear algebra:

  preserves   the image of every stabilizer generator lies in the stabilizer
              group (x-part in rowspace(H_X), z-part in rowspace(H_Z), per
              block). The gate is invertible on Paulis and the group is
              finite, so this is equality of groups, not containment. For S
              the GF(2) image cannot see the phase: S maps X on a support of
              weight w to i^w (XZ) on that support, so every X-check must
              have weight 0 mod 4 or the gate sends a stabilizer to minus a
              stabilizer and leaves the code space.
  action      the image of each logical generator, reduced modulo the
              stabilizers, equals the claimed product of logical generators
              exactly. The check is up to stabilizers only: a logical factor
              the gate introduces belongs in the claim's product list. The
              GF(2) image does not see phases, so S and S^dagger share a
              claim: the symplectic action is what the board can verify
              without trusting anything.

The submitter supplies the logical basis the claim is written in
(`circuit.logicals` or `transversal_gates.logicals`, k X-type and k Z-type
representatives with identity pairing) and the verifier checks that basis
first, so a claim cannot rest on operators that are not logicals of this code.
Nothing here ranks: a verified gate is a listed property, a wrong claim fails
verification.

Stage 2 (issue #2894) adds the `match` type: a W <= 2 diagonal layer, S on a
subset `support` of the qubits together with CZ on a disjoint `pairs`
matching (clifford "S"), or its Hadamard mirror, SHS on the subset with
CZ# = (H x H) CZ (H x H) on the matching (clifford "SHS"). The S family is
Z-diagonal and fixes every Z check exactly; the SHS family is X-diagonal
and fixes every X check. On the other side the GF(2) image of a check row
a is a itself plus a Z-part (a AND 1_support) XOR (P a), with P the
adjacency matrix of the matching, and that part must lie in the opposite
row space. The phase the GF(2) image cannot see has two sources: S sends
X_q to i X_q Z_q, one factor of i per supported qubit of a, and CZ sends
X_i X_j on a matched pair inside a to X_i Z_j X_j Z_i = -X_i X_j Z_i Z_j,
one factor of -1 per pair inside a. The image is +1 times a stabilizer iff

    |a AND support| + 2 #{(i, j) in pairs : a_i = a_j = 1}  ==  0  (mod 4),

which reduces to the uniform-S rule |a| == 0 (mod 4) when the support is
every qubit and there are no pairs. SHS sends Z_q to i X_q Z_q and CZ#
sends Z_i Z_j to -X_i X_j Z_i Z_j, so the SHS rule is the same count on the
Z-check rows; HSH, which sends Z_q to -i X_q Z_q, satisfies the same
congruence because 2p == -2p (mod 4). Checked against dense conjugation on
[[4,2,2]], the weight-6 [[6,4,2]] test code, and the Steane code (every
support, every matching) in test_transversal_gates.py.

Pauli correction on `match` (issue #17705). A `match` claim may carry
`pauli_correction: {"X": [...], "Z": [...]}`, two lists of distinct qubits.
Write u and v for their indicator vectors, C = X^u Z^v for the Pauli they
name, and L for the bare layer.

  convention  The claimed gate is C L: the layer acts first, the correction
              second. A qubit in the X list only gets X, in the Z list only
              gets Z, and in both lists gets Y (X_q Z_q = -i Y_q; a global
              phase changes no conjugation, so it is not recorded).

Conjugating a Pauli by C only multiplies it by a sign, -1 per
anticommutation: C (X^x Z^z) C^dagger = (-1)^{v.x + u.z} X^x Z^z. The sign is
read off the image under L, not off the check itself. For clifford "S", with
c(a) the count above and e(a) = (a AND 1_support) XOR (P a) the Z-part that L
adds to X^a:

    X check a:  L sends it to i^{c(a)} X^a Z^{e(a)}, so C L sends it to
                i^{c(a) + 2 (v.a + u.e(a))} X^a Z^{e(a)};
                need c(a) + 2 (v.a + u.e(a)) == 0 (mod 4).
    Z check b:  L fixes it, so C L sends it to (-1)^{u.b} Z^b;
                need u.b == 0 (mod 2).

The second line has no counterpart in the bare rule: L alone never moves a Z
check, but an X in the correction can. Clifford "SHS" is the same with X and Z
(and u and v) exchanged. The correction leaves the GF(2) image alone, so the
stabilizer-group and logical-action checks are those of the bare layer.
Consequences:

  sign only   C contributes a multiple of 2, so it cannot repair a factor
              +-i. (That factor never occurs alone: c(a) = a.e(a) mod 2, so an
              odd c(a) means Z^{e(a)} is no stabilizer and the GF(2) check
              fails too.)
  existence   Every layer that passes the GF(2) check has some accepted
              correction: the sign of the image is multiplicative over the
              checks, so it is v.a for some v. The bare rule therefore says
              whether the layer needs a correction, and the claim must name
              one that works; the verifier never supplies it.
  order       C after L and C before L differ by the Pauli Z^{e(u)} (X^{e(v)}
              for SHS). In an accepted claim it commutes with every check
              (e(u).a = u.e(a), even because X^u commutes with the Z checks
              and Z^{e(a)} is a product of them), so
              the verdict and the action modulo Paulis are the same in both
              orders, but the two gates can differ by a logical Pauli.
  no credit   C may itself be a logical Pauli. The tier records actions
              modulo Paulis, so that changes no recorded action. A layer that
              acts trivially stays refused as a code automorphism whatever its
              correction, and a claim that repeats the layer of an earlier
              claim of the block with another correction (or with and without
              one) is refused: it is the same logical gate modulo Paulis and
              would be listed twice.

Checked against dense matrices (the action on the code space, and conjugation
of the checks), with random corrections of every type, on the three codes above
in test_transversal_gates.py.

Stage 3 (issue #11702) adds the `signed_s` type, the signed-sublattice gate
of arXiv:2610.03920 (eqs. 166 and 190): XS on every qubit of `support_a`,
XS^dagger on every qubit of `support_b` (disjoint), identity elsewhere, no
permutation. By dense conjugation (test_transversal_gates.py)

    (XS) X (XS)^dagger = -i XZ,                (XS) Z (XS)^dagger = -Z,
    (XS^dagger) X (XS^dagger)^dagger = +i XZ,  (XS^dagger) Z (XS^dagger)^dagger = -Z,

so the GF(2) image is that of S on A | B (an X check row a gains the Z-part
a AND 1_{A|B}, Z parts are fixed), and the phases it cannot see are, with
A = support_a and B = support_b,

    X check a:  i^{|a & B| - |a & A|} X^a Z^{a & (A|B)},
                so |a & B| - |a & A| == 0 (mod 4);
    Z check b:  (-1)^{|b & (A|B)|} Z^b,  so |b & (A|B)| == 0 (mod 2).

The X factor is what flips the Z checks, so unlike `match` this layer does
not fix them exactly. Once the GF(2) image of a lies in rowspace(H_Z),
|a & (A|B)| is even (the image commutes with a), so the X-check difference
is even and the mod-4 clause is a balance condition: a weight-6 check split
3/3 between the sublattices passes where uniform S fails. With A every qubit
and B empty the X-check clause is the uniform-S rule |a| == 0 (mod 4).
Checked against dense conjugation for every assignment of the qubits to
A, B or neither on [[4,2,2]], the [[6,4,2]] test code and a [[5,2,1]] code
whose Z checks are not all even on a set the X checks miss.

Stage 4 (issue #19939) adds the `diagonal` type, the first that can be
non-Clifford: `layer` is an explicit list of {gate, qubits} with gates T, S,
Z, CS, CZ, CCZ and the daggers TDG, SDG, CSDG, on one block, no permutation.
The layer is diagonal, so it is decided by integer arithmetic on its phases.

  phase       On the basis state |v> the layer is exp(2 pi i f(v) / 8), with
              f(v) the sum over the gates of weight * (product of the gate's
              bits of v) mod 8: T = 1, S = CS = 2, Z = CZ = CCZ = 4, and a
              dagger negates. A gate on r qubits has weight u 2^(r-1).
  expansion   Let g_1 .. g_m generate ker(H_Z): independent X checks, then k
              logical X representatives. Every function F(t) = f(XOR_j t_j g_j)
              of the bits t is a unique multilinear polynomial over Z/8,
              F(t) = sum_J c_J prod_{j in J} t_j, and Moebius inversion gives
              c_J = sum_{T subset J} (-1)^(|J|-|T|) f(XOR_{j in T} g_j).
  preserves   A code state is a sum over a coset v + rowspace(H_X) of ker(H_Z)
              with equal amplitudes, so the layer maps the code space to itself
              iff f is constant on every such coset, that is iff F does not
              depend on the stabilizer bits, that is (uniqueness) iff c_J = 0
              for every J holding a stabilizer generator.
  action      The other c_J are the logical gate, phases included: it is
              T^(c_i) on logical i, CS^(c_ij / 2) on a pair, CCZ^(c_ijk / 4)
              on a triple.
  |J| <= 3    The bit of v on qubit q is the parity of {t_j : g_j has q} =: A,
              which as an integer is sum_{0 != B subset A} (-2)^(|B|-1) t_B.
              So a gate on qubits with sets A_1 .. A_r contributes
              u 2^(r-1) prod_i (-2)^(|B_i|-1) t_(B_1 u .. u B_r), a multiple of
              2^(r-1 + sum |B_i| - r) = 2^(sum |B_i| - 1), and sum |B_i| is at
              least |J| for J the union. Hence 2^(|J|-1) divides c_J: it is 0
              mod 8 for |J| > 3, c_ij is even and c_ijk is 0 or 4, so sets of
              size at most 3 decide everything. For |J| = 3 only terms with
              sum |B_i| = 3 survive mod 8, where the B_i are a partition of J,
              so c_xyz / 4 is the parity over the gates with u odd of
              sum over the maps s of {1,2,3} onto the gate's qubits of
              x_s(1) y_s(2) z_s(3). That form is what _PhaseLayer sums.
  level       X_i D X_i D^dagger for the logical gate D has phase
              F(a + e_i) - F(a). It is a Pauli for every i iff all c_i are
              even, all c_ij are 0 mod 4 and all c_ijk are 0; then D is
              Clifford (level 2, or a Pauli when also c_i = 0 mod 4 and
              c_ij = 0), otherwise it is at level 3. The level is a property of
              the operator, so it does not depend on the logical basis, though
              the individual c_J do. A claim states its `level`, 2 or 3, and it
              must be the computed one; a layer that acts as a logical Pauli or
              the identity is refused, as for the other types.
  width       Qubits that share a gate are coupled. `width` is the size of the
              largest connected block of coupled qubits, and must be stated
              correctly: the layer is one step of depth 1 only for hardware
              whose native gates act on that many qubits. The report also says
              whether the listed gates are strictly disjoint. Gates on one
              qubit set that cancel are refused, so every listed coupling is
              real. A wide layer is not refused, and nothing here claims fault
              tolerance.

The logical action is recomputed and only summarised in the report: the
number of logical T, S, Z, CS, CZ and CCZ type coefficients, in the declared
logical basis or, when the block declares none, in one the verifier picks. A
`logical_action` on a diagonal claim is refused. The cost grows with the cube
of the number m of generators, so a claim with more than
DIAGONAL_MAX_GENERATORS of them or DIAGONAL_MAX_GATES gates is refused, as is a
block with more than DIAGONAL_MAX_CLAIMS diagonal claims. Checked against dense
state vectors on [[4,2,2]], [[8,3,2]], [[15,1,3]] and random CSS codes in
test_transversal_gates.py.

`computed["action"]` in the report is the claim as the verifier accepted
it (sorted), not an independent recomputation: it is only populated when
the induced action matched the claim modulo stabilizers, so it is safe to
display and useless as an oracle for filling in a claim.

Basis-free claims. A claim may omit `logical_action`, and a block whose
claims all omit it may omit `logicals`. Such a claim says only what the
board displays and filters on: this gate is a logical gate of the code. The
verifier checks the same preservation and phase conditions, and replaces the
action check with a basis-independent one: some logical operator (an element
of ker(H_Z) as an X-type operator or of ker(H_X) as a Z-type one, on either
block of a CX) is not sent to itself modulo the stabilizers. Without that
the gate would be a code automorphism, which is refused exactly as a claimed
trivial action is. An explicit action is basis-dependent, and on a high-rate
code in an arbitrary basis it is a dense k x k table: 2.1 MB for the H and S
claims of a [[512,438,4]] entry, plus 0.45 MB for the basis it is written
in. The basis-free form keeps the verified fact and drops the table, and
`computed["basis_free"]` marks it, with an empty `action`.
"""

import itertools
import re

import gf2
import numpy as np

GATES = ("permutation", "H", "S", "CX", "match", "signed_s", "diagonal")
MATCH_CLIFFORDS = ("S", "SHS")
# diagonal layers: gate -> (number of qubits, phase weight in units of 2 pi / 8)
DIAGONAL_GATES = {
    "T": (1, 1),
    "TDG": (1, 7),
    "S": (1, 2),
    "SDG": (1, 6),
    "Z": (1, 4),
    "CS": (2, 2),
    "CSDG": (2, 6),
    "CZ": (2, 4),
    "CCZ": (3, 4),
}
DIAGONAL_LEVELS = (2, 3)
# size limits of the cubic check: one core took 13 s on the densest claim they
# allow (512 logical qubits, n = 1000, 4000 random CCZ) and 2 s on 125 copies of
# [[8,3,2]] (500 generators, n = 1000, sparse checks)
DIAGONAL_MAX_GENERATORS = 512
DIAGONAL_MAX_GATES = 4000
DIAGONAL_MAX_CLAIMS = 4
_LABEL = re.compile(r"^([XZ])([0-9]+)('?)$")


class _Reducer:
    """Reduce vectors modulo the GF(2) row space of one matrix, with the RREF
    computed once (gf2.in_rowspace re-echelonizes per call, which is fine for
    two witnesses and too slow for every check row of a large code).
    """

    def __init__(self, M):
        self.R, self.piv = gf2.rref(M)

    def reduce(self, V):
        V = (np.asarray(V, dtype=np.int8) % 2).astype(np.int8).copy()
        for i, c in enumerate(self.piv):
            mask = V[:, c].astype(bool)
            if mask.any():
                V[mask] ^= self.R[i]
        return V

    def contains_rows(self, V):
        return not self.reduce(V).any()


def _supports_to_matrix(rows, n):
    M = np.zeros((len(rows), n), dtype=np.int8)
    for r, sup in enumerate(rows):
        for q in sup:
            M[r, q] ^= 1
    return M


def _basis_errors(logicals, n, k, HX, HZ):
    """[] iff `logicals` is a symplectic logical basis of the code: k
    supports per side, in range and without repeats, X_i in ker(H_Z), Z_i in
    ker(H_X), and X_i Z_j^T = [i == j] over GF(2). Identity pairing implies
    independence modulo the stabilizers (a combination of X_i lying in
    rowspace(H_X) would commute with every Z_j).
    """
    errs = []
    for side in ("X", "Z"):
        rows = logicals[side]
        if len(rows) != k:
            errs.append(f"logicals.{side} has {len(rows)} operators; the code has k={k}")
        for i, sup in enumerate(rows):
            if len(set(sup)) != len(sup) or (sup and max(sup) >= n):
                errs.append(f"logicals.{side}[{i}] must list distinct qubit indices below n={n}")
    if errs:
        return errs, None, None
    LX = _supports_to_matrix(logicals["X"], n)
    LZ = _supports_to_matrix(logicals["Z"], n)
    bad_x = [i for i in range(k) if not gf2.commutes(LX[i], HZ)]
    bad_z = [i for i in range(k) if not gf2.commutes(LZ[i], HX)]
    if bad_x:
        errs.append(f"logicals.X{bad_x[:4]} do not commute with the Z checks")
    if bad_z:
        errs.append(f"logicals.Z{bad_z[:4]} do not commute with the X checks")
    pairing = (LX @ LZ.T) % 2
    if not np.array_equal(pairing, np.eye(k, dtype=np.int8)):
        errs.append(
            "logicals are not a symplectic basis: X_i and Z_j must "
            "anticommute exactly when i = j (pairing matrix is not "
            "the identity)"
        )
    return errs, LX, LZ


def _parse_label(label, k, blocks):
    """(pauli, index, block) for a generator label, or None if it names no
    generator of this claim (index out of range, or a primed label on a
    single-block gate).
    """
    m = _LABEL.match(label)
    if not m:
        return None
    pauli, idx, prime = m.group(1), int(m.group(2)), m.group(3) == "'"
    if idx >= k or (prime and blocks == 1):
        return None
    return pauli, idx, int(prime)


def _generator_labels(k, blocks):
    return [f"{p}{i}{prime}" for prime in ([""] if blocks == 1 else ["", "'"]) for p in ("X", "Z") for i in range(k)]


def _image(gate, pinv, p, X, Z, blocks, match=None):
    """Symplectic image of the operators whose x- and z-parts are the rows of
    X and Z, each of shape (m, blocks, n). Qubit i is sent to p[i], so a
    support vector v becomes v[pinv] (v'[p[i]] = v[i]); the Clifford acts
    after the permutation, and being uniform it commutes with it anyway.
    For `match`, `match` is (clifford, indicator, P): S on the indicated
    qubits and CZ on the matching P send X^x to X^x Z^{(x & ind) ^ P x};
    SHS and CZ# send Z^z to X^{(z & ind) ^ P z} Z^z (no permutation).
    For `signed_s`, `match` is the indicator of support_a | support_b, and
    X^x goes to X^x Z^{x & ind} with Z parts fixed (no permutation): the
    X factors and the sublattice signs only move phases.
    """
    if gate == "signed_s":
        Z2 = Z.copy()
        Z2[:, 0] ^= (X[:, 0] & match).astype(np.int8)
        return X, Z2
    if gate == "match":
        clifford, ind, P = match
        if clifford == "S":
            extra = ((X[:, 0] & ind) ^ ((X[:, 0] @ P) % 2)).astype(np.int8)
            Z2 = Z.copy()
            Z2[:, 0] ^= extra
            return X, Z2
        extra = ((Z[:, 0] & ind) ^ ((Z[:, 0] @ P) % 2)).astype(np.int8)
        X2 = X.copy()
        X2[:, 0] ^= extra
        return X2, Z
    if gate == "CX":
        # control block 0, target block 1: X_i -> X_i X'_{p[i]},
        # Z'_{p[i]} -> Z_i Z'_{p[i]}, Z on the control and X on the target
        # untouched.
        X2, Z2 = X.copy(), Z.copy()
        X2[:, 1] ^= X[:, 0][:, pinv]
        Z2[:, 0] ^= Z[:, 1][:, p]
        return X2, Z2
    Xp, Zp = X[:, :, pinv], Z[:, :, pinv]
    if gate == "H":
        return Zp, Xp
    if gate == "S":
        return Xp, (Xp ^ Zp).astype(np.int8)
    return Xp, Zp


def _match_errors(g, idx, n):
    """([errors], (clifford, indicator, P)) for a `match` claim: the
    clifford names the family, `support` lists distinct qubits below n, and
    `pairs` is a matching (distinct endpoints, no qubit in two pairs, every
    endpoint below n). The matching condition is what makes the layer
    W <= 2 and what the phase count assumes.
    """
    errs = []
    clifford = g.get("clifford")
    if clifford not in MATCH_CLIFFORDS:
        errs.append(f"gates[{idx}].clifford must be one of {list(MATCH_CLIFFORDS)}")
    support = g.get("support")
    pairs = g.get("pairs")
    if not isinstance(support, list) or not isinstance(pairs, list):
        errs.append(f"gates[{idx}] (match) needs `support` and `pairs` lists")
        return errs, None
    if len(set(support)) != len(support) or any(not isinstance(q, int) or q < 0 or q >= n for q in support):
        errs.append(f"gates[{idx}].support must list distinct qubit indices below n={n}")
    seen = set()
    for pr in pairs:
        if not isinstance(pr, list) or len(pr) != 2 or any(not isinstance(q, int) or q < 0 or q >= n for q in pr):
            errs.append(f"gates[{idx}].pairs entries must be two distinct qubit indices below n={n}")
            break
        i, j = pr
        if i == j or i in seen or j in seen:
            errs.append(
                f"gates[{idx}].pairs is not a matching: qubit "
                f"{i if (i == j or i in seen) else j} appears in two "
                f"pairs or is paired with itself"
            )
            break
        seen.update(pr)
    if not support and not pairs:
        errs.append(f"gates[{idx}] (match) has an empty support and no pairs: the identity")
    if errs:
        return errs, None
    ind = np.zeros(n, dtype=np.int8)
    ind[support] = 1
    P = np.zeros((n, n), dtype=np.int8)
    for i, j in pairs:
        P[i, j] = P[j, i] = 1
    return [], (clifford, ind, P)


def _correction_errors(g, idx, n):
    """Return ([errors], (u, v)) for the `pauli_correction` of a `match` claim.

    u and v are the indicators of its X and Z lists. The field is an object
    with exactly the keys X and Z, each a list of distinct integers (no
    booleans, no floats) in 0..n-1. One list may be empty; both empty is the
    identity and is refused, so a claim has one spelling: no correction means
    no field.
    """
    corr = g["pauli_correction"]
    where = f"gates[{idx}].pauli_correction"
    if not isinstance(corr, dict) or set(corr) != {"X", "Z"}:
        return [f"{where} must be an object with exactly the keys X and Z"], None
    errs = []
    for side in ("X", "Z"):
        sup = corr[side]
        if (
            not isinstance(sup, list)
            or any(type(q) is not int or q < 0 or q >= n for q in sup)
            or len(set(sup)) != len(sup)
        ):
            errs.append(f"{where}.{side} must list distinct qubit indices below n={n}")
    if not errs and not corr["X"] and not corr["Z"]:
        errs.append(f"{where} has empty X and Z lists: the identity; omit the field instead")
    if errs:
        return errs, None
    u, v = np.zeros(n, dtype=np.int64), np.zeros(n, dtype=np.int64)
    u[corr["X"]] = 1
    v[corr["Z"]] = 1
    return [], (u, v)


def _layer_key(g):
    """Return the bare layer of a well-formed `match` claim, independent of list order."""
    return g["clifford"], frozenset(g["support"]), frozenset(frozenset(pr) for pr in g["pairs"])


def _signed_errors(g, idx, n):
    """Return ([errors], (ind_a, ind_b)) for a `signed_s` claim.

    `support_a` and `support_b` must list distinct qubits below n, share
    none, and not both be empty (that would be the identity).
    """
    errs = []
    sa, sb = g.get("support_a"), g.get("support_b")
    if not isinstance(sa, list) or not isinstance(sb, list):
        errs.append(f"gates[{idx}] (signed_s) needs `support_a` and `support_b` lists")
        return errs, None
    for name, sup in (("support_a", sa), ("support_b", sb)):
        if len(set(sup)) != len(sup) or any(not isinstance(q, int) or q < 0 or q >= n for q in sup):
            errs.append(f"gates[{idx}].{name} must list distinct qubit indices below n={n}")
    if errs:
        return errs, None
    both = sorted(set(sa) & set(sb))
    if both:
        errs.append(f"gates[{idx}] (signed_s): qubits {both[:4]} are in both support_a and support_b")
    if not sa and not sb:
        errs.append(f"gates[{idx}] (signed_s) has empty support_a and support_b: the identity")
    if errs:
        return errs, None
    ind_a = np.zeros(n, dtype=np.int8)
    ind_b = np.zeros(n, dtype=np.int8)
    ind_a[sa] = 1
    ind_b[sb] = 1
    return [], (ind_a, ind_b)


def _diagonal_errors(g, idx, n):
    """Return ([errors], net) for the fields of a `diagonal` claim.

    net maps each sorted qubit tuple to the total weight mod 8 of the gates
    on it. A gate is listed once per qubit set, and the gates on a set may not
    cancel, so `net` couples exactly the qubits the list couples.
    """
    where = f"gates[{idx}]"
    for key in ("permutation", "logical_action"):
        if key in g:
            return [f"{where} (diagonal) does not take a {key}"], None
    errs = []
    if type(g.get("level")) is not int or g["level"] not in DIAGONAL_LEVELS:
        errs.append(f"{where}.level must be one of {list(DIAGONAL_LEVELS)}")
    if type(g.get("width")) is not int or g["width"] < 1:
        errs.append(f"{where}.width must be a positive integer")
    layer = g.get("layer")
    if not isinstance(layer, list) or not layer:
        return [*errs, f"{where} (diagonal) needs a non-empty `layer` list of {{gate, qubits}}"], None
    if len(layer) > DIAGONAL_MAX_GATES:
        return [*errs, f"{where}.layer has {len(layer)} gates; the limit is {DIAGONAL_MAX_GATES}"], None
    net, seen = {}, set()
    for i, item in enumerate(layer):
        if not isinstance(item, dict) or set(item) != {"gate", "qubits"}:
            errs.append(f"{where}.layer[{i}] must be an object with exactly the keys gate and qubits")
            break
        name, qubits = item["gate"], item["qubits"]
        if not isinstance(name, str) or name not in DIAGONAL_GATES:
            errs.append(f"{where}.layer[{i}].gate must be one of {list(DIAGONAL_GATES)}")
            break
        arity, weight = DIAGONAL_GATES[name]
        if (
            not isinstance(qubits, list)
            or any(type(q) is not int or q < 0 or q >= n for q in qubits)
            or len(set(qubits)) != len(qubits)
            or len(qubits) != arity
        ):
            errs.append(f"{where}.layer[{i}]: {name} needs {arity} distinct qubit indices below n={n}")
            break
        key = tuple(sorted(qubits))
        if (name, key) in seen:
            errs.append(f"{where}.layer[{i}] repeats {name} on qubits {list(key)}")
            break
        seen.add((name, key))
        net[key] = (net.get(key, 0) + weight) % 8
    else:
        cancelled = [list(key) for key, w in net.items() if w == 0]
        if cancelled:
            errs.append(f"{where}.layer: the gates on qubits {cancelled[0]} cancel; leave them out")
    return errs, (None if errs else net)


def _diagonal_width(net):
    """Size of the largest block of qubits connected through shared gates."""
    block = {}
    for key in net:
        merged = set(key).union(*(block.get(q, ()) for q in key))
        for q in merged:
            block[q] = merged
    return max(len(b) for b in block.values())


def _diagonal_key(net):
    """Return the layer modulo single-qubit Z, so modulo Paulis, as a hashable key."""
    reduced = {key: w % 4 if len(key) == 1 else w for key, w in net.items()}
    return frozenset((key, w) for key, w in reduced.items() if w)


class _PhaseLayer:
    """The phase function f of a diagonal layer, and its coefficients c_J, |J| <= 3."""

    def __init__(self, net):
        self.parts = []  # per gate size r: (qubits, one row per gate; weights)
        terms = []  # (s(1), s(2), s(3)) for every gate with u odd and every map s onto its qubits
        for r in (1, 2, 3):
            keys = [key for key in net if len(key) == r]
            if not keys:
                continue
            Q = np.array(keys, dtype=np.int64)
            w = np.array([net[key] for key in keys], dtype=np.int64)
            self.parts.append((Q, w))
            odd = Q[(w >> (r - 1)) % 2 == 1]
            terms += [odd[:, s] for s in itertools.product(range(r), repeat=3) if len(set(s)) == r]
        self.terms = np.concatenate(terms)

    def coefficients(self, x, G):
        """(c_x, [c_xy for rows y of G], [[c_xyz / 4 for rows z] for rows y]).

        Only gates that touch the support of x contribute to c_xy and c_xyz,
        so a sparse x is cheap. The float products are sums of at most n ones,
        hence exact.
        """
        single, pairs = 0, np.zeros(len(G), dtype=np.int64)
        for qubits, weights in self.parts:
            hit = x[qubits].any(axis=1)
            Q, w = qubits[hit], weights[hit]
            fx = x[Q].all(axis=1).astype(np.int64)
            single += int(fx @ w)
            Y = G[:, Q]
            pairs += (Y ^ x[Q]).all(axis=2) @ w - Y.all(axis=2) @ w - fx @ w
        terms = self.terms[x[self.terms[:, 0]] != 0]
        cols2, at2 = np.unique(terms[:, 1], return_inverse=True)
        cols3, at3 = np.unique(terms[:, 2], return_inverse=True)
        shape = (len(cols2), len(cols3))
        M = np.bincount(at2 * shape[1] + at3, minlength=shape[0] * shape[1]).reshape(shape) % 2
        left = (G[:, cols2].astype(np.float32) @ M.astype(np.float32)) % 2
        triples = (left @ G[:, cols3].T.astype(np.float32)) % 2
        return single % 8, pairs % 8, triples


def _diagonal_logicals(HX, HZ, LX, red_x, kernels):
    """Return (stabilizer rows of HX that are independent, logical X rows), or None.

    Together the rows are a basis of ker(H_Z). None means the declared logical
    X operators do not complete one, so f would not be tested on all of it.
    """
    stab = np.asarray(gf2.rref(HX.T)[1], dtype=np.int64)
    K = kernels()[0]
    if LX is None:
        LX = gf2.rref(red_x.reduce(K))[0]
    if len(stab) + len(LX) != len(K) or gf2.rank(np.concatenate([HX[stab], LX])) != len(K):
        return None
    return stab, LX


def _diagonal_check(g, idx, net, HX, HZ, LX, red_x, kernels, computed):
    """([preservation errors], [action errors]) for a well-formed `diagonal` claim.

    Fills `computed` with the width, disjointness, and, when the layer
    preserves the code space, the level and the summary of the logical action.
    """
    where = f"gates[{idx}] (diagonal)"
    touched = [q for key in net for q in key]
    computed["layer_size"] = len(g["layer"])
    computed["layer_qubits"] = len(set(touched))
    computed["width"] = _diagonal_width(net)
    computed["disjoint"] = sum(len(item["qubits"]) for item in g["layer"]) == len(set(touched))
    perrs = []
    if g["width"] != computed["width"]:
        perrs.append(
            f"{where}: claimed width {g['width']}, but the largest block of qubits coupled by the gates "
            f"has {computed['width']}"
        )
    m = HZ.shape[1] - gf2.rank(HZ)
    if m > DIAGONAL_MAX_GENERATORS:
        perrs.append(
            f"{where}: too large to check: ker(H_Z) has {m} generators (X checks plus logical qubits) and "
            f"the limit is {DIAGONAL_MAX_GENERATORS}"
        )
        return perrs, []
    basis = _diagonal_logicals(HX, HZ, LX, red_x, kernels)
    if basis is None:
        return [*perrs, f"{where}: the X checks and logicals.X do not generate ker(H_Z)"], []
    stab, L = basis
    phase = _PhaseLayer(net)
    G = np.concatenate([HX[stab], L])
    bad = []
    for i, row in enumerate(stab):
        single, pairs, triples = phase.coefficients(G[i], G[i + 1 :])
        if single or pairs.any() or triples.any():
            bad.append(int(row))
            if len(bad) == 4:
                break
    if bad:
        perrs.append(
            f"{where}: the phase of the layer changes under X checks {bad} (a coefficient c_J with that check "
            "in J is not 0 mod 8), so the layer leaves the code space"
        )
        return perrs, []
    counts = dict.fromkeys(("T", "S", "Z", "CS", "CZ", "CCZ"), 0)
    for i in range(len(L)):
        single, pairs, triples = phase.coefficients(L[i], L[i + 1 :])
        if single:
            counts["T" if single % 2 else "S" if single % 4 else "Z"] += 1
        counts["CS"] += int(np.count_nonzero(pairs % 4))
        counts["CZ"] += int(np.count_nonzero(pairs == 4))
        counts["CCZ"] += int(np.triu(triples, 1).sum())
    level = 3 if counts["T"] or counts["CS"] or counts["CCZ"] else 2 if counts["S"] or counts["CZ"] else 1
    computed["level"] = level
    computed["logical_counts"] = counts
    computed["counts_basis"] = "declared" if LX is not None else "verifier"
    if level == 1:
        return perrs, [f"{where} acts as a logical Pauli or the identity: not a logical gate modulo Paulis"]
    if level != g["level"]:
        kind = "non-Clifford" if level == 3 else "Clifford"
        return perrs, [f"{where}: claimed level {g['level']}, but the logical action is {kind} (level {level})"]
    return perrs, []


def _corrected_phase_errors(idx, match, pinv, p, HX, HZ, count, correction):
    """Return the phase errors of a `match` claim with a Pauli correction.

    `count` is the layer's own power of i on each check row of the side it
    does not fix; the other side starts at 0. The correction X^u Z^v adds 2
    per anticommutation with the row's image under the layer, on both sides
    (module docstring).
    """
    u, v = correction
    errs = []
    for side, H in (("X", HX), ("Z", HZ)):
        moved = side == ("X" if match[0] == "S" else "Z")
        X, Z = np.zeros((2, len(H), 1, len(p)), dtype=np.int8)
        (X if side == "X" else Z)[:, 0] = H
        IX, IZ = _image("match", pinv, p, X, Z, 1, match)
        power = (count if moved else 0) + 2 * (IX[:, 0].astype(np.int64) @ v + IZ[:, 0].astype(np.int64) @ u)
        bad = [int(i) for i in np.flatnonzero(power % 4)]
        if bad:
            errs.append(
                f"gates[{idx}] (match, {match[0]}): with its pauli_correction the layer sends {side} checks "
                f"{bad[:4]} to a stabilizer times i^k, k not 0 mod 4, and leaves the code space (k = "
                f"{'|check & support| + 2 (matched pairs inside the check) + ' if moved else ''}"
                f"2 (anticommutations of the correction with the check's image))"
            )
    return errs


def _nontrivial(gate, pinv, p, blocks, match, in_group, kernels, n):
    """Test whether the gate moves some logical operator modulo stabilizers.

    This is the basis-free test that the gate is a logical gate and not a
    code automorphism: True iff some logical operator is sent outside its own
    coset of the stabilizer group. `kernels` is (ker(H_Z), ker(H_X)), the
    X-type and Z-type operators commuting with every check; each is placed
    on every block in turn. Rows are tested in chunks so a gate that moves
    an early generator, the usual case, costs one small reduction.
    """
    KX, KZ = kernels
    for K, side in ((KX, "X"), (KZ, "Z")):
        for b in range(blocks):
            for lo in range(0, len(K), 64):
                rows = K[lo : lo + 64]
                X = np.zeros((len(rows), blocks, n), dtype=np.int8)
                Z = np.zeros((len(rows), blocks, n), dtype=np.int8)
                (X if side == "X" else Z)[:, b] = rows
                IX, IZ = _image(gate, pinv, p, X, Z, blocks, match)
                if not in_group((IX ^ X).astype(np.int8), (IZ ^ Z).astype(np.int8)):
                    return True
    return False


def _gate_errors(g, idx, n, k, HX, HZ, LX, LZ, red_x, red_z, kernels=None):
    """([preservation errors], [action errors], computed) for one claim.

    `kernels` is a zero-argument callable returning (ker(H_Z), ker(H_X)),
    used only by a basis-free claim (no `logical_action`).
    """
    gate = g["gate"]
    blocks = 2 if gate == "CX" else 1
    computed = {"gate": gate, "blocks": blocks, "name": g.get("name"), "verified": False, "action": {}}
    p = g.get("permutation")
    match = None
    signed = None
    correction = None
    if gate != "match" and "pauli_correction" in g:
        return [f"gates[{idx}] ({gate}) does not take a pauli_correction; only match does"], [], computed
    if gate == "diagonal":
        derrs, net = _diagonal_errors(g, idx, n)
        if derrs:
            return derrs, [], computed
        # no action is claimed or stored, as for a basis-free claim
        computed["basis_free"] = True
        perrs, aerrs = _diagonal_check(g, idx, net, HX, HZ, LX, red_x, kernels, computed)
        computed["verified"] = not perrs and not aerrs
        return perrs, aerrs, computed
    if gate == "signed_s":
        serrs, signed = _signed_errors(g, idx, n)
        if serrs:
            return serrs, [], computed
        computed["support_a_size"] = int(signed[0].sum())
        computed["support_b_size"] = int(signed[1].sum())
        if p is not None:
            return (
                [f"gates[{idx}] (signed_s) does not take a permutation; file the permutation as its own gate"],
                [],
                computed,
            )
        # _image reads the union indicator where `match` reads its triple
        match = (signed[0] | signed[1]).astype(np.int8)
    if gate == "match":
        merrs, match = _match_errors(g, idx, n)
        if merrs:
            return merrs, [], computed
        computed["clifford"] = match[0]
        computed["support_size"] = int(match[1].sum())
        computed["pairs"] = int(match[2].sum() // 2)
        if "pauli_correction" in g:
            cerrs, correction = _correction_errors(g, idx, n)
            if cerrs:
                return cerrs, [], computed
            computed["pauli_correction"] = {"X": int(correction[0].sum()), "Z": int(correction[1].sum())}
        if p is not None:
            return (
                [f"gates[{idx}] (match) does not take a permutation; file the permutation as its own gate"],
                [],
                computed,
            )
    if p is None:
        p = list(range(n))
    if sorted(p) != list(range(n)):
        return ([f"gates[{idx}].permutation is not a permutation of 0..{n - 1}"], [], computed)
    p = np.asarray(p, dtype=np.int64)
    pinv = np.empty_like(p)
    pinv[p] = np.arange(n)
    computed["permutation_trivial"] = bool(np.array_equal(p, np.arange(n)))

    def in_group(X, Z):
        """Do the operators (X, Z), shape (m, blocks, n), all lie in the
        stabilizer group of `blocks` copies of the code?
        """
        return all(red_x.contains_rows(X[:, b]) and red_z.contains_rows(Z[:, b]) for b in range(blocks))

    def zeros(m):
        return np.zeros((m, blocks, n), dtype=np.int8)

    # preservation: images of the X- and Z-check rows on every block
    perrs = []
    for b in range(blocks):
        SX, SZ = zeros(len(HX)), zeros(len(HX))
        SX[:, b] = HX
        if not in_group(*_image(gate, pinv, p, SX, SZ, blocks, match)):
            perrs.append(
                f"gates[{idx}] ({gate}) maps an X check"
                f"{' of block ' + str(b) if blocks > 1 else ''} "
                f"outside the stabilizer group"
            )
        SX, SZ = zeros(len(HZ)), zeros(len(HZ))
        SZ[:, b] = HZ
        if not in_group(*_image(gate, pinv, p, SX, SZ, blocks, match)):
            perrs.append(
                f"gates[{idx}] ({gate}) maps a Z check"
                f"{' of block ' + str(b) if blocks > 1 else ''} "
                f"outside the stabilizer group"
            )
    if gate == "S":
        odd = [int(i) for i in np.flatnonzero(HX.sum(axis=1) % 4)]
        if odd:
            perrs.append(
                f"gates[{idx}] (S): X checks {odd[:4]} have weight "
                f"not 0 mod 4, so S on every qubit sends them to "
                f"minus a stabilizer (phase the GF(2) image cannot "
                f"see)"
            )
    if gate == "match":
        clifford, ind, P = match
        rows, side = (HX, "X") if clifford == "S" else (HZ, "Z")
        # phase of the image of each check row on the side the layer does
        # not fix: i^{|a & support|} from the single-qubit gates, (-1) per
        # matched pair inside the row from the entangler (module docstring)
        inside = ((rows @ P) * rows).sum(axis=1) // 2
        count = (rows & ind).sum(axis=1) + 2 * inside
        if correction is not None:
            perrs += _corrected_phase_errors(idx, match, pinv, p, HX, HZ, count, correction)
        bad = [int(i) for i in np.flatnonzero(count % 4)] if correction is None else []
        if bad:
            perrs.append(
                f"gates[{idx}] (match, {clifford}): {side} checks "
                f"{bad[:4]} pick up a phase of i^k with k = "
                f"|check & support| + 2 (matched pairs inside the "
                f"check) not 0 mod 4, so the layer sends them to a "
                f"stabilizer times -1 or +-i and leaves the code "
                f"space (phase the GF(2) image cannot see)"
            )

    if gate == "signed_s":
        ind_a, ind_b = signed
        # phases the GF(2) image cannot see (module docstring): an X check a
        # picks up i^{|a & B| - |a & A|}, a Z check b picks up
        # (-1)^{|b & (A|B)|} from the X factors
        diff = (HX & ind_b).sum(axis=1).astype(np.int64) - (HX & ind_a).sum(axis=1).astype(np.int64)
        bad = [int(i) for i in np.flatnonzero(diff % 4)]
        if bad:
            perrs.append(
                f"gates[{idx}] (signed_s): X checks {bad[:4]} are not balanced across the "
                f"sublattices: |check & support_b| - |check & support_a| is not 0 mod 4, so "
                f"the layer sends them to a stabilizer times -1 or +-i and leaves the code "
                f"space (phase the GF(2) image cannot see)"
            )
        odd = [int(i) for i in np.flatnonzero((HZ & (ind_a | ind_b)).sum(axis=1) % 2)]
        if odd:
            perrs.append(
                f"gates[{idx}] (signed_s): Z checks {odd[:4]} overlap support_a | support_b "
                f"on an odd number of qubits, so the X factors send them to minus a "
                f"stabilizer (phase the GF(2) image cannot see)"
            )

    # basis-free claim: no declared action, so check only that the gate is
    # a logical gate (moves some logical operator modulo stabilizers)
    if "logical_action" not in g:
        computed["basis_free"] = True
        aerrs = []
        if not _nontrivial(gate, pinv, p, blocks, match, in_group, kernels(), n):
            aerrs.append(
                f"gates[{idx}] ({gate}) acts trivially on every logical operator: "
                "a code automorphism, not a logical gate"
            )
        computed["verified"] = not perrs and not aerrs
        return perrs, aerrs, computed

    # action: image of each logical generator against the claim
    labels = _generator_labels(k, blocks)
    claim = g["logical_action"]
    aerrs = []
    unknown = [lab for lab in claim if _parse_label(lab, k, blocks) is None]
    if unknown:
        aerrs.append(
            f"gates[{idx}].logical_action names generators "
            f"{unknown[:4]} this code does not have (k={k}, "
            f"{'primed labels need a CX' if blocks == 1 else ''})"
        )
    for lab, prod in claim.items():
        bad = [t for t in prod if _parse_label(t, k, blocks) is None]
        if bad:
            aerrs.append(f"gates[{idx}].logical_action[{lab}] names unknown generators {bad[:4]}")
        if len(set(prod)) != len(prod):
            aerrs.append(f"gates[{idx}].logical_action[{lab}] repeats a generator; list each factor once")
    if aerrs:
        return perrs, aerrs, computed

    def vec(lab):
        pauli, i, b = _parse_label(lab, k, blocks)
        X, Z = zeros(1), zeros(1)
        (X if pauli == "X" else Z)[0, b] = (LX if pauli == "X" else LZ)[i]
        return X, Z

    action = {}
    wrong = []
    for lab in labels:
        prod = list(claim.get(lab, [lab]))
        X, Z = vec(lab)
        IX, IZ = _image(gate, pinv, p, X, Z, blocks, match)
        for t in prod:
            TX, TZ = vec(t)
            IX ^= TX
            IZ ^= TZ
        if not in_group(IX, IZ):
            wrong.append(lab)
        action[lab] = sorted(prod, key=lambda t: (t.endswith("'"), t[0], int(t.rstrip("'")[1:])))
    if wrong:
        aerrs.append(
            f"gates[{idx}] ({gate}) does not induce the claimed "
            f"action on {wrong[:4]}: image differs from the claim "
            f"by more than a stabilizer"
        )
    elif all(action[lab] == [lab] for lab in labels):
        aerrs.append(
            f"gates[{idx}] ({gate}) acts trivially on every logical operator: a code automorphism, not a logical gate"
        )
    computed["action"] = action
    computed["verified"] = not perrs and not aerrs
    return perrs, aerrs, computed


def gate_block(doc):
    """Return (block, source) for the entry's gate claims.

    The source is the schema-0.8 top-level `transversal_gates` block when
    present, else the legacy in-circuit `circuit` block (or {} when neither
    carries one).
    """
    tg = doc.get("transversal_gates")
    if isinstance(tg, dict):
        return tg, "transversal_gates"
    c = doc.get("circuit")
    return (c if isinstance(c, dict) else {}), "circuit"


def verify_gates(doc, HX, HZ):
    """Check every claim in the entry's gate block against the check matrices.

    The gate block is `transversal_gates` when present, else `circuit`.
    Returns (checks, computed): `checks` is a list of (label, ok, detail) in
    the verifier's record() shape, `computed` the per-gate dicts for the
    report's computed block (gate, blocks, name, permutation_trivial, action,
    verified). Returns ([], None) when the submission declares no gates.
    """
    cb, source = gate_block(doc)
    circ = doc.get("circuit") if isinstance(doc.get("circuit"), dict) else {}
    if source == "transversal_gates" and ("gates" in circ or "logicals" in circ):
        return [
            (
                "transversal_gates_conflict",
                False,
                "transversal_gates and circuit.gates/circuit.logicals cannot both be declared",
            )
        ], None
    gates = cb.get("gates")
    if not gates:
        return [], None
    n, k = doc["n"], doc["k"]
    red_x, red_z = _Reducer(HX), _Reducer(HZ)
    checks = []
    computed = []
    logicals = cb.get("logicals")
    explicit = [i for i, g in enumerate(gates) if isinstance(g, dict) and "logical_action" in g]
    LX = LZ = None
    if logicals is None and explicit:
        checks.append(
            (
                "transversal_logicals_valid",
                False,
                f"{source}.gates[{explicit[0]}] declares a logical_action, which needs {source}.logicals, "
                "the symplectic logical basis the action is written in (or omit logical_action for a "
                "basis-free claim)",
            )
        )
        return checks, computed
    if logicals is not None:
        berrs, LX, LZ = _basis_errors(logicals, n, k, HX, HZ)
        checks.append(
            (
                "transversal_logicals_valid",
                not berrs,
                "; ".join(berrs[:4]) or f"k={k} X and Z logical representatives with identity pairing over GF(2)",
            )
        )
        if berrs:
            return checks, computed

    cache = {}

    def kernels():
        if "k" not in cache:
            cache["k"] = (gf2.kernel_basis(HZ), gf2.kernel_basis(HX))
        return cache["k"]

    diagonal = [i for i, g in enumerate(gates) if isinstance(g, dict) and g.get("gate") == "diagonal"]
    if len(diagonal) > DIAGONAL_MAX_CLAIMS:
        checks.append(
            (
                "diagonal_claims_within_limit",
                False,
                f"{source}.gates has {len(diagonal)} diagonal claims; the limit is {DIAGONAL_MAX_CLAIMS}",
            )
        )
        return checks, computed

    diagonal_layers = {}  # diagonal layer modulo Paulis -> first claim with it
    layers = {}  # bare match layer -> (first claim with it, whether any so far is corrected)
    for idx, g in enumerate(gates):
        perrs, aerrs, comp = _gate_errors(g, idx, n, k, HX, HZ, LX, LZ, red_x, red_z, kernels)
        computed.append(comp)
        if comp["gate"] == "match" and "support_size" in comp:
            key = _layer_key(g)
            first, corrected = layers.get(key, (idx, False))
            corrected = corrected or "pauli_correction" in g
            layers[key] = (first, corrected)
            if first != idx and corrected:
                aerrs.append(
                    f"gates[{idx}] (match) has the same layer as gates[{first}] up to a Pauli correction: "
                    "the same logical gate modulo Paulis, so it is claimed once"
                )
                comp["verified"] = False
        if comp["gate"] == "diagonal" and "width" in comp:
            first = diagonal_layers.setdefault(_diagonal_key(_diagonal_errors(g, idx, n)[1]), idx)
            if first != idx:
                aerrs.append(
                    f"gates[{idx}] (diagonal) has the same layer as gates[{first}] up to Z gates: "
                    "the same logical gate modulo Paulis, so it is claimed once"
                )
                comp["verified"] = False
        what = comp["gate"]
        if comp["gate"] == "diagonal" and "width" in comp:
            what = (
                f"diagonal layer of {comp['layer_size']} gates on {comp['layer_qubits']} qubits, width "
                f"{comp['width']}, gates {'' if comp['disjoint'] else 'not '}on disjoint qubits"
            )
        if comp["gate"] == "match" and "clifford" in comp:
            what = (
                f"{comp['clifford']} on {comp['support_size']} qubits "
                f"with {'CZ' if comp['clifford'] == 'S' else 'CZ#'} on "
                f"{comp['pairs']} pairs"
            )
            if "pauli_correction" in comp:
                size = comp["pauli_correction"]
                what += f", then a Pauli correction (X on {size['X']} qubits, Z on {size['Z']} qubits)"
        if comp["gate"] == "signed_s" and "support_a_size" in comp:
            what = f"XS on {comp['support_a_size']} qubits and XS^dagger on {comp['support_b_size']} qubits"
        if comp["blocks"] == 2:
            what += " between two blocks"
        if not comp.get("permutation_trivial", True):
            what += " with a qubit permutation"
        checks.append(
            (
                f"gate_{idx}_preserves_stabilizers",
                not perrs,
                "; ".join(perrs[:4]) or f"{what}: every stabilizer generator maps into the stabilizer group",
            )
        )
        if comp["gate"] == "diagonal":
            counts = comp.get("logical_counts") or {}
            ok_detail = "not evaluated: the layer was refused before its logical action was computed"
            if counts:
                ok_detail = (
                    f"the logical action is at level {comp.get('level')} of the Clifford hierarchy; its nonzero "
                    f"coefficients by type, in the {comp.get('counts_basis')} logical basis: "
                    + ", ".join(f"{c} {name}" for name, c in counts.items() if c)
                )
        elif comp.get("basis_free"):
            ok_detail = (
                "basis-free claim: the gate moves a logical operator modulo stabilizers, so it is a "
                "logical gate, not a code automorphism (no logical basis declared, so no action is recorded)"
            )
        else:
            ok_detail = "induced action on the logical generators matches the claim modulo stabilizers: " + ", ".join(
                f"{a} -> {' '.join(b)}" for a, b in comp["action"].items() if b != [a]
            )
        checks.append(
            (
                f"gate_{idx}_logical_action",
                not aerrs,
                "; ".join(aerrs[:4]) or ok_detail,
            )
        )
    return checks, computed
