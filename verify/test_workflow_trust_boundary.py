"""The CI trust boundary: untrusted code never runs beside trusted code or a write token.

Every PR workflow gets a read-only token, but that is not enough. In
`.github/workflows/verify.yml` the `verify` job has both the `submitted` and
`trusted` checkouts in one workspace: code from the submitted tree that runs
before the gate could rewrite files under `../trusted/` and turn the gate into
a rubber stamp. Workflows that hold a write token or a repository secret run
on main, so the code they execute is whatever merged. This file pins these
properties (issue #11097):

* the trusted `verify` job executes only base-branch scripts, passing the
  submitted data tree with `--root`/`--code-root`;
* submitted-tree code runs only in the isolated, read-only `self-tests` job
  (plus the separate compatibility-sweep job), never in a job with `trusted/`;
* write permissions are scoped to the jobs that need them, and a job holding
  one runs only pinned, critical, Code-Owned scripts, or no repository code;
* every research/kit module such a script imports is in that pinned set, so
  the rest of research/kit stays Tier 0.
"""

import ast
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_WORKFLOWS = os.path.join(_ROOT, ".github", "workflows")

if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import check_submission_scope as scope  # noqa: E402
import check_validator_integrity as integrity  # noqa: E402


def _read(name):
    with open(os.path.join(_WORKFLOWS, name), encoding="utf-8") as fh:
        return fh.read()


def _job(text, name):
    """Return the indented block of a top-level job from a workflow."""
    lines = text.splitlines()
    start = lines.index(f"  {name}:") + 1
    end = len(lines)
    for i in range(start, len(lines)):
        line = lines[i]
        if line.startswith("  ") and not line.startswith("   ") and line.rstrip().endswith(":"):
            end = i
            break
        if line and not line.startswith(" "):
            end = i
            break
    return "\n".join(lines[start:end])


def _steps(block):
    """Return [(name, text)] for named steps in a job block."""
    out = []
    lines = block.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("      - name: ")]
    for pos, i in enumerate(starts):
        end = starts[pos + 1] if pos + 1 < len(starts) else len(lines)
        out.append((lines[i][len("      - name: ") :].strip().strip('"'), "\n".join(lines[i:end])))
    return out


def _step(block, name):
    matches = [text for step_name, text in _steps(block) if step_name == name]
    assert len(matches) == 1, f"expected one step named {name!r}, found {len(matches)}"
    return matches[0]


def _permissions(block, indent):
    """Return the keys/values of a permissions block at `indent` spaces."""
    lines = block.splitlines()
    header = " " * indent + "permissions:"
    if header not in lines:
        return None
    i = lines.index(header) + 1
    body = []
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        body.append(line.strip())
        i += 1
    out = {}
    for part in body:
        key, value = part.split(":", 1)
        out[key.strip()] = value.split("#", 1)[0].strip()
    return out


def _working_directory(step):
    m = re.search(r"^\s+working-directory:\s*(\S+)\s*$", step, re.M)
    return m.group(1) if m else None


def _run_text(step, comments=False):
    m = re.search(r"^\s+run:\s*(.*)$", step, re.M)
    if not m:
        return ""
    first = m.group(1).strip()
    if first not in ("|", ">"):
        return first
    lines = step[m.end() :].splitlines()
    out = []
    for line in lines:
        if not line.strip():
            out.append("")
            continue
        if not line.startswith(" " * 10):
            break
        text = line[10:]
        if not comments and text.lstrip().startswith("#"):
            continue
        out.append(text)
    return "\n".join(out)


def test_verify_job_never_executes_submitted_tree_scripts():
    text = _read("verify.yml")
    verify = _job(text, "verify")
    steps = _steps(verify)
    assert steps, "verify job parser found no steps"

    for name, step in steps:
        wd = _working_directory(step)
        run = _run_text(step)
        if wd != "submitted":
            continue
        # Working in submitted is allowed only for git plumbing and reading
        # data. No Python/test runner/build from the submitted tree may run.
        assert "uv run" not in run, f"{name!r} runs uv from the submitted tree"
        assert "pytest" not in run, f"{name!r} runs pytest from the submitted tree"
        assert not re.search(r"(^|\s)make\s", run), f"{name!r} runs make from the submitted tree"
        for match in re.finditer(r"(^|\s)python3?\s+(\S+)", run):
            assert match.group(2) == "-", f"{name!r} runs a submitted Python file: {match.group(2)}"

    names = {name for name, _ in steps}
    assert "reconcile derived provenance table (top-up, issue #4023)" not in names
    assert "self-tests that read the committed data as a whole (data-only PRs)" not in names
    assert "self-tests that name an entry this PR changed (issue #2940)" not in names
    assert not any("accelerator (submitted tree)" in name for name in names)


def test_verify_job_trusted_steps_use_trusted_copies_against_submitted_data():
    verify = _job(_read("verify.yml"), "verify")
    checks = {
        "trusted validation stack integrity (the autoresearch gate can't be silently weakened)": "--root ../submitted",
        "provenance table staleness (advisory, issue #4023)": "--root ../submitted",
        "certificate levels (no cert may claim evidence it lacks)": "--root ../submitted",
        "verify all submissions (trusted verifier for code changes)": "--root ../submitted",
        "verify all submissions (LER stack unchanged)": "--root ../submitted",
        "distance refutation gate (trusted verifier for code changes)": "--code-root ../submitted",
    }
    for name, needle in checks.items():
        step = _step(verify, name)
        assert _working_directory(step) == "trusted", f"{name!r} does not run from trusted/"
        assert needle in _run_text(step), f"{name!r} does not point at the submitted data"


def test_submitted_tree_code_runs_only_in_the_isolated_self_tests_job():
    text = _read("verify.yml")
    self_tests = _job(text, "self-tests")
    assert "working-directory: trusted" not in self_tests
    assert "path: trusted" not in self_tests
    assert "needs.detect.outputs.data_only != 'true')" not in self_tests
    assert _permissions(self_tests, 4) is None, "self-tests must inherit the read-only workflow token"
    assert "run_tests.py -m board" in self_tests
    assert "pytest -q $SLUG_TESTS" in self_tests
    board = _step(self_tests, "self-tests that read the committed data as a whole (data-only PRs)")
    slug = _step(self_tests, "self-tests that name an entry this PR changed (issue #2940)")
    for step in (board, slug):
        assert _working_directory(step) == "submitted"
        assert "steps.changes.outputs.data_only == 'true'" in step
        assert "matrix.shard == 0" in step
    # The workflow's own token stays read-only; every write is scoped to a job.
    top = _permissions(text, 0)
    assert top and all(v.strip() == "read" or v.strip().startswith("read ") for v in top.values()), top


def test_pr_checks_runs_ruff_from_the_trusted_tree():
    text = _read("pr-checks.yml")
    pr_checks = _job(text, "pr-checks")
    for name, step in _steps(pr_checks):
        run = _run_text(step)
        if "uv run" in run:
            assert _working_directory(step) == "trusted", f"{name!r} executes submitted tooling"
    for name in ("repo-wide Ruff baseline (advisory)", "blocking Ruff check on added Python files"):
        step = _step(pr_checks, name)
        assert _working_directory(step) == "trusted"
        assert "uv run" in _run_text(step)


def test_formal_replay_keeps_issues_write_out_of_the_pr_job():
    text = _read("formal-replay.yml")
    assert _permissions(text, 0) == {"contents": "read"}
    replay = _job(text, "replay")
    assert "issues: write" not in replay
    assert "GH_TOKEN" not in replay
    report = _job(text, "report")
    perms = _permissions(report, 4)
    assert perms == {"contents": "read", "issues": "write"}
    assert "needs: replay" in report
    assert "github.event_name != 'pull_request'" in report
    # The scheduled-job guard test also reads this exact clause.
    guard = "github.event_name != 'schedule' || github.repository == 'unitaryfoundation/qldpc-challenge'"
    assert guard in report
    assert "ref: main" not in replay and "actions/checkout" not in report


def test_site_scopes_contents_write_and_pages_oidc_to_their_jobs():
    text = _read("site.yml")
    assert _permissions(text, 0) is None, "site.yml must not grant write/id-token workflow-wide"
    build = _job(text, "build")
    commit = _job(text, "commit-table")
    deploy = _job(text, "deploy")
    # The build replays kit constructors (research/kit/multisize.py), which
    # are not pinned, so its token is read-only.
    assert _permissions(build, 4) == {"contents": "read"}
    assert "research/kit/multisize.py run" in build
    assert _permissions(commit, 4) == {"contents": "write"}
    assert _permissions(deploy, 4) == {"pages": "write", "id-token": "write"}
    # The commit job runs no repository code: no uv, make, or repository
    # script, and the runner's Python only in isolated mode on the artifact.
    commit_run = "\n".join(_run_text(step) for _, step in _steps(commit))
    for needle in ("uv ", "make ", "research/kit", "verify/", "site/"):
        assert needle not in commit_run, f"commit-table runs {needle!r}"
    assert "python3 -I " in commit_run
    assert "sparse-checkout: research/repro" in commit


def test_privileged_scripts_are_pinned_critical_and_code_owned():
    pinned = set(integrity.trusted_files())
    workflows = sorted(os.listdir(_WORKFLOWS))
    for name in workflows:
        if name.endswith((".yml", ".yaml")):
            rel = f".github/workflows/{name}"
            assert rel in pinned, f"{rel} is not pinned in validator_manifest.json"
    expected = {
        "cli/diagnose_pr_failure.py",
        "site/build.py",
        "research/arxiv_watch.py",
        "research/literature/watch_report.py",
        "research/certs/certification_queue.py",
        "research/certs/certify_sweep.py",
        "research/certs/qedist_certify.py",
        "research/certs/qedist_stabilizer_certify.py",
        "research/certs/routed_certify.py",
        "research/certs/tropidist_certify.py",
        "research/audits/erasure_board.py",
        "research/audits/recapture.py",
        "research/local2d/layout_sweep.py",
        "research/derive_provenance.py",
        "research/kit/erasure.py",
        "research/kit/qedist.py",
        "verify/check_certs.py",
        "verify/check_size_budget.py",
        "verify/ler_replicate.py",
        "verify/ler_tracking_issue.py",
        "verify/replay_formal.py",
        "verify/sat_certify.py",
    }
    with open(os.path.join(_ROOT, ".github", "CODEOWNERS"), encoding="utf-8") as fh:
        owners = []
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            assert len(parts) >= 2, f"CODEOWNERS line has no owner: {line!r}"
            owners.append(parts[0].lstrip("/"))

    def owned(path):
        return any(path == p or (p.endswith("/") and path.startswith(p)) for p in owners)

    for path in sorted(expected):
        assert path in pinned, f"{path} is not pinned"
        assert scope.is_critical(path), f"{path} is not classified as critical"
        assert owned(path), f"{path} is not protected by CODEOWNERS"
    # The kit outside those modules is not critical.
    for path in ("research/kit/multisize.py", "research/kit/rebuild.py", "research/kit/bb.py"):
        assert not scope.is_critical(path), f"{path} should stay Tier 0"


def _kit_imports(rel):
    """Return the research/kit modules a script imports by name."""
    with open(os.path.join(_ROOT, rel), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split(".")[0])
    kit = os.path.join(_ROOT, "research", "kit")
    return {f"research/kit/{n}.py" for n in names if os.path.isfile(os.path.join(kit, f"{n}.py"))}


def test_every_kit_module_a_pinned_script_imports_is_pinned():
    pinned = set(integrity.trusted_files())
    scripts = [p for p in pinned if p.endswith(".py") and p.startswith(("research/", "site/", "cli/"))]
    todo, seen = list(scripts), set()
    while todo:
        rel = todo.pop()
        if rel in seen:
            continue
        seen.add(rel)
        for mod in _kit_imports(rel):
            assert mod in pinned, f"{rel} imports {mod}, which is not pinned"
            todo.append(mod)
