---
title: "Code-calculus search campaign, 2026-12-05: what was run, what it found, what did not work"
date: 2026-12-05
author: "@mathysrennela"
topics: [campaign, code-calculus, frontier-search, compositional, group-algebra, coset-lift, surrogate]
---

Record of one day of code-calculus searches against the board at upstream/main (9e51c27b2), following the plan in
`fieldnotes/2026-12-05-search-roadmap-code-calculus.md`. The tool is the code-calculus-dev development tree at
a8209c9 (v0.3.3); the model driving it is Sonnet 5.5, through Claude Code. The first fifteen pull requests of this
campaign (#8354 to #8368) recorded Haiku 5.5 as the model; the later ones record Sonnet 5.5. Every distance below
is an upper bound from a witness search unless stated otherwise, and the numbers are those at the time of writing.

## Method

- Each search stages candidates under its own run directory, with every board parent recorded as
  `codes/<slug>.json` at the moment the candidate is made. Before staging, a candidate is checked against the
  repository's lineage rule, against board duplicates (same n, k, d, w) and against weight-aware dominance.
- Staged candidates go through `./qldpc submit --dry-run`, the trusted gate, against the board's current head.
  Only board-advancing ones are candidates for filing, and of those only a mutually non-dominating, distinct set
  is filed (one pull request per code, with the rule and the parents named in the title).
- Reachability pruning: for a candidate with parameters (n, k, w), the board fixes the smallest d at which it
  would not be dominated. A cheap distance probe (12, then 60 trials) already returns an upper bound on d, and
  more trials only lower it, so a probe below that threshold proves the candidate cannot advance the board. On a
  small sample this dropped 287 of 338 candidates before the full distance search, without losing any that could
  advance.
- The distance search used the research kit's randomized information-set search with the compiled GF(2)
  accelerator. A first run of the group-algebra neighbourhood search used the NumPy fallback by mistake, which
  returns loose distances (d = 35 artifacts); it was discarded and rerun.

## Searches and results

| search | what it does | staged | gated advancing |
|---|---|---|---|
| B, seeds 1 to 3 | frontier search with factor, A-PUSHOUT, A-PULLBACK, E-GLUE over board codes with n <= 40 | 57 | 51 of 57 |
| B2, seeds 11 to 18 | the same search at wider settings (80 factors, products up to n = 300) | 210 | 66 of 84 gated so far |
| C | greedy campaigns of three steps from many board parents, with a second-operand factor pool | 11 | not yet gated |
| D (BB) | monomial-replacement neighbours of board bivariate-bicycle codes | 49 | 13 of 31 gated so far |
| D-fam | the same for cyclic, 2BGA small-group, dihedral, metacyclic and affine parents | none yet | not yet gated |
| F | pool and crossover: hypergraph products of board codes' check matrices, optionally amplified | 97 | 18 of 18 for the first run |
| F2 | second-generation crossover of the F offspring | 0 | |
| coset lifts | lifts of board protographs over coset groups | gated 49 | 0 of the first 41, then 6 of 6 |
| check-addition search | large-neighbourhood search adding checks to board codes, with an exact minimum-hit test | 0 | |
| constructor sources | A-QUOTIENT and L-CLIFFORD-IMAGE | 0 | |

What each produced:

- **Compositional sweep (B, B2).** Mostly d = 2 codes in sparse, high-weight cells, which are cheap to advance
  (for example [[72,57,2]] and [[64,50,2]]). Seven points reach d >= 3: [[50,34,3]], [[60,42,3]], [[60,42,4]],
  [[60,43,3]], [[60,43,4]], [[60,44,3]], [[72,54,3]]. The wider B2 settings also reach [[212,64,8]] (w = 15),
  [[200,72,6]] (w = 14) and several d = 4 codes at n = 200 to 360 with k near 0.7 n.
- **BB neighbourhoods (D).** 13,232 neighbours of board bivariate-bicycle codes, 6,832 screened after the
  board filters, 956 survivors, 49 staged. The advancing ones trade k for d against their parent: [[256,4,26]]
  and [[252,4,26]] from `codes/256-10-24.json` and `codes/252-8-23.json`, and [[252,10,23]] from the latter.
- **Pool crossover (F).** The first run staged 18 codes, all gate-passing, with d = 4 at n = 177 to 190 and one
  [[192,72,6]]. The second generation staged none: its candidates were disconnected or repeats.
- **Coset lifts.** Lifts of board protographs gave 41 gated codes in the first run with none board-advancing, and
  later runs gave [[195,126,2]] and [[390,252,2]] at weight 9, both advancing.
- **Check-addition search.** An exact-minimum-hit search for checks to add found nothing in three runs and was
  stopped.
- **Constructor sources.** A-QUOTIENT and L-CLIFFORD-IMAGE evaluated zero candidates on the board's codes.

## Negative results

- Surrogate ranking: a ridge predictor of d from code features reached a held-out Spearman of 0.95, but that is
  size and k driving the rank. Used to pre-rank offspring it enriched survivors at 0.31x (the top 30 percent by
  predicted d survived at 1.3 percent, against 4.3 percent for the rest). It does not help; do not use it.
- Check-addition search: nothing staged.
- A presentation sweep (row mixes that keep n, k, d and change only w) was stopped, and its results are gated
  but not filed.

## Problems met, and where they were fixed

- The trusted verifier looked up a derived entry's board parent at the wrong path
  (`<root>/<slug>.json` instead of `<root>/codes/<slug>.json`), so every derived-from submission failed `verify`.
  Fixed upstream in unitaryfoundation/qldpc-challenge#8369; the fifteen affected pull requests then passed.
- `qldpc submit` runs the prose pre-flight without `--base`, and `check_prose.py` then diffs against
  `origin/main`, which in a fork is stale. Filing from a clone whose `origin/main` points at upstream avoids it.
- `qldpc submit --dry-run` replaces the construction text unless `--construction` is passed.
- Parentless constructor candidates fail the lineage rule because "calculus" marks a derived code; staging them
  needs a base-family word in the construction.
- The machine was oversubscribed for most of the day (load 20 to 60 on 10 cores), so several runs took far
  longer than their budgets suggested.

## What is filed

The first fifteen pull requests (#8354 to #8368) are the earliest board-advancing codes from the compositional
sweep. The rest of this campaign's codes are filed one per pull request, each naming its rule and its parents in
the title.

## What to do next

- Gate the remaining staged runs (B2 seeds 14 to 18, C, F f3, D-fam) and file their non-dominated points.
- Extend the neighbourhood search to lifted-product and 2BGA parents beyond the five families covered, since
  the BB neighbourhood is where the first d-for-k trades appeared.
- Treat any d-only gain over a peer with the peer re-measurement the contributor guide asks for before it is filed.
