Reviewer: fresh-session

Campaign reviewed: `deepverify-calibration-2026-12-09` (branch
`deepverify-calibration-2026-12-09`; the `cc-v033-*` candidates it re-checked
are local staging output of that run and are not committed).
Calculus pinned at `code-calculus-dev` 5fe5805; challenge HEAD 841b7d118619.
All file contents below were treated as data; no search was rerun. Nothing here
counts as a find — `verify/validate_candidate.py` decides that, and no candidate
was gated in this campaign.

## What happened

The campaign ran one experiment: `challenge_deep_verifier(engine="accelerated")`
at 2,100,000 trials, seed 20261209, on eight ladder-cut candidates, ~168–350 s
per code (median ~212 s), 1,987 s total = 0.552 of the 2 declared cpu_hours.
8/8 lanes refuted their claim and no lane came out heavier than the ladder's
corrected d. Verdict: GO — adopt the accelerated engine as the standard deep
screen; the successor `frontier-pilot-2026-12-10` was already fired with this
engine (2.1M trials, 8 cpu_hours). `calibration.log` shows a clean single pass:
no crashes, no retries, no repeated work.

Independent re-checks I performed:

- **corrected_d per slug, from the cc-v033 verdict files** (min over
  `deep_verify.corrected_d` where present). It matches `verdicts.json` for all
  eight slugs. Two caveats on *which document* a correction belongs to, below.
- **The two lighter-than-correction claims.**
  - 254-2-33: `cc-v033-frontier-1/254-2-33.verdict.json` really records
    `corrected_d: 32` (kept Z witness, w=32). The accelerated record's 29 ≤ 32. ✓
  - 254-2-34: two verdict files exist — frontier-0 records `corrected_d: 33`,
    frontier-2 records `corrected_d: 31` (kept Z witness, w=31). The record's 31
    is frontier-2's. 29 ≤ 31 and ≤ 33. ✓
- **Witness backing of the d claims.** Every lane record carries
  `witness_sides: ["X","Z"]`, and `read_deep_report` only populates `witnesses`
  from side blocks that carry a support; `verify/heuristic_distance.py`
  re-validates every witness on the full matrices before it is reported
  ("accelerator bug cannot put an unbacked witness into a verdict", weights
  without witnesses change no verdict). So the d=29 claims are witness-backed by
  the engine's internal validation. The consumer (`run_calibration.py`) did not
  re-validate and the supports themselves were **not persisted** — see Problems.
- **No missed known witness:** verified arithmetically from lane files vs
  verdict files: 26≤26, 28≤28, 28≤28, 29≤32, 29≤31, 30≤30, 31≤31, 31≤31.
- **Budget:** consumed 0.552 h = sum of the eight `seconds` fields ✓.
  Declared `trials_per_candidate` was 2,000,000 and the run used 2,100,000; the
  negative result's assumptions state 2.1M, so the deviation is declared where
  it matters, but `campaign.json` was never amended.
- **Negative result states its assumptions:** yes — one seed, 2.1M trials, with
  a concrete `revisit_if`.

## What went right

- The calibration question got a clean answer at ~0.55 cpu_hours of a 2-hour
  budget, and the adoption decision it gates is now backed by eight measured
  records rather than #906's benchmark numbers.
- On 320-4-32 — the one case where the ladder's own seeds disagreed (two seeds
  cut to 30, one held 32; the min, 30, is authoritative) — the accelerated
  engine's single seed reproduced the *lighter* cut, 30, which is the harder
  direction for a weaker search.
- The runner was honest about the lighter direction in advance: its docstring
  and the campaign's bar note both say "it may find something lighter (then the
  corrected d was still too high)".
- The engine probe (`gf2_fast` loadable by the chosen interpreter) prevented the
  #5094 failure mode before any check ran.

## Problems found

1. **The two w=29 witness pairs were produced and then thrown away.**
   `run_calibration.py` reads `report["witnesses"]` only to count sides;
   `save_lane` records `witness_sides`, never the supports. On 254-2-33 and
   254-2-34 the engine found both-side weight-29 logicals — two weights under
   the ladder's kept corrections (32 and 31) — which would let those staged
   candidates be re-staged at d=29. This is exactly the data AGENTS.md calls the
   most expensive we produce. Because the deep check is deterministic for a
   fixed seed (documented in `challenge_gate.py`), the supports are recoverable
   with a ~210 s rerun per lane at the same seed and trials — that recovery is a
   search action for the campaign owner, not something this review did.
2. **Slug-keyed lookup mixes distinct codes that share a (n,k,d).** For
   210-4-28 and 254-2-34 there are two *different* staged documents under one
   slug (check-matrix hashes differ: e.g. 254-2-34 X `6c44c8e314` in frontier-0
   vs `43a5e8ad54` in frontier-2). `run_calibration.py` loads `paths[0]`
   (frontier-0's document) but takes the correction as the min over *all*
   verdict files. Consequences: the 210-4-28 lane attributes corrected_d=26 to a
   document whose own verdict has no `deep_verify` section at all, and the
   254-2-34 lane attributes 31 to a document whose own ladder correction is 33.
   No conclusion flips (the accelerated result is ≤ both corrections in both
   cases), but "agrees_with_correction" is ill-defined across two documents, and
   `verdicts.json`'s `lighter_than_correction` for 254-2-34 (29 vs 31) mixes the
   correction of one code with the measurement of another. The substance of both
   lighter claims survives; the provenance in the records does not.
3. **The adoption decision rests on one seed per candidate, and the bar is
   one-sided.** The bar (accelerated ≤ corrected_d) can only fail by the engine
   missing a known witness; it cannot detect the opposite failure — an
   accelerated *hold* that a second seed would cut. The ladder itself produced
   exactly that pattern on this very code family (320-4-32: 30/30/32 across
   seeds), so holds being seed-luck is not hypothetical. What this should mean
   for `frontier-pilot-2026-12-10`, which is already running with this engine:
   - treat any accelerated hold (result ≥ claimed d) as provisional until a
     second seed confirms it — two seeds per candidate cost ~0.11–0.19 h at the
     measured 168–350 s per run, trivially affordable inside the pilot's
     8 cpu_hours;
   - a hold that survives two seeds is still a screen result, not a gate
     verdict: anything promoted toward the board goes through
     `verify/validate_candidate.py` and, for d-only gains, the peer-audit path
     regardless of which engine produced the cut;
   - persist witnesses from *every* pilot deep screen (Problem 1 applies to the
     pilot right now).
4. **Minor bookkeeping:** `summary.json` has `stopped_by: {"detail": "still
   running", "type": null}` while `status: completed` and the run stopped at
   `planned_complete` (8/8); `campaign.json` status stayed `draft`;
   `write_summary.py` tags each per-slug ledger negative with
   `family="bivariate-bicycle"` for codes that are v0.3.3 group-algebra
   neighbours (campaign family is `other`); the report string says "reproduced
   every ladder correction" although two corrections were beaten, not
   reproduced; the slug list is hard-coded in both scripts and `campaign.json`
   (three copies).

## Suggestions: qldpc-challenge

### Kit: persist the witnesses a deep screen finds; recover the two w=29 pairs first
- Evidence: `run_calibration.py` keeps only `witness_sides` in
  `save_lane`; the weight-29 both-side witnesses on 254-2-33/254-2-34 (verdicts
  kept 32/31) exist only in a discarded in-process report. The deep check is
  deterministic at seed 20261209 / 2.1M trials, so they are recoverable in
  ~210 s per lane; the successor pilot is producing the same class of data now.
- Expected effect: lighter logicals found by screens stop being lost; staged
  candidates can be re-staged at the tightened d, and witnesses stay auditable
  in the lane records.
- Done when: `coordination.save_lane` (or the kit's deep-screen helper) writes
  witness supports plus a consumer-side validation result per side; the two
  254 w=29 pairs are recovered by rerunning those two lanes at the recorded
  seed and saved with the candidates; the pilot's lanes carry supports.
- Already tracked: searched open issues (`gh issue list`, `gh search issues`)
  for "witness", "seed", "accelerated deep", "calibration" — #8511, #8885 and
  #5812 cover the campaign lineage and compute, none tracks screen-witness
  persistence. None.

### Kit: refuse ambiguous slugs — key calibration records by staged document, not (n,k,d)
- Evidence: 210-4-28 and 254-2-34 each exist as two distinct staged documents
  (different check-matrix hashes) across `cc-v033-*` dirs; `run_calibration.py`'s
  `candidate_path`/`corrected_d` globs load one and attribute another's
  correction, and 210-4-28's loaded document has no `deep_verify` section at all.
  Lane records do not name the file they measured.
- Expected effect: agreement/calibration claims become per-document; a consumer
  can re-derive `corrected_d` for exactly the document that was run; no silent
  `paths[0]`/min-over-dirs mixing.
- Done when: lane records include the staged document's path and content hash;
  the kit's slug lookup refuses a slug that maps to documents with different
  check matrices instead of taking the first glob hit.
- Already tracked: searched open issues for "candidate", "registry", "slug" —
  none tracks this. None.

### Ledger: one-shot campaigns leave inconsistent bookkeeping (stopped_by, status, family tag)
- Evidence: `summary.json` `stopped_by: {"detail": "still running"}` with
  `status: completed`; `campaign.json` status left `draft`;
  `write_summary.py` records per-slug negatives with `family="bivariate-bicycle"`
  for group-algebra codes; declared trials 2M vs run 2.1M unamended in
  `campaign.json`; slug list duplicated across two scripts and campaign.json.
- Expected effect: summary files that a later reader (or the prose sweep) can
  trust without cross-reading the log; family tags that match the campaign's
  declared family.
- Done when: the ledger's `end_experiment`/`summary` sets `stopped_by` from the
  real stop condition (and null detail when planned_complete), `write_summary`
  derives the family and slug list from `campaign.json` instead of hard-coding
  them.
- Already tracked: searched open issues for "summary", "ledger", "campaign
  bookkeeping" — #9016/#9015 touch kit hygiene generally, nothing specific. None.

## Suggestions: code-calculus

### challenge_deep_verifier: a multi-seed mode with per-seed records (holds need a second seed)
- Evidence: adoption of `engine="accelerated"` rests on one seed per candidate
  (seed 20261209), while the gate ladder's own data shows seeds disagree on this
  family (320-4-32 verdicts: corrected 30, 30, 32 across seeds). The verifier is
  deterministic per seed, so a `seeds=[...]` parameter returning per-seed
  d/verdict/witness records is a trivial loop the consumer currently writes by
  hand (each call re-spawns the driver).
- Expected effect: later campaigns get the ladder's two-seed hold protocol for
  ~2× the (already 6× cheaper) screen cost; a hold accepted as validated must
  have survived two seeds.
- Done when: `challenge_deep_verifier` accepts multiple seeds (or a
  `hold_seeds` option) and returns per-seed records; the frontier pilot's
  adoption notes state how many seeds back each hold.
- Already tracked: searched open issues (`gh issue list -R
  unitaryfoundation/code-calculus-dev`) — all are Lean/metatheory items
  (#694, #695, #911…); none tracks the deep verifier's seed protocol. None.

### deep() should validate-and-attach report witnesses to the passed ledger so consumers cannot drop them
- Evidence: the docstring says the ladder's consumer transport "validates each
  one before a ledger changes", but a direct `deep(state, ledger, claimed)` call
  returns witnesses as labels and it is entirely the caller's job to re-validate
  and store them — `run_calibration.py` didn't, and the w=29 witnesses were
  lost. The ledger object is already in hand at the call site.
- Expected effect: any consumer of the deep check gets witnesses persisted
  (validated) unless it explicitly opts out; the calibration-class mistake
  becomes impossible by default.
- Done when: `challenge_deep_verifier(...)(state, ledger, d)` validates each
  reported side's support through the ledger transport and attaches it (or
  raises/records a validation failure), with the lane-format side data carrying
  the support; documented in the docstring.
- Already tracked: searched code-calculus open issues for verifier/witness
  consumer contract — none tracks this. None.

### Accelerated driver mislabels its method as "ris" in the report it writes
- Evidence: `_ACCEL_DRIVER` (challenge_gate.py ~L205) emits
  `{"methods": {"ris": {...}}}` for the accelerated engine, so
  `read_deep_report` reports `trials` from a method named `ris` and downstream
  records (`lane-*.json`, anything reading `methods`) attribute the accelerated
  pass's provenance to the pure-Python RIS screen.
- Expected effect: reports and records correctly name the engine that produced
  each d; avoids confusion in future audits of accelerated-vs-ladder agreement.
- Done when: the accelerated driver emits its own method name (e.g.
  `accelerated`) and `read_deep_report` tolerates it while keeping
  `heuristic_certify` reports working (their tests still pass).
- Already tracked: searched code-calculus open issues — none tracks this. None.
