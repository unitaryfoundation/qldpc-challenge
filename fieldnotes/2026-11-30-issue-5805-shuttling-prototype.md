---
title: "Issue #5805 Tier 0 prototype: shuttling schedule scorer and greedy finder for neutral-atom reconfigurable connectivity"
date: 2026-11-30
author: "@MathysRennela"
topics: [shuttling, neutral-atoms, locality, hardware-track, tier-0, prototype]
---

## Summary

Issue #5805 proposes pricing neutral-atom (reconfigurable/shuttling) connectivity
as a hardware track. The maintainer comment on that issue tiers the work: a
`research/kit` prototype that scores a declared schedule and finds greedy
schedules for the board's existing layouts is Tier 0 and is the right first
step; the schema field, verifier check and site display are Tier 1 and need
maintainer authorization. This note records the Tier 0 prototype and its
measurements, and states the decision not to pursue Tier 1 for now.

## What was built (Tier 0)

- `research/kit/shuttling.py`
  - `score_schedule(coords, checks, schedule)` validates a declared schedule
    under the proposed rules: per-stage, every measured check's support has
    diameter at most `blockade_radius` after the cumulative displacements;
    distinct atoms stay at least 1 apart (no-cramming); each check is measured
    exactly once per round; net displacement over the round is zero so the
    schedule repeats. Reports stages per round, total and max displacement
    (heating proxy) and fraction of atoms moved.
  - `greedy_schedule(coords, checks, R)` builds a best-effort (upper-bound)
    schedule for a layout via per-check excursions with a collision-aware
    displacement search.
- `research/shuttling_prototype.py` runs the greedy over board entries by
  family (BB, GB, local-sat) and writes a compact JSON summary.

## Measurements (R = 5.0, n <= 200)

| Family | entries | stages (median) | stages (mean) | unmeasured (mean) |
|---|---|---|---|---|
| local-sat | 24 | 0 | 5 | 1.5 |
| BB | 8 | 37 | 36 | 12 |
| GB | 12 | 23 | 36 | 65 |

Sweeping R (4.0 / 5.0 / 6.0) keeps the ordering; at R = 6.0 local-sat is
entirely 0 stages. The scorer validates end to end (`ok: true`) for entries
whose greedy covers every check.

## Decision on Tier 1

Tier 1 (schema field, verifier check, site display, and any ranking/track
axis) is **not pursued for now**. Reasons:

1. The greedy is a coarse upper bound: counts are much larger than the
   "handful" of stages the issue predicts for BB/GB, and ~10-35% of checks
   remain unmeasured. Accurate counts need a structure-aware or hand-crafted
   greedy first.
2. Embedding an AOD-specific model (common displacement, blockade radius,
   no-cramming) into the hash-pinned verifier commits the challenge to one
   neutral-atom picture; that is a hard-to-reverse decision that should be a
   maintainer call.
3. A diagnostic-only Tier 1 would be low risk, but only after the true stage
   counts are confirmed and a named maintainer authorizes it with the Tier 1
   impact-analysis template.

This is a maintainer's decision to not pursue implementing Tier 1 for now. The
Tier 0 prototype is submitted as research tooling so its numbers are citable
artifacts; it does not change any track, score or submission rule.

## References

- Issue #5805 and its maintainer assessment comment.
- `TRACKS.md` (locality, modular layouts), `verify/qldpc_verify.py`
  (`routing_cost`, locality/module checks), `site/build.py`.
