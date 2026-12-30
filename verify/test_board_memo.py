"""The board memo survives the process, and only when it still means the same thing.

`board_reports` was memoized in-process only, so every new process paid a
full structural pass over the board before its first candidate: 102 s over
1,778 entries, growing with the board (issue #2582). The memo now lives on
disk as well.

What has to hold for that to be safe, and is pinned here one condition at a
time: a hit is byte-identical to a fresh pass, a key covers the validator and
not just the board, one changed entry re-verifies one entry rather than the
board, and CI reads no memo except one the job itself named.
"""

import ast
import json
import os
import shutil
import subprocess
import sys

import pytest
import qldpc_verify as Q
import refutation_cache as RC

_HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(_HERE, "fixtures", "72-6-6.json")


@pytest.fixture
def board(tmp_path):
    """Two entries whose bytes differ, since the key is the bytes.

    A second verbatim copy of the fixture would share the first's memo entry
    and verify nothing, which is correct but makes every call count below
    read as one entry.
    """
    d = tmp_path / "codes"
    d.mkdir()
    shutil.copy(FIXTURE, d / "72-6-6.json")
    doc = json.loads(open(FIXTURE, encoding="utf-8").read())
    doc["name"] = "a second entry with different bytes"
    (d / "99-9-9.json").write_text(json.dumps(doc))
    return d


@pytest.fixture
def memo(tmp_path, monkeypatch):
    """Point the disk memo at a scratch directory and turn it on."""
    cache = tmp_path / "boardcache"
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("QLDPC_BOARD_CACHE", str(cache))
    return cache


def count_passes(monkeypatch):
    """Count structural verifications, so a hit is observable and not inferred."""
    calls = []
    real = Q.verify
    monkeypatch.setattr(Q, "verify", lambda doc, *a, **k: (calls.append(1), real(doc, *a, **k))[1])
    return calls


def fresh(code_dir):
    """Run a pass with the in-process snapshot cleared."""
    Q._BOARD_CACHE.clear()
    return Q.board_reports(str(code_dir))


def shape(reports):
    return [(e["slug"], e["report"], e["load_error"]) for e in reports]


def test_a_hit_is_what_a_fresh_pass_would_have_computed(board, tmp_path, monkeypatch):
    """The whole argument for caching this is that it is deterministic."""
    monkeypatch.setenv("QLDPC_BOARD_CACHE", "")  # no memo at all
    want = shape(fresh(board))

    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("QLDPC_BOARD_CACHE", str(tmp_path / "boardcache"))
    calls = count_passes(monkeypatch)
    assert shape(fresh(board)) == want, "a cold memo must not change the answer"
    assert len(calls) == 2, "the pass with a cold memo verifies both entries"
    assert shape(fresh(board)) == want, "and a warm one must not either"
    assert len(calls) == 2, "the second pass answers from disk"


def test_the_memo_outlives_the_process_memo(board, memo, monkeypatch):
    fresh(board)
    calls = count_passes(monkeypatch)
    Q._CLOSURE_DIGEST.clear()  # as a new process would start
    fresh(board)
    assert calls == [], "a warm memo should verify nothing"


def test_one_changed_entry_reverifies_one_entry(board, memo, monkeypatch):
    """Why the key is per entry and not the whole-board digest.

    The in-process memo keys on every board byte, so one merged submission
    re-arms all 1,778 entries. That is the specific reason it cannot amortise
    across a campaign.
    """
    fresh(board)
    p = board / "99-9-9.json"
    doc = json.loads(p.read_text())
    doc["k"] = 5
    p.write_text(json.dumps(doc))
    calls = count_passes(monkeypatch)
    out = fresh(board)
    assert len(calls) == 1, "the untouched entry must still come from the memo"
    changed = next(e for e in out if e["slug"] == "99-9-9")
    assert changed["doc"]["k"] == 5 and not changed["report"]["ok"]


def test_a_changed_validator_closure_retires_every_entry(board, memo, monkeypatch, tmp_path):
    """codes/ can be byte-identical while the verifier is not.

    A branch switch, a re-pin or an unmerged local edit all leave the board
    alone, and a board-only key would then answer with reports from a
    verifier that is no longer the one being asked, letting unmerged logic
    inside the hash-pinned gate decide dedup and novelty.
    """
    fresh(board)
    calls = count_passes(monkeypatch)
    Q._CLOSURE_DIGEST.clear()
    monkeypatch.setattr(Q, "validator_closure_digest", lambda *a, **k: "a-different-closure")
    fresh(board)
    assert len(calls) == 2, "a different closure must not reuse its reports"


def test_the_closure_digest_follows_the_manifest(tmp_path):
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.write_text(json.dumps({"files": {"verify/x.py": "aa", "verify/y.py": "bb"}}))
    b.write_text(json.dumps({"files": {"verify/x.py": "aa", "verify/y.py": "cc"}}))
    Q._CLOSURE_DIGEST.clear()
    da = Q.validator_closure_digest(str(a))
    db = Q.validator_closure_digest(str(b))
    assert da != db and len(da) == 64
    assert Q.validator_closure_digest(str(tmp_path / "gone.json")) == "no-manifest"


def test_ci_has_no_memo_it_was_not_given(board, monkeypatch):
    """Keep a runner answering from the board in front of it.

    With the variable unset a checkout has its default memo and CI has none,
    so nothing a runner happens to find is ever read.
    """
    monkeypatch.delenv("QLDPC_BOARD_CACHE", raising=False)
    monkeypatch.delenv("CI", raising=False)
    assert Q.board_cache_dir().endswith(Q.BOARD_CACHE_DIRNAME)
    monkeypatch.setenv("CI", "true")
    assert Q.board_cache_dir() is None
    calls = count_passes(monkeypatch)
    fresh(board)
    fresh(board)
    assert len(calls) == 4, "with no memo, every pass verifies every entry"


def test_a_job_can_point_its_processes_at_one_memo(board, memo, monkeypatch):
    """One job, several processes, one pass (issue #5578).

    The sweep and the gate are two processes over the same board, and each
    used to verify all of it. A directory the job names is read in CI too:
    the first pass fills it and the next process answers from it.
    """
    monkeypatch.setenv("CI", "true")
    assert Q.board_cache_dir() == str(memo)
    calls = count_passes(monkeypatch)
    want = shape(fresh(board))
    assert len(calls) == 2, "the job's first pass verifies both entries"
    Q._CLOSURE_DIGEST.clear()  # as the job's next process would start
    assert shape(fresh(board)) == want
    assert len(calls) == 2, "and its second pass verifies nothing"


@pytest.mark.parametrize("ci", [None, "true"])
def test_an_empty_value_turns_the_memo_off_everywhere(board, monkeypatch, ci):
    """What conftest.py relies on to keep the suite hermetic, in CI or out of it."""
    if ci is None:
        monkeypatch.delenv("CI", raising=False)
    else:
        monkeypatch.setenv("CI", ci)
    monkeypatch.setenv("QLDPC_BOARD_CACHE", "")
    assert Q.board_cache_dir() is None


def test_an_unreadable_entry_is_a_miss_and_not_a_crash(board, memo, monkeypatch):
    fresh(board)
    with open(board / "72-6-6.json", "rb") as f:
        data = f.read()
    with open(Q._memo_path(str(memo), data), "w") as f:
        f.write('{"memo_version": 1, "repo')
    calls = count_passes(monkeypatch)
    out = fresh(board)
    assert len(calls) == 1
    assert next(e for e in out if e["slug"] == "72-6-6")["report"]["ok"]


def test_a_broken_board_file_is_cached_as_the_error_it_is(board, memo, monkeypatch):
    (board / "broken.json").write_text("{")
    out = fresh(board)
    bad = next(e for e in out if e["slug"] == "broken")
    assert bad["report"] is None and "JSONDecodeError" in bad["load_error"]
    calls = count_passes(monkeypatch)
    again = fresh(board)
    assert calls == [], "a recorded parse failure is an answer, not a retry"
    assert shape(again) == shape(out)


def test_two_entries_with_the_same_bytes_share_one_memo_entry(tmp_path, memo, monkeypatch):
    """The key is the content, so a byte-identical copy is already answered.

    Worth pinning rather than discovering: the report does not depend on the
    path or the slug, which are attached outside the memo. It does depend on
    more than the entry's own bytes when the entry names another one (a
    benchmark baseline, an architecture partner, a relabeling's parent),
    which verify() reads from its own checkout's codes/; board_cache_dir
    says what that asks of the processes that share a memo.
    """
    d = tmp_path / "codes"
    d.mkdir()
    shutil.copy(FIXTURE, d / "72-6-6.json")
    shutil.copy(FIXTURE, d / "copy.json")
    calls = count_passes(monkeypatch)
    out = fresh(d)
    assert len(calls) == 1
    a, b = (e for e in out)
    assert a["slug"] != b["slug"] and a["report"] == b["report"]


def test_a_pooled_pass_gives_the_serial_reports_and_fills_the_memo(tmp_path, monkeypatch):
    """board_reports(jobs=N) verifies the misses in worker processes (issue #5578).

    A worker verifies one file's bytes; the parent assembles the entries in
    path order and writes the memo, so what a reader gets, and what the memo
    holds, is what the serial pass produces.
    """
    import shutil

    board = tmp_path / "codes"
    board.mkdir()
    for i in range(3):
        doc = json.loads(open(FIXTURE, encoding="utf-8").read())
        doc["name"] = f"copy {i}"
        (board / f"72-6-6-{i}.json").write_text(json.dumps(doc))
    memo_a, memo_b = tmp_path / "memo-a", tmp_path / "memo-b"
    monkeypatch.setenv(Q.BOARD_CACHE_ENV, str(memo_a))
    Q._BOARD_CACHE.clear()
    serial = Q.board_reports(str(board))
    monkeypatch.setenv(Q.BOARD_CACHE_ENV, str(memo_b))
    Q._BOARD_CACHE.clear()
    pooled = Q.board_reports(str(board), jobs=2)
    assert [e["slug"] for e in pooled] == [e["slug"] for e in serial]
    assert [e["report"] for e in pooled] == [e["report"] for e in serial]
    written = sorted(p.name for p in memo_b.rglob("*.json"))
    assert written == sorted(p.name for p in memo_a.rglob("*.json")) and len(written) == 3
    shutil.rmtree(memo_b)


def test_an_interrupted_pooled_pass_keeps_the_reports_it_finished(tmp_path, memo, monkeypatch):
    """A site build stopped at its time limit must not make the next one start cold (issue #16877).

    Threads stand in for the worker processes, so that a stubbed entry can
    raise in one; the loop under test runs in this process either way.
    """
    import concurrent.futures

    d = tmp_path / "codes"
    d.mkdir()
    for i in range(4):
        doc = json.loads(open(FIXTURE, encoding="utf-8").read())
        doc["name"] = f"copy {i}"
        (d / f"72-6-6-{i}.json").write_text(json.dumps(doc))
    real, stop, verified = Q._board_entry, True, []

    def entry(path, data):
        if stop and path.endswith("-3.json"):
            raise KeyboardInterrupt
        verified.append(os.path.basename(path))
        return real(path, data)

    monkeypatch.setattr(Q, "_board_entry", entry)
    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", concurrent.futures.ThreadPoolExecutor)
    Q._BOARD_CACHE.clear()
    with pytest.raises(KeyboardInterrupt):
        Q.board_reports(str(d), jobs=2)
    assert len(list(memo.rglob("*.json"))) == 3
    stop = False
    verified.clear()
    assert len(Q.board_reports(str(d), jobs=2)) == 4
    assert verified == ["72-6-6-3.json"], "the next build verifies only what the last one did not finish"


# The key covers the entries verify() reads for an entry (issue #7253), so a
# memo can be carried from one state of the board to another: runs on main do.


def _relabel_board(tmp_path):
    """Return a board with a parent entry and a child that declares it as its Clifford relabeling."""
    d = tmp_path / "codes"
    d.mkdir()
    shutil.copy(FIXTURE, d / "72-6-6.json")
    child = json.loads(open(FIXTURE, encoding="utf-8").read())
    child["name"] = "relabeling of the fixture"
    child.setdefault("provenance", {})["clifford_relabel_of"] = "72-6-6"
    (d / "72-6-6-b.json").write_text(json.dumps(child))
    return d


def test_partner_slugs_name_what_verify_reads():
    assert Q._partner_slugs({"n": 1}) == []
    assert Q._partner_slugs("not a dict") == []
    doc = {
        "benchmark": {"surface_baseline": {"slug": "9-1-3"}},
        "architecture": {"gadgets": [{"partner": "25-1-5"}, {"operation": "x"}, "junk"]},
        "provenance": {"clifford_relabel_of": "7-1-3"},
    }
    assert Q._partner_slugs(doc) == ["25-1-5", "7-1-3", "9-1-3"]
    assert Q._partner_slugs({"benchmark": {"surface_baseline": {"slug": 7}}}) == []
    assert Q._partner_slugs({"provenance": {"clifford_relabel_of": None}}) == []


def test_a_changed_partner_retires_the_entry_that_reads_it(tmp_path, memo, monkeypatch):
    """The verdict on a relabeling reads its parent, so the parent's bytes are in its key."""
    board = _relabel_board(tmp_path)
    # verify() reads the parent from this checkout's codes/; the scratch
    # board stands in for it, for the verdict and for the key alike
    monkeypatch.setattr(Q, "_checkout_codes_dir", lambda: str(board))
    fresh(board)
    with open(board / "72-6-6-b.json", "rb") as f:
        child = f.read()
    key_before = Q._memo_path(str(memo), child)
    parent = board / "72-6-6.json"
    doc = json.loads(parent.read_text())
    doc["name"] = "the parent, edited"
    parent.write_text(json.dumps(doc))
    assert Q._memo_path(str(memo), child) != key_before, "the child's key must move with its parent's bytes"
    calls = count_passes(monkeypatch)
    fresh(board)
    assert len(calls) == 2, "the edited parent and the child that reads it are both re-verified"
    calls.clear()
    fresh(board)
    assert calls == []


def test_an_entry_without_partners_is_keyed_on_its_own_bytes(board, memo):
    with open(board / "72-6-6.json", "rb") as f:
        data = f.read()
    assert Q._partner_bytes(data) == []
    import hashlib

    h = hashlib.sha256()
    h.update(Q.validator_closure_digest(only=Q.STRUCTURAL_CLOSURE).encode("utf-8") + b"\0" + data)
    key = h.hexdigest()
    assert Q._memo_path(str(memo), data) == os.path.join(str(memo), key[:2], key[2:] + ".json")


def test_an_absent_partner_is_part_of_the_key(tmp_path, memo):
    child = json.dumps({"name": "orphan", "provenance": {"clifford_relabel_of": "no-such-entry-0-0-0"}}).encode()
    assert Q._partner_bytes(child) == [("no-such-entry-0-0-0", None)]
    assert Q._memo_path(str(memo), child) != Q._memo_path(str(memo), child.replace(b"orphan", b"orphan2"))


def test_a_report_that_used_a_renamed_parent_is_not_kept(tmp_path, memo, monkeypatch):
    """The key covers the partners in the checkout and not a document handed in beside it (#18985)."""
    board = _relabel_board(tmp_path)
    monkeypatch.setattr(Q, "_checkout_codes_dir", lambda: str(board))
    parent = json.loads((board / "72-6-6.json").read_text())
    (board / "72-6-6.json").unlink()

    def on_board(entry):
        return next(c["ok"] for c in entry["report"]["checks"] if c["check"] == "clifford_relabel_parent_on_board")

    child = board / "72-6-6-b.json"
    assert on_board(Q._board_entry(str(child), child.read_bytes(), {"72-6-6": parent}))
    assert not list(memo.rglob("*.json"))
    assert not on_board(fresh(board)[0]), "a later pass without the rename finds the parent missing"


def test_a_version_one_memo_is_a_miss(board, memo, monkeypatch):
    """The key changed meaning, so a file the old key would have answered from is not read."""
    fresh(board)
    with open(board / "72-6-6.json", "rb") as f:
        data = f.read()
    path = Q._memo_path(str(memo), data)
    memo_doc = json.load(open(path))
    memo_doc["memo_version"] = 1
    json.dump(memo_doc, open(path, "w"))
    calls = count_passes(monkeypatch)
    fresh(board)
    assert len(calls) == 1


# The key covers the pins a structural verdict is computed from, not the whole
# manifest: a re-pin of the site or a workflow used to discard the report of
# every entry. What makes that safe is that STRUCTURAL_CLOSURE is exact, so the
# list is held to the imports and to the files a pass opens.

_ROOT = os.path.dirname(_HERE)
# read by uv and not by the verifier: they fix the versions of what it imports
_ENVIRONMENT = {"pyproject.toml", "uv.lock"}


def _repin(monkeypatch, tmp_path, change):
    """Point the digests at the committed manifest with ``change`` applied to its file map."""
    with open(os.path.join(_HERE, "validator_manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    change(manifest["files"])
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    real = Q.validator_closure_digest
    monkeypatch.setattr(Q, "validator_closure_digest", lambda manifest_path=None, **k: real(str(path), **k))
    return str(path)


def test_a_repin_outside_the_structural_closure_keeps_the_memo(board, memo, monkeypatch, tmp_path):
    want = shape(fresh(board))
    before = Q.validator_closure_digest()

    def change(files):
        others = set(files) - set(Q.STRUCTURAL_CLOSURE)
        assert {"site/build.py", ".github/workflows/verify.yml", "verify/gate_changed.py"} <= others
        files.update(dict.fromkeys(others, "re-pinned"))
        files["verify/a_new_file.py"] = "pinned"

    path = _repin(monkeypatch, tmp_path, change)
    calls = count_passes(monkeypatch)
    assert shape(fresh(board)) == want and calls == []
    # the digest a verdict of the gate is filed under still moves, in both of its copies
    assert Q.validator_closure_digest() != before
    assert Q.validator_closure_digest() == RC.closure_digest(path)


@pytest.mark.parametrize("name", Q.STRUCTURAL_CLOSURE)
@pytest.mark.parametrize("how", ["changed", "dropped"])
def test_a_repin_of_a_structural_file_retires_every_entry(board, memo, monkeypatch, tmp_path, name, how):
    fresh(board)

    def change(files):
        assert files.pop(name), f"{name} is not pinned"
        if how == "changed":
            files[name] = "re-pinned"

    _repin(monkeypatch, tmp_path, change)
    calls = count_passes(monkeypatch)
    fresh(board)
    assert len(calls) == 2


def _imports(tree):
    """Yield (node, module name) for every import anywhere under a syntax tree."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((node, a.name.split(".")[0]) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield node, (node.module or "").split(".")[0]


def test_the_structural_closure_is_every_module_the_verifier_imports():
    """Follow the imports, those inside functions too, from qldpc_verify.py.

    The one exception is heuristic_distance, which verify() imports to refute
    a distance. The memo holds refute=False reports only, so every import of
    it must sit under an ``if`` that tests ``refute``.
    """
    reached, todo = set(), ["qldpc_verify"]
    while todo:
        name = todo.pop()
        path = os.path.join(_HERE, f"{name}.py")
        if f"verify/{name}.py" in reached or not os.path.exists(path):
            continue
        reached.add(f"verify/{name}.py")
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        guarded = {
            id(node)
            for test in ast.walk(tree)
            if isinstance(test, ast.If)
            and any(isinstance(n, ast.Name) and n.id == "refute" for n in ast.walk(test.test))
            for branch in test.body
            for node, module in _imports(branch)
            if module == "heuristic_distance"
        }
        todo += [module for node, module in _imports(tree) if id(node) not in guarded]
        # an import by name or a child process would escape this walk
        named = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {m for _, m in _imports(tree)}
        assert not named & {"__import__", "importlib", "runpy", "subprocess", "exec", "eval"}, name
    assert reached == {f for f in Q.STRUCTURAL_CLOSURE if f.endswith(".py")}


_TRACE = """
import json, os, sys
root, docs = sys.argv[1], sys.argv[2:]
seen = set()
sys.addaudithook(lambda event, a: event == "open" and isinstance(a[0], str) and seen.add(os.path.realpath(a[0])))
sys.path.insert(0, os.path.join(root, "verify"))
import qldpc_verify as Q
for path in docs:
    with open(path, "rb") as f:
        data = f.read()
    entry = Q._board_entry(path, data)
    assert entry["report"] is not None, (path, entry["load_error"])
venv = os.path.realpath(sys.prefix) + os.sep
print(json.dumps([os.path.relpath(p, root) for p in seen if p.startswith(root + os.sep) and not p.startswith(venv)]))
"""


@pytest.mark.fullboard
def test_the_structural_closure_is_every_file_a_pass_opens(tmp_path):
    """Verify one entry of each kind in a new process and list the repository files it opened."""
    root = os.path.realpath(_ROOT)
    docs = [os.path.join(root, "verify", "fixtures", f"{s}.json") for s in ("72-6-6", "5-1-3", "17-1-7")]
    # the first board entry that has each optional block, whichever it is
    blocks = {b'"benchmark"', b'"architecture"', b'"transversal_gates"', b'"clifford_relabel_of"', b'"circuit"'}
    for name in sorted(os.listdir(os.path.join(root, "codes"))):
        path = os.path.join(root, "codes", name)
        if not blocks or not name.endswith(".json"):
            continue
        with open(path, "rb") as f:
            data = f.read()
        found = {b for b in blocks if b in data}
        if found:
            blocks -= found
            docs.append(path)
    # an empty bytecode cache makes the import system open the sources
    env = dict(os.environ, PYTHONPYCACHEPREFIX=str(tmp_path / "pyc"))
    cmd = [sys.executable, "-c", _TRACE, root, *docs]
    run = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=300, check=False)
    assert run.returncode == 0, run.stderr[-2000:]
    given = {os.path.relpath(p, root) for p in docs}
    opened = {p for p in json.loads(run.stdout) if not p.startswith("codes" + os.sep)} - given
    assert opened | _ENVIRONMENT == set(Q.STRUCTURAL_CLOSURE)
