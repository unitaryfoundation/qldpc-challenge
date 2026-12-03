"""d = 1 entries are verified provenance but not ranked (issue #8230).

Board-policy decision (stated on the tracker, issue #8230; implemented in
PR #8066): a
d = 1 code has a weight-1 logical, so it is the trivial corner of any cell
it occupies, and the board ranks only d >= 2. The d = 1 files stay in
codes/ and keep their pages, references, and research-log rows (they are
provenance: 56 d >= 2 entries name one as a construction parent), so the
cut lives where the ranking is -- build.ranked_entries(), called once per
board in build() -- not in load_entries(), and not in the CLI's board view.
"""

import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_site_build():
    spec = importlib.util.spec_from_file_location("site_build_d1_ranking", os.path.join(ROOT, "site", "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


D1_DOC = {
    "schema_version": "0.5",
    "name": "[[3,1,1]] test",
    "code_type": "CSS",
    "n": 3,
    "k": 1,
    "checks": {"X": [[0, 1]], "Z": [[0, 1, 2]]},
    "distance": {
        "d": 1,
        "X": {"value": 2, "witness": [0, 2], "confidence": "exact"},
        "Z": {"value": 1, "witness": [2], "confidence": "exact"},
    },
    "family": "other",
    "provenance": {"construction": "unit test", "authors": ["@tester"]},
}


def test_ranked_entries_cuts_d1_only():
    build = load_site_build()
    e1 = {"d": 1}
    e2 = {"d": 2}
    e3 = {"d": 6}
    assert build.ranked_entries([e1, e2, e3]) == [e2, e3]
    assert build.ranked_entries([]) == []


def test_d1_entry_has_a_page_but_no_board_row(tmp_path):
    build = load_site_build()
    codes = tmp_path / "codes"
    codes.mkdir()
    with open(codes / "3-1-1.json", "w") as f:
        json.dump(D1_DOC, f)
    with open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")) as f:
        ranked_doc = json.load(f)
    with open(codes / "72-6-6.json", "w") as f:
        json.dump(ranked_doc, f)
    build.ROOT = str(tmp_path)
    build.DOCS = str(tmp_path / "docs")
    build.CERTS = str(tmp_path / "certs")

    entries = build.load_entries()
    assert sorted(e["d"] for e in entries) == [1, 6]  # the loader keeps both

    build.build()

    # the page stays: the d = 1 file is provenance, not an off-board secret
    assert os.path.exists(os.path.join(build.DOCS, "codes", "3-1-1.html"))
    with open(os.path.join(build.DOCS, "codes", "3-1-1.json")) as f:
        assert json.load(f)["n"] == 3

    with open(os.path.join(build.DOCS, "index.html")) as f:
        index = f.read()
    assert 'data-code="72-6-6"' in index  # the ranked entry carries its row
    assert 'data-code="3-1-1"' not in index  # the d = 1 entry carries none

    with open(os.path.join(build.DOCS, "stats.json")) as f:
        stats = json.load(f)
    assert stats["css_codes"] == 1  # the board's count, not the file count
    assert stats["verified_codes"] == 1
    assert stats["tracks"] >= 1  # the d = 6 fixture's cells survived the cut
