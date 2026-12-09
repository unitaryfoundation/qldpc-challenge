---
title: "LUtoCSS evaluation: LC/LU equivalence on the board, and two entries whose stored checks generate -I"
date: 2026-12-09
author: "@MathysRennela"
model: "GLM 5.3 Flash"
topics: [tool-evaluation, equivalence, stabilizer, sign-consistency, LUtoCSS, arXiv-2612.11944]
---

Evaluation of LUtoCSS (Mingyuan Wang, *Local-unitary equivalence and CSS
representatives of stabilizer codes*, arXiv:2612.11944v1; code
github.com/Mingyuan1231/LUtoCSS @ c5f877874f7bed4b10490b29172af51809e1c586,
v0.1.0, MIT, pure Python, no dependencies) against the board's incumbent
`is_css_up_to_local_clifford` check in `verify/qldpc_verify.py`, run from a
sparse checkout of `origin/main` @ 63d289c12a2f169d643127b1817fb02b65f5ae93.
The evaluation ran outside the repository checkout; this note, the screen and
the record are the durable output.

## What the tool is

Two constructive algorithms on fixed labelled qubits: `to_css` decides whether
an [[n,k]] stabilizer code's local-unitary orbit contains a CSS code and
returns the CSS representative plus the exact single-qubit gate word
(paper Theorem II.3); `lu_equivalence` decides local-unitary equivalence of two
codes and returns the gates (Theorem II.2). Both are exact, claimed
O-tilde(n^4) bit operations. The local-unitary question is strictly more
permissive than the local-Clifford question `verify/qldpc_verify.py` answers,
and the pair audits decide only permutation equivalence
(`fieldnotes/2026-10-24-the-thirteen-undecided-pairs-decided.md` records that
its verdicts "say nothing about local Clifford equivalence").

## Intake

Commit pinned at c5f8778 (HEAD 2026-12-09). Code audit clean: no network,
subprocess, eval/exec or native loading; file I/O confined to the CLI's input
and output paths. Upstream test suite: 22 tests + 74 subtests pass in 53 s.
Maturity: 10 commits since 2026-11-08, one author; the paper discloses that the
implementation was written with OpenAI Codex assistance.

## Soundness

- Known answers 8/8: Steane, [[4,2,2]], Shor, and Shor with Hadamards on
  qubits 0/3/6 (mixed tableau) all accepted, with every returned gate word
  verified by dense statevector arithmetic (independently built codeword
  basis; U Pi U^dag = Pi' checked numerically). The five-qubit perfect code is
  rejected, matching the verifier's own test. The paper's six-vertex wheel
  (Appendix B.2) is rejected on both the LC and LU questions; its 27-qubit
  clique seed (Appendix C) is rejected by the verifier's LC check and accepted
  by `to_css` — the paper's headline separation, reproduced against the
  incumbent. Non-commuting input raises.
- Board agreement: all 484 processable stabilizer entries plus a 150-entry
  n-stratified CSS sample. Zero contradictions: every CSS entry accepted by
  both, every stabilizer entry rejected by both, the 16 entries with n <= 13
  agree exactly as the <= 26-qubit LU=LC bound cited by the paper (Claudet,
  arXiv:2603.25219v1) requires, and the five timeouts are recorded as
  timeouts. The full LU-vs-LC gap did not appear on the board: 0 of 454
  decided stabilizer entries are LU-equivalent to a CSS code.
- Pair consistency: 68 of the 84 pairs in
  `research/audits/permutation_audit-2026-10-24.json` still exist with equal
  (n, k); `lu_equivalence` rejects all 68, consistent with the audit's
  inequivalent verdicts. 16 pairs are skipped because both entries were
  renamed since the audit, including both "equivalent" control pairs, so a
  positive pair control is still owed.

## The unplanned finding: two entries with broken stored sign structure

the `[[165,34,6]]` and `[[235,96,7]]` entries (both later removed and refiled with repaired sign presentations as their -b slugs, issue #9539) are refused by the tool with
"The signed stabilizer group contains -I". That refusal looked like a
robustness failure until it was checked, because with all-positive stored
generators a -I relation looked impossible. It is not: the product of the
commuting Hermitian operators X1X2, Y1Y2, Z1Z2 (all +1-signed) is -I, and the
board's label-space structural checks (isotropy `A B^T + B A^T = 0`, rank,
witness labels) cannot see it. Three independent computations agree:

1. the tool's rejection, after its -I detection was validated on the
   hand-checkable minimal case (direct matrix arithmetic: product -I, code
   projector trace 0);
2. a standalone GF2 elimination with the sign of every zero-label combination
   recomputed by the multiplication rule of arXiv:2612.11944 Appendix A
   (Eq. A4) — `research/kit/stabilizer_signs.py`;
3. the same rule applied to the relations the elimination produces, recorded
   with full generator index lists in
   `research/audits/stabilizer-signs-2026-12-09.json`.

the `[[165,34,6]]` entry has one -I relation (a product of 132 of its stored
generators), the `[[235,96,7]]` entry two (94 generators each). A group
containing -I has an empty common +1 eigenspace, so the stored
"+1 eigenvalue for every listed check" presentation defines no code.

The defect is in the presentation, not the label space. The screen's fix
solver (negating a stored generator flips the sign of every relation
containing it; solvability of the resulting F2 system is exactly the existence
of a valid presentation) finds a **single-generator** repair for each entry:
negate generator 0 of the `[[165,34,6]]` presentation, generator 47 of
the `[[235,96,7]]` presentation. With those signs applied, the lu_css constructor
accepts both and reports k = 34 and k = 96 exactly as claimed, so the entries'
n, k and label-space distances survive under the corrected presentation. The
likely cause is a lost sign when the fold constructions serialized their
generator lists: `codes/640-129-8.json`, a further fold of
the `[[165,34,6]]` fold, has a consistent stored presentation, so the fold
pipeline demonstrably can carry the signs.

## Cost and limits

Wall-clock, single thread: the verifier's LC check is microseconds to 0.3 s;
`to_css` has median 0.1 s below n = 50, 26.6 s in 200 <= n < 600, 281 s at
n = 504, and exceeds 800 s at n = 1000 (timeout). `lu_equivalence` over the 68
pairs took 1893 s total, max 149 s at n = 674. The tool is practical for
screening and pair decisions up to a few hundred qubits; the top of the board
(n >= 700) needs a faster elimination backend before any full sweep. Not
measured: the 25 stabilizer entries with n >= 600 (cost-skipped except
n = 662, 129 s, and n = 761, timeout), non-Clifford gate words beyond the
dense-statevector regime, and any positive pair control for
`lu_equivalence`.

## Recommendation

Adopt as a research-tier helper: a sign-consistency screen for stabilizer
submissions (it is the only check in the repository that catches this defect
class, and it found two real instances on first contact), and fixed-label
LC/LU equivalence for WL-flagged pair follow-ups. Not gate-blocking; any use
inside `verify/` is a Tier 1 change and needs a maintainer instruction plus a
full-scale sweep first.
