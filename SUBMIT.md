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

## Happy path

```bash
./qldpc submit code.npz --authors @yourhandle --json
```

`submit` files the code tier only by default; `--circuit` adds the circuit tier (about six minutes more per code); circuits can be added later.

Dry runs and staging only: `--fast-trials 0` skips the accelerator tightening, so its witness comes from a shallow search. Do not file its output.

```bash
./qldpc submit code.npz --authors @yourhandle --fast-trials 0 --dry-run --json
```

Pre-validated candidates: `--no-deep` runs no distance search of its own. The witnesses are the draft's, and the depth behind the claim is what their `witness_provenance` records, so every side must carry `survived_samples` at or above 1,000,000 (the floor `research/kit/promote.py` reuses a witness at; `--min-fast-trials` lowers it knowingly). A draft that records no survival depth is refused rather than filed thin. The verifier's own refutation still runs, and the PR body says the claim rests on the draft's ladder. `submit-batch` takes the same two flags.

```bash
./qldpc submit research/candidates/<run>/<n>-<k>-<d>.json --authors @yourhandle --no-deep --json
```

## Performance notes

- First run on a fresh worktree loads the board (about five minutes on a laptop, about four seconds warm; `submit-batch` loads it once for the whole batch). The
  per-entry memo lives inside the checkout; `./qldpc targets`/`submit` print
  the measured time so you can tell warm from cold.
- A full checkout is ~8 GB (mostly `circuits/`). Use the sparse checkout in
  AGENTS.md; the pre-commit hook needs the full tree (`.github/`) to run the
  validator-integrity check.
- CI's distance gate takes about 3 min at n < 300, 14 min at 300 to 600, and 31 min (up to 99) at n >= 600; the verify job's step summary prints your entry's band before the gate starts.

`code.npz` holds `hx`, `hz` (dense 0/1 or scipy sparse). For stabilizer codes use key `s` (or `a`,`b`). The command computes n,k,d, finds the distance witness, runs the verifier, writes `codes/<n>-<k>-<d>.json`, drafts the PR body, and prints a JSON record on stdout (human prose on stderr).

Machine mode: always pass `--json`. Exit code 0 = success. On failure, `res.error` names the stage, the failed checks, and a `hint` with the exact rerun command; fix and rerun, do not parse prose.

## Useful flags (all optional)

- `--model "Claude Opus 4.8"` — exact model+version, or omit. Never write `"human"` unless a person did it.
- `--harness "OpenCode agent harness"` — tooling, separate from model.
- `--family bivariate-bicycle` — construction family tag.
- `--construction "..."` — how it was built.
- `--coords coords.npz --layers 2` — 2D layout (layers required with coords).
- `--note-file note.md` — research note staged as `notes/<slug>.md` (10 KiB cap). If omitted, the CLI warns that no note was given and ships none; submissions should always pass one.
- `--circuit` — build and verify the circuit tier too (`--no-circuit` still means the default).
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

The batch dedups inside itself and against the board, gates every survivor, keeps only board-advancing codes of distance at least 2 that are distinct in (n, k, d, w) and cell (issue #7564), files a distinct code whose (n, k, d) is taken under the next free suffix, ships a generated note for a candidate without one, and files one PR per code; a failed prose pre-flight names the offending file. The flags (`--jobs`, `--manifest`, `--note-dir`, `--against-open-prs`, `--keep-parameter-ties`, `--no-auto-slug`, `--no-stub-note`, `--no-trivial-cert`) and the record's statuses are in CONTRIBUTING.md, "Bulk submission playbook". Exit 0 when every candidate was filed, written, or dropped as a duplicate.

## Before pushing

CI refutes a distance it can beat, and it searches with its own fresh seed, so the
check to run before opening the PR is CI's own battery on your entry:

```bash
./qldpc gate codes/<slug>.json          # verify/gate_changed.py as the verify job runs it; or ./qldpc preflight --gate
```

It prints how long the accelerated pass takes at your n first (minutes at n <= 300,
CI's 90-minute cap near n = 1,000). `submit` runs the gate's pre-RIS stages
(stabilizer words, circulant-GB pre-pass, orbit fold, Sisyphus search) at CI's budget and lowers
the claim when they find a lighter logical; a search of your own is not a
substitute for either, since 25 of the 26 outside submissions closed unmerged
since October carried no line from `submit`'s search and most fell to CI's.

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
- **CI refutes the distance** when its search beats the claim; the fix is a lower claim with the lighter witness, not a refile. Run `./qldpc gate` first; a claim that survives it can still fall in CI, which draws its own seed, but a claim no local search ever tested falls most often.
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
