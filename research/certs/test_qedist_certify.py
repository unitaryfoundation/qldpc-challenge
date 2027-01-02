"""QEDist certifier: solver-level exact distances for CSS entries."""

import importlib.util
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, os.path.join(_ROOT, "verify"))
sys.path.insert(0, os.path.join(_ROOT, "research", "kit"))

import pytest


def _module():
    spec = importlib.util.spec_from_file_location("qedist_certify_mod", os.path.join(_HERE, "qedist_certify.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _has_qedist():
    from qedist import find_qedist

    return find_qedist() is not None


def test_css_entry_certifies_exact():
    if not _has_qedist():
        pytest.skip("QEDist not installed")
    M = _module()
    with open(os.path.join(_ROOT, "codes", "10-2-3-b.json"), encoding="utf-8") as f:
        doc = json.load(f)
    cert = M.certify(doc, root=os.environ.get("QEDIST"), tlim=60.0, threads=1)
    assert cert["d"] == 3
    assert cert["d_exact"] is True
    assert cert["verification"]["level"] == "solver"
    assert all(s["status"] == "UNSAT" and s["exact"] for s in cert["sides"].values())


def test_stabilizer_entry_is_refused():
    M = _module()
    with open(os.path.join(_ROOT, "codes", "5-1-3.json"), encoding="utf-8") as f:
        doc = json.load(f)
    with pytest.raises(M.QEDistCertifyError):
        M.certify(doc, tlim=10.0, threads=1)


def test_high_distance_entry_is_refused():
    # A synthetic document: the cutoff refusal fires before the tool or the
    # board is consulted, and naming a board entry tied this test to a slug
    # that a distance revision renames (#5975).
    M = _module()
    doc = {"code_type": "CSS", "n": 4, "k": 1, "checks": {"X": [], "Z": []}, "distance": {"d": M.MAX_CUTOFF + 2}}
    with pytest.raises(M.QEDistCertifyError):
        M.certify(doc, tlim=10.0, threads=1)


def test_ladder_stops_on_timeout_and_keeps_previous_completed_rung(monkeypatch):
    M = _module()
    checks = [[0, 1, 2, 3], [0, 1, 4, 5], [0, 2, 4, 6]]
    doc = {
        "n": 7,
        "k": 1,
        "code_type": "CSS",
        "name": "steane",
        "checks": {"X": checks, "Z": checks},
        "distance": {"d": 6, "X": {"value": 6}, "Z": {"value": 6}},
    }
    seen = []

    def fake_certify(d, *, root=None, tlim=60.0, threads=1, cutoff=None, work_dir=None):
        seen.append((cutoff, work_dir))
        if cutoff in (1, 2):
            lb = cutoff + 1
            return {
                "d": 6,
                "d_exact": False,
                "d_lower": lb,
                "sides": {
                    "X": {"value": 6, "exact": False, "status": "TIMEOUT", "lower_bound": lb},
                    "Z": {"value": 6, "exact": False, "status": "TIMEOUT", "lower_bound": lb},
                },
                "solver": "QEDist",
                "verification": {"level": "solver", "checks_sha256": "0" * 64},
            }
        # cutoff 3 times out with a smaller lower_bound (2) on Z
        return {
            "d": 6,
            "d_exact": False,
            "d_lower": 2,
            "sides": {
                "X": {"value": 6, "exact": False, "status": "TIMEOUT", "lower_bound": 4},
                "Z": {"value": 6, "exact": False, "status": "TIMEOUT", "lower_bound": 2},
            },
            "solver": "QEDist",
            "verification": {"level": "solver", "checks_sha256": "0" * 64},
        }

    monkeypatch.setattr(M, "certify", fake_certify)
    cert = M.run_ladder(doc, budget=5.0, threads=1)
    # Stopped at cutoff=3; did not run 4 or 5; kept cutoff=2 (d_lower=3)
    assert [c for c, _ in seen] == [1, 2, 3]
    assert len({wd for _, wd in seen}) == 1 and seen[0][1] is not None
    assert cert["d_lower"] == 3
    assert cert["ladder"]["budget_per_side"] == 5.0


def test_partial_cert_satisfies_cert_schema(monkeypatch, tmp_path):
    import subprocess

    import jsonschema

    M = _module()
    checks = [[0, 1, 2, 3], [0, 1, 4, 5], [0, 2, 4, 6]]
    doc = {
        "n": 7,
        "k": 1,
        "code_type": "CSS",
        "name": "steane",
        "checks": {"X": checks, "Z": checks},
        "distance": {"d": 5, "X": {"value": 5}, "Z": {"value": 5}},
    }
    monkeypatch.setattr(M, "qedist_root", lambda root=None: ["fake-qedist"])

    def fake_run(cmd, capture_output=True, text=True):
        if cmd[1] == "certify":
            out_dir = cmd[cmd.index("--out") + 1]
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "sector_bounds": {
                            "X": {"lower": 3},
                            "Z": {"lower": 3},
                        }
                    },
                    f,
                )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(M.subprocess, "run", fake_run)
    cert = M.certify(doc, tlim=5.0, threads=1, cutoff=2, work_dir=tmp_path)
    assert cert["d_exact"] is False
    assert cert["d_lower"] == 3
    assert "checks_sha256" in cert["verification"]
    with open(os.path.join(_ROOT, "schema", "cert.schema.json"), encoding="utf-8") as f:
        schema = json.load(f)
    jsonschema.validate(cert, schema)


def _fake_tool(monkeypatch, M, returncode, sector_bounds, audit_code=None):
    """Stand in for the qedist executable: write result.json and exit with the given code."""
    import subprocess

    monkeypatch.setattr(M, "qedist_root", lambda root=None: ["fake-qedist"])

    def fake_run(cmd, **kw):
        if cmd[1] == "certify":
            out_dir = cmd[cmd.index("--out") + 1]
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
                json.dump({"sector_bounds": sector_bounds, "status": "INCOMPLETE" if returncode == 75 else "X"}, f)
            return subprocess.CompletedProcess(cmd, returncode, "", "")
        if cmd[1] == "audit":
            return subprocess.CompletedProcess(cmd, audit_code if audit_code is not None else returncode, "", "")
        return subprocess.CompletedProcess(cmd, 0, "QEDist 0.1\n", "")

    monkeypatch.setattr(M.subprocess, "run", fake_run)


def _steane_claiming(d):
    checks = [[0, 1, 2, 3], [0, 1, 4, 5], [0, 2, 4, 6]]
    return {
        "n": 7,
        "k": 1,
        "code_type": "CSS",
        "name": "steane",
        "checks": {"X": checks, "Z": checks},
        "distance": {"d": d, "X": {"value": d}, "Z": {"value": d}},
    }


def test_an_incomplete_search_exit_75_is_a_timeout_record_not_an_error(monkeypatch):
    """QEDist exits 75 when a required search did not finish in the budget; the
    partial result is read, not discarded (issue #6867).
    """
    M = _module()
    _fake_tool(monkeypatch, M, 75, {"X": {"lower": 1, "upper": 5}, "Z": {"lower": 3, "upper": 5}})
    cert = M.certify(_steane_claiming(5), tlim=1)
    assert not cert["d_exact"]
    assert cert["sides"]["X"]["status"] == "TIMEOUT" and cert["sides"]["X"]["lower_bound"] is None
    assert cert["sides"]["Z"]["status"] == "TIMEOUT" and cert["sides"]["Z"]["lower_bound"] == 3
    assert cert["d_lower"] == 1
    assert "(yeon-lee/QEDist)" in cert["solver"]


def test_a_failed_run_exit_2_is_an_error(monkeypatch):
    M = _module()
    _fake_tool(monkeypatch, M, 2, {})
    import pytest

    with pytest.raises(M.QEDistCertifyError):
        M.certify(_steane_claiming(5), tlim=1)


def test_a_lighter_witness_exit_10_is_a_refutation(monkeypatch):
    """Exit 10 is a witness lighter than the cutoff: the vector is re-checked and the side is marked SAT."""
    M = _module()
    _fake_tool(
        monkeypatch,
        M,
        10,
        {"X": {"lower": 1, "upper": 3, "witness": [4, 5, 6]}, "Z": {"lower": 1, "upper": 3, "witness": [4, 5, 6]}},
    )
    cert = M.certify(_steane_claiming(5), tlim=1)
    assert not cert["d_exact"]
    assert all(b["status"] == "SAT" and b["witness"] == [4, 5, 6] for b in cert["sides"].values())


# -- the stabilizer path and the one-line error (issue #7503) -----------------------


def _stab_module():
    spec = importlib.util.spec_from_file_location(
        "qedist_stabilizer_certify_mod", os.path.join(_HERE, "qedist_stabilizer_certify.py")
    )
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fake_stab_tool(monkeypatch, M, returncode, result, *, stderr="", audit_code=None):
    """Stand in for `qedist certify-stabilizer` and `audit-stabilizer`.

    Writes result.json and exits with the given code.
    """
    import subprocess

    monkeypatch.setattr(M, "qedist_root", lambda root=None: ["fake-qedist"])

    def fake_run(cmd, **kw):
        if cmd[1] == "certify-stabilizer":
            out_dir = cmd[cmd.index("--out") + 1]
            os.makedirs(out_dir, exist_ok=True)
            if result is not None:
                with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
                    json.dump(result, f)
            return subprocess.CompletedProcess(cmd, returncode, "", stderr)
        if cmd[1] == "audit-stabilizer":
            return subprocess.CompletedProcess(cmd, audit_code if audit_code is not None else returncode, "", "")
        return subprocess.CompletedProcess(cmd, 0, "QEDist 0.1\n", "")

    monkeypatch.setattr(M.subprocess, "run", fake_run)


def _stabilizer_doc():
    with open(os.path.join(_ROOT, "codes", "5-1-3.json"), encoding="utf-8") as f:
        return json.load(f)


def test_a_stabilizer_search_that_stops_at_its_budget_is_a_timeout_record(monkeypatch):
    """Exit 75 with a proved bound is a TIMEOUT side carrying the bound, as on the CSS path.

    Before #7503 it was an error whose note was a brace.
    """
    M = _stab_module()
    _fake_stab_tool(monkeypatch, M, 75, {"distance_lower_bound": 2, "distance_upper_bound": 3, "status": "INCOMPLETE"})
    cert = M.certify(_stabilizer_doc(), tlim=1)
    side = cert["sides"]["P"]
    assert side["status"] == "TIMEOUT" and side["lower_bound"] == 2 and side["exact"] is False
    assert cert["d_exact"] is False and cert["d"] == 3


def test_a_failed_stabilizer_run_is_one_line_naming_the_error(monkeypatch):
    M = _stab_module()
    blob = 'Traceback (most recent call last):\n  File "x"\nRuntimeError: shard 3 died\n{\n  "status": "FAILED"\n}\n'
    _fake_stab_tool(monkeypatch, M, 2, None, stderr=blob)
    with pytest.raises(M.QEDistStabilizerCertifyError) as e:
        M.certify(_stabilizer_doc(), tlim=1)
    msg = str(e.value)
    assert "\n" not in msg and msg.endswith("RuntimeError: shard 3 died") and not msg.endswith("}")
    # a result-bearing exit with no result file is named too
    _fake_stab_tool(monkeypatch, M, 75, None)
    with pytest.raises(M.QEDistStabilizerCertifyError, match="no readable result.json"):
        M.certify(_stabilizer_doc(), tlim=1)


def test_error_line_keeps_the_line_that_says_something():
    M = _module()
    assert M.error_line('{\n  "status": "FAILED"\n}\n') == '"status": "FAILED"'
    assert M.error_line("Traceback\n  File x\nValueError: X side spans 1 of 2\n") == "ValueError: X side spans 1 of 2"
    assert M.error_line("QEDist failed (exit 3): disk full\n{\n}\n") == "QEDist failed (exit 3): disk full"
    assert M.error_line("}\n") == "}" and M.error_line("") == "no output"
    assert len(M.error_line("x" * 1000)) == 300


# -- cutoffs above QEDist's fast engines ----------------------------------------------
# QEDist 0.1 runs a cutoff above 64 on expanded storage, so both adapters pass one
# through rather than refusing it; routed_certify.py still routes at the fast limit.


def _cutoff_sent(monkeypatch, M, verb):
    """Record the --cutoff each `qedist <verb>` call receives, on top of a fake tool."""
    sent, inner = [], M.subprocess.run

    def spy(cmd, **kw):
        if cmd[1] == verb:
            sent.append(int(cmd[cmd.index("--cutoff") + 1]))
        return inner(cmd, **kw)

    monkeypatch.setattr(M.subprocess, "run", spy)
    return sent


def test_the_cap_is_qedists_expanded_limit_and_the_fast_limit_is_kept():
    M, S = _module(), _stab_module()
    assert M.FAST_CUTOFF == 64 and M.MAX_CUTOFF == 2**31 - 1
    assert S.MAX_CUTOFF == M.MAX_CUTOFF


def test_a_css_cutoff_above_64_reaches_the_tool(monkeypatch):
    M = _module()
    _fake_tool(monkeypatch, M, 75, {"X": {"lower": 2, "upper": 80}, "Z": {"lower": 2, "upper": 80}})
    sent = _cutoff_sent(monkeypatch, M, "certify")
    cert = M.certify(_steane_claiming(80), tlim=1)
    assert sent == [79] and cert["sides"]["X"]["status"] == "TIMEOUT"


def test_a_stabilizer_cutoff_above_64_reaches_the_tool(monkeypatch):
    M = _stab_module()
    _fake_stab_tool(monkeypatch, M, 75, {"distance_lower_bound": 2, "distance_upper_bound": 80, "status": "INCOMPLETE"})
    sent = _cutoff_sent(monkeypatch, M, "certify-stabilizer")
    doc = _stabilizer_doc()
    doc["distance"]["d"] = 80
    doc["distance"]["P"]["value"] = 80
    cert = M.certify(doc, tlim=1)
    assert sent == [79] and cert["sides"]["P"]["status"] == "TIMEOUT"


def test_the_router_still_sends_d_above_65_to_tropidist(monkeypatch):
    spec = importlib.util.spec_from_file_location("routed_certify_mod", os.path.join(_HERE, "routed_certify.py"))
    R = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(R)
    monkeypatch.setattr(R.qedist_certify, "certify", lambda doc, **kw: "qedist")
    for d, routed in ((65, "qedist"), (66, "tropidist")):
        if routed == "tropidist":
            monkeypatch.delenv("TROPIDIST_ROOT", raising=False)
            with pytest.raises(RuntimeError, match="needs tropidist"):
                R.certify(_steane_claiming(d))
        else:
            assert R.certify(_steane_claiming(d)) == routed


# -- the Rust backend (QEDist-RS qedist-cli) -----------------------------------
# A stand-in executable scripts each outcome; the mode comes from FAKE_RS_MODE
# and the sector from --sector, like the real per-sector CLI.

_FAKE_RS = """#!/usr/bin/env python3
import json, os, sys, time
if "--version" in sys.argv:
    print("qedist-cli 9.9"); raise SystemExit(0)
args = sys.argv[1:]
sector = args[args.index("--sector") + 1] if "--sector" in args else "both"
mode = os.environ.get("FAKE_RS_MODE", "exact")
if mode == "sleep":
    time.sleep(60); raise SystemExit(0)
if mode == "fail":
    print("Error: bogus input\\n\\n", file=sys.stderr); raise SystemExit(2)
base = {"solver_version": "9.9", "distance_scope": sector, "coverage_scope": "full",
        "sector": sector, "cutoff": 2, "status": "EXCLUDED", "witness_verified": True,
        "witness": [4, 5, 6], "witness_weight": 3, "witness_sector": sector,
        "distance_lower_bound": 3, "distance_upper_bound": 3, "exact_distance": 3}
if mode == "exact":
    print(json.dumps(base)); raise SystemExit(0)
if mode == "partial":
    base.update(distance_lower_bound=2, distance_upper_bound=None, exact_distance=None,
                witness=None, witness_weight=None, status="INCOMPLETE")
    print(json.dumps(base)); raise SystemExit(75)
if mode == "refute":
    base.update(distance_lower_bound=1, exact_distance=None)
    print(json.dumps(base)); raise SystemExit(10)
if mode == "refute_bad":
    base.update(distance_lower_bound=1, exact_distance=None, witness=[0, 1], witness_weight=2)
    print(json.dumps(base)); raise SystemExit(10)
print("unknown mode", file=sys.stderr); raise SystemExit(2)
"""


def _fake_rs(tmp_path):
    exe = tmp_path / "qedist-cli"
    exe.write_text(_FAKE_RS)
    exe.chmod(0o755)
    return str(exe)


def test_rust_exact_result_certifies_both_sides(tmp_path, monkeypatch):
    M = _module()
    monkeypatch.setenv("FAKE_RS_MODE", "exact")
    cert = M.certify(_steane_claiming(3), root=_fake_rs(tmp_path), tlim=5, threads=1, backend="rust", work_dir=tmp_path)
    assert cert["d_exact"] is True
    assert all(s["status"] == "UNSAT" and s["exact"] for s in cert["sides"].values())
    assert cert["solver"].startswith("qedist-cli 9.9") and cert["solver"].endswith("(rust)")
    assert "QEDist-RS" in cert["verification"]["note"]
    import jsonschema

    with open(os.path.join(_ROOT, "schema", "cert.schema.json"), encoding="utf-8") as f:
        jsonschema.validate(cert, json.load(f))


def test_rust_lighter_witness_is_reverified_and_refutes(tmp_path, monkeypatch):
    M = _module()
    monkeypatch.setenv("FAKE_RS_MODE", "refute")
    cert = M.certify(_steane_claiming(5), root=_fake_rs(tmp_path), tlim=5, threads=1, backend="rust", work_dir=tmp_path)
    assert not cert["d_exact"]
    assert all(b["status"] == "SAT" and b["witness"] == [4, 5, 6] for b in cert["sides"].values())


def test_rust_bad_witness_is_refused(tmp_path, monkeypatch):
    """B3: a weight-2 vector that is no logical must not become a refutation."""
    M = _module()
    monkeypatch.setenv("FAKE_RS_MODE", "refute_bad")
    with pytest.raises(M.QEDistCertifyError, match="not a nontrivial logical"):
        M.certify(_steane_claiming(5), root=_fake_rs(tmp_path), tlim=5, threads=1, backend="rust", work_dir=tmp_path)


def test_rust_partial_exit_75_is_a_timeout_record(tmp_path, monkeypatch):
    M = _module()
    monkeypatch.setenv("FAKE_RS_MODE", "partial")
    cert = M.certify(_steane_claiming(5), root=_fake_rs(tmp_path), tlim=5, threads=1, backend="rust", work_dir=tmp_path)
    assert not cert["d_exact"]
    assert all(s["status"] == "TIMEOUT" and s["lower_bound"] == 2 for s in cert["sides"].values())


def test_rust_failed_run_is_one_line_naming_the_error(tmp_path, monkeypatch):
    M = _module()
    monkeypatch.setenv("FAKE_RS_MODE", "fail")
    with pytest.raises(M.QEDistCertifyError) as e:
        M.certify(_steane_claiming(5), root=_fake_rs(tmp_path), tlim=5, threads=1, backend="rust", work_dir=tmp_path)
    assert "\n" not in str(e.value) and "bogus input" in str(e.value)


def test_rust_wrapper_kills_at_its_deadline(tmp_path, monkeypatch):
    """C4/C5: the tool's --timeout is advisory; the wrapper kills the group."""
    import time as _time

    M = _module()
    monkeypatch.setenv("FAKE_RS_MODE", "sleep")
    t0 = _time.time()
    cert = M.certify(
        _steane_claiming(5),
        root=_fake_rs(tmp_path),
        tlim=1,
        threads=1,
        backend="rust",
        deadline_grace_s=1.0,
        work_dir=tmp_path,
    )
    assert _time.time() - t0 < 30
    assert all(s["status"] == "TIMEOUT" and s["lower_bound"] is None for s in cert["sides"].values())
    assert not cert["d_exact"]


def test_rust_missing_tool_fails_closed_with_install_command(monkeypatch):
    M = _module()
    monkeypatch.setattr(M, "qedist_rs_root", lambda root=None: None)
    with pytest.raises(M.QEDistCertifyError, match="cargo build"):
        M.certify(_steane_claiming(3), tlim=1, backend="rust")


def test_rust_backend_refuses_stabilizer_entries():
    M = _module()
    with pytest.raises(M.QEDistCertifyError, match="CSS codes only"):
        M.certify(_stabilizer_doc(), tlim=1, backend="rust")


def test_real_qedist_refutes_a_claim_past_64_on_both_paths():
    """With the tool installed: Steane and [[5,1,3]] claimed at 80 come back SAT with their light logical."""
    if not _has_qedist():
        pytest.skip("QEDist not installed")
    M, S = _module(), _stab_module()
    cert = M.certify(_steane_claiming(80), root=os.environ.get("QEDIST"), tlim=60.0, threads=1)
    assert all(b["status"] == "SAT" and len(b["witness"]) == 3 for b in cert["sides"].values())
    doc = _stabilizer_doc()
    doc["distance"]["d"] = 80
    doc["distance"]["P"]["value"] = 80
    cert = S.certify(doc, root=os.environ.get("QEDIST"), tlim=60.0, threads=1)
    assert cert["sides"]["P"]["status"] == "SAT"
