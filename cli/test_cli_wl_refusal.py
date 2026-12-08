"""WL-tie refusal explains why the permutation audit did not run and names the command (issue #8476)."""

import json
import os
import subprocess
import sys

import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "cli"))
import qldpc  # noqa: E402

_STEANE = np.array(
    [
        [1, 1, 1, 1, 0, 0, 0],
        [1, 1, 0, 0, 1, 1, 0],
        [1, 0, 1, 0, 1, 0, 1],
    ],
    dtype=np.int8,
)


def _entry():
    return {"n": 18, "k": 14, "d": 2, "w": 10}


def test_audit_wl_match_records_missing_dependency_reason(monkeypatch):
    def boom(*_a, **_kw):
        raise ModuleNotFoundError("No module named 'pynauty'", name="pynauty")

    monkeypatch.setattr(qldpc.equivalence, "decide_pair", boom)
    dedup = {"checked": True, "match": "18-14-2.json", "kind": "WL signature"}
    got = qldpc.audit_wl_match({"n": 18, "code_type": "CSS"}, dedup)
    assert "audit" not in got
    assert "missing optional dependency 'pynauty'" in got["audit_error"]
    assert "uv run --extra research" in got["audit_error"]


def test_audit_wl_match_records_stabilizer_unsupported_reason():
    dedup = {"checked": True, "match": "18-14-2.json", "kind": "WL signature"}
    got = qldpc.audit_wl_match({"n": 18, "code_type": "stabilizer"}, dedup)
    assert "audit" not in got
    assert "stabilizer" in got["audit_error"]
    assert "CSS codes only" in got["audit_error"]


def test_refusal_message_names_reason_command_and_last_resort_warning():
    dedup = {
        "checked": True,
        "match": "18-14-2.json",
        "kind": "WL signature",
        "audit_error": "missing optional dependency 'pynauty' (run under `uv run --extra research`)",
    }
    msg, cmd = qldpc._wl_tie_refusal_detail(_entry(), dedup, code_path="cand/18-14-2.json")
    assert "did not run (missing optional dependency 'pynauty'" in msg
    assert "research/audits/permutation_audit.py pair cand/18-14-2.json codes/18-14-2.json" in cmd
    assert cmd in msg
    assert "last resort: --keep-wl-matches skips the equivalence check" in msg


def test_refusal_message_handles_undecided_and_gb_family_no_distinctly():
    und = {
        "checked": True,
        "match": "18-14-2.json",
        "kind": "WL signature",
        "audit": {"verdict": "undecided", "reason": "light-vector enumeration is over budget"},
    }
    msg, cmd = qldpc._wl_tie_refusal_detail(_entry(), und, code_path="cand.json")
    assert "over budget" in msg
    assert "--enum-budget 1000000000" in cmd
    assert "last resort" in msg

    gb = {
        "checked": True,
        "match": "18-14-2.json",
        "kind": "WL signature",
        "audit": {"verdict": "gb_family_no", "reason": "no cyclic two-block map"},
    }
    msg_gb, cmd_gb = qldpc._wl_tie_refusal_detail(_entry(), gb, code_path="cand.json")
    assert "did not run" not in msg_gb
    assert "no cyclic two-block map" in msg_gb
    assert "--enum-budget 1000000000" in cmd_gb


def test_permutation_audit_pair_subcommand_decides_css_pair(tmp_path):
    sup = [[int(q) for q in np.where(r)[0]] for r in _STEANE]
    perm = [1, 2, 3, 4, 5, 6, 0]
    inv = {i: perm[i] for i in range(7)}
    sup_p = [sorted(inv[q] for q in row) for row in sup]
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.write_text(json.dumps({"n": 7, "k": 1, "code_type": "CSS", "checks": {"X": sup, "Z": sup}}), encoding="utf-8")
    b.write_text(json.dumps({"n": 7, "k": 1, "code_type": "CSS", "checks": {"X": sup_p, "Z": sup_p}}), encoding="utf-8")
    proc = subprocess.run(
        [
            sys.executable,
            os.path.join(_ROOT, "research", "audits", "permutation_audit.py"),
            "pair",
            str(a),
            str(b),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    rec = json.loads(proc.stdout)
    assert rec["verdict"] == "equivalent"
