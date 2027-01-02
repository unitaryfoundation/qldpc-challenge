"""Vendored from this project's `novelty` working repository (see iso_common.py).

Isomorphism-level check: board codes against literature codes with
matrices, and board codes against each other. Writes isomorphism_matches.csv,
covered.json (the board entries it looked at) and iso_summary.json beside the
index it read.

Equivalence tested (see iso_common.py): permutation equivalence of the *given
generating sets*, decided exactly with nauty's canonical form of the typed
Tanner graph (qubit / X-check / Z-check), after dropping zero and duplicate
rows. A match is then re-verified by mapping the row spaces with the
recovered qubit permutation (verify_permutation), which is the definition of
code equivalence itself. Matches are also sought up to a global X/Z swap.

A non-match is NOT a proof of inequivalence: two different sparse generating
sets of the same stabilizer group can have non-isomorphic Tanner graphs.
Candidate pairs are restricted to equal generating-set signatures up to swap
(``iso_common.signature``: n, both ranks, row weights and qubit degrees). Equal
canonical forms imply equal signatures, so this drops no match; it only spares
nauty the entries, most of them, whose signature nothing shares.
"""

from __future__ import annotations

import csv
import json
import os
import sys
import time
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from iso_common import (
    DATA,
    iter_literature_matrices,  # noqa: E402
    load_board_codes,
    nauty_certificate,
    nauty_permutation,
    signature,
    signature_swapped,
    verify_permutation,
)

FIELDS = [
    "board_slug",
    "board_n",
    "board_k",
    "board_d",
    "board_w",
    "board_family",
    "board_novelty",
    "on_frontier_now",
    "match_kind",
    "other_id",
    "other_source",
    "other_d",
    "other_w",
    "xz_swapped",
    "permutation_verified",
]


def compare(codes, literature):
    """Return the match rows of a dict of board codes, and how many literature codes got how far.

    ``literature`` is an iterable of codes; one is held in memory at a time.
    """
    meta = {s: dict(c.meta, n=c.n) for s, c in codes.items()}
    sigs = {s: signature(c) for s, c in codes.items()}
    by_sig = defaultdict(list)
    for slug, sig in sigs.items():
        by_sig[sig].append(slug)
    certs = {}

    def cert(slug, swap):
        if (slug, swap) not in certs:
            certs[slug, swap] = nauty_certificate(codes[slug], swap=swap)
        return certs[slug, swap]

    def orientations(slug, sig):
        """Yield the orientations in which the code can have a partner with this signature."""
        if sigs[slug] == sig:
            yield False
        # a code equal to its own swap would only repeat the match above
        if signature_swapped(sigs[slug]) == sig and (sigs[slug] != sig or cert(slug, True) != cert(slug, False)):
            yield True

    rows = []
    # board vs board
    seen_pairs = set()
    for slug in codes:
        for sig in dict.fromkeys((sigs[slug], signature_swapped(sigs[slug]))):
            for other in by_sig.get(sig, []):
                if other == slug or (other, slug) in seen_pairs:
                    continue
                for swap in orientations(slug, sig):
                    if (slug, other) in seen_pairs or cert(slug, swap) != cert(other, False):
                        continue
                    seen_pairs.add((slug, other))
                    perm = nauty_permutation(codes[slug], codes[other], swap=swap)
                    ok = perm is not None and verify_permutation(codes[slug], codes[other], perm, swap=swap)
                    m = meta[other]
                    rows.append(_row(slug, meta[slug], "board", other, "board", m["d"], m["w"], swap, ok))
    # board vs literature
    nk = {(c.n, c.meta["k"]) for c in codes.values()}
    n_lit = n_cand = n_sig = 0
    lit_rows = []
    t0 = time.time()
    for lc in literature:
        n_lit += 1
        if (lc.n, lc.meta["k"]) not in nk:
            continue
        n_cand += 1
        sig = signature(lc)
        slugs = dict.fromkeys(by_sig.get(sig, []) + by_sig.get(signature_swapped(sig), []))
        if not slugs:
            continue
        n_sig += 1
        if n_sig % 1000 == 0:
            print(f"  {n_sig} signature-matched literature codes so far ({time.time() - t0:.0f}s)", flush=True)
        lit_cert = nauty_certificate(lc)
        for slug in slugs:
            if codes[slug].meta["k"] != lc.meta["k"]:
                continue
            for swap in orientations(slug, sig):
                if cert(slug, swap) != lit_cert:
                    continue
                perm = nauty_permutation(codes[slug], lc, swap=swap)
                ok = perm is not None and verify_permutation(codes[slug], lc, perm, swap=swap)
                m = lc.meta
                lit_rows.append(
                    _row(slug, meta[slug], "literature", lc.id, m["source"], m.get("d"), m.get("w"), swap, ok)
                )
    lit_rows.sort(key=lambda r: r["board_slug"])
    return rows + lit_rows, {
        "literature_matrices": n_lit,
        "literature_candidates_same_nk": n_cand,
        "literature_candidates_same_signature": n_sig,
    }


def main():
    t0 = time.time()
    codes = load_board_codes()
    rows, seen = compare(codes, iter_literature_matrices())
    out = os.path.join(DATA, "isomorphism_matches.csv")
    with open(out, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=FIELDS)
        wr.writeheader()
        for r in rows:
            wr.writerow(r)
    covered = os.path.join(DATA, "covered.json")
    with open(covered, "w") as f:
        json.dump(sorted(codes), f)
    lit_rows = [r for r in rows if r["match_kind"] == "literature"]
    summ = {
        "board_codes": len(codes),
        **seen,
        "board_board_pairs": len([r for r in rows if r["match_kind"] == "board"]),
        "board_slugs_with_board_duplicate": len(
            {r["board_slug"] for r in rows if r["match_kind"] == "board"}
            | {r["other_id"] for r in rows if r["match_kind"] == "board"}
        ),
        "board_slugs_isomorphic_to_literature": len({r["board_slug"] for r in lit_rows}),
        "board_slugs_isomorphic_to_literature_non_baseline": len(
            {r["board_slug"] for r in lit_rows if r["other_source"] != "board_baseline"}
        ),
        "unverified_matches": len([r for r in rows if not r["permutation_verified"]]),
        "time_total_s": round(time.time() - t0, 1),
    }
    with open(os.path.join(DATA, "iso_summary.json"), "w") as f:
        json.dump(summ, f, indent=1)
    print(json.dumps(summ, indent=1))
    print("wrote", out)
    print("next: python research/derive_provenance.py --from-matches", out, "--covered", covered)


def _row(slug, m, kind, other, source, od, ow, swapped, ok):
    return {
        "board_slug": slug,
        "board_n": m.get("n"),
        "board_k": m["k"],
        "board_d": m["d"],
        "board_w": m["w"],
        "board_family": m["family"],
        "board_novelty": m["novelty"],
        "on_frontier_now": m["on_frontier_now"],
        "match_kind": kind,
        "other_id": other,
        "other_source": source,
        "other_d": od,
        "other_w": ow,
        "xz_swapped": swapped,
        "permutation_verified": ok,
    }


if __name__ == "__main__":
    main()
