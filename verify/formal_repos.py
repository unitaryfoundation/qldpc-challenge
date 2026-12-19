"""The repositories whose recorded build a formal certificate may have CI run.

A `formal` certificate records `repo`, `commit` and `build`, and
verify/replay_formal.py clones that repository at that commit and runs
`build` through a shell. certs/ is submission-surface data (Tier 0), so on
its own a certificate decides what runs on the project's runners, every week
and in every pull request that touches certs/. This module is the review
point for that decision: a repository is admitted here, by a change under
verify/ (Tier 1, pinned in validator_manifest.json), and never by a
certificate.

An entry is the github.com `owner/repo` of the development, lower-case,
without a scheme or a `.git` suffix. The commit stays the one the
certificate records, has to be a full SHA, and must be reachable from a
branch or tag of that repository (enforced by verify/replay_formal.py, which
never fetches arbitrary SHAs such as `refs/pull/*`). Admitting a repository
trusts every account with push access to it with a shell on the replay runner
at any later commit on its branches or tags; review an addition against the
repository's collaborators (e.g. that it belongs to the certificate's listed
author and its build has been read once). Admitting a repository says its
builds may run in CI; it is not a judgement that its proof is correct, which
is what the review of the certificate is for.
"""

import re

FORMAL_REPOS = (
    "ajwebdevs/qldpc-w6-formal-frontier",
    "drillablehq/qldpc-formal-certs",
    "hirobumii/qldpc-cyclic-xyz-evidence",
    "qectorlab/qldpc-coq-74",
    "vprusso/lean-qec",
)

_SSH_USER = re.compile(r"^(?:ssh://)?git@github\.com[:/]")
_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*://")


def repo_key(repo):
    """Return the github.com `owner/repo` a recorded repo names, or None.

    Accepts the spellings a certificate may carry: `github.com/o/r`,
    `https://github.com/o/r`, `https://github.com/o/r.git/` and
    `git@github.com:o/r`. Anything that does not name a github.com repository
    (another host, a `file://` URL, a bare path) has no key, so it is not on
    the list whatever it says.
    """
    s = str(repo or "").strip().lower().rstrip("/")
    s = _SSH_USER.sub("github.com/", s)
    s = _SCHEME.sub("", s)
    host, sep, path = s.partition("/")
    if not sep or host != "github.com":
        return None
    path = path.rstrip("/").removesuffix(".git")
    parts = path.split("/")
    if len(parts) != 2 or not all(parts):
        return None
    return path


def problem(repo):
    """Return why CI may not run builds recorded for `repo`, or None when it may."""
    key = repo_key(repo)
    if key in FORMAL_REPOS:
        return None
    return (
        f"{repo!r} is not a repository whose builds CI may run; a formal certificate's build is a shell "
        "command, so open an issue or separate Tier 1 PR to request admission in verify/formal_repos.py "
        "first (replay also requires the recorded commit to be reachable from a branch or tag)"
    )
