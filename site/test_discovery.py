"""Search and crawler discovery files and page metadata (issue #10613)."""

import importlib.util
import json
import os
import re
import xml.etree.ElementTree as ET

import site_pages
import site_render

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_site_build():
    spec = importlib.util.spec_from_file_location("site_build_discovery", os.path.join(ROOT, "site", "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _build(tmp_path):
    build = load_site_build()
    with open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")) as f:
        doc = json.load(f)
    doc["provenance"]["date"] = "2026-05-04"
    codes = tmp_path / "codes"
    codes.mkdir()
    with open(codes / "72-6-6.json", "w") as f:
        json.dump(doc, f)
    build.ROOT = str(tmp_path)
    build.DOCS = str(tmp_path / "docs")
    build.CERTS = str(tmp_path / "certs")
    build.build()
    return build


def _read(build, *parts):
    with open(os.path.join(build.DOCS, *parts), encoding="utf-8") as f:
        return f.read()


def test_discovery_files(tmp_path):
    build = _build(tmp_path)
    site = site_render.SITE_URL

    assert f"Sitemap: {site}/sitemap.xml" in _read(build, "robots.txt")

    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    root = ET.fromstring(_read(build, "sitemap.xml"))
    urls = {u.find("s:loc", ns).text: u.find("s:lastmod", ns) for u in root.findall("s:url", ns)}
    for path, _ in site_pages.SITE_PAGES:
        assert f"{site}/{path}" in urls
        assert os.path.exists(os.path.join(build.DOCS, path or "index.html"))
    assert urls[f"{site}/codes/72-6-6.html"].text == "2026-05-04"
    assert urls[f"{site}/"].text == "2026-05-04"

    llms = _read(build, "llms.txt")
    assert llms.startswith("# QEC Challenge\n")
    for link in (f"{site}/codes/{build.INDEX_MANIFEST}", f"{site}/stats.json", "SUBMIT.md", "CITATION.cff"):
        assert link in llms


def test_page_metadata(tmp_path):
    build = _build(tmp_path)
    site = site_render.SITE_URL
    index = _read(build, "index.html")
    code = _read(build, "codes", "72-6-6.html")

    assert f'<link rel=canonical href="{site}/">' in index
    assert f'<link rel=canonical href="{site}/codes/72-6-6.html">' in code
    for page in (index, code):
        assert "<meta name=description" in page
        assert "og:title" in page and "og:url" in page and "twitter:card" in page
    # every page title is unique: the code page names its slug
    assert "(72-6-6)" in re.search(r"<title>(.*?)</title>", code).group(1)

    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', index)
    ld = json.loads(m.group(1))
    assert ld["@type"] == "Dataset"
    assert ld["license"] == "https://www.apache.org/licenses/LICENSE-2.0"
    assert ld["dateModified"] == "2026-05-04"
    served = {d["contentUrl"] for d in ld["distribution"]}
    assert served == {f"{site}/codes/{build.INDEX_MANIFEST}", f"{site}/stats.json"}
    for url in served:
        assert os.path.exists(os.path.join(build.DOCS, url[len(site) + 1 :]))


def test_both_boards_link_the_three_challenges(tmp_path):
    build = _build(tmp_path)
    for page in ("index.html", "stabilizer.html"):
        text = _read(build, page)
        block = text[text.index("<nav class=challenges") :].split("</nav>")[0]
        assert re.findall(r'href="([^"]+)"', block) == [
            "https://qecchallenge.com/",
            "https://unitaryfoundation.github.io/decoder-challenge/",
            "https://unitaryfoundation.github.io/synthesis-challenge/",
        ], page


def test_both_boards_ask_to_cite_through_citation_cff_in_their_footer(tmp_path):
    build = _build(tmp_path)
    for page in (_read(build, "index.html"), _read(build, "stabilizer.html")):
        footer = page[page.index("<footer") :]
        assert "Cite the QEC Challenge" in footer
        assert f'href="{site_render.REPO}/CITATION.cff"' in footer
        assert site_render.AUTHORS[0] in footer and site_render.AUTHORS[-1] in footer


def test_the_site_names_the_authors_citation_cff_names_in_its_order():
    with open(os.path.join(ROOT, "CITATION.cff"), encoding="utf-8") as f:
        text = f.read()
    pairs = re.findall(r'- given-names: "([^"]+)"\n\s+family-names: "([^"]+)"', text)
    assert tuple(f"{given} {family}" for given, family in pairs) == site_render.AUTHORS
    families = [family for _, family in pairs]
    assert families == sorted(families)
