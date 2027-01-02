---
title: "code-calculus v0.3.2 remaining features: E-SPLIT, frame-reading, layout radius, conditional cells, formal-cert generation"
date: 2026-11-30
author: "@mathysrennela"
topics: [code-calculus, calibration]
---

## Summary

Validation of the remaining v0.3.2 features of issue #7377 (coset lifts and
applicability diagnostics are already filed as directions 2 and 8). Each
experiment compares the calculus's derived rule against an independent oracle
or against the board's own entries; agreement is evidence that the transcription
matches the stated rule, not a proof. All five features are now validated,
including formal certificates end-to-end.

## What ran

- Experiment sources: `github.com/unitaryfoundation/code-calculus @ 474104a257f79019a61bb3e8d9c7ae25e43047a`.

- `machine/experiments/split_derived.py` (E-SPLIT): random CSS states, 500 trials
  plus 250 glue trials.
- `machine/experiments/gate_realization_rows.py` (frame-reading): random small
  displays, max n = 6, 200 trials.
- `machine/experiments/layout_graft_survey.py` (layout-aware radius): board entries
  with layouts, max n = 14.
- `machine/test_extend_distance_loss.py` (conditional cells): 8 tests.
- `machine/experiments/formal_cert_from_challenge.py` (formal certificates): full
  pipeline on the committed [`codes/10-2-3-b.json`](../codes/10-2-3-b.json) entry,
  with Lean toolchain on PATH.

## Numbers

| Feature | Scope | Result |
|---|---:|---|
| E-SPLIT separating deletion | 500 states + 250 glues | 0 mismatches, 0 glue mismatches |
| Frame-reading gate-realization | max n = 6, 200 trials | 0 disagreements |
| Layout radius under E-GRAFT | 135 entries, 1162 grafts | 390 increase radius; max ratio 1.6125; 0 violations of r' <= 2r |
| Conditional cells (E-EXTEND) | 8 tests | all pass |
| Formal-cert pipeline | 10-2-3-b entry | generation + lake build succeed; axioms: Quot.sound, propext |

## What remains open

No certificates were filed: a certified payload additionally requires --repo
and --commit pointing at a committed revision, which is a publication step.
No board-advancing code search was run using these features; the runs here are
calibration only.

## Reproduction

Clone `github.com/unitaryfoundation/code-calculus` at commit
`474104a257f79019a61bb3e8d9c7ae25e43047a`. Run these from that checkout's root;
set `Q_LDPC_CHECKOUT` to a checkout of this repository first. Ensure the Lean
toolchain's `elan` bin directory is on PATH for the formal-certificate step.

python3 machine/experiments/split_derived.py --trials 500
python3 machine/experiments/gate_realization_rows.py --max-n 6 --trials 200
python3 machine/experiments/layout_graft_survey.py "$Q_LDPC_CHECKOUT" --max-n 14
python3 -m pytest machine/test_extend_distance_loss.py
LEAN_NUM_THREADS=1 python3 machine/experiments/formal_cert_from_challenge.py "$Q_LDPC_CHECKOUT/codes/10-2-3-b.json" --name test_cert2
