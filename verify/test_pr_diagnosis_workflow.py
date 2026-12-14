"""The pr-diagnosis workflow must stay inside its trust boundary (issue #9011).

``workflow_run`` jobs execute the default branch's copy of the workflow with
a write token, reading untrusted artifacts and logs. These tests pin the
properties that keep that safe: trigger and conclusion gating, minimal
permissions, checking out only ``main`` (never a PR head), sparse-checking
out only the two scripts that run, and passing every event field through
the environment rather than interpolating it into a shell command.
"""

import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_WORKFLOW = os.path.join(_ROOT, ".github", "workflows", "pr-diagnosis.yml")


def _text():
    with open(_WORKFLOW, encoding="utf-8") as fh:
        return fh.read()


def test_triggers_on_completed_verify_and_pr_checks():
    text = _text()
    assert "workflows: [verify, pr-checks]" in text
    assert "types: [completed]" in text
    # Completion alone is not enough: only failures diagnose and successes can
    # resolve a stale diagnosis, and only PR runs (a push to main has no PR).
    assert "github.event.workflow_run.conclusion == 'failure'" in text
    assert "github.event.workflow_run.conclusion == 'success'" in text
    assert "github.event.workflow_run.event == 'pull_request'" in text
    assert "QLDPC_TRIGGER_CONCLUSION: ${{ github.event.workflow_run.conclusion }}" in text


def test_permissions_are_minimal_and_exact():
    text = _text()
    block = re.search(r"^permissions:\n((?:  .+\n)+)", text, re.M)
    assert block, "top-level permissions block missing"
    assert block.group(1) == "  contents: read\n  pull-requests: write\n  actions: read\n"


def test_checkout_is_main_only_and_sparse():
    text = _text()
    assert "ref: main" in text
    assert "persist-credentials: false" in text
    assert "cli/diagnose_pr_failure.py" in text
    assert "verify/pr_diagnosis_comment.py" in text
    # No checkout of any payload-derived ref (PR head, head branch, pull refs).
    assert not re.search(r"ref:\s*\$\{\{", text)
    assert "refs/pull" not in text
    assert "pull_request.head" not in text


def test_no_event_interpolation_in_shell_and_only_main_scripts_run():
    text = _text()
    run_lines = [line.strip() for line in text.splitlines() if line.strip().startswith("run:")]
    assert run_lines == ["run: python3 verify/pr_diagnosis_comment.py"]
    for line in run_lines:
        assert "${{" not in line
    # The workflow installs nothing and executes no downloaded code: no uv,
    # no pip, no curl. (The helper invokes cli/diagnose_pr_failure.py itself.)
    assert not re.search(r"^\s*-?\s*run:.*(uv run|pip|curl|wget)", text, re.M)
