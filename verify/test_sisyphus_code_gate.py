"""Stage 1c of the refutation gate: Sisyphus on the code distance.

What is pinned here:

  * the search only proposes. A support counts as a refutation only after
    gate_changed._validated_logical confirms it on the submitted matrices,
    and anything else it returns is dropped;
  * a validated hit settles the verdict and the RIS battery is not run; a
    miss proves nothing and the battery runs as before;
  * a search that could not run fails the entry closed, and the battery is
    not spent on it;
  * a stabilizer (non-CSS) code is searched once over its 2n columns, for
    the time of two sides, and a find counts only at its Pauli weight;
  * the stage leaves alone what it has no evidence for: a code under
    SISYPHUS_CODE_MIN_N qubits, a claim of 1;
  * where the battery runs, a CSS code with the accelerator built gets the
    fast pass with no python seed, at the python seed's own budget when the
    claim is standard; a stabilizer code keeps its python seed, and so does
    any code without the accelerator;
  * a deep CSS claim under SISYPHUS_ALONE_MIN_D at SISYPHUS_ALONE_MIN_N
    qubits or more gets the fast pass at FAST_LOW_D_TRIALS, or at what the
    single-codeword model asks for when that is more, and never above the
    deep target.

Every fixture is synthetic: a toric code built here. A test that asserted a
live board entry is over-stated would break the day the entry is corrected.
The orbit-fold stage sees the torus's shifts, so the tests of main() silence
it where the hit has to be this stage's, and one test leaves it on to show
that an earlier hit means this search is not started.
"""

import json
import math
import os
import subprocess

import gate_changed as gc
import numpy as np
import pytest

L = 8
N = 2 * L * L


def _toric(size=L):
    """Return the toric code of the given size and four of its logicals.

    The result is (HX, HZ, logicals), where logicals maps "X" and "Z" to a
    lightest logical of that side (weight `size`) and "X+" and "Z+" to the
    same logical times one check (weight `size` + 2).
    """
    n = 2 * size * size

    def h(i, j):
        return (i % size) * size + (j % size)

    def v(i, j):
        return size * size + (i % size) * size + (j % size)

    HX = np.zeros((size * size, n), dtype=np.int8)
    HZ = np.zeros((size * size, n), dtype=np.int8)
    for i in range(size):
        for j in range(size):
            r = i * size + j
            HX[r, [h(i, j), h(i, j - 1), v(i, j), v(i - 1, j)]] = 1
            HZ[r, [h(i, j), h(i + 1, j), v(i, j), v(i, j + 1)]] = 1
    x = np.zeros(n, dtype=np.int8)
    z = np.zeros(n, dtype=np.int8)
    x[[v(0, j) for j in range(size)]] = 1
    z[[h(0, j) for j in range(size)]] = 1
    words = {"X": x, "Z": z, "X+": (x + HX[0]) % 2, "Z+": (z + HZ[0]) % 2}
    assert not ((HX @ HZ.T) % 2).any()
    logicals = {name: sorted(int(q) for q in np.nonzero(w)[0]) for name, w in words.items()}
    for name, sup in logicals.items():
        assert gc._validated_logical(HX, HZ, n, size + 2 * name.endswith("+"), name[0], sup), name
    return HX, HZ, logicals


def _doc(claim, size=L):
    """Return a code document for the toric code that claims distance `claim`."""
    HX, HZ, logicals = _toric(size)
    n = HX.shape[1]
    plus = "" if claim <= size else "+"

    def supports(M):
        return [sorted(int(q) for q in np.nonzero(row)[0]) for row in M]

    return {
        "schema_version": "0.2",
        "name": f"[[{n},2,{claim}]] synthetic toric fixture",
        "code_type": "CSS",
        "n": n,
        "k": 2,
        "checks": {"X": supports(HX), "Z": supports(HZ)},
        "distance": {
            "d": claim,
            "X": {"value": claim, "confidence": "upper_bound", "witness": logicals["X" + plus]},
            "Z": {"value": claim, "confidence": "upper_bound", "witness": logicals["Z" + plus]},
        },
        "provenance": {"authors": ["@test"], "construction": "test fixture", "date": "2026-01-01"},
        "family": "other",
    }


def _proposer(answers, calls=None):
    """Return a stand-in for _sisyphus_propose that answers per side from `answers`."""

    def propose(path, claim, seconds, seed, code_side=None):
        if calls is not None:
            calls.append((code_side, claim, seconds, seed))
        rec = {"lightest": None, "witness": None, "steps": 100, "search_seconds": 0.5, "version": "stand-in"}
        rec.update(answers.get(code_side, {}))
        return rec

    return propose


def _boom(*a, **kw):
    raise AssertionError("the proposer must not run here")


def test_budget_shape():
    """The limit per side grows with the claimed d between the two bounds."""
    assert gc._sisyphus_code_seconds(1) == gc._sisyphus_code_seconds(2) == gc.SISYPHUS_CODE_MIN_SECONDS
    assert gc._sisyphus_code_seconds(10) == 20.0
    assert gc._sisyphus_code_seconds(30) < gc._sisyphus_code_seconds(40) < gc.SISYPHUS_CODE_MAX_SECONDS
    assert gc._sisyphus_code_seconds(60) == gc._sisyphus_code_seconds(500) == gc.SISYPHUS_CODE_MAX_SECONDS


@pytest.mark.parametrize(
    "doc",
    [
        _doc(6, size=4),  # 32 qubits: under SISYPHUS_CODE_MIN_N
        _doc(1),  # nothing can be lighter than 1
    ],
    ids=["small", "claim-1"],
)
def test_stage_is_skipped_where_it_does_not_apply(monkeypatch, doc):
    """The proposer is not started, and the note says no side was searched."""
    monkeypatch.setattr(gc, "_sisyphus_propose", _boom)
    res, note = gc._sisyphus_code_refute(doc, "unused.json", seed=0)
    assert res == (False, None, None, 0)
    assert note["sides"] == [] and note["rejected"] == 0


def test_the_threshold_is_where_the_constant_says(monkeypatch):
    """A code of exactly SISYPHUS_CODE_MIN_N qubits is searched; one qubit fewer is not."""
    doc = _doc(10)
    calls = []
    monkeypatch.setattr(gc, "_sisyphus_propose", _proposer({}, calls))
    monkeypatch.setattr(gc, "SISYPHUS_CODE_MIN_N", N)
    assert gc._sisyphus_code_refute(doc, "unused.json", seed=0)[1]["sides"] == ["X", "Z"]
    monkeypatch.setattr(gc, "SISYPHUS_CODE_MIN_N", N + 1)
    assert gc._sisyphus_code_refute(doc, "unused.json", seed=0)[1]["sides"] == []
    assert [c[0] for c in calls] == ["X", "Z"]


def test_a_valid_hit_on_x_refutes_and_z_is_not_searched(monkeypatch):
    """The first validated logical below the claim ends the stage."""
    doc = _doc(10)
    x = _toric()[2]["X"]
    calls = []
    monkeypatch.setattr(gc, "_sisyphus_propose", _proposer({"X": {"lightest": L, "witness": x}}, calls))
    res, note = gc._sisyphus_code_refute(doc, "doc.json", seed=3)
    assert res == (True, L, x, 100)
    assert note["sides"] == ["X"] and note["rejected"] == 0 and note["version"] == "stand-in"
    # the claim is the cut-off, the limit follows it, and the seed is passed through
    assert calls == [("X", 10, gc._sisyphus_code_seconds(10), 3)]


def test_a_valid_hit_on_z_refutes_after_x_found_nothing(monkeypatch):
    """Both sides are searched, and the steps of both are counted."""
    doc = _doc(10)
    z = _toric()[2]["Z"]
    monkeypatch.setattr(gc, "_sisyphus_propose", _proposer({"Z": {"lightest": L, "witness": list(reversed(z))}}))
    res, note = gc._sisyphus_code_refute(doc, "doc.json", seed=0)
    assert res == (True, L, z, 200)
    assert note["sides"] == ["X", "Z"] and note["search_seconds"] == 1.0


def test_a_word_no_lighter_than_the_claim_does_not_refute(monkeypatch):
    """The lightest word found is reported, without a witness."""
    doc = _doc(L)
    logicals = _toric()[2]
    answers = {
        "X": {"lightest": L + 2, "witness": logicals["X+"]},
        "Z": {"lightest": L, "witness": logicals["Z"]},
    }
    monkeypatch.setattr(gc, "_sisyphus_propose", _proposer(answers))
    res, note = gc._sisyphus_code_refute(doc, "doc.json", seed=0)
    assert res == (False, L, None, 200)
    assert note["sides"] == ["X", "Z"] and note["rejected"] == 0


def test_the_note_keeps_the_lightest_find_that_held(monkeypatch):
    """A find at the claim is kept as the lightest only once it holds; a heavier one is kept as it came.

    verify/search_reach.py reads it: a lightest find equal to the claim is a
    search that reached d, one above it a search that never came down to d.
    """
    doc = _doc(L)
    logicals = _toric()[2]
    monkeypatch.setattr(
        gc, "_sisyphus_propose", _proposer({"X": {"lightest": L, "witness": logicals["X"]}, "Z": {"lightest": L + 3}})
    )
    res, note = gc._sisyphus_code_refute(doc, "doc.json", seed=0)
    assert res == (False, L, None, 200) and note["lightest"] == L
    # the same weight on a word that is not a logical of the code does not count
    bad = [*logicals["X"][:-1], logicals["X"][0]]
    monkeypatch.setattr(
        gc, "_sisyphus_propose", _proposer({"X": {"lightest": L, "witness": bad}, "Z": {"lightest": L + 3}})
    )
    res, note = gc._sisyphus_code_refute(doc, "doc.json", seed=0)
    assert res == (False, L + 3, None, 200) and note["lightest"] == L + 3
    assert note["rejected"] == 0, "rejected counts proposals below the claim only"
    monkeypatch.setattr(gc, "_sisyphus_propose", _proposer({}))
    assert gc._sisyphus_code_refute(doc, "doc.json", seed=0)[1]["lightest"] is None


def _bad_proposals():
    HX, _, logicals = _toric()
    x = logicals["X"]
    return {
        "a check, not a logical": {"lightest": 4, "witness": sorted(int(q) for q in np.nonzero(HX[0])[0])},
        "not in the kernel": {"lightest": 2, "witness": [0, 1]},
        "the weight is not the support's": {"lightest": L - 1, "witness": x},
        "a repeated qubit": {"lightest": L, "witness": [*x[:-1], x[0]]},
        "out of range": {"lightest": 2, "witness": [0, N]},
        "a negative index": {"lightest": 2, "witness": [-1, 0]},
        "no support": {"lightest": 0, "witness": []},
        "the other side's logical": {"lightest": L, "witness": logicals["Z"]},
    }


@pytest.mark.parametrize("why", sorted(_bad_proposals()))
def test_a_proposal_counts_only_if_the_pinned_check_accepts_it(monkeypatch, why):
    """A proposal below the claim that is not a logical of that weight is dropped.

    The searcher is not trusted, so the claim stands, and the note counts the
    rejection instead of reporting the proposal as the lightest word found.
    """
    doc = _doc(10)
    monkeypatch.setattr(gc, "_sisyphus_propose", _proposer({"X": _bad_proposals()[why]}))
    res, note = gc._sisyphus_code_refute(doc, "doc.json", seed=0)
    assert res == (False, None, None, 200)
    assert note["sides"] == ["X", "Z"] and note["rejected"] == 1


def _fake_script(tmp_path, monkeypatch, body):
    script = tmp_path / "fake_propose.py"
    script.write_text(body)
    monkeypatch.setattr(gc, "SISYPHUS_SCRIPT", str(script))


def test_the_side_reaches_the_proposer_and_the_circuit_form_is_unchanged(tmp_path, monkeypatch):
    """--code-side is passed for a code side and left out for a memory circuit."""
    _fake_script(
        tmp_path,
        monkeypatch,
        "import json, sys\n"
        "print('SISYPHUS_RESULT ' + json.dumps({'lightest': None, 'witness': None, 'argv': sys.argv[1:]}))\n",
    )
    rec = gc._sisyphus_propose("doc.json", 10, 20, 3, code_side="Z")
    assert rec["argv"] == ["doc.json", "--below", "10", "--seconds", "20.0", "--seed", "3", "--code-side", "Z"]
    rec = gc._sisyphus_propose("memory_x.stim", 5, 15, 4)
    assert rec["argv"] == ["memory_x.stim", "--below", "5", "--seconds", "15.0", "--seed", "4"]


@pytest.mark.parametrize(
    "body, message",
    [
        ("import sys\nsys.stderr.write('some failure\\n')\nsys.exit(1)\n", "exited 1: some failure$"),
        (
            "import sys\nsys.stderr.write(\"No module named 'sisyphus_qec'\\n\")\nsys.exit(1)\n",
            "uv run --extra research",
        ),
        ("print('nothing useful')\n", "0 result lines"),
        ("print('SISYPHUS_RESULT {\"lightest\": 2}')\n", "declared shape"),
    ],
)
def test_a_search_that_cannot_answer_raises(tmp_path, monkeypatch, body, message):
    """A search that did not run is not a search that found nothing."""
    _fake_script(tmp_path, monkeypatch, body)
    with pytest.raises(RuntimeError, match=message):
        gc._sisyphus_code_refute(_doc(10), "doc.json", seed=0, seconds=1)


def test_a_search_that_hangs_is_killed(tmp_path, monkeypatch):
    """The limit plus the grace bounds the stage whatever the search does."""
    _fake_script(tmp_path, monkeypatch, "import time\ntime.sleep(600)\n")
    monkeypatch.setattr(gc, "SISYPHUS_GRACE", 2.0)
    with pytest.raises(RuntimeError, match="was killed"):
        gc._sisyphus_code_refute(_doc(10), "doc.json", seed=0, seconds=1)


def _write(tmp_path, doc):
    path = tmp_path / "doc.json"
    path.write_text(json.dumps(doc))
    return str(path)


def test_real_search_refutes_a_synthetic_overclaim(tmp_path):
    """The real proposer, in its own process, finds the weight-8 logical under a claim of 10."""
    pytest.importorskip("sisyphus_qec")
    doc = _doc(10)
    HX, HZ, _ = _toric()
    (refuted, w, wit, steps), note = gc._sisyphus_code_refute(doc, _write(tmp_path, doc), seed=1, seconds=20)
    assert refuted and w == L and steps > 0
    assert note["sides"] == ["X"] and note["rejected"] == 0 and note["version"]
    assert gc._validated_logical(HX, HZ, N, w, "X", wit)


def test_real_search_leaves_an_honest_claim_alone(tmp_path):
    """Nothing lighter than the distance exists, so nothing is reported on either side."""
    pytest.importorskip("sisyphus_qec")
    doc = _doc(L)
    (refuted, w, wit, steps), note = gc._sisyphus_code_refute(doc, _write(tmp_path, doc), seed=1, seconds=2)
    assert not refuted and wit is None and steps > 0
    assert w is None or w >= L
    assert note["sides"] == ["X", "Z"] and note["rejected"] == 0


def _mixed_doc(claim):
    """Return the toric code with a Hadamard on every third qubit, as a stabilizer (non-CSS) document.

    Every third qubit has its X and Z parts swapped, so checks and logicals
    are mixed and the distance is the toric code's.
    """
    doc = _doc(claim)
    HX, HZ, logicals = _toric()

    def pauli(sup, kind):
        out = {"X": [], "Z": []}
        for q in sup:
            out[("Z" if kind == "X" else "X") if q % 3 == 0 else kind].append(int(q))
        return out

    rows = [pauli(np.nonzero(r)[0], "X") for r in HX] + [pauli(np.nonzero(r)[0], "Z") for r in HZ]
    doc["code_type"] = "stabilizer"
    doc["checks"] = {"S": rows}
    doc["distance"] = {"d": claim, "confidence": "upper_bound", "witness": pauli(logicals["X"], "X")}
    word = doc["distance"]["witness"]
    return doc, sorted(word["X"] + [N + q for q in word["Z"]])


def test_a_stabilizer_code_has_one_side_for_the_time_of_two(monkeypatch):
    """A valid Pauli proposal refutes, with the witness in the {"X", "Z"} form the receipt keeps."""
    doc, word = _mixed_doc(10)
    calls = []
    monkeypatch.setattr(gc, "_sisyphus_propose", _proposer({"P": {"lightest": L, "witness": word}}, calls))
    res, note = gc._sisyphus_code_refute(doc, "doc.json", seed=3)
    assert res == (True, L, doc["distance"]["witness"], 100)
    assert note["sides"] == ["P"] and note["rejected"] == 0
    assert calls == [("P", 10, gc.SISYPHUS_PAULI_SHARE * gc._sisyphus_code_seconds(10), 3)]
    # the RIS battery still runs behind a miss: stage 1c stands alone on CSS codes only
    assert not gc._sisyphus_replaces_ris(dict(doc, n=900, distance={"d": 40}))


@pytest.mark.parametrize("why", ["a check", "not in the kernel", "wrong weight", "out of range", "negative", "empty"])
def test_a_pauli_proposal_counts_only_if_the_pinned_check_accepts_it(monkeypatch, why):
    """A proposal on a stabilizer code that is not a logical of that Pauli weight is dropped."""
    doc, word = _mixed_doc(10)
    first = doc["checks"]["S"][0]
    check = sorted(first["X"] + [N + q for q in first["Z"]])
    lightest, witness = {
        "a check": (4, check),
        "not in the kernel": (2, [0, 1]),
        "wrong weight": (L - 1, word),
        "out of range": (2, [0, 2 * N]),
        "negative": (2, [-1, 0]),
        "empty": (0, []),
    }[why]
    monkeypatch.setattr(gc, "_sisyphus_propose", _proposer({"P": {"lightest": lightest, "witness": witness}}))
    res, note = gc._sisyphus_code_refute(doc, "doc.json", seed=0)
    assert res == (False, None, None, 100) and note["rejected"] == 1


def test_a_y_counts_once(monkeypatch):
    """The weight checked is the Pauli weight: a qubit in both halves is one qubit."""
    doc, word = _mixed_doc(10)
    A, B = gc.H.stabilizer_matrices(doc)
    # times a check sharing one qubit's X part and another's Z part, the word gains Ys
    v = np.zeros(2 * N, dtype=np.int8)
    v[word] = 1
    both = next(u for r in np.concatenate([A, B], axis=1) if ((u := (v + r) % 2)[:N] & u[N:]).any())
    w = int((both[:N] | both[N:]).sum())
    assert w < int(both.sum())
    support = [int(q) for q in np.nonzero(both)[0]]
    assert gc._validated_pauli(A, B, N, w, support) == gc.H.pauli_witness(both, N)
    assert gc._validated_pauli(A, B, N, int(both.sum()), support) is None


def test_real_search_on_a_stabilizer_code(tmp_path):
    """The real proposer refutes an over-claim on a non-CSS code, and leaves the honest claim alone."""
    pytest.importorskip("sisyphus_qec")
    doc, _ = _mixed_doc(10)
    A, B = gc.H.stabilizer_matrices(doc)
    (refuted, w, wit, steps), note = gc._sisyphus_code_refute(doc, _write(tmp_path, doc), seed=1, seconds=10)
    assert refuted and w == L and steps > 0 and note["sides"] == ["P"] and note["rejected"] == 0
    assert gc._validated_pauli(A, B, N, w, wit["X"] + [N + q for q in wit["Z"]]) == wit
    doc, _ = _mixed_doc(L)
    (refuted, w, wit, _), note = gc._sisyphus_code_refute(doc, _write(tmp_path, doc), seed=1, seconds=1)
    assert not refuted and wit is None and note["rejected"] == 0 and (w is None or w >= L)


def test_twisted_shifts_are_read_from_the_group():
    """The x+1, z-1 shift of a mirror-fold code is found; a code without a symmetry gets the identity."""
    import sisyphus_propose as SP

    P = 15
    S = np.zeros((P, 2 * P), dtype=np.uint8)
    for i in range(P):  # X at i, i+1, i+3 and Z at -i, 2-i: x moves by +1 and z by -1
        S[i, [i, (i + 1) % P, (i + 3) % P]] = 1
        S[i, [P + (-i) % P, P + (2 - i) % P]] = 1
    images = SP.twisted_shifts(S, P)
    assert len(images) == P
    assert images[1][0] == 1 and images[1][P + 5] == P + 4
    odd = S.copy()
    odd[0, 7] ^= 1
    assert SP.twisted_shifts(odd, P).tolist() == [list(range(2 * P))]


def test_descend_keeps_the_class_and_never_gains_weight():
    """Adding generators lowers the Pauli weight and leaves a logical a logical."""
    import sisyphus_propose as SP

    doc, word = _mixed_doc(10)
    A, B = gc.H.stabilizer_matrices(doc)
    S = np.concatenate([A, B], axis=1).astype(np.uint8)
    v = np.zeros(2 * N, dtype=np.uint8)
    v[word] = 1
    heavy = (v + S[:3].sum(0)) % 2
    out = SP.descend(heavy, S, N, np.random.default_rng(0))
    assert (out[:N] | out[N:]).sum() <= (heavy[:N] | heavy[N:]).sum()
    assert gc.H.valid_pauli_logical(out, A, B)


def test_proposer_does_not_search_where_it_cannot(tmp_path):
    """A side whose opposite checks are missing, or a claim of 1, is answered without a search.

    Sisyphus 0.2.1 raises on a kernel matrix without rows, which is what a
    distance-1 entry with one empty check matrix hands it.
    """
    pytest.importorskip("sisyphus_qec")
    import sisyphus_propose as SP

    doc = _doc(10)
    rec = SP.propose_code(_write(tmp_path, doc), "X", 1, 5, 0)
    assert rec["lightest"] is None and rec["witness"] is None and rec["steps"] == 0
    doc["checks"]["Z"] = []
    rec = SP.propose_code(_write(tmp_path, doc), "X", 10, 5, 0)
    assert rec["lightest"] is None and rec["steps"] == 0 and rec["side"] == "X" and rec["n"] == N


# --- the wiring in main() ---------------------------------------------------


def _git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def _gate(
    tmp_path, monkeypatch, doc, propose, cache=None, fold=False, accel=None, deep=None, fast_calls=None, fast_hit=None
):
    """Drive main() over one new entry with a stand-in proposer and a counted, silent battery.

    Returns (exit code, the battery calls, the gate block of the receipt,
    the receipt's verdict). The board passes and the receipt builder are
    replaced, since neither is what is under test and the first walks the
    committed board. The orbit-fold stage is silenced unless `fold` is set:
    it finds the torus's lightest logicals by itself. `accel` fixes whether
    the gate sees the accelerator (True: a stand-in, with the circulant stage
    silenced; False: none; None: whatever this machine has). `deep=False`
    makes the entry a standard claim: by default it is the only code of the
    board it sits in, so a record, so deep. `fast_calls` collects the fast
    pass's (seed, trials, max_seconds); `fast_hit` is a (weight, witness) it
    reports as a validated find.
    """
    root = tmp_path / "repo"
    (root / "codes").mkdir(parents=True)
    _git(tmp_path, "init", "-q", str(root))
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    (root / "README.md").write_text("base\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    path = os.path.join("codes", f"{doc['n']}-{doc['k']}-{doc['distance']['d']}.json")
    (root / path).write_text(json.dumps(doc))
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "add the code")

    battery = []

    def ris(doc, **kw):
        battery.append("RIS")
        return False, None, None, kw.get("trials", 0)

    def fast(doc, seed, trials, max_seconds=None):
        battery.append("RIS-fast")
        if fast_calls is not None:
            fast_calls.append((seed, trials, max_seconds))
        if fast_hit is not None:
            return True, fast_hit[0], fast_hit[1], trials
        return False, None, None, trials

    receipts = []
    if accel is not None:
        monkeypatch.setattr(gc, "GF", object() if accel else None)
        monkeypatch.setattr(gc, "_structural_refute", lambda doc, seed, trials: (False, None, None, 0))
    if deep is False:
        monkeypatch.setattr(gc, "board_record_slugs", lambda root: set())
    if not fold:
        monkeypatch.setattr(gc.H, "orbit_fold_refute", lambda doc, **kw: (False, None, None, 0))
    monkeypatch.setattr(gc.H, "refute_check", ris)
    monkeypatch.setattr(gc, "_fast_refute", fast)
    monkeypatch.setattr(gc, "_sisyphus_propose", propose)
    monkeypatch.setattr(gc, "validate_candidate", lambda doc, **kw: {"passed": True, "gates": {"verify": {"ok": True}}})
    monkeypatch.setattr(gc, "make_receipt", lambda doc, p, verdict, gate=None, **kw: {"gate": gate, "verdict": verdict})
    monkeypatch.setattr(gc, "write_receipt", lambda receipt, directory, slug: receipts.append(receipt))
    argv = [base, path, "--code-root", str(root), "--seed", "7", "--receipt-dir", str(tmp_path / "receipts")]
    if cache:
        argv += ["--search-cache", cache]
    rc = gc.main(argv)
    assert len(receipts) == 1
    return rc, battery, receipts[0]["gate"], receipts[0]["verdict"]


def test_main_hit_settles_the_verdict_and_skips_the_battery(tmp_path, monkeypatch, capsys):
    """A validated hit refutes the entry at stage 1c and no RIS trial is spent."""
    x = _toric()[2]["X"]
    calls = []
    rc, battery, gate, verdict = _gate(
        tmp_path, monkeypatch, _doc(10), _proposer({"X": {"lightest": L, "witness": x}}, calls)
    )
    out = capsys.readouterr().out
    assert rc == 1 and battery == []
    assert f"REFUTED  codes/{N}-2-10.json [sisyphus]: weight-{L} logical < claimed distance 10" in out
    assert gate["refuted"] and gate["short_circuited_by"] == "sisyphus"
    # stage 0 proposes words on a torus and misses; nothing runs after the hit
    assert gate["methods"][-1] == "sisyphus" and not any(m.startswith("RIS") for m in gate["methods"])
    assert gate["trials"] == 0 and gate["seeds"] == [] and gate["fast_trials"] == 0
    assert gate["sisyphus"]["sides"] == ["X"] and gate["sisyphus"]["failed"] is None
    assert not verdict["passed"] and verdict["gates"]["refute"]["refuted"]
    assert calls[0][3] == 7 + 17, "the stage draws its seed from the run's seed"


def test_main_earlier_hit_means_the_search_is_not_started(tmp_path, monkeypatch):
    """A structural stage that already refuted the entry leaves nothing for this one to do."""
    rc, battery, gate, _ = _gate(tmp_path, monkeypatch, _doc(10), _boom, fold=True)
    assert rc == 1 and battery == []
    assert gate["refuted"] and gate["short_circuited_by"] in ("orbit-fold", "circulant-GB")
    assert "sisyphus" not in gate["methods"]
    assert gate["sisyphus"] == {"sides": [], "failed": None}
    assert gate["pure_type"] is None, "a CSS code has no pure-type pass"


def test_main_refutes_a_pure_y_logical_before_any_search_and_records_the_coverage(tmp_path, monkeypatch, capsys):
    """The code of PR #17387 fails at stage 1b, and the receipt says which one-letter sectors were enumerated."""
    from test_heuristic_distance import _mirror_204

    monkeypatch.setattr(gc.H, "_fast", None)
    # a silent fold: the refutation below must come from the pure-type pass
    monkeypatch.setattr(gc.H, "orbit_fold_min_pauli_logical", lambda *a, **k: {"P": None, "partitions": 0, "frames": 1})
    doc = dict(_doc(26), k=9, name="[[204,9,26]]", **_mirror_204(26))
    rc, battery, gate, verdict = _gate(tmp_path, monkeypatch, doc, _boom, fold=True)
    assert rc == 1 and battery == [] and not verdict["passed"]
    assert "weight-20 logical < claimed distance 26" in capsys.readouterr().out
    assert gate["short_circuited_by"] == "orbit-fold"
    assert gate["pure_type"]["dims"] == {"X": 10, "Y": 18, "Z": 9} and gate["pure_type"]["sampled"] == []


@pytest.mark.parametrize("accel, first", [(True, "RIS-fast"), (False, "RIS#0")], ids=["accelerator", "no-accelerator"])
def test_main_miss_still_pays_the_battery(tmp_path, monkeypatch, capsys, accel, first):
    """A miss proves nothing: the battery runs after it, and the entry can pass."""
    rc, battery, gate, verdict = _gate(tmp_path, monkeypatch, _doc(L), _proposer({}), accel=accel)
    out = capsys.readouterr().out
    assert rc == 0 and battery
    assert "sisyphus x 2 sides @ <=16s + " in out and "no logical lighter than 8" in out
    assert not gate["refuted"] and gate["short_circuited_by"] is None
    assert gate["methods"].index("sisyphus") < gate["methods"].index(first), "the stage comes before the battery"
    assert gate["fast_trials"] > 0 if accel else gate["seeds"] and gate["trials"] > 0
    assert gate["sisyphus"]["sides"] == ["X", "Z"] and gate["sisyphus"]["seconds_per_side"] == 16.0
    assert gate["sisyphus"]["steps"] == 200 and gate["sisyphus"]["failed"] is None
    assert verdict["passed"]


def test_main_rejected_proposal_does_not_refute(tmp_path, monkeypatch):
    """A proposal the pinned check rejects leaves the verdict to the battery, and the receipt counts it."""
    rc, battery, gate, _ = _gate(tmp_path, monkeypatch, _doc(10), _proposer({"X": {"lightest": 2, "witness": [0, 1]}}))
    assert rc == 0 and battery
    assert not gate["refuted"] and gate["sisyphus"]["rejected"] == 1


def test_main_fails_closed_when_the_search_cannot_run(tmp_path, monkeypatch, capsys):
    """The entry fails, the battery is not spent on it, and nothing is left in the search cache."""

    def broken(*a, **kw):
        raise RuntimeError("sisyphus search exited 1: some failure")

    cache = str(tmp_path / "searchcache")
    rc, battery, gate, verdict = _gate(tmp_path, monkeypatch, _doc(L), broken, cache=cache)
    out = capsys.readouterr().out
    assert rc == 1 and battery == []
    assert f"FAIL     codes/{N}-2-{L}.json [sisyphus]" in out and "failing closed" in out
    assert "some failure" in out and "ok       " not in out
    assert not gate["refuted"] and gate["sisyphus"]["failed"] == "RuntimeError: sisyphus search exited 1: some failure"
    assert "sisyphus" not in gate["methods"]
    assert gate["seeds"] == [] and gate["trials"] == 0, "the receipt must not list a battery that did not run"
    assert not verdict["passed"]
    assert [f for _, _, fs in os.walk(cache) for f in fs] == []


def test_main_leaves_a_small_code_to_the_battery(tmp_path, monkeypatch):
    """Under the qubit threshold the stage is not run and the receipt says so."""
    rc, battery, gate, _ = _gate(tmp_path, monkeypatch, _doc(4, size=4), _boom)
    assert rc == 0 and battery
    assert "sisyphus" not in gate["methods"]
    assert gate["sisyphus"]["sides"] == [] and gate["sisyphus"]["failed"] is None


# --- where stage 1c stands alone: no RIS battery, a second seed if deep -------
#
# A torus of size 12 has 288 qubits and distance 12: the smallest fixture on
# the replacing side of both bounds.

BIG = 12
BIG_N = 2 * BIG * BIG
SECOND = 7 + gc.SISYPHUS_SECOND_SEED_OFFSET  # the tests of main() run with --seed 7


def _by_seed(answers, calls):
    """Return a stand-in proposer that answers per (seed, side) and records its calls."""

    def propose(path, claim, seconds, seed, code_side=None):
        calls.append((code_side, claim, seconds, seed))
        got = answers.get((seed, code_side), {})
        if isinstance(got, Exception):
            raise got
        rec = {"lightest": None, "witness": None, "steps": 100, "search_seconds": 0.5, "version": "stand-in"}
        rec.update(got)
        return rec

    return propose


@pytest.mark.parametrize(
    "n, d, code_type, replaced",
    [
        (gc.SISYPHUS_ALONE_MIN_N, gc.SISYPHUS_ALONE_MIN_D, "CSS", True),
        (996, 117, "CSS", True),
        (gc.SISYPHUS_ALONE_MIN_N - 1, 40, "CSS", False),
        (996, gc.SISYPHUS_ALONE_MIN_D - 1, "CSS", False),
        (996, 117, "stabilizer", False),
    ],
    ids=["at-both-bounds", "large", "one-qubit-short", "one-below-d", "stabilizer"],
)
def test_where_stage_1c_stands_alone(n, d, code_type, replaced):
    """CSS, at or above both bounds; everything else keeps the RIS battery."""
    doc = {"n": n, "code_type": code_type, "distance": {"d": d}}
    assert gc._sisyphus_replaces_ris(doc) is replaced
    assert gc.SISYPHUS_ALONE_MIN_N >= gc.SISYPHUS_CODE_MIN_N, "stage 1c has to run where it replaces the battery"


@pytest.mark.parametrize("accel", [True, False], ids=["accelerator", "no-accelerator"])
def test_main_large_css_deep_claim_gets_a_second_seed_and_no_ris(tmp_path, monkeypatch, capsys, accel):
    """Neither a python seed nor the fast pass is started; the search runs again on another seed."""
    calls = []
    rc, battery, gate, verdict = _gate(tmp_path, monkeypatch, _doc(BIG, size=BIG), _by_seed({}, calls), accel=accel)
    out = capsys.readouterr().out
    assert rc == 0 and battery == [], "no RIS trial is spent, with or without the accelerator"
    assert gate["deep"]
    assert [c[0] for c in calls] == ["X", "Z", "X", "Z"]
    assert [c[3] for c in calls] == [7 + 17, 7 + 17, SECOND, SECOND], "the second run has a seed of its own"
    assert len({c[2] for c in calls}) == 1, "and the same limit per side"
    methods = gate["methods"]
    assert methods.index("sisyphus") < methods.index("sisyphus#2")
    assert not any(m.startswith("RIS") for m in methods)
    assert gate["ris_replaced"] and gate["fast_trials"] == 0 and gate["fast_target"] == 0
    assert gate["seeds"] == [] and gate["trials"] == 0, "the receipt must not list a battery that did not run"
    assert gate["sisyphus_second"]["sides"] == ["X", "Z"] and gate["sisyphus_second"]["failed"] is None
    assert gate["sisyphus_second"]["seconds_per_side"] == gate["sisyphus"]["seconds_per_side"] == 24.0
    assert "deep, sisyphus second seed x 2 sides @ <=24s in place of the RIS battery" in out
    assert f"no logical lighter than {BIG}" in out
    assert not gate["refuted"] and verdict["passed"]


def test_main_large_css_standard_claim_has_stage_1c_alone(tmp_path, monkeypatch, capsys):
    """A claim that is not deep gets no battery and no second seed: its one run of stage 1c."""
    calls = []
    rc, battery, gate, verdict = _gate(
        tmp_path, monkeypatch, _doc(BIG, size=BIG), _by_seed({}, calls), accel=True, deep=False
    )
    out = capsys.readouterr().out
    assert rc == 0 and battery == [] and not gate["deep"]
    assert [c[3] for c in calls] == [7 + 17, 7 + 17], "only stage 1c searched"
    assert gate["ris_replaced"] and "sisyphus#2" not in gate["methods"]
    assert gate["sisyphus_second"] == {"sides": [], "failed": None}
    assert "standard, no RIS battery (stage 1c stands alone here)" in out
    assert verdict["passed"]


def test_main_second_seed_hit_refutes_the_entry(tmp_path, monkeypatch, capsys):
    """What the first seed missed and the second finds is a refutation like any other."""
    z = _toric(BIG)[2]["Z"]
    calls = []
    propose = _by_seed({(SECOND, "Z"): {"lightest": BIG, "witness": z}}, calls)
    rc, battery, gate, verdict = _gate(tmp_path, monkeypatch, _doc(BIG + 2, size=BIG), propose, accel=True)
    out = capsys.readouterr().out
    assert rc == 1 and battery == []
    claim = BIG + 2
    assert f"REFUTED  codes/{BIG_N}-2-{claim}.json [sisyphus#2]: weight-{BIG} logical < claimed distance {claim}" in out
    assert gate["refuted"] and gate["short_circuited_by"] is None, "the last search found it; nothing was cut short"
    assert gate["sisyphus_second"]["sides"] == ["X", "Z"]
    assert not verdict["passed"] and verdict["gates"]["refute"]["refuted"]


def test_main_second_seed_proposal_is_validated_like_the_first(tmp_path, monkeypatch):
    """A support that is no logical does not refute, and the receipt counts the rejection."""
    calls = []
    propose = _by_seed({(SECOND, "X"): {"lightest": 2, "witness": [0, 1]}}, calls)
    rc, _, gate, verdict = _gate(tmp_path, monkeypatch, _doc(BIG, size=BIG), propose, accel=True)
    assert rc == 0 and not gate["refuted"] and verdict["passed"]
    assert gate["sisyphus_second"]["rejected"] == 1 and gate["sisyphus"]["rejected"] == 0


def test_main_second_seed_is_not_spent_on_an_entry_stage_1c_refuted(tmp_path, monkeypatch):
    """The first run settled the verdict, so nothing runs after it."""
    x = _toric(BIG)[2]["X"]
    calls = []
    propose = _by_seed({(7 + 17, "X"): {"lightest": BIG, "witness": x}}, calls)
    rc, battery, gate, _ = _gate(tmp_path, monkeypatch, _doc(BIG + 2, size=BIG), propose, accel=True)
    assert rc == 1 and battery == []
    assert [c[3] for c in calls] == [7 + 17], "the hit on X ended the search"
    assert gate["short_circuited_by"] == "sisyphus" and "sisyphus#2" not in gate["methods"]
    assert gate["sisyphus_second"] == {"sides": [], "failed": None}


def test_main_fails_closed_when_the_second_seed_cannot_run(tmp_path, monkeypatch, capsys):
    """Nothing stands in for the battery then, so the entry fails and nothing is cached."""
    calls = []
    propose = _by_seed({(SECOND, "X"): RuntimeError("sisyphus search exited 1: some failure")}, calls)
    cache = str(tmp_path / "searchcache")
    rc, battery, gate, verdict = _gate(tmp_path, monkeypatch, _doc(BIG, size=BIG), propose, cache=cache, accel=True)
    out = capsys.readouterr().out
    assert rc == 1 and battery == [], "the battery is not a fallback"
    assert f"FAIL     codes/{BIG_N}-2-{BIG}.json [sisyphus#2]" in out and "failing closed" in out
    assert "some failure" in out and "ok       " not in out
    assert gate["sisyphus_second"]["failed"] == "RuntimeError: sisyphus search exited 1: some failure"
    assert gate["sisyphus"]["failed"] is None and "sisyphus#2" not in gate["methods"]
    assert not gate["refuted"] and not verdict["passed"]
    assert [f for _, _, fs in os.walk(cache) for f in fs] == []


@pytest.mark.parametrize(
    "claim, size",
    [(L, L), (10, 10)],
    ids=["128-qubits", "200-qubits-claiming-10"],
)
def test_main_keeps_the_battery_below_either_bound(tmp_path, monkeypatch, claim, size):
    """Under 200 qubits, or claiming less than 12, the RIS battery runs: the fast pass, on a CSS code."""
    calls = []
    rc, battery, gate, _ = _gate(tmp_path, monkeypatch, _doc(claim, size=size), _by_seed({}, calls), accel=True)
    assert rc == 0 and battery == ["RIS-fast"]
    assert [c[3] for c in calls] == [7 + 17, 7 + 17], "stage 1c only"
    assert "sisyphus#2" not in gate["methods"] and gate["methods"][-1] == "RIS-fast"
    assert not gate["ris_replaced"] and gate["fast_trials"] > 0
    assert gate["sisyphus_second"] == {"sides": [], "failed": None}


def test_main_below_the_bounds_without_the_accelerator_keeps_three_python_seeds(tmp_path, monkeypatch):
    """The battery that is kept is the whole of it, fallback included."""
    calls = []
    rc, battery, gate, _ = _gate(tmp_path, monkeypatch, _doc(L), _by_seed({}, calls), accel=False)
    assert rc == 0 and battery == ["RIS", "RIS", "RIS"]
    assert not gate["ris_replaced"] and "sisyphus#2" not in gate["methods"]
    assert gate["seeds"] == [7, 9, 10] and gate["trials"] > 0 and not gate["fast_alone"]


# --- the RIS battery on a CSS code: the fast pass, no python seed -------------
#
# Below the bounds above the battery runs. With the accelerator a CSS code
# gets RIS-fast alone; a stabilizer code keeps its python seed, and so does
# any code when the accelerator is not built.


def _stabilizer_doc(claim, size=4):
    """Return the toric code of `size` written as a stabilizer (non-CSS) document."""
    css = _doc(claim, size=size)
    rows = [{"X": r, "Z": []} for r in css["checks"]["X"]] + [{"X": [], "Z": r} for r in css["checks"]["Z"]]
    doc = dict(css, code_type="stabilizer", name=f"[[{css['n']},2,{claim}]] synthetic stabilizer fixture")
    doc["checks"] = {"S": rows}
    doc["distance"] = {
        "d": claim,
        "P": {"value": claim, "confidence": "upper_bound", "witness": {"X": css["distance"]["X"]["witness"], "Z": []}},
    }
    return doc


@pytest.mark.parametrize(
    "code_type, accel, alone",
    [("CSS", True, True), ("CSS", False, False), ("stabilizer", True, False), ("stabilizer", False, False)],
    ids=["css-accelerator", "css-no-accelerator", "stabilizer-accelerator", "stabilizer-no-accelerator"],
)
def test_where_the_fast_pass_is_the_whole_battery(monkeypatch, code_type, accel, alone):
    """CSS with the accelerator built, and nowhere else."""
    monkeypatch.setattr(gc, "GF", object() if accel else None)
    assert gc._fast_ris_alone({"n": 100, "code_type": code_type, "distance": {"d": 6}}) is alone


def test_main_css_deep_claim_gets_the_fast_pass_and_no_python_seed(tmp_path, monkeypatch, capsys):
    """The fast pass keeps its deep target and wall cap; the python seed is not started."""
    fast_calls = []
    doc = _doc(L)
    rc, battery, gate, verdict = _gate(tmp_path, monkeypatch, doc, _proposer({}), accel=True, fast_calls=fast_calls)
    out = capsys.readouterr().out
    trials, _, _ = gc._budget(doc["n"], True, fast=True)
    target = min(8_000_000, 150 * trials)
    assert rc == 0 and battery == ["RIS-fast"] and gate["deep"]
    assert fast_calls == [(7 + 7, target, gc.fast_seconds_for(doc["n"]))]
    assert not any(m.startswith("RIS#") for m in gate["methods"]) and gate["methods"][-1] == "RIS-fast"
    assert gate["fast_alone"] and gate["fast_trials"] == gate["fast_target"] == target
    assert gate["fast_seconds"] == gc.fast_seconds_for(doc["n"])
    assert gate["seeds"] == [] and gate["trials"] == 0 and gate["budget_seconds"] == 0.0, "no python seed ran"
    assert f"deep, fast x {target} (no python RIS seed)" in out
    assert verdict["passed"]


def test_main_css_standard_claim_gets_the_fast_pass_at_the_python_seeds_budget(tmp_path, monkeypatch, capsys):
    """Where the python seed was the whole battery, the fast pass takes its trials and its time limit."""
    fast_calls = []
    doc = _doc(L)
    rc, battery, gate, verdict = _gate(
        tmp_path, monkeypatch, doc, _proposer({}), accel=True, deep=False, fast_calls=fast_calls
    )
    out = capsys.readouterr().out
    trials, seconds, nseeds = gc._budget(doc["n"], False, fast=True)
    assert nseeds == 1
    assert rc == 0 and battery == ["RIS-fast"] and not gate["deep"]
    assert fast_calls == [(7 + 7, trials, seconds)], "the same trials per side and the same limit as the python seed"
    assert gate["fast_alone"] and gate["fast_trials"] == gate["fast_target"] == trials
    assert gate["fast_seconds"] == seconds
    assert gate["seeds"] == [] and gate["trials"] == 0
    assert f"standard, fast x {trials} (no python RIS seed)" in out
    assert verdict["passed"]


def test_main_css_standard_claim_without_the_accelerator_keeps_its_python_seed(tmp_path, monkeypatch, capsys):
    """Without the accelerator nothing changes: one python seed, as before."""
    rc, battery, gate, _ = _gate(tmp_path, monkeypatch, _doc(L), _proposer({}), accel=False, deep=False)
    out = capsys.readouterr().out
    trials, seconds, _ = gc._budget(N, False)
    assert rc == 0 and battery == ["RIS"]
    assert gate["seeds"] == [7] and gate["trials"] == trials and gate["budget_seconds"] == seconds
    assert not gate["fast_alone"] and gate["fast_trials"] == 0
    assert f"standard, {trials} trials" in out


def test_main_fast_pass_hit_refutes_a_css_entry(tmp_path, monkeypatch, capsys):
    """With no python seed beside it, a find of the fast pass is still a refutation like any other."""
    x = _toric()[2]["X"]
    rc, battery, gate, verdict = _gate(
        tmp_path, monkeypatch, _doc(10), _proposer({}), accel=True, deep=False, fast_hit=(L, x)
    )
    out = capsys.readouterr().out
    assert rc == 1 and battery == ["RIS-fast"]
    assert f"REFUTED  codes/{N}-2-10.json [RIS-fast]: weight-{L} logical < claimed distance 10" in out
    assert gate["refuted"] and gate["short_circuited_by"] is None
    assert not verdict["passed"] and verdict["gates"]["refute"]["refuted"]


@pytest.mark.parametrize(
    "deep, battery_expected",
    [(None, ["RIS", "RIS-fast"]), (False, ["RIS"])],
    ids=["deep", "standard"],
)
def test_main_stabilizer_code_keeps_its_python_seed(tmp_path, monkeypatch, deep, battery_expected):
    """On a stabilizer code the python seed scores Pauli weight; the fast pass does not replace it."""
    fast_calls = []
    doc = _stabilizer_doc(4)
    rc, battery, gate, _ = _gate(tmp_path, monkeypatch, doc, _boom, accel=True, deep=deep, fast_calls=fast_calls)
    trials, seconds, _ = gc._budget(doc["n"], deep is None, fast=True)
    assert rc == 0 and battery == battery_expected
    assert gate["seeds"] == [7] and gate["trials"] == trials and gate["budget_seconds"] == seconds
    assert not gate["fast_alone"] and "RIS#0" in gate["methods"]
    if deep is None:
        assert gate["deep"] and fast_calls == [(7 + 7, min(8_000_000, 150 * trials), gc.fast_seconds_for(doc["n"]))]
    else:
        assert fast_calls == [] and gate["fast_trials"] == 0


# --- the fast pass's target on a deep CSS claim under 12 at 200+ qubits -------
#
# There the target is FAST_LOW_D_TRIALS, raised to what the single-codeword
# model asks for and never above the deep target every other deep claim has.

WIDE = 10  # the toric code of this size has SISYPHUS_ALONE_MIN_N qubits


def _deep_target(n):
    """Return the fast pass's deep trial target at n qubits, as it is everywhere else."""
    return min(8_000_000, 150 * gc._budget(n, True, fast=True)[0])


def _sparse_doc(rows, claim, n=200):
    """Return what _fast_target reads of a code with `rows` disjoint weight-4 checks on each side."""
    checks = [list(range(4 * i, 4 * i + 4)) for i in range(rows)]
    return {"n": n, "code_type": "CSS", "checks": {"X": checks, "Z": checks}, "distance": {"d": claim}}


def _model_trials(n, r, d):
    """Return the model's trials from the binomials themselves, for one kernel of dimension r."""
    p = min(w * math.comb(n - w, r - 1) / math.comb(n, r) for w in range(1, d))
    return math.log(1 / gc.FAST_LOW_D_MISS) / p


def test_the_model_counts_what_its_formula_says():
    """The worst weight under the claim in the larger kernel, and infinity where no reduced row can hold it."""
    assert gc.SISYPHUS_ALONE_MIN_N == 2 * WIDE * WIDE
    assert gc._ris_trials_for_one_codeword(200, [101, 101], 10) == pytest.approx(_model_trials(200, 101, 10), rel=1e-9)
    assert gc._ris_trials_for_one_codeword(200, [120, 170], 9) == pytest.approx(_model_trials(200, 170, 9), rel=1e-9)
    assert gc._ris_trials_for_one_codeword(200, [170, 120], 9) == pytest.approx(_model_trials(200, 170, 9), rel=1e-9)
    assert gc._ris_trials_for_one_codeword(200, [170, 170], 9) > gc._ris_trials_for_one_codeword(200, [170, 170], 8)
    assert gc._ris_trials_for_one_codeword(10, [10, 5], 3) == math.inf


@pytest.mark.parametrize(
    "doc, deep, expected",
    [
        (_doc(WIDE, size=WIDE), True, gc.FAST_LOW_D_TRIALS),
        (_doc(WIDE, size=WIDE), False, None),
        (_doc(gc.SISYPHUS_ALONE_MIN_D, size=WIDE), True, _deep_target(200)),
        (_doc(L), True, _deep_target(N)),
        (dict(_doc(WIDE, size=WIDE), code_type="stabilizer"), True, _deep_target(200)),
        (_sparse_doc(10, 11), True, _deep_target(200)),
    ],
    ids=[
        "css-200-qubits-claiming-10",
        "standard-claim",
        "claiming-12",
        "128-qubits",
        "stabilizer",
        "model-asks-for-more-than-the-deep-target",
    ],
)
def test_where_the_fast_pass_gets_the_low_d_target(doc, deep, expected):
    """CSS, 200 qubits or more, a deep claim under 12, and the model content with it; the deep target elsewhere."""
    trials = gc._budget(doc["n"], deep, fast=True)[0]
    assert gc._fast_target(doc, deep, trials) == (trials if expected is None else expected)


def test_the_model_raises_the_low_d_target_where_it_asks_for_more():
    """A high-rate code claiming 9: more than FAST_LOW_D_TRIALS, in whole slices, under the deep target."""
    doc = _sparse_doc(30, 9)
    need = _model_trials(200, 170, 9)
    assert gc.FAST_LOW_D_TRIALS < need < _deep_target(200), "the fixture sits between the two targets"
    target = gc._fast_target(doc, True, gc._budget(200, True, fast=True)[0])
    assert target == math.ceil(need / gc.FAST_SLICE_MIN) * gc.FAST_SLICE_MIN
    assert target % gc.FAST_SLICE_MIN == 0 and need <= target < need + gc.FAST_SLICE_MIN


def test_main_deep_css_claim_under_12_at_200_qubits_gets_the_low_d_target(tmp_path, monkeypatch, capsys):
    """Stage 1c runs, then the fast pass at FAST_LOW_D_TRIALS under its usual wall cap, and no python seed."""
    calls, fast_calls = [], []
    doc = _doc(WIDE, size=WIDE)
    rc, battery, gate, verdict = _gate(
        tmp_path, monkeypatch, doc, _by_seed({}, calls), accel=True, fast_calls=fast_calls
    )
    out = capsys.readouterr().out
    assert rc == 0 and battery == ["RIS-fast"] and gate["deep"] and not gate["ris_replaced"]
    assert [c[3] for c in calls] == [7 + 17, 7 + 17], "stage 1c searched both sides first"
    assert fast_calls == [(7 + 7, gc.FAST_LOW_D_TRIALS, gc.fast_seconds_for(doc["n"]))]
    assert gate["fast_alone"] and gate["fast_trials"] == gate["fast_target"] == gc.FAST_LOW_D_TRIALS
    assert gc.FAST_LOW_D_TRIALS < _deep_target(doc["n"])
    assert f"deep, fast x {gc.FAST_LOW_D_TRIALS} (no python RIS seed)" in out
    assert verdict["passed"]


def test_main_fast_pass_at_the_low_d_target_still_refutes(tmp_path, monkeypatch, capsys):
    """The smaller target changes how long the pass searches, not what a find of it does.

    The toric fixture claims 10 on 128 qubits with a weight-8 logical under
    it, so the qubit bound is lowered to put it where the low-d target applies.
    """
    monkeypatch.setattr(gc, "SISYPHUS_ALONE_MIN_N", N)
    x = _toric()[2]["X"]
    rc, battery, gate, verdict = _gate(tmp_path, monkeypatch, _doc(10), _by_seed({}, []), accel=True, fast_hit=(L, x))
    out = capsys.readouterr().out
    assert rc == 1 and battery == ["RIS-fast"] and gate["deep"]
    assert f"REFUTED  codes/{N}-2-10.json [RIS-fast]: weight-{L} logical < claimed distance 10" in out
    assert gate["fast_target"] == gc.FAST_LOW_D_TRIALS
    assert gate["refuted"] and not verdict["passed"]
