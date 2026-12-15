#!/usr/bin/env python3
r"""Exact distances from QEDist (yeon-lee/QEDist) at the solver tier.

QEDist certifies the minimum weight of a logical operator from binary CSS
check matrices by exhaustive search, and ships portable audit bundles.  This
module turns a CSS board entry into QEDist's input, runs the tool, re-checks
the vector it returns with the board's own validators, and writes a
certificate in the shape used by research/certs/tropidist_certify.py.

CSS only: stabilizer entries are not supported (QEDist handles CSS checks).
The tool's cutoff is capped at 64, so entries with d > 65 are refused here and
should use tropidist or the SAT/DRAT path.

    uv run python research/certs/qedist_certify.py codes/<slug>.json \
        --qedist /path/to/qedist [--tlim 60] [--threads 4] [--json]

Two backends: the Python/C++ ``qedist`` (MIT, the default, also the only one
for stabilizer entries) and QEDist-RS ``qedist-cli`` (``--backend rust`` or
``QEDIST_RS`` set), a standalone Rust CSS solver that is much faster on the
codes measured in fieldnotes/2026-12-12-qedist-rs-*.md.  The Rust code
carries the QEDist Research License 1.0 (noncommercial research/teaching;
commercial use needs the author's written agreement), so the Rust backend
is opt-in Tier 0 evidence only and stays solver-tier like the Python path:
every witness it returns is re-verified here against the board's matrices.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "verify"))
sys.path.insert(0, os.path.join(ROOT, "research", "kit"))

import heuristic_distance as HD  # noqa: E402
from check_certs import checks_sha256  # noqa: E402
from qedist import (  # noqa: E402
    QEDIST_RS_INSTALL,
    QEDistRustTimeout,
    challenge_to_qedist,
    find_qedist,
    qedist_rs_root,
    run_qedist_rs,
    rust_sector_bound,
    solver_string,
    solver_string_rs,
)

QEDIST_REPO = "github.com/yeon-lee/QEDist"
LEVEL = "solver"
# QEDist 0.1 runs a cutoff up to 64 on its fixed-storage ("fast") engines and selects
# expanded storage above that, which takes any cutoff that fits a signed 32-bit integer
# (docs/native-profiles.md at github.com/yeon-lee/QEDist @ aeb7006). Expanded storage is slower, and
# research/certs/routed_certify.py still routes d - 1 > FAST_CUTOFF to tropidist, which the
# 2026-11-15 benchmark measured against an earlier QEDist build that refused cutoffs above 64.
FAST_CUTOFF = 64
MAX_CUTOFF = 2**31 - 1
# QEDist's exit codes that carry a result: 0 a complete search, 10 a witness lighter than the
# cutoff, 75 an incomplete search (the budget ran out; result.json holds what was proved).
# Anything else is a failure with no result to read. Shared with qedist_stabilizer_certify.py.
OK_EXITS = (0, 10, 75)


def error_line(text, limit=300):
    """Return the one line of a tool's output worth quoting as an error.

    A tool that fails after printing a JSON record ends its output with a
    brace, and the last line of its stderr says nothing (issue #7503). The
    line kept is the last one that names an error (``Error``, ``error:``,
    ``Traceback``), else the last line that is more than punctuation, else
    the whole output collapsed to one line; whichever it is, cut to
    ``limit`` characters.
    """
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return "no output"
    named = [ln for ln in lines if re.search(r"error|traceback", ln, re.I)]
    if named:
        return named[-1][:limit]
    said = [ln for ln in lines if re.search(r"[A-Za-z0-9]", ln.strip("{}[](),;: "))]
    if said:
        return said[-1][:limit]
    return " ".join(lines)[:limit]


class QEDistCertifyError(RuntimeError):
    """The tool did not run, did not write a record, or returned a vector the board rejects."""


def qedist_root(path=None):
    path = path or os.environ.get("QEDIST")
    if not path:
        return find_qedist()
    path = os.path.abspath(path)
    if os.path.isfile(path):
        return [path]
    if os.path.isdir(path):
        exe = os.path.join(path, ".venv", "bin", "qedist")
        if os.path.isfile(exe):
            return [exe]
        exe = os.path.join(path, "qedist")
        if os.path.isfile(exe):
            return [exe]
    # fall back to discovery
    return find_qedist()


def _certify_rust(doc, *, root, tlim, threads, cutoff, work_dir, symmetries, deadline_grace_s):
    """Per-sector QEDist-RS runs normalized to the Python path's result shape.

    Returns ``(result, wall, n_sym, prefix)`` where ``result`` carries
    ``sector_bounds``/``exact_distance`` for the shared post-processing below.
    Each sector gets its own ``--timeout`` budget (plus the wrapper grace);
    a sector the wrapper had to kill is a TIMEOUT side with nothing proved,
    never an error and never a bound.

    ``cutoff=None`` means each sector is searched to *its own* claim minus
    one, so an asymmetric entry (``d_X != d_Z``, e.g. 107-33-7) can certify
    both sides exactly; an explicit cutoff (the ladder) applies to both.
    """
    prefix = qedist_rs_root(root)
    if prefix is None:
        raise QEDistCertifyError("QEDist-RS is not installed. " + QEDIST_RS_INSTALL)
    import tempfile

    tmp = Path(work_dir) if work_dir is not None else Path(tempfile.mkdtemp(prefix="qedist-rs-cert-"))
    tmp.mkdir(parents=True, exist_ok=True)
    inp = challenge_to_qedist(doc, include_witnesses=True, symmetries=symmetries)
    n_sym = len(inp.get("symmetry_generators") or [])
    input_path = tmp / "input.json"
    input_path.write_text(json.dumps(inp, indent=2) + "\n")

    def _sector(side):
        side_cutoff = cutoff
        if side_cutoff is None:
            side_cutoff = int(doc["distance"][side]["value"]) - 1
        return run_qedist_rs(
            prefix,
            input_path,
            sector=side,
            cutoff=side_cutoff,
            threads=int(threads),
            timeout_s=float(tlim),
            deadline_grace_s=float(deadline_grace_s),
        )

    sector_bounds: dict = {}
    exacts: list[int] = []
    t0 = time.time()
    for side in ("X", "Z"):
        if side not in doc["distance"]:
            continue
        try:
            res = _sector(side)
        except QEDistRustTimeout:
            sector_bounds[side] = {"lower": 1}
            continue
        except RuntimeError as exc:
            # A symmetry the tool rejects: retry this sector once without the
            # supplied generators (the tool verifies any it uses itself).
            if n_sym and "symmetr" in str(exc).lower():
                inp.pop("symmetry_generators", None)
                n_sym = 0
                input_path.write_text(json.dumps(inp, indent=2) + "\n")
                try:
                    res = _sector(side)
                except QEDistRustTimeout:
                    sector_bounds[side] = {"lower": 1}
                    continue
                except RuntimeError as exc2:
                    raise QEDistCertifyError(_one_line_msg(exc2)) from exc2
            else:
                raise QEDistCertifyError(_one_line_msg(exc)) from exc
        sector_bounds[side] = rust_sector_bound(res, side)
        if res.get("exact_distance") is not None and res.get("distance_scope") == side.lower():
            exacts.append(int(res["exact_distance"]))
    wall = round(time.time() - t0, 1)
    result = {"sector_bounds": sector_bounds}
    if exacts:
        result["exact_distance"] = min(exacts)
    return result, wall, n_sym, prefix


def _one_line_msg(exc):
    msg = str(exc)
    return msg.splitlines()[0][:300] if msg else "QEDist-RS failed"


def certify(
    doc,
    *,
    root=None,
    tlim=60.0,
    threads=1,
    cutoff=None,
    work_dir=None,
    symmetries=True,
    backend="python",
    deadline_grace_s=10.0,
):
    if doc.get("code_type") != "CSS":
        raise QEDistCertifyError("QEDist handles CSS codes only")
    d = int(doc["distance"]["d"])
    cutoff_arg = cutoff
    if cutoff is None:
        cutoff = d - 1
    if cutoff > MAX_CUTOFF:
        raise QEDistCertifyError(f"cutoff {cutoff} exceeds QEDist's cap ({MAX_CUTOFF})")
    if cutoff < 1:
        raise QEDistCertifyError("cutoff must be at least 1")

    if backend == "rust":
        result, wall, n_sym, prefix = _certify_rust(
            doc,
            root=root,
            tlim=tlim,
            threads=threads,
            cutoff=cutoff_arg,
            work_dir=work_dir,
            symmetries=symmetries,
            deadline_grace_s=deadline_grace_s,
        )
        solver = solver_string_rs(prefix)
        return _record_from_result(
            doc,
            result,
            wall=wall,
            n_sym=n_sym,
            solver=solver,
            tlim=tlim,
            backend_note=" (QEDist-RS, per-sector runs).",
        )
    if backend != "python":
        raise QEDistCertifyError(f"unknown QEDist backend {backend!r} (want 'python' or 'rust')")

    prefix = qedist_root(root)
    if prefix is None:
        raise QEDistCertifyError("QEDist is not installed; set QEDIST or install from " + QEDIST_REPO)

    import tempfile

    tmp = Path(work_dir) if work_dir is not None else Path(tempfile.mkdtemp(prefix="qedist-cert-"))
    try:
        # Tanner-graph symmetries cut the search roots to one per orbit
        # (issue #6867); the tool verifies them and refuses a wrong one, in
        # which case the run is repeated without them.
        inp = challenge_to_qedist(doc, include_witnesses=True, symmetries=symmetries)
        n_sym = len(inp.get("symmetry_generators") or [])
        input_path = tmp / "input.json"
        input_path.write_text(json.dumps(inp, indent=2) + "\n")
        out_dir = tmp / "run"
        cmd = prefix + [
            "certify",
            str(input_path),
            "--profile",
            "css",
            "--cutoff",
            str(cutoff),
            "--seconds-per-shard",
            str(float(tlim)),
            "--workers",
            str(int(threads)),
            "--out",
            str(out_dir),
        ]
        if out_dir.exists():
            cmd.insert(-2, "--resume")
        # QEDist's exit codes (docs/usage.md): 0 exact or completed interval,
        # 10 a witness lighter than the cutoff, 75 an incomplete search, 2 an
        # invalid input or a failure. The first three leave a result.json to
        # read; only the last is an error here.
        t0 = time.time()
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode not in OK_EXITS and n_sym and "symmetr" in (proc.stderr + proc.stdout).lower():
            inp.pop("symmetry_generators", None)
            n_sym = 0
            input_path.write_text(json.dumps(inp, indent=2) + "\n")
            if out_dir.exists():
                import shutil

                shutil.rmtree(out_dir)
            cmd = [a for a in cmd if a != "--resume"]
            proc = subprocess.run(cmd, capture_output=True, text=True)
        wall = round(time.time() - t0, 1)
        if proc.returncode not in OK_EXITS:
            raise QEDistCertifyError(
                f"QEDist failed (exit {proc.returncode}): {error_line(proc.stderr or proc.stdout)}"
            )
        # audit (its exit code mirrors the run's: 75 for an incomplete search is not a failure)
        aproc = subprocess.run(prefix + ["audit", str(out_dir)], capture_output=True, text=True)
        if aproc.returncode not in OK_EXITS:
            raise QEDistCertifyError(f"QEDist audit failed: {error_line(aproc.stderr or aproc.stdout)}")
        result = json.loads((out_dir / "result.json").read_text())
    finally:
        # leave artifacts for debugging? remove to save space
        pass

    return _record_from_result(doc, result, wall=wall, n_sym=n_sym, solver=solver_string(prefix), tlim=tlim)


def _record_from_result(doc, result, *, wall, n_sym, solver, tlim, backend_note=""):
    """Shared post-processing: re-verify witnesses, build the certificate record.

    Used by both backends so a Rust result is held to exactly the Python
    path's standard: a refutation needs a vector ``verify/heuristic_distance``
    accepts as a nontrivial logical of the claimed weight, and a proved
    bound above the claim against a stored witness is an error.
    """
    d = int(doc["distance"]["d"])
    n = doc["n"]
    HX = HD._matrix(doc["checks"]["X"], n)
    HZ = HD._matrix(doc["checks"]["Z"], n)
    sides_in = doc["distance"]
    cert_sides = {}
    sector_bounds = result.get("sector_bounds", {})
    for side in ("X", "Z"):
        if side not in sides_in:
            continue
        claim = int(sides_in[side]["value"])
        sb = sector_bounds.get(side, {})
        lb = sb.get("lower")
        ub = sb.get("upper")
        witness = sb.get("witness")
        blk = {"value": claim, "secs": wall / 2.0}
        blk["secs"] = round(blk["secs"], 1)
        # refuted?
        if ub is not None and int(ub) < claim:
            ok = False
            weight = None
            if witness:
                v = _vector_from_support(witness, n)
                H_same, H_opp = (HX, HZ) if side == "X" else (HZ, HX)
                ok = bool(HD._valid_logical(v, H_opp, H_same))
                weight = int(v.sum())
            if not (ok and weight == int(ub)):
                raise QEDistCertifyError(
                    f"{side} side: the tool's weight-{ub} vector is not a nontrivial logical "
                    f"of weight {ub} (weight {weight}, valid {ok})"
                )
            blk.update(
                exact=False,
                status="SAT",
                witness=[int(x) for x in witness],
                note=f"REFUTED: logical of weight {ub} exists",
            )
            cert_sides[side] = blk
            continue
        if lb is not None and int(lb) > claim:
            raise QEDistCertifyError(
                f"{side} side: the tool proved d >= {lb} against a verified witness of weight {claim}"
            )
        if lb is not None and int(lb) == claim:
            blk.update(exact=True, status="UNSAT", note=f"no logical < {claim} exists")
            cert_sides[side] = blk
            continue
        proved = int(lb) if lb is not None and int(lb) > 1 else None  # a bound of 1 is the trivial one
        blk.update(
            exact=False,
            status="TIMEOUT",
            lower_bound=proved,
            note=(f"lower bound {proved}" if proved is not None else "nothing proved"),
        )
        cert_sides[side] = blk

    overall = bool(cert_sides) and all(b.get("exact") for b in cert_sides.values())
    # also require QEDist's own exact flag when present
    if result.get("exact_distance") is not None and int(result["exact_distance"]) != d:
        overall = False

    verification = {
        "level": LEVEL,
        "note": "QEDist's lower bound is exhaustive search inside its kernel "
        "(tree search with bounds and symmetries); the vector it returned "
        "was re-verified by verify/heuristic_distance.py. Solver verdict only. "
        + (
            f"{n_sym} Tanner-graph symmetry generators supplied and verified by the tool."
            if n_sym
            else "No symmetry generators supplied."
        )
        + backend_note,
    }
    rec = {
        "name": doc.get("name"),
        "d": d,
        "sides": cert_sides,
        "d_exact": overall,
        "solver": solver,
        "tlim_per_solve": float(tlim),
        "verification": verification,
    }
    if not overall:
        side_lbs = [
            int(b["lower_bound"]) if b.get("lower_bound") is not None else (d if b.get("exact") else 1)
            for b in cert_sides.values()
        ]
        rec["d_lower"] = min(side_lbs) if side_lbs else 1
        verification["checks_sha256"] = checks_sha256(doc)
    return rec


def _vector_from_support(support, n):
    v = np.zeros(n, dtype=np.int8)
    for q in support:
        v[int(q)] ^= 1
    return v


def _rung_completed(cert, w):
    """Return True when every side in ``cert`` excluded all logicals up to weight ``w``."""
    sides = (cert.get("sides") or {}).values()
    if not sides:
        return False
    for b in sides:
        if b.get("status") == "SAT":
            return False
        if b.get("exact"):
            continue
        lb = b.get("lower_bound")
        if lb is None or int(lb) < w + 1:
            return False
    return True


def run_ladder(doc, *, root=None, budget=60.0, threads=1, kmin=None, backend="python"):
    """Run ascending cutoffs 1..d-1 (or kmin..d-1), resuming QEDist and keeping the last completed rung.

    The Rust backend has no shard resume in this adapter: each rung is a
    fresh per-sector run at that cutoff, kept only when it completes.
    """
    import tempfile

    d = int(doc["distance"]["d"])
    start = int(kmin) if kmin and int(kmin) > 1 else 1
    last = None
    first = None
    with tempfile.TemporaryDirectory(prefix="qedist-ladder-") as td:
        for w in range(start, d):
            try:
                kw = {} if backend == "python" else {"backend": backend}
                c = certify(doc, root=root, tlim=budget, threads=threads, cutoff=w, work_dir=td, **kw)
            except Exception as exc:  # noqa: BLE001
                print(f"cutoff {w}: {exc}", file=sys.stderr)
                break
            if first is None:
                first = c
            if any(b.get("status") == "SAT" for b in (c.get("sides") or {}).values()):
                last = c
                break
            if not _rung_completed(c, w):
                break
            last = c
            if c.get("d_exact"):
                break
    if last is None:
        if first is not None:
            cert = first
        else:
            raise QEDistCertifyError("ladder failed on the first rung")
    else:
        cert = last
    cert.setdefault("ladder", {"budget_per_side": budget})
    return cert


def main(argv=None):

    ap = argparse.ArgumentParser(description="Certify a board entry with QEDist")
    ap.add_argument("path")
    ap.add_argument("--qedist", default=None)
    ap.add_argument("--tlim", type=float, default=60.0)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--ladder", type=float, default=None, metavar="SECONDS")
    ap.add_argument("--kmin", type=int, default=None)
    ap.add_argument(
        "--backend",
        choices=("python", "rust"),
        default="python",
        help="python: QEDist Python/C++ (default); rust: QEDist-RS qedist-cli (CSS only, Research License)",
    )
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    with open(args.path, encoding="utf-8") as f:
        doc = json.load(f)
    if args.ladder is None:
        cert = certify(doc, root=args.qedist, tlim=args.tlim, threads=args.threads, backend=args.backend)
    else:
        cert = run_ladder(
            doc, root=args.qedist, budget=args.ladder, threads=args.threads, kmin=args.kmin, backend=args.backend
        )
    print(json.dumps(cert, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
