# Submitting a code (agent quick reference)

This is the required read for a code submission. `AGENTS.md` (the repository's working rules), `CONTRIBUTING.md` (the long form), and `research/AUTORESEARCH.md` (finding codes) are reference: read a section when a line here points at it. The whole submission is one command; the rest of this page is the rules no tool enforces and the refusals the tools make.

## Step one: find where a new code can still win

The board holds about 4,000 entries, the textbook families (the bivariate
bicycles [[72,12,6]], [[90,8,10]], [[144,12,12]], and their relatives) are all
present or dominated at weight 6, and a dominated code is refused, not merged.
So before any search:

```bash
./qldpc targets --stale --compact        # the twelve cells, stalest first: size, nondominated count, best kd2/n, last moves
./qldpc targets --cell weight-8/unrestricted --n 200   # what a code at that blocklength must beat in one cell
./qldpc targets --claim weight-8/unrestricted          # say where you are aiming, so two sessions do not build the same ladder
```

The listing is regenerated from the live board on every run. A cell that is
stale or thin is measurably open; whether it is open because nobody looked or
because it is hard, the listing does not say. The kit's default samplers do not
reach the efficiency frontier (`research/QUICKSTART.md`, the sweep paragraph),
so widen a sampler or aim at a cell before drawing thousands of candidates.

## Step one: find where a new code can still win

The board holds about 4,000 entries, the textbook families (the bivariate
bicycles [[72,12,6]], [[90,8,10]], [[144,12,12]], and their relatives) are all
present or dominated at weight 6, and a dominated code is refused, not merged.
So before any search:

```bash
./qldpc targets --stale --compact        # the twelve cells, stalest first: size, nondominated count, best kd2/n, last moves
./qldpc targets --cell weight-8/unrestricted --n 200   # what a code at that blocklength must beat in one cell
./qldpc targets --claim weight-8/unrestricted          # say where you are aiming, so two sessions do not build the same ladder
```

The listing is regenerated from the live board on every run. A cell that is
stale or thin is measurably open; whether it is open because nobody looked or
because it is hard, the listing does not say. The kit's default samplers do not
reach the efficiency frontier (`research/QUICKSTART.md`, the sweep paragraph),
so widen a sampler or aim at a cell before drawing thousands of candidates.

## Happy path

```bash
./qldpc submit code.npz --authors @yourhandle --json
```

Dry runs and staging only: `--no-circuit --fast-trials 0` skips the circuit search and the accelerator tightening, so its witness comes from a shallow search. Do not file its output as a submission.

```bash
./qldpc submit code.npz --authors @yourhandle --no-circuit --fast-trials 0 --dry-run --json
```

## Performance notes

- First run on a fresh worktree loads the board (about five minutes on a laptop, about four seconds warm; `submit-batch` loads it once for the whole batch). The
  per-entry memo lives inside the checkout; `./qldpc targets`/`submit` print
  the measured time so you can tell warm from cold.
- A full checkout is ~8 GB (mostly `circuits/`). Use the sparse checkout in
  AGENTS.md; the pre-commit hook needs the full tree (`.github/`) to run the
  validator-integrity check.
- Machine mode: pass `--json`. Errors carry a `hint` with the exact rerun command.

`code.npz` holds `hx`, `hz` (dense 0/1 or scipy sparse). For stabilizer codes use key `s` (or `a`,`b`). The command computes n,k,d, finds the distance witness, runs the verifier, writes `codes/<n>-<k>-<d>.json`, drafts the PR body, and prints a JSON record on stdout (human prose on stderr).

Machine mode: always pass `--json`. Exit code 0 = success. On failure, `res.error` names the stage, the failed checks, and a `hint` with the exact rerun command; fix and rerun, do not parse prose.

## Useful flags (all optional)

- `--model "Claude Opus 4.8"` — exact model+version, or omit. Never write `"human"` unless a person did it.
- `--harness "OpenCode agent harness"` — tooling, separate from model.
- `--family bivariate-bicycle` — construction family tag.
- `--construction "..."` — how it was built.
- `--coords coords.npz --layers 2` — 2D layout (layers required with coords).
- `--note-file note.md` — research note staged as `notes/<slug>.md` (10 KiB cap). If omitted, the CLI warns that no note was given and ships none; submissions should always pass one.
- `--no-circuit` — skip the circuit tier (faster; code tier only).
- `--open-pr` — create branch, commit, push, open PR automatically.
- `--base-ref origin/main` — independent PRs from one checkout.
- `--slug 32-14-4-b` — suffixed slug when (n,k,d) collides with an existing entry; `--auto-slug` picks the next free one itself when the colliding code is a different code (a same-code collision is a revision and is checked as one).
- `--stub-note` — with no `--note-file`, stage a generated note (the run's own data, with each unrecorded section saying so, no placeholders) and let `--open-pr` ship it.
- `--dry-run` — build + verify, write nothing; record carries full `doc`.

## Bulk submission

One command for a batch (issue #7449). It loads every candidate, drops the
duplicates inside the batch (the same code, or a probable permutation of one)
and the codes already on the board, runs each survivor through `submit` with
the shared flags, and with `--open-pr` files each one as its own PR from
`--base-ref` (default `origin/main`):

```bash
./qldpc submit-batch research/candidates/<run>/*.json --authors @yourhandle --open-pr --json --summary-file batch.json
```

- Code tier only by default (`--circuit` adds circuits); the accelerator pass runs at `submit`'s own depth. `--fast-trials 0` files shallow claims knowingly, and CI refutes shallow claims.
- The batch gates every survivor before it files any, and files only board-advancing codes of distance at least 2 that are distinct in (n, k, d, w) and track cell (issue #7564): a d = 1 placeholder is dropped (`placeholder`), a candidate another candidate of the batch dominates in its cell is dropped (`dominated`), a second code at the same (n, k, d, w) in the same cell is dropped (`parameter-tie`; `--keep-parameter-ties` files it), and a declared point the board already dominates is refused before its search is spent (`refused`).
- `--against-open-prs` also dedups against the codes in open PRs (fetched with `gh`).
- `--jobs N` gates N candidates at once (`0`: one per CPU; default 1). Every candidate is first gated as a dry run in worker processes, the batch's frontier rules run on the gated parameters, and the survivors are then written one at a time in the order given, reusing the gating pass's witnesses (the PR body credits that search). A write that lands on other parameters than its gating run is discarded as `write-mismatch`.
- `--note-dir DIR` passes `DIR/<candidate stem>.md` as the note when it exists. A candidate with no note ships a generated one (`submit --stub-note`) and a candidate whose (n, k, d) a different code holds files under the next free suffix (`submit --auto-slug`), so neither stops the batch (issue #7698); `--no-stub-note` and `--no-auto-slug` restore `submit`'s own refusals.
- A directory or glob may hold the kit's sidecar files (`*.verdict.json`, `*.recipe.json`, `*.preflight.json`, `*.peer-audit.json`, ...); they are skipped and listed under `skipped` in the record (issue #7557).
- `--manifest FILE` reads the candidates from a JSON file instead of argv (issue #7571): a list of paths, or `{"defaults": {...}, "candidates": [...]}` whose entries are a path or `{"path": ..., ...}` with any of `note_file`, `slug`, `name`, `notes`, `construction`, `family`, `model`, `harness`, `peer_audit`. An entry's keys override the shared flags for that candidate, relative paths are taken against the manifest's directory, and every entry is validated before any search runs:

  ```json
  {"defaults": {"construction": "BB search, l=6 m=6"},
   "candidates": ["72-12-6.json", {"path": "90-8-10.json", "note_file": "notes/90-8-10.md", "family": "bivariate-bicycle"}]}
  ```
- A failed prose pre-flight names each offending file (the note, the code, or the drafted PR body), the checker's problems for it, and, when `submit` staged the note, that the stub's placeholder sections need replacing; the record carries them as `error.offending`, `error.problems`, and `error.output` (issue #7559).
- The record lists every candidate with a status: `filed`, `written`, `dry-run`, `duplicate`, `parameter-tie`, `refused`, `error`, or `not-run`. An `--open-pr` failure stops the batch, because the files it wrote are in the tree unfiled; finish that one by hand and re-run on the `not-run` ones. Exit 0 when every candidate was filed, written, or dropped as a duplicate.

## Before pushing

```bash
verify/prepush_prose_check.sh <body.md>
```

or the full sweep:

```bash
./qldpc preflight --body-file <body.md>
```

Both must exit 0. In a fork, add `upstream` first:
`git remote add upstream https://github.com/unitaryfoundation/qldpc-challenge.git && git fetch upstream`.

## Common failure modes

- **Paths in notes/PR body must resolve in the PR tree.** Never cite the gitignored staging directory, home-directory paths, or uncommitted files. Commit the script or describe the method.
- **The gitignored staging directory** can never be the audit trail.
- **d-only gain over an entry** (same n,k,w) needs `--peer-audit <file>` from `research/audits/leader_audit.py pair`.
- **Dominated code** is refused unless `--allow-non-frontier` (filed as a non-frontier record).
- **Revision** (changing an existing slug's d) must fold the old note forward (>=70% of body lines) or reclassify into `fieldnotes/`.
- **Family tag** must match `provenance.construction`. `verify/test_family_tag_consistency.py` checks the declared tag against the construction text, so a mismatch fails it.
- **One new code per PR.** No stray files under `research/` or directories under `repro/`.
- **No committed `.dem` files** — derived from `.stim`.
- **Code artifact is one file** `codes/<slug>.json`, never a directory.
- **The body must match the file.** A distance is `upper_bound` until a certificate says otherwise: do not call a witnessed bound certified, and do not put a distance in the filename that the JSON does not support.
- **A deleted or renamed code** leaves `research/provenance/derived.json` stale; run `uv run python research/derive_provenance.py --top-up` and commit it in the same PR.
- **A fieldnote you add** credits your own GitHub handle in its frontmatter `author:` line; CI passes `--pr-author` to the prose check.
- **A note named `<n>-<k>-<d>.md`** states its own `[[n,k,d]]` first and follows the sections of `notes/TEMPLATE.md`.

## Minimal checklist before requesting review

1. `./qldpc submit ... --json` exits 0.
2. `./qldpc preflight --body-file <body.md>` exits 0.
3. PR body prompts replaced with real content; checklist boxes ticked only when true.
4. Note present at `notes/<slug>.md` (or deliberately omitted).
5. `certs/<slug>.json` with the trivial lower bound d >= 2 is minted by `submit` for a d > 1 entry and travels with the PR (`--no-trivial-cert` skips it; `python research/certs/trivial_bound.py --only-missing` fills gaps later).

## Anti-patterns (do not do)

- Do not write your own distance/quality check; use the gate.
- Do not edit anything under `verify/` in a submission PR.
- Do not claim `"human"` for a model-produced code.
- Do not put a distance in the filename the JSON does not support.
- Do not open multiple PRs for the same `(n,k,d)`; run `research/kit/dedup_submissions.py` first, or let `./qldpc submit-batch` do the dedup and the frontier filter.
