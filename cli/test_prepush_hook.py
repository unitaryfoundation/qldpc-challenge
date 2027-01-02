"""Integration tests for the blocking .githooks/pre-push fast-gate and hook setup."""

import io
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "cli"))

import qldpc  # noqa: E402

HOOK = os.path.join(_ROOT, ".githooks", "pre-push")
CLONE_SCRIPT = os.path.join(_ROOT, "scripts", "clone-sparse.sh")


def _init_repo(tmp_path):
    """Create a minimal git repo with main branch and verify checkers copied in."""
    repo = tmp_path / "repo"
    repo.mkdir()
    for d in ("verify", "codes", "notes", "circuits", "certs/heuristic", "receipts/ler", "repro", "fieldnotes"):
        (repo / d).mkdir(parents=True)
    for fn in (
        "check_codes_format.py",
        "check_added_blobs.py",
        "check_tree_consistency.py",
        "check_prose.py",
        "check_notes.py",
        "check_submission_scope.py",
    ):
        shutil.copy2(os.path.join(_ROOT, "verify", fn), repo / "verify" / fn)

    def git(*args):
        return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)

    git("init", "-q", "-b", "main")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.com")
    # Seed one valid entry on main
    doc = {
        "schema_version": "0.3",
        "name": "[[4,1,1]] fixture",
        "code_type": "CSS",
        "n": 4,
        "k": 1,
        "checks": {"X": [[0, 1]], "Z": [[2, 3]]},
        "distance": {"d": 1, "X": {"value": 1}, "Z": {"value": 1}},
    }
    (repo / "codes" / "4-1-1.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "base")
    git("checkout", "-q", "-b", "pr")
    return repo, git


NOTE = (
    "# [[{}]] a test code\n\nThe checks join qubits [0, 1] and [2, 3] in pairs, one check of each type. They were written by "
    "hand for this test and nothing was searched. The distance is exact, since every pair of qubits was tried "
    "and the lightest logical is stored in the entry. Nothing else about it was looked at, it is far too small "
    "to be useful, and it is here only so that the hook has a new entry with a note to read.\n"
)


def _run_hook(repo, *, extra_env=None):
    env = dict(os.environ)
    env["BASE"] = "main"
    env["QLDPC_PYTHON"] = sys.executable
    if extra_env:
        env.update(extra_env)
    t0 = time.monotonic()
    proc = subprocess.run(["bash", HOOK], cwd=repo, env=env, capture_output=True, text=True, check=False)
    return proc, time.monotonic() - t0


def test_prepush_passes_clean_diff_under_10s(tmp_path):
    repo, git = _init_repo(tmp_path)
    doc = {
        "schema_version": "0.3",
        "name": "[[6,2,2]] clean",
        "code_type": "CSS",
        "n": 6,
        "k": 2,
        "checks": {"X": [[0, 1]], "Z": [[2, 3]]},
        "distance": {"d": 2, "X": {"value": 2}, "Z": {"value": 2}},
    }
    (repo / "codes" / "6-2-2.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    git("add", "codes/6-2-2.json")
    git("commit", "-q", "-m", "add valid code")
    bare, _ = _run_hook(repo)  # an added entry alone is enough for the hook to ask for its note
    assert bare.returncode != 0 and "new entry without a note" in bare.stdout + bare.stderr
    (repo / "notes" / "6-2-2.md").write_text(NOTE.format("6,2,2"), encoding="utf-8")
    git("add", "notes/6-2-2.md")
    git("commit", "-q", "-m", "add its note")
    proc, dt = _run_hook(repo)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert dt < 10.0, f"pre-push took {dt:.2f}s (budget <10s)"


def test_prepush_blocks_bad_codes_format_and_honors_skip_env(tmp_path):
    repo, git = _init_repo(tmp_path)
    (repo / "codes" / "6-2-2.json").write_text('{"n":6,"k":2,"distance":{"d":2}}', encoding="utf-8")
    git("add", "codes/6-2-2.json")
    git("commit", "-q", "-m", "one-line json")

    proc, _ = _run_hook(repo)
    assert proc.returncode != 0
    assert "written on one line" in proc.stdout + proc.stderr

    proc_skip, _ = _run_hook(repo, extra_env={"QLDPC_SKIP_PREPUSH": "1"})
    assert proc_skip.returncode == 0


def test_prepush_runs_the_frontier_rule_ci_enforces(tmp_path):
    repo, git = _init_repo(tmp_path)
    for fn in os.listdir(os.path.join(_ROOT, "verify")):
        if fn.endswith((".py", ".so")):
            shutil.copy2(os.path.join(_ROOT, "verify", fn), repo / "verify" / fn)
    (repo / ".gitignore").write_text("verify/\n", encoding="utf-8")
    doc = json.loads((repo / "codes" / "4-1-1.json").read_text(encoding="utf-8"))
    doc["checks"] = {"X": [[0, 2]], "Z": [[1, 3]]}
    (repo / "codes" / "4-1-1-b.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    (repo / "notes" / "4-1-1-b.md").write_text(NOTE.format("4,1,1"), encoding="utf-8")
    git("add", ".gitignore", "codes/4-1-1-b.json", "notes/4-1-1-b.md")
    git("commit", "-q", "-m", "a second code at an occupied point")

    proc, dt = _run_hook(repo)
    assert proc.returncode != 0
    assert "already held by [[4,1,1]] w=2 4-1-1.json" in proc.stdout + proc.stderr
    assert dt < 10.0, f"pre-push took {dt:.2f}s (budget <10s)"
    recorded, _ = _run_hook(repo, extra_env={"QLDPC_NON_FRONTIER": "1"})
    assert recorded.returncode == 0, recorded.stdout + recorded.stderr


def test_prepush_blocks_banned_dem_blob(tmp_path):
    repo, git = _init_repo(tmp_path)
    (repo / "circuits" / "4-1-1").mkdir()
    (repo / "circuits" / "4-1-1" / "memory_x.dem").write_text("error(0.001) D0\n", encoding="utf-8")
    git("add", "circuits/4-1-1/memory_x.dem")
    git("commit", "-q", "-m", "add dem")

    proc, _ = _run_hook(repo)
    assert proc.returncode != 0
    assert ".dem" in proc.stdout + proc.stderr


def test_prepush_blocks_broken_note_citation(tmp_path):
    repo, git = _init_repo(tmp_path)
    (repo / "notes" / "4-1-1.md").write_text(
        "# [[4,1,1]]\n\nSee `research/candidates/local_only.json`.\n", encoding="utf-8"
    )
    git("add", "notes/4-1-1.md")
    git("commit", "-q", "-m", "bad note")

    proc, _ = _run_hook(repo)
    assert proc.returncode != 0


def test_prepush_blocks_orphan_note(tmp_path):
    repo, git = _init_repo(tmp_path)
    (repo / "notes" / "999-1-1.md").write_text("# [[999,1,1]] orphan\n", encoding="utf-8")
    git("add", "notes/999-1-1.md")
    git("commit", "-q", "-m", "orphan note")

    proc, _ = _run_hook(repo)
    assert proc.returncode != 0
    assert "999-1-1" in proc.stdout + proc.stderr


def test_prepush_sparse_checkout_without_circuits_checks_present_dirs(tmp_path):
    repo, git = _init_repo(tmp_path)
    shutil.rmtree(repo / "circuits")
    proc, _ = _run_hook(repo)
    assert proc.returncode == 0, proc.stdout + proc.stderr

    (repo / "notes" / "888-1-1.md").write_text("# [[888,1,1]] orphan\n", encoding="utf-8")
    git("add", "notes/888-1-1.md")
    git("commit", "-q", "-m", "orphan note in sparse checkout")
    proc2, _ = _run_hook(repo)
    assert proc2.returncode != 0
    assert "888-1-1" in proc2.stdout + proc2.stderr


def test_prepush_blocks_unlinted_added_python_file(tmp_path):
    repo, git = _init_repo(tmp_path)
    (repo / "bad_mod.py").write_text("import os\nx=1+2\n", encoding="utf-8")
    git("add", "bad_mod.py")
    git("commit", "-q", "-m", "bad py")

    ruff_dir = os.path.dirname(sys.executable)
    proc, dt = _run_hook(repo, extra_env={"PATH": ruff_dir + os.pathsep + os.environ.get("PATH", "")})
    assert proc.returncode != 0
    assert dt < 10.0


def test_clone_sparse_configures_hooks_path_and_preflight_warns(tmp_path):
    text = open(CLONE_SCRIPT, encoding="utf-8").read()
    assert "git config core.hooksPath .githooks" in text

    repo, git = _init_repo(tmp_path)
    buf = io.StringIO()
    assert qldpc._warn_if_hooks_unset(str(repo), stream=buf) is True
    assert "core.hooksPath .githooks" in buf.getvalue()

    git("config", "core.hooksPath", ".githooks")
    buf2 = io.StringIO()
    assert qldpc._warn_if_hooks_unset(str(repo), stream=buf2) is False
    assert buf2.getvalue() == ""


def _run_clone_script(tmp_path, *args):
    """Run clone-sparse.sh against a local stand-in for the GitHub repository."""
    src = tmp_path / "src"
    if not src.exists():
        for d in (*CLONE_DIRS, "circuits", "docs"):
            (src / d).mkdir(parents=True)
            (src / d / "f.txt").write_text("x\n", encoding="utf-8")
        ident = ["-c", "user.name=test", "-c", "user.email=test@example.com"]
        for cmd in (["init", "-q", "-b", "main"], ["add", "."], [*ident, "commit", "-q", "-m", "base"]):
            subprocess.run(["git", *cmd], cwd=src, check=True, capture_output=True)
    cwd = tmp_path / "cwd"
    cwd.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"url.{src.as_uri()}.insteadOf",
        "GIT_CONFIG_VALUE_0": "https://github.com/unitaryfoundation/qldpc-challenge.git",
    }
    proc = subprocess.run(["sh", CLONE_SCRIPT, *args], cwd=cwd, env=env, capture_output=True, text=True, check=False)
    return proc, cwd


# What the clone must hold: ./qldpc needs cli, verify, schema and research to start.
CLONE_DIRS = "codes notes fieldnotes repro certs research verify schema cli site receipts decode .githooks".split()


@pytest.mark.parametrize(
    ("args", "name", "circuits"),
    [
        ([], "qldpc-challenge", True),
        (["mine"], "mine", True),
        (["mine", "--no-circuits"], "mine", False),
        (["--no-circuits"], "qldpc-challenge", False),
        (["--no-circuits", "mine"], "mine", False),
    ],
)
def test_clone_sparse_checks_out_what_qldpc_needs(tmp_path, args, name, circuits):
    proc, cwd = _run_clone_script(tmp_path, *args)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert os.listdir(cwd) == [name]
    want = {".git", *CLONE_DIRS} | ({"circuits"} if circuits else set())
    assert set(os.listdir(cwd / name)) == want


@pytest.mark.parametrize("args", [["--no-circuit"], ["one", "two"]])
def test_clone_sparse_refuses_arguments_it_does_not_know(tmp_path, args):
    proc, cwd = _run_clone_script(tmp_path, *args)
    assert proc.returncode == 2 and "Usage:" in proc.stderr
    assert os.listdir(cwd) == []
