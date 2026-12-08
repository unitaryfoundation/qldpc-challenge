"""Unit tests for research/kit/fold_stim.py."""

import os
import sys

import stim

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "research", "kit"))

import fold_stim  # noqa: E402


def _synthetic_memory_circuit(rounds=6):
    """Build an unrolled memory circuit with repeating rounds and end-of-circuit detectors."""
    c = stim.Circuit()
    c.append("R", [0, 1, 2])
    c.append("X_ERROR", [0, 1, 2], 0.001)
    for _ in range(rounds):
        c.append("TICK")
        c.append("R", [3, 4])
        c.append("X_ERROR", [3, 4], 0.001)
        c.append("TICK")
        c.append("CX", [0, 3, 1, 4])
        c.append("DEPOLARIZE2", [0, 3, 1, 4], 0.001)
        c.append("TICK")
        c.append("CX", [1, 3, 2, 4])
        c.append("DEPOLARIZE2", [1, 3, 2, 4], 0.001)
        c.append("TICK")
        c.append("M", [3, 4], 0.001)
    c.append("TICK")
    c.append("M", [0, 1, 2], 0.001)
    total = 2 * rounds + 3
    # Round 0 detectors
    c.append("DETECTOR", [stim.target_rec(0 - total)])
    c.append("DETECTOR", [stim.target_rec(1 - total)])
    # Round-to-round difference detectors
    for r in range(1, rounds):
        c.append("DETECTOR", [stim.target_rec(2 * r - total), stim.target_rec(2 * (r - 1) - total)])
        c.append("DETECTOR", [stim.target_rec(2 * r + 1 - total), stim.target_rec(2 * (r - 1) + 1 - total)])
    # Closure detectors
    c.append("DETECTOR", [stim.target_rec(-3), stim.target_rec(-2), stim.target_rec(-5)])
    c.append("DETECTOR", [stim.target_rec(-2), stim.target_rec(-1), stim.target_rec(-4)])
    c.append("OBSERVABLE_INCLUDE", [stim.target_rec(-3)], 0)
    return c


def test_fold_gates_preserves_flattened_circuit_and_shrinks_text():
    c = _synthetic_memory_circuit(rounds=8)
    folded, changed = fold_stim.fold_gates(c)
    assert changed is True
    assert "REPEAT 8 {" in str(folded)
    assert folded.flattened() == c.flattened()
    assert len(str(folded)) < len(str(c))


def test_fold_full_folds_detectors_and_preserves_dem():
    c = _synthetic_memory_circuit(rounds=8)
    folded, mode = fold_stim.fold_full(c, require_exact_dem=True)
    assert mode == "full"
    assert "REPEAT 7 {" in str(folded)
    assert str(folded.detector_error_model(decompose_errors=False, flatten_loops=True)) == str(
        c.detector_error_model(decompose_errors=False, flatten_loops=True)
    )
    assert len(str(folded)) < len(str(fold_stim.fold_gates(c)[0]))


def test_fold_file_dry_run_and_apply(tmp_path):
    p = tmp_path / "memory_z.stim"
    p.write_text(str(_synthetic_memory_circuit(rounds=6)) + "\n", encoding="utf-8")
    before = p.read_text(encoding="utf-8")
    rec_dry = fold_stim.fold_file(str(p), mode="gates", apply=False)
    assert rec_dry["mode"] == "gates" and rec_dry["new_bytes"] < rec_dry["old_bytes"]
    assert p.read_text(encoding="utf-8") == before
    rec_apply = fold_stim.fold_file(str(p), mode="gates", apply=True)
    assert rec_apply["mode"] == "gates"
    assert stim.Circuit.from_file(str(p)).flattened() == stim.Circuit(before).flattened()
