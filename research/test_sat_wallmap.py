"""The 2D-local SAT wall map reads the rung log and the board into one frontier per cell (issue #6183)."""

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import sat_wallmap as W  # noqa: E402


def _rung(side, G, w, t, status, **over):
    row = {
        "side": side,
        "G": G,
        "w": w,
        "t": t,
        "radius": 2.0,
        "layers": 1,
        "n": side * side,
        "status": status,
        "date": "2026-11-28",
        "solver": "CaDiCaL 1.9.5 via python-sat",
        "conflict_cap": 20_000_000,
        "wall_cap_hours": 3.0,
    }
    row.update(over)
    return row


def _entry(path, side, G, w, d, k, n=None):
    n = n or side * side
    rows = [sorted({(i * 3 + j) % n for j in range(w)}) for i in range(G)]
    doc = {
        "n": n,
        "k": k,
        "code_type": "CSS",
        "family": "local-sat-css",
        "checks": {"X": rows, "Z": rows},
        "distance": {"d": d},
        "locality": {"coordinates": [[i % side, i // side] for i in range(n)], "layers": 1},
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f)


def test_counting_bound_matches_the_earlier_campaigns_rows():
    assert W.counting_bound(49, 6) == 14  # s7 G=13 w6 was closed by it
    assert W.counting_bound(36, 6) == 11  # 36-14-3 sits exactly on it
    assert W.counting_bound(64, 6) == 19 and W.counting_bound(25, 8) == 6


def test_the_frontier_is_read_off_the_log_and_the_board(tmp_path, monkeypatch):
    log = tmp_path / "rungs.jsonl"
    with open(log, "w", encoding="utf-8") as f:
        for row in (
            _rung(7, 20, 4, 2, "walled", conflicts_total=3_000_009, total_secs=1048.0, peak_rss_gb=0.9),
            _rung(7, 21, 4, 2, "SAT", k=7, secs=657.7),
            _rung(4, 5, 6, 3, "UNSAT", conflicts_total=771_877, secs=47.5),
            _rung(4, 7, 6, 3, "walled", conflicts_total=20_000_000),
            _rung(3, 3, 4, 2, "SAT", k=3, dimension=3),  # the cube is another map
        ):
            f.write(json.dumps(row) + "\n")
    codes = tmp_path / "codes"
    codes.mkdir()
    _entry(codes / "49-19-3.json", 7, 15, 6, 3, 19)
    _entry(codes / "48-11-4.json", 7, 19, 6, 4, 11, n=48)  # 48 qubits: not a full grid, not a fact here
    monkeypatch.setattr(W, "RUNG_LOG", str(log))
    wm = W.build(codes_dir=str(codes))
    cells = {W._key(c["side"], c["layers"], c["radius"], c["w"], c["t"]): c for c in wm["cells"]}
    assert set(cells) == {"7x7 r2 w4 t2", "4x4 r2 w6 t3", "7x7 r2 w6 t2"}
    c = cells["7x7 r2 w4 t2"]
    assert c["unsat_below"] == 20 and c["frontier"] == {
        "min_sat_G": 21,
        "best_k": 7,
        "max_unsat_G": 19,
        "open_G": [20],
        "walled_open_G": [20],
    }
    assert c["walled"][0]["conflicts"] == 3_000_009 and c["walled"][0]["peak_rss_gb"] == 0.9
    c = cells["4x4 r2 w6 t3"]
    assert c["frontier"]["max_unsat_G"] == 5 and c["frontier"]["min_sat_G"] is None
    assert c["frontier"]["open_G"] == [6, 7] and c["frontier"]["walled_open_G"] == [7]
    c = cells["7x7 r2 w6 t2"]
    assert c["sat"] == [
        {"G": 15, "k": 19, "source": "codes/49-19-3.json", "inferred": "t = d - 1 and G from the entry's rows"}
    ]
    assert c["frontier"]["open_G"] == [14]


def test_plan_lists_the_open_rungs_below_the_best_sat_and_the_next_grid(tmp_path, monkeypatch):
    log = tmp_path / "rungs.jsonl"
    with open(log, "w", encoding="utf-8") as f:
        f.write(json.dumps(_rung(7, 21, 4, 2, "SAT", k=7)) + "\n")
        f.write(json.dumps(_rung(7, 20, 4, 2, "walled", conflicts_total=3_000_000)) + "\n")
    monkeypatch.setattr(W, "RUNG_LOG", str(log))
    wm = W.build(codes_dir=str(tmp_path))
    rungs = W.plan(wm, max_side=8, weights=(4,), ts=(2,), below=3)
    got = {(r["side"], r["G"]) for r in rungs}
    # 7x7: the one open G below the SAT; 8x8: from the counting bound up, three rungs
    assert got == {(7, 20), (8, 26), (8, 27), (8, 28)}
    assert all(r["k_floor"] == r["n"] - 2 * r["G"] for r in rungs)
    assert rungs[0]["n"] <= rungs[-1]["n"]


def test_the_command_builds_and_shows(tmp_path, monkeypatch, capsys):
    log = tmp_path / "rungs.jsonl"
    with open(log, "w", encoding="utf-8") as f:
        f.write(json.dumps(_rung(5, 10, 4, 2, "SAT", k=5)) + "\n")
    monkeypatch.setattr(W, "RUNG_LOG", str(log))
    monkeypatch.setattr(W, "board_facts", lambda codes_dir=None: [])
    out = tmp_path / "wallmap.json"
    assert W.main(["build", "--out", str(out)]) == 0
    wm = json.loads(out.read_text(encoding="utf-8"))
    assert wm["wallmap_version"] == 1 and wm["cells"][0]["frontier"]["min_sat_G"] == 10
    assert W.main(["show", "--cell", "5x5"]) == 0
    assert "5x5 r2 w4 t2" in capsys.readouterr().out


def test_stage_packages_a_model_with_its_layout_and_recipe(tmp_path):
    """A sat_rungs.py model becomes a staged candidate with the sites as its layout and the replay recipe beside it."""
    import local_sat

    side, G, w, t, radius = 4, 5, 6, 2, 2.0
    found = None
    for spec, HX, HZ in local_sat.enumerate_local_sat_codes(
        side, G, w, t, radius, max_codes=1, seed=3, solver="cadical195"
    ):
        found = (spec, HX, HZ)
        break
    assert found is not None, "the 4x4 G=5 w6 t=2 instance is SAT ([[16,6,3]] lives there)"
    spec, HX, HZ = found
    model = tmp_path / "4x4_G5_w6_t2.json"
    with open(model, "w", encoding="utf-8") as f:
        json.dump({"spec": spec, "HX": HX.tolist(), "HZ": HZ.tolist(), "sites": spec["sites"], "k": 6}, f)
    rec = W.stage_model(
        str(model), out_dir=str(tmp_path / "stage"), authors=["tester"], model_rel="research/x/m.json", gate=False
    )
    assert rec["n"] == 16 and rec["k"] >= 6 and rec["d"] >= 3 and rec["locality_class_precheck"] == "local-2d-single"
    staged = tmp_path / "stage" / os.path.basename(rec["staged"])
    doc = json.loads(staged.read_text(encoding="utf-8"))
    assert (
        doc["family"] == "local-sat-css"
        and doc["locality"]["layers"] == 1
        and len(doc["locality"]["coordinates"]) == 16
    )
    recipe = json.loads((tmp_path / "stage" / (staged.name[:-5] + ".recipe.json")).read_text(encoding="utf-8"))
    assert recipe["spec"]["constructor"] == "local_sat.enumerate_local_sat_codes"
    assert recipe["spec"]["params"]["model_path"] == "research/x/m.json" and recipe["spec"]["rung"] == "4x4 G=5 w6 t=2"
