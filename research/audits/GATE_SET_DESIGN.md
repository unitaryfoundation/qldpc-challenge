# Gate-set synthesis and the addressability/architecture interface

Design note for issue #12029 (goal 5 of #11597). Everything here is either
measured by the read-only prototype `research/audits/gate_set.py` or labelled as
a proposal. The schema and verifier changes at the end were **proposals awaiting
agreement** when this note was written, each a separate Tier 1 PR. Status: T1-b
(the Pauli correction on `match`) is implemented under issue #17705, and
`verify/transversal_gates.py` and `schema/SCHEMA.md` are its specification; T1-a
and T1-c are still proposals.

## What the board's claims generate today

`uv run python research/audits/gate_set.py --all` at commit `651cf390f`
(about 8 s on one core). For every entry with gate claims it reads the top-level
`transversal_gates` block, or else legacy `circuit.gates` (the choice
`verify/transversal_gates.gate_block` makes; nine entries are still legacy while
the last migration batch, #12053, is open). It turns each single-block claim
into its 2k x 2k symplectic matrix over GF(2) on the logical qubits and sizes
the group they generate. Signs and phases are ignored, so the group is the
logical Clifford group modulo Paulis: `S` and `S^dagger` are one generator, and
`signed_s` acts as `S` on `support_a | support_b`.

| measured | value |
|---|---:|
| entries with gate claims | 166 (157 `transversal_gates`, 9 legacy `circuit.gates`) |
| single-block generators | 236: 98 `css` (qubit permutations), 63 `hadamard`, 67 `z-phase` (S, `match` S), 8 `x-phase` (`match` SHS), 0 `mixed` |
| basis-free / explicit single-block claims | 121 / 115; all 176 explicit claims (the 61 explicit CX included) reproduce from the checks (0 mismatches, 0 residual failures) |
| group order computed exactly | 166 of 166 (87 by block action, 64 cyclic, 7 on X-type classes, 7 by enumeration, 1 empty) |
| group orders | 1: 1, 2: 73, 3: 2, 4: 12, 6: 60, between 7 and 28: 16, 48: 1, 360: 1 |
| the full logical Clifford group Sp(2k, 2) | 8 entries, all k = 1 (Steane-like codes with H and S) |
| an entry with k >= 2 whose group holds a gate on one logical alone (min rank(M + I) = 1) | 1 (`codes/12-7-2-b.json`, its `match` S layer) |
| entries with k >= 2 and min rank(M + I) = 2 / >= 3 | 44 / 96 (minimum known on 150 entries; the rest are too large to enumerate) |
| stored CX claims | 63, all with the identity pattern (X_i -> X_i X'_i), so they are all the derived CX |

What this says about the tier as a gate set:

- **H and S are global.** On all 46 entries with k >= 2 that claim both `H`
  and `S`, the group has order 6: a copy of the single-qubit Clifford group
  applied to every logical at once. Wherever the minimum moved rank could be
  enumerated (40 of 46), every non-identity element moves all k logical
  dimensions. In the Gram-canonical basis the logicals split into singletons
  and hyperbolic pairs (blocks of size at most 2 on all 46), with S acting as
  CZ on each pair. `codes/512-438-4.json`, for example, carries 438 logical
  qubits and the transversal tier gives exactly 6 logical Cliffords, none of
  which addresses fewer than all of them.
- **Permutations generate small cyclic groups.** 90 entries claim only a
  `permutation`. The group is cyclic, of order 2 on 65 of them and at most 28
  on all of them. 31 of the 35 such entries with minimum moved rank 2 are
  non-local in the canonical basis: a logical permutation is not a
  permutation of logical qubits in a basis chosen without it.
- **Folds add the most structure.** The 12 entries with `match` claims
  (#12014 filed 13 of these claims on 5 entries) have orders 4 to 360. The
  three fold layers on `codes/72-12-6.json` generate a group of order 360
  whose least-moving element still moves 4 logical dimensions;
  `codes/200-40-12.json` reaches 48. The only single-logical gate found on the
  board outside k = 1 is a `match` layer.
- **Per-logical addressability is basis-dependent, so a summary must not
  store it per index.** In the canonical basis no logical of any k >= 2 entry
  is addressed alone, yet `12-7-2-b` holds a transvection: in a basis whose
  first Z logical is that transvection's vector, it is S on one logical qubit.
  The basis-invariant statement is the minimum of rank(M + I) over the group.
  Rank 1 means a transvection (a single-qubit S, or H up to a local basis
  change, on one logical). Rank 2 includes a SWAP, a CZ or CX on one pair, and
  a single-qubit order-3 Clifford.

## Q1. The gate-set object: computed on read

**Proposal: computed on read, never stored.** It is the same decision as the
derived CX of #11597, and the measurements support it:

- It is a deterministic function of the check matrices and the claims, and
  the whole board costs about 8 s. The largest entry, `512-438-4`, takes about
  2 s because the block action keeps its 3 285 points (219 blocks of at most
  2 logicals) small. No entry needs the brute-force path past 360 elements.
- A stored summary would be a second source of truth that drifts whenever a
  claim is added or migrated, as the eight migration batches and the fold
  PR (#12014) did this month.
- Only basis-invariant facts belong in it, and those are cheap: per
  generator, `kind`, `moved_rank` and `order`; per entry, the group `order`,
  `min_moved_rank` (when enumerable) and the `mode` that measured it. The
  basis-dependent facts (`global_clifford`, per-logical `addressable_logicals`)
  stay research output, because the section above shows they change with the
  basis.

The summary object, as the prototype's `analyse()` returns it, is:
`generators[]` (`gate`, `kind`, `moved_rank`, `order`, `basis_free`),
`group` (`mode`, `order`, `log2_order`, `min_moved_rank`,
`is_full_clifford_group`, `blocks`), and `block_to_block` (the derived CX, plus
any stored CX by pattern: `identity`, `permutation` with its routing cycle
type, or `general`). The CX stays derived: all 63 stored CX claims are the
identity pattern, so storing them adds nothing that `site/build.py`'s
`derived_cx_gate` does not already show.

## Q2. Where addressability and protocol operations live

**Proposal: a new optional top-level block, `logical_operations`, separate from
`transversal_gates` and from `architecture`.** `transversal_gates` keeps its
current meaning: a unitary layer the verifier checks from the check matrices
alone. Anything else goes in the new block, one record per operation:

- `id` (unique in the entry), `class`: `fold-protocol`, `mid-cycle`,
  `measurement-assisted`, `surgery`, `magic-state`, or `other`.
- `addresses`: the logical qubits acted on, as indices into the block's own
  declared `logicals` basis (required when `addresses` is not `"all"`, since
  addressability is basis-dependent).
- `logical_action`: the symplectic action in the same label grammar as
  `transversal_gates`, for a Clifford operation. `target_gate` (`T`, `CCZ`,
  `other`) for a non-Clifford one.
- `circuit`: a path under `circuits/<slug>/` for the operation's physical
  circuit when one is committed; `reference` and `notes` otherwise.
- `status`: `documented` (stated, not checked, like `architecture` today) or
  `verified` (see the staged verification below).

The block records what an operation does and to which logicals. What it costs
(qubits, rounds, fault distance, factories) stays in `architecture`, and the
two are linked by id (Q4). Nothing in `logical_operations` is ranked.

## Q3. A fold: a transversal claim or a protocol operation

The fold line files AutKit fold-transversal layers (#12013's adapter in
`research/kit/autkit_adapter.py`) as basis-free `match` claims (#12014: 13
claims on 5 entries). Its fieldnote,
`fieldnotes/2026-12-18-autkit-fold-gates-and-symmetry.md`, reports that 61 of
the 71 sampled fold layers verify only after a Pauli sign correction.

**Proposed boundary: a fold is a `transversal_gates` claim when all of these
hold, and a `logical_operations` record otherwise:**

1. it is unitary, with no measurement, ancilla or classical feed-forward;
2. it is one layer: a qubit permutation, then single-qubit Cliffords and a
   matching of two-qubit gates within the block (the `match` W <= 2 family),
   then optionally a fixed Pauli layer;
3. it maps the stabilizer group onto itself with every sign +1 once that Pauli
   layer is applied;
4. conditions 2 and 3 can be checked from the check matrices alone, as
   `verify/transversal_gates.py` does now.

A sign-corrected fold satisfies all four: a fixed Pauli layer is depth 0 in
the fault-tolerance sense and propagates no errors. So the 61 `needs_correction`
layers belong in `transversal_gates` as `match` claims with an optional Pauli
correction (proposal T1-b below), not in a protocol block. The same holds for
Y-basis folds once the `clifford` enum covers them. A fold becomes a protocol
operation when it needs a layer that is not a matching, an ancilla,
measurement-based sign fixing, or several rounds whose intermediate state
leaves the code space. A schedule dependency, such as being run mid-cycle
between syndrome rounds, also makes it a protocol operation. The prototype
already reads every `match` claim, basis-free or not, so filed folds enter the
gate set without further work.

## Q4. The interface to `architecture`

`architecture` (schema 0.7, `schema/SCHEMA.md`) costs fault-tolerant
computation beyond "the transversal gates of `transversal_gates` or legacy
`circuit.gates`", but nothing connects the two today, and no entry carries an
`architecture` block yet (0 of the board). Proposal:

- The computed gate set (Q1) is what "the transversal gates" means there. It
  is the free Clifford subgroup, and a workload's cost is what falls outside
  it.
- `architecture.gadgets[]` gains an optional `implements: [<id>]` that points
  at `logical_operations` records, so a gadget's cost is attached to a
  recorded operation and its addressed logicals.
- The verifier reports, informationally and without failing, a gadget whose
  referenced operation lies in the transversal group (its `logical_action` is
  a group element, decided by the same Schreier-Sims membership the prototype
  uses). Paying gadget cost for a free gate is worth flagging. It is not wrong.
- **Non-ranking stays an invariant.** Neither `gate_set` nor
  `logical_operations` is read by the frontier, the novelty gate
  (`gates.novelty.board_advancing`) or the score. A test asserts that adding or
  removing either one leaves the verdict and every ranking field unchanged.

## Proposed Tier 1 change (proposal only, after agreement)

Three PRs, smallest first. Each needs code-owner approval
(`.github/CODEOWNERS` for `/verify/`, `/schema/` and `/site/build.py`:
`FarLab`, `vprusso`, `MathysRennela`). Each would carry the impact analysis
AGENTS.md requires. In outline:

**T1-a: `computed.gate_set` in the verifier report.**
- *Behaviour*: the report gains a computed block, and no check or verdict
  changes. `site/build.py` shows the group order and minimum moved rank beside
  the gate badges.
- *Files*: a new `verify/gate_set.py` holding the prototype's matrix
  extraction (`generator_matrix`, `kind`), `PermGroup`, and the block
  partition. It is called from `verify/transversal_gates.verify_gates` after
  every claim verifies, and reads only verified claims.
- *Invariant*: none moves. The golden reports in `verify/validation_gate.py`
  change by the new computed field, re-recorded with `--update-golden`.
- *Tests*: Steane order 6 with min rank 1; `[[4,2,2]]` order 6 against a
  brute-force closure; `12-7-2-b` min rank 1; the order of `S_m` from
  Schreier-Sims; a budget test that the whole board stays under a fixed time.
- *Lighter alternative rejected*: computing it in `site/build.py` only. The
  site would then re-derive check-matrix linear algebra outside the pinned
  verifier, and the report, which the site already reads for gates, would not
  carry it.

**T1-b: an optional Pauli correction on `match`.** *Implemented (issue #17705).*
The rule applies to the check rows of both sides: a correction with an X part can
flip a Z check that an `S` layer fixes, which the mod-4 count below does not see.
- *Fields*: `pauli_correction: {"X": [...], "Z": [...]}`, qubit lists.
- *Validation*: the GF(2) image is unchanged, and each check row's phase gains
  (-1) for every anticommutation between the correction and the row's image.
  The existing mod-4 count becomes count + 2 * (anticommutations) == 0 mod 4.
- *Tests*: dense conjugation on `[[4,2,2]]`, `[[6,4,2]]` and Steane, as for
  `match` today. The AutKit `needs_correction` layers on `72-12-6` must verify
  with their correction and be refused without it.
- *Lighter alternative rejected*: filing these as protocol operations would put
  a unitary, verifiable layer in the unverified tier.

**T1-c: schema 0.9 `logical_operations`.**
- *Fields*: as in Q2.
- *Validation*: ids are unique; `addresses` are in range and need a declared
  basis; a Clifford `logical_action` parses in the `transversal_gates` label
  grammar; a `circuit` path resolves under `circuits/<slug>/`. A `verified`
  Clifford operation with a committed circuit is checked by simulating the
  circuit's stabilizer tableau (stim) and comparing its logical action
  modulo stabilizers. `documented` is stated only, as for `architecture`.
- *Tests*: one record per class; refusals for an out-of-range address, a
  missing basis, a bad label, a missing circuit, and a `verified` claim whose
  circuit does not induce the action.
- *Lighter alternative rejected*: extending `architecture.gadgets` with
  addressed logicals. `architecture` requires a `benchmark` block and is about
  cost, whereas an operation's existence and addressability are code facts
  that do not need a benchmark.

## Reproduce

```
uv run python research/audits/gate_set.py --all --json gate_set.json
uv run python research/audits/gate_set.py --slugs 7-1-3 4-2-2 12-7-2-b 72-12-6 512-438-4
uv run python -m pytest -q research/audits/test_gate_set.py
```
