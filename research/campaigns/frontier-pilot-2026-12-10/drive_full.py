#!/usr/bin/env python3
"""Full-inventory board-advancing search: every source the stack has.

The configuration follows an assessment of the complete constructor
inventory at code-calculus-dev 5fe5805 (constructor_assessment.json beside
this script), against the measured history of the 2026-12-05 campaign, the
v0.3.3 campaign and this repository's smell checks. Everything that can
produce a connected CSS child runs, under one allocation:

- the greedy unary families (the highest measured gate-advance rate: 11/11),
- the compositional pair sources over a 60-factor library (A-PULLBACK
  79/93, A-PUSHOUT 26/48, E-GLUE 3/3, FactorSource 27/27 at the gate),
- both board neighbourhood sources (35% at the gate - the highest-variance
  lane, kept for its k-for-d trades at strong BB parents; two-term samples
  enabled here, untested at scale since #8511 direction 1),
- every constructor sampler and designed sampler, including the ones with
  measured empties (L-BRUHAT, L-CLIFFORD-IMAGE, L-MAPPING-CONE, PP-SCALE):
  their diagnostics() record why they produce nothing now, which is the
  assessment the empties were missing,
- A-QUOTIENT (its disconnected-child refusal landed in #904; yield unknown),
- the two-block lift source and the three designed samplers.

The UCB source allocation spends where reward accrues, so the assessment is
settled by measured yield inside one run rather than by hand. Confirmation
is the low-count RIS probe class (information_set_trials=60: the 12-05
greedy configuration; 2,000-trial and 8k-20k-trial confirmations both
measured 0/21 and 0/1567 on this board's parents), the accelerated deep
check (2.1M trials, calibrated 13/13 with zero missed witnesses) is the
deferred end-stage screen, and the candidate store keeps every evaluated
candidate.
"""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CHALLENGE = os.environ.get("QLDPC_CHALLENGE_DIR", os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
CALCULUS = os.environ.get("CODE_CALCULUS_PATH", "/home/mathys/github/code-calculus-dev")
sys.path[:0] = [CALCULUS, os.path.join(CHALLENGE, "research", "kit"), os.path.join(CHALLENGE, "verify")]

from coordination import save_lane  # noqa: E402
from machine.board import board_items, entry_axes  # noqa: E402
from machine.candidate_store import CandidateStore  # noqa: E402
from machine.challenge_gate import challenge_deep_verifier  # noqa: E402
from machine.composite_sources import (  # noqa: E402
    CliffordImageSource,
    GlueSource,
    PullbackSource,
    PushoutSource,
    QuotientSource,
)
from machine.constructor_samplers import SAMPLERS, ConstructorSource  # noqa: E402
from machine.designed_samplers import DESIGNED, TwoBlockLiftSource, designed_source  # noqa: E402
from machine.discovery_sources import FactorSource, UnarySource  # noqa: E402
from machine.frontier_search import FrontierSearch  # noqa: E402
from machine.intervals import DistanceLedger  # noqa: E402
from machine.neighbourhood_source import NeighbourhoodSource, load_parents  # noqa: E402
from machine.state import CodeState  # noqa: E402

TARGETS = [
    "n=240:340,k>=2,w<=10,d>=26",
    "n=340:420,k>=8,w<=8,d>=33",
    "n=420:560,k>=2,w<=10,d>=33",
    "n=180:560,k>=20,w<=12,d>=3",
]
MAX_PARENTS = 200
PARENT_W = 10
FACTOR_MAX_N = 40
FACTOR_LIMIT = 60
PRODUCT_MAX_N = 400
SIZES = range(40, 200, 2)
SECONDS = float(os.environ.get("FULL_SECONDS", "18000"))
TRIALS = 2_100_000
SEED = 20261210
TWO_TERM = 12


def load_seeds():
    boxes = []
    for spec in TARGETS:
        lo, hi = spec.split(",")[0][2:].split(":")
        boxes.append((int(lo), int(hi)))
    parents, board, factors, stabilizers = [], [], [], []
    for slug, entry in board_items(os.path.join(CHALLENGE, "codes")):
        ax = entry_axes(entry)
        if entry.get("code_type") == "stabilizer" and entry.get("n", 0) <= 150:
            stabilizers.append(entry)
            continue
        if ax is None:
            continue
        n, k, d, w = ax
        board.append(ax)
        if k < 1:
            continue
        if n <= FACTOR_MAX_N and len(factors) < FACTOR_LIMIT:
            state = CodeState.from_challenge(entry)
            ledger = DistanceLedger.from_challenge(state, entry)
            factors.append({"state": state, "ledger": ledger, "label": slug})
        if w <= PARENT_W and any(lo <= n <= hi for lo, hi in boxes):
            state = CodeState.from_challenge(entry)
            ledger = DistanceLedger.from_challenge(state, entry)
            parents.append({"state": state, "ledger": ledger, "label": slug, "point": ax})
            if len(parents) >= MAX_PARENTS:
                break
    return parents, board, factors, stabilizers


def build_sources(board, factors, stabilizers, parent_slugs):
    cells = {}
    # rebuild only the seeded parents for the neighbourhood sources (the
    # factory's full-frontier rebuild is what killed the first setup)
    nb_parents, rebuild = load_parents(os.path.join(CHALLENGE, "codes"), slugs=sorted(parent_slugs), use_gap=False)
    print(
        "neighbourhood parents rebuilt: %s"
        % json.dumps({k: v for k, v in rebuild.items() if isinstance(v, dict) and "rebuilt" in v}, default=str)[:200],
        flush=True,
    )
    sources = [
        NeighbourhoodSource(
            nb_parents,
            board,
            mode="frontier",
            name="neighbourhood",
            adopt_finds=True,
            two_term_samples=TWO_TERM,
            chunk=32,
        ),
        NeighbourhoodSource(
            nb_parents,
            board,
            mode="same-d",
            name="neighbourhood-same-d",
            adopt_finds=True,
            two_term_samples=TWO_TERM,
            chunk=32,
        ),
        UnarySource(max_n=560),
        FactorSource(factors, board, max_n=PRODUCT_MAX_N),
        PullbackSource(factors, max_n=PRODUCT_MAX_N),
        PushoutSource(factors, max_n=PRODUCT_MAX_N),
        GlueSource(factors, max_n=PRODUCT_MAX_N),
        QuotientSource(),
        CliffordImageSource(stabilizers),
        TwoBlockLiftSource(),
    ]
    for name in sorted(SAMPLERS):
        sources.append(ConstructorSource(name, SIZES, board, **cells))
    for name in sorted(DESIGNED):
        sources.append(designed_source(name, SIZES, board, **cells))
    return sources


def _rss():
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmRSS"):
                return line.split()[1] + " kB"
    return "?"


def main():
    parents, board, factors, stabilizers = load_seeds()
    print(
        "beam seeded with %d board parents, factor library %d, "
        "stabilizer entries %d" % (len(parents), len(factors), len(stabilizers)),
        flush=True,
    )
    deep = challenge_deep_verifier(CHALLENGE, trials=TRIALS, seed=SEED, engine="accelerated", timeout=1800)
    confirm = {"budget": 1, "max_weight": 1, "information_set_trials": 60, "information_set_seed": SEED}
    sources = build_sources(board, factors, stabilizers, [p["label"] for p in parents])
    print("rss after sources: %s" % _rss(), flush=True)
    print("sources (%d): %s" % (len(sources), ", ".join(s.name for s in sources)), flush=True)
    print("rss before FrontierSearch: %s" % _rss(), flush=True)
    search = FrontierSearch(
        board,
        sources,
        parents=parents,
        beam=12,
        patience=20,
        seed=SEED,
        # no target boxes: the 12-05 compositional children were refused as
        # off-target by every box weighting tried; the board-domination rule
        # over the full board is the objective instead (the 12-05 campaign
        # staged everything and let the gate decide)
        targets=None,
        confirm=confirm,
        deep_verifier=deep,
        deep_mode="deferred",
        lineage=True,
        store=CandidateStore(os.path.join(HERE, "candidates-full.jsonl"), run="seed-%d" % SEED),
    )
    print("rss after FrontierSearch: %s" % _rss(), flush=True)
    started = time.monotonic()
    # explicit round loop with per-round progress, so a slow source cannot
    # burn the budget invisibly (23 min passed with zero evaluations before
    # this was instrumented)
    progress = open(os.path.join(HERE, "progress-full.jsonl"), "a")
    end = started + SECONDS
    rounds = 0
    log = []
    while time.monotonic() < end and rounds < 4000:
        deadline = min(time.monotonic() + 180, end)
        record = search.step(24, deadline=deadline)
        if record is None:
            break
        rounds += 1
        slim = {k: v for k, v in record.items() if k in ("round", "sources", "elapsed_seconds")}
        slim["sources"] = {
            name: {x: s.get(x) for x in ("proposed", "promising", "stop_reason", "timed_out")}
            for name, s in (record.get("sources") or {}).items()
        }
        progress.write(json.dumps(slim, default=str)[:600] + chr(10))
        progress.flush()
        if rounds % 5 == 0:
            search.save_checkpoint(os.path.join(HERE, "checkpoint-full.pkl"), log=log)
    log = []
    report = search.report(log)
    search.save_checkpoint(os.path.join(HERE, "checkpoint-full.pkl"), log)
    pending = search.deep_check_pending()
    run_seconds = time.monotonic() - started
    rec = {
        "seconds": round(run_seconds, 1),
        "parents": len(parents),
        "deep_checked_pending": pending,
        "promising": len(report.get("promising") or []),
        "deep_refuted": len(report.get("deep_refuted") or []),
        "targets": report.get("targets"),
        "per_source": {
            k: {x: s.get(x) for x in ("proposed", "evaluated", "promising", "refuted", "stop_reason", "seconds")}
            for k, s in (report.get("sources") or {}).items()
        },
        "diagnostics": {
            k: s.get("diagnostics") for k, s in (report.get("sources") or {}).items() if s.get("diagnostics")
        },
    }
    print(json.dumps({k: rec[k] for k in ("parents", "deep_checked_pending", "promising", "deep_refuted")}), flush=True)
    for f in (report.get("promising") or [])[:30]:
        print(
            "find:", json.dumps({k: f.get(k) for k in ("point", "source", "d", "label")}, default=str)[:220], flush=True
        )
    with open(os.path.join(HERE, "report-full.json"), "w") as fh:
        json.dump(report, fh, indent=1, sort_keys=True, default=str)
    save_lane("full-report-summary", rec, directory=HERE)


if __name__ == "__main__":
    main()
