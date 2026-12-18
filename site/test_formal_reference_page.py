"""A certificate's external formal proof is shown as a reference, never as a level.

`formal_reference` (schema/cert.schema.json) is certificate data, so every
field is untrusted: it is rendered as escaped text in code spans, linked only
when the repository and commit pass the strict checks, and it changes nothing
the page says about the distance (issue #2996).
"""

import copy
import glob
import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABEL = "Formal proof (external, not checked by the challenge)"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def load_site_build():
    spec = importlib.util.spec_from_file_location("site_build_formal_reference", os.path.join(ROOT, "site", "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HOSTILE = {
    "repo": "github.com/Owner/repo",
    "commit": COMMIT,
    "theorem": "T`</code><script>alert(1)</script>",
    "checker": 'Lean"><img src=x onerror=alert(2)>',
    "axioms": ["<b>sorryAx</b>", "@everyone"],
    "build": "<script>alert(3)</script>",
    "note": "<script>alert(4)</script>",
}


def test_the_block_escapes_every_field_and_links_the_pinned_tree():
    build = load_site_build()
    out = build.formal_reference_block({"formal_reference": HOSTILE})
    assert LABEL in out
    assert f'<a href="https://github.com/owner/repo/tree/{COMMIT}"><code>owner/repo</code></a>' in out
    assert f"<code>{COMMIT[:12]}</code>" in out
    assert "<script>" not in out and "<img" not in out and "<b>sorryAx" not in out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out
    assert "&lt;img src=x onerror=alert(2)&gt;" in out
    assert "<code>&lt;b&gt;sorryAx&lt;/b&gt;</code>" in out
    # build and note are the author's own text and are not rendered
    assert "alert(3)" not in out and "alert(4)" not in out
    # never a verification level
    assert "level" not in out


def test_a_malformed_reference_is_not_shown():
    build = load_site_build()
    for over in (
        {"repo": "javascript:alert(1)//github.com/a/b"},
        {"repo": 'github.com/a/b"onmouseover="x'},
        {"commit": 'deadbeef"><script>'},
        {"unknown": "x"},
    ):
        assert build.formal_reference_block({"formal_reference": dict(HOSTILE, **over)}) == ""
    assert build.formal_reference_block({"formal_reference": "github.com/a/b"}) == ""
    assert build.formal_reference_block(None) == ""
    assert build.formal_reference_block({}) == ""


def test_code_page_shows_the_reference_without_making_the_distance_exact(tmp_path):
    """A certificate whose only claim of exactness would be the reference stays unproven."""
    build = load_site_build()
    with open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")) as f:
        doc = copy.deepcopy(json.load(f))
    codes, certs = tmp_path / "codes", tmp_path / "certs"
    codes.mkdir()
    certs.mkdir()
    (codes / "72-6-6.json").write_text(json.dumps(doc))
    cert = {
        "d": doc["distance"]["d"],
        "d_exact": False,
        "solver": "none",
        "sides": {"X": {"value": doc["distance"]["d"], "exact": False}},
        "verification": {"level": "solver"},
        "formal_reference": HOSTILE,
    }
    (certs / "72-6-6.json").write_text(json.dumps(cert))
    build.ROOT = str(tmp_path)
    build.DOCS = str(tmp_path / "docs")
    build.CERTS = str(certs)
    build.build()
    page = (tmp_path / "docs" / "codes" / "72-6-6.html").read_text()
    assert LABEL in page
    assert "cert-ok>exact" not in page
    assert "none yet" in page
    rendered = "\n".join(open(p).read() for p in glob.glob(str(tmp_path / "docs" / "**" / "*.html"), recursive=True))
    assert "<script>alert(" not in rendered
    assert "<img src=x onerror=alert(2)>" not in rendered
