# cc-unscreened-sampler — a uniform random draw over unscreened parent regions

## Why

Every campaign so far has drilled **the same parents**, and the two shortest
paths to a night's work both have a defect:

- **`--since`** (incremental seeding) picks the day's delta. That is a recency
  bias: of one day's 289 new entries, 62% were two construction families
  (`generalized-bicycle` 126, `bivariate-bicycle` 52), and `--since` is defined
  as *"added or revised"*, so it also re-picks recently-touched old entries.
- **Plain random over the whole board** spreads a fixed budget over parents
  whose neighbourhoods are already exhausted, where the measured yield is
  near zero (CPM: 0 kept, low-weight two-term: 0, E-GLUE: 0).

The fix is random **over the unscreened frontier**, not over the board. That
needs a record of what has been screened, at the parent level — and the
repository has none: `./qldpc screened` records screened **codes** (7,957 rows
keyed by the produced code), never the parent a child came from.

## What is here

- `coverage_ledger.py` — a cross-night ledger of screened
  `(parent_identity, move_family)` regions, a uniform random draw over the
  free regions, and atomic save/load. It is bookkeeping and sampling only: it
  never claims a code, never touches `verify/`, never writes to `codes/`.
- `ledger.json` — the ledger, **backfilled** from the two campaigns that
  recorded per-parent screening in `work/**/screen-*.jsonl`
  (`cc-residuals-2026-12-16`, `cc-overnight-avenues-2026-12-16`):
  **83,035 screen rows → 430 distinct parents → 1,150 `(parent, family)`
  regions** already drilled.

## Scope: the WHOLE board (corrected 2026-12-17)

An earlier revision of this campaign capped parents at `n ≤ 200`. That was wrong
for the purpose: this is a **continuous** campaign over the entire board, so the
hard, large parents are expected to take longer — they are not out of scope. The
bounds are now read from the trusted stack, not set as literals:

| bound | old | now | source |
|---|---:|---:|---|
| parent blocklength `max_n` | 200 | **1000** | `verify/qldpc_verify.MAX_N` |
| child check weight `w_max` | parent's own weight | **32** | `verify/qldpc_verify.MAX_CHECK_WEIGHT` |

The weight bound was a real hole: `P-REBASE` is a weight-*raising* family, so a
parent-weight `w_max` emptied it by construction. Measured on 12 sample parents
that the old run recorded as "screened, 0 children": at `w_max = parent_weight`
they enumerate **0** children; at `w_max = 32` they enumerate **1,200–5,940**
each. The old ledger therefore counted thousands of unsearched regions as
screened. Same for `E-GRAFT` (0 → 14–96 on 8 of 12). `C-ADD-CHECK` is genuinely
childless at either bound.

Blocklength is the same kind of hole: `--max-n 200` excluded **890 of 1,798**
board parents (2,642 of 5,926 entries have `n > 200`; the board's own limit is
1000), so "the whole board" was really the sub-200 board.

**Ledger reset 2026-12-17.** The ledger built under those wrong bounds was
contaminated: it counted ~722 regions as screened that actually enumerated zero
children under a bound that should not have applied, and it recorded two
campaign ids twice (the slice-counter defect). It is archived at
`archive/20261217-pre-reset/` (ledger, sweep-state, the whole-board draw) and
`ledger.json` is now empty, so the whole board is free again. The one durable
result worth keeping is the stage-2 re-measure in that archive: 82 breadth
survivor shapes re-measured at the gate's own depth, **44 pruned / 38 alive**
(the 38 are real observations at gate depth, not confirmed finds).

Whole board, 8 swept families (excluding `C-COLUMN-CNOT` for issue #1081):

| quantity | value |
|---|---:|
| board parents in scope | **1,798** |
| free `(parent, family)` regions | **14,384** |
| already screened under the 8 families | 7,264 |
| **still free** | **7,120** |

The draw orders cheapest-first (by blocklength, then family) so the easy regions
clear out of the way while the large parents accumulate. Nothing is dropped: a
hard parent stays in the free pool until it is actually screened.

The figures below are the pre-correction, sub-200 measurement, kept for the
record.

## The measurement that decides the question

Board parents with `n ≤ 200`, from a warm parent cache (a scratch
`--cache-dir`, `load_parents_cached`, 21.7 s warm):

| quantity | value |
|---|---:|
| board parents (n ≤ 200) | 569 – 908 (see note) |
| parents already drilled at least once (recovered from the corpus) | 184 |
| board parents **never drilled** | 385 |
| `(parent, family)` regions total (parents × 9 one-step families) | 5,121 |
| regions already drilled (recovered) | 405 |
| **regions unscreened** | **4,716 (92%)** |
| board parents with all 9 families drilled | **0** |

**The unscreened pool is large and evenly spread.** Random sampling is *not* a
dead end: it is the only sampler that covers the 92% no campaign has touched.
The `--since` slice, for all its 5–10× higher per-parent yield, can never reach
these regions — they are old parents.

> Note on the parent count: the two runs report 569 and 908 because the parent
> count depends on the selection filter (`max_n`, frontier-only, family
> filter). The 569/184/385/5,121/405/4,716 figures are from the `max_n=200`,
> global-frontier selection; the draw above used the full selection (908
> parents, 8,172 free regions). Re-run with the exact selection a night will
> use so the ledger and the search agree.

## The screen: what a child row means

`run_draw.py` screens each child with `screen_child.py`, which mirrors the
trusted gate's loop (`verify/gate_changed.py`, the RIS-fast path): the
accelerator is called with **`stop_below=bar`**, and only a logical **below**
the bar carries information.

```
bar = max(board_d_min(n, k, w, board_entries), w + 1)
```

* `board_d_min` is the smallest distance that strictly beats every board entry
  dominating this child at `(n, k, w)`. A validated logical below it proves the
  child **cannot** advance the board.
* `w + 1` excludes a logical at exactly the child's own row weight, which is not
  information.

Every hit is re-validated against the raw matrices (`surrogate.validate_logical`)
before it prunes anything, exactly as the gate does, so a bogus backend proposal
cannot kill a good child.

Three verdicts, and **no distance is ever claimed**:

| verdict | meaning |
|---|---|
| `pruned` | a validated logical below `bar` exists; the child cannot advance |
| `survivor` | no validated logical below `bar` in `trials` — **a hypothesis, not a distance** |
| `inadmissible` | structural refusal (`n` over the cap, `k < 1`, non-commuting, ...) |

### What the first version got wrong

The first screen called `surrogate.distance_rand_witness(HX, HZ, trials, seed)`
with **no threshold** and read the returned weight as a distance. Without
`stop_below` that function returns the lightest codeword the random search
happened to reach, which saturates at the code's own row weight. A child with
`w = 12` "found" 12, the old code recorded `margin = 12 - 3 = 9`, and every such
child was written as a survivor. One night produced 8,472 such "survivors";
**every** high-margin row had `found == w`, and none was a distance. The
corrected screen prunes all of them, and the `found == w` signature is gone
(guarded by the validation night below).

### Survivors need re-measurement, not belief

The screen's power is bounded by `trials`. On a real parent the same child read
`survivor` at 20,000 trials and `pruned` at 60,000, on all four seeds — so a
survivor is where a deeper search starts, never where a claim ends.

## Committed evidence: the coverage record and its CI check

The ledger and `sweep-state/` are **working output** — gitignored, machine-local,
never the audit trail — so a second volunteer, or the same one next week, cannot
tell what was screened without re-paying for it, and no reviewer can see what a
claimed sweep covered. The distributed fix is one small **coverage record** per
run under `runs/<run-id>.json`, PR'd by whoever ran it. Alongside it sit two
things the record can point at: the run's own record file (committed), and,
only when a run produced a winner, the staged candidate that winner cites
(staged locally, promoted by whoever submits it).

| piece | file | role |
|---|---|---|
| format | `research/kit/sweep_coverage.py` | build, encode, decode, validate |
| emitter | `emit_coverage.py` (here) | ledger + remeasure → one record |
| checker | `research/audits/sweep_coverage_check.py` | CI arithmetic + winner re-verification |
| tests | `research/test_sweep_coverage.py` | run by `run_tests.py` → `verify.yml` on every PR |

**An example record**, at real whole-board scale (1,798 parents, 14,384 regions,
one run that covered the lot). It is **45 lines**:

```json
{
 "format": "<RECORD_FORMAT>",                 // the sweep-coverage format tag
 "version": 1,
 "run": "run-20261218T030000-12345",
 "pins": {
  "board_commit": "aef8b297d31e...",
  "code_calculus_commit": "45188340...",
  "families": ["C-ADD-CHECK", "..."],
  "parents": "11-1-2,12-2-2,...",           // one line, ~1,800 slugs
  "parents_count": 1798,
  "seed": 20261218, "trials": 200000, "max_weight": 32, "max_n": 1000
 },
 "regions": {"ranges": [[0, 14384]]},        // the whole space is ONE range
 "covered_count": 14384,
 "covered_digest": "…",
 "winners": [{"candidate": "…/10-1-4.json", "n": 10, "k": 1, "d": 4, "verdict": "passed"}]
}
```

Why it is **compact**, given the carelessness that a per-region list invites:

- The region space is the run's **own pinned parents × families**, in a canonical
  `(n, family, slug)` order — so the covered set is **index ranges into that
  order**, not a list of keys. Within a run's own parent set the whole space is a
  single range, and an easy-first 2,000-region run is a handful.
  `encode_regions` falls back to the key list if ranges would ever be larger, so
  the encoding is never worse than the plain list.
- The **only** part that cannot be derived is which parents were drawn, and that
  is carried as one comma-joined string (a JSON array of ~1,800 slugs would be
  ~1,800 lines). Everything else is small, fixed-size pins.

**Why the parents are pinned rather than recomputed.** A sweep's parents are the
entries a *constructor* can rebuild from — a property of `code-calculus` (its
reconstruction machinery, GAP tables, construction-text parsing), not of the
board document. CI has no `code-calculus`, so it cannot re-derive eligibility,
and a record that made CI guess would be unchecked exactly where it matters
(measured: against all 5,926 board entries, a run's regions fragment into ~1,300
ranges; against the run's own 1,798-parent set, one range). The record pins its
parents; the checker re-hashes every one of them against `codes/` at
`board_commit`, so a parent that is not there is a failure.

**What the checker does** (`sweep_coverage_check.py --check`, exits 1 on failure):

1. **Arithmetic** — the record's families/parents resolve at the pinned board;
   its covered indices decode inside the universe they imply; the count and the
   digest match the decoded set; and across records, **no region is claimed twice**
   (a shared region means two runs paid for the same screen, so a reader summing
   counts would double it).
2. **Winner re-verification** — every winner's `candidate` path is loaded and run
   through the trusted gate `verify/validate_candidate.py`, unchanged. A winner
   the gate does not pass fails the check. Proven both ways: a real board entry
   is refused on **novelty** (already on the board), and a genuinely new staged
   candidate passes and the record is accepted.

Enforcement is Tier 0: `research/test_sweep_coverage.py` is collected by
`run_tests.py` (231 files), which `verify.yml` runs on every PR — so the
arithmetic is checked in CI without touching `verify/` or `.github/`. The record
admits nothing: it says regions were searched and at what depth, and names
candidates; a code is real only when the gate says so and a human files it.

## Cost-aware scheduling

The sweep screens the whole board, and screening cost rises steeply with
blocklength: an n=8 region enumerates a few dozen children in a fraction of a
second, an n=930 one enumerates thousands in minutes. The first version cut every
worker at one flat `SLICE_SECONDS` (600 s) whatever the draw held, and a region
whose screening outlasted the window could never finish: `run_draw.py` marked the
in-flight family `partial` and the rest `unrun`, neither counted as screened, and
the next draw re-offered it at the same cost — forever. Measured on the archived
pre-reset ledger: **2,981 of 8,110 regions (37%) were recorded 2–3×**, peaking at
**2.37 runs/region in the n=21–60 band**.

Three fixes, one per defect:

- **The window is sized from the draw, not fixed.** `cost.py` estimates seconds
  per region from `n` (log–log over anchors measured by timing `run_draw.py` on a
  draw of a few parents per blocklength), and `sweep.sh` asks it for a window per
  slice: `max(floor, safety × region_seconds(max n in the batch))`, capped. A
  cheap batch keeps a short window; a batch that reaches n=930 gets one long
  enough to finish it, so at least one region completes per slice and the
  re-offer loop cannot repeat identically. `WINDOW_MIN`/`WINDOW_MAX` bound it, and
  a set `SLICE_SECONDS` still overrides it for a one-off run.
- **The runner keeps the draw's cheap-first order.** `coverage_ledger.draw` emits
  n-ascending, but `run_draw.py` iterated `sorted(draw.items())` — by slug — so a
  slice could open on an n=930 parent while n=8 ones waited. It now iterates the
  draw's own order, so the window is spent where a region is most likely to
  finish.
- **Shards balance by cost, not region count.** Every parent contributes at most
  one region per family, so region count is nearly constant and
  `split_draw.py` handed an n=930 parent the same weight as an n=8 one. It now
  balances by `cost._parent_cost`, so expensive parents are spread rather than
  piled onto one worker.

`run_draw.py` also records each region's measured `seconds` in its marker, so the
ledger accumulates observed cost and the model's anchors can be re-measured from a
real run rather than only from the calibration bands.

## Launching a night

`launch-night.sh` runs one night detached (survives the shell):

```bash
SEED=$(date -u +%Y%m%d) SIZE=900 P=6 SECONDS_PER_NIGHT=20000 ./launch-night.sh
```

`run-night.sh <seed> <size>` does the four steps, sharded across `P` worker
processes (whole parents to one worker, so shards are disjoint and the merge is
exact):

1. **draw** `size` unscreened regions with the seed,
2. **split** the draw into `P` balanced shard draws (`split_draw.py`),
3. **run** `P` workers over disjoint parents, each capped at
   `SECONDS_PER_NIGHT` seconds (`run_draw.py`),
4. **record** every worker's `screen-*.jsonl` + `regions.jsonl` into the ledger.

Measured throughput on this machine (board `841eee1ed`, 2000-trial screen):
**~0.20 s per child, ~110 children per `C-DELETE-CHECK` parent → ~24 s per
parent.** `E-PEEL` enumerates children on almost no parent, and a `regions.jsonl`
marker records those zero-child regions so they are not redrawn.

Sizing for a ~6-hour (21,600 s) window:

| workers (`P`) | parents reachable | suggested `SIZE` |
|---:|---:|---:|
| 1 | ~900 | 300 |
| 6 | ~5,400 | 900 |

The unscreened pool under `max_n=200` is **6,849 regions / 908 parents**, so a
one-night draw of 900 regions (6 workers) is comfortably inside it; a full
sweep of the pool takes several nights, which is the point — coverage spreads
evenly instead of re-walking the day's delta.

### Files a night leaves

```
nights/20261217-20261217/
  draw.json          the drawn regions (reproducible from the seed)
  draw-<i>.json      per-worker shard draws
  worker-<i>.log     each worker's stderr
  screen/            screen-*.jsonl (children) + regions.jsonl (markers)
```

## The resumable sweep: start and stop whenever you want

`launch-night.sh` is a *night*: a fixed draw, run once, recorded at the end. The
sweep is the other mode — a long-lived, **interruptible** walk of the whole
unscreened pool, whose progress is the ledger itself.

```bash
sweep.sh start              # resume from the ledger, run until the pool is empty
sweep.sh start --minutes N  # stop on its own after N minutes
sweep.sh stop               # SIGTERM-free stop: workers stop after the current child
sweep.sh status             # regions complete / partial / free
```

**Why it can be stopped at any time.** Every region's completion lives in
`ledger.json`, and `draw` excludes precisely the regions that are `complete`.
There is no "run in progress" from the ledger's point of view — only regions that
are done. A worker that stops mid-parent writes the families it finished as
`run` and the family it was enumerating as `partial`; a region never reached is
written `unrun`. **Neither `partial` nor `unrun` counts as screened**, so the next
`start` re-offers both. That is what makes the sweep lossless: verified by
stopping a run 20 s in (all 8 drawn regions marked `unrun`) and confirming all 8
were still drawable afterwards, and by unit test
(`test_partial_region_is_redrawn`, `test_marker_partial_status_not_screened`).

A parent interrupted mid-flight used to be recorded as `children: 0` — i.e.
"screened with zero children" — and skipped forever. The `partial`/`unrun`
statuses fix that; it was a correctness bug for stop/start, not just a
convenience one.

**Slices: the checkpoint is periodic, not a final step.** `start` loops —
draw the free pool, screen it for `SLICE_SECONDS` (default 600 s) with `P`
workers, **fold that slice into the ledger**, then draw again. So the ledger is
rewritten every ten minutes and a kill or `stop` loses at most one slice. Each
slice's line files carry a slice-specific tag (`sl<slice>w<worker>-`) and are
folded **by name**, because a glob would also catch the previous slice's files
and double-count them.

A region can appear in two slices' folds, and that is correct rather than a
duplicate: it was `unrun` (never reached) in the earlier slice and `run` in the
later one. Verified on a slice pair — of 1,539 regions present in both, **0**
were `run` in the first, so no region was ever screened twice.

**Two stages.** Stage 1 (breadth) screens the whole free pool at `TRIALS`
(default 2,000) and collects the survivors; stage 2 (depth) is where a survivor
is re-measured at the gate's own deep depth, `verify/gate_changed._budget(n,
deep=True)` = `25000 + 120*n` trials (read from the trusted file, so it cannot
drift; a flat 50,000 would have been 3x too shallow at n=1000, which is exactly
where inflated claims hide). A survivor at breadth is a
hypothesis, not a find — measured, the same child read `survivor` at 20,000
trials and `pruned` at 60,000 on all four seeds. The sweep writes the distinct
survivor shapes to `sweep-state/survivors-<date>.jsonl` and says so rather than
treating any as concluded.

**`C-COLUMN-CNOT` is held back while code-calculus-dev#1081 is open.** Its
candidate enumeration is not lazy: `_cnot_swap_candidates` builds a dense `n×n`
matrix per candidate pair and does the **whole** scan before its first `yield`.
Measured first-child time: `n=20` 0.3 s, `n=92` 13 s, `n=84` 22 s, `n=180`
**unbounded** (a worker sat at 100% of a core for 25+ minutes without yielding).
One such parent would hang a "run until the pool is empty" sweep forever, so the
sweep covers the other 8 families. Dropping it takes the free pool from 6,849 to
**6,060 regions**. The family returns once #1081 is fixed.

### Files the sweep leaves

```
sweep-state/
  sweep-draw.json         the whole free pool, drawn this run
  draw-<i>.json           per-worker shard draws
  screen/*screen-*.jsonl  child rows
  screen/*regions*.jsonl  per-region markers (status run / partial / unrun)
  survivors-<date>.jsonl  distinct survivor shapes for stage 2
  STOP                    present => workers stop after the current child
  sweep.log               worker stderr
```

## Use

```bash
export CODE_CALCULUS=/home/mathys/github/code-calculus-dev   # or --code-calculus

# 1. draw tonight's regions (reproducible; record the seed)
uv run --extra research python coverage_ledger.py draw \
  --ledger ledger.json --board ../../../../codes \
  --cache-dir "$CACHE" --max-n 200 \
  --size 120 --seed 20261217 --out night-20261217.json

# 2. run the search over exactly those regions (writes screen-*.jsonl)
uv run --extra research python run_draw.py \
  --draw night-20261217.json --board ../../../../codes --out night-screen/ \
  --code-calculus "$CODE_CALCULUS" --cache-dir "$CACHE" \
  --trials 2000 --shards 6

# 3. fold the run's own screen output back into the ledger
uv run --extra research python coverage_ledger.py record-from-screen \
  --ledger ledger.json --campaign cc-unscreened-20261217 --seed 20261217 \
  --input 'night-screen/screen-*.jsonl'

# 4. check coverage
uv run --extra research python coverage_ledger.py status --ledger ledger.json
```

`run-night.sh <seed> [size]` does all four in sequence.

### The runner hook (`record-from-screen`)

The ledger is fed by the **run's own screen output**, not by a runner change.
`record-from-screen` reads `screen-*.jsonl` — one row per screened child, with
`parent`, `move`, `pruned`, `margin`, `survivor` — the same shape the campaign
shard runners already write. `run_draw.py` emits
that shape for a draw; a future runner can replace it and the ledger is
unchanged. A row's `move` may be either the short name (`delete`) or the family
id (`C-DELETE-CHECK`); both fold to the same region.

Cross-checked against the two campaigns' published numbers: folding
`cc-residuals`' six shard files reports `screened=33,048`, `pruned=31,806`,
`margin_gt0=150` — exactly the report's *"33,048 live children screened;
31,806 killed … 150 positive-margin rows"* — and `cc-overnight-avenues`
reports `screened=49,987`, `margin_gt0=3,006`, matching its *"49,987 children …
3,006 positive-margin rows"*.

Verified properties (all tested, `test_coverage_ledger.py`, 6/6):

- **Reproducible** — the same seed gives the same draw.
- **Disjoint across nights** — a recorded night's regions are excluded from the
  next draw (checked: 120 drawn, recorded, next 120 share none; free pool
  8,172 → 8,052; and a recorded `136-34-14|C-DELETE-CHECK` region does not
  reappear in a later draw).
- **Uniform over regions, not parents** — a parent with fewer families already
  screened is proportionally likelier to be drawn, which is what keeps
  coverage even; a parent with all families screened is never drawn again.
- **Tolerant of a killed shard** — a truncated final line is skipped, not fatal.

## Known limits

1. **Identity is slug-based (slug + family).** Two parent digests are in
   circulation: `machine.neighbourhood_source._parent_identity` returns a **16-hex**
   digest of point+presentation (used by the draw path), while the corpus
   `parent_sha` and `run_draw.py` carry `machine.one_step._state_sha256` (64 hex).
   A key built from one never matches the other, so an early version drew the same
   regions every night and the free pool never shrank. `region_key` now keys on
   `family|slug` and ignores the digest, which both paths agree on; the digest is
   kept on the region record for audit. `test_draw_is_disjoint_across_digest_schemes`
   guards this.
2. **41 of 43 campaigns have no per-parent record**, so the ledger cannot be
   backfilled for them. From here it is complete going forward.
3. **The parent set depends on the selection** (`max_n`, frontier-only,
   family filter): after the digest fix the draw reports **6,849 free regions /
   908 parents** under `max_n=200` (was a spurious 8,172 before the fix, because
   no recorded region matched). Re-run the draw with the selection the night will
   actually use.
4. **A worker killed mid-parent records that parent's regions as `unrun`.**
   The markers are written after each parent, so at most one parent's in-flight
   regions are lost and they stay drawable next night.
5. **`record-from-screen` fails (exit 2) when a pattern matches no file**, rather
   than silently recording zero regions. A wrong path used to lose a whole night
   without an error; `--allow-empty` restores the old behaviour deliberately.
6. **The board's `w` is not stored on entries.** No `codes/*.json` has a
   top-level `w`; it lives in the computed report. `screen_child.load_board_entries`
   therefore derives it from the taken row weights of `checks` (~7 s for 5,871
   entries) and caches it against a `codes/` mtime+count stamp. Verified equal to
   the trusted reader `verify/validate_candidate._board_entries` on `n`, `k`, `d`
   and `w` for all 4,990 CSS entries; that reader fingerprints every entry and
   takes ~280 s, which is why it is opt-in (`trusted=True`). The 881
   `stabilizer`-type entries have no `checks.X/Z` and read `w=0`; `board_d_min`
   excludes them by `code_type`, so the bar is unaffected.

## Provenance

Measurements on board `841eee1ed` (5,871 entries), code-calculus-dev
`45188340`, warm scratch parent cache. The ledger was backfilled from two
earlier campaigns' `screen-*.jsonl` output (the residuals and overnight-avenues
runs of 2026-12-16); those campaign directories are not on the board branch,
so the numbers below are the evidence rather than the raw rows.
