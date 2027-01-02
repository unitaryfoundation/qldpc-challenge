---
title: "Distcert catches 17 of 24 past over-claims on one core, where one full-budget Sisyphus seed catches 11; adopt it as an opt-in searcher and as a certifier from d of about 17, not yet in the gate"
date: 2027-01-01
author: "@mathysrennela"
model: Claude Opus 5.6
topics: [certification, Distcert, QEDist, tropidist, Sisyphus, benchmark, exact-distance, over-claims]
related:
  - 2026-11-15-qedist-vs-tropidist-benchmark.md
  - 2026-12-12-qedist-rs-benchmark.md
---

## Question

Distcert (arXiv:2612.45820, github.com/dhqian/distcert, Apache-2.0) bounds the
distance of a CSS code on one core. Its upper mode searches for light logicals;
its lower and exact modes prove d >= L and write a certificate that a checker
in the same package replays. Is it worth using here, and where? This covers
stages 0 to 3 of the `integrate-tool` skill, at commit 6dedc6f10524.

The adapter is `research/kit/distcert.py`, the certifier
`research/certs/distcert_certify.py`, the searcher
`research/audits/distcert_upper.py`. Nothing in the gate or the sweep calls them.

## Setup

All runs used one shared machine (AMD Ryzen Embedded R2544, 8 threads, 14 GiB,
Linux), two jobs at a time, **while other work kept its load average between 11
and 41**. Wall times are therefore inflated and noisy; CPU seconds are the
fairer figure. Every vector counted below passed `verify/heuristic_distance.py`.

## Catching over-claims

24 events drawn at random (seed 1) from the 324 distance corrections in
`research/audits/sisyphus_code_recall-2026-12-02.json`. Each old entry was
searched for a logical below its old claim. Budget: 120 core-seconds per code
and tool, stopping at the first catch (Sisyphus cannot run under 2 workers, so
it had 2 workers for 30 s per side).

| searcher | caught |
|---|---:|
| Distcert upper mode, 1 core | 17 / 24 |
| Sisyphus 0.2.1, same core time | 2 / 24 |
| `gf2_fast` RIS, same core time | 0 / 24 |
| Sisyphus, recorded runs: 4 workers, 120 s per side, first seed | 11 / 24 |
| the same, best of 5 seeds | 13 / 24 |
| recorded structural and RIS stages, or the first Sisyphus seed | 17 / 24 |
| the line above, or Distcert | 21 / 24 |

- 15 of Distcert's 17 catches took under 8 CPU seconds, start-up included.
- It does not contain the existing stages. It alone caught 4 events and missed
  4 that they caught, so it is an addition, not a replacement.
- The recorded runs come from another, larger machine and had the full 120 s,
  which is at least what the gate's own rule gives.
- 16 of the 24 events are generalized-bicycle codes, and Distcert verified an
  X-Z duality on 20, which halves its work. Other families are thinly tested.
- Outside the sample, in runs of 5 to 60 minutes, it found logicals below the
  filed distance of five current generalized-bicycle entries: [[682,2]],
  [[461,10]], [[662,60]] and two [[466,58]] codes. They are now corrected: #19958 and
  #19959 ([[466,58]]), #19980 ([[682,2]]), #19981 ([[461,10]]) and #19983
  ([[662,60]]). #19982, which lowered [[674,86]], came from it too.

## Proving distances

18 entries of 80 to 948 qubits, drawn at random within distance bands: two with
a closed certificate and one open per band. 60 s per side, one thread.

| | Distcert | QEDist 0.1 | tropidist b03ec2d |
|---|---:|---:|---:|
| every side closed | 13 / 18 | 10 / 18 | 8 / 18 |
| distance proved (smaller side closed) | 15 / 18 | 11 / 18 | 8 / 18 |
| of the 9 entries with d >= 20 | 7 | 3 | 1 |
| median CPU on the 7 all three closed | 11.2 s | 1.3 s | 2.7 s |

No contradiction: no bound exceeded a verified witness and no tool refuted a
claim. Distcert proved every distance the others did, and was alone on
`510-16-24`, `784-2-28`, `722-8-20` and `800-8-21`. Best lower bounds on the
three that nobody closed:

| entry | Distcert | QEDist | tropidist |
|---|---:|---:|---:|
| `576-294-14` | 12 | 0 | 11 |
| `948-24-28` | 25 | 0 | 17 |
| `384-4-30` | 22 | 0 | 17 |

It loses on easy codes: loading its kernels costs about 10 CPU seconds a run,
so QEDist is some ten times cheaper below d of about 16.

QEDist-RS was **not** run: no build was at hand and one takes about an hour. In
the 2026-12-12 note it beat QEDist 0.1 by 28x, so whether Distcert beats it is
open.

## Checks

| check | result |
|---|---|
| A provenance | pass: commit pinned, Apache-2.0. An AST scan of all 316 modules found no network, `eval`, native loading or subprocess beyond its own warm-up, and writes only to its certificate directory. The modules were not all read line by line |
| A4 maturity | **weak**: one public commit, days old, one test file |
| A5 build | pass, costly: first compile of the exact and lower modes took 37 and 35 min under load and 2.4 GB each; upper mode 81 s. numba is pinned to 0.67 |
| B1 known answers | pass: 300 random codes of up to 14 qubits against brute force (286 have d = 1, so a weak test), and 60 board entries with 6 <= d <= 14 whose distance a DRAT proof fixes: 60 of 60 exact |
| B2, B3 re-check, bad answers | pass: a stabilizer, a wrong weight, a wrong side, repeated and out-of-range indices are each refused |
| B6 over-claim | pass: asked for d + 2 on each side of the 60, it never proved it |
| B6 damaged certificates | pass: 3,000 corrupted streams of those entries, 2,192 refused, 808 still giving a true bound |
| B6 wrong code | pass: 380 streams replayed after deleting a check, which turns that check into a light logical: all refused |
| B8 level | `solver`. The certificates replay, but only in the tool's own checker, which `verify/check_certs.py` does not run |
| C failure behaviour | pass: outcomes distinct, one-line errors, the process group killed at the deadline |
| C4 time limit | the search keeps its limit; certificate checking is extra and unbounded. 120 s of search took up to 293 s, so the wrapper allows four times the limit plus 60 s |
| C7 limits | CSS only. Largest run here 948 qubits |

These checks can find an unsound rule; they cannot show there is none.

## Recommendation

1. **Use it now as an opt-in searcher**, before submitting a high-distance CSS
   code and for auditing entries. Surviving it proves nothing: it missed 7 of 24.
2. **Use it as an opt-in certifier for CSS entries from d of about 17**, with
   QEDist first below that and tropidist for stabilizer codes.
3. **Do not put it in the gate or the default sweep yet.** It is days old, and
   CI would need its compiled kernels cached. Either step is Tier 1 and a
   maintainer's decision.

Next is stage 4: a sweep of the CSS entries with high claimed distance. A
tagged release, a comparison with QEDist-RS on d >= 17, or a sample with more
families would be reasons to revisit this.
