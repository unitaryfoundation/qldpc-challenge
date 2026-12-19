# gpu-yield-pilot-w8-2026-12: GPU yield pilot, then commit

Status: draft, not run. It needs a GPU allocation (any CUDA GPUs) and a CPU pool beside it.
The runner is `run.py`; "Running it" below says how to start it.

## Why this shape

GPU time is worth most where CPU screens cannot confirm a distance: at n = 400 to 1000, a
2,000,000-trial accelerator pass takes 15 to 65 minutes per candidate on a laptop
(`research/cost/cost_table.md`), and the board's large-n distances are the ones CI keeps
refuting. But which families yield at that depth is not known. Families that yielded at CPU
depth have had their easy wins taken, and a family that looked barren at CPU depth may not be.

So the campaign does not pick "high-yield families" in advance. It spends a small, equal GPU
slice on every kit family that reaches the cell, measures board-advancing codes per GPU-hour,
and only then commits the bulk of the budget, in proportion to measured yield. Families that
yield nothing are closed with a written negative result, as `research/campaigns/README.md`
asks, so the next searcher does not pay for them again.

## The cell

`unrestricted~weight-8`, n = 400 to 1000, CSS. On 2026-12-16 it held 195 entries
(generalized-bicycle 52, pair-partition-cpm 45, other 40, lifted-product 27, topological 13,
bivariate-bicycle 9, 2bga 9), led by `codes/996-166-38.json` at kd^2/n 241. Any
board-advancing code counts (AGENTS.md, "The motto"), not only one that beats the leader.

## The arms

One per sampler in `research/kit/search.py` that reaches the cell. The settings below were
checked to draw codes at n 400 to 1000 and check weight <= 8 on 2026-12-17; drop any draw
outside the cell before screening.

| arm | sampler and settings | family tag | n drawn in the check |
|---|---|---|---|
| bb | `sample_bb(l_range=(10, 25), m_range=(10, 25), weight=3, n_range=(400, 1000))` | bivariate-bicycle | 494 to 690 |
| cyclic-gb | `sample_cyclic_gb(m_range=(200, 500), weight=(4, 4), k_band=(8, 80))` | generalized-bicycle | 574 to 810 |
| dihedral | `sample_dihedral(m_range=(100, 250), weight=4)` | 2bga-nonabelian | 472 to 748 |
| metacyclic | `sample_metacyclic(order_range=(200, 500), weight=4)` | 2bga-nonabelian | 432 to 952 |
| kasai-affine | `sample_kasai_affine(q_range=(16, 23), weight=4)` | 2bga-nonabelian | 544 to 684 |

Left out, with the reason:
- `sample_bbga` tops out at n = 240 with its default groups (at `p_range=(3, 6)`,
  `q_range=(3, 6)`, `max_n=1000`), and rejection sampling makes it slow. It needs larger groups.
- pair-partition-cpm and lifted-product lead the cell but have no kit sampler at this n.
  `research/campaigns/pairpartition-cpu-enum-2026-11/REPORT.md` closed the 1 x 2 base and
  names a 2 x 2 or 1 x 3 base as the next try. A sampler for either would become a sixth arm.

## Phase 1: the pilot

Each arm gets the same slice: 400 GPU-hours and 2,000 CPU-hours. Within it:

1. **Screen on CPU.** Draw candidates and read each at 400 trials (`research/kit/search.py`'s
   `screen`), at seconds per candidate.
2. **Send only plausible advances to the GPU.** A candidate goes on only if its screened
   (n, k, d, w) would be board-advancing in the cell (`research/kit/frontier.py`, `novelty`).
   Screened distances are upper bounds, so this filter never drops a real advance for being
   too optimistic; it only spends GPU time where an advance is possible.
3. **Confirm on GPU** with `verify/ris_gpu.py`: two rungs on fresh seeds, each 5e7 trials per
   side at pair depth 32, so 1e8 trials per side in all (the card's `trials_cap`). The
   candidate is dropped as soon as a logical found on either side lets a board entry
   dominate it. That drop is sound: the logical is a witness, so the code is dominated at its
   true distance too, and the rest of its GPU time is saved. A survivor of both rungs goes on,
   and its record says whether the two rungs agreed (the card's `flat_fresh_rungs`).
4. **Gate** what survives: `research/kit/coordination.py gate`, then the frontier check.

Record per arm: candidates drawn, screened, sent to GPU, GPU-confirmed, gate-passed,
board-advancing, CPU-hours and GPU-hours. One ledger experiment per arm per batch.

## Phase 2: commit

- An arm with **zero** board-advancing codes after its pilot slice is closed with
  `record_negative`. The negative states the bound the pilot bought: zero in 400 GPU-hours
  puts the arm's rate below 3/400 per GPU-hour at 95% confidence (rule of three), the
  assumptions (sampler settings, depth, cell), and a `revisit_if` (a construction change, a
  new sampler setting, or a cheaper confirmation).
- The rest of the budget is split across the open arms in proportion to smoothed yield,
  (advances + 1) / GPU-hours, and re-split every 2,000 GPU-hours.
- An arm whose smoothed yield falls below a third of the best arm's is closed the same way.
- The campaign stops when the budget is spent or every arm is closed.

## Running it

`run.py` runs the two phases with three kinds of worker on one queue in a shared directory
(`$YIELD_WORK_DIR`, default `work/` here):

| worker | runs on | does |
|---|---|---|
| `screen-worker` | one CPU core each | draws a batch of 64 from the arm with the most CPU slice left, keeps the draws in the cell, screens them at 400 trials, and queues each survivor the board does not dominate at its screened distance |
| `confirm-worker` | one GPU each | takes queued candidates (the arm furthest under its GPU slice first, then by kd^2/n) through the two rungs, one `verify/ris_gpu.py` call per rung and side |
| `gate-worker` | a few CPU cores | packages a confirmed candidate with its GPU witnesses (`research/kit/submit.py`), stages it, and runs `research/kit/coordination.py gate` on it |

An arm's yield counts the candidates the gate passed as submittable and board-advancing.
`allocation.json` holds each arm's caps. Idle workers run `allocate`, which ends the pilot
once every arm has spent its slice or run out of work and nothing is in flight, then closes
arms and splits each next tranche by the rule in Phase 2. The arms, the cell and every depth
are in `arms.json`.

Once per checkout, on a machine with `nvcc`:

```
bash launch/setup.sh
```

Then:

```
python run.py init
sbatch ... launch/confirm.sbatch                      # GPU workers (header gives the flags)
ROLE=screen sbatch ... launch/cpu.sbatch              # screen workers, one task per core
ROLE=gate HANDLE=@you sbatch ... launch/cpu.sbatch    # a few gate workers
python run.py status                                  # the per-arm yield table
```

`launch/workers.sh` does the same on machines without Slurm. Touch `$YIELD_WORK_DIR/STOP`
to drain every worker. A killed worker's candidate is taken over once its heartbeat is
stale, and finished steps are not repeated.

Staged candidates land in the gitignored staging directory. A human files them:
`python run.py budget <staged path>` prints the `provenance.search_budget` block for
`./qldpc submit --budget-json`, and `python run.py summarize` writes `summary.json` and
`yield.json`, recording each closed arm as a negative result with its rule-of-three bound.

Accounting: CPU-hours are the screen and gate workers' wall-clock hours, one core each.
GPU-hours are the wall-clock hours of the `ris_gpu.py` calls, failed attempts included. A
batch whose worker died before it finished keeps its number and seed and is not retried.

Tests: `uv run --frozen --extra research python -m pytest
research/campaigns/gpu-yield-pilot-w8-2026-12/test_gpu_yield_pilot_runner.py -q`. They use a
stand-in for the GPU binary and for the gate; `YIELD_PILOT_REAL_GATE=1` adds a test through
the real gate, which loads the committed board and takes minutes.

## Measuring cost per discovery

Every submission from this campaign carries `provenance.search_budget` (`./qldpc submit
--budget-json`): the arm's GPU-hours and CPU-hours divided by its board-advancing codes so
far, `ris_trials_per_side`, `candidates_screened`, and the tool. That field is self-reported
and nothing ranks on it, but filled in consistently it makes cost per discovery measurable
rather than guessed. The closing note reports the per-arm yield table.

## Budget

20,000 GPU-hours, 20,000 CPU-hours, 60,000 executor-hours (the ledger sums wall time over
parallel workers). The pilot uses 2,000 GPU-hours (10%). A smaller allocation can run the
pilot alone: it is a complete result on its own, a yield table and its negatives.

## Still to do before launch

- `python3 .agents/skills/campaign-review/campaign_review.py start gpu-yield-pilot-w8-2026-12`.
- Recompute the cell's census and bar on launch day.
- Time one confirmation step (one side, one rung) on a candidate near n = 1000 on the GPUs the
  run will use, and set `confirm.proc_timeout_hours` in `arms.json` to about four times it.

## Open decisions

- The pilot slice (400 GPU-hours per arm) and the closing threshold (zero advances, or a third
  of the best).
- Whether to wait for a pair-partition or lifted-product sampler before launching, since those
  two families lead the cell.
