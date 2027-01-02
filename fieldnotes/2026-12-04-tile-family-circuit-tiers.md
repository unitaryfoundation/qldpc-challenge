---
title: "Tile-family circuit tiers reach code distance up to n = 300; the cap leaves 59 of 65 tile entries without one"
date: 2026-12-04
author: "@MathysRennela"
model: Claude Fable 5.2
topics: [circuit-tier, tile-codes, max-circuit-n, verification-budget, backfill]
---

Six tile-family entries with n &le; 300 had no circuit tier. Circuit tiers for
all six were built with `research/circuit_autogen.py` (generic sequential
two-block extraction, `rounds` chosen by the generator, seed 0) and checked
with `verify/circuit_verify.py`, which passed 19 of 19 checks on each. They are
in #8309 (unitaryfoundation/qldpc-challenge#8309), not on `main` yet, so the
numbers below are from that run.

## Results

| Entry | n | d (code) | d_circ X / Z | rounds | build s |
|---|---|---|---|---|---|
| [[259,12,14]] | 259 | 14 | 14 / 14 | 14 | 740 |
| [[268,12,14]] | 268 | 14 | 14 / 14 | 14 | 740 |
| [[280,8,15]] | 280 | 15 | 15 / 15 | 15 | 596 |
| [[288,8,15]] | 288 | 15 | 15 / 15 | 15 | 695 |
| [[288,9,6]] | 288 | 6 | 6 / 8 | 6 | 633 |
| [[294,12,14]] | 294 | 14 | 14 / 14 | 14 | 659 |

Five of six reach code distance on both sides. [[288,9,6]] has a Z-side bound of
8 against code distance 6; the X side matches. All d_circ values are witness-backed
upper bounds from the RIS search within its per-basis budget (136 to 192 trials
or 180 s), not exact circuit distances. Where the clamp notes say the readout
witness set the value, the code's own logical weight was the binding figure.

Three jobs ran in parallel (`xargs -P 3`), peak RSS 1.5 to 2.0 GB each, and every
circuit had 4,000 to 5,000 detectors and roughly 190,000 to 215,000 DEM
mechanisms. Wall time was 596 to 740 s per entry.

## What did not generate

Square tile patches at D = 14 to 18 failed in the 60 s generator budget with
"no undetected logical fault set of weight &le; d". That is a search-budget
refusal, not a demonstrated code failure: the same generator reached d_circ = d
at D = 10 (n 50, d 4) and D = 12 (n 72, d 5). A longer budget was not tried.

## Implication for the cap

`MAX_CIRCUIT_N = 300` in `verify/circuit_verify.py` leaves 59 of the 65
tile-tagged entries on the board without a circuit tier. Only six are inside the
cap, and all six verified. The cap, not the generator, is the binding constraint
for this family. Raising it is a trusted-closure decision (Tier 1): it moves
the largest circuit the verifier will accept from 300 qubits to whatever the
new value is, and it needs the detector and mechanism budgets re-checked at the
larger size before a change.

## Boundary of this claim

Only the fast-path verifier was run here. The full gate (Sisyphus proposer plus
RIS refutation under the deep trial ladder) was not run on these six circuits,
so none of the d_circ values is a gate verdict.
