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

Ten search types were run. "Staged" means a candidate passed the repository's lineage, duplicate and dominance checks and
was written for the gate; "gated advancing" means `qldpc submit --dry-run` called it board-advancing.

| search type | rules or operators used | candidates considered | staged | gated advancing |
|---|---|---|---|---|
| compositional frontier search (B seeds 1-3, B2 seeds 11-18) | A-PULLBACK, A-PUSHOUT, A-PRODUCT, E-GLUE (factor library of board codes, n <= 40; products up to n = 300) | 8 + 3 seeded runs of 60 rounds x 12 | 267 | 139 of 166 gated |
| greedy campaign (C) | C-DELETE-CHECK, E-PEEL, E-GRAFT, three steps from many board parents | one seeded run | 11 | 11 of 11 |
| pool crossover (F f1, f3) | hypergraph products of board codes' check matrices, optionally followed by a tensor-product amplification step | up to 20,000 offspring per run | 97 | 27 of 27 gated |
| second-generation crossover (F2) | the same operators on F offspring | 22 candidates | 0 | |
| BB neighbourhoods (D) | one-monomial replacement in the A and B supports of board bivariate-bicycle codes | 13,232, of which 6,832 screened and 956 survived | 49 | 17 of 49 |
| group-algebra neighbourhoods (D-fam) | the same replacement for cyclic, 2BGA small-group, dihedral, metacyclic and affine parents; reachability probes | 4,983 saved survivors of a stopped 300-trial screen, re-measured at 8,000 trials after a reachability probe | 24 | gated inside `submit` |
| coset lifts | lifts of board protographs over coset groups | 49 gated | not staged (gated in-run) | 0 of the first 41, then 6 of 6 |
| check-addition search | exact minimum-hit check addition | three runs | 0 | |
| constructor sources | A-QUOTIENT, L-CLIFFORD-IMAGE | 0 evaluated | 0 | |
| presentation sweep | row mixes that keep n, k, d | stopped | not filed | |

### Rules used, by outcome

| rule | staged | gated | gated advancing | filed so far |
|---|---|---|---|---|
| A-PULLBACK | 183 | 93 | 79 | 17 |
| A-PUSHOUT | 48 | 39 | 26 | 7 |
| A-PRODUCT | 33 | 33 | 33 | 11 |
| tensor-product amplification | 57 | 14 | 14 | 11 |
| monomial-replacement neighbour (BB) | 49 | 49 | 17 | 3 (with the first D PR) |
| hypergraph product | 40 | 4 | 4 | 2 |
| E-GRAFT, E-GLUE | 5 | 3 | 3 | 2 |
| C-DELETE-CHECK chains (with E-PEEL, E-GRAFT) | 8 | 8 | 8 | 4 |

Overall, 424 staged codes, 253 gated, 194 of the gated ones board-advancing (77 percent). The lowest-yield rule at the gate is
the neighbourhood move (35 percent), and the highest are A-PRODUCT, amplification and the unary C-DELETE-CHECK chains (all
gated candidates advancing), though the second group is mostly d = 2 to 4 in sparse cells.

### What the codes are

The filed codes (listed below) split by distance as d = 2: 18, d = 3: 11, d = 4: 20, d = 6: 3, d = 8: 2, d = 26: 2 among
the second filing batch. The d >= 6 codes come from three sources: amplification of a d = 3 code ([[192,72,6]]), the
A-PRODUCT of `codes/10-8-2.json` with a larger board code ([[212,64,8]], [[200,72,6]]), and the BB neighbourhood
([[252,10,23]], [[252,4,26]], [[264,8,26]]). The compositional sweep gave the most codes but almost all at d <= 4.
The BB neighbourhood move is where the codes with higher k at the parent's d, or higher d at lower k, appeared.

### Pull requests filed

The first fifteen (#8354 to #8368) used Haiku 5.5 and generic titles. Every later pull request names its rule and parents in the
title and records Sonnet 5.5 through Claude Code.

| rule | count | pull requests |
|---|---|---|
| tensor-product amplification | 22 | #8385 [[192,72,6]], #8386 [[38,16,4]], #8391 [[114,48,4]], #8392 [[50,24,4]], #8394 [[126,56,4]], #8395 [[101,44,4]], #8396 [[116,40,4]], #8397 [[182,56,4]], #8398 [[176,80,4]], #8439 [[206,72,8]], #8440 [[196,84,6]], #8441 [[221,68,6]], #8442 [[248,100,6]], #8443 [[202,88,4]], #8444 [[228,96,4]], #8445 [[241,100,4]], #8446 [[266,112,4]], #8447 [[282,104,4]], #8448 [[309,108,4]], #8449 [[334,120,4]], #8450 [[338,104,4]], #8454 [[342,144,4]] |
| A-PULLBACK | 18 | #8388 [[60,42,4]], #8389 [[80,60,4]], #8393 [[60,43,4]], #8412 [[60,42,3]], #8413 [[72,54,3]], #8418 [[48,37,2]], #8419 [[52,38,2]], #8420 [[56,44,2]], #8421 [[64,53,2]], #8422 [[72,58,2]], #8423 [[100,78,2]], #8428 [[60,44,3]], #8434 [[48,39,2]], #8435 [[54,42,2]], #8436 [[60,48,2]], #8437 [[72,56,2]], #8438 [[96,77,2]], #8455 [[54,38,3]] |
| monomial-replacement neighbour | 10 | #8380 [[252,10,23]], #8383 [[252,4,26]], #8384 [[264,8,26]], #8462 [[208,4,23]], #8463 [[208,2,24]], #8480 [[384,4,30]], #8481 [[504,4,34]], #8484 [[438,4,30]], #8485 [[372,4,30]], #8486 [[372,10,28]] |
| A-PRODUCT | 11 | #8387 [[212,64,8]], #8390 [[200,72,6]], #8401 [[218,160,4]], #8402 [[182,128,4]], #8403 [[242,180,4]], #8404 [[254,192,4]], #8405 [[282,216,4]], #8406 [[290,224,4]], #8407 [[322,252,4]], #8408 [[326,256,4]], #8424 [[362,288,4]] |
| A-PUSHOUT | 9 | #8415 [[28,24,2]], #8416 [[30,26,2]], #8417 [[34,26,2]], #8430 [[26,18,2]], #8431 [[30,24,2]], #8432 [[32,28,2]], #8433 [[34,30,2]], #8457 [[22,18,2]], #8460 [[36,32,2]] |
| hypergraph product | 7 | #8414 [[159,45,3]], #8429 [[140,42,3]], #8452 [[126,42,3]], #8453 [[170,60,3]], #8456 [[185,70,3]], #8458 [[155,50,3]], #8459 [[174,54,3]] |
| E-GRAFT | 2 | #8409 [[30,15,3]], #8425 [[31,16,3]] |
| C-DELETE-CHECK then C-DELETE-CHECK | 2 | #8427 [[39,20,3]], #8451 [[28,12,3]] |
| C-DELETE-CHECK | 1 | #8410 [[34,18,3]] |
| C-DELETE-CHECK then C-DELETE-CHECK then E-GRAFT | 1 | #8411 [[38,20,3]] |
| C-DELETE-CHECK then E-PEEL | 1 | #8426 [[38,18,3]] |

### Per-search paragraphs

- **Compositional sweep.** Mostly d = 2 codes in sparse high-weight cells (for example [[72,57,2]] and [[64,50,2]]); seven points reach d >= 3. The
  wider B2 settings add [[212,64,8]] (w = 15), [[200,72,6]] (w = 14) and d = 4 codes at n = 200 to 360 with k near 0.7 n.
- **BB neighbourhoods (D).** 13,232 neighbours of board bivariate-bicycle codes, 6,832 after the board filters, 956 survivors. The staged neighbours either raise k at the parent's d, as [[252,10,23]] does
  against `codes/252-8-23.json` and [[264,8,26]] against `codes/264-4-26.json`, or raise d at a lower k, as [[252,4,26]] does.
- **Group-algebra neighbourhoods (D-fam).** The screen at 300 trials was too shallow for n above about 300: cyclic neighbours at n = 534
  reported d near 85 against a parent at d = 28. The run was stopped after about 4,500 screened, and the 4,983 saved survivors were
  re-measured at 8,000 trials. The reachability probe at 500 and 3,000 trials dropped 1,274 of them (415 and 859), 579 more were already
  dominated by the board, and 3,130 survived. Those collapse to 253 distinct (n, k, d, w) points, of which 26 are mutually non-dominated;
  24 were staged. The BB survivors went through the same re-measure: 956 saved, 713 screened, 523 survived, 28 distinct points,
  12 mutually non-dominated and staged.
- **Pool crossover (F).** The first run staged 18 codes, all gate-passing, with d = 4 at n = 177 to 190 and one [[192,72,6]]; a later run
  staged 79. The second generation staged none: its candidates were disconnected or repeats.
- **Coset lifts.** The first run gave 41 gated codes with none board-advancing; later runs gave [[195,126,2]] and [[390,252,2]] at weight 9, both advancing.
  The other classes repeat those parameters or are dominated, so the search was stopped.
- **Check-addition search, constructor sources, presentation sweep.** Nothing staged or filed.

## Negative results

- Surrogate ranking: a ridge predictor of d from code features reached a held-out Spearman of 0.95, but that is size and k driving the rank.
  Used to pre-rank offspring it enriched survivors at 0.31x (the top 30 percent by predicted d survived at 1.3 percent, against 4.3
  percent for the rest). It does not help; do not use it.
- Check-addition search: nothing staged in three runs.
- The shallow screen (300 trials) overstates d for large n; every staged distance is re-measured at the gate.

## Problems met, and where they were fixed

- The trusted verifier looked up a derived entry's board parent at the wrong path (`<root>/<slug>.json` instead of `<root>/codes/<slug>.json`), so
  every derived-from submission failed `verify`. Fixed upstream in unitaryfoundation/qldpc-challenge#8369; the fifteen affected pull requests then passed.
- `qldpc submit --open-pr` runs the prose pre-flight without `--base` (unitaryfoundation/qldpc-challenge#8374) and builds a generic title
  (unitaryfoundation/qldpc-challenge#8375); the campaign worked around both.
- A candidate whose construction names its family must carry that family's tag: unitaryfoundation/qldpc-challenge#8380 failed `verify` with
  `--family other` on a bivariate-bicycle construction (issue unitaryfoundation/qldpc-challenge#8399).
- A candidate that ties its parent's d and gains only on another axis is not covered by the matched-depth peer audit (unitaryfoundation/qldpc-challenge#8400).
- `qldpc submit --dry-run` replaces the construction text unless `--construction` is passed.
- Parentless constructor candidates fail the lineage rule because "calculus" marks a derived code; staging them needs a base-family word in the construction.
- The machine was oversubscribed for much of the day (load 20 to 60 on 10 cores), so several runs took far longer than their budgets suggested.

## What to do next

- The D-fam and BB-survivor re-measures staged 36 mutually non-dominated codes, which were filed with the rest. Of 101 filing
  attempts in the second batch, 78 opened pull requests and 23 did not: 13 were dominated at the gate by a board entry or an earlier
  pull request, one tied an existing point with a probable equivalent ([[18,14,2]]), and nine were D-fam codes whose note carried the
  8,000-trial distance while the gate measured a lower one (for example [[544,26,92]] against 82), so the note failed the prose
  check. Eight of the nine were refiled with the gate's distance in their note; [[256,4,26]] was dominated at the gate's distance and was not filed. Of the eight, five merged. Three ([[544,26,82]], [[420,6,32]], [[372,2,32]]) failed the trusted gate's independent search, which found logicals of weight 64, 31 and 31, and were closed. Even a measurement at 8,000 trials overstated d for these large D-fam codes, so any further D-fam filing should be re-measured with the gate's own independent search first.
- Extend the neighbourhood search to lifted-product and 2BGA parents beyond the families covered, since the BB neighbourhood is where the
  d-for-k trades appeared; see unitaryfoundation/code-calculus-dev#873.
- Treat any d-only gain over a peer with the peer re-measurement the contributor guide asks for before it is filed.
