"""Tests for the BB canonical presentation key and optional sampler dedup."""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "kit"))

import search as S  # noqa: E402
from bb import KNOWN, build_bb, canonical_presentation  # noqa: E402
from css import compute_k, verify_css  # noqa: E402

BB72 = KNOWN["[[72,12,6]]"]


def _translated(terms, da, db, ell, m):
    return [((a + da) % ell, (b + db) % m) for a, b in terms]


def _swap_coords(terms):
    return [(b, a) for a, b in terms]


def test_canonical_presentation_is_invariant_under_bb_code_isomorphisms():
    """Independent support translations, group automorphisms and block swaps agree."""
    ell, m, A, B = BB72["l"], BB72["m"], BB72["A"], BB72["B"]
    base = canonical_presentation(ell, m, A, B)
    # Translate the two supports independently (a block-diagonal qubit permutation).
    translated = canonical_presentation(ell, m, _translated(A, 1, 2, ell, m), _translated(B, 4, 5, ell, m))
    assert translated == base
    # The exact fingerprint does not see independent translations, which is why
    # the pre-build canonical presentation is useful for a sweep.
    HX1, HZ1 = build_bb(ell, m, A, B)
    HX2, HZ2 = build_bb(ell, m, _translated(A, 1, 0, ell, m), B)
    assert canonical_presentation(ell, m, _translated(A, 1, 0, ell, m), B) == base
    assert S.fingerprint(HX1, HZ1) != S.fingerprint(HX2, HZ2)
    # Block swap and a group automorphism (coordinate swap, ell = m here).
    assert canonical_presentation(ell, m, B, A) == base
    assert canonical_presentation(ell, m, _swap_coords(A), _swap_coords(B)) == base
    # The canonical representative rebuilds a valid code with the same n, k and
    # sorted support sizes, and is idempotent.
    l2, m2, A2, B2 = base
    HX3, HZ3 = build_bb(l2, m2, A2, B2)
    assert verify_css(HX3, HZ3)
    assert HX3.shape[1] == HX1.shape[1] and compute_k(HX3, HZ3) == compute_k(HX1, HZ1)
    assert sorted((len(A2), len(B2))) == sorted((len(A), len(B)))
    assert canonical_presentation(l2, m2, A2, B2) == base


def test_canonical_presentation_orders_torus_factors():
    """(l, m) and (m, l) are the same abstract group with coordinates swapped."""
    A = [(3, 0), (0, 1), (0, 2)]
    B = [(0, 3), (1, 0), (2, 0)]
    assert canonical_presentation(6, 9, A, B) == canonical_presentation(9, 6, _swap_coords(A), _swap_coords(B))
    ell, m, _, _ = canonical_presentation(9, 6, A, B)
    assert ell <= m


def test_canonical_presentation_reduces_supports_mod_two():
    """Repeated monomials cancel as they do in build_bb; the canonical support is mod 2."""
    ell, m, A, B = BB72["l"], BB72["m"], BB72["A"], BB72["B"]
    base = canonical_presentation(ell, m, A, B)
    assert canonical_presentation(ell, m, A + [A[0], A[0]], B) == base
    assert canonical_presentation(ell, m, A + [A[0]], B) == canonical_presentation(ell, m, A[1:], B)


def test_sample_bb_dedup_keeps_first_presentations_and_counts_skips():
    """The dedup flag filters equivalent presentations in place without changing the rest."""
    kwargs = {"l_range": (6, 6), "m_range": (6, 6), "weight": 3, "seed": 2}
    unfiltered_audit = {}
    unfiltered = list(S.sample_bb(120, audit=unfiltered_audit, **kwargs))
    assert unfiltered_audit["rejected_duplicate"] == 0
    expected = []
    seen = set()
    for spec, _HX, _HZ in unfiltered:
        key = canonical_presentation(spec["l"], spec["m"], spec["A"], spec["B"])
        if key not in seen:
            seen.add(key)
            expected.append(spec)
    audit = {}
    got = list(S.sample_bb(120, dedup_presentations=True, audit=audit, **kwargs))
    assert len(got) == len(expected) == audit["built"]
    assert [spec for spec, _HX, _HZ in got] == expected
    assert audit["sampled"] == audit["built"] + audit["rejected_n"] + audit["rejected_w"] + audit["rejected_duplicate"]
    assert audit["rejected_duplicate"] == 120 - len(got) > 0
    assert len({canonical_presentation(s["l"], s["m"], s["A"], s["B"]) for s in expected}) == len(expected)
    for spec, HX, HZ in got:
        assert S.fingerprint(HX, HZ) == S.fingerprint(*build_bb(spec["l"], spec["m"], spec["A"], spec["B"]))


@pytest.mark.fullboard
def test_dedup_can_be_enabled_from_the_search_cli(tmp_path):
    """--sampler-args passes dedup_presentations through to sample_bb."""
    out = tmp_path / "sweep.json"
    rc = S.main(
        [
            "--sampler",
            "bb",
            "--num",
            "12",
            "--seed",
            "2",
            "--trials",
            "20",
            "--board",
            "none",
            "--progress",
            "0",
            "--sampler-args",
            '{"l_range": [4, 4], "m_range": [4, 4], "weight": 3, "dedup_presentations": true}',
            "--json",
            str(out),
        ]
    )
    assert rc == 0 and out.is_file()
