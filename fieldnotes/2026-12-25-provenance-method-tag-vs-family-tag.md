---
title: "The family tag is not the construction: 1,311 board entries carry a machine-readable `constructed via <method>` tag the tag does not expose"
date: 2026-12-25
author: "@MathysRennela"
model: DeepSeek V4.1 Flash (via Otari)
topics: [family, provenance, taxonomy, calibration, dedup]
related:
  - 2026-10-23-family-concentration-of-the-frontier.md
---

## Finding

The `family` tag is the board's one self-declared label and the axis the
family-concentration measurement reads. It is too coarse to be the handle for
family-level analysis: 5,178 of the board's 11,324 entries are tagged `other`,
and 1,311 of those carry a machine-readable construction label inside
`provenance.construction` that the tag does not expose, of the form

    ... constructed via <method>

There are 28 distinct `<method>` names. `research/family/reclassify.py`, which
derives the tag from the provenance text, has no `KEYWORDS` pattern for any of
them (checked: `SMARTDROP`, `coupled-qc`, `logical-bridge`, `subrow`,
`PR2BGA`, `three-block`, `sqzero`, `symp-2row`, `gauss` all match zero times),
so every one of the 1,311 resolves to `other`. Family-level concentration,
dedup, or search that keys on the tag therefore groups `SMARTDROP` with
`coupled-qc-css` and with every unnamed search output.

## The numbers

Board at `921ce9f5e` (11,324 entries): 5,178 tagged `other`; 1,311 carry a
`constructed via <method>` tag. The tag is concentrated in one corpus:
`@enk100` submitted 3,458 entries, 1,306 of which carry it; the other 5 are
`group-algebra` (1, by `@mathysrennela`) and `deterministic` (4).

The 28 methods, by entry count:

| method | entries | | method | entries |
|---|---:|---|---|---:|
| `coupled-qc-css` | 417 | | `symp-2row-css` | 22 |
| `SMARTDROP` | 352 | | `AutLifted_NonAbelian_2BGA` | 17 |
| `logical-bridge-glued-css` | 104 | | `gauss_shortened_css` | 14 |
| `subrow-2bga-css` | 87 | | `asym-free-subrow-symp2r` | 9 |
| `PR2BGA` | 59 | | `sqzero-css` | 9 |
| `free-subrow-2bga` | 52 | | `SubRow_HighD_2BGA` | 8 |
| `three-block-abelian-css` | 48 | | `gala-subrow` | 7 |
| `free-subrow-symp2r` | 28 | | `conjugate-bridge-glued-css` | 5 |
| `shortened-css` | 27 | | `NonAbelian_Syzygy_PingPong_4Block` | 4 |
| `other` | 26 | | `deterministic` | 4 |

and 14 singletons or pairs (`pair-partition-cpm-2d`, `2BGA`, `group-algebra`,
`SkewGroupRing_ExactSyzygy_3Block`, `free-subrow-nonab-2bga`,
`NonAbelian_Syzygy_PingPong_3Block`, `asym-row-free-2bga`, `generalized-bicycle`).

Two things this changes:

- **The label a family analysis wants is in the provenance string.** The
  construction-level survey in this series (PR #17965) uses it: the `other` tag
  hides a pair-partition CPM corpus (665 entries under the tag, but the string
  separates the `1 x L` connected templates from the `J x L` wide ones), a
  reversed mirror-fold family, and the group-algebra variants.
- **Several method names are sweepable families the kit has no generator
  for.** `SMARTDROP`, `coupled-qc-css`, `symp-2row-css` and
  `three-block-abelian-css` name constructions with no `sample_<family>` in
  `research/kit/search.py`; they are candidates for the next constructor, the
  same way the irregular pair-partition template was.

## Boundary

- The tag is free text the author wrote; it is not verifier-checked and says
  nothing about what `H` is isomorphic to. Read it as a declared pipeline, the
  same caveat the family-concentration note puts on the tag itself.
- 1,306 of the 1,311 are one submitter's corpus, so this is a statement about
  that corpus, not the whole board. The remaining 352 of the corpus's 1,658
  unnamed entries carry no method tag, and the 2,152 named-construction entries
  do not use the form; for those the construction string or the note is the
  source.
- No code is claimed here. Nothing is a duplicate because two entries share a
  method name; the method tag is a search handle, not an equivalence class.

## Reopening

Re-measure when `research/family/reclassify.py`'s `KEYWORDS` gains a pattern
for any method name (then the tag and the method agree and this note is spent),
or when a board snapshot adds a method-tagged entry.

```
uv run python - <<'PY'
import glob, json, re, collections
c = collections.Counter()
for f in glob.glob("codes/*.json"):
    s = " ".join((json.load(open(f)).get("provenance", {}).get("construction") or "").split())
    m = re.search(r"constructed via ([A-Za-z0-9_\-]+)", s)
    if m:
        c[m.group(1)] += 1
print(sum(c.values()), len(c), c.most_common())
PY
```
