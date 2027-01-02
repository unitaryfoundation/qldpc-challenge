#!/usr/bin/env python3
r"""Exact distances from Distcert (arXiv:2612.45820) at the solver tier, CSS entries only.

Distcert proves d >= L by branch and bound and writes the proof as a
certificate, which its own checker replays before the bound is reported. This
module asks it the question ``tropidist_certify.py`` asks, in the same
certificate shape, and re-checks every vector with the board's validators.

Trust: the checker shares no code with the search, so a bound rests on the
checker alone. ``verify/check_certs.py`` cannot replay these certificates, so
the level recorded is "solver", as for tropidist and QEDist.

    uv run python research/certs/distcert_certify.py codes/<slug>.json --distcert /path/to/venv \
        [--tlim 600] [--json] [--certificates DIR] [--allow-unpinned]

When both sides claim the same distance, one whole-code run covers both (an
X-Z duality the tool verifies then halves the work); otherwise each side is
run at its own claim. ``--tlim`` is the search time per side.

``--certificates DIR`` keeps each entry's streams in ``DIR/<slug>/``, with a
side's own run in ``X/`` or ``Z/`` under it, and beside them ``duality.json``
when the tool proved sector X alone under a verified X-Z duality: replaying
those streams with ``distcert.verify_certificates`` needs that permutation.
Streams can reach gigabytes on hard codes.

A build other than ``distcert.PIN`` is refused unless ``--allow-unpinned`` is
given, so that a solver-level record comes from the build that was evaluated;
the record names the commit that ran either way.
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "verify"))
sys.path.insert(0, os.path.join(ROOT, "research", "kit"))
import distcert as DC  # noqa: E402
import gf2  # noqa: E402
import heuristic_distance as HD  # noqa: E402

LEVEL = "solver"
VERIFICATION_NOTE = (
    "Distcert's lower bound is a branch-and-bound certificate replayed by the tool's own checker, which shares no "
    "code with its search; verify/check_certs.py does not replay it, so this is a solver verdict. Vectors were "
    "re-verified by verify/heuristic_distance.py"
)


def side_block(side, claim, rec, *, tlim):
    """Fold one record into a certificate side block: UNSAT, SAT (the claim is refuted) or TIMEOUT."""
    lower, logical = rec.get("lower"), rec.get("logical")
    blk = {"value": int(claim), "secs": round(float(rec.get("seconds") or 0.0), 1)}
    if logical and logical[0] == side and len(logical[1]) < claim:
        weight = len(logical[1])
        blk.update(
            exact=False, status="SAT", witness=sorted(logical[1]), note=f"REFUTED: logical of weight {weight} exists"
        )
    elif lower is not None and lower > claim:
        raise DC.DistcertError(f"{side} side: the tool proved d >= {lower} against a witness of weight {claim}")
    elif lower is not None and lower == claim:
        blk.update(exact=True, status="UNSAT", note=f"no logical < {claim} exists")
    else:
        proved = f"lower bound {lower}" if lower else "nothing proved"
        why = "killed at the wrapper's deadline" if rec.get("status") == "killed" else f"after {tlim:g} s"
        blk.update(exact=False, status="TIMEOUT", lower_bound=lower or None, note=f"{proved}, {why}")
    return blk


def certify(doc, *, python, tlim=600, seed=0, certificate_dir=None, runner=None, allow_unpinned=False):
    """Certify an entry's claimed distance; return the record ``tropidist_certify.certify`` would.

    Raises DistcertError when the installed build is not ``DC.PIN``, unless
    ``allow_unpinned``.
    """
    run = runner or DC.run
    if python is not None and not allow_unpinned:
        problem = DC.pin_problem(python)
        if problem:
            raise DC.DistcertError(problem + " (or pass --allow-unpinned)")
    Hx, Hz = DC.check_matrices(doc)
    dist, n = doc["distance"], doc["n"]
    d = int(dist["d"])
    claims = {s: int((dist.get(s) or {}).get("value", d)) for s in ("X", "Z")}
    for s, c in claims.items():
        w = (dist.get(s) or {}).get("witness")
        if w is not None and (len(w) != c or not DC.is_logical(doc, s, w)):
            raise ValueError(f"{s} side: the entry's own witness does not support its claim of {c}")
    out = {
        "name": doc.get("name"),
        "d": d,
        "solver": DC.solver_string(python),
        "encoding": "css-sides",
        "tlim_per_solve": tlim,
        "logical_classes": int(
            n - gf2.rank(HD._matrix(doc["checks"]["X"], n)) - gf2.rank(HD._matrix(doc["checks"]["Z"], n))
        ),
        "sides": {},
    }
    if claims["X"] == claims["Z"]:
        rec = run(doc, "lower", python=python, tlim=2 * tlim, target=d, seed=seed, certificate_dir=certificate_dir)
        recs = {"X": rec, "Z": rec}
    else:
        recs = {}
        for s, c in claims.items():
            cdir = os.path.join(certificate_dir, s) if certificate_dir else None
            recs[s] = run(doc, "lower", python=python, tlim=tlim, side=s, target=c, seed=seed, certificate_dir=cdir)
    for s, c in claims.items():
        out["sides"][s] = side_block(s, c, recs[s], tlim=tlim)
    out["d_exact"] = all(b["exact"] for b in out["sides"].values())
    out["verification"] = {"level": LEVEL, "note": VERIFICATION_NOTE}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path", help="codes/<slug>.json")
    ap.add_argument(
        "--distcert", default=None, help=f"the venv or Python that has Distcert (default: ${DC.ENV_PYTHON})"
    )
    ap.add_argument("--tlim", type=float, default=600, help="search seconds per side (default 600)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument(
        "--certificates", default=None, metavar="DIR", help="keep each entry's certificate streams in DIR/<slug>/"
    )
    ap.add_argument("--allow-unpinned", action="store_true", help="run a Distcert build other than the evaluated one")
    ap.add_argument("--json", action="store_true", help="print the record instead of a summary line")
    a = ap.parse_args(argv)
    with open(a.path, encoding="utf-8") as f:
        doc = json.load(f)
    slug = os.path.splitext(os.path.basename(a.path))[0]
    try:
        python = DC.find_python(a.distcert)
        cdir = os.path.join(a.certificates, slug) if a.certificates else None
        out = certify(
            doc, python=python, tlim=a.tlim, seed=a.seed, certificate_dir=cdir, allow_unpinned=a.allow_unpinned
        )
    except (ValueError, DC.DistcertError) as e:
        print(f"{slug}: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(out, indent=1, sort_keys=True))
    else:
        bits = [f"{s} {b['status']} {b['secs']} s ({b['note']})" for s, b in out["sides"].items()]
        print(f"{slug}: d_exact={out['d_exact']} " + "; ".join(bits))
    return 0 if out["d_exact"] else 1


if __name__ == "__main__":
    sys.exit(main())
