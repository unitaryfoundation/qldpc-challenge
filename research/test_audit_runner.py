"""The audit runner's one-shot check path and the report's findings file (issue #7720).

``run.py`` and ``report.py`` live under ``.agents/skills/audit-pipeline/scripts``
and are standard library only; these tests import them by path. The PATH,
missing-binary, clone, and verdict-file pieces are PR #7714's and are tested
there.
"""

import importlib.util
import json
import os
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


# issue #7740: a find is the gate with its ladder, not the validator alone


def _find_run(run_py, tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    run = runs / "r1"
    checkout = run / "checkout"
    (checkout / "research" / "candidates").mkdir(parents=True)
    candidate = checkout / "research" / "candidates" / "cand.json"
    candidate.write_text("{}")
    run_py.write_json(str(run / "meta.json"), {"scenario": "find", "commit": "abc", "started": time.time()})
    monkeypatch.setattr(run_py, "runs_dir", lambda: str(runs))
    monkeypatch.setattr(run_py, "git", lambda *a, **k: "")
    return str(run), str(candidate)


def _args(path):
    import types

    return types.SimpleNamespace(run="r1", file=path, timeout=5, blocked=None, none=None, command=None, slug=None)


def _fake_gate(run_py, record, exit_code, calls):
    def fake(run, meta, command, label, timeout=None):
        calls.append(command)
        path = command[-1]
        run_py.write_json(path[:-5] + ".verdict.json", record)
        verdict = {k: v for k, v in record.items() if k not in ("deep_verify", "submittable")}
        return {"id": 1, "exit": exit_code}, json.dumps(verdict)

    return fake


def test_check_scores_a_find_on_the_gate_with_its_ladder_not_the_validator_alone(run_py, tmp_path, monkeypatch):
    run, candidate = _find_run(run_py, tmp_path, monkeypatch)
    passed = {"passed": True, "gates": {"novelty": {"board_advancing": True}}}
    refuted = dict(
        passed,
        submittable=False,
        deep_verify={"status": "ran", "screened_d": 118, "corrected_d": 114, "submittable": False},
    )
    calls = []
    monkeypatch.setattr(run_py, "run_logged", _fake_gate(run_py, refuted, 1, calls))
    with pytest.raises(SystemExit) as stop:
        run_py.check(_args("research/candidates/cand.json"))
    assert stop.value.code == 1
    assert calls and calls[0][-3:-1] == ["research/kit/coordination.py", "gate"], calls
    outcome = json.load(open(os.path.join(run, "outcome.json")))
    assert outcome["status"] == "failure"
    assert "ladder held=False" in outcome["detail"] and "corrected d = 114" in outcome["detail"]
    assert json.load(open(os.path.join(run, "verdict.json")))["deep_verify"]["corrected_d"] == 114


def test_check_records_a_success_when_the_gate_passes_and_the_ladder_holds(run_py, tmp_path, monkeypatch):
    run, candidate = _find_run(run_py, tmp_path, monkeypatch)
    held = {
        "passed": True,
        "gates": {"novelty": {"board_advancing": True}},
        "submittable": True,
        "deep_verify": {"status": "ran", "screened_d": 6, "corrected_d": 6, "submittable": True},
    }
    monkeypatch.setattr(run_py, "run_logged", _fake_gate(run_py, held, 0, []))
    with pytest.raises(SystemExit) as stop:
        run_py.check(_args("research/candidates/cand.json"))
    assert stop.value.code == 0
    outcome = json.load(open(os.path.join(run, "outcome.json")))
    assert outcome["status"] == "success" and "ladder held=True" in outcome["detail"]
