# v0.3.3 board-seeded neighbourhood sweep — 2026-12-07

## What was run

The campaign tests the board-seeded one-term neighbourhood source shipped in
code-calculus **v0.3.3** (public tag `v0.3.3`, commit `87b8067`, released 2026-12-06;
issue `unitaryfoundation/code-calculus-dev#873`). The 2026-12-05 fieldnote names
this neighbourhood as the only search that produced real frontier extensions, and
its 'what to do next' asks for exactly this source. The source rebuilds the
two-block leaders from their recorded presentations, replaces one term of a or b,
and drops a neighbour as soon as a validated witness proves it cannot reach the
board's threshold. Every surviving candidate is repackaged through `research/kit`
and put through `coordination.py gate`, which runs the trusted `validate_candidate.py`
and the staged trial ladder. Only a `submittable` survivor is a find.

The board is `origin/main` at `d8263365b` (4,429 entries). GAP-backed small-group
tables were disabled so parent loading fit the budget: 509 frontier two-block parents
rebuilt from abelian, dihedral, dicyclic, metacyclic and affine presentations
(the per-family counts are in `parents-report.json`). This is a search-control
choice, not a rule or verifier change.

An uncapped dev-tree neighbourhood campaign has been running since 2026-12-06
against the older board `c7af1e5` (frontier mode only, 400 rounds). This run
is its complement: the released tag, the current board, both modes, and the
full `validate_candidate.py` gate plus the staged ladder on every staged code.
The concurrent campaign had a `252-2-27` find in its own `finds/` directory;
`gh search prs` found no PR for it at the time of writing, so the gate still calls it
board-advancing against `origin/main`.

| lane | source mode | seed | evaluated | promising | source seconds | screened | staged | submittable |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| frontier-0 | frontier | 0 | 36 | 7 | 971.1 | 4 | 4 | 1 |
| frontier-1 | frontier | 1 | 36 | 7 | 1116.2 | 5 | 5 | 2 |
| frontier-2 | frontier | 2 | 36 | 8 | 1055.6 | 4 | 4 | 1 |
| same-d-0 | same-d | 0 | 36 | 4 | 4293.5 | 3 | 3 | 1 |
| same-d-1 | same-d | 1 | 36 | 2 | 4375.5 | 2 | 2 | 0 |
| same-d-2 | same-d | 2 | 36 | 2 | 4436.3 | 2 | 2 | 1 |

Total: 4.77 cpu-hours of the six-hour budget, 216 candidates screened.

## Findings


Reconciled ladder-held finds (one row per staged code, keyed by its checks hash):

- **find**: `[[392,10,36]]` (`fbdcf3914a`) — gate passed and the ladder held under every seed that staged it.
- **find**: `[[252,6,28]]` (`4c38937bfe`) — gate passed and the ladder held under every seed that staged it.
- **find**: `[[252,2,27]]` (`494f0724d4`) — gate passed and the ladder held under every seed that staged it.

Gate-passing codes with a validated lighter logical:

- `[[210,4,28]]` (`902f1a4908`) cut to d=26. Lightest witness kept in `research/candidates/cc-v033-frontier-0/210-4-28.json`.
- `[[210,4,28]]` (`d75f003830`) cut to d=26. Lightest witness kept in `research/candidates/cc-v033-frontier-1/210-4-28.json`.
- `[[252,4,30]]` (`361dcaf672`) cut to d=28. Lightest witness kept in `research/candidates/cc-v033-frontier-1/252-4-30.json`.
- `[[252,6,30]]` (`885a4cd0a3`) cut to d=28. Lightest witness kept in `research/candidates/cc-v033-frontier-0/252-6-30.json`.
- `[[254,2,34]]` (`0d8b44a0f3`) cut to d=33. Lightest witness kept in `research/candidates/cc-v033-frontier-0/254-2-34.json`.
- `[[254,2,33]]` (`8a86745d68`) cut to d=32. Lightest witness kept in `research/candidates/cc-v033-frontier-1/254-2-33.json`.
- `[[254,2,34]]` (`98cd85c8a0`) cut to d=31. Lightest witness kept in `research/candidates/cc-v033-frontier-2/254-2-34.json`.
- `[[320,4,32]]` (`6ea638f06c`) cut to d=30; held under a different ladder seed, which does not override a refutation. Lightest witness kept in `research/candidates/cc-v033-same-d-0/320-4-32.json`.
- `[[368,4,35]]` (`39dac917de`) cut to d=31. Lightest witness kept in `research/candidates/cc-v033-same-d-0/368-4-35.json`.
- `[[368,4,33]]` (`b86eb8daca`) cut to d=31. Lightest witness kept in `research/candidates/cc-v033-same-d-2/368-4-33.json`.

All staged candidates (gitignored working output; staged for human review, not filed):

| code | gate | ladder | staged document |
|---|---|---|---|
| `[[210,4,28]]` | not passed | cut to None | `research/candidates/cc-v033-frontier-0/210-4-28.json` |
| `[[252,2,27]]` | passed | held | `research/candidates/cc-v033-frontier-0/252-2-27.json` |
| `[[252,6,30]]` | passed | cut to 28 | `research/candidates/cc-v033-frontier-0/252-6-30.json` |
| `[[254,2,34]]` | passed | cut to 33 | `research/candidates/cc-v033-frontier-0/254-2-34.json` |
| `[[210,4,28]]` | passed | cut to 26 | `research/candidates/cc-v033-frontier-1/210-4-28.json` |
| `[[252,6,28]]` | passed | held | `research/candidates/cc-v033-frontier-1/252-6-28.json` |
| `[[252,4,30]]` | passed | cut to 28 | `research/candidates/cc-v033-frontier-1/252-4-30.json` |
| `[[254,2,33]]` | passed | cut to 32 | `research/candidates/cc-v033-frontier-1/254-2-33.json` |
| `[[320,4,32]]` | passed | cut to 30 | `research/candidates/cc-v033-same-d-0/320-4-32.json` |
| `[[368,4,35]]` | passed | cut to 31 | `research/candidates/cc-v033-same-d-0/368-4-35.json` |
| `[[392,10,36]]` | passed | held | `research/candidates/cc-v033-same-d-0/392-10-36.json` |
| `[[320,4,32]]` | passed | held | `research/candidates/cc-v033-same-d-2/320-4-32.json` |
| `[[368,4,33]]` | passed | cut to 31 | `research/candidates/cc-v033-same-d-2/368-4-33.json` |

## What did not work

- A smoke run of the constructor-source arm of v0.3.3 (`A-QUOTIENT`,
  `L-CLIFFORD-IMAGE`, `L-BRUHAT`, `L-MONOMIAL`, `L-BOOTSTRAP`, `L-SHEAF`)
  evaluated no candidates worth staging. `L-CLIFFORD-IMAGE` checked 40 stabilizer
  entries and found none CSS after single-qubit Cliffords — the board already files
  such codes as CSS. `L-BRUHAT` proposed nothing; `A-QUOTIENT` proposed one
  disconnected child. The released seeders now sample past their presets and report
  these diagnostics, so a later campaign can treat this as a measured negative.
- With GAP-backed small-group tables enabled, loading the parents alone took over
  19 minutes and never reached the first neighbour in a smoke run; the campaign
  disables them and records that in `run_contract.params`.
- The first three frontier lanes were launched before a summary-schema fix; their
  journals and reports are complete but their summary writers exited on a bad
  `screened.backend` label. The merge reads the journals, relabels the backend as
  `numpy` with the real tool recorded in each experiment's params, and uses the
  journal's spend slices for those lanes so the budget is not over-counted.
- The deep ladder is stochastic in its sampling seed: `[[320,4,32]]` was
  submittable in one lane and cut to `d = 30` in two others. The report
  reconciles by checks hash and treats any validated lighter logical as
  authoritative; a ladder hold in one seed never overrides a refutation.
- The 2026-12-05 fieldnote's warning held: a witness search at shallow depth
  overstates `d` for these n. The gate's own ladder is the arbiter; nine
  staged codes were cut below their claimed distance, with their lighter
  logicals kept for re-staging.

## Next

If one-term replacement around the current leaders is exhausted, spend the next
budget on two-term replacements (`two_term_samples` in the source), on parents the
GAP tables would rebuild, or on presentation/weight moves. A gain in `d` alone
still needs the matched-depth peer audit before any filing.

No submission, commit or PR was made: this is an unattended staging run.
