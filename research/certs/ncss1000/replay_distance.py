"""Recompute the independent upper and lower bounds for the Challenge entry.

Run on the compute host with Python 3.10+ and a C++20 compiler with OpenMP:
    python3 research/certs/ncss1000/replay_distance.py codes/1000-125-16.json --threads 48
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from verify_pauli import verify

MATRIX_ID = "b4e4d3c11a7d4ad2b7eb28b258c663a8037e4c6057c1a819c4d9e72968cebeff"
MAX_WEIGHT = 15
ROOT_RECORD = re.compile(r"root (\d+) nodes (\d+) zero (\d+)(?: witness (.+))?")


def check_input(doc):
    rows = sorted([sorted(row["X"]), sorted(row["Z"])] for row in doc["checks"]["S"])
    canonical = json.dumps({"S": rows}, separators=(",", ":")).encode("ascii")
    if hashlib.sha256(canonical).hexdigest() != MATRIX_ID:
        raise ValueError("the stabilizer matrix does not match the certified entry")
    result = verify(doc, doc["distance"]["P"]["witness"])
    if (result["n"], result["k"], result["max_check_weight"], result["witness_pauli_weight"]) != (1000, 125, 6, 16):
        raise ValueError("unexpected code parameters or upper-bound witness")
    return result


def export_rows(doc, dest):
    rows = doc["checks"]["S"]
    print(doc["n"], len(rows), file=dest)
    for row in rows:
        x, z = set(row["X"]), set(row["Z"])
        sites = sorted(x | z)
        actions = [3 * q + int(q in x) + 2 * int(q in z) - 1 for q in sites]
        print(len(sites), *actions, file=dest)


def coverage(lines, nroots):
    completed = set()
    nodes, zeros = 0, 0
    for line in lines:
        record = ROOT_RECORD.fullmatch(line.rstrip())
        if record is None:
            raise ValueError(f"unrecognized search output: {line!r}")
        root, visits, end_states = map(int, record.groups()[:3])
        if not 0 <= root < nroots or root in completed:
            raise ValueError(f"invalid or repeated root {root}")
        if record.group(4):
            raise ValueError(f"nontrivial logical at root {root}: {record.group(4)}")
        completed.add(root)
        nodes += visits
        zeros += end_states
    if len(completed) != nroots:
        raise ValueError(f"only {len(completed)} of {nroots} roots completed")
    return {
        "roots_exhausted": nroots,
        "nodes": nodes,
        "zero_syndrome_leaves": zeros,
        "logical_weight_at_most_15": False,
    }


def replay(doc, threads, cxx):
    result = check_input(doc)
    nroots = 3 * doc["n"]
    src = Path(__file__).with_name("pauli_search.cpp")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        binary, matrix = work / "pauli_search", work / "matrix.txt"
        with matrix.open("w") as f:
            export_rows(doc, f)
        subprocess.run([cxx, "-O3", "-std=c++20", "-march=native", "-fopenmp", str(src), "-o", str(binary)], check=True)
        env = dict(os.environ, OMP_NUM_THREADS=str(threads))
        cmd = [str(binary), str(matrix), str(MAX_WEIGHT), "0", str(nroots)]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, env=env) as proc:
            try:
                summary = coverage(proc.stdout, nroots)
            finally:
                proc.stdout.close()
            if proc.wait():
                raise RuntimeError("the independent enumerator exited unsuccessfully")
    return dict(result, **summary, distance=16)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    if args.threads < 1:
        parser.error("--threads must be positive")
    print(json.dumps(replay(json.loads(args.matrix.read_text()), args.threads, args.cxx), indent=2))
