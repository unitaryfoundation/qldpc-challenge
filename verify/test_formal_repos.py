"""verify/formal_repos.py: which repositories a formal certificate's build may run from.

A formal certificate records a repository and a shell command, and CI runs
that command from a clone of that repository. certs/ is submission-surface
data, so the list of admitted repositories is what keeps a certificate from
pointing CI at a repository of its own. These tests pin how a recorded
repository is matched against the list; test_replay_formal.py and
test_cert_levels.py pin that the replayer and the gate refuse the others.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import formal_repos  # noqa: E402


@pytest.mark.parametrize(
    "recorded",
    [
        "github.com/vprusso/Lean-QEC",
        "https://github.com/vprusso/Lean-QEC",
        "http://github.com/vprusso/lean-qec/",
        "https://github.com/vprusso/Lean-QEC.git/",
        "git@github.com:vprusso/Lean-QEC.git",
        "ssh://git@github.com/vprusso/Lean-QEC",
        " GitHub.com/Vprusso/Lean-QEC ",
    ],
)
def test_every_spelling_of_an_admitted_repository_names_the_same_key(recorded):
    assert formal_repos.repo_key(recorded) == "vprusso/lean-qec"
    assert formal_repos.problem(recorded) is None


@pytest.mark.parametrize(
    "recorded",
    [
        "github.com/vprusso",  # no repository
        "github.com/vprusso/Lean-QEC/extra",
        "github.com//Lean-QEC",
        "gitlab.com/vprusso/Lean-QEC",
        "github.com.evil.example/vprusso/Lean-QEC",
        "https://user@github.com/vprusso/Lean-QEC",
        "file:///tmp/upstream",
        "/tmp/upstream",
        "",
        None,
    ],
)
def test_anything_that_is_not_a_github_repository_path_has_no_key(recorded):
    assert formal_repos.repo_key(recorded) is None
    assert formal_repos.problem(recorded) is not None


def test_only_the_exact_owner_and_repository_are_matched():
    # a key is parsed, but it is not the key on the list
    assert formal_repos.repo_key("https://github.com/vprusso/Lean-QEC.git.evil") == "vprusso/lean-qec.git.evil"
    assert formal_repos.problem("https://github.com/vprusso/Lean-QEC.git.evil") is not None
    assert formal_repos.problem("https://github.com/vprusso/Lean-QEC-2") is not None


def test_a_repository_off_the_list_is_refused_by_name():
    assert formal_repos.repo_key("https://github.com/someone/else") == "someone/else"
    problem = formal_repos.problem("https://github.com/someone/else")
    assert problem is not None and "verify/formal_repos.py" in problem and "not a repository" in problem


def test_the_list_is_lower_case_owner_slash_repo():
    for entry in formal_repos.FORMAL_REPOS:
        assert entry == entry.lower() and entry.count("/") == 1
        assert entry == formal_repos.repo_key("github.com/" + entry)
