"""Adapter between challenge code JSON and QEDist (exact-distance certification).

QEDist (https://github.com/yeon-lee/QEDist) is an optional, external tool for
certifying exact CSS distances.  It is not part of the trusted verifier and
its results are *evidence*, not board certification; see AGENTS.md.  This
module only converts a challenge entry into QEDist's input format and drives
the ``qedist`` command-line tool when it is installed.

Two backends exist upstream (pinned at commit ``dd6a78c85ea3``):

- the Python/C++ ``qedist`` package (MIT), covering CSS, general stabilizer
  and circuit fault distance -- the backend this board has always used;
- ``qedist-cli`` (QEDist-RS), a standalone Rust CSS solver.  It is much
  faster on the codes measured in ``fieldnotes/2026-12-12-qedist-rs-*.md``
  but carries the QEDist Research License 1.0 (noncommercial research and
  teaching use; commercial use needs a separate agreement from the author),
  so it stays an opt-in Tier 0 backend and nothing here imports it at
  module load.

Nothing here touches ``verify/``.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Optional

QEDIST_SCHEMA = "cssdist.code.v1"


def challenge_to_qedist(doc: dict, *, include_witnesses: bool = True, symmetries: bool = False) -> dict:
    """Convert a challenge code document (CSS) into a QEDist code document.

    With ``symmetries`` the document also carries ``symmetry_generators``,
    the qubit permutations under which both check sets are invariant
    (tanner_symmetry_generators), so the tool searches one root per orbit
    instead of one per qubit (issue #6867). QEDist verifies each generator
    against the stabilizer spaces before using it, so a wrong one is
    rejected, never trusted.
    """
    if doc.get("code_type", "CSS") != "CSS":
        raise ValueError("QEDist only handles CSS codes; got code_type=%r" % doc.get("code_type"))
    checks = doc.get("checks") or {}
    if "X" not in checks or "Z" not in checks:
        raise ValueError("challenge code is missing checks.X / checks.Z")
    n = int(doc["n"])
    out: dict[str, Any] = {
        "schema": QEDIST_SCHEMA,
        "name": doc.get("name"),
        "n": n,
        "hx": [list(r) for r in checks["X"]],
        "hz": [list(r) for r in checks["Z"]],
    }
    if include_witnesses:
        witnesses: dict[str, list] = {}
        dist = doc.get("distance") or {}
        for sector in ("X", "Z"):
            sec = dist.get(sector)
            if isinstance(sec, dict) and isinstance(sec.get("witness"), list):
                witnesses[sector] = [list(sec["witness"])]
        if witnesses:
            out["witnesses"] = witnesses
    if symmetries:
        gens = tanner_symmetry_generators(n, checks["X"], checks["Z"])
        if gens:
            out["symmetry_generators"] = gens
    return out


def tanner_symmetry_generators(n: int, hx, hz) -> list[list[int]]:
    """Generators of the qubit permutations preserving both check sets.

    The automorphism group of the Tanner graph with three vertex colors
    (qubits, X checks, Z checks) maps checks to checks of the same type, so
    its restriction to the qubits permutes the rows of H_X among themselves
    and the rows of H_Z among themselves, which is what QEDist's
    ``symmetry_generators`` asks for. Each generator is the image list of the
    qubits (the tool's convention). The identity is dropped; the list is
    empty when the group is trivial or pynauty is not installed. nauty
    returns a generating set, not the group, so the list stays short however
    large the group is.
    """
    try:
        import pynauty
    except ImportError:
        return []
    hx = [sorted(int(q) for q in row) for row in hx]
    hz = [sorted(int(q) for q in row) for row in hz]
    mx, mz = len(hx), len(hz)
    adjacency = {q: [] for q in range(n)}
    for i, row in enumerate(hx):
        adjacency[n + i] = row
    for j, row in enumerate(hz):
        adjacency[n + mx + j] = row
    coloring = [c for c in (set(range(n)), set(range(n, n + mx)), set(range(n + mx, n + mx + mz))) if c]
    graph = pynauty.Graph(n + mx + mz, directed=False, adjacency_dict=adjacency, vertex_coloring=coloring)
    generators, *_ = pynauty.autgrp(graph)
    identity = list(range(n))
    out = []
    for perm in generators:
        image = [int(perm[q]) for q in range(n)]
        if image != identity:
            out.append(image)
    return out


def qedist_commit(prefix: Optional[list[str]] = None) -> Optional[str]:
    """Short commit of the git checkout the QEDist executable lives in, or None.

    The install recipe is a venv inside the clone, so the console script sits
    under ``<checkout>/.venv/bin``; walking up from the resolved executable to
    the first ``.git`` finds the checkout. A wheel install has no checkout and
    gives None, and the certificate then records the version alone.
    """
    prefix = prefix or find_qedist()
    if not prefix or len(prefix) != 1:
        return None
    exe = prefix[0]
    if os.sep not in exe:
        exe = shutil.which(exe) or ""  # a bare command name resolves on PATH, never against the cwd
    if not exe or not os.path.isfile(exe):
        return None
    cur = os.path.dirname(os.path.realpath(exe))
    while cur and cur != os.path.dirname(cur):
        if os.path.isdir(os.path.join(cur, ".git")):
            try:
                return (
                    subprocess.check_output(
                        ["git", "-C", cur, "rev-parse", "--short=12", "HEAD"], text=True, stderr=subprocess.DEVNULL
                    ).strip()
                    or None
                )
            except (OSError, subprocess.CalledProcessError):
                return None
        cur = os.path.dirname(cur)
    return None


def qedist_version(prefix: Optional[list[str]] = None) -> str:
    """The tool's own version line (``QEDist 0.1``), or ``QEDist`` when it cannot be asked."""
    prefix = prefix or find_qedist()
    if not prefix:
        return "QEDist"
    try:
        out = (
            subprocess.run(prefix + ["--version"], capture_output=True, text=True).stdout  # noqa: PLW1510
            or ""
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "QEDist"
    return out.splitlines()[0].strip() if out else "QEDist"


def solver_string(prefix: Optional[list[str]] = None, suffix: str = "") -> str:
    """The certificate's ``solver`` field: version, commit when known, repository, and method.

    Stamped from what is installed rather than hardcoded (#2349), so a record
    names the tool that made it: ``QEDist 0.1 aeb7006147b7 (yeon-lee/QEDist)
    exhaustive search``.
    """
    commit = qedist_commit(prefix)
    head = qedist_version(prefix) + (f" {commit}" if commit else "")
    return f"{head} (yeon-lee/QEDist) exhaustive search{suffix}"


def find_qedist() -> Optional[list[str]]:
    """Return an argv prefix that invokes QEDist, or None if unavailable."""
    env = os.environ.get("QEDIST")
    if env:
        return [env]
    for name in ("qedist", "cssdist"):
        exe = shutil.which(name)
        if exe:
            return [exe]
    try:
        import cssdist  # noqa: F401
    except ImportError:
        return None
    return [sys.executable, "-m", "cssdist"]


# -- the Rust solver (QEDist-RS, `qedist-cli`) --------------------------------
#
# The Rust CLI takes the same cssdist.code.v1 JSON the Python package takes.
# Differences that matter here (docs/usage.md at the pinned commit): results
# are one JSON object on stdout with `--json` (no result.json, no audit
# subcommand; the tool re-verifies its own witness before reporting it, and
# the caller re-verifies again -- B2), the search is per whole code or per
# sector (`--sector x|z`), and `--timeout` is advisory ("a dense matrix
# operation already in progress can finish after the deadline"), so the
# wrapper enforces its own deadline and kills the process group (C4/C5).
# Exit codes: 0 exact or completed exclusion, 10 a witness leaving the
# distance open, 75 unfinished work with the distance open, 2 error.

QEDIST_RS_REPO = "github.com/yeon-lee/QEDist"
QEDIST_RS_PIN = "dd6a78c85ea3f3bf9f79601f990e2f3371fbbdc0"
QEDIST_RS_INSTALL = (
    "Build the Rust solver with:\n"
    "  git clone https://github.com/yeon-lee/QEDist.git && cd QEDist\n"
    "  git checkout %s\n"
    "  cargo build --release --locked --manifest-path rust/Cargo.toml --bin qedist-cli\n"
    "or set the QEDIST_RS environment variable to the qedist-cli executable path." % QEDIST_RS_PIN[:12]
)
RS_OK_EXITS = (0, 10, 75)


def find_qedist_rs() -> Optional[list[str]]:
    """Return an argv prefix for the Rust ``qedist-cli``, or None if unavailable.

    Resolution order: ``$QEDIST_RS``, then ``qedist-cli`` on PATH.  Nothing is
    imported or executed at module load; the binary is only ever run by an
    explicit certify call.
    """
    env = os.environ.get("QEDIST_RS")
    if env:
        return [env]
    exe = shutil.which("qedist-cli")
    return [exe] if exe else None


def qedist_rs_root(path=None) -> Optional[list[str]]:
    """Resolve a user-supplied Rust-solver location to an argv prefix, or None.

    ``path`` may be the ``qedist-cli`` executable itself, a directory holding
    it, or a QEDist checkout whose ``rust/target/release/qedist-cli`` was
    built.  Anything else falls back to :func:`find_qedist_rs`.
    """
    if path and os.path.isfile(path):
        return [os.path.abspath(path)]
    if path and os.path.isdir(path):
        for cand in (
            os.path.join(path, "rust", "target", "release", "qedist-cli"),
            os.path.join(path, "target", "release", "qedist-cli"),
            os.path.join(path, "qedist-cli"),
        ):
            if os.path.isfile(cand):
                return [cand]
    return find_qedist_rs()


def qedist_rs_version(prefix: Optional[list[str]] = None) -> str:
    """Return the Rust tool's version line (``qedist-cli 1.0.0``), or ``QEDist-RS``."""
    prefix = prefix or find_qedist_rs()
    if not prefix:
        return "QEDist-RS"
    try:
        out = (subprocess.run(prefix + ["--version"], capture_output=True, text=True, check=False).stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return "QEDist-RS"
    return out.splitlines()[0].strip() if out else "QEDist-RS"


def solver_string_rs(prefix: Optional[list[str]] = None) -> str:
    """Return the certificate ``solver`` field for the Rust backend.

    E.g. ``qedist-cli 1.0.0 dd6a78c85ea3 (yeon-lee/QEDist) exhaustive search (rust)``.
    The commit is read from the checkout behind the executable (the same walk
    as :func:`qedist_commit`); a copied binary records the version alone.
    """
    commit = qedist_commit(prefix)
    head = qedist_rs_version(prefix) + (f" {commit}" if commit else "")
    return f"{head} (yeon-lee/QEDist) exhaustive search (rust)"


def _one_line(text: str, limit: int = 300) -> str:
    """Return one output line worth quoting.

    The last line naming an error, else the last line carrying alphanumeric
    content, else collapsed output (C3).
    """
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return "no output"
    named = [ln for ln in lines if "error" in ln.lower()]
    pool = named or [ln for ln in lines if any(c.isalnum() for c in ln)] or lines
    return pool[-1][:limit]


class QEDistRustTimeout(RuntimeError):
    """The wrapper deadline fired and the process group was killed (C4/C5).

    Carries no result: an advisory ``--timeout`` inside the tool may have been
    passed mid-operation, and whatever it proved died with the process, so
    the caller records a TIMEOUT side with no proved bound.
    """


def _parse_rust_json(stdout: str) -> Optional[dict]:
    """Parse the tool's single ``--json`` object from stdout, or None."""
    text = (stdout or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        pass
    lo, hi = text.find("{"), text.rfind("}")
    if lo < 0 or hi <= lo:
        return None
    try:
        obj = json.loads(text[lo : hi + 1])
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def run_qedist_rs(
    prefix: list[str],
    input_path,
    *,
    sector: str,
    cutoff: int,
    threads: int = 1,
    timeout_s: float = 60.0,
    protocol: str = "w30-auto",
    profile: str = "css",
    deadline_grace_s: float = 10.0,
    extra=(),
) -> dict:
    """Run one per-sector Rust certification; return its parsed JSON result.

    ``--timeout`` is passed to the tool and *also* enforced here: the process
    runs in its own session and the whole group is SIGKILLed at
    ``timeout_s + deadline_grace_s``, raising :class:`QEDistRustTimeout`.
    Exits 0/10/75 return the result they carry; any other exit (2 included)
    raises RuntimeError with a one-line error (C1/C2/C3).
    """
    cmd = (
        list(prefix)
        + [
            "certify",
            str(input_path),
            "--profile",
            profile,
            "--protocol",
            protocol,
            "--cutoff",
            str(int(cutoff)),
            "--sector",
            sector.lower(),
            "--threads",
            str(int(threads)),
            "--timeout",
            str(float(timeout_s)),
            "--json",
        ]
        + [str(a) for a in extra]
    )
    t0 = time.time()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=float(timeout_s) + float(deadline_grace_s))
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            proc.kill()
        proc.communicate()
        raise QEDistRustTimeout(
            f"qedist-cli killed at the wrapper deadline ({float(timeout_s) + float(deadline_grace_s):.1f}s)"
        ) from None
    wall = time.time() - t0
    if proc.returncode not in RS_OK_EXITS:
        raise RuntimeError(f"QEDist-RS failed (exit {proc.returncode}): {_one_line(err or out)}")
    result = _parse_rust_json(out)
    if result is None:
        raise RuntimeError(f"QEDist-RS exit {proc.returncode} but no JSON result: {_one_line(err or out)}")
    result["_exit_code"] = proc.returncode
    result["_wall_s"] = round(wall, 3)
    return result


def rust_sector_bound(result: dict, side: str) -> dict:
    """Normalize one per-sector Rust result into ``sector_bounds`` shape.

    This is the shape the certifier's shared post-processing consumes.
    Only bounds the tool states for the requested sector scope are carried:
    ``distance_lower_bound`` as-is, and an upper bound only from a witness the
    tool verified for *this* sector (the shared post-processing re-verifies
    it against the board's own matrices before believing a refutation).
    """
    bound: dict[str, Any] = {}
    lb = result.get("distance_lower_bound")
    exact = result.get("exact_distance")
    if lb is not None:
        bound["lower"] = int(lb)
    elif exact is not None and result.get("distance_scope") == side.lower():
        bound["lower"] = int(exact)
    witness = result.get("witness")
    w_sector = result.get("witness_sector")
    if witness and (not w_sector or str(w_sector).lower() == side.lower()):
        bound["witness"] = [int(q) for q in witness]
        bound["upper"] = result.get("witness_weight") or len(witness)
    elif result.get("distance_upper_bound") is not None:
        bound["upper"] = int(result["distance_upper_bound"])
    return bound


def _run(cmd: list[str], *, cwd: Optional[Path] = None) -> None:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            "QEDist command failed (exit %d): %s\n--- stdout ---\n%s\n--- stderr ---\n%s"
            % (proc.returncode, " ".join(cmd), proc.stdout, proc.stderr)
        )


def certify_challenge(
    code_path,
    out_dir,
    *,
    profile: str = "css",
    cutoff=None,
    seconds: float = 60.0,
    workers: int = 1,
    include_witnesses: bool = True,
) -> dict:
    """Certify one challenge code with QEDist; return a small summary dict."""
    code_path = Path(code_path)
    out_dir = Path(out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(code_path.read_text())

    if cutoff is None:
        d = (doc.get("distance") or {}).get("d")
        cutoff = (int(d) - 1) if d is not None else 10
    cutoff = max(cutoff, 1)

    prefix = find_qedist()
    if prefix is None:
        raise RuntimeError(
            "QEDist is not installed. Install it with:\n"
            "  git clone https://github.com/yeon-lee/QEDist.git\n"
            "  cd QEDist && python -m venv .venv && . .venv/bin/activate "
            "&& python -m pip install .\n"
            "or set the QEDIST environment variable to the executable path."
        )

    inp = challenge_to_qedist(doc, include_witnesses=include_witnesses)
    input_path = out_dir.parent / (out_dir.name + ".input.json")
    input_path.write_text(json.dumps(inp, indent=2) + "\n")

    def _invoke(witnesses: bool) -> None:
        if not witnesses:
            inp2 = challenge_to_qedist(doc, include_witnesses=False)
            input_path.write_text(json.dumps(inp2, indent=2) + "\n")
        cmd = prefix + [
            "certify",
            str(input_path),
            "--profile",
            profile,
            "--cutoff",
            str(cutoff),
            "--seconds-per-shard",
            str(seconds),
            "--workers",
            str(workers),
            "--out",
            str(out_dir),
        ]
        if out_dir.exists():
            cmd.insert(-2, "--resume")
        _run(cmd)
        _run(prefix + ["audit", str(out_dir)])

    try:
        _invoke(include_witnesses)
    except RuntimeError as exc:
        if include_witnesses and "Invalid" in str(exc) and "witness" in str(exc).lower():
            _invoke(False)
        else:
            raise

    result_path = out_dir / "result.json"
    if not result_path.exists():
        raise RuntimeError("QEDist did not write %s" % result_path)
    result = json.loads(result_path.read_text())
    return {
        "code": str(code_path),
        "status": result.get("status"),
        "exact_distance": result.get("exact_distance"),
        "distance_lower_bound": result.get("distance_lower_bound"),
        "distance_upper_bound": result.get("distance_upper_bound"),
        "nodes": result.get("nodes_in_recorded_attempts"),
        "run_dir": str(out_dir),
        "sector_bounds": result.get("sector_bounds"),
    }


QEDIST_STABILIZER_SCHEMA = "qedist.stabilizer.v1"


def _supports_to_pauli(n: int, x, z) -> str:
    xs = set(x or [])
    zs = set(z or [])
    chars = []
    for q in range(n):
        has_x = q in xs
        has_z = q in zs
        if has_x and has_z:
            chars.append("Y")
        elif has_x:
            chars.append("X")
        elif has_z:
            chars.append("Z")
        else:
            chars.append("I")
    return "".join(chars)


def challenge_stabilizer_to_qedist(doc: dict, *, include_witnesses: bool = True) -> dict:
    if doc.get("code_type", "stabilizer") != "stabilizer":
        raise ValueError("QEDist stabilizer path handles stabilizer codes; got code_type=%r" % doc.get("code_type"))
    n = int(doc["n"])
    checks = doc.get("checks") or {}
    stabs = checks.get("S")
    if not isinstance(stabs, list) or not stabs:
        raise ValueError("challenge stabilizer code is missing checks.S")
    out = {
        "schema": QEDIST_STABILIZER_SCHEMA,
        "name": doc.get("name"),
        "n": n,
        "stabilizers": [_supports_to_pauli(n, s.get("X"), s.get("Z")) for s in stabs],
    }
    if include_witnesses:
        dist = doc.get("distance") or {}
        side = dist.get("P")
        if isinstance(side, dict):
            wit = side.get("witness")
            if isinstance(wit, dict):
                out["witnesses"] = [_supports_to_pauli(n, wit.get("X"), wit.get("Z"))]
    return out


def certify_stabilizer_challenge(
    code_path,
    out_dir,
    *,
    cutoff=None,
    seconds: float = 60.0,
    workers: int = 1,
    include_witnesses: bool = True,
    shards: int = 1,
) -> dict:
    code_path = Path(code_path)
    out_dir = Path(out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(code_path.read_text())

    if cutoff is None:
        d = (doc.get("distance") or {}).get("d")
        if d is None:
            d = ((doc.get("distance") or {}).get("P") or {}).get("value")
        cutoff = (int(d) - 1) if d is not None else 10
    cutoff = max(cutoff, 1)

    prefix = find_qedist()
    if prefix is None:
        raise RuntimeError(
            "QEDist is not installed. Install it with:\\n"
            "  git clone https://github.com/yeon-lee/QEDist.git\\n"
            "  cd QEDist && python -m venv .venv && . .venv/bin/activate "
            "&& python -m pip install .\\n"
            "or set the QEDIST environment variable to the executable path."
        )

    inp = challenge_stabilizer_to_qedist(doc, include_witnesses=include_witnesses)
    input_path = out_dir.parent / (out_dir.name + ".input.json")
    input_path.write_text(json.dumps(inp, indent=2) + "\n")

    def _invoke(witnesses: bool) -> None:
        if not witnesses:
            inp2 = challenge_stabilizer_to_qedist(doc, include_witnesses=False)
            input_path.write_text(json.dumps(inp2, indent=2) + "\n")
        cmd = prefix + [
            "certify-stabilizer",
            str(input_path),
            "--cutoff",
            str(cutoff),
            "--seconds",
            str(seconds),
            "--workers",
            str(workers),
            "--shards",
            str(shards),
            "--out",
            str(out_dir),
        ]
        if out_dir.exists():
            cmd.append("--resume")
        _run(cmd)
        _run(prefix + ["audit-stabilizer", str(out_dir)])

    try:
        _invoke(include_witnesses)
    except RuntimeError as exc:
        if include_witnesses and "Invalid" in str(exc) and "witness" in str(exc).lower():
            _invoke(False)
        else:
            raise

    result_path = out_dir / "result.json"
    if not result_path.exists():
        raise RuntimeError("QEDist did not write %s" % result_path)
    result = json.loads(result_path.read_text())
    return {
        "code": str(code_path),
        "status": result.get("status"),
        "exact_distance": result.get("exact_distance"),
        "distance_lower_bound": result.get("distance_lower_bound"),
        "distance_upper_bound": result.get("distance_upper_bound"),
        "nodes": result.get("nodes_in_recorded_attempts"),
        "run_dir": str(out_dir),
        "witness": result.get("witness"),
    }


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Certify a challenge code with QEDist")
    parser.add_argument("code", help="path to a challenge code JSON (CSS)")
    parser.add_argument("--out", required=True, help="output run directory")
    parser.add_argument("--profile", default="css", choices=("css", "lp"))
    parser.add_argument("--cutoff", type=int, default=None)
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--no-witnesses", action="store_true")
    args = parser.parse_args(argv)

    import json as _json

    _doc = _json.loads(Path(args.code).read_text())
    if _doc.get("code_type") == "stabilizer":
        summary = certify_stabilizer_challenge(
            args.code,
            args.out,
            cutoff=args.cutoff,
            seconds=args.seconds,
            workers=args.workers,
            include_witnesses=not args.no_witnesses,
        )
    else:
        summary = certify_challenge(
            args.code,
            args.out,
            profile=args.profile,
            cutoff=args.cutoff,
            seconds=args.seconds,
            workers=args.workers,
            include_witnesses=not args.no_witnesses,
        )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
