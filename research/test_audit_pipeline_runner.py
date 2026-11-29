"""The audit-pipeline runner's environment handling (issues #7693, #7695, #7698).

``run.py`` lives outside the test directories, so it is loaded from its path.
"""

import importlib.util
import json
import os
import stat
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
RUN_PY = os.path.join(os.path.dirname(HERE), ".agents", "skills", "audit-pipeline", "scripts", "run.py")


@pytest.fixture(scope="module")
def runner():
    if not os.path.isfile(RUN_PY):
        pytest.skip("the audit-pipeline skill is not in this checkout")
    spec = importlib.util.spec_from_file_location("audit_run", RUN_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["audit_run"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_uv_is_found_in_the_installer_directories_when_path_lacks_it(runner, tmp_path, monkeypatch):
    home = tmp_path / "home"
    local = home / ".local" / "bin"
    local.mkdir(parents=True)
    fake = local / "uv"
    fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert runner.uv_path() == str(fake)
    assert runner.uv("run", "x") == [str(fake), "run", "x"]
    env = runner.child_env()
    assert env["PATH"].split(os.pathsep)[0] == str(local)
    assert env["PYTHONUNBUFFERED"] == "1" and env["GIT_TERMINAL_PROMPT"] == "0"


def test_uv_on_path_wins_and_a_missing_uv_keeps_the_bare_name(runner, tmp_path, monkeypatch):
    onpath = tmp_path / "bin"
    onpath.mkdir()
    real = onpath / "uv"
    real.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    real.chmod(real.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", str(onpath))
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    assert runner.uv_path() == str(real)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert runner.uv_path() == "uv"


def test_tokens_are_stripped_from_the_child_environment(runner, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "x")
    monkeypatch.setenv("GITHUB_TOKEN", "y")
    env = runner.child_env()
    assert "GH_TOKEN" not in env and "GITHUB_TOKEN" not in env


def test_a_missing_binary_is_an_exit_127_event_with_a_record(runner, tmp_path, monkeypatch):
    run = tmp_path / "run"
    (run / "checkout").mkdir(parents=True)
    meta = {"started": time.time(), "budget_minutes": 30}
    missing = str(tmp_path / "no-such-binary")
    event, output = runner.run_logged(str(run), meta, [missing, "--flag"], "search")
    assert event["exit"] == 127 and not event["timed_out"]
    assert "command not found" in output and os.path.basename(missing) in output
    logged = [json.loads(line) for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert logged[-1]["exit"] == 127 and logged[-1]["label"] == "search"
    assert (run / logged[-1]["output_file"]).is_file()


def test_a_python_child_is_unbuffered(runner, tmp_path):
    run = tmp_path / "run"
    (run / "checkout").mkdir(parents=True)
    meta = {"started": time.time(), "budget_minutes": 30}
    code = "import os, sys; print('flag', os.environ.get('PYTHONUNBUFFERED')); sys.exit(0)"
    event, output = runner.run_logged(str(run), meta, [sys.executable, "-c", code], "probe")
    assert event["exit"] == 0 and "flag 1" in output
