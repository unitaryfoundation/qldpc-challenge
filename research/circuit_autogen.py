"""
Memory-circuit generation for `qldpc submit` (issue #1848): the circuit tier
(RFC 0001, issue #505) as a default of every submission rather than a
separate task.

Given H_X and H_Z the generator picks a syndrome-extraction schedule the code's
structure supports, builds the memory_x and memory_z experiments under the
canonical noise recipe of verify/circuit_tools.py, searches each detector
error model for a witness with the board's own RIS searcher, and returns the
circuit block plus the .stim/.dem artifacts. Nothing here is trusted: the CLI
runs verify/circuit_verify.py on the result before writing it, exactly as CI
will, and the refutation gate searches the committed DEMs again.

Schedules, tried in this order:

  two-block interleaved   H_X = [A | B], H_Z = [B^T | A^T] with A and B sums
                          of pairwise commuting permutation matrices (bivariate
                          and generalized bicycle codes, and two-block group
                          algebra codes whose left and right terms commute).
                          The terms are recovered from H alone by a commuting
                          permutation decomposition. Each round is one joint
                          ancilla reset layer, w + 1 CX layers in which every
                          X term and every Z term occupies one slot (the
                          Bravyi et al. arXiv:2308.07915 Table 5 shape), and
                          one joint measurement layer. A slot assignment is
                          admitted when the X and Z terms sharing a slot act on
                          opposite halves of the data and when, for every term
                          pair (A_a, B_b), the X-before-Z order agrees on the
                          two data qubits a check pair shares through it; that
                          overlap-parity criterion makes every detector
                          deterministic.
  layout zigzag           weight <= 4 plaquette checks with a 2D layout (the
                          rotated surface patch): the plaquette coupling
                          orders of research/circuit_seed.py, interleaved when
                          a pattern pair is conflict free, sequential otherwise.
  generic sequential      any CSS code: X checks then Z checks each round with
                          joint reset and measurement layers, the CX layers a
                          proper edge coloring of each Tanner graph
                          (circuit_tools.edge_coloring), which is commutation
                          safe because the two blocks never overlap in time.

Flags (issue #4231). The two-block and generic families are tried flagged
first: every check gets up to w//2 Johnson-coil flag qubits (flag f coupled
to the ancilla after data step f and again before step w - m + f, so a
hook fault on the ancilla between the two couplings flips it), optionally
plus up to four span flags on the outermost steps. A hook fault inside a
weight-w check spreads to up to w/2 data qubits; with the coil, every
interior hook flips a known flag pattern, and the circuit keeps the code's
own distance. Pure coils have one blind spot: a hook at step k < m flips
flags [0, k], one at step w - m + k flips flags (k, m), and one at any
step in between that every flag covers (m - 1 when m = w // 2) flips all
m, so three hooks leave every flag even and a weight-4 logical inside one
high-weight check costs three faults; a span flag over steps 0..w-2 counts
the parity of all interior hooks and closes it (flag_intervals,
flag_syndrome). The flag count is the largest that keeps the Z memory
under the verifier's mechanism and file-size caps (fit_flags). This is the
schedule that reached d_circ = d on the 249 board entries of issue #4231,
ported from that sweep's generator; the committed circuits number their
flag qubits flag-major, this module check-major, which changes nothing the
verifier reads. The layout family stays unflagged (its hooks are handled
by the zigzag order, and a flag qubit would need a place in the layout).

Within a family several candidates (slot assignments, pattern pairs, coloring
seeds) are screened at two extraction rounds, where fewer rounds can only
overestimate d_circ, and the first that shows nothing below d is kept; the
final circuits at rounds = d are then searched with twice the trial budget of
the CI gate. The recorded value is whatever the search finds; when it finds
nothing at or below the memory's cap the code's own distance witness of the
other type, applied as final readout flips, is the fallback that keeps the
claim within the penalty-only clamp. The cap is per basis
(circuit_verify.basis_cap, issue #4715): the X memory is bounded by d_Z and
the Z memory by d_X, so an asymmetric code's longer logical no longer leaves
its memory unclaimable.
"""

import os
import sys

import numpy as np
import stim

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "verify"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import circuit_tools as ct  # noqa: E402
import gf2  # noqa: E402
from circuit_verify import (  # noqa: E402
    MAX_CIRCUIT_FILE_BYTES,
    MAX_CIRCUIT_N,
    MAX_DEM_MECHANISMS,
    basis_cap,
)
from gate_changed import _circuit_budget  # noqa: E402

SCREEN_ROUNDS = 2
SCREEN_TRIALS = 40
SCREEN_SECONDS = 10.0
DECOMPOSITION_NODES = 4000
SLOT_ATTEMPTS = 20000
SPAN_FLAGS = 4
SIDE_FILES = {"X": "memory_x", "Z": "memory_z"}


class CircuitUnavailable(Exception):
    """The generator cannot produce a verifiable circuit tier for this code;
    the message says why. The code-tier submission is unaffected.
    """


# ------------------------------------------------------------------ builder


class Schedule(list):
    """One round's CX layers (a list of layers, as everywhere in this module)
    with flag intervals attached: `.flags` maps (kind, check) to the
    [(on, off), ...] of flag_intervals(), {} when unflagged. A plain list is
    an unflagged schedule.
    """

    def __init__(self, layers, flags=None):
        super().__init__(layers)
        self.flags = dict(flags or {})


def flag_intervals(w, max_flags=None, span_flags=0):
    """Flag intervals of a check that performs w data CX steps, in step
    coordinates: the flag is coupled to the ancilla after step `on` and again
    before step `off`, so it flips iff an odd number of hook faults hit the
    ancilla in between. The Johnson coil is m = min(w // 2, max_flags)
    intervals (f, w - m + f); `span_flags` adds up to four outer intervals
    (0, w-1), (1, w-2), (0, w-2), (1, w-1), which break the three-hook
    cancellation of a pure coil (module docstring). [] for w < 2 or
    max_flags == 0.
    """
    if w < 2 or max_flags == 0:
        return []
    m = w // 2 if max_flags is None else min(w // 2, max_flags)
    ivs = [(f, w - m + f) for f in range(m)]
    for on, off in [(0, w - 1), (1, w - 2), (0, w - 2), (1, w - 1)][:span_flags]:
        if 0 <= on < off < w and (on, off) not in ivs:
            ivs.append((on, off))
    return ivs


def flag_syndrome(ivs, hook_steps):
    """Which flags of `ivs` flip when the ancilla takes a hook fault right
    after each step in `hook_steps`: a tuple of 0/1 per interval.
    """
    return tuple(sum(1 for k in hook_steps if on <= k < off) % 2 for on, off in ivs)


def flagged(layers, max_flags=None, span_flags=0):
    """`layers` as a Schedule with flag_intervals() on every check, each sized
    by the number of data CX steps that check performs in the round.
    """
    steps = {}
    for layer in layers:
        for kind, chk, _ in layer:
            steps[(kind, chk)] = steps.get((kind, chk), 0) + 1
    return Schedule(layers, {key: flag_intervals(w, max_flags, span_flags) for key, w in steps.items()})


def build_memory(HX, HZ, rounds, basis, layers):
    """Noiseless memory-experiment skeleton with joint ancilla layers.

    Data qubits are 0..n-1, X-check ancillas n..n+rX-1, Z-check ancillas after
    those (the circuit tier's indexing). Every round resets all ancillas in
    one layer (RX for X checks, R for Z checks), runs `layers` (each a list of
    ("X", check, qubit) for CX ancilla -> data or ("Z", check, qubit) for CX
    data -> ancilla, every entry in its own TICK segment), and measures all
    ancillas in one layer. Detectors and observables follow
    circuit_tools.build_css_memory: absolute anchors on the protected side at
    round 0, round-to-round comparisons, closure detectors on the transversal
    readout, and the k protected-basis logicals as observables. Feed the
    result to circuit_tools.apply_noise() for the canonical circuit.

    When `layers` is a Schedule with flags, each check's flag qubits follow
    the ancillas (check-major: the X checks' flags, then the Z checks'). A
    flag is prepared with its ancilla's reset layer (|0> for an X check,
    |+> for a Z check), coupled to the ancilla (CX ancilla -> flag for an X
    check, flag -> ancilla for a Z check) in its own parallel layer right
    after data step `on` and right before data step `off`, measured in the
    ancilla measurement layer, and read as a one-measurement detector every
    round (listed, per round, before that round's comparisons).
    """
    HX = np.asarray(HX, dtype=np.int8)
    HZ = np.asarray(HZ, dtype=np.int8)
    n = HX.shape[1]
    rX, rZ = HX.shape[0], HZ.shape[0]
    flags = getattr(layers, "flags", None) or {}
    ax = list(range(n, n + rX))
    az = list(range(n + rX, n + rX + rZ))
    keys = [("X", i) for i in range(rX)] + [("Z", j) for j in range(rZ)]
    fq, nxt = {}, n + rX + rZ
    for key in keys:
        fq[key] = list(range(nxt, nxt + len(flags.get(key, []))))
        nxt += len(fq[key])
    fx = [q for i in range(rX) for q in fq[("X", i)]]
    fz = [q for j in range(rZ) for q in fq[("Z", j)]]
    data = list(range(n))
    prep, readout = ("R", "M") if basis == "Z" else ("RX", "MX")
    side = basis.lower()
    H_anchor = HZ if basis == "Z" else HX
    L_obs = gf2.logical_basis(HX, HZ) if basis == "Z" else gf2.logical_basis(HZ, HX)

    def anc(key):
        return n + key[1] if key[0] == "X" else n + rX + key[1]

    def flag_layers(buckets):
        depth = max((len(v) for v in buckets.values()), default=0)
        for b in range(depth):
            targets = []
            for key, fl in buckets.items():
                if b < len(fl):
                    targets += [anc(key), fl[b]] if key[0] == "X" else [fl[b], anc(key)]
            c.append("TICK")
            c.append("CX", targets)

    c = stim.Circuit()
    pos = {}
    c.append(prep, data)
    for r in range(rounds):
        c.append("TICK")
        c.append("RX", ax + fz)
        c.append("R", az + fx)
        step = {}
        for layer in layers:
            if not layer:
                continue
            pre, post = {}, {}
            targets = []
            for kind, chk, q in layer:
                key = (kind, chk)
                k = step.get(key, 0)
                step[key] = k + 1
                targets += [anc(key), q] if kind == "X" else [q, anc(key)]
                for f, (on, off) in enumerate(flags.get(key, [])):
                    if k == off:
                        pre.setdefault(key, []).append(fq[key][f])
                    if k == on:
                        post.setdefault(key, []).append(fq[key][f])
            flag_layers(pre)
            c.append("TICK")
            c.append("CX", targets)
            flag_layers(post)
        c.append("TICK")
        c.append("MX", ax + fz)
        for i in range(rX):
            pos[("x", i, r)] = len(pos)
        for j in range(rZ):
            for f in range(len(fq[("Z", j)])):
                pos[("f", "Z", j, f, r)] = len(pos)
        c.append("M", az + fx)
        for i in range(rZ):
            pos[("z", i, r)] = len(pos)
        for i in range(rX):
            for f in range(len(fq[("X", i)])):
                pos[("f", "X", i, f, r)] = len(pos)
    c.append("TICK")
    c.append(readout, data)
    for q in range(n):
        pos[("data", q)] = len(pos)
    total = len(pos)

    def rec(key):
        return stim.target_rec(pos[key] - total)

    n_anchor = H_anchor.shape[0]
    for i in range(n_anchor):
        c.append("DETECTOR", [rec((side, i, 0))])
    for r in range(rounds):
        for key in keys:
            for f in range(len(fq[key])):
                c.append("DETECTOR", [rec(("f",) + key + (f, r))])
        if r == 0:
            continue
        for i in range(rX):
            c.append("DETECTOR", [rec(("x", i, r)), rec(("x", i, r - 1))])
        for i in range(rZ):
            c.append("DETECTOR", [rec(("z", i, r)), rec(("z", i, r - 1))])
    for i in range(n_anchor):
        targs = [rec(("data", int(q))) for q in np.flatnonzero(H_anchor[i])]
        c.append("DETECTOR", targs + [rec((side, i, rounds - 1))])
    for j, row in enumerate(L_obs):
        c.append("OBSERVABLE_INCLUDE", [rec(("data", int(q))) for q in np.flatnonzero(row)], j)
    return c


def closure_detector_base(HX, HZ, rounds, basis, flags=None):
    """Index of the first closure detector in a build_memory circuit built
    with these `flags` (a Schedule's .flags; none by default).
    """
    n_anchor = (HZ if basis == "Z" else HX).shape[0]
    n_flags = sum(len(v) for v in (flags or {}).values())
    return n_anchor + (rounds - 1) * (HX.shape[0] + HZ.shape[0]) + rounds * n_flags


def layers_parallel(layers):
    """True iff no layer touches a data qubit or a check ancilla twice."""
    for layer in layers:
        seen_q, seen_c = set(), set()
        for kind, chk, q in layer:
            if q in seen_q or (kind, chk) in seen_c:
                return False
            seen_q.add(q)
            seen_c.add((kind, chk))
    return True


def deterministic(skeleton):
    """Stim's own validity verdict (RFC 0001 step 1)."""
    try:
        skeleton.detector_error_model()
    except Exception:
        return False
    return skeleton.num_detectors > 0


# --------------------------------------------------- two-block decomposition


def two_block_split(HX, HZ):
    """(A, B, zrow) when H_X = [A | B] and the rows of H_Z are exactly the rows
    of [B^T | A^T] in some order, with zrow[i] the H_Z row holding row i of
    [B^T | A^T]; None otherwise. Only the natural qubit order (left half,
    right half) is recognized.
    """
    HX = np.asarray(HX, dtype=np.int8)
    HZ = np.asarray(HZ, dtype=np.int8)
    n = HX.shape[1]
    if n % 2 or HX.shape[0] != n // 2 or HZ.shape != HX.shape:
        return None
    m = n // 2
    A, B = HX[:, :m], HX[:, m:]
    want = np.concatenate([B.T, A.T], axis=1)
    index = {}
    for i, row in enumerate(HZ):
        index.setdefault(row.tobytes(), []).append(i)
    zrow = []
    for row in want:
        cands = index.get(row.tobytes())
        if not cands:
            return None
        zrow.append(cands.pop())
    return A, B, zrow


def commuting_decomposition(A, B, abelian=True, max_nodes=DECOMPOSITION_NODES):
    """Permutation matrices A_0..A_{wA-1} and B_0..B_{wB-1}, as arrays with
    P[v] = the column of row v's one, summing to A and B with every A_a
    commuting with every B_b (and, if `abelian`, with every other A_a' and B_b'
    likewise). Returns (PA, PB) or None.

    The labeling is a constraint search on the two-colored digraph of A and B:
    the arcs out of vertex 0 are named arbitrarily, and the commutation
    squares P_t(P_s(v)) = P_s(P_t(v)) plus the matching constraints (each
    label leaves and enters every vertex once) propagate the names. For a
    group-algebra code the translations are the unique solution up to the
    naming at vertex 0, and propagation alone usually finds it; `max_nodes`
    bounds the branching before the caller falls back.
    """
    A = np.asarray(A, dtype=np.int8)
    B = np.asarray(B, dtype=np.int8)
    m = A.shape[0]
    nbr = {
        "A": [tuple(int(x) for x in np.flatnonzero(A[v])) for v in range(m)],
        "B": [tuple(int(x) for x in np.flatnonzero(B[v])) for v in range(m)],
    }
    wA, wB = len(nbr["A"][0]), len(nbr["B"][0])
    if wA == 0 or wB == 0:
        return None
    for color, M, w in (("A", A, wA), ("B", B, wB)):
        if any(len(r) != w for r in nbr[color]) or not (M.sum(axis=0) == w).all():
            return None
    labels = [("A", a) for a in range(wA)] + [("B", b) for b in range(wB)]
    partners = {L: [L2 for L2 in labels if L2 != L and (abelian or L2[0] != L[0])] for L in labels}
    same_color = {L: [L2 for L2 in labels if L2 != L and L2[0] == L[0]] for L in labels}

    def fresh():
        return (
            {L: [-1] * m for L in labels},
            {L: [-1] * m for L in labels},
            {(L, v): set(nbr[L[0]][v]) for L in labels for v in range(m)},
        )

    def propagate(state, queue):
        P, inv, dom = state
        while queue:
            L, v, x = queue.pop()
            if P[L][v] == x:
                continue
            if P[L][v] != -1 or x not in dom[(L, v)] or inv[L][x] != -1:
                return False
            P[L][v] = x
            inv[L][x] = v
            dom[(L, v)] = {x}
            for L2 in same_color[L]:
                d2 = dom[(L2, v)]
                if x in d2:
                    d2.discard(x)
                    if not d2:
                        return False
                    if len(d2) == 1 and P[L2][v] == -1:
                        queue.append((L2, v, next(iter(d2))))
            for v2 in range(m):
                if v2 == v:
                    continue
                d2 = dom[(L, v2)]
                if x in d2:
                    d2.discard(x)
                    if not d2:
                        return False
                    if len(d2) == 1 and P[L][v2] == -1:
                        queue.append((L, v2, next(iter(d2))))
            for L2 in partners[L]:
                # square at base v: P_L2(P_L(v)) = P_L(P_L2(v))
                y, z = P[L2][v], P[L2][x]
                if y != -1 and P[L][y] != -1:
                    queue.append((L2, x, P[L][y]))
                elif y != -1 and z != -1:
                    queue.append((L, y, z))
                elif y == -1 and z != -1 and inv[L][z] != -1:
                    queue.append((L2, v, inv[L][z]))
                # square at base u with P_L2(u) = v: P_L(v) = P_L2(P_L(u))
                u = inv[L2][v]
                if u != -1:
                    t = P[L][u]
                    if t != -1:
                        queue.append((L2, t, x))
                    elif inv[L2][x] != -1:
                        queue.append((L, u, inv[L2][x]))
        return True

    def copy(state):
        P, inv, dom = state
        return ({L: p[:] for L, p in P.items()}, {L: p[:] for L, p in inv.items()}, {k: set(s) for k, s in dom.items()})

    nodes = [0]

    def search(state):
        P, inv, dom = state
        best, best_n = None, None
        for L in labels:
            for v in range(m):
                if P[L][v] == -1:
                    size = len(dom[(L, v)])
                    if best is None or size < best_n:
                        best, best_n = (L, v), size
                        if size <= 1:
                            break
            if best_n is not None and best_n <= 1:
                break
        if best is None:
            return state
        nodes[0] += 1
        if nodes[0] > max_nodes:
            return None
        L, v = best
        for x in sorted(dom[(L, v)]):
            child = copy(state)
            if propagate(child, [(L, v, x)]) and (sol := search(child)) is not None:
                return sol
        return None

    state = fresh()
    seed = [(L, 0, nbr[L[0]][0][L[1]]) for L in labels]
    if not propagate(state, seed):
        return None
    sol = search(state)
    if sol is None:
        return None
    P = sol[0]
    PA = [np.array(P[("A", a)], dtype=np.int64) for a in range(wA)]
    PB = [np.array(P[("B", b)], dtype=np.int64) for b in range(wB)]
    for perms, M in ((PA, A), (PB, B)):
        S = np.zeros_like(M)
        for p in perms:
            S[np.arange(m), p] += 1
        if not (S == M).all():
            return None
    for pa in PA:
        for pb in PB:
            if not (pb[pa] == pa[pb]).all():
                return None
    return PA, PB


def invariant_decomposition(A, B, max_nodes=2500, max_per_start=48, partition_nodes=8000):
    """Permutation terms of A and B the way the issue #4231 sweep found them,
    as (PA, PB) in the format of commuting_decomposition(), or None.

    Stage one enumerates the permutation matrices inside the support of A
    (resp. B) that commute with the other block as a whole, by a backtracking
    over the row -> column map that keeps only images preserving the pairwise
    invariants of that block (its entries, N N^T, N^T N and N^2) and, in a
    first pass, the self-invariants of the block being labeled; at most
    `max_per_start` solutions per image of row 0 and `max_nodes` nodes each.
    Stage two picks wA of them tiling A exactly, then wB tiling B that
    commute with every chosen A term. Solves the board's two-block codes
    commuting_decomposition() gives up on within its node cap ([[96,40,4]],
    [[64,18,8]], [[108,32,6]], [[96,22,8]]) in well under a second.
    """
    A = np.asarray(A, dtype=np.int64)
    B = np.asarray(B, dtype=np.int64)
    m = A.shape[0]
    for M in (A, B):
        if len(set(M.sum(1).tolist())) != 1 or len(set(M.sum(0).tolist())) != 1:
            return None
    rows = np.arange(m)

    def commuting_perms(M, N, use_self):
        adj = [np.flatnonzero(M[r]).tolist() for r in range(m)]
        tests = [(N, N, True), (N @ N.T, N @ N.T, False), (N.T @ N, N.T @ N, False), (N @ N, N @ N, True)]
        if use_self:
            tests += [(M @ M.T, M.T @ M, False), (M @ M, M @ M, True)]
        found = []
        for c0 in adj[0]:
            pi = np.full(m, -1, dtype=np.int64)
            used = np.zeros(m, dtype=bool)
            pi[0], used[c0] = c0, True
            nodes, sols = [0], []

            def consistent(r, c):
                done = np.flatnonzero(pi >= 0)
                cs = pi[done]
                for P, Q, both in tests:
                    if not (P[r, done] == Q[c, cs]).all():
                        return False
                    if both and not (P[done, r] == Q[cs, c]).all():
                        return False
                return True

            def solve():
                if len(sols) >= max_per_start or nodes[0] >= max_nodes:
                    return
                open_rows = np.flatnonzero(pi < 0)
                if not len(open_rows):
                    sols.append(pi.copy())
                    return
                nodes[0] += 1
                best_r, best = None, None
                for r in open_rows:
                    choices = [c for c in adj[r] if not used[c] and consistent(r, c)]
                    if not choices:
                        return
                    if best is None or len(choices) < len(best):
                        best_r, best = r, choices
                        if len(best) == 1:
                            break
                for c in best:
                    pi[best_r], used[c] = c, True
                    solve()
                    pi[best_r], used[c] = -1, False

            solve()
            found += sols
        return found

    def tile(M, perms, accept):
        """accept(chosen) for the first tiling of M by len(M[0]) of `perms`
        that accept() does not reject, else None.
        """
        w = int(M[0].sum())
        nodes = [0]

        def bt(idx, rem, chosen):
            if len(chosen) == w:
                return accept(chosen) if not rem.any() else None
            if nodes[0] >= partition_nodes:
                return None
            nodes[0] += 1
            nz = np.argwhere(rem > 0)
            if not len(nz):
                return None
            r0, c0 = nz[0]
            for i in range(idx, len(perms)):
                p = perms[i]
                if p[r0] == c0 and (rem[rows, p] > 0).all():
                    rem2 = rem.copy()
                    rem2[rows, p] -= 1
                    got = bt(i + 1, rem2, chosen + [p])
                    if got is not None:
                        return got
            return None

        return bt(0, M.copy(), [])

    for use_self in (True, False):
        cand_a = commuting_perms(A, B, use_self)
        cand_b = commuting_perms(B, A, use_self)
        if not cand_a or not cand_b:
            continue

        def with_b(PA):
            ok_b = [pb for pb in cand_b if all((pb[pa] == pa[pb]).all() for pa in PA)]
            PB = tile(B, ok_b, lambda chosen: chosen)
            return None if PB is None else (PA, PB)

        got = tile(A, cand_a, with_b)
        if got is not None:
            return got
    return None


def decompose_two_block(A, B):
    """Commuting permutation terms of a two-block code's A and B: the
    invariant search first, then commuting_decomposition() with and without
    the Abelian assumption; None when all three give up.
    """
    return (
        invariant_decomposition(A, B)
        or commuting_decomposition(A, B, abelian=True)
        or commuting_decomposition(A, B, abelian=False)
    )


def interleaved_slots(wA, wB, rng, attempts=SLOT_ATTEMPTS):
    """Distinct slot assignments (sx, sz) admitted by the interleaving rules,
    in a seeded random order. Terms are ("A", a) and ("B", b); X terms take
    slots 1..w and Z terms slots 0..w-1 (w = wA + wB), the X and Z terms of a
    shared slot have the same letter (so they act on opposite data halves),
    and for every (A_a, B_b) the X-before-Z order agrees on the two shared
    qubits: (sx[A_a] < sz[B_b]) == (sx[B_b] < sz[A_a]).
    """
    terms = [("A", a) for a in range(wA)] + [("B", b) for b in range(wB)]
    w = len(terms)
    seen = set()
    for _ in range(attempts):
        order = rng.permutation(w)
        sx = {terms[t]: 1 + int(s) for s, t in enumerate(order)}
        letter_at = {sx[t]: t[0] for t in terms}
        z_letter = {0: letter_at[w]}
        z_letter.update({s: letter_at[s] for s in range(1, w)})
        sz = {}
        for letter in ("A", "B"):
            slots = [s for s in range(w) if z_letter[s] == letter]
            ts = [t for t in terms if t[0] == letter]
            for k, j in enumerate(rng.permutation(len(ts))):
                sz[ts[int(j)]] = slots[k]
        ok = all((sx[a] < sz[b]) == (sx[b] < sz[a]) for a in terms[:wA] for b in terms[wA:])
        key = (tuple(sx[t] for t in terms), tuple(sz[t] for t in terms))
        if ok and key not in seen:
            seen.add(key)
            yield sx, sz


def interleaved_layers(PA, PB, zrow, sx, sz):
    """CX layers of a two-block interleaved round: X check i couples to left
    qubit PA[a][i] (term A_a) or right qubit m + PB[b][i] (term B_b) at
    slot sx; Z check zrow[i] couples to right qubit m + PA[a]^{-1}[i] or left
    qubit PB[b]^{-1}[i] at slot sz.
    """
    m = len(PA[0])
    w = len(PA) + len(PB)
    layers = [[] for _ in range(w + 1)]
    for a, p in enumerate(PA):
        inv = np.argsort(p)
        for i in range(m):
            layers[sx[("A", a)]].append(("X", i, int(p[i])))
            layers[sz[("A", a)]].append(("Z", zrow[i], m + int(inv[i])))
    for b, p in enumerate(PB):
        inv = np.argsort(p)
        for i in range(m):
            layers[sx[("B", b)]].append(("X", i, m + int(p[i])))
            layers[sz[("B", b)]].append(("Z", zrow[i], int(inv[i])))
    return layers


def slot_text(sx, sz, wA, wB):
    terms = [("A", a) for a in range(wA)] + [("B", b) for b in range(wB)]
    return (
        f"X-check term slots {[sx[t] for t in terms]}, Z-check term slots "
        f"{[sz[t] for t in terms]} over terms A_0..A_{wA - 1}, "
        f"B_0..B_{wB - 1}"
    )


# ------------------------------------------------------------- candidates


def fits(HX, HZ, rounds, schedule):
    """True when the Z memory of `schedule` at `rounds` is deterministic and
    inside the verifier's caps: MAX_DEM_MECHANISMS mechanisms and
    MAX_CIRCUIT_FILE_BYTES for each of the .stim and .dem texts. (The X
    memory differs only in its anchors.)
    """
    noisy, dem = _dem_of(HX, HZ, rounds, "Z", schedule)
    return (
        dem is not None
        and dem.num_errors <= MAX_DEM_MECHANISMS
        and len(str(dem)) + 1 <= MAX_CIRCUIT_FILE_BYTES
        and len(str(noisy)) + 1 <= MAX_CIRCUIT_FILE_BYTES
    )


def fit_flags(HX, HZ, rounds, layers, spans=(0,)):
    """(schedule, max_flags, span_flags) for the most Johnson-coil flags per
    check (from w // 2 down to 1, w the most data CX steps any check
    performs) and, at that count, the first of `spans` span-flag counts
    whose Z memory fits(); None when not even one flag per check fits.
    """
    steps = {}
    for layer in layers:
        for kind, chk, _ in layer:
            steps[(kind, chk)] = steps.get((kind, chk), 0) + 1
    w = max(steps.values(), default=0)
    for mf in range(w // 2, 0, -1):
        for sp in spans:
            sch = flagged(layers, mf, sp)
            if fits(HX, HZ, rounds, sch):
                return sch, mf, sp
    return None


def two_block_candidates(HX, HZ, rng, rounds=None):
    """(family, iterator of (notes, layers)) for a two-block code, or None.
    With `rounds` each slot assignment comes flagged first (the coil, then
    the coil plus span flags when that fits too) and bare only when no flag
    count fits; without it, bare only.
    """
    split = two_block_split(HX, HZ)
    if split is None:
        return None
    A, B, zrow = split
    dec = decompose_two_block(A, B)
    if dec is None:
        return None
    PA, PB = dec
    wA, wB = len(PA), len(PB)
    w = wA + wB

    def cands():
        for sx, sz in interleaved_slots(wA, wB, rng):
            layers = interleaved_layers(PA, PB, zrow, sx, sz)
            got = None if rounds is None else fit_flags(HX, HZ, rounds, layers)
            if got is not None:
                sch, mf, _ = got
                yield (
                    (
                        f"Johnson-coil flagged interleaved two-block "
                        f"extraction (max_flags={mf} per check, {w + 1} data "
                        f"CX slots per round, {slot_text(sx, sz, wA, wB)})"
                    ),
                    sch,
                )
                span = flagged(layers, mf, SPAN_FLAGS)
                if fits(HX, HZ, rounds, span):
                    yield (
                        (
                            f"Johnson-coil + {SPAN_FLAGS} span flags "
                            f"interleaved two-block extraction (max_flags={mf} "
                            f"per check, {w + 1} data CX slots per round, "
                            f"{slot_text(sx, sz, wA, wB)})"
                        ),
                        span,
                    )
                continue
            notes = (
                f"Interleaved two-block extraction (Bravyi et al. "
                f"arXiv:2308.07915 Table 5 style): joint reset and "
                f"measurement layers, {w + 1} CX layers per round; "
                f"{slot_text(sx, sz, wA, wB)}; terms recovered from H "
                f"alone by a commuting permutation decomposition"
            )
            yield notes, Schedule(layers)

    return f"two-block interleaved (A: {wA} terms, B: {wB} terms)", cands()


def layout_candidates(HX, HZ, coords):
    """(family, iterator) for a rotated-surface style layout (all checks of
    weight 2..4 on a 2D grid whose plaquette centers separate by parity), or
    None. Reuses research/circuit_seed.py's pattern machinery.
    """
    if coords is None:
        return None
    import circuit_seed as cs

    HX = np.asarray(HX, dtype=np.int8)
    HZ = np.asarray(HZ, dtype=np.int8)
    checks_x = [list(map(int, np.flatnonzero(r))) for r in HX]
    checks_z = [list(map(int, np.flatnonzero(r))) for r in HZ]
    if any(not 2 <= len(s) <= 4 for s in checks_x + checks_z):
        return None
    full = next((s for s in checks_x if len(s) == 4), None)
    if full is None:
        return None
    coords = [tuple(map(float, c)) for c in coords]
    cr = sum(coords[q][0] for q in full) / 4
    cc = sum(coords[q][1] for q in full) / 4
    parity_x = (int(np.floor(cr)) + int(np.floor(cc))) % 2
    pairs = []
    for px in sorted(cs.PATTERNS):
        for pz in sorted(cs.PATTERNS):
            try:
                lx = cs.geometric_layers(checks_x, coords, px, parity_x)
                lz = cs.geometric_layers(checks_z, coords, pz, 1 - parity_x)
            except ValueError:
                continue
            pairs.append((px, pz, lx, lz))
    if not pairs:
        return None

    def cands():
        for px, pz, lx, lz in pairs:  # interleaved first
            merged = [[("X", c, q) for c, q in a] + [("Z", c, q) for c, q in b] for a, b in zip(lx, lz)]
            if layers_parallel(merged):
                yield (
                    (
                        f"geometric zigzag schedule (X pattern '{px}', Z "
                        f"pattern '{pz}') read off the 2D layout, X and Z "
                        f"plaquettes coupled in the same 4 layers with joint "
                        f"reset and measurement layers"
                    ),
                    merged,
                )
        for px, pz, lx, lz in pairs:
            layers = [[("X", c, q) for c, q in a] for a in lx] + [[("Z", c, q) for c, q in b] for b in lz]
            yield (
                (
                    f"geometric zigzag schedule (X pattern '{px}', Z pattern "
                    f"'{pz}') read off the 2D layout, X plaquettes then Z "
                    f"plaquettes each round with joint reset and measurement "
                    f"layers"
                ),
                layers,
            )

    return "layout zigzag", cands()


def generic_candidates(HX, HZ, rng, rounds=None):
    """Sequential X-then-Z extraction with edge-colored CX layers, one
    candidate per coloring seed. Always applicable. With `rounds` each
    coloring comes flagged first: the most coil flags that fit, preferring
    at that count SPAN_FLAGS, then 2, then no span flags; bare when none
    fits (or without `rounds`).
    """
    HX = np.asarray(HX, dtype=np.int8)
    HZ = np.asarray(HZ, dtype=np.int8)

    def cands():
        seed = 0
        while True:
            r = np.random.default_rng(int(rng.integers(1 << 31)))
            lx = [l for l in ct.edge_coloring(HX, r) if l]
            lz = [l for l in ct.edge_coloring(HZ, r) if l]
            layers = [[("X", c, q) for c, q in a] for a in lx] + [[("Z", c, q) for c, q in b] for b in lz]
            got = None if rounds is None else fit_flags(HX, HZ, rounds, layers, spans=(SPAN_FLAGS, 2, 0))
            if got is not None:
                sch, mf, sp = got
                span = f" + {sp} span flags" if sp else ""
                yield (
                    (
                        f"Johnson-coil{span} sequential extraction "
                        f"(max_flags={mf} per check, {len(lx)} X + {len(lz)} "
                        f"Z edge-colored data CX layers per round, coloring "
                        f"candidate {seed})"
                    ),
                    sch,
                )
            else:
                yield (
                    (
                        f"Generic sequential two-block extraction: one "
                        f"ancilla per check, X checks then Z checks each "
                        f"round with joint reset and measurement layers; CX "
                        f"layers are a proper edge coloring of each Tanner "
                        f"graph ({len(lx)} X + {len(lz)} Z CX layers per "
                        f"round, coloring candidate {seed})"
                    ),
                    Schedule(layers),
                )
            seed += 1

    return "generic sequential", cands()


def candidate_schedules(HX, HZ, coords, seed, rounds=None):
    """The first applicable family's (label, candidate iterator); `rounds`
    (the final circuits' round count) turns the flagged variants on.
    """
    rng = np.random.default_rng(seed)
    for maker in (lambda: two_block_candidates(HX, HZ, rng, rounds), lambda: layout_candidates(HX, HZ, coords)):
        got = maker()
        if got is not None:
            return got
    return generic_candidates(HX, HZ, rng, rounds)


# ------------------------------------------------------------------ search


def _dem_of(HX, HZ, rounds, basis, layers):
    skel = build_memory(HX, HZ, rounds, basis, layers)
    if not deterministic(skel):
        return None, None
    noisy = ct.apply_noise(skel, HX.shape[1])
    return noisy, ct.derive_dem(noisy)


def screen(
    cands,
    HX,
    HZ,
    d,
    max_candidates,
    seed,
    log=lambda s: None,
    rounds=SCREEN_ROUNDS,
    trials=SCREEN_TRIALS,
    seconds=SCREEN_SECONDS,
):
    """Try up to `max_candidates` schedules at `rounds` extraction rounds
    (fewer rounds can only overestimate d_circ) and return
    (notes, layers, per-basis bounds) for the first whose quick RIS finds
    nothing below d in either basis, else the best seen. Non-deterministic
    schedules are skipped; None if none was deterministic.
    """
    best = None
    tried = 0
    for notes, layers in cands:
        if tried >= max_candidates:
            break
        tried += 1
        bounds = {}
        for basis in ("Z", "X"):
            _, dem = _dem_of(HX, HZ, rounds, basis, layers)
            if dem is None:
                bounds = None
                break
            H, L = ct.dem_matrices(dem)
            w, _ = ct.ris_dem(H, L, trials=trials, seed=seed, max_seconds=seconds)
            bounds[basis] = w if w is not None else d
            if bounds[basis] < d:
                break
        if bounds is None:
            log(f"candidate {tried}: detectors not deterministic, skipped")
            continue
        score = min(bounds.values())
        log(
            f"candidate {tried}: "
            + ", ".join(f"{b} <= {v}" for b, v in bounds.items())
            + (" (nothing below d found)" if score >= d else "")
        )
        if best is None or score > best[2]:
            best = (notes, layers, score, bounds)
        if score >= d:
            break
    if best is None:
        return None
    return best[0], best[1], best[3]


def readout_witness(dem, HX, HZ, rounds, basis, support, flags=None):
    """DEM indices of the final-readout flips on `support`, a nontrivial
    logical of the opposite type (an X logical for the Z memory): undetected
    by construction and of weight |support|. None if any flip's mechanism is
    missing from the DEM or two flips share one. `flags` are the schedule's
    (they shift the closure detectors).
    """
    HX = np.asarray(HX, dtype=np.int8)
    HZ = np.asarray(HZ, dtype=np.int8)
    H_anchor = HZ if basis == "Z" else HX
    L_obs = gf2.logical_basis(HX, HZ) if basis == "Z" else gf2.logical_basis(HZ, HX)
    base = closure_detector_base(HX, HZ, rounds, basis, flags)
    index = {(tuple(ds), tuple(ls)): j for j, (ds, ls) in enumerate(ct.dem_columns(dem))}
    wit = []
    for q in support:
        dets = tuple(base + int(i) for i in np.flatnonzero(H_anchor[:, q]))
        obs = tuple(int(j) for j in np.flatnonzero(L_obs[:, q]))
        j = index.get((dets, obs))
        if j is None:
            return None
        wit.append(j)
    wit = sorted(wit)
    if len(set(wit)) != len(wit):
        return None
    return wit


def search_basis(
    noisy, dem, HX, HZ, d, rounds, basis, seed, seconds, fallback_support=None, log=lambda s: None, flags=None
):
    """Deep RIS on one memory circuit's DEM at twice the gate's trial budget;
    returns (value, witness). `d` is this memory's cap (circuit_verify.basis_cap:
    the distance of the logical it protects). Falls back to the readout-flip
    witness of `fallback_support` when the search finds nothing at or below it.
    """
    m = dem.num_errors
    if m > MAX_DEM_MECHANISMS:
        raise CircuitUnavailable(
            f"{basis} memory has {m} error mechanisms at rounds={rounds}, "
            f"over the circuit-tier cap of {MAX_DEM_MECHANISMS}; pass "
            f"--circuits with a leaner schedule or --no-circuit"
        )
    fast = ct._GF is not None and hasattr(ct._GF, "dem_rand_witness")
    trials, _ = _circuit_budget(m, fast)
    trials = 2 * trials
    H, L = ct.dem_matrices(dem)
    w, wit = ct.ris_dem(H, L, trials=trials, seed=seed, max_seconds=seconds)
    if w is not None and ct.witness_errors(dem, wit, w):
        w, wit = None, None
    log(
        f"{basis} memory: {dem.num_detectors} detectors, {m} mechanisms, "
        f"RIS budget {trials} trials or {seconds:g} s -> " + (f"d_circ <= {w}" if w is not None else "no witness found")
    )
    if (w is None or w > d) and fallback_support is not None and len(fallback_support) == d:
        alt = readout_witness(dem, HX, HZ, rounds, basis, fallback_support, flags)
        if alt is not None and not ct.witness_errors(dem, alt, d):
            log(
                f"{basis} memory: readout flips along the code's weight-{d} "
                f"logical witness the clamp value d_circ <= {d}"
            )
            w, wit = d, alt
    if w is None or w > d:
        raise CircuitUnavailable(
            f"{basis} memory: the search found no undetected logical fault "
            f"set of weight <= {d}, the distance of the logical this memory "
            f"protects (lightest {w}), so no claim within the penalty-only "
            f"clamp can be recorded"
        )
    return int(w), [int(i) for i in wit]


def finish(notes, layers, HX, HZ, d, rounds, doc_witnesses, seed, seconds, log=lambda s: None, caps=None):
    """Build both memory circuits at full rounds, search them, and return
    (circuit block, {filename: text}). `caps` maps each basis to its clamp
    (circuit_verify.basis_cap); without it both memories are capped at d.
    """
    caps = caps or {"X": d, "Z": d}
    block = {"d_circ": {}, "rounds": rounds, "stim_version": stim.__version__, "notes": notes}
    files = {}
    for basis in ("Z", "X"):
        noisy, dem = _dem_of(HX, HZ, rounds, basis, layers)
        if dem is None:
            raise CircuitUnavailable(f"{basis} memory at rounds={rounds} has non-deterministic detectors")
        opp = "X" if basis == "Z" else "Z"
        value, wit = search_basis(
            noisy,
            dem,
            HX,
            HZ,
            caps[basis],
            rounds,
            basis,
            seed,
            seconds,
            doc_witnesses.get(opp),
            log,
            getattr(layers, "flags", None),
        )
        block["d_circ"][basis] = {"value": value, "confidence": "upper_bound", "witness": wit}
        stem = SIDE_FILES[basis]
        files[stem + ".stim"] = str(noisy) + "\n"
    return block, files


# ------------------------------------------- general stabilizer tier
#
# A general stabilizer code has no X/Z check split, so its memories are
# gadget experiments (the CSS transversal readout has no analogue: a
# frame-diagonal closure can miss qubits that logicals need, and the DEM
# lint then correctly rejects the circuit at d_circ = 1).  Each memory
# prepares in a pure basis (R for the Z memory, RX for the X memory),
# extracts a sparse spanning basis of S with flagged ancilla gadgets
# (checks on pairwise-disjoint data supports share TICK layers), anchors
# the sparse pure logical frame with one flagged gadget per logical after
# the first syndrome round, runs `rounds` syndrome rounds in all before it
# reads the frame out with two prep-checked flagged gadgets per logical
# (the first repetition is the observable, the repeat detector catches
# measurement faults), and closes with a trailing syndrome round.  The
# verifier binds such circuits property-wise: it derives each ancilla
# gadget's Pauli operator from the circuit itself, credits fresh
# measurements of any spanning basis of S before the first readout record
# as rounds, and checks comparison detectors, repeat coverage, trailing
# extraction, and that the two memories' frames together span all 2k
# logicals (verify/circuit_verify.py, _stab_binding_errors and
# memories_span_logicals).  The pure-Z and pure-X frames are fixed
# subspaces of the logicals modulo S, so a code whose two subspaces
# intersect cannot be served by this construction under any choice of
# representatives; generate_stabilizer refuses it before the search.


def _stab_matrices(doc):
    n = doc["n"]
    A = np.zeros((len(doc["checks"]["S"]), n), dtype=np.int8)
    B = np.zeros_like(A)
    for i, g in enumerate(doc["checks"]["S"]):
        A[i, g.get("X", [])] = 1
        B[i, g.get("Z", [])] = 1
    return A, B, np.concatenate([A, B], axis=1)


def _stab_syndrome_generators(doc):
    """Sparse independent stabilizer generators for the syndrome rounds.

    The submitted checks.S rows are typically much sparser than the rows of
    rref(S) (for the banana strip codes, weight 5-7 against average RREF
    row weight 25-38 at n = 85-145).  The verifier binds any spanning basis
    of S, so selecting an independent subset of the submitted generators
    keeps the gate count and the canonical idle-noise lines linear in the
    submitted check weight instead of the dense RREF weight.  Lighter rows
    are preferred; row order is deterministic.
    """
    _A, _B, S = _stab_matrices(doc)
    _R, piv = gf2.rref(S)
    r = len(piv)
    order = sorted(range(S.shape[0]), key=lambda i: (int(S[i].sum()), i))
    chosen = []
    cur = np.zeros((0, S.shape[1]), dtype=np.int8)
    for i in order:
        row = S[i]
        if not row.any():
            continue
        trial = np.vstack([cur, row]) if len(cur) else row[None, :]
        if gf2.rank(trial) > len(chosen):
            chosen.append(row.copy())
            cur = trial
            if len(chosen) == r:
                break
    if len(chosen) != r:
        raise CircuitUnavailable(f"stabilizer generator basis has rank {len(chosen)}, expected {r}")
    return np.array(chosen, dtype=np.int8)


def _int_basis_add(basis, mask):
    """Add a GF(2) support mask to an echelon basis dict (pivot -> mask)."""
    w = mask
    for p in sorted(basis):
        if (w >> p) & 1:
            w ^= basis[p]
    if not w:
        return False
    basis[(w & -w).bit_length() - 1] = w
    return True


def _mask_to_vec(mask, n):
    v = np.zeros(n, dtype=np.int8)
    while mask:
        low = mask & -mask
        v[low.bit_length() - 1] = 1
        mask ^= low
    return v


def _sparse_kernel_reps(H, n, k, mod):
    """Return a low-weight basis of ker(H) modulo the stabilizers in `mod`.

    The default kernel basis from RREF can be dense: on the banana strip
    codes the pure-X frame comes out with supports of weight 3..(k + 2),
    average ~k/2, while the same subspace has a weight <= 4 basis.  The
    canonical idle-noise lines grow with every TICK, so the logical readout
    gadgets dominate large gadget memories.  Greedily trying supports of
    weight 1..4 finds the sparse basis when it exists, then falls back to
    the RREF kernel basis so every code keeps a basis of the quotient.
    """
    basis = {}
    for row in mod:
        mask = 0
        for q in np.flatnonzero(row):
            mask |= 1 << int(q)
        _int_basis_add(basis, mask)
    reps = []

    def consider(mask):
        if _int_basis_add(basis, mask):
            reps.append(_mask_to_vec(mask, n))
        return len(reps) >= k

    # Columns of H as bitmasks: a vector x is in ker(H) iff the XOR of its
    # support's columns is zero over GF(2).
    cols = [0] * n
    for i in range(H.shape[0]):
        for q in np.flatnonzero(H[i]):
            cols[int(q)] |= 1 << i
    pair_by_xor = {}
    for i in range(n):
        for j in range(i + 1, n):
            pair_by_xor.setdefault(cols[i] ^ cols[j], []).append((i, j))
    col_pos = {}
    for q, val in enumerate(cols):
        col_pos.setdefault(val, []).append(q)

    done = False
    for i in range(n):
        if cols[i] == 0 and consider(1 << i):
            done = True
            break
    if not done:
        for i in range(n):
            for j in range(i + 1, n):
                if cols[i] == cols[j] and consider((1 << i) | (1 << j)):
                    done = True
                    break
            if done:
                break
    if not done:
        for i in range(n):
            for j in range(i + 1, n):
                target = cols[i] ^ cols[j]
                for q in col_pos.get(target, ()):
                    if q > j and consider((1 << i) | (1 << j) | (1 << q)):
                        done = True
                        break
                if done:
                    break
            if done:
                break
    if not done:
        tested = 0
        for plist in pair_by_xor.values():
            if len(plist) < 2:
                continue
            for a in range(len(plist)):
                i, j = plist[a]
                for b in range(a + 1, len(plist)):
                    p, q = plist[b]
                    if len({i, j, p, q}) != 4:
                        continue
                    tested += 1
                    if consider((1 << i) | (1 << j) | (1 << p) | (1 << q)):
                        done = True
                        break
                    if tested >= 200_000:
                        break
                if done or tested >= 200_000:
                    break
            if done or tested >= 200_000:
                break
    if not done:
        for v in gf2.kernel_basis(H):
            mask = 0
            for q in np.flatnonzero(v):
                mask |= 1 << int(q)
            if consider(mask):
                break
    if len(reps) != k:
        raise CircuitUnavailable(f"sparse logical frame has dimension {len(reps)}, expected k={k}")
    return reps


def _pure_logical_supports(A, B, R, basis):
    """Supports of a pure-basis logical frame: for basis Z, z-supports in
    ker(A) modulo the pure-Z stabilizers; for basis X, x-supports in
    ker(B) modulo the pure-X stabilizers.  Both quotients have dimension k
    for every stabilizer code."""
    # The pure stabilizers are every combination of generators whose other
    # part cancels, not only the pure rows of rref(S): y with yA = 0 gives
    # the pure-Z stabilizer yB, and y with yB = 0 the pure-X stabilizer yA
    # (PR 10582 review: [[10,1,4]] has a pure-X stabilizer no rref row is).
    if basis == "Z":
        mod = [row for row in (np.atleast_2d(gf2.kernel_basis(A.T)) @ B) % 2 if row.any()]
        H = A
    else:
        mod = [row for row in (np.atleast_2d(gf2.kernel_basis(B.T)) @ A) % 2 if row.any()]
        H = B
    K = gf2.kernel_basis(H)
    dim_reps = []
    for v in K:
        stack = list(mod) + dim_reps
        if not stack or not gf2.in_rowspace(v, np.array(stack, dtype=np.int8)):
            dim_reps.append(np.asarray(v, dtype=np.int8))
    return _sparse_kernel_reps(H, A.shape[1], len(dim_reps), mod)


def stabilizer_frame_rank(doc):
    """Rank modulo S of the pure-Z and pure-X logical frames together.  Each
    frame is a fixed subspace of the logicals modulo S, so the rank does not
    depend on the representatives: 2k means the two memories can read
    complementary logicals, less means no pure-frame pair can."""
    n = doc["n"]
    A, B, S = _stab_matrices(doc)
    R, _ = gf2.rref(S)
    z = [np.concatenate([np.zeros(n, dtype=np.int8), v]) for v in _pure_logical_supports(A, B, R, "Z")]
    x = [np.concatenate([v, np.zeros(n, dtype=np.int8)]) for v in _pure_logical_supports(A, B, R, "X")]
    return int(gf2.rank(np.vstack([S] + z + x)) - gf2.rank(S))


def build_stabilizer_memory(doc, basis, total_rounds, gen_order=None, qubit_reverse=False, generators=None):
    """Noiseless gadget memory skeleton for one basis ("Z" or "X") of a
    general stabilizer code: total_rounds syndrome rounds before the
    logical readout and one trailing round after it.  Syndrome ancillas
    are reset and reused every round;
    anchor and readout gadget ancillas are fresh per gadget.  Detectors and
    observables follow the section header; feed to
    circuit_tools.apply_noise() for the canonical circuit.  `generators`
    overrides the sparse independent spanning set of S that is measured
    each round (for tests of partial bases)."""
    n, k = doc["n"], doc["k"]
    A, B, S = _stab_matrices(doc)
    R, _ = gf2.rref(S)
    G = _stab_syndrome_generators(doc) if generators is None else np.asarray(generators, dtype=np.int8)
    r = G.shape[0]
    if basis == "Z":
        pure_idx = [i for i in range(r) if not G[i, :n].any()]
        prep_data = "R"
    else:
        pure_idx = [i for i in range(r) if not G[i, n:].any()]
        prep_data = "RX"
    logicals = _pure_logical_supports(A, B, R, basis)
    if len(logicals) != k:
        raise CircuitUnavailable(f"pure-{basis} logical frame has dimension {len(logicals)}, expected k={k}")
    gen_flag = {}
    nxt = n + r
    for gi in range(r):
        if int((G[gi, :n] | G[gi, n:]).sum()) >= 2:
            gen_flag[gi] = nxt
            nxt += 1
    syn_anc = list(range(n, n + r))
    syn_flags = list(gen_flag.values())
    gen_support = [set(int(q) for q in np.flatnonzero(G[gi, :n] | G[gi, n:])) for gi in range(r)]

    def fresh_gadget(supp):
        nonlocal nxt
        aa = nxt
        nxt += 1
        ff = None
        if len(supp) >= 2:
            ff = nxt
            nxt += 1
        return aa, ff

    anchor_plan = [
        (*fresh_gadget([int(q) for q in np.flatnonzero(sup)]), [int(q) for q in np.flatnonzero(sup)])
        for sup in logicals
    ]
    readout_plan = []
    for sup in logicals:
        supp = [int(q) for q in np.flatnonzero(sup)]
        a1, f1 = fresh_gadget(supp)
        a2, f2 = fresh_gadget(supp)
        readout_plan.append((a1, f1, a2, f2, supp))
    gate_name = "CZ" if basis == "Z" else "CX"
    c = stim.Circuit()
    seq = []

    def meas_rec(qubit):
        idx = len(seq)
        seq.append(qubit)
        return idx

    def rec_now(absidx):
        return stim.target_rec(absidx - len(seq))

    def gadget(aa, ff, supp, with_flag=True):
        """One prep-checked flagged gadget measuring the pure logical on
        supp.  Returns (prep-check record, outcome record)."""
        c.append("TICK")
        c.append("RX", [aa])
        if ff is not None:
            c.append("R", [ff])
        c.append("TICK")
        c.append("MX", [aa])
        p = meas_rec(aa)
        c.append("DETECTOR", [rec_now(p)])
        for idx, q in enumerate(supp):
            if with_flag and ff is not None and idx == 0:
                c.append("TICK")
                c.append("CX", [aa, ff])
            if with_flag and ff is not None and idx == len(supp) - 1 and len(supp) >= 2:
                c.append("TICK")
                c.append("CX", [aa, ff])
            c.append("TICK")
            c.append(gate_name, [aa, q])
        c.append("TICK")
        c.append("MX", [aa])
        o = meas_rec(aa)
        if ff is not None:
            c.append("M", [ff])
            frec = meas_rec(ff)
            c.append("DETECTOR", [rec_now(frec)])
        return p, o

    def syndrome_round(rnd, prev_pos):
        c.append("TICK")
        c.append("RX", syn_anc)
        if syn_flags:
            c.append("R", syn_flags)
        order = list(gen_order) if gen_order is not None else list(range(r))
        # Greedily pack syndrome gadgets with pairwise disjoint data supports
        # into shared TICK layers.  Such gadgets commute and cannot leave
        # support on each other's ancillas during back-propagation; the
        # verifier accepts the parallel schedule, and it cuts the canonical
        # idle-noise text from one layer per gate to one per batch step.
        batches, used = [], []
        for gi in order:
            supp_set = gen_support[gi]
            for bi, u in enumerate(used):
                if not (supp_set & u):
                    batches[bi].append(gi)
                    u.update(supp_set)
                    break
            else:
                batches.append([gi])
                used.append(set(supp_set))
        for batch in batches:
            events = []
            for gi in batch:
                arow, brow = G[gi, :n], G[gi, n:]
                supp = [q for q in range(n) if arow[q] or brow[q]]
                if qubit_reverse:
                    supp = supp[::-1]
                gates = []
                for q in supp:
                    x, z = bool(arow[q]), bool(brow[q])
                    if x and z:
                        gates += [("Z", q), ("X", q)]
                    elif x:
                        gates.append(("X", q))
                    else:
                        gates.append(("Z", q))
                aq = n + gi
                fq = gen_flag.get(gi)
                ev = []
                for idx, (kind, q) in enumerate(gates):
                    if fq is not None and idx == 1:
                        ev.append(("CX", [aq, fq]))
                    if fq is not None and idx == len(gates) - 1:
                        ev.append(("CX", [aq, fq]))
                    ev.append(("CX" if kind == "X" else "CZ", [aq, q]))
                ycount = sum(1 for q in supp if arow[q] and brow[q])
                ym = ycount % 4
                if ym:
                    ev.append(({1: "S", 2: "Z", 3: "S_DAG"}[ym], [aq]))
                events.append(ev)
            for step in range(max((len(ev) for ev in events), default=0)):
                c.append("TICK")
                for ev in events:
                    if step < len(ev):
                        name, targets = ev[step]
                        c.append(name, targets)
        c.append("TICK")
        c.append("MX", syn_anc)
        syn_pos = {gi: meas_rec(syn_anc[gi]) for gi in range(r)}
        flag_pos = {}
        if syn_flags:
            c.append("M", syn_flags)
            for gi, fq in gen_flag.items():
                flag_pos[gi] = meas_rec(fq)
        if rnd == 0:
            for gi in pure_idx:
                c.append("DETECTOR", [rec_now(syn_pos[gi])])
        for gi, frec in flag_pos.items():
            c.append("DETECTOR", [rec_now(frec)])
        if prev_pos is not None:
            for gi in range(r):
                c.append("DETECTOR", [rec_now(syn_pos[gi]), rec_now(prev_pos[gi])])
        return syn_pos

    c.append(prep_data, list(range(n)))
    prev = syndrome_round(0, None)
    for aa, ff, supp in anchor_plan:
        p, o = gadget(aa, ff, supp)
        c.append("DETECTOR", [rec_now(p), rec_now(o)])
    for rnd in range(1, total_rounds):
        prev = syndrome_round(rnd, prev)
    for j, (a1, f1, a2, f2, supp) in enumerate(readout_plan):
        p1, o1 = gadget(a1, f1, supp)
        p2, o2 = gadget(a2, f2, supp)
        c.append("DETECTOR", [rec_now(p1), rec_now(o1), rec_now(p2), rec_now(o2)])
        c.append("OBSERVABLE_INCLUDE", [rec_now(p1), rec_now(o1)], j)
    syndrome_round(total_rounds, prev)
    return c


def _stab_dem_of(skel, n):
    if not deterministic(skel):
        return None, None
    noisy = ct.apply_noise(skel, n)
    return noisy, ct.derive_dem(noisy)


def _stab_search_basis(noisy, dem, d, seed, seconds, basis, log):
    m = dem.num_errors
    if m > MAX_DEM_MECHANISMS:
        raise CircuitUnavailable(
            f"{basis} memory has {m} error mechanisms, over the circuit-tier cap of {MAX_DEM_MECHANISMS}"
        )
    cols = ct.dem_columns(dem)
    lint = ct.dem_lint(dem, cols)
    if lint:
        raise CircuitUnavailable(f"{basis} memory DEM lint: {lint[0]}")
    fast = ct._GF is not None and hasattr(ct._GF, "dem_rand_witness")
    trials, _ = _circuit_budget(m, fast)
    trials = 2 * trials
    H, L = ct.dem_matrices(dem)
    w, wit = ct.ris_dem(H, L, trials=trials, seed=seed, max_seconds=seconds)
    if w is not None and ct.witness_errors(dem, wit, w):
        w, wit = None, None
    log(
        f"{basis} memory: {dem.num_detectors} detectors, {m} mechanisms, "
        f"RIS budget {trials} trials or {seconds:g} s -> " + (f"d_circ <= {w}" if w is not None else "no witness found")
    )
    if w is None or w > d:
        raise CircuitUnavailable(
            f"{basis} memory: the search found no undetected logical fault set of weight <= {d} "
            f"(lightest {w}), so no claim within the penalty-only clamp can be recorded"
        )
    return int(w), [int(i) for i in wit]


def generate_stabilizer(doc, rounds=None, seed=0, max_candidates=6, seconds=180.0, log=lambda s: None):
    """Circuit tier for a general stabilizer entry via gadget memories
    (see the section header).  Returns (block, files, family)."""
    n, d = doc["n"], doc["distance"]["d"]
    if n > MAX_CIRCUIT_N:
        raise CircuitUnavailable(
            f"n={n} is above the circuit tier's reach of n <= {MAX_CIRCUIT_N}; submit the code tier only"
        )
    total_rounds = max(int(rounds or d), d)
    if total_rounds < 2:
        raise CircuitUnavailable("stabilizer circuit tier needs at least 2 syndrome rounds (d >= 2)")
    G = _stab_syndrome_generators(doc)
    r = G.shape[0]
    frame_rank = stabilizer_frame_rank(doc)
    if frame_rank != 2 * doc["k"]:
        raise CircuitUnavailable(
            f"the pure-Z and pure-X logical frames together span {frame_rank} of the "
            f"{2 * doc['k']} logicals modulo S; the two gadget memories would not read "
            "complementary logicals (verify/circuit_verify.py memories_span_logicals refuses them)"
        )
    rng = np.random.default_rng(seed + 999983)
    best = None
    for t in range(max(1, max_candidates)):
        rev = t % 2 == 1
        orders = {}
        bounds = {}
        ok = True
        for basis in ("Z", "X"):
            orders[basis] = list(range(r)) if t == 0 else [int(x) for x in rng.permutation(r)]
            skel = build_stabilizer_memory(doc, basis, total_rounds, orders[basis], rev)
            _, dem = _stab_dem_of(skel, n)
            if dem is None:
                ok = False
                break
            if ct.dem_lint(dem):
                ok = False
                log(f"candidate {t + 1} {basis}: DEM lint failed, skipped")
                break
            H, L = ct.dem_matrices(dem)
            w, _ = ct.ris_dem(H, L, trials=SCREEN_TRIALS, seed=seed, max_seconds=SCREEN_SECONDS)
            bounds[basis] = int(w) if w is not None else d
        if not ok:
            continue
        score = min(bounds.values())
        log(f"candidate {t + 1}: " + ", ".join(f"{b} <= {v}" for b, v in bounds.items()))
        if best is None or score > best[0]:
            best = (score, orders, rev)
        if score >= d:
            break
    if best is None:
        raise CircuitUnavailable("stabilizer: no candidate schedule was deterministic and lint-clean")
    _, orders, rev = best
    notes = (
        "general-stabilizer gadget memories (anchor + repeated flagged "
        "logical gadgets, trailing syndrome round), packed ancilla "
        "gadgets for a sparse spanning basis of the stabilizer group; "
        "witnesses from RIS on the derived DEMs, validated in GF(2)"
    )
    block = {"d_circ": {}, "rounds": total_rounds, "stim_version": stim.__version__, "notes": notes}
    files = {}
    for basis in ("Z", "X"):
        skel = build_stabilizer_memory(doc, basis, total_rounds, orders[basis], rev)
        noisy, dem = _stab_dem_of(skel, n)
        if dem is None:
            raise CircuitUnavailable(f"{basis} memory has non-deterministic detectors")
        value, wit = _stab_search_basis(noisy, dem, d, seed, seconds, basis, log)
        block["d_circ"][basis] = {"value": value, "confidence": "upper_bound", "witness": wit}
        files[SIDE_FILES[basis] + ".stim"] = str(noisy) + "\n"
    for name, text in files.items():
        if len(text.encode("utf-8")) > MAX_CIRCUIT_FILE_BYTES:
            raise CircuitUnavailable(f"{name} exceeds the circuit-tier file cap of {MAX_CIRCUIT_FILE_BYTES} bytes")
    return block, files, "stabilizer-gadget"


def generate(doc, coords=None, rounds=None, seed=0, max_candidates=6, seconds=180.0, log=lambda s: None):
    """The circuit tier for a verified submission document: (block, files,
    family label). `doc` carries checks, distance, and n; `coords` the layout
    if any. Raises CircuitUnavailable with the reason when no verifiable tier
    can be produced (DEM over the cap, no claim within the clamp).
    """
    if doc.get("code_type") == "stabilizer" or "S" in (doc.get("checks") or {}):
        return generate_stabilizer(
            doc, rounds=rounds, seed=seed, max_candidates=max_candidates, seconds=seconds, log=log
        )
    n, d = doc["n"], doc["distance"]["d"]
    if n > MAX_CIRCUIT_N:
        raise CircuitUnavailable(
            f"n={n} is above the circuit tier's reach of n <= "
            f"{MAX_CIRCUIT_N} (decided on #2797, #2811 and the #4715/#8170 "
            f"raise: the tier stays on instances that can be built now); "
            f"submit the code tier only"
        )
    HX = _matrix(doc["checks"]["X"], n)
    HZ = _matrix(doc["checks"]["Z"], n)
    rounds = max(int(rounds or d), d)
    family, cands = candidate_schedules(HX, HZ, coords, seed, rounds)
    log(f"schedule family: {family}")
    try:
        first_notes, first_layers = next(cands)
    except StopIteration:
        # A family (e.g. two-block) can claim the code but yield no
        # admissible schedule; fall back to the generic sequential family.
        family, cands = generic_candidates(HX, HZ, np.random.default_rng(seed), rounds)
        first_notes, first_layers = next(cands)
        log(f"schedule family: {family} (fallback)")
    _, dem = _dem_of(HX, HZ, rounds, "Z", first_layers)
    if dem is not None and dem.num_errors > MAX_DEM_MECHANISMS:
        raise CircuitUnavailable(
            f"the Z memory at rounds={rounds} has {dem.num_errors} error "
            f"mechanisms, over the circuit-tier cap of {MAX_DEM_MECHANISMS}; "
            f"pass --circuits with a leaner schedule or --no-circuit"
        )

    def chained():
        yield first_notes, first_layers
        yield from cands

    log(f"screening up to {max_candidates} candidates at {min(SCREEN_ROUNDS, rounds)} rounds")
    picked = screen(chained(), HX, HZ, d, max_candidates, seed, log, rounds=min(SCREEN_ROUNDS, rounds))
    if picked is None:
        raise CircuitUnavailable("no candidate schedule had deterministic detectors")
    notes, layers, _ = picked
    notes += (
        f"; generated by qldpc submit (research/circuit_autogen.py, "
        f"seed {seed}), the first of up to {max_candidates} candidates "
        f"whose RIS screen at {min(SCREEN_ROUNDS, rounds)} rounds found "
        f"nothing below d; witnesses from RIS on ker(H_dem) at twice "
        f"the gate's trial budget, validated in GF(2)"
    )
    wits = {s: doc["distance"][s]["witness"] for s in ("X", "Z") if s in doc["distance"]}
    log(f"deep search at rounds={rounds}")
    block, files = finish(
        notes, layers, HX, HZ, d, rounds, wits, seed, seconds, log, caps={b: basis_cap(doc, b) for b in ("X", "Z")}
    )
    for name, text in files.items():
        if len(text.encode("utf-8")) > MAX_CIRCUIT_FILE_BYTES:
            raise CircuitUnavailable(
                f"{name} is {len(text.encode('utf-8'))} bytes, over the "
                f"circuit-tier file cap of {MAX_CIRCUIT_FILE_BYTES}; pass "
                f"--circuits with a leaner schedule or --no-circuit"
            )
    return block, files, family


def from_files(doc, directory, rounds=None, seed=0, seconds=180.0, log=lambda s: None):
    """A submitter's own memory circuits: read memory_x.stim and
    memory_z.stim from `directory`, derive the DEMs with the pinned stim,
    search for witnesses, and return (block, files, label). The circuits are
    taken as they are (the verifier judges them); rounds is the declared
    value or, by default, the number of times an ancilla is measured.
    """
    from circuit_verify import _binding_errors

    d = doc["distance"]["d"]
    block = {
        "d_circ": {},
        "rounds": None,
        "stim_version": stim.__version__,
        "notes": "submitter-provided circuits (qldpc submit --circuits)",
    }
    files = {}
    for basis in ("Z", "X"):
        stem = SIDE_FILES[basis]
        path = os.path.join(directory, stem + ".stim")
        if not os.path.exists(path):
            raise CircuitUnavailable(f"--circuits: {path} not found")
        text = open(path).read()
        noisy = stim.Circuit(text)
        skel = ct.strip_noise(noisy)
        if not deterministic(skel):
            raise CircuitUnavailable(f"{path}: detectors are not deterministic")
        _, meta = _binding_errors(skel, basis, doc)
        measured = meta.get("rounds_measured")
        if block["rounds"] is None:
            block["rounds"] = int(rounds or measured or d)
        dem = ct.derive_dem(noisy)
        if dem.num_errors > MAX_DEM_MECHANISMS:
            raise CircuitUnavailable(f"{path}: {dem.num_errors} mechanisms, over the tier cap {MAX_DEM_MECHANISMS}")
        m = dem.num_errors
        fast = ct._GF is not None and hasattr(ct._GF, "dem_rand_witness")
        trials, _ = _circuit_budget(m, fast)
        H, L = ct.dem_matrices(dem)
        w, wit = ct.ris_dem(H, L, trials=2 * trials, seed=seed, max_seconds=seconds)
        log(
            f"{basis} memory: {m} mechanisms, RIS budget {2 * trials} trials "
            f"or {seconds:g} s -> " + (f"d_circ <= {w}" if w is not None else "no witness found")
        )
        cap = basis_cap(doc, basis)
        if w is None or w > cap or ct.witness_errors(dem, wit, w):
            raise CircuitUnavailable(
                f"{path}: no undetected logical fault set of weight <= "
                f"{cap}, the distance of the logical the {basis} memory "
                f"protects, found (lightest {w}); no claim within the clamp"
            )
        block["d_circ"][basis] = {"value": int(w), "confidence": "upper_bound", "witness": [int(i) for i in wit]}
        files[stem + ".stim"] = text if text.endswith("\n") else text + "\n"
    return block, files, "submitter-provided"


def _matrix(supports, n):
    H = np.zeros((len(supports), n), dtype=np.int8)
    for i, s in enumerate(supports):
        H[i, list(s)] = 1
    return H
