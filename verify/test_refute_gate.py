"""Regression tests for the refutation gate.

GATE  An over-claimed distance (genuine but artificially heavy witnesses, so the
      cheap structural checks all pass) must be REJECTED by verify(refute=True),
      and -- to show why refutation is the thing that catches it -- ACCEPTED by
      verify(refute=False). refute=True is run by the per-PR gate (gate_changed)
      and the weekly whole-board job (refute_board).

F2    If the refuter cannot run, verify(refute=True) must FAIL CLOSED (ok False),
      never silently pass.

SEED  The refutation seed is random by default (so an over-claim can't reliably
      evade one fixed search); the seed is reported for reproducibility, and an
      explicit seed makes a run deterministic. Tests pass seed=0 to stay stable.

Run: uv run python verify/test_refute_gate.py  (or pytest)
"""

import copy
import json
import os
import sys

import gf2
import heuristic_distance
import numpy as np
import pytest
import qldpc_verify

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_fail = []


def check(name, cond):
    print(f"  {'ok  ' if cond else 'FAIL'}  {name}")
    if not cond:
        _fail.append(name)


def _matrix(supports, n):
    H = np.zeros((len(supports), n), dtype=np.int8)
    for r, sup in enumerate(supports):
        for q in sup:
            H[r, q] = 1
    return H


def _heavy_logical(own_H, opp_H, n, target, seed):
    """A genuine nontrivial logical (in ker(opp_H), not in rowspace(own_H)) made
    heavy by XOR-ing in stabilizer rows -- same logical class, inflated weight.
    """
    rng = np.random.default_rng(seed)
    v = next(row.copy() % 2 for row in gf2.kernel_basis(opp_H) if not gf2.in_rowspace(row, own_H))
    stab = own_H % 2
    for _ in range(3000):
        if int(v.sum()) >= target:
            break
        v = (v + stab[rng.integers(len(stab))]) % 2
    return v, int(v.sum())


def _inflated_doc():
    """Real [[16,2,4]] checks, distance inflated with heavy genuine witnesses."""
    doc = json.load(open(os.path.join(ROOT, "codes", "16-2-4.json")))
    n = doc["n"]
    HX = _matrix(doc["checks"]["X"], n)
    HZ = _matrix(doc["checks"]["Z"], n)
    vx, wx = _heavy_logical(HX, HZ, n, target=8, seed=1)
    vz, wz = _heavy_logical(HZ, HX, n, target=8, seed=2)
    sup = lambda v: sorted(int(j) for j in np.nonzero(v)[0])
    over = copy.deepcopy(doc)
    over["distance"] = {
        "d": min(wx, wz),
        "X": {"value": wx, "confidence": "upper_bound", "witness": sup(vx)},
        "Z": {"value": wz, "confidence": "upper_bound", "witness": sup(vz)},
    }
    return over, doc["distance"]["d"]


def main():
    print("GATE: over-claim is rejected by refute=True, accepted by refute=False")
    over, true_d = _inflated_doc()
    claim = over["distance"]["d"]
    check(f"witness weights are genuine (claim {claim} > true {true_d})", claim > true_d)

    r_off = qldpc_verify.verify(over, refute=False)
    check("refute=False ACCEPTS the over-claim (the gap F1 closes)", r_off["ok"])

    # explicit seed -> deterministic test (the gate is random by default)
    r_on = qldpc_verify.verify(over, refute=True, seed=0)
    nd = next((c for c in r_on["checks"] if c["check"] == "distance_not_refuted"), None)
    check("refute=True REJECTS the over-claim", not r_on["ok"])
    check("distance_not_refuted is the failing check", nd is not None and not nd["ok"])
    check("the seed is reported (reproducible)", nd is not None and "seed 0" in nd["detail"])

    print("\nF2: a refuter error fails CLOSED")
    good = json.load(open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")))
    orig = heuristic_distance.refute_check
    try:

        def boom(*a, **k):
            raise RuntimeError("simulated refuter failure")

        heuristic_distance.refute_check = boom
        r = qldpc_verify.verify(good, refute=True, seed=0)
    finally:
        heuristic_distance.refute_check = orig
    nd = next((c for c in r["checks"] if c["check"] == "distance_not_refuted"), None)
    check("refuter error makes verify FAIL (not pass)", not r["ok"])
    check(
        "distance_not_refuted failed closed with a clear message",
        nd is not None and not nd["ok"] and "failing closed" in nd["detail"],
    )
    # sanity: the same code passes cleanly when the refuter works
    check("valid code still passes with a working refuter", qldpc_verify.verify(good, refute=True, seed=0)["ok"])

    print("\nrandom-by-default: two no-seed runs draw different seeds")
    d1 = next(c for c in qldpc_verify.verify(good, refute=True)["checks"] if c["check"] == "distance_not_refuted")[
        "detail"
    ]
    d2 = next(c for c in qldpc_verify.verify(good, refute=True)["checks"] if c["check"] == "distance_not_refuted")[
        "detail"
    ]
    check("no-seed runs are non-deterministic (different seeds reported)", d1 != d2)

    print("\nCELL: deep-tier record detection is cell-aware, not global")
    # A 2D-local cell record that a nonlocal code dominates GLOBALLY must still
    # count as a record (and so face the deep refutation tier). Regression for
    # the locality-blind global frontier the gate used before.
    import tempfile

    import gate_changed

    with tempfile.TemporaryDirectory() as td:
        cd = os.path.join(td, "codes")
        os.makedirs(cd)
        docs = {
            # local-2d-single record: nothing in its cell dominates it
            "local-rec": {
                "n": 4,
                "k": 2,
                "distance": {"d": 2},
                "checks": {"X": [[0, 1]], "Z": [[2, 3]]},
                "locality": {"coordinates": [[0, 0], [1, 0], [0, 1], [1, 1]], "layers": 1},
            },
            # nonlocal code that dominates local-rec on every (n,k,d,w) axis
            "global-dom": {"n": 2, "k": 9, "distance": {"d": 9}, "checks": {"X": [[0, 1]], "Z": [[0, 1]]}},
            # local code dominated INSIDE its own cell by local-rec
            "local-dominated": {
                "n": 6,
                "k": 1,
                "distance": {"d": 1},
                "checks": {"X": [[0, 1]], "Z": [[4, 5]]},
                "locality": {"coordinates": [[0, 0], [1, 0], [2, 0], [0, 1], [1, 1], [2, 1]], "layers": 1},
            },
        }
        for slug, doc in docs.items():
            json.dump(doc, open(os.path.join(cd, f"{slug}.json"), "w"))
        rec = gate_changed.board_record_slugs(td)
        check("locally-undominated code is a record despite global domination", "local-rec" in rec)
        check("globally-undominated code is still a record", "global-dom" in rec)
        check("code dominated within its own cell is not a record", "local-dominated" not in rec)

    print(f"\n{'ALL PASS' if not _fail else 'FAILURES: ' + ', '.join(_fail)}")
    return 1 if _fail else 0


def _synthetic_gb_matrices(L=21, a=(0, 3, 6, 12), b=(0, 7)):
    """A circulant GB code from its symbols: H_X = [circ(a)|circ(b)],
    H_Z = [circ(b)^T|circ(a)^T]. Its lightest single-block logical is weight 3.
    """

    def circ(sym):
        M = np.zeros((L, L), dtype=np.int8)
        for i in range(L):
            for e in sym:
                M[i, (e + i) % L] = 1
        return M

    A, B = circ(a), circ(b)
    return np.hstack([A, B]).astype(np.int8), np.hstack([B.T, A.T]).astype(np.int8)


def _synthetic_gb_doc(claim):
    """A submittable circulant GB doc with genuine witnesses and a chosen claim.

    Synthetic ON PURPOSE. These tests previously asserted against live board
    entries that were over-stated at the time. Getting those entries corrected
    is precisely what this mechanism is for, so the fixtures were guaranteed to
    stop being over-stated -- and when the corrections merged they broke every
    open submission PR. A fixture for this mechanism must not be board data the
    mechanism is designed to change.

    `claim` drives which path the gate takes: above weight 3 the structural
    pass refutes it, at or below 1 nothing can, whatever else moves on the board.
    """
    HX, HZ = _synthetic_gb_matrices()
    n = HX.shape[1]
    sup = lambda M: [sorted(int(j) for j in np.nonzero(r)[0]) for r in M]
    vx, wx = _heavy_logical(HX, HZ, n, target=max(claim, 4), seed=1)
    vz, wz = _heavy_logical(HZ, HX, n, target=max(claim, 4), seed=2)
    one = lambda v: sorted(int(j) for j in np.nonzero(v)[0])
    return {
        "schema_version": "0.2",
        "name": f"[[{n},8,{claim}]] synthetic circulant GB test fixture",
        "code_type": "CSS",
        "n": n,
        "k": 8,
        "checks": {"X": sup(HX), "Z": sup(HZ)},
        "distance": {
            "d": claim,
            "X": {"value": claim, "confidence": "upper_bound", "witness": one(vx)},
            "Z": {"value": claim, "confidence": "upper_bound", "witness": one(vz)},
        },
        "provenance": {"authors": ["@test"], "construction": "test fixture", "date": "2026-01-01"},
        "family": "generalized-bicycle",
    }


def test_structural_gb_pass():
    """The circulant-GB mechanism as the gate calls it (issue #942).

    Skipped when the optional accelerator is not built: without it the gate
    behaves exactly as it did before this mechanism existed, which is the whole
    safety argument -- the pass is strictly additive and never a prerequisite.
    """
    try:
        import gf2_fast  # noqa: F401
    except ImportError:
        import pytest

        pytest.skip(
            "gf2_fast not built (run `make fast`); the structural pass "
            "is strictly additive, so the gate is unchanged without it."
        )
    import gate_changed as G

    # A code that is not a circulant GB must be reported as NOT SEARCHED
    # (trials 0), so the caller leaves it out of the mechanism list entirely
    # rather than recording a meaningless null result against it.
    doc = json.load(open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")))
    ref, found, wit, tr = G._structural_refute(doc, seed=11, trials=G.STRUCT_TRIALS_STD)
    check("non-circulant code is not searched", (ref, found, wit, tr) == (False, None, None, 0))

    # An over-claimed circulant GB entry is refuted, with a witness the pinned
    # python stack validated (_structural_refute returns None otherwise).
    over = _synthetic_gb_doc(claim=8)
    ref, found, wit, tr = G._structural_refute(over, seed=11, trials=G.STRUCT_TRIALS_STD)
    check("over-claimed circulant GB code is refuted", bool(ref and found is not None and found < 8 and wit))
    if wit:
        n = over["n"]
        v = np.zeros(n, dtype=np.int8)
        v[list(wit)] = 1
        HX, HZ = _synthetic_gb_matrices()
        in_ker = (not ((HX @ v) % 2).any()) or (not ((HZ @ v) % 2).any())
        check("the returned witness is a real kernel vector", in_ker)

    # And a claim nothing can beat is left alone.
    honest = _synthetic_gb_doc(claim=1)
    ref, found, wit, tr = G._structural_refute(honest, seed=11, trials=G.STRUCT_TRIALS_STD)
    check("un-beatable claim is not refuted", not ref and tr > 0)

    print(f"\n{'ALL PASS' if not _fail else 'FAILURES: ' + ', '.join(_fail)}")
    assert not _fail, _fail


# board_memo (conftest.py): each gate below is a new process that needs the
# whole board beside its probe, and the probe itself changes the board.
@pytest.mark.usefixtures("board_memo")
def test_structural_stage_ordering():
    """Stage 1 (circulant-GB) runs first and short-circuits ONLY on a hit.

    Three paths, and the middle one matters most:
      * circulant and over-claimed -> stage 1 refutes and the general battery
        is skipped, because a validated refutation cannot be undone by more
        searching (and the battery is where the wall-clock goes);
      * circulant and not beatable -> stage 1 clears it and the FULL battery
        still runs, because a structural miss proves nothing: that search only
        sees single-block logicals, and most real witnesses are mixed-support;
      * not circulant -> stage 1 is a no-op and the battery runs as before.
    """
    try:
        import gf2_fast  # noqa: F401
    except ImportError:
        import pytest

        pytest.skip("gf2_fast not built (run `make fast`); without it stage 1 never runs and the gate is unchanged.")
    import shutil
    import subprocess
    import tempfile

    def gate_receipt(doc=None, src=None):
        """Run the gate on a temp code file and return its receipt gate block."""
        dst = os.path.join(ROOT, "codes", "zz-stage-probe.json")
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
                )
                rp = os.path.join(rd, "zz-stage-probe.json")
                if not os.path.exists(rp):
                    return None
                return json.load(open(rp))["trusted_validation"]["distance_gate"]
        finally:
            if os.path.exists(dst):
                os.remove(dst)

    g = gate_receipt(doc=_synthetic_gb_doc(claim=8))
    if g is not None:
        check("over-claimed circulant refutes at stage 1", bool(g["refuted"]))
        check("stage 1 hit short-circuits the battery", g.get("short_circuited_by") == "circulant-GB")
        check("only the structural mechanism ran", list(g["methods"]) == ["circulant-GB"])
        check("no general trials were spent", g["trials"] == 0 and not g["seeds"])

    g = gate_receipt(doc=_synthetic_gb_doc(claim=1))
    if g is not None:
        check("un-beatable circulant is not refuted", not g["refuted"])
        check("stage 1 runs on it", "circulant-GB" in g["methods"])
        check("a stage 1 MISS still pays the full battery", any(m.startswith("RIS") for m in g["methods"]))
        check("no short circuit on a miss", g.get("short_circuited_by") is None)
        # python seeds, or the fast pass alone on a CSS code with the accelerator
        check("general trials were spent", g["trials"] > 0 or g["fast_trials"] > 0)

    g = gate_receipt(src=os.path.join("verify", "fixtures", "72-6-6.json"))
    if g is not None:
        check("non-circulant code never reaches the structural search", "circulant-GB" not in g["methods"])
        check("non-circulant code runs the battery immediately", any(m.startswith("RIS") for m in g["methods"]))
        check("structural trials are zero for it", g["structural_trials"] == 0)

    print(f"\n{'ALL PASS' if not _fail else 'FAILURES: ' + ', '.join(_fail)}")
    assert not _fail, _fail


def test_refute_gate():
    assert main() == 0


def test_main():
    """Pytest entry point; the suite body lives in main()."""
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())


def test_fast_pass_wall_clock_cap(monkeypatch):
    """The fast pass stops at its trial target or wall-clock cap, whichever first.

    It reports the trials it actually completed, its slice schedule depends on
    the target alone (so a trimmed run is a prefix of the full one under the
    same seed, on any machine), and a bogus lighter proposal can never hide a
    genuine one. Uses a fake accelerator so the test needs neither gf2_fast
    nor real wall-clock.
    """
    import time as _time

    import gate_changed as gc

    doc = json.load(open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")))
    n = doc["n"]
    HX = gc.H._matrix(doc["checks"]["X"], n)
    HZ = gc.H._matrix(doc["checks"]["Z"], n)

    class FakeGF:
        def __init__(self, sleep=0.0, hits=None):
            self.calls, self.sleep, self.hits = [], sleep, hits or {}

        def distance_rand_witness(self, HX, HZ, trials, seed, pair_depth, threads):
            self.calls.append((trials, seed))
            if self.sleep:
                _time.sleep(self.sleep)
            return self.hits.get(len(self.calls), (n + 1, None, ()))

    # Schedule: a function of the target only, summing to it exactly.
    assert gc.fast_slices(45_000) == [10_000, 20_000, 15_000]
    assert sum(gc.fast_slices(8_000_000)) == 8_000_000
    assert max(gc.fast_slices(8_000_000)) == gc.FAST_SLICE_MAX

    # Ample time: the full target is searched, in slices that sum exactly to it.
    fake = FakeGF()
    monkeypatch.setattr(gc, "GF", fake)
    ref, w, wit, done = gc._fast_refute(doc, 7, 45_000, max_seconds=None)
    assert (ref, w, wit) == (False, None, None)
    assert done == 45_000 and [t for t, _ in fake.calls] == [10_000, 20_000, 15_000]
    assert len({sd for _, sd in fake.calls}) == len(fake.calls), "slice seeds must differ"

    # Tight cap: stops early with the count it actually ran, and the slices it
    # ran are a PREFIX of the untrimmed schedule -- same sizes, same seeds --
    # even though this run is slower per trial (the fake sleeps).
    slow = FakeGF(sleep=0.02)
    monkeypatch.setattr(gc, "GF", slow)
    ref, w, wit, done = gc._fast_refute(doc, 7, 10_000_000, max_seconds=0.05)
    assert not ref and 0 < done < 10_000_000 == sum(gc.fast_slices(10_000_000))
    assert done == sum(t for t, _ in slow.calls) and 1 <= len(slow.calls) <= 5
    full = FakeGF()
    monkeypatch.setattr(gc, "GF", full)
    gc._fast_refute(doc, 7, sum(t for t, _ in slow.calls) + 10_000, max_seconds=None)
    assert full.calls[: len(slow.calls)] == slow.calls

    # A genuine lighter logical proposed in a LATER slice is validated and
    # counted, with the completed trials still reported truthfully.
    L = gf2.logical_basis(HX, HZ)  # Z-type logicals (in ker H_X)
    sup = [int(q) for q in np.flatnonzero(L[0])]
    claim = copy.deepcopy(doc)
    claim["distance"]["d"] = len(sup) + 1
    fake = FakeGF(hits={3: (len(sup), "Z", sup)})
    monkeypatch.setattr(gc, "GF", fake)
    ref, w, wit, done = gc._fast_refute(claim, 7, 45_000, max_seconds=None)
    assert ref and w == len(sup) and wit == sorted(sup) and done == 45_000

    # A proposed support that is NOT a logical is rejected, never trusted.
    bogus = sorted(sup)[:-1]
    fake = FakeGF(hits={1: (len(bogus), "Z", bogus)})
    monkeypatch.setattr(gc, "GF", fake)
    ref, w, wit, done = gc._fast_refute(claim, 7, 30_000, max_seconds=None)
    assert (ref, w, wit, done) == (False, None, None, 30_000)

    # A genuine weight-w find in slice 2 followed by a BOGUS lighter proposal
    # in slice 3: the bogus one must not become "best" and mask the real one.
    fake = FakeGF(hits={2: (len(sup), "Z", sup), 3: (len(bogus), "Z", bogus)})
    monkeypatch.setattr(gc, "GF", fake)
    ref, w, wit, done = gc._fast_refute(claim, 7, 45_000, max_seconds=None)
    assert ref and w == len(sup) and wit == sorted(sup)

    # A valid but non-improving proposal is reported as the found weight.
    heavy = copy.deepcopy(doc)
    heavy["distance"]["d"] = len(sup)  # claim equals the find: not lighter
    fake = FakeGF(hits={1: (len(sup), "Z", sup)})
    monkeypatch.setattr(gc, "GF", fake)
    assert gc._fast_refute(heavy, 7, 10_000, max_seconds=None) == (False, len(sup), None, 10_000)


def _fold_fixture_doc(claim):
    """A cyclic GB code on Z_175 (two 7- and 11-term symbols) whose lightest
    logicals have weight 40 and are constant on the orbits of the order-5
    shift -- the shape the general battery passed and the orbit-fold pass
    exists for. Inline symbols, not a board file (see _synthetic_gb_doc).
    """
    L = 175
    a, b = (6, 38, 42, 60, 65, 89, 120), (3, 11, 15, 29, 46, 60, 64, 79, 82, 90, 91)

    def circ(sym):
        M = np.zeros((L, L), dtype=np.int8)
        for i in range(L):
            for e in sym:
                M[i, (e + i) % L] = 1
        return M

    A, B = circ(a), circ(b)
    HX = np.hstack([A, B]).astype(np.int8)
    HZ = np.hstack([B.T, A.T]).astype(np.int8)
    n = 2 * L

    def sup(M):
        return [sorted(int(j) for j in np.nonzero(r)[0]) for r in M]

    def one(v):
        return sorted(int(j) for j in np.nonzero(v)[0])

    vx, _ = _heavy_logical(HX, HZ, n, target=claim, seed=1)
    vz, _ = _heavy_logical(HZ, HX, n, target=claim, seed=2)
    return {
        "schema_version": "0.2",
        "name": f"[[{n},20,{claim}]] synthetic cyclic GB fold fixture",
        "code_type": "CSS",
        "n": n,
        "k": 20,
        "checks": {"X": sup(HX), "Z": sup(HZ)},
        "distance": {
            "d": claim,
            "X": {"value": claim, "confidence": "upper_bound", "witness": one(vx)},
            "Z": {"value": claim, "confidence": "upper_bound", "witness": one(vz)},
        },
        "provenance": {"authors": ["@test"], "construction": "test fixture", "date": "2026-01-01"},
        "family": "generalized-bicycle",
    }


@pytest.mark.usefixtures("board_memo")
def test_orbit_fold_stage_ordering():
    """Stage 1b (orbit-fold) runs on every symmetric code, before the general
    battery, and short-circuits ONLY on a validated hit (audit of 2026-10-08).

      * symmetric and over-claimed by a symmetric logical -> refuted at stage
        1b (or at stage 1 when the accelerator is built and the single-block
        search gets there first); either way the battery is skipped;
      * symmetric and un-beatable -> the fold runs, clears it, and the FULL
        battery still runs, because a fold miss proves nothing;
      * no detectable symmetry -> the fold is a no-op, left out of the method
        list, and the battery runs as before.
    """
    import shutil
    import subprocess
    import tempfile

    def gate_receipt(doc=None, src=None):
        dst = os.path.join(ROOT, "codes", "zz-fold-probe.json")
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
                rp = os.path.join(rd, "zz-fold-probe.json")
                if not os.path.exists(rp):
                    return None
                return json.load(open(rp))["trusted_validation"]["distance_gate"]
        finally:
            if os.path.exists(dst):
                os.remove(dst)

    g = gate_receipt(doc=_fold_fixture_doc(claim=44))
    check("fold fixture produced a receipt", g is not None)
    if g is not None:
        check("over-claimed symmetric code is refuted", bool(g["refuted"]))
        check("refuted before the general battery", g.get("short_circuited_by") in ("orbit-fold", "circulant-GB"))
        if g.get("short_circuited_by") == "orbit-fold":
            check("orbit-fold is the mechanism that hit", "orbit-fold" in g["methods"])
            check("partitions were searched", g["fold_partitions"] > 0)
        check("no general trials were spent", g["trials"] == 0 and not g["seeds"])
        check("no RIS seed ran", not any(m.startswith("RIS") for m in g["methods"]))

    g = gate_receipt(doc=_synthetic_gb_doc(claim=1))
    if g is not None:
        check("un-beatable symmetric code is not refuted", not g["refuted"])
        check("the fold ran on it", "orbit-fold" in g["methods"] and g["fold_partitions"] > 0)
        check("a fold MISS still pays the full battery", any(m.startswith("RIS") for m in g["methods"]))
        check("no short circuit on a miss", g.get("short_circuited_by") is None)

    g = gate_receipt(src=os.path.join("verify", "fixtures", "72-6-6.json"))
    if g is not None:
        check("code without symmetry skips the fold", "orbit-fold" not in g["methods"])
        check("fold partitions are zero for it", g["fold_partitions"] == 0)
        check("its battery runs immediately", any(m.startswith("RIS") for m in g["methods"]))

    print(f"\n{'ALL PASS' if not _fail else 'FAILURES: ' + ', '.join(_fail)}")
    assert not _fail, _fail


def _deleted_qubit_fixture_doc(claim, q=5):
    """The synthetic circulant GB code of _synthetic_gb_matrices with qubit q
    deleted and every check through it dropped. Each dropped check, cut down
    to the remaining qubits, is a logical of weight 5 (check weight 6, minus
    the deleted qubit). Inline symbols, not a board file (see
    _synthetic_gb_doc)."""
    HX, HZ = _synthetic_gb_matrices()
    keep = [c for c in range(HX.shape[1]) if c != q]
    HX, HZ = HX[HX[:, q] == 0][:, keep], HZ[HZ[:, q] == 0][:, keep]
    n = HX.shape[1]
    k = n - gf2.rank(HX) - gf2.rank(HZ)
    sup = lambda M: [sorted(int(j) for j in np.nonzero(r)[0]) for r in M]
    one = lambda v: sorted(int(j) for j in np.nonzero(v)[0])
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
    """Stage 0 (stabilizer words) runs first, needs no accelerator, and
    short-circuits ONLY on a validated hit.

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
    """The gate's new-entry rules (issue #7959): no family, a family outside
    the vocabulary, and a derived construction naming no parent or base each
    fail before the battery; a tagged derived entry naming a board parent is
    not stopped by them (it goes on to the search like any new entry)."""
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
