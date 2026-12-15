# easy-cert-layout-2026-12-10 — one laptop pass over the cheapest uncertified-and-layoutless band: 14 exact certificates filed, 3 layouts staged

## What was asked

Certify the distances of and find 2D layouts for the board entries that carry
neither, restricted to the band a 6-core laptop can close: queue band A
records, layoutless, no certificate on file, n <= 300, d <= 12 (21 entries,
selected from `research/certs/todo.json` regenerated on the day). Definition:
`research/campaigns/easy-cert-layout-2026-12-10/campaign.json`.

## What was spent

2.52 cpu_hours, 0.99 walltime_hours, 35 of the 400-candidate budget
(`summary.json`, `budget.consumed`); stopped by `planned_complete` with
3.48 cpu_hours unspent, after the user cut the certification phase's five
large entries mid-solve and the layout phase ran the full band.

## What ran

`manifest.json` in this folder records the snapshot (main at 458863004cf5,
dirty tree), the run contract (tlim 120 s per solve, entry-seconds 120), and
the worker counts (3 cert chunks, 2 layout chunks). Tools: tropidist at
github.com/Fanerst/tropidist b03ec2d4077f, kissat 4.0.4, drat-trim
(2e3b2dc0ecf938addbd779d42877b6ed69d9a985), the repo's own
`research/certs/certify_sweep.py` and `research/local2d/layout_sweep.py`.

## What was tried

- **Certification**, 21-entry band, tropidist+sat: 14 of 21 closed exact
  (5 proof_log, 9 tropidist solver level), 0 timeouts, 0 refutations; the 16
  attempt rows are appended to `research/certs/attempts.jsonl` and filed in
  PR #9924. Two entries (`107-33-7`, `221-68-6`) were refused by the sweep
  itself: their side values differ from the claimed d, so a certificate at d
  would not be honored. Five (`252-84-10`, `112-18-10`, `120-20-10`,
  `170-72-8`, `144-36-12`) were cut at the user's request while solving.
- **Layouts**, the same 21 entries at 120 s per entry: 3 accepted
  (`80-44-5-b`, `90-40-6`, `112-18-10`, all local-2d-bilayer at the fold
  stage, radius 6.40 to 6.71), 18 missed. The accepted layouts are staged in
  this folder at `out/layouts/out_lay_0/layouts/<slug>.json` with the
  layout-attached codes at `out/layouts/out_lay_0/codes/` (the stage/pr-body
  half of `research/local2d/layout_sweep.py` turns them into a layout PR).

## Survivors

No code candidates: this campaign produced evidence artefacts, not new codes.
The 14 certificates moved board entries from witnessed upper bounds to the
exact tier; the 3 staged layouts, if a human files them, move three entries
from unrestricted into local-2d-bilayer.

## Negative results

- 18 of 21 entries not placed at 120 s per entry: the band's larger entries
  (n >= 107) exceed the fold stage's wall clock. The 2026-11 board-wide sweep
  accepted at 600 s per entry, so this is a budget line, not a structural one.
- The two side-mismatch refusals are a data finding: `107-33-7` (X=10, Z=7,
  d=7) and `221-68-6` (X=6, Z=8, d=6) claim a d inconsistent with one side,
  and the certifier refuses to certify them until the entry is corrected.

## Follow-up

- The five cut entries are the next certification work at tlim >= 1200 s (the
  2026-11 board-wide run's depth); they remain at the queue's head region.
- The 18 unplaced entries are the cheapest test of the hinge/tri stages seeded
  from the fold's best embedding, before any new search is written.
- Fix the two side-inconsistent entries (a correction PR), then re-run the
  sweep on them.
- The band itself is now empty of the easy case: after this run the
  uncertified-and-layoutless set begins at n >= 107 with the five cut entries
  first. The next session should re-derive the band from a fresh
  `research/certs/todo.json` rather than reuse `out/band_slugs.json`.
