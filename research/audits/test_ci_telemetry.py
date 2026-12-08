"""Offline unit tests for research/audits/ci_telemetry.py."""

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import ci_telemetry as CT  # noqa: E402


def _ts(sec):
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"2026-12-08T{h:02d}:{m:02d}:{s:02d}Z"


def _sample_fixture():
    runs = [
        {"id": 1001, "name": "verify", "event": "pull_request", "conclusion": "success"},
        {"id": 1002, "name": "verify", "event": "pull_request", "conclusion": "success"},
    ]
    jobs_by_run = {
        "1001": [
            {
                "id": 1,
                "name": "verify",
                "status": "completed",
                "conclusion": "success",
                "created_at": _ts(0),
                "started_at": _ts(15),
                "completed_at": _ts(215),
                "steps": [
                    {"name": "Set up job", "conclusion": "success", "started_at": _ts(15), "completed_at": _ts(20)},
                    {
                        "name": "check out submitted tree",
                        "conclusion": "success",
                        "started_at": _ts(20),
                        "completed_at": _ts(50),
                    },
                    {
                        "name": "Run astral-sh/setup-uv@abc",
                        "conclusion": "success",
                        "started_at": _ts(50),
                        "completed_at": _ts(65),
                    },
                    {
                        "name": "say what is being skipped",
                        "conclusion": "skipped",
                        "started_at": _ts(65),
                        "completed_at": _ts(65),
                    },
                    {
                        "name": "build optional refutation accelerator (trusted tree)",
                        "conclusion": "success",
                        "started_at": _ts(65),
                        "completed_at": _ts(85),
                    },
                    {
                        "name": "verify all submissions (trusted verifier for code changes)",
                        "conclusion": "success",
                        "started_at": _ts(85),
                        "completed_at": _ts(195),
                    },
                    {
                        "name": "save the passing verdict",
                        "conclusion": "success",
                        "started_at": _ts(195),
                        "completed_at": _ts(205),
                    },
                    {
                        "name": "Complete job",
                        "conclusion": "success",
                        "started_at": _ts(205),
                        "completed_at": _ts(215),
                    },
                ],
            },
            {
                "id": 2,
                "name": "self-tests (0)",
                "status": "completed",
                "conclusion": "success",
                "created_at": _ts(0),
                "started_at": _ts(10),
                "completed_at": _ts(310),
                "steps": [
                    {
                        "name": "fetch the blobs of codes/ history (the replay tests read every landing)",
                        "conclusion": "success",
                        "started_at": _ts(10),
                        "completed_at": _ts(20),
                    },
                    {
                        "name": "self-tests (one shard of every test_*.py run_tests.py collects)",
                        "conclusion": "success",
                        "started_at": _ts(20),
                        "completed_at": _ts(310),
                    },
                ],
            },
            {
                "id": 3,
                "name": "self-tests (1)",
                "status": "completed",
                "conclusion": "success",
                "created_at": _ts(0),
                "started_at": _ts(10),
                "completed_at": _ts(190),
                "steps": [
                    {
                        "name": "self-tests (one shard of every test_*.py run_tests.py collects)",
                        "conclusion": "success",
                        "started_at": _ts(10),
                        "completed_at": _ts(190),
                    }
                ],
            },
        ],
        "1002": [
            {
                "id": 4,
                "name": "verify",
                "status": "completed",
                "conclusion": "success",
                "created_at": _ts(0),
                "started_at": _ts(5),
                "completed_at": _ts(45),
                "steps": [
                    {
                        "name": "check out submitted tree",
                        "conclusion": "success",
                        "started_at": _ts(5),
                        "completed_at": _ts(30),
                    },
                    {
                        "name": "say what is being skipped",
                        "conclusion": "success",
                        "started_at": _ts(30),
                        "completed_at": _ts(31),
                    },
                    {
                        "name": "upload verification receipts",
                        "conclusion": "success",
                        "started_at": _ts(31),
                        "completed_at": _ts(45),
                    },
                ],
            }
        ],
    }
    return runs, jobs_by_run


def test_step_classification_and_job_bucketing():
    assert CT.classify_step("Set up job") == "setup"
    assert CT.classify_step("build optional refutation accelerator (trusted tree)") == "setup"
    assert CT.classify_step("verify all submissions (trusted verifier for code changes)") == "execution"
    assert CT.classify_step("save the passing verdict") == "teardown"
    assert CT.classify_step("Post check out submitted tree") == "teardown"
    assert CT.job_group_name("self-tests (3)") == "self-tests"

    runs, jobs_by_run = _sample_fixture()
    b = CT.bucket_job(jobs_by_run["1001"][0])
    assert b["queue_wait"] == 15.0
    assert b["setup"] == 70.0  # 5 + 30 + 15 + 20
    assert b["execution"] == 110.0
    assert b["teardown"] == 20.0
    assert b["verdict_cache_hit"] is False


def test_analyze_reports_skew_and_cache_hits(tmp_path):
    runs, jobs_by_run = _sample_fixture()
    summary = CT.analyze(runs, jobs_by_run)
    assert summary["runs_analyzed"] == 2
    assert summary["jobs_analyzed"] == 4
    pv = summary["cache_signals"]["passed_verdict"]
    assert pv == {"pr_runs": 2, "hits": 1, "hit_rate_pct": 50.0}
    assert summary["cache_signals"]["make_fast"]["steps"] == 1
    assert summary["cache_signals"]["git_backfill"]["steps"] == 1
    assert len(summary["shard_skew"]) == 1
    assert summary["shard_skew"][0]["skew_p50_s"] == 120.0  # 300s - 180s

    # CLI offline fixture round-trip
    fix = tmp_path / "fixture.json"
    out = tmp_path / "summary.json"
    fix.write_text(json.dumps({"runs": runs, "jobs_by_run": jobs_by_run}), encoding="utf-8")
    assert CT.main(["--input", str(fix), "--json-out", str(out)]) == 0
    loaded = json.loads(out.read_text(encoding="utf-8"))
    assert loaded["runs_analyzed"] == 2
    md = CT.format_markdown(loaded)
    assert "verify :: verify" in md and "Matrix Shard Skew" in md
