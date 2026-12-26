# RFC 0003: optional Pauli correction on `match` transversal gates

Status: implemented under issue #17705, with the field `pauli_correction:
{"X": [...], "Z": [...]}` instead of the flat `correction` list below, and still
under schema version 0.8; `schema/SCHEMA.md` is the specification. The rest of
this document is the original draft, for maintainer design review. Tier 1 when
implemented: it changes what the verifier accepts in `schema/code.schema.json`, `verify/transversal_gates.py`
and the related tests (and possibly site rendering). This document is Tier 0.

## The gap

The verified-gate tier accepts `match` claims: a W <= 2 diagonal layer with `S`
on a `support` and `CZ` on a disjoint matching `pairs` (`clifford: "S"`), or its
Hadamard mirror `SHS` + `CZ#` (`clifford: "SHS"`). The verifier requires the
layer to preserve every stabilizer generator with the **exact +1 phase**
(`|check & support| + 2 * matched pairs inside check` == 0 mod 4).

Fold-transversal gates constructed from involutive code automorphisms
(arXiv:2612.29357, section 4.4) are exactly such layers *followed by a Pauli
correction*:

- ZX-duality involution: `S` on fixed points, `CZ` on paired qubits, then
  `Z(u)`;
- its Hadamard mirror: `sqrt(X)` on fixed points, `XCX` on pairs, then `X(v)`.

The Pauli correction flips the `-1` signs on the checks that the bare layer
sends to minus a stabilizer. Without a field for it, the bare layer fails the
verifier's mod-4 phase condition and cannot be claimed.

AutKit 0.1.0 (pinned in the companion research-helper PR) already supplies the
corrections explicitly in its `physical_ops`. On a bounded 19-entry sample of
no-gate board-record CSS entries (7 families, `20 <= n <= 200`, 10 s per
entry), 71 fold layers were found: 10 were sign-correct and are now filed, while
**61 needed a Pauli correction**. On `codes/72-12-6.json` 11 of 14 fold layers
needed one; the same was true for all five sampled fold layers on quantum
Tanner `36-2-6-b` and pair-partition `108-18-7`.

## Proposed schema and verifier extension

Add one optional field to a `match` object:

```json
{
  "gate": "match",
  "clifford": "S",
  "support": [0, 1, 2],
  "pairs": [[3, 4]],
  "correction": [0, 5, 7]
}
```

- `correction` is a list of distinct qubit indices below `n`.
- For `clifford: "S"`, it means a Z-type Pauli product on those qubits; for
  `clifford: "SHS"`, an X-type Pauli product. The claimed physical gate is the
  layer followed by that Pauli product (the order is immaterial for its
  conjugation action on Paulis, which differs at most by a sign).
- The field is allowed only on `gate: "match"`; `permutation`, `H`, `S`, `CX`
  are unchanged. Entries without `correction` keep their current meaning.
- The extension is a new schema version (`0.9`), following the pattern of
  0.8's top-level `transversal_gates`; older entries remain valid unchanged.

Verifier changes in `verify/transversal_gates.py`:

1. `_match_errors` checks that `correction` is a list of distinct in-range
   qubits and returns it alongside the parsed support/matching.
2. The GF(2) image (`_image`) is unchanged: a Pauli correction changes signs,
   not symplectic vectors.
3. The phase check for a check row `a` becomes
   `|a & support| + 2 * (#pairs inside a) + 2 * |a & correction| == 0 (mod 4)`,
   on the X checks for `S` and the Z checks for `SHS` (the current condition is
   the `correction` empty special case). Everything else — stabilizer
   membership, non-triviality / basis-free action, logical action — stays as
   it is; a Pauli correction does not change the logical symplectic action
   modulo Paulis.
4. `computed` can report `correction_size`; the site's display label can name
   the correction size without changing any ranking or filter.

Worked example: a `72-12-6` fold layer from AutKit has `S` on 12 fixed points
with 30 CZ pairs and a Z correction; the bare layer has residue 2 on some X
checks and the correction makes the residue 4/0, so the corrected gate passes
while the bare layer is refused.

## Impact analysis (AGENTS.md Tier 1 template)

1. **Behaviour change** — a `match` claim may carry an optional Pauli
   correction, allowing fold-transversal layers whose only obstacle is a
   stabilizer sign to be claimed and verified as physical gates.
2. **Invariant / threshold affected** — the accepted `match` phase condition
   changes from
   `|check & support| + 2 * pairs_inside == 0 mod 4` to
   `|check & support| + 2 * pairs_inside + 2 * |check & correction| == 0 mod 4`
   (on the appropriate side); the accepted schema version gains `0.9` for
   corrected claims. No ranking, track, distance or gate-score changes.
3. **Lighter alternative considered and rejected** — (a) file only sign-correct
   fold layers: already implemented, but leaves 61 of 71 sampled AutKit fold
   layers unclaimable; (b) express the correction as a second gate claim: the
   schema has no Pauli gate kind and a Pauli alone does not preserve the code
   space; (c) redefine a `match` claim as "sign-preserving up to a Pauli
   correction" without naming the correction: it would hide a physical
   operator that must actually be applied, and would make the claim uncheckable
   as a circuit. A named optional correction is the smallest checkable change.
4. **Who must approve** — the code owners of `/verify/`, `/schema/` and
   `/site/build.py` per `.github/CODEOWNERS`: @FarLab, @vprusso, @MathysRennela.
   A human maintainer must review the Tier 1 change; no agent approval or merge.

## Tests and rollout

- Add verifier tests in `verify/test_transversal_gates.py`: corrected `S`/`SHS`
  layers that pass (using the AutKit example), wrong correction refused,
  duplicate/out-of-range correction refused, and existing no-correction claims
  unchanged.
- Update schema tests/docs and the `--fold` gate-backfill path (companion
  research-helper PR) to write `correction` only when the new schema accepts
  it; keep old `needs_correction` reporting for unaccepted claims.
- Run `uv run --extra certify python verify/validation_gate.py`; update
  goldens only by design and re-pin `verify/validator_manifest.json` in the
  same Tier 1 PR per AGENTS.md.
- Rollout is opt-in to the new claims only: existing entries and verdicts are
  byte-identical. A bounded sweep and the 61 sampled `needs_correction` layers
  can then be re-run to file verified claims.

## Open questions

- Field name and shape: `correction` as a flat list with type fixed by
  `clifford`, versus an object with `X`/`Z` supports for future general Pauli
  corrections. The flat list is sufficient for all sampled fold gates and is
  the lighter contract.
- Should a corrected claim require `schema_version: "0.9"` for the entry (as
  proposed) or be allowed under 0.8? A new version keeps strict readers from
  silently ignoring a correction.
- Whether the site should display the correction support or only its size.
