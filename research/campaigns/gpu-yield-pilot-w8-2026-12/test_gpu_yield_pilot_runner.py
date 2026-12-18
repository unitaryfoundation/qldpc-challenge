"""Tests of run.py: the allocation rule in-process, and the three workers end to end in subprocesses.

The GPU binary is a stand-in that reads the real RISBATCH1 stream verify/ris_gpu.py
writes and answers with the lightest logical by exhaustive search over the kernel
span, so ris_gpu.py's CPU verification of what it returns is real. The arm is a tiny
bivariate-bicycle setting (l = 4, m = 3, n = 24) so that search is cheap.

The gate is a stand-in too: it runs the verifier's structural half on the staged
document and writes a verdict that calls it board-advancing. The real
research/kit/coordination.py gate loads the committed board, a cold pass of minutes on a
CI runner, so the test that runs it is opt-in: set YIELD_PILOT_REAL_GATE=1.

    uv run --frozen --extra research python -m pytest \
        research/campaigns/gpu-yield-pilot-w8-2026-12/test_gpu_yield_pilot_runner.py -q
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import textwrap

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
# Loaded by path under its own name: other campaign folders have a run.py too.
_spec = importlib.util.spec_from_file_location("gpu_yield_pilot_run", os.path.join(HERE, "run.py"))
run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run)

FAKE = textwrap.dedent(
    r"""
    #!{python}
    import os, struct, sys
    import numpy as np

    def unpack(buf, rows, words, n):
        a = np.frombuffer(buf, dtype="<u8").reshape(rows, words)
        bits = ((a[:, :, None] >> np.arange(64, dtype=np.uint64)) & np.uint64(1)).astype(np.uint8)
        return bits.reshape(rows, words * 64)[:, :n]

    if os.environ.get("FAKE_RIS_FAIL"):
        sys.exit(3)
    data = open(sys.argv[2], "rb").read()
    assert data[:9] == b"RISBATCH1"
    off = 9
    _, count = struct.unpack_from("<2i", data, off); off += 8
    for _ in range(count):
        rid, n, kn, kl, nw, trials, batch, k_sub, target, seed = struct.unpack_from("<9iQ", data, off)
        off += struct.calcsize("<9iQ")
        mode, pair = struct.unpack_from("<2i", data, off); off += 8
        W = unpack(data[off:off + kn * nw * 8], kn, nw, n).astype(np.int64); off += kn * nw * 8
        L = unpack(data[off:off + kl * nw * 8], kl, nw, n).astype(np.int64); off += kl * nw * 8
        coeffs = ((np.arange(1, 2 ** kn)[:, None] >> np.arange(kn)) & 1).astype(np.int64)
        V = (coeffs @ W) % 2
        logical = ((V @ L.T) % 2).any(axis=1)
        wt = np.where(logical, V.sum(axis=1), n + 1)
        i = int(np.argmin(wt))
        print(f"request_id={{rid}}")
        print(f"seed={{seed}}")
        print(f"trials={{trials}}")
        print(f"best_weight={{int(wt[i])}}")
        print("support=" + ",".join(str(int(j)) for j in np.flatnonzero(V[i])))
    """
).lstrip()


FAKE_GATE = textwrap.dedent(
    r"""
    import json, sys
    sys.path[:0] = [{kit!r}, {verify!r}]
    from coordination import verdict_path
    from prescreen import preflight

    path = next(a for a in sys.argv[1:] if a.endswith(".json"))
    doc = json.load(open(path))
    ok = preflight(doc)["ok"]
    verdict = {{
        "passed": ok,
        "submittable": ok,
        "gates": {{"novelty": {{"board_advancing": ok, "cell": "test", "dominated_by": []}}}},
        "deep_verify": {{"status": "ran", "corrected_d": doc["distance"]["d"], "submittable": ok}},
    }}
    json.dump(verdict, open(verdict_path(path), "w"))
    sys.exit(0 if ok else 1)
    """
).lstrip()


def tiny_arms(gate_script=None):
    cfg = json.load(open(os.path.join(HERE, "arms.json")))
    cfg["cell"] = {"max_weight": 6, "n": [20, 30], "name": "unrestricted~weight-6"}
    cfg["arms"] = {
        "bb": {
            "family": "bivariate-bicycle",
            "index": 1,
            "kwargs": {"l_range": [4, 4], "m_range": [3, 3], "weight": 3},
            "sampler": "sample_bb",
        }
    }
    cfg["screen"].update(backend="numpy", batch_draws=64, board=None)
    cfg["confirm"]["rungs"] = [{"pair_depth": 0, "trials": 1000}, {"pair_depth": 0, "trials": 1000}]
    cfg["gate"] = {"timeout_hours": 0.25, "trials": 2000}
    if gate_script:
        cfg["gate"]["command"] = [sys.executable, gate_script]
    return cfg


@pytest.fixture
def env(tmp_path):
    camp = tmp_path / "campaign.json"
    shutil.copy(os.path.join(HERE, "campaign.json"), camp)
    gate = tmp_path / "fake_gate.py"
    gate.write_text(FAKE_GATE.format(kit=os.path.join(ROOT, "research", "kit"), verify=os.path.join(ROOT, "verify")))
    arms = tmp_path / "arms.json"
    json.dump(tiny_arms(str(gate)), open(arms, "w"))
    codes = tmp_path / "codes"  # an empty board: nothing dominates the test code
    codes.mkdir()
    fake = tmp_path / "fake_ris"
    fake.write_text(FAKE.format(python=sys.executable))
    fake.chmod(0o755)
    argv = [
        "--work-dir",
        str(tmp_path / "work"),
        "--codes-dir",
        str(codes),
        "--campaign",
        str(camp),
        "--arms",
        str(arms),
        "--stage-dir",
        str(tmp_path / "stage"),
    ]
    return {"tmp": tmp_path, "argv": argv, "fake": str(fake), "codes": codes, "arms": str(arms)}


def cli(env, *args, extra_env=None, check=True):
    """Run one run.py command in its own process.

    Workers install a SIGTERM handler, start heartbeat threads, and import much of
    research/; run in-process, any of that would outlive the test in pytest's process
    and reach whatever test the shard runs next.
    """
    proc = subprocess.run(  # noqa: PLW1510 - the exit code is asserted below, with the output
        [sys.executable, os.path.join(HERE, "run.py"), *env["argv"], *args],
        capture_output=True,
        text=True,
        timeout=600,
        env={**os.environ, **(extra_env or {})},
    )
    if check:
        assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc


def paths_of(env):
    import argparse

    a = env["argv"]
    ns = argparse.Namespace(work_dir=a[1], codes_dir=a[3], campaign=a[5], arms=a[7], stage_dir=a[9])
    return run.Paths(ns)


# --- the allocation rule ----------------------------------------------------------------------
def usage(**arms):
    base = {"advances": 0, "gpu_hours": 0.0, "cpu_hours": 0.0, "pending": 0, "in_flight": 0}
    base.update(screened=0, queued=0, dropped=0, gate_passed=0)
    return {a: {**base, **u} for a, u in arms.items()}


CFG = {
    "allocation": {"close_ratio": 0.3333, "pilot_cpu_hours": 2000, "pilot_gpu_hours": 400, "tranche_gpu_hours": 2000},
    "arms": {"a": {}, "b": {}, "c": {}},
}


def test_pilot_waits_until_every_arm_is_settled():
    alloc = run.initial_allocation(CFG)
    u = usage(a={"gpu_hours": 400}, b={"gpu_hours": 400}, c={"gpu_hours": 120})
    assert run.decide(alloc, u, CFG, (20000, 20000)) is None
    u["c"]["gpu_hours"] = 400
    u["c"]["in_flight"] = 1  # a candidate still at the gate keeps the pilot open
    assert run.decide(alloc, u, CFG, (20000, 20000)) is None


def test_pilot_closes_barren_arms_and_splits_by_smoothed_yield():
    alloc = run.initial_allocation(CFG)
    u = usage(
        a={"gpu_hours": 400, "advances": 3},
        b={"gpu_hours": 400, "advances": 1},
        c={"gpu_hours": 50, "cpu_hours": 2000},  # out of CPU with an empty queue: settled, and barren
    )
    new = run.decide(alloc, u, CFG, (20000, 20000))
    assert new["phase"] == "commit" and new["tranche"] == 1
    assert new["arms"]["c"]["state"] == "closed"
    assert new["arms"]["c"]["rate_upper_95"] == pytest.approx(3 / 50)
    share_a = new["arms"]["a"]["gpu_hours_cap"] - 400
    share_b = new["arms"]["b"]["gpu_hours_cap"] - 400
    assert share_a + share_b == pytest.approx(2000)
    assert share_a / share_b == pytest.approx(4 / 2)  # (3 + 1) / 400 against (1 + 1) / 400


def test_commit_closes_an_arm_below_a_third_of_the_best_and_stops_when_spent():
    alloc = run.initial_allocation(CFG)
    alloc["phase"], alloc["tranche"] = "commit", 1
    alloc["arms"]["c"]["state"] = "closed"
    alloc["arms"]["a"].update(gpu_hours_cap=1000, cpu_hours_cap=3000)
    alloc["arms"]["b"].update(gpu_hours_cap=1000, cpu_hours_cap=3000)
    u = usage(a={"gpu_hours": 1000, "advances": 9}, b={"gpu_hours": 1000, "advances": 1}, c={"gpu_hours": 50})
    new = run.decide(alloc, u, CFG, (20000, 20000))
    assert new["arms"]["b"]["state"] == "closed" and new["arms"]["a"]["state"] == "open"
    assert new["arms"]["a"]["gpu_hours_cap"] == pytest.approx(3000)
    spent = run.decide(alloc, u, CFG, (2050, 20000))
    assert spent["phase"] == "done"


# --- the workers end to end -------------------------------------------------------------------
def pipeline(env):
    """Init, one screen batch, one confirmation, one gate: returns the candidate's directory and records."""
    cli(env, "init")
    out = cli(env, "screen-worker", "--max-units", "1", "--idle-exit-minutes", "0").stdout
    assert "queued [[24,4," in out, out
    paths = paths_of(env)
    queued = sorted(os.listdir(paths.arm_candidates("bb")))
    assert queued
    batch = json.load(open(os.path.join(paths.batches("bb"), "000000", "result.json")))
    assert batch["status"] == "ok" and batch["in_cell"] == batch["drawn"] == 64

    cli(env, "confirm-worker", "--binary", env["fake"], "--max-units", "1", "--idle-exit-minutes", "0")
    cdir = os.path.join(paths.arm_candidates("bb"), queued[0])
    confirm = json.load(open(os.path.join(cdir, "confirm.json")))
    assert confirm["outcome"] == "confirmed" and confirm["flat"]
    cand = json.load(open(os.path.join(cdir, "candidate.json")))
    assert confirm["d"] <= cand["d_screen"]
    assert sorted(confirm["sides"]) == ["X", "Z"]
    assert len(os.listdir(os.path.join(cdir, "gpu"))) >= 4  # two rungs, two sides

    cli(env, "gate-worker", "--handle", "@tester", "--max-units", "1", "--idle-exit-minutes", "0")
    gate = json.load(open(os.path.join(cdir, "gate.json")))
    assert gate["outcome"] == "gated", gate
    assert gate["passed"], gate
    staged = json.load(open(gate["staged"]))
    assert staged["distance"]["d"] == confirm["d"]
    assert os.path.exists(gate["verdict"])
    return queued, gate


def test_screen_confirm_gate_end_to_end(env):
    queued, gate = pipeline(env)
    assert gate["advance"]  # the stand-in gate calls every valid code board-advancing

    table = cli(env, "status").stdout
    assert "bb" in table
    budget = json.loads(cli(env, "budget", queued[0][:12]).stdout)
    assert budget["ris_trials_per_side"] == 2000 and budget["gpu_hours"] >= 0
    cli(env, "summarize", "--out", str(env["tmp"] / "summary.json"))
    summary = json.load(open(env["tmp"] / "summary.json"))
    assert summary["campaign_id"] == run.CAMPAIGN_ID
    table = json.load(open(env["tmp"] / "yield.json"))["arms"]["bb"]
    assert table["gated"] == 1 and table["advances"] == 1
    assert summary["survivors"], summary  # the gate-passed code is a ledger survivor


@pytest.mark.skipif(
    os.environ.get("YIELD_PILOT_REAL_GATE") != "1",
    reason="loads the committed board (minutes on a CI runner); set YIELD_PILOT_REAL_GATE=1",
)
def test_the_real_gate_passes_a_confirmed_candidate(env, board_memo):
    cfg = json.load(open(env["arms"]))
    cfg["gate"].pop("command")
    json.dump(cfg, open(env["arms"], "w"))
    _, gate = pipeline(env)
    verdict = json.load(open(gate["verdict"]))
    assert verdict["passed"] and "novelty" in verdict["gates"]
    assert gate["board_advancing"] == bool(verdict["gates"]["novelty"]["board_advancing"])


def test_a_found_logical_that_lets_the_board_dominate_drops_the_candidate(env):
    """A candidate queued at an inflated screen distance; the GPU finds d = 4, where a board entry dominates it."""
    import numpy as np
    import search  # on sys.path since run.py was loaded
    from css import compute_k

    # the first draw that encodes something; its distance is at most 4 at this size
    spec, HX, HZ, k = next(
        (spec, HX, HZ, int(compute_k(HX, HZ)))
        for spec, HX, HZ in search.sample_bb(64, l_range=(4, 4), m_range=(3, 3), weight=3, seed=7)
        if compute_k(HX, HZ) >= 2
    )
    checks = {
        "X": [[int(q) for q in np.flatnonzero(r)] for r in HX],
        "Z": [[int(q) for q in np.flatnonzero(r)] for r in HZ],
    }
    entry = {"n": 24, "k": k + 2, "code_type": "CSS", "distance": {"d": 4}, "checks": checks}
    json.dump(entry, open(env["codes"] / "24-board.json", "w"))
    cli(env, "init")
    paths = paths_of(env)
    fp = "ab" * 32
    cdir = os.path.join(paths.arm_candidates("bb"), fp)
    os.makedirs(cdir)
    cand = {
        "arm": "bb",
        "family": "bivariate-bicycle",
        "fingerprint": fp,
        "spec": spec,
        "n": 24,
        "k": k,
        "d_screen": 20,
        "w": 6,
        "efficiency": 1.0,
        "checks": checks,
        "witness": None,
    }
    json.dump(cand, open(os.path.join(cdir, "candidate.json"), "w"))
    out = cli(env, "confirm-worker", "--binary", env["fake"], "--max-units", "1", "--idle-exit-minutes", "0").stdout
    confirm = json.load(open(os.path.join(cdir, "confirm.json")))
    assert confirm["outcome"] == "dropped", out
    assert confirm["after"] == "R1X"  # dropped on the first step: the Z side and rung 2 were never paid for
    assert confirm["dominated_by"]
    assert not os.path.exists(os.path.join(cdir, "gpu", "R1Z.json"))


def test_a_failing_binary_is_retried_then_the_candidate_fails(env):
    cli(env, "init")
    cli(env, "screen-worker", "--max-units", "1", "--idle-exit-minutes", "0")
    paths = paths_of(env)
    fp = sorted(os.listdir(paths.arm_candidates("bb")))[0]
    cdir = os.path.join(paths.arm_candidates("bb"), fp)
    for _ in range(run.MAX_ATTEMPTS + 1):
        cli(
            env,
            "confirm-worker",
            "--binary",
            env["fake"],
            "--max-units",
            "1",
            "--idle-exit-minutes",
            "0",
            extra_env={"FAKE_RIS_FAIL": "1"},
        )
    assert run.candidate_state(cdir) == "failed"
    assert len([f for f in os.listdir(os.path.join(cdir, "gpu")) if f.startswith("attempt-")]) == run.MAX_ATTEMPTS
    journals = os.listdir(paths.journals())
    errors = []
    for j in journals:
        for line in open(os.path.join(paths.journals(), j)):
            errors += json.loads(line)["errors"]
    assert len(errors) == run.MAX_ATTEMPTS  # three failures are three distinct errors


def test_stop_file_drains_every_worker(env):
    cli(env, "init")
    paths = paths_of(env)
    open(paths.stop_file(), "w").close()
    for cmd in ("screen-worker", "gate-worker"):
        extra = ["--handle", "@tester"] if cmd == "gate-worker" else []
        out = cli(env, cmd, *extra).stdout
        assert "draining" in out and "0 units" in out
