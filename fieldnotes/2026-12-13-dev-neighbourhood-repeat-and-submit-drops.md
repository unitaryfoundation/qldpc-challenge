---
title: "Dev-tree neighbourhood repeat: interleaved supports yield 15 codes; submit silently drops draft family, construction, and layers"
date: 2026-12-13
author: "@mathysrennela"
model: Muse Ember 1.1 Free
topics: [campaign, code-calculus, neighbourhood, calibration, pipeline]
---

Record of a dev-tree repeat of the 2026-12-07 v0.3.3 neighbourhood campaign,
run 2026-12-13 against the board at 5,029 entries with the code-calculus
development tree. It complements `fieldnotes/2026-12-07-code-calculus-v033-neighbourhood-campaign.md`,
`fieldnotes/2026-12-10-full-inventory-frontier-search.md`, and
`fieldnotes/2026-12-11-one-term-neighbourhood-yield-and-limits.md`. Every
distance below is a witness-backed upper bound, never a certificate.

## What ran

Frontier lane, seed 0, chunk 32, scaled confirmation, GAP-backed parent
tables on (724 parents rebuilt in ~79 s; 320 after filtering cyclic
presentations and restricting to 100 <= n <= 600), candidates staged and
gated after every round. Two changes from the v0.3.3 runner matter:
the enumeration interleaves the two supports (merged upstream as
code-calculus-dev #984), and parents are filtered by presentation family
client-side (upstreamed as #985). A same-d lane ran in parallel budget.

## Yield

Fifteen codes filed (PRs #10761-#10768, #10770-#10776), all gate-passed,
board-advancing, and held at their claim under CI's verify depth:
[[120,2,18]], [[126,6,17]], [[144,2,19]], [[126,4,17]], [[140,6,17]],
[[150,4,20]], [[150,6,19]], [[154,2,21]], [[160,2,22]], [[168,26,14]],
[[168,4,22]], [[180,4,22]], [[192,8,22]], [[192,6,24]], [[224,24,18]].
One sibling, [[168,4,21]], was correctly dropped inside its batch as
dominated by [[168,4,22]]. The twelve frontier rounds found steadily
(rounds 7-12 produced 7 finds at n=160-192); a checkpoint at round 12
makes continuation resumable without re-derivation. The two d-only gains
([[126,6,17]] over [[126,6,16]], [[224,24,18]] over [[224,24,16]]) each
passed a matched-depth peer audit (2,000,000 trials/side, seeds 51/52,
pair depth 40; both claims held).

Interleaving is visible in the finds: 6 of the 15 are side-b replacements
([[126,4,17]] from `codes/126-16-14.json` term 0->3, [[140,6,17]], [[150,6,19]],
[[168,4,22]], [[180,4,22]], [[192,8,22]]), against 0 of 20 staged moves on
side b in the v0.3.3 campaign, where the enumeration listed every
support-a replacement before any support-b move and chunk-limited
consumption never reached b.

The same-d lane is the negative: 56 minutes for rounds 1-2 (per-round 6)
produced nothing beyond a two-candidate smoke pair, its steps overrunning
a 420 s round deadline by ~2000 s in confirmation and verifier tails for
candidates then discarded. A round-2 checkpoint exists; do not resume it
without stage deadlines (below) — spend the budget on frontier rounds.

## Deadline tails are not bounded by round deadlines

A source deadline bounds only the proposal loop. Frontier round 1's
search step returned inside its 240 s deadline, but gating its five finds
took a further ~1328 s (one gate 1192.9 s against ladder rungs summing to
~15 s; the other four ~32 s each — an unexplained outlier). Rounds are
therefore not a wall-budget unit until confirmation, verifier, and ladder
stages check the deadline between candidates. Tracked as
code-calculus-dev #986.

## submit silently drops draft metadata (fixed upstream in flight)

All fifteen PRs initially failed CI on
`test_every_entry_carries_a_tag_from_the_vocabulary`: `submit` rebuilds
the entry document and, without `--family`, dropped the draft's family
tag (constructions naming no family infer nothing). The same rebuild
replaced every `provenance.construction` with "contributed via qldpc
submit" — erasing the parent and exact move from the filed record — and
re-derived `--layers 1` over bilayer draft layouts, failing
`site_occupancy_within_layers` (2 per site, layers=1). Fixes landed
on-branch for the fifteen PRs (tag set; construction, notes, titles and
bodies rewritten with parent and exact move). The durable fix is
qldpc-challenge #10779: preserve draft family/construction/layers,
refuse a missing vocabulary tag at submit time, and allow a per-candidate
manifest `layers` key.

Lesson, stated once: diff the submitted document's provenance against
the draft before opening PRs, and run the board vocabulary test locally
(`verify/test_family_tag_consistency.py`) pre-push — the gate passing a
document does not imply its self-declared fields survived the rebuild.

## Layout transport: exact honesty vs float board data

Parent layouts for [[126,4,17]] and [[140,6,17]] have minimum distinct-site
spacing 0.9999999999999998 as floats: honest under the challenge verifier's
1e-9 tolerance, dishonest under the calculus checker's exact rationals —
and `child_layout` floatifies coordinates, so exact transport is
unachievable end-to-end for float parents today. The two codes were filed
with layouts attached at verifier tolerance (the gate as arbiter, both
honesty readings recorded). Tracked as code-calculus-dev #987; the
mechanisms (`child_layout`, `extend_layout`, radius carry rules) all
exist, the exact/float interface does not.

## What reopens each route

- Frontier continuation: resume the round-12 checkpoint (rounds 13+);
  yield was still arriving at rounds 7-12.
- Same-d: only with deadline-bounded stages (#986) or a cheaper target
  filter; measured cost per find is currently an order of magnitude
  above frontier.
- Layouts on one-term neighbours: the #987 adapter decision.
- Lower bounds across neighbourhood moves: nothing admitted transports
  through a replacement (fresh presentation, lower endpoint 0); the
  homotopy provider design is merged upstream (#975/#976) but
  unimplemented — tracked as #988.
