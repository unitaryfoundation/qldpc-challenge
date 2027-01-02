"""Apply moves through the code calculus itself (``unitaryfoundation/code-calculus``), pinned to one commit.

The campaign proposes children; the calculus decides what a move does. ``attach`` imports ``machine`` from a
code-calculus checkout and refuses to run unless that checkout is at the pinned commit, so a ledger row
``(parent, move, args)`` always means the same child. Moving the pin is a deliberate act: change
``Config.calculus_commit``, then run ``research/test_cc_onestep_ledger.py`` (it rebuilds children through the
calculus and compares them with the local rebuild) before trusting old ledgers.
"""

import os
import subprocess
import sys

from .gf2 import support

PINNED_TAG = "v0.3.3"
PINNED_COMMIT = "87b806730c2ab1b1fa535b78da9f2c58e54361b9"
ENV_PATH = "CODE_CALCULUS"


class CalculusError(RuntimeError):
    """The calculus is missing, at the wrong commit, or disagrees with the campaign about a parent."""


class NotDerivable(CalculusError):
    """The calculus refuses the move on this parent (its own side conditions: coverage, k-preservation, ...)."""


_machine = []  # [apply_operation, CodeState, refusals] once attached
_info = {}
_states = {}


def default_path(root):
    """Return the checkout to use: ``$CODE_CALCULUS`` or a sibling ``code-calculus`` of the challenge checkout."""
    return os.environ.get(ENV_PATH) or os.path.join(os.path.dirname(os.path.abspath(root)), "code-calculus")


def attach(path, commit=PINNED_COMMIT):
    """Import the calculus from ``path`` after checking it is at ``commit``; return what was attached."""
    path = os.path.abspath(path)
    if not os.path.isdir(os.path.join(path, "machine")):
        raise CalculusError(f"no code-calculus checkout at {path} (set {ENV_PATH} or config 'calculus')")
    head = subprocess.run(
        ["git", "-C", path, "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    if head != commit:
        raise CalculusError(
            f"code-calculus at {path} is {head or 'not a git checkout'}, the campaign is pinned to {commit} "
            f"({PINNED_TAG}); check out the pin, or change calculus_commit and re-run the conformance test"
        )
    if path not in sys.path:
        sys.path.insert(0, path)
    from machine import sequence, state

    _machine[:] = [sequence.apply_operation, state.CodeState, (state.NoDerivation, state.Malformed)]
    _info.clear()
    _info.update({"path": path, "commit": head, "tag": PINNED_TAG if commit == PINNED_COMMIT else None})
    _states.clear()
    return dict(_info)


def info():
    """Return what is attached (empty before ``attach``)."""
    return dict(_info)


def state_of(parent):
    """Return the calculus ``CodeState`` of a parent plus a map from row support to row id, per sector."""
    if not _machine:
        raise CalculusError("the calculus is not attached; call calculus.attach(path, commit) first")
    key = (parent.slug, parent.sha)
    if key in _states:
        return _states[key]
    doc = {
        "n": parent.n,
        "k": parent.k,
        "code_type": "CSS",
        "checks": {s: [list(support(g)) for g in rows] for s, rows in parent.rows().items()},
    }
    st = _machine[1].from_challenge(doc)
    ids = {s: {tuple(r.support): r.id for r in st.rows if r.sector == s} for s in ("X", "Z")}
    if len(_states) >= 64:
        _states.clear()
    _states[key] = (st, ids)
    return st, ids


def rebuild(parent, move, args):
    """Return the child's (X rows, Z rows, n) by applying the move through the calculus, rows as bit-vectors."""
    t, q = args["sector"], args["q"]
    st, ids = state_of(parent)
    chain = [g for g in parent.rows()[t] if g >> q & 1]
    try:
        row_ids = [ids[t][tuple(support(g))] for g in chain]
    except KeyError as exc:
        raise CalculusError(
            f"{parent.slug}: a row at qubit {q} is dependent on others, the calculus dropped it"
        ) from exc
    if move == "peel":
        if len(row_ids) != 1:
            raise CalculusError(f"{parent.slug}: qubit {q} is in {len(row_ids)} {t}-rows, not one")
        op = {"op": "E-PEEL", "qubit": q, "sector": t, "row_id": row_ids[0]}
    else:
        op = {"op": "E-GRAFT", "qubit": q, "sector": t, "ordered_row_ids": [row_ids[i] for i in args["order"]]}
    try:
        new = _machine[0](st, op)
    except _machine[2] as exc:
        raise NotDerivable(f"{parent.slug}: {op['op']} at {t}{q}: {exc}") from exc
    out = {"X": [], "Z": []}
    for r in new.rows:
        v = 0
        for x in r.support:
            if x == q:
                raise CalculusError(f"{parent.slug}: qubit {q} survived {move}")
            v |= 1 << (x - (x > q))
        out[r.sector].append(v)
    return out["X"], out["Z"], len(new.Q)
