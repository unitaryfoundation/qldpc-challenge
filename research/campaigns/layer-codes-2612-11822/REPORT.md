# layer-codes-2612-11822 — the explicit two-sheet layer-code construction cannot reach the weight-6/unrestricted bar at the board's n<=1000 cap

## What was asked

`research/campaigns/layer-codes-2612-11822/campaign.json`: apply the explicit
two-sheet layer-code realization of arXiv:2612.11822 SI.1 (Williamson–Baspin
layer codes, arXiv:2309.16503) to small CSS base codes, with qubit orders
chosen to compactify check spans and maximize the piece number μ, aiming at
the `unrestricted~weight-6` cell whose per-(n,k) bar is d ≥ 17–40 over the
reachable region. Budget: 6 cpu_hours, 400 candidates declared (15,063
consumed — the enumeration was cheap per point, so the count ran past the
declared number; the wall time stayed at roughly 0.6 h).

## What was spent

~0.6 h wall time, 15,063 screened points (14,693 μ-bound evaluations + 153
exact builds screened at 8k–20k RIS trials). Stop: exhaustive small-base
enumeration completed with no candidate whose μ-based distance lower bound
meets the bar — the campaign's declared negative close.

## What ran

No manifest was committed: the campaign submits nothing, and its numbers live
in the committed `summary.json`, `sweep_results.json`, and `pass2_results.json`
beside this report. Three executor runs (one per pass) were merged through the
staging journals; the constructor is `layer_code.py` in this folder, built from
the SI.1 text and calibrated against the paper's own instances before any
sweeping (below).

## Calibration (constructor correctness)

Output sizes match the paper exactly on every instance checked:
`[[4,2,2]]` s=2→224, s=3→504, s=4→896, s=5→1400; `[[6,4,2]]` s=2→352, s=3→792,
s=4→1408; `[[4,1,2]]` s=2→304; Steane s=2→1792; Shor s=2 default→2144,
interleaved→2640. Commutation, k=K_in, and the weight≤6 bound are verified in
every build. Piece numbers match the paper's stated values (Shor default
μ_X=1, interleaved μ_X=3; `[[4,2,2]]` μ=(1,1)). The RIS search reproduces the
paper's exact distance on the smallest instance: `[[224,2]]` → d=4 (paper:
d_X=5, d_Z=4).

## What was tried

- 1,473 base codes: the paper's own inputs plus 1,466 random sparse CSS codes
  (N ≤ 12, m_X,m_Z ≤ 4, check weight ≤ 6, k ≥ 1), each verified CSS.
- ~18 qubit orders per base: identity, reverse, every coprime multiplicative
  interleave, 8 random.
- s ∈ {2,3,4}, keeping only outputs with n ≤ 1000 (verify MAX_N).
- 14,693 in-cap points; every output has max check weight ≤ 6, so the cell is
  weight-6/unrestricted (a weight ≤ 4/5 variant does not exist: any Z check
  puts weight-5 stars on the data sheet, any X check weight ≥ 5 stars on the
  X-check sheet).
- Screened at 8,000 trials: the 150 best-margin points (103 distinct after
  dedupe; 93 were direct sums the prepass dropped, 10 flagged board-dominated).
- Screened at 20,000 trials: the 60 best-d_lb points (50 distinct, all 50
  board-dominated at their own upper bound).

## Survivors

None. No candidate reached the gate: the construction's outputs are dominated
at their own screened upper bounds.

## The negative, with its numbers

- The piece number μ never exceeded 2 on either side for any base with
  n_out ≤ 1000; the paper's μ-boosting interleave orders do not transfer to
  these base sizes (their μ=3 example is Shor at n=2640, above the cap).
- The distance lower bound min((L_x+1)·μ_X, L_z·μ_Z) peaked at 14; RIS upper
  bounds on the strongest outputs peaked at 16 (a [[952,1,16]]-shaped point).
- The per-(n,k,6) board bar over the region is 21–40, set by `[[202,2,21]]`,
  `[[318,4,26]]`, `[[504,4,34]]`, `[[676,2,39]]`. Best measured gap:
  bar − d_ub = 18; best lower-bound margin: −17.

## Why the construction cannot close the gap at this cap

The output distance is d = min(d_X, d_Z) with d_X ≥ (L_x+1)·μ_X and
d_Z ≥ L_z·μ_Z, where L_x+1 = s(m_Z+1) and L_z = s(m_X+1) — both side lengths
must be large, but n_out grows quadratically in s²(m_X+1)(m_Z+1)N. Under
n_out ≤ 1000 that forces (m_X+1)(m_Z+1)N ≲ 60, which caps both L's at ≈ 6–10,
and μ at these base sizes is ≤ 2–3. The product lands at d ≤ ~16 while the
board's weight-6 frontier asks for 21–40 at exactly these n. The construction
is asymptotically optimal in 3D (kd = O(n), d = Θ(N²) at n = Θ(N³)); its
crossing point with this board lies at n of order 10⁴ and above.

## What the next session may stop trying

Do not revisit this construction at the current board caps. Reopen only if
MAX_N rises well above 1000, or a base-code family with μ ≥ 4 at N ≤ 12
appears (which the quadratic output scaling makes irrelevant anyway at the
cap). The constructor (`layer_code.py`) is calibrated and reusable if either
condition changes.

## Addendum: corrected caps (weight ≤ 32, n ≤ 700 tier)

The cap reading in the main report was too coarse. `admissible()`
(`verify/qldpc_verify.py`) is two-tier, verified numerically:

- **n ≤ 700 (`BASE_MAX_N`)**: any check weight up to `MAX_CHECK_WEIGHT = 32`
  and **any claimed d** — no w ≤ 8 / d ≤ 40 restriction
  (`admissible(650, 32, 39) → True`).
- **700 < n ≤ 1000**: requires w ≤ 8 **and** claimed d ≤ 40.

Under the corrected caps three checks were run/derived (second negative in
`summary.json`):

1. **Output weight is ≤ 6 for every input** (sheet checks weigh ≤ 4; each
   junction and wall rule adds at most one qubit; verified in every build).
   So layer outputs always sit in the weight-6 cell, whose bar over n ≤ 700 is
   21–39 — unchanged. A heavier output can never help on the Pareto board:
   w is lower-is-better, and the weight-any bar is ≥ the weight-6 bar.
2. **Heavy base checks** (up to weight 16; 1,611 bases sized for n ≤ 700;
   ~18 orders; s ∈ {2,3}): 7,176 in-cap points, max piece-number lower bound
   **10**, best margin **−17**. Heavier base checks lower μ (their prefixes
   spell logicals more cheaply) and inflate spans.
3. **The lifted heavy variant** the weight-32 cap would unlock — one qubit
   line of L planes per base qubit (n = N·L ≤ 700), base checks as lifted rows
   of weight w·L ≤ 32, no 2D sheets — loses the amplification in both
   parities: for even L the output X space collapses to all of ker H_Z0 (base
   X stabilizers become logicals, d ~ 1–2); for odd L single-plane copies of
   base logicals survive at weight d_in. X-coherence and Z-coherence along one
   qubit line require X- and Z-type rep checks that pairwise anticommute; the
   2D surface-code sheet is what carries both, and its area is the quadratic
   size cost. The paper's own SI (SIV.7) proves Ω(N³) for side-by-side
   gauging grids and leaves single-block static compression open.

The negative stands under the corrected caps. Reopen only if a
both-side-amplified subquadratic-size realization appears, or the blocklength
tier rises to n ~ 10⁴.

## Probe: s = 1 and the exhaustive small-base census (the paper's open compression question)

The s ≥ 2 in SI.1 is a check-locality requirement only — the unrestricted cell
needs no layout — so s = 1 is admissible and quarters the output size
(verified: [[4,2,2]] 224 → 56, with commutation, k = K and weight ≤ 6 intact;
the constructor now accepts s ≥ 1). With s = 1 the reachable (n, d) points at
a fixed n budget shift, so the route was re-probed at the n ≤ 700 tier:

- **Bases**: exhaustive CSS census, all classes at n = 4…8 (7,947 connected
  classes after direct-sums dropped; the census quotients generator basis,
  qubit permutation and X/Z swap), plus 1,000+ sampled connected bases at
  n = 9…11.
- **Orders**: identity, reverse, every coprime interleave, random — the
  μ-maximizing lever the paper itself uses.
- **Result**: 99,486 in-cap points (n ≤ 700), s ∈ {1,2}: **0 clear the bar on
  the lower bound; max d_lb = 12; max μ = (8, 4)**. RIS screens at 8,000
  trials on the 180 best builds (top-margin and top-d_lb): the strongest
  outputs are [[592…648, 1, ≤14]] against bars 37–39; best measured gap
  **bar − d_ub = 22**. Sixty of the screened builds were flagged
  board-dominated outright.

Why the ceiling holds regardless of spacing: the amplification is
d ~ (L_x+1)·μ with L_x+1 = s(m_Z+1)+1 and the size n ~ 2s²N(m_X+1)(m_Z+1),
so at fixed n the product L²·N is invariant under s — d ≤ ((N+1)/2)·d_in
(the (N+1)/2 from k = N − 2m ≥ 1), and exhaustive enumeration shows no CSS
base at N ≤ 8 with d_in > 3 in the connected k ≥ 1 class list at weights that
keep n ≤ 700. The route stays closed at the current caps; only a
subquadratic-size both-side-amplified realization (the paper's open question)
or a much higher blocklength tier reopens it.

## The two honest reopeners, dispositioned

### 1. Subquadratic-size both-side-amplified realization (the paper's open question) — closed at the line level

The most promising exotic design (two qubit species per (qubit, plane); chains
on one species, four-qubit couplings tying them; lifted base checks on both)
was derived to satisfy all *aligned* commutation pairs, and then tested
numerically: it fails at L ≥ 3 with exactly the predicted shifted-pair
anticommutation (b-X-chain at (i, t), t+1 vs the coupling whose b-part sits at
(i, t+1), t+2 — overlap exactly 1; 8 anticommuting pairs at L=3, 16 at L=4).
L = 2 commutes but is the degenerate case whose X space collapses to all of
ker H_Z0. The underlying obstruction, now checked from three directions:
any spanning Z-structure on a qubit line must have some support with odd
overlap against an adjacent X-chain on that line, so both-side amplification
needs a 2D cell complex per base qubit — whose area (~ (m_X+1)(m_Z+1)) is the
quadratic cost. Sharing sheets across checks is refuted by the paper's own
single-chart-transcription negative control (encodes the wrong k on every
tested input); partially stabilizing base logicals to kill single-plane
patterns drops k below 1 after L planes. Reopen only with a genuinely new
amplification mechanism, not a rearrangement of this one.

### 2. Blocklength-tier rise — quantified, and the numbers say it is not worth proposing

The layer family's output distance scales as d ~ (L)·μ with n ~ 2s²N(m+1)²c,
i.e. d ~ n^{2/3}·(0.16·β) where β = d_in/N is the base's relative distance
(μ ≤ d_in, Singleton-capped). Fit against the board's actual K ≤ 2, w ≤ 6
frontier (upper envelope: d = 2.34·n^0.380; anchored on the measured corner
point [[676,2,39]]: d = 39·(n/676)^p), the crossing n_out where the family
meets the frontier is:

| base quality β | global fit | [[676,2,39]]-anchored (p=.38) | anchored (p=.55) |
|---|---|---|---|
| 0.50 (near-MDS k=1) | 2,254 | 7,796 | 358,204 |
| 0.35 | 8,396 | 28,453 | 8,190,817 |
| 0.30 ([[23,1,7]]-class) | 14,719 | 49,526 | 31,148,564 |
| 0.23 | 38,423 | 127,995 | 307,996,588 |
| 0.15 | 176,957 | 582,832 | 1.2×10^10 |
| 0.10 | 743,830 | 2.4×10^6 | 3.9×10^11 |
| 0.05 (good LDPC) | 8.5×10^6 | 2.8×10^7 | 1.5×10^14 |

The best binary k=1 CSS bases known ([[9,1,3]], [[23,1,7]]) sit at β ≈ 0.30.
So even in the optimistic corner the first useful tier is n ≈ 1.5–5×10⁴, and
for realistic good-LDPC bases n ≈ 10⁶–10⁷ — a 1,500× to 10,000× raise of
`BASE_MAX_N`, where the verifier's distance gate (31 min at n = 1000,
growing steeply with n) would be the practical blocker long before the
mathematics. A tier raise is not worth proposing for this construction's
sake; the crossing table is recorded here for whoever revisits caps for
other reasons.

## Cross-validation against the Gu et al. implementation (arXiv:2510.06659)

Gu, Caha, Choe, He, Kubica and Tang's follow-up paper ("Layer codes as
partially self-correcting quantum memories", PRL 136, 210601 (2026)) publishes
its own stabilizer generator (`github.com/cahalibor/random-layer-codes`,
Apache-2.0), built on the same Williamson-Baspin construction with two
differences: its check layers are extended to the full grid (their paper's
noted deviation; strictly larger output, same essential properties), and its
spacing constants c_x, c_y, c_z are per-axis with c = 1 allowed — an
independent confirmation that the spacing is a free parameter, matching this
campaign's s = 1 finding.

Cross-checks run this session (both implementations, same inputs):

| input | theirs (c=1) | mine (s=1) | agreed invariants |
|---|---|---|---|
| [[4,2,2]] | n=106, k=2, w=6 | n=56, k=2, w=6 | k=K_in, w<=6, commutation |
| data/input-codes/11/code_11 (dense random [[11,1,?]]) | n=2142, k=1, w=6 | n=1694, k=1, w=6 | k=K_in, w<=6, commutation |

Both commute exactly and encode exactly K_in on every tested input; the size
gap is the extension, as their paper states. This is independent evidence
that this folder's constructor, `layer_code.py` (promoted to the kit in the
separate change "kit: the explicit two-sheet layer-code constructor,
promoted from campaign use"), implements the intended construction. Their
paper's other contributions — two decoders with provable guarantees, and the
random-layer
code ensemble — matter only if layer codes land on the board; the finite-size
outputs of their own ensemble (dense bases, extended layers, hence strictly
larger than the swept family) fall under the same size-cap arithmetic this
report documents.

## Closing addendum: the small-base ceiling is now exhaustive through N = 9

The kit census (`research/kit/census_css.py`, exhaustive over generator
basis, qubit permutation and X/Z swap) enumerated all 50,566 CSS classes at
n = 9; 24,479 are connected (direct sums dropped). Final count: **zero
classes with mu >= 3 on both sides** (1,046 with mu >= 2). The best layer
lower bound any connected N = 9 class can reach, at the maximally compressed
s = 1 spacing, is **12** (k = 1, m_X = m_Z = 4, mu = (2, 3)); the best among
k >= 2 classes is **8**. The weight-6/unrestricted bar at the corresponding
output sizes is 21 or more. With N <= 8 already exhaustive in the probe and
N = 9 now complete, the ceiling `d <= ((N+1)/2) * d_in` is closed on
exhaustive data through N = 9: no small base exists that both sides of the
construction can amplify past the bar. The remaining reopening conditions
are unchanged: a subquadratic-size both-side-amplified realization, or a
blocklength tier of order 1e4 or more.
