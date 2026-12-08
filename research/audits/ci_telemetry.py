"""Automated CI telemetry, setup/execution breakdown, shard skew, and cache audit.

Fetches the last N workflow runs and their job steps via ``gh api`` (or loads a
recorded fixture via ``--input`` for offline testing), buckets every job into:

1. **queue_wait** (``started_at - created_at``),
2. **setup** (runner boot, checkout, ``setup-uv``, cache restore, ``git backfill``,
   ``make fast``, diff detection, provenance top-up),
3. **execution** (verification, distance gate, pytest, site build, lint/prose),
4. **teardown** (cache save, artifact upload, ``Post *``, ``Complete job``),

and reports p50/p90 durations, top setup step costs, shard skew across parallel
matrix shards, and cache signals (``passed-verdict`` early-exit hit rate plus
``setup-uv``, ``make fast``, ``search-cache``, ``board-memo``, and
``circuit-record`` timings).

Usage::

    uv run python research/audits/ci_telemetry.py --runs 150
    uv run python research/audits/ci_telemetry.py --runs 150 --json-out ci_audit.json
    uv run python research/audits/ci_telemetry.py --input fixture.json --json
"""

import argparse
import concurrent.futures
import datetime
import json
import math
import os
import re
import subprocess
import sys

DEFAULT_REPO = "unitaryfoundation/qldpc-challenge"

_SETUP_PATTERNS = (
    re.compile(r"^set up job$", re.I),
    re.compile(r"^run actions/checkout", re.I),
    re.compile(r"^check out\b", re.I),
    re.compile(r"^run astral-sh/setup-uv", re.I),
    re.compile(r"^restore\b", re.I),
    re.compile(r"^cache\b", re.I),
    re.compile(r"^fetch the blobs\b", re.I),
    re.compile(r"^build optional refutation accelerator", re.I),
    re.compile(r"^build kissat", re.I),
    re.compile(r"^install cuda", re.I),
    re.compile(r"^reconcile derived provenance", re.I),
    re.compile(r"^detect\b", re.I),
    re.compile(r"^does this pull request change\b", re.I),
    re.compile(r"^decide which jobs\b", re.I),
    re.compile(r"^digest of what the gate reads", re.I),
    re.compile(r"^look for a passing verdict", re.I),
    re.compile(r"^expected gate budget", re.I),
    re.compile(r"^capture pr body$", re.I),
    re.compile(r"^trusted validation stack integrity", re.I),
)

_TEARDOWN_PATTERNS = (
    re.compile(r"^complete job$", re.I),
    re.compile(r"^post\b", re.I),
    re.compile(r"^save\b", re.I),
    re.compile(r"^record the passing verdict", re.I),
    re.compile(r"^upload\b", re.I),
)

_SHARD_SUFFIX = re.compile(r"\s*\(\d+\)\s*$")


def parse_ts(value):
    """Parse an ISO-8601 UTC timestamp string into a datetime, or None."""
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError:
        return None


def duration_seconds(start, end):
    """Return non-negative elapsed seconds between two ISO timestamps, or None."""
    t0, t1 = parse_ts(start), parse_ts(end)
    if t0 is None or t1 is None:
        return None
    return max(0.0, (t1 - t0).total_seconds())


def classify_step(name):
    """Classify a GitHub Actions job step name into setup, teardown, or execution."""
    label = (name or "").strip()
    for pat in _TEARDOWN_PATTERNS:
        if pat.search(label):
            return "teardown"
    for pat in _SETUP_PATTERNS:
        if pat.search(label):
            return "setup"
    return "execution"


def job_group_name(job_name):
    """Normalize a sharded matrix job name (e.g. ``self-tests (2)`` -> ``self-tests``)."""
    return _SHARD_SUFFIX.sub("", (job_name or "").strip())


def percentile(values, p):
    """Return linear-interpolated percentile ``p`` (0..100) of ``values``, or None."""
    if not values:
        return None
    xs = sorted(float(v) for v in values)
    if len(xs) == 1:
        return round(xs[0], 2)
    pos = (p / 100.0) * (len(xs) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return round(xs[lo], 2)
    frac = pos - lo
    return round(xs[lo] + frac * (xs[hi] - xs[lo]), 2)


def bucket_job(job):
    """Compute queue_wait, setup, execution, teardown, and total seconds for one job."""
    q_wait = duration_seconds(job.get("created_at"), job.get("started_at"))
    wall = duration_seconds(job.get("started_at"), job.get("completed_at"))
    buckets = {"setup": 0.0, "execution": 0.0, "teardown": 0.0}
    step_timings = []
    verdict_cache_hit = None

    for step in job.get("steps") or ():
        name = (step.get("name") or "").strip()
        conclusion = step.get("conclusion")
        if name == "say what is being skipped":
            verdict_cache_hit = conclusion == "success"
        if conclusion == "skipped":
            continue
        sec = duration_seconds(step.get("started_at"), step.get("completed_at"))
        if sec is None:
            continue
        cat = classify_step(name)
        buckets[cat] += sec
        step_timings.append({"name": name, "category": cat, "seconds": sec, "conclusion": conclusion})

    return {
        "id": job.get("id"),
        "name": job.get("name") or "",
        "group": job_group_name(job.get("name") or ""),
        "conclusion": job.get("conclusion") or job.get("status") or "unknown",
        "queue_wait": q_wait if q_wait is not None else 0.0,
        "wall": wall if wall is not None else sum(buckets.values()),
        "setup": buckets["setup"],
        "execution": buckets["execution"],
        "teardown": buckets["teardown"],
        "verdict_cache_hit": verdict_cache_hit,
        "steps": step_timings,
    }


def analyze(runs, jobs_by_run):
    """Aggregate queue wait, setup/execution/teardown, shard skew, and cache stats."""
    by_group = {}
    setup_steps = {}
    exec_steps = {}
    shard_skews = {}

    cache_stats = {
        "passed_verdict_pr_runs": 0,
        "passed_verdict_hits": 0,
        "setup_uv_steps": 0,
        "setup_uv_seconds": [],
        "make_fast_steps": 0,
        "make_fast_seconds": [],
        "git_backfill_steps": 0,
        "git_backfill_seconds": [],
        "search_cache_restores": 0,
        "search_cache_restore_seconds": [],
        "board_memo_restores": 0,
        "board_memo_restore_seconds": [],
        "circuit_record_restores": 0,
        "circuit_record_restore_seconds": [],
    }

    run_by_id = {str(r["id"]): r for r in runs}

    for run in runs:
        rid = str(run["id"])
        wf = run.get("name") or "unknown"
        event = run.get("event") or "unknown"
        jobs = jobs_by_run.get(rid) or jobs_by_run.get(run["id"]) or []
        per_group_shards = {}

        for raw_job in jobs:
            if raw_job.get("status") not in (None, "completed"):
                continue
            b = bucket_job(raw_job)
            key = f"{wf} :: {b['group']}"
            rec = by_group.setdefault(
                key,
                {
                    "workflow": wf,
                    "job_group": b["group"],
                    "count": 0,
                    "conclusions": {},
                    "queue_wait": [],
                    "wall": [],
                    "setup": [],
                    "execution": [],
                    "teardown": [],
                },
            )
            rec["count"] += 1
            c = b["conclusion"]
            rec["conclusions"][c] = rec["conclusions"].get(c, 0) + 1
            rec["queue_wait"].append(b["queue_wait"])
            rec["wall"].append(b["wall"])
            rec["setup"].append(b["setup"])
            rec["execution"].append(b["execution"])
            rec["teardown"].append(b["teardown"])

            if _SHARD_SUFFIX.search(b["name"]) and b["conclusion"] in ("success", "failure"):
                per_group_shards.setdefault(key, []).append(b["wall"])

            if wf == "verify" and b["group"] == "verify" and event == "pull_request":
                if b["verdict_cache_hit"] is not None:
                    cache_stats["passed_verdict_pr_runs"] += 1
                    if b["verdict_cache_hit"]:
                        cache_stats["passed_verdict_hits"] += 1

            for st in b["steps"]:
                sname = st["name"]
                sec = st["seconds"]
                if st["category"] == "setup":
                    setup_steps.setdefault(sname, []).append(sec)
                elif st["category"] == "execution":
                    exec_steps.setdefault(sname, []).append(sec)
                low = sname.lower()
                if "setup-uv" in low:
                    cache_stats["setup_uv_steps"] += 1
                    cache_stats["setup_uv_seconds"].append(sec)
                elif "build optional refutation accelerator" in low:
                    cache_stats["make_fast_steps"] += 1
                    cache_stats["make_fast_seconds"].append(sec)
                elif low.startswith("fetch the blobs"):
                    cache_stats["git_backfill_steps"] += 1
                    cache_stats["git_backfill_seconds"].append(sec)
                elif low == "restore completed searches":
                    cache_stats["search_cache_restores"] += 1
                    cache_stats["search_cache_restore_seconds"].append(sec)
                elif low.startswith("restore the board memo"):
                    cache_stats["board_memo_restores"] += 1
                    cache_stats["board_memo_restore_seconds"].append(sec)
                elif low.startswith("restore the circuit record"):
                    cache_stats["circuit_record_restores"] += 1
                    cache_stats["circuit_record_restore_seconds"].append(sec)

        for key, walls in per_group_shards.items():
            if len(walls) >= 2:
                shard_skews.setdefault(key, []).append(max(walls) - min(walls))

    group_rows = []
    for key, rec in sorted(by_group.items(), key=lambda kv: -sum(kv[1]["wall"])):
        tot_wall = sum(rec["wall"]) or 1.0
        tot_q = sum(rec["queue_wait"])
        tot_setup = sum(rec["setup"])
        tot_exec = sum(rec["execution"])
        tot_tear = sum(rec["teardown"])
        group_rows.append(
            {
                "workflow": rec["workflow"],
                "job_group": rec["job_group"],
                "count": rec["count"],
                "conclusions": rec["conclusions"],
                "total_job_minutes": round(tot_wall / 60.0, 1),
                "queue_wait_p50_s": percentile(rec["queue_wait"], 50),
                "queue_wait_p90_s": percentile(rec["queue_wait"], 90),
                "wall_p50_s": percentile(rec["wall"], 50),
                "wall_p90_s": percentile(rec["wall"], 90),
                "setup_p50_s": percentile(rec["setup"], 50),
                "setup_p90_s": percentile(rec["setup"], 90),
                "execution_p50_s": percentile(rec["execution"], 50),
                "execution_p90_s": percentile(rec["execution"], 90),
                "teardown_p50_s": percentile(rec["teardown"], 50),
                "setup_pct": round(100.0 * tot_setup / tot_wall, 1),
                "execution_pct": round(100.0 * tot_exec / tot_wall, 1),
                "teardown_pct": round(100.0 * tot_tear / tot_wall, 1),
                "queue_to_wall_pct": round(100.0 * tot_q / tot_wall, 1),
            }
        )

    def _top_steps(step_map, limit=12):
        rows = []
        for sname, secs in sorted(step_map.items(), key=lambda kv: -sum(kv[1]))[:limit]:
            rows.append(
                {
                    "step": sname,
                    "count": len(secs),
                    "total_minutes": round(sum(secs) / 60.0, 1),
                    "p50_s": percentile(secs, 50),
                    "p90_s": percentile(secs, 90),
                }
            )
        return rows

    skew_rows = []
    for key, skews in sorted(shard_skews.items(), key=lambda kv: -percentile(kv[1], 50)):
        skew_rows.append(
            {
                "job_group": key,
                "runs": len(skews),
                "skew_p50_s": percentile(skews, 50),
                "skew_p90_s": percentile(skews, 90),
                "skew_max_s": round(max(skews), 1),
            }
        )

    pv_runs = cache_stats["passed_verdict_pr_runs"]
    pv_hits = cache_stats["passed_verdict_hits"]
    cache_summary = {
        "passed_verdict": {
            "pr_runs": pv_runs,
            "hits": pv_hits,
            "hit_rate_pct": round(100.0 * pv_hits / pv_runs, 1) if pv_runs else None,
        },
        "setup_uv": {
            "steps": cache_stats["setup_uv_steps"],
            "total_minutes": round(sum(cache_stats["setup_uv_seconds"]) / 60.0, 1),
            "p50_s": percentile(cache_stats["setup_uv_seconds"], 50),
            "p90_s": percentile(cache_stats["setup_uv_seconds"], 90),
        },
        "make_fast": {
            "steps": cache_stats["make_fast_steps"],
            "total_minutes": round(sum(cache_stats["make_fast_seconds"]) / 60.0, 1),
            "p50_s": percentile(cache_stats["make_fast_seconds"], 50),
            "p90_s": percentile(cache_stats["make_fast_seconds"], 90),
        },
        "git_backfill": {
            "steps": cache_stats["git_backfill_steps"],
            "total_minutes": round(sum(cache_stats["git_backfill_seconds"]) / 60.0, 1),
            "p50_s": percentile(cache_stats["git_backfill_seconds"], 50),
            "p90_s": percentile(cache_stats["git_backfill_seconds"], 90),
        },
        "search_cache_restore": {
            "steps": cache_stats["search_cache_restores"],
            "p50_s": percentile(cache_stats["search_cache_restore_seconds"], 50),
        },
        "board_memo_restore": {
            "steps": cache_stats["board_memo_restores"],
            "p50_s": percentile(cache_stats["board_memo_restore_seconds"], 50),
        },
        "circuit_record_restore": {
            "steps": cache_stats["circuit_record_restores"],
            "p50_s": percentile(cache_stats["circuit_record_restore_seconds"], 50),
        },
    }

    return {
        "runs_analyzed": len(run_by_id),
        "jobs_analyzed": sum(r["count"] for r in group_rows),
        "by_job_group": group_rows,
        "top_setup_steps": _top_steps(setup_steps, limit=12),
        "top_execution_steps": _top_steps(exec_steps, limit=10),
        "shard_skew": skew_rows,
        "cache_signals": cache_summary,
    }


def _gh_api_json(endpoint):
    out = subprocess.check_output(["gh", "api", endpoint], text=True)
    return json.loads(out)


def fetch_runs_and_jobs(repo, limit, *, workflow=None, workers=8):
    """Fetch the last ``limit`` completed workflow runs and all their jobs via ``gh api``."""
    runs = []
    seen_ids = set()
    page = 1
    per_page = 100
    while len(runs) < limit:
        ep = f"repos/{repo}/actions/runs?status=completed&per_page={per_page}&page={page}"
        data = _gh_api_json(ep)
        batch = data.get("workflow_runs") or []
        if not batch:
            break
        for r in batch:
            if r["id"] in seen_ids:
                continue
            seen_ids.add(r["id"])
            if workflow and r.get("name") != workflow:
                continue
            runs.append(r)
            if len(runs) >= limit:
                break
        if len(batch) < per_page:
            break
        page += 1

    def _fetch_jobs(run):
        rid = run["id"]
        jobs = []
        jpage = 1
        while True:
            data = _gh_api_json(f"repos/{repo}/actions/runs/{rid}/jobs?per_page=100&page={jpage}")
            batch = data.get("jobs") or []
            jobs.extend(batch)
            if len(batch) < 100:
                break
            jpage += 1
        return str(rid), jobs

    jobs_by_run = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, int(workers))) as pool:
        for rid, jobs in pool.map(_fetch_jobs, runs):
            jobs_by_run[rid] = jobs
    return runs, jobs_by_run


def format_markdown(summary):
    """Render a compact Markdown report from :func:`analyze`."""
    lines = [
        f"## CI Telemetry Summary ({summary['runs_analyzed']} runs, {summary['jobs_analyzed']} jobs)",
        "",
        "### Job Groups (Queue Wait / Setup / Execution / Teardown)",
        "",
        "| Workflow :: Job | Count | Total min | Queue p50/p90 (s) | Wall p50/p90 (s) "
        "| Setup p50/p90 (s) | Exec p50/p90 (s) | Setup % | Exec % |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in summary["by_job_group"][:18]:
        lines.append(
            f"| `{r['workflow']} :: {r['job_group']}` | {r['count']} | {r['total_job_minutes']} | "
            f"{r['queue_wait_p50_s']}/{r['queue_wait_p90_s']} | "
            f"{r['wall_p50_s']}/{r['wall_p90_s']} | "
            f"{r['setup_p50_s']}/{r['setup_p90_s']} | "
            f"{r['execution_p50_s']}/{r['execution_p90_s']} | "
            f"{r['setup_pct']}% | {r['execution_pct']}% |"
        )
    lines += [
        "",
        "### Top Setup Steps (Total Runner Minutes)",
        "",
        "| Step | Count | Total min | p50 (s) | p90 (s) |",
        "|---|---:|---:|---:|---:|",
    ]
    for s in summary["top_setup_steps"]:
        lines.append(f"| `{s['step']}` | {s['count']} | {s['total_minutes']} | {s['p50_s']} | {s['p90_s']} |")

    if summary["shard_skew"]:
        lines += [
            "",
            "### Matrix Shard Skew (`max - min` per run)",
            "",
            "| Job Group | Runs | Skew p50 (s) | Skew p90 (s) | Max (s) |",
            "|---|---:|---:|---:|---:|",
        ]
        for s in summary["shard_skew"]:
            lines.append(
                f"| `{s['job_group']}` | {s['runs']} | {s['skew_p50_s']} | {s['skew_p90_s']} | {s['skew_max_s']} |"
            )

    cs = summary["cache_signals"]
    pv = cs["passed_verdict"]
    uv = cs["setup_uv"]
    mf = cs["make_fast"]
    bf = cs["git_backfill"]
    sc = cs["search_cache_restore"]
    bm = cs["board_memo_restore"]
    cr = cs["circuit_record_restore"]
    lines += [
        "",
        "### Cache & Build Signals",
        "",
        f"- **`passed-verdict` (PR early-exit):** {pv['hits']}/{pv['pr_runs']} hits ({pv['hit_rate_pct']}%)",
        f"- **`setup-uv`:** {uv['steps']} steps, {uv['total_minutes']} min total "
        f"(p50={uv['p50_s']}s, p90={uv['p90_s']}s)",
        f"- **`make fast` (`gf2_fast.cpp`):** {mf['steps']} builds, {mf['total_minutes']} min total "
        f"(p50={mf['p50_s']}s, p90={mf['p90_s']}s)",
        f"- **`git backfill` (`codes/` history):** {bf['steps']} runs, {bf['total_minutes']} min total "
        f"(p50={bf['p50_s']}s, p90={bf['p90_s']}s)",
        f"- **Cache restores observed:** `search-cache`={sc['steps']} (p50={sc['p50_s']}s), "
        f"`board-memo`={bm['steps']} (p50={bm['p50_s']}s), "
        f"`circuit-record`={cr['steps']} (p50={cr['p50_s']}s)",
    ]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Audit GitHub Actions queue, setup, execution, shard skew, and cache stats."
    )
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--runs", type=int, default=150, help="number of recent completed workflow runs to analyze")
    ap.add_argument("--workflow", default=None, help="optional workflow name filter (e.g. verify, pr-checks, site)")
    ap.add_argument("--workers", type=int, default=8, help="concurrent gh api workers")
    ap.add_argument("--input", default="", help="read recorded {runs, jobs_by_run} JSON instead of calling gh api")
    ap.add_argument("--save-raw", default="", help="save fetched {runs, jobs_by_run} JSON for offline replay")
    ap.add_argument("--json", action="store_true", help="print compact 1-space JSON instead of Markdown")
    ap.add_argument("--json-out", default="", help="write compact 1-space JSON to this file")
    args = ap.parse_args(argv)

    if args.input:
        with open(args.input, encoding="utf-8") as f:
            raw = json.load(f)
        runs, jobs_by_run = raw["runs"], raw["jobs_by_run"]
    else:
        runs, jobs_by_run = fetch_runs_and_jobs(args.repo, args.runs, workflow=args.workflow, workers=args.workers)
        if args.save_raw:
            os.makedirs(os.path.dirname(os.path.abspath(args.save_raw)), exist_ok=True)
            with open(args.save_raw, "w", encoding="utf-8") as f:
                json.dump({"runs": runs, "jobs_by_run": jobs_by_run}, f, indent=1)

    summary = analyze(runs, jobs_by_run)
    json_text = json.dumps(summary, indent=1) + "\n"
    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as f:
            f.write(json_text)
    if args.json:
        sys.stdout.write(json_text)
    else:
        sys.stdout.write(format_markdown(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
