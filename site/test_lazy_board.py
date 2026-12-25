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
import test_site_width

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


def _records(entries):
    """Two entries in three: the frontier of a ``_board``, for tests that only need there to be one."""
    return {i for i in range(len(entries)) if i % 3}


@pytest.fixture(autouse=True)
def _clean_data_files():
    site_render.page_data_files.clear()
    yield
    site_render.page_data_files.clear()


def _data(name):
    return json.loads(site_render.page_data_files[f"data/{name}.json"])["data"]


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
    # and the file repeats it, so a page can tell that it got another build's
    assert json.loads(site_render.page_data_files["data/index-blob.json"])["v"] == src.split("=")[1]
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
    entries = _board(request.getfixturevalue(which), 5 * site_board.BOARD_PAGE_ROWS)
    page = "index" if which == "css_entry" else "stabilizer"
    records = _records(entries)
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
    light = [r for r in rows if int(r[0]["w"]) <= site_board.BOARD_DEFAULT_W]
    view = [r for r in light if r[0]["record"] == "1"]
    assert len(served) == site_board.BOARD_PAGE_ROWS < len(view) < len(light) < len(rows)
    assert [list(r) for r in served] == view[: len(served)]
    assert f"data-shown={len(view)} data-total={len(rows)}" in table
    controls = site_board.board_controls(entries, records)
    assert f'value={site_board.board_weights(entries)[2]} step=1 aria-label="maximum check weight"' in controls
    assert f"frontier <b id=viewfrontn>{len(view)}</b>" in controls
    assert f"all codes <b id=viewalln>{len(light)}</b>" in controls

    # a reader without the script is told what is missing and where it is
    assert f"the first {len(served)} of the {len(view)} frontier codes of check weight at most" in table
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
    short, long = _board(css_entry, 400), _board(css_entry, 4000)
    short, long = (site_board.board_table(entries, _records(entries)) for entries in (short, long))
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


# ---------------------------------------------------------------------------
# a page that is still open when the site is deployed again
# ---------------------------------------------------------------------------

# The least of a browser that the page's scripts need: elements with data
# attributes, rows and listeners, and a fetch answered by the site as it is now.
BROWSER_JS = """
const job=JSON.parse(require('fs').readFileSync(process.argv[2],'utf8')),fetched=[],ids={};
class El{
 constructor(o){Object.assign(this,{dataset:{},rows:[],on:{},kids:{},style:{},value:'',textContent:'',innerHTML:'',
   scrollTop:0,scrollHeight:900,clientHeight:500},o);
  this.defaultValue=this.value;const c=new Set();
  this.classList={add:x=>c.add(x),remove:x=>c.delete(x),contains:x=>c.has(x),
   toggle:(x,v=!c.has(x))=>{v?c.add(x):c.delete(x);}};}
 addEventListener(e,f){(this.on[e]=this.on[e]||[]).push(f);}
 fire(e){(this.on[e]||[]).forEach(f=>f({target:this}));}
 appendChild(x){const n=x.fragment?x.rows:[x];this.rows=this.rows.filter(r=>!n.includes(r)).concat(n);}
 replaceChildren(){this.rows=[];}
 querySelector(s){return this.kids[s]||null;}
 querySelectorAll(){return [];}
 closest(){return ids.box;}
 getBoundingClientRect(){return {top:0,bottom:0,height:0};}
 setAttribute(){} removeAttribute(){}}
const put=(id,o)=>ids[id]=new El(o);
const settle=()=>new Promise(r=>setTimeout(r,20));
const page={window:globalThis,location:{search:'',href:'http://board/'},innerHeight:900,
 sessionStorage:{getItem:()=>null},matchMedia:()=>({matches:false}),addEventListener(){},
 document:{addEventListener(){},querySelectorAll:()=>[],getElementById:id=>ids[id]||null,
  createElement:()=>new El(),createDocumentFragment:()=>new El({fragment:true})},
 fetch:async src=>{fetched.push(src);const text=job.site[src.split('?')[0]];
  if(job.down)return {ok:false,status:503};
  return text===undefined?{ok:false,status:404}:{ok:true,status:200,json:async()=>JSON.parse(text)};}};
for(const [k,value] of Object.entries(page))Object.defineProperty(globalThis,k,{value,configurable:true,writable:true});
console.error=()=>{};
for(const [id,o] of Object.entries(job.elements))put(id,o);
"""


def _browse(tmp_path, script, steps, **job):
    """Run a page's script, then ``steps`` as a reader; return what ``steps`` puts in ``out``."""
    program = tmp_path / "page.js"
    payload = tmp_path / "page.json"
    reader = site_render.PAGE_DATA_JS.removeprefix("<script>").removesuffix("</script>")
    end = "process.stdout.write(JSON.stringify(out));"
    program.write_text(
        f"{BROWSER_JS}\n{reader}\n(async()=>{{const out={{}};\n{script}\n{steps}\n{end}}})();", encoding="utf-8"
    )
    payload.write_text(json.dumps({"site": {}, "elements": {}, **job}), encoding="utf-8")
    # a script that never lets go of the page fails here
    out = subprocess.run([_node(), str(program), str(payload)], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(out.stdout)


def _src(markup, element):
    return {"dataset": {"src": re.search(rf'id="{element}"[^>]* data-src="([^"]+)"', markup).group(1)}}


def test_page_data_is_refused_when_it_is_another_builds(tmp_path, monkeypatch):
    monkeypatch.setattr(site_render, "PAGE_DATA_INLINE_MAX", 0)
    page = site_render.page_data_script("blob", ["old"], "index")
    old = dict(site_render.page_data_files)
    site_render.page_data_script("blob", ["new"], "index")
    new = dict(site_render.page_data_files)
    steps = """
    const say=p=>p.then(v=>v,e=>pageDataError(e,'it'));
    out.data=await say(pageData('blob'));out.file=await say(pageFile('blob'));
    job.down=false;out.again=await say(pageData('blob'));out.fetched=fetched.length;
    """

    def read(**job):
        return _browse(tmp_path, "", steps, elements={"blob": _src(page, "blob")}, **job)

    updated = "the site was updated after this page was opened; reload the page to see it"
    assert read(site=old) == {"data": ["old"], "file": {"data": ["old"], "same": True}, "again": ["old"], "fetched": 1}
    other = read(site=new)
    assert other == {"data": updated, "file": {"data": ["new"], "same": False}, "again": updated, "fetched": 1}
    assert read(site={})["data"] == updated  # the new site has no such file
    failed = read(site=old, down=True)
    assert failed["data"] == "it did not load; try again" and failed["again"] == ["old"]


VIEW = ("viewfront", "viewall", "viewfrontn", "viewalln")


def _open_board(tmp_path, entries, site, steps, **job):
    """Open the board page of ``entries`` while the site serves ``site``, and take ``steps``."""
    table = site_board.board_table(entries, _records(entries))
    elements = {
        name: {"min": lo, "max": hi, "value": value}
        for name, lo, hi, value in re.findall(
            r"<input type=range id=(\w+) class=wfrange min=(\S+) max=(\S+)\s+value=(\S+)",
            site_board.board_controls(entries, _records(entries)),
        )
    }
    assert set(elements) == {f"{x}{end}" for x in "wdnk" for end in ("lo", "hi")}
    elements |= {name: {} for name in ("board", "box", "boardsearch", "boardcount", *VIEW)}
    elements["boardrows"] = _src(table, "boardrows")
    elements["mainboard"] = {"dataset": dict(re.findall(r" data-(page|shown|total|cols)=(\w+)", table))}
    setup = """
    const body=new El();ids.mainboard.tBodies=[body];
    body.rows=job.served.map(([dataset,innerHTML])=>new El({dataset,innerHTML}));
    const served=body.rows,see=()=>({codes:body.rows.map(r=>r.dataset.code),label:ids.boardcount.textContent,
     kept:served.every((r,i)=>r===body.rows[i]),cells:body.rows.map(r=>r.innerHTML)});
    """
    rows = [_served(r) for r in ROW.findall(table)]
    return _browse(tmp_path, setup + site_assets.JS, steps, elements=elements, served=rows, site=site, **job)


SCROLL = "ids.box.fire('scroll');await settle();out.scroll=see();"


def _published(entries):
    site_render.page_data_files.clear()
    site_board.board_table(entries, _records(entries))
    return dict(site_render.page_data_files)


def _default_view(tmp_path, entries):
    _published(entries)
    rows = _board_rows(tmp_path, _data("index-boardrows"))
    return [
        (ds["code"], cells) for ds, cells in rows if int(ds["w"]) <= site_board.BOARD_DEFAULT_W and ds["record"] == "1"
    ]


def _next_board(entries):
    """``entries`` after a deploy: a new leader, larger than any code before it, and two early rows gone."""
    leader = copy.deepcopy(entries[0])
    leader["slug"], leader["eff"], leader["n"], leader["w"] = "brand-new", 1000.0, 5000, 4
    gone = {e["slug"] for e in sorted(entries, key=lambda e: -e["eff"])[3:5]}
    kept = [e for e in entries if e["slug"] not in gone]
    return [kept[0], leader, *kept[1:]]  # second, where _records counts it as one


def test_scrolling_adds_to_the_served_rows(css_entry, tmp_path):
    entries = _board(css_entry, 5 * site_board.BOARD_PAGE_ROWS)
    view = _default_view(tmp_path, entries)
    got = _open_board(tmp_path, entries, _published(entries), SCROLL)["scroll"]
    assert list(zip(got["codes"], got["cells"])) == view[: 2 * site_board.BOARD_PAGE_ROWS]
    assert got["kept"] and got["label"] == f"{len(view)} of {len(entries)} codes"


def test_a_board_open_across_a_deploy_shows_the_new_board_alone(css_entry, tmp_path):
    entries = _board(css_entry, 5 * site_board.BOARD_PAGE_ROWS)
    after = _next_board(entries)
    view = _default_view(tmp_path, after)
    assert view[0][0] == "brand-new" and len(after) == len(entries) - 1
    search = "ids.boardsearch.value='n>4000';ids.boardsearch.fire('input');await settle();out.search=see();"
    got = _open_board(tmp_path, entries, _published(after), SCROLL + search)
    # no row of the old page is left among the new ones, so none repeats or is missing
    assert list(zip(got["scroll"]["codes"], got["scroll"]["cells"])) == view[: 2 * site_board.BOARD_PAGE_ROWS]
    assert got["scroll"]["label"] == f"{len(view)} of {len(after)} codes"
    # the page's n slider ends below the new code, and at its end it sets no limit
    assert got["search"]["codes"] == ["brand-new"]


def test_a_board_whose_columns_changed_asks_for_a_reload(css_entry, tmp_path):
    entries = _board(css_entry, 5 * site_board.BOARD_PAGE_ROWS)
    after = copy.deepcopy(_next_board(entries))
    for e in after:
        e["asym"] = None  # the X/Z column goes
    site = _published(after)
    got = _open_board(tmp_path, entries, site, SCROLL)["scroll"]
    assert got["kept"] and len(got["codes"]) == site_board.BOARD_PAGE_ROWS
    assert got["label"] == "the site was updated after this page was opened; reload the page to see the full table"


def test_a_table_that_did_not_load_is_asked_for_again(css_entry, tmp_path):
    entries = _board(css_entry, 5 * site_board.BOARD_PAGE_ROWS)
    steps = SCROLL + "out.first=out.scroll;job.down=false;" + SCROLL
    got = _open_board(tmp_path, entries, _published(entries), steps, down=True)
    assert got["first"]["kept"] and got["first"]["label"] == "the full table did not load; try again"
    assert len(got["scroll"]["codes"]) == 2 * site_board.BOARD_PAGE_ROWS


def _contributed(entry, count, users):
    entries = _board(entry, count)
    for i, e in enumerate(entries):
        e["origin"], e["authors_list"] = "submission", [f"@user{i % users}"]
    return entries


def _open_ranking(tmp_path, panel, site, **job):
    """Open the contributors panel, move its weight slider to 6 and back, and report both rankings."""
    [data] = re.findall(r'<script id="lbwdata" type="application/json">(.*?)</script>', panel)
    setup = """
    const parts=['.lbrank','.lbmcodes','.lbmfront','.lbmexact','.lbmeff','.lbmgeo'];
    const list=new El();list.rows=job.handles.map(h=>new El({dataset:{h},
     kids:Object.fromEntries(parts.map(p=>[p,new El({kids:{b:new El()}})]))}));
    const all=list.rows;list.querySelectorAll=()=>all;ids.leaderboard.kids['.lblist']=list;
    const see=()=>({dim:ids.leaderboard.classList.contains('lbwait'),
     note:ids.lbsub.textContent,cap:ids.lbwval.textContent,
     codes:Object.fromEntries(list.rows.filter(r=>r.style.display!=='none')
      .map(r=>[r.dataset.h,r.kids['.lbmcodes'].kids.b.innerHTML]))});
    const slide=async v=>{ids.lbwrange.value=v;ids.lbwrange.fire('input');await settle();return see();};
    """
    script = re.findall(r"<script>(.*?)</script>", panel, re.S)[-1]
    steps = f"out.moved=await slide('6');out.back=await slide('{site_board.LB_DEFAULT_W}');out.fetched=fetched.length;"
    elements = {name: {} for name in ("leaderboard", "lbheroes", "lbsub", "lbwfill", "lbwval")}
    elements |= {"lbwdata": {"textContent": data}, "lbwrest": _src(panel, "lbwrest")}
    elements["lbwrange"] = {"value": str(site_board.LB_DEFAULT_W)}
    handles = sorted(set(re.findall(r'data-h="([^"]+)"', panel)))
    return _browse(tmp_path, setup + script, steps, elements=elements, handles=handles, site=site, **job)


@pytest.mark.parametrize("deploy", ["none", "fewer rankings", "other rankings", "no file", "down"])
def test_ranking_slider_never_shows_another_builds_ranking(css_entry, tmp_path, monkeypatch, deploy):
    monkeypatch.setattr(site_render, "PAGE_DATA_INLINE_MAX", 0)
    entries = _contributed(css_entry, 30, 4)
    panel = site_board.contributors_panel(entries)
    site = dict(site_render.page_data_files)
    if deploy == "no file":
        site = {}
    elif deploy in ("fewer rankings", "other rankings"):
        site_render.page_data_files.clear()
        # Weights 4 to 10 give the page seven rankings, and "2" is the one at 6.
        # A board of one code has no "2"; the longer one has another ranking there.
        after = _contributed(css_entry, 60, 4) if deploy == "other rankings" else entries[:1]
        site_board.contributors_panel(after)
        site = dict(site_render.page_data_files)
        assert ("2" in _data("index-lbwrest")) == (deploy == "other rankings")
    got = _open_ranking(tmp_path, panel, site, down=deploy == "down")

    def codes_up_to(cap):
        own = {}
        for e in entries:
            if e["w"] <= cap:
                own[e["authors_list"][0]] = own.get(e["authors_list"][0], 0) + 1
        return own

    assert got["moved"]["cap"] == 6 and got["fetched"] == 1
    if deploy == "none":
        assert got["moved"] == {"dim": False, "note": "", "cap": 6, "codes": codes_up_to(6)}
    else:
        reason = (
            "this ranking did not load; try again"
            if deploy == "down"
            else "the site was updated after this page was opened; reload the page to see this ranking"
        )
        assert got["moved"]["note"] == reason and got["moved"]["dim"]
        # the cards beside the slider are dimmed one by one: #lbheroes has no box of its own
        assert re.search(r"\.lbwait \.lblist,\.lbwait \.lbscore\{opacity", site_assets.CSS)
    # the ranking the page came with is always there to go back to
    assert not got["back"]["dim"] and got["back"]["codes"] == codes_up_to(site_board.LB_DEFAULT_W)


def test_only_self_contained_data_is_read_from_another_build(css_entry, monkeypatch):
    """The table redraws whole and a card is one record; everything else must refuse."""
    monkeypatch.setattr(site_render, "PAGE_DATA_INLINE_MAX", 0)
    entries = _contributed(css_entry, 30, 4)
    page = site_assets.JS + site_charts.record_chart(entries) + site_board.contributors_panel(entries)
    assert set(re.findall(r"pageFile\(['\"](\w+)", page)) == {"boardrows", "cmdata"}
    assert {"rcdata", "lbwrest"} <= set(re.findall(r"pageData\(['\"](\w+)", page))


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


# ---------------------------------------------------------------------------
# a phone, where the cards scroll with the page
# ---------------------------------------------------------------------------

# On a phone-sized page: show all cards, scroll past the last one while the data
# file is held back, then let it arrive and see how far the page moved by itself.
# It waits for what has to happen, never for a time: this Chrome runs timers ahead
# of the drawing of frames, but not while a request is open, so each turn of a wait
# is a request.
SCROLL_PAST = """<!doctype html><pre id=out></pre><script>
const until=async ok=>{for(let i=0;i<20000&&!ok();i++)await fetch('/stats.json',{cache:'no-store'});};
(async()=>{const seen={};
for(const [page,place,css] of [['index','list',''],['index','foot',''],
  ['stabilizer','list',''],['stabilizer','foot',''],['index','unfixed','*{overflow-anchor:auto!important}']]){
 const f=document.createElement('iframe');f.style='width:375px;height:800px;border:0';f.src='/'+page+'.html';
 await new Promise(done=>{f.onload=done;document.body.append(f);});
 const w=f.contentWindow,d=f.contentDocument,get=w.fetch.bind(w);let arrive,asked=false;
 const frames=async()=>{let n=0;const next=()=>{n++;w.requestAnimationFrame(next);};next();await until(()=>n>10);};
 d.head.append(Object.assign(d.createElement('style'),{textContent:css}));
 const held=new Promise(r=>{arrive=r;});w.fetch=async(...a)=>{asked=true;await held;return get(...a);};
 const table=d.getElementById('mainboard'),cards=()=>table.tBodies[0].rows.length;
 d.getElementById('showall').click();
 const end=table.getBoundingClientRect().bottom+w.scrollY;
 w.scrollTo(0,place==='foot'?d.documentElement.scrollHeight:end+10);
 await until(()=>asked);await frames();
 const from=w.scrollY,had=cards();arrive();await until(()=>cards()>had);await frames();
 seen[page+' '+place]={past:from>end,had,cards:cards(),moved:Math.round(w.scrollY-from)};f.remove();}
document.getElementById('out').textContent='RESULT'+JSON.stringify(seen)+'END';})();
</script>"""


def test_cards_that_load_late_do_not_carry_a_phone_reader_down(tmp_path, monkeypatch):
    """Chrome keeps the content on screen in place, and the content below the table used to be it."""
    browser = test_site_width.chrome()
    monkeypatch.setattr(site_render, "PAGE_DATA_INLINE_MAX", 0)
    monkeypatch.setattr(site_board, "BOARD_PAGE_ROWS", 20)
    build = load_site_build()
    (tmp_path / "codes").mkdir()
    for name in ("72-6-6", "5-1-3"):
        fixture = os.path.join(ROOT, "verify", "fixtures", f"{name}.json")
        for i in range(60):
            shutil.copy(fixture, tmp_path / "codes" / f"{name}-c{i}.json")
    build.ROOT, build.DOCS, build.CERTS = str(tmp_path), str(tmp_path / "docs"), str(tmp_path / "certs")
    build.build()

    seen = test_site_width.measure(browser, tmp_path / "docs", tmp_path / "profile", SCROLL_PAST)
    assert seen.pop("index unfixed")["moved"] > 1000  # the measurement can fail
    # the next 20 cards are drawn, and the page stays where the reader left it
    assert seen == {
        f"{page} {place}": {"past": True, "had": 20, "cards": 40, "moved": 0}
        for page in ("index", "stabilizer")
        for place in ("list", "foot")
    }
