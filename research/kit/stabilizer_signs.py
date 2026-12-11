"""Screen stored stabilizer presentations for sign consistency (the -I defect).

A stabilizer submission stores its checks as label lists only: generator i is
read as the Hermitian operator i^nu X^A Z^B with nu = |supp(A) & supp(B)| and a
+1 sign. The verifier's structural tier checks isotropy A B^T + B A^T = 0 and
k = n - rank(S), both of which live in the label space and cannot see a broken
sign structure: a group of pairwise-commuting +1-signed Hermitian Paulis can
still multiply to -I (three generators X1X2, Y1Y2, Z1Z2 do), and a stabilizer
group containing -I has an empty common +1 eigenspace, so the claimed k counts
logical qubits of a code with no states.

This screen decides, for the stored all-positive presentation, whether the
generated group contains -I. For every GF2 relation among the generator labels
with zero label (a product of the selected generators is ±I), the sign is
recomputed with the multiplication rule of arXiv:2612.11944 Appendix A
(Eq. A4): a zero-label combination with odd sign is a -I relation. A relation
is reported with the generator indices that produce it, so the finding is
replayable without this module.

It also answers the follow-up question the finding raises: does a valid sign
assignment exist on the same label space? Negating generator j multiplies every
relation containing j by -1, so the fixes are exactly the eta in F2^m with
sum_j w_j eta_j = sigma(w) for every zero-label relation w. That is a linear
system over F2; consistency means the entry's n, k, d (label-space quantities)
survive under a corrected presentation, and a particular solution is the
negation set that repairs the stored checks. Inconsistency means the label
space itself admits no stabilizer presentation.

Method provenance: the sign rule and the rejection behaviour are the same as
lu_css (github.com/Mingyuan1231/LUtoCSS @ c5f8778, arXiv:2612.11944), whose
`StabilizerCode` constructor refuses such inputs; this module reimplements the
check standalone so the kit does not need that checkout. On the 2026-12-09
board sweep the two implementations agree on every entry
(research/audits/stabilizer-signs-2026-12-09.json).

Tier: research-only. Nothing here touches verify/ or changes a verdict.
"""

import json
import sys

import numpy as np


def load_generators(doc):
    """Board stabilizer doc -> list of (x, z) ints, +1 Hermitian convention."""
    if doc.get("code_type") != "stabilizer":
        raise ValueError(f"{doc.get('name')}: not a stabilizer doc")
    out = []
    for g in doc["checks"]["S"]:
        x = 0
        z = 0
        for q in g["X"]:
            x |= 1 << q
        for q in g["Z"]:
            z |= 1 << q
        out.append((x, z))
    return out


def _bits(v, width):
    return [(v >> i) & 1 for i in range(width)]


def gf2_rref(mat, ncols=None):
    """Reduced row echelon form over GF2, pivoting only the first ncols columns.

    Returns (work, rank). Columns past ncols (e.g. a coefficient block) are
    carried along but never chosen as pivots.
    """
    work = np.array(mat, dtype=np.int8) % 2
    rows, cols = work.shape
    ncols = cols if ncols is None else ncols
    r = 0
    for c in range(ncols):
        pr = None
        for rr in range(r, rows):
            if work[rr, c]:
                pr = rr
                break
        if pr is None:
            continue
        work[[r, pr]] = work[[pr, r]]
        for rr in range(rows):
            if rr != r and work[rr, c]:
                work[rr] ^= work[r]
        r += 1
    return work, r


def zero_label_relations(gens, n):
    """Basis of {w in F2^m : the label of the product of gens[w] is zero}.

    Returns (relations, rank_S): relations is an array of shape (m - rank, m),
    row i the characteristic vector of one independent zero-label combination.
    """
    m = len(gens)
    labels = np.array([_bits(x, n) + _bits(z, n) for x, z in gens], dtype=np.int8)
    coeff = np.eye(m, dtype=np.int8)
    work, r = gf2_rref(np.hstack([labels, coeff]), ncols=2 * n)
    relations = work[r:, 2 * n :].copy()
    return relations, r


def relation_sign(gens, w):
    """Sign bit of the product of gens over the support of w (0 = +I).

    Uses Eq. (A4) of arXiv:2612.11944 with all stored signs +1:
    sigma(w) = (1/2) [ sum_j nu(s_j) - nu(s(w)) + 2 sum_{i<j} z_i . x_j ] mod 2.
    The bracket is even for commuting rows. The final label must be zero for
    the result to mean +/- I; callers ensure that.
    """
    idx = np.nonzero(w)[0]
    cross = 0
    for a in range(len(idx)):
        zi = gens[idx[a]][1]
        for b in range(a + 1, len(idx)):
            cross += bin(zi & gens[idx[b]][0]).count("1")
    nu_sum = sum(bin(gens[j][0] & gens[j][1]).count("1") for j in idx)
    # nu(s(w)): the caller passes w with zero label, so s(w) = 0 and nu = 0.
    bracket = nu_sum + 2 * cross
    if bracket % 2:
        raise ValueError("A4 bracket not even; rows do not commute")
    return (bracket // 2) % 2


def minus_i_relations(gens, n):
    """All zero-label relations whose product is -I, with their supports."""
    relations, rank = zero_label_relations(gens, n)
    out = []
    for w in relations:
        if not w.any():
            continue
        if relation_sign(gens, w):
            out.append([int(j) for j in np.nonzero(w)[0]])
    return out, rank


def sign_fix(gens, n):
    """Find a sign assignment on this label space that avoids -I, if one exists.

    Returns (fixable, negate) where negate is a sorted list of generator
    indices whose stored sign must flip. The system is
    sum_j w_j eta_j = sigma(w) for every zero-label relation w; consistency is
    exactly the existence of a presentation whose group excludes -I.
    """
    relations, rank = zero_label_relations(gens, n)
    if len(relations) == 0:
        return True, []
    rhs = np.array([relation_sign(gens, w) for w in relations], dtype=np.int8)
    work, _ = gf2_rref(np.hstack([relations, rhs[:, None]]), ncols=len(gens))
    # consistency: no reduced row with zero coefficients and rhs 1
    for row in work:
        if not row[:-1].any() and row[-1]:
            return False, None
    # particular solution by back-substitution on the reduced system
    m = len(gens)
    eta = np.zeros(m, dtype=np.int8)
    pivots = []
    r = 0
    for c in range(m):
        if r < work.shape[0] and work[r, c]:
            pivots.append((c, r))
            r += 1
    for c, rr in pivots:
        eta[c] = work[rr, -1]
    # full back-substitution: process pivots in reverse, subtracting known etas
    for c, rr in reversed(pivots):
        val = work[rr, -1]
        for c2 in range(c + 1, m):
            if work[rr, c2]:
                val ^= eta[c2]
        eta[c] = val
    return True, sorted(int(j) for j in np.nonzero(eta)[0])


def screen_doc(doc):
    """Full screen of one stabilizer doc; dict verdict, JSON-friendly."""
    gens = load_generators(doc)
    rels, rank = minus_i_relations(gens, doc["n"])
    out = {
        "name": doc.get("name"),
        "n": doc["n"],
        "k_claimed": doc.get("k"),
        "generators": len(gens),
        "rank": int(rank),
        "verdict": "ok" if not rels else "minus_i",
        "minus_i_relations": rels,
    }
    if rels:
        fixable, negate = sign_fix(gens, doc["n"])
        out["fixable"] = fixable
        if fixable:
            out["negate_generators"] = negate
    return out


def main(argv):
    import glob as _g
    import os

    ap_flags = [a for a in argv if not a.startswith("-")]
    show_json = "--json" in argv
    paths = []
    for p in ap_flags:
        if os.path.isdir(p):
            paths.extend(sorted(_g.glob(os.path.join(p, "*.json"))))
        else:
            paths.append(p)
    docs = []
    for p in paths:
        with open(p, encoding="utf-8") as stream:
            docs.append(json.load(stream))
    docs = [d for d in docs if d.get("code_type") == "stabilizer"]
    results = [screen_doc(d) for d in docs]
    flagged = [r for r in results if r["verdict"] != "ok"]
    if show_json:
        print(json.dumps(results, indent=1))
    else:
        for r in results:
            if r["verdict"] != "ok":
                print(
                    f"{r['name']}: {r['verdict']} "
                    f"({len(r['minus_i_relations'])} relations; "
                    f"fixable={r.get('fixable')})",
                    flush=True,
                )
        print(f"{len(results)} stabilizer docs screened, {len(flagged)} flagged")
    return 1 if flagged else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
