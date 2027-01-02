"""Nine workflows commit derived data to main, and all of them do it through one job (issue #14051).

land-on-main.yml may push with the token of a GitHub App that the branch rule
lets past, so these tests pin what keeps that token narrow: one workflow holds
it, on a runner that executes nothing from the repository, after the patch was
checked, and every commit is marked so that the push starts no workflow. The
job's two scripts are run here as written, on small repositories.
"""

import glob
import os
import re
import subprocess

import pytest
from test_workflow_trust_boundary import _WORKFLOWS, _job, _permissions, _read, _run_text, _step

LAND = "land-on-main.yml"
# workflow -> (the job that lands, the job that made the patch, the path)
CALLERS = {
    "arxiv-watch-weekly.yml": ("land", "poll", "research/literature/arxiv-ledger.jsonl"),
    "certification-queue.yml": ("land", "queue", "research/certs/todo.json"),
    "certify-weekly.yml": ("land", "sweep", "research/certs/attempts.jsonl"),
    "erasure-weekly.yml": ("land", "audit", "research/audits/erasure.csv"),
    "layouts-weekly.yml": ("land", "sweep", "research/local2d/sweep_attempts.jsonl"),
    "ler-weekly.yml": ("land", "replicate", "receipts/ler"),
    "provenance-top-up.yml": ("land", "top-up", "research/provenance/derived.json"),
    "refute-weekly.yml": ("land", "reach", "receipts/search_reach.json"),
    "site.yml": ("commit-table", "build", "research/repro/multisize.json"),
}
# They also push a branch of their own and open a pull request from it.
OPEN_A_PULL_REQUEST = {"certify-weekly.yml", "layouts-weekly.yml"}


def _workflows():
    return sorted(os.path.basename(p) for p in glob.glob(os.path.join(_WORKFLOWS, "*.y*ml")))


def _triggers(text):
    block = re.search(r"^on:\n((?:(?:  .*|\s*|#.*)\n)+)", text, re.M).group(1)
    return set(re.findall(r"^  ([a-z_]+):", block, re.M))


def test_only_land_on_main_pushes_to_main():
    pushing = {n for n in _workflows() if re.search(r"git .*push\b.*\bmain\b", _read(n))}
    assert pushing == {LAND}
    calling = {n for n in _workflows() if f"uses: ./.github/workflows/{LAND}" in _read(n)}
    assert calling == set(CALLERS)


def test_only_land_on_main_can_get_the_apps_token():
    for name in _workflows():
        text = _read(name)
        assert ("create-github-app-token" in text) == (name == LAND), name
        assert ("MAIN_PUSH_APP" in text) == (name == LAND), name
    text = _read(LAND)
    assert _triggers(text) == {"workflow_call"}
    assert "secrets." not in text, "the App is asked with an OIDC token; no key is stored"


@pytest.mark.parametrize("name", CALLERS)
def test_a_caller_hands_over_one_path_and_runs_on_no_pull_request(name):
    text = _read(name)
    land, work, path = CALLERS[name]
    assert not _triggers(text) & {"pull_request", "pull_request_target", "issue_comment", "issues"}
    block = _job(text, land)
    assert "steps:" not in block and "secrets" not in block
    assert f"    needs: {work}\n" in block
    assert f"needs.{work}.outputs.changed == 'true'" in block
    assert f"      path: {path}\n" in block
    assert _permissions(block, 4) == {"contents": "write", "id-token": "write"}
    # The job that runs repository code can neither push to main nor ask the App.
    made = _job(text, work)
    assert f"git add {path}\n" in made
    assert "id-token" not in made
    assert "id-token" not in (_permissions(text, 0) or {})
    if name not in OPEN_A_PULL_REQUEST:
        granted = _permissions(made, 4) or _permissions(text, 0)
        assert granted["contents"] == "read", name


def test_site_takes_nothing_from_the_run_that_triggers_it():
    """A fork's own workflow named ler-weekly, on a branch named main, can trigger site.yml."""
    text = "\n".join(re.sub(r"(^|\s)#.*", "", line) for line in _read("site.yml").splitlines())
    assert "workflow_run" in _triggers(_read("site.yml"))
    assert text.count("workflow_run") == 1, "the trigger is the only mention of that run"
    # site.yml needs no event data at all, so every way to reach the run's fields is refused
    assert not re.search(r"github\.event\b|github\[|toJSON\(\s*github|GITHUB_EVENT_PATH", text, re.I)
    assert not re.search(r"download-artifact|gh run|gh api|actions/runs|run-id:", text)
    # A workflow_run checkout is the default branch unless a step names another commit.
    assert not re.search(r"^\s+(ref|repository):", text, re.M)


def test_the_landing_job_runs_no_repository_code_and_takes_the_token_last():
    text = _read(LAND)
    job = _job(text, "push")
    assert _permissions(text, 0) == {"contents": "read"}
    assert _permissions(job, 4) == {"contents": "write", "id-token": "write"}
    assert "persist-credentials: false" in job
    assert "ref: ${{ github.sha }}" in job
    steps = re.findall(r"^      - (?:name|uses): (.*)$", job, re.M)
    assert [s.split("@")[0] for s in steps] == [
        "actions/checkout",
        "actions/download-artifact",
        "commit the patch if it stays inside its path",
        "create the App's token (only when the App is configured)",
        "push to main (race-safe)",
    ]
    app = _step(job, "create the App's token (only when the App is configured)")
    assert "if: vars.MAIN_PUSH_APP_CLIENT_ID != ''" in app
    assert re.findall(r"permission-\S+: \S+", app) == ["permission-contents: write"]
    # Exactly one step sees the token, and with no App it is the job token.
    assert job.count("github.token") == job.count("steps.app.outputs.token") == 1
    assert "TOKEN: ${{ steps.app.outputs.token || github.token }}" in _step(job, "push to main (race-safe)")
    runs = "\n".join(_run_text(_step(job, s)) for s in steps[2:] if "token" not in s)
    assert "${{" not in runs, "inputs reach the scripts through the environment"
    for needle in ("uv ", "make ", "pip ", "verify/", "research/"):
        assert needle not in runs, needle


# -- the two scripts, run as written -------------------------------------------

_JOB = _job(_read(LAND), "push")
_COMMIT = _run_text(_step(_JOB, "commit the patch if it stays inside its path"))
_PUSH = _run_text(_step(_JOB, "push to main (race-safe)"))


class Repo:
    """A bare origin, the clone the work was done in, and the runner's clone."""

    def __init__(self, root):
        self.root = root
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env |= {
            "HOME": str(root),
            "RUNNER_TEMP": str(root),
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        (root / "for-main").mkdir()
        self.git(root, "init", "-q", "--bare", "-b", "main", "origin.git")
        self.git(root, "clone", "-q", "origin.git", "work")
        self.work, self.runner = root / "work", root / "runner"
        self.write("data/a.json", "[1]\n")
        self.write("data/t.csv", "x,y\r\n1,2\r\n")
        self.write("other.txt", "one\n")
        self.publish("base")
        self.git(root, "clone", "-q", "origin.git", "runner")

    def git(self, cwd, *args):
        ident = ("-c", "user.name=t", "-c", "user.email=t@example.org")
        run = subprocess.run(["git", *ident, *args], cwd=cwd, env=self.env, check=True, capture_output=True)
        return run.stdout.decode()

    def write(self, name, text):
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def publish(self, subject):
        self.git(self.work, "add", "-A")
        self.git(self.work, "commit", "-qm", subject)
        self.git(self.work, "push", "-q", "origin", "HEAD:main")

    def hand_over(self):
        self.git(self.work, "add", "-A")
        patch = self.git(self.work, "diff", "--cached", "--binary", "--no-renames")
        (self.root / "for-main" / "change.patch").write_bytes(patch.encode())
        self.git(self.work, "reset", "-q", "--hard")

    def run(self, script, **env):
        return subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-c", script],
            cwd=self.runner,
            env=self.env | env,
            check=False,
            capture_output=True,
            text=True,
        )

    def main(self, *args):
        return self.git(self.root / "origin.git", "log", "main", *args)


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_a_patch_lands_with_the_skip_marker(repo):
    repo.write("data/a.json", "[1, 2]\n")
    repo.write("data/t.csv", "x,y\r\n1,3\r\n")
    repo.write("data/new.json", "{}\n")
    repo.hand_over()
    done = repo.run(_COMMIT, ALLOWED="data", MESSAGE="Weekly thing: 2 rows\nsecond line")
    assert done.returncode == 0, done.stderr
    done = repo.run(_PUSH, TOKEN="t", WARN_ONLY="false")
    assert done.returncode == 0, done.stderr
    assert repo.main("-1", "--format=%B").strip() == "Weekly thing: 2 rows [skip ci]"
    assert repo.main("-1", "--format=%an").strip() == "github-actions[bot]"
    assert repo.git(repo.root / "origin.git", "show", "main:data/t.csv") == "x,y\r\n1,3\r\n"
    assert repo.main("-1", "--format=", "--name-only").split() == ["data/a.json", "data/new.json", "data/t.csv"]


def test_a_push_that_loses_the_race_rebases_and_lands(repo):
    repo.write("data/a.json", "[1, 2]\n")
    repo.hand_over()
    repo.write("other.txt", "two\n")
    repo.publish("someone else's merge")
    assert repo.run(_COMMIT, ALLOWED="data/a.json", MESSAGE="m").returncode == 0
    done = repo.run(_PUSH, TOKEN="t", WARN_ONLY="false")
    assert done.returncode == 0 and "attempt 2" in done.stdout, done.stderr
    assert repo.main("--format=%s").split("\n")[:2] == ["m [skip ci]", "someone else's merge"]


def test_a_refused_push_fails_the_job_or_warns(repo):
    hook = repo.root / "origin.git" / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    repo.git(repo.work, "reset", "-q", "--hard")
    repo.write("data/a.json", "[1, 2]\n")
    repo.hand_over()
    assert repo.run(_COMMIT, ALLOWED="data", MESSAGE="m").returncode == 0
    assert repo.run(_PUSH, TOKEN="t", WARN_ONLY="false").returncode == 1
    warned = repo.run(_PUSH, TOKEN="t", WARN_ONLY="true")
    assert warned.returncode == 0 and "::warning::" in warned.stdout


def _rename(repo):
    os.rename(repo.work / "other.txt", repo.work / "data" / "other.txt")


def _symlink(repo):
    os.symlink("/etc/passwd", repo.work / "data" / "link")


def _executable(repo):
    repo.write("data/run.sh", "x\n")
    os.chmod(repo.work / "data" / "run.sh", 0o755)


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda r: r.write("other.txt", "two\n"), "outside data"),
        (lambda r: r.write("database.txt", "a name that starts like the path\n"), "outside data"),
        (lambda r: r.write(".github/workflows/x.yml", "on: push\n"), "outside data"),
        (_rename, "outside data"),
        (_symlink, "plain file"),
        (_executable, "plain file"),
        (lambda r: r.write("data/.gitattributes", "*.json filter=lfs\n"), ".gitattributes"),
        (lambda r: r.write("data/deep/er/.gitattributes", "*.json filter=lfs\n"), ".gitattributes"),
        (lambda r: r.write("data/a.json", "[1,\n"), "JSONDecodeError"),
    ],
)
def test_a_patch_that_does_more_than_its_path_allows_is_refused(repo, change, why):
    change(repo)
    repo.hand_over()
    before = repo.git(repo.runner, "rev-parse", "HEAD")
    done = repo.run(_COMMIT, ALLOWED="data", MESSAGE="m")
    assert done.returncode != 0
    assert why in done.stdout + done.stderr
    assert repo.git(repo.runner, "rev-parse", "HEAD") == before


def test_git_gets_the_token_from_the_environment_only(repo):
    helper = next(line for line in _PUSH.splitlines() if line.startswith("helper="))
    ask = helper + '\nprintf "protocol=https\\nhost=github.com\\n\\n" | '
    ask += 'git -c credential.helper= -c credential.helper="$helper" credential fill'
    got = repo.run(ask, TOKEN="s3cret", GIT_TERMINAL_PROMPT="0")
    assert "username=x-access-token\npassword=s3cret\n" in got.stdout, got.stderr
    assert "TOKEN" not in re.sub(r"^helper=.*$", "", _PUSH, flags=re.M)


def _hand_over_script(name):
    _, work, _ = CALLERS[name]
    job = _job(_read(name), work)
    step = next(s for s in re.split(r"(?m)^(?=      - )", job) if "        id: land\n" in s)
    return _run_text(step)


@pytest.mark.parametrize("name", CALLERS)
def test_what_a_caller_hands_over_is_what_lands(repo, name):
    """Run the caller's own hand-over, after its generator, and land the result."""
    path = CALLERS[name][2]
    target = path + "/x.json" if path == "receipts/ler" else path
    repo.write(target, "[1]\n")
    repo.git(repo.work, "add", "-A")
    repo.publish("the file exists")
    repo.git(repo.runner, "pull", "-q")
    script = _hand_over_script(name)
    script = script[script.index(f"git add {path}") :]
    script = "git config user.name t; git config user.email t@example.org\n" + script
    out = repo.root / "out"
    env = repo.env | {"GITHUB_OUTPUT": str(out), "OUT_DIR": str(repo.root)}
    (repo.root / "counts.txt").write_text("3 tried\n")
    (repo.work / "queue.txt").write_text("head\n5 upper-bound entries (4 records) of 9; x\n")
    (repo.work / "topup.txt").write_text("topped up: 4 added, 9 entries\n")
    (repo.root / "for-main").rmdir()

    def hand_over():
        out.write_text("")
        argv = ["bash", "--noprofile", "--norc", "-e", "-c", script]
        done = subprocess.run(argv, cwd=repo.work, env=env, check=False, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return dict(line.split("=", 1) for line in out.read_text().splitlines())

    assert hand_over() == {}, "nothing changed, so nothing is handed over"
    repo.write(target, "[2]\n")
    outputs = hand_over()
    assert outputs.pop("changed") == "true"
    message = outputs.pop("message", "Regenerate research/repro/multisize.json")
    assert not outputs and message and "skip ci" not in message
    done = repo.run(_COMMIT, ALLOWED=path, MESSAGE=message)
    assert done.returncode == 0, done.stderr
    assert repo.run(_PUSH, TOKEN="t", WARN_ONLY="false").returncode == 0
    assert repo.main("-1", "--format=%s").strip() == f"{message} [skip ci]"
    assert repo.git(repo.root / "origin.git", "show", f"main:{target}") == "[2]\n"
    if name in OPEN_A_PULL_REQUEST:
        # the pull request's branch starts from main without the log staged
        assert repo.git(repo.work, "diff", "--cached", "--name-only") == ""
