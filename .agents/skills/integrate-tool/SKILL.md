---
name: integrate-tool
description: Evaluate and integrate an external tool into qldpc-challenge (a distance certifier, logical or fault-set searcher, decoder, solver or similar, as QEDist, tropidist and Sisyphus were), through staged checks for soundness, robustness, cost and trust before anything depends on it. Use when asked to try, benchmark, wire in, upgrade or promote such a tool.
---

# Integrate a tool

An outside tool earns trust in stages. Each stage ends in evidence a reviewer
can check and, usually, its own PR. Do not skip ahead: every stage below has
caught a defect, or settled an objection, that the one before it could not.

[checks.md](checks.md) is the battery: each check, its pass condition, and the
integration where it mattered. This file is the order to run it in.

All paths are relative to the repository root.

## Ground rules

- **The tool proposes, the board's code decides.** A vector or fault set counts
  only after a validator in this repository accepts it against matrices the
  repository derived itself. An exhaustion claim ("nothing lighter exists") is
  recorded at `verification.level` `solver` unless there is an artifact that
  `verify/check_certs.py` accepts as stronger.
- **Tier first.** `research/` is Tier 0. `verify/`, `.github/`,
  `pyproject.toml`, `uv.lock` and the rest of the trusted closure are Tier 1:
  `AGENTS.md`, "Two tiers of change", applies in full, including who may
  approve. Check with
  `uv run python verify/check_submission_scope.py --classify --base <base>`.
- **One stage, one PR.** Keep tool code, certificates (`certs/`), distance
  revisions (`codes/`) and the Tier 1 wiring apart.
- **Third-party code is untrusted.** Read it before running it (check A2),
  install it outside the repository checkout, and send it nothing about the
  user.
- **Report what was not measured.** Every record and PR body says which
  machine, version, budget and seed produced it, and what was left out.
- Publishing (push, PR, issue, comment) still needs the user's say-so.

## Stage 0: decide what the tool is

Write this down before any code. It fixes which checks apply and where the tool
may end up.

| Role | What it returns | What can go wrong | Furthest it goes on this evidence |
|---|---|---|---|
| Certifier | a lower bound by exhaustion, maybe a witness | a false lower bound, which nothing downstream re-checks | `solver`-level certificates; default in the weekly sweep |
| Proposer / searcher | a logical or fault set | misses; crashes; cost | the refutation gate, behind a trusted witness check |
| Helper (ranking, screening, symmetry, layout) | advice | wasted compute, biased search | `research/` only |

Then record:

1. The question it answers that the repository cannot, or answers more cheaply,
   and the incumbent it is compared with (`verify/certify.py`,
   `verify/sat_certify.py`, `circuit_tools.ris_dem`, `gf2_fast`, or an
   earlier integration).
2. Its scope and hard limits: CSS or stabilizer, caps on `n` and `d`, code or
   circuit distance, platforms.
3. A tracking issue draft with the stages as a plan.

Stop here if there is no gap it fills.

## Stage 1: intake and adapter (Tier 0)

Run checks **A** (provenance and safety), then write:

- `research/kit/<tool>.py`: conversion between the board's JSON and the tool's
  input, and how to find the executable. The tool stays optional: nothing
  imports it at module load, and its absence skips tests or raises an error
  naming the install step.
- For a certifier, `research/certs/<tool>_certify.py`, mirroring
  `research/certs/tropidist_certify.py` and `qedist_certify.py` so the sweep
  can route to it.
- For a searcher, a script under `research/audits/` that runs it outside the
  gate, like `sisyphus_circuit_sweep.py`.
- Tests with a stand-in executable for every outcome, plus at least one real
  end-to-end run that skips when the tool is absent.

Do not add a dependency to `pyproject.toml` here. Use
`uv run --with <package>==<version>` or an external checkout.

## Stage 2: correctness and robustness

Run checks **B** (soundness) and **C** (failure behaviour). **Any
contradiction with a trusted result stops the integration** until it is
explained; keep the input and the returned vector, and report it.

## Stage 3: benchmark

Run checks **D** against the incumbent on the same entries, machine, budget and
thread count. Write `fieldnotes/<date>-<tool>-<topic>.md` with the table,
the failures, the limits, and a recommendation, including "do not adopt" or
"route only this class to it".

## Stage 4: sweep at scale, outside the gate

Run checks **E** over every entry the tool would act on, smallest first, on a
machine shaped like the one it will run on. Commit the compacted record and the
durable results (certificates, witnesses). File what it found as separate PRs:
certificates under `certs/`, over-claims through the route in
`CONTRIBUTING.md`, "Correcting a distance already on the board" (for circuits,
the circuit-tier refutation binding).

This stage produces the numbers that set every budget and timeout in stage 5.
A constant with no measurement behind it is a guess, and the PR must say so.

## Stage 5: promote (Tier 1, on explicit maintainer instruction only)

Needed when a workflow, the gate, a schema or a dependency changes. Without an
instruction naming the change, stop and report what the sweep supports.

Choose the smallest promotion that fits the evidence: opt-in backend, then
default in the scheduled sweep, then blocking in the gate. Run checks **F**
(and **G** for the gate), then follow `AGENTS.md`, "Working on the repo
itself", for the validation gate and manifest re-pin.

The PR body carries the four-item Tier 1 impact analysis from `AGENTS.md`, the
stage 4 numbers, what is deliberately left to the reviewers, and a "Still not
measured" section.

## Stage 6: follow through

Run checks **H**: documentation and copy, the first scheduled run, aligning the
kit's screens with the gate, and the rule for version bumps.

## Reporting

After each stage, tell the user:

- the checks run, each `pass`, `fail`, `not run` or `not applicable`, with the
  command or record behind it;
- contradictions and failures first;
- the furthest promotion the evidence supports, and what the next stage needs.

A check that was not run is never reported as passing.
