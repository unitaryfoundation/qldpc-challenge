"""Code pages draw the layout figure and the check matrices in the browser.

A code page used to carry the layout as an inline SVG and every check as a
row of text: the coordinates and the checks a second time, beside the JSON the
site already serves for download. The page now carries an empty figure of the
right size and collapsed, empty matrix blocks, and `DETAIL_JS` fills them from
codes/<slug>.json.

Two things are tested. The page: the shells are there, the data is not, and a
reader without the script is told where the data is. The script: its two pure
functions, `layoutGeometry` and `rowsText`, run under node against the Python
below, which is the drawing the page builder did before this change.

Fixtures only: the CSS [[72,6,6]] bilayer and the [[5,1,3]] and [[17,1,7]]
stabilizer codes the verifier ships, and small synthetic documents, so nothing
here depends on a board entry a refutation could later remove.
"""

import collections
import copy
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_site_build():
    spec = importlib.util.spec_from_file_location("site_build_detail_js", os.path.join(ROOT, "site", "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fixture(name):
    with open(os.path.join(ROOT, "verify", "fixtures", name)) as f:
        return json.load(f)


def _build(tmp_path, docs):
    """Run the full build against a board holding the given documents."""
    build = load_site_build()
    codes = tmp_path / "codes"
    codes.mkdir()
    for slug, doc in docs.items():
        with open(codes / f"{slug}.json", "w") as f:
            json.dump(doc, f)
    build.ROOT = str(tmp_path)
    build.DOCS = str(tmp_path / "docs")
    build.CERTS = str(tmp_path / "certs")
    build.build()
    return build


def _read(build, *parts):
    with open(os.path.join(build.DOCS, *parts)) as f:
        return f.read()


# ---------------------------------------------------------------------------
# the page
# ---------------------------------------------------------------------------


def test_code_page_carries_the_figure_shell_and_not_its_marks(tmp_path):
    doc = _fixture("72-6-6.json")
    build = _build(tmp_path, {"72-6-6": doc})
    page = _read(build, "codes", "72-6-6.html")

    # an empty figure, sized and labelled, that names the JSON to draw from
    [svg] = re.findall(r"<svg[^>]*class=\"lofig[^>]*></svg>", page)
    assert 'data-json="72-6-6.json"' in svg
    assert re.search(r'viewBox="0 0 \d+ \d+"', svg)
    assert 'aria-label="verified 2D layout: 72 qubit sites and 73 checks"' in svg
    # none of the marks the script draws
    for drawn in ("<polygon", "lo-chk", "class=lo-q", "class=lo-r", "data-sites", "data-s="):
        assert drawn not in page
    # the legend is still the page's: 72 qubits on 36 sites, two layers
    assert "qubit site (36)" in page
    assert "2 qubits stacked (2 layers)" in page
    assert "X check</span>" in page and "Z check</span>" in page
    # a reader without the script is pointed at the data
    assert '<a href="72-6-6.json">this code&rsquo;s JSON</a></div></noscript>' in page
    assert '<script src="../detail.js"></script>' in page


def test_code_page_carries_empty_matrix_blocks(tmp_path):
    doc = _fixture("72-6-6.json")
    build = _build(tmp_path, {"72-6-6": doc})
    page = _read(build, "codes", "72-6-6.html")

    # the counts and weights are in the page; the rows are not
    assert "<b>X-checks</b> 36 (max weight 6)" in page
    for side, rows in (("X", 36), ("Z", 37)):
        assert (
            f'<details data-rows={side} data-json="72-6-6.json">'
            f"<summary>H_{side} ({rows} checks, sparse supports)</summary>"
            "<div class=wit></div></details>"
        ) in page
    for sup in doc["checks"]["X"] + doc["checks"]["Z"]:
        if len(sup) > 2:
            assert "[" + ",".join(map(str, sup)) + "]" not in page
    assert "the rows are filled in by a script" in page
    # the data the blocks are filled from is the submission, served beside the page
    assert json.loads(_read(build, "codes", "72-6-6.json")) == doc
    assert '<a href="72-6-6.json" download' in page


def test_large_stabilizer_code_asks_for_sparse_generators(tmp_path):
    """Ask the script for sparse Pauli terms past 64 qubits.

    A dense Pauli string is mostly I there. No fixture is that large, so the
    page builder is called on an entry whose n is raised.
    """
    doc = _fixture("17-1-7.json")
    build = _build(tmp_path, {"17-1-7": doc})
    assert '<details data-rows=pauli data-json="17-1-7.json">' in _read(build, "codes", "17-1-7.html")
    [e] = build.load_entries()
    page = build.detail_page(dict(e, n=65))
    assert (
        '<details data-rows=sparse data-json="17-1-7.json"><summary>generators (17, sparse Pauli support on 65' in page
    )
    assert "data-rows=pauli" not in page


def test_detail_script_is_served_once_and_is_the_constant(tmp_path):
    build = _build(tmp_path, {"72-6-6": _fixture("72-6-6.json")})
    assert _read(build, "detail.js") == build.DETAIL_JS
    # values read from the JSON reach the page as attributes or text, never as
    # markup: the script's only innerHTML use is the copy button restoring its
    # own icon
    assert build.DETAIL_JS.count("innerHTML") == 3
    assert "insertAdjacentHTML" not in build.DETAIL_JS and "document.write" not in build.DETAIL_JS


def test_a_code_without_a_layout_has_no_figure(tmp_path):
    doc = _fixture("72-6-6.json")
    del doc["locality"]
    build = _build(tmp_path, {"72-6-6": doc})
    page = _read(build, "codes", "72-6-6.html")
    assert "Verified 2D layout" not in page and "lofig" not in page
    assert "data-rows=X" in page


# ---------------------------------------------------------------------------
# the script, under node
# ---------------------------------------------------------------------------


def _node():
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("node is not on PATH: the drawing script of the code pages cannot be tested")
        pytest.skip("node is not installed")
    return node


def _js(tmp_path, function, *args):
    """Call one exported function of DETAIL_JS under node and return its result."""
    node = _node()
    script = tmp_path / "detail.js"
    script.write_text(load_site_build().DETAIL_JS, encoding="utf-8")
    payload = tmp_path / "args.json"
    payload.write_text(json.dumps(args), encoding="utf-8")
    runner = (
        "const m=require(process.argv[1]);"
        "const a=JSON.parse(require('fs').readFileSync(process.argv[2],'utf8'));"
        "process.stdout.write(JSON.stringify(m[process.argv[3]].apply(null,a)));"
    )
    out = subprocess.run(
        [node, "-e", runner, str(script), str(payload), function],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return json.loads(out.stdout)


def _px(v):
    """Round a pixel coordinate to one decimal, halves up, as the script's Math.round does.

    The page builder used Python's round, which sends an exact tie (a
    coordinate ending in .25) to the even digit; the two differ by a tenth of
    a pixel there and nowhere else.
    """
    return math.floor(v * 10 + 0.5) / 10


def _reference_geometry(doc):
    """Return the marks of the layout figure as site/build.py drew them inline.

    Kept here as the reference for `layoutGeometry`: one line or polygon per
    check with the sites it covers, a dot per site (and a ring under it where
    qubits stack), and the pair attaining the interaction radius.
    """
    coords = [(float(c[0]), float(c[1])) for c in doc["locality"]["coordinates"]]
    if doc.get("code_type") == "stabilizer":
        X, Z = [sorted(set(g["X"]) | set(g["Z"])) for g in doc["checks"]["S"]], []
        groups = [("lo-x", X)]
    else:
        X, Z = doc["checks"]["X"], doc["checks"]["Z"]
        selfdual = sorted(map(sorted, X)) == sorted(map(sorted, Z))
        groups = [("lo-x", X)] + ([] if selfdual else [("lo-z", Z)])
    xs = [p[0] for p in coords]
    ys = [p[1] for p in coords]
    w_u = max(xs) - min(xs) or 1.0
    h_u = max(ys) - min(ys) or 1.0
    S = min(84.0, max(24.0, 560.0 / max(w_u, h_u)))
    pad = 26.0
    W = w_u * S + 2 * pad
    H = h_u * S + 2 * pad

    def T(p):
        return [_px((p[0] - min(xs)) * S + pad), _px(H - ((p[1] - min(ys)) * S + pad))]

    r_best, r_pair = 0.0, None
    for sup in X + Z:
        for i, a in enumerate(sup):
            for b in sup[i + 1 :]:
                dd = math.dist(coords[a], coords[b])
                if dd > r_best:
                    r_best, r_pair = dd, (coords[a], coords[b])

    site_ids = {}
    for p in coords:
        site_ids.setdefault(p, len(site_ids))
    shapes = []
    for cls, checks in groups:
        for sup in checks:
            pts = [coords[q] for q in sup]
            sids = " ".join(str(s) for s in sorted({site_ids[p] for p in pts}))
            if len(pts) < 2:
                continue
            if len(pts) == 2:
                shapes.append({"tag": "line", "cls": cls, "sites": sids, "pts": [T(pts[0]), T(pts[1])]})
                continue
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            ordered = sorted(pts, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
            shapes.append({"tag": "polygon", "cls": cls, "sites": sids, "pts": [T(p) for p in ordered]})
    mult = collections.Counter(coords)
    rq = _px(min(6.0, max(2.6, S * 0.11)))
    dots = []
    for site, m in mult.items():
        x, y = T(site)
        if m > 1:
            dots.append({"cls": "lo-q2", "s": site_ids[site], "cx": x, "cy": y, "r": _px(rq + 3.2)})
        dots.append({"cls": "lo-q", "s": site_ids[site], "cx": x, "cy": y, "r": rq})
    rline = None
    if r_pair:
        (x1, y1), (x2, y2) = map(T, r_pair)
        tx, ty = (x1 + x2) / 2, (y1 + y2) / 2
        start = tx < W / 2
        rline = {
            "pts": [[x1, y1], [x2, y2]],
            "tx": _px(tx + (10 if start else -10)),
            "ty": _px(ty - 8),
            "anchor": "start" if start else "end",
            "r": r_best,
            "label": f"r = {r_best:.4g}",
        }
    return {"W": W, "H": H, "shapes": shapes, "dots": dots, "rline": rline}


def _shape_points(shape):
    if shape["tag"] == "line":
        return [[shape["x1"], shape["y1"]], [shape["x2"], shape["y2"]]]
    return [[float(v) for v in point.split(",")] for point in shape["points"].split()]


def _flat(points):
    return [v for point in points for v in point]


def _assert_same_figure(got, want, *, vertex_order):
    """Compare the script's marks with the reference.

    `vertex_order` holds the polygons to the same vertex order. It is off for
    a real lattice layout: there several corners of a check can lie on one ray
    from its centroid, the two languages' atan2 may then differ in the last
    bit, and either order draws the same outline. The radius is compared as a
    number for the same reason: on a lattice many pairs attain it, and which
    of them is first past the others depends on the last bit of a hypot.
    """
    assert got["W"] == pytest.approx(want["W"]) and got["H"] == pytest.approx(want["H"])
    assert len(got["shapes"]) == len(want["shapes"])
    for g, w in zip(got["shapes"], want["shapes"]):
        assert (g["tag"], g["cls"], g["sites"]) == (w["tag"], w["cls"], w["sites"])
        gp, wp = _shape_points(g), w["pts"]
        if not vertex_order:
            gp, wp = sorted(gp), sorted(wp)
        assert _flat(gp) == pytest.approx(_flat(wp))
    assert [(d["cls"], d["s"]) for d in got["dots"]] == [(d["cls"], d["s"]) for d in want["dots"]]
    for g, w in zip(got["dots"], want["dots"]):
        assert [g["cx"], g["cy"], g["r"]] == pytest.approx([w["cx"], w["cy"], w["r"]])
    if want["rline"] is None:
        assert got["rline"] is None
        return
    assert got["rline"]["r"] == pytest.approx(want["rline"]["r"])
    assert got["rline"]["label"] == want["rline"]["label"]
    if vertex_order:
        g = got["rline"]
        assert [g["x1"], g["y1"], g["x2"], g["y2"]] == pytest.approx(_flat(want["rline"]["pts"]))
        assert [g["tx"], g["ty"]] == pytest.approx([want["rline"]["tx"], want["rline"]["ty"]])
        assert g["anchor"] == want["rline"]["anchor"]


# Generic points, so no two corners of a check share a ray from its centroid
# and one pair alone attains the radius. Qubits 4 and 5 share a site (a
# bilayer stack); the checks have weight 1 (not drawn), 2 (a line) and more.
SYNTHETIC = {
    "n": 7,
    "code_type": "CSS",
    "locality": {
        "layers": 2,
        "coordinates": [[0, 0], [3.1, 0.4], [1.3, 2.25], [4.7, 3.9], [2.2, 5.05], [2.2, 5.05], [-1.6, 3.3]],
    },
    "checks": {"X": [[0, 1, 2, 3], [4, 5, 6], [2]], "Z": [[1, 3], [0, 2, 4, 6, 3], [5, 6]]},
}


def test_layout_geometry_matches_the_reference_on_generic_points(tmp_path):
    got = _js(tmp_path, "layoutGeometry", SYNTHETIC)
    want = _reference_geometry(SYNTHETIC)
    assert [s["tag"] for s in want["shapes"]] == ["polygon", "polygon", "line", "polygon", "line"]
    assert [d["cls"] for d in want["dots"]].count("lo-q2") == 1
    _assert_same_figure(got, want, vertex_order=True)


def test_layout_geometry_draws_a_self_dual_code_once(tmp_path):
    doc = copy.deepcopy(SYNTHETIC)
    doc["checks"]["Z"] = [list(reversed(s)) for s in reversed(doc["checks"]["X"])]
    got = _js(tmp_path, "layoutGeometry", doc)
    assert {s["cls"] for s in got["shapes"]} == {"lo-x"}
    _assert_same_figure(got, _reference_geometry(doc), vertex_order=True)


def test_layout_geometry_draws_a_stabilizer_code_over_its_supports(tmp_path):
    doc = _fixture("5-1-3.json")
    doc["locality"] = {"layers": 1, "coordinates": [[0, 0], [2.3, 0.2], [3.4, 2.1], [1.2, 3.7], [-0.9, 1.9]]}
    got = _js(tmp_path, "layoutGeometry", doc)
    assert {s["cls"] for s in got["shapes"]} == {"lo-x"} and len(got["shapes"]) == 4
    _assert_same_figure(got, _reference_geometry(doc), vertex_order=True)


def test_layout_geometry_matches_the_reference_on_the_bilayer_fixture(tmp_path):
    doc = _fixture("72-6-6.json")
    got = _js(tmp_path, "layoutGeometry", doc)
    want = _reference_geometry(doc)
    assert len(want["shapes"]) == 73 and len(want["dots"]) == 72
    _assert_same_figure(got, want, vertex_order=False)


def test_layout_geometry_refuses_what_the_page_builder_refuses(tmp_path):
    build = load_site_build()
    no_layout = _fixture("5-1-3.json")
    three_d = copy.deepcopy(SYNTHETIC)
    three_d["locality"]["coordinates"] = [c + [0] for c in three_d["locality"]["coordinates"]]
    short = copy.deepcopy(SYNTHETIC)
    short["locality"]["coordinates"].pop()
    for doc in (no_layout, three_d, short):
        assert build.layout_figure(doc, "x") is None
        assert _js(tmp_path, "layoutGeometry", doc) is None
    assert build.layout_figure(SYNTHETIC, "x")


def _pauli_sparse(gen):
    xs, zs = set(gen["X"]), set(gen["Z"])
    terms = [("Y" if q in xs and q in zs else "X" if q in xs else "Z") + str(q) for q in sorted(xs | zs)]
    return " ".join(terms) if terms else "I"


def test_rows_text_is_the_text_the_page_used_to_carry(tmp_path):
    build = load_site_build()
    css = _fixture("72-6-6.json")
    for side in ("X", "Z"):
        want = "\n".join("[" + ",".join(map(str, s)) + "]" for s in css["checks"][side])
        assert _js(tmp_path, "rowsText", css, side) == want

    stab = _fixture("17-1-7.json")
    S = stab["checks"]["S"]
    assert _js(tmp_path, "rowsText", stab, "pauli") == "\n".join(build.pauli_string(g, 17) for g in S)
    assert _js(tmp_path, "rowsText", stab, "sparse") == "\n".join(_pauli_sparse(g) for g in S)
    want = "\n".join("X: [" + ",".join(map(str, g["X"])) + "]  Z: [" + ",".join(map(str, g["Z"])) + "]" for g in S)
    assert _js(tmp_path, "rowsText", stab, "symplectic") == want

    # a Y is one term, an empty generator is the identity, an unknown block is refused
    odd = {"n": 8, "checks": {"S": [{"X": [3, 0], "Z": [7, 3]}, {"X": [], "Z": []}]}}
    assert _js(tmp_path, "rowsText", odd, "sparse") == "X0 Y3 Z7\nI"
    assert _js(tmp_path, "rowsText", odd, "pauli") == "XIIYIIIZ\nIIIIIIII"
    assert _js(tmp_path, "rowsText", odd, "checks") is None
