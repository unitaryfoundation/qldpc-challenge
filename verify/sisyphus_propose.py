"""Sisyphus as a proposer for the refutation gate: circuit tier (RFC 0001 step 6) and code distance.

Usage:
    python verify/sisyphus_propose.py MEMORY.stim --below CLAIM --seconds S --seed N
    python verify/sisyphus_propose.py CODE.json --code-side X --below D --seconds S --seed N
    python verify/sisyphus_propose.py CODE.json --code-side P --below D --seconds S --seed N

The first form searches the detector error model of one memory circuit for
an undetected logical fault set lighter than CLAIM and prints one line,

    SISYPHUS_RESULT {"lightest": w, "witness": [...], ...}

where `witness` holds error-instruction indices of the flattened DEM in file
order, the same indexing circuit_tools.witness_errors reads. `lightest` is
null when the search found no fault set at all.

The second form searches one side of a CSS code document for a logical
lighter than D and prints the same line, with `witness` holding qubit
indices. An X-side logical lies in the kernel of the Z checks and outside
the row space of the X checks, as distance.X is defined. Side P is for a
stabilizer (non-CSS) document: `witness` then indexes the 2n columns
(x | z), and `lightest` is its Pauli weight (see propose_pauli).

This file decides nothing. It is run as a subprocess by
gate_changed._circuit_refute, which re-derives the DEM itself and accepts a
proposal only after circuit_tools.witness_errors confirms it, and by
gate_changed._sisyphus_code_refute, which accepts one only after
gate_changed._validated_logical confirms it on the submitted matrices: the
same layering the gf2_fast accelerator sits under. A wrong answer from here
costs a missed refutation and can never produce a false one.

Why a subprocess: Sisyphus (sisyphus-qec, pinned in pyproject.toml) is a
Numba program that starts its own worker processes. Keeping it out of the
gate's interpreter means a crash or a hang in it is a non-zero exit or a
killed process group, and the gate's wall-clock cap holds whatever the
search does.

The search is information-set decoding with learned column scores over
round-aligned detector windows; see https://github.com/varunmenon1310/sisyphus.
`--seconds` bounds the search only: building the matrices and loading the
compiled kernels happen before Sisyphus starts its timer. The seed fixes
the random stream but not the outcome, since the stop is wall-clock.
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Steps are never the binding budget: the wall-clock limit is. Sisyphus
# counted about 5e4 steps per second on the largest board DEMs.
MAX_STEPS = 10**9
# Four matches the threads ris_dem uses and the CI runner's cores, and is
# what the sweep behind the gate's budget ran. Never fewer than two:
# Sisyphus 0.2.0 honoured a wall-clock limit only with a worker pool, and
# although 0.2.1 does with one process too, the limit is what bounds the
# gate, so it does not rest on which of the two is installed.
WORKERS = 4
MARKER = "SISYPHUS_RESULT "
# Side P (propose_pauli): the length of one round of the search, the words of
# a round that are rescored, the images of each that are descended from, and
# the steps of one descent.
PAULI_ROUND_SECONDS = 30.0
PAULI_WORDS = 16
PAULI_IMAGES = 4
DESCENT_STEPS = 200


def propose(stim_path, below, seconds, seed, workers=WORKERS):
    """Return the result record for one memory circuit; see the module docstring."""
    from importlib.metadata import version

    import circuit_tools as ct
    import stim
    from sisyphus_qec import dem_to_matrices, lift_columns, side_distance

    t0 = time.monotonic()
    dem = ct.derive_dem(stim.Circuit(open(stim_path).read()))
    rec = {
        "lightest": None,
        "witness": None,
        "below": int(below),
        "mechanisms": int(dem.num_errors),
        "detectors": int(dem.num_detectors),
        "seed": int(seed),
        "workers": int(workers),
        "version": version("sisyphus-qec"),
    }
    if dem.num_errors == 0 or dem.num_observables == 0 or below <= 1:
        rec.update(steps=0, search_seconds=0.0, total_seconds=round(time.monotonic() - t0, 3))
        return rec
    H, L, columns = dem_to_matrices(dem)
    res = side_distance(
        H,
        None,
        pair_rows=L,
        num_trials=MAX_STEPS,
        num_workers=max(2, int(workers)),
        time_limit=float(seconds),
        cutoff=int(below) - 1,
        seed=int(seed),
    )
    if res.distance > 0 and res.witness is not None:
        rec["lightest"] = int(res.distance)
        rec["witness"] = sorted(int(i) for i in lift_columns(res.witness, columns))
    rec.update(
        steps=int(res.shots),
        search_seconds=round(float(res.wall_time), 3),
        total_seconds=round(time.monotonic() - t0, 3),
    )
    return rec


def propose_code(doc_path, side, below, seconds, seed, workers=WORKERS):
    """Return the result record for one side of a CSS code document; see the module docstring.

    Nothing is searched, and `lightest` stays None, when nothing can be
    lighter than the claim (below <= 1) or when the other side has no
    checks: the search needs the matrix its words must be orthogonal to,
    and Sisyphus 0.2.1 raises on one without rows.
    """
    from importlib.metadata import version

    import heuristic_distance as H
    import numpy as np

    t0 = time.monotonic()
    doc = json.load(open(doc_path))
    n = int(doc["n"])
    HX, HZ = H._matrix(doc["checks"]["X"], n), H._matrix(doc["checks"]["Z"], n)
    ker, row = (HZ, HX) if side == "X" else (HX, HZ)
    rec = {
        "lightest": None,
        "witness": None,
        "below": int(below),
        "side": side,
        "n": n,
        "seed": int(seed),
        "workers": int(workers),
        "version": version("sisyphus-qec"),
    }
    if below <= 1 or ker.shape[0] == 0:
        rec.update(steps=0, search_seconds=0.0, total_seconds=round(time.monotonic() - t0, 3))
        return rec
    from sisyphus_qec import side_distance

    res = side_distance(
        ker.astype(np.uint8),
        row.astype(np.uint8),
        num_trials=MAX_STEPS,
        num_workers=max(2, int(workers)),
        time_limit=float(seconds),
        cutoff=int(below) - 1,
        seed=int(seed),
        collect_codewords=False,
    )
    if res.distance > 0 and res.witness is not None:
        rec["lightest"] = int(res.distance)
        rec["witness"] = sorted(int(q) for q in np.nonzero(res.witness)[0])
    rec.update(
        steps=int(res.shots),
        search_seconds=round(float(res.wall_time), 3),
        total_seconds=round(time.monotonic() - t0, 3),
    )
    return rec


def twisted_shifts(S, n):
    """Return the images of the columns (x | z) under a block shift that preserves the group of S.

    Returned as an array of column permutations, one per shift; the identity
    alone when no such symmetry is found. For each block size P dividing n,
    largest first, two maps are tried: every block of P qubits shifted by one
    in both halves, and shifted by +1 in x and by -1 in z (the symmetry of a
    mirror-fold code, which no permutation of the qubits expresses). A map
    counts only if it sends the row space of S to itself, so nothing is read
    from the family tag.
    """
    import gf2
    import numpy as np

    q = np.arange(n)
    rank = gf2.rank(S)
    for P in (p for p in range(n, 2, -1) if n % p == 0):
        block, pos = q // P * P, q % P
        for sign in (1, -1):

            def image(s):
                return np.concatenate([block + (pos + s) % P, n + block + (pos + sign * s) % P])

            moved = np.zeros_like(S)
            moved[:, image(1)] = S
            if gf2.rank(np.vstack([S, moved])) == rank:
                return np.array([image(s) for s in range(P)])
    return np.arange(2 * n)[None, :]


def descend(v, S, n, rng, steps=DESCENT_STEPS):
    """Lower the Pauli weight of v = (x | z) by adding rows of S; return the lightest vector met.

    Each step takes a row that lowers the weight the most, or a random one
    that leaves it unchanged. Adding a row of S never changes the class of v.
    """
    import numpy as np

    pauli = S[:, :n] + 2 * S[:, n:]
    x = v[:n] + 2 * v[n:]
    for _ in range(steps):
        gain = ((pauli ^ x) != 0).sum(1) - np.count_nonzero(x)
        low = gain.min()
        if low > 0:
            break
        x = x ^ pauli[rng.choice(np.flatnonzero(gain == low))]
    return np.concatenate([x & 1, x >> 1])


def propose_pauli(doc_path, below, seconds, seed, workers=WORKERS):
    """Return the result record for a stabilizer (non-CSS) code document; see the module docstring.

    Sisyphus minimizes Hamming weight and a stabilizer code is scored on
    Pauli weight, where a Y counts once. So it searches the 2n columns (x | z)
    for a word commuting with every generator and outside their row space,
    in rounds of PAULI_ROUND_SECONDS, and each round's words are rescored:
    over the images of twisted_shifts, which change the Pauli weight and not
    the Hamming weight, and then by descend on the lightest images. The
    search stops at the first word of Pauli weight under `below`.
    """
    from importlib.metadata import version

    import heuristic_distance as H
    import numpy as np
    from qldpc_verify import stabilizer_matrices

    t0 = time.monotonic()
    doc = json.load(open(doc_path))
    n = int(doc["n"])
    A, B = stabilizer_matrices(doc)
    S, dual = (M.astype(np.uint8) for M in H.doubled_matrices(A, B))
    rec = {
        "lightest": None,
        "witness": None,
        "below": int(below),
        "side": "P",
        "n": n,
        "seed": int(seed),
        "workers": int(workers),
        "version": version("sisyphus-qec"),
    }
    steps, searched, best = 0, 0.0, None
    if below > 1 and S.shape[0]:
        from sisyphus_qec import side_distance

        rng = np.random.default_rng(seed)
        images = twisted_shifts(S, n)
        rec["shifts"] = len(images)
        start, rounds = time.monotonic(), 0
        while (left := seconds - (time.monotonic() - start)) > 0 and (best is None or best[0] >= below):
            res = side_distance(
                dual,
                S,
                num_trials=MAX_STEPS,
                num_workers=max(2, int(workers)),
                time_limit=min(float(left), PAULI_ROUND_SECONDS),
                cutoff=int(below) - 1,
                seed=int(seed) + 1_000_003 * rounds,
            )
            rounds += 1
            steps += int(res.shots)
            searched += float(res.wall_time)
            if res.distance <= 0 or res.witness is None:
                continue
            found = [res.witness, *(res.codewords if res.codewords is not None else [])][:PAULI_WORDS]
            for raw in found:
                word = np.asarray(raw, dtype=np.uint8) & 1
                moved = np.zeros((len(images), 2 * n), dtype=np.uint8)
                np.put_along_axis(moved, images, np.broadcast_to(word, moved.shape), axis=1)
                weights = (moved[:, :n] | moved[:, n:]).sum(1)
                for i in np.argsort(weights, kind="stable")[:PAULI_IMAGES]:
                    v = descend(moved[i], S, n, rng)
                    w = int((v[:n] | v[n:]).sum())
                    if best is None or w < best[0]:
                        best = (w, v)
    if best is not None:
        rec["lightest"] = best[0]
        rec["witness"] = [int(j) for j in np.nonzero(best[1])[0]]
    rec.update(
        steps=steps,
        search_seconds=round(searched, 3),
        total_seconds=round(time.monotonic() - t0, 3),
    )
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("path", help="a memory circuit (.stim), or with --code-side a code document (.json)")
    ap.add_argument(
        "--code-side", choices=("X", "Z", "P"), default=None, help="search this side of a code document (P: non-CSS)"
    )
    ap.add_argument("--below", type=int, required=True, help="the claim; the search stops below it")
    ap.add_argument("--seconds", type=float, required=True, help="wall-clock limit of the search")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=WORKERS)
    a = ap.parse_args(argv)
    if a.code_side == "P":
        rec = propose_pauli(a.path, a.below, a.seconds, a.seed, a.workers)
    elif a.code_side:
        rec = propose_code(a.path, a.code_side, a.below, a.seconds, a.seed, a.workers)
    else:
        rec = propose(a.path, a.below, a.seconds, a.seed, a.workers)
    print(MARKER + json.dumps(rec), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
