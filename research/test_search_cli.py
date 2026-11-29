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
