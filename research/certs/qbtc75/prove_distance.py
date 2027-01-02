"""Exact block-support rank proof for the Challenge's 75-qubit QBTC."""

import argparse
import json
import math
import sys
from itertools import combinations
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rank(rows):
    pivots = {}
    for original in rows:
        row = original
        while row:
            pivot = row.bit_length() - 1
            if pivot not in pivots:
                pivots[pivot] = row
                break
            row ^= pivots[pivot]
    return len(pivots)


def positions(indices, n):
    require(len(indices) == len(set(indices)), "repeated qubit")
    require(all(type(q) is int and 0 <= q < n for q in indices), "invalid qubit")
    return sum(1 << q for q in indices)


def pauli(row, n):
    return positions(row["X"], n) | (positions(row["Z"], n) << n)


def project_mask(qubits, n):
    bits = positions(qubits, n)
    return bits | (bits << n)


def prove(doc):
    n = doc["n"]
    require(n == 75 and doc["code_type"] == "stabilizer", "wrong code shape")
    rows = [pauli(row, n) for row in doc["checks"]["S"]]
    low = (1 << n) - 1
    swapped = [((r & low) << n) | (r >> n) for r in rows]
    require(all((r & h).bit_count() % 2 == 0 for r in rows for h in swapped), "noncommuting stabilizers")
    dimension = rank(rows)
    require(dimension == len(rows) == 72 and n - dimension == doc["k"] == 3, "unexpected dimension")
    max_weight = max(((r | (r >> n)) & low).bit_count() for r in rows)
    print(f"n={n}, commuting rows={len(rows)}, rank={dimension}, k={n - dimension}, max check weight={max_weight}")

    blocks = [list(range(i, n, 5)) for i in range(5)]
    for i, block in enumerate(blocks):
        mask = project_mask(block, n)
        local = [r for r in rows if r & mask == r]
        require(len(local) == rank(local) == 12, f"incorrect local rows on block {i}")
        for support in combinations(block, 4):
            four = project_mask(support, n)
            require(rank(r & four for r in local) == 8, f"rank defect at {support}")
        print(f"B{i}: rank 8 on all {math.comb(len(block), 4)} four-qubit restrictions")

    # For U a block pair, dim C_U = 2|U| - rank(S|U).
    # The projection of S off U has kernel S_U.
    full = (1 << (2 * n)) - 1
    for i, j in combinations(range(5), 2):
        sites = blocks[i] + blocks[j]
        pair = project_mask(sites, n)
        on = rank(r & pair for r in rows)
        off = rank(r & (full ^ pair) for r in rows)
        centralizer_dim = 2 * len(sites) - on
        stabilizer_dim = dimension - off
        require(centralizer_dim == stabilizer_dim, f"logical supported on B{i}, B{j}")
        print(f"B{i}+B{j}: restriction ranks {on},{off}; supported dimensions {centralizer_dim},{stabilizer_dim}")

    witness = pauli(doc["distance"]["P"]["witness"], n)
    support = (witness | (witness >> n)) & low
    require(all((witness & s).bit_count() % 2 == 0 for s in swapped), "witness syndrome")
    augmented = rank([*rows, witness])
    require(augmented == dimension + 1, "witness belongs to stabilizer")
    lower = 3 * 5  # Three occupied blocks, each contributing at least five qubits.
    upper = support.bit_count()
    require(
        upper == lower == doc["distance"]["P"]["value"] == doc["distance"]["d"],
        "bounds or declared witness weight disagree",
    )
    print(f"witness weight={upper}, syndrome=0, augmented rank={augmented}")
    print(f"exact distance={lower}")
    return lower


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    parser.add_argument("--certificate", type=Path, help="write a solver-level JSON certificate")
    args = parser.parse_args()
    data = json.loads(args.matrix.read_text())
    d = prove(data)
    if args.certificate:
        # Use the same canonical matrix binding as the board's certificate checker.
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "verify"))
        from qldpc_verify import checks_sha256

        certificate = {
            "name": data["name"],
            "d": d,
            "d_exact": True,
            "d_lower": d,
            "solver": "prove_distance.py v1 (exact binary support-rank elimination)",
            "encoding": "Pauli restrictions on five disjoint fifteen-qubit blocks",
            "sides": {"P": {"value": d, "proved_min": d, "exact": True, "status": "UNSAT"}},
            "verification": {
                "level": "solver",
                "checks_sha256": checks_sha256(data),
                "note": (
                    "Every nonempty commuting block has weight >=5 by the rank test on every four-qubit support. "
                    "Every two-block centralizer equals its supported stabilizer. "
                    "The supplied weight-15 logical attains the bound. "
                    "Replay with research/certs/qbtc75/prove_distance.py codes/75-3-15.json."
                ),
            },
        }
        args.certificate.write_text(json.dumps(certificate, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
