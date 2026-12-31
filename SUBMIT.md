# Submitting a code (agent quick reference)

This is the required read for a code submission. `AGENTS.md` (working rules), `CONTRIBUTING.md` (long form) and `research/AUTORESEARCH.md` (finding codes) are reference: read a section when a line here points at it. The rest is the rules no tool enforces and the refusals the tools make.

Other tasks (circuit tier, layout, certifying or lowering a distance): `CONTRIBUTING.md`, "Which command for which task".

## Step one: find where a new code can still win

The board holds about 6,000 entries; the textbook bivariate bicycles ([[72,12,6]], [[90,8,10]], [[144,12,12]] and their relatives) are present or dominated at weight 6, and a dominated code is refused, not merged. So before any search:

```bash
./qldpc targets --stale --compact        # the twelve cells, stalest first: size, nondominated count, best kd2/n, last moves
./qldpc targets --cell weight-8/unrestricted --n 200   # what a code at that blocklength must beat in one cell
./qldpc targets --claim weight-8/unrestricted          # say where you are aiming, so two sessions do not build the same ladder
```

The listing is regenerated from the live board each run. A stale or thin cell is measurably open, but the listing does not say whether that is because nobody looked or because it is hard. The kit's default samplers do not reach the efficiency frontier (`research/QUICKSTART.md`, the sweep paragraph), so widen a sampler or aim at a cell before drawing thousands of candidates.

## Happy path

```bash
./qldpc submit code.npz --authors @yourhandle --json
```

`submit` files the code tier by default; `--circuit` adds the circuit tier (about six minutes more per code), and circuits can be added later.

By default `submit` deep-gates the claim before writing or filing: it runs the gate's pre-RIS stages (stabilizer-word check, circulant-GB pre-pass, orbit fold and, from 100 qubits, the Sisyphus search) before the accelerator pass, on every filing search path including `--reuse-witnesses` and stabilizer codes, and refuses to write or open a PR when the Sisyphus search cannot run (install it with `uv sync --extra research`).

Explicit fast path for iteration and bulk screening: `--quick` is shorthand for `--no-structural` (no gate pre-RIS stages) and `--fast-trials 0` (no accelerator tightening); `--no-structural` alone skips only the pre-RIS stages and keeps the accelerator pass. A plain `--dry-run` is also an iteration fast path and skips the pre-RIS stages unless `--deep-gate` asks for the gated preview (`submit-batch --jobs` passes it for its gating pass). The PR body records that the claim was not deep-gated; do not file its output as a final claim.

```bash
./qldpc submit code.npz --authors @yourhandle --quick --dry-run --json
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

Board load, checkout size and CI gate timing: `CONTRIBUTING.md`, "Tips".

`code.npz` holds `hx`, `hz` (dense 0/1 or scipy sparse); stabilizer codes use key `s` (or `a`,`b`). The command computes n,k,d, finds the witness, runs the verifier, writes `codes/<n>-<k>-<d>.json`, drafts the PR body, and prints a JSON record on stdout (human prose on stderr).

Machine mode: pass `--json`. Exit code 0 = success. On failure, `res.error` names the stage, the failed checks and a `hint` with the exact rerun command; fix and rerun, do not parse prose.

## Flags

- `--family bivariate-bicycle` — construction family tag.
- `--construction "..."` — how it was built.
- `--pr-title "Add [[50,34,3]]: C-DELETE-CHECK of 51-34-4"` — the PR title and commit message, when the default `Add [[n,k,d]] <descriptor>` hides the rule and parents a reviewer reads first. The default descriptor is `--construction`, else `--family`, else the draft's own, so a staged candidate filed with `--no-deep` still names its construction; a title that names only `[[n,k,d]]` is refused.
- `--coords coords.npz --layers 2` — 2D layout (layers required with coords).
- `--note-file note.md` — note staged as `notes/<slug>.md` (10 KiB cap); always pass one (else the CLI warns and ships none).
- `--circuit` — also build and verify the circuit tier (`--no-circuit` is the default). Gate claims: CONTRIBUTING.md.
- `--open-pr` — create branch, commit, push, open the PR.
- `--base-ref origin/main` — independent PRs from one checkout.
- `--slug 32-14-4-b` — suffixed slug when (n,k,d) collides; `--auto-slug` picks the next free one when the colliding code differs (a same-code collision is a revision, checked as one).
- `--stub-note` — with no `--note-file`, stage a generated note (the run's own data, each unrecorded section saying so, no placeholders) for `--open-pr` to ship.
- `--dry-run` — build + verify, write nothing; the record carries the full `doc`.

## Bulk submission

One command for a batch (issue #7449). It loads every candidate, drops duplicates inside the batch (the same code, or a probable permutation of one) and codes already on the board, runs each survivor through `submit` with the shared flags, and with `--open-pr` files each as its own PR from `--base-ref` (default `origin/main`):

```bash
./qldpc submit-batch research/candidates/<run>/*.json --authors @yourhandle --open-pr --json --summary-file batch.json
```

The batch gates every survivor before filing any and keeps only board-advancing codes of distance at least 2, distinct in (n, k, d, w) and cell from each other and the board (issues #7564, #13536). An exact tie is refused though the gate labels it `board_advancing`. A distinct code whose (n, k, d) is taken gets the next free suffix; a missing note is generated. The flags (`--jobs`, `--manifest`, `--note-dir`, `--against-open-prs`, `--no-auto-slug`, `--no-stub-note`, `--no-trivial-cert`), statuses and exit code are in CONTRIBUTING.md, "Bulk submission playbook".

## Before pushing

CI refutes a distance it can beat, and it searches with its own fresh seed, so the check to run before opening the PR is CI's own battery on your entry:

```bash
./qldpc gate codes/<slug>.json          # verify/gate_changed.py as the verify job runs it; or ./qldpc preflight --gate
```

It prints the accelerated pass time at your n first. `submit` runs the gate's pre-RIS stages (stabilizer words, circulant-GB pre-pass, orbit fold, Sisyphus search) at CI's budget and lowers the claim on a lighter logical, including under `--reuse-witnesses` and on stabilizer codes; a search of your own is not a substitute. The Sisyphus search needs the `research` extra (`uv sync --extra research`) and refuses to write or open a PR for a code of 100 or more qubits when it cannot run, unless you explicitly asked for the fast path (`--quick` or `--no-structural`); `--dry-run --deep-gate` refuses the same way, while a plain `--dry-run` skips the pre-RIS stages as an iteration fast path.

```bash
verify/prepush_prose_check.sh <body.md>
```

or the full sweep:

```bash
./qldpc preflight --body-file <body.md>
```

Both must exit 0. In a fork, add `upstream` first: `git remote add upstream https://github.com/unitaryfoundation/qldpc-challenge.git && git fetch upstream`.

## Common failure modes

- **Paths in notes/PR body must resolve in the PR tree.** Never cite the gitignored staging directory, home-directory paths or uncommitted files; commit the script or describe the method.
- **Refused outright:** a dominated code (no opt-in); a code that smaller entries of its cell match side by side at certified distances (no opt-in; `TRACKS.md`, "Codes side by side"); an implausible distance past Singleton, Hamming or 1.5x Gilbert-Varshamov (`--allow-implausible-distance` overrides all but Singleton — re-measure first); and a d-only gain over an entry (same n,k,w) without `--peer-audit <file>` from `research/audits/leader_audit.py pair`.
- **The distance claim.** CI refutes a distance its search can beat; the fix is a lower claim with the lighter witness, not a refile (run `./qldpc gate` first, at more than one `--seed`). A distance is `upper_bound` until a certificate says otherwise, so the body must match the file: never call a witnessed bound certified.
- **Revisions and renames.** A revision (changing an existing slug's d) must fold the old note forward (>=70% of body lines) or reclassify into `fieldnotes/`; a deleted or renamed code leaves `research/provenance/derived.json` stale, so run `uv run python research/derive_provenance.py --top-up` and commit it in the same PR. Repoint any entry whose `provenance.clifford_relabel_of` names the old slug, changing nothing else in it.
- **Family tag** must match `provenance.construction`; `verify/test_family_tag_consistency.py` fails a mismatch.
- **The PR title.** `Add [[n,k,d]]` alone names no code. The default title appends the construction, else the family, read from `--construction`/`--family` or the draft's own; a title that is only `Add [[n,k,d]]` while the entry carries a family is refused. `--pr-title` overrides the default.
- **One new code per PR.** No stray files under `research/` or directories under `repro/`.
- **The `codes/` artifact.** One file `codes/<slug>.json`, never a directory; no `.dem` files or oversized entries (`verify/check_added_blobs.py`); a hand-written JSON (indent 2, a misnamed file) fails `pr-checks`; `preflight` runs `verify/check_codes_format.py`, whose `--fix` rewrites it.
- **Notes.** A note named `<n>-<k>-<d>.md` states its own `[[n,k,d]]` first and follows the sections of `notes/TEMPLATE.md`; a fieldnote you add credits your own GitHub handle in its frontmatter `author:` line (CI passes `--pr-author` to the prose check).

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
