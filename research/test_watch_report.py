"""Tests for research/literature/watch_report.py (issue #7917)."""

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "literature"))
sys.path.insert(0, _HERE)

import watch_report as R  # noqa: E402


def _row(id_, tier, *, version=1, review=None, tried=None, claims=None, title="A paper"):
    r = {
        "id": id_,
        "version": version,
        "updated": f"2026-11-{version:02d}",
        "title": title,
        "tier": tier,
        "first_seen": "2026-11-01",
        "last_seen": "2026-11-02",
        "triage": {"tier": tier, "screened_in": tier != "background"},
    }
    if review:
        r["review"] = review
    if tried:
        r["tried"] = tried
    if claims:
        r["claimed_params"] = claims
    return r


def _ledger(tmp_path, rows):
    p = tmp_path / "ledger.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return str(p)


def test_body_lists_triage_stale_and_untried_and_counts_the_backlog(tmp_path):
    rows = [
        _row("2611.00001", "strong", claims=[{"n": 90, "k": 21, "d": 11}]),
        _row(
            "2611.00002",
            "candidate",
            version=3,
            review={"status": "relevant", "version": 2, "mechanisms": ["twisted torus"]},
        ),
        _row("2611.00003", "candidate", review={"status": "relevant", "version": 1, "mechanisms": ["coset lift"]}),
        _row(
            "2611.00004",
            "candidate",
            review={"status": "relevant", "version": 1, "mechanisms": ["fold"]},
            tried=[{"mechanism": "fold", "where": "research/foldbound.py", "outcome": "nothing under the bar"}],
        ),
        _row("2611.00005", "background"),
        _row("2611.00006", "candidate", review={"status": "not-relevant", "version": 1}),
    ]
    ledger = R.W.load_ledger(_ledger(tmp_path, rows))
    text, backlog = R.body(ledger)
    assert (
        "1 awaiting triage, 1 verdicts made stale by a new version, 2 relevant papers with a mechanism untried here"
        in text
    )
    assert backlog == 4
    assert "`2611.00001` v1 (strong)" in text and "claims [[90,21,11]]" in text
    assert "`2611.00002` v3" in text and "verdict `relevant` on v2" in text
    assert "untried: coset lift" in text and "untried: twisted torus" in text
    assert "2611.00004" not in text.split("## Relevant, mechanism untried here")[1]  # its one mechanism was tried
    assert "2611.00005" not in text and "2611.00006" not in text  # background and decided rows are not backlog
    assert R.W.DISCLAIMER in text


def test_a_clean_ledger_reports_nothing_and_the_poll_line_appears(tmp_path):
    rows = [
        _row("2611.00006", "candidate", review={"status": "not-relevant", "version": 1}),
        _row("2611.00005", "background"),
    ]
    ledger = R.W.load_ledger(_ledger(tmp_path, rows))
    poll = {
        "window": "7 days (default)",
        "new": [rows[0]],
        "updated": [],
        "scan": {"complete": False, "stopped": "page cap", "oldest_updated": "2026-11-20"},
    }
    text, backlog = R.body(ledger, poll)
    assert backlog == 0
    assert "Last poll: window 7 days (default); 1 new, 0 updated, 1 screened in." in text
    assert "The window was truncated (page cap)" in text
    assert text.count("\nnone\n") == 3


def test_main_writes_the_body_and_the_github_output(tmp_path):
    rows = [_row("2611.00001", "strong")]
    path = _ledger(tmp_path, rows)
    out = tmp_path / "body.md"
    gho = tmp_path / "out.txt"
    assert R.main(["--ledger", path, "--out", str(out), "--github-output", str(gho)]) == 0
    assert "## Awaiting triage (1)" in out.read_text(encoding="utf-8")
    assert gho.read_text(encoding="utf-8") == "backlog=1\nclean=false\n"
    rows = [_row("2611.00001", "strong", review={"status": "uncertain", "version": 1})]
    path = _ledger(tmp_path, rows)
    gho.unlink()
    assert R.main(["--ledger", path, "--out", str(out), "--github-output", str(gho)]) == 0
    assert gho.read_text(encoding="utf-8") == "backlog=0\nclean=true\n"


def test_a_paper_title_is_escaped_in_the_issue_markdown(tmp_path):
    """An arXiv title is third-party text: it cannot add Markdown, a link or a mention."""
    title = "Quantum [LDPC](https://evil.example/x) <img src=x> @unitaryfoundation `x` https://evil.example/y"
    rows = [_row("2611.00099", "strong", title=title)]
    text, _ = R.body(R.W.load_ledger(_ledger(tmp_path, rows)))
    line = next(row_line for row_line in text.splitlines() if row_line.startswith("- `2611.00099`"))
    assert line == (
        "- `2611.00099` v1 (strong) "
        r"[Quantum \[LDPC\]\(https\://evil\.example/x\) \<img src=x\> `@unitaryfoundation` \`x\` https\://evil\.example/y]"
        "(https://arxiv.org/abs/2611.00099v1)"
    )
    assert line.count("](") == 1, "the only link is the arXiv one"


def test_a_paper_id_is_safe_in_its_code_span_and_link(tmp_path):
    rows = [_row("2611.00001`) [x](y", "strong", title="A paper")]
    text, _ = R.body(R.W.load_ledger(_ledger(tmp_path, rows)))
    line = next(row_line for row_line in text.splitlines() if row_line.startswith("- `2611.00001%29"))
    assert line == (
        "- `2611.00001%29%20%5Bx%5D%28y` v1 (strong) [A paper](https://arxiv.org/abs/2611.00001%29%20%5Bx%5D%28yv1)"
    )
