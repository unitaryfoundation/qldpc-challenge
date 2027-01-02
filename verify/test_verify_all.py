"""verify_all orchestration: which entries pay the sampled LER replica.

With --ler-base REF only entries whose codes/<slug>.json or circuits/<slug>/
changed since REF are re-measured (PR runs); without it every claim is (pushes
to main). An unusable ref falls back to re-measuring everything, so a broken
diff can only cost time, never coverage. The verifiers themselves are faked:
this tests the routing, not stim. --ler-sample K re-measures K seeded claims
in place of all of them, for a run that changed the stack that measures
them; the last part of the file covers which claims that is, that it adds to
--ler-base and never narrows a failed diff, and which runs verify.yml gives
it to.

--circuit-base REF routes the circuit tier the same way, and the second half
of this file covers it: which entries are checked, that nothing but the
circuit tier is skipped, and that the flag is void once a file of the
verifier stack differs from REF. --circuit-record PATH is the same skip for
runs on main, from a record of passes keyed by content, and the third part
covers that: what a record line vouches for, that a failure is never
stored, and that verify.yml hands the record to no pull request.
--circuit-jobs N checks the tier in worker processes, and the part after
that covers it with a stand-in the workers can import: every entry checked
once, the serial verdicts, and a worker that fails ending the run.
"""

import json
import os
import re
import subprocess

import pytest
import qldpc_verify as QV
import test_ler_stack as LS
import verify_all as VA

OK_REP = {"ok": True, "earned_distance": {"d": {"value": 1, "tier": "t"}}, "computed": {}, "checks": []}
OK_CIRC = {"ok": True, "earned_d_circ": {"d_circ": {"value": 1}}, "checks": []}
LER = {b: {"ler_per_round": 1e-3} for b in ("X", "Z")}


def _git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True, capture_output=True, text=True
    )


def _write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def _repo(tmp_path):
    """Build a repo: main has three ler entries; pr edits a's JSON and b's circuit."""
    root = str(tmp_path)
    for s in ("a-1-1", "b-1-1", "c-1-1"):
        _write(root, f"codes/{s}.json", json.dumps({"name": s, "circuit": {"ler": LER}}))
        _write(root, f"circuits/{s}/memory_x.stim", "# base\n")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "checkout", "-q", "-b", "pr")
    _write(root, "codes/a-1-1.json", json.dumps({"name": "a-1-1", "circuit": {"ler": LER}, "note": "edited"}))
    _write(root, "circuits/b-1-1/memory_x.stim", "# rescheduled\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "pr")
    return root


def _run(monkeypatch, argv):
    measured = []
    monkeypatch.setattr(QV, "verify", lambda doc: json.loads(json.dumps(OK_REP)))
    monkeypatch.setattr(VA, "verify_circuit", lambda doc, d: json.loads(json.dumps(OK_CIRC)))
    monkeypatch.setattr(VA, "verify_ler", lambda doc, d: (measured.append(doc["name"]), {"ok": True})[1])
    rc = VA.main(argv)
    return rc, sorted(measured)


def test_pr_run_measures_only_changed_entries(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path)
    rc, measured = _run(monkeypatch, ["--root", root, "--ler-base", "main"])
    assert rc == 0
    assert measured == ["a-1-1", "b-1-1"]  # JSON edit and circuit edit; not c
    c_line = next(ln for ln in capsys.readouterr().out.splitlines() if "c-1-1.json" in ln)
    assert c_line.startswith("PASS") and "ler unchanged since base" in c_line


def test_default_run_measures_everything(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    rc, measured = _run(monkeypatch, ["--root", root])
    assert rc == 0 and measured == ["a-1-1", "b-1-1", "c-1-1"]


def test_unusable_base_falls_back_to_everything(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path)
    rc, measured = _run(monkeypatch, ["--root", root, "--ler-base", "no-such-ref"])
    assert rc == 0 and measured == ["a-1-1", "b-1-1", "c-1-1"]
    assert "re-measuring every ler claim" in capsys.readouterr().out


def test_skipped_claim_cannot_hide_a_failing_entry(tmp_path, monkeypatch):
    """Skip only the replica: circuit failures on an unchanged entry still fail.

    A skipped LER re-measurement must not turn into a skipped entry.
    """
    root = _repo(tmp_path)
    bad = dict(OK_CIRC, ok=False, checks=[{"check": "dem_matches", "ok": False}])
    monkeypatch.setattr(QV, "verify", lambda doc: json.loads(json.dumps(OK_REP)))
    monkeypatch.setattr(
        VA, "verify_circuit", lambda doc, d: json.loads(json.dumps(bad if doc["name"] == "c-1-1" else OK_CIRC))
    )
    monkeypatch.setattr(VA, "verify_ler", lambda doc, d: {"ok": True})
    assert VA.main(["--root", root, "--ler-base", "main"]) == 1


def test_structural_reports_come_from_the_shared_pass(tmp_path, monkeypatch):
    """verify_all reads board_reports, the pass every other consumer reads.

    Issue #2613: a second implementation of the whole-board structural pass
    lived here as a bare verify() per entry, so the gate's dedup inputs and
    CI's verdict could drift apart. Faking board_reports and leaving verify
    armed proves the report never comes from anywhere else.
    """
    root = _repo(tmp_path)
    asked = []

    def fake_reports(code_dir):
        asked.append(os.path.relpath(code_dir, root) if code_dir.startswith(root) else os.path.basename(code_dir))
        if not code_dir.startswith(root):
            return ()  # no fixtures in this fake tree
        out = []
        for name in sorted(os.listdir(code_dir)):
            path = os.path.join(code_dir, name)
            with open(path) as f:
                doc = json.load(f)
            out.append(
                {
                    "path": path,
                    "slug": name[:-5],
                    "doc": doc,
                    "report": json.loads(json.dumps(OK_REP)),
                    "size_error": None,
                    "load_error": None,
                }
            )
        return tuple(out)

    def no_bare_verify(doc):
        raise AssertionError("verify_all must not verify an entry itself")

    monkeypatch.setattr(QV, "board_reports", fake_reports)
    monkeypatch.setattr(VA, "board_reports", fake_reports)
    monkeypatch.setattr(QV, "verify", no_bare_verify)
    monkeypatch.setattr(VA, "verify_circuit", lambda doc, d: json.loads(json.dumps(OK_CIRC)))
    monkeypatch.setattr(VA, "verify_ler", lambda doc, d: {"ok": True})
    assert VA.main(["--root", root]) == 0
    assert asked == ["codes", "fixtures"]
    assert not hasattr(VA, "verify")


def test_circuit_verdict_does_not_leak_into_the_shared_report(tmp_path, monkeypatch):
    """A circuit failure layered on one entry must not alter the shared report.

    The reports are memoized and shared, so a verdict written into one here
    would turn the same entry false for the gate or the site reading it in
    the same process.
    """
    root = _repo(tmp_path)
    shared = {}

    def fake_reports(code_dir):
        if not code_dir.startswith(root):
            return ()
        out = []
        for name in sorted(os.listdir(code_dir)):
            path = os.path.join(code_dir, name)
            with open(path) as f:
                doc = json.load(f)
            rep = shared.setdefault(name, json.loads(json.dumps(OK_REP)))
            out.append(
                {"path": path, "slug": name[:-5], "doc": doc, "report": rep, "size_error": None, "load_error": None}
            )
        return tuple(out)

    bad = dict(OK_CIRC, ok=False, checks=[{"check": "dem_matches", "ok": False}])
    monkeypatch.setattr(VA, "board_reports", fake_reports)
    monkeypatch.setattr(VA, "verify_circuit", lambda doc, d: json.loads(json.dumps(bad)))
    monkeypatch.setattr(VA, "verify_ler", lambda doc, d: {"ok": True})
    assert VA.main(["--root", root]) == 1
    assert all(rep["ok"] and rep["checks"] == [] for rep in shared.values())


def test_unparseable_entry_fails_instead_of_crashing(tmp_path, monkeypatch, capsys):
    """A parse failure is a FAIL on that entry, not an exception that ends the run.

    board_reports records it as load_error; this file has to surface it.
    """
    root = _repo(tmp_path)
    _write(root, "codes/zz-1-1.json", "{not json")
    monkeypatch.setattr(QV, "verify", lambda doc: json.loads(json.dumps(OK_REP)))
    monkeypatch.setattr(VA, "verify_circuit", lambda doc, d: json.loads(json.dumps(OK_CIRC)))
    monkeypatch.setattr(VA, "verify_ler", lambda doc, d: {"ok": True})
    assert VA.main(["--root", root]) == 1
    out = capsys.readouterr().out
    assert any(ln.startswith("FAIL") and "zz-1-1.json" in ln and "JSONDecodeError" in ln for ln in out.splitlines())


# --circuit-base: which entries pay the circuit tier (the same routing question
# as --ler-base above, for the deterministic half of the tier).


def _run_circuit(monkeypatch, argv, circ=None, structural=None, stack_changed=False):
    """Run main with faked verifiers; return (rc, entries whose circuit tier ran).

    The stack check is faked too: left real it would diff this checkout
    against whatever `main` is here, and these tests are about routing.
    """
    checked = []
    monkeypatch.setattr(VA, "circuit_stack_changed", lambda base: stack_changed)

    def fake_circuit(doc, d):
        checked.append(doc["name"])
        return json.loads(json.dumps((circ or {}).get(doc["name"], OK_CIRC)))

    monkeypatch.setattr(QV, "verify", lambda doc: json.loads(json.dumps((structural or {}).get(doc["name"], OK_REP))))
    monkeypatch.setattr(VA, "verify_circuit", fake_circuit)
    monkeypatch.setattr(VA, "verify_ler", lambda doc, d: {"ok": True})
    return VA.main(argv), sorted(checked)


def test_circuit_base_checks_only_changed_entries(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path)
    rc, checked = _run_circuit(monkeypatch, ["--root", root, "--circuit-base", "main"])
    assert rc == 0
    assert checked == ["a-1-1", "b-1-1"]  # JSON edit and circuit edit; not c
    out = capsys.readouterr().out
    c_line = next(ln for ln in out.splitlines() if "c-1-1.json" in ln)
    # The skipped entry passes on the base branch's evidence, and its line must
    # say so rather than print a d_circ this run did not earn.
    assert c_line.startswith("PASS") and "circuit unchanged since base" in c_line
    assert "d_circ<=" not in c_line
    assert "circuit tier not re-run for 1 entries unchanged since main" in out


def test_default_run_checks_every_circuit(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path)
    rc, checked = _run_circuit(monkeypatch, ["--root", root])
    assert rc == 0 and checked == ["a-1-1", "b-1-1", "c-1-1"]
    assert "circuit tier not re-run" not in capsys.readouterr().out


def test_ler_base_alone_does_not_skip_a_circuit(tmp_path, monkeypatch):
    """The two flags are separate: the LER skip is sound on more runs than this one."""
    root = _repo(tmp_path)
    rc, checked = _run_circuit(monkeypatch, ["--root", root, "--ler-base", "main"])
    assert rc == 0 and checked == ["a-1-1", "b-1-1", "c-1-1"]


def test_unusable_circuit_base_falls_back_to_everything(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path)
    rc, checked = _run_circuit(monkeypatch, ["--root", root, "--circuit-base", "no-such-ref"])
    assert rc == 0 and checked == ["a-1-1", "b-1-1", "c-1-1"]
    assert "checking every circuit tier" in capsys.readouterr().out


def test_circuit_base_still_fails_a_changed_entry(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    bad = dict(OK_CIRC, ok=False, checks=[{"check": "dem_matches", "ok": False}])
    rc, _ = _run_circuit(
        monkeypatch, ["--root", root, "--circuit-base", "main"], circ={"b-1-1": bad}
    )  # b changed only under circuits/
    assert rc == 1


def test_circuit_base_never_skips_the_structural_pass(tmp_path, monkeypatch, capsys):
    """Only the circuit tier is skipped: an unchanged entry that fails structurally fails."""
    root = _repo(tmp_path)
    bad = dict(OK_REP, ok=False, checks=[{"check": "css_commutation", "ok": False}])
    rc, checked = _run_circuit(monkeypatch, ["--root", root, "--circuit-base", "main"], structural={"c-1-1": bad})
    assert rc == 1 and checked == ["a-1-1", "b-1-1"]
    assert any(ln.startswith("FAIL") and "c-1-1.json" in ln for ln in capsys.readouterr().out.splitlines())


# The flag is only sound while the verifier is the one the base branch was
# checked with. verify_all decides that itself, from a diff of CIRCUIT_STACK.


def test_circuit_base_is_void_when_the_verifier_stack_changed(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path)
    rc, checked = _run_circuit(monkeypatch, ["--root", root, "--circuit-base", "main"], stack_changed=True)
    assert rc == 0 and checked == ["a-1-1", "b-1-1", "c-1-1"]
    out = capsys.readouterr().out
    assert "the verifier stack differs from main" in out
    assert "circuit tier not re-run" not in out


def _stack_repo(tmp_path):
    """Build a repo holding every CIRCUIT_STACK file and two files outside it, on branch pr."""
    root = str(tmp_path / "verifier")
    for rel in (*VA.CIRCUIT_STACK, "verify/test_something.py", "site/build.py"):
        _write(root, rel, "base\n")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "checkout", "-q", "-b", "pr")
    return root


def _commit(root, rel, text="edited\n"):
    _write(root, rel, text)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", f"edit {rel}")


def test_stack_check_ignores_files_outside_the_stack(tmp_path):
    root = _stack_repo(tmp_path)
    assert VA.circuit_stack_changed("main", root) is False
    _commit(root, "verify/test_something.py")
    _commit(root, "site/build.py")
    _commit(root, "codes/a-1-1.json")
    assert VA.circuit_stack_changed("main", root) is False


@pytest.mark.parametrize("rel", VA.CIRCUIT_STACK)
def test_stack_check_sees_an_edit_to_every_stack_file(tmp_path, rel):
    root = _stack_repo(tmp_path)
    _commit(root, rel)
    assert VA.circuit_stack_changed("main", root) is True


def test_stack_check_sees_a_deleted_stack_file(tmp_path):
    root = _stack_repo(tmp_path)
    os.remove(os.path.join(root, VA.CIRCUIT_STACK[0]))
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "delete")
    assert VA.circuit_stack_changed("main", root) is True


def test_stack_check_fails_closed(tmp_path):
    """A ref or a checkout that cannot be diffed is a changed stack: the whole tier runs."""
    root = _stack_repo(tmp_path)
    assert VA.circuit_stack_changed("no-such-ref", root) is True
    assert VA.circuit_stack_changed("main", str(tmp_path / "not-a-checkout")) is True
    bare = tmp_path / "not-a-repo"
    bare.mkdir()
    assert VA.circuit_stack_changed("main", str(bare)) is True


def test_circuit_stack_is_the_import_closure_of_verify_all():
    """A module verify_all can import and CIRCUIT_STACK does not name fails here.

    The skip and the record both rest on the list being complete, and the
    list and the imports live in different places.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    seen, todo, files = set(), ["verify_all"], set()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        path = os.path.join(here, name + ".py")
        if os.path.isfile(path):
            files.add("verify/" + name + ".py")
            todo.extend(LS.imported_names(path))
        elif name in LS._BUILT:
            files.update(LS._BUILT[name])
    fixed = {"schema/code.schema.json", "pyproject.toml", "uv.lock", "Makefile", ".github/workflows/verify.yml"}
    listed = set(VA.CIRCUIT_STACK)
    assert listed == files | fixed, (
        f"CIRCUIT_STACK in verify/verify_all.py lists {sorted(listed - files - fixed)} that "
        f"verify_all does not import and misses {sorted((files | fixed) - listed)} that it does."
    )
    assert len(VA.CIRCUIT_STACK) == len(listed), "CIRCUIT_STACK repeats an entry"
    root = os.path.dirname(here)
    missing = [rel for rel in VA.CIRCUIT_STACK if not os.path.isfile(os.path.join(root, rel))]
    assert not missing, f"CIRCUIT_STACK names files that do not exist: {missing}"


# --circuit-record: the same skip for runs on main, from a record of passes
# keyed by content rather than from a diff.


def _record_repo(tmp_path):
    """Return (root, record path): the three-entry repo and a record path outside it."""
    root = _repo(tmp_path / "repo")
    return root, str(tmp_path / "circuit-record" / "record.json")


def _passes(record):
    with open(record, encoding="utf-8") as f:
        return json.load(f)["passed"]


def test_record_skips_what_has_passed_on_these_bytes(tmp_path, monkeypatch, capsys):
    root, record = _record_repo(tmp_path)
    argv = ["--root", root, "--circuit-record", record]
    rc, checked = _run_circuit(monkeypatch, argv)
    assert rc == 0 and checked == ["a-1-1", "b-1-1", "c-1-1"]  # no record yet
    assert "no circuit record at" in capsys.readouterr().out
    assert sorted(_passes(record)) == ["a-1-1", "b-1-1", "c-1-1"]

    rc, checked = _run_circuit(monkeypatch, argv)
    assert rc == 0 and checked == []
    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if ln.startswith("PASS") and "-1-1.json" in ln]
    assert len(lines) == 3
    # A recorded pass is not this run's evidence, so no d_circ is printed for it.
    assert all("circuit recorded as passing on these bytes" in ln and "d_circ<=" not in ln for ln in lines)
    assert "circuit tier not re-run for 3 entries recorded as passing" in out


def test_record_reruns_an_entry_when_anything_it_read_changed(tmp_path, monkeypatch):
    root, record = _record_repo(tmp_path)
    argv = ["--root", root, "--circuit-record", record]
    _run_circuit(monkeypatch, argv)
    # Nothing here is committed: the key is the bytes on disk, not git's view.
    _write(root, "codes/a-1-1.json", json.dumps({"name": "a-1-1", "circuit": {"ler": LER}}) + "\n")
    _write(root, "circuits/b-1-1/memory_x.stim", "# rescheduled again\n")
    rc, checked = _run_circuit(monkeypatch, argv)
    assert rc == 0 and checked == ["a-1-1", "b-1-1"]
    _write(root, "circuits/c-1-1/memory_z.dem", "# legacy dem ignored by record\n")
    rc, checked = _run_circuit(monkeypatch, argv)
    assert rc == 0 and checked == []
    _write(root, "circuits/c-1-1/memory_z.stim", "# rescheduled\n")
    rc, checked = _run_circuit(monkeypatch, argv)
    assert rc == 0 and checked == ["c-1-1"]
    rc, checked = _run_circuit(monkeypatch, argv)
    assert rc == 0 and checked == []


def test_record_made_under_another_stack_is_empty(tmp_path, monkeypatch, capsys):
    root, record = _record_repo(tmp_path)
    argv = ["--root", root, "--circuit-record", record]
    _run_circuit(monkeypatch, argv)
    capsys.readouterr()
    monkeypatch.setattr(VA, "circuit_stack_digest", lambda: "another-stack")
    rc, checked = _run_circuit(monkeypatch, argv)
    assert rc == 0 and checked == ["a-1-1", "b-1-1", "c-1-1"]
    assert "made under another verifier stack" in capsys.readouterr().out


def test_stack_digest_moves_with_every_stack_file(tmp_path):
    root = _stack_repo(tmp_path)
    base = VA.circuit_stack_digest(root)
    assert VA.circuit_stack_digest(root) == base
    for rel in VA.CIRCUIT_STACK:
        _write(root, rel, "edited\n")
        assert VA.circuit_stack_digest(root) != base, rel
        _write(root, rel, "base\n")
    assert VA.circuit_stack_digest(root) == base
    os.remove(os.path.join(root, VA.CIRCUIT_STACK[-1]))
    assert VA.circuit_stack_digest(root) != base
    _write(root, "site/build.py", "edited\n")  # outside the stack


def test_record_never_stores_a_failure(tmp_path, monkeypatch):
    root, record = _record_repo(tmp_path)
    argv = ["--root", root, "--circuit-record", record]
    bad = dict(OK_CIRC, ok=False, checks=[{"check": "dem_matches", "ok": False}])
    rc, checked = _run_circuit(monkeypatch, argv, circ={"c-1-1": bad})
    assert rc == 1 and checked == ["a-1-1", "b-1-1", "c-1-1"]
    assert sorted(_passes(record)) == ["a-1-1", "b-1-1"]
    rc, checked = _run_circuit(monkeypatch, argv, circ={"c-1-1": bad})
    assert rc == 1 and checked == ["c-1-1"]  # re-run every time
    rc, checked = _run_circuit(monkeypatch, argv)
    assert rc == 0 and checked == ["c-1-1"]
    assert sorted(_passes(record)) == ["a-1-1", "b-1-1", "c-1-1"]


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        "[]",
        json.dumps({"version": 1, "stack": "x"}),
        json.dumps({"version": 99, "stack": "x", "passed": {}}),
    ],
)
def test_malformed_record_is_an_empty_record(tmp_path, monkeypatch, capsys, text):
    root, record = _record_repo(tmp_path)
    _write(os.path.dirname(record), "record.json", text)
    rc, checked = _run_circuit(monkeypatch, ["--root", root, "--circuit-record", record])
    assert rc == 0 and checked == ["a-1-1", "b-1-1", "c-1-1"]
    assert "checking every circuit tier" in capsys.readouterr().out
    assert sorted(_passes(record)) == ["a-1-1", "b-1-1", "c-1-1"]  # and it is repaired


def test_record_line_for_other_bytes_is_not_believed(tmp_path, monkeypatch):
    """A line under the right stack and slug vouches for nothing but its own digest."""
    root, record = _record_repo(tmp_path)
    planted = {
        "version": VA.RECORD_VERSION,
        "stack": VA.circuit_stack_digest(),
        "passed": {s: "0" * 64 for s in ("a-1-1", "b-1-1", "c-1-1")},
    }
    _write(os.path.dirname(record), "record.json", json.dumps(planted))
    rc, checked = _run_circuit(monkeypatch, ["--root", root, "--circuit-record", record])
    assert rc == 0 and checked == ["a-1-1", "b-1-1", "c-1-1"]


def test_record_forgets_an_entry_that_left_the_board(tmp_path, monkeypatch):
    root, record = _record_repo(tmp_path)
    argv = ["--root", root, "--circuit-record", record]
    _run_circuit(monkeypatch, argv)
    os.remove(os.path.join(root, "codes/c-1-1.json"))
    rc, checked = _run_circuit(monkeypatch, argv)
    assert rc == 0 and checked == []
    assert sorted(_passes(record)) == ["a-1-1", "b-1-1"]


def test_record_never_skips_the_structural_pass(tmp_path, monkeypatch, capsys):
    root, record = _record_repo(tmp_path)
    argv = ["--root", root, "--circuit-record", record]
    _run_circuit(monkeypatch, argv)
    capsys.readouterr()
    bad = dict(OK_REP, ok=False, checks=[{"check": "css_commutation", "ok": False}])
    rc, checked = _run_circuit(monkeypatch, argv, structural={"c-1-1": bad})
    assert rc == 1 and checked == []
    assert any(ln.startswith("FAIL") and "c-1-1.json" in ln for ln in capsys.readouterr().out.splitlines())
    assert sorted(_passes(record)) == ["a-1-1", "b-1-1"]


def test_record_does_not_skip_the_ler_replica(tmp_path, monkeypatch):
    """The record is about the deterministic tier; a sampled rate has its own flag."""
    root, record = _record_repo(tmp_path)
    argv = ["--root", root, "--circuit-record", record]
    _run(monkeypatch, argv)
    rc, measured = _run(monkeypatch, argv)
    assert rc == 0 and measured == ["a-1-1", "b-1-1", "c-1-1"]


def test_record_is_written_as_the_run_goes(tmp_path, monkeypatch):
    """A run that stops early keeps its passes, and the old record's lines it had not reached."""
    root, record = _record_repo(tmp_path)
    argv = ["--root", root, "--circuit-record", record]
    _run_circuit(monkeypatch, argv)
    old = _passes(record)
    _write(root, "circuits/a-1-1/memory_x.stim", "# changed\n")
    _write(root, "circuits/b-1-1/memory_x.stim", "# changed\n")
    monkeypatch.setattr(VA, "RECORD_FLUSH_EVERY", 1)

    def cut_off_at_b(doc, d):
        if doc["name"] == "b-1-1":
            raise KeyboardInterrupt
        return json.loads(json.dumps(OK_CIRC))

    monkeypatch.setattr(QV, "verify", lambda doc: json.loads(json.dumps(OK_REP)))
    monkeypatch.setattr(VA, "verify_circuit", cut_off_at_b)
    monkeypatch.setattr(VA, "verify_ler", lambda doc, d: {"ok": True})
    with pytest.raises(KeyboardInterrupt):
        VA.main(argv)
    left = _passes(record)
    assert left["a-1-1"] != old["a-1-1"]  # earned before the stop
    assert left["b-1-1"] == old["b-1-1"] and left["c-1-1"] == old["c-1-1"]
    rc, checked = _run_circuit(monkeypatch, argv)
    assert rc == 0 and checked == ["b-1-1"]  # b's old line is for other bytes; c's holds


def test_unwritable_record_is_reported_and_does_not_change_the_verdict(tmp_path, monkeypatch, capsys):
    root, _ = _record_repo(tmp_path)
    blocker = tmp_path / "a-file"
    blocker.write_text("")
    rc, checked = _run_circuit(monkeypatch, ["--root", root, "--circuit-record", str(blocker / "record.json")])
    assert rc == 0 and checked == ["a-1-1", "b-1-1", "c-1-1"]
    assert "WARNING: could not write the circuit record" in capsys.readouterr().out


# --circuit-jobs: the same checks in worker processes. A worker cannot see a
# monkeypatched lambda, so the stand-in is a module-level function it imports,
# steered by a field of the entry and leaving a mark per call on disk.

_BAD_CIRC = dict(OK_CIRC, ok=False, checks=[{"check": "dem_matches", "ok": False}])


def _pool_circuit(doc, circuits_dir):
    """Stand in for verify_circuit inside a worker process."""
    marks = os.environ["VERIFY_ALL_TEST_MARKS"]
    with open(os.path.join(marks, f"{doc['name']}.{os.getpid()}"), "a") as f:
        f.write("x")
    how = doc.get("pool")
    if how == "raise":
        raise RuntimeError(f"worker failed on {doc['name']}")
    if how == "die":
        os._exit(3)
    return json.loads(json.dumps(_BAD_CIRC if how == "bad" else OK_CIRC))


def _pool_repo(tmp_path, monkeypatch, **how):
    """Return (root, marks dir) for the three-entry repo, with `pool` set on the named entries."""
    root = _repo(tmp_path / "repo")
    for name, value in how.items():
        slug = name.replace("_", "-")
        _commit(root, f"codes/{slug}.json", json.dumps({"name": slug, "circuit": {"ler": LER}, "pool": value}))
    marks = tmp_path / "marks"
    marks.mkdir()
    monkeypatch.setenv("VERIFY_ALL_TEST_MARKS", str(marks))
    monkeypatch.setattr(QV, "verify", lambda doc: json.loads(json.dumps(OK_REP)))
    monkeypatch.setattr(VA, "verify_circuit", _pool_circuit)
    monkeypatch.setattr(VA, "verify_ler", lambda doc, d: {"ok": True})
    monkeypatch.setattr(VA, "circuit_stack_changed", lambda base: False)
    return root, marks


def _marks(marks):
    """Return (sorted entry names checked, the set of pids that checked them); clears the marks."""
    names, pids = [], set()
    for mark in sorted(os.listdir(marks)):
        name, pid = mark.rsplit(".", 1)
        names += [name] * len((marks / mark).read_text())
        pids.add(int(pid))
        (marks / mark).unlink()
    return names, pids


def _pass_lines(out):
    return [ln for ln in out.splitlines() if ln[:4] in ("PASS", "FAIL") and "-1-1.json" in ln]


def test_pool_checks_every_circuit_once_and_prints_the_serial_verdicts(tmp_path, monkeypatch, capsys):
    root, marks = _pool_repo(tmp_path, monkeypatch)
    assert VA.main(["--root", root]) == 0
    serial = _pass_lines(capsys.readouterr().out)
    names, pids = _marks(marks)
    assert names == ["a-1-1", "b-1-1", "c-1-1"] and pids == {os.getpid()}

    assert VA.main(["--root", root, "--circuit-jobs", "2"]) == 0
    out = capsys.readouterr().out
    names, pids = _marks(marks)
    assert names == ["a-1-1", "b-1-1", "c-1-1"]  # once each, none in the loop
    assert os.getpid() not in pids and 1 <= len(pids) <= 2
    assert _pass_lines(out) == serial and len(serial) == 3  # same lines, same order
    assert "circuit tier: checking 3 entries in 2 processes" in out


def test_pool_fails_the_entry_a_worker_reports_bad(tmp_path, monkeypatch, capsys):
    root, marks = _pool_repo(tmp_path, monkeypatch, b_1_1="bad")
    assert VA.main(["--root", root, "--circuit-jobs", "2"]) == 1
    lines = _pass_lines(capsys.readouterr().out)
    assert [ln[:4] for ln in lines] == ["PASS", "FAIL", "PASS"]
    assert "dem_matches" in lines[1]


@pytest.mark.parametrize("how", ["raise", "die"])
def test_pool_worker_that_does_not_finish_ends_the_run(tmp_path, monkeypatch, capsys, how):
    """No report is no verdict: the run stops with an error and prints no PASS for anything."""
    root, marks = _pool_repo(tmp_path, monkeypatch, b_1_1=how)
    with pytest.raises(Exception) as err:
        VA.main(["--root", root, "--circuit-jobs", "2"])
    assert not isinstance(err.value, AssertionError)
    assert _pass_lines(capsys.readouterr().out) == []


def test_pool_checks_only_what_the_flags_leave(tmp_path, monkeypatch, capsys):
    """--circuit-base and the record choose the entries; the pool only runs them."""
    root, marks = _pool_repo(tmp_path, monkeypatch)
    record = str(tmp_path / "circuit-record" / "record.json")
    assert VA.main(["--root", root, "--circuit-base", "main", "--circuit-jobs", "2"]) == 0
    assert _marks(marks)[0] == ["a-1-1", "b-1-1"]  # c is unchanged since main
    argv = ["--root", root, "--circuit-record", record, "--circuit-jobs", "2"]
    assert VA.main(argv) == 0
    assert _marks(marks)[0] == ["a-1-1", "b-1-1", "c-1-1"]
    assert sorted(_passes(record)) == ["a-1-1", "b-1-1", "c-1-1"]  # the pool's passes are recorded
    capsys.readouterr()
    assert VA.main(argv) == 0
    assert _marks(marks)[0] == []
    assert "circuit tier: checking" not in capsys.readouterr().out  # nothing to check, no pool


def test_pool_records_passes_as_they_arrive(tmp_path, monkeypatch):
    """A run that stops after the pool keeps every pass the pool earned.

    The stop is at the first entry's rate replica, before the loop has
    reported anything, so only the pool can have written these lines. The
    same stop without a pool leaves the one pass the loop had reached.
    """
    root, marks = _pool_repo(tmp_path, monkeypatch)
    record = str(tmp_path / "circuit-record" / "record.json")
    monkeypatch.setattr(VA, "RECORD_FLUSH_EVERY", 1)

    def cut_off(doc, d):
        raise KeyboardInterrupt

    monkeypatch.setattr(VA, "verify_ler", cut_off)
    with pytest.raises(KeyboardInterrupt):
        VA.main(["--root", root, "--circuit-record", record])
    assert sorted(_passes(record)) == ["a-1-1"]
    os.remove(record)
    with pytest.raises(KeyboardInterrupt):
        VA.main(["--root", root, "--circuit-record", record, "--circuit-jobs", "2"])
    assert sorted(_passes(record)) == ["a-1-1", "b-1-1", "c-1-1"]


def test_no_pool_unless_asked_and_worth_it(tmp_path, monkeypatch):
    root, marks = _pool_repo(tmp_path, monkeypatch)

    def no_pool(*args, **kwargs):
        raise AssertionError("a pool was started")

    monkeypatch.setattr(VA, "check_circuits_in_pool", no_pool)
    assert VA.main(["--root", root]) == 0  # the default is this process
    assert VA.main(["--root", root, "--circuit-jobs", "1"]) == 0
    # One circuit to check is not worth a pool, whatever was asked for.
    for slug in ("b-1-1", "c-1-1"):
        _commit(root, f"codes/{slug}.json", json.dumps({"name": slug}))
    assert VA.main(["--root", root, "--circuit-jobs", "4"]) == 0
    assert _marks(marks)[1] == {os.getpid()}


def test_circuit_workers():
    assert VA.circuit_workers(1, 100) == 1
    assert VA.circuit_workers(4, 100) == 4
    assert VA.circuit_workers(4, 3) == 3  # never more than the jobs
    assert VA.circuit_workers(4, 0) == 1 and VA.circuit_workers(0, 0) == 1
    cpus = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    assert VA.circuit_workers(0, 10_000) == cpus  # 0 is one per CPU


def test_negative_circuit_jobs_is_refused(tmp_path, monkeypatch):
    root, _ = _pool_repo(tmp_path, monkeypatch)
    with pytest.raises(SystemExit):
        VA.main(["--root", root, "--circuit-jobs", "-1"])


# Which run gets which flag is a few lines of shell and a few `if:` lines
# inside verify.yml, so run the shell and read the conditions back.

_WORKFLOW = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".github", "workflows", "verify.yml"
)
_COMPAT = "verify all submissions (compatibility sweep, one shard)"
_PR_SWEEPS = (
    "verify all submissions (trusted verifier for code changes)",
    "verify all submissions (LER stack unchanged)",
    _COMPAT,
)
_PUSH_SWEEP = "verify all submissions (push to main, LER scoped to the merge)"
_FULL_SWEEP = "verify all submissions (LER stack changed, or the weekly run)"
_RESTORE = "restore the circuit record (push to main)"
_SAVE = "save the circuit record (runs on main)"
_RECORD = "../circuit-record/record.json"
# What verify.yml's env block hands the stack sweep's script besides the event.
_SAMPLE_ENV = {"LER_SAMPLE": "3", "PR_NUMBER": "5578", "RUN_ID": "43263400509"}
# What it hands the compatibility sweep's script (issue #7252): the shard,
# whether the LER stack changed, and the sample's size and seed.
_COMPAT_ENV = {"SHARD": "1", "SHARDS": "4", "LER_STACK_CHANGED": "false", "LER_SAMPLE": "3", "PR_NUMBER": "5578"}


def _workflow_steps(path=None):
    """Return {step name: its lines} for verify.yml, or ``path``, read by indentation (no yaml dependency)."""
    steps, name = {}, None
    with open(path or _WORKFLOW, encoding="utf-8") as f:
        for line in f.read().splitlines():
            if line.startswith("      - name: "):
                name = line[len("      - name: ") :]
                steps[name] = []
            elif line.startswith("      - ") or (line.strip() and not line.startswith(" " * 7)):
                name = None
            elif name is not None:
                steps[name].append(line)
    return steps


def _script(lines):
    """Return the `run: |` script of a step, dedented."""
    run = lines.index("        run: |")
    return "\n".join(ln[10:] for ln in lines[run + 1 :]) + "\n"


def _code(lines):
    """Return a step's lines without its comments."""
    return [ln for ln in lines if not ln.lstrip().startswith("#")]


def _cache_ref_ok(ref):
    return ref == "v4" or bool(re.fullmatch(r"[0-9a-f]{40}", ref))


def _uses_cache(lines, suffix):
    """True if any line uses actions/cache/<suffix>@ with a v4 tag or a 40-hex SHA."""
    for ln in lines:
        s = ln.strip()
        prefix = "uses: actions/cache/" + suffix + "@"
        if s.startswith(prefix):
            ref = s[len(prefix) :].split()[0]
            if _cache_ref_ok(ref):
                return True
    return False


def _uses_combined_cache(lines):
    """True if any line uses the combined actions/cache action (not restore/save)."""
    for ln in lines:
        s = ln.strip()
        m = re.match(r"uses: actions/cache@(\S+)", s)
        if m and _cache_ref_ok(m.group(1).split()[0]):
            return True
    return False


def _verify_all_argv(script, tmp_path, **env):
    """Run a sweep step's shell with a recording `uv` on PATH; return verify_all's argv."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    log = tmp_path / "argv"
    uv = bindir / "uv"
    uv.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{log}"\n')
    uv.chmod(0o755)
    env = {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", "BASE_REF": "origin/main", **env}
    subprocess.run(["bash", "-e", "-c", script], env=env, check=True, cwd=tmp_path)
    argv = log.read_text().split("\n")
    return argv[argv.index("verify/verify_all.py") + 1 : -1]


def test_every_pull_request_sweep_passes_circuit_base(tmp_path):
    """Whether the flag holds is verify_all's call, so no pull request sweep withholds it."""
    steps = _workflow_steps()
    for name in _PR_SWEEPS:
        argv = _verify_all_argv(_script(steps[name]), tmp_path, **_COMPAT_ENV)
        assert argv[argv.index("--circuit-base") + 1] == "origin/main", (name, argv)
        assert argv[argv.index("--ler-base") + 1] == "origin/main", (name, argv)
        assert argv[-2:] == ["--circuit-jobs", "0"], (name, argv)


def test_no_pull_request_sweep_is_handed_the_record(tmp_path):
    """The record is trusted because only main writes and reads it."""
    steps = _workflow_steps()
    for name in _PR_SWEEPS:
        assert not any("--circuit-record" in ln for ln in _code(steps[name])), name
        assert "--circuit-record" not in _verify_all_argv(_script(steps[name]), tmp_path), name
    full = _script(steps[_FULL_SWEEP])
    # and the stack sweep, which is handed the record, no longer runs on one
    cond = next(ln for ln in steps[_FULL_SWEEP] if ln.startswith("        if: "))
    assert "pull_request" not in cond, cond
    for event in ("push", "schedule", "workflow_dispatch"):
        argv = _verify_all_argv(full, tmp_path, EVENT_NAME=event, COVERED="abc123", **_SAMPLE_ENV)
        assert argv[-6:] == ["--circuit-record", _RECORD, "--jobs", "0", "--circuit-jobs", "0"], (event, argv)
        assert "--circuit-base" not in argv and "--board-base" not in argv, (event, argv)
    push = _code(steps[_PUSH_SWEEP])
    assert any(ln.startswith("        if: github.event_name == 'push' && ") for ln in push)
    run = next(ln for ln in push if "verify/verify_all.py" in ln)
    assert f" --circuit-record {_RECORD} " in run and "--circuit-base" not in run


def test_every_sweep_is_scoped_one_way_or_the_other():
    """Five sweeps, and each names how its circuit tier is scoped: none is left to a default."""
    steps = _workflow_steps()
    sweeps = {name for name, lines in steps.items() if any("verify/verify_all.py" in ln for ln in _code(lines))}
    assert sweeps == {*_PR_SWEEPS, _PUSH_SWEEP, _FULL_SWEEP}, sorted(sweeps)
    for name in sweeps:
        text = "\n".join(_code(steps[name]))
        assert "--circuit-base" in text or "--circuit-record" in text, name
        # And each checks what it does run in one process per CPU.
        run = next(ln for ln in _code(steps[name]) if "verify/verify_all.py" in ln)
        assert run.endswith(" --circuit-jobs 0"), name


def test_the_record_is_restored_and_saved_only_on_main():
    """The cache is main's at both ends, and the weekly run starts from nothing."""
    steps = _workflow_steps()
    users = {name for name, lines in steps.items() if any("circuit-record" in ln for ln in _code(lines))}
    assert users == {_RESTORE, _SAVE, _PUSH_SWEEP, _FULL_SWEEP}, sorted(users)
    # Restored on a push and on nothing else: not a pull request, which must
    # never be answered from a cache, and not the scheduled run, which is the
    # from-scratch check the record's lines are never more than a week from.
    assert "        if: github.event_name == 'push'" in steps[_RESTORE]
    assert _uses_cache(steps[_RESTORE], "restore")
    with open(_WORKFLOW, encoding="utf-8") as f:
        assert "\n  push:\n    branches: [main]\n" in f.read()
    cond = next(ln for ln in steps[_SAVE] if ln.startswith("        if: "))[len("        if: ") :]
    for clause in ("always()", "github.event_name != 'pull_request'", "github.ref == 'refs/heads/main'"):
        assert clause in cond.split(" && "), (clause, cond)
    assert _uses_cache(steps[_SAVE], "save")
    assert not _uses_combined_cache(steps[_RESTORE] + steps[_SAVE])


# --ler-sample (issue #5578): a run that changed the stack that measures the
# claims used to re-measure every one of them before the merge, and no longer
# fit the job. It now re-measures a few, and the weekly runs re-measure all.


def _claims_repo(tmp_path, n=12):
    """Build a board of `n` entries that carry an ler claim and one that does not."""
    root = str(tmp_path)
    slugs = [f"s{i:02d}-1-1" for i in range(n)]
    for s in slugs:
        _write(root, f"codes/{s}.json", json.dumps({"name": s, "circuit": {"ler": LER}}))
    _write(root, "codes/plain-1-1.json", json.dumps({"name": "plain-1-1"}))
    return root, slugs


def test_sample_measures_k_claims_and_says_which(tmp_path, monkeypatch, capsys):
    root, slugs = _claims_repo(tmp_path)
    rc, measured = _run(monkeypatch, ["--root", root, "--ler-sample", "3", "--ler-seed", "5578"])
    assert rc == 0 and len(measured) == 3 and set(measured) < set(slugs)
    out = capsys.readouterr().out
    assert f"re-measuring a sample of 3 of 12 claims (seed 5578): {', '.join(measured)}" in out
    skipped = [ln for ln in out.splitlines() if "ler outside this run's sample" in ln]
    assert len(skipped) == 9 and all(ln.startswith("PASS") for ln in skipped)
    assert not any("plain-1-1" in ln for ln in skipped), "an entry with no claim is not a skipped claim"


def test_the_same_seed_draws_the_same_claims(tmp_path, monkeypatch):
    """A re-run of one pull request cannot re-roll a claim that failed."""
    root, _ = _claims_repo(tmp_path)
    argv = ["--root", root, "--ler-sample", "3", "--ler-seed", "5578"]
    assert _run(monkeypatch, argv)[1] == _run(monkeypatch, argv)[1]


def test_the_sample_moves_with_the_seed(tmp_path, monkeypatch):
    """No claim is out of the sample's reach: other pull requests draw other claims."""
    root, slugs = _claims_repo(tmp_path)
    seen = set()
    for seed in range(40):
        measured = _run(monkeypatch, ["--root", root, "--ler-sample", "3", "--ler-seed", str(seed)])[1]
        assert len(measured) == 3
        seen |= set(measured)
    assert seen == set(slugs)


def test_ler_sample_depends_on_nothing_but_its_arguments():
    claims = [f"s{i:02d}-1-1" for i in range(12)]
    want = VA.ler_sample(claims, 3, 5578)
    assert VA.ler_sample(list(reversed(claims)), 3, 5578) == want, "not on the order given"
    assert VA.ler_sample(claims + claims, 3, 5578) == want, "nor on a slug given twice"
    assert VA.ler_sample(claims, 0, 5578) == set()
    assert VA.ler_sample(claims, 99, 5578) == set(claims)
    assert VA.ler_sample([], 3, 5578) == set()
    # Pinned, so that a change to how the draw is made is a deliberate one:
    # it changes which claims every open pull request re-measures.
    assert sorted(want) == PINNED_SAMPLE


def test_sample_adds_to_what_the_base_selects(tmp_path, monkeypatch, capsys):
    """Entries the run changed are re-measured whether or not they are drawn."""
    root = _repo(tmp_path)  # a and b changed since main; c did not
    base = ["--root", root, "--ler-base", "main"]
    assert _run(monkeypatch, base)[1] == ["a-1-1", "b-1-1"]
    for seed in range(8):
        measured = _run(monkeypatch, [*base, "--ler-sample", "1", "--ler-seed", str(seed)])[1]
        assert {"a-1-1", "b-1-1"} <= set(measured), (seed, measured)
    assert _run(monkeypatch, [*base, "--ler-sample", "3"])[1] == ["a-1-1", "b-1-1", "c-1-1"]
    assert "and every entry changed since main" in capsys.readouterr().out


def test_sample_never_narrows_a_base_that_cannot_be_diffed(tmp_path, monkeypatch, capsys):
    """The fallback is everything, and a sample of it would be a silent skip."""
    root = _repo(tmp_path)
    rc, measured = _run(monkeypatch, ["--root", root, "--ler-base", "no-such-ref", "--ler-sample", "1"])
    assert rc == 0 and measured == ["a-1-1", "b-1-1", "c-1-1"]
    out = capsys.readouterr().out
    assert "re-measuring every ler claim" in out and "a sample of" not in out


def test_a_sampled_claim_that_fails_fails_the_run(tmp_path, monkeypatch):
    """And one outside the sample does not: that is the cost the weekly runs carry."""
    root, slugs = _claims_repo(tmp_path)
    bad = slugs[0]
    drawn = next(s for s in range(200) if bad in VA.ler_sample(slugs, 3, s))
    missed = next(s for s in range(200) if bad not in VA.ler_sample(slugs, 3, s))

    def run(seed):
        monkeypatch.setattr(QV, "verify", lambda doc: json.loads(json.dumps(OK_REP)))
        monkeypatch.setattr(VA, "verify_circuit", lambda doc, d: json.loads(json.dumps(OK_CIRC)))
        monkeypatch.setattr(
            VA,
            "verify_ler",
            lambda doc, d: (
                {"ok": True}
                if doc["name"] != bad
                else {"ok": False, "checks": [{"check": "ler_replicates", "ok": False}]}
            ),
        )
        return VA.main(["--root", root, "--ler-sample", "3", "--ler-seed", str(seed)])

    assert run(drawn) == 1
    assert run(missed) == 0


@pytest.mark.parametrize("k", ["-1", "0"])
def test_a_sample_of_nothing_is_refused(tmp_path, monkeypatch, k):
    """Zero would be a flag that turns the re-measure off; leaving the flag out is not that."""
    root, _ = _claims_repo(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, ["--root", root, "--ler-sample", k])


def test_an_entry_that_is_not_an_object_fails_cleanly_under_a_sample(tmp_path, monkeypatch, capsys):
    """The draw reads every entry before the loop does, so it must not be what trips on a bad one."""
    root, _ = _claims_repo(tmp_path)
    _write(root, "codes/list-1-1.json", "[]")
    _write(root, "codes/odd-1-1.json", json.dumps({"name": "odd-1-1", "circuit": "not an object"}))
    bad = {"ok": False, "checks": [{"check": "schema_valid", "ok": False}], "computed": {}, "earned_distance": {}}

    def verify(doc):
        well_formed = isinstance(doc, dict) and isinstance(doc.get("circuit", {}), dict)
        return json.loads(json.dumps(OK_REP if well_formed else bad))

    monkeypatch.setattr(QV, "verify", verify)
    monkeypatch.setattr(VA, "verify_circuit", lambda doc, d: json.loads(json.dumps(OK_CIRC)))
    monkeypatch.setattr(VA, "verify_ler", lambda doc, d: {"ok": True})
    assert VA.main(["--root", root, "--ler-sample", "3", "--ler-seed", "1"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  codes/list-1-1.json" in out and "FAIL  codes/odd-1-1.json" in out
    assert "a sample of 3 of 12 claims" in out, "neither bad entry is a claim to draw"


def test_each_kind_of_run_reaches_the_sweep_meant_for_it():
    """The `if:` lines decide who is sampled and who re-measures everything, so pin them."""
    steps = _workflow_steps()

    def cond(name):
        return next(ln for ln in steps[name] if ln.startswith("        if: "))[len("        if: ") :]

    # The stack sweep is main's: a push that changed the stack, the weekly
    # run, a dispatch. A pull request that changed the stack is the
    # compatibility sweep's (issue #7252).
    assert set(cond(_FULL_SWEEP).split(" || ")) == {
        "github.event_name == 'schedule'",
        "github.event_name == 'workflow_dispatch'",
        "(github.event_name == 'push' && steps.merge.outputs.ler_stack_changed == 'true')",
    }
    # The complements: a push that left the stack alone, and a pull request
    # that left the stack and the closure alone.
    assert cond(_PUSH_SWEEP) == ("github.event_name == 'push' && steps.merge.outputs.ler_stack_changed != 'true'")
    assert cond(_PR_SWEEPS[1]) == (
        "github.event_name == 'pull_request'"
        " && steps.changes.outputs.codes_changed != 'true'"
        " && steps.changes.outputs.ler_stack_changed != 'true'"
        " && steps.changes.outputs.closure_changed != 'true'"
    )
    assert cond(_PR_SWEEPS[0]) == (
        "github.event_name == 'pull_request' && steps.changes.outputs.codes_changed == 'true'"
    )
    # The compatibility sweep runs when its own job found the closure changed.
    assert cond(_COMPAT) == "steps.closure.outputs.closure_changed == 'true'"


def test_a_stack_change_is_sampled_and_the_weekly_run_is_not(tmp_path):
    """Run the stack sweep's shell for each kind of run and read the LER flags back."""
    lines = _workflow_steps()[_FULL_SWEEP]
    for line in (
        '          LER_SAMPLE: "3"',
        "          COVERED: ${{ needs.detect.outputs.covered }}",
        "          RUN_ID: ${{ github.run_id }}",
    ):
        assert line in lines, line
    script = _script(lines)
    push = _verify_all_argv(script, tmp_path, EVENT_NAME="push", COVERED="abc123", **_SAMPLE_ENV)
    assert push == [
        "--ler-base",
        "abc123",
        "--ler-sample",
        "3",
        "--ler-seed",
        "43263400509",
        "--circuit-record",
        _RECORD,
        "--jobs",
        "0",
        "--circuit-jobs",
        "0",
    ], push
    # Every claim is measured by the ler-sweep job for the weekly run, a manual
    # dispatch, and a push with no covered commit to diff against
    # (test_ler_sweep.py pins that job to these runs). (One that is set but
    # cannot be diffed gets the flags, and verify_all's own fallback:
    # test_sample_never_narrows_a_base_that_cannot_be_diffed.)
    for env in (
        {"EVENT_NAME": "schedule"},
        {"EVENT_NAME": "workflow_dispatch"},
        {"EVENT_NAME": "push"},
        {"EVENT_NAME": "push", "COVERED": ""},
    ):
        argv = _verify_all_argv(script, tmp_path, **env, **_SAMPLE_ENV)
        assert argv == ["--ler-elsewhere", "--circuit-record", _RECORD, "--jobs", "0", "--circuit-jobs", "0"], (
            env,
            argv,
        )


def test_ler_elsewhere_measures_nothing_and_says_so(tmp_path, monkeypatch, capsys):
    """Everything but the measured rates still runs, and no line claims a rate was checked."""
    root = _repo(tmp_path)
    rc, measured = _run(monkeypatch, ["--root", root, "--ler-elsewhere"])
    out = capsys.readouterr().out
    assert rc == 0 and measured == []
    assert out.count("ler not measured here (the ler-sweep job of this run measures it)") == 3, out
    for flags in (["--ler-base", "main"], ["--ler-sample", "3"]):
        with pytest.raises(SystemExit):
            VA.main(["--root", root, "--ler-elsewhere", *flags])


def test_only_the_full_sweep_leaves_the_rates_to_another_job():
    """No pull request sweep, and no push sweep with a covered commit, may skip the tier."""
    steps = _workflow_steps()
    users = {name for name, lines in steps.items() if any("--ler-elsewhere" in ln for ln in _code(lines))}
    assert users == {_FULL_SWEEP}, sorted(users)


def test_the_flags_the_workflow_passes_are_ones_verify_all_takes(tmp_path, monkeypatch):
    """A seed is a pull request number or a run id, which is a large integer."""
    root = _repo(tmp_path)
    rc, measured = _run(
        monkeypatch, ["--root", root, "--ler-base", "main", "--ler-sample", "3", "--ler-seed", "43263400509"]
    )
    assert rc == 0 and measured == ["a-1-1", "b-1-1", "c-1-1"]


def test_only_the_stack_sweeps_sample():
    """Every other sweep either diffs against a base it can trust or re-measures everything."""
    steps = _workflow_steps()
    users = {name for name, lines in steps.items() if any("--ler-sample" in ln for ln in _code(lines))}
    assert users == {_FULL_SWEEP, _COMPAT}, sorted(users)


# --shard I/K (issue #7252): the compatibility sweep of a pull request that
# changed the verifier, run as K parallel jobs that together verify every
# entry once and each scan the whole tree for duplicates.


def _pass_slugs(out):
    lines = [ln for ln in out.splitlines() if ln.startswith("PASS  codes/")]
    return sorted(ln.split()[1].removeprefix("codes/").removesuffix(".json") for ln in lines)


def _stub_keys(monkeypatch):
    """Identity keys for the stub entries, which carry no checks for the real ones to read."""
    import hashlib

    def keys(path):
        h = hashlib.sha256(open(path, "rb").read()).hexdigest()
        return {"fingerprint": h, "signature": {"hash": h}}

    monkeypatch.setattr(VA, "_identity_entry", keys)


def test_shards_partition_the_board(tmp_path, monkeypatch, capsys):
    root, slugs = _claims_repo(tmp_path, n=6)
    every = sorted([*slugs, "plain-1-1"])
    _stub_keys(monkeypatch)
    seen = []
    for i in range(3):
        rc, _ = _run(monkeypatch, ["--root", root, "--shard", f"{i}/3"])
        out = capsys.readouterr().out
        assert rc == 0
        mine = _pass_slugs(out)
        assert mine == every[i::3], (i, mine)
        assert sum(1 for ln in out.splitlines() if ln.startswith("SHARD codes/")) == len(every) - len(mine)
        assert f"shard {i}/3 verifies {len(mine)} of {len(every)} entries" in out
        assert f"{len(every) - len(mine)} entries left to the other shards of {i}/3" in out
        seen += mine
    assert sorted(seen) == every, "the shards together verify every entry exactly once"


def test_a_shard_scans_the_other_shards_entries_for_duplicates(tmp_path, capsys):
    """Two identical entries in different shards are reported by both, with the real verifier."""
    root = str(tmp_path)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "72-6-6.json")) as f:
        text = f.read()
    _write(root, "codes/a-72-6-6.json", text)
    _write(root, "codes/b-72-6-6.json", text)
    for i in range(2):
        rc = VA.main(["--root", root, "--shard", f"{i}/2"])
        out = capsys.readouterr().out
        assert rc == 1, out
        assert "IDENTICAL CODES" in out and "codes/a-72-6-6.json" in out and "codes/b-72-6-6.json" in out
        assert _pass_slugs(out) == [["a-72-6-6"], ["b-72-6-6"]][i]


@pytest.mark.parametrize("spec", ["3/3", "a/b", "1/0", "-1/2", "2", "0/-1"])
def test_a_bad_shard_is_refused(tmp_path, monkeypatch, spec):
    root, _ = _claims_repo(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, ["--root", root, "--shard", spec])


def test_a_shard_is_not_combined_with_the_base_or_the_record(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    with pytest.raises(SystemExit):
        _run(monkeypatch, ["--root", root, "--shard", "0/2", "--board-base", "main"])
    with pytest.raises(SystemExit):
        _run(monkeypatch, ["--root", root, "--shard", "0/2", "--circuit-record", str(tmp_path / "r.json")])


def test_a_shard_measures_only_its_own_sampled_claims(tmp_path, monkeypatch):
    """The sample is drawn across the board, so the shards together measure exactly it."""
    root, slugs = _claims_repo(tmp_path)
    every = sorted([*slugs, "plain-1-1"])
    _stub_keys(monkeypatch)
    measured = []
    for i in range(2):
        rc, got = _run(monkeypatch, ["--root", root, "--shard", f"{i}/2", "--ler-sample", "3", "--ler-seed", "5578"])
        assert rc == 0
        assert got == sorted(set(PINNED_SAMPLE) & set(every[i::2])), (i, got)
        measured += got
    assert sorted(measured) == PINNED_SAMPLE


def test_the_compatibility_sweep_shards_and_samples_a_stack_change(tmp_path):
    """Run the compatibility step's shell and read the flags back."""
    steps = _workflow_steps()
    lines = steps[_COMPAT]
    for line in (
        "          SHARD: ${{ matrix.shard }}",
        "          LER_STACK_CHANGED: ${{ steps.closure.outputs.ler_stack_changed }}",
        "          PR_NUMBER: ${{ github.event.pull_request.number }}",
        '          LER_SAMPLE: "3"',
    ):
        assert line in lines, line
    script = _script(lines)
    plain = _verify_all_argv(script, tmp_path, **_COMPAT_ENV)
    want = ["--ler-base", "origin/main", "--circuit-base", "origin/main", "--shard", "1/4"]
    assert plain == [*want, "--jobs", "0", "--circuit-jobs", "0"], plain
    sampled = _verify_all_argv(script, tmp_path, **{**_COMPAT_ENV, "LER_STACK_CHANGED": "true"})
    assert sampled == [*plain[:6], "--ler-sample", "3", "--ler-seed", "5578", *plain[6:]], sampled
    assert "--board-base" not in plain and "--circuit-record" not in sampled
    # the matrix and SHARDS agree, so the shards partition the board
    with open(_WORKFLOW, encoding="utf-8") as f:
        text = f.read()
    shards = re.search(r"^        shard: \[([0-9, ]+)\]$", text, re.M)
    count = re.search(r'^      SHARDS: "(\d+)"$', text, re.M)
    assert shards and count, "compat-sweep needs a `shard:` matrix and a SHARDS env"
    listed = [int(x) for x in shards.group(1).split(",")]
    assert listed == list(range(int(count.group(1)))), (listed, count.group(1))
    # the job runs on pull requests only, and its summary waits on every shard
    assert "\n  compat-sweep:\n    needs: detect\n    if: (github.event_name != 'schedule' || github.repository == 'unitaryfoundation/qldpc-challenge') && (github.event_name == 'pull_request' && needs.detect.outputs.closure_changed == 'true')\n" in text
    summary = "\n  compat-summary:\n    needs: [detect, compat-sweep]\n    if: (github.event_name != 'schedule' || github.repository == 'unitaryfoundation/qldpc-challenge') && (always() && github.event_name == 'pull_request')\n"
    assert summary in text


def test_the_closure_covers_the_stack_and_the_manifest():
    """CLOSURE in verify.yml is what makes a pull request pay the compatibility sweep."""
    with open(_WORKFLOW, encoding="utf-8") as f:
        text = f.read()
    match = re.search(r"^\s+CLOSURE:\s*(.+?)\s*$", text, re.M)
    assert match, "verify.yml: no CLOSURE env entry"
    closure = match.group(1).split()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "verify", "validator_manifest.json"), encoding="utf-8") as f:
        pinned = set(json.load(f)["files"])

    def covered(rel):
        return any(rel == c or rel.startswith(c.rstrip("/") + "/") for c in closure)

    uncovered = sorted(rel for rel in set(VA.CIRCUIT_STACK) | pinned if not covered(rel))
    assert not uncovered, f"CLOSURE in verify.yml does not cover {uncovered}"
    # detect decides for the fan-out jobs, and verify and compat-sweep make the same diff themselves;
    # verify's is in the script its `detect changed code submissions` step runs (issue #9074)
    with open(os.path.join(root, "verify", "ci_detect_changes.sh"), encoding="utf-8") as f:
        text += f.read()
    assert text.count("...HEAD -- $CLOSURE; then") == 3, "every job that diffs the closure does it the same way"


PINNED_SAMPLE = ["s04-1-1", "s05-1-1", "s11-1-1"]


# The board memo (issue #5578): the runs on main carry one between them, and
# site.yml and reproduce.yml hand one to a step. A code submission has none:
# its sweep and gate each read the unchanged board lightly. Which step may
# name the directory is this file's to say, so read it back.

_CODE_SWEEP = _PR_SWEEPS[0]
_GATE = "distance refutation gate (trusted verifier for code changes)"
_SEARCH_RESTORE = "restore completed searches"
_MEMO = "          QLDPC_BOARD_CACHE: ${{ runner.temp }}/board-memo"
# The memo runs on main carry between them (issue #7253): a workspace path,
# restored on a push and saved from main, as the circuit record is.
_MAIN_MEMO = "          QLDPC_BOARD_CACHE: ${{ github.workspace }}/board-memo"
_MEMO_RESTORE = "restore the board memo (push to main)"
_MEMO_SAVE = "save the board memo (runs on main)"
_SITE_WORKFLOW = os.path.join(os.path.dirname(_WORKFLOW), "site.yml")


def _every_workflow():
    """Return {file name: its lines without comments} for every workflow in the repository."""
    directory = os.path.dirname(_WORKFLOW)
    code = {}
    for name in sorted(os.listdir(directory)):
        with open(os.path.join(directory, name), encoding="utf-8") as f:
            code[name] = _code(f.read().splitlines())
    return code


def test_no_pull_request_step_of_verify_is_handed_a_board_memo():
    """A code submission reads the base board lightly, so its sweep and gate share nothing.

    The two sweeps that run on main carry a memo of their own between runs
    (issue #7253), under a workspace path the next test pins. The sweep of a
    code submission verifies what changed (--board-base) and the gate reads
    the base board's keys for itself (qldpc_verify.board_for_comparison).
    """
    steps = _workflow_steps()
    users = [name for name, lines in steps.items() if any("QLDPC_BOARD_CACHE" in ln for ln in _code(lines))]
    assert users == [_PUSH_SWEEP, _FULL_SWEEP], users
    for name in (_CODE_SWEEP, _GATE):
        assert "        working-directory: trusted" in steps[name], name
        assert not any("continue-on-error" in ln for ln in _code(steps[name])), name

    def cond(name):
        return next(ln for ln in steps[name] if ln.startswith("        if: "))

    # The gate runs exactly when the sweep ran, and only after it succeeded:
    # the same `if:`, with no always() to outlive a sweep that failed.
    assert cond(_GATE) == cond(_CODE_SWEEP) and "always()" not in cond(_GATE)
    # Every mention in every workflow, not only in the named steps of this
    # one: no job-level or workflow-level env sets it. reproduce.yml hands
    # it to a single step on the pull request terms (issue #5578, change G):
    # a step-level env, the directory emptied by the first line of that
    # step's script, and no cache or artifact path naming it. verify.yml's
    # two main sweeps and site.yml's build name the carried memo.
    workflows = _every_workflow()
    mentions = [(wf, ln.strip()) for wf, lines in workflows.items() for ln in lines if "QLDPC_BOARD_CACHE" in ln]
    assert mentions == [
        ("reproduce.yml", _MEMO.strip()),
        ("reproduce.yml", 'rm -rf "$QLDPC_BOARD_CACHE"'),
        ("site.yml", _MAIN_MEMO.strip()),
        ("verify.yml", _MAIN_MEMO.strip()),
        ("verify.yml", _MAIN_MEMO.strip()),
        ("verify.yml", 'rm -rf "$QLDPC_BOARD_CACHE"'),
    ], mentions
    reproduce = workflows["reproduce.yml"]
    env_at = next(i for i, ln in enumerate(reproduce) if ln == _MEMO)
    assert reproduce[env_at - 1] == "        env:" and reproduce[env_at + 1] == "        run: |"
    assert reproduce[env_at + 3].strip() == 'rm -rf "$QLDPC_BOARD_CACHE"'
    assert not any(("runner.temp" in ln or "board-memo" in ln) and ln != _MEMO for ln in reproduce), (
        "reproduce.yml names the memo directory only in that env line"
    )
    # verify.yml keeps no memo under the runner's temp directory.
    temp = [ln for ln in workflows["verify.yml"] if "runner.temp" in ln or "RUNNER_TEMP" in ln or "_temp" in ln]
    assert temp == [], temp

    # No pull request step names the carried memo: the steps that do are
    # the two main sweeps and the two cache steps.
    def names_carried(ln):
        return "workspace }}/board-memo" in ln or ln.strip() == "path: board-memo" or "board-memo-" in ln

    carried = [name for name, lines in steps.items() if any(names_carried(ln) for ln in _code(lines))]
    assert carried == [_MEMO_RESTORE, _PUSH_SWEEP, _FULL_SWEEP, _MEMO_SAVE], carried


def test_the_carried_board_memo_is_restored_and_saved_only_on_main():
    """The structural record of issue #7253 lives on the circuit record's terms."""
    steps = _workflow_steps()
    assert "        if: github.event_name == 'push'" in steps[_MEMO_RESTORE]
    assert _uses_cache(steps[_MEMO_RESTORE], "restore")
    assert [ln.strip() for ln in steps[_MEMO_RESTORE] if ln.strip().startswith("path:")] == ["path: board-memo"]
    cond = next(ln for ln in steps[_MEMO_SAVE] if ln.startswith("        if: "))[len("        if: ") :]
    # not on a push: site.yml saves the memo as main moves (issue #16877)
    for clause in (
        "always()",
        "github.event_name != 'pull_request'",
        "github.event_name != 'push'",
        "github.ref == 'refs/heads/main'",
    ):
        assert clause in cond.split(" && "), (clause, cond)
    assert "hashFiles" not in cond
    assert _uses_cache(steps[_MEMO_SAVE], "save")
    assert not _uses_combined_cache(steps[_MEMO_RESTORE] + steps[_MEMO_SAVE])
    # Both main sweeps read the restored directory, and nothing in between
    # them and the restore is a pull request step.
    for name in (_PUSH_SWEEP, _FULL_SWEEP):
        assert _MAIN_MEMO in steps[name], name
    names = list(steps)
    assert names.index(_MEMO_RESTORE) < names.index(_PUSH_SWEEP) < names.index(_FULL_SWEEP) < names.index(_MEMO_SAVE)
    for name in names[names.index(_MEMO_RESTORE) + 1 : names.index(_PUSH_SWEEP)]:
        cond = next((ln[len("        if: ") :] for ln in steps[name] if ln.startswith("        if: ")), "")
        assert _cannot_run_on_a_code_submission(cond), (name, cond)


def test_the_full_sweep_empties_the_memo_except_on_a_push(tmp_path):
    """A push extends the restored memo; the schedule and a dispatch start empty.

    A pull request no longer reaches this step (issue #7252 moved its sweep
    to the compat-sweep job); the case is kept so that the script's default
    branch is seen to empty the directory for anything that is not a push.
    """
    script = _script(_workflow_steps()[_FULL_SWEEP])
    kinds = (("push", True), ("pull_request", False), ("schedule", False), ("workflow_dispatch", False))
    for event, survives in kinds:
        memo = tmp_path / f"memo-{event}"
        (memo / "ab").mkdir(parents=True)
        (memo / "ab" / "planted.json").write_text("{}")
        _verify_all_argv(
            script, tmp_path, EVENT_NAME=event, COVERED="abc123", QLDPC_BOARD_CACHE=str(memo), **_SAMPLE_ENV
        )
        assert memo.exists() is survives, event


def test_the_site_build_reads_and_saves_the_carried_memo():
    """site.yml runs on pushes to main only, and hands the memo to the one step that builds."""
    with open(_SITE_WORKFLOW, encoding="utf-8") as f:
        text = f.read()
    lines = _code(text.splitlines())
    assert "\non:\n  push:\n    branches: [main]\n" in text
    assert "pull_request" not in text and "schedule" not in text and "workflow_dispatch" not in text
    assert lines.count(_MAIN_MEMO) == 1
    env_at = lines.index(_MAIN_MEMO)
    assert lines[env_at - 1] == "        env:" and lines[env_at + 1] == "        run: |"
    assert not any("rm -rf" in ln and "QLDPC_BOARD_CACHE" in ln for ln in lines)
    assert _uses_cache(lines, "restore") and _uses_cache(lines, "save") and not _uses_combined_cache(lines)
    # the two cache steps point at the memo; the Pages artifact step has a
    # path of its own (docs, issue #8063) and is not a cache
    paths, under_cache = [], False
    for ln in lines:
        s = ln.strip()
        if s.startswith("uses:"):
            under_cache = s.startswith("uses: actions/cache/")
        elif s.startswith("path:") and under_cache:
            paths.append(s)
    assert paths == ["path: board-memo", "path: board-memo"], paths
    keys = [ln.strip() for ln in lines if ln.strip().startswith("key:")]
    assert all(k.startswith("key: board-memo-") for k in keys) and len(keys) == 2, keys


_SITE_MEMO_COUNT = "decide whether to save the board memo"
_SITE_MEMO_SAVE = "save the board memo (main)"


def test_a_failed_memo_save_cannot_block_the_deploy():
    """The deploy job needs the build job, so what follows the Pages upload may not fail it.

    On Dec 22 hashFiles() timed out in the save step's `if:` and a finished
    build was not published (issue #16877). continue-on-error is not relied
    on for an expression, so the condition reads a step output instead.
    """
    steps = _workflow_steps(_SITE_WORKFLOW)
    names = list(steps)
    upload = names.index("upload the built site as the Pages artifact")
    count, save = names.index(_SITE_MEMO_COUNT), names.index(_SITE_MEMO_SAVE)
    assert upload < count == save - 1
    for name in (_SITE_MEMO_COUNT, _SITE_MEMO_SAVE):
        assert "        continue-on-error: true" in steps[name], name
        assert any(ln.startswith("        timeout-minutes: ") for ln in steps[name]), name
    cond = next(ln for ln in steps[_SITE_MEMO_SAVE] if ln.startswith("        if: "))[len("        if: ") :]
    assert cond == "always() && github.ref == 'refs/heads/main' && steps.memo.outputs.save == 'true'"
    assert "        id: memo" in steps[_SITE_MEMO_COUNT]
    with open(_SITE_WORKFLOW, encoding="utf-8") as f:
        assert not any("hashFiles(" in ln for ln in _code(f.read().splitlines()))


@pytest.mark.parametrize("new, saved", [(0, False), (499, False), (500, True)])
def test_the_site_build_saves_the_memo_once_enough_reports_are_new(tmp_path, new, saved):
    """Run the step's own script over a memo with old reports and ``new`` new ones."""
    script = _script(_workflow_steps(_SITE_WORKFLOW)[_SITE_MEMO_COUNT])
    memo = tmp_path / "board-memo" / "ab"
    memo.mkdir(parents=True)
    for i in range(600 + new):
        path = memo / f"{i}.json"
        path.write_text("{}")
        os.utime(path, (1000, 1000) if i < 600 else (3000, 3000))
    (tmp_path / "memo-start").write_text("")
    os.utime(tmp_path / "memo-start", (2000, 2000))
    out = tmp_path / "output"
    out.write_text("")
    env = {**os.environ, "RUNNER_TEMP": str(tmp_path), "GITHUB_OUTPUT": str(out)}
    subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=env, check=True)
    assert out.read_text() == ("save=true\n" if saved else "")


def test_the_code_submission_sweep_verifies_what_changed(tmp_path):
    """--board-base on the trusted sweep; verify_all voids it if the stack differs from the base."""
    argv = _verify_all_argv(_script(_workflow_steps()[_CODE_SWEEP]), tmp_path, BASE_REF="origin/main")
    assert argv[argv.index("--board-base") + 1] == "origin/main", argv
    assert argv[argv.index("--root") + 1] == "../submitted", argv


def _cannot_run_on_a_code_submission(cond):
    """Say whether an `if:` rules out a pull request that changes codes/ or circuits/."""
    rules_out = {
        "github.event_name == 'push'",
        "github.event_name == 'schedule'",
        "github.event_name == 'workflow_dispatch'",
        "github.event_name != 'pull_request'",
        "steps.changes.outputs.codes_changed != 'true'",
    }
    alternatives = [alt.strip().strip("()") for alt in cond.split(" || ")]
    return bool(cond) and all(rules_out & set(alt.split(" && ")) for alt in alternatives)


def test_only_the_search_cache_restore_runs_between_the_sweep_and_its_gate():
    """What runs between the trusted sweep and the trusted gate is pinned.

    On a code submission that is one step: the restore of the search cache,
    which a contributor can write. It is handed the path search-cache in the
    workspace and nothing else, and it sits immediately before the gate that
    reads it. Every other step between the two belongs to some other kind of
    run.
    """
    steps = _workflow_steps()
    names = list(steps)
    lo, hi = names.index(_CODE_SWEEP), names.index(_GATE)
    assert lo < hi and names[hi - 1] == _SEARCH_RESTORE
    restore = _code(steps[_SEARCH_RESTORE])
    assert _uses_cache(restore, "restore")
    assert [ln.strip() for ln in restore if ln.strip().startswith("path:")] == ["path: search-cache"]
    for name in names[lo + 1 : hi - 1]:
        cond = next((ln[len("        if: ") :] for ln in steps[name] if ln.startswith("        if: ")), "")
        assert _cannot_run_on_a_code_submission(cond), (name, cond)
    # _workflow_steps only sees named steps: make sure there is no other kind here.
    with open(_WORKFLOW, encoding="utf-8") as f:
        lines = f.read().splitlines()
    span = lines[lines.index(f"      - name: {_CODE_SWEEP}") : lines.index(f"      - name: {_GATE}")]
    assert all(ln.startswith("      - name: ") for ln in span if ln.startswith("      - "))


@pytest.mark.parametrize(
    "cond, expected",
    [
        ("github.event_name == 'push'", True),
        ("always() && github.event_name != 'pull_request' && github.ref == 'refs/heads/main'", True),
        ("github.event_name == 'pull_request' && steps.changes.outputs.codes_changed != 'true'", True),
        ("github.event_name == 'schedule' || (github.event_name == 'push' && steps.merge.outputs.x == 'true')", True),
        ("", False),
        ("always()", False),
        ("github.event_name == 'pull_request' && steps.changes.outputs.codes_changed == 'true'", False),
        ("github.event_name == 'push' || github.event_name == 'pull_request'", False),
        ("github.event_name == 'pull_request' && steps.changes.outputs.data_only == 'true'", False),
    ],
)
def test_the_condition_reader_fails_closed(cond, expected):
    """The reader above is the check, so it has to refuse what it does not recognise."""
    assert _cannot_run_on_a_code_submission(cond) is expected


# --board-base REF (issue #5578, change C): an entry the run did not change
# keeps the base branch's structural verdict and only its identity keys are
# computed; the entries it changed, and the entries that name them, are
# verified in full; the flag is void when the verifier stack differs from
# REF or the diff fails.
def _run_board(monkeypatch, argv, identity=None, stack_changed=False):
    verified = []  # the repo's entries; the fixtures verify as well

    def fake_verify(doc):
        if doc["name"].endswith("-1-1"):
            verified.append(doc["name"])
        return json.loads(json.dumps(OK_REP))

    monkeypatch.setattr(QV, "verify", fake_verify)
    monkeypatch.setattr(VA, "verify_circuit", lambda doc, d: json.loads(json.dumps(OK_CIRC)))
    monkeypatch.setattr(VA, "verify_ler", lambda doc, d: {"ok": True})
    monkeypatch.setattr(VA, "circuit_stack_changed", lambda base: stack_changed)
    monkeypatch.setattr(
        VA,
        "identity_keys",
        identity
        or (
            lambda doc: {
                "fingerprint": "fp-" + doc["name"],
                "signature": {"hash": "sig-" + doc["name"]},
                "css_equivalent": None,
            }
        ),
    )
    rc = VA.main(argv)
    return rc, sorted(verified)


def test_board_base_verifies_the_changed_entries_and_scans_the_rest(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path)
    rc, verified = _run_board(
        monkeypatch, ["--root", root, "--board-base", "main", "--ler-base", "main", "--circuit-base", "main"]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert verified == ["a-1-1", "b-1-1"]  # a's JSON and b's circuit changed
    assert "BASE  codes/c-1-1.json  -> unchanged since main" in out
    import re

    assert re.search(r"\n\d+/\d+ passed; 1 unchanged since main keep the base branch's verdict", out)


def test_board_base_verifies_an_entry_that_names_a_changed_one(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    _git(root, "checkout", "-q", "main")
    _write(root, "codes/d-1-1.json", json.dumps({"name": "d-1-1", "partner": "a-1-1"}))
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "a partner")
    _git(root, "checkout", "-q", "pr")
    _git(root, "merge", "-q", "main")
    rc, verified = _run_board(monkeypatch, ["--root", root, "--board-base", "main"])
    assert rc == 0 and verified == ["a-1-1", "b-1-1", "d-1-1"]


def test_board_base_is_void_when_the_stack_or_the_diff_is_not_the_bases(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path)
    rc, verified = _run_board(monkeypatch, ["--root", root, "--board-base", "no-such-ref"])
    assert rc == 0 and verified == ["a-1-1", "b-1-1", "c-1-1"]
    rc, verified = _run_board(monkeypatch, ["--root", root, "--board-base", "main"], stack_changed=True)
    out = capsys.readouterr().out
    assert rc == 0 and verified == ["a-1-1", "b-1-1", "c-1-1"]
    assert "verifier stack differs from main" in out


def test_board_base_still_catches_a_duplicate_among_unchanged_entries(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path)
    _git(root, "checkout", "-q", "main")
    _write(root, "codes/e-1-1.json", json.dumps({"name": "e-1-1", "circuit": {"ler": LER}}))
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "another unchanged entry")
    _git(root, "checkout", "-q", "pr")
    _git(root, "merge", "-q", "main")
    same = lambda doc: {
        "fingerprint": "shared",
        "signature": {"hash": "shared"},  # noqa: E731
        "css_equivalent": None,
    }
    rc, verified = _run_board(monkeypatch, ["--root", root, "--board-base", "main"], identity=same)
    out = capsys.readouterr().out
    assert verified == ["a-1-1", "b-1-1"]
    assert rc == 1 and "IDENTICAL CODES" in out and "codes/c-1-1.json, codes/e-1-1.json" in out


def test_board_base_verifies_an_entry_whose_keys_cannot_be_computed(tmp_path, monkeypatch):
    root = _repo(tmp_path)

    def broken(doc):
        if doc["name"] == "c-1-1":
            raise KeyError("checks")
        return {"fingerprint": doc["name"], "signature": {"hash": doc["name"]}, "css_equivalent": None}

    rc, verified = _run_board(monkeypatch, ["--root", root, "--board-base", "main"], identity=broken)
    assert rc == 0 and verified == ["a-1-1", "b-1-1", "c-1-1"]


def test_jobs_must_be_zero_or_positive():
    with pytest.raises(SystemExit):
        VA.main(["--jobs", "-1"])


def test_identity_keys_are_the_ones_verify_records():
    fixtures = os.path.join(os.path.dirname(__file__), "fixtures")
    checked = 0
    for name in sorted(os.listdir(fixtures)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(fixtures, name), encoding="utf-8") as f:
            doc = json.load(f)
        rep = QV.verify(doc)
        if not rep.get("ok") or "fingerprint" not in rep:
            continue
        keys = QV.identity_keys(doc)
        assert keys["fingerprint"] == rep["fingerprint"], name
        assert keys["signature"]["hash"] == rep["signature"]["hash"], name
        ceq = rep.get("css_equivalent")
        if ceq:
            assert keys["css_equivalent"]["fingerprints"] == ceq["fingerprints"], name
            assert keys["css_equivalent"]["signatures"] == ceq["signatures"], name
        else:
            assert keys["css_equivalent"] is None, name
        checked += 1
    assert checked >= 3


def test_board_base_entries_are_left_out_of_the_circuit_pool(tmp_path, monkeypatch, capsys):
    """#6666's first run: the pool's selection read a verdict from an entry that carries none."""
    root = _repo(tmp_path)
    pooled = []
    monkeypatch.setattr(VA, "circuit_workers", lambda jobs, n: 2)

    def in_process(jobs, workers, done):
        out = {}
        for slug, doc, d in jobs:
            pooled.append(slug)
            out[slug] = VA.verify_circuit(doc, d)
            done(slug, out[slug])
        return out

    monkeypatch.setattr(VA, "check_circuits_in_pool", in_process)
    rc, verified = _run_board(
        monkeypatch, ["--root", root, "--board-base", "main", "--circuit-base", "main", "--circuit-jobs", "2"]
    )
    out = capsys.readouterr().out
    assert rc == 0 and verified == ["a-1-1", "b-1-1"]
    assert sorted(pooled) == ["a-1-1", "b-1-1"]  # c-1-1 kept the base's verdict
    assert "BASE  codes/c-1-1.json" in out


def test_a_sampled_run_does_not_apply_board_base(tmp_path, monkeypatch, capsys):
    """The sample draws from every claim and re-measures what it draws, so every entry is verified."""
    root = _repo(tmp_path)
    rc, verified = _run_board(
        monkeypatch,
        ["--root", root, "--board-base", "main", "--ler-base", "main", "--ler-sample", "1", "--ler-seed", "7"],
    )
    out = capsys.readouterr().out
    assert rc == 0 and verified == ["a-1-1", "b-1-1", "c-1-1"]
    assert "--board-base main is not applied" in out and "BASE  " not in out
