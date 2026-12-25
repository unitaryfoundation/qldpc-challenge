"""Tests for the watch on scheduled workflows (verify/schedule_watch.py), against a fake GitHub API."""

import datetime as dt
import glob
import json
import os
import re
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)
import schedule_watch as W

REPO = "o/r"
MONDAY = "0 6 * * 1"
NOW = dt.datetime(2026, 12, 22, 21, 17, tzinfo=W.UTC)  # a Tuesday
LAST_WEEK, THIS_WEEK = "2026-12-14T06:28:00Z", "2026-12-21T06:21:00Z"


def at(text):
    return dt.datetime.fromisoformat(text).replace(tzinfo=W.UTC)


class Api:
    """Fake of the REST calls the script makes; ``runs`` maps a file name to its scheduled runs."""

    def __init__(self, runs, changed="2026-10-01T00:00:00Z", states=None):
        self.runs, self.changed, self.states = runs, changed, states or {}
        self.issues, self.comments, self.writes = [], [], []

    def __call__(self, method, path, fields=None):
        if method != "GET":
            return self._write(method, path, fields)
        if path.startswith(f"repos/{REPO}/issues?"):
            return self.issues
        if path.startswith(f"repos/{REPO}/actions/workflows?"):
            known = [n for n in self.runs if self.states.get(n) != "unlisted"]
            return {
                "workflows": [{"path": f".github/workflows/{n}", "state": self.states.get(n, "active")} for n in known]
            }
        if path.startswith(f"repos/{REPO}/commits?"):
            return [{"commit": {"committer": {"date": self.changed}}}]
        if "/jobs?" in path:
            steps = [{"name": "set up", "conclusion": "success"}, {"name": "do | `it`", "conclusion": "failure"}]
            return {
                "jobs": [
                    {"name": "good", "conclusion": "success", "steps": []},
                    {"name": "bad (1)", "conclusion": "failure", "steps": steps},
                ]
            }
        name = re.search(r"/workflows/([^/]+)/runs\?event=schedule", path).group(1)
        runs = self.runs[name]
        if "status=success" in path:
            runs = [r for r in runs if r["conclusion"] == "success"]
        return {"workflow_runs": runs}

    def _write(self, method, path, fields):
        self.writes.append((method, path))
        if path == f"repos/{REPO}/issues":
            self.add(fields["title"], fields["body"])
            return self.issues[-1]
        number = int(re.search(r"/issues/(\d+)", path).group(1))
        if path.endswith("/comments"):
            self.comments.append(fields["body"])
        else:
            self.issues[number - 1].update(fields)
        return {}

    def add(self, title, body, login=W.AUTHOR):
        number = len(self.issues) + 1
        self.issues.append({"number": number, "title": title, "body": body, "state": "open", "user": {"login": login}})


def run(number, created, conclusion="success", status="completed"):
    return {"id": number, "created_at": created, "conclusion": conclusion, "status": status}


def watch(tmp_path, api, now=NOW, cron=MONDAY):
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    for name in api.runs:
        (folder / name).write_text(f'name: x\non:\n  schedule:\n    - cron: "{cron}"   # weekly\njobs:\n')
    (folder / "on-push.yml").write_text("name: y\non:\n  push:\njobs:\n")
    W.main(["--repo", REPO, "--root", str(tmp_path)], api=api, now=now)
    return api


# -- cron -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cron", "now", "due"),
    [
        (MONDAY, "2026-12-22T21:17", "2026-12-21T06:00"),
        (MONDAY, "2026-12-21T06:00", "2026-12-21T06:00"),
        (MONDAY, "2026-12-21T05:59", "2026-12-14T06:00"),
        ("17 21 * * *", "2026-12-22T21:16", "2026-12-21T21:17"),
        ("*/20 8-10 * * *", "2026-12-22T21:16", "2026-12-22T10:40"),
        ("0 0 * * SUN", "2026-12-22T00:00", "2026-12-20T00:00"),
        ("0 0 * * 7", "2026-12-22T00:00", "2026-12-20T00:00"),
        ("30 4 1,15 * *", "2026-12-22T00:00", "2026-12-15T04:30"),
        ("0 0 1 JAN *", "2026-12-22T00:00", "2026-01-01T00:00"),
        # both day fields restricted: either one counts
        ("0 0 13 * 5", "2026-12-14T00:00", "2026-12-13T00:00"),
        ("0 0 13 * 5", "2026-12-12T00:00", "2026-12-11T00:00"),
        ("0 0 29 2 *", "2026-12-22T00:00", "2024-02-29T00:00"),
    ],
)
def test_the_last_time_a_cron_line_named(cron, now, due):
    assert W.last_due(cron, at(now)) == at(due)


@pytest.mark.parametrize(
    "cron", ["", "* * * *", "60 * * * *", "0 0 * * MOONDAY", "@weekly", "5-1 * * * *", "*/0 * * * *"]
)
def test_a_cron_line_it_cannot_read_raises(cron):
    with pytest.raises(ValueError):
        W.last_due(cron, NOW)


def test_every_schedule_in_this_repository_is_read():
    """The list comes from the files: any uncommented cron line there is one that is watched."""
    seen = 0
    for path in glob.glob(os.path.join(_ROOT, ".github", "workflows", "*.y*ml")):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        plain = re.findall(r"^[^#\n]*cron:\s*[\"']([^\"']+)", text, re.M)
        assert W.crons(text) == plain, path
        seen += bool(plain)
    assert seen >= 15


@pytest.mark.parametrize(
    "on",
    [
        "on: {schedule: [{cron: '0 6 * * 1'}]}",
        "on:\n  schedule: [{cron: '0 6 * * 1'}]",
        "on:\n  schedule:\n    - cron: 0 6 * * 1",
        "on:\n  schedule:\n    - cron: '0 6 * * 1'\n    - cron: 0 7 * * 1",
        "on:\n  schedule:\n    - cron: '0 6 * * 1'\n      timezone: Europe/Paris",
        "on:\n  schedule:\n    - {cron: '0 6 * * 1'}",
    ],
)
def test_a_schedule_in_another_form_is_listed_not_passed_over(on):
    with pytest.raises(ValueError):
        W.crons(f"name: x\n{on}\njobs:\n  a:\n")
    verdict, key, _ = W.judge(None, REPO, "a.yml", f"{on}\njobs:\n", {}, [], NOW)
    assert (verdict, key) == ("bad", "unreadable")


def test_a_commented_schedule_and_the_word_alone_are_not_a_schedule():
    assert W.crons("on:\n  # schedule:\n  #   - cron: '0 6 * * 1'\n  push:\njobs:\n") == []
    assert W.crons("on:\n  workflow_dispatch:\n    inputs:\n      a:\n        description: as on schedule\n") == []


# -- the verdict -----------------------------------------------------------------


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", "startup_failure", "action_required"])
def test_a_run_that_did_not_succeed_opens_an_issue(tmp_path, conclusion):
    api = watch(
        tmp_path, Api({"a.yml": [run(2, THIS_WEEK, conclusion), run(1, LAST_WEEK)], "b.yml": [run(3, THIS_WEEK)]})
    )
    (issue,) = api.issues
    assert issue["title"] == W.TITLE
    row = next(line for line in issue["body"].splitlines() if line.startswith("| `a.yml`"))
    assert "actions/runs/2)" in row and f"`{conclusion}`" in row and "last success 2026-12-14" in row
    assert "`bad (1)` at `do  it`" in row and row.count("|") == 3, "a step name cannot break the table"
    assert "b.yml" not in issue["body"]


def test_healthy_workflows_open_nothing(tmp_path):
    assert not watch(tmp_path, Api({"a.yml": [run(1, THIS_WEEK)]})).writes


def test_a_run_that_did_not_start_is_reported_after_the_grace(tmp_path):
    late = at("2026-12-21T11:59")
    assert not watch(tmp_path, Api({"a.yml": [run(1, LAST_WEEK)]}), now=late).writes
    api = watch(tmp_path, Api({"a.yml": [run(1, LAST_WEEK)]}), now=late + dt.timedelta(minutes=1))
    assert "did not start at 2026-12-21 06:00 UTC; the last scheduled run was on 2026-12-14" in api.issues[0]["body"]


def test_a_start_missed_before_the_file_changed_waits_for_the_next(tmp_path):
    new = Api({"a.yml": []}, changed="2026-12-22T09:00:00Z")
    assert not watch(tmp_path, new).writes
    # merged before the last scheduled time and still never run
    api = watch(tmp_path, Api({"a.yml": []}, changed="2026-12-20T09:00:00Z"))
    assert "it has never run on schedule" in api.issues[0]["body"]


def test_a_change_to_the_file_does_not_close_an_open_row(tmp_path):
    api = watch(tmp_path, Api({"a.yml": [run(1, LAST_WEEK)]}))
    api.changed = "2026-12-22T20:00:00Z"
    watch(tmp_path, api)
    assert api.issues[0]["state"] == "open" and "the next scheduled run decides" in api.issues[0]["body"]
    api.runs["a.yml"].insert(0, run(2, "2026-12-28T06:10:00Z"))
    watch(tmp_path, api, now=at("2026-12-28T21:17"))
    assert api.issues[0]["state"] == "closed"


def test_a_run_still_going_leaves_the_one_before_it_standing(tmp_path):
    going = run(2, THIS_WEEK, None, "in_progress")
    soon = at("2026-12-21T12:30")
    api = watch(tmp_path, Api({"a.yml": [going, run(1, LAST_WEEK, "failure")]}), now=soon)
    assert "actions/runs/1)" in api.issues[0]["body"]
    assert not watch(tmp_path, Api({"a.yml": [going, run(1, LAST_WEEK)]}), now=soon).writes
    assert "has not finished" in watch(tmp_path, Api({"a.yml": [going, run(1, LAST_WEEK)]})).issues[0]["body"]


def test_a_schedule_github_switched_off_is_reported_and_one_a_person_did_is_not(tmp_path):
    runs = {"a.yml": [run(1, LAST_WEEK)]}
    api = watch(tmp_path, Api(runs, states={"a.yml": "disabled_inactivity"}))
    assert "`disabled_inactivity`" in api.issues[0]["body"]
    assert not watch(tmp_path, Api(runs, states={"a.yml": "disabled_manually"})).writes
    assert "does not list" in watch(tmp_path, Api(runs, states={"a.yml": "unlisted"})).issues[0]["body"]


def test_a_workflow_that_skips_itself_is_only_printed(tmp_path, capsys):
    assert not watch(tmp_path, Api({"a.yml": [run(1, THIS_WEEK, "skipped")]})).writes
    assert "note  a.yml" in capsys.readouterr().out


# -- one issue, not two ------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(W.OWN_ISSUES))
def test_a_failure_with_an_issue_of_its_own_is_not_repeated(tmp_path, name):
    title, mark = W.OWN_ISSUES[name]
    api = Api({name: [run(12, THIS_WEEK, "failure")]})
    api.add(title, "see " + mark.format(run=12) + " x")
    assert not watch(tmp_path, api).writes
    # rewritten after a later manual run, or closed since: still the same failure
    api.issues[0]["body"] = mark.format(run=13)
    assert not watch(tmp_path, api).writes
    api.issues[0]["state"] = "closed"
    assert not watch(tmp_path, api).writes
    # about an earlier run, or opened by somebody else: it does not speak for this one
    for body, login in ((mark.format(run=11), W.AUTHOR), (mark.format(run=1), W.AUTHOR), (mark.format(run=12), "x")):
        api = Api({name: [run(12, THIS_WEEK, "failure")]})
        api.add(title, body, login)
        assert len(watch(tmp_path, api).issues) == 2


def test_a_workflow_started_by_another_is_not_taken_for_a_scheduled_one(tmp_path):
    """proof-replay-report runs after proof-replay and handles its scheduled runs, with no cron line of its own."""
    text = (
        "name: proof-replay-report\n\non:\n  workflow_run:\n    workflows: [proof-replay]\n    types: [completed]\n\n"
        "jobs:\n  report:\n    if: github.event.workflow_run.event == 'schedule'\n"
    )
    assert W.crons(text) == []
    assert W.judge(None, REPO, "proof-replay-report.yml", text, {}, [], NOW) is None


def test_a_closed_issue_is_not_reused(tmp_path):
    api = Api({"a.yml": [run(1, THIS_WEEK, "failure")]})
    api.add(W.TITLE, "old")
    api.issues[0]["state"] = "closed"
    assert len(watch(tmp_path, api).issues) == 2 and api.issues[0]["body"] == "old"


# -- the issue ----------------------------------------------------------------------


def test_the_issue_is_announced_once_per_problem_and_closed_when_fixed(tmp_path):
    api = Api({"a.yml": [run(1, THIS_WEEK, "failure")], "b.yml": [run(5, THIS_WEEK)]})
    watch(tmp_path, api)
    assert len(api.writes) == 1
    watch(tmp_path, api)
    assert len(api.writes) == 1, "nothing changed, nothing written"
    api.runs["b.yml"][0]["conclusion"] = "cancelled"
    watch(tmp_path, api)
    assert len(api.issues) == 1 and "`b.yml`" in api.comments[0] and "`a.yml`" not in api.comments[0]
    # one is fixed by re-running it, the other by its next run
    api.runs["b.yml"][0]["conclusion"] = "success"
    watch(tmp_path, api)
    assert "b.yml" not in api.issues[0]["body"] and api.issues[0]["state"] == "open"
    api.runs["a.yml"].insert(0, run(2, "2026-12-28T06:10:00Z"))
    api.runs["b.yml"].insert(0, run(6, "2026-12-28T06:10:00Z"))
    watch(tmp_path, api, now=at("2026-12-28T21:17"))
    assert api.issues[0]["state"] == "closed" and len(api.comments) == 2


def test_an_outage_never_closes_the_issue(tmp_path):
    api = watch(tmp_path, Api({"a.yml": [run(1, THIS_WEEK, "failure")]}))

    def broken(method, path, fields=None):
        if "/runs?" in path:
            raise RuntimeError("503")
        return api(method, path, fields)

    before = len(api.writes)
    with pytest.raises(RuntimeError):
        W.main(["--repo", REPO, "--root", str(tmp_path)], api=broken, now=NOW)
    assert len(api.writes) == before


def test_no_workflow_files_is_an_error_not_a_clean_bill(tmp_path):
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    with pytest.raises(RuntimeError):
        W.main(["--repo", REPO, "--root", str(tmp_path)], api=Api({}), now=NOW)


def test_a_damaged_state_line_is_ignored():
    assert W.read_state("<!-- schedule-watch: {broken} -->") == {} and W.read_state(None) == {}
    state = json.dumps({"a.yml": "run 1", "b.yml": 3})
    assert W.read_state(f"x\r\n<!-- schedule-watch: {state} -->\r\n") == {"a.yml": "run 1"}


# -- the workflow --------------------------------------------------------------------


def test_the_workflow_holds_no_more_than_it_needs():
    with open(os.path.join(_ROOT, ".github", "workflows", "schedule-watch.yml"), encoding="utf-8") as f:
        text = f.read()
    code = re.sub(r"#.*", "", text)
    assert re.findall(r"^\s+(\w+): write", code, re.M) == ["issues"]
    assert "pull_request" not in code and "workflow_run" not in code and "secrets." not in code
    assert "github.ref == 'refs/heads/main'" in code and "persist-credentials: false" in code
    assert re.findall(r"^\s+run: (.*)$", code, re.M) == [
        'python3 -I verify/schedule_watch.py --repo "$GITHUB_REPOSITORY"'
    ]
    assert re.findall(r"uses: (\S+?)@", code) == ["actions/checkout"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
