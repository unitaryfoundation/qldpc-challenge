"""Regression tests for the refutation gate, second half.

The stabilizer-word stage and the vocabulary/lineage pre-check, each driving
``gate_changed.py`` in a subprocess against the whole board.

Split from verify/test_refute_gate.py so the two halves can run in different
self-test shards (issue #9068); each reads the board through the session's
board memo. The synthetic fixtures are shared with that file.

Run: uv run python -m pytest verify/test_refute_gate_stages.py
"""

import json
import os
import sys

import gf2
import numpy as np
import pytest
from test_refute_gate import _heavy_logical, _synthetic_gb_doc, _synthetic_gb_matrices

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_fail = []


def check(name, cond):
    print(f"  {'ok  ' if cond else 'FAIL'}  {name}")
    if not cond:
        _fail.append(name)


def _deleted_qubit_fixture_doc(claim, q=5):
    """Return the synthetic circulant GB code with qubit q deleted.

    The code is _synthetic_gb_matrices' with every check through q dropped.
    Each dropped check, cut down to the remaining qubits, is a logical of
    weight 5 (check weight 6, minus the deleted qubit). Inline symbols, not a
    board file (see _synthetic_gb_doc).
    """
    HX, HZ = _synthetic_gb_matrices()
    keep = [c for c in range(HX.shape[1]) if c != q]
    HX, HZ = HX[HX[:, q] == 0][:, keep], HZ[HZ[:, q] == 0][:, keep]
    n = HX.shape[1]
    k = n - gf2.rank(HX) - gf2.rank(HZ)

    def sup(M):
        return [sorted(int(j) for j in np.nonzero(r)[0]) for r in M]

    def one(v):
        return sorted(int(j) for j in np.nonzero(v)[0])

    vx, _ = _heavy_logical(HX, HZ, n, target=max(claim, 4), seed=1)
    vz, _ = _heavy_logical(HZ, HX, n, target=max(claim, 4), seed=2)
    return {
        "schema_version": "0.2",
        "name": f"[[{n},{k},{claim}]] synthetic deleted-qubit GB test fixture",
        "code_type": "CSS",
        "n": n,
        "k": k,
        "checks": {"X": sup(HX), "Z": sup(HZ)},
        "distance": {
            "d": claim,
            "X": {"value": claim, "confidence": "upper_bound", "witness": one(vx)},
            "Z": {"value": claim, "confidence": "upper_bound", "witness": one(vz)},
        },
        "provenance": {"authors": ["@test"], "construction": "test fixture", "date": "2026-01-01"},
        "family": "other",
    }


@pytest.mark.usefixtures("board_memo")
def test_stabilizer_word_stage_ordering():
    """Check that stage 0 (stabilizer words) runs first and short-circuits only on a hit.

    It needs no accelerator, and it short-circuits ONLY on a validated hit.

      * deleted-qubit code claiming more than (check weight - 1) -> refuted at
        stage 0 by a dropped check, and nothing else runs;
      * deleted-qubit code with a claim nothing can beat -> stage 0 proposes
        its words, none is lighter, and the FULL battery still runs, because
        a miss proves nothing;
      * intact circulant code, and a code with no shift at all -> stage 0
        proposes nothing and is left out of the method list.
    """
    import shutil
    import subprocess
    import tempfile

    def gate_receipt(doc=None, src=None):
        dst = os.path.join(ROOT, "codes", "zz-stabword-probe.json")
        if doc is not None:
            with open(dst, "w") as f:
                json.dump(doc, f)
        else:
            shutil.copy(os.path.join(ROOT, src), dst)
        try:
            with tempfile.TemporaryDirectory() as rd:
                subprocess.run(
                    [
                        sys.executable,
                        os.path.join(ROOT, "verify", "gate_changed.py"),
                        "--seed",
                        "0",
                        "--receipt-dir",
                        rd,
                        dst,
                    ],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                rp = os.path.join(rd, "zz-stabword-probe.json")
                if not os.path.exists(rp):
                    return None
                return json.load(open(rp))["trusted_validation"]["distance_gate"]
        finally:
            if os.path.exists(dst):
                os.remove(dst)

    g = gate_receipt(doc=_deleted_qubit_fixture_doc(claim=8))
    check("deleted-qubit fixture produced a receipt", g is not None)
    if g is not None:
        check("over-claimed deleted-qubit code is refuted", bool(g["refuted"]))
        check("stage 0 hit short-circuits the battery", g.get("short_circuited_by") == "stabilizer-word")
        check("only the stabilizer-word mechanism ran", list(g["methods"]) == ["stabilizer-word"])
        check("candidate words were proposed", g["stabilizer_words"] > 0)
        check("no general trials were spent", g["trials"] == 0 and not g["seeds"])
        check("no structural or fold search was spent", g["structural_trials"] == 0 and g["fold_partitions"] == 0)

    g = gate_receipt(doc=_deleted_qubit_fixture_doc(claim=1))
    check("un-beatable deleted-qubit fixture produced a receipt", g is not None)
    if g is not None:
        check("un-beatable deleted-qubit code is not refuted", not g["refuted"])
        check("stage 0 ran on it", "stabilizer-word" in g["methods"] and g["stabilizer_words"] > 0)
        check("a stage 0 MISS still pays the full battery", any(m.startswith("RIS") for m in g["methods"]))
        check("no short circuit on a miss", g.get("short_circuited_by") is None)

    g = gate_receipt(doc=_synthetic_gb_doc(claim=1))
    if g is not None:
        check("intact circulant code proposes no stabilizer word", "stabilizer-word" not in g["methods"])
        check("stabilizer words are zero for it", g["stabilizer_words"] == 0)

    g = gate_receipt(src=os.path.join("verify", "fixtures", "72-6-6.json"))
    if g is not None:
        check("code without a shift proposes no stabilizer word", "stabilizer-word" not in g["methods"])
        check("stabilizer words are zero for it", g["stabilizer_words"] == 0)
        check("its battery runs immediately", any(m.startswith("RIS") for m in g["methods"]))

    print(f"\n{'ALL PASS' if not _fail else 'FAILURES: ' + ', '.join(_fail)}")
    assert not _fail, _fail


@pytest.mark.usefixtures("board_memo")
def test_a_new_entry_without_a_vocabulary_tag_or_lineage_is_refused_before_any_search():
    """Check the gate's new-entry rules (issue #7959).

    No family, a family outside the vocabulary, and a derived construction
    naming no parent or base each fail before the battery; a tagged derived
    entry naming a board parent is not stopped by them (it goes on to the
    search like any new entry).
    """
    import subprocess

    def gate_output(doc):
        dst = os.path.join(ROOT, "codes", "zz-family-probe.json")
        with open(dst, "w") as f:
            json.dump(doc, f)
        try:
            r = subprocess.run(
                [sys.executable, os.path.join(ROOT, "verify", "gate_changed.py"), "--seed", "0", dst],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            return r.returncode, r.stdout
        finally:
            if os.path.exists(dst):
                os.remove(dst)

    base = _synthetic_gb_doc(claim=1)
    untagged = {k: v for k, v in base.items() if k != "family"}
    rc, out = gate_output(untagged)
    check("an untagged new entry fails", rc != 0 and "declares its construction family" in out)
    rc, out = gate_output(dict(base, family="check-deletion"))
    check("a retired tag fails", rc != 0 and "outside the vocabulary" in out)
    derived = dict(base, family="other")
    derived["provenance"] = dict(base["provenance"], construction="code-calculus v0.2rc greedy gated")
    rc, out = gate_output(derived)
    check("a derived entry naming nothing fails", rc != 0 and "names its parent entry" in out)
    derived["provenance"]["construction"] = "C-DELETE-CHECK a1 from codes/7-1-3.json (priced construction calculus)"
    rc, out = gate_output(derived)
    check("a derived entry naming a board parent passes the pre-check", "names its parent entry" not in out)

    print(f"\n{'ALL PASS' if not _fail else 'FAILURES: ' + ', '.join(_fail)}")
    assert not _fail, _fail
