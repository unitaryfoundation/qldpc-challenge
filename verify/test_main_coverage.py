"""How a push to main covers the merges since the last successful run (issues #14052, #17381).

The scripts are taken from verify.yml and run against small git repositories,
with a stand-in for `gh`. What GitHub does with the concurrency group and the
job results is not tested here, only what the workflow asks of it.
"""

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _ROOT)

import run_tests  # noqa: E402

with open(os.path.join(_ROOT, ".github", "workflows", "verify.yml"), encoding="utf-8") as _f:
    _WORKFLOW = _f.read()


def _job(name):
    """Return the text of one job of verify.yml."""
    rest = _WORKFLOW.split(f"\n  {name}:\n", 1)[1]
    return re.split(r"\n  (?=[a-z][a-z-]*:\n)", rest, maxsplit=1)[0]


def _run_block(text):
    """Return the first `run: |` block in `text`, unindented."""
    out = []
    for line in text.split("        run: |\n", 1)[1].split("\n"):
        if line.strip() and not line.startswith(" " * 10):
            break
        out.append(line[10:])
    return "\n".join(out)


def _bash(script, cwd, **env):
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["bash", "--noprofile", "--norc", "-e", "-c", script],
        cwd=cwd,
        env={**base, **env},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def repo(tmp_path):
    """Return a small repository and a function that commits files to it."""
    path = tmp_path / "repo"
    path.mkdir()

    def git(*args):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
            cwd=path,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(*names):
        for name in names:
            (path / name).parent.mkdir(parents=True, exist_ok=True)
            with open(path / name, "a") as f:
                f.write("x\n")
        git("add", "-A")
        git("commit", "-qm", "c")
        return git("rev-parse", "HEAD")

    git("init", "-q")
    return path, git, commit


def _run(sha, **change):
    """Return a run as the API lists it: a successful push to main, unless `change` says otherwise."""
    run = {
        "event": "push",
        "conclusion": "success",
        "head_branch": "main",
        "head_repository": {"full_name": "o/r"},
        "head_sha": sha,
        "created_at": "2026-12-26T09:00:00Z",
    }
    return {**run, **change}


def _covered(tmp_path, repo_path, runs, fails="none"):
    """Run ci_main_covered.sh with a `gh` that lists `runs`; return (exit code, stdout, gh calls).

    The stand-in ignores the filters in the URL and applies --jq, so what a
    test sees left out is what the script itself leaves out. A call whose URL
    holds `fails` prints its answer and exits 1.
    """
    if shutil.which("jq") is None:
        pytest.skip("jq is not installed")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "answer").write_text(json.dumps({"workflow_runs": runs}))
    gh = bin_dir / "gh"
    gh.write_text(
        f'#!/bin/sh\necho "$2" >> "{tmp_path}/calls"\njq -r "$4" "{tmp_path}/answer"\n'
        f'case "$2" in *"{fails}"*) exit 1 ;; esac\n'
    )
    gh.chmod(0o755)
    got = _bash(
        f'bash "{_HERE}/ci_main_covered.sh"',
        repo_path,
        PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        REPO="o/r",
        BRANCH="main",
        RETRY_SECONDS="0",
    )
    return got.returncode, got.stdout.strip(), (tmp_path / "calls").read_text().splitlines()


def test_the_covered_commit_is_the_newest_successful_one_in_this_history(tmp_path, repo):
    path, git, commit = repo
    old, new = commit("a"), commit("b")
    git("checkout", "-qb", "side")
    side = commit("c")
    git("checkout", "-q", "-")
    commit("d")
    rc, sha, calls = _covered(tmp_path, path, [_run(s) for s in (side, "0" * 40, new)] + [_run(old, created_at="2026")])
    assert (rc, sha) == (0, new)
    events = ("push", "schedule", "workflow_dispatch")
    assert [c.split("?", 1)[1] for c in calls] == [f"event={e}&branch=main&status=success&per_page=50" for e in events]


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch"])
@pytest.mark.parametrize("newer", ["full", "push"])
def test_a_full_run_on_main_covers_its_commit_and_the_newest_run_wins(tmp_path, repo, event, newer):
    path, _, commit = repo
    shas = {"push": commit("a"), "full": commit("b")} if newer == "full" else {"full": commit("a"), "push": commit("b")}
    times = {kind: f"2026-12-26T0{9 if kind == newer else 8}:00:00Z" for kind in shas}
    runs = [_run(shas["push"], created_at=times["push"]), _run(shas["full"], event=event, created_at=times["full"])]
    assert _covered(tmp_path, path, runs)[:2] == (0, shas[newer])


@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch"])
@pytest.mark.parametrize(
    "change",
    [
        {"head_branch": "side"},
        {"head_branch": None},
        {"head_repository": {"full_name": "fork/r"}},
        {"head_repository": None},
        {"conclusion": "failure"},
        {"conclusion": "cancelled"},
        {"conclusion": "skipped"},
        {"conclusion": None},
        {"event": "pull_request"},
        {"event": "pull_request", "head_repository": {"full_name": "fork/r"}},
        {"event": "repository_dispatch"},
    ],
)
def test_a_run_elsewhere_or_without_success_covers_nothing(tmp_path, repo, event, change):
    """Every one of these commits is in main's history, so only the run's own fields can rule it out."""
    path, _, commit = repo
    good, other = commit("a"), commit("b")
    newer = _run(other, **{"event": event, "created_at": "2026-12-26T10:00:00Z", **change})
    assert _covered(tmp_path, path, [newer, _run(good)])[:2] == (0, good)


@pytest.mark.parametrize("answers", [[], ["not-a-sha", "--all", "HEAD"], ["f" * 40]])
def test_no_commit_to_trust_is_an_error(tmp_path, repo, answers):
    path, _, commit = repo
    commit("a")
    assert _covered(tmp_path, path, [_run(a) for a in answers])[:2] == (1, "")


@pytest.mark.parametrize(("event", "calls_per_try"), [("push", 1), ("schedule", 2), ("workflow_dispatch", 3)])
def test_an_api_that_fails_is_retried_and_its_output_is_not_used(tmp_path, repo, event, calls_per_try):
    path, _, commit = repo
    rc, sha, calls = _covered(tmp_path, path, [_run(commit("a"))], fails=f"event={event}&")
    assert (rc, sha, len(calls)) == (1, "", 3 * calls_per_try)


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch"])
def test_a_run_that_counts_as_full_checks_everything(tmp_path, repo, event):
    """ci_main_covered.sh trusts these runs; test_verify_all.py pins what `verify` passes on them."""
    path, _, commit = repo
    commit("seed")
    commit("codes/a.json")
    got = _decide(tmp_path, path, "", event)
    assert (got["gated"], got["data_only"], got["ris_changed"]) == ("true", "false", "true")
    # A dispatch has no input that could narrow it, and only a push looks for a covered commit.
    assert re.search(r"^  workflow_dispatch: \{\}$", _WORKFLOW, re.M)
    find = _job("detect").split("      - name: find the last commit", 1)[1].split("      - name:", 1)[0]
    assert "        if: github.event_name == 'push'\n" in find
    # The suite's own diff is for pull requests, so every shard runs every file it holds.
    shard = _bash(
        _run_block(_job("self-tests").split("        id: changes\n", 1)[1]).replace("${{ github.event_name }}", event),
        path,
        GITHUB_OUTPUT=str(tmp_path / "shard"),
    )
    assert shard.returncode == 0 and (tmp_path / "shard").read_text() == "data_only=false\n"
    # The jobs this event leaves out are the two for other events.
    here = "(github.event_name != 'schedule' || github.repository == 'unitaryfoundation/qldpc-challenge') && "
    conditions = {
        "verify": "(!cancelled() && needs.detect.outputs.gated != 'false')",
        "self-tests": "(needs.detect.outputs.data_only != 'true' && needs.detect.outputs.gated != 'false')",
        "ris-compile": "(needs.detect.outputs.ris_changed == 'true')",
        "self-tests-summary": "(always())",
    }
    for name, condition in conditions.items():
        assert re.search(r"^    if: (.+)$", _job(name), re.M).group(1) == here + condition


def _decide(tmp_path, repo_path, covered, event="push"):
    """Run detect's `decide` step, as a push to main unless told otherwise, and return its outputs."""
    out = tmp_path / "out"
    env = dict(re.findall(r"^  (DATA_SURFACE|CLOSURE): (.+)$", _WORKFLOW, re.M))
    got = _bash(
        _run_block(_job("detect").split("        id: decide\n", 1)[1]),
        repo_path,
        EVENT=event,
        BASE="origin/",
        COVERED=covered,
        GITHUB_OUTPUT=str(out),
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
        **env,
    )
    assert got.returncode == 0, got.stderr
    return dict(line.split("=", 1) for line in out.read_text().split())


@pytest.mark.parametrize(
    ("merges", "data_only", "ris"),
    [
        ([["codes/a.json"], ["notes/a.md", "certs/a.json"]], "true", "false"),
        ([["verify/x.py"], ["codes/a.json"]], "false", "false"),  # the earlier merge is not forgotten
        ([["codes/a.json", "research/x.py"]], "false", "false"),
        ([["README.md"]], "false", "false"),
        ([["verify/ris_gpu.cu"], ["codes/a.json"]], "false", "true"),
        ([[".github/workflows/verify.yml"]], "false", "true"),
    ],
)
def test_a_push_is_judged_by_everything_since_the_covered_commit(tmp_path, repo, merges, data_only, ris):
    path, _, commit = repo
    covered = commit("seed")
    for names in merges:
        commit(*names)
    got = _decide(tmp_path, path, covered)
    assert (got["gated"], got["data_only"], got["ris_changed"]) == ("true", data_only, ris)


@pytest.mark.parametrize("covered", ["", "f" * 40, "not-a-commit"])
def test_a_push_without_a_usable_covered_commit_runs_everything(tmp_path, repo, covered):
    path, _, commit = repo
    commit("seed")
    commit("codes/a.json")
    got = _decide(tmp_path, path, covered)
    assert (got["gated"], got["data_only"], got["ris_changed"]) == ("true", "false", "true")


def test_a_push_runs_the_suite_or_the_data_tests_and_never_neither():
    suite = re.search(r"^    if: (.+)$", _job("self-tests"), re.M).group(1)
    data = re.search(r"^    if: (.+)$", _job("board-tests"), re.M).group(1)
    assert suite.endswith("(needs.detect.outputs.data_only != 'true' && needs.detect.outputs.gated != 'false')")
    assert data.endswith("(github.event_name == 'push' && needs.detect.outputs.data_only == 'true')")


@pytest.mark.parametrize(
    ("event", "data_only", "suite", "board", "ok"),
    [
        ("push", "true", "skipped", "success", True),
        ("push", "true", "skipped", "failure", False),
        ("push", "true", "skipped", "cancelled", False),
        ("push", "true", "skipped", "skipped", False),
        ("push", "false", "success", "skipped", True),
        ("push", "false", "skipped", "skipped", False),
        ("push", "false", "failure", "skipped", False),
        ("pull_request", "true", "skipped", "skipped", True),
        ("pull_request", "false", "skipped", "skipped", False),
    ],
)
def test_the_summary_reads_the_job_that_ran(tmp_path, event, data_only, suite, board, ok):
    got = _bash(
        _run_block(_job("self-tests-summary")),
        tmp_path,
        DETECT="success",
        GATED="true",
        DATA_ONLY=data_only,
        RESULT=suite,
        EVENT=event,
        BOARD=board,
    )
    assert (got.returncode == 0) is ok, got.stdout


def test_a_waiting_push_is_replaced_whole_and_nothing_else_shares_its_group():
    top = _WORKFLOW.split("\njobs:\n", 1)[0]
    assert re.search(
        r"^concurrency:\n"
        r"  group: verify-push-\$\{\{ github\.event_name == 'push' && github\.ref \|\| github\.run_id \}\}\n"
        r"  cancel-in-progress: false$",
        top,
        re.M,
    )
    # A group per ref on a job would let a newer push cancel part of a run.
    groups = re.findall(r"^      group: (.+)$", _WORKFLOW, re.M)
    assert groups and all(g.endswith("${{ github.event.pull_request.number || github.run_id }}") for g in groups)


def test_the_parts_hold_every_reader_once_and_run_what_they_say(monkeypatch):
    ran = []
    monkeypatch.setattr(
        run_tests.subprocess, "run", lambda cmd, **k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0)
    )

    def args(*argv):
        ran.clear()
        assert run_tests.main(list(argv)) == 0
        return ran[0][3:] if ran else None

    readers, marked = args("--data-part", "readers"), args("--data-part", "marked")
    assert readers == sorted(run_tests.BOARD_READERS)
    assert marked[-2:] == ["-m", "board or fullboard"]
    assert sorted(readers + marked[:-2]) == run_tests.test_files()
    reader, other = "verify/test_refute_gate.py", "verify/test_ler.py"
    assert args("--data-part", "named", "-q", reader, other) == ["-q", other]
    assert args("--data-part", "named", "-q", reader) is None  # and not the whole suite
    parts = re.search(r"^        part: \[(.+)\]$", _job("board-tests"), re.M).group(1).split(", ")
    assert [*parts, "named"] == list(run_tests.DATA_PARTS)


_CASES = """
import glob, json, os, shutil, subprocess, sys
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def entry(slug): return open(os.path.join(ROOT, "codes", slug + ".json")).read()
def test_named(): entry("7-1-3")
def test_named_by_parameters(): "[[9,1,3]]"; entry("9-1-" + "3")
def test_named_circuits(): os.listdir(os.path.join(ROOT, "circuits", "7-1-3"))
def test_unnamed(): entry("-".join("5513"))
def test_listing(): os.listdir(os.path.join(ROOT, "codes"))
def test_note(): open(os.path.join(ROOT, "notes", "7-1-3.md")).read()
@pytest.fixture
def board(): return glob.glob(os.path.join(ROOT, "codes", "*.json"))
def test_fixture(board): pass
@pytest.mark.board
def test_marked_board(board): pass
@pytest.mark.fullboard
def test_marked_fullboard(board): pass
def test_elsewhere(tmp_path):
    (tmp_path / "codes").mkdir()
    (tmp_path / "codes" / "a.json").write_text("{}")
    assert glob.glob(str(tmp_path / "codes" / "*"))
    shutil.rmtree(tmp_path / "codes")
"""


def _guarded(tmp_path, name, source):
    """Run one test file under the real conftest.py on a small board; return {test: outcome}."""
    for rel in ("conftest.py", "run_tests.py"):
        shutil.copy(os.path.join(_ROOT, rel), tmp_path)
    for rel in (
        "codes/7-1-3.json",
        "codes/9-1-3.json",
        "codes/5-5-1-3.json",
        "notes/7-1-3.md",
        "circuits/7-1-3/x.stim",
        name,
    ):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("{}")
    (tmp_path / name).write_text(source)
    got = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-rA", "-q", name],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    lines = re.findall(r"^(PASSED|FAILED|ERROR) \S+?::(\w+)", got.stdout, re.M)
    failed = {test for outcome, test in lines if outcome != "PASSED"}
    return {test: test not in failed for _, test in lines}


def test_a_test_that_reads_the_data_unannounced_fails(tmp_path):
    got = _guarded(tmp_path, "verify/test_x.py", _CASES)
    assert got == {
        "test_named": True,
        "test_named_by_parameters": True,
        "test_named_circuits": True,
        "test_unnamed": False,
        "test_listing": False,
        "test_note": False,
        "test_fixture": False,
        "test_marked_board": True,
        "test_marked_fullboard": True,
        "test_elsewhere": True,
    }


def test_a_read_at_import_fails_the_tests_that_carry_no_mark(tmp_path):
    source = (
        "import os, pytest\nos.listdir(os.path.join(os.path.dirname(__file__), '..', 'codes'))\n"
        "def test_a(): pass\n@pytest.mark.fullboard\ndef test_b(): pass\n"
    )
    assert _guarded(tmp_path, "verify/test_x.py", source) == {"test_a": False, "test_b": True}
