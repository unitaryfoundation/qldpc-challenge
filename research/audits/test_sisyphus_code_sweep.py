"""The code-level Sisyphus sweep reads corrections out of git, classifies a search, and scores a rule correctly.

The search is stood in for by a small script wherever the test is about the
sweep's own logic, so those tests run without Sisyphus installed; one test
runs the real search and is skipped where the package is absent. The code is
the Steane code written out here, over-claimed where a test needs an
over-claim. No board entry and no board history is read: the git history a
test walks is a repository it makes.
"""

import importlib.util
import json
import os
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))


def _module():
    spec = importlib.util.spec_from_file_location(
        "sisyphus_code_sweep_mod", os.path.join(_HERE, "sisyphus_code_sweep.py")
    )
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


SW = _module()

_HAMMING = [[3, 4, 5, 6], [1, 2, 5, 6], [0, 2, 4, 6]]
_LOGICAL = [0, 1, 2]  # weight 3, in the kernel of the checks and outside their row space


def _steane(d=3, x=None, z=None, witness=True):
    """Return a Steane-code document claiming d, with side values x and z (default d)."""
    doc = {"code_type": "CSS", "n": 7, "k": 1, "family": "other", "checks": {"X": _HAMMING, "Z": _HAMMING}}
    doc["distance"] = {"d": d}
    for side, value in (("X", x or d), ("Z", z or d)):
        doc["distance"][side] = {"value": value, "confidence": "upper_bound"}
        if witness:
            doc["distance"][side]["witness"] = list(range(value))
    return doc


def _write(tmp_path, doc, name="doc.json"):
    path = tmp_path / name
    path.write_text(json.dumps(doc))
    return str(path)


def _stand_in(tmp_path, body):
    script = tmp_path / "stand_in.py"
    script.write_text(body)
    return [sys.executable, str(script)]


def _answer(lightest, witness, t_best=0.5):
    rec = {
        "version": "stand-in",
        "lightest": lightest,
        "witness": witness,
        "steps": 1,
        "search_seconds": 1.0,
        "setup_seconds": 0.2,
        "t_best": t_best,
    }
    return f"print({(SW.MARKER + json.dumps(rec))!r})\n"


def test_the_rule_scales_with_the_distance_between_its_bounds():
    assert SW.cap_seconds(1) == SW.CAP_MIN and SW.cap_seconds(1000) == SW.CAP_MAX
    assert SW.cap_seconds(20) == SW.CAP_PER_WEIGHT * 20


# ------------------------------------------------------------------ one search


def test_a_valid_logical_below_the_target_is_a_refutation(tmp_path):
    path = _write(tmp_path, _steane(5))
    rec = SW.run_side(path, "X", 5, 5, seconds=1, command=_stand_in(tmp_path, _answer(3, _LOGICAL, 0.7)))
    assert rec["status"] == "refuted" and rec["witness"] == _LOGICAL and rec["lightest"] == 3
    assert SW.caught_at(rec) == 0.7


def test_a_logical_below_the_side_value_but_not_below_d_is_a_side_find(tmp_path):
    path = _write(tmp_path, _steane(3, x=5))
    rec = SW.run_side(path, "X", 5, 3, seconds=1, command=_stand_in(tmp_path, _answer(3, _LOGICAL)))
    assert rec["status"] == "side" and rec["witness"] == _LOGICAL and SW.caught_at(rec) is None


def test_a_logical_at_the_value_is_no_find(tmp_path):
    path = _write(tmp_path, _steane(3))
    rec = SW.run_side(path, "Z", 3, 3, seconds=1, command=_stand_in(tmp_path, _answer(3, _LOGICAL)))
    assert rec["status"] == "ok" and "witness" not in rec


@pytest.mark.parametrize("bad", [[0, 1], [3, 4, 5, 6], [0, 0, 1], [0, 1, 9], [0, 1, 3]])
def test_a_lighter_proposal_that_is_no_logical_of_that_weight_is_rejected(tmp_path, bad):
    """Wrong length, a stabilizer, a repeated qubit, a qubit off the code, and a word the checks detect."""
    path = _write(tmp_path, _steane(5))
    weight = 3 if bad != [3, 4, 5, 6] else 4
    rec = SW.run_side(path, "X", 5, 5, seconds=1, command=_stand_in(tmp_path, _answer(weight, bad)))
    assert rec["status"] == "rejected" and "witness" not in rec


def test_a_child_that_fails_is_a_crash(tmp_path):
    path = _write(tmp_path, _steane(3))
    rec = SW.run_side(path, "X", 3, 3, seconds=1, command=_stand_in(tmp_path, "import sys\nsys.exit(3)\n"))
    assert rec["status"] == "crash" and rec["returncode"] == 3


def test_a_child_that_hangs_is_killed(tmp_path):
    path = _write(tmp_path, _steane(3))
    body = "import time\ntime.sleep(600)\n"
    rec = SW.run_side(path, "X", 3, 3, seconds=1, grace=1, command=_stand_in(tmp_path, body))
    assert rec["status"] == "timeout" and rec["wall_seconds"] < 60


def test_the_real_search_refutes_an_overclaim_and_leaves_an_honest_claim(tmp_path):
    pytest.importorskip("sisyphus_qec")
    over = SW.run_side(_write(tmp_path, _steane(5), "over.json"), "X", 5, 5, seconds=5)
    assert over["status"] == "refuted" and over["lightest"] == 3 and SW.caught_at(over) is not None
    assert SW.valid_witness(_steane(5), "X", over["witness"], 3)
    honest = SW.run_side(_write(tmp_path, _steane(3), "honest.json"), "Z", 3, 3, seconds=5)
    assert honest["status"] == "ok" and honest["lightest"] == 3


# ------------------------------------------------------------ the recall set


def test_a_correction_names_its_lowered_sides_and_their_targets():
    sides = SW.correction(_steane(5, x=5, z=7), _steane(3, x=3, z=6))
    assert sides["X"] == {"old": 5, "new": 3, "entry_level": True, "target": 5, "tool": None}
    assert sides["Z"]["entry_level"] is False and sides["Z"]["target"] == 7


def test_what_is_not_a_correction_names_no_side():
    old = _steane(5)
    other = _steane(3)
    other["checks"] = {"X": _HAMMING[:2], "Z": _HAMMING}
    exact = _steane(5)
    exact["distance"]["X"]["confidence"] = "exact"
    assert SW.correction(old, _steane(5)) == {}  # nothing lowered
    assert SW.correction(old, other) == {}  # another code
    assert SW.correction(old, _steane(3, witness=False)) == {}  # no witness at the new value
    assert set(SW.correction(exact, _steane(3))) == {"Z"}  # an exact side is not an upper bound to lower
    assert SW.correction(_steane(3), _steane(5)) == {}  # a raise


def _repo(tmp_path):
    root = tmp_path / "repo"
    (root / "codes").mkdir(parents=True)
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com")
    env.update(GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")

    def git(*args):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=env)

    git("init", "-q")
    return root, git


def test_the_recall_set_is_read_from_history(tmp_path):
    """A rename that lowers d, an in-place side lowering, and an edit that lowers nothing."""
    root, git = _repo(tmp_path)
    (root / "codes" / "7-1-5.json").write_text(json.dumps(_steane(5), indent=1))
    (root / "codes" / "7-1-3-b.json").write_text(json.dumps(_steane(3, z=6), indent=1))
    git("add", "-A")
    git("commit", "-q", "-m", "two entries (#1)")
    git("mv", "codes/7-1-5.json", "codes/7-1-3.json")
    (root / "codes" / "7-1-3.json").write_text(json.dumps(_steane(3), indent=1))
    git("add", "-A")
    git("commit", "-q", "-m", "Distance revision: [[7,1,5]] -> [[7,1,3]] (#2)")
    (root / "codes" / "7-1-3-b.json").write_text(json.dumps(_steane(3, z=4), indent=1))
    git("add", "-A")
    git("commit", "-q", "-m", "Z side 6 -> 4 (#3)")
    renamed = _steane(3)
    renamed["name"] = "renamed"
    (root / "codes" / "7-1-3.json").write_text(json.dumps(renamed, indent=1))
    git("add", "-A")
    git("commit", "-q", "-m", "a name (#4)")
    docs = tmp_path / "docs"
    events = SW.recall_set("HEAD", "2000-01-01", root=str(root), docs_dir=str(docs))
    assert [(e["pr"], e["old_path"], e["new_path"]) for e in events] == [
        (2, "codes/7-1-5.json", "codes/7-1-3.json"),
        (3, "codes/7-1-3-b.json", "codes/7-1-3-b.json"),
    ]
    first, second = events
    assert first["d_old"] == 5 and first["d_new"] == 3 and all(s["entry_level"] for s in first["sides"].values())
    assert set(second["sides"]) == {"Z"} and second["sides"]["Z"]["entry_level"] is False
    assert first["code"] == second["code"]  # one code, two entries of it
    assert json.load(open(docs / (first["id"] + ".json")))["distance"]["d"] == 5
    assert SW.event_doc_path(first, str(tmp_path / "again"), root=str(root)).endswith(first["id"] + ".json")
    assert json.load(open(tmp_path / "again" / (first["id"] + ".json"))) == _steane(5)


def test_a_recall_event_searches_entry_level_sides_only_unless_asked(tmp_path, monkeypatch):
    event = {"id": "e", "sides": SW.correction(_steane(5, x=5, z=7), _steane(3, x=3, z=6))}
    _write(tmp_path, _steane(5, x=5, z=7), "e.json")
    seen = []

    def fake(path, side, value, below, **kw):
        seen.append((side, value, below, kw["seed"]))
        return {"status": "ok", "seed": kw["seed"]}

    monkeypatch.setattr(SW, "run_side", fake)
    out = SW.recall_event(event, str(tmp_path), seeds=[0, 1], seconds=1, workers=2, grace=1)
    assert seen == [("X", 5, 5, 0), ("X", 5, 5, 1)] and set(out["runs"]) == {"X"} and "gate" not in out
    seen.clear()
    SW.recall_event(event, str(tmp_path), seeds=[0], seconds=1, workers=2, grace=1, all_sides=True)
    assert seen == [("X", 5, 5, 0), ("Z", 7, 7, 0)]


def test_the_gate_s_structural_stages_run_on_an_old_entry():
    pytest.importorskip("gate_changed")
    out = SW.gate_stages(_steane(3), seed=1)
    assert out["stabilizer-word"]["refuted"] is False and out["orbit-fold"]["refuted"] is False
    assert "RIS" not in out


# ------------------------------------------------------------------ summaries


def _run(seed, status="ok", t_best=None, lightest=9):
    peak = {"processes": 5, "leader_rss_gb": 0.2, "rss_sum_gb": 0.5, "pss_sum_gb": None}
    rec = {"status": status, "seed": seed, "lightest": lightest, "t_best": t_best, "wall_seconds": 10.0, "peak": peak}
    return rec


def _event(ident, target, runs, gate=None, code="c"):
    side = {"old": target, "new": target - 2, "entry_level": True, "target": target, "tool": None}
    e = {"id": ident, "n": 300, "code": code, "sides": {"X": side}, "runs": {"X": runs}}
    if gate is not None:
        e["gate"] = gate
    return e


def test_a_recall_is_scored_per_seed_under_each_rule():
    """Target 10 gives a 20 s cap: a find at 15 s counts under the rule, one at 25 s only under the flat caps."""
    clean = {name: {"refuted": False} for name in SW.STRUCTURAL}
    folded = dict(clean, **{"orbit-fold": {"refuted": True}})
    events = [
        _event("a", 10, [_run(0, "refuted", 15.0, 8), _run(1, "refuted", 25.0, 8)], clean, "c1"),
        _event("b", 10, [_run(0), _run(1, "refuted", 1.0, 9)], folded, "c2"),
        _event("c", 10, [_run(0), _run(1)], clean, "c3"),
    ]
    s = SW.summarize_recall(events)
    rule = s["rules"][next(iter(s["rules"]))]
    assert s["events"] == 3 and s["codes"] == 3 and s["seeds"] == [0, 1] and s["status"] == {"refuted": 3, "ok": 3}
    assert rule["sides"]["per_seed"] == [[1, 3], [1, 3]] and rule["entries"]["per_seed"] == [[1, 3], [1, 3]]
    assert rule["entries_left_to_search"]["per_seed"] == [[1, 2], [0, 2]]
    assert s["rules"]["flat 30 s"]["entries"]["per_seed"] == [[1, 3], [2, 3]]
    assert s["never_caught_under_rule"] == [["c", "X", 10, 8, 9]]
    assert s["gate"]["refuted_by"]["orbit-fold"] == 1 and s["gate"]["left_to_search"] == 2
    assert s["caught_on_seeds"] == {"entries": {"0": 1, "1": 2}, "entries_left_to_search": {"0": 1, "1": 1}}
    band = {"events": 3, "structural": 1, "left_to_search": 2, "share": 0.3333, "share_left_to_search": 0.25}
    assert s["by_old_d"] == {"10-19": band} and s["by_n"] == {"250-499": band} and s["by_drop"] == {"2-2": band}
    assert s["battery"]["events"] == 0 and s["battery"]["search_share"] is None


def test_the_battery_is_set_against_the_search_on_the_events_it_ran_on():
    """The battery finds weight 7 where no seed went below 9: its catch, and the lighter word, are its own."""
    clean = {name: {"refuted": False, "seconds": 1.0} for name in SW.STRUCTURAL}
    ris = {
        "RIS": {"refuted": False, "found": 12, "seconds": 10.0},
        "RIS-fast": {"refuted": True, "found": 7, "seconds": 90.0},
    }
    events = [
        _event("a", 10, [_run(0), _run(1)], dict(clean, **ris), "c1"),
        _event("b", 10, [_run(0, "refuted", 2.0, 8), _run(1)], dict(clean, RIS={"refuted": False, "found": 11}), "c2"),
        _event("c", 10, [_run(0)], clean, "c3"),
    ]
    b = SW.summarize_recall(events)["battery"]
    assert b["events"] == 2 and b["refuted"] == [["a", "RIS-fast"]] and b["refuted_and_no_seed_caught"] == ["a"]
    assert b["search_share"] == 0.25 and b["search_caught_on_seeds"] == {"0": 1, "1": 1}
    assert b["lightest_found"] == {"battery_lighter": 1, "equal": 0, "search_lighter": 1}
    assert b["seconds"]["RIS-fast"]["n"] == 1 and b["seconds"]["RIS"]["max"] == 10.0


def test_a_merged_record_is_written_one_entry_to_a_line(tmp_path):
    record = {"kind": "sweep", "seed": 0, "entries": [{"slug": "a", "sides": {}}, {"slug": "b", "sides": {}}]}
    path = str(tmp_path / "merged.json")
    SW.save_merged(record, path)
    text = open(path).read()
    assert json.loads(text) == record and text.count("\n") == 8 and '  {"sides":{},"slug":"a"},\n' in text


def test_merging_joins_the_passes_over_one_event():
    base = {"kind": "recall", "seeds": [0], "gate_seed": None, "battery": False, "shard": "0/2", "cpus": [0]}
    a = dict(base, entries=[_event("a", 10, [_run(0, "refuted", 3.0, 8)])])
    b = dict(base, seeds=[1], entries=[_event("a", 10, [_run(1)]), _event("b", 10, [_run(1)], code="c2")])
    gate = {name: {"refuted": False} for name in SW.STRUCTURAL}
    c = dict(base, seeds=[], gate_seed=7, entries=[_event("a", 10, [], gate)])
    m = SW.merge([a, b, c])
    by_id = {e["id"]: e for e in m["entries"]}
    assert [r["seed"] for r in by_id["a"]["runs"]["X"]] == [0, 1] and by_id["a"]["gate"] == gate
    assert m["seeds"] == [0, 1] and m["gate_seed"] == 7 and m["merged_from"] == 3 and "shard" not in m
    assert m["summary"]["events"] == 2 and m["summary"]["gate"]["events_run"] == 1
    with pytest.raises(ValueError):
        SW.merge([a, {"kind": "sweep", "entries": []}])


def test_a_sweep_summary_counts_cost_reach_and_finds():
    def side(status, value, lightest, wall):
        peak = {"processes": 5, "leader_rss_gb": 0.2, "rss_sum_gb": 0.5, "pss_sum_gb": 0.4}
        return {
            "status": status,
            "value": value,
            "lightest": lightest,
            "wall_seconds": wall,
            "setup_seconds": 1.0,
            "t_best": 2.0,
            "peak": peak,
        }

    entries = [
        {"slug": "a", "n": 50, "d": 4, "sides": {"X": side("ok", 4, 4, 10.0), "Z": {"status": "skipped"}}},
        {"slug": "b", "n": 300, "d": 30, "sides": {"X": side("refuted", 30, 28, 20.0), "Z": side("ok", 30, 33, 60.0)}},
        {"slug": "c", "n": 300, "d": 30, "sides": {"X": side("side", 34, 32, 60.0), "Z": side("crash", 30, None, 1.0)}},
    ]
    s = SW.summarize_sweep(entries)
    assert s["status"] == {"ok": 2, "refuted": 1, "side": 1, "crash": 1} and s["sides_skipped"] == 1
    assert s["entry_wall_seconds_mean_by_n"] == {"0-99": 10.0, "250-499": 70.5}
    assert s["reached_value_by_d"] == {"1-9": {"sides": 1, "reached": 1}, "30-39": {"sides": 3, "reached": 2}}
    assert s["refuted"] == [["b", "X", 30, 28, 2.0]] and s["side_lowered"] == [["c", "X", 34, 32]]
    assert s["failed"] == [["c", "Z", "crash", None]] and s["peak_memory_measure"] == "pss_sum_gb"


def test_seeds_and_shards_parse():
    assert SW.parse_seeds("0-2,5") == [0, 1, 2, 5] and SW.parse_seeds("") == []
