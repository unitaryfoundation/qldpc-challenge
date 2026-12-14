#!/usr/bin/env python3
"""Post or update the deterministic diagnosis comment on a submission PR.

This is the trusted half of issue #9011 (WS4b). It runs only from a
``workflow_run`` workflow on the default branch (``main``): it never checks
out or executes a pull request's head commit. Its inputs are GitHub Actions
metadata supplied through the environment, the uploaded
``verification-receipts-<pr>`` artifacts, and failed-job logs, all read with
the ``gh`` CLI. The only repository code it executes is
``cli/diagnose_pr_failure.py`` from this (``main``) checkout, invoked as a
subprocess; that script sanitizes untrusted HTML and neutralizes bare
``@mentions`` in the text it renders.

Idempotency: the rendered diagnosis carries the
``<!-- qldpc-pr-diagnosis:head=<sha> -->`` marker. This script keeps a single
such comment per pull request -- authored by ``github-actions[bot]`` -- and
edits it in place on re-runs (including a new head SHA), instead of adding a
new comment per run. When both workflows complete successfully at a later
head, an existing diagnosis is edited in place to say the failures at the
earlier head are resolved.

Environment (set by ``.github/workflows/pr-diagnosis.yml`` from the
``workflow_run`` payload, never interpolated into a shell command):

- ``GH_TOKEN``: the workflow token (``contents: read``,
  ``pull-requests: write``, ``actions: read``).
- ``QLDPC_REPO``: ``owner/repo`` of the base repository.
- ``QLDPC_HEAD_SHA``: head SHA of the completed ``verify``/``pr-checks`` run.
- ``QLDPC_TRIGGER_WORKFLOW``: name of the workflow that completed.
- ``QLDPC_TRIGGER_CONCLUSION``: ``success`` or ``failure`` conclusion.
- ``QLDPC_PULL_REQUESTS_JSON``: JSON array from
  ``workflow_run.pull_requests`` (empty for most fork PRs; see
  :func:`pick_pr_number` for the fallback).

Failed runs of *both* workflows at this head SHA are aggregated, because the
two complete at very different times: the first diagnosis posts what is
known, and the second completion updates the same comment with the rest.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

MARKER_PREFIX = "<!-- qldpc-pr-diagnosis:head="
BOT_LOGIN = "github-actions[bot]"
TARGET_WORKFLOWS = ("verify", "pr-checks")
DIAGNOSE_RELPATH = Path("cli") / "diagnose_pr_failure.py"

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_LOG_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T[^\s]+\s")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

MAX_BODY_CHARS = 60_000  # comfortably below GitHub's 65,536-char comment cap
MAX_LOG_CHARS = 16_000_000  # per workflow; head and tail are both kept (see bound_log)
_MAX_RECEIPT_BYTES = 10_000_000


class GhError(RuntimeError):
    """A ``gh`` invocation failed."""


def _run(cmd: list[str], *, stdout_path: Path | None = None) -> tuple[int, str, str]:
    if stdout_path is not None:
        with open(stdout_path, "wb") as fh:
            proc = subprocess.run(cmd, stdout=fh, stderr=subprocess.PIPE, check=False)
        return proc.returncode, "", proc.stderr.decode("utf-8", errors="replace")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return proc.returncode, proc.stdout, proc.stderr


def gh_text(args: list[str]) -> str:
    rc, out, err = _run(["gh", *args])
    if rc != 0:
        raise GhError(f"gh {' '.join(args[:4])} failed ({rc}): {err.strip()[:500]}")
    return out


def gh_json(args: list[str]) -> Any:
    out = gh_text(args)
    try:
        return json.loads(out)
    except ValueError as e:
        raise GhError(f"gh {' '.join(args[:4])} returned invalid JSON: {e}") from e


def _paged_list(endpoint: str, *, key: str | None = None, max_pages: int = 100) -> list[dict[str, Any]]:
    """Collect a paginated list endpoint (or its ``key``) via ``gh api``."""
    items: list[dict[str, Any]] = []
    sep = "&" if "?" in endpoint else "?"
    for page in range(1, max_pages + 1):
        data = gh_json(["api", f"{endpoint}{sep}per_page=100&page={page}"])
        if key is not None:
            if not isinstance(data, dict):
                raise GhError(f"unexpected response shape for {endpoint}")
            batch = data.get(key) or []
            total = data.get("total_count")
        else:
            if not isinstance(data, list):
                raise GhError(f"unexpected response shape for {endpoint}")
            batch = data
            total = None
        items.extend(batch)
        if not batch or len(batch) < 100 or (total is not None and len(items) >= total):
            break
    return items


def pick_pr_number(payload_prs: Any, open_prs: list[dict[str, Any]], head_sha: str) -> int | None:
    """Choose the open PR whose head is ``head_sha`` (smallest number wins).

    ``workflow_run.pull_requests`` covers same-repository PRs but is empty
    for fork PRs, and ``GET /commits/{sha}/pulls`` is empty when the head
    commit exists only in the fork (verified against PR #10754), so the
    fallback is the open-PR list filtered by ``head.sha``.
    """

    def _matches(pr: Any) -> bool:
        return (
            isinstance(pr, dict)
            and isinstance(pr.get("number"), int)
            and isinstance(pr.get("head"), dict)
            and str(pr["head"].get("sha", "")).lower() == head_sha
        )

    numbers: list[int] = []
    if isinstance(payload_prs, list):
        numbers.extend(pr["number"] for pr in payload_prs if _matches(pr))
    if not numbers:
        numbers.extend(pr["number"] for pr in open_prs if _matches(pr))
    return min(numbers) if numbers else None


def select_target_runs(runs: list[dict[str, Any]], head_sha: str) -> list[dict[str, Any]]:
    """``verify``/``pr-checks`` pull-request runs at this head, by run id."""
    selected: dict[int, dict[str, Any]] = {}
    for run in runs:
        if not isinstance(run, dict):
            continue
        run_id = run.get("id")
        if (
            run.get("name") in TARGET_WORKFLOWS
            and run.get("event") == "pull_request"
            and str(run.get("head_sha", "")).lower() == head_sha
            and isinstance(run_id, int)
        ):
            selected.setdefault(run_id, run)
    return [selected[run_id] for run_id in sorted(selected)]


def select_failed_runs(runs: list[dict[str, Any]], head_sha: str) -> list[dict[str, Any]]:
    """Failed ``verify``/``pr-checks`` pull-request runs at this head, by run id."""
    return [run for run in select_target_runs(runs, head_sha) if run.get("conclusion") == "failure"]


def _run_pending(run: dict[str, Any]) -> bool:
    """Whether a workflow run has not finished yet (status or conclusion unset)."""
    status = run.get("status")
    if status is not None and status != "completed":
        return True
    return run.get("conclusion") in (None, "")


def clean_log(text: str) -> str:
    """Strip the GitHub log timestamp prefix, BOM and ANSI codes from a job log.

    ``GET /actions/jobs/{id}/logs`` prefixes every line with an ISO timestamp
    (``2026-12-12T17:04:30.1255090Z <line>``), which would defeat the anchored
    patterns in ``cli/diagnose_pr_failure.py``; removing it restores the raw
    step output those patterns were written against.
    """
    if text.startswith("\ufeff"):
        text = text[1:]
    out = []
    for line in text.splitlines():
        cleaned = _LOG_TIMESTAMP_RE.sub("", _ANSI_RE.sub("", line), count=1)
        out.append(cleaned)
    return "\n".join(out) + ("\n" if out else "")


def bound_log(text: str, *, max_chars: int = MAX_LOG_CHARS) -> str:
    """Bound a log's size, keeping its head (early failures) and tail (the gate)."""
    if len(text) <= max_chars:
        return text
    head = text[: max_chars // 4]
    tail = text[-(max_chars - max_chars // 4) :]
    return head + "\n[... log trimmed by verify/pr_diagnosis_comment.py ...]\n" + tail


def find_diagnosis_comment(comments: list[dict[str, Any]], head_sha: str) -> int | None:
    """Id of the existing bot diagnosis comment to update, if any.

    The comment carrying this head's exact marker wins; otherwise any bot
    comment carrying the marker prefix (an earlier head) is reused, so a PR
    keeps exactly one diagnosis comment. Human comments are never edited,
    even if they quote the marker.
    """

    def _bot_ids(predicate) -> list[int]:
        return [
            c["id"]
            for c in comments
            if isinstance(c, dict)
            and isinstance(c.get("id"), int)
            and (c.get("user") or {}).get("login") == BOT_LOGIN
            and predicate(c.get("body") or "")
        ]

    exact_ids = _bot_ids(lambda body: f"{MARKER_PREFIX}{head_sha} -->" in body)
    if exact_ids:
        return max(exact_ids)
    any_ids = _bot_ids(lambda body: MARKER_PREFIX in body)
    return max(any_ids) if any_ids else None


def marker_head(body: str) -> str | None:
    """Return the head value recorded in a diagnosis marker, if any."""
    start = body.find(MARKER_PREFIX)
    if start < 0:
        return None
    end = body.find(" -->", start)
    if end < 0:
        return None
    value = body[start + len(MARKER_PREFIX) : end].strip()
    return value or None


def resolved_markdown(*, head_sha: str, previous_head: str | None) -> str:
    """Markdown body replacing a stale failure diagnosis once checks pass."""
    lines = [
        f"{MARKER_PREFIX}{head_sha} -->",
        "### Submission diagnostic resolved",
        "",
    ]
    if previous_head and previous_head != head_sha and re.fullmatch(r"[0-9A-Za-z._-]{1,40}", previous_head):
        lines.append(
            f"The failure diagnosis for commit `{previous_head[:12]}` is resolved: "
            f"no `verify` or `pr-checks` failure remains for commit `{head_sha[:12]}`."
        )
    else:
        lines.append(
            f"No `verify` or `pr-checks` failure remains for commit `{head_sha[:12]}`; "
            "the earlier failure diagnosis is resolved."
        )
    lines.extend(
        [
            "",
            "If a later commit fails, this comment will be updated with a new diagnosis.",
        ]
    )
    return "\n".join(lines) + "\n"


def failed_run_footer(repo: str, runs: list[dict[str, Any]]) -> str:
    """Markdown list linking the failed runs (ids and names are validated)."""
    lines = []
    for run in runs:
        lines.append(f"- [{run['name']} run {run['id']}](https://github.com/{repo}/actions/runs/{run['id']})")
    return "\n".join(lines)


def cap_body(body: str, *, limit: int = MAX_BODY_CHARS) -> str:
    if len(body) <= limit:
        return body
    cut = body.rfind("\n", 0, limit)
    return (
        body[: cut if cut > 0 else limit]
        + "\n\n_(diagnosis truncated; run `./qldpc preflight` locally for the full list.)_\n"
    )


def _copy_receipts(src_dir: Path, dst_dir: Path) -> int:
    """Copy receipt JSONs (regular files only, size-capped) into a combined dir."""
    count = 0
    if not src_dir.is_dir():
        return 0
    for path in sorted(src_dir.rglob("*.json")):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_RECEIPT_BYTES:
            continue
        target = dst_dir / path.relative_to(src_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        count += 1
    return count


def _collect_logs(repo: str, runs: list[dict[str, Any]], pr_number: int, work: Path) -> tuple[str, str, Path]:
    """Download failed-job logs and verify receipts for every failed run.

    Returns ``(gate_log, pr_checks_log, combined_receipts_dir)``.
    """
    gate_chunks: list[str] = []
    pr_chunks: list[str] = []
    receipts_dir = work / "receipts"
    receipts_dir.mkdir(parents=True, exist_ok=True)
    for run in runs:
        run_id = run["id"]
        jobs = _paged_list(f"repos/{repo}/actions/runs/{run_id}/jobs", key="jobs")
        for job in jobs:
            if job.get("conclusion") != "failure" or not isinstance(job.get("id"), int):
                continue
            raw_path = work / f"job-{job['id']}.log"
            rc, _, err = _run(["gh", "api", f"repos/{repo}/actions/jobs/{job['id']}/logs"], stdout_path=raw_path)
            if rc != 0:
                print(f"::warning::could not read logs for job {job['id']}: {err.strip()[:300]}", file=sys.stderr)
                continue
            text = clean_log(raw_path.read_text(encoding="utf-8", errors="replace"))
            (gate_chunks if run["name"] == "verify" else pr_chunks).append(text)
        if run["name"] == "verify":
            artifact = f"verification-receipts-{pr_number}"
            dest = work / f"receipts-run-{run_id}"
            rc, _, err = _run(["gh", "run", "download", str(run_id), "--repo", repo, "-n", artifact, "-D", str(dest)])
            if rc != 0:
                print(f"::warning::no {artifact} artifact for run {run_id}: {err.strip()[:300]}", file=sys.stderr)
                continue
            _copy_receipts(dest, receipts_dir / str(run_id))
    return bound_log("\n".join(gate_chunks)), bound_log("\n".join(pr_chunks)), receipts_dir


def _run_diagnose(root: Path, *, head_sha: str, gate_log: Path, pr_checks_log: Path, receipts_dir: Path | None) -> str:
    cmd = [sys.executable, str(root / DIAGNOSE_RELPATH), "--head-sha", head_sha, "--gate-log", str(gate_log)]
    if pr_checks_log.read_text(encoding="utf-8", errors="replace").strip():
        cmd += ["--pr-checks-log", str(pr_checks_log)]
    if receipts_dir is not None and any(receipts_dir.rglob("*.json")):
        rc, out, err = _run([*cmd, "--receipt-dir", str(receipts_dir)])
        if rc == 0:
            return out
        # A malformed (untrusted) receipt must not lose the log-based diagnosis.
        print(f"::warning::diagnose failed with receipts ({err.strip()[:300]}); retrying without them", file=sys.stderr)
    rc, out, err = _run(cmd)
    if rc != 0:
        raise GhError(f"cli/diagnose_pr_failure.py failed ({rc}): {err.strip()[:500]}")
    return out


def _upsert_comment(repo: str, pr_number: int, existing_id: int | None, body: str, work: Path) -> str:
    payload_path = work / "comment.json"
    payload_path.write_text(json.dumps({"body": body}), encoding="utf-8")
    if existing_id is not None:
        result = gh_json(
            ["api", f"repos/{repo}/issues/comments/{existing_id}", "-X", "PATCH", "--input", str(payload_path)]
        )
        return f"updated diagnosis comment {result.get('html_url', existing_id)}"
    result = gh_json(["api", f"repos/{repo}/issues/{pr_number}/comments", "-X", "POST", "--input", str(payload_path)])
    return f"posted diagnosis comment {result.get('html_url', '')}"


def _resolve_existing_comment(*, repo: str, pr_number: int, head_sha: str, runs: list[dict[str, Any]]) -> int:
    """Edit an existing bot diagnosis to report the earlier failures resolved."""
    target_runs = select_target_runs(runs, head_sha)
    if any(run.get("conclusion") == "failure" for run in target_runs):
        print(f"::warning::failed verify/pr-checks run(s) remain at {head_sha}; leaving the diagnosis in place")
        return 0
    if any(_run_pending(run) for run in target_runs):
        print(f"::warning::verify/pr-checks still running at {head_sha}; not resolving yet")
        return 0
    if not target_runs or not any(run.get("conclusion") == "success" for run in target_runs):
        print(f"::warning::no completed successful verify/pr-checks run at {head_sha}; not resolving")
        return 0
    comments = _paged_list(f"repos/{repo}/issues/{pr_number}/comments")
    existing_id = find_diagnosis_comment(comments, head_sha)
    if existing_id is None:
        print(f"no diagnosis comment to resolve for PR #{pr_number} at {head_sha}")
        return 0
    existing_body = next(
        (c.get("body") or "" for c in comments if isinstance(c, dict) and c.get("id") == existing_id), ""
    )
    body = resolved_markdown(head_sha=head_sha, previous_head=marker_head(existing_body))
    with tempfile.TemporaryDirectory(prefix="pr-diagnosis-") as td:
        action = _upsert_comment(repo, pr_number, existing_id, body, Path(td))
        print(action)
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(f"PR #{pr_number}: {action} for `{head_sha[:12]}`.\n")
    return 0


def post_diagnosis(
    *,
    repo: str,
    head_sha: str,
    payload_prs: Any,
    root: Path,
    trigger_conclusion: str = "failure",
) -> int:
    """Resolve the PR, aggregate its failed runs, and upsert the comment."""
    pr_number: int | None = None
    if isinstance(payload_prs, list):
        pr_number = pick_pr_number(payload_prs, [], head_sha)
    if pr_number is None:
        open_prs = _paged_list(f"repos/{repo}/pulls?state=open")
        pr_number = pick_pr_number([], open_prs, head_sha)
    if pr_number is None:
        print(f"::warning::no open PR found for head {head_sha}; not commenting")
        return 0
    pr = gh_json(["api", f"repos/{repo}/pulls/{pr_number}"])
    if pr.get("state") != "open":
        print(f"::warning::PR #{pr_number} is not open ({pr.get('state')}); not commenting")
        return 0

    all_runs = _paged_list(f"repos/{repo}/actions/runs?head_sha={head_sha}", key="workflow_runs")
    if trigger_conclusion == "success":
        return _resolve_existing_comment(repo=repo, pr_number=pr_number, head_sha=head_sha, runs=all_runs)

    runs = select_failed_runs(all_runs, head_sha)
    if not runs:
        print(f"::warning::no failed verify/pr-checks run at {head_sha} for PR #{pr_number}; not commenting")
        return 0
    with tempfile.TemporaryDirectory(prefix="pr-diagnosis-") as td:
        work = Path(td)
        gate_text, pr_text, receipts_dir = _collect_logs(repo, runs, pr_number, work)
        gate_path = work / "gate.log"
        gate_path.write_text(gate_text, encoding="utf-8")
        pr_path = work / "pr-checks.log"
        pr_path.write_text(pr_text, encoding="utf-8")
        markdown = _run_diagnose(
            root, head_sha=head_sha, gate_log=gate_path, pr_checks_log=pr_path, receipts_dir=receipts_dir
        )
        body = cap_body(
            markdown.rstrip("\n") + "\n\nFailed checks on this commit:\n\n" + failed_run_footer(repo, runs) + "\n"
        )

        comments = _paged_list(f"repos/{repo}/issues/{pr_number}/comments")
        existing_id = find_diagnosis_comment(comments, head_sha)
        action = _upsert_comment(repo, pr_number, existing_id, body, work)
        print(action)
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(f"PR #{pr_number}: {action} for `{head_sha[:12]}`.\n")
    return 0


def _payload_prs(raw: str | None) -> Any:
    if not raw:
        return []
    try:
        return json.loads(raw)
    except ValueError:
        return []


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Post/update the PR-failure diagnosis comment (issue #9011).")
    ap.add_argument("--repo", default=os.environ.get("QLDPC_REPO"), help="owner/repo (default: $QLDPC_REPO)")
    ap.add_argument(
        "--head-sha", default=os.environ.get("QLDPC_HEAD_SHA"), help="PR head SHA (default: $QLDPC_HEAD_SHA)"
    )
    ap.add_argument("--root", default=".", help="checkout root holding cli/diagnose_pr_failure.py (main only)")
    ap.add_argument(
        "--trigger-workflow",
        default=os.environ.get("QLDPC_TRIGGER_WORKFLOW", ""),
        help="workflow that completed (default: $QLDPC_TRIGGER_WORKFLOW)",
    )
    ap.add_argument(
        "--trigger-conclusion",
        default=os.environ.get("QLDPC_TRIGGER_CONCLUSION", "failure"),
        help="conclusion of the completed workflow, success or failure (default: $QLDPC_TRIGGER_CONCLUSION)",
    )
    args = ap.parse_args(argv)

    repo = args.repo or ""
    head_sha = (args.head_sha or "").lower()
    if not _REPO_RE.match(repo) or not _SHA_RE.match(head_sha):
        print(f"::warning::invalid repo/head-sha inputs (repo={repo!r}); not commenting")
        return 0
    if args.trigger_workflow not in TARGET_WORKFLOWS:
        # The workflow only triggers on these two; anything else is not ours to comment on.
        print("::warning::trigger workflow is not verify/pr-checks; not commenting")
        return 0
    conclusion = (args.trigger_conclusion or "").lower()
    if conclusion not in ("failure", "success"):
        print(f"::warning::unsupported trigger conclusion {conclusion!r}; not commenting")
        return 0
    try:
        return post_diagnosis(
            repo=repo,
            head_sha=head_sha,
            payload_prs=_payload_prs(os.environ.get("QLDPC_PULL_REQUESTS_JSON")),
            root=Path(args.root),
            trigger_conclusion=conclusion,
        )
    except GhError as e:
        print(f"::error::{e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
