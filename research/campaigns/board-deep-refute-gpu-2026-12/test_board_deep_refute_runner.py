"""End-to-end test of run.py against a stand-in for the ris_gpu binary.

The stand-in reads the real RISBATCH1 stream that verify/ris_gpu.py writes and
answers with the lightest logical by exhaustive search over the kernel span, so
the operator it returns passes ris_gpu.py's CPU verification for real. The test
code is codes/16-2-4.json with its X claim inflated to 7, so every unit finds a
logical lighter than the claim.

    uv run --frozen --extra research python -m pytest \
        research/campaigns/board-deep-refute-gpu-2026-12/test_board_deep_refute_runner.py -q
"""

import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import textwrap
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

# The fixture board is cut from codes/16-2-4.json, and CI cannot select a file in
# a hyphenated directory by the entry it names (verify/ci_detect_changes.sh).
pytestmark = pytest.mark.fullboard
# Loaded by path under its own name: other campaign folders have a run.py too.
_spec = importlib.util.spec_from_file_location("board_deep_refute_run", os.path.join(HERE, "run.py"))
run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run)

FAKE = textwrap.dedent(
    r"""
    #!{python}
    import itertools, os, struct, sys
    import numpy as np

    def unpack(buf, rows, words, n):
        a = np.frombuffer(buf, dtype="<u8").reshape(rows, words)
        bits = ((a[:, :, None] >> np.arange(64, dtype=np.uint64)) & np.uint64(1)).astype(np.uint8)
        return bits.reshape(rows, words * 64)[:, :n]

    if os.environ.get("FAKE_RIS_FAIL"):
        sys.exit(3)
    if os.environ.get("FAKE_RIS_SLEEP"):
        import time; time.sleep(float(os.environ["FAKE_RIS_SLEEP"]))
    path = sys.argv[2]
    data = open(path, "rb").read()
    assert data[:9] == b"RISBATCH1"
    off = 9
    _, count = struct.unpack_from("<2i", data, off); off += 8
    for _ in range(count):
        rid, n, kn, kl, nw, trials, batch, k_sub, target, seed = struct.unpack_from("<9iQ", data, off)
        off += struct.calcsize("<9iQ")
        mode, pair = struct.unpack_from("<2i", data, off); off += 8
        W = unpack(data[off:off + kn * nw * 8], kn, nw, n); off += kn * nw * 8
        L = unpack(data[off:off + kl * nw * 8], kl, nw, n); off += kl * nw * 8
        best, sup = n + 1, None
        for coeffs in itertools.product((0, 1), repeat=kn):
            if not any(coeffs):
                continue
            v = (np.array(coeffs, dtype=np.uint8) @ W) % 2
            if ((L @ v) % 2).any() and v.sum() < best:
                best, sup = int(v.sum()), np.flatnonzero(v)
        print(f"request_id={{rid}}")
        print(f"seed={{seed}}")
        print(f"trials={{trials}}")
        print(f"best_weight={{best}}")
        print("support=" + ",".join(str(int(j)) for j in sup))
    """
).lstrip()


@pytest.fixture
def env(tmp_path):
    camp_dir = tmp_path / run.CAMPAIGN_ID
    camp_dir.mkdir()
    shutil.copy(os.path.join(HERE, "campaign.json"), camp_dir / "campaign.json")
    codes = tmp_path / "codes"
    codes.mkdir()
    doc = json.load(open(os.path.join(ROOT, "codes", "16-2-4.json")))
    doc["distance"]["X"]["value"] = 7
    doc["distance"]["d"] = 4
    json.dump(doc, open(codes / "16-2-4.json", "w"))
    targets = tmp_path / "targets.json"
    json.dump(
        {"targets": [{"slug": "16-2-4", "n": 16, "k": 2, "d": 4, "d_X": 7, "d_Z": 4, "rung_C": True}]},
        open(targets, "w"),
    )
    fake = tmp_path / "fake_ris"
    fake.write_text(FAKE.format(python=sys.executable))
    fake.chmod(0o755)
    argv = [
        "--work-dir",
        str(tmp_path / "work"),
        "--codes-dir",
        str(codes),
        "--targets",
        str(targets),
        "--campaign",
        str(camp_dir / "campaign.json"),
        "--stage-dir",
        str(tmp_path / "stage"),
    ]
    return {"tmp": tmp_path, "argv": argv, "fake": str(fake), "codes": codes}


def paths_of(env):
    import argparse

    ns = argparse.Namespace(
        work_dir=env["argv"][1],
        codes_dir=env["argv"][3],
        targets=env["argv"][5],
        campaign=env["argv"][7],
        stage_dir=env["argv"][9],
    )
    return run.Paths(ns)


def cli(env, *args, extra_env=None, check=True):
    """Run one run.py command in its own process.

    The worker installs a SIGTERM handler and starts heartbeat threads, and stage and
    summarize import much of research/; run in-process, any of that would outlive the test
    in pytest's process and reach whatever test the shard runs next (a forked decoder pool
    inherits a signal handler, for one). Only plan and the pure helpers run in-process.
    """
    proc = subprocess.run(  # noqa: PLW1510 - the exit code is asserted below, with the output
        [sys.executable, os.path.join(HERE, "run.py"), *env["argv"], *args],
        capture_output=True,
        text=True,
        timeout=300,
        env={**os.environ, **(extra_env or {})},
    )
    if check:
        assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc


def run_worker(env, extra_env=None):
    return cli(env, "worker", "--rung", "A", "--binary", env["fake"], extra_env=extra_env).stdout


def test_full_pipeline(env):
    a = env["argv"]
    assert run.main(a + ["plan", "--rung", "A", "--chunk-trials", "4000000"]) == 0
    p = paths_of(env)
    plan = json.load(open(p.plan("A")))
    assert len(plan["units"]) == 6  # 2 sides x 3 chunks of 1e7
    seeds = [u["seed"] for u in plan["units"]]
    assert len(set(seeds)) == len(seeds)
    camp = json.load(open(env["argv"][7]))["campaign"]
    assert camp["stopping"][0] == {"type": "planned_complete", "experiments": 6}

    # two workers at once on the same queue: every unit runs exactly once
    cmd = [sys.executable, os.path.join(HERE, "run.py"), *a, "worker", "--rung", "A", "--binary", env["fake"]]
    procs = [subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in range(2)]
    outs = [pr.communicate(timeout=300)[0] for pr in procs]
    assert all(pr.returncode == 0 for pr in procs), outs
    ran = sum(o.count(" claim ") for o in outs)
    assert ran == 6, outs
    for u in plan["units"]:
        r = json.load(open(os.path.join(p.unit("A", u["id"]), "result.json")))
        assert r["status"] == "ok" and r["found"] == 4

    cli(env, "collect", "--rung", "A")
    e = json.load(open(p.readings("A")))["entries"]["16-2-4"]
    assert e["complete"] and e["sides"]["X"]["reading"] == "refuted" and e["sides"]["Z"]["reading"] == "holds"
    assert e["sides"]["X"]["trials_run"] == 10_000_000

    cli(env, "stage", "--handle", "tester", "--date", "2026-12-16")
    rows = json.load(open(os.path.join(p.stage, "stage.json")))["rows"]
    assert rows[0]["d_new"] == 4 and rows[0]["new_slug"] == "16-2-4"
    new = json.load(open(os.path.join(p.stage, "revisions", "16-2-4.json")))
    assert new["distance"]["X"]["value"] == 4
    assert new["distance"]["X"]["witness_provenance"]["tool"].startswith("verify/ris_gpu.py")
    assert "revision_harvest" not in new["provenance"]["notes"]
    body = open(os.path.join(p.stage, "revisions", "16-2-4.body.md")).read()
    assert "verify/ris_gpu.py" in body and "revision_harvest" not in body

    out = env["tmp"] / "summary.json"
    cli(env, "summarize", "--status", "completed", "--out", str(out))
    summary = json.loads(out.read_text())
    assert len(summary["experiments"]) == 6
    assert summary["status"] == "completed"
    assert summary["stopped_by"]["type"] == "planned_complete"


def test_replan_clears_give_up_when_entry_changes(env):
    a = env["argv"]
    run.main(a + ["plan", "--rung", "A", "--chunk-trials", "10000000"])
    p = paths_of(env)
    doc = json.load(open(env["codes"] / "16-2-4.json"))
    doc["distance"]["X"]["value"] = 6
    json.dump(doc, open(env["codes"] / "16-2-4.json", "w"))
    run_worker(env)
    run.main(a + ["plan", "--rung", "A", "--chunk-trials", "10000000", "--force"])
    run_worker(env)
    states = {run.unit_state(p.unit("A", u["id"])) for u in json.load(open(p.plan("A")))["units"]}
    assert states == {"done"}


def test_failure_is_retried_then_given_up(env):
    a = env["argv"]
    run.main(a + ["plan", "--rung", "A", "--chunk-trials", "10000000"])
    p = paths_of(env)
    for _ in range(run.MAX_ATTEMPTS):
        run_worker(env, extra_env={"FAKE_RIS_FAIL": "1"})
    states = [run.unit_state(p.unit("A", u["id"])) for u in json.load(open(p.plan("A")))["units"]]
    assert states == ["failed", "failed"]
    # a further worker does nothing, and the journals hold errors, not readings
    assert "0 units" in run_worker(env, extra_env={"FAKE_RIS_FAIL": "1"})
    out = env["tmp"] / "summary.json"
    cli(env, "summarize", "--out", str(out))
    assert len(json.loads(out.read_text())["errors"]) == 2 * run.MAX_ATTEMPTS


def test_stale_claim_is_taken_over(env):
    a = env["argv"]
    run.main(a + ["plan", "--rung", "A", "--chunk-trials", "10000000"])
    p = paths_of(env)
    unit = json.load(open(p.plan("A")))["units"][0]
    unit_dir = p.unit("A", unit["id"])
    claim = run.try_claim(unit_dir, stale_minutes=15)
    assert claim and run.try_claim(unit_dir, stale_minutes=15) is None
    old = time.time() - 3600
    os.utime(
        os.path.join(claim, "heartbeat") if os.path.exists(os.path.join(claim, "heartbeat")) else claim, (old, old)
    )
    assert run.try_claim(unit_dir, stale_minutes=15) is not None


def test_changed_entry_is_not_run(env):
    a = env["argv"]
    run.main(a + ["plan", "--rung", "A", "--chunk-trials", "10000000"])
    p = paths_of(env)
    doc = json.load(open(env["codes"] / "16-2-4.json"))
    doc["distance"]["X"]["value"] = 6
    json.dump(doc, open(env["codes"] / "16-2-4.json", "w"))
    run_worker(env)
    states = {run.unit_state(p.unit("A", u["id"])) for u in json.load(open(p.plan("A")))["units"]}
    assert states == {"failed"}


def test_stop_file_drains_and_the_signal_handler_is_restored(env):
    a = env["argv"]
    run.main(a + ["plan", "--rung", "A", "--chunk-trials", "10000000"])
    p = paths_of(env)
    open(p.stop_file(), "w").close()
    before = signal.getsignal(signal.SIGTERM)
    # in-process on purpose, and safe: with STOP present the worker runs no unit and starts no thread
    assert run.worker(p, "A", binary=env["fake"], log=lambda *_: None) == 0
    assert signal.getsignal(signal.SIGTERM) is before


def test_rung_c_adds_inconclusive_entries(env):
    p = paths_of(env)
    targets = json.load(open(p.targets))
    targets["targets"][0]["rung_C"] = False
    json.dump(targets, open(p.targets, "w"))
    os.makedirs(p.rung("B"), exist_ok=True)
    run.write_json(
        p.readings("B"),
        {"entries": {"16-2-4": {"sides": {"X": {"reading": "holds"}, "Z": {"reading": "inconclusive"}}}}},
    )
    plan = run.plan_rung(p, "C", chunk_trials=500_000_000)
    assert plan["added"] == {"16-2-4": "rung B inconclusive on Z"}
    assert len(plan["units"]) == 4 and {u["pair_depth"] for u in plan["units"]} == {32}


def test_plan_skips_entries_that_are_no_longer_targets(env, monkeypatch, capsys):
    """Gone, exact and dominated entries get no unit, and the seeds of the rest do not move."""
    p = paths_of(env)
    base = json.load(open(env["codes"] / "16-2-4.json"))
    other = json.load(open(os.path.join(ROOT, "codes", "7-1-3.json")))
    json.dump(base, open(env["codes"] / "16-2-4-old.json", "w"))
    json.dump(other, open(env["codes"] / "7-1-3.json", "w"))
    names = ["1-1-1-gone", "7-1-3", "16-2-4-old", "16-2-4"]
    json.dump({"targets": [{"slug": s, "rung_C": True} for s in names]}, open(p.targets, "w"))
    # 7-1-3 has a committed exact certificate; make -old dominated by raising its peer's k in the summary only
    import board_index

    rows = board_index.load(code_dir=p.codes)
    next(r for r in rows if r["slug"] == "16-2-4")["k"] += 1
    monkeypatch.setattr(board_index, "load", lambda **kw: rows)

    plan = run.plan_rung(p, "A", chunk_trials=10_000_000)
    assert plan["skipped"] == {"1-1-1-gone": "gone", "7-1-3": "exact", "16-2-4-old": "dominated"}
    assert "3 (1 gone, 1 exact, 1 dominated)" in capsys.readouterr().out
    base_seed = run.RUNGS["A"]["base_seed"]
    assert {(u["id"], u["seed"]) for u in plan["units"]} == {
        ("16-2-4.X.c00", run.unit_seed(base_seed, 3, "X", 0)),
        ("16-2-4.Z.c00", run.unit_seed(base_seed, 3, "Z", 0)),
    }

    # an entry that already has a result in this rung stays in a new plan, so collect still reads it
    done = p.unit("A", "16-2-4-old.X.c00")
    os.makedirs(done)
    run.write_json(os.path.join(done, "result.json"), {"status": "ok"})
    plan = run.plan_rung(p, "A", chunk_trials=10_000_000, force=True)
    assert "16-2-4-old" not in plan["skipped"] and "16-2-4-old.X.c00" in {u["id"] for u in plan["units"]}


def test_calibration_estimates_leave_out_stale_targets(env, monkeypatch):
    p = paths_of(env)
    monkeypatch.setattr(run, "stale_targets", lambda paths, targets: {"16-2-4": "exact"})
    monkeypatch.setattr(run, "fit_power_law", lambda pts: (1e-9, 1.0))
    json.dump({"targets": json.load(open(p.targets))["targets"] * 2}, open(p.targets, "w"))
    cal = run.calibrate(p, binary=env["fake"], plain_trials=10, deep_trials=10, log=lambda *_: None)
    assert {r: e["entries"] for r, e in cal["estimates"].items()} == {"A": 0, "B": 0, "C": 0}


def test_fit_power_law():
    a, b = run.fit_power_law([(100, 1000, 1.0), (1000, 1000, 100.0)])
    assert abs(b - 2.0) < 1e-9
    assert abs(a * 100**b * 1000 - 1.0) < 1e-9
