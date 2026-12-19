---
title: "Permutation and match coverage: a bounded search decides, so the check must not fail on it"
date: 2026-12-18
author: "@MathysRennela"
model: DeepSeek V4.1 Flash 1214
topics: [transversal-gates, coverage, permutation, match, automation]
---

## Question

The verified transversal-gate tier (issue #11597) added two searched gate kinds,
`permutation` and `match`, which have no closed-form test: unlike `H` and `S`
they are found by a bounded search (`research/audits/gate_discovery.py`) and
filed only when `verify/transversal_gates.py` accepts the result. The weekly
read-only coverage audit (`research/audits/gate_coverage.py`, wired to
`.github/workflows/gate-coverage-weekly.yml`) listed both kinds as *"not
searched yet"* and failed `--check` only on a missing `H` or `S`.

Should the audit now search them, and if so should a find fail the weekly run the
way an `H`/`S` gap does?

## Finding

**Search them, report them, never fail on them.** A searched kind is reported per
entry in `searched_missing` and in the summary, but never enters `missing` and
never sets the `--check` exit status.

The reason is a property of the search, not a preference: it is **bounded**. An
empty result means *the budget ran out*, not that no claim exists. Every
circuitful record is walked, and `gate_backfill.search_claim` runs a
`permutation` search and a `match` search for each (module default 25 s each,
`--search-seconds 10` in the audit). On a full board pass that is far more wall
time than the weekly job's `timeout-minutes: 20`: an empirical run at 10 s/entry
did not finish and was killed at its 50-minute cap. A run that fails on a
time-limited search therefore reports the budget, not a coverage gap, and would
go red for reasons that have nothing to do with the board.

An `H`/`S` gap is different and keeps failing: both are decided by a matrix test
(`rowspace(H_X) == rowspace(H_Z)`, and `rowspace(H_X) ⊆ rowspace(H_Z)` with every
X-check of weight `0 mod 4`), so a missing one the backfill can build is a real,
reproducible gap.

## Numbers

Board at commit
[`b4e20c154`](https://github.com/unitaryfoundation/qldpc-challenge/tree/b4e20c154)
on 2026-12-18:

| measure | count |
|---|---:|
| CSS entries claiming `permutation` | 98 |
| CSS entries claiming `match` | 7 |
| entries with a legacy in-circuit `circuit.gates` block | 52 |
| entries with a top-level `transversal_gates` block | 109 |

The 98 `permutation` claims are 97 entries filed in #11865 plus one that predates
the backfill. The **26** entries that carry a legacy in-circuit block and have a
discovered but unfiled `permutation`/`match` are blocked behind the migration
#11752: the schema refuses an entry that declares both `circuit.gates` and
top-level `transversal_gates`, so filing a top-level block into them now collides
with the relocation. They are recorded on #11752. All 26 confirmed to still carry
an in-circuit block at `b4e20c154`.

Demonstration of the report-only behaviour, on one of those 26:

```
$ python research/audits/gate_coverage.py --slugs 4-2-2 --search-seconds 30
gate coverage at b4e20c154: 1 CSS records with a circuit tier, 1 carry a gate claim
  missing a verifiable claim: H 0, S 0 (0 entries)
  CX not stored on 0 (derived for every CSS code with k >= 1, not stored; #11597)
  permutation/match found but not claimed: permutation 1, match 1 (1 entries; reported, never a --check failure)
    4-2-2: searched claim not filed: permutation match (has CX H S)
$ echo $?
0
```

`4-2-2` has `H S CX` in-circuit; the search finds both `permutation` and `match`
on it; the report is printed and the exit status stays **0**.

## What this implies

- **A bounded search cannot back a blocking check.** Any automation over
  `permutation`/`match` must be report-only, or it will be flaky by construction.
  The same reasoning bounds any future searched kind: decide by whether the test
  is a decision procedure or a budgeted search.
- **The `permutation`/`match` gap is bounded and named, not open-ended.** The
  residual is the 26 entries behind #11752; once it merges, their claims are a
  `codes/`-only filing. This is a region (entries with a legacy in-circuit
  block), not a whole-board census.
- **`CX` is derived, not counted.** It is a logical gate of every CSS code with
  `k >= 1` and is sequence-fixed by `k` (the #11597 decision), so the audit
  reports only how many entries store none.

## Reproduction and boundary

`python research/audits/gate_coverage.py --slugs <list> --search-seconds N`
reproduces any row cheaply; `--no-search` restores the `H`/`S`-only pass; a
board-wide search needs no `--check` and should be given a bounded `--slugs` set.
Eligibility and claim reading follow the module: `H`/`S` by the matrix tests
above, claims from `transversal_gates.gates` when present else `circuit.gates`,
verified by `verify/transversal_gates.py` at submission time.

This is a policy finding plus a point-in-time region at `b4e20c154`, not a
whole-board `permutation`/`match` census: the counts of searchable-but-unclaimed
entries move with every frontier addition, and a full-board search is not
practical in one CI run. Reopen by re-running the audit on a later commit, or
once #11752 lands and the 26 are filed.
