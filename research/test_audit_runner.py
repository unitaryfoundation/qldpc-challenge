"""The audit runner's environment, missing binaries, and clone fallback (issue #7693).

``run.py`` lives under ``.agents/skills/audit-pipeline/scripts`` and is
standard library only; these tests import it by path and exercise the pieces
an audited run depends on without starting a run of the repository.
"""

import importlib.util
import json
import os
import subprocess
import sys
import time

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUN = os.path.join(_ROOT, ".agents", "skills", "audit-pipeline", "scripts", "run.py")


@pytest.fixture(scope="module")
def run_py():
    if not os.path.exists(_RUN):
        pytest.skip("the audit-pipeline skill is not in this checkout")
    spec = importlib.util.spec_from_file_location("audit_run", _RUN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_dir(tmp_path):
    run = tmp_path / "run"
    (run / "checkout").mkdir(parents=True)
    meta = {"started": time.time(), "budget_minutes": 5}
    return str(run), meta


def test_the_child_environment_keeps_tokens_out_and_puts_uv_on_path(run_py, monkeypatch, tmp_path):
    home_bin = tmp_path / ".local" / "bin"
    home_bin.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.delenv("PYTHONUNBUFFERED", raising=False)
    env = run_py.child_env()
    assert "GH_TOKEN" not in env and env["GIT_TERMINAL_PROMPT"] == "0" and env["PYTHONUNBUFFERED"] == "1"
    assert env["PATH"].split(os.pathsep)[0] == str(home_bin)
    assert env["PATH"].split(os.pathsep).count(str(home_bin)) == 1
    monkeypatch.setenv("PYTHONUNBUFFERED", "0")
    assert run_py.child_env()["PYTHONUNBUFFERED"] == "0"  # a caller's value is kept


def test_a_missing_binary_is_a_logged_exit_127_not_a_traceback(run_py, tmp_path):
    run, meta = _run_dir(tmp_path)
    event, output = run_py.run_logged(run, meta, ["no-such-binary-for-the-audit-runner", "--x"], "setup")
    assert event["exit"] == 127 and event["timed_out"] is False and event["label"] == "setup"
    assert "command not found" in output and "PATH=" in output
    assert os.path.exists(os.path.join(run, event["output_file"]))
    events = [json.loads(line) for line in open(os.path.join(run, "events.jsonl"))]
    assert events[-1]["id"] == event["id"] and events[-1]["tail"].strip()


def test_a_real_command_still_runs_unbuffered_in_the_checkout(run_py, tmp_path):
    run, meta = _run_dir(tmp_path)
    script = "import os, sys; print(os.environ.get('PYTHONUNBUFFERED')); print(os.getcwd())"
    event, output = run_py.run_logged(run, meta, [sys.executable, "-c", script], "work")
    lines = output.strip().splitlines()
    assert event["exit"] == 0 and lines[0] == "1"
    assert os.path.realpath(lines[1]) == os.path.realpath(os.path.join(run, "checkout"))


def test_the_clone_falls_back_to_shared_when_hardlinks_fail(run_py, monkeypatch, tmp_path):
    calls = []
    real_run = subprocess.run

    def fake_run(argv, **kw):
        calls.append(list(argv))
        if "--local" in argv:
            return subprocess.CompletedProcess(argv, 1, "", "fatal: failed to create link: Invalid cross-device link")
        return real_run(argv, **kw)

    monkeypatch.setattr(run_py.subprocess, "run", fake_run)
    source = tmp_path / "source"
    source.mkdir()
    real_run(["git", "-C", str(source), "init", "-q"], check=True)
    (source / "f").write_text("x")
    real_run(["git", "-C", str(source), "add", "f"], check=True)
    real_run(
        ["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "one"], check=True
    )
    checkout = tmp_path / "clone"
    assert run_py.clone_checkout(str(source), str(checkout)) == "shared"
    assert any("--local" in c for c in calls) and any("--shared" in c for c in calls)
    assert os.path.isdir(checkout / ".git")
    monkeypatch.setattr(run_py.subprocess, "run", real_run)
    assert run_py.clone_checkout(str(source), str(tmp_path / "clone2")) == "local"


# issue #7720: an empty findings file, a mistyped check path, and the one-shot outcome


@pytest.fixture(scope="module")
def report_py():
    path = os.path.join(_ROOT, ".agents", "skills", "audit-pipeline", "scripts", "report.py")
    if not os.path.exists(path):
        pytest.skip("the audit-pipeline skill is not in this checkout")
    scripts = os.path.dirname(path)
    if scripts not in sys.path:
        sys.path.insert(0, scripts)  # report.py imports its helpers from run.py beside it
    spec = importlib.util.spec_from_file_location("audit_report", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_an_empty_findings_file_means_no_findings_and_bad_json_says_so(report_py, tmp_path):
    empty = tmp_path / "empty.json"
    empty.write_text("")
    assert report_py.load_findings(str(empty)) == []
    assert report_py.load_findings(os.devnull) == []
    good = tmp_path / "good.json"
    good.write_text("[]")
    assert report_py.load_findings(str(good)) == []
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(SystemExit):
        report_py.load_findings(str(bad))
    with pytest.raises(SystemExit):
        report_py.load_findings(str(tmp_path / "missing.json"))


def test_check_resolves_the_result_against_the_clone_and_refuses_a_bad_path_without_an_outcome(run_py, tmp_path):
    run, _ = _run_dir(tmp_path)
    checkout = os.path.join(run, "checkout")
    os.makedirs(os.path.join(checkout, "research", "candidates"))
    result = os.path.join(checkout, "research", "candidates", "cand.json")
    with open(result, "w") as f:
        f.write("{}")
    inside = os.path.realpath(result)
    assert (
        run_py.result_path(checkout, "research/candidates/cand.json") == inside
    )  # clone-relative, the documented form
    assert run_py.result_path(checkout, result) == inside  # absolute, inside the clone
    with pytest.raises(SystemExit) as stop:
        run_py.result_path(checkout, "research/candidates/typo.json")
    assert stop.value.code == 2 and not os.path.exists(os.path.join(run, "outcome.json"))
    outside = tmp_path / "elsewhere.json"
    outside.write_text("{}")
    with pytest.raises(SystemExit):
        run_py.result_path(checkout, str(outside))
