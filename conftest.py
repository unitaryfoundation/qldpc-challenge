"""Import paths for the test suite.

This repo is deliberately not installable (`[tool.uv] package = false`), so
`verify/` and `research/kit/` are plain directories rather than packages and
nothing in them is importable by name. Every test used to open with its own
`sys.path.insert` pair to work around that. pytest imports this file before
collecting anything, so the fix belongs here once instead of in every test.
"""

import os
import re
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


# A push to main that changed only data runs three sets of tests: every test of
# run_tests.py's BOARD_READERS files, every test marked `board` or `fullboard`,
# and every test file that names a changed entry, which
# verify/ci_detect_changes.sh finds by grep (issue #17381). The hooks below fail
# any other test that reads the committed data, on every run of the suite, so a
# new test of that kind cannot be left out of main without a word. An audit
# hook notes each file opened for reading and each directory listed. Reads by a
# process the test starts, by git, or by native code are not seen. Nor is data
# a test gets from a process-level cache that an earlier test filled, such as
# the board index in research/kit/prescreen.py: mark such a test by hand.
_DATA_DIRS = ("codes", "circuits", "notes", "fieldnotes", "repro", "certs")
_data_watch = {"on": False, "installed": False, "reads": [], "modules": {}}
_ENTRY_PATH = re.compile(
    r"(?:codes/(.+)\.json|circuits/([^/]+)(?:/.*)?|certs/(?:.*/)?([^/]+)\.json|repro/([^/]+)\.json)$"
)
_SELECTABLE = re.compile(r"(research|verify|site|cli)/([A-Za-z0-9_]+/)*test_[A-Za-z0-9_.]+\.py")
_GOLDENS = os.path.join(ROOT, "verify", "fixtures", "validation_gate", "golden")


def _note_data_read(event, args):
    if not _data_watch["on"] or event not in ("open", "os.listdir", "os.scandir"):
        return
    if event == "open":
        _, mode, flags = args
        writes = mode[:1] in "wxa" if isinstance(mode, str) else (flags or 0) & (os.O_WRONLY | os.O_CREAT)
        if writes:
            return
    try:
        path = os.path.abspath(os.fsdecode(args[0]))
    except (TypeError, ValueError):  # a file descriptor, or no path
        return
    rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
    top = rel.split("/", 1)[0]
    # rmtree opens a subdirectory by its bare name, relative to a descriptor
    if top in _DATA_DIRS and not (event == "open" and rel == top):
        _data_watch["reads"].append(rel)


def _found_by_name(test_file, path):
    """Report whether a change to `path` makes ci_detect_changes.sh select `test_file`."""
    entry = _ENTRY_PATH.match(path)
    if not entry or not _SELECTABLE.fullmatch(test_file):
        return False
    slug = next(g for g in entry.groups() if g)
    if test_file == "verify/test_validation_gate.py" and os.path.isfile(os.path.join(_GOLDENS, f"{slug}.json")):
        return True
    with open(os.path.join(ROOT, test_file), encoding="utf-8") as f:
        source = f.read()
    spellings = (slug, slug.replace("-", ","))
    return any(s in source and re.search(rf"(?<!\w){re.escape(s)}(?!\w)", source) for s in spellings)


def _watch(on):
    if on and not _data_watch["installed"]:
        sys.addaudithook(_note_data_read)  # it cannot be removed, so it is installed once
        _data_watch["installed"] = True
    if on:
        _data_watch["reads"].clear()
    _data_watch["on"] = on


def _missed_read(test_file):
    """Return the first noted read of a path whose change alone would not select `test_file`."""
    _data_watch["on"] = False
    return next((p for p in dict.fromkeys(_data_watch["reads"]) if not _found_by_name(test_file, p)), None)


def _test_file(node):
    return os.path.relpath(str(node.path), ROOT).replace(os.sep, "/")


def _runs_on_data(item):
    return bool(item.get_closest_marker("board") or item.get_closest_marker("fullboard"))


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector):
    """Note a module that reads the committed data as it is imported."""
    if not isinstance(collector, pytest.Module) or _test_file(collector) in _board_reader_files():
        return (yield)
    _watch(True)
    report = yield
    missed = _missed_read(_test_file(collector))
    if missed:
        _data_watch["modules"][_test_file(collector)] = missed
    return report


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    """Watch an unmarked test for reads of the committed data."""
    _watch(not _runs_on_data(item) and _test_file(item) not in _board_reader_files())
    return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item):
    """Fail an unmarked test that read committed data its file does not name."""
    watched = _data_watch["on"]
    result = yield
    if watched:
        missed = _missed_read(_test_file(item)) or _data_watch["modules"].get(_test_file(item))
        if missed:
            pytest.fail(
                f"{item.nodeid} reads {missed}, and a push to main that changes only data would not run it. "
                "Mark the test `fullboard` (conftest.py, pytest_configure).",
                pytrace=False,
            )
    return result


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
    watching, _data_watch["on"] = _data_watch["on"], False  # this read is the session's, not the first test's
    os.environ["QLDPC_BOARD_CACHE"] = session_board_memo
    try:
        qldpc_verify.board_reports(os.path.join(ROOT, "codes"), jobs=0)
    finally:
        if saved is None:
            os.environ.pop("QLDPC_BOARD_CACHE", None)
        else:
            os.environ["QLDPC_BOARD_CACHE"] = saved
        _data_watch["on"] = watching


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
    (issue #2940).

    Mark a test `fullboard` when it reads the committed data and neither of
    those fits: it needs the whole board loaded, or reads entries, notes or
    fieldnotes its file does not name. It does not run on a data-only pull
    request. It does run on main after one: a push to main that changed only
    data runs the tests with either mark, the files in run_tests.py's
    BOARD_READERS, and the files that name a changed entry, and leaves out the
    rest (issue #17381). The hooks above fail an unmarked test that should
    carry a mark. A push that changed anything else runs every test.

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
    #4808, #4967 with #4963). That test stays unmarked; it still runs on any
    pull request that touches code, and on main when a pinned entry changed.
    """
    config.addinivalue_line(
        "markers",
        "board: reads the committed codes/, circuits/, certs/ or repro/ tree as a whole; "
        "verify.yml runs these in place of the suite for a data-only pull request",
    )
    config.addinivalue_line(
        "markers",
        "fullboard: reads committed data and is too dear, or not fit, for `board`; "
        "verify.yml runs it on main when only data changed",
    )
