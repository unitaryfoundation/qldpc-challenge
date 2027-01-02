#!/usr/bin/env python3
"""Search board-advancing CSS entries for `permutation`, `match`, and `signed_s` transversal gates (issue #11597).

Read-only discovery tool. The verified-gate tier (`verify/transversal_gates.py`)
accepts six claim types: `H`, `S`, `CX`, `permutation`, `match`, and `signed_s`.
The backfill helper (`research/gate_backfill.py`) finds the first three from the
check matrices; this script searches for the ones that need a search:

* ``permutation``: a nontrivial qubit permutation that maps the check matrices
  to themselves (a code automorphism, so it is a bare logical gate modulo
  stabilizers). Found by color refinement on the check-qubit incidence graph,
  then a bounded backtracking automorphism search within the refined classes.
* ``match``: a W <= 2 diagonal layer, `S` on a support with `CZ` on the disjoint
  matching `pairs`, or `SHS` on the support with `CZ#` on the pairs, that acts
  as a nontrivial logical gate. Found by a bounded search over supports built
  from the check structure and pairs from the code's qubit graph.
* ``signed_s``: the signed-sublattice gate (arXiv:2610.03920, eqs. 166 and 190):
  `XS` on `support_a`, `XS^dagger` on the disjoint `support_b`, identity
  elsewhere. Its union ``s = support_a | support_b`` must meet every Z check
  evenly and every masked X check ``a & s`` must lie in rowspace(H_Z); the split
  of `s` into `support_a` and `support_b` is then a GF(2) system. Found by a
  bounded search over union supports built from the check structure.

Every candidate is verified with the trusted `verify/transversal_gates.py`
before it is reported, so a finding here is a claim the backfill can file as
is. This script writes nothing; it reports what it searched and what it found.

    python research/audits/gate_discovery.py 7-1-3 4-2-2
    python research/audits/gate_discovery.py --records --limit 20 --json out.json
    python research/audits/gate_discovery.py --kind permutation --records

Sizes: the automorphism search is bounded by ``--max-nodes`` refinement nodes
and ``--max-seconds`` per entry; a very symmetric code (a toric or bicycle
code) usually yields a translation-like permutation in the first classes,
while a random code has a trivial group and refines to singletons quickly.
"""

import argparse
import itertools
import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(_HERE))
for _p in ("verify", "research"):
    if os.path.join(ROOT, _p) not in sys.path:
        sys.path.insert(0, os.path.join(ROOT, _p))

import copy  # noqa: E402

import gate_changed  # noqa: E402
import qldpc_verify as qv  # noqa: E402
import transversal_gates as tg  # noqa: E402


def _incidence(doc):
    """(HX, HZ) as lists of frozensets of qubits, and n."""
    return (
        [frozenset(r) for r in doc["checks"]["X"]],
        [frozenset(r) for r in doc["checks"]["Z"]],
        doc["n"],
    )


def _check_image_ok(HX, HZ, perm):
    """Return whether qubit permutation `perm` (image of each qubit) preserves both check sets."""
    for rows in (HX, HZ):
        target = set(rows)
        for r in rows:
            if frozenset(perm[q] for q in r) not in target:
                return False
    return True


def _refine_colour(HX, HZ, n, seeds):
    """Colour-refine the check-qubit incidence graph with per-qubit seed colours.

    Check nodes are seeded by side only (an X check may map to any X check), so
    refinement captures the code's actual symmetry and not the arbitrary row
    order. Qubit seeds default to 0; a seed passed in distinguishes that qubit.
    """
    adj = {i: [] for i in range(n)}
    for side, rows in (("X", HX), ("Z", HZ)):
        for ri, r in enumerate(rows):
            cid = f"{side}{ri}"
            adj[cid] = list(r)
            for q in r:
                adj[q].append(cid)
    col = {q: ("q", seeds.get(q, 0)) for q in range(n)}
    for cid in adj:
        if not isinstance(cid, int):
            col[cid] = ("c", cid[0])  # 'X' or 'Z'
    for _ in range(n + 2):
        sig = {v: (repr(col[v]), tuple(sorted(repr(col[w]) for w in adj[v]))) for v in adj}
        ids = {}
        for v in adj:
            ids.setdefault(sig[v], len(ids))
        new = {v: ids[sig[v]] for v in adj}
        if len(set(new.values())) == len(set(col.values())):
            col = new
            break
        col = new
    return {q: col[q] for q in range(n)}


def permutation_candidates(doc, max_nodes=200000, max_seconds=20.0, max_candidates=12):
    """Nontrivial check-preserving qubit permutations, as a bounded list.

    A qubit permutation preserves the code iff it maps the X-check set and the
    Z-check set to themselves. Colour refinement pools the candidate images of
    each qubit; a backtracking search then assigns images in first-fail order,
    keeping every check row's image a check row. Completed permutations are
    collected (a check automorphism need not act nontrivially on the logical
    space, so the caller verifies several). An entry larger than 512 qubits is
    skipped; the search is bounded by ``max_nodes``, ``max_seconds`` and
    ``max_candidates``.
    """
    HX, HZ, n = _incidence(doc)
    if n > 512:
        return []
    started = time.time()
    nodes = [0]
    out = []

    base = _refine_colour(HX, HZ, n, {})
    classes = {}
    for q in range(n):
        classes.setdefault(base[q], []).append(q)

    xrows = {frozenset(r) for r in HX}
    zrows = {frozenset(r) for r in HZ}
    xsets = [frozenset(r) for r in HX]
    zsets = [frozenset(r) for r in HZ]
    qx = {q: [i for i, r in enumerate(HX) if q in r] for q in range(n)}
    qz = {q: [i for i, r in enumerate(HZ) if q in r] for q in range(n)}

    # cheap structured candidates first: a global cyclic offset, and per-class
    # cyclic shifts and transpositions (the translation symmetries of toric,
    # bicycle, and lifted-product codes)
    for s in range(1, n):
        cand = [(q + s) % n for q in range(n)]
        if _check_image_ok(HX, HZ, cand):
            out.append(cand)
            if len(out) >= max_candidates:
                return out
    for cls in classes.values():
        if len(cls) < 2:
            continue
        for shift in range(1, len(cls)):
            cand = list(range(n))
            for i, q in enumerate(cls):
                cand[q] = cls[(i + shift) % len(cls)]
            if _check_image_ok(HX, HZ, cand):
                out.append(cand)
                if len(out) >= max_candidates:
                    return out
        sw = list(range(n))
        sw[cls[0]], sw[cls[1]] = cls[1], cls[0]
        if _check_image_ok(HX, HZ, sw):
            out.append(sw)
            if len(out) >= max_candidates:
                return out
    # every single transposition inside a class (catches a product-of-swaps
    # automorphism whose individual factors are not automorphisms)
    for cls in classes.values():
        for i in range(len(cls)):
            for j in range(i + 1, len(cls)):
                sw = list(range(n))
                sw[cls[i]], sw[cls[j]] = cls[j], cls[i]
                if _check_image_ok(HX, HZ, sw):
                    out.append(sw)
                    if len(out) >= max_candidates:
                        return out

    perm = [-1] * n
    # shared[q][t]: how many X rows and how many Z rows hold both q and t, as one
    # number. An automorphism keeps it for every pair, so a branch that breaks
    # it has no completion.
    shared = [[0] * n for _ in range(n)]
    for rows, unit in ((xrows, 1), (zrows, len(xrows) + 1)):
        for r in rows:
            for q in r:
                for t in r:
                    shared[q][t] += unit

    def image_ok(q, img):
        """Return whether perm[q] = img is consistent with the images fixed so far."""
        sq, si = shared[q], shared[img]
        if any(p != -1 and sq[t] != si[p] for t, p in enumerate(perm)):
            return False
        for rows, sets, ids in ((xrows, xsets, qx[q]), (zrows, zsets, qz[q])):
            for ri in ids:
                r = sets[ri]
                known = [t for t in r if perm[t] != -1]
                if len(known) == len(r) - 1:  # this pin completes the row
                    image = frozenset((perm[t] if perm[t] != -1 else img) for t in r)
                    if image not in rows:
                        return False
        return True

    free = {c: len(cls) for c, cls in classes.items()}  # unused images left in each class
    used = [False] * n

    def rec():
        if time.time() - started > max_seconds or nodes[0] > max_nodes or len(out) >= max_candidates:
            return
        unassigned = [q for q in range(n) if perm[q] == -1]
        if not unassigned:
            cand = perm[:]
            if cand != list(range(n)) and _check_image_ok(HX, HZ, cand):
                out.append(cand)
            return
        # first-fail: the unassigned qubit with the fewest live candidate images
        q = min(unassigned, key=lambda q: free[base[q]])
        for img in classes[base[q]]:
            if used[img] or not image_ok(q, img):
                continue
            perm[q], used[img] = img, True
            free[base[q]] -= 1
            nodes[0] += 1
            rec()
            perm[q], used[img] = -1, False
            free[base[q]] += 1
            if len(out) >= max_candidates:
                return

    rec()
    # an exhausted search is an answer: no other permutation preserves the checks
    if out or (time.time() - started <= max_seconds and nodes[0] <= max_nodes):
        return out

    # randomized fallback: sample uniform permutations inside the refined
    # classes; a highly symmetric code (many equal classes) then yields an
    # automorphism quickly, while a rigid one never does
    import random

    rng = random.Random(0x51D97)
    for _ in range(min(max_nodes, 20000)):
        if time.time() - started > max_seconds or len(out) >= max_candidates:
            break
        cand = [0] * n
        for cls in classes.values():
            target = cls[:]
            rng.shuffle(target)
            for q, img in zip(cls, target):
                cand[q] = img
        if cand != list(range(n)) and _check_image_ok(HX, HZ, cand):
            out.append(cand)
    return out


def _s_support_candidates(HX, HZ, n):
    """Return supports worth trying for a `match` claim.

    Whole X-check rows, their complements, unions of two rows, and the empty
    support (pairs only).
    """
    rows = [set(r) for r in HX]
    cands = [set()]
    cands.extend(rows)
    for r in rows[:32]:
        cands.append(set(range(n)) - r)
    for i in range(min(len(rows), 24)):
        for j in range(i + 1, min(len(rows), 24)):
            cands.append(rows[i] | rows[j])
    seen = []
    for c in cands:
        s = sorted(c)
        if s not in seen:
            seen.append(s)
    return seen[:400]


def _pair_candidates(HX, HZ, n, limit=64):
    """Return matchings to try.

    Built from the qubit graph (two qubits sharing a Z-check): a greedy maximal
    matching plus the empty matching, and single pairs.
    """
    adj = {q: set() for q in range(n)}
    for row in HZ:
        r = sorted(row)
        for i in range(len(r)):
            for j in range(i + 1, len(r)):
                adj[r[i]].add(r[j])
                adj[r[j]].add(r[i])
    used = set()
    pairs = []
    for q in range(n):
        if q in used:
            continue
        for w in sorted(adj[q]):
            if w not in used and w != q:
                pairs.append([q, w])
                used.add(q)
                used.add(w)
                break
    out = [[]]
    if pairs:
        out.append(pairs[:limit])
        # single pairs, the cheapest nontrivial case
        out.extend([[p] for p in pairs[:limit]])
    return out


def _verify_claim(doc, claim):
    """Return whether the trusted verifier accepts this single gate claim (basis-free)."""
    trial = copy.deepcopy(doc)
    trial.pop("transversal_gates", None)
    if isinstance(trial.get("circuit"), dict):
        trial["circuit"] = {k: v for k, v in trial["circuit"].items() if k not in ("gates", "logicals")}
    trial["schema_version"] = "0.8"
    trial["transversal_gates"] = {"gates": [claim]}
    hx = qv._matrix(trial["checks"]["X"], trial["n"])
    hz = qv._matrix(trial["checks"]["Z"], trial["n"])
    try:
        checks, _ = tg.verify_gates(trial, hx, hz)
    except Exception:
        return False
    ok = [c for c in checks if c[0].startswith("gate_")]
    return bool(ok) and all(c[1] for c in ok)


def _match_screen(HX, HZ, n):
    """Return ``fails(clifford, support, pairs)``: True only for a layer that cannot be a logical gate.

    These are the two conditions ``verify/transversal_gates.py`` puts on a bare
    `match` layer, on int bitsets: for every check row ``a`` of the side the
    layer moves (X for "S", Z for "SHS"), with P the matching,

        |a & support| + 2 #(pairs inside a) == 0 (mod 4), and
        (a & support) ^ P a lies in the row space of the other side.

    The verifier takes milliseconds per layer and the search tries tens of
    thousands, nearly all of which fail the first condition on an early row.
    This only discards: a layer that passes still goes to the verifier, which
    alone decides (it also refuses a layer that acts trivially).
    """
    x_rows, z_rows = ([sum(1 << q for q in r) for r in rows] for rows in (HX, HZ))

    def echelon(rows):
        piv = {}
        for row in rows:
            r = reduce_row(piv, row)
            if r:
                piv[r.bit_length()] = r
        return piv

    def reduce_row(piv, r):
        # clear the leading bit until no pivot matches it; 0 iff r is in the span
        while r and r.bit_length() in piv:
            r ^= piv[r.bit_length()]
        return r

    sides = {"S": (x_rows, echelon(z_rows)), "SHS": (z_rows, echelon(x_rows))}

    def fails(clifford, support, pairs):
        rows, other = sides[clifford]
        s = sum(1 << q for q in support)
        images = []
        for a in rows:
            image, count = a & s, (a & s).bit_count()
            for i, j in pairs:
                in_i, in_j = (a >> i) & 1, (a >> j) & 1
                image ^= (in_i << j) | (in_j << i)
                count += 2 * (in_i & in_j)
            if count % 4:
                return True
            images.append(image)
        return any(reduce_row(other, image) for image in images)

    return fails


def find_match(doc, max_seconds=25.0):
    """Return a nontrivial `match` claim (clifford, support, pairs), or None."""
    HX, HZ, n = _incidence(doc)
    if n > 256:
        return None
    started = time.time()
    fails = _match_screen(HX, HZ, n)
    supports, matchings = _s_support_candidates(HX, HZ, n), _pair_candidates(HX, HZ, n)
    for clifford, support, pairs in itertools.product(("S", "SHS"), supports, matchings):
        if time.time() - started > max_seconds:
            return None
        if not support and not pairs:
            continue
        if fails(clifford, support, pairs):
            continue
        claim = {"gate": "match", "clifford": clifford, "support": support, "pairs": pairs}
        if _verify_claim(doc, claim):
            return claim
    return None


def _signed_union_candidates(HX, HZ, n):
    """Return union supports ``s = support_a | support_b`` worth trying for `signed_s`.

    The layer is `XS` on `support_a` and `XS^dagger` on `support_b`; its union
    `s` must meet every Z check evenly (`s` in ker(H_Z)) and, for every X check
    row `a`, the masked row ``a & s`` must lie in rowspace(H_Z). Candidates come
    from the check structure: the full qubit set (the case where the X checks
    are Z-stabilizers, e.g. a self-dual code), single X checks and their
    complements, unions of two X checks, and single Z checks and complements.
    """
    xr = [set(r) for r in HX]
    zr = [set(r) for r in HZ]
    full = set(range(n))
    cands = [full]
    cands.extend(xr)
    cands.extend(full - r for r in xr[:32])
    for i in range(min(len(xr), 24)):
        for j in range(i + 1, min(len(xr), 24)):
            cands.append(xr[i] | xr[j])
    cands.extend(zr[:32])
    cands.extend(full - r for r in zr[:32])
    seen, out = set(), []
    for c in cands:
        key = frozenset(c)
        if key and key not in seen:
            seen.add(key)
            out.append(sorted(c))
    return out[:400]


def _gf2_solve(rows, rhs):
    """Return a particular GF(2) solution (int bitmask over the variables), or None.

    ``rows`` is a list of int masks (bit i = coefficient of variable i), ``rhs``
    a list of 0/1. Returns the solution with every free variable set to 0, or
    None when the system is inconsistent. ``_gf2_nullspace`` gives the free
    directions.
    """
    piv = {}
    for r, b in zip(rows, rhs):
        cr, cb = r, b
        while cr:
            p = cr.bit_length() - 1
            if p in piv:
                pr, pb = piv[p]
                cr ^= pr
                cb ^= pb
            else:
                piv[p] = (cr, cb)
                break
        else:
            if cb:
                return None
    sol = 0
    for p in sorted(piv):
        pr, pb = piv[p]
        if pb ^ ((pr & sol).bit_count() & 1):
            sol |= 1 << p
    return sol


def _gf2_nullspace(rows, nvars):
    """Return a basis (list of int masks) of the null space of the GF(2) system ``rows``."""
    piv = {}
    for r in rows:
        cr = r
        while cr:
            p = cr.bit_length() - 1
            if p in piv:
                cr ^= piv[p]
            else:
                piv[p] = cr
                break
    free = [q for q in range(nvars) if q not in piv]
    basis = []
    for f in free:
        v = 1 << f
        for p, pr in piv.items():
            if (pr >> f) & 1:
                v |= 1 << p
        basis.append(v)
    return basis


def _signed_split_candidates(s, sol, nulls, limit=64):
    """`support_b` subsets of `s` to try, from a particular solution and its null space."""
    out = []
    if sol is not None:
        out.append(sol)
        for v in nulls[:limit]:
            out.append(sol ^ v)
    # structured splits, the natural 3/3 and interleaved cases
    m = len(s)
    out.append(sum(1 << i for i in range(m // 2, m)))  # second half
    out.append(sum(1 << i for i in range(1, m, 2)))  # odd positions
    return out[:limit]


def find_signed_s(doc, max_seconds=25.0):
    """Return a nontrivial `signed_s` claim (support_a, support_b), or None."""
    HX, HZ, n = _incidence(doc)
    if n > 256:
        return None
    started = time.time()
    xrows = [frozenset(r) for r in HX]
    zrows = [frozenset(r) for r in HZ]
    for s in _signed_union_candidates(HX, HZ, n):
        if time.time() - started > max_seconds:
            return None
        ss = set(s)
        if any(len(b & ss) % 2 for b in zrows):
            continue
        widths = [len(a & ss) for a in xrows]
        if any(w % 2 for w in widths):
            continue
        idx = {q: i for i, q in enumerate(s)}
        rows = []
        for a, w in zip(xrows, widths):
            mask = 0
            for q in a & ss:
                mask |= 1 << idx[q]
            rows.append(mask)
        rhs = [(w // 2) & 1 for w in widths]
        sol = _gf2_solve(rows, rhs)
        if sol is None:
            continue
        nulls = _gf2_nullspace(rows, len(s))
        for bmask in _signed_split_candidates(s, sol, nulls):
            if bmask == 0 or bmask == (1 << len(s)) - 1:
                # A = s (or B = s): the uniform S / S^dagger layer, a separate claim type
                continue
            bset = {s[i] for i in range(len(s)) if (bmask >> i) & 1}
            aset = ss - bset
            if not aset and not bset:
                continue
            claim = {"gate": "signed_s", "support_a": sorted(aset), "support_b": sorted(bset)}
            if _verify_claim(doc, claim):
                return claim
    return None


def discover(slug, root=ROOT, kinds=("permutation", "match", "signed_s"), max_seconds=25.0):
    """Search one entry; returns a record dict."""
    path = os.path.join(root, "codes", f"{slug}.json")
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    out = {"slug": slug, "n": doc.get("n"), "k": doc.get("k"), "found": {}}
    if doc.get("code_type", "CSS") != "CSS" or "S" in (doc.get("checks") or {}):
        out["skipped"] = "not a CSS entry"
        return out
    if "permutation" in kinds:
        for p in permutation_candidates(doc, max_seconds=max_seconds):
            if _verify_claim(doc, {"gate": "permutation", "permutation": p}):
                out["found"]["permutation"] = p
                break
    if "match" in kinds:
        m = find_match(doc, max_seconds=max_seconds)
        if m is not None:
            out["found"]["match"] = m
    if "signed_s" in kinds:
        s = find_signed_s(doc, max_seconds=max_seconds)
        if s is not None:
            out["found"]["signed_s"] = s
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("slugs", nargs="*", help="entries to search")
    ap.add_argument("--records", action="store_true", help="search the board's cell records with a circuit tier")
    ap.add_argument(
        "--include-circuitless", action="store_true", help="with --records, also entries without a circuit tier"
    )
    ap.add_argument("--kind", action="append", choices=["permutation", "match", "signed_s"], default=None)
    ap.add_argument("--limit", type=int, default=None, help="stop after this many entries")
    ap.add_argument("--max-seconds", type=float, default=25.0)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)

    kinds = tuple(a.kind) if a.kind else ("permutation", "match", "signed_s")
    if a.records:
        slugs = sorted(gate_changed.board_record_slugs(ROOT))
        if not a.include_circuitless:
            keep = []
            for s in slugs:
                try:
                    with open(os.path.join(ROOT, "codes", f"{s}.json"), encoding="utf-8") as f:
                        d = json.load(f)
                except (OSError, ValueError):
                    continue
                if isinstance(d.get("circuit"), dict):
                    keep.append(s)
            slugs = keep
    else:
        slugs = a.slugs
    if a.limit:
        slugs = slugs[: a.limit]

    rows = []
    for slug in slugs:
        r = discover(slug, kinds=kinds, max_seconds=a.max_seconds)
        rows.append(r)
        if r.get("found"):
            print(f"{slug}: found {', '.join(r['found'])}")
        else:
            print(f"{slug}: none")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1)
            f.write("\n")
    found = sum(bool(r.get("found")) for r in rows)
    print(f"searched {len(rows)} entries, {found} with a finding")
    return 0


if __name__ == "__main__":
    sys.exit(main())
