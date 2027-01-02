---
title: "Circuit backfill at n < 100: the generator's d_circ bound is refuted by the gate on 17 of 83 entries (all claiming 6 or more), and one new circuits/ directory per PR"
date: 2026-12-20
author: "@mathysrennela"
model: Sonnet 5.5
topics: [circuits, backfill, calibration, d_circ, gate-claims]
---

A backfill of circuit tiers onto existing CSS board records at n < 100 ran into
three limits that a later run should plan around. All numbers are from
2026-12-19/20, on `upstream/main` at the time, and on one machine (load average
near 28 for the slow part).

## Region and depth

- **Region:** CSS board records (not dominated) with n < 100 and no `circuit`
  block: 320 entries. Non-CSS entries were left out, because
  `research/circuit_autogen.py` only reorders gadgets there and every ordering
  tried (30 on two entries) stayed at `d_circ` 2.
- **Generator:** `research/circuit_backfill.py`, default settings (RIS budget
  400,000 trials or 180 s per basis). Of the 320,
  101 were generated before I stopped: 83 differed from main only in
  `schema_version` and `circuit`, 18 were rewritten whole by the canonical
  formatter (hundreds to 1,609 deleted lines each) and were held back, 11 returned
  `unavailable`, and 4 were killed mid-run. 204 were never started.
- **Cost:** the 101 generated entries total 54 MB of `.stim` (about 0.5 MB per
  entry, 167 KB for the first, largest-n one at 2,200 lines). The largest-n
  entries ran about 2 minutes each in the generator.

## Finding 1: the generator's `d_circ` is an upper bound that the gate refutes on part of the d >= 6 entries

Of the 83 single-entry PRs filed, 17 failed the `verify` job. Every one of the
17 claimed `d_circ` of 6 or more on at least one basis, and no entry whose claims
were both 5 or less failed. Claiming 6 or more was not enough to fail: 43 entries
claimed 6 or more on both bases, 16 of them failed and 27 passed (for example
`96-6-11` at 11, `88-8-10` at 10, `96-12-12-b` at 12). The 17th failure,
`84-16-12`, claimed 12 on X and 4 on Z. The
gate's own refutation (`verify/gate_changed.py`, run with the `research`
extra, which installs the Sisyphus search) found undetected logical fault sets
lighter than the claim on both bases. Example: `circuits/72-6-12` claimed 12 on
X and Z, and the gate found a weight-11 set on each.

The gate does not stop at the first lighter set, and neither does one pass of
it. Re-running it after setting `d_circ` to the weight just found kept lowering
the value by about one per pass. Entries refiled this way (first claim to value
the gate accepted, X/Z): `84-22-10` 10 to 6/6, `84-16-12` 12 to 5/4,
`80-14-10` 10 to 4/4, `90-20-11` 11 to 5/4, `96-22-12` 12 to 7/8, `84-14-12`
12 to 10/10, `96-20-12` 12 to 5/6, `84-36-6-b` 6 to 4/5, `90-6-13` 13 to 6/6.
Each pass took 12 to 22 minutes under load, so the 9 refiles took about 6
hours on 3 to 4 workers. The remaining 8 refuted entries (`72-6-12`,
`84-12-12`, `72-12-10`, `98-24-12`, `90-24-10`, `98-24-11`, `84-20-10`,
`90-28-10`) were closed without refiling: another 5 to 7 hours of gate passes
was judged too much.

**Boundary:** this says the default generator's bound cannot be trusted on a
basis it puts at 6 or more at n < 100 with the budget above, and that the gate
is the only way found to tell which. It says nothing about a generator with a
deeper search in the loop, and no entry claiming 5 or less on both bases failed.

**For the next run:** run `verify/gate_changed.py` locally on every entry whose
claim is 6 or more before filing it, and file the entries claiming 5 or less
first. Do not file a high claim at the generator's value unchecked.

## Finding 2: the scope check allows one new `circuits/<slug>/` per PR

`verify/check_submission_scope.py` counts each new `circuits/<slug>/` directory
as a new code and refuses a PR that adds more than one ("submit one code per PR
so each gets the full refutation budget"). A 2-entry batch PR failed on it. A
circuit backfill is therefore one PR per entry, each costing about 10 minutes of
CI refutation, and size per PR is set by the entry (up to 1.3 MB), not by a
batch cap.

## Finding 3: three mechanical traps that produced bad diffs

- **Copying a generated `codes/<slug>.json` over main reverts other PRs.** Merged
  gate-claim PRs added `provenance` and `transversal_gates` to the same entries
  between generation and filing. Graft only the `circuit` block onto the entry as
  it is on main, and compare changed keys (only `circuit`, and `schema_version`).
- **`schema_version` 0.1 entries need 0.2 before they take a `circuit` block**;
  without the bump the verifier reports `schema_valid` (6 entries).
- **Whole-file reformats.** Entries not in the canonical layout are rewritten by
  the formatter; read `git diff --numstat` per entry and hold any with more
  than a couple of deleted lines.

A fourth case came from other PRs: weekly layout-sweep PRs and my gate-claim PRs
edited the same entries, and 6 layout PRs conflicted. A structural 3-way JSON
merge (take main's value where only main changed, theirs where only theirs
changed, concatenate two appended `provenance.notes` sentences, take the higher
`schema_version`) resolved all 40 entries per PR and passed the format and verify
checks.

## What would reopen it

- A distance search in the generator loop at least as deep as the gate's, so the
  value written is one the gate keeps. This would make the 8 closed entries
  and the 204 unstarted ones fileable.
- A maintainer ruling that circuit backfills may be batched, which would remove
  Finding 2's PR count.
- A circuit construction for non-CSS entries that reaches `d_circ` above 2.
