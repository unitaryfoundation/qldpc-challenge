# audits: re-measuring the leaders before trying to beat them

The boards rank witness-backed distance **upper bounds**. A frontier is
therefore a set of claims, and the board's own history says some of them are
inflated: `[[882,18,30]]` was revised to 29 (PR #1165), `[[684,12,81]]` to 66
(issue #896), and `[[396,10,39]]` to 37 (issue #899). Spending a campaign
against a bar that is one or two units soft is wasted budget, so the first step
of a campaign is to re-measure the bar on fresh seeds.

`leader_audit.py` is the harness for that:

```
# is this leader's number real? escalating ladder, fresh seeds each rung
uv run --frozen python research/audits/leader_audit.py ladder \
    codes/360-12-24.json \
    --ladder 1000000:101,102,103,104 5000000:201,202,203 20000000:301,302,303 \
    --witness-out <witness-file>

# triage a whole cell's leaders at one budget
uv run --frozen python research/audits/leader_audit.py screen \
    --trials 2000000 --seeds 51 --witness-dir <dir-for-witnesses> \
    codes/672-20-32.json codes/922-18-31.json

# a candidate against the board entry it would beat only on d, same budget
uv run --frozen python research/audits/leader_audit.py pair \
    <candidate>.json --trials 2000000 --seeds 51 \
    --pair-depth 64 --witness-dir <dir-for-witnesses>
```

It exits 2 if any claim is refuted, so it can gate a script. The other codes are
kept distinct from 2 for exactly that reason:

| code | meaning |
|---:|---|
| 0 | every claim `holds` or came back `inconclusive` |
| 2 | at least one claim was `refuted` -- the gate signal |
| 3 | the invocation or an entry was unusable: a malformed or seedless ladder rung, an entry whose checks do not commute, or an entry whose recorded `k` is not the `k` of its own matrices. A mistyped command must not be mistakable for a refutation, and a refutation of something that is not the claimed CSS code is not a refutation. |

## What it does

* Loads a board entry straight from `codes/`, so the object measured is the one
  the verifier ranks (including any reduction or layout the entry carries).
* Recomputes `k` and CSS commutation from the raw check matrix rather than
  trusting the entry's own fields.
* Runs random-information-set search on both Pauli sides jointly, using the
  bit-packed `verify/gf2_fast` accelerator when built (`make fast`) and the
  pure-NumPy `research/kit/surrogate.py` path otherwise.
* Re-validates every witness in pure Python against the raw sparse matrices:
  support size equals the weight, `H_opp v = 0` over GF(2), and `v` outside the
  row space of `H_own`. A bug in the accelerator cannot put an unbacked number
  in the log -- a proposal that fails this re-check is printed as `DISCARDED`
  and can neither move the reading nor reach the witness file.
* Refuses to score an entry whose recomputed `k` is not its recorded `k`, or
  whose checks do not commute, and exits 3 instead. The GF(2) bases behind the
  search are built once per entry and reused across seeds.

A recorded `seed` does not reproduce a reading across backends: the accelerator
consumes it directly, while the NumPy path derives the two sides' independent
streams from `np.random.SeedSequence(seed).spawn(2)`. Compare readings taken on
the same backend, and record which one produced the number.

## Persist the witness while the ladder is still running

Pass `--witness-out` (ladder) or `--witness-dir` (screen). The support of the
lightest logical seen so far is printed and written **on every new best**, not
once at the end: a rung can be killed by a time limit, and the witness behind
the lightest reading is the artifact a distance revision needs. Re-running a
killed 8M-trial rung at `n = 684` costs about fifteen minutes of wall clock.

`--witness-out` is cleared at the start of a ladder run, so a file left behind by
an earlier run cannot survive a run that finds nothing and then read as that
run's artifact (stale `verdict: refuted` included). `--witness-dir` writes one
file per entry, named after the entry's path within the repo rather than its
basename, so `codes/672-20-32.json` and a same-named copy elsewhere cannot
overwrite each other.

## Reading the output

| verdict | meaning |
|---|---|
| `refuted` | a logical lighter than the claim was exhibited. The claim is over-stated and `d <= ` the reading. File the distance revision as a correction to that entry, not as a new submission (see "Filing a distance revision"). |
| `holds` | the search reached exactly the claimed weight and found nothing lighter. Evidence, not proof. |
| `inconclusive` | the search did not even reach the claim (or found nothing above it in one direction). Says nothing about the code. |

These three tokens are exactly what the tool prints and writes, lowercase, so a
script can match them directly. A rung that never ran -- no seeds, or no trials
-- is a usage error (exit 3), not an `inconclusive` verdict.

**`inconclusive` is the trap.** For dense low-rate entries RIS can sit several
units *above* the claim at a budget that fully refutes a structured one -- e.g.
`[[684,20,72]]` reads 84 at 2M trials against a claim of 72, while its
sibling `[[684,12,66]]` was refuted 81 -> 66 by the same tool at 8M.
A reading above the claim is never corroboration: only a reading *at* or
*below* it carries information. Match the budget to the rate, as issue #899
argues.

## Set `--pair-depth` to the depth the claim's own ladder used

Every trial combines the `pair_depth` lightest reduced rows pairwise. The
accelerator's default of 10 suits small codes, but the ladders behind this
board's affine two-block entries used 24 to 80, and reading such a claim at
depth 10 measures the candidate set rather than the code:

| entry | trials | seed | depth 10 | depth 64 |
|---|---|---:|---:|---:|
| `684-12-77` (since tightened) | 200,000 | 71 | 89 | 85 (at 24/48) |
| `684-12-77` (since tightened) | 200,000 | 101 | 97 | **87** |

Depth 64 costs about 1.4x depth 10, not 45x -- the per-trial cost is dominated
by the elimination, not the pair phase. So an `inconclusive` verdict taken at a
shallower depth than the claim's own ladder is an artifact of the instrument and
must not be reported as evidence about the code. The default stays 10 so
existing invocations do not change meaning.

## The pair audit: a win that is only a win on d

A construction pins n, k and check weight, so a candidate built the same way as
an existing board entry can only beat it on `d` -- and `d` is the upper bound
that inflates. `pair` measures a candidate and the board entries it would beat
on `d` alone at one identical budget:

```
uv run --frozen python research/audits/leader_audit.py pair \
    <candidate>.json --trials 2000000 --seeds 51 52 \
    --pair-depth 64 --witness-dir <dir-for-witnesses> --json-out <dir>/peer-audit.json
```

The peers default to every `codes/` entry with the same n, k and max check
weight and a lower claimed d -- the pair over which the Pareto comparison has
exactly one strict axis; `--peer` names them instead. Candidate and peers are
measured with the same trials, seeds, pair depth and witness re-check, because a
number read deeper on one side than the other is an artifact of the instrument,
not a distance difference. One of four decisions comes out:

| decision | meaning |
|---|---|
| `drop: ...` | the candidate's own claim came down at its own budget; do not package it |
| `redirect: ...` | the board entry's claim came down; file its distance revision as a correction to that entry |
| `credible: ...` | both claims held at matched depth; the gain survives the audit |
| `inconclusive: ...` | neither claim was reached; no information, and never corroboration |

Exit 2 when either side is refuted, so it gates like `ladder` and `screen`.
Exit 3 when there is no peer at all: that candidate is not making a d-only gain,
so this is not the question to ask of it -- use `screen`.

`--json-out` writes the audit as a record (`qldpc-peer-audit/1`: the candidate,
the peers measured, trials, seeds, pair depth, threads, the decision, the exit
code, and each entry's reading). That file is what the two packaging paths
consume: `./qldpc submit --peer-audit <file>` and `evidence.peer_audit` in
`research/kit/promote.py` refuse a d-only gain without it, with a decision other
than `credible`, read at fewer trials than the claim's own search, or not
covering every peer the gate named (`research/kit/peer_audit.py`, issue #4236).

## The frontier over time: `frontier_history.py`

`leader_audit.py` re-measures one claim; `frontier_history.py` shows what the
claims have done to the board. It replays `codes/` along main's first-parent
chain (one step per landing, in landing order, dated by committer date) and
reports the **(n, k, d) Pareto frontier** after every step that moved it.
`d` stays in: without it the (n, k) frontier is won by rate alone
(`[[n, n-2, 2]]` exists for every even n), and the revisions this README opens
with are exactly the steps *down* the replay is there to show.

```
uv run --frozen python research/audits/frontier_history.py                 # summary + every step down
uv run --frozen python research/audits/frontier_history.py --out f.csv     # date,commit,codes,frontier_points,frontier_codes,hypervolume,note
uv run --frozen python research/audits/frontier_history.py --plot frontier_history.svg
uv run --frozen python research/audits/frontier_history.py --plot-history frontier_hypervolume.svg
```

Two charts, stdlib-only SVG:

* `--plot`: one panel per distance floor (d >= 4, 6, 8, 12, 16, 24; `--floors`),
  each the (n, k) staircase of the frontier codes clearing that floor, on log
  axes, at one snapshot per month (`--bucket`). The region gained between
  snapshots is tinted with the snapshot that gained it, a region lost is a red
  hatch, and today's codes carry an `n,k,d` label. Read across the panels: the
  right end of the d >= 4 staircase is rate, the d >= 24 panel is the board
  that is hard to move.
* `--plot-history`: the frontier's dominated hypervolume on a date axis, as a
  share of today's, every step down marked and the largest named
  (`[[882,18,30]]->29`, `-[[216,15,11]]`). Hypervolume is taken in log2
  coordinates against `(n_ref = 1000, k = 1/2, d = 1/2)`, so a code
  contributes `log2(n_ref/n) x (1 + log2 k) x (1 + log2 d)`; the number is the
  union of those boxes. The half-unit reference keeps `k = 1` codes from
  contributing nothing; a code at or above `n_ref` (`--n-ref`) contributes
  nothing.

* `--frames DIR` / `--gif frontier.gif`: the panel chart as an animation, one
  frame per day the staircases changed (a day that changed nothing on any
  panel folds into the frame before it, whose title then spans the dates it
  stayed current), each frame over the previous one in grey with the gain
  tinted and the loss hatched, and a strip that places the frame in time.
  The frames are stdlib SVG; the GIF needs `rsvg-convert` (librsvg) on PATH
  and Pillow, so run it as
  `uv run --frozen --extra research python research/audits/frontier_history.py --gif frontier.gif`.
  About 25 s and 2 MB for the board today; `--frame-ms` sets the pace.

The replay is only quotable if it ends where the repository is, and
`test_frontier_history.py` asserts exactly that: the replayed state equals
`git ls-tree -r HEAD -- codes/` read as (n, k, d), CSS only, with every blob
parsed. The committed SVGs are the charts as of the date in their titles;
regenerate them with the commands above.

The same walk answers which cell has not moved (issue #4238). `cell_moves`
replays the landings against each primary-track cell and records two dates.
The frontier date is the last landing that changed the cell's nondominated
set under the board's own (n, k, d, w) rule: an entry landing or revised while
nondominated among the cell's members moves the cell, a nondominated entry
removed or revised away moves it, and a dominated entry landing or leaving
moves nothing. That rule is permissive on purpose (a high-rate low-distance
code is beaten by nothing, and about seven entries in ten are nondominated in
their cell today), so the frontier moves at most landings and the date mostly
says whether the cell is being worked. The record date is the selective one:
the last landing that changed the cell's best kd^2/n, raised by a new leader
or lowered when the leader was revised or removed. A distance revision counts
as movement on both, as it should: the cell's claim changed. Each entry's
cells are read once from the board at HEAD and carried back through renames,
so an entry that gained a layout later counts in its 2D cells from its first
landing, and a path no longer on the board is skipped. `./qldpc targets`
prints both per cell as the date, the days since, the board landings since,
and the entry that moved it (`--no-staleness` leaves them out; a shallow clone
has no history to replay and says so); `--stale` sorts the cells stalest
first by the record date, then the frontier date. The landing count is the
measure that survives a busy fortnight, when every cell's day count moves at
once. The replay costs a few seconds beside the board load.

## Family concentration of the frontier: `family_concentration.py`

`site/build.py` (`family_concentration`) measures, for every CSS primary-track
cell and for the global CSS frontier, the share of the frontier's records held
by the top declared family and by the top two, the Herfindahl-Hirschman index
over families, and whether the cell's leader (largest kd^2/n) belongs to a
family other than that of the cell's earliest-dated member, which is where the
search moved a cell (issue #4025). It reads the same `cell_frontiers` and
`pareto` that award the star, and the site publishes it in `docs/stats.json`
and beside the frontier map's legend. This script records a dated measurement,
`family_concentration-<date>.json`, and prints the tables a fieldnote quotes,
so the shape of the frontier is a time series rather than a snapshot.

`family` is the board's one self-declared label (`research/AUTORESEARCH.md`:
filterable, never ranked), so every number here measures the declared tag, not
a property recovered from H; the derived provenance buckets under
`research/provenance/` are the computed axis wherever they cover an entry.
Nothing here ranks anything.

```
uv run python research/audits/family_concentration.py --markdown
```

## Who opened each cell and family: `cell_openings.py`

Issue #4029 asked whether the board should flag the entry that first
populates a cell, a family, or a geometry. The decision was no flag, and this
script is the record that stands in its place: for every populated cell key
(locality class, weight class, code type), the first entry by
`provenance.date` (ties by slug), the first entry per declared family tag, and
the first modular and 3D-layout entries, as `cell_openings-<date>.json` with
a table. On the board of 2026-10-23 three entries open all 24 cells, because
cells nest and the smallest, lowest-weight, most local code is in every cell
it qualifies for (the Steane code opened every CSS cell in 1996), and the
family half rests on the one self-declared label. First arrival is a fact
about the board's history, not a property of a code, so it is recorded here
and never shown as a badge, ranked, or scored.

```
uv run python research/audits/cell_openings.py --markdown
```

## Which claims to re-measure first: `bound_screen.py`

Before any search, a claim can be held against what counting allows. The
rule is `research/kit/bounds.py`, from `n`, `k`, the claimed `d` and the code
type alone:

- **quantum Singleton**, `n - k >= 2 (d - 1)`, holds for every code, so a
  claim past it is refuted;
- **nondegenerate quantum Hamming**: a claim past it needs a code more
  degenerate than any known at that size;
- **Gilbert-Varshamov reference** `d_GV`, the distance counting guarantees a
  random code of that size and rate. It is not a bound, but bounded-weight
  codes rarely beat random ones, so `d / d_GV` is a suspicion score. It is
  read only for non-exact claims at `n >= 100`; below that the finite reference
  is too coarse and the exact certifiers reach the code anyway.

A claim is `refuted` past Singleton, `implausible` past Hamming or at
`d / d_GV >= 1.5`, `suspect` at `>= 1.3`, and `ok` otherwise. `./qldpc submit`
and `research/kit/promote.py` refuse `refuted` always and `implausible` unless
`--allow-implausible-distance`, and report `suspect`.

```
# the board's entries at suspect or worse, most serious first: the audit queue
uv run python research/audits/bound_screen.py board --out <file>

# candidates, before a search is spent on them; exits 1 on refuted or implausible
uv run python research/audits/bound_screen.py check <candidate.json> ...

# how the levels read the claims the board later revised (the thresholds' source)
uv run python research/audits/bound_screen.py backtest --out <file>
```

The thresholds come from that backtest. On 2026-12-07 the history held 294
distance revisions, all at `n >= 100`. Of their original claims, 18 read
`implausible` and 98 read `suspect` or worse, against none and 35 of the 2,857
non-exact entries then standing at `n >= 100`.
The ratio misses most revisions, which take off a few percent where a
counting bound cannot see. What it catches are the large ones: `[[668,336,87]]`
(1.71x, revised to 64 and then 29) and `[[692,347,90]]` (1.70x, revised to 44
and then 21) would have been refused at submission. The `board` queue orders `leader_audit.py` work; it
is not a finding, and only a lighter witness revises an entry.

The quantum linear-programming bound (Rains' shadow bound) would be the
rigorous version of the Hamming level, since it holds for degenerate codes too.
It is not computed: its Krawtchouk coefficients reach `3^n`, and at the board's
sizes it needs exact or high-precision arithmetic.

## Limits

These are upper-bound searches. `holds` never upgrades a claim to the exact
(`d=`) tier -- that needs `verify/certify.py`, whose measured envelope is
`d <= 13, k <= 12`. The syndrome-decoder cross-check in `decode/distance.py` is
a genuinely different mechanism but is dominated by RIS at these budgets
(issue #1148); it is corroboration when it agrees, and not evidence when it is
weaker.

## Filing a distance revision

A revision is a **correction to the existing entry**, not a new submission.
The matrices do not change, so the candidate pipeline is the wrong door: a
code whose `H_X` and `H_Z` match a board entry fingerprints as a duplicate,
and `verify/validate_candidate.py` is for new codes. It will tell you so, and
name the entry you are revising.

File it the way every merged correction has been filed:

1. `git mv codes/<n>-<k>-<old-d>.json codes/<n>-<k>-<new-d>.json`, and the
   note beside it. Keep the note's text: the revision record goes on top and
   the previous note follows under `## Original note, with the file paths
   updated`, with its paths pointed at the new slug. If the search narrative
   belongs elsewhere, move it to a dated `fieldnotes/` entry in the same PR
   instead, as PR #3053 did for `[[502,102,50]]`. `verify/check_prose.py`
   fails a revision whose new note and fieldnotes keep less than 70% of the
   old note's body lines (issue #3388).
2. Lower the side that came down and store the witness that lowered it, with
   `witness_provenance` recording who found it, at what budget, and with
   which tool. `d` is the minimum over the sides. The `found_by` handle has
   to be yours: `verify/check_authorship.py` refuses a `witness_provenance`
   the PR adds that does not name the PR author. Leave `survived_samples`
   out unless you mean it, because a survival stamp makes
   `verify/gate_changed.py` price the edit as a `stamp` rather than a
   `tightening` and run the deep battery on it.
3. Update the `name` field and the note's first `[[n,k,d]]`, which has to
   match the filename.
4. Leave everything else alone. `verify/check_authorship.py` binds a
   non-author to exactly this: the distance claim and an appended
   `provenance.notes` sentence. Any other change to `provenance.*` is the
   constructor's and will be refused.
5. Repoint the entries that name the old slug. `git grep -l '"<old slug>"' --
   codes/` lists them; in each, set `provenance.clifford_relabel_of` to the new
   slug and change nothing else, in the same PR.
   `verify/check_submission_scope.py` refuses the rename until this is done,
   and `verify/check_authorship.py` accepts that one-field edit from anyone. A
   `benchmark.surface_baseline.slug` or an architecture gadget's `partner` that
   names the old slug blocks the rename too, but only a listed author of that
   entry can change it. Notes may go on citing the old slug.

`verify/gate_changed.py` classifies a revision with no survival stamp as a
`tightening` diff and gives it the standard pass, because the entry already
faced the deep battery when it merged and the claim only came down. Add a
stamp and it goes deep instead, which is correct but slower.

Worked examples in the history: `[[684,14,72]]` to `[[684,14,54]]`,
`[[540,12,44]]` to `[[540,12,41]]`, `[[682,140,83]]` to 66.

`research/revision_harvest.py` runs the search half of this over a list of
entries at the reachability campaign's depth-proportional budget and writes
each tightening as a candidate in exactly this shape (the revised entry, the
PR body, the note header); `--apply <checkout>` performs steps 1 to 4 in a
checkout, leaving the commit and the PR to you (issue #6813).

## Which claims cost most if they are wrong: `blocking_rank.py`

`bound_screen.py` orders claims by how high they are. `blocking_rank.py` also
asks what each one blocks: the score is the volume the entry alone closes within
10% of its claimed distance, times `(d / d_GV)^4`. Exact-certified claims and
codes under 100 qubits are left out.

```
uv run python research/audits/blocking_rank.py board --top 25
uv run python research/audits/blocking_rank.py backtest --at 2026-11-01
```

The backtest ranks the board of a past date and scores the ranking on the
revisions landed since. On the board of 2026-12-24, share of the reopened
volume found in the top 100:

| board as of | revised since | score | `d / d_GV` alone | volume alone |
|---|---|---|---|---|
| 2026-10-10 | 67 | 87% | 33% | 70% |
| 2026-11-01 | 107 | 85% | 52% | 63% |
| 2026-11-20 | 90 | 84% | 67% | 60% |

`d / d_GV` alone finds more revisions by count (59 against 40 in the top 100 for
2026-11-01), so use it to find wrong claims and this to find the ones that
matter to the frontier. The exponent and the 10% were picked on this same
history, the three windows overlap, and a revision exists only where somebody
looked, so read the table as support and not as a forecast.

## How much a code adds to the frontier: `frontier_share.py`

Board-advancing is yes or no. `frontier_share.py` gives the size: the volume of
(n, k, d) that a code covers and no other entry of its cell does, and how many
entries it dominates.

```
uv run python research/audits/frontier_share.py landed --since 2026-12-20
uv run python research/audits/frontier_share.py entry 144-12-12
uv run python research/audits/frontier_share.py candidate <candidate.json> ...
```

It is information and no threshold: any undominated code is worth submitting.
It takes each distance as claimed, so an inflated claim scores high.

## What a revision reopens: `reopened.py`

An entry whose distance is lowered, or that is removed, stops blocking part of
its track cell. `reopened.py` lists what that frees: staged candidates that no
entry dominates any more, board entries back on their cell's frontier, and the
(n, k, d) points no current entry covers.

```
uv run python research/audits/reopened.py --since 2026-12-20        # corrections since a date or commit
uv run python research/audits/reopened.py --what-if 144-12-12:10    # before filing a revision
uv run python research/audits/reopened.py --was 664-83-50:71        # one past claim
```

It reads the board from `upstream/main` (or `--board REF`) and does not fetch.
Dominance is `research/kit/frontier.py`'s. An open point means only that no
entry rules it out, and a listed candidate still has to pass the gate.

## Permutation equivalence between two entries

`permutation_equivalence.py` decides whether two entries are one code: it
applies an exhibited qubit permutation to the first entry's checks and tests
that the X and Z row spaces land exactly on the second's. The pairs settled
so far, with their permutations and the blob hashes of the files they were
checked against, are in `permutation_equivalences.json`; running the script
with no arguments re-checks every one of them from git, so the record
survives the removal of the duplicate it names. For a new pair:

```
uv run python research/audits/permutation_equivalence.py FIRST.json SECOND.json --perm "[...]"
```

A hit means the pair falls under "One code, one entry" in `CONTRIBUTING.md`.

## The recapture census: how much of L is known

The weekly sweep (`verify/refute_board.py`, run by `refute-weekly.yml` with a
fresh seed each Monday) now writes down every logical it finds at weight at
most the claimed distance, not only the one that beat the claim
(`verify/recapture.py`, issue #2897). Each entry's record carries the run and
file seed, the trials, the battery, and every logical as an operator id (the
vector) and a class id (its coset modulo the side's own checks), with its
weight. The raw records are a workflow artifact; what is kept is the incidence
table, the per-logical count of runs it was found in, per entry, side, battery,
and weight, which the summary job folds each sweep's records into. It lives as
plain JSON, one file per entry, on the `recapture-data` branch, not on `main`;
`pull` fetches it into `recapture/`, which git ignores (add `--remote` if the
canonical repository is not `origin`).

The first publication creates that branch, from the last table that was on
`main`, together with the tag `recapture-data-created`. Leave the tag alone:
while it exists, a missing branch counts as lost and the sweep refuses to
start a new one over the weeks it held. Restore a lost branch from a clone.

`recapture.py` estimates the census from that table:

```
uv run python research/audits/recapture.py pull                         # fetch the table
uv run python research/audits/recapture.py report                       # every entry with captures
uv run python research/audits/recapture.py report --slug 72-12-6 --unit cls
uv run python research/audits/recapture.py report shard-0.jsonl shard-1.jsonl   # from raw records
uv run python research/audits/recapture.py fold shard-*.jsonl           # add records to a local copy
```

Per weight class with captures it reports the distinct logicals seen, how many
were seen in exactly one run and in exactly two, a bias-corrected Chao estimate
(the incidence form; runs are the sampling units) with a 95% interval, the
coverage (seen over estimated), and the mean number of runs each observed
logical was found in. After a refutation at weight w, the row at w says
whether w is the floor or the tip. Without one, the row at the claimed
distance says how complete the census of the minimum-weight class is.

Read it with the calibration in mind (`test_recapture_census.py`). On the
5 x 5 toric code, whose ten weight-5 X operators are enumerated, the interval
covers the truth 20 of 20 times once each observed operator has been
recaptured about five times on average, and fails in both directions below
that; a class under that mean is marked sparse, and a width-zero interval is
a statement about the sample, not a proof of completeness. A class whose runs
keep finding new operators past 5,000 distinct ids, or that hit the sweep's
per-side cap of 1,000, is censored: its count is a floor and no estimate is
made. Nothing here is a gate input or a board column; `verify/` reads neither
the records, the table, nor the report.

## Deciding what the WL signature only flags: `permutation_audit.py`

The gate has two dedup outcomes, an identical fingerprint and a shared
Weisfeiler-Leman signature, and `verify/two_block_equivalence.py` decides the
cyclic two-block family outright; every other flagged pair waits for a human
(issue #3427). `permutation_audit.py run` walks every pair of board entries
that share a WL signature with different fingerprints, and every literature
match in `research/provenance/derived.json`, and gives each one of four
verdicts: `equivalent` with the permutation (nauty on the typed Tanner graph,
or on the basis-independent hypergraph of all row-space vectors up to the
check weight), re-verified on the row spaces with the negative control;
`inequivalent` when a basis-independent invariant differs in both
orientations (ranks, the dimension and weight enumerator of the intersection
of the X and Z row spaces, the dimensions and weight enumerators of the two
hulls, the per-weight counts of row-space vectors up to the check weight) or
when those hypergraphs are not isomorphic; `gb_family_no` when the two-block
decider finds no unit map, which is the family verdict and not a proof
against other permutations; `undecided` otherwise. Equivalent pairs with two
different distance claims are flagged, since the lighter witness transports.

The vectors up to the check weight come from a Brouwer-Zimmermann enumeration
(issue #4057): disjoint information sets are cut from the row space, every
sum of at most t_i systematic rows of set i is formed (times every kernel
combination for a partial last set), and a vector missed by all sets has
weight at least the sum of the t_i + 1, so the list is complete once that sum
exceeds the check weight, at any rank. The lists contain every check row, so
they span, and an isomorphism of the hypergraphs they define is a permutation
equivalence in both directions (Leon's argument); when the lists are exactly
the check rows, the verdict is the Tanner comparison made decisive. The plan
(sets, subset sizes, row sums, column-order seed) is kept in the record;
`run --enum-budget` caps the row sums per row space, and a pair over the
budget stays `undecided`.

```
uv run --extra research python research/audits/permutation_audit.py run --out research/audits/permutation_audit-<date>.json
uv run --extra research python research/audits/permutation_audit.py recheck research/audits/permutation_audit-<date>.json
```

The 2BGA literature matches are rebuilt from their archive rows on the GAP
tables under `research/kit/groups/`; the QECDB matches are fetched from the
database's API and the fetched rows are kept in the record. Nothing here is a
gate input; `recheck` re-verifies every recorded permutation from the blob
hashes it cites, as `permutation_equivalence.py` does for its ledger.

## Reachability pruning for code-calculus moves: `cc_reachability.py`

Direction 6 of issue #4478 asks whether a code-calculus move can be skipped
before any distance search, by computing where its child must land and checking
that region against the board. `cc_reachability.py` answers it for the three
moves v0.1 found productive. For every CSS parent with `n <= N` it enumerates
C-DELETE-CHECK, E-PEEL, and E-PUNCTURE with the library's own semantics, applies
the structural refusals the gate would make (a dependent display, a bare qubit,
a disconnected Tanner graph, k = 0), computes the child's exact `(n', k', w')`
from ranks alone, and asks whether the optimistic child `(n', k', d_parent, w')`
is dominated in the strictest cell it could land in. A child's distance never
exceeds its parent's under these moves, so a dominated optimistic child cannot
be board-advancing at any real distance and the move can be skipped.

```
uv run --frozen python research/audits/cc_reachability.py --n-cap 120 \
    --out research/audits/cc_reachability-<date>.json [--sweep <frontier.jsonl>]
```

`--sweep` takes the frontier record of a gated sweep (one JSON object per line
with the child's `n`, `k`, `w`, its `parent` slug, and the gate's
`board_advancing`) and reports how the filter would have done on children the
gate judged: a child pruned here and advancing there is a soundness failure
unless the board moved in between. `cc_reachability-2026-11-05.json` is the
record for `n <= 120`; its reading, with the stabilizer-parent probe of the
same day, is `fieldnotes/2026-11-05-code-calculus-v0p1-directions-1-and-6.md`.

## The finite-size map against the surface code: `surface_code_map.py`

Issue #4601 (Beat the Surface Code) asks first for a structural map: for k
logical qubits, which verified codes use fewer data qubits than the surface
code at the same distance, in which cell, and with what verification status.
`surface_code_map.py` reads the board through `site/build.py`'s loader and,
for each k target (1, 10, 25, 50, 100), each track (2D single-layer, 2D
bilayer, unrestricted) and each check-weight cap (4, 6, 8, any), finds at
every d the smallest-n entry with at least k logical qubits and a distance
bound of at least d, against k independent rotated surface-code patches,
n = k d^2. It also records the price of 2D locality (n of the best 2D entry
over n of the best unrestricted entry at the same k and d) and, for every k
from 1 to 100, the best factor over d in each track. The record is
`surface_code_map-<date>.json`; `--markdown` prints the tables a fieldnote
quotes.

```
uv run python research/audits/surface_code_map.py --markdown
uv run python research/audits/surface_code_map.py --out research/audits/surface_code_map-<date>.json
```

Read the tiers before quoting a factor: the baseline distance is exact,
while a board entry at tier `ub` is a witness-backed upper bound and beats
the surface code only if its bound is tight. The comparison counts data
qubits only; the operational comparison in #4601 (total qubits at matched
logical error rate) is Level 2 and is not computed here.

## Comparing an entry to a surface-code baseline: `compare_to_baseline.py`

Read-only comparison of a candidate entry against a named surface-code baseline
entry: structural parameters (n, k, d, kd^2/n) and, when present, the Tier B
`benchmark` block (hardware track, noise model, decoder, resource counts,
target vs. measured logical error rate, status). It also checks that the
baseline entry exists on the board and encodes at least the candidate's k.
Intended for the Beat the Surface Code campaign (issue #4601, Level 2).

```
uv run python research/audits/compare_to_baseline.py codes/CAND.json codes/BASE.json
uv run python research/audits/compare_to_baseline.py codes/CAND.json codes/BASE.json --json
```

The `benchmark` block itself is schema 0.6 metadata: an entry carries at most
one, `status` is `documented` until repository tooling can reproduce the
comparison. The verifier records the reading in `computed.benchmark` and ranks
nothing by it. A first entry carrying the block is still outstanding
(help wanted); this script is the reporting half of that work.

## Certified circuit-distance lower bounds: `circuit_distance_bounds.py`

Every circuit-tier entry records `d_circ` per memory basis as a witnessed
upper bound: a fault set `verify/circuit_verify.py` checked, found by a
randomized search that cannot say the set is the lightest, and the gate's
refutation step (`verify/gate_changed.py`) is a bounded search of the same
kind. The audit of arXiv:2611.08247 (Cheng, Guo, and Pan) finds that
circuit distances of schedules presented as distance-preserving are where
published values most often overstate the truth, because the lightest fault
sets combine hook errors from several checks. Their tool, tropidist
(github.com/Fanerst/tropidist), proves circuit-distance lower bounds by
exhaustive search after two reductions: it keeps the detectors of the memory
basis (exact when every kept column lifts, which it checks) and collapses the
rounds (a lower bound), then lifts the collapsed minimizers back to the
circuit. Both reductions key on detector coordinates `(check, 0, round,
type)`, which the board's committed circuits do not carry.

`circuit_distance_bounds.py` (issue #4717) adds those coordinates in memory
and runs the tool per basis. The check is the ancilla qubit the detector's
measurements belong to (a flag qubit is its own check, so the collapse groups
each flag with itself), the round is how many times that ancilla had been
measured before (a closure that also reads data qubits sits one round after
the last extraction), and the type is the ancilla's measurement basis, 0 for
X and 3 for Z. A flag qubit, an ancilla that touches no data qubit, is typed
by its own basis, by its check's basis, or by the memory basis, the first
policy under which the tool's own `sector_is_exact` test passes; when none
passes it searches the full detector error model. Detectors of the other type
than the memory basis are shifted one round later, because the tool takes the
type present at round 0 as the memory basis and a flag measured from the
first round on puts both types there; those rows are dropped by the sector
reduction before anything reads their round. A fault set the tool returns
below the claim is mapped back to the committed `.dem`'s error instructions
by its (detectors, observables) pair and checked with
`verify/circuit_tools.witness_errors` before it is called a refutation.

The record `circuit_distance_bounds-<date>.json` holds, per entry and basis,
the claim, the proved lower bound, the lightest fault set's weight, the
reduction used, and a verdict: `exact` when the lower bound meets the claim
(the committed witness supplies the matching upper bound), `open` when it
does not, `refuted` when a lighter verified fault set exists. Nothing here
edits `codes/` or `circuits/`; the schema's `circuitSideDistance` still
admits only `upper_bound`, and carrying an exact `d_circ` onto the board is
a schema and verifier change for a later issue.

```
uv run python research/audits/circuit_distance_bounds.py --tropidist /tmp/tropidist --slugs 48-4-7 --tlim 120
uv run python research/audits/circuit_distance_bounds.py --tropidist /tmp/tropidist --tlim 120 --jobs 4 \
    --out research/audits/circuit_distance_bounds-<date>.json
```

The record of 2026-11-06 (`circuit_distance_bounds-2026-11-06.json`, 120 s
per basis, one kernel thread, 7,308 tool seconds in all) covers the 273
circuit-tier entries. The sector and time-collapse reductions applied to 544
of the 546 basis problems (the two bases of 31-1-7 fell back to the full
model). 227 entries are exact, 194 of them at the claimed d_circ = d; 11 are
open, with proved lower bounds between 4 and 10 against claims of 7 to 16;
and 35 are refuted, 33 of them generic sequential two-block extraction
circuits without a contributed_by block and 2 flag-protected ones (48-8-8,
X side 8 to 7, and 54-4-10, 10 to 8). The sequential circuits with claims
of 12 to 14 mostly have circuit distance 6 or 7: 102-6-13 and 104-6-14 have
7, 108-10-12, 108-16-12, 80-6-12, 90-12-12, and 108-8-13 (X side) have 6,
80-8-12 has 5. Every refuting fault set was re-checked against the committed
`.dem` with `verify/circuit_tools.witness_errors`. `--tighten OUT_DIR`
writes the corrected `codes/` documents of the refuted entries in the shape
of the circuit refutation binding (issue #4723): the refuted sides lowered to
the verified fault sets at `upper_bound`, the rest of the circuit block
untouched, and a sentence naming the refuter appended to `provenance.notes`.

## What a second circuit search would cost and find: `sisyphus_circuit_sweep.py`

The gate's circuit search (`circuit_tools.ris_dem`) cannot test a `d_circ`
claim on a large detector error model: above about 50,000 mechanisms it gets
a few hundred trials and its lightest fault set is far above any claim.
Sisyphus (`sisyphus-qec`, github.com/varunmenon1310/sisyphus) reaches those
claims, and the first seven it undercut were corrected in PRs #7266 to
#7272. PR #7264 proposes it as a second searcher in the gate, and the review
there asked for its cost on the whole board first. This script produces
that: it runs the search over the committed circuits outside the gate, in a
process group of its own, and records per basis the outcome (`ok`,
`refuted`, `rejected`, `crash`, `timeout`), set-up time apart from search
time, when the search first held a fault set at the claim and below it, and
the peak memory of the whole group (on Linux the sum of proportional set
sizes, since forked workers share pages). A lighter fault set counts as
`refuted` only after `verify/circuit_tools.witness_errors` accepts it.
Nothing here edits `codes/` or `circuits/`.

Sisyphus is not a dependency of the repository, so it is named on the
command line, and the record keeps the version that ran:

```
uv run --frozen --extra research --with sisyphus-qec==0.2.1 \
    python research/audits/sisyphus_circuit_sweep.py sweep \
    --min-mechanisms 50000 --seconds 60 --shard 0/4 --out sisyphus_circuit_sweep-<date>-0.json
uv run --frozen python research/audits/sisyphus_circuit_sweep.py report sisyphus_circuit_sweep-<date>-*.json
```

`--shard I/N` takes every Nth entry, largest circuits first, so several
machines can split the board evenly; a record is resumable. The timings mean
what they say only on a machine shaped like the one they are meant to
predict, which for the gate is the CI runner (4 cores, 16 GB). `report --out`
writes several records merged into one.

The record of 2026-11-25 (`sisyphus_circuit_sweep-2026-11-25.json`) covers
the 349 circuit-tier entries whose X-memory detector error model has 50,000
mechanisms or more, both bases, 698 searches of 60 s each with Sisyphus
0.2.1, seed 0, and 4 workers. It ran on four GCP `n2d-standard-4` machines
(4 cores of an AMD EPYC 7B13, 15.6 GB, Linux) and took 14.4 machine-hours.

- No search crashed, timed out, or returned a proposal the witness check
  refused.
- Set-up took a median of 12.5 s, 21.1 s at the 90th percentile, and 68.8 s
  at most. The largest figures are first calls, which also compile the
  kernels: 50 to 69 s on the four largest models against 29 to 37 s for
  their second basis.
- Peak memory of the process group was 1.18 GB at the median, 1.83 GB at the
  90th percentile, and 3.38 GB at most, on the 13,720 by 125,244 models of
  196-2-14-b and 196-2-14-c.
- 97 searches, on 59 entries, ended with a fault set lighter than the claim,
  each accepted by `verify/circuit_tools.witness_errors`. The first lighter
  set appeared after a median of 0.42 s, 32.4 s at the 90th percentile, and
  59.0 s at most, so some of these would be missed by a shorter search and
  nothing here says how many more a longer one would find.
- 596 searches ended at the claimed weight, and 5 ended above it: the X
  memories of 42-16-6, 63-20-7, 63-21-7 and 64-21-7 (claims of 5, lightest
  found 6 to 8) and of 182-6-18 (13 against 14). The search is randomized
  and does not always recover a fault set that is known to exist.
- By schedule, as the circuit block's notes name it: 16 of the 22 unflagged
  interleaved two-block extractions were refuted (the other 6 had been
  corrected the same day in #7266 to #7272, where 160-2-17 was the seventh),
  11 of 18 Johnson-coil sequential, 5 of 6 generic sequential two-block, 20
  of 220 Johnson-coil flagged interleaved, 4 of 75 Johnson-coil with 4 span
  flags, and 3 of the remaining 8.

The entries below 50,000 mechanisms are not in this record.

## What stage 1c catches on stabilizer codes

`sisyphus_pauli_recall-2026-12-24.json` runs the gate's stage 1c on stabilizer
(non-CSS) entries whose claim was later lowered: a random 40 of the 86 such
corrections since 2026-09-01 on 100 qubits or more. Each old document is
searched once below its old d with `verify/sisyphus_propose.py --code-side P`,
on one seed and at the gate's time. 25 of the 40 are refuted, and the gate's
own validation confirms all 25 words. By claim, that is 12 of 14 at a d of 40
or less and 13 of 26 above. Other work ran on the machine at the time, which
can only lower the count.

The sample holds over-claims somebody has found since. It says nothing about
those nobody has found, and one seed says little about any single code.

## The deep Sisyphus stage for claims of d >= 40

`sisyphus_deep_stage-2027-01-02.json` is what `verify/deep_sisyphus.py` rests
on. The stage gives a CSS claim of d >= 40 four more Sisyphus searches in CI,
one per job, 240 s per side each, searching on below every logical it
confirms (see the comment above `DEEP_MIN_D` there). The record's parts:

- `population`: the entries added to main from 2026-12-03 to 2027-01-02 whose
  slug claims d >= 40, not counting a file a revision refiled (an added file
  whose commit also deletes an entry with the same n and k). 29 of the 48 CSS
  ones and 105 of the 234 stabilizer ones had been lowered by 2027-01-02.
- `first_corrections`: for each of the 29 lowered CSS entries, the commit that
  first lowered it and what its note says found the logical. 12 name one run
  of the stage's own search, Sisyphus 0.2.1 for 240 s on the side with 4
  workers, with the corrector's seed; those runs took 0.47 to 5.25 million
  search steps per side. 4 more were first lowered by Sisyphus run otherwise
  (900 s chunks, 600 s with the periodic sector below, the gate's stage 1c),
  6 by RIS or ISD, 4 of them on a GPU, and 7 notes name no search.
- `runs`: job 0 of the stage as built (seed `deep_sisyphus.job_seed`) on each
  document as the commit that added it holds it. The CSS documents are a random
  draw of the lowered ones (the record says how), with three revisions that the
  first draw held kept apart as `css_revision`, since the stage does not search
  a tightening; the stabilizer documents are a random draw of the lowered
  ones, at 900 s; `css_kept` is a CSS entry never lowered. No search confirmed
  a logical under its claim. The machine was shared with other work (load 12
  to 16 on 4 cores) and each side got 0.48 to 1.04 million steps in 240 s,
  against about 5 million in the correcting runs that used their whole 240 s.
  So these runs bound the stage's catch rate from below and say little more;
  the job reports keep steps and times, so the stage measures itself on the
  runners it runs on.
- stabilizer codes (the `stab_lowered` runs, and `lift`): 900 s of `propose_pauli` found nothing under 154 on a claim of
  97 that the board lowered to 74, and 106 on a claim of 101 lowered to 99.
  The stage leaves stabilizer codes out (`DEEP_STABILIZER`). Some corrections
  of stabilizer entries ran Sisyphus on the exact 3n lift (x, z, x xor z),
  whose Hamming weight is twice the Pauli weight; `lift` is 240 s of that on
  the 97 claim, which found nothing under 156 either.
- `periodic_sector`: Michel de Messieres' variant, in which the row space is
  extended by the logicals constant on the orbits of a symmetry when the
  claimed witness is among them. It applies to 682-50-66 (10 representatives
  under the order-11 shift, the claimed witness among them), which it lowered
  to 54, and to none of the 8 sampled CSS documents: 3 have no structural
  symmetry, and in the other 5 no invariant sector holds the claimed witness.

Cost: four jobs of about 8 minutes of search per entry, plus set-up, beside
the `verify` job and shorter than it, so the wall time of a pull request
barely moves; at the 48 such CSS entries a month, about 40 runner-hours a
month with re-runs. The weekly sweep searches half the CSS records of d >= 40
each week, about 10.5 runner-hours.

What it does not show: how often the stage catches an over-claim on a
runner, and anything about over-claims nobody has found.

## What a code-level Sisyphus stage would catch and cost: `sisyphus_code_sweep.py`

The gate searches a changed CSS entry for a logical lighter than its claimed
distance with three structural stages (stabilizer words, circulant blocks,
orbit folds) and with random information sets (`verify/gate_changed.py`,
stages 0 to 2). Sisyphus is a second searcher in the circuit tier only. This
script runs the same package on code distances outside the gate, to say what
a code-level stage would catch that the gate does not, and what it would
cost. It edits nothing under `verify/`, `codes/` or `circuits/`.

- `recall-set` reads the distance corrections out of git history: a commit
  that keeps an entry's `n` and checks and lowers a side to the weight of a
  witness the new document carries. The entry as it stood before that commit
  is an over-claim that was on the board, with a lighter logical known.
- `recall` searches each of those old entries below its old `d`, on the sides
  the correction took below it, for a fixed time on several seeds, and keeps
  when each search first held a logical below the old `d`. With `--gate-seed`
  it also runs the gate's three structural stages on the old entry, each on
  its own, and with `--battery` the gate's two random-information-set stages
  at their deep budget wherever no structural stage refuted it.
- `sweep` searches every open side of every CSS entry on the board below the
  entry's `d`, for the time the budget rule gives it, and keeps the cost,
  whether the search reached the side's recorded value at all, and every
  logical it found below a recorded value.

A lighter word counts only after `heuristic_distance._valid_logical` accepts
it. The budget rule under test gives each side 2 s per unit of `d`, between
5 s and 120 s. The recall runs use 120 s on every side, so a shorter cap can
be scored from the recorded times, and the summary scores flat caps of 30,
60 and 120 s beside the rule.

```
uv run --frozen --extra research python research/audits/sisyphus_code_sweep.py recall-set \
    --since 2026-10-01 --out recall-set.json --docs-dir old-docs
uv run --frozen --extra research python research/audits/sisyphus_code_sweep.py recall \
    --set recall-set.json --docs-dir old-docs --seeds 0-4 --shard 0/32 --cpus 0,1,32,33 --out recall-0.json
uv run --frozen --extra research python research/audits/sisyphus_code_sweep.py recall \
    --set recall-set.json --docs-dir old-docs --seeds "" --gate-seed 20261202 --battery --shard 0/64 --out gate-0.json
uv run --frozen --extra research python research/audits/sisyphus_code_sweep.py sweep --shard 0/48 --out sweep-0.json
uv run --frozen python research/audits/sisyphus_code_sweep.py report recall-*.json gate-*.json --out recall.json
```

`report` joins the passes over one event (its searches from one record, the
gate's stages from another) and prints the summary every figure below is
read from. `--cpus` pins a run and its searches to a set of hardware
threads, so one large machine can hold several runs that each see a CI-sized
share of it.

The records of 2026-12-02 are `sisyphus_code_recall-2026-12-02.json` and the
sweep in two files, `sisyphus_code_sweep-2026-12-02-n250.json` (entries with
n of 250 or more) and `sisyphus_code_sweep-2026-12-02-below-n250.json`. The
sweep is split because a file a PR adds may not exceed 2 MB
(`verify/check_added_blobs.py`); `report` on the two files prints the
summary of the whole sweep. All runs used Sisyphus 0.2.1 unmodified with 4
workers, on the repository at 74553d539 with the accelerator built. They ran
on one GCP `n2d-standard-64` (AMD EPYC 7B13, 64 hardware threads, 252 GB,
Linux), 16 runs at a time, each pinned to two cores and their sibling
threads, which is what an `n2d-standard-4` has. The 16 runs shared the
machine's memory bus and cache, which a CI runner does not share with 15
others, so the times are those of that arrangement. The recall searches ran
as 32 shards, the gate's stages as 64 shards with the battery on every
fourth, the sweep as 48 shards, 10.4 hours in all.

**The recall set.** History since 2026-10-01 holds 576 corrections of 423
codes. 324 of them, on 220 codes, took the entry's `d` down; those are the
events searched, on the 555 sides that went below the old `d`, with seeds 0
to 4. All 324 have n of 250 or more and an old `d` of 30 or more, so the
rule gives each side 60 to 120 s. The other 252 corrections lowered a side
without going below `d`, which the gate does not test, and were not run.

- The gate's structural stages, as they are today, refute 83 of the 324 old
  entries: the orbit-fold stage 74, the stabilizer-word stage 9, the
  circulant stage none. They took 0.1 s, 3.5 s and 2.6 s at the median and
  at most 159 s (orbit-fold).
- Under the rule the search went below the old `d` on 104 to 123 of the 324
  events, depending on the seed (35.1% on average), and on 91 to 109 of the
  241 that no structural stage refutes (41.0%). The structural stages and
  one seed of the search together refute 174 to 192 of the 324.
- The seed matters. Of those 241, the search caught 70 on all five seeds, 74
  on one to four, and 97 on none.
- Half of the 875 catching runs had their logical within 11.4 s, nine in ten
  within 82 s. A flat cap of 30 s per side catches 30.5% of the 241, 60 s
  catches 36.7%, and 120 s catches 42.2%, so the share is still rising at
  the cap.
- The share caught does not fall with the distance: 39.2% of the events with
  an old `d` of 30 to 39, 35.5% at 40 to 59, 34.2% at 60 and above. It is
  lower on the smaller codes, 18.9% of the 87 events with n below 500
  against 41.0% of the 237 above, and on the smallest corrections, 25.4% of
  the 37 that lowered `d` by one against 38.1% of the 123 that lowered it by
  six or more.
- The random-information-set stages were run on one event in four. On the 61
  of those that no structural stage refuted, the first (RIS, a median of
  241 s) refuted none and the second (RIS-fast, a median of 1,299 s and at
  most 1,915 s) refuted 3. The search under the rule caught 46.9% of the
  same 61 per seed: 38 on at least one seed, 24 on all five. Its lightest
  word was lighter than the lightest of the two RIS stages on 55 of the 61,
  equal on 3 and heavier on 3. One entry, `343-6-41` as it stood before
  43f7dffac8, was refuted by RIS-fast and by no seed of the search.

What the recall set cannot show: every event in it is an entry that passed
the gate when it was merged, so it holds none of the over-claims the RIS
stages stop at the time. The figures say what a new stage would add to the
gate. They do not say what it could replace, and the one entry only RIS-fast
caught says the two are not interchangeable.

**The board.** The sweep covers the 3,718 CSS entries, 7,198 open sides (238
sides recorded as exact were skipped), with seed 0.

- A whole entry took a median of 34.6 s, 130 s at the 90th percentile, and
  243 s at most; the mean is 19.8 s below n of 100, 41.4 s from 100 to 249,
  75.7 s from 250 to 499, and 105.6 s from 500. The board took 55.5 hours of
  one four-thread share. Set-up was 0.33 s, and the peak memory of the
  process group was 0.10 GB at the median and 0.18 GB at most.
- The search held a logical at the side's recorded value or below on all
  3,931 sides with a value under 10, on 1,618 of 1,619 at 10 to 19, 783 of
  809 at 20 to 29, 248 of 311 at 30 to 39, 49 of 273 at 40 to 59, and 10 of
  229 at 60 and above. Above a distance of about 40, a search that finds
  nothing therefore says little about the claim.
- Two entries were over-claimed: the X side of 622-2-53 has a logical of
  weight 51, found after 24 s, and the Z side of 682-62-80 one of weight 76,
  found after 23 s. Both were re-checked against the entries on main and are
  corrected in PRs #8133 and #8134.
- On 32 sides, 22 of them at n of 250 or more, the search found a logical
  below the side's recorded value that does not go below the entry's `d`.
  The records keep those witnesses; none is filed here.
- 26 searches failed, all on entries with `d` of 1 where the other side has
  no checks, so the matrix the logical must be orthogonal to has no rows and
  the package raises. A gate stage would have to skip such a side.

### The over-claims RIS stopped at the pull request (2026-12-03)

The recall set above holds only entries that passed the gate, so it could not
say what the search might replace. This second set is the other half: every
CSS document that a random-information-set stage of the gate refuted in a
pull-request run of the verify workflow whose log GitHub still kept on
2026-12-03 (the logs before 2026-09-05 had expired). Each `REFUTED` line of
those logs gives the entry, the stage and the witness; the document is the
entry's file at the head commit of that run. A document counts once however
many runs refuted it, and every witness was checked again with
`heuristic_distance._valid_logical` on the document's own matrices before
anything was run. That leaves 215 documents of 189 codes, with 209 to 996
qubits and a claimed `d` of 12 to 117. RIS-fast alone refuted 142 of them at
the time and the python RIS seed 73. The 20 stabilizer (non-CSS) documents
in the same logs are left out, since the search does not run on them.

`sisyphus_code_pr_refutations-2026-12-03.json` is the `recall` record of that
set: both sides of each document searched below its claimed `d` for 120 s on
seeds 0 to 4, and the gate's three structural stages run once (the log does
not say which side a witness was on; it was on X for 124 documents, Z for 89
and valid on both for 2). An event's `commit`, `pr` and `old_path` name the
document; its `ci_hits` are the weights the RIS stages reported at the time.
The runs used the repository at 9cbd4118a on one `n2d-standard-64` with the
arrangement of the 2026-12-02 runs, as 32 shards, 1.4 hours in all. The
record keeps, per run, what the summary reads; `report` on it prints the
summary below.

- The structural stages as they are today refute 83 of the 215 (the
  stabilizer-word stage 34, the orbit-fold stage 49, the circulant stage
  none). Both of those stages are newer than the oldest of the logs.
- Of the 132 they leave, one run of the search under the rule refutes 121 to
  125 depending on the seed, 93.0% on average: 116 on all five seeds, 12 on
  one to four, 4 on none. Over all 215 it is 199 to 204 per seed.
- The catching runs are fast: half of the 1,894 had their logical within
  0.9 s and nine in ten within 46 s. Run as the gate runs it (X, then Z,
  stopping at a catch), the stage spends a mean of 26.6 s on a document of
  the 132.
- All 73 documents the python RIS seed refuted at the time are refuted on
  every seed of the search.
- Among the 132, the share caught is lowest where the over-claim was
  smallest: 78.9% of the 18 documents whose RIS witness was one below the
  claim, against all 55 where it was six or more below.

`sisyphus_code_pr_refutations-2026-12-03-battery.json` is the gate's battery
on the 16 documents of the 132 that some seed of the search missed, at
today's deep budget with three gate seeds each (the same machine, 1.4 hours).
All 16 claim a `d` of 36 or more.

- The python RIS seed refuted none of the 48 runs, in about 240 s each.
- RIS-fast refuted 7 of the 48, and 10 of the 16 documents on none of its
  three seeds, in 332 to 1,854 s per run. RIS-fast caught these 16 at least
  once at the time, so most of those catches depended on the seed.
- The search refuted the same 16 on 34 of its 80 runs.
- Per pass over the 132, that makes RIS-fast after one seed of the search
  worth 0.93 documents in expectation, and a second seed of the search 2.32
  (for each document, the first seed's miss rate times the other stage's
  catch rate).
- One document, `429-56-59` at 6449d5e64a (claiming 48), was refuted by
  RIS-fast on one seed of three and by no seed of the search.

What this set cannot show: it is biased towards RIS, since a document is in
it because RIS caught it, and it holds no document under 209 qubits, none
claiming less than 12, and no stabilizer code. RIS-fast was not re-run on the
116 documents every seed of the search catches. It does not stop at its first
find, so the records do not say how many trials a catch needed, and a smaller
RIS-fast budget could not be scored: only keeping the pass or replacing it.

### What the python RIS seed caught where the battery still runs (2026-12-04)

Since the change above, the RIS battery runs only outside the claims the
search takes alone: stabilizer codes, CSS codes under 200 qubits, and CSS
claims of less than 12. `python_ris_outside_the_cut-2026-12-04.json` reads the
same logs for that region. It counts every `REFUTED` line of the gate, not
only the RIS ones, one row per head commit and file: 273 rows from the 404
logs that could still be read (63 of the 467 failed gate jobs had none). No
search was run for it. The 23 rows outside are listed with the stages that hit
and their weights; the 250 inside are counted by stage.

- CSS, outside: one row, refuted by the orbit fold (`192-6-20`). Neither the
  python seed nor RIS-fast refuted a CSS claim there in the three months.
- Stabilizer codes: 22 rows of 20 documents. RIS-fast made 21 of the
  refutations, after the python seed had missed. The python seed made one
  alone: `139-1-21` at 8e11b0960c, weight 19 against a claim of 21, where
  RIS-fast's last progress line reads 5,310,000 of 6,252,000 trials with
  nothing under 21.
- That witness has 8 Y among its 19 qubits. The python search scores Pauli
  weight; RIS-fast searches the symplectic doubling by Hamming weight, where a
  Y counts twice, so it sees this operator at weight 27. In 17 of the 22 rows
  the witness weighs the claim or more in the doubling; RIS-fast found 16 of
  those because the lightest vector of a slice is re-scored by Pauli weight.
- Over the whole record, inside and outside, the python seed refuted 73 CSS
  documents in 74 rows (209 to 684 qubits), and RIS-fast refuted the document
  in every one of those rows.

This is what the gate's battery rests on for a CSS code with the accelerator
built: RIS-fast with no python seed, and on a standard claim RIS-fast at the
python seed's own trial target (the comment above `_fast_ris_alone` in
`verify/gate_changed.py`). What the record cannot show: RIS-fast ran in every
row where a RIS search refuted anything, so it holds no refutation of a
standard claim, and the standard pass is a like-for-like replacement, not a
measured one. A claim that `submit`'s own search already lowered never reaches
the gate, so the rows are what was left after that search. The logs before
2026-09-05 had expired.

### How many RIS-fast trials a CSS claim under 12 needs at 200 qubits or more (2026-12-07)

Where the battery still runs on a CSS code, a frontier claim got RIS-fast at
its deep target whatever it claimed: 7.35 to 8 million trials per side at 200
qubits or more. In one pull-request run (`342-144-4`, a claim of 4) the pass's
progress line reads 4,110,000 of 8,000,000 trials after 309 s.
`ris_fast_low_d_target-2026-12-07.json` asks how many of those trials a claim
under 12 needs, over the 727 CSS entries on the board at 200 qubits or more
that claim 2 to 11 (200 to 1,000 qubits; 446 are records of their cell).

- Measured. The accelerator was run with the gate's settings (pair depth 8,
  four threads) on three seeds per entry, in slices of 16, 16, 32, 64 and so
  on, until a slice proposed a logical of the claimed weight that the python
  stack validated. Every seed did so within 16,384 trials, 720 entries within
  1,024 on every seed, and 666 within the first 16. The slowest is
  `576-296-10` (16,384, 1,024 and 16,384). A logical of weight d is what
  refutes a claim of d + 1 on the same code, so this is the cost of catching
  an over-claim by one where such logicals are as common as they are on these
  codes.
- Modelled. A single codeword of weight w is a reduced row of one RIS trial
  with probability w C(n - w, r - 1) / C(n, r), for a kernel of dimension r.
  The trials that miss one such codeword under the claim with probability 1
  in 1,000, at the worst weight and in the larger kernel, are at most 121,411
  on any of the 727 (`663-351-10`) and under 10,000 on 706. The entries that
  ask for the most are high-rate codes claiming 10 or 11. The model ignores
  the pair candidates the accelerator also scores.
- History. Of 404 distance revisions read from commit subjects on main, one
  lies in this region by qubits and old claim: `355-144-7` to 6, a stabilizer
  code, by the orbit fold. None is a CSS entry.

The gate's target for a deep CSS claim in this region is now 250,000 trials
per side, about twice the model's maximum, and the model's own figure where
that is more (`_fast_target` and the comment above `FAST_LOW_D_TRIALS` in
`verify/gate_changed.py`). On these 727 entries that is 250,000 for every
one, 3.1% of the trials the deep target summed to. The record lists the 31
entries where a seed took more than 256 trials or the model asks for more
than 10,000, and counts the rest.

What the record cannot show. It holds no over-claim in this region that RIS
caught at any depth, so the measurement is of logicals that are there, on
codes whose claims have stood. A logical under a claim that the search
reaches less often than the model says would have had up to 8 million trials
and now has 250,000. The model assumes the information set is a uniform
random set of columns; it was compared with the measurement on the slowest
entries, where the two agree in order of magnitude, and not otherwise tested.
CSS codes under 200 qubits were not measured, and their target is unchanged.
The timing is one progress line of one run.

## The advisory emlint job

`emlint_advisory.py` is what `.github/workflows/emlint-advisory.yml` runs on a
pull request that touches `circuits/`: `emlint check --circuit` on each changed
circuit and `emlint verify-witness` on each `d_circ` witness of a changed entry
(issue #17713). It reports in the job summary and as annotations, never fails
the run, and no verdict reads it. To run it on local commits:

```
python3 -m venv <venv>
<venv>/bin/pip install --require-hashes --only-binary :all: -r research/audits/emlint-requirements.txt
<venv>/bin/python research/audits/emlint_advisory.py --emlint <venv>/bin/emlint --base "$(git merge-base origin/main HEAD)"
```
