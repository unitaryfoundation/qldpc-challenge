"""The light board read the gate uses on a pull request (qldpc_verify.board_for_comparison)."""

import glob
import json
import os
import shutil

import pytest
import qldpc_verify
import validate_candidate

CODES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "codes")


def _sample():
    """Return a few board files: with a layout, without one, and a stabilizer entry."""
    picked = {}
    for path in sorted(glob.glob(os.path.join(CODES, "*.json"))):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        kind = (qldpc_verify.is_stabilizer(doc), (doc.get("locality") or {}).get("layers", 0))
        if doc["n"] <= 200:
            picked.setdefault(kind, []).append(path)
    return [p for paths in picked.values() for p in paths[:3]]


@pytest.mark.fullboard
def test_the_light_report_carries_what_a_full_report_does():
    for path in _sample():
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        full = qldpc_verify.verify(doc, refute=False)
        light = qldpc_verify.comparison_report(doc)
        assert validate_candidate._identity_sets(light) == validate_candidate._identity_sets(full), path
        assert light["computed"] == {k: full["computed"][k] for k in light["computed"]}, path
        assert "ok" not in light, "the light read judges nothing"


@pytest.mark.fullboard
def test_without_a_memo_the_board_is_read_lightly_and_the_gate_sees_the_same(tmp_path, monkeypatch):
    for path in _sample():
        shutil.copy(path, tmp_path)
    monkeypatch.setattr(validate_candidate, "_CODES", str(tmp_path))
    monkeypatch.setattr(qldpc_verify, "board_cache_dir", lambda: None)
    monkeypatch.setattr(qldpc_verify, "_BOARD_CACHE", {})
    monkeypatch.setattr(qldpc_verify, "_COMPARISON_CACHE", {})
    assert all("ok" not in e["report"] for e in qldpc_verify.board_for_comparison(str(tmp_path)))
    light = validate_candidate._board_entries()
    qldpc_verify.board_reports(str(tmp_path))  # a full pass in this process is used when there is one
    assert all("ok" in e["report"] for e in qldpc_verify.board_for_comparison(str(tmp_path)))
    assert validate_candidate._board_entries() == light


@pytest.mark.fullboard
def test_the_light_read_follows_the_board_as_entries_come_and_go(tmp_path, monkeypatch):
    first, second, third = _sample()[:3]
    for path in (first, second):
        shutil.copy(path, tmp_path)
    monkeypatch.setattr(qldpc_verify, "board_cache_dir", lambda: None)
    monkeypatch.setattr(qldpc_verify, "_BOARD_CACHE", {})
    monkeypatch.setattr(qldpc_verify, "_COMPARISON_CACHE", {})

    def read():
        return sorted(os.path.basename(e["path"]) for e in qldpc_verify.board_for_comparison(str(tmp_path)))

    def names(*paths):
        return sorted(os.path.basename(p) for p in paths)

    assert read() == names(first, second)
    assert qldpc_verify.board_for_comparison(str(tmp_path)) is qldpc_verify.board_for_comparison(str(tmp_path))
    shutil.copy(third, tmp_path)
    assert read() == names(first, second, third)
    os.remove(tmp_path / os.path.basename(first))
    assert read() == names(second, third)
    # same name, other bytes
    shutil.copyfile(first, tmp_path / os.path.basename(second))
    with open(first, encoding="utf-8") as f:
        want = json.load(f)
    entries = {os.path.basename(e["path"]): e["doc"] for e in qldpc_verify.board_for_comparison(str(tmp_path))}
    assert entries[os.path.basename(second)] == want


def test_an_entry_the_light_read_cannot_handle_is_verified_in_full(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    entry = qldpc_verify._comparison_entry(str(bad), bad.read_bytes())
    assert entry["load_error"] or not entry["report"]["ok"]
