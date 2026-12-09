# Retrospective: layer-codes-2612-11822

Reviewer: fresh-session

## What happened

The campaign implemented the explicit two-sheet layer-code realization
(arXiv:2612.11822 SI.1) in `layer_code.py` (621 lines), calibrated it against
the paper's own instances before sweeping (output sizes match exactly per
`REPORT.md` lines 32-39, including piece numbers and one exact distance
reproduction), then enumerated 1,473 small CSS base codes x ~13-18 qubit
orders x s in {2,3,4} under the n<=1000 cap. Pass 1 exact-built the 150
best-margin points (103 distinct builds; 93 were direct sums the screen's
pre-pass rejected — `research/kit/prescreen.py:97` (`block_structure`) was
available and `search.py` applies it, but the pick stage never called it —
leaving 10 connected outputs), pass 2 re-ranked by d_lb and screened 50 more
(`run_pass2.py:3-6` records that selection fault; `audit.seconds` 1993.22 is
~90% of pass 2's measured compute). Zero errors, zero aborted experiments, no
survivors: no output reaches the weight-6/unrestricted bar (bar 21-40; mu
never exceeded 2, d_lb peaked at 14, RIS upper bounds peaked at 16, best gap
18 per `pass2_results.json` `best_gap`).

Since the first review, two more passes ran and both negatives stand.
First, the caps were re-read correctly: `admissible()`
(`verify/qldpc_verify.py:149`, constants at lines 137-142) admits any check
weight up to MAX_CHECK_WEIGHT=32 and any claimed d at n <= BASE_MAX_N=700,
and binds w<=8/d<=40 only for 700<n<=1000 — I re-verified this on the current
tree. Under the corrected caps a measured heavy-check sweep (base checks up
to weight 16, 1,611 bases sized for n<=700, ~18 orders, s in {2,3}) produced
7,176 in-cap points, max piece-number bound 10, best margin -17, plus an
analytical lifted-variant parity no-go (the weight-32 variant loses the
amplification in both parities; `summary.json`
`negative_results[1].detail`, assumptions state it is analytical). Second, a
third pass (`run_probe.py`) probed the compressed spacing s=1 — the SI's
s>=2 is a locality requirement only, and the constructor now accepts s>=1 —
with an exhaustive kit census of all CSS classes at n=4..8 plus sampled bases
at 9..11: 99,486 in-cap points at n<=700, zero clear the bar on the lower
bound, max d_lb 12, max mu (8,4), 180 builds screened at 8k trials with 60
flagged board-dominated, best measured gap 22 (`probe_results.json`
`points`/`clearing_lb`/`max_d_lb`/`max_mu`/`best_gap`). One small prose
fault in that negative: `summary.json` `negative_results[2].detail` and
`REPORT.md` lines 146-148 attribute the best gap to the "strongest outputs
[[592..648,1,<=14]] against bars 37-39", but in `probe_results.json` `rows`
those points have gaps 23-28; the gap-22 minimum belongs to the n=534-562,
bar-35, d_ub-13 rows. The negative is not overstated (the named outputs are
no better than the rows that set the minimum), only misattributed.

The two honest reopeners were dispositioned. The subquadratic-size
both-side-amplified realization (the paper's open question) is closed at the
line level: the two-species line design satisfies all *aligned* commutation
pairs but fails at L>=3 with the predicted shifted-pair anticommutation
(8 anticommuting pairs at L=3, 16 at L=4; L=2 is the degenerate collapse
case), reported in `REPORT.md` lines 161-178 with the three-way obstruction
argument. The blocklength-tier reopener was quantified against the weight-6
frontier and declined: the crossing sits at n ~ 2.3e3 to 1e14 depending on
base quality (REPORT.md lines 189-197), i.e. a 1,500x-10,000x raise of
BASE_MAX_N at realistic base quality, where the gate's runtime is the
practical blocker long before the mathematics. Independently, the constructor
was cross-validated against the Gu et al. implementation (arXiv:2510.06659,
PRL 136, 210601, github.com/cahalibor/random-layer-codes): both agree on
k=K_in, max check weight <=6, and exact commutation on every tested input
(REPORT.md lines 220-228), and their per-axis spacing constants with c=1
allowed independently confirm the s=1 finding. The constructor is being
promoted to the kit (open PR "kit: the explicit
two-sheet layer-code constructor, promoted from campaign use"; its file
matches the campaign-folder version — `layer_code.py` in this folder —
except docstrings and one unused import)
and the campaign folder is filed as open PR "campaign: layer-codes-2612-11822
— layer-code construction cannot advance the board at the current caps".
Two suggestions of the previous review are addressed by open PR "kit:
process-stable seeds and a point-table writer for two-pass campaigns"
(`coordination.stable_seed`, `campaign.write_points`/`read_points`) and are
dropped below; the third pass had already worked around the seed bug itself
(`run_probe.py:134` derives a deterministic per-base seed, unlike passes 1-2
at `run_sweep.py:224` and `run_pass2.py:47`).

The budget accounting is still where the declared numbers stop meaning
anything, now larger: `summary.json` records 121,905 candidates_screened
consumed against a declared 400 (remaining: -121,505) with `stopped_by`
"candidates_screened reached 121905 of 400", while `remaining.cpu_hours`
stays 6 and every pass spends `walltime_hours` against a declared
`cpu_hours` (`run_sweep.py:364-365`, `run_probe.py:225`). The stop trigger
never fired during the work; it is reported post hoc. Commit 6c7cabbf5
(post-run, from the calculus-smellcheck retro) added `Ledger.spend_from_json`
for measured lane seconds but left `candidates_screened` mixing bound
evaluations with exact screens (`BUDGET_FIELDS`,
`research/kit/campaign.py:672`). Worse, the heavy-check sweep's ~7,567-unit
spend is visible in the ledger but cannot be re-checked: that pass, unlike
passes 1-3, left no runner script or point table in the folder — only the
aggregate in `summary.json` and REPORT.md prose, and the anticommutation
counts for the line-level closure are likewise prose-only (the journals went
to `coordination.staging_dir()` and are not committed). What I could not
determine from the files: the exact decomposition of the 121,905 across the
passes (the arithmetic gives ~7,567 for the heavy sweep), the census pool's
exact size (7,947 connected classes is stated at `REPORT.md` lines 137-140
but not recorded in `probe_results.json`), and the per-pass wall-time split
beyond the recorded `audit.seconds`. On revision: the final summary's
`snapshot.head` is 6747bd53 (branch submit-112-18-10, the worktree the later
passes ran on), not an ancestor of current main; `research/kit/campaign.py`
and `coordination.py` have since changed locally, while `search.py`,
`board_bar.py`, `census_css.py` and `verify/qldpc_verify.py` are identical
between the run head and HEAD (checked with `git diff --stat`), so the
evidence base of the negatives is unchanged.

## Suggestions: qldpc-challenge

### Split the campaign budget unit for bound evaluations from exact screens

- Evidence: `summary.json` `budget.consumed.candidates_screened: 121905` vs
  `budget.declared.candidates_screened: 400`, `remaining.candidates_screened:
  -121505`, and `stopped_by.detail: "candidates_screened reached 121905 of
  400"`; `run_sweep.py:260-261` (`record_screen(trials=1,
  backend="mu_bound")` per closed-form point) and `run_probe.py:220-223`
  (`record_screen(trials=1, backend="structural")` per probed point) both
  feed `spend(candidates_screened=len(points))` (`run_sweep.py:364-365`,
  `run_probe.py:225`) into the same unit the declaration meant for exact
  builds and RIS screens, while every pass spends `walltime_hours` against a
  declared `cpu_hours` (`remaining.cpu_hours` stays 6 throughout).
- Expected effect: a declared budget binds at the unit the campaign meant;
  the stop trigger can fire mid-run instead of after the work is done, and
  the `remaining` field is a real number a scheduler can read.
- Done when: `research/kit/campaign.py`'s `BUDGET_FIELDS` (line 672) either
  adds a separate field for cheap closed-form/bound evaluations (e.g.
  `points_evaluated`) with `candidates_screened` documented as exact
  materializations + RIS screens, or `spend`/`budget_exhausted` warns when
  one field mixes both; a campaign declaring 400 candidates stops near 400
  exact screens, and wall/cpu spend lands in a charged field.
- Already tracked: searched unitaryfoundation/qldpc-challenge issues for
  "budget candidates_screened" and "campaign budget unit" — none;
  `research/campaigns/*/RETRO*.md` — the calculus-smellcheck-2026-12-09
  retro's measured-lane-seconds suggestion was implemented as
  `Ledger.spend_from_json` in commit 6c7cabbf5, but that does not split the
  `candidates_screened` unit; no other retro raises it.

### Read the blocklength caps from the verifier, not from runner constants

- Evidence: `run_sweep.py:49` (`N_OUT_CAP = 1000  # verify/qldpc_verify.py
  MAX_N`) and `campaign.json` `constraints.n: [100, 1000]` treat w<=8/d<=40
  as binding at every n, while `verify/qldpc_verify.py:137-152` is two-tier —
  any weight up to MAX_CHECK_WEIGHT=32 and any claimed d at n <=
  BASE_MAX_N=700. The misread was discovered mid-campaign and re-derived by
  hand (`REPORT.md` "Addendum: corrected caps"; `summary.json`
  `negative_results[1].assumptions`), forcing a second sweep design (heavy
  base checks, n<=700 tier) that the first pass's constraints foreclosed.
  The kit already consumes the contract elsewhere —
  `research/kit/multisize.py:143` and `research/kit/calculus_bridge.py:514`
  call `qldpc_verify.admissible` — but `research/kit/campaign.py` and
  `research/AUTORESEARCH.md` never point campaign runners at it.
- Expected effect: a campaign's cap constants come from the verifier instead
  of being restated, so a cap-driven search design is right on the first
  pass instead of needing a mid-run correction and a second sweep.
- Done when: the kit re-exports `admissible()`/`BASE_MAX_N` (or a small caps
  helper) and `research/AUTORESEARCH.md`'s cap guidance tells runners to
  derive admissible regions from it; a new campaign's runner cites the
  verifier constant rather than hardcoding 700/1000.
- Already tracked: searched issues for "BASE_MAX_N", "admissible", and
  "MAX_N cap campaign" — #4010 ("Consider a staged lift of the n cap from
  700 to 1000") tracks cap *movement*, not exposing the two-tier contract to
  campaign runners; nothing covers the exposure gap. This campaign's
  crossing table (REPORT.md lines 189-197) is direct input to #4010's
  "is a raise worth it" question for the layer family.

### Require a committed point table and runner with every enumerated negative

- Evidence: `summary.json` `negative_results[1].detail` claims 7,176 in-cap
  points for the heavy-check sweep and the line-level closure cites 8/16
  anticommuting pairs at L=3/4 (`REPORT.md` lines 161-178), but the folder
  holds a runner and results JSON only for passes 1, 2 and the probe
  (`run_sweep.py`/`sweep_results.json`, `run_pass2.py`/`pass2_results.json`,
  `run_probe.py`/`probe_results.json`); the heavy sweep and the
  anticommutation test have neither, so their numbers are unverifiable from
  the committed tree (PR "campaign: layer-codes-2612-11822" files the same
  twelve files).
- Expected effect: a negative result that cites enumerated counts is
  checkable without trusting the summary's own prose, and a follow-up
  campaign can re-rank or re-screen the same table instead of re-deriving
  the enumeration.
- Done when: the kit makes the negative path explicit — e.g. `Ledger` gains
  a negative-recording helper that takes the evaluated-point rows, writes
  them beside `summary.json` via `campaign.write_points` (already staged in
  PR "kit: process-stable seeds and a point-table writer for two-pass
  campaigns"), and stores the file name in the negative entry — and
  `research/AUTORESEARCH.md`'s negative-result section requires the table
  plus the runner script for any enumerated negative; a new campaign's
  negative entries each name a committed points file and script.
- Already tracked: searched issues for "negative results point table" —
  nothing; PR #9496 supplies `write_points`/`read_points` but nothing binds
  a negative entry to one. The first version of this review flagged the
  point-table loss for pass 2 specifically (now addressed by that PR); this
  generalizes it to negative-result evidence, which the heavy sweep shows
  is the same failure mode.

## Suggestions: code-calculus

Not applicable.
