"""Tests for research/kit/pauli_ris.py: soundness against certified distances, and its trust boundary."""

import glob
import json
import os
import sys
import types

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (os.path.join(HERE, "kit"), os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import heuristic_distance as hd  # noqa: E402
import pauli_ris as pr  # noqa: E402


def load(slug):
    with open(os.path.join(ROOT, "codes", f"{slug}.json")) as f:
        return json.load(f)


def certified(slug):
    with open(os.path.join(ROOT, "certs", f"{slug}.json")) as f:
        c = json.load(f)
    assert c["d_exact"]
    return c["d"]


def test_pack_unpack_and_popcount():
    rng = np.random.default_rng(0)
    M = rng.integers(0, 2, size=(5, 130))
    P = pr.pack_bits(M)
    assert P.shape == (5, 3)
    for i in range(5):
        assert (pr.unpack_bits(P[i], 130) == M[i]).all()
    words = rng.integers(0, 2**63, size=200, dtype=np.uint64) * np.uint64(2) + np.uint64(1)
    assert (pr.popcount(np, words) == np.array([bin(int(w)).count("1") for w in words])).all()


def test_syndrome_columns_mark_exactly_the_nontrivial_rows():
    A, B = pr.symplectic_matrices(load("5-1-3"))
    prob = pr.PauliProblem(A, B)
    for i in range(prob.m):
        v = prob.vector(prob.rows[i])
        assert bool((prob.rows[i, 2 * prob.nw :] != 0).any()) == hd.valid_pauli_logical(v, A, B)


@pytest.mark.parametrize("slug", ["5-1-3", "5-1-3-b", "8-3-3", "10-2-4", "11-5-3", "12-1-4-e", "40-3-10", "42-4-10"])
def test_reaches_the_certified_distance_of_non_css_codes(slug):
    d = certified(slug)
    A, B = pr.symplectic_matrices(load(slug))
    r = pr.search(A, B, 256, seed=3, backend="numpy")
    assert r["weight"] == d and r["discarded"] == 0
    v = np.zeros(2 * A.shape[1], dtype=np.int8)
    v[r["witness"]["X"]] = 1
    v[[A.shape[1] + q for q in r["witness"]["Z"]]] = 1
    assert hd.valid_pauli_logical(v, A, B)


@pytest.mark.fullboard
def test_never_below_a_certified_distance():
    """Over every certified stabilizer entry up to n = 60, no reported weight is below the certificate."""
    checked = 0
    for path in sorted(glob.glob(os.path.join(ROOT, "certs", "*.json"))):
        slug = os.path.basename(path)[:-5]
        code = os.path.join(ROOT, "codes", f"{slug}.json")
        with open(path) as f:
            c = json.load(f)
        if not c.get("d_exact") or not os.path.exists(code):
            continue
        doc = load(slug)
        if doc.get("code_type") != "stabilizer" or doc["n"] > 60:
            continue
        A, B = pr.symplectic_matrices(doc)
        r = pr.search(A, B, 32, seed=5, backend="numpy")
        assert r["weight"] is None or r["weight"] >= c["d"], slug
        assert r["discarded"] == 0, slug
        checked += 1
    assert checked >= 50


@pytest.mark.parametrize("slug", ["7-1-3", "16-2-4"])
def test_css_entries_search_both_sides_by_pauli_weight(slug):
    A, B = pr.symplectic_matrices(load(slug))
    r = pr.search(A, B, 128, seed=1, backend="numpy")
    assert r["weight"] == certified(slug)


def test_sketch_and_bit_ordering_modes_are_sound():
    A, B = pr.symplectic_matrices(load("40-3-10"))
    prob = pr.PauliProblem(A, B)
    rng = np.random.RandomState(2)
    for kw in ({"k_sub": 16}, {"ordering": "bit"}, {"pair_top": 0}):
        w, row = pr.run_batch(np, prob, np.asarray(prob.rows), 64, rng, **kw)
        assert w is not None and w >= 10
        v = prob.vector(row)
        assert hd.valid_pauli_logical(v, A, B) and int(hd.pauli_weight_rows(v[None, :], prob.n)[0]) == w


def test_a_proposal_that_fails_the_cpu_check_is_discarded(monkeypatch):
    A, B = pr.symplectic_matrices(load("5-1-3"))
    prob = pr.PauliProblem(A, B)
    stabilizer = np.concatenate([A[0], B[0]])  # weight 4, in the normalizer, but trivial
    row = np.concatenate([pr.pack_bits(stabilizer[None, :5])[0], pr.pack_bits(stabilizer[None, 5:])[0], [1]])
    monkeypatch.setattr(pr, "run_batch", lambda *a, **k: (int(hd.pauli_weight_rows(stabilizer[None, :], 5)[0]), row))
    r = pr.search(A, B, 8, backend="numpy", batch=8)
    assert r["weight"] is None and r["discarded"] == 1
    assert prob.m == 6


def test_cli_exits_2_on_an_inflated_claim(tmp_path):
    doc = load("10-2-4")
    doc["distance"]["P"]["value"] = 6
    doc["distance"]["d"] = 6
    path = tmp_path / "10-2-6.json"
    path.write_text(json.dumps(doc))
    out = tmp_path / "out.json"
    assert pr.main([str(path), "--trials", "128", "--backend", "numpy", "--json-out", str(out)]) == 2
    r = json.loads(out.read_text())[str(path)]
    assert r["verdict"] == "refuted" and r["weight"] == 4 and r["claimed"] == 6


class CUDARuntimeError(RuntimeError):
    """Stands in for cupy_backends' error of the same name, which a missing driver raises."""


def fake_cupy(monkeypatch, device_count):
    """Install a CuPy that imports but whose first device query runs ``device_count``."""
    cp = types.ModuleType("cupy")
    cp.cuda = types.SimpleNamespace(runtime=types.SimpleNamespace(getDeviceCount=device_count))
    monkeypatch.setitem(sys.modules, "cupy", cp)


def no_driver():
    raise CUDARuntimeError("cudaErrorInsufficientDriver: CUDA driver version is insufficient")


@pytest.mark.parametrize(
    ("device_count", "said"), [(no_driver, "cudaErrorInsufficientDriver"), (lambda: 0, "sees no CUDA device")]
)
def test_unusable_gpu_falls_back_on_auto_and_fails_on_cupy(monkeypatch, device_count, said):
    fake_cupy(monkeypatch, device_count)
    A, B = pr.symplectic_matrices(load("5-1-3"))
    with pytest.warns(RuntimeWarning, match=said):
        r = pr.search(A, B, 64, backend="auto")
    assert r["weight"] == 3 and r["backend"].startswith("numpy")
    with pytest.raises(RuntimeError, match=said):
        pr.search(A, B, 64, backend="cupy")


def test_without_cupy_auto_is_silent(monkeypatch, recwarn):
    monkeypatch.setitem(sys.modules, "cupy", None)
    assert pr.get_backend("auto")[0] is np and not recwarn.list
    with pytest.raises(ImportError):
        pr.get_backend("cupy")


def codes(*slugs):
    return [os.path.join(ROOT, "codes", f"{s}.json") for s in slugs]


def test_a_crash_keeps_finished_entries_and_the_running_ones_witness(tmp_path, monkeypatch):
    """Entry 1 finishes; entry 2 finds a logical and dies. Both are saved, and a rerun does not overwrite them."""
    out, (first, second) = tmp_path / "out.json", codes("5-1-3", "10-2-4")
    real, calls = pr.run_batch, []

    def dies_later(*a, **k):
        calls.append(1)
        if len(calls) == 4:  # two batches per entry: the crash is in the second batch of entry 2
            raise MemoryError("device lost")
        return real(*a, **k)

    monkeypatch.setattr(pr, "run_batch", dies_later)
    argv = ["--trials", "128", "--batch", "64", "--backend", "numpy", "--json-out", str(out)]
    with pytest.raises(MemoryError):
        pr.main([first, second, *argv])
    assert not out.exists()  # a caller that skips entries with a result file must not skip this one
    partial = tmp_path / "out.json.partial"
    saved = json.loads(partial.read_text())
    assert list(saved) == [first, second]
    assert saved[first]["trials"] == 128 and saved[first]["verdict"] == "holds" and "complete" not in saved[first]
    row = saved[second]
    assert row["complete"] is False
    A, B = pr.symplectic_matrices(load("10-2-4"))
    v = np.zeros(20, dtype=np.int8)
    v[row["witness"]["X"]] = 1
    v[[10 + q for q in row["witness"]["Z"]]] = 1
    assert row["trials"] == 64 and hd.valid_pauli_logical(v, A, B)
    assert int(hd.pauli_weight_rows(v[None, :], 10)[0]) == row["weight"]

    before = partial.read_text()
    monkeypatch.setattr(pr, "run_batch", real)
    assert pr.main([first, second, *argv]) == 0
    assert list(json.loads(out.read_text())) == [first, second]
    assert partial.read_text() == before
    assert sorted(f.name for f in tmp_path.iterdir()) == ["out.json", "out.json.partial"]


def test_an_interrupted_write_leaves_the_previous_results(tmp_path, monkeypatch):
    out = tmp_path / "out.json"
    pr.write_results(str(out), {"a": 1})
    monkeypatch.setattr(pr.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        pr.write_results(str(out), {"a": 1, "b": 2})
    assert json.loads(out.read_text()) == {"a": 1}


def test_final_output_keeps_its_format(tmp_path):
    out = tmp_path / "out.json"
    paths = codes("5-1-3", "7-1-3")
    assert pr.main([*paths, "--trials", "64", "--backend", "numpy", "--json-out", str(out)]) == 0
    text = out.read_text()
    data = json.loads(text)
    assert text == json.dumps(data, indent=1) and list(data) == paths
    assert (
        list(data[paths[0]])
        == (
            "weight witness trials seconds backend batch k_sub pair_top seed n k normalizer_rows discarded "
            "code claimed tool verdict"
        ).split()
    )
    assert [f.name for f in tmp_path.iterdir()] == ["out.json"]


def test_cupy_backend_agrees_on_soundness_when_present():
    cp = pytest.importorskip("cupy")
    if cp.cuda.runtime.getDeviceCount() == 0:
        pytest.skip("no CUDA device")
    for slug in ("5-1-3", "40-3-10"):
        A, B = pr.symplectic_matrices(load(slug))
        r = pr.search(A, B, 512, seed=1, backend="cupy")
        assert r["weight"] == certified(slug) and r["discarded"] == 0 and r["backend"].startswith("cupy")
