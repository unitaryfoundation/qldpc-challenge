---
title: "Code calculus on the board: 1,283 entries, a low-distance niche, and where high distance comes from"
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
calculus at commit `03106088ba98` (5,419 entries in `codes/`) and evaluates the
tally on distance, frontier position, efficiency, and distance evidence.

## Method and attribution

An entry is counted when its provenance construction, provenance notes,
family, or note file attributes it to code calculus. The 1,283 entries split
disjointly as: 829 whose construction names "calculus"; 158 whose construction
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

Calculus supplies 1,283 of 5,419 entries (23.7%): 1,279 of 4,581 CSS entries
(27.9%) but only 4 of 838 stabilizer entries (0.5%). Its median d is 2 against
10 for non-calculus entries; median n is 77 against 230; median rate k/n is
0.378 against 0.141; median kd^2/n is 2.70 against 9.68. It supplies 228 of the
board's 229 d = 1 entries (99.6%) and 425 of 696 d = 2 entries (61.1%).

| d band | calculus | % of calculus | all board |
|---|---:|---:|---:|
| 1 | 228 | 17.8% | 229 |
| 2 | 425 | 33.1% | 696 |
| 3 | 140 | 10.9% | 617 |
| 4 | 104 | 8.1% | 327 |
| 5 | 72 | 5.6% | 231 |
| 6-7 | 111 | 8.7% | 500 |
| 8-11 | 41 | 3.2% | 722 |
| 12-15 | 31 | 2.4% | 573 |
| 16-19 | 33 | 2.6% | 478 |
| 20-23 | 33 | 2.6% | 320 |
| 24-29 | 42 | 3.3% | 273 |
| 30-39 | 17 | 1.3% | 188 |
| 40-49 | 3 | 0.2% | 80 |
| 50-69 | 3 | 0.2% | 120 |
| 70+ | 0 | 0.0% | 65 |

So 897 entries (69.9%) have d <= 4 and 653 (50.9%) have d <= 2. The
absolute high-distance tail is real but thin: 314 entries at d >= 6, 203 at
d >= 8, 180 at d >= 10, 131 at d >= 16, 98 at d >= 20, 65 at d >= 24, 23 at
d >= 30, 6 at d >= 40, maximum d = 64.

### Tally by primary route

Primary route is the first explicit rule named in the construction, with
reachability-campaign and unrecorded planner entries classified from their
notes. Counts sum to 1,283.

| primary route | n | med d | max d | d>=10 | d>=20 | global frontier |
|---|---:|---:|---:|---:|---:|---:|
| priced greedy chain | 197 | 1 | 7 | 0 | 0 | 50 (25%) |
| E-PEEL | 204 | 5 | 29 | 26 | 2 | 85 (42%) |
| reachability campaign child (rule unrecorded) | 163 | 9 | 64 | 79 | 41 | 57 (35%) |
| C-DELETE-CHECK | 176 | 2 | 8 | 0 | 0 | 30 (17%) |
| E-PUNCTURE | 152 | 2 | 10 | 1 | 0 | 48 (32%) |
| L-GROUP-ALGEBRA / one-term neighbour | 65 | 24 | 34 | 65 | 54 | 54 (83%) |
| E-GRAFT | 61 | 3 | 20 | 9 | 1 | 6 (10%) |
| C-ADD-CHECK | 53 | 2 | 3 | 0 | 0 | 11 (21%) |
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

- **L-GROUP-ALGEBRA / one-term neighbourhood:** 65 entries, all d >= 10,
  median d = 24, max d = 34, 54 at d >= 20, 54 (83%) on the global frontier.
  Examples include `codes/504-4-34.json` ([[504,4,34]], w = 6) and
  `codes/392-10-33.json` ([[392,10,33]], w = 8). Only 1 of 65 is
  exact-certified; the rest are upper bounds.
- **Reachability-campaign planner children:** 163 entries, max d = 64, 41 at
  d >= 20, 29 at d >= 24, 14 at d >= 30, 57/163 (35%) on the global frontier.
  54/163 notes (33%) carry distance-revision or lowering language, and their
  provenance often records only "Generalized bicycle", not the parent or rule.
  They include the highest-d entries, such as `codes/544-8-64.json` and `codes/461-10-61.json`,
  but also many currently dominated entries.

Composition: at d >= 10, 144/180 (80%) are reachability + one-term; at d >= 20,
95/98 (97%); at d >= 24, 64/65 (98%); at d >= 30, all 23 (100%). The remaining
1,055 entries outside those two routes contribute only 3 codes at d >= 20
(2 E-PEEL, 1 E-GRAFT; max d = 29). Direct routes other than E-PEEL (median d = 5) have median d <= 4.

## Quality assessment

- **Frontier:** 497/1,283 (38.7%) are on the current global frontier and 584
  (45.5%) on a record/cell frontier, below the whole-board rates of 52.6% and
  57.1%. They are 17.5% of global frontier entries and 18.9% of record
  frontier entries, slightly below their 23.7% board share.
- **High-d frontier:** calculus holds 55/573 (9.6%) of global frontier entries
  at d >= 20 and 37/391 (9.5%) at d >= 24, roughly proportional to its 9.4%
  share of board entries at d >= 20.
- **Efficiency niche:** in the d = 3-11 and 16-19 bands, median kd^2/n is higher
  than for non-calculus peers; d = 12-15 is slightly lower (14.36 vs 15.00);
  above d >= 20 it is lower on average, though individual leaders are strong:
  `codes/389-110-31.json` ([[389,110,31]], kd^2/n = 271.75), `codes/465-146-29.json` ([[465,146,29]], kd^2/n = 264.06), `codes/429-56-44.json` ([[429,56,44]], kd^2/n = 252.72).
- **Evidence tier:** although 1,049/1,283 have exact certificates overall
  (mostly low d), only 7/131 at d >= 16 (5.3%), 2/98 at d >= 20 (2.0%), and
  0/65 at d >= 24 are exact-certified. High-distance quality rests on
  upper-bound witnesses, not proofs.
- **Weight and locality:** 490/1,283 are weight-9plus, 313 weight-8, 297 weight-6, 183 weight-4;
  654 are local-2d-bilayer, 344 local-2d-single, 285 unrestricted. At d >= 20, 50/98 are
  weight-9plus, 44 weight-8, 4 weight-6.

## Implication

Code calculus is viable on high-distance codes **only as a targeted,
parent-preserving search on high-distance structured parents** — especially
one-term L-GROUP-ALGEBRA neighbourhoods, which combine high distance with an
83% frontier rate. Reachability-planner children from high-d parents add the
largest absolute distances but need parent/rule provenance and deeper
distance screening. Apart from one-step peels of already high-distance parents, generic peel,
puncture, deletion, check-add, greedy, and constructor moves are a
low-distance, high-rate frontier-filling tool, not a route to high d. Every future high-d filing should use deep fresh-seed ladders
and record the parent and rule explicitly; every high-d claim here remains an
upper bound unless a certificate says otherwise.

## Boundary

This is a snapshot of the board at `03106088ba98`; entries can become dominated,
be revised, or be added later. Frontier and quality are computed from the
current entries and certificates, not re-run through the verifier or a fresh
distance search. Attribution is provenance/note text based, not execution
trace: the 163 reachability children are the noisiest bucket because their
construction text omits the planner rule and parent. The tally counts
board-visible codes only, not staged candidates or abandoned searches.

48 further submissions from the 2026-12-15 search opened after this snapshot as PRs #11254-#11261, #11263-#11302 are open rather than board-visible at `03106088ba98`, so they are excluded from every count above; if merged they would add 48 entries (10 C-ADD-CHECK, 12 C-DELETE-CHECK, 11 E-PEEL, 5 E-PUNCTURE, 10 L-GROUP-ALGEBRA one-term neighbour, d = 3-24).
