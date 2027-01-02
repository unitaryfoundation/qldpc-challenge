# pairpartition-cpu-enum-2026-11: pair-partition and non-abelian LP enumeration at n <= 600, CPU screen feeding the GPU pass

## What was asked

Issue #6184: re-enumerate pair-partition and Pauli-CPM constructions from seeds
and screen them at 2,000,000 trials, leaving a durable staged survivor list and
a `verify/ris_gpu.py` manifest for the GPU pass, with no submission from CPU
numbers. Scope: irregular 4 x 10 pair-partition lifts over Z_m with m <= 60
and non-abelian lifted products with 1 x 2 bases over the ZSZ groups at check
weight 6 and 7; n <= 600, max check weight 9, d >= 7 (d >= 19 for the weight-8
lifts); 250 CPU-hours. Runner: `run.py`; constructors: `pp_irregular.py`
(pair-partition), `research/kit/nonabelian_lp.py` (lifted products); pairing
search: `find_pairings.py`.

## The 4 x 10 irregular pair-partition templates are rigid

The pair-partition rule (Okada and Kasai, arXiv:2607.14091) asks, for every
X-check row i and Z-check row j, for a perfect matching of the block columns
both rows occupy with equal exponent differences on paired columns. That is a
linear system over Z_m in the exponents. A 4 x 10 template with check weight
8 (each row missing a distinct pair of columns) has 64 present exponents and
52 pairing equations; weight 9 (each row missing a distinct column, the X and
Z rows different columns so that every cell shares an even number) has 72
and 64. The system always has the 17 trivial solutions (a shift per row and
per column), and 64 - 52 - 17 and 72 - 64 - 17 are both negative, so a
generic pairing leaves no exponent freedom at all: every solution is a shift
solution, in which every two block columns of one mask pattern lift to equal
columns of H and the code has a weight-2 logical. The only way out is a
pairing whose equations are dependent. `find_pairings.py` tried 3,000 random
weight-8 pairings and 6,000 weight-9 pairings (and a variant that never
repeats a pair within a row or a column of cells, since a repeated pair
forces a block 4-cycle): 3 weight-8 pairings and 0 weight-9 pairings left any
freedom. Those 3 have nullity 34 or 35, so 17 or 18 dimensions beyond the
shifts, and each of them repeats a column pair within a row of cells (9 to
12 repeats on the X rows, 8 to 11 on the Z rows), which is where the
dependence comes from and which forces a block 4-cycle on every draw. Over
the 54 lift sizes m = 7..60 and 1,500 exponent draws per pairing and size,
`run.py` built no code: 94 percent of the draws were rejected for a block
4-cycle and the rest for equal block columns. So the 4 x 10 templates are
rigid or 4-cycle-forced, and the pair-partition arm is empty rather than a
handful.

The board's irregular pair-partition entries avoid this with wider
templates: the 5 x 12 "pair-complement-2" template of codes/996-166-32.json
has 80 present exponents and a pairing whose 80 equations have 27 dependent
directions (its note records a 27-dimensional solution space, 6 beyond the
shifts), and codes/994-142-38.json uses a 6 x 14 "pair-closed" template.
Those pairings were designed, not drawn. So the first family of the issue, as
written, yields nothing, and the lifted-product arm carried the campaign.

## What was spent

Two runs on 2026-11-28 from the same commit, 12.4 CPU-hours of the 250
declared, 4,663 of the 2,000 candidates the budget declared (the screen was
cheap enough to run past the count):

| run | flags | generated | kept after dedup and connectivity | screened | wall |
|---|---|---|---|---|---|
| 1 | `--lp-per-w 500 --lp-profiles w6,w7 --gen-seed 0` | 1,000 | 869 | 869 | 1,621 s |
| 2 | `--lp-per-w 1000 --lp-profiles w6,w8,w9,w9b --gen-seed 61842` | 4,000 | 3,794 | 3,794 | 6,293 s |

Both runs asked for the pair-partition templates (`--templates
weight-8,weight-9`); the weight-9 template has no pairings file because the
search found none, and the weight-8 template built no code (above). Every
candidate stopped at the first rung, 20,000 `gf2_fast` trials per side at
pair depth 8, because none read at or above its threshold; the 200,000 and
2,000,000 rungs ran on nothing. `summary.json` is the merged ledger of both
runs (one experiment per screened code, 3 MB), with the five negative results
below as `negative_results`.

## What ran

The lifted-product arm: non-abelian lifted products with a 1 x 2 base over
the 326 ZSZ groups Z_l1 x|_q Z_l2 (l2 <= 8) with 5|G| in [60, 600], from
`research/kit/nonabelian_lp.py`, in five base-entry-weight profiles. The
threshold for a code is the smallest d at which [[n,k,d]] with its check
weight is not dominated in its unrestricted cell by the board of 2026-11-28
(`frontier.dominators`), floored at 7 for the family.

| profile | base entry weights | check weight | codes | groups | lightest logical, max (median) | threshold, median (range) | within one of the threshold |
|---|---|---|---|---|---|---|---|
| w6 | [[2,2]], [[2,2]] | 6 | 1,285 | 325 | 6 (3) | 7 (7 to 8) | 25 |
| w7 | [[3,1]], [[3,1]] | 7 | 430 | 230 | 4 (4) | 7 (7 to 9) | 0 |
| w8 | [[3,2]], [[3,2]] | 8 | 966 | 308 | 10 (4) | 15 (7 to 21) | 1 |
| w9 | [[3,3]], [[3,3]] | 9 | 991 | 308 | 16 (7) | 15 (7 to 22) | 4 |
| w9b | [[3,3]], [[3,2]] | 9 | 991 | 306 | 11 (5) | 15 (7 to 22) | 0 |

Dedup against the batch and the board by fingerprint dropped nothing;
connectivity dropped 131 and 206 disconnected lifts in the two runs.

## Results

No candidate survived the screen, so no witness was staged and nothing was
submitted. The nearest misses sit one below their threshold: at weight 6,
[[600,126]] and three [[600,124]] codes over ZSZ(15,8,q) read 6 against 7
(twenty-five w6 codes in all read 6 against 7); at weight 8, [[160,32]] over
ZSZ(4,8,3) read 8 against 9; at weight 9, [[405,81]] over ZSZ(27,3,19) read
14 against 15, [[340,68]] over ZSZ(17,4,16) and [[330,66]] over ZSZ(33,2,23)
read 12 against 13, and [[140,28]] over ZSZ(7,4,6) read 8 against 9. The
weight-6 ceiling held at every one of the 325 groups: no code of the
profile read above 6, one below the lowest threshold in range, so the
profile cannot reach the frontier at n <= 600 by any choice of group. A
lifted product inherits logicals from its two component codes, so its
distance is at most theirs, and with a 1 x 2 base of two-entry blocks those
component codes are short; the base, not the group, is what to change.

449 of the 4,663 screened codes carry the Weisfeiler-Leman signature of a
board entry (35 distinct entries, `320-64-14` 43 times, `320-64-10` and
`210-42-12` 35 times each), and 444 of those read lighter at 20,000 trials
than the matched entry's distance. They are not permutations of those
entries: `research/kit/equivalence.py` (`decide_pair`, the permutation
audit's decider) separates all eight sampled pairs by the dimension or the
weight enumerator of the intersection of the X and Z row spaces, in both
orientations. The WL signature does not separate members of this family
that share a base shape and a group, which the dedup oracle's WL stage
should be read with: a WL match here is a family resemblance, not a
duplicate, and it is not a refutation of the matched entry either.

## Survivors and the GPU manifest

None. `gpu_manifest.json` beside this report is the `verify/ris_gpu.py`
manifest the GPU pass would have read (recover mode, 300,000,000 trials,
seed 51, pair depth 24), with an empty `codes` list; it is committed so the
pass that was planned on the issue has its record. `survivors.json` of both
runs is the empty list and is not committed separately.

## What the next searcher should know

- The 1 x 2 base is the limit, not the group. The weight-6 profile tops out
  at 6 at every one of 325 groups, and the weight-9 near misses are all one
  below their threshold. A 2 x 2 or 1 x 3 base at the same groups is the
  next thing to try, starting from the four weight-9 near misses named
  above; `sample_nonabelian_lp` takes the base shape as `A_w`, `B_w`.
- Irregular 4 x 10 pair-partition templates cannot be drawn. Any template
  whose pairing equations are generic is a shift solution, and the only
  pairings with freedom repeat a pair and force a 4-cycle. A pair-partition
  search needs a wider template with a designed pairing, as the board's
  5 x 12 and 6 x 14 entries have; `find_pairings.py` is the tool to test a
  proposed pairing's nullity before drawing from it.
- A WL-signature match against the board is not a duplicate in this family;
  decide it with `research/kit/equivalence.py` before dropping or keeping a
  candidate on that flag.
- `run.py --templates "" --lp-profiles ... --lp-per-w N` reproduces the
  lifted-product arm; the run directory under the staging area holds
  `after-screen.jsonl` with every code's spec, lightest reading, and
  threshold, and `summary.json` here carries the same per-code ledger.
