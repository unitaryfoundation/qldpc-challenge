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
* ``permutation``, ``match`` and ``signed_s``: **reported, never failing**. The
  bounded search ``research/gate_backfill.py`` uses is run, and a type it finds
  on an entry that lacks the claim is listed in the row's ``searched_missing``.
  It is not part of ``missing`` and never sets the ``--check`` exit status,
  because the search is bounded and can return nothing on a code it cannot
  finish in time: a red weekly run would then report the budget, not a coverage
  gap. Existing claims of these types are counted as present. ``signed_s`` is
  searched only where uniform ``S`` is not claimed: where ``S`` holds, a signed
  split is redundant with it, so it is not a coverage target.

Claims are read from the top-level ``transversal_gates`` block when present,
else from ``circuit.gates``.

    python research/audits/gate_coverage.py                       # summary and the gaps
    python research/audits/gate_coverage.py --json coverage.json  # full record
    python research/audits/gate_coverage.py --check               # exit 1 when an H or S gap exists
    python research/audits/gate_coverage.py --no-search           # skip the searched-kind search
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
# Searched kinds: reported when absent, but never counted as a gap and never
# affecting --check (see the module docstring).
SEARCHED_TYPES = ("permutation", "match", "signed_s")
DEFAULT_SEARCH_SECONDS = 10.0


def present_types(doc):
    """Gate types the entry already claims, from transversal_gates or else circuit."""
    tg = doc.get("transversal_gates")
    block = tg if isinstance(tg, dict) else (doc.get("circuit") if isinstance(doc.get("circuit"), dict) else {})
    return sorted({g.get("gate") for g in block.get("gates") or [] if isinstance(g, dict) and g.get("gate")})


def _search_targets(have):
    """Return the searched kinds worth looking for on an entry that already claims ``have``.

    ``signed_s`` is an S-type gate: where uniform ``S`` is already claimed a
    signed split is redundant with it, so it is only searched where ``S`` is
    absent.
    """
    out = [t for t in SEARCHED_TYPES if t not in have]
    if "signed_s" in out and "S" in have:
        out.remove("signed_s")
    return out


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


def searched_missing(doc, types, max_seconds=DEFAULT_SEARCH_SECONDS):
    """Of ``types`` (searched kinds), those the bounded search finds and the doc lacks.

    Delegates to the same search ``research/gate_backfill.py`` files, and its
    result is already trusted-verifier accepted. An empty result means the
    search found nothing within its budget, not that no claim exists, so the
    caller must not treat these as gaps.
    """
    found = []
    for gate in types:
        if gb.search_claim(doc, gate, max_seconds=max_seconds) is not None:
            found.append(gate)
    return found


def audit(root=ROOT, include_circuitless=False, slugs=None, search=True, search_seconds=DEFAULT_SEARCH_SECONDS):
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
        searched = searched_missing(doc, _search_targets(have), search_seconds) if search else []
        rows.append(
            {
                "slug": slug,
                "n": doc["n"],
                "k": doc["k"],
                "d": doc["distance"]["d"],
                "circuit": has_circuit,
                "present": have,
                "missing": missing,
                "searched_missing": searched,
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
    searched = {g: sum(g in r.get("searched_missing", []) for r in rows) for g in SEARCHED_TYPES}
    return {
        "commit": head or None,
        "entries": len(rows),
        "with_any_claim": sum(bool(r["present"]) for r in rows),
        "missing_by_type": per,
        "entries_with_gap": sum(bool(r["missing"]) for r in rows),
        "searched_missing_by_type": searched,
        "entries_with_searched_claim": sum(bool(r.get("searched_missing")) for r in rows),
        "cx_not_stored": sum(r["cx_missing"] for r in rows),
        "not_searched": [],
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--include-circuitless", action="store_true", help="also audit records without a circuit tier")
    ap.add_argument("--json", default=None, help="write the summary and every row here")
    ap.add_argument("--check", action="store_true", help="exit 1 when any entry misses a verifiable H or S claim")
    ap.add_argument("--slugs", nargs="+", default=None, help="audit these entries instead of the board's records")
    ap.add_argument("--no-search", action="store_true", help="skip the searched-kind search (H and S only)")
    ap.add_argument(
        "--search-seconds",
        type=float,
        default=DEFAULT_SEARCH_SECONDS,
        help=f"per-entry budget for the searched-kind search (default {DEFAULT_SEARCH_SECONDS:g})",
    )
    a = ap.parse_args(argv)
    rows = audit(
        include_circuitless=a.include_circuitless,
        slugs=a.slugs,
        search=not a.no_search,
        search_seconds=a.search_seconds,
    )
    s = summarize(rows)
    scope = "records" + ("" if a.include_circuitless else " with a circuit tier")
    print(f"gate coverage at {s['commit']}: {s['entries']} CSS {scope}, {s['with_any_claim']} carry a gate claim")
    print(
        f"  missing a verifiable claim: H {s['missing_by_type']['H']}, S {s['missing_by_type']['S']} "
        f"({s['entries_with_gap']} entries)"
    )
    print(f"  CX not stored on {s['cx_not_stored']} (derived for every CSS code with k >= 1, not stored; #11597)")
    if a.no_search:
        print("  searched-kind search skipped (--no-search)")
    else:
        counts = ", ".join(f"{t} {s['searched_missing_by_type'][t]}" for t in SEARCHED_TYPES)
        print(
            f"  searched claim found but not filed: {counts} "
            f"({s['entries_with_searched_claim']} entries; reported, never a --check failure)"
        )
    for r in rows:
        if r["missing"]:
            print(f"    {r['slug']}: missing {' '.join(r['missing'])} (has {' '.join(r['present']) or 'none'})")
    for r in rows:
        if r.get("searched_missing"):
            print(
                f"    {r['slug']}: searched claim not filed: {' '.join(r['searched_missing'])} "
                f"(has {' '.join(r['present']) or 'none'})"
            )
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"summary": s, "rows": rows}, f, indent=1)
            f.write("\n")
    return 1 if a.check and s["entries_with_gap"] else 0


if __name__ == "__main__":
    sys.exit(main())
