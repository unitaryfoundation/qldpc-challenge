# families/

The construction families behind the board's entries: what each one is, its
canonical algebraic form, and where its explicit recipe (or constructor) lives.
Read alongside `../README.md` (the directory map) and `../AUTORESEARCH.md` §1
(the kit's constructor table).

## Why this file

A board entry carries two labels that are easy to confuse:

- the **`family` tag** (`other`, `pair-partition-cpm`, `topological`,
  `generalized-bicycle`, `bivariate-bicycle`, `lifted-product`), a coarse
  self-declared label that `../family/reclassify.py` derives from the
  provenance text and the verifier checks for consistency;
- the **`provenance.construction` string**, the free-text recipe the author
  wrote, which usually names the actual construction and, for a large part of
  the board, ends with a machine-readable `constructed via <method>` tag.

The tag is not the construction. This file is the construction-level survey, so
a later search does not reverse-engineer a code that already has a recipe. It
is a catalogue, not a constructor reference: the code lives in `../kit/` and the
top-level scripts.

## Corpus snapshot

Figures below are for the 3,458 entries whose `provenance.authors` include
`@enk100`, read off `origin/main` at `921ce9f5e`. Re-derive them with the
one-liners in "Reproducing the numbers" at the end.

| | |
|---|---|
| entries | 3,458 (3,451 CSS + 7 unrestricted stabilizer) |
| `family` tag | `other` 2,199, `pair-partition-cpm` 665, `topological` 462, `generalized-bicycle` 75, `bivariate-bicycle` 53, `lifted-product` 4 |
| construction string | 1,800 name a construction; 1,658 are the generic `Binary CSS code [[n,k,d]]` / `Topological CSS code [[n,k,d]]` forms |
| machine method tag | 1,306 end with `constructed via <method>` (top: `coupled-qc-css` 417, `SMARTDROP` 352, `logical-bridge-glued-css` 104, `subrow-2bga-css` 87, `PR2BGA` 59) |
| distance filed | `upper_bound` on both sides for all 3,451 CSS entries (the board's witness tier) |
| certification | `certs/<slug>.json` `d_exact: true` for 2,175; upper-bound-only for 1,275; no certificate file for 8 |
| max check weight | 4:440, 5:302, 6:654, 7:584, 8:800, 9:131, 10:198, 11:123, 12:183, and a heavy tail to 32 (678 entries above w=8) |
| distinct points | 3,437 of 3,458 hold their `(n, k, d, w)` point alone across the board's 11,076 distinct points |

Two consequences worth stating up front:

- **The `upper_bound` tier is where the certification headroom is.** 1,275 of
  these entries have no exact distance, and the family split is uneven: the
  small connected pair-partition templates are certified exactly, the wide and
  group-algebra families are not (see the table below).
- **The `other` tag hides most of the structure.** 2,199 entries are tagged
  `other`, but 1,306 of the corpus carry a `constructed via <method>` tag that
  names the real construction; the tag and the construction string disagree by
  design.

## Construction families

The construction string groups the corpus into the families below. `exact/ub`
is the `d_exact` split from `certs/`; "recipe" names where an explicit,
re-runnable statement lives.

| Family (construction string) | n | exact / ub | Canonical form | Recipe |
|---|---|---|---|---|
| `Connected 1x4 / 1x6 / 1x8 pair-partition CPM` | 338 | 338 / 0 | pair-partition CPM, `1 x L` template | `notes/996-664-2.md` and siblings; `../build_halved_pp.py` |
| `Pair-partition CPM CSS code` (+ `quasi-cyclic`, `Coupled`, `Irregular`, `Sparse`, `6x14`) | 303 | 34 / 261 | `H[iP+r, cP+((r+S_X[i][c]) mod P)] = 1`, Okada–Kasai pairing | `notes/658-94-29.md`, `notes/996-166-32.md` (explicit `S_X`, `S_Z`); `../build_halved_pp.py` |
| `Weight-8 non-CSS reversed symplectic` / `reversed mirror-fold` | 7 | 0 / 7 | `X` at `bl*P+((r+a) mod P)`, `Z` at `bl*P+((b-r) mod P)` | `notes/664-83-51.md` (explicit `a`, `b`, `P=83`) |
| `Quasi-cyclic self-dual-involution 4x14 / 4x10 protograph` | 4 | 4 / 0 | block-circulant protograph over `Z_m`, `H[i*m+r, c*m+((r+S) mod m)] = 1` | `notes/546-234-3.md` (dimensions; shifts recoverable from the committed matrix) |
| `Non-abelian two-sided bimodule 3x8` protograph | 2 | 0 / 2 | protograph over a group ring with left/right bimodule action | `notes/192-48-8.md` (dimensions; `SL(2,3)`) |
| `Group-algebra linear-ansatz (GALA)` | 277 | 193 / 84 | elements of `F_2[G]` with a linear ansatz on the coefficients | `notes/98-56-4-b.md` and siblings; `../kit/group_algebra.py` |
| `Multi-pair left-right group-algebra` | 92 | 86 / 6 | commuting `L(a_j) / R(b_j)` block pairs | `notes/96-64-3.md`; `../kit/group_algebra.py` (`L_rep`, `R_rep`, `block`) |
| `Generalized-bicycle (cyclic two-block group algebra)` | 49 | 5 / 44 | `H_X = [A B]`, `H_Z = [B^T A^T]` over `Z_m` | `../cyclic_gb.py`, `../kit/group_algebra.py` (`build_2bga`) |
| `Bivariate-bicycle (2D abelian two-block group algebra)` | 48 | 5 / 43 | `A`, `B` monomials in `Z_l x Z_m` | `../kit/bb.py`, `../ub_sweep.py` |
| `Two-row mirror-pair quasi-cyclic` / `block-symplectic quasi-Abelian` | 85 | 48 / 37 | two-row QC over an abelian group with a mirror/block-symplectic pairing | `notes/96-32-7.md` |
| `Antipodal square-zero t-block symmetric quasi-cyclic` | 26 | 22 / 4 | `A_1^2 + ... + A_t^2 = 0` in the group ring | `notes/96-52-4.md` |
| `Sub-row / Partial-row two-block group-algebra (2BGA)` | 29 | 16 / 13 | a 2BGA restricted to a subset of rows | `notes/96-32-7-b.md` |
| `Closed orientable hyperbolic {p,p}` surface | 168 | 144 / 24 | closed orientable hyperbolic surface of girth `p` | `../hyperbolic_psl.py` |
| `Binary CSS code [[n,k,d]]` (unnamed) | 1,364 | 866 / 498 | search output, `constructed via <method>` | the method tag names the pipeline; no single recipe |
| `Topological CSS code [[n,k,d]]` (unnamed) | 294 | 218 / 76 | twisted rotated toric / branched covers, checkerboard tori, `w=4` | construction string states the base and sheet count |
| `Shortened / logical-promoted / peeled / check-deleted` | 233 | 149 / 84 | a derived operation on a parent code | `provenance` names the parent |
| `Unconstrained 2x5 quasi-cyclic exact-syzygy` (+ non-Abelian, 2D) | 18 | 4 / 14 | `H_X H_Z^T = 0` exactly over `GF(2)[G]`, no pair-partition restriction | `notes/95-20-9.md` |
| `Cyclic lifted product` | 4 | 0 / 4 | lifted product of two base matrices over a cyclic group | `../kit/lp_protograph.py`, `../kit/nonabelian_lp.py` |

The table covers the families with 18 or more entries; 119 entries fall in
smaller one-off labels. The `Pair-partition CPM CSS code` row has 8 entries
with no certificate file, so its `exact / ub` does not sum to `n`.

## The algebraic forms, briefly

**Pair-partition CPM.** Fix a `J x L` template of cells over `Z_P` (prime `P`).
The X cell `(i, c)` carries the CPM of exponent `S_X[i][c]`, the Z cell one of
`S_Z[i][c]`, and an empty cell is the zero block:

```
H_X[i*P + r, c*P + ((r + S_X[i][c]) mod P)] = 1
```

The code is CSS exactly when the two exponent arrays obey the pair-partition
rule: for every block-row pair `(i, j)` the `L` columns split into pairs on
which `S_X[i][a] - S_Z[j][a]` is constant. The decisive screen is the 4-cycle
count: two check rows sharing two columns are parallel lifted columns and force
a weight-2 logical, so a lift search requires `c4 = 0`. `notes/658-94-29.md`
states the rule, an explicit `6 x 14` template at `P = 47`, and the orbit count
`P^2 + P + 1` of the 3-dimensional non-gauge pairing space.

**Reversed mirror fold.** The symplectic halving of a pair-partition CPM CSS
parent is a non-CSS stabilizer code at half the length. The board's
reversed-fold entries write the generators directly: generator `(i, r)` places
`X` on `L*bl + ((r + a[i][bl]) mod P)` and `Z` on `L*bl + ((b[i][bl] - r) mod
P)`; a qubit in both parts carries `Y`. `notes/664-83-51.md` states the `7 x 8`
arrays and `P = 83`. `../build_halved_pp.py` builds the parent -> child
direction; the child -> parent direction is the same correspondence.

**Quasi-cyclic protograph.** The general case of the CPM lift, over any `Z_m`
(not only a prime) and with the X and Z sides using different shifts. A
committed matrix is block-circulant, so `(m, J, L, S_X, S_Z)` is recoverable
from it; `notes/546-234-3.md` gives the dimensions of a `4 x 14` lift over
`Z_39`.

**Group-algebra families.** `2BGA` (`generalized-bicycle`), `bivariate-bicycle`,
`GALA` and the multi-pair form are all the same two-block shape over a group
ring: `H_X = [A | B]`, `H_Z = [B^T | A^T]`, with `A`, `B` sums of group-ring
monomials. They differ in the group (cyclic, abelian 2D, non-abelian), the
number of monomials, and the ansatz on the coefficients. `../kit/bb.py` is the
abelian 2D case; `../kit/group_algebra.py` is the any-finite-group case;
`../kit/nonabelian_lp.py` is the lifted-product shape.

**Hyperbolic and toric topological codes.** The named `topological` entries are
closed orientable hyperbolic surfaces; the unnamed `Topological CSS code` form
is twisted rotated toric and branched-cover codes, all at `w = 4`. The
construction string states the base lattice and the sheet count.

**Derived operations.** Shortening, logical promotion, peeling, and check
deletion are applied to a named parent. They are the enk100 analogue of the
`E-GLUE` / `E-PEEL` / `E-PUNCTURE` operations elsewhere; the `provenance`
names the parent, so the derivation is re-runnable.

## Where the constructors live

| Family | Constructor |
|---|---|
| pair-partition CPM (full `J x L` template) | `../build_halved_pp.py` |
| reversed mirror fold | `../build_halved_pp.py` (parent -> child) |
| 2BGA / generalized-bicycle | `../cyclic_gb.py`, `../kit/group_algebra.py` |
| bivariate-bicycle | `../kit/bb.py`, `../ub_sweep.py` |
| lifted product (abelian / non-abelian) | `../kit/lp_protograph.py`, `../kit/nonabelian_lp.py` |
| hyperbolic surfaces | `../hyperbolic_psl.py` |
| Kasai affine-permutation | `../apm_kasai.py` |
| quadricycle / quadcycle | `../quadricycle.py`, `../quadcycle4d.py` |
| SPC product | `../spc_product.py` |
| basic GF(2) and CSS checks | `../kit/css.py` |

For the irregular pair-partition CPM template (empty cells, which
`build_halved_pp.py`'s full-template builder does not cover) and for the
general quasi-cyclic protograph with its structure recovery, the board's
irregular entries are rebuilt from the explicit arrays in their notes.

## Residual headroom

Ranked by the size of the gap this survey found:

1. **Convert upper bounds to exact distances.** 1,275 entries have no exact
   distance, concentrated in the unnamed `Binary CSS code` search output (498),
   pair-partition CPM (261), `GALA` (84), the derived operations (84), the
   unnamed `Topological CSS code` output (76), `generalized-bicycle` /
   `bivariate-bicycle` (44 / 43), two-row quasi-cyclic (37), and hyperbolic
   surfaces (24). The small connected pair-partition templates were certified
   exactly (338 of 338); the wide and high-`k` entries were not.
2. **Search the designed wide pair-partition templates.** The board's `5 x 12`
   and `6 x 14` pairings are designed, not drawn; a prime lift plus the
   `c4 = 0`, low `c6` / `c8` screen is the recipe that produced `[[658,94,29]]`.
3. **Reversed mirror fold plus a dedicated Pauli-weight ISD.** The reversed-fold
   entries are all upper-bound-only; a fold-aware ISD that tracks the `Y`
   weight is the untried screen.
4. **Non-abelian groups not yet swept.** `SL(2,3)` and `Q8 x Z_m` appear in the
   bimodule protographs but are not covered by the abelian `bb.py` sweep.
5. **Transform other authors' high-`k` leaders.** The corpus is single-author
   today; the same constructions apply to the board's high-`k` entries.

## Reproducing the numbers

Every figure above is a read of the committed `codes/` and `certs/` trees. The
counts worth re-running after a board change:

```python
import glob, json, os

mine = []
for f in glob.glob("codes/*.json"):
    doc = json.load(open(f))
    authors = doc.get("provenance", {}).get("authors") or []
    if any("enk100" in str(a) for a in authors):
        mine.append((f, doc))

# certification split: read certs/<slug>.json and test its d_exact flag
def certified(slug):
    path = f"certs/{slug}.json"
    if not os.path.exists(path):
        return "no-cert"
    return "exact" if json.load(open(path)).get("d_exact") else "ub"

# max check weight: max row weight of H_X (CSS) or |X|+|Z| (stabilizer)
def max_weight(doc):
    checks = doc["checks"]
    if "X" in checks:
        return max((len(row) for row in checks["X"]), default=0)
    return max((len(g.get("X", [])) + len(g.get("Z", [])) for g in checks["S"]), default=0)
```

A candidate is board-advancing only when no entry in its track cell is at least
as good on all of `n, k, d, w`; see `../../SUBMIT.md` and `../../AGENTS.md`.
