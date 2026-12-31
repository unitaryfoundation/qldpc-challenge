---
title: "High-rate timeline crosswalk: 203 literature (n,k) points absent, 34 open distance targets"
date: 2026-12-31
author: "@MathysRennela"
model: DeepSeek V4.1 Flash
topics: [literature, calibration, high-rate, board-gap, distance]
---

Harness: opencode.

## Finding

Kenta Kasai's [2025–2026 high-rate qLDPC timeline](https://kasai.ict.eng.isct.ac.jp/qldpc-timeline-en.html)
is a useful lead index for the board, not a board authority. On 2026-12-31 its
708 rows (50 cited papers, with a 5,941-row QEC Challenge snapshot embedded in
the page) were crosswalked against the 12,557-entry board, `refs.bib`, and
`research/literature/arxiv-ledger.jsonl`.

The page is a good place to find literature gaps and open distance intervals.
It is not evidence for a board claim: its "Exact" label is the source's claim,
and the page itself warns that equal `(n, k)` can mean different matrices.

## Evidence

Counts from the 2026-12-31 crosswalk:

- 310 timeline rows matched a board entry on `(n, k, w)` with a board distance
  in the timeline's latest value or interval.
- 203 rows had no board entry with the same `(n, k)`; 143 had the same
  `(n, k)` but no board entry at the timeline's check weight; 52 had the
  matching `(n, k, w)` but no board distance in the latest bound.
- 34 rows were still `Bounded` or `Upper only`, and 53 rows labelled `Exact`
  started life as an upper or interval bound.
- 41 of the 50 papers were absent from `refs.bib`; 4 were absent from the
  arXiv ledger before this crosswalk.

The page's own `QEC Challenge` snapshot contains 5,941 entries (2025–2026),
so the coverage is large but still not the full board: treat its rows as a
literature index, not as a complete census.

## What this implies

Use the `missing_board_nk` rows as a seed/outreach queue and the `open_targets`
rows as distance-review targets, after checking admissibility and reconstructing
the matrix. Do not treat a row as absent, new, or submittable from `(n, k)`
alone: the timeline explicitly carries multiple matrices with the same
dimensions (for example `[[9216, 4612]]`), and the board has several entries at
many of its `(n, k, w)` points.

For literature/evidence work, the useful outputs are the paper/reference gaps
and the divergence list, not an automatic import. A board candidate found this
way still needs the normal dedup, gate, witness and certificate path.

## Boundary

One page snapshot (2026-12-31), one board snapshot (12,557 entries), and a
coordinate match on `(n, k, w, d)` only; no matrix equivalence or distance
verification was done. The 203/143/52 categorisation is a lead list, not a
claim of absence or novelty. Rows outside the challenge's admissibility limits
remain leads for outreach or literature context only.
