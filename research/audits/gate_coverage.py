#!/usr/bin/env python3
"""Coverage of the verified transversal-gate tier on board-advancing CSS entries (issue #11597).

Read-only. For every CSS entry that is a record of its primary-track cell
(``verify/gate_changed.py``'s ``board_record_slugs``, which the site's records
also use) and, by default, already carries a circuit tier, this lists the
supported gate types the entry could carry but does not:

* ``H`` and ``S``: the claim ``research/gate_backfill.py`` would add is built
  and run through ``verify/transversal_gates.py``. A type is reported missing
  only when that claim verifies, so a missing ``H`` or ``S`` here is one the
  backfill helper can file as is.
* ``CX``: block-to-block CX is a logical gate of every CSS code with k >= 1, so
  it is never counted as a gap. It is derived, not stored (the #11597
  decision), and the count of entries that store none is informational.
* ``permutation`` and ``match``: not searched yet. Existing claims of these
  types are counted as present.

Claims are read from the top-level ``transversal_gates`` block when present,
else from ``circuit.gates``.

    python research/audits/gate_coverage.py                       # summary and the gaps
    python research/audits/gate_coverage.py --json coverage.json  # full record
    python research/audits/gate_coverage.py --check               # exit 1 when an H or S gap exists
    python research/audits/gate_coverage.py --include-circuitless # also entries without a circuit tier
"""

import argparse
import copy
import json
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(_HERE))
for _p in ("verify", "research"):
    if os.path.join(ROOT, _p) not in sys.path:
        sys.path.insert(0, os.path.join(ROOT, _p))

import gate_backfill as gb  # noqa: E402
import gate_changed  # noqa: E402

GAP_TYPES = ("H", "S")


def present_types(doc):
    """Gate types the entry already claims, from transversal_gates or else circuit."""
    tg = doc.get("transversal_gates")
    block = tg if isinstance(tg, dict) else (doc.get("circuit") if isinstance(doc.get("circuit"), dict) else {})
    return sorted({g.get("gate") for g in block.get("gates") or [] if isinstance(g, dict) and g.get("gate")})


def _contained(a, b, n):
    """rowspace(a) is a subspace of rowspace(b), on bitset rows."""
    rb, _ = gb._rref_rows(list(b), n)
    sb = gb._span_basis(rb)
    return all(gb._reduce_span(sb, r) == 0 for r in a)


def screen(doc):
    """Gate types whose necessary matrix condition holds.

    H needs rowspace(H_X) == rowspace(H_Z). S needs rowspace(H_X) inside
    rowspace(H_Z) and every X-check of weight 0 mod 4.
    """
    n = doc["n"]
    hx, hz = gb._rows_bits(doc["checks"]["X"]), gb._rows_bits(doc["checks"]["Z"])
    out = []
    if gb._rowspace_equal(hx, hz, n):
        out.append("H")
    if all(len(set(r)) % 4 == 0 for r in doc["checks"]["X"]) and _contained(hx, hz, n):
        out.append("S")
    return out


def verified_missing(doc, types):
    """Of ``types``, those whose backfill claim builds and verifies on this entry."""
    if not types:
        return [], {}
    trial = copy.deepcopy(doc)
    trial.pop("transversal_gates", None)
    if isinstance(trial.get("circuit"), dict):
        trial["circuit"] = {k: v for k, v in trial["circuit"].items() if k not in ("gates", "logicals")}
    logicals, gates, added, skipped = gb.compute_claims(trial, list(types))
    reasons = {g: why for g, why in skipped}
    if not added:
        return [], reasons
    problems = gb._verify_gate_block(trial, logicals, gates)
    if problems:
        return [], {g: "; ".join(problems[:2]) for g in added}
    return added, reasons


def audit(root=ROOT, include_circuitless=False, slugs=None):
    records = sorted(gate_changed.board_record_slugs(root)) if slugs is None else sorted(slugs)
    rows = []
    for slug in records:
        try:
            with open(os.path.join(root, "codes", f"{slug}.json"), encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        if doc.get("code_type", "CSS") != "CSS" or "S" in (doc.get("checks") or {}):
            continue
        has_circuit = isinstance(doc.get("circuit"), dict)
        if not has_circuit and not include_circuitless:
            continue
        have = present_types(doc)
        todo = [g for g in screen(doc) if g not in have]
        missing, reasons = verified_missing(doc, todo)
        rows.append(
            {
                "slug": slug,
                "n": doc["n"],
                "k": doc["k"],
                "d": doc["distance"]["d"],
                "circuit": has_circuit,
                "present": have,
                "missing": missing,
                "screened_out": {g: reasons[g] for g in todo if g not in missing and g in reasons},
                "cx_missing": doc["k"] >= 1 and "CX" not in have,
            }
        )
    return rows


def summarize(rows, root=ROOT):
    try:
        head = subprocess.run(
            ["git", "rev-parse", "--short=9", "HEAD"], cwd=root, capture_output=True, text=True, check=False
        ).stdout.strip()
    except OSError:
        head = ""
    per = {g: sum(g in r["missing"] for r in rows) for g in GAP_TYPES}
    return {
        "commit": head or None,
        "entries": len(rows),
        "with_any_claim": sum(bool(r["present"]) for r in rows),
        "missing_by_type": per,
        "entries_with_gap": sum(bool(r["missing"]) for r in rows),
        "cx_not_stored": sum(r["cx_missing"] for r in rows),
        "not_searched": ["permutation", "match"],
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--include-circuitless", action="store_true", help="also audit records without a circuit tier")
    ap.add_argument("--json", default=None, help="write the summary and every row here")
    ap.add_argument("--check", action="store_true", help="exit 1 when any entry misses a verifiable H or S claim")
    ap.add_argument("--slugs", nargs="+", default=None, help="audit these entries instead of the board's records")
    a = ap.parse_args(argv)
    rows = audit(include_circuitless=a.include_circuitless, slugs=a.slugs)
    s = summarize(rows)
    scope = "records" + ("" if a.include_circuitless else " with a circuit tier")
    print(f"gate coverage at {s['commit']}: {s['entries']} CSS {scope}, {s['with_any_claim']} carry a gate claim")
    print(
        f"  missing a verifiable claim: H {s['missing_by_type']['H']}, S {s['missing_by_type']['S']} "
        f"({s['entries_with_gap']} entries)"
    )
    print(f"  CX not stored on {s['cx_not_stored']} (derived for every CSS code with k >= 1, not stored; #11597)")
    print("  not searched: permutation, match")
    for r in rows:
        if r["missing"]:
            print(f"    {r['slug']}: missing {' '.join(r['missing'])} (has {' '.join(r['present']) or 'none'})")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"summary": s, "rows": rows}, f, indent=1)
            f.write("\n")
    return 1 if a.check and s["entries_with_gap"] else 0


if __name__ == "__main__":
    sys.exit(main())
