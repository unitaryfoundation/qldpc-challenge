r"""qldpc submit: one command from parity checks to a verified submission.

The friction in contributing used to be "read CONTRIBUTING.md, learn the JSON
schema, hand-write a distance witness, hope CI agrees." This collapses that into
a single command, the way ecdsa.fail does: you bring H_X and H_Z, the tool

  1. computes n, k (= n - rank H_X - rank H_Z) and the max check weight,
  2. searches for the lightest logical on each side (RIS) and records it as a
     self-certifying distance witness,
  3. assembles a schema-valid submission,
  4. runs the full trustless verifier locally (the same gate CI runs),
  5. generates the circuit tier (RFC 0001): memory_x and memory_z
     syndrome-extraction circuits on a schedule the code's structure supports
     (research/circuit_autogen.py), searches their detector error models for
     d_circ witnesses, and runs verify/circuit_verify.py on them; a code the
     generator cannot schedule within the tier's caps is submitted without
     circuits, and --circuits DIR brings your own,
  6. fills the PR body's "what frontier does this advance?" section by
     comparing against the current board (reusing the site's Pareto logic),
     and
  7. writes codes/<n>-<k>-<d>.json plus circuits/<n>-<k>-<d>/ and prints the
     steps to open the PR (or opens it for you with --open-pr).

If verification fails, nothing is written: you see exactly which check failed
before anything leaves your machine.

Usage:
  uv run python cli/qldpc.py submit mycode.npz --authors @me
  uv run python cli/qldpc.py submit mycode.npz --authors @me "Jane Roe" \
      --construction "bivariate bicycle (x^3+y+y^2, ...)" --model "Opus 4.8"
  ./qldpc submit mycode.npz --authors @me        # via the launcher shim
  ./qldpc submit mycode.npz --authors @me --no-circuit   # code tier only

Input:
  .npz  with H_X and H_Z under keys hx/HX/H_X and hz/HZ/H_Z (dense 0/1 arrays
        or scipy sparse). Optional 'coords' (n x 2) for the 2d-local tracks.
        A general stabilizer code instead carries its binary symplectic
        matrix S = (A | B) under key s/S (m x 2n), or its halves under a/A
        and b/B (m x n each). It is typed code_type "stabilizer": one
        Pauli-weight distance side P, no circuit tier, its own board.
  .json an existing draft carrying a checks block (re-verify / re-score it).
"""

import argparse
import datetime
import glob
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "verify"))
sys.path.insert(0, os.path.join(_ROOT, "site"))
sys.path.insert(0, os.path.join(_ROOT, "research"))
sys.path.insert(0, os.path.join(_ROOT, "research", "kit"))
sys.path.insert(0, os.path.join(_ROOT, "research", "audits"))

# Reuse the site's computed-cell + Pareto-frontier helpers so the PR body
# states exactly what the board will show (no drift between the two).
import board_index  # noqa: E402
import board_memo  # noqa: E402
import bounds  # noqa: E402
import coordination  # noqa: E402
import equivalence  # noqa: E402
import family_rules  # noqa: E402
import frontier  # noqa: E402
import frontier_history  # noqa: E402
import gf2  # noqa: E402
import heuristic_distance as hd  # noqa: E402
import peer_audit  # noqa: E402
from campaign import curve_from_summary, write_curve  # noqa: E402
from check_authorship import HANDLE  # noqa: E402
from check_codes_format import canonical as canonical_code_json  # noqa: E402
from qldpc_verify import is_css_up_to_local_clifford, verify  # noqa: E402

from build import LOCALITY_LABEL, WEIGHT_LABEL, cells, pareto  # noqa: E402


# ----------------------------------------------------------------------------
# loading parity checks
# ----------------------------------------------------------------------------
def _as_dense_gf2(a):
    """Return a dense 0/1 numpy array from a dense or scipy-sparse matrix."""
    if hasattr(a, "toarray"):
        a = a.toarray()
    return (np.asarray(a) % 2).astype(np.uint8)


def _pick(d, names):
    for nm in names:
        if nm in d:
            return d[nm]
    return None


# The files the kit writes beside a staged candidate, which are not candidates
# themselves: the gate's verdict and preflight report, the recipe spec
# (research/kit/submit.py), a peer audit, an exact-first record, an
# equivalence record, a witness, and a distance-search input (issue #7557).
SIDECAR_SUFFIXES = (
    ".verdict.json",
    ".preflight.json",
    ".recipe.json",
    ".peer-audit.json",
    ".exact_first.json",
    ".equivalence.json",
    ".witness.json",
    ".input.json",
)


def _is_manifest(doc):
    """Return True when a parsed JSON document is a candidate manifest rather than a candidate (issue #7571)."""
    return isinstance(doc, list) or (isinstance(doc, dict) and "candidates" in doc and "checks" not in doc)


def load_checks(path):
    """Return (HX, HZ, coords_or_None, draft_or_None).

    Accepts .npz (matrices) or .json (a draft with a checks block). For a
    general stabilizer code the pair is (A, B), the two halves of the
    symplectic matrix S = (A | B), and the returned draft (a dict with
    code_type "stabilizer", or None) tells build_submission which it got.
    """
    if path.endswith(".json"):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except json.JSONDecodeError as e:
            raise SystemExit(f"{path}: not valid JSON ({e})")
        if _is_manifest(doc):
            raise SystemExit(
                f"{path} is a candidate manifest, not a candidate; pass it as "
                f"./qldpc submit-batch --manifest {path} (issue #7571)"
            )
        if not isinstance(doc, dict) or "n" not in doc or "checks" not in doc:
            keys = sorted(doc)[:8] if isinstance(doc, dict) else type(doc).__name__
            raise SystemExit(
                f"{path}: not a candidate document (a candidate carries 'n' and 'checks'; found {keys}); "
                "a gate verdict, recipe, or other sidecar file is not a candidate"
            )
        n = doc["n"]
        coords = None
        if "locality" in doc:
            coords = np.asarray(doc["locality"]["coordinates"], dtype=float)
        if doc.get("code_type") == "stabilizer":
            gens = doc["checks"]["S"]
            A = _matrix_from_supports([g["X"] for g in gens], n)
            B = _matrix_from_supports([g["Z"] for g in gens], n)
            return A, B, coords, doc
        HX = _matrix_from_supports(doc["checks"]["X"], n)
        HZ = _matrix_from_supports(doc["checks"]["Z"], n)
        return HX, HZ, coords, doc
    z = np.load(path, allow_pickle=False)
    coords = _pick(z, ("coords", "coordinates", "xy"))
    if coords is not None:
        coords = np.asarray(coords, dtype=float)
    S = _pick(z, ("s", "S"))
    A = _pick(z, ("a", "A"))
    B = _pick(z, ("b", "B"))
    if S is not None or A is not None or B is not None:
        if S is not None:
            S = _as_dense_gf2(S)
            if S.ndim != 2 or S.shape[1] % 2:
                raise SystemExit(f"{path}: key s must be an m x 2n matrix (A | B); got shape {S.shape}")
            n = S.shape[1] // 2
            A, B = S[:, :n], S[:, n:]
        elif A is None or B is None:
            raise SystemExit(
                f"{path}: a stabilizer code needs both a and b "
                f"(the X and Z halves of S), or s = (A | B); "
                f"found {list(z.keys())}"
            )
        else:
            A, B = _as_dense_gf2(A), _as_dense_gf2(B)
            if A.shape != B.shape:
                raise SystemExit(f"{path}: a has shape {A.shape} but b has shape {B.shape}; both are m x n")
        return A, B, coords, {"code_type": "stabilizer"}
    HX = _pick(z, ("hx", "HX", "H_X", "Hx"))
    HZ = _pick(z, ("hz", "HZ", "H_Z", "Hz"))
    if HX is None or HZ is None:
        raise SystemExit(
            f"{path}: need H_X and H_Z arrays (keys hx/HX/H_X and hz/HZ/H_Z), "
            f"or a stabilizer code's s = (A | B) (or a and b); "
            f"found {list(z.keys())}"
        )
    HX, HZ = _as_dense_gf2(HX), _as_dense_gf2(HZ)
    return HX, HZ, coords, None


def _matrix_from_supports(supports, n):
    H = np.zeros((len(supports), n), dtype=np.uint8)
    for i, s in enumerate(supports):
        H[i, list(s)] = 1
    return H


def _supports(H):
    return [sorted(int(q) for q in np.where(row)[0]) for row in H]


# ----------------------------------------------------------------------------
# reusing a draft's distance witnesses (--reuse-witnesses)
# ----------------------------------------------------------------------------
# An imported code arrives with its distance witnesses already found and
# checked. Re-running the RIS search can replace a lighter imported witness
# with a heavier one, so a run starts from the draft's witness and lets the
# search replace it only with a strictly lighter one. The lighter witness is
# the better claim, so this is the rule on every JSON re-submit.
#
# `--reuse-witnesses` is the strict form of the same rule: it starts from
# the draft's witness, refuses the run when that witness cannot be used
# (rather than searching for another one behind the user's back), and skips
# the Python RIS search, which is the slow part on a large code. The
# accelerator pass still runs, so the claim has the same depth behind it as
# any other submit. The flag means "start from these", not "trust these".
#
# Three rules keep the reuse honest:
#
#   * The witness is the evidence and its weight is derived from it, so the
#     weight comes from the witness and never from the draft's `value` field.
#     A draft whose `value` disagrees with its witness is reported, not
#     obeyed.
#   * A draft whose witness cannot be used is refused (with the flag) or
#     reported and ignored (without it), naming the side and the check that
#     failed. There is no silent fallback: the user asked to keep the stored
#     witness, and a fallback would hand them a different claim with nothing
#     saying so.
#   * The accelerator pass is not optional in reuse mode. It is the depth
#     behind the claim -- research/kit/promote.py refuses to reuse a witness
#     unless the ladder already spent the same budget -- so a run without it
#     is refused rather than left with an unbacked claim.
#
# The reuse path preserves the witness and its weight. It does not preserve
# the draft's `confidence` label: the document always records a
# witness-backed `upper_bound`, which is what the draft's witness supports.

# cli/qldpc.py's --fast-trials default is 2,000,000 accelerator trials per
# side (run_side is invoked once per side with the full budget), on top of
# 20,000 RIS trials per side. The same constant guards the reuse path here
# (research/kit/promote.py: DEFAULT_MIN_DEEP_TRIALS).
REUSE_MIN_FAST_TRIALS = 1_000_000

# The keys the schema's witnessProvenance accepts, and the ones it requires.
_WP_KEYS = ("found_by", "date", "found_at_samples", "survived_samples", "tool", "seeds")
_WP_REQUIRED = ("found_by", "date", "found_at_samples")


class _WitnessError(ValueError):
    """A draft's distance witness cannot be used."""


def _reuse_index_list(side, lst, n):
    """Return `lst` as qubit indices in [0, n), or refuse it.

    An index outside the range is a message, not an IndexError: the usual
    cause is a source that numbered its qubits from 1, and a traceback says
    nothing about which witness was wrong.
    """
    if not isinstance(lst, (list, tuple)):
        raise _WitnessError(f"the {side} witness must be a list of qubit indices, got {type(lst).__name__}")
    out = []
    for idx in lst:
        if not isinstance(idx, (int, np.integer)) or isinstance(idx, bool) or int(idx) < 0 or int(idx) >= n:
            raise _WitnessError(
                f"the {side} witness has index {idx!r} outside [0, {n}); this code's qubits are numbered from 0"
            )
        out.append(int(idx))
    return out


def _draft_claimed(draft, side):
    """Return the draft's claimed distance value for `side`, or None."""
    if not isinstance(draft, dict):
        return None
    return ((draft.get("distance") or {}).get(side) or {}).get("value")


def _reuse_value_note(side, claimed, weight):
    """Report a draft whose `value` disagrees with its own witness."""
    if claimed is None or int(claimed) == int(weight):
        return
    print(
        f"  the draft's {side} value {claimed} does not match its witness weight {weight}; using the witness",
        flush=True,
    )


def _css_witnesses_from_draft(draft, HX, HZ, n):
    """Return ((dX, witX, dZ, witZ), reason) from the draft's witnesses.

    The witness tuple is None when the draft carries no usable witness, and
    the reason says why, so the caller can either report it (the default
    path, which searches anyway) or refuse the run (--reuse-witnesses,
    where the user asked for this witness).
    """
    dist = draft.get("distance") or {}
    xdoc = dist.get("X") or {}
    zdoc = dist.get("Z") or {}
    wx = xdoc.get("witness")
    wz = zdoc.get("witness")
    if wx is None and wz is None:
        return None, ("the draft carries no distance witness (distance.X.witness / distance.Z.witness)")
    if wx is None or wz is None:
        missing = "Z" if wx is None else "X"
        return None, (f"the draft carries a witness on one side only: distance.{missing}.witness is missing")
    try:
        witX = np.zeros(n, dtype=np.int8)
        for i in _reuse_index_list("X", wx, n):
            witX[i] = 1
        witZ = np.zeros(n, dtype=np.int8)
        for i in _reuse_index_list("Z", wz, n):
            witZ[i] = 1
    except _WitnessError as e:
        return None, str(e)
    if not hd._valid_logical(witX, HZ, HX):
        return None, (
            "the X witness is not a nontrivial logical of the "
            "rebuilt matrices (it does not commute with H_X, or it "
            "lies in the row space of H_Z)"
        )
    if not hd._valid_logical(witZ, HX, HZ):
        return None, (
            "the Z witness is not a nontrivial logical of the "
            "rebuilt matrices (it does not commute with H_Z, or it "
            "lies in the row space of H_X)"
        )
    return (int(witX.sum()), witX, int(witZ.sum()), witZ), None


def _pauli_witness_from_draft(draft, A, B, n):
    """Return ((dP, witP), reason) from the draft's distance.P witness."""
    pd = (draft.get("distance") or {}).get("P") or {}
    pw = pd.get("witness")
    if not isinstance(pw, dict):
        return None, ("the draft carries no Pauli witness (distance.P.witness)")
    try:
        xlist = _reuse_index_list("P.X", pw.get("X") or [], n)
        zlist = _reuse_index_list("P.Z", pw.get("Z") or [], n)
    except _WitnessError as e:
        return None, str(e)
    if not xlist and not zlist:
        return None, "the P witness is empty"
    v = np.zeros(2 * n, dtype=np.int8)
    for i in xlist:
        v[i] = 1
    for i in zlist:
        v[n + i] = 1
    if not hd.valid_pauli_logical(v, A, B):
        return None, ("the P witness is not a nontrivial logical of the rebuilt matrices")
    return (int(hd.pauli_weight_rows(v[None, :], n)[0]), v), None


def _reuse_accelerator_requirement(args):
    """Refuse a reuse run that would leave the claim without any depth.

    The reused witness was found elsewhere; the depth behind the claim is
    the accelerator pass this run makes. Skipping it (no accelerator built,
    or `--fast-trials 0`) would file a bound with nothing behind it, which is
    what research/kit/promote.py refuses to do.
    """
    if getattr(args, "reuse_witnesses", False):
        if hd._fast is None:
            raise SystemExit(
                "--reuse-witnesses: the C++ accelerator is not built, so the "
                "reused witness would be the only evidence behind the "
                "claim; build it (make fast) or drop the flag"
            )
        if int(getattr(args, "fast_trials", 0)) <= 0:
            raise SystemExit(
                "--reuse-witnesses: --fast-trials 0 leaves the reused witness "
                "without a deep pass behind it; give it the accelerator's "
                "budget or drop the flag"
            )
        trials = int(args.fast_trials)
        floor = int(getattr(args, "min_fast_trials", REUSE_MIN_FAST_TRIALS) or 0)
        if trials < floor:
            raise SystemExit(
                f"--reuse-witnesses: {trials:,} accelerator trials is below "
                f"the {floor:,} per side that research/kit/promote.py requires "
                "before it reuses a witness; raise --fast-trials, or lower "
                "--min-fast-trials to say the thinner claim is intended"
            )


def _no_deep_requirement(args, draft, sides):
    """Let a draft's own witness ladder stand in for the search, or refuse (issue #7570).

    ``--no-deep`` runs no distance search of its own, neither the RIS pass
    nor the accelerator: the witnesses are the draft's, as with
    ``--reuse-witnesses``, and the depth behind the claim is what their
    ``witness_provenance`` records. That is only a claim with something
    behind it when every side records ``survived_samples`` at or above the
    floor ``research/kit/promote.py`` requires before it reuses a witness
    instead of re-searching (``--min-fast-trials``, the same floor the reuse
    path holds the accelerator pass to), so a draft that records no survival
    depth, or a thinner one, is refused with the fix named. The verifier's
    own refutation still runs on the document. Records the ladder on
    ``args._ladder`` for the PR body and the peer-audit depth.
    """
    if not getattr(args, "no_deep", False):
        return
    if not (isinstance(draft, dict) and "checks" in draft):
        raise SystemExit(
            "--no-deep: the input carries no JSON draft to take the witness "
            "ladder from (only a .json draft carries distance witnesses and "
            "their witness_provenance); drop the flag"
        )
    floor = int(getattr(args, "min_fast_trials", REUSE_MIN_FAST_TRIALS) or 0)
    ladder = {}
    for side in sides:
        wp = _reuse_witness_provenance(draft, side)
        if wp is None:
            raise SystemExit(
                f"--no-deep: the draft's {side} witness carries no usable "
                "witness_provenance, so the ladder behind it is unknown; drop "
                "the flag to search for the witnesses, or record who found the "
                "witness, when, and how many samples it survived"
            )
        survived = wp.get("survived_samples")
        if not isinstance(survived, int) or isinstance(survived, bool) or survived < 1:
            raise SystemExit(
                f"--no-deep: the draft's {side} witness_provenance records no "
                "survived_samples, so how deep its ladder went is unknown; a "
                "found_at_samples alone says when the witness turned up, not "
                "what the search reached. Record the survival depth, or drop "
                "the flag to search"
            )
        if survived < floor:
            raise SystemExit(
                f"--no-deep: the draft's {side} witness survived {survived:,} "
                f"samples, below the {floor:,} per side that "
                "research/kit/promote.py requires before a ladder stands in "
                "for the search; run a deeper rung, drop the flag to search, "
                "or lower --min-fast-trials to say the thinner claim is intended"
            )
        ladder[side] = {
            "survived_samples": int(survived),
            "found_at_samples": int(wp["found_at_samples"]),
            "tool": wp.get("tool"),
            "seeds": list(wp.get("seeds") or []),
        }
    args._ladder = ladder
    args.reuse_witnesses = True  # the witnesses are the draft's; nothing is searched for


_ACCEL_SOURCES = ("verify/gf2_fast.cpp", "verify/setup_gf2_fast.py")
_ACCEL_BUILD_ARGV = (
    "uv",
    "run",
    "--frozen",
    "--with",
    "pybind11",
    "--with",
    "setuptools",
    "python",
    "verify/setup_gf2_fast.py",
    "build_ext",
    "--build-lib",
    "verify",
    "--build-temp",
    "build/gf2_fast",
)


def _accel_source_hash(root=None):
    """Return a SHA-256 hex digest of the accelerator C++ and setup sources, or None."""
    root = root or _ROOT
    h = hashlib.sha256()
    for rel in _ACCEL_SOURCES:
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            return None
        h.update(rel.encode("utf-8") + b"\0")
        with open(path, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()


def _accel_cache_dir(root=None):
    """Return the shared cache directory for compiled gf2_fast binaries across worktrees."""
    override = os.environ.get("QLDPC_ACCEL_CACHE", "").strip()
    if override:
        return override
    root = root or _ROOT
    proc = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        common = proc.stdout.strip()
        if not os.path.isabs(common):
            common = os.path.abspath(os.path.join(root, common))
        return os.path.join(common, "gf2_fast-cache")
    return os.path.join(os.path.expanduser("~"), ".cache", "qldpc", "gf2_fast-cache")


def _accel_cache_path(root=None):
    """Return the source-hash- and ABI-keyed cache path for ``verify/gf2_fast``, or None."""
    import sysconfig

    src_hash = _accel_source_hash(root)
    if not src_hash:
        return None
    here = sysconfig.get_config_var("EXT_SUFFIX") or ".so"
    return os.path.join(_accel_cache_dir(root), src_hash[:16], f"gf2_fast{here}")


def _accelerator_stale_source(root=None):
    """Return the relative path of an accelerator source newer than the built ``.so``, or ""."""
    import sysconfig

    root = root or _ROOT
    here = sysconfig.get_config_var("EXT_SUFFIX") or ""
    so_path = os.path.join(root, "verify", f"gf2_fast{here}")
    if not here or not os.path.isfile(so_path):
        return ""
    so_mtime = os.path.getmtime(so_path)
    newer = ""
    for rel in _ACCEL_SOURCES:
        src = os.path.join(root, rel)
        if os.path.isfile(src) and os.path.getmtime(src) > so_mtime + 1e-6:
            newer = rel
            break
    if not newer:
        return ""
    # A git checkout can touch gf2_fast.cpp's mtime without changing its bytes;
    # if the built .so matches the hash-keyed cache for the current source, it is fresh.
    cached = _accel_cache_path(root)
    if cached and os.path.isfile(cached):
        try:
            with open(so_path, "rb") as a, open(cached, "rb") as b:
                if a.read() == b.read():
                    return ""
        except OSError:
            pass
    return newer


def _accelerator_build_hint():
    """Return the exact local build commands for ``verify/gf2_fast`` (issue #8477)."""
    return f"`./qldpc build-accel` or `make fast` (`{shell_words(_ACCEL_BUILD_ARGV)}`)"


def _accelerator_requirement(args):
    """Refuse to skip the accelerator pass silently.

    ``--fast-trials N`` with N > 0 names the depth the claim is supposed to
    have. When the C++ accelerator is not built the pass used to be skipped
    without a word and the entry filed at RIS depth alone, which is how the
    generalized-bicycle filings of 2026-11-17 reached CI with claims its own
    pass refuted by a factor of two or three. Filing without the pass is
    still possible, but only by asking for it with ``--fast-trials 0``, which
    the PR body then records.
    """
    fast = int(getattr(args, "fast_trials", 0) or 0)
    if fast <= 0:
        return
    if hd._fast is None:
        mismatch = _accelerator_abi_mismatch()
        raise SystemExit(
            "the C++ accelerator (verify/gf2_fast) is not "
            + ("loadable here: " + mismatch if mismatch else "built")
            + f", so the --fast-trials {fast:,} pass would not run and the claim would "
            f"rest on the RIS pass alone; build it with {_accelerator_build_hint()}, or pass "
            "--fast-trials 0 to file without it, which the PR body then says"
        )
    stale = _accelerator_stale_source(_ROOT)
    if stale:
        raise SystemExit(
            f"the C++ accelerator (verify/gf2_fast) is stale ({stale} is newer than the built extension); "
            f"rebuild it with {_accelerator_build_hint()}, or pass --fast-trials 0 to file without it"
        )


def cmd_build_accel(args):
    """Build (or reuse from the worktree cache) ``verify/gf2_fast`` for this Python (issue #8477)."""
    import shutil
    import sysconfig

    res = _result(args)
    here = sysconfig.get_config_var("EXT_SUFFIX") or ".so"
    so_path = os.path.join(_ROOT, "verify", f"gf2_fast{here}")
    src_hash = _accel_source_hash(_ROOT)
    cache_path = None if args.no_cache else _accel_cache_path(_ROOT)
    res.update(
        path=so_path,
        source_hash=src_hash,
        cache_path=cache_path,
        command=shell_words(_ACCEL_BUILD_ARGV),
    )

    if cache_path and not args.rebuild and os.path.isfile(cache_path):
        os.makedirs(os.path.dirname(so_path), exist_ok=True)
        shutil.copyfile(cache_path, so_path)
        res["reused_cache"] = True
        print(f"reused cached {os.path.relpath(so_path, _ROOT)} (source hash {src_hash[:16]})", flush=True)
        return 0

    print(f"$ {shell_words(_ACCEL_BUILD_ARGV)}", flush=True)
    proc = subprocess.run(list(_ACCEL_BUILD_ARGV), cwd=_ROOT, check=False)
    if proc.returncode != 0:
        res["error"] = {
            "stage": "build-accel",
            "returncode": proc.returncode,
            "message": f"accelerator build failed (exit {proc.returncode})",
        }
        return proc.returncode
    res["reused_cache"] = False
    if cache_path and os.path.isfile(so_path):
        try:
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            shutil.copyfile(so_path, cache_path)
            res["cached"] = True
        except OSError:
            res["cached"] = False
    print(f"built {os.path.relpath(so_path, _ROOT)}", flush=True)
    return 0


def _accelerator_abi_mismatch():
    """Name a built accelerator this Python cannot import, or return "".

    A worktree that copies ``verify/gf2_fast.cpython-3XY-*.so`` from another
    checkout gets the build for that checkout's Python. When this
    environment's ``uv`` picked another minor version the import fails, and
    "not built" would send the reader looking for a build that is right there.
    """
    import sysconfig

    here = sysconfig.get_config_var("EXT_SUFFIX") or ""
    built = sorted(glob.glob(os.path.join(_ROOT, "verify", "gf2_fast.*.so")))
    others = [os.path.basename(p) for p in built if not p.endswith(here)]
    if not others or any(p.endswith(here) for p in built):
        return ""
    return (
        f"found {', '.join(others)}, built for another Python, and this environment runs "
        f"Python {sys.version_info.major}.{sys.version_info.minor} (it imports gf2_fast{here})"
    )


def _structural_witness_provenance(args, tool, samples):
    """Return a witness_provenance for a witness one of the gate's structural refuters found."""
    handles = [a for a in getattr(args, "authors", []) if HANDLE.fullmatch(a)]
    if not handles:
        return None
    return {
        "found_by": handles,
        "date": datetime.date.today().isoformat(),
        "found_at_samples": int(samples),
        "survived_samples": int(samples),
        "tool": tool,
    }


def _structural_refuters(doc, seed):
    """Run the gate's stages before the RIS battery (0, 1, 1b and 1c) at CI's budget for a new claim.

    Returns ``[(tool, d, witness, trials)]``, in the gate's order. The last
    stage, the Sisyphus search (1c), is not structural: it is a second
    searcher, bounded in time, and ``_sisyphus_words`` describes its rows.

    The mechanisms are the ones CI runs before any RIS seed (issue #7688).
    The stabilizer-word check (stage 0) rebuilds the checks a deleted-qubit
    code dropped and proposes each, cut down to the remaining qubits, as a
    word; it has no seed and no trial budget, and its count is the number of
    words proposed. The circulant-GB pre-pass (stage 1) hunts the
    single-block logicals of a generalized bicycle code and needs the
    accelerator, and the orbit fold (stage 1b) searches the code's own
    symmetry classes in pure Python. All are deterministic for a seed and
    cheap next to the trial budgets they sit beside; one audited refutation
    (#7291) was a circulant-GB find that a submitter's own million-trial
    search had missed. A mechanism that does not apply reports zero trials
    and is left out.

    Each mechanism returns one word, its lightest below the claim, so a find
    lowers one side here even when the other side has a word of the same
    weight. That is enough for the gate, which reads d.
    """
    import gate_changed as GC

    out = []
    try:
        wres = hd.stabilizer_word_refute(doc)
        if wres[3]:
            out.append(("stabilizer-word", wres[1], wres[2], wres[3]))
    except Exception as e:  # noqa: BLE001 - an extra, like the two below; its failure is reported, not fatal
        print(f"  stabilizer-word check skipped: {type(e).__name__}: {e}", flush=True)
    try:
        sres = GC._structural_refute(doc, seed + 11, GC.STRUCT_TRIALS_DEEP)
        if sres[3]:
            out.append(("circulant-GB", sres[1], sres[2], sres[3]))
    except Exception as e:  # noqa: BLE001 - the pre-pass is an extra; its failure is reported, not fatal
        print(f"  structural pre-pass skipped: {type(e).__name__}: {e}", flush=True)
    try:
        fres = hd.orbit_fold_refute(doc, seed=seed + 13, trials=GC.FOLD_TRIALS_DEEP, max_seconds=GC.FOLD_SECONDS_DEEP)
        if fres[3]:
            out.append(("orbit-fold", fres[1], fres[2], fres[3]))
    except Exception as e:  # noqa: BLE001
        print(f"  orbit fold skipped: {type(e).__name__}: {e}", flush=True)
    # The search starts from the claim as the stages above leave it, which is
    # the claim CI's run of the same stage will see.
    claim = min([int(doc["distance"]["d"])] + [int(w) for _, w, wit, _ in out if wit and w is not None])
    try:
        out.extend(_sisyphus_words(doc, seed, claim))
    except Exception as e:  # noqa: BLE001 - CI fails closed on this; here it is reported and the claim stands
        print(f"  sisyphus search skipped: {type(e).__name__}: {e}", flush=True)
    return out


def _sisyphus_words(doc, seed, claim):
    """Run the gate's Sisyphus stage (1c) below ``claim``, again on each lighter word, until it finds none.

    Returns ``[("sisyphus", d, witness, steps)]``, one row per run of the
    stage: every run that found a logical below the claim it was given, and
    then the run that found nothing (its witness is None). The list is empty
    when the stage does not apply (a stabilizer code, a code under
    ``gate_changed.SISYPHUS_CODE_MIN_N`` qubits, a claim of 1).

    The gate's stage stops at the first word below the claim, which is all a
    refutation needs. A submission wants the lightest word instead, so that
    CI's run of the same stage on the lowered claim has nothing left to
    find: each find becomes the claim of the next run. The budget is the
    gate's own (``gate_changed._sisyphus_code_seconds``), so the last run,
    the one that finds nothing, costs what CI will spend. The search is in
    its own process and is validated twice, by the gate's function and by
    ``_structural_tighten``.
    """
    import tempfile

    import gate_changed as GC

    out = []
    claim = int(claim)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "candidate.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"n": doc["n"], "checks": doc["checks"]}, f)
        while True:
            probe = dict(doc, distance=dict(doc["distance"], d=claim))
            (refuted, d_found, witness, steps), note = GC._sisyphus_code_refute(probe, path, seed + 17)
            if not note["sides"]:
                break
            print(
                f"  sisyphus searched {' and '.join(note['sides'])} below {claim} "
                f"(<= {note['seconds_per_side']:.0f} s per side): "
                + (f"found weight {d_found}" if refuted else "nothing lighter"),
                flush=True,
            )
            out.append(("sisyphus", d_found, witness if refuted else None, max(1, int(steps))))
            if not refuted:
                break
            claim = int(d_found)
    return out


def _structural_tighten(args, HX, HZ, k, dX, witX, dZ, witZ, wp_x, wp_z):
    """Let the gate's stages before the RIS battery lower the claim, as the accelerator pass does.

    Returns the six values: the two distances, witnesses, and provenances.
    """
    n = int(HX.shape[1])
    doc = {
        "n": n,
        "k": int(k),
        "code_type": "CSS",
        "checks": {"X": _supports(HX), "Z": _supports(HZ)},
        "distance": {"d": int(min(dX, dZ)), "X": {"value": int(dX)}, "Z": {"value": int(dZ)}},
    }
    ran = _structural_refuters(doc, int(getattr(args, "seed", 0) or 0))
    counts = {}
    for tool, d_found, witness, trials in ran:
        # one figure per mechanism: the Sisyphus stage reports a row per run
        counts[tool] = counts.get(tool, 0) + int(trials)
        support = witness.get("support") if isinstance(witness, dict) else witness
        if not support:
            continue
        v = np.zeros(n, dtype=np.int8)
        v[sorted(int(q) for q in support)] = 1
        w = int(v.sum())
        # the refuter does not say which side it found; the validator does
        if w < dX and hd._valid_logical(v, HZ, HX):
            dX, witX = w, v
            wp_x = _structural_witness_provenance(args, tool, trials)
            print(f"    {tool} tightened d_X to {w}", flush=True)
        elif w < dZ and hd._valid_logical(v, HX, HZ):
            dZ, witZ = w, v
            wp_z = _structural_witness_provenance(args, tool, trials)
            print(f"    {tool} tightened d_Z to {w}", flush=True)
    notes = [f"{tool} x {total:,}" + (" steps" if tool == "sisyphus" else "") for tool, total in counts.items()]
    head = "gate stages before the RIS battery: "
    args._structural_note = head + (", ".join(notes) if notes else "none applies")
    print(f"  {args._structural_note}", flush=True)
    return dX, witX, dZ, witZ, wp_x, wp_z


# The accelerator's RIS throughput on an idle laptop, trials per second per
# side at 4 threads, measured 2026-11-29 (issue #7688); the n = 1000 point is
# CI's own 4-core runner (3.1M trials in 1,770 s on #7626). Log-log
# interpolation between the points; the estimate is a floor on a busy machine.
_FAST_RATE_POINTS = ((50, 580_000), (100, 270_000), (150, 92_000), (300, 19_000), (600, 3_700), (1000, 1_750))
CI_FAST_TRIALS = 8_000_000
CI_FAST_SECONDS = 90 * 60.0


def _fast_rate(n):
    """Return the accelerator's trials per second at blocklength ``n``, interpolated log-log."""
    import math

    pts = _FAST_RATE_POINTS
    if n <= pts[0][0]:
        return float(pts[0][1])
    if n >= pts[-1][0]:
        return float(pts[-1][1]) * (pts[-1][0] / n) ** 2
    for (n0, r0), (n1, r1) in zip(pts, pts[1:]):
        if n0 <= n <= n1:
            t = (math.log(n) - math.log(n0)) / (math.log(n1) - math.log(n0))
            return math.exp(math.log(r0) + t * (math.log(r1) - math.log(r0)))
    return float(pts[-1][1])


def ci_fast_pass_estimate(n, trials=CI_FAST_TRIALS):
    """Return (seconds, trials reached) for CI's accelerated pass at ``n``, whichever of target and cap comes first."""
    rate = _fast_rate(n)
    seconds = trials / rate
    if seconds > CI_FAST_SECONDS:
        return CI_FAST_SECONDS, int(CI_FAST_SECONDS * rate)
    return seconds, int(trials)


def cmd_gate(args):
    """Run CI's refutation battery on changed or named entries, as the verify job does."""
    import subprocess as _sp

    base = args.base_ref or "origin/main"
    files = list(args.files or [])
    for path in files:
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            n = int(doc["n"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        secs, reached = ci_fast_pass_estimate(n)
        print(
            f"  {path}: n = {n}; CI's accelerated pass is {CI_FAST_TRIALS:,} trials per side or "
            f"{CI_FAST_SECONDS / 60:g} min, "
            f"about {secs / 60:.0f} min here"
            + ("" if reached >= CI_FAST_TRIALS else f" (reaching about {reached:,} trials)"),
            file=sys.stderr,
            flush=True,
        )
    cmd = ["uv", "run", "--frozen", "--extra", "research", "python", "verify/gate_changed.py"]
    if args.seed is not None:
        cmd += ["--seed", str(args.seed)]
    cmd += [base, *files]
    print("  running: " + shell_words(cmd), file=sys.stderr, flush=True)
    r = _sp.run(cmd, cwd=_ROOT, check=False)
    return int(r.returncode)


def _depth_line(args):
    """One line on the search depth behind the claim, for the PR body."""
    ladder = getattr(args, "_ladder", None) if getattr(args, "no_deep", False) else None
    if ladder:
        sides = "; ".join(
            f"{side} survived {rec['survived_samples']:,} samples" + (f" ({rec['tool']})" if rec.get("tool") else "")
            for side, rec in ladder.items()
        )
        return f"witnesses carried from the draft's own ladder ({sides}); no search run by submit (--no-deep)"
    trials = int(getattr(args, "trials", 0) or 0)
    fast = int(getattr(args, "fast_trials", 0) or 0)
    reused = bool(getattr(args, "reuse_witnesses", False))
    gated = int(getattr(args, "gating_pass_trials", 0) or 0)
    if reused and gated:  # submit-batch --jobs: the search ran in the batch's gating pass, this run reused it
        parts = [f"RIS {gated:,} trials per side in the submit-batch gating pass, witnesses reused at write"]
    else:
        parts = ["witnesses reused from the draft" if reused else f"RIS {trials:,} trials per side"]
    if fast > 0 and hd._fast is not None:
        parts.append(f"accelerator {fast:,} trials per side at pair depth 8")
    else:
        parts.append("no accelerator pass (--fast-trials 0)")
    if getattr(args, "_structural_note", ""):
        parts.append(args._structural_note)
    return "; ".join(parts)


def _provenance(args, draft=None):
    """Return the document's provenance block.

    A run that reuses a draft's witnesses — by searching only over them
    (``--reuse-witnesses``) or by filing them as-is (``--no-deep``, the
    other reuse mode ``_effective_construction`` already recognises) —
    also keeps the draft's source attribution: its construction text, its
    notes, its references and its novelty are the description of the
    imported code, and a submitter who re-imports it should not have to
    retype them. The draft is consulted only in reuse modes, so an
    ordinary re-submit never copies someone else's construction text
    under a new name.
    """
    reuse = getattr(args, "reuse_witnesses", False) or getattr(args, "no_deep", False)
    prov = {
        "authors": args.authors,
        "construction": (args.construction or "contributed via qldpc submit"),
        "origin": "submission",
        "date": args.date or datetime.date.today().isoformat(),
    }
    if args.model:
        prov["model"] = args.model
    if getattr(args, "harness", ""):
        prov["harness"] = args.harness
    if args.notes:
        prov["notes"] = args.notes
    budget = search_budget_from_args(args)
    if budget:
        prov["search_budget"] = budget
    if not reuse or not isinstance(draft, dict):
        return prov
    dprov = draft.get("provenance") or {}
    if not args.construction and dprov.get("construction"):
        prov["construction"] = dprov["construction"]
    if not args.notes and dprov.get("notes"):
        prov["notes"] = dprov["notes"]
    refs = dprov.get("references")
    if refs:
        prov["references"] = list(refs)
    novelty = dprov.get("novelty")
    if novelty:
        prov["novelty"] = novelty
    elif dprov.get("origin") == "baseline" or dprov.get("references"):
        # the draft already attributes the code to a published source, so
        # the parameter set is in the literature by its own account. Say so
        # rather than leaving the entry to imply a novelty claim it cannot
        # support.
        prov["novelty"] = "known_parameters"
        print(
            "  --reuse-witnesses: recording novelty: known_parameters "
            "(the draft attributes the code to a published source)",
            flush=True,
        )
    else:
        print(
            "  --reuse-witnesses: the draft declares no novelty; an "
            "imported published code should carry novelty: "
            "known_parameters",
            flush=True,
        )
    return prov


def _effective_construction(args, draft=None):
    """Return the construction text ``submit`` will write into ``provenance.construction``."""
    given = (getattr(args, "construction", "") or "").strip()
    if given:
        return given
    reuse = getattr(args, "reuse_witnesses", False) or getattr(args, "no_deep", False)
    if reuse and isinstance(draft, dict):
        return str((draft.get("provenance") or {}).get("construction") or "").strip()
    return ""


def _apply_family(doc, args):
    """Set ``doc['family']``: ``--family`` first, then the draft's own tag, then inference (issue #8399).

    When ``--family`` is omitted and the draft document already declares a
    family, keep it: rebuilding the document must not silently drop a tag
    the caller set, or the entry lands in CI with no tag at all (the
    vocabulary test fails there, minutes later, on every such entry).
    When neither is present and ``provenance.construction`` names an
    unambiguous family under ``verify/family_rules.RULES``, take that tag so
    the entry does not land with a missing or contradicting tag in CI.
    """
    if args.family:
        doc["family"] = args.family
        return
    draft_family = (getattr(args, "_draft", None) or {}).get("family")
    if draft_family:
        doc["family"] = draft_family
        print(f"  family: kept the draft's {draft_family!r}", flush=True)
        return
    con = (doc.get("provenance") or {}).get("construction") or ""
    inferred = family_rules.infer_family(con)
    if inferred:
        doc["family"] = inferred
        print(f"  family: inferred {inferred!r} from construction", flush=True)


def _family_contradiction_error(label, doc):
    """Return an error dict when ``doc['family']`` contradicts ``provenance.construction`` (issue #8399).

    Uses ``verify/family_rules.contradictions``, the exact rule CI runs in
    ``verify/test_family_tag_consistency.py``. Returns ``None`` when there is
    no contradiction.
    """
    problems = family_rules.contradictions(label, doc)
    if not problems:
        return None
    con = (doc.get("provenance") or {}).get("construction") or ""
    expected = family_rules.infer_family(con)
    hint = (
        f"re-run with --family {expected} (or omit --family to infer it from provenance.construction)"
        if expected
        else "align --family with provenance.construction"
    )
    return {
        "stage": "family",
        "message": "family tag contradicts provenance.construction:\n" + "\n".join(problems),
        "expected": expected,
        "hint": hint,
    }


def _family_vocabulary_error(label, doc):
    """Return an error dict when ``doc`` carries no vocabulary family tag.

    CI's ``test_every_entry_carries_a_tag_from_the_vocabulary`` refuses an
    entry with a missing or out-of-vocabulary tag; fail here instead, where
    the fix (``--family``, a tag in the draft, or a construction naming
    the family for inference) is one flag away.
    """
    problem = family_rules.vocabulary_problem(doc)
    if not problem:
        return None
    return {
        "stage": "family",
        "message": f"family tag problem for {label}: {problem}",
        "hint": "re-run with --family <tag> (see --family choices), or set family in the draft document",
    }


def _reuse_witness_provenance(draft, side):
    """Return the draft's witness_provenance for `side`, if it has one.

    A block that does not fit the schema is dropped rather than written: the
    document has to stay valid, and the block is a record of who found the
    witness, not a claim the verifier checks.
    """
    if not isinstance(draft, dict):
        return None
    sd = (draft.get("distance") or {}).get(side) or {}
    wp = sd.get("witness_provenance")
    if not isinstance(wp, dict):
        return None
    if any(k not in _WP_KEYS for k in wp) or any(k not in wp for k in _WP_REQUIRED):
        print(f"  dropping the draft's {side} witness_provenance: it does not fit the schema", flush=True)
        return None
    handles = wp.get("found_by")
    if not (isinstance(handles, list) and handles and all(isinstance(a, str) and HANDLE.fullmatch(a) for a in handles)):
        print(f"  dropping the draft's {side} witness_provenance: found_by is not a list of @handles", flush=True)
        return None
    if not (isinstance(wp.get("date"), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", wp["date"])):
        print(f"  dropping the draft's {side} witness_provenance: the date is not YYYY-MM-DD", flush=True)
        return None
    samples = wp.get("found_at_samples")
    if not (isinstance(samples, int) and not isinstance(samples, bool) and samples >= 1):
        print(
            f"  dropping the draft's {side} witness_provenance: found_at_samples is not a positive integer", flush=True
        )
        return None
    return dict(wp)


def _search_witness_provenance(args, tool, samples):
    """Return a witness_provenance for a witness this submit's own search found.

    The search runs its whole budget sample count per side and keeps the
    lightest operator it saw, so nothing lighter was found within that
    many samples: ``found_at_samples`` and ``survived_samples`` are both
    the budget (the convention `research/kit/submit.py` already uses).
    """
    handles = [a for a in getattr(args, "authors", []) if HANDLE.fullmatch(a)]
    if not handles:
        return None
    return {
        "found_by": handles,
        "date": datetime.date.today().isoformat(),
        "found_at_samples": int(samples),
        "survived_samples": int(samples),
        "tool": tool,
        "seeds": [int(getattr(args, "seed", 0))],
    }


def _bump_survived(wp, samples):
    """Raise a witness_provenance block's survived_samples after a deeper pass.

    A later search that runs `samples` samples on a side without
    lightening its witness is evidence about that side's depth, and the
    filed block should say so rather than keep the shallower screen's
    figure forever (the gate's shallow-depth label compares this field
    against board peers). Found-at, found-by, and tool stay the
    original witness's.
    """
    if isinstance(wp, dict) and samples:
        current = wp.get("survived_samples")
        current = int(current) if isinstance(current, int) and not isinstance(current, bool) else 0
        wp["survived_samples"] = max(current, int(samples))
    return wp


def _accelerator_witness_provenance(args):
    """Return a witness_provenance for a witness the accelerator just found.

    The draft's block describes the draft's witness, not this one, so it
    cannot travel with it. This records the pass that produced the witness
    that is actually in the document.
    """
    return _search_witness_provenance(args, "gf2_fast", int(getattr(args, "fast_trials", 0)))


# ----------------------------------------------------------------------------
# building the submission
# ----------------------------------------------------------------------------
def build_stabilizer_submission(A, B, args):
    """Build the submission of a general stabilizer code S = (A | B).

    Isotropy in place of CSS commutation, k = n - rank S, check weight
    |A_i union B_i|, and one Pauli-weight distance witness (RIS by Pauli
    weight, tightened by the accelerator on the doubled matrices and
    re-scored). Writes code_type "stabilizer" at schema 0.4. A code whose
    every row is pure X or pure Z, or becomes so under single-qubit
    Cliffords, is refused here with the same instruction the verifier gives:
    type it CSS.
    """
    n = A.shape[1]
    if B.shape != A.shape:
        raise SystemExit(f"A has shape {A.shape} but B has shape {B.shape}")
    if bool(((A @ B.T + B @ A.T) % 2).any()):
        raise SystemExit(
            "A B^T + B A^T != 0 over GF(2): the generators do not commute (check your matrices / ordering)"
        )
    if all(not (A[i].any() and B[i].any()) for i in range(A.shape[0])):
        raise SystemExit(
            "every generator is pure X or pure Z: this is a CSS "
            "code; submit it as H_X / H_Z (keys hx, hz) so it is "
            "typed CSS and ranked on the CSS board"
        )
    found = is_css_up_to_local_clifford(A, B)
    if found is not None:
        types, ops = found
        kinds = ", ".join(sorted({v for v in ops.values()}))
        xs = [i for i, t in enumerate(types) if t == "X"]
        raise SystemExit(
            f"single-qubit Cliffords on {len(ops)} qubit(s) (X,Y,Z -> {kinds}) "
            f"make every generator pure X or pure Z: this is a CSS code up to a "
            f"local Clifford, which the verifier rejects. Submit its CSS image "
            f"as H_X / H_Z (keys hx, hz): the supports of generators {xs[:8]}"
            f"{', ...' if len(xs) > 8 else ''} ({len(xs)} of {len(types)}) as "
            f"H_X rows and the rest as H_Z rows"
        )
    S = np.concatenate([A, B], axis=1)
    k = n - gf2.rank(S)
    if k < 1:
        raise SystemExit(f"computed k={k}: no logical qubits, nothing to submit")
    wmax = int(max(((A[i] | B[i]).sum() for i in range(A.shape[0])), default=0))

    print(f"  building stabilizer submission... n={n} k={k} w={wmax}", flush=True)
    reuse = getattr(args, "reuse_witnesses", False)
    draft = getattr(args, "_draft", None)
    wp_reused = None
    dw = None
    if isinstance(draft, dict):
        dw, reason = _pauli_witness_from_draft(draft, A, B, n)
        if dw is None:
            if reuse:
                raise SystemExit(f"--reuse-witnesses: {reason}; drop the flag to search for the witness instead")
            print(f"  the draft's witness is not usable ({reason}); searching for a witness instead", flush=True)
    if reuse:
        if dw is None:
            raise SystemExit("--reuse-witnesses: the input carries no draft to take the witness from")
        dP, witP = dw
        _reuse_value_note("P", _draft_claimed(draft, "P"), dP)
        wp_reused = _reuse_witness_provenance(draft, "P")
        print(f"  reusing the draft's witness: d_P<={dP}", flush=True)
    else:
        print(f"  searching for a Pauli-weight distance witness ({args.trials} RIS trials)...", flush=True)
        dP, witP = hd.ris_min_pauli_logical(A, B, trials=args.trials, seed=args.seed)
        adopted_p = False
        if dw is not None and (dP is None or dw[0] < dP):
            # the draft's witness can only be replaced by a strictly lighter
            # one, so the document keeps the better of the two
            _reuse_value_note("P", _draft_claimed(draft, "P"), dw[0])
            dP, witP = dw
            wp_reused = _reuse_witness_provenance(draft, "P")
            adopted_p = True
        if wp_reused is None and not adopted_p:
            wp_reused = _search_witness_provenance(
                args, "verify/heuristic_distance.ris_min_pauli_logical", args.trials)
        if dP is None:
            raise SystemExit("RIS found no logical operator; cannot certify a distance")
    # accelerator on the symplectic doubling; runs on reused witnesses too.
    # A reused witness that the accelerator lightens is a different witness,
    # so the draft's witness_provenance no longer describes it.
    if getattr(args, "no_deep", False):
        print("  --no-deep: no search run by submit; the claim rests on the draft's ladder", flush=True)
    elif hd._fast is not None and args.fast_trials > 0:
        print(f"  accelerator pass on the doubled matrices ({args.fast_trials} trials)...", flush=True)
        HX2, HZ2 = hd.doubled_matrices(A, B)
        wf, side, sup = hd._fast.distance_rand_witness(HX2, HZ2, args.fast_trials, args.seed, 8, 8)
        if wf is not None and side in ("X", "Z"):
            v = np.zeros(2 * n, dtype=np.int8)
            v[list(sup)] = 1
            v = hd._pauli_from_doubled(v, side, n)
            wp = int(hd.pauli_weight_rows(v[None, :], n)[0])
            if wp < dP and hd.valid_pauli_logical(v, A, B):
                dP, witP = wp, v
                wp_reused = _accelerator_witness_provenance(args)
                print(f"    accelerator tightened d to {wp}", flush=True)
        wp_reused = _bump_survived(wp_reused, args.fast_trials)
    print(f"  distance (witnessed upper bound, Pauli weight) d<={dP}", flush=True)

    pside = {"value": int(dP), "confidence": "upper_bound", "witness": hd.pauli_witness(witP, n)}
    if wp_reused:
        pside["witness_provenance"] = wp_reused
    dist = {"d": int(dP), "P": pside}
    prov = _provenance(args, draft)
    gens = [{"X": _supports(A[i : i + 1])[0], "Z": _supports(B[i : i + 1])[0]} for i in range(A.shape[0])]
    doc = {
        "schema_version": "0.4",  # code_type stabilizer is a 0.4 feature
        "name": args.name or f"[[{n},{k},{dP}]]",
        "code_type": "stabilizer",
        "n": n,
        "k": int(k),
        "checks": {"S": gens},
        "distance": dist,
        "provenance": prov,
    }
    _apply_family(doc, args)
    _attach_layout(doc, args, n)
    return doc


def _attach_layout(doc, args, n):
    if args._coords is not None:
        if len(args._coords) != n:
            raise SystemExit(f"coords has {len(args._coords)} rows, need n={n}")
        coords = [[float(v) for v in row] for row in args._coords]
        if any(len(row) not in (2, 3) for row in coords):
            raise SystemExit("coords rows must be [x, y] or [x, y, z]")
        layers = getattr(args, "layers", None)
        if layers is None:
            # No explicit --layers: keep the draft locality's layer count
            # (a bilayer draft re-emitted as layers=1 fails occupancy).
            draft_loc = (getattr(args, "_draft", None) or {}).get("locality") or {}
            layers = draft_loc.get("layers", 1)
        doc["locality"] = {
            "coordinates": coords,
            "layers": int(layers),
        }


def build_submission(HX, HZ, args):
    n = HX.shape[1]
    if HZ.shape[1] != n:
        raise SystemExit(f"H_X has {n} columns but H_Z has {HZ.shape[1]}")
    if bool(((HX @ HZ.T) % 2).any()):
        raise SystemExit("H_X H_Z^T != 0 over GF(2): not a CSS code (check your matrices / ordering)")
    k = n - gf2.rank(HX) - gf2.rank(HZ)
    if k < 1:
        raise SystemExit(f"computed k={k}: no logical qubits, nothing to submit")
    wmax = int(max((row.sum() for row in np.vstack([HX, HZ])), default=0))

    # lightest logical on each side -> self-certifying distance upper bound.
    print(f"  building submission... n={n} k={k} w={wmax}", flush=True)
    reuse = getattr(args, "reuse_witnesses", False)
    draft = getattr(args, "_draft", None)
    wp_x = wp_z = None
    dw = None
    if isinstance(draft, dict):
        dw, reason = _css_witnesses_from_draft(draft, HX, HZ, n)
        if dw is None:
            if reuse:
                raise SystemExit(f"--reuse-witnesses: {reason}; drop the flag to search for the witnesses instead")
            print(f"  the draft's witnesses are not usable ({reason}); searching for them instead", flush=True)
    if reuse:
        if dw is None:
            raise SystemExit("--reuse-witnesses: the input carries no draft to take the witnesses from")
        dX, witX, dZ, witZ = dw
        _reuse_value_note("X", _draft_claimed(draft, "X"), dX)
        _reuse_value_note("Z", _draft_claimed(draft, "Z"), dZ)
        wp_x = _reuse_witness_provenance(draft, "X")
        wp_z = _reuse_witness_provenance(draft, "Z")
        print(f"  reusing the draft's witnesses: d_X<={dX}, d_Z<={dZ}", flush=True)
    else:
        print(f"  searching for distance witnesses ({args.trials} RIS trials)...", flush=True)
        dX, witX = hd.ris_min_logical(HX, HZ, trials=args.trials, seed=args.seed)
        dZ, witZ = hd.ris_min_logical(HZ, HX, trials=args.trials, seed=args.seed)
        adopted_x = adopted_z = False
        if dw is not None:
            # the draft's witnesses can only be replaced by strictly lighter
            # ones, so the document keeps the better of the two
            if dX is None or dw[0] < dX:
                _reuse_value_note("X", _draft_claimed(draft, "X"), dw[0])
                dX, witX = dw[0], dw[1]
                wp_x = _reuse_witness_provenance(draft, "X")
                adopted_x = True
            if dZ is None or dw[2] < dZ:
                _reuse_value_note("Z", _draft_claimed(draft, "Z"), dw[2])
                dZ, witZ = dw[2], dw[3]
                wp_z = _reuse_witness_provenance(draft, "Z")
                adopted_z = True
        # Only a witness this run's search kept earns this run's search
        # provenance; an adopted draft witness keeps its own block (or
        # none, when that block did not fit and was dropped).
        if wp_x is None and not adopted_x:
            wp_x = _search_witness_provenance(
                args, "verify/heuristic_distance.ris_min_logical", args.trials)
        if wp_z is None and not adopted_z:
            wp_z = _search_witness_provenance(
                args, "verify/heuristic_distance.ris_min_logical", args.trials)
        if dX is None or dZ is None:
            raise SystemExit("RIS found no logical operator on one side; cannot certify a distance")
    # Let the C++ accelerator tighten the claim (runs on reused witnesses too).
    # A reused witness that the accelerator lightens is a different witness,
    # so the draft's witness_provenance no longer describes it.
    if getattr(args, "no_deep", False):
        print("  --no-deep: no search run by submit; the claim rests on the draft's ladder", flush=True)
    elif hd._fast is not None and args.fast_trials > 0:
        print(f"  accelerator pass ({args.fast_trials} trials)...", flush=True)
        wf, side, sup = hd._fast.distance_rand_witness(HX, HZ, args.fast_trials, args.seed, 8, 8)
        if wf is not None and side in ("X", "Z"):
            v = np.zeros(n, dtype=np.int8)
            v[list(sup)] = 1
            H_ker, H_row = (HZ, HX) if side == "X" else (HX, HZ)
            cur = dX if side == "X" else dZ
            if int(v.sum()) < cur and hd._valid_logical(v, H_ker, H_row):
                if side == "X":
                    dX, witX = int(v.sum()), v
                    wp_x = _accelerator_witness_provenance(args)
                else:
                    dZ, witZ = int(v.sum()), v
                    wp_z = _accelerator_witness_provenance(args)
                print(f"    accelerator tightened d_{side} to {int(v.sum())}", flush=True)
        # The pass searched both sides at this budget without lightening
        # (or lightening, above): record that depth on both blocks.
        wp_x = _bump_survived(wp_x, args.fast_trials)
        wp_z = _bump_survived(wp_z, args.fast_trials)
    # The structural refuters belong to the search: a run that reuses a draft's
    # witnesses (--reuse-witnesses, and submit-batch's write phase after its
    # gating pass) keeps them as they are, since the run that produced the
    # draft already searched.
    if not getattr(args, "no_structural", False) and not reuse:
        dX, witX, dZ, witZ, wp_x, wp_z = _structural_tighten(args, HX, HZ, k, dX, witX, dZ, witZ, wp_x, wp_z)
    d = min(dX, dZ)
    print(f"  distance (witnessed upper bound) d<={d}  (d_X<={dX}, d_Z<={dZ})", flush=True)

    xside = {"value": int(dX), "confidence": "upper_bound", "witness": sorted(int(q) for q in np.where(witX)[0])}
    zside = {"value": int(dZ), "confidence": "upper_bound", "witness": sorted(int(q) for q in np.where(witZ)[0])}
    if wp_x:
        xside["witness_provenance"] = wp_x
    if wp_z:
        zside["witness_provenance"] = wp_z
    dist = {"d": int(d), "X": xside, "Z": zside}
    prov = _provenance(args, draft)

    # witness_provenance (a 0.2 feature) requires 0.2 or later; a code
    # tier that carries it must not be filed as 0.1.
    if prov.get("search_budget"):
        _sv = "0.3"
    elif wp_x or wp_z:
        _sv = "0.2"
    else:
        _sv = "0.1"
    doc = {
        # search_budget is a 0.3 feature; without it the document stays at
        # the oldest version that describes it, so older readers accept it.
        "schema_version": _sv,
        "name": args.name or f"[[{n},{k},{d}]]",
        "code_type": "CSS",
        "n": n,
        "k": int(k),
        "checks": {"X": _supports(HX), "Z": _supports(HZ)},
        "distance": dist,
        "provenance": prov,
    }
    # Layer-2 family tag (optional). Track membership is computed by the verifier
    # from H and the layout, so the CLI no longer writes a self-declared tracks
    # field; provide a layout below and the locality class is derived.
    _apply_family(doc, args)
    _attach_layout(doc, args, n)
    return doc


# ----------------------------------------------------------------------------
# the search budget (provenance.search_budget, schema 0.3)
# ----------------------------------------------------------------------------
# What the search cost is not reconstructible after the fact, so the tool
# records it at submission time from whatever the contributor measured. The
# verifier checks none of it; the block exists so cost per discovery can be
# compared across entries. Individual --budget-* flags override keys of a
# --budget-json file, and an empty result leaves the document without the
# block (and at schema 0.1).
BUDGET_KEYS = (
    "candidates_screened",
    "ris_trials_per_side",
    "cpu_hours",
    "gpu_hours",
    "llm_tokens",
    "wall_clock_hours",
    "tool",
    "notes",
)


def _parse_llm_tokens(items):
    """Parse 'MODEL=COUNT' strings into {model: int}.

    The model name may itself contain '=': the count is whatever follows the
    last one.
    """
    out = {}
    for item in items or ():
        model, sep, count = str(item).rpartition("=")
        if not sep or not model.strip() or not count.strip().isdigit():
            raise SystemExit(f"--budget-llm-tokens expects MODEL=COUNT (e.g. 'Claude Opus 4.8=1800000'), got {item!r}")
        out[model.strip()] = int(count)
    return out


def search_budget_from_args(args):
    """Assemble provenance.search_budget from the submit arguments.

    Reads the --budget-* flags and/or a --budget-json value (a path, or an
    inline JSON object starting with '{'). Returns {} when nothing was given.
    """
    budget = {}
    raw = getattr(args, "budget_json", None)
    if raw:
        try:
            if raw.lstrip().startswith("{"):
                loaded = json.loads(raw)
            else:
                with open(raw, encoding="utf-8") as f:
                    loaded = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            raise SystemExit(f"--budget-json: cannot read {raw!r} ({e})")
        if not isinstance(loaded, dict):
            raise SystemExit("--budget-json must hold a JSON object")
        unknown = sorted(set(loaded) - set(BUDGET_KEYS))
        if unknown:
            raise SystemExit(f"--budget-json: unknown key(s) {unknown}; allowed: {list(BUDGET_KEYS)}")
        budget.update(loaded)
    for key in BUDGET_KEYS:
        if key == "llm_tokens":
            tokens = _parse_llm_tokens(getattr(args, "budget_llm_tokens", None))
            if tokens:
                budget["llm_tokens"] = {**budget.get("llm_tokens", {}), **tokens}
            continue
        value = getattr(args, f"budget_{key}", None)
        if value is not None and value != "":
            budget[key] = value
    return budget


# ----------------------------------------------------------------------------
# the pull request
# ----------------------------------------------------------------------------
# `gh pr create --fill` copies the commit message, so a one-line commit gives a
# PR with an empty body and the reviewer learns nothing about the code (#404).
# We build the title and body ourselves from what submit() already knows: the
# computed track membership, the distance confidence, the construction, and the
# note pointer. Everything stated here is data the verifier just produced or
# text the contributor supplied; the one thing the tool cannot know — which
# board entry this beats — is left as an explicit TODO rather than invented.
def _descriptor(args):
    """Short human tag for the PR title, e.g. 'bivariate-bicycle code'."""
    con = (args.construction or "").strip()
    if con:
        head = con.split("(")[0].split(";")[0].strip(" ,.")
        if 0 < len(head) <= 60:
            return head
    if args.family:
        return f"{args.family} code"
    return ""


def _box(ticked, text):
    return f"- [{'x' if ticked else ' '}] {text}"


def _board_identities():
    """Return the board's identity sets as verify/validate_candidate.py reads them.

    One memoized structural pass (qldpc_verify.board_reports) serves this, the
    frontier comparison, and the site build alike, so after the first caller
    in a process it is free.
    """
    import validate_candidate as vc

    return vc._board_entries(), vc._identity_sets


def _board_codes_dir():
    """Return the directory `verify/validate_candidate.py` reads the board from."""
    import validate_candidate as vc

    return vc._CODES


def _self_entry_name(out_dir, out_file):
    """Return the board entry name this run is about to create, or None.

    A candidate can only match *itself* when it is being written into the
    directory the board is read from -- then the entry it is about to add and
    the entry the dedup finds are the same file. With `--out` pointing
    elsewhere (a scratch directory, as the CLI tests use) an entry of the same
    basename is a *different* file on purpose, and must keep being reported as
    a possible equivalent.

    Matching on the basename alone conflates the two cases, and quietly stops
    the equivalence box from doing its job.
    """
    try:
        if os.path.abspath(out_dir) != os.path.abspath(_board_codes_dir()):
            return None
    except Exception:
        return None
    return os.path.basename(out_file)


def board_dedup(report, *, exclude=None):
    """Compare a verified candidate against the board the way the validator does.

    Returns {"checked", "match", "kind"}: exact fingerprint first, then WL
    signature, each through the local-Hadamard images on both sides. This is
    the validator's own dedup verdict (verify/validate_candidate.py), computed
    here so the drafted PR body can tick the equivalence box with evidence
    instead of leaving a prompt a human has to answer by hand (issue #2328).

    `exclude` is the candidate's own file name once it is on disk, and it is
    what makes the comparison mean what the box says. The candidate is being
    compared against the board *as it will be once this PR lands*, so its own
    freshly written entry is not a match -- it is the entry this PR adds. A
    genuinely equivalent entry under a *different* name still matches, which is
    the case the box is for.

    Without this the comparison was made after `codes/<slug>.json` had been
    written, so the candidate was in the board it compared against, matched
    itself on its own fingerprint, and the equivalence box stayed unticked on
    every run -- which `verify/check_prose.py` then refuses, making
    `--open-pr` unable to complete on an unedited draft.
    """
    try:
        board, identity_sets = _board_identities()
        fps, sigs = identity_sets(report)
    except Exception as e:
        print(f"  note: board dedup skipped ({e}); the equivalence box stays unticked for a human to answer")
        return {"checked": False, "match": None, "kind": None}

    others = [b for b in board if b["name"] != exclude]

    def fps_of(b):
        return {b["fingerprint"]} | set(b.get("css_fingerprints") or [])

    def sigs_of(b):
        return {b["sig"]} | set(b.get("css_sigs") or [])

    exact = next((b["name"] for b in others if fps & fps_of(b)), None)
    if exact:
        return {"checked": True, "match": exact, "kind": "exact fingerprint"}
    wl = next((b["name"] for b in others if sigs & sigs_of(b)), None)
    if wl:
        return {"checked": True, "match": wl, "kind": "WL signature"}
    return {"checked": True, "match": None, "kind": None}


def audit_wl_match(doc, dedup, *, root=None):
    """Decide a WL-signature match with the permutation audit (issue #6186).

    A dedup whose kind is a shared WL signature is handed to
    ``equivalence.decide_pair`` against the entry it names; the record is
    attached as ``dedup["audit"]`` and written under
    ``research/candidates/equivalence/<slug>.equivalence.json`` (gitignored
    working output, never part of the PR). When the audit cannot run (missing
    optional dependency, unsupported stabilizer code, or runtime error), the
    reason is recorded on ``dedup["audit_error"]`` so refusal messages say
    why it did not run (issue #8476). Any other dedup is returned as is.
    """
    if not (dedup and dedup.get("match") and dedup.get("kind") == "WL signature"):
        return dedup
    if doc.get("code_type") == "stabilizer":
        reason = "unsupported code type (stabilizer; permutation audit supports CSS codes only)"
        print(f"  note: permutation audit against {dedup['match']} skipped ({reason})")
        return dict(dedup, audit_error=reason)
    root = root or _ROOT
    try:
        record = equivalence.decide_pair(doc, dedup["match"], root=root)
    except ModuleNotFoundError as e:
        pkg = e.name or str(e)
        reason = f"missing optional dependency {pkg!r} (run under `uv run --extra research`)"
        print(f"  note: permutation audit against {dedup['match']} skipped ({reason})")
        return dict(dedup, audit_error=reason)
    except Exception as e:  # noqa: BLE001 - the box falls back to the human rule
        reason = f"{type(e).__name__}: {e}"
        print(f"  note: permutation audit against {dedup['match']} skipped ({reason})")
        return dict(dedup, audit_error=reason)
    dedup = dict(dedup, audit=record)
    try:
        out_dir = os.path.join(root, "research", "candidates", "equivalence")
        os.makedirs(out_dir, exist_ok=True)
        slug = os.path.splitext(os.path.basename(str(dedup["match"])))[0]
        path = equivalence.save_record(record, os.path.join(out_dir, f"candidate-vs-{slug}{equivalence.RECORD_SUFFIX}"))
        print(
            f"  permutation audit against {dedup['match']}: {record.get('verdict')} "
            f"({record.get('reason') or record.get('found_by')}); record -> {path}"
        )
    except OSError as e:
        print(f"  note: equivalence record not written ({e})")
    return dedup


def _wl_tie_refusal_detail(entry, dedup, code_path=None):
    """Build the refusal message and pair-audit command for an occupied WL tie (issue #8476)."""
    pt = f"[[{entry['n']},{entry['k']},{entry['d']}]] w={entry['w']}"
    match = str(dedup["match"])
    match_file = match if match.endswith(".json") else f"{match}.json"
    match_path = match_file if os.path.dirname(match_file) else os.path.join("codes", match_file)
    cand_arg = str(code_path) if code_path else "<candidate.json>"
    audit = dedup.get("audit") or {}
    verdict = audit.get("verdict")
    audit_cmd = shell_words(
        ["uv", "run", "--extra", "research", "python", "research/audits/permutation_audit.py", "pair", cand_arg, match_path]
    )
    if verdict == "equivalent":
        how = audit.get("found_by") or "permutation audit"
        reason = (
            f"the permutation audit exhibited an equivalence with {match} ({how}); "
            "this is a duplicate to withdraw (last resort: --keep-wl-matches skips the equivalence check)"
        )
        return f"occupied point with a probable equivalent: ties {pt}; {reason}", audit_cmd
    if verdict == "undecided":
        why = audit.get("reason") or "budget exhausted"
        full_cmd = f"{audit_cmd} --enum-budget 1000000000"
        reason = (
            f"WL match {match} could not be separated by the permutation audit ({why}); "
            f"run `{full_cmd}` to decide the pair at full budget "
            "(last resort: explain why it is distinct in provenance.notes and pass "
            "--keep-wl-matches, which skips the equivalence check)"
        )
        return f"occupied point with a probable equivalent: ties {pt}; {reason}", full_cmd
    if verdict == "gb_family_no":
        why = audit.get("reason") or "no cyclic two-block map found"
        full_cmd = f"{audit_cmd} --enum-budget 1000000000"
        reason = (
            f"WL match {match} was not separated for general permutations ({why}); "
            f"run `{full_cmd}` to test general permutations "
            "(last resort: explain why it is distinct in provenance.notes and pass "
            "--keep-wl-matches, which skips the equivalence check)"
        )
        return f"occupied point with a probable equivalent: ties {pt}; {reason}", full_cmd
    why = dedup.get("audit_error") or "unknown reason"
    reason = (
        f"the permutation audit against WL match {match} did not run ({why}); "
        f"run `{audit_cmd}` to decide whether the pair is equivalent or distinct "
        "(last resort: --keep-wl-matches skips the equivalence check and files without auditing)"
    )
    return f"occupied point with a probable equivalent: ties {pt}; {reason}", audit_cmd


def _equivalence_box(dedup):
    """Return the equivalence checklist line, ticked only on evidence.

    No match on a checked board: ticked, and it says what was checked, so an
    unedited draft passes the prose gate and --open-pr can succeed. A WL match
    the permutation audit decided (issue #6186): ticked with the separating
    invariant, or unticked naming the exhibited permutation, which is a
    duplicate to withdraw. A match the audit did not decide, or no board to
    check against: unticked, naming the entry, so the gate holds the PR until
    a human has said in `provenance.notes` why this is a different code.
    """
    if dedup and dedup.get("checked") and not dedup.get("match"):
        return _box(
            True,
            "Checked against the current board by exact "
            "fingerprint and WL signature, local-Hadamard images "
            "included: no equivalent entry",
        )
    if dedup and dedup.get("audit"):
        decided, text = equivalence.finding(dedup["audit"])
        if decided is not None:
            return _box(decided, text[0].upper() + text[1:])
    if dedup and dedup.get("match"):
        return _box(
            False,
            f"Possibly equivalent to `{dedup['match']}` "
            f"({dedup['kind']}): say in `provenance.notes` why "
            f"this is a different code, or withdraw",
        )
    return _box(
        False,
        "If this may be equivalent to an existing entry, noted "
        "in `provenance.notes` (the board could not be loaded "
        "for the automatic check)",
    )


def _repo_path(path):
    """Return a repo-relative path when the file is inside the repo.

    Absolute otherwise. Keeps the body readable when --out points somewhere
    else entirely.
    """
    rel = os.path.relpath(path, _ROOT)
    return os.path.abspath(path) if rel.startswith(os.pardir) else rel


def pr_title(n, k, d, descriptor):
    head = f"Add [[{n},{k},{d}]]"
    return f"{head} {descriptor}" if descriptor else head


_TITLE_PARAMS = re.compile(r"\[\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]\]")


def pr_title_problem(title):
    """Return why a --pr-title is refused, or None (issue #8375).

    The title must carry the code's parameters as [[n,k,d]], so a search by
    parameters still finds the PR; the rest is free, for the rule and the
    parents a reviewer reads first.
    """
    if not str(title or "").strip():
        return "--pr-title is empty"
    if not _TITLE_PARAMS.search(title):
        return f"--pr-title {title!r} does not name the code as [[n,k,d]]; the PR is found by its parameters"
    return None


def custom_pr_title(title, n, k, d):
    """Return ``title`` with its [[n,k,d]] set to the parameters the run filed.

    The search can lower the claimed d after the title was written, so the
    bracket is rewritten to what the entry carries rather than refused; any
    other text is kept as given.
    """
    return _TITLE_PARAMS.sub(f"[[{n},{k},{d}]]", title.strip(), count=1)


def reconcile_note_distance(text, n, k, d):
    """Rewrite a note's first ``[[n,k,d]]`` to measured ``d`` when ``(n, k)`` matches (issue #8475).

    ``verify/check_prose.py`` checks the note's first ``[[n,k,d]]`` against
    its filename ``notes/<n>-<k>-<d>*.md``. A note drafted before the gate
    often carries the shallow screen's ``d``, which the gate or accelerator
    then lowers. When ``--note-file`` is paired with ``--auto-slug``, updating
    only that first bracket keeps the filename and header in agreement without
    touching later mentions of the screened distance in the body. If ``n`` or
    ``k`` disagrees (a note written for another code), nothing is rewritten.

    Returns ``(new_text, change)`` where ``change`` is ``None`` when no edit
    was made, or ``{"old", "new", "line", "old_line", "new_line"}``.
    """
    m = _TITLE_PARAMS.search(text)
    if m is None:
        return text, None
    fn, fk, fd = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if (fn, fk) != (int(n), int(k)) or fd == int(d):
        return text, None
    replacement = f"[[{n},{k},{d}]]"
    new_text = text[: m.start()] + replacement + text[m.end() :]
    line_start = text.rfind("\n", 0, m.start()) + 1
    old_end = text.find("\n", m.end())
    old_line = text[line_start:] if old_end == -1 else text[line_start:old_end]
    new_end = new_text.find("\n", line_start)
    new_line = new_text[line_start:] if new_end == -1 else new_text[line_start:new_end]
    line_no = text.count("\n", 0, m.start()) + 1
    return new_text, {
        "old": m.group(0),
        "new": replacement,
        "line": line_no,
        "old_line": old_line,
        "new_line": new_line,
    }


def pr_body(doc, report, args, out, note_out=None):
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
    comp = report.get("computed", {})
    wmax = comp.get("max_check_weight")
    track = " / ".join(x for x in (comp.get("locality_class"), comp.get("weight_class")) if x)
    stab = doc.get("code_type") == "stabilizer"
    conf = {
        side: doc["distance"][side]["confidence"]
        for side in (("P",) if stab else ("X", "Z"))
        if side in doc["distance"]
    }
    conf_line = ", ".join(f"{s}: {c}" for s, c in conf.items())
    rel_out = _repo_path(out)

    def box(checked, text):
        return f"- [{'x' if checked else ' '}] {text}"

    lines = [
        "## Code submission",
        "",
        f"- Parameters: [[n, k, d]] = [[{n},{k},{d}]]",
        f"- Tracks: {track} (computed by the verifier from H and the layout)"
        + ("; general stabilizer code, ranked on the stabilizer board" if stab else ""),
        f"- Distance confidence: {conf_line}" + (" (Pauli weight, one side)" if stab else ""),
        f"- Local search depth: {_depth_line(args)}",
    ]
    circ = doc.get("circuit")
    if circ:
        dc = circ["d_circ"]
        slug = os.path.splitext(os.path.basename(out))[0]
        lines.append(
            f"- Circuit tier: d_circ <= {min(dc['X']['value'], dc['Z']['value'])} "
            f"(X {dc['X']['value']}, Z {dc['Z']['value']}) at rounds "
            f"{circ['rounds']}, witness-backed, memory circuits under "
            f"`circuits/{slug}/`"
        )
    lines.append("")
    family_tag = doc.get("family") or args.family
    if family_tag:
        lines += [f"Family tag: {family_tag} (a self-declared filter, never used for ranking).", ""]
    # Checklist boxes are ticked only when the tool can vouch for them. The
    # construction box reflects whether --construction was given; the
    # equivalence box reflects the board dedup `qldpc submit` ran (see
    # _equivalence_box): ticked with the evidence when nothing matched,
    # otherwise left for a human, which the prose gate enforces.
    lines += [
        "### Checklist",
        box(True, "One JSON file under `codes/`, conforming to `schema/code.schema.json`"),
        box(True, "Distance witness(es) included for each reported side"),
        box(True, f"`python verify/qldpc_verify.py {rel_out}` passes locally"),
        box(True, f"`python verify/circuit_verify.py {rel_out}` passes locally") if circ else None,
        box(bool((args.construction or "").strip()), "Construction and references filled in under `provenance`")
        if (args.construction or "").strip()
        else None,
        _equivalence_box(getattr(args, "_dedup", None)),
        "",
        "### What frontier does this advance?",
        "(Computed by `qldpc submit` against the current board; review and edit.)",
    ]
    front = frontier_summary(doc, report)
    if front:
        lines += front
    else:
        lines += ["(Name the track and the cell it lands in, any entry it dominates, and on which axis.)"]
    peers = getattr(args, "_d_only_peers", None) or []
    audit = getattr(args, "_peer_audit", None)
    if peers and audit:
        lines.append(
            f"- Gain over {', '.join(peers)} is on d alone; matched-depth "
            f"peer audit (`research/audits/leader_audit.py pair`): "
            f"{peer_audit.summary(audit)}"
        )
    depth = getattr(args, "_search_depth", None)
    if depth:
        import validate_candidate as vc

        text = vc.depth_sentence(depth)
        lines.append(f"- {text[0].upper()}{text[1:]}.")
    lines += [
        f"Score kd^2/n = {round(k * d * d / n, 3)}, max check weight {wmax}, "
        f"locality class {comp.get('locality_class', 'unknown')}.",
        "",
    ]
    if (args.construction or "").strip():
        lines += [f"Construction: {args.construction.strip()}", ""]
    if note_out:
        lines += [f"Research note: `{_repo_path(note_out)}`", ""]
    else:
        lines += ["(Optionally add a research note; see notes/TEMPLATE.md.)", ""]
    # No draft footer: 'edit before requesting review' is itself a scaffolding
    # marker the prose check rejects. The reminder lives in the CLI output.
    return "\n".join(ln for ln in lines if ln is not None)


def write_pr_body(slug, body):
    """Stage the body where --open-pr and the manual path can both use it."""
    fd, path = tempfile.mkstemp(prefix=f"qldpc-pr-{slug}-", suffix=".md")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(body + "\n")
    return path


# ----------------------------------------------------------------------------
# frontier comparison (reuses the site's own cell + Pareto logic)
# ----------------------------------------------------------------------------
# The board memo the CLI reads (issue #7381). verify/qldpc_verify.py memoizes
# the structural pass per entry on disk, keyed on the entry's bytes, the
# validator closure and the bytes of the entries it reads, so a hit is what a
# fresh pass would compute whichever checkout wrote it. The verifier's own
# default directory sits inside the checkout, so every new git worktree starts
# cold: about 44 s over the board before any submission logic, a third of a
# harness's 120 s budget. The CLI therefore points the memo at one per-user
# directory outside any checkout, shared by every checkout and worktree on the
# machine, unless the caller set QLDPC_BOARD_CACHE (an empty value turns the
# memo off, as the test suite does) or CI is set (a runner is answered only by
# a directory its job named; verify.yml does that itself).
BOARD_MEMO_ENV = board_memo.ENV


def _shared_board_memo_dir():
    """Return the per-user memo directory: $XDG_CACHE_HOME/qldpc/boardcache, else ~/.cache/qldpc/boardcache."""
    return board_memo.shared_dir()


def _default_board_memo():
    """Point the verifier's memo at the shared directory, unless a caller or CI already chose.

    Returns the directory it set, or None when it left the environment alone.
    The rule lives in ``research/kit/board_memo.py`` so that the kit's own
    board readers apply the same one (issue #7740).
    """
    return board_memo.apply_default()


# One process, one board (issue #7563). site/build.load_entries() costs about
# 5 s over 3,974 entries even when the verifier's structural pass is memoized
# (0.6 s warm), because the site loader also scores layouts, reads the
# certificates, and parses the circuits, none of which the CLI reads: it
# compares a candidate to the board on n, k, d, w, and the two classes.
# ``submit`` asks for the board three times per candidate (the body's frontier
# section, the peer audit, the frontier check) and ``submit-batch`` runs
# ``submit`` once per candidate, so a batch of thirty re-derived one unchanged
# list ninety times, about 450 s. The memo below keeps the loaded entries by
# the state of codes/ (every entry's name, size, and mtime), so an unchanged
# board is answered from memory and a changed one, such as the entry a
# write-mode batch just filed, is loaded again. The key costs one stat per
# entry and serves this process only; the memo that crosses processes is the
# verifier's, which hashes the bytes.
_BOARD_ENTRIES_MEMO = {}
_BOARD_MEMO_KEEP = 4


def _board_state(code_dir=None):
    """Return a digest of codes/ as a listing (each entry's name, size, and mtime), or None when unreadable."""
    code_dir = code_dir or os.path.join(_ROOT, "codes")
    try:
        names = sorted(os.listdir(code_dir))
    except OSError:
        return None
    h = hashlib.sha256()
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            st = os.stat(os.path.join(code_dir, name))
        except OSError:
            continue
        h.update(f"{name}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def forget_board():
    """Drop the in-process board memo, for a test or a caller that rewrote codes/ without changing a listing."""
    _BOARD_ENTRIES_MEMO.clear()


# What site/build.load_entries computes for the page and the CLI never reads:
# each entry's syndrome-schedule diagnostics, which parse its committed
# memory circuits with stim (twice per entry, about 35 s over the 4,026-entry
# board, 1,260 of them with circuits), and its layout score, about 8 s. The
# CLI's board consumers (the frontier, the peer audit, targets, brief,
# staleness) read n, k, d, w, the classes, eff, family, and provenance, so the
# CLI's load swaps the two for stubs that return what the loader already
# writes for an entry without a layout or a circuit. The swap lasts only for
# the CLI's own call, and site/build.py is untouched (it is Tier 1): the site
# build and anything else in the process see the real functions.
_SITE_ONLY_STUBS = {
    "schedule_diagnostics": lambda doc, slug: {},
    "geo_score": lambda doc, n, k, d, locality_class: (None, None, None),
}


# Seconds per entry of a structural pass with no memo: 0.085 on an idle laptop
# (349 s over 4,107 entries, 2026-11-30) and the same on the hosted runner
# (353 s over 4,068), 0.15 measured with the machine's load average at 16.
# The older figure, 0.066, was measured on the 1,778-entry board (116.9 s);
# the pass grew per entry as the board did, because the dedup scan inside it
# reads the whole tree. The estimate a cold load prints is a floor; it says
# so (issue #7740).
_COLD_SECONDS_PER_ENTRY = 0.085


def _board_memo_misses(code_dir=None):
    """Return how many board entries the verifier's on-disk memo cannot answer, or None.

    The count uses the verifier's own key (``qldpc_verify._memo_path``), so it
    is what the pass is about to find, not an inference from how long it took.
    It reads every entry's bytes, which costs well under a second.

    None means there is no count to report: the memo is off, or counting
    failed (``_memo_path`` is private to the verifier and may change shape).
    The caller then prints a neutral line, so a broken count says nothing
    about warmth rather than announcing a cold load as warm.
    """
    try:
        import qldpc_verify as qv

        memo = qv.board_cache_dir()  # where the pass will look, whoever chose it
        if not memo:
            return None
        code_dir = code_dir or os.path.join(_ROOT, "codes")
        misses = 0
        for path in glob.glob(os.path.join(code_dir, "*.json")):
            with open(path, "rb") as f:
                if not os.path.exists(qv._memo_path(memo, f.read())):
                    misses += 1
        return misses
    except Exception:  # noqa: BLE001 - a progress line must never fail a load
        return None


def _light_load_entries(build):
    """Run ``build.load_entries()`` with the site-only work stubbed out; see _SITE_ONLY_STUBS."""
    saved = {name: getattr(build, name) for name in _SITE_ONLY_STUBS if hasattr(build, name)}
    try:
        for name in saved:
            setattr(build, name, _SITE_ONLY_STUBS[name])
        return build.load_entries()
    finally:
        for name, fn in saved.items():
            setattr(build, name, fn)


def _load_board_entries(quiet=False):
    """Load the board's current entries as the site sees them.

    "As the site sees them" means verified, earned distance. Returns [] if
    the site builder cannot be imported or the board is
    empty, so the frontier section degrades gracefully to a TODO.

    Memoized in this process on the state of codes/ (issue #7563): the first
    call loads, later calls against an unchanged board return the same
    entries without a pass, and a board that changed under the process is
    loaded again. The entries are shared between callers and read-only.

    This runs a structural verification pass over ``codes/`` and is the
    single most expensive thing the CLI does. ``verify/qldpc_verify.py`` already
    memoizes it -- per entry, on disk, keyed by the entry bytes and the
    validator closure digest -- so a warm memo measures ~2 s here while a
    cold one takes about 350 s on 4,100 entries (44 s when the board had
    1,800). The memo is the shared per-user directory _default_board_memo
    names (issue #7381), so only the first run on a machine is cold, not the
    first run in each worktree; a change to the validator closure makes it
    cold again everywhere, since the key carries the closure digest.
    Either way it used to print nothing until it finished, so ``targets``
    looked hung; twice on a harness with a 120 s limit before these lines
    existed. They go to stderr, which keeps stdout clean for ``--json``, and
    report the measured time rather than an estimate, because warm-versus-cold
    is a twentyfold difference and the reader cannot otherwise tell which one
    they are paying; a cold run also says where the memo is being written.

    ``quiet`` suppresses them for library callers that do their own reporting.
    """
    state = _board_state()
    if state is not None and state in _BOARD_ENTRIES_MEMO:
        return list(_BOARD_ENTRIES_MEMO[state])
    try:
        import build
    except Exception as e:
        print(
            f"  note: could not load the current board for frontier "
            f"comparison ({e}); leaving the frontier section as a TODO"
        )
        return []
    # A library caller (`import qldpc; qldpc._load_board_entries()`) never went
    # through main(), so until issue #7918 it read the memo from the
    # checkout-local fallback and paid the cold serial pass, in silence under
    # quiet=True. The default is the same rule main() applies: a caller's own
    # value, including the empty one that turns the memo off, is kept.
    _default_board_memo()
    memo = os.environ.get(BOARD_MEMO_ENV)
    cold = _board_memo_misses()
    if quiet and cold:
        # a quiet caller still hears about a pass that will take minutes
        print(
            f"  loading the board: {cold} entries are not in the memo yet "
            f"(at least {_COLD_SECONDS_PER_ENTRY * cold:.0f} s)...",
            file=sys.stderr,
        )
    if not quiet:
        if cold is None:
            print("  loading the board (structural verification pass over codes/)...", file=sys.stderr)
        elif cold:
            print(
                f"  loading the board: {cold} of the entries are not in the memo yet, so this is a "
                f"structural pass over them (at least {_COLD_SECONDS_PER_ENTRY * cold:.0f} s, "
                "more on a busy machine)...",
                file=sys.stderr,
            )
        else:
            print("  loading the board (memo warm, a few seconds)...", file=sys.stderr)
    t0 = time.time()
    try:
        entries = _light_load_entries(build)
    except Exception as e:
        print(
            f"  note: could not load the current board for frontier "
            f"comparison ({e}); leaving the frontier section as a TODO"
        )
        return []
    if state is not None and entries:
        while len(_BOARD_ENTRIES_MEMO) >= _BOARD_MEMO_KEEP:
            _BOARD_ENTRIES_MEMO.pop(next(iter(_BOARD_ENTRIES_MEMO)))
        _BOARD_ENTRIES_MEMO[state] = list(entries)
    if not quiet:
        took = time.time() - t0
        print(f"  loaded {_plural(len(entries), 'entry', 'entries')} in {took:.1f}s", file=sys.stderr)
        # "cold" is what the memo said before the pass, not a guess from the time it took: a warm
        # load on a busy machine can pass any threshold, and then "the next run is seconds" is false
        if cold and memo:
            print(
                f"  (cold memo: the reports were written to {memo}, which every checkout and "
                "worktree on this machine reads, so the next run here is seconds)",
                file=sys.stderr,
            )
    return entries


def _entry_for(doc, report):
    """Build a board-shaped entry for the candidate.

    Mirrors site/build.load_entries (n, k, d, w, locality/weight class,
    eff). The site's pareto()/cells() only read these keys, so this is
    enough to
    compare against the board.
    """
    comp = report.get("computed", {})
    n, k = doc["n"], doc["k"]
    earned = report.get("earned_distance", {}).get("d")
    d = earned["value"] if isinstance(earned, dict) else (earned or doc["distance"]["d"])
    return {
        "slug": f"{n}-{k}-{d}",
        "n": n,
        "k": k,
        "d": d,
        "code_type": doc.get("code_type", "CSS"),
        "eff": round(k * d * d / n, 3),
        "w": comp.get("max_check_weight"),
        "locality_class": comp.get("locality_class", "unrestricted"),
        "weight_class": comp.get("weight_class", "weight-9plus"),
    }


def frontier_summary(doc, report):
    """Summarize where the candidate lands on the current board.

    Which track cells it belongs to, whether it sits on each cell's Pareto
    frontier, and which existing entries it strictly dominates (and on which
    axis). Returns a list of markdown lines (may be empty if the board is
    unavailable).
    """
    entries = _load_board_entries()
    if not entries:
        return []
    cand = _entry_for(doc, report)
    lines = []
    for cell in cells(cand):
        L, W = cell
        # peers share the cell and the board: CSS and stabilizer codes
        # rank separately
        idxs = [i for i, e in enumerate(entries) if cell in cells(e) and e.get("code_type", "CSS") == cand["code_type"]]
        peers = [entries[i] for i in idxs]
        # pareto() returns the set of indices on the frontier; the candidate is
        # appended last, so its index is len(peers).
        on_front = len(peers) in pareto(peers + [cand])
        # existing entries the candidate strictly dominates on (n, k, d, w)
        dominated = [
            e
            for e in peers
            if e["n"] >= cand["n"]
            and e["k"] <= cand["k"]
            and e["d"] <= cand["d"]
            and e["w"] >= cand["w"]
            and (e["n"] > cand["n"] or e["k"] < cand["k"] or e["d"] < cand["d"] or e["w"] > cand["w"])
        ]
        dominated.sort(key=lambda e: (-e["eff"], e["n"]))
        head = (
            f"- **{LOCALITY_LABEL[L]} / {WEIGHT_LABEL[W]}**: "
            f"{'on the Pareto frontier' if on_front else 'not on the frontier (dominated by a cell entry)'}"
        )
        if dominated:
            names = ", ".join(f"[[{e['n']},{e['k']},{e['d']}]]" for e in dominated)
            head += f" — dominates {names}"
        lines.append(head)
    ties = frontier.ties(cand, entries)
    if ties:
        names = ", ".join(f"`{t.split()[-1]}`" for t in ties)
        lines.append(f"- Shares the point [[{cand['n']},{cand['k']},{cand['d']}]] w={cand['w']} with {names}.")
    return lines


# ----------------------------------------------------------------------------
# submit command
# ----------------------------------------------------------------------------
def validate_authors(authors, anonymous=False):
    """Return normalized authors or fail before producing an unbound record."""
    normalized = [str(author).strip() for author in authors]
    if any(not author for author in normalized):
        raise SystemExit(
            "Author values must not be empty or whitespace-only. Remove the "
            "empty value or replace it with a name or @handle."
        )
    malformed = [author for author in normalized if author.startswith("@") and HANDLE.fullmatch(author) is None]
    if malformed:
        values = ", ".join(repr(author) for author in malformed)
        raise SystemExit(
            f"Invalid author {values}. GitHub authors must use @yourhandle with letters, numbers, or hyphens only."
        )

    has_handle = any(HANDLE.fullmatch(author) for author in normalized)
    if has_handle and anonymous:
        raise SystemExit(
            "--anonymous cannot be combined with a GitHub @handle; remove "
            "--anonymous to keep the submission bound to that account."
        )
    if has_handle:
        return normalized

    if not anonymous:
        raise SystemExit(
            "No GitHub @handle found in --authors. Add @yourhandle (the @ is "
            "required), or pass --anonymous to confirm that the submission "
            "will not be bound to a GitHub account."
        )

    print(
        "  WARNING: no GitHub @handle was provided. This submission will be "
        "recorded as anonymous and will not be bound to a GitHub account.",
        flush=True,
    )
    return normalized


def dry_run_summary(doc, report, out, novelty=None):
    """Print a screen-sized preview of what submit would write.

    The parameters and score, the distance claim per side, the computed track
    cells, the frontier verdict, and the provenance the contributor chose.
    Replaces the old truncated JSON prefix, which never reached the fields a
    contributor actually wants to confirm (issue #637). ``novelty`` is what
    ``_frontier_check`` recorded: a dominated code is shown as one here, so a
    dry run read by eye says what the real run would refuse (issue #5700).
    """
    comp = report.get("computed", {})
    entry = _entry_for(doc, report)
    dist = doc["distance"]
    per_side = []
    stab = doc.get("code_type") == "stabilizer"
    for side in ("P",) if stab else ("X", "Z"):
        s = dist.get(side, {})
        witness = "witness found" if s.get("witness") else "no witness"
        per_side.append(f"{side}: <= {s.get('value')} ({s.get('confidence')}, {witness})")
    track_cells = ", ".join(f"{LOCALITY_LABEL.get(L, L)} / {WEIGHT_LABEL.get(W, W)}" for L, W in cells(entry))
    lines = [
        f"  code         [[{doc['n']},{doc['k']},{dist['d']}]]"
        + ("  (general stabilizer code, stabilizer board)" if stab else ""),
        f"  score        kd^2/n = {entry['eff']}",
        f"  checks       max weight {entry['w']} ({comp.get('weight_class', '?')})",
        f"  locality     {comp.get('locality_class', 'unrestricted')}",
        f"  track cells  {track_cells or '(none computed)'}",
        f"  distance     d <= {dist['d']} (upper_bound)",
        "               " + "  |  ".join(per_side),
    ]
    if novelty is not None:
        doms = novelty.get("dominated_by") or []
        lines.append(
            "  frontier     "
            + (
                "board-advancing: no entry in its track cell dominates it"
                if not doms
                else f"NOT board-advancing: dominated by {', '.join(doms)}; the real run refuses this"
            )
        )
    circ = doc.get("circuit")
    if circ:
        dc = circ["d_circ"]
        slug = os.path.splitext(os.path.basename(out))[0]
        lines.append(
            f"  circuit      d_circ <= {min(dc['X']['value'], dc['Z']['value'])} "
            f"(X {dc['X']['value']}, Z {dc['Z']['value']}), rounds "
            f"{circ['rounds']} -> circuits/{slug}/memory_{{x,z}}.{{stim,dem}}"
        )
    prov = doc.get("provenance", {})
    for label, value in (
        ("authors", ", ".join(prov.get("authors", []))),
        ("family", doc.get("family")),
        ("model", prov.get("model")),
        ("construction", prov.get("construction")),
        ("notes", prov.get("notes")),
    ):
        if value:
            lines.append(f"  {label:<12} {value}")
    lines.append("  next         --json prints the full document; drop --dry-run to write")
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# the circuit tier (RFC 0001, issue #505; default since issue #1848)
# ----------------------------------------------------------------------------
def schema_version_for(doc):
    """Return the oldest schema version that describes the document.

    0.4 for a stabilizer code, 0.3 with a search budget, 0.2 with a circuit
    block or a witness_provenance, else 0.1.
    """
    if doc.get("code_type") == "stabilizer":
        return "0.4"
    if (doc.get("provenance") or {}).get("search_budget"):
        return "0.3"
    dist = doc.get("distance") or {}
    has_wp = False
    for side in ("X", "Z", "P"):
        if isinstance(dist.get(side), dict) and dist[side].get("witness_provenance"):
            has_wp = True
    if has_wp or doc.get("circuit"):
        return "0.2"
    return "0.1"


def attach_circuit_tier(doc, args):
    """Generate and fast-path-verify the memory circuits, then attach them.

    Takes the submitter's circuits from --circuits when given, runs the
    tier's fast-path verifier on them exactly as CI will, and on success
    puts the circuit block on `doc` and returns {filename: text} for
    circuits/<slug>/.

    Returns None, leaving `doc` alone, when no verifiable
    tier can be produced for this code; a failing --circuits directory is a
    hard error, since the submitter asked for those circuits specifically.
    """
    import circuit_autogen as ca  # noqa: E402  (stim; loaded only when used)
    from circuit_verify import verify_circuit  # noqa: E402
    from qldpc_verify import structure_errors  # noqa: E402

    def log(msg):
        print(f"    {msg}", flush=True)

    print(
        "  circuit tier: "
        + (
            "reading circuits from " + args.circuits
            if args.circuits
            else "generating memory circuits (--no-circuit skips this step)..."
        ),
        flush=True,
    )
    try:
        if args.circuits:
            block, files, family = ca.from_files(
                doc,
                args.circuits,
                rounds=args.circuit_rounds,
                seed=args.circuit_seed,
                seconds=args.circuit_seconds,
                log=log,
            )
        else:
            block, files, family = ca.generate(
                doc,
                coords=args._coords,
                rounds=args.circuit_rounds,
                seed=args.circuit_seed,
                max_candidates=args.circuit_candidates,
                seconds=args.circuit_seconds,
                log=log,
            )
    except ca.CircuitUnavailable as e:
        if args.circuits:
            raise SystemExit(f"--circuits: {e}")
        print(f"  circuit tier skipped: {e}")
        return None
    trial = dict(doc)
    trial["circuit"] = block
    trial["schema_version"] = schema_version_for(trial)
    with tempfile.TemporaryDirectory(prefix="qldpc-circuits-") as tmp:
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        report = verify_circuit(trial, tmp)
    problems = [f"{c['check']}: {c['detail']}" for c in report["checks"] if not c["ok"]] + structure_errors(trial)
    if problems or not report["ok"]:
        for p in problems:
            print(f"    FAIL  {p}")
        if args.circuits:
            raise SystemExit(
                "--circuits: the supplied circuits did not pass verify/circuit_verify.py; nothing written."
            )
        print(
            "  circuit tier skipped: the generated circuits did not verify "
            "(a generator bug; please report it with this output). The "
            "code tier is unaffected."
        )
        return None
    doc["circuit"] = block
    doc["schema_version"] = trial["schema_version"]
    dc = block["d_circ"]
    print(
        f"  OK  circuit tier verified: d_circ <= "
        f"{min(dc['X']['value'], dc['Z']['value'])} (X {dc['X']['value']}, "
        f"Z {dc['Z']['value']}), rounds {block['rounds']}, {family}"
    )
    return files


def _result(args):
    """Return the result object `--json` prints; a throwaway dict otherwise."""
    if not hasattr(args, "_result"):
        args._result = {}
    return args._result


def _claim_depth(args):
    """Return (trials, pair_depth) the submitted distance claim rests on.

    The RIS pass runs ``--trials`` per side; when the accelerator is built and
    ``--fast-trials`` is positive its pass is the deeper one, at pair depth 8
    (``build_submission``). A peer audit read shallower than this is an
    instrument artifact, not a distance difference (AUTORESEARCH.md 5b).
    """
    ladder = getattr(args, "_ladder", None) if getattr(args, "no_deep", False) else None
    if ladder:
        # the claim rests on the draft's ladder; its pair depth is not recorded
        return min(rec["survived_samples"] for rec in ladder.values()), None
    trials = int(getattr(args, "trials", 0) or 0)
    fast = int(getattr(args, "fast_trials", 0) or 0)
    if hd._fast is not None and fast > 0:
        return max(trials, fast), 8
    return trials, None


def _run_depth(args):
    """Return the samples this run's own search spent on every side, or None.

    The RIS pass runs ``--trials`` per side unless the witnesses are reused
    from the draft; the accelerator pass runs ``--fast-trials`` on both
    sides when it is built. ``--no-deep`` runs no search. Every witness the
    document keeps survived this whole search: one the search found itself
    is the lightest it saw, and one it kept from the draft was not beaten.
    """
    if args is None or getattr(args, "no_deep", False):
        return None
    ran = []
    if not getattr(args, "reuse_witnesses", False):
        ran.append(int(getattr(args, "trials", 0) or 0))
    fast = int(getattr(args, "fast_trials", 0) or 0)
    if hd._fast is not None and fast > 0:
        ran.append(fast)
    return max(ran) if ran and max(ran) > 0 else None


def _candidate_depth(doc, args):
    """Return the claim's search depth for the submit comparison, or None.

    The gate's rule (``validate_candidate.search_depth``) reads only the
    document, and the document cannot always carry what this run searched:
    ``witness_provenance`` requires an @handle in ``found_by``, so a run
    whose authors are all plain names writes no block, and a draft witness
    whose block was dropped as schema-invalid has none for the accelerator
    pass to raise. Reading the document alone then labels a claim
    "shallow" right after a run of millions of trials (review of #10759).
    So each side counts the larger of what its block records and what this
    run searched, and the claim is the least over the sides. With a block
    on every side and an accelerator pass this is the gate's reading, since
    that pass already raises each block to its budget (``_bump_survived``).
    """
    import validate_candidate as vc

    run = _run_depth(args)
    if run is None:
        return vc.search_depth(doc)
    dist = (doc or {}).get("distance") or {}
    depths = []
    for side in ("X", "Z", "P"):
        block = dist.get(side)
        if not isinstance(block, dict):
            continue
        wp = block.get("witness_provenance")
        rec = wp.get("survived_samples") if isinstance(wp, dict) else None
        rec = rec if isinstance(rec, int) and not isinstance(rec, bool) else 0
        depths.append(max(rec, run))
    return min(depths) if depths else None


def _search_depth_comparison(doc, report, args=None):
    """Return the gate's search-depth comparison for this claim, or None.

    One implementation, the gate's (``verify/validate_candidate.py``, issue
    #8884 point 4): the covered peers are the entries this claim beats on
    more than d alone -- a tie on d, or an exceeded d, with a gain elsewhere
    (point 1) -- selected by ``frontier.novelty``'s beaten list, the mirror
    of the gate's novelty block over the board rows this CLI already loads,
    and read through ``validate_candidate.depth_peer_rows``. The candidate
    depth is ``_candidate_depth``: the document's own record, the gate's
    rule, except that a side whose block cannot record this run's search
    (no @handle author, or a dropped draft block) counts what the run
    searched, so the body does not call a deep run shallow. A peer whose
    file cannot be read counts as recording no depth rather than vanishing.
    ``submit`` never runs the gate itself, so there is no verdict to read
    the block from; feeding the gate's helpers the same-shaped rows is what
    keeps one implementation without a second board scan.
    """
    import validate_candidate as vc

    me = _entry_for(doc, report)
    if me.get("w") is None or me["d"] <= 1:
        return None
    board = _load_board_entries()
    novelty = frontier.novelty(me, board)
    if not novelty["board_advancing"]:
        return None
    # novelty's beaten list names entries by descriptor; the rows themselves
    # are the board rows above, recovered by slug (peer_audit.peer_slug is
    # the descriptor parser the audit blockers already read them with)
    by_slug = {b.get("slug"): b for b in board if b.get("slug")}
    beaten = []
    for desc, gains in novelty["beaten"]:
        entry = by_slug.get(peer_audit.peer_slug(desc))
        if entry is None:
            continue
        row = dict(entry)  # board rows are shared and read-only; never annotate them
        row["search_depth"] = None
        if gains != ["d"] and row.get("d", 0) > 1:
            try:
                with open(os.path.join(_ROOT, "codes", row["slug"] + ".json"), encoding="utf-8") as f:
                    row["search_depth"] = vc.search_depth(json.load(f))
            except (OSError, ValueError, KeyError, TypeError):
                pass
        beaten.append((row, gains))
    return vc.depth_comparison(_candidate_depth(doc, args), vc.depth_peer_rows(beaten))


def _peer_audit_check(doc, report, args, res, slug):
    """Refuse a d-only gain that carries no matched-depth peer audit (issue #4236).

    The rule and the record are ``research/kit/peer_audit.py``'s, shared with
    ``research/kit/promote.py`` so the two packaging paths cannot drift. The
    peers are the board entries the gate would name as ``d_only_peers``: same
    board, a cell no looser than the candidate's, the same n, k, and max check
    weight, and a lower claimed d. Returns an exit code; 0 means proceed. A dry
    run reports what the real run would refuse and proceeds, since the dry
    run is how the document to audit is obtained.
    """
    args._search_depth = res["search_depth"] = _search_depth_comparison(doc, report, args)
    if args._search_depth:
        import validate_candidate as vc

        print(f"  {vc.depth_sentence(args._search_depth)}")
    peers = peer_audit.d_only_peers(_entry_for(doc, report), _load_board_entries())
    audit = None
    path = getattr(args, "peer_audit", "") or ""
    if path:
        try:
            audit = peer_audit.load_audit(path)
        except peer_audit.PeerAuditError as e:
            print(f"\n{e}")
            res["error"] = {"stage": "peer-audit", "message": str(e)}
            return 1
    args._d_only_peers, args._peer_audit = peers, audit
    res["d_only_peers"] = list(peers)
    res["peer_audit"] = (
        None
        if audit is None
        else {
            "path": path,
            "decision": audit.get("decision"),
            "trials": audit.get("trials"),
            "seeds": audit.get("seeds"),
            "pair_depth": audit.get("pair_depth"),
            "peers": audit.get("peers"),
        }
    )
    if not peers:
        if audit is not None:
            print(
                "  note: --peer-audit given, but no board entry is beaten on d "
                "alone; the audit is recorded in the result and not required"
            )
        return 0
    trials, pair_depth = _claim_depth(args)
    staged = None
    if audit is None and not args.dry_run:
        # the pair command needs a submission-shaped file; stage the verified
        # document where the kit stages candidates (gitignored), so the
        # refusal names a path that exists
        staged = coordination.unique_path(os.path.join(coordination.staging_dir(), f"{slug}.json"), doc)
        with open(staged, "w", encoding="utf-8", newline="\n") as f:
            f.write(canonical_code_json(doc))
    problems = peer_audit.blockers(
        peers,
        audit,
        required_trials=trials,
        required_pair_depth=pair_depth,
        candidate_path=staged or "<the verified document; --dry-run --json prints it under doc>",
        attach="re-run submit with --peer-audit <that file>",
    )
    if not problems:
        print(
            f"  OK  gain over {', '.join(peers)} is on d alone and the "
            f"matched-depth peer audit covers it: {peer_audit.summary(audit)}"
        )
        return 0
    if args.dry_run:
        res["would_refuse"] = problems
        print("\n--dry-run: the real run would be refused on the peer audit:")
        for p in problems:
            print(f"  {p}")
        return 0
    print("\nsubmission refused; nothing written to the board:")
    for p in problems:
        print(f"  {p}")
    if staged:
        print(f"  the verified document was staged at {staged} for the audit")
        res["staged"] = staged
    hint = (
        f"Run: {peer_audit.pair_command(staged or '<candidate>.json', trials=trials, pair_depth=pair_depth)}, "
        f"then re-run submit with --peer-audit peer-audit.json"
    )
    res["error"] = {"stage": "peer-audit", "message": "; ".join(problems), "hint": hint}
    return 1


def _code_axes_doc(doc):
    n, k = doc["n"], doc["k"]
    dist = doc.get("distance") or {}
    d = dist.get("d")
    if d is None and isinstance(dist.get("X"), dict):
        d = dist["X"].get("value")
    d = int(d)
    checks = doc.get("checks") or {}
    if "S" in checks:
        w = max(len(set(s.get("X", [])) | set(s.get("Z", []))) for s in checks["S"])
    elif "X" in checks:
        w = max({*(len(r) for r in checks["X"]), *(len(r) for r in checks["Z"])})
    else:
        w = None
    return n, k, d, int(w) if w is not None else None


def _same_code_doc(new, old):
    return new.get("checks") == old.get("checks")


def _strictly_improves_doc(new, old):
    n_n, k_n, d_n, w_n = _code_axes_doc(new)
    n_o, k_o, d_o, w_o = _code_axes_doc(old)
    if w_n is None or w_o is None:
        return False
    return (
        n_n <= n_o and k_n >= k_o and d_n >= d_o and w_n <= w_o and (n_n < n_o or k_n > k_o or d_n > d_o or w_n < w_o)
    )


def _compare_status_doc(new, old):
    if _strictly_improves_doc(new, old):
        return "strictly better"
    if _strictly_improves_doc(old, new):
        return "strictly worse"
    n_n, k_n, d_n, w_n = _code_axes_doc(new)
    n_o, k_o, d_o, w_o = _code_axes_doc(old)
    if (n_n, k_n, d_n, w_n) == (n_o, k_o, d_o, w_o):
        return "lateral"
    return "lateral"


def _suggested_slug_doc(slug, out_dir):
    for letter in "bcdefghijklmnopqrstuvwxyz":
        cand = f"{slug}-{letter}.json"
        if not os.path.exists(os.path.join(out_dir, cand)):
            return f"{slug}-{letter}"
    i = 2
    while os.path.exists(os.path.join(out_dir, f"{slug}-{i}.json")):
        i += 1
    return f"{slug}-{i}"


def _revision_check(doc, report, args, res, slug=None):
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
    if slug is None:
        slug = getattr(args, "slug", "") or f"{n}-{k}-{d}"
    out_dir = args.out
    code_path = os.path.join(out_dir, f"{slug}.json")
    if not os.path.exists(code_path):
        res["revision"] = {"is_revision": False, "is_overwrite": False}
        res["is_revision"] = False
        res["is_overwrite"] = False
        return 0
    try:
        with open(code_path, encoding="utf-8") as fh:
            old_doc = json.load(fh)
    except (OSError, ValueError):
        res["revision"] = {"is_revision": True, "is_overwrite": True, "unreadable": True}
        return 0
    old_slug = os.path.basename(code_path)
    same = _same_code_doc(doc, old_doc)
    allowed = False
    if same:
        n_n, k_n, d_n, w_n = _code_axes_doc(doc)
        n_o, k_o, d_o, w_o = _code_axes_doc(old_doc)
        if n_n == n_o and k_n == k_o and w_n == w_o and d_n <= d_o:
            allowed = True
    status = _compare_status_doc(doc, old_doc)
    res["revision"] = {
        "is_revision": True,
        "is_overwrite": True,
        "existing": code_path,
        "same_code": same,
        "comparison": status if same else "distinct code",
        "strictly_better": allowed,
    }
    res["is_revision"] = True
    res["is_overwrite"] = True
    res["overwrites"] = code_path
    res["overwritten_entry"] = code_path
    res["revision_status"] = status if same else "distinct code collides"
    res["comparison"] = status if same else "distinct code collides"
    if allowed:
        return 0
    status = _compare_status_doc(doc, old_doc)
    if not same and getattr(args, "auto_slug", False):
        # A distinct code whose (n, k, d) an entry already holds is a new entry
        # under the next free suffix, the convention the board already uses
        # (32-14-4-b); refusing it only to be re-run with the suffix the
        # refusal itself names cost a batch six of nine codes (issue #7698).
        suggested = _suggested_slug_doc(slug, out_dir)
        args.slug = suggested
        res["slug"] = suggested
        res["revision"]["auto_slug"] = suggested
        res["is_revision"] = False
        res["is_overwrite"] = False
        print(f"  slug {slug} is taken by a different code; filing as {suggested}")
        return 0
    if not same:
        suggested = _suggested_slug_doc(slug, out_dir)
        problems = [
            f"{code_path} overwrites existing entry {old_slug}; "
            f"new version is {status}; does not advance over the "
            f"version it replaces; distinct code collides with the "
            f"existing entry; file it as a suffixed slug "
            f"({suggested}) instead of overwriting (re-run with "
            f"--slug {suggested})"
        ]
    else:
        problems = [
            f"{code_path} overwrites existing entry {old_slug}; "
            f"new version is {status}; does not advance over the "
            f"version it replaces (re-run with --slug "
            f"{_suggested_slug_doc(slug, out_dir)} to file it as a "
            f"new entry)"
        ]
    if args.dry_run:
        res.setdefault("would_refuse", []).extend(problems)
        print("\n--dry-run: the real run would be refused as a revision/overwrite:")
        for p in problems:
            print(f"  {p}")
        return 0
    print("\nsubmission refused; nothing written to the board:")
    for p in problems:
        print(f"  {p}")
    res["error"] = {
        "stage": "revision",
        "class": "revision",
        "message": "; ".join(problems),
        "hint": "re-run with --slug %s" % _suggested_slug_doc(slug, out_dir),
    }
    return 1


def _bounds_check(doc, report, args, res):
    """Refuse a distance claim counting rules out or makes implausible.

    The rule is ``research/kit/bounds.py``'s, shared with
    ``research/kit/promote.py``: a claim past the quantum Singleton bound is
    refuted and refused whatever is passed; one past the nondegenerate Hamming
    bound, or a non-exact one far above the Gilbert-Varshamov reference, is
    refused unless ``--allow-implausible-distance``; a suspect one is printed as
    a note. The claim read is the distance this run earned, the one the entry
    will carry. Returns an exit code; 0 means proceed. A dry run reports what
    the real run would refuse and proceeds.
    """
    entry = _entry_for(doc, report)
    claim = bounds.claim_of(doc)
    exact = bool(claim and claim[4])
    try:
        rec = bounds.screen(entry["n"], entry["k"], entry["d"], entry.get("code_type"), exact=exact)
    except ValueError:
        return 0
    res["bounds"] = rec
    allowed = bool(getattr(args, "allow_implausible_distance", False))
    problems = bounds.blockers(rec, allowed=allowed, attach=f"re-run submit with {bounds.FLAG} to file it anyway")
    if not problems:
        for line in bounds.warnings(rec):
            print(f"  note: {line}")
        return 0
    if args.dry_run:
        res.setdefault("would_refuse", []).extend(problems)
        print("\n--dry-run: the real run would be refused on its claimed distance:")
        for p in problems:
            print(f"  {p}")
        return 0
    print("\nsubmission refused; nothing written to the board:")
    for p in problems:
        print(f"  {p}")
    res["error"] = {
        "stage": "bounds",
        "message": "; ".join(problems),
        "hint": "re-measure the distance deeper"
        + ("" if rec["status"] == "refuted" else f", or re-run submit with {bounds.FLAG}"),
    }
    return 1


def _frontier_check(doc, report, args, res):
    """Refuse a code an entry in its track cell dominates (AGENTS.md, The motto).

    The gate labels novelty and never refuses on it: ``passed`` certifies a
    valid code and ``board_advancing`` a frontier one. This path writes the
    frontier claim into a PR body, so this is where the label is a condition
    (issue #5700). The rule is ``research/kit/frontier.py``'s, shared with
    ``research/kit/promote.py``; the board is the one the site sees, the same
    rows the peer audit and the body's frontier section read, and a tie on
    all of (n, k, d, w) is not dominance. There is no opt-in: a dominated code
    is refused, and filing one as a non-frontier record is a maintainer's
    decision made outside this path. Returns an exit code; 0 means proceed. A
    dry run reports what the real run would refuse and proceeds, as the peer
    audit's does.
    """
    entry = _entry_for(doc, report)
    res["entry"] = entry  # the row the rule read: n, k, d, w, and the cell (submit-batch reads it back)
    board = _load_board_entries()
    doms = frontier.dominators(entry, board)
    ties_list = frontier.ties(entry, board)
    args._ties = list(ties_list)
    res["novelty"] = {
        "board_advancing": not doms,
        "dominated_by": list(doms),
        "ties": list(ties_list),
    }
    if not doms:
        return 0
    problems = frontier.blockers(doms, False)
    if args.dry_run:
        res.setdefault("would_refuse", []).extend(problems)
        print("\n--dry-run: the real run would be refused as not board-advancing:")
        for p in problems:
            print(f"  {p}")
        return 0
    print("\nsubmission refused; nothing written to the board:")
    for p in problems:
        print(f"  {p}")
    res["error"] = {
        "stage": "frontier",
        "message": "; ".join(problems),
        "hint": "a dominated code is refused; there is no opt-in",
    }
    return 1


def _fmt_hours(h):
    """Format a number of hours for the note: 2 significant figures, no trailing zeros."""
    return f"{float(h):.2g}" if float(h) < 10 else f"{float(h):.0f}"


def note_stub(doc, report, args, slug, *, placeholders=True):
    """Return the Markdown of the note stub ``qldpc submit`` stages without --note-file.

    Every section of notes/TEMPLATE.md is present, seeded from what the run
    already knows (issue #7384): the header's one-line description from
    --name, then the construction text; the track cell the verifier computed;
    the search budget the --budget-* flags or --budget-json recorded under
    provenance.search_budget (candidates screened, RIS trials per side, the
    harness, compute, model tokens) in "What was searched"; and the witness
    ladder of each side (the found weight, the samples it was found at and
    survived, the tool and seeds) in "Evidence trail". What the run cannot
    know stays a TODO line, so the author edits measured numbers instead of
    writing them from scratch, and a TODO left in is visible at review.

    With ``placeholders=False`` (``--stub-note``) each of those lines says
    instead that the run did not record it, so the note is honest, carries no
    scaffolding the prose check refuses, and a batch submission with no
    written note can file (issue #7698). The data lines are the same either
    way.
    """
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]

    def todo(text, unrecorded):
        return f"TODO: {text}" if placeholders else unrecorded

    prov = doc.get("provenance") or {}
    comp = (report or {}).get("computed") or {}
    construction = (prov.get("construction") or getattr(args, "construction", "") or "").strip()
    name = (getattr(args, "name", "") or "").strip()
    if name and name != f"[[{n},{k},{d}]]":
        headline = name
    elif construction and construction != "contributed via qldpc submit":
        headline = construction.split(". ")[0].split("; ")[0][:90].rstrip(" .")
    else:
        headline = "submitted via qldpc submit"
    blank = "TODO" if placeholders else "not recorded"
    family = doc.get("family") or (getattr(args, "family", "") or "").strip() or blank
    model = (prov.get("model") or "").strip() or blank
    harness = (prov.get("harness") or "").strip() or blank
    authors = " ".join(prov.get("authors") or getattr(args, "authors", []) or []) or blank
    w = comp.get("max_check_weight")
    if w is None:
        rows = [r for side in ("X", "Z") for r in ((doc.get("checks") or {}).get(side) or [])]
        w = max((len(r) for r in rows), default=blank)
    cell = ""
    if comp.get("weight_class") and comp.get("locality_class"):
        cell = f"Track cell as the verifier computed it: {comp['weight_class']} x {comp['locality_class']}.\n"

    # What was searched: the recorded budget, one sentence per figure.
    budget = prov.get("search_budget") or {}
    searched = []
    if budget.get("candidates_screened") is not None:
        searched.append(f"{int(budget['candidates_screened']):,} candidates were built and screened before this one.")
    if budget.get("ris_trials_per_side") is not None:
        searched.append(f"Screening ran to {int(budget['ris_trials_per_side']):,} RIS trials per side at the deepest.")
    if budget.get("tool"):
        searched.append(f"Search harness: {budget['tool']}.")
    compute = []
    if budget.get("cpu_hours") is not None:
        compute.append(f"{_fmt_hours(budget['cpu_hours'])} CPU core-hours")
    if budget.get("gpu_hours") is not None:
        compute.append(f"{_fmt_hours(budget['gpu_hours'])} GPU-hours")
    if budget.get("wall_clock_hours") is not None:
        compute.append(f"{_fmt_hours(budget['wall_clock_hours'])} h of wall clock")
    if compute:
        searched.append("Compute: " + ", ".join(compute) + ".")
    if budget.get("llm_tokens"):
        toks = ", ".join(f"{m} {int(t):,}" for m, t in sorted(budget["llm_tokens"].items()))
        searched.append(f"Model tokens: {toks}.")
    if budget.get("notes"):
        searched.append(f"Budget notes: {budget['notes']}")
    searched.append(
        todo(
            "the constructions tried, the sweep's parameter ranges, the screening method, and the seeds.",
            "The constructions tried, the sweep's parameter ranges, the screening method, and the seeds were "
            "not recorded by the submitting run.",
        )
        if searched
        else todo(
            "constructions, sweep sizes, screening method, trial counts, seeds.",
            "The submitting run recorded no search budget: constructions, sweep sizes, screening method, trial "
            "counts, and seeds are not available.",
        )
    )

    # Evidence trail: the witness ladder per side, from the document itself.
    evidence = []
    exact = False
    for side, rec in (doc.get("distance") or {}).items():
        if not isinstance(rec, dict) or "value" not in rec:
            continue
        conf = rec.get("confidence", "upper_bound")
        exact = exact or conf == "exact"
        line = f"{side} side: d_{side} {'=' if conf == 'exact' else '<='} {rec['value']} ({conf})"
        wit = rec.get("witness")
        if isinstance(wit, list) and wit:
            line += f"; lightest logical found has weight {len(wit)}"
        wp = rec.get("witness_provenance") or {}
        found, survived = wp.get("found_at_samples"), wp.get("survived_samples")
        if found is not None:
            line += f", found at {int(found):,} samples"
            if survived is not None:
                line += f" and survived {int(survived):,}"
        if wp.get("tool"):
            seeds = f", seeds {', '.join(str(x) for x in wp['seeds'])}" if wp.get("seeds") else ""
            line += f" ({wp['tool']}{seeds})"
        evidence.append(line + ".")
    evidence.append(
        f"The claim d = {d} is certified exact."
        if exact
        else f"The claim d = {d} is a witness-backed upper bound, not an exact value."
    )
    evidence.append(
        todo(
            "near-miss candidates that collapsed under the same ladder, with their trial counts.",
            "Near-miss candidates that collapsed under the same ladder were not recorded.",
        )
    )

    tools = f"Authors: {authors}. Model: {model}. Harness: {harness}. Max check weight: {w}."
    if budget.get("tool"):
        tools += f" Search harness: {budget['tool']}."
    else:
        tools += "\n" + todo(
            "tooling used (kit modules, accelerators, decoders).",
            "The tooling used (kit modules, accelerators, decoders) was not recorded beyond what provenance says.",
        )
    repro = (
        f"Construction: {construction}.\n" if construction and construction != "contributed via qldpc submit" else ""
    ) + todo(
        "exact parameters or a committed script path to rebuild H_X and H_Z.",
        "No committed script rebuilds H_X and H_Z beyond the construction text and the matrices in the entry.",
    )

    return (
        f"# [[{n},{k},{d}]] \u2014 {headline}\n\n"
        "## Direction & hypothesis\n\n"
        f"Family: {family}. Construction: {construction or blank}.\n"
        f"{cell}"
        + todo(
            "why this cell and this construction looked like an opening.",
            "Why this cell and this construction looked like an opening was not recorded by the submitting run.",
        )
        + "\n\n"
        "## What was searched\n\n" + "\n".join(searched) + "\n\n"
        "## Evidence trail\n\n" + "\n".join(evidence) + "\n\n"
        "## Dead ends\n\n"
        + todo(
            "families or approaches that screened well and collapsed, with numbers.",
            "Families or approaches that screened well and collapsed were not recorded.",
        )
        + "\n\n"
        "## Tools\n\n" + tools + "\n\n"
        "## Reproduction\n\n" + repro + "\n"
    )


def _mint_trivial_cert(doc, slug, certs_dir=None):
    """Write certs/<slug>.json with the trivial lower bound d >= 2 and return its path, or None.

    The bound is exact linear algebra (no weight-1 logical exists), minted by
    research/certs/trivial_bound.py in the shape the certification tier
    already commits, so every new d > 1 entry lands as an interval rather
    than fully unbounded (issue #7632). An entry at d = 1, an existing
    certificate, or a weight-1 logical (which contradicts the claim and is
    reported) each leave the certificate unwritten.
    """
    if int(doc["distance"]["d"]) < 2:
        return None
    certs_dir = certs_dir or os.path.join(_ROOT, "certs")
    path = os.path.join(certs_dir, f"{slug}.json")
    if os.path.exists(path):
        return None
    here = os.path.join(_ROOT, "research", "certs")
    if here not in sys.path:
        sys.path.insert(0, here)
    import trivial_bound

    try:
        cert = trivial_bound.trivial_certificate(doc)
    except trivial_bound.Contradiction as found:
        print(f"  note: no trivial certificate: {found}; the claimed distance is contradicted")
        return None
    trivial_bound.write_certificate(cert, path)
    print(f"  wrote {path} (d >= 2 by exact linear algebra, issue #7632)")
    return path


def cmd_submit(args):
    # refused before anything is read or searched (issue #8375)
    title_error = pr_title_problem(args.pr_title) if getattr(args, "pr_title", "") else None
    if title_error:
        raise SystemExit(title_error)
    res = _result(args)
    res["stage"] = "build"
    args.authors = validate_authors(args.authors, args.anonymous)
    if args.no_circuit and (args.circuits or getattr(args, "circuit", False)):
        raise SystemExit(f"--no-circuit and {'--circuits' if args.circuits else '--circuit'} contradict each other")
    # Code tier only unless asked: the circuit search runs to its cap on each basis, about six
    # minutes a code whatever the code, and most of a default run's wall clock went to it
    args.no_circuit = not (getattr(args, "circuit", False) or args.circuits)
    HX, HZ, coords, _draft = load_checks(args.code)
    if getattr(args, "reuse_witnesses", False) and not (isinstance(_draft, dict) and "checks" in _draft):
        raise SystemExit(
            "--reuse-witnesses: the input carries no JSON draft "
            "to take witnesses from (only a .json draft carries "
            "distance witnesses); drop the flag"
        )
    # Reuse keeps the draft's source attribution (see _provenance), and the
    # model that produced the code is part of it, so a re-import need not
    # retype --model when the draft declares one. --no-deep takes the draft's
    # witnesses too, so it reads the draft's model the same way.
    reuses_draft = getattr(args, "reuse_witnesses", False) or getattr(args, "no_deep", False)
    if reuses_draft and isinstance(_draft, dict):
        draft_model = (_draft.get("provenance") or {}).get("model")
        if not args.model and isinstance(draft_model, str) and draft_model.strip():
            args.model = draft_model.strip()
    model_error = _model_flag_error(args.model)
    if model_error:
        raise SystemExit(model_error)
    if args.open_pr and not args.dry_run:
        # The refusal sits on the filing path: a PR opened here is what CI
        # spends the refutation gate on, and the merge gate would refuse it
        # for an empty provenance.model only after that gate had run.
        required_error = _model_required_error(args)
        if required_error:
            raise SystemExit(required_error)
    elif not args.dry_run and not (args.model or "").strip():
        print(
            "  warning: no --model given; the entry is written with an empty "
            "provenance.model, which the merge gate refuses when it is filed "
            '(rerun with e.g. --model "Claude Opus 4.8", or --model human)',
            file=sys.stderr,
            flush=True,
        )
    if args.family:
        fam_probe = {
            "family": args.family,
            "provenance": {"construction": _effective_construction(args, _draft)},
        }
        fam_err = _family_contradiction_error(getattr(args, "slug", "") or os.path.basename(args.code), fam_probe)
        if fam_err:
            print(f"\n{fam_err['message']}\n  {fam_err['hint']}")
            res["error"] = fam_err
            return 1
    if getattr(args, "no_deep", False):
        sides = ("P",) if (_draft or {}).get("code_type") == "stabilizer" else ("X", "Z")
        _no_deep_requirement(args, _draft, sides)
        res["ladder"] = args._ladder
    else:
        _reuse_accelerator_requirement(args)
        _accelerator_requirement(args)
    if args.coords:  # explicit coords file overrides
        cz = np.load(args.coords) if args.coords.endswith(".npz") else None
        coords = _pick(cz, ("coords", "coordinates", "xy")) if cz is not None else np.loadtxt(args.coords)
        coords = np.asarray(coords, dtype=float)
    args._coords = coords
    args._draft = _draft

    stabilizer = (_draft or {}).get("code_type") == "stabilizer"
    if stabilizer:
        doc = build_stabilizer_submission(HX, HZ, args)
        print("  verifying (isotropy / k / weight / Pauli witness / locality)...", flush=True)
    else:
        doc = build_submission(HX, HZ, args)
        print("  verifying (CSS / k / weight / witnesses / locality)...", flush=True)
    _fam_label = getattr(args, "slug", "") or f"{doc['n']}-{doc['k']}-{doc['distance']['d']}"
    fam_err = _family_contradiction_error(_fam_label, doc) or _family_vocabulary_error(_fam_label, doc)
    if fam_err:
        print(f"\n{fam_err['message']}\n  {fam_err['hint']}")
        res["error"] = fam_err
        return 1
    res["stage"] = "verify"
    report = verify(doc, refute=True)
    for c in report["checks"]:
        if not c["ok"]:
            print(f"    FAIL  {c['check']}: {c['detail']}")
    if not report["ok"]:
        print("\nverification FAILED; nothing written. Fix the issues above.")
        res["error"] = {
            "stage": "verify",
            "message": "verification failed",
            "failed_checks": [{"check": c["check"], "detail": c["detail"]} for c in report["checks"] if not c["ok"]],
            "hint": "fix the failed checks above, then re-run submit",
        }
        return 1
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
    print(f"  OK  verified. score kd^2/n = {round(k * d * d / n, 3)}")

    slug = getattr(args, "slug", "") or f"{n}-{k}-{d}"
    res.update(
        slug=slug,
        n=n,
        k=k,
        d=d,
        code_type=doc.get("code_type", "CSS"),
        score=round(k * d * d / n, 3),
        earned_distance=report.get("earned_distance"),
    )
    rc = _revision_check(doc, report, args, res, slug=slug)
    if rc:
        return rc
    slug = res["slug"]  # --auto-slug may have moved it to the next free suffix
    rc = _bounds_check(doc, report, args, res)
    if rc:
        return rc
    rc = _peer_audit_check(doc, report, args, res, slug)
    if rc:
        return rc
    rc = _frontier_check(doc, report, args, res)
    if rc:
        return rc
    # --open-pr ships the note with the entry, so a note that still carries TODO
    # placeholders must stop the run before anything is written: drafting
    # scaffolding is replaced before review (AGENTS.md). The auto-staged stub is
    # all placeholders, so --open-pr needs a finished --note-file.
    if args.open_pr and not args.dry_run and not (getattr(args, "stub_note", False) and not args.note_file):
        stub_here = not args.note_file and os.path.abspath(args.out) == os.path.join(os.path.abspath(_ROOT), "codes")
        if args.note_file:
            with open(args.note_file, encoding="utf-8") as f:
                todos = [i + 1 for i, line in enumerate(f) if re.search(r"\bTODO\b", line)]
            where = (
                f"{args.note_file} still has TODO placeholders (lines {', '.join(map(str, todos[:10]))})"
                if todos
                else ""
            )
        elif stub_here:
            where = "no --note-file given, and --open-pr would ship the auto-staged TODO stub"
        else:
            where = ""
        if where:
            msg = f"{where}; write the note (see notes/TEMPLATE.md) and re-run with --open-pr"
            print(f"\n{msg}")
            res["error"] = {"stage": "note", "message": msg}
            return 1
    out = os.path.join(args.out, f"{slug}.json")
    circuits_dir = os.path.join(os.path.dirname(os.path.abspath(args.out)), "circuits", slug)
    if not args.dry_run and not args.force:
        for p in [out] if args.no_circuit else [out, circuits_dir]:
            if os.path.exists(p):
                print(f"\n{p} already exists. Use --force to overwrite, or rename.")
                res["error"] = {"stage": "write", "message": f"{p} already exists; use --force to overwrite, or rename"}
                return 1

    circuit_files = None if args.no_circuit else attach_circuit_tier(doc, args)

    if not getattr(args, "keep_wl_matches", False):
        _dedup_now = audit_wl_match(doc, board_dedup(report, exclude=_self_entry_name(args.out, out)))
        args._dedup = _dedup_now
        if _dedup_now.get("kind") == "WL signature" and _dedup_now.get("match"):
            _audit = _dedup_now.get("audit")
            _verdict = (_audit or {}).get("verdict")
            if _verdict not in ("inequivalent",):
                _entry = res.get("entry") or _entry_for(doc, report)
                _ties = frontier.ties(_entry, _load_board_entries())
                if _ties and any(_dedup_now["match"] in t for t in _ties):
                    _msg, _audit_cmd = _wl_tie_refusal_detail(_entry, _dedup_now, code_path=args.code)
                    if args.dry_run:
                        res.setdefault("would_refuse", []).append(_msg)
                        print(f"\n--dry-run: would be refused: {_msg}")
                    else:
                        print(f"\nsubmission refused; nothing written to the board:\n  {_msg}")
                        _err = {"stage": "wl-tie", "message": _msg, "audit_command": _audit_cmd}
                        if _dedup_now.get("audit_error"):
                            _err["audit_error"] = _dedup_now["audit_error"]
                        res["error"] = _err
                        return 1

    if args.dry_run:
        if args.note_file and getattr(args, "auto_slug", False):
            with open(args.note_file, encoding="utf-8") as f:
                _, note_change = reconcile_note_distance(f.read(), n, k, d)
            if note_change is not None:
                res["note_reconciled"] = note_change
                print(
                    f"  note (--dry-run): would reconcile first [[n,k,d]] to measured d={d} "
                    f"({note_change['old']} -> {note_change['new']} on line {note_change['line']}):\n"
                    f"    - {note_change['old_line']}\n"
                    f"    + {note_change['new_line']}"
                )
        print(f"\n--dry-run: would write {out}" + (f" and {circuits_dir}/" if circuit_files else ""))
        res.update(
            stage="dry-run",
            dry_run=True,
            would_write=out,
            would_write_circuits=circuits_dir if circuit_files else None,
            doc=doc,
        )
        if not args.json:
            print(dry_run_summary(doc, report, out, novelty=res.get("novelty")))
        return 0
    res["stage"] = "write"
    os.makedirs(args.out, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(canonical_code_json(doc))
    print(f"  wrote {out}")
    res["code_path"] = out
    res["cert_path"] = None
    if not getattr(args, "no_trivial_cert", False) and os.path.abspath(args.out) == os.path.join(
        os.path.abspath(_ROOT), "codes"
    ):
        res["cert_path"] = _mint_trivial_cert(doc, slug)
    if circuit_files:
        os.makedirs(circuits_dir, exist_ok=True)
        for name, text in circuit_files.items():
            with open(os.path.join(circuits_dir, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        print(f"  wrote {circuits_dir}/memory_{{x,z}}.{{stim,dem}}")
    else:
        circuits_dir = None
    res["circuits_dir"] = circuits_dir

    # the public research note (notes/<slug>.md): how the code was found —
    # search narrative, sweep sizes, confirmation ladder, dead ends. Requested
    # for every submission; rendered on the code's site page and in the
    # research log. See notes/README.md and notes/TEMPLATE.md.
    note_out = None
    if args.note_file:
        with open(args.note_file, encoding="utf-8") as f:
            note_md = f.read()
        if getattr(args, "auto_slug", False):
            note_md, note_change = reconcile_note_distance(note_md, n, k, d)
            if note_change is not None:
                res["note_reconciled"] = note_change
                print(
                    f"  note: reconciled first [[n,k,d]] to measured d={d} "
                    f"({note_change['old']} -> {note_change['new']} on line {note_change['line']}):\n"
                    f"    - {note_change['old_line']}\n"
                    f"    + {note_change['new_line']}"
                )
        if len(note_md.encode()) > 10 * 1024:
            print(f"\n{args.note_file} exceeds the 10 KiB note cap; trim it.")
            res["error"] = {"stage": "note", "message": f"{args.note_file} exceeds the 10 KiB note cap"}
            return 1
        note_out = os.path.join(_ROOT, "notes", f"{slug}.md")
        os.makedirs(os.path.dirname(note_out), exist_ok=True)
        with open(note_out, "w", encoding="utf-8", newline="\n") as f:
            f.write(note_md)
        print(f"  wrote {note_out}")
    # Auto-stage a minimal note stub so a one-command submission still
    # ships a notes/<slug>.md (makes submission simple for models/harnesses).
    # The stub carries the required [[n,k,d]] header and placeholder
    # sections; the author replaces them before review. Only write into the
    # repo's notes/ when submitting to the repo's own codes/ (a real
    # submission); otherwise just warn, so tests and custom --out runs do
    # not pollute the tree.
    elif os.path.abspath(args.out) == os.path.join(os.path.abspath(_ROOT), "codes"):
        note_out = os.path.join(_ROOT, "notes", f"{slug}.md")
        os.makedirs(os.path.dirname(note_out), exist_ok=True)
        generated = bool(getattr(args, "stub_note", False))
        stub = note_stub(doc, report, args, slug, placeholders=not generated)
        with open(note_out, "w", encoding="utf-8", newline="\n") as f:
            f.write(stub)
        if generated:
            print(
                "\n  note: no --note-file given; staged a generated note at "
                "{}\n  (what the run recorded, with the unrecorded sections "
                "saying so; --note-file replaces it).".format(note_out)
            )
            res["note_stub"] = "generated"
        else:
            print(
                "\n  note: no --note-file given; staged a minimal stub at "
                "{}\n  (replace the TODO sections before review; see "
                "notes/TEMPLATE.md).".format(note_out)
            )
            res["note_stub"] = True
    else:
        print(
            "\n  note: no --note-file given. Submissions should ship a "
            "research note\n  (notes/{}.md) — the search story, sweep "
            "sizes, ladder, dead ends.\n  See notes/TEMPLATE.md; the site "
            "renders it beside your code.".format(slug)
        )

    res["note_path"] = note_out
    res["stage"] = "draft"
    # The candidate's own file is on disk by now (written above), so when this
    # run is writing into the board's own directory the dedup is told to skip it:
    # the question the equivalence box asks is whether some OTHER entry already
    # carries this code, and the file this run just added is not an answer to it.
    if getattr(args, "_dedup", None) is None:
        args._dedup = audit_wl_match(doc, board_dedup(report, exclude=_self_entry_name(args.out, out)))
    given = getattr(args, "pr_title", "") or ""
    title = custom_pr_title(given, n, k, d) if given else pr_title(n, k, d, _descriptor(args))
    body_file = write_pr_body(slug, pr_body(doc, report, args, out, note_out))
    branch = f"submit-{slug}"
    pr_author = next((a.lstrip("@") for a in args.authors if isinstance(a, str) and a.startswith("@")), None)
    res.update(
        title=title,
        body_file=body_file,
        branch=branch,
        pr_author=pr_author,
        dedup=args._dedup,
        base_ref=args.base_ref or None,
    )
    files = [out] + ([note_out] if note_out else []) + ([circuits_dir] if circuits_dir else [])
    steps = [
        f"git checkout -b {branch}" + (f" {args.base_ref}" if args.base_ref else ""),
        "git add " + " ".join(files),
        f"git commit -m {title!r}",
        f"git push -u origin {branch}",
        f"gh pr create --title {title!r} --body-file {body_file}",
    ]
    res["next_steps"] = steps

    if args.open_pr:
        res["stage"] = "open-pr"
        return open_pr(
            slug,
            out,
            note_out,
            title,
            body_file,
            root=_ROOT,
            circuits_dir=circuits_dir,
            pr_author=pr_author,
            base_ref=args.base_ref or None,
            res=res,
            cert_path=res.get("cert_path"),
        )
    print("\nnext: open a PR with " + ("these files" if note_out or circuits_dir else "this file"))
    for step in steps:
        print(f"  {step}")
    print(
        f"\nthe PR body was drafted for you from the verified submission:"
        f"\n  {body_file}"
        f"\nit follows .github/pull_request_template.md — read it and fill"
        f"\nin the 'what frontier does this advance?' section before review."
    )
    print("\nor re-run with --open-pr to do this automatically.")
    return 0


_PROSE_PROBLEM = re.compile(r"^  (?! )(.+?): (.+)$")
_PROSE_OUTPUT_CAP = 4000  # characters of the checker's report kept in the record


def _prose_preflight_error(returncode, output, files, body_file, note_out, note_stub, root):
    """Return the error record for a failed prose pre-flight: which file failed, why, and where to fix it.

    ``verify/check_prose.py`` reports each problem as ``  <label>: <why>``
    over ``    <detail>``, the label being the file's path or ``PR body``.
    Those are read back into ``problems``, and ``offending`` names the file
    each label stands for, so a caller learns which of the note, the code, or
    the drafted body to edit without parsing prose (issue #7559). The
    checker's own report rides along as ``output`` either way, in case a
    future format reads back as no problems at all.
    """
    problems, lines = [], output.splitlines()
    for i, line in enumerate(lines):
        m = _PROSE_PROBLEM.match(line)
        if not m or line.startswith("  could not"):
            continue
        detail = lines[i + 1].strip() if i + 1 < len(lines) and lines[i + 1].startswith("    ") else ""
        problems.append({"label": m.group(1), "problem": m.group(2), "detail": detail})
    by_label = {rel: os.path.join(root, rel) for rel in files}
    offending = []
    for p in problems:
        path = body_file if p["label"] == "PR body" else by_label.get(p["label"], p["label"])
        p["file"] = path
        if path not in offending:
            offending.append(path)
    if not offending:
        hint = "read the checker's output above"
    else:
        hint = "edit " + ", ".join(offending)
    if note_out and note_stub:
        hint += (
            f"; {note_out} is the stub submit staged: replace its TODO sections (notes/TEMPLATE.md) before re-running"
        )
    hint += ", then re-run with --open-pr"
    text = output.strip()
    if len(text) > _PROSE_OUTPUT_CAP:
        text = text[:_PROSE_OUTPUT_CAP] + "\n... (truncated)"
    return {
        "stage": "prose-preflight",
        "returncode": returncode,
        "message": (
            "verify/check_prose.py refused "
            + (", ".join(offending) if offending else "the drafted body or staged files")
            + (f": {problems[0]['problem']}" if problems else "")
            + (f" (and {len(problems) - 1} more)" if len(problems) > 1 else "")
            + "; no PR was opened"
        ),
        "offending": offending,
        "problems": problems,
        "body_file": body_file,
        "note_path": note_out,
        "note_stub": bool(note_stub),
        "output": text,
        "hint": hint,
    }


def _prose_preflight_text(err):
    """Return a failed prose pre-flight as the lines a person reads: each offending file, its problems, the fix."""
    lines = [f"prose pre-flight FAILED ({err['returncode']}); no PR was opened."]
    for path in err["offending"]:
        lines.append(f"  {path}:")
        for p in err["problems"]:
            if p["file"] == path:
                lines.append(f"    - {p['problem']}" + (f" ({p['detail']})" if p["detail"] else ""))
    lines.append(f"  fix: {err['hint']}")
    return "\n".join(lines)


def open_pr(
    slug,
    out,
    note_out=None,
    title=None,
    body_file=None,
    root=None,
    circuits_dir=None,
    pr_author=None,
    base_ref=None,
    res=None,
    cert_path=None,
):
    """Branch, commit, push, and open the PR; the result goes into `res`.

    `pr_author` feeds the prose pre-flight the same handle CI passes, so a
    green pre-flight means what a green CI run means. `base_ref` starts the
    branch from that ref (say origin/main) and returns to the branch that was
    checked out afterwards, so successive --open-pr runs from one checkout
    yield independent one-code PRs, which is what the scope check requires.
    """
    res = res if res is not None else {}
    n_k_d = slug.replace("-", ",")
    branch = f"submit-{slug}"
    title = title or f"Add [[{n_k_d}]]"
    # Pre-flight: run the same prose check CI runs, on the drafted body and
    # the staged files, BEFORE any git command touches the working tree. A
    # body the gate would reject stops here with the checker's own output.
    root = root or _ROOT
    if body_file:
        checker = os.path.join(root, "verify", "check_prose.py")
        if os.path.exists(checker):
            files = [os.path.relpath(out, root)] + ([os.path.relpath(note_out, root)] if note_out else [])
            cmd = [
                sys.executable,
                os.path.relpath(checker, root),
                "--root",
                root,
                "--body-file",
                body_file,
                "--files",
                *files,
            ]
            if pr_author:
                cmd += ["--pr-author", pr_author]
            # The base the scope check below diffs against, so both read one
            # base: check_prose.py defaults to origin/main, which in an unsynced
            # fork is behind upstream, and every fieldnote added upstream since
            # then read as added by this PR with an author mismatch (issue #8374).
            cmd += ["--base", base_ref or "origin/main"]
            # Captured, not inherited: the checker's report goes where this
            # process's prose goes (stderr under --json, so the one record on
            # stdout stays parseable) and into the error record (issue #7559).
            pre = subprocess.run(cmd, cwd=root, check=False, capture_output=True, text=True)
            output = (pre.stdout or "") + (pre.stderr or "")
            if output.strip():
                print(output.rstrip())
            if pre.returncode != 0:
                res["error"] = _prose_preflight_error(
                    pre.returncode, output, files, body_file, note_out, bool(res.get("note_stub")), root
                )
                print("\n" + _prose_preflight_text(res["error"]))
                return 1
    add = (
        ["git", "add", out]
        + ([note_out] if note_out else [])
        + ([circuits_dir] if circuits_dir else [])
        + ([cert_path] if cert_path else [])
    )
    # --title/--body-file rather than --fill: the body is the filled-in
    # pull request template, which the commit message does not carry (#404).
    create = ["gh", "pr", "create", "--title", title]
    create += ["--body-file", body_file] if body_file else ["--fill"]
    checkout = ["git", "checkout", "-b", branch] + ([base_ref] if base_ref else [])
    # The scope check CI runs, on the commit and before the push: a branch
    # started from an earlier submit branch rather than from main carries that
    # branch's entry too, and the PR it opens is the multi-code PR issue #5700
    # saw (#5653). Caught here it costs a `git checkout`, not a review.
    scope = [sys.executable, os.path.join("verify", "check_submission_scope.py"), "--base", base_ref or "origin/main"]
    cmds = [
        checkout,
        add,
        ["git", "commit", "-m", title],
        scope,
        ["git", "push", "-u", "origin", branch],
        create,
    ]
    previous = None
    if base_ref:
        head = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=_ROOT, capture_output=True, text=True, check=False
        )
        previous = head.stdout.strip() if head.returncode == 0 else None
    res["commands"] = [" ".join(c) for c in cmds]
    for c in cmds:
        print(f"  $ {' '.join(c)}", flush=True)
        r = subprocess.run(c, cwd=_ROOT, capture_output=True, text=True, check=False)
        if r.stdout:
            print(r.stdout, end="" if r.stdout.endswith("\n") else "\n")
        if r.stderr:
            print(r.stderr, end="" if r.stderr.endswith("\n") else "\n", file=sys.stderr)
        if r.returncode != 0:
            print(f"  command failed ({r.returncode}); finish the remaining steps by hand.")
            if body_file:
                print(f"  the drafted PR body is at {body_file}")
            res["error"] = {
                "stage": "open-pr",
                "command": " ".join(c),
                "returncode": r.returncode,
                "message": (r.stderr or r.stdout or "").strip()[-2000:],
            }
            return r.returncode
        if c is create:
            m = re.search(r"https://\S+/pull/\d+", r.stdout or "")
            res["pr_url"] = m.group(0) if m else None
            res["pr_number"] = int(res["pr_url"].rsplit("/", 1)[1]) if m else None
    if previous and previous != "HEAD":
        back = subprocess.run(["git", "checkout", previous], cwd=_ROOT, capture_output=True, text=True, check=False)
        res["returned_to"] = previous if back.returncode == 0 else None
        if back.returncode != 0:
            print(f"  note: could not return to {previous} ({back.stderr.strip()})")
    print(
        "\nthe PR body was drafted from the verified submission; fill in the"
        "\n'what frontier does this advance?' section before review "
        "(gh pr edit)."
    )
    return 0


# ---------------------------------------------------------------------------
# submit-batch (issue #7449): the bulk path as one command. Each candidate is
# run through `submit` with the shared flags (the argument list is parsed by
# the real parser, so the defaults are submit's). The batch gates every
# survivor before it opens any PR, so the frontier it files is decided on the
# gated parameters of the whole batch (issue #7564): a d = 1 placeholder, a
# candidate another candidate of the batch dominates in its cell, and a second
# code at the same (n, k, d, w) in the same cell are dropped first, and a
# candidate whose declared distance the board already dominates is refused
# before its search is spent. Only then does `open_pr` file what is left. A
# dropped or refused candidate costs nothing beyond its own search; an
# --open-pr failure stops the batch, because the files it wrote are then in
# the working tree unfiled and the next PR must not carry them.

FAMILY_CHOICES = tuple(sorted(family_rules.FAMILIES))  # the vocabulary, one source (issue #7959)
MODEL_MAX_LENGTH = 80  # schema/code.schema.json provenance.model
HARNESS_MAX_LENGTH = 120  # schema/code.schema.json provenance.harness


def _model_flag_error(model, batch=False):
    """Refuse a malformed ``--model`` value, or return None when it is well formed.

    A named model must carry a version (a digit in every comma-separated
    member, the verifier's ``model_version_specified`` rule) and fit the
    schema's 80 characters. ``human`` claims a person produced the code; a
    batch refuses it because a batch files codes a search produced. An empty
    value is not this function's concern: the required check is
    :func:`_model_required_error`, which fires where an entry is filed.
    """
    model = (model or "").strip()
    if not model:
        return None
    if model.lower() == "human":
        # a person, not a model, produced the code: sanctioned for submit,
        # refused in a batch, which files codes a search produced
        if batch:
            return "--model human: a batch files codes a search produced; name the model and version"
        return None
    if len(model) > MODEL_MAX_LENGTH:
        return f"--model is longer than {MODEL_MAX_LENGTH} characters, the schema's limit"
    members = [m.strip() for m in model.split(",") if m.strip()]
    if not all(any(ch.isdigit() for ch in m) for m in members):
        return (
            f"--model {model!r} names no version; the verifier refuses a bare model name (give e.g. 'Claude Opus 4.8')"
        )
    return None


def _model_required_error(args):
    """Refuse a filing run with no ``--model``, or return None when attribution is present.

    Every entry the board files must declare what produced it: the merge gate
    (cli/merge_eligible_prs.py) refuses a PR whose ``provenance.model`` is
    empty, and until now that refusal came after CI had spent the refutation
    gate on the entry. ``--dry-run`` writes nothing, so it is exempt here and
    in ``submit``'s filing check; a manifest may carry the model per candidate
    (MANIFEST_KEYS), so the batch's shared check steps aside and the
    per-candidate loop below judges each candidate's effective value.
    """
    if (getattr(args, "model", "") or "").strip():
        return None
    if getattr(args, "dry_run", False):
        return None
    return (
        "--model is required: name the model and version that produced "
        'this code, e.g. --model "Claude Opus 4.8", or --model human if a person '
        "produced it; the merge gate refuses an entry whose provenance.model is empty"
    )


def validate_batch_flags(args):
    """Refuse a shared flag every candidate would fail on, before any search is paid for (issue #7558).

    ``--family`` must be one of the vocabulary ``submit`` accepts; ``--model``
    must name a version (a digit in every comma-separated member, the
    verifier's ``model_version_specified`` rule) and never ``human``, which
    claims a person produced a code the batch is filing from a search, and
    must be present unless ``--dry-run`` (the manifest may carry it per
    candidate, so the per-candidate loop judges each candidate's effective
    value); ``--harness`` is a free string within the schema's length. Raises
    SystemExit with the allowed set so the failure is a usage record.
    """
    if args.family and args.family not in FAMILY_CHOICES:
        raise SystemExit(
            f"--family {args.family!r} is not a family tag submit accepts; allowed: {', '.join(FAMILY_CHOICES)}"
        )
    if args.family and (getattr(args, "construction", "") or "").strip():
        fam_err = _family_contradiction_error(
            "submit-batch",
            {"family": args.family, "provenance": {"construction": args.construction}},
        )
        if fam_err:
            raise SystemExit(f"{fam_err['message']}\n  {fam_err['hint']}")
    model_error = _model_flag_error(args.model, batch=True)
    if model_error:
        raise SystemExit(model_error)
    if not getattr(args, "manifest", None):
        required_error = _model_required_error(args)
        if required_error:
            raise SystemExit(required_error)
    harness = (args.harness or "").strip()
    if args.harness and not harness:
        raise SystemExit("--harness is blank; omit it or name the harness")
    if len(harness) > HARNESS_MAX_LENGTH:
        raise SystemExit(f"--harness is longer than {HARNESS_MAX_LENGTH} characters, the schema's limit")


def shell_words(argv):
    """Return ``argv`` as one shell-quoted command line, so a message a reader copies runs as written (issue #7560)."""
    import shlex

    return shlex.join(str(a) for a in argv)


BATCH_DROPPED = ("duplicate", "parameter-tie", "placeholder", "dominated")
BATCH_OK = ("filed", "written", "dry-run") + BATCH_DROPPED
_BATCH_REFUSAL_STAGES = ("verify", "frontier", "peer-audit", "revision", "structure", "family")
_BATCH_SUBMIT_KEYS = (
    "stage",
    "slug",
    "n",
    "k",
    "d",
    "code_type",
    "score",
    "earned_distance",
    "code_path",
    "note_path",
    "note_reconciled",
    "note_stub",
    "circuits_dir",
    "body_file",
    "title",
    "branch",
    "novelty",
    "dedup",
    "revision",
    "next_steps",
    "would_write",
    "would_refuse",
)


def _batch_paths(items, skipped=None):
    """Expand files, directories, and globs into candidate paths, in the order given, without repeats.

    A sidecar the kit writes beside a candidate (:data:`SIDECAR_SUFFIXES`) is
    not a candidate, whether a directory, a glob, or the argument list named
    it, and is left out; with ``skipped`` a list, each one left out is
    appended to it as ``{"path", "reason"}`` so the record says so (issue #7557).
    """
    out = []
    for item in items:
        hits = sorted(glob.glob(item)) if any(ch in item for ch in "*?[") else [item]
        for hit in hits:
            if os.path.isdir(hit):
                out += [os.path.join(hit, name) for name in sorted(os.listdir(hit)) if name.endswith((".json", ".npz"))]
            else:
                out.append(hit)
    seen, uniq = set(), []
    for path in out:
        key = os.path.abspath(path)
        if key in seen:
            continue
        seen.add(key)
        suffix = next((s for s in SIDECAR_SUFFIXES if os.path.basename(path).endswith(s)), None)
        if suffix is not None:
            if skipped is not None:
                skipped.append({"path": path, "reason": f"a {suffix} sidecar, not a candidate"})
            continue
        uniq.append(path)
    return uniq


# What a manifest entry may set for its own candidate (issue #7571): the
# submit flags that describe one code rather than the run. Anything the batch
# shares (authors, trials, --open-pr, --base-ref) stays a command-line flag.
MANIFEST_KEYS = (
    "note_file",
    "slug",
    "name",
    "notes",
    "construction",
    "family",
    "model",
    "harness",
    "peer_audit",
    "pr_title",
    "layers",
)
_MANIFEST_FILE_KEYS = ("note_file", "peer_audit")  # resolved against the manifest's own directory


def _batch_manifest(path):
    """Read a candidate manifest; return ``[(candidate path, metadata), ...]`` in its order.

    The manifest is a JSON list, or an object ``{"defaults": {...},
    "candidates": [...]}``. Each entry is a candidate path, or an object with
    ``path`` and any of :data:`MANIFEST_KEYS`; ``defaults`` applies to every
    entry that does not set the key itself. A relative path (the candidate's,
    ``note_file``, ``peer_audit``) is taken against the manifest's directory,
    so a manifest staged beside its candidates works from any directory.
    Raises SystemExit, a usage error, on any shape the batch could misread.
    """
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except OSError as e:
        raise SystemExit(f"--manifest {path}: {e.strerror or e}")
    except json.JSONDecodeError as e:
        raise SystemExit(f"--manifest {path}: not valid JSON ({e})")
    if isinstance(doc, dict):
        unknown = sorted(set(doc) - {"defaults", "candidates"})
        if unknown or not isinstance(doc.get("candidates"), list):
            raise SystemExit(
                f"--manifest {path}: an object manifest carries 'candidates' (a list) and optionally 'defaults'"
                + (f"; unknown key(s) {unknown}" if unknown else "")
            )
        defaults, entries = doc.get("defaults") or {}, doc["candidates"]
    elif isinstance(doc, list):
        defaults, entries = {}, doc
    else:
        raise SystemExit(f"--manifest {path}: expected a JSON list of candidates or an object with 'candidates'")
    if not isinstance(defaults, dict):
        raise SystemExit(f"--manifest {path}: 'defaults' must be an object")
    base = os.path.dirname(os.path.abspath(path))

    def check(meta, where):
        bad = sorted(set(meta) - set(MANIFEST_KEYS))
        if bad:
            raise SystemExit(
                f"--manifest {path}: {where} sets {bad}, which a manifest entry cannot; "
                f"allowed: {', '.join(MANIFEST_KEYS)}"
            )
        out_meta = {}
        for key, value in meta.items():
            if key == "layers":
                if isinstance(value, bool) or not isinstance(value, (int, str)):
                    raise SystemExit(
                        f"--manifest {path}: {where} layers must be an integer, got {type(value).__name__}"
                    )
                try:
                    value = int(value)
                except ValueError:
                    raise SystemExit(f"--manifest {path}: {where} layers must be an integer, got {value!r}") from None
                if value < 1:
                    raise SystemExit(f"--manifest {path}: {where} layers must be at least 1, got {value}")
                out_meta[key] = value
                continue
            if not isinstance(value, str):
                raise SystemExit(f"--manifest {path}: {where} {key} must be a string, got {type(value).__name__}")
            out_meta[key] = os.path.join(base, value) if key in _MANIFEST_FILE_KEYS and value else value
        return out_meta

    defaults = check(defaults, "defaults")
    out = []
    for i, item in enumerate(entries):
        entry = {"path": item} if isinstance(item, str) else item
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not entry["path"]:
            raise SystemExit(f"--manifest {path}: candidates[{i}] must be a path or an object with a 'path'")
        meta = check({k: v for k, v in entry.items() if k != "path"}, f"candidates[{i}]")
        out.append((os.path.join(base, entry["path"]), {**defaults, **meta}))
    if not out:
        raise SystemExit(f"--manifest {path}: lists no candidates")
    return out


def _batch_args_for(args, path):
    """Return the batch's flags as one candidate sees them: the shared flags with its manifest entry on top."""
    meta = (getattr(args, "manifest_meta", None) or {}).get(os.path.abspath(path))
    if not meta:
        return args
    merged = argparse.Namespace(**vars(args))
    for key, value in meta.items():
        setattr(merged, key, value)
    return merged


def _batch_identity(HX, HZ, draft):
    """Return the fingerprint and WL-signature sets the gate recognizes a candidate by.

    A CSS candidate gets the oracle's matrix identity. A stabilizer draft gets
    the identity of its packaged document when it passes the structural
    checks, and otherwise its symplectic fingerprint alone (the WL signature
    is a CSS object), so a draft the batch will rebuild is still deduplicated.
    """
    import dedup_oracle

    if isinstance(draft, dict) and draft.get("code_type") == "stabilizer":
        ident, _fails = dedup_oracle.identity_doc(draft)
        if ident is not None:
            return ident
        import hashlib

        S = np.concatenate([np.asarray(HX, dtype=np.int8) % 2, np.asarray(HZ, dtype=np.int8) % 2], axis=1)
        fp = hashlib.sha256(gf2.rref(S)[0].tobytes()).hexdigest()[:16]
        return {
            "n": int(S.shape[1] // 2),
            "fingerprint": fp,
            "signature": None,
            "fingerprints": {fp},
            "signatures": set(),
        }
    return dedup_oracle.identity_matrices(HX, HZ)


def _batch_claim(HX, HZ, coords, draft):
    """Return what a candidate declares about itself, as a board-shaped row.

    ``n`` and the check weight come from the matrices and ``k`` from their
    ranks, so a wrong declared ``k`` cannot put a wrong row in front of the
    frontier rule. ``d`` is the draft's declared distance, an upper bound the
    gate can only lower, or None for bare matrices. The locality class is
    ``unrestricted`` when no coordinates came with the candidate (the verifier
    lays out only a candidate that brings some) and None otherwise, since the
    class is then the verifier's to decide.
    """
    HX = np.asarray(HX, dtype=np.int8) % 2
    HZ = np.asarray(HZ, dtype=np.int8) % 2
    stabilizer = isinstance(draft, dict) and draft.get("code_type") == "stabilizer"
    n = int(HX.shape[1])
    if stabilizer:
        k = n - gf2.rank(np.concatenate([HX, HZ], axis=1))
        w = int(max(((HX[i] | HZ[i]).sum() for i in range(HX.shape[0])), default=0))
    else:
        k = n - gf2.rank(HX) - gf2.rank(HZ)
        w = int(max((row.sum() for row in np.vstack([HX, HZ])), default=0))
    d = (draft.get("distance") or {}).get("d") if isinstance(draft, dict) else None
    d = int(d) if isinstance(d, (int, float)) and not isinstance(d, bool) else None
    return {
        "n": n,
        "k": int(k),
        "d": d,
        "w": w,
        "code_type": "stabilizer" if stabilizer else "CSS",
        "weight_class": frontier.weight_class(w),
        "locality_class": "unrestricted" if coords is None else None,
    }


def _batch_prescreen(row, claim, args, board):
    """Settle a candidate on its declared parameters when the gate could only agree.

    Returns True when the row got its status here. A declared distance below
    2 is a placeholder: the gate can only lower a distance, so the code
    cannot end up one the board ranks. A declared point an entry in the
    candidate's cell dominates is refused as ``submit`` would refuse the
    gated code, because n, k, and w are the matrices' own and a lower earned
    d only widens the dominance; there is no opt-in for dominated codes. A candidate
    whose cell is not yet known (one that brings coordinates) waits for the
    verifier's layout (issue #7564).
    """
    d = claim["d"]
    if d is None:
        return False
    if d < 2:
        row.update(
            status="placeholder",
            detail=f"declared distance {d}: a d = 1 placeholder is not a code the board ranks, "
            "and the gate can only lower a distance",
        )
        return True
    if claim["locality_class"] is None or claim["k"] < 1 or not board:
        return False
    doms = frontier.dominators(claim, board)
    if not doms:
        return False
    hint = "a dominated code is refused; there is no opt-in"
    problems = frontier.blockers(doms, False)
    row.update(
        status="refused",
        error={
            "stage": "frontier",
            "message": "; ".join(problems)
            + f" (decided at the declared distance {d}, an upper bound the gate can only lower; no search was spent)",
            "hint": hint,
        },
        novelty={"board_advancing": False, "dominated_by": list(doms), "decided_at": "declared distance"},
    )
    return True


def _batch_entry(row):
    """Return a gated candidate as the row `research/kit/frontier.py` compares: its point and its cell."""
    wc, lc = row.get("cell") or (frontier.weight_class(row["w"]), "unrestricted")
    return {
        "slug": row.get("slug"),
        "n": row["n"],
        "k": row["k"],
        "d": row["d"],
        "w": row["w"],
        "code_type": row.get("code_type", "CSS"),
        "weight_class": wc,
        "locality_class": lc,
    }


def _batch_point(row):
    """Return the frontier point a gated candidate occupies: (n, k, d, w), its board, and its locality class.

    Two codes at the same point in the same cell make one frontier claim, so
    the batch files one of them. The weight class is a function of w and the
    board is the code type, so the locality class is what the cell adds: a
    laid-out code at the parameters of an unrestricted one is a record in a
    tighter cell, not a tie (issue #7564).
    """
    return (row["n"], row["k"], row["d"], row["w"], row.get("code_type", "CSS"), (row.get("cell") or [None, None])[1])


def _batch_index(args):
    """Return the board (and with --against-open-prs the open pull requests) as the dedup oracle indexes them."""
    import dedup_oracle

    return dedup_oracle.combined_index(
        include_board=True, include_open_prs=bool(args.against_open_prs), open_pr_limit=args.open_pr_limit
    )


def _batch_submit_argv(args, path):
    """Return the `submit` argument list for one candidate of the batch, its manifest entry applied."""
    args = _batch_args_for(args, path)
    argv = [
        "submit",
        path,
        "--authors",
        *args.authors,
        "--out",
        args.out,
        "--trials",
        str(args.trials),
        "--fast-trials",
        str(args.fast_trials),
        "--seed",
        str(args.seed),
        "--json",
    ]
    argv.append("--circuit" if args.circuit else "--no-circuit")
    if args.dry_run:
        argv.append("--dry-run")
    if args.base_ref:
        argv += ["--base-ref", args.base_ref]
    for flag in (
        "anonymous",
        "allow_implausible_distance",
        "force",
        "no_trivial_cert",
        "no_deep",
    ):
        if getattr(args, flag, False):
            argv.append("--" + flag.replace("_", "-"))
    # A batch is the machine path: a distinct code at a taken (n, k, d) takes the
    # next suffix, and a candidate with no written note ships a generated one
    # rather than stopping the batch (issue #7698). --no-auto-slug and
    # --no-stub-note restore submit's own behavior.
    if not getattr(args, "no_auto_slug", False) and not getattr(args, "slug", ""):
        argv.append("--auto-slug")
    if not getattr(args, "no_stub_note", False):
        argv.append("--stub-note")
    if getattr(args, "min_fast_trials", None) is not None:
        argv += ["--min-fast-trials", str(args.min_fast_trials)]
    if getattr(args, "layers", None) is not None:
        argv += ["--layers", str(args.layers)]
    for flag in ("model", "harness", "construction", "family", "slug", "name", "notes", "peer_audit", "pr_title"):
        value = getattr(args, flag, "")
        if value:
            argv += ["--" + flag.replace("_", "-"), value]
    if getattr(args, "note_file", ""):
        argv += ["--note-file", args.note_file]
    elif args.note_dir:
        stem = os.path.splitext(os.path.basename(path))[0]
        note = os.path.join(args.note_dir, stem + ".md")
        if os.path.exists(note):
            argv += ["--note-file", note]
    return argv


def _batch_weight(record):
    """Return the check weight of the code a submit run produced, from its document or its written file."""
    doc = record.get("doc")
    if doc is None and record.get("code_path"):
        try:
            with open(record["code_path"], encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            return None
    if not isinstance(doc, dict):
        return None
    checks = doc.get("checks") or {}
    if doc.get("code_type") == "stabilizer":
        weights = [len(set(g.get("X", [])) | set(g.get("Z", []))) for g in checks.get("S", [])]
    else:
        weights = [len(r) for r in list(checks.get("X", [])) + list(checks.get("Z", []))]
    return max(weights) if weights else None


def _batch_discard(record):
    """Remove what a submit run wrote for a candidate the batch then dropped."""
    import shutil

    removed = []
    for key in ("code_path", "note_path"):
        path = record.get(key)
        if path and os.path.isfile(path):
            os.remove(path)
            removed.append(path)
    circuits = record.get("circuits_dir")
    if circuits and os.path.isdir(circuits):
        shutil.rmtree(circuits)
        removed.append(circuits)
    return removed


def _batch_run_submit(args, row):
    """Run `submit` for one candidate; return (exit code, its result record)."""
    return _batch_run_submit_argv(_batch_submit_argv(args, row["path"]))


# submit-batch --jobs N (N > 1): the three phases.
#
#   A. gate every live candidate as `submit --dry-run` in a pool of worker
#      processes, which writes nothing, so workers cannot race on a slug;
#   B. the batch's own frontier rules, unchanged, on the gated parameters;
#   C. write the survivors one at a time, in the order given, from each one's
#      gated document with --reuse-witnesses (the Python search already ran in
#      phase A; the accelerator pass runs again and the PR body credits the
#      gating search), so the codes are written, and their slugs checked
#      against codes/, in the order given, as in a serial batch.
#
# A write whose (n, k, d, w) differs from its gating run is discarded as an
# error: the frontier decision of phase B was made on parameters that no longer
# hold. The workers get the parent's board in their initializer rather than
# loading it, which costs each one a few seconds warm and, with the memo off,
# a full structural pass.

_BATCH_WORKER_BOARD = {}


def _batch_worker_init(entries, identity_rows):
    """Give a gating worker the parent's board, so it neither loads nor re-verifies it."""
    import validate_candidate as vc

    _BATCH_WORKER_BOARD.update(entries=list(entries), identities=list(identity_rows))
    globals()["_load_board_entries"] = lambda quiet=False: list(_BATCH_WORKER_BOARD["entries"])
    globals()["_board_identities"] = lambda: (list(_BATCH_WORKER_BOARD["identities"]), vc._identity_sets)


def _batch_worker_gate(argv):
    """Run one `submit` in a worker process; return (exit code, its record as plain JSON data)."""
    import contextlib

    with contextlib.redirect_stdout(sys.stderr):  # the parent's stdout carries the one --json record
        rc, rec = _batch_run_submit_argv(argv)
    return rc, json.loads(json.dumps(rec, default=str))


def _batch_run_submit_argv(argv):
    """Run `submit` on an argument list; return (exit code, its result record)."""
    try:
        sub_args = build_parser().parse_args(argv)
    except SystemExit as e:
        return 2, {"error": {"stage": "usage", "message": f"./qldpc {shell_words(argv)}: exit {e.code}"}}
    try:
        rc = cmd_submit(sub_args)
    except SystemExit as e:
        code = e.code
        if isinstance(code, str):
            _result(sub_args)["error"] = {"stage": "usage", "message": code}
            rc = 2
        else:
            rc = 0 if code is None else int(code)
    return (0 if rc is None else int(rc)), _result(sub_args)


def _batch_jobs(args, todo):
    """Return the gating pass's worker count: --jobs, 0 meaning one per CPU, never more than the work."""
    jobs = int(getattr(args, "jobs", 1) or 0)
    if jobs <= 0:
        jobs = os.cpu_count() or 1
    return max(1, min(jobs, todo))


def _batch_gate_parallel(args, rows, jobs, board, say):
    """Phase A: gate ``rows`` as dry runs in ``jobs`` worker processes; return {path: (rc, record)}.

    ``board`` is the batch's own load (step 2b), handed to every worker.
    """
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor, as_completed

    identity_rows = _board_identities()[0]
    argvs = {}
    for row in rows:
        argv = _batch_submit_argv(args, row["path"])
        if "--dry-run" not in argv:
            argv.append("--dry-run")
        argvs[row["path"]] = argv
    say(f"\n  gating {_plural(len(rows), 'candidate')} as dry runs in {jobs} worker processes")
    out = {}
    ctx = multiprocessing.get_context("spawn")  # fork is unsafe under the accelerator's threads and macOS
    with ProcessPoolExecutor(
        max_workers=jobs, mp_context=ctx, initializer=_batch_worker_init, initargs=(board, identity_rows)
    ) as pool:
        futures = {pool.submit(_batch_worker_gate, argv): path for path, argv in argvs.items()}
        for fut in as_completed(futures):
            path = futures[fut]
            try:
                out[path] = fut.result()
            except Exception as e:  # noqa: BLE001 - a crashed worker is one error row, not a dead batch
                out[path] = (1, {"error": {"stage": "worker", "message": f"{type(e).__name__}: {e}"}})
            say(f"  gated {path}: exit {out[path][0]}")
    return out


def _batch_write_gated(args, row, gated):
    """Phase C: write one gated candidate from its dry-run document; return (exit code, record).

    The document goes to a temporary draft and `submit` runs on it in write
    mode with --reuse-witnesses when the accelerator pass is deep enough for
    the reuse rule (REUSE_MIN_FAST_TRIALS), and as a full run otherwise, which
    repeats the seeded search and so lands on the same witnesses. The note
    lookup (--note-dir) and every flag are the candidate's own, from its
    original path.
    """
    import contextlib

    doc = gated.get("doc")
    if not isinstance(doc, dict):
        return 1, {"error": {"stage": "write", "message": "the gating run returned no document to write from"}}
    fd, draft = tempfile.mkstemp(prefix="submit-batch-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        argv = _batch_submit_argv(args, row["path"])
        argv[1] = draft
        if int(args.fast_trials or 0) >= REUSE_MIN_FAST_TRIALS:
            argv += ["--reuse-witnesses", "--gating-pass-trials", str(args.trials)]
        return _batch_run_submit_argv(argv)
    finally:
        with contextlib.suppress(OSError):
            os.remove(draft)


def _batch_table(rows):
    """Return the human summary, one line per candidate."""
    lines = []
    for row in rows:
        what = row.get("pr_url") or row.get("slug") or ""
        if row["status"] in ("duplicate", "parameter-tie"):
            dup = row.get("duplicate_of") or {}
            what = "same as " + str(dup.get("path") or dup.get("name") or "?")
            if dup.get("kind") == "wl":
                what += " (probable permutation)"
            elif dup.get("kind") == "parameters":
                what += " on (n, k, d, w) in the same cell"
        elif row["status"] == "dominated":
            what = "dominated by " + ", ".join(
                str(d.get("path") or d.get("entry")) for d in row.get("dominated_by", [])
            )
        elif row["status"] == "placeholder":
            what = row.get("detail", "d = 1")
        elif row["status"] == "unfiled":
            what = "gated and written; the batch stopped before its PR"
        elif row["status"] in ("refused", "error"):
            err = row.get("error") or {}
            what = f"{err.get('stage', 'error')}: {err.get('message', '')}"[:160]
        lines.append(f"  {row['status']:<14} {row['path']}  {what}")
        err = row.get("error") or {}
        if err.get("stage") == "prose-preflight":  # the file, the problem, and the fix, not just "fix them"
            lines += ["      " + line for line in _prose_preflight_text(err).splitlines()[1:]]
    return "\n".join(lines)


def _batch_wl_verdict(first, second):
    """Return the permutation audit's verdict on two batch candidates with one WL signature.

    ``first`` and ``second`` are ``(HX, HZ)`` pairs. A WL signature is a
    necessary condition for equivalence, not a proof of it: two distinct codes
    of one family can share it (the 320-80-10 and 320-80-13 CPM-PP entries
    do, issue #7689), so the audit that `submit` runs against a board match
    decides here too. Anything the audit cannot read is ``undecided``, which
    keeps both candidates; only ``equivalent`` makes a duplicate.
    """
    try:
        import permutation_audit as PA

        def doc(mats):
            HX, HZ = (np.asarray(M, dtype=np.int8) % 2 for M in mats)
            rows = lambda H: [[int(q) for q in np.nonzero(r)[0]] for r in H]  # noqa: E731
            return {"n": int(HX.shape[1]), "code_type": "CSS", "checks": {"X": rows(HX), "Z": rows(HZ)}}

        da, db = doc(first), doc(second)
        rec = PA.decide(PA.code_from_doc("first", da), PA.code_from_doc("second", db), da, db)
        return str(rec.get("verdict") or "undecided")
    except Exception:  # noqa: BLE001 - an audit that cannot run never deletes a candidate
        return "undecided"


def _batch_dedup(loaded, *, keep_wl_matches, audit=_batch_wl_verdict):
    """Mark the batch's in-batch duplicates on their rows; return the live rows.

    The same code (one fingerprint) is a duplicate of the first copy. A WL
    match is audited: ``equivalent`` is a duplicate of kind ``wl``, anything
    else keeps the candidate with ``wl_matches_in_batch`` naming the match
    and the verdict, so a distinct code that shares a signature with a sibling
    reaches the gate and the batch's frontier pass, which drops the worse of
    the two as ``dominated`` rather than the later one as a duplicate (issue
    #7689). ``keep_wl_matches`` skips the audit and keeps every WL match.
    ``loaded`` holds ``(row, ident, claim, (HX, HZ))`` tuples.
    """
    by_fp, by_sig = {}, {}
    live = []
    for row, ident, _claim, mats in loaded:
        first = next((by_fp[fp] for fp in ident["fingerprints"] if fp in by_fp), None)
        if first is not None:
            row.update(status="duplicate", duplicate_of={"path": first["row"]["path"], "kind": "exact"})
            continue
        match = next((by_sig[sg] for sg in ident["signatures"] if sg in by_sig), None)
        if match is not None:
            verdict = "skipped" if keep_wl_matches else audit(match["mats"], mats)
            if verdict == "equivalent":
                row.update(
                    status="duplicate",
                    duplicate_of={"path": match["row"]["path"], "kind": "wl", "audit": verdict},
                )
                continue
            row["wl_matches_in_batch"] = [{"path": match["row"]["path"], "audit": verdict}]
        entry = {"row": row, "mats": mats}
        for fp in ident["fingerprints"]:
            by_fp.setdefault(fp, entry)
        for sg in ident["signatures"]:
            by_sig.setdefault(sg, entry)
        live.append(row)
    return live


def cmd_submit_batch(args):
    import contextlib
    from collections import Counter

    res = _result(args)
    res["stage"] = "load"
    args.authors = validate_authors(args.authors, args.anonymous)
    validate_batch_flags(args)
    items, args.manifest_meta = list(args.candidates), {}
    for manifest in args.manifest:
        for path, meta in _batch_manifest(manifest):
            items.append(path)
            if meta:
                args.manifest_meta[os.path.abspath(path)] = meta
    if not items:
        raise SystemExit("submit-batch: name candidates (files, directories, globs) or pass --manifest FILE")
    skipped = []
    paths = _batch_paths(items, skipped)
    res["skipped"] = skipped
    if not paths:
        where = ", ".join(list(args.candidates) + [f"--manifest {m}" for m in args.manifest])
        raise SystemExit("submit-batch: no candidate files (.npz or .json) found in " + where)
    for path in paths:  # a manifest's per-candidate flags are refused up front, as the shared ones are
        merged = _batch_args_for(args, path)
        if os.path.abspath(path) in args.manifest_meta:
            try:
                validate_batch_flags(merged)
            except SystemExit as e:
                raise SystemExit(f"{path} (from --manifest): {e.code}")
        # the shared check above steps aside when a manifest may carry the
        # model per candidate; each candidate's effective value is judged here
        required_error = _model_required_error(merged)
        if required_error:
            raise SystemExit(f"{path}: {required_error}")
    quiet = contextlib.redirect_stdout(sys.stderr) if args.json else contextlib.nullcontext()
    say = (lambda msg: print(msg, file=sys.stderr, flush=True)) if args.json else (lambda msg: print(msg, flush=True))

    # 1. load every candidate and compute the identity the gate would see
    rows, loaded = [], []
    for path in paths:
        row = {"path": path, "status": None}
        if os.path.abspath(path) in args.manifest_meta:
            row["manifest"] = args.manifest_meta[os.path.abspath(path)]
        rows.append(row)
        try:
            HX, HZ, coords, draft = load_checks(path)
            ident = _batch_identity(HX, HZ, draft)
            claim = _batch_claim(HX, HZ, coords, draft)
        except SystemExit as e:
            row.update(status="error", error={"stage": "load", "message": str(e)})
            continue
        except Exception as e:  # noqa: BLE001 - one bad file must not end the batch
            row.update(status="error", error={"stage": "load", "message": f"{type(e).__name__}: {e}"})
            continue
        row["n"] = ident.get("n")
        row["fingerprint"] = ident.get("fingerprint")
        if isinstance(draft, dict):
            row["claimed"] = {"k": claim["k"], "d": claim["d"], "w": claim["w"]}
        merged = _batch_args_for(args, path)
        if merged.family:
            fam_err = _family_contradiction_error(
                os.path.basename(path),
                {"family": merged.family, "provenance": {"construction": _effective_construction(merged, draft)}},
            )
            if fam_err:
                row.update(status="refused", error=fam_err)
                continue
        loaded.append((row, ident, claim, (HX, HZ)))
    say(
        f"submit-batch: {len(paths)} candidate(s), {len(loaded)} loaded"
        + (f", {len(skipped)} sidecar file(s) skipped" if skipped else "")
    )

    # 2. dedup inside the batch (the same code, then a WL match the permutation audit confirms), then
    # against the board
    res["stage"] = "dedup"
    _batch_dedup(loaded, keep_wl_matches=args.keep_wl_matches)
    survivors = [(row, ident) for row, ident, _claim, _mats in loaded if row["status"] is None]
    if survivors:
        import dedup_oracle

        with quiet:
            index = _batch_index(args)
        for row, ident in survivors:
            hit = dedup_oracle.check(ident, index)
            if hit["exact"]:
                e = hit["exact"][0]
                row.update(
                    status="duplicate",
                    duplicate_of={"name": e["name"], "source": e["source"], "pr": e.get("pr"), "kind": "exact"},
                )
            elif hit["wl"]:
                row["wl_matches"] = [{"name": e["name"], "source": e["source"], "pr": e.get("pr")} for e in hit["wl"]]
    dropped = sum(1 for row in rows if row["status"] == "duplicate")
    say(f"  dedup: {dropped} duplicate(s) dropped, {sum(1 for r in rows if r['status'] is None)} to screen")

    # 2b. one board for the batch: its one full load, which each candidate's submit then reads from the
    # memo until a filed entry changes codes/ (issue #7563). The declared parameters settle what they can
    # before a search is spent (issue #7564): a d = 1 placeholder, or a declared point an entry in the
    # candidate's cell already dominates
    res["stage"] = "prescreen"
    board = []
    if any(row["status"] is None for row in rows):
        t0 = time.time()
        with quiet:
            board = _load_board_entries()
        say(f"  board: {_plural(len(board), 'entry', 'entries')} loaded once in {time.time() - t0:.1f}s for the batch")
    for row, _ident, claim, _mats in loaded:
        if row["status"] is None and claim["d"] is not None:
            _batch_prescreen(row, claim, args, board)
    settled = sum(1 for row in rows if row["status"] in ("placeholder", "refused"))
    say(f"  prescreen: {settled} settled on declared parameters, {sum(1 for r in rows if r['status'] is None)} to gate")

    # 3. gate every survivor through `submit`, one at a time, writing its files and opening no PR yet
    res["stage"] = "submit"
    recs = {}
    todo = [row for row, _ident, _claim, _mats in loaded if row["status"] is None]
    jobs = _batch_jobs(args, len(todo))
    gated = {}
    if jobs > 1:  # phase A of --jobs: every candidate gated as a dry run, in parallel, nothing written
        with quiet:
            gated = _batch_gate_parallel(args, todo, jobs, board, say)
    for row in todo:
        if jobs > 1:
            rc, rec = gated[row["path"]]
        else:
            say(f"\n== {row['path']}")
            with quiet:
                rc, rec = _batch_run_submit(args, row)
        row["submit"] = {key: rec.get(key) for key in _BATCH_SUBMIT_KEYS if key in rec}
        if rc != 0:
            err = rec.get("error") or {"stage": rec.get("stage"), "message": f"exit {rc}"}
            row["error"] = err
            row["status"] = "refused" if err.get("stage") in _BATCH_REFUSAL_STAGES else "error"
            continue
        recs[row["path"]] = rec
        entry = rec.get("entry") or {}
        row.update(
            slug=rec.get("slug"),
            n=rec.get("n"),
            k=rec.get("k"),
            d=rec.get("d"),
            w=_batch_weight(rec),
            code_type=rec.get("code_type", "CSS"),
        )
        row["cell"] = [
            entry.get("weight_class") or (frontier.weight_class(row["w"]) if row["w"] is not None else None),
            entry.get("locality_class", "unrestricted"),
        ]
        if row["d"] is not None and row["d"] < 2:
            row["removed"] = [] if args.dry_run else _batch_discard(rec)
            row.update(
                status="placeholder",
                detail=f"the gate earned distance {row['d']}: a d = 1 placeholder is not a code the board ranks",
            )

    # 4. the batch's own frontier, on the gated parameters: a candidate another candidate dominates in its
    # cell is dropped, then a second code at the same point in the same cell, then a slug used twice
    res["stage"] = "frontier"
    live = [row for row in rows if row["status"] is None]
    entries = [_batch_entry(row) for row in live]
    by_desc = {frontier.describe(e): row["path"] for e, row in zip(entries, live)}
    for i, doms in frontier.within_batch(entries).items():
        row = live[i]
        row["removed"] = [] if args.dry_run else _batch_discard(recs[row["path"]])
        row.update(status="dominated", dominated_by=[{"path": by_desc.get(desc), "entry": desc} for desc in doms])
    filed_points, filed_slugs = {}, {}
    for row in live:
        if row["status"] is not None:
            continue
        slug, point = row["slug"], _batch_point(row)
        if point in filed_points and not args.keep_parameter_ties:
            row["removed"] = [] if args.dry_run else _batch_discard(recs[row["path"]])
            row.update(
                status="parameter-tie",
                duplicate_of={
                    "path": filed_points[point],
                    "kind": "parameters",
                    "axes": list(point[:4]),
                    "cell": row["cell"],
                },
            )
            continue
        if slug in filed_slugs:
            row["removed"] = [] if args.dry_run else _batch_discard(recs[row["path"]])
            row.update(
                status="error",
                error={
                    "stage": "slug",
                    "message": f"slug {slug} was already used in this batch by {filed_slugs[slug]} "
                    "(a distinct code with the same n, k, d)",
                    "hint": shell_words(
                        ["./qldpc"] + _batch_submit_argv(args, row["path"])[:2] + ["...", "--slug", f"{slug}-b"]
                    ),
                },
            )
            continue
        filed_points.setdefault(point, row["path"])
        filed_slugs.setdefault(slug, row["path"])
    pruned = sum(1 for row in live if row["status"] in ("dominated", "parameter-tie"))
    say(f"\n  frontier: {pruned} dropped inside the batch, {sum(1 for r in live if r['status'] is None)} to file")

    # 4b. phase C of --jobs: write the survivors one at a time from their gated documents, in the order
    # given, so slugs are taken in order as in a serial batch; a write that lands on other parameters
    # than its gating run is discarded, since the frontier decision above was made on the gated ones
    if jobs > 1 and not args.dry_run:
        res["stage"] = "write"
        for row in live:
            if row["status"] is not None:
                continue
            say(f"\n== writing {row['path']}")
            with quiet:
                rc, rec = _batch_write_gated(args, row, recs[row["path"]])
            row["submit"] = {key: rec.get(key) for key in _BATCH_SUBMIT_KEYS if key in rec}
            if rc != 0:
                err = rec.get("error") or {"stage": rec.get("stage"), "message": f"exit {rc}"}
                row["error"] = err
                row["status"] = "refused" if err.get("stage") in _BATCH_REFUSAL_STAGES else "error"
                row["removed"] = _batch_discard(rec)
                continue
            point = (rec.get("n"), rec.get("k"), rec.get("d"), _batch_weight(rec))
            if point != (row["n"], row["k"], row["d"], row["w"]):
                row["removed"] = _batch_discard(rec)
                row.update(
                    status="error",
                    error={
                        "stage": "write-mismatch",
                        "message": f"the write run gave (n, k, d, w) = {point}, the gating run "
                        f"{(row['n'], row['k'], row['d'], row['w'])}; the batch's frontier decision was made "
                        "on the gated parameters, so this candidate was discarded",
                        "hint": "re-run it on its own with ./qldpc submit",
                    },
                )
                continue
            recs[row["path"]] = rec
            row["slug"] = rec.get("slug")

    # 5. file what is left, in the order given
    stopped = False
    for row in live:
        if row["status"] is not None:
            continue
        rec = recs[row["path"]]
        if stopped:
            written = (rec.get("code_path"), rec.get("note_path"), rec.get("circuits_dir"))
            row["status"] = "unfiled"
            row["unfiled_files"] = [path for path in written if path]
            continue
        if args.dry_run:
            row["status"] = "dry-run"
            continue
        if not args.open_pr:
            row["status"] = "written"
            row["next_steps"] = rec.get("next_steps")
            continue
        with quiet:
            rc = open_pr(
                row["slug"],
                rec["code_path"],
                rec.get("note_path"),
                rec.get("title"),
                rec.get("body_file"),
                root=_ROOT,
                circuits_dir=rec.get("circuits_dir"),
                pr_author=rec.get("pr_author"),
                base_ref=rec.get("base_ref"),
                res=rec,
                cert_path=rec.get("cert_path"),
            )
        if rc != 0:
            row["status"] = "error"
            row["error"] = rec.get("error") or {"stage": "open-pr", "message": f"exit {rc}"}
            written = (rec.get("code_path"), rec.get("note_path"), rec.get("circuits_dir"), rec.get("cert_path"))
            row["unfiled_files"] = [path for path in written if path]
            stopped = True
            continue
        row.update(status="filed", pr_url=rec.get("pr_url"), pr_number=rec.get("pr_number"), branch=rec.get("branch"))

    # 4. the summary
    counts = Counter(row["status"] for row in rows)
    res.update(
        stage="done",
        candidates=rows,
        counts=dict(sorted(counts.items())),
        filed=[row["pr_url"] for row in rows if row.get("pr_url")],
        stopped_early=stopped,
        settings={
            "circuit": bool(args.circuit),
            "trials": args.trials,
            "fast_trials": args.fast_trials,
            "base_ref": args.base_ref or None,
            "open_pr": bool(args.open_pr),
            "dry_run": bool(args.dry_run),
            "against_open_prs": bool(args.against_open_prs),
            "jobs": jobs,
        },
    )
    bad = [row for row in rows if row["status"] not in BATCH_OK]
    if stopped:
        unfiled = [p for row in rows for p in row.get("unfiled_files", [])]
        failed = next(row for row in rows if row["status"] == "error" and row.get("unfiled_files"))
        cause = failed.get("error") or {}
        res["error"] = {
            "stage": "open-pr",
            "message": f"a pull request could not be opened for {failed['path']} "
            f"({cause.get('stage', 'open-pr')}: {cause.get('message', '')}); the batch stopped so the next PR "
            "would not carry the files already written",
            "candidate": failed["path"],
            "cause": cause,
            "unfiled_files": unfiled,
            "hint": (
                f"{failed['path']}: {cause['hint']}; "
                if cause.get("hint")
                else "finish that candidate's steps by hand (its error names the command); "
            )
            + "then re-run the batch on the candidates marked unfiled: they are gated and written, and the same "
            "code re-gates as a revision of its own file",
        }
    elif bad:
        res["error"] = {
            "stage": "submit",
            "message": f"{len(bad)} of {len(rows)} candidate(s) were refused or failed; see candidates[].error",
        }
    rc = 1 if (bad or stopped) else 0
    res.update(ok=rc == 0, exit_code=rc)  # what _run_json would add; the summary file carries it in either mode
    if args.summary_file:
        with open(args.summary_file, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, default=str)
            f.write("\n")
        say(f"  summary written to {args.summary_file}")
    summary = ", ".join(f"{v} {k}" for k, v in sorted(counts.items()))
    say(f"\nsubmit-batch: {len(rows)} candidate(s): {summary}")
    if not args.json:
        print(_batch_table(rows))
    return rc


def _history_is_shallow(root):
    """Return True when the clone's history is truncated, so a replay would misdate it."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--is-shallow-repository"], cwd=root, capture_output=True, text=True, check=False
        )
    except OSError:
        return True
    return out.returncode != 0 or out.stdout.strip() != "false"


def _history_is_partial(root):
    """Return True when the clone lacks the blobs of codes/ history (a blobless promisor clone).

    A `--filter=blob:none` clone, which is what the hosted CI checks out,
    fetches each missing blob from the remote on first read. The staleness
    replay reads one blob per landing of codes/, 4,580 of them, through one
    `git cat-file --batch`, so there it is one round trip per landing: 1,243 s
    on the runner for what a full clone replays in 5 s (issue #7801). A
    promisor clone whose codes/ history has been backfilled (``git backfill
    --sparse`` with ``/codes/`` as the sparse pattern, which is what the
    self-tests job does) has the blobs and replays at full speed, so the
    answer is read from the objects, not from the clone's configuration.
    """
    try:
        cfg = subprocess.run(
            ["git", "config", "--get-regexp", r"^remote\..*\.promisor$"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        if cfg.returncode != 0 or "true" not in cfg.stdout.lower():
            return False
        missing = subprocess.run(
            ["git", "rev-list", "--objects", "--missing=print", "--first-parent", "HEAD", "--", "codes/"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return True
    return missing.returncode != 0 or any(line.startswith("?") for line in missing.stdout.splitlines())


def _cell_staleness(entries, today=None):
    """Return ``({(L, W): {"frontier", "record"}}, landings)``, or ``(None, 0)``.

    When each cell last moved, from the first-parent replay of ``codes/`` that
    ``research/audits/frontier_history.py`` already does, with each entry's
    cells read from the board as loaded here (issue #4238). ``frontier`` is
    the last landing that changed the cell's nondominated set and ``record``
    the last that changed its best kd^2/n; each carries ``days`` since and
    ``landings_ago``, the number of board landings since, because a busy
    fortnight moves every cell's day count at once and the landing count is
    the one that says whether a cell is being worked. A shallow clone cannot
    be replayed, so the answer there is None rather than a wrong date; a
    partial (blobless) clone could, one remote fetch per landing, so the
    answer there is None rather than twenty minutes.
    """
    if _history_is_shallow(_ROOT):
        print("  history is shallow (a truncated clone); cell staleness not computed", file=sys.stderr)
        return None, 0
    if _history_is_partial(_ROOT):
        print(
            "  history is partial (a blobless clone would fetch each landing of codes/ one at a time); "
            "cell staleness not computed. `git backfill --sparse` with /codes/ in .git/info/sparse-checkout "
            "fetches them in bulk",
            file=sys.stderr,
        )
        return None, 0
    classes = {
        f"codes/{e['slug']}.json": (e["locality_class"], e["weight_class"], e.get("w"), e.get("code_type", "CSS"))
        for e in entries
        if e.get("slug")
    }
    print("  replaying codes/ history for cell staleness...", file=sys.stderr)
    t0 = time.time()
    moves, landed = frontier_history.cell_moves(_ROOT, classes)
    print(f"  replayed {_plural(landed, 'landing')} in {time.time() - t0:.1f}s", file=sys.stderr)
    today = today or datetime.date.today()
    for cell in moves.values():
        for move in cell.values():
            if move:
                move["days"] = (today - datetime.date.fromisoformat(move["date"])).days
                move["landings_ago"] = landed - move["landing"]
    return moves, landed


def _staleness_lines(cell):
    """Two lines per cell: when its frontier and its record last moved, or that neither did."""
    if not cell or not (cell.get("frontier") or cell.get("record")):
        return [
            "never moved on record (no landing in codes/ history changed this "
            "cell; entries no longer on the board are not classified)"
        ]

    def when(move):
        return (
            f"{move['date']} ({_plural(move['days'], 'day')} ago, "
            f"{_plural(move['landings_ago'], 'landing')} ago): {move['what']} "
            f"{move['kind']}"
        )

    lines = []
    f, r = cell.get("frontier"), cell.get("record")
    lines.append("frontier last moved " + when(f) if f else "frontier never moved on record")
    lines.append(
        "record kd2/n last moved " + when(r) + (f" to {r['kd2_over_n']}" if r and "kd2_over_n" in r else "")
        if r
        else "record kd2/n never moved on record"
    )
    return lines


def _cell_matches(query, L, W):
    """Report whether a ``--cell`` query names the cell (L, W).

    The query is split on slashes, commas, and spaces, and every token must
    occur in the cell's names: the keys (``local-2d-bilayer``, ``weight-6``)
    and the site's labels ("2D-local bilayer", "weight <= 6"), each taken
    both as printed and with its spaces joined by hyphens, so
    ``weight-6/local-2d-bilayer``, ``weight-6/2d-local-bilayer``, and
    ``2d-local bilayer`` name one cell (issue #7918). An empty query matches
    every cell.
    """
    if not query:
        return True
    toks = [x for x in re.split(r"[/, ]+", query.lower()) if x]
    names = (L, W, LOCALITY_LABEL.get(L, L), WEIGHT_LABEL.get(W, W))
    hay = " ".join(str(x).lower() for x in names) + " " + " ".join(str(x).lower().replace(" ", "-") for x in names)
    return all(tok in hay for tok in toks)


def _load_board_summary(quiet=False):
    """Load the board from the entries' metadata, for read-only triage (issue #9072).

    ``research/kit/board_index.py`` reads n, k, d, w, the classes and the family
    from each ``codes/*.json`` with no structural pass, cached per file by its
    sha256, so a cold machine answers in seconds instead of minutes. It
    verifies nothing, so only commands that print a table read it (``targets``
    by default, ``targets --verified`` for the site's own verified load);
    nothing that gates or labels novelty does. Returns [] when the summary
    cannot be built.
    """
    t0 = time.time()
    stats = {}
    try:
        rows = board_index.load(os.path.join(_ROOT, "codes"), os.path.join(_ROOT, "certs"), stats=stats)
    except Exception as e:  # noqa: BLE001 - a triage table falls back to nothing, not a traceback
        print(f"  note: could not read the board summary ({e})", file=sys.stderr)
        return []
    if not quiet:
        print(
            f"  read {_plural(len(rows), 'entry', 'entries')} from their metadata in {time.time() - t0:.1f}s "
            f"({stats.get('computed', 0)} summarized, the rest cached; not verified, "
            "--verified runs the structural pass)",
            file=sys.stderr,
        )
    return rows


def cmd_targets(args):
    """Print per-cell occupancy and frontier, so a newcomer can see what to aim at.

    Reuses the site's own cells() and pareto(), the pair that decides records on
    the published board, so these are the board's numbers rather than a second
    opinion about them.

    Claims are the one thing here that is not a fact about the board. They are
    notes from concurrent sessions about where they are aiming, they expire, and
    nothing enforces them -- see coordination.claim. They are handled before the
    board is loaded so that taking or dropping one costs nothing, and so an empty
    cell can be claimed, which is the case worth claiming. The cell name is the
    one thing validated on that path, against the axis labels, which are module
    constants -- see _claim_cell.
    """
    res = _result(args)
    if args.claim or args.release:
        return _claim_action(args)
    if args.prune:
        gone = coordination.prune_claims()
        res["pruned"] = gone
        print(f"pruned {gone} expired claim(s)")
        return 0

    entries = _load_board_entries() if getattr(args, "verified", False) else _load_board_summary()
    if not entries:
        raise SystemExit("could not load the board; run this from a checkout")

    by_cell = {}
    for e in entries:
        for cell in cells(e):
            by_cell.setdefault(cell, []).append(e)

    def matches(L, W):
        return _cell_matches(args.cell, L, W)

    def eff(e):
        return e["k"] * e["d"] ** 2 / e["n"]

    claims = coordination.live_claims()
    by_cell_name = {c["cell"]: c for c in claims}
    res["claims"] = claims

    rows = [(c, v) for c, v in sorted(by_cell.items()) if matches(*c)]
    if not rows:
        raise SystemExit(
            f"no cell matched {args.cell!r}. A cell is named weight/locality, e.g. "
            f"weight-6/local-2d-bilayer. Weight classes: "
            f"{sorted({c[1] for c in by_cell})}; locality classes: "
            f"{sorted({c[0] for c in by_cell})}"
        )

    stale = None
    if getattr(args, "staleness", True) or getattr(args, "stale", False):
        stale, landed = _cell_staleness(entries)
        if stale is not None:
            res["staleness"] = {f"{W}/{L}": stale[(L, W)] for (L, W) in by_cell if (L, W) in stale}
            res["landings"] = landed
            if getattr(args, "stale", False):
                # stalest first by the record, then the frontier: a cell with no
                # dated move on record sorts before any dated one
                def age(cv):
                    moves = stale.get(cv[0]) or {}
                    return (
                        (moves.get("record") or {}).get("date", ""),
                        (moves.get("frontier") or {}).get("date", ""),
                        cv[0],
                    )

                rows.sort(key=age)

    res["cells"] = []
    for (L, W), peers in rows:
        front = [peers[i] for i in sorted(pareto(peers))]
        res["cells"].append(
            {
                "cell": f"{W}/{L}",  # the --cell key, as brief and claim take it
                "weight_class": W,
                "locality_class": L,
                "codes": len(peers),
                "nondominated": len(front),
                "best_kd2_over_n": round(max(eff(e) for e in peers), 3),
            }
        )
        print(f"\n{LOCALITY_LABEL.get(L, L)} / {WEIGHT_LABEL.get(W, W)}")
        print(
            f"  {len(peers)} codes, {len(front)} nondominated, best kd2/n {max(eff(e) for e in peers):.2f}"
            f"; --cell {W}/{L}"
        )
        if stale is not None:
            for line in _staleness_lines(stale.get((L, W))):
                print(f"  {line}")
        held = by_cell_name.get(f"{W}/{L}")
        if held:
            who = held["session_id"]
            if held.get("campaign"):
                who += f" ({held['campaign']})"
            print(f"  claimed by {who}, expires {held['expires_at']} -- advisory, not enforced")
        if getattr(args, "compact", False):
            best = max(front, key=eff)
            print(f"  best [[{best['n']},{best['k']},{best['d']}]] w={best['w']} kd2/n={eff(best):.2f}")
            continue
        if args.n:
            near = [e for e in front if e["n"] <= args.n]
            if not near:
                print(f"  nothing at n <= {args.n}: any verified code here lands on the frontier")
            else:
                print(f"  at n <= {args.n}, {len(near)} frontier entries:")
                for e in sorted(near, key=eff, reverse=True)[: args.top]:
                    print(f"    [[{e['n']},{e['k']},{e['d']}]] w={e['w']} kd2/n={eff(e):.2f}")
                continue
        for e in sorted(front, key=eff, reverse=True)[: args.top]:
            print(f"    [[{e['n']},{e['k']},{e['d']}]] w={e['w']} kd2/n={eff(e):.2f}")
        if len(front) > args.top:
            print(f"    ... {len(front) - args.top} more nondominated")

    print(
        f"\n{len(entries)} codes across {len(by_cell)} populated cells. "
        f"A code counts in every cell it qualifies for (the classes nest), "
        f"so these counts overlap by design."
    )
    print(
        "Nondominated means no other code in the cell beats it on all of "
        "n, k, d and check weight at once. That is the whole bar for a "
        "submission: a nondominated code extends the frontier whether or not "
        "it beats any particular entry, so there is no single rank to top."
    )
    if claims:
        print(
            f"\n{_plural(len(claims), 'live claim')}, advisory and expiring "
            f"(nothing enforces them; see `qldpc targets --help`):"
        )
        for c in claims:
            what = f"  {c['cell']}: {c['session_id']}"
            if c.get("campaign"):
                what += f" ({c['campaign']})"
            print(f"{what}, expires {c['expires_at']}")
    return 0


def _recent_code_rows(days, family):
    """Find codes added to codes/ in the last `days` days.

    Keeps the rows whose slug, family, or name mentions `family`.
    """
    r = subprocess.run(
        [
            "git",
            "log",
            "--diff-filter=A",
            f"--since={days} days ago",
            "--name-only",
            "--pretty=format:%as",
            "--",
            "codes/",
        ],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    rows, date = [], ""
    for raw in r.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        if len(line) == 10 and line[4] == line[7] == "-":
            date = line
            continue
        if not line.endswith(".json"):
            continue
        slug = os.path.splitext(os.path.basename(line))[0]
        fam = name = ""
        try:
            with open(os.path.join(_ROOT, line), encoding="utf-8") as fh:
                doc = json.load(fh)
            fam, name = doc.get("family") or "", doc.get("name") or ""
        except (OSError, ValueError):
            pass
        if family and family.lower() not in f"{slug} {fam} {name}".lower():
            continue
        rows.append({"date": date, "slug": slug, "family": fam, "name": name})
    return rows


def cmd_brief(args):
    """Take one bounded snapshot before a search.

    The cell's frontier and best efficiency, what was screened there, what
    landed for the family, and the fieldnotes that touch it (#2955, item 4).
    Composes targets, screened, recent.
    """
    res = _result(args)
    entries = _load_board_entries()
    if not entries:
        raise SystemExit("could not load the board; run this from a checkout")
    by_cell = {}
    for e in entries:
        for cell in cells(e):
            by_cell.setdefault(cell, []).append(e)

    def matches(L, W):
        return _cell_matches(args.cell, L, W)

    def eff(e):
        return e["k"] * e["d"] ** 2 / e["n"]

    picked = [(c, v) for c, v in sorted(by_cell.items()) if matches(*c)]
    if not picked:
        raise SystemExit(
            f"no cell matched {args.cell!r}. Weight classes: "
            f"{sorted({c[1] for c in by_cell})}; locality classes: "
            f"{sorted({c[0] for c in by_cell})}"
        )
    fam = args.family.lower()
    toks = [x for x in re.split(r"[/, ]+", args.cell.lower()) if x]  # the fieldnote match below reads them
    cells_out = []
    for (L, W), peers in picked:
        front = sorted((peers[i] for i in pareto(peers)), key=eff, reverse=True)
        members = [e for e in peers if fam and fam in (e.get("family") or "").lower()]
        cells_out.append(
            {
                "cell": f"{W}/{L}",
                "codes": len(peers),
                "nondominated": len(front),
                "bar_kd2_over_n": round(max(eff(e) for e in peers), 3),
                "frontier": [
                    {
                        "n": e["n"],
                        "k": e["k"],
                        "d": e["d"],
                        "w": e["w"],
                        "kd2_over_n": round(eff(e), 3),
                        "slug": e.get("slug"),
                    }
                    for e in front[: args.top]
                ],
                "family_codes": len(members),
                "family_best_kd2_over_n": round(max((eff(e) for e in members), default=0.0), 3),
            }
        )
    screened, quality, summaries = ([], [], 0)
    if args.family:
        screened, quality, summaries = screening_rows(family=args.family)
    recent = _recent_code_rows(args.days, args.family)
    notes = []
    for f in sorted(glob.glob(os.path.join(_ROOT, "fieldnotes", "*.md"))):
        if f.endswith("README.md"):
            continue
        title, topics = _fieldnote_meta(f)
        hay = f"{os.path.basename(f)} {title} {' '.join(topics)}".lower()
        if (fam and fam in hay) or any(tok in hay for tok in toks):
            notes.append({"path": os.path.relpath(f, _ROOT), "title": title, "topics": topics})
    claims = []
    if hasattr(coordination, "live_claims"):
        claims = [c for c in coordination.live_claims() if any(c.get("cell") == x["cell"] for x in cells_out)]
    res.update(
        query={"cell": args.cell, "family": args.family, "days": args.days},
        cells=cells_out,
        screened=screened[: args.limit],
        screened_total=len(screened),
        summaries_read=summaries,
        screen_quality=quality,
        recent=recent[: args.limit],
        recent_total=len(recent),
        fieldnotes=notes[: args.limit],
        fieldnotes_total=len(notes),
        claims=claims,
    )

    for c in cells_out:
        print(
            f"{c['cell']}: {c['codes']} codes, {c['nondominated']} nondominated, "
            f"best kd2/n {c['bar_kd2_over_n']}"
            + (f"; {c['family_codes']} from {args.family}, best {c['family_best_kd2_over_n']}" if args.family else "")
        )
        for e in c["frontier"]:
            print(f"    [[{e['n']},{e['k']},{e['d']}]] w={e['w']} kd2/n={e['kd2_over_n']}")
        if c["nondominated"] > args.top:
            print(f"    ... {c['nondominated'] - args.top} more nondominated")
    for cl in claims:
        print(
            f"  claimed by {cl['session_id']}"
            + (f" ({cl['campaign']})" if cl.get("campaign") else "")
            + f", expires {cl['expires_at']} (advisory)"
        )
    if args.family:
        print(
            f"\nscreened, {args.family}: {len(screened)} record(s) across {summaries} "
            f"campaign summaries" + ("" if screened else " (nothing recorded: screen before you ladder)")
        )
        for r in screened[: args.limit]:
            depth = (
                f"d<={r['screened_d']} at {r['trials']} trials" if r["screened_d"] is not None else "depth not recorded"
            )
            pretty = ", ".join(f"{k}={v}" for k, v in sorted(r["params"].items()))
            print(
                f"    {r['campaign_id']}  {pretty or '(no params)'}  {depth}"
                + (f"  {r['verdict']}" if r.get("verdict") else "")
            )
    print(f"\nlanded in {args.days} days" + (f" for {args.family}" if args.family else "") + f": {len(recent)} code(s)")
    for r in recent[: args.limit]:
        print(f"    {r['date']}  {r['slug']}  {r['family']}")
    print(f"\nfieldnotes touching this: {len(notes)}")
    for nrow in notes[: args.limit]:
        print(f"    {nrow['path']}  {nrow['title'][:70]}")
    return 0


def _claim_action(args):
    """``--claim`` / ``--release``, kept off the board path deliberately.

    The cell name is checked here, against the axis labels the listing itself
    uses. They are module constants, so checking costs no board load and an
    empty cell stays claimable; it is the pair that is checked, and written
    weight-first, because the listing matches a claim by exactly
    ``f"{W}/{L}"`` -- a typo or the reverse order writes a note no reader can
    find, and a claim nobody can see is worse than a refused one. This is the
    CLI declining to write, not ``verify/`` declining to pass: nothing here
    enforces anything.
    """
    cell = _claim_cell(args.claim or args.release)
    res = _result(args)
    if args.claim:
        rec = coordination.claim(cell, campaign=args.campaign, note=args.note, minutes=args.ttl)
        res["claim"] = rec
        print(f"claimed {rec['cell']} for {rec['expires_at']} ({rec['session_id']})")
        gone = rec.get("displaced")
        if gone:
            print(
                f"  note: {gone['session_id']} had a live claim on this cell"
                + (f" ({gone['campaign']})" if gone.get("campaign") else "")
                + ". Nothing blocks either of you; it is your call whether "
                "two ladders on one cell are worth paying for."
            )
        return 0
    dropped = coordination.release(cell)
    res["released"] = {"cell": cell, "by_this_session": dropped}
    if dropped:
        print(f"released {cell}")
    else:
        print(f"no live claim of this session's on {cell} (already expired, held by another session, or never made)")
    return 0


def _claim_cell(name):
    """Return ``name`` as the canonical ``<weight>/<locality>`` cell, or exit.

    Both parts have to be names the board's own axes use, and the pair comes
    out weight-first whatever order it was typed in: ``unrestricted/weight-6``
    is the same cell as ``weight-6/unrestricted`` to a reader and not to a
    string match, so writing it as typed would be a second, silent claim on a
    cell somebody else is already holding. Anything else is refused with the
    valid names, which is the difference between a note and a note on nothing.
    """
    parts = [p for p in re.split(r"[/,\s]+", (name or "").strip().lower()) if p]
    weight = [p for p in parts if p in WEIGHT_LABEL]
    local = [p for p in parts if p in LOCALITY_LABEL]
    if len(parts) != 2 or len(weight) != 1 or len(local) != 1:
        raise SystemExit(
            f"{name!r} is not a cell. A cell is <weight>/<locality>:\n"
            f"  weight:   {', '.join(WEIGHT_LABEL)}\n"
            f"  locality: {', '.join(LOCALITY_LABEL)}"
        )
    return f"{weight[0]}/{local[0]}"


def _plural(n, word, plural=None):
    return f"{n} {word}" if n == 1 else f"{n} {plural or word + 's'}"


def _fieldnote_meta(path):
    """Read a fieldnote's title and topics.

    Taken from its YAML frontmatter, falling back to the first heading and no
    topics. Only the frontmatter is read.
    """
    title, topics = "", []
    try:
        with open(path, encoding="utf-8") as f:
            if f.readline().strip() != "---":
                f.seek(0)
                for line in f:
                    if line.startswith("#"):
                        return line.lstrip("#").strip(), []
                return "", []
            for line in f:
                head = line.rstrip("\n")
                if head.strip() == "---":
                    break
                if head.startswith("title:"):
                    title = head[6:].strip().strip('"')
                elif head.startswith("topics:"):
                    topics = [t.strip().strip('"') for t in head[7:].strip().strip("[]").split(",") if t.strip()]
    except OSError:
        pass
    return title, topics


def cmd_recent(args):
    """Report what moved on the board recently, from git history.

    Codes merged, research notes, fieldnotes. The 'stay current' step —
    read this (and
    the linked notes) before spending compute, so a new search starts from
    the community's frontier of knowledge, not just the frontier of scores.

    Bounded by default: a count line plus the newest --limit rows per section,
    because a busy fortnight is hundreds of codes and printing all of them
    buries the reader (and fills an agent's context). --full prints every row;
    --family / --topic narrow both sections to what a given search cares
    about.
    """
    since = f"--since={args.days} days ago"
    want = [t.lower() for t in (args.family, args.topic) if t]

    def added(path):
        r = subprocess.run(
            ["git", "log", "--diff-filter=A", since, "--name-only", "--pretty=format:%as", "--", path],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        out, date = [], ""
        for line in r.stdout.splitlines():
            if not line.strip():
                continue
            if len(line) == 10 and line[4] == line[7] == "-":
                date = line
            else:
                out.append((date, line.strip()))
        return out

    def code_row(date, f):
        """Build one code row, reading its JSON for the family tag.

        Called only for rows that are printed or filtered on, never for the
        whole history.
        """
        slug = os.path.splitext(os.path.basename(f))[0]
        fam, name = "", ""
        try:
            with open(os.path.join(_ROOT, f), encoding="utf-8") as fh:
                doc = json.load(fh)
            fam, name = doc.get("family") or "", doc.get("name") or ""
        except (OSError, ValueError):
            pass
        has_note = os.path.exists(os.path.join(_ROOT, "notes", slug + ".md"))
        return {
            "date": date,
            "slug": slug,
            "family": fam,
            "name": name,
            "note": has_note,
            "hay": f"{slug} {fam} {name}".lower(),
        }

    codes = [code_row(d, f) for d, f in added("codes/") if f.endswith(".json")]
    camps = campaign_rows(since)
    fnotes = []
    for d, f in added("fieldnotes/"):
        if not f.endswith(".md") or f.endswith("README.md"):
            continue
        title, topics = _fieldnote_meta(os.path.join(_ROOT, f))
        fnotes.append(
            {"date": d, "path": f, "title": title, "topics": topics, "hay": f"{f} {title} {' '.join(topics)}".lower()}
        )

    n_codes, n_fnotes, n_camps = len(codes), len(fnotes), len(camps)
    if want:
        codes = [c for c in codes if any(w in c["hay"] for w in want)]
        fnotes = [f for f in fnotes if any(w in f["hay"] for w in want)]
        camps = [c for c in camps if any(w in c["hay"] for w in want)]
    n_note = sum(1 for c in codes if c["note"])

    def public(rows):
        return [{k: v for k, v in r.items() if k != "hay"} for r in rows]

    _result(args).update(
        days=args.days,
        filters=want,
        counts={"codes": n_codes, "fieldnotes": n_fnotes, "campaigns": n_camps, "codes_with_note": n_note},
        codes=public(codes),
        fieldnotes=public(fnotes),
        campaigns=public(camps),
    )

    lim = None if args.full else max(1, args.limit)
    filt = f" matching {' + '.join(want)}" if want else ""
    print(
        f"board activity, last {args.days} days{filt}: "
        f"{_plural(len(codes), 'code')} ({n_note} with a research note), "
        f"{_plural(len(fnotes), 'fieldnote')}, "
        f"{_plural(len(camps), 'campaign summary', 'campaign summaries')}"
    )
    if want:
        print(
            f"  (of {_plural(n_codes, 'code')}, "
            f"{_plural(n_fnotes, 'fieldnote')}, and "
            f"{_plural(n_camps, 'campaign summary', 'campaign summaries')} "
            f"in the window)"
        )

    shown = codes if lim is None else codes[:lim]
    if shown:
        print("codes:")
    for c in shown:
        tag = f"notes/{c['slug']}.md" if c["note"] else "no research note"
        fam = f"  {c['family']}" if c["family"] else ""
        print(f"  {c['date']}  [[{c['slug'].replace('-', ',')}]]{fam}  ({tag})")
    if lim is not None and len(codes) > lim:
        print(f"  ... {len(codes) - lim} more (--limit N, --full)")

    shown = fnotes if lim is None else fnotes[:lim]
    if shown:
        print("fieldnotes (negative results / calibration):")
    for f in shown:
        print(f"  {f['date']}  {f['path']}")
        if f["title"]:
            topics = f"  [{', '.join(f['topics'])}]" if f["topics"] else ""
            print(f"      {f['title']}{topics}")
    if lim is not None and len(fnotes) > lim:
        print(f"  ... {len(fnotes) - lim} more (--limit N, --full)")

    shown = camps if lim is None else camps[:lim]
    if shown:
        print("campaign summaries (committed research/campaigns/*/summary.json):")
    for c in shown:
        fams = f"  [{', '.join(c['families'])}]" if c["families"] else ""
        # A crash is not a result, so it is shown apart from the negatives
        # and only when there is one to show.
        aborted = f", {c['aborted_experiments']} aborted" if c["aborted_experiments"] else ""
        print(f"  {c['date']}  {c['path']}")
        print(
            f"      {c['campaign_id']}: {c['status']}, "
            f"{_plural(c['experiments'], 'experiment')}, "
            f"{_plural(c['survivors'], 'survivor')}, "
            f"{_plural(c['frontier_advances'], 'frontier advance')}, "
            f"{_plural(c['negative_results'], 'negative result')}"
            f"{aborted}{fams}"
        )
    if lim is not None and len(camps) > lim:
        print(f"  ... {len(camps) - lim} more (--limit N, --full)")

    print("full log: docs research-log page, or ls notes/ fieldnotes/ research/campaigns/")
    return 0


def campaign_rows(since):
    """Return the committed campaign summaries touched in the window, as data.

    Item 4 of issue #2314: a campaign that commits
    research/campaigns/<id>/summary.json (schema/campaign.schema.json, written
    by research/kit/campaign.py) is consumable here without reading its
    report, so the next session learns what was screened, what survived, and
    what did not, from the summary rather than from prose. Summaries are
    rewritten in place as a campaign runs, so the date is the file's last
    commit in the window, not its first.
    """
    root = os.path.join(_ROOT, "research", "campaigns")
    rows = []
    if not os.path.isdir(root):
        return rows
    for cid in sorted(os.listdir(root)):
        path = os.path.join(root, cid, "summary.json")
        if not os.path.exists(path):
            continue
        rel = os.path.relpath(path, _ROOT)
        r = subprocess.run(
            ["git", "log", "-1", since, "--pretty=format:%as", "--", rel],
            cwd=_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        date = r.stdout.strip()
        if not date:
            continue  # not committed, or not in the window
        try:
            with open(path, encoding="utf-8") as fh:
                summ = json.load(fh)
        except (OSError, ValueError):
            continue
        exps = summ.get("experiments") or []
        fams = sorted({e.get("family") for e in exps if e.get("family")})
        stopped = summ.get("stopped_by") or {}
        row = {
            "date": date,
            "path": rel,
            "campaign_id": summ.get("campaign_id") or cid,
            "campaign_name": summ.get("campaign_name") or "",
            "status": summ.get("status") or "",
            "stopped_by": stopped.get("type"),
            "families": fams,
            "experiments": len(exps),
            "survivors": len(summ.get("survivors") or []),
            "frontier_advances": summ.get("frontier_advances") or 0,
            "negative_results": len(summ.get("negative_results") or []),
            "aborted_experiments": summ.get("aborted_experiments") or 0,
            "budget_consumed": (summ.get("budget") or {}).get("consumed") or {},
            "report": summ.get("report") or "",
        }
        row["hay"] = (f"{row['campaign_id']} {row['campaign_name']} {' '.join(fams)} {row['report']}").lower()
        rows.append(row)
    rows.sort(key=lambda r: r["date"], reverse=True)
    return rows


# ---------------------------------------------------------------------------
# screened: the shared screening registry, read across committed summaries
# ---------------------------------------------------------------------------
# Issue #2726. research/candidates/ is gitignored working output, so a family
# screened and discarded leaves nothing behind and the next session pays for
# it again. The committed record is research/campaigns/<id>/summary.json, and
# this is the reader over all of them: one call answers whether a family
# member was screened, at what depth, and how it went. Advisory only -- the
# gate remains the only thing that admits a code.


def committed_summaries():
    """Yield (campaign id, repo-relative path, summary) per research/campaigns/<id>/summary.json.

    The shared reader behind `screened` and `negatives`: a summary that does
    not parse is skipped, so one broken file never hides the rest.
    """
    root = os.path.join(_ROOT, "research", "campaigns")
    if not os.path.isdir(root):
        return
    for cid in sorted(os.listdir(root)):
        path = os.path.join(root, cid, "summary.json")
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                summ = json.load(fh)
        except (OSError, ValueError):
            continue
        yield summ.get("campaign_id") or cid, os.path.relpath(path, _ROOT), summ


def screening_rows(family="", params=None, verdicts=()):
    """Experiment rows across committed summaries, filtered.

    ``params`` matches as a subset: a row matches when every queried key is
    present on it and compares equal, so a query on the ring alone finds
    every member screened over that ring. Values compare as strings, since a
    campaign that wrote l as "6" and one that wrote 6 screened the same
    member.
    """
    want = {str(k): str(v) for k, v in (params or {}).items()}
    rows, quality, summaries = [], [], 0
    for ident, rel, summ in committed_summaries():
        summaries += 1
        backfilled = bool(summ.get("backfilled"))
        for q in summ.get("screen_quality") or []:
            if family and q.get("family") != family:
                continue
            quality.append(dict(q, campaign_id=ident, path=rel))
        for exp in summ.get("experiments") or []:
            if family and exp.get("family") != family:
                continue
            if verdicts and exp.get("verdict") not in verdicts:
                continue
            got = {str(k): str(v) for k, v in (exp.get("params") or {}).items()}
            if any(got.get(k) != v for k, v in want.items()):
                continue
            screened = exp.get("screened") or {}
            rows.append(
                {
                    "campaign_id": ident,
                    "path": rel,
                    "backfilled": backfilled,
                    "family": exp.get("family") or "",
                    "seed": exp.get("seed"),
                    "params": exp.get("params") or {},
                    "screened_d": screened.get("d"),
                    "trials": screened.get("trials"),
                    "backend": screened.get("tool") or screened.get("backend") or "",
                    "rung": screened.get("rung"),
                    "verdict": exp.get("verdict") or "",
                    "mode": exp.get("mode") or "",
                    "survivors": exp.get("survivors") or 0,
                    "note": exp.get("note") or "",
                }
            )
    return rows, quality, summaries


def _kv_pairs(items):
    """Parse repeated --param k=v into pairs, rejecting a bare token."""
    for item in items or []:
        if "=" not in item:
            raise SystemExit(f"--param wants key=value, got {item!r}")
        k, v = item.split("=", 1)
        yield k.strip(), v.strip()


def _print_registry_coverage(rows, quality):
    """Say how much of the registry is actually usable, once, at the end.

    The per-row lines above are honest one at a time -- each says "depth not
    recorded" rather than inventing a number -- but a reader who stops after the
    first screenful cannot tell a well-populated registry from an empty one, and
    the rows are printed campaign by campaign, so one large structural campaign
    can fill the whole visible window with its depth-less rows. The aggregate is
    the thing that answers "can I trust this to tell me what was already tried".

    A row without a depth is not necessarily a gap: a structural or solver
    reading has no trial count by nature, and a backfilled summary records why.
    So this reports coverage and says what a depth-less row costs, rather than
    calling the registry incomplete.
    """
    if not rows:
        return
    with_depth = sum(1 for r in rows if r["screened_d"] is not None)
    with_trials = sum(1 for r in rows if r["trials"])
    with_verdict = sum(1 for r in rows if r["verdict"])
    print(
        f"  registry coverage: {with_depth} of {len(rows)} rows carry a screened "
        f"weight ({with_trials} a trial count), {with_verdict} a verdict."
    )
    if len(rows) - with_depth:
        print(
            "    a row with no depth cannot tell you whether the member is worth "
            "retrying deeper or was screened hard and dropped; check that "
            "campaign's backfilled note before paying for it again."
        )
    if not quality:
        print(
            "    no screen-quality rows: nothing committed yet pairs a screened "
            "distance with a gate verdict, so the screen's ordering is uncalibrated "
            "against the gate for every family."
        )


def negative_rows(family="", params=None, match=""):
    """Negative results across committed summaries, filtered (issue #4233).

    A negative recorded inside an experiment carries that experiment's
    family and params; one recorded outside any, the usual "closed family"
    at the end of a run, carries neither, so under a family filter it stands
    for every family its campaign ran, read off the experiments and the
    direction card. A parameter query matches as a subset of the negative's
    own params, as `screened` does, and a negative that recorded none does
    not match one: the record does not say, and the query does not guess.
    ``match`` is a case-insensitive substring over what, detail, the
    assumptions, and revisit_if.
    """
    want = {str(k): str(v) for k, v in (params or {}).items()}
    needle = (match or "").lower()
    rows, summaries = [], 0
    for ident, rel, summ in committed_summaries():
        summaries += 1
        card = summ.get("direction") or {}
        ran = {e.get("family") for e in summ.get("experiments") or [] if e.get("family")}
        if card.get("family"):
            ran.add(card["family"])
        for neg in summ.get("negative_results") or []:
            if not isinstance(neg, dict):
                continue
            own = neg.get("family") or ""
            if family and (own != family if own else family not in ran):
                continue
            got = {str(k): str(v) for k, v in (neg.get("params") or {}).items()}
            if want and (not got or any(got.get(k) != v for k, v in want.items())):
                continue
            assumptions = [a for a in (neg.get("assumptions") or []) if isinstance(a, str)]
            hay = " ".join(
                [neg.get("what") or "", neg.get("detail") or "", " ".join(assumptions), neg.get("revisit_if") or ""]
            ).lower()
            if needle and needle not in hay:
                continue
            rows.append(
                {
                    "campaign_id": ident,
                    "path": rel,
                    "status": summ.get("status") or "",
                    "what": neg.get("what") or "",
                    "detail": neg.get("detail") or "",
                    "assumptions": assumptions,
                    "revisit_if": neg.get("revisit_if") or "",
                    "family": own,
                    "campaign_families": sorted(ran),
                    "params": neg.get("params") or {},
                    "what_a_negative_would_teach": card.get("what_a_negative_would_teach") or "",
                }
            )
    return rows, summaries


def cmd_negatives(args):
    """List what earlier campaigns closed, with what each closure assumed.

    The cross-campaign memory of issue #4233: `screened` says a member was
    tried; this says why a route was closed, under which assumptions, and
    what change would make it worth retrying, so a later session can tell
    whether the reason still applies. Reads only committed summaries.
    """
    params = dict(_kv_pairs(args.param))
    rows, summaries = negative_rows(family=args.family, params=params, match=args.match)
    _result(args).update(
        query={"family": args.family, "params": params, "match": args.match},
        summaries_read=summaries,
        matches=len(rows),
        rows=rows,
    )

    what = args.family or "any family"
    if params:
        what += " at " + ", ".join(f"{k}={v}" for k, v in sorted(params.items()))
    if args.match:
        what += f" matching {args.match!r}"
    if not rows:
        print(f"{what}: no committed campaign summary records a negative result for it ({summaries} read)")
        return
    typed = sum(1 for r in rows if r["assumptions"] or r["revisit_if"])
    print(
        f"{what}: {_plural(len(rows), 'negative result')} across "
        f"{_plural(summaries, 'campaign summary', 'campaign summaries')}, "
        f"{typed} with assumptions or a revisit condition"
    )
    lim = None if args.full else max(1, args.limit)
    for r in rows if lim is None else rows[:lim]:
        fam = r["family"] or ("/".join(r["campaign_families"]) + " (the campaign's)" if r["campaign_families"] else "")
        pretty = ", ".join(f"{k}={v}" for k, v in sorted(r["params"].items()))
        head = f"  {r['campaign_id']}  {r['what']}"
        if fam:
            head += f"  [{fam}]"
        if pretty:
            head += f"  {pretty}"
        print(head)
        if r["detail"]:
            print(f"    {r['detail']}")
        if r["assumptions"]:
            print("    assumes: " + "; ".join(r["assumptions"]))
        if r["revisit_if"]:
            print(f"    revisit if: {r['revisit_if']}")
        if not r["assumptions"] and not r["revisit_if"]:
            tail = (
                f"; its direction card says a negative would teach: {r['what_a_negative_would_teach']}"
                if r["what_a_negative_would_teach"]
                else ""
            )
            print(f"    no assumptions or revisit condition recorded{tail}")
    if lim is not None and len(rows) > lim:
        print(f"  ... {len(rows) - lim} more (--limit N, --full)")


def cmd_screened(args):
    """Report whether this family at these parameters was already screened.

    The question to ask before paying for a ladder. Reads only committed
    campaign summaries, so a row here is a record someone left deliberately,
    not a reading of one machine's working directory.
    """
    params = dict(_kv_pairs(args.param))
    if args.params:
        try:
            params.update(json.loads(args.params))
        except ValueError as e:
            raise SystemExit(f"--params is not JSON: {e}") from None
    rows, quality, summaries = screening_rows(
        family=args.family, params=params, verdicts=tuple(args.verdict) if args.verdict else ()
    )

    _result(args).update(
        query={"family": args.family, "params": params, "verdict": list(args.verdict or [])},
        summaries_read=summaries,
        matches=len(rows),
        rows=rows,
        screen_quality=quality,
    )

    what = args.family or "any family"
    if params:
        what += " at " + ", ".join(f"{k}={v}" for k, v in sorted(params.items()))
    if not rows:
        print(f"{what}: no committed campaign summary records screening it ({summaries} read)")
        return
    print(
        f"{what}: {_plural(len(rows), 'screening record')} across "
        f"{_plural(summaries, 'campaign summary', 'campaign summaries')}"
    )
    lim = None if args.full else max(1, args.limit)
    for r in rows if lim is None else rows[:lim]:
        depth = (
            f"d<={r['screened_d']} at {r['trials']} trials"
            if r["screened_d"] is not None
            else (f"{r['trials']} trials, no weight recorded" if r["trials"] else "depth not recorded")
        )
        if r["backend"]:
            depth += f" ({r['backend']})"
        tail = f"  {r['verdict']}" if r["verdict"] else "  verdict not recorded"
        if r["backfilled"]:
            tail += ", backfilled"
        pretty = ", ".join(f"{k}={v}" for k, v in sorted(r["params"].items()))
        shown = pretty or "(no construction parameters recorded)"
        print(f"  {r['campaign_id']}  {r['family']}  {shown}")
        print(f"    {depth}{tail}")
    if lim is not None and len(rows) > lim:
        print(f"  ... {len(rows) - lim} more (--limit N, --full)")
    _print_registry_coverage(rows, quality)
    for q in quality:
        if q.get("spearman") is None:
            print(
                f"screen quality, {q['family']}: undefined over "
                f"{_plural(q.get('pairs') or 0, 'pair')} ({q['campaign_id']})"
            )
        else:
            print(
                f"screen quality, {q['family']}: Spearman "
                f"{q['spearman']:+.2f} over "
                f"{_plural(q.get('pairs') or 0, 'pair')} ({q['campaign_id']})"
            )


# ---------------------------------------------------------------------------
# curve: best-so-far verified efficiency against trials spent (issue #2735)
# ---------------------------------------------------------------------------
# Two series on one axis, because the failure this exists to show is the
# disagreement between them. A screen that inflates at low depth reads above
# the cell bar while the gate admits nothing near it, which is the 2026-09-20
# shape: 5.3M trials on a ladder whose deep rungs had already settled below
# the bar. Derived from the rows a campaign already commits; it measures
# nothing.


def _cell_bar(cell_query):
    """Best kd^2/n on the board in the named cell, using the site's own cells."""
    entries = _load_board_entries()
    if not entries:
        return None, None
    best, label = None, None
    for e in entries:
        for L, W in cells(e):
            if not _cell_matches(cell_query, L, W):
                continue
            if best is None or (e.get("eff") or 0) > best:
                best, label = e.get("eff") or 0, f"{L}/{W}"
    return best, label


def _plot(curve, width=58, height=14):
    """Render the curve as text: '#' verified best-so-far, 'o' screened."""
    pts = [
        (p["trials_cumulative"], p["screened_kd2_over_n"], p["verified_best_kd2_over_n"])
        for f in curve["families"]
        for p in f["points"]
    ]
    ys = [v for _, s, v in pts for v in (s, v) if v is not None]
    bar = (curve.get("bar") or {}).get("kd2_over_n")
    if bar is not None:
        ys.append(bar)
    xs = [x for x, _, _ in pts if x > 0]
    if not ys or not xs:
        return ["  (nothing to plot: no row carries both a reading and a trial count)"]
    lo_y, hi_y = min(ys), max(ys)
    if hi_y == lo_y:
        hi_y = lo_y + 1.0
    lo_x, hi_x = math.log10(min(xs)), math.log10(max(xs))
    if hi_x == lo_x:
        hi_x += 1.0

    grid = [[" "] * width for _ in range(height)]

    def cell(x, y):
        col = int(round((math.log10(x) - lo_x) / (hi_x - lo_x) * (width - 1)))
        row = int(round((hi_y - y) / (hi_y - lo_y) * (height - 1)))
        return max(0, min(height - 1, row)), max(0, min(width - 1, col))

    if bar is not None:
        r, _ = cell(max(xs), bar)
        grid[r] = ["-"] * width
    for x, s, v in pts:
        if x <= 0:
            continue
        if s is not None:
            r, c = cell(x, s)
            grid[r][c] = "o"
    for x, s, v in pts:
        if x > 0 and v is not None:
            r, c = cell(x, v)
            grid[r][c] = "#"

    out = []
    for i, row in enumerate(grid):
        label = f"{hi_y:8.2f}" if i == 0 else (f"{lo_y:8.2f}" if i == height - 1 else " " * 8)
        out.append(f"  {label} |{''.join(row)}")
    out.append(" " * 10 + f"  +{'-' * width}")
    out.append(" " * 10 + f"   {_si(min(xs)):<{width - 10}}{_si(max(xs)):>10}")
    out.append(" " * 10 + "   cumulative trials (log scale)")
    return out


def _si(v):
    """Shorten a trial count so a reader takes it in at a glance."""
    for cut, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if v >= cut:
            return f"{v / cut:g}{suffix}"
    return f"{v:g}"


def cmd_curve(args):
    """Plot best-so-far verified efficiency against trials spent, per family."""
    path = os.path.join(_ROOT, "research", "campaigns", args.campaign, "summary.json")
    if not os.path.exists(path):
        raise SystemExit(f"no committed summary at {os.path.relpath(path, _ROOT)}")
    with open(path, encoding="utf-8") as fh:
        summary = json.load(fh)

    bar, source = args.bar, "--bar"
    if bar is None:
        camp = os.path.join(os.path.dirname(path), "campaign.json")
        if os.path.exists(camp):
            with open(camp, encoding="utf-8") as fh:
                obj = (json.load(fh).get("campaign") or {}).get("objective")
            if (obj or {}).get("target") is not None:
                bar, source = obj["target"], "the campaign's objective.target"
    if bar is None and args.cell:
        bar, label = _cell_bar(args.cell)
        source = f"the board's best in {label}" if label else None
    if bar is None:
        source = None

    curve = curve_from_summary(summary, bar=bar, bar_source=source)
    _result(args).update(curve=curve)

    if args.write:
        out = os.path.join(os.path.dirname(path), "curve.json")
        write_curve(curve, out)
        print(f"wrote {os.path.relpath(out, _ROOT)}")

    h = curve["headline"]
    print(
        f"{curve['campaign_id']}: best verified kd^2/n "
        f"{_fmt(h['best_verified_kd2_over_n'])} over "
        f"{_si(h['trials_spent'])} trials"
    )
    if bar is None:
        print(
            "  no bar: pass --bar, or --cell to take the board's best in a "
            "cell, or give the campaign an objective.target"
        )
    else:
        print(f"  bar {bar:g} ({source})")
        if h["reached_bar"]:
            print(f"  reached it after {_si(h['trials_to_bar'])} trials")
        elif h["screened_reached_bar_but_gate_did_not"]:
            print(
                "  never reached it, and the screen did: the ladder read "
                "above the bar and the gate admitted nothing there"
            )
        else:
            print("  never reached it, and neither did the screen")
    for line in _plot(curve):
        print(line)
    print("  # best verified so far, o each screened reading, - the bar")
    for f in curve["families"]:
        print(
            f"  {f['family']}: {_fmt(f['best_verified_kd2_over_n'])} "
            f"verified over {_si(f['trials_spent'])} trials"
            + (f", bar at {_si(f['trials_to_bar'])}" if f["trials_to_bar"] is not None else "")
        )


def _fmt(v):
    """Format an efficiency, or say it is absent."""
    return "none" if v is None else f"{v:.2f}"


# ---------------------------------------------------------------------------
# reproduce: one command that re-runs an entry's evidence chain (issue #2220)
# ---------------------------------------------------------------------------
# Orchestration only. Every stage below calls the trusted module that already
# owns it -- validate_candidate, circuit_verify, ler_verify, certify -- so
# there is no second implementation of any check here, and verify/ is imported
# read-only. The receipt this produces is NON-AUTHORITATIVE: running it never
# changes whether an entry passes, what tier it holds, or where it ranks.

REPRO_STAGES = ("verify", "circuits", "ler", "certify", "construction")

# What a stage can come back as. Kept apart on purpose: "the claim re-derived
# bit for bit" and "a Monte Carlo re-measurement landed inside the declared
# interval" are different evidence, and collapsing them would overstate the
# weaker one.
ST_SKIPPED = "skipped"  # flag not requested
ST_NOT_APPLICABLE = "not_applicable"  # the entry makes no such claim
ST_NOT_REPRODUCIBLE = "not_reproducible"  # the claim exists, nothing can re-derive it
ST_BUDGET = "budget_exceeded"  # hit its declared bound
ST_VERIFIED = "verified"  # trusted gate passed at the declared seed
ST_RECONSTRUCTED = "reconstructed"  # code object rebuilt and fingerprint matched
ST_CERTIFIED = "certified"  # certify.py re-run and agreed with certs/
ST_BENCH = "benchmark_reproduced"  # circuits bit-exact / ler within its interval
ST_FAILED = "failed"  # ran, and disagreed


def _repro_root():
    return _ROOT


def _sha256_file(path):
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _repro_manifest(slug):
    """Read the committed manifest for an entry, or None.

    A manifest is optional because everything except the construction status is
    derivable from the entry itself. It exists to declare the one thing the
    entry cannot: whether the search that found the code was committed.
    """
    path = os.path.join(_repro_root(), "repro", f"{slug}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _stage_decl(manifest, stage):
    return ((manifest or {}).get("stages") or {}).get(stage) or {}


def _repro_environment():
    """Record what this reproduction is actually running under."""
    env = {"python": sys.version.split()[0]}
    try:
        import stim

        env["stim"] = stim.__version__
    except Exception:
        env["stim"] = None
    lock = os.path.join(_repro_root(), "uv.lock")
    env["uv_lock_sha256"] = _sha256_file(lock) if os.path.exists(lock) else None
    try:
        import validate_candidate as _vc

        env["validator_source_sha256"] = _vc.source_sha256()
    except Exception:
        env["validator_source_sha256"] = None
    env["commit"] = _git_head()
    return env


def _git_head():
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=_repro_root(), capture_output=True, text=True, check=False
        )
        return out.stdout.strip() or None
    except OSError:
        return None


def _repro_verify(doc, decl, seed):
    """Stage 1: the trusted gate, at the declared seed."""
    import validate_candidate as vc

    verdict = vc.validate_candidate(doc, seed=seed, refute=False)
    gates = verdict.get("gates", {})
    cand = verdict.get("candidate", {})
    ok = bool(gates.get("verify", {}).get("ok"))
    return {
        "status": ST_VERIFIED if ok else ST_FAILED,
        "seed": verdict.get("validator", {}).get("seed", seed),
        "computed": {
            "n": cand.get("n"),
            "k": cand.get("k"),
            "d": cand.get("d"),
            "fingerprint": cand.get("fingerprint"),
            "signature": cand.get("signature"),
        },
        "detail": "structural checks and both witnesses re-checked"
        if ok
        else "; ".join(c["detail"] for c in gates.get("verify", {}).get("checks", []) if not c.get("ok"))[:400],
    }


def _repro_circuits(doc, slug, decl):
    """Stage 2: re-derive the .dem from the committed .stim, bit for bit."""
    if not doc.get("circuit"):
        return {"status": ST_NOT_APPLICABLE, "detail": "no circuit block"}
    from circuit_verify import verify_circuit

    cdir = os.path.join(_repro_root(), "circuits", slug)
    if not os.path.isdir(cdir):
        return {"status": ST_NOT_REPRODUCIBLE, "detail": f"circuits/{slug}/ is not in the tree"}
    rep = verify_circuit(doc, cdir)
    bad = [c["detail"] for c in rep.get("checks", []) if not c.get("ok")]
    return {
        "status": ST_BENCH if rep.get("ok") else ST_FAILED,
        "determinism": "bit_exact_under_pin",
        "stim_version": (doc.get("circuit") or {}).get("stim_version"),
        "detail": "detector error model re-derived from the committed .stim" if rep.get("ok") else "; ".join(bad)[:400],
    }


def _repro_ler(doc, slug, decl):
    """Stage 3: the LER arithmetic exactly, then a seeded re-measurement.

    ``verify_ler`` owns both halves. Agreement here is agreement inside the
    entry's own ci95, which is what a Monte Carlo claim can offer and is
    reported as such rather than as a match.
    """
    circ = doc.get("circuit") or {}
    if not circ.get("ler"):
        return {"status": ST_NOT_APPLICABLE, "detail": "no circuit.ler block"}
    from ler_verify import verify_ler

    cdir = os.path.join(_repro_root(), "circuits", slug)
    if not os.path.isdir(cdir):
        return {"status": ST_NOT_REPRODUCIBLE, "detail": f"circuits/{slug}/ is not in the tree"}
    rep = verify_ler(doc, cdir)
    bad = [c["detail"] for c in rep.get("checks", []) if not c.get("ok")]
    if any("ldpc is not installed" in b for b in bad):
        return {"status": ST_NOT_REPRODUCIBLE, "detail": "the decoder is missing; install the research extra"}
    return {
        "status": ST_BENCH if rep.get("ok") else ST_FAILED,
        "determinism": "arithmetic_exact_remeasurement_within_ci95",
        "detail": "ler_per_round and ci95 recomputed, and re-measured on an "
        "independent seed inside the declared interval"
        if rep.get("ok")
        else "; ".join(bad)[:400],
    }


def _repro_certify(doc, slug, decl):
    """Stage 4: re-run the bounded exact certifier and compare to certs/."""
    cert_path = os.path.join(_repro_root(), "certs", f"{slug}.json")
    if not os.path.exists(cert_path):
        return {"status": ST_NOT_APPLICABLE, "detail": "no committed cert"}
    with open(cert_path, encoding="utf-8") as f:
        committed = json.load(f)
    tlim = decl.get("tlim_seconds", 600)
    try:
        from certify import certify
    except ImportError as e:
        return {"status": ST_NOT_REPRODUCIBLE, "detail": f"the certifier is unavailable: {e}"}
    got = certify(doc, tlim=tlim)
    if not got.get("d_exact") and committed.get("d_exact"):
        return {
            "status": ST_BUDGET,
            "detail": f"the solver did not close both sides within {tlim}s; the committed cert claims exact",
        }
    same = got.get("d_exact") == committed.get("d_exact") and all(
        got.get("sides", {}).get(s, {}).get("value") == committed.get("sides", {}).get(s, {}).get("value")
        for s in ("X", "Z")
    )
    return {
        "status": ST_CERTIFIED if same else ST_FAILED,
        "tlim_seconds": tlim,
        "solver": got.get("solver"),
        "detail": "re-certified and agreed with certs/" + slug + ".json"
        if same
        else f"disagrees with the committed cert: {got.get('sides')}",
    }


def _repro_construction(doc, slug, decl):
    """Stage 5: re-derive H_X and H_Z from a committed recipe, if there is one.

    The code object always reconstructs, because the matrices are in the entry.
    What usually does not is the SEARCH that found it. An entry with no
    committed recipe says not_reproducible and says why, which is a first-class
    answer rather than a gap.
    """
    status = decl.get("status")
    if status in (None, "not_reproducible"):
        return {
            "status": ST_NOT_REPRODUCIBLE,
            "detail": decl.get("reason") or "no constructor recipe is declared for this entry",
        }
    if status == "not_applicable":
        return {"status": ST_NOT_APPLICABLE, "detail": decl.get("reason", "")}
    script = decl.get("script")
    if not script:
        return {
            "status": ST_NOT_REPRODUCIBLE,
            "detail": "the manifest declares the stage applicable but names no script",
        }
    path = os.path.join(_repro_root(), script)
    if not os.path.exists(path):
        return {"status": ST_NOT_REPRODUCIBLE, "detail": f"{script} is not in this tree"}
    cmd = [sys.executable, path] + [str(a) for a in decl.get("args", [])]
    budget = decl.get("budget_seconds", 900)
    try:
        run = subprocess.run(cmd, cwd=_repro_root(), capture_output=True, text=True, timeout=budget, check=False)
    except subprocess.TimeoutExpired:
        return {"status": ST_BUDGET, "detail": f"{script} exceeded {budget}s"}
    if run.returncode != 0:
        return {"status": ST_FAILED, "detail": f"{script} exited {run.returncode}: {run.stderr.strip()[:300]}"}
    # The recipe is matched by the fingerprint the verifier computes, not by
    # the bytes of a rebuilt file: two runs may order rows differently and
    # still be the same stabilizer code.
    from qldpc_verify import verify as _verify

    want = (_verify(doc) or {}).get("fingerprint")
    got = None
    for line in (run.stdout or "").splitlines():
        if line.strip().startswith("fingerprint="):
            got = line.strip().split("=", 1)[1].strip()
    if got is None:
        return {"status": ST_FAILED, "detail": f"{script} printed no 'fingerprint=' line to compare"}
    return {
        "status": ST_RECONSTRUCTED if got == want else ST_FAILED,
        "script": script,
        "detail": "the recipe rebuilt this entry's stabilizer code"
        if got == want
        else f"rebuilt a different code ({got} != {want})",
    }


def cmd_reproduce(args):
    """Re-run one board entry's evidence chain and write a receipt.

    The cheap deterministic core (the trusted gate) runs by default; every
    expensive stage is opt-in behind its own flag, because an exact
    certification or an LER re-measurement is minutes to hours and CI is not
    where they belong.
    """
    slug = args.slug[:-5] if args.slug.endswith(".json") else args.slug
    slug = os.path.basename(slug)
    path = os.path.join(_repro_root(), "codes", f"{slug}.json")
    if not os.path.exists(path):
        print(f"no such board entry: codes/{slug}.json", file=sys.stderr)
        return 2
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    manifest = _repro_manifest(slug)
    digest = _sha256_file(path)

    want = {s: getattr(args, s) for s in REPRO_STAGES}
    if args.all:
        want = {s: True for s in REPRO_STAGES}
    want["verify"] = True  # the core is never skipped

    print(f"reproduce {slug}  sha256={digest[:16]}...")
    if manifest:
        print(f"  manifest: repro/{slug}.json (version {manifest.get('manifest_version')})")
        declared = manifest.get("artifact_sha256")
        if declared and declared != digest:
            print("  note: the entry has changed since the manifest was written; both digests are in the receipt")
    else:
        print("  manifest: none committed; stages derived from the entry")

    runners = {
        "verify": lambda d: _repro_verify(doc, d, args.seed),
        "circuits": lambda d: _repro_circuits(doc, slug, d),
        "ler": lambda d: _repro_ler(doc, slug, d),
        "certify": lambda d: _repro_certify(doc, slug, d),
        "construction": lambda d: _repro_construction(doc, slug, d),
    }
    stages = {}
    for name in REPRO_STAGES:
        decl = _stage_decl(manifest, name)
        if not want[name]:
            stages[name] = {"status": ST_SKIPPED, "detail": f"--{name} not requested"}
        elif decl.get("status") == "not_applicable":
            stages[name] = {"status": ST_NOT_APPLICABLE, "detail": decl.get("reason", "declared not applicable")}
        else:
            stages[name] = runners[name](decl)
        st = stages[name]
        print(f"  {name:<13} {st['status']:<22} {st.get('detail', '')[:90]}")

    failed = [n for n, s in stages.items() if s["status"] == ST_FAILED]
    overall = "disagreed" if failed else "reproduced"
    receipt = {
        "receipt_version": "1",
        "receipt_kind": "reproduction",
        "artifact": {
            "slug": slug,
            "path": f"codes/{slug}.json",
            "sha256": digest,
            "manifest_sha256": (
                _sha256_file(os.path.join(_repro_root(), "repro", f"{slug}.json")) if manifest else None
            ),
            "manifest_artifact_sha256": (manifest or {}).get("artifact_sha256"),
        },
        "environment": _repro_environment(),
        "stages": stages,
        "overall": overall,
        "authority": "non-authoritative: this receipt records a reproduction "
        "attempt and never changes an entry's verdict, tier, or "
        "ranking",
    }
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(receipt, f, indent=2, sort_keys=True)
            f.write("\n")
        print(f"  receipt -> {args.out}")
    print(f"  overall: {overall}")
    return 1 if failed else 0


def _warn_if_hooks_unset(root=_ROOT, stream=None):
    """Emit a one-line warning when local .githooks are not configured for this clone."""
    import subprocess as _sp

    stream = sys.stderr if stream is None else stream
    try:
        r = _sp.run(
            ["git", "config", "--get", "core.hooksPath"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return False
    val = (r.stdout or "").strip() if r.returncode == 0 else ""
    if val != ".githooks":
        print(
            "warning: local git hooks are not enabled (run: git config core.hooksPath .githooks)",
            file=stream,
        )
        return True
    return False


def cmd_preflight(args):
    """Run the cheap pre-submission checks and exit non-zero on the first failure.

    The checks are: submission scope, codes format, ruff, family tag, board
    tests, prose.
    """
    import subprocess as _sp

    _warn_if_hooks_unset(_ROOT)

    base = args.base_ref or ""
    if not base:
        # prefer upstream/main when available, fall back to origin/main
        # (mirroring verify/prepush_prose_check.sh). Refuse, rather than
        # silently diff against a fork's stale main, when there is no
        # upstream remote and origin is not the canonical repository.
        try:
            _sp.run(["git", "remote", "get-url", "upstream"], check=True, capture_output=True, cwd=_ROOT)
            base = "upstream/main"
        except Exception:
            origin_url = ""
            try:
                r = _sp.run(
                    ["git", "remote", "get-url", "origin"],
                    check=True,
                    capture_output=True,
                    text=True,
                    cwd=_ROOT,
                )
                origin_url = (r.stdout or "").strip()
            except Exception:
                origin_url = ""
            canonical = "unitaryfoundation/qldpc-challenge"
            if canonical not in origin_url:
                print("ERROR: no upstream remote, and origin is not the canonical repository:", file=sys.stderr)
                print("       %s" % (origin_url or "(none)"), file=sys.stderr)
                print("       Add the canonical repository as a remote and fetch it:", file=sys.stderr)
                print(
                    "         git remote add upstream https://github.com/unitaryfoundation/qldpc-challenge.git",
                    file=sys.stderr,
                )
                print("         git fetch upstream", file=sys.stderr)
                print("       or pass --base-ref <remote>/main explicitly.", file=sys.stderr)
                raise SystemExit(2)
            base = "origin/main"
    # verify the base ref exists before degrading behavior on it
    if (
        not _sp.run(
            ["git", "rev-parse", "--verify", "--quiet", base],
            cwd=_ROOT,
            capture_output=True,
            check=False,
        ).returncode
        == 0
    ):
        print("ERROR: base ref '%s' not found; fetch or pass --base-ref <ref>." % base, file=sys.stderr)
        raise SystemExit(2)

    def run(label, cmd):
        print(f"== {label} ==")
        r = _sp.run(cmd, cwd=_ROOT, check=False)
        if r.returncode != 0:
            print(f"preflight: FAILED at {label}", file=sys.stderr)
            raise SystemExit(r.returncode)

    run(
        "submission scope",
        ["uv", "run", "--frozen", "python", "verify/check_submission_scope.py", "--root", _ROOT, "--base", base],
    )
    # canonical JSON and <n>-<k>-<d> naming of changed codes/ entries, as
    # pr-checks runs it: a hand-written indent-2 file passes every other
    # local check and is refused only in CI.
    run(
        "codes format",
        ["uv", "run", "--frozen", "python", "verify/check_codes_format.py", "--root", _ROOT, "--base", base],
    )

    # ruff on added Python files
    out = _sp.run(
        ["git", "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", f"{base}...HEAD", "--", "*.py"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    added = [f for f in out.stdout.split("\x00") if f]
    if added:
        run("ruff check", ["uv", "run", "--frozen", "--only-group", "dev", "ruff", "check", *added])
        run("ruff format", ["uv", "run", "--frozen", "--only-group", "dev", "ruff", "format", "--check", *added])

    run(
        "family-tag consistency",
        [
            "uv",
            "run",
            "--frozen",
            "--extra",
            "research",
            "python",
            "-m",
            "pytest",
            "-q",
            "verify/test_family_tag_consistency.py",
        ],
    )
    run(
        "board-marked tests",
        ["uv", "run", "--frozen", "--extra", "research", "python", "run_tests.py", "-m", "board"],
    )

    body = getattr(args, "body_file", "") or "/dev/null"
    run("prose", ["verify/prepush_prose_check.sh", body])

    if getattr(args, "gate", False):
        # CI's refutation battery on the changed entries (issue #7688): the
        # same script the verify job runs, at a fresh seed, so a claim that
        # falls here falls before the PR is opened rather than after.
        run(
            "gate (CI's refutation battery on the changed entries)",
            ["uv", "run", "--frozen", "--extra", "research", "python", "verify/gate_changed.py", base],
        )

    print("preflight: OK")


def build_parser():
    """Return the command-line parser.

    `main` parses with it; `submit-batch` parses each candidate's `submit`
    argument list through it as well, so the per-code defaults live in one
    place (issue #7449).
    """
    p = argparse.ArgumentParser(
        prog="qldpc",
        description="qLDPC challenge submission tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("submit", help="build, verify, and prepare a code submission")
    s.add_argument("code", help=".npz with H_X/H_Z (+ optional coords) or a .json draft")
    s.add_argument("--authors", nargs="+", required=True, help="one or more: @github-handle and/or 'First Last'")
    s.add_argument(
        "--anonymous",
        action="store_true",
        help="explicitly submit without a GitHub @handle; the entry will not be bound to an account",
    )
    s.add_argument("--construction", default="", help="how the code was built (family, polynomials, search)")
    s.add_argument(
        "--model",
        default="",
        help="self-reported model that produced it, named to a specific "
        "version, e.g. 'Claude Opus 4.8' (not a bare 'Claude'), or "
        "'human' if a person, not a model, produced the code. "
        "Required when the run files a PR (--open-pr): the merge gate "
        "refuses an entry whose provenance.model is empty; other runs "
        "write a loud warning. 'human' is claimed, not verified; the "
        "verifier requires a version if a model is named)",
    )
    s.add_argument(
        "--harness",
        default="",
        help="optional, self-reported agent harness or tooling that ran "
        "the model, e.g. 'OpenCode agent harness'. Recorded in "
        "provenance.harness, separate from --model so model "
        "attribution stays clean. Omit when no harness was involved "
        "or when the harness is already named inside --model. "
        "May be given without --model to credit tooling alone; "
        "provenance.harness is then recorded with no subject.",
    )
    s.add_argument("--notes", default="")
    s.add_argument(
        "--note-file",
        default="",
        help="markdown research note staged as notes/<slug>.md and "
        "rendered publicly beside the code: the search story "
        "— hypothesis, sweep sizes, confirmation ladder, dead "
        "ends (see notes/TEMPLATE.md; 10 KiB cap)",
    )
    s.add_argument(
        "--auto-slug",
        action="store_true",
        help="when (n, k, d) is taken by a different code, file under the next free suffix (32-14-4-b) "
        "instead of refusing; submit-batch passes this",
    )
    s.add_argument(
        "--stub-note",
        action="store_true",
        help="with no --note-file, stage a generated note whose unrecorded sections say so, with no "
        "placeholders, and let --open-pr ship it; submit-batch passes this",
    )
    s.add_argument("--date", default="", help="submission date (YYYY-MM-DD); defaults to today")
    s.add_argument("--name", default="")
    s.add_argument(
        "--family",
        choices=list(FAMILY_CHOICES),
        help="construction family tag (a filter, not a ranking; track membership is computed from H and the layout)",
    )
    s.add_argument(
        "--coords",
        default="",
        help="coordinates file (.npz key coords, or whitespace .txt), "
        "one [x, y] or [x, y, z] row per qubit; the verifier "
        "derives the 2d-local class from a planar layout",
    )
    s.add_argument(
        "--layers",
        type=int,
        default=None,
        help="physical layers for a 2d-local layout (1 = single layer, 2 = bilayer); "
        "default: the draft locality's layers when the draft carries a layout, else 1",
    )
    b = s.add_argument_group(
        "search budget",
        "optional provenance.search_budget block (schema 0.3): what the search "
        "that produced this code cost. Self-reported and unchecked; recorded so "
        "cost per discovery is comparable across entries. Flags override keys "
        "of --budget-json.",
    )
    b.add_argument(
        "--budget-json",
        default="",
        metavar="FILE_OR_JSON",
        help="JSON object with any of: candidates_screened, "
        "ris_trials_per_side, cpu_hours, gpu_hours, llm_tokens "
        "(model -> tokens), wall_clock_hours, tool, notes; a "
        "file path or an inline '{...}'",
    )
    b.add_argument(
        "--budget-candidates-screened",
        type=int,
        default=None,
        metavar="N",
        help="codes built and screened before this one",
    )
    b.add_argument(
        "--budget-ris-trials-per-side",
        type=int,
        default=None,
        metavar="N",
        help="deepest RIS budget spent per side on this code during the search",
    )
    b.add_argument("--budget-cpu-hours", type=float, default=None, metavar="H")
    b.add_argument("--budget-gpu-hours", type=float, default=None, metavar="H")
    b.add_argument(
        "--budget-llm-tokens",
        action="append",
        default=None,
        metavar="MODEL=COUNT",
        help="tokens consumed per model, repeatable, e.g. 'Claude Opus 4.8=1800000'",
    )
    b.add_argument("--budget-wall-clock-hours", type=float, default=None, metavar="H")
    b.add_argument("--budget-tool", default="", help="the search harness, e.g. 'research/kit/search.py + gf2_fast'")
    b.add_argument("--budget-notes", default="", help="what the numbers cover and what they leave out")
    c = s.add_argument_group(
        "circuit tier",
        "with --circuit (or --circuits DIR), memory_x and memory_z syndrome-extraction "
        "circuits (RFC 0001) are generated, searched for d_circ witnesses, verified, and "
        "written under circuits/<slug>/: an interleaved two-block schedule for "
        "bicycle-type codes, a layout zigzag for surface patches, and a "
        "generic sequential schedule otherwise. d_circ is penalty-only, so a "
        "circuit can discount an entry but never inflate it. The default is the "
        "code tier only, as for submit-batch: the circuit search runs to its "
        "wall-clock cap on each basis (about six minutes a code), and circuits "
        "can be added to an entry later.",
    )
    c.add_argument(
        "--circuit",
        action="store_true",
        help="also generate, search, and verify the circuit tier (about six minutes more per code)",
    )
    c.add_argument(
        "--no-circuit",
        action="store_true",
        help="code tier only; the default, kept so existing commands keep working",
    )
    c.add_argument(
        "--circuits",
        default="",
        metavar="DIR",
        help="use your own memory_x.stim and memory_z.stim from DIR "
        "(canonical noise recipe, see verify/circuit_tools.py) "
        "instead of generating them; the .dem files are "
        "derived with the pinned stim and the witnesses "
        "searched for you",
    )
    c.add_argument(
        "--circuit-rounds",
        type=int,
        default=None,
        metavar="R",
        help="extraction rounds per memory circuit (default d, the minimum the verifier accepts)",
    )
    c.add_argument(
        "--circuit-candidates",
        type=int,
        default=6,
        metavar="N",
        help="schedules screened at two rounds before the deep search settles on one (default 6)",
    )
    # The gate searches each committed DEM for CIRCUIT_SECONDS worth of trials
    # and stops at 1.5x that wall clock (gate_changed._circuit_budget); the
    # deep search here runs twice the gate's trial budget under that same cap,
    # so a witness that survives it is one the gate is unlikely to beat. The
    # default is read from the gate so the two cannot drift (issue #7383). A
    # shorter cap does not make the claim safer: the search finds the
    # lightest fault set it can, so less search means a higher d_circ, which
    # the gate then lowers.
    from gate_changed import _circuit_budget  # noqa: E402

    _, circuit_cap = _circuit_budget(1, True)
    c.add_argument(
        "--circuit-seconds",
        type=float,
        default=circuit_cap,
        metavar="S",
        help=f"wall-clock cap per basis for the deep witness search (default {circuit_cap:g}, "
        "the CI gate's own cap; the search runs twice the gate's trial budget under it, "
        "so a shorter cap on a slow machine risks a d_circ the gate then lowers)",
    )
    c.add_argument("--circuit-seed", type=int, default=0)
    s.add_argument("--trials", type=int, default=20000, help="RIS trials for the distance witness search")
    s.add_argument(
        "--no-structural",
        action="store_true",
        help="skip the gate's stages before the RIS battery (the stabilizer-word check, the circulant-GB pre-pass, "
        "the orbit fold and, from 100 qubits, the Sisyphus search) that submit runs at CI's budget after its own "
        "witness search; the first three are deterministic and cheap, the last takes up to four minutes on a "
        "claim it cannot lower, and a find lowers the "
        "claim. A run that reuses a draft's witnesses does not run them",
    )
    # internal: submit-batch --jobs writes a gated candidate with --reuse-witnesses and names the RIS
    # depth its gating pass searched at, so the PR body credits that search rather than "reused"
    s.add_argument("--gating-pass-trials", type=int, default=0, help=argparse.SUPPRESS)
    s.add_argument(
        "--reuse-witnesses",
        action="store_true",
        help="start from the distance witnesses already present in "
        "a JSON draft instead of searching for them again: the "
        "witnesses are validated against the rebuilt matrices, "
        "their weight is taken from the witness (a draft whose "
        "value disagrees is reported), and the accelerator pass "
        "still runs and may tighten the claim. CSS drafts reuse "
        "distance.X/Z, stabilizer drafts reuse distance.P. A draft "
        "whose witness cannot be used is refused, never replaced "
        "by a search. Requires a JSON draft (rejected for .npz "
        "input) and the accelerator pass (rejected with "
        "--fast-trials 0). Preserves the witness and its weight, "
        "not an `exact` confidence label.",
    )
    s.add_argument(
        "--peer-audit",
        default="",
        metavar="FILE",
        help="the record research/audits/leader_audit.py pair --json-out "
        "wrote for this candidate; required when the gain over a "
        "board entry is on d alone (same n, k, and check weight), "
        "and it must be credible, at least as deep as this run's "
        "search, and cover every such entry (issue #4236)",
    )
    s.add_argument(
        "--allow-implausible-distance",
        action="store_true",
        help="submit a claim research/kit/bounds.py rates implausible: past the "
        "nondegenerate quantum Hamming bound, or a non-exact claim at n >= 100 "
        "at least 1.5x the Gilbert-Varshamov reference. Without it such a claim "
        "is refused; a claim past the quantum Singleton bound is refused regardless",
    )
    s.add_argument(
        "--keep-wl-matches",
        action="store_true",
        help="file a candidate whose point is occupied by a board entry "
        "whose WL signature matches it but that the permutation audit "
        "could not separate (issue #7689), instead of refusing it",
    )
    s.add_argument(
        "--fast-trials",
        type=int,
        default=2_000_000,
        help="gf2_fast trials used to tighten the claim. 0 disables "
        "the accelerator and the PR body says so; a positive "
        "budget is refused when the accelerator is not built, "
        "so the pass is never skipped silently",
    )
    s.add_argument(
        "--min-fast-trials",
        type=int,
        default=REUSE_MIN_FAST_TRIALS,
        help="the accelerator budget a --reuse-witnesses run must "
        "have (default: research/kit/promote.py's floor); "
        "lower it to file a thinner claim knowingly",
    )
    s.add_argument(
        "--no-deep",
        action="store_true",
        help="run no distance search: carry the draft's witnesses and the ladder their witness_provenance "
        "records (every side must record survived_samples at or above --min-fast-trials, the floor "
        "research/kit/promote.py reuses a witness at); the verifier's own refutation still runs, and the "
        "PR body says the claim rests on the draft's ladder (issue #7570)",
    )
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--out", default=os.path.join(_ROOT, "codes"))
    s.add_argument(
        "--slug",
        default="",
        help="override the board slug (default <n>-<k>-<d>) used for "
        "codes/<slug>.json, notes/<slug>.md, circuits/<slug>/, "
        "the PR branch, and the PR body. Use a suffixed slug "
        "(e.g. 32-14-4-b) when a distinct code collides with "
        "an existing entry on (n, k, d), instead of "
        "overwriting it (issue #5732).",
    )
    s.add_argument("--force", action="store_true", help="overwrite an existing codes/<slug>.json")
    s.add_argument(
        "--no-trivial-cert",
        action="store_true",
        help="do not mint certs/<slug>.json with the linear-algebra lower bound d >= 2 (issue #7632)",
    )
    s.add_argument("--dry-run", action="store_true", help="build and verify but do not write the file")
    s.add_argument(
        "--json",
        action="store_true",
        help="print exactly one JSON object on stdout describing "
        "the result (stage, slug, code_path, note_path, "
        "title, body_file, branch, next_steps, pr_url, or "
        "error) and move the human-readable output to "
        "stderr; with --dry-run the object carries the full "
        "submission under `doc`",
    )
    s.add_argument("--open-pr", action="store_true", help="create the branch, commit, push, and open the PR")
    s.add_argument(
        "--pr-title",
        default="",
        help="the PR title (and commit message) instead of 'Add [[n,k,d]] <descriptor>'; it must contain "
        "[[n,k,d]], which is rewritten to the parameters the run files if the search lowers d (issue #8375)",
    )
    s.add_argument(
        "--base-ref",
        default="",
        help="start the submission branch from this ref (e.g. "
        "origin/main) and return to the current branch "
        "afterwards, so successive --open-pr runs from one "
        "checkout produce independent one-code PRs",
    )
    s.epilog = (
        "Fast path (code tier only, no circuits, no accelerator tightening):\n"
        "  ./qldpc submit code.npz --authors @handle --no-circuit --fast-trials 0 --json\n"
        "Machine mode: pass --json for one record on stdout (errors carry a 'hint')."
    )
    s.set_defaults(func=cmd_submit)

    sb = sub.add_parser(
        "submit-batch",
        help="dedup, gate, and file a batch of candidates, one independent PR per code",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "The bulk path as one command (issue #7449). The candidates are "
            "loaded, deduplicated inside the batch (same code, or a probable "
            "permutation of one) and against the board, then each survivor is "
            "run through `submit` with the shared flags and, with --open-pr, "
            "filed as its own pull request from --base-ref. The batch gates every "
            "survivor before it files any, and what it files is board-advancing, "
            "of distance at least 2, and distinct in (n, k, d, w) and track cell "
            "(issue #7564): a d = 1 placeholder is dropped, a declared point the "
            "board already dominates is refused before its search, a candidate "
            "another candidate of the batch dominates in its cell is dropped, and "
            "a second code at the same (n, k, d, w) in the same cell is dropped "
            "(AGENTS.md: one PR per frontier point). The record lists every "
            "candidate with its status: filed, written, dry-run, duplicate, "
            "parameter-tie, dominated, placeholder, refused (the gate or the "
            "frontier rule), error, or unfiled (gated and written, but an "
            "--open-pr failure stopped the batch before its PR). Exit 0 when "
            "every candidate was filed, written, or dropped by the batch's own "
            "rules; 1 otherwise."
        ),
        epilog=(
            "Typical run (code tier only; circuits are added later with the circuit tools):\n"
            "  ./qldpc submit-batch research/candidates/<run>/*.json --authors @handle \\\n"
            '      --model "Claude Opus 4.8" --open-pr --json --summary-file batch.json\n'
            "The accelerator pass runs at submit's own default; pass --fast-trials 0\n"
            "only to file shallow claims knowingly (the PR body then says so)."
        ),
    )
    sb.add_argument(
        "candidates",
        nargs="*",
        help=".npz/.json candidates, directories of them, or globs; the kit's sidecar files "
        "(*.verdict.json, *.recipe.json, ...) are skipped",
    )
    sb.add_argument(
        "--manifest",
        action="append",
        default=[],
        metavar="FILE",
        help="a JSON list of candidate paths, or {'defaults': {...}, 'candidates': [...]} whose entries are a "
        "path or {'path', and any of " + ", ".join(MANIFEST_KEYS) + "}; an entry's keys override the shared "
        "flags for that candidate, and relative paths are taken against the manifest's directory (repeatable)",
    )
    sb.add_argument("--authors", nargs="+", required=True, help="one or more: @github-handle and/or 'First Last'")
    sb.add_argument("--anonymous", action="store_true", help="as for submit")
    sb.add_argument(
        "--model",
        default="",
        help="as for submit; one value for the whole batch, and required "
        "unless --dry-run (the manifest may carry it per candidate)",
    )
    sb.add_argument("--harness", default="", help="as for submit; one value for the whole batch")
    sb.add_argument("--construction", default="", help="as for submit; one value for the whole batch")
    sb.add_argument("--family", default="", help="as for submit; one value for the whole batch")
    sb.add_argument(
        "--note-dir",
        default="",
        metavar="DIR",
        help="DIR/<candidate file stem>.md is passed as --note-file when it exists; otherwise submit stages its stub",
    )
    sb.add_argument(
        "--no-auto-slug",
        action="store_true",
        help="refuse a candidate whose (n, k, d) a different code holds, as submit does, instead of "
        "filing it under the next free suffix",
    )
    sb.add_argument(
        "--no-stub-note",
        action="store_true",
        help="stop at a candidate with no note instead of shipping a generated one",
    )
    sb.add_argument(
        "--circuit",
        action="store_true",
        help="generate the circuit tier too (default: code tier only, --no-circuit, with circuits added later)",
    )
    sb.add_argument("--trials", type=int, default=20000, help="RIS trials for the distance witness search")
    sb.add_argument(
        "--fast-trials",
        type=int,
        default=2_000_000,
        help="accelerator trials per side, submit's own default; 0 skips the pass "
        "and the PR body says so (CI runs the accelerator at depth, so a shallow "
        "claim is what it refutes)",
    )
    sb.add_argument("--seed", type=int, default=0)
    sb.add_argument(
        "--jobs",
        type=int,
        default=1,
        metavar="N",
        help="gate N candidates at once in worker processes (0: one per CPU; default 1, one at a time). "
        "With N > 1 every candidate is first gated as a dry run in parallel, the batch's frontier rules "
        "run on the gated parameters, and the survivors are then written one at a time, reusing the "
        "gating pass's witnesses when --fast-trials is at least the reuse floor, so slugs are chosen "
        "in order exactly as a serial batch chooses them. Each worker can use several hundred MB at "
        "large n, and the accelerator already runs 8 threads per call",
    )
    sb.add_argument(
        "--no-deep",
        action="store_true",
        help="as for submit: every candidate carries its witness ladder and nothing is searched for "
        "(a candidate whose ladder is missing or below --min-fast-trials is refused at its own row)",
    )
    sb.add_argument(
        "--min-fast-trials", type=int, default=None, help="as for submit; the floor --no-deep holds each ladder to"
    )
    sb.add_argument("--allow-implausible-distance", action="store_true", help="as for submit")
    sb.add_argument(
        "--keep-wl-matches",
        action="store_true",
        help="keep a candidate whose WL signature matches an earlier one in the batch without "
        "the permutation audit; by default the audit decides, and only an audited equivalent is dropped",
    )
    sb.add_argument(
        "--keep-parameter-ties",
        action="store_true",
        help="file a second code with the same (n, k, d, w) in the same track cell as one already filed in this batch",
    )
    sb.add_argument(
        "--against-open-prs",
        action="store_true",
        help="also dedup against the codes in open pull requests (fetched with gh, cached by "
        "research/kit/dedup_oracle.py)",
    )
    sb.add_argument(
        "--open-pr-limit", type=int, default=200, help="open pull requests to index with --against-open-prs"
    )
    sb.add_argument("--out", default=os.path.join(_ROOT, "codes"))
    sb.add_argument("--force", action="store_true", help="as for submit")
    sb.add_argument("--no-trivial-cert", action="store_true", help="as for submit")
    sb.add_argument("--dry-run", action="store_true", help="build and verify every candidate, write nothing")
    sb.add_argument(
        "--base-ref",
        default="origin/main",
        help="start every submission branch from this ref so the PRs are independent "
        "(default origin/main; pass '' to branch from the checked-out commit)",
    )
    sb.add_argument(
        "--open-pr", action="store_true", help="branch, commit, push, and open a PR for each filed candidate"
    )
    sb.add_argument("--summary-file", default="", metavar="PATH", help="also write the summary record to this path")
    sb.add_argument(
        "--json",
        action="store_true",
        help="print exactly one JSON record on stdout (per-candidate status, PR URLs, "
        "counts) and move every step's prose to stderr",
    )
    sb.set_defaults(func=cmd_submit_batch)

    pf = sub.add_parser(
        "preflight", help="run pre-submission checks (scope, codes format, ruff, family tag, board tests, prose)"
    )
    pf.add_argument("--body-file", default="", help="PR body file to also run the prose check against")
    pf.add_argument("--base-ref", default="", help="base ref to diff against (default: upstream/main or origin/main)")
    pf.add_argument(
        "--gate",
        action="store_true",
        help="also run CI's refutation battery (verify/gate_changed.py) on the changed entries, at a fresh seed; "
        "the accelerated pass takes minutes at n <= 300 and up to CI's 90-minute cap at n near 1,000",
    )
    pf.set_defaults(func=cmd_preflight)

    gt = sub.add_parser(
        "gate",
        help="run CI's refutation battery (verify/gate_changed.py) on entries before opening the PR (issue #7688)",
    )
    gt.add_argument("files", nargs="*", help="codes/<slug>.json files; default: the entries changed against --base-ref")
    gt.add_argument("--base-ref", default="", help="base to diff against (default origin/main)")
    gt.add_argument("--seed", type=int, default=None, help="refutation seed; default a fresh one, as in CI")
    gt.set_defaults(func=cmd_gate)

    r = sub.add_parser(
        "recent", help="what landed recently: codes, research notes, fieldnotes (read before you search)"
    )
    r.add_argument("--days", type=int, default=14)
    r.add_argument("--limit", type=int, default=10, help="rows per section (default 10); --full for all")
    r.add_argument("--full", action="store_true", help="print every row instead of the newest --limit")
    r.add_argument("--family", default="", help="only rows mentioning this family tag, e.g. bivariate-bicycle")
    r.add_argument(
        "--topic",
        default="",
        help="only rows mentioning this topic, matched against fieldnote topics and titles and against code names",
    )
    r.add_argument(
        "--json",
        action="store_true",
        help="print one JSON record on stdout (codes, fieldnotes, "
        "and campaign summaries in the window, with counts) "
        "instead of the listing",
    )
    r.set_defaults(func=cmd_recent)

    sc = sub.add_parser(
        "screened",
        help="was this family at these parameters already "
        "screened, at what depth, and how did it go "
        "(committed campaign summaries only)",
    )
    sc.add_argument("--family", default="", help="family tag, e.g. generalized-bicycle")
    sc.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="K=V",
        help="construction parameter to match, repeatable; "
        "matched as a subset, so --param ring=Z_341 finds "
        "every member screened over that ring",
    )
    sc.add_argument("--params", default="", help="the same as a JSON object")
    sc.add_argument(
        "--verdict",
        action="append",
        default=[],
        choices=["passed", "refuted", "duplicate", "dominated", "not_run"],
        help="only rows with this gate verdict, repeatable",
    )
    sc.add_argument("--limit", type=int, default=20, help="rows to print (default 20); --full for all")
    sc.add_argument("--full", action="store_true")
    sc.add_argument("--json", action="store_true", help="print one JSON record on stdout instead of the listing")
    sc.set_defaults(func=cmd_screened)

    ng = sub.add_parser(
        "negatives",
        help="what earlier campaigns closed and why, with the "
        "assumptions each negative depends on and the "
        "change that would make it worth retrying "
        "(committed campaign summaries only)",
    )
    ng.add_argument(
        "--family",
        default="",
        help="family tag; a negative recorded outside an experiment stands for every family its campaign ran",
    )
    ng.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="K=V",
        help="parameter the negative must carry, repeatable; matched as a subset of the negative's own params",
    )
    ng.add_argument(
        "--match", default="", help="text to find in what, detail, the assumptions, or revisit_if (case-insensitive)"
    )
    ng.add_argument("--limit", type=int, default=20, help="rows to print (default 20); --full for all")
    ng.add_argument("--full", action="store_true")
    ng.add_argument("--json", action="store_true", help="print one JSON record on stdout instead of the listing")
    ng.set_defaults(func=cmd_negatives)

    cv = sub.add_parser(
        "curve", help="best-so-far verified efficiency against trials spent, per family, for one campaign"
    )
    cv.add_argument("campaign", help="campaign id, the directory under research/campaigns/")
    cv.add_argument(
        "--bar",
        type=float,
        default=None,
        help="the reference kd^2/n the curve is compared against; "
        "defaults to the campaign's objective.target when it "
        "has one",
    )
    cv.add_argument(
        "--cell", default="", help="take the bar from the board's best in this cell, e.g. 'unrestricted/weight-6'"
    )
    cv.add_argument("--write", action="store_true", help="also write research/campaigns/<id>/curve.json")
    cv.add_argument("--json", action="store_true", help="print the curve as one JSON record on stdout")
    cv.set_defaults(func=cmd_curve)

    rp = sub.add_parser("reproduce", help="re-run one entry's evidence chain and write a reproduction receipt")
    rp.add_argument("slug", help="board entry, e.g. 25-1-5")
    rp.add_argument(
        "--verify", action="store_true", help="the trusted gate (always runs; the flag is for symmetry with the others)"
    )
    rp.add_argument(
        "--circuits",
        action="store_true",
        help="re-derive the detector error model from the committed .stim under the pinned version",
    )
    rp.add_argument(
        "--ler",
        action="store_true",
        help="recheck the ler arithmetic and re-measure on an independent seed (needs the research extra)",
    )
    rp.add_argument(
        "--certify",
        action="store_true",
        help="re-run the bounded exact certifier and compare it with certs/<slug>.json",
    )
    rp.add_argument(
        "--construction",
        action="store_true",
        help="re-derive the code from its committed recipe, when the manifest declares one",
    )
    rp.add_argument("--all", action="store_true", help="every applicable stage; expensive")
    rp.add_argument("--seed", type=int, default=None, help="seed for the trusted gate")
    rp.add_argument("--out", default="", help="write the reproduction receipt to this path")
    rp.set_defaults(func=cmd_reproduce)

    g = sub.add_parser(
        "targets", help="which track cells are open: occupancy and frontier per cell (read before you build)"
    )
    g.add_argument("--cell", default=None, help="focus one cell, e.g. 'weight-6/unrestricted'")
    g.add_argument("--n", type=int, default=None, help="what a code at this blocklength would need")
    g.add_argument("--top", type=int, default=6, help="frontier entries to list per cell (default 6)")
    g.add_argument(
        "--compact",
        action="store_true",
        help="one block of three or four lines per cell (size, nondominated count, best kd2/n, when the "
        "frontier and the record last moved, the best entry) and no entry lists: the newcomer's view, "
        "with --stale (issue #7690)",
    )
    g.add_argument(
        "--claim",
        default="",
        metavar="CELL",
        help="note that this run is aiming at CELL, e.g. "
        "'weight-6/unrestricted'. CELL is checked against the "
        "board's axis names and written weight-first; a name "
        "that is not a cell is refused with the valid ones. "
        "Advisory and expiring: it is a note to other "
        "sessions, not a reservation, and nothing enforces "
        "it. Two runs may hold one cell at once; the second "
        "write says whose it displaced",
    )
    g.add_argument(
        "--release",
        default="",
        metavar="CELL",
        help="drop this run's claim on CELL (expiry is the backstop; the same cell name is checked)",
    )
    g.add_argument(
        "--campaign",
        default="",
        help="campaign id to record alongside a claim, so a reader knows who is spending what on this cell",
    )
    g.add_argument("--note", default="", help="one line of context for a claim, e.g. what rung the run is at")
    g.add_argument(
        "--ttl",
        type=int,
        default=coordination.DEFAULT_CLAIM_MINUTES,
        metavar="MINUTES",
        help=f"how long a claim lives (default "
        f"{coordination.DEFAULT_CLAIM_MINUTES}). Raise it for "
        f"a long ladder; a claim outliving its run is a squat",
    )
    g.add_argument("--prune", action="store_true", help="delete expired claims and report how many went")
    g.add_argument(
        "--staleness",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="per cell, when its frontier and its best kd2/n last changed: "
        "the date, days since, board landings since, and the entry "
        "that moved it, from the first-parent history of codes/ "
        "(a few seconds; skipped in a shallow clone; issue #4238). "
        "--no-staleness leaves it out",
    )
    g.add_argument(
        "--stale", action="store_true", help="sort cells stalest first, by the record date and then the frontier date"
    )
    g.add_argument(
        "--verified",
        action="store_true",
        help="load the board through the verifier's structural pass, as the site does, instead of the "
        "metadata summary (research/kit/board_index.py, issue #9072). The pass takes minutes on a cold "
        "memo; the summary takes seconds and verifies nothing",
    )
    g.add_argument(
        "--json",
        action="store_true",
        help="print one JSON record on stdout instead of the "
        "listing; carries the live claims as data, and the "
        "staleness per cell when asked for",
    )
    g.set_defaults(func=cmd_targets)

    b = sub.add_parser(
        "brief",
        help="one snapshot before a search: a cell's frontier "
        "and best efficiency, what was screened there, what landed, the fieldnotes",
    )
    b.add_argument("--cell", required=True, help="e.g. 'weight-6/unrestricted'")
    b.add_argument("--family", default="", help="family tag to filter screening, recent codes, and notes")
    b.add_argument("--days", type=int, default=30, help="window for recent codes (default 30)")
    b.add_argument("--top", type=int, default=6, help="frontier entries per cell (default 6)")
    b.add_argument("--limit", type=int, default=8, help="rows per section (default 8)")
    b.add_argument("--json", action="store_true", help="print one JSON record instead")
    b.set_defaults(func=cmd_brief)

    ba = sub.add_parser(
        "build-accel",
        help="build verify/gf2_fast for this checkout's Python (reusing a source-hash cache across worktrees)",
    )
    ba.add_argument(
        "--rebuild",
        action="store_true",
        help="compile freshly even if a source-hash-matched cached build exists",
    )
    ba.add_argument(
        "--no-cache",
        action="store_true",
        help="neither read from nor write to the shared worktree cache",
    )
    ba.add_argument("--json", action="store_true", help="print one JSON record instead")
    ba.set_defaults(func=cmd_build_accel)

    p.epilog = _json_epilog(sub)
    return p


def main(argv=None):
    _default_board_memo()
    # Windows consoles default to a legacy code page, and the summaries print
    # "≤" (d <= 12, weight ≤ 6). Without this the run dies in the final print,
    # after the search and the verification have already succeeded.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and (stream.encoding or "").lower().replace("-", "") != "utf8":
            stream.reconfigure(encoding="utf-8", errors="replace")

    p = build_parser()
    args = p.parse_args(argv)
    if getattr(args, "json", False):
        return _run_json(args)
    tip = _json_tip(args)
    if tip:
        print(tip, file=sys.stderr, flush=True)
    return args.func(args)


# Discoverability of --json (issue #7382). A harness that does not know the
# flag parses the prose and fails or wastes tokens, and nothing in a failed
# parse points it at the contract. Two pointers, neither changing what a run
# prints on stdout: the top-level --help names the flag and the subcommands
# that take it, and a run that did not pass it while stdout is not a terminal
# (the one signal a harness gives) gets one line on stderr. Defaulting to
# JSON when stdout is not a terminal would change every scripted human run
# and CI step, so it is not done.
JSON_TIP_ENV = "QLDPC_NO_JSON_TIP"


def _json_subcommands(sub):
    """Return the names of the subcommands that take --json, in help order."""
    return [
        name
        for name, parser in sub.choices.items()
        if any("--json" in action.option_strings for action in parser._actions)
    ]


def _json_epilog(sub):
    return (
        "machine mode: pass --json for exactly one JSON record on stdout, with the\n"
        "prose on stderr; a usage error is a record too, with exit code 2. Taken by:\n"
        "  " + ", ".join(_json_subcommands(sub)) + "\n"
        "A harness should pass it. A run that does not, while stdout is not a\n"
        f"terminal, gets a one-line reminder on stderr ({JSON_TIP_ENV}=1 silences it)."
    )


def _json_tip(args, stdout=None):
    """Return the stderr reminder for a run that could have passed --json, or None.

    None when the subcommand has no --json, when it was passed, when stdout
    is a terminal (a person is reading the prose), or when QLDPC_NO_JSON_TIP
    is set (a caller that parses the prose on purpose).
    """
    if not hasattr(args, "json") or getattr(args, "json", False):
        return None
    if os.environ.get(JSON_TIP_ENV, "").strip() not in ("", "0"):
        return None
    stream = sys.stdout if stdout is None else stdout
    try:
        if stream.isatty():
            return None
    except (AttributeError, ValueError):
        pass
    return (
        f"qldpc {args.cmd}: stdout is not a terminal; add --json for exactly one JSON record on "
        f"stdout with the prose on stderr (see ./qldpc --help; {JSON_TIP_ENV}=1 silences this line)"
    )


def _run_json(args):
    """Run the command with a machine-readable contract (issue #2328).

    Everything the command prints goes to stderr; stdout receives exactly one
    JSON object, the command's result record, whether it succeeded or not. A
    usage error raised as SystemExit(<message>) becomes
    {"ok": false, "error": {"class": "usage", "message": ...}} with exit code
    2, so a caller never has to parse prose to learn what happened.
    """
    import contextlib

    res = _result(args)
    stdout = sys.stdout
    rc = 1
    try:
        with contextlib.redirect_stdout(sys.stderr):
            rc = args.func(args)
    except SystemExit as e:
        code = e.code
        if isinstance(code, str):
            res["error"] = {"class": "usage", "message": code}
            rc = 2
        else:
            rc = 0 if code is None else int(code)
            if rc:
                res.setdefault("error", {"class": "exit", "message": f"exit {rc}"})
    rc = 0 if rc is None else int(rc)
    res["ok"] = rc == 0
    res["exit_code"] = rc
    if rc and "error" in res and "class" not in res["error"]:
        res["error"]["class"] = res["error"].get("stage", "error")
    stdout.write(json.dumps(res, indent=1, default=str) + "\n")
    stdout.flush()
    return rc


if __name__ == "__main__":
    sys.exit(main())
