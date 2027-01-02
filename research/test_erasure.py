"""research/kit/erasure.py: the exact erasure test, the enumerator, the sampled rate, and the witness check (#5808)."""

import itertools
import json
import math
import os
import sys
from collections import Counter

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.join(HERE, "kit") not in sys.path:
    sys.path.insert(0, os.path.join(HERE, "kit"))
ROOT = os.path.dirname(HERE)

import erasure as E  # noqa: E402
from erasure_pairs import pair_loss_histogram  # noqa: E402

STEANE = np.array([[1, 1, 1, 1, 0, 0, 0], [1, 1, 0, 0, 1, 1, 0], [1, 0, 1, 0, 1, 0, 1]], dtype=np.int8)
FOUR = np.array([[1, 1, 1, 1]], dtype=np.int8)
# the [[5,1,3]] code, generators XZZXI and its cyclic shifts
FIVE_X = np.array([[1, 0, 0, 1, 0], [0, 1, 0, 0, 1], [1, 0, 1, 0, 0], [0, 1, 0, 1, 0]], dtype=np.int8)
FIVE_Z = np.array([[0, 1, 1, 0, 0], [0, 0, 1, 1, 0], [0, 0, 0, 1, 1], [1, 0, 0, 0, 1]], dtype=np.int8)


def entry(slug):
    with open(os.path.join(ROOT, "codes", f"{slug}.json"), encoding="utf-8") as f:
        return json.load(f)


def test_steane_erasures_below_the_distance_are_correctable_and_the_lines_are_not():
    assert E.css_erasure_correctable(STEANE, STEANE, [0, 1])["ok"]
    assert E.css_erasure_correctable(STEANE, STEANE, [])["ok"]
    triples = list(itertools.combinations(range(7), 3))
    lost = [t for t in triples if not E.css_erasure_correctable(STEANE, STEANE, t)["ok"]]
    assert (
        len(lost) == 7 and len(triples) == 35
    )  # the seven lines of the Fano plane lose information, 28 triples do not
    for t in lost:  # a line carries both an X and a Z logical in the self-dual Steane code
        assert E.css_erasure_correctable(STEANE, STEANE, t) == {"X": False, "Z": False, "ok": False}
    assert E.erasure_enumerator("CSS", STEANE, STEANE, 4) == {1: 0, 2: 0, 3: 7, 4: 28}


# Cross-Vandeth [[8,1,3]] representatives, qubit 0 on the left (issue #12684).
# Qiskit-QEC 0dff1fd32da4, codes_n_8_k_1.json. Counts independently checked by
# Pauli enumeration: github.com/Lucas-Fonzo/conditional-erasure-profiles
EIGHT_QUBIT_CODES = {
    810: "XIIIIIZZ XIIXZIII IXXIZIZI IZZIIXIZ ZZIZIIXI YIIYIZIX ZIYIXIIY",
    925: "XIIIIIZZ IXIIIZZI XIXXIZII IIZYYIZI IZIZXXII ZIYIXIIY IZXIIIXX",
    926: "IXIIIZZI IIXIZZII IIIXZIZZ IZZIIXIZ ZIIIXXXI ZIXZIIIX XIZZXIZI",
}


def eight_qubit_checks(index):
    rows = EIGHT_QUBIT_CODES[index].split()
    x = np.array([[p in "XY" for p in row] for row in rows], dtype=np.int8)
    z = np.array([[p in "ZY" for p in row] for row in rows], dtype=np.int8)
    return x, z


@pytest.mark.parametrize(
    "index, expected",
    [
        (810, {9: 2, 10: 4, 11: 1, 12: 6, 13: 5, 14: 8, 15: 2}),
        (925, {8: 2, 10: 3, 11: 2, 12: 3, 13: 10, 14: 6, 15: 2}),
        (926, {8: 2, 10: 3, 11: 2, 12: 2, 13: 12, 14: 5, 15: 2}),
    ],
)
def test_equal_erasure_counts_can_hide_different_pair_risks(index, expected):
    x, z = eight_qubit_checks(index)
    assert E.erasure_enumerator("stabilizer", x, z, 8) == {1: 0, 2: 0, 3: 10, 4: 58, 5: 56, 6: 28, 7: 8, 8: 1}

    # Henryk Soboń's singleton comparison (#12684): keep each qubit's counts
    # together across weights. Only weights 3 and 4 mix successes and failures.
    # Count each failing four-set once for each of its six possible starting pairs.
    singles = [[0, 0] for _ in range(8)]
    pairs = Counter({pair: 0 for pair in itertools.combinations(range(8), 2)})
    for weight in (3, 4):
        for erased in itertools.combinations(range(8), weight):
            if E.stabilizer_erasure_correctable(x, z, erased):
                continue
            for q in erased:
                singles[q][weight - 3] += 1
            if weight == 4:
                pairs.update(itertools.combinations(erased, 2))

    assert sorted(singles) == [[1, 25], [2, 27], [2, 27], [4, 29], [4, 29], [5, 31], [5, 31], [7, 33]]
    # Distribution of failing continuations out of 15 over the 28 starting pairs.
    assert Counter(pairs.values()) == expected


def test_logical_loss_histogram_after_erasing_1_and_5_in_class_926():
    x, z = eight_qubit_checks(926)
    qubits = set(range(8))
    initial = {1, 5}
    by_dimension = {0: set(), 1: set(), 2: set()}

    # In Lucas Fonzo's example k = 1, so the logical Pauli dimensions on
    # an erased set and its complement sum to 2. Correctability means j = 0.
    for pair in itertools.combinations(sorted(qubits - initial), 2):
        erased = initial.union(pair)
        if E.stabilizer_erasure_correctable(x, z, sorted(erased)):
            j = 0
        elif E.stabilizer_erasure_correctable(x, z, sorted(qubits - erased)):
            j = 2
        else:
            j = 1
        by_dimension[j].add(pair)

    assert by_dimension[0] == {(0, 6), (2, 3), (2, 4), (2, 6), (2, 7), (3, 6), (6, 7)}
    assert by_dimension[2] == {(0, 2)}
    assert {j: len(pairs) for j, pairs in by_dimension.items()} == {0: 7, 1: 7, 2: 1}


def test_pair_loss_histogram_worked_examples():
    assert pair_loss_histogram("CSS", STEANE, STEANE, [0]) == {0: 12, 2: 3}
    x, z = eight_qubit_checks(926)
    assert pair_loss_histogram("stabilizer", x, z, [1, 5]) == {0: 7, 1: 7, 2: 1}
    assert pair_loss_histogram("CSS", FOUR, FOUR, [0, 1, 2]) == {}
    assert pair_loss_histogram("CSS", FOUR, FOUR, [0, 1]) == {4: 1}
    for invalid in ([0, 0], [-1], [4], [True], [1.5]):
        with pytest.raises(ValueError):
            pair_loss_histogram("CSS", FOUR, FOUR, invalid)


@pytest.mark.parametrize("index", [810, 925, 926])
def test_pair_loss_histogram_all_eight_qubit_backgrounds(index):
    x, z = eight_qubit_checks(index)
    qubits = set(range(8))
    for weight in range(9):
        for initial in itertools.combinations(range(8), weight):
            by_dimension = Counter()
            for pair in itertools.combinations(sorted(qubits - set(initial)), 2):
                erased = set(initial).union(pair)
                if E.stabilizer_erasure_correctable(x, z, sorted(erased)):
                    j = 0
                elif E.stabilizer_erasure_correctable(x, z, sorted(qubits - erased)):
                    j = 2
                else:
                    j = 1
                by_dimension[j] += 1
            assert pair_loss_histogram("stabilizer", x, z, initial) == dict(by_dimension)


def test_the_monte_carlo_rate_agrees_with_the_exact_failure_polynomial():
    # every 5-, 6-, 7-set of the Fano plane contains a line, so the polynomial is complete
    counts = {3: 7, 4: 28, 5: 21, 6: 7, 7: 1}
    p = 0.1
    exact = sum(c * p**w * (1 - p) ** (7 - w) for w, c in counts.items())
    r = E.erasure_failure_rate("CSS", STEANE, STEANE, p, trials=4000, seed=3)
    assert r["ci95"][0] <= exact <= r["ci95"][1], (exact, r)
    assert math.isclose(exact, 0.00681, rel_tol=0.01)


def test_the_four_two_two_code_detects_but_cannot_correct_an_erased_pair():
    assert E.css_erasure_correctable(FOUR, FOUR, [2])["ok"]
    assert E.erasure_enumerator("CSS", FOUR, FOUR, 2) == {1: 0, 2: 6}  # every pair carries a weight-2 logical
    r = E.erasure_failure_rate("CSS", FOUR, FOUR, 0.1, trials=3000, seed=5)
    exact = 1 - (0.9**4 + 4 * 0.1 * 0.9**3)  # fails exactly when two or more qubits are erased
    assert r["ci95"][0] <= exact <= r["ci95"][1]


def test_the_perfect_five_qubit_code_loses_every_erased_triple():
    assert E.stabilizer_erasure_correctable(FIVE_X, FIVE_Z, [0, 3])
    assert E.erasure_enumerator("stabilizer", FIVE_X, FIVE_Z, 3) == {1: 0, 2: 0, 3: 10}


def test_single_pauli_type_erasures_are_decided_by_one_side():
    # the Shor code, X checks on two blocks at a time and ZZ pairs inside each block
    HX = np.array([[1, 1, 1, 1, 1, 1, 0, 0, 0], [0, 0, 0, 1, 1, 1, 1, 1, 1]], dtype=np.int8)
    HZ = np.array(
        [
            [1, 1, 0, 0, 0, 0, 0, 0, 0],
            [0, 1, 1, 0, 0, 0, 0, 0, 0],
            [0, 0, 0, 1, 1, 0, 0, 0, 0],
            [0, 0, 0, 0, 1, 1, 0, 0, 0],
            [0, 0, 0, 0, 0, 0, 1, 1, 0],
            [0, 0, 0, 0, 0, 0, 0, 1, 1],
        ],
        dtype=np.int8,
    )
    # Z on one qubit per block commutes with both X checks and is no product of ZZ pairs: a Z logical;
    # X on a whole block commutes with every ZZ pair and is no product of the X checks: an X logical
    triple = [0, 3, 6]
    assert E.css_erasure_correctable(HX, HZ, triple) == {"X": True, "Z": False, "ok": False}
    block = [0, 1, 2]
    assert E.css_erasure_correctable(HX, HZ, block) == {"X": False, "Z": True, "ok": False}
    assert not E.correctable("CSS", HX, HZ, triple, side="Z") and E.correctable("CSS", HX, HZ, triple, side="X")
    assert not E.correctable("CSS", HX, HZ, block, side="X") and E.correctable("CSS", HX, HZ, block, side="Z")


def test_the_profile_reads_the_board_entry_and_checks_its_witnesses():
    doc = entry("7-1-3")
    prof = E.erasure_profile(doc, ps=(0.1,), trials=500, seed=1, sides=("both", "X", "Z"), exact_upto=3)
    w = prof["witnesses"]
    assert w["consistent"] and w["erasure_distance"] == 3 and w["equals_d"] is True
    assert prof["uncorrectable_sets"] == {1: 0, 2: 0, 3: 7}
    assert set(prof["rates"]) == {"both", "X", "Z"} and prof["rates"]["both"][0]["p"] == 0.1
    assert "2t + e < 3" in prof["budget"]
    text = E.format_profile(prof)
    assert "erasure distance 3" in text and "uncorrectable erasure sets by size: 1: 0, 2: 0, 3: 7" in text


def test_a_stabilizer_entry_profiles_without_sides():
    doc = entry("5-1-3")
    prof = E.erasure_profile(doc, ps=(0.1,), trials=300, seed=1, sides=("both", "X"))
    assert prof["code_type"] == "stabilizer" and list(prof["rates"]) == ["both"]
    assert prof["witnesses"]["consistent"]


def test_main_writes_a_json_profile(tmp_path, capsys):
    out = tmp_path / "p.json"
    rc = E.main([os.path.join(ROOT, "codes", "4-2-2.json"), "--p", "0.1", "--trials", "200", "--json", str(out)])
    assert rc == 0 and "erasure distance 2" in capsys.readouterr().out
    rec = json.loads(out.read_text(encoding="utf-8"))
    assert rec["d"] == 2 and rec["rates"]["both"][0]["trials"] == 200


def test_the_sampling_test_gives_the_verdict_of_the_full_width_ranks():
    """erasure_test reads the erased columns only; correctable is the reference it must equal."""
    rng = np.random.default_rng(7)
    seen = set()
    for slug in ("7-1-3", "72-12-6", "5-1-3"):
        kind, M1, M2 = E.matrices(entry(slug))
        # a repeated row: the test may not assume independent checks
        M1, M2 = np.vstack([M1, M1[:1]]), np.vstack([M2, M2[:1]])
        for side in (None, "X", "Z") if kind == "CSS" else (None,):
            ok = E.erasure_test(kind, M1, M2, side)
            for p in (0.1, 0.3, 0.5):
                for _ in range(20):
                    lost = np.flatnonzero(rng.random(M1.shape[1]) < p)
                    want = E.correctable(kind, M1, M2, lost, side)
                    assert ok(lost) == want, (slug, side, lost)
                    seen.add((kind, want))
    assert seen == {("CSS", True), ("CSS", False), ("stabilizer", True), ("stabilizer", False)}
