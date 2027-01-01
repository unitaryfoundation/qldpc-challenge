"""Offline tests for the timeline crosswalk (research/audits/timeline_crosswalk.py)."""

import importlib.util
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))


def _script():
    spec = importlib.util.spec_from_file_location(
        "timeline_crosswalk_script", os.path.join(_HERE, "timeline_crosswalk.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _page(d, h=None, t=None, r=None, q=None):
    payload = [d, h or [], t or [], r or {}, q or []]
    return f"<html><script>\nconst [D,H,T,R,Q]={json.dumps(payload)};\n</script></html>"


def _entry(slug, n, k, d, w, tier="exact"):
    return {"slug": slug, "n": n, "k": k, "d": d, "w": w, "tier": tier}


def _timeline_row(n, k, w, values, *, row_id=1, state="Exact", url="https://arxiv.org/abs/2601.00001"):
    return {
        "id": row_id,
        "f": "test family",
        "n": n,
        "k": k,
        "w": w,
        "e": [["2026-01-01", value, url, "test"] for value in values],
        "state": state,
        "when": "2026-01-01",
        "url": url,
    }


def test_extract_timeline_data_reads_the_embedded_five_arrays():
    d = [{"n": 10}]
    r = {"2601.00001": ["2026-01-01", ["A. Author"]]}
    out = _script().extract_timeline_data(_page(d, r=r))
    assert out["D"] == d
    assert out["R"] == r
    assert len(out) == 5


def test_parse_bound_handles_exact_upper_lower_and_interval():
    mod = _script()
    assert mod.parse_bound("4") == {"kind": "exact", "lo": 4, "hi": 4}
    assert mod.parse_bound("≤ 16") == {"kind": "upper", "lo": None, "hi": 16}
    assert mod.parse_bound("≥26") == {"kind": "lower", "lo": 26, "hi": None}
    assert mod.parse_bound("18–32") == {"kind": "interval", "lo": 18, "hi": 32}
    assert mod.parse_bound("?")["kind"] == "unknown"
    assert mod.distance_matches(16, mod.parse_bound("≤16"))
    assert not mod.distance_matches(17, mod.parse_bound("≤16"))
    assert mod.distance_matches(24, mod.parse_bound("18–32"))
    assert not mod.distance_matches(32, mod.parse_bound("≥33"))


def test_build_crosswalk_categorizes_board_gaps_and_keeps_leads_separate():
    mod = _script()
    d = [
        _timeline_row(10, 2, 4, ["3"]),
        _timeline_row(20, 2, 6, ["≤2"], row_id=2, state="Upper only", url="https://arxiv.org/abs/2601.00002"),
        _timeline_row(30, 6, 8, ["6"], row_id=3, url="https://arxiv.org/abs/2601.00001"),
        _timeline_row(40, 8, 8, ["4"], row_id=4, url="https://arxiv.org/abs/2601.00002"),
    ]
    timeline = {"D": d, "R": {"2601.00001": [], "2601.00002": []}, "Q": []}
    board = [
        _entry("10-2-3", 10, 2, 3, 4),
        _entry("30-6-6", 30, 6, 6, 6),
        _entry("40-8-8", 40, 8, 6, 8),
    ]
    report = mod.build_crosswalk(
        timeline,
        board,
        bib_eprints={"2601.00001"},
        ledger_ids={"2601.00001"},
        references={"10-2-3": ["arXiv:2601.00001"]},
    )
    c = report["counts"]
    assert c == {
        "timeline_rows": 4,
        "timeline_papers": 2,
        "timeline_challenge_rows": 0,
        "board_entries": 3,
        "missing_refs": 1,
        "missing_ledger": 1,
        "missing_board_nk": 1,
        "different_weight": 1,
        "missing_board_d": 1,
        "matched": 1,
        "open_targets": 1,
        "later_confirmations": 0,
    }
    assert report["missing_refs"] == ["2601.00002"]
    assert report["missing_ledger"] == ["2601.00002"]
    assert report["matched"][0]["board_slugs"] == ["10-2-3"]
    assert report["matched"][0]["citation_check"][0]["status"] == "matching_reference"
    assert report["open_targets"][0]["n"] == 20
    assert "missing_board_nk" in report and report["missing_board_nk"][0]["k"] == 2
    assert report["evidence"]["timeline_state_counts"] == {"Exact": 3, "Upper only": 1}
    assert report["evidence"]["matched_citation_status"] == {"matching_reference": 1}


def test_render_markdown_is_a_summary_with_the_caveat_and_missing_lists():
    mod = _script()
    timeline = {
        "D": [_timeline_row(20, 2, 6, ["≤2"], state="Upper only")],
        "R": {"2601.00001": []},
        "Q": [],
    }
    report = mod.build_crosswalk(timeline, [], bib_eprints=set(), ledger_ids=set())
    md = mod.render_markdown(report)
    assert "Third-party survey crosswalk" in md
    assert "Missing from `refs.bib`" in md
    assert "arXiv:2601.00001" in md
    assert "Open / upper-only targets" in md
    assert "| 20,2 | 6 | test family |" in md
