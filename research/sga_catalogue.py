"""Screen and stage stabilizer codes from the SGA companion catalogue.

The companion repository of arXiv:2612.29199 (sga-qldpc-codes) stores each
symplectic group-algebra code as a JSON entry with an n-character Pauli row
string per stabilizer generator and a logical_witness string.  This module
independently validates commutation, rank/k, maximum generator weight, and the
witness (Pauli weight d, commutes with the stabilizer group, outside its row
space), then builds a schema-valid challenge submission document.

It can list/validate a catalogue entry or stage one under the current run's
staging directory through research/kit/submit.save_submission.

Usage:
  python research/sga_catalogue.py --repo /path/to/sga-qldpc-codes --validate
  python research/sga_catalogue.py --repo /path/to/sga-qldpc-codes \
      --stage codes/w06_n0072_k0012_d08.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "kit"))

SGA_COMMIT = "7d248787115e3ecb847ea288a900385152d3b0f9"
SGA_URL = "https://github.com/yuxinyang2000/sga-qldpc-codes"
DATE = "2026-12-21"
AUTHORS = ["@mathysrennela"]
MODEL = "DeepSeek V4.1 Flash 1214"
HARNESS = "opencode"


def _row_bits(row):
    """Return (x_bits, z_bits) as Python ints from an n-character Pauli row."""
    x = z = 0
    for i, ch in enumerate(row):
        if ch == "X":
            x |= 1 << i
        elif ch == "Z":
            z |= 1 << i
        elif ch == "Y":
            x |= 1 << i
            z |= 1 << i
        elif ch != "I":
            raise ValueError(f"bad Pauli character {ch!r}")
    return x, z


def _row_support(row):
    xs, zs = [], []
    for i, ch in enumerate(row):
        if ch == "X":
            xs.append(i)
        elif ch == "Z":
            zs.append(i)
        elif ch == "Y":
            xs.append(i)
            zs.append(i)
    return xs, zs


def _symp_bits(row):
    x, z = _row_bits(row)
    return x, z


def _commutes(a, b):
    ax, az = a
    bx, bz = b
    return ((ax & bz).bit_count() + (az & bx).bit_count()) % 2 == 0


def _gf2_basis(rows, n):
    """Return a reduced row-echelon dict pivot->row for symplectic rows."""
    basis = {}
    for x, z in rows:
        cur = x | (z << n)
        while cur:
            p = cur.bit_length() - 1
            if p in basis:
                cur ^= basis[p]
            else:
                basis[p] = cur
                break
    return basis


def _in_span(cur, basis, n):
    x, z = cur
    v = x | (z << n)
    while v:
        p = v.bit_length() - 1
        if p not in basis:
            return False
        v ^= basis[p]
    return True


def validate_entry(entry):
    n, k, d, w = int(entry["n"]), int(entry["k"]), int(entry["d"]), int(entry["w"])
    rows = entry["pauli_rows"]
    if len(rows) == 0 or any(len(r) != n for r in rows):
        raise AssertionError("bad pauli_rows dimensions")
    bits = [_symp_bits(r) for r in rows]
    for i in range(len(bits)):
        for j in range(i + 1, len(bits)):
            if not _commutes(bits[i], bits[j]):
                raise AssertionError(f"rows {i},{j} do not commute")
    basis = _gf2_basis(bits, n)
    kk = n - len(basis)
    if kk != k:
        raise AssertionError(f"rank gives k={kk}, catalogue says k={k}")
    max_w = 0
    for r in rows:
        xs, zs = _row_support(r)
        max_w = max(max_w, len(set(xs) | set(zs)))
    if max_w != w:
        raise AssertionError(f"max generator weight {max_w}, catalogue says w={w}")
    wit = entry.get("logical_witness")
    if not wit:
        return {"n": n, "k": k, "d": d, "w": w, "has_witness": False}
    x = z = 0
    for part in wit.split(","):
        part = part.strip()
        if not part:
            continue
        idx, op = part.split(":")
        i = int(idx)
        if op in ("X", "Y"):
            x |= 1 << i
        if op in ("Z", "Y"):
            z |= 1 << i
    for i, b in enumerate(bits):
        if not _commutes((x, z), b):
            raise AssertionError(f"witness fails commutation with row {i}")
    if _in_span((x, z), basis, n):
        raise AssertionError("witness is in the stabilizer row space (trivial)")
    ww = (x | z).bit_count()
    if ww != d:
        raise AssertionError(f"witness Pauli weight {ww}, catalogue says d={d}")
    return {"n": n, "k": k, "d": d, "w": w, "has_witness": True}


def _witness_dict(wit, n):
    xs, zs = [], []
    for part in wit.split(","):
        part = part.strip()
        if not part:
            continue
        idx, op = part.split(":")
        i = int(idx)
        if op in ("X", "Y"):
            xs.append(i)
        if op in ("Z", "Y"):
            zs.append(i)
    return {"X": sorted(xs), "Z": sorted(zs)}


def build_doc(entry, source_name=None):
    stats = validate_entry(entry)
    if not stats["has_witness"]:
        raise ValueError(f"{source_name or entry.get('code')}: no logical_witness")
    n, k, d, w = stats["n"], stats["k"], stats["d"], stats["w"]
    sigma = entry.get("sigma")
    group = entry.get("group", "?")
    src = source_name or entry.get("code")
    checks = []
    for row in entry["pauli_rows"]:
        xs, zs = _row_support(row)
        checks.append({"X": xs, "Z": zs})
    construction = (
        f"Symplectic group-algebra (SGA) stabilizer code over finite group "
        f"G={group}: group-algebra lift of base matrices to the mixed-Pauli "
        f"stabilizer matrix of arXiv:2612.29199v1 (Table S1), with n={n}, "
        f"k={k}, maximum generator weight w={w}, and minimum single-qubit "
        f"syndrome weight sigma={sigma}. Parity-check rows are taken from the "
        f"paper's companion repository sga-qldpc-codes at commit {SGA_COMMIT} "
        f"(source entry {src})."
    )
    notes = (
        f"Transcribed from the published SGA catalogue (G={group}, w={w}, "
        f"sigma={sigma}); the distance witness is the companion repository's "
        f"logical_witness, so distance is recorded as a witness-backed upper "
        f"bound (the paper reports exact distance via its own certifier)."
    )
    return {
        "schema_version": "0.4",
        "name": f"[[{n},{k},{d}]] symplectic group-algebra stabilizer code "
                f"(G={group}, w={w})",
        "code_type": "stabilizer",
        "n": n,
        "k": k,
        "checks": {"S": checks},
        "distance": {
            "d": d,
            "P": {
                "value": d,
                "confidence": "upper_bound",
                "witness": _witness_dict(entry["logical_witness"], n),
                "witness_provenance": {
                    "found_by": AUTHORS,
                    "date": DATE,
                    "found_at_samples": 1,
                    "tool": "sga-qldpc-codes logical_witness",
                },
            },
        },
        "provenance": {
            "authors": AUTHORS,
            "construction": construction,
            "origin": "submission",
            "date": DATE,
            "model": MODEL,
            "harness": HARNESS,
            "notes": notes,
            "references": [
                "arXiv:2612.29199v1",
                f"{SGA_URL} @ {SGA_COMMIT}",
            ],
            "novelty": "known_parameters",
        },
        "family": "other",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, help="path to sga-qldpc-codes checkout")
    ap.add_argument("--validate", action="store_true", help="validate all entries")
    ap.add_argument("--stage", action="append", default=[], help="catalogue file basename or path to stage")
    args = ap.parse_args()
    repo = os.path.abspath(args.repo)
    if args.validate:
        files = sorted(glob.glob(os.path.join(repo, "codes", "*.json")))
        ok = missing = 0
        for f in files:
            entry = json.load(open(f, encoding="utf-8"))
            try:
                st = validate_entry(entry)
                ok += 1
                if not st["has_witness"]:
                    missing += 1
            except Exception as exc:
                print(f"FAIL {os.path.basename(f)}: {exc}")
                raise SystemExit(1)
        print(f"validated {ok} catalogue entries ({missing} without logical_witness)")
    if args.stage:
        from kit import coordination, submit
        out = coordination.staging_dir()
        for spec in args.stage:
            f = spec if os.path.isfile(spec) else os.path.join(repo, "codes", spec)
            entry = json.load(open(f, encoding="utf-8"))
            doc = build_doc(entry, source_name=os.path.basename(f))
            n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
            path = coordination.unique_path(os.path.join(out, f"{n}-{k}-{d}.json"), doc)
            submit.save_submission(doc, path)
            print(path)


if __name__ == "__main__":
    main()
