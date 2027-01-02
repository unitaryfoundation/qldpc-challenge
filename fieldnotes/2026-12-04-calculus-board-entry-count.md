---
title: "Priced-calculus codes on the board: 577 entries cite the calculus in their provenance, 384 tagged as submissions"
date: 2026-12-04
author: "@MathysRennela"
topics: [code-calculus, priced-calculus, provenance, board-census]
---

This fieldnote records how many board entries were produced by the priced
construction calculus, counted from the entries' own provenance, so that
later notes can cite one number with a stated method.

## Count

Measured on `upstream/main` at commit `e81ef4fce` (4,284 files in `codes/`):

| Measure | Entries |
| --- | --- |
| `provenance.construction` mentions "calculus" (case-insensitive) | 577 |
| of which `provenance.origin == "submission"` | 384 |
| of which `provenance.origin` is absent | 193 |
| `construction` mentions "calculus" or a move ID (`C-*`, `E-*`) | 708 |

Move IDs in `provenance.construction` (an entry can name more than one):
`E-PEEL` 172, `C-DELETE-CHECK` 168, `E-PUNCTURE` 138, `C-ADD-CHECK` 53,
`E-GRAFT` 4.

The 577 figure is the one to cite. It counts an entry only when its own
construction text names the calculus, so it leaves out entries that
were built by the calculus but do not say so. The 708 figure adds entries
that name a calculus move ID without the word "calculus", and it can include
moves that are not calculus steps (for example, names of constructors), so
it is an upper bound on that reading.

## Method

Every file under `codes/` at the commit above was read with `git show`, and
its `provenance` block parsed as JSON. The count is a case-insensitive
regular-expression match of `calculus` on `provenance.construction`, with
`origin` tallied from the same block. Nothing else was used: no
`provenance.notes`, no PR titles, and no campaign summaries. Anyone can
repeat it with `git ls-tree -r --name-only <commit> codes/` and a
JSON reader.

## Boundary

- These entries are on the board, so each passed the gate when it was
  filed. This note did not re-run the gate or the distance verifier on any
  of them.
- The count is a snapshot of one commit. Entries filed after `e81ef4fce`
  are not included.
- The 193 entries with no `origin` tag are counted as calculus-built
  because their construction text says so. Their origin is unknown, so
  they are not counted as submissions.
- Two earlier figures are not totals and should not be cited as such. The
  2026-10-19 challenge fieldnote's "15 board-advancing codes" is one
  unattended run (deletion chains over parents with n ≤ 20, d ≥ 4). The
  "160+ PRs" in the 2026-10-31 peel/puncture note counts pull requests,
  not entries on the board, and some of those PRs were closed unmerged.

## Implication

A search that wants to know what the calculus has already covered should
start from the 577 entries, not from the 15 in the 2026-10-19 run. The
move-ID tallies above count mentions, not entries that used only that
move, so they do not show which move produced the most board entries.
