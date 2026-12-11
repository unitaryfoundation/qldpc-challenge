---
title: "Filling the CSS board's empty (n, k) points, 2026-12-10: the reachability bar, a coupled parity-glue constructor, 44 gate-advancing codes, and the provably unreachable corner"
date: 2026-12-10
author: "@mathysrennela"
topics: [campaign, frontier-search, compositional, code-calculus, domination, d2-codes]
---

Record of one session of the `fill-empty-points-2026-12-10` campaign
(`research/campaigns/fill-empty-points-2026-12-10/`, driver scripts committed
beside this note). The board at the time of writing is origin/main
`587ca5891`; every number below is pinned there unless stated otherwise.
Every distance is an upper bound from a witness search unless stated
otherwise, and the model attribution is GLM-5.3-Flash through the opencode
harness, 8,000 trials per side per submission.

## The inventory and the reachability bar

An empty point is an (n, k) coordinate whose only CSS codes have d = 1 (the
board's ranking cut, issue #8230, hides them; they stay as provenance). At
board state 1f3fa1d6d the board held 132 of them: 6 are vacuous (n - k = 1,
the quantum Singleton bound caps d at 1), 126 are Singleton-feasible.

For each point the board fixes a bar: a filler advances the board at (n, k)
only if some (d, w) it can carry clears every region code with n' <= n,
k' >= k, d' >= d, w' <= w. Computing that bar per point (route
(d, w_max) pairs from the ranked board) split the 126: 92 without a w <= 4
d >= 2 dominator, 34 dominated at d = 2 by the [[28,14,2,4]]-class entries,
and a coverage-floor argument (a >= ceil(n/w) rows on each side) closes
whole routes. Three classes came out provably or practically unreachable
(below).

## What was run

- **Code-calculus transforms (negative).** The dev checkout (v0.3.3) aimed
  at the points through planner chains and the targeted frontier search
  (parse_target boxes). 3,214 one-to-four-step children of 1,605 parents
  were screened; six points were reached at exact (n, k) and every child
  was either d = 1 or over its route's weight cap. The recorded blocker:
  a d = 1 at the exact point with admissible weight is exactly one
  C-ADD-CHECK of k away, and the weight-reducing moves never cleared the
  tailored caps (the probe's ledger lives in local gitignored staging; the
  negative result is the deliverable).
- **A bespoke coupled parity-glue constructor**
  (`research/campaigns/fill-empty-points-2026-12-10/bespoke_fill.py`): the
  X side is a block-union rows (chain-connected when weights allow,
  singletons otherwise), the Z side is independent even-per-block rows
  (block rows, pairs, and a spanning tree of cross-block rows for
  connectivity), both sides covering every column, which proves no
  weight-1 logical exists on either side, so d >= 2. The per-point
  (a, b) split and weight budget come from the route table; the lightest
  logical per side is measured exactly up to weight 3 (column-class pairs
  and a pair-sum dictionary for triples).
- **Packing and filing:** survivors pass `prescreen.block_structure` (the
  stabilizer group must not split), are packaged with exact witnesses, and
  filed one PR per code with `--pr-title` naming the method.

## Results

49 group-connected, board-advancing constructions were staged across 49 of
the 126 Singleton-feasible points. All were filed across three waves
(the 12 mutually non-dominating spine, then 11 sibling-dominated
sequenced before their dominators merged, then the remaining 22 of the
26-point mutually non-dominating list); 7 had merged at the time of
writing, the rest were open in CI. Every PR: one code, stub note, trivial
d >= 2 cert, family `other`, 8,000 trials per side.

Four fixes mattered in the constructor, in the order they bit:
1. cross-block rows need **even halves on both sides** (an odd half breaks
   commutation with the block row silently and kills every retry);
2. the coverage pool must include **weight-4 rows** (capping at wcap/2
   makes tight rank budgets unsolvable);
3. cross rows must form a **random spanning tree** with small blocks at
   the leaves (a star to block 0 cannot express the tight cases, e.g.
   [[15,6,2]] at w = 4);
4. a connected generator graph is **not enough**: the stabilizer group can
   still split along a coarser partition when both row spaces decompose
   (packaging caught it as a direct sum, issue #3620's check doing its
   job; the constructor now runs `prescreen.block_structure` itself).

## The achievable-domain theorem (the trivial corner)

**Theorem.** For k >= 1 and n - k <= 2, a CSS code [[n, k, d >= 2]] exists
exactly when n - k = 2 and n is even.

Proof sketch. Write a, b for the numbers of independent X and Z checks,
a + b = n - k. A qubit q with no X-check touching it (column q of HX is
zero) has e_q in ker(HX); it is saved from being a weight-1 Z-logical only
by e_q lying in rowspace(HZ), and a rank-r rowspace contains at most r
distinct unit vectors (distinct unit vectors are independent). So each
side must cover all but at most the opposite side's rank of its columns.
- n - k = 1: one sector has rank 0, so its kernel is everything and the
  other rowspace (rank <= 1) must contain all n unit vectors - impossible
  for n >= 2. (Singleton says the same for any stabilizer code.)
- n - k = 2: the (2,0) and (0,2) splits leave one rowspace at rank <= 2
  against n unit vectors - impossible for n >= 4. The (1,1) split forces
  the lone X row to be 1^n (one row must cover all columns it does not
  rescue, and a single row rescues nothing on its own side), so the lone
  Z row must be even-weight and covers at most n - 1 of n columns when n
  is odd - a weight-1 logical follows. When n is even, HX = HZ = 1^n is
  the [[n, n-2, 2]] glue and works.

So the achievable CSS domain near the corner is exactly
{(n, k) : n - k >= 2} union {(n, n-2) : n even}, and the 10 unfillable
points (6 vacuous, 4 parity: [[5,3]], [[7,5]], [[9,7]], [[11,9]]) are its
complement within n - k <= 2 - wallpaper behind the frontier, not holes
in it.

## The 11-point open problem

For [[6,3]], [[7,4]], [[8,5]], [[11,8]], [[12,9]], [[13,10]], [[19,16]],
[[26,23]], [[28,25]], [[31,28]], [[39,36]] - all with n - k in {3, 4},
where Singleton still permits d = 2 - decide:

1. **Existence under the cap.** Does a CSS [[n, k, 2]] exist with every
   check row of weight <= 32? The rescue-aware necessary condition is:
   with a + b = n - k and w <= 32 on both sides, a*w + b >= n and
   b*w + a >= n (each side covers its columns, except at most the other
   side's rank of them, which must appear as unit vectors in its
   rowspace). For [[39,36]] this already fails at every split (a = 3, b = 0
   leaves 3 units against 39; a = 2, b = 1 leaves 34 < 39), so [[39,36]]
   is impossible under the cap. For [[6,3]] the condition is satisfiable
   at w = 4 with (a, b) = (2, 1) exactly, but the hand attempt fails one
   step later (the unrescued block's uncovered qubits have no unit vector
   in the opposite rowspace), so [[6,3]] is genuinely open.
2. **Non-domination.** Any d = 2 code at these points must also clear the
   board's domination bar; in the strict-coverage analysis every possible
   weight already meets the region minimum, so a survivor needs either a
   weight below that minimum (only possible through the rescue loophole)
   or a distance above 2 (Singleton caps d at floor((n-k)/2) + 1 = 2 for
   n - k in {3, 4} - so no).
3. **Connectedness.** The stabilizer group must not split (packaging
   refuses direct sums); small coupled constructions tend to fall into
   per-block products.

So each of the 11 needs one of: an exotic connected construction under
the cap, a rescue-aware impossibility proof, or a cap/weight-class rule
change (a maintainers' question, not a search one).

## What is left

96 fillable-in-principle points remained empty at the pinned state after
the open PRs: 37 staged candidates already filed or filed in this wave,
plus the built-but-dominated 46 (constructions exist above each point's
bar; the search targets are lighter or higher-d codes at those points),
the routed-but-unbuilt 16 big-n points (constructor budget), and the
calculus unreachable corner. The board moves fast - parallel sessions
filled several of the same points during the session - so recount at
write time.
