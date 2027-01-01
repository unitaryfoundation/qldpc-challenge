"""Board-wide audit: the three frontier implementations must agree.

A code is a record of its track cell when no other code in that cell beats it
on all of (n, k, d, w). That one relation is implemented three times:

* ``site/build.py:compute_records`` -- the star rendered on the board;
* ``validate_candidate`` gates.novelty -- what a contributor is told
  ("advances the board cell") and what ``build_receipt`` records;
* ``gate_changed.board_record_slugs`` -- which claims get the deep refutation
  battery instead of the fast pass.

If they disagree, the gate, the receipt, the rendered star, and the refutation
budget name different record-holders. On the 2026-09-29 board the budget's
hand-rolled locality mirror (``gate_changed._locality_rank``) had drifted from
the verifier and flipped the record status of 17 entries -- caught only by
comparing the implementations across all of codes/.

That comparison needs a full structural pass over the board plus one gate
verdict per entry (~10 minutes on four cores for 11,755 entries), so it is not
in the PR gate: this file is not
named test_*.py, pytest never auto-collects it, and the weekly refute job
(refute-weekly.yml) runs it as a job of its own. The per-rule pinning of the
mirror stays in verify/test_frontier_consistency.py (seconds, PR gate).

Run standalone:  uv run --frozen python verify/board_frontier_audit.py
Exit 0 iff all three checks agree.
"""

import copy
import importlib.util
import multiprocessing as mp
import os
import sys
from concurrent.futures import ProcessPoolExecutor

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)

import gate_changed as G  # noqa: E402
import qldpc_verify  # noqa: E402
import validate_candidate as V  # noqa: E402

RANK_TO_CLASS = {0: "local-2d-single", 1: "local-2d-bilayer", 2: "unrestricted"}


def load_site_build():
    spec = importlib.util.spec_from_file_location("site_build_board_audit", os.path.join(ROOT, "site", "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# What a forked worker reads: the pass main() has made, shared rather than sent.
_PASS = {}


def _light_drift(slug):
    """Name what comparison_report reads differently from the full report of ``slug``."""
    e = _PASS["reports"][slug]
    doc, rep = e["doc"], e["report"]
    if doc is None or rep is None or not rep["ok"]:
        return None  # reported by verify_all
    light = qldpc_verify.comparison_report(doc)
    # the identity sets are what the gate matches on; a full report's
    # css_equivalent also carries descriptive fields the gate never reads
    differ = [] if V._identity_sets(light) == V._identity_sets(rep) else ["identity"]
    differ += [k for k, v in light["computed"].items() if rep["computed"].get(k) != v]
    return f"{slug}: {differ}" if differ else None


def _gate_advances(slug):
    """Return the gate's board_advancing for ``slug`` against the board without it.

    The gate starts by verifying the document. That is the pass main() has just
    made, from the same bytes with the same function, so it is handed that
    report (a copy) instead of computing it a second time. Any other document
    or a request to refute still reaches the verifier.
    """
    e = _PASS["reports"][slug]
    doc, real = e["doc"], (qldpc_verify.verify, V._board_entries)

    def verify(d, refute=False, seed=None, cert=None, renamed=None):
        if d is doc and not refute and cert is None and not renamed and e["report"] is not None:
            return copy.deepcopy(e["report"])
        return real[0](d, refute=refute, seed=seed, cert=cert, renamed=renamed)

    qldpc_verify.verify = verify
    V._board_entries = lambda: [b for b in _PASS["board"] if b["name"] != slug + ".json"]
    try:
        verdict = V.validate_candidate(doc, refute=False, seed=0)
    finally:
        qldpc_verify.verify, V._board_entries = real
    return (verdict["gates"].get("novelty") or {}).get("board_advancing")


def main():
    failures = 0

    def check(label, bad):
        nonlocal failures
        if bad:
            failures += 1
            print(f"FAIL {label}:")
            for line in bad[:20]:
                print(f"  {line}")
        else:
            print(f"OK   {label}")

    # one memoized structural pass over codes/, shared by every check below.
    # It has to run before the site loader, which asks for the same pass
    # serially: jobs=0 (one process per CPU, same verdicts) fills the memo
    # and load_entries() then reads it
    build = load_site_build()
    reports = {e["slug"]: e for e in qldpc_verify.board_reports(os.path.join(ROOT, "codes"), jobs=0)}
    entries = build.load_entries()
    site_records = {entries[i]["slug"] for i in build.compute_records(entries)}
    print(f"{len(entries)} entries, {len(site_records)} site records")

    # 1. the budget's locality mirror against the verifier's own class,
    #    for every entry -- the input drift the record sets are built on
    bad = []
    for slug, e in sorted(reports.items()):
        doc, rep = e["doc"], e["report"]
        if doc is None or rep is None:
            continue  # reported by verify_all
        want = rep["computed"].get("locality_class", "unrestricted")
        got = RANK_TO_CLASS[G._locality_rank(doc)]
        if got != want:
            bad.append(f"{slug}: _locality_rank={got}, verifier={want}")
    check("_locality_rank == verifier (every entry)", bad)

    # the light read the gate uses where it has no memo, against full reports,
    # and the gate's verdict on each entry as if newly submitted (itself
    # excluded from the board: a code already on the board is its own exact
    # duplicate and the gate then declines to assess novelty at all). Both cost
    # about the board squared or a rebuild per entry, so they use every CPU.
    # A worker that dies or raises raises here, and the audit fails.
    _PASS.update(reports=reports, board=V._board_entries())
    slugs = [entry["slug"] for entry in entries]
    with ProcessPoolExecutor(mp_context=mp.get_context("fork")) as pool:
        light = pool.map(_light_drift, sorted(reports), chunksize=16)
        advances = pool.map(_gate_advances, slugs, chunksize=16)
        check("comparison_report == verifier (every entry)", [d for d in light if d])
        gate_says = dict(zip(slugs, advances, strict=True))

    # 2. the rendered star against the refutation budget's record set
    gate_records = G.board_record_slugs(ROOT)
    only_site = sorted(site_records - gate_records)
    only_gate = sorted(gate_records - site_records)
    check(
        "site star == board_record_slugs",
        [f"site-only: {only_site[:20]}", f"gate-only: {only_gate[:20]}"] if (only_site or only_gate) else [],
    )

    # 3. the contributor-facing novelty verdict against the rendered star
    bad = []
    for slug, adv in gate_says.items():
        starred = slug in site_records
        if adv is None:
            bad.append(f"{slug}: novelty not assessed (duplicate match?)")
        elif bool(adv) != starred:
            bad.append(f"{slug}: gate board_advancing={adv}, site star={starred}")
    check("validate_candidate board_advancing == site star (every entry)", bad)

    print(f"\n{'ALL PASS' if not failures else f'{failures} CHECK(S) FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
