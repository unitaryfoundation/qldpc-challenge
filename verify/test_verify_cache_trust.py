"""Hold that the trusted gate takes nothing it executes, or its skip, from the Actions cache.

On a pull request, actions/cache restores from the PR's own cache scope
first, and the PR's code can write that scope (a push that edits the
workflow can save any key). So the `verify` job must not restore anything
the trusted gate executes, and its early exit on an already-passed digest
must rest on what GitHub says about the run, not on a restored marker.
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


def _step(job, step_id):
    """Return the text of the step with ``id: step_id``."""
    at = job.index(f"id: {step_id}\n")
    begin = job.rindex("\n      - ", 0, at)
    end = job.find("\n      - ", at)
    return job[begin : end if end != -1 else len(job)]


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


def test_the_skip_is_taken_only_from_the_checked_verdict():
    job = _verify_job()
    check = _step(job, "passed")
    for needle in ("HEAD_SHA", '"conclusion": "success"', '"event": "pull_request"', ".github/workflows/verify.yml"):
        assert needle in check, needle
    # the restore's own hit is read once, by the check; every other step reads the check's answer
    assert job.count("steps.verdict.outputs.cache-hit") == 1
    assert "steps.verdict.outputs.cache-hit" in check
