"""One board memo per user, for the CLI and the kit alike (issues #7381, #7691).

``verify/qldpc_verify.py`` memoizes the board's structural pass per entry, on
disk, in the directory ``QLDPC_BOARD_CACHE`` names, and when the variable is
unset it uses ``research/candidates/.boardcache`` inside the checkout. The CLI
points it at one per-user directory instead (issue #7381), so only the first
run on a machine pays the cold pass, about 350 s on 4,100 entries. The kit's
own board readers (``prescreen.board_index``, the gate behind
``coordination.py gate``) did not, so a worktree that had just answered
``./qldpc targets`` in two seconds paid the whole pass again in its first
gate, and a run under a 15-minute budget lost most of it there (issue #7740).

``apply_default`` is the one rule, applied by both: a caller's value wins (an
empty value keeps the memo off, which is what the test suite sets), CI is left
alone (verify.yml hands each job the directory it may read), and otherwise the
shared directory is set in this process's environment, which the subprocesses
it starts inherit.
"""

import os

ENV = "QLDPC_BOARD_CACHE"


def shared_dir():
    """Return the per-user memo directory: ``$XDG_CACHE_HOME/qldpc/boardcache``, else ``~/.cache/qldpc/boardcache``."""
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "qldpc", "boardcache")


def apply_default():
    """Point the verifier's memo at the shared directory, unless a caller or CI already chose.

    Returns the directory it set, or None when it left the environment alone.
    """
    if os.environ.get(ENV) is not None or os.environ.get("CI"):
        return None
    path = shared_dir()
    os.environ[ENV] = path
    return path
