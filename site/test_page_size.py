"""What every code page repeats is served once, not once per code (issue #16877).

The icons are symbols of docs/icons.svg and the constant hover texts are in
docs/detail.js; a page names both. A name that resolves to nothing would show
as a missing icon or a missing hover text and fail nowhere else, so the names
are checked against the files here.
"""

import copy
import importlib.util
import json
import pathlib
import re
import xml.etree.ElementTree as ET

import pytest
import site_assets
import site_detail

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _fixture(slug):
    return json.loads((ROOT / "verify" / "fixtures" / f"{slug}.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def docs(tmp_path_factory):
    root = tmp_path_factory.mktemp("size")
    spec = importlib.util.spec_from_file_location("site_build_size", ROOT / "site" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    (root / "codes").mkdir()
    claude = copy.deepcopy(_fixture("72-6-6"))
    claude["provenance"]["model"] = "Claude Model 5.1"
    for slug, doc in {"72-6-6": claude, "5-1-3": _fixture("5-1-3")}.items():
        (root / "codes" / f"{slug}.json").write_text(json.dumps(doc), encoding="utf-8")
    build.ROOT = str(root)
    build.DOCS = str(root / "docs")
    build.CERTS = str(root / "certs")
    build.build()
    return root / "docs"


def _pages(docs):
    pages = {p.stem: p.read_text(encoding="utf-8") for p in (docs / "codes").glob("*.html")}
    assert set(pages) == {"72-6-6", "5-1-3"}
    return pages


def test_every_icon_a_code_page_uses_is_in_the_shared_file(docs):
    sheet = ET.fromstring((docs / "icons.svg").read_text(encoding="utf-8"))
    svg = "{http://www.w3.org/2000/svg}"
    symbols = {s.get("id"): s for s in sheet.iter(f"{svg}symbol")}
    assert all(s.get("viewBox") and s.find(f"{svg}path") is not None for s in symbols.values())
    pages = _pages(docs)
    for slug, page in pages.items():
        used = re.findall(r'<use href="([^"#]*)#([\w-]+)"', page)
        assert {path for path, _ in used} == {"../icons.svg"}, slug
        names = {name for _, name in used}
        assert {"link", "x", "bluesky", "linkedin"} <= names <= set(symbols), slug
        # no icon is drawn inline as well, and the board's inline marks stay off the page
        assert "<path" not in page and "<symbol" not in page, slug
    assert "icons.svg#claude" in pages["72-6-6"]
    assert "<symbol" in (docs / "index.html").read_text(encoding="utf-8")


def test_every_hover_text_a_code_page_names_is_in_the_script(docs):
    script = (docs / "detail.js").read_text(encoding="utf-8")
    tips, _ = json.JSONDecoder().raw_decode(script[script.index("var TIPS=") + len("var TIPS=") :])
    assert tips == site_detail.TIPS
    assert "__TIPS__" not in script
    for slug, page in _pages(docs).items():
        named = re.findall(r"data-t=([\w-]+)", page)
        assert {"n", "k", "d", "eff", "rows", "columns", "json"} <= set(named) <= set(tips), slug
        # and none of them is written out in the page as well
        assert not [key for key, text in tips.items() if f'title="{site_detail.html.escape(text)}"' in page], slug


def test_a_hover_text_that_is_not_shared_stays_in_the_page():
    assert site_detail.tip_attr(site_detail.LDIAM_TIP) == " data-t=ldiam"
    assert site_detail.tip_attr('5 "swaps" <b>') == ' title="5 &quot;swaps&quot; &lt;b&gt;"'
    assert len(set(site_detail.TIPS.values())) == len(site_detail.TIPS)
    assert "__TIPS__" in site_assets.DETAIL_JS
