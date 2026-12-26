"""Write tokens stay away from code that has not had a code owner's review.

Workflows that hold a write token or a repository secret run on main, so the
code they execute is whatever merged. This file pins two properties (issue
#11097):

* write permissions are scoped to the jobs that need them, and a job holding
  one runs only pinned, critical, Code-Owned scripts, or no repository code;
* every research/kit module such a script imports is in that pinned set, so
  the rest of research/kit stays Tier 0.
"""

import ast
import json
import os
import re
import subprocess
import sys
import textwrap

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


def test_formal_replay_keeps_issues_write_out_of_the_pr_job():
    text = _read("formal-replay.yml")
    assert _permissions(text, 0) == {"contents": "read"}
    # the replay runs certificates' recipes, from a file verify.yml calls on pull requests too
    assert "uses: ./.github/workflows/formal-replay-job.yml" in _job(text, "replay")
    assert _permissions(_job(text, "replay"), 4) == {"contents": "read"}
    called = _read("formal-replay-job.yml")
    assert _permissions(called, 0) == {"contents": "read"}
    replay = _job(called, "replay")
    assert "permissions:" not in replay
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


def test_the_workflows_verify_calls_ask_for_no_more_than_the_call_grants():
    """GitHub refuses to start a run that calls a workflow asking for more, skipped jobs included.

    So a write permission added to either called file would stop every
    verify run, and no pull request may hold one (issue #17383).
    """
    verify = _read("verify.yml")
    calls = re.findall(r"^    uses: \./\.github/workflows/(\S+)$", verify, re.M)
    assert sorted(calls) == ["formal-replay-job.yml", "proof-replay.yml"]
    for job in ("proof-replay", "formal-replay"):
        block = _job(verify, job)
        assert _permissions(block, 4) == {"contents": "read"}
        assert "secrets:" not in block
    for name in calls:
        called = _read(name)
        assert "\n  workflow_call: {}\n" in called and "\n  pull_request:" not in called, name
        assert _permissions(called, 0) == {"contents": "read"}, name
        jobs = called.split("\njobs:\n", 1)[1]
        assert "permissions:" not in jobs and "${{ secrets." not in called, name


def test_the_replay_tools_are_cached_only_by_runs_on_main():
    """A pull request can write its own cache scope, so its drat-trim is built and never restored."""
    text = _read("proof-replay.yml")
    subset, weekly = _job(text, "subset"), _job(text, "replay")
    assert "actions/cache" not in subset and "replay-tools" not in subset
    assert "(github.event_name == 'pull_request')" in subset.splitlines()[0]
    assert "(github.event_name != 'pull_request')" in weekly.splitlines()[0]
    # names from the pull request reach the replay in a file, not in a script's text
    for name in (
        "list the proof_log certificates this pull request changes",
        "replay the changed certificates and a rotating subset",
    ):
        run = _run_text(_step(subset, name))
        assert "changed-proofs.txt" in run and "${{" not in run, name
    cache = _step(weekly, "restore kissat and drat-trim (runs on main)")
    assert "\n        if: github.ref == 'refs/heads/main'\n" in cache
    assert "${{ env.KISSAT_REF }}-${{ env.DRAT_TRIM_REF }}" in cache and "restore-keys" not in cache


def test_proof_replay_holds_no_write_token_and_its_report_acts_only_on_main():
    replay = _read("proof-replay.yml")
    assert _permissions(replay, 0) == {"contents": "read"}
    # A workflow that calls this one can grant no more than it holds itself.
    assert replay.count("permissions:") == 1 and "GH_TOKEN" not in replay

    text = _read("proof-replay-report.yml")
    assert _permissions(text, 0) == {"contents": "read"}
    report = _job(text, "report")
    assert _permissions(report, 4) == {"contents": "read", "actions": "read", "issues": "write"}
    condition = next(line for line in report.splitlines() if line.startswith("    if: "))
    # The branch name alone is not enough: a fork's branch can be called main.
    for clause in (
        "github.event.workflow_run.head_branch == 'main' && (",
        "github.event.workflow_run.event == 'schedule'",
        "github.event.workflow_run.event == 'workflow_dispatch'",
    ):
        assert clause in condition
    assert "pull_request" not in condition
    assert "          ref: main\n          persist-credentials: false" in report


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
        "verify/formal_repos.py",
        "verify/ler_replicate.py",
        "verify/ler_tracking_issue.py",
        "verify/ci_replay_report.sh",
        "verify/replay_coverage.py",
        "verify/replay_formal.py",
        "verify/sat_certify.py",
        "verify/schedule_watch.py",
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


def test_every_site_module_is_pinned_and_critical():
    """site/build.py renders every verdict, and so do the site_*.py modules it imports (issue #9070).

    A module added beside it is trusted the same way or the test fails, so the
    split cannot leave rendering code outside the pinned, critical set.
    """
    pinned = set(integrity.trusted_files())
    site = os.path.join(_ROOT, "site")
    modules = sorted(f"site/{n}" for n in os.listdir(site) if n.endswith(".py") and not n.startswith("test_"))
    assert "site/build.py" in modules and len(modules) > 1, modules
    for path in modules:
        assert path in pinned, f"{path} is not pinned"
        assert scope.is_critical(path), f"{path} is not classified as critical"


def test_the_critical_set_is_code_owned():
    """Every path check_submission_scope.py calls critical has a CODEOWNERS line.

    The CODEOWNERS header says its paths cover the critical set; this holds
    the two together, so a new critical path cannot land without its owners
    being named.
    """
    owners = []
    with open(os.path.join(_ROOT, ".github", "CODEOWNERS"), encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if line and not line.startswith("#"):
                owners.append(line.split()[0].lstrip("/"))

    def owned(path):
        return any(path == p or (p.endswith("/") and path.startswith(p)) for p in owners)

    for path in (*scope.CRITICAL_FILES, *(p + "guarded-path" for p in scope.CRITICAL_PREFIXES)):
        assert owned(path), f"{path} is critical but not protected by CODEOWNERS"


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


def _report_program():
    """Return the Python the report job of formal-replay.yml runs, as written."""
    report = _read("formal-replay.yml").split("\n  report:\n", 1)[1]
    marker = "python3 - <<'EOF'\n"
    assert report.count(marker) == 1, "the report job no longer runs one Python heredoc"
    start = report.index(marker) + len(marker)
    # YAML strips the block's indentation before the shell sees the heredoc
    return textwrap.dedent(report[start : report.index("\n          EOF\n", start)])


def test_formal_replay_report_prints_certificate_fields_as_literal_text(tmp_path):
    """Hold that the report job prints a certificate's fields as literal text.

    The report job holds issues: write and posts one table row per formal
    certificate to the tracking issue. A certificate is data under certs/,
    and nothing constrains its commit, theorem, toolchain or mathlib strings,
    so a field could otherwise render as markup, a mention or a link. Run the
    job's own Python on results whose every field tries to, and hold that
    each field is printed inside a code span, where GitHub renders none of
    those.
    """
    hostile = {
        "slug": "72-12-6",
        "status": "build_failed",
        "detail": "exited 3 <img src=x onerror=alert(1)> @unitaryfoundation | ok",
        "seconds": 1.5,
        "repo": "https://attacker.example/a](https://attacker.example/b) @everyone",
        "commit": "@all `x` |y",
        "theorem": "T`](https://attacker.example) <b>",
        "toolchain": "leanprover/lean4:v4.35.0`",
        "mathlib": "abc `def`",
        "toolchain_date": "2026-01-01",
        "toolchain_age_days": 300,
        "latest_toolchain": "v4.36.0",
    }
    (tmp_path / "formal-replay.json").write_text(json.dumps([hostile]), encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-c", _report_program()],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    rows = [line for line in run.stdout.splitlines() if line.startswith("| `72-12-6` |")]
    assert len(rows) == 1, run.stdout
    row = rows[0]
    assert row.count("|") == 8, "a field closed its cell early"
    inside = "".join(row.split("`")[1::2])
    outside = "".join(row.split("`")[0::2])
    # every field is still there, as text
    for field in (
        "https://attacker.example/a](https://attacker.example/b) @everyone",
        "T](https://attacker.example) <b>",
        "exited 3 <img src=x onerror=alert(1)> @unitaryfoundation  ok",
        "@all x y",
        "leanprover/lean4:v4.35.0",
        "abc def",
    ):
        assert field in inside, field
    # and none of it is outside a code span, where GitHub would act on it
    for needle in ("<", ">", "[", "]", "@everyone", "@unitaryfoundation", "@all", "http"):
        assert needle not in outside, needle
