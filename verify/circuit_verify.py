"""
Circuit-tier verifier (RFC 0001, issue #505): the deterministic fast path.

Usage:
    python verify/circuit_verify.py codes/your-code.json [circuits-dir]

Exit code 0 iff every check passes for both bases. Prints a JSON report to
stdout, in the shape of qldpc_verify's. The circuits directory defaults to
circuits/<slug>/ next to the codes/ tree the JSON lives in.

Checks, per basis (RFC 0001 numbering):
  1. validity       the noiseless skeleton's detectors and observables are
                    deterministic (stim rejects an extraction that fails to
                    measure the stabilizer group faithfully)
  2. noise recipe   the circuit is exactly apply_noise(strip_noise(circuit))
                    at the reference rate, and every TICK layer is genuinely
                    parallel (no qubit operated on twice in a layer). Layer
                    count controls idle-data noise, so without the second half
                    deleting TICKs -- pure annotations -- would shed fault
                    mechanisms and inflate d_circ (vprusso's #646 review);
                    with it, merging layers is legal exactly when a device
                    could run them simultaneously (circuit_tools docstring)
  3. code binding   observables = the code's k declared-basis logicals on the
                    final transversal readout; closure detectors match the
                    declared check matrix rows; data qubits are 0..n-1; the
                    declared round count is what the circuit performs
  5. witness        the DEM is derived from the committed .stim under the
                    pinned stim, mechanism-for-mechanism (exact structure and
                    file order; probabilities to float tolerance -- their
                    last ulps are architecture-sensitive and the distance
                    tier never reads them). A legacy committed .dem, when
                    present, must still match that re-derivation; the
                    committed .dem is no longer required. The claimed
                    witness is an undetected logical fault set of the claimed
                    weight in the derived DEM, with value at most the
                    distance of the
                    logical that memory protects (penalty-only clamp, per
                    basis: d_Z for the X memory, d_X for the Z memory, so
                    the effective d_circ = min over bases stays <= d;
                    issue #4715)

Step 4 (circuit locality, geometric tier) is Phase B. Step 6, the adversarial
refutation search, runs in the CI gate (gate_changed.py), not here: this file
is the milliseconds half, the search is the expensive half. Trust layering as
for d: stim is trusted only to produce the committed DEM artifact -- which is
re-derived and diffed, never taken on faith -- and the arithmetic that accepts
the witness is the board's own.
"""

import json
import os
import sys
from collections import Counter

import numpy as np
import stim

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import circuit_tools as ct
import gf2
from qldpc_verify import _matrix, stabilizer_matrices

# A memory DEM's text runs about 80 bytes per mechanism, so the file cap
# follows the mechanism cap below (10.6 MB at m = 130,972 measured
# 2026-10-06 on [[144,10,16]] at rounds = 16); the .stim is a tenth of that.
# Plain text on purpose: a compressed artifact is not auditable in a diff.
MAX_CIRCUIT_FILE_BYTES = 12_000_000

# Verification-budget cap for the circuit tier (the RFC's "cap the tier by
# n*rounds", enforced on the actual cost driver): the refutation gate searches
# for undetected logical fault sets in the DEM by randomized information-set
# search, and the cap is what that search can cover in the gate's per-basis
# budget (120 s when this cap was raised on #7820, 600 s since #8170). Until
# issue #2797 the search reduced a basis of ker(H_dem), an
# (m - r) x m matrix for r detectors, so a trial cost ~2e-13 m^3 s and the
# cap had to sit at 25,000 (3.1 s per trial there; 38 trials per basis). The
# search now reduces the r x m check matrix itself (gf2_fast.dem_rand_witness,
# circuit_tools.ris_dem), which yields the same candidates at ~5e-13 r^2 m s
# per trial on 4 threads: 4.9 ms at m = 23,940, r = 810 ([[90,4,9]]); 277 ms
# at m = 130,972, r = 2,304 ([[144,10,16]] at rounds = 16, the largest
# efficiency-frontier memory the generator built at the 135,000 cap). At
# that cap the 120 s target bought a few hundred trials per basis, more than
# the old cap bought at 25,000. Raised from 135,000 to 300,000 on issue #7820
# (2026-12-01): the backfill of issue #4715 measured 64 memories at 137,000
# to 283,000 mechanisms at rounds = d, generalized-bicycle codes with d from
# 7 to 22 near n = 200, whose detector counts run 1,400 to 2,300, so a trial
# costs 0.4 to 1.2 s there and the 120 s target still bought 100 to 270
# trials per basis, as it did for the n = 144 memories; at the 600 s target
# of #8170 it buys five times that (#8170 raised it with the n cap, sized so
# the n = 201-300 band is searched rather than admitted blind). The
# committed artifact no longer grows with it, since the .dem is derived
# rather than committed
# (#6923) and the .stim is a tenth of its size. Raise-only, as the search
# stack improves.
MAX_DEM_MECHANISMS = 300_000

# The tier's reach in qubits. Decided on #2797 and #2811 (MathysRennela,
# FarLab, vprusso, 2026-10-06): the circuit tier is for instances that can be
# built and understood now, so it stays on low-n codes, and the mechanism cap
# above is what admits those at rounds = d (the n = 144 bivariate bicycle
# codes run 65,000 to 131,000 mechanisms); larger codes will likely want
# different circuit constructions by the time they are realistic, and a tier
# engineered for n = 1000 today would be guessing at them. Raise-only, with
# a decision on the issue tracker.
#
# Raised from 200 to 300 (2026-12-03, proposal on #4715 by MathysRennela,
# pending code-owner approval on #8170): the n = 201-300 pilot
# (research/audits/pilot-n-cap-2026-12-02/, fieldnote
# 2026-12-02-circuit-tier-pilot-n201-300.md) measured the band and found the
# mechanism and file caps not binding (at most 205,072 mechanisms against
# 300,000), the earlier 120 s RIS target the binding constraint, and one
# shallow generator claim (288-4-20, d_circ 20) the gate refuted. This raise
# travels with the search budget it is sized against: CIRCUIT_SECONDS 120 to
# 600 and SISYPHUS_MAX_SECONDS 60 to 300 (gate_changed.py, same PR), so the
# band's claims are searched at depth rather than admitted blind — the
# over-claim and true-claim runs at the new budget are committed under
# research/audits/budget-n300-2026-12-03/. The gate's deeper search may
# tighten the band's generator-clamped d_circ claims; an entry it tightens
# is re-staged, not waved through.
MAX_CIRCUIT_N = 300

SIDE_FILES = {"X": "memory_x", "Z": "memory_z"}
SIDE_READOUT = {"X": "MX", "Z": "M"}
# The S-basis memory reads out the S-type logicals, and an undetected fault
# set flips one only by acting as a logical of the other type, so each
# memory's circuit distance is bounded by the other type's code distance.
OPPOSITE = {"X": "Z", "Z": "X"}


def _is_stabilizer_doc(doc):
    return doc.get("code_type") == "stabilizer" or "S" in (doc.get("checks") or {})


def basis_cap(doc, side):
    """Return the penalty-only cap on the d_circ claim of the `side` memory (issue #4715).

    distance.Z.value for the X memory and distance.X.value for the Z memory:
    the X memory measures the X-type logicals, which only a Z-type logical
    operator flips undetected, and the lightest such operator weighs d_Z;
    mirror for the Z memory. Until this rule both memories were clamped at
    d = min(d_X, d_Z), which left nothing to record on the memory protecting
    the longer logical of an asymmetric code (125 entries in the #4715
    backfill). The effective d_circ, the minimum over the bases, is still at
    most d. A document without the side's value falls back to d.  A general
    stabilizer entry has the single Pauli distance, which caps both bases.
    """
    if _is_stabilizer_doc(doc):
        return int(doc["distance"]["d"])
    opp = (doc.get("distance") or {}).get(OPPOSITE[side]) or {}
    value = opp.get("value")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return int(value)
    return int(doc["distance"]["d"])


def _resolve_records(flat):
    """Measurement bookkeeping for a flat noiseless circuit: the list of
    measured qubits in record order, each detector's absolute record indices,
    and each observable's. Record references are relative to the measurement
    count at the annotation's position, so annotations may appear anywhere.
    """
    meas = []
    detectors = []
    observables = {}
    for inst in flat:
        name = inst.name
        if name in ct.MEASURES:
            meas.extend((t.qubit_value, name) for t in inst.targets_copy())
        elif name == "DETECTOR":
            detectors.append([len(meas) + t.value for t in inst.targets_copy()])
        elif name == "OBSERVABLE_INCLUDE":
            j = int(inst.gate_args_copy()[0])
            observables.setdefault(j, []).extend(len(meas) + t.value for t in inst.targets_copy())
    return meas, detectors, observables


_ANCILLA_PHASE_GATES = ("I", "X", "Y", "Z", "S", "S_DAG")
_PAULI_NAME = {(1, 0): "X", (1, 1): "Y", (0, 1): "Z"}


def _gadget_records(skel, n):
    """Derive the data Pauli each ancilla measurement physically reads.

    Gate set (stabilizer memories): the only two-qubit unitaries are CX and
    CZ, and ancillas may also take the diagonal phase gates I/X/Y/Z/S/S_DAG
    (the Y-factor phase correction); a data
    qubit (index < n) appears only as the TARGET of an ancilla-controlled CX
    or in a CZ with an ancilla, never in a data-data gate, and is never
    measured.  A data qubit is reset (R or RX) only before any gate
    touches it: the preparation layer.  So after preparation the data only
    ever receives Paulis conditioned on ancillas, and its frame is never
    rotated.

    Each measurement's operator is derived by Heisenberg back-propagation,
    not read off gate labels (PR 10582 red team: an ancilla reset in |0>
    that controls CX/CZ onto the data reads nothing, yet a label walk
    credited it with the full stabilizer).  Starting from Z (M) or X (MX)
    on the measured ancilla, the Pauli is conjugated backwards through every
    CX/CZ until that ancilla's own most recent reset.  Each reset met on the
    way (the measured ancilla's, a flag's) must stabilize the component it
    removes: Z (or I) at an R, X (or I) at an RX, the circuit start counting
    as R on every qubit; any other component makes the record random or
    reset-fed, and is refused.  A measurement of another qubit inside the
    walk's support must commute with it: it fixes that component, and the
    record then reads the rest XOR the earlier record (the prep check of a
    reused gadget ancilla); an anticommuting one is refused.
    At the ancilla's reset, the Pauli must have no support off the data; its
    data part is the operator the record measures, on the data at that
    time.  Returns (records, errors): one (qubit, basis, vec, fresh) per
    measurement target in circuit order, where vec is the 2n vector the
    record reads and fresh is its own data part before the XOR with the
    earlier records it depends on (None for both when refused).  A record
    with fresh == 0 reads no data since those records: a reread
    (PR 10582 review), never a new syndrome measurement.  Each record also
    carries touch, the earliest op position at which a data coupling acts
    on its Pauli, over the record and every record it depends on (None if
    none does), and pos, its own op position.  Before touch the record is
    sensitive to data errors exactly through vec; after it, only partly or
    not at all, however late the record itself is measured.
    """
    errs = []
    ops = []  # flattened op list: (kind, payload)
    touched = set()  # data qubits a gate has acted on
    for inst in skel.flattened():
        name = inst.name
        qs = [t.value for t in inst.targets_copy() if t.is_qubit_target]
        if name in ct.MEASURES:
            for q in qs:
                ops.append(("M", (q, "X" if name == "MX" else "Z")))
        elif name in ct.RESET_FLIP:
            for q in qs:
                if q < n and q in touched:
                    errs.append(
                        f"stabilizer memory resets data qubit {q} after a gate acted on it; "
                        "data is reset only in the preparation layer"
                    )
                ops.append(("R", (q, "X" if name == "RX" else "Z")))
        elif name in ct.ANNOTATIONS:
            continue
        elif name in ("CX", "CZ"):
            for i in range(0, len(qs), 2):
                a, b = qs[i], qs[i + 1]
                if a < n and b < n:
                    errs.append(f"stabilizer memory has a data-data gate {name} on {a}, {b}")
                elif name == "CX" and a < n:
                    errs.append(
                        f"stabilizer gadget CX {a} {b} has data qubit {a} as control; "
                        "a gadget couples to the data only as the CX control or through CZ"
                    )
                touched.update(x for x in (a, b) if x < n)
                ops.append((name, (a, b)))
        elif name in _ANCILLA_PHASE_GATES:
            data = [q for q in qs if q < n]
            if data:
                errs.append(
                    f"stabilizer memory applies {name} to data qubit {data[0]}; phase gates act on ancillas only"
                )
            if name in ("S", "S_DAG"):
                for q in qs:
                    ops.append(("S", q))
            # I, X, Y, Z only flip signs, which the binding does not read
        else:
            errs.append(
                f"stabilizer memory uses {name}; its gadget gate set is CX and CZ, with "
                "I/X/Y/Z/S/S_DAG on ancillas (plus R, RX, M, MX and annotations)"
            )
    if errs:
        return [], sorted(set(errs), key=errs.index)

    last_reset = {}
    records = []
    rec_at = {}  # op position of a measurement -> its record index
    for pos, (kind, payload) in enumerate(ops):
        if kind == "M":
            rec_at[pos] = len(records)
        if kind == "R":
            last_reset[payload[0]] = pos
            continue
        if kind != "M":
            continue
        q, basis = payload
        if q < n:
            errs.append(f"stabilizer memory measures data qubit {q}; gadget readout must not measure data qubits")
            records.append((q, basis, None, None, None, pos))
            continue
        stop = last_reset.get(q, -1)
        # sparse Pauli: qubit -> [x, z]
        P = {q: [1, 0] if basis == "X" else [0, 1]}
        deps = []
        bad = None
        touch = None  # earliest op position where a data coupling acts on the Pauli
        for j in range(pos - 1, stop - 1, -1):
            k2, pl = ops[j]
            if k2 == "CX":
                c, t = pl
                pc, pt = P.get(c), P.get(t)
                if pc is None and pt is None:
                    continue
                pc = pc or [0, 0]
                pt = pt or [0, 0]
                # CX: X_c -> X_c X_t, Z_t -> Z_c Z_t (self-inverse)
                old = (pc, pt)
                pt = [pt[0] ^ pc[0], pt[1]]
                pc = [pc[0], pc[1] ^ pt[1]]
                if t < n and (pc, pt) != old:
                    touch = j
                P[c], P[t] = pc, pt
            elif k2 == "CZ":
                a, b = pl
                pa, pb = P.get(a), P.get(b)
                if pa is None and pb is None:
                    continue
                pa = pa or [0, 0]
                pb = pb or [0, 0]
                # CZ: X_a -> X_a Z_b, X_b -> Z_a X_b
                new = ([pa[0], pa[1] ^ pb[0]], [pb[0], pb[1] ^ pa[0]])
                if min(a, b) < n and new != (pa, pb):
                    touch = j
                pa, pb = new
                P[a], P[b] = pa, pb
            elif k2 == "S":
                comp = P.get(pl)
                if comp is not None:
                    # S, S_DAG: X <-> Y, Z fixed (up to sign)
                    P[pl] = [comp[0], comp[1] ^ comp[0]]
            elif k2 == "R":
                r, rb = pl
                comp = P.pop(r, None)
                if comp is None or comp == [0, 0]:
                    continue
                if comp != ([1, 0] if rb == "X" else [0, 1]):
                    bad = (
                        f"measurement of ancilla {q} back-propagates to a {_PAULI_NAME[tuple(comp)]} "
                        f"on qubit {r} at its R{'X' if rb == 'X' else ''} reset: the record is not a "
                        "measurement of a data operator"
                    )
                    break
            elif k2 == "M":
                r, rb = pl
                comp = P.get(r)
                if comp is None or comp == [0, 0]:
                    continue
                if r < n or comp != ([1, 0] if rb == "X" else [0, 1]):
                    bad = f"measurement of ancilla {q} anticommutes with the earlier measurement of qubit {r}"
                    break
                # the earlier record fixes this component: this record
                # reads the rest XOR that record (a prep-checked gadget)
                del P[r]
                deps.append(rec_at[j])
            for key in [key for key, v in P.items() if v == [0, 0]]:
                del P[key]
        if bad is None and stop < 0:
            # circuit start: every qubit begins in |0>, an implicit R
            for r in list(P):
                if r >= n and P[r] not in ([0, 0], [0, 1]):
                    bad = f"measurement of ancilla {q} reaches the circuit start with X support on qubit {r}"
                    break
                if r >= n:
                    del P[r]
        if bad is None:
            off = sorted(r for r, v in P.items() if r >= n and v != [0, 0])
            if off:
                bad = (
                    f"measurement of ancilla {q} still has support on non-data qubits {off[:4]} "
                    "at its reset: not a measurement of a data operator"
                )
        if bad is not None:
            errs.append(bad)
            records.append((q, basis, None, None, None, pos))
            continue
        vec = np.zeros(2 * n, dtype=np.int8)
        for r, (x, z) in P.items():
            if r < n:
                vec[r], vec[n + r] = x, z
        fresh = vec.copy()
        for dj in deps:
            if records[dj][2] is None:
                bad = f"measurement of ancilla {q} depends on an earlier record that is not a data operator"
                break
            vec ^= records[dj][2]
            if records[dj][4] is not None:
                touch = records[dj][4] if touch is None else min(touch, records[dj][4])
        if bad is not None:
            errs.append(bad)
            records.append((q, basis, None, None, None, pos))
            continue
        records.append((q, basis, vec, fresh, touch, pos))
    return records, errs


def _stab_binding_errors(skel, basis, doc):
    """Bind a gadget memory to a general stabilizer entry (RFC step 3).

    The circuit must not measure data qubits.  A record is a fresh
    measurement of a stabilizer generator when its own data part (before
    the XOR with earlier records it depends on) is a nonzero operator in the
    row space of S and equals the record's effective operator, so those
    earlier records read nothing: a reread of an old syndrome earns no
    round.  Any spanning basis of S may be measured fresh each round, not
    only the rows of rref(S).  The storage interval ends at the earliest
    data coupling of any observable record or of a record it depends on
    (a logical readout reread later, or measured later than its coupling,
    still ends storage at that coupling): `rounds` is the largest t for
    which the operators freshly measured at least t times before that point
    span S (equivalently, some basis of S is measured fresh t times), and
    the declaration must equal it, so a logical readout moved early,
    rereading old syndromes, or deferring the readout measurement shortens
    the credited memory rather than passing it.  Consecutive fresh
    measurements of the same operator need a comparison detector, and the
    fresh operators after the last observable record must span S (the
    trailing round); each observable's effective operator (the XOR of its
    records' derived Paulis) must be a nontrivial logical independent
    modulo S, with a repeat measurement covered by a detector.  Fault
    tolerance beyond this binding (hooks, prep faults) is judged by the DEM
    lint and witness checks, exactly as for CSS memories.
    """
    n, k = doc["n"], doc["k"]
    A, B = stabilizer_matrices(doc)
    S = np.concatenate([A, B], axis=1)
    SL = np.concatenate([B, A], axis=1)
    R, piv = gf2.rref(S)
    r = len(piv)
    flat = skel.flattened()
    meas, detectors, observables = _resolve_records(flat)
    errs = []
    meta = {}
    total_q = flat.num_qubits
    meta["total_qubits"] = total_q
    meta["ancillas"] = total_q - n
    if total_q <= n:
        errs.append(
            f"circuit uses {total_q} qubits; a memory experiment for n={n} "
            f"needs data 0..{n - 1} plus ancillas above them"
        )
        return errs, meta
    anc_coords = (doc.get("circuit") or {}).get("ancilla_coordinates")
    if anc_coords is not None and len(anc_coords) != total_q - n:
        errs.append(
            f"ancilla_coordinates has {len(anc_coords)} entries but the circuit uses {total_q - n} non-data qubits"
        )
    records, parse_errs = _gadget_records(skel, n)
    errs += parse_errs[:4]
    if parse_errs and not records:
        return errs, meta
    if len(records) != len(meas):
        errs.append(
            f"measurement bookkeeping mismatch: {len(records)} gadget records vs {len(meas)} resolved measurements"
        )
        return errs, meta
    meta["ancillas_measured"] = len({rec[0] for rec in records if rec[0] >= n})
    det_sets = [set(d) for d in detectors]

    def effective(idxs):
        vec = np.zeros(2 * n, dtype=np.int8)
        for i in idxs:
            v = records[i][2]
            if v is not None:
                vec = (vec + v) % 2
        return vec

    obs_recs = [i for idxs in observables.values() for i in idxs]
    obs_max = max(obs_recs, default=-1)
    # Storage ends where the observables first couple to the data, over
    # their records and every record those depend on (PR 10582 review: a
    # late reread or a deferred measurement carries an early coupling).
    touches = [records[i][4] for i in obs_recs if records[i][4] is not None]
    cutoff = min(touches) if touches else min((records[i][5] for i in obs_recs), default=None)
    # Fresh stabilizer measurements, grouped by the operator they read.  The
    # verifier credits any basis of S, not only the rows of rref(S): the
    # submitted sparse checks are a valid syndrome extraction basis and much
    # smaller circuits than the dense RREF rows.
    groups = {}
    for i, rec in enumerate(records):
        fresh = rec[3]
        if fresh is None or not np.array_equal(rec[2], fresh):
            continue
        if not fresh.any() or not gf2.in_rowspace_rref(fresh, R, piv):
            continue
        key = fresh.tobytes()
        if key in groups:
            groups[key][1].append(i)
        else:
            groups[key] = (fresh, [i])

    def span_rref(vectors):
        if not vectors:
            return np.zeros((0, 2 * n), dtype=np.int8), []
        return gf2.rref(np.array(vectors, dtype=np.int8))

    def span_add(basis, vec):
        w = np.asarray(vec, dtype=np.int8).copy()
        for p in sorted(basis):
            if w[p]:
                w ^= basis[p]
        nz = np.flatnonzero(w)
        if not nz.size:
            return False
        basis[int(nz[0])] = w
        return True

    counts = {
        key: sum(1 for i in recs if cutoff is None or records[i][5] < cutoff) for key, (_vec, recs) in groups.items()
    }
    rounds_measured = 0
    if r:
        basis = {}
        ordered = sorted(groups, key=lambda key: counts[key], reverse=True)
        pos = 0
        while pos < len(ordered):
            c = counts[ordered[pos]]
            if c <= 0:
                break
            while pos < len(ordered) and counts[ordered[pos]] == c:
                span_add(basis, groups[ordered[pos]][0])
                pos += 1
            if len(basis) == r:
                rounds_measured = c
                break
    meta["rounds_measured"] = rounds_measured
    declared = (doc.get("circuit") or {}).get("rounds")
    if declared is not None and rounds_measured != declared:
        errs.append(
            f"declared rounds={declared} but the circuit performs {rounds_measured} "
            "(fresh measurements of every stabilizer generator completed before the "
            "observables first couple to the data)"
        )
    declared_rounds = int(declared) if isinstance(declared, int) and not isinstance(declared, bool) else rounds_measured
    if declared_rounds > 0:
        stored_vectors = [groups[key][0] for key in groups if counts[key] >= declared_rounds]
        SR, spiv = span_rref(stored_vectors)
        for gi, grow in enumerate(R):
            if not gf2.in_rowspace_rref(grow, SR, spiv):
                errs.append(
                    f"stabilizer generator {gi} (support {sorted(np.flatnonzero(grow[:n] | grow[n:]).tolist())}) "
                    f"is freshly measured fewer than the declared {declared_rounds} rounds "
                    "before the observables first couple to the data"
                )
    for key, (vec, recs) in groups.items():
        for a, b in zip(recs, recs[1:]):
            if not any(ds == {a, b} for ds in det_sets):
                support = sorted(np.flatnonzero(vec[:n] | vec[n:]).tolist())
                errs.append(
                    f"no comparison detector between consecutive fresh measurements of "
                    f"stabilizer generator (support {support})"
                )
                break
    if r:
        trailing_vectors = [groups[key][0] for key in groups if groups[key][1][-1] > obs_max]
        TR, tpiv = span_rref(trailing_vectors)
        for gi, grow in enumerate(R):
            if not gf2.in_rowspace_rref(grow, TR, tpiv):
                errs.append(f"stabilizer generator {gi} has no trailing measurement after the logical readout gadgets")
    if sorted(observables) != list(range(k)):
        errs.append(
            f"circuit includes observables {sorted(observables)}; a memory experiment must include exactly 0..{k - 1}"
        )
    obs_paulis = []
    for j in sorted(observables):
        op = effective(observables[j])
        obs_paulis.append(op)
        if (SL @ op % 2).any():
            errs.append(f"observable {j} does not commute with every stabilizer: not a logical operator")
        elif gf2.in_rowspace(op, S):
            errs.append(f"observable {j} is a product of declared stabilizers: trivial, protects nothing")
    meta["obs_paulis"] = [row.tolist() for row in obs_paulis]
    if len(observables) == k and len(obs_paulis) == k and not errs:
        joint = gf2.rank(np.vstack([S, np.array(obs_paulis, dtype=np.int8)]))
        if joint != gf2.rank(S) + k:
            errs.append("the k observables are not independent modulo the declared stabilizers")
    for j in sorted(observables):
        if j >= len(obs_paulis):
            continue
        want = obs_paulis[j]
        covered = False
        for ds in det_sets:
            extra = ds - set(observables[j])
            if set(observables[j]) < ds and len(extra) == 2 and np.array_equal(effective(sorted(extra)), want):
                covered = True
                break
        if not covered:
            errs.append(f"observable {j} has no repeat measurement detector covering its effective operator")
    return errs, meta


def _binding_errors(skel, basis, doc):
    """RFC step 3: [] plus display metadata iff the circuit is a memory
    experiment OF THIS CODE in this basis. Anchors: data qubits are 0..n-1,
    read out transversally in the protected basis after the last ancilla
    measurement; the k observables are independent declared-basis logicals on
    that readout; every closure detector's data support is a declared check
    row and every row appears; the declared round count is the maximum number
    of times any single qubit is measured mid-circuit (ancilla reuse -- the
    standard extraction shape; a gadget outside it needs a spec extension).
    """
    if _is_stabilizer_doc(doc):
        return _stab_binding_errors(skel, basis, doc)
    n, k = doc["n"], doc["k"]
    HX = _matrix(doc["checks"]["X"], n)
    HZ = _matrix(doc["checks"]["Z"], n)
    own_H, opp_H = (HZ, HX) if basis == "Z" else (HX, HZ)
    flat = skel.flattened()
    meas, detectors, observables = _resolve_records(flat)
    errs = []
    meta = {}

    total_q = flat.num_qubits
    meta["total_qubits"] = total_q
    meta["ancillas"] = total_q - n
    if total_q <= n:
        errs.append(
            f"circuit uses {total_q} qubits; a memory experiment for "
            f"n={n} needs data 0..{n - 1} plus ancillas above them"
        )
        return errs, meta
    anc_coords = (doc.get("circuit") or {}).get("ancilla_coordinates")
    if anc_coords is not None and len(anc_coords) != total_q - n:
        errs.append(
            f"ancilla_coordinates has {len(anc_coords)} entries but the circuit uses {total_q - n} non-data qubits"
        )

    last_anc = max((i for i, (q, _) in enumerate(meas) if q >= n), default=-1)
    final = list(range(last_anc + 1, len(meas)))
    final_qubits = [meas[i][0] for i in final]
    if sorted(final_qubits) != list(range(n)):
        errs.append(
            "final transversal readout after the last ancilla "
            "measurement must measure each data qubit 0..n-1 exactly "
            "once"
        )
        return errs, meta
    want_readout = SIDE_READOUT[basis]
    bad_basis = [meas[i][1] for i in final if meas[i][1] != want_readout]
    if bad_basis:
        errs.append(f"final readout must be {want_readout} for a {basis}-basis memory; found {sorted(set(bad_basis))}")

    rounds_measured = max(Counter(meas[i][0] for i in range(last_anc + 1)).values(), default=0)
    meta["rounds_measured"] = rounds_measured
    declared = (doc.get("circuit") or {}).get("rounds")
    if declared is not None and rounds_measured != declared:
        errs.append(
            f"declared rounds={declared} but the circuit performs "
            f"{rounds_measured} (max mid-circuit measurements of any "
            f"single qubit)"
        )

    final_set = set(final)
    if sorted(observables) != list(range(k)):
        errs.append(
            f"circuit includes observables {sorted(observables)}; a memory experiment must include exactly 0..{k - 1}"
        )
    V = np.zeros((len(observables), n), dtype=np.int8)
    for row, j in enumerate(sorted(observables)):
        recs = observables[j]
        if len(set(recs)) != len(recs) or not set(recs) <= final_set:
            errs.append(f"observable {j} must be a product of distinct final-readout measurements")
            continue
        for i in recs:
            V[row, meas[i][0]] = 1
        if not gf2.commutes(V[row], opp_H):
            errs.append(
                f"observable {j} does not commute with the declared "
                f"{'X' if basis == 'Z' else 'Z'} checks: not a "
                f"{basis}-type logical of this code"
            )
        elif gf2.in_rowspace(V[row], own_H):
            errs.append(f"observable {j} is a product of declared {basis} stabilizers: trivial, protects nothing")
    if len(observables) == k and not errs:
        joint = gf2.rank(np.vstack([own_H, V]))
        if joint != gf2.rank(own_H) + k:
            errs.append(f"the {k} observables are not independent modulo the declared {basis} stabilizers")

    closure = [ds for ds in detectors if any(i in final_set for i in ds)]
    got = Counter(frozenset(meas[i][0] for i in ds if i in final_set) for ds in closure)
    want = Counter(frozenset(int(q) for q in np.flatnonzero(row)) for row in own_H)
    if got != want:
        missing = list(want - got)
        extra = list(got - want)
        errs.append(
            f"closure-detector data supports must match the declared "
            f"{basis}-check rows exactly; "
            f"missing {sorted(map(sorted, missing))[:3]}, "
            f"unexpected {sorted(map(sorted, extra))[:3]}"
        )
    return errs, meta


def verify_circuit(doc, circuits_dir):
    """Full fast-path verdict for a submission's circuit block. Returns a
    report dict shaped like qldpc_verify's; report['ok'] is the verdict.
    """
    report = {"name": doc.get("name"), "checks": [], "ok": True, "computed": {}, "earned_d_circ": {}}

    def record(label, ok, detail=""):
        report["checks"].append({"check": label, "ok": bool(ok), "detail": detail})
        if not ok:
            report["ok"] = False

    cb = doc.get("circuit")
    if not cb:
        record("circuit_block_present", False, "submission declares no circuit tier")
        return report

    record(
        "stim_version_pinned",
        cb["stim_version"] == stim.__version__,
        f"declared {cb['stim_version']}, pinned verifier stack runs {stim.__version__}",
    )
    d = doc["distance"]["d"]
    record(
        "rounds_at_least_d",
        cb["rounds"] >= d,
        f"rounds={cb['rounds']}, code distance d={d} (fewer rounds provably overestimate d_circ)",
    )

    n = doc["n"]
    record(
        "circuit_tier_blocklength",
        n <= MAX_CIRCUIT_N,
        f"n={n} (the circuit tier covers n <= {MAX_CIRCUIT_N}; see MAX_CIRCUIT_N for the decision)",
    )
    if n > MAX_CIRCUIT_N:
        return report
    for side in ("X", "Z"):
        claim = cb["d_circ"][side]
        base = os.path.join(circuits_dir, SIDE_FILES[side])
        try:
            if os.path.getsize(base + ".stim") > MAX_CIRCUIT_FILE_BYTES:
                raise ValueError(f"{base + '.stim'} exceeds {MAX_CIRCUIT_FILE_BYTES} bytes")
            circuit = stim.Circuit(open(base + ".stim").read())
            # The .dem is derived from the .stim (strategy: stop committing
            # derived DEMs). If a legacy .dem is present, still verify it
            # matches the re-derivation; otherwise derive and proceed.
            committed = None
            dem_path = base + ".dem"
            if os.path.exists(dem_path):
                if os.path.getsize(dem_path) > MAX_CIRCUIT_FILE_BYTES:
                    raise ValueError(f"{dem_path} exceeds {MAX_CIRCUIT_FILE_BYTES} bytes")
                committed = stim.DetectorErrorModel(open(dem_path).read())
        except Exception as e:
            record(f"{side}_circuit_files", False, f"{type(e).__name__}: {e}")
            continue
        record(
            f"{side}_circuit_files",
            True,
            f"{os.path.relpath(base, os.path.dirname(circuits_dir))}.stim" + (".dem" if committed is not None else ""),
        )

        skel = ct.strip_noise(circuit)
        try:  # step 1: validity
            skel.detector_error_model()
            valid = skel.num_detectors > 0
            record(
                f"{side}_detectors_deterministic",
                valid,
                f"{skel.num_detectors} deterministic detectors" if valid else "circuit defines no detectors",
            )
        except Exception as e:
            record(f"{side}_detectors_deterministic", False, str(e))
            continue

        nerrs = ct.noise_recipe_errors(circuit, n)  # step 2: noise recipe
        record(
            f"{side}_noise_recipe_canonical",
            not nerrs,
            "; ".join(nerrs) or f"canonical placement at reference rate {ct.P_REF}",
        )

        berrs, meta = _binding_errors(skel, side, doc)  # step 3: code binding
        record(
            f"{side}_code_binding",
            not berrs,
            "; ".join(berrs[:4]) or "k observables, checks, and rounds bound to the declared code",
        )

        derived = ct.derive_dem(circuit)  # step 5: witness
        record(
            f"{side}_dem_within_budget",
            derived.num_errors <= MAX_DEM_MECHANISMS,
            f"{derived.num_errors} mechanisms (cap {MAX_DEM_MECHANISMS}: "
            f"verification-budget rule; the refutation gate must be able "
            f"to search this DEM)",
        )
        if derived.num_errors > MAX_DEM_MECHANISMS:
            continue
        if committed is not None:
            dem_match = ct.dem_matches(derived, committed)
            record(
                f"{side}_dem_reproduces",
                dem_match,
                "committed .dem re-derives mechanism-for-mechanism (exact "
                "structure and order; probabilities to float tolerance)"
                if dem_match
                else "committed .dem differs from the pinned re-derivation -- "
                "regenerate it with the pinned stim version",
            )
            if not dem_match:
                continue
        else:
            record(f"{side}_dem_reproduces", True, "no committed .dem; DEM derived from .stim")
        # step 5.5 (issue #690): structural integrity of the derived DEM,
        # the substrate every downstream consumer (witness check, refutation
        # gate, measured-rate decoder prior) takes on faith. Deterministic
        # linear scans; a malformed model fails here rather than corrupting
        # a later verdict silently.
        # One walk over the mechanisms serves both the lint and the witness
        # check; each used to make its own (issue #5409).
        cols = ct.dem_columns(derived)
        lint = ct.dem_lint(derived, cols)
        record(
            f"{side}_dem_structure",
            not lint,
            "; ".join(lint) or "detectability, observable coverage and probability bounds all hold",
        )
        if lint:
            continue
        werrs = ct.witness_errors(derived, claim["witness"], claim["value"], cols)
        cap = basis_cap(doc, side)
        if claim["value"] > cap:
            if _is_stabilizer_doc(doc):
                werrs.append(
                    f"claimed d_circ {claim['value']} exceeds the Pauli distance d={cap}: "
                    f"the tier is penalty-only, clamp the claim to {cap}"
                )
            else:
                werrs.append(
                    f"claimed d_circ {claim['value']} exceeds "
                    f"d_{OPPOSITE[side]}={cap}, the distance of the "
                    f"logical the {side} memory protects: the tier is "
                    f"penalty-only, clamp the claim to {cap}"
                )
        record(
            f"{side}_witness_valid",
            not werrs,
            "; ".join(werrs) or f"weight-{claim['value']} undetected logical fault set confirmed in GF(2)",
        )

        meta.update(mechanisms=derived.num_errors, detectors=derived.num_detectors)
        report["computed"][side] = meta
        side_checks = [c for c in report["checks"] if c["check"].startswith(f"{side}_")]
        if all(c["ok"] for c in side_checks):
            report["earned_d_circ"][side] = {"value": claim["value"], "tier": "upper_bound"}

    if _is_stabilizer_doc(doc) and all("obs_paulis" in (report["computed"].get(s) or {}) for s in ("X", "Z")):
        # A gadget memory's basis is a label, not a readout basis: nothing
        # else stops both files reading the same logicals (or the same
        # file twice), and a fault equivalent to an unread logical then
        # flips no observable.  Together the two memories must read every
        # logical class: rank(S + obs_X + obs_Z) = rank(S) + 2k.
        A, B = stabilizer_matrices(doc)
        S = np.concatenate([A, B], axis=1)
        obs = []
        for s in ("X", "Z"):
            rows = report["computed"][s]["obs_paulis"]
            obs.append(np.array(rows, dtype=np.int8).reshape(-1, 2 * n))
        joint = gf2.rank(np.vstack([S] + obs))
        want = gf2.rank(S) + 2 * doc["k"]
        record(
            "memories_span_logicals",
            joint == want,
            f"the X and Z memory observables span {joint - gf2.rank(S)} of the 2k={2 * doc['k']} "
            "logical dimensions modulo S"
            + (
                ""
                if joint == want
                else ": the memories must read complementary logicals (e.g. a pure-X and a pure-Z frame)"
            ),
        )
        if joint != want:
            report["earned_d_circ"].pop("X", None)
            report["earned_d_circ"].pop("Z", None)
    if {"X", "Z"} <= set(report["earned_d_circ"]) and report["checks"][0]["ok"] and report["checks"][1]["ok"]:
        report["earned_d_circ"]["d_circ"] = {
            "value": min(report["earned_d_circ"][s]["value"] for s in ("X", "Z")),
            "tier": "upper_bound",
        }
    else:
        report["ok"] = False
    return report


def main(argv):
    if not 1 <= len(argv) <= 2:
        print("usage: python circuit_verify.py <submission.json> [circuits-dir]", file=sys.stderr)
        return 2
    path = argv[0]
    try:
        doc = json.load(open(path))
    except (OSError, json.JSONDecodeError) as e:
        print(f"could not load {path}: {e}", file=sys.stderr)
        return 2
    slug = os.path.splitext(os.path.basename(path))[0]
    circuits_dir = (
        argv[1] if len(argv) == 2 else os.path.join(os.path.dirname(os.path.abspath(path)), "..", "circuits", slug)
    )
    report = verify_circuit(doc, circuits_dir)
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
