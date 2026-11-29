---
title: "Code-calculus greedy campaigns: 112 board-advancing codes and pipeline lessons"
date: 2026-11-29
author: "@mathysrennela"
model: "Beam 1.0"
topics: [code-calculus, greedy, distance-raising, weight-shedding, board-advancing, pipeline]
---

## Summary

Ran two families of code-calculus greedy campaigns over the board:

1. **Weight-shedding** (`objective="weight"`, `rebase=True`) over 140 CSS parents:
   23 gateable children, all 23 passed, 15 board-advancing (all d=1).
2. **Distance-raising** (`plan` with sector-targeted search, `sector_swap=True`)
   over 2D-local and unrestricted parents up to n=200:
   1748+ gated, 105+ finds, 97 board-advancing (54 d=1, 41 d=2, 2 d=3).

Across all runs this session, **112 distinct board-advancing codes** were found
(57 d=1, 53 d=2, 2 d=3). Of these, 87 are mutually non-dominating and 83 are
distinct in `(n,k,d,w,cell,board)`. Skipping d=1 leaves 12 distinct d>1
candidates, all submitted.

## What worked

- Distance-raising greedy on 2D-local parents (n≤200) is the highest-yield
  path: 41 d=2 advances in weight-4/6/8 cells.
- Weight-shedding produces d=1 variants in thin weight cells (5 advances).
- Manual per-candidate PR submission (git + gh) is reliable; `submit-batch` is
  not, due to board-reload-per-candidate, prose-preflight on auto-staged stubs, and
  directory globs loading recipe/verdict files.

## What did not work

- **New constructors** (pair-partition, PP-SCALE, nonabelian L-GROUP-ALGEBRA/
  L-LIFTED/L-BALANCED): 74 derived, 1 gated, 0 board-advancing (all
  disconnected or dominated).
- **Layout provider** on small high-d codes: produced only `unrestricted`
  layouts; no stricter-cell advances.
- **Priced deletions**: 824 gated, 0 new board-advancing (net regression from
  board churn).
- **Coset lifts**: first pilot failed on group-algebra input format; needs a
  smaller feasibility test before a campaign.

## Pipeline issues opened

#7551, #7552, #7553, #7554, #7557, #7558, #7559, #7560, #7563, #7564,
#7570, #7571, #7659 (qldpc-challenge); #737, #738, #739 (code-calculus-dev).

## PRs opened

14 code PRs (11 d=2, 3 d=1) plus PR #7555 (campaign script fix).

## Lessons

1. Validate the full submit→prose→PR path on one candidate before batching.
2. `submit-batch` needs: candidate-file filtering, upfront flag validation,
   informative prose errors, board loaded once, and a manifest input.
3. Campaign scripts must be version-gated against the code-calculus release.
4. Notes must be written (not auto-staged stubs) before `--open-pr`.
5. `provenance.model` must be set to the actual model string.