"""The warning on a distance claim far above the Gilbert-Varshamov distance (issue #18508)."""

import json
import math
import os
import subprocess
import sys

import check_claimed_distance as C
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "research", "kit"))
import bounds  # noqa: E402


def _doc(n, k, d, code_type="stabilizer", **extra):
    return {"n": n, "k": k, "code_type": code_type, "checks": {"S": []}, "distance": {"d": d}, **extra}


def test_the_reference_is_the_packaging_tools_reference():
    for n in (2, 7, 20, 100, 341, 678, 1000):
        for k in {1, n // 6 or 1, n // 2, n}:
            assert C.gv_distance(n, k, True) == bounds.gv_reference(n, k, "CSS")
            assert C.gv_distance(n, k, False) == bounds.gv_reference(n, k, "stabilizer")


def test_the_reference_is_the_formula_of_the_issue():
    for n, k in ((30, 5), (100, 20), (678, 113)):
        fits = [d for d in range(1, n + 1) if sum(3**j * math.comb(n, j) for j in range(1, d)) < 2 ** (n - k)]
        assert C.gv_distance(n, k, False) == max(fits)
    assert C.gv_distance(678, 113, False) == 101


def test_the_code_of_the_issue_warns_and_its_correction_does_not():
    assert C.excess(_doc(678, 113, 166)) == (166, 101)
    assert C.excess(_doc(678, 113, 61)) is None


def test_the_line_is_above_the_ratio_and_from_min_n_up():
    assert C.excess(_doc(678, 113, 126)) is None  # 1.25 * 101 = 126.25
    assert C.excess(_doc(678, 113, 127)) == (127, 101)
    assert C.excess(_doc(99, 1, 99)) is None
    assert C.excess(_doc(100, 1, 99)) is not None


def test_a_css_code_is_compared_with_css_codes():
    css, every = C.gv_distance(678, 113, True), C.gv_distance(678, 113, False)
    assert css < every
    assert C.excess(_doc(678, 113, every, "CSS")) == (every, css)


@pytest.mark.parametrize(("proved", "warns"), [(127, False), (126, True)])
def test_a_proved_distance_is_not_questioned(monkeypatch, proved, warns):
    monkeypatch.setattr(C.frontier, "proved_distance", lambda doc, cert: proved)
    assert bool(C.excess(_doc(678, 113, 127), {})) is warns


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "codes").mkdir()

    def git(*args):
        cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args]
        subprocess.run(cmd, cwd=tmp_path, check=True, capture_output=True)

    def commit(files):
        for slug, doc in files.items():
            text = doc if isinstance(doc, str) else json.dumps(doc)
            (tmp_path / "codes" / f"{slug}.json").write_text(text, encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", "x")

    git("init", "-q", "-b", "main")
    commit({"678-113-166": _doc(678, 113, 166)})
    git("checkout", "-q", "-b", "pr")

    def run(files, *flags):
        commit(files)
        return C.main(["--root", str(tmp_path), "--base", "main", *flags])

    return run


def test_a_new_entry_warns_and_never_fails(repo, capsys):
    assert repo({"695-139-159": _doc(695, 139, 159)}) == 0
    out = capsys.readouterr().out
    assert out.count("::warning") == 1 and "codes/695-139-159.json claims d = 159" in out


def test_an_edit_that_claims_no_more_is_left_alone(repo, capsys):
    assert repo({"678-113-166": _doc(678, 113, 160, notes="x")}) == 0
    assert "::warning" not in capsys.readouterr().out
    assert repo({"678-113-166": _doc(678, 113, 167)}) == 0
    assert "::warning" in capsys.readouterr().out


def test_the_whole_board_can_be_listed_worst_first(repo, capsys):
    assert repo({"695-139-159": _doc(695, 139, 159), "72-12-6": _doc(72, 12, 6)}, "--all") == 0
    lines = [x for x in capsys.readouterr().out.splitlines() if "::warning" in x]
    assert ["678-113-166" in lines[0], "695-139-159" in lines[1], len(lines)] == [True, True, 2]


def test_a_broken_entry_is_left_to_the_verifier(repo, capsys):
    assert repo({"695-139-160": "{", "695-139-161": _doc("695", None, 161), "695-139-159": _doc(695, 139, 159)}) == 0
    assert capsys.readouterr().out.count("::warning") == 1


def test_a_base_that_cannot_be_read_is_an_error(tmp_path, capsys):
    assert C.main(["--root", str(tmp_path), "--base", "nowhere"]) == 1
    assert "could not run" in capsys.readouterr().out
