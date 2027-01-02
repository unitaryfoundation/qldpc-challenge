"""
Generate the static leaderboard site into docs/: an index (per-track Pareto
tables) plus one detail page per code under docs/codes/<slug>.html.

Pure Python, no framework. A code's displayed distance tier is earned, not
self-declared: it shows d= only when a server certificate exists in
certs/<slug>.json (d_exact), the interval d_lb <= d <= d when that file is a
partial certificate (a proven lower bound below the witness, issue #4230),
and otherwise d<= (the witness upper bound the cheap
verifier confirmed). Detail pages expose the actual witness, certificate, and
parity checks so the verification is transparent. The check matrices and the
layout figure are not written into each page a second time: the page's script
draws them from codes/<slug>.json, the verified submission served beside it.
The two boards work the same way: each page carries the first screenfuls of
its table, and docs/data/ holds the rest, fetched on first use (issue #9070).

This module loads the board and writes docs/; the rendering lives in the
site_*.py modules beside it (assets, render, refs, rules, detail, charts,
board, pages).
"""

import argparse
import collections
import csv
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "verify"), os.path.join(ROOT, "site")]
import attribution  # noqa: E402
import ler_receipts as lr  # noqa: E402
import ler_tools as lt  # noqa: E402
import search_reach as sreach  # noqa: E402
import site_fonts  # noqa: E402
import site_og_image  # noqa: E402
import stim  # noqa: E402
from ler_verify import gate_point, points_of  # noqa: E402
from qldpc_verify import board_reports, is_stabilizer  # noqa: E402
from site_assets import CSS, FAVICON, ICONS_SVG, JS  # noqa: E402
from site_board import (  # noqa: E402
    board_controls,
    board_legend,
    board_table,
    contributors_panel,
    latest_codes_panel,
    primary_tracks_grid,
    stabilizer_page,
)
from site_charts import HERO_CAPS, best_eff_at, ler_frontier_panel, progress_panel, record_chart  # noqa: E402
from site_detail import DETAIL_JS, detail_page  # noqa: E402
from site_pages import (  # noqa: E402
    dataset_jsonld,
    faq_page,
    llms_txt,
    not_found_page,
    research_log_pages,
    robots_txt,
    sitemap_xml,
)
from site_refs import REFS, references_page  # noqa: E402
from site_render import (  # noqa: E402
    _SAFE_SLUG,
    INDEX_MANIFEST,
    MAIN_OPEN,
    PAGE_DATA_JS,
    PLAUSIBLE_SCRIPT_SRC,
    REPO_ROOT,
    head,
    page_data_files,
    page_footer,
    page_hero,
)
from site_rules import (  # noqa: E402
    GEO_MIN_D,
    NOVELTY_BUCKETS,
    _erasure_fail,
    _model_str,
    asym_ratio,
    cells_by_key,
    cert_consistent,
    cert_lower_bounds,
    circuit_frontier,
    compute_records,
    derived_cx_gate,
    family_concentration,
    geo_score,
    layout_dimension,
    ler_frontier,
    ler_setting,
    ler_worst,
    ranked_entries,
    reach_fields,
    schedule_depth_label,
    schedule_of_circuit,
    side_tiers,
    verified_gate_kinds,
)

# isort: split
# Kept importable from build for the CLI, research scripts and verify/ tests.
from site_rules import (  # noqa: F401
    FAMILY_LABEL,
    FAMILY_TERM,
    LOCALITY_LABEL,
    WEIGHT_LABEL,
    cells,
    pareto,
    verified_gate_search_terms,
)

DOCS = os.path.join(ROOT, "docs")
CERTS = os.path.join(ROOT, "certs")


def check_analytics_coverage():
    """Fail the build if a generated HTML page omits or duplicates tracking."""
    marker = PLAUSIBLE_SCRIPT_SRC
    failures = []
    for path in glob.glob(os.path.join(DOCS, "**", "*.html"), recursive=True):
        with open(path, encoding="utf-8") as f:
            count = f.read().count(marker)
        if count != 1:
            failures.append(f"{os.path.relpath(path, ROOT)} ({count} snippets)")
    if failures:
        raise RuntimeError("invalid Plausible coverage: " + ", ".join(failures))


def cert_info(slug):
    p = os.path.join(CERTS, slug + ".json")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def provenance_counts(slugs):
    """Bucket counts from research/provenance/derived.json, or None.

    Returns None only when the table is unreadable. An entry the table has not
    been derived against is reported as ``not_derived``, which is honest and
    keeps the split visible; suppressing the block on any drift meant a single
    merged code PR removed the figure until someone with the literature index
    regenerated it.
    """
    path = os.path.join(ROOT, "research", "provenance", "derived.json")
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, ValueError):
        return None
    table = payload.get("entries") or {}
    # A rendered entry the table has not seen is counted as not_derived rather
    # than suppressing the whole split. Dropping the block entirely was worse
    # than it looked: one merged code PR hid the figure indefinitely, because
    # regenerating the table needs an index CI does not have.
    counts = {}
    for slug in slugs:
        bucket = (table.get(slug) or {}).get("bucket", "not_derived")
        counts[bucket] = counts.get(bucket, 0) + 1
    counts["method"] = "isomorphism against the literature index"
    counts["caveat"] = payload.get("caveat")
    return counts


def multisize_table():
    """The multi-size recipe table (research/repro/multisize.json), or {} when absent."""
    path = os.path.join(ROOT, "research", "repro", "multisize.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def board_screen_counts(slugs):
    """Verdict counts from research/provenance/board_screen.json, or None.

    The screen compares each CSS entry with the board's own seeded and
    literature entries by exact fingerprint and Weisfeiler-Leman signature
    (issue #4024). A rendered entry the screen has not seen counts as
    not_screened, for the same reason provenance_counts keeps not_derived.
    """
    path = os.path.join(ROOT, "research", "provenance", "board_screen.json")
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, ValueError):
        return None
    table = payload.get("entries") or {}
    counts = {}
    for slug in slugs:
        verdict = (table.get(slug) or {}).get("verdict", "not_screened")
        counts[verdict] = counts.get(verdict, 0) + 1
    counts["reference_entries"] = (payload.get("reference") or {}).get("total")
    counts["method"] = "fingerprint and Weisfeiler-Leman signature against the board's seeded and literature entries"
    counts["caveat"] = payload.get("caveat")
    return counts


def load_erasure_audit():
    """Return {slug: row dict} from the committed erasure audit CSV, or {}.

    Non-scoring diagnostic (issue #5808): independent-erasure failure rate
    at a fixed rate, read off the committed audit. Missing file or row ->
    no value, rendered as "·".
    """
    path = os.path.join(ROOT, "research", "audits", "erasure.csv")
    if not os.path.isfile(path):
        return {}
    out = {}
    try:
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                slug = row.get("slug")
                if not slug:
                    continue
                out[slug] = row
    except (OSError, ValueError):
        return {}
    return out


def load_search_reach():
    """Return {slug: row} from receipts/search_reach.json, or {} when it is absent or unreadable.

    The weekly sweep's record of the lightest logical CI's own searches found
    on each entry (verify/search_reach.py). Display only: a label, never a rank.
    """
    try:
        return sreach.load(os.path.join(ROOT, sreach.REACH_PATH))["entries"]
    except (OSError, ValueError) as exc:
        print(f"  warning: {sreach.REACH_PATH}: {exc}; no search-reach labels")
        return {}


def load_entries():
    entries = []
    erasure_audit = load_erasure_audit()
    reach_rows = load_search_reach()
    # One memoized structural pass over the board (qldpc_verify.board_reports),
    # shared with the candidate validator and the tests in the same process.
    # Site render: structural checks only, refutation is a CI/cron job.
    # jobs=0: one process per CPU for the entries the memo does not answer,
    # with the serial verdicts. A cold board took 814 s of the deploy's
    # 20 minutes in one process at 7,857 entries (issue #16877).
    for e in board_reports(os.path.join(ROOT, "codes"), jobs=0):
        slug = e["slug"]
        if not _SAFE_SLUG.fullmatch(slug):
            raise ValueError(f"unsafe code filename: {slug!r}")
        if e["size_error"]:
            print(f"  warning: {slug}: {e['size_error']}; skipping")
            continue
        if e["load_error"]:
            raise ValueError(f"{slug}: {e['load_error']}")
        doc, rep = e["doc"], e["report"]
        if not rep["ok"]:
            continue
        # General stabilizer codes (issue #2131) load like CSS ones but rank
        # on their own board: build() splits the list on code_type, so the
        # CSS board never shows or compares against them.
        stab = is_stabilizer(doc)
        earned = rep["earned_distance"].get("d")
        if not earned:
            print(f"  warning: {slug}: no earned distance; skipping board entry")
            continue
        cert = cert_info(slug)
        if cert and cert.get("d_exact") and cert_consistent(cert, doc):
            tier = "exact"
        else:
            if cert and cert.get("d_exact"):
                # cert claims exact but disagrees with the code's current distance
                # (e.g. the code was edited without re-certifying); do not honor it.
                print(
                    f"  warning: {slug}: exact cert disagrees with the code's "
                    f"distance; not labeling it d= (re-run verify/certify.py)"
                )
            tier = "ub"
        n, k, d = doc["n"], doc["k"], earned["value"]
        loc_cls = rep["computed"].get("locality_class", "unrestricted")
        geo, geo_r, geo_rho = geo_score(doc, n, k, d, loc_cls)
        # heuristic routing cost (issue #1847): the verifier's MST lower bound
        # on nearest-neighbor SWAPs per extraction round, for any accepted
        # layout (cap-exceeding ones included). None without a layout.
        route = rep["computed"].get("routing_cost")
        # X/Z asymmetry (issue #1845): presentation of what every submission
        # already carries. Per-side distances and confidence come from the
        # verified distance block; the per-side max check weights are read
        # off the check supports, since the verifier reports only the
        # combined max_check_weight. A stabilizer code has no sides: its one
        # distance is a Pauli weight, so the asymmetry and per-side weights
        # are None and every renderer that shows them is skipped.
        if stab:
            d_x = d_z = w_x = w_z = asym = None
        else:
            d_x, d_z = doc["distance"]["X"]["value"], doc["distance"]["Z"]["value"]
            w_x = max((len(s) for s in doc["checks"]["X"]), default=0)
            w_z = max((len(s) for s in doc["checks"]["Z"]), default=0)
            asym = asym_ratio(d_x, d_z)
        tiers = side_tiers(cert, doc)
        lbs = cert_lower_bounds(cert, doc, slug)
        # verifier diagnostics (issue #1844): girth per side, weight profiles,
        # bounded trapping-set counts, and, with a layout, the support diameter
        # of each stored witness. Displayed and sortable, never ranked.
        diag = rep["computed"].get("diagnostics") or {}
        girths = [g for g in (diag.get("tanner_girth") or {}).values() if isinstance(g, int)]
        ldiams = list((diag.get("logical_diameter") or {}).values())
        raw_model = doc["provenance"].get("model", "")
        provenance_harness = doc["provenance"].get("harness", "") or attribution.model_harness_hint(raw_model) or ""
        entry = {
            "slug": slug,
            "name": doc["name"],
            "n": n,
            "k": k,
            "d": d,
            "code_type": doc.get("code_type", "CSS"),
            "eff": float(f"{k * d * d / n:.6g}"),
            "tier": tier,
            "d_X": d_x,
            "d_Z": d_z,
            "tier_X": tiers.get("X"),
            "tier_Z": tiers.get("Z"),
            "tier_P": tiers.get("P"),
            # proven lower bounds (issue #4230): d itself on the exact tier,
            # a partial certificate's d_lower below it, else None
            "d_lb": lbs["d"],
            "lb_X": lbs["X"],
            "lb_Z": lbs["Z"],
            "lb_P": lbs["P"],
            "asym": asym,
            "w_X": w_x,
            "w_Z": w_z,
            "geo": round(geo, 4) if geo is not None else None,
            "geo_r": round(geo_r, 4) if geo_r is not None else None,
            "geo_rho": geo_rho,
            "route_total": route["total_swaps"] if route else None,
            "route_max": route["max_swaps_per_check"] if route else None,
            "route_step": route["lattice_step"] if route else None,
            # layout dimension (issue #1849): 2 or 3, None without a layout;
            # the verifier's layout diagnostics travel with it for the page.
            "geo_dim": layout_dimension(doc) if geo is not None else None,
            "layout": rep["computed"].get("locality"),
            "w": rep["computed"].get("max_check_weight"),
            "family": doc.get("family", "other"),
            "locality_class": loc_cls,
            "weight_class": rep["computed"].get("weight_class", "weight-9plus"),
            "origin": doc["provenance"].get("origin", "submission"),
            "novelty": doc["provenance"].get("novelty", "unknown"),
            # a declared block-Clifford image of another entry (issue #2802):
            # same n, k and code space as the parent, d bought with w
            "relabel_of": doc["provenance"].get("clifford_relabel_of"),
            "relabel_m": doc["provenance"].get("clifford_block_size"),
            "authors": ", ".join(doc["provenance"]["authors"]),
            "authors_list": doc["provenance"]["authors"],
            # layout credit (issue #648): who retrofitted the layout, when the
            # layout was contributed by someone other than the code's authors
            # (the #643 binding). None for self-laid-out and layout-less codes.
            "layout_cb": (doc.get("locality") or {}).get("contributed_by"),
            "model": _model_str(raw_model),
            "harness": provenance_harness,
            "date": doc["provenance"].get("date", ""),
            "construction": doc["provenance"].get("construction", ""),
            "note_md": load_note(slug),
            # circuit tier (issue #505): min d_circ when the entry ships
            # verified memory circuits, plus whether a measured rate exists.
            "d_circ": (
                min(v["value"] for v in (doc.get("circuit", {}).get("d_circ") or {}).values())
                if doc.get("circuit")
                else None
            ),
            "has_ler": bool((doc.get("circuit") or {}).get("ler")),
            # schedule diagnostics (issue #5807): depth, width, and
            # parallelism of the committed circuits, for the code page.
            "sched": schedule_diagnostics(doc, slug),
            "sched_depth": schedule_depth_label(schedule_diagnostics(doc, slug)),
            # measured logical error rate: the worse of the two
            # per-round side rates, the same worst-side convention as d =
            # min(d_X, d_Z). The schema pins p and the decoder, so the number
            # is comparable across entries; ler_key carries both anyway so
            # the frontier only ever compares like with like.
            "ler": ler_worst(doc),
            "ler_key": ler_setting(doc),
            # every measured point with its verification status (issue
            # #1278): the highest-rate point verified at PR time, the rest
            # by the weekly post-merge receipt under receipts/ler/
            "ler_points": ler_points(doc, slug),
            "ler_by_p": ler_by_p(doc, slug),
            "ler_by_pd": ler_by_pd(doc, slug),
            # transversal gates (issue #1850): the verifier's per-gate results,
            # listed on the code page and never ranked.
            "gates": rep["computed"].get("transversal_gates") or [],
            # modular layout (issue #1846): the verifier's module diagnostics
            # when the layout assigns every qubit to a module; a Layer-3 flag
            # plus numbers, never a track axis or a score input.
            "modular": bool(rep["computed"].get("flags", {}).get("modular")),
            "modules": rep["computed"].get("modules"),
            "diag": diag,
            # the shorter girth of the two sides (None when both are acyclic)
            # and the larger witness diameter (None without a layout): the
            # sortable one-number summaries of the table columns
            "girth": min(girths) if girths else None,
            "ldiam": max(ldiams) if ldiams else None,
            # non-scoring erasure failure rate at p=0.1 from the committed
            # audit (issue #5808); None when the entry is not audited
            "erasure_fail": _erasure_fail(erasure_audit.get(slug)),
            # whether CI's own searches ever came down to the claimed d
            # (verify/search_reach.py): reached, unreached, refuted or None.
            # A certified distance is not labelled.
            **reach_fields(reach_rows.get(slug), doc, tier),
            "doc": doc,
            "cert": cert,
        }
        # A block-to-block CX is a logical gate of every CSS code with a
        # declared, verified logical basis, and with the identity pairing its
        # action is fixed by k; the board derives and shows it rather than
        # storing it (issue #11597). A stored CX claim, if any, already came
        # from the verifier above.
        cx = derived_cx_gate(entry, rep)
        if cx is not None:
            entry["gates"] = [*(entry.get("gates") or []), cx]
        entries.append(entry)
    return entries


def codes_index(entries):
    """Return the download manifest for the board (issue #556).

    Every code's ID with its parameters, so the JSON served at
    codes/<id>.json can be found and fetched programmatically. The ID is the
    slug: the codes/ filename stem, unique on the board and validated against
    _SAFE_SLUG.
    """
    return {
        "codes": [
            {
                "id": e["slug"],
                "n": e["n"],
                "k": e["k"],
                "d": e["d"],
                "tier": e["tier"],
                "code_type": e["code_type"],
                "gates": verified_gate_kinds(e),
            }
            for e in sorted(entries, key=lambda e: (e["n"], e["k"], e["d"], e["slug"]))
        ]
    }


def write_generated(files, pattern):
    """Write {path below docs/: text}, and remove any other file that matches the pattern.

    For outputs whose number depends on the board, so a smaller board leaves
    no page or data file of a larger one behind.
    """
    for old in glob.glob(os.path.join(DOCS, pattern)):
        if os.path.relpath(old, DOCS).replace(os.sep, "/") not in files:
            os.remove(old)
    for path, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(DOCS, path)), exist_ok=True)
        with open(os.path.join(DOCS, path), "w", encoding="utf-8") as f:
            f.write(text)


def write_code_artifacts(entries):
    """Write the per-code detail pages and the download artifacts (#556).

    Each code's verified submission JSON is served at codes/<id>.json,
    addressed by its ID, plus the _index manifest. Orphan files left behind
    when a code is removed are pruned. The manifest stem starts with an
    underscore so _SAFE_SLUG can never match it: a code can never collide
    with the manifest, and "index" stays available as a code ID.
    """
    os.makedirs(os.path.join(DOCS, "codes"), exist_ok=True)
    slugs = {e["slug"] for e in entries}
    # Read once, not once per page; json.dumps encodes in C where json.dump
    # streams through the pure-Python encoder, a third of the build.
    recipes = multisize_table().get("entries") or {}
    for e in entries:
        with open(os.path.join(DOCS, "codes", e["slug"] + ".html"), "w", encoding="utf-8") as f:
            f.write(detail_page(e, recipes.get(e["slug"])))
        with open(os.path.join(DOCS, "codes", e["slug"] + ".json"), "w", encoding="utf-8") as f:
            f.write(json.dumps(e["doc"], separators=(",", ":")) + "\n")
    with open(os.path.join(DOCS, "codes", INDEX_MANIFEST), "w", encoding="utf-8") as f:
        f.write(json.dumps(codes_index(entries), separators=(",", ":")))
    for f in glob.glob(os.path.join(DOCS, "codes", "*")):
        stem, ext = os.path.splitext(os.path.basename(f))
        if ext not in (".html", ".json") or stem == INDEX_MANIFEST[: -len(".json")]:
            continue
        if stem not in slugs:
            os.remove(f)


def schedule_diagnostics(doc, slug):
    """{side: schedule_of_circuit(...)} over the committed memory circuits of
    an entry with a circuit block; a side whose file is missing or does not
    parse is left out (the verifier, not the site, judges the files).
    """
    circ = doc.get("circuit") or {}
    if not circ:
        return {}
    out = {}
    for side in ("X", "Z"):
        path = os.path.join(ROOT, "circuits", slug, f"memory_{side.lower()}.stim")
        try:
            circuit = stim.Circuit.from_file(path)
        except (OSError, ValueError):
            continue
        out[side] = schedule_of_circuit(circuit, circ.get("rounds"))
    return out


def ler_points(doc, slug):
    """{side: [point + status]} for the entry page. Status is "gate" for the
    highest-rate point (verified at PR time), else the weekly receipt's
    verdict for the point ("verified", "failed", "unverifiable") or
    "pending" when no current receipt covers it.
    """
    ler = (doc.get("circuit") or {}).get("ler")
    if not ler:
        return {}
    cdir = os.path.join(ROOT, "circuits", slug)
    receipt = lr.load_receipt(ROOT, slug)
    digest = lr.claim_digest(doc, cdir) if receipt else None
    out = {}
    order = {d: i for i, d in enumerate(lt.DECODERS)}
    for s in ("X", "Z"):
        pts = points_of(ler.get(s)) or []
        decoders = {q.get("decoder", lt.DECODER_ID) for q in pts}
        gates = {d: gate_point(pts, d) for d in decoders}
        rows = []
        for q in sorted(pts, key=lambda q: (order.get(q.get("decoder"), 99), -q["p"])):
            dec = q.get("decoder", lt.DECODER_ID)
            if q is gates.get(dec):
                status = "gate"
            else:
                status = lr.point_status(receipt, digest, s, q["p"], dec)
            rec = (
                ((receipt or {}).get("points") or {}).get(s, {}).get(lt.point_key(q["p"], dec))
                if status not in ("gate", "pending")
                else None
            )
            rows.append(
                dict(q, decoder=dec, status=status, receipt=rec, measured_at=(receipt or {}).get("measured_at"))
            )
        out[s] = rows
    return out


def ler_by_pd(doc, slug):
    """{decoder: {p: worse-side per-round rate}} over the rates at which BOTH
    bases have a verified point (gate-verified or receipt-verified) under that
    decoder; the per-decoder frontiers are computed from this, and a decoder's
    curve is never set beside another's (issue #5804).
    """
    pts = ler_points(doc, slug)
    if not pts:
        return {}
    out = {}
    pairs = sorted({(q["decoder"], q["p"]) for rows in pts.values() for q in rows}, key=lambda t: (t[0], -t[1]))
    for dec, p in pairs:
        vals = []
        for s in ("X", "Z"):
            q = next((q for q in pts.get(s, []) if q["p"] == p and q["decoder"] == dec), None)
            if q and q["status"] in ("gate", "verified"):
                vals.append(q["ler_per_round"])
        if len(vals) == 2:
            out.setdefault(dec, {})[p] = max(vals)
    return out


def ler_by_p(doc, slug):
    """{p: worse-side per-round rate} under the reference decoder, the curve
    the headline rate and the LER record read; see ler_by_pd for the rest.
    """
    return dict(ler_by_pd(doc, slug).get(lt.DECODER_ID, {}))


NOTE_CAP = 10 * 1024


def load_note(slug):
    """The research note staged beside a submission: notes/<slug>.md.
    Absent file -> None (notes are requested, not yet mandatory).
    """
    p = os.path.join(ROOT, "notes", slug + ".md")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        md = f.read()
    if len(md.encode()) > NOTE_CAP:
        print(f"  warning: notes/{slug}.md exceeds {NOTE_CAP} bytes; truncating on render")
        md = md.encode()[:NOTE_CAP].decode(errors="ignore")
    return md


def load_fieldnotes():
    """fieldnotes/*.md with a minimal front-matter block (title/date/author/
    model/topics). Malformed front matter degrades to filename-derived
    metadata rather than failing the build.
    """
    notes = []
    for p in sorted(glob.glob(os.path.join(ROOT, "fieldnotes", "*.md"))):
        base = os.path.basename(p)
        if base.upper() == "README.MD":
            continue
        with open(p, encoding="utf-8") as f:
            raw = f.read()
        meta = {"title": os.path.splitext(base)[0], "date": "", "author": "", "model": "", "topics": ""}
        body = raw
        m = re.match(r"\s*---\n(.*?)\n---\n(.*)", raw, re.S)
        if m:
            body = m.group(2)
            for line in m.group(1).splitlines():
                kv = re.match(r"(\w+)\s*:\s*(.*)", line)
                if kv and kv.group(1) in meta:
                    meta[kv.group(1)] = kv.group(2).strip().strip('"')
        if not meta["date"]:
            dm = re.match(r"(\d{4}-\d{2}-\d{2})", base)
            meta["date"] = dm.group(1) if dm else ""
        notes.append({**meta, "file": base, "md": body})
    return notes


def build(fonts=False):
    page_data_files.clear()
    all_entries = load_entries()
    # two boards (issue #2131): CSS entries make the main board exactly as
    # before; general stabilizer entries make stabilizer.html. Every panel on
    # the main page sees CSS entries only, so nothing there compares across
    # the boards; the code pages, downloads, references, and research log
    # cover both.
    entries = [e for e in all_entries if e["code_type"] == "CSS"]
    stab_entries = [e for e in all_entries if e["code_type"] == "stabilizer"]
    # one ranked cut per board (issue #8230): everything below that ranks,
    # stars, or counts cells reads the ranked lists; the unfiltered lists
    # still feed the code pages, references, research log, and downloads.
    ranked = ranked_entries(entries)
    ranked_stab = ranked_entries(stab_entries)
    n_exact = sum(1 for e in ranked if e["tier"] == "exact")
    best_eff = max((e["eff"] for e in ranked), default=0)
    geo_pool = [e for e in ranked if e["geo"] is not None and e["d"] >= GEO_MIN_D]
    best_geo_e = max(geo_pool, key=lambda e: (e["geo"], -e["n"]), default=None)
    records = compute_records(ranked)
    lrec = ler_frontier(ranked)
    crec = circuit_frontier(ranked)

    P = [
        head(
            "QEC Challenge: verified quantum LDPC code leaderboard",
            page_properties={"page_type": "leaderboard"},
            path="",
        )
    ]
    P.append(dataset_jsonld(all_entries))
    P.append(page_hero("QEC Challenge", "Find better quantum LDPC codes.", ("stabilizer.html", "Stabilizer board")))
    P.append(PAGE_DATA_JS)
    P.append(MAIN_OPEN)
    P.append(progress_panel(ranked, best_geo_e))
    # plain-sight definitions of the two headline scores (issue #276 review:
    # tooltips are invisible on mobile and undiscoverable in general)
    P.append(
        "<section class=scoredefs>"
        "<div class=sdef><div class=sdefhead>"
        "<span class=sdeftitle>Operational efficiency</span>"
        '<span class="mono sdefformula">kd&sup2;/n</span></div>'
        "<p class=sdefbody>The Bravyi&ndash;Poulin&ndash;Terhal ratio, "
        "normalized so the surface code sits at 1. Bounded for 2D-local and "
        "bounded-weight codes; grows with n for high-rate codes, so it is "
        "compared within tracks, not as a global record.</p></div>"
        "<div class=sdef><div class=sdefhead>"
        "<span class=sdeftitle>Geometric efficiency</span>"
        '<span class="mono sdefformula">g = 4kd&sup2;/(n&rho;&sup2;r&#8308;)</span>'
        "</div>"
        "<p class=sdefbody>The same ratio priced by the layout the code ships "
        "with, normalized so the planar surface code scores exactly 1. Computed "
        "only for codes with a verifier-accepted layout; an upper-bound distance "
        f"makes g an upper bound, and the headline requires d &ge; {GEO_MIN_D}. "
        "A 3D layout is priced by the D = 3 form of the bound, "
        "g = 2&radic;2kd/(n&rho;r&sup3;), with kd = n at r = &radic;2 scoring 1."
        "</p></div>"
        "<div class=sgloss><b>n</b> physical qubits &middot; "
        "<b>k</b> logical qubits &middot; <b>d</b> code distance (smallest "
        "undetectable error) &middot; <b>w</b> max check weight &middot; "
        "<b>X/Z</b> distance asymmetry max(d_X,d_Z)/min(d_X,d_Z), 1 = "
        "symmetric &middot; "
        "<b>r</b> interaction radius: the largest check diameter in the "
        "layout, in units of the minimum qubit spacing &middot; "
        "<b>&rho;</b> qubit layers per site (2 = flip-chip bilayer; charged "
        "as &rho;&sup2; so stacking must earn its density)</div>"
        "</section>"
    )
    P.append(record_chart(ranked))
    # the leaderboard follows the record chart: the chart shows
    # the records climbing, the leaderboard shows who set them
    P.append(contributors_panel(ranked))
    P.append(primary_tracks_grid(ranked, records))
    # the other board, right after the primary tracks it is the counterpart
    # of and above the two CSS-only rankings it is kept apart from. It used
    # to follow the LER frontier, which on a phone is a screenful or more
    # (issue #3931).
    ns = len(ranked_stab)
    P.append(
        "<div class=xboard>"
        f"<span><b>General (non-CSS) stabilizer codes</b> rank on their own "
        f"board: {ns} verified code{'s' if ns != 1 else ''}, one "
        "Pauli-weight distance each, never compared against the CSS "
        "entries below.</span>"
        '<a class=lbcta href="stabilizer.html">Stabilizer board &rarr;</a>'
        "</div>"
    )
    # the LER frontier directly above the table whose rows carry its chip
    P.append(ler_frontier_panel(ranked, lrec))
    P.append(board_controls(ranked, records))
    P.append("<div class=explorer>")
    P.append(board_legend(asym=True))
    P.append(board_table(ranked, records, lrec, crec))
    P.append("</div>")  # close explorer (the legend+table column)
    # the three steps follow the board: 'climb the board' should be read after
    # the board has been seen, not before
    P.append(
        "<div class=how>"
        f'<a class=card href="{REPO_ROOT}/blob/main/CONTRIBUTING.md">'
        "<span class=n>1</span><h3>Build a code</h3>"
        "<p>A CSS qLDPC code, written as one JSON file with its parity "
        "checks and a distance witness; a general stabilizer code brings "
        "its symplectic matrix instead. <span class=arrow>&rarr;</span></p>"
        "</a>"
        f'<a class=card href="{REPO_ROOT}/pulls">'
        "<span class=n>2</span><h3>Open a PR</h3>"
        "<p>Add it under <code>codes/</code>. CI runs the verifier on "
        "every submission automatically. <span class=arrow>&rarr;</span></p>"
        "</a>"
        '<a class=card href="#board">'
        "<span class=n>3</span><h3>Climb the board</h3>"
        "<p>If it advances a track&rsquo;s frontier it is highlighted. "
        "Click any row for the witness, certificate, and checks. "
        "<span class=arrow>&rarr;</span></p>"
        "</a></div>"
    )
    # the newest submissions close the page: a liveness signal,
    # lower priority than every ranking above it
    P.append(latest_codes_panel(ranked, records))
    P.append("</main>")  # close the main content wrap; footer is full-width
    P.append(page_footer())
    P.append("<div id=tip></div>")
    P.append(f"<script>{JS}</script></body></html>")

    os.makedirs(os.path.join(DOCS, "codes"), exist_ok=True)
    # serve the raw static files on GitHub Pages without Jekyll processing
    open(os.path.join(DOCS, ".nojekyll"), "w", encoding="utf-8").close()
    with open(os.path.join(DOCS, "index.html"), "w", encoding="utf-8") as f:
        f.write("\n".join(P))
    with open(os.path.join(DOCS, "stabilizer.html"), "w", encoding="utf-8") as f:
        f.write(stabilizer_page(ranked_stab))
    with open(os.path.join(DOCS, "favicon.svg"), "w", encoding="utf-8") as f:
        f.write(FAVICON)
    with open(os.path.join(DOCS, "icons.svg"), "w", encoding="utf-8") as f:
        f.write(ICONS_SVG)
    with open(os.path.join(DOCS, "style.css"), "w", encoding="utf-8") as f:
        f.write((site_fonts.font_css() if fonts else "") + CSS)
    if fonts:
        site_fonts.write_fonts(DOCS)
    with open(os.path.join(DOCS, site_og_image.NAME), "wb") as f:
        f.write(site_og_image.card())
    with open(os.path.join(DOCS, "detail.js"), "w", encoding="utf-8") as f:
        f.write(DETAIL_JS)
    with open(os.path.join(DOCS, "references.html"), "w", encoding="utf-8") as f:
        f.write(references_page(all_entries))
    with open(os.path.join(DOCS, "faq.html"), "w", encoding="utf-8") as f:
        f.write(faq_page())
    write_generated(research_log_pages(all_entries, load_fieldnotes()), "research-log*.html")
    write_generated(page_data_files, "data/*.json")
    with open(os.path.join(DOCS, "404.html"), "w", encoding="utf-8") as f:
        f.write(not_found_page())
    write_code_artifacts(all_entries)
    check_analytics_coverage()
    for name, text in (
        ("robots.txt", robots_txt()),
        ("sitemap.xml", sitemap_xml(all_entries)),
        ("llms.txt", llms_txt()),
    ):
        with open(os.path.join(DOCS, name), "w", encoding="utf-8") as f:
            f.write(text)

    # machine-readable stats; the README badges (shields.io dynamic JSON) read
    # this file from the live site, so there is no committed badge image to fall
    # out of sync. Every figure describes the board, so every figure reads the
    # ranked sets (issue #8230): the d = 1 entries have pages here but no
    # ranked row, so they are not in the counts the board publishes.
    n_cells = len(cells_by_key(ranked))
    # best_kd2_over_n stays for the README badge; the capped bests are the
    # numbers the headline cards show.
    # verified_codes counts both boards; the per-board split follows. The
    # bests and cells are the CSS board's, as the badges have always read.
    stats = {
        "verified_codes": len(ranked) + len(ranked_stab),
        "css_codes": len(ranked),
        "stabilizer_codes": len(ranked_stab),
        "certified_exact": n_exact,
        "tracks": n_cells,
        "best_kd2_over_n": best_eff,
        "best_geometric_efficiency": best_geo_e["geo"] if best_geo_e else None,
    }
    # Where the entries came from, computed by isomorphism against the
    # literature index rather than read off a submitter's label (#1279).
    # Absent when the table has not been regenerated for this board, because
    # a stale split is worse than none. These buckets count ranked entries,
    # so they sit below derived.json's row totals (its table covers every
    # codes/ file, including the d = 1 provenance entries that are not
    # ranked) until the top-up accounts for the filter (issue #8230).
    prov = provenance_counts({e["slug"] for e in ranked})
    if prov:
        stats["provenance"] = prov
    # How much of the board anyone has cleared against the literature (issue
    # #4024). Audited means known_parameters or new_parameters; the latter is
    # a submitter or reviewer claim, not a verifier-proved fact. Over both
    # boards, like verified_codes.
    nov = collections.Counter((e.get("novelty") or "unknown") for e in ranked + ranked_stab)
    stats["novelty"] = {b: nov.get(b, 0) for b in NOVELTY_BUCKETS}
    stats["novelty_audited"] = len(ranked) + len(ranked_stab) - stats["novelty"]["unknown"]
    screen = board_screen_counts({e["slug"] for e in ranked})
    if screen:
        stats["board_screen"] = screen
    # The frontier's shape by declared family (issue #4025): per cell and
    # global shares and HHI, with the declared-versus-computed caveat inside.
    stats["family_concentration"] = family_concentration(ranked + ranked_stab)
    for cap in HERO_CAPS:
        be = best_eff_at(ranked, cap)
        stats[f"best_kd2_over_n_w{cap}"] = be["eff"] if be else None
    with open(os.path.join(DOCS, "stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    print(
        f"wrote docs/index.html ({len(ranked)} CSS codes) + "
        f"docs/stabilizer.html ({len(ranked_stab)} stabilizer codes) + "
        f"{len(all_entries)} detail pages + "
        f"references.html ({len(REFS)} refs), "
        f"{n_cells} primary-track cells, {n_exact} certified exact"
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Build the site into docs/.")
    ap.add_argument(
        "--fonts",
        action="store_true",
        help="download the pinned web fonts and serve them with the pages, as the deploy does; "
        "without it the pages use system fonts and the build needs no network",
    )
    build(fonts=ap.parse_args().fonts)
