"""Building the submission document: reused and found witnesses, provenance, search budget, circuit tier."""

import datetime
import json
import os
import re
import tempfile

import family_rules
import gf2
import heuristic_distance as hd
import numpy as np
import side_depth
from check_authorship import HANDLE
from qldpc_verify import is_css_up_to_local_clifford

from . import common

# reusing a draft's distance witnesses (--reuse-witnesses)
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
    what research/kit/promote.py refuses to do. ``--quick`` is the explicit
    fast path: it says the claim is not deep-gated, so the floor does not
    apply to it.
    """
    if getattr(args, "quick", False):
        return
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
    depth, or a thinner one, is refused with the fix named, and so is one
    whose heavier side holds a depth that only a two-sided pass may stand
    behind (``research/kit/side_depth.py``, issue #18059). The verifier's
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
    unbacked = side_depth.problem(draft.get("distance"))
    if unbacked:
        raise SystemExit(f"--no-deep: {unbacked}")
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


def _structural_refuters(doc, seed, *, fail_closed=True):
    """Run the gate's stages before the RIS battery (0, 1, 1b and 1c) at CI's budget for a new claim.

    Returns ``[(tool, d, witness, trials)]``, in the gate's order. The last
    stage, the Sisyphus search (1c), is not structural: it is a second
    searcher, bounded in time, and ``_sisyphus_words`` describes its rows.
    It is also the one stage whose failure stops the submission: CI fails
    closed on it, and a claim filed without it is often refuted there. The
    others are reported and skipped. With ``fail_closed=False`` an iteration
    caller can report an unavailable Sisyphus and continue; filing paths use
    the default. A plain ``--dry-run`` skips these stages altogether unless
    ``--deep-gate`` asks for the gated preview.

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
    except Exception as e:  # noqa: BLE001 - whatever stopped it, the claim was not searched as CI will search it
        if not fail_closed:
            print(
                f"  Sisyphus search unavailable, so the claim d = {claim} was not deep-gated as CI checks it: "
                f"{type(e).__name__}: {e}",
                flush=True,
            )
            return out
        raise SystemExit(
            f"the Sisyphus search could not run, so the claim d = {claim} is not checked the way CI checks it, "
            "and nothing was written. If sisyphus-qec is not installed, run `uv sync --extra research` "
            "(or start the command with `uv run --extra research`), then submit again.\n"
            f"  {type(e).__name__}: {e}"
        ) from e
    return out


def _sisyphus_words(doc, seed, claim):
    """Run the gate's Sisyphus stage (1c) below ``claim``, again on each lighter word, until it finds none.

    Returns ``[("sisyphus", d, witness, steps)]``, one row per run of the
    stage: every run that found a logical below the claim it was given, and
    then the run that found nothing (its witness is None). A CSS code is
    searched per side; a stabilizer code is searched once over its 2n Pauli
    columns. The list is empty when the stage does not apply (a code under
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


def _structural_enabled(args):
    """Whether this run executes the gate's pre-RIS stages.

    They are on for every real filing path (writing ``codes/`` or opening a
    PR), including ``--reuse-witnesses`` and stabilizer codes. ``--no-deep``
    carries the draft's ladder as-is, ``--no-structural`` and ``--quick`` are
    the explicit fast path, and ``--dry-run`` is the iteration opt-out unless
    ``--deep-gate`` asks for the gated preview (``submit-batch --jobs`` does).
    """
    if getattr(args, "no_deep", False) or getattr(args, "no_structural", False) or getattr(args, "quick", False):
        return False
    if getattr(args, "dry_run", False) and not getattr(args, "deep_gate", False):
        return False
    return True


def _structural_fail_closed(args):
    """Whether an unavailable Sisyphus stops this run.

    Filing fails closed, and so does a gated dry-run preview (``--deep-gate``,
    which submit-batch --jobs uses before it writes). A plain dry-run is an
    iteration fast path and does not run the stages at all.
    """
    return bool(
        getattr(args, "open_pr", False)
        or not getattr(args, "dry_run", False)
        or getattr(args, "deep_gate", False)
    )


def _structural_tighten(args, HX, HZ, k, dX, witX, dZ, witZ, wp_x, wp_z):
    """Let the gate's stages before the RIS battery lower the claim, as the accelerator pass does.

    Returns the six values: the two distances, witnesses, and provenances.
    """
    n = int(HX.shape[1])
    doc = {
        "n": n,
        "k": int(k),
        "code_type": "CSS",
        "checks": {"X": common._supports(HX), "Z": common._supports(HZ)},
        "distance": {"d": int(min(dX, dZ)), "X": {"value": int(dX)}, "Z": {"value": int(dZ)}},
    }
    seed = int(getattr(args, "seed", 0) or 0)
    if _structural_fail_closed(args):
        ran = _structural_refuters(doc, seed)
    else:
        ran = _structural_refuters(doc, seed, fail_closed=False)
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


def _pauli_vector_from_witness(witness, n):
    """Return the 2n Pauli vector of a stabilizer witness dict, or None for another shape."""
    if not isinstance(witness, dict) or ("X" not in witness and "Z" not in witness):
        return None
    try:
        xs = [int(q) for q in (witness.get("X") or [])]
        zs = [int(q) for q in (witness.get("Z") or [])]
    except (TypeError, ValueError):
        return None
    if not xs and not zs:
        return None
    if any(q < 0 or q >= n for q in xs + zs):
        return None
    v = np.zeros(2 * n, dtype=np.int8)
    if xs:
        v[xs] = 1
    if zs:
        v[[n + q for q in zs]] = 1
    return v


def _structural_tighten_pauli(args, A, B, k, dP, witP, wp_p):
    """Let the gate's pre-RIS stages lower a stabilizer code's Pauli-weight bound.

    The stages are the gate's own: on a stabilizer code the orbit fold also
    searches the pure-Pauli sectors and the Sisyphus stage runs ``--code-side
    P`` over the 2n columns, both returning the ``{"X", "Z"}`` witness the
    verifier reads. A proposal counts only after ``valid_pauli_logical``
    confirms it on the rebuilt matrices, and it must be lighter than the
    current claim. Returns the updated ``(dP, witP, wp_p)``.
    """
    n = int(A.shape[1])
    gens = [{"X": common._supports(A[i : i + 1])[0], "Z": common._supports(B[i : i + 1])[0]} for i in range(A.shape[0])]
    doc = {
        "n": n,
        "k": int(k),
        "code_type": "stabilizer",
        "checks": {"S": gens},
        "distance": {"d": int(dP), "P": {"value": int(dP)}},
    }
    seed = int(getattr(args, "seed", 0) or 0)
    if _structural_fail_closed(args):
        ran = _structural_refuters(doc, seed)
    else:
        ran = _structural_refuters(doc, seed, fail_closed=False)
    counts = {}
    for tool, d_found, witness, trials in ran:
        counts[tool] = counts.get(tool, 0) + int(trials)
        v = _pauli_vector_from_witness(witness, n)
        if v is None:
            continue
        w = int(hd.pauli_weight_rows(v[None, :], n)[0])
        if w < dP and hd.valid_pauli_logical(v, A, B):
            dP, witP = w, v
            wp_p = _structural_witness_provenance(args, tool, trials)
            print(f"    {tool} tightened d_P to {w}", flush=True)
    notes = [f"{tool} x {total:,}" + (" steps" if tool == "sisyphus" else "") for tool, total in counts.items()]
    head = "gate stages before the RIS battery: "
    args._structural_note = head + (", ".join(notes) if notes else "none applies")
    print(f"  {args._structural_note}", flush=True)
    return dP, witP, wp_p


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
    parts = ["witnesses reused from the draft" if reused else f"RIS {trials:,} trials per side"]
    if fast > 0 and hd._fast is not None:
        parts.append(f"accelerator {fast:,} trials per side at pair depth 8")
    else:
        parts.append("no accelerator pass (--fast-trials 0)")
    if getattr(args, "_structural_note", ""):
        parts.append(args._structural_note)
    elif getattr(args, "quick", False):
        parts.append("explicit fast path (--quick): claim not deep-gated")
    elif getattr(args, "no_structural", False):
        parts.append("gate pre-RIS stages skipped (--no-structural; claim not deep-gated)")
    elif getattr(args, "dry_run", False) and not getattr(args, "deep_gate", False):
        parts.append("gate pre-RIS stages skipped (--dry-run; claim not deep-gated)")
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
    declared = derived_from_from_args(args, draft)
    if declared:
        prov["derived_from"] = declared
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


def derived_from_from_args(args, draft=None):
    """Return ``provenance.derived_from`` (issue #19522): ``--derived-from``, else a reused draft's own, else None.

    ``--derived-from codes/<parent>.json:<operation>`` names the board entry the
    code was built from; a bare ``<parent slug>`` is read as its path. The
    draft's declaration is kept in the reuse modes, where its construction is
    kept as well, and whenever the construction the entry gets names the same
    parent. ``verify/check_derived.py`` judges the value.
    """
    given = (getattr(args, "derived_from", "") or "").strip()
    if given:
        entry, sep, operation = given.rpartition(":")
        if not sep or not entry or not operation:
            raise SystemExit(
                f"--derived-from {given!r}: expected codes/<parent>.json:<operation>, e.g. codes/204-22-17.json:halve"
            )
        if not entry.startswith("codes/"):
            entry = f"codes/{entry}"
        if not entry.endswith(".json"):
            entry = f"{entry}.json"
        return {"entry": entry, "operation": operation}
    reuse = getattr(args, "reuse_witnesses", False) or getattr(args, "no_deep", False)
    declared = ((draft or {}).get("provenance") or {}).get("derived_from") if isinstance(draft, dict) else None
    if not isinstance(declared, dict):
        return None
    if reuse or str(declared.get("entry")) in _effective_construction(args, draft):
        return dict(declared)
    return None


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
    witness, not a claim the verifier checks. A depth the draft's heavier
    side may never have survived (``side_depth.unsettled``) is not carried:
    the block goes back to the depth its witness was found at, and this run's
    own pass raises it.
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
    wp = dict(wp)
    if side in (side_depth.unsettled(draft.get("distance")) or ())[:1]:
        print(f"  the draft's {side} survived_samples may come from a two-sided pass; not carried over", flush=True)
        wp["survived_samples"] = samples
    return wp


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
    original witness's. Call it only for a side the pass is known to have
    left unbeaten: the schema reserves the field for a null result.
    """
    if isinstance(wp, dict) and samples:
        current = wp.get("survived_samples")
        current = int(current) if isinstance(current, int) and not isinstance(current, bool) else 0
        wp["survived_samples"] = max(current, int(samples))
    return wp


def _accelerator_tighten(args, HX, HZ, dX, witX, dZ, witZ, wp_x, wp_z):
    """Let the accelerator lower each side of a CSS claim, and record the depth each side survived.

    ``distance_rand_witness`` searches both sides but returns one word, the
    lightest over the two. That settles a side recorded at or below the
    word's weight: it survived the pass. It says nothing about a side
    recorded above it, where a lighter word may have been seen and not
    reported, so that side is searched on its own at the same budget
    (``dem_rand_witness``: the lightest v with H v = 0 and L v != 0, which is
    one side of a CSS code when H is the opposite checks and L the opposite
    logicals). Without this the heavier side kept the short RIS seed's value
    under a ``survived_samples`` it had not earned (issue #15667).

    Returns the six values: the two distances, witnesses, and provenances.
    """
    trials, seed = int(args.fast_trials), args.seed
    state = {"X": (dX, witX, wp_x), "Z": (dZ, witZ, wp_z)}
    # per side: the checks its logicals commute with, and its own stabilizers
    checks = {"X": (HZ, HX), "Z": (HX, HZ)}

    def offer(side, support, tool):
        """Keep the word if it is a lighter logical of this side; return its weight."""
        v = np.zeros(HX.shape[1], dtype=np.int8)
        v[list(support)] = 1
        w = int(v.sum())
        if w < state[side][0] and hd._valid_logical(v, *checks[side]):
            state[side] = (w, v, _search_witness_provenance(args, tool, trials))
            print(f"    accelerator tightened d_{side} to {w}", flush=True)
        return w

    wf, found_side, sup = hd._fast.distance_rand_witness(HX, HZ, trials, seed, 8, 8)
    lightest = offer(found_side, sup, "gf2_fast") if wf is not None and found_side in checks else None
    one_sided = getattr(hd._fast, "dem_rand_witness", None)
    for side, (H_ker, H_row) in checks.items():
        seen = lightest
        if seen is not None and state[side][0] > seen:
            if one_sided is None:
                print(f"    d_{side} was not searched on its own; its recorded depth is unchanged", flush=True)
                continue
            _, sup = one_sided(H_ker, gf2.logical_basis(H_row, H_ker), trials, seed, 8, 8)
            seen = offer(side, sup, "gf2_fast.dem_rand_witness") if sup else None
        value, wit, wp = state[side]
        if seen is None or value <= seen:
            state[side] = (value, wit, _bump_survived(wp, trials))
    return (*state["X"][:2], *state["Z"][:2], state["X"][2], state["Z"][2])


PAULI_TOOL = "gf2_fast.fold_rand_witness (Pauli weight)"


def _pauli_search(A, B, trials, seed):
    """Return (weight, 2n-vector) of the lightest logical the accelerator sees, by Pauli weight.

    ``distance_rand_witness`` on the doubled matrices keeps the word lightest
    over the 2n bits of (x | z), where each Y counts twice, so a logical
    lighter in Pauli weight could be seen and not reported (issue #18059).
    ``fold_rand_witness`` scores a column pair (x_q, z_q) once. Called with
    every qubit as its own orbit it is the same random search of the
    normalizer, ranked by Pauli weight.

    The random information sets still pick bits, which favours operators that
    are sparse as bits. So the whole budget runs in each of three frames that
    relabel the letters on every qubit: (x | z), (x | x + z) and (x + z | z).
    Pauli weight is the same in all of them, and each letter is a single bit
    in two. In a frame with coordinates (p | q), two Paulis commute iff
    p.q' + q.p' = 0, whichever frame it is. A normalizer of dimension 14 or
    less is enumerated instead of sampled.

    (None, None) means that no frame found a logical. The word is a proposal:
    the caller validates it.
    """
    n = A.shape[1]
    S, SL = hd.doubled_matrices(A, B)
    L = gf2.logical_basis(SL, S)
    best, wit = None, None

    def split(M):
        x, z = M[:, :n].astype(np.int8), M[:, n:].astype(np.int8)
        return (x, z), (x, x ^ z), (x ^ z, z)

    for frame, ((sp, sq), (lp, lq)) in enumerate(zip(split(S), split(L), strict=True)):
        w, sup = hd._fast.fold_rand_witness(
            np.hstack([sq, sp]), np.hstack([lq, lp]), [1] * n, n, int(trials), int(seed), 8, threads=8
        )
        if w is None or (best is not None and w >= best):
            continue
        v = np.zeros(2 * n, dtype=np.int8)
        v[list(sup)] = 1
        p, q = v[:n], v[n:]
        best, wit = int(w), np.concatenate([(p, q), (p, p ^ q), (p ^ q, q)][frame])
    return best, wit


def _accelerator_tighten_pauli(args, A, B, dP, witP, wp):
    """Let the accelerator lower a stabilizer code's claim; return ``(dP, witP, wp)``.

    The claim earns the pass's depth only when nothing lighter by Pauli weight
    was left standing: a proposal below the claim that fails validation is not
    a null result.
    """
    if not hasattr(hd._fast, "fold_rand_witness"):
        print("    this accelerator cannot search by Pauli weight; the recorded depth is unchanged", flush=True)
        return dP, witP, wp
    w, v = _pauli_search(A, B, args.fast_trials, args.seed)
    if w is not None and w < dP:
        if int(hd.pauli_weight_rows(v[None, :], A.shape[1])[0]) != w or not hd.valid_pauli_logical(v, A, B):
            return dP, witP, wp
        print(f"    accelerator tightened d to {w}", flush=True)
        return w, v, _search_witness_provenance(args, PAULI_TOOL, args.fast_trials)
    return dP, witP, _bump_survived(wp, args.fast_trials)


# building the submission
def build_stabilizer_submission(A, B, args):
    """Build the submission of a general stabilizer code S = (A | B).

    Isotropy in place of CSS commutation, k = n - rank S, check weight
    |A_i union B_i|, and one Pauli-weight distance witness (RIS, then the
    accelerator, both by Pauli weight). Writes code_type "stabilizer" at
    schema 0.4. A code whose every row is pure X or pure Z, or becomes so
    under single-qubit Cliffords, is refused here with the same instruction
    the verifier gives: type it CSS.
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
            wp_reused = _search_witness_provenance(args, "verify/heuristic_distance.ris_min_pauli_logical", args.trials)
        if dP is None:
            raise SystemExit("RIS found no logical operator; cannot certify a distance")
    # The gate's pre-RIS stages run before the accelerator, on reused
    # witnesses too: Sisyphus and the orbit fold are cheap next to a
    # million-trial accelerator pass and are what CI checks a stabilizer
    # claim with. --no-deep carries the draft's ladder as-is, and
    # --no-structural/--quick are the explicit fast path.
    if _structural_enabled(args):
        dP, witP, wp_reused = _structural_tighten_pauli(args, A, B, k, dP, witP, wp_reused)
    # The accelerator, by Pauli weight; runs on reused witnesses too.
    # A reused witness that the accelerator lightens is a different witness,
    # so the draft's witness_provenance no longer describes it.
    if getattr(args, "no_deep", False):
        print("  --no-deep: no search run by submit; the claim rests on the draft's ladder", flush=True)
    elif hd._fast is not None and args.fast_trials > 0:
        print(f"  accelerator pass by Pauli weight ({args.fast_trials} trials in each of 3 frames)...", flush=True)
        dP, witP, wp_reused = _accelerator_tighten_pauli(args, A, B, dP, witP, wp_reused)
    print(f"  distance (witnessed upper bound, Pauli weight) d<={dP}", flush=True)

    pside = {"value": int(dP), "confidence": "upper_bound", "witness": hd.pauli_witness(witP, n)}
    if wp_reused:
        pside["witness_provenance"] = wp_reused
    dist = {"d": int(dP), "P": pside}
    prov = _provenance(args, draft)
    gens = [{"X": common._supports(A[i : i + 1])[0], "Z": common._supports(B[i : i + 1])[0]} for i in range(A.shape[0])]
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
            wp_x = _search_witness_provenance(args, "verify/heuristic_distance.ris_min_logical", args.trials)
        if wp_z is None and not adopted_z:
            wp_z = _search_witness_provenance(args, "verify/heuristic_distance.ris_min_logical", args.trials)
        if dX is None or dZ is None:
            raise SystemExit("RIS found no logical operator on one side; cannot certify a distance")
    # The gate's pre-RIS stages run before the accelerator, on reused
    # witnesses too (--reuse-witnesses means keep the draft's witnesses, not
    # skip CI's own stages). --no-deep carries the draft's ladder as-is, and
    # --no-structural/--quick are the explicit fast path.
    if _structural_enabled(args):
        dX, witX, dZ, witZ, wp_x, wp_z = _structural_tighten(args, HX, HZ, k, dX, witX, dZ, witZ, wp_x, wp_z)
    # Let the C++ accelerator tighten the claim (runs on reused witnesses too).
    # A reused witness that the accelerator lightens is a different witness,
    # so the draft's witness_provenance no longer describes it.
    if getattr(args, "no_deep", False):
        print("  --no-deep: no search run by submit; the claim rests on the draft's ladder", flush=True)
    elif hd._fast is not None and args.fast_trials > 0:
        print(f"  accelerator pass ({args.fast_trials} trials)...", flush=True)
        dX, witX, dZ, witZ, wp_x, wp_z = _accelerator_tighten(args, HX, HZ, dX, witX, dZ, witZ, wp_x, wp_z)
    d = min(dX, dZ)
    print(f"  distance (witnessed upper bound) d<={d}  (d_X<={dX}, d_Z<={dZ})", flush=True)

    xside = {"value": int(dX), "confidence": "upper_bound", "witness": sorted(int(q) for q in np.where(witX)[0])}
    zside = {"value": int(dZ), "confidence": "upper_bound", "witness": sorted(int(q) for q in np.where(witZ)[0])}
    if wp_x:
        xside["witness_provenance"] = wp_x
    if wp_z:
        zside["witness_provenance"] = wp_z
    dist = {"d": int(d), "X": xside, "Z": zside}
    # No unbacked depth came in with the draft (_reuse_witness_provenance drops
    # it), so a heavier side that holds this run's depth earned it from the
    # one-sided search in _accelerator_tighten. Say so, or a later --no-deep
    # could not tell the two apart.
    pair = side_depth.unsettled(dist)
    if pair and not getattr(args, "no_deep", False) and getattr(hd._fast, "dem_rand_witness", None):
        wp = dist[pair[0]]["witness_provenance"]
        if 0 < args.fast_trials <= wp["survived_samples"]:
            side_depth.mark_settled(wp, side_depth.ONE_SIDED_TOOL)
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
        "checks": {"X": common._supports(HX), "Z": common._supports(HZ)},
        "distance": dist,
        "provenance": prov,
    }
    # Layer-2 family tag (optional). Track membership is computed by the verifier
    # from H and the layout, so the CLI no longer writes a self-declared tracks
    # field; provide a layout below and the locality class is derived.
    _apply_family(doc, args)
    _attach_layout(doc, args, n)
    return doc


# the search budget (provenance.search_budget, schema 0.3)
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


# the circuit tier (RFC 0001, issue #505; default since issue #1848)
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
