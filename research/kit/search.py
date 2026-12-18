"""A generic search funnel for *discovering* codes (the heart of autoresearch).

The constructors in this kit build one code at a time; this module sweeps a
*family* of them, screens each cheaply, and surfaces the best. The funnel is the
standard three stages:

    1. generate   candidate (HX, HZ) from a family (a sampler/enumerator)
    2. screen     drop a direct sum or a code the board already holds
                  (``prescreen``); skip k < min_k; estimate d with the
                  surrogate; score by k*d^2/n
    3. rank       sort by efficiency and/or extract the Pareto frontier

The default path is pure numpy. ``surrogate.distance_rand`` also supports an
optional bit-packed C++ RIS backend (``backend="fast"`` or ``"auto"`` after
``make fast``). The screening distance is always an UPPER bound, so ``screen``
gives you ranked *candidates*, not certified codes. Confirm the finalists'
distance (``research/kit/distance.py``: exact MILP or decoder corroboration)
before claiming anything, then package the winner with ``submit.make_submission``.

``screen`` consumes any iterable of ``(label, HX, HZ)`` triples, so you can point
it at your own generator. Ready-made samplers ship for the BB family
(``sample_bb``) and the 2BGA families on dihedral, metacyclic, and affine
groups (``sample_dihedral``, ``sample_metacyclic``, ``sample_kasai_affine``);
a new one for any other family is the same shape.
"""

import glob
import hashlib
import json
import os
import sys
import time

import gf2poly
import numpy as np
from bb import build_bb, canonical_presentation
from css import compute_k, rref, verify_css
from frontier import dominators as board_dominators
from frontier import weight_class
from group_algebra import alt, build_2bga, build_bbga, cyclic_product, dihedral, metacyclic, sym
from prescreen import block_structure, board_index, identity, lookup
from surrogate import distance_rand, distance_rand_witness, prepare_distance_search

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))


def efficiency(n, k, d):
    """The board's headline encoding-efficiency figure, k*d^2 / n."""
    return (k * d * d / n) if n else 0.0


def fingerprint(HX, HZ):
    """Exact-duplicate key: the reduced row echelon forms pin the stabilizer
    group. Equal fingerprint => identical code (same convention as the
    verifier's duplicate check). Used to dedup a sweep.
    """
    HX = np.asarray(HX, dtype=np.int8) % 2
    HZ = np.asarray(HZ, dtype=np.int8) % 2
    b = rref(HX)[0].tobytes() + b"|" + rref(HZ)[0].tobytes()
    return hashlib.sha256(b).hexdigest()[:16]


PREPASS_COUNTS = (
    "candidates",
    "rejected_not_css",
    "rejected_k",
    "rejected_repeat",
    "rejected_disconnected",
    "rejected_board_exact",
    "rejected_board_wl",
    "flagged_board_wl",
    "rejected_board_dominated",
    "flagged_board_dominated",
)


_BACKEND_NOTED = False


def backend_note(backend, *, out=None):
    """Say once per process when the portable backend runs although the accelerator is built.

    ``screen`` defaults to ``backend="numpy"`` and the first documented sweep
    passes nothing else, so a run on a machine with ``gf2_fast`` built pays
    the pure-Python search, about 60x slower per trial at n = 72 (issue
    #7694). The default stays, because ``trials`` counts different operations
    in the two backends and every recorded screening depth means what it
    meant; the note tells the caller what the alternative costs. Returns the
    line it printed, or None.
    """
    global _BACKEND_NOTED  # noqa: PLW0603 - once per process is the point
    if backend != "numpy" or _BACKEND_NOTED or getattr(surrogate_module(), "_fast", None) is None:
        return None
    _BACKEND_NOTED = True
    line = (
        "note: screening with backend='numpy' while gf2_fast is built; backend='fast' (or 'auto') is about 60x "
        "faster per trial, and trial counts are not comparable across backends"
    )
    print(line, file=out or sys.stderr, flush=True)
    return line


def surrogate_module():
    import surrogate

    return surrogate


def _board_setup(board, index, audit):
    """Resolve the board arguments of ``screen`` and ``screen_adaptive``.

    Returns the tally (the caller's ``audit`` or a private dict, every count
    present) and the board index to look candidates up in, loaded once per
    process by ``prescreen.board_index`` unless the caller injected one.
    """
    if board not in (None, "flag", "drop"):
        raise ValueError('board must be None, "flag", or "drop"')
    tally = audit if audit is not None else {}
    for key in PREPASS_COUNTS:
        tally.setdefault(key, 0)
    if board is not None and index is None:
        index = board_index()
    return tally, index


def board_points(codes_dir=None):
    """Return the board's points as the rows ``frontier.dominators`` compares, read from ``codes/*.json``.

    One row per entry: ``slug``, ``n``, ``k``, ``d``, ``w`` (the heaviest
    check), ``code_type``, the weight class of ``w``, and the locality class
    left ``unrestricted``. That class is right for the question asked here: a
    screened candidate has no layout, so every entry on its board is its rival
    whatever the entry's own layout, and only the weight class narrows the
    cell. No verifier runs, so this costs the file reads and nothing else; the
    gate's own novelty verdict is still the one that counts (issue #7693).
    """
    codes_dir = codes_dir or os.path.join(_ROOT, "codes")
    rows = []
    for path in sorted(glob.glob(os.path.join(codes_dir, "*.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        dist = doc.get("distance")
        d = dist.get("d") if isinstance(dist, dict) else None
        checks = doc.get("checks") or {}
        if doc.get("code_type") == "stabilizer":
            w = max((len(set(g.get("X", [])) | set(g.get("Z", []))) for g in checks.get("S", [])), default=0)
        else:
            w = max((len(s) for key in ("X", "Z") for s in checks.get(key, [])), default=0)
        if doc.get("n") is None or doc.get("k") is None or d is None:
            continue
        rows.append(
            {
                "slug": os.path.basename(path)[:-5],
                "n": int(doc["n"]),
                "k": int(doc["k"]),
                "d": int(d),
                "w": int(w),
                "code_type": doc.get("code_type", "CSS"),
                "weight_class": weight_class(int(w)),
                "locality_class": "unrestricted",
            }
        )
    return rows


def _dominance_setup(dominated, board_rows):
    """Resolve the ``dominated`` arguments of ``screen``: the board rows to compare against, or None."""
    if dominated not in (None, "flag", "drop"):
        raise ValueError('dominated must be None, "flag", or "drop"')
    if dominated is None:
        return None
    return board_rows if board_rows is not None else board_points()


def dominated_by(rec, rows):
    """Return the board entries that dominate a screened record at its screened (upper-bound) distance.

    Sound as a filter: the screen's ``d`` is an upper bound, so an entry that
    dominates the candidate at this ``d`` dominates it at its true distance.
    The names are the gate's (``[[n,k,d]] w=W slug.json``).
    """
    cand = {
        "n": rec["n"],
        "k": rec["k"],
        "d": rec["d"],
        "w": rec["w"],
        "code_type": "CSS",
        "weight_class": weight_class(rec["w"]),
        "locality_class": "unrestricted",
    }
    return board_dominators(cand, rows)


def _prepass(candidates, *, min_k, board, index, tally):
    """Apply the checks every candidate faces before the distance screen is spent on it.

    They are (issue #3620): CSS commutation, ``k >= min_k``, not a repeat of
    a code already seen in this sweep, one connected code
    (``prescreen.block_structure``), and not a code the board already holds
    (``prescreen.lookup``). An exact board duplicate is dropped under either
    ``board`` mode; a WL-signature match is dropped under ``"drop"`` and
    carried as ``board_wl`` under ``"flag"``, since WL is a necessary
    condition for equivalence and not a proof of it. Every outcome is
    counted in ``tally`` under the ``PREPASS_COUNTS`` keys.

    Yields ``(spec, HX, HZ, k, fingerprint, board_wl)``.
    """
    seen = set()
    for spec, HX, HZ in candidates:
        tally["candidates"] += 1
        if not verify_css(HX, HZ):
            tally["rejected_not_css"] += 1
            continue
        k = compute_k(HX, HZ)
        if k < min_k:
            tally["rejected_k"] += 1
            continue
        ident = identity(HX, HZ)
        fp = ident["fingerprint"]
        if fp in seen:
            tally["rejected_repeat"] += 1
            continue
        seen.add(fp)
        if not block_structure(HX, HZ)["connected"]:
            tally["rejected_disconnected"] += 1
            continue
        wl = None
        if board is not None:
            match = lookup(ident, index)
            if match["exact"]:
                tally["rejected_board_exact"] += 1
                continue
            wl = match["wl"]
            if wl is not None:
                if board == "drop":
                    tally["rejected_board_wl"] += 1
                    continue
                tally["flagged_board_wl"] += 1
        yield spec, HX, HZ, int(k), fp, wl


def _screen_one(job):
    """Score one pre-passed candidate.

    Module level so a process pool can pickle it. The seed is derived from
    the code's own fingerprint, so a candidate gets
    the same trials wherever it runs and whatever order it arrives in.
    """
    (spec, HX, HZ, k, fp, wl, min_d, trials, seed, backend, threads, distance, dkw) = job
    witness = None
    if distance is None:
        # Keep the min-side logical found by this search, so packaging a
        # survivor can reuse it instead of searching again (issue #7740).
        found = distance_rand_witness(HX, HZ, trials=trials, seed=seed + int(fp, 16), backend=backend, threads=threads)
        if found.rejected:
            d = float("inf")
        else:
            d = found.weight
            if found.weight != float("inf") and found.side:
                witness = {
                    "side": found.side,
                    "weight": int(found.weight),
                    "support": list(found.support),
                    "trials": int(trials),
                    "tool": f"research/kit/surrogate.distance_rand_witness[{backend}]",
                }
    else:
        # An exact-distance backend has no restarts to seed, so seed/threads
        # are forwarded rather than re-derived; the callable owns that.
        d = distance(HX, HZ, trials=trials, seed=seed + int(fp, 16), backend=backend, threads=threads, **(dkw or {}))
    if d == float("inf") or d < min_d:
        return None
    n = int(HX.shape[1])
    w = int(max(max((int(r.sum()) for r in HX), default=0), max((int(r.sum()) for r in HZ), default=0)))
    rec = {"spec": spec, "n": n, "k": int(k), "d": int(d), "w": w, "fingerprint": fp}
    if wl is not None:
        rec["board_wl"] = wl
    if witness is not None:
        rec["witness"] = witness
    return rec


def _batches(it, size):
    """Yield lists of at most ``size`` items, pulling lazily.

    Candidates are generated on demand and handed out in bounded batches, so a
    sweep of a million never materializes a million dense matrices.
    """
    batch = []
    for item in it:
        batch.append(item)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def screen(
    candidates,
    *,
    min_k=1,
    min_d=1,
    trials=400,
    seed=0,
    metric=efficiency,
    keep=None,
    verbose=False,
    backend="numpy",
    threads=1,
    workers=1,
    threads_per_candidate=None,
    batch=64,
    distance=None,
    distance_kwargs=None,
    board="flag",
    index=None,
    audit=None,
    max_seconds=None,
    progress=0,
    dominated=None,
    board_rows=None,
    keep_matrices=False,
    survivors_dir=None,
):
    """Screen an iterable of ``(spec, HX, HZ)`` candidates.

    ``spec`` is any JSON-serializable description of how the code was built (a
    dict of construction parameters is ideal -- it lets you rebuild the winner
    without re-parsing a string). For each distinct code: require ``k >= min_k``,
    estimate ``d`` with ``distance_rand`` (upper bound; require ``d >= min_d``),
    and score with ``metric(n, k, d)``. Returns records
    ``{spec, n, k, d, efficiency, fingerprint}`` sorted by score (best first),
    deduplicated by fingerprint, truncated to ``keep`` if given. ``backend`` and
    ``threads`` control the optional accelerated distance screen.

    Before the distance screen is spent on a candidate, two of the gate's
    refusals are made here (issue #3620, ``prescreen``): a direct sum, whose
    stabilizer group splits into independent blocks on disjoint qubits, is
    dropped, and so is a code whose fingerprint the board already holds. A
    candidate sharing a board entry's WL signature (a probable permutation of
    it) is kept and carries that entry as ``board_wl`` on its record under
    ``board="flag"`` (the default), dropped under ``board="drop"``, and not
    looked up under ``board=None``. ``index`` injects a board index in place
    of ``prescreen.board_index()``. Pass ``audit`` as a dict to receive the
    count of every outcome (``PREPASS_COUNTS``): a high
    ``rejected_disconnected`` is a generator bug, a high ``flagged_board_wl``
    a family the board already covers.

    ``distance`` replaces the estimator with any callable of the shape
    ``(HX, HZ, *, trials, seed, backend, threads) -> d``, returning
    ``float("inf")`` for a code it cannot resolve (which drops the candidate).
    ``surrogate.distance_rand`` is the default and stays the upper bound it
    always was. ``distance.qubitserf_screen`` is an exact-distance backend that
    drops in unchanged -- useful because the default estimator inflates, and a
    rank computed on a loose bound ranks the wrong codes. An exact backend does
    not make the survivor's claim exact: that is still the gate's to say.
    ``distance_kwargs`` is forwarded verbatim to ``distance`` for the knobs it
    owns and ``screen`` does not (``tlim=`` for ``qubitserf_screen``).

    ``workers`` > 1 scores candidates in parallel processes. Candidates are
    independent, so this is the axis to scale for a broad sweep;
    ``threads_per_candidate`` (default 1 when parallel) is the other axis, for
    a few finalists rather than many candidates. Turning up both oversubscribes
    the machine, so passing both greater than 1 raises rather than quietly
    thrashing.

    The result does not depend on the worker count. Each candidate's trials are
    seeded from its own fingerprint, deduplication happens in the parent, and
    ties in score break on fingerprint, so a parallel run returns exactly what a
    serial one does. Candidates are pulled lazily in batches of ``batch``, so a
    long generator never has to be materialized.

    ``max_seconds`` is a deadline on the sweep: once it has passed, no further
    candidate is pulled from the generator and what was screened so far is
    returned, with ``audit["stopped"] = "deadline"`` and ``audit["seconds"]``
    recorded (issues #7693, #7694: a sweep killed from outside lost every
    survivor it had found). A sweep that ends on its own records
    ``audit["stopped"] = "exhausted"``. ``progress`` > 0 prints one flushed
    line to stderr every that many screened candidates, so a long sweep shows
    where it is and a killed one leaves its last count behind.
    ``dominated`` applies the board's frontier to each scored record
    (issue #7693): a record some entry in its cell dominates at its screened
    ``d`` is dropped under ``"drop"`` (counted as ``rejected_board_dominated``),
    kept with the entries named under ``dominated_by`` under ``"flag"``
    (``flagged_board_dominated``), and not compared under ``None``, the
    default, which leaves the records as they always were. The screened ``d``
    is an upper bound, so the filter is sound: a code dominated at it is
    dominated at its true distance. ``board_rows`` injects the rows
    (``board_points()``'s shape) in place of reading ``codes/``.

    A record carries the code's parameters, its ``spec``, and under the
    default estimator its ``witness``: the lightest logical the screen found
    (``side``, ``weight`` equal to ``d``, ``support``, the ``trials`` and the
    ``tool``), which ``submit.make_submission(..., witness=rec["witness"])``
    takes as that side's operator so that only the other side is searched at
    packaging and the staged distance is never looser than the screen's
    bound (issue #7740); an exact-distance ``distance`` callable returns a
    number and leaves the field out. It does not carry the code:
    ``keep_matrices=True`` adds ``HX`` and ``HZ`` (int8 arrays) and
    ``checks`` (the supports as index lists) to each record, so a survivor
    can be packaged without rebuilding the sample list and matching records
    back by spec, and ``survivors_dir`` writes each survivor as it is
    admitted, as ``<fingerprint>.json`` holding the spec, the parameters,
    the supports, and its rebuild recipe when the spec has one, so a sweep
    that a timeout or a crash ends keeps what it had screened (issue #7720).
    When the default distance estimator is used, each record also carries a
    ``witness`` (the min-side logical the screen found: side, weight,
    support), the expensive artifact a packaging step would otherwise
    rediscover; pass it to ``submit.make_submission`` as the matching side
    of ``witnesses=`` (issue #7740).
    """
    if workers < 1:
        raise ValueError("workers must be at least 1")
    if max_seconds is not None and max_seconds <= 0:
        raise ValueError("max_seconds must be positive")
    backend_note(backend)
    started = time.monotonic()
    if threads_per_candidate is None:
        threads_per_candidate = 1 if workers > 1 else threads
    if workers > 1 and threads_per_candidate > 1:
        raise ValueError(
            "workers and threads_per_candidate both > 1 oversubscribes the "
            "machine; parallelize across candidates for a sweep, or across "
            "threads for a few finalists, not both"
        )

    tally, index = _board_setup(board, index, audit)
    rows = _dominance_setup(dominated, board_rows)
    if survivors_dir:
        os.makedirs(survivors_dir, exist_ok=True)

    def _record(rec):
        rec["efficiency"] = round(float(metric(rec["n"], rec["k"], rec["d"])), 4)
        if verbose:
            flag = f"  ~ {rec['board_wl']}" if "board_wl" in rec else ""
            flag += f"  dominated by {rec['dominated_by'][0]}" if rec.get("dominated_by") else ""
            print(f"  [[{rec['n']},{rec['k']},{rec['d']}]] eff={rec['efficiency']:.3f}  {rec['spec']}{flag}")
        return rec

    seen = {}
    screened = [0]

    def _supports(H):
        return [sorted(int(q) for q in np.flatnonzero(np.asarray(row))) for row in H]

    def _admit(rec, job=None):
        """Keep a scored record unless the sweep has it or the board dominates it; returns it or None."""
        if rec is None or rec["fingerprint"] in seen:
            return None
        if rows is not None:
            doms = dominated_by(rec, rows)
            if doms:
                if dominated == "drop":
                    tally["rejected_board_dominated"] += 1
                    return None
                rec["dominated_by"] = doms
                tally["flagged_board_dominated"] += 1
        rec = _record(rec)
        if job is not None and (keep_matrices or survivors_dir):
            HX, HZ = job[1], job[2]
            checks = {"X": _supports(HX), "Z": _supports(HZ)}
            if keep_matrices:
                rec["HX"], rec["HZ"], rec["checks"] = HX, HZ, checks
            if survivors_dir:
                import rebuild

                row = {key: value for key, value in rec.items() if key not in ("HX", "HZ")}
                row["checks"] = checks
                row["recipe"] = rebuild.recipe_of(rec["spec"])
                with open(os.path.join(survivors_dir, f"{rec['fingerprint']}.json"), "w", encoding="utf-8") as f:
                    json.dump(row, f, indent=1, default=list)
                    f.write("\n")
        return rec

    def _due():
        return max_seconds is not None and time.monotonic() - started >= max_seconds

    def _tick():
        screened[0] += 1
        if progress and screened[0] % progress == 0:
            print(
                f"  screened {screened[0]} candidates, {len(seen)} kept, {time.monotonic() - started:.0f} s",
                file=sys.stderr,
                flush=True,
            )

    def _until_deadline(it):
        for item in it:
            if _due():
                tally["stopped"] = "deadline"
                return
            yield item

    # The deadline is checked on every candidate drawn, before the prepass, so
    # a generator whose draws are all rejected there (repeats, k too small)
    # still returns at the deadline instead of spinning inside the prepass.
    jobs = (
        (spec, HX, HZ, k, fp, wl, min_d, trials, seed, backend, threads_per_candidate, distance, distance_kwargs)
        for spec, HX, HZ, k, fp, wl in _prepass(
            _until_deadline(candidates), min_k=min_k, board=board, index=index, tally=tally
        )
    )

    if workers == 1:
        for job in jobs:
            kept = _admit(_screen_one(job), job)
            _tick()
            if kept is not None:
                seen[kept["fingerprint"]] = kept
    else:
        import multiprocessing as mp

        try:
            ctx = mp.get_context("fork")
        except ValueError:
            ctx = mp.get_context("spawn")
        try:
            with ctx.Pool(processes=workers) as pool:
                for chunk in _batches(jobs, max(1, batch)):
                    for job, rec in zip(chunk, pool.map(_screen_one, chunk)):
                        kept = _admit(rec, job)
                        _tick()
                        if kept is not None:
                            seen[kept["fingerprint"]] = kept
        except (OSError, RuntimeError, ValueError, ImportError):
            # An unguarded caller under spawn, or a sandbox without processes:
            # fall back rather than fail, since the serial path is the same
            # computation.
            for job in jobs:
                kept = _admit(_screen_one(job), job)
                _tick()
                if kept is not None:
                    seen[kept["fingerprint"]] = kept

    tally.setdefault("stopped", "exhausted")
    tally["seconds"] = round(time.monotonic() - started, 2)
    tally["screened"] = screened[0]
    # Fingerprint breaks ties so the order does not depend on arrival order,
    # which it otherwise would once candidates are scored out of sequence.
    out = sorted(seen.values(), key=lambda r: (-r["efficiency"], r["fingerprint"]))
    return out[:keep] if keep else out


def screen_adaptive(
    candidates,
    *,
    stages=(400, 20_000, 200_000),
    target=None,
    min_k=1,
    min_d=1,
    metric=efficiency,
    keep=None,
    seed=0,
    backend="numpy",
    threads=1,
    audit=None,
    verbose=False,
    board="flag",
    index=None,
):
    """Screen in widening stages, dropping what cannot reach ``target``.

    ``screen`` spends its whole trial budget on every candidate, including the
    ones a hundred trials would have settled. This runs the cheapest stage on
    everything and promotes only what is still worth paying for.

    The rejection is sound rather than heuristic, and that rests on the
    direction of the error: ``distance_rand`` returns an UPPER bound on d. A
    candidate whose stage reading already scores below ``target`` therefore has
    true d at most that reading and true score at most that score, and no
    deeper stage can rescue it, since widening the search can only lower d.
    Nothing that could have beaten the target is dropped.

    ``target`` is a score in the units of ``metric`` (kd^2/n by default); with
    ``target=None`` nothing is dropped for score and the stages only refine the
    estimate. Candidates on the running Pareto frontier over (n, k, d) are
    promoted whether or not they clear the target, since the board rewards
    frontier membership separately from score.

    Pass ``audit`` as a dict to receive per-stage ``promoted`` and ``rejected``
    counts, plus ``trials_spent`` against ``trials_flat``, the budget a flat
    ``screen`` at the deepest stage would have spent, and the pre-pass counts
    ``screen`` reports (``PREPASS_COUNTS``). ``board`` and ``index`` are
    ``screen``'s: the same direct-sum and board checks run on every candidate
    before the first stage.
    """
    backend_note(backend)
    tally, index = _board_setup(board, index, audit)
    tally.setdefault("promoted", [])
    tally.setdefault("rejected", [])
    tally.setdefault("trials_spent", 0)

    live = []
    for spec, HX, HZ, k, fp, wl in _prepass(candidates, min_k=min_k, board=board, index=index, tally=tally):
        live.append(
            {
                "spec": spec,
                "HX": HX,
                "HZ": HZ,
                "k": k,
                "n": int(HX.shape[1]),
                "fp": fp,
                "wl": wl,
                "d": None,
                "prep": None,
            }
        )
    seen = {c["fp"] for c in live}

    for si, trials in enumerate(stages):
        if not live:
            break
        for c in live:
            if c["prep"] is None and backend == "numpy":
                c["prep"] = prepare_distance_search(c["HX"], c["HZ"])
            got = int(
                distance_rand(
                    c["HX"],
                    c["HZ"],
                    trials=trials,
                    seed=seed + si * 7919 + int(c["fp"], 16),
                    backend=backend,
                    threads=threads,
                    prepared=c["prep"],
                )
            )
            # Every stage returns a valid upper bound, and the stages draw
            # independently, so a later one can come back worse. Keep the best
            # bound seen rather than the latest, or a deeper stage could report
            # a weaker result than the shallower one already proved.
            c["d"] = got if c["d"] is None else min(c["d"], got)
            tally["trials_spent"] += trials
        live = [c for c in live if c["d"] != float("inf") and c["d"] >= min_d]
        if target is not None and si < len(stages) - 1:
            scored = [{"n": c["n"], "k": c["k"], "d": c["d"], "_c": c} for c in live]
            front_fps = {r["_c"]["fp"] for r in pareto_frontier(scored)}
            keepers, dropped = [], 0
            for c in live:
                if metric(c["n"], c["k"], c["d"]) >= target or c["fp"] in front_fps:
                    keepers.append(c)
                else:
                    dropped += 1
            tally["promoted"].append(len(keepers))
            tally["rejected"].append(dropped)
            live = keepers
            if verbose:
                print(f"  stage {si} ({trials} trials): {len(keepers)} kept, {dropped} rejected")

    tally["trials_flat"] = len(seen) * (stages[-1] if stages else 0)
    out = []
    for c in live:
        w = int(max(*(int(r.sum()) for r in c["HX"]), *(int(r.sum()) for r in c["HZ"])))
        rec = {
            "spec": c["spec"],
            "n": c["n"],
            "k": c["k"],
            "d": c["d"],
            "w": w,
            "fingerprint": c["fp"],
            "efficiency": round(float(metric(c["n"], c["k"], c["d"])), 4),
        }
        if c["wl"] is not None:
            rec["board_wl"] = c["wl"]
        out.append(rec)
    out.sort(key=lambda r: r["efficiency"], reverse=True)
    return out[:keep] if keep else out


def pareto_frontier(records):
    """The Pareto-optimal records over (n smaller, k larger, d larger): those
    not dominated by any other (no other has n' <= n, k' >= k, d' >= d with at
    least one strict). This is the board's frontier view -- there can be many
    co-leaders, none collapsed to a single rank.
    """
    front = []
    for r in records:
        dominated = any(
            s is not r
            and s["n"] <= r["n"]
            and s["k"] >= r["k"]
            and s["d"] >= r["d"]
            and (s["n"] < r["n"] or s["k"] > r["k"] or s["d"] > r["d"])
            for s in records
        )
        if not dominated:
            front.append(r)
    return sorted(front, key=lambda r: (r["n"], -r["k"], -r["d"]))


# ---------------------------------------------------------------------------
#  Persistence: append-and-resume a leaderboard across sweeps
# ---------------------------------------------------------------------------
def load_leaderboard(path):
    """Load a saved leaderboard (list of records), or [] if none exists."""
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return []


def update_leaderboard(path, records):
    """Merge ``records`` into the leaderboard at ``path`` (keyed by fingerprint,
    so re-screening the same code just refreshes it), write it back sorted by
    efficiency, and return the merged list. Lets a long search pause and resume.
    """
    board = {r["fingerprint"]: r for r in load_leaderboard(path)}
    for r in records:
        board[r["fingerprint"]] = r
    out = sorted(board.values(), key=lambda r: r["efficiency"], reverse=True)
    with open(path, "w") as f:
        json.dump(out, f, indent=2)
    return out


# ---------------------------------------------------------------------------
#  Ready-made samplers (all yield (spec, HX, HZ); point ``screen`` at any)
# ---------------------------------------------------------------------------
def bb_shape(l, m, A, B):  # noqa: E741
    """Return (n, w) for a bivariate-bicycle candidate without building it.

    Both are exact rather than bounds: n = 2lm by construction, and every check
    row is one A monomial block beside one B block, so the max row weight is
    |A| + |B| whenever the supports are distinct (which the samplers ensure).
    Cheap enough to run on every candidate before the dense build.
    """
    return 2 * l * m, len(A) + len(B)


def sample_bb(
    num,
    *,
    l_range=(4, 12),
    m_range=(3, 10),
    weight=3,
    seed=0,
    n_range=None,
    max_weight=None,
    dedup_presentations=False,
    audit=None,
):
    """Yield ``num`` random bivariate-bicycle candidates ``(spec, HX, HZ)``.

    Each picks a random torus Z_l x Z_m and two sets of ``weight`` distinct
    monomials (distinct so the supports do not cancel mod 2). ``spec`` is a dict
    ``{"family": "bb", "l", "m", "A", "B"}``; rebuild the code with
    ``rebuild.from_spec(spec)`` (``build_bb`` names its arguments ``A_terms``
    and ``B_terms``, so the spec maps to it through ``rebuild.recipe_of``, or
    positionally as ``build_bb(l, m, A, B)``).

    ``n_range`` and ``max_weight`` reject a candidate before ``build_bb`` runs,
    using the exact (n, w) that ``bb_shape`` reads off the parameters. Both are
    facts about the construction rather than estimates, so nothing that could
    have passed is discarded. Pass ``audit`` as a dict to receive counts under
    ``sampled``, ``rejected_n``, ``rejected_w``, ``rejected_duplicate`` and
    ``built``.

    ``dedup_presentations=True`` reduces each draw to its canonical BB
    presentation (``bb.canonical_presentation``: independent support
    translations, a simultaneous group automorphism, block swap and torus-factor
    swap) before ``build_bb`` runs, and skips a draw whose canonical
    presentation was already seen (counted under ``rejected_duplicate``).
    Equal canonical presentations are isomorphic codes, so the filter never
    drops a distinct code; the savings are concentrated on dense fixed-torus
    sweeps, where many draws are equivalent presentations of the same code.
    Off by default, so the existing sweep sequence is unchanged unless asked
    for; pass ``{"dedup_presentations": true}`` through ``--sampler-args`` to
    enable it from the command line. The canonical automorphism table grows
    with ``|Aut(Z_l x Z_m)|``, which is large when ``l`` and ``m`` share big
    factors, so this is aimed at modest/default-size tori.

    Reach at the defaults: n = 2lm, so l <= 12 and m <= 10 cap n at 240, and
    weight=3 caps the check weight at 6. Raise ``l_range``/``m_range`` for
    larger codes. The cap that matters for the board is the weight: every one of
    the 25 most efficient entries on it has a check weight of at least 12, so
    this sampler at its defaults explores the low-weight cells rather than
    competing at the efficiency frontier.

    Keep rate: at these defaults with seed 0, 10 of 120 draws have k >= 2 and
    4 have k >= 8, so a sweep at ``--min-k 2`` screens about a twelfth of what
    it draws; size ``num`` by that, and read the sweep's ``rejected_k`` tally
    afterwards (issue #7918).

    Deliberately absent: a k prefilter via ``surrogate.mixed_volume``. That is
    a heuristic here, not a bound. Measured against recomputed k on random
    candidates whose supports contain (0,0), true k exceeds it in about 2.6% of
    cases on small tori (l, m in [3,5]; worst observed k = 12 against a bound
    of 0 at l = m = 3), 0.1% for l, m in [6,9], and in none of 700 samples at
    [10,14]. Rejecting on it would silently drop real codes, so it is left to
    callers who want a lossy filter and know the rate.
    """
    rng = np.random.default_rng(seed)
    tally = audit if audit is not None else {}
    for key in ("sampled", "rejected_n", "rejected_w", "rejected_duplicate", "built"):
        tally.setdefault(key, 0)
    seen_presentations = set()

    def distinct_monomials(l, m):  # noqa: E741
        grid = [(a, b) for a in range(l) for b in range(m)]
        idx = rng.choice(len(grid), size=min(weight, len(grid)), replace=False)
        return [grid[i] for i in idx]

    for _ in range(num):
        l = int(rng.integers(l_range[0], l_range[1] + 1))  # noqa: E741
        m = int(rng.integers(m_range[0], m_range[1] + 1))
        if l * m < weight:
            continue
        A = distinct_monomials(l, m)
        B = distinct_monomials(l, m)
        tally["sampled"] += 1
        n, w = bb_shape(l, m, A, B)
        if n_range is not None and not (n_range[0] <= n <= n_range[1]):
            tally["rejected_n"] += 1
            continue
        if max_weight is not None and w > max_weight:
            tally["rejected_w"] += 1
            continue
        if dedup_presentations:
            presentation = canonical_presentation(l, m, A, B)
            if presentation in seen_presentations:
                tally["rejected_duplicate"] += 1
                continue
            seen_presentations.add(presentation)
        tally["built"] += 1
        HX, HZ = build_bb(l, m, A, B)
        yield ({"family": "bb", "l": l, "m": m, "A": A, "B": B}, HX, HZ)


def sample_cyclic_gb(
    num, *, m_range=(300, 345), weight=(12, 16), k_band=(120, 200), seed=0, trials_per_ideal=200, audit=None
):
    """Yield ``num`` cyclic generalized-bicycle candidates with k designed.

    H_X = [circ(a) | circ(b)] over Z_m, the family every one of the board's 25
    most efficient entries belongs to (issue #2778). For it
    k = 2 deg gcd(a, b, x^m - 1), so a random pair of supports encodes k = 2
    almost always: at check weight 12 on Z_315, Z_330, and Z_341, 150 of 180
    random draws had k = 2 and none had k above 12, and the 2026-08-15
    field note records the same at prime orders 251 to 347 and weights 8 to
    14. The frontier entries fix a divisor g of x^m - 1 first and draw a and
    b as sparse multiples of it, so this sampler does the same: an odd m from
    ``m_range``, a divisor whose degree puts 2 deg g inside ``k_band``, and a
    and b from the sparse multiples found by ``trials_per_ideal`` rounds of
    the kit's Prange search. ``weight`` is the band for each of a and b, so
    the check weight is their sum.

    Reach: n = 2m, so the defaults cover n = 600 to 690 at check weight 24 to
    32, which is where the frontier sits. A pair whose gcd is larger than g
    (k above the band) is discarded, since that degeneracy is what makes a
    random pair with large k have a tiny distance. Pass ``audit`` as a dict
    to receive counts under ``sampled``, ``no_divisor``, ``no_words``,
    ``k_outside`` and ``built``.

    What this does not do is make the family cheap to win in: the entries at
    the frontier came from long searches over many ideals and words per
    ideal (``research/cyclic_gb.py`` is that stack, with sympy), and
    ``research/literature/README.md`` is where the rest of the story is.
    """
    import random

    rng = np.random.default_rng(seed)
    prng = random.Random(seed)
    tally = audit if audit is not None else {}
    tally.update(sampled=0, no_divisor=0, no_words=0, k_outside=0, built=0)
    odd = [m for m in range(m_range[0], m_range[1] + 1) if m % 2]
    factors = {}
    built = 0
    while built < num:
        tally["sampled"] += 1
        m = int(rng.choice(odd))
        if m not in factors:
            factors[m] = gf2poly.factor_squarefree(gf2poly.x_pow_m_minus_1(m), prng)
        g = gf2poly.designed_divisor(factors[m], (k_band[0] // 2, k_band[1] // 2), prng)
        if g is None:
            tally["no_divisor"] += 1
            continue
        words = gf2poly.sparse_multiples(m, g, weight, rng, trials=trials_per_ideal)
        if len(words) < 2:
            tally["no_words"] += 1
            continue
        i, j = rng.choice(len(words), size=2, replace=False)
        a, b = list(words[i]), list(words[j])
        k = gf2poly.designed_k(m, a, b)
        if not k_band[0] <= k <= k_band[1]:
            tally["k_outside"] += 1
            continue
        HX, HZ = gf2poly.cyclic_gb(m, a, b)
        tally["built"] += 1
        built += 1
        yield ({"family": "cyclic-gb", "m": m, "g": hex(g), "a": a, "b": b, "k": k}, HX, HZ)


def sample_dihedral(num, *, m_range=(30, 80), weight=4, seed=0):
    """Yield ``num`` random 2BGA candidates on dihedral groups D_m
    (order 2m, so n = 4m). Random supports of ``weight`` distinct elements.

    Reach at the defaults: m <= 80 caps n at 320, and weight=4 caps the check
    weight at 8. See ``sample_bb`` on why the weight cap is the binding one.
    """
    rng = np.random.default_rng(seed)
    for _ in range(num):
        m = int(rng.integers(m_range[0], m_range[1] + 1))
        order = 2 * m
        mul, _elems = dihedral(m)
        a = [int(x) for x in rng.choice(order, size=weight, replace=False)]
        b = [int(x) for x in rng.choice(order, size=weight, replace=False)]
        HX, HZ = build_2bga(mul, a, b)
        yield ({"family": "2bga-dihedral", "m": m, "a": a, "b": b}, HX, HZ)


def _tanner_connected(HX, HZ):
    """Is the qubit/check Tanner graph of (HX, HZ) connected? A direct sum is not, and the verifier rejects it."""
    H = np.concatenate([HX, HZ], axis=0).astype(bool)
    reached = np.zeros(H.shape[1], dtype=bool)
    reached[0] = True
    while True:
        checks = H[:, reached].any(axis=1)
        grown = H[checks].any(axis=0) | reached
        if grown.sum() == reached.sum():
            return bool(reached.all())
        reached = grown


def bbga_groups(max_order=24):
    """Return the default seed-group menu for ``sample_bbga``: ``(label, mul)`` pairs of order <= ``max_order``."""
    menu = [(f"C{m}", cyclic_product(m)[0]) for m in range(2, 13)]
    menu += [(f"D{m}", dihedral(m)[0]) for m in range(3, 7)]
    menu += [
        ("A4", alt(4)[0]),
        ("S4", sym(4)[0]),
        ("C7x|C3", metacyclic(7, 3, 2)[0]),
        ("C5x|C4", metacyclic(5, 4, 2)[0]),
    ]
    return [(lab, mul) for lab, mul in menu if mul.shape[0] <= max_order]


def sample_bbga(
    num,
    *,
    groups=None,
    p_range=(1, 4),
    q_range=(1, 4),
    seed_terms=2,
    terms=(2, 4),
    max_weight=8,
    max_n=320,
    seed=0,
    audit=None,
):
    """Yield ``num`` random weighted-shift BBGA candidates (arXiv:2609.36213).

    Rebuild a winner with ``group_algebra.build_bbga`` from the ``spec``:
    ``{"family": "bbga", "group", "a", "b", "A", "B"}``. ``groups`` is a list
    of ``(label, mul)`` Cayley tables (default ``bbga_groups()``). Each shift
    seed is a random sum of 1..``seed_terms`` group elements, with at least
    one multi-element seed per candidate: when every seed is a single element
    and <P, Q> is transitive the code is permutation-equivalent to an abelian
    2BGA (the paper's Prop. 3.1), which ``sample_bb`` already covers. A and B
    get ``terms`` random distinct monomials P^u Q^v with u < 2p, v < 2q.

    Candidates whose heaviest check exceeds ``max_weight``, whose n exceeds
    ``max_n``, or whose Tanner graph is disconnected (a direct sum, which the
    verifier rejects) are skipped and do not count toward ``num``; pass
    ``audit`` as a dict to receive the skip counts.
    """
    rng = np.random.default_rng(seed)
    groups = groups or bbga_groups()
    tally = audit if audit is not None else {}
    for key in ("sampled", "rejected_n", "rejected_w", "rejected_disconnected", "built"):
        tally.setdefault(key, 0)
    built = 0
    while built < num:
        tally["sampled"] += 1
        label, mul = groups[int(rng.integers(len(groups)))]
        order = int(mul.shape[0])
        p = int(rng.integers(p_range[0], p_range[1] + 1))
        q = int(rng.integers(q_range[0], q_range[1] + 1))
        if 2 * p * q * order > max_n:
            tally["rejected_n"] += 1
            continue

        def seed_elem():
            w = int(rng.integers(1, seed_terms + 1))
            return sorted(int(x) for x in rng.choice(order, size=w, replace=False))

        a = [seed_elem() for _ in range(p)]
        b = [seed_elem() for _ in range(q)]
        if all(len(s) == 1 for s in a + b):
            idx = int(rng.integers(p + q))
            (a + b)[idx][:] = sorted(int(x) for x in rng.choice(order, size=2, replace=False))

        def monomials():
            t = int(rng.integers(terms[0], terms[1] + 1))
            pool = [(u, v) for u in range(2 * p) for v in range(2 * q)]
            pick = rng.choice(len(pool), size=min(t, len(pool)), replace=False)
            return sorted(pool[i] for i in pick)

        A, B = monomials(), monomials()
        HX, HZ = build_bbga(mul, a, b, A, B)
        w = int(max(HX.sum(1).max(), HZ.sum(1).max()))
        if w > max_weight:
            tally["rejected_w"] += 1
            continue
        if not _tanner_connected(HX, HZ):
            tally["rejected_disconnected"] += 1
            continue
        tally["built"] += 1
        built += 1
        yield ({"family": "bbga", "group": label, "a": a, "b": b, "A": A, "B": B}, HX, HZ)


def sample_metacyclic(num, *, order_range=(60, 160), weight=4, seed=0):
    """Yield ``num`` random 2BGA candidates on metacyclic groups
    Z_n x| Z_k with r^k = 1 mod n (order n*k). This is the family line that
    produced the board's [[294,8,19]].

    Reach at the defaults: order <= 160 caps n at 320, and weight=4 caps the
    check weight at 8. See ``sample_bb`` on why the weight cap is the binding one.
    """
    rng = np.random.default_rng(seed)
    valid_params = [
        (n, k, r)
        for n in range(5, 60)
        for k in range(2, 20)
        if order_range[0] <= n * k <= order_range[1]
        for r in range(2, n)
        if pow(r, k, n) == 1
    ]
    for _ in range(num):
        if not valid_params:
            break
        n, k, r = valid_params[rng.choice(len(valid_params))]
        order = n * k
        mul, _elems = metacyclic(n, k, r)
        a = [int(x) for x in rng.choice(order, size=weight, replace=False)]
        b = [int(x) for x in rng.choice(order, size=weight, replace=False)]
        HX, HZ = build_2bga(mul, a, b)
        yield ({"family": "2bga-metacyclic", "n": int(n), "k_m": int(k), "r": int(r), "a": a, "b": b}, HX, HZ)


def _primitive_root(q):
    """A generator of (Z/qZ)* for prime q, or None."""
    for r in range(2, q):
        if all(pow(r, k, q) != 1 for k in range(1, q - 1)):
            return r
    return None


def sample_kasai_affine(num, *, q_range=(7, 19), weight=4, seed=0):
    """Yield ``num`` random generalized-bicycle candidates on affine groups
    Aff(F_q) for prime q (the structure of Kasai's affine-coset construction).
    Group order N = q(q-1), realized as the metacyclic group Z_q x| Z_{q-1}
    with a primitive root acting; block size n = 2N.

    Reach at the defaults: q <= 19 gives N <= 342 and so n <= 684, which is the
    only sampler here whose n reaches the band the efficiency frontier sits in.
    weight=4 still caps the check weight at 8, against a frontier that is at
    least 12 throughout, so raise ``weight`` to compete. See ``sample_bb``.
    """
    rng = np.random.default_rng(seed)
    affine_groups = []
    for q in range(q_range[0], q_range[1] + 1):
        if all(q % i for i in range(2, int(q**0.5) + 1)) and q > 1:
            r = _primitive_root(q)
            if r is not None:
                affine_groups.append((q, q - 1, r))
    for _ in range(num):
        if not affine_groups:
            break
        q, k, r = affine_groups[rng.choice(len(affine_groups))]
        order = q * k
        mul, _elems = metacyclic(q, k, r)
        a = [int(x) for x in rng.choice(order, size=weight, replace=False)]
        b = [int(x) for x in rng.choice(order, size=weight, replace=False)]
        HX, HZ = build_2bga(mul, a, b)
        yield ({"family": "2bga-affine", "q": int(q), "a": a, "b": b}, HX, HZ)


SAMPLERS = {
    "bb": "sample_bb",
    "cyclic-gb": "sample_cyclic_gb",
    "dihedral": "sample_dihedral",
    "bbga": "sample_bbga",
    "metacyclic": "sample_metacyclic",
    "kasai-affine": "sample_kasai_affine",
}


def _sampler_kwargs(text):
    """Parse ``--sampler-args``: a JSON object whose list values become tuples (ranges), or refuse it."""
    try:
        kwargs = json.loads(text or "{}")
    except json.JSONDecodeError as e:
        raise SystemExit(f"--sampler-args must be a JSON object: {e}")
    if not isinstance(kwargs, dict):
        raise SystemExit("--sampler-args must be a JSON object of keyword arguments for the sampler")
    return {key: (tuple(value) if isinstance(value, list) else value) for key, value in kwargs.items()}


def main(argv=None):
    """Sweep one sampler from the command line and print the survivors.

    The module used to run a fixed 300-candidate demo on import as a script,
    so a ``--help`` probe cost a 15-minute sweep (issue #7693). Now the
    sweep's size, depth, backend, workers, and deadline are arguments, and
    nothing runs without them.
    """
    import argparse
    import json

    ap = argparse.ArgumentParser(
        prog="search.py",
        description="Screen a sample of one code family: k, a randomized distance bound, and the board's prepass.",
    )
    ap.add_argument("--sampler", choices=sorted(SAMPLERS), required=True)
    ap.add_argument("--num", type=int, required=True, help="candidates to draw")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--min-k", type=int, default=1)
    ap.add_argument("--min-d", type=int, default=1)
    ap.add_argument("--trials", type=int, default=400, help="RIS trials per side; backend-specific units")
    ap.add_argument("--backend", choices=("numpy", "fast", "auto"), default="numpy")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--max-seconds", type=float, default=None, help="stop pulling candidates after this long")
    ap.add_argument("--board", choices=("flag", "drop", "none"), default="flag")
    ap.add_argument("--progress", type=int, default=50, help="print a line every N screened candidates (0 off)")
    ap.add_argument("--keep", type=int, default=None)
    ap.add_argument(
        "--sampler-args",
        default="{}",
        metavar="JSON",
        help="keyword arguments for the sampler as a JSON object, lists as ranges, e.g. "
        '\'{"weight": 5, "q_range": [11, 19]}\' (issue #7693: the reach warnings are about raising weight)',
    )
    ap.add_argument(
        "--dominated",
        choices=("flag", "drop", "none"),
        default="flag",
        help="records the board dominates at the screened d: flag them with dominated_by (default), drop them, or skip",
    )
    ap.add_argument(
        "--survivors-dir",
        default=None,
        metavar="DIR",
        help="write each survivor to DIR/<fingerprint>.json as it is admitted, with its supports and recipe",
    )
    ap.add_argument("--json", help="write the records and the audit tally here")
    a = ap.parse_args(argv)
    sampler = globals()[SAMPLERS[a.sampler]]
    kwargs = _sampler_kwargs(a.sampler_args)
    try:
        candidates = sampler(a.num, seed=a.seed, **kwargs)
    except TypeError as e:
        raise SystemExit(f"--sampler-args: {e}")
    audit = {}
    recs = screen(
        candidates,
        min_k=a.min_k,
        min_d=a.min_d,
        trials=a.trials,
        seed=a.seed,
        backend=a.backend,
        workers=a.workers,
        board=None if a.board == "none" else a.board,
        audit=audit,
        max_seconds=a.max_seconds,
        progress=a.progress,
        keep=a.keep,
        dominated=None if a.dominated == "none" else a.dominated,
        survivors_dir=a.survivors_dir,
    )
    import rebuild

    for r in recs:
        r["recipe"] = rebuild.recipe_of(r["spec"])
    flagged = sum(1 for r in recs if r.get("dominated_by"))
    print(
        f"screened {audit.get('screened', 0)} of {audit.get('candidates', 0)} drawn in {audit.get('seconds', 0)} s "
        f"({audit.get('stopped')}): {len(recs)} distinct codes with k >= {a.min_k}, d >= {a.min_d}"
        + (f"; {flagged} dominated by the board at the screened d" if flagged else "")
        + (
            f"; {audit['rejected_board_dominated']} dropped as dominated"
            if audit.get("rejected_board_dominated")
            else ""
        )
    )
    for r in recs[:10]:
        flag = f"  ~ {r['board_wl']}" if "board_wl" in r else ""
        flag += f"  dominated by {r['dominated_by'][0]}" if r.get("dominated_by") else ""
        print(f"  [[{r['n']},{r['k']},{r['d']}]]  eff={r['efficiency']:.3f}  {r['spec']}{flag}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"records": recs, "audit": audit, "args": vars(a)}, f, indent=1, default=str)
            f.write("\n")
        print(f"wrote {a.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
