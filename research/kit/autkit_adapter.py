"""Adapter between challenge code JSON and AutKit (optional external helper).

AutKit (https://github.com/StergiosKou/autkit) computes code automorphisms,
logical gate families and code isomorphisms; the accompanying paper is
Koutsioumpas & Webster, arXiv:2612.29357.  It is a *research helper* only:
nothing here touches ``verify/``, and its outputs become gate claims or
symmetry hints only after this repository's validators accept them.

Pin: ``autkit==0.1.0`` (source commit ``bf2287144d2b61a825c8648bd722ed323347dad6``).
The package and its bundled tools are MIT / Apache-2.0 / educational-research
terms as listed in AutKit's LICENSE; install it outside the repository:

    uv run --with autkit==0.1.0 python research/gate_backfill.py ... --fold

Nothing imports ``autkit`` at module load.  Missing or mismatched versions
raise a compact error naming the install command.  The adapter validates every
returned qubit permutation against both check rowspaces before returning it, and
every candidate ``match`` gate claim is passed to ``verify/transversal_gates.py``
before it is reported as verified.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Iterable, Optional

AUTKIT_PIN = "0.1.0"
AUTKIT_COMMIT = "bf2287144d2b61a825c8648bd722ed323347dad6"
AUTKIT_SOURCE = "https://github.com/StergiosKou/autkit"
AUTKIT_PAPER = "arXiv:2612.29357"
AUTKIT_INSTALL = (
    "AutKit is not installed (this adapter is pinned to autkit==%s): "
    "run `uv run --with autkit==%s python ...` or `pip install autkit==%s`" % (AUTKIT_PIN, AUTKIT_PIN, AUTKIT_PIN)
)
AUTKIT_VERSION_ERROR = (
    "AutKit %s is installed, but this adapter is pinned to autkit==%s "
    "(commit %s); install the pinned release with `pip install autkit==%s`"
)

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
_VERIFY = os.path.join(_ROOT, "verify")


def _import_autkit():
    """Import the pinned AutKit package or raise a one-line error."""
    try:
        import autkit as _autkit
    except Exception as e:  # ImportError, or a native-load failure
        raise RuntimeError(f"{AUTKIT_INSTALL} ({type(e).__name__}: {e})") from e
    version = getattr(_autkit, "__version__", None)
    if version is None:
        try:
            from importlib.metadata import version as _version

            version = _version("autkit")
        except Exception:
            version = None
    if version != AUTKIT_PIN:
        raise RuntimeError(AUTKIT_VERSION_ERROR % (version, AUTKIT_PIN, AUTKIT_COMMIT[:12], AUTKIT_PIN))
    return _autkit


def autkit_version() -> Optional[str]:
    """Installed AutKit version when importable, else None (no error)."""
    try:
        from importlib.metadata import version as _version

        return _version("autkit")
    except Exception:
        return None


def _tool_record() -> dict[str, Any]:
    return {
        "tool": "autkit",
        "version": AUTKIT_PIN,
        "commit": AUTKIT_COMMIT,
        "source": AUTKIT_SOURCE,
        "paper": AUTKIT_PAPER,
    }


def _dense_rows(rows: Iterable[Iterable[int]], n: int) -> list[list[int]]:
    out = []
    for row in rows:
        vec = [0] * n
        for raw_q in row:
            q = int(raw_q)
            if q < 0 or q >= n:
                raise ValueError(f"qubit index {q} out of range for n={n}")
            if vec[q]:
                raise ValueError(f"repeated qubit {q} in a check row")
            vec[q] = 1
        out.append(vec)
    return out


def challenge_to_autkit(doc: dict) -> dict[str, list[list[int]]]:
    """Convert a challenge CSS code document into AutKit's ``{"hx","hz"}`` input."""
    if doc.get("code_type", "CSS") != "CSS":
        raise ValueError(f"AutKit gates and CSS symmetry hints need a CSS code; got code_type={doc.get('code_type')!r}")
    checks = doc.get("checks") or {}
    if "X" not in checks or "Z" not in checks:
        raise ValueError("challenge code is missing checks.X / checks.Z")
    n = int(doc["n"])
    return {"hx": _dense_rows(checks["X"], n), "hz": _dense_rows(checks["Z"], n)}


def _row_basis_bits(rows: Iterable[Iterable[int]]) -> dict[int, int]:
    basis: dict[int, int] = {}
    for row in rows:
        x = sum(1 << int(q) for q in row)
        while x:
            p = x.bit_length() - 1
            if p in basis:
                x ^= basis[p]
            else:
                basis[p] = x
                break
    return basis


def _in_span(basis: dict[int, int], x: int) -> bool:
    while x:
        p = x.bit_length() - 1
        if p not in basis:
            return False
        x ^= basis[p]
    return True


def _rowspace_bits(rows: Iterable[Iterable[int]]) -> dict[int, int]:
    return _row_basis_bits(rows)


def _verify_permutation(doc: dict, p: list[int]) -> bool:
    """Return True when ``p`` is a qubit permutation preserving both check rowspaces."""
    n = int(doc["n"])
    if sorted(p) != list(range(n)):
        return False
    checks = doc["checks"]
    for side in ("X", "Z"):
        rows = [list(row) for row in checks[side]]
        basis = _rowspace_bits(rows)
        for row in rows:
            image = sum(1 << p[int(q)] for q in row)
            if not _in_span(basis, image):
                return False
    return True


def _qubit_generators(doc: dict, result: dict) -> list[list[int]]:
    """Extract and validate qubit permutations from an AutKit automorphism result."""
    n = int(doc["n"])
    aut = result.get("automorphisms") or {}
    raw = list(aut.get("generators") or [])
    degree = (result.get("resolved") or {}).get("action_degree")
    out = []
    for idx, raw_gen in enumerate(raw):
        gen = [int(x) for x in raw_gen]
        if len(gen) == n:
            p = gen
        elif len(gen) == 2 * n:
            # search_encoding="qubit_permutation" acts on [X|Z] columns;
            # the second block is the first shifted by n.
            if gen[n:] != [q + n for q in gen[:n]]:
                raise ValueError(f"AutKit generator {idx} is not a pure qubit permutation on [X|Z]")
            p = gen[:n]
        elif len(gen) == 3 * n:
            # qpcm acts on [X|Z|X+Z]; a qubit permutation acts identically on
            # all three blocks (an X/Z swap would mix them).
            p = gen[:n]
            if gen[n : 2 * n] != [q + n for q in p] or gen[2 * n :] != [q + 2 * n for q in p]:
                raise ValueError(f"AutKit generator {idx} is not a pure qubit permutation on [X|Z|X+Z]")
        else:
            raise ValueError(f"AutKit generator {idx} has unexpected length {len(gen)} for n={n} and degree={degree}")
        if not _verify_permutation(doc, p):
            raise ValueError(f"AutKit returned generator {idx} not preserving checks.X and checks.Z; refusing the hint")
        out.append(p)
    return out


def census_generators(doc: dict, *, timeout_sec: Optional[float] = 60.0, **kwargs) -> dict[str, Any]:
    """Return a verified qubit-permutation generating set in census format.

    The generators are image lists ``p[q]`` as ``research/css_structural_census``
    expects.  Every returned generator is re-verified against ``checks.X`` and
    ``checks.Z``; a bad hint raises ``ValueError`` rather than being used.
    The returned record carries the tool pin and AutKit's certification status.
    """
    aut = _import_autkit()
    result = aut.find_code_automorphisms(
        challenge_to_autkit(doc),
        search_encoding="qubit_permutation",
        timeout_sec=timeout_sec,
        **kwargs,
    )
    aut_block = result.get("automorphisms") or {}
    gens = _qubit_generators(doc, result)
    rec = _tool_record()
    rec.update(
        {
            "status": result.get("status"),
            "order": aut_block.get("order"),
            "certified": bool(aut_block.get("certified")),
            "group_scope": aut_block.get("group_scope"),
            "action_degree": (result.get("resolved") or {}).get("action_degree"),
            "generators": gens,
            "generator_count": len(gens),
        }
    )
    return rec


def _fold_ops_to_match(ops: list) -> dict[str, Any]:
    """Convert one AutKit fold ``physical_ops`` list into a basis-free match layer.

    Pauli corrections (``x``/``y``/``z`` single-qubit ops at the start) are
    stripped and returned separately as ``correction``: this adapter does not yet
    write them into a claim's ``pauli_correction`` field.  Families
    outside the verifier's S/SHS match types (for example Y-basis sqrt_y/ycx
    folds) return an ``error`` key instead of a guessed claim.
    """
    names = [str(op[0]) for op in ops]
    name_set = set(names)
    if not name_set:
        return {"error": "empty physical_ops"}
    if "ycx" in name_set or "sqrt_y" in name_set:
        return {"error": "Y-basis fold layer (sqrt_y/ycx) is not a challenge match gate (S/SHS only)"}
    if "sqrt_x" in name_set or "xcx" in name_set:
        if "s" in name_set or "cz" in name_set:
            return {"error": "mixed S/CZ and SHS/CX# operations in one fold layer"}
        clifford = "SHS"
        support = sorted(int(op[1]) for op in ops if str(op[0]) == "sqrt_x")
        pairs = sorted([int(op[1]), int(op[2])] for op in ops if str(op[0]) == "xcx")
    elif "s" in name_set or "cz" in name_set:
        clifford = "S"
        support = sorted(int(op[1]) for op in ops if str(op[0]) == "s")
        pairs = sorted([int(op[1]), int(op[2])] for op in ops if str(op[0]) == "cz")
    else:
        return {"error": "fold layer has no S/SHS single-qubit gate or CZ/CX# entangler"}
    if not support and not pairs:
        return {"error": "fold layer is the identity after removing the Pauli correction"}
    if len(set(support)) != len(support):
        return {"error": "duplicate qubits in fold support"}
    flat = [q for pair in pairs for q in pair]
    if len(flat) != len(set(flat)):
        return {"error": "fold pairs are not a matching"}
    if any(len(pair) != 2 or pair[0] == pair[1] for pair in pairs):
        return {"error": "malformed fold pair"}
    pairs = [sorted(pair) for pair in pairs]
    return {
        "claim": {
            "gate": "match",
            "clifford": clifford,
            "support": support,
            "pairs": [list(pair) for pair in sorted(pairs)],
        },
        "correction": [list(op) for op in ops if str(op[0]) in ("x", "y", "z")],
    }


def _claim_key(claim: dict) -> tuple:
    return (
        claim.get("clifford"),
        tuple(sorted(int(q) for q in (claim.get("support") or []))),
        tuple(sorted(tuple(sorted(int(x) for x in pair)) for pair in (claim.get("pairs") or []))),
    )


def _has_imaginary_phase(doc: dict, claim: dict) -> bool:
    """Return True when a match layer has an odd phase residue on some check.

    Pauli corrections flip signs only, so an odd residue (i or -i) cannot be
    repaired by a Pauli sign correction and must be rejected, not filed under
    needs_correction.
    """
    side = "X" if claim.get("clifford") == "S" else "Z"
    support = set(int(q) for q in claim.get("support") or [])
    pairs = [set(int(x) for x in pair) for pair in claim.get("pairs") or []]
    for row in doc["checks"][side]:
        s = set(int(q) for q in row)
        k = len(s & support) + 2 * sum(1 for pair in pairs if pair <= s)
        if k % 2:
            return True
    return False


def verify_match_claims(doc: dict, claims: list[dict]) -> list[list[str]]:
    """Run the trusted transversal-gate verifier on basis-free match claims.

    Returns a list parallel to ``claims``; each entry is the list of failing
    check details (empty when the trusted verifier accepts the claim).
    """
    if not claims:
        return []
    if _VERIFY not in sys.path:
        sys.path.insert(0, _VERIFY)
    import transversal_gates  # noqa: PLC0415

    n = int(doc["n"])
    trial = {
        "n": n,
        "k": int(doc["k"]),
        "transversal_gates": {"gates": claims},
    }
    hx = _dense_rows(doc["checks"]["X"], n)
    hz = _dense_rows(doc["checks"]["Z"], n)
    checks, computed = transversal_gates.verify_gates(trial, hx, hz)
    if computed is None:
        # Batch-level structural failure (e.g. malformed block), attribute it
        # to every claim so nothing is assumed verified.
        messages = [detail for _, ok, detail in checks if not ok] or ["verifier rejected the gate block"]
        return [messages for _ in claims]
    out = [[] for _ in claims]
    for label, ok, detail in checks:
        if ok or not str(label).startswith("gate_"):
            continue
        parts = str(label).split("_")
        try:
            idx = int(parts[1])
        except (IndexError, ValueError):
            continue
        if 0 <= idx < len(out):
            out[idx].append(detail)
    # `computed[idx]["verified"]` is the authoritative per-gate verdict; a
    # failed check whose label was not parsed still marks the gate unverified.
    for idx, comp in enumerate(computed):
        if idx < len(out) and not comp.get("verified") and not out[idx]:
            out[idx].append("trusted verifier rejected the claim")
    return out


def convert_fold_result(doc: dict, result: dict, *, existing: Optional[Iterable[dict]] = None) -> dict[str, Any]:
    """Translate an AutKit ``find_code_gates`` result's fold family to match claims.

    Only claims accepted by ``verify/transversal_gates.py`` land in ``claims``;
    folds that fail only the sign condition go to ``needs_correction`` with the
    Pauli correction AutKit supplied, and anything unsupported or malformed is
    reported in ``rejected``/``unsupported``.  Existing claims are preserved and
    not duplicated.
    """
    fold = (result.get("gates") or {}).get("fold") or {}
    raw_gates = list(fold.get("gates") or [])
    existing_keys = set()
    for claim in existing or []:
        if isinstance(claim, dict) and claim.get("gate") == "match":
            existing_keys.add(_claim_key(claim))

    candidates: list[dict] = []
    candidate_meta: list[dict] = []
    unsupported: list[dict] = []
    rejected: list[dict] = []
    for idx, gate in enumerate(raw_gates):
        ops = list(gate.get("physical_ops") or [])
        conv = _fold_ops_to_match(ops)
        if "error" in conv:
            rejected.append({"id": gate.get("id", f"fold:{idx}"), "reason": conv["error"]})
            continue
        claim = conv["claim"]
        key = _claim_key(claim)
        if key in existing_keys:
            unsupported.append({"id": gate.get("id", f"fold:{idx}"), "reason": "already claimed"})
            continue
        claim = dict(claim)
        claim["name"] = f"fold-transversal {claim['clifford']} gate (AutKit fold:{idx})"
        candidates.append(claim)
        candidate_meta.append(
            {
                "id": gate.get("id", f"fold:{idx}"),
                "correction": conv["correction"],
                "logical_ops_summary": gate.get("logical_ops_summary"),
            }
        )

    failures: list[list[str]] = []
    if candidates:
        failures = verify_match_claims(doc, candidates)

    claims: list[dict] = []
    needs_correction: list[dict] = []
    for claim, meta, errs in zip(candidates, candidate_meta, failures):
        if not errs:
            claims.append(claim)
            continue
        detail = "; ".join(errs)
        phase_only = (
            len(errs) == 1
            and "phase" in detail.lower()
            and "outside the stabilizer" not in detail.lower()
            and "trivial" not in detail.lower()
            and "automor" not in detail.lower()
        )
        if phase_only and meta["correction"] and not _has_imaginary_phase(doc, claim):
            needs_correction.append(
                {"claim": claim, "id": meta["id"], "correction": meta["correction"], "detail": detail}
            )
        else:
            rejected.append({"id": meta["id"], "reason": detail[:500]})
    rec = _tool_record()
    rec.update(
        {
            "status": result.get("status"),
            "claims": claims,
            "needs_correction": needs_correction,
            "rejected": rejected,
            "unsupported": unsupported,
            "raw_fold_count": len(raw_gates),
        }
    )
    return rec


def fold_gate_claims(
    doc: dict,
    *,
    timeout_sec: Optional[float] = 60.0,
    existing: Optional[Iterable[dict]] = None,
    **kwargs,
) -> dict[str, Any]:
    """Run AutKit's fold-gate search and return verified basis-free match claims."""
    aut = _import_autkit()
    result = aut.find_code_gates(
        challenge_to_autkit(doc),
        families=["fold"],
        timeout_sec=timeout_sec,
        **kwargs,
    )
    return convert_fold_result(doc, result, existing=existing)
