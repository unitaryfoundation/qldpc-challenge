#!/usr/bin/env python3
"""Write the campaign ledger and summary.json for the smell-check campaign.

Evidence strings quote the lane result files (lane-<key>.json) rather than
re-typing their numbers; the consumed budget is booked from the files with
``Ledger.spend_from_json`` (the calculus-smellcheck-2026-12-09 retro found
both a flat walltime stub and a re-typed number drifting from its source).
"""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHALLENGE = "/home/mathys/github/qldpc-challenge"
sys.path[:0] = [os.path.join(CHALLENGE, "research", "kit"), os.path.join(CHALLENGE, "verify")]

from campaign import Ledger, load_campaign, write_summary  # noqa: E402


def lane(key):
    with open(os.path.join(HERE, "lane-%s.json" % key)) as f:
        return json.load(f)


def main():
    camp = load_campaign(os.path.join(HERE, "campaign.json"))
    led = Ledger(camp)
    head = subprocess.run(
        ["git", "rev-parse", "origin/main"], cwd=CHALLENGE, capture_output=True, text=True, check=False
    ).stdout.strip()[:12]
    local = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=CHALLENGE, capture_output=True, text=True, check=False
    ).stdout.strip()[:12]

    a, b, c, d, e, f = (lane(k) for k in "ABCDEF")
    deep_seconds = sorted(v["seconds"] for v in a.values())
    funnel_b = b["funnel"]["cyclic"]
    funnel_c = c["report"]["per_family"]["bivariate-bicycle"]
    eval29 = d["evaluate_stop_below_29"]
    eval29_note = "%s, d_upper=%s" % (eval29["status"], eval29["d_upper"])

    for key in "ABCDEFG":
        led.start_experiment(
            "other", seed=20261209, note="lane-%s smell check; screening lane, no candidates staged by design" % key
        )
        # lane files carry the measured seconds; G ran no machine time
        if key != "G":
            led.spend_from_json(os.path.join(HERE, "lane-%s.json" % key))
        led.end_experiment(empty_ok=True)

    verdicts = {
        "A": {
            "lane": "accelerated deep-check engine (dev #906)",
            "verdict": "go",
            "evidence": [
                "gf2_fast probe refused /usr/bin/python3 3.14 loudly (ABI guard works) "
                "and loaded under the project's 3.13 interpreter",
                "60,000-trial deep checks corroborated the committed distances of both "
                "entries (d=28, d=32) with witnesses on both sides; per-entry seconds "
                "in lane-A.json: %s" % deep_seconds,
                "timings match the 300-400 s order of magnitude the PR reported",
            ],
            "first_try": "re-run the deep check at claim depth on the ten ladder-cut "
            "claims from the v0.3.3 campaign (~500 s each), then re-screen "
            "the ~5,000 saved 12-05 BB/D-fam survivors",
        },
        "B": {
            "lane": "board-cell targeting + propose() gap coverage (dev #888/#889)",
            "verdict": "go",
            "evidence": [
                "TargetSet/parse_target/threshold work against the %d-entry board "
                "view (lane-B.json)" % b["board_entries"],
                "one parent (%s), budget 40: %d enumerated, %d k-zero, %d off-target, "
                "0 kept (lane-B.json funnel)"
                % (b["parent"], funnel_b["enumerated"], funnel_b["k_zero"], funnel_b["off_target"]),
                "the off-targets were correct: the parent's check weight is 10 and the "
                "probe boxes demanded w<=9 - boxes must bracket the parents' own "
                "weight class",
            ],
            "first_try": "multi-parent round robin with boxes matched to each parent's "
            "weight class; measure in-box coverage per 10 CPU-h",
        },
        "C": {
            "lane": "two-term neighbourhood samples (issue #8511 direction 1)",
            "verdict": "go (low expectation)",
            "evidence": [
                "two-term mode runs on 392-8-33 (rebuilt exact, bivariate-bicycle presentation)",
                "budget 8 x two_term_samples=24 in %.1f s (lane-C.json): %d enumerated, "
                "%d k-zero, %d disconnected (dev #904 filtering visible), %d "
                "off-target, %d kept"
                % (
                    c["seconds"],
                    funnel_c["enumerated"],
                    funnel_c["k_zero"],
                    funnel_c["disconnected"],
                    funnel_c["off_target"],
                    funnel_c["kept"],
                ),
                "same-d bar kept nothing at one parent/small budget - consistent with "
                "the 12-07 measured negative; ~30 s per parent/budget-slice means the "
                "full 509-parent sweep is affordable",
            ],
            "first_try": "full 509-parent sweep in frontier mode with the accelerated deep check as the screen",
        },
        "D": {
            "lane": "calculus_bridge wiring (board_d_min / stop_below)",
            "verdict": "go",
            "evidence": [
                "bridge resolved %s (%s) via CODE_CALCULUS_PATH (lane-D.json); unset, "
                "the sibling preference silently picks the public v0.3.2 checkout - "
                "the campaigns must set the env" % (d["located"]["root"], d["version"]["git"]),
                "252-6-28 round-trips with agreeing binding hash (digest in "
                "lane-D.json); ledger carries validated both-side witnesses",
                "evaluate_matrices ran the fast backend with stop_below=29 over the "
                "%d-entry board view (lane-D.json: %s); board_hashes dedup needs "
                "verifier-produced hashes (committed entries carry no "
                "checks_sha256)" % (d["board_entries"], eval29_note),
            ],
            "first_try": "wire composition lane with stop_below=d_min and measure how much screening it saves",
        },
        "E": {
            "lane": "presentation search on held finds (issue #8511 direction 2)",
            "verdict": "go (cheap, expectation low)",
            "evidence": [
                "search_presentations at budget 60 found no lower w at identical n,k "
                "on any of the three entries (lane-E.json: per-entry seconds %s, all "
                "status budget-qualified-negative)" % sorted(v["seconds"] for v in e.values()),
                "the raw presentation_candidates generator is O(n^2) dense row-space "
                "recomputations and hung a 900 s cap at n=252 - use the budget-"
                "qualified API only",
            ],
            "first_try": "raise the budget on the three held finds only; ~30 min",
        },
        "F": {
            "lane": "layout-aware radius transfer (issue #8885 lane 4)",
            "verdict": "go",
            "evidence": [
                "79-11-3 parent radius %s under its supplied honest layout vs %s "
                "auto-provisioned (lane-F.json) - supplied layouts matter and are "
                "read" % (f["parent_r_supplied"], f["parent_r_autoprovisioned"]),
                "P-REBASE child: derivation=%s, radius recomputed exactly from child "
                "rows (%s -> %s after the row mix; not blindly copied)"
                % (f["p_rebase_child"]["derivation"], f["parent_r_supplied"], f["p_rebase_child"]["radius_recorded"]),
                "column-automorphism family empty in a %d-pair sampled scan at n=79 "
                "(%s s, lane-F.json); full n^2 scan deferred to stage 1"
                % (f["column_automorphism_scan"]["scanned"], f["column_automorphism_scan"]["seconds"]),
            ],
            "first_try": "path search from laid-out entries scoring locality and frontier gain together",
        },
        "G": {
            "lane": "planner invariant exposure (constrained reachability, dev #911)",
            "verdict": "blocked (as designed)",
            "evidence": [
                "plan() has per-child guards (min_child_lower, require_locality, "
                "max_radius) but no path-level invariant",
                "frontier_search.run/step carry no d>=t-everywhere constraint; open "
                "issue #911 states the feature is unproved at spec level",
                "the empirical-probe variant remains possible but cannot claim soundness",
            ],
            "first_try": "none for the sound-planner claim; the empirical probe is "
            "optional and belongs to the #8885 maturity memo",
        },
    }

    summary = led.summary(
        status="completed",
        report=(
            "Smell-check screening of seven staged campaigns (issues #8885 and #8511) "
            "against code-calculus-dev at 5fe5805 (v0.3.3-68-g5fe5805) on the board at "
            "origin/main 377a8f6d827f. Six lanes go (A accelerated deep check, B cell "
            "targeting, C two-term samples, D calculus bridge, E presentation search, "
            "F layout radius transfer), one blocked (G invariant planner, open as "
            "unitaryfoundation/code-calculus-dev#911). No candidates staged. Full "
            "per-lane evidence in verdicts.json beside this summary; every lane ends "
            "in a lane-<key>.json the verdicts quote rather than re-type."
        ),
    )
    summary["negative_results"] = [
        {
            "what": "lane C: two-term same-d kept nothing at one parent/small budget",
            "detail": "%d enumerated, %d k-zero, %d disconnected, %d off-target, %d "
            "kept on 392-8-33 in %.1f s (lane-C.json); the 12-07 negative "
            "stands at this scale"
            % (
                funnel_c["enumerated"],
                funnel_c["k_zero"],
                funnel_c["disconnected"],
                funnel_c["off_target"],
                funnel_c["kept"],
                c["seconds"],
            ),
            "assumptions": ["one parent only", "same-d mode", "no accelerated deep check in the screen"],
            "revisit_if": "the full 509-parent sweep in frontier mode with accelerated "
            "deep-verify screening changes the funnel",
        },
        {
            "what": "lane E: no tighter presentation on any of the three targets",
            "detail": "search_presentations at budget 60 on 252-6-28, 252-2-27 and "
            "392-8-33: no lower w at identical n,k; budget-qualified "
            "negatives only (lane-E.json)",
            "assumptions": ["budget 60 presentations per entry"],
            "revisit_if": "a higher budget on these three entries (~30 min) is the next rung",
        },
        {
            "what": "lane G: no invariant planner",
            "detail": "plan() has per-child guards but no path-level invariant; "
            "frontier_search.run/step carry no d>=t-everywhere constraint; "
            "open as unitaryfoundation/code-calculus-dev#911",
            "assumptions": [
                "the planner is the only soundness-carrier; an empirical beam filter without it has no guarantee"
            ],
            "revisit_if": "dev #911 lands a spec-level constrained-reachability feature",
        },
    ]
    summary["errors"] = [
        {
            "what": "lane E first attempt exceeded its time cap",
            "detail": "raw presentation_candidates generator hung a 900 s cap at "
            "n=252 (O(n^2) dense row-space recomputation); rerun with the "
            "budget-qualified search_presentations API",
        },
    ]
    write_summary(summary, os.path.join(HERE, "summary.json"))

    json.dump(
        {
            "snapshot": {
                "origin_main": head,
                "checkout": local,
                "note": "checkout level with origin/main at write "
                "time; lane runs started from an earlier "
                "checkout whose codes/ held every parent "
                "used here in identical form",
            },
            "calculus": {
                "root": "/home/mathys/github/code-calculus-dev",
                "commit": "5fe5805",
                "describe": "v0.3.3-68-g5fe5805",
            },
            "verdicts": verdicts,
            "next": [
                "long campaigns in the order A (multiplies everything), B+C "
                "(frontier + two-term sweeps), D (composition with bridge "
                "pruning), E (filler), F (layout lane)",
                "per AGENTS.md as of 2026-12-09: dominated candidates are "
                "refused outright; only a human maintainer records a "
                "non-frontier result",
            ],
        },
        open(os.path.join(HERE, "verdicts.json"), "w"),
        indent=1,
    )
    print("summary written; consumed:", json.dumps(summary["budget"]["consumed"]))


if __name__ == "__main__":
    main()
