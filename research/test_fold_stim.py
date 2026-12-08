"""Unit tests for research/kit/fold_stim.py."""

import json
import os
import shutil
import sys

import pytest
import stim

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "research", "kit"))
sys.path.insert(0, os.path.join(_ROOT, "research"))
sys.path.insert(0, os.path.join(_ROOT, "verify"))

import circuit_verify  # noqa: E402
import fold_stim  # noqa: E402
import ler_priority  # noqa: E402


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


def test_fold_file_dry_run_and_apply(tmp_path):
    p = tmp_path / "memory_z.stim"
    p.write_text(str(_synthetic_memory_circuit(rounds=6)) + "\n", encoding="utf-8")
    before = p.read_text(encoding="utf-8")
    rec_dry = fold_stim.fold_file(str(p), apply=False)
    assert rec_dry["mode"] == "gates" and rec_dry["new_bytes"] < rec_dry["old_bytes"]
    assert rec_dry["old_zlib_bytes"] > 0 and rec_dry["new_zlib_bytes"] > 0
    assert p.read_text(encoding="utf-8") == before
    rec_apply = fold_stim.fold_file(str(p), apply=True)
    assert rec_apply["mode"] == "gates"
    assert stim.Circuit.from_file(str(p)).flattened() == stim.Circuit(before).flattened()


@pytest.mark.parametrize("slug", ["72-12-6", "16-4-4"])
def test_folded_committed_circuit_passes_verify_circuit_and_ler_priority(tmp_path, slug):
    code_path = os.path.join(_ROOT, "codes", f"{slug}.json")
    circ_dir = os.path.join(_ROOT, "circuits", slug)
    if not (os.path.exists(code_path) and os.path.isdir(circ_dir)):
        pytest.skip(f"sparse checkout missing {slug} circuit fixture")
    with open(code_path, encoding="utf-8") as f:
        doc = json.load(f)
    out_dir = tmp_path / slug
    shutil.copytree(circ_dir, out_dir)
    rounds = doc["circuit"]["rounds"]
    for basis in ("x", "z"):
        orig_path = os.path.join(circ_dir, f"memory_{basis}.stim")
        folded_path = out_dir / f"memory_{basis}.stim"
        unrolled_depth = ler_priority.ticks_per_round(orig_path, rounds)
        rec = fold_stim.fold_file(str(folded_path), apply=True)
        assert rec["mode"] == "gates"
        assert rec["new_bytes"] < rec["old_bytes"]
        assert "REPEAT " in folded_path.read_text(encoding="utf-8")
        # Text-level reader must agree with the unrolled circuit after folding.
        assert ler_priority.ticks_per_round(str(folded_path), rounds) == unrolled_depth
    rep = circuit_verify.verify_circuit(doc, str(out_dir))
    failed = [c for c in rep["checks"] if not c["ok"]]
    assert rep["ok"], f"verify_circuit failed on folded {slug}: {failed}"
