"""validate_candidate -- the trusted gate an autoresearch agent must pass to claim a code.

This is the *conscience* of the autoresearch loop. An agent may explore freely and
write its own code, but every distance/quality CLAIM has to survive this gate, which
it must not be able to weaken.

It is deliberately THIN: the actual verification and refutation are the existing
verifier (``qldpc_verify.verify(doc, refute=True)`` already does schema + n/k/CSS +
witnesses AND the random-seed distance refutation in one call). This module adds only
what the agent needs on top: board deduplication, a novelty label, and a single
structured verdict with honest labels the skill can act on.

TRUST MODEL
-----------
1. This file depends ONLY on the trusted verifier stack in ``verify/``. It imports
   NOTHING from ``research/`` -- the agent's playground -- so an agent cannot soften
   the gate by editing its own kit; it would have to edit the trusted stack, whose
   hashes CI pins (see ``check_validator_integrity.py``).
2. Editing THIS file cannot be prevented on a machine the agent controls, so it is
   not the root of trust. The authoritative run is CI, executing this file from the
   protected ``main`` branch. A local run is a fast preview. Every verdict is stamped
   with this file's source hash (``validator.source_sha256``) so a verdict produced
   by a tampered local copy is detectable downstream.

The gate, per candidate (a schema-shaped submission ``doc``):
  verify   -- the real verifier passes (schema + n/k/CSS/weight + witnesses)
  refute   -- the verifier's own random-seed refutation finds nothing lighter than
              the claimed distance (an over-claim is caught here)
  dedup    -- not an exact duplicate of a board entry (WL-equivalent is flagged)
  novelty  -- LABEL only: does it advance its own primary-track cell? (literature
              novelty is out of scope here). A win whose only strict axis is d,
              over a board entry equal in n, k and w and not itself a d = 1
              placeholder, is also reported as ``d_only_gain`` together with
              ``d_only_peers``, the entries it beat. The label names those peers
              whenever the candidate beats one of them on d alone -- even if it
              gained on another axis over a different entry -- and tells you to
              re-measure at matched depth.

``passed`` is True iff the verifier accepts it (structure + witnesses), it is not
refuted, and it is not an exact board duplicate. Novelty is a label, not a pass
condition.
"""

import hashlib
import json
import os
import secrets
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)  # trusted verify/ only
import qldpc_verify

_REPO = os.path.dirname(_HERE)
_CODES = os.path.join(_REPO, "codes")

# nesting order (stricter -> looser); a code competes in its class and every looser one
_WEIGHT_ORDER = {"weight-4": 0, "weight-6": 1, "weight-8": 2, "weight-9plus": 3}
_LOCAL_ORDER = {"local-2d-single": 0, "local-2d-bilayer": 1, "unrestricted": 2}


def source_sha256():
    """SHA-256 of this validator's own source -- the provenance stamp CI checks."""
    with open(os.path.abspath(__file__), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


# Processes for the board read; gate_changed.py, a guarded script, sets 0 (one per CPU).
BOARD_JOBS = 1


def _board_entries():
    """Trusted read of the current board via verify/, memoized per board state
    (qldpc_verify.board_for_comparison) so validating many candidates in a
    session -- or the site build and the tests in the same process -- rescans
    once while codes/ is unchanged.
    """
    out = []
    for e in qldpc_verify.board_for_comparison(_CODES, jobs=BOARD_JOBS):
        doc, rep = e["doc"], e["report"]
        if doc is None or rep is None:
            continue  # a broken board file never blocks a candidate
        try:
            comp = rep.get("computed", {})
            ceq = rep.get("css_equivalent") or {}
            out.append(
                {
                    "name": os.path.basename(e["path"]),
                    "n": doc["n"],
                    "k": doc["k"],
                    "d": doc["distance"]["d"],
                    "code_type": doc.get("code_type", "CSS"),
                    "fingerprint": rep.get("fingerprint"),
                    "sig": rep.get("signature", {}).get("hash"),
                    # a stabilizer entry that is CSS up to local Hadamards also
                    # carries the fingerprints and signatures of that CSS code
                    "css_fingerprints": list(ceq.get("fingerprints") or []),
                    "css_sigs": list(ceq.get("signatures") or []),
                    "weight_class": comp.get("weight_class"),
                    "w": comp.get("max_check_weight"),
                    "locality_class": comp.get("locality_class"),
                    # carried so the novelty depth comparison never re-opens
                    # this entry's file (issue #8884, point 4)
                    "search_depth": search_depth(doc),
                }
            )
        except Exception:
            continue
    return out


# A claim searched this many times more shallowly than a peer it beats on an
# axis other than d alone is flagged (issues #8400, #8884).
DEPTH_FACTOR = 10


def search_depth(doc):
    """Return the samples the witness search behind ``doc``'s distance survived, or None.

    The least ``survived_samples`` over every side the distance block carries
    (X and Z, or the one P side); None when there is no side or any side
    records none. A claim of d rests on the search on every side not having
    found anything lighter than that side's value, so the side whose
    witness is heaviest still bounds the claim (issue #8884, point 2).
    """
    dist = (doc or {}).get("distance") or {}
    depths = []
    for side in ("X", "Z", "P"):
        block = dist.get(side)
        if isinstance(block, dict):
            wp = block.get("witness_provenance") or {}
            depths.append(wp.get("survived_samples") if isinstance(wp, dict) else None)
    if not depths or any(not isinstance(x, int) or isinstance(x, bool) for x in depths):
        return None
    return min(depths)


def depth_peer_rows(beaten):
    """Return ``(slug, search_depth, d)`` rows for the entries a depth comparison covers.

    ``beaten`` is ``[(entry, gains)]`` or ``[(entry, gains, description)]``:
    the entries the candidate dominates and the axes it strictly beats each
    on, as the novelty block computes them. An entry is covered when the
    candidate beats it on something other than d alone -- a tie on d with a
    gain elsewhere, or an exceeded d with a gain elsewhere (issue #8884,
    point 1). A d-only gain already owes the matched-depth peer audit, and a
    d = 1 entry is a placeholder, so neither is covered here. The entry
    carries its ``search_depth`` (``_board_entries`` computes it from the
    parsed document) and is named by slug, as ``qldpc submit`` names it.
    """
    rows = []
    for entry, gains, *_ in beaten:
        if gains == ["d"] or entry.get("d", 0) <= 1:
            continue
        name = str(entry.get("slug") or entry.get("name") or "")
        if name.endswith(".json"):
            name = name[: -len(".json")]
        rows.append((name, entry.get("search_depth"), entry.get("d")))
    return rows


def depth_comparison(candidate_depth, peers):
    """Set a claim's search depth beside that of the peers it beats (issues #8400, #8884).

    ``candidate_depth`` is the claim's own ``search_depth`` -- the one rule
    both the gate record and ``qldpc submit`` read, with no fallback to a
    run's trial budget (point 4). ``peers`` is ``depth_peer_rows``' output.
    None when there are no peers to compare with; a block with an empty peer
    list and ``peers_without_depth`` counting the peers left out when none of
    them records a depth, so "nothing was compared" is distinguishable from
    "no such peer" (point 3). A flag for the reviewer, never a refusal.
    Sample counts of different tools are not equivalent, so read it as an
    order of magnitude.
    """
    peers = list(peers)
    if not peers:
        return None
    with_depth = sorted((r for r in peers if r[1] is not None), key=lambda r: -r[1])
    return {
        "candidate_samples": candidate_depth,
        "peers": [{"entry": name, "survived_samples": depth, "d": peer_d} for name, depth, peer_d in with_depth[:3]],
        "peers_without_depth": len(peers) - len(with_depth),
        "factor": DEPTH_FACTOR,
        "shallow_relative_to_peer": bool(with_depth)
        and (candidate_depth is None or with_depth[0][1] > DEPTH_FACTOR * candidate_depth),
    }


def depth_sentence(comparison):
    """Return the one-line reading of a depth_comparison result."""
    mine = comparison["candidate_samples"]
    without = comparison.get("peers_without_depth", 0)
    claim = "has no recorded depth" if mine is None else f"{mine:,} samples"
    if not comparison["peers"]:
        return (
            f"search depth beside dominated peers: this claim {claim}; "
            f"no peer records a depth ({without} peer(s) left out), so nothing was compared"
        )
    peers = ", ".join(
        f"{p['entry']}" + (f" (d={p['d']})" if p.get("d") is not None else "") + f" {p['survived_samples']:,}"
        for p in comparison["peers"]
    )
    line = f"search depth beside dominated peers: this claim {claim}; peers (samples survived): {peers}"
    if without:
        line += f"; {without} peer(s) record no depth and are left out"
    if comparison["shallow_relative_to_peer"]:
        line += f" -- shallow relative to peer (more than {comparison['factor']}x); search deeper before relying on d"
    return line


def _identity_sets(rep):
    """Return the (fingerprints, signatures) under which a verified code is recognized.

    Its own, plus those of the CSS code it maps to under local Hadamards when
    the verifier found one (report["css_equivalent"]).
    """
    ceq = rep.get("css_equivalent") or {}
    fps = {rep.get("fingerprint")} | set(ceq.get("fingerprints") or [])
    sigs = {rep.get("signature", {}).get("hash")} | set(ceq.get("signatures") or [])
    return fps - {None}, sigs - {None}


def validate_candidate(doc, *, seed=None, refute=True, renamed=None):
    """Run the trusted gate on a candidate submission ``doc``.

    ``refute`` defaults to True and preserves the full candidate-gate behavior.
    Trusted callers that already ran the independent distance gate may set it to
    False to obtain the structural, deduplication, and frontier verdict without
    repeating the expensive random search. ``renamed`` is passed to the verifier
    (``qldpc_verify.verify``): the entries the change under test renames, which
    only ``gate_changed.py`` supplies.

    Returns a structured verdict (JSON-serializable). ``passed`` is the honest bottom
    line; ``gates`` is the evidence for each check; ``labels`` are the human-facing
    tags an agent should surface with the candidate.
    """
    if seed is None:
        seed = secrets.randbelow(2**31)  # refutation is non-deterministic by design
    claimed_d = int(doc["distance"]["d"]) if "distance" in doc else None

    verdict = {
        "passed": False,
        "candidate": {"n": doc.get("n"), "k": doc.get("k"), "d": claimed_d, "family": doc.get("family")},
        "gates": {},
        "labels": [],
        "validator": {"source_sha256": source_sha256(), "seed": seed},
    }
    g = verdict["gates"]

    # 1+2. VERIFY + REFUTE -- the normal path does schema/n/k/CSS/weight/witnesses
    #      and the random-seed distance refutation in one call. Receipt generation
    #      can reuse the structural portion after gate_changed.py has already run.
    rep = qldpc_verify.verify(doc, refute=refute, seed=seed, renamed=renamed)
    checks = rep["checks"]
    nd = next((c for c in checks if c["check"] == "distance_not_refuted"), None)
    refuted = nd is not None and not nd["ok"]
    structural_fail = [c["check"] for c in checks if not c["ok"] and c["check"] != "distance_not_refuted"]
    verify_ok = not structural_fail
    comp = rep.get("computed", {})
    wc, lc = comp.get("weight_class"), comp.get("locality_class")
    verdict["candidate"]["weight_class"] = wc
    verdict["candidate"]["locality_class"] = lc
    # per-side distance intervals (issue #6812): what the witnesses and the
    # refuter established, for parent selection and post-swap checks
    verdict["candidate"]["sector_distances"] = comp.get("sector_distances")
    verdict["candidate"]["fingerprint"] = rep.get("fingerprint")
    verdict["candidate"]["signature"] = rep.get("signature", {}).get("hash")

    g["verify"] = {"ok": verify_ok, "failed_checks": structural_fail, "weight_class": wc, "locality_class": lc}
    if not verify_ok:
        verdict["labels"].append("invalid: verifier rejected")
        return verdict  # nothing else is meaningful if it doesn't verify

    min_d_ok = claimed_d is None or claimed_d >= 2
    g["min_distance"] = {"ok": min_d_ok, "min_d": 2, "d": claimed_d}
    if not min_d_ok:
        verdict["labels"].append(f"rejected: d = {claimed_d} codes are excluded from new submissions (d >= 2 required)")

    g["refute"] = {
        "refuted": refuted,
        "seed": seed,
        "detail": nd["detail"] if nd else "no distance witnesses to refute",
    }
    if refuted:
        verdict["labels"].append(f"refuted (over-claimed distance): {nd['detail']}")

    # 3. DEDUP -- compare against the board by exact fingerprint and WL signature,
    #    both already computed by the verifier above. A CSS candidate is also
    #    compared through its local-Hadamard images (and a CSS board entry
    #    through its own), so a Hadamard-relabeled copy of a board entry is
    #    marked a duplicate of it rather than admitted as a new code. A
    #    stabilizer candidate that is CSS up to local Cliffords never gets
    #    here: the verifier rejects it with its CSS image spelled out. The
    #    CSS and stabilizer boards are separate, so this is the
    #    ONE place the two types meet, and only to recognize the same code.
    cand_fp = rep.get("fingerprint")
    cand_fps, cand_sigs = _identity_sets(rep)
    board = _board_entries()

    def fps_of(b):
        return {b["fingerprint"]} | set(b.get("css_fingerprints") or [])

    def sigs_of(b):
        return {b["sig"]} | set(b.get("css_sigs") or [])

    exact_dup = next((b["name"] for b in board if cand_fps & fps_of(b)), None)
    wl_equiv = next((b["name"] for b in board if cand_sigs & sigs_of(b) and not (cand_fps & fps_of(b))), None)
    g["dedup"] = {"exact_duplicate_of": exact_dup, "wl_equivalent_of": wl_equiv}
    via_hadamard = exact_dup is not None and not any(
        b["fingerprint"] == cand_fp for b in board if b["name"] == exact_dup
    )
    if exact_dup and via_hadamard:
        g["dedup"]["local_clifford"] = "hadamard"
        hq = rep.get("css_equivalent", {}).get("hadamard_qubits")
        verdict["labels"].append(
            f"duplicate: identical to board entry {exact_dup} up to a Hadamard "
            + (f"on {len(hq)} qubit(s)" if hq is not None else "on some qubits (an X/Z swap of a component)")
        )
    elif exact_dup:
        # A candidate with the same matrices but a strictly LOWER claimed
        # distance is not someone filing the same code twice; it is a distance
        # revision that arrived at the wrong door. Revisions are corrections to
        # the existing entry, filed as a rename with the lowered claim and the
        # new witness, and gate_changed.classify_diff has a `tightening` class
        # for exactly that shape. Saying so costs nothing and is the difference
        # between a submitter re-deriving the rule and discarding the work
        # (issue #2583).
        prior = next((b.get("d") for b in board if b["name"] == exact_dup), None)
        if prior is not None and claimed_d is not None and claimed_d < prior:
            verdict["labels"].append(
                f"distance revision, not a duplicate: same checks as board "
                f"entry {exact_dup}, which claims d = {prior}, against this "
                f"candidate's d = {claimed_d}. File it as a correction to that "
                f"entry (rename it to the new [[n,k,d]] and carry the witness), "
                f"not as a new submission; this path only accepts new codes"
            )
            g["dedup"]["revision_of"] = exact_dup
        else:
            verdict["labels"].append(f"duplicate: identical to board entry {exact_dup}")
    elif wl_equiv:
        verdict["labels"].append(f"possibly equivalent (same WL signature) to {wl_equiv}")

    # 4. NOVELTY (label only) -- non-dominated within the candidate's own track cell?
    #
    # The comparison is over all four axes (n lower, k higher, d higher, w
    # lower), matching TRACKS.md and site/build.py:pareto. Weight enters twice
    # and the two roles are distinct: the weight CLASS selects which cell a
    # code competes in, and the raw max check weight is a ranking axis inside
    # it. Comparing on class alone treated a w = 32 code as dominating a w = 7
    # one whenever n, k and d allowed, which the site's own frontier does not,
    # so a code could be labelled "not board-advancing" while
    # starring on the rendered board.
    #
    # The code type is a third cell dimension: a stabilizer
    # code is compared only with stabilizer codes and a CSS code only with
    # CSS codes, so neither board's entries can dominate the other's.
    n, k, d = doc["n"], doc["k"], claimed_d
    w = comp.get("max_check_weight")
    code_type = doc.get("code_type", "CSS")
    dominators = []
    dominated = []  # (board entry, axes where the candidate is strictly better)
    for b in board:
        # a board code shares the candidate's cell iff it is on the same
        # board and stricter-or-equal on both axes
        if (
            b.get("code_type", "CSS") == code_type
            and _WEIGHT_ORDER.get(b["weight_class"], 9) <= _WEIGHT_ORDER.get(wc, 9)
            and _LOCAL_ORDER.get(b["locality_class"], 9) <= _LOCAL_ORDER.get(lc, 9)
        ):
            bw = b.get("w")
            if bw is None:  # pre-fix cache entry; skip the w axis
                bw = w
            if (
                b["n"] <= n
                and b["k"] >= k
                and b["d"] >= d
                and bw <= w
                and (b["n"] < n or b["k"] > k or b["d"] > d or bw < w)
            ):
                dominators.append(f"[[{b['n']},{b['k']},{b['d']}]] w={bw} {b['name']}")
                continue
            gains = [
                ax for ax, better in (("n", b["n"] > n), ("k", b["k"] < k), ("d", b["d"] < d), ("w", bw > w)) if better
            ]
            if gains and b["n"] >= n and b["k"] <= k and b["d"] <= d and bw >= w:
                dominated.append((b, gains, f"[[{b['n']},{b['k']},{b['d']}]] w={bw} {b['name']}"))
    # Novelty against a board that already contains this exact code is not a
    # well-posed question, so say which condition fired rather than reporting a
    # verdict that was never reached. Validating a file already sitting in
    # codes/ compares it with itself, and the old label ("does not advance its
    # board cell", with an empty dominator list) reads as a rejection on
    # merit -- which cost a real submission that was in fact board-advancing.
    board_advancing = None if exact_dup else not dominators
    # Which axes does the candidate beat the board on? A construction fixes n, k
    # and w, so the only axis left to gain on is d -- and d is a witness-backed
    # upper bound, so it is the axis most likely to be too high. Two questions,
    # deliberately kept apart: does the board yield on nothing but d
    # (d_only_gain, true only when every strict axis is d), and is any single
    # entry beaten on nothing but d (d_only_peers). The second one drives the
    # label, because the win over THAT entry is suspect even when the candidate
    # legitimately gained on another axis over some third entry -- the label is
    # where the instruction to re-measure lives, so it must not go quiet just
    # because the candidate is also good somewhere else.
    advances_by = sorted({ax for _, gains, _ in dominated for ax in gains})
    # A d = 1 code is a placeholder, not a real distance claim: beating one
    # on d alone is not the suspect (inflated-bound) pattern, so it is not a
    # d-only peer and does not by itself make the gain d-only.
    d_only_peers = [desc for b, gains, desc in dominated if gains == ["d"] and b.get("d", 0) > 1]
    d_only_gain = bool(board_advancing) and advances_by == ["d"] and bool(d_only_peers)
    g["novelty"] = {
        "cell": [wc, lc],
        "board": code_type,
        "board_advancing": board_advancing,
        "dominated_by": dominators,
        "advances_by": advances_by,
        "d_only_gain": d_only_gain,
        "d_only_peers": d_only_peers,
        "literature_novelty": "unverified",
    }
    comparison = None
    if board_advancing and d > 1:
        # every dominated peer beaten on more than d alone, at an equal or a
        # lower d (issue #8884, point 1); depths ride on the board entries
        # _board_entries already parsed, so no peer file is re-opened here
        comparison = depth_comparison(search_depth(doc), depth_peer_rows(dominated))
    if comparison:
        g["novelty"]["search_depth"] = comparison
        if comparison["shallow_relative_to_peer"]:
            verdict["labels"].append(depth_sentence(comparison))
    # the CSS board is the unqualified one, so only a non-CSS candidate
    # names its board in the label
    kind = "" if code_type == "CSS" else f" {code_type}"
    if exact_dup:
        verdict["labels"].append(f"novelty not assessed: this code is already on the board as {exact_dup}")
    elif board_advancing and d_only_peers:
        peers = ", ".join(d_only_peers)
        if d_only_gain:
            verdict["labels"].append(
                f"advances the {wc} x {lc}{kind} board ONLY on d "
                f"over {peers}: "
                "distance is the suspect axis; re-measure the peer and this "
                "candidate at matched depth "
                "(research/audits/leader_audit.py pair) before submitting; "
                "a caution, not a rejection"
            )
        else:
            verdict["labels"].append(
                f"advances the {wc} x {lc}{kind} board on "
                f"{', '.join(advances_by)}; "
                f"its gain over {peers} is d-only: distance is the suspect "
                "axis; re-measure the peer and this candidate at matched depth "
                "(research/audits/leader_audit.py pair) before submitting; "
                "a caution, not a rejection"
            )
    elif board_advancing:
        verdict["labels"].append(f"advances the {wc} x {lc}{kind} board")
    else:
        more = len(dominators) - 1
        tail = f" and {more} more" if more else ""
        verdict["labels"].append(
            f"not board-advancing{kind}: dominated by {dominators[0]}{tail}; recorded as a non-frontier result"
        )
    verdict["labels"].append("literature novelty UNVERIFIED")

    verdict["passed"] = bool(verify_ok and min_d_ok and not refuted and not exact_dup)
    return verdict


def main(argv):
    if not argv:
        print("usage: python verify/validate_candidate.py <submission.json>")
        return 2
    doc = json.load(open(argv[0]))
    verdict = validate_candidate(doc)
    print(json.dumps(verdict, indent=2))
    return 0 if verdict["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
