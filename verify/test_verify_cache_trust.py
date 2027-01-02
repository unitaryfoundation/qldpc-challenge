"""Hold that the trusted gate takes nothing it executes, and no verdict, from the Actions cache.

On a pull request, actions/cache restores from the PR's own cache scope
first, and the PR's code can write that scope (a push that edits the
workflow can save any key). So the `verify` job must not restore anything
the trusted gate executes, and no earlier run's passing verdict may stand
in for a check. The job once skipped its sweep and gate on a saved verdict;
that exit is gone (issue #17382).
"""

import os
import re

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WORKFLOW = os.path.join(_ROOT, ".github", "workflows", "verify.yml")


def _verify_job():
    """Return the text of the `verify` job, from its key to the next job's."""
    with open(_WORKFLOW, encoding="utf-8") as f:
        text = f.read()
    start = text.index("\n  verify:\n")
    following = re.search(r"\n  [a-z][a-z0-9-]*:\n", text[start + 1 :])
    return text[start : start + 1 + following.start()] if following else text[start:]


def test_no_cache_restore_feeds_the_trusted_tree():
    job = _verify_job()
    assert "path: trusted/" not in job
    assert "gf2_fast*.so" not in job.split("(submitted tree)")[0].split("build optional refutation accelerator")[0]


def test_numba_kernels_are_not_restored():
    assert ".cache/numba" not in _verify_job()


def test_the_verify_job_installs_without_the_uv_cache():
    job = _verify_job()
    assert "astral-sh/setup-uv" in job
    assert "enable-cache: true" not in job
    assert "enable-cache: false" in job


def test_no_saved_verdict_stands_in_for_the_sweep_or_the_gate():
    """No step is conditioned on another run's verdict, and no verdict is saved for one."""
    job = _verify_job()
    assert "steps.passed" not in job and "steps.verdict" not in job
    assert "passed-verdict" not in job and "verify-passed-" not in job
    # what the pull request path does restore: a submitted-tree build, and the
    # search cache, whose refutations the gate re-validates (refutation_cache.py)
    caches = re.findall(r"^          key: (\S+?)-\$\{\{", job, re.M)
    assert sorted(set(caches)) == ["board-memo", "circuit-record", "gate-search", "gf2-fast"]
