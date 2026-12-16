"""Compute and verify transversal-gate claims for board entries.

Issue #11082, proposal 1: verified transversal gates are non-ranking code
facts. This is the gate counterpart of `research/circuit_backfill.py`: for a
CSS entry with or without a circuit block, it builds an explicit symplectic
logical basis when the entry has none, computes the `H` and `S` logical actions
when the code permits them, verifies the claims with `verify/transversal_gates.py`
and the document schema, and writes the canonical `codes/<slug>.json` only after
it passes. A circuitful entry keeps the legacy in-circuit `circuit.logicals` /
`circuit.gates` fields; a circuitless entry uses the schema-0.8 top-level
`transversal_gates` block.

Block-to-block `CX` is not written by default: it is available to every CSS code
with a declared logical basis, and with the identity block pairing its action is
fixed by k, so storing it records nothing the basis does not already. The site
derives it. `--gates H S CX` still writes one when a code's CX needs a
nontrivial block pairing.

    python research/gate_backfill.py 7-1-3 4-2-2 --by @yourhandle
    python research/gate_backfill.py 7-1-3 --by @yourhandle --gates S CX
    python research/gate_backfill.py 7-1-3 --by @yourhandle --dry-run

Applicability (checked from the check matrices, then by the verifier):
  * H requires a self-dual CSS code (rowspace(H_X) == rowspace(H_Z));
  * S requires every X-check to have weight 0 mod 4 and a non-trivial action;
  * block-to-block CX is valid for any CSS code.
Not every eligible CSS code has all three gates; an inapplicable requested
gate is reported in `skipped` and left out, never guessed. Existing
`circuit.logicals` / `circuit.gates` or top-level `transversal_gates` claims
are preserved; only missing gate types are appended. A credit line naming
each `--by` handle is appended to `provenance.notes`, which is where
`verify/check_authorship.py` reads non-author gate-claim credit;
`circuit.contributed_by` and the rest of the circuit block are left
untouched.

Size. A new logical basis is put in canonical form for its Gram matrix
(X_i . X_j over GF(2): orthonormal pairs, hyperbolic pairs, and a radical),
which makes the H and S actions O(k) instead of a dense k x k table. That
cut the actions written for [[512,438,4]] from 2.1 MB to 26 KB. The basis
itself is still k supports of weight up to n, so on a high-rate code it can
outweigh the claims. When an explicit claim would grow the entry by more than
GROWTH_BUDGET_BYTES, the helper writes basis-free claims (no `logical_action`,
no `logicals`) if the trusted schema accepts them, and otherwise refuses with
status `too_large` and writes nothing. `--basis-free` asks for that form
outright. The budget is half the growth cap `verify/check_added_blobs.py`
applies to an existing codes/ entry in CI.
"""

import argparse
import copy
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
# The gate types the helper writes by default. `CX` is deliberately not among
# them: a block-to-block CX is available to every CSS code with a declared
# logical basis, and with the identity block pairing its action is fixed by k
# (X_i -> X_i X_i', Z_i' -> Z_i Z_i'), so storing it records nothing beyond the
# basis the entry already carries -- 63 board entries stored 130 KiB of it. The
# site derives and shows it instead (site/build.py). A `CX` claim an entry
# already carries stays accepted everywhere, and `--gates ... CX` still writes
# one on request, for a code whose CX needs a nontrivial block pairing.
DEFAULT_GATE_TYPES = ("H", "S")
GROWTH_BUDGET_BYTES = 64 * 1024
GATE_NAMES = {"H": "logical Hadamard", "S": "logical phase", "CX": "block-to-block logical CX"}
DEFAULT_NOTE = (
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


def _gram_canonical(lx):
    """Re-choose the X logicals so their Gram matrix G_ij = X_i . X_j is canonical.

    The result is a sequence of single vectors with X_i . X_i = 1 and zero
    overlap with everything after, hyperbolic pairs (X_i . X_i = X_j . X_j = 0,
    X_i . X_j = 1), and a radical orthogonal to all. Each step takes the first
    remaining vector and clears its overlaps from the rest, so it is O(k^2)
    overlap tests. The H and S actions are rows of G, so they become O(k).
    """
    rem = list(lx)
    out = []

    def b(u, v):
        return (u & v).bit_count() & 1

    while rem:
        u = rem.pop(0)
        if b(u, u):
            out.append(u)
            rem = [w ^ u if b(w, u) else w for w in rem]
            continue
        j = next((j for j, w in enumerate(rem) if b(u, w)), None)
        if j is None:
            out.append(u)  # radical: orthogonal to every remaining vector
            continue
        v = rem.pop(j)
        if b(v, v):
            # v is odd: take it alone first, and revisit u against the rest
            out.append(v)
            rem = [w ^ v if b(w, v) else w for w in rem]
            rem.insert(0, u ^ v)
            continue
        out += [u, v]
        rem = [w ^ (u if b(w, v) else 0) ^ (v if b(w, u) else 0) for w in rem]
    return out


def _new_logicals(doc):
    n, k = doc["n"], doc["k"]
    hx, hz = _rows_bits(doc["checks"]["X"]), _rows_bits(doc["checks"]["Z"])
    bz = _quotient_logical_basis(hx, hz, n, k)
    bx = _quotient_logical_basis(hz, hx, n, k)
    A = _pairing_inverse(bx, bz, k)
    lx = _gram_canonical([_combo(bx, A[i]) for i in range(k)])
    # the Z logicals dual to the new X logicals: rows of the inverse of the
    # pairing between bz and lx, applied to bz
    B = _pairing_inverse(bz, lx, k)
    lz = [_combo(bz, B[i]) for i in range(k)]
    return lx, lz


def basis_free_supported():
    """Report whether the trusted schema accepts a gate claim without `logical_action`."""
    path = os.path.join(_ROOT, "schema", "code.schema.json")
    try:
        with open(path, encoding="utf-8") as f:
            gate = json.load(f)["$defs"]["transversalGate"]
    except (OSError, KeyError, ValueError):
        return False
    return "logical_action" not in gate.get("required", [])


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


def compute_claims(doc, gates=DEFAULT_GATE_TYPES, *, basis_free=False):
    """Return (logicals, all_gates, added_types, skipped) for one CSS doc.

    Existing logicals / gate claims are preserved. Each requested gate type
    absent from the entry is added only when it applies and verifies; a gate
    that is inapplicable is returned in skipped rather than guessed. With
    basis_free, new claims carry no `logical_action` and no new basis is
    built (logicals is None unless the entry already has one). The default
    request is `DEFAULT_GATE_TYPES` (H and S); `CX` is derived by the site
    and stored only when asked for explicitly.
    """
    tg = doc.get("transversal_gates")
    block = tg if isinstance(tg, dict) else (doc.get("circuit") or {})
    n, k = doc["n"], doc["k"]
    if block.get("logicals"):
        lx, lz = _from_logicals(block["logicals"], k)
        logicals = copy.deepcopy(block["logicals"])
    elif basis_free:
        lx = lz = None
        logicals = None
    else:
        lx, lz = _new_logicals(doc)
        logicals = {"X": [_supports(v, n) for v in lx], "Z": [_supports(v, n) for v in lz]}
    existing = list(block.get("gates") or [])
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
            action = None if basis_free else _h_action(lx, lz, k)
        elif gate == "S":
            if any(len(row) % 4 for row in doc["checks"]["X"]):
                skipped.append([gate, "some X-check has weight not 0 mod 4 (S phase condition)"])
                continue
            action = None if basis_free else _s_action(lx, k)
            if not basis_free and not action:
                skipped.append([gate, "S acts trivially on the logicals"])
                continue
        else:
            action = None if basis_free else _cx_action(k)
        if basis_free:
            # the verifier checks non-triviality itself for a basis-free claim;
            # no name, since the claim does not say which logical operation the
            # gate implements (H on a k > 1 code is generally not logical H)
            new_gates.append({"gate": gate})
            added.append(gate)
            continue
        if not action:
            skipped.append([gate, "acts trivially on the logicals"])
            continue
        new_gates.append({"gate": gate, "name": GATE_NAMES[gate], "logical_action": action})
        added.append(gate)

    return logicals, existing + new_gates, added, skipped


def _verify_gate_block(doc, logicals, gates):
    trial = copy.deepcopy(doc)
    use_top = not isinstance(trial.get("circuit"), dict) or isinstance(trial.get("transversal_gates"), dict)
    if use_top:
        trial["schema_version"] = "0.8"
        block = trial.setdefault("transversal_gates", {})
    else:
        block = trial.setdefault("circuit", {})
    if logicals is not None:
        block["logicals"] = logicals
    block["gates"] = gates
    serrs = qldpc_verify.structure_errors(trial)
    if serrs:
        return [f"structure: {e}" for e in serrs[:4]]
    n = trial["n"]
    hx = qldpc_verify._matrix(trial["checks"]["X"], n)
    hz = qldpc_verify._matrix(trial["checks"]["Z"], n)
    checks, _ = transversal_gates.verify_gates(trial, hx, hz)
    return [f"{label}: {detail}" for label, ok, detail in checks if not ok]


def _credit_contributor(doc, by, note, added):
    """Append a gate-claim credit line to provenance.notes, preserving the prefix."""
    prov = doc.setdefault("provenance", {})
    old_notes = prov.get("notes") or ""
    handles = " ".join(str(h) if str(h).startswith("@") else f"@{h}" for h in by)
    text = f"Verified transversal gate claims ({', '.join(added)}) added by {handles}: {note}."
    if not old_notes:
        prov["notes"] = text
    else:
        sep = "" if old_notes.endswith((" ", "\n")) else " "
        prov["notes"] = old_notes + sep + text


def _build(doc, has_circuit, by, note, gates, basis_free):
    """(new_doc, added, skipped) with the claims applied, or (None, [], skipped) when none apply."""
    logicals, all_gates, added, skipped = compute_claims(doc, gates, basis_free=basis_free)
    if not added:
        return None, logicals, all_gates, added, skipped
    new = copy.deepcopy(doc)
    if not has_circuit:
        # Top-level gate claims live in schema 0.8; leave legacy circuit
        # entries otherwise untouched.
        new["schema_version"] = "0.8"
        block = new.setdefault("transversal_gates", {})
    else:
        block = new["circuit"]
    if logicals is not None:
        block["logicals"] = logicals
    block["gates"] = all_gates
    _credit_contributor(new, by, note or DEFAULT_NOTE, added)
    return new, logicals, all_gates, added, skipped


def backfill_one(
    slug,
    *,
    by,
    gates=DEFAULT_GATE_TYPES,
    note=None,
    write=True,
    root=_ROOT,
    basis_free=False,
    budget=GROWTH_BUDGET_BYTES,
):
    """Compute, verify and optionally write gate claims for one entry.

    The entry may grow by at most `budget` bytes. An explicit claim over the
    budget falls back to basis-free claims when the schema accepts them, and
    is refused (status `too_large`, nothing written) otherwise.
    """
    code_path = os.path.join(root, "codes", f"{slug}.json")
    with open(code_path, encoding="utf-8") as f:
        doc = json.load(f)
    if doc.get("code_type", "CSS") != "CSS":
        return {"slug": slug, "status": "not_css", "detail": "transversal gate claims are CSS-only"}
    has_circuit = isinstance(doc.get("circuit"), dict)
    has_top = isinstance(doc.get("transversal_gates"), dict)
    if has_circuit and has_top:
        return {
            "slug": slug,
            "status": "failed",
            "detail": "entry declares both circuit and transversal_gates gate blocks",
        }
    supported = basis_free_supported()
    if basis_free and not supported:
        return {
            "slug": slug,
            "status": "failed",
            "detail": "--basis-free needs a schema that accepts gate claims without logical_action",
        }
    with open(code_path, encoding="utf-8") as f:
        old_bytes = len(f.read().encode("utf-8"))
    new, logicals, all_gates, added, skipped = _build(doc, has_circuit, by, note, gates, basis_free)
    if new is None:
        status = "has_gates" if all(reason == "already claimed" for _, reason in skipped) else "unavailable"
        return {"slug": slug, "status": status, "skipped": skipped}
    text = check_codes_format.canonical(new)
    growth = len(text.encode("utf-8")) - old_bytes
    form = "basis-free" if basis_free else "explicit"
    if growth > budget and not basis_free and supported:
        new, logicals, all_gates, added, skipped = _build(doc, has_circuit, by, note, gates, True)
        text = check_codes_format.canonical(new)
        growth = len(text.encode("utf-8")) - old_bytes
        form = "basis-free"
    if growth > budget:
        return {
            "slug": slug,
            "status": "too_large",
            "detail": (
                f"the {form} claims grow codes/{slug}.json by {growth:,} bytes, over the {budget:,}-byte "
                "budget; nothing was written"
                + ("" if supported else " (this checkout's schema has no basis-free claims)")
            ),
        }
    problems = _verify_gate_block(new, logicals, all_gates)
    if problems:
        return {"slug": slug, "status": "failed", "detail": "; ".join(problems[:4])}
    rec = {"slug": slug, "status": "verified", "added": added, "skipped": skipped, "form": form, "growth": growth}
    if write:
        with open(code_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        rec["wrote"] = os.path.relpath(code_path, root)
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("slugs", nargs="+")
    ap.add_argument("--by", nargs="+", required=True, help="@handles credited in appended provenance.notes")
    ap.add_argument(
        "--gates",
        nargs="+",
        choices=GATE_TYPES,
        default=list(DEFAULT_GATE_TYPES),
        help="gate types to write (default: %(default)s; ask for CX explicitly to store one, "
        "the site derives it otherwise)",
    )
    ap.add_argument("--note", default=None, help="note text appended with the provenance.notes credit")
    ap.add_argument("--dry-run", action="store_true", help="compute and verify, write nothing")
    ap.add_argument(
        "--basis-free",
        action="store_true",
        help="write claims without logical_action or a basis (needs a schema that accepts them)",
    )
    ap.add_argument(
        "--budget",
        type=int,
        default=GROWTH_BUDGET_BYTES,
        help="largest growth of the entry in bytes (default %(default)s)",
    )
    a = ap.parse_args(argv)
    out = []
    for slug in a.slugs:
        print(f"== {slug}", flush=True)
        rec = backfill_one(
            slug,
            by=a.by,
            gates=tuple(dict.fromkeys(a.gates)),
            note=a.note,
            write=not a.dry_run,
            basis_free=a.basis_free,
            budget=a.budget,
        )
        print(json.dumps(rec), flush=True)
        out.append(rec)
    bad = [r for r in out if r["status"] not in ("verified", "has_gates")]
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
