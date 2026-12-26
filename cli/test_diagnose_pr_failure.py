"""Unit tests for cli/diagnose_pr_failure.py (Workstream 4a)."""

from __future__ import annotations

import json
import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "cli"))

import diagnose_pr_failure as diag  # noqa: E402


def _sample_receipt(
    *,
    path: str = "codes/144-12-12.json",
    head_sha: str = "abcdef1234567890",
    structural_result: str = "passed",
    refuted: bool = False,
    short_circuited_by: str | None = None,
    circuit_hits: dict | None = None,
    duplicate: bool = False,
    wl_equivalent: bool = False,
    board_advancing: bool = True,
    dominated_by: list[str] | None = None,
    model: str | None = "claude-sonnet-4",
) -> dict:
    gate: dict = {
        "refuted": refuted,
        "short_circuited_by": short_circuited_by,
        "sisyphus": {"sides": [], "failed": False},
        "sisyphus_second": {"sides": [], "failed": False},
    }
    if circuit_hits is not None:
        gate["circuit"] = {"searched": True, "refuted": bool(circuit_hits), "failed": False, "hits": circuit_hits}
    return {
        "receipt_version": "1",
        "submission": {"path": path, "head_sha": head_sha},
        "trusted_validation": {"structural_result": structural_result, "distance_gate": gate},
        "computed": {"n": 144, "k": 12, "d": 12, "family": "BB"},
        "deduplication": {
            "duplicate": duplicate,
            "wl_equivalent": wl_equivalent,
            "matches": ["codes/144-12-12-bb.json"],
        },
        "frontier": {"board_advancing": board_advancing, "cell": "CSS/w6", "dominated_by": dominated_by or []},
        "provenance": {"model": {"value": model, "status": "self_reported"}},
        "routing": {"status": "maintainer_review" if refuted else "eligible_under_current_checks", "reasons": []},
    }


def test_code_distance_refutation_from_gate_log_and_receipt():
    gate_log = (
        "REFUTED  codes/144-12-12.json [orbit-fold]: weight-10 logical < claimed distance 12\n"
        "         witness = [0, 3, 7, 12, 19, 24, 31, 40, 55, 63]\n"
    )
    receipt = _sample_receipt(refuted=True, short_circuited_by="orbit-fold")
    report = diag.diagnose(receipts=[receipt], gate_log=gate_log)

    assert report["head_sha"] == "abcdef1234567890"
    assert report["marker"] == "<!-- qldpc-pr-diagnosis:head=abcdef1234567890 -->"
    # Receipt refutation is deduplicated against the richer gate-log entry.
    refutes = [f for f in report["findings"] if f["category"] == "code_distance_refuted"]
    assert len(refutes) == 1
    assert refutes[0]["details"]["found_d"] == 10
    assert refutes[0]["details"]["claimed_d"] == 12
    assert "orbit-fold" in refutes[0]["summary"]
    assert "./qldpc revise codes/" in refutes[0]["fix"]

    md = diag.render_markdown(report)
    assert md.startswith("<!-- qldpc-pr-diagnosis:head=abcdef1234567890 -->\n")
    assert "weight-10 logical" in md
    assert "./qldpc revise" in md


def test_refutation_below_d2_floor_explains_ineligibility():
    gate_log = "REFUTED  codes/12-2-2.json [RIS]: weight-1 logical < claimed distance 2\n         witness = [4]\n"
    report = diag.diagnose(head_sha="1111aaaa", gate_log=gate_log)
    f = report["findings"][0]
    assert f["category"] == "code_distance_refuted"
    assert "d >= 2" in f["fix"]


def test_circuit_distance_refutation_and_sisyphus_failure():
    gate_log = (
        "REFUTED  codes/72-12-6.json [circuit-Z]: weight-4 undetected logical fault set < claimed d_circ 6\n"
        "         witness (dem error indices) = [11, 27, 45, 90]\n"
        "FAIL     codes/72-12-6.json [sisyphus]: gate could not run the code-level Sisyphus search (timeout)\n"
    )
    report = diag.diagnose(head_sha="2222bbbb", gate_log=gate_log)
    cats = [f["category"] for f in report["findings"]]
    assert "circuit_distance_refuted" in cats
    assert "gate_stage_failed" in cats
    circ = next(f for f in report["findings"] if f["category"] == "circuit_distance_refuted")
    assert circ["details"]["side"] == "Z"
    assert circ["details"]["found_d_circ"] == 4


def test_receipt_warnings_duplicate_wl_dominated_and_missing_model():
    receipt = _sample_receipt(
        duplicate=True,
        wl_equivalent=True,
        board_advancing=False,
        dominated_by=["codes/144-12-12-leader.json"],
        model=None,
    )
    report = diag.diagnose(receipts=[receipt])
    cats = {f["category"] for f in report["findings"]}
    assert {"duplicate_code", "wl_equivalent_warning", "dominated_code", "missing_model_provenance"} <= cats
    # Blocking errors come before advisory warnings.
    severities = [f["severity"] for f in report["findings"]]
    assert severities[0] == "error"
    assert severities[-1] == "warning"


def test_pr_checks_log_patterns_and_sanitization():
    log = "\n".join(
        [
            "FAIL: codes/90-8-10.json is written on one line; run python3 verify/check_codes_format.py --fix",
            "FAIL: banned .dem file added: circuits/90-8-10/memory_z.dem",
            # The exact shapes check_added_blobs.py prints in CI (issue #9011):
            "  circuits/90-8-10/memory_z.dem: a .dem file; the verifier derives it from the committed .stim",
            "  circuits/90-8-10/memory_x.stim: 10,733,569 bytes, over the 2,000,000-byte cap for a file a PR adds",
            "FAIL: notes/90-8-10.md cites research/candidates/foo.json which does not resolve "
            "(cc @someone <!-- evil -->)",
            "FAIL: notes/99-1-1.md with no codes/99-1-1.json",
            "FAIL: submission scope check refused critical path verify/gf2.py",
            "FAIL: invalid family tag 'bogus' in codes/90-8-10.json",
            "research/new_script.py:10:1: F401 `os` imported but unused",
        ]
    )
    report = diag.diagnose(head_sha="3333cccc", pr_checks_log=log)
    cats = {f["category"] for f in report["findings"]}
    assert cats == {
        "codes_format_failed",
        "added_blobs_failed",
        "prose_check_failed",
        "tree_consistency_failed",
        "scope_check_failed",
        "family_tag_failed",
        "ruff_failed",
    }
    md = diag.render_markdown(report)
    # Untrusted HTML comment injection and bare @mentions are neutralized.
    assert "<!-- evil -->" not in md
    assert " @someone" not in md
    assert "`@someone`" in md


def test_clean_text_neutralizes_mentions_and_markdown_controls():
    # The four strings from the Tier 1 review (PR #10758): an unpaired backtick
    # must not bypass mention neutralization, and link/image syntax must not
    # survive as live Markdown.
    assert diag._clean_text("ping @victim") == "ping `@victim`"
    backtick = diag._clean_text("a`@victim done")
    assert backtick == "a`@victim` done"
    assert backtick.count("`") % 2 == 0
    link = diag._clean_text("[urgent: re-run here](https://example.invalid/x)")
    assert link == r"\[urgent: re-run here\](`https://example.invalid/x`)"
    image = diag._clean_text("![x](https://example.invalid/p.png)")
    assert image == r"\!\[x\](`https://example.invalid/p.png`)"
    for cleaned in (link, image):
        assert not re.search(r"(?<!\\)[\[\]!]", cleaned)


def test_clean_text_wraps_bare_urls_so_github_does_not_autolink_them():
    # GitHub turns http(s):// and www. addresses into links even in escaped
    # text. A code span holds them as literal text, with trailing punctuation
    # left outside.
    assert diag._clean_text("see https://evil.example/x?y=1.") == "see `https://evil.example/x?y=1`."
    assert diag._clean_text("(https://evil.example/x)") == "(`https://evil.example/x`)"
    assert diag._clean_text("at www.evil.example now") == "at `www.evil.example` now"
    with_mention = diag._clean_text("https://evil.example/@victim")
    assert "`https://evil.example/`" in with_mention
    assert "`@victim`" in with_mention
    assert with_mention.count("`") % 2 == 0


def test_witness_preview_cannot_break_out_of_its_code_span():
    gate_log = (
        "REFUTED  codes/144-12-12.json [orbit`fold]: weight-10 logical < claimed distance 12\n"
        "         witness = `@victim [x](https://example.invalid/p.png)\n"
    )
    report = diag.diagnose(head_sha="4444dddd", gate_log=gate_log)
    refute = next(f for f in report["findings"] if f["category"] == "code_distance_refuted")
    assert "`" not in refute["details"]["witness"]
    assert refute["details"]["method"] == "orbitfold"
    assert "Witness: `@victim [x](https://example.invalid/p.png)`." in refute["summary"]
    assert refute["summary"].count("`") % 2 == 0
    md = diag.render_markdown(report)
    assert "`@victim [x](https://example.invalid/p.png)`" in md


def test_cli_json_and_verdict_mode(tmp_path, capsys):
    rdir = tmp_path / "receipts"
    rdir.mkdir()
    (rdir / "144-12-12.json").write_text(json.dumps(_sample_receipt(structural_result="failed")), encoding="utf-8")
    verdict_path = tmp_path / "verdict.json"
    verdict_path.write_text(
        json.dumps(
            {
                "path": "codes/144-12-12.json",
                "passed": False,
                "candidate": {"n": 144, "k": 12, "d": 12},
                "gates": {
                    "verify": {"ok": False, "errors": ["H_X and H_Z do not commute"]},
                    "refute": {"refuted": True, "found_weight": 8, "detail": "RIS hit"},
                },
            }
        ),
        encoding="utf-8",
    )

    rc = diag.main(["--receipt-dir", str(rdir), "--verdict-json", str(verdict_path), "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["head_sha"] == "abcdef1234567890"
    assert payload["error_count"] >= 2
    assert any(f["category"] == "code_distance_refuted" for f in payload["findings"])


def _refutation_fix(path, witness, found=10):
    log = f"REFUTED  {path} [sisyphus]: weight-{found} logical < claimed distance 12\n         witness = {witness}\n"
    (finding,) = diag.diagnose(head_sha="4444dddd", gate_log=log)["findings"]
    return finding["fix"]


def test_a_refutation_carries_the_command_that_refiles_the_entry():
    long = list(range(100, 160))
    fix = _refutation_fix("codes/144-12-12-b.json", str(long), 60)
    assert f"`./qldpc revise codes/144-12-12-b.json --witness {','.join(map(str, long))} --handle YOUR_HANDLE`" in fix
    pauli = _refutation_fix("codes/60-6-12.json", "{'X': [1, 2], 'Z': [2, 3]}")
    assert "add `--samples N`" in fix
    assert """--witness '{"X":[1,2],"Z":[2,3]}' --handle""" in pauli


def test_the_command_is_never_built_from_text_it_cannot_parse():
    for path, witness in (
        ("codes/144-12-12.json", "[1, 2]; rm -rf ~"),
        ("codes/144-12-12.json", "$(id)"),
        ("codes/144-12-12.json", "[]"),
        ("codes/144-12-12.json", "{'X': [], 'Z': []}"),
        ("codes/144-12-12.json", "[\u0661, \u0662]"),
        ("codes/144-12-12.json", "{'X': [\u0661], 'Z': [2]}"),
        ("codes/144-12-12.json", "{'X': [1], 'Z': [`id`]}"),
        ("codes/$(id).json", "[1, 2]"),
        ("codes/../x.json", "[1, 2]"),
    ):
        fix = _refutation_fix(path, witness)
        assert "./qldpc revise" not in fix and "--restage-on-tighten" in fix
