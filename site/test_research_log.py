"""The research log is paged and links to the notes instead of repeating them (issue #9070)."""

import re

import site_pages


def _entry(i, **kw):
    e = {
        "slug": f"{100 + i}-2-4",
        "n": 100 + i,
        "k": 2,
        "d": 4,
        "date": f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}",
        "authors": "@someone",
        "model": "Model 1",
        "note_md": f"# Note {i}\n\nbody of note {i}.",
    }
    e.update(kw)
    return e


def _fieldnote(i, date):
    return {
        "date": date,
        "title": f"Fieldnote {i}",
        "file": f"f{i}.md",
        "author": "@someone",
        "model": "",
        "md": f"finding {i}",
    }


def _sections(page):
    return re.findall(r"<section class=blk>.*?</section>", page, re.S)


def _titles(page):
    return [re.sub(r"<[^>]+>", "", re.search(r"<h3>(.*?)</h3>", s, re.S).group(1)) for s in _sections(page)]


def test_every_item_is_on_exactly_one_page_newest_first():
    entries = [_entry(i) for i in range(120)]
    pages = site_pages.research_log_pages(entries, [_fieldnote(1, "2026-02-10")])
    log = [pages[p] for p in ("research-log.html", "research-log-2.html", "research-log-3.html")]
    assert set(pages) == {
        "research-log.html",
        "research-log-2.html",
        "research-log-3.html",
        "research-log-fieldnotes.html",
    }
    titles = [t for page in log for t in _titles(page)]
    assert [len(_sections(page)) for page in log] == [50, 50, 21]
    assert len(titles) == len(set(titles)) == 121 and "Fieldnote 1" in titles
    dates = [re.search(r"\d{4}-\d\d-\d\d", s).group(0) for page in log for s in _sections(page)]
    assert dates == sorted(dates, reverse=True)

    # each page names its place and links the ones around it, never itself
    assert "Page 2 of 3" in log[1]
    assert 'href="research-log.html">&larr; newer' in log[1] and 'href="research-log-3.html">older' in log[1]
    assert "newer" not in log[0] and "older" not in log[2]
    # canonical URLs and titles are the page's own
    assert "/research-log-2.html" in re.search(r"<link rel=canonical[^>]*>", log[1]).group(0)
    assert "<title>Research log (page 2) · QEC Challenge</title>" in log[1]


def test_a_submission_note_is_fetched_from_its_code_page():
    entries = [_entry(i) for i in range(10)]
    page = site_pages.research_log_pages(entries, [])["research-log.html"]
    sections = _sections(page)
    # the newest few are written out and open, as they always were
    for i, s in enumerate(sections[: site_pages.LOG_OPEN_ITEMS]):
        assert f"body of note {9 - i}." in s and "<details open>" in s and "data-note" not in s
    for i, s in enumerate(sections[site_pages.LOG_OPEN_ITEMS :], site_pages.LOG_OPEN_ITEMS):
        slug = f"{109 - i}-2-4"
        assert f'<details data-note="codes/{slug}.html">' in s and "body of note" not in s
        # without the script the reader still has a way to the note
        assert f'<a href="codes/{slug}.html">Read this note' in s


def test_fieldnotes_are_carried_in_full_and_have_their_own_view():
    notes = [_fieldnote(i, "2020-01-01") for i in range(60)]
    pages = site_pages.research_log_pages([_entry(i) for i in range(5)], notes)
    assert "research-log-fieldnotes-2.html" in pages
    view = pages["research-log-fieldnotes.html"] + pages["research-log-fieldnotes-2.html"]
    assert [f"<p>finding {i}</p>" in view for i in range(60)] == [True] * 60
    assert "submission note" not in view
    assert '<a href="research-log-fieldnotes.html">Fieldnotes only (60)</a>' in pages["research-log.html"]
    assert '<a href="research-log.html">All 65</a>' in pages["research-log-fieldnotes.html"]


def test_a_log_page_does_not_grow_with_the_board():
    few = site_pages.research_log_pages([_entry(i) for i in range(60)], [])
    many = site_pages.research_log_pages([_entry(i) for i in range(336)], [])
    assert abs(len(many["research-log.html"]) - len(few["research-log.html"])) < 200


def test_an_empty_log_still_has_both_views():
    pages = site_pages.research_log_pages([], [])
    assert set(pages) == {"research-log.html", "research-log-fieldnotes.html"}
    assert all("No notes yet." in p and "Page 1" not in p for p in pages.values())
