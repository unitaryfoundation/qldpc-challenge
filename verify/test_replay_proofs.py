"""The proof_log tier is a claim that a refutation can be re-derived.

What is tested is that the replay rejects a certificate whose recorded
formula hash is not what the emitter now produces, since a refutation of
some other formula says nothing about this entry, and that a genuine entry
replays end to end when the solver and checker are present.
"""

import copy
import json
import os
import re
import shutil
import sys
import types

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)

pytest.importorskip("pysat")
import replay_proofs as R  # noqa: E402

TOOLS = all(shutil.which(t) for t in ("kissat", "drat-trim"))


def _one_small():
    """Return the smallest replayable certificate on the board."""
    certs = R.replayable()
    assert certs, "no proof_log certificate carries a replay recipe"
    slug = min(certs, key=lambda s: json.load(open(os.path.join(_ROOT, "codes", s + ".json")))["n"])
    return slug, certs[slug]


@pytest.mark.board
def test_every_proof_log_certificate_is_replayable():
    """A proof_log entry without recipe and hash cannot be audited."""
    for p in os.listdir(os.path.join(_ROOT, "certs")):
        if not p.endswith(".json") or p == "proof_log_batch.jsonl":
            continue
        with open(os.path.join(_ROOT, "certs", p), encoding="utf-8") as f:
            v = json.load(f).get("verification") or {}
        if v.get("level") == "proof_log":
            assert v.get("replay") and v.get("cnf_sha256"), p


@pytest.mark.fullboard
def test_the_sample_is_deterministic_in_the_seed():
    pool = R.quick_pool(R.replayable(), R.recorded_steps(), 20)
    import random

    a = random.Random(7).sample(pool, 5)
    b = random.Random(7).sample(pool, 5)
    assert a == b and len(set(a)) == 5


@pytest.mark.fullboard
@pytest.mark.skipif(not TOOLS, reason="kissat and drat-trim not on PATH")
def test_a_tampered_hash_fails_before_any_solving(tmp_path):
    slug, cert = _one_small()
    bad = copy.deepcopy(cert)
    bad["verification"]["cnf_sha256"] = ";".join(
        f"{p.split('=')[0]}={'0' * 64}" for p in cert["verification"]["cnf_sha256"].split(";")
    )
    for side in "XZ":
        rep = R.replay_side(slug, bad, side, str(tmp_path), (60, 60))
        assert rep["outcome"] == "hash_mismatch"
        assert "solve_secs" not in rep, "a mismatched formula must not be solved"


@pytest.mark.fullboard
@pytest.mark.skipif(not TOOLS, reason="kissat and drat-trim not on PATH")
def test_the_smallest_entry_replays_end_to_end(tmp_path):
    slug, cert = _one_small()
    for side in "XZ":
        rep = R.replay_side(slug, cert, side, str(tmp_path), (120, 120))
        assert rep["outcome"] == R.VERIFIED, rep
    assert os.listdir(tmp_path) == [], "the formula and the proof are working files"


def _fake_tools(tmp_path, monkeypatch, kissat, drat_trim="exit 1"):
    """Put stand-ins for the two tools first on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool, body in (("kissat", kissat), ("drat-trim", drat_trim)):
        (bin_dir / tool).write_text(f"#!/bin/sh\n{body}\n")
        (bin_dir / tool).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.fullboard
@pytest.mark.parametrize(
    ("kissat", "drat_trim", "outcome"),
    [
        ("exit 20", "echo 's VERIFIED'", "verified"),
        ("exit 20", "echo 's NOT VERIFIED'; exit 1", "proof_rejected"),
        ("exit 20", "echo 's TIMEOUT'", "check_timeout"),
        ("exit 20", "exec sleep 30", "check_timeout"),
        ("exit 20", "echo 's MEMORY ALLOCATION ERROR'", "tool_error"),
        ("exit 20", "kill -9 $$", "tool_error"),
        ("exec sleep 30", "echo 's VERIFIED'", "solver_timeout"),
        ("exit 10", "echo 's VERIFIED'", "satisfiable"),
        ("exit 1", "echo 's VERIFIED'", "tool_error"),
    ],
)
def test_each_way_a_replay_can_end_has_its_own_outcome(tmp_path, monkeypatch, kissat, drat_trim, outcome):
    """A drat-trim timeout used to be reported as a kissat one, and any other end as a refuted proof."""
    slug, cert = _one_small()
    _fake_tools(tmp_path, monkeypatch, kissat, drat_trim)
    work = tmp_path / "work"
    work.mkdir()
    rep = R.replay_side(slug, cert, "X", str(work), (1, 1))
    assert rep["outcome"] == outcome, rep
    groups = [{R.VERIFIED}, set(R.CONTRADICTED), set(R.UNFINISHED)]
    assert sum(outcome in g for g in groups) == 1


@pytest.mark.fullboard
def test_the_run_deadline_cuts_a_step_short(tmp_path, monkeypatch):
    slug, cert = _one_small()
    _fake_tools(tmp_path, monkeypatch, "exec sleep 30")
    rep = R.replay_side(slug, cert, "X", str(tmp_path), (9999, 9999), deadline=R.time.time() + 1)
    assert rep["outcome"] == "solver_timeout" and rep["secs"] < 20


def _cert(sides=None, **kw):
    return {"d": 5, "sides": sides or {}, "verification": {"level": "proof_log", "cnf_sha256": "X=aa;Z=bb"}} | kw


def test_time_limits_follow_the_recorded_times():
    """A fixed 1,800 s stopped every check recorded above it, each week."""
    steps = {"long": {"X": (2000, 4700), "Z": (10, 20)}}
    assert R.step_limits("long", _cert(), "X", steps, 1800) == (8000, 18800)
    assert R.step_limits("long", _cert(), "Z", steps, 1800) == (1800, 1800)
    # Not in the log: the certificate's own time for the rung the side rests on.
    ladder = {"proved_min": 4, "secs": 1300, "ladder": [{"W": 2, "secs": 100}, {"W": 3, "secs": 1000}]}
    assert R.side_secs("new", _cert({"X": ladder}), "X", steps) == 1000
    assert R.step_limits("new", _cert({"X": ladder}), "X", steps, 1800) == (4000, 4000)
    assert R.side_secs("new", _cert({"X": {"secs": 7}}), "X", steps) == 7
    assert R.side_secs("new", _cert(), "X", steps) == R.UNKNOWN_REPLAY_SECS


@pytest.mark.board
def test_the_weekly_shards_cover_every_side_once():
    with open(os.path.join(_ROOT, ".github", "workflows", "proof-replay.yml"), encoding="utf-8") as f:
        k = int(re.search(r'^  SHARDS: "(\d+)"$', f.read(), re.M).group(1))
    certs, steps = R.replayable(), R.recorded_steps()
    units = R.sides_of(certs)
    assert len(units) == 2 * len(certs)
    secs = {(s, side): R.side_secs(s, certs[s], side, steps) for s, side in units}
    shards = [R.select_shard(units, f"{i}/{k}", secs) for i in range(k)]
    assert sorted(sum(shards, [])) == units


def test_shards_partition_and_balance_by_recorded_runtime():
    items = ["a", "b", "c", "d", "e", "f"]
    secs = {"a": 12, "b": 11, "c": 10, "d": 9, "e": 2, "f": 1}
    shards = [R.select_shard(items, f"{i}/3", secs) for i in range(3)]
    assert sorted(sum(shards, [])) == items
    assert shards == [["a", "f"], ["b", "e"], ["c", "d"]]
    loads = [sum(secs[s] for s in shard) for shard in shards]
    assert loads == [13, 13, 19]
    for bad in ("3/3", "-1/3", "0/0", "x"):
        with pytest.raises(ValueError):
            R.select_shard(items, bad, secs)


@pytest.fixture
def opened(monkeypatch):
    """Stub the tools and the replay; list the sides that were opened."""
    calls = []

    def fake(slug, cert, side, work, limits, deadline=None):
        calls.append((slug, side))
        return {"slug": slug, "side": side, "cnf_sha256": "aa", "outcome": outcomes.get(slug, "verified"), "secs": 1}

    outcomes = {}
    monkeypatch.setattr(R.shutil, "which", lambda tool: "/usr/bin/" + tool)
    monkeypatch.setattr(R, "replay_side", fake)
    return types.SimpleNamespace(calls=calls, outcomes=outcomes)


def test_a_budget_stops_opening_sides_and_is_reported_not_failed(monkeypatch, capsys, tmp_path, opened):
    """--max-minutes ends the run cleanly; what was not opened is counted, not failed."""
    monkeypatch.setattr(R, "replayable", lambda: {f"e{i}": _cert() for i in range(3)})
    monkeypatch.setattr(R, "recorded_steps", dict)
    report = tmp_path / "r.json"
    rc = R.main(["--all", "--max-minutes", "0", "--report", str(report)])
    assert rc == 0 and opened.calls == []
    assert (
        "0 of 6 sides verified, 0 contradicted, 0 unfinished, 6 left unopened at the 0 min" in capsys.readouterr().out
    )
    assert [u["outcome"] for u in json.loads(report.read_text())["units"]] == ["unopened"] * 6
    rc = R.main(["--all", "--shard", "1/2"])
    assert rc == 0 and opened.calls == [("e0", "Z"), ("e1", "Z"), ("e2", "Z")]
    assert "3 of 3 sides verified" in capsys.readouterr().out


def test_budget_skips_a_side_that_wont_fit_and_runs_smaller_ones(monkeypatch, capsys, opened):
    steps = {"a-long": {"X": (3, 5), "Z": (0, 1)}, "b-short": {"X": (1, 1), "Z": (0, 1)}}
    monkeypatch.setattr(R, "replayable", lambda: {slug: _cert() for slug in steps})
    monkeypatch.setattr(R, "recorded_steps", lambda: steps)
    rc = R.main(["--all", "--max-minutes", "0.1"])
    assert rc == 0 and ("a-long", "X") not in opened.calls and len(opened.calls) == 3
    assert "3 of 4 sides verified, 0 contradicted, 0 unfinished, 1 left unopened" in capsys.readouterr().out


def test_changed_entries_are_replayed_by_name_before_the_sample(tmp_path, monkeypatch, capsys, opened):
    """The draw alone reached a pull request's own certificate only by chance."""
    steps = {f"e{i}": {"X": (1, 0), "Z": (1, 0)} for i in range(20)}
    steps |= {"slow": {"X": (300, 0), "Z": (30, 0)}, "long": {"X": (700, 0), "Z": (100, 0)}}
    monkeypatch.setattr(R, "replayable", lambda: {slug: _cert() for slug in steps})
    monkeypatch.setattr(R, "recorded_steps", lambda: steps)
    changed = tmp_path / "changed.txt"
    changed.write_text("slow\nlong\n")
    assert R.main(["--changed", str(changed), "--sample", "3", "--seed", "1", "--max-minutes", "45"]) == 0
    assert opened.calls[:3] == [("slow", "Z"), ("long", "Z"), ("slow", "X")]
    assert len(opened.calls) == 9 and ("long", "X") not in opened.calls
    out = capsys.readouterr().out
    # 4 x 700 s is over the 45 minutes: said, side by side and in the total
    assert "long X: unopened  recorded at 700 s, left to the weekly replay" in out
    assert "9 of 10 sides verified" in out and "1 left unopened at the 45 min budget" in out
    opened.outcomes["slow"] = "hash_mismatch"
    assert R.main(["--changed", str(changed), "--sample", "3", "--seed", "1"]) == 1
    changed.write_text("absent\n")
    assert R.main(["--changed", str(changed), "--sample", "3"]) == 2
    opened.calls.clear()
    changed.write_text("")
    assert R.main(["--changed", str(changed), "--sample", "3"]) == 0
    assert len(opened.calls) == 6, "with nothing changed, the sample alone"


@pytest.mark.parametrize(
    ("outcome", "count"), [("check_timeout", "0 contradicted, 2 unfinished"), ("satisfiable", "2 contradicted, 0 unf")]
)
def test_a_timeout_and_a_contradiction_both_fail_and_are_counted_apart(monkeypatch, capsys, opened, outcome, count):
    monkeypatch.setattr(R, "replayable", lambda: {"a": _cert(), "b": _cert()})
    monkeypatch.setattr(R, "recorded_steps", dict)
    opened.outcomes["a"] = outcome
    assert R.main(["--all"]) == 1
    out = capsys.readouterr().out
    assert f"2 of 4 sides verified, {count}" in out
    assert f"a X: {outcome}" in out
