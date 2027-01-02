"""The board pages: track tables with their controls and legend, contributors, the stabilizer page."""

import hashlib
import html
import json
import os
import re

from site_assets import CLAUDE_MARK_USE, HEX_MARK_USE, HUMAN_MARK_USE, JS
from site_charts import progress_panel
from site_detail import ERASURE_TIP, GIRTH_TIP, GIRTH_TIP_STAB, LDIAM_TIP, girth_cell_title, ldiam_cell_title
from site_render import (
    INDEX_MANIFEST,
    MAIN_OPEN,
    PAGE_DATA_JS,
    REPO,
    REPO_ROOT,
    authors_compact,
    badge,
    head,
    json_data_script,
    models_compact,
    page_data_script,
    page_footer,
    page_hero,
)
from site_rules import (
    FAMILY_TERM,
    GATE_CHIP,
    GATE_LABEL,
    GEO_MIN_D,
    LOCALITY_LABEL,
    LOCALITY_ORDER,
    REACH_SENTENCE,
    WEIGHT_LABEL,
    WEIGHT_ORDER,
    asym_detail,
    cell_frontier_ranked,
    cells,
    cells_by_key,
    circuit_frontier,
    compute_records,
    exact_records,
    family_label,
    geo_reference,
    ler_frontier,
    ranked_entries,
    reach_detail,
    route_tip,
    verified_gate_kinds,
    verified_gate_search_terms,
)

# Default cap of the leaderboard weight slider; see
# contributors_panel.
LB_DEFAULT_W = 8


def contributors_panel(entries, stabilizer=False):
    """Return a leaderboard of who submitted the codes on the board.

    Ranks GitHub-handle authors of contributed (non-baseline) codes by the best
    kd2/n among their codes, then by how many sit on a track frontier, then by
    how many they have on the board. The seeded literature authors are not
    contributors and are excluded. Rendered once per board over that board's
    entries, so the two boards never share a ranking; `stabilizer` only changes
    the submission hint in the Participate modal (a symplectic matrix, not H_X /
    H_Z).

    A toggle re-ranks the same contributors by best geometric efficiency g
    (issue #356), or by how many of their codes currently sit on a track
    frontier (issue #1145: advancing a Pareto frontier is the work the two
    efficiency headlines rest on, so it gets its own board). All three
    orderings are computed here and carried on each row as data-erank /
    data-grank / data-frank, so the client only has to reorder -- the
    comparators cannot drift apart. g eligibility matches the headline card
    (verified layout, d >= GEO_MIN_D); contributors without an eligible code
    show a dot and sort last, which is the honest reading: no layout shipped,
    so no geometric claim.

    A weight slider restricts every ranking to the codes of check weight <= W,
    snapping to the same caps as the primary-track weight cells. kd^2/n climbs
    with check weight (it is a per-cell figure, not a global one -- TRACKS.md),
    so an uncapped headline quietly rewards whoever worked the highest-weight
    region; the slider makes the cap you are reading explicit, and it starts
    at LB_DEFAULT_W, the cap that matters for early fault
    tolerance, rather than at the board's heaviest code. Each cap is ranked
    here and shipped precomputed, like the metric toggle.

    """

    def geo_disp(g, tier):
        """Format with the same 3-significant-digit display as the headline card and the board.

        No d <= marker: kd^2/n inherits the distance tier exactly as g does, so
        marking g alone read as if the other were the firmer number.
        """
        return "&middot;" if g is None else f"{g:.3g}"

    page = "stabilizer" if stabilizer else "index"  # names this panel's data files
    front_slugs = {entries[i]["slug"] for i in compute_records(entries)}

    def collect(cap):
        """Per-contributor stats over the codes with check weight <= cap (cap None = no cap, the whole board).

        Returns (stats, eff_order, geo_order, front_order, n_codes, n_geo,
        n_front).
        """
        stats = {}
        for e in entries:
            if cap is not None and (e["w"] is None or e["w"] > cap):
                continue

            def contributor(h):
                return stats.setdefault(
                    h.casefold(),
                    {
                        "codes": 0,
                        "front": 0,
                        "exact": 0,
                        "eff": 0.0,
                        "slug": None,
                        "handle": h,
                        "geo": None,
                        "geo_slug": None,
                        "geo_tier": None,
                        "list": [],
                    },
                )

            def credit_geo(s):
                if e["geo"] is not None and e["d"] >= GEO_MIN_D and (s["geo"] is None or e["geo"] > s["geo"]):
                    s["geo"] = e["geo"]
                    s["geo_slug"] = e["slug"]
                    s["geo_tier"] = e["tier"]

            own = set()
            if e["origin"] != "baseline":
                for a in e["authors_list"]:
                    h = a.strip()
                    if not (h.startswith("@") and re.fullmatch(r"@[A-Za-z0-9-]+", h)):
                        continue
                    own.add(h.casefold())
                    s = contributor(h)
                    s["codes"] += 1
                    s["front"] += e["slug"] in front_slugs
                    s["exact"] += e["tier"] == "exact"
                    s["list"].append(
                        {
                            "name": f"[[{e['n']},{e['k']},{e['d']}]]",
                            "slug": e["slug"],
                            "eff": e["eff"],
                            "geo": (geo_disp(e["geo"], e["tier"]) if e["geo"] is not None else None),
                            "w": e["w"],
                            "date": e["date"],
                            "front": e["slug"] in front_slugs,
                        }
                    )
                    if e["eff"] > s["eff"]:
                        s["eff"] = e["eff"]
                        s["slug"] = e["slug"]  # the code achieving the best kd^2/n
                    credit_geo(s)
            # Layout credit (issue #648): locality.contributed_by names who
            # retrofitted the layout (the #643 binding keeps them out of
            # provenance.authors by design). The layout is a challenge
            # contribution even when the code is a literature baseline, so
            # baselines are NOT skipped here -- only the code-authorship
            # counting above excludes them. A layout earns its contributor the
            # g credit (g exists because of the layout) and a row in their
            # modal list; it never counts toward codes/frontier/exact/kd^2/n,
            # which belong to the code's own authors.
            for a in (e["layout_cb"] or {}).get("by", []):
                h = a.strip()
                if not (h.startswith("@") and re.fullmatch(r"@[A-Za-z0-9-]+", h)):
                    continue
                if h.casefold() in own:
                    continue  # laid out their own code: counted above
                s = contributor(h)
                s["list"].append(
                    {
                        "name": f"[[{e['n']},{e['k']},{e['d']}]]",
                        "slug": e["slug"],
                        "eff": e["eff"],
                        "geo": (geo_disp(e["geo"], e["tier"]) if e["geo"] is not None else None),
                        "w": e["w"],
                        "date": e["layout_cb"].get("date", e["date"]),
                        "front": e["slug"] in front_slugs,
                        "layout": True,
                    }
                )
                credit_geo(s)
        eff_order = sorted(
            stats.items(), key=lambda kv: (-kv[1]["eff"], -kv[1]["front"], -kv[1]["codes"], kv[1]["handle"])
        )
        # the g ordering: contributors with no eligible g fall to the bottom
        geo_order = sorted(
            stats.items(),
            key=lambda kv: (
                kv[1]["geo"] is None,
                -(kv[1]["geo"] or 0.0),
                -kv[1]["front"],
                -kv[1]["codes"],
                kv[1]["handle"],
            ),
        )
        # the frontier ordering (issue #1145): most codes currently on a
        # track frontier first; ties by board count, then best kd^2/n
        front_order = sorted(
            stats.items(), key=lambda kv: (-kv[1]["front"], -kv[1]["codes"], -kv[1]["eff"], kv[1]["handle"])
        )
        n_geo = sum(1 for s in stats.values() if s["geo"] is not None)
        contributed = [
            e for e in entries if e["origin"] != "baseline" and (cap is None or (e["w"] is not None and e["w"] <= cap))
        ]
        n_codes = len(contributed)
        n_front = sum(1 for e in contributed if e["slug"] in front_slugs)
        return stats, eff_order, geo_order, front_order, n_codes, n_geo, n_front

    # The uncapped board is what the rows are rendered from, so every
    # contributor has a DOM row for the slider to show or hide.
    stats, order, geo_order, front_order, n_codes, n_geo, n_front = collect(None)
    if not stats:
        return ""
    grank = {k: i for i, (k, _) in enumerate(geo_order, 1)}
    frank = {k: i for i, (k, _) in enumerate(front_order, 1)}

    def metric(v, lab, href=None, tip="", cls=""):
        # Always an anchor, with href only when there is a target: the weight
        # slider can give a contributor a best-g code at one cap and none at
        # another, and an <a> can gain or lose an href where a <span> could not.
        body = f"<b>{v}</b><span class=lbml>{lab}</span>"
        k = f"lbm {cls}".strip()
        h = f' href="{href}"' if href else ""
        return f'<a class="{k}"{h} title="{html.escape(tip)}">{body}</a>'

    rows = []
    for r, (key, s) in enumerate(order, 1):
        h = s["handle"]
        # identity links to the GitHub profile; the counts deep-link the board
        # filtered to this handle; the best-score numbers link to that code.
        qh = html.escape(f"?q={h}")
        gtip = (
            f"{h}'s best geometric efficiency; the code achieving it"
            if s["geo"] is not None
            else f"{h} has no code with a verifier-accepted layout and d >= {GEO_MIN_D}, so no g"
        )
        rows.append(
            f'<div class="lbrow{" lbtop" if r == 1 else ""}" '
            f'data-h="{html.escape(h)}" '
            f'data-erank="{r}" data-grank="{grank[key]}" '
            f'data-frank="{frank[key]}">'
            f"<span class=lbrank>{r}</span>"
            f'<img class=lbav loading=lazy alt="" '
            f'src="https://github.com/{h[1:]}.png?size=64">'
            f"<span class=lbnamewrap><a class=lbname "
            f'href="https://github.com/{h[1:]}" title="GitHub profile">'
            f"{html.escape(h)}</a>"
            ' <span class=lbcrown title="top contributor">&#128081;</span>'
            "</span>"
            + metric(s["codes"], "codes", qh, f"all {h} codes on the board", cls="lbmcodes")
            + metric(s["front"], "on frontier", html.escape(f"?q={h} record"), f"{h} frontier codes", cls="lbmfront")
            + metric(s["exact"], "exact", qh, f"all {h} codes on the board", cls="lbmexact")
            + metric(
                f"{s['eff']:g}",
                "best kd&sup2;/n",
                f"codes/{s['slug']}.html" if s["slug"] else None,
                "the code achieving this",
                cls="lbmeff",
            )
            + metric(
                geo_disp(s["geo"], s["geo_tier"]),
                "best g",
                f"codes/{s['geo_slug']}.html" if s["geo_slug"] else None,
                gtip,
                cls="lbmgeo" + ("" if s["geo"] is not None else " lbmnone"),
            )
            + "</div>"
        )
    # The partial, sparse recipe; its directory list and hooks line are those of scripts/clone-sparse.sh.
    clone = (
        f"git clone --filter=blob:none --sparse {REPO_ROOT}\n"
        "cd qldpc-challenge\n"
        "git sparse-checkout set codes notes fieldnotes repro certs research "
        "verify schema cli site receipts decode .githooks\n"
        "git config core.hooksPath .githooks\n"
    )
    cmd = f"{clone}./qldpc submit mycode.npz --authors @you"
    hint = (
        "# bring your symplectic matrix S = (A | B) as mycode.npz (key s, or a and b)"
        if stabilizer
        else "# bring your H_X / H_Z as mycode.npz (keys hx, hz)"
    )
    modal = (
        "<dialog id=participate class=modal>"
        '<form method=dialog><button class=modalx autofocus aria-label="close">'
        "&times;</button></form>"
        "<h3 class=modalh>Participate</h3>"
        "<p class=modalsub>Run it yourself, or point a coding agent at it.</p>"
        "<div class=codeblock>"
        "<div class=cbbar>"
        f'<button class=copybtn type=button data-copy="{html.escape(cmd)}">'
        "copy</button></div>"
        f"<pre><code>{clone}"
        f"<span class=cmt>{hint}</span>\n"
        "./qldpc submit mycode.npz --authors @you</code></pre></div>"
        "<p class=modalfoot>It finds the distance witness, runs the verifier, "
        "and opens the PR for you.</p>"
        "<p class=modalfoot>Have an LLM or coding agent? "
        f'<a href="{REPO}/CONTRIBUTING.md#contribute-with-an-llm">Paste the '
        "research prompt</a> and it runs the whole loop. "
        f'<a href="{REPO}/CONTRIBUTING.md">Full guide</a></p>'
        '<script>(function(){var d=document.getElementById("participate");'
        "if(!d)return;"
        'd.addEventListener("click",function(e){if(e.target===d)d.close();});'
        'var c=d.querySelector(".copybtn");if(c)c.addEventListener("click",'
        "function(){navigator.clipboard.writeText(c.dataset.copy);"
        'plausible("Submission Command Copied");'
        'var o=c.textContent;c.textContent="copied";'
        "setTimeout(function(){c.textContent=o;},1200);});})();</script>"
        "</dialog>"
    )
    # ecdsa.fail-style headline: the best score among contributed codes, with
    # the code and holder it belongs to. One per metric; the toggle shows the
    # one matching the active ranking.
    by_slug = {e["slug"]: e for e in entries}

    def hero_card(holder, slug, value, extra, label, cls):
        be = by_slug.get(slug)
        if be is None:
            return ""
        dmark = "d=" if be["tier"] == "exact" else "d&le;"
        return (
            f'<div class="lbscore {cls}"><div class=lbsl>{label}</div>'
            f"<div class=lbsv>{value}</div>"
            f'<div class=lbsd><a href="codes/{be["slug"]}.html">'
            f"[[{be['n']},{be['k']},{be['d']}]]</a> &middot; "
            f"{dmark}{be['d']} &middot; {extra} &middot; "
            f"{html.escape(holder)}</div></div>"
        )

    def front_card(fd):
        """Return the frontier board's headline card: the contributor with the most frontier codes.

        Headline card for the frontier board: the contributor with the most
        codes currently on a track frontier, linking to that filtered board.
        """
        if not fd or fd[0][1]["front"] == 0:
            return ""
        b = fd[0][1]
        h = b["handle"]
        return (
            f'<div class="lbscore lbhfront">'
            f"<div class=lbsl>most codes on a frontier</div>"
            f"<div class=lbsv>{b['front']}</div>"
            f'<div class=lbsd><a href="{html.escape(f"?q={h} record")}">'
            f"{b['front']} of {b['codes']} code"
            f"{'' if b['codes'] == 1 else 's'}</a> &middot; "
            f"{html.escape(h)}</div></div>"
        )

    def heroes(od, gd, fd):
        """Return the headline cards for a ranking: best kd^2/n, best g, and most frontier codes.

        The headline cards for a ranking: best kd^2/n, best g, and most
        codes on a frontier; the toggle shows the one matching the mode.
        """
        h = ""
        if od:
            b = od[0][1]
            be = by_slug.get(b["slug"])
            h = hero_card(
                b["handle"], b["slug"], f"{b['eff']:g}", f"w={be['w']}" if be else "", "best kd&sup2;/n", "lbheff"
            )
        if gd and gd[0][1]["geo"] is not None:
            gb = gd[0][1]
            ge = by_slug.get(gb["geo_slug"])
            h += hero_card(
                gb["handle"],
                gb["geo_slug"],
                geo_disp(gb["geo"], gb["geo_tier"]),
                f"r={ge['geo_r']:g} &middot; &rho;={ge['geo_rho']}" if ge else "",
                "best g",
                "lbhgeo",
            )
        h += front_card(fd)
        return h

    def subs_html(nk, nc, ng, nf):
        return (
            f"<span class=lbseff>{nk} contributor"
            f"{'' if nk == 1 else 's'} &middot; {nc} code"
            f"{'' if nc == 1 else 's'} submitted through the challenge</span>"
            f"<span class=lbsgeo>{ng} of {nk} contributor"
            f"{'' if nk == 1 else 's'} have a verified layout and d &ge; "
            f"{GEO_MIN_D} (their own code, or a layout they "
            "contributed)</span>"
            f"<span class=lbsfront>{nf} of {nc} code"
            f"{'' if nc == 1 else 's'} submitted through the challenge "
            "currently sit on a track frontier</span>"
        )

    hero = heroes(order, geo_order, front_order)
    # One ranking per integer check weight W. Position W ranks each contributor
    # using only their codes of weight <= W, so the nesting the track cells use
    # holds here too: a weight-4 code still competes at every W above it.
    # Without this the headline collapses every weight cell and rewards whoever
    # mined the highest-weight region, since kd^2/n climbs with w (TRACKS.md:
    # kd^2/n is compared within a cell, not globally).
    #
    # The range is the board's own [min w, max w]: below the minimum every
    # ranking is empty, so a slider starting at 0 would only offer dead travel.
    #
    # Every W is ranked in Python and shipped precomputed, for the same reason
    # the eff/g toggle is: the client applies a ranking, never computes one, so
    # the two cannot drift apart. Rankings are deduplicated because leader-at-W
    # is a max over a growing set and so is a step function of W -- consecutive
    # weights usually share a ranking, and only the distinct ones are shipped.
    cw = [e["w"] for e in entries if e["origin"] != "baseline" and e["w"] is not None]
    wmin, wmax = (min(cw), max(cw)) if cw else (0, 0)
    wdef = min(max(LB_DEFAULT_W, wmin), wmax)
    lbw, lbidx, seen = {}, [], {}
    for cap in range(wmin, wmax + 1):
        st, od, gd, fd, nc, ng, nf = (
            (stats, order, geo_order, front_order, n_codes, n_geo, n_front) if cap >= wmax else collect(cap)
        )
        er = {k: i for i, (k, _) in enumerate(od, 1)}
        gr = {k: i for i, (k, _) in enumerate(gd, 1)}
        fr = {k: i for i, (k, _) in enumerate(fd, 1)}
        payload = {
            "m": {
                s["handle"]: {
                    "codes": s["codes"],
                    "front": s["front"],
                    "exact": s["exact"],
                    "eff": f"{s['eff']:g}",
                    "effSlug": s["slug"],
                    "geo": geo_disp(s["geo"], s["geo_tier"]),
                    "geoSlug": s["geo_slug"],
                    "erank": er[key2],
                    "grank": gr[key2],
                    "frank": fr[key2],
                }
                for key2, s in st.items()
            },
            "hero": heroes(od, gd, fd),
            "subs": subs_html(len(od), nc, ng, nf),
        }
        sig = json.dumps(payload, sort_keys=True)
        if sig not in seen:
            seen[sig] = str(len(lbw))
            lbw[seen[sig]] = payload
        lbidx.append(seen[sig])
    # Contributor modal: row click opens a summary card; inner links still
    # navigate (profile, filtered board, code pages).
    cdata = {
        s["handle"]: {
            "codes": s["codes"],
            "front": s["front"],
            "exact": s["exact"],
            "eff": s["eff"],
            "geo": geo_disp(s["geo"], s["geo_tier"]),
            "list": sorted(s["list"], key=lambda c: -c["eff"]),
        }
        for _, s in order
    }
    cmodal = (
        "<dialog id=cmodal class=cmodal>"
        '<div class=cmhead><img id=cmav alt="">'
        "<span class=cmh id=cmh></span>"
        '<a id=cmgh href="#" target=_blank rel=noopener>View profile</a>'
        '<form method=dialog><button class=modalx aria-label="close">'
        "&times;</button></form></div>"
        "<div class=cmstats id=cmstats></div>"
        "<div class=cmlist id=cmlist></div>"
        "</dialog>" + page_data_script("cmdata", cdata, page) + "<script>(function(){"
        'var dlg=document.getElementById("cmodal");if(!dlg)return;'
        'dlg.addEventListener("click",function(e){if(e.target===dlg)dlg.close();});'
        # The code lists are fetched when the first card is opened. A card is
        # drawn from its own record alone, so a newer board's is as good.
        'document.querySelectorAll(".lbrow[data-h]").forEach(function(r){'
        'r.addEventListener("click",function(e){'
        'if(e.target.closest("a"))return;'
        'pageFile("cmdata").then(function(f){'
        "var h=r.dataset.h,s=f.data[h];if(!s||dlg.open)return;"
        'document.getElementById("cmav").src="https://github.com/"+h.slice(1)+".png?size=80";'
        'document.getElementById("cmh").textContent=h;'
        'var g=document.getElementById("cmgh");g.href="https://github.com/"+h.slice(1);'
        'document.getElementById("cmstats").innerHTML='
        '[["codes",s.codes],["on frontier",s.front],["exact",s.exact],'
        '["best kd\\u00b2/n",s.eff],["best g",s.geo]].map(function(p){'
        'return "<div class=cmstat><b>"+p[1]+"</b><span>"+p[0]+"</span></div>";'
        '}).join("");'
        'document.getElementById("cmlist").innerHTML=s.list.map(function(c){'
        'return "<a class=cmrow href=\\"codes/"+c.slug+".html\\">"'
        '+"<span class=cmname>"+c.name+(c.front?" \\u2605":"")+"</span>"'
        '+"<span class=cmeff>"+c.eff+" \\u00b7 w="+c.w'
        '+(c.geo!=null?" \\u00b7 g="+c.geo:"")'
        '+(c.layout?" \\u00b7 contributed the layout":"")'
        '+" \\u00b7 "+c.date+"</span></a>";'
        '}).join("");'
        "dlg.showModal();}).catch(function(err){console.error(err);});});});})();</script>"
    )
    # metric toggle (issue #356): same contributors, ranked by the other score.
    toggle = (
        "<span class=rcgroup>"
        '<button type=button class="lbbtn active" data-lb=eff '
        'title="rank contributors by their best operational efficiency '
        'kd&sup2;/n">kd&sup2;/n</button>'
        "<button type=button class=lbbtn data-lb=geo "
        'title="rank contributors by their best geometric efficiency g. '
        "Needs a code with a verifier-accepted layout and d &ge; "
        f'{GEO_MIN_D}">g</button>'
        "<button type=button class=lbbtn data-lb=front "
        'title="rank contributors by how many of their codes currently '
        "sit on a track frontier (a Pareto frontier over n, k, d, w "
        'of a locality x weight cell, or the global one)">'
        "on frontier</button></span>"
    )
    # Single-handle weight slider over the raw check weight, one step per
    # integer W from the board's lightest code to its heaviest.
    wslider = (
        '<span class="wfilter lbwf" title="rank contributors using only their '
        "codes of check weight &le; W. Nested, like the track cells: a "
        'weight-4 code still competes at every W above it.">'
        "<span class=wflabel>weight &le;</span>"
        "<span class=wfslider>"
        "<span class=wftrack></span><span class=wffill id=lbwfill></span>"
        f"<input type=range id=lbwrange class=wfrange min={wmin} max={wmax} "
        f'value={wdef} step=1 aria-label="maximum check weight">'
        "</span>"
        f"<span class=wfval id=lbwval>{wdef}</span>"
        "</span>"
    )
    subs = f"<p class=lbsub id=lbsub>{subs_html(len(order), n_codes, n_geo, n_front)}</p>"
    # Reordering only: both rankings are server-computed (data-erank /
    # data-grank), so this cannot disagree with the Python comparators.
    # Reordering and value swapping only: every (weight cap x metric) ranking is
    # server-computed, so this cannot disagree with the Python comparators.
    # The page carries the ranking the slider loads at; the other caps are
    # fetched when it moves to one of them.
    loaded = lbidx[wdef - wmin]
    lbdata = {"wmin": wmin, "wmax": wmax, "idx": lbidx, "b": {loaded: lbw[loaded]}}
    lbjs = (
        json_data_script("lbwdata", lbdata) + page_data_script("lbwrest", lbw, page) + "<script>(function(){"
        'var sec=document.getElementById("leaderboard");if(!sec)return;'
        'var D=JSON.parse(document.getElementById("lbwdata").textContent);'
        "var WMIN=D.wmin,WMAX=D.wmax,SPAN=(WMAX-WMIN)||1;"
        'var list=sec.querySelector(".lblist");'
        'var rows=[].slice.call(list.querySelectorAll(".lbrow"));'
        'var heroes=document.getElementById("lbheroes");'
        'var subs=document.getElementById("lbsub");'
        'var rng=document.getElementById("lbwrange");'
        'var fill=document.getElementById("lbwfill");'
        'var val=document.getElementById("lbwval");'
        'var mode="eff",all=false;'
        # While the ranking on screen is not the one the slider asks for, it is
        # dimmed, and the line under the heading says why if it will not come.
        'function wait(why){sec.classList.toggle("lbwait",why!==null);'
        "if(why&&subs)subs.textContent=why;}"
        # wcap() reads the live input on every apply, never a cached index:
        # a browser restoring the range on reload would otherwise leave the
        # label and the ranking disagreeing with the thumb.
        "function wcap(){var v=rng?+rng.value:WMAX;"
        "return Math.min(WMAX,Math.max(WMIN,v||WMIN));}"
        "function put(r,sel,v,slug){var el=r.querySelector(sel);"
        'if(!el)return;el.querySelector("b").innerHTML=v;'
        "if(slug===undefined)return;"
        'if(slug){el.setAttribute("href","codes/"+slug+".html");}'
        'else{el.removeAttribute("href");}'
        'el.classList.toggle("lbmnone",!slug);}'
        "function apply(){"
        "var w=wcap(),b=D.b[D.idx[w-WMIN]];"
        "if(val)val.textContent=w;"
        'if(fill)fill.style.width=((w-WMIN)/SPAN*100)+"%";'
        # apply() reads the slider again when the data lands, so a drag that
        # went on meanwhile ends on the thumb's position, not the first one.
        # The keys of D.idx number the rankings of one build, so they only fit
        # that build's file: pageData refuses any other. all says every ranking
        # is in, so a key that is missing even then cannot ask for them again.
        'if(!b){if(all){wait(pageDataError({},"this ranking"));return;}wait("");'
        'pageData("lbwrest").then(function(every){D.b=every;all=true;apply();})'
        ".catch(function(err){console.error(err);"
        'if(!D.b[D.idx[wcap()-WMIN]])wait(pageDataError(err,"this ranking"));});return;}'
        "wait(null);"
        "var m=b.m,"
        'key=mode==="geo"?"grank":mode==="front"?"frank":"erank";'
        "var vis=[];"
        "rows.forEach(function(r){var s=m[r.dataset.h];"
        'if(!s){r.style.display="none";r.classList.remove("lbtop");return;}'
        'r.style.display="";'
        'put(r,".lbmcodes",s.codes);put(r,".lbmfront",s.front);'
        'put(r,".lbmexact",s.exact);'
        'put(r,".lbmeff",s.eff,s.effSlug);'
        'put(r,".lbmgeo",s.geo,s.geoSlug);'
        "r.dataset.erank=s.erank;r.dataset.grank=s.grank;"
        "r.dataset.frank=s.frank;vis.push(r);});"
        "vis.sort(function(a,c){"
        "return (+a.dataset[key])-(+c.dataset[key]);})"
        ".forEach(function(r,i){"
        'r.querySelector(".lbrank").textContent=i+1;'
        'r.classList.toggle("lbtop",i===0);list.appendChild(r);});'
        "if(heroes)heroes.innerHTML=b.hero;"
        "if(subs)subs.innerHTML=b.subs;"
        "sec.dataset.mode=mode;}"
        'if(rng)rng.addEventListener("input",apply);'
        'sec.querySelectorAll(".lbbtn").forEach(function(b){'
        'b.addEventListener("click",function(){'
        'sec.querySelectorAll(".lbbtn").forEach(function(x){'
        'x.classList.remove("active");});'
        'b.classList.add("active");mode=b.dataset.lb;apply();});});'
        "apply();"
        "})();</script>"
    )
    return (
        "<section class=lb id=leaderboard data-mode=eff>"
        "<div class=lbhead>"
        f"<div><h2 class=lbh>Leaderboard</h2>{subs}</div>"
        + wslider
        + toggle
        + f"<span class=lbheroes id=lbheroes>{hero}</span>"
        + "</div>"
        f"<div class=lblist>{''.join(rows)}</div>" + modal + cmodal + lbjs + "</section>"
    )


def primary_tracks_grid(entries, records, code_type="CSS"):
    """Return the Layer-1 primary tracks: the computed locality x check-weight grid.

    Each populated cell is a board; membership is derived from H and the layout
    (never self-declared) and nests, so a tighter cell's codes also compete in the
    looser ones. Each cell lists its Pareto frontier (best kd^2/n first, ties to
    the lowest (n, k) pair) with a distance-confidence badge; the count and the
    'see all' link filter the table below to that exact cell, so the runner-up and
    the rest of the ranking are one click away. code_type picks the board's cells
    (cell_key): the bare (locality, weight) pair for CSS, the pair tagged with the
    type for the stabilizer board.
    """
    by_cell = cells_by_key(entries)
    if not by_cell:
        return ""
    tag = () if code_type == "CSS" else (code_type,)
    head = (
        "<tr><th class=gcorner></th>"
        + "".join(f"<th>{html.escape(WEIGHT_LABEL[w])}</th>" for w in WEIGHT_ORDER)
        + "</tr>"
    )
    body = []
    topn = 3
    for L in LOCALITY_ORDER:
        cellshtml = []
        for W in WEIGHT_ORDER:
            idxs = by_cell.get((L, W) + tag, [])
            if not idxs:
                cellshtml.append("<td class=gempty></td>")
                continue
            key = f"{L}~{W}"
            ranked = cell_frontier_ranked(entries, idxs)
            # the kd^2/n <-> g toggle shows each cell's top 3 by the active
            # metric, so emit exactly the union of both metrics' top 3 (some
            # frontiers run to 100+ co-leaders; emitting them all bloats the
            # page by ~20% for items that can never become visible)
            by_geo = sorted(
                (i for i in ranked if entries[i]["geo"] is not None and not geo_reference(entries[i])),
                key=lambda i: (-entries[i]["geo"], entries[i]["n"], entries[i]["k"]),
            )
            keep = set(ranked[:topn]) | set(by_geo[:topn])
            ranked = [i for i in ranked if i in keep]

            def gitem(i, pos):
                e = entries[i]
                geo = e["geo"]
                # no d <= marker: kd^2/n carries the same tier and shows none
                geod = "" if geo is None else f"{geo:.3g}"
                # the seeded surface/toric/Steane tilings ARE the g = 1
                # ceiling (same convention as the record chart); in g mode
                # they rank below every submission, dimmed, as the reference
                ref = geo_reference(e)
                return (
                    f'<a class="gitem{" ghide" if pos >= topn else ""}" '
                    f'href="codes/{e["slug"]}.html" '
                    f'title="{html.escape(e["name"])}'
                    f'{" — reference tiling: the ceiling g is normalized to, not raced" if ref else ""}" '
                    f'data-eff="{e["eff"]}" data-effd="{e["eff"]:g}" '
                    f'data-geo="{"" if geo is None else geo}" '
                    f'data-geod="{geod}"{" data-ref=1" if ref else ""} '
                    f'data-n="{e["n"]}" data-k="{e["k"]}">'
                    f"{badge(e['tier'], e.get('d_lb'))}"
                    f"<span class=gcode>[[{e['n']},{e['k']},{e['d']}]]</span>"
                    f"<span class=geff>{e['eff']:g}</span></a>"
                )

            items = "".join(gitem(i, pos) for pos, i in enumerate(ranked))
            n = len(idxs)
            count = (
                f'<button type=button class=gcount data-cell="{key}" '
                f'title="filter the table below to this cell">'
                f"{n} code{'s' if n != 1 else ''}</button>"
            )
            cellshtml.append(f"<td class=gcell>{count}{items}</td>")
        body.append(f"<tr><th class=grow>{html.escape(LOCALITY_LABEL[L])}</th>" + "".join(cellshtml) + "</tr>")
    return (
        "<section class=ptgrid><h2 class=track>Primary tracks</h2>"
        "<p class=ptsub>Computed grid of locality &times; check weight, "
        "derived from <code>H</code> and the layout, not self-declared. "
        "Each cell lists its Pareto frontier, ranked by the selected score "
        "(kd&sup2;/n, or geometric efficiency g for codes with a verified "
        "layout); codes tied on the score rank by the lowest (n, k) pair. "
        "The code count filters the table below to that cell. "
        "Membership nests: a tighter cell&rsquo;s codes also compete in the "
        "looser ones. In the g view, the seeded surface/toric tilings are "
        "not raced; they set the ceiling g is normalized to "
        "(surface code = 1) and appear dimmed below the ranking.</p>"
        "<div class=ptbar><span class=rcgroup>"
        '<button type=button class="ptbtn active" data-pt=eff '
        'title="rank cells by operational efficiency kd&sup2;/n">'
        "kd&sup2;/n</button>"
        "<button type=button class=ptbtn data-pt=geo "
        'title="rank cells by geometric efficiency g. The seeded '
        "surface/toric tilings are the ceiling g is normalized to and are "
        "shown dimmed below the race; codes without a verified layout "
        'show &middot; and sort last">g</button>'
        "</span></div>"
        f"<div class=ptscroll><table class=grid>{head}"
        f"{''.join(body)}</table></div>"
        # the toggle re-ranks every cell by the chosen metric and shows its
        # top 3; members without a g sort last and display a dot. Ties on
        # the metric rank by the lowest (n, k) pair, as in Python.
        "<script>(function(){"
        'var grid=document.querySelector(".ptgrid");if(!grid)return;'
        "function apply(m){"
        'grid.classList.toggle("pt-geo",m==="geo");'
        'grid.querySelectorAll("td.gcell").forEach(function(td){'
        'var items=[].slice.call(td.querySelectorAll(".gitem"));'
        "function sv(el){var v=parseFloat(el.dataset[m]);"
        "if(isNaN(v))return -2e9;"
        'if(m==="geo"&&el.dataset.ref)return v-1e9;'
        "return v;}"
        "items.sort(function(a,b){return (sv(b)-sv(a))"
        "||(+a.dataset.n-+b.dataset.n)||(+a.dataset.k-+b.dataset.k);});"
        "items.forEach(function(el,i){"
        'el.classList.toggle("ghide",i>=3);'
        'el.querySelector(".geff").innerHTML='
        'el.dataset[m+"d"]||"&middot;";'
        "td.appendChild(el);});});}"
        'grid.querySelectorAll(".ptbtn").forEach(function(b){'
        'b.addEventListener("click",function(){'
        'grid.querySelectorAll(".ptbtn").forEach('
        'function(x){x.classList.remove("active");});'
        'b.classList.add("active");apply(b.dataset.pt);});});'
        "})();</script></section>"
    )


def latest_codes_panel(entries, records, limit=10):
    """Return the 'recently added' strip (issue #308): the newest codes, newest first.

    A 'recently added' strip (issue #308): the newest codes by submission
    date, newest first, so a visitor can see the board is live. Each row links
    to the code page and is starred if it currently holds a cell record. It is
    the last section of the page.
    """
    rec_slugs = {entries[i]["slug"] for i in records}
    dated = [e for e in entries if e.get("date")]
    dated.sort(key=lambda e: (e["date"], e["slug"]), reverse=True)
    rows = []
    for e in dated[:limit]:
        star = '<span class=lstar title="holds a cell record">&#9733;</span>' if e["slug"] in rec_slugs else ""
        # authors_compact, not html.escape on the joined string: this panel was
        # the one place a handle rendered as inert text while the same handle
        # linked to its profile everywhere else. It also collapses a long
        # literature author list to "Surname et al." so the row stays one line.
        who = authors_compact(e["authors_list"])
        origin = "literature" if e["origin"] == "literature" else "submission"
        rows.append(
            f'<li><a class="mono lnkd" href="codes/{e["slug"]}.html">'
            f"[[{e['n']},{e['k']},{e['d']}]]</a>{star}"
            f"<span class=lfam>{html.escape(family_label(e['family']))}</span>"
            f"<span class=lwho>{who}</span>"
            f'<span class="lorig {origin}">{origin}</span>'
            f"<span class=ldate>{html.escape(e['date'])}</span></li>"
        )
    if not rows:
        return ""
    return (
        "<section class=latest><h2 class=track>Recently added "
        f"<span class=tcount>&middot; last {min(limit, len(dated))} by "
        "submission date</span></h2>"
        f"<ol class=latestlist>{''.join(rows)}</ol></section>"
    )


# Default upper bound of the Codes weight slider; see
# board_controls.
BOARD_DEFAULT_W = 8

# Rows of the board table in the page itself. A longer board carries its first
# BOARD_PAGE_ROWS rows, as the filters load, and serves the whole table as a
# data file the script reads the first time a reader searches, sorts, filters
# or scrolls past them (issue #9070). The script draws in steps of this size.
BOARD_PAGE_ROWS = 100


def board_weights(entries):
    """Return the weight slider's (min, max, loaded upper bound)."""
    weights = [e["w"] for e in entries if e["w"] is not None]
    wmin, wmax = (min(weights), max(weights)) if weights else (0, 0)
    return wmin, wmax, min(max(BOARD_DEFAULT_W, wmin), wmax)


def loaded_rows(entries):
    """Return the indices of the entries inside the filters the page loads with.

    Only the weight slider loads short of its end. What the table opens on is
    the frontier among these; "all codes" is the rest of them too (issue
    #17480).
    """
    wdef = board_weights(entries)[2]
    return [i for i, e in enumerate(entries) if e["w"] is not None and e["w"] <= wdef]


def text_column(values):
    """Pack one column of strings as {p, s, v} or {p, s, u, i}.

    p and s are the prefix and suffix all values share. What is left between
    them is listed as v, or, when at least half of it repeats, as the distinct
    values u and an index i into them. Lossless; ``boardRows`` in site_assets
    is the reader.
    """
    prefix = os.path.commonprefix(values)
    rest = [v[len(prefix) :] for v in values]
    suffix = os.path.commonprefix([v[::-1] for v in rest])[::-1]
    middle = [v[: len(v) - len(suffix)] for v in rest]
    index = {v: i for i, v in enumerate(dict.fromkeys(middle))}
    if 2 * len(index) <= len(middle):
        return {"p": prefix, "s": suffix, "u": list(index), "i": [index[v] for v in middle]}
    return {"p": prefix, "s": suffix, "v": middle}


def board_rows_data(rows, cols):
    """Pack the table's rows column by column for the data file.

    ``rows`` are board_table's (attributes, cells) pairs. The attributes are
    packed unescaped, as a browser reads them from ``dataset``. Each cell is
    packed as the HTML board_table rendered, split after its opening tag so
    that the label and tooltip text every row repeats is stored once. The
    script only joins the pieces, so there is one row renderer, and it is
    board_table. ``cols`` identifies the columns, so a page can tell whether
    another build's rows fit the header it has.
    """
    first_attrs, first_cells = rows[0]
    attrs = {name: text_column([row_attrs[name] for row_attrs, _ in rows]) for name in first_attrs}
    cells = []
    for i in range(len(first_cells)):
        # attribute values are escaped, so the first ">" ends the opening tag
        split = [row_cells[i].partition(">") for _, row_cells in rows]
        cells.append(text_column([tag for tag, _, _ in split]))
        cells.append(text_column([gt + body for _, gt, body in split]))
    return {"n": len(rows), "cols": cols, "attrs": attrs, "cells": cells}


def board_controls(entries, records):
    """Return the board heading plus the search box, filter pills, and filter help.

    The JS finds the table by id, so its position relative to the table is free.
    Filters: a 2D-local pill (locality is computed), a family-tag pill per family
    present, and the check-weight slider. Beside the search box, a two-state
    control picks between the frontier, which the table opens on, and all codes.
    """
    # A tab strip (All + 2D-local + one per family) for picking the view, in the
    # OpenRouter rankings style. Each tab filters the table; the active
    # tab is highlighted. The strip scrolls horizontally on narrow screens.
    tabs = '<button type=button class="ttab active" data-q="" title="all codes">All</button>'
    if any(e["locality_class"] != "unrestricted" for e in entries):
        tabs += '<button type=button class=ttab data-q="2d-local" title="2D-local codes">2D-local</button>'
    # circuit tier (issue #731): only worth a tab once an entry ships circuits,
    # like the 2D-local tab above. The gear matches the row chip.
    if any(e["d_circ"] is not None for e in entries):
        tabs += (
            '<button type=button class=ttab data-q="with-circuit" '
            'title="codes shipping verified syndrome-extraction memory '
            'circuits with a witnessed circuit-level distance">'
            "&#9881; circuit</button>"
        )
    # modular layouts (issue #1846): a flag, so a tab only once one exists.
    if any(e["modular"] for e in entries):
        tabs += (
            '<button type=button class=ttab data-q="modular" '
            'title="codes whose verified layout assigns every qubit to a '
            'hardware module">modular</button>'
        )
    # verified transversal gates (issue #1850, display per #11082): a flag
    # like modular, so a tab only once an entry carries one
    if any(verified_gate_kinds(e) for e in entries):
        tabs += (
            '<button type=button class=ttab data-q="with-gates" '
            'title="codes with a verified transversal logical gate '
            '(listed, never ranked)">transversal gates</button>'
        )
    families = sorted({e["family"] for e in entries})
    tabs += "".join(
        f'<button type=button class=ttab data-q="{html.escape(FAMILY_TERM.get(f, f))}" '
        f'title="the {html.escape(family_label(f))} family">'
        f"{html.escape(family_label(f))}</button>"
        for f in families
    )
    # The upper handle starts at BOARD_DEFAULT_W: the heaviest
    # codes carry kd^2/n values that dwarf the rest, and the low-weight region
    # is the one that matters for early fault tolerance. "All" and "clear
    # filters" open the range back up to the whole board.
    wmin, wmax, wdef = board_weights(entries)
    # Dual-handle range slider over the check weight w, styled as a pill so it
    # sits inline with the type-filter pills as one filter group. Two overlapping
    # range inputs share one visual track; replaces the old weight-N filter tags.
    wslider = (
        '<span class=wfilter title="filter by maximum check weight w">'
        "<span class=wflabel>weight</span>"
        "<span class=wfslider>"
        "<span class=wftrack></span><span class=wffill id=wffill></span>"
        f"<input type=range id=wlo class=wfrange min={wmin} max={wmax} "
        f'value={wmin} step=1 aria-label="minimum check weight">'
        f"<input type=range id=whi class=wfrange min={wmin} max={wmax} "
        f'value={wdef} step=1 aria-label="maximum check weight">'
        "</span>"
        f"<span class=wfval id=wfval>{wmin}&ndash;{wdef}</span>"
        "</span>"
    )
    dists = [e["d"] for e in entries]
    dmin, dmax = (min(dists), max(dists)) if dists else (0, 0)
    # Same dual-handle range slider over the code distance d.
    dslider = (
        '<span class=wfilter title="filter by code distance d">'
        "<span class=wflabel>distance</span>"
        "<span class=wfslider>"
        "<span class=wftrack></span><span class=wffill id=dffill></span>"
        f"<input type=range id=dlo class=wfrange min={dmin} max={dmax} "
        f'value={dmin} step=1 aria-label="minimum distance">'
        f"<input type=range id=dhi class=wfrange min={dmin} max={dmax} "
        f'value={dmax} step=1 aria-label="maximum distance">'
        "</span>"
        f"<span class=wfval id=dfval>{dmin}&ndash;{dmax}</span>"
        "</span>"
    )

    def rslider(label, pre, lo, hi, what):
        # dual-handle range slider; the generated ids ({pre}lo/{pre}hi/{pre}ffill/
        # {pre}fval) follow the same convention the JS wires up for w and d.
        return (
            f'<span class=wfilter title="filter by {what}">'
            f"<span class=wflabel>{label}</span>"
            "<span class=wfslider>"
            f"<span class=wftrack></span><span class=wffill id={pre}ffill></span>"
            f"<input type=range id={pre}lo class=wfrange min={lo} max={hi} "
            f'value={lo} step=1 aria-label="minimum {what}">'
            f"<input type=range id={pre}hi class=wfrange min={lo} max={hi} "
            f'value={hi} step=1 aria-label="maximum {what}">'
            "</span>"
            f"<span class=wfval id={pre}fval>{lo}&ndash;{hi}</span>"
            "</span>"
        )

    ns = [e["n"] for e in entries]
    ks = [e["k"] for e in entries]
    nmin, nmax = (min(ns), max(ns)) if ns else (0, 0)
    kmin, kmax = (min(ks), max(ks)) if ks else (0, 0)
    nslider = rslider("n", "n", nmin, nmax, "physical qubits n")
    kslider = rslider("k", "k", kmin, kmax, "logical qubits k")
    loaded = loaded_rows(entries)
    views = (
        '<span class=viewpick role=group aria-label="which codes the table lists">'
        "<button type=button id=viewfront aria-pressed=true "
        'title="the records: codes on the Pareto frontier of a cell or of this board. '
        'The count is of those within the other filters">'
        f"frontier <b id=viewfrontn>{sum(1 for i in loaded if i in records)}</b></button>"
        "<button type=button id=viewall aria-pressed=false "
        'title="every ranked code, dominated ones included. '
        'The count is of those within the other filters">'
        f"all codes <b id=viewalln>{len(loaded)}</b></button></span>"
    )
    return (
        "<section id=board>"
        "<h2 class=track>Codes "
        f"<span class=tcount>&middot; {len(entries)} total, "
        f"{len(records)} records on the frontier, "
        f"{len(exact_records(entries))} on the exact frontier</span>"
        '<button id=qchip class=qchip style="display:none" type=button '
        'title="an active search filter is hiding rows; click to clear">'
        "</button></h2>"
        "<div class=searchbar>"
        "<input id=boardsearch type=text autocomplete=off "
        'placeholder="search, e.g.  w&lt;=6 k&gt;=10 d&gt;=8  or  '
        'eff&gt;5" aria-label="search codes">'
        f"{views}"
        "<span id=boardcount class=searchcount></span></div>"
        f"<nav class=tracktabs>{tabs}"
        "<button type=button id=littoggle class=otog "
        'title="show only literature baselines (codes seeded from '
        'published papers, not submitted through the challenge)">'
        "literature</button>"
        "<button type=button id=routetoggle class=otog "
        'title="show the swaps column: heuristic routing cost per code, '
        "the nearest-neighbor SWAPs an MST lower bound says each "
        "syndrome-extraction round needs on the verified layout (one "
        "lattice step = the layout&rsquo;s minimum qubit spacing). Also "
        "shown by itself in unrestricted cells that have layouts. A "
        'diagnostic, not a rank">swaps</button></nav>'
        f"<div class=filterrow>{wslider}{dslider}{nslider}{kslider}"
        '<label class=wfilter title="table only: filters rows to codes whose '
        "declared provenance date is on or before this day (literature "
        "baselines use their publication year; entries with no date "
        "disappear), and recomputes the frontier and its stars among those codes "
        "using their current parameters. Upper bounds, not certified. The LER, "
        'circuit and exact record chips stay those of the current board.">'
        "<span class=wflabel>as of</span>"
        "<input type=date id=asof class=asofinput></label>"
        "<button type=button id=clearasof class=otog "
        'title="clear the historical date and return to the current board">'
        "current</button>"
        "<button type=button id=clearfilters class=otog "
        'title="reset search, sliders, and every active filter">'
        "clear filters</button></div>"
        "<p class=searchhelp>The table opens on the frontier; <b>all codes</b> adds the "
        "dominated ones. Type terms (all must match): a family, name, slug, author, "
        "or a comparison like <code>k&gt;=10</code> <code>d&gt;8</code> "
        "<code>eff&gt;=5</code> <code>g&gt;=0.1</code> <code>swaps&lt;=50</code>; "
        "<code>ler&lt;=0.005</code>"
        + (" <code>asym&gt;=1.5</code> (X/Z distance asymmetry)" if any(e["asym"] is not None for e in entries) else "")
        + "; <code>record</code> "
        "keeps only frontier rows, <code>ler-record</code> only the "
        "(n, k, LER) frontier, and <code>circuit-record</code> only the "
        "circuit tier's (n, k, d_circ, w) frontier; <code>exact-record</code> "
        "keeps the frontier computed over exact distances alone; "
        "these three search all codes, and a name, slug or author does so at every weight; "
        "<code>literature</code> / "
        "<code>submitted</code> filter by origin; <code>with-layout</code> "
        "/ <code>no-layout</code> filter by layout status; "
        "<code>exact</code> / <code>upper-bound</code> filter by whether "
        "the distance is proved, where <code>exact</code> includes a solver&rsquo;s "
        "verdict as well as a checked or formal proof; <code>with-circuit</code> (alias "
        "<code>circuit</code>) / <code>no-circuit</code> filter by whether "
        "the entry ships verified memory circuits; <code>modular</code> "
        "keeps the entries whose layout assigns every qubit to a module; "
        "<code>unreached</code> keeps the upper bounds that none of CI&rsquo;s own "
        "searches has come down to, and <code>reached</code> those one has; "
        "<code>with-gates</code> keeps the entries with a verified "
        "transversal logical gate, and <code>gate-h</code>, <code>gate-s</code>, "
        "<code>gate-cx</code>, <code>gate-permutation</code>, "
        "<code>gate-match</code>, and <code>gate-diagonal</code> narrow that to one kind, "
        "and <code>non-clifford</code> to a non-Clifford one (listed, never ranked)."
        "</p>"
        "</section>"
    )


def board_table(entries, records, lrec=frozenset(), crec=frozenset(), page="index"):
    """Return the searchable, sortable table of every code, with the track type as a column of chips.

    Search and charts are rendered separately, above; this is the table
    itself. lrec is the (n, k, LER) frontier, marked with its own chip and
    searchable as ler-record; crec is the (n, k, d_circ, w) frontier of the
    circuit tier (issue #7829), marked with its own chip and searchable as
    circuit-record. The frontier over exact distances alone (exact_records)
    is marked and searchable as exact-record. page names the data file a board
    longer than BOARD_PAGE_ROWS is served from.
    """
    erec = exact_records(entries)

    def chips(e):
        out = [
            f'<span class=tchip title="construction family (a tag, not a '
            f'ranking)">{html.escape(family_label(e["family"]))}</span>'
        ]
        if e["locality_class"] != "unrestricted":
            out.append(
                '<span class="tchip loc" title="computed locality class">'
                f"{html.escape(LOCALITY_LABEL[e['locality_class']])}</span>"
            )
        if e["modular"]:
            m = e["modules"]
            out.append(
                '<span class="tchip mod" title="modular layout (verified): '
                f"{m['count']} modules, {m['cross_module_checks']} "
                f"cross-module checks, at most {m['max_ports']} ports "
                'per module">modular</span>'
            )
        kinds = verified_gate_kinds(e)
        if kinds:
            # transversal logical gates (issue #1850, display per #11082): a
            # verified, code-intrinsic fact, shown and filterable like the
            # modular flag and never ranked. Each kind deep-links its own
            # filter, and the row click handler ignores anchors.
            names = {}
            for g in e.get("gates") or []:
                if g.get("verified"):
                    names.setdefault(g.get("gate"), []).append(g.get("name") or g["gate"])
            for k in kinds:
                term = f"gate-{k.lower()}"
                label = GATE_LABEL.get(k, k)
                title = (
                    f"verified {label} transversal logical gate(s): "
                    f"{', '.join(names.get(k, []))}. Listed, never ranked; filter to {term}"
                )
                out.append(
                    f'<a class="tchip gate" href="?q={html.escape(term)}" '
                    f'title="{html.escape(title)}">{html.escape(GATE_CHIP[k])}</a>'
                )
        if e.get("relabel_of"):
            out.append(
                '<span class="tchip relabel" title="declared Clifford '
                f"relabeling of {html.escape(e['relabel_of'])}: same n, k "
                "and code space as that entry, the distance bought with "
                "check weight; kd^2/n here is not a construction "
                'result">relabel</span>'
            )
        return "".join(out)

    # the X/Z asymmetry column only exists where there are sides: the
    # stabilizer board (one Pauli-weight distance per code) has none
    show_asym = any(e["asym"] is not None for e in entries)
    cols = (
        '<colgroup><col style="width:3%"><col style="width:13%">'
        '<col style="width:9%"><col style="width:5%"><col style="width:5%">'
        '<col style="width:8%"><col style="width:7%"><col style="width:6%">'
        '<col style="width:5%"><col class=colroute>'
        + ('<col style="width:5%">' if show_asym else "")
        + '<col style="width:5%"><col style="width:5%">'
        '<col style="width:9%"><col style="width:9%">'
        '<col style="width:6%"></colgroup>'
    )
    head = (
        "<thead><tr><th></th>"
        '<th data-c=codekey data-num title="the code, written [[n,k,d]]; '
        'sorts by n, then k, then d">code</th>'
        '<th data-c=type class=col-type title="construction family / track">'
        "type</th>"
        '<th data-c=n class="num col-n" title="physical qubits">n</th>'
        '<th data-c=k class="num col-k" title="logical qubits">k</th>'
        '<th data-c=d class="num col-d" title="distance">d</th>'
        '<th data-c=eff class=num title="operational efficiency '
        'k&middot;d&sup2;/n, higher is better">kd&sup2;/n</th>'
        '<th data-c=geo class=num title="geometric efficiency '
        "g = 4kd&sup2;/(n&rho;&sup2;r&#8308;), priced by the verified "
        "layout&rsquo;s interaction radius r and layers &rho;; surface "
        "code = 1; 2&radic;2kd/(n&rho;r&sup3;) for a 3D layout; "
        '&middot; = no verified layout">g</th>'
        '<th data-c=w class=num title="max check weight">w</th>'
        # optional column (issue #1847): shown for unrestricted cells that
        # have layouts, or on request; a diagnostic, never a rank
        '<th data-c=route class="num col-route" title="heuristic routing '
        "cost: nearest-neighbor SWAPs per syndrome-extraction round to "
        "make every check&rsquo;s support connected on the verified "
        "layout (MST lower bound, not an optimal schedule; one lattice "
        "step = the layout&rsquo;s minimum qubit spacing). Hover a value "
        "for the worst check; &middot; = no verified layout. A "
        'diagnostic, not a rank">swaps</th>'
        + (
            '<th data-c=asym class=num title="X/Z asymmetry '
            "max(d_X,d_Z)/min(d_X,d_Z): 1 = both Pauli types equally "
            "protected, larger = one side protected further (relevant for "
            "biased noise and erasure decoding); hover a value for the "
            'per-side distances and check weights">X/Z</th>'
            if show_asym
            else ""
        )
        + '<th data-c=girth class="num col-diag" title="'
        + html.escape(
            (
                "Tanner-graph girth, the shorter of the two sides; hover a cell "
                "for both sides and the small trapping sets. " + GIRTH_TIP
            )
            if show_asym
            else (
                "Tanner-graph girth of the generator graph; hover a cell for the small trapping sets. " + GIRTH_TIP_STAB
            )
        )
        + '">girth</th>'
        '<th data-c=ldiam class="num col-diag" title="'
        + html.escape(
            (
                "witness diameter, the larger of the X and Z witnesses; "
                if show_asym
                else "witness diameter of the Pauli witness; "
            )
            + "· = no verified layout. "
            + LDIAM_TIP
        )
        + '">diam</th>'
        + '<th data-c=erasure class="num col-diag" title="'
        + html.escape(ERASURE_TIP)
        + '">eras</th>'
        '<th data-c=auth class=col-auth title="who submitted it">authors</th>'
        '<th class=model data-c=model title="claimed model that produced '
        "the code (self-reported, not verified); person icon = classical "
        'construction, no AI model">model</th>'
        '<th class=date data-c=date title="publication date for literature, '
        'submission date for contributions">date</th></tr></thead>'
    )
    # Default ordering: the headline kd^2/n efficiency, highest first, with
    # (k, d, n) as tiebreakers. Clicking a header re-sorts from here.
    order = sorted(
        range(len(entries)), key=lambda i: (-entries[i]["eff"], -entries[i]["k"], -entries[i]["d"], entries[i]["n"])
    )
    rows = []
    for i in order:
        e = entries[i]
        fr = i in records
        # searchable terms (family + computed locality/weight class) so the
        # filter pills, which set the search box, can match a row.
        search_terms = " ".join(
            [
                e["family"],
                family_label(e["family"]),
                FAMILY_TERM.get(e["family"], ""),
                e["locality_class"],
                e["weight_class"],
                e["novelty"],
                "2d-local" if e["locality_class"] != "unrestricted" else "",
                "modular" if e["modular"] else "",
                verified_gate_search_terms(e),
                "with-layout" if e["geo"] is not None else "no-layout",
                "literature" if e["origin"] == "baseline" else "submitted",
            ]
        ).lower()
        # layout contributors are searchable like authors (issue #648), so the
        # leaderboard's ?q=@handle deep links also surface the codes whose
        # layout the handle contributed.
        lb_terms = "" if not e["layout_cb"] else " " + " ".join(e["layout_cb"].get("by", []))
        # every (locality x weight) cell this code competes in, so the grid's
        # cell links can filter with nesting (a weight-4 code shows in weight-6/8
        # cells too), which the raw w slider cannot express.
        cell_keys = " ".join(f"{L}~{W}" for (L, W) in cells(e))
        # the witness diameter cell text, built outside the row f-string: a
        # nested f-string reusing the outer quote is 3.12-only syntax
        ldiam_text = f"{e['ldiam']:.3g}" if e["ldiam"] is not None else "&middot;"
        novelty = (
            '<span class=novelty title="known parameter set in the literature; '
            'this entry may still improve weight or construction details">'
            "known params</span>"
            if e["novelty"] == "known_parameters"
            else ""
        )
        attrs = {
            "href": f"codes/{e['slug']}.html",
            "code": e["slug"],
            "name": f"[[{e['n']},{e['k']},{e['d']}]]",
            "n": e["n"],
            "k": e["k"],
            "d": e["d"],
            "codekey": e["n"] * 1000000 + e["k"] * 1000 + e["d"],
            "eff": e["eff"],
            "w": e["w"],
            "asym": e["asym"] if e["asym"] is not None else -1,
            "geo": e["geo"] if e["geo"] is not None else -1,
            "route": e["route_total"] if e["route_total"] is not None else -1,
            # acyclic sides have no cycle to bound: sort them past every girth
            "girth": e["girth"] if e["girth"] is not None else 10**9,
            "ldiam": e["ldiam"] if e["ldiam"] is not None else -1,
            "erasure": e["erasure_fail"] if e["erasure_fail"] is not None else 1.0,
            "tracks": search_terms,
            "cells": cell_keys,
            "ct": e.get("code_type", "CSS"),
            "record": 1 if fr else 0,
            "ler": e["ler"] if e["ler"] is not None else -1,
            "lrec": 1 if i in lrec else 0,
            "crec": 1 if i in crec else 0,
            "erec": 1 if i in erec else 0,
            "tier": e["tier"],
            "dlb": e["d_lb"] or 1,
            "circ": 1 if e["d_circ"] is not None else 0,
            # search reach (verify/search_reach.py): a label, never a rank
            "reach": e.get("reach") or "",
            "origin": "literature" if e["origin"] == "baseline" else "submitted",
            "model": e["model"].lower(),
            "date": e["date"],
            "auth": e["authors"] + lb_terms,
        }
        cells_html = (
            f'<td class=star title="{"record: Pareto-best in a computed cell among listed codes (board-relative, not a literature record)" if fr else ""}">'  # noqa: E501
            f"{'&#9733;' if fr else ''}</td>"
            f"<td class=codecell><span class=mono>[[{e['n']},{e['k']},{e['d']}]]</span>"
            + (
                f'<span class=hexwrap title="submitted through the challenge; not a novelty claim">{HEX_MARK_USE}</span>'  # noqa: E501
                if e["origin"] != "baseline"
                else ""
            )
            + novelty
            + (
                (
                    f'<span class=circchip title="circuit tier: verified '
                    f"syndrome-extraction circuits, d_circ&le;{e['d_circ']}"
                    + (
                        f"; {e['sched_depth']} TICK layers per round (deeper is "
                        "worse at equal d_circ: every layer exposes every idle "
                        "data qubit to a fault)"
                        if e.get("sched_depth") is not None
                        else ""
                    )
                    + f"{' + measured logical error rate' if e['has_ler'] else ''}"
                    f'">&#9881;{e["d_circ"]}'
                    + (f" &middot; {e['sched_depth']}/rd" if e.get("sched_depth") is not None else "")
                    + "</span>"
                )
                if e["d_circ"] is not None
                else ""
            )
            + (
                f'<span class=circrec title="circuit record: Pareto-best on (n, k, '
                f"d_circ, w) among the entries that ship a verified circuit tier "
                f"(d_circ&le;{e['d_circ']}); the tier is penalty-only, so this is a "
                "record among committed schedules, independent of the (n, k, d, w) "
                'record star">circuit record</span>'
                if i in crec
                else ""
            )
            + (
                f'<span class=lerchip title="LER record: Pareto-best on (n, k, '
                f"measured logical error rate) at some physical rate it was "
                f"verified at ({e['ler']:.3g}/round at p={e['ler_key'][0]:g}); "
                'independent of the distance record star">LER record</span>'
                if i in lrec
                else ""
            )
            + (
                '<span class=exactrec title="exact record: Pareto-best on (n, k, d, w) among the entries '
                'of tier exact, a solver&rsquo;s verdict included; upper bounds are not compared">exact record</span>'
                if i in erec
                else ""
            )
            + (
                f'<span class="reachchip {e["reach"]}" title="{reach_detail(e)}. '
                + (
                    "A label, never a rank"
                    if e["reach"] == "unreached"
                    else "The weekly sweep&rsquo;s tracking issue has it"
                )
                + f'">{"unreached" if e["reach"] == "unreached" else "lighter found"}</span>'
                if e.get("reach") in ("unreached", "refuted")
                else ""
            )
            + f'</td><td class="typecell col-type" data-label="type">{chips(e)}</td>'
            f'<td class="num col-n" data-label="n">{e["n"]}</td>'
            f'<td class="num col-k" data-label="k">{e["k"]}</td>'
            f'<td class="num col-d" data-label="d">{badge(e["tier"], e.get("d_lb"))} {e["d"]}</td>'
            f'<td class="num m3" data-label="kd&sup2;/n">{e["eff"]}</td>'
            + (
                f'<td class="num m3" data-label="g" title="r = {e["geo_r"]}, {e["geo_rho"]} '
                f"layer{'s' if e['geo_rho'] != 1 else ''}"
                f"{'; 3D layout, g = 2√2kd/(nρr³)' if e['geo_dim'] == 3 else ''}"
                f'{"; inherits the upper-bound distance tier" if e["tier"] != "exact" else ""}">'
                f"{e['geo']:.3g}</td>"
                if e["geo"] is not None
                else '<td class="num m3 m3empty" data-label="g" title="no verified layout; geometric '
                'efficiency undefined (not necessarily an expander code)">&middot;</td>'
            )
            + f'<td class="num m3" data-label="w">{e["w"]}</td>'
            + (
                f'<td class="num col-route" data-label="swaps" '
                f'title="{html.escape(route_tip(e))}">{e["route_total"]}</td>'
                if e["route_total"] is not None
                else '<td class="num col-route" data-label="swaps" title="no verified '
                'layout; routing cost undefined">&middot;</td>'
            )
            + (
                f'<td class="num m3" data-label="X/Z" title="{asym_detail(e)}">{e["asym"]:.3g}</td>'
                if show_asym
                else ""
            )
            + f'<td class="num col-diag" data-label="girth" '
            f'title="{html.escape(girth_cell_title(e))}">'
            f"{e['girth'] if e['girth'] is not None else 'acyclic'}</td>"
            f'<td class="num col-diag" data-label="diam" '
            f'title="{html.escape(ldiam_cell_title(e))}">'
            f"{ldiam_text}</td>"
            + (
                f'<td class="num col-diag" data-label="eras" '
                f'title="{html.escape(ERASURE_TIP)}">'
                f"{e['erasure_fail']:.3g}</td>"
                if e["erasure_fail"] is not None
                else '<td class="num col-diag" data-label="eras" title="not audited">&middot;</td>'
            )
            + f'<td class="auth col-auth" data-label="authors" '
            f'title="{html.escape(e["authors"])}">'
            f"{authors_compact(e['authors_list'])}</td>"
            '<td class=model data-label="model">'
            + (
                f'<span class=modelmark title="{html.escape(e["model"])}">'
                f"{CLAUDE_MARK_USE if e['model'].startswith('Claude') else ''}"
                f"<span class=modelname>{models_compact(e['model'])}</span>"
                f"</span>"
                if e["model"]
                else f'<span class=nomodel title="classical construction, no AI model">{HUMAN_MARK_USE}</span>'
            )
            + "</td>"
            f'<td class=date data-label="date">{html.escape(e["date"]) if e["date"] else "&middot;"}</td>'
        )
        rows.append(({k: str(v) for k, v in attrs.items()}, re.findall(r"<td.*?</td>", cells_html, re.S)))

    def tr(attrs, cells):
        data = " ".join(f'data-{name}="{html.escape(value)}"' for name, value in attrs.items())
        return f'<tr class="{"fr" if attrs["record"] == "1" else ""}" {data}>{"".join(cells)}</tr>'

    # A board of one page is all here. A longer one carries the first page of
    # what the loaded filters show (the frontier, within the loaded weights),
    # which is what a reader sees before touching anything, and the script takes
    # every row from the data file after that.
    inline, shown, lazy = rows, len(rows), ""
    cols_id = hashlib.sha256(" ".join([head, *(rows[0][0] if rows else ())]).encode("utf-8")).hexdigest()[:12]
    if len(rows) > BOARD_PAGE_ROWS:
        wdef = board_weights(entries)[2]
        loaded = records & set(loaded_rows(entries))
        default = [row for i, row in zip(order, rows) if i in loaded]
        inline, shown = default[:BOARD_PAGE_ROWS], len(default)
        lazy = page_data_script("boardrows", board_rows_data(rows, cols_id), page) + (
            f"<noscript><p class=searchhelp>Without JavaScript this table lists the first {len(inline)} "
            f"of the {shown} frontier codes of check weight at most {wdef}, out of {len(rows)} codes on the board. "
            f'<a href="codes/{INDEX_MANIFEST}">Every code, as JSON</a>.</p></noscript>'
        )
    return (
        f"<div class=boardscroll><table class=board id=mainboard data-page={BOARD_PAGE_ROWS} "
        f"data-shown={shown} data-total={len(rows)} data-cols={cols_id}>{cols}{head}"
        f"<tbody>{''.join(tr(*row) for row in inline)}</tbody></table></div>"
        f"<button id=showall class=showall type=button>"
        f"Show all {shown} codes</button>{lazy}"
    )


def board_legend(asym=True):
    """Return the legend above the board table.

    The legend above the board table. asym adds the X/Z column's entry,
    which the stabilizer board (no sides) leaves out.
    """
    return (
        "<div class=legend>"
        "<span class=legbreak><span class=swatch></span>&#9733; "
        "<b>record</b> (shaded rows): Pareto-best on (n, k, d) within at "
        "least one computed cell, among the codes listed here. It is a "
        "board-relative marker, not a claim against the wider literature; "
        "a code the literature beats may still be seeded.</span>"
        '<span><span class="dot ex"></span> certified exact '
        '(<span class="b exact">d =</span>)</span>'
        '<span><span class="dot ac"></span> upper bound '
        '(<span class="b ub">d &le;</span>): a verified logical of that '
        "weight; independent refutation searches found nothing lighter, "
        "but it is not a proof</span>"
        '<span>interval (<span class="b ivl">7 &le; d &le;</span>): the '
        "same upper bound with a proven lower bound under it, from a "
        "partial certificate in certs/ (an ascending ladder of UNSAT "
        "verdicts that did not reach d &minus; 1); the gap is what could "
        "still fall</span>"
        f'<span><span class=hexwrap style="margin-left:0">{HEX_MARK_USE}</span> '
        "submitted through the challenge (not a novelty claim; "
        "unmarked = literature baseline)</span>"
        '<span><span class=novelty style="margin-left:0">known params</span> '
        "parameter set exists in the literature; see provenance notes</span>"
        '<span><span class=lerchip style="margin-left:0">LER record</span> '
        "Pareto-best on (n, k, measured logical error rate) among the "
        "codes verified at the same physical rate; independent of the "
        "(n, k, d, w) record star</span>"
        '<span><span class=circrec style="margin-left:0">circuit record</span> '
        "Pareto-best on (n, k, d_circ, w) among the codes that ship "
        "verified syndrome-extraction circuits (d_circ the lower of the two "
        "bases, at most d); a record among committed schedules, independent "
        "of the record star</span>"
        '<span><span class=exactrec style="margin-left:0">exact record</span> '
        "Pareto-best on (n, k, d, w) among the exact entries alone, "
        "so no upper bound can take the place of an exact distance; a code can "
        "have it without the star. Exact covers every certificate level: a "
        "solver&rsquo;s own verdict (solver-level) counts just as a checked "
        "proof or a formal one does, and each code page says which it has</span>"
        '<span><span class="reachchip unreached" style="margin-left:0">unreached</span> '
        f"{REACH_SENTENCE.split(': ', 1)[1]}</span>"
        "<span class=collegend><b>columns:</b> "
        "<b>n</b> physical qubits &middot; <b>k</b> logical qubits "
        "&middot; <b>d</b> distance (smallest undetectable error"
        + ("" if asym else "; the Pauli weight of the lightest logical operator, a Y factor counting one qubit")
        + ") &middot; <b>kd&sup2;/n</b> operational efficiency (per track) "
        "&middot; <b>g</b> geometric efficiency 4kd&sup2;/(n&rho;&sup2;"
        "r&#8308;), priced by the layout&rsquo;s radius r and layers "
        "&rho; (surface code = 1; 2&radic;2kd/(n&rho;r&sup3;) for a 3D "
        "layout; &middot; = no verified layout) "
        "&middot; <b>w</b> max check weight"
        + ("" if asym else " (qubits a generator acts on, X, Z or Y)")
        + " &middot; <b>swaps</b> (optional) heuristic routing cost: "
        "nearest-neighbor SWAPs per round to connect every check on the "
        "verified layout, an MST lower bound with one lattice step = the "
        "minimum qubit spacing; a diagnostic, never a rank"
        + (
            " &middot; <b>X/Z</b> distance asymmetry max(d_X,d_Z)/min(d_X,d_Z) "
            "(1 = symmetric; hover for the per-side distances and check "
            "weights)"
            if asym
            else ""
        )
        + "</span></div>"
    )


def stabilizer_page(entries):
    """Render the general (non-CSS) stabilizer leaderboard (issue #2131).

    The same headline cards, contributor leaderboard, computed grid, filters,
    and table as the CSS board, over the entries typed code_type "stabilizer"
    only, so the two boards never compare: a contributor's rank here counts
    only their stabilizer codes, and on the CSS board only their CSS ones.
    What differs is stated up front: one Pauli-weight distance, no X/Z sides,
    no circuit tier yet, and no code that is CSS up to a local Clifford.
    """
    # the same ranked cut as the CSS board (issue #8230): the page is called
    # with everything the stabilizer board loaded, and only d >= 2 ranks.
    ranked = ranked_entries(entries)
    records = compute_records(ranked)
    lrec = ler_frontier(ranked)
    crec = circuit_frontier(ranked)
    n_exact = sum(1 for e in ranked if e["tier"] == "exact")
    # g needs a verified layout; the formula and GEO_MIN_D are the CSS
    # board's, computed over the generator supports (geo_score)
    geo_pool = [e for e in ranked if e["geo"] is not None and e["d"] >= GEO_MIN_D]
    best_geo_e = max(geo_pool, key=lambda e: (e["geo"], -e["n"]), default=None)
    P = [
        head(
            "Stabilizer board · QEC Challenge",
            page_properties={"page_type": "leaderboard_stabilizer"},
            path="stabilizer.html",
            description="Verified general (non-CSS) stabilizer codes, ranked on their own QEC Challenge board.",
        )
    ]
    P.append(
        page_hero(
            "Stabilizer board",
            "General (non-CSS) stabilizer codes, verified and ranked apart from "
            'the CSS board. <a href="./">Back to the CSS board.</a>',
            ("./", "CSS board"),
        )
    )
    P.append(PAGE_DATA_JS)
    P.append(MAIN_OPEN)
    if ranked:
        P.append(progress_panel(ranked, best_geo_e))
    P.append(
        "<section class=stabintro>"
        "<p>A general stabilizer code has one binary symplectic check matrix "
        "<span class=mono>S = (A | B)</span>: generator i acts as X on "
        "<span class=mono>A<sub>i</sub></span> and Z on "
        "<span class=mono>B<sub>i</sub></span>, Y where both. A CSS code is "
        "the special case where every row is pure X or pure Z; here every code "
        "has at least one mixed generator, and stays mixed under every "
        "single-qubit Clifford (a code that is CSS up to a Hadamard or an S "
        "on some qubits is rejected in favor of its CSS image, which belongs "
        "on the CSS board). These codes are ranked on their own board because the "
        "quantities the CSS board reads per side have no side here:</p>"
        "<table><tr><th></th><th>CSS board</th><th>this board</th></tr>"
        "<tr><td>checks</td><td class=mono>H_X, H_Z</td>"
        "<td class=mono>S = (A | B), isotropic: A B&#x1D40; + B A&#x1D40; = 0</td></tr>"
        "<tr><td>k</td><td class=mono>n &minus; rank H_X &minus; rank H_Z</td>"
        "<td class=mono>n &minus; rank S</td></tr>"
        "<tr><td>distance</td><td>d = min(d_X, d_Z), one witness per side</td>"
        "<td>one d: the minimum <b>Pauli weight</b> of a nontrivial logical "
        "operator (Y counts once); one Pauli-operator witness</td></tr>"
        "<tr><td>check weight w</td><td>row weight</td>"
        "<td class=mono>|A<sub>i</sub> &cup; B<sub>i</sub>|</td></tr>"
        "<tr><td>kd&sup2;/n, g, tracks</td><td colspan=2>unchanged; the "
        "primary-track cells are computed the same way, but carry the code "
        "type, so a record here is never a record there</td></tr>"
        "<tr><td>certificate</td><td>MILP per side</td>"
        "<td>the certification sweep&rsquo;s tropidist backend, in Pauli "
        "weight at the solver level (research/certs/tropidist_certify.py); "
        "an entry without one stands as d &le;</td></tr>"
        "<tr><td>circuit tier</td><td>memory circuits per basis</td>"
        "<td>not accepted yet: syndrome extraction needs a general "
        "stabilizer-measurement schedule</td></tr>"
        "</table>"
        "<p>Symplectic doubling maps any [[n, k, d]] stabilizer code to a CSS "
        "code [[2n, 2k, d&prime;]] with d &le; d&prime; &le; 2d, so the two "
        "boards are linked; halving that map is how the highest-rate entries "
        "here were built. See the "
        f'<a href="{REPO}/schema/SCHEMA.md">schema</a>, '
        f'<a href="{REPO}/TRACKS.md">tracks</a>, and '
        f'<a href="{REPO}/CONTRIBUTING.md">how to submit</a> a stabilizer '
        "code (bring S, or A and B, as an .npz).</p>"
        "</section>"
    )
    if not ranked:
        P.append(
            "<section class=blk><h3>No stabilizer entries yet</h3>"
            '<div class=kv style="color:var(--mut)">the first verified '
            "general stabilizer code submitted under <code>codes/</code> "
            "opens this board</div></section>"
        )
    else:
        # who set the records before the records themselves, as on the CSS
        # board; the panel ranks this board's contributors only
        P.append(contributors_panel(ranked, stabilizer=True))
        P.append(primary_tracks_grid(ranked, records, code_type="stabilizer"))
        P.append(board_controls(ranked, records))
        P.append("<div class=explorer>")
        P.append(board_legend(asym=False))
        P.append(board_table(ranked, records, lrec, crec, page="stabilizer"))
        P.append("</div>")
        P.append(latest_codes_panel(ranked, records))
    P.append("</main>")
    P.append(page_footer())
    P.append("<div id=tip></div>")
    P.append(f"<script>{JS}</script></body></html>")
    print(f"  stabilizer board: {len(ranked)} ranked entries, {len(records)} records, {n_exact} certified exact")
    return "\n".join(P)
