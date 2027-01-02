"""Counting bounds on a claimed distance, as the refusal both packaging paths make.

``kit/bounds.py`` is one rule for ``promote.py`` and ``./qldpc submit``. Pinned
here: the bounds' values on codes whose answer is known, the levels and which of
them the opt-in clears, that an exact claim is never judged by the
Gilbert-Varshamov ratio, and that both packaging paths refuse before spending
anything else.
"""

import os
import sys
import types

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_HERE, "kit"))
sys.path.insert(0, os.path.join(_ROOT, "cli"))

import bounds as B  # noqa: E402


def test_singleton_is_the_knill_laflamme_bound():
    assert B.singleton_max_d(5, 1) == 3  # [[5,1,3]] meets it
    assert B.singleton_max_d(4, 2) == 2  # [[4,2,2]] meets it
    assert B.singleton_max_d(668, 336) == 167


def test_hamming_counts_the_nondegenerate_sphere():
    # [[5,1,3]] is perfect: the radius-1 sphere 1 + 3*5 = 16 fills 2^4 exactly,
    # so t = 1 is the largest radius and d <= 2t + 2 = 4.
    assert B.hamming_max_d(5, 1) == 4
    # one qubit fewer of redundancy and the radius-1 sphere no longer fits
    assert B.hamming_max_d(5, 2) == 2


def test_gv_reference_is_the_counting_distance():
    # stabilizer: largest d with sum_{j<d} C(n,j) 3^j <= 2^(n-k)
    assert B.gv_reference(5, 1, "stabilizer") == 2  # 1 + 15 = 16 <= 16, 1 + 15 + 90 > 16
    # CSS reads each classical code: sum_{j<d} C(n,j) <= 2^((n-k)/2)
    assert B.gv_reference(7, 1, "CSS") == 2  # 1 + 7 = 8 <= 8, 1 + 7 + 21 > 8
    # more logical qubits, less room; CSS never above stabilizer
    for n in (100, 300, 668):
        css = [B.gv_reference(n, k, "CSS") for k in (2, n // 4, n // 2)]
        stab = [B.gv_reference(n, k, "stabilizer") for k in (2, n // 4, n // 2)]
        assert css == sorted(css, reverse=True) and stab == sorted(stab, reverse=True)
        assert all(c <= s for c, s in zip(css, stab))


def test_a_claim_past_singleton_is_refuted_and_no_flag_clears_it():
    rec = B.screen(72, 12, 40, "CSS")
    assert rec["status"] == "refuted"
    assert B.blockers(rec) and B.blockers(rec, allowed=True)


def test_a_claim_past_hamming_is_implausible_and_the_flag_clears_it():
    # the board has revised [[668,336]] from 87 to 29; 106 is past the Hamming radius
    rec = B.screen(668, 336, 106, "stabilizer")
    assert rec["beyond_hamming"] and not rec["violates_singleton"]
    assert rec["status"] == "implausible"
    assert B.blockers(rec)
    assert B.blockers(rec, allowed=True) == []
    assert B.warnings(rec) and B.FLAG in B.warnings(rec)[0]
    # an exact claim is still held to Hamming: being proven does not make it nondegenerate
    assert B.screen(668, 336, 106, "stabilizer", exact=True)["status"] == "implausible"


def test_the_ratio_reads_the_boards_revisions():
    # claimed, then revised, as the board's distance revisions record them
    assert B.screen(668, 336, 87, "stabilizer")["status"] == "implausible"
    assert B.screen(668, 336, 29, "stabilizer")["status"] == "ok"
    assert B.screen(341, 71, 67, "stabilizer")["status"] == "suspect"


def test_a_suspect_claim_warns_and_is_never_refused():
    rec = B.screen(341, 71, 67, "stabilizer")
    assert B.blockers(rec) == []
    assert B.warnings(rec) and "re-measure" in B.warnings(rec)[0]


def test_the_ratio_is_not_judged_below_min_n_or_on_an_exact_claim():
    small = B.screen(9, 1, 3, "CSS")  # Shor: 1.5x a coarse finite reference
    assert small["gv_ratio"] >= B.IMPLAUSIBLE_RATIO and not small["judged"] and small["status"] == "ok"
    exact = B.screen(668, 336, 87, "stabilizer", exact=True)
    assert not exact["judged"] and exact["status"] == "ok"


def test_known_codes_pass():
    for n, k, d, ct in ((72, 12, 6, "CSS"), (144, 12, 12, "CSS"), (5, 1, 3, "stabilizer"), (7, 1, 3, "CSS")):
        assert B.screen(n, k, d, ct)["status"] == "ok", (n, k, d)


def test_claim_of_reads_the_document():
    doc = {
        "n": 72,
        "k": 12,
        "code_type": "CSS",
        "distance": {"d": 6, "X": {"confidence": "exact"}, "Z": {"confidence": "upper_bound"}},
    }
    assert B.claim_of(doc) == (72, 12, 6, "CSS", False)
    doc["distance"]["Z"]["confidence"] = "exact"
    assert B.claim_of(doc)[4] is True
    assert B.claim_of({"n": 72, "k": 12}) is None and B.screen_doc({"n": 72, "k": 12}) is None


def test_bad_parameters_raise():
    with pytest.raises(ValueError):
        B.screen(10, 0, 3)


# --- the two packaging paths ------------------------------------------------


@pytest.mark.fullboard  # promote reads repro/ (as test_promote.py, marked whole)
def test_promote_refuses_before_the_gate_runs():
    import test_promote as TP

    doc = TP._doc()
    doc["distance"]["d"] = 40  # past Singleton for [[72,12]]
    rep = TP.P.promote(doc, TP._evidence(), write=False)
    assert rep["ok"] is False and rep["gates"] == {}
    assert rep["bounds"]["status"] == "refuted"
    assert any("Singleton" in b for b in rep["blocked_by"])

    doc["distance"]["d"] = 26  # past nondegenerate Hamming (24), inside Singleton (31)
    rep = TP.P.promote(doc, TP._evidence(), write=False)
    assert any("implausible" in b for b in rep["blocked_by"])
    rep = TP.P.promote(doc, TP._evidence(), write=False, allow_implausible_distance=True)
    assert not any("implausible" in b for b in rep["blocked_by"])


def _submit_args(**over):
    args = types.SimpleNamespace(dry_run=False, allow_implausible_distance=False)
    for k, v in over.items():
        setattr(args, k, v)
    return args


def _submit_inputs(n, k, d, code_type="stabilizer"):
    doc = {"n": n, "k": k, "code_type": code_type, "distance": {"d": d, "P": {"confidence": "upper_bound"}}}
    report = {"computed": {"max_check_weight": 8, "weight_class": "weight-8"}}
    return doc, report


def test_submit_refuses_an_implausible_claim_and_the_flag_files_it(capsys):
    import qldpc

    doc, report = _submit_inputs(668, 336, 106)
    res = {}
    assert qldpc._bounds_check(doc, report, _submit_args(), res) == 1
    assert res["error"]["stage"] == "bounds" and bounds_flag_in(res["error"]["hint"])
    res = {}
    assert qldpc._bounds_check(doc, report, _submit_args(allow_implausible_distance=True), res) == 0
    assert "note:" in capsys.readouterr().out
    res = {}
    assert qldpc._bounds_check(doc, report, _submit_args(dry_run=True), res) == 0
    assert res["would_refuse"]


def test_submit_passes_an_ordinary_claim():
    import qldpc

    doc, report = _submit_inputs(668, 336, 29)
    res = {}
    assert qldpc._bounds_check(doc, report, _submit_args(), res) == 0
    assert res["bounds"]["status"] == "ok" and "error" not in res


def bounds_flag_in(text):
    return B.FLAG in text
