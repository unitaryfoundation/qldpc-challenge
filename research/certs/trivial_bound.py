#!/usr/bin/env python3
"""Mint the trivial lower bound d >= 2 from exact linear algebra (issue #7632).

A weight-1 logical operator either exists or it does not, and deciding which
is a rank computation. For a CSS code an X on qubit i commutes with every Z
check exactly when column i of H_Z is zero, and it is a logical when it is
also outside the row space of H_X; the Z side is symmetric. For a stabilizer
code the three single-qubit Paulis on each qubit are tested against the
symplectic generator matrix the same way: commuting with every generator and
not in the group. When no such operator exists, d >= 2 is proved, and this
module writes that as the certificate PRs #7628 and #7630 committed by hand
for the backlog: partial (``d_exact`` false, ``d_lower`` 2, one UNSAT rung at
W = 1 per side) for an entry claiming d > 2, exact when the entry claims
d = 2, the single Pauli-weight side ``P`` for a stabilizer entry, and bound to
the entry's matrices by ``checks_sha256`` so a later correction of the claim
keeps it. When a weight-1 logical does exist on an entry that claims d > 1,
the claim is wrong, not the bound: nothing is minted and the operator is
reported as a contradiction.

    uv run python research/certs/trivial_bound.py --only-missing           # the d > 1 entries with no honored bound
    uv run python research/certs/trivial_bound.py --only-missing --write   # mint their certificates
    uv run python research/certs/trivial_bound.py 72-12-6 --write          # one entry

Exit codes: 0 when every selected entry was minted or already covered, 3 when
a contradiction was found (a d > 1 entry with a weight-1 logical), 1 when an
entry could not be read. ``verify/check_certs.py`` is the judge of what was
written; this module only produces what that checker accepts.
"""

import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if os.path.join(ROOT, "verify") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "verify"))

import gf2  # noqa: E402
import qldpc_verify as V  # noqa: E402

CODES = os.path.join(ROOT, "codes")
CERTS = os.path.join(ROOT, "certs")
TRIVIAL_SOLVER = "linear algebra (weight-one logical check)"
NOTE_CSS = "Proved d >= 2 by exact linear algebra: no weight-1 logical exists on either side."
NOTE_STAB = "Proved d >= 2 by exact linear algebra: no single-qubit Pauli operator is a logical."
EXIT_CONTRADICTION = 3


class Contradiction(ValueError):
    """A weight-1 logical exists on an entry that claims d > 1: the claim is wrong, nothing is minted."""

    def __init__(self, finding):
        self.finding = finding
        super().__init__(describe(finding))


def describe(finding):
    if finding[0] == "P":
        return f"{finding[2]} on qubit {finding[1]} is a logical operator of weight 1"
    return f"{finding[0]} on qubit {finding[1]} is a logical operator of weight 1"


def is_stabilizer(doc):
    return doc.get("code_type") == "stabilizer" or ("S" in doc["checks"] and "X" not in doc["checks"])


def css_matrices(doc):
    n = doc["n"]
    return V._matrix(doc["checks"]["X"], n), V._matrix(doc["checks"]["Z"], n)


def weight_one_logical(doc):
    """Return a weight-1 logical operator of the entry, or None when none exists.

    ``("X", i)`` or ``("Z", i)`` for a CSS entry: the Pauli on qubit i of that
    type commutes with the other side's checks and is not a stabilizer.
    ``("P", i, "X" | "Y" | "Z")`` for a stabilizer entry. The search is exact:
    a column test for commutation and a GF(2) row-space test for membership,
    so None is the theorem d >= 2.
    """
    n = int(doc["n"])
    if is_stabilizer(doc):
        A, B = V.stabilizer_matrices(doc)
        S = np.concatenate([A, B], axis=1).astype(np.int8)
        for i in range(n):
            for name, (xi, zi) in (("X", (1, 0)), ("Z", (0, 1)), ("Y", (1, 1))):
                x = np.zeros(n, dtype=np.int8)
                z = np.zeros(n, dtype=np.int8)
                x[i], z[i] = xi, zi
                if V.symplectic_commutes(x, z, A, B) and not gf2.in_rowspace(np.concatenate([x, z]), S):
                    return ("P", i, name)
        return None
    HX, HZ = css_matrices(doc)
    for side, other, own in (("X", HZ, HX), ("Z", HX, HZ)):
        # X_i commutes with every Z check iff column i of H_Z is zero.
        free = np.flatnonzero(~other.any(axis=0)) if other.shape[0] else np.arange(n)
        for i in free:
            e = np.zeros(n, dtype=np.int8)
            e[i] = 1
            if own.shape[0] == 0 or not gf2.in_rowspace(e, own):
                return (side, int(i))
    return None


def trivial_certificate(doc):
    """Return the certificate proving d >= 2 for ``doc``, in the shape of PRs #7628 and #7630.

    Raises :class:`Contradiction` when a weight-1 logical exists and the entry
    claims d > 1, and ``ValueError`` for an entry claiming d = 1, whose exact
    certificate is its own weight-1 witness and not a lower bound.
    """
    dist = doc["distance"]
    d = int(dist["d"])
    if d < 2:
        raise ValueError("an entry claiming d = 1 is certified exact by its witness, not by a lower bound")
    found = weight_one_logical(doc)
    if found is not None:
        raise Contradiction(found)
    stab = is_stabilizer(doc)
    names = ("P",) if stab else ("X", "Z")
    sides = {}
    for s in names:
        value = (dist.get(s) or {}).get("value") if isinstance(dist.get(s), dict) else None
        value = int(value) if isinstance(value, int) else d
        if d == 2 and value == 2:
            sides[s] = {"value": 2, "exact": True, "status": "UNSAT", "proved_min": 2}
        else:
            sides[s] = {
                "value": value,
                "exact": False,
                "status": "UNSAT",
                "proved_min": 2,
                "ladder": [{"W": 1, "status": "UNSAT"}],
            }
    n, k = doc["n"], doc["k"]
    return {
        "name": doc.get("name") or f"[[{n},{k},{d}]]",
        "d": d,
        "d_exact": d == 2,
        "d_lower": 2,
        "solver": TRIVIAL_SOLVER,
        "sides": sides,
        "verification": {
            "level": "solver",
            "note": NOTE_STAB if stab else NOTE_CSS,
            "checks_sha256": V.checks_sha256(doc),
        },
    }


def honored_bound(cert, doc):
    """Return the lower bound a certificate earns for ``doc``, or None.

    This mirrors the overall bound of ``site/build.cert_lower_bounds`` and the
    binding rules of ``verify/check_certs.py`` without importing the site
    builder: an exact certificate counts when its d and side values agree
    with the entry; a partial one when ``d_lower`` is an integer of at least
    2 below or at the claim, its sides are the entry's, and its
    ``checks_sha256`` is the entry's. Neither module exposes this as a
    function, so the rule is restated here and tested against the site's.
    """
    if not isinstance(cert, dict):
        return None
    dist = doc["distance"]
    d = int(dist["d"])
    names = ("P",) if is_stabilizer(doc) else ("X", "Z")
    sides = cert.get("sides") or {}
    if cert.get("d_exact"):
        if cert.get("d") is not None and cert["d"] != d:
            return None
        for s in ("X", "Z", "P"):
            cv = (sides.get(s) or {}).get("value")
            dv = (dist.get(s) or {}).get("value") if isinstance(dist.get(s), dict) else None
            if cv is not None and dv is not None and cv != dv:
                return None
        return d
    lb = cert.get("d_lower")
    if not isinstance(lb, int) or lb < 2 or lb > d:
        return None
    if set(sides) != set(names):
        return None
    if (cert.get("verification") or {}).get("checks_sha256") != V.checks_sha256(doc):
        return None
    return lb


def bound_source(cert, bound):
    """Classify how an entry is bounded: ``exact``, ``trivial``, ``solver``, or ``none``."""
    if bound is None:
        return "none"
    if cert.get("d_exact") and cert.get("solver") != TRIVIAL_SOLVER:
        return "exact"
    return "trivial" if cert.get("solver") == TRIVIAL_SOLVER else "solver"


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def coverage(codes_dir=CODES, certs_dir=CERTS, slugs=None):
    """Return one row per entry: slug, d, code_type, the honored bound, and its source."""
    names = (
        sorted(slugs) if slugs else sorted(os.path.splitext(p)[0] for p in os.listdir(codes_dir) if p.endswith(".json"))
    )
    rows = []
    for slug in names:
        try:
            doc = read_json(os.path.join(codes_dir, f"{slug}.json"))
        except (OSError, ValueError) as e:
            rows.append({"slug": slug, "error": f"{type(e).__name__}: {e}"})
            continue
        cert_path = os.path.join(certs_dir, f"{slug}.json")
        cert = None
        if os.path.isfile(cert_path):
            try:
                cert = read_json(cert_path)
            except (OSError, ValueError):
                cert = None
        bound = honored_bound(cert, doc) if cert else None
        rows.append(
            {
                "slug": slug,
                "d": int(doc["distance"]["d"]),
                "code_type": "stabilizer" if is_stabilizer(doc) else "CSS",
                "bound": bound,
                "source": bound_source(cert or {}, bound),
                "has_cert": cert is not None,
                "doc": doc,
            }
        )
    return rows


def write_certificate(cert, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cert, f, indent=1, sort_keys=True)
        f.write("\n")
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("slugs", nargs="*", help="entries to mint for (default: every entry with d > 1)")
    ap.add_argument("--codes", default=CODES)
    ap.add_argument("--certs", default=CERTS)
    ap.add_argument("--only-missing", action="store_true", help="only entries with no honored bound of at least 2")
    ap.add_argument(
        "--write", action="store_true", help="write the certificates; without it, list what would be minted"
    )
    ap.add_argument("--json", action="store_true", help="print the rows as JSON instead of a table")
    a = ap.parse_args(argv)
    rows = coverage(a.codes, a.certs, a.slugs or None)
    out, rc = [], 0
    counts = {"covered": 0, "minted": 0, "would_mint": 0, "contradiction": 0, "d1": 0, "error": 0, "kept": 0}
    for row in rows:
        if "error" in row:
            counts["error"] += 1
            rc = max(rc, 1)
            out.append({"slug": row["slug"], "status": "error", "detail": row["error"]})
            continue
        if row["d"] < 2:
            counts["d1"] += 1
            if a.slugs:
                out.append(
                    {"slug": row["slug"], "status": "d1", "detail": "d = 1 is exact by its witness, not a lower bound"}
                )
            continue
        if a.only_missing and row["bound"] is not None:
            counts["covered"] += 1
            continue
        if row["has_cert"] and not a.slugs and row["bound"] is None:
            # a certificate exists but is not honored (stale binding or claim): say so and leave it
            counts["kept"] += 1
            out.append(
                {"slug": row["slug"], "status": "kept", "detail": "an unhonored certificate exists; not replaced"}
            )
            continue
        try:
            cert = trivial_certificate(row["doc"])
        except Contradiction as c:
            counts["contradiction"] += 1
            rc = max(rc, EXIT_CONTRADICTION)
            out.append({"slug": row["slug"], "status": "contradiction", "detail": str(c)})
            continue
        if a.write:
            path = write_certificate(cert, os.path.join(a.certs, f"{row['slug']}.json"))
            counts["minted"] += 1
            out.append({"slug": row["slug"], "status": "minted", "detail": path, "exact": cert["d_exact"]})
        else:
            counts["would_mint"] += 1
            out.append(
                {"slug": row["slug"], "status": "would-mint", "detail": "exact" if cert["d_exact"] else "d_lower 2"}
            )
    if a.json:
        print(json.dumps({"rows": out, "counts": counts}, indent=1, sort_keys=True))
    else:
        for r in out:
            print(f"{r['slug']:20s} {r['status']:14s} {r['detail']}")
        print(
            f"{len(rows)} entries read: {counts['covered']} already bounded, {counts['would_mint']} would mint, "
            f"{counts['minted']} minted, {counts['kept']} with an unhonored certificate kept, "
            f"{counts['contradiction']} contradictions, {counts['d1']} at d = 1, {counts['error']} unreadable"
        )
    return rc


if __name__ == "__main__":
    sys.exit(main())
