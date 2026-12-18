"""verify.yml's gate-budget summary (verify/ci_gate_budget.py, issue #9074).

The step was an inline heredoc that nothing ran before a pull request did.
This runs the script against a small git repository, as the step runs it.
Slugs are fictitious: the workflow runs any test that names a changed entry.

  uv run pytest verify/test_ci_gate_budget.py
"""

import os
import subprocess
import sys

import ci_gate_budget as B

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_SCRIPT = os.path.join(_HERE, "ci_gate_budget.py")
_WORKFLOW = os.path.join(_ROOT, ".github", "workflows", "verify.yml")


def test_the_step_runs_the_script_on_the_base_sha():
    with open(_WORKFLOW, encoding="utf-8") as f:
        text = f.read()
    assert (
        '        run: python3 verify/ci_gate_budget.py "${{ github.event.pull_request.base.sha }}"'
        ' | tee -a "$GITHUB_STEP_SUMMARY"' in text
    )


def test_the_bands_split_at_300_and_600():
    assert B.band(299) == "about 3 min (n < 300)"
    assert B.band(300) == "about 14 min (300 <= n < 600)"
    assert B.band(599) == "about 14 min (300 <= n < 600)"
    assert B.band(600).startswith("about 31 min")


def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "codes").mkdir(parents=True)

    def git(*a):
        return subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True).stdout

    git("init", "-q", "-b", "work")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (root / "codes" / "old-1-1.json").write_text('{"n": 100}')
    (root / "codes" / "gone-1-1.json").write_text('{"n": 100}')
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    base = git("rev-parse", "HEAD").strip()
    (root / "codes" / "old-1-1.json").write_text('{"n": 450}')  # modified
    (root / "codes" / "big-2-2.json").write_text('{"n": 900}')  # added
    (root / "codes" / "bad-3-3.json").write_text("{not json")  # unreadable: left out
    (root / "codes" / "gone-1-1.json").unlink()  # deleted: not an AM change
    (root / "notes").mkdir()
    (root / "notes" / "big-2-2.md").write_text("# note\n")  # outside codes/
    git("add", "-A")
    git("commit", "-q", "-m", "change")
    return root, base


def run(root, *args):
    return subprocess.run([sys.executable, _SCRIPT, *args], cwd=root, capture_output=True, text=True, check=False)


def test_the_summary_names_each_added_or_modified_entry(tmp_path):
    root, base = repo(tmp_path)
    done = run(root, base)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert lines[0] == "### Expected gate budget (issue #7802)"
    rows = [line for line in lines if line.startswith("| `")]
    assert rows == [
        "| `codes/big-2-2.json` | 900 | about 31 min, up to the 90-minute cap of the accelerated pass (n >= 600) |",
        "| `codes/old-1-1.json` | 450 | about 14 min (300 <= n < 600) |",
    ]
    assert done.stdout.endswith("130-minute cap (issue #7799).\n")


def test_no_entry_and_an_unknown_base_say_so_and_pass(tmp_path):
    root, base = repo(tmp_path)
    for ref in ("HEAD", "0" * 40):
        done = run(root, ref)
        assert done.returncode == 0, done.stderr
        assert done.stdout == "expected gate budget: no changed code entries to estimate\n"
