"""Compute and verify transversal-gate claims for board entries.

Issue #11082, proposal 1: verified transversal gates are non-ranking code
facts. This is the gate counterpart of `research/circuit_backfill.py`: for a
CSS entry that already carries a circuit block, it builds an explicit
symplectic logical basis when the entry has none, computes the `H`, `S`, and
block-to-block `CX` logical actions when the code permits them, verifies the
claims with `verify/transversal_gates.py` and the document schema, and writes
the canonical `codes/<slug>.json` only after it passes.

    python research/gate_backfill.py 7-1-3 4-2-2 --by @yourhandle
    python research/gate_backfill.py 7-1-3 --by @yourhandle --gates S CX
    python research/gate_backfill.py 7-1-3 --by @yourhandle --dry-run

Applicability (checked from the check matrices, then by the verifier):
  * H requires a self-dual CSS code (rowspace(H_X) == rowspace(H_Z));
  * S requires every X-check to have weight 0 mod 4 and a non-trivial action;
  * block-to-block CX is valid for any CSS code.
Not every eligible CSS code has all three gates; an inapplicable requested
gate is reported in `skipped` and left out, never guessed. Existing
`circuit.logicals` and `circuit.gates` claims are preserved; only missing
gate types are appended. If `circuit.contributed_by` exists, missing `--by`
handles are appended with the existing date, method, and entries unchanged;
otherwise a new `contributed_by` block is added.
"""

import argparse
import copy
import datetime
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in ("verify", "research"):
    if os.path.join(_ROOT, _p) not in sys.path:
        sys.path.insert(0, os.path.join(_ROOT, _p))

import check_codes_format  # noqa: E402
import qldpc_verify  # noqa: E402
import transversal_gates  # noqa: E402

GATE_TYPES = ("H", "S", "CX")
GATE_NAMES = {"H": "logical Hadamard", "S": "logical phase", "CX": "block-to-block logical CX"}
DEFAULT_METHOD = (
    "transversal-gate claims computed from the code's check matrices with an explicit "
    "symplectic logical basis and verified by verify/transversal_gates.py"
)


# ---------------------------------------------------------------------------
# GF(2) basis helpers (bitset rows, enough for the board's gate claims)
# ---------------------------------------------------------------------------


def _rref_rows(rows, n):
    rows = [r for r in rows if r]
    pivots = []
    r, m = 0, len(rows)
    for c in range(n):
        bit = 1 << c
        sel = next((i for i in range(r, m) if rows[i] & bit), None)
        if sel is None:
            continue
        rows[r], rows[sel] = rows[sel], rows[r]
        pr = rows[r]
        for j in range(m):
            if j != r and (rows[j] & bit):
                rows[j] ^= pr
        pivots.append(c)
        r += 1
        if r == m:
            break
    return rows[:r], pivots


def _kernel_basis(rows, n):
    R, piv = _rref_rows(rows, n)
    pivots = set(piv)
    out = []
    for free in range(n):
        if free in pivots:
            continue
        v = 1 << free
        for row, p in zip(R, piv):
            if (row >> free) & 1:
                v |= 1 << p
        out.append(v)
    return out


def _span_basis(rows):
    basis = {}
    for row in rows:
        x = row
        while x:
            p = x.bit_length() - 1
            if p in basis:
                x ^= basis[p]
            else:
                basis[p] = x
                break
    return basis


def _reduce_span(basis, v):
    x = v
    for p in sorted(basis, reverse=True):
        if (x >> p) & 1:
            x ^= basis[p]
    return x


def _quotient_logical_basis(H_opp, H_same, n, k):
    same = _span_basis(_rref_rows(H_same, n)[0])
    logical = {}
    out = []
    for v in _kernel_basis(H_opp, n):
        x = _reduce_span(same, v)
        if not x:
            continue
        y = x
        for p in sorted(logical, reverse=True):
            if (y >> p) & 1:
                y ^= logical[p]
        if y:
            logical[y.bit_length() - 1] = y
            out.append(y)
    if len(out) != k:
        raise ValueError(f"got {len(out)} logical classes, expected k={k}")
    return out


def _pairing_inverse(bx, bz, k):
    P = []
    for i in range(k):
        row = 0
        for j in range(k):
            if (bx[i] & bz[j]).bit_count() & 1:
                row |= 1 << j
        P.append(row)
    A = [1 << i for i in range(k)]
    for c in range(k):
        bit = 1 << c
        sel = next((i for i in range(c, k) if P[i] & bit), None)
        if sel is None:
            raise ValueError("logical pairing matrix is singular")
        if sel != c:
            P[c], P[sel] = P[sel], P[c]
            A[c], A[sel] = A[sel], A[c]
        for j in range(k):
            if j != c and (P[j] & bit):
                P[j] ^= P[c]
                A[j] ^= A[c]
    return A


def _combo(rows, coeff):
    v, c = 0, coeff
    while c:
        lsb = c & -c
        v ^= rows[lsb.bit_length() - 1]
        c ^= lsb
    return v


def _supports(v, n):
    return [i for i in range(n) if (v >> i) & 1]


def _labels(prefix, coeff):
    out, c = [], coeff
    while c:
        lsb = c & -c
        out.append(f"{prefix}{lsb.bit_length() - 1}")
        c ^= lsb
    return out


def _rows_bits(rows):
    return [sum(1 << q for q in row) for row in rows]


def _rowspace_equal(a, b, n):
    ra, _ = _rref_rows(a, n)
    rb, _ = _rref_rows(b, n)
    sa, sb = _span_basis(ra), _span_basis(rb)
    return all(_reduce_span(sb, r) == 0 for r in ra) and all(_reduce_span(sa, r) == 0 for r in rb)


def _from_logicals(logicals, k):
    if not isinstance(logicals, dict) or len(logicals.get("X") or []) != k or len(logicals.get("Z") or []) != k:
        raise ValueError("existing circuit.logicals does not have k operators per side")
    lx = [sum(1 << q for q in sup) for sup in logicals["X"]]
    lz = [sum(1 << q for q in sup) for sup in logicals["Z"]]
    return lx, lz


def _new_logicals(doc):
    n, k = doc["n"], doc["k"]
    hx, hz = _rows_bits(doc["checks"]["X"]), _rows_bits(doc["checks"]["Z"])
    bz = _quotient_logical_basis(hx, hz, n, k)
    bx = _quotient_logical_basis(hz, hx, n, k)
    A = _pairing_inverse(bx, bz, k)
    lx = [_combo(bx, A[i]) for i in range(k)]
    return lx, bz


def _h_action(lx, lz, k):
    action = {}
    for i in range(k):
        cx = sum((1 << j) for j in range(k) if (lx[i] & lx[j]).bit_count() & 1)
        cz = sum((1 << j) for j in range(k) if (lz[i] & lz[j]).bit_count() & 1)
        px, pz = _labels("Z", cx), _labels("X", cz)
        if px:
            action[f"X{i}"] = px
        if pz:
            action[f"Z{i}"] = pz
    return action


def _s_action(lx, k):
    action = {}
    for i in range(k):
        coeff = sum((1 << j) for j in range(k) if (lx[i] & lx[j]).bit_count() & 1)
        if coeff:
            action[f"X{i}"] = [f"X{i}"] + _labels("Z", coeff)
    return action


def _cx_action(k):
    action = {}
    for i in range(k):
        action[f"X{i}"] = [f"X{i}", f"X{i}'"]
        action[f"Z{i}'"] = [f"Z{i}", f"Z{i}'"]
    return action


def compute_claims(doc, gates=GATE_TYPES):
    """Return (logicals, all_gates, added_types, skipped) for one CSS doc.

    Existing logicals / gate claims are preserved. Each requested gate type
    absent from the entry is added only when it applies and verifies; a gate
    that is inapplicable is returned in skipped rather than guessed.
    """
    circ = doc.get("circuit") or {}
    n, k = doc["n"], doc["k"]
    if circ.get("logicals"):
        lx, lz = _from_logicals(circ["logicals"], k)
        logicals = copy.deepcopy(circ["logicals"])
    else:
        lx, lz = _new_logicals(doc)
        logicals = {"X": [_supports(v, n) for v in lx], "Z": [_supports(v, n) for v in lz]}
    existing = list(circ.get("gates") or [])
    present = {g.get("gate") for g in existing}
    hx_bits, hz_bits = _rows_bits(doc["checks"]["X"]), _rows_bits(doc["checks"]["Z"])
    added, skipped, new_gates = [], [], []

    for gate in gates:
        if gate not in GATE_TYPES:
            skipped.append([gate, "unsupported gate type (choose from H, S, CX)"])
            continue
        if gate in present:
            skipped.append([gate, "already claimed"])
            continue
        if gate == "H":
            if not _rowspace_equal(hx_bits, hz_bits, n):
                skipped.append([gate, "not a self-dual CSS code (rowspace(H_X) != rowspace(H_Z))"])
                continue
            action = _h_action(lx, lz, k)
        elif gate == "S":
            if any(len(row) % 4 for row in doc["checks"]["X"]):
                skipped.append([gate, "some X-check has weight not 0 mod 4 (S phase condition)"])
                continue
            action = _s_action(lx, k)
            if not action:
                skipped.append([gate, "S acts trivially on the logicals"])
                continue
        else:
            action = _cx_action(k)
        if not action:
            skipped.append([gate, "acts trivially on the logicals"])
            continue
        new_gates.append({"gate": gate, "name": GATE_NAMES[gate], "logical_action": action})
        added.append(gate)

    return logicals, existing + new_gates, added, skipped


def _verify_gate_block(doc, logicals, gates):
    trial = copy.deepcopy(doc)
    trial.setdefault("circuit", {})
    trial["circuit"]["logicals"] = logicals
    trial["circuit"]["gates"] = gates
    serrs = qldpc_verify.structure_errors(trial)
    if serrs:
        return [f"structure: {e}" for e in serrs[:4]]
    n = trial["n"]
    hx = qldpc_verify._matrix(trial["checks"]["X"], n)
    hz = qldpc_verify._matrix(trial["checks"]["Z"], n)
    checks, _ = transversal_gates.verify_gates(trial, hx, hz)
    return [f"{label}: {detail}" for label, ok, detail in checks if not ok]


def _credit_contributor(circuit, by, method):
    """Return circuit block with the requested handles credited if missing."""
    cb = circuit.get("contributed_by")
    if cb is None:
        circuit["contributed_by"] = {
            "by": list(by),
            "date": datetime.date.today().isoformat(),
            "method": method,
        }
        return
    existing = {str(h).lstrip("@").lower() for h in (cb.get("by") or [])}
    add = [h for h in by if str(h).lstrip("@").lower() not in existing]
    if add:
        updated = dict(cb)
        updated["by"] = list(cb.get("by") or []) + add
        circuit["contributed_by"] = updated


def backfill_one(slug, *, by, gates=GATE_TYPES, method=None, write=True, root=_ROOT):
    """Compute, verify and optionally write gate claims for one entry."""
    code_path = os.path.join(root, "codes", f"{slug}.json")
    with open(code_path, encoding="utf-8") as f:
        doc = json.load(f)
    if doc.get("code_type", "CSS") != "CSS":
        return {"slug": slug, "status": "not_css", "detail": "transversal gate claims are CSS-only"}
    if not isinstance(doc.get("circuit"), dict):
        return {
            "slug": slug,
            "status": "no_circuit",
            "detail": "transversal gate claims currently require a committed circuit block",
        }
    logicals, all_gates, added, skipped = compute_claims(doc, gates)
    if not added:
        status = "has_gates" if all(reason == "already claimed" for _, reason in skipped) else "unavailable"
        return {"slug": slug, "status": status, "skipped": skipped}
    new = copy.deepcopy(doc)
    new["circuit"]["logicals"] = logicals
    new["circuit"]["gates"] = all_gates
    _credit_contributor(new["circuit"], by, method or DEFAULT_METHOD)
    problems = _verify_gate_block(new, logicals, all_gates)
    if problems:
        return {"slug": slug, "status": "failed", "detail": "; ".join(problems[:4])}
    rec = {"slug": slug, "status": "verified", "added": added, "skipped": skipped}
    if write:
        with open(code_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(check_codes_format.canonical(new))
        rec["wrote"] = os.path.relpath(code_path, root)
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("slugs", nargs="+")
    ap.add_argument("--by", nargs="+", required=True, help="@handles credited on the circuit block")
    ap.add_argument("--gates", nargs="+", choices=GATE_TYPES, default=list(GATE_TYPES))
    ap.add_argument("--method", default=None, help="method text when a new contributed_by block is created")
    ap.add_argument("--dry-run", action="store_true", help="compute and verify, write nothing")
    a = ap.parse_args(argv)
    out = []
    for slug in a.slugs:
        print(f"== {slug}", flush=True)
        rec = backfill_one(
            slug,
            by=a.by,
            gates=tuple(dict.fromkeys(a.gates)),
            method=a.method,
            write=not a.dry_run,
        )
        print(json.dumps(rec), flush=True)
        out.append(rec)
    bad = [r for r in out if r["status"] not in ("verified", "has_gates")]
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
