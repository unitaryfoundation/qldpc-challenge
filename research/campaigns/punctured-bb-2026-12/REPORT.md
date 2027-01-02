# Punctured-BB campaign report (arXiv:2612.11514 family)

## Outcome

Eight gate-passed, board-advancing candidates staged across the campaign;
five distinct (n, k, d, w, cell) points were submitted on the maintainer's
instruction and are fully green on CI:

| PR | Code | Note |
|---|---|---|
| #9559 | [[340,136,15]] w=16 | dominates [[371,130,15]] |
| #9560 | [[340,136,16]] w=18 | dominates [[371,130,15]], [[415,104,16]] |
| #9561 | [[234,78,15]] w=18 | on the Pareto frontier (sparse region) |
| #9562 | [[252,84,10]] w=10 | dominates [[288,48,8]], [[270,30,9]], [[290,64,6]]; d = w = 10 held through the 2M-trial ladder |
| #9563 | [[252,84,16]] w=18 | dominates [[254,84,16]], [[256,44,16]] |

The three unsubmitted survivors are two parameter ties (a second code at
[[252,84,10]] and at [[252,84,17]]) and the sibling [[252,84,16]] the kept
[[252,84,17]]-derived code dominates; all remain staged with verdicts.

## What was run

- Lane B (below rate 3/7): 6,000 draws across w ∈ {10, 12, 14, 16, 18},
  2,000 fast-RIS trials per candidate, board-dominance prefilter; 1,194–1,200
  screened per weight; 10 gated; 6 gate-passed survivors, every d = w claim
  at w ≥ 16 tightened by the ladder (to 14–17) and re-staged with the
  ladder's witness.
- Lane A (rate > 3/7, the long shot): 4,000 draws at w ∈ {16, 18};
  a clean negative — the 2,000-trial screen itself refuted 98.5% of the
  w = 16 draws, and all 8 gated candidates were refuted (lightest logicals
  of weight 10–16 against the claimed cap 18).
- Pilot dry runs validated the pipeline end to end and produced the two
  [[340,136,*]] survivors.

## Spend

10,040 candidates screened, about 3.0 wall-hours across the three runs on six
cores (screening at 2,000 fast-RIS trials per draw; gate ladders to 2,000,000
accelerator trials for the gated candidates).

## Corrections made after the run

- The filing search tightened two claims further (234-78: 16→15; 252-84:
  17→16); the two affected PR notes initially kept stale tighten history and
  were corrected by follow-up commits on the PR branches.
- The per-run `summary.json`/`manifest.json` were overwritten by each run;
  the committed summary is rebuilt from the three journals with all
  experiment rows kept (the kit's (family, seed) merge key would have folded
  the pilot rows over the real sweeps — see RETRO.md).

## What a negative would teach (recorded in the summary)

The rate > 3/7 regime of this family holds no d = w saturation at this depth
(4,000 draws plus deep ladders). Revisit if: an exact-certification-guided
search, or w ≥ 20 where the cap gives more room, or a constructor that breaks
the d ≤ w cap (the non-abelian routes of the same paper's reference list).
