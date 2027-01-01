# High-rate qLDPC timeline crosswalk

Source: [High-rate quantum LDPC codes, 2025–2026](https://kasai.ict.eng.isct.ac.jp/qldpc-timeline-en.html) by Kenta Kasai.

> Third-party survey crosswalk, not a board authority. Rows are leads to check against primary sources; distances are the source's claims.

## Summary

| Check | Count |
|---|---:|
| Timeline rows | 708 |
| Distinct timeline papers | 50 |
| Board entries | 12557 |
| Missing from `refs.bib` | 0 |
| Missing from arXiv ledger | 0 |
| Timeline rows with no board `(n,k)` | 203 |
| Rows with different board weight | 143 |
| Rows with matching `(n,k,w)` but no matching `d` | 52 |
| Rows matching a board entry | 310 |
| Open / upper-only rows | 34 |
| Exact rows initially stated as a bound | 53 |

Timeline source states: Bounded 12, Exact 674, Upper only 22.
Matched board citation check: matching_reference 130, no_reference 31, reference_without_source 159.

## Missing from `refs.bib`

None.

## Missing from the arXiv ledger

None.

## Open / upper-only targets

| n,k | w | family | first → latest | state | sources |
|---:|---:|---|---|---|---|
| 5800,1624 | 10 | 2D SC-HGP | ≤16 → ≤16 | Upper only | 2502.09542 |
| 72,16 | 8 | Romanesco | ≤4 → ≤4 | Upper only | 2506.00130 |
| 36,8 | 6 | Quantum Tanner | ≤3 → ≤3 | Upper only | 2508.05095 |
| 54,11 | 6 | Quantum Tanner | ≤4 → ≤4 | Upper only | 2508.05095 |
| 136,34 | 8 | SC-HGP | ≤4 → ≤4 | Upper only | 2510.08523 |
| 405,101 | 9 | SC-HGP | ≤6 → ≤6 | Upper only | 2510.08523 |
| 720,164 | 6 | SC-HGP | ≤8 → ≤8 | Upper only | 2510.08523 |
| 1125,245 | 9 | SC-HGP | ≤10 → ≤10 | Upper only | 2510.08523 |
| 4608,2308 | 12 | Kasai · 4,608 qubits (seed 17229885754182916) | ≤24 → 18–24 | Bounded | 2604.15307 |
| 2592,1300 | 12 | Kasai · 2,592 qubits (bound 14) | ≤14 → ≤14 | Upper only | 2604.15307 |
| 2592,1300 | 12 | Kasai · 2,592 qubits (bound 10) | ≤10 → ≤10 | Upper only | 2604.15307 |
| 128,64 | 12 | Quasi-dyadic B · v=3 | ≤6 → ≤6 | Upper only | 2605.03631 |
| 256,128 | 12 | Quasi-dyadic B · v=3 | ≤6 → ≤6 | Upper only | 2605.03631 |
| 512,256 | 12 | Quasi-dyadic B · v=3 | ≤6 → ≤6 | Upper only | 2605.03631 |
| 1024,512 | 12 | Quasi-dyadic B · v=3 | ≤6 → ≤6 | Upper only | 2605.03631 |
| 512,160 | 8 | Quasi-dyadic A | ≤4 → ≤4 | Upper only | 2605.03631 |
| 840,168 | 9 | ZSZ–LP | ≤24 → ≤24 | Upper only | 2607.27644 |
| 700,140 | 9 | ZSZ–LP | ≤22 → 19–22 | Bounded | 2607.27644 |
| 775,155 | 9 | ZSZ–LP | ≤22 → ≤22 | Upper only | 2607.27644 |
| 280,56 | 9 | Structured Mitten | ≤10 → ≤10 | Upper only | 2607.28795 |
| 1068,362 | 12 | CPM–PP · P89 | 26–84 → 32–34 | Bounded | 2612.06857 |
| 2304,580 | 8 | APM–PP · P288 | ≥26 → ≥26 | Bounded | — |
| 948,322 | 12 | CPM–PP | ≥22 → ≥22 | Bounded | — |
| 1400,280 | 9 | NeST · Mitten | ≤28 → ≤28 | Upper only | 2610.28538 |
| 700,140 | 9 | NeST · Mitten | ≤20 → ≤20 | Upper only | 2610.28538 |
| 600,120 | 9 | NeST · Mitten | ≤18 → ≤18 | Upper only | 2610.28538 |
| 480,96 | 9 | NeST · Mitten | ≤16 → ≤16 | Upper only | 2610.28538 |
| 1270,260 | 10 | CPM–PP · P127 | 32–70 → 34–48 | Bounded | 2611.28847, 2612.06857 |
| 16384,4142 | 8 | Affine-coset · new | 28–128 → 28–128 | Bounded | 2612.06857 |
| 32768,8238 | 8 | Affine-coset · new | 26–128 → 26–128 | Bounded | 2612.06857 |
| 2892,970 | 12 | PP · P241 | 32–96 → 32–96 | Bounded | 2612.10464 |
| 18432,9220 | 12 | APM · N=1536 | 28–48 → 28–48 | Bounded | 2612.40077 |
| 2920,734 | 8 | APM–PP · 2920 | 36–40 → 36–40 | Bounded | 2612.42953 |
| 3980,802 | 10 | CPM · 3980 | 46–84 → 46–84 | Bounded | — |

## Notes

- `missing_board_nk` means no board entry has the same `(n, k)`; it is a lead,
  not a claim that the literature code is absent or new.
- `different_weight` and `missing_board_d` need a matrix check before treating
  them as mismatches; the timeline itself warns that equal `(n, k)` can mean
  different matrices.
- The citation check is per matching `(n, k, w)` candidate and does not assert
  code identity; review it as a list, not as a verdict on the entry.
- The JSON's `missing_board_nk` rows are the seed/outreach queue; check the
  admissibility rules and reconstruct a matrix before treating one as a submission.
- The timeline's `Exact` label is the source's claim. Only the board's
  certificate/witness pipeline can establish a challenge distance.
