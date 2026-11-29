# annihilator-targeted-2026-11: the single-block annihilator attack on every uncovered even-blocklength entry, and a deeper pass over the entries the earlier sweeps called clean

## What was asked

Issue #6181: run the single-block annihilator attack (`research/kit/annihilator.py`,
the distribution-based refutation that found the September and October
refutations in seconds against claims that had absorbed millions of uniform
random-information-set trials) on every CSS entry the two committed sweeps
had not covered, and again on the block-shaped entries those sweeps called
clean, at a deeper budget. CPU only, 200 CPU-hours, distance revisions filed
for every refutation. Runner: `run.py` in this directory, over
`research/annihilator_sweep.py` (`targets`, `one`, `already_run`), with the
campaign ledger (`research/kit/campaign.py`) journaling each target.

## What the attack is

For a CSS entry with H_X and H_Z of even blocklength, split the columns into
the left and the right half. A vector supported in one half lies in the kernel
of the opposite side's checks exactly when that half of the check matrix
annihilates it, so the candidates are the kernel of one block: a subspace of
dimension between a few and a few hundred, inside which information-set
decoding (a random column order, systematic form, the lightest rows and their
pairwise sums) is cheap. A vector found there is a logical of the side when
it is outside the side's own row space, which the attack tests by rank. The
budget is 200,000 candidate vectors per side and block, seed 11 for the new
pass and 12 for the clean pass, and `found_at_samples` records the
information set that first produced the witness.

## Pass new: 621 targets

Selection: every entry with no exact certificate, even blocklength, and no
verdict in `research/audits/annihilator-sweep-2026-09-29.json` or
`research/audits/annihilator-sweep-2026-10-04.json` (1,030 slugs between them).
Record: `research/audits/annihilator-targeted-2026-11-28.json`. 26.8
CPU-hours on 12 workers, 2.9 hours of wall time.

| verdict | entries | note |
|---|---|---|
| clean | 441 | no logical below either side's claim in any block annihilator |
| skipped | 166 | `code_type: stabilizer` entries with one symplectic check matrix, so there is no two-block split to attack; recorded so the next pass does not retry them |
| side tightened | 11 | one side's lightest logical came down; d unchanged |
| distance refuted | 3 | a logical lighter than d |

The 455 attacked entries: 218 generalized bicycle, 62 pair-partition CPM, 48
bivariate bicycle, 28 tile, 14 2BGA coset, 24 other; n from 8 to 1,000, 142
of them in [600, 800).

### The three refutations

All three are Kasai affine two-block group-algebra codes by
@Ming-yuan-Liang, the same construction the September sweep refuted, and all
three were re-validated against the live file before filing (zero syndrome
against the opposite side, outside the own side's row space by rank over
GF(2), by a NumPy script independent of the attack).

| entry | claimed (X, Z) | found | information set | revision |
|---|---|---|---|---|
| `684-14-104` | 104 (104, 107) | X 84 in the right block (dim 55), Z 81 in the right block (dim 38) | 1,379 and 3 | [[684,14,81]], PR #7616 |
| `684-12-102` | 102 (106, 102) | X 99 in the left block (dim 40) | 3,281 | [[684,12,99]], PR #7617 |
| `544-20-76` | 76 (76, 76) | X 68 in the right block (dim 37), Z 68 in the left block (dim 37) | 518 and 241 | [[544,20,68]], PR #7618 |

The witnesses these replace came from deep uniform searches: the 544 sides
from `verify/ris_gpu.py` at 943 million information sets each, the 684-12
sides from a 300-million-trial-per-side GPU run, the 684-14 sides from
770,000 accelerator trials at pair depth 64. The annihilator reached lighter
logicals at information sets 518, 3,281, and 3. The 544 witnesses are
arithmetic progressions with step 4 across one half of the qubits (the X one
starts at 274, the Z one at 3), the shape a block annihilator of an affine
two-block code produces when the two generators share a coset structure.

### The eleven side tightenings

| entry | side | claimed | found | block, dimension | information set |
|---|---|---|---|---|---|
| `924-29-26` (tile) | Z | 31 | 30 | right, 11 | 1 |
| `684-20-36-b` (affine 2BGA) | X | 72 | 36 | right, 55 | 1 |
| `684-18-72` (affine 2BGA) | Z | 104 | 102 | right, 41 | 3,114 |
| `684-16-57` (affine 2BGA) | X | 105 | 57 | right, 42 | 8 |
| `682-102-77` (generalized bicycle) | Z | 86 | 85 | left and right, 51 | 59 |
| `636-218-20` (pair-partition CPM) | Z | 92 | 24 | left and right, 109 | 9 and 4 |
| `630-50-63` (generalized bicycle) | Z | 89 | 63 | right, 29 | 2 |
| `544-16-48` (affine 2BGA) | Z | 64 | 56 | right, 52 | 161 |
| `276-98-14-b` (pair-partition CPM) | Z | 32 | 24 | left and right, 49 | 46 and 202 |
| `38-27-1`, `32-24-1` (d = 1 placeholders) | X, Z | 4, 3 | 2 | | 1 |

None of these moves d, so none is a revision; each is a sharper side bound a
later searcher can start from, and the two 684 tightenings to exactly the
other side's value (`684-20-36-b` X 72 to 36, `684-16-57` X 105 to 57) say
those entries' two sides are the same weight, which the X/Z symmetry of the
construction predicts. The ledger records each as a `side tightened`
negative with the entry's parameters.

### Cost

Median 22 s per target, but 19 entries over 1,000 s took 83 percent of the
26.8 CPU-hours. Ten of them are k = 8 tile and bivariate-bicycle entries at
n from 490 to 800 whose block annihilators have dimension 1 to 20: the attack
counts candidate vectors rather than information sets, and `_light_vectors`
runs `trials // dim` passes, so a small annihilator pays for tens of
thousands of eliminations (`786-8-27` and `784-8-27`, dimensions 3 to 9,
took 10,220 s and 10,075 s against 36 s for `792-18-27` at the same n). The
other nine are k >= 48 entries (distance-amplified, pair-partition CPM, one
hypergraph product) whose annihilators have dimension 60 to 230 and cost more
per pass. A later pass should cap the passes, not the candidates, for an
annihilator below dimension 10: nothing was found in any of the small ones.

The parent `pool.map` delivers results in order, so the journal and the log
stalled for two hours behind those entries while ten workers sat idle with
their results buffered; the run was not stuck, but it looked stuck. The next
runner should use `as_completed`.

## Pass clean: 453 targets at five times the earlier budget

Selection: every entry with a `clean` verdict in a prior annihilator audit
(the September sweep at its budget, the October sweep at 40,000 candidates)
that is still uncertified and on the board, re-attacked at 200,000 candidates
per side and block with seed 12. Record:
`research/audits/annihilator-targeted-2026-11-28-clean.json`. 21.1 CPU-hours
on 12 workers, 2.1 hours of wall time.

| verdict | entries |
|---|---|
| clean | 453 |
| side tightened | 0 |
| distance refuted | 0 |

The 453: 223 generalized bicycle, 62 pair-partition CPM, 50 bivariate
bicycle, 29 tile, 16 2BGA coset, 73 other; n from 8 to 1,000, 144 of them
in [600, 800). Nothing moved. Five times the candidate budget and a fresh
seed found no logical below either side's claim in any block annihilator of
any entry the earlier sweeps had cleared, which says the attack's reach on
this board is a property of the distribution it samples and not of how many
samples it draws: the entries it can move, it moves within the first few
thousand candidates (the information-set column of the tables above tops out
at 3,281), and the ones it cannot move at 40,000 it cannot move at 200,000.
The same 17 slow entries took 82 percent of the time (`786-8-27` 7,601 s,
`784-8-27` 7,454 s, `628-24-32` 5,288 s, `696-48-24` 5,134 s,
`700-146-20` 4,633 s).

## What the next searcher should know

- The attack keeps paying only on the affine two-block (Kasai) construction:
  this pass's three refutations and four of its eleven tightenings are that
  family, as were the September refutations. The 218 generalized-bicycle and
  62 pair-partition entries it attacked are clean at 200,000 candidates, and
  the clean pass below says what a fivefold deeper budget adds on the entries
  the earlier sweeps cleared at 40,000.
- Stabilizer entries (166 here) are out of the attack's scope, not clean.
  A symplectic analogue would split the (A | B) matrix's columns the same
  way; nobody has written it.
- Cap passes rather than candidates for annihilators below dimension 10, or
  the k <= 8 entries dominate the bill.
- `research/audits/README.md`, "Filing a distance revision", is the route
  the three revisions took; `research/revision_harvest.py` does the same for
  random-information-set witnesses and its `apply_revision` was reused here
  for the file moves and the folded notes.
