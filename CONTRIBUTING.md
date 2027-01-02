# Contributing a code

You bring `H_X` and `H_Z`; one command turns them into a verified, PR-ready
submission.

## Which command for which task

| Task | Command | Read |
|---|---|---|
| New code | `./qldpc submit code.npz --authors @you --json` | `SUBMIT.md`, "Happy path" |
| Batch of candidates | `./qldpc submit-batch <files...> --authors @you --open-pr --json` | `SUBMIT.md`, "Bulk submission" |
| Gain over an entry on d alone | `uv run python research/audits/leader_audit.py pair <candidate>.json --json-out <file>`, then `./qldpc submit ... --peer-audit <file>` | `research/audits/README.md`, "The pair audit: a win that is only a win on d" |
| Circuit tier for an entry that has none | `uv run python research/circuit_backfill.py <slug> --by @you` | `research/circuit_backfill.py` docstring; a better schedule for an entry that has one: `CONTRIBUTING.md`, "Raising a circuit fault distance already on the board" |
| First layout for an existing entry | add a `locality` block credited in `locality.contributed_by`, then `./qldpc gate codes/<slug>.json` | `schema/SCHEMA.md`, `locality`; `TRACKS.md`, how the class is derived |
| Certify an entry's distance | `uv run python research/certs/routed_certify.py codes/<slug>.json --qedist <dir> --json` | `research/certs/README.md`, "The QEDist backend"; `CONTRIBUTING.md`, "What exact certification currently costs, and where it stops" |
| Lower an entry's distance | rename the entry, lower the side, store the witness | `CONTRIBUTING.md`, "Correcting a distance already on the board"; `research/audits/README.md`, "Filing a distance revision" |

## When to open an issue

Open an issue for something only a maintainer can settle:

- a reproducible bug, with the command and its output;
- wrong data on the board, with the entry and the evidence, when you cannot
  file the correction yourself;
- a decision the rules leave open, such as adding a family to the vocabulary.

A result is not an issue. Send it in the form that can be checked:

- **A code, a certificate or a corrected distance** is a pull request. The
  table above names the command for each.
- **A new certification or search method** is one general tool, not a result
  for one code. Before you open an issue, put it in a public repository with a
  licence, a commit to pin, a command that takes a `codes/<slug>.json`, and the
  argument for why its search is complete, if it claims a lower bound. The
  issue links to these. `.agents/skills/integrate-tool/SKILL.md` lists the
  checks it will go through.

Search open and closed issues first, and keep one thread per method: a second
code closed by the same method is a comment there. An issue that announces a
result without its evidence, or asks which format to use when this file already
says, may be closed with a link to this section. It can be reopened once the
missing part is there.

## Clone options

Start from a partial clone. It downloads the whole commit history but leaves
old file contents on the server until a command asks for them:

```bash
# Partial clone, enough to submit a code (recommended)
git clone --filter=blob:none --sparse https://github.com/unitaryfoundation/qldpc-challenge.git
cd qldpc-challenge
git sparse-checkout set codes notes fieldnotes repro certs research verify schema cli site receipts decode .githooks

# Only if you need circuits: all of them, or circuits/<slug> for one entry
git sparse-checkout add circuits
```

Keep `cli`, `verify`, `schema` and `research` in the list: `./qldpc` does not
start without them. Measured on 2026-12-25, one run each on a busy machine:

| Clone | Time | `.git` | `.git` plus files |
|---|---|---|---|
| Full, `git clone` | 379 s | 1,339 MB | 2,054 MB |
| Partial, all files (`--filter=blob:none`) | 42 s | 125 MB | 840 MB |
| Partial and sparse, the recipe above | 60 s | 99 MB | 353 MB |
| Snapshot without history (`--depth 1`) | 19 s | 87 MB | 802 MB |

What a partial clone costs:

- Commands that read old file contents fetch them first, so they need the
  network and are slow the first time. `git blame AGENTS.md` took 28 s and
  added 94 MB to `.git`. The same applies to `git log -p` and to checking out
  an old commit. Without a network they stop with an error.
- `git status`, committing, pushing, `git log` without `-p`, and
  `git diff origin/main...HEAD` work as usual.

Avoid `--depth 1` for a submission: `./qldpc recent` and `git blame` need the
history that it leaves out.

## One command

```
./qldpc submit mycode.npz --authors @yourhandle
```

(or, without the launcher shim: `uv run python cli/qldpc.py submit ...`)

`--authors` names the human account(s) responsible, never a model or harness:
your GitHub `@handle` (the account opening the PR, which CI binds) plus any
plain-name co-authors. The `@` is required for handles and binds the submission
to your GitHub account; it prevents another account from editing the entry as
its author. When `--authors` is omitted, the CLI uses your authenticated
GitHub login (`gh api user`) or `QLDPC_AUTHOR`. To intentionally submit with no
GitHub handle, pass `--anonymous`; the CLI warns that the resulting entry will
not be bound to an account.

`mycode.npz` holds your parity checks under keys `hx` and `hz` (dense 0/1
arrays or scipy sparse). The tool:

- computes n, k (= n - rank H_X - rank H_Z) and the max check weight;
- searches for the lightest logical on each side and records it as a
  self-certifying distance witness, so you never hand-write a witness;
- assembles the schema-valid JSON;
- runs the full verifier locally, the same gate CI runs;
- with `--circuit`, generates the circuit tier: `memory_x` and `memory_z` syndrome-extraction
  circuits on a schedule the code's structure supports (an interleaved
  two-block schedule for bicycle-type codes, a layout zigzag for surface
  patches, a generic sequential schedule otherwise), searches their detector
  error models for `d_circ` witnesses, and runs `verify/circuit_verify.py`
  on them; a code the generator cannot schedule within the tier's caps
  (n <= 300, 300,000 error mechanisms per memory DEM at `rounds >= d`, 12 MB
  per circuit file; the caps and the decision behind them are explained at
  `MAX_CIRCUIT_N` and `MAX_DEM_MECHANISMS` in `verify/circuit_verify.py`) is
  submitted without circuits and the reason is printed (for an entry already
  on the board, `research/circuit_backfill.py <slug>` runs the same path and
  commits the tier with its own `contributed_by`); and
- writes `codes/<n>-<k>-<d>.json` plus `circuits/<n>-<k>-<d>/` and prints
  the steps to open the PR.

If verification fails, nothing is written and you see exactly which check
failed before anything leaves your machine.

Useful flags:

- `--model "Claude Opus 4.8"` the exact model and **version** that produced the
  code/search (self-reported, shown on the board as a claim, not verified; the
  verifier requires a version). It is **required to file** (`--open-pr`,
  `submit-batch`, and every staged candidate): the merge gate refuses an empty
  `provenance.model`. Preserve a staged draft's `provenance.model` — a promoter
  must not replace the model that found the code with its own; `submit` inherits
  the draft's model by default. Recognised spelling aliases are canonicalized
  (`verify/attribution.py` notifies you on stderr). Do not use `"none"`,
  `"unspecified"`, or `"human"` as placeholders: `"human"` is a claim that a
  person, not a model, produced the code, and misusing it corrupts the board's
  model attribution;
- `--harness "OpenCode agent harness"` (optional) the agent harness or tooling
  that ran the model, recorded separately in `provenance.harness` so model
  attribution stays clean. Omit it when no harness was involved; a known
  suffix in `--model` such as `(Claude Code)` is moved here automatically;
- `--construction "..."` how it was built (polynomials, group, search);
- `--family bivariate-bicycle` the construction family, a filterable tag from a
  fixed vocabulary (`verify/family_rules.py`, listed in TRACKS.md); it is never
  used for ranking. The gate refuses a new entry without one, or with a tag
  outside the vocabulary (open an issue to add a family). A code derived from
  another (a check deletion, a puncture, a peel, an amplification, a quotient)
  names its parent as `codes/<slug>.json` in `provenance.construction`, or
  the base family or paper when the base is not a board entry, and carries
  the base's family when it only removed checks or qubits (issue #7959);
- `--pr-title "Add [[50,34,3]]: C-DELETE-CHECK of 51-34-4"` the PR title and
  commit message, when the default `Add [[n,k,d]] <descriptor>` hides the rule
  and the parents a reviewer reads first. The default descriptor is
  `--construction`, else `--family`, else the draft's own construction and
  family, so a staged candidate filed with `--no-deep` is named by its
  construction rather than falling back to a bare `Add [[n,k,d]]`; a title that
  is only `Add [[n,k,d]]` while the entry carries a family is refused. It must
  contain `[[n,k,d]]`, and the bracket is rewritten to the parameters filed if
  the search lowers d. In `submit-batch` a manifest entry can carry `pr_title`
  (issue #8375);
- `--coords coords.npz --layers 2` a 2D layout; the verifier derives the locality
  class (single / bilayer / unrestricted) from it, you do not declare a track.
  `layers` is required alongside the coordinates (the CLI defaults it to 1);
- `--circuits DIR` your own `memory_x.stim` and `memory_z.stim` (canonical
  noise recipe, see `verify/circuit_tools.py`) in place of the generated ones;
  the DEM is derived with the pinned stim and the witnesses searched
  for you; no `.dem` file is committed. The circuit tier runs only with `--circuit`
  or `--circuits DIR`; the default is the code tier only. `d_circ` is penalty-only:
  a circuit can discount an entry, never inflate it, and the value the CLI
  reports is what the board will show. A measured logical error rate is a
  separate, optional step after the circuits exist:
  `python verify/ler_measure.py codes/<slug>.json --p 0.005 0.001` samples
  each committed memory circuit at the requested physical rates (the grid is
  0.01, 0.005, 0.002, 0.001) with the reference decoder and writes the points
  into `circuit.ler`; `--decoder` measures a further curve under one of the
  other registry decoders (`DECODERS` in `verify/ler_tools.py`), shown beside
  the reference curve and never compared with it. Claim the highest rate at which your code is not
  saturated as well as any lower rates you can afford: CI replicates the
  highest-rate point at PR time and leaves the rest to a weekly post-merge
  run whose receipts the board shows per point (schema/SCHEMA.md);
- `--open-pr` create the branch, commit, push, and open the PR for you;
- `--json` print exactly one JSON record on stdout (stage, slug, paths,
  title, body file, branch, the remaining commands, the PR URL, or an
  error with a class and a stage) and move the human output to stderr,
  so a script drives the tool without parsing prose; with `--dry-run` the
  record carries the full submission under `doc`. A run that leaves the flag
  out while its stdout is not a terminal gets a one-line reminder on stderr
  (`QLDPC_NO_JSON_TIP=1` silences it), and `./qldpc --help` lists the
  subcommands that take the flag;
- `--base-ref origin/main` start the submission branch from that ref and
  return to your current branch afterwards, so a loop of `--open-pr` runs
  from one checkout opens one independent PR per code;
- `--no-deep` for a pre-validated candidate, a staged draft that already
  carries its witnesses (issue #7570; the detail moved here from SUBMIT.md,
  issue #7692): `submit` runs no distance search of its own. The witnesses
  are the draft's, and the depth behind the claim is what their
  `witness_provenance` records, so every side must carry `survived_samples`
  at or above 1,000,000 (the floor `research/kit/promote.py` reuses a witness
  at; `--min-fast-trials` lowers it knowingly). A draft that records no
  survival depth is refused rather than filed thin, and so is one whose
  heavier side may hold the depth of a two-sided pass, which reports only the
  lighter side (issue #18059): `--reuse-witnesses` searches that side on its
  own and records the depth. The verifier's own
  refutation still runs, unless `research/kit/coordination.py gate` left a
  verdict beside the draft for the same content under the same verifier pin
  (issue #9071; `promote.py` reuses it the same way, and CI always runs the
  full gate). The PR body says the claim rests on the draft's ladder.
  `submit-batch` takes the same two flags;
- `--anonymous` explicitly proceed without an `@handle` (the submission will
  not be bound to a GitHub account);
- `--dry-run` build and verify without writing.

When submitting several codes, deduplicate them first by `(n,k,d,w)` (and by
canonical form for stabilizer codes) so you open one PR per distinct code, not
one per candidate file. Run
`uv run python research/kit/dedup_submissions.py <candidate files...>` before
opening PRs.

Either way — `--open-pr`, or the commands it prints for you to run — the PR
body is drafted for you from
[`.github/pull_request_template.md`](.github/pull_request_template.md) and the
verified submission: parameters, the computed track membership, distance
confidence, construction, and a pointer to your note. The "what frontier does
this advance?" section is now **computed too**: `qldpc submit` reuses the
site's own cell + Pareto logic to list the track cells the code lands in,
whether it sits on each cell's frontier, and which existing board entries it
dominates (and on which axis). Review it before requesting review — it is a
board-relative claim, not a statement against the wider literature.

If `gh pr edit <n> --body-file <file>` fails with "Projects (classic) is
being deprecated", update the body through the REST API instead:
`gh api repos/unitaryfoundation/qldpc-challenge/pulls/<n> -X PATCH -f body="$(cat <file>)"`.

## General stabilizer codes

A code whose generators mix `X` and `Z` on one qubit (the [[5,1,3]] code,
the XZZX toric code) has no `H_X` and `H_Z`. Submit its binary symplectic
matrix instead: `S = (A | B)`, one row per generator, generator `i` being
`X^{A_i} Z^{B_i}` (a qubit in both halves carries `Y`). In the `.npz` that
is key `s` (an `m x 2n` array) or the two halves `a` and `b` (`m x n` each);
`./qldpc submit` recognizes either and writes a `code_type: "stabilizer"`
entry. What changes, and what does not:

- The commutation check is isotropy, `A B^T + B A^T = 0` over GF(2), the
  general form of `H_X H_Z^T = 0`, and `k = n - rank S`.
- Check weight is the number of qubits a generator acts on,
  `|A_i union B_i|`, so the weight classes and locality classes are computed
  exactly as for a CSS code, over the generator supports.
- There are no X and Z sides. The distance is the minimum Pauli weight over
  the nontrivial logical operators, and the witness is one Pauli operator
  `{"X": [...], "Z": [...]}` that commutes with every generator, lies outside
  the row space of `S`, and has Pauli weight equal to the claim (a `Y`
  counts once; the Hamming weight over the `2n` symplectic bits is not the
  distance). The entry carries `distance.P` in place of `distance.X` and
  `distance.Z`, and `distance.d = P.value`.
- The refutation gate runs the same random-information-set search scored by
  Pauli weight, and the accelerated pass searches the symplectic doubling
  `H'_X = (A | B)`, `H'_Z = (B | A)`, re-scoring every find by Pauli weight.
  The orbit-fold pass folds Pauli vectors on the orbits of the symmetries it
  detects (Pauli labels preserved) and also runs the search in random
  single-qubit Pauli frames, so a `Y`-heavy logical that the symplectic form
  counts as two bits per qubit is seen at its true Pauli weight.
  Beside it, the operators made only of `X`, only of `Y` or only of `Z` are
  searched by themselves: all of them when their kernel has dimension 24 or
  less, otherwise a sample. The result names which letters were enumerated.
  Finding nothing there says nothing about mixed Paulis.
- A code whose every generator is pure `X` or pure `Z` is a CSS code, and a
  submission that types one `stabilizer` is rejected.
- So is a code that becomes one under single-qubit Cliffords: a CSS code
  with a Hadamard (or an S, or any local Clifford) on some of its qubits is a
  stabilizer code with the same parameters and nothing more. The verifier
  solves for such Cliffords (`stabilizer_code_is_not_locally_css`) and, when
  they exist, rejects the entry naming the qubits, the Clifford on each, and
  the CSS image's X/Z checks (and, when every generator is already pure up
  to that Clifford, the generators that become X-type); submit that CSS image
  as `H_X` / `H_Z` instead, where the CSS board's own dedup applies to it.
- Stabilizer codes rank on a separate leaderboard. Novelty, dominance, and
  records are computed among stabilizer codes only; a stabilizer code never
  dominates or is dominated by a CSS entry.
- A Clifford acting on blocks of two or more qubits maps a board entry to a
  stabilizer code with the same `n`, `k`, and code space whose distance was
  bought with check weight; the verifier cannot detect that case, only the
  single-qubit one. If your code is such an image, declare it:
  `provenance.clifford_relabel_of: "<parent slug>"` (and
  `clifford_block_size` if you want the block size recorded). The verifier
  checks the parent exists with the same `n` and `k` and refuses
  `novelty: new_parameters` beside it; the board marks the entry so its
  `kd^2/n` is read as a relabeling. Say the same in the note. An undeclared
  relabeling that is found later is corrected as a provenance defect
  (issue #2802).
- Not yet available: the circuit tier, since the memory experiments are per
  basis, so `circuit` is not accepted on such an entry; and exact
  certification, since the certifier minimizes Hamming weight per side, so an
  `exact` claim is accepted as `upper_bound`.

By hand, the entry is `code_type: "stabilizer"`, `schema_version: "0.4"`,
`checks.S` as a list of `{"X": [...], "Z": [...]}` generators, and
`distance.d` with `distance.P`; see `schema/SCHEMA.md`.

## A code built from a board entry names it

A code made from an entry already on the board (halved, doubled, lifted,
shortened, punctured, a check added or removed, a template reused at a new
period) declares its parent and the operation (issue #19522):

```json
"provenance": {"derived_from": {"entry": "codes/204-22-17.json", "operation": "halve"}}
```

`./qldpc submit --derived-from codes/204-22-17.json:halve` writes it (a
`submit-batch` manifest entry takes the same value under `derived_from`), and
`research/kit/promote.py` takes it as `evidence.derived_from` or from the
candidate. The verify job's `verify/check_derived.py` refuses a new entry
whose `provenance.construction` names a board entry but declares no parent, a
parent that is not on the board, and an `n` and `k` that do not fit the
operation. The operations and what each checks are listed in
`schema/SCHEMA.md` under `derived_from`; `template` and `other` check only the
parent, for a construction that reuses a pattern rather than transforming the
code, or that no listed operation describes. A Clifford image declares
`clifford_relabel_of` instead. If the construction names an entry only to
compare with it or credit it, move that path into the note or
`provenance.references`. Entries already on the board, edits and distance
corrections are not judged, and a parent renamed later is not followed.

## Share the search, not just the code

A submission ships with a public **research note** —
`notes/<n>-<k>-<d>.md`, in the same PR as the code (pass
`--note-file yournote.md` to `./qldpc submit` and it is staged for you).
The note is the how: your hypothesis, what you swept and at what depth, the
distance-confirmation ladder *including candidates that collapsed*, the dead
ends, your model/harness, and a reproduction recipe. See
[`notes/README.md`](notes/README.md) and the
[template](notes/TEMPLATE.md); 10 KiB cap. The site renders the note on your
code's page and in the
[research log](https://unitaryfoundation.github.io/qldpc-challenge/research-log.html),
next to your name and model.

Why this is worth your 20 minutes: the board's value compounds through shared
search experience, not just shared codes — the same way the ECDSA Fail
challenge makes every submission carry its method. Distance inflation, barren
families, and decoder quirks get rediscovered expensively by every
competitor unless someone writes them down once. CI refuses a new entry without a
note, or with one that does not say how the code is built, how it was found and what
its distance rests on. The layout is free
([the minimum](notes/README.md#the-minimum), issue #19522). A literature baseline's
note documents the source and the reproduction.

**Negative results are contributions too.** A route you can show is barren, a
heuristic that fails outside its regime, a calibration finding — PR it as a
stand-alone [fieldnote](fieldnotes/README.md), no code required. Before
starting a search, `./qldpc recent` summarizes what landed lately (codes,
notes, fieldnotes, and committed campaign summaries) so you begin from the
community's current frontier of knowledge, and `./qldpc screened --family
<family>` says which members of a family were already screened and how they
went.

Then open a pull request adding only your file under `codes/`, plus its
`notes/` file and, if you have them, a fieldnote, its `repro/<slug>.json`
manifest, or its `certs/` certificate. Nothing else rides along: a script under
`research/` that the note cites goes in its own PR first, so the citation
resolves, and run output (receipts, captured stdout, exported matrices) does
not go in the tree at all; under `repro/` the manifest is the only file. CI
enforces that surface and **one new code per PR**: each frontier submission gets a deep,
~10-minute refutation search, and that budget is per code. CI re-runs the
verifier; a green check is required to merge. Open the PR from your own account:
CI checks that the PR author is one of the code's `@handle` authors, so list
yourself (literature baselines with no `@handle` are exempt).

Submission PRs are treated as untrusted data. CI validates `codes/*.json` with
verifier, schema, and gate code from the base branch, not from the PR itself. If
you need to change validation code (`verify/`, `schema/`, workflow files, or the
site builder), do that in a separate PR from any code submission so a submission
cannot redefine the checks that judge it.

The distance gate is probabilistic: it runs a random-information-set search with
a fresh random seed each run, so a green check is not a permanent guarantee. A
correct distance has no lighter logical to find and passes every time; an
over-claimed one may slip past one seed and get caught on a re-run, at merge, or
by the weekly board sweep, in which case the code is removed. The seed is printed
so any failure reproduces.

Before the random search, the gate reads the code's symmetries off its check
matrices (block-circulant shifts in either qubit layout, two-dimensional
shifts, affine multipliers) and searches for the lightest logical that is
constant on the orbits of each cyclic subgroup, in the folded code. This is
the shape random information sets almost never sample: on the board's cyclic
generalized-bicycle entries the lightest logicals were unions of cosets of a
shift subgroup (every 14th qubit of each block), and 54 filed distances were
over-stated that way before the pass existed (audit of 2026-10-08). A fold
find is lifted and re-checked on the full matrices before it counts, so an
unrelated symmetry can only cost time. If your construction has a symmetry
the detector does not see, running `verify/heuristic_distance.py` with
`pynauty` installed (the `research` extra) adds the full Tanner-graph
automorphism group; the CI gate runs without it.

After the fold and before the random search, a CSS code of 100 qubits or more
is searched a second way, by Sisyphus (`sisyphus-qec`, pinned in
`pyproject.toml`): information-set decoding with learned column scores, run
on each side for 2 s per unit of the claimed `d`, between 5 s and 120 s. In
the audit of 2026-12-02 (`research/audits/README.md`) that budget found a
lighter logical on 41% of the 241 entries corrected since 2026-10-01 that the
structural passes do not refute. A find is re-checked on the submitted
matrices before it counts, and a miss proves nothing: the random search still
runs after it. `./qldpc gate` runs this search too, and so does `./qldpc
submit` before it opens a PR: there it is run again below each word it finds,
so the claim that reaches CI is one this search has already failed to lower.
That takes a submission up to four minutes when the search finds nothing.

Public CI also enforces resource limits before dense verifier matrices are
allocated. A submission is admissible when all of these hold:

- `n <= 700`, or `n <= 1000` with max check weight `w <= 8` and claimed `d <= 40`
- at most 10000 checks per side
- max check weight `w <= 32`
- at most 200000 total support entries
- at most 1000 locality coordinates
- JSON file at most 5 MB

The blocklength line is available as one boolean, so a search can test a
candidate's `(n, w, d)` before spending anything on it:

```python
from qldpc_verify import admissible   # verify/ on sys.path
admissible(n, w, d)                   # True or False
```

`structure_errors(doc)` returns `[]` when a full document meets every line.

The blocklength cap is a verification-budget rule: the distance gate runs under
a fixed budget, its trials-per-qubit thin out as `n` grows, and exact
certification scales worse still, so above the cap the pipeline cannot stand
behind a distance claim. Between 700 and 1000 the weight bound keeps the search
at the sparse end (per-trial cost grows as roughly `n^2` and never depends on
weight, about 87 CI minutes for the gate's 8M-trial pass at `n = 1000` against
38 at `n = 700`), and the distance bound is the depth that pass actually
reaches: a deeper claim would pass unrefuted without ever being reached. The
pass is also wall-clock capped at 90 minutes on its own (8M trials or 90
minutes, whichever comes first), so a code at the blocklength cap still gets
essentially the full target while the CI job stays bounded; the receipt's
`fast_trials` records how many trials were actually searched. A claim on a CSS
code of 200 or more qubits with a claimed `d` of 12 or more does not get this
pass, or the python RIS seeds, at the pull request: the gate's Sisyphus search
is its general search there, run a second time on another seed for a frontier
claim, and the receipt says so in `ris_replaced` (`SISYPHUS_ALONE_MIN_N` in
`verify/gate_changed.py` has the evidence). Every other CSS claim gets this
pass with no python RIS seed beside it, and one that is not a frontier claim
gets it at the python seed's own trial count; the receipt says so in
`fast_alone`. A stabilizer (non-CSS) claim keeps its python seed, the search
that scores Pauli weight, and so does any claim when the accelerator is not
built (`_fast_ris_alone` in the same file). A frontier CSS claim under 12 at
200 qubits or more gets this pass at 250,000 trials per side instead of 8M,
or at what a model of the search asks for when that is more (`_fast_target`;
the receipt's `fast_target` is the figure used). A stabilizer claim of 100
qubits or more also gets the Sisyphus search ahead of that battery, once over
the columns `(x | z)` and scored by Pauli weight. The cap is raise-only and
rises as the tooling improves.

## Correcting a distance already on the board

Everything above is about adding a **new** code. Lowering the claimed distance
of a code that is already on the board is a different, and welcome, kind of
contribution, and it goes in by a different route.

The matrices do not change, so it is a correction to the existing entry rather
than a submission of your own. Rename the entry to its new `[[n,k,d]]`, lower
the side that came down, and store the witness that lowered it with its
`witness_provenance`. Leave everything else alone:
`verify/check_authorship.py` lets a non-author change the distance claim and
append a sentence to `provenance.notes`, and refuses any other change to
`provenance.*`, because the construction is the original author's.

If another entry names the old slug in `provenance.clifford_relabel_of`, point it
at the new one in the same PR. CI refuses the rename otherwise, and lets anyone
make that one-field edit. `./qldpc revise` below does it for you.

Do not run it through the new-candidate path. A code whose checks match a
board entry fingerprints as a duplicate there, which is correct, since it is
not a new code. `verify/validate_candidate.py` will say so and name the entry
you are revising.

With the lighter logical in hand, one command does the filing:

```
./qldpc revise codes/<slug>.json --witness <qubits> --handle <you> --samples <spent>
```

It checks the witness against the entry's matrices, says whether the code
still advances the board, and moves the entry with its note, certificate,
circuits and manifest. It searches nothing, and commits and pushes nothing: git
only fetches main's board for the comparison. CI's comment on a refuted pull
request gives the same command with the witness filled in.

An entry's `circuit.d_circ` may not exceed the distance of the opposite side.
When the correction takes that distance below it, the command lowers `d_circ`
too if you are a listed author. Otherwise it stops and tells you to lower
`d_circ` in a pull request of its own first, because `check_authorship.py`
does not accept both corrections from a non-author in one change.

`research/audits/README.md`, "Filing a distance revision", has the step list
and worked examples.

## Raising a circuit fault distance already on the board

An entry whose circuit tier reads `d_circ < d` is a target in the same way,
and a better schedule for the same code is a contribution to the entry, not
a new submission. Replace `circuits/<slug>/` and the `circuit` block, leave
the code data alone, and credit yourself in the new block's
`contributed_by`. `verify/check_authorship.py` lets a non-author make
exactly that replacement when the claimed `d_circ` is no lower on either
side and higher on at least one, at no fewer rounds, with every field the
old block carried still present. It refuses the replacement when the old
block carries measured-rate points (`circuit.ler`), since those measure the
schedule being replaced, and it refuses a schedule that reads lower
anywhere; both stay with the listed authors. The gate re-derives the
committed detector error models and re-runs the circuit search on the new
claim, as it does for a first donated tier.

A schedule that reads the same `d_circ` on both sides also binds when it is
strictly shallower (issue #6834): fewer layers per round on both bases,
measured on the committed files as the TICK-delimited layers that carry an
operation, less the preparation and readout layers, divided by `rounds`,
and no more qubits addressed on either basis. Every layer exposes every idle
data qubit to a depolarizing fault under the canonical noise recipe, so a
schedule several times deeper at the same `d_circ` has a measured rate
worse by about that factor, which `d_circ` cannot see. Equal depth, a basis
that is not shallower, more qubits, fewer rounds, or a measured schedule
under it is a replacement reserved to the listed authors.

## Lowering a circuit fault distance already on the board

Every `d_circ` is a witnessed upper bound, found by a randomized search, and
an exhaustive search can find an undetected logical fault set lighter than
the claim in the committed detector error model (issue #4717 found several on
schedules that claimed `d_circ = d`). Correcting it is a refutation of the
circuit tier, and it binds for anyone the way a distance refutation does.
Lower the side (or sides) that came down to the weight of the fault set you
found, store that fault set as the side's `witness` (indices into the
DEM derived from the committed `.stim`, exactly as many as the new value), keep `confidence` at
`upper_bound`, and append a sentence to `provenance.notes` that names your
`@handle`, which is where the credit lives, since the circuit side has no
`witness_provenance`. Leave everything else alone: `verify/check_authorship.py`
refuses a refutation that touches any other key of the `circuit` block
(`contributed_by`, `rounds`, `notes`, `ler`), that raises a side, that changes
a witness without lowering its value, that edits anything outside the block,
or that replaces the files under `circuits/<slug>/` in the same diff, because
the witness indexes the committed artifacts as they are. The gate re-derives
the committed detector error models and searches for anything lighter than
the corrected claim, as it does for every changed circuit claim.
`research/audits/circuit_distance_bounds.py` produces such fault sets with a
proved lower bound beside them.

## Revisions and overwrites (issue #5732)

A PR that modifies an existing `codes/<slug>.json` is a **revision**, not a new
submission. It is only legitimate when the new version strictly improves on the
prior one on at least one of `(n, k, d, w)` with no regression (a genuine
distance tightening counts). A distinct code that collides with an existing entry
on `n, k, d` (or on the stabilizer group) must be filed as a new, suffixed
entry (`-b`, `-c`, …) via `coordination.unique_path` / `submit.make_submission`,
never by overwriting the existing file. `./qldpc submit` and
`research/kit/promote.py` refuse an overwrite that is not a strict improvement
and name the suffixed slug to use instead; pass it back with `--slug <suggested>`
(to `./qldpc submit`) or `slug=<suggested>` (to `promote()`), so that
`codes/<slug>.json`, `notes/<slug>.md`, `circuits/<slug>/`, the PR branch and
the PR body all carry the same suffixed slug. Hand-renaming only some of those
paths is what produced the nested-directory and note-overwrite incidents
(issue #5732, PR #6849).

## One code, one entry

Two files whose check matrices generate the same stabilizer group up to a
relabeling of the qubits are one code, and the board lists a code once. The
`-b` suffix on a slug is for a different code that happens to share
`[[n,k,d]]` with an earlier entry at another check weight or in a tighter cell; it is not
a route for filing a second presentation of a code that is already on the board.

`verify/verify_all.py` refuses two entries with the same stabilizer group,
but it sees only the tree it verifies, which is how two PRs filed the same
`[[12,5,2]]` minutes apart, one the X/Z swap of the other (#4064, #4069,
issue #4107). CI therefore also compares a submission with every other open
PR (`verify/check_pr_duplicates.py`): an entry whose stabilizer group,
directly or through a local-Hadamard image such as its X/Z swap, is also
added by an open PR fails the later of the two PRs and warns the earlier, so
one of them merges and the other waits until it has landed or been
withdrawn. A WL signature shared with an open PR is a warning on both.

CI also refuses a new entry that some entry of its track cell matches or beats on
all of n, k, d and w (`verify/check_frontier.py`, issue #13536). This is
separate from the gate's `passed`, which still means a valid code, and from its
`gates.novelty.board_advancing`, which reads dominance only: an exact tie is valid,
labeled board-advancing there, and still refused here. Edits of an
existing entry and distance corrections that rename one are not new entries. A code that
advances the circuit frontier is not refused when every entry holding it ships circuits
too. A tie with an earlier open PR holds the later one if the earlier PR's `verify` job
has passed, and is a warning if it has not. A maintainer who decides
to record such a code anyway sets the `non-frontier-record` label and re-runs the job.

A new entry of d >= 40 that gains on distance alone over an entry of the board (the
same n, k and code type, a max check weight no better than the entry's, a lower d;
wider than the gate's `d_only_peers`, which asks for the same weight) waits until each
such entry has stood at its current distance and checks for 72 hours: since the commit
on main that created it or last changed its checks or `distance.d`. A distance
correction starts the clock again. A beaten entry whose distance a certificate on main
proves does not hold it. The refusal says when the claim can be filed; re-run the job
then. The rule is not that such claims are more often wrong: it stops a claim being
stacked on one nobody has had time to check. It applies to CSS and non-CSS codes alike,
never to a revision, and again at merge time (`cli/merge_eligible_prs.py`). It reads
main's history, so run it in a clone with the whole history (`git fetch --unshallow`);
in a shallow clone it holds the claim and says so. A maintainer who decides to file
such a claim earlier sets the `stacked-claim-ok` label.

A correction that lowers a distance is never refused. CI compares the entry with the
current board at its new distance by the same rules, and puts a warning on the entry when
the correction costs it the point it held; whether it stays is a maintainer's decision (issue #19937).

CI prints a warning, and refuses nothing, when a new claim is more than 1.25 times the
Gilbert-Varshamov distance at n >= 100 and no certificate proves it
(`verify/check_claimed_distance.py`, issue #18508). A search that stopped too early looks
the same as a good code there, so say in the note which structure you tried to undo.

The gate's WL-signature collision is a flag, not a verdict. The question is
settled when someone exhibits the permutation, as issue #2643 did for four
pairs, and from then on the pair is a duplicate and this applies:

- The entry that stays is the one that earns more: a layout that reaches a
  locality class the other cannot, an exact certificate, a circuit. When
  neither earns more, the earlier filing stays.
- Whatever the removed entry carried that the survivor lacks moves onto the
  survivor: a layout as `locality` with `locality.contributed_by`, a lighter
  witness as a distance revision (the section above). The finder of the
  equivalence and the author of the removed entry are named in the
  survivor's note or in a fieldnote. A removal is a transfer of credit, not
  an erasure; the removed file stays in history under its blob hash.
- Anyone may open the removal PR. It touches `codes/` and `notes/` only, and
  `verify/check_authorship.py` lets a deletion through because a removed
  file carries no claim to bind. The permutation goes into
  `research/audits/permutation_equivalences.json`, where
  `research/audits/permutation_equivalence.py` re-checks it from the cited
  blobs, so the claim stays verifiable after the file is gone.

## Recording that a code is published

An entry that turns out to be isomorphic to a published code, or whose
`[[n,k,d]]` is listed in a published table, carries `novelty:
known_parameters` and names the source in `provenance.references`. That is
the schema's own definition of `known_parameters` ("the parameter set exists
in the literature even if this entry improves weight, layout, or
construction details"), so no new label is needed. `origin` is unaffected:
a code whose matrices were reconstructed here from a parameters-only table
stays `origin: submission` with the table in its references, because origin
records how the entry arrived and novelty records what the literature holds.

Recording a match withdraws a claim rather than making one, so anyone may
file it: `verify/check_authorship.py` lets a non-author set `novelty` to
`known_parameters` and append to `provenance.references`, and nothing else.
The computed source for these matches is `research/provenance/derived.json`
(issue #1204).

## Recording verified transversal gates

An entry may carry verified transversal-gate claims in a top-level
`transversal_gates` block (schema 0.8; independent of the circuit tier) or in
the legacy in-circuit `circuit.logicals` / `circuit.gates` fields. Both carry
an explicit symplectic logical basis (k X-type and k Z-type representatives
with identity pairing) and a list of gates (`H`, `S`, block-to-block `CX`,
qubit `permutation`, or a `match` W <= 2 diagonal layer with an optional
`pauli_correction`, each with its claimed
action on the logical basis), or a `diagonal` layer of T, S, Z, CS, CZ and CCZ
gates, which may be non-Clifford and states the `level` and `width` of the
layer in place of an action. `verify/transversal_gates.py` checks stabilizer
preservation and the exact logical action modulo stabilizers over GF(2), and
requires every X-check to have weight 0 mod 4 for `S`. The claims are CSS-only
and non-ranking: they are listed on the code page and filterable on the board
(`with-gates`, `gate-h`, `gate-s`, `gate-cx`, `gate-permutation`,
`gate-match`, `gate-diagonal`, and `non-clifford` for a level-3 layer), never
enter a frontier or score. The fields are specified in `schema/SCHEMA.md` under
`circuit` and `transversal_gates`.

For a board entry that already has a circuit tier, `research/gate_backfill.py`
computes the symplectic basis when one is absent, adds the `H`, `S`, and
block-to-block `CX` claims the check matrices admit (H needs a self-dual CSS
code; S needs all X-check weights 0 mod 4 and a non-trivial action; CX is valid
for any CSS code), and verifies the result before writing:

```bash
python research/gate_backfill.py <slug> --by @yourhandle
python research/gate_backfill.py <slug> --by @yourhandle --dry-run
```

The helper keeps the entry small. A new logical basis is put in canonical
form for its Gram matrix, so the H and S actions take O(k) entries rather than
a dense k x k table. If an explicit claim would still grow the entry by more
than 64 KiB (the basis alone is k supports of weight up to n), the helper
writes basis-free claims (`logical_action` and `logicals` omitted; see
`schema/SCHEMA.md`) when the schema accepts them, and otherwise refuses with
status `too_large` and writes nothing. `--basis-free` asks for that form
directly. Run it on the largest entry of a batch first and read the diff.

It preserves existing `circuit.logicals` / `circuit.gates` claims and appends a
credit line naming `--by` to `provenance.notes` without touching
`circuit.contributed_by` (that field credits the schedule artifacts). For an
entry without a circuit tier, the same `logicals` and `gates` fields live in
the top-level `transversal_gates` block (schema 0.8); the helper writes that
block and bumps `schema_version` to 0.8, while circuitful entries keep the
legacy in-circuit form. A non-author contributing gate claims is bound through
the appended `provenance.notes`, which must name the PR author: keep existing
claims, the logical basis, `circuit.contributed_by`, and all other fields
unchanged (see `verify/check_authorship.py`).

## Recording a comparison against the surface code

The Beat the Surface Code campaign (issue #4601) asks whether a code beats
the surface code on physical qubits at matched logical count and logical
error rate, with syndrome ancillas counted. An entry may carry one such
comparison in an optional `benchmark` block (`schema_version: "0.6"`): the
hardware track, the noise model and physical rate, the baseline (a committed
surface-code entry or k rotated patches of a stated distance), the decoder,
the resource counts of both memory experiments, the target and measured
logical error rates, and the method. The verifier checks the block against
the entry and the board, records what it says in `computed.benchmark`, and
ranks nothing by it; `status` is `documented` until the repository can
reproduce such a measurement itself. The fields are listed in
`schema/SCHEMA.md`; the research note carries the write-up. A non-author
may add a first `benchmark` block to an entry, credited in
`benchmark.contributed_by`, the way a layout or a circuit tier is donated.

A Tier C claim, what fault-tolerant computation on the code costs beyond
its transversal gates, goes in an optional `architecture` block
(`schema_version: "0.7"`, issue #4674), carried only together with the
`benchmark` block whose track, noise model, decoder, and baseline it uses:
surgery, switching, teleportation, or gauge-fixing gadgets on blocks of
the code with their fault distances and resources, the magic-state
protocol, and an algorithm-level estimate of physical qubits, factories,
and runtime against the surface-code baseline at the same logical count.
The verifier checks the block against the entry and the board (no gadget
claims a fault distance above `d`, every count covers the blocks it
prices, a distillation protocol lowers the error rate), records the
reading in `computed.architecture`, and ranks nothing by it. The fields
are in `schema/SCHEMA.md`. A non-author may add a first `architecture`
block to an entry that already carries a `benchmark` block, credited in
`architecture.contributed_by`.

## Contribute with an LLM

If you have an LLM or coding agent, it can do the whole loop: pick a target,
search for a code, verify it, and open the PR. This is the lowest-effort way in.
Paste the prompt below into your agent.

A note on scope: this contributor-driven section applies only when you explicitly
ask the agent to submit on your behalf. In that case the agent acts from your
account (you are the author of record and CI checks that the PR author is listed
in the code's `authors`). Without that explicit publication authorization, use
the stage-only workflow in [`research/AUTORESEARCH.md`](research/AUTORESEARCH.md):
do not commit to `codes/` or open a PR. If an agent reads both documents, this
section wins for an explicit contributor-driven submission; AUTORESEARCH.md wins
otherwise.
The method follows IBM's LLM-guided
evolutionary search for these codes (arXiv:2606.02418): the model mutates the
program that generates a code, rather than tweaking numbers by hand.

```
You are contributing to the QEC Challenge, a leaderboard of quantum LDPC
codes. Goal: find a CSS qLDPC code that advances a frontier, and submit it.

1. Clone https://github.com/unitaryfoundation/qldpc-challenge. Read TRACKS.md
   (the tracks and the "Reference bars" section, which lists reference codes
   and efficiencies near the frontier) and research/AUTORESEARCH.md, the manual for the research/ starter
   kit (code constructors, the RIS distance surrogate, submission packaging).
   Pick one track cell or reference bar to aim at.

2. Search a construction family. Represent each candidate as a small Python
   program that generates (H_X, H_Z), and mutate that generator (its
   polynomials / group / lattice / exponents), keeping an archive of the best
   non-dominated candidates binned by (n, k). Families, roughly most-headroom
   first:
     - weight-8 planar / tile codes (2d-local): the published exact bar is
       kd^2/n ~ 12.7 ([[512,18,19]], arXiv:2504.09171).
     - lifted product over non-abelian groups (dihedral, dicyclic): less mined.
     - bivariate bicycle, generalized bicycle: strong but largely mined out by
       the published frontier; random search there mostly re-finds dominated
       codes, so only pursue with a deliberate construction.

3. Screen each candidate fast: k = n - rank(H_X) - rank(H_Z), CSS commutation
   (H_X H_Z^T = 0 over GF(2)), max check weight, and an RIS distance UPPER
   bound from research/. Keep only codes that are **non-dominated in their own
   cell**: no entry in that cell beats them on all of (n lower, k higher,
   d higher, w lower) with at least one strict. That is the whole novelty
   rule -- `TRACKS.md` defines the cell grid, and the gate reports it as
   `gates.novelty.board_advancing`. Do not screen on `kd^2/n`: it is a
   sortable headline figure per cell and is not part of the frontier, so a
   candidate can clear the frontier at a `kd^2/n` well below the cell's best.

4. Before trusting a candidate, RE-VERIFY its distance with far more RIS trials
   (100k+). Low-trial surrogates return inflated upper bounds that collapse
   under deeper search (e.g. [[390,8,<=26]] fell to 24, [[1080,60,<=116]] to
   18). Keep only a distance that holds.

5. Submit: ./qldpc submit yourcode.npz --authors @yourhandle --family <family>
   --model "<exact model version, e.g. Claude Opus 4.8>". It finds the witness,
   runs the verifier (which computes the locality and weight classes), runs
   verify/check_prose.py on the drafted PR body before opening anything, and
   only then opens the PR. CI re-verifies. The PR body is drafted from the
   submission, including a computed "what frontier does this advance?"
   section. Before requesting review you MUST finish it by hand:
     - replace every parenthetical prompt in the body with real content;
     - tick each checklist box only once it is actually true — the
       "equivalent to an existing entry" box needs a provenance.notes entry
       or a deliberate "checked, not equivalent";
     - if no research note was staged, add notes/<n>-<k>-<d>.md.
   Then re-run: uv run python verify/check_prose.py --body-file <body.md>
   --files notes/<n>-<k>-<d>.md (the changed .md files, never the JSON: the
   scanner reads whatever it is handed, and a JSON passes trivially). It must
   exit 0 before review.

6. Before every git push of the branch, run
   verify/prepush_prose_check.sh <body.md>. The local check reads your
   working tree, where uncommitted files exist; CI reads only committed
   files, and the script re-runs the check in a clean worktree of HEAD, so it
   fails exactly when CI would. It also runs the submission scope check
   against the same base. In a fork, add the canonical repository as
   `upstream` first (git remote add upstream
   https://github.com/unitaryfoundation/qldpc-challenge.git && git fetch
   upstream) or pass BASE=<remote>/main. It must exit 0 before the push.

   Run the full pre-submission check in one command instead of the steps
   above: `./qldpc preflight` (or `./qldpc preflight --body-file <body.md>`)
   runs the submission scope, ruff, family-tag consistency, board-marked
   tests, and prose checks in order and exits non-zero on the first
   failure.

   Enable the repository's local git hooks, so the codes-format, prose,
   validator-integrity and frontier checks run before you commit or push:
       git config core.hooksPath .githooks
   The hooks live in .githooks/ and are version-controlled; without this
   setting they never run.

   If you work in a git worktree, make it sparse. A full checkout is about
   0.55 GB, about 0.3 GB of it circuits/, and a cone-mode sparse worktree
   holding codes, notes, fieldnotes, repro, certs, research, verify, schema,
   cli, site, receipts, decode, and .agents is about 0.25 GB; add circuits/<slug>
   only for a circuit-tier PR. The recipe, and the cleanup rule (remove the
   worktree once the branch is pushed), are in AGENTS.md under "Worktrees"
   (issue #6515). Keep codes/ in the set: verify/check_certs.py binds
   certificates to their entries and refuses to run in a checkout without
   it (issue #7405). Keep .agents/ in it too: the board-marked tests that
   `qldpc preflight` runs include research/test_campaign_review.py, which
   imports the campaign-review skill's script from .agents/skills/.

Report the [[n,k,d]], which track it advances, and that the distance held under
deep re-verification.
```

Two rules keep a submission honest and worth merging: every distance carries a
checkable witness (the CLI produces it), and a code is worth submitting if it is
board-advancing, meaning no entry in its track cell dominates it. Beating a
particular entry is not required. A code whose only strict gain over an entry is
distance needs re-measurement at matched depth first (see "What makes a
submission interesting").

## By hand

If you would rather write the JSON yourself, follow `schema/code.schema.json`
(`schema/SCHEMA.md` documents each field), include a distance witness (an
explicit logical operator of the claimed weight for each side, or one Pauli
operator of the claimed Pauli weight for a stabilizer code, or the verifier
rejects the claim), put the file in `codes/`, and verify locally before the PR:

```
uv run python verify/qldpc_verify.py codes/<your-entry>.json
uv run python verify/check_codes_format.py --files codes/<your-entry>.json
```

Exit 0 with an `earned_distance` block means it will pass CI. The second
command checks the file is written the way the board keeps every entry,
`json.dumps(doc, indent=1)` plus a newline, so later revisions diff line by
line; `--fix` rewrites it in place.

## Confidence tiers

- `upper_bound`: your witness proves `d <= value`. Anyone can climb this board
  instantly; the math is checked, not trusted.
- `exact`: you also claim no lighter logical exists. Mark it `exact`, but know
  that the board shows it as an upper bound until a maintainer runs
  `verify/certify.py` (a bounded exact solver) and confirms it. We never
  silently upgrade a claim.

### What exact certification currently costs, and where it stops

`verify/certify.py` decides, for each side, whether any logical lighter than the
claimed distance exists. It does this with one MILP per logical-basis row, so
**k solves per side**, and `--tlim` is the budget for a *single* MILP rather than
for the whole run. The wall-clock worst case is therefore roughly

    2 * k * tlim          (default tlim = 600s)

which is about 20 minutes at k = 1 and about 6.7 hours at k = 20. Raising
`--tlim` multiplies the whole run, so it is not a cheap knob.

Measured envelope, from the codes that actually carry certificates today: all of
them have **d <= 13 and k <= 12**. Both k (which sets the number of solves) and
the weight cap d-1 (which sets how hard each solve is) drive the cost, so a code
can be small in n and still be out of reach.

Just past that envelope the problem is hard rather than merely slow. On
[[180,18,14]] and [[180,20,14]] (n = 180, k = 18 and 20, d = 14):

- scipy/HiGHS MILP hits the time limit on every side, and giving a single solve
  5x the budget changes nothing;
- an independent RC2 MaxSAT encoding of the minimum-weight-logical problem ran
  4.4 CPU-hours on one instance without returning an answer.

Two standard methods failing the same way is evidence about the instance, not
about the solver choice. Blocklength alone is not the obstruction: certified
codes exist at n = 180, 198, 200, 231, 240, 264 and 299, all at low k.

**So the rule is:** a code beyond that envelope stays a witness-backed upper
bound, refutation-tested at PR time and in the weekly sweeps. That is not a
lesser result, it is the honest one, and `d <=` is what the board displays. If
you have a general tool that closes these, publish it as "When to open an issue"
describes, then open one issue for it; the two n = 180 codes above are a good
regression test.

What the weekly sweep can still prove about such a code is a lower bound
(issue #4230): `verify/sat_certify.py --ladder` asks the same question at
W = 1, 2, ... and stops at the first timeout, and UNSAT at W is the theorem
d >= W + 1 whatever happens above it. The result is a partial certificate in
`certs/` (`d_exact` false, `d_lower`), and the board shows the entry as the
interval `d_lower <= d <= d`. The gap is how much of the claim is unproven;
a later witness below `d_lower` fails `verify/check_certs.py`, since one of
the two is then wrong.

A `formal` certificate (`verification.level: formal`) records a theorem in
a Lean development and its replay recipe, and binds the theorem to this
entry through `verification.checks_sha256`, the hash of the entry's exact
matrix pair. The hash is of the presentation: a development that numbers
the qubits in another order (QECLean's bivariate-bicycle complex interleaves
them by group element where the board is block-major) has proved a theorem
about a relabeled code, and `check_certs.py` refuses the certificate. A
cited development therefore states its qubit numbering, and the
certificate's note says how its definitions were checked against the entry:
`research/formal/lean_binding.py check` decodes a development's `BitVec`
literals and compares them with the entry row for row, `emit` generates the
literals from `codes/<slug>.json` so a new development starts bound, and
`relabel` writes the permutation between QECLean's numbering and the
board's for a bivariate-bicycle entry (`research/formal/README.md`, issue
#7254).

`level: formal` is deprecated, and no new formal certificate should be
filed. Its replay recipe is a shell command CI runs against a third-party
repository, so a certs/ PR would decide what code runs on the project's
runners. The existing formal certificates stay valid until they are
re-certified in-house, after which the level, `verify/formal_repos.py` and
the formal replay workflow are removed (issue #2996). Admission to
`verify/formal_repos.py` is no longer the route for a new proof.

A formal proof is now an optional, never-executed reference. Certify the
distance with a check the challenge runs itself (`solver` or `proof_log`),
then attach the proof as a top-level `formal_reference` on that
certificate in an ordinary certs/ pull request (Tier 0): the github.com
`repo`, the full lower-case `commit`, the `theorem`, the `checker` and its
version, and optionally the `axioms` the author reports, an informational
`build` and a `note` (`schema/SCHEMA.md`, "Distance certificates: an
external formal proof"). CI never clones the repository or runs the build,
and the reference never counts as evidence: `d_exact`, `d_lower`, the level
and the ranking ignore it, and an exact certificate that carries one must
still close every side itself. The code page lists it as "Formal proof
(external, not checked by the challenge)".

## Reproducing an entry

Every board entry is self-verifying: anyone can run the trusted gate against `codes/<slug>.json` and re-check its structure, `k`, witnesses, layout and distance upper bound. `qldpc reproduce` re-runs the whole evidence chain instead of that one stage, and writes down what happened.

```
./qldpc reproduce 25-1-5                          # the trusted gate only
./qldpc reproduce 25-1-5 --circuits --certify     # add the expensive stages
./qldpc reproduce 25-1-5 --all --out receipt.json
```

The cheap deterministic core runs by default. Everything else is opt-in behind its own flag, because an exact certification is a bounded solver run and an LER re-measurement is a hundred thousand shots.

Three claim classes, and they are not interchangeable:

- **reproducible**: the artifact comes back. The code object always does, because `H_X` and `H_Z` are in the entry. The circuits do, bit for bit, under the `stim` pin in `uv.lock`. The search that found the code usually does not, and an entry says so with `construction: not_reproducible` rather than leaving it to be assumed.
- **verified**: the trusted gate accepted it. That is the trustless tier and it covers structure, `k`, and a witness-backed `d <= value`.
- **exactly certified**: `verify/certify.py` proved no lighter logical exists, and `certs/<slug>.json` records it. Re-running the certifier can agree, disagree, or run out of its time limit, and those are three different outcomes.

Each stage reports its own status: `verified`, `reconstructed`, `certified`, `benchmark_reproduced`, or one of `skipped`, `not_applicable` (the entry makes no such claim), `not_reproducible` (it does, and nothing committed can re-derive it), `budget_exceeded`, `failed`. A stage never quietly disappears from the receipt.

The receipt is non-authoritative. Producing one never changes whether an entry passes, what tier it holds, or where it ranks: the gate and the certifier remain the only authorities. It is an attachment for a note, an experiment record, or a paper.

Reproducing is not proving, and the receipt keeps the distinction visible. A re-derived detector error model is bit-exact under a pinned `stim`. An LER re-measurement on an independent seed agrees when it lands inside the entry's own `ci95`, which is what a Monte Carlo claim can offer and is recorded as `arithmetic_exact_remeasurement_within_ci95` rather than as a match.

An optional manifest at `repro/<slug>.json` (schema: `schema/reproduction.schema.json`) declares seeds, budgets and, above all, whether a constructor recipe was committed. Without one, `reproduce` derives the applicable stages from the entry and treats the construction as not reproducible. `repro/25-1-5.json` is a worked example.

## What makes a submission interesting

A code is worth submitting if it is board-advancing: under the track's constraints
(check weight, locality), no entry is at least as good on all of (n, k, d, w). Such a code
extends the frontier even when it beats no existing entry, and it need not beat the
cell's kd^2/n leader. Dominated codes pass the gate and are recorded as non-frontier
results, but they do not sit on the frontier. See `TRACKS.md`. Both packaging paths
hold that line: `./qldpc submit` and `research/kit/promote.py` refuse a code that an
entry in its cell dominates or ties on (n, k, d, w), naming the entry. A different code at
an occupied point is refused even when it is provably inequivalent, because inequivalent
variants of one point are unlimited (issue #13536). A tighter locality class is another
cell, not a tie. There is no opt-in; recording such a code as a non-frontier result is a
maintainer's decision (issue #5700). The one exception is a code whose circuits advance the
circuit frontier: every entry blocking it must ship circuits, and no entry with circuits may
be at least as good on (n, k, d_circ, w). If the blocking entry ships none, contribute
circuits to that entry. A dry run reports what the real run would refuse.

CI also refuses a new code that smaller entries of its cell match when placed side by
side, counted at their certified distances (`TRACKS.md`, "Codes side by side"). `./qldpc
submit`, `submit-batch` and `promote.py` refuse it as they refuse a dominated code, and
`research/does_it_advance.py` reports it from the parameters alone. A code with
a local-2d layout and d >= 3 passes this rule when no such placement reaches its geometric
efficiency. The pre-push hook and
`./qldpc preflight` run CI's own check on the board as it is on `main` at that moment, so a
clone that is behind still gets CI's answer. `./qldpc submit --open-pr` and `submit-batch
--open-pr` ask the same board themselves, hook or no hook: before the search when the input
declares a distance, and again before the pull request opens. Only the open pull requests are left to CI: an
earlier one at the same point can still hold yours. A maintainer who records a non-frontier entry
pushes with `QLDPC_NON_FRONTIER=1`, which skips this one check in the hook; the pull request still
needs the `non-frontier-record` label to pass CI.

A board-advancing code whose only strict gain over an entry is d (same n, k and w)
calls for caution, not rejection: both distances are upper bounds, so re-measure the
peer and the candidate at matched depth (`research/audits/leader_audit.py pair`)
before submitting. `./qldpc submit` refuses such a gain unless `--peer-audit <file>`
carries the record `pair --json-out` wrote: a `credible` decision, read at least as
deep as the submission's own search, covering every such entry. Without one it
stages the verified document and prints the `pair` command to run.

## Tips

The board memo. Every `./qldpc` command that compares a code with the board
runs the verifier's structural pass over `codes/`, about 350 s on 4,100
entries when nothing is memoized and about 2 s when it is. The verifier
memoizes per entry on disk, keyed on the entry's bytes and the verifier files
a structural verdict is computed from (`STRUCTURAL_CLOSURE` in
`verify/qldpc_verify.py`), and the CLI points that memo at one per-user directory,
`$XDG_CACHE_HOME/qldpc/boardcache` or `~/.cache/qldpc/boardcache`, shared by
every checkout and worktree on the machine, so only the first run on a
machine is cold (issue #7381); a change to one of those files makes it
cold once more. The kit's own board readers, `prescreen.board_index` and the
gate behind `research/kit/coordination.py gate`, apply the same default
(`research/kit/board_memo.py`, issue #7740). `QLDPC_BOARD_CACHE=<dir>`
overrides the location and an empty value turns the memo off; CI never uses
it unless the job names a directory of its own.

Timing. The first board load takes about five minutes, then about five seconds
warm (`submit-batch` loads it once). A full checkout is about 0.55 GB (0.3 GB
`circuits/`); the sparse worktree in `AGENTS.md`, "Worktrees", is about 0.25 GB,
and without `.github/` the pre-commit hook skips the validator-integrity check.
CI's distance gate takes about 3 min at n < 300, 14 min at 300 to 600, and
31 min at n >= 600; the verify job's step summary prints your entry's band
before the gate starts.

- Pre-submission: `./qldpc preflight` runs the scope, codes-format, ruff,
  family-tag, board-marked, and prose checks in one command. `scripts/prepush_check.sh`
  does the same inside a clean worktree of HEAD.
- Lint before pushing: `uv run ruff check .` and `uv run ruff format --check .`
  use the repository's pinned configuration (see `[tool.ruff]` in
  `pyproject.toml`). The CI job is advisory while the existing code is brought
  to the standard, but new code should arrive clean.
- Store `interaction_radius` as the exact measured max check diameter, not a
  rounded value.
- Do not repeat a qubit index within a single check.
- Submit one connected code, not a direct sum: the combined X and Z Tanner
  graph must be a single connected component, and so must the stabilizer
  group itself (the verifier re-checks connectivity on the reduced row echelon
  form of each side, so a redundant check that bridges two blocks, or a qubit
  frozen by a weight-1 stabilizer, does not pass).
- Use `provenance.origin` only for provenance (`baseline` vs `submission`), not
  novelty. If the same `[[n,k,d]]` parameter set exists in the literature, set
  `provenance.novelty` to `known_parameters` and cite it in
  `provenance.notes`. If you believe your code is equivalent to an existing
  entry under a code symmetry, say so in `provenance.notes`; novelty is part of
  review.

## Bulk submission playbook

Bulk submission is slow because the contract is one code per PR and each PR
pays a deep, independent refutation search. Do not try to batch codes into
one PR or skip the search. Instead, make every PR as cheap as possible:

1. Screen locally first.
   - Run `uv run --extra research python research/kit/coordination.py gate <candidate.json>` on
     every candidate and keep only `passed: true`.
   - Run `uv run python research/kit/dedup_submissions.py <candidates...>` so
     one PR represents one distinct code.
   - Use `scripts/bulk_candidate_triage.sh <candidates...>` to do both.
2. Submit code-only first.
   - `./qldpc submit code.npz --authors @handle --no-circuit --json`
   - Add circuits later with `research/circuit_backfill.py --by @handle <slugs...>`.
3. Open independent PRs from one checkout.
   - `./qldpc preflight && ./qldpc submit ... --open-pr --base-ref origin/main`
   - Or `scripts/bulk_submit.sh --authors @handle --no-circuit --open-pr -- file1.npz file2.npz`
4. Validate before pushing.
   - For a hand-written PR body, `verify/prepush_prose_check.sh <body.md>`; the CLI path already ran `./qldpc preflight` in step 3.
5. Keep worktrees sparse and remove them after push (see AGENTS.md).

`--fast-trials 0` is legitimate only on a machine without the built accelerator
(`verify/gf2_fast`), which the CLI otherwise refuses with a message; otherwise
leave the default or name a lighter budget (e.g. `--fast-trials 500000`).

What cannot be sped up without changing the contract: the per-code deep
refutation search, the cross-PR duplicate check, and the trusted-base
verification. Those are the guarantees the board relies on.

### `submit-batch`: the flags and the record

Moved here from SUBMIT.md, which keeps the one command and a summary (issue #7692):

- Code tier only by default (`--circuit` adds circuits); the accelerator pass runs at `submit`'s own depth. `--fast-trials 0` files shallow claims knowingly, and CI refutes shallow claims.
- The batch gates every survivor before it files any, and files only board-advancing codes of distance at least 2 that are distinct in (n, k, d, w) and track cell (issue #7564): a d = 1 placeholder is dropped (`placeholder`), a candidate another candidate of the batch dominates in its cell is dropped (`dominated`), a second code at the same (n, k, d, w) in the same cell is dropped (`parameter-tie`), and a declared point the board already holds or dominates is refused before its search is spent (`refused`).
- `--against-open-prs` also dedups against the codes in open PRs (fetched with `gh`).
- `--jobs N` gates N candidates at once (`0`: one per CPU; default 1). Every candidate is first gated as a dry run in worker processes, the batch's frontier rules run on the gated parameters, and the survivors are then written in worker processes from their gated documents, with the file slugs pinned in the order given before the writes start so the names come out exactly as a serial batch's. When `--fast-trials` is at or above the reuse floor (`submit`'s `--min-fast-trials`, 1,000,000 by default) the write reuses the gating pass's witness ladder with `--no-deep`, so the accelerator runs once per candidate, not twice; below the floor the write is a full seeded run, as before. A write that lands on other parameters than its gating run is discarded as `write-mismatch`.
- `--note-dir DIR` passes `DIR/<candidate stem>.md` as the note when it exists. A candidate with no note is refused before gating when `--open-pr` is given, since CI would refuse the generated one (issue #19522). A candidate whose (n, k, d) a different code holds files under the next free suffix (`submit --auto-slug`, issue #7698); `--no-auto-slug` restores `submit`'s own refusal.
- A directory or glob may hold the kit's sidecar files (`*.verdict.json`, `*.recipe.json`, `*.preflight.json`, `*.peer-audit.json`, ...); they are skipped and listed under `skipped` in the record (issue #7557).
- `--manifest FILE` reads the candidates from a JSON file instead of argv (issue #7571): a list of paths, or `{"defaults": {...}, "candidates": [...]}` whose entries are a path or `{"path": ..., ...}` with any of `note_file`, `slug`, `name`, `notes`, `construction`, `derived_from` (as `codes/<parent>.json:<operation>`), `family`, `model`, `harness`, `peer_audit`, `pr_title`, `layers`, `budget`. An entry's keys override the shared flags for that candidate, relative paths are taken against the manifest's directory, and every entry is validated before any search runs:

  ```json
  {"defaults": {"construction": "BB search, l=6 m=6"},
   "candidates": ["72-12-6.json", {"path": "90-8-10.json", "note_file": "notes/90-8-10.md", "family": "bivariate-bicycle"}]}
  ```
- The search budget: `submit`'s `--budget-*` flags and `--budget-json` apply to every candidate, and a manifest entry's `budget` object (the keys `--budget-json` takes) overrides them key by key for its candidate; a `budget` in `defaults` applies to every entry, under the entry's own. Each candidate's `submit` records the result as `provenance.search_budget`, and the generated note states it. The numbers are self-reported; only their shape is checked, against the schema, before any search runs, and a bad one is refused with its candidate named:

  ```json
  {"defaults": {"budget": {"tool": "research/kit/search.py", "cpu_hours": 12}},
   "candidates": [{"path": "90-8-10.json", "budget": {"candidates_screened": 4000, "ris_trials_per_side": 200000}}]}
  ```
- A failed prose pre-flight names each offending file (the note, the code, or the drafted PR body), the checker's problems for it, and, when `submit` staged the note, that the stub's placeholder sections need replacing; the record carries them as `error.offending`, `error.problems`, and `error.output` (issue #7559).
- The record lists every candidate with a status: `filed`, `written`, `dry-run`, `duplicate`, `parameter-tie`, `refused`, `error`, or `not-run`. An `--open-pr` failure stops the batch, because the files it wrote are in the tree unfiled; finish that one by hand and re-run on the `not-run` ones. Exit 0 when every candidate was filed, written, or dropped as a duplicate.

## Updates to the pinned actions

Every workflow pins the actions it uses to a full commit. Once a month
Dependabot (`.github/dependabot.yml`) opens one pull request with all the
updates to them. Its checks fail as opened: the workflows are pinned files, so
`verify/validator_manifest.json` no longer matches them. This is a Tier 1
change, so a maintainer lands it:

1. Read the diff and the release notes of each action it updates. Check that
   each new commit is the one the action's own repository tags with that version.
2. On Dependabot's branch, or on a branch of your own with the same edits,
   re-pin the manifest with `python verify/check_validator_integrity.py --update`
   and push it.
3. Merge once the checks pass. If you used your own branch, close Dependabot's
   pull request when it does not close by itself.
