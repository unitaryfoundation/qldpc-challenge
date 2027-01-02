"""Tests for verify/pr_diagnosis_comment.py (issue #9011, WS4b).

The end-to-end tests put a fake ``gh`` executable on PATH that serves canned
API responses, artifacts and logs from a state directory, so the real
``cli/diagnose_pr_failure.py`` runs against realistic (timestamp-prefixed)
CI log lines without any network access.
"""

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)

import pr_diagnosis_comment as diag_comment  # noqa: E402

SHA = "a" * 40
OTHER_SHA = "b" * 40

FAKE_GH = r"""#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path

state = Path(os.environ["FAKE_GH_STATE"])
args = sys.argv[1:]

def load(name, default):
    p = state / name
    return json.loads(p.read_text()) if p.exists() else default

def save(name, obj):
    (state / name).write_text(json.dumps(obj))

if args[:2] == ["run", "download"]:
    dest = Path(args[args.index("-D") + 1])
    if (state / "no_artifact").exists():
        print("artifact not found", file=sys.stderr)
        sys.exit(1)
    dest.mkdir(parents=True, exist_ok=True)
    receipt = (state / "receipt.json").read_text() if (state / "receipt.json").exists() else "{}"
    (dest / "144-12-12.json").write_text(receipt)
    sys.exit(0)

assert args[0] == "api", args
endpoint = args[1]
path = endpoint.split("?")[0]
method = args[args.index("-X") + 1] if "-X" in args else "GET"

if method in ("POST", "PATCH"):
    payload = json.loads(Path(args[args.index("--input") + 1]).read_text())
    if method == "POST":
        save("posted.json", payload)
        print(json.dumps({"id": 9001, "html_url": "https://example.invalid/comments/9001"}))
    else:
        save("patched.json", payload)
        print(json.dumps({"id": int(path.rsplit("/", 1)[1]), "html_url": "https://example.invalid/comments/42"}))
    sys.exit(0)

m = re.search(r"/actions/jobs/(\d+)/logs$", path)
if m:
    sys.stdout.write((state / "logs" / f"{m.group(1)}.txt").read_text())
    sys.exit(0)

m = re.search(r"/actions/runs/(\d+)/jobs$", path)
if m:
    jobs = load(f"jobs-{m.group(1)}.json", [])
    print(json.dumps({"total_count": len(jobs), "jobs": jobs}))
    sys.exit(0)

if path.endswith("/actions/runs"):
    runs = load("runs.json", [])
    print(json.dumps({"total_count": len(runs), "workflow_runs": runs}))
    sys.exit(0)

m = re.search(r"/pulls/(\d+)$", path)
if m:
    st = (state / "pr_state.txt").read_text().strip() if (state / "pr_state.txt").exists() else "open"
    print(json.dumps({"number": int(m.group(1)), "state": st}))
    sys.exit(0)

if path.endswith("/pulls"):
    print(json.dumps(load("open_prs.json", [])))
    sys.exit(0)

if "/issues/" in path and path.endswith("/comments"):
    print(json.dumps(load("comments.json", [])))
    sys.exit(0)

print(f"unhandled gh args: {args}", file=sys.stderr)
sys.exit(99)
"""


def _install_fake_gh(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    state = tmp_path / "state"
    (state / "logs").mkdir(parents=True)
    monkeypatch.setenv("FAKE_GH_STATE", str(state))
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return state


def _run_commenter(monkeypatch, tmp_path, *, payload_prs=None, conclusion="failure"):
    monkeypatch.setenv("QLDPC_PULL_REQUESTS_JSON", json.dumps(payload_prs or []))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return diag_comment.main(
        [
            "--repo",
            "owner/repo",
            "--head-sha",
            SHA,
            "--trigger-workflow",
            "verify",
            "--trigger-conclusion",
            conclusion,
            "--root",
            _ROOT,
        ]
    )


def _sample_run(run_id, name="verify", conclusion="failure", sha=SHA, **extra):
    run = {"id": run_id, "name": name, "event": "pull_request", "conclusion": conclusion, "head_sha": sha}
    run.update(extra)
    return run


# -- pure helpers ------------------------------------------------------------


def test_pick_pr_number_prefers_payload_then_open_list():
    payload = [{"number": 7, "head": {"sha": SHA}}]
    open_prs = [{"number": 3, "head": {"sha": SHA}}, {"number": 9, "head": {"sha": OTHER_SHA}}]
    assert diag_comment.pick_pr_number(payload, open_prs, SHA) == 7
    assert diag_comment.pick_pr_number([], open_prs, SHA) == 3
    assert diag_comment.pick_pr_number([], [], SHA) is None


def test_select_failed_runs_filters_and_sorts():
    runs = [
        _sample_run(30),
        _sample_run(10),
        _sample_run(10),  # duplicate id
        _sample_run(20, conclusion="success"),
        _sample_run(40, name="site"),
        _sample_run(50, sha=OTHER_SHA),
        {"id": 60, "name": "pr-checks", "event": "push", "conclusion": "failure", "head_sha": SHA},
    ]
    assert [r["id"] for r in diag_comment.select_failed_runs(runs, SHA)] == [10, 30]


def test_clean_log_strips_timestamps_bom_and_ansi():
    raw = (
        "\ufeff\x1b[36;1m2026-12-12T17:04:30.1Z REFUTED  codes/x.json [RIS]: "
        "weight-2 logical < claimed distance 3\nplain\n"
    )
    cleaned = diag_comment.clean_log(raw)
    assert cleaned.startswith("REFUTED")
    assert "\x1b" not in cleaned
    assert cleaned.endswith("plain\n")


def test_bound_log_keeps_head_and_tail():
    text = "h" * 100 + "m" * 1000 + "t" * 100
    bounded = diag_comment.bound_log(text, max_chars=300)
    assert bounded.startswith("h" * 75)
    assert bounded.endswith("t" * 100)
    assert "trimmed" in bounded


def test_find_diagnosis_comment_exact_then_any_bot_only():
    comments = [
        {
            "id": 1,
            "user": {"login": "github-actions[bot]"},
            "body": f"<!-- qldpc-pr-diagnosis:head={OTHER_SHA} --> old",
        },
        {"id": 2, "user": {"login": "human"}, "body": f"<!-- qldpc-pr-diagnosis:head={SHA} --> quoted"},
        {"id": 3, "user": {"login": "github-actions[bot]"}, "body": f"<!-- qldpc-pr-diagnosis:head={SHA} --> current"},
    ]
    assert diag_comment.find_diagnosis_comment(comments, SHA) == 3
    assert diag_comment.find_diagnosis_comment(comments[:2], SHA) == 1
    assert diag_comment.find_diagnosis_comment([], SHA) is None


def test_cap_body_truncates_after_marker():
    body = f"<!-- qldpc-pr-diagnosis:head={SHA} -->\n" + "x\n" * 100_000
    capped = diag_comment.cap_body(body, limit=1000)
    assert capped.startswith(f"<!-- qldpc-pr-diagnosis:head={SHA} -->")
    assert len(capped) < 1100
    assert "truncated" in capped


# -- end to end (fake gh) ----------------------------------------------------


def _base_state(state):
    (state / "runs.json").write_text(
        json.dumps(
            [
                _sample_run(222, name="pr-checks"),
                _sample_run(111),
                _sample_run(333, conclusion="success"),
                _sample_run(444, name="site"),
            ]
        )
    )
    (state / "jobs-111.json").write_text(json.dumps([{"id": 9001, "name": "verify", "conclusion": "failure"}]))
    (state / "jobs-222.json").write_text(json.dumps([{"id": 9002, "name": "pr-checks", "conclusion": "failure"}]))
    (state / "logs" / "9001.txt").write_text(
        "2026-12-12T17:04:30.1Z REFUTED  codes/144-12-12.json [RIS]: weight-10 logical < claimed distance 12\n"
        "2026-12-12T17:04:30.2Z          witness = [0, 3, 7]\n"
    )
    (state / "logs" / "9002.txt").write_text(
        "2026-12-12T17:05:00.1Z   circuits/144-12-12/memory_x.stim: 10,733,569 bytes, "
        "over the 2,000,000-byte cap for a file a PR adds\n"
    )
    (state / "receipt.json").write_text(
        json.dumps(
            {
                "receipt_version": "1",
                "submission": {"path": "codes/144-12-12.json", "head_sha": SHA},
                "trusted_validation": {"structural_result": "passed", "distance_gate": {"refuted": False}},
                "computed": {"n": 144, "k": 12, "d": 12},
                "deduplication": {},
                "frontier": {"board_advancing": True},
                "provenance": {},
                "routing": {"reasons": []},
            }
        )
    )


def test_posts_aggregated_diagnosis_for_both_workflows(tmp_path, monkeypatch):
    state = _install_fake_gh(tmp_path, monkeypatch)
    _base_state(state)
    payload = [{"number": 4242, "head": {"sha": SHA}}]

    assert _run_commenter(monkeypatch, tmp_path, payload_prs=payload) == 0

    body = json.loads((state / "posted.json").read_text())["body"]
    assert body.startswith(f"<!-- qldpc-pr-diagnosis:head={SHA} -->")
    assert "weight-10 logical" in body
    assert "2,000,000-byte cap" in body  # the real check_added_blobs.py wording
    assert "missing_model" not in body  # categories are not rendered; provenance advice is
    assert "provenance.model" in body
    assert "[verify run 111](https://github.com/owner/repo/actions/runs/111)" in body
    assert "[pr-checks run 222](https://github.com/owner/repo/actions/runs/222)" in body
    assert "333" not in body and "run 444" not in body
    assert not (state / "patched.json").exists()


def test_updates_existing_bot_comment_in_place(tmp_path, monkeypatch):
    state = _install_fake_gh(tmp_path, monkeypatch)
    _base_state(state)
    (state / "comments.json").write_text(
        json.dumps(
            [
                {
                    "id": 42,
                    "user": {"login": "github-actions[bot]"},
                    "body": f"<!-- qldpc-pr-diagnosis:head={OTHER_SHA} -->\nold diagnosis",
                }
            ]
        )
    )

    assert _run_commenter(monkeypatch, tmp_path, payload_prs=[{"number": 4242, "head": {"sha": SHA}}]) == 0

    assert not (state / "posted.json").exists()
    body = json.loads((state / "patched.json").read_text())["body"]
    assert body.startswith(f"<!-- qldpc-pr-diagnosis:head={SHA} -->")


def test_fork_pr_resolved_via_open_pr_list(tmp_path, monkeypatch):
    state = _install_fake_gh(tmp_path, monkeypatch)
    _base_state(state)
    (state / "open_prs.json").write_text(json.dumps([{"number": 777, "head": {"sha": SHA}}]))

    assert _run_commenter(monkeypatch, tmp_path, payload_prs=[]) == 0
    assert (state / "posted.json").exists()


def test_no_open_pr_and_closed_pr_post_nothing(tmp_path, monkeypatch):
    state = _install_fake_gh(tmp_path, monkeypatch)
    _base_state(state)
    assert _run_commenter(monkeypatch, tmp_path, payload_prs=[]) == 0
    assert not (state / "posted.json").exists()

    (state / "open_prs.json").write_text(json.dumps([{"number": 778, "head": {"sha": SHA}}]))
    (state / "pr_state.txt").write_text("closed")
    assert _run_commenter(monkeypatch, tmp_path, payload_prs=[]) == 0
    assert not (state / "posted.json").exists()


def test_malformed_receipt_falls_back_to_logs(tmp_path, monkeypatch):
    state = _install_fake_gh(tmp_path, monkeypatch)
    _base_state(state)
    (state / "receipt.json").write_text("this is not json")

    assert _run_commenter(monkeypatch, tmp_path, payload_prs=[{"number": 4242, "head": {"sha": SHA}}]) == 0
    body = json.loads((state / "posted.json").read_text())["body"]
    assert "weight-10 logical" in body


def test_invalid_trigger_or_sha_posts_nothing(tmp_path, monkeypatch):
    _install_fake_gh(tmp_path, monkeypatch)
    rc = diag_comment.main(["--repo", "owner/repo", "--head-sha", SHA, "--trigger-workflow", "bogus", "--root", _ROOT])
    assert rc == 0
    rc = diag_comment.main(
        ["--repo", "owner/repo", "--head-sha", "not-a-sha; rm -rf /", "--trigger-workflow", "verify", "--root", _ROOT]
    )
    assert rc == 0
    rc = diag_comment.main(
        [
            "--repo",
            "owner/repo",
            "--head-sha",
            SHA,
            "--trigger-workflow",
            "verify",
            "--trigger-conclusion",
            "cancelled",
            "--root",
            _ROOT,
        ]
    )
    assert rc == 0


def _success_state(state):
    (state / "runs.json").write_text(
        json.dumps(
            [
                _sample_run(111, conclusion="success", status="completed"),
                _sample_run(222, name="pr-checks", conclusion="success", status="completed"),
            ]
        )
    )


def _old_bot_comment():
    return [
        {
            "id": 42,
            "user": {"login": "github-actions[bot]"},
            "body": f"<!-- qldpc-pr-diagnosis:head={OTHER_SHA} -->\nold",
        }
    ]


def test_success_resolves_existing_diagnosis_in_place(tmp_path, monkeypatch):
    state = _install_fake_gh(tmp_path, monkeypatch)
    _success_state(state)
    (state / "comments.json").write_text(json.dumps(_old_bot_comment()))

    assert (
        _run_commenter(
            monkeypatch, tmp_path, payload_prs=[{"number": 4242, "head": {"sha": SHA}}], conclusion="success"
        )
        == 0
    )

    assert not (state / "posted.json").exists()
    body = json.loads((state / "patched.json").read_text())["body"]
    assert body.startswith(f"<!-- qldpc-pr-diagnosis:head={SHA} -->")
    assert "diagnostic resolved" in body.lower()
    assert OTHER_SHA[:12] in body
    assert "no `verify` or `pr-checks` failure remains" in body


def test_success_without_existing_diagnosis_posts_nothing(tmp_path, monkeypatch):
    state = _install_fake_gh(tmp_path, monkeypatch)
    _success_state(state)

    assert (
        _run_commenter(
            monkeypatch, tmp_path, payload_prs=[{"number": 4242, "head": {"sha": SHA}}], conclusion="success"
        )
        == 0
    )
    assert not (state / "posted.json").exists()
    assert not (state / "patched.json").exists()


def test_success_does_not_resolve_while_failure_remains_or_run_is_pending(tmp_path, monkeypatch):
    state = _install_fake_gh(tmp_path, monkeypatch)
    (state / "comments.json").write_text(json.dumps(_old_bot_comment()))
    payload = [{"number": 4242, "head": {"sha": SHA}}]

    # One target workflow still in flight at the same head: wait for it.
    (state / "runs.json").write_text(
        json.dumps(
            [
                _sample_run(111, conclusion="success", status="completed"),
                _sample_run(222, name="pr-checks", conclusion=None, status="in_progress"),
            ]
        )
    )
    assert _run_commenter(monkeypatch, tmp_path, payload_prs=payload, conclusion="success") == 0
    assert not (state / "patched.json").exists()

    # A failed target run at the same head: the failure diagnosis stays.
    (state / "runs.json").write_text(
        json.dumps(
            [
                _sample_run(111, conclusion="success", status="completed"),
                _sample_run(222, name="pr-checks", conclusion="failure", status="completed"),
            ]
        )
    )
    assert _run_commenter(monkeypatch, tmp_path, payload_prs=payload, conclusion="success") == 0
    assert not (state / "patched.json").exists()
