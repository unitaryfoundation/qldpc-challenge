"""Tests for the campaign-review skill's script (.agents/skills/campaign-review).

The property that matters: a campaign that ran to its end cannot pass `check`
without a retrospective of the agreed shape, however its harness behaved.
"""

import json
import os
import shlex
import subprocess
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, ".agents", "skills", "campaign-review"))

import campaign_review as cr  # noqa: E402

SUGGESTION = """### Report the failing parent
- Evidence: run.log line 12 shows a traceback with no parent slug
- Expected effect: a crash can be reproduced
  without rerunning the sweep
- Done when: the error names the slug
- Already tracked: none found
"""


def retro(challenge="None.", calculus="Not applicable.", reviewer="fresh-session"):
    return (
        f"# Retrospective: x\n\nReviewer: {reviewer}\n\n## What happened\n\nIt ran.\n\n"
        f"## Suggestions: qldpc-challenge\n\n{challenge}\n\n## Suggestions: code-calculus\n\n{calculus}\n"
    )


TREE = "a" * 40


def summary(cid, **extra):
    """Build a summary the close-out audit accepts: status and stop agree, a board tree is recorded."""
    return {
        "campaign_id": cid,
        "status": "completed",
        "stopped_by": {"type": "planned_complete", "detail": "all planned experiments ran"},
        "snapshot": {"board": {"codes_tree": TREE}},
        **extra,
    }


def finish(root, cid, **extra):
    (cr.campaign_dir(root, cid) / "summary.json").write_text(json.dumps(summary(cid, **extra)), encoding="utf-8")


@pytest.mark.parametrize("text", [retro(), retro(SUGGESTION, "None.", "same-session")])
def test_valid_retros(text):
    assert cr.retro_problems(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "",
        retro(reviewer="me"),
        retro(challenge="Not applicable."),
        retro(challenge=""),
        retro(challenge="Make it faster."),
        retro(challenge=SUGGESTION * 4),
        retro(challenge=SUGGESTION.replace("- Done when: the error names the slug", "- Done when:")),
        retro().replace("It ran.", "<!-- fill in -->"),
    ],
)
def test_invalid_retros(text):
    assert cr.retro_problems(text)


def test_life_cycle(tmp_path):
    home = cr.start(tmp_path, "one")
    assert cr.state(home)[0] == "running"
    assert cr.check(tmp_path) == 0
    finish(tmp_path, "one")
    cr.close(tmp_path, "one")
    assert cr.state(home)[0] == "owed"
    assert cr.check(tmp_path) == 1
    (home / "RETRO.md").write_text(retro(), encoding="utf-8")
    assert cr.state(home)[0] == "reviewed"
    assert cr.check(tmp_path) == 0


def test_summary_alone_means_a_review_is_owed(tmp_path):
    cr.start(tmp_path, "one")
    finish(tmp_path, "one")
    assert cr.check(tmp_path) == 1


def test_owed_review_blocks_the_next_start(tmp_path):
    cr.start(tmp_path, "one")
    cr.start(tmp_path, "parallel")  # a running campaign blocks nothing
    finish(tmp_path, "one")
    with pytest.raises(cr.ReviewError, match="one"):
        cr.start(tmp_path, "two")
    home = cr.start(tmp_path, "two", allow_owed="reviewer unavailable")
    assert cr.read_marker(home)["started_while_owed"]["campaigns"] == ["one"]


def test_restart_keeps_the_old_retro(tmp_path):
    home = cr.start(tmp_path, "one")
    (home / "RETRO.md").write_text(retro(), encoding="utf-8")
    cr.start(tmp_path, "one")
    assert not (home / "RETRO.md").exists()
    assert len(list(home.glob("RETRO-*.md"))) == 1
    assert cr.state(home)[0] == "running"


def test_close_needs_a_summary_unless_the_run_failed(tmp_path):
    home = cr.start(tmp_path, "one")
    with pytest.raises(cr.ReviewError, match="failed"):
        cr.close(tmp_path, "one")
    (home / "summary.json").write_text('{"campaign_id": "other"}', encoding="utf-8")
    with pytest.raises(cr.ReviewError, match="other"):
        cr.close(tmp_path, "one")
    (home / "summary.json").unlink()
    cr.close(tmp_path, "one", status="failed")
    assert cr.state(home)[0] == "owed"


def test_ids_cannot_leave_the_campaigns_folder(tmp_path):
    with pytest.raises(cr.ReviewError):
        cr.start(tmp_path, "../escape")


@pytest.mark.parametrize("via_file", [False, True])
def test_reviewer_command(tmp_path, via_file):
    home = cr.start(tmp_path, "one")
    finish(tmp_path, "one")
    agent = tmp_path / "agent.py"
    agent.write_text(
        "import pathlib, sys\n"
        "brief = pathlib.Path(sys.argv[2]).read_text() if len(sys.argv) > 2 else sys.stdin.read()\n"
        "assert 'id: one' in brief\n"
        f"pathlib.Path(sys.argv[1]).write_text({retro()!r})\n",
        encoding="utf-8",
    )
    command = shlex.join([sys.executable, str(agent), str(home / "RETRO.md")])
    if via_file:
        command += " {prompt_file}"
    assert cr.main(["--root", str(tmp_path), "close", "one", "--reviewer-cmd", command]) == 0


def test_reviewer_that_writes_nothing_fails(tmp_path):
    cr.start(tmp_path, "one")
    finish(tmp_path, "one")
    command = shlex.join([sys.executable, "-c", "pass"])
    assert cr.main(["--root", str(tmp_path), "close", "one", "--reviewer-cmd", command]) == 1


def test_committed_campaigns_owe_no_review():
    assert cr.owed(_ROOT) == []


# -- close-out audit (issues #10055, #10057) -----------------------------------


def test_close_refuses_a_summary_that_does_not_check_out(tmp_path):
    home = cr.start(tmp_path, "one")
    finish(tmp_path, "one", report="Wall time is in progress.jsonl and batch.log; see run.py.")
    (home / "run.py").write_text("pass\n", encoding="utf-8")
    (home / "progress.jsonl").write_text('{"sources": {}}\n{"sources": {}}\n', encoding="utf-8")
    with pytest.raises(cr.ReviewError) as e:
        cr.close(tmp_path, "one")
    message = str(e.value)
    assert "batch.log" in message and "progress.jsonl holds no record" in message
    assert "run.py" not in message
    assert cr.read_marker(home)["ended"] is None  # a refused close records nothing
    (home / "batch.log").write_text("round 1\n", encoding="utf-8")
    (home / "progress.jsonl").write_text('{"round": 1, "elapsed_seconds": 3.5}\n', encoding="utf-8")
    cr.close(tmp_path, "one")
    assert cr.read_marker(home)["ended"]


def test_the_report_file_is_read_and_external_citations_are_skipped(tmp_path):
    home = cr.start(tmp_path, "one")
    (home / "report.md").write_text(
        "Parents from github.com/a7b/yarn @ 82fb695, `processor_codes/mitten/[[300,60,14]]/Hx.npy`.\n"
        "`codes/392-10-36.json` was removed. Lanes: `out/lane-1.json`, filing.log.\n",
        encoding="utf-8",
    )
    (home / "out").mkdir()
    (home / "out" / "lane-1.json").write_text("{}", encoding="utf-8")
    finish(tmp_path, "one", report="report.md")
    assert cr.audit(tmp_path, "one") == [
        "the summary cites filing.log, which is not in the campaign folder or the repository"
    ]


@pytest.mark.parametrize(
    "extra, needle",
    [
        ({"stopped_by": {"type": None, "detail": "still running"}}, "names no stopping condition"),
        ({"status": "paused", "stopped_by": {"type": None}}, "closed as 'completed'"),
        ({"survivors": [{"advanced_frontier": True}], "frontier_advances": 2}, "frontier_advances is 2"),
        ({"survivors": [{"advanced_frontier": False}], "non_frontier_survivors": 0}, "non_frontier_survivors is 0"),
        ({"experiments": [{"aborted": True}], "aborted_experiments": 0}, "aborted_experiments is 0"),
        ({"experiments": [{"family": "bb"}], "budget": {"consumed": {}}}, "budget.consumed is empty"),
        ({"survivors": [{"advanced_frontier": True}], "frontier_advances": 1}, "no experiment rows"),
        (
            {"discovery": {"counts": {"screened": 4, "gate_passed": 5, "board_advancing": 1}}},
            "gate_passed (5) exceeds screened (4)",
        ),
        (
            {
                "experiments": [{"family": "bb"}],
                "budget": {"consumed": {"cpu_hours": 1}},
                "survivors": [{"advanced_frontier": True}],
                "frontier_advances": 1,
                "non_frontier_survivors": 0,
                "discovery": {"counts": {"screened": 9, "gate_passed": 9, "board_advancing": 3}},
            },
            "only 1 survivor row(s) advanced",
        ),
    ],
)
def test_counts_status_and_budget_must_reconcile(tmp_path, extra, needle):
    cr.start(tmp_path, "one")
    finish(tmp_path, "one", **extra)
    assert any(needle in p for p in cr.audit(tmp_path, "one", status="completed")), cr.audit(
        tmp_path, "one", status="completed"
    )


def test_a_reconciled_summary_passes(tmp_path):
    cr.start(tmp_path, "one")
    finish(
        tmp_path,
        "one",
        experiments=[{"family": "bb"}, {"family": "bb", "aborted": True}],
        aborted_experiments=1,
        budget={"consumed": {"cpu_hours": 2.5}},
        survivors=[{"advanced_frontier": True}, {"advanced_frontier": False}],
        frontier_advances=1,
        non_frontier_survivors=1,
        discovery={"counts": {"screened": 9, "gate_passed": 2, "board_advancing": 1, "new_slugs": ["9-1-3"]}},
    )
    assert cr.audit(tmp_path, "one", status="completed") == []


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
    return subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()


def _tree(root, commit):
    out = subprocess.run(
        ["git", "-C", str(root), "rev-parse", f"{commit}:codes"], capture_output=True, text=True, check=True
    )
    return out.stdout.strip()


@pytest.fixture
def two_boards(tmp_path):
    """Make a repository whose board gains an entry between two commits."""
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.invalid")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "codes").mkdir()
    (tmp_path / "codes" / "7-1-3.json").write_text("{}", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    old = _git(tmp_path, "commit", "-qm", "old")
    (tmp_path / "codes" / "9-1-3.json").write_text("{}", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    new = _git(tmp_path, "commit", "-qm", "new")
    return tmp_path, old, new


def test_a_note_naming_a_board_the_run_did_not_read_is_refused(two_boards):
    root, old, new = two_boards
    # the audit reads nine digits as a number, not a commit, and about 1 in 70 hashes starts that way
    short = next(new[:n] for n in range(9, 41) if not new[:n].isdigit())
    home = cr.start(root, "pilot")
    (home / "summary.json").write_text(
        json.dumps(summary("pilot", snapshot={"board": {"codes_tree": _tree(root, old)}})), encoding="utf-8"
    )
    assert cr.audit(root, "pilot") == []
    (root / "notes").mkdir()
    note = root / "notes" / "9-1-3.md"
    note.write_text(f"Found by research/campaigns/pilot, seeded from the board snapshot {short}.\n", encoding="utf-8")
    (problem,) = cr.audit(root, "pilot")
    assert "notes/9-1-3.md names board " + new[:9] in problem and "the run read" in problem
    # a note about another campaign is not this campaign's claim
    note.write_text(f"Found by research/campaigns/other at board snapshot {short}.\n", encoding="utf-8")
    assert cr.audit(root, "pilot") == []
    # the claim is on the board, not the commit id: the read board's own commit is true
    note.write_text(f"Found by research/campaigns/pilot, board commit: `{old}`.\n", encoding="utf-8")
    assert cr.audit(root, "pilot") == []


def test_a_discovery_board_commit_is_checked_and_a_board_tree_is_required(two_boards):
    root, old, new = two_boards
    home = cr.start(root, "pilot")
    (home / "summary.json").write_text(
        json.dumps(
            summary(
                "pilot",
                snapshot={"board": {"codes_tree": _tree(root, old)}},
                discovery={"board_commit": new, "counts": {}},
            )
        ),
        encoding="utf-8",
    )
    (problem,) = cr.audit(root, "pilot")
    assert problem.startswith("summary.json discovery.board_commit names board")
    (home / "summary.json").write_text(json.dumps(summary("pilot", snapshot={})), encoding="utf-8")
    assert "records no board tree" in cr.audit(root, "pilot")[0]


def test_check_audits_only_campaigns_started_with_the_audit(tmp_path):
    home = cr.start(tmp_path, "one")
    finish(tmp_path, "one")
    cr.close(tmp_path, "one")
    (home / "RETRO.md").write_text(retro(), encoding="utf-8")
    assert cr.check(tmp_path) == 0
    (home / "progress.jsonl").write_text("{}\n", encoding="utf-8")  # broken after the review
    assert cr.check(tmp_path) == 1
    marker = cr.read_marker(home)
    del marker["closeout_audit"]  # a campaign reviewed before the audit existed
    cr.write_marker(home, marker)
    assert cr.check(tmp_path) == 0
