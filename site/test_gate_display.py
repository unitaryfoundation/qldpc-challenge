"""Verified transversal gates on the board table (issue #11082)."""

import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_site_build():
    spec = importlib.util.spec_from_file_location("site_build_gate_display", os.path.join(ROOT, "site", "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _build(tmp_path, docs):
    build = load_site_build()
    codes = tmp_path / "codes"
    codes.mkdir()
    for slug, doc in docs.items():
        with open(codes / f"{slug}.json", "w") as f:
            json.dump(doc, f)
    build.ROOT = str(tmp_path)
    build.DOCS = str(tmp_path / "docs")
    build.CERTS = str(tmp_path / "certs")
    os.makedirs(os.path.join(build.DOCS, "codes"), exist_ok=True)
    build.build()
    return build


def test_verified_gate_kinds_keeps_only_verified_claims_in_chip_order():
    build = load_site_build()
    e = {"gates": [{"gate": "S", "verified": True}, {"gate": "H", "verified": True}, {"gate": "CX", "verified": False}]}
    assert build.verified_gate_kinds(e) == ["H", "S"]
    assert build.verified_gate_kinds({"gates": []}) == []
    assert build.verified_gate_kinds({}) == []


def test_a_verified_gate_gets_a_chip_search_terms_and_a_tab(tmp_path):
    with open(os.path.join(ROOT, "codes", "7-1-3.json")) as f:
        steane = json.load(f)
    with open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")) as f:
        plain = json.load(f)
    build = _build(tmp_path, {"7-1-3": steane, "72-6-6": plain})
    with open(os.path.join(build.DOCS, "index.html")) as f:
        index = f.read()
    # one row carries the chips (H, S, CX on 7-1-3); its search terms hold the filter tokens
    assert index.count('class="tchip gate"') == 3
    assert 'href="?q=gate-h"' in index
    assert "logical Hadamard" in index
    assert "with-gates gate-h" in index
    assert "hadamard" in index.lower()
    assert 'data-q="with-gates"' in index
    with open(os.path.join(build.DOCS, "codes", build.INDEX_MANIFEST)) as f:
        manifest = json.load(f)
    by_id = {row["id"]: row for row in manifest["codes"]}
    assert by_id["7-1-3"]["gates"] == ["H", "S", "CX"]
    assert by_id["72-6-6"]["gates"] == []


def test_no_tab_without_a_verified_gate(tmp_path):
    with open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")) as f:
        plain = json.load(f)
    build = _build(tmp_path, {"72-6-6": plain})
    with open(os.path.join(build.DOCS, "index.html")) as f:
        index = f.read()
    assert 'data-q="with-gates"' not in index
    assert 'class="tchip gate"' not in index
