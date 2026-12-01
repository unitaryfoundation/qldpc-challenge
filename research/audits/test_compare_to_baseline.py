"""compare_to_baseline reports structural and Tier B comparison, read-only."""

import importlib.util
import json
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))


def _script():
    spec = importlib.util.spec_from_file_location(
        "compare_to_baseline_script", os.path.join(_HERE, "compare_to_baseline.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_summary_reads_benchmark_block():
    mod = _script()
    d = {
        "n": 100,
        "k": 10,
        "distance": {"d": 8, "X": {"confidence": "upper_bound"}},
        "family": "bivariate-bicycle",
        "benchmark": {
            "status": "documented",
            "hardware_track": "unrestricted",
            "noise_model": {"type": "circuit-level depolarizing", "physical_error_rate": 0.001},
            "surface_baseline": {"slug": "944-105-4", "type": "board entry"},
            "decoder": {"name": "BP+OSD", "type": "BP+OSD"},
            "resources": {
                "candidate": {"data_qubits": 100, "ancilla_qubits": 50, "total_qubits": 150},
                "baseline": {"data_qubits": 944, "ancilla_qubits": 0, "total_qubits": 944},
            },
            "target_logical_error_rate": 1e-3,
            "measured_logical_error_rate": 5e-4,
        },
    }
    s = mod.summary(d, "codes/x.json")
    assert s["benchmark"]["status"] == "documented"
    assert mod.kd2(s) == (10 * 8 * 8) / 100


def test_cli_runs_on_two_entries(tmp_path):
    cand = {"n": 10, "k": 2, "distance": {"d": 3, "X": {"confidence": "upper_bound"}}, "family": "other"}
    base = {"n": 9, "k": 2, "distance": {"d": 3, "X": {"confidence": "exact"}}, "family": "topological"}
    cp = tmp_path / "c.json"
    bp = tmp_path / "b.json"
    cp.write_text(json.dumps(cand))
    bp.write_text(json.dumps(base))
    r = subprocess.run(
        [sys.executable, os.path.join(_HERE, "compare_to_baseline.py"), str(cp), str(bp)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stderr
    assert "kd^2/n" in r.stdout
