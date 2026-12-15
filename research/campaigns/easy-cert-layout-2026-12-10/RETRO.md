# Retrospective: easy-cert-layout-2026-12-10

Reviewer: fresh-session

## What happened

The run used 2.519 of 6 cpu_hours, 0.992 of 8 walltime_hours and 35 of 400
screened (`summary.json`, `budget.consumed`), and stopped `planned_complete`
after both planned experiments, but the certification phase was not a clean
completion: the user cut it mid-solve. the run manifests `out/certs/out_cert_0/run.json` and
`out/certs/out_cert_1/run.json` record `left: 1` and `left: 4` — the five large entries
(252-84-10, 112-18-10, 120-20-10, 170-72-8, 144-36-12) never solved. Both
negative results in `summary.json` state their assumptions and a
`revisit_if`, and the cut is disclosed there; that is good practice. The 14
exact records (5 proof_log, 9 solver-level) check out row by row in
`out/certs/attempts_cert_*.jsonl`, and PR #9924 is open with exactly those 14
`certs/` files plus `research/certs/attempts.jsonl`; note the 16 attempt rows
live in the PR tree only — the base checkout's `research/certs/attempts.jsonl`
has no 2026-12-10 rows yet.

The largest avoidable cost was the composed backend's own doing. The
hypothesis said the certifier closes the band "in seconds each"; that held
only for the SAT tier (the five proof_log entries, 8.1–82.1 s). The nine
solver-level entries each took 487–551 s (`outcomes` in
`attempts_cert_*.jsonl`, field `secs`) while their tropidist side solves took
0.4–18.6 s (field `sides.*.secs`): the +sat half of `tropidist+sat` ran a
proof_log upgrade attempt on every entry the tool had already closed exactly
and timed out on all nine (field `upgrade: "sat timeout"`). That is roughly
72 of the certification phase's ~96 CPU-minutes spent on upgrades that could
not succeed at tlim 120. The objective ("every distance becomes exact") was
met by `--backend tropidist` alone, so the run contract's pinned backend
(`campaign.json`, `run_contract.template`) was the more expensive choice for
this band.

The summary was rebuilt from `out/ledger.jsonl` after the runner's
`write_summary` crashed on schema validation (handoff note; the files
corroborate it): ledger lines 1–2 carry a `screen_result` field the summary
schema refuses, today's `run.py` no longer writes it, and
`summary.json` `experiments[0].note` carries the recovery's backend mapping
("journal records the composed backend; the schema's enum is the sat tier").
The crash cost no data — the journal held everything — but the runner's own
error/negative-recording flow never ran as written. Two smaller faults: the
two entries the certifier refused (107-33-7, 221-68-6) are recorded only in
`out/certs/out_cert_0/run.json` / `out/certs/out_cert_2/run.json` under `skipped_reasons`, so the
runner's attempts-file filter could not see them and the layout phase spent
314.9 s and 136.8 s laying out entries the same run refuses to certify; and
`report.md` points reviewers at `research/campaigns/easy-cert-layout-2026-12-10/out/layouts/out_lay_0/layouts/` for the three
staged layouts, which no longer exists on disk (the copies survive in this
campaign folder at `out/layouts/out_lay_0/layouts/`). I could not determine
from the files whether the recovery script introduced any drift; every field
I cross-checked (budget sums, outcome counts, slug lists) matches the ledger.

## Suggestions: qldpc-challenge

### Validate experiment records when the ledger journals them, not only at write_summary

- Evidence: `research/kit/campaign.py` — `end_experiment` (lines ~875–915)
  appends and journals the experiment without validating it, while
  `write_summary` (lines ~1780–1789) is the first place the summary schema is
  applied, at the very end of the run. `research/campaigns/easy-cert-layout-2026-12-10/out/ledger.jsonl`
  lines 1–2 carry the `screen_result` field the schema refuses, and the
  campaign's `write_summary` crashed after both experiments had finished, so
  the summary had to be rebuilt from the journal by a recovery script.
- Expected effect: a schema-breaking field fails at the end of experiment 1,
  while the runner is still running and can fix or drop it, instead of
  destroying the summary of a finished multi-hour run.
- Done when: a test that closes an experiment carrying an unknown
  (schema-refused) field raises at `end_experiment` (or at journal-append
  time), and `write_summary` can no longer be the first validator a runner
  meets.
- Already tracked: searched `gh search issues` for "end_experiment
  validate", "ledger validation", "write_summary validate" and
  "screen_result" — none. Earlier retrospectives are adjacent but not this:
  `research/campaigns/cc-v033-neighbourhood-2026-12/RETRO.md` ("Let
  `screened.backend` name an external witness tool instead of crashing at
  summary write") covers the enum-restriction half of the same write-time
  surprise, and `research/campaigns/deepverify-calibration-2026-12-09/RETRO.md`
  ("Ledger: one-shot campaigns leave inconsistent bookkeeping") is a
  different bookkeeping gap.

### Give the composed backend a way not to pay the full SAT wall on upgrade attempts it cannot win

- Evidence: `out/certs/attempts_cert_1.jsonl` rows for 176-92-7, 220-92-8 and
  224-112-7 — `backend: "tropidist"`, `upgrade: "sat timeout"`, `secs`
  487.0–507.7, while `sides.*.secs` are 0.4–0.7 s; across the nine
  "sat timeout" rows in `out/certs/attempts_cert_*.jsonl` the SAT half burned
  ~470–540 s per entry, ~72 of the certification phase's ~96 CPU-minutes, and
  none reached proof_log. `research/certs/certify_sweep.py` lines 1112–1131:
  with `tropidist+sat`, an entry the tool closed exactly always triggers the
  SAT attempt at the full per-entry wall (`wall_clock(tlim, ladder)` = 6·tlim
  plus floor, lines 108–114; line 716 applies it). At tlim 120 and start 2, a
  ladder that must walk to d−1 needs up to 2·(d−1−start) rung solves of 120 s
  each, more than that wall for d ≥ 10 — the attempt is doomed before it
  starts.
- Expected effect: a rerun of the same band at tlim 120 files the same 14
  exact records in roughly the tool's own time (tens of seconds per entry
  instead of ~500 s), freeing the declared-but-unspent budget; at a larger
  tlim the wall is spent only where proof_log is reachable.
- Done when: `certify_sweep.py` skips (or accepts a separate, shorter cap
  for) the SAT upgrade attempt when the claimed d needs more ladder time than
  the attempt's wall allows — e.g. `2*(d-1-start)*tlim > wall_clock(tlim,
  ladder)` — and the skip is visible in the attempt row rather than paid in
  wall time.
- Already tracked: searched `gh search issues` for "tropidist+sat", "sat
  timeout upgrade" and "certify_sweep skipped"; read the related closed
  issues #7403 (subprocess wall-clock kill surfaces as a crash) and #7404
  (`--tlim` advisory) — neither covers the composed backend's upgrade-attempt
  policy, and no open issue tracks it.

### Emit a machine-readable attempts row for entries the sweep refuses before opening

- Evidence: `research/certs/certify_sweep.py` line 1041 writes refusals
  (side values inconsistent with the claimed d) only into the run manifest's
  `skipped_reasons` dict; no `--attempts` row is produced, so
  `out/certs/attempts_cert_*.jsonl` has no row for 107-33-7 or 221-68-6 (the
  reasons live in `out/certs/out_cert_0/run.json` and `out/certs/out_cert_2/run.json`
  only). The campaign runner read only the attempts files
  (`research/campaigns/easy-cert-layout-2026-12-10/run.py`, lines ~90–96,
  filtering `outcome == "refuted"` at line ~115), so both refused entries
  went to the layout phase anyway: `out/layouts/attempts_lay_0.jsonl` line 3
  spent 314.9 s laying out 107-33-7, an entry the same run's certifier
  refuses to certify.
- Expected effect: downstream runners and the ledger can exclude
  side-inconsistent entries automatically instead of re-reading run.json by
  hand; the refusal — which the report correctly identifies as a
  data-correction finding — also lands in the attempt stream a human or tool
  already consumes.
- Done when: a refused slug produces a row in the `--attempts` file (an
  outcome such as "skipped" or "refused" carrying the reason), and a runner
  filtering that outcome excludes it from follow-on phases.
- Already tracked: searched `gh search issues` for "skipped_reasons" and
  "attempt row refused" — nothing; no earlier
  `research/campaigns/*/RETRO*.md` mentions it.

## Suggestions: code-calculus

Not applicable.
