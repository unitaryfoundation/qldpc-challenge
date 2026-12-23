"""The parts of the page shell every page shares: skip link, preview image, fonts (issues #14059, #14060).

Also the error-rate chart, which a malformed tag once hid.
"""

import hashlib
import http.client
import importlib.util
import json
import pathlib
import re
import struct
import zlib

import pytest
import site_detail
import site_fonts
import site_og_image
import site_render

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def docs(tmp_path_factory):
    root = tmp_path_factory.mktemp("shell")
    spec = importlib.util.spec_from_file_location("site_build_shell", ROOT / "site" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    (root / "codes").mkdir()
    for slug in ("72-6-6", "5-1-3"):
        doc = json.loads((ROOT / "verify" / "fixtures" / f"{slug}.json").read_text(encoding="utf-8"))
        (root / "codes" / f"{slug}.json").write_text(json.dumps(doc), encoding="utf-8")
    build.ROOT = str(root)
    build.DOCS = str(root / "docs")
    build.CERTS = str(root / "certs")
    build.build()
    return root / "docs"


def _pages(docs):
    pages = {p.relative_to(docs).as_posix(): p.read_text(encoding="utf-8") for p in docs.rglob("*.html")}
    assert {"index.html", "stabilizer.html", "404.html", "codes/72-6-6.html", "codes/5-1-3.html"} <= set(pages)
    return pages


def test_every_page_starts_with_a_skip_link_to_its_main_part(docs):
    for name, text in _pages(docs).items():
        first = re.search(r"<a [^>]*>[^<]*</a>", text[text.index("<body>") :]).group(0)
        assert first == site_render.SKIP_LINK, name
        assert text.count("<main ") == text.count("</main>") == len(re.findall(r"\bid=main\b", text)) == 1, name


def test_every_page_with_share_tags_names_the_preview_image(docs):
    png = (docs / site_og_image.NAME).read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", png[16:24]) == (site_og_image.WIDTH, site_og_image.HEIGHT)
    size = struct.unpack(">I", png[33:37])[0]
    assert png[37:41] == b"IDAT"
    assert len(zlib.decompress(png[41 : 41 + size])) == site_og_image.HEIGHT * (1 + 3 * site_og_image.WIDTH)

    url = f"{site_render.SITE_URL}/{site_og_image.NAME}?v={hashlib.sha256(png).hexdigest()[:12]}"
    for name, text in _pages(docs).items():
        if name == "404.html":  # the error page has no address of its own to share
            continue
        assert f'<meta property=og:image content="{url}">' in text, name
        assert f'<meta name=twitter:image content="{url}">' in text, name
        assert "<meta name=twitter:card content=summary_large_image>" in text, name


def test_no_page_asks_another_server_for_fonts_and_a_plain_build_needs_no_network(docs):
    assert "@font-face" not in (docs / "style.css").read_text(encoding="utf-8")
    assert not (docs / "fonts").exists()
    for name, text in _pages(docs).items():
        assert not re.search("googleapis|gstatic|preconnect", text), name


def test_the_deploy_serves_the_pinned_fonts(tmp_path, monkeypatch):
    workflow = (ROOT / ".github" / "workflows" / "site.yml").read_text(encoding="utf-8")
    assert "python site/build.py --fonts" in workflow
    files = {font[4]: f"font {font[0]}".encode() for font in site_fonts.FONTS}
    monkeypatch.setattr(
        site_fonts, "FONTS", tuple((*f[:5], hashlib.sha256(files[f[4]]).hexdigest()) for f in site_fonts.FONTS)
    )
    site_fonts.write_fonts(tmp_path, lambda url: files[url.removeprefix("https://fonts.gstatic.com/s/")])
    css = site_fonts.font_css()
    urls = re.findall(r"url\(([^)]+)\)", css)
    assert len(urls) == len(files)
    assert all((tmp_path / url).is_file() for url in urls)
    licence = (tmp_path / "fonts" / "OFL.txt").read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in licence
    for family in ("Manrope", "Space Grotesk", "Space Mono"):
        assert f"font-family:'{family}'" in css
        assert re.search(rf"^Copyright \d{{4}} The {family} Project Authors", licence, re.M), family
    with pytest.raises(SystemExit, match="does not match"):
        site_fonts.write_fonts(tmp_path, lambda url: b"something else")


@pytest.mark.parametrize("error", [OSError("reset"), http.client.IncompleteRead(b"half")])
def test_a_font_download_is_retried_when_it_fails_or_is_cut_short(monkeypatch, error):
    tries = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            tries.append(1)
            if len(tries) < 3:
                raise error
            return b"font"

    monkeypatch.setattr(site_fonts.urllib.request, "urlopen", lambda *a, **k: Response())
    monkeypatch.setattr(site_fonts.time, "sleep", lambda s: None)
    assert site_fonts._download("https://example.org/font") == b"font"
    assert len(tries) == 3


def test_no_unquoted_attribute_swallows_the_slash_that_closes_its_tag(docs):
    """In ``<line class=grid/>`` the slash joins the value, the tag stays open and hides all that follows it."""
    swallowed = re.compile(r"<[a-z][^<>]*=[^\s\"'<>]+/>")
    assert swallowed.search("<line class=grid/>")
    point = {"p": 0.01, "ler_per_round": 0.05, "status": "gate"}
    points = {"X": [point, {**point, "p": 0.002, "ler_per_round": 0.0003}], "Z": [point]}
    chart = site_detail.ler_curve_svg(points)
    assert chart.count("class=grid />") >= 2
    for name, text in {**_pages(docs), "chart": chart}.items():
        assert not swallowed.search(text), (name, swallowed.search(text).group(0))
