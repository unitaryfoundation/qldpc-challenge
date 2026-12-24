# Submitting a code (agent quick reference)

This is the required read for a code submission. `AGENTS.md` (working rules), `CONTRIBUTING.md` (long form), and `research/AUTORESEARCH.md` (finding codes) are reference: read a section when a line here points at it. The rest of this page is the rules no tool enforces and the refusals the tools make.

Other tasks (circuit tier, layout, certifying or lowering a distance): `CONTRIBUTING.md`, "Which command for which task".

## Step one: find where a new code can still win

The board holds about 6,000 entries, the textbook families (the bivariate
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

`submit` files the code tier by default; `--circuit` adds the circuit tier (about six minutes more per code); circuits can be added later.

Dry runs and staging only: `--fast-trials 0` skips the accelerator tightening, so its witness comes from a shallow search. Do not file its output.

```bash
./qldpc submit code.npz --authors @yourhandle --fast-trials 0 --dry-run --json
```

Pre-validated candidates: `--no-deep` runs no distance search and files the draft's own witnesses. It refuses a draft whose sides do not each record `survived_samples` of at least 1,000,000 (CONTRIBUTING.md, "One command", has the detail and `--min-fast-trials`).

```bash
./qldpc submit research/candidates/<run>/<n>-<k>-<d>.json --authors @yourhandle --no-deep --json
```

## Attribution

- `--authors`: the human account(s) responsible — your GitHub `@handle` (bound by CI) plus any co-authors. Never a model or tool name.
- `--model`: the exact model and version that produced the code/search, not a packaging agent. Preserve a staged draft's model; list an ensemble. Required to file; `"human"` only if a person did.
- `--harness`: the tool that ran the model (e.g. `OpenCode`); keep it out of `--model`.

## Performance notes

- The first board load on a machine takes about five minutes, then about five seconds warm (`submit-batch` loads it once).
  The memo is per user and shared by every checkout and worktree (`research/kit/board_memo.py`; `QLDPC_BOARD_CACHE` overrides it).
- A full checkout is about 0.55 GB (0.3 GB `circuits/`). The sparse
  worktree in AGENTS.md, "Worktrees", is about 0.25 GB; without `.github/` the
  pre-commit hook skips the validator-integrity check.
- CI's distance gate takes about 3 min at n < 300, 14 min at 300 to 600, and 31 min (up to 99) at n >= 600; the verify job's step summary prints your entry's band before the gate starts.

`code.npz` holds `hx`, `hz` (dense 0/1 or scipy sparse). For stabilizer codes use key `s` (or `a`,`b`). The command computes n,k,d, finds the distance witness, runs the verifier, writes `codes/<n>-<k>-<d>.json`, drafts the PR body, and prints a JSON record on stdout (human prose on stderr).

Machine mode: pass `--json`. Exit code 0 = success. On failure, `res.error` names the stage, the failed checks, and a `hint` with the exact rerun command; fix and rerun, do not parse prose.

## Flags

- `--family bivariate-bicycle` — construction family tag.
- `--construction "..."` — how it was built.
- `--coords coords.npz --layers 2` — 2D layout (layers required with coords).
- `--note-file note.md` — research note staged as `notes/<slug>.md` (10 KiB cap). If omitted, the CLI warns that no note was given and ships none; submissions should always pass one.
- `--circuit` — build and verify the circuit tier too (`--no-circuit` still means the default). Gate claims: CONTRIBUTING.md.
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

The batch gates every survivor before it files any, keeps only board-advancing codes of distance at least 2 that are distinct in (n, k, d, w) and cell, from each other and from the board (issues #7564, #13536), files a distinct code of another check weight or a tighter cell whose (n, k, d) is taken under the next free suffix, and ships a generated note for a candidate without one; a failed prose pre-flight names the offending file. An exact tie is valid, and the gate's `board_advancing` labels it so because that label reads dominance only, but it is still refused. The flags (`--jobs`, `--manifest`, `--note-dir`, `--against-open-prs`, `--no-auto-slug`, `--no-stub-note`, `--no-trivial-cert`) and the record's statuses and exit code are in CONTRIBUTING.md, "Bulk submission playbook".

## Before pushing

CI refutes a distance it can beat, and it searches with its own fresh seed, so the
check to run before opening the PR is CI's own battery on your entry:

```bash
./qldpc gate codes/<slug>.json          # verify/gate_changed.py as the verify job runs it; or ./qldpc preflight --gate
```

It prints the accelerated pass time at your n first. `submit` runs the gate's pre-RIS stages (stabilizer words, circulant-GB pre-pass, orbit fold, Sisyphus search) at CI's budget and lowers the claim on a lighter logical; a search of your own is not a substitute.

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

- **Paths in notes/PR body must resolve in the PR tree.** Never cite the gitignored staging directory (it can never be the audit trail), home-directory paths, or uncommitted files. Commit the script or describe the method.
- **d-only gain over an entry** (same n,k,w) needs `--peer-audit <file>` from `research/audits/leader_audit.py pair`.
- **Dominated code** is refused, with no opt-in.
- **Implausible distance** (past Singleton, Hamming, or 1.5x Gilbert-Varshamov) is refused; `--allow-implausible-distance` overrides all but Singleton. Re-measure first.
- **CI refutes the distance** when its search beats the claim; the fix is a lower claim with the lighter witness, not a refile. Run `./qldpc gate` first, at more than one `--seed`: CI draws its own.
- **Revision** (changing an existing slug's d) must fold the old note forward (>=70% of body lines) or reclassify into `fieldnotes/`.
- **Family tag** must match `provenance.construction`; `verify/test_family_tag_consistency.py` fails a mismatch.
- **One new code per PR.** No stray files under `research/` or directories under `repro/`.
- **No `.dem` files or oversized `codes/` entries** — see `verify/check_added_blobs.py`.
- **Code artifact is one file** `codes/<slug>.json`, never a directory.
- **Hand-written `codes/` JSON** (indent 2, a misnamed file) fails `pr-checks`; `preflight` runs `verify/check_codes_format.py`, whose `--fix` rewrites it.
- **The body must match the file.** A distance is `upper_bound` until a certificate says otherwise: do not call a witnessed bound certified.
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
- Do not put a distance in the filename the JSON does not support.
- Do not open multiple PRs for the same `(n,k,d)`; run `research/kit/dedup_submissions.py` first, or let `./qldpc submit-batch` do the dedup and the frontier filter.
