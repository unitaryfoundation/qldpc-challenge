"""Calibration of the recapture estimator (research/audits/recapture.py, issue #2897).

Named ``test_recapture_census`` because ``verify/test_recapture.py`` tests the
record and pytest needs distinct test module names.

The issue's condition for showing anything is that the estimator's intervals
cover a known |L| on codes small enough to enumerate. The 5 x 5 toric code has
exactly ten weight-5 X-type logical operators (the five horizontal and five
vertical loops; enumerated by brute force here) in two classes, and the RIS
search at one to three trials per run finds a random handful of them, so runs
of the real search are the sampling units and the truth is known on both
units. The arithmetic is pinned separately on hand-computed cases, and the
record-reading path on records written by verify/recapture.py itself.
"""

import importlib.util
import itertools
import json
import os
import subprocess
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "verify"))

import gf2  # noqa: E402
import heuristic_distance as H  # noqa: E402


def _load(name, path):
    """Bind a module by path.

    verify/recapture.py (the record) and this directory's recapture.py (the
    estimator) share a file name.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RC = _load("verify_recapture", os.path.join(ROOT, "verify", "recapture.py"))
est = _load("audit_recapture", os.path.join(HERE, "recapture.py"))


def _toric(L=5):
    def ih(r, c):
        return (r % L) * L + (c % L)

    def iv(r, c):
        return L * L + (r % L) * L + (c % L)

    n = 2 * L * L
    HX = np.zeros((L * L, n), np.int8)
    HZ = np.zeros((L * L, n), np.int8)
    for r in range(L):
        for c in range(L):
            v = r * L + c
            for q in (ih(r, c), ih(r, c - 1), iv(r, c), iv(r - 1, c)):
                HX[v, q] ^= 1
            for q in (ih(r, c), ih(r + 1, c), iv(r, c), iv(r, c + 1)):
                HZ[v, q] ^= 1
    return HX, HZ


HX, HZ = _toric()
N = HX.shape[1]


def _truth():
    """Every weight-5 X-type logical of the 5 x 5 toric code, by brute force."""
    LZ = gf2.logical_basis(HX, HZ)
    canon = RC.Canonicalizer(HX)
    ops, classes = set(), set()
    for comb in itertools.combinations(range(N), 5):
        v = np.zeros(N, np.int8)
        v[list(comb)] = 1
        if ((HZ @ v) % 2).any() or not ((LZ @ v) % 2).any():
            continue
        ops.add(RC.operator_id(v))
        classes.add(canon.class_id(v))
    return ops, classes


TRUE_OPS, TRUE_CLASSES = _truth()


def test_the_ground_truth_is_what_the_lattice_says():
    assert len(TRUE_OPS) == 10 and len(TRUE_CLASSES) == 2


def _doc():
    return {
        "n": N,
        "k": 2,
        "code_type": "CSS",
        "checks": {
            "X": [[int(q) for q in np.nonzero(r)[0]] for r in HX],
            "Z": [[int(q) for q in np.nonzero(r)[0]] for r in HZ],
        },
        "distance": {"d": 5},
    }


def _runs(trials, seeds):
    """One record per run of the real RIS search on the X side at ``trials`` trials."""
    recs = []
    for s in seeds:
        cap = RC.Capture(threshold=5)
        H.ris_min_logical(HX, HZ, trials=trials, seed=s, capture=cap.side("X"))
        cap.result = {"method": "ris", "trials": trials}
        recs.append(
            RC.entry_record(
                _doc(),
                "50-2-5",
                run_seed=s,
                file_seed=s,
                capture=cap,
                seconds=0.1,
                refuted=False,
                d_found=5,
                trials=trials,
                battery=RC.battery_of(cap),
            )
        )
    return recs


# -- the arithmetic ------------------------------------------------------------


def test_chao_on_hand_computed_cases():
    # bias-corrected incidence form: S + ((m-1)/m) f1 (f1-1) / (2 (f2+1))
    e, lo, hi, var = est.chao(10, 4, 2, runs=1000)
    assert abs(e - (10 + 0.999 * 4 * 3 / 6)) < 1e-9 and 10 <= lo <= e <= hi
    e0, lo0, hi0, _ = est.chao(10, 0, 3, runs=20)  # everything seen twice or more
    assert e0 == 10 and (lo0, hi0) == (10, 10)
    e2, lo2, hi2, var2 = est.chao(6, 5, 0, runs=10)  # f2 = 0 branch
    assert e2 == pytest.approx(6 + 0.9 * 5 * 4 / 2) and var2 > 0 and lo2 >= 6 and hi2 > e2
    assert est.chao(0, 0, 0, runs=5) == (0.0, 0.0, 0.0, 0.0)
    assert est.chao(4, 4, 0, runs=1)[0] == 4.0  # one run: no estimate


def test_the_interval_cannot_fall_below_what_was_seen():
    for f1, f2, m in ((7, 1, 3), (20, 0, 5), (1, 1, 2), (3, 3, 50)):
        e, lo, hi, _ = est.chao(25, f1, f2, m)
        assert 25 <= lo <= e <= hi


# -- calibration on the toric code ------------------------------------------------


def _censuses(trials, runs, batches=20):
    """Independent censuses of the real search: (op class at w = 5, cls class at w = 5)."""
    out = []
    for batch in range(batches):
        recs = _runs(trials, range(1000 * batch, 1000 * batch + runs))
        st = est.census(recs, unit="op")["50-2-5"]["X"]["ris/py/10s"]
        assert st["runs"] == runs and st["trials"] == trials * runs
        out.append((st["classes"][5], est.census(recs, unit="cls")["50-2-5"]["X"]["ris/py/10s"]["classes"][5]))
    return out


@pytest.mark.parametrize("trials,runs", [(1, 50), (2, 30), (3, 20)])
def test_the_interval_covers_the_enumerated_truth_when_runs_recapture(trials, runs):
    """Cover the ten operators in at least sixteen of twenty censuses.

    Twenty independent censuses of the real search, in regimes where each
    operator is recaptured a few times; the class count saturates at two
    with a degenerate interval. The seeds are fixed, so this is a pin of a
    deterministic computation, not a statistical test re-rolled until it
    passes. Measured 2026-10-17: 20 of 20 in each of these three regimes.
    """
    covered = 0
    for c, cls in _censuses(trials, runs):
        assert c["S_obs"] <= 10 and not c["censored"] and c["calibrated"]
        assert c["S_obs"] <= c["estimate"] and 0 < c["coverage"] <= 1
        covered += c["ci95"][0] <= 10 <= c["ci95"][1]
        assert cls["S_obs"] <= 2 and cls["ci95"][0] <= 2 <= cls["ci95"][1]
    print(f"\n  trials={trials} runs={runs}: interval covered |L_5| = 10 in {covered}/20 censuses")
    assert covered >= 16, covered


@pytest.mark.parametrize("trials,runs", [(1, 25), (3, 10)])
def test_the_sparse_regime_is_marked_and_fails_in_both_directions(trials, runs):
    """Mark every sparse census, where the interval is not to be read.

    With one or two captures per run and few runs, the 95% interval misses
    the truth in a sizeable share of censuses (measured 2026-10-17: 10 of 20
    at one trial and 25 runs), and in both directions: a complete census
    with singletons is read as incomplete (interval above 10), and a census
    missing one operator whose bias correction vanishes (no singletons, or
    one) gets a width-zero interval at 9. The report therefore marks a class
    whose mean incidence is under MIN_MEAN_INCIDENCE as sparse, and every
    census here must carry that mark.
    """
    above = below = 0
    for c, _ in _censuses(trials, runs):
        assert not c["calibrated"], c
        if c["ci95"][0] > 10:
            above += 1
            assert c["S_obs"] == 10 and c["f1"] > 0, c
        elif c["ci95"][1] < 10:
            below += 1
            assert c["S_obs"] < 10 and c["estimate"] == c["S_obs"], c
    print(f"\n  trials={trials} runs={runs}: {above} censuses missed from above, {below} from below, all marked sparse")
    text = est.render(est.census(_runs(trials, range(runs))))
    assert "(sparse)" in text


def test_enough_runs_saturate_and_say_so():
    recs = _runs(3, range(60))
    c = est.census(recs, unit="op")["50-2-5"]["X"]["ris/py/10s"]["classes"][5]
    assert c["S_obs"] == 10 and c["f1"] == 0 and c["estimate"] == 10 and c["ci95"] == [10, 10]


# -- reading records and reporting ---------------------------------------------


def test_strata_without_captures_report_budget_only():
    recs = _runs(1, range(3))
    for r in recs:  # nothing found at weight <= 5
        r["sides"]["X"].update(captured=0, w=[], op=[], cls=[])
    st = est.census(recs)["50-2-5"]["X"]["ris/py/10s"]
    assert st["classes"] == {} and "3 run(s), 3 trials" in st["note"]
    one = est.census(_runs(2, [4]))["50-2-5"]["X"]["ris/py/10s"]
    assert one["classes"] == {} and "no recapture" in one["note"]
    text = est.render(est.census(recs))
    assert "No weight class has captures" in text and "Budget only" in text


def test_runs_are_deduplicated_and_batteries_stratified():
    recs = _runs(2, range(6))
    doubled = recs + [json.loads(json.dumps(recs[0]))]  # the same run twice
    assert est.census(doubled)["50-2-5"]["X"]["ris/py/10s"]["runs"] == 6
    deep = json.loads(json.dumps(recs[1]))
    deep["battery"]["key"] = "ris/py/60s"
    deep["run_seed"] = 999
    strata = est.census(recs + [deep])["50-2-5"]["X"]
    assert set(strata) == {"ris/py/10s", "ris/py/60s"} and strata["ris/py/60s"]["runs"] == 1


def test_a_censored_class_is_marked_and_not_estimated():
    recs = _runs(2, range(6))
    recs[2]["sides"]["X"]["overflow"] = 4
    c = est.census(recs)["50-2-5"]["X"]["ris/py/10s"]["classes"][5]
    assert c["censored"] is True and c["estimate"] is None and c["ci95"] is None
    assert "(censored)" in est.render(est.census(recs))


def test_files_round_trip_including_gzip_and_a_torn_line(tmp_path):
    recs = _runs(1, range(4))
    plain = tmp_path / "a.jsonl"
    for r in recs[:2]:
        RC.append_record(str(plain), r)
    with open(plain, "a", encoding="utf-8") as f:
        f.write('{"slug": "50-2-5", "sides": {"X": {"w": [5')  # killed mid-write
    import gzip

    with gzip.open(tmp_path / "b.jsonl.gz", "wt", encoding="utf-8") as f:
        for r in recs[2:]:
            f.write(json.dumps(r) + "\n")
    loaded, skipped = est.load_records([str(plain), str(tmp_path / "b.jsonl.gz")])
    assert len(loaded) == 4 and skipped == 1
    rc = est.main(["report", str(plain), str(tmp_path / "b.jsonl.gz"), "--json", str(tmp_path / "out.json")])
    assert rc == 0
    with open(tmp_path / "out.json", encoding="utf-8") as f:
        out = json.load(f)
    assert "4 record(s)" in out["source"] and "1 unreadable" in out["source"] and "50-2-5" in out["census"]


def test_no_table_and_no_records_is_a_usage_error_not_a_report(tmp_path):
    assert est.main(["report", "--table", str(tmp_path / "none.json")]) == 2


# -- the incidence table ---------------------------------------------------------


def test_folding_accumulates_across_sweeps_and_counts_a_run_once(tmp_path):
    table_path = str(tmp_path / "incidence.json")
    week1, week2 = _runs(2, range(10)), _runs(2, range(10, 20))
    table = est.load_table(table_path)  # none yet: a fresh table
    assert est.fold(table, week1) == 10
    assert est.fold(table, week1) == 0  # the same runs again: nothing new
    assert est.fold(table, week2) == 10
    est.save_table(table, table_path)
    again = est.load_table(table_path)
    assert again["folded_records"] == 20 and again["updated"]
    st = again["entries"]["50-2-5"]["X"]["ris/py/10s"]
    assert len(st["runs"]) == 20 and st["trials"] == 40 and st["claimed_d"] == 5
    counts = st["classes"]["5"]["op"]
    assert sum(counts.values()) == sum(len(set(r["sides"]["X"]["op"])) for r in week1 + week2)
    # the census over the table is the census over the records
    direct = est.census(week1 + week2)["50-2-5"]["X"]["ris/py/10s"]["classes"][5]
    assert est.census_from_table(again)["50-2-5"]["X"]["ris/py/10s"]["classes"][5] == direct
    # and the CLI reports from it
    rc = est.main(["report", "--table", table_path, "--slug", "50-2-5", "--json", str(tmp_path / "o.json")])
    assert rc == 0
    with open(tmp_path / "o.json", encoding="utf-8") as f:
        assert "50-2-5" in json.load(f)["census"]


def test_the_fold_command_writes_the_table(tmp_path):
    recs = _runs(1, range(5))
    path = tmp_path / "r.jsonl"
    for r in recs:
        RC.append_record(str(path), r)
    table_path = str(tmp_path / "t" / "incidence.json")
    assert est.main(["fold", "--table", table_path, str(path)]) == 0
    assert est.main(["fold", "--table", table_path, str(path)]) == 0  # idempotent
    assert est.load_table(table_path)["folded_records"] == 5


def test_too_many_ids_censor_a_class_and_withhold_the_estimate(monkeypatch):
    monkeypatch.setattr(est, "MAX_IDS", 4)
    recs = _runs(3, range(12))
    c = est.census(recs)["50-2-5"]["X"]["ris/py/10s"]["classes"][5]
    assert c["censored"] and c["estimate"] is None and c["S_obs"] == 4
    assert ">= 4 (censored)" in est.render(est.census(recs)) and "withheld" in est.render(est.census(recs))


def test_a_table_from_another_version_is_refused(tmp_path):
    with open(tmp_path / "t.json", "w", encoding="utf-8") as f:
        json.dump({"table_version": 99}, f)
    with pytest.raises(ValueError, match="table_version"):
        est.load_table(str(tmp_path / "t.json"))


def test_the_table_is_plain_files_censored_ids_are_dropped(tmp_path):
    recs = _runs(2, range(6))
    recs[2]["sides"]["X"]["overflow"] = 4
    table = est.new_table()
    est.fold(table, recs)
    cls = table["entries"]["50-2-5"]["X"]["ris/py/10s"]["classes"]["5"]
    assert cls["censored"] and cls["op"] == cls["cls"] == {} and cls["floor"]["op"] > 0

    path = str(tmp_path / "recapture")
    est.save_table(table, path)
    assert sorted(os.listdir(path)) == ["50-2-5.json", "_table.json"]
    assert est.load_table(path) == table


def _git_out(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


V1_TABLE = {
    "table_version": 1,
    "updated": None,
    "folded_records": 7,
    "entries": {
        "a": {
            "X": {
                "k": {
                    "runs": ["1:1"],
                    "trials": 1,
                    "claimed_d": 3,
                    "refuted_runs": 0,
                    "classes": {
                        "2": {"runs_with": 1, "censored": True, "op": {"00": 1, "01": 1}, "cls": {"02": 1}},
                        "3": {"runs_with": 1, "censored": False, "op": {"0123456789ab": 2}, "cls": {}},
                    },
                }
            }
        }
    },
}


@pytest.fixture
def remote_and_clone(tmp_path, monkeypatch):
    """Return a remote whose ``main`` once held the version 1 table, a shallow clone without it, and that commit."""
    for var in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(var, "t")
    for var in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(var, "t@example.invalid")
    remote, work, repo = (str(tmp_path / d) for d in ("remote.git", "work", "repo"))
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", remote], check=True)
    # as GitHub does: any reachable commit can be fetched by its id
    _git_out(remote, "config", "uploadpack.allowReachableSHA1InWant", "true")
    subprocess.run(["git", "init", "-q", "-b", "main", work], check=True)
    v1 = os.path.join(work, est.V1_PATH)
    os.makedirs(os.path.dirname(v1))
    with open(v1, "w") as f:
        json.dump(V1_TABLE, f)
    _git_out(work, "add", ".")
    _git_out(work, "commit", "-q", "-m", "table on main")
    seed = _git_out(work, "rev-parse", "HEAD")
    _git_out(work, "rm", "-q", est.V1_PATH)
    _git_out(work, "commit", "-q", "-m", "table off main")
    _git_out(work, "push", "-q", remote, "main")
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{remote}", repo], check=True)
    return f"file://{remote}", repo, seed


def _fold_count(table, path):
    est.save_table({**est.load_table(path), "folded_records": table}, path)


def test_the_first_run_creates_the_branch_and_the_marker_from_the_seed(tmp_path, remote_and_clone):
    remote, repo, seed = remote_and_clone
    a, b = str(tmp_path / "a"), str(tmp_path / "b")
    with pytest.raises(ValueError, match="no seed"):  # a missing branch is not an empty table
        est.pull(a, remote, repo=repo)
    assert not os.path.exists(a)

    # two first runs that both saw no branch: one creates it, the other is refused
    assert est.pull(a, remote, repo=repo, seed=seed) == ""
    assert est.pull(b, remote, repo=repo, seed=seed) == ""
    table = est.load_table(a)
    classes = table["entries"]["a"]["X"]["k"]["classes"]
    assert table["folded_records"] == 7 and classes["3"]["op"] == {"0123456789ab": 2}
    assert classes["2"]["floor"] == {"op": 2, "cls": 1} and classes["2"]["op"] == {}
    first = est.push(a, remote, repo=repo)
    _fold_count(99, b)
    with pytest.raises(subprocess.CalledProcessError):
        est.push(b, remote, repo=repo)
    assert est._remote_refs(remote, repo) == (first, first)

    # the refused one pulls again, now a normal run: the seed is ignored
    assert est.pull(b, remote, repo=repo, seed=seed) == first
    _fold_count(8, b)
    second = est.push(b, remote, repo=repo)
    assert est._remote_refs(remote, repo) == (second, first), "the marker never moves"
    assert _git_out(repo, "rev-list", "--count", second) == "2"


def test_a_lost_branch_is_not_a_first_run(tmp_path, remote_and_clone, capsys):
    remote, repo, seed = remote_and_clone
    a = str(tmp_path / "a")
    est.pull(a, remote, repo=repo, seed=seed)
    first = est.push(a, remote, repo=repo)
    _git_out(repo, "push", "-q", remote, f":refs/heads/{est.DATA_BRANCH}")
    before = sorted(os.listdir(a))
    with pytest.raises(ValueError, match="lost"):
        est.pull(a, remote, repo=repo, seed=seed)
    assert sorted(os.listdir(a)) == before, "nothing was written"
    assert est._remote_refs(remote, repo) == (None, first)
    # a first run that pulled before the branch was created cannot recreate it either
    _fold_count(8, a)
    with open(a + ".base", "w") as f:
        f.write("")
    with pytest.raises(subprocess.CalledProcessError):
        est.push(a, remote, repo=repo)
    assert est._remote_refs(remote, repo) == (None, first)
    # and the command the workflow runs exits 1
    assert est.main(["pull", "--table", a, "--remote", remote, "--seed", seed]) == 1
    assert "restore it" in capsys.readouterr().err


def test_an_unreadable_remote_is_not_a_first_run(tmp_path, remote_and_clone, capsys):
    _, repo, seed = remote_and_clone
    a, gone = str(tmp_path / "a"), f"file://{tmp_path / 'missing.git'}"
    with pytest.raises(subprocess.CalledProcessError):
        est.pull(a, gone, repo=repo, seed=seed)
    assert not os.path.exists(a)
    assert est.main(["pull", "--table", a, "--remote", gone, "--seed", seed]) == 1
    assert capsys.readouterr().err.strip()


def test_a_branch_restored_without_its_marker_gets_one(tmp_path, remote_and_clone):
    remote, repo, seed = remote_and_clone
    a = str(tmp_path / "a")
    est.pull(a, remote, repo=repo, seed=seed)
    first = est.push(a, remote, repo=repo)
    _git_out(repo, "push", "-q", remote, f":refs/tags/{est.MARKER_TAG}")
    est.pull(a, remote, repo=repo)
    _fold_count(8, a)
    second = est.push(a, remote, repo=repo)
    assert est._remote_refs(remote, repo) == (second, first)


def test_a_push_never_overwrites_a_table_published_in_between(tmp_path, remote_and_clone):
    remote, repo, seed = remote_and_clone
    a, b = str(tmp_path / "a"), str(tmp_path / "b")
    est.pull(a, remote, repo=repo, seed=seed)
    est.push(a, remote, repo=repo)
    est.pull(a, remote, repo=repo)
    est.pull(b, remote, repo=repo)
    _fold_count(1, a)
    _fold_count(2, b)
    est.push(a, remote, repo=repo)
    with pytest.raises(subprocess.CalledProcessError):
        est.push(b, remote, repo=repo)
    est.pull(b, remote, repo=repo)
    assert est.load_table(b)["folded_records"] == 1
