"""Tests for cli/merge_eligible_prs.py, the maintainer-only merge helper.

The behaviors worth pinning are the fail-closed ones: metadata and current-head
check requirements, the one-code-and-its-note scope, overlap blocking between
PRs claiming the same code record, the head-SHA pin on the merge command, and
that comments are only ever posted in --merge mode.
"""

import json
import os
import subprocess
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from cli import merge_eligible_prs


def _code_document(model: Any = "Claude Opus 5", authors: list[Any] | None = None):
    return {
        "provenance": {
            "model": model,
            "authors": authors if authors is not None else ["@submitter"],
        }
    }


def _successful_checks(head_sha="abc123"):
    return [
        {
            "id": 1,
            "name": "verify",
            "head_sha": head_sha,
            "status": "completed",
            "conclusion": "success",
            "started_at": "2026-09-25T10:00:00Z",
        },
        {
            "id": 2,
            "name": "pr-checks",
            "head_sha": head_sha,
            "status": "completed",
            "conclusion": "success",
            "started_at": "2026-09-25T10:01:00Z",
        },
        {
            "id": 5,
            "name": "self-tests-summary",
            "head_sha": head_sha,
            "status": "completed",
            "conclusion": "success",
            "started_at": "2026-09-25T10:04:00Z",
        },
    ]


def _pr():
    return {
        "number": 17,
        "title": "Add a code",
        "html_url": "https://github.com/example/repo/pull/17",
        "draft": False,
        "state": "open",
        "user": {"login": "submitter"},
        "head": {"sha": "abc123"},
        "base": {"ref": "main"},
    }


@pytest.fixture(autouse=True)
def _no_workflow_runs(monkeypatch):
    monkeypatch.setattr(merge_eligible_prs, "list_workflow_runs", lambda _repo, _sha: [])


@pytest.fixture(autouse=True)
def _no_reviews(monkeypatch):
    monkeypatch.setattr(merge_eligible_prs, "list_reviews", lambda _repo, _number: [])


@pytest.fixture(autouse=True)
def _no_thread_and_no_board(monkeypatch):
    """No comments, and a frontier rule that holds nothing: the tests of either set their own."""
    monkeypatch.setattr(merge_eligible_prs, "list_comments", lambda _repo, _number: [])
    monkeypatch.setattr(merge_eligible_prs, "frontier_reason", lambda _board, _new, _removed: None)
    monkeypatch.setattr(merge_eligible_prs, "stacking_reason", lambda _board, _new, _removed: None)


def test_metadata_requires_model_and_declared_authors():
    assert merge_eligible_prs.metadata_error(_code_document()) is None
    assert merge_eligible_prs.metadata_error(_code_document(model="  ")) == ("missing or empty provenance.model")
    assert merge_eligible_prs.metadata_error(_code_document(authors=[])) == ("missing or empty provenance.authors")
    assert (
        merge_eligible_prs.metadata_error(_code_document(authors=["@submitter", None]))
        == "provenance.authors must contain non-empty strings"
    )


def test_metadata_accepts_a_nonempty_model_ensemble():
    assert merge_eligible_prs.metadata_error(_code_document(model=["Claude Opus 5", "GPT-5.6 Luna"])) is None
    assert merge_eligible_prs.metadata_error(_code_document(model=[])) == ("missing or empty provenance.model")


def test_metadata_rejects_noncanonical_model_and_model_in_authors():
    assert "not canonical" in merge_eligible_prs.metadata_error(_code_document(model="Mimo-V2.6-Flash"))
    assert "provenance.authors" in merge_eligible_prs.metadata_error(
        _code_document(authors=["@submitter", "Claude Opus 5"])
    )
    assert merge_eligible_prs.metadata_error(_code_document(model="human")) is None


def test_claim_paths_tracks_both_sides_of_a_code_rename():
    files = [
        {
            "filename": "codes/666-150-48.json",
            "previous_filename": "codes/666-150-66.json",
            "status": "renamed",
        }
    ]
    assert merge_eligible_prs._claim_paths(files) == [
        "codes/666-150-48.json",
        "codes/666-150-66.json",
    ]


def test_metadata_comment_explains_missing_provenance_fields():
    result = merge_eligible_prs.Evaluation(
        17,
        "Add a code",
        "",
        "abc123",
        metadata_errors=[
            ("codes/10-2-3.json", "missing or empty provenance.model"),
            ("codes/10-2-3.json", "missing or empty provenance.authors"),
        ],
    )

    body = merge_eligible_prs.metadata_comment_body(result)

    assert body is not None
    assert "Auto-merge was skipped" in body
    assert "codes/10-2-3.json" in body
    assert "provenance.model" in body
    assert "provenance.authors" in body
    assert "merge-eligibility-metadata:abc123" in body


def test_metadata_comment_is_deduplicated_per_pr_head(monkeypatch):
    result = merge_eligible_prs.Evaluation(
        17,
        "Add a code",
        "",
        "abc123",
        metadata_errors=[("codes/10-2-3.json", "missing or empty provenance.model")],
    )
    calls = []
    monkeypatch.setattr(merge_eligible_prs, "_api_pages", lambda _endpoint: [])
    monkeypatch.setattr(merge_eligible_prs, "_run_gh", lambda args: calls.append(args) or "")

    assert merge_eligible_prs.post_metadata_comment("example/repo", result)
    assert len(calls) == 1
    marker = "merge-eligibility-metadata:abc123"
    monkeypatch.setattr(
        merge_eligible_prs,
        "_api_pages",
        lambda _endpoint: [{"body": f"Already commented <!-- {marker} -->"}],
    )
    assert not merge_eligible_prs.post_metadata_comment("example/repo", result)
    assert len(calls) == 1


def test_metadata_comment_rechecks_pr_head_and_metadata(monkeypatch):
    stale = merge_eligible_prs.Evaluation(
        17,
        "Add a code",
        "",
        "abc123",
        metadata_errors=[("codes/10-2-3.json", "missing or empty provenance.model")],
    )
    posted = []
    monkeypatch.setattr(merge_eligible_prs, "_refresh_pr", lambda _repo, _number: _pr())
    monkeypatch.setattr(
        merge_eligible_prs,
        "evaluate_pr",
        lambda _repo, _pr_data, _base: merge_eligible_prs.Evaluation(
            17,
            "Add a code",
            "",
            "abc123",
            metadata_errors=[("codes/10-2-3.json", "missing or empty provenance.model")],
        ),
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "post_metadata_comment",
        lambda _repo, result: posted.append(result.number) or True,
    )
    assert merge_eligible_prs.comment_if_metadata_is_still_missing("example/repo", "main", stale)
    assert posted == [17]

    monkeypatch.setattr(
        merge_eligible_prs,
        "_refresh_pr",
        lambda _repo, _number: {**_pr(), "head": {"sha": "new-sha"}},
    )
    assert not merge_eligible_prs.comment_if_metadata_is_still_missing("example/repo", "main", stale)
    assert posted == [17]


def test_block_overlapping_eligible_prs_for_same_code():
    first = merge_eligible_prs.Evaluation(17, "first", "", "a", eligible=True, claim_paths=["codes/x.json"])
    second = merge_eligible_prs.Evaluation(18, "second", "", "b", eligible=True, claim_paths=["codes/x.json"])
    unrelated = merge_eligible_prs.Evaluation(19, "other", "", "c", eligible=True, claim_paths=["codes/y.json"])

    merge_eligible_prs.block_overlapping_prs([first, second, unrelated])

    assert not first.eligible
    assert not second.eligible
    assert first.reasons == ["overlaps code record codes/x.json with PR(s) #18"]
    assert second.reasons == ["overlaps code record codes/x.json with PR(s) #17"]
    assert unrelated.eligible


def test_changed_code_paths_includes_circuit_entries_but_not_deleted_codes():
    files = [
        {"filename": "codes/10-2-3.json", "status": "modified"},
        {"filename": "codes/20-4-5.json", "status": "removed"},
        {"filename": "circuits/30-6-7/memory_x.stim", "status": "added"},
        {"filename": "notes/10-2-3.md", "status": "modified"},
    ]
    assert merge_eligible_prs.changed_code_paths(files) == [
        "codes/10-2-3.json",
        "codes/30-6-7.json",
    ]


def test_one_code_with_its_note_is_the_unit_of_auto_merge(monkeypatch):
    assert merge_eligible_prs.too_many_codes_reason(["codes/10-2-3.json"]) is None
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "notes/10-2-3.md", "status": "added"},
        ],
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, _sha: _code_document(),
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_check_runs",
        lambda _repo, _sha: _successful_checks(),
    )

    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")

    assert result.eligible
    assert result.reasons == []


def _evaluate_with_files(monkeypatch, files):
    monkeypatch.setattr(merge_eligible_prs, "list_pr_files", lambda _repo, _number: files)
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, _sha: _code_document(),
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_check_runs",
        lambda _repo, _sha: _successful_checks(),
    )
    return merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")


def test_a_pr_changing_a_critical_path_is_blocked(monkeypatch):
    # A green verify check is not enough: a critical path needs a code owner's
    # review, so auto-merge leaves it to a maintainer.
    result = _evaluate_with_files(
        monkeypatch,
        [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "verify/qldpc_verify.py", "status": "modified"},
        ],
    )
    assert not result.eligible
    assert result.reasons == [
        "changes verifier-critical path(s) verify/qldpc_verify.py; "
        "auto-merge covers a code submission only, so a maintainer reviews this PR"
    ]


def test_a_pr_changing_a_path_outside_the_submission_surface_is_blocked(monkeypatch):
    result = _evaluate_with_files(
        monkeypatch,
        [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "research/kit/search.py", "status": "modified"},
        ],
    )
    assert not result.eligible
    assert result.reasons == [
        "changes path(s) outside the submission surface research/kit/search.py; "
        "auto-merge covers a code submission only, so a maintainer reviews this PR"
    ]


def test_a_rename_from_a_critical_path_is_blocked(monkeypatch):
    result = _evaluate_with_files(
        monkeypatch,
        [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "notes/moved.md", "previous_filename": "verify/check_certs.py", "status": "renamed"},
        ],
    )
    assert not result.eligible
    assert result.reasons == [
        "changes verifier-critical path(s) verify/check_certs.py; "
        "auto-merge covers a code submission only, so a maintainer reviews this PR"
    ]


def test_the_path_scope_covers_every_submission_surface_prefix():
    files = [
        {"filename": path}
        for path in (
            "codes/10-2-3.json",
            "circuits/10-2-3/memory_x.stim",
            "notes/10-2-3.md",
            "fieldnotes/2026-12-16-note.md",
            "repro/10-2-3.json",
            "certs/10-2-3.json",
        )
    ]
    assert merge_eligible_prs.out_of_scope_reason(files) is None
    assert merge_eligible_prs.out_of_scope_reason([{"filename": "scripts/bulk_submit.sh"}]) is not None
    assert merge_eligible_prs.out_of_scope_reason([{"filename": "verify/replay_formal.py"}]) is not None


def test_path_scope_mirrors_submission_shape_rules():
    reason = merge_eligible_prs.out_of_scope_reason(
        [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "repro/20-4-5.json", "status": "added"},
            {"filename": "circuits/10-2-3/memory_x.dem", "status": "added"},
            {"filename": "codes/nested/10-2-3.json", "status": "added"},
        ]
    )
    assert reason is not None
    assert "repro/20-4-5.json" in reason
    assert "circuits/10-2-3/memory_x.dem" in reason
    assert "codes/nested/10-2-3.json" in reason


def test_a_pr_deleting_a_code_board_artifact_is_blocked(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "codes/20-4-5.json", "status": "removed"},
        ],
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, _sha: _code_document(),
    )
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible
    assert any("removes code board artifact(s) codes/20-4-5.json" in reason for reason in result.reasons)


def test_pr_carrying_more_than_one_code_is_blocked(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "notes/10-2-3.md", "status": "added"},
            {"filename": "codes/20-4-5.json", "status": "added"},
            {"filename": "notes/20-4-5.md", "status": "added"},
        ],
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, _sha: _code_document(),
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_check_runs",
        lambda _repo, _sha: _successful_checks(),
    )

    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")

    assert not result.eligible
    assert result.reasons == [
        "2 code records in one PR (codes/10-2-3.json, codes/20-4-5.json); "
        "auto-merge covers one code and its note per PR, so a maintainer reviews this one"
    ]
    assert result.metadata_errors == []
    assert result.models == ["Claude Opus 5", "Claude Opus 5"]


def test_a_second_code_reached_only_through_circuits_also_blocks(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [
            {"filename": "codes/10-2-3.json", "status": "modified"},
            {"filename": "circuits/20-4-5/memory_z.stim", "status": "added"},
        ],
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, _sha: _code_document(),
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_check_runs",
        lambda _repo, _sha: _successful_checks(),
    )

    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")

    assert not result.eligible
    assert len(result.reasons) == 1
    assert "codes/20-4-5.json" in result.reasons[0]


def test_blocked_batch_pr_still_reports_its_missing_metadata(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "codes/20-4-5.json", "status": "added"},
        ],
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, path, _sha: _code_document(model=None) if path == "codes/20-4-5.json" else _code_document(),
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_check_runs",
        lambda _repo, _sha: _successful_checks(),
    )

    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")

    assert not result.eligible
    assert result.metadata_errors == [("codes/20-4-5.json", "missing or empty provenance.model")]
    assert merge_eligible_prs.metadata_comment_body(result) is not None


def test_a_batch_pr_is_never_merged(monkeypatch):
    result = merge_eligible_prs.Evaluation(
        17,
        "Add two codes",
        "",
        "abc123",
        reasons=[
            "2 code records in one PR (codes/10-2-3.json, codes/20-4-5.json); "
            "auto-merge covers one code and its note per PR, so a maintainer reviews this one"
        ],
    )
    merges = []
    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: [_pr()])
    monkeypatch.setattr(merge_eligible_prs, "evaluate_pr", lambda _repo, _pr, _base, **_kwargs: result)
    monkeypatch.setattr(
        merge_eligible_prs,
        "merge_pr",
        lambda _repo, _number, _sha: merges.append(_number),
    )

    assert merge_eligible_prs.main(["--merge"]) == 0
    assert merges == []


def test_checks_require_success_on_the_current_head():
    assert merge_eligible_prs.check_failures(_successful_checks(), "abc123") == []
    failures = merge_eligible_prs.check_failures(_successful_checks(), "new-sha")
    assert failures == [
        "missing verify check on current head",
        "missing self-tests-summary check on current head",
        "missing pr-checks check on current head",
    ]


def test_latest_check_run_must_be_successful():
    runs = _successful_checks()
    runs.append(
        {
            "id": 3,
            "name": "verify",
            "head_sha": "abc123",
            "status": "in_progress",
            "started_at": "2026-09-25T10:02:00Z",
        }
    )
    assert merge_eligible_prs.check_failures(runs, "abc123") == ["verify is in_progress/no conclusion"]


def test_a_newer_queued_rerun_is_not_hidden_by_an_older_success():
    runs = _successful_checks()
    runs.append(
        {
            "id": 99,
            "name": "verify",
            "head_sha": "abc123",
            "status": "queued",
            "conclusion": None,
            "started_at": None,
        }
    )
    assert merge_eligible_prs.check_failures(runs, "abc123") == ["verify is queued/no conclusion"]


def test_pr_checks_must_succeed_for_merge_eligibility():
    runs = _successful_checks()
    pr_checks = next(run for run in runs if run["name"] == "pr-checks")
    pr_checks["conclusion"] = "failure"
    assert merge_eligible_prs.check_failures(runs, "abc123") == ["pr-checks is completed/failure"]


def test_a_head_checked_before_pr_checks_is_held_to_the_three_it_replaced():
    older = [run for run in _successful_checks() if run["name"] != "pr-checks"]
    assert merge_eligible_prs.check_failures(older, "abc123") == ["missing pr-checks check on current head"]
    trio = [dict(older[0], name=name, id=900 + i) for i, name in enumerate(("prose", "codes-format", "ruff"))]
    assert merge_eligible_prs.check_failures(older + trio, "abc123") == []
    assert merge_eligible_prs.check_failures(older + trio[:2], "abc123") == ["missing ruff check on current head"]


def _workflow_run(path, conclusion, started, status="completed"):
    return {
        "head_sha": "abc123",
        "path": path,
        "name": path,
        "status": status,
        "conclusion": conclusion,
        "run_started_at": started,
    }


def test_the_latest_run_of_every_workflow_must_pass():
    failures = merge_eligible_prs.workflow_failures
    passed = _workflow_run("proof-replay.yml", "success", "2")
    assert failures([passed, _workflow_run("reproduce.yml", "skipped", "1")], "abc123") == []
    # a job name two workflows share cannot hide one behind the other
    assert failures([_workflow_run("formal-replay.yml", "failure", "1"), passed], "abc123") == [
        "workflow formal-replay.yml is completed/failure"
    ]
    # a rerun supersedes the run before it, either way
    cancelled = _workflow_run("proof-replay.yml", "cancelled", "1")
    assert failures([cancelled, passed], "abc123") == []
    running = _workflow_run("proof-replay.yml", None, "3", status="in_progress")
    assert failures([passed, running], "abc123") == ["workflow proof-replay.yml is in_progress/no conclusion"]
    assert failures([cancelled], "another-sha") == []
    # a newer queued rerun has a null run_started_at; its ID must still win
    queued = _workflow_run("proof-replay.yml", None, None, status="queued")
    queued["id"] = 99
    assert failures([passed, queued], "abc123") == ["workflow proof-replay.yml is queued/no conclusion"]


def _workflow_run_on_base(path: str, base_sha: str, run_id: int, conclusion: str = "success"):
    run = _workflow_run(path, conclusion, "2")
    run["id"] = run_id
    run["pull_requests"] = [{"base": {"ref": "main", "sha": base_sha}}]
    return run


def test_stale_base_blocks_workflows_checked_against_an_older_base():
    stale = _workflow_run_on_base("verify.yml", "old-base", 10)
    assert merge_eligible_prs.stale_base_reason([stale], "abc123", "old-base") is None
    reason = merge_eligible_prs.stale_base_reason([stale], "abc123", "new-base")
    assert reason is not None
    assert "verify.yml" in reason and "base branch moved" in reason

    # A newer run of the same workflow on the current base supersedes the old one.
    fresh = _workflow_run_on_base("verify.yml", "new-base", 11)
    assert merge_eligible_prs.stale_base_reason([stale, fresh], "abc123", "new-base") is None
    # A different workflow still checked against the old base still blocks.
    other = _workflow_run_on_base("reproduce.yml", "old-base", 12)
    reason = merge_eligible_prs.stale_base_reason([stale, fresh, other], "abc123", "new-base")
    assert reason is not None and "reproduce.yml" in reason


def test_evaluate_pr_blocks_when_workflow_checks_are_stale(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [{"filename": "codes/10-2-3.json", "status": "modified"}],
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, _sha: _code_document(),
    )
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_workflow_runs",
        lambda _repo, _sha: [_workflow_run_on_base("verify.yml", "old-base", 10)],
    )
    monkeypatch.setattr(merge_eligible_prs, "_current_base_sha", lambda _repo, _base: "new-base")
    # The record the PR touches differs between the run's base and the current
    # base, so the old green run no longer covers the merge.
    monkeypatch.setattr(merge_eligible_prs, "_path_blob_at", lambda _repo, _path, ref: f"blob@{ref}")
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible
    assert any("base branch moved since workflow run(s) verify.yml" in reason for reason in result.reasons)


def test_stale_base_only_blocks_when_a_touched_path_moved(monkeypatch):
    stale = _workflow_run_on_base("verify.yml", "old-base", 10)
    # The base moved, but no path this PR touches differs between the run's base
    # and the current base, so the old green run still covers the merge.
    monkeypatch.setattr(merge_eligible_prs, "_path_blob_at", lambda _repo, _path, _ref: "same")
    assert (
        merge_eligible_prs.stale_base_reason(
            [stale], "abc123", "new-base", repo="example/repo", pr_paths=["codes/10-2-3.json"]
        )
        is None
    )
    # The touched record itself changed on the base: the run no longer covers it.
    monkeypatch.setattr(
        merge_eligible_prs,
        "_path_blob_at",
        lambda _repo, _path, ref: "before" if ref == "old-base" else "after",
    )
    reason = merge_eligible_prs.stale_base_reason(
        [stale], "abc123", "new-base", repo="example/repo", pr_paths=["codes/10-2-3.json"]
    )
    assert reason is not None and "verify.yml" in reason


def test_stale_base_without_touched_paths_still_fails_closed(monkeypatch):
    stale = _workflow_run_on_base("verify.yml", "old-base", 10)
    # No touched paths supplied: a caller that cannot say which paths the PR
    # covers is held to the strict base-equality rule rather than waved through.
    monkeypatch.setattr(merge_eligible_prs, "_path_blob_at", lambda _repo, _path, _ref: "same")
    assert merge_eligible_prs.stale_base_reason([stale], "abc123", "new-base", repo="example/repo") is not None


def test_stale_base_fails_closed_when_a_path_read_is_unknown(monkeypatch):
    stale = _workflow_run_on_base("verify.yml", "old-base", 10)
    monkeypatch.setattr(merge_eligible_prs, "_path_blob_at", lambda _repo, _path, _ref: merge_eligible_prs._UNKNOWN)
    reason = merge_eligible_prs.stale_base_reason(
        [stale], "abc123", "new-base", repo="example/repo", pr_paths=["codes/10-2-3.json"]
    )
    assert reason is not None and "verify.yml" in reason


def test_path_blob_at_separates_absent_from_unreadable(monkeypatch):
    monkeypatch.setattr(merge_eligible_prs, "_api_json", lambda _endpoint: {"sha": "blob1"})
    merge_eligible_prs._blob_cache().clear()
    assert merge_eligible_prs._path_blob_at("example/repo", "codes/10-2-3.json", "ref") == "blob1"

    def not_found(_endpoint):
        raise merge_eligible_prs.GitHubCLIError("gh api ... failed: gh: Not Found (HTTP 404)")

    monkeypatch.setattr(merge_eligible_prs, "_api_json", not_found)
    merge_eligible_prs._blob_cache().clear()
    assert merge_eligible_prs._path_blob_at("example/repo", "codes/10-2-3.json", "ref") is merge_eligible_prs._ABSENT

    def other_error(_endpoint):
        raise merge_eligible_prs.GitHubCLIError("gh api ... failed: gh: Server Error (HTTP 500)")

    monkeypatch.setattr(merge_eligible_prs, "_api_json", other_error)
    merge_eligible_prs._blob_cache().clear()
    assert merge_eligible_prs._path_blob_at("example/repo", "codes/10-2-3.json", "ref") is merge_eligible_prs._UNKNOWN


def test_merge_conflict_reason_blocks_only_a_known_conflict():
    pr = _pr()
    assert merge_eligible_prs.merge_conflict_reason(pr) is None
    pr["mergeable"] = True
    assert merge_eligible_prs.merge_conflict_reason(pr) is None
    # null means GitHub has not finished computing; it must not block.
    pr["mergeable"] = None
    assert merge_eligible_prs.merge_conflict_reason(pr) is None
    pr["mergeable"] = False
    reason = merge_eligible_prs.merge_conflict_reason(pr)
    assert reason is not None and "conflict" in reason


def test_evaluate_pr_blocks_a_pr_github_reports_as_conflicting(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [{"filename": "codes/10-2-3.json", "status": "added"}],
    )
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", lambda _repo, _path, _sha: _code_document())
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    pr = _pr()
    pr["mergeable"] = False
    result = merge_eligible_prs.evaluate_pr("example/repo", pr, "main")
    assert not result.eligible
    assert any("conflict" in reason for reason in result.reasons)


def test_pr_eligibility_requires_changed_code_metadata_and_required_checks(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [{"filename": "codes/10-2-3.json", "status": "modified"}],
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, _sha: _code_document(),
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_check_runs",
        lambda _repo, _sha: _successful_checks(),
    )
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert result.eligible
    assert result.reasons == []
    assert result.models == ["Claude Opus 5"]
    assert result.authors == ["@submitter"]
    assert result.pr_author == "submitter"


def test_required_label_is_enforced_when_requested(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [{"filename": "codes/10-2-3.json", "status": "modified"}],
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, _sha: _code_document(),
    )
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())

    unlabelled = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main", required_label="auto-merge")
    assert not unlabelled.eligible
    assert "missing required label 'auto-merge'" in unlabelled.reasons

    labelled_pr = {**_pr(), "labels": [{"name": "auto-merge"}]}
    labelled = merge_eligible_prs.evaluate_pr("example/repo", labelled_pr, "main", required_label="auto-merge")
    assert labelled.eligible and labelled.reasons == []


def test_pr_eligibility_fails_closed_for_missing_model_or_check(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [{"filename": "codes/10-2-3.json", "status": "modified"}],
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        _reader(_code_document(model=None), _code_document(model="Claude Opus 5")),
    )
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_check_runs",
        lambda _repo, _sha: _successful_checks()[:1],
    )
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible
    assert "codes/10-2-3.json: missing or empty provenance.model" in result.reasons
    assert "missing pr-checks check on current head" in result.reasons


def test_metadata_comment_is_only_posted_in_merge_mode(monkeypatch):
    result = merge_eligible_prs.Evaluation(
        17,
        "Add a code",
        "",
        "abc123",
        reasons=["codes/10-2-3.json: missing or empty provenance.model"],
        metadata_errors=[("codes/10-2-3.json", "missing or empty provenance.model")],
    )
    comments = []
    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: [_pr()])
    monkeypatch.setattr(merge_eligible_prs, "_refresh_pr", lambda _repo, _number: _pr())
    monkeypatch.setattr(merge_eligible_prs, "evaluate_pr", lambda _repo, _pr, _base, **_kwargs: result)
    monkeypatch.setattr(
        merge_eligible_prs,
        "post_metadata_comment",
        lambda _repo, _result: comments.append(_result.number) or True,
    )

    assert merge_eligible_prs.main(["--dry-run"]) == 0
    assert comments == []
    # --merge alone no longer posts comments; --comment opts in.
    assert merge_eligible_prs.main(["--merge"]) == 0
    assert comments == []
    assert merge_eligible_prs.main(["--merge", "--comment"]) == 0
    assert comments == [17]


def test_merge_command_is_squash_and_pinned_to_inspected_head(monkeypatch):
    calls = []
    monkeypatch.setattr(merge_eligible_prs, "_run_gh", lambda args: calls.append(args) or "")
    merge_eligible_prs.merge_pr("example/repo", 17, "abc123")
    assert calls == [
        [
            "pr",
            "merge",
            "17",
            "--repo",
            "example/repo",
            "--squash",
            "--match-head-commit",
            "abc123",
        ]
    ]


def _reader(head_doc, base_doc, head_sha="abc123", base="main"):
    """Build a _read_code_document stand-in that serves the PR head and the base branch."""

    def read(_repo, _path, ref):
        if ref == head_sha:
            return head_doc
        if ref == base and base_doc is not None:
            return base_doc
        raise merge_eligible_prs.GitHubCLIError(f"no {_path} at {ref}")

    return read


def test_a_contribution_inherits_a_missing_model_from_the_base_entry(monkeypatch):
    """Pass a circuit tier on an existing entry whose untouched provenance has no model.

    verify/check_authorship.py forbids the contributor from adding the field,
    so the gap is the entry author's and does not block the PR.
    """
    base_doc = _code_document(model=None)
    head_doc = {
        "provenance": dict(base_doc["provenance"]),
        "circuit": {"contributed_by": {"by": ["@submitter"], "date": "2026-11-06"}},
    }
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [
            {"filename": "codes/10-2-3.json", "status": "modified"},
            {"filename": "circuits/10-2-3/memory_x.stim", "status": "added"},
        ],
    )
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(head_doc, base_doc))
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())

    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")

    assert result.eligible and result.reasons == [] and result.metadata_errors == []
    assert result.inherited_gaps == [("codes/10-2-3.json", "missing or empty provenance.model")]
    assert result.models == ["(entry predates provenance.model)"] and result.authors == ["@submitter"]
    assert "inherited gap" in merge_eligible_prs._format_result(result, "DRY-RUN")
    assert merge_eligible_prs.metadata_comment_body(result) is None


def test_a_new_entry_or_a_changed_provenance_is_still_held_to_the_rule(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [{"filename": "codes/10-2-3.json", "status": "added"}],
    )
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    # no base entry: the PR adds the code, so it declares the model
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(_code_document(model=None), None))
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible
    assert result.metadata_errors == [("codes/10-2-3.json", "missing or empty provenance.model")]
    # a base entry with a model that the PR blanked: the PR introduced the gap
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        _reader(_code_document(model=""), _code_document(model="Claude Opus 5")),
    )
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible and result.metadata_errors
    # a base entry without a model whose provenance the PR also edited beyond notes: not inherited
    head = _code_document(model=None)
    head["provenance"]["construction"] = "rewritten"
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(head, _code_document(model=None)))
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible and result.metadata_errors
    # rewritten notes are an edit too; only an appended sentence is the shape the bindings admit
    head = _code_document(model=None)
    head["provenance"]["notes"] = "rewritten."
    base = _code_document(model=None)
    base["provenance"]["notes"] = "original."
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(head, base))
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible and result.metadata_errors


def test_is_first_layout_addition_accepts_only_a_first_locality_block(monkeypatch):
    base = {
        "name": "code",
        "schema_version": "1",
        "provenance": {"model": "Claude Opus 5", "authors": ["@submitter"], "notes": "base."},
    }
    head = {
        **base,
        "locality": {"rank": 1},
        "provenance": {
            **base["provenance"],
            "notes": "base. An appended contribution note.",
        },
    }
    docs = {"main": base, "abc123": head}
    merge_eligible_prs._code_doc_cache().clear()
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, ref: docs[ref],
    )
    assert merge_eligible_prs.is_first_layout_addition("example/repo", "codes/10-2-3.json", "abc123", "main")

    different = {**head, "distance": 4}
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, ref: different if ref == "abc123" else base,
    )
    merge_eligible_prs._code_doc_cache().clear()
    assert not merge_eligible_prs.is_first_layout_addition("example/repo", "codes/10-2-3.json", "abc123", "main")

    already = {
        "name": "code",
        "schema_version": "1",
        "provenance": {"model": "Claude Opus 5", "authors": ["@submitter"]},
        "locality": {"rank": 1},
    }
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, ref: head if ref == "abc123" else already,
    )
    merge_eligible_prs._code_doc_cache().clear()
    assert not merge_eligible_prs.is_first_layout_addition("example/repo", "codes/10-2-3.json", "abc123", "main")


def test_a_bulk_layout_sweep_is_one_merge_unit(monkeypatch):
    base = {
        "name": "code",
        "schema_version": "1",
        "provenance": {"model": "Claude Opus 5", "authors": ["@submitter"]},
    }
    head = {**base, "locality": {"rank": 1}}

    def read(_repo, _path, ref):
        return head if ref == "abc123" else base

    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [
            {"filename": "codes/10-2-3.json", "status": "modified"},
            {"filename": "codes/20-4-5.json", "status": "modified"},
        ],
    )
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", read)
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    merge_eligible_prs._code_doc_cache().clear()
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert result.eligible and result.reasons == []

    # a sweep that changes another field is still a multi-record batch
    bad_head = {**head, "distance": 4}

    def bad_read(_repo, _path, ref):
        return bad_head if ref == "abc123" else base

    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", bad_read)
    merge_eligible_prs._code_doc_cache().clear()
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible
    assert any("2 code records in one PR" in reason for reason in result.reasons)


def test_a_replacement_circuit_that_lowers_a_side_is_blocked(monkeypatch):
    """#5911 and #5934 (2026-11-17): an author replaced their entry's circuit with a worse one."""

    def doc(x, z):
        d = _code_document()
        d["circuit"] = {"d_circ": {"X": {"value": x}, "Z": {"value": z}}, "rounds": 7}
        return d

    files = [
        {"filename": "codes/64-21-7.json", "status": "modified"},
        {"filename": "circuits/64-21-7/memory_x.stim", "status": "modified"},
    ]
    monkeypatch.setattr(merge_eligible_prs, "list_pr_files", lambda _repo, _number: files)
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(doc(4, 4), doc(5, 6)))
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible
    assert result.reasons == [
        "codes/64-21-7.json: the replacement circuit lowers d_circ "
        "(X 5 -> 4, Z 6 -> 4); the committed circuit is better"
    ]
    # a replacement that raises a side and keeps the other is what the tier is for
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(doc(5, 5), doc(5, 4)))
    assert merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main").eligible
    # a lowered reading on the unchanged circuit is a refutation, not a replacement
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [{"filename": "codes/64-21-7.json", "status": "modified"}],
    )
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(doc(4, 4), doc(5, 6)))
    assert merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main").eligible
    # a new entry with a circuit has nothing to regress from
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [
            {"filename": "codes/64-21-7.json", "status": "added"},
            {"filename": "circuits/64-21-7/memory_x.stim", "status": "added"},
        ],
    )
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(doc(4, 4), None))
    assert merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main").eligible


def test_circuit_regression_fails_closed_on_missing_side_and_follows_rename(monkeypatch):
    def doc(x, z):
        d = _code_document()
        sides = {}
        if x is not None:
            sides["X"] = {"value": x}
        if z is not None:
            sides["Z"] = {"value": z}
        d["circuit"] = {"d_circ": sides, "rounds": 7}
        return d

    files = [
        {
            "filename": "codes/10-2-2.json",
            "previous_filename": "codes/10-2-3.json",
            "status": "renamed",
        },
        {"filename": "circuits/10-2-2/memory_x.stim", "status": "modified"},
    ]
    head = doc(4, None)
    base = doc(5, 6)

    def read(_repo, path, ref):
        if ref == "abc123" and path == "codes/10-2-2.json":
            return head
        if ref == "main" and path == "codes/10-2-3.json":
            return base
        raise merge_eligible_prs.GitHubCLIError(f"no {path} at {ref}")

    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", read)
    merge_eligible_prs._code_doc_cache().clear()
    reason = merge_eligible_prs.circuit_regression("example/repo", "codes/10-2-2.json", head, files, "main")
    assert reason is not None
    assert "X 5 -> 4" in reason and "Z 6 -> missing" in reason


def test_a_distance_revision_that_renames_the_entry_inherits_the_gap(monkeypatch):
    """A distance revision inherits the gap the PR replaced.

    The record files under its new slug (CONTRIBUTING.md, "Correcting a
    distance already on the board"), so the base entry is read under the
    name the PR replaced rather than taken for a new entry.
    """
    base = _code_document(model=None)
    head = _code_document(model=None)
    head["provenance"]["notes"] = " Distance revision 2026-11-10: Z side 80 -> 75 (witness by @reviser)."
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [
            {"filename": "codes/10-2-2.json", "previous_filename": "codes/10-2-3.json", "status": "renamed"},
            {"filename": "notes/10-2-2.md", "previous_filename": "notes/10-2-3.md", "status": "renamed"},
        ],
    )

    def read(_repo, path, ref):
        if ref == "abc123" and path == "codes/10-2-2.json":
            return head
        if ref == "main" and path == "codes/10-2-3.json":
            return base
        raise merge_eligible_prs.GitHubCLIError(f"no {path} at {ref}")

    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", read)
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert result.eligible and result.metadata_errors == []
    assert result.inherited_gaps == [("codes/10-2-2.json", "missing or empty provenance.model")]
    assert merge_eligible_prs.metadata_comment_body(result) is None


def test_a_refutation_that_appends_its_credit_to_notes_still_inherits_the_gap(monkeypatch):
    """A circuit refutation appends a sentence to provenance.notes (its only admitted provenance change)."""
    base = _code_document(model=None)
    base["provenance"]["notes"] = "Built from the paper."
    head = _code_document(model=None)
    head["provenance"]["notes"] = "Built from the paper. Circuit fault distance corrected by @submitter."
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [{"filename": "codes/10-2-3.json", "status": "modified"}],
    )
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(head, base))
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert result.eligible and result.metadata_errors == []
    assert result.inherited_gaps == [("codes/10-2-3.json", "missing or empty provenance.model")]


def test_open_prs_are_requested_oldest_first(monkeypatch):
    """GitHub defaults this list to newest first, so the queue order has to be asked for."""
    endpoints = []
    monkeypatch.setattr(merge_eligible_prs, "_api_json", lambda endpoint: endpoints.append(endpoint) or [])

    assert merge_eligible_prs.list_open_prs("example/repo", "main") == []
    assert len(endpoints) == 1
    query = parse_qs(urlparse(endpoints[0]).query)
    assert query["state"] == ["open"]
    assert query["base"] == ["main"]
    assert query["sort"] == ["created"]
    assert query["direction"] == ["asc"]


def test_merges_run_in_the_order_the_queue_was_fetched(monkeypatch):
    """The longest-waiting PR is merged first: main must not re-sort what the list returned."""
    older = {**_pr(), "number": 10, "title": "Opened first"}
    newer = {**_pr(), "number": 20, "title": "Opened second", "head": {"sha": "def456"}}
    open_prs = [older, newer]
    by_number = {pr["number"]: pr for pr in open_prs}
    merged: list[int] = []
    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: open_prs)
    monkeypatch.setattr(
        merge_eligible_prs,
        "evaluate_pr",
        lambda _repo, pr, _base, **_kwargs: merge_eligible_prs.Evaluation(
            number=pr["number"],
            title=pr["title"],
            url="",
            head_sha=pr["head"]["sha"],
            eligible=True,
        ),
    )
    monkeypatch.setattr(merge_eligible_prs, "_refresh_pr", lambda _repo, number: by_number[number])
    monkeypatch.setattr(merge_eligible_prs, "merge_pr", lambda _repo, number, _sha: merged.append(number))

    assert merge_eligible_prs.main(["--merge"]) == 0
    assert merged == [10, 20]


def test_merge_cap_limits_how_many_prs_one_run_merges(monkeypatch):
    older = {**_pr(), "number": 10, "title": "Opened first"}
    newer = {**_pr(), "number": 20, "title": "Opened second", "head": {"sha": "def456"}}
    by_number = {pr["number"]: pr for pr in (older, newer)}
    merged: list[int] = []
    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: [older, newer])
    monkeypatch.setattr(
        merge_eligible_prs,
        "evaluate_pr",
        lambda _repo, pr, _base, **_kwargs: merge_eligible_prs.Evaluation(
            number=pr["number"],
            title=pr["title"],
            url="",
            head_sha=pr["head"]["sha"],
            eligible=True,
        ),
    )
    monkeypatch.setattr(merge_eligible_prs, "_refresh_pr", lambda _repo, number: by_number[number])
    monkeypatch.setattr(merge_eligible_prs, "merge_pr", lambda _repo, number, _sha: merged.append(number))

    assert merge_eligible_prs.main(["--merge", "--max-merges", "1"]) == 0
    assert merged == [10]


def test_metadata_comment_escapes_untrusted_backticks():
    result = merge_eligible_prs.Evaluation(
        17,
        "Add a code",
        "",
        "abc123",
        metadata_errors=[("codes/`odd`.json", "provenance.model `bad` names no version")],
    )
    body = merge_eligible_prs.metadata_comment_body(result)
    assert body is not None
    assert "codes/'odd'.json" in body
    assert "provenance.model 'bad' names no version" in body


def _review(login, state, *, commit_id=None, association=None):
    review = {"user": {"login": login}, "state": state}
    if commit_id is not None:
        review["commit_id"] = commit_id
    if association is not None:
        review["author_association"] = association
    return review


def test_changes_requested_blocks_until_the_reviewer_clears_it():
    assert merge_eligible_prs.changes_requested_reason([]) is None
    assert merge_eligible_prs.changes_requested_reason([_review("a", "APPROVED")]) is None
    assert (
        merge_eligible_prs.changes_requested_reason([_review("maint", "CHANGES_REQUESTED")])
        == "changes requested by @maint and not yet cleared"
    )
    # approval after a change request clears it
    assert (
        merge_eligible_prs.changes_requested_reason(
            [_review("maint", "CHANGES_REQUESTED"), _review("maint", "APPROVED")]
        )
        is None
    )
    # dismissal clears it too
    assert (
        merge_eligible_prs.changes_requested_reason(
            [_review("maint", "CHANGES_REQUESTED"), _review("maint", "DISMISSED")]
        )
        is None
    )
    # a later comment does not clear a change request
    assert merge_eligible_prs.changes_requested_reason(
        [_review("maint", "CHANGES_REQUESTED"), _review("maint", "COMMENTED")]
    )
    # one reviewer's clearance does not clear another's request
    assert (
        merge_eligible_prs.changes_requested_reason([_review("a", "CHANGES_REQUESTED"), _review("b", "APPROVED")])
        == "changes requested by @a and not yet cleared"
    )


def test_pr_with_changes_requested_is_not_eligible_even_with_green_checks(monkeypatch):
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [{"filename": "codes/10-2-3.json", "status": "modified"}],
    )
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(_code_document(), _code_document()))
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_reviews",
        lambda _repo, _number: [_review("MathysRennela", "CHANGES_REQUESTED")],
    )
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible
    assert "changes requested by @MathysRennela and not yet cleared" in result.reasons


def test_a_failed_review_read_blocks_the_merge(monkeypatch):
    def _fail(_repo, _number):
        raise merge_eligible_prs.GitHubCLIError("rate limited")

    monkeypatch.setattr(
        merge_eligible_prs,
        "list_pr_files",
        lambda _repo, _number: [{"filename": "codes/10-2-3.json", "status": "modified"}],
    )
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", _reader(_code_document(), _code_document()))
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    monkeypatch.setattr(merge_eligible_prs, "list_reviews", _fail)
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main")
    assert not result.eligible
    assert any("could not verify PR" in reason for reason in result.reasons)


def test_json_out_writes_machine_readable_audit_report(monkeypatch, tmp_path):
    result = merge_eligible_prs.Evaluation(
        17,
        "Add a code",
        "https://github.com/example/repo/pull/17",
        "abc123",
        eligible=True,
    )
    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: [_pr()])
    monkeypatch.setattr(merge_eligible_prs, "evaluate_pr", lambda _repo, _pr, _base, **_kwargs: result)
    report_path = tmp_path / "merge-report.json"

    assert merge_eligible_prs.main(["--dry-run", "--json-out", str(report_path)]) == 0
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert payload["repo"] == "unitaryfoundation/qldpc-challenge"
    assert payload["mode"] == "report"
    assert payload["overall_error"] is False
    assert payload["evaluations"][0]["number"] == 17
    assert payload["evaluations"][0]["eligible"] is True
    assert payload["safe_only"] is True
    assert payload["events"][0]["action"] == "REPORT"


def test_trusted_approvers_requires_a_trusted_reviewer_on_the_current_head():
    approved = _review("maint", "APPROVED", commit_id="abc123", association="MEMBER")
    driveby = _review("driveby", "APPROVED", commit_id="abc123", association="NONE")
    stale = _review("stale", "APPROVED", commit_id="old-sha", association="OWNER")
    assert merge_eligible_prs.trusted_approvers([approved, driveby, stale], "abc123") == ["maint"]
    assert merge_eligible_prs.trusted_approvers([driveby], "abc123") == []
    assert merge_eligible_prs.trusted_approvers([stale], "abc123") == []
    assert merge_eligible_prs.trusted_approvers([approved, _review("maint", "DISMISSED")], "abc123") == []
    assert merge_eligible_prs.trusted_approvers([approved, _review("maint", "CHANGES_REQUESTED")], "abc123") == []


def test_strict_new_code_class_accepts_only_one_new_entry_and_its_artifacts():
    strict_files = [
        {"filename": "codes/10-2-3.json", "status": "added"},
        {"filename": "notes/10-2-3.md", "status": "added"},
        {"filename": "circuits/10-2-3/memory_x.stim", "status": "added"},
        {"filename": "repro/10-2-3.json", "status": "added"},
        {"filename": "certs/10-2-3.json", "status": "added"},
    ]
    assert merge_eligible_prs.strict_new_code_reason(strict_files) is None
    assert "existing code record" in merge_eligible_prs.strict_new_code_reason(
        [{"filename": "codes/10-2-3.json", "status": "modified"}]
    )
    assert "exactly one" in merge_eligible_prs.strict_new_code_reason(
        [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "codes/20-4-5.json", "status": "added"},
        ]
    )
    assert "renames" in merge_eligible_prs.strict_new_code_reason(
        [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "notes/20-4-5.md", "previous_filename": "notes/old.md", "status": "renamed"},
        ]
    )
    assert "outside the new entry" in merge_eligible_prs.strict_new_code_reason(
        [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "fieldnotes/2026-12-18-note.md", "status": "added"},
        ]
    )
    assert "outside the new entry" in merge_eligible_prs.strict_new_code_reason(
        [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "certs/20-4-5.json", "status": "added"},
        ]
    )


def _safe_only_evaluate(monkeypatch, files, reviews=()):
    monkeypatch.setattr(merge_eligible_prs, "list_pr_files", lambda _repo, _number: files)
    monkeypatch.setattr(
        merge_eligible_prs,
        "_read_code_document",
        lambda _repo, _path, _sha: _code_document(),
    )
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    monkeypatch.setattr(merge_eligible_prs, "list_reviews", lambda _repo, _number: list(reviews))
    return merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main", safe_only=True)


def test_safe_only_blocks_an_unapproved_existing_entry_change(monkeypatch):
    files = [{"filename": "codes/10-2-3.json", "status": "modified"}]
    blocked = _safe_only_evaluate(monkeypatch, files)
    assert not blocked.eligible
    assert any(
        "safe-only: needs an APPROVED review from a trusted maintainer on the current head" in reason
        for reason in blocked.reasons
    )

    approved = _safe_only_evaluate(
        monkeypatch,
        files,
        reviews=[_review("maint", "APPROVED", commit_id="abc123", association="MEMBER")],
    )
    assert approved.eligible and approved.approvers == ["maint"]

    untrusted = _safe_only_evaluate(
        monkeypatch,
        files,
        reviews=[_review("driveby", "APPROVED", commit_id="abc123", association="NONE")],
    )
    assert not untrusted.eligible


def test_safe_only_allows_a_strict_new_code_without_a_review(monkeypatch):
    result = _safe_only_evaluate(
        monkeypatch,
        [
            {"filename": "codes/10-2-3.json", "status": "added"},
            {"filename": "notes/10-2-3.md", "status": "added"},
        ],
    )
    assert result.eligible and result.strict_new_code is True and result.approvers == []


def test_safe_only_is_the_cli_default_and_no_safe_only_opts_out(monkeypatch):
    seen = []

    def fake_evaluate(_repo, _pr, _base, **kwargs):
        seen.append(kwargs)
        return merge_eligible_prs.Evaluation(
            17,
            "Add a code",
            "",
            "abc123",
            eligible=True,
        )

    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: [_pr()])
    monkeypatch.setattr(merge_eligible_prs, "evaluate_pr", fake_evaluate)

    assert merge_eligible_prs.main(["--dry-run"]) == 0
    assert seen[-1]["safe_only"] is True
    assert merge_eligible_prs.main(["--dry-run", "--no-safe-only"]) == 0
    assert seen[-1]["safe_only"] is False


# --- the board as it is at the merge, and holds (issue #16844) ---------------

FRONTIER_REASON = merge_eligible_prs.frontier_reason
STACKING_REASON = merge_eligible_prs.stacking_reason


def _entry(n, k, d, weight=4, **extra):
    """Return a document at (n, k, d) whose heaviest check has the given weight. Only what the rule reads is real."""
    return {
        **_code_document(),
        "code_type": "CSS",
        "n": n,
        "k": k,
        "checks": {"X": [list(range(weight))], "Z": [list(range(weight))]},
        "distance": {"d": d},
        **extra,
    }


def _git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """Return a way to publish entries to a base repository, and the Board that reads it."""
    root, clone = tmp_path / "remote", tmp_path / "clone"
    (root / "codes").mkdir(parents=True)
    for path in (root, clone):
        _git(tmp_path, "init", "-q", "-b", "main", str(path))
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    monkeypatch.setattr(merge_eligible_prs, "_ROOT", str(clone))
    monkeypatch.setattr(merge_eligible_prs, "frontier_reason", FRONTIER_REASON)
    monkeypatch.setattr(merge_eligible_prs, "stacking_reason", STACKING_REASON)
    board = merge_eligible_prs.Board("example/repo", "main")
    board.url = str(root)

    def publish(slug, doc, days_ago=0):
        (root / "codes" / f"{slug}.json").write_text(json.dumps(doc))
        _git(root, "add", "-A")
        stamp = f"@{int(time.time()) - days_ago * 86400} +0000"
        env = {**os.environ, "GIT_COMMITTER_DATE": stamp, "GIT_AUTHOR_DATE": stamp}
        subprocess.run(["git", "commit", "-q", "-m", slug], cwd=root, check=True, capture_output=True, env=env)

    return publish, board


def _open_pr(monkeypatch, documents, status="added", **file_extra):
    """Give the PR under test these code records and green checks."""
    files = [{"filename": path, "status": status, **file_extra} for path in documents]
    monkeypatch.setattr(merge_eligible_prs, "list_pr_files", lambda _repo, _number: files)
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", lambda _repo, path, _sha: documents[path])
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())


def test_a_green_pr_is_blocked_once_the_board_dominates_it(monkeypatch, remote):
    """PR 16751: green checks, no touched path moved, and [[20,6,3]] on the base."""
    publish, board = remote
    publish("28-6-2", _entry(28, 6, 2, 5))
    _open_pr(monkeypatch, {"codes/22-6-3.json": _entry(22, 6, 3, 5)})
    assert merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main", board=board).eligible

    publish("20-6-3", _entry(20, 6, 3, 5))
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main", board=board)
    assert not result.eligible
    assert result.reasons == [
        "does not advance the board as it is now: codes/22-6-3.json is dominated by [[20,6,3]] w=5 20-6-3.json"
    ]


def test_a_tie_is_blocked_and_the_maintainers_label_lets_it_through(monkeypatch, remote):
    publish, board = remote
    publish("20-6-3", _entry(20, 6, 3))
    _open_pr(monkeypatch, {"codes/20-6-3-b.json": _entry(20, 6, 3)})
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main", board=board)
    assert len(result.reasons) == 1 and "ties with [[20,6,3]]" in result.reasons[0]
    labelled = {**_pr(), "labels": [{"name": "non-frontier-record"}]}
    assert merge_eligible_prs.evaluate_pr("example/repo", labelled, "main", board=board).eligible


def test_an_edit_of_an_entry_already_on_the_board_is_not_a_new_code(monkeypatch, remote):
    """A layout or a lower claim on a dominated entry stays mergeable."""
    publish, board = remote
    publish("20-6-3", _entry(20, 6, 3))
    publish("22-6-3", _entry(22, 6, 3))
    _open_pr(monkeypatch, {"codes/22-6-3.json": _entry(22, 6, 2)}, status="modified")
    assert merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main", board=board).eligible


def test_a_distance_revision_that_renames_its_entry_is_not_a_new_code(monkeypatch, remote):
    publish, board = remote
    publish("20-6-3", _entry(20, 6, 3))
    publish("22-6-3", _entry(22, 6, 3))
    monkeypatch.setattr(merge_eligible_prs.check_frontier.prs_api, "identities", lambda _doc: ({"same"}, set()))
    _open_pr(
        monkeypatch,
        {"codes/22-6-2.json": _entry(22, 6, 2)},
        status="renamed",
        previous_filename="codes/22-6-3.json",
    )
    assert merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main", board=board).eligible


def test_an_entry_merged_by_this_run_counts_before_the_remote_shows_it(remote):
    publish, board = remote
    publish("28-6-2", _entry(28, 6, 2))
    new = {"codes/22-6-3.json": _entry(22, 6, 3)}
    assert merge_eligible_prs.frontier_reason(board, new, []) is None
    board.note_merged({"codes/20-6-3.json": _entry(20, 6, 3)})
    assert "20-6-3.json" in merge_eligible_prs.frontier_reason(board, new, [])


def test_two_stacked_claims_do_not_both_get_through(monkeypatch, remote):
    """Both green on a base with an old [[20,6,3]]; once the first merges, the second is stacked on it."""
    publish, board = remote
    monkeypatch.setattr(merge_eligible_prs.check_frontier, "STACK_MIN_D", 3)
    publish("20-6-3", _entry(20, 6, 3), days_ago=10)
    first, second = {"codes/20-6-5.json": _entry(20, 6, 5)}, {"codes/20-6-7.json": _entry(20, 6, 7)}
    assert merge_eligible_prs.stacking_reason(board, first, []) is None
    assert merge_eligible_prs.stacking_reason(board, second, []) is None
    board.note_merged(first)
    reason = merge_eligible_prs.stacking_reason(board, second, [])
    assert reason.startswith("stacks on a claim too new to have been checked: codes/20-6-7.json")
    assert "[[20,6,5]] w=4 20-6-5.json has stood at its distance and checks only since" in reason
    _open_pr(monkeypatch, second)
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main", board=board)
    assert not result.eligible and result.reasons == [reason]
    labelled = {**_pr(), "labels": [{"name": merge_eligible_prs.check_frontier.STACK_LABEL}]}
    assert merge_eligible_prs.evaluate_pr("example/repo", labelled, "main", board=board).eligible


def test_a_stacked_claim_is_released_once_what_it_beats_is_old_enough(monkeypatch, remote):
    publish, board = remote
    monkeypatch.setattr(merge_eligible_prs.check_frontier, "STACK_MIN_D", 3)
    publish("20-6-5", _entry(20, 6, 5), days_ago=2)
    new = {"codes/20-6-7.json": _entry(20, 6, 7)}
    assert "20-6-5.json" in merge_eligible_prs.stacking_reason(board, new, [])
    publish("20-6-4", _entry(20, 6, 4, weight=3))  # lighter checks, just now: it holds the claim as well
    assert "20-6-4.json" in merge_eligible_prs.stacking_reason(board, new, [])
    monkeypatch.setattr(merge_eligible_prs.check_frontier, "STACK_HOURS", 24)
    reason = merge_eligible_prs.stacking_reason(board, new, [])
    assert "20-6-4.json" in reason and "20-6-5.json" not in reason
    assert merge_eligible_prs.stacking_reason(board, {"codes/20-6-7.json": _entry(20, 6, 7, weight=2)}, []) is None


def test_the_merge_loop_tells_the_board_what_it_merged(monkeypatch):
    documents = {"codes/20-6-3.json": _entry(20, 6, 3)}
    noted: list[Any] = []
    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: [_pr()])
    monkeypatch.setattr(merge_eligible_prs, "_refresh_pr", lambda _repo, _number: _pr())
    monkeypatch.setattr(merge_eligible_prs, "merge_pr", lambda _repo, _number, _sha: None)
    monkeypatch.setattr(merge_eligible_prs.Board, "note_merged", lambda _self, docs: noted.append(docs))
    monkeypatch.setattr(
        merge_eligible_prs,
        "evaluate_pr",
        lambda _repo, _pr, _base, **_kwargs: merge_eligible_prs.Evaluation(
            17, "Add a code", "", "abc123", eligible=True, new_documents=documents
        ),
    )
    assert merge_eligible_prs.main(["--merge"]) == 0
    assert noted == [documents]


def test_a_board_that_cannot_be_read_blocks_the_merge(monkeypatch, remote):
    _publish, board = remote  # nothing published: the branch does not exist
    _open_pr(monkeypatch, {"codes/22-6-3.json": _entry(22, 6, 3)})
    result = merge_eligible_prs.evaluate_pr("example/repo", _pr(), "main", board=board)
    assert not result.eligible and "could not verify PR: git ls-remote failed" in result.reasons[0]


HEAD = "0123456789abcdef0123456789abcdef01234567"


def _comment(login, sha):
    return {
        "user": {"login": login},
        "author_association": "CONTRIBUTOR",
        "body": f"Held until then.\n<!-- sanity-check:head={sha} -->",
    }


@pytest.mark.parametrize(
    "login, sha, held",
    [
        ("maintainer", HEAD, True),
        ("maintainer", "f" * 40, False),  # an earlier head: the push lifted the hold
        ("passer-by", HEAD, False),
    ],
)
def test_a_hold_counts_on_the_current_head_from_an_account_with_write_access(monkeypatch, login, sha, held):
    monkeypatch.setattr(merge_eligible_prs, "_permission", lambda _repo, who: {"maintainer": "admin"}.get(who, "read"))
    reason = merge_eligible_prs.hold_reason("example/repo", [_comment(login, sha)], HEAD)
    assert reason == ("held on this head by a sanity-check comment from @maintainer" if held else None)


def test_a_held_pr_is_not_eligible_and_an_unreadable_thread_blocks_it(monkeypatch):
    pr = {**_pr(), "head": {"sha": HEAD}}
    _open_pr(monkeypatch, {"codes/22-6-3.json": _entry(22, 6, 3)})
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks(HEAD))
    monkeypatch.setattr(merge_eligible_prs, "_permission", lambda _repo, _login: "admin")
    assert merge_eligible_prs.evaluate_pr("example/repo", pr, "main").eligible
    monkeypatch.setattr(merge_eligible_prs, "list_comments", lambda _repo, _number: [_comment("maintainer", HEAD)])
    result = merge_eligible_prs.evaluate_pr("example/repo", pr, "main")
    assert result.reasons == ["held on this head by a sanity-check comment from @maintainer"]

    def unreadable(_repo, _number):
        raise merge_eligible_prs.GitHubCLIError("rate limited")

    monkeypatch.setattr(merge_eligible_prs, "list_comments", unreadable)
    result = merge_eligible_prs.evaluate_pr("example/repo", pr, "main")
    assert result.reasons == ["could not verify PR: rate limited"]


def test_the_recheck_reuses_the_sweep_read_of_a_head_pinned_file_list(monkeypatch):
    """A merge re-evaluates its PR, but the head-pinned file list is read once."""
    reads = []
    files = [{"filename": "codes/20-6-3.json", "status": "added"}]
    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: [_pr()])
    monkeypatch.setattr(merge_eligible_prs, "list_pr_files", lambda _repo, _number: reads.append(1) or files)
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", lambda _repo, _path, _sha: _entry(20, 6, 3))
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    monkeypatch.setattr(merge_eligible_prs, "_refresh_pr", lambda _repo, _number: _pr())
    monkeypatch.setattr(merge_eligible_prs, "merge_pr", lambda _repo, _number, _sha: None)

    assert merge_eligible_prs.main(["--merge"]) == 0
    assert reads == [1]


def test_the_base_tip_is_read_again_after_every_merge(monkeypatch):
    """The re-check compares against the base as it is then, not the sweep's read.

    One worker makes the sweep's shared read deterministic: the sweep reads the
    tip once, and then each pre-merge re-check reads it again because the merge
    before it moved the base.
    """
    older = {**_pr(), "number": 10, "title": "Opened first"}
    newer = {**_pr(), "number": 20, "title": "Opened second"}
    by_number = {10: older, 20: newer}
    documents = {"codes/20-6-3.json": _entry(20, 6, 3), "codes/22-6-3.json": _entry(22, 6, 3)}
    files = {
        10: [{"filename": "codes/20-6-3.json", "status": "added"}],
        20: [{"filename": "codes/22-6-3.json", "status": "added"}],
    }
    base_reads = []
    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: [older, newer])
    monkeypatch.setattr(merge_eligible_prs, "list_pr_files", lambda _repo, number: files[number])
    monkeypatch.setattr(merge_eligible_prs, "_read_code_document", lambda _repo, path, _sha: documents[path])
    monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: _successful_checks())
    monkeypatch.setattr(
        merge_eligible_prs,
        "list_workflow_runs",
        lambda _repo, _sha: [_workflow_run("proof-replay.yml", "success", "1")],
    )
    monkeypatch.setattr(
        merge_eligible_prs, "_current_base_sha_uncached", lambda _repo, _base: base_reads.append(1) or "a" * 40
    )
    monkeypatch.setattr(merge_eligible_prs, "_refresh_pr", lambda _repo, number: by_number[number])
    monkeypatch.setattr(merge_eligible_prs, "merge_pr", lambda _repo, _number, _sha: None)

    assert merge_eligible_prs.main(["--merge", "--workers", "1"]) == 0
    assert len(base_reads) == 3


def test_workers_must_be_at_least_one():
    with pytest.raises(SystemExit):
        merge_eligible_prs.main(["--dry-run", "--workers", "0"])


def _dominated_run(monkeypatch, remote, documents, *flags, pr=None, fresh=None, **files):
    """Run the closing pass on one open PR; return (exit status, the gh commands it issued)."""
    _publish, board = remote
    _open_pr(monkeypatch, documents, **files)
    pr = pr or _pr()
    ran: list[list[str]] = []
    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: [pr])
    monkeypatch.setattr(merge_eligible_prs, "_refresh_pr", lambda _repo, _number: fresh or {**pr, "state": "open"})
    monkeypatch.setattr(merge_eligible_prs, "_run_gh", lambda args, retries=0: ran.append(args) or "")
    monkeypatch.setattr(merge_eligible_prs, "Board", lambda _repo, _base: board)
    return merge_eligible_prs.main(list(flags)), ran


def test_a_dominated_pr_is_listed_and_closed_only_when_asked(monkeypatch, remote, capsys):
    remote[0]("20-6-3", _entry(20, 6, 3))
    new = {"codes/22-6-3.json": _entry(22, 6, 3)}
    assert _dominated_run(monkeypatch, remote, new, "--list-dominated") == (0, [])
    assert "DOMINATED  #17" in capsys.readouterr().out
    status, ran = _dominated_run(monkeypatch, remote, new, "--close-dominated")
    assert status == 0 and [args[:3] for args in ran] == [["pr", "close", "17"]]
    comment = ran[0][ran[0].index("--comment") + 1]
    assert (
        "20-6-3.json" in comment
        and "qldpc-closed-dominated:head=abc123:d=3 -->" in comment
        and "refuted" not in comment
    )


def test_what_the_board_does_not_strictly_beat_is_left_open(monkeypatch, remote):
    remote[0]("20-6-3", _entry(20, 6, 3))

    def closes(documents, **kw):
        return _dominated_run(monkeypatch, remote, documents, "--close-dominated", **kw)[1]

    beaten = {"codes/22-6-3.json": _entry(22, 6, 3)}
    assert closes(beaten)
    assert not closes({"codes/20-6-3-b.json": _entry(20, 6, 3)}), "a tie"
    assert not closes({"codes/22-6-4.json": _entry(22, 6, 4)}), "a frontier point"
    assert not closes({**beaten, "codes/24-6-3.json": _entry(24, 6, 3)}), "two codes"
    assert not closes(beaten, status="modified"), "an edit of an entry"
    assert not closes(beaten, status="renamed", previous_filename="codes/22-6-5.json"), "a correction"
    assert not closes(beaten, pr={**_pr(), "labels": [{"name": "non-frontier-record"}]}), "a maintainer's decision"
    assert not closes(beaten, pr={**_pr(), "draft": True}), "a draft"
    assert not closes(beaten, pr={**_pr(), "base": {"ref": "other"}}), "another base"


def test_a_pr_that_moved_since_the_sweep_is_not_closed(monkeypatch, remote):
    remote[0]("20-6-3", _entry(20, 6, 3))
    new = {"codes/22-6-3.json": _entry(22, 6, 3)}
    pushed = {**_pr(), "state": "open", "head": {"sha": "def456"}}
    assert _dominated_run(monkeypatch, remote, new, "--close-dominated", fresh=pushed) == (0, [])
    assert _dominated_run(monkeypatch, remote, new, "--close-dominated", fresh={**_pr(), "state": "closed"}) == (0, [])


def test_an_unreadable_board_closes_nothing(monkeypatch, remote):
    new = {"codes/22-6-3.json": _entry(22, 6, 3)}
    status, ran = _dominated_run(monkeypatch, remote, new, "--close-dominated")
    assert status == 2 and not ran


def test_closing_stops_at_the_cap(monkeypatch, remote):
    remote[0]("20-6-3", _entry(20, 6, 3))
    new = {"codes/22-6-3.json": _entry(22, 6, 3)}
    _dominated_run(monkeypatch, remote, new, "--list-dominated")
    prs = [{**_pr(), "number": n} for n in (17, 18, 19)]
    ran: list[list[str]] = []
    monkeypatch.setattr(merge_eligible_prs, "list_open_prs", lambda _repo, _base: prs)
    monkeypatch.setattr(
        merge_eligible_prs, "_refresh_pr", lambda _repo, number: {**_pr(), "number": number, "state": "open"}
    )
    monkeypatch.setattr(merge_eligible_prs, "_run_gh", lambda args, retries=0: ran.append(args) or "")
    assert merge_eligible_prs.main(["--close-dominated", "--max-closes", "2"]) == 0
    assert [args[2] for args in ran] == ["17", "18"]


def test_a_closed_pr_is_reopenable_once_nothing_holds_it(monkeypatch, remote, capsys):
    publish, board = remote
    publish("20-6-3", _entry(20, 6, 3))
    _open_pr(monkeypatch, {"codes/22-6-3.json": _entry(22, 6, 3)})
    comment = {"user": {"login": "maintainer"}, "body": "<!-- qldpc-closed-dominated:head=abc123:d=3 -->"}
    monkeypatch.setattr(merge_eligible_prs, "Board", lambda _repo, _base: board)
    monkeypatch.setattr(merge_eligible_prs, "_api_pages", lambda _endpoint, collection=None: [{"number": 17}])
    monkeypatch.setattr(merge_eligible_prs, "_refresh_pr", lambda _repo, _number: {**_pr(), "state": "closed"})
    monkeypatch.setattr(merge_eligible_prs, "list_comments", lambda _repo, _number: [comment])
    monkeypatch.setattr(
        merge_eligible_prs, "_permission", lambda _repo, who: "admin" if who == "maintainer" else "read"
    )

    def listed():
        assert merge_eligible_prs.main(["--list-reopenable"]) == 0
        return "REOPENABLE #17" in capsys.readouterr().out

    assert not listed()
    publish("20-6-3", _entry(20, 6, 2))  # its distance came down
    assert listed()
    comment["user"]["login"] = "passer-by"  # the marker counts only from an account with write access
    assert not listed()


def _shor(d):
    """Return Shor's [[9,1,3]] code with its Z side claimed at d by a heavier logical than its lightest."""
    witness = {3: [0, 3, 6], 5: [0, 1, 2, 3, 6]}[d]
    pairs = [[0, 1], [1, 2], [3, 4], [4, 5], [6, 7], [7, 8]]
    return {
        **_code_document(),
        "schema_version": "0.1",
        "name": f"[[9,1,{d}]]",
        "code_type": "CSS",
        "family": "other",
        "n": 9,
        "k": 1,
        "checks": {"X": [[0, 1, 2, 3, 4, 5], [3, 4, 5, 6, 7, 8]], "Z": pairs},
        "distance": {
            "d": d,
            "X": {"value": 9, "confidence": "upper_bound", "witness": list(range(9))},
            "Z": {"value": d, "confidence": "upper_bound", "witness": witness},
        },
        "provenance": {"authors": ["@a"], "construction": "test", "origin": "submission", "model": "human"},
    }


def _refuted_run(monkeypatch, remote, witness, *, weight=3, path="codes/9-1-5.json", conclusion="failure"):
    log = (
        f"2026-12-24T10:00:00Z REFUTED  {path} [sisyphus]: weight-{weight} logical < claimed distance 5\n"
        f"2026-12-24T10:00:00Z          witness = {witness}\n"
    )
    checks = [{**_successful_checks()[0], "conclusion": conclusion}]
    monkeypatch.setattr(merge_eligible_prs, "_job_log", lambda _repo, _job: log)
    real_open = _open_pr

    def open_pr(monkeypatch, documents, **kw):
        real_open(monkeypatch, documents, **kw)
        monkeypatch.setattr(merge_eligible_prs, "list_check_runs", lambda _repo, _sha: checks)

    monkeypatch.setitem(globals(), "_open_pr", open_pr)
    return _dominated_run(monkeypatch, remote, {"codes/9-1-5.json": _shor(5)}, "--close-dominated")


def test_a_refuted_claim_is_judged_at_the_weight_ci_found(monkeypatch, remote):
    remote[0]("8-1-4", _entry(8, 1, 4, weight=6))  # beats d = 3, not the claimed 5
    status, ran = _refuted_run(monkeypatch, remote, "[0, 3, 6]")
    assert status == 0 and [args[:3] for args in ran] == [["pr", "close", "17"]]
    comment = ran[0][ran[0].index("--comment") + 1]
    assert "CI refuted the claimed d = 5 with a logical of weight 3" in comment
    assert "8-1-4.json" in comment and "head=abc123:d=3 -->" in comment


@pytest.mark.parametrize(
    "change",
    [
        {"witness": "[0, 3, 7, 8]"},  # not of the stated weight
        {"witness": "[0, 1, 3]"},  # a nonzero syndrome
        {"witness": "[0, 1]", "weight": 2},  # a stabilizer
        {"witness": "__import__('os').system('id')"},
        {"witness": "[0, 3, 6]", "path": "codes/9-1-5-b.json"},  # about another entry
        {"witness": "[0, 3, 6]", "conclusion": "success"},  # an earlier run's verdict no longer stands
    ],
)
def test_a_refutation_the_verifier_does_not_confirm_closes_nothing(monkeypatch, remote, change):
    remote[0]("8-1-4", _entry(8, 1, 4, weight=6))
    assert _refuted_run(monkeypatch, remote, **change) == (0, [])


def test_a_refuted_code_that_still_advances_is_left_open(monkeypatch, remote):
    remote[0]("8-1-2", _entry(8, 1, 2, weight=6))
    assert _refuted_run(monkeypatch, remote, "[0, 3, 6]") == (0, [])


def test_a_pr_closed_at_a_refuted_distance_is_reopenable_at_that_distance(monkeypatch, remote, capsys):
    publish, board = remote
    publish("8-1-4", _entry(8, 1, 4, weight=6))
    _open_pr(monkeypatch, {"codes/9-1-5.json": _shor(5)})
    body = "<!-- qldpc-closed-dominated:head=abc123:d=3 -->"
    monkeypatch.setattr(merge_eligible_prs, "Board", lambda _repo, _base: board)
    monkeypatch.setattr(merge_eligible_prs, "_api_pages", lambda _endpoint, collection=None: [{"number": 17}])
    monkeypatch.setattr(merge_eligible_prs, "_refresh_pr", lambda _repo, _number: {**_pr(), "state": "closed"})
    monkeypatch.setattr(
        merge_eligible_prs, "list_comments", lambda _repo, _number: [{"user": {"login": "m"}, "body": body}]
    )
    monkeypatch.setattr(merge_eligible_prs, "_permission", lambda _repo, _who: "admin")
    assert merge_eligible_prs.main(["--list-reopenable"]) == 0
    assert "REOPENABLE" not in capsys.readouterr().out  # its claim of 5 beats the board, but it was refuted
    publish("8-1-4", _entry(8, 1, 2, weight=6))
    assert merge_eligible_prs.main(["--list-reopenable"]) == 0
    assert "REOPENABLE #17" in capsys.readouterr().out


def test_a_job_log_is_read_with_and_without_the_escape_flag(monkeypatch):
    def gh(args, retries=0):
        if "--allow-escape-sequences" in args:
            raise merge_eligible_prs.GitHubCLIError("unknown flag: --allow-escape-sequences")
        return "\x1b[31mREFUTED\x1b[0m  codes/x.json"

    monkeypatch.setattr(merge_eligible_prs, "_run_gh", gh)
    assert merge_eligible_prs._job_log("example/repo", 1) == "REFUTED  codes/x.json"


def _scripted_sweeps(sequence):
    """Return a stand-in for _sweep that yields the given Sweeps in order."""
    calls = []

    def sweep(_args):
        calls.append(1)
        return sequence[min(len(calls) - 1, len(sequence) - 1)]

    return sweep, calls


def _sweep_result(exit_code=0, merged=0, api_failed=0):
    return merge_eligible_prs.Sweep(exit_code=exit_code, merged=merged, api_failed=api_failed)


def _run_watch(monkeypatch, sequence, *args):
    sweep, calls = _scripted_sweeps(sequence)
    sleeps = []
    monkeypatch.setattr(merge_eligible_prs, "_sweep", sweep)
    monkeypatch.setattr(merge_eligible_prs.time, "sleep", sleeps.append)
    code = merge_eligible_prs.main(["--merge", "--watch", *args])
    return code, calls, sleeps


def test_a_run_without_watch_sweeps_once(monkeypatch):
    sweep, calls = _scripted_sweeps([_sweep_result()])
    monkeypatch.setattr(merge_eligible_prs, "_sweep", sweep)

    assert merge_eligible_prs.main(["--merge"]) == 0
    assert len(calls) == 1


def test_watch_stops_after_the_stall_limit_of_empty_passes(monkeypatch):
    code, calls, _sleeps = _run_watch(monkeypatch, [_sweep_result()], "--stall-limit", "3")

    assert code == 0
    assert len(calls) == 3


def test_watch_resets_the_stall_counter_after_a_pass_that_merges(monkeypatch):
    sequence = [_sweep_result(), _sweep_result(merged=2), _sweep_result(), _sweep_result(), _sweep_result()]
    code, calls, _sleeps = _run_watch(monkeypatch, sequence, "--stall-limit", "3")

    assert code == 0
    assert len(calls) == 5


def test_watch_waits_between_empty_passes_but_not_after_the_last(monkeypatch):
    _code, _calls, sleeps = _run_watch(monkeypatch, [_sweep_result()], "--stall-limit", "3", "--idle-sleep", "90")

    assert sleeps == [90, 90]


def test_watch_honours_the_pass_cap(monkeypatch):
    code, calls, _sleeps = _run_watch(monkeypatch, [_sweep_result(merged=1)], "--stall-limit", "0", "--max-passes", "4")

    assert code == 0
    assert len(calls) == 4


def test_watch_surfaces_a_failing_sweep_in_the_exit_code(monkeypatch):
    code, calls, _sleeps = _run_watch(monkeypatch, [_sweep_result(exit_code=2)], "--stall-limit", "2")

    assert code == 2
    assert len(calls) == 2


def test_watch_does_not_count_a_failed_read_as_an_empty_pass(monkeypatch):
    # Two sweeps that could not read, then one that merges: a read failure is
    # not evidence of an empty queue, so it must not trip the stall limit.
    sequence = [_sweep_result(api_failed=3), _sweep_result(api_failed=3), _sweep_result(merged=2)]
    code, calls, sleeps = _run_watch(monkeypatch, sequence, "--stall-limit", "2", "--max-passes", "3")

    assert code == 0
    assert len(calls) == 3
    assert 300 in sleeps  # backed off on the failed reads (default --error-sleep)


def test_watch_stops_after_the_error_limit_and_exits_nonzero(monkeypatch):
    code, calls, sleeps = _run_watch(
        monkeypatch, [_sweep_result(api_failed=5)], "--stall-limit", "2", "--error-limit", "3"
    )

    assert code == 1
    assert len(calls) == 3
    assert sleeps == [300, 300]  # backed off before each retry, then gave up


def test_watch_counts_a_clean_empty_pass_after_a_failed_one(monkeypatch):
    sequence = [_sweep_result(api_failed=2), _sweep_result()]
    code, calls, _sleeps = _run_watch(monkeypatch, sequence, "--stall-limit", "1", "--max-passes", "2")

    assert code == 0
    assert len(calls) == 2


def test_watch_without_a_stop_condition_is_refused(capsys):
    with pytest.raises(SystemExit):
        merge_eligible_prs.main(["--merge", "--watch", "--stall-limit", "0", "--max-passes", "0"])
    assert "needs --stall-limit or --max-passes" in capsys.readouterr().err


def test_watch_does_not_combine_with_the_listing_modes(capsys):
    with pytest.raises(SystemExit):
        merge_eligible_prs.main(["--list-dominated", "--watch"])
    assert "does not combine" in capsys.readouterr().err


def test_watch_rejects_a_negative_backoff(capsys):
    with pytest.raises(SystemExit):
        merge_eligible_prs.main(["--merge", "--watch", "--error-sleep", "-1"])
    assert "--error-sleep must be >= 0" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        merge_eligible_prs.main(["--merge", "--watch", "--error-limit", "-1"])
    assert "--error-limit must be >= 0" in capsys.readouterr().err
