"""The table opens on the frontier, and a second frontier is over exact distances alone (issue #17480).

A reader finds the frontier without knowing the ``record`` search term. What
must hold is that nothing gets harder to find: a dominated code still turns up
in a search, a link made before keeps its rows, and the choice of view is in
the URL. The board script runs under node, in the small browser of
test_lazy_board.
"""

import copy
import json
import re

import pytest
import site_board
import site_render
import site_rules
from test_lazy_board import (  # noqa: F401
    _board,
    _clean_data_files,
    _open_board,
    _published,
    _records,
    css_entry,
    stabilizer_entry,
)

SIZE = 5 * site_board.BOARD_PAGE_ROWS
STATE = """
const state=()=>({label:ids.boardcount.textContent,url:location.href.split('board/')[1],
 front:ids.viewfront.pressed,all:ids.viewall.pressed,counts:[ids.viewfrontn,ids.viewalln].map(e=>e.textContent),
 codes:ids.mainboard.tBodies[0].rows.map(r=>r.dataset.code)});
const act=async(id,ev,v)=>{if(v!==undefined)ids[id].value=v;ids[id].fire(ev);await settle();return state();};
await settle();
"""


def _codes(entries, keep):
    """Return the slugs of the entries ``keep`` accepts, given (index, entry), in table order."""
    kept = [e for i, e in enumerate(entries) if keep(i, e)]
    return [e["slug"] for e in sorted(kept, key=lambda e: (-e["eff"], -e["k"], -e["d"], e["n"]))]


def _open(tmp_path, monkeypatch, entries, steps, search=""):
    """Open the board at ``search`` and take ``steps``; the page remembers its URL and which button is pressed."""
    import test_lazy_board as lazy

    page = f"""
    const HREF='http://board/'+{json.dumps(search)};
    globalThis.location={{href:HREF,search:new URL(HREF).search}};
    globalThis.history={{replaceState:(a,b,u)=>{{location.href=''+u;}}}};
    El.prototype.setAttribute=function(k,v){{if(k==='aria-pressed')this.pressed=v;}};
    El.prototype.scrollIntoView=()=>{{}};
    """
    monkeypatch.setattr(lazy, "BROWSER_JS", lazy.BROWSER_JS + page)
    return _open_board(tmp_path, entries, _published(entries), STATE + steps)


def test_exact_records_ignore_upper_bounds(css_entry):  # noqa: F811
    def entry(slug, d, tier, n=100, code_type="CSS"):
        e = copy.deepcopy(css_entry)
        e.update(slug=slug, n=n, k=4, d=d, tier=tier, code_type=code_type)
        return e

    entries = [
        entry("claimed", 12, "ub"),
        entry("certified", 10, "exact"),  # beaten only by a claim
        entry("beaten", 8, "exact"),  # beaten by an exact distance
        entry("best", 20, "exact", n=200),
        entry("other-board", 6, "exact", code_type="stabilizer"),
    ]
    slugs = lambda idx: {entries[i]["slug"] for i in idx}  # noqa: E731
    assert slugs(site_rules.compute_records(entries)) == {"claimed", "best", "other-board"}
    assert slugs(site_rules.exact_records(entries)) == {"certified", "best", "other-board"}
    assert site_rules.exact_records(entries[:1]) == set() == site_rules.exact_records([])

    # both are on the page: the heading counts, the flag, the chip and what exact means
    entries.pop()
    records = site_rules.compute_records(entries)
    controls = site_board.board_controls(entries, records)
    assert "4 total, 2 records on the frontier, 2 on the exact frontier" in controls
    rows = re.findall(r"<tr class=.*?</tr>", site_board.board_table(entries, records), re.S)
    flagged = {re.search(r'data-code="([^"]+)"', r).group(1) for r in rows if 'data-erec="1"' in r}
    chipped = {re.search(r'data-code="([^"]+)"', r).group(1) for r in rows if "<span class=exactrec" in r}
    assert flagged == chipped == {"certified", "best"}
    assert "solver-level" in site_board.board_legend()
    # the tier takes a solver's word, so neither the chip nor the heading says "proven"
    assert all(">exact record</span>" in r for r in rows if "<span class=exactrec" in r)
    assert not re.search(r"proven[ -](record|frontier)", "".join([controls, *rows, site_board.board_legend()]))


@pytest.mark.parametrize("which", ["css_entry", "stabilizer_entry"])
def test_the_table_opens_on_the_frontier_and_switches(which, request, tmp_path, monkeypatch):
    entries = _board(request.getfixturevalue(which), SIZE)
    records = _records(entries)
    light = _codes(entries, lambda i, e: e["w"] <= 8)
    front = _codes(entries, lambda i, e: e["w"] <= 8 and i in records)
    if which == "stabilizer_entry":  # the script reads one data element, whichever board it is on
        assert "data/stabilizer-boardrows.json" in site_board.board_table(entries, records, page="stabilizer")
        site_render.page_data_files.clear()
    steps = """
    out.open=state();out.asked=fetched.length;
    out.all=await act('viewall','click');out.back=await act('viewfront','click');
    out.heavy=await act('whi','input','10');
    """
    got = _open(tmp_path, monkeypatch, entries, steps)
    page = site_board.BOARD_PAGE_ROWS
    assert got["open"]["codes"] == front[:page] and got["asked"] == 0  # nothing to fetch for the first view
    assert got["open"]["label"] == f"{len(front)} of {SIZE} codes"
    assert got["all"]["codes"] == light[:page] and got["all"]["label"] == f"{len(light)} of {SIZE} codes"
    assert (got["all"]["front"], got["all"]["all"], got["all"]["url"]) == (False, True, "?view=all")
    # the served first page and the script's own redraw of the same view agree
    assert got["back"]["codes"] == got["open"]["codes"] and got["back"]["label"] == got["open"]["label"]
    assert (got["back"]["front"], got["back"]["all"], got["back"]["url"]) == (True, False, "")
    assert got["back"]["counts"] == [len(front), len(light)]
    assert got["heavy"]["counts"] == [len(records), SIZE]


def test_a_search_for_a_code_or_an_author_covers_all_codes(css_entry, tmp_path, monkeypatch):  # noqa: F811
    entries = _board(css_entry, SIZE)
    # entry 0 is dominated, and light enough for the loaded weight range
    entries[0]["authors"] = "@only-here"
    records = _records(entries)
    assert 0 not in records and entries[0]["w"] == 4
    slug = entries[0]["slug"] = "900-1-7-cyclic"
    steps = f"""
    out.slug=await act('boardsearch','input','{slug}');
    out.author=await act('boardsearch','input','@only-here');
    out.name=await act('boardsearch','input','[[72,6,6]] w<=4');
    out.word=await act('boardsearch','input','cyclic');
    out.narrowed=await act('boardsearch','input','w<=4 upper-bound');
    out.typing=await act('boardsearch','input','w<=');
    out.cleared=await act('boardsearch','input','');
    out.chosen=(await act('boardsearch','input','{slug}'),await act('viewfront','click'));
    out.next=await act('boardsearch','input','@only-here');
    out.sticky=(await act('viewall','click'),await act('boardsearch','input','w<=4'));
    """
    got = _open(tmp_path, monkeypatch, entries, steps)
    for found in ("slug", "author", "next"):
        assert got[found]["codes"] == [slug] and got[found]["all"] is True, found
        assert got[found]["counts"] == [0, 1]
    w4 = _codes(entries, lambda i, e: e["w"] == 4)
    w4_front = _codes(entries, lambda i, e: e["w"] == 4 and i in records)
    assert got["name"]["codes"] == w4 != w4_front
    assert got["word"]["codes"] == []  # a word in a slug is not a hit for a family
    # a comparison or a filter word narrows the view the reader is on
    assert got["narrowed"]["codes"] == w4_front and got["narrowed"]["front"] is True
    assert got["typing"]["front"] is True and got["cleared"]["front"] is True
    # the reader can still ask for the frontier of one search; the next search starts afresh
    assert got["chosen"]["codes"] == [] and got["chosen"]["url"] == f"?q={slug}&view=frontier"
    # all codes, once chosen, stays
    assert got["sticky"]["codes"] == w4 and got["sticky"]["all"] is True


def test_a_search_for_a_heavy_code_opens_the_weight_slider(css_entry, tmp_path, monkeypatch):  # noqa: F811
    entries = _board(css_entry, SIZE)
    heavy = entries[6]
    assert heavy["w"] == 10 and 6 not in _records(entries)
    heavy["slug"] = "901-1-7"
    steps = """
    const w=async(...a)=>{const s=await act(...a);s.w=+ids.whi.value;return s;};
    out.found=await w('boardsearch','input','901-1-7');
    out.after=await w('boardsearch','input','');
    out.record=await w('boardsearch','input','exact-record');
    await w('whi','input','9');
    out.moved=await w('boardsearch','input','901-1-7');
    """
    got = _open(tmp_path, monkeypatch, entries, steps)
    assert got["found"]["codes"] == ["901-1-7"] and got["found"]["w"] == 10
    assert got["after"]["w"] == 8 and got["after"]["front"] is True
    assert got["record"]["w"] == 8
    # a range the reader set is theirs
    assert got["moved"]["codes"] == [] and got["moved"]["w"] == 9


def test_links_keep_their_rows_and_the_view_round_trips(css_entry, tmp_path, monkeypatch):  # noqa: F811
    entries = _board(css_entry, SIZE)
    for i, e in enumerate(entries):
        # all exact and of one shape but for w, so the lightest are the exact frontier; a third are not records
        e["tier"] = "exact" if i % 2 else "ub"
    records, exact = _records(entries), site_rules.exact_records(entries)
    assert exact - records and records - exact
    everything = lambda i, e: True  # noqa: E731
    light = lambda i, e: e["w"] <= 8  # noqa: E731
    front = lambda i, e: i in records  # noqa: E731
    cases = {
        "": (lambda i, e: light(i, e) and front(i, e), True),
        "?view=all": (light, False),
        # links from before there was a view: every code that matches, at every weight
        "?q=record": (front, False),
        "?q=w%3E%3D4": (everything, False),
        "?q=exact": (lambda i, e: e["tier"] == "exact", False),
        "?q=w%3E%3D4&view=frontier": (front, True),
        "?q=w%3E%3D4&view=all": (everything, False),
        # a set of its own, not the part of it that is on the other frontier
        "?q=exact-record": (lambda i, e: i in exact, False),
    }
    for search, (keep, on_front) in cases.items():
        with monkeypatch.context() as m:
            got = _open(tmp_path, m, entries, "out.at=state();", search)["at"]
        want = _codes(entries, keep)
        assert got["label"] == f"{len(want)} {'' if len(want) == SIZE else f'of {SIZE} '}codes", search
        assert got["codes"] == want[: site_board.BOARD_PAGE_ROWS], search
        if search:  # the page as it opens has its buttons from the markup
            assert (got["front"], got["all"]) == (on_front, not on_front), search
        assert got["url"] == search
    # typing the term gives the same set as the link to it
    typed = "out.at=(await act('whi','input','10'),await act('boardsearch','input','exact-record'));"
    got = _open(tmp_path, monkeypatch, entries, typed)["at"]
    assert got["codes"] == _codes(entries, lambda i, e: i in exact)[: site_board.BOARD_PAGE_ROWS]


@pytest.mark.parametrize("start", ["", "?asof=2026-02-01"])
def test_a_new_search_drops_the_old_one_from_the_url(start, css_entry, tmp_path, monkeypatch):  # noqa: F811
    import test_lazy_board as lazy

    entries = _board(css_entry, SIZE)
    entries[0]["slug"], entries[1]["authors"] = "900-1-7", "@only-here"
    parts = """ids.asof={value:''};ids.asof.addEventListener=()=>{};
    const pick=(k,v)=>{const e=new El({dataset:{[k]:v}});e.getAttribute=()=>v;return e;};
    const tab=pick('q','2d-local'),cell=pick('cell','none');
    document.querySelectorAll=s=>s==='.ttab'?[tab]:s==='[data-cell]'?[cell]:[];
    """
    monkeypatch.setattr(lazy, "BROWSER_JS", lazy.BROWSER_JS + parts)
    steps = """
    const old=async()=>{await act('boardsearch','input','900-1-7');return (await act('viewfront','click')).url;};
    const click=async e=>{e.fire('click');await settle();return state().url;};
    out.old=await old();out.typed=await act('boardsearch','input','@only-here');
    await act('viewall','click');out.all=location.href.split('board/')[1];
    out.typedall=await act('boardsearch','input','w<=4');
    await old();out.tab=await click(tab);await old();out.cell=await click(cell);
    """
    got = _open(tmp_path, monkeypatch, entries, steps, start)
    more = f"{start}&" if start else "?"
    assert got["old"] == f"{more}q=900-1-7&view=frontier"
    assert got["typed"]["url"] == start  # a reload opens the board, not the search before
    assert start or got["typed"]["codes"] == [entries[1]["slug"]]
    assert got["all"] == f"{more}q=%40only-here&view=all"
    # the page stays on all codes; the link says nothing about a search it does not hold
    assert got["typedall"]["url"] == start and got["typedall"]["all"] is True
    assert got["tab"] == got["cell"] == start


def test_a_past_date_shows_the_frontier_of_that_date(css_entry, tmp_path, monkeypatch):  # noqa: F811
    entries = _board(css_entry, SIZE)
    early = [i for i, e in enumerate(entries) if e["date"] <= "2026-02-01"]
    best = {early[j] for j in site_rules.compute_records([entries[i] for i in early])}
    assert best and best != set(early) & _records(entries)
    with_date = "ids.asof={value:'2026-02-01'};ids.asof.addEventListener=()=>{};"
    import test_lazy_board as lazy

    monkeypatch.setattr(lazy, "BROWSER_JS", lazy.BROWSER_JS + with_date)
    got = _open(tmp_path, monkeypatch, entries, "out.at=state();")["at"]
    assert got["codes"] == _codes(entries, lambda i, e: i in best)
    assert got["label"].endswith("(as of 2026-02-01)")
