#!/usr/bin/env python3
"""Lane F smell check: layout transfer and radius recompute along paths.

Question (issue #8885 lane 4): does the stack recompute the child's
interaction radius after each step, distinguishing inherited placement
(P-REBASE: qubits do not move) from searched placement (re-provisioning)?

Check on codes/79-11-3.json, which carries an honest layout in
``locality.coordinates``:
  1. parent radius from the supplied coordinates via state_radius;
  2. one P-REBASE row-mix child: radius recomputed from the child's rows on
     the SAME coordinates (inherit semantics);
  3. one C-COLUMN-CNOT permutation child, if the column family is non-empty:
     radius recomputed under the permuted coordinates.
"""

import json
import os
import sys
import time

CHALLENGE = "/home/mathys/github/qldpc-challenge"
CALCULUS = os.environ.get("CODE_CALCULUS_PATH", "/home/mathys/github/code-calculus-dev")
sys.path[:0] = [CALCULUS, os.path.join(CHALLENGE, "research", "kit"), os.path.join(CHALLENGE, "verify")]

from coordination import save_lane  # noqa: E402
from machine.layout_provider import provide_layout  # noqa: E402
from machine.presentation_search import derive_presentation_layout, state_radius  # noqa: E402
from machine.sequence import apply_operation  # noqa: E402
from machine.state import CodeState  # noqa: E402

SLUG = "79-11-3"


def main():
    doc = json.load(open(os.path.join(CHALLENGE, "codes", SLUG + ".json")))
    state = CodeState.from_challenge(doc)
    layout = {"coordinates": doc["locality"]["coordinates"]}
    r_parent = state_radius(state, layout)
    print("parent radius (supplied layout):", r_parent)

    # auto-provisioned radius for comparison (searched placement)
    t0 = time.time()
    prov = provide_layout(state, layers=1, method="spectral")
    t_auto = time.time() - t0
    r_auto = float(prov["metrics"]["interaction_radius"])
    print("parent radius (auto-provision, %.1fs): %s" % (t_auto, r_auto))

    # 2. P-REBASE row mix: X row_0 <- row_0 + row_1
    rows = sorted(state.sector_rows("X"), key=lambda row: row.id)
    m = len(rows)
    matrix = [[1 if a == b else 0 for b in range(m)] for a in range(m)]
    matrix[0][1] = 1
    op = {"op": "P-REBASE", "sector": "X", "matrix": matrix}
    child = apply_operation(state, op)
    r_child = state_radius(child, layout)
    dl = derive_presentation_layout(state, child, op, layout)
    print(
        "P-REBASE child: w=%s radius(same coords)=%s derivation=%s radius=%s"
        % (max((len(row.support) for row in child.rows), default=0), r_child, dl.get("derivation"), dl.get("radius"))
    )

    # 3. C-COLUMN-CNOT permutation child, if any (bounded scan: the full
    #    n^2 scan is a stage-1 task; the smell check only needs the
    #    recompute/permute semantics, so sample 150 pairs deterministically)
    n = state.n()
    found = None
    scanned = 0
    t0 = time.time()
    pairs = [(i, j) for i in range(n) for j in range(n) if i != j and (i * 7 + j * 13) % 5 == 0][:150]
    from machine.presentation_search import _matrix_rowspace_basis, _state_to_matrices, transform_matrices  # noqa: E402

    h_x, h_z = _state_to_matrices(state)
    idx_spaces = (_matrix_rowspace_basis(h_x), _matrix_rowspace_basis(h_z))
    for i, j in pairs:
        scanned += 1
        u = [[1 if a == b else 0 for b in range(n)] for a in range(n)]
        u[i][j] = 1
        xp, zp = transform_matrices(h_x, h_z, u)
        if (_matrix_rowspace_basis(xp), _matrix_rowspace_basis(zp)) == idx_spaces:
            found = {"op": "C-COLUMN-CNOT", "U": u}
            break
        if time.time() - t0 > 180:
            break
    if found is None:
        print(
            "C-COLUMN-CNOT: no automorphism in %d sampled pairs (%.0fs; "
            "full n^2 scan deferred to stage 1)" % (scanned, time.time() - t0)
        )
        col = {"scanned": scanned, "found": False, "seconds": round(time.time() - t0, 1)}
    else:
        child2 = apply_operation(state, found)
        dl2 = derive_presentation_layout(state, child2, found, layout)
        print(
            "C-COLUMN-CNOT child: derivation=%s radius=%s (parent %s)"
            % (dl2.get("derivation"), dl2.get("radius"), r_parent)
        )
        col = {
            "scanned": scanned,
            "found": True,
            "derivation": dl2.get("derivation"),
            "radius": dl2.get("radius"),
            "seconds": round(time.time() - t0, 1),
        }
    save_lane(
        "F",
        {
            "parent_r_supplied": r_parent,
            "parent_r_autoprovisioned": r_auto,
            "autoprovision_seconds": round(t_auto, 1),
            "p_rebase_child": {
                "derivation": dl.get("derivation"),
                "radius_same_coords": r_child,
                "radius_recorded": dl.get("radius"),
            },
            "column_automorphism_scan": col,
        },
        directory=os.path.dirname(os.path.abspath(__file__)),
    )


if __name__ == "__main__":
    main()
