#!/usr/bin/env python3
"""The d = 2 floor of the CSS frontier for small n: what is open, and why the rest is not (issue #10071).

A point (n, k, w) is **covered** when a CSS board entry with d >= 2 has
n' <= n, k' >= k and w' <= w, where w is the largest check support in the
entry's own check rows (X and Z together). It is **open** when nothing covers
it and no recorded argument excludes it. At an open point any valid connected
d = 2 code is board-advancing, so "no open point" is what a closed floor means.
d = 1 entries never cover: the ranking hides them (#8230).

Exclusions, each with the argument that justifies it:

* ``trivial_corner``: n - k = 1 has no CSS code with d >= 2 (Singleton). For
  n - k = 2 the only CSS code with d >= 2 is H_X = H_Z = 1^n, which needs n
  even and has check weight n, so (n, n - 2, w) is excluded for odd n and for
  w < n (fieldnote 2026-12-10-empty-point-fills.md, from #10048).
* ``rescue``: split the n - k checks into a X checks and b Z checks with
  a, b >= 1 (a side with no checks leaves single-qubit errors undetected).
  A qubit no X check touches must be rescued by a unit vector in the Z row
  space, and the same with X and Z swapped, so a*w + b >= n and b*w + a >= n
  must hold for some split. No split satisfying both excludes the point.

* ``projection``: a sharper form of the rescue count. Let a and b be the X and
  Z ranks (a + b = n - k). The X rows span a rowspace with a basis of a rows,
  so they touch at most a*w qubits, and the u >= n - a*w qubits they miss each
  need a unit vector in the Z rowspace (u <= b). Projecting the Z rowspace off
  those u qubits leaves dimension at most b - u, spanned by projected rows of
  weight <= w, so the Z rows touch at most (b - u)*w further qubits. Each of
  the other n - u - (b - u)*w qubits needs its own unit vector in the X
  rowspace, so that count is at most a. The count only grows with u, so the
  least u is the one to test, and the same holds with X and Z swapped. For
  n - k = 3 it reduces to w >= n - 1, the rank-3 rule MathysRennela proved on
  PR #10165, and it excludes [[6,3]] at w = 4 and [[34,31]] at w = 32. It
  excludes no board entry.

These conditions are necessary, not sufficient, so an open point may still be
unachievable; tightening the bound means adding an exclusion here with its
argument, never editing a list.

    python research/audits/floor_audit.py                      # the working tree
    python research/audits/floor_audit.py --ref 273e34509      # a pinned board commit
    python research/audits/floor_audit.py --json floor.json    # the full record
"""

import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAX_N = 64
MAX_W = 32  # the verifier's check-weight cap
FIELDNOTE = "fieldnotes/2026-12-10-empty-point-fills.md"


def board_rows(ref=None, root=ROOT, max_n=MAX_N):
    """CSS entries with n <= max_n as {slug, n, k, d, w}, from the working tree or a commit."""
    if ref is None:
        names = sorted(f"codes/{f}" for f in os.listdir(os.path.join(root, "codes")) if f.endswith(".json"))
        texts = {}
        for path in names:
            with open(os.path.join(root, path), encoding="utf-8") as f:
                texts[path] = f.read()
    else:
        out = subprocess.run(
            ["git", "ls-tree", "--name-only", ref, "codes/"], cwd=root, capture_output=True, text=True, check=True
        ).stdout
        names = sorted(p for p in out.split() if p.endswith(".json"))
        blob = subprocess.run(
            ["git", "cat-file", "--batch"],
            cwd=root,
            input="".join(f"{ref}:{p}\n" for p in names).encode(),
            capture_output=True,
            check=True,
        ).stdout
        texts, pos = {}, 0
        for path in names:  # each record is "<sha> blob <size>\n<content>\n"
            eol = blob.index(b"\n", pos)
            size = int(blob[pos:eol].split()[2])
            texts[path] = blob[eol + 1 : eol + 1 + size].decode("utf-8")
            pos = eol + 2 + size
    rows = []
    for path in names:
        try:
            d = json.loads(texts[path])
        except ValueError:
            continue
        checks = d.get("checks") or {}
        if d.get("code_type", "CSS") != "CSS" or "S" in checks or d.get("n", 10**9) > max_n:
            continue
        w = max((len(set(r)) for r in (checks.get("X") or []) + (checks.get("Z") or [])), default=0)
        rows.append({"slug": os.path.basename(path)[:-5], "n": d["n"], "k": d["k"], "d": d["distance"]["d"], "w": w})
    return rows


def exclusion(n, k, w):
    """Return why (n, k, w) has no connected CSS code with d >= 2 and check weight <= w, or None."""
    m = n - k
    if k < 1 or m < 1:
        return "trivial_corner"
    if m == 1:
        return "trivial_corner"
    if m == 2:
        return None if (n % 2 == 0 and w >= n) else "trivial_corner"
    if not any(a * w + (m - a) >= n and (m - a) * w + a >= n for a in range(1, m)):
        return "rescue"
    if not any(_side_ok(n, a, m - a, w) and _side_ok(n, m - a, a, w) for a in range(1, m)):
        return "projection"
    return None


def _side_ok(n, a, b, w):
    """Check the projection count for X rank a and Z rank b (module docstring)."""
    u = max(0, n - a * w)
    return u <= b and n - u - (b - u) * w <= a


def pareto_corners(points, max_n=MAX_N, max_w=MAX_W):
    """Open points no other open point dominates (n' <= n, k' >= k, w' <= w): filling one covers all behind it.

    The open set is not monotone (the n - k = 2 exclusion depends on the parity of n), so a
    neighbor test is not enough; this takes the exact minimum over each dominating region.
    """
    inf = max_n + 1
    cell = [[inf] * (max_w + 2) for _ in range(max_n + 2)]  # least open n at exactly (k, w)
    for n, k, w in points:
        cell[k][w] = min(cell[k][w], n)
    reg = [[inf] * (max_w + 2) for _ in range(max_n + 2)]  # least open n over k' >= k, w' <= w
    for k in range(max_n, 0, -1):
        for w in range(1, max_w + 1):
            reg[k][w] = min(cell[k][w], reg[k + 1][w], reg[k][w - 1])
    return [(n, k, w) for n, k, w in points if n == cell[k][w] and min(reg[k + 1][w], reg[k][w - 1]) > n]


def audit(rows, max_n=MAX_N, max_w=MAX_W):
    """Classify every (n, k, w) in the window as covered, excluded (with a reason), or open."""
    # least n of a d >= 2 entry with k' >= k and w' <= w: (n, k, w) is covered iff that n <= n
    inf = 10**9
    least = [[inf] * (max_w + 2) for _ in range(max_n + 2)]
    used = 0
    for r in rows:
        if r["d"] >= 2:
            used += 1
            k, w = min(r["k"], max_n), max(r["w"], 1)
            if w <= max_w:
                least[k][w] = min(least[k][w], r["n"])
    for k in range(max_n, 0, -1):
        for w in range(1, max_w + 1):
            least[k][w] = min(least[k][w], least[k + 1][w], least[k][w - 1])
    covered = excluded = 0
    reasons = {}
    opn = []
    for n in range(2, max_n + 1):
        for k in range(1, n):
            for w in range(1, max_w + 1):
                if least[k][w] <= n:
                    covered += 1
                    continue
                why = exclusion(n, k, w)
                if why:
                    excluded += 1
                    reasons[why] = reasons.get(why, 0) + 1
                else:
                    opn.append((n, k, w))
    corners = pareto_corners(opn, max_n, max_w)
    first_short = {}
    for w in (4, 6, 8, 12, 16, 24, 32):
        short = sorted({n for n, _, ww in opn if ww == w})  # the board stops short of the bound at weight w
        first_short[w] = {"first_n": short[0] if short else None, "n_values": len(short)}
    return {
        "window": {"max_n": max_n, "max_w": max_w},
        "entries_used": used,
        "points": covered + excluded + len(opn),
        "covered": covered,
        "excluded": excluded,
        "excluded_by_reason": reasons,
        "open": len(opn),
        "corners": [list(c) for c in sorted(corners, key=lambda c: (-c[2], c[0], -c[1]))],
        "first_n_below_bound_by_weight": first_short,
        "bound": "trivial corner (n - k <= 2), rescue condition, projection count; necessary, not sufficient",
        "proofs": {
            "trivial_corner": FIELDNOTE,
            "rescue": "research/audits/floor_audit.py, module docstring",
            "projection": "research/audits/floor_audit.py, module docstring",
        },
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ref", default=None, help="a board commit to audit (default: the working tree)")
    ap.add_argument("--max-n", type=int, default=MAX_N)
    ap.add_argument("--max-w", type=int, default=MAX_W)
    ap.add_argument("--json", default=None, help="write the full record here")
    ap.add_argument("--corners", type=int, default=20, help="corners to print (default 20; all are in --json)")
    a = ap.parse_args(argv)
    rec = audit(board_rows(a.ref, max_n=a.max_n), a.max_n, a.max_w)
    rec["ref"] = a.ref or "working tree"
    print(f"floor audit at {rec['ref']}: n <= {a.max_n}, w <= {a.max_w}, {rec['entries_used']} CSS entries with d >= 2")
    print(f"  points {rec['points']}: covered {rec['covered']}, open {rec['open']}")
    print(f"  excluded {rec['excluded']} {rec['excluded_by_reason']}")
    print(f"  corner targets {len(rec['corners'])}; at w = {a.max_w}: {[c for c in rec['corners'] if c[2] == a.max_w]}")
    for c in rec["corners"][: a.corners]:
        print(f"    [[{c[0]},{c[1]}]] at w <= {c[2]}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
