# Retrospective: layer-codes-2612-11822

Reviewer: fresh-session

## What happened

The campaign implemented the explicit two-sheet layer-code realization
(arXiv:2612.11822 SI.1) in `layer_code.py` (621 lines), calibrated it against
the paper's own instances before sweeping (output sizes match exactly per
`REPORT.md` lines 32-39, including piece numbers and one exact distance
reproduction), then enumerated 1,473 small CSS base codes x ~13-18 qubit
orders x s in {2,3,4} under the n<=1000 cap. The negative close is solid and
states its assumptions: no in-cap output can reach the weight-6/unrestricted
bar (bar 21-40 per `summary.json` `negative_results[0].detail`; mu never
exceeded 2, d_lb peaked at 14, RIS upper bounds on the 50 strongest outputs
peaked at 16, best gap 18 per `pass2_results.json` `best_gap`). Zero errors,
zero aborted experiments, and the run is reproducible in structure: the
snapshot head `b55b1cc96678…` in `summary.json` is the current HEAD, so the
kit modules it used (`research/kit/search.py`, `research/board_bar.py`,
`research/kit/campaign.py`) are the ones on the tree now.

The budget accounting is where the run's declared numbers stop meaning
anything. `campaign.json` declares 400 candidates and 6 cpu_hours;
`summary.json` records 15,063 candidates_screened consumed and
`stopped_by: budget_exhausted ("candidates_screened reached 15063 of 400")` —
37x over — while `remaining.cpu_hours` stays 6. The cause is in the runner:
`run_sweep.py:260-262` records a `trials=1, backend="mu_bound"` screen for
every cheap closed-form point, and `run_sweep.py:364-365` spends
`candidates_screened=len(uniq) + len(records)`, charging 14,749 free
mu-bound evaluations into the same budget field the declaration meant for
exact builds and RIS screens. It also spends `walltime_hours` while the
campaign declares `cpu_hours`, so no time field is ever charged. The stop
trigger therefore never fired during the work; the enumeration simply
finished and then reported itself exhausted. I could not decompose the
15,063 across the three executor runs (the staging journals are not
committed), nor reconcile 14,749 records in `sweep_results.json`
(`summary_in.records`) with the 14,693 in-cap points the REPORT and
`summary.json` `negative_results[0].detail` state.

The largest avoidable loss in the sweep itself: pass 1 picked the top 150
candidates by margin (d_lb - bar) and exact-built 103 of them, but 93 were
direct sums rejected by the screen's pre-pass (`sweep_results.json`
`summary_in.audit.rejected_disconnected: 93`), so pass 1's exact screening
effectively covered only 10 connected outputs. The kit already offers the
check (`block_structure`, `research/kit/prescreen.py:97`; `search.py:228-230`
applies it) — the pick stage just never called it. Pass 2's docstring
(`run_pass2.py:3-6`) candidly records the second selection fault: ranking by
margin favors small n, so pass 2 re-ranked by d_lb and screened 50 more.

One reproducibility fault the runner could not have noticed: both passes
derive their per-base RNG from `abs(hash(bname)) % 2**31`
(`run_sweep.py:224`, `run_pass2.py:47`). CPython randomizes string hashing
per process — I verified two `python3` runs give 182860437 and 1290258275 for
the same name — so the "8 random orders per base" are a different set in
pass 1, in pass 2, and in any rerun. The campaign's order coverage claim is
therefore not exactly reproducible, and pass 2 did not rank the same point
set pass 1 enumerated.

What I could not determine from the files: whether any coprime-interleave
order was discarded for reasons other than k<1 or a `mu is None` (the
enumeration counts are aggregated), and the per-run wall-time split beyond
the screen audits (26.77 s pass 1, 1993.22 s pass 2 — pass 2's RIS screen was
~90% of the measured compute).

## Suggestions: qldpc-challenge

### Split the campaign budget unit for bound evaluations from exact screens

- Evidence: `summary.json` `budget.declared.candidates_screened: 400` vs
  `budget.consumed: 15063` and `stopped_by: "candidates_screened reached
  15063 of 400"`; `run_sweep.py:260-262` (`record_screen(trials=1,
  backend="mu_bound")` per closed-form point) and `run_sweep.py:364-365`
  (`spend(candidates_screened=len(uniq) + len(records))` charging both
  units), plus `walltime_hours` spent against a declared `cpu_hours`
  (`campaign.json` `budget.cpu_hours: 6`; `summary.json`
  `budget.remaining.cpu_hours: 6` never decreases).
- Expected effect: a declared budget binds at the unit the campaign meant;
  the stop trigger can fire mid-run instead of after the work is done, and
  the `remaining` field is a real number a scheduler can read.
- Done when: `research/kit/campaign.py`'s budget schema
  (`BUDGET_FIELDS`, line 666) either adds a separate field for cheap
  closed-form/bound evaluations (e.g. `points_evaluated`) with
  `candidates_screened` documented as exact materializations + RIS screens,
  or `spend`/`budget_exhausted` warns when one field mixes both; a campaign
  declaring 400 candidates stops near 400 exact screens, and wall/cpu spend
  lands in a charged field.
- Already tracked: searched unitaryfoundation/qldpc-challenge issues for
  "budget candidates_screened", "campaign budget unit", and "seed" — #4028
  and #2219 define the campaign schema generally but neither names the
  bound-evaluation vs screened-candidate split; searched
  `research/campaigns/*/RETRO*.md` — none exist yet (this is the first).

### Add a stable named-seed helper; ban `abs(hash(str))` in campaign runners

- Evidence: `run_sweep.py:224` and `run_pass2.py:47` use
  `np.random.default_rng(abs(hash(bname)) % (2**31))`; CPython randomizes
  `hash(str)` per process (verified: two `python3` invocations return
  182860437 and 1290258275 for `'paper-422'`), so the random order sets
  differ between the two passes and across reruns, and the campaign's
  "~18 orders per base" coverage is not reproducible.
- Expected effect: multi-pass campaigns rank and screen the same point set,
  and a rerun of any sweep reproduces its per-item randomness exactly.
- Done when: a helper (e.g. `research/kit/coordination.py` or
  `research/kit/campaign.py`: `stable_seed(name) -> int` via hashlib) exists
  and `research/AUTORESEARCH.md` tells runners to derive per-item seeds from
  it; `grep -rn "abs(hash(" research/` finds no uses outside the historical
  campaign folders.
- Already tracked: searched issues for "PYTHONHASHSEED hash seed
  reproducible" and "seed" — nothing about RNG seed stability (#7384 is
  note-seeding from provenance, unrelated); no RETROs exist yet.

### Let a campaign persist its full point table for follow-up passes

- Evidence: `run_sweep.py:366-375` writes only `records_top` (top 40 by
  margin) to `sweep_results.json`, so `run_pass2.py:41-77` re-derives every
  (base, order, s) point by copying `run_sweep.py:223-261`'s enumeration
  loop — ~40 duplicated lines that also inherited the hash-seed bug above,
  re-ranking a different point set than pass 1 swept.
- Expected effect: a second ranking pass reads the first pass's full table
  (screened points with their d_lb, bar, mu, order) instead of recomputing
  and duplicating selection logic; two-pass campaigns become cheap and
  consistent.
- Done when: the kit offers a way to dump the full in-cap point table
  (e.g. a `Ledger`/`write_summary` option or a small helper writing
  `points.jsonl` beside the journal) and a new campaign's second pass loads
  it; the re-enumeration pattern in `run_pass2.py` no longer recurs.
- Already tracked: searched issues for "records table persist sweep" —
  #7797, #2863, #2992, #2328 came up and are unrelated; no RETROs exist yet.

## Suggestions: code-calculus

Not applicable.
