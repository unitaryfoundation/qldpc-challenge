"""The frontier check on new entries (issue #13536): one rule for ties and dominance.

GitHub is faked. The git half runs on a temp repository, since what counts as
a new entry rather than a correction is decided from the diff.
"""

import json
import os
import random
import subprocess
import sys

import check_frontier as F
import pytest
import qldpc_verify as Q

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "research", "kit"))
import frontier as kit  # noqa: E402


def row(n, k, d, w, slug="x", lc="unrestricted", code_type="CSS", d_circ=None):
    return {
        "slug": slug,
        "n": n,
        "k": k,
        "d": d,
        "w": w,
        "code_type": code_type,
        "weight_class": Q.weight_class_of(w),
        "locality_class": lc,
        "d_circ": d_circ,
    }


CAND = row(72, 12, 6, 6, "cand")


def test_a_tie_and_a_dominator_hold_and_a_trade_off_does_not():
    for b in (row(72, 12, 6, 6), row(70, 12, 6, 6), row(72, 13, 6, 6), row(72, 12, 7, 6), row(72, 12, 6, 4)):
        assert F.judge([CAND], [b])
    for b in (row(60, 12, 5, 6), row(72, 16, 6, 8), row(80, 12, 8, 6), row(72, 12, 6, 6, code_type="stabilizer")):
        assert not F.judge([CAND], [b])


def test_a_tighter_cell_is_a_point_of_its_own():
    planar = dict(CAND, locality_class="local-2d-single")
    assert not F.judge([planar], [row(72, 12, 6, 6)])
    assert F.judge([CAND], [dict(planar, slug="p")])


def test_the_rule_is_the_packaging_tools_rule():
    rng = random.Random(1)
    cells = ("unrestricted", "local-2d-bilayer", "local-2d-single")

    def draw():
        return row(rng.randint(10, 14), rng.randint(1, 3), rng.randint(2, 4), rng.randint(3, 10), lc=rng.choice(cells))

    seen = set()
    for _ in range(3000):
        cand, entry = draw(), draw()
        theirs = bool(kit.dominators(cand, [entry]) or kit.ties(cand, [entry]))
        assert F.holds(entry, cand) == theirs
        seen.add(theirs)
    assert seen == {True, False}


@pytest.mark.fullboard
def test_row_of_reads_the_board_as_the_gate_does():
    names = sorted(f for f in os.listdir(os.path.join(ROOT, "codes")) if f.endswith(".json"))
    seen = set()
    for name in random.Random(5).sample(names, 60) + ["88-8-9.json", "28-4-7.json"]:
        with open(os.path.join(ROOT, "codes", name), encoding="utf-8") as f:
            doc = json.load(f)
        if doc["n"] > 400:
            continue
        got, want = F.row_of(doc, name[:-5]), Q.comparison_report(doc)["computed"]
        assert (got["w"], got["weight_class"], got["locality_class"]) == (
            want["max_check_weight"],
            want["weight_class"],
            want["locality_class"],
        )
        seen.add(got["locality_class"])
    assert len(seen) > 1


def test_entries_of_one_pr_are_compared_with_each_other():
    a, b, worse = row(72, 12, 6, 6, "a"), row(72, 12, 6, 6, "b"), row(74, 12, 6, 6, "c")
    held = {cand["slug"]: [h["slug"] for h in holders] for cand, holders, _ in F.judge([a, b, worse], [])}
    assert held == {"b": ["a"], "c": ["a", "b"]}


def test_the_circuit_exception_needs_every_holder_to_ship_circuits_and_lose():
    def exempt(d_circ, *board):
        ((_, _, advances),) = F.judge([dict(CAND, d_circ=d_circ)], list(board))
        return advances

    assert exempt(5, row(72, 12, 6, 6, d_circ=4))
    assert not exempt(5, row(72, 12, 6, 6, d_circ=5))
    assert not exempt(5, row(72, 12, 6, 6))
    assert not exempt(None, row(72, 12, 6, 6, d_circ=4))
    assert not exempt(5, row(72, 12, 6, 6, d_circ=4), row(72, 12, 6, 6))


def _doc(checks, d=2, n=4, k=1, **extra):
    HX, HZ = checks
    return {
        "schema_version": "0.2",
        "name": f"[[{n},{k},{d}]]",
        "code_type": "CSS",
        "n": n,
        "k": k,
        "checks": {"X": HX, "Z": HZ},
        "distance": {"d": d},
        **extra,
    }


# two different [[4,1]] codes and a second presentation of the first
A = ([[0, 1, 2, 3]], [[0, 1], [2, 3]])
A_AGAIN = ([[0, 1, 2, 3]], [[0, 1], [0, 1, 2, 3]])
B = ([[0, 1, 2, 3], [0, 1]], [[0, 1, 2, 3]])


@pytest.fixture
def repo(tmp_path, monkeypatch):
    # the fixtures carry no witnesses, so identity is read from the row spaces alone
    def identities(doc):
        def span(rows):
            words = {0}
            for r in rows:
                v = sum(1 << q for q in r)
                words |= {v ^ x for x in words}
            return frozenset(words)

        return {(span(doc["checks"]["X"]), span(doc["checks"]["Z"]))}, set()

    monkeypatch.setattr(F.prs_api, "identities", identities)
    root = tmp_path / "r"
    (root / "codes").mkdir(parents=True)

    def git(*args):
        cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args]
        subprocess.run(cmd, cwd=root, check=True, capture_output=True)

    def commit(files):
        for slug, doc in files.items():
            path = root / "codes" / f"{slug}.json"
            if doc is None:
                path.unlink()
            else:
                path.write_text(json.dumps(doc), encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", "x")

    git("init", "-q", "-b", "main")
    commit({"4-1-2": _doc(A)})
    git("checkout", "-q", "-b", "pr")

    def run(files, *flags):
        commit(files)
        return F.main(["--root", str(root), "--base", "main", *flags])

    return run


def test_a_tie_warns_and_fails_only_when_enforced(repo, capsys):
    assert repo({"4-1-2-b": _doc(B)}) == 0
    out = capsys.readouterr().out
    assert "::warning::codes/4-1-2-b.json" in out and "already held by [[4,1,2]] w=4 4-1-2.json" in out


def test_enforce_fails_a_tie_and_a_dominated_code(repo, capsys):
    assert repo({"4-1-2-b": _doc(B), "4-1-1": _doc(B, d=1)}, "--enforce") == 1
    out = capsys.readouterr().out
    assert "::error::codes/4-1-1.json" in out and "it is dominated by" in out
    assert "::error::codes/4-1-2-b.json" in out


def test_a_new_point_passes(repo, capsys):
    assert repo({"4-1-3": _doc(B, d=3)}, "--enforce") == 0
    assert "holds a point of its own" in capsys.readouterr().out


def test_a_renamed_distance_correction_is_not_a_new_entry(repo, capsys):
    # the same group in another presentation, now dominated by another entry of the PR
    files = {"4-1-2": None, "4-1-1": _doc(A_AGAIN, d=1), "4-1-3": _doc(B, d=3)}
    assert repo(files, "--enforce") == 0
    assert "codes/4-1-1.json: an edit or a correction" in capsys.readouterr().out


def test_an_edit_in_place_is_not_a_new_entry(repo):
    assert repo({"4-1-2": _doc(A, provenance={"notes": "edited"})}, "--enforce") == 0


def test_swapping_in_a_different_code_does_not_free_the_point(repo, capsys):
    assert repo({"4-1-2": None, "4-1-2-b": _doc(B)}, "--enforce") == 1
    assert repo({"4-1-2": _doc(B), "4-1-2-b": None}, "--enforce") == 1  # the same, at the old path


def _github(monkeypatch, prs, docs, labels=(), passed=True):
    monkeypatch.setattr(F.prs_api, "open_prs", lambda repo, exclude: {n: {} for n in prs})
    monkeypatch.setattr(F.prs_api, "pr_entries", lambda repo, n: list(docs[n]))
    monkeypatch.setattr(F.prs_api, "fetch_heads", lambda root, ns: None)
    monkeypatch.setattr(F.prs_api, "drop_heads", lambda root, ns: None)
    monkeypatch.setattr(F.prs_api, "pr_doc", lambda root, n, p: docs[n][p])
    monkeypatch.setattr(F, "verify_passed", lambda root, repo, n: passed)
    monkeypatch.setattr(F, "has_label", lambda repo, n: F.LABEL in labels)


PR = ("--enforce", "--repo", "o/r", "--pr-number", "20")


def test_the_later_of_two_tied_open_prs_waits(repo, monkeypatch, capsys):
    tied = {"codes/4-1-3-b.json": _doc(A, d=3)}
    _github(monkeypatch, [10], {10: tied})
    assert repo({"4-1-3": _doc(B, d=3)}, *PR) == 1
    assert "earlier open PR #10" in capsys.readouterr().out


def test_a_tied_open_pr_that_has_not_passed_only_warns(repo, monkeypatch, capsys):
    _github(monkeypatch, [10], {10: {"codes/4-1-3-b.json": _doc(A, d=3)}}, passed=False)
    assert repo({"4-1-3": _doc(B, d=3)}, *PR) == 0
    out = capsys.readouterr().out
    assert "::warning::codes/4-1-3.json" in out and "#10, whose verify job has not passed" in out


@pytest.mark.parametrize(
    "runs, expected",
    [
        ({"2": "success", "1": "failure"}, True),
        ({"2": "failure", "1": "success"}, False),
        ({"2": "pending", "1": "success"}, False),
        ({"2": "skipped", "1": "success"}, True),
        ({"2": "", "1": "success"}, True),
        ({}, False),
    ],
)
def test_the_latest_verify_job_that_ran_decides(monkeypatch, runs, expected):
    def run(cmd, cwd=None):
        if cmd[0] == "git":
            return "abc\n"
        found = [r for r in runs if f"/runs/{r}/jobs" in cmd[2]]
        return runs[found[0]] if found else "\n".join(runs)

    monkeypatch.setattr(F.prs_api, "_run", run)
    assert F.verify_passed(".", "o/r", 10) is expected


def test_an_unreadable_verify_result_is_not_a_pass(monkeypatch):
    def run(cmd, cwd=None):
        raise F.subprocess.CalledProcessError(1, cmd, stderr="HTTP 403")

    monkeypatch.setattr(F.prs_api, "_run", run)
    assert F.verify_passed(".", "o/r", 10) is False


def test_a_later_pr_or_a_dominating_open_pr_does_not_hold_this_one(repo, monkeypatch):
    _github(monkeypatch, [10, 30], {10: {"codes/4-1-9.json": _doc(A, d=9)}, 30: {"codes/4-1-3-b.json": _doc(A, d=3)}})
    assert repo({"4-1-3": _doc(B, d=3)}, *PR) == 0


def test_the_maintainers_label_clears_it(repo, monkeypatch, capsys):
    _github(monkeypatch, [], {}, labels=[F.LABEL])
    assert repo({"4-1-2-b": _doc(B)}, *PR) == 0
    assert "a maintainer records these" in capsys.readouterr().out


def test_a_check_that_cannot_run_fails_closed_only_when_enforced(tmp_path):
    assert F.main(["--root", str(tmp_path), "--base", "main"]) == 0
    assert F.main(["--root", str(tmp_path), "--base", "main", "--enforce"]) == 1
