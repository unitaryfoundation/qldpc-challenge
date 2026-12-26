# cc-structured-fork-lanes

Carried structure, forked parents and resumable lanes. **Draft.** Campaign
definition and runner only; no `summary.json` is committed. The Phase 1 read-out
(a local one-pass run of `run.py` on calculus `9ae2424e`, board `7af45c285`) is
in `research/v0.4-adoption-audit-and-campaign-designs.md` §7.

## The gap it closes

The `cc-native-lanes` RETRO named two of its own gaps: no helper to load the
parents once and hand them to forked lanes, and duplicate children rebuilt across
lanes. code-calculus #1076, #1102/#1103 and #1167 added exactly those, plus a
structure sidecar that lets the planner dedup up to permutation and synthesize
`E-DECOUPLE` ops, and #1036 added replay recipes. None is used.

## Features exploited

- `machine.parent_fork`: `load_parents_pool`, `fork_lanes`, `parents_for` — load
  the parents once and fork them to lane processes.
- `machine.one_step.one_step_children(start_at=, dedup_children=True,
  seen_children=)` and the `OneStepSource` checkpoint cursors (`ordinal`,
  `next_ordinal`): resume a lane exactly and drop a child whose `checks_sha256`
  an earlier proposal already had.
- `machine.structure_sidecar`: `transport`, `populate`, `two_block_sidecar`,
  `from_presentation`, `torus_presentation`, `decouple_candidate_ops`;
  `UnarySource(carry_structure=True)`.
- `planner.restrict_symmetry` / `covariance_defect` / `dedup_up_to_permutation` /
  `quotient_candidate_specs`.
- `machine.recipe`: `recipe_for_operation`, `replay_recipe`, `qldpc_spec`,
  `qldpc_sidecar`; `registry_facts --cite` for the operation handle.

## First experiment

Three search-control measurements (no exact distance spent), driven by `run.py`:

1. `machine.experiments.bench_parent_fork <codes/> --frontier-only --cache-dir
   <dir>` — the parent-reload CPU of `load_parents_pool` + `fork_lanes` against
   the per-lane reload, and that the forked lanes see the same parent set and
   report digest.
2. `frontier_search_run --parent-cache <dir> --recipes` — that a replay recipe
   is attached to each promising find.
3. `dedup_rate` in `run.py` — `one_step_children` with and without
   `dedup_children=True` (and with `seen_children`), so the duplicate-children
   rate the native-lanes RETRO named is measured.

The structure sidecar (`UnarySource(carry_structure=True)`,
`structure_sidecar.torus_presentation`, `restrict_symmetry`) has no CLI flag and
is the follow-up.

## Card

- cell `unrestricted~weight-any`, family `bivariate-bicycle`
- bar `240-8-24` on `n, k, d, w`
- budget 6 CPU-hours, 20,000 RIS trials per candidate

## Launch

```sh
CODE_CALCULUS_PATH=<checkout at origin/main> \
  uv run --extra research python research/campaigns/cc-structured-fork-lanes/run.py \
  --board-root . --outdir /tmp/opencode/cc-structured-fork-lanes --run
```
