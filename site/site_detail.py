"""The per-code detail page (docs/codes/<slug>.html) and the sections it is built from."""

import collections
import html
import json
import math
import re
import urllib.parse

import ler_tools as lt
from check_certs import FORMAL_REFERENCE_COMMIT, formal_reference_problems, formal_reference_repo
from qldpc_verify import TS_MAX_SIZE, generator_supports, is_stabilizer
from site_assets import ACCENT, CLAUDE_ICON, EXACT, share_icon
from site_assets import DETAIL_JS as DETAIL_JS_TEMPLATE
from site_refs import cite
from site_render import MAIN_OPEN, REPO, SITE_URL, authors_html, badge, head, mathfmt, md_to_html, safe_url, sci_int
from site_rules import (
    LOCALITY_LABEL,
    WEIGHT_LABEL,
    _model_str,
    asym_detail,
    cert_level_label,
    code_description,
    family_label,
    layout_dimension,
    novelty_label,
    pauli_string,
    reach_detail,
    route_tip,
    schedule_depth_label,
)


def diag_sides(e):
    """Return the (side key, label) pairs of an entry's per-side diagnostics.

    The two CSS matrices, or the one generator Tanner graph of a stabilizer
    code (the verifier's side key S).
    """
    if e.get("code_type") == "stabilizer":
        return [("S", "S")]
    return [("X", "H_X"), ("Z", "H_Z")]


def multisize_block(rec):
    """Return the code page's "Recipe at other sizes" section for one lifted recipe (issue #4031).

    Display-only: per size, the verifier's cheap structural checks on the
    recipe rebuilt there (commutation, k >= 1, a connected Tanner graph, the
    caps), with the numbers behind them and no distance. An empty string for
    a recipe that was not lifted.

    """
    if not rec or rec.get("status") != "lifted" or not rec.get("sizes"):
        return ""
    own = rec.get("own") or {}
    rows = []
    for s in rec["sizes"]:
        if "n" not in s:
            rows.append(
                f"<li><b>{html.escape(s['label'])}</b>: does not build "
                f"({html.escape(str(s.get('error', '')))[:120]})</li>"
            )
            continue
        failed = [c for c, ok in s["checks"].items() if not ok]
        verdict = (
            "passes: commutes, encodes, connected, within the caps"
            if s["pass"]
            else "fails: "
            + ", ".join(
                {
                    "commutes": "checks do not commute",
                    "encodes": "k = 0",
                    "connected": f"{s['components']} Tanner components",
                    "within_caps": "outside the caps",
                }[c]
                for c in failed
            )
        )
        rows.append(
            f"<li><b>{html.escape(s['label'])}</b>: [[{s['n']},{s['k']}]] w={s['w']}, {html.escape(verdict)}</li>"
        )
    repro = (
        "rebuilds this entry"
        if rec.get("reproduces_entry")
        else "does not rebuild this entry's fingerprint"
        if rec.get("reproduces_entry") is False
        else "entry not compared"
    )
    return (
        "<section class=blk><h3>Recipe at other sizes</h3>"
        '<div class="kv mut">the stored construction recipe '
        f"(<code>{html.escape(rec['constructor'])}</code>, {repro} at its own parameters) rebuilt at "
        f"neighboring sizes ({html.escape(rec['rule'])}) and put through the verifier's cheap "
        "structural checks only: no distance at any size, no ranking, no tier. A recipe that holds "
        "up at other sizes is evidence of a construction rather than a tuned artifact; one that "
        "does not is a fact about the recipe, not about this entry.</div>"
        f"<div class=kv><b>passes at</b> {rec['passed']} of {rec['tried']} sizes"
        + (f" &middot; own size [[{own['n']},{own['k']}]] w={own['w']}" if "n" in own else "")
        + "</div><ul class=kv>"
        + "".join(rows)
        + "</ul></section>"
    )


# ------------------------------------------- schedule diagnostics (issue #5807)
# Depth, width, and parallelism of the committed syndrome-extraction circuits,
# derived at build time from circuits/<slug>/memory_{x,z}.stim the way girth
# and trapping sets are derived from the checks: displayed on the code page,
# never ranked. The verifier already requires every TICK segment to be a
# genuinely parallel layer (no qubit twice in a layer), so the layer count is
# the circuit's gate depth and not a formatting choice.

SCHED_TIP = (
    "schedule of the committed memory circuits, computed at build time "
    "and never ranked: qubits is every qubit the circuit addresses "
    "(data, ancilla, and flag), layers is the number of TICK-delimited "
    "parallel gate layers in the whole memory experiment, layers per "
    "round divides the layers between the data preparation and the "
    "final readout by the rounds, 2q layers and 2q gates per round are "
    "the two-qubit-gate layers and gates of one extraction round, 2q "
    "gates per layer is their mean over the two-qubit layers (the "
    "parallelism), and qubit-layers is qubits times layers, a "
    "spacetime volume"
)


def schedule_table(sched):
    """Return the code page's schedule table, one row per basis.

    The code page's schedule table: one row per basis, collapsed to one
    row when both circuits have the same figures (the usual case: the same
    skeleton prepared and read out in the other basis).
    """
    cols = (
        ("qubits", "qubits"),
        ("layers", "layers"),
        ("layers / round", "layers_per_round"),
        ("2q layers / round", "two_qubit_layers_per_round"),
        ("2q gates / round", "two_qubit_gates_per_round"),
        ("2q gates / layer", "mean_parallel"),
        ("qubit-layers", "qubit_layers"),
    )
    rows = []
    sides = [s for s in ("X", "Z") if s in sched]
    if len(sides) == 2 and sched["X"] == sched["Z"]:
        rows.append(("X, Z", sched["X"]))
    else:
        rows.extend((s, sched[s]) for s in sides)

    def cell(v):
        return "&ndash;" if v is None else f"{v:,}" if isinstance(v, int) else str(v)

    head = "".join(f"<th>{html.escape(label)}</th>" for label, _ in cols)
    body = "".join(
        f"<tr><td>{label}</td>" + "".join(f"<td class=num>{cell(row.get(key))}</td>" for _, key in cols) + "</tr>"
        for label, row in rows
    )
    return (
        f"<div class=kv{tip_attr(SCHED_TIP)}><b>schedule</b> "
        "<span class=claimed>(computed from the committed circuits; "
        "displayed, never ranked)</span></div>"
        f'<table class="lerpts sched"><thead><tr><th>basis</th>{head}</tr>'
        f"</thead><tbody>{body}</tbody></table>"
    )


def ler_curve_svg(points):
    """Return an inline SVG of per-round rate against physical rate.

    An inline SVG of per-round rate against physical rate, both axes
    logarithmic, one polyline per basis, each point marked by status.
    """
    rows = [(s, q) for s in ("X", "Z") for q in points.get(s, [])]
    if not rows:
        return ""
    W, H, L, B = 360, 170, 46, 28
    ps = sorted({q["p"] for _, q in rows})
    rates = [q["ler_per_round"] for _, q in rows if q["ler_per_round"] > 0]
    if not rates:
        return ""
    x0, x1 = math.log10(min(ps)), math.log10(max(ps))
    if x1 == x0:
        x0, x1 = x0 - 0.5, x1 + 0.5
    y0 = math.floor(math.log10(min(rates)))
    y1 = math.ceil(math.log10(max(rates)))
    if y1 == y0:
        y1 = y0 + 1

    def X(p):
        return L + (math.log10(p) - x0) / (x1 - x0) * (W - L - 12)

    def Y(r):
        return (H - B) - (math.log10(max(r, 10**y0)) - y0) / (y1 - y0) * (H - B - 10)

    out = [
        f'<svg class=lercurve viewBox="0 0 {W} {H}" width={W} height={H} '
        'role=img aria-label="measured logical error rate against physical rate">'
    ]
    for e in range(y0, y1 + 1):
        y = Y(10**e)
        out.append(
            f"<line x1={L} y1={y:.1f} x2={W - 12} y2={y:.1f} class=grid />"
            f"<text x={L - 4} y={y + 3:.1f} class=tick text-anchor=end>1e{e}</text>"
        )
    for p in ps:
        out.append(f"<text x={X(p):.1f} y={H - B + 14} class=tick text-anchor=middle>{p:g}</text>")
    out.append(f"<text x={(L + W - 12) / 2:.0f} y={H - 2} class=tick text-anchor=middle>physical rate p</text>")
    for s, cls in (("X", "lx"), ("Z", "lz")):
        decoders = sorted(
            {q.get("decoder", lt.DECODER_ID) for q in points.get(s, [])}, key=lambda d: (d != lt.DECODER_ID, d)
        )
        for dec in decoders:
            alt = "" if dec == lt.DECODER_ID else " alt"
            pts = sorted(
                (q for q in points.get(s, []) if q["ler_per_round"] > 0 and q.get("decoder", lt.DECODER_ID) == dec),
                key=lambda q: q["p"],
            )
            if len(pts) > 1:
                out.append(
                    f'<polyline class="{cls}{alt}" points="'
                    + " ".join(f"{X(q['p']):.1f},{Y(q['ler_per_round']):.1f}" for q in pts)
                    + '"/>'
                )
            for q in pts:
                out.append(
                    f'<circle class="{cls}{alt} st-{q["status"]}" cx={X(q["p"]):.1f} '
                    f"cy={Y(q['ler_per_round']):.1f} r=4>"
                    f"<title>{s} p={q['p']:g} ({html.escape(dec)}): "
                    f"{q['ler_per_round']:.3g}/round, {q['status']}</title></circle>"
                )
    out.append("</svg>")
    return "".join(out)


def layout_figure(doc, slug):
    """Return the shell of a verified 2D layout's figure, or None without a usable layout.

    The shell (issue #289) is an empty SVG already sized to the layout, and
    the legend. The marks (one translucent polygon per check, a dot per qubit
    site, the dashed pair attaining the interaction radius) are drawn by
    `DETAIL_JS` from the code's own JSON, which the site serves beside the
    page as codes/<slug>.json. Drawn here they were the coordinates and the
    checks a second time, and the largest part of the built site: on the
    2026-12-17 board, taking them and the matrix rows (`rows_block`) out of
    the pages took the site from 375 MB to 225 MB. The figure still reads the
    layout as the verifier does (checks drawn over `locality.coordinates`);
    it draws what the class was earned from, never a prettified abstraction.

    What stays in the page is what a reader without the script, or a crawler,
    can use: the size of the figure (so the page does not move when the marks
    arrive), its label, the legend with the site count, and a line saying
    where the data is.
    """
    loc = doc.get("locality")
    if not loc or "coordinates" not in loc or layout_dimension(doc) != 2:
        return None
    try:
        coords = [(float(c[0]), float(c[1])) for c in loc["coordinates"]]
    except (TypeError, ValueError, IndexError):
        return None
    if len(coords) != doc["n"]:
        return None
    if is_stabilizer(doc):
        # one kind of check: every generator drawn over its qubit support
        # (a Y factor is one qubit), in the same style as an X check
        n_checks = len(doc["checks"]["S"])
        selfdual = False
    else:
        X, Z = doc["checks"]["X"], doc["checks"]["Z"]
        selfdual = sorted(map(sorted, X)) == sorted(map(sorted, Z))
        n_checks = len(X) + len(Z)

    # scale: coordinate units -> px, clamped so tiny codes don't balloon and
    # large ones stay legible. The script repeats this arithmetic on the same
    # numbers, so its marks land inside the viewBox written here.
    xs = [p[0] for p in coords]
    ys = [p[1] for p in coords]
    w_u = max(xs) - min(xs) or 1.0
    h_u = max(ys) - min(ys) or 1.0
    S = min(84.0, max(24.0, 560.0 / max(w_u, h_u)))
    pad = 26.0
    W = w_u * S + 2 * pad
    H = h_u * S + 2 * pad

    # dense boards (many overlapping checks) drop the fill so structure stays
    # readable; the class is on the root and CSS does the rest
    dense = " lo-dense" if n_checks > 80 else ""
    mult = collections.Counter(coords)
    stacked = any(m > 1 for m in mult.values())
    parts = [
        f'<svg viewBox="0 0 {round(W)} {round(H)}" role="img" '
        f'class="lofig{dense}" data-json="{slug}.json" '
        f'aria-label="verified 2D layout: {doc["n"]} qubit sites and '
        f'{n_checks} checks"></svg>',
        '<noscript><div class="kv mut">this figure is '
        "drawn by a script from the coordinates and checks in "
        f'<a href="{slug}.json">this code&rsquo;s JSON</a></div></noscript>',
    ]

    legend = ["<div class=lolegend>"]
    if is_stabilizer(doc):
        legend.append(
            f'<span><span class=sw style="background:{ACCENT}"></span>stabilizer generator (qubit support)</span>'
        )
    elif selfdual:
        legend.append(f'<span><span class=sw style="background:{ACCENT}"></span>check (X = Z, self-dual)</span>')
    else:
        legend.append(f'<span><span class=sw style="background:{ACCENT}"></span>X check</span>')
        legend.append(f'<span><span class=sw style="background:{EXACT}"></span>Z check</span>')
    legend.append(f"<span><span class=dt></span>qubit site ({len(mult)})</span>")
    if stacked:
        legend.append(
            f"<span><span class=rg></span>2 qubits stacked ({loc.get('layers', max(mult.values()))} layers)</span>"
        )
    legend.append("<span>dashed: the pair setting the interaction radius</span>")
    legend.append(
        "<span>hover a check to isolate its qubits; click to pin "
        "&mdash; repeated clicks cycle through overlapping checks; "
        "click empty space to release</span>"
    )
    legend.append("</div>")
    return "<div class=layoutfig>" + "".join(parts) + "".join(legend) + "</div>"


def layout3d_section(doc, lay):
    """Return the layout block of a code page for a 3D layout (issue #1849).

    The layout block of a code page for a 3D layout (issue #1849): the
    verifier's measurements, since the planar figure does not apply.
    """
    P = [
        "<section class=blk><h3>Verified 3D layout</h3>",
        '<div class="kv mut">as measured by the verifier '
        "over the submitted [x, y, z] coordinates; a 3D layout earns no "
        "2D-local class and is priced by the D = 3 geometric efficiency "
        "g = 2&radic;2kd/(n&rho;r&sup3;)</div>",
        f"<div class=kv><b>interaction radius</b> {lay['interaction_radius']}</div>",
        f"<div class=kv><b>bounding box</b> {' &times; '.join(str(v) for v in lay['bbox'])}</div>",
        f"<div class=kv><b>min site spacing</b> {lay['min_site_spacing']}</div>",
        f"<div class=kv><b>max qubits per site</b> {lay['max_qubits_per_site']} (layers {lay['layers']})</div>",
    ]
    if lay.get("qubits_per_unit_volume") is not None:
        P.append(f"<div class=kv><b>qubits per unit volume</b> {lay['qubits_per_unit_volume']}</div>")
    cb = doc["locality"].get("contributed_by")
    if cb:
        parts = ["layout contributed by " + authors_html(cb["by"])]
        if cb.get("method"):
            parts.append(html.escape(cb["method"]))
        parts.append(html.escape(cb["date"]))
        P.append('<div class="kv mut">' + " &middot; ".join(parts) + "</div>")
    P.append("</section>")
    return "".join(P)


def module_section(doc, m):
    """Return the modular-layout block of a code page (issue #1846): what the verifier read from `locality.modules`.

    Cross-module checks and ports per module are what an interconnect pays
    for; qubits per module is the chip size. Sorted by module id; the
    cross-module check list is collapsed.
    """
    ids = sorted(m["qubits_per_module"], key=int)
    P = [
        "<section class=blk><h3>Modular layout</h3>",
        '<div class="kv mut">as verified: every qubit '
        "carries a module id; a check crosses a module boundary when its "
        "support spans more than one module, and a module&rsquo;s ports are "
        "the distinct other modules it shares a check with. A flag and "
        "diagnostics, not a track axis</div>",
        f"<div class=kv><b>modules</b> {m['count']}</div>",
        f"<div class=kv><b>cross-module checks</b> {m['cross_module_checks']} of {len(generator_supports(doc))}</div>",
        f"<div class=kv><b>max ports per module</b> {m['max_ports']}</div>",
        "<table class=modtable><thead><tr><th>module</th><th>qubits</th><th>ports</th></tr></thead><tbody>",
    ]
    for i in ids:
        P.append(
            f"<tr><td class=mono>{html.escape(i)}</td>"
            f"<td>{m['qubits_per_module'][i]}</td>"
            f"<td>{m['ports_per_module'][i]}</td></tr>"
        )
    P.append("</tbody></table>")
    idx = m["cross_module_check_indices"]
    if m["cross_module_checks"]:
        body = "\n".join(f"{side} {i}" for side in ("X", "Z", "S") for i in idx.get(side, []))
        P.append(
            f"<details><summary>cross-module checks "
            f"({m['cross_module_checks']}, by side and row index)</summary>"
            f"<div class=wit>{body}</div></details>"
        )
    P.append("</section>")
    return "".join(P)


def side_girth(diag, side):
    """Render one side's girth as display text: the number, or 'acyclic'."""
    g = (diag.get("tanner_girth") or {}).get(side)
    return "&middot;" if g is None else html.escape(str(g))


def ts_summary(ts):
    """Summarize the most harmful trapping-set class at each size for a hover.

    For each set size a, the smallest syndrome weight b any connected set of
    that size reaches and how many reach it, e.g. "(1,3)×72 (2,2)×36 (3,1)×4".
    The multiplication sign is the character, not an entity, so the string is
    safe both as text and inside an escaped title attribute.
    """
    best = {}
    for a, b, c in (ts or {}).get("counts", []):
        if a not in best or b < best[a][0]:
            best[a] = (b, c)
    return " ".join(f"({a},{b})×{c}" for a, (b, c) in sorted(best.items()))


GIRTH_TIP = (
    "Tanner-graph girth: the shortest cycle in the check/qubit graph a "
    "decoder runs on, per side (H_X detects Z errors, H_Z detects X "
    "errors). Longer is friendlier to belief propagation. A diagnostic "
    "computed by the verifier from H, never a ranking axis."
)
GIRTH_TIP_STAB = (
    "Tanner-graph girth: the shortest cycle in the generator/qubit "
    "graph a decoder runs on (one graph, over the generator "
    "supports). Longer is friendlier to belief propagation. A "
    "diagnostic computed by the verifier from S, never a ranking "
    "axis."
)


def girth_tip(e):
    return GIRTH_TIP_STAB if e.get("code_type") == "stabilizer" else GIRTH_TIP


TS_TIP = (
    "(a,b) trapping sets: connected sets of a qubits whose error pattern "
    "has syndrome weight b; small b at small a is what stalls iterative "
    "decoders. Shown: the smallest b at each size and how many sets reach "
    "it, sizes up to {smax} within the verifier's cost cap."
)
LDIAM_TIP = (
    "Euclidean support diameter of the stored distance witnesses in the "
    "verified layout, in units of the qubit spacing: how far the "
    "exhibited logicals spread, which governs the cost of using them "
    "(lattice surgery, logical measurement). An upper bound on the "
    "spread of the exhibited logicals only: the witnesses bound the "
    "logical weight from above and are not claimed minimal, so a "
    "tighter logical may exist."
)

ERASURE_TIP = (
    "independent-erasure failure rate at p = 0.1 (Monte Carlo, exact rank "
    "test per sample); lower is better; · = not audited. "
    "Non-scoring diagnostic (issue #5808)."
)


# The hover texts that are the same on every code page that has them (issue
# #16877). Written into each page they were about 1.8 KB of it. The page names
# one (`data-t`) and `DETAIL_JS`, served once, holds the texts and sets the
# titles; without the script a page has no hover text and is otherwise complete.
TIPS = {
    "n": "physical qubits",
    "k": "logical qubits",
    "d": "distance (smallest undetectable error)",
    "eff": "operational efficiency (BPT ratio), compared within a track at comparable n",
    "w": "max check weight",
    "w-stab": "max check weight |supp X_i ∪ supp Z_i| (a Y factor counts one qubit)",
    "asym": (
        "distance asymmetry max(d_X,d_Z)/min(d_X,d_Z): 1 = both Pauli "
        "types equally protected; larger = one side protected further, "
        "which biased-noise hardware and erasure decoding can exploit"
    ),
    "g": "geometric efficiency 4kd²/(nρ²r⁴) from the verified layout; surface code = 1",
    "g-3d": "geometric efficiency 2√2kd/(nρr³) from the verified 3D layout; kd = n at r = √2 scores 1",
    "r": "measured interaction radius: the largest check diameter in the layout, in units of the qubit spacing",
    "layers": "physical layers (e.g. 2 for a flip-chip bilayer)",
    "modules": "hardware modules the layout assigns qubits to (verified: every qubit carries a module id)",
    "eras": ERASURE_TIP,
    "stab": "general (non-CSS) stabilizer code: one Pauli-weight distance, ranked on the stabilizer board",
    "girth": GIRTH_TIP,
    "girth-stab": GIRTH_TIP_STAB,
    "rows": "row weights of each side, min to max with the mean",
    "columns": ("column weights of each side: how many checks of that type touch a qubit, min to max with the mean"),
    "ts": TS_TIP.format(smax=TS_MAX_SIZE),
    "ldiam": LDIAM_TIP,
    "sched": SCHED_TIP,
    "json": "the verified submission, served by this site",
}
_TIP_KEYS = {text: key for key, text in TIPS.items()}
DETAIL_JS = DETAIL_JS_TEMPLATE.replace("__TIPS__", json.dumps(TIPS, separators=(",", ":")))


def tip_attr(text):
    """Return the attribute that gives an element this hover text: its name in TIPS, or the text itself."""
    key = _TIP_KEYS.get(text)
    return f" data-t={key}" if key else f' title="{html.escape(text)}"'


def girth_cell_title(e):
    d = e["diag"]
    ts = d.get("trapping_sets") or {}
    parts = [", ".join(f"{lab} girth {side_girth(d, side)}" for side, lab in diag_sides(e))]
    for side, lab in diag_sides(e):
        summ = ts_summary(ts.get(side))
        if summ:
            parts.append(f"{lab} trapping sets {summ}")
    return "; ".join(parts) + ". " + girth_tip(e) + " " + TS_TIP.format(smax=ts.get("max_size", "?"))


def ldiam_cell_title(e):
    ld = e["diag"].get("logical_diameter") or {}
    if not ld:
        return "no verified layout; the witness diameter is undefined"
    parts = ", ".join(f"{side} witness {ld[side]}" for side in ("X", "Z", "P") if side in ld)
    return parts + ". " + LDIAM_TIP


def formal_reference_block(cert):
    """Return the code page's line for a certificate's external formal proof, or "".

    ``formal_reference`` (schema/cert.schema.json) points at a proof the
    challenge never builds, so it is shown as a reference and never as a
    verification level, and it changes nothing the board says about the
    distance. Every field is certificate data (Tier 0, untrusted) and is
    rendered as escaped text in a code span; the repository links to the
    pinned tree only when the repository and commit pass the strict checks
    of verify/check_certs.py, and a malformed reference is not shown at all.
    """
    ref = (cert or {}).get("formal_reference")
    if not isinstance(ref, dict) or formal_reference_problems("", {"formal_reference": ref}):
        return ""
    key = formal_reference_repo(ref["repo"])
    commit = ref["commit"]

    def code(value):
        return f"<code>{html.escape(str(value))}</code>"

    repo_html = code(key)
    if key and FORMAL_REFERENCE_COMMIT.fullmatch(commit):
        href = safe_url(f"https://github.com/{key}/tree/{commit}", allow_relative=False)
        repo_html = f'<a href="{href}">{repo_html}</a>'
    parts = [
        f"repository {repo_html} @ {code(commit[:12])}",
        f"theorem {code(ref['theorem'])}",
        f"checker {code(ref['checker'])}",
    ]
    if ref.get("axioms"):
        parts.append("axioms (as reported) " + ", ".join(code(a) for a in ref["axioms"]))
    return (
        "<div class=kv><b>formal proof</b> "
        "<span class=claimed>Formal proof (external, not checked by the challenge)</span>: "
        + " &middot; ".join(parts)
        + "</div>"
    )


def cert_side_notes(cert):
    """One line per certified side, for the certificate row of a code page.

    The solver certifiers write a ``note`` per side ("no logical < d exists").
    A formal certificate (schema tier ``formal``) carries only ``value`` and
    ``exact`` per side, since its statement lives in the replayed theorem, so
    the same sentence is built from those; certs/1000-406-6.json was the first
    one and it stopped the site build with a KeyError.
    """
    out = []
    for side, sv in (cert.get("sides") or {}).items():
        v = sv or {}
        note = v.get("note")
        if not note and v.get("exact"):
            note = f"no logical < {v.get('value', cert.get('d'))} exists"
        if note:
            out.append(f"{side}: {note}")
    return "; ".join(out)


def rows_block(slug, kind, label):
    """Return a collapsed matrix block whose rows the browser fills in when it is opened.

    The rows are read from the code's JSON (`rowsText` in `DETAIL_JS`).
    `kind` is "X" or "Z" for a CSS check matrix as sparse supports, and
    "pauli", "sparse" or "symplectic" for a stabilizer code's generators.
    """
    return (
        f'<details data-rows={kind} data-json="{slug}.json"><summary>{label}</summary><div class=wit></div></details>'
    )


ROWS_NOSCRIPT = (
    '<noscript><div class="kv mut">the rows are filled '
    "in by a script from this code&rsquo;s JSON, linked below</div></noscript>"
)


def detail_page(e, recipe=None):
    """Return the detail page of entry ``e``; ``recipe`` is its row of the multi-size table, if any."""
    doc, cert = e["doc"], e["cert"]
    n, k, d = e["n"], e["k"], e["d"]
    P = [
        head(
            f"[[{n},{k},{d}]] {family_label(e['family'])} code ({e['slug']}) · QEC Challenge",
            rel="../",
            path=f"codes/{e['slug']}.html",
            description=code_description(e),
            page_properties={
                "page_type": "code_detail",
                "code_tier": e["tier"],
                "code_origin": e["origin"],
                "code_family": e["family"],
                "locality_class": e["locality_class"],
                "weight_class": e["weight_class"],
            },
            sprite=False,
        )
    ]
    stab = e["code_type"] == "stabilizer"
    P.append(MAIN_OPEN)
    if stab:
        P.append('<a class=back href="../stabilizer.html">&larr; back to the stabilizer board</a>')
    else:
        P.append('<a class=back href="../">&larr; back to the board</a>')
    P.append(
        f'<div class=codehead><span class="mono big">[[{n},{k},{d}]]</span> '
        f"{badge(e['tier'], e.get('d_lb'))}"
        + (f'<span class="tchip stab"{tip_attr(TIPS["stab"])}>stabilizer</span>' if stab else "")
        + (
            f'<span class="tchip relabel" title="declared Clifford relabeling '
            f'of {html.escape(e["relabel_of"])}">relabel</span>'
            if e.get("relabel_of")
            else ""
        )
        + (
            f'<span class="reachchip {e["reach"]}" title="{reach_detail(e)}">'
            f"{'unreached' if e['reach'] == 'unreached' else 'lighter found'}</span>"
            if e.get("reach") in ("unreached", "refuted")
            else ""
        )
        + "</div>"
    )
    if e.get("relabel_of"):
        par = html.escape(e["relabel_of"])
        blocks = f" on blocks of {int(e['relabel_m'])} qubits" if e.get("relabel_m") else ""
        P.append(
            f'<div class="kv mut">declared Clifford '
            f'relabeling of <a href="{par}.html">{par}</a>{blocks}: the '
            "same n, k and code space as that entry under a Clifford that "
            "is not weight preserving, so the distance here was bought with "
            "check weight and kd^2/n is not a construction result "
            "(issue #2802)</div>"
        )

    P.append("<div class=params>")
    params = [
        ("n", n, TIPS["n"]),
        ("k", k, TIPS["k"]),
        ("d", d, TIPS["d"]),
        ("kd&sup2;/n", e["eff"], TIPS["eff"]),
        ("w", e["w"], TIPS["w-stab" if stab else "w"]),
    ]
    if e["asym"] is not None:
        params.append(
            (
                "X/Z",
                f"{e['asym']:.3g}",
                TIPS["asym"],
            )
        )
    if e.get("geo") is not None:
        params.append(
            (
                "g",
                f"{e['geo']:.3g}",
                TIPS["g" if e["geo_dim"] == 2 else "g-3d"]
                + ("" if e["tier"] == "exact" else "; inherits the upper-bound distance tier"),
            )
        )
        params.append(
            (
                "r",
                e["geo_r"],
                TIPS["r"],
            )
        )
    if "locality" in doc:
        loc = doc["locality"]
        params.append(("layers", loc.get("layers", 1), TIPS["layers"]))
    if e.get("route_total") is not None:
        params.append(("swaps", e["route_total"], route_tip(e)))
    if e["modular"]:
        params.append(
            (
                "modules",
                e["modules"]["count"],
                TIPS["modules"],
            )
        )
    if e.get("erasure_fail") is not None:
        params.append(
            (
                "eras",
                f"{e['erasure_fail']:.3g}",
                ERASURE_TIP,
            )
        )
    for lab, val, tip in params:
        P.append(f"<div class=cell{tip_attr(tip)}><div class=l>{lab}</div><div class=v>{val}</div></div>")
    P.append("</div>")

    # share: a link back to this entry plus pre-filled posts
    url = f"{SITE_URL}/codes/{e['slug']}.html"
    msg = f"[[{n},{k},{d}]] quantum LDPC code on the QEC Challenge"
    q = urllib.parse.quote
    x_url = f"https://twitter.com/intent/tweet?text={q(msg)}&url={q(url)}"
    bsky_url = f"https://bsky.app/intent/compose?text={q(msg + ' ' + url)}"
    li_url = "https://www.linkedin.com/sharing/share-offsite/?url=" + q(url)
    P.append(
        "<section class=blk><h3>Share this result</h3>"
        "<div class=share>"
        f'<button class=sharebtn type=button data-copy="{html.escape(url)}" '
        f'aria-label="Copy link" title="Copy link">{share_icon("link", 18)}</button>'
        f'<a class=sharebtn href="{html.escape(x_url)}" target=_blank '
        f'rel=noopener aria-label="Post on X" title="Post on X">{share_icon("x", 16)}</a>'
        f'<a class=sharebtn href="{html.escape(bsky_url)}" target=_blank '
        f'rel=noopener aria-label="Share on Bluesky" title="Bluesky">'
        f"{share_icon('bluesky', 18)}</a>"
        f'<a class=sharebtn href="{html.escape(li_url)}" target=_blank '
        f'rel=noopener aria-label="Share on LinkedIn" title="LinkedIn">'
        f"{share_icon('linkedin', 16)}</a>"
        "</div></section>"
    )

    # distance + certificate
    P.append("<section class=blk><h3>Distance</h3>")
    if stab:
        # one side: the Pauli weight of a logical operator, Y counting once.
        # The witness is a Pauli operator, shown as a letter string with its
        # X and Z supports (the stored form) underneath.
        P.append(
            '<div class="kv mut">a general stabilizer '
            "code has no X and Z sides: d is the minimum Pauli weight of "
            "a nontrivial logical operator (a Y factor counts one qubit), "
            "and the witness is one Pauli operator that commutes with "
            "every generator and is not a product of them</div>"
        )
        sides_shown = [("P", "d")]
    else:
        P.append(
            f"<div class=kv><b>X/Z asymmetry</b> {e['asym']:.3g} &middot; "
            f"{asym_detail(e)} "
            "<span class=claimed>(max(d_X,d_Z)/min(d_X,d_Z); each side "
            "carries its own earned tier: = certified exact, &le; witness "
            "upper bound)</span></div>"
        )
        sides_shown = [("X", "d_X"), ("Z", "d_Z")]
    for side, label in sides_shown:
        if side in doc["distance"]:
            sd = doc["distance"][side]
            wit = sd["witness"]
            if isinstance(wit, dict):
                hamming = len(wit["X"]) + len(wit["Z"])
                wlen = len(set(wit["X"]) | set(wit["Z"]))
                ylen = hamming - wlen
                wit_text = f"witness Pauli weight {wlen}" + (
                    f" ({ylen} Y factor{'s' if ylen != 1 else ''}; Hamming weight over 2n bits {hamming})"
                    if ylen
                    else ""
                )
                wit_body = html.escape(pauli_string(wit, n)) + f"\nX: {wit['X']}\nZ: {wit['Z']}"
                wit_sum = f"witness operator (Pauli string, {wlen} qubits)"
            else:
                wlen = len(wit)
                wit_text = f"witness weight {wlen}"
                wit_body = str(wit)
                wit_sum = f"witness operator (support, {wlen} qubits)"
            P.append(
                f"<div class=kv><b>{label}</b> {sd['value']} "
                f"&middot; {wit_text} "
                f"({'claimed ' + sd['confidence']})</div>"
            )
            wp = sd.get("witness_provenance")
            if wp:
                parts = ["witness found by " + authors_html(wp["found_by"])]
                if wp.get("tool"):
                    parts.append(html.escape(wp["tool"]))
                parts.append(f"found at {sci_int(wp['found_at_samples'])} trials")
                if wp.get("survived_samples"):
                    parts.append(f"survived {sci_int(wp['survived_samples'])} trials")
                parts.append(html.escape(wp["date"]))
                P.append('<div class="kv mut">' + " &middot; ".join(parts) + "</div>")
            P.append(f"<details><summary>{wit_sum}</summary><div class=wit>{wit_body}</div></details>")
    if cert and cert.get("d_exact"):
        notes = cert_side_notes(cert)
        level = (cert.get("verification") or {}).get("level", "solver")
        P.append(
            f"<div class=kv><b>certificate</b> "
            f"<span class=cert-ok>exact, d = {d}</span> &middot; "
            f"{html.escape(cert.get('solver', ''))} &middot; "
            f"{cert_level_label(level)}</div>"
            f'<div class="kv mut">{html.escape(notes)}</div>'
        )
    elif cert and e.get("d_lb"):
        lb = e["d_lb"]
        v = cert.get("verification") or {}
        rungs = []
        for side, blk in (cert.get("sides") or {}).items():
            lad = (blk or {}).get("ladder") or []
            if lad:
                rungs.append(
                    f"{side}: "
                    + " ".join(f"W={r['W']} {r['status']}" for r in lad)
                    + f" (d_{side} &ge; {blk.get('proved_min')})"
                )
            elif (blk or {}).get("proved_min"):
                rungs.append(f"{side}: d_{side} &ge; {blk['proved_min']}")
        P.append(
            f"<div class=kv><b>certificate</b> "
            f"<span class=cert-ok>partial, {lb} &le; d &le; {d}</span> &middot; "
            f"{html.escape(cert.get('solver', ''))} &middot; level "
            f"{html.escape(v.get('level', 'solver'))} "
            "<span class=claimed>(a proven lower bound below the witnessed "
            "upper bound: no logical lighter than the bound exists on either "
            "side; the gap is what is still unproven)</span></div>"
            f'<div class="kv mut">{"; ".join(rungs)}</div>'
        )
    elif stab:
        P.append(
            "<div class=kv><b>certificate</b> "
            "<span class=cert-no>none yet &middot; distance stands as a "
            "self-certified upper bound (d &le;); a stabilizer entry is "
            "certified in Pauli weight by the certification sweep's "
            "tropidist backend (research/certs/tropidist_certify.py), a "
            "solver verdict rather than a machine-checked proof</span></div>"
        )
    else:
        P.append(
            "<div class=kv><b>certificate</b> "
            "<span class=cert-no>none yet &middot; distance stands as a "
            "self-certified upper bound (d &le;)</span></div>"
        )
    reach = reach_detail(e)
    if reach:
        P.append(
            f"<div class=kv><b>independent search</b> {reach} "
            "<span class=claimed>(the weekly sweep&rsquo;s own searches, not the "
            "submitter&rsquo;s, from receipts/search_reach.json; a label, never a "
            "rank)</span></div>"
        )
    P.append(formal_reference_block(cert))
    P.append("</section>")

    # the recipe at other sizes (issue #4031): display-only, like the
    # diagnostics below; present when the entry's repro manifest carries a
    # recipe the kit can lift.
    P.append(multisize_block(recipe))

    # diagnostics (issue #1844): decoder-friendliness read off H and the
    # spread of the stored witnesses read off the layout, as the verifier
    # computed them. Evidence shown beside the code, never a ranking input.
    diag = e.get("diag") or {}
    if diag.get("tanner_girth"):
        P.append("<section class=blk><h3>Diagnostics</h3>")
        P.append(
            '<div class="kv mut">computed by the '
            "verifier from the parity checks, the layout, and the stored "
            "witnesses; shown as evidence, not used for ranking</div>"
        )
        dsides = diag_sides(e)
        girths = " &middot; ".join(f"{lab} {side_girth(diag, side)}" for side, lab in dsides)
        P.append(
            f"<div class=kv{tip_attr(girth_tip(e))}><b>girth</b> "
            f"{girths} "
            "<span class=claimed>(shortest cycle of "
            + ("the generator Tanner graph" if stab else "each side&rsquo;s Tanner graph")
            + "; longer is friendlier to belief propagation)</span></div>"
        )
        wp = diag.get("weight_profile") or {}

        def prof(side, which):
            pr = (wp.get(side) or {}).get(which) or {}
            if not pr:
                return "&middot;"
            return f"{pr['min']}&ndash;{pr['max']} (mean {pr['mean']})" if pr["min"] != pr["max"] else f"{pr['min']}"

        P.append(
            f"<div class=kv{tip_attr(TIPS['rows'])}><b>check weights</b> "
            + " &middot; ".join(f"{lab} {prof(side, 'row')}" for side, lab in dsides)
            + "</div>"
        )
        P.append(
            f"<div class=kv{tip_attr(TIPS['columns'])}>"
            "<b>qubit degrees</b> "
            + " &middot; ".join(f"{lab} {prof(side, 'column')}" for side, lab in dsides)
            + "</div>"
        )
        ts = diag.get("trapping_sets") or {}
        smax = ts.get("max_size", "?")
        for side, lab in dsides:
            st = ts.get(side) or {}
            if not st:
                continue
            done = st.get("complete_through_size", 0)
            note = "" if done == smax else f"; sizes above {done} skipped under the cost cap"
            lines = "\n".join(f"({a},{b}): {c}" for a, b, c in st.get("counts", []))
            P.append(
                f"<div class=kv{tip_attr(TS_TIP.format(smax=smax))}>"
                f"<b>trapping sets {lab}</b> {ts_summary(st)} "
                f"<span class=claimed>(smallest syndrome weight at each size, "
                f"connected sets of up to {smax} qubits{note})</span></div>"
            )
            P.append(
                f"<details><summary>full (size, syndrome weight): count census "
                f"for {lab}</summary><div class=wit>{lines}</div></details>"
            )
        ld = diag.get("logical_diameter")
        if ld:
            vals = " &middot; ".join(f"{side} {ld[side]}" for side in ("X", "Z", "P") if side in ld)
            P.append(
                f"<div class=kv{tip_attr(LDIAM_TIP)}>"
                f"<b>witness diameter</b> {vals} "
                "<span class=claimed>(Euclidean support diameter of the stored "
                "distance witnesses in the layout; an upper bound on the "
                "exhibited logicals&rsquo; spread, not a minimum over all "
                "logicals)</span></div>"
            )
        P.append("</section>")

    # circuit tier (RFC 0001, issue #505): the entry ships syndrome-extraction
    # memory circuits and a witness-backed circuit-level distance; render what
    # the verifier established, in the same shape as the distance section.
    circ = doc.get("circuit")
    gate_src = (
        doc["transversal_gates"]
        if isinstance(doc.get("transversal_gates"), dict)
        else (circ if isinstance(circ, dict) else {})
    )

    def gate_html():
        out = []
        gates = [g for g in e.get("gates") or [] if g.get("verified")]
        if not gates:
            return out
        out.append(
            f"<div class=kv><b>transversal gates</b> {len(gates)} "
            "verified <span class=claimed>(qubit permutation, "
            "uniform Clifford, or block-to-block CX; action checked "
            "over GF(2) modulo stabilizers)</span></div>"
        )
        if any(g["gate"] == "diagonal" for g in gates):
            out.append(
                "<div class=kv><span class=claimed>A diagonal phase layer is checked on its phases mod 8. Its width is "
                "the largest block of qubits connected through shared gates; the layer has depth 1 only if a gate "
                "on that many qubits is native.</span></div>"
            )
        # computed.transversal_gates has one entry per claim, in claim
        # order (verify_gates appends as it walks the gate block), so the
        # two lists align by index. A derived CX claim (issue #11597) has no
        # stored spec; it is appended after the stored ones, so pad the spec
        # list to keep the alignment.
        stored_specs = list(gate_src.get("gates") or [])
        computed_gates = e.get("gates") or []
        specs = stored_specs + [{}] * max(0, len(computed_gates) - len(stored_specs))
        for g, spec in zip(computed_gates, specs):
            if not g.get("verified"):
                continue
            kind = {
                "permutation": "qubit permutation",
                "H": "H on every qubit",
                "S": "S on every qubit",
                "CX": "CX between two blocks (control unprimed, target primed)",
                "match": "W<=2 diagonal layer",
                "signed_s": "XS on one sublattice, XS^dagger on the other",
                "diagonal": "diagonal phase layer",
            }[g["gate"]]
            if g["gate"] == "match" and "clifford" in g:
                ent = "CZ" if g["clifford"] == "S" else "CZ#"
                kind = f"{g['clifford']} on {g.get('support_size')} qubits with {ent} on {g.get('pairs')} pairs"
                size = g.get("pauli_correction")
                if size:
                    kind += f", then a Pauli correction: X on {size['X']} and Z on {size['Z']} qubits"
            if g["gate"] == "signed_s" and "support_a_size" in g:
                kind = f"XS on {g['support_a_size']} qubits, XS^dagger on {g.get('support_b_size')} qubits"
            if g["gate"] != "permutation" and not g.get("permutation_trivial", True):
                kind += " with a qubit permutation"
            # A basis-free claim verifies only that the gate is a non-trivial
            # logical gate, not which logical operation it is (transversal H on
            # a k > 1 code is generally logical H composed with a permutation or
            # basis change), so its free-text name is not shown beside
            # "verified": the label is the gate type.
            label = html.escape(g["gate"] if g.get("basis_free") else (g.get("name") or g["gate"]))
            if g.get("basis_free"):
                # basis-free claim: verified to be a logical gate, with no
                # basis declared and so no action to show
                how = "logical gate (basis-free claim: no logical basis declared, action not recorded)"
            if g["gate"] == "diagonal":
                kind = (
                    f"phase layer of {g['layer_size']} gates on {g['layer_qubits']} qubits, width {g['width']}, "
                    f"gates {'' if g['disjoint'] else 'not '}on disjoint qubits"
                )
                counts = ", ".join(f"{c} {name}" for name, c in g["logical_counts"].items() if c)
                how = (
                    f"{'non-Clifford' if g['level'] == 3 else 'Clifford'} logical gate (level {g['level']}) "
                    f"<span class=claimed>(coefficients by type in the {g['counts_basis']} logical basis: "
                    f"{counts})</span>"
                )
            detail = None
            if not g.get("basis_free"):
                # The logical action is a 2m x 2m binary symplectic matrix;
                # at k = 30 its generator-by-generator listing runs to
                # thousands of words. The page leads with what the matrix is
                # (gate_action_summary, the site's reading of the verified
                # mapping), shows it as a picture, and keeps the listing one
                # mapping per line behind a toggle. A short listing (k = 1, 2)
                # stays inline.
                qubits, rows = gate_action_matrix(g["action"])
                moves = [f"{a} \u2192 {' '.join(b)}" for a, b in g["action"].items() if b != [a]]
                how = html.escape(gate_action_summary(qubits, rows))
                if sum(len(t) for t in moves) <= 120:
                    how += f" <span class=claimed>({html.escape(', '.join(moves))})</span>"
                else:
                    detail = (
                        f"<details class=gateact><summary>logical action: {2 * len(qubits)} x "
                        f"{2 * len(qubits)} matrix and {len(moves)} mappings</summary>"
                        f"<div class=gatewrap>{gate_action_svg(qubits, rows)}"
                        "<div class=gatecap>Row r is the image of logical generator r (the X generators, then "
                        "the Z generators, each in qubit order); its X part is left of the line and its Z "
                        "part right. A filled cell is a 1.</div></div>"
                        f"<div class='wit gatelist'>{html.escape(chr(10).join(moves))}</div></details>"
                    )
            out.append(f"<div class=kv><b>{label}</b> {html.escape(kind)} &middot; {how}</div>")
            if detail:
                out.append(detail)
            perm = spec.get("permutation")
            if perm and not g.get("permutation_trivial", True):
                out.append(
                    f"<details><summary>qubit permutation (image of "
                    f"each qubit)</summary><div class=wit>"
                    f"{html.escape(str(perm))}</div></details>"
                )
            if g["gate"] == "diagonal":
                listing = " ".join(f"{t['gate']}{t['qubits']}" for t in spec["layer"])
                out.append(
                    f"<details><summary>gates of the layer</summary><div class=wit>"
                    f"{html.escape(listing)}</div></details>"
                )
            corr = spec.get("pauli_correction")
            if corr and g.get("pauli_correction"):
                listing = "; ".join(f"{p} = {corr[p]}" for p in ("X", "Z"))
                out.append(
                    f"<details><summary>Pauli correction (qubits, applied after the "
                    f"layer; Y where both)</summary><div class=wit>"
                    f"{html.escape(listing)}</div></details>"
                )
        lg = gate_src.get("logicals") or {}
        if lg:
            basis = "; ".join(f"{p}{i} = {sup}" for p in ("X", "Z") for i, sup in enumerate(lg.get(p) or []))
            out.append(
                f"<details><summary>logical basis the gate actions "
                f"refer to</summary><div class=wit>{html.escape(basis)}"
                f"</div></details>"
            )
        return out

    if circ:
        P.append("<section class=blk><h3>Circuit tier</h3>")
        P.append(
            '<div class="kv mut">syndrome-extraction '
            "memory circuits committed under "
            f'<a href="{REPO}/circuits/{e["slug"]}">circuits/'
            f"{e['slug']}/</a> &middot; canonical noise recipe, "
            f"{circ.get('rounds')} rounds, stim "
            f"{html.escape(str(circ.get('stim_version', '?')))}</div>"
        )
        # circuit credit: like the layout credit (issue #648), the
        # contributed_by of the circuit block is shown beside the circuits it
        # is for, never in the authors line.
        cb = circ.get("contributed_by")
        if cb:
            parts = ["circuit contributed by " + authors_html(cb["by"])]
            if cb.get("method"):
                parts.append(html.escape(cb["method"]))
            parts.append(html.escape(cb["date"]))
            P.append('<div class="kv mut">' + " &middot; ".join(parts) + "</div>")
        if e.get("sched"):
            P.append(schedule_table(e["sched"]))
        dc = circ.get("d_circ") or {}
        vals = [dc[s]["value"] for s in ("X", "Z") if s in dc]
        if vals:
            eff_c = min(vals)
            depth = schedule_depth_label(e.get("sched"))
            P.append(
                f"<div class=kv><b>d_circ</b> &le; {eff_c} "
                "<span class=claimed>(min over bases; penalty-only, "
                "each basis clamped to the distance of the logical it "
                "protects, so the min is &le; d)</span>"
                + (
                    f" &middot; {depth} layers per round <span class=claimed>"
                    "(the deeper basis; computed, never ranked)</span>"
                    if depth is not None
                    else ""
                )
                + "</div>"
            )
        for s in ("X", "Z"):
            claim = dc.get(s)
            if not claim:
                continue
            wit = claim.get("witness") or []
            P.append(
                f"<div class=kv><b>d_circ^{s}</b> {claim['value']} "
                f"&middot; fault-set witness of {len(wit)} mechanisms "
                f"({'claimed ' + claim.get('confidence', '?')})</div>"
            )
            P.append(
                f"<details><summary>witness fault set (mechanism "
                f"indices in the DEM derived from the committed .stim, {len(wit)})</summary>"
                f"<div class=wit>{wit}</div></details>"
            )
        ler = circ.get("ler")
        if ler:
            # measured logical error rate: the prefactor d_circ cannot see,
            # one point per physical rate (issue #1278). The highest-rate
            # point was verified by the PR gate; every other point carries
            # the weekly post-merge receipt's verdict, or "pending".
            status_text = {
                "gate": "verified at PR time",
                "verified": "verified post-merge",
                "failed": "FAILED post-merge replication: does not count",
                "unverifiable": "unverifiable within the post-merge budget: does not count",
                "pending": "pending post-merge replication",
            }
            pts = e.get("ler_points") or {}
            P.append(ler_curve_svg(pts))
            P.append(
                "<table class=lerpts><thead><tr><th>basis</th><th>decoder</th><th>p</th>"
                "<th>ler/round</th><th>95% CI</th><th>failures/shots</th>"
                "<th>status</th></tr></thead><tbody>"
            )
            for s in ("X", "Z"):
                for q in pts.get(s, []):
                    lo, hi = q.get("ci95", ["?", "?"])
                    st = q["status"]
                    extra = ""
                    rec = q.get("receipt")
                    if rec and rec.get("replica_shots"):
                        extra = (
                            f" ({rec['replica_failures']}/"
                            f"{sci_int(rec['replica_shots'])} replica shots, "
                            f"{q.get('measured_at', '')[:10]})"
                        )
                    P.append(
                        f'<tr class="st-{st}"><td>{s}</td>'
                        f"<td class=mono>{html.escape(q.get('decoder', lt.DECODER_ID))}</td>"
                        f"<td>{q['p']:g}</td>"
                        f"<td class=num>{q['ler_per_round']:.3g}</td>"
                        f"<td class=num>[{lo:.3g}, {hi:.3g}]</td>"
                        f"<td class=num>{q['failures']}/{sci_int(q['shots'])}</td>"
                        f"<td>{status_text.get(st, st)}{html.escape(extra)}</td></tr>"
                    )
            P.append("</tbody></table>")
            decs = sorted(
                {q.get("decoder", lt.DECODER_ID) for rows in pts.values() for q in rows},
                key=lambda d: (d != lt.DECODER_ID, d),
            )
            P.append(
                "<div class=kv><span class=claimed>"
                + "; ".join(
                    f"{html.escape(d)}: {html.escape(lt.DECODERS[d]['implementation'])}"
                    for d in decs
                    if d in lt.DECODERS
                )
                + f". The headline rate and the LER record read the reference decoder "
                f"{html.escape(lt.DECODER_ID)}; other decoders are separate, dashed curves. "
                f"Rates are compared across entries only at equal p and equal decoder; a "
                f"point whose per-shot failure fraction would exceed 1/2 is not admitted"
                "</span></div>"
            )
        else:
            P.append(
                '<div class="kv mut">no measured '
                "logical error rate yet; d_circ is a floor, and the "
                "measured tier records the prefactor it cannot see"
                "</div>"
            )
        if gate_src is circ:
            P.extend(gate_html())
        P.append("</section>")
    if gate_src is not circ and gate_src:
        gate_section = gate_html()
        if gate_section:
            P.append("<section class=blk><h3>Transversal gates</h3>")
            P.extend(gate_section)
            P.append("</section>")

    # verified 2D layout (issue #289): draw the layout the locality class was
    # earned from, not just its numbers
    fig = layout_figure(doc, e["slug"])
    if e["geo_dim"] == 3 and e["layout"]:
        P.append(layout3d_section(doc, e["layout"]))
    if fig:
        P.append("<section class=blk><h3>Verified 2D layout</h3>")
        P.append(
            '<div class="kv mut">as measured by the '
            "verifier: every check drawn over the submitted coordinates; "
            "the interaction radius is the longest dashed pair</div>"
        )
        # layout credit (issue #648): mirrors the witness_provenance line on
        # the distance block -- credit shown beside the artifact it is for,
        # never in the authors line (see check_authorship's layout binding).
        cb = doc["locality"].get("contributed_by")
        if cb:
            parts = ["layout contributed by " + authors_html(cb["by"])]
            if cb.get("method"):
                parts.append(html.escape(cb["method"]))
            parts.append(html.escape(cb["date"]))
            P.append('<div class="kv mut">' + " &middot; ".join(parts) + "</div>")
        P.append(fig)
        if e.get("route_total") is not None:
            P.append(
                "<div class=kv><b>routing cost</b> "
                f"{e['route_total']} nearest-neighbor SWAPs per round in "
                f"total, at most {e['route_max']} for one check "
                "<span class=claimed>(heuristic: MST lower bound on the "
                "layout, with one lattice step = the minimum qubit "
                f"spacing {e['route_step']:g}; not a rank)</span></div>"
            )
        P.append("</section>")

    # modular layout (issue #1846): the verifier's module diagnostics, shown
    # as numbers beside the layout they were read from
    if e["modular"]:
        P.append(module_section(doc, e["modules"]))

    # construction / provenance
    pr = doc["provenance"]
    P.append("<section class=blk><h3>Construction &amp; provenance</h3>")
    P.append(f"<div class=kv><b>authors</b> {authors_html(pr['authors'])}</div>")
    if pr.get("origin") == "baseline":
        provenance_status = "literature baseline"
    else:
        provenance_status = "submitted through the challenge"
    P.append(f"<div class=kv><b>provenance</b> {provenance_status}</div>")
    if pr.get("origin") != "baseline":
        P.append(f"<div class=kv><b>novelty</b> {html.escape(novelty_label(pr.get('novelty', 'unknown')))}</div>")
    P.append(f"<div class=kv><b>construction</b> {mathfmt(pr.get('construction', ''))}</div>")
    model = _model_str(pr.get("model", ""))
    if model:
        mark = f"{CLAUDE_ICON} " if model.startswith("Claude") else ""
        P.append(
            "<div class=kv><b>model</b> "
            f"<span class=modelmark>{mark}</span>{html.escape(model)} "
            "<span class=claimed>(claimed, not verified)</span></div>"
        )
    elif pr.get("origin") == "baseline":
        P.append("<div class=kv><b>model</b> <span class=claimed>classical construction (no AI model)</span></div>")
    harness = pr.get("harness", "")
    if harness:
        P.append(
            "<div class=kv><b>harness</b> "
            f"{html.escape(harness)} "
            "<span class=claimed>(claimed, not verified)</span></div>"
        )
    if pr.get("references"):
        refs = [cite(r, rel="../") for r in pr["references"]]
        # A baseline IS the cited paper's code; a submission only builds on the
        # family it cites, so don't label its reference as if it were the source.
        lbl = "reference" if pr.get("origin") == "baseline" else "builds on"
        P.append(f"<div class=kv><b>{lbl}</b> {', '.join(refs)}</div>")
    if pr.get("date"):
        P.append(f"<div class=kv><b>date</b> {html.escape(pr['date'])}</div>")
    if pr.get("notes"):
        P.append(f"<div class=kv><b>notes</b> {html.escape(pr['notes'])}</div>")
    P.append(
        "<div class=kv><b>family</b> "
        f"{html.escape(family_label(e['family']))} "
        "<span class=claimed>(a tag, not a ranking)</span></div>"
    )
    P.append(
        "<div class=kv><b>locality</b> "
        f"{html.escape(LOCALITY_LABEL[e['locality_class']])} "
        "<span class=claimed>(computed from the layout)</span></div>"
    )
    P.append(
        "<div class=kv><b>weight class</b> "
        f"{html.escape(WEIGHT_LABEL.get(e['weight_class'], 'weight > 8'))} "
        "<span class=claimed>(computed)</span></div>"
    )
    P.append("</section>")

    # research note: how the code was found (notes/<slug>.md, staged with the
    # submission PR — see notes/README.md for the contract)
    if e.get("note_md"):
        P.append(
            "<section class=blk><h3>How this code was found</h3>"
            '<div class="kv mut">the research note '
            "submitted with this code &middot; "
            f'<a href="{REPO}/notes/{e["slug"]}.md">raw markdown</a> '
            '&middot; <a href="../research-log.html">all notes</a></div>'
            f"<div class=notebody>{md_to_html(e['note_md'])}</div>"
            "</section>"
        )
    else:
        P.append(
            "<section class=blk><h3>How this code was found</h3>"
            '<div class="kv mut">no research note was '
            "staged with this submission &mdash; notes are requested for "
            f'new submissions (<a href="{REPO}/notes">notes/README.md</a>)'
            "</div></section>"
        )

    # parity checks: H_X / H_Z as sparse supports, or a stabilizer code's
    # generators as Pauli strings (the symplectic rows (A | B) underneath).
    # The counts and weights are written here; the rows themselves are the
    # code's JSON over again, so each block is filled from that file when a
    # reader opens it (rows_block).
    slug = e["slug"]
    if stab:
        S = doc["checks"]["S"]
        P.append("<section class=blk><h3>Stabilizer generators</h3>")
        P.append(
            f"<div class=kv><b>generators</b> {len(S)} (max weight {e['w']}; "
            f"{sum(1 for g in S if g['X'] and g['Z'])} mixed X/Z) "
            "<span class=claimed>(one binary symplectic matrix "
            "S = (A | B); generator i is X on A_i and Z on B_i, Y where "
            "both)</span></div>"
        )
        if n <= 64:
            P.append(rows_block(slug, "pauli", f"generators ({len(S)}, Pauli strings on {n} qubits)"))
        else:
            P.append(rows_block(slug, "sparse", f"generators ({len(S)}, sparse Pauli support on {n} qubits)"))
        P.append(rows_block(slug, "symplectic", f"symplectic rows (A | B) ({len(S)}, sparse supports)"))
    else:
        X, Z = doc["checks"]["X"], doc["checks"]["Z"]
        P.append("<section class=blk><h3>Parity checks</h3>")
        P.append(
            f"<div class=kv><b>X-checks</b> {len(X)} (max weight {e['w_X']}) "
            f'&middot; <b style="min-width:auto">Z-checks</b> {len(Z)} '
            f"(max weight {e['w_Z']})</div>"
        )
        for side, H in (("X", X), ("Z", Z)):
            P.append(rows_block(slug, side, f"H_{side} ({len(H)} checks, sparse supports)"))
    P.append(ROWS_NOSCRIPT)
    P.append(
        f'<div class=kv style="margin-top:10px">'
        f"<b>Code ID</b> <code>{e['slug']}</code> &middot; "
        f'<a href="{e["slug"]}.json" download{tip_attr(TIPS["json"])}>download JSON</a>'
        f' &middot; <a href="{REPO}/codes/{e["slug"]}.json">raw on GitHub</a></div>'
    )
    P.append("</section>")

    # shared by every detail page, so served once as docs/detail.js rather
    # than inlined thousands of times (the docs/ size budget)
    P.append('<script src="../detail.js"></script>')
    P.append("</main></body></html>")
    return "\n".join(P)


_GATE_LABEL = re.compile(r"^([XZ])([0-9]+)('?)$")


def gate_action_matrix(action):
    """Return (qubits, rows) for a verified logical action over GF(2).

    `qubits` lists the logical qubits as (block, index) pairs, unprimed block
    first; `rows` holds one bitmask per input generator, X0..X(m-1) then
    Z0..Z(m-1), where bit c < m is the X part of the image on qubit c and bit
    m + c its Z part. Generators the action leaves out map to themselves.
    """
    qubits = set()
    for lab, prod in action.items():
        for t in [lab, *prod]:
            m = _GATE_LABEL.match(t)
            qubits.add((1 if m.group(3) else 0, int(m.group(2))))
    qubits = sorted(qubits)
    pos = {q: i for i, q in enumerate(qubits)}
    m = len(qubits)

    def bit(label):
        g = _GATE_LABEL.match(label)
        i = pos[(1 if g.group(3) else 0, int(g.group(2)))]
        return i if g.group(1) == "X" else m + i

    rows = [1 << r for r in range(2 * m)]
    for lab, prod in action.items():
        r = 0
        for t in prod:
            r ^= 1 << bit(t)
        rows[bit(lab)] = r
    return qubits, rows


def _block(rows, m, r0, c0):
    """Return the m x m block of `rows` at row offset r0 and column offset c0, as bitmasks."""
    mask = (1 << m) - 1
    return [(rows[r0 + i] >> c0) & mask for i in range(m)]


def _is_identity(b):
    return all(r == 1 << i for i, r in enumerate(b))


def _is_permutation(b):
    return all(r and r & (r - 1) == 0 for r in b) and len(set(b)) == len(b)


def _symmetric_pairs(b, m):
    """For a symmetric block return (diagonal ones, off-diagonal pairs i < j); None otherwise."""
    diag, pairs = [], []
    for i in range(m):
        for j in range(m):
            if (b[i] >> j & 1) != (b[j] >> i & 1):
                return None
        if b[i] >> i & 1:
            diag.append(i)
        pairs += [(i, j) for j in range(i + 1, m) if b[i] >> j & 1]
    return diag, pairs


def _count(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def gate_action_summary(qubits, rows):
    """Describe a logical Clifford action (gate_action_matrix) in words.

    Recognizes a logical permutation, a layer of disjoint logical CNOTs, a
    general logical CNOT circuit, a diagonal phase layer (S on some logical
    qubits and CZ on some pairs) and its Hadamard conjugate, and the X/Z
    exchange (logical H on every logical qubit, possibly composed with a
    permutation or a CNOT circuit). Anything else is a general logical
    Clifford.
    """
    m = len(qubits)
    A, B = _block(rows, m, 0, 0), _block(rows, m, 0, m)
    C, D = _block(rows, m, m, 0), _block(rows, m, m, m)
    zero = [0] * m
    every = "every logical qubit"
    if B == zero and C == zero:
        if _is_permutation(A):
            moved = sum(1 for i, r in enumerate(A) if r != 1 << i)
            return f"permutes the logical qubits ({_count(moved, 'qubit')} moved)"
        off = [(i, j) for i, r in enumerate(A) for j in range(m) if j != i and r >> j & 1]
        controls, targets = [i for i, _ in off], [j for _, j in off]
        if all(A[i] >> i & 1 for i in range(m)) and len(set(controls)) == len(off) == len(set(targets)):
            if not set(controls) & set(targets):
                partners = all(qubits[i][1] == qubits[j][1] and qubits[i][0] != qubits[j][0] for i, j in off)
                if partners and len(off) * 2 == m:
                    return "logical CNOT from each logical qubit of one block to its partner in the other"
                return f"logical CNOT on {_count(len(off), 'disjoint pair')}"
        return f"a logical CNOT circuit ({_count(len(off), 'off-diagonal one')} in the X block)"
    if _is_identity(A) and _is_identity(D) and zero in (C, B):
        sym = _symmetric_pairs(B if C == zero else C, m)
        if sym is not None:
            diag, pairs = sym
            one, two = ("S", "CZ") if C == zero else ("HSH", "CZ conjugated by H on both qubits")
            parts = []
            if diag:
                parts.append(f"{one} on " + (every if len(diag) == m else _count(len(diag), "logical qubit")))
            if pairs:
                parts.append(f"{two} on {_count(len(pairs), 'pair')}")
            return "logical " + " and ".join(parts)
    if A == zero and D == zero:
        if _is_identity(B) and _is_identity(C):
            return f"logical H on {every}"
        if _is_permutation(B):
            return f"logical H on {every} composed with a permutation of the logical qubits"
        return f"logical H on {every} composed with a logical CNOT circuit"
    return "a general logical Clifford"


def gate_action_svg(qubits, rows):
    """Draw the 2m x 2m action matrix as an inline SVG.

    Row r is the image of input generator r (X block above Z block), the
    columns are its X part then its Z part, and a filled cell is a 1.
    """
    m = len(qubits)
    n = 2 * m
    s = max(1, min(8, 300 // n))
    side, pad = n * s, 16
    runs = []
    for r, bits in enumerate(rows):
        c = 0
        while c < n:
            if bits >> c & 1:
                c0 = c
                while c < n and bits >> c & 1:
                    c += 1
                runs.append(f"M{pad + c0 * s} {pad + r * s}h{(c - c0) * s}v{s}h-{(c - c0) * s}z")
            else:
                c += 1
    mid = pad + m * s
    return (
        f'<svg class=gatemat width="{side + pad + 2}" height="{side + pad + 2}" '
        f'viewBox="0 0 {side + pad + 2} {side + pad + 2}" role="img" '
        f'aria-label="logical action matrix, {n} by {n}">'
        f'<rect x="{pad}" y="{pad}" width="{side}" height="{side}" fill="var(--soft)" stroke="var(--ln)"/>'
        f'<path d="{"".join(runs)}" fill="var(--ink)"/>'
        f'<path d="M{mid} {pad}v{side}M{pad} {mid}h{side}" stroke="var(--ac)" stroke-width="1"/>'
        f'<text x="{pad + side / 4}" y="11" text-anchor="middle">X part</text>'
        f'<text x="{pad + 3 * side / 4}" y="11" text-anchor="middle">Z part</text>'
        f'<text x="11" y="{pad + side / 4}" text-anchor="middle" '
        f'transform="rotate(-90 11 {pad + side / 4})">X rows</text>'
        f'<text x="11" y="{pad + 3 * side / 4}" text-anchor="middle" '
        f'transform="rotate(-90 11 {pad + 3 * side / 4})">Z rows</text>'
        "</svg>"
    )
