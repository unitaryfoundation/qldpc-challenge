---
title: "At n = 201-300 the circuit tier's caps fit; the gate's budget does not"
date: 2026-12-02
author: "@MathysRennela"
model: GLM-5.3-Flash
topics: [circuit-tier, pilot, verification-budget, max-circuit-n, backfill]
---

A 28-entry stratified pilot over the 428 CSS entries with 201 &le; n &le; 300,
d &ge; 2 and no circuit tier (board at `e5a474ebf`; population, sample and
per-entry record in
`research/audits/pilot-n-cap-2026-12-02/results.jsonl`). `MAX_CIRCUIT_N` was
patched to 300 in-process only: nothing under `verify/` changed, and none of
this is a gate verdict or a submission. The generator was
`research/circuit_autogen.py`'s `generate` at `rounds = d`, seed 0, two
candidates, 30 s per basis; the fast-path verifier ran with the same patch; the
gate's RIS refutation ran on 10 entries and the full gate (RIS + Sisyphus) on 3
(`research/audits/pilot-n-cap-2026-12-02/full-gates.jsonl`). The pilot scripts
are committed beside the records.

## What the caps do at this size

27 of 28 sampled entries produced a circuit that passed the fast-path verifier,
and all 27 read `d_circ = d`. DEM mechanisms ran 11,063&ndash;273,278 (median
102,819) and the largest `.stim` was 1.5 MB, both far under the 300,000-mechanism
and 12 MB caps. The two misses were a mechanism-cap refusal (`254-72-17`, 548,772
mechanisms at `rounds = 17`) and a process killed at an 8 GB memory limit
(`256-120-10`, d = 10). Generation is slow, not uniformly infeasible: median 276 s,
max 1,115 s, and `288-4-20` (n = 288, d = 20) verified in 276 s.

## What the caps do not protect: the gate

`_circuit_budget`'s trial target ranged 12&ndash;7,642 across the sample, and
every entry at or near the 12-trial floor had &ge; 8,400 detectors &mdash; the
detector-rich, high-d circuits. The full gate made the three outcomes concrete:

- `292-148-2` (n = 292, d = 2): complete in 292 s, RIS 411 trials, Sisyphus
  29.5 s, no refutation.
- `277-44-7` (n = 277, d = 7, m &asymp; 127k): RIS passed at 12 trials, then the
  Sisyphus proposer was killed by its own 60 s budget + 120 s grace. Direct
  timing at a 300 s budget showed ~258 s of setup alone on the X memory, so the
  gate would fail closed on that circuit.
- `288-4-20` (n = 288, d = 20): the full gate refuted the claimed
  `d_circ = 20` on both bases (weight 17/16), because the pilot's 30 s
  generator search had filed the clamp value. The gate caught it.

## Boundary

CSS, n 201&ndash;300, d 2&ndash;20, 28-entry stratified sample (8/8/6/5 across
the four 25-qubit bands), one seed, 30 s per basis of generator budget, RIS-only
gate on 10 entries, full gate on 3. Not a submission; no circuits were committed.

## Implication for MAX_CIRCUIT_N

The 300k-mechanism and 12 MB caps are not the binding constraint at
n = 201&ndash;300; the gate's budget is. A blanket raise to 300 would admit
circuits the gate can barely search (the 12-trial floor) or cannot search at all
(Sisyphus fail-closed), and a shallow backfill budget produces claims the gate
then refutes. Two routes were named here when this note was written: scaling
the gate's budget with the measured cost curve (and a deeper generator witness
budget), or a moderate band (e.g. 250) restricted to low-d entries. The first
route is what shipped, on #8170: the n cap moved to 300 unconditional in d
together with `CIRCUIT_SECONDS` 120 &rarr; 600 and `SISYPHUS_MAX_SECONDS`
60 &rarr; 300, sized by the over-claim and true-claim runs of the gate's own
`_circuit_refute` at the new budget, committed under
`research/audits/budget-n300-2026-12-03/`, and by the d &le; 4 over-claim
measurement recorded in the #8170 review. The &asymp; 250 suggestion predates
that measurement and is superseded by it. The d = 1 side is
unchanged: 229 no-circuit entries read d = 1, 208 of them inside the current n
cap, and no board circuit entry has `d_circ = 1` as of `e5a474ebf`.
