"""research/kit/staging.py: the run marker, the index of the staging root, and its two cleanups (issue #7552)."""

import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.join(HERE, "kit")
if KIT not in sys.path:
    sys.path.insert(0, KIT)

import campaign  # noqa: E402
import coordination  # noqa: E402
import staging  # noqa: E402

X_ROWS = [[0, 1, 2, 3], [1, 2, 4, 5], [2, 3, 5, 6]]


def doc(n=7, k=1, d=3, *, rows=None, witness=(0, 1, 2), name=None):
    rows = rows or X_ROWS
    side = {"value": d, "confidence": "upper_bound", "witness": list(witness)}
    return {
        "schema_version": "0.7",
        "name": name or f"{n}-{k}-{d}",
        "n": n,
        "k": k,
        "code_type": "CSS",
        "family": "other",
        "checks": {"X": rows, "Z": rows},
        "distance": {"d": d, "X": dict(side), "Z": dict(side)},
        "provenance": {"authors": ["@someone"], "date": "2026-11-28"},
    }


def verdict(passed=True, advancing=False):
    nov = {"board_advancing": advancing, "cell": ["weight-4", "unrestricted"]}
    nov["dominated_by"] = [] if advancing else ["[[5,1,3]] w=4 5-1-3.json"]
    return {"passed": passed, "gates": {"novelty": nov}, "recorded": "2026-11-28T00:00:00+00:00"}


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    return path


# -- the marker --------------------------------------------------------------


def test_staging_dir_writes_a_run_marker_once(tmp_path):
    a = coordination.staging_dir("run-a", root=str(tmp_path))
    m = coordination.read_run(a)
    assert m["run_id"] == "run-a" and m["version"] == coordination.RUN_MARKER_VERSION
    assert m["created_at"] and m["host"] and m["pid"] == os.getpid()
    created = m["created_at"]
    again = coordination.staging_dir("run-a", root=str(tmp_path))
    assert again == a and coordination.read_run(a)["created_at"] == created
    assert sorted(os.listdir(a)) == [coordination.RUN_MARKER]


def test_register_run_stamps_the_campaign_and_keeps_earlier_ids(tmp_path, monkeypatch):
    a = coordination.staging_dir("run-a", root=str(tmp_path))
    created = coordination.read_run(a)["created_at"]
    monkeypatch.setenv(coordination.CAMPAIGN_ENV, "camp-env")
    m = coordination.register_run(a)
    assert m["campaign_id"] == "camp-env" and m["created_at"] == created
    m = coordination.register_run(a, campaign_id="camp-explicit", note="second pass")
    assert m["campaign_id"] == "camp-explicit" and m["other_campaigns"] == ["camp-env"]
    assert m["note"] == "second pass"
    assert coordination.read_run(a) == m
    assert coordination.read_run(tmp_path / "nowhere") is None


def test_a_ledger_journal_under_the_staging_root_stamps_its_shelf(tmp_path, monkeypatch):
    root = tmp_path / "candidates"
    monkeypatch.setattr(coordination, "CANDIDATES", str(root))
    nested = root / "run-x" / "campaign"
    nested.mkdir(parents=True)
    campaign.Ledger(types.SimpleNamespace(id="camp-7"), journal=str(nested / "ledger.jsonl"))
    assert coordination.read_run(root / "run-x")["campaign_id"] == "camp-7"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    campaign.Ledger(types.SimpleNamespace(id="camp-7"), journal=str(elsewhere / "ledger.jsonl"))
    assert not os.path.exists(elsewhere / coordination.RUN_MARKER)
    assert not os.path.exists(tmp_path / coordination.RUN_MARKER)


# -- the index ---------------------------------------------------------------


def test_candidate_names():
    assert staging.is_candidate_name("25-11-3.json")
    assert staging.is_candidate_name("25-11-3-7f3a9c0d1e2f3a4b.json")
    assert staging.is_candidate_name("25-11-3.b.json")
    assert not staging.is_candidate_name("25-11-3.verdict.json")
    assert not staging.is_candidate_name("25-11-3.recipe.json")
    assert not staging.is_candidate_name("25-11-3.json.preflight.json")
    assert not staging.is_candidate_name("ledger.jsonl")
    assert not staging.is_candidate_name("run.json")
    assert not staging.is_candidate_name("staged.json")


def make_root(tmp_path):
    root = tmp_path / "candidates"
    codes = tmp_path / "codes"
    # run-a: registered, two candidates, one gated and board-advancing, one on the board already
    a = coordination.staging_dir("run-a", root=str(root))
    write(f"{a}/7-1-3.json", doc())
    write(f"{a}/7-1-3.verdict.json", verdict(passed=True, advancing=True))
    write(f"{a}/7-1-3.recipe.json", {"constructor": "x"})
    other = [[0, 1, 2, 3], [3, 4, 5, 6], [0, 2, 4, 6]]
    write(f"{a}/9-1-3.json", doc(9, 1, 3, rows=other))
    write(str(codes / "9-1-3.json"), doc(9, 1, 3, rows=other, name="9-1-3 on the board"))
    # run-b: unregistered, journals for camp-b, holds a byte-identical copy of run-a's find
    # (different packaging only) and a same-matrices variant claiming d = 2
    b = root / "run-b"
    copy = doc(name="found again")
    copy["provenance"] = {"authors": ["@someone-else"], "date": "2026-11-29", "construction": "elsewhere"}
    write(str(b / "7-1-3.json"), copy)
    write(str(b / "7-1-3.recipe.json"), {"constructor": "y"})
    write(str(b / "7-1-3-variant.json"), doc(7, 1, 2, witness=(0, 1)))
    with open(b / "ledger.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"campaign_id": "camp-b", "family": "other"}) + "\n")
    # a rejected document does not count as a candidate
    write(str(b / "rejected" / "11-1-3.json"), doc(11, 1, 3))
    # run-empty: a shelf that staged nothing
    coordination.staging_dir("run-empty", root=str(root))
    # the flat layout that predates shelves: a candidate and its verdict at the root itself
    write(str(root / "5-1-3.json"), doc(5, 1, 3, rows=[[0, 1, 2, 3], [1, 2, 3, 4]]))
    write(str(root / "5-1-3.verdict.json"), verdict(passed=True))
    # noise: a stray file at the root, a __pycache__, and the board memo
    (root / "notes.md").write_text("x\n", encoding="utf-8")
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "x.pyc").write_bytes(b"")
    (root / ".boardcache").mkdir()
    (root / ".boardcache" / "aa").write_text("{}", encoding="utf-8")
    return str(root), str(codes)


def test_index_reads_shelves_duplicates_variants_and_board_matches(tmp_path):
    root, codes = make_root(tmp_path)
    rec = staging.index(root, codes_dir=codes)
    by = {r["run_id"]: r for r in rec["runs"]}
    assert sorted(by) == [staging.FLAT, "run-a", "run-b", "run-empty"]
    flat = by[staging.FLAT]
    assert flat["flags"] == ["flat", "no-campaign"] and flat["candidates"] == 1 and flat["passed"] == 1
    assert flat["rows"][0]["path"] == "5-1-3.json" and flat["rows"][0]["sidecars"] == ["5-1-3.verdict.json"]
    a = by["run-a"]
    assert (a["candidates"], a["gated"], a["passed"], a["board_advancing"], a["recipes"]) == (2, 1, 1, 1, 1)
    assert a["on_board"] == 1 and a["flags"] == ["no-campaign"] and a["created_at"]
    rows = {r["path"]: r for r in a["rows"]}
    assert rows["run-a/9-1-3.json"]["on_board"] == "9-1-3" and rows["run-a/7-1-3.json"]["on_board"] is None
    b = by["run-b"]
    assert b["campaign_id"] == "camp-b" and "unregistered" in b["flags"]
    assert b["candidates"] == 2 and b["rejected"] == 1 and b["gated"] == 0
    assert by["run-empty"]["flags"] == ["empty"] and by["run-empty"]["candidates"] == 0
    assert len(rec["duplicates"]) == 1
    g = rec["duplicates"][0]
    assert g["keep"] == "run-a/7-1-3.json" and g["remove"] == ["run-b/7-1-3.json"]
    assert g["remove_sidecars"] == ["run-b/7-1-3.recipe.json"]
    assert b["duplicate_files"] == 1 and a["duplicate_files"] == 0
    assert len(rec["variants"]) == 1 and rec["variants"][0]["claims"] == [(1, 2), (1, 3)]
    assert rec["stray_files"] == ["notes.md"]
    t = rec["totals"]
    assert (t["shelves"], t["candidates"], t["duplicate_files"], t["marker_only_shelves"], t["unregistered"]) == (
        4,
        5,
        1,
        1,
        1,
    )
    assert t["flat_candidates"] == 1
    assert t["on_board"] == 1 and t["variant_groups"] == 1
    table = staging.format_table(rec)
    assert "run-b" in table and "camp-b" in table and "unregistered" in table and "4 shelves" in table


def test_the_keeper_is_the_gated_copy_even_when_it_is_newer(tmp_path):
    root = tmp_path / "candidates"
    old = write(str(root / "run-1" / "7-1-3.json"), doc())
    os.utime(old, (1_700_000_000, 1_700_000_000))
    write(str(root / "run-2" / "7-1-3.json"), doc())
    write(str(root / "run-2" / "7-1-3.verdict.json"), verdict(passed=False))
    rec = staging.index(str(root), board=False)
    assert rec["duplicates"][0]["keep"] == "run-2/7-1-3.json"
    assert rec["duplicates"][0]["remove"] == ["run-1/7-1-3.json"]


def test_dedup_is_a_dry_run_until_applied_and_takes_the_sidecars(tmp_path):
    root, codes = make_root(tmp_path)
    rec = staging.index(root, codes_dir=codes)
    actions = staging.dedup(rec)
    assert [a["removed"] for a in actions] == ["run-b/7-1-3.json", "run-b/7-1-3.recipe.json"]
    assert all(not a["applied"] for a in actions)
    assert os.path.exists(os.path.join(root, "run-b", "7-1-3.json"))
    assert not os.path.exists(os.path.join(root, staging.ACTIONS_LOG))
    actions = staging.dedup(rec, apply=True)
    assert [a["removed"] for a in actions] == ["run-b/7-1-3.json", "run-b/7-1-3.recipe.json"]
    assert not os.path.exists(os.path.join(root, "run-b", "7-1-3.json"))
    assert not os.path.exists(os.path.join(root, "run-b", "7-1-3.recipe.json"))
    assert os.path.exists(os.path.join(root, "run-a", "7-1-3.json"))
    assert os.path.exists(os.path.join(root, "run-b", "7-1-3-variant.json"))
    with open(os.path.join(root, staging.ACTIONS_LOG), encoding="utf-8") as f:
        logged = [json.loads(line) for line in f]
    assert [x["removed"] for x in logged] == ["run-b/7-1-3.json", "run-b/7-1-3.recipe.json"]
    assert all(x["kept"] == "run-a/7-1-3.json" and x["applied"] for x in logged)
    assert staging.dedup(rec, apply=True) == []


def test_dedup_removes_nothing_whose_keeper_is_gone(tmp_path):
    root, codes = make_root(tmp_path)
    rec = staging.index(root, codes_dir=codes)
    os.remove(os.path.join(root, "run-a", "7-1-3.json"))
    assert staging.dedup(rec, apply=True) == []
    assert os.path.exists(os.path.join(root, "run-b", "7-1-3.json"))


def test_prune_removes_only_marker_only_shelves(tmp_path):
    root, codes = make_root(tmp_path)
    (tmp_path / "candidates" / "run-empty" / ".DS_Store").write_bytes(b"")
    plan = staging.prune(root)
    assert [a["removed"] for a in plan] == ["run-empty"] and not plan[0]["applied"]
    assert os.path.isdir(os.path.join(root, "run-empty"))
    done = staging.prune(root, apply=True)
    assert [a["removed"] for a in done] == ["run-empty"] and done[0]["created_at"]
    assert not os.path.exists(os.path.join(root, "run-empty"))
    assert os.path.isdir(os.path.join(root, "run-a")) and os.path.isdir(os.path.join(root, "run-b"))
    assert os.path.isdir(os.path.join(root, "__pycache__"))
    assert staging.prune(root, apply=True) == []


def test_cli_index_and_json(tmp_path, capsys):
    root, codes = make_root(tmp_path)
    out = tmp_path / "index.json"
    assert staging.main(["index", "--root", root, "--codes", codes, "--json", str(out)]) == 0
    text = capsys.readouterr().out
    assert "run-empty" in text and "empty" in text and "stray files at the root: notes.md" in text
    rec = json.loads(out.read_text(encoding="utf-8"))
    assert rec["totals"]["candidates"] == 5 and len(rec["duplicates"]) == 1
    assert staging.main(["dedup", "--root", root, "--codes", codes]) == 0
    assert "would remove run-b/7-1-3.json" in capsys.readouterr().out
    assert os.path.exists(os.path.join(root, "run-b", "7-1-3.json"))
    assert staging.main(["prune", "--root", root]) == 0
    assert "would remove run-empty/" in capsys.readouterr().out
