"""``search.py``'s deadline, board bar, command line, and spec round trip (issue #7693).

An audited run probed ``search.py --help`` and got a quarter-hour demo
sweep; a timed-out sweep kept nothing it had screened; the funnel packaged a
code the board dominated; and a sampler's spec did not rebuild through the
constructor its docstring named. Each of those is a test here. The board is
injected, so nothing reads or memoizes the real one.
"""

import json
import os
import subprocess
import sys
import time

import numpy as np
import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "kit"))

import rebuild as R  # noqa: E402
import search as S  # noqa: E402
from bb import build_bb  # noqa: E402

SEARCH = os.path.join(_HERE, "kit", "search.py")


def _bb(l, m, A, B):  # noqa: E741
    HX, HZ = build_bb(l, m, A, B)
    return ({"family": "bb", "l": l, "m": m, "A": A, "B": B}, HX, HZ)


BB72 = _bb(6, 6, [(3, 0), (0, 1), (0, 2)], [(0, 3), (1, 0), (2, 0)])  # [[72,12,6]] w=6
BB90 = _bb(15, 3, [(9, 0), (0, 1), (0, 2)], [(0, 0), (2, 1), (7, 2)])  # another weight-6 code


def _row(slug, n, k, d, w):
    return {
        "slug": slug,
        "n": n,
        "k": k,
        "d": d,
        "w": w,
        "code_type": "CSS",
        "weight_class": S.weight_class(w),
        "locality_class": "unrestricted",
    }


def test_help_answers_at_once_and_runs_no_sweep():
    t0 = time.monotonic()
    proc = subprocess.run([sys.executable, SEARCH, "--help"], capture_output=True, text=True, check=False)
    assert proc.returncode == 0 and "--sampler" in proc.stdout and "--max-seconds" in proc.stdout
    assert time.monotonic() - t0 < 20  # the old module ran a 300-candidate sweep here
    bare = subprocess.run([sys.executable, SEARCH], capture_output=True, text=True, check=False)
    assert bare.returncode == 2 and "--sampler" in bare.stderr  # usage, not a demo


def test_the_board_bar_drops_or_flags_a_dominated_record_at_the_screened_distance():
    rows = [_row("36-12-8", 36, 12, 8, 6)]  # beats [[72,12,d]] w=6 for every d <= 8
    audit = {}
    recs = S.screen([BB72], trials=100, seed=0, board=None, dominated="drop", board_rows=rows, audit=audit)
    assert recs == [] and audit["rejected_board_dominated"] == 1 and audit["flagged_board_dominated"] == 0
    audit = {}
    recs = S.screen([BB72], trials=100, seed=0, board=None, dominated="flag", board_rows=rows, audit=audit)
    assert len(recs) == 1 and recs[0]["dominated_by"] == ["[[36,12,8]] w=6 36-12-8.json"]
    assert audit["flagged_board_dominated"] == 1 and audit["rejected_board_dominated"] == 0
    # a tie or a heavier rival is not dominance, and None skips the comparison
    tie = [_row("72-12-6", 72, 12, recs[0]["d"], 6)]
    assert len(S.screen([BB72], trials=100, seed=0, board=None, dominated="drop", board_rows=tie)) == 1
    heavy = [_row("36-12-9", 36, 12, 9, 10)]
    assert len(S.screen([BB72], trials=100, seed=0, board=None, dominated="drop", board_rows=heavy)) == 1
    plain = S.screen([BB72], trials=100, seed=0, board=None, dominated=None, board_rows=rows)
    assert len(plain) == 1 and "dominated_by" not in plain[0]
    with pytest.raises(ValueError, match="dominated must be"):
        S.screen([BB72], trials=10, board=None, dominated="maybe")


def test_board_points_reads_a_codes_directory_into_frontier_rows(tmp_path):
    doc = {
        "n": 7,
        "k": 1,
        "code_type": "CSS",
        "distance": {"d": 3},
        "checks": {"X": [[0, 1, 2, 3], [1, 2, 4, 5], [2, 3, 5, 6]], "Z": [[0, 1, 2, 3], [1, 2, 4, 5], [2, 3, 5, 6]]},
    }
    (tmp_path / "7-1-3.json").write_text(json.dumps(doc))
    (tmp_path / "broken.json").write_text("{")
    rows = S.board_points(str(tmp_path))
    assert rows == [_row("7-1-3", 7, 1, 3, 4)]


def test_the_deadline_returns_what_was_screened_and_says_so():
    def slow_candidates():
        for i in range(6):
            yield BB72 if i == 0 else BB90
            time.sleep(0.3)

    audit = {}
    t0 = time.monotonic()
    recs = S.screen(slow_candidates(), trials=50, seed=0, board=None, max_seconds=0.5, audit=audit)
    assert audit["deadline_hit"] is True and audit["candidates"] < 6
    assert 1 <= len(recs) <= 2 and time.monotonic() - t0 < 2.5
    assert audit["seconds"] >= 0.5
    audit = {}
    recs = S.screen([BB72, BB90], trials=50, seed=0, board=None, audit=audit)
    assert audit["deadline_hit"] is False and len(recs) == 2


@pytest.mark.parametrize(
    "sampler, kwargs",
    [
        (S.sample_bb, {"l_range": (4, 8), "m_range": (3, 6), "weight": 3}),
        (S.sample_dihedral, {"m_range": (6, 10), "weight": 3}),
        (S.sample_metacyclic, {"order_range": (20, 40), "weight": 3}),
        (S.sample_kasai_affine, {"q_range": (5, 7), "weight": 3}),
        (S.sample_bbga, {"p_range": (1, 2), "q_range": (1, 2), "max_n": 200}),
    ],
)
def test_every_sampled_spec_rebuilds_to_the_same_code(sampler, kwargs):
    made = 0
    for spec, HX, HZ in sampler(3, seed=5, **kwargs):
        recipe = R.recipe_of(spec)
        assert recipe and "." in recipe["constructor"], spec
        HX2, HZ2 = R.from_spec(spec)
        assert S.fingerprint(HX2, HZ2) == S.fingerprint(HX, HZ), spec
        made += 1
    assert made >= 1


def test_the_bb_recipe_names_the_constructors_arguments():
    spec, HX, HZ = BB72
    recipe = R.recipe_of(spec)
    assert recipe == {
        "constructor": "bb.build_bb",
        "params": {"l": 6, "m": 6, "A_terms": spec["A"], "B_terms": spec["B"]},
    }
    assert R.recipe_of({"constructor": "bb.build_bb", "params": {"l": 1}}) == {
        "constructor": "bb.build_bb",
        "params": {"l": 1},
    }
    assert R.recipe_of({"family": "unknown"}) is None and R.recipe_of("bb") is None
    with pytest.raises(ValueError, match="no recipe"):
        R.from_spec({"family": "unknown"})
    with pytest.raises(ValueError, match="lacks 'm'"):
        R.recipe_of({"family": "bb", "l": 6, "A": [], "B": []})


def test_the_cli_sweeps_writes_a_report_and_honors_its_flags(tmp_path):
    out = tmp_path / "sweep.json"
    proc = subprocess.run(
        [
            sys.executable,
            SEARCH,
            "--sampler",
            "bb",
            "--num",
            "12",
            "--seed",
            "3",
            "--sampler-args",
            '{"l_range": [4, 6], "m_range": [3, 4], "weight": 3}',
            "--trials",
            "50",
            "--backend",
            "numpy",
            "--board",
            "none",
            "--dominated",
            "none",
            "--max-seconds",
            "60",
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-800:]
    report = json.loads(out.read_text())
    assert report["sampler"] == "bb" and report["settings"]["max_seconds"] == 60 and report["audit"]["candidates"] == 12
    assert report["sampler_args"]["l_range"] == [4, 6]
    assert all(r["recipe"]["constructor"] == "bb.build_bb" for r in report["records"])
    assert "search: bb x 12" in proc.stderr and "record(s)" in proc.stderr
    bad = subprocess.run(
        [sys.executable, SEARCH, "--sampler", "bb", "--sampler-args", "[1]"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 1 and "JSON object" in bad.stderr


def test_the_tally_still_counts_the_prepass_outcomes():
    assert "rejected_board_dominated" in S.PREPASS_COUNTS and "flagged_board_dominated" in S.PREPASS_COUNTS
    audit = {}
    S.screen([BB72, BB72], trials=20, seed=0, board=None, audit=audit)
    assert audit["rejected_repeat"] == 1 and audit["rejected_board_dominated"] == 0
    assert isinstance(np.asarray(BB72[1]).shape[1], int)


def test_survivors_are_kept_with_their_matrices_and_written_as_they_are_admitted(tmp_path):
    recs = S.screen([BB72, BB90], trials=50, seed=0, board=None, keep_matrices=True)
    assert all(r["HX"].shape[1] == r["n"] and r["checks"]["X"][0] == sorted(r["checks"]["X"][0]) for r in recs)
    assert S.fingerprint(recs[0]["HX"], recs[0]["HZ"]) == recs[0]["fingerprint"]
    out = tmp_path / "survivors"

    def cut_short():
        yield BB72
        yield BB90
        time.sleep(0.6)
        yield BB72

    audit = {}
    recs = S.screen(cut_short(), trials=50, seed=0, board=None, survivors_dir=str(out), max_seconds=0.3, audit=audit)
    written = sorted(p.name for p in out.iterdir())
    assert written == sorted(f"{r['fingerprint']}.json" for r in recs) and len(written) == 2
    row = json.loads((out / written[0]).read_text())
    assert row["checks"]["X"] and row["recipe"]["constructor"] == "bb.build_bb" and "HX" not in row
    assert audit["deadline_hit"] is True
