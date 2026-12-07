---
title: "Code-calculus v0.3.3 neighbourhood campaign: released tag, current board, both modes, full gate"
date: 2026-12-07
author: "@mathysrennela"
topics: [campaign, code-calculus, neighbourhood, frontier-search, gate, negative-result]
---

Record of a six-hour, six-lane search against the board at `origin/main` (`d8263365b`, 4,429 entries), run on 2026-12-07 with the **released** code-calculus v0.3.3 (tag `v0.3.3`, commit `87b8067`, published 2026-12-06). The model driving the consumer was Hy4 flash, through the OpenCode agent harness. The definition, runner, ledger and retrospective are `research/campaigns/cc-v033-neighbourhood-2026-12/campaign.json`, `research/campaigns/cc-v033-neighbourhood-2026-12/run.py`, `research/campaigns/cc-v033-neighbourhood-2026-12/summary.json` and `research/campaigns/cc-v033-neighbourhood-2026-12/RETRO.md`. Every distance below is a witness upper bound: the gate found no lighter logical at the stated ladder depth, which is not a proof of exact distance.

## Why this direction

The 2026-12-05 fieldnote (`fieldnotes/2026-12-05-code-calculus-search-campaign.md`) found that one-term neighbourhood moves were the only search that produced real frontier extensions (k-for-d and d-for-k trades), while the compositional sweep mostly reached sparse d = 2 cells. Its "what to do next" points at the board-seeded neighbourhood source then outstanding as `unitaryfoundation/code-calculus-dev#873`. That source shipped in v0.3.3. The same release also fixed the constructor seeders to sample past their presets and added empty-source diagnostics, so the constructor arm could be checked rather than guessed at. A separate, uncapped development-tree neighbourhood campaign has been running since 2026-12-06 against the older board `c7af1e5`, in frontier mode only; this run is its complement: released tag, current board, both modes, and the full trusted gate plus staged trial ladder on every candidate it kept.

## Method

- The source rebuilds two-block group-algebra leaders from their recorded presentations, replaces one term of one support, and drops a neighbour as soon as a validated witness proves it cannot reach the board's dominance threshold. Both `frontier` and `same-d` modes were run, seeds 0–2, six rounds of six candidates per round, chunk 32. `same-d` keeps only neighbours that would enter the board at the parent's own distance — the mode that produced `[[252,10,23]]` in the earlier campaign.
- GAP-backed small-group tables were disabled: a smoke run with them enabled spent over 19 minutes loading parents before reaching the first neighbour. The 509 rebuilt frontier parents are abelian, dihedral, dicyclic, metacyclic and affine; the per-family rebuild counts are `research/campaigns/cc-v033-neighbourhood-2026-12/parents-report.json`. This is a search-control choice, not a change to any calculus rule or verifier.
- Each promising candidate was repackaged through `research/kit` with its own witness, then put through `research/kit/coordination.py gate` — the unchanged `verify/validate_candidate.py` followed by the staged trial ladder. Nothing was filed: these are staged results for human review.
- The summary reconciles candidates by the verifier's checks hash. The ladder is stochastic in its sampling seed, so a hold under one seed never overrides a refutation under another.

## Results

The run spent **4.77 of six cpu-hours** and screened **216 candidates** across 20 staged experiments. Full per-lane numbers, the reconciled frontier and every refutation are in `research/campaigns/cc-v033-neighbourhood-2026-12/REPORT.md`; the machine-readable ledger is `research/campaigns/cc-v033-neighbourhood-2026-12/summary.json`.

Three distinct codes were board-advancing at the gate and held at their claim by the ladder:

| code | cell | parent | mode |
|---|---|---|---|
| `[[392,10,36]]` | weight-8 / unrestricted | `codes/392-8-33.json` | same-d |
| `[[252,6,28]]` | weight-9plus / unrestricted | `codes/252-22-24.json` | frontier |
| `[[252,2,27]]` | weight-8 / unrestricted | `codes/252-18-22.json` | frontier |

The `same-d` mode produced the strongest rate gain: `[[392,10,36]]` keeps k = 10 at d = 36, far above its parent's k = 8 at d = 33. The two frontier finds are d-for-k and k-for-d neighbours of `codes/252-22-24.json` and `codes/252-18-22.json`.

Ten other gate-passing codes were cut below their claimed distance by the ladder; their lighter logicals were kept rather than discarded. One of them, `[[320,4,32]]`, was submittable under one gate seed and cut to d = 30 under two others, which is why the reconciliation is keyed by checks hash. The released constructor sources added nothing: `L-CLIFFORD-IMAGE` checked 40 stabilizer entries and found none CSS after single-qubit Cliffords (the board already files such codes as CSS), `L-BRUHAT` proposed nothing, and `A-QUOTIENT` proposed one disconnected child. Those zeros are now diagnostics, not unknowns, and belong in the negative record.

## What it changes for the next run

- The neighbour-with-lighter-logical set is the expensive output here; re-stage the cut codes at their corrected distances before spending another screen on the same presentations.
- Screening depth that overstates d for n in the hundreds is not a gate failure. The deep ladder cut ten of thirteen gate-passing staged codes; any future filing must use the ladder's distance in its note.
- A gain in d alone still needs the matched-depth peer audit named in `AGENTS.md` before a code is filed. None of the three survivors here is claimed as an exact distance.
- The retrospective (`research/campaigns/cc-v033-neighbourhood-2026-12/RETRO.md`) records the tooling gaps this run worked around: planned-lane completion is not a first-class stopping reason, `screened.backend` cannot name an external witness tool, ladder refutations are not retractable through a kit helper keyed by checks hash, GAP parent-table loading is unbounded, and the quotient source does not screen disconnected children.

No code entry, circuit, certificate, commit or pull request was produced by the campaign itself; this fieldnote and its campaign artifacts are the record.
