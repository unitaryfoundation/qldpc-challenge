"""The audit runner's one-shot check path and the report's findings file (issue #7720).

``run.py`` and ``report.py`` live under ``.agents/skills/audit-pipeline/scripts``
and are standard library only; these tests import them by path. The PATH,
missing-binary, clone, and verdict-file pieces are PR #7714's and are tested
there.
"""

import importlib.util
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
