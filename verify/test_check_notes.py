"""A new entry ships a note that says how it is built, found and bounded (issue #19522)."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import check_notes as N
import check_prose
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "cli"))

BUILT = "The checks are the cyclic shifts of a(x) = 1 + x^3 + x^7 and its mirror image on two blocks of qubits."
FOUND = (
    "We drew 4,000 exponent triples at random, kept those with enough logical qubits, and ran a short search on each."
)
BOUND = "The distance is an upper bound: 2,000,000 trials on each side found nothing lighter than the stored operator."
MORE = (
    "Two other triples looked better at first and came down to five once the longer run finished, so they were "
    "dropped. Nothing else about this family was recorded, and the larger block sizes were never looked at."
)
GOOD = f"# [[72,12,6]] a test code\n\n{BUILT}\n\n{FOUND}\n\n{BOUND}\n\n{MORE}\n"


def missing(text, **kw):
    return [why for why, _ in N.shortfalls(text, "72-12-6", **kw)]


def test_a_plain_note_without_any_template_heading_passes():
    assert missing(GOOD) == []


@pytest.mark.parametrize(
    ("dropped", "why"),
    [(BUILT, "how to rebuild"), (FOUND, "how the code was found"), (BOUND, "what the distance rests on")],
)
def test_each_part_of_the_minimum_is_asked_for(dropped, why):
    filler = "These words only make the text long enough, and they say nothing at all about the matter in hand today. "
    assert [why in w for w in missing(GOOD.replace(dropped, filler))] == [True]


def test_repeats_headings_and_comments_are_not_length():
    short = f"{BUILT} {FOUND} {BOUND}"
    assert missing(short + "\n" + MORE) == []
    thin = "Built from codes/144-12-12.json by halving. Upper bound."
    assert (
        missing(thin)
        == missing("\n".join([thin] * 20))
        == missing(thin + "\n## " + MORE)
        == missing(f"{thin}<!-- {MORE} -->")
    )
    assert "too short" in missing(thin)[0]


def test_the_entrys_own_file_and_parameters_do_not_say_how_to_rebuild_it():
    text = GOOD.replace(BUILT, "The [[72,12,6]] code is in `codes/72-12-6.json`, as an unlifted mirror arrangement.")
    assert any("rebuild" in w for w in missing(text))
    assert missing(text, construction="a = [0, 3, 7], b = [1, 2, 5]") == []
    assert missing(text.replace("72-12-6.json", "144-12-12.json")) == []


def test_the_generated_note_passes_only_with_a_search_to_state():
    from commands import submit

    doc = {
        "n": 72,
        "k": 12,
        "family": "bivariate-bicycle",
        "checks": {"X": [[0, 1]], "Z": [[0, 1]]},
        "distance": {"d": 6, "X": {"value": 6, "confidence": "upper_bound", "witness": [0, 1, 2, 3, 4, 5]}},
        "provenance": {
            "authors": ["@me"],
            "construction": "bivariate bicycle code with A = x^3 + y + y^2 on Z_6 x Z_6",
        },
    }
    args = SimpleNamespace(name="", construction="", family="", authors=["@me"])
    bare = missing(submit.note_stub(doc, {}, args, "72-12-6", placeholders=False))
    assert "the note does not say how the code was found" in bare
    doc["provenance"]["search_budget"] = {"candidates_screened": 4000, "ris_trials_per_side": 20000, "tool": "kit"}
    assert missing(submit.note_stub(doc, {}, args, "72-12-6", placeholders=False)) == []


@pytest.fixture
def repo(tmp_path, monkeypatch):
    def git(*args):
        cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args]
        subprocess.run(cmd, cwd=tmp_path, check=True, capture_output=True)

    def write(files):
        for path, text in files.items():
            full = tmp_path / path
            full.parent.mkdir(parents=True, exist_ok=True)
            if text is None:
                full.unlink()
            else:
                full.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")

    def run(files, *flags, commit=True):
        write(files)
        if commit:
            git("add", "-A")
            git("commit", "-q", "-m", "x")
        return check_prose.main(["--root", str(tmp_path), "--base", "main", *flags])

    git("init", "-q", "-b", "main")
    write({"codes/18-2-4.json": entry(18, 2, 4)})  # an older entry, without a note
    git("add", "-A")
    git("commit", "-q", "-m", "x")
    git("checkout", "-q", "-b", "pr")
    return run


def entry(n, k, d, **provenance):
    doc = {"n": n, "k": k, "code_type": "CSS", "checks": {"X": [[0]], "Z": [[1]]}, "distance": {"d": d}}
    return {**doc, "provenance": {"authors": ["@me"], "construction": "a test code", **provenance}}


def test_a_new_entry_without_a_note_is_refused_and_with_one_passes(repo, capsys):
    assert repo({"codes/72-12-6.json": entry(72, 12, 6)}) == 1
    assert "codes/72-12-6.json: new entry without a note" in capsys.readouterr().out
    assert repo({"notes/72-12-6.md": GOOD}) == 0


def test_a_thin_note_is_refused_with_what_to_add(repo, capsys):
    assert repo({"codes/72-12-6.json": entry(72, 12, 6), "notes/72-12-6.md": "# [[72,12,6]] a code\n"}) == 1
    out = capsys.readouterr().out
    assert "too short" in out and "say what was searched" in out and "The minimum" in out


def test_an_edit_or_a_distance_revision_of_an_entry_without_a_note_passes(repo):
    assert repo({"codes/18-2-4.json": entry(18, 2, 4, notes="edited")}) == 0
    assert repo({"codes/18-2-4.json": None, "codes/18-2-3.json": entry(18, 2, 3)}) == 0


def other(n, k, d, i):
    return {**entry(n, k, d), "checks": {"X": [[i]], "Z": [[i + 1]]}}


def test_a_correction_exempts_only_itself_not_new_codes_at_its_n_and_k(repo, capsys):
    files = {"codes/18-2-4.json": None, "codes/18-2-3.json": entry(18, 2, 3)}
    files |= {f"codes/18-2-{d}-b.json": other(18, 2, d, d) for d in (5, 6)}
    assert repo(files) == 1
    out = capsys.readouterr().out
    assert "codes/18-2-5-b.json: new entry without a note" in out and "codes/18-2-6-b.json" in out
    assert "18-2-3.json" not in out


def test_new_matrices_under_a_removed_entrys_n_and_k_are_a_new_entry(repo, capsys):
    assert repo({"codes/18-2-4.json": None, "codes/18-2-3.json": other(18, 2, 3, 5)}) == 1
    assert "codes/18-2-3.json: new entry without a note" in capsys.readouterr().out


def test_the_packaging_tools_tell_a_staged_correction_from_a_staged_new_code(repo, capsys):
    files = {"codes/18-2-4.json": None, "codes/18-2-3.json": entry(18, 2, 3), "codes/18-2-5-b.json": other(18, 2, 5, 5)}
    flags = ["--files", "codes/18-2-3.json", "codes/18-2-5-b.json"]
    assert repo(files, *flags, commit=False) == 1
    out = capsys.readouterr().out
    assert "codes/18-2-5-b.json: new entry without a note" in out and "18-2-3.json:" not in out


def test_a_batch_can_cite_one_fieldnote_for_its_search(repo, capsys):
    note = GOOD.replace(FOUND, "How we got here is written up in `fieldnotes/2026-12-01-sweep.md`, once for the batch.")
    files = {"codes/72-12-6.json": entry(72, 12, 6), "notes/72-12-6.md": note}
    assert repo(files) == 1  # the fieldnote is not in the tree
    assert "how the code was found" in capsys.readouterr().out
    assert repo({"fieldnotes/2026-12-01-sweep.md": f"# A sweep\n\n{FOUND}\n"}) == 0


def test_the_packaging_tools_ask_before_the_commit(repo, capsys):
    files = ["--files", "codes/72-12-6.json", "notes/72-12-6.md"]
    thin = {"codes/72-12-6.json": entry(72, 12, 6), "notes/72-12-6.md": "# [[72,12,6]] a code\n"}
    assert repo(thin, *files, commit=False) == 1
    assert "too short" in capsys.readouterr().out
    assert repo({"notes/72-12-6.md": GOOD}, *files, commit=False) == 0


def test_a_base_that_cannot_be_read_fails_closed(tmp_path, capsys):
    assert N.check_new_entries("nowhere", str(tmp_path), []) is False
    assert "could not diff" in capsys.readouterr().out
