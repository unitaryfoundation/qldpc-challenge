# Campaigns

A campaign is a bounded, reproducible search task: what to look for, where to
look, how much may be spent, and when to stop. It is the input to the loop in
[`../AUTORESEARCH.md`](../AUTORESEARCH.md), not a replacement for it, and it is
not a submission mechanism.

```
campaign  →  many experiments  →  many candidates  →  few validated survivors
          →  human review      →  optional PR
```

| Object | What it is | Where it lives |
|---|---|---|
| Campaign | the task: objective, constraints, methods, budget, stopping | `research/campaigns/<id>/campaign.json`, validated by `schema/campaign.schema.json` |
| Experiment | one run: a family, a budget slice, a seed | a row in the ledger |
| Candidate | one packaged code and the gate's verdict on it | staged in `research/candidates/` (gitignored) |
| Artifact | the submission JSON, its verdict, and any `certs/` entry | `codes/` and `certs/`, only after a human submits it |

## Running one

```python
import sys; sys.path[:0] = ["research/kit", "verify"]
from campaign import Ledger, load_campaign, write_summary
from validate_candidate import validate_candidate

camp = load_campaign("research/campaigns/<id>/campaign.json")
led = Ledger(camp)
led.start_experiment("lifted-product", seed=7)
led.spend(cpu_hours=1.5, candidates_screened=250)
led.record_candidate(doc, validate_candidate(doc))   # refused unless passed
led.end_experiment()
if led.stop_reason():
    write_summary(led.summary(), "research/campaigns/<id>/summary.json")
```

`research/campaigns/smoke-bb-72/run.py` is the same thing end to end, small
enough to run in a test.

## Starting one

`campaign.json` is the one artifact here the kit could read but not write
(issue #2780). `scaffold_campaign` fills the required fields with the
defaults worth having, and `write_campaign` validates and writes it:

```python
from campaign import scaffold_campaign, write_campaign

spec = scaffold_campaign("gb-z341-probe", "GB over Z_341, one night",
                         card={...},                      # the direction card, below
                         budget={"cpu_hours": 8},
                         families=["generalized-bicycle"],
                         constraints={"n": [600, 700]})
write_campaign(spec, "research/campaigns/<id>/campaign.json")   # <id> = "gb-z341-probe"
```

The defaults: `kd2_over_n` maximized, `budget_exhausted` as the one stopping
rule, status `draft`. The budget has no default, because a campaign with
none is unbounded. Anything else (`constraints`, `methods`, `run_contract`,
`required_outputs`, `notes`, an `objective` `target`) passes through as a
keyword and is validated with the rest. `write_campaign` refuses to replace
an existing file unless told `overwrite=True`, and holds the directory name
to the campaign id the way `load_campaign` does.

A campaign does not need a file to drive a ledger. `Campaign(spec)` with no
path works, so a run that does not yet want a directory still records what
it screened:

```python
led = Ledger(Campaign(spec))
led.start_experiment("generalized-bicycle", seed=1, params={"m": 341})
led.record_screen(trials=1000, d=20, backend="numpy")
led.record_verdict("not_run")
led.end_experiment()
write_summary(led.summary(), "research/campaigns/<id>/summary.json")
```

The definition is wrapped, `{"campaign": {...}}`; `validate_campaign` says
so when handed the bare fields. Both the ledger and the writer need the
`research` extra for `jsonschema`: `uv run --extra research python ...`.

## The direction card

The definition says what to look for and how much to spend. It did not say
why, so a later session reading `summary.json` could not tell a direction
abandoned for a reason from one nobody came back to (issue #4028). The
`direction` block is that record, written in the definition and copied into
the summary by `write_summary`. `scaffold_campaign` refuses a new campaign
without one (`card=`); the five campaigns defined before it carry
`direction: null`, which is the honest value for a record that never stated
its stakes, and nothing invents values for them. (`objective.direction` is a
different field: maximize or minimize.)

| field | what it holds |
|---|---|
| `hypothesis` | one sentence: the construction claim being tested |
| `cell` | where it is aimed, as `locality~weight` in the board's vocabulary (`unrestricted~weight-6`); the verifier still decides where a finished code lands |
| `family` | the family tag searched, from the same list as `methods.families` |
| `bar` | the entry to beat, by `slug`, and the `axes` it must beat it on (`n`, `k`, `d`, `w`, `kd2_over_n`, `geometric_efficiency`), with an optional `note` |
| `budget` | screening trials and wall clock in the units the campaign spends: the budget fields plus `trials_per_candidate` |
| `feasibility` | why this is cheap to test here: which cap, which cell, which toolkit |
| `novelty` | `claim`, what is said to be new, and `against`, the published family or entries it is measured against; "none known" is an answer |
| `expected_value` | what a positive result is worth, as a statement: "a weight-6 2D-local code at k >= 8 would be the first in this cell". Never a number: a number would be a score, and TRACKS.md's own reasoning about kd^2/n is that one number must not stand in for a frontier |
| `abandon_criterion` | when the ladder is dropped, in the terms `research/kit/escalation.py` enforces: `flat_fresh_rungs` (at least 2, its `MIN_FLAT_RUNGS`) agreeing at a bound below the bar, and a `trials_cap` per candidate, with an optional `note` |
| `what_a_negative_would_teach` | the falsifiable content of a failure: what the next session may stop trying |
| `non_monotonic` | optional, present only when the route is entered knowing its first candidates are worse than the bar: `why_worth_starting` (the signal, in a sentence), `regresses_on` (the axes they are expected to lose on), `precondition` (what must hold for the route to pay off, and the transform searched for to establish it), and optionally `base` (the board slug or staged intermediate it starts from). The stop stays `abandon_criterion`; section 3e of `research/AUTORESEARCH.md` says when to enter such a route and how to stage its intermediates (issue #4237) |

`research/campaigns/bb-w6-n-le-100-trinomials/` is the first campaign filed
with the card; its `summary.json` shows the block beside the ledger. Section
1 of `research/AUTORESEARCH.md` asks for the card as part of picking a
direction.

## The run contract

Depth, trials, and seeds passed as free-form argv leave no record of what a
lane ran at. Two distances read at different budgets are not comparable, which
is why `leader_audit.py pair` re-runs both sides at matched depth; that repairs
the problem after the fact, and `run_contract` records the same fact up front.

```json
"run_contract": {
  "template": "python research/cyclic_gb.py --m {m} --trials {trials} --seed {seed}",
  "parameters": { "m": 337, "trials": 2000000, "seed": [51, 52] }
}
```

Every placeholder in the template needs a value in `parameters`, and every
value needs a placeholder, so the declared depth cannot drift from the
invocation. `research/campaigns/w8-2dlocal-n700-1000/campaign.json` carries a
worked one.

`Ledger.start_experiment` stamps the resolved parameters and a
`contract_hash` onto the experiment row, and `summary()` carries the contract
and its hash. Two summaries with the same `contract_hash` screened at the same
depth: matched depth becomes a field comparison rather than a reconstruction
from two shell histories.

The sweeps read it:

```
python research/cyclic_gb.py --campaign research/campaigns/<id>/campaign.json
```

Flags still work, because a campaign file nobody may depart from is a campaign
file nobody passes. An explicit flag wins and is reported as a deviation, on
the experiment row and on stdout, instead of being absorbed:

```
campaign w8-2dlocal-n700-1000, contract 4660072e3076bb42: lx=20 trials=300000 ...
  deviation: trials contract=100000 used=300000
```

The contract constrains nothing a campaign may claim. A candidate is a find
when `verify/validate_candidate.py` says so and at no other point.

## Two things a campaign cannot do

**Its constraints are a screening filter, never a claim.** A campaign may
restrict a search to `local-2d-bilayer` at check weight 8. Which track cell a
finished code actually lands in is computed by the verifier from `(H_X, H_Z)`
and the layout. `Campaign.in_scope` answers "is this worth another rung", and
its answer never reaches a submission document. It narrows the ladder and does
not forbid staging: a strong candidate that falls outside the declared window
should still be packaged, validated and reported, and an out-of-scope screen is
not a negative result, because nothing was measured.

**It cannot weaken the gate.** `Ledger.record_candidate` refuses any verdict
without `passed: true`, and `Ledger.best_score` reads the objective off the
recorded survivors, so neither a find nor a `target_reached` stop can rest on
a candidate `verify/validate_candidate.py` did not accept. A campaign never
opens a PR: unattended runs stage for review, and publication follows
`../../AGENTS.md` unchanged.

## The hard caps behind the cell vocabulary

The track cells a card aims at are not the only size limits. Two caps come
from the submission schema itself (`schema/code.schema.json`) and hold for
every code regardless of cell: blocklength `n <= 1000` and check weight
`<= 32`. The cell vocabulary's `weight-any` is a board class — the ranking
cell that uncapped-class codes compete in — not an absence of that cap, and
`weight-4`/`weight-6`/`weight-8` likewise name classes, with the cap on top.
`constraints.max_check_weight` is schema-checked against 32, but a weight
declared only in the card's prose is not, so `write_campaign` warns when the
card's prose (hypothesis, feasibility, expected value, negative-value field,
novelty claim, notes) declares a weight or blocklength above the caps. The
warning reads the caps from `schema/code.schema.json` at call time, so the
two schemas cannot drift. Declare the sizes a card promises inside
`constraints` when they are meant as filters; prose declarations are for the
reader, and the warning is the reminder that the packaging gate will refuse
what the prose allowed.

## Ending one

A campaign owes its ledger and its negative results whether or not it found
anything: write them, and report them to the person who ran it. Zero submissions
is a complete, reportable outcome. Writing is not committing: these are local
files, and `../../AGENTS.md` ("A campaign commits nothing by default") says what
may go further. `summary.json` is the machine-readable half;
`TEMPLATE_report.md` is the human half. A committed `summary.json` is what
`./qldpc recent` lists under campaign summaries (status, experiments,
survivors, frontier advances, negative results, families), and
`./qldpc recent --json` hands the same fields to the next session as data,
so a closed family is learned from the summary rather than from the report.

A negative is reusable only with its preconditions (issue #4233).
`record_negative(what, detail)` takes two more keywords: `assumptions`, a
list of what the negative depends on (the family and check weight, the `n`
range, the backend and trial depth, how the gate behaved), and `revisit_if`,
the one concrete change that would make the route worth retrying, in prose,
in the direction card's register. A negative recorded inside an experiment
also carries that experiment's `family` and `params`.
`schema/campaign_summary.schema.json` types the item; all four fields are
optional, so a bare `{what, detail}` still validates, it just cannot say
whether its reason still applies.

```python
led.record_negative(
    "weight-6 trinomials at n <= 100 do not reach the bar",
    "120 pairs, 400 numpy trials each: best kd^2/n 6.1 against 8.9",
    assumptions=["weight-6 BB, trinomial a and b", "n in [40, 100]",
                 "400 numpy RIS trials per candidate"],
    revisit_if="a screen that reaches 1e5 trials per candidate, or weight-8 pairs")
```

`./qldpc negatives` reads them back across every committed summary.
`--family` finds the negatives about a family (a bare one stands for every
family its campaign ran), `--param k=v` matches a negative's own `params` as
a subset, `--match` searches the text, and `--json` hands the rows over as
data. Run it beside `./qldpc screened` before picking a direction:
`screened` says a member was tried, `negatives` says why a route was closed
and what would reopen it.

`abandoned` keeps everything a run produced. Stopping early throws nothing
away.

An experiment that screened nothing has to say which kind of nothing it was.
Two broken sweeps in this repo read as clean negatives at summary level: one
whose sampler raised on a malformed parameter and filed the exception text
under `negative_results`, and one whose worker died on a deleted helper and
recorded nothing. Both closed with zero screened, and at the summary neither
was distinguishable from a search that ran and found nothing. So
`end_experiment` refuses a zero that gives no reason. A crash is filed with
`record_error(what, detail)`, which marks the experiment `aborted`, lands it
under `errors` in the journal, the manifest, and the summary, and keeps it
out of `negative_results`. A sampler that legitimately yields nothing at
these parameters closes with `end_experiment(empty_ok=True)`. Any budget
spend, a `record_screen` reading, a `record_verdict`, or a survivor counts as
evidence that something ran and closes normally.

```python
led.start_experiment("bivariate-bicycle", seed=3)
try:
    cands = sample(l=3, m=3)
except Exception as e:                    # the generator failed
    led.record_error("sweep failed", f"{type(e).__name__}: {e}")
    led.end_experiment()
else:
    if not cands:                         # nothing exists here
        led.end_experiment(empty_ok=True)
```

An aborted experiment neither resets nor advances the `no_progress` streak,
so a campaign cannot stop for lack of progress on the strength of a crash.
A campaign that plans a fixed run, for example six lanes of a few experiments
each, declares `{"type": "planned_complete", "experiments": N}` among its
`stopping` conditions; once N experiments have run to the end (aborted ones do
not count) the summary says `completed`, stopped by `planned_complete`, with
the unspent budget in its detail, instead of `paused` (issue #8510).
`summary.json` reports `aborted_experiments` beside `experiments`, and the
`errors` list carries the index of the experiment each one belongs to.

The ledger is held in memory, so a kill loses it. Pass `journal=` and every
experiment is appended to a JSONL file as it closes, which narrows the loss to
the experiment in flight:

```python
from coordination import staging_dir
led = Ledger(camp, journal=f"{staging_dir()}/ledger.jsonl")
...
back = Ledger.from_journal(camp, path)      # everything that had closed
```

One journal per executor. `Ledger.merge` folds two of them into one, keyed by
`(family, seed)`, so the same family at the same seed is counted once and its
budget is not charged twice, and survivors are unioned on the verifier's
fingerprint. That is what turns two executors handed the same campaign file
into one campaign rather than two results a human compares by hand.

### The point table

A two-pass campaign ranks its second pass over the first pass's points, so the
full table has to outlive the first pass's process; writing only the top
records forces pass two to copy the enumeration loop. `campaign.write_points`
writes the evaluated points as JSONL beside the journal (gitignored working
output, never citable), with a header row that names the sweep's identifying
parameters, and `campaign.read_points` reads it back:

```python
from campaign import write_points, read_points

write_points(f"{staging_dir()}/points.jsonl", rows,
             params={"family": "layer-code", "trials": 8000, "seed": 1})
params, rows = read_points(f"{staging_dir()}/points.jsonl")
```

Rows may carry numpy scalars and arrays; they are coerced rather than dropped.
Pair it with `coordination.stable_seed` (see AUTORESEARCH.md, "The seeds") so
the rerun that produces the table is the same deterministic work the summary
records.

`write_summary(led.summary(), ".../summary.json")` still overwrites in place
whenever it is called, and the status it records is `paused` until a stopping
condition fires.

## Reviewing one

The [`campaign-review`](../../.agents/skills/campaign-review/SKILL.md) skill
closes a campaign with `RETRO.md`: what happened, and suggested improvements to
this repository and to the code calculus. It is a folder with a `SKILL.md` and a
standard-library script, so any agent harness, or a person, can follow it. The
script tracks the campaigns it `start`ed, in each one's `review.json`; `check`
fails while one that ended has no valid review. Both files stay local. If a human
asks for `review.json` to be committed, its `RETRO.md` goes in the same change.

## The run manifest

`summary.json` says what a campaign found. It does not say what produced it:
which code snapshot ran, at what depth, with which seeds. Those lived in a
shell history, so a note quoting "5.3M trials" pointed at nothing a reviewer
could open. `manifest.json` is the other half.

```python
led = Ledger(camp,
             manifest="research/campaigns/<id>/manifest.json",
             params={"trials": 2_000_000, "ladder": [[2000, 12], [20000, 11]],
                     "seeds": [51, 52], "workers": 8})
```

It is rewritten at every experiment boundary, so a kill leaves a manifest for
everything that closed. It records:

| field | why it is there |
|---|---|
| `snapshot` | git HEAD, plus a hash of the working-tree diff and whether there was one. HEAD alone does not identify a run: campaigns are normally run from a tree with edits in it, and two such runs give different numbers from one sha |
| `params` | the depth, ladder, seeds and workers actually invoked, recorded as given rather than re-derived from the campaign file |
| `seeds`, `experiments`, `consumed` | what was run and what it cost |
| `negative_results` | the dead ends: collapsed ladders and closed routes. A stage-only run drafts no note (`../AUTORESEARCH.md`, "Output & housekeeping"), so if these are not here they are lost with the staging directory |
| `survivor_verdicts` | `(n, k, d)` and a fingerprint of each survivor's gate verdict, enough to tell whether a saved verdict is the one the run recorded. A rerun of the gate draws a new seed and does not reproduce it. Null for a survivor recorded before the ledger stored it |
| `logs` | excerpts promoted out of gitignored `*.log` files |

`snapshot` and `params` are also written into `summary.json`, so a summary
separated from its manifest still identifies its own run.

### Logs

`*.log` is gitignored, which is right for a multi-gigabyte trial log and wrong
for the six lines a written claim rests on. Promote those:

```python
led.attach_log(f"{staging_dir()}/lane3.log",
               why="the 5.3M trial count in the note")
```

The excerpt is the tail, capped, with the full file's sha256 and a
`truncated` flag beside it. Say in `why` which claim it supports: an excerpt
nobody can connect to an assertion is weight without evidence.
`verify/check_prose.py` rejects a `*.log` citation and points here.

### When a manifest is required

Every campaign writes one; none is committed by default. A note or fieldnote
states the numbers, depth and seeds it rests on in its own text. Commit a
manifest, and cite it, only when a human asks for that.

## Code-discovery campaigns: the discovery block

A campaign that derives its candidates from existing entries (code-calculus
children, punctures, relabelings) owes one more thing than a family sweep
does: the parents it started from, pinned, and the funnel from the
constructor to the board as data, so whether the constructor was worth
running is read off the summary and not the prose (issue #7445).
`summary.json` carries it as an optional top-level `discovery` object, typed
under `$defs/discovery` in `schema/campaign_summary.schema.json`; a
family sweep has no parents and leaves it out.

```python
from campaign import discovery_block

block = discovery_block(
    ["256-68-12-b", "276-98-14-b"],            # parent slugs
    board_commit="e43a53888c07...",            # the commit whose codes/ they were read from
    selection="CSS entries added to codes/ between 2026-11-24 and the board commit",
    tools=[{"name": "code-calculus-dev", "repo": "github.com/MathysRennela/code-calculus-dev",
            "commit": "830767f96aa3", "role": "planner.plan: the single-step children"}],
    counts={"children_planned": 23465, "prefiltered_dominated": 6865, "screened": 290,
            "gate_passed": 13, "board_advancing": 13, "new_slugs": ["255-73-7", "256-69-8"]},
    corrections=[{"candidate": "[[255,71,12]] E-PUNCTURE qubit 7 of 256-68-12-b", "parent": "256-68-12-b",
                  "stage": "screen", "d_claimed": 12, "d_verified": 7, "trials": 440000}],
    collisions=[{"candidate": "[[127,39,6]] ...", "with": "[[127,41,4]] w=8 128-36-6.json", "kind": "within-batch"}],
    refusals=[{"candidate": "[[32,4,4]] models of rung 4x4x2 G=14 t=3", "stage": "packaging",
               "reason": "direct sum", "count": 15}],
)
led.record_discovery(block)
```

| field | what it pins |
|---|---|
| `board_commit`, `parents` | the parents are `codes/<slug>.json` at that commit, not the board of the day the summary is read; `discovery_block` hashes each parent's bytes at the commit into `parents.sha256`, and `check_parent_snapshot(block)` reads them back and names any parent that moved. `parents.selection` is the filter a later session reruns to get the same set |
| `tools` | code outside this repository, by commit: the planner, a constructor library, a certifier |
| `counts` | the funnel, counted in candidates: planned, dropped before screening because the board dominates them at the constructor's own bound, screened, gate-passed, board-advancing, and the distinct new points as slugs |
| `corrections` | where the search landed below the constructor's bound: `d_claimed` against `d_verified`, with the stage and depth. The distribution of the drop is the measure of how far the constructor's bounds can be trusted on the family |
| `collisions` | candidates that were something already present: a board entry by bytes or by Weisfeiler-Leman equivalence, a sibling of the batch at a better point, a sibling at the same point |
| `refusals` | what a stage refused outright rather than screened out: a direct sum at packaging, a document the prescreen refused, a gate refusal |

`board_commit` must be the board the run read. The `Ledger` records that
board as `snapshot.board.codes_tree`, the git tree of `codes/` on disk, and
`record_discovery` refuses a block whose commit has a different `codes/` tree.
A campaign judged against a stale or edited board cannot claim the current one
(issue #10055). The campaign-review skill's `audit` applies the same check to
every board snapshot named in the summary and in the notes that cite the
campaign.

The block is validated when it is built and again with the summary.
`research/test_campaign.py` validates every committed `summary.json` against
the schema and, for each one that carries a discovery block, checks that the
parents reproduce from the recorded commit (skipped where the commit is not
in the checkout's history, as in a shallow clone). The first conforming
report is `autoresearch-2026-11-27-cc-children-and-local-sat/`.

## The screening registry

`research/candidates/` is gitignored, so a family screened and discarded
leaves nothing behind in the repository. The registry is what the committed
summaries add up to (issue #2726). It holds only the summaries a human chose to
commit, so an absence there does not show a family was never tried; check the
fieldnotes too.

Three fields on each experiment row carry the outcome rather than the tally,
and `research/kit/campaign.py` writes them:

```python
led.start_experiment("generalized-bicycle", seed=7,
                     mode="novel_generation",
                     params={"ring": "Z_341", "a_support": "6+4x2"})
led.record_screen(trials=300_000, d=78, backend="fast")
led.record_verdict("not_run")      # screened and dropped before the gate
led.end_experiment()
```

| Field | What it carries |
|---|---|
| `params` | the construction parameters that identify this family member, beside the resolved run parameters. A family name alone cannot say whether this member was tried |
| `screened` | the lightest weight the screen found, the trial count it was read at, and which backend read it (a search outside this repository is `backend="external"` with `tool=` naming it). The depth is part of the reading: NumPy iterations and fast-RIS samples are not comparable budgets. A sampled reading must carry its trial count; a structural or solver reading has none, and records what it searched instead, rather than borrowing a number from somewhere else |
| `verdict` | `passed`, `refuted`, `held`, `duplicate`, `dominated`, or `not_run`. `not_run` is the ordinary case and the useful one: it says the member was screened and dropped before the gate |
| `mode` | how the candidate was arrived at. The kit's samplers are rejection sampling with no memory between candidates, which is `novel_generation`; a survivor count cannot distinguish a budget spread across a family from one spent mutating a single lineage |

`summary()` also computes `screen_quality`: per family, the Spearman rank
correlation between the screened distance and the gate outcome, with the pair
count beside it. Rank correlation and not error, because `distance_rand` at
low trials is a ranking instrument rather than a measuring one, so an error
bar against a depth-mismatched number would be fiction. A family whose screen
orders candidates the way the gate does can be trusted to spend a ladder
budget on the right rung; one whose screen does not is good for discarding
and not for choosing. The correlation is `null`, not `0.0`, when the rows
carry no spread: nothing was tested is a different statement from the screen
is uninformative.

Summaries are validated against
[`../../schema/campaign_summary.schema.json`](../../schema/campaign_summary.schema.json)
on the way out, so a reporting bug surfaces where the summary is written.

### Reading it

```
qldpc screened --family generalized-bicycle --param ring=Z_341
qldpc screened --param n_side=5 --param t=3 --json
qldpc negatives --family generalized-bicycle
qldpc negatives --match weight-8 --json
```

Parameters match as a subset, so a query on the ring alone finds every member
screened over it. The answer is the committed record of what was tried, at
what depth, and how it went. It is advisory: the gate remains the only thing
that admits a code, and a row saying `passed` records that
`verify/validate_candidate.py` once said so, nothing more.

### Backfilled summaries

A summary reconstructed from prose after the fact carries a `backfilled`
block naming the sources it was read out of. A backfilled row carries what
its source stated and nothing more: where a seed or a screening depth was
never written down, the field is absent rather than guessed. The September
2026 campaigns are backfilled this way, three of them generated from their
own committed audit JSON rather than typed from the prose around it.

### The curve

`qldpc curve <id>` plots best-so-far verified efficiency against cumulative
trials, per family, from the rows the summary already commits (issue #2735).
It measures nothing and runs nothing.

```
qldpc curve sat-2dlocal-t2plus --cell local-2d-single/weight-6
qldpc curve <id> --bar 30.48 --write     # also writes curve.json
```

Two series, because the disagreement between them is the point. The verified
series is best-so-far over the rows the gate passed, so it is monotone. The
screened series is each row's own reading at the depth it was taken, not a
running maximum, so a ladder that settles downward shows as a descent rather
than a flat line. The bar is the campaign's `objective.target` when it has
one, the board's best in a named cell with `--cell`, or an explicit `--bar`.

That is what separates the two failures the fieldnotes describe. A campaign
whose screen cleared the bar while the gate admitted nothing there reports

```
never reached it, and the screen did: the ladder read above the bar and the
gate admitted nothing there
```

and one whose screen never cleared it says so instead. The first is a
screening trap and the second is an empty region, and they call for opposite
responses: deepen the screen, or go somewhere else.

`trials_to_bar` is reported beside the best score because on a Pareto board
the two disagree, and the disagreement is the result: a family reaching the
bar in 2M trials and a family reaching a better score in 30M are not the same
outcome, and a manifest that reports only the best score reads them the same.
