"""A new entry built from a board entry names it, and its n and k fit the operation (issue #19522).

The git half runs on a temp repository, since what counts as a new entry rather
than a correction is decided from the diff, as in test_check_frontier.py.
"""

import json
import os
import re
import subprocess

import check_derived as D
import check_frontier as F
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _schema():
    with open(os.path.join(ROOT, "schema", "code.schema.json"), encoding="utf-8") as f:
        return json.load(f)


def _board(**docs):
    return docs.get


def _entry(n, k, construction="built by hand", **prov):
    return {"n": n, "k": k, "provenance": {"authors": ["@a"], "construction": construction, **prov}}


def _derived(n, k, parent, op, construction=None):
    return _entry(
        n,
        k,
        construction or f"made from codes/{parent}.json",
        derived_from={"entry": f"codes/{parent}.json", "operation": op},
    )


@pytest.mark.parametrize(
    "op, child, parent, fits",
    [
        ("halve", (10, 5), (20, 10), True),
        ("halve", (102, 11), (204, 22), True),
        ("halve", (10, 4), (20, 10), False),
        ("halve", (11, 5), (20, 10), False),
        ("double", (56, 22), (28, 11), True),
        ("double", (338, 92), (169, 46), True),
        ("double", (56, 21), (28, 11), False),
        ("lift", (196, 48), (98, 24), True),
        ("lift", (294, 10), (98, 24), True),  # k is not fixed
        ("lift", (98, 24), (98, 24), False),  # m >= 2
        ("lift", (200, 48), (98, 24), False),
        ("shorten", (102, 9), (105, 6), True),  # k may rise
        ("shorten", (175, 48), (186, 64), True),  # or fall
        ("shorten", (105, 6), (105, 6), False),
        ("puncture", (103, 27), (104, 30), True),
        ("puncture", (105, 30), (104, 30), False),
        ("check_deletion", (128, 50), (128, 48), True),
        ("check_deletion", (128, 48), (128, 48), True),  # redundant checks dropped: same code, lighter checks
        ("check_deletion", (128, 47), (128, 48), False),
        ("check_deletion", (127, 50), (128, 48), False),
        ("check_addition", (112, 27), (112, 28), True),
        ("check_addition", (112, 29), (112, 28), False),
        ("check_addition", (111, 27), (112, 28), False),
        ("template", (128, 32), (136, 34), True),
        ("template", (936, 72), (962, 74), True),
        ("other", (597, 16), (300, 8), True),
    ],
)
def test_each_operation_checks_what_it_fixes_of_n_and_k(op, child, parent, fits):
    board = _board(**{"9-9-9": _entry(*parent)})
    got = D.findings("codes/1-1-1.json", _derived(*child, "9-9-9", op), board)
    assert (got == []) is fits
    if not fits:
        assert op in got[0][0] and "[[" in got[0][0]


def test_the_schema_lists_the_operations_the_check_knows():
    field = _schema()["properties"]["provenance"]["properties"]["derived_from"]
    assert field["properties"]["operation"]["enum"] == list(D.OPERATIONS)
    assert field["required"] == ["entry", "operation"]
    assert re.match(field["properties"]["entry"]["pattern"], "codes/42-6-6b.json")
    assert re.match(field["properties"]["entry"]["pattern"], "codes/105-30-8-tv-t1.json")
    assert not re.match(field["properties"]["entry"]["pattern"], "42-6-6b")


def test_the_schema_accepts_the_field_and_refuses_a_malformed_one():
    jsonschema = pytest.importorskip("jsonschema")
    validator = jsonschema.Draft202012Validator(_schema())
    with open(os.path.join(ROOT, "codes", "12-4-2.json"), encoding="utf-8") as f:
        doc = json.load(f)
    assert not list(validator.iter_errors(doc))
    for field, ok in (
        ({"entry": "codes/24-8-2.json", "operation": "halve"}, True),
        ({"entry": "codes/24-8-2.json", "operation": "fold"}, False),
        ({"entry": "24-8-2", "operation": "halve"}, False),
        ({"entry": "codes/24-8-2.json"}, False),
        ({"entry": "codes/24-8-2.json", "operation": "halve", "m": 2}, False),
    ):
        doc["provenance"]["derived_from"] = field
        assert (not list(validator.iter_errors(doc))) is ok, field


def test_a_construction_that_names_a_board_entry_needs_a_parent():
    board = _board(**{"20-10-3": _entry(20, 10)})
    got = D.findings("codes/10-5-2.json", _entry(10, 5, "X-SYMPLECTIC-HALVE of codes/20-10-3.json."), board)
    assert len(got) == 1 and "codes/20-10-3.json" in got[0][0] and "derived_from" in got[0][1]
    assert "provenance.references" in got[0][1]  # the way out for a comparison


def test_nothing_is_asked_of_an_entry_that_names_no_board_entry():
    board = _board(**{"20-10-3": _entry(20, 10)})
    assert D.findings("codes/10-5-2.json", _entry(10, 5, "a bivariate bicycle code"), board) == []
    # its own path, or a path the board does not hold, asks nothing either
    assert D.findings("codes/10-5-2.json", _entry(10, 5, "see codes/10-5-2.json, once codes/30-1-1.json"), board) == []


def test_a_declared_clifford_relabeling_needs_nothing_more():
    board = _board(**{"20-10-3": _entry(20, 10)})
    doc = _entry(20, 10, "CZ(0,1) block-2 Clifford relabel of codes/20-10-3.json", clifford_relabel_of="20-10-3")
    assert D.findings("codes/10-5-2.json", doc, board) == []


def test_a_missing_parent_is_refused():
    got = D.findings("codes/10-5-2.json", _derived(10, 5, "30-1-1", "halve"), _board())
    assert len(got) == 1 and "not on the board" in got[0][0] and "renamed" in got[0][1]


def test_a_code_is_not_derived_from_itself():
    got = D.findings("codes/10-5-2.json", _derived(10, 5, "10-5-2", "other"), _board(**{"10-5-2": _entry(10, 5)}))
    assert got and "the entry itself" in got[0][0]


def test_a_malformed_declaration_is_refused_with_the_list():
    board = _board(**{"20-10-3": _entry(20, 10)})
    for bad in (
        {"entry": "20-10-3", "operation": "halve"},
        {"entry": "codes/20-10-3.json", "operation": "fold"},
        "codes/20-10-3.json",
    ):
        got = D.findings("codes/10-5-2.json", _entry(10, 5, derived_from=bad), board)
        assert got and "halve, double, lift" in got[0][1]


def _doc(checks, n, k, d=2, **prov):
    HX, HZ = checks
    return {
        "schema_version": "0.2",
        "name": f"[[{n},{k},{d}]]",
        "code_type": "CSS",
        "n": n,
        "k": k,
        "checks": {"X": HX, "Z": HZ},
        "distance": {"d": d},
        "provenance": {"authors": ["@a"], "construction": "by hand", **prov},
    }


# a [[4,1]] parent and two [[8,2]] codes: its two copies, and a second presentation of them
PARENT = ([[0, 1, 2, 3]], [[0, 1], [2, 3]])
COPIES = ([[0, 1, 2, 3], [4, 5, 6, 7]], [[0, 1], [2, 3], [4, 5], [6, 7]])
COPIES_AGAIN = ([[0, 1, 2, 3], [4, 5, 6, 7]], [[0, 1], [0, 1, 2, 3], [4, 5], [6, 7]])
DOUBLED = {"entry": "codes/4-1-2.json", "operation": "double"}
NAMING = "two copies of codes/4-1-2.json"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    def identities(doc):  # the fixtures carry no witnesses, so identity is read from the row spaces alone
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

    # the base holds the parent and an old entry that names it without a declaration
    git("init", "-q", "-b", "main")
    commit({"4-1-2": _doc(PARENT, 4, 1), "8-2-2": _doc(COPIES, 8, 2, construction=NAMING)})
    git("checkout", "-q", "-b", "pr")

    def run(files, *flags):
        commit(files)
        return D.main(["--root", str(root), "--base", "main", *flags])

    run.root = str(root)
    return run


def test_a_new_entry_without_its_parent_warns_and_fails_only_when_enforced(repo, capsys):
    assert repo({"8-2-2-b": _doc(COPIES_AGAIN, 8, 2, construction=NAMING)}) == 0
    out = capsys.readouterr().out
    assert "::warning::codes/8-2-2-b.json: provenance.construction names the board entry codes/4-1-2.json" in out
    assert D.main(["--root", repo.root, "--base", "main", "--enforce"]) == 1
    assert "::error::" in capsys.readouterr().out


def test_a_declared_parent_that_fits_passes(repo, capsys):
    doc = _doc(COPIES_AGAIN, 8, 2, construction=NAMING, derived_from=DOUBLED)
    assert repo({"8-2-2-b": doc}, "--enforce") == 0
    assert "each names its parent" in capsys.readouterr().out


def test_a_wrong_relation_is_refused(repo, capsys):
    doc = _doc(COPIES_AGAIN, 8, 2, construction=NAMING, derived_from={**DOUBLED, "operation": "halve"})
    assert repo({"8-2-2-b": doc}, "--enforce") == 1
    assert "does not fit operation 'halve'" in capsys.readouterr().out


def test_a_parent_missing_from_the_board_is_refused(repo, capsys):
    doc = _doc(COPIES_AGAIN, 8, 2, derived_from={**DOUBLED, "entry": "codes/4-1-3.json"})
    assert repo({"8-2-2-b": doc}, "--enforce") == 1
    assert "codes/4-1-3.json, which is not on the board" in capsys.readouterr().out


def test_a_parent_added_by_the_same_pr_counts(repo):
    parent = _doc(([[0, 1, 2, 3]], [[0, 1], [1, 2]]), 4, 1)
    child = _doc(COPIES_AGAIN, 8, 2, derived_from={**DOUBLED, "entry": "codes/4-1-2-b.json"})
    assert repo({"4-1-2-b": parent, "8-2-2-b": child}, "--enforce") == 0


def test_a_revision_is_not_judged(repo, capsys):
    # an edit in place, and a distance correction that renames the file, of the old undeclared entry
    assert repo({"8-2-2": _doc(COPIES, 8, 2, construction=NAMING + ", laid out")}, "--enforce") == 0
    assert "not a new one" in capsys.readouterr().out
    assert repo({"8-2-2": None, "8-2-1": _doc(COPIES, 8, 2, d=1, construction=NAMING)}, "--enforce") == 0
    assert "codes/8-2-1.json: an edit or a correction" in capsys.readouterr().out


def test_an_old_entry_is_left_alone(repo, capsys):
    # the base's 8-2-2 names its parent without a declaration; a PR that adds an unrelated code is not refused for it
    assert repo({"4-1-2-c": _doc(([[0, 1, 2, 3]], [[0, 2], [1, 3]]), 4, 1)}, "--enforce") == 0
    assert "8-2-2" not in capsys.readouterr().out


# The phrases the board's derived entries use, with the operation each one is.
PHRASES = {
    "halve": r"X-SYMPLECTIC-HALVE .*?of the CSS board entry codes/({s})\.json",
    "double": r"X-SYMPLECTIC-DOUBLE .*?of the stabilizer board entry codes/({s})\.json",
    "lift": r"\(A-COVER\) of codes/({s})\.json",
    "check_deletion": r"^Check deletion from codes/({s})\.json",
    "check_addition": r"^Cyclic CSS parent codes/({s})\.json with one additional",
    "puncture": r"^Puncture (?:qubit \d+ of )?codes/({s})\.json",
    "shorten": r"^(?:One|Two|Three|Four)-qubit shortening .*?Parent \[\[\d+,\d+,\d+\]\] \(`codes/({s})\.json",
}


def _code(slug):
    path = os.path.join(ROOT, "codes", f"{slug}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@pytest.mark.parametrize(
    "child, parent, op",
    [
        ("10-5-2-b", "20-10-3-b", "halve"),
        ("56-22-6-b", "28-11-6", "double"),
        ("196-48-11", "98-24-11", "lift"),
        ("102-9-11", "105-6-16", "shorten"),
        ("103-27-8", "104-30-8", "puncture"),
        ("128-50-5", "128-48-6-b", "check_deletion"),
        ("112-27-6", "112-28-6", "check_addition"),
        ("128-32-8", "136-34-8", "template"),
        ("200-25-11", "400-50-14", "halve"),  # a pair-partition mirror fold
    ],
)
def test_recent_entries_that_name_a_parent(child, parent, op):
    doc, pdoc = _code(child), _code(parent)
    if doc is None or pdoc is None:
        pytest.skip(f"codes/{child}.json or codes/{parent}.json has left the board")
    assert f"codes/{parent}.json" in doc["provenance"]["construction"]
    path, read = f"codes/{child}.json", {parent: pdoc}.get  # the other entries it names are not read
    assert D.findings(path, doc, read)  # filed before the rule: no declaration
    declared = {
        **doc,
        "provenance": {**doc["provenance"], "derived_from": {"entry": f"codes/{parent}.json", "operation": op}},
    }
    assert D.findings(path, declared, read) == []
    if op not in ("template", "other"):
        wrong = "double" if op == "halve" else "halve"
        declared["provenance"]["derived_from"]["operation"] = wrong
        assert D.findings(path, declared, read)


@pytest.mark.fullboard
def test_every_board_entry_a_known_phrase_derives_fits_its_operation():
    seen = dict.fromkeys(PHRASES, 0)
    for name in sorted(os.listdir(os.path.join(ROOT, "codes"))):
        if not name.endswith(".json"):
            continue
        doc = _code(name[:-5])
        construction = str(doc["provenance"].get("construction", ""))
        for op, phrase in PHRASES.items():
            m = re.search(phrase.format(s=D.SLUG), construction)
            if m and _code(m[1]) is not None:
                declared = {"entry": f"codes/{m[1]}.json", "operation": op}
                doc = {**doc, "provenance": {**doc["provenance"], "derived_from": declared}}
                assert D.findings(f"codes/{name}", doc, _code) == [], (name, op)
                seen[op] += 1
    assert seen["halve"] > 100 and seen["double"] > 10 and seen["shorten"] > 50, seen
