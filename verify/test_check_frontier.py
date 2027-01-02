"""The frontier check on new entries (issue #13536): one rule for ties and dominance.

GitHub is faked. The git half runs on a temp repository, since what counts as
a new entry rather than a correction is decided from the diff.
"""

import datetime
import json
import os
import random
import subprocess
import sys
import time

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


def test_skipping_a_layout_changes_no_verdict(tmp_path):
    """board_rows measures a layout only where it can matter; judged against fully measured rows, nothing moves."""
    (tmp_path / "codes").mkdir()
    full = []
    for slug in ("16-4-3", "25-1-5", "72-12-6", "88-8-9", "12-4-2"):
        with open(os.path.join(ROOT, "codes", f"{slug}.json"), encoding="utf-8") as f:
            doc = json.load(f)
        (tmp_path / "codes" / f"{slug}.json").write_text(json.dumps(doc), encoding="utf-8")
        full.append(F.row_of(doc, slug))
    assert any(r["locality_class"] != "unrestricted" for r in full)
    verdicts = set()
    for base in full:
        for lc in F._LOCAL_ORDER:
            for d in (base["d"], base["d"] + 1):
                cand = dict(base, slug="cand", d=d, locality_class=lc)
                held = [h["slug"] for _, holders, _ in F.judge([cand], full) for h in holders]
                near = F.board_rows(str(tmp_path), set(), [cand])
                assert sorted(held) == sorted(h["slug"] for _, hs, _ in F.judge([cand], near) for h in hs)
                verdicts.add(bool(held))
    assert verdicts == {True, False}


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


def small(n, k, d, w=6, proved=None, **kw):
    return {**row(n, k, d, w, f"{n}-{k}-{d}", **kw), "proved": d if proved is None else proved}


def test_smaller_codes_side_by_side_hold_a_code_that_does_no_better():
    def held(cand, *rows):
        return F.side_by_side(cand, list(rows)) is not None

    assert held(CAND, small(36, 6, 6)), "two copies"
    assert held(CAND, small(40, 7, 6), small(32, 5, 7)), "two different codes"
    assert held(CAND, small(30, 6, 6)), "with qubits to spare"
    assert not held(CAND, small(37, 6, 6)), "two copies do not fit"
    assert not held(CAND, small(36, 5, 6)), "too few logical qubits"
    assert not held(CAND, small(36, 6, 5)), "too little distance"
    assert not held(CAND, small(36, 6, 6, w=8)), "heavier checks"
    assert not held(CAND, small(36, 6, 6, code_type="stabilizer")), "another board"
    assert not held(dict(CAND, locality_class="local-2d-single"), small(36, 6, 6)), "a looser layout"
    assert held(CAND, small(36, 6, 6, lc="local-2d-single")), "a tighter layout"


def test_only_a_proved_distance_counts():
    claimed = [small(36, 6, 9, proved=5)]
    assert F.side_by_side(CAND, claimed) is None
    assert F.side_by_side(CAND, claimed, "d") is not None


def test_the_search_for_a_placement_is_exact():
    rng = random.Random(2)
    for _ in range(300):
        rows = [small(rng.randint(3, 9), rng.randint(1, 4), 6) for _ in range(rng.randint(1, 4))]
        cand = row(rng.randint(10, 24), rng.randint(2, 9), 6, 6, "cand")
        reach = {0: 0}  # qubits used -> most logical qubits, by exhaustion
        for used in range(cand["n"] + 1):
            for r in rows:
                if used in reach and used + r["n"] <= cand["n"]:
                    reach[used + r["n"]] = max(reach.get(used + r["n"], 0), reach[used] + r["k"])
        pieces = F.side_by_side(cand, rows)
        assert (pieces is not None) == (max(reach.values()) >= cand["k"])
        if pieces is not None:
            assert sum(p["n"] for p in pieces) <= cand["n"] and sum(p["k"] for p in pieces) == max(reach.values())


def test_reading_only_what_a_placement_needs_changes_no_answer(monkeypatch, tmp_path):
    """The search over names alone, then over the files it asks for, agrees with the search over every file."""
    rng = random.Random(4)
    (tmp_path / "codes").mkdir()
    unread = 0
    for _ in range(200):
        true = {}
        for i in range(rng.randint(1, 60)):
            r = small(rng.randint(3, 20), rng.randint(1, 6), rng.randint(5, 8), rng.choice((4, 6, 8)))
            proved = rng.randint(4, r["d"])
            true[f"{r['slug']}-s{i}"] = {**r, "slug": f"{r['slug']}-s{i}", "proved": proved, "d_circ": proved - 1}
        entries = F.SmallEntries(str(tmp_path), {f"codes/{slug}.json": "" for slug in true})
        asked = []
        monkeypatch.setattr(entries, "_row", lambda slug, true=true, asked=asked: asked.append(slug) or true[slug])
        cand = row(rng.randint(20, 60), rng.randint(4, 24), 6, 6, "cand")
        for distance, d_circ in (("proved", None), ("d", None), ("proved", 5)):
            rows = [r for r in true.values() if d_circ is None or r["d_circ"] >= d_circ]
            want = F.side_by_side(cand, rows, distance)
            asked.clear()
            assert entries.placement(cand, distance, d_circ=d_circ) == want
            unread += len(true) - len(asked)
            assert len(asked) == len(set(asked))
    assert unread > 0


def test_an_entry_without_logical_qubits_is_matched_by_nothing():
    assert F.side_by_side(dict(CAND, k=0), []) is None  # an invalid document; verify_all reports it
    assert F.side_by_side(dict(CAND, k=0), [small(37, 6, 6)]) is not None


def test_the_parameters_of_a_placement_are_the_verifiers():
    """Two copies of a board code, built as one matrix, have the parameters the rule gives them."""
    with open(os.path.join(ROOT, "codes", "12-4-2.json"), encoding="utf-8") as f:
        doc = json.load(f)
    n, HX, HZ = doc["n"], *(Q._matrix(doc["checks"][s], doc["n"]) for s in "XZ")
    zero = {s: 0 * H for s, H in (("X", HX), ("Z", HZ))}
    two = {s: Q.np.block([[H, zero[s]], [zero[s], H]]) for s, H in (("X", HX), ("Z", HZ))}
    assert not (two["X"] @ two["Z"].T % 2).any()
    assert 2 * n - Q.gf2.rank(two["X"]) - Q.gf2.rank(two["Z"]) == 2 * doc["k"]
    piece = {**F.row_of(doc, "12-4-2"), "proved": 2}
    text = F.describe_sum([piece, piece])
    assert text == f"2 x 12-4-2.json, side by side, which give [[{2 * n},{2 * doc['k']},2]] w={piece['w']}"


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


def test_a_branch_that_is_behind_is_judged_on_the_boards_current_state(repo, tmp_path, capsys):
    root = tmp_path / "r"
    git = lambda *args: subprocess.run(  # noqa: E731
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True, capture_output=True
    )

    def on_main(slug, doc):
        git("checkout", "-q", "main")
        path = root / "codes" / f"{slug}.json"
        path.unlink() if doc is None else path.write_text(json.dumps(doc), encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", "x")
        git("checkout", "-q", "pr")

    assert repo({"4-1-3": _doc(B, d=3)}, "--enforce") == 0
    on_main("4-1-3-b", _doc(A, d=3))
    assert repo({"4-1-3": _doc(B, d=3, extra=1)}, "--enforce") == 1  # taken on main since; not in the branch
    assert "already held by [[4,1,3]] w=4 4-1-3-b.json" in capsys.readouterr().out
    on_main("4-1-3-b", None)
    assert repo({"4-1-3": _doc(B, d=3, extra=2)}, "--enforce") == 0  # and free again


def test_the_base_board_ignores_what_the_working_tree_holds(repo, tmp_path):
    root = tmp_path / "r"
    cand = F.row_of(_doc(B, d=3), "4-1-3")
    (root / "codes" / "4-1-3.json").write_text(json.dumps(_doc(B, d=3)), encoding="utf-8")  # not committed
    assert F.BaseBoard(str(root), "main").refusals(cand) == []  # its own file does not hold it
    (root / "codes" / "4-1-2.json").unlink()
    tie = F.row_of(_doc(B), "4-1-2-b")
    assert "already held by [[4,1,2]]" in F.BaseBoard(str(root), "main").refusals(tie)[0]  # still on main
    assert F.BaseBoard(str(root), "main").refusals(F.row_of(_doc(A), "x"), _doc(A)) == []  # the same code: a revision


def test_a_local_run_fetches_the_base_and_answers_without_a_network(repo, tmp_path, capsys):
    root, up = tmp_path / "r", tmp_path / "up"
    run = lambda *args, cwd=root: subprocess.run(  # noqa: E731
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True, capture_output=True
    )
    run("clone", "-q", "-b", "main", str(root), str(up))
    run("remote", "add", "upstream", str(up))
    run("fetch", "-q", "upstream")
    repo({"4-1-3": _doc(B, d=3)})
    (up / "codes" / "4-1-3-b.json").write_text(json.dumps(_doc(A, d=3)), encoding="utf-8")
    run("add", "-A", cwd=up)
    run("commit", "-q", "-m", "x", cwd=up)
    args = ["--root", str(root), "--base", "upstream/main", "--enforce"]
    assert F.main(args) == 0  # as last fetched
    assert F.main([*args, "--fetch"]) == 1
    run("remote", "set-url", "upstream", str(tmp_path / "gone"))
    capsys.readouterr()
    assert F.main([*args, "--fetch"]) == 1
    assert "could not fetch upstream/main" in capsys.readouterr().out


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


def _certificate(doc, lower):
    """Return a partial certificate that proves d >= lower on both sides of this entry."""
    side = {"exact": False, "proved_min": lower}
    return {
        "d": doc["distance"]["d"],
        "d_exact": False,
        "d_lower": lower,
        "sides": {"X": dict(side), "Z": dict(side)},
        "verification": {"checks_sha256": Q.checks_sha256(doc)},
    }


@pytest.mark.parametrize(
    "lower, bound, by_the_pr, status",
    [
        (2, True, False, 1),  # the base proves the piece's distance
        (None, True, False, 0),  # only claimed
        (2, False, False, 0),  # a certificate of other checks
        (2, True, True, 0),  # a certificate the PR itself brings
    ],
)
def test_a_side_by_side_match_needs_a_certificate_on_the_base(repo, tmp_path, capsys, lower, bound, by_the_pr, status):
    root = tmp_path / "r"
    piece = _doc(A)
    piece["distance"].update(X={"value": 2}, Z={"value": 2})

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True)

    if not by_the_pr:
        git("checkout", "-q", "main")
    (root / "codes" / "4-1-2.json").write_text(json.dumps(piece))
    if lower:
        cert = _certificate(piece, lower)
        if not bound:
            cert["verification"]["checks_sha256"] = "0" * 64
        (root / "certs").mkdir()
        (root / "certs" / "4-1-2.json").write_text(json.dumps(cert))
    git("add", "-A")
    git("commit", "-q", "-m", "piece")
    if not by_the_pr:
        git("checkout", "-q", "pr")
        git("merge", "-q", "main")
    assert repo({"8-2-2": _doc(([[0, 1, 2, 3]], [[4, 5, 6, 7]]), n=8, k=2)}, "--enforce") == status
    out = capsys.readouterr().out
    if status:
        assert "::error::codes/8-2-2.json does no better than smaller entries" in out and "2 x 4-1-2.json" in out
    elif not by_the_pr:
        assert "note: [[8,2,2]]" in out and "this holds nothing" in out


def _second_entry_on_main(root, slug, doc):
    """Add an entry to main and bring it into the PR's branch."""

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True)

    git("checkout", "-q", "main")
    (root / "codes" / f"{slug}.json").write_text(json.dumps(doc))
    git("add", "-A")
    git("commit", "-q", "-m", "second")
    git("checkout", "-q", "pr")
    git("merge", "-q", "main")


def _piece_on_main(root, slug, piece, cert):
    """Leave one entry and its certificate on main and start the PR's branch from there."""

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True)

    git("checkout", "-q", "main")
    (root / "codes" / "4-1-2.json").unlink()
    (root / "codes" / f"{slug}.json").write_text(json.dumps(piece))
    (root / "certs").mkdir()
    (root / "certs" / f"{slug}.json").write_text(json.dumps(cert))
    git("add", "-A")
    git("commit", "-q", "-m", "piece")
    git("checkout", "-q", "pr")
    git("merge", "-q", "main")


def _with_sides(doc, d=2):
    doc["distance"] = {"d": d, "X": {"value": d}, "Z": {"value": d}}
    return doc


@pytest.mark.parametrize(
    "edit", ["none", "rewrite the proof", "delete the proof", "edit the piece", "remove the piece"]
)
def test_a_pr_cannot_switch_the_rule_off_by_touching_a_piece(repo, tmp_path, capsys, edit):
    root = tmp_path / "r"
    piece = _with_sides(_doc(A))
    _piece_on_main(root, "4-1-2", piece, _certificate(piece, 2))
    cert, entries = root / "certs" / "4-1-2.json", {"8-2-2": _doc(([[0, 1, 2, 3]], [[4, 5, 6, 7]]), n=8, k=2)}
    if edit == "rewrite the proof":
        cert.write_text(json.dumps(_certificate(piece, 2), indent=1))
    elif edit == "delete the proof":
        cert.unlink()
    elif edit == "edit the piece":
        entries["4-1-2"] = {**piece, "references": ["x"]}
    elif edit == "remove the piece":
        entries["4-1-2"] = None
    assert repo(entries, "--enforce") == 1
    assert "2 x 4-1-2.json" in capsys.readouterr().out


@pytest.mark.parametrize("renamed", [False, True])
def test_a_piece_the_pr_corrects_counts_at_its_new_distance_without_its_proof(repo, tmp_path, capsys, renamed):
    piece = _with_sides(_doc(A), 3)
    _piece_on_main(tmp_path / "r", "4-1-3", piece, _certificate(piece, 3))
    cand = {"8-2-2": _doc(([[0, 1, 2, 3]], [[4, 5, 6, 7]]), n=8, k=2)}
    assert repo(cand, "--enforce") == 1, "held before the correction"
    capsys.readouterr()
    lower = _with_sides(_doc(A), 2)
    assert repo({"4-1-3": None, "4-1-2": lower} if renamed else {"4-1-3": lower}, "--enforce") == 0
    out = capsys.readouterr().out
    assert "side by side, which give [[8,2,2]]" in out and "this holds nothing" in out  # at 2, and only claimed


@pytest.mark.parametrize("renamed", [True, False])
def test_a_correction_that_costs_the_point_warns_on_the_entry_and_stands(repo, tmp_path, capsys, renamed):
    _second_entry_on_main(tmp_path / "r", "4-1-3", _doc(B, d=3))  # alone at d = 3, tied with 4-1-2 at 2
    lower = _doc(B)
    assert repo({"4-1-3": None, "4-1-2-b": lower} if renamed else {"4-1-3": lower}, "--enforce") == 0
    out = capsys.readouterr().out
    name = "4-1-2-b" if renamed else "4-1-3"
    assert f"::warning file=codes/{name}.json,title=Entry corrected to a lower distance::" in out
    assert "at its corrected distance (d = 3 -> 2)" in out and "::error" not in out


def test_a_finding_from_before_the_correction_is_logged_and_not_a_warning(repo, tmp_path, capsys):
    _second_entry_on_main(tmp_path / "r", "4-1-2-b", _doc(B))  # tied with 4-1-2 already
    assert repo({"4-1-2": _doc(A, d=1)}, "--enforce") == 0
    out = capsys.readouterr().out
    assert "it is dominated by [[4,1,2]]" in out and "already so at d = 2" in out and "::warning" not in out


@pytest.mark.parametrize("step", ["moved_on_base", "board_rows", "local_changes"])
def test_a_board_that_cannot_be_read_holds_no_correction_but_still_holds_a_new_entry(repo, monkeypatch, capsys, step):
    def broken(*args):
        raise OSError("no board")

    monkeypatch.setattr(F, step, broken)
    assert repo({"4-1-2": _doc(A, d=1)}, "--enforce") == 0
    assert "could not be compared at its lower distance (OSError: no board)" in capsys.readouterr().out
    assert repo({"8-2-2": _doc(([[0, 1, 2, 3]], [[4, 5, 6, 7]]), n=8, k=2)}, "--enforce") == 1
    assert "::error::the frontier check could not run: no board" in capsys.readouterr().out


def test_a_correction_that_still_holds_its_point_and_an_edit_say_nothing(repo, tmp_path, capsys):
    _second_entry_on_main(tmp_path / "r", "4-1-2-b", _doc(B))
    assert repo({"4-1-2": _doc(A, provenance={"notes": "edited"})}, "--enforce") == 0
    assert "::warning" not in capsys.readouterr().out  # tied since before this PR, and no distance moved


def test_a_correction_nothing_else_matches_says_nothing(repo, capsys):
    assert repo({"4-1-2": _doc(A, d=1)}, "--enforce") == 0
    assert "::warning" not in capsys.readouterr().out


def test_a_correction_is_judged_side_by_side_too(repo, tmp_path, capsys):
    piece = _with_sides(_doc(A), 2)
    _piece_on_main(tmp_path / "r", "4-1-2", piece, _certificate(piece, 2))
    pair = ([[0, 1, 2, 3]], [[4, 5, 6, 7]])
    _second_entry_on_main(tmp_path / "r", "8-2-3", _doc(pair, d=3, n=8, k=2))
    assert repo({"8-2-3": None, "8-2-2": _doc(pair, n=8, k=2)}, "--enforce") == 0
    out = capsys.readouterr().out
    assert "::at its corrected distance (d = 3 -> 2)" in out and "2 x 4-1-2.json, side by side" in out


def test_a_corrected_entry_does_not_hide_a_refused_one(repo, tmp_path, capsys):
    _second_entry_on_main(tmp_path / "r", "4-1-3", _doc(B, d=3))
    third = ([[0, 1, 2, 3]], [[0, 2], [1, 3]])
    assert repo({"4-1-3": _doc(B), "4-1-2-c": _doc(third)}, "--enforce") == 1
    out = capsys.readouterr().out
    assert "::error::codes/4-1-2-c.json" in out and "::at its corrected distance" in out


def test_a_fault_while_judging_a_correction_holds_nothing(repo, monkeypatch, capsys):
    def broken(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(F, "refusals", broken)
    assert repo({"4-1-2": _doc(A, d=1)}, "--enforce") == 0
    assert "could not be compared at its lower distance (RuntimeError: boom)" in capsys.readouterr().out


def test_the_circuit_exception_covers_a_side_by_side_match():
    pieces = [small(36, 6, 6, d_circ=4)] * 2
    assert F.advances_circuit_frontier(dict(CAND, d_circ=5), pieces, pieces)
    assert not F.advances_circuit_frontier(dict(CAND, d_circ=5), [small(36, 6, 6)] * 2, [])


@pytest.mark.parametrize("d_circs, held", [((6,), True), ((5,), True), ((4,), False), ((4, 6), True), ((None,), True)])
def test_the_circuit_exception_is_lost_to_a_placement_that_reaches_its_d_circ(tmp_path, capsys, d_circs, held):
    """Two [[36,6,6]] with d_circ 6 give a [[72,12,6]] with d_circ 6, whichever placement is found first."""
    (tmp_path / "codes").mkdir()
    entries = F.SmallEntries(str(tmp_path), {f"codes/36-6-6-{i}.json": "" for i in range(len(d_circs))})
    entries.rows = {f"36-6-6-{i}": {**small(36, 6, 6, d_circ=c), "slug": f"36-6-6-{i}"} for i, c in enumerate(d_circs)}
    messages, slugs = F.refusals([dict(CAND, d_circ=5)], list(entries.rows.values()), entries)
    assert bool(messages) == held and slugs == {"cand"}
    assert ("advances the circuit frontier" in capsys.readouterr().out) != held


SQUARE = {"layers": 1, "coordinates": [[0, 0], [1, 0], [1, 1], [0, 1]]}


def _laid_out(doc, loc, d=3):
    return {**_with_sides(doc, d), "locality": loc}


def test_g_is_the_sites_and_needs_an_honest_planar_layout_within_a_cap():
    sys.path.insert(0, os.path.join(ROOT, "site"))
    from site_rules import geo_score

    for loc in (SQUARE, {**SQUARE, "layers": 2}, {**SQUARE, "coordinates": [[0, 0], [3, 0], [3, 1], [0, 1]]}):
        doc = _laid_out(_doc(A), loc)
        assert F.geometric_efficiency([F.row_of(doc, "x")], "d") == pytest.approx(geo_score(doc, 4, 1, 3, None)[0])
    close = [[0, 0], [0.1, 0], [0.1, 0.1], [0, 0.1]]  # a denser scale would buy any score
    stacked = [[0, 0], [0, 0], [1, 1], [0, 1]]  # two qubits on a site of a single layer
    deep = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]  # scored by another formula
    far = [[0, 0], [99, 0], [99, 1], [0, 1]]  # in the unrestricted class
    for coords in (close, stacked, deep, far):
        assert F.row_of(_laid_out(_doc(A), {**SQUARE, "coordinates": coords}), "x")["geometry"] is None
    assert F.row_of(_doc(A), "x")["geometry"] is None


def laid(n, k, d, r, layers=1, proved=None, **kw):
    return {**small(n, k, d, proved=proved, lc="local-2d-bilayer", **kw), "geometry": (r, layers)}


def _entries(tmp_path, rows):
    (tmp_path / "codes").mkdir(exist_ok=True)
    entries = F.SmallEntries(str(tmp_path), {f"codes/{r['slug']}.json": "" for r in rows})
    entries.rows = {r["slug"]: r for r in rows}
    return entries


PLANAR = {**CAND, "locality_class": "local-2d-bilayer", "geometry": (2.0, 1)}


@pytest.mark.parametrize(
    "change, pieces, exempt",
    [
        ({}, [laid(36, 6, 6, 4.0)], True),  # the pieces give n, k, d and w on a wider radius
        ({}, [laid(36, 6, 6, 2.0)], False),  # a tie on all five is a match
        ({}, [laid(36, 6, 6, 2.0 * (1 + 1e-8))], False),  # and so is rounding
        ({}, [laid(36, 6, 6, 2.0, layers=2)], True),  # one layer more
        ({}, [laid(36, 6, 6, 4.0), laid(36, 6, 6, 1.5, code_type="stabilizer")], True),
        ({}, [laid(36, 6, 6, 4.0), laid(18, 3, 6, 1.5, proved=5)], True),  # only claimed: holds nobody
        ({}, [laid(36, 6, 6, 4.0), laid(18, 3, 6, 1.5)], False),  # the closer pieces hold it, not the first found
        ({}, [laid(36, 9, 6, 2.1)], False),  # a little wider, and more logical qubits for it
        ({}, [laid(36, 6, 12, 2.5)], False),  # or a higher distance
        ({}, [laid(36, 6, 6, 4.0), laid(40, 30, 6, 1.0), laid(200, 90, 6, 1.0)], False),
        ({}, [laid(36, 6, 6, 4.0), laid(200, 90, 6, 1.0)], True),  # too large to be a piece: no cell record needed
        ({"geometry": None}, [laid(36, 6, 6, 4.0)], False),
        ({"d": 2}, [laid(36, 6, 2, 4.0)], False),
    ],
)
def test_a_layout_passes_when_no_placement_reaches_its_g(tmp_path, capsys, change, pieces, exempt):
    pieces = [{**p, "slug": f"{p['slug']}-{i}"} for i, p in enumerate(pieces)]
    messages, held = F.refusals([{**PLANAR, **change}], [], _entries(tmp_path, pieces))
    assert bool(messages) != exempt and held == {"cand"}
    assert ("no placement that matches it reaches" in capsys.readouterr().out) == exempt
    assert ("no layout exception" in "".join(messages)) == (not exempt and "geometry" not in change)


def test_an_unproved_claim_of_the_new_code_counts_as_any_claim_does(tmp_path):
    assert not F.refusals([{**PLANAR, "proved": 1}], [], _entries(tmp_path, [laid(36, 6, 6, 4.0)]))[0]


def test_a_layout_does_not_excuse_a_tie_or_a_dominated_code(tmp_path):
    for n in (72, 70):
        holder = laid(n, 12, 6, 5.0)
        assert F.refusals([PLANAR], [holder], _entries(tmp_path, [holder]))[0]


def _placements(rows, n):
    """Yield every multiset of `rows` on at most n qubits."""
    if rows:
        for count in range(n // rows[0]["n"] + 1):
            for rest in _placements(rows[1:], n - count * rows[0]["n"]):
                yield [rows[0]] * count + rest
    else:
        yield []


def test_the_search_for_a_placement_with_its_g_is_exact():
    rng = random.Random(9)
    seen = set()
    for _ in range(400):
        rows = [
            laid(
                rng.randint(4, 12),
                rng.randint(1, 4),
                rng.randint(5, 9),
                rng.choice((1.0, 1.5, 2.0, 3.0)),
                rng.choice((1, 2)),
            )
            for _ in range(rng.randint(1, 4))
        ]
        cand = {**PLANAR, "n": rng.randint(13, 26), "k": rng.randint(2, 7), "geometry": (rng.uniform(1, 3), 1)}
        g = F.geometric_efficiency([cand], "d")
        good = [
            p
            for p in _placements([r for r in rows if r["proved"] >= 6], cand["n"])
            if p and sum(r["k"] for r in p) >= cand["k"] and F.geometric_efficiency(p) >= g * (1 - 1e-6)
        ]
        pieces = F.side_by_side_laid_out(cand, rows)
        assert (pieces is not None) == bool(good)
        if pieces is not None:
            assert sum(p["n"] for p in pieces) <= cand["n"] and sum(p["k"] for p in pieces) >= cand["k"]
            assert min(p["proved"] for p in pieces) >= 6 and F.geometric_efficiency(pieces) >= g * (1 - 1e-6)
        seen.add(bool(good))
    assert seen == {True, False}


def test_reading_only_what_the_layout_search_needs_changes_no_answer(tmp_path, monkeypatch):
    rng = random.Random(10)
    unread, seen = 0, set()
    for _ in range(100):
        true = {}
        for i in range(rng.randint(1, 50)):
            d = rng.randint(6, 8)
            r = laid(
                rng.randint(3, 20),
                rng.randint(1, 6),
                d,
                rng.uniform(1, 4),
                rng.choice((1, 2)),
                proved=rng.randint(5, d),
            )
            true[f"{r['slug']}-s{i}"] = {**r, "slug": f"{r['slug']}-s{i}"}
        entries = F.SmallEntries(str(tmp_path), {f"codes/{slug}.json": "" for slug in true})
        (tmp_path / "codes").mkdir(exist_ok=True)
        asked = []
        monkeypatch.setattr(entries, "_row", lambda slug, true=true, asked=asked: asked.append(slug) or true[slug])
        cand = {**PLANAR, "n": rng.randint(21, 60), "k": rng.randint(4, 20), "geometry": (rng.uniform(1, 3), 1)}
        want = F.side_by_side_laid_out(cand, list(true.values())) is not None
        assert (entries.placement(cand, layouts=True) is not None) == want
        unread += len(true) - len(asked)
        seen.add(want)
    assert unread > 0 and seen == {True, False}


def test_a_closer_layout_passes_ci_and_a_matched_one_does_not(repo, tmp_path, capsys):
    root = tmp_path / "r"
    wide = {**SQUARE, "coordinates": [[0, 0], [2, 0], [2, 2], [0, 2]]}
    piece = _laid_out(_doc(A), wide)
    _piece_on_main(root, "4-1-3", piece, _certificate(piece, 3))

    def cand(step):
        coords = [[x * step + 9 * i, y * step] for i in range(2) for x, y in SQUARE["coordinates"]]
        return _laid_out(_doc(([[0, 1, 2, 3]], [[4, 5, 6, 7]]), n=8, k=2), {"layers": 1, "coordinates": coords})

    assert repo({"8-2-3": cand(2)}, "--enforce") == 1
    out = capsys.readouterr().out
    assert "2 x 4-1-3.json" in out and "is matched too" in out
    assert repo({"8-2-3": cand(1)}, "--enforce") == 0  # no certificate: the claim counts as any does
    assert "no placement that matches it reaches" in capsys.readouterr().out


def test_a_later_board_of_the_same_commit_keeps_what_was_read(repo, tmp_path):
    root = str(tmp_path / "r")
    first = F.BaseBoard(root, "main")
    first.small._row("4-1-2")
    assert "4-1-2" in F.BaseBoard(root, "main", first).small.rows
    repo({"4-1-3": _doc(B, d=3)})
    assert F.BaseBoard(root, "pr", first).small.rows == {}  # another commit


def _github(monkeypatch, prs, docs, labels=(), passed=True):
    monkeypatch.setattr(F.prs_api, "open_prs", lambda repo, exclude: {n: {} for n in prs})
    monkeypatch.setattr(F.prs_api, "pr_entries", lambda repo, n: list(docs[n]))
    monkeypatch.setattr(F.prs_api, "fetch_heads", lambda root, ns: None)
    monkeypatch.setattr(F.prs_api, "drop_heads", lambda root, ns: None)
    monkeypatch.setattr(F.prs_api, "pr_doc", lambda root, n, p: docs[n][p])
    monkeypatch.setattr(F, "verify_passed", lambda root, repo, n: passed)
    monkeypatch.setattr(F, "has_label", lambda repo, n, label=F.LABEL: label in labels)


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


# ---- no stacking on unverified: a large distance-only claim waits until what it beats has stood 72 hours


def _on_main(root, files, days_ago=0):
    """Commit {relative path: JSON or None} to main `days_ago` days back and bring it into the PR's branch."""
    stamp = f"@{int(time.time()) - int(days_ago * 86400)} +0000"
    env = {**os.environ, "GIT_COMMITTER_DATE": stamp, "GIT_AUTHOR_DATE": stamp}

    def git(*args):
        cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args]
        subprocess.run(cmd, cwd=root, check=True, env=env, capture_output=True)

    git("checkout", "-q", "main")
    for rel, data in files.items():
        path = root / rel
        if data is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "main")
    git("checkout", "-q", "pr")
    git("merge", "-q", "main")


PEER = _doc(A)  # 4-1-2 on main: n = 4, k = 1, w = 4, d = 2
STACKED = {"4-1-3": _doc(B, d=3)}  # the same n, k and w at a higher d: a gain on d alone


@pytest.fixture
def stacking(monkeypatch):
    monkeypatch.setattr(F, "STACK_MIN_D", 3)


def _later(monkeypatch, hours):
    now = F._now() + datetime.timedelta(hours=hours)
    monkeypatch.setattr(F, "_now", lambda: now)


def test_a_distance_only_claim_on_a_new_entry_is_held_until_it_has_stood_three_days(repo, stacking, capsys):
    assert F.STACK_HOURS == 72
    assert repo(STACKED, "--enforce") == 1
    out = capsys.readouterr().out
    assert "::error::codes/4-1-3.json claims d = 3 and gains on distance alone (check weight no better) " in out
    assert "over [[4,1,2]] w=4 4-1-2.json has stood at its distance and checks only since " in out
    assert "It can be filed from " in out and "re-run this check then and it passes" in out


def test_the_message_gives_the_time_it_becomes_fileable(repo, tmp_path, stacking):
    _on_main(tmp_path / "r", {"codes/4-1-2.json": _doc(A, provenance={"notes": "edited"})}, days_ago=1)
    root = tmp_path / "r"
    (since,) = F.stood_since(str(root), "main", ["4-1-2"]).values()
    (message,) = F.BaseBoard(str(root), "main").refusals(F.row_of(_doc(B, d=3), "4-1-3"))
    release = since + datetime.timedelta(hours=72)
    assert f"only since {since:%Y-%m-%d %H:%M} UTC" in message and f"filed from {release:%Y-%m-%d %H:%M} UTC" in message


@pytest.mark.parametrize("hours, held", [(71.5, 1), (72.5, 0)])
def test_a_re_run_after_three_days_passes(repo, monkeypatch, stacking, hours, held):
    _later(monkeypatch, hours)
    assert repo(STACKED, "--enforce") == held


def test_the_default_threshold_is_forty(repo, capsys):
    assert F.STACK_MIN_D == 40
    assert repo(STACKED, "--enforce") == 0


def test_a_certified_peer_is_not_waited_for(repo, tmp_path, stacking, capsys):
    root = tmp_path / "r"
    peer = _with_sides(_doc(A))
    _piece_on_main(root, "4-1-2", peer, _certificate(peer, 2))
    assert repo(STACKED, "--enforce") == 0
    assert "whose d is certified" in capsys.readouterr().out


def test_a_claim_that_gains_on_more_than_d_is_not_held(repo, stacking):
    assert repo({"4-2-3": _doc(B, d=3, k=2)}, "--enforce") == 0  # more k as well
    lighter = _doc(([[0, 1, 2]], [[0, 1], [2, 3]]), d=3)
    assert repo({"4-1-3-b": lighter}, "--enforce") == 0  # a lighter check as well


def test_a_peer_with_lighter_checks_counts_too(repo, monkeypatch, tmp_path, stacking, capsys):
    # 4-1-2-l has lighter checks than the claim: not the gate's d-only peer, but a distance-only claim all the same
    _on_main(tmp_path / "r", {"codes/4-1-2-l.json": _doc(([[0, 1, 2]], [[0, 1]]))})
    _later(monkeypatch, 24)
    assert repo(STACKED, "--enforce") == 1
    out = capsys.readouterr().out
    assert "[[4,1,2]] w=3 4-1-2-l.json has stood" in out and "[[4,1,2]] w=4 4-1-2.json has stood" in out


def test_a_revision_is_not_judged(repo, stacking, capsys):
    assert repo({"4-1-2": None, "4-1-3": _doc(A_AGAIN, d=3)}, "--enforce") == 0
    assert "an edit or a correction" in capsys.readouterr().out


def test_only_the_rules_own_label_clears_it(repo, monkeypatch, stacking, capsys):
    _github(monkeypatch, [], {}, labels=[F.LABEL])
    assert repo(STACKED, *PR) == 1
    _github(monkeypatch, [], {}, labels=[F.STACK_LABEL])
    assert repo({"4-1-3": _doc(B, d=3, extra=1)}, *PR) == 0
    assert f"label {F.STACK_LABEL} is set" in capsys.readouterr().out


def test_submit_asks_the_same_question_of_the_base_board(repo, monkeypatch, tmp_path, stacking):
    root = tmp_path / "r"
    cand = F.row_of(_doc(B, d=3), "4-1-3")
    (message,) = F.BaseBoard(str(root), "main").refusals(cand)
    assert "gains on distance alone (check weight no better) over [[4,1,2]] w=4 4-1-2.json" in message
    assert F.BaseBoard(str(root), "main").refusals(F.row_of(_doc(A_AGAIN, d=3), "x"), _doc(A_AGAIN, d=3)) == []
    _later(monkeypatch, 80)
    assert F.BaseBoard(str(root), "main").refusals(cand) == []


def _history(root):
    """Make a base with one entry: created ten days ago, a layout edit five, its distance edited in place one."""
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    (root / "codes").mkdir()
    times = {}
    for days, doc in ((10, _doc(A)), (5, _doc(A, locality={"x": 1})), (1, _doc(A, d=3, locality={"x": 1}))):
        (root / "codes" / "4-1-2.json").write_text(json.dumps(doc), encoding="utf-8")
        stamp = int(time.time()) - days * 86400
        env = {**os.environ, "GIT_COMMITTER_DATE": f"@{stamp} +0000", "GIT_AUTHOR_DATE": f"@{stamp} +0000"}
        for args in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", str(days)]):
            subprocess.run(["git", *args], cwd=root, check=True, env=env)
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True)
        times[days] = (sha.stdout.strip(), datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc))
    return times


def test_the_clock_starts_at_the_last_change_of_the_checks_or_d(tmp_path):
    times = _history(tmp_path / "b")
    root = str(tmp_path / "b")
    assert F.stood_since(root, "main", ["4-1-2"]) == {"4-1-2": times[1][1]}  # d edited in place
    assert F.stood_since(root, times[5][0], ["4-1-2"]) == {"4-1-2": times[10][1]}  # a layout edit is not a change
    assert F.stood_since(root, "main", ["9-9-9"]) == {"9-9-9": None}  # not on the base
    recent = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=3)
    assert F.stood_since(root, "main", ["4-1-2", "9-9-9"], recent) == {"4-1-2": times[1][1], "9-9-9": None}
    assert F.stood_since(root, times[5][0], ["4-1-2"], recent) == {"4-1-2": F.EARLIER}  # unchanged in the window


def test_a_shallow_history_holds_the_claim_and_says_why(tmp_path, capsys):
    _history(tmp_path / "b")
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{tmp_path / 'b'}", str(shallow)], check=True)
    assert F.stood_since(str(shallow), "HEAD", ["4-1-2"]) == {"4-1-2": None}
    rule = F.Stacking(str(shallow), "HEAD", lambda slug: _doc(A, d=3), lambda slug: None)
    cand = F.row_of(_doc(B, d=4), "4-1-4")
    (message,) = rule.refusals([dict(cand, d=40)], [F.row_of(_doc(A, d=3), "4-1-2")])
    assert "the base's history does not say since when [[4,1,3]] w=4 4-1-2.json" in message
    assert "git fetch --unshallow" in message and "filed from" not in message


def test_the_rules_relation_is_wider_than_the_gates():
    """distance_only_over: same n, k and type, check weight no better, a lower d above 1; d_only_peer is within it."""
    rng = random.Random(8)
    cells = ("unrestricted", "local-2d-bilayer", "local-2d-single")

    def draw():
        kind = rng.choice(("CSS", "stabilizer"))
        return row(
            rng.randint(10, 11),
            rng.randint(1, 2),
            rng.randint(1, 4),
            rng.randint(5, 8),
            lc=rng.choice(cells),
            code_type=kind,
        )

    wider = set()
    for _ in range(4000):
        cand, b = draw(), draw()
        want = (
            b["code_type"] == cand["code_type"]
            and (b["n"], b["k"]) == (cand["n"], cand["k"])
            and b["w"] <= cand["w"]
            and 1 < b["d"] < cand["d"]
        )
        assert F.distance_only_over(b, cand) == want
        if F.d_only_peer(b, cand):
            assert want
        wider.add(want and not F.d_only_peer(b, cand))
    assert wider == {True, False}


def test_d_only_peer_is_the_gates_relation():
    """validate_candidate.py's novelty: dominated on d alone, over an entry of d > 1, in a cell no looser."""
    rng = random.Random(7)
    cells = ("unrestricted", "local-2d-bilayer", "local-2d-single")

    def draw():
        return row(rng.randint(10, 11), rng.randint(1, 2), rng.randint(1, 4), rng.randint(5, 8), lc=rng.choice(cells))

    seen = set()
    for _ in range(4000):
        cand, b = draw(), draw()
        in_cell = (
            F._WEIGHT_ORDER[b["weight_class"]] <= F._WEIGHT_ORDER[cand["weight_class"]]
            and F._LOCAL_ORDER[b["locality_class"]] <= F._LOCAL_ORDER[cand["locality_class"]]
        )
        gains = [
            ax
            for ax, better in (("n", b["n"] > cand["n"]), ("k", b["k"] < cand["k"]), ("d", b["d"] < cand["d"]))
            + (("w", b["w"] > cand["w"]),)
            if better
        ]
        dominated = b["n"] >= cand["n"] and b["k"] <= cand["k"] and b["d"] <= cand["d"] and b["w"] >= cand["w"]
        gate = in_cell and dominated and gains == ["d"] and b["d"] > 1
        assert F.d_only_peer(b, cand) == gate
        seen.add(gate)
    assert seen == {True, False}
    sys.path.insert(0, os.path.join(ROOT, "research", "kit"))
    import peer_audit

    cand = row(10, 1, 4, 6, "cand")
    board = [row(10, 1, 3, 6, "p"), row(10, 1, 1, 6, "placeholder"), row(10, 1, 3, 5, "lighter")]
    assert peer_audit.d_only_peers(cand, board) == ["[[10,1,3]] w=6 p.json"]
