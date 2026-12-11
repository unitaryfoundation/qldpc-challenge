# Retrospective: punctured-bb-2026-12

Reviewer: fresh-session

## What happened

Budget and stopping. `campaign.json` declared 8 walltime hours and 4,000 screened
candidates per lane; the run stopped when the session wound down, not by any
recorded condition — both lane logs end "no stopping condition fired"
(`/tmp/opencode/laneB.log` line 33, `/tmp/opencode/laneA.log` line 22), and
`summary.json` still says `status: "paused"`, `stopped_by: {"detail": "still
running", "type": null}` a full hour after the last run ended (manifest.json
`written_at` 18:00, summary written 19:13, `review.json` `end_status:
"completed"`). No errors and no aborted experiments are recorded
(`summary.json` `errors: []`, `aborted_experiments: 0`), and that much is
consistent with the journals. The budget numbers do not agree with each other:
`summary.json` reports 6,000 candidates screened and 1.15 walltime hours;
`manifest.json` (which is lane A's own manifest, the last of three runs to
write the same file) reports 4,000 and 1.819 h; the three journals add up to
10,040 screened (40 + 6,000 + 4,000) and roughly 2.9 h. The declared 8
CPU-hours were never measured at all (`summary.json` `remaining.cpu_hours` is
still 8). The revision story is the same: `summary.json`'s
`snapshot.head 841b7d11` (branch `kit-smellcheck-followups`) is the
summarizer's checkout, while the runs actually record `git_head 6747bd53a`
(lane B, both runs) and `377a8f6d8` (lane A) in their `run.json` files, with
`research/kit/punctured_bb.py` and the whole campaign folder untracked on
every one of them.

Execution. The session opened 14:19 and spent ~30 min on five 40-draw,
300-trial smoke runs of `run.py` (journals `research/candidates/20261209-1433*
` and `-144*`, absent from the summary) before the first staged survivor at
14:48. The real lane B run (15:00-16:10) screened 6,000 draws at 2,000 trials
(1,200 per weight band) in ~43 min and spent the rest gating 9 of its 2,022
screen survivors; lane A (16:10-18:00) screened 4,000 draws (2,000 per weight)
in ~1.7 h and gated 8 of 237. Screen quality is poor in the direction that
costs gate budget: `summary.json` `screen_quality` gives Spearman -0.39 over
19 pairs — among the gated candidates, the higher the fast screen read, the
more likely the gate refuted. That is mostly a property of this family: with
`min_d = w` (the structural cap, run.py:8-9) any reading above w carries no
ordering signal, so [[440,220,18]] read 20 and was refuted at weights 14, 11
and 16, [[432,216,18]] read 18 and was refuted at 16, and lane A's eight
gates were all refuted. The gate ranking (by axes gained) also sent
essentially all gate spend to w = 18: of 17 lane-B/lane-A gates only the two
w = 10 [[252,84,10]] were not w = 18, so the w = 12, w = 14 and w = 16 bands —
including the weight-14 band the paper skipped, which is the campaign's stated
novelty claim and its "even lane-B finds are likely" expectation
(`campaign.json` direction.expected_value) — were never tested at gate depth
(336 w = 14 and 672 w = 16 screen survivors went ungated).

Results. Eight gate-passed board-advancing candidates were staged
(`summary.json` `survivors`, `frontier_advances: 8`): 340-136-15, 340-136-16,
234-78-16 (filed at 15), 252-84-10 twice, 252-84-17 twice and 252-84-16; five
were filed by the human as PRs #9559-#9563, and #9561/#9563 needed follow-up
commits to fix stale tighten history in their notes. Lane A is a clean
negative at this compute: 4,000 draws, 8 gates, zero survivors above rate 3/7
— the family's known d = w collapse above that rate held in every gated draw.
Each negative result in `summary.json` carries the construction parameters,
the refuting witness and its seed, so the assumptions are stated; the one
misleading row is not a negative at all but the committed summary's record of
the lane-B sweep itself (suggestion 1 below).

What I could not determine from the files: the actual `--max-gate` and
`--trials` values per invocation (run.json's argv is truncated mid-list —
`research/candidates/20261209-161054-nipogi-2103457/run.json` ends at
`"--trials"` with no value, while lane A's ledger rows record 2,000-trial
screens and lane B's smoke-run rows 300), and how the merged `summary.json`
was produced — replaying the three journals through the kit's
`Ledger.merge`/`from_journal` (research/kit/campaign.py) does not reproduce
its 33 experiment rows, so the merge step that dropped five rows is not in the
tree. The lane logs are print-only, so per-candidate screen timings are not
recoverable; the journals' per-experiment walltimes are the only timing
evidence.

Code calculus: not used. `run.py` imports only kit modules
(`research/campaigns/punctured-bb-2026-12/run.py:27-39`: campaign, coordination,
css, punctured_bb, rebuild, search, submit) and applies no calculus moves; no
lane log or journal row names a calculus constructor or refusal. Not
applicable.

## Suggestions: qldpc-challenge

### Ledger merge keeps the shallower of two same-seed runs, so the committed summary misstates the sweep

- Evidence: `summary.json` `experiments[0-4]` record the lane-B sweep at
  `screened.trials: 300` with `w=12` as `verdict: "not_run"`, `d: 0` — but
  `research/candidates/20261209-150039-nipogi-1977746/ledger.jsonl` lines 1-5
  show the real sweep (same notes, same `family`, same `seed: 0`) at
  `trials: 2000`, `candidates_screened: 1200` per weight, with `w=12` producing
  82 survivors (`/tmp/opencode/laneB.log` line 5). Both lane-B runs ran seed 0,
  and `research/kit/campaign.py:1034` keys merged experiments by
  `(exp.get("family"), exp.get("seed"))`, calling them "the same deterministic
  work" — a key that cannot tell an 8-draw 300-trial smoke sweep from a
  1,200-draw 2,000-trial sweep. Same-family provenance is damaged too:
  `summary.json`'s `snapshot.head` names the summarizer's checkout, not either
  run's `run.json` `git_head`, and `manifest.json` holds only lane A's run
  because all three runs wrote the same campaign-dir path. (I verified by
  replay: kit `from_journal`/`merge` over the three journals does not
  reproduce `summary.json`'s 33 rows either, so whatever produced it dropped
  rows on a key even less precise than (family, seed).)
- Expected effect: a later session reading the committed summary knows lane B's
  w = 12/14/16 bands were screened at 2,000 trials with hundreds of
  survivors (and does not re-draw them believing w = 12 unscreened), and
  provenance fields name the revisions that actually ran.
- Done when: re-merging these three journals yields the lane-B sweep rows at
  `trials: 2000` with `spent.candidates_screened: 1200` each, no `w=12`
  `not_run` row, and a per-run manifest/snapshot; a kit regression test covers
  two same-seed runs differing in trials/draws.
- Already tracked: searched `gh search issues` for Ledger.merge, manifest
  overwrite and summary-experiment variants (nothing on point); the earlier
  retrospectives (`research/campaigns/calculus-smellcheck-2026-12-09/RETRO.md`,
  `research/campaigns/layer-codes-2612-11822/RETRO.md`,
  `research/campaigns/cc-v033-neighbourhood-2026-12/RETRO.md`) flag budget
  accounting and post-hoc summary edits, but not the seed-keyed drop of a
  deeper run.

### submit-batch ships a note whose tighten history is stale when the filing search tightens below the staged corrected distance

- Evidence: PR #9561 and #9563 each carry a second commit "Correct the
  evidence trail to the filed distance (d=15 after the second tighten)" /
  "(d=16 …)" (`gh pr view 9561/9563 --json commits`): the first commit's note
  ended its tighten history at the staged restage (234-78-16, corrected once
  from 18), while the submit-depth filing search then found a weight-15
  logical and the code was filed at 15 — so the opened PR described an
  evidence trail the filed document did not have. Issue #8475 (closed) fixed
  only the note's headline `[[n,k,d]]` vs gate-measured-d reconciliation, not
  this history prose.
- Expected effect: code PRs open with an evidence trail that matches the filed
  document's own distance and witnesses; no follow-up correction commits, and
  reviewers do not have to diff note against code to find which tighten story
  is the real one.
- Done when: `./qldpc submit-batch` derives the note's tighten history from
  the verdict/witness embedded in the filed code document (not the staged
  candidate's verdict JSON) and refuses or rewrites the note when the filed
  distance differs from the staged verdict's `corrected_d`; replaying the
  #9561 case produces a correct note on the first commit.
- Already tracked: #8475 (closed, headline reconciliation only); searched
  issues for "tighten note evidence trail" variants — nothing else.

### Commit `research/kit/punctured_bb.py` (and the campaign folder) so the staged repro manifests resolve in-tree

- Evidence: `git status` shows `?? research/kit/punctured_bb.py` and
  `?? research/campaigns/punctured-bb-2026-12/`; every staged recipe cites the
  untracked module (e.g. `research/candidates/20261209-150039-nipogi-1977746/340-136-15.recipe.json`
  has `"constructor": "punctured_bb.build_punctured_bb"`), and all eight
  staged survivors plus their PR repro manifests depend on it. Past campaigns
  are committed (`git ls-files research/campaigns` lists 201 files including
  `cc-v033-neighbourhood-2026-12/run.py` and its kit), so this campaign's
  folder and constructor being untracked is the anomaly: a clean checkout
  cannot rebuild any of the eight codes, and a PR built from one would cite a
  constructor that does not resolve.
- Expected effect: the campaign's repro chain (recipe → constructor → matrices)
  resolves from the repository alone, per the evidence-trail rule that every
  named path must resolve in the PR's own tree.
- Done when: on a fresh clone,
  `uv run --extra research python -c` rebuilding `punctured_bb.build_punctured_bb`
  from the committed recipe reproduces `codes/340-136-15.json`'s H matrices
  byte-for-byte, and `research/campaigns/punctured-bb-2026-12/` (campaign.json,
  run.py, summary.json, RETRO.md) is tracked.
- Already tracked: searched issues for "punctured" and untracked-constructor
  variants — nothing.

## Suggestions: code-calculus

Not applicable.
