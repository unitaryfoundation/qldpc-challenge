"""search.screen's deadline, progress, backend note, and command line (issues #7693, #7694)."""

import os
import sys
import time

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.join(HERE, "kit") not in sys.path:
    sys.path.insert(0, os.path.join(HERE, "kit"))

import search as S  # noqa: E402
import surrogate  # noqa: E402

STEANE = np.array([[1, 1, 1, 1, 0, 0, 0], [1, 1, 0, 0, 1, 1, 0], [1, 0, 1, 0, 1, 0, 1]], dtype=np.uint8)


def steane_forever():
    """Yield distinct-looking specs over one code without end; the dedup keeps one record."""
    i = 0
    while True:
        i += 1
        yield {"i": i}, STEANE, STEANE


def test_a_deadline_returns_what_was_screened_and_says_so():
    audit = {}
    started = time.monotonic()
    recs = S.screen(steane_forever(), trials=20, board=None, audit=audit, max_seconds=0.3)
    assert time.monotonic() - started < 5
    assert audit["stopped"] == "deadline" and audit["seconds"] >= 0.3
    assert audit["screened"] >= 1 and len(recs) == 1 and recs[0]["n"] == 7


def test_a_sweep_that_ends_on_its_own_is_exhausted():
    audit = {}
    recs = S.screen(iter([({"i": 1}, STEANE, STEANE)]), trials=20, board=None, audit=audit)
    assert audit["stopped"] == "exhausted" and audit["screened"] == 1 and len(recs) == 1
    with pytest.raises(ValueError):
        S.screen(iter([]), board=None, max_seconds=0)


FOUR = np.array([[1, 1, 1, 1]], dtype=np.uint8)
SIX_X = np.array([[1, 1, 0, 0, 1, 1]], dtype=np.uint8)
SIX_Z = np.array([[1, 1, 1, 1, 0, 0]], dtype=np.uint8)


def test_progress_lines_go_to_stderr_and_are_flushed(capsys):
    # three distinct codes: a repeat is rejected before the screen and does not count as screened
    cands = [({"i": 0}, STEANE, STEANE), ({"i": 1}, FOUR, FOUR), ({"i": 2}, SIX_X, SIX_Z), ({"i": 3}, STEANE, STEANE)]
    audit = {}
    S.screen(iter(cands), trials=20, board=None, progress=1, audit=audit)
    err = capsys.readouterr().err
    assert "screened 1 candidates" in err and "screened 3 candidates" in err
    assert audit["screened"] == 3 and audit["rejected_repeat"] == 1


def test_the_backend_note_prints_once_and_only_when_the_accelerator_is_built(monkeypatch, capsys):
    monkeypatch.setattr(S, "_BACKEND_NOTED", False)
    monkeypatch.setattr(surrogate, "_fast", None)
    assert S.backend_note("numpy") is None
    monkeypatch.setattr(surrogate, "_fast", object())
    line = S.backend_note("numpy")
    assert line and "backend='fast'" in line and "not comparable" in line
    assert S.backend_note("numpy") is None  # once per process
    monkeypatch.setattr(S, "_BACKEND_NOTED", False)
    assert S.backend_note("fast") is None and S.backend_note("auto") is None
    assert "gf2_fast is built" in capsys.readouterr().err


def test_the_unavailable_reason_names_the_interpreter_and_the_builds():
    reason = surrogate.fast_unavailable_reason()
    assert "gf2_fast is unavailable" in reason and sys.executable in reason and "make fast" in reason
    tag = sys.implementation.cache_tag
    assert tag in reason


def test_main_needs_arguments_and_help_runs_no_sweep(capsys):
    with pytest.raises(SystemExit) as stop:
        S.main([])
    assert stop.value.code == 2
    with pytest.raises(SystemExit) as stop:
        S.main(["--help"])
    assert stop.value.code == 0
    assert "--max-seconds" in capsys.readouterr().out


@pytest.mark.fullboard
def test_main_runs_a_small_sweep_and_writes_the_record(tmp_path, capsys):
    out = tmp_path / "sweep.json"
    rc = S.main(
        [
            "--sampler",
            "bb",
            "--num",
            "6",
            "--seed",
            "3",
            "--trials",
            "20",
            "--board",
            "none",
            "--progress",
            "0",
            "--json",
            str(out),
        ]
    )
    assert rc == 0 and out.is_file()
    text = capsys.readouterr().out
    assert "screened" in text and "exhausted" in text
    import json

    rec = json.loads(out.read_text(encoding="utf-8"))
    assert rec["audit"]["stopped"] == "exhausted" and rec["args"]["sampler"] == "bb"


# issue #7693 (on top of #7721's command line): the board's bar, survivor files, sampler arguments, and spec recipes

import json  # noqa: E402

import rebuild as R  # noqa: E402
from bb import build_bb  # noqa: E402

SEARCH = os.path.join(HERE, "kit", "search.py")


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
    assert S.board_points(str(tmp_path)) == [_row("7-1-3", 7, 1, 3, 4)]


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
    assert R.recipe_of(spec) == {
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
    assert audit["stopped"] == "deadline"


def test_the_command_line_takes_sampler_arguments_the_bar_and_a_survivors_dir(tmp_path, capsys):
    out = tmp_path / "sweep.json"
    rc = S.main(
        [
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
            "--board",
            "none",
            "--dominated",
            "none",
            "--progress",
            "0",
            "--survivors-dir",
            str(tmp_path / "surv"),
            "--json",
            str(out),
        ]
    )
    assert rc == 0
    report = json.loads(out.read_text())
    assert report["audit"]["candidates"] == 12 and report["args"]["sampler_args"].startswith("{")
    assert all(r["recipe"]["constructor"] == "bb.build_bb" for r in report["records"])
    assert len(list((tmp_path / "surv").iterdir())) == len(report["records"])
    with pytest.raises(SystemExit, match="JSON object"):
        S.main(["--sampler", "bb", "--num", "2", "--sampler-args", "[1]", "--board", "none"])
    capsys.readouterr()


def test_the_tally_keeps_the_new_counts_at_zero_when_the_bar_is_off():
    assert "rejected_board_dominated" in S.PREPASS_COUNTS and "flagged_board_dominated" in S.PREPASS_COUNTS
    audit = {}
    S.screen([BB72, BB72], trials=20, seed=0, board=None, audit=audit)
    assert audit["rejected_repeat"] == 1 and audit["rejected_board_dominated"] == 0


def test_every_record_keeps_the_lightest_logical_the_screen_found(tmp_path):
    """The witness the screen paid for travels with the record and packages without a second search (issue #7740)."""
    from submit import make_submission
    from surrogate import validate_logical

    def two():
        yield BB72
        yield BB90

    recs = S.screen(two(), min_k=1, trials=120, seed=3, board=None, keep_matrices=True)
    assert len(recs) == 2
    for rec in recs:
        w = rec["witness"]
        assert w["side"] in ("X", "Z") and w["weight"] == rec["d"] and w["trials"] == 120
        assert w["tool"].startswith("research/kit/surrogate.distance_rand_witness")
        assert validate_logical(rec["HX"], rec["HZ"], w["side"], w["weight"], w["support"])[0]
    rec = recs[0]
    doc = make_submission(
        rec["HX"], rec["HZ"], name="t", construction="bb", authors=["t"], witness=rec["witness"], trials=40
    )
    assert doc["distance"]["d"] <= rec["d"]
    assert doc["distance"][rec["witness"]["side"]]["witness"] == sorted(rec["witness"]["support"])
