"""One issue for every scheduled workflow whose latest run failed or did not start.

A scheduled run that fails turns nothing red that anyone looks at. Seven weekly
runs of verify.yml in a row were cancelled at the end of 2026, proof-replay had
no good run for over two months, and refute-weekly failed twice before anyone
noticed. This runs once a day (schedule-watch.yml), reads the state of each
workflow that has a cron line, and keeps one issue: opened when something is
wrong, edited in place, given a comment for each new problem (an edit notifies
nobody), closed when nothing is left.

The workflows come from the files, so a new one is covered without a change
here. A cron line this cannot read is itself listed, not passed over.

What counts as a problem, per workflow:

* its latest finished scheduled run ended in anything but success. A run still
  going leaves the one before it standing, up to a day;
* no scheduled run started after the last time its cron named. GitHub starts
  them late (an hour is common, and it may drop one under load), so a start is
  missed only after GRACE_HOURS;
* GitHub switched its schedule off for inactivity, or does not know the file.

What does not:

* a manual run, good or bad: it can be given a smaller job than the schedule.
  Re-running the failed scheduled run does count, since it is the same run;
* a skipped run, which is a workflow declining to run (layouts-weekly waits for
  a setting), and a workflow a person switched off. Both are only printed;
* a start missed before the file last changed: the next one decides. A workflow
  already listed stays listed until then;
* a failure that already has an issue of its own (OWN_ISSUES).

It needs the standard library and `gh`, and a token that can read actions and
write issues. If a request fails the script fails and leaves the issue as it
was, so an outage never closes it.

Usage:
  python verify/schedule_watch.py --repo OWNER/NAME [--root DIR] [--dry-run]
"""

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TITLE = "Scheduled workflows that failed or did not start"
AUTHOR = "github-actions[bot]"
GRACE_HOURS = 6
MAX_RUN_HOURS = 24
# Workflows that report a failure in an issue of their own: its title, and how
# its body names the run it speaks for.
OWN_ISSUES = {
    "proof-replay.yml": ("The weekly proof replay did not verify every certificate", "/actions/runs/{run}"),
    "verify.yml": ("The weekly full verify run on main did not succeed", "/actions/runs/{run}"),
    "refute-weekly.yml": (
        "Weekly refutation: board entries with a logical lighter than the claimed distance",
        "<!-- accounts-for-run: {run} -->",
    ),
}
STATE = re.compile(r"^<!-- schedule-watch: (\{.*\}) -->$", re.M)
UTC = dt.timezone.utc


# -- cron -----------------------------------------------------------------------

FIELDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
NAMES = (
    {},
    {},
    {},
    {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())},
    {d: i for i, d in enumerate("SUN MON TUE WED THU FRI SAT".split())},
)


def _field(text, low, high, names):
    out = set()
    for part in text.split(","):
        m = re.fullmatch(r"(\*|\w+)(?:-(\w+))?(?:/(\d+))?", part)
        if not m:
            raise ValueError(f"cannot read cron field {text!r}")
        first, last, step = m.groups()

        def number(s):
            return names[s.upper()] if s.upper() in names else int(s)

        if first == "*":
            if last:
                raise ValueError(f"cannot read cron field {text!r}")
            a, b = low, high
        else:
            a = number(first)
            b = number(last) if last else (high if step else a)
        if not low <= a <= b <= high or step == "0":
            raise ValueError(f"cron field out of range {text!r}")
        out.update(range(a, b + 1, int(step or 1)))
    return out


def parse_cron(text):
    """Return the five sets of a cron line, and whether both day fields are restricted."""
    parts = text.split()
    if len(parts) != 5:
        raise ValueError(f"cannot read cron line {text!r}")
    sets = [_field(p, *lim, names) for p, lim, names in zip(parts, FIELDS, NAMES)]
    sets[4] = {d % 7 for d in sets[4]}
    # cron: with both day fields restricted, a day that matches either one counts
    either = not parts[2].startswith("*") and not parts[4].startswith("*")
    return (*sets, either)


def last_due(text, now):
    """Return the latest time at or before ``now`` that the cron line names."""
    minutes, hours, days, months, weekdays, either = parse_cron(text)
    for back in range(366 * 8 + 2):  # 29 February can be eight years apart
        day = now.date() - dt.timedelta(days=back)
        in_month, in_week = day.day in days, day.isoweekday() % 7 in weekdays
        if day.month not in months or not (in_month or in_week if either else in_month and in_week):
            continue
        for h in sorted(hours, reverse=True):
            for m in sorted(minutes, reverse=True):
                at = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=UTC)
                if at <= now:
                    return at
    raise ValueError(f"cron line {text!r} never comes due")


def crons(text):
    """Return the cron lines of a workflow file, ``[]`` when it has no schedule.

    Raises ValueError on a schedule written in a form this does not read, a
    timezone included, so no schedule is passed over in silence.
    """
    # a hash starts a comment at the line's start or after a space
    lines = [re.sub(r"(^|\s)#.*$", "", line).rstrip() for line in text.splitlines()]
    top = next((i for i, line in enumerate(lines) if re.match(r"""(on|"on"|'on')\s*:""", line)), None)
    if top is None:
        raise ValueError("no `on:` block found")
    block = [lines[top].split(":", 1)[1]]
    for line in lines[top + 1 :]:
        if line and not line.startswith((" ", "-")):
            break
        block.append(line)
    # every line that uses one of these words as a key, however it is written
    keyed = [line for line in block if re.search(r"""(^|[\s{,])["']?(schedule|cron|timezone)["']?\s*:""", line)]
    if not keyed:
        return []
    found = [m.group(2) for m in (re.fullmatch(r"""\s*-\s+cron:\s*(["'])(.*)\1""", line) for line in keyed) if m]
    if not found or len(keyed) != len(found) + 1 or not any(re.fullmatch(r"\s+schedule:", line) for line in keyed):
        raise ValueError("the schedule is written in a form this script does not read")
    for line in found:
        parse_cron(line)
    return found


# -- GitHub ----------------------------------------------------------------------


def gh_api(method, path, fields=None, tries=3):
    """Call the GitHub REST API with the job's token; only reads are retried."""
    cmd = ["gh", "api", "--method", method, path]
    if fields is not None:
        cmd += ["--input", "-"]
    text = None if fields is None else json.dumps(fields)
    for attempt in range(tries if method == "GET" else 1):
        if attempt:
            time.sleep(10 * attempt)
        out = subprocess.run(cmd, input=text, capture_output=True, text=True, check=False)
        if out.returncode == 0:
            return json.loads(out.stdout) if out.stdout.strip() else None
    raise RuntimeError(f"gh api {method} {path}: {out.stderr.strip()[:500]}")


def pages(api, path, key=None):
    """Return every item of a paged listing."""
    out, page = [], 1
    while True:
        got = api("GET", f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
        got = got[key] if key else got
        out += got
        if len(got) < 100:
            return out
        page += 1


def when(stamp):
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def span(text):
    """Return ``text`` as a code span, in which GitHub renders no markup, mention or link."""
    return "`" + (re.sub(r"[\x00-\x1f\x7f`|]", "", str(text)).strip()[:120] or "?") + "`"


# -- the verdict ------------------------------------------------------------------


def _failed_jobs(api, repo, run):
    bad = [
        j
        for j in pages(api, f"repos/{repo}/actions/runs/{run}/jobs?filter=latest", "jobs")
        if j["conclusion"] not in ("success", "skipped", "neutral", None)
    ]
    out = []
    for job in bad[:6]:
        step = next((s for s in job.get("steps") or [] if s["conclusion"] not in ("success", "skipped", None)), None)
        out.append(span(job["name"]) + (f" at {span(step['name'])}" if step else ""))
    if len(bad) > 6:
        out.append(f"{len(bad) - 6} more jobs")
    return ", ".join(out)


def _own_issue(issues, name, run):
    """Return the number of the workflow's own issue when it speaks for ``run``, or None.

    It does when it names this run or a later one: such an issue is rewritten
    after each run, manual ones included. A closed one counts too, because its
    last body still names the failure that it reported and that was settled.
    """
    if name not in OWN_ISSUES:
        return None
    title, mark = OWN_ISSUES[name]
    named = re.escape(mark).replace(re.escape("{run}"), r"(\d+)")
    for issue in issues:
        if issue["title"] == title and any(int(n) >= run for n in re.findall(named, issue["body"] or "")):
            return issue["number"]
    return None


def judge(api, repo, name, text, states, issues, now):
    """Return ``(verdict, key, detail)`` for one workflow file.

    ``verdict`` is ok, bad, wait (nothing can be said until the next scheduled
    run) or note (printed, never alerted). ``key`` names the problem, so that
    the same one is announced once.
    """
    try:
        lines = crons(text)
        if not lines:
            return None
        due = max(last_due(line, now - dt.timedelta(hours=GRACE_HOURS)) for line in lines)
    except ValueError as e:
        return "bad", "unreadable", f"its schedule cannot be checked: {e}"
    state = states.get(f".github/workflows/{name}")
    if state == "disabled_manually":
        return "note", "", "switched off by a person"
    if state not in ("active", None):
        return "bad", state, f"GitHub has switched it off ({span(state)}); re-enable it on its Actions page"

    base = f"repos/{repo}/actions/workflows/{name}/runs?event=schedule"
    runs = [] if state is None else api("GET", f"{base}&per_page=20")["workflow_runs"]
    runs = sorted(runs, key=lambda r: r["created_at"], reverse=True)
    if not runs or when(runs[0]["created_at"]) < due:
        changed = api("GET", f"repos/{repo}/commits?path=.github/workflows/{name}&per_page=1")
        if not changed or when(changed[0]["commit"]["committer"]["date"]) > due:
            return "wait", "", "the file changed after its last scheduled time; the next scheduled run decides"
        if state is None:
            return "bad", "unknown", "GitHub does not list this workflow, so its schedule never runs"
        last = f"the last scheduled run was on {runs[0]['created_at'][:10]}" if runs else "it has never run on schedule"
        return "bad", f"missed {due:%Y-%m-%dT%H:%M}", f"did not start at {due:%Y-%m-%d %H:%M} UTC; {last}"

    for run in runs:
        link = f"[run {run['id']}](https://github.com/{repo}/actions/runs/{run['id']})"
        if run["status"] != "completed":
            if now - when(run["created_at"]) > dt.timedelta(hours=MAX_RUN_HOURS):
                return "bad", f"stuck {run['id']}", f"{link} started on {run['created_at'][:10]} and has not finished"
            continue
        if run["conclusion"] in ("success", "neutral"):
            return "ok", "", ""
        if run["conclusion"] == "skipped":
            return "note", "", "its scheduled run skipped every job"
        own = _own_issue(issues, name, run["id"])
        if own:
            return "note", "", f"{run['conclusion']} on {run['created_at'][:10]}, reported in #{own}"
        good = api("GET", f"{base}&status=success&per_page=1")["workflow_runs"]
        since = f"last success {good[0]['created_at'][:10]}" if good else "no successful scheduled run on record"
        jobs = _failed_jobs(api, repo, run["id"])
        detail = f"{link} of {run['created_at'][:10]}: {span(run['conclusion'])}"
        return "bad", f"run {run['id']}", detail + (f" in {jobs}" if jobs else "") + f"; {since}"
    return "wait", "", "its first scheduled run has not finished"


def survey(api, repo, root, issues, now):
    """Return ``{file name: (verdict, key, detail)}`` for every workflow with a schedule."""
    listed = pages(api, f"repos/{repo}/actions/workflows", "workflows")
    states = {w["path"]: w["state"] for w in listed}
    folder = os.path.join(root, ".github", "workflows")
    out = {}
    for name in sorted(os.listdir(folder)):
        if not re.fullmatch(r"[\w.-]+\.ya?ml", name):
            continue
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            verdict = judge(api, repo, name, f.read(), states, issues, now)
        if verdict:
            out[name] = verdict
    if not out:
        raise RuntimeError(f"no scheduled workflow found under {folder}")
    return out


# -- the issue --------------------------------------------------------------------


def read_state(body):
    """Return ``{file name: problem key}`` from an issue body this script wrote."""
    m = STATE.search((body or "").replace("\r\n", "\n"))
    try:
        state = json.loads(m.group(1)) if m else {}
    except ValueError:
        return {}
    return {k: v for k, v in state.items() if isinstance(v, str)}


def render(problems):
    """Return the issue body for ``{file name: (key, detail)}``."""
    lines = [
        "These workflows run on a schedule, and their latest scheduled run failed, was cancelled or timed out, or "
        "did not start. What they check has not been checked since the last success.",
        "",
        "| workflow | problem |",
        "|---|---|",
        *(f"| {span(name)} | {detail} |" for name, (_, detail) in problems.items()),
        "",
        "A row goes when a scheduled run succeeds. After a fix, re-running the failed run also clears it if the fix "
        "does not need newer code, because a re-run uses the old commit; otherwise wait for the next scheduled run. "
        "A manual run does not clear a row, since it can be given less to do. The issue closes itself when no row "
        "is left. Written once a day by `verify/schedule_watch.py`.",
        "",
        "<!-- schedule-watch: " + json.dumps({n: k for n, (k, _) in problems.items()}, sort_keys=True) + " -->",
    ]
    return "\n".join(lines) + "\n"


def update_issue(api, repo, verdicts, issues):
    """Open, edit or close the issue; return a line saying what was done."""
    issue = next((i for i in issues if i["title"] == TITLE and i["state"] == "open"), None)
    old = read_state(issue["body"]) if issue else {}
    problems = {}
    for name, (verdict, key, detail) in verdicts.items():
        if verdict == "bad":
            problems[name] = (key, detail)
        elif verdict == "wait" and name in old:
            problems[name] = (old[name], detail)
    if not problems:
        if not issue:
            return "nothing to report and no open issue"
        number = issue["number"]
        say = "Every scheduled workflow is in order again; closing."
        api("POST", f"repos/{repo}/issues/{number}/comments", {"body": say})
        api("PATCH", f"repos/{repo}/issues/{number}", {"state": "closed"})
        return f"closed #{number}"
    body = render(problems)
    if not issue:
        made = api("POST", f"repos/{repo}/issues", {"title": TITLE, "body": body})
        return f"opened #{made['number']}: {', '.join(problems)}"
    number = issue["number"]
    fresh = [name for name, (key, _) in problems.items() if old.get(name) != key]
    if (issue["body"] or "").replace("\r\n", "\n").strip() != body.strip():
        api("PATCH", f"repos/{repo}/issues/{number}", {"body": body})
    if fresh:
        say = "New since the last update:\n" + "\n".join(f"- {span(n)}: {problems[n][1]}" for n in fresh)
        api("POST", f"repos/{repo}/issues/{number}/comments", {"body": say})
    return f"#{number} lists {', '.join(problems)}; {len(fresh)} new"


def main(argv=None, api=gh_api, now=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--dry-run", action="store_true", help="read everything, print each change and make none")
    a = ap.parse_args(argv)
    if a.dry_run:
        real = api

        def api(method, path, fields=None):
            if method == "GET":
                return real(method, path)
            print(f"DRY RUN {method} {path}\n{(fields or {}).get('body', fields)}\n")
            return {"number": 0}

    # the creator filter is applied by GitHub; the login is checked here as well
    issues = [
        i
        for i in pages(api, f"repos/{a.repo}/issues?state=all&creator=github-actions%5Bbot%5D")
        if i["user"]["login"] == AUTHOR and "pull_request" not in i
    ]
    verdicts = survey(api, a.repo, a.root, issues, now or dt.datetime.now(UTC))
    lines = [f"{verdict:4}  {name}: {detail or 'in order'}" for name, (verdict, _, detail) in verdicts.items()]
    print("\n".join(lines))
    print(update_issue(api, a.repo, verdicts, issues))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("\n".join(f"- {line}" for line in lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
