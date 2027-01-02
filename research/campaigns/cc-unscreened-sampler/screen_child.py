"""Screen a calculus child: does it possibly advance the board?.

The bug this replaces
=====================

The first version called::

    surrogate.distance_rand_witness(HX, HZ, trials=2000, seed=0)

with **no threshold** and read the returned weight as a distance. In the trusted
stack this primitive is a *pruning* search: ``verify/gate_changed.py`` and
``research/kit/calculus_bridge.py`` both call it with ``stop_below=...``, and
only a hit **below** that threshold carries information. Without a threshold the
returned weight is just the lightest codeword the random search happened to
reach, which saturates at the code's own row weight. A child with row weight 12
"found" 12, the old code computed ``margin = 12 - 3 = 9``, and every such child
was written down as a survivor. Measured over one night: 8,472 survivors, every
single high-margin row with ``found == w`` exactly. None was a distance.

What this does instead
======================

It mirrors the gate's own loop (``verify/gate_changed.py``, the RIS-fast path):
call ``gf2_fast.distance_rand_witness`` with ``stop_below`` set to the smallest
distance that would beat the board at this child's ``(n, k, w)`` -- so a hit
means "there is a logical below the board bar", i.e. the child provably cannot
advance the board and is pruned. Village-validating every hit against the raw
matrices (``surrogate.validate_logical``) so a bogus proposal can never prune a
good child.

Two thresholds are combined into the bar:

* ``d_min`` -- from ``calculus_bridge.board_d_min(n, k, w, board_entries)``: the
  smallest ``d`` that strictly beats every board entry dominating the child.
* the child's own ``w`` -- a logical at exactly the row weight is not
  information, so the bar is ``max(d_min, w + 1)``.

A **survivor** means "no validated logical below the bar in N trials", which is
a hypothesis to re-measure at real depth, never a distance claim. The verdict
therefore never reports a distance, only the bar and whether it was crossed.
"""

import os
import sys

# The gate's slice schedule, mirrored *by import* rather than copied: the
# trusted generator is `verify/gate_changed.fast_slices`, whose sizes depend on
# the trial target alone (10k doubling to a 200k cap, then flat). Copying the
# numbers once was how a stale `(20_000, 80_000, 300_000)` tuple ended up here,
# which is not the gate's schedule at all. Read it from the trusted file so a
# change to the gate's schedule cannot leave this behind.
_GATE_FALLBACK_MIN, _GATE_FALLBACK_MAX = 10_000, 200_000


def _gate_module(board=None):
    """Return the trusted ``verify/gate_changed`` module, imported once per process."""
    root = board or os.environ.get("QLDPC_BOARD") or os.getcwd()
    verify = os.path.join(os.path.dirname(os.path.abspath(root)), "verify")
    for cand in (verify, os.path.join(os.getcwd(), "verify")):
        if os.path.isdir(cand) and cand not in sys.path:
            sys.path.insert(0, cand)
    import gate_changed

    return gate_changed


def fast_slices(trials):
    """Return the gate's own slice schedule (``verify/gate_changed.fast_slices``).

    Falls back to the gate's defaults (10k doubling to a 200k cap) if the
    trusted module cannot be imported, so the screen keeps the gate's shape
    rather than inventing one.
    """
    try:
        return list(_gate_module().fast_slices(int(trials)))
    except Exception:  # pragma: no cover - the trusted file is always present
        out, size, total = [], _GATE_FALLBACK_MIN, 0
        while total < trials:
            take = min(size, int(trials) - total)
            out.append(take)
            total += take
            size = min(size * 2, _GATE_FALLBACK_MAX)
        return out or [int(trials)]


def gate_deep_trials(n):
    """Return the gate's own deep refutation depth for blocklength ``n``.

    ``verify/gate_changed._budget(n, deep=True)`` returns
    ``(trials, seconds, seeds)`` with ``trials = 25000 + 120 * n``. A survivor is
    only a hypothesis until it is re-measured at *this* depth, so stage 2 reads
    it from the trusted file rather than using a flat constant. Falls back to the
    same formula if the trusted module cannot be imported.
    """
    try:
        trials, _seconds, _seeds = _gate_module()._budget(int(n), deep=True, fast=True)
        return int(trials)
    except Exception:  # pragma: no cover - the trusted file is always present
        return 25_000 + 120 * int(n)


def _validate_hit(bridge, state, hx, hz, weight, side, support):
    """Re-check a proposed logical against the raw matrices (the kit's validator).

    Mirrors the gate: a proposal that fails validation must never prune a child.
    """
    import numpy as np
    from surrogate import validate_logical

    ok, _reason = validate_logical(
        np.asarray(hx, dtype=np.int8), np.asarray(hz, dtype=np.int8), side, int(weight), list(support)
    )
    return ok


def matrices_from_state(bridge, state):
    """Dense ``(HX, HZ)`` for a code-calculus ``CodeState``."""
    return bridge.matrices_from_state(state)


def load_board_entries(board, cache_path=None, trusted=False):
    """Return the board's entries as ``board_d_min`` wants them: ``n, k, d, w, code_type``.

    ``board_d_min`` reads only ``n``, ``k``, ``d`` and ``w``, so the default read
    computes those directly from ``checks`` (about 3 s for a 5,800-entry board).
    The trusted reader ``verify/validate_candidate._board_entries`` gives the
    same fields but fingerprints every entry, which takes minutes on this board;
    pass ``trusted=True`` to use it (and cache the result), or to cross-check a
    default read once.

    ``w`` is the maximum check weight, read from the taken row weights of
    ``checks`` -- no entry stores ``w`` at the top level.
    """
    import json

    stamp = _board_stamp(board)
    if cache_path and os.path.exists(cache_path):
        try:
            with open(cache_path) as fh:
                cached = json.load(fh)
            if cached.get("stamp") == stamp and cached.get("entries") and bool(cached.get("trusted")) >= bool(trusted):
                return cached["entries"]
        except (OSError, ValueError):
            pass

    entries = _load_board_entries_trusted(board) if trusted else _load_board_entries_fast(board)

    if cache_path and entries:
        # A unique temp per writer: workers share one cache path, and a fixed
        # `.tmp` name lets two of them consume each other's temp file, so the
        # loser's `os.replace` raises FileNotFoundError and kills the worker.
        # A failed cache write is also never fatal -- the entries are in hand.
        tmp = "%s.%d.tmp" % (cache_path, os.getpid())
        try:
            with open(tmp, "w") as fh:
                json.dump({"stamp": stamp, "trusted": bool(trusted), "entries": entries}, fh)
            os.replace(tmp, cache_path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return entries


def _entry_weight(doc):
    """Maximum check weight of an entry, from ``checks``."""
    ck = doc.get("checks") or {}
    w = 0
    for side in ("X", "Z"):
        for row in ck.get(side) or []:
            w = max(w, len(row))
    return w


def _load_board_entries_fast(board):
    """Read the fields ``board_d_min`` needs straight from ``codes/*.json``."""
    import json

    entries = []
    if not os.path.isdir(board):
        return entries
    for name in sorted(os.listdir(board)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(board, name)) as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            continue
        dist = doc.get("distance")
        d = dist.get("d") if isinstance(dist, dict) else dist
        if doc.get("n") is None or doc.get("k") is None or d is None:
            continue
        entries.append(
            {
                "name": name,
                "n": int(doc["n"]),
                "k": int(doc["k"]),
                "d": int(d),
                "w": _entry_weight(doc),
                "code_type": doc.get("code_type", "CSS"),
            }
        )
    return entries


def _load_board_entries_trusted(board):
    """Read the board with the trusted reader (``validate_candidate._board_entries``)."""
    root = os.path.dirname(os.path.abspath(board))
    verify = os.path.join(root, "verify")
    if verify not in sys.path:
        sys.path.insert(0, verify)
    try:
        import validate_candidate

        out = []
        for e in validate_candidate._board_entries():
            out.append(
                {
                    "name": e.get("name"),
                    "n": int(e["n"]),
                    "k": int(e["k"]),
                    "d": int(e["d"]),
                    "w": int(e.get("w") or 0),
                    "code_type": e.get("code_type", "CSS"),
                }
            )
        if out:
            return out
    except Exception:
        pass
    return _load_board_entries_fast(board)


def _board_stamp(board):
    """Fingerprint ``codes/`` cheaply: entry count and newest mtime."""
    best, count = 0.0, 0
    try:
        for name in os.listdir(board):
            if name.endswith(".json"):
                count += 1
                best = max(best, os.path.getmtime(os.path.join(board, name)))
    except OSError:
        return {"count": 0, "mtime": 0.0}
    return {"count": count, "mtime": round(best, 3)}


def _bridge(board):
    """Import ``research.kit.calculus_bridge`` for ``board``'s checkout."""
    root = os.path.dirname(os.path.abspath(board))
    for extra in (os.path.join(root, "research", "kit"), os.path.join(root, "verify")):
        if os.path.isdir(extra) and extra not in sys.path:
            sys.path.insert(0, extra)
    import calculus_bridge

    return calculus_bridge


def screen_child(bridge, state, *, board_entries, trials, seed, stop_below=None, threads=1):
    """Screen one child state against the board.

    Returns a verdict with:

    * ``status`` -- ``"pruned"`` (a validated logical below the bar exists),
      ``"survivor"`` (none found in ``trials``), or ``"inadmissible"``.
    * ``bar`` -- the ``stop_below`` threshold used.
    * ``witness`` -- the validated logical that pruned it, or ``None``.
    * ``d_upper`` -- the validated witness weight when pruned; otherwise the
      lightest *anything* the search saw is not reported, because it is not a
      distance.

    Never reports a claimed distance for a survivor.
    """
    from calculus_bridge import board_d_min

    hx, hz = matrices_from_state(bridge, state)
    n = int(state.n())
    try:
        k = int(state.k())
    except Exception:
        k = None
    w = int(state.w())
    if k is None:
        return {"status": "inadmissible", "reason": "k unknown", "n": n, "w": w}

    d_min = board_d_min(n, k, w, board_entries) if stop_below is None else int(stop_below)
    # A logical at exactly the row weight is not information; demand strictly
    # below it as well as below the board bar.
    bar = max(int(d_min), w + 1)

    import gf2_fast

    best, witness = bar, None
    seen = 0
    for i, t in enumerate(fast_slices(trials)):
        try:
            wt, side, support = gf2_fast.distance_rand_witness(
                hx,
                hz,
                trials=int(t),
                seed=int(seed) + i * 1_000_003,
                pair_depth=8,
                threads=int(threads),
                stop_below=int(best),
            )
        except TypeError:
            wt, side, support = gf2_fast.distance_rand_witness(
                hx, hz, trials=int(t), seed=int(seed) + i * 1_000_003, pair_depth=8, threads=int(threads)
            )
        seen += t
        if not side:
            continue
        wi = int(wt)
        sup = tuple(sorted(int(q) for q in support))
        if wi < best and _validate_hit(bridge, state, hx, hz, wi, side, sup):
            # Tighten for later slices; the first validated crossing is the
            # pruning evidence, and a lower one only strengthens the case.
            best = wi
            witness = {"side": str(side), "weight": wi, "support": list(sup)}
        # Proposals at or above the bar are not evidence of anything.
    if witness is not None:
        return {
            "status": "pruned",
            "n": n,
            "k": k,
            "w": w,
            "bar": bar,
            "d_min": d_min,
            "d_upper": witness["weight"],
            "trials": int(trials),
            "witness": witness,
        }
    return {
        "status": "survivor",
        "n": n,
        "k": k,
        "w": w,
        "bar": bar,
        "d_min": d_min,
        "d_upper": None,
        "trials": int(trials),
        "witness": None,
    }
