#!/usr/bin/env python3
"""The logical gate set an entry's verified transversal-gate claims generate (issue #12029).

Read-only prototype for goal 5 of #11597. For each entry with gate claims
(top-level ``transversal_gates``, else legacy ``circuit.gates``, the same
choice ``verify/transversal_gates.gate_block`` makes), every single-block claim
is turned into its symplectic matrix over GF(2) on the k logical qubits, and
the group those matrices generate is described:

* **Generators.** For each claim, the 2k x 2k matrix M with row r the image of
  logical generator r (X0..X(k-1), then Z0..Z(k-1)), row-vector convention
  (v -> v M). The image is recomputed from the check matrices with the
  verifier's own ``_image`` and read off in one logical basis for every
  entry: the Gram-canonical basis ``research/gate_backfill._new_logicals``
  computes (``basis``). Basis-free claims (no ``logical_action``) get a matrix
  this way too. A claim that carries ``logical_action`` is also recomputed in
  the entry's stored basis and compared with the action parsed from it
  (``claim_matches``).
* **Signs and phases are ignored.** The group is the image in Sp(2k, 2), the
  logical Clifford group modulo Paulis and phases: ``S`` and ``S^dagger`` are
  one generator, ``signed_s`` acts as ``S`` on ``support_a | support_b``.
* **Diagonal layers** (``diagonal``, issue #19939) may be non-Clifford, and
  then have no symplectic matrix. They are listed under ``not_included`` and
  take no part in the group, which is then the group of the other claims.
* **Basis-invariant facts** per generator: ``kind`` (``css``: X-type logicals
  to X-type and Z to Z; ``hadamard``: X to Z and Z to X; ``z-phase``: Z
  fixed as a subspace, X picks up Z; ``x-phase``, its mirror; ``mixed``),
  ``moved_rank`` = rank(M + I), how many logical dimensions the gate moves
  (1 for a single-qubit S, k for S on every logical), and the order of M. Per
  group: the order, and ``min_moved_rank`` over its non-identity elements when
  the group is small enough to enumerate. A minimum of 1 means the group holds
  a symplectic transvection, a gate on one logical qubit alone in some basis.
* **Basis-dependent facts** (in the Gram-canonical basis): which logical
  qubits a generator touches, whether it is a logical-qubit permutation times
  one single-qubit Clifford on every logical (``global_clifford``), and per
  logical qubit whether the group contains every single-qubit Clifford on it
  alone (``full_clifford_logicals``) or any nontrivial one
  (``addressable_logicals``).
* **Group order, exactly and cheaply** (``group.mode``). ``blocks``: the
  logical qubits are split into the finest partition every generator maps
  block to block (a qubit permutation with single-qubit Cliffords gives
  singletons; a CZ between a hyperbolic pair gives a pair); the group acts
  faithfully on the nonzero Paulis of each block, 2^(2b) - 1 points for a
  block of b qubits, and a Schreier-Sims base and strong generating set gives
  the order and membership without enumerating anything. ``css-classes``: a
  group of only ``css`` generators acts on the 2^k - 1 nonzero X-type logical
  classes (k <= ``--max-css-k``). ``cyclic``: one generator, whose order
  divides lcm(2, order of its qubit permutation). ``enumerated``: a closure of
  at most ``ENUM_CAP`` elements. Otherwise ``not-computed``.
* **Block-to-block CX** is derived, not stored (#11597): transversal CX with
  the identity qubit pairing sends X_i to X_i X'_i and Z'_i to Z_i Z'_i in any
  logical basis, since block 1 carries the same supports. A stored ``CX`` claim
  is reported by its pattern A (X_i -> X_i prod_j X'_j^{A_ij}): ``identity``
  is the derived gate, ``permutation`` a CX with logical routing.

    python research/audits/gate_set.py --slugs 7-1-3 4-2-2
    python research/audits/gate_set.py --all --json gate_set.json
"""

import argparse
import json
import math
import os
import subprocess
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(_HERE))
for _p in ("verify", "research"):
    if os.path.join(ROOT, _p) not in sys.path:
        sys.path.insert(0, os.path.join(ROOT, _p))

import gate_backfill as gb  # noqa: E402
import gf2  # noqa: E402
import transversal_gates as tg  # noqa: E402

MAX_BLOCK = 6  # largest partition block acted on directly: 2^12 - 1 = 4095 points
MAX_POINTS = 50000
MAX_CSS_K = 12  # 4095 nonzero X-type classes
ENUM_CAP = 4096  # largest group enumerated element by element
ENUM_BYTES = 10**8  # and only while cap x (2k)^2 bytes stays below this
LIST_K = 64  # list per-qubit results only up to this k; counts always

# The six elements of Sp(2, 2) as maps of the nonzero Paulis (X, Z, Y),
# named by the Clifford that induces them modulo phases.
_PAULI = {(1, 0): "X", (0, 1): "Z", (1, 1): "Y"}
_LOCAL_NAMES = {
    ("X", "Z"): "I",
    ("Z", "X"): "H",
    ("Y", "Z"): "S",
    ("X", "Y"): "HSH",
    ("Z", "Y"): "X->Z->Y",
    ("Y", "X"): "X->Y->Z",
}


# ---------------------------------------------------------------- linear algebra


def _mul(a, b):
    return (a.astype(np.int64) @ b.astype(np.int64) % 2).astype(np.int8)


def _rank(M):
    return int(gf2.rank(M)) if M.size else 0


def _sp_order(k):
    """|Sp(2k, 2)| = 2^(k^2) prod_{i=1..k} (2^(2i) - 1)."""
    out = 2 ** (k * k)
    for i in range(1, k + 1):
        out *= 2 ** (2 * i) - 1
    return out


def kind(M, k):
    """``css``, ``hadamard``, ``z-phase``, ``x-phase`` or ``mixed`` from the four k x k blocks of M.

    ``z-phase`` fixes the Z-type logical subspace and adds Z parts to X-type
    logicals (S-like); ``x-phase`` is its Hadamard mirror (SHS-like). All five
    are invariant under a change of CSS logical basis, which preserves the
    X-type and Z-type logical subspaces.
    """
    xz, zx = M[:k, k:].any(), M[k:, :k].any()
    xx, zz = M[:k, :k].any(), M[k:, k:].any()
    if not xz and not zx:
        return "css"
    if not xx and not zz:
        return "hadamard"
    if not zx and xx and zz:
        return "z-phase"
    if not xz and xx and zz:
        return "x-phase"
    return "mixed"


# ---------------------------------------------------------------- permutation groups


class PermGroup:
    """Deterministic Schreier-Sims base and strong generating set.

    A permutation is an int array g with g[x] the image of x; "a then b" is
    b[a]. Transversals are kept as Schreier trees (point -> (parent,
    generator)), so memory stays O(orbit) per level and not O(orbit x points).
    """

    def __init__(self, gens, npts):
        self.n = npts
        self.ident = np.arange(npts)
        self.base, self.S, self.tree = [], [], []
        gens = [np.asarray(g) for g in gens if not np.array_equal(g, self.ident)]
        for g in gens:
            if all(g[b] == b for b in self.base):
                self.base.append(int(np.flatnonzero(g != self.ident)[0]))
        self.S = [[g for g in gens if all(g[b] == b for b in self.base[:i])] for i in range(len(self.base))]
        self.tree = [self._orbit(i) for i in range(len(self.base))]
        self._build()

    def _orbit(self, i):
        b = self.base[i]
        tree = {b: None}
        frontier = [b]
        while frontier:
            nxt = []
            for x in frontier:
                for gi, s in enumerate(self.S[i]):
                    y = int(s[x])
                    if y not in tree:
                        tree[y] = (x, gi)
                        nxt.append(y)
            frontier = nxt
        return tree

    def _rep(self, i, x):
        """Return the coset representative u_x of level i, which maps base[i] to x."""
        path = []
        while self.tree[i][x] is not None:
            x, gi = self.tree[i][x]
            path.append(gi)
        u = self.ident
        for gi in reversed(path):
            u = self.S[i][gi][u]
        return u

    def _sift(self, h, start):
        for j in range(start, len(self.base)):
            x = int(h[self.base[j]])
            if x not in self.tree[j]:
                return h, j
            h = np.argsort(self._rep(j, x))[h]
        return h, len(self.base)

    def _build(self):
        i = len(self.base) - 1
        while i >= 0:
            restart = False
            for x in list(self.tree[i]):
                ux = self._rep(i, x)
                for s in self.S[i]:
                    y = int(s[x])
                    h = np.argsort(self._rep(i, y))[s[ux]]
                    h, j = self._sift(h, i + 1)
                    if np.array_equal(h, self.ident):
                        continue
                    if j == len(self.base):
                        self.base.append(int(np.flatnonzero(h != self.ident)[0]))
                        self.S.append([])
                        self.tree.append({})
                    for level in range(i + 1, j + 1):
                        self.S[level].append(h)
                        self.tree[level] = self._orbit(level)
                    i = j
                    restart = True
                    break
                if restart:
                    break
            if not restart:
                i -= 1

    def order(self):
        return math.prod(len(t) for t in self.tree)

    def contains(self, g):
        h, j = self._sift(np.asarray(g), 0)
        return j == len(self.base) and np.array_equal(h, self.ident)

    def orbits(self, gens):
        """Orbit sizes of the generators on all points."""
        seen, sizes = set(), []
        for p in range(self.n):
            if p in seen:
                continue
            orb, frontier = {p}, [p]
            while frontier:
                frontier = [int(g[x]) for x in frontier for g in gens if int(g[x]) not in orb]
                orb.update(frontier)
            seen |= orb
            sizes.append(len(orb))
        return sorted(sizes, reverse=True)


# ---------------------------------------------------------------- generator matrices


def _support_rows(rows, n):
    return tg._supports_to_matrix(rows, n)


def _bits_to_rows(vals, n):
    M = np.zeros((len(vals), n), dtype=np.int8)
    for r, v in enumerate(vals):
        for q in range(n):
            if (v >> q) & 1:
                M[r, q] = 1
    return M


def basis(doc, block):
    """(LX, LZ, source): the stored logical basis when present, else a computed one."""
    n = doc["n"]
    if isinstance(block.get("logicals"), dict):
        return _support_rows(block["logicals"]["X"], n), _support_rows(block["logicals"]["Z"], n), "stored"
    lx, lz = gb._new_logicals(doc)
    return _bits_to_rows(lx, n), _bits_to_rows(lz, n), "computed"


def _setup(g, idx, n):
    """(permutation, inverse, match-argument) for _image, as the verifier builds them."""
    gate = g["gate"]
    match = None
    if gate == "match":
        errs, match = tg._match_errors(g, idx, n)
        if errs:
            raise ValueError("; ".join(errs))
    elif gate == "signed_s":
        errs, signed = tg._signed_errors(g, idx, n)
        if errs:
            raise ValueError("; ".join(errs))
        match = (signed[0] | signed[1]).astype(np.int8)
    p = g.get("permutation")
    p = np.arange(n) if p is None else np.asarray(p, dtype=np.int64)
    pinv = np.empty_like(p)
    pinv[p] = np.arange(n)
    return p, pinv, match


def generator_matrix(g, idx, n, k, LX, LZ, red_x, red_z):
    """Return (M, residual_ok) for a single-block claim.

    residual_ok says every image lies in the logical span modulo the
    stabilizers, as it does for any verified claim.
    """
    p, pinv, match = _setup(g, idx, n)
    X = np.zeros((2 * k, 1, n), dtype=np.int8)
    Z = np.zeros((2 * k, 1, n), dtype=np.int8)
    X[:k, 0] = LX
    Z[k:, 0] = LZ
    IX, IZ = tg._image(g["gate"], pinv, p, X, Z, 1, match)
    IX, IZ = IX[:, 0], IZ[:, 0]
    cx, cz = _mul(IX, LZ.T), _mul(IZ, LX.T)
    ok = red_x.contains_rows(IX ^ _mul(cx, LX)) and red_z.contains_rows(IZ ^ _mul(cz, LZ))
    return np.concatenate([cx, cz], axis=1), ok


def cx_pattern(g, idx, n, k, LX, LZ, red_x):
    """Return (A, residual_ok), where X_i on block 0 goes to X_i prod_j X'_j^{A_ij}."""
    p, pinv, _ = _setup(g, idx, n)
    target = LX[:, pinv]
    A = _mul(target, LZ.T)
    return A, red_x.contains_rows(target ^ _mul(A, LX))


def _claim_matrix(action, k):
    M = np.eye(2 * k, dtype=np.int8)
    pos = {f"X{i}": i for i in range(k)} | {f"Z{i}": k + i for i in range(k)}
    for lab, prod in action.items():
        r = pos[lab]
        M[r] = 0
        for t in prod:
            M[r, pos[t]] ^= 1
    return M


def _claim_cx_pattern(action, k):
    A = np.eye(k, dtype=np.int8)
    for i in range(k):
        prod = action.get(f"X{i}")
        if prod is None:
            continue
        A[i] = 0
        for t in prod:
            if t.startswith("X") and t.endswith("'"):
                A[i, int(t[1:-1])] ^= 1
    return A


# ---------------------------------------------------------------- structure


def _qubits_touched(M, k):
    """For each logical qubit i, the qubits its images X_i, Z_i involve."""
    rows = M[:k] | M[k:]
    cols = rows[:, :k] | rows[:, k:]
    return [set(np.flatnonzero(cols[i]).tolist()) for i in range(k)]


def _local_form(M, k):
    """(sigma, [2x2 names]) when M is a logical-qubit permutation times single-qubit Cliffords."""
    touched = _qubits_touched(M, k)
    if any(len(t) != 1 for t in touched):
        return None
    sigma = [next(iter(t)) for t in touched]
    if sorted(sigma) != list(range(k)):
        return None
    names = []
    for i, j in enumerate(sigma):
        ix = _PAULI[(int(M[i, j]), int(M[i, k + j]))]
        iz = _PAULI[(int(M[k + i, j]), int(M[k + i, k + j]))]
        names.append(_LOCAL_NAMES[(ix, iz)])
    return sigma, names


def _cycle_type(sigma):
    seen, out = set(), []
    for s in range(len(sigma)):
        if s in seen:
            continue
        c, x = 0, s
        while x not in seen:
            seen.add(x)
            x = sigma[x]
            c += 1
        out.append(c)
    return sorted(out, reverse=True)


def partition(mats, k):
    """Finest partition of the logical qubits that every matrix maps block to block."""
    parent = list(range(k))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    adj = []
    for M in mats:
        fwd = _qubits_touched(M, k)
        back = [set() for _ in range(k)]
        for i, t in enumerate(fwd):
            for j in t:
                back[j].add(i)
        adj += [fwd, back]
    changed = True
    while changed:
        changed = False
        groups = {}
        for i in range(k):
            groups.setdefault(find(i), []).append(i)
        for nbr in adj:
            for members in groups.values():
                img = set().union(*(nbr[i] for i in members))
                roots = {find(j) for j in img}
                if len(roots) > 1:
                    r0 = roots.pop()
                    for r in roots:
                        parent[r] = r0
                    changed = True
    blocks = {}
    for i in range(k):
        blocks.setdefault(find(i), []).append(i)
    return sorted(blocks.values())


class _BlockAction:
    """Faithful action of block-monomial symplectic matrices on the nonzero Paulis of each block."""

    def __init__(self, blocks, k):
        self.k = k
        self.blocks = blocks
        self.offset = []
        self.coords = []  # the 2b coordinates of each block in the 2k-vector
        self.block_of = {}
        total = 0
        for bi, bl in enumerate(blocks):
            self.offset.append(total)
            self.coords.append(list(bl) + [k + q for q in bl])
            total += 2 ** (2 * len(bl)) - 1
            for q in bl:
                self.block_of[q] = bi
        self.npts = total

    def perm(self, M, only=None):
        """Return the point permutation of M, or None when M does not map blocks to blocks.

        With `only` (block indices), M is taken to fix every other block
        pointwise, which is how a single-qubit membership test stays O(block).
        """
        out = np.arange(self.npts, dtype=np.int64)
        for bi in range(len(self.coords)) if only is None else only:
            cols = self.coords[bi]
            m = len(cols)
            vals = np.arange(1, 2**m)
            V = ((vals[:, None] >> np.arange(m)) & 1).astype(np.int8)
            W = _mul(V, M[cols])
            hit = np.flatnonzero(W.any(axis=0))
            targets = {self.block_of[c % self.k] for c in hit}
            if len(targets) != 1:
                return None
            tj = targets.pop()
            tcols = self.coords[tj]
            outside = np.ones(2 * self.k, dtype=bool)
            outside[tcols] = False
            if len(tcols) != m or W[:, outside].any():
                return None
            img = (W[:, tcols].astype(np.int64) << np.arange(m)).sum(axis=1)
            out[self.offset[bi] + vals - 1] = self.offset[tj] + img - 1
        return out


def _css_perm(M, k):
    vals = np.arange(1, 2**k)
    V = ((vals[:, None] >> np.arange(k)) & 1).astype(np.int8)
    W = _mul(V, M[:k, :k])
    return (W.astype(np.int64) << np.arange(k)).sum(axis=1) - 1


def _local_on(i, name, k):
    """Return the 2k x 2k matrix of the single-qubit Clifford `name` on logical qubit i alone."""
    inv = {v: kk for kk, v in _PAULI.items()}
    ix, iz = next(key for key, v in _LOCAL_NAMES.items() if v == name)
    M = np.eye(2 * k, dtype=np.int8)
    M[i, i], M[i, k + i] = inv[ix]
    M[k + i, i], M[k + i, k + i] = inv[iz]
    return M


def _global(name, k):
    """Return the matrix of the single-qubit Clifford `name` on every logical qubit."""
    M = np.zeros((2 * k, 2 * k), dtype=np.int8)
    one = _local_on(0, name, 1)
    for i in range(k):
        M[np.ix_([i, k + i], [i, k + i])] = one
    return M


def group_structure(mats, k, max_block=MAX_BLOCK, max_points=MAX_POINTS, max_css_k=MAX_CSS_K):
    """Describe the group the matrices generate: order, block structure, per-qubit Clifford content."""
    out = {"sp2k_log2_order": round(math.log2(_sp_order(k)), 2) if k else 0.0}
    if not mats:
        out.update(mode="empty", order=1)
        return out, None
    blocks = partition(mats, k)
    sizes = sorted((len(b) for b in blocks), reverse=True)
    out["blocks"] = {"count": len(blocks), "largest": sizes[0], "sizes": sizes if k <= LIST_K else None}
    action = _BlockAction(blocks, k) if sizes[0] <= max_block else None
    if action is not None and action.npts <= max_points:
        perms = [action.perm(M) for M in mats]
        G = PermGroup(perms, action.npts)
        order = G.order()
        out.update(mode="blocks", points=action.npts)
        out["order"] = order if order < 2**53 else str(order)
        out["log2_order"] = round(math.log2(order), 2)
        out["is_full_clifford_group"] = order == _sp_order(k)
        full, addr = [], []
        for i in range(k):
            if len(blocks[action.block_of[i]]) > max_block:
                continue
            only = [action.block_of[i]]
            has = {nm: G.contains(action.perm(_local_on(i, nm, k), only)) for nm in ("H", "S", "HSH", "X->Z->Y")}
            if has["H"] and has["S"]:
                full.append(i)
            if any(has.values()):
                addr.append(i)
        out["full_clifford_logicals"] = len(full)
        out["addressable_logicals"] = len(addr)
        if k <= LIST_K:
            out["full_clifford_list"] = full
            out["addressable_list"] = addr
        out["global_H"] = bool(G.contains(action.perm(_global("H", k))))
        out["global_S"] = bool(G.contains(action.perm(_global("S", k))))
        # the action on the blocks themselves: which blocks the group can route to which
        bperm = []
        for M in mats:
            pp = action.perm(M)
            bperm.append(_block_perm(action, pp))
        BG = PermGroup(bperm, len(blocks))
        bo = BG.order()
        out["block_permutation_group"] = {
            "order": bo if bo < 2**53 else str(bo),
            "orbit_sizes": BG.orbits(bperm) if len(blocks) <= LIST_K else None,
            "orbits": len(BG.orbits(bperm)),
        }
        return out, G
    if all(kind(M, k) == "css" for M in mats) and k <= max_css_k:
        perms = [_css_perm(M, k) for M in mats]
        G = PermGroup(perms, 2**k - 1)
        order = G.order()
        out.update(mode="css-classes", points=2**k - 1, order=order, log2_order=round(math.log2(order), 2))
        return out, None
    out.update(mode="not-computed", order=None)
    return out, None


def _block_perm(action, pp):
    """Return the permutation of blocks induced by a point permutation."""
    starts = np.array(action.offset)
    res = []
    for bi in range(len(action.blocks)):
        tgt = int(pp[action.offset[bi]])
        res.append(int(np.searchsorted(starts, tgt, side="right") - 1))
    return np.array(res)


# ---------------------------------------------------------------- per entry


def gate_block(doc):
    return tg.gate_block(doc)


def _physical_order(g, n):
    p = g.get("permutation")
    if p is None:
        return 1
    return math.lcm(*_cycle_type(list(p))) if n else 1


def _power(M, e):
    out = np.eye(len(M), dtype=np.int8)
    while e:
        if e & 1:
            out = _mul(out, M)
        M = _mul(M, M)
        e >>= 1
    return out


def bounded_order(M, bound):
    """Return the order of M, given that M^bound = I, or None if it is not.

    Every claim's logical action has order dividing lcm(2, order of its
    qubit permutation): modulo Paulis H, S, a match layer and a signed_s
    layer are involutions and commute with the permutation's action.
    """
    eye = np.eye(len(M), dtype=np.int8)
    if not np.array_equal(_power(M, bound), eye):
        return None
    e = bound
    for q in range(2, bound + 1):
        while e % q == 0 and np.array_equal(_power(M, e // q), eye):
            e //= q
    return e


def enumerate_group(mats, k, cap=ENUM_CAP):
    """(order, min rank(M + I) over non-identity elements), or (None, None) past `cap` elements.

    Brute-force closure on the matrices, used only for small groups: the
    order then needs no block structure, and the minimum moved rank is
    basis-invariant. Rank 1 means the group holds a symplectic transvection,
    which in a suitable logical basis is a single-qubit S (or H, up to a
    local basis change) on one logical qubit and the identity on the rest.
    """
    eye = np.eye(2 * k, dtype=np.int8)
    seen = {eye.tobytes()}
    frontier, best = [eye], None
    while frontier:
        nxt = []
        for A in frontier:
            for M in mats:
                B = _mul(A, M)
                key = B.tobytes()
                if key in seen:
                    continue
                seen.add(key)
                if len(seen) > cap:
                    return None, None
                nxt.append(B)
                r = _rank((B ^ eye).astype(np.int8))
                best = r if best is None else min(best, r)
        frontier = nxt
    return len(seen), best


def _analysis_basis(doc, block):
    """Return the Gram-canonical computed basis (the stored one if that fails), the same for every entry."""
    try:
        lx, lz = gb._new_logicals(doc)
        return _bits_to_rows(lx, doc["n"]), _bits_to_rows(lz, doc["n"]), "gram-canonical"
    except ValueError:
        return basis(doc, block)


def analyse(doc, slug=None, max_block=MAX_BLOCK, max_css_k=MAX_CSS_K):
    """Return the gate-set record of one entry, or None when it carries no gate claims.

    Matrices are read in the Gram-canonical basis ``gate_backfill`` computes,
    the same for every entry; a claim with ``logical_action`` is also read in
    the entry's stored basis and compared with the action parsed from it.
    """
    block, source = gate_block(doc)
    gates = block.get("gates") or []
    if not gates:
        return None
    n, k = doc["n"], doc["k"]
    HX = _support_rows(doc["checks"]["X"], n)
    HZ = _support_rows(doc["checks"]["Z"], n)
    red_x, red_z = tg._Reducer(HX), tg._Reducer(HZ)
    LX, LZ, bsource = _analysis_basis(doc, block)
    stored = basis(doc, block) if isinstance(block.get("logicals"), dict) else None
    eye = np.eye(2 * k, dtype=np.int8)
    gens, mats, cxs, skipped = [], [], [], []
    for idx, g in enumerate(gates):
        rec = {"index": idx, "gate": g["gate"], "name": g.get("name"), "basis_free": "logical_action" not in g}
        if g["gate"] == "match":
            rec["clifford"] = g.get("clifford")
        if g["gate"] == "diagonal":
            skipped.append({**rec, "level": g["level"], "width": g["width"]})
            continue
        if g["gate"] == "CX":
            A, ok = cx_pattern(g, idx, n, k, LX, LZ, red_x)
            rec["residual_ok"] = bool(ok)
            perm_trivial = g.get("permutation") is None or list(g["permutation"]) == list(range(n))
            rec["qubit_permutation_trivial"] = perm_trivial
            if np.array_equal(A, np.eye(k, dtype=np.int8)):
                rec["pattern"] = "identity"
            elif all(r.sum() == 1 for r in A) and all(c.sum() == 1 for c in A.T):
                rec["pattern"] = "permutation"
                rec["routing_cycle_type"] = _cycle_type([int(np.flatnonzero(r)[0]) for r in A])
            else:
                rec["pattern"] = "general"
                rec["pattern_rank"] = _rank(A)
            if not rec["basis_free"] and stored is not None:
                As, _ = cx_pattern(g, idx, n, k, stored[0], stored[1], red_x)
                rec["claim_matches"] = bool(np.array_equal(_claim_cx_pattern(g["logical_action"], k), As))
            cxs.append(rec)
            continue
        M, ok = generator_matrix(g, idx, n, k, LX, LZ, red_x, red_z)
        rec["residual_ok"] = bool(ok)
        rec["kind"] = kind(M, k)
        rec["moved_rank"] = _rank((M ^ eye).astype(np.int8))
        touched = sorted(i for i in range(k) if (M[i] ^ eye[i]).any() or (M[k + i] ^ eye[k + i]).any())
        rec["logical_support_size"] = len(touched)
        if k <= LIST_K:
            rec["logical_support"] = touched
        loc = _local_form(M, k)
        rec["local"] = loc is not None
        if loc is not None:
            sigma, names = loc
            rec["logical_permutation_cycle_type"] = _cycle_type(sigma)
            rec["global_clifford"] = names[0] if len(set(names)) == 1 else None
        if not rec["basis_free"] and stored is not None:
            Ms, _ = generator_matrix(g, idx, n, k, stored[0], stored[1], red_x, red_z)
            rec["claim_matches"] = bool(np.array_equal(_claim_matrix(g["logical_action"], k), Ms))
        if 2 * k <= 512:
            rec["order"] = bounded_order(M, math.lcm(2, _physical_order(g, n)))
        gens.append(rec)
        mats.append(M)
    group, _ = group_structure(mats, k, max_block=max_block, max_css_k=max_css_k)
    if group.get("order") is None and len(gens) == 1 and gens[0].get("order"):
        group.update(mode="cyclic", order=gens[0]["order"], log2_order=round(math.log2(gens[0]["order"]), 2))
    order = group.get("order")
    small = mats and ENUM_CAP * (2 * k) ** 2 <= ENUM_BYTES
    if small and (order is None or (isinstance(order, int) and order <= ENUM_CAP)):
        e_order, minr = enumerate_group(mats, k)
        if order is None and e_order is not None:
            group.update(mode="enumerated", order=e_order, log2_order=round(math.log2(e_order), 2))
        if e_order is not None:
            group["min_moved_rank"] = minr
        elif order is None:
            group["order_exceeds"] = ENUM_CAP
    return {
        "slug": slug,
        "n": n,
        "k": k,
        "d": (doc.get("distance") or {}).get("d"),
        "source": source,
        "basis": bsource,
        "stored_basis": stored is not None,
        "generators": gens,
        "not_included": skipped,
        "group": group,
        "block_to_block": {
            "derived_cx": "CX on every logical pair (X_i -> X_i X'_i, Z'_i -> Z_i Z'_i) in any basis: "
            "transversal CX with the identity qubit pairing, a logical gate of every CSS code with k >= 1",
            "stored_cx": cxs,
        },
    }


def entries(root, slugs=None):
    """Yield (slug, doc) for every entry with gate claims, or for the named slugs."""
    names = sorted(f[:-5] for f in os.listdir(os.path.join(root, "codes")) if f.endswith(".json"))
    for slug in names if slugs is None else slugs:
        with open(os.path.join(root, "codes", f"{slug}.json"), encoding="utf-8") as f:
            doc = json.load(f)
        if doc.get("code_type", "CSS") != "CSS" or not (gate_block(doc)[0].get("gates")):
            continue
        yield slug, doc


def summarize(rows, root=ROOT):
    try:
        head = subprocess.run(
            ["git", "rev-parse", "--short=9", "HEAD"], cwd=root, capture_output=True, text=True, check=False
        ).stdout.strip()
    except OSError:
        head = ""
    gens = [g for r in rows for g in r["generators"]]
    computed = [r for r in rows if r["group"].get("order") is not None]
    return {
        "commit": head or None,
        "entries": len(rows),
        "legacy_circuit_source": sum(r["source"] == "circuit" for r in rows),
        "stored_basis": sum(r["stored_basis"] for r in rows),
        "single_block_generators": len(gens),
        "generators_by_kind": {
            kd: sum(g["kind"] == kd for g in gens) for kd in ("css", "hadamard", "z-phase", "x-phase", "mixed")
        },
        "local_generators": sum(g["local"] for g in gens),
        "residual_failures": sum(
            not g["residual_ok"] for r in rows for g in r["generators"] + r["block_to_block"]["stored_cx"]
        ),
        "claim_mismatches": sum(
            g.get("claim_matches") is False for r in rows for g in r["generators"] + r["block_to_block"]["stored_cx"]
        ),
        "group_mode": {
            m: sum(r["group"]["mode"] == m for r in rows)
            for m in ("blocks", "css-classes", "cyclic", "enumerated", "not-computed", "empty")
        },
        "order_computed": len(computed),
        "full_clifford_group": sum(bool(r["group"].get("is_full_clifford_group")) for r in rows),
        "with_full_clifford_on_some_logical": sum(bool(r["group"].get("full_clifford_logicals")) for r in rows),
        "with_full_clifford_on_every_logical": sum(
            r["group"].get("full_clifford_logicals") == r["k"] for r in rows if r["group"]["mode"] == "blocks"
        ),
        "with_an_addressable_logical": sum(bool(r["group"].get("addressable_logicals")) for r in rows),
        "k_ge_2_with_an_addressable_logical": sum(
            bool(r["group"].get("addressable_logicals")) for r in rows if r["k"] >= 2
        ),
        "min_moved_rank_known": sum(r["group"].get("min_moved_rank") is not None for r in rows),
        "k_ge_2_min_moved_rank": {
            str(m): sum(r["group"].get("min_moved_rank") == m for r in rows if r["k"] >= 2)
            for m in sorted(
                {r["group"]["min_moved_rank"] for r in rows if r["group"].get("min_moved_rank") is not None}
            )
        },
        "order_histogram": {
            str(o): sum(r["group"].get("order") == o for r in rows)
            for o in sorted({r["group"]["order"] for r in rows if isinstance(r["group"].get("order"), int)})
        },
        "global_H_and_S": sum(bool(r["group"].get("global_H") and r["group"].get("global_S")) for r in rows),
        "stored_cx": sum(len(r["block_to_block"]["stored_cx"]) for r in rows),
        "stored_cx_by_pattern": {
            p: sum(c["pattern"] == p for r in rows for c in r["block_to_block"]["stored_cx"])
            for p in ("identity", "permutation", "general")
        },
    }


def _fmt_order(g):
    if g.get("order") is None:
        return "-"
    o = g["order"]
    return str(o) if isinstance(o, int) and o < 10**6 else f"2^{g['log2_order']}"


_SHORT = {"permutation": "P", "H": "H", "S": "S", "signed_s": "sS"}


def _gen_label(x):
    name = "m" + (x.get("clifford") or "") if x["gate"] == "match" else _SHORT.get(x["gate"], x["gate"])
    return f"{name}/{x['moved_rank']}"


def table(rows):
    """One line per entry: generators as type/moved_rank, the group, and per-logical Clifford content."""
    head = (
        f"{'slug':<16} {'n':>4} {'k':>4} {'src':<3} {'generators (type/rank(M+I))':<28} {'mode':<12} "
        f"{'|G|':>9} {'minr':>4} {'1q-Cl':>5} {'addr':>4}  blocks"
    )
    lines = [head]
    for r in rows:
        g = r["group"]
        gens = " ".join(_gen_label(x) for x in r["generators"])
        gens += " CX" * len(r["block_to_block"]["stored_cx"])
        blocks = g.get("blocks") or {}
        lines.append(
            f"{r['slug']:<16} {r['n']:>4} {r['k']:>4} {'tg' if r['source'] == 'transversal_gates' else 'leg':<3} "
            f"{gens[:28]:<28} {g['mode']:<12} {_fmt_order(g):>9} {g.get('min_moved_rank', '-')!s:>4} "
            f"{g.get('full_clifford_logicals', '-')!s:>5} {g.get('addressable_logicals', '-')!s:>4}  "
            f"{blocks.get('count', '-')}x<={blocks.get('largest', '-')}"
        )
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sel = ap.add_mutually_exclusive_group(required=True)
    sel.add_argument("--all", action="store_true", help="every entry in codes/ that carries gate claims")
    sel.add_argument("--slugs", nargs="+", help="these entries")
    ap.add_argument("--json", default=None, help="write the summary and every row here")
    ap.add_argument(
        "--max-block", type=int, default=MAX_BLOCK, help=f"largest partition block acted on (default {MAX_BLOCK})"
    )
    ap.add_argument(
        "--max-css-k", type=int, default=MAX_CSS_K, help=f"largest k for the css-classes fallback (default {MAX_CSS_K})"
    )
    a = ap.parse_args(argv)
    rows = []
    for slug, doc in entries(ROOT, None if a.all else a.slugs):
        rows.append(analyse(doc, slug, max_block=a.max_block, max_css_k=a.max_css_k))
    s = summarize(rows)
    print(table(rows))
    print()
    print(
        f"gate sets at {s['commit']}: {s['entries']} entries with gate claims "
        f"({s['legacy_circuit_source']} legacy circuit.gates)"
    )
    print(
        f"  {s['single_block_generators']} single-block generators: {s['generators_by_kind']}, "
        f"{s['local_generators']} local in the Gram-canonical basis"
    )
    print(f"  group order computed on {s['order_computed']}; modes {s['group_mode']}")
    print(
        f"  full Clifford group: {s['full_clifford_group']}; full single-qubit Clifford on some logical: "
        f"{s['with_full_clifford_on_some_logical']}, on every logical: {s['with_full_clifford_on_every_logical']}; "
        f"an addressable logical: {s['with_an_addressable_logical']} "
        f"({s['k_ge_2_with_an_addressable_logical']} with k >= 2)"
    )
    print(
        f"  min rank(M + I) over the group known on {s['min_moved_rank_known']}; "
        f"k >= 2 entries with minimum 1: {s['k_ge_2_min_moved_rank'].get('1', 0)}, "
        f"2: {s['k_ge_2_min_moved_rank'].get('2', 0)}, "
        f"3 or more: {sum(v for m, v in s['k_ge_2_min_moved_rank'].items() if int(m) >= 3)}"
    )
    print(f"  group orders: {s['order_histogram']}")
    print(f"  stored CX claims {s['stored_cx']} by pattern {s['stored_cx_by_pattern']} (derived CX: every entry)")
    print(f"  residual failures {s['residual_failures']}, claim mismatches {s['claim_mismatches']}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"summary": s, "rows": rows}, f, indent=1)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
