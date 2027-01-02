"""The search-reach label on the board and the code page (verify/search_reach.py).

An upper bound that none of CI's own searches has come down to carries an
"unreached" chip on its row and its page, a row flag the unreached / reached
filters read, and a line on the page; a reached one carries only the line, an
entry without a record carries nothing, and a certified distance is never
labelled. The label changes no rank.
"""

import copy
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "verify"))
import search_reach as SR  # noqa: E402


def _load_build():
    spec = importlib.util.spec_from_file_location("site_build_search_reach", os.path.join(ROOT, "site", "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fixture():
    with open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")) as f:
        return json.load(f)


def _build(tmp_path, docs, rows):
    build = _load_build()
    codes = tmp_path / "codes"
    codes.mkdir(parents=True)
    for slug, doc in docs.items():
        (codes / f"{slug}.json").write_text(json.dumps(doc))
    rec = SR.new_file()
    rec["entries"] = rows
    SR.save(rec, str(tmp_path / SR.REACH_PATH))
    build.ROOT = str(tmp_path)
    build.DOCS = str(tmp_path / "docs")
    build.CERTS = str(tmp_path / "certs")
    os.makedirs(os.path.join(build.DOCS, "codes"), exist_ok=True)
    build.build()
    return build


def _read(build, *parts):
    with open(os.path.join(build.DOCS, *parts)) as f:
        return f.read()


def _row(index, slug):
    start = index.index(f'data-href="codes/{slug}.html" data-code="{slug}"')
    return index[start : index.index("</tr>", start)]


def test_unreached_reached_and_unrecorded_entries(tmp_path):
    base = _fixture()
    docs = {"72-6-6": base}
    for suffix in ("b", "c"):
        doc = copy.deepcopy(base)
        doc["name"] = f"copy {suffix}"
        docs[f"72-6-6-{suffix}"] = doc
    dg = SR.code_digest(base)
    rows = {"72-6-6": [6, 9, 3, dg], "72-6-6-b": [6, 6, 2, dg]}
    build = _build(tmp_path, docs, rows)
    index = _read(build, "index.html")
    # an unreached upper bound: chip and flag on the row
    row = _row(index, "72-6-6")
    assert 'data-reach="unreached"' in row and 'class="reachchip unreached"' in row
    assert "their lightest find was weight 9" in row
    # reached and unrecorded: a flag or none, and no chip
    assert 'data-reach="reached"' in _row(index, "72-6-6-b") and "reachchip" not in _row(index, "72-6-6-b")
    assert 'data-reach=""' in _row(index, "72-6-6-c") and "reachchip" not in _row(index, "72-6-6-c")
    # the legend explains it once, and the filter help names both terms
    assert index.count('<span class="reachchip unreached" style="margin-left:0">unreached</span>') == 1
    assert "<code>unreached</code> keeps" in index
    page = _read(build, "codes", "72-6-6.html")
    assert 'class="reachchip unreached"' in page and "<b>independent search</b> unreached" in page
    page_b = _read(build, "codes", "72-6-6-b.html")
    assert "reachchip" not in page_b and "<b>independent search</b> reached" in page_b
    assert "independent search" not in _read(build, "codes", "72-6-6-c.html")


def test_a_row_for_other_checks_or_another_d_is_not_read(tmp_path):
    base = _fixture()
    build = _build(tmp_path, {"72-6-6": base}, {"72-6-6": [6, 9, 3, "0" * 16]})
    assert 'data-reach=""' in _row(_read(build, "index.html"), "72-6-6")


def test_a_certified_distance_is_not_labelled():
    import site_rules

    doc = _fixture()
    row = [6, 9, 3, SR.code_digest(doc)]
    assert site_rules.reach_fields(row, doc, "exact") == {"reach": None, "reach_row": None}
    assert site_rules.reach_fields(row, doc, "ub")["reach"] == "unreached"


def test_the_label_changes_no_rank(tmp_path):
    base = _fixture()
    with_label = _build(tmp_path / "a", {"72-6-6": base}, {"72-6-6": [6, 9, 3, SR.code_digest(base)]})
    without = _build(tmp_path / "b", {"72-6-6": base}, {})
    strip = lambda e: {k: v for k, v in e.items() if k not in ("reach", "reach_row")}  # noqa: E731
    assert [strip(e) for e in with_label.load_entries()] == [strip(e) for e in without.load_entries()]
