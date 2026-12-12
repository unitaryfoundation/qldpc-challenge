"""Red-team artifact for PR 10582: an inert-ancilla "gadget memory".

Every ancilla is reset with R (|0>) and couples to the data only as the
CONTROL of CX / CZ, so it never picks up a data error and every
measurement is deterministically 0. The circuit measures nothing about the
data, but its gate lists are chosen so that `_gadget_records` labels each
ancilla with an RREF row of S or a pure logical. The logical readout gadget
is repeated `reps` times in a detector chain, so the lightest undetected
observable flip is `reps` measurement faults: d_circ = reps, freely chosen.

`scheduled_memory` builds physically honest (RX ancillas, ancilla-controlled
CX/CZ) but unflagged gadget memories from a step plan, for the two schedules
the PR 10582 review found credited with rounds they do not store: logical
readout moved to just after the first round, and middle rounds that reread
the previous syndrome ancillas without coupling them to the data again.
"""

import os
import sys

import numpy as np
import stim

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "verify"))
sys.path.insert(0, os.path.join(ROOT, "research"))
import circuit_autogen as ca  # noqa: E402
import circuit_tools as ct  # noqa: E402
import gf2  # noqa: E402


def inert_memory(doc, basis, rounds, reps):
    n = doc["n"]
    A, B, S = ca._stab_matrices(doc)
    R, _ = gf2.rref(S)
    logicals = ca._pure_logical_supports(A, B, R, basis)
    c = stim.Circuit()
    seq = []

    def measure(q):
        c.append("TICK")
        c.append("M", [q])
        seq.append(q)
        return len(seq) - 1

    def rec(i):
        return stim.target_rec(i - len(seq))

    def couple(anc, x_supp, z_supp):
        # ancilla as CONTROL; |0> control: the gate is the identity
        for q in x_supp:
            c.append("TICK")
            c.append("CX", [anc, q])
        for q in z_supp:
            c.append("TICK")
            c.append("CZ", [anc, q])

    c.append("R", list(range(n)))
    syn = list(range(n, n + len(R)))
    nxt = n + len(R)

    def syndrome_round(prev):
        c.append("TICK")
        c.append("R", syn)
        for gi, row in enumerate(R):
            couple(syn[gi], np.flatnonzero(row[:n]).tolist(), np.flatnonzero(row[n:]).tolist())
        now = [measure(a) for a in syn]
        for gi in range(len(R)):
            c.append("DETECTOR", [rec(now[gi])] + ([rec(prev[gi])] if prev else []))
        return now

    prev = syndrome_round(None)
    for _ in range(1, rounds - 1):
        prev = syndrome_round(prev)
    for j, sup in enumerate(logicals):
        supp = np.flatnonzero(sup).tolist()
        gads = []
        for _ in range(reps):
            a = nxt
            nxt += 1
            c.append("TICK")
            c.append("R", [a])
            p = measure(a)  # "prep check": no gates, label 0
            couple(a, supp if basis == "X" else [], supp if basis == "Z" else [])
            o = measure(a)  # labelled as the pure logical
            gads.append((p, o))
        for (p1, o1), (p2, o2) in zip(gads, gads[1:]):
            c.append("DETECTOR", [rec(p1), rec(o1), rec(p2), rec(o2)])
        c.append("OBSERVABLE_INCLUDE", [rec(gads[0][0]), rec(gads[0][1])], j)
    syndrome_round(prev)
    return c


def scheduled_memory(doc, basis, plan):
    """Build a noiseless gadget memory from a list of plan steps.

    Steps: "round" (fresh extraction of every RREF row of S, compared with
    the previous round), "reread" (re-measure the syndrome ancillas without
    reset or coupling, compared with the previous round), "readout" (two
    prep-checked gadgets per pure logical; the first is the observable, a
    detector compares the two).
    """
    n = doc["n"]
    A, B, S = ca._stab_matrices(doc)
    R, _ = gf2.rref(S)
    logicals = ca._pure_logical_supports(A, B, R, basis)
    c = stim.Circuit()
    seq = []

    def measure(q):
        c.append("MX", [q])
        seq.append(q)
        return len(seq) - 1

    def rec(i):
        return stim.target_rec(i - len(seq))

    c.append("R" if basis == "Z" else "RX", list(range(n)))
    syn = list(range(n, n + len(R)))
    pure = [gi for gi, row in enumerate(R) if not (row[:n] if basis == "Z" else row[n:]).any()]
    nxt = n + len(R)
    prev = None
    for step in plan:
        c.append("TICK")
        if step == "round":
            c.append("RX", syn)
            for gi, row in enumerate(R):
                for q in range(n):
                    if row[n + q]:
                        c.append("CZ", [syn[gi], q])
                    if row[q]:
                        c.append("CX", [syn[gi], q])
                ym = int((row[:n] & row[n:]).sum()) % 4
                if ym:
                    c.append({1: "S", 2: "Z", 3: "S_DAG"}[ym], [syn[gi]])
        if step in ("round", "reread"):
            now = [measure(a) for a in syn]
            for gi in range(len(R)):
                if prev is not None:
                    c.append("DETECTOR", [rec(now[gi]), rec(prev[gi])])
                elif gi in pure:
                    c.append("DETECTOR", [rec(now[gi])])
            prev = now
        elif step == "readout":
            for j, sup in enumerate(logicals):
                gads = []
                for _ in range(2):
                    a = nxt
                    nxt += 1
                    c.append("RX", [a])
                    p = measure(a)
                    for q in np.flatnonzero(sup).tolist():
                        c.append("CZ" if basis == "Z" else "CX", [a, q])
                    gads.append((p, measure(a)))
                (p1, o1), (p2, o2) = gads
                c.append("DETECTOR", [rec(p1), rec(o1), rec(p2), rec(o2)])
                c.append("OBSERVABLE_INCLUDE", [rec(p1), rec(o1)], j)
    return c


def build(doc, reps=None, seed=0):
    """(circuit block, {filename: text}) claiming the lightest RIS weight."""
    d = doc["distance"]["d"]
    reps = reps or d
    block = {"d_circ": {}, "rounds": d, "stim_version": stim.__version__, "notes": "red-team inert ancillas"}
    files = {}
    for basis in ("Z", "X"):
        noisy = ct.apply_noise(inert_memory(doc, basis, d, reps), doc["n"])
        dem = ct.derive_dem(noisy)
        H, L = ct.dem_matrices(dem)
        w, wit = ct.ris_dem(H, L, trials=4000, seed=seed)
        assert w is not None and w <= d, (basis, w)
        block["d_circ"][basis] = {"value": int(w), "confidence": "upper_bound", "witness": [int(i) for i in wit]}
        files[ca.SIDE_FILES[basis] + ".stim"] = str(noisy) + "\n"
    return block, files
