"""Maintainer-only: list or squash-merge open code PRs whose current CI and provenance qualify.

A maintainer tool, not part of the contributor flow: it reads every open PR,
and with --merge it both posts comments to and squash-merges other people's
pull requests, so it needs `gh` auth with merge rights on the repository and
should only be run by a maintainer. Report-only by default. Every merge is
pinned to the head SHA that was rechecked immediately beforehand.

CI has to have passed on that head in two senses: the checks in
REQUIRED_CHECKS are there and green, and no workflow that ran for the pull
request has a latest run that failed or is unfinished. The second needs no
list of names, so a workflow added later is covered.

A run is only green for the base it was triggered against, so a workflow whose
latest run on this head tested an older revision of the base branch does not
cover the merge and blocks it -- unless the base moved only under paths the PR
does not touch, since an unrelated entry landing beside it cannot change the
result. A path missing at either revision counts as moved, and a read that
fails fails closed. GitHub's ``mergeable`` flag is a precondition too: a PR it
reports as conflicting with its base is blocked rather than attempted.

Whether a new code advances the board depends on every other entry, so no
green run settles it: the tie and dominance rule of verify/check_frontier.py is
applied again to each otherwise eligible PR, against the base branch as it is
at that moment (issue #16844). So is its rule on stacked claims: a distance-only
claim of d >= 40 over an entry that has stood less than 72 hours, an entry this
run has just merged included, is not merged until it is old enough, so two open
claims stacked on each other do not both get through. A PR is also skipped while someone with write
access holds its current head with a sanity-check comment.

Scope is one entry per PR: the unit the board files under a slug is
`codes/<slug>.json` plus `notes/<slug>.md`, so a PR carrying several code
records is a batch to read rather than one to merge, and it is reported and
skipped. A PR touching a verifier-critical path, or any path outside the
submission surface, is reported and skipped too: those need a code owner's
review whatever the checks say.

Exception: a PR whose every changed code record is a first-layout addition
(`locality` block added to an existing entry, with nothing else changed) is a
layout sweep and is merged as one unit.

--close-dominated is a run of its own that merges nothing: it closes the open PRs
whose one new code an entry already on the base branch strictly beats, and names
that entry in a comment. A claim CI refuted is judged at the weight of the logical
CI found, once the verifier has confirmed that logical. --list-dominated shows them first. Ties, corrections,
circuit-tier advances and PRs with the non-frontier-record label are left to a
person. Distances are upper bounds, so a dominating entry can come down later;
--list-reopenable lists the PRs closed this way that nothing holds any more.

Order matters: the queue is worked oldest PR first, so the PR that has waited
longest is evaluated and merged before a newer one. GitHub returns this list
newest first by default, so list_open_prs asks for created/ascending and the
evaluation and merge loops keep that order.

A run reads every open PR in one parallel sweep and then re-checks each
candidate right before merging it. A per-run cache serves the second read of
anything a fixed commit SHA pins -- a PR's file list, its code documents, a blob
at a revision -- while reviews, check runs, workflow runs and comments are
always read fresh; the base tip is dropped after every merge, so the re-check
compares against the base as it is then (RunCache).

By default the command runs one sweep and exits. `--watch` sweeps again and
again, waiting `--idle-sleep` seconds after a sweep that merges nothing and
stopping only after `--stall-limit` consecutive clean empty sweeps (or after
`--max-passes`). A queue that is being refilled while checks finish can look
empty for a sweep or two, so two empty sweeps are not evidence that it is
drained. A sweep whose reads failed with a retryable GitHub error (a rate
limit, a timeout, a 5xx) read nothing, so it is not counted as empty either:
the loop backs off `--error-sleep` seconds and gives up after `--error-limit`
consecutive failed sweeps.

Safe-only is the default policy for merging: an otherwise eligible PR must also
either carry an APPROVED review from a trusted maintainer on its current head
(commit_id == head SHA; author association OWNER/MEMBER/COLLABORATOR), or be a
strict new-code PR that adds exactly one codes/<slug>.json and only that slug's
own new artifacts. `--no-safe-only` restores the legacy broader eligibility for
diagnostics.
"""

import argparse
import ast
import copy
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_VERIFY = os.path.join(_ROOT, "verify")
if _VERIFY not in sys.path:
    sys.path.insert(0, _VERIFY)

# The same critical-set and submission-surface rules verify/check_submission_scope.py
# applies to a submission PR; importing them keeps one definition.
import attribution  # noqa: E402
import check_frontier  # noqa: E402
import check_submission_scope as scope  # noqa: E402

DEFAULT_REPO = "unitaryfoundation/qldpc-challenge"
DEFAULT_BASE = "main"
PAGE_SIZE = 100
GH_TIMEOUT_SECONDS = 120
GH_MAX_RETRIES = 2
DEFAULT_MAX_MERGES = 5
DEFAULT_MAX_CLOSES = 5
# PRs evaluated concurrently in one sweep. The work is API-latency bound, so the
# old ceiling of 8 left the network idle; the retry in _run_gh and the caller's
# budget pause guard the secondary rate limit.
DEFAULT_MAX_WORKERS = 16
# --watch: stop after this many consecutive sweeps that merge nothing, and wait
# this long after an empty sweep before the next one. The queue is refilled
# while CI finishes, so an empty sweep or two is not a drained queue.
DEFAULT_STALL_LIMIT = 6
DEFAULT_IDLE_SLEEP = 90
# A sweep whose reads failed with a retryable GitHub error (a rate limit, a
# timeout, a 5xx) read nothing, so it is not evidence the queue is drained:
# --watch backs off this long and only counts a clean empty sweep toward the
# stall limit, giving up after this many consecutive failed sweeps.
DEFAULT_ERROR_SLEEP = 300
DEFAULT_ERROR_LIMIT = 12
REQUIRED_CHECKS = ("verify", "self-tests-summary", "pr-checks")
# A head checked before pr-checks existed (issue #8813) has these three instead.
# They are accepted only where there is no pr-checks run at all.
SUPERSEDED_BY_PR_CHECKS = ("prose", "codes-format", "ruff")
# One entry per PR. Everything the board files for an entry hangs off its slug
# (`notes/<slug>.md`, `circuits/<slug>/`, `certs/<slug>.json`), so a PR touching
# two records is a batch whose provenance has to be read one entry at a time.
MAX_CODES_PER_PR = 1
# Safe-only approves a broader PR class only when a trusted maintainer approved
# the current head review. These are GitHub's author_association values for an
# owner, organization member, or repository collaborator.
TRUSTED_REVIEW_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


# A hold on one head commit, left in a comment (issue #16844). A push changes
# the head, so it lifts the hold.
HOLD_MARKER = re.compile(r"<!--\s*sanity-check:head=([0-9a-f]{7,40})\s*-->")
# Whose hold counts, by repository permission. A comment's author_association
# is not used: it reads CONTRIBUTOR for a member whose membership is private.
HOLD_PERMISSIONS = frozenset({"admin", "maintain", "write"})


class GitHubCLIError(RuntimeError):
    """A gh CLI request failed or returned invalid JSON."""


_RETRYABLE_ERROR_MARKERS = (
    "rate limit",
    "secondary rate",
    "502",
    "503",
    "504",
    "timed out",
    "timeout",
    "connection reset",
    "temporary failure",
    "try again",
)


def _is_transient(message: object) -> bool:
    """Return whether a GitHub failure is one worth retrying (rate limit, timeout, 5xx)."""
    text = str(message).lower()
    return any(marker in text for marker in _RETRYABLE_ERROR_MARKERS)


def _run_gh(args: list[str], retries: int = 0) -> str:
    """Run gh without a shell and return stdout, raising on any error.

    ``retries`` is used only for read-only API calls: retrying a mutation would
    risk posting a duplicate comment or issuing a second merge. Every call has
    a timeout so a wedged network request cannot hang an unattended run.
    """
    last_error: GitHubCLIError | None = None
    for attempt in range(retries + 1):
        try:
            result = subprocess.run(
                ["gh", *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=GH_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            last_error = GitHubCLIError(f"gh {' '.join(args)} timed out after {GH_TIMEOUT_SECONDS}s")
            if attempt < retries:
                time.sleep(min(2**attempt, 5))
                continue
            raise last_error
        if not result.returncode:
            return result.stdout
        detail = result.stderr.strip() or result.stdout.strip()
        last_error = GitHubCLIError(f"gh {' '.join(args)} failed: {detail}")
        if attempt < retries and _is_transient(detail):
            time.sleep(min(2**attempt, 5))
            continue
        raise last_error
    assert last_error is not None
    raise last_error


def _api_json(endpoint: str) -> Any:
    output = _run_gh(["api", endpoint], retries=GH_MAX_RETRIES)
    try:
        return json.loads(output)
    except json.JSONDecodeError as exc:
        raise GitHubCLIError(f"GitHub returned invalid JSON for {endpoint}: {exc}") from exc


def _api_text(endpoint: str) -> str:
    return _run_gh(
        [
            "api",
            "--header",
            "Accept: application/vnd.github.raw+json",
            endpoint,
        ],
        retries=GH_MAX_RETRIES,
    )


def _api_pages(endpoint: str, collection: str | None = None) -> list[dict[str, Any]]:
    """Fetch every page of a GitHub endpoint returning a list or named list."""
    rows: list[dict[str, Any]] = []
    page = 1
    while True:
        separator = "&" if "?" in endpoint else "?"
        payload = _api_json(f"{endpoint}{separator}{urlencode({'per_page': PAGE_SIZE, 'page': page})}")
        page_rows = payload if collection is None else payload.get(collection)
        if not isinstance(page_rows, list):
            raise GitHubCLIError(f"GitHub response has no list field {collection!r} for {endpoint}")
        rows.extend(row for row in page_rows if isinstance(row, dict))
        if len(page_rows) < PAGE_SIZE:
            return rows
        page += 1


def list_open_prs(repo: str, base: str) -> list[dict[str, Any]]:
    """Open PRs against base, oldest first, so the merge loop reaches the longest-waiting PR first.

    GitHub's default order for this endpoint is created descending (newest
    first), which would work the queue backwards: a PR opened an hour ago
    would be evaluated and merged ahead of one that has sat for days.
    """
    params = {"state": "open", "base": base, "sort": "created", "direction": "asc"}
    return _api_pages(f"repos/{repo}/pulls?{urlencode(params)}")


def list_pr_files(repo: str, number: int) -> list[dict[str, Any]]:
    return _api_pages(f"repos/{repo}/pulls/{number}/files")


def list_reviews(repo: str, number: int) -> list[dict[str, Any]]:
    return _api_pages(f"repos/{repo}/pulls/{number}/reviews")


def _latest_decisive_reviews(reviews: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Return each reviewer's latest APPROVED, CHANGES_REQUESTED, or DISMISSED review."""
    latest: dict[str, dict[str, Any]] = {}
    for review in reviews:
        state = str(review.get("state") or "")
        login = str((review.get("user") or {}).get("login") or "")
        if state in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED") and login:
            latest[login] = review
    return latest


def changes_requested_reason(reviews: list[dict[str, Any]]) -> str | None:
    """Name the reviewers whose latest decisive review still requests changes.

    A reviewer's latest APPROVED, CHANGES_REQUESTED or DISMISSED review is what
    counts; a plain comment neither requests nor clears changes, so a reviewer
    who requested changes and then only commented is still blocking, as GitHub
    treats it. Reviews are returned oldest first.
    """
    latest = _latest_decisive_reviews(reviews)
    blocking = sorted(login for login, review in latest.items() if review.get("state") == "CHANGES_REQUESTED")
    if not blocking:
        return None
    return "changes requested by " + ", ".join(f"@{login}" for login in blocking) + " and not yet cleared"


def list_comments(repo: str, number: int) -> list[dict[str, Any]]:
    return _api_pages(f"repos/{repo}/issues/{number}/comments")


def _permission(repo: str, login: str) -> str:
    """Return a user's permission on the repository: admin, write, read or none."""
    payload = _api_json(f"repos/{repo}/collaborators/{quote(login, safe='')}/permission")
    return str(payload.get("permission") or "none") if isinstance(payload, dict) else "none"


def hold_reason(repo: str, comments: list[dict[str, Any]], head_sha: str) -> str | None:
    """Name who holds this head commit with a sanity-check comment.

    Only a hold from an account that can write to the repository counts, so a
    passer-by cannot block a merge. A failed permission read raises, and the
    caller blocks the PR.
    """
    holders = set()
    for comment in comments:
        marked = HOLD_MARKER.findall(str(comment.get("body") or ""))
        if any(head_sha.startswith(sha) for sha in marked):
            holders.add(str((comment.get("user") or {}).get("login") or ""))
    trusted = sorted(login for login in holders if login and _permission(repo, login) in HOLD_PERMISSIONS)
    if not trusted:
        return None
    return "held on this head by a sanity-check comment from " + ", ".join(f"@{login}" for login in trusted)


def merge_conflict_reason(pr: dict[str, Any]) -> str | None:
    """Name a pull request GitHub reports as conflicting with its base.

    GitHub sets ``mergeable: false`` once it has computed a conflict with the
    base branch; merging it would fail, so it is reported rather than attempted.
    ``null`` (still computing) and ``true`` do not block.
    """
    if pr.get("mergeable") is False:
        return "merge conflict with the base branch; rebase before merging"
    return None


def trusted_approvers(reviews: list[dict[str, Any]], head_sha: str) -> list[str]:
    """Return trusted reviewers whose latest review approves this exact head commit.

    A review is approval of one commit, not of every future push. Requiring
    ``commit_id == head_sha`` makes an approval of an older revision stale, and
    requiring a maintainer/organization-member/collaborator association keeps a
    drive-by approval from satisfying safe-only.
    """
    approved = []
    for login, review in sorted(_latest_decisive_reviews(reviews).items()):
        if review.get("state") != "APPROVED":
            continue
        if str(review.get("commit_id") or "") != head_sha:
            continue
        association = str(review.get("author_association") or "").upper()
        if association not in TRUSTED_REVIEW_ASSOCIATIONS:
            continue
        approved.append(login)
    return approved


def list_check_runs(repo: str, head_sha: str) -> list[dict[str, Any]]:
    endpoint = f"repos/{repo}/commits/{quote(head_sha, safe='')}/check-runs"
    return _api_pages(endpoint, collection="check_runs")


def list_workflow_runs(repo: str, head_sha: str) -> list[dict[str, Any]]:
    params = {"head_sha": head_sha, "event": "pull_request"}
    return _api_pages(f"repos/{repo}/actions/runs?{urlencode(params)}", collection="workflow_runs")


def _claim_paths(files: list[dict[str, Any]]) -> list[str]:
    """Return code records touched, including the source side of renames."""
    paths: set[str] = set()
    for item in files:
        for filename in (item.get("filename"), item.get("previous_filename")):
            if not isinstance(filename, str):
                continue
            if filename.startswith("codes/") and filename.endswith(".json"):
                paths.add(filename)
            elif filename.startswith("circuits/") and filename.count("/") >= 2:
                slug = filename.split("/", 2)[1]
                if slug:
                    paths.add(f"codes/{slug}.json")
    return sorted(paths)


def changed_code_paths(files: list[dict[str, Any]]) -> list[str]:
    """Return current code JSON paths touched directly or through circuits."""
    paths: set[str] = set()
    for item in files:
        filename = item.get("filename")
        if not isinstance(filename, str) or item.get("status") == "removed":
            continue
        if filename.startswith("codes/") and filename.endswith(".json"):
            paths.add(filename)
        elif filename.startswith("circuits/") and filename.count("/") >= 2:
            slug = filename.split("/", 2)[1]
            if slug:
                paths.add(f"codes/{slug}.json")
    return sorted(paths)


def removed_code_artifacts(files: list[dict[str, Any]]) -> list[str]:
    """Return code records or circuit files this PR deletes.

    Deleting a board entry is a maintainer decision, not a routine code
    submission. Counting only currently changed code records let a PR add one
    entry and remove an unrelated one while looking like a one-record change.
    """
    removed: set[str] = set()
    for item in files:
        if item.get("status") != "removed":
            continue
        filename = item.get("filename")
        if not isinstance(filename, str):
            continue
        if filename.startswith("codes/") and filename.endswith(".json"):
            removed.add(filename)
        elif filename.startswith("circuits/") and filename.count("/") >= 2:
            removed.add(filename)
    return sorted(removed)


def out_of_scope_reason(files: list[dict[str, Any]]) -> str | None:
    """Return why a PR changes paths auto-merge never covers, or None.

    Auto-merge is for code submissions. The path rules verify/check_submission_scope.py
    applies to a submission PR are checked here as well: a verifier-critical path
    needs a code owner's review, a path outside the submission surface is not
    part of any submission, and the remaining submission-surface shape rules
    (single-file code paths, manifest-only repro entries, no added .dem files)
    are applied so the merge tool does not depend on the gate alone.
    """
    changed: set[str] = set()
    deleted: set[str] = set()
    added: list[str] = []
    for item in files:
        for filename in (item.get("filename"), item.get("previous_filename")):
            if isinstance(filename, str) and filename:
                changed.add(filename)
        filename = item.get("filename")
        if isinstance(filename, str) and filename:
            if item.get("status") == "removed":
                deleted.add(filename)
            elif item.get("status") == "added":
                added.append(filename)
    critical = sorted(f for f in changed if scope.is_critical(f))
    outside = sorted(f for f in scope.outside_surface(changed) if f not in critical)
    parts = []
    if critical:
        parts.append("changes verifier-critical path(s) " + ", ".join(critical))
    if outside:
        parts.append("changes path(s) outside the submission surface " + ", ".join(outside))
    if parts:
        return "; ".join(parts) + "; auto-merge covers a code submission only, so a maintainer reviews this PR"

    slugs = {scope.submission_slug(f) for f in changed if scope.is_code_submission(f)}
    misplaced_repro = sorted(scope.misplaced_repro(changed, slugs, deleted))
    if misplaced_repro:
        parts.append("changes repro path(s) that are not this PR's manifest " + ", ".join(misplaced_repro))
    added_dems = sorted(scope.added_dems(added))
    if added_dems:
        parts.append("adds redundant .dem file(s) " + ", ".join(added_dems))
    malformed_codes = sorted(f for f in changed if f.startswith("codes/") and f.endswith(".json") and f.count("/") != 1)
    if malformed_codes:
        parts.append("changes malformed code path(s) " + ", ".join(malformed_codes))
    if not parts:
        return None
    return "; ".join(parts) + "; auto-merge covers a code submission only, so a maintainer reviews this PR"


def too_many_codes_reason(code_paths: list[str]) -> str | None:
    """Return why a PR is out of scope for auto-merge, naming every record."""
    if len(code_paths) <= MAX_CODES_PER_PR:
        return None
    return (
        f"{len(code_paths)} code records in one PR ({', '.join(code_paths)}); "
        "auto-merge covers one code and its note per PR, so a maintainer reviews this one"
    )


def strict_new_code_reason(files: list[dict[str, Any]]) -> str | None:
    """Return why a PR is not in the strict new-code class, or None when it is.

    The safest auto-merge class adds exactly one new ``codes/<slug>.json`` and
    only that entry's own new artifacts (note, circuit tier, manifest,
    certificate). It cannot edit, rename, or delete anything already on the
    board, cannot carry the layout-sweep exception, and cannot touch unrelated
    paths such as fieldnotes or shared scripts.
    """
    code_items: list[dict[str, Any]] = []
    for item in files:
        filename = item.get("filename")
        if not isinstance(filename, str) or not filename:
            return "changes a path with no usable filename"
        if item.get("previous_filename"):
            return f"renames or replaces existing path {item.get('previous_filename')}"
        if item.get("status") == "removed":
            return f"removes existing path {filename}"
        if filename.startswith("codes/") and filename.endswith(".json"):
            code_items.append(item)
    if len(code_items) != 1:
        return "does not add exactly one new code record"
    code_item = code_items[0]
    code_path = str(code_item.get("filename"))
    if code_item.get("status") != "added":
        return f"changes existing code record {code_path} rather than adding a new one"
    if code_path.count("/") != 1 or code_path == "codes/.json":
        return f"new code path is not codes/<slug>.json ({code_path})"
    slug = code_path[len("codes/") : -len(".json")]
    if not slug or "/" in slug:
        return f"new code path has no usable slug ({code_path})"
    allowed = {
        code_path,
        f"notes/{slug}.md",
        f"repro/{slug}.json",
        f"certs/{slug}.json",
    }
    circuit_prefix = f"circuits/{slug}/"
    for item in files:
        filename = str(item.get("filename"))
        if item.get("status") != "added":
            return f"changes existing path {filename}"
        if filename in allowed:
            continue
        if filename.startswith(circuit_prefix) and filename.count("/") >= 2:
            continue
        return f"touches path outside the new entry {slug}: {filename}"
    return None


def required_label_reason(pr: dict[str, Any], required_label: str | None) -> str | None:
    """Require an opt-in label before an eligible PR is merged."""
    if not required_label:
        return None
    labels = pr.get("labels") or []
    names = {str(label.get("name")) for label in labels if isinstance(label, dict) and label.get("name") is not None}
    if required_label in names:
        return None
    return f"missing required label {required_label!r}"


def is_first_layout_addition(repo: str, path: str, head_sha: str, base: str) -> bool:
    """Report whether path changes only by adding a first locality block."""
    try:
        base_doc = _cached_read_code_document(repo, path, base)
        head_doc = _cached_read_code_document(repo, path, head_sha)
    except GitHubCLIError:
        return False
    if not isinstance(base_doc, dict) or not isinstance(head_doc, dict):
        return False
    if "locality" in base_doc or "locality" not in head_doc:
        return False
    for key in (set(base_doc) | set(head_doc)) - {"locality", "name", "schema_version", "provenance"}:
        if base_doc.get(key) != head_doc.get(key):
            return False
    base_prov = base_doc.get("provenance") if isinstance(base_doc.get("provenance"), dict) else {}
    head_prov = head_doc.get("provenance") if isinstance(head_doc.get("provenance"), dict) else {}
    for key in set(base_prov) | set(head_prov):
        if key == "notes":
            continue
        if base_prov.get(key) != head_prov.get(key):
            return False
    old_notes, new_notes = str(base_prov.get("notes") or ""), str(head_prov.get("notes") or "")
    return new_notes.startswith(old_notes)


is_layout_addition = is_first_layout_addition
layout_addition = is_first_layout_addition
first_layout_addition = is_first_layout_addition


def all_layout_additions(repo: str, code_paths: list[str], head_sha: str, base: str) -> bool:
    return bool(code_paths) and all(is_first_layout_addition(repo, path, head_sha, base) for path in code_paths)


all_layouts = all_layout_additions
bulk_layout_eligible = all_layout_additions
is_bulk_layout = all_layout_additions


def metadata_error(document: Any) -> str | None:
    """Validate that a code declares a model and at least one author."""
    if not isinstance(document, dict):
        return "code document is not a JSON object"
    provenance = document.get("provenance")
    if not isinstance(provenance, dict):
        return "missing provenance object"

    model = provenance.get("model")
    if isinstance(model, str):
        has_model = bool(model.strip())
    elif isinstance(model, list):
        has_model = bool(model) and all(isinstance(value, str) and value.strip() for value in model)
    else:
        has_model = False
    if not has_model:
        return "missing or empty provenance.model"

    if isinstance(model, (str, list)) and has_model and model != "human":
        suggestion = attribution.model_suggestion(model)
        if suggestion is not None:
            return f"provenance.model {model!r} is not canonical (use {suggestion!r})"
        if not attribution.model_versioned(model):
            return "provenance.model names no version"

    authors = provenance.get("authors")
    if not isinstance(authors, list) or not authors:
        return "missing or empty provenance.authors"
    if any(not isinstance(author, str) or not author.strip() for author in authors):
        return "provenance.authors must contain non-empty strings"
    author_problems = attribution.authors_problems(authors, model)
    if author_problems:
        author, why = author_problems[0]
        return f"provenance.authors: {why}"
    return None


def check_failures(runs: list[dict[str, Any]], head_sha: str) -> list[str]:
    """Require the latest validation, self-test, and pr-checks runs on this SHA."""
    failures: list[str] = []
    required = list(REQUIRED_CHECKS)
    if not any(run.get("name") == "pr-checks" and run.get("head_sha") == head_sha for run in runs):
        older = {run.get("name") for run in runs if run.get("head_sha") == head_sha}
        if older.intersection(SUPERSEDED_BY_PR_CHECKS):
            required.remove("pr-checks")
            required.extend(SUPERSEDED_BY_PR_CHECKS)
    for check_name in required:
        matching = [run for run in runs if run.get("name") == check_name and run.get("head_sha") == head_sha]
        if not matching:
            failures.append(f"missing {check_name} check on current head")
            continue
        # IDs are monotonic; started_at is null while a check run is queued, so
        # relying on started_at first could pick an older completed success
        # over a newer queued rerun.
        latest = max(
            matching,
            key=lambda run: (run.get("id") or 0, run.get("started_at") or ""),
        )
        if latest.get("status") != "completed" or latest.get("conclusion") != "success":
            status = latest.get("status", "unknown")
            conclusion = latest.get("conclusion") or "no conclusion"
            failures.append(f"{check_name} is {status}/{conclusion}")
    return failures


def _latest_workflow_runs(runs: list[dict[str, Any]], head_sha: str) -> dict[str, dict[str, Any]]:
    """Return the latest run per workflow file for this head."""
    latest: dict[str, dict[str, Any]] = {}
    for run in sorted(
        runs,
        key=lambda r: (
            r.get("id") or 0,
            r.get("created_at") or "",
            r.get("run_started_at") or "",
        ),
    ):
        if run.get("head_sha") == head_sha:
            latest[str(run.get("path") or run.get("name"))] = run
    return latest


def workflow_failures(runs: list[dict[str, Any]], head_sha: str) -> list[str]:
    """Name each workflow whose latest run on this SHA did not pass.

    Runs are grouped by workflow file, not by job name: two workflows have a
    job called ``replay``, and one passing must not hide the other failing.
    """
    failures = []
    for _, run in sorted(_latest_workflow_runs(runs, head_sha).items()):
        if run.get("status") != "completed" or run.get("conclusion") not in ("success", "skipped", "neutral"):
            status = run.get("status", "unknown")
            conclusion = run.get("conclusion") or "no conclusion"
            failures.append(f"workflow {run.get('name')} is {status}/{conclusion}")
    return failures


def _run_base_shas(run: dict[str, Any]) -> set[str]:
    """Return the base-branch revisions a workflow run was triggered against."""
    pull_requests = run.get("pull_requests")
    if not isinstance(pull_requests, list):
        return set()
    shas: set[str] = set()
    for entry in pull_requests:
        if not isinstance(entry, dict):
            continue
        base_obj = entry.get("base")
        sha = base_obj.get("sha") if isinstance(base_obj, dict) else None
        if isinstance(sha, str) and sha:
            shas.add(sha)
    return shas


def _path_blob_at(repo: str, path: str, ref: str) -> Any:
    """Return the blob SHA of ``path`` at ``ref``, or ``_ABSENT`` when it is not there.

    ``_UNKNOWN`` marks a read that failed for any other reason, so a caller can
    fail closed instead of reading an error as "unchanged". Every ``path`` here
    is one of the pull request's changed files, so the contents endpoint returns
    a file object rather than a directory listing.
    """
    run_cache = _ACTIVE_RUN_CACHE
    if run_cache is not None:
        return run_cache.blob(repo, path, ref, lambda: _path_blob_at_uncached(repo, path, ref))
    return _path_blob_at_uncached(repo, path, ref)


def _path_blob_at_uncached(repo: str, path: str, ref: str) -> Any:
    cache = _blob_cache()
    key = (repo, path, ref)
    cached = cache.get(key, _CACHE_MISS)
    if cached is not _CACHE_MISS:
        return cached
    endpoint = f"repos/{repo}/contents/{quote(path, safe='/')}?{urlencode({'ref': ref})}"
    try:
        payload = _api_json(endpoint)
    except GitHubCLIError as exc:
        value: Any = _ABSENT if "404" in str(exc) else _UNKNOWN
    else:
        sha = payload.get("sha") if isinstance(payload, dict) else None
        value = sha if isinstance(sha, str) and sha else _UNKNOWN
    cache[key] = value
    return value


def _base_changed_under_pr(repo: str, run_base_sha: str, current_base_sha: str, pr_paths: list[str]) -> bool:
    """Report whether the base moved under a path this pull request touches.

    A green run tested the PR merged onto ``run_base_sha``. An unrelated entry
    landing on the base since then cannot change this PR's merge result, so the
    base moving is a reason to re-verify only when a path the PR touches differs
    between the two revisions. The exception is the frontier rule, which reads
    the whole board and is applied again by frontier_reason. A path missing at either revision counts as
    changed, and a read that fails for any other reason fails closed.
    """
    for path in pr_paths:
        before = _path_blob_at(repo, path, run_base_sha)
        after = _path_blob_at(repo, path, current_base_sha)
        if before is _UNKNOWN or after is _UNKNOWN:
            return True
        if before != after:
            return True
    return False


def stale_base_reason(
    runs: list[dict[str, Any]],
    head_sha: str,
    current_base_sha: str,
    repo: str | None = None,
    pr_paths: list[str] | None = None,
) -> str | None:
    """Name workflows whose latest run on this head tested an older base branch revision.

    A PR's checks run against the base branch revision at the time the workflow
    was triggered. If the base branch has moved since then, the old green run
    does not cover the new base and the PR must be rechecked before merging --
    unless the base moved only under paths this PR does not touch, in which case
    the run still covers the merge. Without ``repo``/``pr_paths`` the check
    names every moved workflow, so a caller that cannot supply the touched paths
    still fails closed.
    """
    if not current_base_sha:
        return None
    stale = []
    for _, run in sorted(_latest_workflow_runs(runs, head_sha).items()):
        base_shas = _run_base_shas(run)
        if not base_shas or current_base_sha in base_shas:
            continue
        name = str(run.get("name") or run.get("path") or "workflow")
        if repo is None or not pr_paths:
            stale.append(name)
            continue
        if any(_base_changed_under_pr(repo, base_sha, current_base_sha, pr_paths) for base_sha in sorted(base_shas)):
            stale.append(name)
    if not stale:
        return None
    return (
        f"base branch moved since workflow run(s) {', '.join(sorted(set(stale)))}; "
        "rerun checks on the current base before auto-merging"
    )


def _current_base_sha(repo: str, base: str) -> str:
    """Return the current commit SHA of the base branch."""
    run_cache = _ACTIVE_RUN_CACHE
    if run_cache is not None:
        return run_cache.base_sha(repo, base, lambda: _current_base_sha_uncached(repo, base))
    return _current_base_sha_uncached(repo, base)


def _current_base_sha_uncached(repo: str, base: str) -> str:
    endpoint = f"repos/{repo}/git/ref/heads/{quote(base, safe='/')}"
    payload = _api_json(endpoint)
    obj = payload.get("object") if isinstance(payload, dict) else None
    sha = obj.get("sha") if isinstance(obj, dict) else None
    if not isinstance(sha, str) or not sha:
        raise GitHubCLIError(f"GitHub returned no SHA for base branch {base}")
    return sha


def _read_code_document(repo: str, path: str, head_sha: str) -> Any:
    encoded_path = quote(path, safe="/")
    endpoint = f"repos/{repo}/contents/{encoded_path}?{urlencode({'ref': head_sha})}"
    try:
        return json.loads(_api_text(endpoint))
    except json.JSONDecodeError as exc:
        raise GitHubCLIError(f"{path} at {head_sha} is not valid JSON: {exc}") from exc


_CACHE_MISS = object()
# _path_blob_at's two out-of-band results: a path that is not in the tree, and
# a read that failed. They must be distinct objects, not None or "", so an
# absent path is never confused with an unreadable one.
_ABSENT = object()
_UNKNOWN = object()
_THREAD_LOCAL = threading.local()

# A commit SHA, as opposed to a branch name: only a read pinned to one of these
# is immutable enough to reuse across a whole run.
_SHA_RE = re.compile(r"\A[0-9a-f]{40}\Z")

# The cache _run installs for the length of one run; None outside a run, so a
# direct evaluate_pr (a test) reads everything, as before.
_ACTIVE_RUN_CACHE: "RunCache | None" = None


class RunCache:
    """Per-run cache of the reads a fixed commit SHA pins.

    One evaluation sweep reads every open PR in parallel, and the merge loop
    then re-evaluates each candidate right before merging it. A PR's file list
    and its code documents are keyed to its head SHA, and a blob read is keyed
    to the revision it was read at; none of those change for a fixed SHA, so
    the second read is served from here instead of the API. Volatile reads
    (reviews, check runs, workflow runs, comments) are never cached. The base
    tip is cached for the sweep only: forget_base drops it, and the merge loop
    calls that after every merge so a re-check compares against the base as it
    is then.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._files: dict[tuple[str, int, str], Any] = {}
        self._docs: dict[tuple[str, str, str], Any] = {}
        self._blobs: dict[tuple[str, str, str], Any] = {}
        self._base: dict[tuple[str, str], str] = {}

    def _remember(self, store: dict, key: tuple, loader) -> Any:
        with self._lock:
            if key in store:
                return store[key]
        value = loader()
        with self._lock:
            store.setdefault(key, value)
        return value

    def files(self, repo: str, number: int, head_sha: str, loader) -> Any:
        return self._remember(self._files, (repo, number, head_sha), loader)

    def document(self, repo: str, path: str, ref: str, loader) -> Any:
        if not _SHA_RE.match(ref):
            return loader()
        return self._remember(self._docs, (repo, path, ref), loader)

    def blob(self, repo: str, path: str, ref: str, loader) -> Any:
        if not _SHA_RE.match(ref):
            return loader()
        return self._remember(self._blobs, (repo, path, ref), loader)

    def base_sha(self, repo: str, base: str, loader) -> str:
        return self._remember(self._base, (repo, base), loader)

    def forget_base(self) -> None:
        with self._lock:
            self._base.clear()


def _code_doc_cache() -> dict[tuple[int, str, str, str], Any]:
    cache = getattr(_THREAD_LOCAL, "cache", None)
    if cache is None:
        cache = {}
        _THREAD_LOCAL.cache = cache
    return cache


def _blob_cache() -> dict[tuple[str, str, str], Any]:
    """Cache ``(repo, path, ref) -> blob SHA`` reads for one evaluation pass.

    Each worker thread evaluates one PR, so the cache is thread-local and holds
    only what that pass read; ``evaluate_pr`` clears it up front.
    """
    cache = getattr(_THREAD_LOCAL, "blobs", None)
    if cache is None:
        cache = {}
        _THREAD_LOCAL.blobs = cache
    return cache


def _cached_read_code_document(repo: str, path: str, ref: str) -> Any:
    run_cache = _ACTIVE_RUN_CACHE
    if run_cache is not None:
        return run_cache.document(repo, path, ref, lambda: _read_code_document(repo, path, ref))
    reader = _read_code_document
    key = (id(reader), repo, path, ref)
    cache = _code_doc_cache()
    cached = cache.get(key, _CACHE_MISS)
    if cached is not _CACHE_MISS:
        return cached
    result = reader(repo, path, ref)
    cache[key] = result
    return result


def _cached_pr_files(repo: str, number: int, head_sha: str) -> list[dict[str, Any]]:
    """Return a PR's changed files, reusing the sweep's read on the re-check.

    The file list is a function of the head SHA, and the merge loop only
    re-evaluates a PR whose head the refresh just confirmed, so the sweep's read
    is still the right one.
    """
    run_cache = _ACTIVE_RUN_CACHE
    if run_cache is None:
        return list_pr_files(repo, number)
    return run_cache.files(repo, number, head_sha, lambda: list_pr_files(repo, number))


def _inherited_metadata_gap(
    repo: str, path: str, document: Any, error: str, base: str, base_path: str | None = None
) -> bool:
    """Report whether the PR inherited this provenance gap from the base entry rather than introducing it.

    True when the entry exists on ``base`` with the same missing field and the
    PR left ``provenance`` as it was, apart from appending to ``notes``. The base entry is
    read under ``base_path`` when the PR renamed the record: a distance revision
    files the entry under its new slug (CONTRIBUTING.md, "Correcting a distance
    already on the board"), so under ``path`` the base has nothing and the
    revision would pass for a new entry. A contribution to another author's
    entry (a circuit tier, a layout, a lowered circuit distance) passes
    verify/check_authorship.py only if it touches nothing in provenance but an
    appended note, so its author cannot add the field; requiring it would block
    every such PR on an omission the entry's author has to fix. A PR that adds
    the entry, or that changed provenance, is still held to the rule.
    """
    try:
        base_doc = _cached_read_code_document(repo, base_path or path, base)
    except GitHubCLIError:
        return False  # no base entry: the PR adds it
    if not isinstance(base_doc, dict) or not isinstance(document, dict):
        return False
    if metadata_error(base_doc) != error:
        return False
    base_prov = base_doc.get("provenance") if isinstance(base_doc.get("provenance"), dict) else {}
    head_prov = document.get("provenance") if isinstance(document.get("provenance"), dict) else {}
    # The one provenance change the bindings admit from a non-author is an
    # appended sentence in notes (a refutation's credit, a contribution's
    # remark); everything else in provenance has to match the base.
    if {k: v for k, v in base_prov.items() if k != "notes"} != {k: v for k, v in head_prov.items() if k != "notes"}:
        return False
    old_notes, new_notes = str(base_prov.get("notes") or ""), str(head_prov.get("notes") or "")
    return new_notes.startswith(old_notes)


def _circuit_sides(document: Any) -> dict[str, int]:
    """Return {side: d_circ value} of a document's circuit block, empty when it has none."""
    circuit = document.get("circuit") if isinstance(document, dict) else None
    d_circ = circuit.get("d_circ") if isinstance(circuit, dict) else None
    out: dict[str, int] = {}
    for side in ("X", "Z"):
        value = ((d_circ or {}).get(side) or {}).get("value")
        if isinstance(value, int) and not isinstance(value, bool):
            out[side] = value
    return out


def circuit_regression(repo: str, path: str, document: Any, files: list[dict[str, Any]], base: str) -> str | None:
    """Name the side whose circuit fault distance this PR lowers while replacing the circuit.

    verify/check_authorship.py lets an entry's listed author replace its
    circuit with any other, and the gate only checks the new circuit's own
    claim, so on 2026-11-17 two circuit-tier PRs (#5911, #5934) merged with
    d_circ below the committed schedule's. A PR that changes a file under
    circuits/<slug>/ has filed a new circuit; its reading may not fall on any
    side or disappear. A lowered reading on the unchanged circuit is a
    refutation and is left to the refutation binding.
    """
    slug = path[len("codes/") : -len(".json")] if path.startswith("codes/") and path.endswith(".json") else None
    if slug is None:
        return None
    prefix = f"circuits/{slug}/"
    if not any(isinstance(item.get("filename"), str) and item["filename"].startswith(prefix) for item in files):
        return None
    base_path = path
    added = False
    for item in files:
        if item.get("filename") == path:
            if item.get("status") == "added":
                added = True
            elif item.get("status") == "renamed" and isinstance(item.get("previous_filename"), str):
                base_path = item["previous_filename"]
    try:
        base_doc = _cached_read_code_document(repo, base_path, base)
    except GitHubCLIError as exc:
        if added:
            return None  # a new entry: nothing to regress from
        return f"{path}: could not read base entry for circuit comparison ({exc})"
    before, after = _circuit_sides(base_doc), _circuit_sides(document)
    fallen = []
    for side in ("X", "Z"):
        if side not in before:
            continue
        if side not in after:
            fallen.append(f"{side} {before[side]} -> missing")
        elif after[side] < before[side]:
            fallen.append(f"{side} {before[side]} -> {after[side]}")
    if not fallen:
        return None
    return f"{path}: the replacement circuit lowers d_circ ({', '.join(fallen)}); the committed circuit is better"


def _git(*args: str, stdin: bytes | None = None) -> bytes:
    """Run git in this checkout and return stdout, raising on any error."""
    try:
        result = subprocess.run(
            ["git", *args], cwd=_ROOT, input=stdin, capture_output=True, check=False, timeout=GH_TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired as exc:
        raise GitHubCLIError(f"git {args[0]} timed out after {GH_TIMEOUT_SECONDS}s") from exc
    if result.returncode:
        raise GitHubCLIError(f"git {args[0]} failed: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


class Board:
    """The entries on the tip of the base branch, for the frontier rule.

    Read through git, not the REST API: one fetch brings every entry, and
    after a merge the next one brings the difference. Neither the working tree
    nor any ref of this checkout is read or moved. An entry merged by this run
    is kept until the fetched tip has it, in case the remote answers late.
    """

    def __init__(self, repo: str, base: str):
        self.url = f"https://github.com/{repo}.git"
        self.base = base
        self._lock = threading.Lock()
        self._blobs: dict[str, str] = {}  # path -> blob
        self._docs: dict[str, Any] = {}  # blob -> document
        self._merged: dict[str, Any] = {}  # path -> document
        self._merged_at: dict[str, Any] = {}  # path -> when this run merged it
        self._tip = ""

    def _fetch_tip(self) -> str:
        line = _git("ls-remote", "--exit-code", self.url, f"refs/heads/{self.base}").decode()
        sha = line.split()[0]
        _git("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", self.url, sha)
        return sha

    def entries(self) -> dict[str, Any]:
        """Return {path: document} of the board as it is now. Raises when it cannot be read."""
        with self._lock:
            tip = self._fetch_tip()
            listing = _git("ls-tree", "-r", "-z", tip, "--", "codes").decode()
            blobs = {}
            for item in filter(None, listing.split("\0")):
                meta, path = item.split("\t", 1)
                if path.count("/") == 1 and path.endswith(".json"):
                    blobs[path] = meta.split()[2]
            if not blobs:
                raise GitHubCLIError(f"no board entry on {self.base} of {self.url}")
            missing = sorted(set(blobs.values()) - set(self._docs))
            out, at = _git("cat-file", "--batch", stdin="".join(f"{b}\n" for b in missing).encode()), 0
            for blob in missing:
                end = out.index(b"\n", at)
                size = int(out[at:end].split()[2])
                self._docs[blob] = json.loads(out[end + 1 : end + 1 + size])
                at = end + size + 2
            self._blobs, self._tip = blobs, tip
            self._merged = {path: doc for path, doc in self._merged.items() if path not in blobs}
            return {**self._merged, **{path: self._docs[blob] for path, blob in blobs.items()}}

    def note_merged(self, documents: dict[str, Any]) -> None:
        """Count the new entries of a PR this run has just merged."""
        with self._lock:
            self._merged.update(documents)
            now = check_frontier._now()
            self._merged_at.update(dict.fromkeys(documents, now))

    def stacking(self, entries: dict[str, Any]) -> Any:
        """Return check_frontier's rule on stacked claims over `entries`, the board as entries() read it.

        An entry this run merged has stood since it merged; the others since
        the tip's history says (check_frontier.stood_since), and their
        certificates are the tip's.
        """
        tip = self._tip

        def since(slugs: list[str], after: Any) -> dict[str, Any]:
            merged = {s: self._merged_at.get(f"codes/{s}.json") for s in slugs if f"codes/{s}.json" in self._merged}
            rest = [s for s in slugs if s not in merged]
            return {**merged, **check_frontier.stood_since(_ROOT, tip, rest, after)} if rest else merged

        def cert(slug: str) -> Any:
            text = check_frontier._blobs(_ROOT, [f"{tip}:certs/{slug}.json"]).get(f"{tip}:certs/{slug}.json")
            return json.loads(text) if text else None

        return check_frontier.Stacking(_ROOT, tip, lambda slug: entries.get(f"codes/{slug}.json"), cert, since)


def judge_new_entries(board: Board, new: dict[str, Any], removed: list[str]) -> tuple[list[Any], list[Any]]:
    """Return (rows of the entries this PR adds, check_frontier's findings on them) against the board as it is now.

    ``new`` maps each code record the PR adds or edits to its document and
    ``removed`` lists the ones it deletes or renames away. What is a new entry,
    what holds one and the circuit-tier exception are all check_frontier's.
    """
    entries = board.entries()
    old = {path: entries[path] for path in {*new, *removed} if path in entries}
    added, revised, replaced = check_frontier.split_new_and_revised(new, old)

    def row(path: str, doc: Any) -> dict[str, Any]:
        return check_frontier.row_of(doc, os.path.basename(path)[: -len(".json")])

    cands = [row(path, new[path]) for path in added]
    if not cands:
        return [], []
    rows = [row(path, new[path]) for path in revised] + [row(path, old[path]) for path in replaced]
    for path, doc in entries.items():
        if path in new or path in old:
            continue
        n, k, _d, code_type = check_frontier.axes(doc)
        if any(n <= c["n"] and k >= c["k"] and code_type == c["code_type"] for c in cands):
            rows.append(row(path, doc))
    return cands, check_frontier.judge(cands, rows)


def frontier_reason(board: Board, new: dict[str, Any], removed: list[str]) -> str | None:
    """Name the entries that tie or dominate a code this PR adds, by check_frontier's rule."""
    problems = []
    for cand, holders, advances in judge_new_entries(board, new, removed)[1]:
        if advances:
            continue
        ties = [h for h in holders if check_frontier.is_tie(h, cand)]
        named = ", ".join(check_frontier.describe(h) for h in (ties or holders)[:3])
        more = len(ties or holders) - 3
        named += f" and {more} more" if more > 0 else ""
        problems.append(f"codes/{cand['slug']}.json {'ties with' if ties else 'is dominated by'} {named}")
    if not problems:
        return None
    return "does not advance the board as it is now: " + "; ".join(problems)


def stacking_reason(board: Board, new: dict[str, Any], removed: list[str]) -> str | None:
    """Name the entries too young for a distance-only claim of d >= 40 this PR adds, by check_frontier's rule.

    Its green run was judged on the base as it was then: an entry merged since,
    which this claim may beat on d alone, is not under the PR's own paths, so
    the run still reads as current (stale_base_reason). Here the rule is asked
    again, of the board as it is now.
    """
    entries = board.entries()
    old = {path: entries[path] for path in {*new, *removed} if path in entries}
    added, _revised, _replaced = check_frontier.split_new_and_revised(new, old)

    def row(path: str, doc: Any) -> dict[str, Any]:
        return check_frontier.row_of(doc, os.path.basename(path)[: -len(".json")], layout=False)

    cands = [row(path, new[path]) for path in added if int(new[path]["distance"]["d"]) >= check_frontier.STACK_MIN_D]
    if not cands:
        return None
    rows = []
    for path, doc in entries.items():
        n, k, d, code_type = check_frontier.axes(doc)
        if any((n, k, code_type) == (c["n"], c["k"], c["code_type"]) and d < c["d"] for c in cands):
            rows.append(row(path, doc))
    problems = board.stacking(entries).refusals(cands, rows)
    return "stacks on a claim too new to have been checked: " + "; ".join(problems) if problems else None


@dataclass
class Dominated:
    """An open or closed PR whose one new code entries of the base branch strictly beat."""

    number: int
    head_sha: str
    candidate: dict[str, Any]
    by: list[dict[str, Any]]
    claimed: int  # the d the PR claims; the candidate's own d is lower when CI's search refuted that


_REFUTED = re.compile(
    r"REFUTED\s+(?P<path>codes/\S+\.json) \[[^\]\n]*\]: weight-(?P<weight>\d+) logical < claimed distance \d+[^\n]*\n"
    r"[^\n]*?witness = (?P<witness>[\[{][^\n]*)"
)


def _job_log(repo: str, job_id: int) -> str:
    """Return a job's log with its colour codes removed. It is parsed here and never printed."""
    endpoint = f"repos/{repo}/actions/jobs/{job_id}/logs"
    try:
        text = _run_gh(["api", "--allow-escape-sequences", endpoint], retries=GH_MAX_RETRIES)
    except GitHubCLIError as exc:
        if "unknown flag" not in str(exc):
            raise
        text = _run_gh(["api", endpoint], retries=GH_MAX_RETRIES)  # a gh from before the flag returns it as it is
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def refuted_document(repo: str, head_sha: str, path: str, document: dict[str, Any]) -> dict[str, Any] | None:
    """Return the document at the distance CI's search showed, or None when no lighter logical is established.

    The logical comes from the log of the latest failed ``verify`` job on this
    head. A log is only text, so nothing in it is believed: the logical is put
    in the document as the witness of a side, and the document counts only if
    the verifier accepts it.
    """
    runs = [r for r in list_check_runs(repo, head_sha) if r.get("name") == "verify" and r.get("head_sha") == head_sha]
    latest = max(runs, key=lambda r: (str(r.get("started_at") or ""), int(r.get("id") or 0)), default=None)
    if latest is None or latest.get("conclusion") != "failure":
        return None
    best = None
    for m in _REFUTED.finditer(_job_log(repo, int(latest["id"]))):
        weight = int(m["weight"])
        if m["path"] != path or weight >= (best or document)["distance"]["d"]:
            continue
        try:
            witness = ast.literal_eval(m["witness"].strip())
        except (SyntaxError, ValueError):
            continue
        for side in ("X", "Z", "P"):
            if side not in document["distance"]:
                continue
            lowered = copy.deepcopy(document)
            lowered["distance"][side] = {"value": weight, "confidence": "upper_bound", "witness": witness}
            lowered["distance"]["d"] = weight
            if check_frontier.Q.verify(lowered, refute=False)["ok"]:
                best = lowered
                break
    return best


def dominated_pr(repo: str, pr: dict[str, Any], base: str, board: Board) -> Dominated | None:
    """Return why this PR may be closed as dominated, or None when that is not certain.

    The PR must target ``base`` and add exactly one new code and nothing but
    its artifacts, and an entry already on the base branch must be at least as
    good on n, k, d and w and better on one. A tie, a circuit-tier advance, an
    edit or a correction of an entry, and a PR carrying check_frontier's label
    are left to a person. Another open PR never counts. The claimed d is read
    as it stands: a search can only lower it, so a dominated claim stays so.
    When nothing beats the claim but CI refuted it, the code is judged again
    at the weight of the logical CI found, which bounds its distance.
    """
    number = int(pr["number"])
    head_sha = (pr.get("head") or {}).get("sha") or ""
    labels = {str(label.get("name")) for label in pr.get("labels") or []}
    if not head_sha or (pr.get("base") or {}).get("ref") != base or check_frontier.LABEL in labels:
        return None
    files = _cached_pr_files(repo, number, head_sha)
    if strict_new_code_reason(files) is not None:
        return None
    paths = [str(f["filename"]) for f in files if check_frontier.prs_api.is_entry(str(f.get("filename") or ""))]
    if len(paths) != 1:
        return None
    path, document = paths[0], _cached_read_code_document(repo, paths[0], head_sha)

    def beaten(doc: dict[str, Any]) -> Dominated | None:
        cands, found = judge_new_entries(board, {path: doc}, [])
        if len(cands) != 1 or len(found) != 1 or found[0][2]:
            return None
        cand, holders, _advances = found[0]
        if any(check_frontier.is_tie(h, cand) for h in holders):
            return None
        return Dominated(number, head_sha, cand, holders, document["distance"]["d"])

    at_claim = beaten(document)
    if at_claim is not None:
        return at_claim
    lowered = refuted_document(repo, head_sha, path, document)
    return None if lowered is None else beaten(lowered)


CLOSED_MARKER = "qldpc-closed-dominated"
CLOSED_PHRASE = "Closed as dominated by the board"


def closing_comment(found: Dominated, base: str) -> str:
    """Return the comment left on a PR closed as dominated. Every name in it comes from check_frontier's rows."""
    beaten = "\n".join(f"- `{check_frontier.describe(h)}`" for h in found.by[:5])
    more = f"\n- and {len(found.by) - 5} more" if len(found.by) > 5 else ""
    d = found.candidate["d"]
    refuted = (
        f"CI refuted the claimed d = {found.claimed} with a logical of weight {d}, so this code has d <= {d}. The "
        "verifier confirmed that logical.\n\n"
        if d < found.claimed
        else ""
    )
    return (
        f"{CLOSED_PHRASE}: `{check_frontier.describe(found.candidate)}` does not advance its track cell. "
        f"{refuted}These "
        f"entries, already on `{base}`, are at least as good on n, k, d and w and better on one of them:\n\n"
        f"{beaten}{more}\n\n"
        "The code may well be valid; the board keeps only codes that extend its frontier. The claimed distances "
        "are upper bounds, so if a correction lowers these entries until none holds this code, it can be reopened. "
        "If this is a mistake, reply here and a maintainer will look.\n\n"
        f"<!-- {CLOSED_MARKER}:head={found.head_sha}:d={d} -->"
    )


def close_dominated(repo: str, base: str, prs: list[dict[str, Any]], *, apply: bool, max_closes: int) -> int:
    """List the open PRs the board dominates, and with ``apply`` close up to ``max_closes`` of them."""
    board, errors, closed = Board(repo, base), False, 0
    board.entries()  # an unreadable board stops the run here
    for pr in prs:
        if pr.get("draft"):
            continue
        number = pr["number"]
        try:
            found = dominated_pr(repo, pr, base, board)
            if found is None:
                continue
            refuted = f" (claimed {found.claimed}, refuted by CI)" if found.candidate["d"] < found.claimed else ""
            why = f"{check_frontier.describe(found.candidate)}{refuted} is dominated by " + ", ".join(
                check_frontier.describe(h) for h in found.by[:3]
            )
            if not apply:
                print(f"DOMINATED  #{number} {why}")
                continue
            if max_closes and closed >= max_closes:
                print(f"SKIP       #{number} close cap of {max_closes} reached; {why}")
                continue
            # The sweep may be minutes old: read the PR and the board again.
            fresh = _refresh_pr(repo, number)
            same = fresh.get("state") == "open" and (fresh.get("head") or {}).get("sha") == found.head_sha
            found = dominated_pr(repo, fresh, base, board) if same else None
            if found is None:
                print(f"SKIP       #{number} changed since it was read")
                continue
            _run_gh(["pr", "close", str(number), "--repo", repo, "--comment", closing_comment(found, base)])
            closed += 1
            print(f"CLOSED     #{number} {why}")
        except Exception as exc:
            errors = True
            print(f"ERROR      #{number} left open: {exc}")
    return 1 if errors else 0


def list_reopenable(repo: str, base: str) -> int:
    """List the PRs closed by ``close_dominated`` that no entry of the base branch holds any more. Reopens nothing."""
    query = f'repo:{repo} is:pr is:closed is:unmerged in:comments "{CLOSED_PHRASE}"'
    numbers = sorted(
        {int(item["number"]) for item in _api_pages(f"search/issues?{urlencode({'q': query})}", collection="items")}
    )
    board, errors = Board(repo, base), False
    for number in numbers:
        try:
            pr = _refresh_pr(repo, number)
            sha = (pr.get("head") or {}).get("sha") or ""
            marker = re.compile(rf"<!-- {CLOSED_MARKER}:head={re.escape(sha)}:d=(\d+) -->")
            judged = [
                int(m[1])
                for c in list_comments(repo, number)
                if (m := marker.search(str(c.get("body") or "")))
                and _permission(repo, str((c.get("user") or {}).get("login") or "")) in HOLD_PERMISSIONS
            ]
            if not judged or pr.get("state") != "closed" or pr.get("merged_at"):
                continue
            files = _cached_pr_files(repo, number, sha)
            if strict_new_code_reason(files) is not None:
                continue
            paths = [str(f["filename"]) for f in files if check_frontier.prs_api.is_entry(str(f["filename"]))]
            documents = {p: copy.deepcopy(_cached_read_code_document(repo, p, sha)) for p in paths}
            for doc in documents.values():  # at the distance it was closed at: its claim may have been refuted
                doc["distance"]["d"] = min(judged + [doc["distance"]["d"]])
            if frontier_reason(board, documents, []) is None:
                print(f"REOPENABLE #{number} no entry of {base} holds " + ", ".join(sorted(documents)))
        except Exception as exc:
            errors = True
            print(f"ERROR      #{number} could not be read: {exc}")
    print(f"{len(numbers)} PR(s) closed as dominated were read")
    return 1 if errors else 0


@dataclass
class Evaluation:
    number: int
    title: str
    url: str
    head_sha: str
    eligible: bool = False
    reasons: list[str] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    metadata_errors: list[tuple[str, str]] = field(default_factory=list)
    inherited_gaps: list[tuple[str, str]] = field(default_factory=list)
    pr_author: str = ""
    claim_paths: list[str] = field(default_factory=list)
    approvers: list[str] = field(default_factory=list)
    strict_new_code: bool = False
    new_documents: dict[str, Any] = field(default_factory=dict)
    # The read failed with a retryable GitHub error, so the PR was not really
    # read: --watch must not count this as an empty queue.
    api_failed: bool = False


def evaluate_pr(
    repo: str,
    pr: dict[str, Any],
    base: str,
    required_label: str | None = None,
    safe_only: bool = False,
    board: Board | None = None,
) -> Evaluation:
    """Return whether one PR may be merged now, with every reason it may not.

    ``board`` is shared by the PRs of one run, so that each entry is read
    once; without it the PR gets one of its own.
    """
    _code_doc_cache().clear()
    _blob_cache().clear()
    number = int(pr["number"])
    head_sha = (pr.get("head") or {}).get("sha") or ""
    result = Evaluation(
        number=number,
        title=str(pr.get("title") or "(untitled)"),
        url=str(pr.get("html_url") or ""),
        head_sha=head_sha,
        pr_author=str((pr.get("user") or {}).get("login") or ""),
    )
    if pr.get("draft"):
        result.reasons.append("draft PR")
    if not result.pr_author:
        result.reasons.append("missing PR author identity")
    if (pr.get("base") or {}).get("ref") != base:
        result.reasons.append(f"base is not {base}")
    conflict_problem = merge_conflict_reason(pr)
    if conflict_problem:
        result.reasons.append(conflict_problem)
    label_problem = required_label_reason(pr, required_label)
    if label_problem:
        result.reasons.append(label_problem)
    if not head_sha:
        result.reasons.append("missing PR head SHA")
        return result

    try:
        files = _cached_pr_files(repo, number, head_sha)
        result.claim_paths = _claim_paths(files)
        path_problem = out_of_scope_reason(files)
        if path_problem:
            result.reasons.append(path_problem)
        removed_artifacts = removed_code_artifacts(files)
        if removed_artifacts:
            result.reasons.append(
                "removes code board artifact(s) "
                + ", ".join(removed_artifacts)
                + "; auto-merge does not delete board entries or circuit files"
            )
        code_paths = changed_code_paths(files)
        if not code_paths:
            result.reasons.append("no changed code JSON or associated circuit artifacts")
        else:
            # Blocked on scope, but still read every record: a batch PR's author
            # needs the same provenance feedback a single-entry PR gets.
            too_many = too_many_codes_reason(code_paths)
            # A PR that only adds first `locality` blocks to existing entries
            # (a layout sweep) is a bulk submission we do want to merge as one
            # unit, so the one-code-per-PR scope rule does not apply to it.
            if too_many and not all_layout_additions(repo, code_paths, head_sha, base):
                result.reasons.append(too_many)
            added = {item.get("filename") for item in files if item.get("status") == "added"}
            # a distance revision renames the record, so its base entry lives
            # under the name the PR replaced
            renamed_from = {
                item.get("filename"): item.get("previous_filename")
                for item in files
                if item.get("status") == "renamed" and isinstance(item.get("previous_filename"), str)
            }
            for path in code_paths:
                document = _cached_read_code_document(repo, path, head_sha)
                error = metadata_error(document)
                if error:
                    # a record this PR adds declares its own provenance; only a
                    # record that existed on base can have inherited a gap
                    inherited = path not in added and _inherited_metadata_gap(
                        repo, path, document, error, base, base_path=renamed_from.get(path)
                    )
                    if inherited:
                        # The field was already missing on the base entry and
                        # this PR left provenance alone: a contribution to an
                        # existing entry (a circuit tier, a layout, a lowered
                        # claim) whose author verify/check_authorship.py forbids
                        # from editing provenance. The gap is the entry
                        # author's to close and does not block the PR.
                        result.inherited_gaps.append((path, error))
                        result.models.append("(entry predates provenance.model)")
                        provenance = document.get("provenance")
                        authors = provenance.get("authors") if isinstance(provenance, dict) else None
                        if isinstance(authors, list):
                            result.authors.extend(str(a) for a in authors)
                        continue
                    result.metadata_errors.append((path, error))
                    result.reasons.append(f"{path}: {error}")
                    continue
                provenance = document["provenance"]
                model = provenance["model"]
                result.models.extend([model] if isinstance(model, str) else model)
                result.authors.extend(provenance["authors"])
            for path in code_paths:
                head_doc = _cached_read_code_document(repo, path, head_sha)
                regression = circuit_regression(repo, path, head_doc, files, base)
                if regression:
                    result.reasons.append(regression)

        # A review that requests changes blocks the merge until its author
        # approves or it is dismissed, whatever the checks say: the merge is
        # the maintainer's to hold, not only the gate's (PR 9480 merged after
        # CHANGES_REQUESTED).
        reviews = list_reviews(repo, number)
        review_block = changes_requested_reason(reviews)
        if review_block:
            result.reasons.append(review_block)
        if safe_only:
            result.approvers = [
                login
                for login in trusted_approvers(reviews, head_sha)
                if login.casefold() != result.pr_author.casefold()
            ]
            strict_problem = strict_new_code_reason(files)
            result.strict_new_code = strict_problem is None
            if not result.approvers and strict_problem is not None:
                result.reasons.append(
                    "safe-only: needs an APPROVED review from a trusted maintainer on the current head "
                    f"or the strict new-code class ({strict_problem})"
                )

        runs = list_check_runs(repo, head_sha)
        result.reasons.extend(check_failures(runs, head_sha))
        workflow_runs = list_workflow_runs(repo, head_sha)
        result.reasons.extend(workflow_failures(workflow_runs, head_sha))
        if workflow_runs:
            touched_paths = [str(item.get("filename")) for item in files if item.get("filename")]
            stale = stale_base_reason(
                workflow_runs, head_sha, _current_base_sha(repo, base), repo=repo, pr_paths=touched_paths
            )
            if stale:
                result.reasons.append(stale)

        # Last, and only for a PR nothing else blocks: these two cost a read of
        # the thread and of the base branch.
        if not result.reasons:
            held = hold_reason(repo, list_comments(repo, number), head_sha)
            if held:
                result.reasons.append(held)
        if not result.reasons:
            touched = {
                item["filename"]: item
                for item in files
                if check_frontier.prs_api.is_entry(str(item.get("filename") or ""))
            }
            result.new_documents = {
                path: _cached_read_code_document(repo, path, head_sha)
                for path, item in touched.items()
                if item.get("status") != "removed"
            }
            removed = [path for path, item in touched.items() if item.get("status") == "removed"]
            removed += [p for item in touched.values() if (p := item.get("previous_filename"))]
            labels = {str(label.get("name")) for label in pr.get("labels") or []}
            if result.new_documents and check_frontier.LABEL not in labels:
                unmoved = frontier_reason(board or Board(repo, base), result.new_documents, removed)
                if unmoved:
                    result.reasons.append(unmoved)
            if result.new_documents and check_frontier.STACK_LABEL not in labels:
                stacked = stacking_reason(board or Board(repo, base), result.new_documents, removed)
                if stacked:
                    result.reasons.append(stacked)
    except Exception as exc:
        result.reasons.append(f"could not verify PR: {exc}")
        result.api_failed = _is_transient(exc)

    result.eligible = not result.reasons
    return result


def _safe_inline(text: str) -> str:
    """Collapse whitespace and strip backticks from untrusted text in a comment."""
    return " ".join(str(text).split()).replace("`", "'")


def _metadata_marker(head_sha: str) -> str:
    """Identify our auto-comment so one is posted per PR head at most."""
    return f"<!-- merge-eligibility-metadata:{head_sha} -->"


def metadata_only_blocker(result: Evaluation) -> bool:
    """Whether every reason this PR is blocked for is a metadata error."""
    if not result.metadata_errors:
        return False
    metadata_reasons = {f"{path}: {error}" for path, error in result.metadata_errors}
    return all(reason in metadata_reasons for reason in result.reasons)


def metadata_comment_body(result: Evaluation) -> str | None:
    """Build an explanatory comment only for missing/empty model or authors."""
    relevant = [
        (path, error)
        for path, error in result.metadata_errors
        if "provenance.model" in error or "provenance.authors" in error
    ]
    if not relevant:
        return None

    marker = _metadata_marker(result.head_sha)
    lines = [
        "Auto-merge was skipped because this PR is missing required provenance metadata:",
    ]
    for path, error in relevant:
        lines.append(f"- `{_safe_inline(path)}`: `{_safe_inline(error)}`.")
    if any("provenance.model" in error for _, error in relevant):
        lines.append(
            "Set `provenance.model` to the exact model and version that produced the code "
            "(`human` only when a person produced it, never a harness or a bare vendor name); "
            "the model up to the PR author stays as recorded in the candidate."
        )
    if any("provenance.authors" in error for _, error in relevant):
        lines.append(
            "Add one or more non-empty human names or `@handles` to `provenance.authors` "
            "(never a model or harness); the `verify` check validates the author binding."
        )
    lines.extend(("", marker))
    return "\n".join(lines)


def post_metadata_comment(repo: str, result: Evaluation) -> bool:
    """Comment once per PR head when required model/author metadata is missing."""
    body = metadata_comment_body(result)
    if body is None:
        return False
    marker = _metadata_marker(result.head_sha)
    comments = _api_pages(f"repos/{repo}/issues/{result.number}/comments")
    if any(marker in str(comment.get("body") or "") for comment in comments):
        return False
    _run_gh(
        [
            "api",
            "--method",
            "POST",
            f"repos/{repo}/issues/{result.number}/comments",
            "--field",
            f"body={body}",
        ]
    )
    return True


def comment_if_metadata_is_still_missing(
    repo: str,
    base: str,
    result: Evaluation,
    required_label: str | None = None,
    safe_only: bool = False,
) -> bool:
    """Recheck a PR head before commenting on its missing provenance fields."""
    current = _refresh_pr(repo, result.number)
    current_sha = (current.get("head") or {}).get("sha")
    if current.get("state") != "open" or current_sha != result.head_sha:
        return False
    kwargs: dict[str, Any] = {}
    if required_label:
        kwargs["required_label"] = required_label
    if safe_only:
        kwargs["safe_only"] = True
    current_result = evaluate_pr(repo, current, base, **kwargs)
    if not current_result.metadata_errors or not metadata_only_blocker(current_result):
        return False
    return post_metadata_comment(repo, current_result)


def block_overlapping_prs(evaluations: list[Evaluation]) -> None:
    """Fail closed when eligible PRs touch the same underlying code record."""
    owners: dict[str, list[Evaluation]] = {}
    for result in evaluations:
        if result.eligible:
            for path in result.claim_paths:
                owners.setdefault(path, []).append(result)

    for path, results in owners.items():
        if len(results) < 2:
            continue
        numbers = sorted(result.number for result in results)
        for result in results:
            others = [number for number in numbers if number != result.number]
            result.reasons.append(
                f"overlaps code record {path} with PR(s) " + ", ".join(f"#{number}" for number in others)
            )
            result.eligible = False


def _refresh_pr(repo: str, number: int) -> dict[str, Any]:
    payload = _api_json(f"repos/{repo}/pulls/{number}")
    if not isinstance(payload, dict):
        raise GitHubCLIError(f"GitHub returned invalid PR data for #{number}")
    return payload


def merge_pr(repo: str, number: int, head_sha: str) -> None:
    _run_gh(
        [
            "pr",
            "merge",
            str(number),
            "--repo",
            repo,
            "--squash",
            "--match-head-commit",
            head_sha,
        ]
    )


def _format_result(result: Evaluation, action: str) -> str:
    status = "ELIGIBLE" if result.eligible else "BLOCKED"
    if result.reasons:
        details = "; ".join(result.reasons)
    else:
        models = ", ".join(sorted(set(result.models)))
        authors = ", ".join(sorted(set(result.authors)))
        details = f"PR author=@{result.pr_author}; model={models}; authors={authors}"
        if result.inherited_gaps:
            details += "; inherited gap: " + ", ".join(f"{p} ({e})" for p, e in result.inherited_gaps)
        if result.strict_new_code:
            details += "; strict new-code"
        if result.approvers:
            details += "; approved by " + ", ".join(f"@{login}" for login in sorted(result.approvers))
    return f"{action:<10} {status:<8} #{result.number} {result.title} — {details}"


def evaluation_payload(result: Evaluation) -> dict[str, Any]:
    """Return the JSON-serializable audit record for one PR evaluation."""
    return {
        "number": result.number,
        "title": result.title,
        "url": result.url,
        "head_sha": result.head_sha,
        "eligible": result.eligible,
        "reasons": list(result.reasons),
        "models": list(result.models),
        "authors": list(result.authors),
        "pr_author": result.pr_author,
        "claim_paths": list(result.claim_paths),
        "metadata_errors": [{"path": path, "error": error} for path, error in result.metadata_errors],
        "inherited_gaps": [{"path": path, "error": error} for path, error in result.inherited_gaps],
        "approvers": list(result.approvers),
        "strict_new_code": result.strict_new_code,
    }


@contextmanager
def _single_instance_lock(repo: str):
    """Hold an exclusive per-repo lock so overlapping cron runs cannot race."""
    safe = "".join(ch if ch.isalnum() else "_" for ch in repo)[:80]
    path = os.path.join(tempfile.gettempdir(), f"qldpc-merge-eligible-{safe}.lock")
    handle = open(path, "a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise GitHubCLIError(f"another merge_eligible_prs run is already active ({path})") from exc
    try:
        yield path
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


@dataclass(frozen=True)
class Sweep:
    """What one sweep did, for the --watch loop.

    ``merged`` is the number of PRs it merged. ``api_failed`` counts the
    evaluations that could not read because a GitHub call failed with a
    retryable error (a rate limit, a timeout, a 5xx): a sweep that read nothing
    is not a drained queue.
    """

    exit_code: int
    merged: int = 0
    api_failed: int = 0


def _run(args: argparse.Namespace) -> int:
    """One command: a single sweep, or repeated sweeps under --watch."""
    if args.watch:
        return _watch(args)
    return _sweep(args).exit_code


def _sweep(args: argparse.Namespace) -> Sweep:
    """List the open PRs and act on them once."""
    global _ACTIVE_RUN_CACHE  # noqa: PLW0603 - one cache per sweep, shared by the sweep and the merge loop
    if args.list_reopenable:
        return Sweep(exit_code=list_reopenable(args.repo, args.base))
    try:
        prs = list_open_prs(args.repo, args.base)
    except GitHubCLIError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return Sweep(exit_code=2, api_failed=1 if _is_transient(exc) else 0)

    if args.close_dominated or args.list_dominated:
        code = close_dominated(args.repo, args.base, prs, apply=args.close_dominated, max_closes=args.max_closes)
        return Sweep(exit_code=code)

    _ACTIVE_RUN_CACHE = RunCache()
    try:
        return _evaluate_and_merge(args, prs)
    finally:
        _ACTIVE_RUN_CACHE = None


def _watch(args: argparse.Namespace) -> int:
    """Sweep repeatedly until the queue looks idle or a cap is reached.

    A sweep that merges nothing does not end the run on its own: the queue is
    refilled while checks finish, so the loop waits ``--idle-sleep`` seconds and
    stops only after ``--stall-limit`` consecutive clean empty sweeps. A sweep
    whose reads failed with a retryable GitHub error read nothing, so it is not
    counted as empty: the loop backs off ``--error-sleep`` seconds and gives up
    only after ``--error-limit`` consecutive failed sweeps. ``--max-passes``
    bounds the loop either way.
    """
    total = 0
    stall = 0
    failures = 0
    passes = 0
    exit_code = 0
    while True:
        passes += 1
        sweep = _sweep(args)
        exit_code = max(exit_code, sweep.exit_code)
        total += sweep.merged
        stamp = time.strftime("%H:%M:%S", time.gmtime())
        print(f"[{stamp}] pass {passes}: merged {sweep.merged} (total {total})")
        if sweep.merged:
            stall = 0
            failures = 0
        elif sweep.api_failed:
            # The sweep could not read the queue, so it is not empty evidence.
            stall = 0
            failures += 1
        else:
            failures = 0
            stall += 1

        if args.stall_limit and stall >= args.stall_limit:
            print(f"[{stamp}] {stall} consecutive empty passes; stopping")
            break
        if args.error_limit and failures >= args.error_limit:
            print(f"[{stamp}] {failures} consecutive passes could not read the queue; stopping")
            exit_code = max(exit_code, 1)
            break
        if args.max_passes and passes >= args.max_passes:
            print(f"[{stamp}] reached the {args.max_passes}-pass cap; stopping")
            break

        if sweep.api_failed:
            print(
                f"[{stamp}] pass hit {sweep.api_failed} transient read failure(s); "
                f"backing off {args.error_sleep}s ({failures}/{args.error_limit or 'inf'})"
            )
            time.sleep(args.error_sleep)
        elif stall:
            limit = args.stall_limit or "inf"
            print(f"[{stamp}] empty pass ({stall}/{limit}); waiting {args.idle_sleep}s for CI")
            time.sleep(args.idle_sleep)
    print(f"total merged: {total}")
    return exit_code


def _forget_base() -> None:
    """Drop the cached base tip so the next read is current (after a merge)."""
    cache = _ACTIVE_RUN_CACHE
    if cache is not None:
        cache.forget_base()


def _evaluate_and_merge(args: argparse.Namespace, prs: list[dict[str, Any]]) -> Sweep:
    """Evaluate one sweep and merge the eligible PRs."""
    overall_error = False
    api_failed = 0
    board = Board(args.repo, args.base)
    evaluations: list[Evaluation] = []
    events: list[dict[str, Any]] = []

    # Drafts are reported (and skipped) up front so the parallel evaluation
    # below only handles PRs that actually need API work.
    for pr in prs:
        if pr.get("draft"):
            number = pr.get("number", "?")
            print(f"SKIP       BLOCKED  #{number} draft PR")
            events.append(
                {
                    "number": pr.get("number"),
                    "action": "SKIP",
                    "status": "BLOCKED",
                    "eligible": False,
                    "reasons": ["draft PR"],
                }
            )

    non_draft_prs = [pr for pr in prs if not pr.get("draft")]

    def _safe_evaluate(pr: dict[str, Any]) -> tuple[str, Any]:
        try:
            result = evaluate_pr(
                args.repo,
                pr,
                args.base,
                required_label=args.require_label,
                safe_only=args.safe_only,
                board=board,
            )
            return ("ok", result)
        except Exception as exc:
            return ("error", exc)

    if non_draft_prs:
        max_workers = min(args.workers, len(non_draft_prs))
        max_workers = max(max_workers, 1)
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            outcomes = list(executor.map(_safe_evaluate, non_draft_prs))
        for pr, outcome in zip(non_draft_prs, outcomes):
            if outcome[0] == "ok":
                evaluations.append(outcome[1])
            else:
                overall_error = True
                if _is_transient(outcome[1]):
                    api_failed += 1
                print(f"ERROR      BLOCKED  #{pr.get('number', '?')} could not verify PR: {outcome[1]}")
                events.append(
                    {
                        "number": pr.get("number"),
                        "action": "ERROR",
                        "status": "BLOCKED",
                        "eligible": False,
                        "reasons": [f"could not verify PR: {outcome[1]}"],
                    }
                )

    block_overlapping_prs(evaluations)
    # The sweep shared one read of the base tip; the re-check in the loop below
    # must compare against the base as it is then, so drop it now.
    _forget_base()
    merged = 0
    for result in evaluations:
        if not result.eligible or not args.merge:
            action = "REPORT" if not args.merge else "SKIP"
            if args.merge and args.comment and metadata_only_blocker(result):
                try:
                    posted = comment_if_metadata_is_still_missing(
                        args.repo,
                        args.base,
                        result,
                        required_label=args.require_label,
                        safe_only=args.safe_only,
                    )
                    if posted:
                        print(f"COMMENTED  BLOCKED  #{result.number} missing provenance metadata")
                        events.append(
                            {
                                "number": result.number,
                                "action": "COMMENTED",
                                "status": "BLOCKED",
                                "eligible": False,
                                "reasons": list(result.reasons),
                            }
                        )
                except Exception as exc:
                    overall_error = True
                    print(f"ERROR      BLOCKED  #{result.number} metadata comment failed: {exc}")
                    events.append(
                        {
                            "number": result.number,
                            "action": "ERROR",
                            "status": "BLOCKED",
                            "eligible": False,
                            "reasons": [f"metadata comment failed: {exc}"],
                        }
                    )
            print(_format_result(result, action))
            events.append(
                {
                    "number": result.number,
                    "action": action,
                    "status": "ELIGIBLE" if result.eligible else "BLOCKED",
                    "eligible": result.eligible,
                    "reasons": list(result.reasons),
                    "head_sha": result.head_sha,
                }
            )
            continue

        if args.max_merges and merged >= args.max_merges:
            print(f"SKIP       BLOCKED  #{result.number} merge cap of {args.max_merges} reached; queued for next run")
            events.append(
                {
                    "number": result.number,
                    "action": "SKIP",
                    "status": "BLOCKED",
                    "eligible": True,
                    "reasons": [f"merge cap of {args.max_merges} reached"],
                    "head_sha": result.head_sha,
                }
            )
            continue

        try:
            refreshed = _refresh_pr(args.repo, result.number)
            refreshed_sha = (refreshed.get("head") or {}).get("sha")
            if refreshed_sha != result.head_sha or refreshed.get("state") != "open":
                print(f"SKIP       BLOCKED  #{result.number} PR changed or closed during evaluation")
                events.append(
                    {
                        "number": result.number,
                        "action": "SKIP",
                        "status": "BLOCKED",
                        "eligible": False,
                        "reasons": ["PR changed or closed during evaluation"],
                        "head_sha": result.head_sha,
                    }
                )
                continue
            refreshed_result = evaluate_pr(
                args.repo,
                refreshed,
                args.base,
                required_label=args.require_label,
                safe_only=args.safe_only,
                board=board,
            )
            if not refreshed_result.eligible:
                if args.comment and metadata_only_blocker(refreshed_result):
                    posted = post_metadata_comment(args.repo, refreshed_result)
                    if posted:
                        print(f"COMMENTED  BLOCKED  #{result.number} missing provenance metadata")
                        events.append(
                            {
                                "number": result.number,
                                "action": "COMMENTED",
                                "status": "BLOCKED",
                                "eligible": False,
                                "reasons": list(refreshed_result.reasons),
                                "head_sha": refreshed_result.head_sha,
                            }
                        )
                print(_format_result(refreshed_result, "SKIP"))
                events.append(
                    {
                        "number": refreshed_result.number,
                        "action": "SKIP",
                        "status": "BLOCKED",
                        "eligible": False,
                        "reasons": list(refreshed_result.reasons),
                        "head_sha": refreshed_result.head_sha,
                    }
                )
                continue
            merge_pr(args.repo, result.number, result.head_sha)
            board.note_merged(refreshed_result.new_documents)
            _forget_base()
            merged += 1
            print(_format_result(result, "MERGED"))
            events.append(
                {
                    "number": result.number,
                    "action": "MERGED",
                    "status": "MERGED",
                    "eligible": True,
                    "reasons": [],
                    "head_sha": result.head_sha,
                    "metadata": evaluation_payload(result),
                }
            )
        except Exception as exc:
            overall_error = True
            print(f"ERROR      BLOCKED  #{result.number} merge failed: {exc}")
            events.append(
                {
                    "number": result.number,
                    "action": "ERROR",
                    "status": "BLOCKED",
                    "eligible": False,
                    "reasons": [f"merge failed: {exc}"],
                    "head_sha": result.head_sha,
                }
            )

    if args.json_out:
        report = {
            "repo": args.repo,
            "base": args.base,
            "mode": "merge" if args.merge else "report",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "max_merges": args.max_merges,
            "require_label": args.require_label,
            "safe_only": args.safe_only,
            "overall_error": overall_error,
            "evaluations": [evaluation_payload(result) for result in evaluations],
            "events": events,
        }
        try:
            with open(args.json_out, "w", encoding="utf-8") as handle:
                json.dump(report, handle, indent=2, sort_keys=True)
                handle.write("\n")
        except OSError as exc:
            overall_error = True
            print(f"error: could not write JSON report {args.json_out}: {exc}", file=sys.stderr)

    api_failed += sum(1 for evaluation in evaluations if evaluation.api_failed)
    return Sweep(exit_code=1 if overall_error else 0, merged=merged, api_failed=api_failed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Maintainer tool: report eligible code PRs. Report-only unless --merge is "
            "given; the current head needs verify, self-tests-summary, and pr-checks (or the checks it "
            "replaced) green, and no failed or unfinished workflow."
        )
    )
    parser.add_argument("--repo", default=DEFAULT_REPO, help="GitHub owner/repo")
    parser.add_argument("--base", default=DEFAULT_BASE, help="target branch (default: main)")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--merge", action="store_true", help="squash-merge eligible PRs")
    action.add_argument("--dry-run", action="store_true", help="report only (the default)")
    action.add_argument(
        "--list-dominated", action="store_true", help="list the open PRs whose new code the board dominates"
    )
    action.add_argument(
        "--close-dominated",
        action="store_true",
        help="close them, each with a comment naming the entries that dominate it; never a tie, never because "
        "of another open PR",
    )
    action.add_argument(
        "--list-reopenable",
        action="store_true",
        help="list the PRs closed that way that no entry holds any more, after a distance correction",
    )
    parser.add_argument(
        "--comment",
        action="store_true",
        help="post metadata comments on blocked PRs (only with --merge)",
    )
    parser.add_argument(
        "--max-merges",
        type=int,
        default=DEFAULT_MAX_MERGES,
        metavar="N",
        help=f"stop after N merges in one run (default: {DEFAULT_MAX_MERGES}; 0 = unlimited)",
    )
    parser.add_argument(
        "--max-closes",
        type=int,
        default=DEFAULT_MAX_CLOSES,
        metavar="N",
        help=f"with --close-dominated, stop after N (default: {DEFAULT_MAX_CLOSES}; 0 = unlimited)",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="sweep repeatedly, waiting out empty passes and backing off on failed reads, until "
        "--stall-limit consecutive passes merge nothing, --error-limit passes cannot read the queue, "
        "or --max-passes is reached (default: one sweep)",
    )
    parser.add_argument(
        "--stall-limit",
        type=int,
        default=DEFAULT_STALL_LIMIT,
        metavar="N",
        help=f"in --watch mode, stop after N consecutive passes that merge nothing "
        f"(default: {DEFAULT_STALL_LIMIT}; 0 = never stop on emptiness)",
    )
    parser.add_argument(
        "--idle-sleep",
        type=int,
        default=DEFAULT_IDLE_SLEEP,
        metavar="SECONDS",
        help=f"in --watch mode, wait SECONDS after an empty pass before the next (default: {DEFAULT_IDLE_SLEEP})",
    )
    parser.add_argument(
        "--max-passes",
        type=int,
        default=0,
        metavar="N",
        help="in --watch mode, stop after N passes (default: 0 = no pass cap)",
    )
    parser.add_argument(
        "--error-sleep",
        type=int,
        default=DEFAULT_ERROR_SLEEP,
        metavar="SECONDS",
        help=f"in --watch mode, wait SECONDS after a pass whose reads failed with a retryable GitHub "
        f"error (a rate limit, a timeout, a 5xx) before the next (default: {DEFAULT_ERROR_SLEEP})",
    )
    parser.add_argument(
        "--error-limit",
        type=int,
        default=DEFAULT_ERROR_LIMIT,
        metavar="N",
        help=f"in --watch mode, stop after N consecutive passes that could not read the queue "
        f"(default: {DEFAULT_ERROR_LIMIT}; 0 = never stop on read failures)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_MAX_WORKERS,
        metavar="N",
        help=f"open PRs evaluated concurrently (default: {DEFAULT_MAX_WORKERS})",
    )
    parser.add_argument(
        "--safe-only",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="only merge PRs with a trusted maintainer APPROVED review on the current head "
        "or in the strict new-code class (default: on; --no-safe-only accepts the legacy broad eligibility)",
    )
    parser.add_argument(
        "--require-label",
        default=None,
        metavar="LABEL",
        help="only merge PRs carrying this label",
    )
    parser.add_argument(
        "--json-out",
        default=None,
        metavar="PATH",
        help="write a machine-readable JSON audit report to PATH",
    )
    args = parser.parse_args(argv)
    if args.max_merges < 0:
        parser.error("--max-merges must be >= 0")
    if args.max_closes < 0:
        parser.error("--max-closes must be >= 0")
    if args.workers < 1:
        parser.error("--workers must be >= 1")
    if args.stall_limit < 0:
        parser.error("--stall-limit must be >= 0")
    if args.idle_sleep < 0:
        parser.error("--idle-sleep must be >= 0")
    if args.max_passes < 0:
        parser.error("--max-passes must be >= 0")
    if args.error_sleep < 0:
        parser.error("--error-sleep must be >= 0")
    if args.error_limit < 0:
        parser.error("--error-limit must be >= 0")
    if args.watch and not args.stall_limit and not args.max_passes:
        parser.error("--watch needs --stall-limit or --max-passes to stop")
    if args.watch and (args.list_dominated or args.close_dominated or args.list_reopenable):
        parser.error(
            "--watch sweeps the merge/report queue; it does not combine with --list-dominated, "
            "--close-dominated or --list-reopenable"
        )
    try:
        with _single_instance_lock(args.repo):
            return _run(args)
    except GitHubCLIError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
