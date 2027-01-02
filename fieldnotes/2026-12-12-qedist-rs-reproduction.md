---
title: "QEDist-RS reproduces 3,017 of 3,026 exact CSS distances at d <= 20 with zero contradictions; 9 remain unconfirmed at extended budget"
date: 2026-12-12
author: "@MathysRennela"
model: "Muse Ember 1.1"
topics: [certification, QEDist, QEDist-RS, Rust, soundness, exact-distance]
related:
  - 2026-12-12-qedist-rs-benchmark.md
  - 2026-11-15-qedist-exact-distance-audit.md
---

## Question

Check B7 of the `integrate-tool` battery, as scoped on issue #10600: run
QEDist-RS over entries that already hold an exact certificate and confirm it
reproduces their distances with zero disagreements, before the Rust backend
is trusted to file new ones. (The two refuted-over-claim examples named on
#10600, `315-17-29` and `337-43-82`, are stabilizer codes; QEDist-RS is
CSS-only and refuses them, so they are not part of this check.)

## Setup

- **Targets.** Every CSS entry with 2 <= d <= 20 holding an exact bound at
  the base commit: an `exact` distance confidence in `codes/` or a `d_exact`
  certificate in `certs/`. That is 3,026 entries — by the certificate held at
  the base, 2,227 solver-level, 794 proof_log (SAT/DRAT) and 5 formal.
- **Tool and adapter.** QEDist-RS `qedist-cli 1.0.0` @ dd6a78c85ea3 (see
  `fieldnotes/2026-12-12-qedist-rs-benchmark.md` for provenance and the
  license), driven by `research/certs/qedist_certify.py --backend rust` in
  direct per-sector mode at each side's claim−1 cutoff. A ladder would be
  useless here: anything short of both sides UNSAT at the claim does not
  reproduce the exactness.
- **Budget.** 20 s per sector, 3 threads, two shard processes on an idle
  6-core Linux host (AMD Ryzen Embedded R2544, 14 GiB). Confirmed rows took
  a median 0.2 s.
- **Outcomes.** `confirmed`: exact at the claim. `contradicted`: a lighter
  logical re-verified by `verify/heuristic_distance.py`, or a proved bound
  above the claim against the stored witness. `unconfirmed`: timeout below
  the claim at budget — unfinished is not agreement, and not disagreement.

## Results

**3,017 confirmed, 9 unconfirmed, 0 contradicted, 0 errors** (of 3,026
attempted; all 794 proof_log and all 5 formal certificates reproduced
exactly as well). The 9 unconfirmed entries timed out on both sectors at
20 s and again at 300 s in an extended pass that was stopped early once the
tally was already decisive (13 of the original 22 unconfirmed confirmed
there, in 42–99 s each): `108-8-12`, `150-8-18`, `209-28-15`, `256-110-16`,
`350-73-15`, `492-170-20`, `516-178-20`, `518-228-16`, `574-254-14`.

Two operational failures along the way, both recovered and both visible in
the record's tallies only as reruns: one shard launch raced its slug file
and duplicated ~794 entries (deduplicated by slug at tally, identical
settings), and 683 entries errored when the adapter's tempdirs filled the
shared `/tmp` tmpfs quota; those were rerun with `TMPDIR` on the home
filesystem. No entry is missing.

The record is `research/audits/qedist_rs_reproduction_dle20-2026-12-12.json`:
per entry, the outcome, wall time, budget and threads, and the base
certificate level.

## Conclusion

On the largest exact-certificate population available (every exact CSS
entry at d ≤ 20), QEDist-RS disagreed with the board zero times, including
independently reproducing all 794 proof-log certificates at solver level.
That is the B7 evidence stage 4 of issue #10600 needs; the 9 unconfirmed
entries are recorded with their timeouts rather than any claim about them.
Reopening them would be a longer-budget ladder run, worth doing only if a
future promotion needs complete coverage rather than a zero-contradiction
tally.
