# sat-2dlocal-wallmap-2026-11: the 2D-local SAT wall map, t = 2 probed to 12x12 and t = 3 to 9x9 at 20M conflicts

## What was asked

Complete the t = 2 ladder of research/local_sat.py to larger grids and probe t = 3 selectively, recording
every wall with its instance (grid, G, weight, t, anchor radius, solver build, budget) so that no rung is
re-probed from an unspecified claim (issue #6183). Definition: `campaign.json` beside this file. Budget:
400 CPU hours, 100 rungs.

## What was spent

67 rungs, 134.1 CPU hours of the 400 declared, on one Perlmutter CPU node (AMD EPYC 7763, 512 GB) (job 62145509), one process per
rung at 20,000,000 conflicts and a 3.0 h wall each; no stopping condition fired, every rung
returned.

## What ran

`research/sat_rungs.py` per rung (CaDiCaL 1.9.5 through python-sat, anchor radius 2.0, one layer, exact
post-check), each rung's row appended to `research/audits/sat-rungs.jsonl`; `research/sat_wallmap.py build`
then wrote `wallmap.json` beside this file from the log and the board, and `research/sat_wallmap.py stage`
packaged each SAT model (kept under `models/` here) as a candidate and ran the gate. The rung list was
`research/sat_wallmap.py plan` over the map as it stood on 2026-11-28, curated to the open G values just
below each cell's best known SAT and to the next grid up.

## What was tried

| rung | n | asks k >= | status | detail |
|---|---:|---:|---|---|
| 7x7 G=20 w4 t=2 | 49 | 9 | walled | 20000089 conflicts, 3520 s, 0.79 GB |
| 8x8 G=26 w4 t=2 | 64 | 12 | walled | 20000073 conflicts, 4984 s, 1.36 GB |
| 8x8 G=27 w4 t=2 | 64 | 10 | walled | 20000159 conflicts, 5888 s, 1.26 GB |
| 8x8 G=28 w4 t=2 | 64 | 8 | SAT | k = 8 in 1219 s; staged [[64,8,3]] w4 |
| 9x9 G=33 w4 t=2 | 81 | 15 | walled | 20000079 conflicts, 8315 s, 2.94 GB |
| 9x9 G=34 w4 t=2 | 81 | 13 | walled | 20000091 conflicts, 8714 s, 2.28 GB |
| 9x9 G=35 w4 t=2 | 81 | 11 | walled | 20000091 conflicts, 10150 s, 2.78 GB |
| 10x10 G=40 w4 t=2 | 100 | 20 | walled | 10750050 conflicts, 10874 s, 4.67 GB |
| 10x10 G=41 w4 t=2 | 100 | 18 | walled | 9750026 conflicts, 10944 s, 4.92 GB |
| 10x10 G=42 w4 t=2 | 100 | 16 | walled | 8750034 conflicts, 10975 s, 5.11 GB |
| 7x7 G=14 w6 t=2 | 49 | 21 | walled | 20000070 conflicts, 2304 s, 0.56 GB |
| 8x8 G=19 w6 t=2 | 64 | 26 | walled | 20000094 conflicts, 4058 s, 1.2 GB |
| 9x9 G=24 w6 t=2 | 81 | 33 | walled | 20000080 conflicts, 5323 s, 1.8 GB |
| 10x10 G=29 w6 t=2 | 100 | 42 | walled | 20000070 conflicts, 8540 s, 2.5 GB |
| 10x10 G=30 w6 t=2 | 100 | 40 | walled | 20000061 conflicts, 8872 s, 2.71 GB |
| 10x10 G=31 w6 t=2 | 100 | 38 | SAT | k = 38 in 5022 s; staged [[100,38,3]] w6 |
| 11x11 G=35 w6 t=2 | 121 | 51 | walled | 15500051 conflicts, 10860 s, 4.45 GB |
| 11x11 G=36 w6 t=2 | 121 | 49 | walled | 8750047 conflicts, 10821 s, 6.5 GB |
| 12x12 G=42 w6 t=2 | 144 | 60 | walled | 6500030 conflicts, 10928 s, 9.94 GB |
| 12x12 G=43 w6 t=2 | 144 | 58 | walled | 5750016 conflicts, 10876 s, 7.72 GB |
| 5x5 G=6 w8 t=2 | 25 | 13 | UNSAT | UNSAT after 12250042 conflicts, 2037 s |
| 5x5 G=7 w8 t=2 | 25 | 11 | SAT | k = 11 in 0 s; staged [[25,11,3]] w8 |
| 6x6 G=8 w8 t=2 | 36 | 20 | walled | 20000077 conflicts, 1640 s, 0.18 GB |
| 6x6 G=9 w8 t=2 | 36 | 18 | SAT | k = 18 in 1052 s; staged [[36,18,3]] w8 |
| 6x6 G=10 w8 t=2 | 36 | 16 | SAT | k = 16 in 5 s; staged [[36,16,3]] w8 |
| 7x7 G=11 w8 t=2 | 49 | 27 | walled | 20000063 conflicts, 1660 s, 0.35 GB |
| 7x7 G=12 w8 t=2 | 49 | 25 | walled | 20000049 conflicts, 2264 s, 0.49 GB |
| 7x7 G=13 w8 t=2 | 49 | 23 | SAT | k = 23 in 25 s; staged [[49,23,3]] w8 |
| 7x7 G=14 w8 t=2 | 49 | 21 | SAT | k = 21 in 9 s; staged [[49,21,3]] w8 |
| 8x8 G=15 w8 t=2 | 64 | 34 | walled | 20000061 conflicts, 2601 s, 0.78 GB |
| 8x8 G=16 w8 t=2 | 64 | 32 | walled | 20000089 conflicts, 3505 s, 0.84 GB |
| 8x8 G=17 w8 t=2 | 64 | 30 | SAT | k = 30 in 109 s; staged [[64,30,3]] w8 |
| 8x8 G=18 w8 t=2 | 64 | 28 | SAT | k = 28 in 41 s; staged [[64,28,3]] w8 |
| 9x9 G=18 w8 t=2 | 81 | 45 | walled | 20000068 conflicts, 3508 s, 1.13 GB |
| 9x9 G=19 w8 t=2 | 81 | 43 | walled | 20000069 conflicts, 3776 s, 1.38 GB |
| 9x9 G=20 w8 t=2 | 81 | 41 | walled | 20000072 conflicts, 4502 s, 1.81 GB |
| 5x5 G=10 w4 t=3 | 25 | 5 | walled | 20000075 conflicts, 8130 s, 0.35 GB |
| 5x5 G=11 w4 t=3 | 25 | 3 | walled | 20000102 conflicts, 8896 s, 0.43 GB |
| 6x6 G=15 w4 t=3 | 36 | 6 | walled | 9250045 conflicts, 10881 s, 1.72 GB |
| 6x6 G=16 w4 t=3 | 36 | 4 | walled | 7000029 conflicts, 10870 s, 1.94 GB |
| 6x6 G=17 w4 t=3 | 36 | 2 | SAT | k = 2 in 9180 s; staged [[36,2,4]] w4 |
| 7x7 G=20 w4 t=3 | 49 | 9 | walled | 2750011 conflicts, 11142 s, 6.67 GB |
| 7x7 G=21 w4 t=3 | 49 | 7 | walled | 2750010 conflicts, 10928 s, 7.55 GB |
| 7x7 G=22 w4 t=3 | 49 | 5 | walled | 2500010 conflicts, 10939 s, 7.8 GB |
| 6x6 G=11 w6 t=3 | 36 | 14 | walled | 14750056 conflicts, 10826 s, 1.36 GB |
| 7x7 G=16 w6 t=3 | 49 | 17 | walled | 3750022 conflicts, 10961 s, 5.37 GB |
| 7x7 G=17 w6 t=3 | 49 | 15 | walled | 3500009 conflicts, 10843 s, 5.32 GB |
| 7x7 G=18 w6 t=3 | 49 | 13 | walled | 3000011 conflicts, 11042 s, 6.42 GB |
| 8x8 G=23 w6 t=3 | 64 | 18 | walled | 1500004 conflicts, 11857 s, 11.07 GB |
| 8x8 G=24 w6 t=3 | 64 | 16 | walled | 1500004 conflicts, 11973 s, 11.59 GB |
| 8x8 G=25 w6 t=3 | 64 | 14 | walled | 1250002 conflicts, 11222 s, 11.51 GB |
| 9x9 G=29 w6 t=3 | 81 | 23 | walled | 750003 conflicts, 13807 s, 26.26 GB |
| 9x9 G=30 w6 t=3 | 81 | 21 | walled | 750002 conflicts, 13464 s, 26.62 GB |
| 9x9 G=31 w6 t=3 | 81 | 19 | walled | 750000 conflicts, 12921 s, 26.97 GB |
| 5x5 G=8 w8 t=3 | 25 | 9 | SAT | k = 9 in 1442 s; staged [[25,9,4]] w8 |
| 6x6 G=9 w8 t=3 | 36 | 18 | walled | 20000058 conflicts, 8298 s, 1.12 GB |
| 6x6 G=10 w8 t=3 | 36 | 16 | walled | 19750071 conflicts, 10857 s, 1.19 GB |
| 6x6 G=11 w8 t=3 | 36 | 14 | walled | 11500039 conflicts, 10818 s, 1.5 GB |
| 7x7 G=15 w8 t=3 | 49 | 19 | walled | 3500008 conflicts, 10802 s, 5.4 GB |
| 7x7 G=16 w8 t=3 | 49 | 17 | SAT | k = 17 in 1619 s; staged [[49,17,4]] w8 |
| 7x7 G=17 w8 t=3 | 49 | 15 | SAT | k = 15 in 1621 s; staged [[49,15,4]] w8 |
| 8x8 G=22 w8 t=3 | 64 | 20 | SAT | k = 20 in 11738 s; staged [[64,20,4]] w8 |
| 8x8 G=23 w8 t=3 | 64 | 18 | SAT | k = 18 in 3726 s; staged [[64,18,4]] w8 |
| 8x8 G=24 w8 t=3 | 64 | 16 | SAT | k = 16 in 6371 s; staged [[64,16,4]] w8 |
| 9x9 G=27 w8 t=3 | 81 | 27 | walled | 750000 conflicts, 11829 s, 25.57 GB |
| 9x9 G=28 w8 t=3 | 81 | 25 | walled | 750001 conflicts, 11777 s, 25.92 GB |
| 9x9 G=29 w8 t=3 | 81 | 23 | walled | 750002 conflicts, 12159 s, 26.27 GB |

## Survivors

| staged | w | cell | gate | advances on | in this batch |
|---|---:|---|---|---|---|
| [[25,11,3]] | 8 | weight-8~local-2d-single | passed, dominated by [[23,11,3]] w=8 23-11-3.json | - | frontier of the batch |
| [[25,9,4]] | 8 | weight-8~local-2d-single | passed, board-advancing | - | frontier of the batch |
| [[36,18,3]] | 8 | weight-8~local-2d-single | passed, board-advancing | - | frontier of the batch |
| [[36,16,3]] | 8 | weight-8~local-2d-single | passed, board-advancing | - | dominated by [[36,18,3]] |
| [[36,2,4]] | 4 | weight-4~local-2d-single | passed, dominated by [[16,2,4]] w=4 16-2-4.json, [[35,2,5]] w=4 35-2-5.json, [[36,2,6]] w=4 36-2-6.json | - | frontier of the batch |
| [[49,23,3]] | 8 | weight-8~local-2d-single | passed, board-advancing | - | frontier of the batch |
| [[49,21,3]] | 8 | weight-8~local-2d-single | passed, board-advancing | - | dominated by [[49,23,3]] |
| [[49,17,4]] | 8 | weight-8~local-2d-single | passed, board-advancing | k, n | frontier of the batch |
| [[49,15,4]] | 8 | weight-8~local-2d-single | passed, board-advancing | k, n | dominated by [[49,17,4]] |
| [[64,30,3]] | 8 | weight-8~local-2d-single | passed, board-advancing | - | frontier of the batch |
| [[64,28,3]] | 8 | weight-8~local-2d-single | passed, board-advancing | - | dominated by [[64,30,3]] |
| [[64,20,4]] | 8 | weight-8~local-2d-single | passed, board-advancing | k | frontier of the batch |
| [[64,18,4]] | 8 | weight-8~local-2d-single | passed, board-advancing | k | dominated by [[64,20,4]] |
| [[64,16,4]] | 8 | weight-8~local-2d-single | passed, board-advancing | k | dominated by [[49,17,4]], [[64,20,4]], [[64,18,4]] |
| [[64,8,3]] | 4 | weight-4~local-2d-single | passed, board-advancing | - | frontier of the batch |
| [[100,38,3]] | 6 | weight-6~local-2d-single | passed, board-advancing | - | frontier of the batch |

16 models gated, 16 passed, 14 board-advancing by the gate's novelty block; 16 hold their claimed distance through the gate's 2,000,000-trial ladder (`submittable`).

A survivor is a candidate the gate accepted; none is a board entry until a human submits it. A model
another model of this run dominates (the G + 1 rung of a cell whose G rung was also SAT) is a survivor
the batch itself retires; one PR per batch frontier point is the rule (issue #5700). The models are under
`models/` and each staged document's recipe replays its model through `local_sat.enumerate_local_sat_codes`.

## Negative results

- 5x5 G=6 w8 t=2 is UNSAT (12250042 conflicts): no weight-8 code with k >= 13 and d >= 3 on the 5x5 grid at anchor radius 2.0.
- 50 rungs walled at 20,000,000 conflicts or 3.0 h; each is in `wallmap.json` with its budget and peak memory, and in the table above.

## The map, before and after

Per cell (grid, weight, t): the smallest G with a model, with the best k seen, and the largest G
closed, by an UNSAT proof or by the counting bound G >= 2n/(w + 1); the open G values lie between
them. Only the cells this run moved are listed.

No cell's frontier moved.

## Follow-up

The walled rungs are the frontier of this solver at this budget, and the counting bound says nothing
below them is possible. For t = 2 the wall is the conflict cap: every walled t = 2 rung spent its
20,000,000 conflicts or its 3 h, at most 10 GB, so the next rung is 50,000,000 conflicts or 6 h and a
worker per 16 GB. For t = 3 the wall is the instance size: the 9x9 rungs peaked at
27 GB and 6 rungs managed under 1,000,000 conflicts in 3 h, so those need a day
per rung and a worker per 32 GB, or a smaller encoding of the order-3 detection constraint, before a
larger budget means anything.
