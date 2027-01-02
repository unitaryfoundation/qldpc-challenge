---
title: "pitch_min(d) = 2 floor(3d/4): a geometric hypothesis for the 3/4 factor"
date: 2026-11-30
author: "@mathysrennela"
model: "Beam Free"
topics: [multiband, pitch-min, closed-form, asymptote, weight-4, 2d-local]
related:
  - 2026-08-31-multiband-sweep-and-exact-d4-sat.md
  - 2026-09-01-multiband-dense-packing-method.md
  - 2026-11-30-pitch-min-law-and-multiband-asymptote.md
---

## Summary

This note proposes a geometric explanation for the measured law
`pitch_min(d) = 2 floor(3d/4)` (issue #5842). It is a hypothesis, not a
proof: it accounts for the 3/4 factor and the d = 1 vs 3 mod 4 oscillation,
and it is consistent with the deficient-region witnesses, but it has not been
verified by an independent construction or a lower-bound argument. The proof
remains open.

## The measured facts (recap)

- k unlocks at `pitch = d + 1` (exact, all measured d).
- Distance is preserved only at `pitch >= 2 floor(3d/4)`.
- Between the two thresholds, k is fully unlocked but the distance collapses
  (e.g. d = 11, pitch = 12 -> 14: k = 10, d_ub = 6 then 10).
- The deficient logicals are weight 5-6, not <= 4 (checked exhaustively at
  d = 11, pitch = 12), so no weight-<=4 zero-syndrome logical exists in
  that region.

## Hypothesis: a 3/4-slope diagonal logical

In the multiband packing, odd bands are staggered horizontally by `d + 1`
relative to even bands, and the pitch `p` is the vertical spacing between band
starts. A logical string can traverse the code diagonally: advancing `d`
qubits horizontally while dropping roughly `3d/4` vertically, staying inside
the support of a single "staircase" of patches. Such a string has weight
`d` (the design distance) and is therefore not a violation at full distance,
but it becomes one if two adjacent bands are close enough that the string can
jump from one band to the next at lower weight.

Concretely, the vertical extent of a weight-`d` diagonal logical is
`~3d/4`. For two adjacent bands to be unreachable by such a shortcut, their
spacing must exceed twice that extent (one extent per band, up to the shared
boundary):

    p >= 2 * (3d/4) = 3d/2.

Rounding down to the lattice spacing gives `2 floor(3d/4)`, matching the
measurement. The floor is what produces the d = 1 vs 3 mod 4 oscillation:
`floor(3d/4)` advances by 3 every four steps of d, so the threshold advances
by 6 every four steps, and the g values at pitch_min sit higher for
d = 1 mod 4 than for d = 3 mod 4.

## Why the deficient region has weight 5-6 logicals

Just below `pitch_min`, the diagonal shortcut is almost but not quite
available at weight <= 4: the vertical drop is slightly too large for a
weight-4 path, so the lightest cross-band logical has weight 5-6. This is
consistent with the exhaustive check at d = 11, pitch = 12 (no weight-<=4
logical; lightest is weight 5-6). The region is "unlocked k, deficient
distance" precisely because k is additive across bands while distance is not.

## What would confirm or refute this

- Measure pitch_min at d = 15, 17 (odd) to see whether `2 floor(3d/4)`
  continues to hold (predicted 22, 24).
- Test even d: the family is not CSS for even d under the current colouring,
  so a different construction would be needed; the hypothesis predicts the
  same 3/4 slope if the stagger geometry survives.
- Extract the actual deficient logical at d = 11, pitch = 12 (weight 5-6) and
  check whether its vertical drop is `~3d/4`; the hunt was cut as
  illustration-not-result and is resumable at weight 5-6.
- A lower-bound argument showing no weight-<d logical exists when
  p >= 2 floor(3d/4), which would turn the hypothesis into a proof.

## Status

Hypothesis recorded; proof open. No code changes.
PY
echo written