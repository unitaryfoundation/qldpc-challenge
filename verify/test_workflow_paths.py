"""The verify workflow must run its jobs for every change that can alter their result.

`verify` is meant to be a required check, and GitHub counts a skipped job as
passed. Lists of the paths that need a run have drifted before, each time
silently (PR #2321 for `cli/`, PR #2335 for `site/`), so the `detect` job skips
only a pull request that changed nothing but Markdown. These tests run its script.

  uv run pytest verify/test_workflow_paths.py   # this file
  uv run --frozen python run_tests.py           # what CI runs
"""

import glob
import os
import re
import subprocess
import sys
import types

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_WORKFLOW = os.path.join(_ROOT, ".github", "workflows", "verify.yml")
_WORKFLOWS_DIR = os.path.join(_ROOT, ".github", "workflows")
_PROOF_REPLAY_WORKFLOW = os.path.join(_ROOT, ".github", "workflows", "proof-replay.yml")

if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import run_tests


@pytest.fixture
def runner_cmd(monkeypatch):
    """Capture the exact pytest command run_tests.py builds for the CI invocation.

    run_tests.py only ever shells out, so the command is captured by standing in
    for subprocess rather than by re-reading its source: the extraction cannot go
    stale on a refactor of how the command is assembled.
    """
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(run_tests, "subprocess", types.SimpleNamespace(run=fake_run))
    assert run_tests.main([]) == 0
    return captured["cmd"]


def pytest_directories(cmd):
    """Return the positional directory arguments pytest is invoked with."""
    assert "pytest" in cmd, f"run_tests.py no longer invokes pytest: {cmd!r}"
    tail = cmd[cmd.index("pytest") + 1 :]
    directories = [arg for arg in tail if not arg.startswith("-")]
    assert directories, f"run_tests.py passes pytest no directories: {cmd!r}"
    return directories


def _line_index(lines, start, indent, header):
    target = " " * indent + header
    for index in range(start, len(lines)):
        if lines[index] == target:
            return index
    raise AssertionError(f"{_WORKFLOW}: no {target!r} line found; update this test")


def test_external_workflow_actions_are_pinned_to_full_commit_shas():
    unpinned = []
    workflows = sorted(
        glob.glob(os.path.join(_WORKFLOWS_DIR, "*.yml")) + glob.glob(os.path.join(_WORKFLOWS_DIR, "*.yaml"))
    )
    for path in workflows:
        with open(path, encoding="utf-8") as f:
            refs = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", f.read(), re.M)  # `- uses:` lines too (#8064)
        for ref in refs:
            if ref.startswith(("./", "docker://")):
                continue
            if not re.fullmatch(r"[^@]+@[0-9a-f]{40}", ref):
                unpinned.append(f"{os.path.relpath(path, _ROOT)}: {ref}")
    assert not unpinned, "workflow actions must use immutable full SHAs:\n" + "\n".join(unpinned)


def test_weekly_proof_replay_fails_on_incomplete_shards():
    with open(_PROOF_REPLAY_WORKFLOW, encoding="utf-8") as f:
        workflow = f.read()
    shards = re.search(r'^  SHARDS: "(\d+)"$', workflow, re.M)
    matrix = re.search(r"^        shard: \[([0-9, ]+)\]$", workflow, re.M)
    assert shards and matrix, "update the proof-replay shard count and matrix together"
    shard_ids = [int(value) for value in re.findall(r"\d+", matrix.group(1))]
    assert shard_ids == list(range(int(shards.group(1)))), "proof-replay matrix must cover every shard named by SHARDS"

    replay_job = workflow.split("  replay:\n", 1)[1]
    timeout = re.search(r"^    timeout-minutes: (\d+)$", replay_job, re.M)
    budget = re.search(r"--max-minutes (\d+)", replay_job)
    assert timeout and budget and int(budget.group(1)) + 30 <= int(timeout.group(1)), (
        "the per-shard replay budget must leave 30 minutes below the job timeout"
    )
    budget_check = re.search(
        r'(?m)^          if grep -q "left unopened" replay\.txt; then\n'
        r"(?P<body>(?:^            .*\n)+)          fi$",
        replay_job,
    )
    assert budget_check and "exit 1" in budget_check.group("body"), (
        "a scheduled proof replay with entries left unopened must fail"
    )
    assert "--report replay-${{ matrix.shard }}.json" in replay_job, "each shard must report what it replayed"
    coverage_job = workflow.split("  coverage:\n", 1)[1]
    assert "needs: replay" in coverage_job and "always()" in coverage_job
    assert "set -o pipefail" in coverage_job and "verify/replay_coverage.py merge" in coverage_job, (
        "a side that no shard reported must fail the run"
    )
    assert "verify/replay_proofs.py --sample 12" in workflow, "keep the bounded rotating pull-request proof sample"


def test_collected_directories_exist(runner_cmd):
    for directory in pytest_directories(runner_cmd):
        assert os.path.isdir(os.path.join(_ROOT, directory)), (
            f"run_tests.py collects {directory}, which is not a directory in this tree"
        )


_SCHEDULE_GUARD = "github.event_name != 'schedule' || github.repository == 'unitaryfoundation/qldpc-challenge'"


def test_every_scheduled_workflow_job_is_guarded_to_the_canonical_repo():
    """Cron runs must not fire on forks, which otherwise burn Actions minutes.

    Every job in a workflow that has a `schedule:` trigger must carry the
    canonical-repository guard in its job-level `if:`, so a fork with Actions
    enabled skips the scheduled run instead of executing and failing it.
    """
    job_key = re.compile(r"^  [A-Za-z0-9_-]+:\s*$")
    checked = 0
    for path in sorted(glob.glob(os.path.join(_WORKFLOWS_DIR, "*.yml"))):
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().split("\n")
        if not any(re.match(r"^  schedule:", line) for line in lines):
            continue
        starts = []
        in_jobs = False
        for idx, line in enumerate(lines):
            if line.startswith("jobs:"):
                in_jobs = True
            elif in_jobs and job_key.match(line):
                starts.append(idx)
        for pos, idx in enumerate(starts):
            end = starts[pos + 1] if pos + 1 < len(starts) else len(lines)
            checked += 1
            job_if = [l for l in lines[idx:end] if l.startswith("    if:")]
            assert job_if and _SCHEDULE_GUARD in job_if[0], (
                f"{os.path.basename(path)} job {lines[idx].strip()!r} is not "
                "guarded to unitaryfoundation/qldpc-challenge for schedule runs"
            )
    assert checked > 0


def _detect(tmp_path, change, base="origin/main"):
    """Run the `detect` job's script on a small repository in which a pull request changed `change`."""
    with open(_WORKFLOW, encoding="utf-8") as f:
        workflow = f.read()
    step = workflow.split("        id: decide\n", 1)[1].split("        run: |\n", 1)[1]
    script = []
    for line in step.split("\n"):
        if line.strip() and not line.startswith(" " * 10):
            break
        script.append(line[10:])
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(re.findall(r"^  (DATA_SURFACE|CLOSURE): (.+)$", workflow, re.M))
    env.update(
        EVENT="pull_request",
        BASE=base,
        GITHUB_OUTPUT=str(tmp_path / "out"),
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
    )
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)

    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
            cwd=repo,
            env=env,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    (repo / "seed").write_text("x")
    git("add", ".")
    git("commit", "-qm", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    for name in change:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text("y")
    git("add", ".")
    git("commit", "-qm", "change")
    subprocess.run(
        ["bash", "--noprofile", "--norc", "-e", "-c", "\n".join(script)],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
    )
    return dict(line.split("=", 1) for line in (tmp_path / "out").read_text().split())


def test_the_workflow_starts_on_every_pull_request():
    # A required check never reports when its workflow is filtered out by path.
    with open(_WORKFLOW, encoding="utf-8") as f:
        lines = f.read().splitlines()
    at = _line_index(lines, _line_index(lines, 0, 0, "on:"), 2, "pull_request:")
    assert lines[at + 1] == "  push:"


@pytest.mark.parametrize("change", [["README.md"], ["verify/README.md", "research/a/b.md"], ["notes/a.md"]])
def test_a_markdown_only_pull_request_skips_the_jobs(tmp_path, change):
    got = _detect(tmp_path, change)
    assert (got["gated"], got["closure_changed"], got["ris_changed"]) == ("false", "false", "false")


def test_any_other_change_runs_them_even_beside_markdown(tmp_path, runner_cmd):
    # What the suite collects, the claims, and inputs that a list of directories missed.
    paths = [f"{directory}/x.py" for directory in pytest_directories(runner_cmd)]
    paths += ["codes/a.json", "circuits/a/x.stim", "certs/a.json", "receipts/ler/a.json"]
    paths += ["conftest.py", "run_tests.py", ".python-version", "uv.lock", "qldpc", "CITATION.cff"]
    paths += ["scripts/clone-sparse.sh", ".agents/skills/a/run.py", ".github/workflows/verify.yml"]
    skipped = [p for i, p in enumerate(paths) if _detect(tmp_path / str(i), [p, "README.md"])["gated"] != "true"]
    assert not skipped


def test_a_closure_change_is_never_overridden(tmp_path):
    with open(_WORKFLOW, encoding="utf-8") as f:
        closure = re.search(r"^  CLOSURE: (.+)$", f.read(), re.M).group(1).split()
    for i, entry in enumerate(closure):
        name = entry if os.path.isfile(os.path.join(_ROOT, entry)) else f"{entry}/x"
        got = _detect(tmp_path / str(i), [name])
        assert (got["gated"], got["closure_changed"]) == ("true", "true"), entry
    with open(os.path.join(_HERE, "validator_manifest.json"), encoding="utf-8") as f:
        assert not re.search(r'\.md"', f.read()), "a pinned Markdown file would be skipped by detect"


def test_a_diff_that_cannot_be_computed_runs_them(tmp_path):
    assert _detect(tmp_path, ["README.md"], base="origin/missing")["gated"] == "true"
