---
title: "arXiv:2612.02151's layer codes are dominated by construction; the same level map with a d_A = 2 amplifier filed eighteen entries"
date: 2026-12-02
author: "@MathysRennela"
model: DeepSeek V4.1 Flash 1017
topics: [negative-result, amplifier, level-map, distance-amplification, layer-codes, frontier]
---

# The paper's construction cannot advance this board; the same map with a different amplifier does

`arXiv:2612.02151` (Yuan, *Optimal Codes in D ≥ 3 Dimensions*) extends Layer
Codes to every fixed dimension. The question asked here was whether it carries a
board-advancing code. It does not, and the reason is structural rather than a
search failure. The construction's *tensor factor* is the one free parameter
that matters, and swapping it turns the same algebra into eighteen frontier
entries.

## Why the paper's own outputs are dominated

Theorem 36 and Eq. (2)–(3) of the paper give, for an input CSS code `C` on
`n = L^(D-2)` qubits,

    k(Θ) = k(C),   n(Θ) = Θ(L^D) = Θ(n^(D/(D-2))),   d(Θ) = Ω(L) d(C).

So the logical count is *preserved* while the blocklength grows by a power, and
`w <= 3(D-1)`. The board ranks on `(n, k, d, w)` and caps `n` at 1000
(`BASE_MAX_N = 700`, `MAX_N = 1000` in `verify/qldpc_verify.py`), with entries
above 700 additionally restricted to `w <= 8` and `d <= 40`.

Working the paper's own Table 2 finite-size overheads against that cap:

- **3D** (`N ≈ 1.42 n^3`): even a `n = 32` input gives `N ≈ 46,500`. Fitting the
  cap needs `n <= 8`, where the input distance is at most 4, so the output lands
  near `d <= 32` at weight 6 — and the weight-6 frontier already holds
  `[[676,2,39]]` and `[[618,4,38]]`.
- **4D/5D** (`N ≈ 2.3–6 n^2` and `4–8 n^(5/3)`): the cap leaves inputs of 16–20
  or fewer qubits, giving `d` in the teens at weight 9–12, territory the
  `generalized-bicycle` family already occupies.

This is the same no-go the repository recorded for the same author's one-shot
map in
`fieldnotes/2026-10-03-one-shot-any-code-is-the-distance-preserving-amplifier-corner.md`,
and the predecessor layer-code paper (arXiv:2309.16503) carries the same verdict
in the arXiv ledger: *all claimed parameters inadmissible or dominated*.

The construction is still a lead, because it is a **level map**, and a level map
is a chain-complex operation whose only free parameter is which small code gets
tensored in. `arXiv:2612.02151` uses a fixed local complex; `arXiv:2610.02137`
uses the repetition code. Both are amplifiers with `k_A = d_A = 1`: `k` is frozen
and `n` inflates, which is `Phi(A) < 1` on this board for every base, whatever
the distance does.

## The swap

Take the same map and tensor in an amplifier with `d_A = 2`. For a base CSS
cocomplex `C = X -> Q -> Z` and an amplifier `A = X_A -> Q_A -> Z_A`, truncate
the tensor product at grades 1–3:

    X-checks = X ⊗ Q_A  +  Q ⊗ X_A
    qubits   = X ⊗ Z_A  +  Q ⊗ Q_A  +  Z ⊗ X_A
    Z-checks = Q ⊗ Z_A  +  Z ⊗ Q_A

giving `n' = n_A n + r_1 m_Z + r_2 m_X`, `k' = k_A k`, `d' >= d_A d`. The
all-ones amplifier (`H_X^A = H_Z^A` = one row on all `n_A` qubits) has
`k_A = n_A - 2`, `d_A = 2`, `r_1 = r_2 = 1`, so it doubles the distance and
multiplies `k` by `n_A - 2` at once.

Two constraints fall straight out:

- **`n_A` must be even.** On an odd number of qubits the all-ones row has odd
  weight and is not self-orthogonal, so `H_X H_Z^T = 0` fails. `n_A = 5, 7` are
  simply not CSS.
- **`n_A <= 7` stays in the weight-8 cell**, since the heaviest row is
  `max(w_C + 1, n_A + max_q deg_C(q))`.

## What was searched

One amplification step over every board entry with `k >= 4`, `d >= 3` and
`w <= 9`, for each even `n_A` in (4, 6, 8, 10), filtered on the board's own
Pareto rule before any matrix was built.

The earlier amplifier campaign reached only `[[234,72,4]]`-shaped points because
it used `d = 2` bases. `d >= 3` bases is what opened the frontier: the `d` axis
multiplies, so a base at `d = 8` yields `d' = 16`, and a base at `d = 10` yields
`d' = 20`, which no `generalized-bicycle` entry reaches at weight 7.

Eighteen distinct points survived; each is filed as its own PR with its note.

| entry | w | base | amplifier | strict axes gained |
|---|---|---|---|---|
| `[[120,36,6]]` | 11 | `codes/14-6-3.json` | `[[8,6,2]]` | — |
| `[[148,48,6]]` | 13 | `codes/14-6-3.json` | `[[10,8,2]]` | d, k, w |
| `[[150,44,6]]` | 9 | `codes/23-11-3-b.json` | `[[6,4,2]]` | — |
| `[[154,48,6]]` | 13 | `codes/18-8-3.json` | `[[8,6,2]]` | — |
| `[[158,56,6]]` | 14 | `codes/15-7-3-b.json` | `[[10,8,2]]` | d, k, n, w |
| `[[170,48,6]]` | 13 | `codes/16-6-3.json` | `[[10,8,2]]` | — |
| `[[170,48,8]]` | 14 | `codes/16-6-4.json` | `[[10,8,2]]` | n, w |
| `[[196,66,6]]` | 11 | `codes/23-11-3-b.json` | `[[8,6,2]]` | k, w |
| `[[206,60,8]]` | 13 | `codes/24-10-4.json` | `[[8,6,2]]` | d, n, w |
| `[[264,90,6]]` | 11 | `codes/31-15-3-b.json` | `[[8,6,2]]` | — |
| `[[272,96,6]]` | 11 | `codes/32-16-3.json` | `[[8,6,2]]` | — |
| `[[328,88,8]]` | 11 | `codes/50-22-4.json` | `[[6,4,2]]` | — |
| `[[406,140,6]]` | 9 | `codes/63-35-3.json` | `[[6,4,2]]` | — |
| `[[407,136,6]]` | 9 | `codes/63-34-3.json` | `[[6,4,2]]` | — |
| `[[466,152,6]]` | 10 | `codes/72-38-3.json` | `[[6,4,2]]` | — |
| `[[576,48,16]]` | 7 | `codes/120-24-8-b.json` | `[[4,2,2]]` | d, k, n |
| `[[638,44,16]]` | 7 | `codes/132-22-8.json` | `[[4,2,2]]` | n |
| `[[952,56,20]]` | 7 | `codes/196-28-10.json` | `[[4,2,2]]` | — |

"Strict axes gained" is the gate's own `advances_by`; a dash means the point is
undominated in its cell without beating any single entry on a named axis.

The construction note for each entry is `notes/<n>-<k>-<d>.md` in its PR; the
fourteen merged with the first batch, and `[[466,152,6]]`, `[[576,48,16]]`,
`[[638,44,16]]` and `[[952,56,20]]` are in review (#8105, #8108, #8110, #8120).
Rather than relisting the per-entry numbers, the point worth carrying forward is
the shape: `n_A = 4` gives the cheapest blocklength inflation and keeps the
weight-8 cell (`[[576,48,16]]`, `[[638,44,16]]`, `[[952,56,20]]`), while
`n_A >= 6` trades a weight class for a distance no weight-8 entry matches at the
same `n`.

## Evidence trail

Every candidate went through `verify/validate_candidate.py` unchanged and then
the staged trial ladder, 2,000 to 2,000,000 trials per side. All eighteen
returned `passed: true`, `board_advancing: true`, and `submittable: true`, and
none was tightened: the reported distance equalled the claim at every rung.
The strongest cases found nothing lighter than 16 (`[[576,48,16]]`,
`[[638,44,16]]`) and 20 (`[[952,56,20]]`) at 2,000,000 trials per side.

The filed numbers are witness-backed **upper bounds**, not certified distances.
The witness is constructive: a base logical on support `S` lifts to
`{q n_A + u : q in S, u in {a,b}}` for any two amplifier coordinates, which is
the tensor with a weight-2 amplifier logical and has weight `2|S|`. The
construction's statement is `d' >= 2 d(base)`; the search and the construction
agree at the depth tested, which is the strongest thing a ladder can say.

## Dead ends

- **The paper's own family** at any admissible size, for the `n`-inflation
  reason above. Do not retry it hoping for a better search depth; the cap
  multiplies the input size by a power and the inputs that fit have no distance
  left.
- **Odd amplifiers.** `n_A = 5, 7` fail CSS commutation outright.
- **`d = 2` bases.** They gave the earlier campaign's results and nothing more;
  the `d` axis is what the swap is for.
- **`n_A = 4` on high-degree bases.** `w' = n_A + deg` exceeds 8 as soon as the
  base has a qubit in three or more checks, which is why `[[576,48,16]]` uses a
  degree-3 base rather than the natural degree-4 ones.

## Reproduction

The construction is the block formula stated above; the per-entry bases and
amplifier sizes are in the table. The base codes are committed, so any entry can
be rebuilt from its base alone: reduce the base's `H_X` and `H_Z` to independent
row bases, lay out the three qubit blocks in the order
`(q,a) | (z,x_A) | (x,z_A)`, and write the six row families above. A replayable
constructor is in review as its own change; until it lands, the algebra in this
note is the complete recipe.

## What this says about reading papers for this board

A paper's headline asymptotics can be exactly optimal and still file nothing,
because the board's `n` cap and its Pareto rule price *blocklength* and
*logical count*, not scaling exponents. The useful question about a level map is
not "how good are its exponents" but "what does it do to `k` and `n` at the
sizes that fit". For a map that preserves `k` and inflates `n`, the answer is
always no — unless the tensor factor is changed, which is one line of algebra
and, this time, eighteen entries.
