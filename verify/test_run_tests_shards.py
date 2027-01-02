"""run_tests.py --shard I/K partitions the suite's files (issue #7801).

verify.yml runs a pull request's self-tests as K shard jobs. The shards must
together be the suite: every test file in exactly one of them, the same
assignment on every runner, and the files that share the session's board memo
in one shard. These tests read the plan the runner computes and the command
it builds, the way test_workflow_paths.py reads the unsharded command.
"""

import os
import sys
import types

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import run_tests  # noqa: E402

WORKFLOW = os.path.join(_ROOT, ".github", "workflows", "verify.yml")


def _command(argv, monkeypatch):
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(run_tests, "subprocess", types.SimpleNamespace(run=fake_run))
    rc = run_tests.main(argv)
    return rc, captured.get("cmd")


def test_the_shards_partition_every_test_file_and_agree_run_to_run():
    files = run_tests.test_files()
    assert files and all(f.endswith(".py") and "/test_" in f for f in files)
    assert not any(f.startswith("research/candidates/") for f in files)
    for count in (1, 3, 4):
        plan = run_tests.shard_plan(count)
        assert len(plan) == count
        seen = [p for paths, _ in plan for p in paths]
        assert sorted(seen) == files and len(seen) == len(set(seen)), f"K={count}: not a partition"
        assert plan == run_tests.shard_plan(count)  # deterministic


def test_files_that_read_the_board_pack_into_few_shards_and_each_such_shard_carries_the_cold_pass():
    readers = set(run_tests.BOARD_READERS)
    for count in (2, 4, 8):
        plan = run_tests.shard_plan(count)
        homes = [i for i, (paths, _) in enumerate(plan) if readers & set(paths)]
        assert homes, f"K={count}: no shard holds a board reader"
        for i in homes:
            paths, seconds = plan[i]
            assert seconds >= run_tests.COLD_PASS + sum(run_tests.weight(m) for m in paths if m in readers)
        # each reader shard was worth opening: without its readers the heaviest shard would be
        # at least MIN_GAIN longer, which is what the planner demanded before opening it
        assert len(homes) <= min(count, len(readers))
        if len(homes) > 1:
            fewer = run_tests.shard_plan(count, files=[f for f in run_tests.test_files() if f not in readers])
            with_readers = max(seconds for _, seconds in plan)
            assert with_readers <= max(seconds for _, seconds in fewer) + run_tests.COLD_PASS + max(
                run_tests.weight(m) for m in readers
            )
    # with light readers a second pass would save seconds, not MIN_GAIN, so they share a shard
    light = ["verify/test_board_pass_contract.py", "cli/test_cli_budget.py", "verify/test_recapture.py"]
    plan = run_tests.shard_plan(3, files=light)
    homes = [paths for paths, _ in plan if readers & set(paths)]
    assert len(homes) == 1 and set(homes[0]) == {light[0], light[1]}
    # the real readers' own time is worth a second pass once the gain clears MIN_GAIN
    plan = run_tests.shard_plan(4)
    assert len([1 for paths, _ in plan if readers & set(paths)]) == 2


def test_an_unlisted_reader_would_change_the_plan_only_by_its_own_weight():
    """The cold pass is charged per shard, so a second reader in a shard with one is free."""
    files = ["verify/test_board_pass_contract.py", "verify/test_verifier.py", "verify/test_recapture.py"]
    plan = run_tests.shard_plan(2, files=files)
    board = next(paths for paths, _ in plan if "verify/test_board_pass_contract.py" in paths)
    assert "verify/test_verifier.py" in board and "verify/test_recapture.py" not in board


def test_the_weights_name_files_that_exist():
    for path in list(run_tests.WEIGHTS) + list(run_tests.BOARD_READERS):
        assert os.path.exists(os.path.join(_ROOT, path)), f"run_tests.py weights a file that is gone: {path}"


def test_a_shard_command_runs_its_files_and_the_default_runs_the_directories(monkeypatch):
    rc, cmd = _command(["--shard", "1/4"], monkeypatch)
    assert rc == 0 and "pytest" in cmd
    tail = cmd[cmd.index("pytest") + 1 :]
    assert tail == run_tests.shard_plan(4)[1][0]
    rc, cmd = _command([], monkeypatch)
    assert cmd[cmd.index("pytest") + 1 :] == run_tests.DIRECTORIES
    rc, cmd = _command(["--shard", "0/2", "--skip-slow", "-q"], monkeypatch)
    assert rc == 0 and "-q" in cmd and any(a.startswith("--ignore=") for a in cmd)


@pytest.mark.parametrize("spec", ["4/4", "a/4", "1", "0/0", "1/0"])
def test_a_malformed_shard_is_a_usage_error_that_runs_nothing(spec, monkeypatch):
    rc, cmd = _command(["--shard", spec], monkeypatch)
    assert rc == 2 and cmd is None


def test_the_workflow_runs_the_shards_it_declares():
    """The matrix list and SHARDS agree, and the step calls run_tests.py --shard."""
    with open(WORKFLOW, encoding="utf-8") as f:
        text = f.read()
    job = text[text.index("\n  self-tests:\n") :]
    job = job[: job.index("\n  board-tests:\n")]
    import re

    matrix = re.search(r"^\s+shard: \[(.+?)\]$", job, re.M)
    shards = re.search(r'^\s+SHARDS: "(\d+)"$', job, re.M)
    assert matrix and shards, "the self-tests job no longer declares a shard matrix and SHARDS"
    assert [int(x) for x in matrix.group(1).split(",")] == list(range(int(shards.group(1))))
    assert 'run_tests.py --shard "$SHARD/$SHARDS"' in job
    # the summary waits for the shards, and for the detect job that decides
    # whether skipping them was intended
    summary = text[text.index("\n  self-tests-summary:\n") :]
    assert "needs: [detect, self-tests, board-tests]" in summary[: summary.index("steps:")]
    # the blobless checkout gets the blobs of codes/ history in bulk before the
    # replay tests read them one at a time (issue #7801)
    assert "backfill --sparse" in job and job.index("backfill --sparse") < job.index("run_tests.py --shard")


def test_every_history_reader_exists_and_the_workflow_reads_the_list():
    # verify.yml backfills codes/ history blobs only in a shard holding one of
    # these files, so a stale or misspelled path would silently drop the fetch
    for path in run_tests.HISTORY_READERS:
        assert os.path.isfile(os.path.join(_ROOT, path)), path
    with open(os.path.join(_ROOT, ".github", "workflows", "verify.yml"), encoding="utf-8") as f:
        workflow = f.read()
    assert "run_tests.HISTORY_READERS" in workflow
    assert "test_frontier_history.py\", \"test_cli_targets.py" not in workflow
