"""The Distcert adapter keeps only what the board can re-check, and each outcome reads as itself.

A stand-in interpreter plays the tool for every outcome; the real tool runs
when DISTCERT_PYTHON names an environment that has it.
"""

import copy
import json
import os
import stat
import sys
import time

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
for _p in ("verify", "research/kit", "research/certs", "research/audits"):
    sys.path.insert(0, os.path.join(_ROOT, _p))
import check_certs  # noqa: E402
import distcert as DC  # noqa: E402
import distcert_certify as C  # noqa: E402
import distcert_upper as U  # noqa: E402
import validation_gate as G  # noqa: E402

real = pytest.mark.skipif(not os.environ.get(DC.ENV_PYTHON), reason=f"needs Distcert in {DC.ENV_PYTHON}")


# tests of the warm-up and the pin check themselves
_OWN_CHECKS = {
    "test_a_cold_cache_is_compiled_outside_the_deadline_and_a_failed_compile_is_an_error",
    "test_a_build_other_than_the_pin_is_refused_unless_allowed",
}


@pytest.fixture(autouse=True)
def _evaluated_build(request, monkeypatch):
    """Treat the stand-in interpreters as the evaluated build, already compiled: they are not a Distcert install."""
    if request.node.get_closest_marker("skipif") or request.node.name in _OWN_CHECKS:
        return
    monkeypatch.setattr(DC, "warm", lambda python, mode: None)
    monkeypatch.setattr(DC, "installed_commit", lambda python: DC.PIN)


def _logical(doc, side):
    return sorted(doc["distance"][side]["witness"])


def _fake(tmp_path, body):
    """Return an interpreter that ignores the runner and executes ``body`` with ``dst`` and ``opt`` set."""
    exe = tmp_path / "python"
    exe.write_text(
        f"#!{sys.executable}\nimport json, sys, time\ndst, opt = sys.argv[-2], json.loads(sys.argv[-1])\n{body}"
    )
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    return str(exe)


def _writes(**rec):
    base = {"lower": None, "upper": None, "logical": None, "seconds": 0.1, "check_seconds": 0.0, "notes": []}
    return f"json.dump({ {**base, 'timeline': [[0.1, None, 3]], **rec}!r}, open(dst, 'w'))\n"


def test_a_closed_entry_is_a_solver_level_certificate_the_schema_and_checker_accept(tmp_path):
    import jsonschema

    doc = G.steane()
    cert = C.certify(doc, python=_fake(tmp_path, _writes(lower=3)), tlim=5)
    with open(os.path.join(_ROOT, "schema", "cert.schema.json"), encoding="utf-8") as f:
        jsonschema.validate(cert, json.load(f))
    assert check_certs.evidence_problems("7-1-3", cert) == []
    assert cert["d_exact"] and cert["verification"]["level"] == "solver" and cert["logical_classes"] == 1


def test_sides_that_claim_different_distances_are_run_at_their_own_claims():
    with open(os.path.join(_ROOT, "codes", "12-3-3.json"), encoding="utf-8") as f:
        doc = json.load(f)
    claims = {s: doc["distance"][s]["value"] for s in "XZ"}
    assert claims["X"] != claims["Z"]
    asked = []

    def runner(doc, mode, *, side=None, target=None, **_):
        asked.append((mode, side, target))
        return {"lower": target, "logical": None, "seconds": 0.1, "status": "ok"}

    assert C.certify(doc, python=None, runner=runner)["d_exact"]
    assert asked == [("lower", s, claims[s]) for s in "XZ"]


def test_partial_and_refuted_sides_are_not_exact():
    timed = C.side_block("X", 5, {"lower": 3, "seconds": 9}, tlim=9)
    assert (timed["status"], timed["lower_bound"], timed["exact"]) == ("TIMEOUT", 3, False)
    light = {"lower": 3, "logical": ["X", [2, 0, 1]], "seconds": 1}
    assert C.side_block("X", 5, light, tlim=9)["witness"] == [0, 1, 2]
    assert C.side_block("Z", 5, light, tlim=9)["status"] == "TIMEOUT"  # an X logical says nothing of d_Z
    with pytest.raises(DC.DistcertError, match="proved d >= 6"):
        C.side_block("X", 5, {"lower": 6, "seconds": 1}, tlim=9)


@pytest.mark.parametrize(
    "logical, upper",
    [(["X", [0]], 1), (["X", [0, 1, 99]], 3), (["X", [0, 0, 1]], 3), (["X", "stabilizer"], 4), (["X", "good"], 2)],
    ids=["not-in-kernel", "out-of-range", "repeated", "stabilizer", "wrong-weight"],
)
def test_a_vector_the_board_refuses_is_an_error(tmp_path, logical, upper):
    doc = G.steane()
    support = {"stabilizer": doc["checks"]["X"][0], "good": _logical(doc, "X")}.get(str(logical[1]), logical[1])
    with pytest.raises(DC.DistcertError, match="board's check"):
        DC.run(doc, "upper", python=_fake(tmp_path, _writes(upper=upper, logical=["X", support])), tlim=1)


def test_a_logical_of_the_side_not_asked_for_is_refused(tmp_path):
    doc = G.steane()
    py = _fake(tmp_path, _writes(upper=3, logical=["Z", _logical(doc, "Z")]))
    assert DC.run(doc, "upper", python=py, tlim=1)["upper"] == 3
    with pytest.raises(DC.DistcertError):
        DC.run(doc, "upper", python=py, tlim=1, side="X")


def test_a_certificate_the_tools_checker_rejects_is_an_error_not_a_bound(tmp_path):
    with pytest.raises(DC.DistcertError, match="rejected"):
        DC.run(G.steane(), "lower", python=_fake(tmp_path, _writes(lower=0, notes=["certificate rejected"])), tlim=1)


def test_a_run_past_the_deadline_is_killed_with_its_children_and_proves_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(DC, "FLOOR", 1.0)
    pid = tmp_path / "pid"
    body = f"import subprocess\np = subprocess.Popen(['sleep', '60'])\nopen({str(pid)!r}, 'w').write(str(p.pid))\n"
    t0 = time.time()
    cert = C.certify(G.steane(), python=_fake(tmp_path, body + "time.sleep(60)\n"), tlim=0.1)
    assert time.time() - t0 < 20
    assert {b["status"] for b in cert["sides"].values()} == {"TIMEOUT"} and not cert["d_exact"]
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


def test_failures_are_one_line_and_a_missing_tool_names_the_install(tmp_path):
    with pytest.raises(DC.DistcertError, match=r"exit 3\): ValueError: boom$"):
        DC.run(
            G.steane(),
            "lower",
            python=_fake(tmp_path, "sys.exit(print('x\\nValueError: boom', file=sys.stderr) or 3)"),
            tlim=1,
        )
    with pytest.raises(DC.DistcertError, match="uv pip install"):
        DC.run(G.steane(), "lower", python=None, tlim=1)
    with open(os.path.join(_ROOT, "codes", "5-1-3.json"), encoding="utf-8") as f:
        with pytest.raises(ValueError, match="CSS codes only"):
            C.certify(json.load(f), python=None)


def test_the_audit_keeps_the_support_of_a_refutation(tmp_path):
    doc = copy.deepcopy(G.steane())
    light = _logical(doc, "X")
    for key in ("X", "Z"):
        doc["distance"][key]["value"] = 4
    doc["distance"]["d"] = 4
    path = tmp_path / "claim.json"
    path.write_text(json.dumps(doc))
    row = U.audit(str(path), python=_fake(tmp_path, _writes(upper=3, logical=["X", light])), seconds=1, seed=0)
    assert row["status"] == "refuted" and row["witness"] == light and row["found"] == 3


@real
def test_the_tool_itself_certifies_steane_and_refutes_an_overclaim():
    py = DC.find_python()
    doc = G.steane()
    assert C.certify(doc, python=py, tlim=10)["d_exact"]
    rec = DC.run(doc, "lower", python=py, tlim=10, target=5)
    assert rec["lower"] <= 3 and (rec["upper"] is None or rec["upper"] == 3)
    assert DC.run(doc, "exact", python=py, tlim=10)["lower"] == 3
    assert DC.run(doc, "upper", python=py, tlim=3)["upper"] == 3


def test_a_cold_cache_is_compiled_outside_the_deadline_and_a_failed_compile_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(DC, "_warm", set())

    def interpreter(name, body):
        exe = tmp_path / name
        exe.write_text(f"#!{sys.executable}\nimport sys\n{body}\n")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        return str(exe)

    calls = tmp_path / "calls"
    py = interpreter("good", f"open({str(calls)!r}, 'a').write(sys.argv[-1] + chr(10))")
    DC.warm(py, "lower")
    DC.warm(py, "lower")
    assert calls.read_text().split() == ["lower"]  # once per interpreter and process
    bad = interpreter("bad", "sys.exit(print('boom', file=sys.stderr) or 1)")
    with pytest.raises(DC.DistcertError, match="compiling the lower mode's kernels failed: boom"):
        DC.warm(bad, "lower")


def test_a_build_other_than_the_pin_is_refused_unless_allowed(tmp_path, monkeypatch):
    monkeypatch.setattr(DC, "warm", lambda python, mode: None)
    py = _fake(tmp_path, _writes(lower=3))
    for commit, words in (("0" * 40, "commit 000000000000"), (None, "not recorded")):
        monkeypatch.setattr(DC, "installed_commit", lambda python, c=commit: c)
        with pytest.raises(DC.DistcertError, match=words):
            C.certify(G.steane(), python=py, tlim=5)
        cert = C.certify(G.steane(), python=py, tlim=5, allow_unpinned=True)
        assert cert["d_exact"] and cert["solver"].startswith("Distcert " + (commit[:12] if commit else "unpinned"))


def test_each_entry_keeps_its_certificates_in_a_folder_of_its_own(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(
        C, "certify", lambda doc, **kw: seen.append(kw["certificate_dir"]) or {"d_exact": True, "sides": {}}
    )
    monkeypatch.setattr(DC, "find_python", lambda path: "py")
    for slug in ("7-1-3", "12-3-3"):
        C.main([os.path.join(_ROOT, "codes", f"{slug}.json"), "--certificates", str(tmp_path)])
    assert seen == [str(tmp_path / "7-1-3"), str(tmp_path / "12-3-3")]


def _row_of(rec):
    return lambda doc, mode, **kw: {"status": "ok", "wall": 1.0, "timeline": [[0.5, None, rec["upper"]]], **rec}


def test_a_find_is_judged_against_its_own_sides_claim_and_keeps_its_support(tmp_path):
    doc = copy.deepcopy(G.steane())
    doc["distance"]["X"]["value"] = 5  # d stays 3, from the Z side
    path = tmp_path / "7-1-3.json"
    path.write_text(json.dumps(doc))
    support = [0, 1, 2, 3]
    row = U.audit(str(path), python="py", seconds=1, seed=0, runner=_row_of({"upper": 4, "logical": ["X", support]}))
    assert row["status"] == "refuted" and row["side_claimed"] == 5 and row["witness"] == support
    row = U.audit(str(path), python="py", seconds=1, seed=0, runner=_row_of({"upper": 3, "logical": ["Z", [4, 5, 6]]}))
    assert row["status"] == "reached" and "witness" not in row


def test_a_rerun_resumes_the_record_and_never_erases_a_find(tmp_path, monkeypatch):
    out = tmp_path / "rec.json"
    monkeypatch.setattr(DC, "pin_problem", lambda python: "")
    monkeypatch.setattr(DC, "solver_string", lambda python: "Distcert test")
    monkeypatch.setattr(DC, "find_python", lambda path: "py")
    first = {"slug": "7-1-3", "seed": 0, "seconds": 60.0, "status": "refuted", "witness": [1, 2]}
    out.write_text(json.dumps({"tool": "Distcert test", "rows": [first]}))
    ran = []
    monkeypatch.setattr(
        U,
        "audit",
        lambda path, **kw: (
            ran.append(path)
            or {"slug": os.path.basename(path)[:-5], "seed": kw["seed"], "seconds": kw["seconds"], "status": "missed"}
        ),
    )
    paths = [os.path.join(_ROOT, "codes", f"{s}.json") for s in ("7-1-3", "12-3-3")]
    assert U.main([*paths, "--out", str(out)]) == 1  # the kept refutation still counts
    rows = json.loads(out.read_text())["rows"]
    assert ran == paths[1:] and rows[0] == first and [r["slug"] for r in rows] == ["7-1-3", "12-3-3"]
    out.write_text(json.dumps({"tool": "Distcert other", "rows": []}))
    with pytest.raises(SystemExit):
        U.main([*paths, "--out", str(out)])


def test_shards_split_the_list_without_overlap():
    paths = [f"codes/{i}.json" for i in range(7)]
    parts = [U.shard(paths, f"{i}/3") for i in range(3)]
    assert sorted(sum(parts, [])) == sorted(paths) and parts[0] == paths[0::3]
    with pytest.raises(ValueError):
        U.shard(paths, "3/3")
