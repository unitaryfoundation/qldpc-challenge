# board-deep-refute-gpu-2026-12: deep GPU refutation of uncertified CSS frontier entries

Status: draft, ready to run, not run yet. It needs a GPU allocation: any CUDA GPUs, any number,
under Slurm or not.

## What it does

Every distance on the board is a witness-backed upper bound. The weekly `refute-weekly` sweep
spends 10-17 s per entry on a CPU runner. This campaign re-measures every CSS entry that sits
on the Pareto frontier of its track cell and has no exact certificate: 601 entries on
2026-12-16, n from 11 to 1000. It uses `verify/ris_gpu.py` at 1e7 to 1e9 trials per side,
which is orders of magnitude deeper. A lighter logical becomes a distance revision of the
existing entry, filed one PR per entry.

Out of scope:
- dominated entries: a lower d there moves no record, which is also why `refute-weekly` sweeps
  only records;
- entries with an exact certificate;
- stabilizer entries, because `ris_gpu` is CSS-only.

## The ladder

| rung | trials per side | kernel | targets |
|---|---|---|---|
| A | 1e7 | plain (`pair_depth` 0) | all targets |
| B | 1e8 | plain | all targets |
| C | 1e9 | deep (`pair_depth` 32) | targets with n >= 400 or d >= 20 (456 on 2026-12-16), plus any entry B left inconclusive on a side |

Rung C adds B's inconclusive entries because a reading above the claim says nothing about the
code (`research/audits/README.md`). An entry refuted at A still runs B, because the lightest
logical is what the revision files. The calibration step estimates each rung's GPU-hours on the
hardware at hand; if C does not fit the allocation, shrink its set or its trials before
planning it, and record that in `campaign.json`.

## Files

| file | what |
|---|---|
| `campaign.json` | the definition and direction card |
| `targets.json` | a snapshot: the targets as of 2026-12-16, largest n then d first, with per-side claims, the partial-certificate lower bound, and the cell |
| `make_targets.py` | recomputes `targets.json` from the board in the checkout (about half an hour on one core the first time; an interrupted run resumes) |
| `run.py` | the runner: `calibrate`, `plan`, `worker`, `status`, `collect`, `stage`, `summarize` |
| `launch/setup.sh` | one-time build: environment, CPU accelerator, `ris_gpu` |
| `launch/calibrate.sbatch`, `launch/rung.sbatch` | Slurm jobs: calibration on one GPU, one worker per GPU over an allocation |
| `launch/workers.sh` | without Slurm: one worker per GPU on a machine |
| `test_board_deep_refute_runner.py` | end-to-end tests against a stand-in GPU binary |

## How the runner works

- **Work units.** A unit is one entry, one side and one trial chunk, with a seed no other unit
  uses, and each unit is one `ris_gpu.py` call. `ris_gpu.py`'s batch mode reads the binary's
  output only at the end, so a timeout or a killed job there loses every witness in the batch;
  here it loses one unit.
- **Shared queue.** Units are handed out from `$REFUTE_WORK_DIR` on a shared filesystem. A worker
  claims a unit with an atomic `mkdir`, writes a heartbeat every minute, and writes `result.json`
  by rename. If a worker dies, its unit is taken over once the heartbeat is 15 minutes old.
  A failed unit is retried up to 3 times. Any number of workers, jobs or machines can share one
  queue, and a job can be resubmitted at any size.
- **A target list that is out of date.** The board changes daily, so the committed list is only a
  snapshot: on 2026-12-25, 112 of its 601 entries were no longer targets (2 gone, 54 now with an
  exact certificate, 56 dominated). `plan` checks each entry against the board in the checkout
  (about a minute), gives those no units, prints how many it skipped, and names them under
  `skipped` in `plan.json`. The estimates of `calibrate` leave them out too. An entry that already
  has a result in the rung is kept, so a re-plan never hides a logical. Nothing is removed from
  the list itself: a unit's seed depends on the entry's position in it, so a result can be
  reproduced only with the list it came from.
- **Changed entries.** A unit whose `codes/` file changed after planning is not run; re-plan it
  with `plan --force`.
- **Ledger.** Each worker keeps its own ledger journal under `$REFUTE_WORK_DIR/journals/`, and
  `summarize` merges them, as `research/kit/campaign.py` intends. Each unit is one experiment.
  A failed attempt is journaled without a seed, so the merge doesn't drop a later successful
  retry as duplicate work. `plan` keeps `stopping.planned_complete.experiments` equal to the
  number of units planned so far.
- **`walltime_hours`.** The ledger sums wall time over parallel workers, so the cap in
  `campaign.json` counts executor-hours, not calendar time.
- **Staging.** `stage` re-checks every witness with `leader_audit.validate_witness` against the
  entry's own matrices. It then writes the revision in `research/revision_harvest.py`'s format
  (entry, PR body, note header) under the gitignored `research/candidates/<id>/revisions/`,
  with the tool named as `verify/ris_gpu.py`. With `--apply <checkout>` it also performs the
  filing steps (moves the entry, folds the note). It never runs git.

## Running it

Once, in a sparse checkout at `upstream/main` (AGENTS.md, Worktrees), on a machine with `nvcc`:

```
bash research/campaigns/board-deep-refute-gpu-2026-12/launch/setup.sh
python3 .agents/skills/campaign-review/campaign_review.py start board-deep-refute-gpu-2026-12
```

`plan` skips targets that are out of date, but it does not add entries that became targets after
the snapshot. To include them, rebuild the list before the first `plan` (about half an hour):

```
uv run --frozen --extra research python research/campaigns/board-deep-refute-gpu-2026-12/make_targets.py
```

On 2026-12-25 that gave 1,987 targets. Never change the list under a work directory that already
has results; use a new, empty `REFUTE_WORK_DIR`. Seeds follow the position in the list, so two
lists in one directory can give the same seed to two entries, and the merged ledger would drop one
of the two results as a repeat.

`setup.sh` builds `ris_gpu` for the GPU `nvcc` sees. To build elsewhere, set `RIS_ARCH`
(for example `RIS_ARCH=sm_80`).

Run the rest from `research/campaigns/board-deep-refute-gpu-2026-12`, with
`PY=../../../.venv/bin/python`. If `work/` here is not on a filesystem every worker sees,
set `REFUTE_WORK_DIR` to one that is (one where `mkdir` and `rename` are atomic: Lustre,
GPFS and NFSv4 qualify).

1. **Calibrate** on one GPU of the model the rungs will use. This times both kernels against n,
   prints each rung's estimated GPU-hours, and writes `calibration.json`. `plan` then sizes units
   to about 1.5 h each, with a timeout of 4x the prediction.
   ```
   sbatch -A <account> -p <partition> launch/calibrate.sbatch     # or: $PY run.py calibrate
   ```
2. **Rung A.**
   ```
   $PY run.py plan --rung A
   RUNG=A sbatch -A <account> -p <partition> --nodes=N --ntasks-per-node=G --gres=gpu:G launch/rung.sbatch
   #   or, without Slurm, on each machine:  RUNG=A bash launch/workers.sh
   $PY run.py status            # any time
   $PY run.py collect --rung A  # when status shows no open units
   ```
   `G` is the GPUs per node. On a cluster that binds one GPU per task, submit with
   `--gpus-per-task=1` instead of `--gres`, and set `PICK_GPU=0`.
3. **Rung B**, the same with `B`.
4. **Rung C**, the same with `C`, after B is collected.
5. **Stage as you go.** Run `$PY run.py stage --handle <your-handle>` after any collect. Review each
   revision under `research/candidates/board-deep-refute-gpu-2026-12/revisions/`, then file it by
   `research/audits/README.md`, "Filing a distance revision": one PR per entry, against the
   current board.
6. **Close.**
   ```
   $PY run.py summarize --status completed
   python3 .agents/skills/campaign-review/campaign_review.py close board-deep-refute-gpu-2026-12
   ```
   Then hand the printed brief to a fresh-context reviewer for `RETRO.md`.

To drain workers without killing a unit: `touch $REFUTE_WORK_DIR/STOP`. Remove it before the next job.

## What has and has not been checked

- The tests run every step after the GPU binary: planning, two concurrent workers on one queue,
  stale-claim takeover, retries and give-up, a changed entry and its re-plan, the STOP drain,
  collection, staging and the merged summary. They use a stand-in that speaks the real
  RISBATCH1 protocol and returns a genuine logical.
- The real binary has not been run under this runner, and nothing has been calibrated. The
  first calibration job is the first real test.

## Open decisions

- The rung C cut (n >= 400 or d >= 20, plus inconclusive after B) and its 1e9 cap.
- Whether `board-truth-deep-sweep-gpu-2026-11-15`, an earlier draft of the same idea at 3e8
  trials that never ran, should be marked superseded.
- Whether a revision that leaves an entry dominated gets a fieldnote.
