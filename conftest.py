"""Import paths for the test suite.

This repo is deliberately not installable (`[tool.uv] package = false`), so
`verify/` and `research/kit/` are plain directories rather than packages and
nothing in them is importable by name. Every test used to open with its own
`sys.path.insert` pair to work around that. pytest imports this file before
collecting anything, so the fix belongs here once instead of in every test.
"""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.abspath(__file__))

for _rel in ("verify", os.path.join("research", "kit"), "research", "cli", "site"):
    _p = os.path.join(ROOT, _rel)
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

# Gitignored staging output, so never present in CI; the test_*.py files here are
# search scripts that collect zero tests but run their search at import, which can
# hang the suite or fail collection outright.
collect_ignore_glob = ["research/candidates", "research/candidates/*"]


@pytest.fixture(autouse=True)
def _no_board_memo(monkeypatch):
    """Keep the on-disk board memo out of every test that did not ask for it.

    `board_reports` gained a disk memo under research/candidates/.boardcache
    (issue #2582). It is keyed on each entry's bytes and on the pinned
    structural verifier, so a hit is what a fresh call would compute, but a
    test suite that reads it is no longer hermetic: whether a given test pays
    for a structural pass would depend on what the developer's last campaign
    left behind, and the tests that count `verify` calls would pass or fail
    on that. CI never has the directory, so this is also what makes a local
    run resemble CI. A test that wants the memo sets the variable itself, or
    asks for `board_memo` below.
    """
    monkeypatch.setenv("QLDPC_BOARD_CACHE", "")


@pytest.fixture(scope="session")
def session_board_memo(tmp_path_factory):
    """Return a board memo directory that starts empty and lasts one pytest session."""
    return str(tmp_path_factory.mktemp("board-memo"))


def _board_reader_files():
    """The test files run_tests.py lists as loading the committed board (BOARD_READERS)."""
    try:
        sys.path.insert(0, ROOT)
        import run_tests

        return set(run_tests.BOARD_READERS)
    except Exception:  # noqa: BLE001 - without the list nothing is warmed and the tests pay as before
        return set()
    finally:
        if sys.path and sys.path[0] == ROOT:
            sys.path.pop(0)


@pytest.fixture(scope="session", autouse=True)
def _warm_board_memo(request, session_board_memo):
    """Pay the structural pass over the committed board once, on every core, before the first board reader.

    The first test in a process that loads the committed board (through the
    site loader, the gate's dedup index, the prescreen index, or a CLI
    command) pays a cold structural pass over every entry, one entry at a
    time: on the hosted runner that was the shard that held the board
    readers running minutes longer than the others (issue #9068). When the
    session collected any file in run_tests.py's BOARD_READERS, this runs
    the same pass once with ``qldpc_verify.board_reports(..., jobs=0)``,
    one process per CPU, whose reports are the serial ones by that
    function's contract. It fills two places: the verifier's in-process
    memo, which every later in-process load of the same codes/ answers
    from whatever QLDPC_BOARD_CACHE says, and the session's own memo
    directory, which the ``board_memo`` fixture hands to the tests (and the
    subprocesses) that ask for it. Both hold what this checkout's verifier
    computed from the bytes on disk in this session, so the hermeticity
    ``_no_board_memo`` keeps is unchanged. ``QLDPC_TEST_WARM_BOARD=0`` turns
    it off.
    """
    if os.environ.get("QLDPC_TEST_WARM_BOARD", "1") == "0":
        return
    readers = _board_reader_files()
    seen = {os.path.relpath(str(item.path), ROOT).replace(os.sep, "/") for item in request.session.items}
    if not readers & seen:
        return
    import qldpc_verify

    saved = os.environ.get("QLDPC_BOARD_CACHE")
    os.environ["QLDPC_BOARD_CACHE"] = session_board_memo
    try:
        qldpc_verify.board_reports(os.path.join(ROOT, "codes"), jobs=0)
    finally:
        if saved is None:
            os.environ.pop("QLDPC_BOARD_CACHE", None)
        else:
            os.environ["QLDPC_BOARD_CACHE"] = saved


@pytest.fixture
def board_memo(_no_board_memo, session_board_memo, monkeypatch):
    """Share one structural pass over the committed board between the tests that ask.

    Several tests check the gate against the real board: they stage one
    candidate and need every committed entry beside it, for dedup and for the
    frontier. Each used to pay for the whole pass, because the in-process
    snapshot holds one board state and is lost to a probe written into
    codes/, to another test's small board, and to every gate started in a
    subprocess. On the hosted runner that was eight passes in a suite run,
    30 of its 39 minutes (issue #5578).

    The directory is new in every session, so what a test reads from it was
    computed in this session, by this checkout's verifier, from the bytes on
    disk: the hermeticity `_no_board_memo` exists for is kept, and a run on a
    developer's machine still resembles CI. The variable is set in the
    environment, so a subprocess the test starts inherits it.

    Ask for this only in a test that leaves the verifier alone. A test that
    replaces `qldpc_verify.verify`, or anything it calls, and then reads a
    board would write the replaced answer here, under the real entry's key,
    for every later test to read. The first half of that is checked when the
    test ends: this fixture is torn down before `monkeypatch` undoes
    anything, so a `verify` the test replaced is still in place and fails
    the test. A function `verify` calls, or a replacement the test put back
    by hand, is not seen; for those the rule is all there is.
    """
    import qldpc_verify

    real = qldpc_verify.verify
    monkeypatch.setenv("QLDPC_BOARD_CACHE", session_board_memo)
    yield session_board_memo
    assert qldpc_verify.verify is real, (
        "a test that holds board_memo replaced qldpc_verify.verify: the session's "
        "board memo may now hold reports the real verifier did not compute"
    )


def pytest_configure(config):
    """Register `board`, the marker for a test that reads the committed data as a whole.

    Most of the suite tests code against fixtures it builds itself, and a pull
    request that changes only data cannot change what those tests do, so
    verify.yml skips the suite for it. A few tests are about the data: they
    walk every entry under codes/, or every certificate under certs/, and say
    whether the board as committed is consistent. A data-only pull request is
    exactly what can fail one of those, and with the suite skipped it merged
    and failed on main instead (#5249, #5250 and #5251 each added a code whose
    family tag verify/test_family_tag_consistency.py rejects; main stayed red
    until #5275). verify.yml now runs `run_tests.py -m board` for such a pull
    request.

    Mark a test `board` when its verdict depends on the committed contents of
    codes/, circuits/, certs/ or repro/ as a set rather than on entries it
    names, and it is cheap enough to run on every submission. A test that
    names the entries it reads needs no marker: the workflow finds it by slug
    (issue #2940). An unmarked test still runs on every push to main.

    Cheap means cheap in a process of its own, which is how the workflow runs
    the marked set: time it with `python run_tests.py -m board --durations=20`.
    The full suite hides the cost of a test that needs the whole board loaded
    and deduplicated, because an earlier test has usually paid for the load
    they share. Such a test takes minutes alone and does not belong here.

    Do not mark a test whose repair lies outside the data: a data-only pull
    request cannot carry it, since check_submission_scope.py refuses one that
    also touches verify/. verify/test_validation_gate.py compares the bytes of
    eleven pinned entries with goldens under verify/fixtures/, so a pull
    request that legitimately corrects one of those entries fails it, and only
    a maintainer's re-pin can turn it green (#4227 with #4288, #4818 with
    #4808, #4967 with #4963). That test stays unmarked; it still runs on main
    and on any pull request that touches code.
    """
    config.addinivalue_line(
        "markers",
        "board: reads the committed codes/, circuits/, certs/ or repro/ tree as a whole; "
        "verify.yml runs these in place of the suite for a data-only pull request",
    )
