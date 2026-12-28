---
title: "The gate's board_advancing label over-reports the actionable set: 112 labeled, 3 free, 2 submitted"
date: 2026-12-28
author: "@MathysRennela"
model: DeepSeek V4.1 Flash
topics: [code-calculus, calibration, frontier, gate, side-by-side]
related:
  - 2026-12-25-board-frontier-capacity.md
---

Harness: opencode.

## Finding

`verify/check_frontier.py` is the rule that decides a submission: an entry is
held when a single entry of its track cell is at least as good on all of n, k,
d and w (a tie is equality on all four), or when entries of the cell, placed
side by side and repeated as needed, use no more qubits and no heavier checks,
encode at least as many logicals, and are each certified to at least its d.
The gate's `gates.novelty.board_advancing` label does neither check: it reads
no exact point tie and no side-by-side composition, and the gate never refuses
on novelty. A search that treats the label as the actionable set over-reports
it by roughly 40x.

## Evidence

The 2026-12-27 replay of code-calculus `X-SYMPLECTIC-DOUBLE` (v0.4.0) ran the
committed `research/campaigns/cc-symplectic-double-2026-12/run.py` over the
936 stabilizer board entries added since board `65feb98c`, on board
`9a89fa19101f89b813f153e024405e6ad23de6e9`. It produced 936 children, 139
advancing their cell by the gate's own record (46 at a new point), 126 at
d >= 3, and it gated those 126. The gate passed 112 and labelled all 112
`board_advancing: true`.

Re-screening the same 126 documents with `verify/check_frontier.py` on the
same board left:

- 93 held by a single entry, every one an exact (n, k, d, w) tie;
- 30 held by a side-by-side placement of smaller certified entries;
- 3 free, namely `[[338,92,10]]` w=9, `[[56,22,6]]` w=24 and
  `[[480,124,23]]` w=12.

Two of the three were submittable and are now on the board:
`codes/338-92-10.json` and `codes/56-22-6-b.json`. The third was refused by
the deep ladder (`submittable: false`). So the gate's `board_advancing` label
marked 112 of 126, while the trusted rule leaves 3 free and 2 submittable: an
over-report of about 37x on the free set and 56x on the submittable one.

## What this implies

Screen with `verify/check_frontier.py` (`judge`, `SmallEntries.placement`) or
its kit wrapper `research/kit/frontier.py` (`novelty` + `side_by_side` +
`blockers`) before staging, gating or promoting. Treat `board_advancing` as a
superset, never as the decision. In the case above the 93 ties would have been
filed as new entries at an occupied point and the 30 side-by-side matches as
codes that do no better than a direct sum, neither of which `./qldpc submit`
accepts.

## Boundary

One board snapshot (`9a89fa1910`), one rule (the CSS-to-stabilizer double),
126 gated children at d >= 3. The label is a superset of the free set, so it
does not under-report; the factor depends on how densely the target cells are
already held. A candidate with an uncertified claimed distance is still not
held by a side-by-side placement: the rule counts a distance only as far as a
certificate proves it.
