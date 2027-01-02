"""The literature index must hold what its sources published, and nothing else (issue #10818).

No test touches the network: downloads are faked, and the constructions are
checked against codes and group tables the repository already carries.
"""

import hashlib
import io
import json
import os
import sys
import zipfile

import numpy as np
import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import build_index as bi  # noqa: E402

COMMIT = "0" * 40


def _pin(data, path="f"):
    return {"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _serve(monkeypatch, data):
    asked = []
    monkeypatch.setattr(bi, "open_url", lambda url: asked.append(url) or io.BytesIO(data))
    return asked


# -- downloads are data, and only the pinned data --------------------------
def test_a_download_must_match_its_pin(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    _serve(monkeypatch, b"changed")
    for wanted in (b"pinned!", b"pinned"):  # the same length, and a shorter one
        with pytest.raises(bi.SourceError, match="differs from the pin"):
            bi.fetch("a/b", COMMIT, _pin(wanted), str(cache))
    assert not cache.exists(), "a refused download must not be kept"


def test_a_download_is_kept_under_its_hash_and_checked_again(tmp_path, monkeypatch):
    pin = _pin(b"data", "../../dir name/[[1,2]].npy")
    asked = _serve(monkeypatch, b"data")
    assert bi.fetch("a/b", COMMIT, pin, str(tmp_path)) == b"data"
    assert asked == [f"https://raw.githubusercontent.com/a/b/{COMMIT}/../../dir%20name/%5B%5B1%2C2%5D%5D.npy"]
    assert os.listdir(tmp_path) == [pin["sha256"]], "no name from a source becomes a path"
    assert bi.fetch("a/b", COMMIT, pin, str(tmp_path), offline=True) == b"data" and len(asked) == 1
    (tmp_path / pin["sha256"]).write_bytes(b"dat!")
    with pytest.raises(bi.SourceError, match="differs from the pin"):
        bi.fetch("a/b", COMMIT, pin, str(tmp_path))


def test_a_bad_address_or_an_oversized_file_is_refused_before_any_request(tmp_path, monkeypatch):
    asked = _serve(monkeypatch, b"data")
    good = _pin(b"data")
    for repo, commit, pin in (
        ("a/b", "main", good),
        ("a/b/../c", COMMIT, good),
        ("a/b", COMMIT, {**good, "bytes": bi.MAX_FILE + 1}),
        ("a/b", COMMIT, {**good, "sha256": "../x"}),
    ):
        with pytest.raises(bi.SourceError):
            bi.fetch(repo, commit, pin, str(tmp_path))
    with pytest.raises(bi.SourceError, match="not in the cache"):
        bi.fetch("a/b", COMMIT, good, str(tmp_path), offline=True)
    assert not asked


def test_a_redirect_is_refused():
    request = bi.urllib.request.Request("https://raw.githubusercontent.com/a")
    with pytest.raises(bi.SourceError, match="redirects"):
        bi._NoRedirect().redirect_request(request, None, 302, "", {}, "https://example.invalid/")


def test_an_archive_that_unpacks_too_large_is_refused(monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("zeros", b"0" * 10_000)
    assert bi.archive(buf.getvalue()).namelist() == ["zeros"]
    monkeypatch.setattr(bi, "MAX_UNPACKED", 9_999)
    with pytest.raises(bi.SourceError, match="larger than the limit"):
        bi.archive(buf.getvalue())


def test_a_pickled_array_is_not_loaded():
    buf = io.BytesIO()
    np.save(buf, np.array([{}], dtype=object), allow_pickle=True)
    files = {f"processor_codes/x/[[4,2,2]]/{h}.npy": buf.getvalue() for h in ("Hx", "Hz")}
    with pytest.raises(ValueError, match="allow_pickle"):
        list(bi.read_yarn(files))


# -- the source list --------------------------------------------------------
def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def test_every_indexed_source_is_classed_dated_and_not_ours():
    classes = _json(bi.CLASSES)
    listed = _json(bi.SOURCE_LIST)["collections"]
    names = [s for c in listed for s in c["sources"]]
    assert len(names) == len(set(names))
    for c in listed:
        assert c["reader"] in bi.READERS and c["paper"] and c["licence"]
        assert "unitaryfoundation" not in c.get("repo", ""), "the index holds published work, not this project's"
        for p in c.get("files", []):
            bi.file_url(c["repo"], c["commit"], p["path"])
            assert 0 < p["bytes"] <= bi.MAX_FILE and len(p["sha256"]) == 64
    for name in names:
        assert name in classes["literature"] and name not in classes["not_literature"]
        assert name in classes["published"], f"{name}: a match must be able to say when it was published"
    assert set(classes["published"]) <= set(classes["literature"])


def test_a_source_that_is_not_classed_as_literature_is_refused(tmp_path):
    collection = {"reader": "bravyi", "sources": {"bravyi2024_bb": {"codes": 8}}}
    with pytest.raises(bi.SourceError, match="not listed as literature"):
        bi.build([collection], {}, str(tmp_path), str(tmp_path))
    assert os.listdir(tmp_path) == []


# -- constructions ----------------------------------------------------------
def test_the_committed_group_tables_agree_with_the_kits():
    """The kit's full tables were exported separately, three of them by an older GAP."""
    kit = os.path.join(bi.ROOT, "research", "kit", "groups")
    groups, compared = bi.load_groups(), 0
    for name in sorted(os.listdir(kit)):
        if name.startswith("smallgroup_") and name.endswith(".json"):
            doc = _json(os.path.join(kit, name))
            gid = (doc["order"], doc["gap_id"])
            if gid in groups:
                assert bi.multiplication_table(gid[0], groups[gid]) == doc["table"], name
                compared += 1
    assert compared >= 5


def test_generators_of_a_subgroup_are_refused():
    with pytest.raises(bi.SourceError, match="do not generate"):
        bi.multiplication_table(4, [[2, 3, 0, 1]])


def test_the_hand_entered_codes_have_the_published_k(tmp_path):
    collection = {"reader": "bravyi", "sources": {"bravyi2024_bb": {"codes": 8}}}
    bi.build([collection], {"bravyi2024_bb": "r"}, str(tmp_path), str(tmp_path), log=lambda _: None)
    lines = (tmp_path / "literature_matrices.jsonl").read_text(encoding="utf-8").splitlines()
    rows = {r["id"]: r for r in map(json.loads, lines)}
    gross = rows["bravyi2024:[[144,12,12]]"]
    assert (gross["n"], gross["k"], gross["w"], len(rows)) == (144, 12, 6, 8)


def test_a_twisted_torus_with_no_twist_is_the_torus():
    a, b = bi.polynomial("x^3+y+y^2"), bi.polynomial("y^3+x+x^2")
    plain = bi.lattice_two_block((12, 0), (0, 6), a, b)
    assert bi.lattice_two_block((12, 6), (0, 6), a, b) == plain, "the same lattice, another basis"
    assert bi.lattice_two_block((0, 6), (-12, 0), a, b) == plain
    X, Z = bi.lattice_two_block((3, 2), (0, 5), a, b)
    assert len(X) == 15 and bi.commute(X, Z, 30)


def test_polynomials_plain_and_latex():
    assert bi.polynomial("1+x^{-1}y^{3}+xy") == bi.polynomial("$1{+}x^{-1}y^{3}{+}xy$") == [(0, 0), (-1, 3), (1, 1)]
    with pytest.raises(bi.SourceError):
        bi.polynomial("1+z")


def test_the_archive_rows_become_the_codes_they_describe():
    """Two rows that list the identity explicitly, and one that implies it."""

    def packed(name, text):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(name, text)
        return buf.getvalue()

    files = {
        "abelian.zip": packed("a.txt", "   5   1   2   3   [ 2 ]   [ 3 ]\n"),
        "nonabelian.zip": packed("b.txt", "   6   1   2   2   [ 1, 2 ]   [ 1, 4 ]\n"),
    }
    abelian, other = bi.read_lin_pryadko(files)
    assert abelian["id"] == "2bga:SmallGroup(5,1):a[2]:b[3]" and bi.why_refused(abelian) == (None, 2)
    assert {len(r) for r in other["X"] + other["Z"]} == {4}, "the identity is not added twice"
    files["abelian.zip"] = packed("a.txt", "5 1 2 [ 2 ] [ 3 ]\n")
    with pytest.raises(bi.SourceError, match="unexpected row"):
        list(bi.read_lin_pryadko(files))


def test_codes_added_after_the_paper_are_a_source_of_their_own():
    group = {"gap_id": [3, 1], "generators": [[1, 2, 0]]}
    code = {"id": "i", "n": 6, "k": 2, "d": 2, "group": {"gap_id": [3, 1]}, "a": [0, 1], "b": [0, 2]}
    codes = [{**code, "name": "ab_6_2_2"}, {**code, "name": "w9kd_6_2_2"}]
    files = {
        "data/groups.jsonl": json.dumps(group).encode(),
        "data/codes.jsonl": "\n".join(map(json.dumps, codes)).encode(),
    }
    assert [c["source"] for c in bi.read_bicycle_race(files)] == [
        "lee2026_bicycle_race",
        "lee2026_bicycle_race_update",
    ]


# -- the build --------------------------------------------------------------
STEANE = [[0, 2, 4, 6], [1, 2, 5, 6], [3, 4, 5, 6]]


def test_a_code_that_is_not_what_its_source_says_is_refused():
    good = {"n": 7, "X": STEANE, "Z": STEANE, "k": 1}
    assert bi.why_refused(good) == (None, 1)
    assert "states k = 2" in bi.why_refused({**good, "k": 2})[0]
    assert "commute" in bi.why_refused({**good, "Z": [[0]]})[0]
    assert "leaves the qubits" in bi.why_refused({**good, "n": 6})[0]


def test_another_number_of_codes_than_recorded_leaves_no_index(tmp_path, monkeypatch):
    code = {"source": "s", "id": "steane", "n": 7, "X": STEANE, "Z": STEANE, "k": 1}
    monkeypatch.setitem(bi.READERS, "fake", lambda _files: iter([code, {**code, "k": 3}]))

    def run(want):
        return bi.build(
            [{"reader": "fake", "sources": {"s": want}}], {"s": "r"}, str(tmp_path), str(tmp_path), log=lambda _: None
        )

    with pytest.raises(bi.SourceError, match="recorded"):
        run({"codes": 2})
    assert os.listdir(tmp_path) == []
    report = run({"codes": 1, "refused": 1})
    assert [r["id"] for r in report["refused"]] == ["steane"]
    assert sorted(os.listdir(tmp_path)) == ["index_manifest.json", "literature_matrices.jsonl"]


# -- the checker reads it ---------------------------------------------------
def test_the_checker_finds_relabelled_and_swapped_codes(tmp_path):
    """The signature filter must drop no match, in either orientation."""
    pytest.importorskip("pynauty")
    import iso_check
    from iso_common import Code

    def relabel(rows, n):
        return [[(3 * q + 1) % n for q in r] for r in rows]

    X, Z = bi.lattice_two_block((5, 0), (0, 5), [(0, 0), (1, 0), (0, 2)], [(0, 0), (2, 1)])
    Xg, Zg = [*X, sorted(set(X[0]) ^ set(X[1]))], Z  # one redundant X check: X and Z now differ in shape
    n = 50
    q = (3 * np.arange(n) + 1) % n
    assert len(set(q)) == n
    k = n - bi.rank(X) - bi.rank(Z)
    published = {"k": k, "source": "paper"}
    literature = [
        Code("plain", n, relabel(Xg, n), relabel(Zg, n), dict(published)),
        Code("swapped", n, relabel(Zg, n), relabel(Xg, n), dict(published)),
        Code("other", n, *bi.lattice_two_block((5, 0), (0, 5), [(0, 0), (1, 0)], [(0, 0), (0, 1), (2, 2)]), {"k": k}),
    ]
    board = {
        name: Code(name, n, *checks, {"k": k, "d": 1, "w": 5, "family": None, "novelty": None, "on_frontier_now": None})
        for name, checks in (("entry", (Xg, Zg)), ("twin", (relabel(Zg, n), relabel(Xg, n))), ("lone", (X, Z[:-2])))
    }
    rows, seen = iso_check.compare(board, iter(literature))
    found = {(r["board_slug"], r["other_id"], r["xz_swapped"]) for r in rows}
    assert found == {
        ("entry", "twin", True),
        ("entry", "plain", False),
        ("entry", "swapped", True),
        ("twin", "plain", True),
        ("twin", "swapped", False),
    }
    assert all(r["permutation_verified"] for r in rows)
    assert seen["literature_matrices"] == 3
