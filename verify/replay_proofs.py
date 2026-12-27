"""Re-derive and re-check the refutations behind the board's proof_log certs.

A proof_log certificate does not carry its refutation. It carries the sha256
of the formula that was refuted and the recipe to regenerate it, because the
refutations run to hundreds of megabytes and a committed blob is not
something CI can audit (PR #2754). What makes that honest is this script: it
regenerates each side's CNF from the code JSON, refuses to go on if the hash
is not the recorded one, refutes the formula again with kissat, and has
drat-trim check the new proof. A certificate whose formula no longer hashes
to the recorded value, or whose formula is no longer refuted, fails the run.

Each side ends in one outcome, and only `verified` counts as a replay:

    verified        same hash, kissat says UNSAT, drat-trim says VERIFIED
    hash_mismatch   the formula is not the one the certificate recorded
    satisfiable     kissat found a logical below the claimed bound
    proof_rejected  drat-trim says NOT VERIFIED
    solver_timeout, check_timeout, tool_error, unopened
                    no answer: the side is neither confirmed nor contradicted

The second to fourth speak against the certificate; the last group says only
that this run did not get there. Both fail a replay.

    python verify/replay_proofs.py --all                  # the weekly audit
    python verify/replay_proofs.py --sample 12 --seed 2754  # a PR's rotating subset
    python verify/replay_proofs.py 72-12-6 144-12-12      # named entries
    python verify/replay_proofs.py --changed FILE --sample 12 --max-minutes 45
                                                          # a PR's own entries, then its subset

The sample excludes entries whose recorded solve and check time exceeds
--max-secs, so a pull request pays for a few seconds of replay while the
weekly run pays for all of it. The entries in --changed come first, the
quickest side first and with no limit but --max-minutes; each side the budget
leaves out is named in the output.
"""

import argparse
import glob
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sat_certify import (  # noqa: E402
    _logicals,
    _matrix,
    side_cnf,
    write_dimacs,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CERTS = os.path.join(ROOT, "certs")
BATCH_LOG = os.path.join(CERTS, "proof_log_batch.jsonl")
UNKNOWN_REPLAY_SECS = 300.0  # per side, when neither the log nor the certificate records a time
REPLAY_ESTIMATE_SAFETY_FACTOR = 1.25
# A solve or a check may take this many times its recorded time before it is
# stopped, however short --tlim is. The times were recorded on several
# machines; replays on GitHub's runners took 0.4 to 2.8 times as long.
STEP_LIMIT_FACTOR = 4.0

VERIFIED = "verified"
CONTRADICTED = ("hash_mismatch", "satisfiable", "proof_rejected")
UNFINISHED = ("solver_timeout", "check_timeout", "tool_error", "unopened")


def replayable():
    """Every certificate at proof_log that records a replay and a formula hash."""
    out = {}
    for path in sorted(glob.glob(os.path.join(CERTS, "*.json"))):
        slug = os.path.splitext(os.path.basename(path))[0]
        try:
            with open(path, encoding="utf-8") as f:
                cert = json.load(f)
        except (OSError, ValueError):
            continue
        v = cert.get("verification") or {}
        if v.get("level") == "proof_log" and v.get("replay") and v.get("cnf_sha256"):
            out[slug] = cert
    return out


def recorded_steps():
    """Solve and check seconds per entry and side from the batch log, where known."""
    steps = {}
    if not os.path.exists(BATCH_LOG):
        return steps
    with open(BATCH_LOG, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            steps[r["slug"]] = {s: (r.get(f"{s}_solve_secs") or 0, r.get(f"{s}_check_secs") or 0) for s in "XZ"}
    return steps


def _hashes(cert):
    """Return the per-side formula hashes a certificate records."""
    out = {}
    for part in cert["verification"]["cnf_sha256"].split(";"):
        side, _, h = part.partition("=")
        out[side] = h
    return out


def sides_of(certs):
    """Every (slug, side) that a set of certificates records a formula hash for."""
    return [(slug, side) for slug in sorted(certs) for side in sorted(_hashes(certs[slug]))]


def quick_pool(certs, steps, max_secs):
    """Entries whose sides are estimated to replay in max_secs together."""
    return sorted(s for s in certs if sum(side_secs(s, certs[s], z, steps) for z in _hashes(certs[s])) <= max_secs)


def _rung(cert, side):
    """Return the weight the side rests on.

    That is d - 1 on an exact certificate, and the top UNSAT rung of a partial
    one's ladder (issue #4230).
    """
    return int((cert["sides"].get(side) or {}).get("proved_min", cert["d"])) - 1


def side_secs(slug, cert, side, steps):
    """Estimate one side's replay time: the batch log, then the certificate."""
    if slug in steps:
        return sum(steps[slug][side])
    blk = (cert.get("sides") or {}).get(side) or {}
    for rung in blk.get("ladder") or []:
        if rung.get("W") == _rung(cert, side) and rung.get("secs") is not None:
            return rung["secs"]
    return UNKNOWN_REPLAY_SECS if blk.get("secs") is None else blk["secs"]


def step_limits(slug, cert, side, steps, tlim):
    """Return the time limits of the side's solve and of its check.

    One limit for every proof stopped the largest ones each week: 316-8-16
    records a 4,735 s check and was given 1,800 s (December 2026).
    """
    both = side_secs(slug, cert, side, steps)
    solve, check = steps[slug][side] if slug in steps else (both, both)
    return max(tlim, STEP_LIMIT_FACTOR * solve), max(tlim, STEP_LIMIT_FACTOR * check)


def _run(cmd, limit, deadline):
    """Run one tool; return (process or None, seconds taken, limit applied)."""
    if deadline is not None:
        limit = max(1.0, min(limit, deadline - time.time()))
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=limit, check=False)
    except subprocess.TimeoutExpired:
        r = None
    return r, round(time.time() - t0, 1), round(limit)


def _refute(cnf, proof, limits, deadline):
    """Refute a formula and check the refutation; return the outcome and its evidence."""
    r, secs, limit = _run(["kissat", "-q", "--no-binary", cnf, proof], limits[0], deadline)
    blk = {"solve_secs": secs}
    if r is None:
        return blk | {"outcome": "solver_timeout", "detail": f"kissat was stopped after {limit} s"}
    if r.returncode == 10:
        return blk | {"outcome": "satisfiable", "detail": "kissat found a logical under the recorded bound"}
    if r.returncode != 20:
        return blk | {
            "outcome": "tool_error",
            "detail": f"kissat exit {r.returncode}: {(r.stderr or '')[-200:].strip()}",
        }
    c, secs, limit = _run(["drat-trim", cnf, proof], limits[1], deadline)
    blk["check_secs"] = secs
    if c is None:
        return blk | {"outcome": "check_timeout", "detail": f"kissat said UNSAT; drat-trim was stopped after {limit} s"}
    out = (c.stdout or "") + (c.stderr or "")
    if "s VERIFIED" in out:
        return blk | {"outcome": VERIFIED}
    if "s NOT VERIFIED" in out:
        return blk | {"outcome": "proof_rejected", "detail": "drat-trim said NOT VERIFIED"}
    if "s TIMEOUT" in out:
        return blk | {"outcome": "check_timeout", "detail": "kissat said UNSAT; drat-trim reached its own time limit"}
    return blk | {
        "outcome": "tool_error",
        "detail": f"drat-trim gave no verdict, exit {c.returncode}: {out[-200:].strip()}",
    }


def replay_side(slug, cert, side, work, limits, deadline=None):
    """Regenerate, re-refute, and re-check one side of an entry; return a report."""
    with open(os.path.join(ROOT, "codes", slug + ".json"), encoding="utf-8") as f:
        doc = json.load(f)
    t0 = time.time()
    n = doc["n"]
    H = {s: _matrix(doc["checks"][s], n) for s in "XZ"}
    H_same, H_opp = H[side], H["Z" if side == "X" else "X"]
    want, W = _hashes(cert)[side], _rung(cert, side)
    rep = {"slug": slug, "side": side, "W": W, "cnf_sha256": want}
    clauses, nvars = side_cnf(H_opp, _logicals(H_opp, H_same), W)
    cnf = os.path.join(work, f"{slug}-{side}.cnf")
    proof = os.path.join(work, f"{slug}-{side}.proof")
    try:
        got = write_dimacs(clauses, nvars, cnf)
        if got != want:
            # The recorded refutation was of a different formula than this
            # emitter now produces. That is a defect in the emitter or the
            # entry, not a proof of anything, so the side stops here.
            rep["outcome"] = "hash_mismatch"
            rep["detail"] = f"regenerated CNF hashes to {got[:16]}, the certificate recorded {want[:16]}"
        else:
            rep.update(_refute(cnf, proof, limits, deadline))
    finally:
        for p in (cnf, proof):
            if os.path.exists(p):
                os.remove(p)
    rep["secs"] = round(time.time() - t0, 1)
    return rep


def select_shard(items, spec, secs):
    """Partition items by estimated runtime, longest first, into shard ``I/K``.

    Every item goes to the currently lightest shard, which keeps the predicted
    replay time balanced when slug order happens to cluster slow certificates.
    The assignment is deterministic for a fixed set of times. ``main`` passes
    one item per side, so that the two halves of the longest proof can run on
    different machines.
    """
    i_str, _, k_str = spec.partition("/")
    i, k = int(i_str), int(k_str)
    if k < 1 or not 0 <= i < k:
        raise ValueError(f"shard must be I/K with 0 <= I < K, not {spec!r}")
    shards = [[] for _ in range(k)]
    loads = [0.0] * k
    for item in sorted(items, key=lambda x: (-secs[x], x)):
        target = min(range(k), key=lambda shard: (loads[shard], shard))
        shards[target].append(item)
        loads[target] += secs[item]
    return shards[i]


def _write_report(path, shard, reports):
    """Write what this process has replayed so far, whole or not at all."""
    doc = {"commit": os.environ.get("GITHUB_SHA"), "shard": shard, "units": reports}
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(path + ".part", path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("slugs", nargs="*", help="entries to replay")
    ap.add_argument("--all", action="store_true", help="replay every proof_log certificate")
    ap.add_argument("--sample", type=int, default=0, help="replay this many entries chosen by --seed")
    ap.add_argument(
        "--changed",
        default=None,
        metavar="FILE",
        help="first replay the entries FILE names, one per line, quickest side first; "
        f"with --max-minutes, a side is opened only if {STEP_LIMIT_FACTOR:g} times its recorded time fits",
    )
    ap.add_argument("--seed", type=int, default=None, help="which rotating subset; defaults to the day number")
    ap.add_argument(
        "--max-secs",
        type=float,
        default=20.0,
        help="sample only entries whose recorded solve and check time is at most this (default 20)",
    )
    ap.add_argument(
        "--tlim",
        type=int,
        default=900,
        help="per-solve and per-check time limit (default 900); "
        f"a step with a recorded time gets at least {STEP_LIMIT_FACTOR:g} times that",
    )
    ap.add_argument("--json", action="store_true", help="print one JSON report per side")
    ap.add_argument("--report", default=None, metavar="FILE", help="keep every side's outcome in FILE as JSON")
    ap.add_argument(
        "--shard",
        default=None,
        metavar="I/K",
        help="replay only shard I of K of the chosen entries' sides, balanced by "
        "recorded time, so a run can be split across jobs (issue #5578)",
    )
    ap.add_argument(
        "--max-minutes",
        type=float,
        default=None,
        metavar="M",
        help="open no side that is not expected to fit in M minutes, and stop "
        "the tools at M minutes; a side stopped there is a timeout, and the "
        "count left unopened is reported (which is not a failure here)",
    )
    a = ap.parse_args(argv)

    certs = replayable()
    steps = recorded_steps()
    if a.all:
        chosen = sorted(certs)
    elif a.sample:
        pool = quick_pool(certs, steps, a.max_secs)
        seed = a.seed if a.seed is not None else int(time.time() // 86400)
        chosen = sorted(random.Random(seed).sample(pool, min(a.sample, len(pool))))
    else:
        chosen = a.slugs
    changed = []
    if a.changed:
        with open(a.changed, encoding="utf-8") as f:
            changed = sorted(set(f.read().split()))
        chosen = changed + [s for s in chosen if s not in changed]
    missing = [s for s in chosen if s not in certs]
    if missing:
        print(f"not replayable (no proof_log certificate with a replay recipe): {' '.join(missing)}")
        return 2
    units = sides_of({s: certs[s] for s in chosen})
    secs = {(s, side): side_secs(s, certs[s], side, steps) for s, side in units}
    # A pull request is not failed for a slow runner: with --changed, a side is
    # opened only if STEP_LIMIT_FACTOR times its recorded time fits, so the
    # budget leaves a long proof to the weekly run instead of stopping it.
    margin = STEP_LIMIT_FACTOR if a.changed else REPLAY_ESTIMATE_SAFETY_FACTOR
    if a.changed:
        units.sort(key=lambda u: (u[0] not in changed, secs[u], u))
        print(
            f"{len(changed)} changed proof_log certificate(s) to replay by name, {len(chosen) - len(changed)} sampled"
        )
    if a.shard is not None:
        try:
            units = select_shard(units, a.shard, secs)
        except ValueError as e:
            print(e)
            return 2
    if not units:
        print("nothing to replay")
        if a.report:
            _write_report(a.report, a.shard, [])
        return 0
    for tool in ("kissat", "drat-trim"):
        if shutil.which(tool) is None:
            print(f"{tool} is not on PATH")
            return 2

    work = tempfile.mkdtemp(prefix="replay-")
    t0 = time.time()
    deadline = None if a.max_minutes is None else t0 + a.max_minutes * 60
    reports = []
    try:
        for slug, side in units:
            fits = deadline is None or secs[slug, side] * margin < deadline - time.time()
            if fits:
                limits = step_limits(slug, certs[slug], side, steps, a.tlim)
                rep = replay_side(slug, certs[slug], side, work, limits, deadline)
            else:
                rep = {"slug": slug, "side": side, "cnf_sha256": _hashes(certs[slug])[side], "outcome": "unopened"}
            reports.append(rep)
            if a.report:
                _write_report(a.report, a.shard, reports)
            if a.json:
                print(json.dumps(rep, sort_keys=True))
            elif fits:
                detail = f"  {rep['detail']}" if rep.get("detail") else ""
                print(f"{slug} {side}: {rep['outcome']}  {rep.get('secs', 0)} s{detail}")
            elif a.changed:
                print(f"{slug} {side}: unopened  recorded at {secs[slug, side]:g} s, left to the weekly replay")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    against = [r for r in reports if r["outcome"] in CONTRADICTED]
    left = [r for r in reports if r["outcome"] == "unopened"]
    verified = [r for r in reports if r["outcome"] == VERIFIED]
    unfinished = len(reports) - len(verified) - len(against) - len(left)
    print(
        f"{len(verified)} of {len(reports)} sides verified, {len(against)} contradicted, {unfinished} unfinished, "
        + (f"{len(left)} left unopened at the {a.max_minutes:g} min budget, " if left else "")
        + f"{round(time.time() - t0)}s"
    )
    return 1 if against or unfinished else 0


if __name__ == "__main__":
    raise SystemExit(main())
