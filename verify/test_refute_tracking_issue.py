"""Tests for the tracking issue of weekly refutations (verify/refute_tracking_issue.py).

The GitHub API is a fake that keeps issues in memory; the board is a Steane
code and the five-qubit code with raised claims, so every witness is checked
for real.
"""

import json
import os
import re
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import refute_board as RB
import refute_tracking_issue as T

REPO = "o/r"
BOT = {"login": T.AUTHOR}
STEANE = [[0, 1, 2, 3], [1, 2, 4, 5], [2, 3, 5, 6]]
X3 = [0, 1, 4]  # a weight-3 logical of the Steane code
WORKFLOW = os.path.join(os.path.dirname(_HERE), ".github", "workflows", "refute-weekly.yml")


class Api:
    """Fake of the five REST calls the script makes."""

    def __init__(self, unassignable=(), broken=()):
        self.issues, self.comments, self.calls = [], [], []
        self.unassignable, self.broken = unassignable, broken

    def __call__(self, method, path, fields=None):
        self.calls.append((method, path))
        if method == "GET":
            page = int(re.search(r"&page=(\d+)", path).group(1))
            # newest first, as GitHub lists them; the creator filter is left to the script
            return [i for i in reversed(self.issues) if i["state"] == "open"][100 * (page - 1) : 100 * page]
        if method == "POST" and path == f"repos/{REPO}/issues":
            self.add(fields["title"], fields["body"])
            return self.issues[-1]
        number = int(re.search(r"/issues/(\d+)", path).group(1))
        if path.endswith("/assignees"):
            (login,) = fields["assignees"]
            if login in self.broken:
                raise RuntimeError("422")
            if login not in self.unassignable:  # GitHub leaves such an account out and answers as usual
                self.issues[number - 1]["assignees"].append({"login": login})
            return self.issues[number - 1]
        if method == "POST":
            self.comments.append((number, fields["body"]))
            return {}
        assert method == "PATCH"
        self.issues[number - 1].update(fields)
        return self.issues[number - 1]

    def add(self, title, body, user=BOT):
        self.issues.append(
            {
                "number": len(self.issues) + 1,
                "title": title,
                "body": body,
                "state": "open",
                "user": user,
                "assignees": [],
            }
        )


@pytest.fixture
def board(tmp_path):
    os.makedirs(tmp_path / "codes")
    _claim(tmp_path, "7-1-4", 4)
    return tmp_path


def _claim(root, slug, d, **over):
    doc = {"n": 7, "k": 1, "checks": {"X": STEANE, "Z": STEANE}, "distance": {"d": d}, **over}
    (root / "codes" / f"{slug}.json").write_text(json.dumps(doc))


def _report(root, name="0", refuted=(), errored=(), complete=True):
    doc = {"refuted": list(refuted), "errored": list(errored), "complete": complete}
    (root / f"refute-shard-{name}.json").write_text(json.dumps(doc))


def _run(root, api, run=1, *extra):
    args = [str(root / "refute-shard-*.json"), "--repo", REPO, "--run-id", str(run), *extra]
    assert T.main(args, api=api, root=str(root)) == 0


HIT = ["codes/7-1-4.json", 3, 4, X3]


def test_a_refutation_opens_an_issue_with_slug_weight_side_and_witness(board):
    api = Api()
    _report(board, refuted=[HIT])
    _run(board, api, 77)
    (issue,) = api.issues
    assert issue["title"] == T.TITLE
    row = next(line for line in issue["body"].splitlines() if line.startswith("| `7-1-4`"))
    assert row.startswith("| `7-1-4` | 4 | 3 | X |") and "actions/runs/77" in row
    assert '"witness": [0, 1, 4]' in issue["body"]
    assert T.read_body(issue["body"])[0]["witness"] == X3


def test_it_is_reported_beside_a_dead_shard_and_a_failed_publication(board):
    # shard 1 left nothing, shard 2 a torn file, shard 3 was killed after its refutation
    api = Api()
    (board / "refute-shard-2.json").write_text('{"refuted": [[')
    _report(board, "3", refuted=[HIT], complete=False)
    _run(board, api, 5, "--expect", "4")
    assert "`7-1-4`" in api.issues[0]["body"] and "accounts-for-run" not in api.issues[0]["body"]


@pytest.mark.parametrize(
    ("extra", "report", "accounted"),
    [
        (["--other-jobs-ok"], {}, True),
        ([], {}, False),
        (["--other-jobs-ok", "--expect", "2"], {}, False),
        (["--other-jobs-ok"], {"complete": False}, False),
        (["--other-jobs-ok"], {"errored": [["codes/a.json", "x"]]}, False),
    ],
)
def test_the_run_is_accounted_for_only_when_refutations_were_its_only_problem(board, extra, report, accounted):
    api = Api()
    _report(board, refuted=[HIT], **report)
    _run(board, api, 5, *extra)
    assert ("<!-- accounts-for-run: 5 -->" in api.issues[0]["body"]) is accounted


def test_a_clean_sweep_does_not_clear_an_entry_and_a_correction_does(board):
    api = Api()
    _report(board, refuted=[HIT])
    _run(board, api, 1, "--other-jobs-ok")
    _report(board)
    _run(board, api, 2, "--other-jobs-ok")
    assert api.issues[0]["state"] == "open" and "`7-1-4`" in api.issues[0]["body"]
    assert "accounts-for-run" not in api.issues[0]["body"] and not api.comments
    assert "actions/runs/1)" in api.issues[0]["body"], "the row names the run that found it"
    # the revision renames the entry
    os.remove(board / "codes" / "7-1-4.json")
    _claim(board, "7-1-3", 3)
    _run(board, api, 3)
    assert api.issues[0]["state"] == "closed" and "`7-1-4`" in api.comments[-1][1]
    _run(board, api, 4)
    assert len(api.issues) == 1, "a clean board opens nothing"


def _rename(root, old, new, d, **over):
    os.remove(root / "codes" / f"{old}.json")
    _claim(root, new, d, **over)


def test_a_revision_still_above_the_weight_found_keeps_the_row_under_the_new_name(board):
    api = Api()
    _rename(board, "7-1-4", "7-1-5", 5)
    _report(board, refuted=[["codes/7-1-5.json", 3, 5, X3]])
    _run(board, api, 1)
    _rename(board, "7-1-5", "7-1-4", 4)
    _report(board)
    _run(board, api, 2)
    (issue,) = api.issues
    assert issue["state"] == "open" and "| `7-1-4` | 4 | 3 | X |" in issue["body"]
    assert "7-1-5" not in issue["body"] and "actions/runs/1)" in issue["body"]
    assert "`7-1-4`: weight 3 (X), claimed 4, listed before as `7-1-5`" in api.comments[-1][1]
    _run(board, api, 3)
    assert len(api.comments) == 1, "the move is announced once"
    _rename(board, "7-1-4", "7-1-3", 3)
    _run(board, api, 4)
    assert issue["state"] == "closed"


def test_a_missing_entry_moves_only_to_entries_its_witness_contradicts(board):
    row = {"slug": "7-1-5", "weight": 3, "witness": X3, "run": 1, "found": "2026-12-14"}
    # X3 is a stabilizer here, so not a logical; the others differ in k or claim no more than 3
    _claim(board, "7-1-4", 4, checks={"X": [*STEANE, X3], "Z": STEANE})
    _claim(board, "7-1-3", 3)
    _claim(board, "7-2-4", 4, k=2)
    still, settled = T.settle([row], str(board))
    assert not still and [slug for slug, _ in settled] == ["7-1-5"]
    _claim(board, "7-1-4-b", 4)
    _claim(board, "e3-7-1-4-p2", 4)
    still, settled = T.settle([row], str(board))
    assert [r["slug"] for r in still] == ["7-1-4-b", "e3-7-1-4-p2"] and not settled
    # a name that gives no n and k is settled, as any missing entry was
    assert T.settle([{**row, "slug": "odd"}], str(board))[0] == []


def test_a_moved_row_and_the_entrys_own_become_one_and_a_confirmed_one_wins(board):
    moved = {"slug": "7-1-5", "weight": 3, "witness": X3, "run": 1, "found": "2026-12-14"}
    own = {**moved, "slug": "7-1-4", "run": 2, "found": "2026-12-21"}
    (row,), _ = T.settle([own, moved], str(board))
    assert (row["slug"], row["run"]) == ("7-1-4", 1)
    (row,), _ = T.settle([{**own, "weight": 2, "witness": [0, 1]}, moved], str(board))
    assert (row["weight"], row["side"]) == (3, "X")


def test_the_same_find_is_quiet_and_a_new_entry_is_announced(board):
    api = Api()
    _report(board, refuted=[HIT])
    _run(board, api, 1)
    _run(board, api, 2)
    assert len(api.issues) == 1 and not api.comments
    _claim(board, "7-1-5", 5)
    _report(board, "1", refuted=[["codes/7-1-5.json", 3, 5, X3]])
    _run(board, api, 3)
    assert len(api.comments) == 1 and "`7-1-5`: weight 3 (X), claimed 5" in api.comments[0][1]
    assert "`7-1-4`" not in api.comments[0][1]


def test_a_lighter_logical_replaces_the_row(board):
    seven = {"slug": "7-1-4", "weight": 7, "witness": list(range(7)), "run": 1, "found": "2026-12-14"}
    three = {**seven, "weight": 3, "witness": X3, "run": 2}
    assert T.merge([seven], [three]) == [three] and T.merge([three], [seven]) == [three]


def test_a_witness_that_does_not_hold_is_kept_and_marked(board):
    api = Api()
    _report(board, refuted=[["codes/7-1-4.json", 3, 4, [0, 1, 2]]])
    _run(board, api)
    body = api.issues[0]["body"]
    assert "**not confirmed**" in body and "delete the entry's line from the `json` block" in body
    # what the text says: without its line the row goes, and the issue with it
    _report(board)
    _run(board, api, 2)
    assert api.issues[0]["state"] == "open"
    api.issues[0]["body"] = "\n".join(line for line in body.splitlines() if not line.startswith("{"))
    _run(board, api, 3)
    assert api.issues[0]["state"] == "closed"


OWNERS = "# mail @nobody\n/verify/ @ann-1 @Bob  # @carol\n/x @o/team a@b.org @ann-1\n/y @dan\n"


def test_a_new_issue_is_assigned_to_the_code_owners_once(board):
    (board / ".github").mkdir()
    (board / ".github" / "CODEOWNERS").write_text(OWNERS)
    api = Api()
    _report(board, refuted=[HIT])
    _run(board, api, 1)
    assert [a["login"] for a in api.issues[0]["assignees"]] == ["Bob", "ann-1", "dan"]
    api.issues[0]["assignees"] = []
    _run(board, api, 2)
    assert api.issues[0]["assignees"] == [], "an owner who left the issue is not put back"


def test_an_owner_who_cannot_be_assigned_costs_neither_the_issue_nor_the_others(board, capsys):
    (board / ".github").mkdir()
    (board / ".github" / "CODEOWNERS").write_text(OWNERS)
    api = Api(unassignable=["ann-1"], broken=["Bob"])
    _report(board, refuted=[HIT])
    _run(board, api)
    assert "`7-1-4`" in api.issues[0]["body"] and api.issues[0]["assignees"] == [{"login": "dan"}]
    out = capsys.readouterr().out
    assert "could not be assigned to Bob" in out and "could not be assigned to ann-1" in out
    assert "opened #1" in out


def test_an_unreadable_code_owners_file_does_not_cost_the_issue(board, capsys):
    api = Api()
    _report(board, refuted=[HIT])
    _run(board, api)
    assert len(api.issues) == 1 and "assigned to nobody" in capsys.readouterr().out


def test_the_side_of_each_kind_of_witness(board):
    doc = json.loads((board / "codes" / "7-1-4.json").read_text())
    assert T.witness_side(doc, X3) == "X"
    assert T.witness_side(doc, [0, 1, 2, 3]) is None, "a stabilizer"
    assert T.witness_side(doc, [0, 1, 99]) is None
    four = {"n": 4, "checks": {"X": [[0, 1, 2, 3]], "Z": [[0, 1], [2, 3]]}, "distance": {"d": 3}}
    assert T.witness_side(four, [0, 1]) == "X" and T.witness_side(four, [0, 2]) == "Z"
    gens = [("XZZXI"[-i:] + "XZZXI"[:-i]) for i in range(4)]
    five = {
        "n": 5,
        "code_type": "stabilizer",
        "checks": {"S": [{p: [q for q, c in enumerate(g) if c == p] for p in "XZ"} for g in gens]},
    }
    assert T.witness_side(five, {"X": [0, 1, 2, 3, 4], "Z": []}) == "Pauli"
    assert T.witness_side(five, five["checks"]["S"][0]) is None
    assert T.witness_side(five, X3) is None


def test_an_issue_somebody_else_opened_is_neither_read_nor_edited(board):
    api = Api()
    api.add(T.TITLE, "not ours", {"login": "someone"})
    _report(board, refuted=[HIT])
    _run(board, api)
    assert api.issues[0]["body"] == "not ours" and len(api.issues) == 2


def test_the_issue_is_found_past_the_first_page(board):
    api = Api()
    _report(board, refuted=[HIT])
    _run(board, api, 1)
    for i in range(150):
        api.add(f"other {i}", "")
    _run(board, api, 2)
    assert len(api.issues) == 151


def test_malformed_rows_in_a_body_or_report_are_not_used(board):
    good = {"slug": "7-1-4", "weight": 3, "witness": X3, "run": 1, "found": "2026-12-14"}
    bad = [
        {**good, "slug": "../../etc/passwd"},
        {**good, "slug": "a`|<img>"},
        {**good, "weight": 2},
        {**good, "weight": True},
        {**good, "witness": [0, 0, 1]},
        {**good, "witness": [-1, 0, 1]},
        {**good, "witness": "xyz"},
        {**good, "found": "@everyone"},
        {**good, "run": "1](http://x)"},
        {k: v for k, v in good.items() if k != "witness"},
        [],
    ]
    assert T.clean_row({**good, "extra": "@x"}) == good
    assert all(T.clean_row(row) is None for row in bad)
    body = "```json\n" + "\n".join(map(json.dumps, [*bad, good])) + "\nnot json\n```\n"
    assert T.read_body(body.replace("\n", "\r\n")) == [good] and T.read_body(None) == []
    _report(board, refuted=[["codes/a|b.json", 3, 4, X3]])
    rows, clean, _ = T.read_reports([str(board / "refute-shard-*.json")], 1, "2026-12-14")
    assert rows == [] and not clean


def test_a_body_stays_under_githubs_limit():
    row = {"weight": 700, "claimed": 800, "side": "X", "witness": list(range(700)), "run": 1, "found": "2026-12-14"}
    rows = [{**row, "slug": f"9999-1-{i}"} for i in range(200)]
    body = T.render(rows, REPO)
    assert len(body) < 65536 and re.search(r"\d+ more do not fit", body)
    assert len(T.read_body(body)) == body.count("| `9999-1-")


def test_an_api_failure_fails_the_job(board):
    def broken(method, path, fields=None):
        raise RuntimeError("503")

    _report(board, refuted=[HIT])
    with pytest.raises(RuntimeError):
        _run(board, broken)


def test_a_dry_run_changes_nothing(board, capsys):
    api = Api()
    _report(board, refuted=[HIT])
    _run(board, api, 1, "--dry-run")
    assert {m for m, _ in api.calls} == {"GET"} and "DRY RUN POST" in capsys.readouterr().out


def test_a_killed_sweep_has_already_written_its_refutation(board):
    """The report is written at the refutation, not only at the end."""
    for slug in ("6-1-4", "5-1-4"):
        _claim(board, slug, 4)
    seen = []

    def refute(doc, seed):
        return (True, 3, X3, 1) if len(seen) == 0 else (False, None, None, 1)

    out = RB.refute_paths(RB.board_paths(str(board)), 1, root=str(board), refute=refute, checkpoint=seen.append)
    assert len(seen) == 1 and seen[0]["refuted"] == [HIT]
    assert not seen[0]["complete"] and seen[0]["unreached"] == ["codes/6-1-4.json", "codes/5-1-4.json"]
    assert out["complete"] and out["stopped_by"] is None


def _workflow_job(name):
    with open(WORKFLOW, encoding="utf-8") as f:
        text = f.read()
    return re.split(r"^  [a-z-]+:\n", text.split(f"\n  {name}:\n", 1)[1], maxsplit=1, flags=re.M)[0]


def test_the_issue_job_runs_whatever_the_other_jobs_did():
    job = _workflow_job("refutations")
    assert "always()" in job and "needs: [refute-board, deep-sweep, summary, frontier-audit]" in job
    # the deep Sisyphus sweep's parts are read with the shards, and counted with them
    assert '"reports/refute-shard-*.json" "reports/refute-deep-*.json"' in job and "SHARDS + DEEP_SHARDS" in job
    assert "issues: write" in job and "contents: write" not in job
    assert "ref: main" in job and "persist-credentials: false" in job
    summary = _workflow_job("summary")
    assert "issues: write" not in summary
    # a failed publication does not skip the coverage tables, the shards' and the deep sweep's
    assert summary.count("if: ${{ !cancelled() }}") == 2
    # the audit waits for no other job, and the issue closes only if it passed
    audit = _workflow_job("frontier-audit")
    assert "board_frontier_audit.py" in audit and "needs:" not in audit and "write" not in audit
    assert "needs.frontier-audit.result == 'success'" in job


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
