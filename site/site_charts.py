"""The index's charts and headline panels: frontier map, record chart, LER frontier, progress cards."""

import html

import ler_tools as lt
from site_assets import _RC_JS, LER_PHONE_ROWS
from site_render import authors_compact, json_data_script, page_data_script
from site_rules import (
    FAMILY_CAVEAT,
    LOCALITY_LABEL,
    LOCALITY_ORDER,
    WEIGHT_LABEL,
    WEIGHT_ORDER,
    cell_frontiers,
    family_concentration,
    geo_reference,
    ler_frontiers,
)

# Check-weight caps of the headline kd^2/n cards. kd^2/n climbs
# with check weight, so an uncapped "best on the board" card rewards whoever
# mined the highest-weight region and invites bloating the board with heavy
# codes; each card is the best within a cap instead, the caps that matter for
# early fault tolerance.
HERO_CAPS = (6, 8, 12)


def best_eff_at(entries, cap=None):
    """Return the entry with the best kd^2/n among codes of check weight <= cap.

    The entry with the best kd^2/n among codes of check weight <= cap; ties
    go to the smallest n, then the smallest k. cap None reads the whole
    board. None when the cap holds no code.
    """
    pool = [e for e in entries if e["w"] is not None and (cap is None or e["w"] <= cap)]
    return max(pool, key=lambda e: (e["eff"], -e["n"], -e["k"]), default=None)


def progress_panel(entries, best_geo_e):
    """Return the prominent stats bar at the top of the board: the headline numbers as big cards.

    This is the single home for the board's numbers (the hero carries none).
    Four cards: the best kd^2/n within each HERO_CAPS check-weight cap, and the
    best geometric efficiency g (among eligible codes -- verified layout, d >=
    GEO_MIN_D). Each card names the code achieving its number so the parameters
    behind it are visible.

    A second tier beneath carries the uncapped kd^2/n and the board census.
    Both belong on the page, and neither belongs in the row above: kd^2/n
    climbs with check weight, so the uncapped best is a ceiling set by whoever
    worked the heaviest region rather than a target, and a headcount is not a
    record. They are outlined instead of filled so the top row stays the one
    comparable series. The census splits submitted from baseline because the
    total alone invites reading every entry as a new result.

    """

    def by_line(e, geo=False):
        """Return the achieving code, linked: [[n,k,d]] plus the layout facts that enter the score."""
        if e is None:
            return ""
        extra = f" &middot; r={e['geo_r']:g} &middot; &rho;={e['geo_rho']}" if geo else f" &middot; w={e['w']}"
        return f'<div class=sub><a href="codes/{e["slug"]}.html">[[{e["n"]},{e["k"]},{e["d"]}]]</a>{extra}</div>'

    # g and kd^2/n are both monotone in d, so an upper-bound distance makes both
    # of them upper bounds. Marking only g implied the other was firmer than it
    # is; the distance column already carries the one d <= that governs both.
    geo_v = "&middot;" if best_geo_e is None else f"{best_geo_e['geo']:.3g}"
    metrics = []
    for cap in HERO_CAPS:
        be = best_eff_at(entries, cap)
        eff_v = "&middot;" if be is None else f"{be['eff']:g}"
        metrics.append(
            (
                eff_v + by_line(be),
                f"best kd&sup2;/n at w &le; {cap}",
                f"Best operational efficiency kd^2/n among codes of check "
                f"weight at most {cap} (surface code = 1). Full definition "
                "below.",
            )
        )
    metrics.append(
        (
            geo_v + by_line(best_geo_e, geo=True),
            "best geometric efficiency",
            "Best geometric efficiency g among codes with a verified layout (surface code = 1). Full definition below.",
        )
    )
    cards = "".join(
        f'<div class="stat-card"{f' title="{t}"' if t else ""}><div class=v>{v}</div><div class=l>{lab}</div></div>'
        for i, (v, lab, t) in enumerate(metrics)
    )

    top = best_eff_at(entries)
    top_v = "&middot;" if top is None else f"{top['eff']:g}"
    n_base = sum(1 for e in entries if e["origin"] == "baseline")
    # The two evidence counts the board can state about itself (issue #4024):
    # distances with a certificate, and entries whose novelty anyone has
    # looked at. provenance.novelty is the only field that says whether a
    # code is new, and a metric that is never counted is never closed.
    n_exact = sum(1 for e in entries if e["tier"] == "exact")
    n_audited = sum(1 for e in entries if (e.get("novelty") or "unknown") != "unknown")
    counts = (
        ("{:,}".format(len(entries)), "codes on the board"),
        ("{:,}".format(len(entries) - n_base), "submitted"),
        ("{:,}".format(n_base), "literature baselines"),
        ("{:,}".format(n_exact), "certified exact"),
        ("{:,}".format(n_audited), "novelty audited"),
    )
    census = "".join(f"<div><b>{v}</b><span>{lab}</span></div>" for v, lab in counts)
    tier = (
        f'<div class=stat-ghost title="Best operational efficiency kd^2/n '
        f"anywhere on the board, at any check weight. Full definition "
        f'below.">'
        f"<div class=v>{top_v}</div>{by_line(top)}"
        f"<div class=l>best kd&sup2;/n at any weight</div></div>"
        f'<div class=census title="Codes with a verified distance witness; '
        f"submitted codes came through the challenge and are not "
        f"necessarily novel parameter sets. Certified exact: entries whose "
        f"distance carries a certificate. Novelty audited: entries whose "
        f"provenance.novelty is known_parameters or new_parameters rather "
        f"than unaudited; new_parameters is a submitter or reviewer claim, "
        f'not a verifier-proved fact.">{census}</div>'
    )
    return f"<section class=statsbar>{cards}</section><section class=herosub>{tier}</section>"


RC_SERIES = [  # label, weight cap, series color
    ("w ≤ 6", 6, "#b45309"),  # validated categorical trio (amber /
    ("w ≤ 8", 8, "#0369a1"),  # blue / violet): lightness band, chroma,
    ("any w", 10**9, "#6d28d9"),  # CVD separation and contrast all pass
]

# Frontier map (issue #3346): the records of one primary-track cell drawn at
# (n, k), coloured by distance band. Colour is ONE hue stepped by lightness
# (OKLCH hue 258, chroma 0.12, L 0.74 -> 0.29 in steps of 0.075), validated
# as an ordinal ramp on the light surface: lightness monotone, every adjacent
# step dL >= 0.06, light end 2.26:1 against the surface, hue spread 2 deg.
# Ordering by lightness alone is what keeps the ramp readable under every
# colour-vision deficiency -- a hue-cycled ramp would not be.
D_BANDS = [(3, "d ≤ 3"), (5, "4–5"), (8, "6–8"), (12, "9–12"), (20, "13–20"), (40, "21–40"), (10**9, "41+")]
FR_RAMP = ["#7aacf6", "#6495dd", "#4e7ec4", "#3967ab", "#235193", "#0d3c7c", "#002665"]
# Marker radius by check weight: the cheap check is the prize, so it draws
# the biggest dot. Weight is the cell filter and the size, never the colour
# (cells nest, so one code sits in several weight boards at once).
FR_RADIUS = [(4, 6.0), (6, 5.0), (8, 4.0), (10**9, 3.2)]
FR_DEFAULT_CELL = ("unrestricted", "weight-any", "CSS")
# Points of the map written into the page. With JavaScript the map is drawn
# from the chart data and holds every record; the page's own copy is what a
# reader without it sees, and it must not grow with the board (issue #9070).
FR_STATIC_POINTS = 150


def d_band(d):
    """Index of the D_BANDS band holding distance d."""
    return next(i for i, (hi, _) in enumerate(D_BANDS) if d <= hi)


def fr_radius(w):
    return next(r for cap, r in FR_RADIUS if w <= cap)


def frontier_cells(entries):
    """Return the frontier map's cells, its default cell, and each entry's frontier cells.

    The frontier map's cell list, in grid order: [(locality, weight class,
    code type, label)] for every populated cell key, plus the index of the
    default cell (the CSS global frontier, or the first cell when there is no
    CSS board) and the per-entry list of cell indices on whose frontier the
    entry sits. Membership comes from cell_frontiers(), never recomputed.
    """
    fronts = cell_frontiers(entries)

    def norm(key):
        return (key[0], key[1], key[2] if len(key) == 3 else "CSS")

    def order(key):
        L, W, T = norm(key)
        return (T != "CSS", T, LOCALITY_ORDER.index(L), WEIGHT_ORDER.index(W))

    keys = sorted(fronts, key=order)
    cells_out = []
    for key in keys:
        L, W, T = norm(key)
        lab = f"{LOCALITY_LABEL[L]} · {WEIGHT_LABEL[W]}"
        if T != "CSS":
            lab += f" · {T}"
        cells_out.append((L, W, T, lab))
    # the board's global frontier: the CSS one on the main page, the one of
    # whatever board was passed otherwise (each page charts one board)
    default = next((i for i, c in enumerate(cells_out) if c[:3] == FR_DEFAULT_CELL), None)
    if default is None:
        default = next((i for i, c in enumerate(cells_out) if c[:2] == FR_DEFAULT_CELL[:2]), 0)
    member = [[] for _ in entries]
    for ci, key in enumerate(keys):
        for i in fronts[key]:
            member[i].append(ci)
    return cells_out, default, member


def _fr_ticks(log, lo, hi, maxv):
    """Return the tick values for one frontier-map axis.

    Tick values for one frontier-map axis: 1-2-5 per decade inside the
    log range, or a nice linear step giving at most 8 ticks.
    """
    import math

    if log:
        return [
            m * 10**e
            for e in range(0, int(math.ceil(math.log10(max(maxv, 1)))) + 1)
            for m in (1, 2, 5)
            if lo <= math.log10(m * 10**e) <= hi
        ]
    step = 10 ** math.floor(math.log10(max(maxv, 1) / 4))
    for m in (1, 2, 5, 10):
        if maxv / (step * m) <= 8:
            step *= m
            break
    return list(range(0, int(maxv) + 1, int(step)))


def frontier_map(rows, W=1040, H=400):
    """Render the frontier map's no-JS view of the default cell.

    Server render of the frontier map: the no-JS view of the default cell
    (log-log axes, no time window). rows are the chart's per-entry data
    dicts restricted to the cell's frontier; every point is an SVG <a> to
    its code page, so the links work without JavaScript. The client renderer
    (_RC_JS drawFrontier) draws every other state from the same rows.
    """
    import math

    pad_l, pad_r, pad_b, pad_t = 64, 24, 34, 14
    nmin, nmax = min(r["n"] for r in rows), max(r["n"] for r in rows)
    kmax = max(r["k"] for r in rows)
    x0, x1 = math.log10(max(1, nmin)) - 0.05, math.log10(nmax) + 0.05
    y0, y1 = -0.06, math.log10(max(2, kmax)) + 0.06
    if x1 - x0 < 1e-9:
        x1 = x0 + 1

    def sx(n):
        return pad_l + (math.log10(n) - x0) / (x1 - x0) * (W - pad_l - pad_r)

    def sy(k):
        return H - pad_b - (math.log10(k) - y0) / (y1 - y0) * (H - pad_t - pad_b)

    grid = []
    for t in _fr_ticks(True, x0, x1, nmax):
        x = sx(t)
        grid.append(
            f'<line x1="{x:.1f}" y1="{pad_t}" x2="{x:.1f}" y2="{H - pad_b}" '
            f'stroke="#eef2f7"/><text x="{x:.1f}" y="{H - pad_b + 18}" '
            f'font-size="12" fill="#475569" text-anchor="middle">{t}</text>'
        )
    for t in _fr_ticks(True, y0, y1, kmax):
        y = sy(t)
        grid.append(
            f'<line x1="{pad_l}" y1="{y:.1f}" x2="{W - pad_r}" y2="{y:.1f}" '
            f'stroke="#eef2f7"/><text x="{pad_l - 7}" y="{y:.1f}" dy="4" '
            f'font-size="12" fill="#475569" text-anchor="end">{t}</text>'
        )
    grid.append(
        f'<text transform="translate(14 {(pad_t + H - pad_b) / 2:.0f}) rotate(-90)" '
        'font-size="12.5" fill="#475569" text-anchor="middle">'
        "Logical qubits (k)</text>"
    )
    grid.append(
        f'<text x="{(pad_l + W - pad_r) / 2:.0f}" y="{H - 2}" font-size="12.5" '
        'fill="#475569" text-anchor="middle">Physical qubits (n)</text>'
    )
    pts = []
    # big (cheap-check) dots first so the small ones stay on top
    for r in sorted(rows, key=lambda r: (-fr_radius(r["w"]), r["d"])):
        x, y, rad = sx(r["n"]), sy(r["k"]), fr_radius(r["w"])
        col = FR_RAMP[d_band(r["d"])]
        tip = (
            f"[[{r['n']},{r['k']},{r['d']}]] · w={r['w']} · kd²/n={r['eff']} · "
            f"{r['t'] or 'undated'} · {'exact' if r['x'] else 'upper bound'}"
        )
        slug = html.escape(r["slug"])
        pts.append(
            f'<a href="codes/{slug}.html"><circle class=pt data-code="{slug}" '
            f'cx="{x:.1f}" cy="{y:.1f}" r="{rad}" fill="{col}" '
            'fill-opacity="0.92" stroke="#fff" stroke-width="1" '
            'pointer-events="none"/>'
            f'<circle class=hit data-code="{slug}" data-tip="{html.escape(tip)}" '
            f'cx="{x:.1f}" cy="{y:.1f}" r="9" fill="transparent"/></a>'
        )
    return (
        f'<svg viewBox="0 0 {W} {H}" role="img" style="width:100%;height:auto" '
        'aria-label="Pareto-frontier records of the selected cell at (n, k), '
        f'coloured by distance band">{"".join(grid)}{"".join(pts)}</svg>'
    )


def family_legend_item(conc):
    """Render a frontier's declared-family concentration as one legend item.

    The declared-versus-computed caveat is its title (issue #4025).
    """
    if not conc or not conc.get("top"):
        return ""
    top = conc["top"][0]
    return (
        f'<span class=ci title="{html.escape(FAMILY_CAVEAT)}">declared family: '
        f"{html.escape(top['family'])} {round(100 * conc['top1_share'])}% of records, "
        f"top two {round(100 * conc['top2_share'])}%, HHI {conc['hhi']:.2f}</span>"
    )


def frontier_legend(count, conc=None):
    """Render the map's legend.

    The seven distance bands, the size key, the count, and the cell's
    declared-family concentration when known.
    """
    return (
        "".join(
            f'<span class=ci data-band="{i}"><span class=cdot '
            f'style="background:{FR_RAMP[i]}"></span>{html.escape(lab)}</span>'
            for i, (_, lab) in enumerate(D_BANDS)
        )
        + '<span class=ci title="marker size: the cheaper the check, the bigger '
        'the dot">&#9679; size = check weight (w &le; 4 largest)</span>'
        + f"<span class=ci>{count} records</span>"
        + family_legend_item(conc)
    )


def record_chart(entries):
    """Render record progress: the running best kd^2/n per check-weight class.

    Record progress, ecdsa.fail-style: the running best kd^2/n per
    check-weight class (classes nest, so a light-check record competes
    upward). The x axis is record EVENTS in date order, not elapsed time:
    literature seeds span decades while challenge entries land weekly, so a
    linear time axis would crush the interesting part into a sliver. y is
    log-scale (the running best spans two orders of magnitude).
    """
    import math

    def running_best(cap):
        evs = sorted(
            ((e["date"], e["eff"], e) for e in entries if e["date"] and e["w"] <= cap), key=lambda t: (t[0], t[1])
        )
        best, out = 0.0, []
        for date, eff, e in evs:
            if eff > best:
                best = eff
                out.append((date, eff, e))
        return out

    series = [(lab, col, running_best(cap)) for lab, cap, col in RC_SERIES]
    if not any(evs for _, _, evs in series):
        return ""
    # Union of record events (deduped by slug) in date order = the x axis.
    seen, union = set(), []
    for _, _, evs in series:
        for date, eff, e in evs:
            if e["slug"] not in seen:
                seen.add(e["slug"])
                union.append((date, eff, e["slug"]))
    union.sort()
    xof = {slug: i for i, (_, _, slug) in enumerate(union)}
    W, H = 1040, 300
    pad_l, pad_r, pad_b, pad_t = 64, 118, 30, 14
    ymax = max(eff for _, _, evs in series for _, eff, _ in evs)
    ylo, yhi = 0.0, math.log10(ymax) * 1.06

    def sx(i):
        return pad_l + (i / max(1, len(union) - 1)) * (W - pad_l - pad_r)

    def sy(v):
        f = (math.log10(max(v, 1.0)) - ylo) / (yhi - ylo)
        return H - pad_b - f * (H - pad_t - pad_b)

    grid = []
    ymid = (pad_t + H - pad_b) / 2
    grid.append(
        f'<text transform="translate(14 {ymid:.0f}) rotate(-90)" '
        'font-size="12.5" fill="#475569" text-anchor="middle">'
        "Code Efficiency (kd&#178;/n)</text>"
    )
    # 1-2-5 ticks per decade up to the data: a fixed list stopped at 100 and
    # left the upper half of the axis unlabelled once records passed 1000.
    top_decade = int(math.ceil(math.log10(max(ymax, 1.0))))
    for tick in [m * 10**e for e in range(0, top_decade + 1) for m in (1, 2, 5)]:
        if tick > ymax * 1.15:
            break
        y = sy(tick)
        grid.append(
            f'<line x1="{pad_l}" y1="{y:.0f}" x2="{W - pad_r}" '
            f'y2="{y:.0f}" stroke="#eef2f7"/>'
            f'<text x="{pad_l - 7}" y="{y:.0f}" font-size="12" '
            f'fill="#475569" text-anchor="end" dy="4">{tick}</text>'
        )
    # Year labels sit at the first record EVENT of each year, and the x axis is
    # indexed by event rather than by time. Early years contribute one or two
    # events each, so their labels land a few pixels apart and overprint each
    # other ("1996 1997 2019 2022 2023" ran together). Emit a label only when it
    # clears the previous one, and drop the tick with it so a suppressed year
    # leaves no orphan mark. The most recent year is forced: it is the one a
    # reader looks for, and it is the likeliest to be crowded out by the year
    # before it once entries start landing weekly.
    YEAR_GAP = 34  # ~4 digits at 12px plus breathing room
    year_first = {}
    for i, (date, _, _) in enumerate(union):
        year_first.setdefault(date[:4], i)
    picks, last_x = [], -1e9
    for yr, i in sorted(year_first.items()):
        if sx(i) - last_x >= YEAR_GAP:
            picks.append((yr, i))
            last_x = sx(i)
    if year_first:
        newest = max(year_first)
        if newest not in dict(picks):
            picks = [p for p in picks if sx(p[1]) < sx(year_first[newest]) - YEAR_GAP]
            picks.append((newest, year_first[newest]))
    for yr, i in picks:
        grid.append(
            f'<text x="{sx(i):.0f}" y="{H - pad_b + 19}" '
            f'font-size="12" fill="#475569" '
            f'text-anchor="middle">{yr}</text>'
            f'<line x1="{sx(i):.0f}" y1="{H - pad_b}" '
            f'x2="{sx(i):.0f}" y2="{H - pad_b + 5}" stroke="#cbd5e1"/>'
        )
    paths, dots, ends = [], [], []
    for lab, col, evs in series:
        if not evs:
            continue
        pts = [(sx(xof[e["slug"]]), sy(eff)) for _, eff, e in evs]
        d = f"M{pts[0][0]:.1f} {pts[0][1]:.1f}"
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            d += f" H{x1:.1f} V{y1:.1f}"
        d += f" H{W - pad_r}"
        paths.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2" stroke-linejoin="round"/>')
        for (date, eff, e), (x, y) in zip(evs, pts):
            tip = f"[[{e['n']},{e['k']},{e['d']}]] · w={e['w']} · kd²/n = {e['eff']} · {date} · {lab} record"
            dots.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" '
                f'fill="#fff" stroke="{col}" stroke-width="2" '
                'pointer-events="none"/>'
            )
            dots.append(
                f'<circle class=hit data-code="{e["slug"]}" '
                f'cx="{x:.1f}" cy="{y:.1f}" r="11" fill="transparent" '
                f'data-tip="{html.escape(tip)}"/>'
            )
        _, last_eff, last_e = evs[-1]
        ends.append(
            f'<text x="{W - pad_r + 8}" y="{sy(last_eff):.0f}" dy="4" '
            f'font-size="12.5" fill="#334155">{lab} · '
            f'<tspan font-weight="700">{last_eff:g}</tspan></text>'
        )
    legend = "".join(
        f'<span class=ci><span class=cdot style="background:{col}"></span>{html.escape(lab)}</span>'
        for lab, col, evs in series
        if evs
    )
    # Data + client-side renderer for the alternate views (all submissions,
    # per-model) and the scale/window controls; the server-rendered SVG above
    # stays as the no-JS fallback and the initial view.
    # Every entry rides along (undated ones too: the race skips them, the
    # frontier map draws them). fr = the cells on whose frontier the entry
    # sits, by index into rccells -- the star's own per-cell computation, so
    # the client never re-derives a frontier.
    fr_cells, fr_default, fr_member = frontier_cells(entries)
    data = [
        {
            "t": e["date"],
            "eff": e["eff"],
            "geo": e["geo"],
            "n": e["n"],
            "k": e["k"],
            "d": e["d"],
            "w": e["w"],
            "slug": e["slug"],
            "model": (e["model"] or "human"),
            "ref": geo_reference(e),
            "sub": e["origin"] != "baseline",
            "x": e["tier"] == "exact",
            "fr": fr_member[i],
        }
        for i, e in enumerate(entries)
    ]
    rcseries = [[lab, cap, col] for lab, cap, col in RC_SERIES]
    # Declared-family concentration per cell (issue #4025): the script appends
    # it to the legend when the cell changes, so it is computed once here, by
    # the same per-cell frontier, and never re-derived client-side.
    fc = family_concentration(entries)
    conc = [
        (
            {"top": c["top"][0]["family"], "top1": c["top1_share"], "top2": c["top2_share"], "hhi": c["hhi"]}
            if c and c.get("top")
            else None
        )
        for c in (fc["cells"].get(f"{cell[0]}~{cell[1]}") if cell[2] == "CSS" else None for cell in fr_cells)
    ]
    rccells = {
        "cells": [list(c) for c in fr_cells],
        "def": list(fr_cells[fr_default][:3]) if fr_cells else list(FR_DEFAULT_CELL),
        "ramp": FR_RAMP,
        "bands": [list(b) for b in D_BANDS],
        "radius": [list(r) for r in FR_RADIUS],
        "conc": conc,
        "caveat": FAMILY_CAVEAT,
    }
    fr_rows = [r for r in data if fr_default in r["fr"]] if fr_cells else []
    fr_static = sorted(fr_rows, key=lambda r: (-r["eff"], r["n"], r["k"]))[:FR_STATIC_POINTS]
    fr_plot = (
        frontier_map(fr_static) if fr_static else '<div style="padding:40px;color:#64748b">no codes in this cell</div>'
    )
    fr_note = (
        f"<noscript><p class=rcsub>Without JavaScript the map shows the {len(fr_static)} records with the "
        f"highest kd&sup2;/n, of {len(fr_rows)}.</p></noscript>"
        if len(fr_static) < len(fr_rows)
        else ""
    )
    dL, dW, dT = rccells["def"]
    fr_legend = frontier_legend(len(fr_rows), fc["cells"].get(f"{dL}~{dW}") if dT == "CSS" else None)
    g = fc["global"]
    fr_shape = (
        f" Across the whole CSS frontier ({g['records']:,} records) the top declared "
        f"family, {html.escape(g['top'][0]['family'])}, holds {round(100 * g['top1_share'])}% "
        f"and the top two {round(100 * g['top2_share'])}% (HHI {g['hhi']:.2f}); the search "
        f"has moved {fc['cells_moved']} of {fc['cells_total']} cells to a family other than "
        f"the family of the best literature baseline there. family is the one self-declared label on an "
        f"entry, so these read the declared tag, not anything recovered from H."
        if g.get("top")
        else ""
    )
    types = sorted({c[2] for c in fr_cells})

    def cell_btns(attr, opts, label_of, cur):
        return "".join(
            f'<button class="rcbtn{" active" if o == cur else ""}" {attr}={o}>{html.escape(label_of(o))}</button>'
            for o in opts
        )

    cell_controls = (
        '<span class="rcgroup rcfr" style="display:none" title="locality cell">'
        + cell_btns("data-l", LOCALITY_ORDER, lambda o: LOCALITY_LABEL[o], dL)
        + '</span><span class="rcgroup rcfr" style="display:none" title="check-weight cell">'
        + cell_btns("data-c", WEIGHT_ORDER, lambda o: WEIGHT_LABEL[o], dW)
        + "</span>"
        + (
            '<span class="rcgroup rcfr" style="display:none" title="board">'
            + cell_btns("data-t", types, lambda o: o, dT)
            + "</span>"
            if len(types) > 1
            else ""
        )
    )
    controls = (
        "<div class=rcbar>"
        "<span class=rcgroup>"
        '<button class="rcbtn active" data-m=record>Record</button>'
        "<button class=rcbtn data-m=all>All submissions</button>"
        "<button class=rcbtn data-m=model>By model</button>"
        '<button class=rcbtn data-m=frontier title="every record of one '
        'primary-track cell at (n, k), coloured by distance">Frontier</button></span>'
        "<span class=rcgroup>"
        '<button class="rcbtn active" data-s=log>Log</button>'
        "<button class=rcbtn data-s=lin>Lin</button></span>"
        "<span class=rcgroup>"
        '<button class="rcbtn active" data-w=all>All</button>'
        "<button class=rcbtn data-w=90>90D</button>"
        "<button class=rcbtn data-w=30>30D</button></span>" + cell_controls +
        # metric toggle (issue #276), pinned to the right end of the bar: f is
        # defined only for codes that ship a verified layout, so that view
        # restricts to them.
        '<span class=rcgroup id=rcygroup style="margin-left:auto">'
        '<button class="rcbtn active" data-y=eff '
        'title="operational efficiency kd&sup2;/n">kd&sup2;/n</button>'
        '<button class=rcbtn data-y=geo title="geometric efficiency '
        "g = 4kd&sup2;/(n&rho;&sup2;r&#8308;) (2&radic;2kd/(n&rho;r&sup3;) for "
        'a 3D layout); only codes with a verified layout">g</button></span>'
        "</div>"
    )
    return (
        "<section class=rcwrap id=progress>"
        "<h2 class=track>Record progress</h2>"
        + controls
        + f'<div class=plot id=rcplot><svg viewBox="0 0 {W} {H}" role="img" '
        'style="width:100%;height:auto" '
        'aria-label="Running best kd^2/n per weight class over record '
        f'events">{"".join(grid)}{"".join(paths)}{"".join(dots)}'
        f"{''.join(ends)}</svg></div>"
        f"<div class=chartlegend id=rclegend>{legend}"
        '<span class=ci title="board-relative: among the seeded literature '
        'baselines and challenge entries listed here">&#9675; new record'
        "</span></div>"
        # Frontier map (issue #3346). Rendered for the default cell so it
        # shows, below the race, without JavaScript; the script hides it
        # behind the Frontier mode button and redraws it per cell.
        f'<div class="plot frplot" id=frplot>{fr_plot}</div>'
        f"<div class=chartlegend id=frlegend>{fr_legend}</div>"
        "<p class=rcsub id=frsub>Frontier: every record of the selected "
        "primary-track cell at (n, k) &mdash; the same per-cell Pareto "
        "frontier over (n, k, d, w) that awards the star, not a second "
        "computation. Colour is the distance band and size the check "
        "weight (cheaper checks draw bigger); the time windows dim older "
        "entries. Switch cells to see what a locality or weight class "
        f"reaches.{fr_shape}</p>"
        + fr_note
        + page_data_script("rcdata", data, "index")
        + json_data_script("rcseries", rcseries)
        + json_data_script("rccells", rccells)
        + _RC_JS
        + "</section>"
    )


def ler_frontier_panel(entries, lrec):
    """Return the (n, k, LER) frontier as a list, lowest measured rate first.

    Separate from the primary tracks: those rank by kd^2/n over the (n, k,
    d, w) frontier, this one ignores d and w and ranks by what a
    device-like simulation measured. On a phone the list shows its first
    LER_PHONE_ROWS rows behind a Show-all button (issue #3931); the CSS
    does the capping, the button only opens the section. On wider screens
    each list is a box of LER_BOX_HEIGHT that scrolls, also in the CSS, so
    every row is in the markup either way.
    """
    if not lrec:
        return ""
    measured = [e for e in entries if e["ler"] is not None]
    settings = sorted({(p, e["ler_key"][1]) for e in measured for p in (e.get("ler_by_p") or {})}, reverse=True)
    rows = []
    for e in sorted((entries[i] for i in lrec), key=lambda e: (e["ler"], e["n"], -e["k"])):
        gp = e["ler_key"][0] if e["ler_key"] else None
        sides = " &middot; ".join(
            f"{s} {rows_[0]['ler_per_round']:.3g}" for s, rows_ in e["ler_points"].items() if rows_
        )
        sides += f" at p={gp:g}" if gp is not None else ""
        if len(e.get("ler_by_p") or {}) > 1:
            sides += f" &middot; {len(e['ler_by_p'])} rates verified"
        circ = f" &middot; d_circ &le; {e['d_circ']}" if e["d_circ"] is not None else ""
        rows.append(
            f'<li><a class="mono lnkd" href="codes/{e["slug"]}.html">'
            f"[[{e['n']},{e['k']},{e['d']}]]</a>"
            f'<span class=lerv title="worse of the two per-round rates at the '
            f'highest measured p">'
            f"{e['ler']:.3g}</span>"
            f"<span class=lfam>{sides}{circ} &middot; w={e['w']}</span>"
            f"<span class=lwho>{authors_compact(e['authors_list'])}</span></li>"
        )
    where = "; ".join(f"p = {p:g}" for p, _ in settings)
    where += f" with the reference decoder {html.escape(lt.DECODER_ID)}"
    # curves under the other registry decoders: their own frontiers, labeled,
    # never merged with the reference decoder's (issue #5804)
    others = []
    fronts = ler_frontiers(entries)
    for dec in [d for d in lt.DECODERS if d != lt.DECODER_ID]:
        idxs = fronts.get(dec)
        if not idxs:
            continue
        items = []
        for e in sorted((entries[i] for i in idxs), key=lambda e: (min(e["ler_by_pd"][dec].values()), e["n"], -e["k"])):
            curve = e["ler_by_pd"][dec]
            top = max(curve)
            items.append(
                f'<li><a class="mono lnkd" href="codes/{e["slug"]}.html">'
                f"[[{e['n']},{e['k']},{e['d']}]]</a>"
                f'<span class=lerv title="worse of the two per-round rates at the highest '
                f'p verified under {html.escape(dec)}">{curve[top]:.3g}</span>'
                f"<span class=lfam>at p={top:g}"
                + (f" &middot; {len(curve)} rates verified" if len(curve) > 1 else "")
                + f" &middot; w={e['w']}</span>"
                f"<span class=lwho>{authors_compact(e['authors_list'])}</span></li>"
            )
        spec = lt.DECODERS[dec]
        others.append(
            f"<h3 class=lerdec>decoder {html.escape(dec)} <span class=tcount>&middot; "
            f"{len(items)} on this frontier</span></h3>"
            f"<p class=ptsub>{html.escape(spec['implementation'])}: {html.escape(spec['parameters'])}. "
            f"Compared only among entries measured with this decoder at the same p; "
            f"not comparable with the list above.</p>"
            f"<ul class=latestlist>{''.join(items)}</ul>"
        )
    more = ""
    if len(rows) > LER_PHONE_ROWS:
        more = (
            '<button type=button class="showall lershow">'
            f"Show all {len(rows)} codes</button>"
            '<script>(function(){var s=document.getElementById("lerfront"),'
            'b=s&&s.querySelector(".lershow");if(b)b.addEventListener('
            '"click",function(){s.classList.add("open");});})();</script>'
        )
    return (
        '<section class="latest lerfront" id=lerfront>'
        "<h2 class=track>Logical error rate frontier "
        f"<span class=tcount>&middot; {len(rows)} of {len(measured)} "
        "codes with a measured rate</span></h2>"
        "<p class=ptsub>Pareto frontier over (n, k, LER): no other "
        "measured code has at most the qubits, at least the logical "
        "qubits, and at most the per-round logical error rate, with one "
        "strict, compared only among entries verified at the same p. "
        "LER is the worse of the X and Z rates, measured on the "
        f"committed memory circuits at {where} and re-measured by CI: "
        "the highest-rate point at PR time, the rest weekly after merge "
        "(each point on an entry page shows which). The number shown is "
        "the rate at the highest p the entry was measured at. "
        "Distance and check weight do not enter: this frontier is "
        "independent of the (n, k, d, w) frontier that awards the "
        "record star, and the rows below carry the <span class=lerchip>"
        "LER record</span> chip in the table.</p>"
        f"<ol class=latestlist>{''.join(rows)}</ol>{more}"
        f"{''.join(others)}</section>"
    )
