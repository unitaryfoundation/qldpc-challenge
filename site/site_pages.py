"""Secondary pages and discovery files: FAQ, research log, 404, robots.txt, sitemap, llms.txt, JSON-LD."""

import html
import urllib.parse

from site_render import (
    INDEX_MANIFEST,
    MAIN_OPEN,
    REPO,
    REPO_ROOT,
    SITE_DESCRIPTION,
    SITE_NAME,
    SITE_URL,
    authors_html,
    head,
    json_for_html,
    md_to_html,
)
from site_rules import entry_date, latest_date

# Items on one page of the research log.
LOG_PAGE_ITEMS = 50
# Newest items whose note is written into the first page, opened.
LOG_OPEN_ITEMS = 3

# A submission note is part of its code's page, so the log does not carry it a
# second time: opening one fetches that page and lifts the note out of it.
LOG_JS = """<script>
document.addEventListener('toggle',function(e){
 var d=e.target,src=d.dataset&&d.dataset.note;
 if(!src||!d.open||d.dataset.busy)return;
 d.dataset.busy='1';
 var body=d.querySelector('.notebody');
 fetch(src).then(function(r){
  if(!r.ok)throw new Error(src+': HTTP '+r.status);return r.text();
 }).then(function(t){
  var note=new DOMParser().parseFromString(t,'text/html').querySelector('.notebody');
  if(!note)throw new Error(src+': no note');
  body.replaceChildren.apply(body,Array.from(note.childNodes));
 }).catch(function(err){console.error(err);delete d.dataset.busy;});
},true);
</script>"""


def _log_items(entries, fieldnotes):
    """Every submission note and fieldnote, newest first."""
    items = []
    for e in entries:
        if e.get("note_md"):
            items.append(
                {
                    "date": e["date"],
                    "kind": "submission note",
                    "title": f"[[{e['n']},{e['k']},{e['d']}]] — {e['slug']}",
                    "link": f"codes/{e['slug']}.html",
                    "src": f"{REPO}/notes/{e['slug']}.md",
                    "author": e["authors"],
                    "model": e["model"],
                    "md": e["note_md"],
                }
            )
    for fn in fieldnotes:
        items.append(
            {
                "date": fn["date"],
                "kind": "fieldnote",
                "title": fn["title"],
                "link": None,
                "src": f"{REPO}/fieldnotes/{fn['file']}",
                "author": fn["author"],
                "model": fn["model"],
                "md": fn["md"],
            }
        )
    items.sort(key=lambda i: i["date"], reverse=True)
    return items


def _log_item(it, opened):
    """One entry of the log. A closed submission note is a link the script replaces with the note."""
    title = f'<a href="{it["link"]}">{html.escape(it["title"])}</a>' if it["link"] else html.escape(it["title"])
    byline = " &middot; ".join(
        x
        for x in (
            html.escape(it["date"]),
            html.escape(it["kind"]),
            authors_html([a.strip() for a in it["author"].split(",")]) if it["author"] else "",
            html.escape(it["model"]),
        )
        if x
    )
    remote = it["link"] and not opened
    note = (
        f'<p><a href="{it["link"]}">Read this note on the code&rsquo;s page</a></p>' if remote else md_to_html(it["md"])
    )
    attrs = (f' data-note="{it["link"]}"' if remote else "") + (" open" if opened else "")
    return (
        f"<section class=blk><h3>{title}</h3>"
        f'<div class=kv style="color:var(--mut)">{byline}</div>'
        f"<details{attrs}>"
        f"<summary>note</summary>"
        f"<div class=notebody>{note}</div>"
        f'<div class=kv><a href="{it["src"]}">raw markdown</a></div>'
        f"</details></section>"
    )


def _log_name(stem, page):
    return f"{stem}.html" if page == 1 else f"{stem}-{page}.html"


def research_log_pages(entries, fieldnotes):
    """Return the research log as {file name: page}, LOG_PAGE_ITEMS entries to a page.

    The board's shared record of what was tried, what worked, and what is known
    not to work, newest first: every submission note and fieldnote in
    research-log.html, research-log-2.html, ..., and the fieldnotes alone in
    research-log-fieldnotes.html and its pages, since a fieldnote is one item in
    fifty of the full log. No page grows with the board (issue #9070): a
    submission note is fetched from its code's page when it is opened, and a
    fieldnote, which has no page of its own, is carried in full.
    """
    items = _log_items(entries, fieldnotes)
    notes = [it for it in items if it["kind"] == "fieldnote"]
    views = (
        ("research-log", "Research log", f"All {len(items):,}", items),
        ("research-log-fieldnotes", "Research log: fieldnotes", f"Fieldnotes only ({len(notes):,})", notes),
    )
    out = {}
    for stem, heading, _, listed in views:
        last = max(1, -(-len(listed) // LOG_PAGE_ITEMS))
        switch = " &middot; ".join(
            f"<b>{label}</b>" if other == stem else f'<a href="{_log_name(other, 1)}">{label}</a>'
            for other, _, label, _ in views
        )
        for page in range(1, last + 1):
            path = _log_name(stem, page)
            steps = [("&larr; newest", 1, page > 2), ("&larr; newer", page - 1, page > 1)]
            steps += [("older &rarr;", page + 1, page < last), ("oldest &rarr;", last, page < last - 1)]
            links = [f'<a href="{_log_name(stem, to)}">{label}</a>' for label, to, there in steps if there]
            pager = f"<nav class=logpager><span>Page {page} of {last}</span>{''.join(links)}</nav>" if last > 1 else ""
            P = [
                head(
                    f"{heading}{f' (page {page})' if page > 1 else ''} · QEC Challenge",
                    page_properties={"page_type": "research_log"},
                    path=path,
                    description="Field notes and code notes from QEC Challenge searches, newest first.",
                )
            ]
            P.append(MAIN_OPEN)
            P.append('<a class=back href="./">&larr; back to the board</a>')
            P.append(f"<h1>{heading}</h1>")
            P.append(
                "<p class=sub>The search behind the board: every submission ships a "
                "public research note (how the code was found, what was swept, what "
                "collapsed), and negative results land as stand-alone "
                f'<a href="{REPO}/fieldnotes">fieldnotes</a>. Newest first. '
                f'See <a href="{REPO}/notes">notes/</a> for the contract.</p>'
            )
            P.append(f"<p class=sub>{switch}</p>")
            P.append(pager)
            if not listed:
                P.append("<p class=sub>No notes yet.</p>")
            start = (page - 1) * LOG_PAGE_ITEMS
            for i, it in enumerate(listed[start : start + LOG_PAGE_ITEMS], start):
                P.append(_log_item(it, opened=i < LOG_OPEN_ITEMS))
            P.append(pager)
            P.append(f"</main>{LOG_JS}</body></html>")
            out[path] = "\n".join(P)
    return out


FAQ = [
    (
        "What is a qLDPC code?",
        "A quantum low-density parity-check code. As in classical LDPC codes, the "
        "parity checks are sparse: each check involves only a few qubits and each "
        "qubit appears in only a few checks. It is a stabilizer code; on the main "
        "board a CSS one, with two commuting sets of checks, X-type and Z-type, "
        "while general (non-CSS) stabilizer codes rank on their own board. A code is "
        "summarized as [[n,k,d]]: n physical qubits encode k logical qubits, and "
        "the distance d is the lowest weight of an error that can go undetected.",
    ),
    (
        "Where are qLDPC codes useful?",
        "Fault-tolerant quantum computing. The surface code works but spends a "
        "large number of physical qubits per logical qubit. qLDPC codes can encode "
        "more logical qubits at higher distance for the same number of physical "
        "qubits, while keeping the checks sparse and low-weight so syndrome "
        "extraction stays manageable. They are a leading route to lowering the "
        "qubit overhead of error correction.",
    ),
    (
        "Why does this page exist?",
        "To collect qLDPC codes in one place, with every entry's "
        "parameters checked automatically instead of taken on trust. The "
        "literature is scattered; this gathers codes, verifies them, and ranks "
        "them per track on a Pareto frontier, so it is easy to see this board's "
        "frontier and where there is room to do better. The frontier is "
        "board-relative: it reflects the codes seeded and submitted here, not an "
        "exhaustive snapshot of the literature.",
    ),
    (
        "What counts as a better code?",
        "The primary tracks are a computed grid of locality class by check-weight "
        "class. Within each cell, codes rank on a Pareto frontier over (n, k, d, w): "
        "a submission earns a record by beating that cell&rsquo;s frontier with "
        "fewer physical qubits n, more logical qubits k, higher distance d, or lower "
        "check weight. Tighter cells nest into looser ones, so a strong 2D-local "
        "low-weight code also competes on the looser boards. The board holds the "
        "best we know of so you know what to aim past.",
    ),
    (
        "How are a code&rsquo;s tracks decided?",
        "You do not pick them. The verifier computes each code&rsquo;s locality "
        "class (single, bilayer, or unrestricted, derived from the layout) and its "
        "weight class (from the max check weight), so track membership cannot be "
        "gamed by relabeling. The construction family (bivariate bicycle, "
        "generalized bicycle, 2BGA, tile, and so on) is a separate self-declared "
        "tag, used only as a filter and never for ranking, because it cannot be "
        "recovered from the parity-check matrix.",
    ),
    (
        "Why is it hard to find good qLDPC codes?",
        "The checks have to commute (the CSS condition) and stay sparse, which "
        "constrains the construction. You want high k, high d, and low n at the "
        "same time, and those pull against each other. Computing the distance d is "
        "NP-hard, so even measuring how good a candidate is can be expensive. Good "
        "codes tend to come from algebraic constructions (bicycle, product, "
        "lifted) whose parameters are hard to predict, so improving on them is "
        "largely search.",
    ),
    (
        "What does “verified” mean here?",
        "CI runs a verifier on every submission. It recomputes n and k over GF(2), "
        "checks the commutation (the CSS condition, or isotropy of the symplectic "
        "matrix for a general stabilizer code) and the check weights, and confirms the "
        "distance witness is a genuine nontrivial logical operator of the claimed "
        "weight (Pauli weight for a stabilizer code). That certifies the distance as "
        "an upper bound (d &le;) with no "
        "trust required. A code shows d= (certified exact) only when an "
        "independent certificate proves no shorter logical operator exists.",
    ),
    (
        "What do d= and d≤ mean, and how is the distance found?",
        "Distance d is the weight of the lightest nontrivial logical operator. "
        "There are two confidence levels. d&le; (upper bound) means a submission "
        "exhibits an explicit logical operator of that weight, found by a "
        "decoder-based search (BP+OSD random coset, or heuristics like QDistEvol); "
        "the verifier confirms it is a genuine logical, so the distance is at most "
        "that weight. The claim is also refutation-tested: independent searches "
        "(deep randomized information-set and BP+OSD passes at submission time, "
        "plus weekly fresh-seed sweeps of the whole board) try to find something "
        "lighter, which is evidence but not a proof. d= (certified exact) means a "
        "server-side integer program has proven no lighter logical exists. Exact "
        "certification is NP-hard and does not scale, so large codes carry a tight "
        "upper bound while small and moderate codes are certified exact. A d&le; "
        "record is provisional: if the true distance turns out lower, the entry "
        "is corrected. Between the two, an entry can show an interval such as "
        "7 &le; d &le; 20: the certifier asked for a logical of weight at most "
        "W at W = 1, 2, ... and proved none exists up to W = 6 before running "
        "out of time, so d &ge; 7 is a theorem about the code (a partial "
        "certificate in certs/, bound to the entry's matrices by hash) while "
        "d &le; 20 stays the witness. The gap is how much of the claim is "
        "still unproven.",
    ),
    (
        "What does kd&sup2;/n mean, and is bigger always better?",
        "It is an encoding-efficiency ratio: logical qubits times distance squared, "
        "per physical qubit. It comes from the Bravyi-Poulin-Terhal bound, which "
        "says a 2D-local code obeys kd&sup2; &le; O(n), so under a locality or "
        "bounded-check-weight constraint kd&sup2;/n is bounded and measures how "
        "close a code gets to that ceiling (the surface code sits near 1). It is "
        "not a global record to chase: for high-rate codes with k and d both "
        "growing like n, kd&sup2;/n grows like n&sup2; without bound, so a large "
        "code trivially scores higher (the cited large-block codes reach the "
        "hundreds). So kd&sup2;/n is compared within a track, among codes of "
        "comparable size and check weight, not across the whole field. The "
        "headline number is the best among the codes on this board.",
    ),
    (
        "What are girth, trapping sets, and witness diameter?",
        "Diagnostics the verifier computes from data every submission already "
        "carries, shown on code pages and as sortable table columns but never "
        "used for ranking. The girth of a side's Tanner graph (checks of one type "
        "against qubits) is the length of its shortest cycle; longer is friendlier "
        "to belief-propagation decoding. An (a,b) trapping set is a connected set "
        "of a qubits whose error pattern has syndrome weight b; many sets with "
        "small b at small a are what stall iterative decoders, and the board "
        "counts them up to a fixed size under a cost cap. The witness diameter is "
        "the Euclidean spread of each stored distance witness in the verified "
        "layout: how far the exhibited logical operators reach, which governs the "
        "cost of lattice surgery and logical measurement. The witnesses are upper "
        "bounds on the logical weight and are not claimed minimal, so the "
        "diameter bounds the spread of the exhibited logicals only.",
    ),
    (
        "What is the schedule table on a code page?",
        "Diagnostics of the committed syndrome-extraction circuits, computed "
        "when the site is built and never used for ranking. Qubits counts every "
        "qubit the circuit addresses (data, ancilla, and flag). Layers counts the "
        "TICK-delimited parallel gate layers of the whole memory experiment; the "
        "verifier requires each layer to touch no qubit twice, so this is the "
        "gate depth. Layers per round divides the layers between the data "
        "preparation and the final readout by the number of rounds, and the "
        "two-qubit layers and gates per round describe one extraction round: "
        "the two-qubit layers are the schedule depth hardware pays for, the "
        "gates per layer are the mean parallelism. Qubit-layers is qubits times "
        "layers, a spacetime volume. Two circuits with the same d_circ can "
        "differ by a factor of several in all of these.",
    ),
    (
        "What do I get if I find a new code?",
        "Bragging rights, chiefly. Your code lands on the board under your GitHub "
        "handle with a permanent link you can wave around, and if it advances a "
        "track's frontier it earns the record star (&#9733;). This is an open "
        "community leaderboard, so the rewards are accolades, a citable verified "
        "record, and the quiet respect of the few people who know what a good "
        "kd&sup2;/n means. No prize money, sorry.",
    ),
    (
        "How do I submit?",
        "Add one JSON file under <code>codes/</code> following the schema and open "
        "a pull request; CI verifies it automatically. See "
        f'<a href="{REPO}/CONTRIBUTING.md">CONTRIBUTING</a> and '
        f'<a href="{REPO}/schema/SCHEMA.md">the schema</a>.',
    ),
]


def faq_page():
    P = [
        head(
            "FAQ | QEC Challenge",
            rel="",
            page_properties={"page_type": "faq"},
            path="faq.html",
            description="How the QEC Challenge verifies, scores and ranks quantum LDPC codes.",
        )
    ]
    P.append(MAIN_OPEN)
    P.append('<a class=back href="./">&larr; back to the board</a>')
    P.append('<h1 style="margin:.4rem 0 0">FAQ</h1>')
    for q, a in FAQ:
        question = html.escape(html.unescape(q))
        P.append(f"<div class=faq><h3>{question}</h3><p>{a}</p></div>")
    P.append("</main></body></html>")
    return "\n".join(P)


def dataset_jsonld(entries):
    """Return the board page's schema.org Dataset (#10613).

    Name, creator and license follow CITATION.cff and LICENSE; the
    distributions are the exports the build already writes.
    """
    data = {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": "QEC Challenge: a verified leaderboard for quantum LDPC codes",
        "description": SITE_DESCRIPTION,
        "url": f"{SITE_URL}/",
        "sameAs": REPO_ROOT,
        "license": "https://www.apache.org/licenses/LICENSE-2.0",
        "isAccessibleForFree": True,
        "keywords": ["quantum error correction", "qLDPC codes", "leaderboard"],
        "creator": {"@type": "Organization", "name": "Unitary Foundation", "url": "https://unitary.foundation"},
        "publisher": {"@type": "Organization", "name": "Unitary Foundation", "url": "https://unitary.foundation"},
        "distribution": [
            {
                "@type": "DataDownload",
                "name": "Code index",
                "encodingFormat": "application/json",
                "contentUrl": f"{SITE_URL}/codes/{INDEX_MANIFEST}",
            },
            {
                "@type": "DataDownload",
                "name": "Board statistics",
                "encodingFormat": "application/json",
                "contentUrl": f"{SITE_URL}/stats.json",
            },
        ],
    }
    modified = latest_date(entries)
    if modified:
        data["dateModified"] = modified
    return f'<script type="application/ld+json">{json_for_html(data, separators=(",", ":"))}</script>'


# The pages build() writes besides the code pages, as (path, title) for the
# sitemap and llms.txt. "" is the board.
SITE_PAGES = (
    ("", "CSS board"),
    ("stabilizer.html", "Stabilizer board"),
    ("faq.html", "FAQ"),
    ("research-log.html", "Research log (code notes and field notes)"),
    ("research-log-fieldnotes.html", "Research log, field notes only"),
    ("references.html", "References"),
)


def robots_txt():
    return f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n"


def sitemap_xml(entries):
    """Return the sitemap of every page the build emits.

    lastmod is the newest entry date for the site pages and each code's own
    provenance date for its page.
    """
    latest = latest_date(entries)

    def url(path, lastmod):
        loc = html.escape(f"{SITE_URL}/{path}")
        return f"<url><loc>{loc}</loc>" + (f"<lastmod>{lastmod}</lastmod>" if lastmod else "") + "</url>"

    rows = [url(path, latest) for path, _ in SITE_PAGES]
    rows += [url(f"codes/{e['slug']}.html", entry_date(e)) for e in sorted(entries, key=lambda e: e["slug"])]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(rows) + "\n</urlset>\n"
    )


def llms_txt():
    """Return a plain-text map of the site for language-model readers (llmstxt.org)."""
    pages = "\n".join(f"- [{t}]({SITE_URL}/{p})" for p, t in SITE_PAGES)
    return f"""# {SITE_NAME}

> {SITE_DESCRIPTION}

Submissions are pull requests to {REPO_ROOT}; CI runs a trusted verifier on each
one. Codes are ranked by track: a locality class (local-2d-single,
local-2d-bilayer, unrestricted) crossed with a check-weight class (weight-4,
weight-6, weight-8, any weight), with CSS and general stabilizer codes on
separate boards. Within a track the ranking is a Pareto frontier over
(n, k, d, w); kd^2/n is a headline figure, not a global rank. A distance is
either certified exact or a verified upper bound; each code page says which.

## Pages

{pages}
- Code pages: {SITE_URL}/codes/<id>.html, one per entry; the sitemap lists them all.

## Data

- [Code index]({SITE_URL}/codes/{INDEX_MANIFEST}): every code's id, n, k, d, tier, code type and verified gates.
- {SITE_URL}/codes/<id>.json: the verified submission JSON for one code.
- [Board statistics]({SITE_URL}/stats.json): counts and headline figures.
- [Sitemap]({SITE_URL}/sitemap.xml)

## Contributing

- [SUBMIT.md]({REPO}/SUBMIT.md): the rules for submitting a code.
- [TRACKS.md]({REPO}/TRACKS.md): tracks and ranking.
- [schema/SCHEMA.md]({REPO}/schema/SCHEMA.md): the submission format.

## Citing

Cite as "QEC Challenge, Unitary Foundation. {REPO_ROOT}" (see
[CITATION.cff]({REPO}/CITATION.cff) and the "Citing" section of
[README.md]({REPO}/README.md)). The board changes with every merged PR, so pin
the commit of main or the access date; cite one code by its codes/<id>.json
path and commit. Do not cite the challenge as a paper or attach a DOI or version
number. License: Apache-2.0.
"""


def not_found_page():
    """Project-aware GitHub Pages 404, including Plausible's special event."""
    base_path = urllib.parse.urlparse(SITE_URL).path.rstrip("/") + "/"
    P = [head("Page not found · QEC Challenge", rel=base_path, page_properties={"page_type": "not_found"})]
    P.append(
        '<main class=wrap id=main tabindex=-1 style="padding-top:64px">'
        '<div class="mono big">404</div>'
        "<h1>Page not found</h1>"
        "<p>The requested QEC Challenge page does not exist.</p>"
        f'<a class=back href="{base_path}">&larr; back to the board</a>'
        "</main>"
    )
    # A 404 is diagnostic rather than visitor engagement, so it must not turn
    # an otherwise bounced visit into an engaged one.
    P.append('<script>plausible("404",{interactive:false})</script></body></html>')
    return "\n".join(P)
