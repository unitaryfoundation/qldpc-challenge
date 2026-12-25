r"""pauli_ris -- batched random-information-set search by Pauli weight, for any stabilizer code, on GPU or CPU.

``verify/ris_gpu.py`` searches CSS codes only. Its weight is the Hamming weight
of one Pauli type, and its information sets are sets of bit columns. Run on a
general stabilizer code through the symplectic doubling (as
``verify/heuristic_distance.py``'s fast pass does), it minimizes the Hamming
weight of ``(x | z)`` over 2n bits, which counts a Y twice. A logical rich in Y
then loses to a heavier pure-X one, and recover mode keeps only the Hamming
lightest. This module searches by the Pauli weight itself.

The search, per trial:

* The normalizer ``N(S) = ker(B | A)`` of ``S = (A | B)`` is held as packed rows
  ``(x | z | s)``, where ``s`` is the row's logical syndrome: its symplectic
  products with a logical basis of ``N(S)`` modulo ``S``. Row operations keep
  ``s`` exact for free, so a row is a nontrivial logical iff ``s != 0``.
* A random qubit order is drawn, and the rows are reduced on the columns
  ``x_q, z_q`` of each qubit in turn (the two in random order). The pivots
  then fill the first qubits, and every reduced row is a pivot bit plus bits
  on the remaining qubits: the information set is a set of qubits, which is
  what Pauli weight counts.
* Each reduced row is scored by Pauli weight ``popcount(x | z)``. With
  ``pair_top`` > 1 the lightest rows are also XORed pairwise (depth 2, as in
  ``ris_gpu``'s deep kernel).

All trials of a batch run at once as array operations, so the same code runs
on NumPy (CPU) or CuPy (GPU); ``backend="auto"`` takes CuPy when it is
importable and a device is present, and otherwise runs on NumPy, with a warning
if CuPy is installed but its driver or device is not usable. CuPy is not a
dependency of this repository: ``pip install cupy-cuda12x`` (or the build for
the local CUDA) in the environment that runs this.

Trust boundary: the search proposes, the verifier's reference decides. Every
reported operator is re-checked on the CPU with
``verify/heuristic_distance.valid_pauli_logical`` (in the normalizer, outside the
stabilizer group) and its weight recounted, before it is returned. Weights
found are upper bounds on d; nothing here is a proof.

    uv run --frozen python research/kit/pauli_ris.py codes/1000-200-36.json --trials 100000
    uv run --frozen python research/kit/pauli_ris.py codes/5-1-3.json --trials 2000 --json-out w.json

``--json-out`` is written when every entry is done. Until then
``<json-out>.partial`` holds the finished entries and the lightest verified
logical of the running one (marked ``"complete": false``), saved as each is
found, so a run that dies loses no witness. The next run leaves that file alone
and saves to ``<json-out>.partial-2``.

CSS entries are accepted too (``S`` is then ``HX`` with ``B = 0`` and ``HZ``
with ``A = 0``), which gives one search over both sides by Pauli weight.
"""

import argparse
import json
import os
import sys
import time
import warnings

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
_VERIFY = os.path.join(_ROOT, "verify")
if _VERIFY not in sys.path:
    sys.path.insert(0, _VERIFY)

import gf2  # noqa: E402
import heuristic_distance as hd  # noqa: E402

TOOL = "research/kit/pauli_ris.py"
_U = np.uint64


# --- backend ---------------------------------------------------------------------------
def get_backend(name="auto"):
    """Return ``(xp, label)``: the array module and a description of the device.

    ``"cupy"`` raises when CuPy or its device is unusable; ``"auto"`` falls back to NumPy.
    """
    if name in ("auto", "cupy"):
        try:
            import cupy as cp

            n_dev = cp.cuda.runtime.getDeviceCount()
            if n_dev > 0:
                props = cp.cuda.runtime.getDeviceProperties(cp.cuda.runtime.getDevice())
                dev = props["name"]
                dev = dev.decode() if isinstance(dev, bytes) else str(dev)
                return cp, f"cupy {cp.__version__} on {dev}"
            raise RuntimeError("cupy is importable but sees no CUDA device")
        except ModuleNotFoundError as e:
            if name == "cupy":
                raise
            if e.name != "cupy":  # CuPy is there but broken; plain absence is the normal CPU case
                _warn_cpu(e)
        except Exception as e:  # noqa: BLE001 - CUDARuntimeError (no driver) exists only once cupy imports
            if name == "cupy":
                raise
            _warn_cpu(e)
    return np, f"numpy {np.__version__}"


def _warn_cpu(e):
    warnings.warn(
        f"CuPy is installed but the GPU is not usable ({type(e).__name__}: {e}); running on the CPU with NumPy, "
        "which is far slower. Pass backend 'cupy' to fail instead.",
        RuntimeWarning,
        stacklevel=3,
    )


def to_host(xp, a):
    return a.get() if hasattr(a, "get") else np.asarray(a)


# --- packing ---------------------------------------------------------------------------
def pack_bits(M):
    """Bit-pack 0/1 rows LSB-first: column j -> word j // 64, bit j % 64 (the layout of ``verify/ris_gpu.py``)."""
    M = np.asarray(M, dtype=np.uint8) % 2
    m, n = M.shape
    nw = max(1, (n + 63) // 64)
    padded = np.zeros((m, nw * 64), dtype=np.uint8)
    padded[:, :n] = M
    powers = _U(1) << np.arange(64, dtype=_U)
    return (padded.reshape(m, nw, 64).astype(_U) * powers).sum(axis=2, dtype=_U)


def unpack_bits(words, n):
    """Inverse of :func:`pack_bits` for a 1-D word vector."""
    words = np.asarray(words, dtype=_U)
    bits = ((words[:, None] >> np.arange(64, dtype=_U)) & _U(1)).astype(np.int8)
    return bits.reshape(-1)[:n]


def popcount(xp, v):
    """Per-element popcount of a uint64 array (SWAR; the same on NumPy and CuPy)."""
    v = v - ((v >> _U(1)) & _U(0x5555555555555555))
    v = (v & _U(0x3333333333333333)) + ((v >> _U(2)) & _U(0x3333333333333333))
    v = (v + (v >> _U(4))) & _U(0x0F0F0F0F0F0F0F0F)
    return ((v * _U(0x0101010101010101)) >> _U(56)).astype(xp.int32)


# --- the code -----------------------------------------------------------------------------
def symplectic_matrices(doc):
    """Return ``(A, B)``, the X and Z parts of the stabilizer generators, for a stabilizer or CSS entry."""
    n = int(doc["n"])
    if doc.get("code_type") == "stabilizer":
        return hd.stabilizer_matrices(doc)
    HX = hd._matrix(doc["checks"]["X"], n)
    HZ = hd._matrix(doc["checks"]["Z"], n)
    A = np.concatenate([HX, np.zeros_like(HZ)], axis=0)
    B = np.concatenate([np.zeros_like(HX), HZ], axis=0)
    return A.astype(np.int8), B.astype(np.int8)


class PauliProblem:
    """The packed search space of one code: normalizer rows with their logical syndromes."""

    def __init__(self, A, B):
        A = np.asarray(A, dtype=np.int8) % 2
        B = np.asarray(B, dtype=np.int8) % 2
        self.A, self.B = A, B
        n = A.shape[1]
        self.n = n
        S, SL = hd.doubled_matrices(A, B)  # S = (A | B), S Lambda = (B | A)
        K = gf2.kernel_basis(SL)  # N(S) as Pauli vectors (x | z)
        L = gf2.logical_basis(SL, S)  # logical basis of N(S) modulo S
        self.k = L.shape[0] // 2
        if K.shape[0] == 0 or L.shape[0] == 0:
            raise ValueError("the code has no logical qubits")
        LS = np.concatenate([L[:, n:], L[:, :n]], axis=1)  # rows @ LS.T is the symplectic product with L
        syn = (K.astype(np.int64) @ LS.T.astype(np.int64)) % 2
        self.m = K.shape[0]
        self.nw = (n + 63) // 64
        self.sw = (syn.shape[1] + 63) // 64
        self.rows = np.concatenate([pack_bits(K[:, :n]), pack_bits(K[:, n:]), pack_bits(syn)], axis=1)
        self.W = self.rows.shape[1]

    def vector(self, words):
        """Return the 2n Pauli vector (x | z) of one packed row."""
        words = np.asarray(words, dtype=_U)
        x = unpack_bits(words[: self.nw], self.n)
        z = unpack_bits(words[self.nw : 2 * self.nw], self.n)
        return np.concatenate([x, z]).astype(np.int8)


# --- one batch of trials ----------------------------------------------------------------------
def _weights(xp, T, nw):
    """Pauli weight of every packed row: popcount(x | z) summed over the words."""
    return popcount(xp, T[..., :nw] | T[..., nw : 2 * nw]).sum(axis=-1)


def _nontrivial(T, nw):
    return (T[..., 2 * nw :] != 0).any(axis=-1)


def run_batch(xp, prob, rows_dev, batch, rng, *, k_sub=None, pair_top=16, ordering="qubit"):
    """Run ``batch`` trials. Returns ``(best_weight, packed row or None)`` on the host."""
    n, nw, m = prob.n, prob.nw, prob.m
    full = k_sub is None or k_sub >= m
    if full:
        T = xp.broadcast_to(rows_dev, (batch, m, prob.W)).copy()
    else:  # a random k_sub-row sketch per trial, drawn with replacement as ris_gpu's sketch kernel does
        pick = (rng.random_sample((batch, k_sub)) * m).astype(xp.int64)
        T = rows_dev[pick]
    R = T.shape[1]
    ar = xp.arange(batch)
    rix = xp.arange(R)
    if ordering == "qubit":  # qubit order per trial, and which of x_q, z_q is eliminated first
        order = xp.argsort(rng.random_sample((batch, n)), axis=1)
        zfirst = (rng.random_sample((batch, n)) < 0.5).astype(xp.int64)
    else:  # a uniform order of the 2n bit columns, as verify/heuristic_distance.py draws
        bits = xp.argsort(rng.random_sample((batch, 2 * n)), axis=1)
    used = xp.zeros((batch, R), dtype=bool)
    pivots = xp.zeros(batch, dtype=xp.int64)
    target = min(R, m)
    for j in range(2 * n):
        if ordering == "qubit":
            q = order[:, j >> 1]
            half = zfirst[ar, j >> 1] ^ (j & 1)
        else:
            q = bits[:, j] % n
            half = bits[:, j] // n
        word = half * nw + (q >> 6)
        mask = xp.left_shift(xp.ones(batch, dtype=_U), (q & 63).astype(_U))
        col = (T[ar[:, None], rix[None, :], word[:, None]] & mask[:, None]) != 0
        cand = col & ~used
        has = cand.any(axis=1)
        p = xp.argmax(cand, axis=1)
        prow = T[ar, p]
        hit = col & has[:, None]
        hit[ar, p] = False
        T ^= xp.where(hit[:, :, None], prow[:, None, :], _U(0))
        used[ar[has], p[has]] = True
        pivots += has
        if j % 16 == 15 and bool((pivots >= target).all()):
            break
    w = _weights(xp, T, nw)
    nz = w > 0
    nt = _nontrivial(T, nw) & nz
    big = n + 1
    score = xp.where(nt, w, big)
    flat = int(xp.argmin(score))
    best = int(score.reshape(-1)[flat])
    best_row = T.reshape(-1, prob.W)[flat] if best <= n else None
    if pair_top and pair_top > 1 and R >= 2:
        P = min(pair_top, R)
        light = xp.argsort(xp.where(nz, w, big), axis=1)[:, :P]
        sub = T[ar[:, None], light]  # (batch, P, W)
        pairs = sub[:, :, None, :] ^ sub[:, None, :, :]  # (batch, P, P, W)
        pw = _weights(xp, pairs, nw)
        pnt = _nontrivial(pairs, nw) & (pw > 0)
        iu = xp.triu(xp.ones((P, P), dtype=bool), k=1)
        pscore = xp.where(pnt & iu[None], pw, big)
        pflat = int(xp.argmin(pscore))
        pbest = int(pscore.reshape(-1)[pflat])
        if pbest < best:
            best, best_row = pbest, pairs.reshape(-1, prob.W)[pflat]
    if best > n:
        return None, None
    return best, to_host(xp, best_row)


# --- the search -------------------------------------------------------------------------------
def search(
    A,
    B,
    trials,
    *,
    seed=1,
    batch=None,
    k_sub=None,
    pair_top=16,
    backend="auto",
    target=None,
    max_seconds=None,
    log=None,
    on_improve=None,
):
    """Search for the lightest nontrivial logical by Pauli weight.

    Returns a dict: ``weight`` and ``witness`` ({"X": [...], "Z": [...]}) of the
    lightest CPU-verified logical found (None when nothing verified), ``trials``
    run, ``seconds``, ``backend``, and ``discarded``, the count of proposals the
    CPU check refused (any nonzero count is a bug in this module). ``target``
    stops early once a weight below it is verified. ``on_improve`` is called with
    the same dict, as of that moment, each time a lighter logical is verified.
    """
    xp, label = get_backend(backend)
    t0 = time.monotonic()
    prob = PauliProblem(A, B)
    n = prob.n
    if batch is None:
        per_trial = (min(k_sub or prob.m, prob.m)) * prob.W * 8
        budget = (512 << 20) if xp is not np else (64 << 20)
        batch = int(max(1, min(4096, budget // max(per_trial, 1))))
    rows_dev = xp.asarray(prob.rows)
    rng = xp.random.RandomState(seed)
    best, wit, done, discarded = n + 1, None, 0, 0

    def result():
        return {
            "weight": None if wit is None else int(best),
            "witness": None if wit is None else hd.pauli_witness(wit, n),
            "trials": int(done),
            "seconds": round(time.monotonic() - t0, 3),
            "backend": label,
            "batch": int(batch),
            "k_sub": None if k_sub is None or k_sub >= prob.m else int(k_sub),
            "pair_top": int(pair_top or 0),
            "seed": int(seed),
            "n": n,
            "k": prob.k,
            "normalizer_rows": prob.m,
            "discarded": discarded,
        }

    while done < trials:
        b = min(batch, trials - done)
        weight, row = run_batch(xp, prob, rows_dev, b, rng, k_sub=k_sub, pair_top=pair_top)
        done += b
        if weight is not None and weight < best:
            v = prob.vector(row)
            if hd.valid_pauli_logical(v, prob.A, prob.B) and int(hd.pauli_weight_rows(v[None, :], n)[0]) == weight:
                best, wit = weight, v
                if log:
                    log(f"  {done:,} trials: weight {weight}")
                if on_improve:
                    on_improve(result())
            else:
                discarded += 1
                if log:
                    log(f"  {done:,} trials: DISCARDED a proposal of weight {weight} that failed the CPU check")
        if target is not None and best < target:
            break
        if max_seconds and time.monotonic() - t0 > max_seconds:
            break
    return result()


def verdict_of(weight, claim):
    """Read a lightest weight against a claim: refuted below it, holds at it, else inconclusive."""
    if weight is None:
        return "inconclusive"
    if claim is not None and weight < claim:
        return "refuted"
    return "holds" if weight == claim else "inconclusive"


def write_results(path, results):
    """Write the results JSON by rename, so a crash leaves the old file or the new one, never half of one."""
    if os.path.exists(path) and not os.path.isfile(path):  # a pipe or /dev/stdout cannot be renamed over
        with open(path, "w") as f:
            json.dump(results, f, indent=1)
        return
    path = os.path.realpath(path)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(results, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def partial_path(json_out):
    """Return the first free ``<json-out>.partial`` name: one left by a dead run may hold its only logical."""
    path, i = f"{json_out}.partial", 1
    while os.path.exists(path):
        print(f"{path}: left by a run that did not finish; kept", file=sys.stderr, flush=True)
        i += 1
        path = f"{json_out}.partial-{i}"
    return path


def claimed_distance(doc):
    d = doc.get("distance") or {}
    if doc.get("code_type") == "stabilizer":
        side = d.get("P") or {}
        return side.get("value", d.get("d"))
    return d.get("d")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("code_json", nargs="+", help="board entries (stabilizer or CSS)")
    ap.add_argument("--trials", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--batch", type=int, help="trials per batch (default: from the memory budget)")
    ap.add_argument("--k-sub", type=int, help="sketch this many normalizer rows per trial (default: the full basis)")
    ap.add_argument("--pair-top", type=int, default=16, help="XOR the lightest P reduced rows pairwise (0 or 1: off)")
    ap.add_argument("--backend", choices=("auto", "numpy", "cupy"), default="auto")
    ap.add_argument("--target", type=int, help="stop once a weight below this is verified")
    ap.add_argument("--max-seconds", type=float)
    ap.add_argument("--json-out", help="write the results here (one object per entry, keyed by path)")
    args = ap.parse_args(argv)
    results, refuted = {}, False
    # A pipe or device has no place beside it for a partial file.
    saving = args.json_out and (os.path.isfile(args.json_out) or not os.path.exists(args.json_out))
    partial = partial_path(args.json_out) if saving else None
    for path in args.code_json:
        with open(path) as f:
            doc = json.load(f)
        A, B = symplectic_matrices(doc)
        claim = claimed_distance(doc)
        print(f"{path}: n={doc['n']} k={doc['k']} claim d<={claim} ({doc.get('code_type', 'CSS')})", flush=True)

        def record(r, path=path, claim=claim):
            return {**r, "code": path, "claimed": claim, "tool": TOOL, "verdict": verdict_of(r["weight"], claim)}

        def save_partial(r, record=record, path=path):
            write_results(partial, {**results, path: {**record(r), "complete": False}})

        r = search(
            A,
            B,
            args.trials,
            seed=args.seed,
            batch=args.batch,
            k_sub=args.k_sub,
            pair_top=args.pair_top,
            backend=args.backend,
            target=args.target,
            max_seconds=args.max_seconds,
            log=lambda s: print(s, flush=True),
            on_improve=save_partial if partial else None,
        )
        r = record(r)
        verdict = r["verdict"]
        refuted |= verdict == "refuted"
        print(
            f"  {verdict}: lightest verified logical {r['weight']} after {r['trials']:,} trials "
            f"in {r['seconds']:.1f}s ({r['backend']})",
            flush=True,
        )
        results[path] = r
        if partial:
            write_results(partial, results)
    if args.json_out:
        write_results(args.json_out, results)
        if partial:
            os.remove(partial)
    return 2 if refuted else 0


if __name__ == "__main__":
    sys.exit(main())
