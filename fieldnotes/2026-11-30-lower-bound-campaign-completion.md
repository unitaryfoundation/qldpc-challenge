---
title: "Lower-bound campaign: certifiable queue cleared, d = 1 placeholders remain"
date: 2026-11-30
author: "@MathysRennela"
model: "unspecified"
topics: [certification, lower-bounds, tropidist, sat, trivial-bound]
---

## Summary

The certifiable part of the lower-bound campaign (issue #7429) is closed.
Every upper-bound entry with `d >= 2` now carries an honored certificate
(exact or partial, with `d_lower` set); the only entries left without a
certificate are the 32 `d = 1` placeholders, which have no `W = d - 1` to
certify and are skipped by `research/certs/certify_sweep.py` (issue #7393).

## What was run

- Perlmutter certification run of 2026-11-27 (jobs 62100727/62100729/62100730):
  filed as PRs #7501 (147 certificates: 93 exact, 54 partial) and #7502
  (311 attempt rows).
- Tooling fix #7503 landed, so the QEDist stabilizer path now reads partial
  output instead of recording a lone brace as an error; the 57 historical
  stabilizer errors are re-runnable.
- `research/certs/trivial_bound.py --only-missing --write` minted 30
  certificates proving `d >= 2` by exact linear algebra (229 `d = 1`
  placeholders skipped), closing the last certifiable entries without a bound.

## Counts

- Attempts ledger: 2,051 rows (1,533 exact / 429 partial / 63 error / 26 timeout).
- Certificates: 4,090 valid (3,389 solver / 698 proof_log / 3 formal), 956 partial.
- Upper-bound entries remaining: 988, all `d = 1` placeholders.
- `verify/check_certs.py`: passes.

## Campaign record

`research/campaigns/lower-bound-boardwide-2026-11/summary.json` records the
counts above. Formal binding for `codes/144-12-12.json` (Gross) remains
tracked separately (issue #7254, tooling landed via PR #7476).
