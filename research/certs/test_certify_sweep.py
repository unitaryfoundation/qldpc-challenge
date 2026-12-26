"""The certification sweep opens the queue head it can use, files what closes, and never guesses.

Selection skips what a certificate at d cannot help (stabilizer entries, side
values that differ from d), what is already filed, and what an earlier attempt
settled at this budget. A closed record is filed in the #3666 shape: the proof
block stripped, a batch row for a proof_log certificate. A refuted side is a
refutation, not a certificate (issue #4148).
"""

import importlib.util
import json
import os
import time
import types

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))


def _script():
    spec = importlib.util.spec_from_file_location("certify_sweep_script", os.path.join(_HERE, "certify_sweep.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(slug, n=12, d=2, code_type="CSS", x=None, z=None, band="A", position=1):
    return {
        "slug": slug,
        "code_type": code_type,
        "n": n,
        "k": 2,
        "d": d,
        "band": band,
        "position": position,
        "record": True,
        "sides": {"X": {"value": d if x is None else x}, "Z": {"value": d if z is None else z}}
        if code_type == "CSS"
        else {"P": {"value": d}},
    }


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def test_selection_skips_what_the_sweep_cannot_use(tmp_path):
    S = _script()
    codes, certs = str(tmp_path / "codes"), str(tmp_path / "certs")
    slugs = ("plain", "filed", "mismatch", "timed", "errored", "refuted", "landed", "stale", "stab", "short", "one")
    for slug in slugs:
        _write(os.path.join(codes, slug + ".json"), {"n": 12})
    _write(os.path.join(certs, "filed.json"), {"d_exact": True})
    queue = {
        "entries": [
            _row("stab", code_type="stabilizer"),
            _row("filed"),
            _row("mismatch", x=3),
            _row("timed"),
            _row("errored"),
            _row("refuted"),
            _row("landed"),
            _row("stale"),
            _row("gone"),
            _row("short"),
            _row("one", d=1, x=1, z=1),
            _row("plain"),
        ]
    }
    last = {
        "timed": {"outcome": "timeout", "tlim": 600, "date": "2026-10-20"},
        "errored": {"outcome": "error", "tlim": 900, "date": "2026-10-20"},
        "refuted": {"outcome": "refuted", "tlim": 600, "date": "2026-10-20"},
        "landed": {"outcome": "exact", "tlim": 600, "date": "2026-10-20"},
        "stale": {"outcome": "exact", "tlim": 600, "date": "2026-09-01"},
        "short": {"outcome": "timeout", "tlim": 60, "date": "2026-10-20"},
    }
    today = "2026-10-26"
    chosen, skipped, reasons = S.select(queue, last=last, tlim=600, certs_dir=certs, codes_dir=codes, today=today)
    assert [r["slug"] for r in chosen] == ["stale", "short", "plain"], (
        "a shorter attempt does not block a longer one, and an exact row older than AWAITING_DAYS lets go"
    )
    assert skipped == {
        "stabilizer": 1,
        "certified": 1,
        "side_mismatch": 1,
        "attempted": 2,
        "refuted": 1,
        "awaiting_pr": 1,
        "not_on_board": 1,
        "d_one": 1,
    }
    assert "differ from d" in reasons["mismatch"] and "timeout at 600" in reasons["timed"]
    # a d = 1 placeholder has no W = d - 1 to ask about: the weekly runs of
    # November 2026 failed on the W = 0 rung such an entry produced
    assert "d = 1" in reasons["one"]
    # --retry reopens what timed out or errored, never what was refuted or already certified
    chosen, skipped, _ = S.select(queue, last=last, tlim=600, certs_dir=certs, codes_dir=codes, retry=True, today=today)
    assert [r["slug"] for r in chosen] == ["timed", "errored", "stale", "short", "plain"]
    # a longer budget reopens a shorter attempt on its own
    chosen, _, _ = S.select(queue, last=last, tlim=1200, certs_dir=certs, codes_dir=codes, today=today)
    assert "timed" in [r["slug"] for r in chosen] and "errored" in [r["slug"] for r in chosen]
    # named slugs: queue order is replaced by the named order, and a slug outside the queue is read from codes/
    _write(
        os.path.join(codes, "extra.json"),
        {"n": 20, "k": 2, "code_type": "CSS", "distance": {"d": 4, "X": {"value": 4}, "Z": {"value": 4}}},
    )
    chosen, _, _ = S.select(
        queue,
        last=last,
        tlim=600,
        certs_dir=certs,
        codes_dir=codes,
        today=today,
        slugs=["extra", "timed", "refuted", "filed"],
    )
    assert [r["slug"] for r in chosen] == ["extra", "timed", "refuted"] and chosen[0]["d"] == 4


def test_the_pr_body_names_what_stage_copied_not_what_the_run_left(tmp_path):
    S = _script()
    out, certs = tmp_path / "out", tmp_path / "certs"
    for slug in ("a", "b"):
        _write(str(out / "certs" / f"{slug}.json"), {"d_exact": True})
    _write(str(certs / "b.json"), {"d_exact": True})  # landed through another PR meanwhile
    assert S.staged_slugs(str(out)) == ["a", "b"], "before stage: the run's output"
    assert S.stage(str(out), certs_dir=str(certs)) == (["a"], ["b"])
    assert S.staged_slugs(str(out)) == ["a"], "after stage: what the diff carries"


def _proof(sha, clauses, proved=True):
    pr = {
        "cnf": {"sha256": sha, "clauses": clauses, "vars": 10, "bytes": 100},
        "solve_secs": 0.5,
        "check_secs": 0.2,
        "proved": proved,
        "status": "UNSAT",
        "verified": proved,
        "proof": {"bytes": 95, "path": None},
        "trimmed": {"bytes": 419, "path": "/tmp/x"},
        "xor_chunk": 5,
    }
    if not proved:
        pr.update(status="TIMEOUT", detail="kissat did not finish in 600s")
    return pr


def _record(level="proof_log"):
    sides = {
        s: {
            "value": 2,
            "exact": True,
            "status": "UNSAT",
            "secs": 0.1,
            "note": "no logical < 2 exists",
            "proof": _proof(
                "a" * 64 if s == "X" else "b" * 64, 89 if s == "X" else 83, proved=(level == "proof_log" or s == "X")
            ),
        }
        for s in "XZ"
    }
    v = (
        {
            "level": "proof_log",
            "checker": "drat-trim sha256:f58f63b0f76945d4",
            "cnf_sha256": "X=" + "a" * 64 + ";Z=" + "b" * 64,
            "note": "pure-CNF re-encoding refuted by kissat",
            "replay": {"emit": "python verify/replay_proofs.py s", "check": "kissat; drat-trim", "emitter": "side_cnf"},
        }
        if level == "proof_log"
        else {"level": "solver", "note": "proof path did not complete: kissat did not finish"}
    )
    return {
        "name": "s",
        "d": 2,
        "d_exact": True,
        "encoding": "selector",
        "logical_classes": 2,
        "sides": sides,
        "solver": "CryptoMiniSat 5.14 SAT",
        "symmetry": False,
        "tlim_per_solve": 600,
        "verification": v,
    }


def test_the_filed_certificate_is_the_record_without_its_proof_blocks():
    S = _script()
    rec = _record()
    cert = S.certificate(rec)
    assert "proof" not in cert["sides"]["X"] and "proof" in rec["sides"]["X"], "the input is left alone"
    assert cert["verification"]["level"] == "proof_log" and cert["d_exact"] is True
    assert set(cert) == set(rec)
    row = S.batch_row("s", 12, rec)
    assert row == {
        "slug": "s",
        "n": 12,
        "level": "proof_log",
        "cnf_sha256": rec["verification"]["cnf_sha256"],
        "detail": rec["verification"]["note"],
        "X_cnf_clauses": 89,
        "X_proof_bytes": 95,
        "X_trimmed_bytes": 419,
        "X_solve_secs": 0.5,
        "X_check_secs": 0.2,
        "Z_cnf_clauses": 83,
        "Z_proof_bytes": 95,
        "Z_trimmed_bytes": 419,
        "Z_solve_secs": 0.5,
        "Z_check_secs": 0.2,
    }
    assert S.batch_row("s", 12, _record("solver")) is None, "only a proof_log certificate gets a batch row"
    assert S.classify(rec) == "exact"
    sat = _record()
    sat["d_exact"] = False
    sat["sides"]["Z"].update(status="SAT", exact=False, witness=[0, 1])
    assert S.classify(sat) == "refuted"
    att = S.attempt_row(_row("s"), sat, tlim=600, date="2026-10-27", head="h", url=None, secs=1.0)
    assert att["outcome"] == "refuted" and att["witness"] == {"Z": [0, 1]} and att["level"] is None
    timed = _record()
    timed["d_exact"] = False
    timed["sides"]["X"].update(status="TIMEOUT", exact=False)
    assert S.classify(timed) == "timeout"
    err = S.attempt_row(
        _row("s"),
        None,
        tlim=600,
        date="2026-10-27",
        head="h",
        url=None,
        secs=1.0,
        error="X side: pairing set spans 1 of 2 logical classes",
    )
    assert err["outcome"] == "error" and err["note"].startswith("X side")


def test_a_run_files_what_closes_logs_every_attempt_and_exits_three_on_a_refutation(tmp_path):
    S = _script()
    codes, certs, out = str(tmp_path / "codes"), str(tmp_path / "certs"), str(tmp_path / "out")
    os.makedirs(certs)
    for slug in ("closes", "times-out", "refutes", "breaks"):
        _write(
            os.path.join(codes, slug + ".json"),
            {"n": 12, "k": 2, "code_type": "CSS", "distance": {"d": 2, "X": {"value": 2}, "Z": {"value": 2}}},
        )
    queue = {
        "date": "2026-10-27",
        "head": "q",
        "entries": [_row("closes"), _row("times-out"), _row("refutes"), _row("breaks")],
    }

    def certify(doc, tlim, proof_dir, slug):
        assert os.path.isdir(proof_dir)
        rec = _record()
        if slug == "times-out":
            rec["d_exact"] = False
            rec["sides"]["Z"].update(status="TIMEOUT", exact=False)
        if slug == "refutes":
            rec["d_exact"] = False
            rec["sides"]["X"].update(status="SAT", exact=False, witness=[3])
        if slug == "breaks":
            raise ValueError("Z side: the XOR encoding says UNSAT and the pure-CNF encoding says SAT")
        return rec

    attempts = str(tmp_path / "attempts.jsonl")
    m = S.run_sweep(
        queue=queue,
        out_dir=out,
        attempts_path=attempts,
        tlim=600,
        job_seconds=1000,
        certs_dir=certs,
        codes_dir=codes,
        certify=certify,
        tools=lambda: {"kissat": "4.0.4", "drat_trim": "x"},
    )
    assert m["outcomes"] == {"exact": 1, "timeout": 1, "refuted": 1, "error": 1} and m["staged"] == ["closes"]
    rows = S.load_jsonl(attempts)
    assert [r["slug"] for r in rows] == ["closes", "times-out", "refutes", "breaks"]
    assert all(set(r) >= {"date", "head", "slug", "n", "k", "d", "tlim", "outcome", "secs", "sides"} for r in rows)
    assert os.path.exists(os.path.join(out, "certs", "closes.json"))
    assert [r["slug"] for r in S.load_jsonl(os.path.join(out, "certs", "proof_log_batch.jsonl"))] == ["closes"]
    with open(os.path.join(out, "certs", "closes.json"), encoding="utf-8") as f:
        assert "proof" not in json.load(f)["sides"]["X"]
    # the next run leaves all four alone: certified awaiting its PR, timed out at this budget, refuted, errored
    m2 = S.run_sweep(
        queue=queue,
        out_dir=str(tmp_path / "out2"),
        attempts_path=attempts,
        tlim=600,
        job_seconds=1000,
        certs_dir=certs,
        codes_dir=codes,
        certify=certify,
        tools=lambda: {},
    )
    assert m2["opened"] == 0 and m2["skipped"] == {"awaiting_pr": 1, "attempted": 2, "refuted": 1}
    # stage copies the certificate and its batch row, and refuses to overwrite one that landed meanwhile
    staged, skipped = S.stage(out, certs_dir=certs)
    assert staged == ["closes"] and skipped == []
    assert os.path.exists(os.path.join(certs, "closes.json"))
    assert [r["slug"] for r in S.load_jsonl(os.path.join(certs, "proof_log_batch.jsonl"))] == ["closes"]
    staged, skipped = S.stage(out, certs_dir=certs)
    assert staged == [] and skipped == ["closes"]
    assert len(S.load_jsonl(os.path.join(certs, "proof_log_batch.jsonl"))) == 1, "no duplicate batch row"
    title, body = S.pr_text(m, staged=["closes"])
    assert title == "certs: exact distances for 1 entry from the weekly certification sweep of " + m["date"]
    assert "| closes | 12 | 2 | 2 | proof_log |" in body and "#3666" in body and "times-out" not in body
    title, issue = S.refutation_text(m)
    assert "1 entry refuted" in title and "refutes" in issue and "weight 1" in issue
    summary = S.summary_markdown(m)
    assert "exact 1, partial 0, timeout 1, refuted 1, error 1" in summary and "| closes |" in summary
    # the CLI exit code: 3 marks a refutation so the workflow reports it; 0 otherwise
    assert S.EXIT_REFUTED == 3


def test_the_budget_stops_opening_entries_and_reports_what_is_left(tmp_path):
    S = _script()
    codes, certs, out = str(tmp_path / "codes"), str(tmp_path / "certs"), str(tmp_path / "out")
    os.makedirs(certs)
    for slug in ("a", "b", "c"):
        _write(os.path.join(codes, slug + ".json"), {"n": 12})
    queue = {"entries": [_row("a"), _row("b"), _row("c")]}
    m = S.run_sweep(
        queue=queue,
        out_dir=out,
        attempts_path=str(tmp_path / "att.jsonl"),
        tlim=600,
        job_seconds=0,
        certs_dir=certs,
        codes_dir=codes,
        certify=lambda *a, **k: _record(),
        tools=lambda: {},
    )
    # the budget is checked before each entry, so a zero budget opens the first and stops
    assert m["opened"] <= 1 and m["stopped_by_budget"] and m["left"] == 3 - m["opened"]
    m = S.run_sweep(
        queue=queue,
        out_dir=out,
        attempts_path=str(tmp_path / "att2.jsonl"),
        tlim=600,
        job_seconds=100,
        max_entries=2,
        certs_dir=certs,
        codes_dir=codes,
        certify=lambda *a, **k: _record(),
        tools=lambda: {},
    )
    assert m["opened"] == 2 and m["selected"] == 2


def _timed_run(tmp_path, monkeypatch, entries, seconds, *, out="out"):
    """Run the tool backend on ``entries`` under a fake clock; each one takes ``seconds(slug)`` and fails."""
    S = _script()
    clock = [0.0]
    monkeypatch.setattr(S, "time", types.SimpleNamespace(time=lambda: clock[0]))
    codes = str(tmp_path / "codes")
    for r in entries:
        _write(os.path.join(codes, r["slug"] + ".json"), {"slug": r["slug"]})

    def certify(doc, **kw):
        clock[0] += seconds(doc["slug"])
        raise ValueError("did not close")

    attempts = str(tmp_path / "att.jsonl")
    m = S.run_sweep(
        queue={"entries": entries},
        out_dir=str(tmp_path / out),
        attempts_path=attempts,
        tlim=600,
        job_seconds=1000,
        backend="tropidist",
        certs_dir=str(tmp_path / "certs"),
        codes_dir=codes,
        certify_tropidist=certify,
        tools=lambda: {},
    )
    return m, [r["slug"] for r in S.load_jsonl(attempts)], S.summary_markdown(m)


def test_quick_entries_that_run_slow_give_way_after_half_the_budget(tmp_path, monkeypatch, capsys):
    entries = [
        _row("pauli-1", d=8, code_type="stabilizer"),
        _row("css-2", d=4),
        _row("pauli-3", d=3, code_type="stabilizer"),
        _row("css-4", d=2),
        _row("slow-css", d=5),
        _row("slow-pauli", d=9, code_type="stabilizer"),
    ]
    m, tried, summary = _timed_run(tmp_path, monkeypatch, entries, lambda s: 100 if s.startswith("slow") else 300)
    # css-2 crosses 500 s; the slow entries come next, and pauli-3 gets what is left of the budget
    assert tried == ["pauli-1", "css-2", "slow-css", "slow-pauli", "pauli-3"]
    assert m["quick_deferred"] == 2 and m["quick_seconds"] == 900
    assert m["status"] == "stopped_by_budget" and m["left"] == 1
    said = "the quick entries used 50% of the job budget: the 2 still unopened now wait behind the slow ones"
    assert said in capsys.readouterr().out
    assert "2 of them were moved behind the slow entries" in summary
    # css-4 has no attempt row, so the next run opens it
    m, tried, _ = _timed_run(tmp_path, monkeypatch, entries, lambda s: 1, out="out2")
    assert tried[5:] == ["css-4"] and m["skipped"] == {"attempted": 5}


def test_quick_entries_may_use_the_whole_budget_when_nothing_slow_waits(tmp_path, monkeypatch, capsys):
    entries = [_row(f"q{i}") for i in range(5)]
    m, tried, summary = _timed_run(tmp_path, monkeypatch, entries, lambda s: 300)
    assert tried == ["q0", "q1", "q2", "q3"] and m["left"] == 1 and m["quick_deferred"] == 0
    assert "behind the slow" not in capsys.readouterr().out + summary


def _three_entry_run(tmp_path, certify, **kw):
    S = _script()
    codes, certs, out = str(tmp_path / "codes"), str(tmp_path / "certs"), str(tmp_path / "out")
    os.makedirs(certs)
    for slug in ("a", "b", "c"):
        _write(os.path.join(codes, slug + ".json"), {"n": 12})
    queue = {"entries": [_row("a"), _row("b"), _row("c")]}
    return (
        S,
        out,
        lambda: S.run_sweep(
            queue=queue,
            out_dir=out,
            attempts_path=str(tmp_path / "att.jsonl"),
            tlim=600,
            job_seconds=1000,
            certs_dir=certs,
            codes_dir=codes,
            certify=certify,
            tools=lambda: {},
            **kw,
        ),
    )


def _read(out, name):
    with open(os.path.join(out, name), encoding="utf-8") as f:
        return f.read()


def test_the_manifest_is_written_after_every_entry(tmp_path):
    """A run killed between entries leaves run.json with what it opened so far (issue #7406)."""
    seen = []

    def certify(doc, tlim, proof_dir, slug):
        # what the previous entry left on disk, read while this one is "running"
        m = json.loads(_read(out, "run.json"))
        seen.append((slug, m["status"], m["opened"], m["left"], dict(m["outcomes"])))
        return _record()

    S, out, run = _three_entry_run(tmp_path, certify)
    m = run()
    assert seen == [
        ("a", "running", 0, 3, {}),
        ("b", "running", 1, 2, {"exact": 1}),
        ("c", "running", 2, 1, {"exact": 2}),
    ]
    assert m["status"] == "complete" and m["left"] == 0 and m["opened"] == 3
    final = json.loads(_read(out, "run.json"))
    assert final["status"] == "complete" and final["outcomes"] == {"exact": 3}
    assert _read(out, "counts.txt").strip() == "3 opened, exact 3, partial 0, timeout 0, refuted 0, error 0"


def test_an_interrupted_run_leaves_its_tally(tmp_path, capsys):
    """Ctrl-C mid-run: run.json, summary.md and counts.txt say interrupted and what was opened."""

    def certify(doc, tlim, proof_dir, slug):
        if slug == "b":
            raise KeyboardInterrupt
        return _record()

    S, out, run = _three_entry_run(tmp_path, certify)
    with pytest.raises(KeyboardInterrupt):
        run()
    m = json.loads(_read(out, "run.json"))
    assert m["status"] == "interrupted" and m["opened"] == 1 and m["left"] == 2 and m["outcomes"] == {"exact": 1}
    assert m["results"][0]["slug"] == "a"
    assert (
        _read(out, "counts.txt").strip()
        == "interrupted after 1 opened, exact 1, partial 0, timeout 0, refuted 0, error 0"
    )
    assert "interrupted with 2 left" in _read(out, "summary.md")
    assert "interrupted; opened 1 of 3: exact 1" in capsys.readouterr().out


def test_sigterm_is_handled_like_an_interrupt_and_the_handler_is_restored(tmp_path):
    """The workflow's job budget kills with SIGTERM; the tally survives it (issue #7406)."""
    import signal

    before = signal.getsignal(signal.SIGTERM)

    def certify(doc, tlim, proof_dir, slug):
        if slug == "c":
            os.kill(os.getpid(), signal.SIGTERM)
        return _record()

    S, out, run = _three_entry_run(tmp_path, certify)
    with pytest.raises(KeyboardInterrupt):
        run()
    m = json.loads(_read(out, "run.json"))
    assert m["status"] == "interrupted" and m["opened"] == 2 and m["left"] == 1
    assert signal.getsignal(signal.SIGTERM) == before, "the previous SIGTERM handler is put back"


def test_a_budget_stop_is_marked_in_the_manifest(tmp_path):
    S = _script()
    codes, certs, out = str(tmp_path / "codes"), str(tmp_path / "certs"), str(tmp_path / "out")
    os.makedirs(certs)
    for slug in ("a", "b"):
        _write(os.path.join(codes, slug + ".json"), {"n": 12})
    m = S.run_sweep(
        queue={"entries": [_row("a"), _row("b")]},
        out_dir=out,
        attempts_path=str(tmp_path / "att.jsonl"),
        tlim=600,
        job_seconds=0,
        certs_dir=certs,
        codes_dir=codes,
        certify=lambda *a, **k: _record(),
        tools=lambda: {},
    )
    assert m["status"] == "stopped_by_budget" and m["stopped_by_budget"]
    assert _read(out, "counts.txt").startswith(f"{m['opened']} opened"), "a budget stop keeps the plain tally"


@pytest.mark.board
def test_a_real_certificate_on_a_tiny_board_entry_passes_the_certificate_checker(tmp_path):
    """The certifier's record, stripped and filed, is one verify/check_certs.py accepts."""
    pytest.importorskip("pycryptosat")
    pytest.importorskip("pysat")
    S = _script()
    import sys

    sys.path.insert(0, os.path.join(_ROOT, "verify"))
    import check_certs
    import sat_certify

    with open(os.path.join(_ROOT, "research", "certs", "todo.json"), encoding="utf-8") as f:
        queue = json.load(f)
    small = [
        r
        for r in queue["entries"]
        if r["code_type"] == "CSS"
        and r["n"] <= 20
        and 2 <= r["d"] <= 3
        and all(v["value"] == r["d"] for v in r["sides"].values())
        and os.path.exists(os.path.join(_ROOT, "codes", r["slug"] + ".json"))
    ]
    if not small:
        pytest.skip("no tiny upper-bound CSS entry left to certify")
    certs = str(tmp_path / "certs")
    os.makedirs(certs)
    # the default path: verify/sat_certify.py in a subprocess under the wall clock
    m = S.run_sweep(
        queue=queue,
        out_dir=str(tmp_path / "out"),
        attempts_path=str(tmp_path / "att.jsonl"),
        tlim=60,
        job_seconds=300,
        slugs=[small[0]["slug"]],
        certs_dir=certs,
        tools=sat_certify.tool_versions,
    )
    (row,) = m["results"]
    assert row["outcome"] == "exact", row
    with open(os.path.join(tmp_path, "out", "certs", row["slug"] + ".json"), encoding="utf-8") as f:
        cert = json.load(f)
    assert check_certs.evidence_problems(row["slug"], cert) == []
    assert cert["sides"]["X"]["value"] == row["d"] and "proof" not in cert["sides"]["X"]
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.Draft202012Validator(check_certs.load_schema()).validate(cert)


def test_the_wall_clock_kills_a_certifier_that_ignores_its_limit(tmp_path, monkeypatch):
    """A stand-in certifier that sleeps through its limit is killed, with its children, and logged as a timeout."""
    S = _script()
    stub = tmp_path / "stub_certify.py"
    stub.write_text(
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(S, "SAT_CERTIFY", str(stub))
    monkeypatch.setattr(S, "WALL_FLOOR", 0)
    codes, certs = str(tmp_path / "codes"), str(tmp_path / "certs")
    os.makedirs(certs)
    _write(os.path.join(codes, "slow.json"), {"n": 12})
    t0 = time.time()
    m = S.run_sweep(
        queue={"entries": [_row("slow")]},
        out_dir=str(tmp_path / "out"),
        attempts_path=str(tmp_path / "att.jsonl"),
        tlim=0.25,
        job_seconds=100,
        certs_dir=certs,
        codes_dir=codes,
        tools=lambda: {},
    )
    assert time.time() - t0 < 30
    (row,) = m["results"]
    assert row["outcome"] == "timeout" and "killed by wall clock" in row["note"] and m["staged"] == []
    rec, err, killed = S.certify_in_subprocess(
        os.path.join(codes, "slow.json"), "slow", 1, str(tmp_path / "p"), wall=0.5, script=str(stub)
    )
    assert killed and rec is None and err is None
    # a certifier that exits with an error reports its last line
    bad = tmp_path / "bad_certify.py"
    bad.write_text(
        "import sys\n"
        "print('ValueError: X side: pairing set spans 1 of 2 logical classes', file=sys.stderr)\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    rec, err, killed = S.certify_in_subprocess(
        os.path.join(codes, "slow.json"), "slow", 1, str(tmp_path / "p"), wall=10, script=str(bad)
    )
    assert rec is None and not killed and err.startswith("ValueError: X side")


def _tool_record(slug, doc, tlim, *, sides):
    """Build a tropidist_certify record: solver level, per side exact or a timeout with its lower bound."""
    blocks = {}
    for side, (status, lb) in sides.items():
        blk = {"value": doc["distance"]["d"], "status": status, "exact": status == "UNSAT", "secs": 0.2}
        blk["note"] = f"no logical < {doc['distance']['d']} exists" if status == "UNSAT" else f"lower bound {lb}"
        if status == "TIMEOUT":
            blk["lower_bound"] = lb
        blocks[side] = blk
    return {
        "name": slug,
        "d": doc["distance"]["d"],
        "solver": "tropidist 0123456789ab (arXiv:2611.08247) exhaustive search",
        "encoding": "pauli-mechanisms" if "P" in sides else "css-sides",
        "tlim_per_solve": tlim,
        "logical_classes": doc["k"],
        "sides": blocks,
        "d_exact": all(s == "UNSAT" for s, _ in sides.values()),
        "verification": {"level": "solver", "note": "exhaustion inside the tool's kernel"},
    }


def test_the_tropidist_backend_admits_stabilizer_entries_and_hands_closed_css_entries_to_sat(tmp_path):
    S = _script()
    codes, certs, out = str(tmp_path / "codes"), str(tmp_path / "certs"), str(tmp_path / "out")
    os.makedirs(certs)
    css = {"n": 12, "k": 2, "code_type": "CSS", "distance": {"d": 2, "X": {"value": 2}, "Z": {"value": 2}}}
    for slug in ("css-closes", "css-open", "css-broken"):
        _write(os.path.join(codes, slug + ".json"), css)
    _write(
        os.path.join(codes, "stab.json"),
        {"n": 5, "k": 1, "code_type": "stabilizer", "distance": {"d": 3, "P": {"value": 3}}},
    )
    queue = {
        "date": "2026-11-06",
        "head": "q",
        "entries": [
            _row("css-closes"),
            _row("css-open"),
            _row("stab", code_type="stabilizer", d=3, n=5),
            _row("css-broken"),
        ],
    }
    sat_calls = []

    def certify(doc, tlim, proof_dir, slug):  # the SAT proof path: proof_log on everything it sees
        sat_calls.append(slug)
        return _record()

    def tool(doc, tlim, slug):  # the tropidist stand-in
        if slug == "css-closes":
            return _tool_record(slug, doc, tlim, sides={"X": ("UNSAT", None), "Z": ("UNSAT", None)})
        if slug == "css-open":
            return _tool_record(slug, doc, tlim, sides={"X": ("UNSAT", None), "Z": ("TIMEOUT", 1)})
        if slug == "stab":
            return _tool_record(slug, doc, tlim, sides={"P": ("UNSAT", None)})
        raise RuntimeError("tropidist wrote no record")

    attempts = str(tmp_path / "attempts.jsonl")
    m = S.run_sweep(
        queue=queue,
        out_dir=out,
        attempts_path=attempts,
        tlim=600,
        job_seconds=1000,
        certs_dir=certs,
        codes_dir=codes,
        certify=certify,
        certify_tropidist=tool,
        tools=lambda: {},
        backend="tropidist+sat",
    )
    rows = {r["slug"]: r for r in S.load_jsonl(attempts)}
    # SAT runs only on what the tool closed (to upgrade) or could not run on (to fall back); never on a
    # tool timeout, never on a stabilizer entry
    assert sat_calls == ["css-closes", "css-broken"]
    assert rows["css-closes"]["backend"] == "sat" and rows["css-closes"]["upgrade"] == "proof_log"
    assert rows["css-closes"]["level"] == "proof_log"
    assert rows["css-open"]["outcome"] == "timeout" and rows["css-open"]["backend"] == "tropidist"
    assert rows["css-open"]["sides"]["Z"]["lower_bound"] == 1 and "upgrade" not in rows["css-open"]
    assert rows["stab"]["outcome"] == "exact" and rows["stab"]["backend"] == "tropidist"
    assert rows["stab"]["level"] == "solver" and set(rows["stab"]["sides"]) == {"P"}
    assert rows["css-broken"]["backend"] == "sat" and rows["css-broken"]["outcome"] == "exact"
    assert sorted(m["staged"]) == ["css-broken", "css-closes", "stab"] and m["backend"] == "tropidist+sat"
    with open(os.path.join(out, "certs", "stab.json"), encoding="utf-8") as f:
        cert = json.load(f)
    assert cert["d_exact"] and cert["sides"]["P"]["exact"] and cert["verification"]["level"] == "solver"
    title, body = S.pr_text(m, staged=m["staged"])
    assert "tropidist backend" in body and "stabilizer" in body and "| stab | 5 | 2 | 3 | solver | tropidist |" in body
    assert "| css-closes | 12 | 2 | 2 | proof_log | sat |" in body
    summary = S.summary_markdown(m)
    assert "| stab |" in summary and "d >= 1" not in summary, "the summary table lists what closed"
    # the tool alone never calls SAT; the SAT path alone still skips stabilizer entries
    sat_calls.clear()
    m2 = S.run_sweep(
        queue=queue,
        out_dir=str(tmp_path / "out2"),
        attempts_path=str(tmp_path / "a2.jsonl"),
        tlim=600,
        job_seconds=1000,
        certs_dir=certs,
        codes_dir=codes,
        certify=certify,
        certify_tropidist=tool,
        tools=lambda: {},
        backend="tropidist",
    )
    assert sat_calls == [] and m2["outcomes"] == {"exact": 2, "timeout": 1, "error": 1}
    m3 = S.run_sweep(
        queue=queue,
        out_dir=str(tmp_path / "out3"),
        attempts_path=str(tmp_path / "a3.jsonl"),
        tlim=600,
        job_seconds=1000,
        certs_dir=certs,
        codes_dir=codes,
        certify=certify,
        tools=lambda: {},
        backend="sat",
    )
    assert m3["skipped"] == {"stabilizer": 1} and sat_calls == ["css-closes", "css-open", "css-broken"]
    with pytest.raises(ValueError):
        S.run_sweep(
            queue=queue,
            out_dir=str(tmp_path / "out4"),
            attempts_path=str(tmp_path / "a4.jsonl"),
            tlim=600,
            job_seconds=1000,
            certs_dir=certs,
            codes_dir=codes,
            tools=lambda: {},
            backend="tropidist",
        )


def test_selection_for_the_tool_checks_the_pauli_side_against_d(tmp_path):
    S = _script()
    codes, certs = str(tmp_path / "codes"), str(tmp_path / "certs")
    for slug in ("ok", "off"):
        _write(os.path.join(codes, slug + ".json"), {"n": 5})
    off = _row("off", code_type="stabilizer", d=3)
    off["sides"]["P"]["value"] = 4
    queue = {"entries": [_row("ok", code_type="stabilizer", d=3), off]}
    chosen, skipped, reasons = S.select(queue, last={}, tlim=600, certs_dir=certs, codes_dir=codes, stabilizer_ok=True)
    assert [r["slug"] for r in chosen] == ["ok"] and skipped == {"side_mismatch": 1}
    chosen, skipped, _ = S.select(queue, last={}, tlim=600, certs_dir=certs, codes_dir=codes)
    assert chosen == [] and skipped == {"stabilizer": 2}


# --- partial certificates and the ladder (issue #4230) -----------------------------------------


def _rung(W, status, proof=None, sha=None):
    r = {"W": W, "status": status, "secs": 0.1}
    if proof:
        r["proof"] = proof
    if sha:
        r["cnf_sha256"] = sha
    return r


def _partial_record(d=6, d_lower=3, start=1, budget=10):
    rec = _record(level="solver")
    rec.update(d=d, d_exact=False, d_lower=d_lower, ladder={"start": start, "budget_per_side": budget})
    for s in "XZ":
        rec["sides"][s].update(
            exact=False,
            status="TIMEOUT",
            proved_min=d_lower,
            note=f"no logical < {d_lower} exists; W = {d_lower} TIMEOUT",
            ladder=[_rung(w, "UNSAT") for w in range(start, d_lower)] + [_rung(d_lower, "TIMEOUT")],
        )
    return rec


_DOC = {
    "n": 12,
    "k": 2,
    "code_type": "CSS",
    "checks": {"X": [[0, 1, 2, 3]], "Z": [[4, 5, 6, 7]]},
    "distance": {"d": 6, "X": {"value": 6}, "Z": {"value": 6}},
}


def test_a_partial_record_is_classified_filed_and_bound_to_its_entry():
    S = _script()
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(_HERE)), "verify"))
    import check_certs as C

    rec = _partial_record()
    assert S.lower_bound_of(rec) == 3 and S.classify(rec) == "partial"
    filed = S.partial_certificate(rec, _DOC)
    assert filed["d_exact"] is False and filed["d_lower"] == 3
    assert "proof" not in filed["sides"]["X"] and filed["sides"]["Z"]["proved_min"] == 3
    assert filed["verification"]["checks_sha256"] == C.checks_sha256(_DOC)
    assert C.bound_problems("not-on-the-board", filed) == [
        "not-on-the-board: partial certificate but "
        "codes/not-on-the-board.json is not on the board, "
        "so there is nothing for the bound to be about"
    ]
    # the tropidist backend's shape: a closed side and an open one with the tool's lower bound, no ladder
    tool = {
        "d": 6,
        "d_exact": False,
        "solver": "tropidist",
        "sides": {
            "X": {"value": 6, "exact": True, "status": "UNSAT"},
            "Z": {"value": 6, "exact": False, "status": "TIMEOUT", "lower_bound": 4},
        },
        "verification": {"level": "solver", "note": "x"},
    }
    assert S.lower_bound_of(tool) == 4 and S.classify(tool) == "partial"
    f2 = S.partial_certificate(tool, _DOC)
    assert f2["d_lower"] == 4 and f2["sides"]["X"]["proved_min"] == 6 and f2["sides"]["Z"]["proved_min"] == 4
    assert "lower_bound" not in f2["sides"]["Z"]
    # a side that proved nothing is a timeout, a SAT side a refutation, whatever the other side proved
    nothing = json.loads(json.dumps(tool))
    nothing["sides"]["Z"].pop("lower_bound")
    assert S.lower_bound_of(nothing) is None and S.classify(nothing) == "timeout"
    sat = json.loads(json.dumps(tool))
    sat["sides"]["Z"].update(status="SAT", witness=[1, 2])
    assert S.classify(sat) == "refuted"
    one = json.loads(json.dumps(tool))
    one["sides"]["Z"]["lower_bound"] = 1
    assert S.classify(one) == "timeout"


def test_raising_a_partial_certificate_keeps_the_old_rungs_and_decides_the_level_from_the_top_ones():
    S = _script()
    sha = lambda w: str(w) * 64  # noqa: E731
    old = {
        "d": 10,
        "d_exact": False,
        "d_lower": 4,
        "ladder": {"start": 1, "budget_per_side": 10},
        "sides": {
            s: {
                "value": 10,
                "exact": False,
                "status": "TIMEOUT",
                "proved_min": 4,
                "note": "no logical < 4 exists; W = 4 TIMEOUT",
                "ladder": [_rung(w, "UNSAT", "verified", sha(w)) for w in (1, 2, 3)]
                + [_rung(4, "TIMEOUT", "kissat did not finish in 10s")],
            }
            for s in "XZ"
        },
        "verification": {
            "level": "proof_log",
            "checker": "drat-trim x",
            "cnf_sha256": f"X={sha(3)};Z={sha(3)}",
            "replay": {"emit": "e", "check": "c"},
            "checks_sha256": "h" * 64,
        },
    }
    new = {
        "d": 10,
        "d_exact": False,
        "d_lower": 5,
        "ladder": {"start": 4, "budget_per_side": 30},
        "sides": {
            "X": {
                "value": 10,
                "exact": False,
                "status": "TIMEOUT",
                "proved_min": 6,
                "note": "no logical < 6 exists; W = 6 TIMEOUT",
                "ladder": [
                    _rung(4, "UNSAT", "verified", sha(4)),
                    _rung(5, "UNSAT", "verified", sha(5)),
                    _rung(6, "TIMEOUT", "kissat did not finish in 30s"),
                ],
            },
            "Z": {
                "value": 10,
                "exact": False,
                "status": "TIMEOUT",
                "proved_min": 5,
                "note": "no logical < 5 exists; W = 5 TIMEOUT",
                "ladder": [_rung(4, "UNSAT", "verified", sha(4)), _rung(5, "TIMEOUT", "kissat did not finish in 30s")],
            },
        },
        "verification": {
            "level": "proof_log",
            "checker": "drat-trim x",
            "cnf_sha256": f"X={sha(5)};Z={sha(4)}",
            "replay": {"emit": "e", "check": "c"},
            "checks_sha256": "h" * 64,
        },
    }
    merged = S.raise_certificate(old, new)
    assert merged["d_lower"] == 5 and merged["ladder"] == {"start": 1, "budget_per_side": 30, "raised_from": 4}
    assert [r["W"] for r in merged["sides"]["X"]["ladder"]] == [1, 2, 3, 4, 5, 6]
    assert [r["W"] for r in merged["sides"]["Z"]["ladder"]] == [1, 2, 3, 4, 5]
    assert merged["sides"]["X"]["proved_min"] == 6 and merged["sides"]["Z"]["proved_min"] == 5
    assert merged["sides"]["Z"]["note"] == "no logical < 5 exists; W = 5 TIMEOUT"
    assert merged["verification"]["level"] == "proof_log"
    assert merged["verification"]["cnf_sha256"] == f"X={sha(5)};Z={sha(4)}"
    assert merged["verification"]["checks_sha256"] == "h" * 64
    # the top rung of a side decided by the XOR path alone has no checked proof: solver
    xor_only = json.loads(json.dumps(new))
    xor_only["sides"]["Z"]["ladder"][0] = _rung(4, "UNSAT", "kissat did not finish in 30s")
    xor_only["verification"] = {"level": "solver", "note": "proof path did not complete", "checks_sha256": "h" * 64}
    m2 = S.raise_certificate(old, xor_only)
    assert m2["verification"]["level"] == "solver" and m2["d_lower"] == 5
    assert m2["verification"]["checks_sha256"] == "h" * 64
    # a run that reached d - 1 is an exact certificate and is filed as it is
    assert S.raise_certificate(old, {"d_exact": True, "x": 1}) == {"d_exact": True, "x": 1}


def test_a_partial_certificate_on_file_is_reopened_only_by_a_ladder_that_can_raise_it(tmp_path):
    S = _script()
    codes, certs = str(tmp_path / "codes"), str(tmp_path / "certs")
    _write(os.path.join(codes, "p.json"), _DOC)
    _write(
        os.path.join(certs, "p.json"),
        {"d": 6, "d_exact": False, "d_lower": 4, "ladder": {"start": 1, "budget_per_side": 10}},
    )
    queue = {"entries": [_row("p", d=6)]}
    for kw, key, hint in (
        ({}, "partial", "a ladder run raises it"),
        ({"ladder": 10}, "partial", "--retry or a larger --ladder raises it"),
    ):
        chosen, skipped, reasons = S.select(queue, last={}, tlim=600, certs_dir=certs, codes_dir=codes, **kw)
        assert chosen == [] and dict(skipped) == {key: 1} and hint in reasons["p"]
    for kw in ({"ladder": 20}, {"ladder": 10, "retry": True}, {"ladder": 10, "slugs": ["p"]}):
        chosen, skipped, _ = S.select(queue, last={}, tlim=600, certs_dir=certs, codes_dir=codes, **kw)
        assert [r["slug"] for r in chosen] == ["p"] and chosen[0]["start"] == 4
        assert chosen[0]["raise_from"]["d_lower"] == 4
    # an exact certificate on file closes the entry whatever the ladder
    _write(os.path.join(certs, "p.json"), {"d": 6, "d_exact": True})
    chosen, skipped, _ = S.select(queue, last={}, tlim=600, certs_dir=certs, codes_dir=codes, ladder=99, retry=True)
    assert chosen == [] and dict(skipped) == {"certified": 1}
    # a timeout logged by a run without a ladder does not hold a ladder run back
    os.remove(os.path.join(certs, "p.json"))
    last = {"p": {"outcome": "timeout", "tlim": 600, "date": "2026-11-01"}}
    assert [r["slug"] for r in S.select(queue, last=last, tlim=600, certs_dir=certs, codes_dir=codes)[0]] == []
    assert [
        r["slug"] for r in S.select(queue, last=last, tlim=600, certs_dir=certs, codes_dir=codes, ladder=10)[0]
    ] == ["p"]
    last = {"p": {"outcome": "timeout", "tlim": 600, "ladder": 10, "date": "2026-11-01"}}
    assert S.select(queue, last=last, tlim=600, certs_dir=certs, codes_dir=codes, ladder=10)[0] == []
    assert [
        r["slug"] for r in S.select(queue, last=last, tlim=600, certs_dir=certs, codes_dir=codes, ladder=20)[0]
    ] == ["p"]


def test_stage_replaces_a_partial_certificate_only_with_a_higher_or_exact_one(tmp_path):
    S = _script()
    certs = str(tmp_path / "certs")
    os.makedirs(certs)
    _write(os.path.join(certs, "p.json"), {"d": 6, "d_exact": False, "d_lower": 4})

    def out(i, cert):
        d = str(tmp_path / f"out{i}")
        _write(os.path.join(d, "certs", "p.json"), cert)
        return d

    assert S.stage(out(1, {"d": 6, "d_exact": False, "d_lower": 4}), certs_dir=certs) == ([], ["p"])
    assert S.stage(out(2, {"d": 6, "d_exact": False, "d_lower": 5}), certs_dir=certs) == (["p"], [])
    with open(os.path.join(certs, "p.json"), encoding="utf-8") as f:
        assert json.load(f)["d_lower"] == 5
    assert S.stage(out(3, {"d": 6, "d_exact": True}), certs_dir=certs) == (["p"], [])
    assert S.stage(out(4, {"d": 6, "d_exact": False, "d_lower": 5}), certs_dir=certs) == ([], ["p"])
    with open(os.path.join(certs, "p.json"), encoding="utf-8") as f:
        assert json.load(f)["d_exact"] is True


def test_a_ladder_run_stages_a_partial_record_and_reopens_it_only_to_raise_it(tmp_path):
    S = _script()
    codes, certs, out = str(tmp_path / "codes"), str(tmp_path / "certs"), str(tmp_path / "out")
    os.makedirs(certs)
    _write(os.path.join(codes, "p.json"), _DOC)
    queue = {"date": "2026-11-03", "head": "q", "entries": [_row("p", d=6)]}
    seen = []

    def certify(doc, tlim, proof_dir, slug, ladder=False, budget=None, start=1):
        seen.append((ladder, budget, start))
        return _partial_record(d_lower=3 if start == 1 else 3, start=start, budget=budget)

    attempts = str(tmp_path / "attempts.jsonl")
    m = S.run_sweep(
        queue=queue,
        out_dir=out,
        attempts_path=attempts,
        tlim=600,
        job_seconds=1000,
        certs_dir=certs,
        codes_dir=codes,
        certify=certify,
        tools=lambda: {},
        ladder=12,
    )
    assert seen == [(True, 12, 1)] and m["outcomes"] == {"partial": 1} and m["staged"] == ["p"]
    row = S.load_jsonl(attempts)[-1]
    assert row["outcome"] == "partial" and row["ladder"] == 12 and row["d_lower"] == 3 and row["level"] == "solver"
    assert row["sides"]["X"]["rungs"] == ["1:UNSAT", "2:UNSAT", "3:TIMEOUT"]
    with open(os.path.join(out, "certs", "p.json"), encoding="utf-8") as f:
        filed = json.load(f)
    assert filed["d_lower"] == 3 and "checks_sha256" in filed["verification"] and "proof" not in filed["sides"]["X"]
    assert "| p | 12 | 2 | 6 | d >= 3 | solver |" in S.summary_markdown(m)
    title, body = S.pr_text(m, staged=["p"])
    assert (
        title.startswith("certs: proven lower bounds for 1 entry")
        and "#4230" in body
        and "| p | 12 | 2 | 6 | d >= 3 |" in body
    )
    assert S.stage(out, certs_dir=certs) == (["p"], [])
    # the same budget leaves it alone; a larger one reopens it at its bound, and a run that does not rise files nothing
    m2 = S.run_sweep(
        queue=queue,
        out_dir=str(tmp_path / "out2"),
        attempts_path=attempts,
        tlim=600,
        job_seconds=1000,
        certs_dir=certs,
        codes_dir=codes,
        certify=certify,
        tools=lambda: {},
        ladder=12,
    )
    assert m2["opened"] == 0 and dict(m2["skipped"]) == {"partial": 1}
    m3 = S.run_sweep(
        queue=queue,
        out_dir=str(tmp_path / "out3"),
        attempts_path=attempts,
        tlim=600,
        job_seconds=1000,
        certs_dir=certs,
        codes_dir=codes,
        certify=certify,
        tools=lambda: {},
        ladder=30,
    )
    assert seen[-1] == (True, 30, 3) and m3["outcomes"] == {"partial": 1} and m3["staged"] == []
    assert "did not rise" in S.load_jsonl(attempts)[-1]["note"]


def test_with_a_ladder_the_tool_backend_hands_open_entries_to_the_sat_ladder(tmp_path):
    S = _script()
    codes, certs, out = str(tmp_path / "codes"), str(tmp_path / "certs"), str(tmp_path / "out")
    os.makedirs(certs)
    for slug in ("open", "closed", "lower"):
        _write(os.path.join(codes, slug + ".json"), _DOC)
    queue = {"date": "2026-11-03", "head": "q", "entries": [_row(s, d=6) for s in ("open", "closed", "lower")]}

    def tool(doc, tlim, slug):
        rec = _record(level="solver")
        rec["d"] = 6
        if slug != "closed":
            rec["d_exact"] = False
            rec["sides"]["Z"].update(exact=False, status="TIMEOUT", lower_bound=4 if slug == "lower" else 2)
        return rec

    sat_calls = []

    def sat(doc, tlim, proof_dir, slug, ladder=False, budget=None, start=1):
        sat_calls.append(slug)
        return _partial_record(d_lower=3, budget=budget)

    m = S.run_sweep(
        queue=queue,
        out_dir=out,
        attempts_path=str(tmp_path / "a.jsonl"),
        tlim=600,
        job_seconds=1000,
        certs_dir=certs,
        codes_dir=codes,
        certify=sat,
        certify_tropidist=tool,
        tools=lambda: {},
        backend="tropidist+sat",
        ladder=12,
    )
    # every entry reached the SAT path: the closed one for proof_log, the open ones for the ladder
    assert sorted(sat_calls) == ["closed", "lower", "open"]
    by = {r["slug"]: r for r in m["results"]}
    # the ladder's d >= 3 beats the tool's d >= 2 and replaces it; the tool's d >= 4 stands
    assert by["open"]["outcome"] == "partial" and by["open"]["backend"] == "sat" and by["open"]["d_lower"] == 3
    assert by["open"]["upgrade"].startswith("ladder over tropidist d >= 2")
    assert by["lower"]["outcome"] == "partial" and by["lower"]["backend"] == "tropidist" and by["lower"]["d_lower"] == 4
    assert by["closed"]["outcome"] == "exact" and by["closed"]["backend"] == "tropidist"
    assert sorted(m["staged"]) == ["closed", "lower", "open"]
    with open(os.path.join(out, "certs", "lower.json"), encoding="utf-8") as f:
        filed = json.load(f)
    assert filed["d_lower"] == 4 and filed["sides"]["Z"]["proved_min"] == 4 and filed["sides"]["X"]["proved_min"] == 6
    assert "checks_sha256" in filed["verification"]


# --- the tropidist backend's partial certificates and their reopening (issue #4718) ---------------

_STAB_DOC = {
    "n": 5,
    "k": 1,
    "code_type": "stabilizer",
    "name": "[[5,1,3]]",
    "checks": {
        "S": [
            {"X": [0, 2], "Z": [1, 3]},
            {"X": [1, 3], "Z": [2, 4]},
            {"X": [0, 2], "Z": [3, 0]},
            {"X": [1, 3], "Z": [4, 1]},
        ]
    },
    "distance": {"d": 3, "P": {"value": 3}},
}


def test_the_tool_files_a_stabilizer_partial_certificate_on_the_pauli_side(tmp_path):
    S = _script()
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(_HERE)), "verify"))
    import check_certs as C

    codes, certs, out = str(tmp_path / "codes"), str(tmp_path / "certs"), str(tmp_path / "out")
    os.makedirs(certs)
    _write(os.path.join(codes, "stab.json"), _STAB_DOC)
    queue = {"entries": [_row("stab", code_type="stabilizer", d=3, n=5)]}

    def tool(doc, tlim, slug, kmin=None):
        return _tool_record(slug, doc, tlim, sides={"P": ("TIMEOUT", 2)})

    m = S.run_sweep(
        queue=queue,
        out_dir=out,
        attempts_path=str(tmp_path / "a.jsonl"),
        tlim=600,
        job_seconds=100,
        certs_dir=certs,
        codes_dir=codes,
        certify_tropidist=tool,
        tools=lambda: {},
        backend="tropidist",
    )
    row = S.load_jsonl(str(tmp_path / "a.jsonl"))[0]
    assert row["outcome"] == "partial" and row["d_lower"] == 2 and row["backend"] == "tropidist"
    assert m["staged"] == ["stab"]
    with open(os.path.join(out, "certs", "stab.json"), encoding="utf-8") as f:
        cert = json.load(f)
    assert cert["d_exact"] is False and cert["d_lower"] == 2 and set(cert["sides"]) == {"P"}
    assert cert["sides"]["P"]["proved_min"] == 2 and "lower_bound" not in cert["sides"]["P"]
    assert cert["verification"]["checks_sha256"] == C.checks_sha256(_STAB_DOC)
    _, body = S.pr_text(m, staged=m["staged"])
    assert "tropidist backend did not finish 1 within 600 s per side" in body
    assert "| stab | 5 | 2 | 3 | d >= 2 |" in body


def test_the_tool_reopens_a_partial_certificate_at_its_bound_and_files_only_a_rise(tmp_path):
    S = _script()
    codes, certs = str(tmp_path / "codes"), str(tmp_path / "certs")
    _write(os.path.join(codes, "open.json"), _DOC)
    on_file = S.partial_certificate(
        _tool_record("open", _DOC, 600, sides={"X": ("TIMEOUT", 4), "Z": ("TIMEOUT", 4)}), _DOC
    )
    _write(os.path.join(certs, "open.json"), on_file)
    assert on_file["tlim_per_solve"] == 600 and "ladder" not in on_file
    queue = {"entries": [_row("open", d=6)]}
    # without a ladder the SAT path cannot raise it; the tool can, when asked or given more time
    _, skipped, reasons = S.select(queue, last={}, tlim=600, certs_dir=certs, codes_dir=codes)
    assert skipped == {"partial": 1} and "as does the tropidist backend" in reasons["open"]
    _, skipped, reasons = S.select(queue, last={}, tlim=600, certs_dir=certs, codes_dir=codes, tool=True)
    assert skipped == {"partial": 1} and "a larger --tlim raises it" in reasons["open"]
    chosen, _, _ = S.select(queue, last={}, tlim=1200, certs_dir=certs, codes_dir=codes, tool=True)
    assert chosen and chosen[0]["start"] == 4 and chosen[0]["raise_from"]["d_lower"] == 4
    seen = []

    def tool(doc, tlim, slug, kmin=None):
        seen.append(kmin)
        bound = 5 if tlim >= 1200 else 4
        return _tool_record(slug, doc, tlim, sides={"X": ("TIMEOUT", bound), "Z": ("TIMEOUT", bound)})

    # the same bound again files nothing and says so
    out1 = str(tmp_path / "out1")
    S.run_sweep(
        queue=queue,
        out_dir=out1,
        attempts_path=str(tmp_path / "a1.jsonl"),
        tlim=600,
        job_seconds=100,
        retry=True,
        certs_dir=certs,
        codes_dir=codes,
        certify_tropidist=tool,
        tools=lambda: {},
        backend="tropidist",
    )
    row = S.load_jsonl(str(tmp_path / "a1.jsonl"))[0]
    assert seen == [{"X": 4, "Z": 4, "P": 4}] and row["start"] == 4
    assert row["raised"] == {"from": 4, "to": 4} and "did not rise" in row["note"]
    assert not os.path.exists(os.path.join(out1, "certs", "open.json"))
    # a higher bound replaces the file, with no empty ladder and the bound it rose from
    out2 = str(tmp_path / "out2")
    m = S.run_sweep(
        queue=queue,
        out_dir=out2,
        attempts_path=str(tmp_path / "a2.jsonl"),
        tlim=1200,
        job_seconds=100,
        certs_dir=certs,
        codes_dir=codes,
        certify_tropidist=tool,
        tools=lambda: {},
        backend="tropidist",
    )
    row = S.load_jsonl(str(tmp_path / "a2.jsonl"))[0]
    assert row["outcome"] == "partial" and row["raised"] == {"from": 4, "to": 5} and m["staged"] == ["open"]
    with open(os.path.join(out2, "certs", "open.json"), encoding="utf-8") as f:
        cert = json.load(f)
    assert cert["d_lower"] == 5 and cert["raised_from"] == 4 and "ladder" not in cert
    assert all("ladder" not in b and b["proved_min"] == 5 for b in cert["sides"].values())
    assert cert["verification"]["level"] == "solver" and "started at the filed bound" in cert["verification"]["note"]
    assert cert["verification"]["checks_sha256"] == on_file["verification"]["checks_sha256"]


def test_the_subprocess_runner_hands_the_tool_its_start_threshold(tmp_path):
    S = _script()
    echo = tmp_path / "echo.py"
    echo.write_text("import json, sys\nprint(json.dumps({'argv': sys.argv[1:]}))\n", encoding="utf-8")
    rec, err, killed = S.tropidist_in_subprocess(
        "codes/x.json", "x", 60, "/nowhere", 1, wall=20, kmin=7, script=str(echo)
    )
    assert err is None and not killed and rec["argv"][-2:] == ["--kmin", "7"]
    rec, _, _ = S.tropidist_in_subprocess("codes/x.json", "x", 60, "/nowhere", 1, wall=20, kmin=1, script=str(echo))
    assert "--kmin" not in rec["argv"]


def test_targeted_filters_skip_records_bands_and_gap(tmp_path):
    S = _script()
    codes, certs = str(tmp_path / "codes"), str(tmp_path / "certs")
    for slug in ("rec", "nonrec", "bandA", "bandB", "nocert", "partial"):
        _write(os.path.join(codes, slug + ".json"), {"n": 12})
    _write(os.path.join(certs, "partial.json"), {"d_exact": False, "d_lower": 3})
    rows = [_row(s) for s in ("rec", "nonrec", "bandA", "bandB", "nocert", "partial")]
    rows[0]["record"] = True
    rows[1]["record"] = False
    rows[2]["band"] = "A"
    rows[3]["band"] = "B"
    rows[4]["d"] = 5
    rows[5]["d"] = 5
    for i in (4, 5):
        rows[i]["sides"] = {"X": {"value": 5}, "Z": {"value": 5}}
    queue = {"entries": rows}
    last = {}
    today = "2026-10-26"

    chosen, skipped, reasons = S.select(
        queue, last=last, tlim=600, certs_dir=certs, codes_dir=codes, today=today, records_only=True
    )
    slugs = [r["slug"] for r in chosen]
    assert "nonrec" not in slugs
    assert "rec" in slugs

    chosen, skipped, reasons = S.select(
        queue, last=last, tlim=600, certs_dir=certs, codes_dir=codes, today=today, bands=["A"]
    )
    slugs = [r["slug"] for r in chosen]
    assert "bandB" not in slugs
    assert "bandA" in slugs

    chosen, skipped, reasons = S.select(
        queue, last=last, tlim=600, certs_dir=certs, codes_dir=codes, today=today, max_gap=2
    )
    slugs = [r["slug"] for r in chosen]
    assert "nocert" not in slugs
    assert skipped.get("gap", 0) >= 1

    chosen, skipped, reasons = S.select(
        queue, last=last, tlim=600, certs_dir=certs, codes_dir=codes, today=today, min_gap=4
    )
    slugs = [r["slug"] for r in chosen]
    assert "nocert" in slugs
    assert "partial" not in slugs


@pytest.mark.fullboard
def test_dry_run_returns_zero_and_leaves_out_dir_empty(tmp_path):
    S = _script()
    out = tmp_path / "out"
    rc = S.main(["run", "--out-dir", str(out), "--dry-run"])
    assert rc == 0
    if out.exists():
        assert list(out.iterdir()) == []


def test_qedist_backend_and_reopened_partial(tmp_path):
    S = _script()
    codes, certs, out = str(tmp_path / "codes"), str(tmp_path / "certs"), str(tmp_path / "out")
    os.makedirs(certs)
    _write(os.path.join(codes, "p.json"), _DOC)
    _write(os.path.join(certs, "p.json"), {"d_exact": False, "d_lower": 2, "tlim_per_solve": 60})
    queue = {"entries": [_row("p")]}
    seen = []

    def fake_routed_certify(doc, *, qedist_root=None, tropidist_root=None, tlim=60.0, threads=4):
        seen.append((qedist_root, tropidist_root, tlim, threads))
        return _record(level="solver")

    m = S.run_sweep(
        queue=queue,
        out_dir=out,
        attempts_path=str(tmp_path / "a.jsonl"),
        tlim=120,
        job_seconds=1000,
        certs_dir=certs,
        codes_dir=codes,
        backend="qedist",
        qedist="/tmp/qedist",
        certify_qedist=fake_routed_certify,
        tools=lambda: {},
    )
    assert seen == [("/tmp/qedist", None, 120, 1)]
    assert m["outcomes"] == {"exact": 1} and m["staged"] == ["p"]

    # Subprocess path must not pass --kmin (which routed_certify.py rejects).
    dummy = tmp_path / "dummy_routed.py"
    dummy.write_text(
        "import argparse, json\n"
        "ap = argparse.ArgumentParser()\n"
        "ap.add_argument('path')\n"
        "ap.add_argument('--qedist', default=None)\n"
        "ap.add_argument('--tropidist', default=None)\n"
        "ap.add_argument('--tlim', type=float, default=60.0)\n"
        "ap.add_argument('--threads', type=int, default=4)\n"
        "ap.add_argument('--json', action='store_true')\n"
        "ap.parse_args()\n"
        "print(json.dumps({'d_exact': True, 'd': 4, 'sides': {}}))\n",
        encoding="utf-8",
    )
    rec, err, killed = S.qedist_in_subprocess(
        os.path.join(codes, "p.json"), "p", 120, "/tmp/qedist", 1, 30, script=str(dummy)
    )
    assert err is None and not killed and rec["d_exact"] is True


def test_a_wall_clock_kill_is_logged_and_tries_sigterm_before_sigkill(tmp_path, capsys):
    """Issue #7403: the kill names the entry and the signal in the run log.

    A tool that exits on SIGTERM is not SIGKILLed; one that ignores it is.
    """
    S = _script()
    polite = tmp_path / "polite.py"
    polite.write_text("import time\ntime.sleep(60)\n", encoding="utf-8")  # python exits on SIGTERM
    rec, err, killed = S.certify_in_subprocess(
        str(tmp_path / "x.json"), "x-1-1", 1, str(tmp_path / "p"), wall=0.3, script=str(polite)
    )
    assert killed and rec is None and err is None
    out = capsys.readouterr().out
    assert "x-1-1: killed by wall clock after 0.3 s (sat_certify); ended by SIGTERM" in out
    assert "Expected" in out and "research/certs/README.md" in out
    stubborn = tmp_path / "stubborn.py"
    stubborn.write_text(
        "import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(60)\n", encoding="utf-8"
    )
    S.WALL_GRACE, saved = 0.5, S.WALL_GRACE
    try:
        rec, err, killed = S.tropidist_in_subprocess(
            str(tmp_path / "x.json"), "x-1-1", 1, str(tmp_path), 1, wall=0.3, script=str(stubborn)
        )
    finally:
        S.WALL_GRACE = saved
    assert killed and rec is None and err is None
    assert "x-1-1: killed by wall clock after 0.3 s (tropidist_certify); ended by SIGKILL" in capsys.readouterr().out


def test_a_certifier_that_dies_after_printing_json_reports_the_line_that_says_why(tmp_path):
    """Issue #7503: the sweep used to keep the last stderr line, a brace, as the error note."""
    S = _script()
    bad = tmp_path / "bad_certify.py"
    bad.write_text(
        "import sys\n"
        "print('RuntimeError: QEDist failed (exit 75): shard 2 incomplete', file=sys.stderr)\n"
        "print('{', file=sys.stderr)\n"
        'print(\'  "status": "INCOMPLETE"\', file=sys.stderr)\n'
        "print('}', file=sys.stderr)\n"
        "sys.exit(2)\n",
        encoding="utf-8",
    )
    rec, err, killed = S.qedist_in_subprocess(
        str(tmp_path / "x.json"), "x-1-1", 1, str(tmp_path), 1, wall=10, script=str(bad)
    )
    assert rec is None and not killed
    assert err == "RuntimeError: QEDist failed (exit 75): shard 2 incomplete"


def _pr_manifest(n_exact, n_partial, *, level="proof_log"):
    """Return a run manifest with rows as long as a d = 13 entry with a full ladder leaves."""

    def row(i, outcome):
        side = {"status": "UNSAT", "secs": 512.3, "proof": "verified", "proof_secs": 498.7, "lower_bound": 13}
        side["rungs"] = [f"{w}:UNSAT" for w in range(1, 13)]
        out = {"slug": f"{1000 + i}-120-13-b", "n": 1000 + i, "k": 120, "d": 13, "outcome": outcome, "level": level}
        out.update(backend="sat", sides={"X": side, "Z": side})
        return out | ({"d_lower": 12} if outcome == "partial" else {})

    return {
        "date": "2026-12-28",
        "head": "0" * 40,
        "run": "https://github.com/unitaryfoundation/qldpc-challenge/actions/runs/50796857492",
        "tlim": 600,
        "ladder": 300.0,
        "tools": {"kissat": "4.0.4", "tropidist": "b" * 40},
        "results": [row(i, "exact") for i in range(n_exact)] + [row(i, "partial") for i in range(n_partial)],
    }


@pytest.mark.parametrize(
    "n_exact, n_partial, level",
    [(2000, 0, "proof_log"), (0, 2000, "proof_log"), (1000, 1000, "proof_log"), (2000, 5, "solver")],
)
def test_a_long_runs_pr_body_stays_under_githubs_limit_and_says_what_it_left_out(n_exact, n_partial, level):
    """The run of 2026-12-21 certified 412 entries and its PR was refused at 72,100 characters."""
    S = _script()
    title, body = S.pr_text(_pr_manifest(n_exact, n_partial, level=level))
    assert len(title) < 256 and len(body) < 60_000, "GitHub refuses a body over 65,536 characters"
    assert "issue #4148" in body and "Opened by the certify-weekly workflow." in body, "the text is whole"
    lines = body.splitlines()
    for total, header in ((n_exact, "| level | backend |"), (n_partial, "| proved | level |")):
        if not total:
            assert not any(header in x for x in lines)
            continue
        assert f"{total} " in title
        start = next(i for i, x in enumerate(lines) if header in x) + 2
        shown = next(i for i, x in enumerate(lines[start:]) if not x.startswith("| "))
        if total == 5:
            assert shown == 5, "a short table is not cut because the other one is long"
        else:
            assert 0 < shown < total and lines[start + shown] == "", "a blank line ends the table"
            assert lines[start + shown + 1].startswith(f"{total - shown} of these {total} rows are left out")
            assert "certs/ files" in lines[start + shown + 1]
    assert ("more, left out for length)" in body) == (level == "solver")


def test_a_run_that_fits_lists_every_entry_and_no_note():
    S = _script()
    _, body = S.pr_text(_pr_manifest(40, 20, level="solver"))
    assert "left out" not in body
    assert sum(x.startswith("| 1") for x in body.splitlines()) == 60
    assert "1000-120-13-b, 1001-120-13-b" in body and "1039-120-13-b)." in body


def test_the_pr_body_says_the_attempt_log_lands_when_the_run_ends():
    """The land job of certify-weekly.yml pushes the log after this pull request is opened (issue #14051)."""
    S = _script()
    _, body = S.pr_text(_pr_manifest(1, 0))
    assert "are added to the attempt log research/certs/attempts.jsonl on main when the run ends" in body
