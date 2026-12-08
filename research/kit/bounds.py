"""bounds -- counting bounds on a claimed distance, as a screen both packaging paths share.

Every distance above the exact certifiers' reach is a witness-backed upper bound:
the witness proves the code has a logical of that weight, and a randomized search
failed to find a lighter one. A claim inflated by a shallow search passes the gate
and stays on the board until someone re-measures it. ``[[668,336,87]]`` and
``[[692,347,90]]`` were revised to 29 and 21 that way; the revised values sit near
the distance a random code of the same size and rate reaches, and the original
claims sat at 1.7 times it. A claimed distance can be held against what counting
allows before any search is spent, and this module does that.

Three numbers, from ``n``, ``k``, the claimed ``d`` and the code type alone:

* **Quantum Singleton** (Knill and Laflamme): every ``[[n,k,d]]`` code has
  ``n - k >= 2 (d - 1)``. It holds for every code, degenerate or not, so a claim
  past it is refuted outright: the true distance is lower than claimed. Nothing
  overrides it.
* **Quantum Hamming**: a nondegenerate ``[[n,k,d]]`` stabilizer code has
  ``sum_{j <= t} C(n, j) 3^j <= 2^(n - k)`` with ``t = floor((d - 1) / 2)``. A
  degenerate code is not bound by it in general (whether degenerate codes can
  beat it at all is open beyond small cases), so a claim past it is not refuted,
  but it needs a code more degenerate than any known one at that size. No board
  entry is past it.
* **Gilbert-Varshamov reference**: the distance counting guarantees a random
  code of that size and rate, the largest ``d`` with
  ``sum_{j < d} C(n, j) 3^j <= 2^(n - k)`` for a stabilizer code, and with
  ``sum_{j < d} C(n, j) <= 2^((n - k) / 2)`` for a CSS code (each of its two
  classical codes has redundancy ``(n - k) / 2``). It is not a bound: a
  structured code may beat it. But board codes have bounded check weight, and
  sparse codes usually land below random ones, so ``d / d_GV`` is a suspicion
  score. Below :data:`MIN_N` qubits the finite reference is too coarse to read
  (it gives 2 for most codes under 20 qubits) and those codes are in the exact
  certifiers' reach anyway, so the ratio is reported and not judged.

The levels, most serious first, as :func:`screen` returns them in ``status``:

``refuted``
    past Singleton. Refused by both packaging paths; no flag overrides it.
``implausible``
    past the nondegenerate Hamming bound, or a non-exact claim at
    ``n >= MIN_N`` with ``d / d_GV >= IMPLAUSIBLE_RATIO``. Refused unless
    ``--allow-implausible-distance`` (``allow_implausible_distance=True`` in
    ``promote.py``) files it anyway.
``suspect``
    a non-exact claim at ``n >= MIN_N`` with ``d / d_GV >= SUSPECT_RATIO``.
    Reported for a deeper re-measurement, never refused.
``ok``
    none of the above.

The ratios are set from the board's own history (``research/audits/bound_screen.py
backtest`` regenerates the numbers): of the 294 distance revisions filed by
2026-12-07, every one at ``n >= 100``, 18 original claims sat at or above 1.5
and 98 at or above 1.3, while of the 2,857 non-exact entries the board held at
``n >= 100`` that day none sat at or above 1.5 and 35 at or above 1.3.

The quantum linear-programming bound (Rains' shadow bound) is rigorous for
degenerate codes too and would turn the Hamming level into a refutation, but its
Krawtchouk coefficients reach ``3^n`` and it needs exact or high-precision
arithmetic at the board's sizes; it is not computed here.

Nothing here touches ``verify/`` or changes a verdict. The gate decides whether a
code passes; this decides whether its claimed distance is believable enough to be
filed without a deeper search.
"""

import math

RULE = "research/kit/bounds.py"
FLAG = "--allow-implausible-distance"
MIN_N = 100
SUSPECT_RATIO = 1.3
IMPLAUSIBLE_RATIO = 1.5
STATUSES = ("refuted", "implausible", "suspect", "ok")


def _is_css(code_type):
    return str(code_type or "CSS").upper() == "CSS"


def singleton_max_d(n, k):
    """Return the largest distance the quantum Singleton bound allows an ``[[n,k]]`` code."""
    return (n - k) // 2 + 1


def hamming_max_d(n, k):
    """Return the largest ``d`` a nondegenerate ``[[n,k,d]]`` stabilizer code may have.

    The largest radius ``t`` whose sphere ``sum_{j <= t} C(n, j) 3^j`` fits in
    ``2^(n - k)`` gives ``d <= 2 t + 2``.
    """
    cap = 1 << (n - k)
    total, j = 0, 0
    while j <= n:
        total += math.comb(n, j) * 3**j
        if total > cap:
            break
        j += 1
    return 2 * (j - 1) + 2


def gv_reference(n, k, code_type="CSS"):
    """Return the Gilbert-Varshamov distance of an ``[[n,k]]`` code of this type.

    The largest ``d`` whose ball of radius ``d - 1`` still fits under the
    counting bound: weights ``C(n, j) 3^j`` against ``2^(n - k)`` for a stabilizer
    code, and ``C(n, j)`` against ``2^((n - k) / 2)`` for each classical code of a
    CSS code (squared on both sides to stay in integers). Always at least 1.
    """
    css = _is_css(code_type)
    cap = 1 << (n - k)
    total, d = 0, 0
    while d < n:
        total += math.comb(n, d) * (1 if css else 3**d)
        if (total * total if css else total) > cap:
            break
        d += 1
    return max(1, d)


def screen(n, k, d, code_type="CSS", exact=False):
    """Return the bound record for a claimed ``[[n,k,d]]`` code.

    Keys: ``singleton_max_d``, ``hamming_max_d``, ``gv_d``, ``gv_ratio``
    (``d / gv_d``), the verdicts ``violates_singleton``, ``beyond_hamming``,
    ``judged`` (whether the ratio is read: a non-exact claim at ``n >= MIN_N``),
    and ``status``, one of :data:`STATUSES`.
    """
    n, k, d = int(n), int(k), int(d)
    if n < 1 or k < 1 or d < 1:
        raise ValueError(f"need n, k, d >= 1, got [[{n},{k},{d}]]")
    s_max = singleton_max_d(n, k)
    h_max = hamming_max_d(n, k)
    gv = gv_reference(n, k, code_type)
    ratio = d / gv
    judged = (not exact) and n >= MIN_N
    rec = {
        "n": n,
        "k": k,
        "d": d,
        "code_type": "CSS" if _is_css(code_type) else "stabilizer",
        "exact": bool(exact),
        "singleton_max_d": s_max,
        "hamming_max_d": h_max,
        "gv_d": gv,
        "gv_ratio": round(ratio, 3),
        "violates_singleton": d > s_max,
        "beyond_hamming": d > h_max,
        "judged": judged,
    }
    if rec["violates_singleton"]:
        status = "refuted"
    elif rec["beyond_hamming"] or (judged and ratio >= IMPLAUSIBLE_RATIO):
        status = "implausible"
    elif judged and ratio >= SUSPECT_RATIO:
        status = "suspect"
    else:
        status = "ok"
    rec["status"] = status
    return rec


def claim_of(doc):
    """Return ``(n, k, d, code_type, exact)`` for a code document, or None without a distance.

    ``exact`` is True when every basis the document records carries
    ``confidence: exact``.
    """
    dist = (doc or {}).get("distance") or {}
    n, k, d = doc.get("n"), doc.get("k"), dist.get("d")
    if not (n and k and d):
        return None
    confs = [v.get("confidence") for v in dist.values() if isinstance(v, dict)]
    exact = bool(confs) and all(c == "exact" for c in confs)
    return int(n), int(k), int(d), doc.get("code_type", "CSS"), exact


def screen_doc(doc):
    """Return :func:`screen` of a code document's claim, or None without a distance."""
    claim = claim_of(doc)
    return screen(*claim) if claim else None


def describe(rec):
    """Return a one-line summary of a bound record."""
    return (
        f"[[{rec['n']},{rec['k']},{rec['d']}]] {rec['code_type']}: Singleton allows d <= {rec['singleton_max_d']}, "
        f"nondegenerate Hamming d <= {rec['hamming_max_d']}, Gilbert-Varshamov reference d = {rec['gv_d']} "
        f"(claim is {rec['gv_ratio']}x it)"
    )


def _why(rec):
    if rec["beyond_hamming"]:
        return (
            "it is past the nondegenerate quantum Hamming bound, which only a code more "
            "degenerate than any known at this size could beat"
        )
    return (
        f"it is {rec['gv_ratio']}x the Gilbert-Varshamov reference (>= {IMPLAUSIBLE_RATIO}); every "
        f"board claim that high has been revised down, and no standing entry at n >= {MIN_N} is there"
    )


def blockers(rec, *, allowed=False, attach=""):
    """Return why the claim in ``rec`` cannot be packaged; empty means it can.

    ``refuted`` is always refused. ``implausible`` is refused unless
    ``allowed``. ``suspect`` is never refused; :func:`warnings` reports it.
    """
    if rec is None:
        return []
    if rec["status"] == "refuted":
        return [
            f"the claimed distance violates the quantum Singleton bound, which every code obeys, "
            f"so the true distance is lower than claimed: {describe(rec)}. Re-measure the distance "
            f"before filing; no flag overrides this"
        ]
    if rec["status"] == "implausible" and not allowed:
        tail = f"; {attach}" if attach else ""
        return [
            f"the claimed distance is implausible: {_why(rec)}. {describe(rec)}. A shallow search "
            f"is the likelier explanation, so re-measure it deeper "
            f"(research/audits/leader_audit.py) before filing ({RULE}){tail}"
        ]
    return []


def warnings(rec):
    """Return advisory lines for a claim that :func:`blockers` let through."""
    if rec is None:
        return []
    if rec["status"] == "implausible":
        return [f"filed with {FLAG} although {_why(rec)}: {describe(rec)}"]
    if rec["status"] == "suspect":
        return [
            f"the claimed distance is {rec['gv_ratio']}x the Gilbert-Varshamov reference "
            f"(>= {SUSPECT_RATIO}); a third of the board's distance revisions started at least "
            f"that high, so re-measure it at a deeper budget before relying on it: {describe(rec)}"
        ]
    return []
