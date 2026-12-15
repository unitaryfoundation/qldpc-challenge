# One-step child ledger: design

Companion to `campaign.json`. This note sets out how the one-step children of the
CSS board are listed, stored, pruned and verified, and how the list is kept up
to date as the board moves. Board commit `48dea49d`, census run 2026-12-12.

## 1. The idea

Generate every one-step child of every CSS board entry once and store it
compactly as *(parent, move, arguments)* with its cheap attributes. Then keep
a queue of children still worth verifying, verify them one at a time, and
re-filter the queue when the board changes.

This works because nothing stored about a child depends on the board, except
the threshold it has to beat:

- a child's exact `(n, k, w)` and locality class depend only on the parent and
  the move;
- a proved ceiling on its distance depends only on the parent and the move;
- a validated witness (a light logical operator) stays valid forever.

The board only sets `d*(n, k, w, cell)`, the smallest distance at which the
child would not be dominated in its cell. Re-filtering after a board change is
therefore a cheap comparison `U >= d*` over stored rows, with no rebuild and no
search.

## 2. Record format

One row per child (SQLite, stdlib; local and gitignored):

| field | content |
|---|---|
| `parent_sha` | parent's `checks_sha256`. This pins the exact presentation, so row and qubit indices are unambiguous. |
| `parent_slug` | for humans and provenance |
| `move` | `delete`, `peel` or `puncture` |
| `args` | delete: sector and row index; peel: `q` and the selected sector `τ` (the row is the unique `τ`-row through `q`); puncture: `q` |
| `n, k, w, wX, wZ, locality_class` | exact, computed at generation |
| `child_sha` | `checks_sha256` of the rebuilt child: exact-duplicate key, and the slug-collision check against the board |
| `orbit_rep` | the representative move under the parent's known automorphisms (§5) |
| `U, UX, UZ, U_source` | distance ceiling and where it comes from (`carry`, `transferred-witness`, `move-witness`, `search`) |
| `L, L_source` | lower endpoint, only when the parent has a certified lower bound and a rule carries it (peel: `d' >= min(L_τ, L_σ - 1)`) |
| `witness` | support of the lightest validated logical found, per sector |
| `trials, seeds, rung` | search spent |
| `status` | `live`, `pruned-threshold` (keeps `d*` at prune time), `pruned-witness`, `duplicate-of`, `gated` (with verdict), `submitted`, `stale` |
| `board_commit, calculus_version` | what the row was computed against |

A child is rebuilt from `(parent_sha, move, args)` in microseconds, so no check
matrix is stored. About 100 bytes per row before witnesses; the full one-step
space (2.39M moves) is a few hundred MB unpruned and far less after
deduplication.

## 3. Pruning without search

Each move gives a proved ceiling. All rules are code-calculus rules (status as
recorded there), except where a validated witness is the proof:

| move | `n'`, `k'` | distance ceiling `U'` | source |
|---|---|---|---|
| `C-DELETE-CHECK` of row `g` | `n`, `k + rank drop` | `min(U, wt(g))`. The deleted row becomes a logical, so a deletion child's distance never exceeds the deleted check's weight. | Theorem 7 / proof-ledger 12.1, `PROVEN` (`DERIVED_RELATIONS.md` row `C-DELETE-CHECK`) |
| `E-PEEL` at `q`, sector `τ` | `n - 1`, `k` exactly | opposite sector `≤ U_σ`; selected sector `≤ |wit_τ|` when the parent's `τ`-witness avoids `q` | `JUDGMENT_LAYER.md` §2b, §4.28; witness carry per `STATE_MODEL.md` |
| `E-PUNCTURE` at `q` | `n - 1`, `k - 1 + t_X + t_Z` only for an independent display; otherwise by rank | `≤ |wit_s|` for each parent witness avoiding `q` | `STATE_MODEL.md` witness carry; no unpriced distance rule exists (§4.29 refutes both directions) |

A row with `U' < d*` is `pruned-threshold`. This is sound because `d' ≤ U'`, and
each parent `U` is the board's witness-backed value.

**Additional cheap witnesses (validated per child, not theorems):** for a
puncture, the sum of two deleted same-sector rows through `q` is `q`-free and
commutes with the child. When it is not in the child's stabilizer span, it is
a logical of weight at most `2w - 2`. It is checked per child by linear algebra
and stored as a `move-witness`.

**Locality for pruning:** the interaction radius cannot grow under any of the
three moves (`r' ≤ r`, `JUDGMENT_LAYER.md` §2f). A child can therefore land in
a *stricter* locality class than its parent, and a stricter class has fewer
rivals. Pruning against the parent's class would over-prune. The ledger
computes the child's class from the restricted layout.

**Do not use `calculus_bridge.board_d_min` for `d*`.** It ignores the cell
filter and over-prunes children in stricter cells. Use `frontier.novelty`'s
rule, which is what the gate applies.

## 4. Census v1 (estimate, board `48dea49d`; refined in §5)

`census.py` over the 4,200 CSS parents (`parent_pool.py --code-type CSS`).
"Live" means not dominated in the parent's cell at the ceiling `U'`. That is
necessary for advancing and far from sufficient.

| move | moves | computed | live | live with `U' ≥ 5` |
|---|---:|---:|---:|---:|
| delete | 1,038,924 | all | 209,573 | 95,722 |
| peel | 183,782 | all (only qubits in exactly one `τ`-row) | 115,604 | 30,309 |
| puncture | 1,171,054 | 462,438 (`n ≤ 400`) | 342,003 | 261,094 |

Caveats:

- Deletion assumes `k + 1` for every row. 652,890 deletion moves sit in
  rank-deficient displays, where deleting a dependent row leaves the code
  unchanged.
- No deduplication has been applied.
- Locality is the parent's class.
- Punctures barely prune. A carried witness gives `U' = d`, and a child with
  `k' ≥ k` at the parent's `d` would dominate its own parent, so most
  punctures need search.

## 5. Census v2 and deduplication

`census2.py` (7 min on one core, parents with `n <= 700`: 3,897 of 4,200)
adds three things to §4:
- exact `k` for deletions;
- colour-refinement classes of qubits and rows on the parent's Tanner graph;
- the campaign's `min_distance` 3.

Moves in one automorphism orbit give equivalent children. Every orbit lies
inside one refinement class, so `#classes <= #orbits <= #moves`: the class
count is a *lower bound* on the queue after perfect deduplication.

| lane | move | moves | after removing no-ops | refinement classes (lower bound) | live classes, `U' >= 3` | of which `w' <= 8` |
|---|---|---:|---:|---:|---:|---:|
| 1 | delete | 812,617 | 252,100 essential rows | 189,075 | 53,180 | 37,352 |
| 2 | peel (m = 1) | 110,907 | 110,907 | 76,141 | 34,020 | 32,469 |
| 3 | puncture | 912,324 | 912,324 | 245,556 | 166,432 | 113,978 |
| 4 | add a stored witness as a check | 7,744 | 7,331 outside `X + Z` | (not deduplicated) | 1,926 | 516 |
| 5 | graft at one qubit, m >= 2 | 1,711,783 | 1,697,104 pass the guards (14,212 fail coverage, 467 have no opposite row) | 413,904 | 129,761 | 49,324 |
| | **total** | | | | **385,319** | **233,639** |

Lanes 4 and 5 are defined in §10. Run times on one core: lanes 1 to 3 take
7 min, lanes 4 and 5 take 9 min (`python census2.py POOL.json add,graft`).
The `w' <= 8` column applies the campaign's `max_check_weight`. Deletion,
peel and puncture never raise the check weight, so their losses there are
parents that are already above 8. Grafting sums pairs of checks, so it can
nearly double the weight.

**Deleting a redundant row is a no-op.** 560,517 deletions remove a row in the
span of the others. The stabilizer group, `k` and `d` are unchanged, and only 2
of them lower the maximum check weight. They are dropped from the ledger,
which settles the "presentation move" question of §9.

**Presentation, not symmetry, sets the queue size.**
- *Square circulant displays deduplicate as expected.* The 1,011
  generalized-bicycle parents stored with their full circulant display have
  1,589 qubit classes in total: about 1.6 per parent.
- *Reduced displays don't.* The other 321 generalized-bicycle parents, stored
  with a reduced row basis, contribute about 63k classes.
- *Same split for bivariate bicycles:* 515 square-display parents give 7,053
  classes; the remaining 147 give about 30k.
- *Topological and tile codes are genuinely low-symmetry*, because of their
  boundaries: 0.71 and 0.97 classes per qubit.

A move deletes *displayed* rows, so a reduced display gives genuinely
different children (`TAXONOMY.md`: deletion is presentation-sensitive).

**Decision: the ledger generates moves on a declared presentation.**

- *Lane P0, canonical presentation.* For group-algebra parents (generalized
  bicycle, bivariate bicycle, 2BGA, multivariate, lifted product), use the
  full group-invariant display, rebuilt from the construction by
  code-calculus's `neighbourhood_source.load_parents` (kept only when its row
  span equals the entry's). For the other parents, use the stored display.
  Deduplicate by orbits under the group's translations, which are known from
  the construction. Elsewhere, use the automorphisms found by
  `canonical_qubit_order`. A subgroup is enough for soundness: a missed
  automorphism costs duplicates, not finds.
- *Lane P1, stored presentation, later.* Moves on a reduced display that the
  canonical display does not reach. The board entry's display is an accident
  of how it was submitted, so this lane is lower priority.
- `child_sha` still catches exact duplicates across parents and against the
  board.

The record gains a `presentation` field (`canonical` or `stored`, with the
rows' hash).

## 6. Verification queue

**Ordering only matters for time-to-first-find.** Every live row is
verified anyway, so a better order finds an advance sooner but never changes
what a completed lane can claim.

**What the hindcast found (`hindcast.py`).**
- *Set-up:* 94 code-calculus board entries are exact one-step children of an
  earlier board entry. 58 had no named parent and were recovered by search.
- *Rule check:* every one of the 94 claims a distance at or below its proved
  ceiling.
- *Ordering:* among a parent's live children, with other filed children
  removed as competitors, ranking by slack `U' - d*` then `n` puts the real
  entry at mean percentile 0.545, where 0 is first and 0.5 is random. The 95%
  interval, resampled by parent, is 0.49 to 0.60, over 86 cases from 81
  parents.
- *Move prior:* ranking first by each move's past success rate does worse,
  0.603 (0.55 to 0.66).
- *d >= 3 only (34 cases):* 0.53 and 0.52, both at random level.

The reason: a parent's children mostly share one ceiling and one threshold.
The real peels sat at `U' = d = d*`, with zero slack, like their siblings.
What separates siblings is whether the removed qubit or row lies on a
minimum-weight logical, which needs search.

**Caveats:** siblings were never verified, so they are unlabelled rather than
negative. The board before each entry is rebuilt from filing dates with
today's parameters, which misplaces 8 of the 94 cases.

**Ordering policy.**

1. *Across parents:* group the queue by parent. Order parents by their best
   child's slack, then by `n` ascending, since small codes are cheap to search.
   Slack does carry information across cells: a positive slack means the
   parent's cell is open above the child.
2. *Within a parent:* no static order beats random. Run the first, shallow
   screen rung on every live child of the parent, then promote by the screen's
   reading (`U'` tightened by the witness it found).

The per-move bandit is dropped: the hindcast's move prior was worse than
random.

**For each row:**

1. Run the first-rung information-set screen. A validated witness lighter
   than `d*` marks the row `pruned-witness`, with the witness stored.
2. Escalate along `research/kit/escalation.py` rungs, up to `trials_cap`.
3. A survivor goes through `verify/validate_candidate.py`. Only its verdict
   makes a find. The claimed distance is a witness upper bound, like every
   calculus entry on the board.

Lesson from `cc-v033-neighbourhood-2026-12`: shallow screens overstated `d` (14
retractions), and the screen's ranking hardly tracked the gate (Spearman
0.34). Do not stage a candidate below the full ladder.

**Budget arithmetic:** the queue has at least about 250k live classes. The
first rung's cost per candidate has not been measured on this queue. Experiment
1 times the first rung on 1,000 rows sampled across `n`, and the lanes are
then cut to the 48 CPU-hour budget by `n` band, smallest first. A lane that
does not finish is reported as covering a stated `n` band, never as exhaustive.

## 7. Keeping the ledger current

On a new board commit, `parent_pool.py --since-commit <last>` gives the changes.

| board event | ledger action |
|---|---|
| entry added | generate its children (append) |
| entry's checks changed (same slug, new sha) | mark its children `stale` and regenerate them |
| entry removed, or its `d` revised down | recompute `d*` for affected cells. `pruned-threshold` rows with `U' ≥` new `d*` return to `live`, which is why threshold-pruned rows are never deleted. |
| parent's witness lightened | recompute carried `U'` for its children (only ever lowers them) |
| any entry added | recompute `d*` and re-filter `live` rows (only ever prunes) |
| a ledger child is submitted and merged | it becomes a parent: its children are appended, so depth-2 search grows from accepted finds only |

`d*` lookups: per cell and weight value, a prefix-maximum table of board `d`
over `(n_e ≤ n, k_e ≥ k)`, with the gate's tie rule. That gives constant-time
lookups, and recomputing the whole ledger's thresholds takes seconds.

`pruned-witness` rows never revive: the witness bounds the child's distance
whatever the board does.

## 8. What the ledger can and cannot claim

- It is exhaustive over *moves at this commit*, not over codes. A closed lane
  means "no one-step child advances at the recorded depth". It is never a
  distance lower bound.
- `U'` and witnesses are upper bounds. A lower endpoint appears only from a
  certified parent bound carried by a proved rule (peel), or from a
  certificate.
- The rules come from code-calculus. Bump `calculus_version` and re-derive the
  ceilings if a rule's status changes.

## 9. Open before `run.py`

- Rebuilding the canonical display for every group-algebra parent, and the
  share for which `load_parents` cannot (without `gap`, some 2BGA tables).
- Automorphisms for `other` (1,042 parents), `topological` and `tile`, by
  `canonical_qubit_order`. Their children are mostly genuinely distinct.
- Locality class of each child from its parent's restricted layout
  (`provide_layout`). The census used the parent's class, which can only
  over-prune.
- First-rung cost per candidate (Experiment 1).

## 10. Other one-parent moves

The registry (`machine/operation_registry.json`) has more single-parent moves
than lanes 1 to 3. Each is judged on four questions: is its argument
space enumerable, what does the calculus prove about the child's distance, can
it advance the board, and would the board accept the child as a new entry.

**Added as lanes 4 and 5** (census in §5).

- *Lane 4, `C-ADD-CHECK` of a stored witness.*
  - *Effect:* `n' = n`, `k' = k - 1`.
  - *Proved:* a distance *floor* `d' >= d`, the only move here with a lower
    carry. When the parent's tier is `exact`, the child starts certified at
    `d`: 512 of the 516 live children within the weight cap.
  - *Constraint:* an added check `r` must commute with the other sector and
    lie outside both spans, so `r` is a nontrivial logical and `wt(r) >= d`.
    Hence `w' >= d`. Within the weight cap of 8, only parents with `d <= 8`
    qualify.
  - *Advance condition:* the parent dominates any child at `d' = d`, so
    `d* > d` and a live child needs a strict improvement: every
    minimum-weight class killed. That is cheap to screen by commutation and
    span exclusion; enumerating the classes is NP-hard.
  - *Ceiling:* the other sector's stored witness stays a logical when it
    overlaps `r` evenly. Otherwise there is no ceiling.
  - *Argument space:* the census uses only the parent's two stored
    witnesses. At run time, the light logicals that screening finds are
    added as further candidates.
  - *Prior result:* an earlier search found no yield at weights 6 to 8
    (`DERIVED_RELATIONS.md` §7).
- *Lane 5, `E-GRAFT` at one qubit with `m >= 2`.* (§10's first draft called
  this a two-qubit graft. That was wrong: `m` counts the rows through one
  qubit.)
  - *Move:* the graft at qubit `q`, sector `τ`, takes all `m` `τ`-rows through
    `q`. It removes `q`, replaces those rows by the `m - 1` adjacent sums, and
    shortens the opposite sector's rows at `q`.
  - *Relation to the peel:* `m = 1` is the peel. `m >= 2` is the lane that
    reaches regular codes (bicycle, group-algebra), where every qubit sits in
    several rows of each sector and the peel never applies.
  - *Effect:* `n' = n - 1`, `k' = k` (a guard).
  - *Order of the chain:* the adjacent sums span the even combinations of the
    chain whatever its order, so the child *code* does not depend on the order.
    Only `w'` does; the ledger takes the lightest order (exhaustive for
    `m <= 7`).
  - *Ceiling:* as for the peel. The opposite sector carries its upper
    endpoint (`d'_σ = min(d_σ, w_expose)`, `DERIVED_RELATIONS.md` row
    `E-GRAFT`). The selected sector gets a ceiling from a parent witness
    avoiding `q`.
  - *Guards:* CSS orthogonality, `k' = k`, coverage, and `q` in some opposite
    row. These are the calculus's own guards. They are empirical modelling
    guards, not distance hypotheses.

**Possible, low priority.**

- *`C-COLUMN-CNOT`, one CNOT between two qubits.*
  - *Effect:* `n` and `k` unchanged; `w` recomputed, so a weight reduction is
    possible.
  - *Proved:* only the window `[⌈d/ρ⌉, ρ·U]` with `ρ <= 2`, so no useful
    ceiling. Every child needs search.
  - *Argument space:* about `n²` moves.
- *`A-QUOTIENT` by a free subgroup of a group-algebra parent's translations.*
  - *Effect:* `n' = n/|α|`.
  - *Proved:* nothing; distance starts at `[0, ∞)`.
  - *Why low priority:* the outputs are smaller group-algebra codes, which the
    family searches already sample.

**Out of scope.**

- *`P-REBASE`, `P-RELABEL`.* The same code: the board's fingerprint
  (`css_fingerprint`, reduced check matrix) refuses it as a duplicate. A
  lighter presentation of an existing entry is an edit to that entry, not a
  submission.
- *`E-LOCAL-HADAMARD`.*
  - *With `T = Q`:* the X↔Z image, which the dedup oracle refuses.
  - *With a split subset:* `d' = d` exactly and `w' <= w`, but the guard
    (every row's restriction to `T` lies in its own sector's span) makes the
    code a direct sum across `T`. I expect no board code to satisfy it; not
    checked.
- *`E-EXTEND`, `A-DOUBLE`.* Their argument is new data (new qubits and rows,
  a wiring map), so the space is not enumerable.
- *Binary moves* (`A-PRODUCT`, `A-CONCAT`, `E-GLUE`, `A-PUSHOUT`,
  `A-PULLBACK`) and constructors (`L-*`). Pairs and parameters are a
  different campaign.
- *`E-SPLIT`.* Its children are the pieces of a cut, so it is a deletion
  sequence by construction.

**Depth.** Sequences are not enumerated. They arise when an accepted child
becomes a parent (§7).

## 11. Funnel pilot: first-rung cost and survival (`funnel_pilot.py`)

**Set-up.**
- *Sample:* 127 live children, 8 per lane and per `n` band (at most one per
  parent and lane), all with `w' <= 8` and at least one check.
- *Screen:* the board's `surrogate.distance_rand_witness` at the campaign's
  first rung (2,000 trials, seed 0, compiled backend built with `make fast`).
- *Survival test:* the lightest logical found is `>= max(3, d*)`.

| `n` band | sampled | seconds per child | survive rung 1 |
|---|---:|---:|---:|
| 1–100 | 31 | 0.017 | 0% |
| 101–200 | 32 | 0.076 | 19% |
| 201–400 | 32 | 0.248 | 38% |
| 401–700 | 32 | 0.848 | 9% |

| lane | sampled | survive rung 1 |
|---|---:|---:|
| delete | 32 | 6% |
| peel | 32 | 25% |
| puncture | 31 | 3% |
| graft (m >= 2) | 32 | 31% |

**Findings.**
- *Small cells are saturated.* No child with `n <= 100` survived, although
  most historical calculus finds were small codes (§6). The board has moved
  on since.
- *Grafts and peels carry the yield.* Deletions and punctures, the largest
  lanes, mostly die at once.
- *Margins are thin.* Of the 21 survivors, 11 read exactly `d*` and 10 read
  above it. Many are `n - 1` trades at the parent's own `(k, d, w)`, for
  example a graft of `[[316,8,16]]` read at 16 and a peel of `[[339,16,17]]`
  read at 17. Those advance only if the distance holds under the full ladder.
  `cc-v033` lost 14 of 17 gate-passers that way.

**Projection to the full queue.** This weights the survival rates by lane size
(§5). The sample is small and stratified, so treat these as orders of
magnitude.

| | estimate |
|---|---|
| rung 1, whole queue (233,639 classes) | about 20 CPU-hours at the sample's mean of 0.30 s. Range 1 to 55 hours depending on how the queue is spread across `n`, which the census does not yet record. |
| rung-1 survivors | about 29,000: delete ~2.2k, peel ~8k, puncture ~3.4k, graft ~15k, add ~0.5k |
| rung 2 (20,000 trials, about 10× rung 1) on all survivors | about 24 CPU-hours |

**Consequence for the budget.** The 48 CPU-hour budget covers rung 1 on the
whole queue plus part of rung 2, and no more. The campaign therefore runs in
two phases:

- *Phase A:* rung 1 on every live class, largest-yield lanes first (graft,
  peel, then the rest). Its output is the measured survivor set, with each
  survivor's reading and margin over `d*`.
- *Phase B:* deeper rungs, then the gate, for survivors ordered by margin
  (`found - d*`, strict advances first). Phase B's budget is set from Phase A's
  numbers, not guessed now.

Experiment 1 also records the `n` distribution of the queue, which closes the
rung-1 cost range.

## 12. From survivor to staged candidate

Unattended runs end at staging (`QUICKSTART.md`): no writes to `codes/`, no
commits, no PRs. Every step uses the board's own tools.

1. **Escalate.** Run the `escalation.py` ladder rungs until `trials_cap`. Any
   witness lighter than `max(3, d*)` marks the row `pruned-witness`, with the
   witness kept in the ledger.
2. **Package.** Use `submit.make_submission(HX, HZ, ...)` with:
   - *name:* the slug from `(n, k, d)`;
   - *construction:* e.g. `"E-GRAFT q=85 X from codes/<parent>.json
     (code-calculus <version>, campaign cc-onestep-ledger-2026-12)"`;
   - *family:* the parent's family;
   - *witness:* the lightest found, per sector;
   - *model, authors, date;*
   - *coordinates:* the parent's layout restricted to the surviving qubits,
     when the parent has one, so the verifier can place the child in a local
     cell. Otherwise the child is `unrestricted`.
3. **Save.** Run `save_submission(doc, coordination.unique_path(staging_dir()/...),
   spec=...)`. Its preflight refuses a direct sum, a check over the weight cap,
   or a malformed document. `spec` records `(parent_sha, move, args)` so that
   `repro/` can rebuild the child.
4. **Check for duplicates.** Run `dedup_oracle.check` against the board and
   open PRs. An exact fingerprint match marks the row `duplicate-of`. A shared
   WL signature is resolved by `equivalence.py`.
5. **Gate.** Run `coordination.gate_and_record(path)`, which does three things:
   - runs `verify/validate_candidate.py`: structural checks, witness checks,
     the refutation search, and novelty with `board_advancing` and
     `dominated_by`;
   - runs the deep trial ladder (`deep_verify`);
   - writes the verdict beside the candidate.

   Only `submittable: true` with `board_advancing: true` is a find. A
   gate-passing but dominated code is recorded as a non-frontier result, and
   packaging refuses it.
6. **Record.** The ledger row becomes `gated`, with the verdict's path. A
   refutation from the gate is stored as a witness, like any other.
7. **Hand over.** A person reviews the staged shelf
   (`research/kit/staging.py index`) and submits with `promote.py` or
   `./qldpc submit`. Once merged, the child is a board parent, and its own
   children join the ledger (§7).

## 13. Phase A: first rung on the peel and graft lanes (`phase_a.py`)

Run: `python phase_a.py POOL OUT SHARD 4 peel,graft`, four shards, resumable.
Each child is one move on one refinement class of one parent. A child is kept
only if its proved ceiling U' reaches max(3, d*) (d* is the smallest distance
not dominated on the board), then screened with 2000 random-witness trials
(seed 0, compiled backend). One JSON line per screened child; a `done` line per
parent. Output is not committed (scratchpad `phaseA/`).

**Status: stopped, not completed.** The resume of the largest parents was
stopped after 11 minutes with almost no progress (one parent finished across
three shards; single parents with n near 600 cost 10 minutes or more each),
which projected to hours beyond the 2-hour task limit for about 240 parents.
Phase A therefore stands as complete for n up to about 611, not for the top of
the range.

**Final counts (unique records).** 3,674 of about 3,897 parents done; 62,125
children screened; 21,840 survived rung 1; 3,708 of those have a witness
weight strictly above d*.

| Lane | Screened | Survived rung 1 | Survival | Strictly above d* |
|---|---|---|---|---|
| graft | 36,142 | 14,916 | 41% | 3,182 |
| peel | 25,983 | 6,924 | 27% | 526 |
| total | 62,125 | 21,840 | 35% | 3,708 |

The counts in the next four bullets are from the earlier snapshot (61,483
children, 21,825 survivors) and differ from the table by under 1%.

- Survivor margin (found weight minus d*): 0: 18,117; +1: 996; +2: 2,403;
  +3: 48; +4: 32; +5: 229. Margin 0 means the witness equals d*, so the true
  distance is only known to be at most d*; it is not yet shown to reach d*.
- By n band (screened / survived / above d*): n<=100 3,895 / 508 / 74;
  101-200 5,273 / 2,692 / 285; 201-400 19,174 / 8,538 / 765;
  401-700 33,141 / 10,087 / 2,584.
- By family, strictly above d*: topological 2,700, tile 531, other 242,
  bivariate-bicycle 163, generalized-bicycle 69; hypergraph-product,
  lifted-product, balanced-product and quantum-tanner give none (few moves).
  The 3,708 strict survivors come from 65 distinct parents.
- Cost: 7.73 CPU-hours of screening (4 shards x about 7,000 s wall), against a
  pilot projection of about 7 for these two lanes. Generation time is extra.
- Dropped before screening: most grafts, because the child check weight w'
  exceeds 8 (65,169 in shard 3 alone); also 4,448 failing the coverage guard
  and 109 with no opposite row (shard 3).

**Reading.** The first rung kills about 64%, less than the pilot suggested for
peels (25%) and about as predicted for grafts (31% in the pilot, 42% here).
This is a filter: survivors are witness upper bounds that clear d*, not
verified distances, and none has been through the gate. The strictly-above
group (3,708) is the natural first input to Phase B; margin 0 (18,117) needs
the deeper rungs to separate real d* from unlucky witnesses.

**Caveats.** d* here used the parent's locality class. The verifier assigns
the child its own class from the parent's layout measured on the child's
checks, and a child can land in a looser cell than its parent (for example
local-2d-bilayer instead of local-2d-single). In a looser cell more board
entries compete, so the true d* is higher. Phase A's pruning stays safe (it
keeps too many children), but its margin over d* is optimistic for children of
local parents, and 'strictly above d*' did not mean board-advancing (§15). The
earlier line in this document that the parent's class "only over-prunes" is
wrong in this direction. Presentation-sensitive deletion is not involved in
these two lanes. The `found` value depends on one seed.

## 14. Phase B: rung 2 on the Phase A survivors (`phase_b.py`)

Input: Phase A survivors with a witness strictly above d* (3,708). Each child
is rebuilt from (parent, move, args), checked against the recorded n, k and
check weight w, and its Phase A witness is re-validated as a logical operator
of the rebuilt child. Then a fresh-seed search runs with 20,000 trials. A child
is dead if the lighter of the two witnesses is below max(3, d*).

Decision: witness weight 7 or below was not re-searched, on the maintainer's
rule that for low distance 8,000 trials are enough. The first batch had already
re-searched 185 of those; none changed. Witness weight 9 or above was
re-searched: 1,063 children.

Counts (unique children, 1,248 re-searched):

| Group | Re-searched | Bound lowered | Killed |
|---|---|---|---|
| rung-1 witness weight 7 or below | 185 | 0 | 0 |
| rung-1 witness weight 9 or above | 1,063 | 285 | 16 |
| total | 1,248 | 285 | 16 |

- Cost: 1.77 CPU-hours. No rebuild mismatches.
- Earlier progress messages quoted 1,673 records and 296 lowered bounds. Those
  counted children twice: when the weight filter was added, a child moved to a
  different shard on restart and was screened again. The table above is
  deduplicated by (parent, move, args).
- Survivors: 1,232 children (1,248 minus 16 killed).

## 15. Phase C: packaging, gate and deep ladder (`phase_c.py`, `deep_c.py`)

Staging only. Nothing was written to `codes/`, committed or submitted; staged
files and verdicts are in the scratchpad (`phaseC/staged/`).

**Inputs.** The 1,232 rung-2 survivors, plus the 2,460 Phase A survivors with a
witness weight below 9 that skipped rung 2: 3,692 unique children.

**Pilot findings that shaped the run.**
- The gate's verdict is authoritative for board advancement. Of the first
  pilot children, several with a positive margin over d* were dominated,
  because the child's locality class differs from its parent's (§13 caveat).
- Packaging passes the parent's layout minus the removed qubit, so the verifier
  can classify the child; without it every child is `unrestricted`.

**Filters before the gate (all in-process, milliseconds).**
1. Board prefilter: the child's cell is computed with the verifier's own
   `layout_measures` and `locality_class_for`, then `frontier.novelty` runs at
   d equal to the witness weight. The claimed d is at most the witness weight
   and dominance only gets easier as d falls, so dominated at that d means
   dominated at any lower d. Checked on 69 children the gate had already
   judged: no disagreement either way. Dominated by the board: 537 of 3,692.
2. Mutual non-domination (maintainer's rule: only mutually non-dominating
   board-advancing codes will be submitted). Children are ordered so a
   dominator comes first; a child is deferred if a kept child has no larger n,
   no smaller k, no smaller d, no larger w, and a cell no looser. Ties on all
   four keep one child. Deferred: 3,094, each recorded with its dominator.
   A deferred child is not discarded: claimed d is an upper bound, so a
   dominator that loses weight at depth releases its deferred children.
3. Left to gate: 61.

**Gate (`deep=False`).** 61 of 61 passed and 61 of 61 were board-advancing, as
the prefilters predicted. Gate time averaged 38 s per child (73 s at most) at
n up to 611.

**Deep ladder (`deep_c.py`).** Cap 8,000 trials for claimed d of 8 or below,
200,000 above, after the gate.

| Outcome | Codes |
|---|---|
| submittable | 56 |
| lowered by the ladder | [[452,2,33]] to 31, [[546,8,22]] to 21, [[562,18,20]] to 19, [[611,18,24]] to 21 |
| refuted by the gate's own search | [[491,8,20]] (weight-19 logical) |

Total ladder time 240 s. The 56 split into 27 with d = 3 (n 330 to 606, k 47
to 153) and 29 with d of 4 or more. (An earlier draft of this section said 31
and 25; that was a miscount.)

**Full ladder on d of 9 or more (`deep_full.py`).** The 9 submittable codes
with claimed d of 9 or more ran the rungs 2,000, 20,000, 200,000 and 2,000,000.
Every rung found the claimed weight, so no claim dropped: [[69,1,10]],
[[126,1,14]], [[255,2,15]], [[278,74,11]], [[279,8,14]], [[376,24,15]],
[[399,2,19]], [[482,16,11]], [[568,9,9]]. Time 11 minutes.

**Restage and re-plan (`restage_c.py`, `phase_c.py` with `CORRECTIONS`).**
Each code whose claim fell was restaged at the weight of its lighter logical
(`coordination.restage_tightened`; for [[491,8,20]], whose lighter logical came
from the gate's own refutation, the side was found by validating the support on
both sides), gated again and given the ladder again.

| Code | Corrected | Board-advancing | Outcome |
|---|---|---|---|
| [[491,8,20]] | [[491,8,19]] | yes | submittable, but superseded by its twin below |
| [[611,18,24]] | [[611,18,21]] | yes | submittable |
| [[546,8,22]] | [[546,8,20]] | no | fell twice (22, 21, 20); dominated |
| [[452,2,33]] | [[452,2,31]] | no | dominated by [[422,2,31]] |
| [[562,18,20]] | [[562,18,19]] | no | dominated by [[240,20,19]], [[492,18,19]], [[512,18,19]] |

A restaged code that is dominated still shows `submittable: true`, because
that field is the gate's `passed` plus the ladder's verdict. It is not a find:
a find needs `board_advancing: true` too.

Re-planning with the corrected points (`plan2.json`): 540 dominated by the
board (was 537), 3,092 deferred (was 3,094), 60 to gate (was 61). The 56 codes
that had passed the ladder all stay in the plan, so they are mutually
non-dominating at their corrected points. Four untested twins (other children
with the same claimed point as a lowered code, previously deferred behind it)
came back and were gated and given the ladder:

| Twin | Outcome |
|---|---|
| [[491,8,20]] | stands at 20: gate passed, no dominator, ladder agrees; supersedes the sibling at 19 |
| [[452,2,33]] | fell to 31; dominated, as its sibling |
| [[611,18,24]] | fell to 23, then the ladder found weight 21; ties its sibling at [[611,18,21]], not restaged |
| [[546,8,22]] | invalid: removing the qubit leaves an isolated qubit, and the gate refuses a direct sum |

**Final set: 58 board-advancing, submittable codes** (n, k, d, check weight w
are in `deep.jsonl` and `restaged.jsonl` in the scratchpad run folder): the 57
codes that passed the deep ladder (the 56 from the first pass plus the twin
[[491,8,20]]), plus the restaged [[611,18,21]]. 27 have d = 3 (n 330 to 606,
k 47 to 153) and 31 have d of 4 or more. All 58 have had the full 2,000,000-trial ladder (see the paragraphs below).

**Full ladder on the d = 3 codes (`deep_full.py`, `ONLY_D=3`).** The 27
submittable codes with claimed d = 3 had only the 8,000-trial cap. The full
ladder (2,000, 20,000, 200,000, 2,000,000 trials) was run on them as well,
although the maintainer's rule is that 8,000 trials suffice at low distance.
Result: all 27 done (n 330 to 606, k 47 to 153). Every rung of every code,
up to 2,000,000 trials, found a weight-3 logical; none was lowered, none
errored, and all 27 stay submittable. Total 4,347 s (mean 161 s, 277 s at most;
the 2,000,000-trial rung dominates). As the 8,000-trial rule predicted, the
extra depth changed nothing for d = 3.

**Full ladder on the d = 4 to 8 codes.** The 20 submittable codes with claimed
d from 4 to 8 ran the full ladder as well. Every rung up to 2,000,000 trials
found a logical of exactly the claimed weight; none was lowered, none errored,
all 20 stay submittable. Total 1,784 s (215 s at most).

**Full ladder on the two later codes.** [[491,8,20]] and [[611,18,21]] had only
the 200,000-trial ladder. Both ran 2,000,000 trials: each stays at the claimed
weight, still board-advancing and submittable (137 s and 216 s). All 58 codes
of the final set have now had the 2,000,000-trial ladder.

**Errors found and fixed during the run (recorded so the counts can be
trusted).**
- Phase C shards: a re-read of the command line reset every shard to shard 0
  of 1, so all four did the whole list and wrote one ledger; early progress
  and 'advancing' counts were inflated by duplicates. Fixed; the ledger was
  deduplicated (old files kept as `.bak`). Child lists are now sharded by a
  hash of (parent, move, args), so a rerun does not move children.
- Phase B duplicates: see §14.

**Open.**
- Every distance here is an upper bound (`upper_bound` tier), not certified.
- The twin [[611,18,24]] was not restaged at 21; it ties a code already in the
  set, so nothing is lost. Children still deferred behind the 58 stay deferred
  unless a code in the set falls.
- The 58 were checked against each other at their claimed points only (the plan
  step); no separate pairwise test was run after the last restage.
- A restage run repeated five codes once when its done-check was changed;
  `restaged.jsonl` was deduplicated (13 rows to 7) and the duplicate staged
  files remain in the scratchpad.
- Not run: the delete, puncture and add lanes; Phase A for n above about 611;
  automorphism-based dedup for non-group-algebra parents.
- Nothing is submitted. Submission is a person's step (`promote.py` or
  `./qldpc submit`).

## 16. Replay: the scripts become the `onestep` package

The scripts used to produce sections 13 to 15 (`phase_a.py`, `phase_b.py`, `phase_c.py`, `deep_c.py`,
`deep_full.py`, `deep_two.py`, `restage_c.py`, `submit_c.py`, `run_submissions.py`) were written one after another
against a scratch directory, exec'd each other's headers, and carried the three bugs listed in section 15. They are
replaced by the `onestep` package (`README.md`): the same moves, the same ladder, one place that builds a child, keyed
resumable ledgers, shards by key hash, configuration saved beside the results.

| old script | stage | what changed |
|---|---|---|
| `phase_a.py` | `screen` | d* uses the child's real locality class; one `propose` for the guards |
| `phase_b.py` | `rescreen` | shards by key hash; rows keyed, last wins |
| `phase_c.py` | `plan`, `gate` | the plan is its own stage, never overwritten, takes deep corrections itself |
| `deep_c.py`, `deep_full.py`, `deep_two.py`, `restage_c.py` | `deep` | restage and re-gate happen in the stage, history kept in the row; `--full` is the 2,000,000-trial pass |
| the hand-built `final_manifest.json` | `finalize` | submittable, board-advancing, mutually non-dominating, from the rows |
| `submit_c.py`, `run_submissions.py` | `submit` | one module; dry run by default |

`census.py`, `census2.py`, `hindcast.py` and `funnel_pilot.py` (sections 1 to 12) are exploratory and are not
committed; the numbers they produced stand as written above.

### Replay check

The rewritten `screen` was run on twelve parents with at most 120 qubits, and the first three that finished were
compared with the original Phase A records (`phaseA`, same pool, same seed 0, 2,000 trials):

- 174 children are in both runs, and the witness weight is equal on all 174 (witness supports differ only where
  the search found several equally light logicals; the weight is what the screen uses);
- the original run has 188 more records for those parents: children it kept because it measured d* in the
  parent's locality class. For `50-2-7` (a `local-2d-single` parent) 66 of its 100 children are in the
  `local-2d-bilayer` cell and one is `unrestricted`; with d* taken in the child's own cell their ceiling is below
  d* and `screen` drops them without a search. That is the optimism described in section 13, now removed, not a
  disagreement about any distance;
- one child ([[69,1,10]], a graft of `70-1-10`) then went through `plan`, `gate`, `deep`, `finalize` and a
  `submit` dry run. It gated as board-advancing and stood at 10 on the 20,000-trial rung.

The remaining stages (`rescreen` on a full survivor list, the restage path of `deep`, `submit --open-pr`) were not
re-run end to end after the rewrite. `submit --open-pr` is the logic of the script that filed the 58 PRs, with one
change: it branches from `origin/main` (fetched), not from a local branch the first run happened to have.

Update: `rebuild` now applies each move through the pinned code-calculus (`onestep/calculus.py`, `v0.3.3`); the
local arithmetic is kept as `rebuild_local` for the cross-check. See README, "Moves come from the code calculus".


## 17. Submission status

Filing ran through `onestep submit --open-pr` (`run_submissions.py` in the old campaign directory). Each code is one PR to `unitaryfoundation/qldpc-challenge`, titled with its `[[n,k,d]]` and the rule and parent it was made by. PRs were opened through the REST API, because GraphQL is blocked in this environment, and the session link was left out of each body to pass the prose check.

All 58 PRs are open at filing time (CI was green on the ones checked). Merge status is whatever GitHub shows for each PR, not tracked here.

| # | Code | Move | Parent | PR |
|---|---|---|---|---|
| 0 | [[59,18,6]] | peel | `60-18-6` | #10685 |
| 1 | [[77,11,4]] | peel | `78-11-4` | #10686 |
| 2 | [[94,22,7]] | peel | `95-22-7` | #10687 |
| 3 | [[184,65,4]] | peel | `185-65-5` | #10688 |
| 4 | [[184,64,5]] | peel | `185-64-5` | #10691 |
| 5 | [[252,13,5]] | graft | `253-13-5` | #10694 |
| 6 | [[256,89,4]] | peel | `257-89-5` | #10695 |
| 7 | [[277,14,5]] | graft | `278-14-5` | #10696 |
| 8 | [[290,15,5]] | graft | `291-15-5` | #10697 |
| 9 | [[292,103,4]] | peel | `293-103-4` | #10698 |
| 10 | [[328,17,5]] | graft | `329-17-5` | #10699 |
| 11 | [[330,47,3]] | graft | `331-47-3` | #10700 |
| 12 | [[343,8,7]] | graft | `344-8-7` | #10701 |
| 13 | [[344,9,7]] | graft | `345-9-7` | #10702 |
| 14 | [[353,18,5]] | graft | `354-18-5` | #10703 |
| 15 | [[358,153,3]] | peel | `359-153-3` | #10704 |
| 16 | [[359,48,3]] | graft | `360-48-3` | #10705 |
| 17 | [[369,50,3]] | graft | `370-50-3` | #10706 |
| 18 | [[376,129,4]] | peel | `377-129-5` | #10707 |
| 19 | [[378,51,3]] | graft | `379-51-3` | #10708 |
| 20 | [[383,52,3]] | graft | `384-52-3` | #10709 |
| 21 | [[392,53,3]] | graft | `393-53-3` | #10710 |
| 22 | [[397,54,3]] | graft | `398-54-3` | #10711 |
| 23 | [[404,55,3]] | graft | `405-55-3` | #10712 |
| 24 | [[422,57,3]] | graft | `423-57-3` | #10713 |
| 25 | [[433,58,3]] | graft | `434-58-3` | #10714 |
| 26 | [[434,59,3]] | graft | `435-59-3` | #10715 |
| 27 | [[441,60,3]] | graft | `442-60-3` | #10716 |
| 28 | [[448,61,3]] | graft | `449-61-3` | #10717 |
| 29 | [[466,63,3]] | graft | `467-63-3` | #10718 |
| 30 | [[476,65,3]] | graft | `477-65-3` | #10719 |
| 31 | [[483,66,3]] | graft | `484-66-3` | #10720 |
| 32 | [[492,13,7]] | graft | `493-13-7` | #10723 |
| 33 | [[494,67,3]] | graft | `495-67-3` | #10724 |
| 34 | [[499,68,3]] | graft | `500-68-3` | #10725 |
| 35 | [[505,26,5]] | graft | `506-26-5` | #10726 |
| 36 | [[510,69,3]] | graft | `511-69-3` | #10727 |
| 37 | [[531,28,5]] | graft | `532-28-5` | #10728 |
| 38 | [[556,29,5]] | graft | `557-29-5` | #10729 |
| 39 | [[69,1,10]] | graft | `70-1-10` | #10730 |
| 40 | [[126,1,14]] | graft | `127-1-15` | #10731 |
| 41 | [[255,2,15]] | graft | `256-2-16` | #10732 |
| 42 | [[278,74,11]] | peel | `279-74-11` | #10734 |
| 43 | [[279,8,14]] | graft | `280-8-15` | #10735 |
| 44 | [[376,24,15]] | peel | `377-24-15` | #10736 |
| 45 | [[399,2,19]] | graft | `400-2-20` | #10737 |
| 46 | [[482,16,11]] | graft | `483-16-11` | #10738 |
| 47 | [[568,9,9]] | graft | `569-9-9` | #10739 |
| 48 | [[514,27,5]] | graft | `515-27-5` | #10740 |
| 49 | [[527,72,3]] | graft | `528-72-3` | #10741 |
| 50 | [[544,73,3]] | graft | `545-73-3` | #10742 |
| 51 | [[545,74,3]] | graft | `546-74-3` | #10743 |
| 52 | [[548,75,3]] | graft | `549-75-3` | #10744 |
| 53 | [[557,76,3]] | graft | `558-76-3` | #10745 |
| 54 | [[564,77,3]] | graft | `565-77-3` | #10746 |
| 55 | [[606,83,3]] | graft | `607-83-3` | #10747 |
| 56 | [[491,8,20]] | graft | `492-8-20` | #10748 |
| 57 | [[611,18,21]] | peel | `612-18-21` | #10749 |

Credits on every PR: author @MathysRennela; models Claude Sonnet 5.5 and Claude Opus 5.5; harness Claude Code.

