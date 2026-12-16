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
import subprocess
import sys
import textwrap
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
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

    readings = run.collect(p, "A")
    e = readings["entries"]["16-2-4"]
    assert e["complete"] and e["sides"]["X"]["reading"] == "refuted" and e["sides"]["Z"]["reading"] == "holds"
    assert e["sides"]["X"]["trials_run"] == 10_000_000

    rows = run.stage(p, handle="tester", date="2026-12-16")
    assert rows[0]["d_new"] == 4 and rows[0]["new_slug"] == "16-2-4"
    new = json.load(open(os.path.join(p.stage, "revisions", "16-2-4.json")))
    assert new["distance"]["X"]["value"] == 4
    assert new["distance"]["X"]["witness_provenance"]["tool"].startswith("verify/ris_gpu.py")
    assert "revision_harvest" not in new["provenance"]["notes"]
    body = open(os.path.join(p.stage, "revisions", "16-2-4.body.md")).read()
    assert "verify/ris_gpu.py" in body and "revision_harvest" not in body

    summary = run.summarize(p, status_word="completed", out=str(env["tmp"] / "summary.json"))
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
    run.worker(p, "A", binary=env["fake"], log=lambda *_: None)
    run.main(a + ["plan", "--rung", "A", "--chunk-trials", "10000000", "--force"])
    run.worker(p, "A", binary=env["fake"], log=lambda *_: None)
    states = {run.unit_state(p.unit("A", u["id"])) for u in json.load(open(p.plan("A")))["units"]}
    assert states == {"done"}


def test_failure_is_retried_then_given_up(env, monkeypatch):
    a = env["argv"]
    run.main(a + ["plan", "--rung", "A", "--chunk-trials", "10000000"])
    p = paths_of(env)
    monkeypatch.setenv("FAKE_RIS_FAIL", "1")
    for _ in range(run.MAX_ATTEMPTS):
        run.worker(p, "A", binary=env["fake"], log=lambda *_: None)
    states = [run.unit_state(p.unit("A", u["id"])) for u in json.load(open(p.plan("A")))["units"]]
    assert states == ["failed", "failed"]
    # a further worker does nothing, and the journals hold errors, not readings
    assert run.worker(p, "A", binary=env["fake"], log=lambda *_: None) == 0
    summary = run.summarize(p, out=str(env["tmp"] / "summary.json"))
    assert len(summary["errors"]) == 2 * run.MAX_ATTEMPTS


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
    run.worker(p, "A", binary=env["fake"], log=lambda *_: None)
    states = {run.unit_state(p.unit("A", u["id"])) for u in json.load(open(p.plan("A")))["units"]}
    assert states == {"failed"}


def test_stop_file_drains(env):
    a = env["argv"]
    run.main(a + ["plan", "--rung", "A", "--chunk-trials", "10000000"])
    p = paths_of(env)
    open(p.stop_file(), "w").close()
    assert run.worker(p, "A", binary=env["fake"], log=lambda *_: None) == 0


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


def test_fit_power_law():
    a, b = run.fit_power_law([(100, 1000, 1.0), (1000, 1000, 100.0)])
    assert abs(b - 2.0) < 1e-9
    assert abs(a * 100**b * 1000 - 1.0) < 1e-9
