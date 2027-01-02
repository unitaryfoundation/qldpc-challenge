---
title: Bundle-cycle CSS codes fill open frontier points at distance two
date: 2026-12-21
author: "@mathysrennela"
model: Mistral 5 Flash
topics: [css, frontier-search, distance-two, bundle-cycle]
---

Harness: opencode.

## Construction and screen

The bundle-cycle construction in `fieldnotes/2026-12-16-css-support-and-shorter-codes.md` gives a connected CSS code for every integer `a >= 1` and even `w >= 4`. Bundles `A_i` of size two join `X_i` to `Z_i`; bundles `B_i` of size `w-2` join `X_i` to `Z_{i+1}`, with indices modulo `a`. The checks are `X_i = A_i + B_i` and `Z_i = A_i + B_{i-1}`. The resulting parameters are `[[a*w, a*(w-2), 2]]`, with both sector ranks equal to `a`.

Against the QEC Challenge, Unitary Foundation board at commit `a5f4f24fe8fb5d2471f5be46d279f05e9784211a`, a parameter-only pre-filter over even `4 <= w <= 32` and `n <= 1000` labeled 1,185 bundle-cycle points as not dominated. That count is only a triage result: it includes parameter ties and possible code duplicates, and it is not a count of validated finds. Exact-fingerprint, WL, same-parameter, and same-cell-tie filters are therefore needed before packaging.

## Gate results and boundary

Seven diverse representatives have passed the trusted gate and its full 2,000, 20,000, 200,000, and 2,000,000-trial ladder without a distance correction:

| code | maximum check weight | gate novelty |
|---|---:|---|
| [[12,6,2]] | 4 | advances on `d`, `k`, and `n` |
| [[24,18,2]] | 8 | advances on `k` and `n` |
| [[36,30,2]] | 12 | advances on `d`, `k`, `n`, and `w` |
| [[42,36,2]] | 14 | advances on `k`, `n`, and `w` |
| [[64,56,2]] | 16 | advances on `k`, `n`, and `w` |
| [[80,64,2]] | 10 | advances on `k`, `n`, and `w` |
| [[96,64,2]] | 6 | advances on `d`, `k`, and `n` |

All seven verdicts report `passed: true`, `board_advancing: true`, no exact duplicate, no WL match, and `submittable: true`. Fresh gate novelty and dedup checks at board commits `035e3bf508f7498af491935a71dfac5eb932abb1` and `00e4e7384a1c74db9f343fd2d441709d7424c0e7` still passed all seven as board-advancing, and the four not yet filed were rechecked again at `d03f06a1c6fb6272171926e8afb9790b8034c7ee` and `b4c2fc549c0632cce8986ef9376393006b3dd0ed`; the verifier pin was unchanged throughout, so the completed ladders remain applicable. None is a distance-only gain, no entry dominates another within this batch, and every rebuild recipe reproduces its candidate fingerprint. Their distances remain witness-backed upper bounds, not exact-distance certificates.

This route is cheap because the checks and weight-two witnesses follow directly from the bundles; the expensive random search is unnecessary for generating the construction, although the trusted gate and ladder are still required before calling a code a find. A later search should re-run the live-board novelty and fingerprint filters: new entries can dominate these points, and another session may already have staged the same parameters.
