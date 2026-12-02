"""Check the submitted stabilizer presentation and a Pauli witness using GF(2).

Usage: python3 verify_pauli.py codes/1000-125-16.json [witness.json]
The optional file can hold {"X": [...], "Z": [...]}, a list of tropidist's
mechanism columns, or the JSON result of the board's tropidist adapter when
it supplies a lighter witness. Use "-" for a code supplied on stdin.
"""

import argparse
import json
import sys
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    if path == "-":
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text())


def mask(indices, n):
    value = 0
    for i in indices:
        require(type(i) is int and 0 <= i < n, f"invalid index {i!r}")
        require(not (value >> i & 1), f"repeated index {i}")
        value |= 1 << i
    return value


def encode(row, n):
    return mask(row["X"], n) | (mask(row["Z"], n) << n)


def swap_halves(word, n):
    return (word >> n) | ((word & ((1 << n) - 1)) << n)


def pauli_weight(word, n):
    return ((word | (word >> n)) & ((1 << n) - 1)).bit_count()


def witness_word(data, n):
    if isinstance(data, dict) and "sides" in data:
        data = data["sides"]["P"]["witness"]
    if isinstance(data, dict):
        return encode(data, n)
    require(isinstance(data, list), "invalid mechanism list")
    word = 0
    for c in data:
        require(type(c) is int and 0 <= c < 3 * n, f"invalid mechanism {c!r}")
        label, q = divmod(c, n)
        if label in (0, 2):
            word ^= 1 << q
        if label in (1, 2):
            word ^= 1 << (n + q)
    return word


def reduce_vector(word, pivots):
    for p in sorted(pivots, reverse=True):
        if word >> p & 1:
            word ^= pivots[p]
    return word


def verify(doc, data):
    n = doc["n"]
    rows = [encode(r, n) for r in doc["checks"]["S"]]
    checks = [swap_halves(r, n) for r in rows]
    for i, check in enumerate(checks):
        require(
            all((check & row).bit_count() % 2 == 0 for row in rows[:i]),
            f"generator {i} anticommutes with another generator",
        )
    pivots = {}
    for row in rows:
        v = row
        while v:
            p = v.bit_length() - 1
            if p not in pivots:
                pivots[p] = v
                break
            v ^= pivots[p]
    k = n - len(pivots)
    require(k == doc["k"], f"computed k={k}, input k={doc['k']}")
    word = witness_word(data, n)
    require(all((check & word).bit_count() % 2 == 0 for check in checks), "witness has nonzero syndrome")
    remainder = reduce_vector(word, pivots)
    require(remainder != 0, "witness belongs to the stabilizer row space")

    # A vector orthogonal to all stabilizer rows but not to the witness is
    # a direct certificate of nonmembership. Solve for its pivot coordinates
    # beginning with the lowest pivot, whose row contains no higher column.
    separator = remainder & -remainder
    for p in sorted(pivots):
        if (pivots[p] & separator).bit_count() % 2:
            separator |= 1 << p
    require(all((row & separator).bit_count() % 2 == 0 for row in rows), "invalid row-space separator")
    require((word & separator).bit_count() % 2 == 1, "invalid witness pairing")
    return {
        "n": n,
        "generator_rows": len(rows),
        "rank": len(pivots),
        "k": k,
        "max_check_weight": max(pauli_weight(r, n) for r in rows),
        "anticommuting_generator_pairs": 0,
        "witness_syndrome_weight": 0,
        "witness_pauli_weight": pauli_weight(word, n),
        "witness_in_stabilizer": False,
        "separator_pairing": 1,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix")
    parser.add_argument("witness", nargs="?")
    args = parser.parse_args()
    document = read_json(args.matrix)
    filed = document["distance"]["P"]
    result = verify(document, read_json(args.witness) if args.witness else filed["witness"])
    if not args.witness:
        require(result["witness_pauli_weight"] == filed["value"], "filed weight mismatch")
    print(json.dumps(result, sort_keys=True))
