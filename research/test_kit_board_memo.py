"""The kit's board readers point the verifier's memo at the per-user directory (issue #7740).

The CLI did this since issue #7381 and the kit did not, so `coordination.py
gate` in a fresh worktree paid the structural pass that `./qldpc targets` had
just memoized elsewhere. `board_memo.apply_default` is now the one rule for
both: a caller's value wins (empty keeps the memo off, as the suite's
conftest sets), CI is left alone, and otherwise the shared directory is set.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(_HERE, "kit"), os.path.join(os.path.dirname(_HERE), "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import board_memo  # noqa: E402
import coordination  # noqa: E402
import prescreen  # noqa: E402


def test_an_unset_environment_gets_the_shared_directory(monkeypatch, tmp_path):
    monkeypatch.delenv(board_memo.ENV, raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    path = board_memo.apply_default()
    assert path == os.path.join(str(tmp_path / "xdg"), "qldpc", "boardcache") == os.environ[board_memo.ENV]
    assert board_memo.apply_default() is None and os.environ[board_memo.ENV] == path


def test_a_callers_choice_is_kept_including_off_and_ci_is_left_alone(monkeypatch, tmp_path):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv(board_memo.ENV, str(tmp_path / "mine"))
    assert board_memo.apply_default() is None and os.environ[board_memo.ENV] == str(tmp_path / "mine")
    monkeypatch.setenv(board_memo.ENV, "")
    assert board_memo.apply_default() is None and os.environ[board_memo.ENV] == ""
    monkeypatch.delenv(board_memo.ENV)
    monkeypatch.setenv("CI", "true")
    assert board_memo.apply_default() is None and board_memo.ENV not in os.environ


def test_the_cli_and_the_kit_name_the_same_directory(monkeypatch, tmp_path):
    sys.path.insert(0, os.path.join(os.path.dirname(_HERE), "cli"))
    import qldpc

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert qldpc._shared_board_memo_dir() == board_memo.shared_dir()
    assert qldpc.BOARD_MEMO_ENV == board_memo.ENV


def test_the_prescreen_index_applies_the_default_before_reading_the_board(monkeypatch, tmp_path):
    monkeypatch.delenv(board_memo.ENV, raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    seen = {}

    def fake_entries():
        seen["memo"] = os.environ.get(board_memo.ENV)
        return []

    monkeypatch.setattr(prescreen.validate_candidate, "_board_entries", fake_entries)
    monkeypatch.setattr(prescreen, "_CACHE", {})
    assert prescreen.board_index(refresh=True) == []
    assert seen["memo"] == board_memo.shared_dir()


def test_the_gate_applies_the_default_and_keeps_the_suites_off_switch(monkeypatch, tmp_path):
    monkeypatch.delenv(board_memo.ENV, raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert callable(coordination._gate())
    assert os.environ[board_memo.ENV] == board_memo.shared_dir()
    monkeypatch.setenv(board_memo.ENV, "")  # what conftest sets for every test
    coordination._gate()
    assert os.environ[board_memo.ENV] == ""
