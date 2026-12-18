"""The metadata board summary for read-only triage (issue #9072).

Pinned here: a row carries what the verifier's full report says for the same
entry (w, the weight and locality classes, the earned d), the per-file cache
answers an unchanged board without recomputing, a changed entry or
certificate is recomputed on its own, and an empty ``QLDPC_BOARD_INDEX``
keeps the cache off.
"""

import json
import os
import shutil
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_HERE, "kit"), os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import board_index  # noqa: E402
import qldpc_verify  # noqa: E402

# a stabilizer entry, a CSS entry with a planar layout, a CSS entry with an exact certificate
SLUGS = ("5-1-3-c", "3-2-1", "14-9-2")


@pytest.fixture
def board(tmp_path, monkeypatch):
    codes, certs = tmp_path / "codes", tmp_path / "certs"
    codes.mkdir()
    certs.mkdir()
    for slug in SLUGS:
        shutil.copy(os.path.join(_ROOT, "codes", f"{slug}.json"), codes)
        cert = os.path.join(_ROOT, "certs", f"{slug}.json")
        if os.path.exists(cert):
            shutil.copy(cert, certs)
    monkeypatch.setenv(board_index.ENV, str(tmp_path / "cache"))
    return codes, certs


def test_rows_match_the_verifiers_report(board):
    codes, certs = board
    rows = {r["slug"]: r for r in board_index.load(str(codes), str(certs))}
    assert sorted(rows) == sorted(SLUGS)
    for slug, row in rows.items():
        with open(codes / f"{slug}.json", encoding="utf-8") as f:
            doc = json.load(f)
        rep = qldpc_verify.verify(doc, refute=False)
        assert rep["ok"], slug
        assert row["d"] == rep["earned_distance"]["d"]["value"]
        for key in ("max_check_weight", "weight_class", "locality_class"):
            assert row["w" if key == "max_check_weight" else key] == rep["computed"][key], (slug, key)
    assert rows["3-2-1"]["locality_class"] != "unrestricted"
    assert rows["5-1-3-c"]["code_type"] != "CSS" and rows["5-1-3-c"]["d_X"] is None
    assert rows["14-9-2"]["tier"] == "exact" and rows["14-9-2"]["certified"]


def test_the_cache_recomputes_only_what_changed(board):
    codes, certs = board
    stats = {}
    first = board_index.load(str(codes), str(certs), stats=stats)
    assert stats == {"entries": 3, "computed": 3, "skipped": 0}
    assert board_index.load(str(codes), str(certs), stats=stats) == first
    assert stats["computed"] == 0

    path = codes / "3-2-1.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["family"] = "renamed-for-the-test"
    path.write_text(json.dumps(doc), encoding="utf-8")
    rows = {r["slug"]: r for r in board_index.load(str(codes), str(certs), stats=stats)}
    assert stats["computed"] == 1 and rows["3-2-1"]["family"] == "renamed-for-the-test"

    # a certificate that no longer agrees with the entry drops it to the upper-bound tier
    cert = certs / "14-9-2.json"
    data = json.loads(cert.read_text(encoding="utf-8"))
    data["d"] = data["d"] + 1
    cert.write_text(json.dumps(data), encoding="utf-8")
    rows = {r["slug"]: r for r in board_index.load(str(codes), str(certs), stats=stats)}
    assert stats["computed"] == 1 and rows["14-9-2"]["tier"] == "ub"


def test_an_empty_variable_keeps_the_cache_off(board, monkeypatch, tmp_path):
    codes, certs = board
    monkeypatch.setenv(board_index.ENV, "")
    assert board_index.cache_dir() is None
    stats = {}
    board_index.load(str(codes), str(certs))
    board_index.load(str(codes), str(certs), stats=stats)
    assert stats["computed"] == 3
    assert not (tmp_path / "cache").exists()


def test_the_default_directory_sits_beside_the_board_memo(monkeypatch, tmp_path):
    monkeypatch.delenv(board_index.ENV, raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert board_index.cache_dir() == os.path.join(str(tmp_path), "qldpc", "boardindex")


def test_an_unreadable_entry_is_skipped(board):
    codes, certs = board
    (codes / "broken.json").write_text("{not json", encoding="utf-8")
    stats = {}
    rows = board_index.load(str(codes), str(certs), stats=stats)
    assert stats["skipped"] == 1 and len(rows) == 3
