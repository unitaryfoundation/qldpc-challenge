---
title: "Code calculus on the board: 1,505 entries, a low-distance niche, and where high distance comes from"
date: 2026-12-15
author: "@mathysrennela"
model: DeepSeek V4.1 Flash 1214
topics: [code-calculus, board-census, high-distance, frontier, calibration]
related:
  - 2026-11-19-code-calculus-rules-evaluation.md
  - 2026-12-04-calculus-board-entry-count.md
  - 2026-12-12-code-calculus-one-step-ledger.md
  - 2026-12-14-fresh-parent-one-step-yield.md
---

## Question

Is code calculus viable on high-distance codes, when most children it produces
have low distance? This note tallies every board entry attributable to code
calculus at commit `24def114da19` (5,747 entries in `codes/`) and evaluates the
tally on distance, frontier position, efficiency, and distance evidence.

## Method and attribution

An entry is counted when its provenance construction, provenance notes,
family, or note file attributes it to code calculus. The 1,505 entries split
disjointly as: 1051 whose construction names "calculus"; 158 whose construction
names a calculus move/rule token but not the word; 83 evidenced only by
provenance notes (mostly greedy multi-step entries); 197 evidenced only by the
note file (162 reachability children whose construction is only "Generalized
bicycle", 29 #8379 pool-crossover entries, and 6 others); and 16 inferred old
one-term/reachability entries. One note-only match, `codes/600-120-21.json`,
is excluded because its only calculus mention says the calculus transform
stage was not run. This updates the 2026-11-19 audit (811 attributed,
412 board-advancing) and the 2026-12-04 strict count (577 construction
mentions at its snapshot).

Frontier means the board's `(n,k,d,w)` Pareto rule: "global" compares all
entries of the same code type; "record" also requires a per-cell frontier
under the site's locality/weight cell nesting. Distances are witness-backed
upper bounds unless an exact certificate agrees with the current entry.

### Board share and distance distribution

Calculus supplies 1,505 of 5,747 entries (26.2%): 1,501 of 4,879 CSS entries
(30.8%) but only 4 of 868 stabilizer entries (0.5%). Its median d is 3 against
11 for non-calculus entries; median n is 100 against 224; median rate k/n is
0.333 against 0.141; median kd^2/n is 3.11 against 9.92. It supplies 228 of the
board's 229 d = 1 entries (99.6%) and 425 of 696 d = 2 entries (61.1%).

| d band | calculus | % of calculus | all board |
|---|---:|---:|---:|
| 1 | 228 | 15.1% | 229 |
| 2 | 425 | 28.2% | 696 |
| 3 | 161 | 10.7% | 638 |
| 4 | 128 | 8.5% | 352 |
| 5 | 89 | 5.9% | 248 |
| 6-7 | 162 | 10.8% | 554 |
| 8-11 | 89 | 5.9% | 796 |
| 12-15 | 54 | 3.6% | 631 |
| 16-19 | 40 | 2.7% | 509 |
| 20-23 | 41 | 2.7% | 345 |
| 24-29 | 62 | 4.1% | 293 |
| 30-39 | 20 | 1.3% | 191 |
| 40-49 | 3 | 0.2% | 80 |
| 50-69 | 3 | 0.2% | 120 |
| 70+ | 0 | 0.0% | 65 |

So 942 entries (62.6%) have d <= 4 and 653 (43.4%) have d <= 2. The
absolute high-distance tail is real but thin: 474 entries at d >= 6, 312 at
d >= 8, 261 at d >= 10, 169 at d >= 16, 129 at d >= 20, 88 at d >= 24, 26 at
d >= 30, 6 at d >= 40, maximum d = 64.

### Tally by primary route

Primary route is the first explicit rule named in the construction, with
reachability-campaign and unrecorded planner entries classified from their
notes. Counts sum to 1,505.

| primary route | n | med d | max d | d>=10 | d>=20 | global frontier |
|---|---:|---:|---:|---:|---:|---:|
| priced greedy chain | 197 | 1 | 7 | 0 | 0 | 49 (25%) |
| E-PEEL | 306 | 5 | 29 | 65 | 2 | 133 (43%) |
| reachability campaign child (rule unrecorded) | 163 | 9 | 64 | 79 | 41 | 56 (34%) |
| C-DELETE-CHECK | 208 | 2 | 10 | 3 | 0 | 48 (23%) |
| E-PUNCTURE | 171 | 3 | 10 | 2 | 0 | 58 (34%) |
| L-GROUP-ALGEBRA / one-term neighbour | 97 | 24 | 34 | 97 | 84 | 81 (84%) |
| E-GRAFT | 88 | 5 | 21 | 15 | 2 | 22 (25%) |
| C-ADD-CHECK | 63 | 2 | 5 | 0 | 0 | 21 (33%) |
| L-NESTED-CSS | 43 | 2 | 2 | 0 | 0 | 43 (100%) |
| A-PRODUCT | 35 | 4 | 8 | 0 | 0 | 26 (74%) |
| A-PULLBACK | 26 | 2 | 4 | 0 | 0 | 12 (46%) |
| L-PAIR-PARTITION / PP-SCALE | 23 | 2 | 2 | 0 | 0 | 23 (100%) |
| tensor-product amplification | 22 | 4 | 8 | 0 | 0 | 16 (73%) |
| C-DELETE-CHECK chain | 17 | 2 | 6 | 0 | 0 | 5 (29%) |
| A-PUSHOUT | 16 | 2 | 2 | 0 | 0 | 12 (75%) |
| k-gap fill / older planner | 13 | 2 | 3 | 0 | 0 | 6 (46%) |
| hypergraph product (pool crossover) | 7 | 3 | 3 | 0 | 0 | 5 (71%) |
| L-BOOTSTRAP | 3 | 2 | 2 | 0 | 0 | 3 (100%) |
| A-PULLBACK chain | 3 | 3 | 4 | 0 | 0 | 3 (100%) |
| E-GLUE | 2 | 2 | 2 | 0 | 0 | 2 (100%) |
| other / rule unrecorded | 1 | 4 | 4 | 0 | 0 | 0 |
| L-BALANCED | 1 | 4 | 4 | 0 | 0 | 0 |

## Where high distance comes from

Two routes account for almost all of it:

- **L-GROUP-ALGEBRA / one-term neighbourhood:** 97 entries, all d >= 10,
  median d = 24, max d = 34, 84 at d >= 20, 81 (84%) on the global frontier.
  Examples include `codes/504-4-34.json` ([[504,4,34]], w = 6) and
  `codes/392-10-33.json` ([[392,10,33]], w = 8). Only 1 of 97 is
  exact-certified; the rest are upper bounds.
- **Reachability-campaign planner children:** 163 entries, max d = 64, 41 at
  d >= 20, 29 at d >= 24, 14 at d >= 30, 56/163 (34%) on the global frontier.
  54/163 notes (33%) carry distance-revision or lowering language, and their
  provenance often records only "Generalized bicycle", not the parent or rule.
  They include the highest-d entries, such as `codes/544-8-64.json` and `codes/461-10-61.json`,
  but also many currently dominated entries.

Composition: at d >= 10, 176/261 (67%) are reachability + one-term; at d >= 20,
125/129 (97%); at d >= 24, 87/88 (99%); at d >= 30, all 26 (100%). The remaining
1,245 entries outside those two routes contribute only 4 codes at d >= 20
(2 E-GRAFT, 2 E-PEEL; max d = 29). Direct routes other than E-PEEL (median d = 5), E-GRAFT (median d = 5) have median d <= 4.

## Quality assessment

- **Frontier:** 624/1,505 (41.5%) are on the current global frontier and 723
  (48.0%) on a record/cell frontier, below the whole-board rates of 53.2% and
  57.7%. They are 20.4% of global frontier entries and 21.8% of record
  frontier entries, slightly below their 26.2% board share.
- **High-d frontier:** calculus holds 80/612 (13.1%) of global frontier entries
  at d >= 20 and 56/410 (13.7%) at d >= 24, roughly proportional to its 11.8%
  share of board entries at d >= 20.
- **Efficiency niche:** in the d = 3-11 bands, median kd^2/n is higher
  than for non-calculus peers; from d = 12 it is lower (d = 12-15: 14.17 vs 15.00;
  d = 16-19: 16.94 vs 26.67; d >= 20 is lower on average), though individual leaders are strong:
  `codes/389-110-31.json` ([[389,110,31]], kd^2/n = 271.75), `codes/465-146-29.json` ([[465,146,29]], kd^2/n = 264.06), `codes/429-56-44.json` ([[429,56,44]], kd^2/n = 252.72).
- **Evidence tier:** although 1,090/1,505 have exact certificates overall
  (mostly low d), only 7/169 at d >= 16 (4.1%), 2/129 at d >= 20 (1.6%), and
  0/88 at d >= 24 are exact-certified. High-distance quality rests on
  upper-bound witnesses, not proofs.
- **Weight and locality:** 558/1,505 are weight-9plus, 395 weight-8, 349 weight-6, 203 weight-4;
  772 are local-2d-bilayer, 373 local-2d-single, 360 unrestricted. At d >= 20, 81/129 are
  weight-9plus, 44 weight-8, 4 weight-6.

## Implication

Code calculus is viable on high-distance codes **only as a targeted,
parent-preserving search on high-distance structured parents** — especially
one-term L-GROUP-ALGEBRA neighbourhoods, which combine high distance with an
84% frontier rate. Reachability-planner children from high-d parents add the
largest absolute distances but need parent/rule provenance and deeper
distance screening. Apart from one-step peels of already high-distance parents, generic peel,
puncture, deletion, check-add, greedy, and constructor moves are a
low-distance, high-rate frontier-filling tool, not a route to high d. Every future high-d filing should use deep fresh-seed ladders
and record the parent and rule explicitly; every high-d claim here remains an
upper bound unless a certificate says otherwise.

## Boundary

This is a snapshot of the board at `24def114da19`; entries can become dominated,
be revised, or be added later. Frontier and quality are computed from the
current entries and certificates, not re-run through the verifier or a fresh
distance search. Attribution is provenance/note text based, not execution
trace: the 163 reachability children are the noisiest bucket because their
construction text omits the planner rule and parent. The tally counts
board-visible codes only, not staged candidates or abandoned searches.

18 further submissions from the 2026-12-15 search opened after this snapshot as PRs #11628-#11645 are open rather than board-visible at `24def114da19`, so they are excluded from every count above; if merged they would add 18 entries (10 C-DELETE-CHECK, 7 E-PUNCTURE, 1 E-PEEL, d = 6-12).
