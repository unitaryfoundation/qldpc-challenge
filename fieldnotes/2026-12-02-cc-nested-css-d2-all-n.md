---
title: L-NESTED-CSS gives a distance-2 CSS code at every block length n >= 4
date: 2026-12-02
author: "@mathysrennela"
model: DeepSeek V4.1 Flash 1017
topics: [code-calculus, nested-css, quantum-iceberg, calibration]
---

**Finding.** The code-calculus constructor `L-NESTED-CSS` (code-calculus
github.com/unitaryfoundation/code-calculus @ 38b17eb, `machine/constructors.py`,
loaded here through `research/kit/calculus_bridge.py`) expresses a CSS code with
`k >= 1` and `d = 2` at every block length `n >= 4`. Two closed forms, both a
nested pair of classical codes:

| n | classical pair | code |
|---|---|---|
| even, `n >= 4` | `C1 = C2 =` even-weight code | `[[n, n-2, 2]]` |
| odd, `n >= 5` | `H_Z = [ones]`, `H_X` = basis of `{ones, e_1+e_2}^perp` | `[[n, 1, 2]]` |

**Why `d = 2` is a proof, not a search.** For even `n`, `C2^perp = span(ones)`
nests in the even-weight code and `k = (n-1)+(n-1)-n = n-2`; the lightest
non-logical word is `e_1+e_2` (weight 2), and no weight-1 word is even. For odd
`n`, `C1 = ker(H_X) = span(ones, e_1+e_2)` has dimension 2, `C2 =` even-weight
has dimension `n-1`, so `k = 1`; `e_1+e_2` (resp. `e_1+e_3`) is a weight-2
logical and no weight-1 word lies in either logical space. `n < 4` admits no
CSS code with `k >= 1` and `d > 1` (the smallest board entry is `[[4,2,2]]`).

**Gate slice.** The challenge caps the check weight at 32
(`qldpc_verify.MAX_CHECK_WEIGHT`), and both families use a check of weight `n`,
so only `n = 4..32` is admissible. `verify/validate_candidate.py` passed 26 of
29 candidates there (3 are duplicates of board entries `4-2-2`, `6-4-2`,
`8-6-2`). The 12 even-`n` points from `n = 10` to `32` are labelled
board-advancing in the `weight-9plus x unrestricted` cell; the odd-`n` family
is valid but dominated by small-`n` entries with `d >= 3`, and is recorded as a
non-frontier result rather than filed.

**Boundary.** The "every `n`" statement is mathematical; above `n = 32` the
weight-`n` check is outside the verification budget, so those codes cannot be
submitted. The distance here is proved from the classical pair — the calculus
transports intervals and computes no distance — and the gate only re-derives
the weight-2 witness. A route that needs `d >= 3` from `L-NESTED-CSS` on such
small pairs is not opened by this: all of these have distance exactly 2.
