"""Tier 0 prototype for a neutral-atom shuttling connectivity track.

Issue #5805 proposes a neutral-atom / reconfigurable shuttling hardware track.

This module is a *diagnostic* prototype only. It does two things:

1. ``score_schedule`` validates a declared shuttling schedule under the rules
   proposed in the issue and reports the metrics (stages per round, total and
   max displacement, fraction of atoms moved). It is the "scores a declared
   schedule" half of the Tier 0 step.

2. ``greedy_schedule`` builds a (best-effort, upper-bound) schedule for a
   given layout + checks + blockade radius. It is the "finds greedy schedules
   for the board's existing layouts" half.

Nothing here touches schema/, verify/, or site/. It consumes plain Python data
(coords, checks) and produces reports. See issue #5805 and its maintainer
comment for the proposed Tier 1 shape (schema field, verifier check, site
display), which is out of scope here.
"""

import math
from collections import Counter


def _dist(a, b):
    return math.dist(a, b)


def _diam_pos(pts):
    return max((_dist(a, b) for a in pts for b in pts), default=0.0)


def _diam(coords, support):
    pts = [coords[q] for q in support]
    return max((_dist(a, b) for a in pts for b in pts), default=0.0)


def _norm(v):
    return math.sqrt(sum(x * x for x in v))


def _add(a, b):
    return [a[i] + b[i] for i in range(len(a))]


def _sub(a, b):
    return [a[i] - b[i] for i in range(len(a))]


def _positions_after(positions, moved, disp):
    out = [list(p) for p in positions]
    for q in moved:
        out[q] = _add(out[q], disp)
    return out


def _nocramming_ok(positions, tol=1e-9):
    seen = []
    for p in positions:
        dup = False
        for s in seen:
            if all(abs(p[i] - s[i]) <= tol for i in range(len(p))):
                dup = True
                break
        if not dup:
            seen.append(list(p))
    for i in range(len(seen)):
        for j in range(i + 1, len(seen)):
            if _dist(seen[i], seen[j]) < 1.0 - tol:
                return False
    return True


def score_schedule(coords, checks, schedule, tol=1e-9):
    errors = []
    n = len(coords)
    dim = len(coords[0]) if n else 0
    R = schedule.get("blockade_radius", None)
    stages = schedule.get("stages", None)

    if R is None:
        errors.append("missing blockade_radius")
    elif not isinstance(R, (int, float)) or R < 0:
        errors.append("blockade_radius must be a number >= 0, got %r" % (R,))

    if not isinstance(stages, list):
        errors.append("stages must be a list")
        stages = []

    for i, c in enumerate(coords):
        if len(c) != dim:
            errors.append("coordinate %d has dimension %d, expected %d" % (i, len(c), dim))
            break

    positions = [list(c) for c in coords]
    measured = []
    moved_atoms = set()
    total_atom_disp = 0.0
    total_transport_disp = 0.0
    max_disp = 0.0

    for si, stage in enumerate(stages):
        if not isinstance(stage, dict):
            errors.append("stage %d: must be a dict" % si)
            continue
        atoms = stage.get("atoms", None)
        disp = stage.get("displacement", None)
        schks = stage.get("checks", None)
        if not isinstance(atoms, list):
            errors.append("stage %d: atoms must be a list" % si)
            atoms = []
        if not isinstance(disp, (list, tuple)) or len(disp) != dim:
            errors.append("stage %d: displacement must be a %d-vector" % (si, dim))
            disp = [0.0] * dim
        else:
            disp = [float(x) for x in disp]
        if not isinstance(schks, list):
            errors.append("stage %d: checks must be a list" % si)
            schks = []

        for q in atoms:
            if not isinstance(q, int) or q < 0 or q >= n:
                errors.append("stage %d: atom index %r out of range" % (si, q))
        if len(set(atoms)) != len(atoms):
            errors.append("stage %d: duplicate atom index in atoms" % si)

        for ci in schks:
            if not isinstance(ci, int) or ci < 0 or ci >= len(checks):
                errors.append("stage %d: check index %r out of range" % (si, ci))

        dnorm = _norm(disp)
        new_positions = _positions_after(positions, atoms, disp)
        if not _nocramming_ok(new_positions, tol):
            errors.append("stage %d: no-cramming violated after displacement" % si)
        for ci in schks:
            if 0 <= ci < len(checks):
                dd = _diam(new_positions, checks[ci])
                if dd > R + tol:
                    errors.append("stage %d: check %d diameter %.4f > blockade_radius %s" % (si, ci, dd, R))
        positions = new_positions
        for q in atoms:
            moved_atoms.add(q)
        total_atom_disp += len(atoms) * dnorm
        total_transport_disp += dnorm
        max_disp = max(max_disp, dnorm)
        measured.extend(schks)

    if isinstance(R, (int, float)):
        initial_fit = [_diam(coords, sup) <= R + tol for sup in checks]
    else:
        initial_fit = [False] * len(checks)
    c = Counter(measured)
    for ci in range(len(checks)):
        in_stages = c.get(ci, 0)
        if initial_fit[ci]:
            if in_stages != 0:
                errors.append("check %d: fits initially but also listed in %d stage(s)" % (ci, in_stages))
        elif in_stages != 1:
            if in_stages == 0:
                errors.append("check %d: not measured (does not fit initially, not in any stage)" % ci)
            else:
                errors.append("check %d: measured %d times, expected 1" % (ci, in_stages))

    for q in range(n):
        for i in range(dim):
            if abs(positions[q][i] - coords[q][i]) > tol:
                errors.append("qubit %d: net displacement non-zero" % q)
                break

    metrics = {
        "stages_per_round": len(stages),
        "total_displacement": round(total_atom_disp, 4),
        "transport_displacement": round(total_transport_disp, 4),
        "max_displacement": round(max_disp, 4),
        "fraction_atoms_moved": round(len(moved_atoms) / n, 4) if n else 0.0,
        "checks_measured": len(set(measured) | set(i for i, f in enumerate(initial_fit) if f)),
        "n_checks": len(checks),
    }
    return {"ok": len(errors) == 0, "errors": errors, "metrics": metrics}


def _centroid(coords_list):
    if not coords_list:
        return None
    dim = len(coords_list[0])
    out = [0.0] * dim
    for p in coords_list:
        for i in range(dim):
            out[i] += p[i]
    return [x / len(coords_list) for x in out]


def greedy_schedule(coords, checks, R, tol=1e-9, max_iters=100000):
    n = len(coords)
    dim = len(coords[0]) if n else 0
    positions0 = [list(c) for c in coords]

    initial_fit = [_diam(positions0, sup) <= R + tol for sup in checks]
    measured = set(i for i, f in enumerate(initial_fit) if f)
    stages = []
    unmeasured = [ci for ci in range(len(checks)) if ci not in measured]

    def try_move(subset, disp):
        # returns (ok, new_pos)
        new_pos = [list(p) for p in positions0]
        for q in subset:
            new_pos[q] = _add(new_pos[q], disp)
        # no-cramming
        Sset = set(subset)
        for q in subset:
            for other in range(n):
                if other in Sset:
                    continue
                if _dist(new_pos[q], positions0[other]) < 1.0 - tol:
                    return False, None
        for a in range(len(subset)):
            for b in range(a + 1, len(subset)):
                qa, qb = subset[a], subset[b]
                if _dist(new_pos[qa], new_pos[qb]) < 1.0 - tol:
                    return False, None
        return True, new_pos

    iters = 0
    while unmeasured and iters < max_iters:
        iters += 1
        progressed = False
        for ci in unmeasured:
            sup = checks[ci]
            # candidate subsets: singletons, and heuristic 2-groups where comp compact
            subsets_to_try = []
            for q in sup:
                rest = [x for x in sup if x != q]
                rest_pos = [positions0[x] for x in rest]
                if _diam_pos(rest_pos) <= R + tol:
                    subsets_to_try.append(([q], rest))
            # also try moving all but a compact anchor group: comp = single anchor
            for anchor in sup:
                rest = [x for x in sup if x != anchor]
                rest_pos = [positions0[x] for x in rest]
                if _diam_pos(rest_pos) <= R + tol:
                    # move rest to anchor (subset=rest)
                    subsets_to_try.append((rest, [anchor]))
            # dedupe subsets
            seen_sub = set()
            uniq_sub = []
            for sub, comp in subsets_to_try:
                key = tuple(sorted(sub))
                if key in seen_sub:
                    continue
                seen_sub.add(key)
                uniq_sub.append((sub, comp))

            best_disp = None
            best_newly = None
            best_subset = None
            for sub, comp in uniq_sub:
                comp_pos = [positions0[x] for x in comp]
                cent_comp = _centroid(comp_pos)
                cent_sub = _centroid([positions0[x] for x in sub])
                # base displacement: bring sub centroid to comp centroid
                base = _sub(cent_comp, cent_sub)
                # try base and small offsets
                cand_disps = [base]
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        if dim == 2:
                            candidate = [base[0] + dx, base[1] + dy]
                        else:
                            candidate = [base[0] + dx, base[1] + dy, base[2]]
                        cand_disps.append(candidate)
                # also try moving sub to each comp atom neighborhood
                for c in comp:
                    for dx in (-1, 0, 1):
                        for dy in (-1, 0, 1):
                            disp = _sub(positions0[c], _centroid([positions0[x] for x in sub]))
                            disp = [disp[0] + dx, disp[1] + dy] + ([0.0] if dim == 3 else [])
                            cand_disps.append(disp)
                for disp in cand_disps:
                    if _norm(disp) <= tol:
                        continue
                    ok, new_pos = try_move(sub, disp)
                    if not ok:
                        continue
                    # does this check fit?
                    if _diam(new_pos, sup) > R + tol:
                        continue
                    # count newly measured (this check + any others)
                    newly = set()
                    for ci2 in unmeasured:
                        if _diam(new_pos, checks[ci2]) <= R + tol:
                            newly.add(ci2)
                    if ci not in newly:
                        continue
                    if best_newly is None or len(newly) > len(best_newly):
                        best_newly = newly
                        best_disp = list(disp)
                        best_subset = list(sub)
            if best_subset is not None:
                # apply excursion
                stages.append(
                    {"atoms": best_subset, "displacement": [float(x) for x in best_disp], "checks": sorted(best_newly)}
                )
                stages.append({"atoms": best_subset, "displacement": [float(-x) for x in best_disp], "checks": []})
                measured |= best_newly
                progressed = True

        unmeasured = [ci for ci in unmeasured if ci not in measured]
        if not progressed:
            break

    report = {
        "R": R,
        "n_checks": len(checks),
        "n_measured": len(measured),
        "unmeasured": list(unmeasured),
        "stages": len(stages),
        "iters": iters,
    }
    schedule = {"blockade_radius": R, "stages": stages}
    scored = score_schedule(coords, checks, schedule, tol=tol)
    report["score_ok"] = scored["ok"]
    report["score_errors"] = scored["errors"]
    report["metrics"] = scored["metrics"]
    return schedule, report


def entry_family(name):
    nm = name or ""
    if "bivariate-bicycle" in nm or "bivariate bicycle" in nm:
        return "BB"
    if "cyclic GB" in nm or " GB " in nm:
        return "GB"
    if "local-sat" in nm:
        return "local-sat"
    return None


def load_entry_checks_and_coords(doc):
    loc = doc.get("locality")
    if not loc or "coordinates" not in loc:
        return None, None
    coords = loc["coordinates"]
    checks = []
    if isinstance(doc.get("checks"), dict):
        for side in ("X", "Z"):
            for sup in doc["checks"].get(side, []):
                checks.append(list(sup))
    if not checks and isinstance(doc.get("stabilizers"), list):
        for sup in doc["stabilizers"]:
            if isinstance(sup, list) and all(isinstance(x, int) for x in sup):
                checks.append(list(sup))
            elif isinstance(sup, dict):
                for key in ("support", "qubits", "indices"):
                    if key in sup:
                        checks.append(list(sup[key]))
                        break
    return coords, (checks if checks else None)
