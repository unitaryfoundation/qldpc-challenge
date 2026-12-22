"""The leaderboards carry one page of rows and fetch the rest (issue #9070).

Every row used to be in the page, and with it the chart data, the contributors'
code lists and one ranking per weight cap: 26.5 MB of index.html at 6,114
codes. The page now carries its first BOARD_PAGE_ROWS rows and docs/data/ the
rest. What must not change is what a reader can find, so these tests hold the
served rows and the data file to the same renderer, and run the script's own
reader of that file under node.

The boards here are the verifier's [[72,6,6]] and [[5,1,3]] fixtures repeated
under other slugs through the entry list, so nothing depends on a board entry.
"""

import copy
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess

import pytest
import site_assets
import site_board
import site_charts
import site_render

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROW = re.compile(r'<tr class="[^"]*" data-href=.*?</tr>', re.S)


def load_site_build():
    spec = importlib.util.spec_from_file_location("site_build_lazy_board", os.path.join(ROOT, "site", "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def css_entry(tmp_path_factory):
    """One real entry, as load_entries() returns it for the [[72,6,6]] fixture."""
    return _load(tmp_path_factory.mktemp("css"), "72-6-6")


@pytest.fixture(scope="module")
def stabilizer_entry(tmp_path_factory):
    return _load(tmp_path_factory.mktemp("stab"), "5-1-3")


def _load(root, name):
    build = load_site_build()
    (root / "codes").mkdir()
    shutil.copy(os.path.join(ROOT, "verify", "fixtures", f"{name}.json"), root / "codes" / f"{name}.json")
    build.ROOT, build.CERTS = str(root), str(root / "certs")
    [entry] = build.load_entries()
    return entry


def _board(entry, count):
    """``count`` entries that differ from ``entry`` in what the table shows and filters on."""
    out = []
    for i in range(count):
        e = copy.deepcopy(entry)
        e["slug"] = f"{e['slug']}-c{i}"
        e["w"] = 4 + i % 7  # 4..10, so the loaded cap of 8 hides some
        e["eff"] = round(1 + (i * 37 % count) / 10, 4)
        e["date"] = f"2026-{1 + i % 12:02d}-01"
        e["model"] = ["", "Claude <Opus> & co", 'Model "Q" 2'][i % 3]
        e["authors"] = f"Author {i} <a@b>"
        e["authors_list"] = [e["authors"]]
        out.append(e)
    return out


@pytest.fixture(autouse=True)
def _clean_data_files():
    site_render.page_data_files.clear()
    yield
    site_render.page_data_files.clear()


def _data(name):
    return json.loads(site_render.page_data_files[f"data/{name}.json"])


def _node():
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("node is not on PATH: the board script cannot be tested")
        pytest.skip("node is not installed")
    return node


def _board_rows(tmp_path, data):
    """Run the script's boardRows over a data file; return [[attributes, cells HTML], ...]."""
    payload = tmp_path / "rows.json"
    payload.write_text(json.dumps(data), encoding="utf-8")
    runner = site_assets.BOARD_ROWS_JS + (
        "const d=JSON.parse(require('fs').readFileSync(process.argv[1],'utf8'));"
        "process.stdout.write(JSON.stringify(boardRows(d).map(r=>[r.ds,r.cells()])));"
    )
    out = subprocess.run([_node(), "-e", runner, str(payload)], capture_output=True, text=True, timeout=120, check=True)
    return json.loads(out.stdout)


def _served(row):
    """Return a served <tr> as (attributes, cells HTML), the way a browser reads it."""
    tag, _, rest = row.partition(">")
    attrs = {k: html.unescape(v) for k, v in re.findall(r' data-([a-z]+)="([^"]*)"', tag)}
    return attrs, rest[: -len("</tr>")]


# ---------------------------------------------------------------------------
# the data element
# ---------------------------------------------------------------------------


def test_page_data_is_inline_when_small_and_a_file_when_not(monkeypatch):
    value = {"note": "</script><b>&"}
    inline = site_render.page_data_script("blob", value, "index")
    assert site_render.page_data_files == {}
    assert "</script><b>" not in inline and "data-src" not in inline

    monkeypatch.setattr(site_render, "PAGE_DATA_INLINE_MAX", 0)
    by_ref = site_render.page_data_script("blob", value, "index")
    assert _data("index-blob") == value
    src = re.search(r'data-src="([^"]+)"', by_ref).group(1)
    # a stable name, so a page cached before a deploy still finds its file, and
    # a version that follows the content, so a new page never reads the old one
    assert re.fullmatch(r"data/index-blob\.json\?v=[0-9a-f]{12}", src)
    assert site_render.page_data_script("blob", {"note": "other"}, "index") != by_ref
    # the two boards never share a file
    assert "data/stabilizer-blob.json" in site_render.page_data_script("blob", value, "stabilizer")

    for page, element in (("Index", "blob"), ("index", "1blob"), ("../x", "blob")):
        with pytest.raises(ValueError, match="unsafe page data name"):
            site_render.page_data_script(element, value, page)


@pytest.mark.parametrize(
    "values",
    [
        ["a"],
        ["same", "same", "same"],
        ["pre-1-post", "pre-22-post", "pre-1-post", "pre-1-post"],
        ["x", "", "xx"],
        ["aa", "a"],  # the shared prefix and suffix would overlap
        ["ρ²", "ρ³", "ρ²"],
    ],
)
def test_text_column_is_lossless(values):
    c = site_board.text_column(values)
    middle = [c["u"][i] for i in c["i"]] if "u" in c else c["v"]
    assert [c["p"] + m + c["s"] for m in middle] == values


# ---------------------------------------------------------------------------
# the table
# ---------------------------------------------------------------------------


def test_a_board_of_one_page_is_all_in_the_page(css_entry):
    entries = _board(css_entry, site_board.BOARD_PAGE_ROWS)
    table = site_board.board_table(entries, set())
    assert len(ROW.findall(table)) == len(entries)
    assert site_render.page_data_files == {} and "boardrows" not in table and "<noscript>" not in table


@pytest.mark.parametrize("which", ["css_entry", "stabilizer_entry"])
def test_a_longer_board_serves_the_head_of_the_loaded_view(which, request, tmp_path):
    entries = _board(request.getfixturevalue(which), 3 * site_board.BOARD_PAGE_ROWS)
    page = "index" if which == "css_entry" else "stabilizer"
    records = {0, 7, 11}
    table = site_board.board_table(entries, records, page=page)
    served = [_served(r) for r in ROW.findall(table)]
    rows = _board_rows(tmp_path, _data(f"{page}-boardrows"))

    # the data file is the whole table, in the table's default order
    assert len(rows) == len(entries)
    want = sorted(entries, key=lambda e: (-e["eff"], -e["k"], -e["d"], e["n"]))
    assert [ds["code"] for ds, _ in rows] == [e["slug"] for e in want]
    assert {ds["code"] for ds, _ in rows if ds["record"] == "1"} == {entries[i]["slug"] for i in records}

    # the served rows are the first page of what the controls load at, and each
    # is the very row the script would draw in its place
    view = [r for r in rows if int(r[0]["w"]) <= site_board.BOARD_DEFAULT_W]
    assert len(served) == site_board.BOARD_PAGE_ROWS < len(view) < len(rows)
    assert [list(r) for r in served] == view[: len(served)]
    assert f"data-shown={len(view)} data-total={len(rows)}" in table
    controls = site_board.board_controls(entries, records)
    assert f'value={site_board.board_weights(entries)[2]} step=1 aria-label="maximum check weight"' in controls

    # a reader without the script is told what is missing and where it is
    assert f"the first {len(served)} of the {len(view)} codes of check weight at most" in table
    assert 'href="codes/_index.json"' in table


def test_submission_text_stays_escaped_in_the_data_file(css_entry, tmp_path):
    attack = '"><img src=x onerror=alert(1)>'
    entries = _board(css_entry, 2 * site_board.BOARD_PAGE_ROWS)
    for e in entries:
        e["model"], e["authors"] = attack, attack
        e["authors_list"] = [attack]
    site_board.board_table(entries, set())
    for ds, cells in _board_rows(tmp_path, _data("index-boardrows")):
        # an attribute is set as text; a cell is markup, so it is escaped
        assert ds["auth"] == attack and "<img" not in cells and "&lt;img" in cells


def test_page_does_not_grow_with_the_board(css_entry):
    """Ten times the codes: the page's table grows by nothing but its counts."""
    short = site_board.board_table(_board(css_entry, 200), set())
    long = site_board.board_table(_board(css_entry, 2000), set())
    assert len(ROW.findall(short)) == len(ROW.findall(long)) == site_board.BOARD_PAGE_ROWS
    assert abs(len(long) - len(short)) < 0.02 * len(short)


# ---------------------------------------------------------------------------
# the panels
# ---------------------------------------------------------------------------


def test_leaderboard_carries_the_loaded_cap_and_fetches_the_others(css_entry, monkeypatch):
    monkeypatch.setattr(site_render, "PAGE_DATA_INLINE_MAX", 0)
    entries = _board(css_entry, 30)
    for i, e in enumerate(entries):
        e["origin"], e["authors_list"] = "submission", [f"@user{i % 4}"]
    panel = site_board.contributors_panel(entries)
    inline = json.loads(re.search(r'<script id="lbwdata" type="application/json">(.*?)</script>', panel).group(1))
    every = _data("index-lbwrest")
    loaded = inline["idx"][site_board.LB_DEFAULT_W - inline["wmin"]]
    assert inline["b"] == {loaded: every[loaded]}
    assert set(inline["idx"]) == set(every) and len(every) > 1
    assert set(_data("index-cmdata")) == {f"@user{i}" for i in range(4)}


def test_static_frontier_map_is_capped_and_says_so(css_entry, monkeypatch):
    monkeypatch.setattr(site_charts, "FR_STATIC_POINTS", 5)
    monkeypatch.setattr(site_render, "PAGE_DATA_INLINE_MAX", 0)
    entries = _board(css_entry, 12)
    for i, e in enumerate(entries):
        e["n"], e["k"] = 72 + i, 6 + i  # twelve codes, none dominating another
    chart = site_charts.record_chart(entries)
    plot = re.search(r'<div class="plot frplot" id=frplot>(.*?)</div>', chart, re.S).group(1)
    drawn = set(re.findall(r'<a href="codes/([^"]+)\.html">', plot))
    best = sorted(entries, key=lambda e: -e["eff"])[:5]
    assert drawn == {e["slug"] for e in best}
    assert "the map shows the 5 records with the highest kd&sup2;/n, of 12" in chart
    # the legend still counts the frontier, and the chart data holds all of it
    assert "<span class=ci>12 records</span>" in chart
    assert len(_data("index-rcdata")) == 12


def test_build_writes_the_data_files_and_clears_stale_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(site_render, "PAGE_DATA_INLINE_MAX", 0)
    build = load_site_build()
    (tmp_path / "codes").mkdir()
    shutil.copy(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json"), tmp_path / "codes" / "72-6-6.json")
    build.ROOT, build.DOCS, build.CERTS = str(tmp_path), str(tmp_path / "docs"), str(tmp_path / "certs")
    (tmp_path / "docs" / "data").mkdir(parents=True)
    (tmp_path / "docs" / "data" / "index-gone.json").write_text("{}")
    (tmp_path / "docs" / "research-log-9.html").write_text("old")
    build.build()

    index = (tmp_path / "docs" / "index.html").read_text(encoding="utf-8")
    refs = set(re.findall(r'data-src="([^"?]+)\?v=', index))
    assert refs and refs == {f"data/{p.name}" for p in (tmp_path / "docs" / "data").iterdir()}
    assert not (tmp_path / "docs" / "research-log-9.html").exists()
    # the reader of these elements is defined before the panels that call it
    assert index.index("window.pageData=") < index.index("data-src=")
