# The battery

Mark each check `pass`, `fail`, `not run` or `not applicable`, with evidence.
"Seen in" names where the check came from; read that PR or issue when the check
is unclear. PR and issue numbers are this repository's.

## A. Provenance and safety (stage 1)

| # | Check | Pass when | Seen in |
|---|---|---|---|
| A1 | Pin | An exact release or commit is used everywhere, and every result record names it. A version string alone is not enough for a tool with no release tag: stamp the commit. | #6867, #6869 |
| A2 | Code audit | The code that will run has been read for network access, subprocesses, `exec`/`eval`, native loading and file writes outside its output. For a package, the artifact audited is the one whose hash gets locked. | review of #7264 |
| A3 | License and source | License recorded and compatible; paper and repository cited. | #4719, #7264 |
| A4 | Maturity | Age, authors, release churn and upstream test coverage noted, along with the dependencies it pulls in and their size. | review of #7264 |
| A5 | Build | Installs from a clean machine, including whatever compiles on first use; platform differences (no OpenMP, different process start method) written down. | #5115, `research/certs/README.md` |

## B. Soundness (stage 2)

| # | Check | Pass when | Seen in |
|---|---|---|---|
| B1 | Known answers | Small codes with known distance come out right: for example Steane, [[4,2,2]], [[5,1,3]] for stabilizer support, and the solved cases of `verify/validation_gate.py` the tool can take. | #4722, #6869 |
| B2 | Witness re-verification | Every returned vector is re-checked by this repository's validators (`verify/heuristic_distance.py`; `circuit_tools.witness_errors` for fault sets): right weight, right syndrome, nontrivial. A rejected one is an error or is reported as rejected, never silently shown as a result. | #4719, #7264 |
| B3 | Negative controls | Deliberately bad answers from a stand-in tool (trivial logical, wrong weight, repeated or out-of-range index) are each refused, and removing the validator call makes the test fail. | #7264 |
| B4 | Encoding | Any reduction (side convention, Pauli weight as three mechanisms, merged mechanisms, index mapping) is argued in the module or PR and tested, including asymmetric entries with d_X != d_Z. | #4716, #6869 |
| B5 | Untrusted hints | Optional structure (symmetries, layouts) is verified by the tool or by us before use, a wrong hint is refused, and the record says what was supplied. | #6869 |
| B6 | Independent cross-check | Results agree with means that share nothing with the tool: brute force where feasible, a different solver on a different formulation, randomized search at a stated budget. Report confirmed, contradicted and unconfirmed counts; unfinished is not agreement. | #5078, #4939 |
| B7 | Agreement with the board | On entries that already have trusted or earlier-tool verdicts, zero contradictions; every disagreement with a claim is backed by a re-verified witness. | #4939, #6929 |
| B8 | Level | Each result claims only what it carries: exhaustion with no replayable artifact is `solver`; a timeout proves at most the bound the tool completed. `verify/check_certs.py` accepts every record. | #4808, #7109 |

## C. Failure behaviour (stage 2)

Stand-in tools do not find the bugs that only the real one shows. Run these on
real entries as well as in tests.

| # | Check | Pass when | Seen in |
|---|---|---|---|
| C1 | Exit codes | Each documented code is read for what it means; "lighter witness found" and "budget exhausted" may be non-zero and still carry results. | #6869, #7504 |
| C2 | Outcomes | exact, partial, timeout, refuted and error are distinct, in both the CSS and stabilizer paths. | #7503 |
| C3 | Error messages | A failure is one line that names the error. | #7503 |
| C4 | Time limit | The limit is measured, not assumed. If advisory, the wrapper kills at a stated deadline and keeps whatever was proved. | #7404, #7430 |
| C5 | Kill path | The whole process group dies, tested on the real worker pool, not only a stand-in; reading a dead child's pipes cannot hang; the kill is logged. | #7264, #7475 |
| C6 | Resume and ladders | Each rung or cutoff has its own state; resuming at a filed lower bound works through every caller (signatures and CLI flags match). | #6869, review of #6268 |
| C7 | Boundaries | d = 1, the tool's `n` and `d` caps and unsupported code types are skipped or refused with a reason, and routing at each cap is tested. | #6869, #7109 |
| C8 | Missing tool | Tests skip cleanly; a path that depends on the tool fails closed with the install command. | #7264 |
| C9 | Findings are kept | A refutation stores the vector itself, not only its weight. | #6929 |
| C10 | Repository tests | Tests assert the tool's layer, not a board entry's current distance or slug, since revisions rename entries. | #6243 |

## D. Benchmark (stage 3)

| # | Check | Pass when | Seen in |
|---|---|---|---|
| D1 | Matched comparison | Same entries, machine, wall budget and threads as the incumbent; random tools seeded; version of each recorded. | `fieldnotes/2026-11-15-qedist-vs-tropidist-benchmark.md` |
| D2 | Spread of sample | Several families, sizes and distances, including the largest and densest inputs and some known to be hard. | review of #7264 |
| D3 | Results | Completed, exact matches, mismatches, median and total time, and every failure. | #5820 |
| D4 | Limits | What it cannot do and where it loses, with the routing rule that follows. | `fieldnotes/2026-11-06-tropidist-backend-benchmark.md` |
| D5 | Optional inputs | The effect of each speed-up measured with it on and off, including inputs where it does nothing. | #6867 |

## E. Sweep at scale (stage 4)

| # | Check | Pass when | Seen in |
|---|---|---|---|
| E1 | Coverage | Every eligible entry is attempted or listed with its skip reason. Check skip rules written for the incumbent: they may not apply. | #6869, #7109 |
| E2 | Outcome counts | exact, partial (with gap to the claim), timeout, refuted, error; errors explained, not just counted. | #6928, #7503 |
| E3 | Time | Set-up (including cold compilation) apart from search; median, 90th percentile and maximum; time to first find. | #7285 |
| E4 | Memory | Peak over the whole process group (proportional set size on Linux), on the largest inputs. | #7280, #7285 |
| E5 | Stability | Crashes, OOM kills and hangs on the target OS and runner shape, including fork after JIT or native initialisation. | review of #7264 |
| E6 | Misses | For a randomized searcher, how often it fails to reach a weight known to exist. Surviving it is not proof. | #7285 |
| E7 | Reproducible record | Names entries, versions, seeds, budgets, threads and hardware; resumable; compact, per `AGENTS.md`. Say what a wall-clock stop makes non-reproducible. | #7285 |
| E8 | Finds filed | Certificates and corrections go in separate PRs, re-checked against `main`, with witness provenance; entries that moved during the sweep are dropped. | #6928, #7110, #7298 to #7356 |

## F. Promotion to a workflow (stage 5)

| # | Check | Pass when |
|---|---|---|
| F1 | Rollout | Opt-in before default; the fallback on tool error or unsupported input is defined and tested. |
| F2 | Clean-runner install | The pinned fetch and a one-entry smoke run succeed on the runner, or the PR says they have never run there. |
| F3 | Job budget | Worst-case time per entry, including grace and fallbacks, fits the job timeout. |
| F4 | Previous behaviour | The old backend stays selectable and its output is unchanged. |

Seen in #4719, #4757, #5115 and #6868.

## G. Additions for the gate (stage 5)

All of E must have been run on the runner's shape first (#7280 and #7285 were
required before #7264 could block a submission).

| # | Check | Pass when |
|---|---|---|
| G1 | Trust | The tool only proposes; a trusted check on trusted inputs decides. A wrong answer can cost a missed refutation and never create a false one. |
| G2 | Isolation | Separate process and process group, killed at limit plus a grace set from measured set-up time. |
| G3 | Fail closed | Missing package, non-zero exit, kill and malformed output each fail the entry with a message that says how to reproduce. No silent fallback. |
| G4 | Budget | Limits and size thresholds come from the sweep record; the cost of an honest entry, of a hang, and of a PR at its largest is stated against the job timeout. |
| G5 | False rejections | Honest entries pass end to end, and a known over-claim is refused, on the real gate. |
| G6 | Dependency | Exact pin, hashes in `uv.lock`, the extra that CI already installs, and the local reproduce command works. |
| G7 | Verdicts | `verify/validation_gate.py` exits 0; changed goldens are intentional and explained. |

## H. Follow-through (stage 6)

| # | Check | Pass when | Seen in |
|---|---|---|---|
| H1 | Documentation | The README of the directory it lives in documents commands, trust level and limits. | #6269 |
| H2 | Stale copy | `TRACKS.md`, `schema/SCHEMA.md`, `site/`, the certification queue text and the cost tables no longer say the capability is missing; solver verdicts are labelled as such. Parts of this list are Tier 1. | #5078 |
| H3 | First live run | The first scheduled or gated run is read, and its errors filed. | #7503 |
| H4 | Same tool upstream of the gate | The kit's screens use what the gate uses, or the gap has an issue. | review of #7264 |
| H5 | Version bumps | A new pin repeats B and the affected part of E before it merges. | #7264 |
