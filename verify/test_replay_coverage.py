"""The weekly replay's coverage: nothing unverified may pass, and all of it shows.

uv run pytest verify/test_replay_coverage.py
"""

import json
import os
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import replay_coverage as C  # noqa: E402
import replay_proofs as R  # noqa: E402

EXPECTED = {("a", "X"): "h1", ("a", "Z"): "h2", ("b", "X"): "h3"}


def _unit(slug, side, sha, outcome="verified", **kw):
    return {"slug": slug, "side": side, "cnf_sha256": sha, "outcome": outcome, "secs": 60} | kw


def _shard(*units, commit="c", shard="0/2"):
    return {"commit": commit, "shard": shard, "units": list(units)}


def _outcomes(shards):
    return {(u["slug"], u["side"]): u["outcome"] for u in C.merge(EXPECTED, shards, "c")}


def test_the_two_scripts_agree_on_the_outcomes():
    assert (C.VERIFIED, C.CONTRADICTED) == (R.VERIFIED, R.CONTRADICTED)
    assert "not_reported" not in R.UNFINISHED


def test_a_complete_run_is_verified():
    got = _outcomes([_shard(_unit("a", "X", "h1"), _unit("b", "X", "h3")), _shard(_unit("a", "Z", "h2"))])
    assert got == dict.fromkeys(EXPECTED, "verified")


@pytest.mark.parametrize(
    "second",
    [
        [],  # the shard left no report
        [_shard()],  # it reported nothing
        [_shard(_unit("a", "Z", "h2"), commit="other")],
        [_shard(_unit("a", "Z", "another formula"))],
        [_shard(_unit("a", "Z", "h2")), _shard(_unit("a", "Z", "h2"))],
    ],
)
def test_what_no_shard_vouches_for_is_not_verified(second):
    got = _outcomes([_shard(_unit("a", "X", "h1"), _unit("b", "X", "h3")), *second])
    assert got == {("a", "X"): "verified", ("a", "Z"): "not_reported", ("b", "X"): "verified"}


def test_a_contradiction_survives_a_second_report_that_verified():
    shards = [_shard(_unit("a", "Z", "h2")), _shard(_unit("a", "Z", "h2", "satisfiable"))]
    assert _outcomes(shards)["a", "Z"] == "satisfiable"


def test_a_side_the_tree_does_not_have_is_shown():
    assert _outcomes([_shard(_unit("gone", "X", "h9"))])["gone", "X"] == "not_reported"


def _merge(tmp_path, monkeypatch, capsys, outcome):
    cert = {"d": 3, "sides": {}, "verification": {"cnf_sha256": "X=h1;Z=h2"}}
    monkeypatch.setattr(R, "replayable", lambda: {"a": cert})
    reports = tmp_path / "reports" / "replay-shard-0"
    reports.mkdir(parents=True)
    doc = _shard(_unit("a", "X", "h1", secs=18000), _unit("a", "Z", "h2", outcome, detail="why"))
    (reports / "replay-0.json").write_text(json.dumps(doc))
    out = tmp_path / "coverage.json"
    rc = C.main(["merge", "--reports", str(tmp_path / "reports"), "--out", str(out), "--commit", "c"])
    return rc, json.loads(out.read_text()), capsys.readouterr()


@pytest.mark.parametrize("outcome", [*R.CONTRADICTED, *R.UNFINISHED])
def test_merge_fails_on_anything_but_verified(tmp_path, monkeypatch, capsys, outcome):
    rc, doc, printed = _merge(tmp_path, monkeypatch, capsys, outcome)
    assert rc == 1
    assert [u["outcome"] for u in doc["units"]] == ["verified", outcome]
    assert f"- `a` Z: `{outcome}` why" in printed.out


def test_merge_passes_a_complete_run_and_warns_of_a_crowded_shard(tmp_path, monkeypatch, capsys):
    rc, doc, printed = _merge(tmp_path, monkeypatch, capsys, "verified")
    assert rc == 0 and doc["commit"] == "c"
    assert "2 of 2 sides verified" in printed.out
    assert "::warning" in printed.err and "301 of 330 minutes" in printed.err


def test_merge_without_any_report_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "replayable", dict)
    args = ["merge", "--reports", str(tmp_path / "none"), "--out", str(tmp_path / "c.json"), "--commit", "c"]
    assert C.main(args) == 1


def _doc(date, *units):
    return {"commit": "c", "date": date, "units": list(units)}


OLD = _doc("2026-12-28", _unit("a", "X", "h1"), _unit("b", "X", "before the certificate changed"))
NEW = _doc("2027-01-04", _unit("a", "X", "h1", "check_timeout"), _unit("b", "X", "h3", "hash_mismatch"))


def test_the_issue_separates_contradicted_from_unfinished_and_dates_both():
    body = C.issue_body([OLD, NEW], NEW, "URL", "failure")
    against, open_ = body.split("## No answer: 1")
    assert "## Contradicted: 1" in against
    # A replay of another formula says nothing about the certificate there is now.
    assert "| `b` X | `hash_mismatch` | in no run since 2026-12-28 |" in against
    assert "| `a` X | `check_timeout` | 2026-12-28 |" in open_


def test_the_issue_lists_the_longest_wait_first_and_stays_under_the_limit():
    many = [_unit(f"s{i:04d}", "X", f"h{i}", "unopened") for i in range(3000)]
    old = _doc("2026-12-28", *[u | {"outcome": "verified"} for u in many[1:]])
    body = C.issue_body([old, _doc("2027-01-04", *many)], _doc("2027-01-04", *many), "URL", "failure")
    rows = [line for line in body.splitlines() if line.startswith("| `s")]
    assert rows[0] == "| `s0000` X | `unopened` | in no run since 2026-12-28 |"
    assert len(rows) == C.MAX_ROWS and f"and {3000 - C.MAX_ROWS} more" in body
    assert len(body) < 60000


def test_the_issue_says_when_a_run_left_no_coverage():
    body = C.issue_body([OLD, NEW], None, "URL", "cancelled")
    assert "left no coverage file" in body and "from the run of 2027-01-04" in body
    assert "No earlier run left one either" in C.issue_body([], None, "URL", "cancelled")


def test_only_a_successful_complete_run_closes_the_issue():
    done = _doc("2027-01-11", _unit("a", "X", "h1"))
    assert C.issue_body([done], done, "URL", "success") is None
    assert C.issue_body([done], done, "URL", "failure") is not None
    assert C.issue_body([NEW], NEW, "URL", "success") is not None


GH = r"""#!/usr/bin/env python3
import json, os, shutil, sys
a, d = sys.argv[1:], os.environ["FAKE"]
with open(d + "/calls", "a") as f:
    f.write(" ".join(a[:3]) + "\n")
if a[0] == "api":
    print(open(d + "/runs").read(), end="")
elif a[:2] == ["run", "download"]:
    src = f"{d}/{a[2]}.json"
    if not os.path.exists(src):
        sys.exit("no artifact matches any of the names or patterns provided")
    out = a[a.index("--dir") + 1]
    os.makedirs(out)
    shutil.copy(src, out + "/coverage.json")
elif a[:2] == ["issue", "list"]:
    print(open(d + "/issue").read(), end="")
elif "--body-file" in a:
    shutil.copy(a[a.index("--body-file") + 1], d + "/body")
"""


@pytest.mark.parametrize(
    ("run", "conclusion", "issue", "calls"),
    [
        ("2", "failure", "", ["issue create --repo"]),
        ("2", "failure", "7\n", ["issue edit 7", "issue comment 7"]),
        ("9", "cancelled", "", ["issue create --repo"]),
        ("3", "success", "7\n", ["issue close 7"]),
        ("3", "success", "", []),
    ],
)
def test_the_report_script_keeps_one_issue(tmp_path, run, conclusion, issue, calls):
    fake, bin_dir = tmp_path / "fake", tmp_path / "bin"
    fake.mkdir()
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(GH)
    (bin_dir / "gh").chmod(0o755)
    (fake / "runs").write_text(f"{run}\n2\n1\n0\n")
    (fake / "issue").write_text(issue)
    (fake / "1.json").write_text(json.dumps(OLD))
    (fake / "2.json").write_text(json.dumps(NEW))
    (fake / "3.json").write_text(json.dumps(_doc("2027-01-11", _unit("a", "X", "h1"))))
    env = os.environ | {"FAKE": str(fake), "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    env |= {"GH_TOKEN": "t", "REPO": "o/r", "RUN_ID": run, "RUN_URL": "URL", "CONCLUSION": conclusion}
    script = os.path.join(_HERE, "ci_replay_report.sh")
    r = subprocess.run(["bash", script], env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    done = (fake / "calls").read_text().splitlines()
    assert [c for c in done if c.startswith("issue") and "list" not in c] == calls
    if conclusion != "success":
        assert "| `a` X | `check_timeout` | 2026-12-28 |" in (fake / "body").read_text()
