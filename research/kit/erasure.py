"""Erasure-aware diagnostics for a board entry, computed from its matrices and witnesses (issue #5808).

    uv run --extra research python research/kit/erasure.py codes/<slug>.json [--p 0.01 0.05 0.1] [--trials 2000]
        [--seed 1] [--side X|Z] [--exact-upto W] [--json out.json]

A heralded erasure of a qubit set E is correctable exactly when no nontrivial
logical operator is supported inside E, and that is a rank question, not a
search: for a CSS code the X-type Paulis on E that commute with every Z check
number 2^(|E| - rank H_Z[:, E]), the X stabilizers inside E number
2^(rank H_X - rank H_X[:, not E]), and E is X-correctable when the two agree
(then every such Pauli is a stabilizer); the Z side mirrors it, and a
stabilizer code uses the symplectic form once. Everything here follows from
that test, so nothing is estimated except the frequency of random erasure
patterns:

* ``erasure_distance`` is the smallest uncorrectable erasure, which is the
  code distance d: the support of a minimum-weight logical is the smallest
  erasure that loses information. It is derived from the entry's committed
  witnesses and checked against the rank test rather than searched for, so a
  witness that the test calls correctable is a defect the profile reports.
  Under erasures the code corrects any e erasures with e < d, against
  t < d/2 for unheralded Pauli errors, and e erasures together with t Pauli
  errors whenever 2t + e < d.
* the failure rate under independent erasures at rate p, estimated by Monte
  Carlo with the exact test on each sample, is where two codes of equal d
  differ: a code with few minimum-weight logicals fails far less often than
  one with many. ``side="Z"`` restricts to erasures that carry only Z errors
  (a photon-loss-dominated bosonic qubit), which is decided by the Z-logicals
  alone; ``side="X"`` likewise.
* ``erasure_enumerator`` counts the uncorrectable erasure sets of each size up
  to a bound exactly, for small codes, which gives the failure polynomial's
  leading terms without sampling.

The profile is a diagnostic and scores nothing. A track or a benchmark noise
kind for erasure-dominant platforms would be schema and site work (Tier 1).
"""

import argparse
import itertools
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

from gf2 import kernel_basis, rank  # noqa: E402

DEFAULT_PS = (0.01, 0.02, 0.05, 0.1, 0.2)


def _mat(M):
    return (np.asarray(M, dtype=np.int8) % 2).astype(np.int8)


def _rank(M):
    return 0 if M.size == 0 or M.shape[0] == 0 else int(rank(M))


def _mask(n, E):
    m = np.zeros(n, dtype=bool)
    m[list(E)] = True
    return m


def css_side_correctable(H_same, H_other, E):
    """Return True when no nontrivial logical of ``H_same``'s type is supported inside the erasure ``E``.

    ``H_same`` is the check matrix of the same Pauli type as the logical
    (H_X for X-type logicals) and ``H_other`` the other type's, whose checks
    the logical must commute with.
    """
    H_same, H_other = _mat(H_same), _mat(H_other)
    n = H_same.shape[1]
    inside = _mask(n, E)
    if not inside.any():
        return True
    paulis_in = int(inside.sum()) - _rank(H_other[:, inside])
    stabs_in = _rank(H_same) - _rank(H_same[:, ~inside])
    return paulis_in == stabs_in


def css_erasure_correctable(HX, HZ, E):
    """Return ``{"X": bool, "Z": bool, "ok": bool}`` for a CSS code and an erasure set ``E``.

    ``X`` is False when an X-type logical lives inside ``E`` (the code loses
    Z information), ``Z`` when a Z-type logical does; ``ok`` is both.
    """
    x = css_side_correctable(HX, HZ, E)
    z = css_side_correctable(HZ, HX, E)
    return {"X": x, "Z": z, "ok": x and z}


def stabilizer_erasure_correctable(A, B, E):
    """Return True when no nontrivial logical of the stabilizer code S = (A | B) is supported inside ``E``."""
    A, B = _mat(A), _mat(B)
    n = A.shape[1]
    inside = _mask(n, E)
    if not inside.any():
        return True
    # Paulis (x | z) on E commuting with every generator (a | b): a.z + b.x = 0,
    # which is the kernel of [B_E | A_E] acting on (x_E, z_E).
    paulis_in = 2 * int(inside.sum()) - _rank(np.concatenate([B[:, inside], A[:, inside]], axis=1))
    S = np.concatenate([A, B], axis=1)
    S_out = np.concatenate([A[:, ~inside], B[:, ~inside]], axis=1)
    stabs_in = _rank(S) - _rank(S_out)
    return paulis_in == stabs_in


def matrices(doc):
    """Return ``("CSS", HX, HZ)`` or ``("stabilizer", A, B)`` for a board entry or candidate document."""
    n = doc["n"]
    checks = doc["checks"]

    def build(rows):
        H = np.zeros((len(rows), n), dtype=np.int8)
        for r, sup in enumerate(rows):
            for q in sup:
                H[r, q] ^= 1
        return H

    if doc.get("code_type") == "stabilizer":
        gens = checks["S"]
        return "stabilizer", build([g.get("X", []) for g in gens]), build([g.get("Z", []) for g in gens])
    return "CSS", build(checks.get("X") or checks.get("Hx") or []), build(checks.get("Z") or checks.get("Hz") or [])


def correctable(kind, M1, M2, E, side=None):
    """Dispatch the exact test: CSS per side or both, stabilizer once."""
    if kind == "CSS":
        if side == "X":
            return css_side_correctable(M1, M2, E)
        if side == "Z":
            return css_side_correctable(M2, M1, E)
        return css_erasure_correctable(M1, M2, E)["ok"]
    return stabilizer_erasure_correctable(M1, M2, E)


def _columns(M):
    """Return the columns of a binary matrix as integers, bit i for row i."""
    packed = np.packbits(_mat(M), axis=0, bitorder="little")
    return [int.from_bytes(packed[:, c].tobytes(), "little") for c in range(packed.shape[1])]


def _column_rank(cols):
    """Rank over GF(2) of the integers ``cols`` read as bit vectors."""
    basis = {}
    for col in cols:
        v = col
        while v:
            top = v.bit_length()
            if top not in basis:
                basis[top] = v
                break
            v ^= basis[top]
    return len(basis)


def erasure_test(kind, M1, M2, side=None):
    """Return ``correctable(kind, M1, M2, E, side)`` as a function of ``E`` alone, for testing many erasures.

    The same exact answer from the erased columns only. The stabilizers inside
    E number rank H - rank H[:, not E], and equally |E| - rank K[:, E] for K a
    basis of the kernel of H, because the row space of H is what K annihilates.
    So E is correctable when the checks a logical must commute with and K have
    the same rank on E. K is computed once, and each erasure then costs two
    ranks of about pn columns in place of two full-width ones.
    """
    if kind == "CSS":
        pairs = [(M1, M2)] * (side != "Z") + [(M2, M1)] * (side != "X")
        parts = [(_columns(other), _columns(kernel_basis(_mat(same)))) for same, other in pairs]
    else:
        # (x | z) coordinates: the commutation checks are [B | A]
        A, B = _mat(M1), _mat(M2)
        parts = [
            (_columns(np.concatenate([B, A], axis=1)), _columns(kernel_basis(np.concatenate([A, B], axis=1)))),
        ]
    n = M1.shape[1]

    def test(E):
        E = [int(q) for q in E]
        if kind != "CSS":
            E = E + [q + n for q in E]
        return all(_column_rank([c[q] for q in E]) == _column_rank([K[q] for q in E]) for c, K in parts)

    return test


def wilson(failures, trials, z=1.96):
    """Return the Wilson score interval for a binomial proportion."""
    if trials == 0:
        return (0.0, 1.0)
    phat = failures / trials
    denom = 1 + z * z / trials
    center = (phat + z * z / (2 * trials)) / denom
    half = z * math.sqrt(phat * (1 - phat) / trials + z * z / (4 * trials * trials)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def erasure_failure_rate(kind, M1, M2, p, *, trials=2000, seed=1, side=None):
    """Estimate the probability that an independent erasure at rate ``p`` is uncorrectable.

    Each sample is decided by the exact rank test, so the only error is the
    sampling one, reported as a 95% Wilson interval. ``side`` restricts a CSS
    code to erasures carrying a single Pauli type.
    """
    n = M1.shape[1]
    rng = np.random.default_rng(int(seed))
    ok = erasure_test(kind, M1, M2, side)
    failures = 0
    for _ in range(int(trials)):
        E = np.flatnonzero(rng.random(n) < p)
        if E.size and not ok(E):
            failures += 1
    lo, hi = wilson(failures, trials)
    return {"p": p, "trials": int(trials), "failures": failures, "rate": failures / trials, "ci95": [lo, hi]}


def erasure_enumerator(kind, M1, M2, max_weight, *, side=None):
    """Count the uncorrectable erasure sets of each size up to ``max_weight`` exactly.

    Returns ``{w: count}``. The failure polynomial is sum_w count_w p^w (1 - p)^(n - w)
    plus the terms above ``max_weight``, so this is its leading part. Meant for
    small codes: the cost is the binomial coefficients up to ``max_weight``.
    """
    n = M1.shape[1]
    counts = {}
    for w in range(1, max_weight + 1):
        c = 0
        for E in itertools.combinations(range(n), w):
            if not correctable(kind, M1, M2, E, side):
                c += 1
        counts[w] = c
    return counts


def pair_loss_histogram(kind, M1, M2, erased=()):
    """Count unordered pairs of surviving qubits by final logical Pauli dimension.

    The initial erased set stays fixed; bin 0 is correctable. Bin j counts
    pairs whose final erased set supports j independent binary logical Pauli
    classes (not j lost logical qubits). Only occupied bins are returned.
    This exact diagnostic enumerates pairs and is intended for small codes.
    """
    M1, M2 = _mat(M1), _mat(M2)
    n = M1.shape[1]
    if kind not in ("CSS", "stabilizer") or M2.shape[1] != n:
        raise ValueError("invalid code kind or check matrix widths")
    if kind == "stabilizer" and M1.shape != M2.shape:
        raise ValueError("stabilizer halves must have identical shapes")
    lost = set()
    for q in erased:
        if isinstance(q, (bool, np.bool_)) or not isinstance(q, (int, np.integer)) or not 0 <= q < n or q in lost:
            raise ValueError("erased must contain distinct integer indices in range")
        lost.add(int(q))

    # The kernel checks annihilate the stabilizer row space. On erased
    # coordinates, their rank minus the commutation-check rank is the
    # dimension of supported logical Pauli classes.
    if kind == "CSS":
        parts = [(M2, kernel_basis(M1)), (M1, kernel_basis(M2))]
    else:
        parts = [(np.concatenate([M2, M1], axis=1), kernel_basis(np.concatenate([M1, M2], axis=1)))]
    packed = [(_columns(checks), _columns(kernel)) for checks, kernel in parts]
    counts = {}
    for pair in itertools.combinations(sorted(set(range(n)) - lost), 2):
        E = sorted(lost.union(pair))
        if kind == "stabilizer":
            E += [q + n for q in E]
        j = sum(_column_rank([k[q] for q in E]) - _column_rank([c[q] for q in E]) for c, k in packed)
        counts[j] = counts.get(j, 0) + 1
    return dict(sorted(counts.items()))


def witness_check(doc, kind, M1, M2):
    """Check each committed witness against the rank test and return the erasure-distance reading.

    A witness of weight w on side s is a logical of that type, so the erasure
    of its support must be uncorrectable on that side; ``consistent`` is False
    when the test disagrees, which means the witness is not a logical or the
    matrices are not the ones it was found on.
    """
    dist = doc.get("distance") or {}
    sides = {}
    for s in ("X", "Z", "P"):
        rec = dist.get(s)
        if not isinstance(rec, dict):
            continue
        wit = rec.get("witness")
        row = {
            "value": rec.get("value"),
            "confidence": rec.get("confidence"),
            "witness_weight": None,
            "consistent": None,
        }
        if isinstance(wit, dict) and kind == "stabilizer":
            support = sorted(set(wit.get("X", [])) | set(wit.get("Z", [])))
            row["witness_weight"] = len(support)
            row["consistent"] = not stabilizer_erasure_correctable(M1, M2, support)
        elif isinstance(wit, list) and wit:
            row["witness_weight"] = len(wit)
            if kind == "CSS":
                side_ok = css_side_correctable(M1, M2, wit) if s == "X" else css_side_correctable(M2, M1, wit)
                row["consistent"] = not side_ok
            else:
                row["consistent"] = not stabilizer_erasure_correctable(M1, M2, wit)
        sides[s] = row
    weights = [r["witness_weight"] for r in sides.values() if r["witness_weight"]]
    d = dist.get("d")
    return {
        "sides": sides,
        "erasure_distance": min(weights) if weights else d,
        "equals_d": (min(weights) == d) if weights and d is not None else None,
        "consistent": all(r["consistent"] is not False for r in sides.values()),
    }


def erasure_profile(doc, *, ps=DEFAULT_PS, trials=2000, seed=1, sides=("both",), exact_upto=0):
    """Return the entry's erasure diagnostic: distance reading, failure rates per p (and per side), budget line."""
    kind, M1, M2 = matrices(doc)
    n, k, d = doc["n"], doc["k"], (doc.get("distance") or {}).get("d")
    out = {
        "slug": doc.get("name"),
        "n": n,
        "k": k,
        "d": d,
        "code_type": kind,
        "witnesses": witness_check(doc, kind, M1, M2),
        "budget": (
            f"corrects any e < {d} erasures, any t < {d}/2 unheralded Pauli errors, and e erasures with t "
            f"Pauli errors whenever 2t + e < {d}"
            if d
            else None
        ),
        "rates": {},
        "trials": int(trials),
        "seed": int(seed),
    }
    for side in sides:
        s = None if side in ("both", None) else side
        if s and kind != "CSS":
            continue
        key = side if side else "both"
        out["rates"][key] = [erasure_failure_rate(kind, M1, M2, p, trials=trials, seed=seed, side=s) for p in ps]
    if exact_upto:
        out["uncorrectable_sets"] = erasure_enumerator(kind, M1, M2, int(exact_upto))
    # the largest sampled p at which encoding beats a bare qubit under the same erasure rate
    both = out["rates"].get("both") or next(iter(out["rates"].values()), [])
    better = [r["p"] for r in both if r["ci95"][1] < r["p"]]
    out["beats_bare_qubit_up_to_p"] = max(better) if better else None
    return out


def format_profile(prof):
    lines = [
        f"[[{prof['n']},{prof['k']},{prof['d']}]] {prof['code_type']}: erasure distance "
        f"{prof['witnesses']['erasure_distance']}"
        + ("" if prof["witnesses"]["equals_d"] in (True, None) else " (does not equal d; see witnesses)")
        + ("" if prof["witnesses"]["consistent"] else "; a committed witness fails the rank test"),
    ]
    if prof.get("budget"):
        lines.append("  " + prof["budget"])
    for key, rows in prof["rates"].items():
        what = {"both": "erasures of any Pauli type", "X": "X-only erasures", "Z": "Z-only erasures"}[key]
        lines.append(f"  failure rate under {what} ({prof['trials']} samples per p):")
        for r in rows:
            lines.append(f"    p = {r['p']:<5} rate {r['rate']:.4f}  [{r['ci95'][0]:.4f}, {r['ci95'][1]:.4f}]")
    if prof.get("uncorrectable_sets"):
        lines.append(
            "  uncorrectable erasure sets by size: "
            + ", ".join(f"{w}: {c}" for w, c in prof["uncorrectable_sets"].items())
        )
    if prof.get("beats_bare_qubit_up_to_p") is not None:
        lines.append(f"  encoded failure below the bare erasure rate up to p = {prof['beats_bare_qubit_up_to_p']}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("entry", help="codes/<slug>.json or a candidate document")
    ap.add_argument("--p", type=float, nargs="+", default=list(DEFAULT_PS), help="erasure rates to sample")
    ap.add_argument("--trials", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--side", choices=("X", "Z"), action="append", help="also the single-Pauli-type erasure (CSS)")
    ap.add_argument(
        "--exact-upto", type=int, default=0, help="count uncorrectable sets of each size up to this exactly"
    )
    ap.add_argument("--json", help="write the profile here")
    a = ap.parse_args(argv)
    with open(a.entry, encoding="utf-8") as f:
        doc = json.load(f)
    sides = ["both", *(a.side or [])]
    prof = erasure_profile(doc, ps=tuple(a.p), trials=a.trials, seed=a.seed, sides=sides, exact_upto=a.exact_upto)
    print(format_profile(prof))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(prof, f, indent=1)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
