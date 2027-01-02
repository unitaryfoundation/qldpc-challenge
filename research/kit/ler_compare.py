"""Paired comparison of two registry decoders on one memory circuit (issue #7901).

The board verifies each decoder's rate on its own and never ranks a rate
under one decoder against a rate under another (TRACKS.md, "Measured-rate
tier"). A bake-off between decoders is a different question, and the
comparison it needs is paired: both decoders decode the same sampled shots,
and the evidence is the shots they disagree on. With b the shots that only
the first decoder fails and c the shots that only the second fails,
McNemar's statistic (b - c) / sqrt(b + c) is standard normal under the
hypothesis that the two rates are equal, and its exact form is a binomial
test of b against b + c at one half. Two overlapping Wilson intervals do not
settle the question, because the two samples share most of their failures
(Duenez, "An Introduction to Quantum Error Correction for Mathematicians",
section 8.4).

What this module adds and what it does not. ``paired_failures`` samples a
detector error model once under a seed and decodes the sample with each
decoder through ``verify/ler_tools.Predictor``, so the per-decoder failure
counts it returns are exactly what ``ler_tools.measure_failures`` returns for
the same shots and seed, and the discordant counts are the pairing the point
measurements never kept. ``mcnemar`` is the test; ``bonferroni`` is the
multiple-comparison rule for a bake-off over N decoder pairs or N circuits
(the level is alpha / N, and the shots a comparison is evaluated on must not
be the shots a decoder was tuned on). ``compare`` runs the three on one
basis of one entry at one physical rate and returns a record a research note
can quote. Nothing here is read by the verifier or the site: the failure
event and the per-round conversion are the board's ``v1`` convention
(``ler_tools.CONVENTION``, issue #7904), the rates are per shot because the
pairing is per shot, and the board's rule that curves under different
decoders are never ranked against each other stands.

    uv run --extra research python research/kit/ler_compare.py codes/<slug>.json
        --basis X --p 0.005 --shots 20000 --seed 1 --decoders bposd-cs-10 mwpm
"""

import argparse
import json
import math
import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
for _p in (os.path.join(_ROOT, "verify"),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

EXACT_MAX = 5000  # discordant shots up to which the binomial p-value is summed exactly


def paired_failures(dem, shots, seed, decoders, circuit=None):
    """Decode one sample with each decoder and return the per-shot agreement table.

    ``decoders`` is a pair of registry ids. The sample is ``dem``'s seeded
    sampler at ``shots``, the same draw ``ler_tools.measure_failures`` makes
    for the same arguments, so ``failures[a]`` here equals that function's
    count for decoder ``a``. A decomposed-model decoder (``mwpm``) needs
    ``circuit`` for its own model, as there. Returns ``{"shots", "seed",
    "decoders", "failures": {a: fa, b: fb}, "both": n11, "only": {a: b, b: c},
    "neither": n00}``.
    """
    import ler_tools as lt

    a, b = decoders
    if a == b:
        raise ValueError("a paired comparison needs two different decoders")
    dets, obs, _ = dem.compile_sampler(seed=seed).sample(shots=shots)
    dets = dets.astype(np.uint8)
    obs = obs.astype(np.uint8)
    flags = {}
    for dec in (a, b):
        pred = lt.Predictor(dem, dec, circuit)
        fails = np.zeros(shots, dtype=bool)
        step = 1000
        for i in range(0, shots, step):
            fails[i : i + step] = np.any(pred.predict(dets[i : i + step]) != obs[i : i + step], axis=1)
        flags[dec] = fails
    fa, fb = flags[a], flags[b]
    return {
        "shots": int(shots),
        "seed": int(seed),
        "decoders": [a, b],
        "failures": {a: int(fa.sum()), b: int(fb.sum())},
        "both": int(np.count_nonzero(fa & fb)),
        "only": {a: int(np.count_nonzero(fa & ~fb)), b: int(np.count_nonzero(fb & ~fa))},
        "neither": int(np.count_nonzero(~fa & ~fb)),
    }


def mcnemar(b, c):
    """McNemar's test on the discordant counts.

    ``b`` shots failed only the first decoder, ``c`` only the second. Returns
    ``{"b", "c", "n", "z", "p_value", "method"}``: ``z = (b - c) / sqrt(b + c)``
    (0 when there are no discordant shots), and the two-sided p-value of
    ``min(b, c)`` under Binomial(b + c, 1/2), summed exactly up to
    EXACT_MAX discordant shots and by the normal approximation with a
    continuity correction above that. A negative ``z`` favors the first
    decoder (it failed fewer of the shots the two disagree on).
    """
    b, c = int(b), int(c)
    if b < 0 or c < 0:
        raise ValueError("discordant counts are non-negative")
    n = b + c
    if n == 0:
        return {"b": b, "c": c, "n": 0, "z": 0.0, "p_value": 1.0, "method": "none"}
    z = (b - c) / math.sqrt(n)
    k = min(b, c)
    if n <= EXACT_MAX:
        tail = sum(math.comb(n, i) for i in range(0, k + 1)) / 2**n
        p = min(1.0, 2.0 * tail)
        method = "exact"
    else:
        zc = (abs(b - c) - 1) / math.sqrt(n)  # continuity-corrected
        p = math.erfc(max(zc, 0.0) / math.sqrt(2.0))
        method = "normal"
    return {"b": b, "c": c, "n": n, "z": z, "p_value": p, "method": method}


def bonferroni(alpha, comparisons):
    """Return the per-comparison level for ``comparisons`` tests at family level ``alpha``."""
    if comparisons < 1:
        raise ValueError("comparisons must be at least 1")
    return alpha / comparisons


def verdict(table, alpha=0.05, comparisons=1):
    """Read ``paired_failures``' table: which decoder is better at the corrected level, or undecided.

    Returns ``{"mcnemar", "alpha", "comparisons", "level", "better"}`` with
    ``better`` one of the two decoder ids or None.
    """
    a, b = table["decoders"]
    test = mcnemar(table["only"][a], table["only"][b])
    level = bonferroni(alpha, comparisons)
    better = None
    if test["p_value"] <= level and test["b"] != test["c"]:
        better = a if test["b"] < test["c"] else b
    return {"mcnemar": test, "alpha": alpha, "comparisons": comparisons, "level": level, "better": better}


def compare(doc, circuits_dir, basis, p, shots, seed, decoders, alpha=0.05, comparisons=1):
    """Pair two decoders on one basis of an entry's committed memory circuit at rate ``p``.

    The circuit is the committed one stripped to its skeleton with the
    canonical noise recipe re-applied at ``p``, exactly as
    ``verify/ler_measure.py`` measures a point, so the paired counts sit on
    the same experiment as the board's points. Returns the agreement table
    with ``verdict``'s reading, the per-shot rates, and the convention.
    """
    import circuit_tools as ct
    import ler_tools as lt
    import stim

    name = {"X": "memory_x", "Z": "memory_z"}[basis]
    circuit = stim.Circuit(open(os.path.join(circuits_dir, name + ".stim")).read())
    noisy = ct.apply_noise(ct.strip_noise(circuit), doc["n"], p=p)
    for dec in decoders:
        ok, why = lt.decoder_admits(dec, noisy)
        if not ok:
            raise ValueError(why)
    dem = ct.derive_dem(noisy)
    table = paired_failures(dem, shots, seed, decoders, circuit=noisy)
    out = dict(table)
    out.update(verdict(table, alpha=alpha, comparisons=comparisons))
    out["basis"] = basis
    out["p"] = p
    out["rounds"] = (doc.get("circuit") or {}).get("rounds")
    out["p_shot"] = {dec: table["failures"][dec] / shots for dec in decoders}
    out["convention"] = lt.CONVENTION
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("entry", help="codes/<slug>.json")
    ap.add_argument("--circuits", default=None, help="circuits directory (default circuits/<slug>)")
    ap.add_argument("--basis", choices=("X", "Z"), default="X")
    ap.add_argument("--p", type=float, default=0.005)
    ap.add_argument("--shots", type=int, default=20_000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--decoders", nargs=2, required=True, metavar=("A", "B"))
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--comparisons", type=int, default=1, help="tests in the bake-off, for the Bonferroni level")
    a = ap.parse_args(argv)
    doc = json.load(open(a.entry))
    slug = os.path.splitext(os.path.basename(a.entry))[0]
    cdir = a.circuits or os.path.join(_ROOT, "circuits", slug)
    out = compare(doc, cdir, a.basis, a.p, a.shots, a.seed, tuple(a.decoders), alpha=a.alpha, comparisons=a.comparisons)
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
