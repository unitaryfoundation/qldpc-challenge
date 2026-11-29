"""Build the 2D-local SAT wall map from the rung log and the board, and plan the rungs that would extend it.

    uv run python research/sat_wallmap.py build [--out research/campaigns/sat-2dlocal-wallmap-2026-11/wallmap.json]
    uv run python research/sat_wallmap.py plan --max-side 12 --max-rungs 60 [--json rungs.jsonl]
    uv run python research/sat_wallmap.py show [--cell 7x7 w6 t2]

Issue #6183. A rung of the 2D-local SAT ladder is one instance of
``local_sat.build_local_cnf``: a grid (``side`` per axis, ``layers``),
``G`` generators per side, max check weight ``w``, detection order ``t``
(every Pauli error of weight at most ``t`` detected, so a model has
``d >= t + 1``), and the anchor ``radius``. It ends SAT (a model, with its
``k``), UNSAT (a closure: no such code at these parameters), or walled (a
conflict or wall-clock budget ran out), and ``research/sat_rungs.py`` appends
one row per rung to ``research/audits/sat-rungs.jsonl``. A wall is a statement
about one solver build at one budget, so the row carries both. The earlier
campaign's lesson (``research/campaigns/sat-2dlocal-t2plus``) was that a wall
claim without its instance is not a result; this file is where the instances
are kept in one place.

The map has one cell per ``(side, layers, radius, w, t)``. Within a cell the
question is monotone in ``G``: every model has ``k >= n - 2G``, a model at
``G`` gives one at every larger ``G`` (pad with dependent rows the encoding
cannot ask for, so the map records only what was run), and the counting
bound ``G >= 2n / (w + 1)`` closes every smaller ``G`` without a solver. The
cell's frontier is therefore the smallest ``G`` known SAT (the best ``k``
reached), the largest ``G`` known UNSAT, and the open ``G`` between them,
each with the budget that walled it if one did. Three sources feed it:

* the rung log, every row;
* the board's ``local-sat-css`` entries, read as SAT facts: an entry with
  ``G`` rows per side at distance ``d`` on an ``s x s`` grid (``layers``
  from its layout) is a model of the ``t = d - 1`` instance at that ``G``
  (``t`` is inferred, so the row says so);
* the counting bound, as the ``unsat_below`` of each cell.

``plan`` lists the open rungs the campaign should run next: for each cell
with a SAT fact, the open ``G`` values just below the best known one, so a
run either lowers the frontier (a new code, which goes to the gate) or
records a wall with its budget; and the cells one grid step up from a settled
one. Nothing here runs a solver.
"""

import argparse
import glob
import json
import math
import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_HERE, os.path.join(_HERE, "kit"), os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

RUNG_LOG = os.path.join(_ROOT, "research", "audits", "sat-rungs.jsonl")
WALLMAP = os.path.join(_ROOT, "research", "campaigns", "sat-2dlocal-wallmap-2026-11", "wallmap.json")
WALLMAP_VERSION = 1
COUNTING_RULE = "G >= 2n / (w + 1) for t >= 2 (research/campaigns/sat-2dlocal-t2plus/summary.json)"


def counting_bound(n, w):
    """Return the smallest ``G`` the counting bound allows for ``n`` qubits at max check weight ``w``."""
    return math.ceil(2 * n / (w + 1))


def _key(side, layers, radius, w, t):
    return f"{side}x{side}{'x' + str(layers) if layers != 1 else ''} r{radius:g} w{w} t{t}"


def load_rungs(paths=()):
    """Return the rung rows of the audit log and any extra JSONL logs, each tagged with its source."""
    rows = []
    for path in [RUNG_LOG, *paths]:
        if not os.path.exists(path):
            continue
        rel = os.path.relpath(path, _ROOT) if os.path.abspath(path).startswith(_ROOT) else path
        with open(path, encoding="utf-8") as f:
            for raw in f:
                text = raw.strip()
                if not text:
                    continue
                r = json.loads(text)
                if r.get("dimension", 2) != 2 or r.get("modules"):
                    continue  # the cube and the modular instances are other maps
                r["_source"] = rel
                rows.append(r)
    return rows


def board_facts(codes_dir=None):
    """Return the board's local-SAT entries as SAT facts: ``(side, layers, radius, w, t, G, k, slug)``."""
    out = []
    for path in sorted(glob.glob(os.path.join(codes_dir or os.path.join(_ROOT, "codes"), "*.json"))):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        if doc.get("family") != "local-sat-css" or "X" not in (doc.get("checks") or {}):
            continue
        loc = doc.get("locality") or {}
        coords = loc.get("coordinates") or []
        if not coords:
            continue
        layers = int(loc.get("layers", 1))
        n = int(doc["n"])
        side = round(math.sqrt(n / layers))
        if side * side * layers != n:
            continue  # a punctured grid (48-11-4, 57-14-4, 62-12-4): a model of a different instance
        d = int(doc["distance"]["d"])
        w = max(len(r) for r in doc["checks"]["X"] + doc["checks"]["Z"])
        G = max(len(doc["checks"]["X"]), len(doc["checks"]["Z"]))
        # the anchor radius of the instance is not in the entry; the two radii
        # in use are 2.0 (single layer, interaction radius 4.0) and 3.5 (bilayer)
        radius = 2.0 if layers == 1 else 3.5
        out.append((side, layers, radius, w, d - 1, G, int(doc["k"]), os.path.basename(path)[:-5]))
    return out


def build(rung_paths=(), codes_dir=None):
    """Return the wall map: one cell per ``(side, layers, radius, w, t)`` with its SAT, UNSAT, and walled rows."""
    cells = {}

    def cell(side, layers, radius, w, t):
        k = _key(side, layers, radius, w, t)
        if k not in cells:
            n = side * side * layers
            cells[k] = {
                "side": side,
                "layers": layers,
                "n": n,
                "radius": radius,
                "w": w,
                "t": t,
                "d_min": t + 1,
                "unsat_below": counting_bound(n, w),
                "sat": [],
                "unsat": [],
                "walled": [],
            }
        return cells[k]

    for r in load_rungs(rung_paths):
        c = cell(int(r["side"]), int(r.get("layers", 1)), float(r.get("radius", 2.0)), int(r["w"]), int(r["t"]))
        row = {
            "G": int(r["G"]),
            "date": r.get("date"),
            "solver": r.get("solver"),
            "source": r["_source"],
        }
        if r.get("status") == "SAT":
            row["k"] = r.get("k", r.get("best_k_seen"))
            row["secs"] = r.get("secs")
            c["sat"].append(row)
        elif r.get("status") == "UNSAT":
            row["conflicts"] = r.get("conflicts_total")
            row["secs"] = r.get("secs")
            c["unsat"].append(row)
        else:
            row.update(
                {
                    "conflicts": r.get("conflicts_total"),
                    "conflict_cap": r.get("conflict_cap"),
                    "wall_cap_hours": r.get("wall_cap_hours"),
                    "wall_hit": r.get("wall_hit"),
                    "secs": r.get("total_secs", r.get("secs")),
                    "peak_rss_gb": r.get("peak_rss_gb"),
                    "k_min": r.get("k_min"),
                    "models_seen": r.get("models_seen"),
                    "best_k_seen": r.get("best_k_seen"),
                    "host": r.get("host"),
                }
            )
            c["walled"].append(row)
    for side, layers, radius, w, t, G, k, slug in board_facts(codes_dir):
        c = cell(side, layers, radius, w, t)
        c["sat"].append(
            {"G": G, "k": k, "source": f"codes/{slug}.json", "inferred": "t = d - 1 and G from the entry's rows"}
        )
    for c in cells.values():
        for key in ("sat", "unsat", "walled"):
            c[key].sort(key=lambda r: (r["G"], str(r.get("date") or "")))
        sat_G = [r["G"] for r in c["sat"]]
        unsat_G = [r["G"] for r in c["unsat"]] + [c["unsat_below"] - 1]
        c["frontier"] = {
            "min_sat_G": min(sat_G) if sat_G else None,
            "best_k": max((r["k"] for r in c["sat"] if r.get("k") is not None), default=None),
            "max_unsat_G": max(unsat_G),
            "open_G": [g for g in range(max(unsat_G) + 1, (min(sat_G) if sat_G else c["n"] // 2) + 0) if g > 0],
        }
        # a walled G at or above a SAT G is settled by the SAT; keep only the open walls in the frontier reading
        c["frontier"]["walled_open_G"] = sorted({r["G"] for r in c["walled"] if r["G"] in c["frontier"]["open_G"]})
    ordered = sorted(cells.values(), key=lambda c: (c["layers"], c["side"], c["w"], c["t"], c["radius"]))
    return {
        "wallmap_version": WALLMAP_VERSION,
        "rule": "a cell is (grid, layers, anchor radius, max check weight, detection order t); SAT at G means a "
        "code with d >= t + 1 and k >= n - 2G exists there; UNSAT at G closes it; walled names the budget that "
        "ran out. The counting bound closes every G below unsat_below. Rows come from "
        "research/audits/sat-rungs.jsonl and from the board's local-sat-css entries; the frontier is read off them.",
        "counting_rule": COUNTING_RULE,
        "cells": ordered,
    }


def plan(wallmap, *, max_side=12, max_rungs=60, weights=(4, 6, 8), ts=(2, 3), layers=1, radius=2.0, below=3):
    """Return the open rungs to run next: for each cell, the open ``G`` just below the best SAT, and the next grid."""
    by_key = {_key(c["side"], c["layers"], c["radius"], c["w"], c["t"]): c for c in wallmap["cells"]}
    rungs = []
    for t in ts:
        for w in weights:
            for side in range(4, max_side + 1):
                n = side * side * layers
                c = by_key.get(_key(side, layers, radius, w, t))
                lo = counting_bound(n, w)
                if c is not None:
                    lo = c["frontier"]["max_unsat_G"] + 1
                    hi = c["frontier"]["min_sat_G"]
                    if hi is None:
                        # no model known here: probe from the counting bound up, a few rungs
                        cand = list(range(lo, lo + below))
                    else:
                        cand = list(range(max(lo, hi - below), hi))
                else:
                    # the next grid up from a settled one: start at the counting bound
                    prev = by_key.get(_key(side - 1, layers, radius, w, t))
                    if prev is None or prev["frontier"]["min_sat_G"] is None:
                        continue
                    cand = list(range(lo, lo + below))
                for G in cand:
                    if G < 1 or 2 * G >= n:
                        continue
                    rungs.append(
                        {
                            "side": side,
                            "layers": layers,
                            "radius": radius,
                            "w": w,
                            "t": t,
                            "G": G,
                            "n": n,
                            "k_floor": n - 2 * G,
                        }
                    )
    # cheapest first: small grids, lower t, higher G
    rungs.sort(key=lambda r: (r["t"], r["n"], -r["G"], r["w"]))
    return rungs[:max_rungs]


def show(wallmap, cell_filter=None):
    """Print the frontier of each cell, one line."""
    for c in wallmap["cells"]:
        key = _key(c["side"], c["layers"], c["radius"], c["w"], c["t"])
        if cell_filter and cell_filter not in key:
            continue
        f = c["frontier"]
        walls = ", ".join(
            f"G={r['G']} ({r.get('conflicts') or '?'} conf/{r.get('wall_cap_hours') or '?'} h)"
            for r in c["walled"]
            if r["G"] in f["open_G"]
        )
        print(
            f"{key:22} n={c['n']:3}  unsat<{c['unsat_below']:2}  max_unsat_G={f['max_unsat_G']:2}  "
            f"min_sat_G={str(f['min_sat_G']):>4} best_k={str(f['best_k']):>4}  open={f['open_G'] or '-'}"
            + (f"  walled: {walls}" if walls else "")
        )


# -- staging a SAT model as a candidate ------------------------------------------

LOCALITY_CAPS = (("local-2d-single", 1, 4.0), ("local-2d-bilayer", 2, 7.0))
DEFAULT_SOLVER = "CaDiCaL 1.9.5 via python-sat"


def locality_class(coords, layers, supports):
    """Return ``(class, interaction radius)`` by the verifier's caps, for the pre-check only.

    The caps are ``verify/qldpc_verify.py``'s; the verifier's own reading is the one that counts.
    """
    pts = [tuple(c) for c in coords]

    def diam(sup):
        ps = [pts[q] for q in sup]
        return max((math.dist(a, b) for a in ps for b in ps), default=0.0)

    radius = max((diam(sup) for sup in supports), default=0.0)
    for name, cap_layers, cap in LOCALITY_CAPS:
        if layers <= cap_layers and radius <= cap + 1e-9:
            return name, radius
    return "unrestricted", radius


def stage_model(
    model_path, *, out_dir, authors, model_rel=None, solver=DEFAULT_SOLVER, trials=20_000, seed=7, notes="", gate=True
):
    """Stage the SAT model ``research/sat_rungs.py`` wrote at ``model_path`` as a candidate, and gate it.

    The model file carries the instance (``spec``), the matrices, the grid
    sites, and ``k``. The document gets the sites as its layout, the family
    tag the board uses for these codes, and a recipe whose constructor is
    ``local_sat.enumerate_local_sat_codes`` on ``model_rel``, the committed
    path the model file will have (the campaign's ``models/`` directory), so
    ``repro/<slug>.json`` round-trips once that file is in the tree. Returns
    the record: the staged path, the pre-check reading, and the gate's
    novelty block when ``gate`` is set.
    """
    from coordination import gate_and_record, unique_path
    from submit import make_submission, save_submission

    with open(model_path, encoding="utf-8") as f:
        m = json.load(f)
    spec = m["spec"]
    HX, HZ = np.array(m["HX"], dtype=np.int8), np.array(m["HZ"], dtype=np.int8)
    coords = [[float(x) for x in site] for site in m["sites"]]
    n = HX.shape[1]
    if len(coords) != n:
        raise ValueError(f"{model_path}: {len(coords)} sites for {n} qubits")
    layers = int(spec.get("layers", 1))
    supports = [list(map(int, np.flatnonzero(r))) for r in HX] + [list(map(int, np.flatnonzero(r))) for r in HZ]
    lc, r_meas = locality_class(coords, layers, supports)
    w = int(max(HX.sum(1).max(), HZ.sum(1).max()))
    side, G, t = spec.get("n_side"), spec.get("n_generators"), spec.get("t")
    rung = f"{side}x{side}{'x' + str(layers) if layers != 1 else ''} G={G} w{spec.get('max_weight')} t={t}"
    doc = make_submission(
        HX,
        HZ,
        name=f"[[{n},{m['k']},?]] 2D-local SAT {rung}",
        construction=(
            f"2D-local SAT search (research/local_sat.py build_local_cnf through research/sat_rungs.py): {side}x{side} "
            f"grid, {layers} layer(s), G={G} generators per side, max row weight {spec.get('max_weight')}, detects "
            f"every Pauli error of weight <= {t}, anchor radius {spec.get('radius')}, solver {solver}. Qubit q sits "
            f"at the layout coordinate with the same index. The distance is a witness-backed upper bound from the "
            f"kit's search at {trials} trials."
        ),
        authors=authors,
        family="local-sat-css",
        confidence="upper_bound",
        coordinates=coords,
        layers=layers,
        trials=trials,
        seed=seed,
        notes=notes or None,
    )
    d = doc["distance"]["d"]
    doc["name"] = f"[[{n},{doc['k']},{d}]] 2D-local SAT {rung}"
    os.makedirs(out_dir, exist_ok=True)
    path = unique_path(os.path.join(out_dir, f"{n}-{doc['k']}-{d}.json"), doc)
    recipe = {
        "constructor": "local_sat.enumerate_local_sat_codes",
        "params": {
            "n_side": side,
            "n_generators": G,
            "max_weight": spec.get("max_weight"),
            "t": t,
            "radius": spec.get("radius"),
            "layers": layers,
            "model_path": model_rel or os.path.relpath(model_path, _ROOT),
        },
        "solver": solver,
        "rung": rung,
    }
    save_submission(doc, path, spec=recipe)
    rec = {
        "rung": rung,
        "staged": os.path.relpath(path, _ROOT),
        "n": n,
        "k": int(doc["k"]),
        "d": d,
        "w": w,
        "locality_class_precheck": lc,
        "interaction_radius": round(r_meas, 4),
    }
    if gate:
        verdict, vpath = gate_and_record(path)
        novelty = (verdict.get("gates") or {}).get("novelty") or {}
        rec["gate"] = {
            "passed": verdict.get("passed"),
            "board_advancing": novelty.get("board_advancing"),
            "dominated_by": novelty.get("dominated_by"),
            "advances_by": novelty.get("advances_by"),
            "cell": novelty.get("cell"),
            "verdict": os.path.relpath(vpath, _ROOT),
        }
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument(
        "--rungs", nargs="*", default=[], help="extra rung logs (JSONL) besides research/audits/sat-rungs.jsonl"
    )
    b.add_argument("--out", default=WALLMAP)
    p = sub.add_parser("plan")
    p.add_argument("--rungs", nargs="*", default=[])
    p.add_argument("--max-side", type=int, default=12)
    p.add_argument("--max-rungs", type=int, default=60)
    p.add_argument("--below", type=int, default=3, help="open G values to try below the best known SAT")
    p.add_argument("--json", help="write the rungs here, one JSON object per line")
    s = sub.add_parser("show")
    s.add_argument("--rungs", nargs="*", default=[])
    s.add_argument("--cell", help="substring of the cell key, e.g. '7x7 r2 w6'")
    st = sub.add_parser("stage", help="stage a sat_rungs.py model file as a candidate and gate it")
    st.add_argument("model", nargs="+", help="model JSON files sat_rungs.py --out-dir wrote")
    st.add_argument("--out-dir", required=True, help="staging directory for the candidates")
    st.add_argument("--authors", nargs="+", default=["vprusso"])
    st.add_argument("--model-rel", help="the committed path the model file will have (for a single model)")
    st.add_argument("--solver", default=DEFAULT_SOLVER)
    st.add_argument("--trials", type=int, default=20_000)
    st.add_argument("--notes", default="")
    st.add_argument("--no-gate", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "stage":
        for path in a.model:
            rec = stage_model(
                path,
                out_dir=a.out_dir,
                authors=a.authors,
                model_rel=a.model_rel if len(a.model) == 1 else None,
                solver=a.solver,
                trials=a.trials,
                notes=a.notes,
                gate=not a.no_gate,
            )
            print(json.dumps(rec, sort_keys=True))
        return 0
    wm = build(a.rungs)
    if a.cmd == "build":
        os.makedirs(os.path.dirname(a.out), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(wm, f, indent=1, sort_keys=True)
            f.write("\n")
        print(f"{len(wm['cells'])} cells -> {os.path.relpath(a.out, _ROOT)}")
        return 0
    if a.cmd == "show":
        show(wm, a.cell)
        return 0
    rungs = plan(wm, max_side=a.max_side, max_rungs=a.max_rungs, below=a.below)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            for r in rungs:
                f.write(json.dumps(r, sort_keys=True) + "\n")
    for r in rungs:
        print(f"{r['side']}x{r['side']} G={r['G']:2} w{r['w']} t{r['t']}  n={r['n']:3} k>={r['k_floor']}")
    print(f"{len(rungs)} rungs", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
