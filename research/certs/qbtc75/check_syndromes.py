"""Independent exact check by enumerating all locally commuting Pauli words."""

import json
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def decode(spec, n):
    x, z = set(spec["X"]), set(spec["Z"])
    check(all(0 <= q < n for q in x | z), "invalid qubit index")
    return tuple((q in x) + 2 * (q in z) for q in range(n))


def anticommutes(a, b):
    return a != 0 and b not in (0, a)


def commutes(a, b):
    return sum(anticommutes(p, q) for p, q in zip(a, b)) % 2 == 0


def row_rank(words):
    # Pauli X and Z bits as two distinct set elements per site.
    rows = [{(q, bit) for q, p in enumerate(w) for bit in (1, 2) if p & bit} for w in words]
    dimension = 0
    for coord in sorted(set().union(*rows)):
        pivot = next((r for r in rows if coord in r), None)
        if pivot is not None:
            rows.remove(pivot)
            rows = [r ^ pivot if coord in r else r for r in rows]
            dimension += 1
    return dimension


def half_words(sites, columns):
    # One list entry per physical word, retaining multiplicities.
    entries = [(0, 0)]
    for site in sites:
        entries = [(s ^ ds, w + (p != 0)) for s, w in entries for p, ds in enumerate(columns[site])]
    return entries


def enumerate_block(block, columns, inner_mask):
    # Equal inner syndromes on the two halves select exactly the words
    # commuting with the inner rows. Full syndromes add across the cut.
    right = defaultdict(list)
    for syndrome, weight in half_words(block[7:], columns):
        right[syndrome & inner_mask].append((syndrome, weight))

    images = set()
    total = zero = 0
    min_nonidentity = len(block) + 1
    for ls, lw in half_words(block[:7], columns):
        for rs, rw in right[ls & inner_mask]:
            label = ls ^ rs
            weight = lw + rw
            total += 1
            zero += label == 0
            images.add(label)
            if weight and weight < min_nonidentity:
                min_nonidentity = weight
    return total, zero, min_nonidentity, images


def main(path):
    data = json.loads(Path(path).read_text())
    n = data["n"]
    check(n == 75 and data["code_type"] == "stabilizer", "wrong code type or length")
    generators = [decode(row, n) for row in data["checks"]["S"]]
    check(all(commutes(a, b) for a, b in combinations(generators, 2)), "noncommuting rows")
    dimension = row_rank(generators)
    max_check = max(sum(p != 0 for p in row) for row in generators)
    check(dimension == len(generators) == 72 and n - dimension == data["k"] == 3, "wrong rank or encoded dimension")
    print(f"n={n}, independent commuting generators={dimension}, k={n - dimension}, max check weight={max_check}")
    columns = [
        [sum(1 << i for i, row in enumerate(generators) if anticommutes(p, row[q])) for p in range(4)] for q in range(n)
    ]
    supports = [{q for q, p in enumerate(row) if p} for row in generators]
    images = []
    for i in range(5):
        block = list(range(i, n, 5))
        local_rows = [j for j, support in enumerate(supports) if support.issubset(block)]
        check(len(local_rows) == 12, f"B{i}: expected twelve local generators")
        inner_mask = sum(1 << j for j in local_rows)
        total, zero, minimum, image = enumerate_block(block, columns, inner_mask)
        # Global commutation and independence already prove that all products
        # of the local rows are distinct and belong to this zero-syndrome set.
        check(zero == 2 ** len(local_rows), f"B{i}: unexpected zero-syndrome word")
        check(minimum == 5, f"B{i}: wrong minimum nonidentity weight")
        print(
            f"B{i}: locally commuting={total}, minimum nonidentity weight={minimum}, "
            f"full syndromes={len(image)}, full syndrome zero={zero}"
        )
        images.append(image)

    pairs = list(combinations(images, 2))
    check(all(a & b == {0} for a, b in pairs), "common nonzero full syndrome")
    print(f"{len(pairs)} block pairs: every full-syndrome intersection is {{0}}")
    witness = decode(data["distance"]["P"]["witness"], n)
    check(all(commutes(witness, r) for r in generators), "witness syndrome")
    check(row_rank(generators + [witness]) == dimension + 1, "witness is a stabilizer")
    counts = tuple(sum(p != 0 for p in witness[i::5]) for i in range(5))
    check(
        sum(counts) == 15 == data["distance"]["P"]["value"] == data["distance"]["d"],
        "upper witness and lower bound do not match",
    )
    print(f"nontrivial witness block weights={counts}; exact distance=15")


if __name__ == "__main__":
    main(sys.argv[1])
