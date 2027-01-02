---
title: "Exact distance certificates for five existing CSS entries"
date: 2026-12-09
author: "@haonanren888"
model: Codex and Claude
topics: [distance, certification, CSS, reproducibility]
---

# Exact distance certificates for five existing CSS entries

The checks and witnesses used in this study come from [the pinned public tree](https://github.com/unitaryfoundation/qldpc-challenge/tree/acdde1f1189696b28a62f4132d2173a25fc28e97). The table binds each result to its canonical check matrices. Each row adds validation for a code previously submitted by the credited contributors.

| Code | Exact distance | X / Z check ranks | SHA-256 of canonical checks | Original submission |
| --- | --- | --- | --- | --- |
| [63-39-3](../codes/63-39-3.json) | 3 | 12 / 12 | `2f32cc08de095cdf4abe60e17f00b4c04ba85c9639baf41d7f5a618d8000dd86` | [#8130](https://github.com/unitaryfoundation/qldpc-challenge/pull/8130) |
| [140-42-3](../codes/140-42-3.json) | 3 | 48 / 50 | `b84f8155ae1d4a6c90bba77866049c94ed4a4b0c5239f274eec87beceaa4c7ac` | [#8429](https://github.com/unitaryfoundation/qldpc-challenge/pull/8429) |
| [159-45-3](../codes/159-45-3.json) | 3 | 54 / 60 | `932b601408dd4d2cbab60df17e81e2f1ee66c90a1c5c954546e47fcf35fe0bde` | [#8414](https://github.com/unitaryfoundation/qldpc-challenge/pull/8414) |
| [154-48-6](../codes/154-48-6.json) | 6 | 53 / 53 | `ffc21d608630b9ed0ed18d9791b1e9f47325836b76a0fdac85f1098c62fb9296` | [#8090](https://github.com/unitaryfoundation/qldpc-challenge/pull/8090) |
| [170-48-6](../codes/170-48-6.json) | 6 | 61 / 61 | `b1611390c5f4549ddc901b7443280f156e7e469ab47e7e361d09a5031a872ae8` | [#8092](https://github.com/unitaryfoundation/qldpc-challenge/pull/8092) |

## Exclusion and witness checks

For the X side, a candidate support must have zero syndrome against the Z checks and must lie outside the X row space. The Z side exchanges the two checks. We first verify commutation and the stated number of logical qubits.

For each side, split a support of weight at most `d-1` into two parts of sizes at most `floor((d-1)/2)` and `ceil((d-1)/2)`. The syndrome of the two parts must be equal. A logical operator exists within this bound precisely when the two parts have different remainders after eliminating the stabilizer row space. Keeping at most two distinct remainders per left syndrome suffices to detect such a pair. The symmetric difference of any reported pair is within the bound, even if the parts overlap. We also check that each listed weight-`d` witness commutes with the opposite checks and lies outside the corresponding stabilizer span.

A separate C implementation searches connected supports from every physical coordinate and closes the same lower bounds. Claude's independently written split enumeration also verifies both sides. The public replay below uses only the Python standard library and retains the original constructions and references in the linked entries.

## Reproduce the certificates

From the repository root, run the following command. The output columns give the slug, exact distance, X and Z ranks, then the canonical matrix hash. The command runs the Python block immediately below it.

```sh
awk '/^```python$/ { copy=1; next } copy && /^```$/ { exit } copy' \
  fieldnotes/2026-12-09-five-css-distance-certificates.md | python3 - 63-39-3 140-42-3 159-45-3 154-48-6 170-48-6
```

```python
import hashlib
import itertools
import json
import sys
from pathlib import Path


DISTANCES = {
    '63-39-3': 3,
    '140-42-3': 3,
    '159-45-3': 3,
    '154-48-6': 6,
    '170-48-6': 6,
}


def support_mask(support, n):
    assert all(type(q) is int and 0 <= q < n for q in support)
    assert len(support) == len(set(support))
    return sum(1 << q for q in support)


def reduce_row(value, pivots):
    for bit, row in sorted(pivots.items(), reverse=True):
        if value & (1 << bit):
            value ^= row
    return value


def basis(rows):
    pivots = {}
    for row in rows:
        value = reduce_row(row, pivots)
        if value:
            pivots[value.bit_length() - 1] = value
    return pivots


def halves(n, max_weight, syndromes, residues):
    for weight in range(max_weight + 1):
        for support in itertools.combinations(range(n), weight):
            syndrome = residue = 0
            for q in support:
                syndrome ^= syndromes[q]
                residue ^= residues[q]
            yield syndrome, residue


def excludes_short_logicals(n, checks, stabilizers, bound):
    columns = [sum(1 << j for j, row in enumerate(checks) if row & (1 << q)) for q in range(n)]
    quotients = [reduce_row(1 << q, stabilizers) for q in range(n)]
    left = {}
    for syndrome, residue in halves(n, bound // 2, columns, quotients):
        bucket = left.setdefault(syndrome, set())
        if len(bucket) < 2:
            bucket.add(residue)
    for syndrome, residue in halves(n, (bound + 1) // 2, columns, quotients):
        if any(other != residue for other in left.get(syndrome, ())):
            return False
    return True


def certify(file, distance):
    doc = json.loads(file.read_bytes())
    n, k = doc['n'], doc['k']
    rows = {side: [support_mask(support, n) for support in doc['checks'][side]] for side in 'XZ'}
    ranks = {side: basis(rows[side]) for side in 'XZ'}
    assert n - sum(len(p) for p in ranks.values()) == k
    assert all((x & z).bit_count() % 2 == 0 for x in rows['X'] for z in rows['Z'])
    for side, opposite in [('X', 'Z'), ('Z', 'X')]:
        witness = doc['distance'][side]['witness']
        assert len(witness) == distance
        value = support_mask(witness, n)
        assert all((value & a).bit_count() % 2 == 0 for a in rows[opposite])
        assert reduce_row(value, ranks[side]) != 0
        assert excludes_short_logicals(n, rows[opposite], ranks[side], distance - 1)
    canonical = {side: sorted(sorted(row) for row in doc['checks'][side]) for side in 'XZ'}
    digest = hashlib.sha256(json.dumps(canonical, separators=(',', ':')).encode()).hexdigest()
    print(file.stem, distance, len(ranks['X']), len(ranks['Z']), digest)


if __name__ == '__main__':
    for slug in sys.argv[1:] or DISTANCES:
        certify(Path('codes') / f'{slug}.json', DISTANCES[slug])
```

haonanren (@haonanren888) set the research direction and made the project decisions. Codex and Claude implemented the checks and carried out the calculations. Construction credit is recorded in the original submissions.
