---
title: "Support enumeration (arXiv:2604.20838v5) as a solver-tier distance certifier: intake, agreement and sweep"
date: 2026-12-02
author: "@mathysrennela"
model: DeepSeek V4.1 Flash 1017
topics: [certification, exact-distance, support-enumeration, benchmark, solver-tier]
---

The certifier in Okada and Kasai's `distance_certificate` package
(arXiv:2604.20838v5, ancillary; the same kernel family as the pinned
`qldpc-p32-distance` repository at `e81e7c1`) enumerates zero-syndrome
supports of increasing weight and rejects those in the stabilizer row space.
This is a different axis from the board's incumbents, which count variables:
`verify/certify.py` is a MILP with `n + rank + 1` variables and
`verify/sat_certify.py` is CNF/SAT. The adapter and its tests are not part of
this PR; the method below is enough to rebuild them. The aggregated record is
`research/certs/exhaustive_exact_sweep.json`.

## The class it is sound on, and why the gate is not advisory

The tool assumes every column of the check matrix has odd weight at most
three, and checks neither. Odd weight makes every kernel vector even, so its
even-only ladder is complete; weight at most three makes its
`oddcount > 3 * left` prune valid. Both assumptions fail visibly:

- a column-weight-four instance with true `d = 2` (the logical is `e0 + e1`)
  printed `COMPLETE weight=2, found:false` — the prune cut the logical, so
  the tool claimed a false lower bound;
- a column-weight-two triangle with true `d = 3` printed
  `COMPLETE weight=2, found:false`, because it never tries an odd weight.

So `preconditions()` refuses any entry whose column weights are not in
`{1, 3}` on both sides, refuses a stabilizer entry and a non-commuting pair,
and routes a claimed `d = 2` to `research/certs/trivial_bound.py` (that bound
is the weight-1 test, not an even-weight enumeration). Roots are every qubit
index: a symmetry reduction is an unverified hint and is not passed. Every
returned vector is re-checked with
`verify/heuristic_distance._valid_logical`; neutering that check turns a
stabilizer row into a "refutation" in the test suite, which is the failure it
prevents.

## Agreement with trusted verdicts (stage 2)

Of the 3,677 CSS entries on `origin/main`, 288 satisfy the gate on both
sides and 249 of those already carry an exact certificate. 184 of the 249
have `d <= 16` and were attempted at 5 s per side (`d <= 8`), 15 s (`d <= 12`)
or 30 s (`d <= 16`):

| Outcome | Count |
|---|---:|
| confirmed exact, equal to the filed certificate | 122 |
| inconclusive at budget (a partial bound below the claim) | 31 |
| out of domain (`d = 2`, routed to the trivial bound) | 31 |
| refuted a filed exact verdict | 0 |

There is no contradiction with a trusted verdict, including the formally
certified `certs/72-12-6.json` and the proof-log `certs/144-12-12.json`. The
31 inconclusive runs are all large `n` at `d = 12..16` (for example
`470-192-12` reached 10, `168-6-16` reached 14); they are a budget result,
not a disagreement.

## Sweep of what is still open (stage 4)

40 eligible entries are listed by the certification queue as open. Two of them
(`8-4-2-cc`, `14-8-2-c`) are stale queue rows that already carry an exact `d = 2`
certificate, so the queue and `certs/` disagree on those two; all were
attempted at 45 s per side:

| Outcome | Count |
|---|---:|
| exact | 0 |
| partial (a lower bound below the claim) | 38 |
| out of domain (`d = 2`) | 2 |
| raised a bound already filed | 0 |

Every one of the 38 partials is at or below the bound already on file for
that entry (the queue's `certified_lower_bound`), so the sweep adds nothing:
no entry closes, no filed bound rises, no claim is refuted. The best bounds
are 16 for `318-4-26`, `330-8-24`, `350-6-26` and `420-8-26`, against claims
of 24 to 26.

Cost follows `d`, not `n`: excluding weight 14 takes about 17 s at `n = 318`,
and weight 16 is roughly ten times that, so the open band (`d >= 24`, claims
up to 38) is out of reach at any budget this repository would spend.

## Matched benchmark against the incumbent (stage 3)

Same machine, same entries, one thread each; the tool at 60 s per side, the
MILP at 60 s per solve. Note the incumbent's limit is per logical basis row
(`k` per side), so its total budget is up to `2k` solves.

| Entry | n | k | d | tool | HiGHS MILP | both exact |
|---|---:|---:|---:|---:|---:|---|
| 18-4-4 | 18 | 4 | 4 | 0.012 s | 1.5 s | yes |
| 30-4-6 | 30 | 4 | 6 | 0.014 s | 4.9 s | yes |
| 48-8-6-b | 48 | 8 | 6 | 0.012 s | 17.2 s | yes |
| 48-4-8 | 48 | 4 | 8 | 0.015 s | 29.7 s | yes |
| 72-8-8 | 72 | 8 | 8 | 0.032 s | 163 s | yes |
| 66-4-10 | 66 | 4 | 10 | 0.075 s | 430 s, timeout | tool only |
| 90-8-10 | 90 | 8 | 10 | 0.099 s | 821 s, timeout | tool only |
| 72-12-6 | 72 | 12 | 6 | 0.010 s | 45.6 s | yes |

The tool matches the filed exact verdict on all eight. It is roughly 120 to
5,000 times faster where the MILP finishes, and it closes `d = 10` at
`n <= 90` where the MILP timed out at 60 s per solve. Both tool-only entries
are already exact on the board by other paths, so this is a cost result, not
new information.

## Cost, memory, stability

222 runs in 6 worker processes: 91.6 minutes of wall clock summed across the
workers, median 0.1 s for the confirmed entries (mean 2.6 s), 90th percentile
60 s, maximum 91 s. Peak child RSS was 37 MB. No crash, no timeout mishandled, no orphaned
process; the wrapper kills the process group at the measured wall clock and
keeps the records already written.

## Limits, and what was not measured

- The full P=32 reproduction (weights 20 through 30, about an hour and 2 GB)
  was not rerun; through weight 18 the counts match the package's records.
- The coloured kernel, which is what certifies `d = 32` at `n = 16384`, was
  not adapted: it needs a verified 3-colouring, girth `>= 8`, the
  Cartesian-coordinate structure and a cyclic root symmetry, all derived by
  hand for the SPC(3) family.
- The symmetry (`reps`) speed-up was not measured: the adapter passes every
  root rather than an unverified hint.
- Partial bounds are re-derived from scratch; the certifier has no resume
  threshold (`kmin`).

## Recommendation

Do not integrate it as a gate or sweep backend. On the class where it is
sound and fast (`d <= 10`, column weight 3), the board's entries are already
exact and the incumbent closes them in seconds to minutes; on the class where
the board is open (`d >= 24`), it proves 14 to 16 at best and, on this board,
never more than what is already filed. It is worth keeping as a research
certifier and as a cross-check — it reproduced 122 trusted verdicts with no
contradiction at a fraction of the cost — but a promotion would buy speed the
sweep does not need and coverage it does not add.
