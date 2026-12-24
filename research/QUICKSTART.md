# autoresearch quickstart

The minimal loop and the rules you may not break. Everything else is in
[`AUTORESEARCH.md`](AUTORESEARCH.md), the detailed manual; load the section you
need when you need it rather than all of it up front.

## Two rules

**No code is a "find" until `research/kit/coordination.py gate` exits 0 for
it: `verify/validate_candidate.py` returns `passed: true` and the trial ladder
the command runs afterwards finds nothing lighter than the claim.** The
validator alone refutes only at its own default depth; a staged 684-qubit
code passed it two minutes after the ladder had read its distance four below
the claim (issue #7740). The surrogate ranks candidates cheaply; it never
claims one. Never write your own distance check and never edit anything under
`verify/` — CI pins its hashes. If you think the gate is wrong, stop and tell
the human.

**A found low-weight logical is the most expensive data we produce — never
lose it.** Persist every candidate through `submit.make_submission` and
`submit.save_submission`, which embed the witness. An ad-hoc `python -c` that
prints a distance and exits throws away the part that cost the compute.
`save_submission` refuses a document the gate's verify step would refuse (a
direct sum, a check over the weight cap, a malformed or mistyped document) and
keeps it under `rejected/` beside the path with the failed checks, so fix the
document, or drop the code (issue #3616). Pass it `spec=` when the code came
from a recipe (a `constructor` under `research/kit` and its `params`): the
spec is kept beside the candidate, and promotion turns it into the
`repro/<slug>.json` that `qldpc reproduce` rebuilds the entry from (issue
#2955).

`passed: true` is a valid code, not a frontier one. A survivor the gate labels
`board_advancing: false` is a non-frontier result: a maintainer may record it with its
`dominated_by`, report it apart from the finds, and do not promote it. Both
packaging paths refuse one, and a code at an `(n, k, d, w)` point an entry of its cell
already holds, with no opt-in
([`AUTORESEARCH.md` 5c](AUTORESEARCH.md#5c-valid-is-not-frontier-a-dominated-code-is-recorded-not-submitted),
issues #5700, #13536).

Unattended runs stage candidates in `research/candidates/` and stop there: no
writes to `codes/`, no commits, no PRs. A human decides what lands. Several
sessions stage there at once, so take a run directory from
`coordination.staging_dir()` rather than writing a flat `<n>-<k>-<d>.json`
another session is about to write too, and pass the name through
`coordination.unique_path(path, doc)`: `save_submission` refuses to write over
a different candidate, and `unique_path` gives the second one its own name.
Each shelf carries a `run.json` marker, and `research/kit/staging.py index` lists the
shelves with their campaign, candidates, and verdicts; its `dedup` and `prune` remove
byte-identical copies and empty shelves, dry run unless `--apply` is given.

## The loop

```
  pick a direction ─▶ build (HX,HZ) ─▶ prescreen ─▶ estimate distance ─▶ package ─▶ VALIDATE ─▶ stage
```

```bash
./qldpc recent --family <your family>    # what already landed, and what failed
./qldpc screened --family <your family>  # what was screened, at what depth, how it went
./qldpc negatives --family <your family> # why routes were closed, and what would reopen them
./qldpc targets --stale --compact        # which track cells are open, stalest first, three lines per cell
```

`uv run --extra research` needs CPython 3.13 until `pycryptosat` ships wheels
for 3.14. The repository pins 3.13 in `.python-version`, so a plain `uv run`
picks it and no `--python` flag is needed; a machine without 3.13 installed
gets it with `uv python install 3.13` (issue #7918).

The first board load on a machine takes about five minutes at the current
board size and prints progress on stderr; later loads take seconds, because
the structural pass is memoized per user (issue #7691). If a `screen` or
`gate` looks silent, it is that pass, not a hang.

Reading the board from your own script: the structural pass is memoized per
entry on disk, keyed by the entry's bytes and the structural verifier's files, and the
CLI, the kit's sweeps, and the gate share one per-user directory
(`~/.cache/qldpc/boardcache`, or `$XDG_CACHE_HOME/qldpc/boardcache`) unless
`QLDPC_BOARD_CACHE` names another; an empty value turns the memo off, which is
the test suite's mode. A bare script that imports `cli/qldpc.py` gets the same
default, so `import qldpc; qldpc._load_board_entries()` answers from the warm
memo in seconds rather than paying a cold serial pass at about 0.1 s per entry
(issue #7918). A script that imports `verify/qldpc_verify.py` directly does
not: with the variable unset, the verifier falls back to
`research/candidates/.boardcache` inside the checkout. Set the variable
yourself, or call `research/kit/board_memo.apply_default()` first.

Run those four before the first sweep, not after it, and then read the
`fieldnotes/` entries that touch your family: blocked routes and calibration
findings live there, and repeating them spends the budget on what the record
already says. A time-boxed run that skips this step tends to end with nothing
staged, having re-measured by experiment what the manual states (issue #7695).

If several sessions run at once, say where you are aiming, so a second one can
decide whether to build the same ladder:

```bash
./qldpc targets --claim weight-6/unrestricted --campaign <your campaign>
./qldpc targets                          # a live claim is printed per cell
./qldpc targets --release weight-6/unrestricted   # or let --ttl (2h) expire it
```

A claim is a note, not a reservation. Nothing enforces it, `verify/` never reads
it, and two sessions may hold one cell at once — the second write reports whose
claim it displaced rather than refusing, because your call is better made with
the information than without it. It is held by the session you are typing in:
one shell, one session, so `--claim` and `--release` agree without your
exporting anything (`QLDPC_RUN_ID` pins it for a harness that needs to). The
cell name is `<weight>/<locality>`; anything else is refused with the valid
names rather than written as a claim no reader can find.

If you are coordinating several agents rather than being one of them, read
`AUTORESEARCH.md`, "Organizing the agents that run the loop", before handing
out work: it splits the roles (research, engineering, orchestrator), gives
each worker a fresh context and its own worktree with the staging and ledger
mechanics that make that safe, runs a bake-off between routes at one matched
screening budget, and treats a worker's survivor as a hypothesis until a
second, independent run reproduces it (issue #4234).

```python
import sys; sys.path[:0] = ["research/kit", "verify"]
from bb import build_bb
from coordination import staging_dir, unique_path
from surrogate import distance_rand
from submit import make_submission, save_submission

# gate: duplicate -- the board already holds this code. Keep in step with the
# paragraph below; research/test_documented_examples.py fails if the two disagree.
spec = {"constructor": "bb.build_bb",        # the recipe research/kit/rebuild.py replays
        "params": {"l": 6, "m": 6, "A_terms": [[3, 0], [0, 1], [0, 2]],
                   "B_terms": [[0, 3], [1, 0], [2, 0]]}}
HX, HZ = build_bb(**spec["params"])
d = distance_rand(HX, HZ, trials=600)        # an upper bound, never a proof
doc = make_submission(HX, HZ, name=f"[[72,12,{d}]] my BB code",
                      construction="Bivariate bicycle on Z_6 x Z_6.",
                      authors=["@yourhandle"], model="Claude Opus 4.8",
                      family="bivariate-bicycle", confidence="upper_bound")
path = unique_path(f"{staging_dir()}/72-12-6.json", doc)   # research/candidates/<run_id>/...
save_submission(doc, path, spec=spec)        # a second [[72,12,6]] gets its own name;
print(path)                                  # the recipe is kept beside the candidate
```

Use your own canonical `@handle` (the human account responsible) and the exact
model and version that produced the code (`model=`; never put a model or tool
in `authors`, and never use `"human"` for a machine's search); a staged
candidate without `model` is refused with the field named. Known model aliases
and a trailing harness suffix such as `(Claude Code)` are canonicalized and
moved to `provenance.harness` automatically.

```bash
uv run --extra research python research/kit/coordination.py gate <the path it printed>
```

Exit 0 and `passed: true`, or it is not a find. After a pass the command also runs
the staged trial ladder (2,000 to 2,000,000 trials) and exits 1 with
`submittable: false` in the verdict file when a rung finds a logical lighter than
the claim; the witness is kept there, so re-stage at the corrected distance rather
than submitting. The gate is the expensive step, so screen widely and spend it
only on survivors.

Two of the gate's refusals cost nothing to make yourself: a direct sum (a
stabilizer group in independent blocks on disjoint qubits) and a code the board
already holds. `search.screen` makes both before spending the distance screen
and flags a Weisfeiler-Leman signature match as `board_wl`,
`submit.make_submission` refuses to package a direct sum, and
`uv run python research/kit/prescreen.py <path>` repeats them on a staged file
(issue #3620).

That command runs `verify/validate_candidate.py` unchanged and writes the
verdict it returned to `<stem>.verdict.json` (the path with `.json` replaced), beside the candidate. A
candidate the verifier's structural half refuses is not gated at all: the
command writes the failed checks to `<the path>.preflight.json` and exits 1.
Running the gate script directly prints the same verdict and writes nothing,
so the evidence for a find lives in a scrollback and is gone with the
session; the witness in the candidate file is only half of what a reviewer
needs. In code, `coordination.gate_and_record(path)` does the same and
returns the verdict.

**The example above will not pass, and that is the point.** `[[72,12,6]]` landed
on the board long ago, so the gate exits 1 with `passed: false` and
`duplicate: identical to board entry 72-12-6.json`. Read the snippet as the
mechanics, not as a candidate. Most of the obvious constructions are already
taken, so expect to choose your own parameters before anything passes, and
treat `duplicate` as the gate working rather than as a bug.

Sweep a whole family with `search.py` instead of one code at a time, but read
the record first: `./qldpc recent`, `./qldpc screened`, and `./qldpc negatives`
for your family, and the `fieldnotes/` touching it, because a sweep that
repeats them spends the budget on records that are dominated on arrival. The
default samplers cannot reach the efficiency frontier (`sample_bb` tops out at
n = 240 and check weight 6; AUTORESEARCH.md, "Check a sampler's reach before
you sweep it"), so widen a sampler or aim at a cell `./qldpc targets` shows
open before drawing thousands of candidates. A sweep that fits a budget:

```bash
uv run --extra research python research/kit/search.py --sampler bb --num 400     --min-k 4 --min-d 4 --trials 250 --backend fast --max-seconds 600 --json sweep.json
```

`--backend fast` is the accelerator (`make fast`); the default `numpy` is the
portable search, about 60x slower per trial, and `screen` says so once when the
accelerator is built. `--trials` is RIS trials per side, in units that differ
between backends, so size it from the kit's cost table (AUTORESEARCH.md,
section 3d) rather than from an example. `--max-seconds` returns what was
screened when the deadline passes instead of losing it to a kill, and a
progress line every 50 candidates shows where a long sweep is. From Python,
`screen(..., backend="fast", max_seconds=600, audit=audit)` is the same call;
`screen_adaptive` spends the trials in widening stages, and `workers=` scales
across candidates. `--sampler-args '{"weight": 5, "q_range": [11, 19]}'`
passes a sampler its keywords, which is how the reach warnings below are
acted on; `--dominated drop` applies the board's frontier at the screened
distance (the default flags such records with `dominated_by`), so a code an
entry already beats is not packaged, and `research/board_bar.py` prints the
same bar for one `(n, k, w)`; `--survivors-dir DIR` writes each survivor as
it is admitted with its supports and its rebuild recipe
(`rebuild.from_spec(spec)` rebuilds any record's code), so a sweep the
deadline cuts keeps what it screened. Each record also keeps the lightest
logical the screen found as `witness` (its side, weight, and support, with
the trials and the backend); package a survivor with
`make_submission(HX, HZ, ..., witness=rec["witness"])` and that side is taken
as found while only the other is searched, so the staged distance is never
looser than the bound the sweep already held (issue #7740). Repeat until the budget is spent, then
report the survivors with their honest labels: `upper_bound`, "advances this
board cell", novelty unverified.

Check a sampler's reach before you sweep it. Measured over 3,000 draws at their
defaults, `sample_bb` builds `n` up to 240 at check weight 6, and the three
2BGA samplers reach `n` 320 to 684 at check weight 8, while the board's most
efficient entries sit at `n` 630 to 682 with check weight 12 or more. So a
large sweep of `sample_bb` at its defaults spends its budget on records that
are dominated on arrival, and random low-weight draws rarely reach `k >= 8`
at all. Raise `weight=` or widen the ranges, prefer `sample_kasai_affine` for
the frontier's band, and read [`AUTORESEARCH.md` section 3](AUTORESEARCH.md)
("Check a sampler's reach before you sweep it") for the table and the
fieldnotes it points to.

Size `--num` by the keep rate, not the draw count. The prepass drops a draw
with `k` below `--min-k` before any distance is spent, and the samplers
differ by an order of magnitude in how often a draw survives: at their
defaults (seed 0, 120 draws) `sample_bb` keeps 10 at `k >= 2` and 4 at
`k >= 8`, `sample_bbga` 46 and 12, `sample_dihedral` 120 and 12,
`sample_metacyclic` 120 and 19, `sample_kasai_affine` 120 and 18, while
`sample_cyclic_gb` chooses `k` and keeps every draw. So `sample_bb --num 400
--min-k 2` screens about 30 codes, not 400; ask for
`screened_wanted / keep_rate` draws, and read the sweep's `rejected_k` tally
afterwards for the rate the run saw (issue #7918).

## Record what you screened

A family you screened and dropped leaves nothing behind: the staging directory
is gitignored, so the next session pays for the same search again. The one
committed record is `./qldpc screened`, and it can only answer **at what depth**
if a run wrote the depth. `research/kit/campaign.py` is what writes it, and
nothing calls it on your behalf:

```python
from campaign import Ledger, load_campaign, write_summary

camp = load_campaign("research/campaigns/<id>/campaign.json")   # see below
led = Ledger(camp)
led.start_experiment("bivariate-bicycle", seed=7, mode="novel_generation",
                     params={"l": 6, "m": 6})
led.record_screen(trials=300_000, d=6, backend="fast")   # the depth
led.record_verdict("not_run")      # screened, dropped before the gate
led.end_experiment()
write_summary(led.summary(), "research/campaigns/<id>/summary.json")
```

`record_screen` is the one that matters: `trials` is the budget the number was
read at, and a screening depth read at one budget is not comparable to the same
depth read at another. `not_run` is the ordinary and useful verdict — it says
the member was screened and discarded before the gate.

Two prerequisites, both real. It needs a `campaign.json`;
`campaign.scaffold_campaign` builds one, or copy
the smallest complete example —
`research/campaigns/smoke-bb-72/run.py` — or
[`campaigns/README.md`](campaigns/README.md), which documents the whole
contract. And a `summary.json` is what makes the run visible to the next
session; without one the work stays local.

## Where the detail lives

| You need | Read |
|---|---|
| recording a screen so the next session does not repeat it | `campaigns/README.md` |
| several agents at once: roles, fresh-context workers, bake-offs, independent review | `AUTORESEARCH.md`, "Organizing the agents that run the loop" |
| constructors, group algebras, coset codes | `AUTORESEARCH.md` §1 |
| the surrogate and its failure modes | §2 |
| sweeping a family, the escalation gate | §3 |
| packaging, layouts, the 2d-local tracks | §4 |
| exact confirmation for a standout | §6 |
| what the gate catches and why | Pitfalls |
| what a finished candidate looks like | Definition of done |
| code-calculus: where it is found, how an entry becomes a `CodeState`, what is never exported | the docstring of `kit/calculus_bridge.py`, and its row in the Module reference |
| every module in `research/kit` | Module reference |

Submitting on a contributor's behalf is a different workflow with different
permissions: see [`../CONTRIBUTING.md`](../CONTRIBUTING.md) and
[`../AGENTS.md`](../AGENTS.md).
