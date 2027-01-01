# research/

The starter kit and everything built on it. `AUTORESEARCH.md` is the manual
and `QUICKSTART.md` the short version; this file is the map of the directory,
so that two scripts that look alike are not picked by name (issue #3383).

## Directories

| Directory | What is there | Read |
|---|---|---|
| `kit/` | the toolkit: constructors, surrogate, search funnel, packaging, coordination | the module reference in `AUTORESEARCH.md` |
| `local2d/` | open-boundary planar (2D-local) builders, layout search, distance-scaling theory | `local2d/README.md` |
| `audits/` | re-measure and compare what is on the board | `audits/README.md` |
| `campaigns/` | bounded, reproducible search tasks and their committed records | `campaigns/README.md` |
| `evidence/` | per-entry evidence bundles with their own scripts | the `README.md` in each bundle |
| `geometric_grafts/` | the affine-checkerboard contraction campaign and its reproduce scripts | the docstrings; `geometric_grafts/campaign.py` is the entry point |
| `literature/` | the literature harvest | `literature/README.md` |
| `provenance/` | the literature-novelty checker and `derived.json` | `provenance/README.md` |
| `impact/` | who uses the project: the metric definitions, the script that prints the baseline, and the dated baselines (issue #12007) | `impact/README.md` |
| `formal/` | bind a Lean development's code definition to a board entry: emit the entry's matrices as Lean literals, decode a development's literals back and compare them, and the QECLean-to-board qubit permutation for bivariate-bicycle entries (issue #7254) | `formal/README.md` |
| `families/` | the construction families behind the board's entries: canonical algebraic forms and where each recipe lives | `families/README.md` |
| `candidates/`, `out/`, `runs/` | gitignored working output: staging, run output, run logs | never cite them as evidence |
| `rfcs/` | design proposals for Tier 1 changes, written for maintainer review before any code | the document itself; RFC 0001 was issue #505 |

## Top-level scripts

Status: **canonical** is the one to use; **base** is extended or superseded by
another script and is kept for the narrower question it still answers;
**rebuild** reproduces one board entry from its parameters and searches
nothing; **audit** re-prices or triages what already exists.

| Script | Status | What it does |
|---|---|---|
| `cyclic_gb.py` | canonical | cyclic generalized-bicycle search stack over Z_m: designed-divisor construction plus the staged distance ladder |
| `local_sat.py` | canonical | 2D-local SAT search: every check is anchored at a lattice site and acts within a radius, and optionally inside at most M hardware modules (a fixed grid-block partition or a co-searched one, issue #5836), so each find carries a layout, a module assignment when asked for, and a geometric-efficiency score |
| `sat_rungs.py` | canonical | runs one rung of the 2D-local SAT ladder on `local_sat.py` and records how it ended (issue #2703) |
| `sat_search.py` | base | the unconstrained SAT formulation `local_sat.py` extends; its finds carry no layout and cannot enter the 2D-local tracks |
| `build_halved_pp.py` | canonical | symplectic-halved CPM pair-partition codes (arXiv:2609.30069) |
| `multiband_surface.py` | canonical | the general multi-band dense-packed surface family; `build_dense_surface.py` is one fixed point of it |
| `apm_kasai.py` | canonical | Kasai affine-permutation CSS family (arXiv:2504.17790) at board-admissible blocklengths |
| `kasai_affine_sweep.py` | canonical | sweep of `sample_kasai_affine` over the n = 630-682 band only that sampler reaches, staged with the refine pass a coarse reading needs |
| `quadcycle4d.py` | canonical | quadcycle codes, the 4D multi-cyclic family of arXiv:2610.10731 |
| `uq_finite_instances.py` | rebuild | the three headline cyclic quadcycle rows of arXiv:2612.37575, checked for n, k, and check weight 12; distance is not searched |
| `tile_gb_components.py` | rebuild | the two explicit twisted-torus generalized-bicycle components of arXiv:2612.40289, checked for n and k |
| `quadricycle.py` | canonical | quadricycle codes, rank-4 periodic generalized bicycles |
| `spc_product.py` | canonical | single-parity-check D-fold product codes, including the [[512,174,8]] instance |
| `hyperbolic_psl.py` | canonical | self-dual PSL(2,q) hyperbolic surface codes of arXiv:2610.10948, rebuilt from the construction |
| `ub_sweep.py` | canonical | univariate bicycle sweep, the Table I rows of arXiv:2605.14173 |
| `multi_yoke_light_basis.py` | canonical | decides whether a multi-yoked chain-code check matrix has a basis under the board's weight cap |
| `oneshot_count.py` | canonical | size and rank of the one-shot level map of arXiv:2610.02137 on real bases |
| `bb_table1.py` | base | transcription of the ten BB codes of arXiv:2407.03973 Table 1, which pins the BB convention; build BB codes with `kit/bb.py` |
| `graph_code_random.py` | audit | randomized search over small graph-code stabilizers |
| `graph_code_search.py` | audit | exhaustive search over small graph-code stabilizers |
| `graph_diag.py` | audit | diagnostic analysis for graph-code candidates |
| `stabilizer_backtrack.py` | audit | randomized/backtracking search for small stabilizer codes |
| `stabilizer_sat.py` | audit | SAT-based search for small stabilizer codes |
| `stabilizer_search.py` | audit | randomized search for small stabilizer codes |
| `bb_minweight_structure.py` | audit | samples minimum-weight BB logicals across seeds and reports their torus-orbit structure |
| `bb_mixed_logical.py` | audit | enumerates equal-weight mixed X/Z logical candidates and their torus orbits for small BB codes |
| `build_128_20_14.py` | rebuild | the [[128,20,14]] 2BGA entry from its group and supports |
| `build_254_14_16.py` | rebuild | the [[254,14,16]] generalized-bicycle entry from its trinomial supports |
| `build_96_8_12_2bga.py` | rebuild | the [[96,8,12]] 2BGA code on D_4 x Z_6 from the paper's supports |
| `build_dense_surface.py` | rebuild | the dense-packed surface entries ([[101,5,5]] and its larger sizes) as (HX, HZ, coords) |
| `foldbound.py` | audit | distance upper bound by folding a code onto a symmetric subspace; a refuter, not a layout tool |
| `qedist_audit.py` | audit | certify a challenge CSS code's exact distance with the optional external QEDist tool (research/kit/qedist.py); evidence only, not board certification || `annihilator_sweep.py` | audit | the annihilator attack over the board's uncertified block-shaped entries (issue #2706) |
| `board_bar.py` | audit | the smallest undominated d for a candidate (n, k, w), read off the board before any distance search |
| `kit/autkit_adapter.py` | canonical | optional adapter for AutKit (`autkit==0.1.0`, arXiv:2612.29357): `census_generators` returns validated qubit-permutation generators for the CSS structural census, and `fold_gate_claims` returns trusted-verifier-accepted basis-free `match` claims (used by `research/gate_backfill.py --fold`); missing tool fails closed with the pinned install command |
| `kit/equivalence.py` | canonical | decides a Weisfeiler-Leman equivalence flag at packaging time with `audits/permutation_audit.py`'s procedure, so `kit/promote.py` and `qldpc submit` refuse an exhibited permutation and tick the box on a separating invariant (issue #6186) |
| `kit/bulk_preflight.py` | canonical | preflight a batch of staged candidates in one command: refuses to gate without the accelerator, finds duplicates inside the batch, runs the gate with the verdict beside each file, reads the frontier verdicts and the batch's own dominance and the peer-audit status, and prints one status line per candidate (`ready`, `tie`, `needs-audit`, `batch-dominated`, `dominated`, `duplicate`, `blocked`) with a JSON record on `--json` (issue #7450) |
| `kit/erasure.py` | audit | erasure-aware diagnostic, non-scoring (issue #5808): the exact rank test for whether an erased qubit set is correctable (CSS per side, or symplectic), the erasure distance read off the committed witnesses and checked against that test (it equals d), the failure rate under independent erasures at each p by Monte Carlo with the exact test per sample, single-Pauli-type erasures for biased platforms, and an exact count of uncorrectable sets by size for small codes |
| `audits/erasure_board.py` | audit | one row per board entry up to a blocklength with those failure rates at p = 0.05, 0.1, 0.2 (both types, Z-only, X-only), the comparison the depolarizing distance cannot make between entries at the same (n, k, d); `audits/erasure-2026-11-29.csv` is the run over n <= 100 |
| `sat_wallmap.py` | audit | the 2D-local SAT wall map: one frontier per (grid, layers, radius, weight, t) read off research/audits/sat-rungs.jsonl and the board's local-sat-css entries (smallest G known SAT, largest G known UNSAT or closed by the counting bound, the open G with the budgets that walled them), written to research/campaigns/sat-2dlocal-wallmap-2026-11/wallmap.json; `plan` lists the open rungs to run next (issue #6183) |
| `shuttling_prototype.py` | audit | score declared atom-shuttling schedules and find greedy schedules for existing layouts (issue #5805) |
| `kit/staging.py` | canonical | index, dedup, and prune the staging root: one row per shelf from its `run.json` marker (campaign, candidates, gated, passed, board-advancing, already on the board, duplicates, size), byte-identical copies across shelves, and marker-only shelves; deletes only those two kinds of thing, and only on `--apply` (issue #7552) |
| `kit/amp_product.py` | canonical | amplifier-swapped level map over a committed base: `build_from_base(base, n_A)` returns `(HX, HZ)` for the tensor product of `codes/<base>.json`'s cocomplex with the all-ones `[[n_A, n_A-2, 2]]` amplifier, and `lift_witness` tensors a base logical with a weight-2 amplifier logical; the arithmetic and the weight/distance rules are the block formulas in the module docstring, and the map is the one `arXiv:2612.02151` / `arXiv:2610.02137` build with a `d_A = 2` amplifier |
| `does_it_advance.py` | audit | the gate's novelty block from parameters alone (`kit/frontier.novelty`), before paying for the gate: `--json` gives `board_advancing`, `advances_by`, `dominators`, `d_only_peers`, and the `collisions` block (slug taken, suggested suffix, ties at the point); a planar candidate reads the board as the gate does (issue #7442) |
| `derive_provenance.py` | audit | literature-versus-discovered provenance for every entry from the isomorphism check (issue #1279) |
| `reachability_campaign.py` | canonical | unified reachability campaign driver: enumerates parents, runs the distance ladder, asks `kit/dedup_oracle.py` whether the board or an open PR already holds each child (issue #6814), and stages the rest (issue #5822) |
| `reachability_campaign_k.py` | canonical | reachability campaign variant: TARGET=k mode for missing-k (k-gap) fills (issue #6495) |
| `revision_harvest.py` | canonical | distance-revision harvest (campaign 5 of issue #6198, issue #6813): runs `audits/leader_audit.py`'s RIS search at the reachability campaign's depth-proportional budget over board entries, staged candidates, open-PR codes, or the entries a fieldnote names, and emits each tightening as a revision candidate with its PR body; `--apply` performs the filing steps of `audits/README.md` in a checkout |
| `arxiv_watch.py` | audit | arXiv triage for papers that may carry a board-relevant code; claims, never distances |
| `circuit_autogen.py` | canonical | memory-circuit generation behind `qldpc submit` (issue #1848); flagged schedules (Johnson-coil and span flags) and the invariant two-block decomposition of the issue #4231 sweep |
| `redteam_inert_gadget.py` | audit | red-team artifact for the stabilizer circuit binding: builds gadget memories whose ancillas never read the data (PR 10582), which `verify/test_circuit_verify.py` requires the verifier to refuse |
| `circuit_backfill.py` | canonical | the same circuit path over board entries that have no circuit tier (issue #1026) |
| `gate_backfill.py` | canonical | compute and verify the `H` / `S` / `CX` transversal-gate claims of a CSS entry with an explicit symplectic logical basis, preserving existing claims and credit (issue #11082) |
| `ler_priority.py` | audit | the logical-error-rate backfill queue: circuit-bearing entries without `circuit.ler`, shallowest schedule first by TICK layers per round, with the `verify/ler_measure.py` command per entry (issue #6834) |
| `circuit_seed.py` | rebuild | the circuit-tier seed artifact for a rotated-surface-code entry (RFC 0001 Phase A) |
| `sga_codes.py` | canonical | symplectic group-algebra stabilizer codes of arXiv:2612.29199: random commuting base matrices over small groups, lifted and measured |
| `sga_catalogue.py` | canonical | validates entries of that paper's companion catalogue independently and stages them as submissions |
| `inplace_escape_2bga.py` | rebuild | the two-block group-algebra targets of arXiv:2612.29389 Table 1, from their groups and supports |
| `inplace_escape_2bga_sweep.py` | canonical | bounded random-support sweep over the groups of `inplace_escape_2bga.py`, screened against the board |
| `nadic_css.py` | rebuild | the three explicit n-adic CSS instances (Construction C) of arXiv:2612.24801 |
| `nadic_sweep.py` | canonical | bounded sparse-signature sweep of the same n-adic construction, screened against the board |

## Easily confused

- `local_sat.py` and `sat_search.py`: the second is the base the first extends.
  Without the locality constraint a find has no layout, so the 2D-local tracks
  cannot score it, and the search spends its budget on records that are
  worthless on arrival. Start from `local_sat.py`.
- `foldbound.py` and `local2d/fold_layout.py`: both "fold". The first folds a
  code onto an orbit-constant subspace to find a lighter logical, a distance
  upper bound. The second folds a periodic code into the plane to minimize its
  interaction radius, a layout. Opposite purposes, different subtrees.
- `kit/bb.py`, `bb_table1.py`, and `[[128,14,12]]`: `kit/bb.py` is the BB
  builder the manual and the tests use. `bb_table1.py` re-derives the paper's
  table to pin the convention and is not a second builder. The gross code
  [[144,12,12]] and [[128,14,12]] are already on the board, and the gate rejects
  a re-derivation of either as a duplicate.

Scratch scripts are `_`-prefixed and gitignored. A new top-level script
belongs in the table above; `test_research_readme.py` checks that it is.
