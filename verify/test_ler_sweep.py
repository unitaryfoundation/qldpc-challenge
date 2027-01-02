"""The board-wide LER sweep, its summary, and the report on the weekly run.

The shards and the summary run on small boards with a stand-in for the
measurement. The workflow's scripts run with a stand-in for `gh`. Whether
GitHub starts the scheduled run is not tested here.
"""

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import ler_sweep  # noqa: E402

with open(os.path.join(os.path.dirname(_HERE), ".github", "workflows", "verify.yml"), encoding="utf-8") as _f:
    _WORKFLOW = _f.read()

CLAIMS = [f"c{i:02d}" for i in range(11)]


def _job(name):
    rest = _WORKFLOW.split(f"\n  {name}:\n", 1)[1]
    return re.split(r"\n  (?=[a-z][a-z-]*:\n)", rest, maxsplit=1)[0]


@pytest.fixture
def board(tmp_path, monkeypatch):
    """Return a committed board of 11 claims among other entries; every claim replicates."""
    root = tmp_path / "board"
    (root / "codes").mkdir(parents=True)
    docs = {slug: {"n": 1, "circuit": {"ler": {"X": [1]}}} for slug in CLAIMS}
    docs |= {"a-plain": {"n": 1}, "b-null": {"circuit": None}, "d-no-rate": {"circuit": {"ler": None}}}
    for slug, doc in docs.items():
        (root / "codes" / f"{slug}.json").write_text(json.dumps(doc))
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "c"]):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
            cwd=root,
            check=True,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        )
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(ler_sweep, "verify_ler", lambda doc, circuits: {"ok": True, "checks": []})
    return root


def _shard(board, tmp_path, i, k, *more):
    out = tmp_path / f"r{i}.json"
    rc = ler_sweep.main(["--root", str(board), "--shard", f"{i}/{k}", "--report", str(out), *more])
    return rc, json.loads(out.read_text())


def _summary(board, tmp_path, k):
    return ler_sweep.main(["--root", str(board), "--summarize", str(tmp_path / "r*.json"), "--expect", str(k)])


def test_the_shards_measure_every_claim_once(board, tmp_path, capsys):
    reports = [_shard(board, tmp_path, i, 3) for i in range(3)]
    assert [rc for rc, _ in reports] == [0, 0, 0]
    assert sorted(r["slug"] for _, rep in reports for r in rep["results"]) == CLAIMS
    assert _summary(board, tmp_path, 3) == 0
    assert "All 11 circuit.ler claims were measured once" in capsys.readouterr().out


def test_the_summary_fails_unless_every_claim_was_measured_once(board, tmp_path, capsys):
    for i in range(3):
        _shard(board, tmp_path, i, 3)
    path = tmp_path / "r1.json"
    whole = json.loads(path.read_text())
    first = whole["results"][0]

    def broken(**change):
        path.write_text(json.dumps({**whole, **change}))
        rc = _summary(board, tmp_path, 3)
        return rc, capsys.readouterr().out

    rc, out = broken(results=whole["results"][1:])
    assert rc == 1 and "1 of 11 claims not measured: c01" in out
    rc, out = broken(results=[*whole["results"], first])
    assert rc == 1 and "measured more than once: c01" in out
    rc, out = broken(results=[*whole["results"], {**first, "slug": "zz"}])
    assert rc == 1 and "not a claim on this commit: zz" in out
    rc, out = broken(commit="0" * 40)
    assert rc == 1 and "measured commit 000" in out
    rc, out = broken(results=[{**first, "ok": False, "failed": ["X: no"]}, *whole["results"][1:]])
    assert rc == 1 and "c01 did not replicate: X: no" in out
    path.unlink()
    rc = _summary(board, tmp_path, 3)
    out = capsys.readouterr().out
    assert rc == 1 and "one report from each of 3 shards, got: 0/3, 2/3" in out


def test_no_reports_at_all_is_a_failure(board, tmp_path):
    assert _summary(board, tmp_path, 3) == 1


def test_a_claim_that_fails_or_cannot_be_measured_fails_its_shard(board, tmp_path, monkeypatch):
    calls = iter([{"ok": False, "checks": [{"check": "X_ler", "ok": False, "detail": "off"}]}])

    def verify_ler(doc, circuits):
        return next(calls)  # the second claim raises

    monkeypatch.setattr(ler_sweep, "verify_ler", verify_ler)
    rc, rep = _shard(board, tmp_path, 0, 6)
    assert rc == 1 and rep["unreached"] == []
    assert rep["results"][0]["failed"] == ["X_ler: off"]
    assert rep["results"][1]["ok"] is False and rep["results"][1]["failed"][0].startswith("StopIteration")


def _report(x="verified", z="verified", **more):
    """Return a gate report with one point per basis, failed where the point is not verified."""
    sides = {"X": x, "Z": z}
    checks = [{"check": f"{s}_ler_replicated", "ok": st == "verified", "detail": st} for s, st in sides.items()]
    computed = {s: {"mode": "gate", "points": {"0.002": {"status": st}}} for s, st in sides.items()}
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "computed": computed, **more}


@pytest.mark.parametrize(
    "first, tries",
    [
        (_report(), 1),
        (_report(x="deferred"), 2),
        (_report(x="deferred", z="deferred"), 2),
        (_report(x="failed"), 1),
        (_report(x="failed", z="deferred"), 1),
        (_report(x="deferred", z="inadmissible"), 1),
        ({**_report(x="deferred"), "computed": {}}, 1),  # a circuit that could not be loaded
        ({"ok": False, "checks": [{"check": "X_ler_arithmetic", "ok": False, "detail": "off"}], "computed": {}}, 1),
    ],
)
@pytest.mark.parametrize("second", [_report(), _report(x="failed"), _report(x="deferred")])
def test_only_a_claim_that_ran_out_of_time_gets_a_second_try(board, monkeypatch, first, tries, second):
    budgets = []

    def verify_ler(doc, circuits, budget=None):
        budgets.append(budget)
        return first if len(budgets) == 1 else second

    monkeypatch.setattr(ler_sweep, "verify_ler", verify_ler)
    res = ler_sweep.measure(str(board), "c00")
    assert budgets == [None, ler_sweep.SECOND_TRY_SECONDS][:tries]
    assert res["second_try"] is (tries == 2)
    assert res["ok"] is (first if tries == 1 else second)["ok"]


def test_the_summary_names_the_claims_that_needed_a_second_try(board, tmp_path, capsys):
    _, rep = _shard(board, tmp_path, 0, 1)
    rep["results"][2]["second_try"] = True
    (tmp_path / "r0.json").write_text(json.dumps(rep))
    assert _summary(board, tmp_path, 1) == 0
    assert "needed a second try with 900 s per basis: c02" in capsys.readouterr().out


def test_a_shard_out_of_time_names_what_it_left_and_fails(board, tmp_path, capsys):
    rc, rep = _shard(board, tmp_path, 0, 1, "--max-minutes", "0")
    assert rc == 1 and rep["unreached"] == CLAIMS and rep["results"] == []
    assert _summary(board, tmp_path, 1) == 1
    assert "11 of 11 claims not measured" in capsys.readouterr().out


def test_the_summary_warns_before_a_shard_runs_out(board, tmp_path, capsys):
    _, rep = _shard(board, tmp_path, 0, 1, "--max-minutes", "300")
    rep["results"][0]["seconds"] = 60 * 200
    (tmp_path / "r0.json").write_text(json.dumps(rep))
    assert _summary(board, tmp_path, 1) == 0
    assert "used 200 of its 300 minutes; add a shard" in capsys.readouterr().out


def test_an_entry_that_cannot_be_read_stops_the_sweep(board, tmp_path):
    (board / "codes" / "e.json").write_text("{")
    with pytest.raises(ValueError):
        _shard(board, tmp_path, 0, 3)


def test_the_sweep_runs_whenever_verify_leaves_the_rates_out():
    """`verify` passes --ler-elsewhere for these runs (test_verify_all.py); the job must exist for each.

    The one exception is a push whose `detect` failed: self-tests-summary fails
    that run, so its claims are left to the next one.
    """
    when = (
        "(github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'"
        " || (github.event_name == 'push' && needs.detect.result == 'success'"
        " && needs.detect.outputs.covered == '')))\n"
    )
    assert f"(!cancelled() && {when}" in _job("ler-sweep")
    assert f"(always() && {when}" in _job("ler-summary")
    assert "    needs: [detect, ler-sweep]\n" in _job("ler-summary")


def test_the_matrix_the_shard_count_and_the_time_limit_agree():
    job, summary = _job("ler-sweep"), _job("ler-summary")
    shards = [int(x) for x in re.search(r"shard: \[(.*)\]", job)[1].split(",")]
    count = int(re.search(r'SHARDS: "(\d+)"', job)[1])
    assert shards == list(range(count))
    assert re.search(r'SHARDS: "(\d+)"', summary)[1] == str(count)
    # The budget stops the shard with room for the claim it is in
    limit, budget = (int(re.search(rf"{key}[: ](\d+)", job)[1]) for key in ("timeout-minutes:", "--max-minutes"))
    assert limit - budget >= 30


def test_the_report_waits_for_every_job_of_the_weekly_run():
    """Each job is named directly or through its summary, but for those that never run on the schedule."""
    jobs = set(re.findall(r"^  ([a-z][a-z-]*):$", _WORKFLOW.split("\njobs:\n", 1)[1], re.M))
    report = _job("weekly-report")
    needs = set(re.search(r"needs: \[(.*)\]", report)[1].split(", "))
    behind = {"self-tests", "ler-sweep"}
    replays = {"proof-replay", "formal-replay"}  # their own workflows run them weekly
    for job in replays:
        assert "&& github.event_name == 'pull_request' &&" in _job(job)
    deep = {"deep-sisyphus", "deep-sisyphus-summary"}  # pull requests only; refute-weekly.yml sweeps weekly
    for job in deep:
        assert "github.event_name == 'pull_request'" in _job(job)
    never = {"board-tests", "compat-sweep", "compat-summary"} | replays | deep
    assert jobs - {"weekly-report"} == needs | behind | never
    assert "(always() && github.event_name == 'schedule')\n" in report


def test_only_the_report_can_write():
    assert re.findall(r"^ +([a-z-]+): write", _WORKFLOW, re.M) == ["issues"]
    assert "      issues: write" in _job("weekly-report")


def _report(tmp_path, results, open_issue="", api_code=0, list_failures=0, code=0):
    """Run ci_weekly_report.sh with a stand-in for `gh`; return its calls and the issue body.

    The first `list_failures` calls of `gh issue list` exit 1; the script has to exit with `code`.
    """
    if shutil.which("jq") is None:
        pytest.skip("jq is not installed")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/bin/bash\n"
        f'echo "$@" >> "{tmp_path}/calls"\n'
        'if [ "$1 $2" = "issue list" ]; then\n'
        f'  [ "$(grep -c "^issue list" "{tmp_path}/calls")" -gt {list_failures} ] || exit 1\n'
        f'  echo "{open_issue}"\n'
        "fi\n"
        f'if [ "$1" = api ]; then echo "2026-11-02, https://example.org/run"; exit {api_code}; fi\n'
        'while [ $# -gt 0 ]; do if [ "$1" = --body-file ]; then cp "$2" '
        f'"{tmp_path}/body"; fi; shift; done\n'
    )
    gh.chmod(0o755)
    got = subprocess.run(
        ["bash", os.path.join(_HERE, "ci_weekly_report.sh")],
        check=False,
        env={
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "REPO": "o/r",
            "RUN_URL": "https://example.org/this",
            "SHA": "abc",
            "RETRY_SECONDS": "0",
            "NEEDS": json.dumps({k: {"result": v, "outputs": {}} for k, v in results.items()}),
        },
    )
    assert got.returncode == code
    body = tmp_path / "body"
    return (tmp_path / "calls").read_text(), body.read_text() if body.exists() else ""


_CLEAN = {"verify": "success", "ler-summary": "success"}


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped"])
def test_a_job_that_did_not_succeed_opens_an_issue(tmp_path, result):
    calls, body = _report(tmp_path, {**_CLEAN, "verify": result})
    assert "issue create" in calls and "issue edit" not in calls
    assert f"- `verify`: {result}\n" in body and "ler-summary`:" not in body
    assert "2026-11-02, https://example.org/run" in body


def test_an_open_issue_is_updated_and_commented_on(tmp_path):
    calls, _ = _report(tmp_path, {**_CLEAN, "verify": "cancelled"}, open_issue="7")
    assert "issue edit 7" in calls and "issue comment 7" in calls and "issue create" not in calls


def test_a_clean_run_closes_the_issue_and_opens_none(tmp_path):
    calls, _ = _report(tmp_path, _CLEAN, open_issue="7")
    assert "issue close 7" in calls and "issue create" not in calls


def test_a_clean_run_with_no_issue_does_nothing(tmp_path):
    calls, _ = _report(tmp_path, _CLEAN)
    assert calls.count("\n") == 1 and "issue list" in calls


def test_a_failed_issue_lookup_is_tried_again(tmp_path):
    calls, _ = _report(tmp_path, {**_CLEAN, "verify": "failure"}, open_issue="7", list_failures=2)
    assert calls.count("issue list") == 3 and "issue edit 7" in calls and "issue create" not in calls


def test_three_failed_lookups_fail_the_job_and_open_no_second_issue(tmp_path):
    calls, _ = _report(tmp_path, {**_CLEAN, "verify": "failure"}, open_issue="7", list_failures=3, code=1)
    assert calls.count("issue list") == 3 and calls.count("\n") == 3


def test_no_results_are_reported_as_a_failure_even_if_the_api_is_down(tmp_path):
    calls, body = _report(tmp_path, {}, api_code=1)
    assert "issue create" in calls and "no job results were passed" in body
    assert "succeeded: unknown" in body
