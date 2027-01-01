"""frontier -- the board-advancing rule, as the refusal both packaging paths make.

AGENTS.md draws the line this module enforces. A candidate the gate passes is a
valid code: it verifies, a fresh refutation did not lower its distance, and it is
not already on the board. A valid code that no entry in its track cell dominates
on (n, k, d, w) is a board-advancing one. The gate answers the second question
as a label, ``gates.novelty.board_advancing`` with ``dominated_by`` naming the
entries, and never refuses on it, by design: ``passed`` certifies the code, not
its place on the board, and a dominated code is still worth recording.

The code-calculus greedy campaign of issue #5700 read the label as a pass
condition the other way round: it promoted every ``passed: true`` candidate and
filed dozens of dominated codes as frontier submissions. So the decision now
lives where the frontier claim gets written into a PR body, in the two packaging
paths. ``research/kit/promote.py`` reads the gate's own ``dominated_by``;
``./qldpc submit`` runs the verifier rather than the gate and computes the same
list from the board the site sees with :func:`dominators`. Both refuse a
dominated candidate with its dominators named, and a candidate at a point an
entry of its cell already holds with that entry named (issue #13536): together,
a candidate is refused when any entry of its cell is at least as good on all of
n, k, d and w. There is no opt-in: filing such a code as a non-frontier record
is a maintainer's decision, made outside these packaging paths. The one
exception is a code that advances the circuit tier's own frontier
(:func:`circuit_exemption`); a code that only smaller entries side by side match
also passes as the geometric-efficiency record of its cell (:func:`side_by_side`).
:func:`within_batch` is the same rule over the candidates
of one batch, for a driver that is about to open several PRs at once.

Rows are shaped like ``site/build.load_entries`` and ``cli/qldpc._entry_for``:
``n``, ``k``, ``d``, ``w``, ``code_type``, ``weight_class``, ``locality_class``,
and ``slug``. Nothing here touches ``verify/`` or changes a verdict.
"""

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
_VERIFY = os.path.join(_ROOT, "verify")
if _VERIFY not in sys.path:
    sys.path.insert(0, _VERIFY)

import check_frontier  # noqa: E402
from validate_candidate import _LOCAL_ORDER, _WEIGHT_ORDER  # noqa: E402

RULE = "AGENTS.md, The motto"


def weight_class(w):
    """Return the weight class of a code whose heaviest check touches ``w`` qubits.

    The verifier's thresholds (``verify/qldpc_verify.py``): weight-4 up to 4,
    weight-6 up to 6, weight-8 up to 8, and weight-9plus above that.
    """
    return "weight-4" if w <= 4 else "weight-6" if w <= 6 else "weight-8" if w <= 8 else "weight-9plus"


def describe(entry):
    """Return a row as the gate's novelty block describes an entry.

    ``[[n,k,d]] w=6 72-6-6.json``, the form ``verify/validate_candidate.py``
    writes into ``dominated_by``. A row with no slug or name (a batch candidate
    that is not on the board yet) is named by its parameters.
    """
    slug = entry.get("slug")
    if not slug:
        name = os.path.basename(str(entry.get("name") or "").split()[-1]) if entry.get("name") else ""
        slug = name[:-5] if name.endswith(".json") else name
    if not slug:
        slug = f"{entry['n']}-{entry['k']}-{entry['d']}"
    return f"[[{entry['n']},{entry['k']},{entry['d']}]] w={entry['w']} {slug}.json"


def in_cell(candidate, entry):
    """Return True when ``entry`` competes in the candidate's track cell.

    The gate's cell filter: the same board (CSS against CSS, stabilizer against
    stabilizer) and a weight class and a locality class each no looser than the
    candidate's. A w = 32 code is not a rival of a w = 8 candidate; a planar
    entry is a rival of an unrestricted candidate but not the reverse.
    """
    if entry.get("code_type", "CSS") != candidate.get("code_type", "CSS"):
        return False
    wc = _WEIGHT_ORDER.get(candidate.get("weight_class"), 9)
    lc = _LOCAL_ORDER.get(candidate.get("locality_class"), 9)
    return (
        _WEIGHT_ORDER.get(entry.get("weight_class"), 9) <= wc and _LOCAL_ORDER.get(entry.get("locality_class"), 9) <= lc
    )


def novelty(candidate, board):
    """Return the gate's novelty block for a candidate row over board rows.

    Section 4 of ``verify/validate_candidate.py``, mirrored field for field so
    a pre-filter and the gate cannot disagree (issue #7442):

    * ``dominated_by``: the entries in the candidate's cell that are no worse
      on every axis (n no larger, k no smaller, d no smaller, max check weight
      no larger) and strictly better on at least one, as `describe` names
      them. A tie on all four is not dominance, so it is reported under
      ``ties``. ``board_advancing`` is ``not dominated_by``, the gate's label.
    * ``beaten``: ``[descriptor, gains]`` for each entry the candidate is no
      worse than and strictly better on the axes ``gains`` lists;
      ``advances_by`` is the sorted union of those axes.
    * ``d_only_peers``: the beaten entries tied on n, k, and w, excluding d = 1
      placeholders; ``d_only_gain`` says the board yielded on nothing but d
      over such a peer (TRACKS.md keeps the two questions apart).
    * ``ties``: the entries in the candidate's cell at exactly its (n, k, d, w).
      They do not dominate it, but they hold the point, and the packaging
      paths refuse a second code there (:func:`blockers`, issue #13536).

    A row with no recorded weight cannot be compared and is skipped, as the
    peer-audit rule skips it. The candidate row carries ``n``, ``k``, ``d``,
    ``w``, ``code_type``, ``weight_class``, and ``locality_class``.
    """
    n, k, d, w = candidate["n"], candidate["k"], candidate["d"], candidate.get("w")
    dominated_by, beaten = [], []
    if w is not None:
        for b in board:
            if not in_cell(candidate, b) or b.get("w") is None:
                continue
            bw = b["w"]
            if (
                b["n"] <= n
                and b["k"] >= k
                and b["d"] >= d
                and bw <= w
                and (b["n"] < n or b["k"] > k or b["d"] > d or bw < w)
            ):
                dominated_by.append(describe(b))
                continue
            gains = [
                ax for ax, better in (("n", b["n"] > n), ("k", b["k"] < k), ("d", b["d"] < d), ("w", bw > w)) if better
            ]
            if gains and b["n"] >= n and b["k"] <= k and b["d"] <= d and bw >= w:
                beaten.append((b, gains))
    board_advancing = not dominated_by
    advances_by = sorted({ax for _, gains in beaten for ax in gains})
    d_only_peers = [describe(b) for b, gains in beaten if gains == ["d"] and b.get("d", 0) > 1]
    ties_list = ties(candidate, board)
    return {
        "cell": [candidate.get("weight_class"), candidate.get("locality_class")],
        "board": candidate.get("code_type", "CSS"),
        "board_advancing": board_advancing,
        "dominated_by": dominated_by,
        "advances_by": advances_by,
        "d_only_gain": bool(board_advancing and advances_by == ["d"] and d_only_peers),
        "d_only_peers": d_only_peers,
        "beaten": [[describe(b), gains] for b, gains in beaten],
        "ties": ties_list,
    }


def ties(candidate, board):
    """Return the entries in the candidate's cell at exactly its (n, k, d, w).

    They hold the point, so a second code there is refused (:func:`blockers`).
    An entry in a looser cell is not a tie: a laid-out code at the parameters
    of an unrestricted one is a record in the tighter cell. ``candidate`` is a
    row carrying n, k, d, w, code_type, weight_class, and locality_class;
    ``board`` is a list of such rows.
    """
    n, k, d, w = candidate["n"], candidate["k"], candidate["d"], candidate.get("w")
    if w is None:
        return []
    out = []
    for b in board:
        if not in_cell(candidate, b) or b.get("w") is None:
            continue
        if (b["n"], b["k"], b["d"], b.get("w")) == (n, k, d, w):
            out.append(describe(b))
    return out


def dominators(candidate, board):
    """Return the board entries that dominate the candidate, as the gate names them (`novelty`'s ``dominated_by``)."""
    return novelty(candidate, board)["dominated_by"]


_SMALL = {}  # root -> the smaller entries already read, for a batch


def side_by_side(candidate, board, root=None, d_circ=None):
    """Return the smaller entries that placed side by side match the candidate, as rows, or ().

    CI's own rule and code (``verify/check_frontier.py``; TRACKS.md, "Codes
    side by side"): only entries of the candidate's cell count, each at the
    distance a certificate proves. ``board`` is the rows the ties and the
    dominators are read from, so one board answers all three; only the proofs
    come from the files under ``root``. With ``d_circ``, only entries whose
    circuits reach it count.

    A candidate that sets the geometric-efficiency record of its cell is matched
    by nothing (TRACKS.md, same section). That needs ``g`` and ``proved`` in its
    row (:func:`geometric_fields`); a row without them is never exempt.
    """
    known = {b.get("slug"): b for b in board}
    if not known or any(candidate.get(key) is None for key in ("n", "k", "d", "w", "weight_class", "locality_class")):
        return ()
    root = root or _ROOT
    entries = _SMALL.setdefault(root, check_frontier.SmallEntries(root))
    pieces = tuple(entries.placement(candidate, d_circ=d_circ, known=known) or ())
    if pieces and d_circ is None and candidate.get("g") is not None:
        record, _why = entries.geometric_record({"slug": "candidate", **candidate}, known=known)
        if record:
            return ()
    return pieces


def geometric_fields(doc, root=None):
    """Return ``g`` and ``proved`` of a document, as CI reads them for a new entry.

    ``g`` is the geometric efficiency of its planar layout, or None, and
    ``proved`` the distance that ``certs/<n>-<k>-<d>.json`` under ``root`` proves.
    """
    if not doc.get("locality") or not (doc.get("distance") or {}).get("d"):
        return {"g": None, "proved": 1}
    slug = f"{doc['n']}-{doc['k']}-{doc['distance']['d']}"
    row = check_frontier.candidate_row(doc, slug, root or _ROOT)
    return {"g": row["g"], "proved": row["proved"]}


def blockers(dominated_by, board_advancing, ties=(), pieces=()):
    """Return why the candidate may not be packaged as a frontier submission.

    An empty list means it may. ``dominated_by`` and ``board_advancing`` are
    the gate's (``gates.novelty``) or :func:`dominators`'s reading, and
    ``ties`` is :func:`ties`'s and ``pieces`` is :func:`side_by_side`'s. A
    dominated code is always refused, so is a code at an occupied point, so is
    one that smaller entries match side by side, and so is a verdict that never answered the
    frontier question (no label at all).
    """
    doms, held = list(dominated_by or []), list(ties or [])
    if board_advancing is None and not doms:
        return [
            "the verdict carries no gates.novelty.board_advancing, so whether "
            "this code advances its cell was never decided; re-run "
            "verify/validate_candidate.py against the current board"
        ]
    if board_advancing is True and not doms:
        if not held and pieces:
            return [
                f"not board-advancing: it does no better than smaller entries of its track cell: "
                f"{check_frontier.describe_sum(pieces)}, with that distance proved (TRACKS.md, Codes side by side); "
                f"packaging refuses it and there is no opt-in"
            ]
        if not held:
            return []
        return [
            f"not board-advancing: its point (n, k, d, w) is already held in its track cell by "
            f"{', '.join(held)}. {RULE}: the board takes one code per point, so a different code "
            f"at the same parameters is refused, equivalent or not; packaging refuses it and there "
            f"is no opt-in. Keep the candidate staged with its witness: the point reopens if that "
            f"entry's distance is lowered"
        ]
    named = f"dominated in its track cell by {', '.join(doms)}" if doms else "the gate reports board_advancing: false"
    return [
        f"not board-advancing: {named}. {RULE}: a dominated code passes the "
        f"gate and is a non-frontier result, not submitted as a frontier code; "
        f"packaging refuses it and there is no opt-in"
    ]


def effective_d_circ(doc):
    """Return the circuit distance the site ranks a document by, or None without a circuit tier."""
    sides = ((doc.get("circuit") or {}).get("d_circ") or {}).values()
    return min((s["value"] for s in sides), default=None)


def _entry_d_circ(entry, codes_dir):
    """Return a board row's circuit distance, read from its file when the row does not carry it."""
    if "d_circ" in entry:
        return entry["d_circ"]
    try:
        with open(os.path.join(codes_dir, f"{entry['slug']}.json"), encoding="utf-8") as fh:
            return effective_d_circ(json.load(fh))
    except (KeyError, OSError, ValueError):
        return None


def circuit_exemption(candidate, board, d_circ, codes_dir=None, pieces=()):
    """Return ``(exempt, reason)``: whether a tied or dominated code advances the circuit frontier.

    The circuit tier ranks on (n, k, d_circ, w) (``site/site_rules.py``,
    ``circuit_frontier``), so a code the main frontier refuses can still be a
    record there. It is exempt when both hold:

    * every entry blocking it ships a circuit tier. An entry without one has
      no circuit distance to beat, and the contribution it lacks is circuits
      for that entry, not a second code at its point; without this condition
      attaching any circuit would reopen most occupied points.
    * no entry with a circuit tier is at least as good on all of n, k, d_circ
      and w, in any cell, since that frontier has no cells.

    ``d_circ`` is the candidate's effective circuit distance (None without
    circuits); passing its code distance asks whether an exemption is possible
    at all, since d_circ never exceeds d. ``pieces`` are the entries that hold
    it side by side, if any; they have to ship circuits as a blocking entry does,
    and no placement may reach ``d_circ``: side by side, entries have the least
    of their circuit distances.
    """
    codes_dir = codes_dir or os.path.join(_ROOT, "codes")
    if d_circ is None:
        return False, "it ships no circuit tier"
    for p in pieces:
        if _entry_d_circ(p, codes_dir) is None:
            return False, f"{describe(p)} ships no circuit tier; contribute circuits to that entry instead"
    rivals = side_by_side(candidate, board, os.path.dirname(os.path.abspath(codes_dir)), d_circ) if pieces else ()
    if rivals:
        theirs = min(_entry_d_circ(p, codes_dir) for p in rivals)
        return False, f"{check_frontier.describe_sum(rivals)}, have circuit distance {theirs} against its {d_circ}"
    n, k, d, w = (candidate[key] for key in ("n", "k", "d", "w"))
    better = [
        b
        for b in board
        if b.get("code_type", "CSS") == candidate.get("code_type", "CSS")
        and b.get("w") is not None
        and b["n"] <= n
        and b["k"] >= k
        and b["w"] <= w
        and b["d"] >= d_circ
    ]
    for b in better:
        theirs = _entry_d_circ(b, codes_dir)
        if theirs is None:
            if b["d"] >= d and in_cell(candidate, b):
                return False, f"{describe(b)} ships no circuit tier; contribute circuits to that entry instead"
        elif theirs >= d_circ:
            return False, f"{describe(b)} already has circuit distance {theirs} against its {d_circ}"
    return True, f"it advances the circuit frontier at d_circ = {d_circ}"


def within_batch(rows):
    """Return ``{index: [descriptors]}`` for each row another row of the batch dominates.

    The same rule as :func:`dominators`, with the batch standing in for the
    board, so a driver about to open one PR per survivor can drop the ones its
    own batch already beats (issue #5700, two PRs where one dominates the other
    make a frontier claim only one of them can keep). Rows that tie are not
    dropped here: the driver keeps the first of them. A row the board dominates is :func:`dominators`'s business.
    """
    out = {}
    for i, cand in enumerate(rows):
        others = [r for j, r in enumerate(rows) if j != i]
        doms = dominators(cand, others) if cand.get("w") is not None else []
        if doms:
            out[i] = doms
    return out
