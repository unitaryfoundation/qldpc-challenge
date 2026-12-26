"""Which pull requests start a certificate replay (issue #17383).

verify.yml's `detect` job runs verify/ci_replays_needed.py and calls
proof-replay.yml and formal-replay-job.yml on its answer. These tests run the
step's own shell on small repositories. The case the change exists for is a
submission with a solver-tier certificate, which starts neither; everything
that cannot be read must start both.
"""

import json
import os
import re
import shutil
import subprocess

import ci_replays_needed as R
import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_WORKFLOW = os.path.join(os.path.dirname(_HERE), ".github", "workflows", "verify.yml")
_STEP = "      - name: decide which certificate replays this run needs\n"


def _cert(level):
    return json.dumps({"slug": "a-1-1", "verification": {"level": level}})


def _workflow():
    with open(_WORKFLOW, encoding="utf-8") as f:
        return f.read()


def _script():
    step = _workflow().split(_STEP, 1)[1].split("        run: |\n", 1)[1]
    body = []
    for line in step.split("\n"):
        if line.strip() and not line.startswith(" " * 10):
            break
        body.append(line[10:])
    return "\n".join(body)


def _repo(tmp_path, change, script=True):
    """Make a repository whose HEAD makes `change` to origin/main; return it and the step's environment."""
    repo = tmp_path / "repo"
    (repo / "verify").mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    out = tmp_path / "out"
    env.update(BASE="origin/main", GITHUB_OUTPUT=str(out), GITHUB_STEP_SUMMARY=str(tmp_path / "summary"))

    def git(*args):
        cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args]
        subprocess.run(cmd, cwd=repo, env=env, check=True, capture_output=True)

    git("init", "-q")
    if script:
        shutil.copy(os.path.join(_HERE, "ci_replays_needed.py"), repo / "verify")
    for name in ("solver", "proof_log", "formal"):
        (repo / "certs").mkdir(exist_ok=True)
        (repo / "certs" / f"old-{name.replace('_', '-')}.json").write_text(_cert(name))
        (repo / "codes").mkdir(exist_ok=True)
        (repo / "codes" / f"old-{name.replace('_', '-')}.json").write_text("{}")
    git("add", ".")
    git("commit", "-qm", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    for path, text in change.items():
        if text is None:
            (repo / path).unlink()
        else:
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(text)
    git("add", "-A")
    git("commit", "-qm", "change", "--allow-empty")
    return repo, env


def _decide(tmp_path, change, base="origin/main", script=True, path=None):
    """Return (proof, formal) as the step outputs them for a pull request making `change`."""
    repo, env = _repo(tmp_path, change, script)
    env.update(BASE=base, PATH=path or env["PATH"])
    out = tmp_path / "out"
    subprocess.run(
        ["bash", "--noprofile", "--norc", "-e", "-c", _script()], cwd=repo, env=env, check=True, capture_output=True
    )
    got = dict(line.split("=", 1) for line in out.read_text().split())
    assert set(got) == {"proof_replay", "formal_replay"}
    return got["proof_replay"], got["formal_replay"]


NEITHER, PROOF, FORMAL, BOTH = ("false", "false"), ("true", "false"), ("false", "true"), ("true", "true")


@pytest.mark.parametrize(
    ("change", "want"),
    [
        # what nearly every submission carries
        ({"codes/a-1-1.json": "{}", "notes/a-1-1.md": "x", "certs/a-1-1.json": _cert("solver")}, NEITHER),
        ({"certs/a-1-1.json": _cert("proof_log")}, PROOF),
        ({"certs/a-1-1.json": _cert("formal")}, FORMAL),
        ({"certs/old-solver.json": _cert("proof_log")}, PROOF),
        ({"certs/a-1-1.json": _cert("solver"), "certs/b-1-1.json": _cert("formal")}, FORMAL),
        ({"certs/a-1-1.json": _cert("proof_log"), "certs/b-1-1.json": _cert("formal")}, BOTH),
        ({"certs/proof_log_batch.jsonl": "{}\n"}, PROOF),
        ({"certs/heuristic/a-1-1.json": "{}"}, NEITHER),
        ({"uv.lock": "x"}, PROOF),
        ({"verify/formal_repos.py": "x"}, FORMAL),
        ({"certs/old-formal.json": None, "certs/old-proof-log.json": None}, NEITHER),
        ({"codes/a-1-1.json": "{}", "research/x.py": "x"}, NEITHER),
        # the recorded formula is regenerated from the code, so the code alone can strand it
        ({"codes/old-proof-log.json": "[]"}, PROOF),
        ({"codes/old-solver.json": "[]"}, NEITHER),
        ({"codes/old-formal.json": "[]"}, NEITHER),  # formal-replay-job picks by certificate
        ({"codes/old-proof-log.json": None}, NEITHER),
        ({"codes/old-solver.json": "[]", "certs/old-solver.json": _cert("formal")}, FORMAL),
        # a certificate that cannot be read, or at a tier the script does not know
        ({"certs/a-1-1.json": "{"}, BOTH),
        ({"certs/a-1-1.json": "[]"}, BOTH),
        ({"certs/a-1-1.json": "{}"}, BOTH),
        ({"certs/a-1-1.json": _cert("Formal")}, BOTH),
        ({"certs/a-1-1.json": _cert(["solver"])}, BOTH),
        ({"certs/a b\n.json": _cert("formal")}, FORMAL),
    ],
)
def test_a_replay_starts_only_for_its_own_tier(tmp_path, change, want):
    assert _decide(tmp_path, change) == want


def test_a_changed_script_starts_its_replay(tmp_path):
    cases = [(p, PROOF) for p in R.PROOF_FILES] + [(p, FORMAL) for p in R.FORMAL_FILES] + [(R.SELF, BOTH)]
    for i, (path, want) in enumerate(cases):
        text = "x"
        if path == R.SELF:
            with open(R.__file__, encoding="utf-8") as f:
                text = f.read() + "\n# edited\n"
        assert _decide(tmp_path / str(i), {path: text}) == want, path
        assert os.path.isfile(os.path.join(os.path.dirname(_HERE), path)), path


def test_the_formal_replay_reruns_everything_for_the_files_that_start_it():
    """A file that starts the job but is not in its own diff would replay nothing and pass."""
    with open(os.path.join(os.path.dirname(_WORKFLOW), "formal-replay-job.yml"), encoding="utf-8") as f:
        listed = re.search(r'git diff --quiet "\$BASE"\.\.\.HEAD -- (.*); then', f.read()).group(1)
    assert set(listed.split()) == R.FORMAL_FILES


def test_the_number_of_git_processes_does_not_grow_with_the_change(tmp_path):
    """`detect` stops after five minutes, and a process per certificate took three on the whole board."""
    log = tmp_path / "log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").write_text(f'#!/bin/sh\necho x >> "{log}"\nexec "{shutil.which("git")}" "$@"\n')
    (bin_dir / "git").chmod(0o755)
    path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    counts = []
    for n in (1, 30):
        change = {f"certs/a-1-{i}.json": _cert("solver") for i in range(n)}
        assert _decide(tmp_path / str(n), change, path=path) == NEITHER
        counts.append(len(log.read_text().split()))
        log.unlink()
    assert counts[0] == counts[1] > 0


def _listed(tmp_path, change):
    """Run proof-replay.yml's listing step on a merge commit, checked out two commits deep as there."""
    repo, env = _repo(tmp_path, change)
    clone = tmp_path / "clone"
    script = (
        "git config user.name t && git config user.email t@example.org && git branch -q pr && "
        "git checkout -q --detach origin/main && git merge -q --no-ff -m merge pr && git branch -q merged && "
        f"git clone -q --depth 2 -b merged 'file://{repo}' '{clone}'"
    )
    subprocess.run(["bash", "-ec", script], cwd=repo, env=env, check=True, capture_output=True)
    with open(os.path.join(os.path.dirname(_WORKFLOW), "proof-replay.yml"), encoding="utf-8") as f:
        text = f.read()
    assert text.count("          fetch-depth: 2  #") == 1
    run = re.search(r"^        run: (python3 verify/ci_replays_needed\.py --changed-proofs .*)$", text, re.M).group(1)
    env["RUNNER_TEMP"] = str(tmp_path)
    r = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", run], cwd=clone, env=env, capture_output=True, text=True, check=False
    )
    return r.returncode, (tmp_path / "changed-proofs.txt").read_text().split("\n"), r.stderr


def test_the_changed_proofs_are_listed_by_name(tmp_path):
    change = {
        "certs/b-1-1.json": _cert("proof_log"),
        "certs/a-1-1.json": _cert("solver"),
        "certs/c-1-1.json": "{",
        "codes/old-proof-log.json": "[]",
        "codes/b-1-1.json": "{}",
    }
    assert _listed(tmp_path / "some", change)[:2] == (0, ["b-1-1", "old-proof-log", ""])
    assert _listed(tmp_path / "none", {"certs/a-1-1.json": _cert("solver")})[:2] == (0, [""])


@pytest.mark.parametrize("name", ["$(id)", "a;id", "--all", "a b", "a\nb", "A-1", "sub/a-1"])
def test_a_file_name_that_is_not_a_slug_is_refused(tmp_path, name):
    rc, listed, err = _listed(tmp_path, {f"certs/{name}.json": _cert("proof_log")})
    assert rc != 0 and listed == [""] and "not a certificate name" in err


def test_a_change_that_cannot_be_read_starts_both(tmp_path):
    solver = {"certs/a-1-1.json": _cert("solver")}
    assert _decide(tmp_path / "base", solver, base="origin/missing") == BOTH
    assert _decide(tmp_path / "script", solver, script=False) == BOTH


def test_the_calls_run_unless_detect_said_false():
    """A `detect` that failed leaves both outputs empty, and the replays run."""
    text = _workflow()
    for name, called in (("proof", "proof-replay.yml"), ("formal", "formal-replay-job.yml")):
        assert f"      {name}_replay: ${{{{ steps.replays.outputs.{name}_replay }}}}\n" in text
        job = text.split(f"\n  {name}-replay:\n", 1)[1].split("\n\n", 1)[0]
        cond = next(line for line in job.splitlines() if line.startswith("    if: "))
        assert (
            f"!cancelled() && github.event_name == 'pull_request' && needs.detect.outputs.{name}_replay != 'false'"
            in cond
        )
        assert f"    uses: ./.github/workflows/{called}" in job.splitlines()
    checkout = text[: text.index(_STEP)].rsplit("sparse-checkout: |", 1)[1]
    assert re.search(r"^ +verify/ci_replays_needed\.py$", checkout, re.M), "detect does not check the script out"


def test_the_weekly_and_dispatched_replays_keep_their_own_triggers():
    for name in ("proof-replay.yml", "formal-replay.yml"):
        with open(os.path.join(os.path.dirname(_WORKFLOW), name), encoding="utf-8") as f:
            text = f.read()
        assert "\n  schedule:\n    - cron: " in text and "\n  workflow_dispatch:\n" in text, name
