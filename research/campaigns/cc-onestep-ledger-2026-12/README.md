# cc-onestep-ledger-2026-12: the one-step child ledger

Expand every CSS code on the board by the code calculus's one-step rules (peel, graft), screen the children, and
file the ones that advance the board. Design, results and the errors made on the way are in
[`DESIGN.md`](DESIGN.md); the field note is `fieldnotes/2026-12-12-code-calculus-one-step-ledger.md`.

A child is the triple `(parent, move, args)` with `args = {sector, q, order}`. `onestep.moves.rebuild` reconstructs
its checks from that and nothing else, so a ledger row is a replayable recipe, not a stored code.

## Replay

```bash
# 1. the board snapshot: every CSS parent, with checks and witnesses
uv run python research/kit/parent_pool.py --code-type CSS --out /scratch/pool.json

# 2. a config (everything else has a default; see onestep/config.py)
cat > /scratch/cfg.json <<'JSON'
{"pool": "/scratch/pool.json", "work": "/scratch/onestep"}
JSON

# 3. the stages, from this directory; each one is resumable and shardable
cd research/campaigns/cc-onestep-ledger-2026-12
for s in 0 1 2 3; do python -m onestep screen   --config /scratch/cfg.json --shard $s --nshards 4 & done; wait
for s in 0 1 2 3; do python -m onestep rescreen --config /scratch/cfg.json --shard $s --nshards 4 & done; wait
python -m onestep plan     --config /scratch/cfg.json
python -m onestep gate     --config /scratch/cfg.json
python -m onestep deep     --config /scratch/cfg.json     # ladder, restaging what falls
python -m onestep deep     --config /scratch/cfg.json --full   # 2,000,000-trial pass on what survived
python -m onestep finalize --config /scratch/cfg.json
python -m onestep submit   --config /scratch/cfg.json     # dry run; --open-pr only with a human's go-ahead
python -m onestep status   --config /scratch/cfg.json
```

The `screen`, `rescreen` and `deep` stages are the expensive ones: the first full run cost about 12 CPU-hours
(screen 7.7, rescreen 1.8, ladders the rest). Run `plan` again after the board moves; a plan is never overwritten
(`plan-1.json`, `plan-2.json`, ...), and deep-ladder corrections flow into the next plan on their own.

The run directory also holds `config.json` (the resolved settings, the pool's `board_commit` and a hash of the
board it was run against), so a result says what it was measured against.

## What the rewrite fixed

- one place builds a child (`moves.rebuild`); the four old copies are gone;
- shards come from a hash of the key, so a changed filter and a restart cannot screen a child twice;
- rows are keyed and read last-wins, so a resumed run cannot double-count;
- the threshold d* uses the child's real locality class (the parent's class was optimistic for local parents);
- a code whose claim falls at depth is restaged and re-gated in the same stage, with the history in the row;
- plans, corrections and the final set are produced by code, not by hand-edited files.

## Moves come from the code calculus, pinned

`onestep/calculus.py` applies every move (E-PEEL, E-GRAFT) through `unitaryfoundation/code-calculus`
(`machine.sequence.apply_operation`), so a ledger row `(parent, move, args)` means what the calculus says. The
campaign refuses to run unless that checkout is at the commit in `calculus_commit` (default: `v0.3.3`,
`87b806730c2ab1b1fa535b78da9f2c58e54361b9`). The checkout is `config.calculus`, else `$CODE_CALCULUS`, else a
`code-calculus` directory next to the challenge checkout. The commit is written to `config.json` and to each row of
`final_manifest.json`.

To move the pin: check out the new commit, set `calculus_commit`, run `python3 -m pytest research/test_cc_onestep_ledger.py`
(it compares the calculus rebuild with `moves.rebuild_local`), and only then reuse old ledgers. A move the calculus
refuses is dropped and counted as "the calculus does not derive it". On the 1,858 children of 11 parents the pinned
calculus and the local rebuild agree on every row set; the planner's own `E-GRAFT` enumeration is not used, because it
proposes only the natural chain order and the campaign searches for the lightest one.

## Tests

`research/test_cc_onestep_ledger.py` covers the pure parts (guards, rebuild round trip, ledger keys and shards).
The stages need stim and the compiled search, and were checked by replaying a slice of the first run (see
`DESIGN.md`, "Replay check").

## Limits

Distances are witness-backed upper bounds (`upper_bound` tier), never certified; the campaign does not certify
distance. A second step (a child of a child) is not implemented; `Parent.from_child` is the hook.

## Running it again

The ledger is cheap to refresh. After the board advances, take a new pool; `parent_pool.py --since-commit <old
board_commit>` lists the parents added since, and only those need `screen` (their children are new). Everything
already screened stays valid as a *screen* result, because a pruned child was proved unable to advance and the
board only gets harder to beat; only `plan` and later stages need to be run against the new board. Stage, do not
submit, unattended: filing a PR is a human's decision.
