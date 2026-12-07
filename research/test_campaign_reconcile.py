"""Retracting ladder-refuted survivors by the code's checks hash (issue #8509).

The deep trial ladder is stochastic in its sampling seed, so one staged code
can be submittable under one gate run and cut under another. The ledger's
survivor rows carry the code's checks hash, and ``Ledger.retract_refuted``
moves every row of a code any seed refuted into ``retracted``, matching on
that hash (or the gate fingerprint for rows recorded before it), never on
``(n, k, d)``, which a different code can share.
"""

import copy
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(_HERE, "kit"), os.path.join(os.path.dirname(_HERE), "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qldpc_verify as qv  # noqa: E402
from campaign import Campaign, Ledger, reconcile_ladder, validate_campaign  # noqa: E402
from test_campaign import camp  # noqa: E402

# two different codes with the same (n, k, d): the Steane code and a qubit relabeling of it
STEANE = [[0, 1, 2, 3], [1, 2, 4, 5], [2, 3, 5, 6]]
RELABELED = [[0, 1, 2, 4], [1, 2, 3, 5], [2, 4, 5, 6]]


def _doc(rows):
    return {"n": 7, "k": 1, "distance": {"d": 3}, "checks": {"X": rows, "Z": copy.deepcopy(rows)}}


def _verdict(fp, advancing=True):
    return {
        "passed": True,
        "candidate": {"n": 7, "k": 1, "d": 3, "fingerprint": fp, "weight_class": "weight-4"},
        "gates": {"novelty": {"board_advancing": advancing, "cell": ["unrestricted", "weight-4"]}},
        "labels": ["passed"],
    }


def _record(fp, *, held, corrected=None):
    rec = _verdict(fp)
    if held:
        rec["submittable"] = True
        rec["deep_verify"] = {"status": "ran", "screened_d": 3, "corrected_d": 3, "submittable": True}
    else:
        rec["submittable"] = False
        rec["deep_verify"] = {"status": "ran", "screened_d": 3, "corrected_d": corrected, "submittable": False}
    return rec


def _ledger():
    return Ledger(Campaign(validate_campaign(camp())))


def test_survivor_rows_carry_the_checks_hash():
    led = _ledger()
    led.start_experiment("bivariate-bicycle", seed=0)
    row = led.record_candidate(_doc(STEANE), _verdict("fpA"))
    assert row["checks_sha256"] == qv.checks_sha256(_doc(STEANE))
    assert led._find_survivor({"checks_sha256": row["checks_sha256"]}) == 0


def test_a_cut_under_one_seed_retracts_the_code_held_under_another_and_spares_a_same_parameter_code():
    led = _ledger()
    led.start_experiment("bivariate-bicycle", seed=0)
    led.record_candidate(_doc(STEANE), _verdict("fpA"))  # seed 0 held it
    led.record_candidate(_doc(RELABELED), _verdict("fpB"))  # a different code, same [[7,1,3]]
    led.end_experiment()
    led.start_experiment("bivariate-bicycle", seed=1)
    led.record_candidate(_doc(STEANE), _verdict("fpA"))  # seed 1 found it again
    led.end_experiment()
    assert led.frontier_advances == 3
    staged = [
        (_doc(STEANE), _record("fpA", held=True)),
        (_doc(STEANE), _record("fpA", held=False, corrected=2)),
        (_doc(STEANE), _record("fpA", held=False, corrected=2)),
        (_doc(RELABELED), _record("fpB", held=True)),
    ]
    groups = reconcile_ladder(staged)
    a, b = qv.checks_sha256(_doc(STEANE)), qv.checks_sha256(_doc(RELABELED))
    assert groups[a]["held"] and groups[a]["corrected"] == 2 and groups[a]["records"] == 3
    assert groups[b]["held"] and groups[b]["corrected"] is None
    out = led.retract_refuted(staged)
    assert len(out) == 2 and all(r["d"] == 2 and r["recorded"]["checks_sha256"] == a for r in out)
    assert "another seed held it" in out[0]["reason"]
    assert [r["checks_sha256"] for r in led.survivors] == [b]  # the (n, k, d) twin survives
    assert led.frontier_advances == 1 and len(led.retracted) == 2
    summary = led.summary()
    assert summary["frontier_advances"] == 1 and len(summary["survivors"]) == 1 and len(summary["retracted"]) == 2


def test_rows_recorded_before_the_hash_match_on_the_gate_fingerprint_not_on_parameters():
    led = _ledger()
    led.start_experiment("bivariate-bicycle", seed=0)
    led.record_candidate(_doc(STEANE), _verdict("fpA"))
    led.record_candidate(_doc(RELABELED), _verdict("fpB"))
    led.end_experiment()
    for r in led.survivors:  # a journal written before issue #8509
        r.pop("checks_sha256")
    out = led.retract_refuted([(_doc(STEANE), _record("fpA", held=False, corrected=2))])
    assert len(out) == 1 and out[0]["fingerprint"] == "fpA"
    assert [r["fingerprint"] for r in led.survivors] == ["fpB"]


def test_a_hold_everywhere_retracts_nothing_and_dedup_keeps_one_row_per_code():
    led = _ledger()
    led.start_experiment("bivariate-bicycle", seed=0)
    led.record_candidate(_doc(STEANE), _verdict("fpA"))
    led.record_candidate(_doc(STEANE), _verdict("fpA"))
    led.end_experiment()
    assert led.retract_refuted([(_doc(STEANE), _record("fpA", held=True))]) == []
    dropped = led.dedup_survivors()
    assert len(dropped) == 1 and len(led.survivors) == 1 and led.frontier_advances == 1
