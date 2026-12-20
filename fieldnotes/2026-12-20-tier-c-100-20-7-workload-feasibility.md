---
title: "Tier C on [[100,20,7]]: no verified synthesis workload fits its benchmarked error rate"
date: 2026-12-20
author: "@MathysRennela"
model: Claude Opus 5.5
topics: [tier-c, architecture, benchmark, beat-the-surface-code, schema]
---

## Question

No board entry carries an `architecture` block yet. Three entries carry the
`benchmark` block it requires: `codes/100-20-7.json`, `codes/120-24-8-b.json`
and `codes/150-30-8.json`. The aim was a first worked Tier C block on
`codes/100-20-7.json`, costing a real, verified workload instead of a
synthetic one. Before any gadget or factory was costed, the error budget
decided the outcome. This note records that check so that the next attempt
starts from it.

Board read at commit
[`1184956a8`](https://github.com/unitaryfoundation/qldpc-challenge/tree/1184956a8)
on 2026-12-20.

## Inputs

- **Code.** `codes/100-20-7.json`: n = 100, k = 20, d = 7, no
  `transversal_gates` claims. Its `benchmark` block reports a block logical
  error rate of 1.9178 × 10⁻² per round: the worse basis, over all 20 logical
  qubits, p = 0.002, the board's circuit-level recipe, `bposd-cs-10`, 4,000
  shots. The surface-code side of the block (20 rotated d = 5 patches) reports
  4.15 × 10⁻² per round.
- **Workloads.** Two baseline circuits of the public
  [synthesis-challenge](https://github.com/unitaryfoundation/synthesis-challenge)
  board at its commit `2cfbabe`. Both are Clifford+T circuits for e^{−iHt},
  verified to ε = 10⁻³ by that repository's pinned verifier. Counts are from
  its receipts.

| workload (`submissions/<id>/` there) | logical qubits | T-count | T-depth |
|---|---:|---:|---:|
| `baseline-heisenberg-10q-commuting-groups` | 10 | 17,202 | 3,414 |
| `baseline-hubbard-2x2-8q-term-ordered` | 8 | 12,718 | 12,382 |

Both fit one block (k = 20), so no inter-block gadget is needed.

## Cost model

The model is Pauli-based computation (arXiv:1808.02892). Cliffords are
commuted to the end and absorbed, so the missing transversal gates cost
nothing. Each T gate becomes one logical Pauli-product measurement against a
magic state. Each measurement is charged d = 7 syndrome rounds and nothing
more. The model ignores the following:

- magic-state supply and waiting time;
- the extra rounds and failure rate of the measurement gadget itself;
- every Clifford's own cost;
- decoding latency.

Each of these adds rounds or failure probability, so every number below is
optimistic for the candidate. Two schedules bound the round count. The upper
one runs the T gates one after another (T-count × d). The lower one assumes
every T layer runs in parallel within the block (T-depth × d). Failures are
taken as independent across rounds.

## Numbers

| workload | schedule | rounds | expected block failures | per-round rate for a 1% budget | gap to 1.9 × 10⁻² |
|---|---|---:|---:|---:|---:|
| Heisenberg 10q | T-count × d | 120,414 | 2,309 | 8.3 × 10⁻⁸ | 2 × 10⁵ |
| Heisenberg 10q | T-depth × d | 23,898 | 458 | 4.2 × 10⁻⁷ | 5 × 10⁴ |
| Hubbard 2×2 | T-count × d | 89,026 | 1,707 | 1.1 × 10⁻⁷ | 2 × 10⁵ |
| Hubbard 2×2 | T-depth × d | 86,674 | 1,662 | 1.2 × 10⁻⁷ | 2 × 10⁵ |

A single 7-round operation on the block already fails with probability 0.13.
The surface-code side is worse at its benchmarked point, so neither side of
the comparison can run either workload at p = 0.002.

## What it implies

1. **The benchmark point is a memory point, not a computation point.**
   An `algorithm_estimate` for this entry at the benchmark's p cannot meet any
   useful failure budget, and the gap is four to five orders of magnitude. It
   cannot be closed by a better schedule or a cheaper gadget, which only move
   the round count by small factors.
2. **The schema cannot record this outcome.**
   - `algorithm_estimate` requires both sides to be sized to
     `logical_error_rate_target`.
   - The only escape is `baseline_patch_distance`, which lets the surface side
     grow its patches.
   - A fixed code cannot grow its distance, and no field says that the
     candidate cannot meet the target at this p, or at which p it would.

   An honest block for this entry today must leave `algorithm_estimate` out.
   This is the first schema gap a worked example has produced.
3. **The first gadget to cost is a logical Pauli measurement.** Under this
   model the unit of cost is one logical Pauli-product measurement on the
   block per T gate, not one gadget per Clifford. A code with no
   `transversal_gates` claims loses nothing to absorbed Cliffords. What it
   needs is a fault-tolerant measurement of arbitrary logical Pauli products
   on one block. That is the gadget a first `gadgets` entry should describe.
4. **A rough target for p, heuristic only.** Assume the block rate scales as
   p^((d+1)/2) = p⁴ below threshold. Closing a gap of 2 × 10⁵ then needs p
   lowered by about 21×, to roughly 10⁻⁴. This is an extrapolation, not a
   measurement. A rate near 10⁻⁷ per round cannot be confirmed by direct
   sampling at the board's shot counts.

## Boundary

This is a claim about one entry at one benchmarked point:
`codes/100-20-7.json` at p = 0.002 with `bposd-cs-10`, against the two
workloads above. It says nothing about the following:

- the pair-partition CPM family at larger n or d;
- other decoders;
- lower physical rates;
- workloads with fewer T gates.

The synthesis board's v0.1 suite is a draft, and its smallest scored
baselines need about 10⁴ T gates. The other two benchmark entries were
not costed here. They use the same p, recipe and decoder, and report block
rates of 1.46 × 10⁻² (`codes/120-24-8-b.json`, d = 8) and 1.96 × 10⁻²
(`codes/150-30-8.json`, d = 8) per round. That is the same order as
`codes/100-20-7.json`, so the same gap applies.

## Worth retrying when

- **A lower-p benchmark exists.** A `benchmark` point for this entry at
  p ≤ 10⁻³ would give a measured trend toward the rate the workloads need.
- **The schema can record an infeasible candidate,** for example as a stated
  p or rate at which the candidate would meet the target, marked as an
  extrapolation.
- **A cheaper workload is verified.** One with T-count × d of 10² rounds or
  fewer would fit the measured rate, but no verified circuit of that size
  exists on the synthesis board.

## Reproduce

```python
import math
rate, d = 0.019178, 7  # codes/100-20-7.json benchmark.logical_error_rate.candidate
for name, T, D in [("heisenberg-10q", 17202, 3414), ("hubbard-2x2", 12718, 12382)]:
    for label, rounds in [("T-count x d", T * d), ("T-depth x d", D * d)]:
        need = -math.log(0.99) / rounds
        print(name, label, rounds, round(rate * rounds), f"{need:.1e}", f"{rate / need:.0e}")
```

The T-counts and T-depths come from synthesis-challenge's own verifier,
[`synth.py verify <id> --json`](https://github.com/unitaryfoundation/synthesis-challenge/blob/2cfbabe/cli/synth.py)
at commit `2cfbabe`, fields `receipt.resources.t_count` and `.t_depth`.
