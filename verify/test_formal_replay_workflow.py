"""formal-replay runs on a pull request must replay only what the PR changed.

The workflow used to replay every formal certificate on every pull request that
touched `certs/**`, including unrelated cert PRs (median 14 min each). The
selection step of formal-replay-job.yml now decides what to replay, and
verify.yml calls that job only when there is something
(verify/ci_replays_needed.py, held by test_ci_replays_needed.py). These tests pin the decision points
so a later edit cannot silently restore the replay-everything path.
"""

import os

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WORKFLOW = os.path.join(_ROOT, ".github", "workflows", "formal-replay-job.yml")


@pytest.fixture(scope="module")
def text():
    with open(_WORKFLOW, encoding="utf-8") as fh:
        return fh.read()


def test_selection_step_runs_before_the_replay(text):
    assert text.index("id: select") < text.index("id: replay")


def test_pull_request_falls_back_to_everything_only_for_the_replayer(text):
    assert 'git diff --quiet "$BASE"...HEAD -- verify/replay_formal.py' in text


def test_pull_request_replays_only_changed_formal_certificates(text):
    assert "--diff-filter=AMR \"$BASE\"...HEAD -- 'certs/*.json'" in text
    assert 'level") == "formal"' in text
    assert 'emit false ""' in text


def test_replay_commands_take_the_selection_not_a_hardcoded_all(text):
    assert "verify/replay_formal.py $ARGS --timeout 2400" in text
    assert "verify/replay_formal.py --all --timeout 2400" not in text
    assert "--all --head" not in text


def test_failure_gate_ignores_a_skipped_replay(text):
    assert "steps.select.outputs.run == 'true' && steps.replay.outcome != 'success'" in text


def test_slugs_are_validated_before_use(text):
    assert '*[!A-Za-z0-9._-]*|""' in text


def test_ci_never_replays_at_the_default_branch(text):
    """CI builds only the commit a certificate records, never `--head`.

    A `--head` replay builds whatever an admitted repository's default branch
    holds that week, code nobody here has reviewed, on the default branch
    where a job can write cache entries other workflows restore. It is for a
    maintainer to run locally (verify/replay_formal.py).
    """
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "--head" not in code
    assert "formal-replay-head" not in code
