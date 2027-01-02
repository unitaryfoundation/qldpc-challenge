"""make_submission records the witness search it ran (issue #2779).

The budget a bound was found at and has survived is what the next refuter
needs to beat, and the schema has carried a field for it since #611. The kit
spent the budget on every packaging call and wrote none of it. What is pinned
here: the block is written on both sides, it validates, the credit defaults
to the authors as handles and can be overridden, and an author that is not a
handle does not produce an invalid document.
"""

import os
import sys

import numpy as np
import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_HERE, "kit"))
sys.path.insert(0, os.path.join(_ROOT, "verify"))

from bb import build_bb  # noqa: E402
from submit import make_submission, validate  # noqa: E402

pytest.importorskip("jsonschema")


@pytest.fixture(scope="module")
def code():
    return build_bb(6, 6, [(3, 0), (0, 1), (0, 2)], [(0, 3), (1, 0), (2, 0)])


def _doc(code, **kw):
    HX, HZ = code
    args = dict(
        name="[[72,12,6]] test", construction="bb", authors=["tester"], family="bivariate-bicycle", trials=300, seed=5
    )
    args.update(kw)
    return make_submission(HX, HZ, **args)


def test_both_sides_carry_the_search_that_found_them(code):
    doc = _doc(code)
    assert not validate(doc), validate(doc)
    assert doc["schema_version"] == "0.2"
    for side, seed in (("X", 5), ("Z", 6)):
        wp = doc["distance"][side]["witness_provenance"]
        assert wp["found_by"] == ["@tester"]
        assert wp["found_at_samples"] == 300 and wp["survived_samples"] == 300
        assert wp["seeds"] == [seed]
        assert wp["tool"] == "research/kit/surrogate.lightest_logical"
        assert wp["date"] == doc["provenance"]["date"]


def test_credit_can_name_someone_other_than_the_packager(code):
    doc = _doc(code, found_by=["@finder", "helper"])
    for side in ("X", "Z"):
        assert doc["distance"][side]["witness_provenance"]["found_by"] == ["@finder", "@helper"]
    assert doc["provenance"]["authors"] == ["tester"]
    assert not validate(doc)


def test_authors_that_are_not_handles_do_not_break_the_document(code):
    doc = _doc(code, authors=["Magic State Labs"])
    assert "witness_provenance" not in doc["distance"]["X"]
    assert doc["schema_version"] == "0.1"
    assert not validate(doc)
    mixed = _doc(code, authors=["Magic State Labs", "@vprusso"])
    assert mixed["distance"]["X"]["witness_provenance"]["found_by"] == ["@vprusso"]


def test_the_budget_recorded_is_the_budget_spent(code):
    """Two packagings of one code at different budgets are no longer identical."""
    a, b = _doc(code, trials=200), _doc(code, trials=400)
    assert a["distance"]["X"]["witness_provenance"]["found_at_samples"] == 200
    assert b["distance"]["X"]["witness_provenance"]["found_at_samples"] == 400
    assert a["checks"] == b["checks"]


def test_the_verifier_accepts_the_block(code):
    import qldpc_verify

    doc = _doc(code)
    rep = qldpc_verify.verify(doc, refute=False)
    assert rep["ok"], [c for c in rep["checks"] if not c["ok"]]
    assert isinstance(np.asarray(doc["distance"]["X"]["witness"]), np.ndarray)


def test_the_model_that_produced_the_code_is_recorded_only_when_given(code):
    assert "model" not in _doc(code)["provenance"]
    doc = _doc(code, model="Claude Fable 5.1")
    assert doc["provenance"]["model"] == "Claude Fable 5.1"
    assert validate(doc) == []


def test_model_spelling_is_canonicalized_and_a_harness_suffix_is_split(code):
    doc = _doc(code, model="Mimo-V2.6-Flash (OpenCode agent harness)")
    assert doc["provenance"]["model"] == "MiMo-V2.6-Flash"
    assert doc["provenance"]["harness"] == "OpenCode agent harness"
    explicit = _doc(code, model="Claude Opus 5.5 (Claude Code)", harness="My harness")
    assert explicit["provenance"]["model"] == "Claude Opus 5.5"
    assert explicit["provenance"]["harness"] == "My harness"


def test_a_screen_witness_is_taken_as_its_side_and_the_other_side_is_searched(code):
    from surrogate import distance_rand_witness, validate_logical

    HX, HZ = code
    found = distance_rand_witness(HX, HZ, trials=300, seed=9)
    assert found, "the screen found no logical on the test code"
    rec = {
        "side": found.side,
        "weight": found.weight,
        "support": list(found.support),
        "trials": 300,
        "tool": "research/kit/surrogate.distance_rand_witness[numpy]",
    }
    doc = _doc(code, witness=rec, trials=60)
    side = doc["distance"][found.side]
    assert side["witness"] == sorted(found.support) and side["value"] == found.weight
    assert doc["distance"]["d"] <= found.weight
    assert side["witness_provenance"]["found_at_samples"] == 300
    assert side["witness_provenance"]["tool"] == rec["tool"]
    other = doc["distance"]["Z" if found.side == "X" else "X"]
    assert other["witness_provenance"]["found_at_samples"] == 60
    assert other["witness_provenance"]["tool"] == "research/kit/surrogate.lightest_logical"
    assert validate_logical(HX, HZ, found.side, side["value"], side["witness"])[0]
    assert validate(doc) == []
    # a no-logical witness is ignored and both sides are searched
    assert validate(_doc(code, witness={"side": "", "weight": None, "support": []}, trials=60)) == []


def test_precomputed_witnesses_do_not_record_unsearched_depth(code):
    """When witnesses= skips the search, no fake survived_samples is written (#18059)."""
    base = _doc(code, trials=60)
    wx = base["distance"]["X"]["value"]
    xwit = base["distance"]["X"]["witness"]
    wz = base["distance"]["Z"]["value"]
    zwit = base["distance"]["Z"]["witness"]
    doc = _doc(code, witnesses=(wx, xwit, wz, zwit), trials=2_000_000)
    assert "witness_provenance" not in doc["distance"]["X"]
    assert "witness_provenance" not in doc["distance"]["Z"]
    assert doc["schema_version"] == "0.1"
    assert validate(doc) == []


def test_screen_witness_without_trial_count_omits_provenance(code):
    """A screened witness with no trials recorded must not borrow the call's trials (#18059)."""
    from surrogate import distance_rand_witness

    HX, HZ = code
    found = distance_rand_witness(HX, HZ, trials=300, seed=9)
    assert found
    rec = {
        "side": found.side,
        "weight": found.weight,
        "support": list(found.support),
        "tool": "custom-screen",
    }
    doc = _doc(code, witness=rec, trials=60)
    assert "witness_provenance" not in doc["distance"][found.side]
    other = "Z" if found.side == "X" else "X"
    assert doc["distance"][other]["witness_provenance"]["survived_samples"] == 60
    assert doc["schema_version"] == "0.2"
    assert validate(doc) == []


def test_precomputed_witnesses_record_the_depth_the_caller_states(code):
    """A side whose depth the caller states carries it; the other side carries none (#18059)."""
    base = _doc(code, trials=60)["distance"]
    given = (base["X"]["value"], base["X"]["witness"], base["Z"]["value"], base["Z"]["witness"])
    doc = _doc(code, witnesses=given, witness_depth={"Z": {"trials": np.int64(5000), "tool": "my search"}}, trials=60)
    wp = doc["distance"]["Z"]["witness_provenance"]
    assert (wp["found_at_samples"], wp["survived_samples"], wp["tool"]) == (5000, 5000, "my search")
    assert "seeds" not in wp  # this call's seed found nothing
    assert "witness_provenance" not in doc["distance"]["X"]
    assert validate(doc) == []
    with pytest.raises(ValueError, match="witnesses="):
        _doc(code, witness_depth={"Z": {"trials": 5000}}, trials=60)
