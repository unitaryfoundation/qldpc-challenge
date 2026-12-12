---
title: "QEDist-RS (Rust) exact-solves 204-18-18 in 0.42 s where QEDist 0.1 timed out at 90 s; both time out above cutoff 20 on high-d entries: adopt as opt-in Tier 0 CSS backend, do not promote past the license"
date: 2026-12-12
author: "@MathysRennela"
model: "Muse Ember 1.1"
topics: [certification, QEDist, QEDist-RS, Rust, benchmark, exact-distance, routing]
related:
  - 2026-11-15-qedist-vs-tropidist-benchmark.md
  - 2026-11-15-qedist-exact-distance-audit.md
  - 2026-12-07-qedist-expanded-vs-tropidist-above-d65.md
---

## Question

Upstream QEDist now ships QEDist-RS, a standalone Rust CSS solver
(`qedist-cli`) beside the Python/C++ package this board integrates. Upstream
reports a 161.6x geometric-mean speedup over its own Python `css` profile on
50 codes (32 threads, profile-guided build, Python whole-command time divided
by Rust internal certification time). This note measures QEDist-RS against
the board's incumbent, QEDist 0.1, before any adoption decision, as stages
0 to 3 of the `integrate-tool` skill ask. The Rust backend is wired into
`research/kit/qedist.py` and `research/certs/qedist_certify.py` behind
`--backend rust` in the same change; the Python backend stays the default.

## Setup

- **Tools.** QEDist-RS `qedist-cli 1.0.0` at github.com/yeon-lee/QEDist
  @ dd6a78c85ea3 (no release tags upstream, so the commit is the pin),
  built with `cargo build --release --locked` in a clean
  `rust:1.93-bookworm` container. Incumbent: QEDist 0.1 @ aeb7006 in a venv.
  Both installed outside the checkout; upstream code was read before it ran
  (check A2): the Rust workspace depends only on serde, serde_json and
  crossbeam-deque (17 locked packages), contains no network or subprocess
  calls in the CLI/core crates, and writes only its output and cache files.
- **Build cost (check A5, measured).** A clean release build is expensive:
  the engine crate is one very large rustc invocation, and the first build
  was OOM-killed (SIGKILL) in the CLI crate's LTO phase while a second
  build competed for memory. Resumed alone with the engine cached, the
  build took 54m30s of cargo-reported time on this 6-core host; the binary
  is 101 MB. Budget for this in any automation.
- **License (check A3, blocking for promotion).** The Python package is MIT.
  All project-owned Rust code is under the QEDist Research License 1.0:
  noncommercial research and teaching use is permitted (including publishing
  certificates it produces), but use by or on behalf of a for-profit entity
  needs a separate written agreement with the author. That is compatible
  with opt-in research use here, and it is the reason this integration stops
  at Tier 0: no gate, sweep or CI default may depend on QEDist-RS without a
  maintainer decision (and likely an agreement) first.
- **Matched comparison (check D1).** Same converted input JSON
  (`challenge_to_qedist`, stored witnesses included), same cutoff, 4
  threads/workers, 90 s wall budget, whole-command timing for both tools,
  run sequentially on an idle machine (AMD Ryzen Embedded R2544, 6 cores,
  14 GiB, Linux). Python state was warmed first (first use compiles its C++
  engine, ~6 s, excluded). Rust ran `--protocol w30-auto`, the documented
  fast protocol. No PGO build (upstream's 161.6x used one), so the Rust
  numbers here are conservative relative to upstream's.
- **Sample (check D2).** Two synthetic known answers (Steane [[7,1,3]],
  [[4,2,2]]) and ten board CSS entries from n=10 to 560, d=3 to 68,
  including `204-18-18` (both tools failed it in the 2026-11-15 benchmark),
  the asymmetric `107-33-7` (d_X=10, d_Z=7), `395-10-32` at cutoff 31, and
  two high-distance entries at cutoff 20 (`544-20-68`, `544-8-64`). Full
  per-run record: `research/audits/qedist_rs_benchmark-2026-12-12.json`.

## Results (checks B1, B6, B7, D3)

Zero contradictions. Every exact distance both tools returned agrees with
the other and with the board claim (7 of 7 comparable pairs), and the
synthetic answers match brute force (Steane 3, [[4,2,2]] 2, by exhaustive
community check) and upstream's bundled [[144,12,12]] example (12).

| entry | cutoff | QEDist 0.1 (90 s) | QEDist-RS w30-auto | ratio |
|---|---:|---|---|---:|
| steane [[7,1,3]] | 2 | exact 3, 0.23 s | exact 3, 0.004 s | 58x |
| [[4,2,2]] | 1 | exact 2, 0.12 s | exact 2, 0.005 s | 23x |
| 10-2-3-b | 2 | exact 3, 0.12 s | exact 3, 0.005 s | 25x |
| 144-12-12 | 11 | exact 12, 0.15 s | exact 12, 0.013 s | 12x |
| 90-12-12 | 11 | exact 12, 1.59 s | exact 12, 0.031 s | 51x |
| 107-33-7 | 6 | exact 7, 7.70 s | exact 7, 0.18 s | 43x |
| 560-224-10 | 9 | exact 10, 0.62 s | exact 10, 0.039 s | 16x |
| 204-18-18 | 17 | incomplete, >90 s (67.9M nodes) | exact 18, 0.42 s | >216x |
| 395-10-32 | 31 | incomplete, >90 s | timeout, >90 s | — |
| 544-20-68 | 20 | incomplete, >90 s | timeout, >90 s | — |
| 544-8-64 | 20 | incomplete, >90 s | timeout, >90 s | — |

Geometric mean on the seven pairs both completed: 28x (startup-dominated
at the small end; the completed-pair median is 0.23 s Python vs 0.013 s
Rust). Peak memory spot checks: Rust 16.6 MB on `204-18-18`; Python's main
process 24 MB on `90-12-12` (GNU time does not sum its workers).

## Where it loses, and why (checks D4, D5, C4)

- **High cutoffs stay hard for both.** At cutoff 31 (`395-10-32`) and
  cutoff 20 on the two d>=64 entries, neither tool proves anything in
  90 s; a single-cutoff timeout reports no lower bound from either tool, so
  partial progress needs the ascending-cutoff ladder (the adapters'
  existing shape), not one long run. The 2026-12-07 routing of d > 65 to
  tropidist stands.
- **The win is algorithmic, not just Rust.** QEDist-RS's default `P0`
  protocol walks the same search tree as the Python engine — identical
  node counts on `90-12-12` (1,277,197) — and exact-solves `204-18-18` in
  24.4 s where Python needs >90 s: roughly a 4x language speedup.
  `w30-auto` adds the frontier/stripe reductions (29k nodes on
  `204-18-18`) and is worth a further ~60x there.
- **Auto-discovered symmetry is part of the win.** With `--no-symmetry`,
  `w30-auto` needs 34.3 s on `204-18-18` (82x worse) and 0.36 s on
  `90-12-12` (12x worse), yet still beats the Python timeout on the former.
  Disabling the Python-side doubt: Python *with* supplied Tanner-graph
  symmetry generators still times out on `204-18-18`, so the gap is not an
  input asymmetry in this benchmark. The tool verifies every symmetry it
  uses against the stabilizer spaces.
- **Its `--timeout` is advisory (check C4).** On the cutoff-20 timeouts
  Rust returned at 92.2-92.7 s against a 90 s `--timeout`. The adapter in
  `research/kit/qedist.py` therefore enforces its own deadline
  (`--timeout` plus a grace, default 10 s) and SIGKILLs the whole process
  group; a killed sector records TIMEOUT with no bound proved.
- **CSS only.** The Rust CLI refuses stabilizer JSON (exit 2, one-line
  error). General stabilizer and circuit fault distance stay on the
  Python package. Exit codes 0/10/75 carry results on the real binary
  (verified: witness-open cutoff exits 10); anything else is an error.

## Checks summary (integrate-tool battery, stages 0-3)

- A1 pin: pass (dd6a78c85ea3 stamped into certificates via the checkout
  walk, verified end to end). A2 audit: pass (no network/subprocess in the
  CLI/core; deps above). A3 license: **fail for promotion** (Research
  License 1.0; opt-in research use only, see above). A4 maturity: pass with
  note (repo a month old, 648 Rust tests, ubuntu+macos CI; single-author
  project, one credited Rust contributor). A5 build: pass with cost
  (clean-container build reproduced; >1 h class on 6 cores, OOM if builds
  run in parallel on 14 GiB).
- B1 known answers: pass (above, plus real-binary adapter runs).
  B2 witness re-verification: pass (shared post-processing in
  `research/certs/qedist_certify.py` re-checks every returned vector with
  `verify/heuristic_distance.py`; a refutation through the real binary
  stores a re-verified weight-3 Steane logical). B3 negative controls:
  pass (stand-in executable: bad witness refused, trivial/wrong-weight
  vectors never become results; removing the validator call fails the bad-
  witness test). B4 encoding: pass (per-sector runs; asymmetric
  `107-33-7` certifies X=10 and Z=7 exactly through the adapter — this
  needed per-side cutoffs, which the Rust path now uses; the Python path's
  single-cutoff convention is unchanged). B5 hints: pass (symmetries
  verified by the tool; supplied-generator refusal retries without them).
  B6 independent cross-check: pass (brute force on both synthetics; board
  claims on all completed entries). B7 board agreement: pass (7/7 exact
  pairs agree; `204-18-18`'s exact 18 confirms its claim where the
  incumbent could not). B8 level: pass (solver-tier records; the exact
  Rust certificate validates against `schema/cert.schema.json`).
- C1 exits: pass. C2 outcomes: pass (exact/partial/timeout/refuted/error
  distinct per sector, stand-in and real). C3 one-line errors: pass.
  C4/C5 deadline and kill path: pass in the adapter (measured overshoot of
  the tool's own timer is why the wrapper exists; kill tested on a real
  sleeping stand-in process group). C6 resume/ladders: partial — ladder
  works end to end on the real binary (fresh run per rung; the adapter
  does not use the tool's checkpoint/resume, so no state can mismatch).
  C7 boundaries: pass (stabilizer refused; cutoff caps unchanged from the
  Python path). C8 missing tool: pass (fails closed naming the cargo
  build). C9 findings kept: pass (refuting vectors stored in the record).
  C10: pass (tests use synthetic Steane, not board slugs' distances).
- D1-D5: pass as measured above. D5 optional inputs: symmetry and protocol
  ablated. Not measured: PGO build (upstream's number includes it), thread
  scaling beyond 4, LP-profile inputs, and any entry where Python is known
  to win.

## Recommendation

Adopt QEDist-RS as the **opt-in** CSS backend in the research certifier
(this change: `--backend rust`, Python remains default, stabilizer stays
Python, `routed_certify.py` routing unchanged). It exact-solves entries
the incumbent cannot (`204-18-18`) and is 12-50x faster where both finish.
Do not promote it to any default, gate or CI path (stages 4-5): the
Research License needs a maintainer/legal decision first, the build cost
is an hour-class liability for a runner, and no sweep at scale has run.
Next measurement before revisiting routing: a stage-4 sweep of the CSS
entries the weekly certifier would send to QEDist, with the ladder (not
single cutoffs) so timeouts still yield proved bounds; reopen the d > 65
routing only if Rust proves bounds there the Python expanded engine and
tropidist do not.
