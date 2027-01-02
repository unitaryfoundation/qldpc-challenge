---
title: "Half of the distances claimed at d >= 40 are later lowered, and CI's stage-1c budget does not reach them"
date: 2027-01-02
author: "@MathysRennela"
topics: [calibration, distance-upper-bounds, refutation, sisyphus, large-n]
---

A measurement over every entry added to `codes/` from 1 November 2026 to
2 January 2027 (9,989 entries), followed by spot checks with the gate's own
searcher. Prepared with Claude Code for the maintainers.

## How often a claim is later lowered

An entry counts as lowered when a later commit replaced it with the same code
at a lower distance. The distance is the one claimed on arrival.

| Claimed d | Entries | Later lowered |
|---|---|---|
| under 10 | 6,503 | none |
| 10 to 19 | 2,402 | 16 (0.7%) |
| 20 to 40 | 781 | 75 (9.6%) |
| over 40 | 303 | 164 (54%) |

Over d = 40, whether the entry's only gain was its distance (same n, k and
code type as an existing entry, check weight no better) makes little
difference: 61 of 127 such entries were lowered (48%), and 103 of the other
176 (59%). It is not specific to non-CSS codes either. Among entries added
from 3 December, when the Sisyphus stage joined the gate, 26 of 43 CSS claims
of 40 or more and 97 of 229 non-CSS ones were lowered. Four in five of the
claims over 40 are on codes of 585 qubits or more.

The corrections come fast. For the 65 distance-only entries at d >= 40 that
were lowered, the first correction came after a median of about 10 hours,
and 90% within about 3 days. But they come in steps: those 61 entries over
40 took 121 corrections in all, and one [[685,138]] claim went
100, 99, 96, 93, 92 inside a single pull request.

## Why CI passes them

The gate's stage 1c gives Sisyphus 2 s per unit of claimed distance, at most
120 s per side, on one seed (`verify/gate_changed.py`,
`_sisyphus_code_seconds`). Run at exactly that budget:

- On claims from d = 5 to 29 it found a logical of exactly the claimed
  weight on every sample tried (23 CSS and 5 non-CSS codes, 110 to 960 qubits), so a pass there
  means the search could reach the claim and did not go below it.
- On claims over 40 it often does not even reach the claimed weight. Among
  9 samples it reached the claim on 4 CSS codes and missed on 5, with lightest
  finds of 45 for a claim of 40, 84 for 66 and 48 for 39 on CSS codes, and
  52 for 40 and 126 for 63 on non-CSS codes.
- On six large CSS codes added after 3 December and lowered later, the
  same budget refuted none. On every one the lightest find stayed above the
  claim:

| Claim | Stage-1c lightest (X, Z) | Lowest later correction |
|---|---|---|
| [[682,50,66]] | 78, 70 | 54 |
| [[682,62,82]] | 88, 87 | 49 |
| [[682,90,74]] | 84, 82 | 56 |
| [[682,132,64]] | 82, 86 | 54 |
| [[682,60,87]] | 94, 91 | 63 |
| [[670,142,77]] | 82, 79 | 65 |

So a green gate over d = 40 says little about the distance.

## What the people who lowered them ran

The corrections name their method, and most use the same searcher with
more time:

- FarLab's correction PRs (for example #17983, #18254, #18324):
  `verify/sisyphus_propose.py`, 240 s per side, 4 workers, fresh random seeds.
- #18145 (Michel de Messieres): `sisyphus-qec` 0.2.1, 600 s on one worker,
  with the dual matrix extended by the logical representatives of the code's
  periodic sector, so the search stops returning periodic words.
- #16803 (the same author), a non-CSS code: Sisyphus on the symplectic
  (x | z) form, one 900 s chunk, rescored by Pauli weight over the images of
  the code's twist symmetry. That found weight 41 on a claim of 52.
- #18056: a custom symplectic information-set search, 640 s. #20085: a GPU
  Pauli information-set search.

One check of the first recipe: on the original [[682,50,66]], one 240 s
round on 4 workers with a fresh seed found a valid weight-64 X logical after
34 s. Stage 1c had found nothing under 70.

## What this changes for a search

- Treat a claim over 40 as unchecked until it has survived more than the
  gate. Before submitting one, run `verify/sisyphus_propose.py` on each side
  for at least four fresh seeds at 240 s, and say in the note what you ran.
  If it finds anything lighter, claim that.
- Do not read "still at d after the gate" as convergence at this size. The
  2026-07-14 calibration fieldnote made the same point for RIS at n ~ 1000.
- For non-CSS codes near 680 qubits, 240 s is not enough: on 7 such codes
  that were later lowered it refuted 1. A companion fieldnote filed the same
  day, on fast searches for those codes, has the numbers.

What would reopen this: a gate stage that reaches the claimed weight on
most claims over 40. A deeper CI stage for these claims is being prepared;
once it lands, rerunning the table above on the entries it passes would say
whether it does.
