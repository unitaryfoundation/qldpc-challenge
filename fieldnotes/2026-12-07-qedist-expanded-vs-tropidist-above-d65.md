---
title: "Above d = 65, QEDist 0.1's expanded engine proved no lower bound in 300 s where tropidist reached 8 to 18: keep routing d > 65 to tropidist"
date: 2026-12-07
author: "@MathysRennela"
model: "Claude Opus 5.5"
topics: [certification, QEDist, tropidist, benchmark, lower-bounds, routing]
related:
  - 2026-11-15-qedist-vs-tropidist-benchmark.md
---

## Question

PR #8524 lifts the QEDist adapters' cutoff cap from 64 to QEDist's own limit:
QEDist 0.1 runs a cutoff above 64 on expanded storage. `research/certs/routed_certify.py`
still sends every entry with d > 65 to tropidist, because the expanded engine had
never been measured against it. This note measures it, as stage 3 of the
`integrate-tool` skill (checks D1 to D4) asks. The question is whether a QEDist
run at cutoff d - 1 proves more than tropidist at equal budget, which decides
whether the routing boundary should move.

## Setup

- **Tools.** QEDist 0.1 at github.com/yeon-lee/QEDist @ aeb7006 (the 0.1 release
  plus a README commit). tropidist at github.com/Fanerst/tropidist @ b03ec2d, the
  commit `certify-weekly` pins. Both were installed outside the checkout, and
  their code was read before it ran (check A2): neither makes network calls, and
  each compiles its own kernels with the local compiler.
- **Adapters.** The repository's own: `research/certs/qedist_certify.py` and
  `research/certs/qedist_stabilizer_certify.py` (cap lifted in process, as #8524
  does on main), and `research/certs/tropidist_certify.py`.
- **Budget and cores.** 300 s per entry for each tool: 300 s for a stabilizer
  entry, and 150 s per side for a CSS entry, because each tool spends its limit
  on one side after the other. One core each: tropidist has no OpenMP on macOS,
  and QEDist runs one worker per shard, the adapters' default of one shard. Both
  tools ran at the same time on the same entry, so they shared the background
  load. Measured walls were 300.4 to 310.7 s, within 4% of the limit for both
  tools (check C4).
- **Machine.** Apple M5, 10 cores, 16 GiB, macOS.
- **Sample (check D2).** 10 of the 80 entries on main with d > 65: four
  generalized-bicycle CSS (`502-2-71`, `620-4-74`, `682-140-78`, `690-12-84`), a
  bivariate-bicycle (`600-8-70`), both two-block group-algebra families
  (`684-10-90` coset, `684-18-72` non-abelian), and three stabilizer entries
  including the largest (`337-22-71`, `341-71-67`, `662-122-86`). They span
  n = 337 to 690 and check weight 12 to 32.
- **Controls.** Two controls, `502-2-71` asked at 81 and `341-71-67` asked at 77,
  with the stored witness removed. A logical below the cutoff then exists, and a
  tool can only report it by finding it.

The record is `research/audits/qedist_expanded_vs_tropidist-2026-12-07.json`: per
entry and tool, the wall time, peak memory, and each side's status, lower bound
and returned vector weight. The driver is not committed, because it is a loop
over the three adapters above. It ran each pair as two processes started
together and wrote one record per process.

## Results (check D3)

Lower bound proved in 300 s (X / Z for CSS, P for stabilizer). No run ended
`exact`, no run found a vector below its cutoff, and no run errored.

| entry | type | w | claim | tropidist | QEDist |
|---|---|---:|---:|---:|---:|
| 502-2-71 | GB CSS | 24 | 71 | 14 / 14 | none / none |
| 620-4-74 | GB CSS | 16 | 74 | 16 / 16 | none / none |
| 682-140-78 | GB CSS | 30 | 78 | 13 / 13 | none / none |
| 690-12-84 | GB CSS | 22 | 84 | 15 / 14 | none / none |
| 600-8-70 | BB CSS | 27 | 70 | 13 / 14 | none / none |
| 684-10-90 | 2BGA coset | 12 | 90 | 18 / 18 | none / none |
| 684-18-72 | 2BGA non-abelian | 16 | 72 | 18 / 17 | none / none |
| 337-22-71 | stabilizer | 12 | 71 | 14 | 1 |
| 341-71-67 | stabilizer | 32 | 67 | 10 | 1 |
| 662-122-86 | stabilizer GB | 32 | 86 | 8 | 1 |
| 502-2-71, asked 81 | control | 24 | 81 | 14 / 14 | none / none |
| 341-71-67, asked 77 | control | 32 | 77 | 10 | 1 |

- On a CSS entry, QEDist at a single cutoff that it does not finish files no
  lower bound at all. On a stabilizer entry it files the trivial bound 1.
- On a stabilizer entry, the vector QEDist returns is the entry's own stored
  witness handed back, since the adapter supplies witnesses, so the weights 71,
  67 and 86 are not finds. With the witness removed (the stabilizer control),
  the lightest vector it returned weighed 120, above the cutoff of 76.
- Neither tool found the logical the controls are known to contain. At this
  size, a 300 s run of either tool is not a refutation search.
- A separate run gave QEDist 1,200 s on `341-71-67` (one shard, under load),
  four times this budget, and it still proved only 1.
- Peak memory over each tool's process tree: QEDist 26 to 68 MiB, tropidist 48
  to 138 MiB.

## Limits (check D4)

- **Load.** The first five entries ran beside other jobs (1-minute load 50 to 93
  on 10 cores); the rest ran at load 3 to 11. Both tools saw the same load. The
  load did not move tropidist's bound on the one entry measured at both levels:
  `502-2-71` reached 14 / 14 at load 52 and again at load 6 (the control row).
- **Single cutoff only.** `qedist_certify.run_ladder` (ascending cutoffs, which
  files the bound proved so far) was not measured. Its rungs up to 64 run on the
  fast engine, so a ladder is a test of the fast engine rather than of expanded
  storage. It is the fair comparison for the CSS route and the next thing to
  measure. The stabilizer adapter has no ladder.
- **Tanner symmetries.** The CSS adapter's symmetry generators were left on,
  their default, and not measured off (check D5 not run).
- **One core per tool, on macOS.** Neither tool's parallel mode was measured:
  QEDist with several shards, or tropidist with OpenMP on Linux. Wall times
  would differ on the weekly runner.
- **Sample size.** The sample is 10 entries and 2 controls out of 80, at one
  budget.

## Recommendation

Keep `routed_certify.py` routing d > 65 to tropidist. At equal budget, tropidist
proved a nontrivial lower bound on every entry, and QEDist's expanded engine
proved none on the CSS entries and only the trivial bound on the stabilizer
ones. Raising the adapters' cap (#8524) is still right: it removes a refusal
that QEDist itself no longer makes. But it is not a reason to route
high-distance entries to QEDist. The next measurement before revisiting this is
the CSS ladder (`run_ladder`) against tropidist at the same budget.
