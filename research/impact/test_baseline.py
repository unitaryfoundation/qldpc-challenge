"""Tests for research/impact/baseline.py, on made-up accounts and a throwaway repository."""

import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import baseline  # noqa: E402


def pull(sha, month, account, association="CONTRIBUTOR", kind="User"):
    return {"sha": sha, "merged": f"{month}-05T00:00:00Z", "account": account, "type": kind, "association": association}


PULLS = [
    pull("a", "2026-01", "outside-one"),
    pull("b", "2026-02", "outside-one"),
    pull("c", "2026-02", "outside-two"),
    pull("d", "2026-02", "staff", "MEMBER"),
    pull("e", "2026-02", "Owner-Two"),
    pull("f", "2026-02", "helper[bot]", kind="Bot"),
    pull("g", "2026-02", None),
]


def test_external_excludes_members_code_owners_bots_and_deleted_accounts():
    owners = baseline.code_owners("# @not-an-owner\n/verify/ @owner-two @someone\n")
    assert owners == {"owner-two", "someone"}
    assert baseline.split_accounts(PULLS, owners) == ({"outside-one", "outside-two"}, {"staff", "Owner-Two"})


def test_cohorts_split_new_from_returning():
    months = baseline.cohorts(PULLS, {"outside-one", "outside-two"})
    assert months == {"2026-01": (1, 1, 0), "2026-02": (2, 1, 1)}


@pytest.mark.parametrize(
    "added, removed, expected",
    [
        (["codes/72-12-6.json"], [], (1, 0, 0, 0)),
        (["codes/72-12-5.json"], ["codes/72-12-6-b.json"], (0, 1, 0, 0)),
        (["codes/72-12-6-b.json"], ["codes/72-12-6.json"], (0, 0, 1, 0)),
        (["codes/72-12-6.json"], ["codes/90-8-10.json"], (1, 0, 0, 1)),
        ([], ["codes/old-name.json"], (0, 0, 0, 1)),
    ],
)
def test_classify(added, removed, expected):
    assert baseline.classify(added, removed) == expected


def test_period_applies_to_every_event_and_the_report_names_nobody():
    changes = [
        ("old", "2025-01-01", ["codes/9-1-3.json"], []),  # no pull request, before the period
        ("a", "2026-01-05", ["codes/72-12-6.json"], []),
        ("d", "2026-02-05", ["codes/72-12-5.json"], ["codes/72-12-6.json"]),
    ]
    external, core = {"outside-one", "outside-two"}, {"staff", "Owner-Two"}
    figures = baseline.summarise(PULLS, changes, external, core, "2025-06-01")
    assert dict(figures["merged"]) == {"external": 3, "core": 2, "other": 2}
    assert (figures["active"], figures["repeat"], figures["single"], figures["top"]) == (2, 1, 1, [2, 1])
    assert sum(figures["events"]["new"].values()) == 1
    assert figures["events"]["lowered"]["core"] == 1
    board = ({"CSS": 1, "stabilizer": 0}, {"CSS": 1, "stabilizer": 0})
    months = baseline.cohorts(PULLS, external)
    text = baseline.render("2026-02-28", "0" * 40, "2025-06-01", "2026-01-05", figures, months, *board)
    assert not [p["account"] for p in PULLS if p["account"] and p["account"] in text]
    assert text.count("not measured") >= 5


def test_read_history_follows_the_first_parent_chain(tmp_path):
    def git(*args):
        who = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false")
        subprocess.run(["git", "-C", str(tmp_path), *who, *args], check=True, capture_output=True)

    git("init", "-b", "main")
    (tmp_path / "codes").mkdir()
    (tmp_path / "codes/72-12-6.json").write_text("{}")
    git("add", "-A")
    git("commit", "-m", "one")
    git("checkout", "-b", "side")
    git("mv", "codes/72-12-6.json", "codes/72-12-5.json")
    git("commit", "-m", "two")
    git("checkout", "main")
    git("merge", "--no-ff", "-m", "merge", "side")
    chain, changes = baseline.read_history(str(tmp_path), "main")
    assert len(chain) == 2
    assert [c[2:] for c in changes] == [
        (["codes/72-12-6.json"], []),
        (["codes/72-12-5.json"], ["codes/72-12-6.json"]),
    ]
