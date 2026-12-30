"""Shared HTML helpers: site URLs, safe URL and JSON embedding, the page head, badges and Markdown.

Also the author and model formatting, and the hero and footer every page carries.
"""

import hashlib
import html
import json
import re
import urllib.parse

import site_og_image
from site_assets import GH_ICON, HERO_FLOW, MARK, MARK_SPRITE, UF_LOGO

REPO_ROOT = "https://github.com/unitaryfoundation/qldpc-challenge"
REPO = REPO_ROOT + "/blob/main"
# The challenge's authors, in CITATION.cff's order (last name, alphabetical).
# site/test_discovery.py checks the two agree.
AUTHORS = (
    "Ben Castanon",
    "Bradley A. Chase",
    "Matthew Coudron",
    "Farrokh Labib",
    "Changhao Li",
    "Mathys Rennela",
    "Vincent Russo",
    "William J. Zeng",
)
TITLE = "QEC Challenge: a verified leaderboard for quantum LDPC codes"
AUTHOR_LIST = ", ".join(AUTHORS[:-1]) + ", and " + AUTHORS[-1]
CITATION_TEXT = f"{AUTHOR_LIST}. {TITLE}. Unitary Foundation. {REPO_ROOT}"
# Public base URL of the deployed site: share links, canonical URLs, the
# sitemap and the 404 page's base path. site.yml serves docs/ under this custom
# domain (its CNAME); the old github.io project URL redirects here (#10613).
SITE_URL = "https://qecchallenge.com"
SITE_NAME = "QEC Challenge"
# The challenges, with one line each. Every one of their sites shows this block in its footer.
CHALLENGES = (
    ("QEC Challenge", SITE_URL + "/", "Find better quantum error-correcting codes."),
    (
        "Decoder Challenge",
        "https://unitaryfoundation.github.io/decoder-challenge/",
        "Build better decoders for those codes.",
    ),
    (
        "Synthesis Challenge",
        "https://unitaryfoundation.github.io/synthesis-challenge/",
        "Find cheaper fault-tolerant circuits for Hamiltonian evolution.",
    ),
)
SITE_DESCRIPTION = (
    "An open, automatically verified leaderboard for quantum low-density "
    "parity-check (qLDPC) codes: every entry's parameters are machine-checked "
    "and ranked on per-track Pareto frontiers."
)

# Plausible's per-site script URL is public configuration, not a secret.  Keep
# it here (rather than in a CI variable) so local and CI builds produce exactly
# the same committed pages.  The Plausible site ID is the path-qualified
# ``unitaryfoundation.github.io/qldpc-challenge`` project site.
PLAUSIBLE_SCRIPT_SRC = "https://plausible.io/js/pa-BZqEmTRv5VBwv3HYwVpoB.js"

_SAFE_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SAFE_DATA_SCRIPT_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")


def safe_url(value, *, allow_relative=True):
    """Return an attribute-escaped HTTP(S) or local URL, rejecting active schemes and parser-confusing controls.

    Use this for submission-derived destinations; escaping alone does not
    reject active schemes such as ``javascript:``.

    """
    value = str(value)
    if not value or any(ord(c) < 0x20 or ord(c) == 0x7F for c in value):
        raise ValueError(f"unsafe URL: {value!r}")
    if value.startswith("//") or "\\" in value:
        raise ValueError(f"unsafe URL: {value!r}")
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme:
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"unsafe URL scheme: {value!r}")
    elif not allow_relative:
        raise ValueError(f"relative URL not allowed: {value!r}")
    return html.escape(value, quote=True)


def json_for_html(value, **kwargs):
    """Serialize JSON for an HTML raw-text context.

    JSON string escaping alone does not protect a ``<script>`` element because
    the HTML parser recognizes ``</script>`` before JavaScript/JSON parsing.
    Neutralize every HTML-significant character plus JavaScript's historical
    line separators in one shared helper used by every embedded data block.
    """
    encoded = json.dumps(value, **kwargs)
    for char, replacement in (
        ("&", "\\u0026"),
        ("<", "\\u003c"),
        (">", "\\u003e"),
        ("\u2028", "\\u2028"),
        ("\u2029", "\\u2029"),
    ):
        encoded = encoded.replace(char, replacement)
    return encoded


def json_data_script(element_id, value, **kwargs):
    """Return an inert, parseable JSON data element safe against ``</script>``."""
    if not _SAFE_DATA_SCRIPT_ID.fullmatch(element_id):
        raise ValueError(f"unsafe JSON data element id: {element_id!r}")
    payload = json_for_html(value, **kwargs)
    return f'<script id="{element_id}" type="application/json">{payload}</script>'


# A leaderboard's data blocks grow with the board, and a reader who only looks
# at the first screen needs none of them. A block above this many characters is
# served as its own file under docs/data/ and fetched on first use; a smaller
# one stays in the page (issue #9070).
PAGE_DATA_INLINE_MAX = 16_000

# The files the pages rendered so far refer to, {path below docs/: text}.
# build() clears it, renders every page, and writes what the pages registered.
page_data_files = {}


def page_data_script(element_id, value, page):
    """Return a JSON data element for ``pageData(element_id)``, inline or by reference.

    ``page`` names the page ("index", "stabilizer") in the file name, so the two
    boards never share a file. The name is stable and the content hash is a
    query: a page cached from the previous deploy still finds the file, and a
    new page never reads the old one. The hash is in the file too, so a page
    that has been open since an earlier deploy can tell that the file it gets
    is not the one it was built with.
    """
    if not _SAFE_DATA_SCRIPT_ID.fullmatch(element_id) or not _SAFE_SLUG.fullmatch(page):
        raise ValueError(f"unsafe page data name: {page!r}, {element_id!r}")
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if len(text) <= PAGE_DATA_INLINE_MAX:
        return json_data_script(element_id, value)
    version = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    path = f"data/{page}-{element_id}.json"
    page_data_files[path] = f'{{"v":"{version}","data":{text}}}'
    return f'<script id="{element_id}" type="application/json" data-src="{path}?v={version}"></script>'


# The readers of what page_data_script wrote, whichever of the two forms it took.
# Placed before the panels, whose own scripts call them from event handlers.
#
# A page can stay open while the site is deployed again, and the file it then
# fetches is from another build than the page. pageFile(id) promises
# {data, same}: same is false in that case, and the caller must not combine the
# data with anything else the page carries. pageData(id) promises the data
# alone and refuses a file of another build. Each file is fetched at most once
# per page; a failed fetch is forgotten, so the next use tries again.
# pageDataError(err, what) is the sentence a reader gets for either failure.
PAGE_DATA_JS = """<script>
(function(){
 var memo={};
 function updated(){var e=new Error('the site was updated after this page was opened');e.updated=true;return e;}
 window.pageFile=function(id){
  if(memo[id])return memo[id];
  var el=document.getElementById(id);
  memo[id]=new Promise(function(done){
   if(!el)throw new Error('no data element '+id);
   var src=el.dataset.src;
   done(src?fetch(src).then(function(r){
    if(r.status===404)throw updated();
    if(!r.ok)throw new Error(src+': HTTP '+r.status);return r.json();})
    .then(function(f){return {data:f.data,same:f.v===src.split('?v=')[1]};})
    :{data:JSON.parse(el.textContent),same:true});});
  memo[id].catch(function(){delete memo[id];});
  return memo[id];};
 window.pageData=function(id){return pageFile(id).then(function(f){
  if(!f.same)throw updated();return f.data;});};
 window.pageDataError=function(err,what){return err.updated
  ?'the site was updated after this page was opened; reload the page to see '+what
  :what+' did not load; try again';};
})();
</script>"""


def plausible_snippet(custom_properties=None):
    """Plausible's cookie-free tracker plus conservative site-wide options.

    The properties describe public page content, never a visitor.  Encoding the
    options as JSON and escaping ``<`` keeps values safe inside an inline script
    even if a future submission-controlled label contains HTML-like text.
    """
    options = {"outboundLinks": True, "fileDownloads": True}
    if custom_properties:
        options["customProperties"] = custom_properties
    encoded = json_for_html(options, sort_keys=True, separators=(",", ":"))
    return (
        f'<script async src="{html.escape(PLAUSIBLE_SCRIPT_SRC, quote=True)}">'
        "</script><script>"
        "window.plausible=window.plausible||function(){"
        "(plausible.q=plausible.q||[]).push(arguments)},"
        "plausible.init=plausible.init||function(i){plausible.o=i||{}};"
        f"plausible.init({encoded})</script>"
    )


def discovery_meta(title, path, description):
    """Return the description, canonical URL and OpenGraph/Twitter tags (#10613).

    ``path`` is the page's path below SITE_URL ("" for the board). Twitter
    reads the title and description from the og: tags. The image URL carries a
    digest of the picture, so services that cache by URL fetch a changed one.
    """
    image = f"{SITE_URL}/{site_og_image.NAME}?v={site_og_image.version()}"
    url = html.escape(f"{SITE_URL}/{path}", quote=True)
    t = html.escape(title, quote=True)
    dsc = html.escape(description, quote=True)
    return (
        f'<meta name=description content="{dsc}">'
        f'<link rel=canonical href="{url}">'
        f'<meta property=og:type content=website><meta property=og:site_name content="{SITE_NAME}">'
        f'<meta property=og:title content="{t}"><meta property=og:description content="{dsc}">'
        f'<meta property=og:url content="{url}">'
        f'<meta property=og:image content="{image}">'
        f'<meta property=og:image:width content="{site_og_image.WIDTH}">'
        f'<meta property=og:image:height content="{site_og_image.HEIGHT}">'
        f'<meta property=og:image:alt content="{SITE_NAME}: find better quantum LDPC codes">'
        f'<meta name=twitter:card content=summary_large_image><meta name=twitter:image content="{image}">'
    )


# The skip link is the first link of every page (issue #14060); MAIN_OPEN is what
# it jumps to. tabindex=-1 lets the jump move the keyboard focus, not only the view.
SKIP_LINK = '<a class=skip href="#main">Skip to content</a>'
MAIN_OPEN = "<main class=wrap id=main tabindex=-1>"


def head(title, rel="", page_properties=None, path=None, description=None, sprite=True):
    """Return the page head.

    Pass ``path`` (below SITE_URL) to give the page a canonical URL and share
    tags; ``description`` defaults to the site's. ``sprite=False`` leaves out
    the inline marks, for a page that draws its icons from docs/icons.svg.
    """
    return "".join(
        [
            "<!doctype html><html lang=en><head><meta charset=utf-8>",
            '<meta name=viewport content="width=device-width,initial-scale=1">',
            f"<title>{html.escape(title)}</title>",
            discovery_meta(title, path, description or SITE_DESCRIPTION) if path is not None else "",
            f'<link rel=icon type="image/svg+xml" href="{rel}favicon.svg">',
            f'<link rel=stylesheet href="{rel}style.css">',
            plausible_snippet(page_properties),
            f"</head><body>{SKIP_LINK}{MARK_SPRITE if sprite else ''}",
        ]
    )


INDEX_MANIFEST = "_index.json"


def badge(tier, lb=None):
    """Return the distance tier mark that precedes d: d =, lb &le; d &le;, or d &le;.

    ``lb`` is the entry's proven lower bound (``d_lb``); below the witnessed
    d on an upper-bound entry it turns the mark into the interval's left
    half, so the cell reads "7 &le; d &le; 20" (issue #4230).

    """
    if tier == "exact":
        return '<span class="b exact">d =</span>'
    if lb and lb >= 2:
        return (
            f'<span class="b ivl" title="proven lower bound: a solver showed no '
            f"logical lighter than {lb} exists on any side (a partial "
            f"certificate in certs/), while the witness gives the upper "
            f'bound">{lb} &le; d &le;</span>'
        )
    return (
        '<span class="b ub" title="verified upper bound: an explicit '
        "logical of this weight, and independent refutation searches "
        'found nothing lighter">d &le;</span>'
    )


def mathfmt(s):
    """Render the powers in a construction string as superscripts.

    Light typographic math for the construction strings: render Python-style
    (x**3) and caret-style (x^-2) powers as superscripts. Laurent exponents can
    be negative. Variables are left in normal text on purpose (the strings mix
    in prose, so blanket italics would catch letters inside words).
    """
    return re.sub(r"(?:\*\*|\^)(-?\d+)", r"<sup>\1</sup>", html.escape(s))


def md_to_html(md):
    """Render the small Markdown subset allowed in research notes and fieldnotes.

    Render the deliberately small markdown subset allowed in research notes
    and fieldnotes (headings, bold, inline code, fenced code, lists, links,
    paragraphs). Everything is HTML-escaped first, so a note can never inject
    markup; anything outside the subset renders as literal text.
    """
    out, in_code, in_list, para = [], False, False, []

    def flush_para():
        if para:
            out.append("<p>" + " ".join(para) + "</p>")
            para.clear()

    def close_list():
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    def inline(s):
        s = html.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', s)
        return s

    for line in md.splitlines():
        if line.strip().startswith("```"):
            flush_para()
            close_list()
            out.append("<pre>" if not in_code else "</pre>")
            in_code = not in_code
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        m = re.match(r"(#{1,4})\s+(.*)", line)
        if m:
            flush_para()
            close_list()
            lvl = min(len(m.group(1)) + 2, 5)  # note h1 -> page h3
            out.append(f"<h{lvl}>{inline(m.group(2))}</h{lvl}>")
            continue
        if re.match(r"\s*[-*]\s+", line):
            flush_para()
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>" + inline(re.sub(r"\s*[-*]\s+", "", line, count=1)) + "</li>")
            continue
        if not line.strip():
            flush_para()
            close_list()
            continue
        para.append(inline(line.strip()))
    flush_para()
    close_list()
    if in_code:
        out.append("</pre>")
    return "\n".join(out)


def sci_int(v):
    """Return a compact trial-count display in powers of ten.

    Compact trial-count display: exact powers of ten as 10<sup>e</sup>,
    everything else as m×10<sup>e</sup> to two significant figures, small
    numbers verbatim. The budget a witness survived is evidence (issue #611),
    so it is shown, not buried.
    """
    v = int(v)
    if v < 10000:
        return str(v)
    e = len(str(v)) - 1
    m = v / 10**e
    ms = f"{m:.1f}".rstrip("0").rstrip(".")
    if ms == "1":
        return f"10<sup>{e}</sup>"
    return f"{ms}&times;10<sup>{e}</sup>"


def authors_html(lst):
    """Render authors: a GitHub handle as a profile link, anything else as plain text.

    A GitHub handle is written with a leading '@' in the data and rendered as a
    profile link; anything else (a paper-author surname or citation string) is
    plain text. So '@vprusso' links, but 'Kitaev' does not.
    """
    out = []
    for a in lst:
        h = a.strip()
        if h.startswith("@") and re.fullmatch(r"@[A-Za-z0-9-]+", h):
            out.append(f'<a href="https://github.com/{h[1:]}">{h}</a>')
        else:
            out.append(html.escape(h))
    return " and ".join(out)


def authors_compact(lst):
    """Return the board's compact one-line author display.

    Compact author display for the board so every row is one line: GitHub
    handles (short) and single authors render in full; multi-author literature
    collapses to 'Surname et al.'. The full list is on the detail page and in
    the cell's hover title.
    """
    if len(lst) == 1 or all(a.strip().startswith("@") for a in lst):
        return authors_html(lst)
    surname = html.escape(lst[0].split(",")[0].strip())
    return f"{surname} <span class=etal>et al.</span>"


def model_parts(model):
    """Return the individual models behind a display string.

    An ensemble reaches the site either as a JSON list (joined with ', ' by
    _model_str) or, for the older free-text entries, as one string with ' + '
    between the names.
    """
    parts = [p.strip() for p in re.split(r"\s*\+\s*|\s*,\s*", model or "")]
    return [p for p in parts if p]


def models_compact(model):
    """Compact model display for the board, the same bargain authors_compact strikes: one line per row.

    A single model renders in full; an ensemble shows the first name and a
    '+N' badge. The full list is on the detail page and in the cell's hover
    title. Without this an ensemble overruns the fixed column width and paints
    over the date column (issue #407).
    """
    parts = model_parts(model)
    if not parts:
        return ""
    if len(parts) == 1:
        return html.escape(parts[0])
    return f"{html.escape(parts[0])} <span class=etal>+{len(parts) - 1}</span>"


def page_hero(title, lead, board_link):
    """Return the hero banner shared by the two leaderboards.

    The hero banner shared by the two leaderboards: brand, Participate,
    title, lead, and the top navigation. board_link is the (href, label) of
    the other board, first in the nav so the two boards point at each other.
    """
    href, label = board_link
    return (
        "<header class=hero>" + HERO_FLOW + "<div class=wrap>"
        "<div class=brand>"
        "<span class=brandmark>"
        '<a href="https://unitary.foundation" '
        f'aria-label="Unitary Foundation">{UF_LOGO}</a>'
        "</span>"
        '<button class="lbcta herocta" type=button '
        'onclick="(function(){var d=document.getElementById('
        "&quot;participate&quot;);if(d&&d.showModal){d.showModal();"
        "plausible(&quot;Participate Opened&quot;,{props:{location:"
        '&quot;hero&quot;}});}})()">Participate</button>'
        "</div>"
        f"<h1>{title}</h1>"
        f"<p>{lead}</p>"
        "<nav class=topnav>"
        f'<a href="{href}">{label}</a>'
        '<a href="faq.html">FAQ</a>'
        '<a href="research-log.html">Research log</a>'
        '<a href="references.html">References</a>'
        f'<a href="{REPO_ROOT}">{GH_ICON}GitHub</a>'
        "</nav>"
        "</div></header>"
    )


def challenges_block():
    """The footer's list of the three challenges, the same on each of their sites."""
    items = "".join(f'<li><a href="{url}">{name}</a><span>{line}</span></li>' for name, url, line in CHALLENGES)
    return f'<nav class=challenges aria-label="Unitary Foundation challenges"><ul>{items}</ul></nav>'


def cite_block():
    """Return the footer's call to cite the challenge through CITATION.cff."""
    return (
        "<section class=footcite aria-labelledby=cite-h><div class=citebox>"
        "<div class=citetext><h2 id=cite-h>Cite the QEC Challenge</h2>"
        f"<p class=citeref>{html.escape(AUTHOR_LIST)}. <i>{html.escape(TITLE)}</i>. "
        f'Unitary Foundation. <a href="{REPO_ROOT}">{REPO_ROOT.removeprefix("https://")}</a></p>'
        "<p>Give the commit of main or the date you read the board, since it changes "
        "with every merged pull request.</p></div>"
        f'<div class=citeacts><a class=citebtn href="{REPO}/CITATION.cff">Cite with CITATION.cff</a>'
        f'<a href="{REPO}/README.md#citing">How to cite a code</a></div>'
        "</div></section>"
    )


def page_footer():
    return (
        "<footer class=foot>" + cite_block() + "<div class=footmain>"
        "<div class=footbrand><div class=fb>"
        f'<svg width=34 height=34 viewBox="0 0 64 64" aria-hidden="true">{MARK}'
        "</svg><span>QEC Challenge</span></div>"
        "<p>An open, automatically verified leaderboard for quantum "
        "low-density parity-check codes.</p>"
        "<p>Supported by the U.S. Department of Energy, Office of Science "
        "(Office of Advanced Scientific Computing Research), as part of the "
        "Genesis Mission National Science and Technology Challenges under "
        "Award Number DE-SC0026748.</p></div>"
        "<nav class=footlinks>"
        f'<a href="{REPO_ROOT}">{GH_ICON}GitHub</a>'
        f'<a href="{REPO}/CONTRIBUTING.md">Contribute</a>'
        f'<a href="{REPO}/schema/SCHEMA.md">Schema</a>'
        f'<a href="{REPO}/TRACKS.md">Tracks</a>'
        '<a href="./">CSS board</a>'
        '<a href="stabilizer.html">Stabilizer board</a>'
        '<a href="faq.html">FAQ</a>'
        '<a href="research-log.html">Research log</a>'
        '<a href="references.html">References</a>'
        "</nav></div>" + challenges_block() + "<div class=footbar>&copy; 2026 &middot; Built by "
        '<a href="https://unitary.foundation">Unitary Foundation</a> '
        f'&middot; <a href="{REPO}/LICENSE">Apache 2.0</a> '
        "&middot; Cookie-free analytics by "
        '<a href="https://plausible.io">Plausible</a></div></footer>'
    )
