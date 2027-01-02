"""The paired decoder comparison (issue #7901).

The statistic and the correction are checked on synthetic discordant counts,
and the pairing on a real measurement: the per-decoder failure counts it
returns are the ones ``ler_tools.measure_failures`` returns for the same
shots and seed, so the comparison sits on the board's own sample.
"""

import math
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_HERE, "kit"), os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ler_compare as LC  # noqa: E402


def test_mcnemar_on_synthetic_discordant_counts():
    t = LC.mcnemar(10, 10)
    assert t["z"] == 0 and t["p_value"] == 1.0 and t["method"] == "exact"
    t = LC.mcnemar(0, 0)
    assert t["p_value"] == 1.0 and t["method"] == "none"
    # b = 2, c = 12: z = -10/sqrt(14); exact two-sided p = 2 * P[Bin(14, 1/2) <= 2]
    t = LC.mcnemar(2, 12)
    assert t["z"] == pytest.approx(-10 / math.sqrt(14))
    assert t["p_value"] == pytest.approx(2 * sum(math.comb(14, i) for i in range(3)) / 2**14)
    assert LC.mcnemar(12, 2)["p_value"] == t["p_value"] and LC.mcnemar(12, 2)["z"] == -t["z"]
    # one-sided tail capped at 1
    assert LC.mcnemar(7, 7)["p_value"] == 1.0


def test_exact_and_normal_agree_at_the_switch_and_large_counts_use_the_normal():
    b, c = 2400, 2600  # n = 5000, the last exact case
    exact = LC.mcnemar(b, c)
    assert exact["method"] == "exact"
    big = LC.mcnemar(b * 2, c * 2)
    assert big["method"] == "normal" and 0 < big["p_value"] < exact["p_value"]
    # the normal approximation is close to the exact value where both are available
    zc = (abs(b - c) - 1) / math.sqrt(b + c)
    assert exact["p_value"] == pytest.approx(math.erfc(zc / math.sqrt(2)), rel=0.02)


def test_bonferroni_and_the_verdict_read_the_corrected_level():
    assert LC.bonferroni(0.05, 1) == 0.05 and LC.bonferroni(0.05, 10) == pytest.approx(0.005)
    with pytest.raises(ValueError):
        LC.bonferroni(0.05, 0)
    table = {"decoders": ["a", "b"], "only": {"a": 3, "b": 15}}
    one = LC.verdict(table, alpha=0.05, comparisons=1)
    assert one["better"] == "a" and one["mcnemar"]["p_value"] < 0.05
    many = LC.verdict(table, alpha=0.05, comparisons=20)
    assert many["better"] is None and many["level"] == pytest.approx(0.0025)
    tie = LC.verdict({"decoders": ["a", "b"], "only": {"a": 9, "b": 9}})
    assert tie["better"] is None


def test_the_pairing_sits_on_the_same_sample_as_the_point_measurements():
    pytest.importorskip("ldpc", reason="the measured tier needs the `research` extra")
    import json

    import circuit_tools as ct
    import ler_tools as lt
    import numpy as np
    import stim

    doc = json.load(open(os.path.join(_ROOT, "codes", "7-1-3.json")))
    n = doc["n"]

    def M(sup):
        H = np.zeros((len(sup), n), dtype=np.int8)
        for r, s in enumerate(sup):
            for q in s:
                H[r, q] ^= 1
        return H

    HX, HZ = M(doc["checks"]["X"]), M(doc["checks"]["Z"])
    noisy = ct.apply_noise(ct.build_css_memory(HX, HZ, 3, basis="X", sched_seed=0), n, p=0.005)
    dem = ct.derive_dem(noisy)
    shots, seed = 4000, 11
    table = LC.paired_failures(dem, shots, seed, ("bposd-cs-10", "bp-ms-30"), circuit=noisy)
    for dec in ("bposd-cs-10", "bp-ms-30"):
        fails, done = lt.measure_failures(dem, shots, seed, decoder=dec, workers=1)
        assert done == shots and table["failures"][dec] == fails
    a, b = table["decoders"]
    assert table["both"] + table["only"][a] == table["failures"][a]
    assert table["both"] + table["only"][b] == table["failures"][b]
    assert table["both"] + table["only"][a] + table["only"][b] + table["neither"] == shots
    read = LC.verdict(table)
    assert set(read) == {"mcnemar", "alpha", "comparisons", "level", "better"}
    assert read["mcnemar"]["n"] == table["only"][a] + table["only"][b]
    assert isinstance(stim.__version__, str)
    with pytest.raises(ValueError):
        LC.paired_failures(dem, 100, 1, ("bposd-cs-10", "bposd-cs-10"))
