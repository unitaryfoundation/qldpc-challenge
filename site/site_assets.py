"""Static assets of the site: the palette, the inline SVG marks and icons, and the shared CSS and JS."""

import re

# Palette (single source of truth; the CSS :root and the inline SVGs all draw
# from these). Adopts the Unitary Foundation brand: deep purple as the readable
# primary accent, signature bright yellow as the highlight (records, hero glow,
# logo node), near-black surfaces. Green is kept as the functional tier
# signal (certified exact) for chart and badge legibility.
ACCENT = "#36006c"  # UF deep purple (links, accents, stars) — reads on white
HILITE = "#ffff00"  # UF signature yellow (highlight node, hero glow, records)
EXACT = "#059669"  # certified-exact green, on light backgrounds
GREEN_BRIGHT = HILITE  # marks on the dark surface (logo highlight) — now yellow
DARK = "#111111"  # near-black surface: hero background + logo/UI tiles

# Logo mark: a six-node cyclic graph (the node-and-edge structure associated
# with qLDPC / Tanner graphs) on a dark tile, one node highlighted. Used for
# the favicon, hero, and footer. All attributes quoted so it is valid as a
# standalone SVG file (parsed as XML) and inline in HTML.
MARK = f"""\
<rect x="1" y="1" width="62" height="62" rx="14" fill="{DARK}" \
stroke="rgba(255,255,255,0.16)" stroke-width="1.5"/>
<g stroke="#ffffff" stroke-width="4" stroke-linecap="round" opacity="0.9">
<line x1="32" y1="14" x2="16" y2="23"/><line x1="16" y1="23" x2="16" y2="41"/>
<line x1="16" y1="41" x2="32" y2="50"/><line x1="32" y1="50" x2="48" y2="41"/>
<line x1="48" y1="41" x2="48" y2="23"/><line x1="48" y1="23" x2="32" y2="14"/></g>
<g fill="#ffffff"><circle cx="16" cy="23" r="5"/><circle cx="16" cy="41" r="5"/>
<circle cx="32" cy="50" r="5"/><circle cx="48" cy="41" r="5"/>
<circle cx="48" cy="23" r="5"/></g>
<circle cx="32" cy="14" r="5.5" fill="{GREEN_BRIGHT}"/>"""

FAVICON = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">' + MARK + "</svg>"

# Decorative flow-line layer for the hero background, drifting trails along smooth
# ribbons (opt-in via ?bg=1; CSS animates dashoffset, off under reduced-motion).
HERO_FLOW = (
    '<svg class=heroflow viewBox="0 0 1200 360" '
    'preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
    '<path d="M-60,90 C250,20 450,260 760,150 S1160,40 1300,120"/>'
    '<path d="M-60,205 C200,300 500,80 790,225 S1110,265 1300,180"/>'
    '<path d="M-60,300 C300,180 520,360 820,255 S1130,120 1300,300"/>'
    '<path d="M-60,40 C220,140 480,-20 760,90 S1090,180 1300,50"/>'
    '<path d="M-60,260 C280,360 540,200 800,320 S1190,220 1300,260"/>'
    "</svg>"
)

# The Unitary Foundation wordmark (yellow notched block + black lettering), used
# in the hero to co-brand the challenge as a UF project. Sized via CSS (.uflogo);
# the black text reads on the yellow block against any background.
UF_LOGO = (
    '<svg class=uflogo viewBox="0 0 295 69" fill="none" '
    'xmlns="http://www.w3.org/2000/svg" role="img" '
    'aria-label="Unitary Foundation">'
    '<path fill-rule="evenodd" clip-rule="evenodd" d="M197.618 0.5H0.166016V68.5'
    'H294.833V35.2556H197.618V0.5Z" fill="#FFFF00"/>'
    '<path d="M30.4623 32.9741H0.166992V2.67886H6.36507V27.0078H24.4959V2.67886'
    "H30.4623V32.9741ZM60.977 8.87694V32.9741H55.0106V14.8433H42.8462V32.9741"
    "H36.8798V8.87694H60.977ZM73.1668 1.11486V5.80686H67.2004V1.11486H73.1668Z"
    "M67.2004 9.22449H73.1668V32.9741H67.2004V9.22449ZM85.329 14.8433V27.0078"
    "H97.4934V32.9741H79.3626V0.999007H85.329V8.87694H97.4934V14.8433H85.329Z"
    "M127.959 8.81901V32.9162H103.63V18.4347H121.761V14.4958H103.63V8.81901"
    "H127.959ZM121.761 27.5291V23.3584H109.828V27.5291H121.761ZM153.007 8.87694"
    "V20.8097H146.809V14.8433H140.206V32.9741H134.008V8.87694H153.007ZM182.542 "
    "32.9741L172.463 42.9374H167.771V39.0563L174.085 32.9741H158.445V8.87694"
    'H164.411V27.0078H176.576V8.87694H182.542V32.9741Z" fill="black"/>'
    '<path d="M6.13336 44.4082V50.6062H30.2306V56.5726H6.13336V68.7371H0.166992'
    "V38.4418H30.2306V44.4082H6.13336ZM61.2087 44.6399V68.7371H36.8798V44.6399"
    "H61.2087ZM55.0106 50.6062H43.0779V62.7707H55.0106V50.6062ZM91.5239 68.7371"
    "H67.4267V44.6399H73.3931V62.7707H85.5575V44.6399H91.5239V68.7371ZM121.731 "
    "44.6399V68.7371H115.765V50.6062H103.601V68.7371H97.6342V44.6399H121.731Z"
    "M152.284 36.5882V68.7371H127.955V44.6399H146.086V36.5882H152.284ZM146.086 "
    "62.7707V50.6062H133.921V62.7707H146.086ZM182.604 44.5819V68.6791H158.275"
    "V54.1977H176.406V50.2587H158.275V44.5819H182.604ZM176.406 63.292V59.1214"
    "H164.473V63.292H176.406ZM194.619 50.6062V62.7707H206.783V68.7371H188.653"
    "V36.7619H194.619V44.6399H206.783V50.6062H194.619ZM218.887 36.8778V41.5698"
    "H212.92V36.8778H218.887ZM212.92 44.9874H218.887V68.7371H212.92V44.9874Z"
    "M249.411 44.6399V68.7371H225.083V44.6399H249.411ZM243.213 50.6062H231.281"
    "V62.7707H243.213V50.6062ZM279.727 44.6399V68.7371H273.76V50.6062H261.596"
    'V68.7371H255.629V44.6399H279.727Z" fill="black"/>'
    "</svg>"
)

# Small inline copy of the site mark (the hexagon graph), without the dark
# tile and recoloured to the accent so it reads on a light row. Used to flag a
# code as submitted through the challenge, the way the star flags the frontier.
HEX_MARK = (
    '<svg class=hexmark viewBox="0 0 64 64" width="15" height="15" '
    'aria-hidden="true">'
    '<g stroke="currentColor" stroke-width="5" stroke-linecap="round">'
    '<line x1="32" y1="14" x2="16" y2="23"/><line x1="16" y1="23" x2="16" y2="41"/>'
    '<line x1="16" y1="41" x2="32" y2="50"/><line x1="32" y1="50" x2="48" y2="41"/>'
    '<line x1="48" y1="41" x2="48" y2="23"/><line x1="48" y1="23" x2="32" y2="14"/></g>'
    '<g fill="currentColor"><circle cx="16" cy="23" r="6"/>'
    '<circle cx="16" cy="41" r="6"/><circle cx="32" cy="50" r="6"/>'
    '<circle cx="48" cy="41" r="6"/><circle cx="48" cy="23" r="6"/></g>'
    f'<circle cx="32" cy="14" r="6.5" fill="{GREEN_BRIGHT}"/></svg>'
)

# a person glyph, shown in the model column for classical (human) constructions
# that were not produced by an AI model.
HUMAN_MARK = (
    '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" '
    'fill="none" stroke="currentColor" stroke-width="1.4" '
    'stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="8" cy="5" r="2.6"/>'
    '<path d="M2.8 14c0-3 2.4-4.6 5.2-4.6S13.2 11 13.2 14"/></svg>'
)

# Claude mark (the sunburst), shown in the model column for codes a contributor
# reports were produced with Claude. Official brand mark, in brand coral.
CLAUDE_MARK = (
    '<svg class=modelicon viewBox="0 0 24 24" width="15" height="15" '
    'role="img" aria-label="Claude"><title>Claude</title>'
    '<path fill="#D97757" d="m4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275'
    "h-.2307l-.7893-.0486-2.6956-.0729-2.3375-.0971-2.2646-.1214-.5707-.1215"
    "-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 2.2767.1578 1.6514"
    ".0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356"
    "l-2.55-1.6879-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225"
    ".8803.0607.2246.0607.8925.686 1.9064 1.4754 2.4893 1.8336.3643.3035.1457"
    "-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893-.6435-1.032-.17"
    "-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336"
    ".419.3642.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091"
    ".255h.1579v-.1457l.1275-1.706.2368-2.0947.2307-2.6957.0789-.7589.3764"
    "-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517-.5586 2.9021"
    "-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85"
    "-.9046.5464-.4311h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414"
    "-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 2.8535-.607 1.5421-.2794 1.8396"
    "-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136"
    "-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522"
    ".4736.6376-.079.4857-1.2142.6193-1.6393-.3886-3.825-.9107-1.3113-.3279h"
    "-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768-.3218"
    ".4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432"
    ".6496 2.3436 3.5214.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721"
    "-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079-.674 7.2552-.3156.3703"
    "-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53"
    ".2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446"
    "-1.7243 1.8456-.4128.164-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357"
    " 1.4389-1.882.929-1.0868-.0062-.1579h-.0546l-6.3385 4.1164-1.1293.1457"
    '-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z"/></svg>'
)


def _svg_inner(svg):
    return svg[svg.index(">") + 1 : svg.rindex("</svg>")]


MARK_SPRITE = (
    '<svg style="display:none" aria-hidden="true">'
    f'<symbol id="mark-hex" viewBox="0 0 64 64">{_svg_inner(HEX_MARK)}</symbol>'
    '<symbol id="mark-human" viewBox="0 0 16 16" fill="none" stroke="currentColor" '
    'stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">'
    f"{_svg_inner(HUMAN_MARK)}</symbol>"
    f'<symbol id="mark-claude" viewBox="0 0 24 24">{_svg_inner(CLAUDE_MARK)}</symbol>'
    "</svg>"
)
HEX_MARK_USE = '<svg class=hexmark width="15" height="15" aria-hidden="true"><use href="#mark-hex"/></svg>'
HUMAN_MARK_USE = '<svg width="14" height="14" aria-hidden="true"><use href="#mark-human"/></svg>'
CLAUDE_MARK_USE = (
    '<svg class=modelicon width="15" height="15" role="img" aria-label="Claude">'
    '<title>Claude</title><use href="#mark-claude"/></svg>'
)


# GitHub mark (official octocat silhouette), inherits the link color.
GH_ICON = (
    '<svg viewBox="0 0 16 16" width="18" height="18" fill="currentColor" '
    'aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 '
    "5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49"
    "-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 "
    "1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78"
    "-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 "
    "0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 2-.27c.68 0 1.36.09 2 .27 1.53-1.04 "
    "2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07"
    "-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 "
    '.21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8z"/></svg>'
)

# share icons (monochrome, currentColor). Brand glyphs for X / Bluesky /
# LinkedIn; a link glyph for copy.
LINK_ICON = (
    '<svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor"'
    ' aria-hidden="true"><path d="M3.9 12c0-1.71 1.39-3.1 3.1-3.1h4V7H7'
    "c-2.76 0-5 2.24-5 5s2.24 5 5 5h4v-1.9H7c-1.71 0-3.1-1.39-3.1-3.1z"
    "M8 13h8v-2H8v2zm9-6h-4v1.9h4c1.71 0 3.1 1.39 3.1 3.1s-1.39 3.1-3.1"
    ' 3.1h-4V17h4c2.76 0 5-2.24 5-5s-2.24-5-5-5z"/></svg>'
)
X_ICON = (
    '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" '
    'aria-hidden="true"><path d="M18.244 2.25h3.308l-7.227 8.26 8.502 '
    "11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08"
    'l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z"/></svg>'
)
BSKY_ICON = (
    '<svg viewBox="0 0 568 501" width="18" height="18" '
    'fill="currentColor" aria-hidden="true"><path d="M123.121 33.664C'
    "188.241 82.553 258.281 181.68 284 234.873c25.719-53.193 95.759"
    "-152.32 160.879-201.21C491.866-1.611 568-28.906 568 57.947c0 "
    "17.346-9.945 145.713-15.778 166.555-20.275 72.453-94.155 90.933"
    "-159.875 79.748C507.222 323.8 536.444 388.56 473.333 453.32c"
    "-119.86 122.992-172.272-30.859-185.702-70.281-2.462-7.227-3.614"
    "-10.608-3.631-7.733-.017-2.875-1.169.506-3.631 7.733-13.43 39.422"
    "-65.842 193.273-185.702 70.281-63.111-64.76-33.889-129.52 80.986"
    "-149.071-65.72 11.185-139.6-7.295-159.875-79.748C9.945 203.66 0 "
    '75.293 0 57.947 0-28.906 76.135-1.611 123.121 33.664Z"/></svg>'
)
LI_ICON = (
    '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" '
    'aria-hidden="true"><path d="M20.447 20.452h-3.554v-5.569c0-1.328'
    "-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351"
    "V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 "
    "4.267 5.455v6.286zM5.337 7.433a2.062 2.062 0 01-2.063-2.065 2.064 "
    "2.064 0 112.063 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H"
    "1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C"
    '23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.225 0z"/></svg>'
)


def _symbol(name, svg):
    box = re.search(r'viewBox="[^"]+"', svg).group(0)
    return f'<symbol id="{name}" {box}>{_svg_inner(svg)}</symbol>'


# The icons of the code pages, served once as docs/icons.svg. Inlined, they were
# about 2.3 KB on each of thousands of pages (issue #16877). An external symbol
# takes the page's text color through currentColor, as an inline one does.
ICONS_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg">'
    + _symbol("link", LINK_ICON)
    + _symbol("x", X_ICON)
    + _symbol("bluesky", BSKY_ICON)
    + _symbol("linkedin", LI_ICON)
    + _symbol("claude", CLAUDE_MARK)
    + "</svg>"
)


def share_icon(name, size):
    """Return one of the share icons as a code page shows it, drawn from docs/icons.svg."""
    return f'<svg width={size} height={size} fill=currentColor aria-hidden=true><use href="../icons.svg#{name}"/></svg>'


CLAUDE_ICON = (
    "<svg class=modelicon width=15 height=15 role=img aria-label=Claude>"
    '<title>Claude</title><use href="../icons.svg#claude"/></svg>'
)


# Rows of the (n, k, LER) frontier a phone shows before its Show-all button
# (issue #3931). Wider screens show the list in a box of LER_BOX_HEIGHT that
# scrolls: the frontier grows with every measured code and had reached 69
# rows, some 2,750 px between the primary tracks and the board.
LER_PHONE_ROWS = 5
# About ten and a half rows, so the cut row shows there is more to scroll to
# where the scrollbar itself is hidden until used.
LER_BOX_HEIGHT = "420px"

CSS = f"""
:root{{--ink:#0f172a;--mut:#64748b;--ln:#d9dfe9;--ac:{ACCENT};--ex:{EXACT};
--exb:{GREEN_BRIGHT};--dark:{DARK};--bg:#fbfbfd;--soft:#f8fafc}}
*{{box-sizing:border-box}}
/* Unitary Foundation type stack: Manrope for body and page-level headings
   (H1/H2, per UF homepage), Space Grotesk for in-container display text,
   Space Mono for code. Published with the site by site_fonts.py. */
body{{font-family:'Manrope',system-ui,-apple-system,sans-serif;
color:var(--ink);margin:0;background:var(--bg);line-height:1.55}}
h1,h2{{font-family:'Manrope',system-ui,sans-serif;letter-spacing:-.01em}}
h3,.codehead .big,.lbh,.ph{{font-family:'Space Grotesk',
'Manrope',system-ui,sans-serif;letter-spacing:-.01em}}
.mono{{font-family:'Space Mono',ui-monospace,'SF Mono',Menlo,monospace;
font-weight:700}}
.skip{{position:absolute;left:12px;top:12px;z-index:70;
transform:translateY(calc(-100% - 24px));background:#fff;color:var(--ac);
font-weight:700;padding:10px 16px;border-radius:8px;border:2px solid var(--ac)}}
.skip:focus{{transform:none}}
main:focus{{outline:none}}
/* A long path, digest or polynomial breaks at the edge of the column, and on a
   phone a wide table scrolls in its own box: no page is wider than the screen
   (issue #14056, site/test_site_width.py). */
main{{overflow-wrap:break-word}}
@media(max-width:680px){{table.lerpts,table.modtable,.stabintro table,
.notebody table{{display:block;max-width:100%;overflow-x:auto}}}}
.wrap{{max-width:1080px;margin:0 auto;padding:0 24px}}
header.hero{{background:
radial-gradient(115% 130% at 50% -25%,rgba(255,255,0,.18),transparent 60%),
repeating-linear-gradient(0deg,transparent 0 27px,rgba(255,255,255,.05) 27px 28px),
repeating-linear-gradient(90deg,transparent 0 27px,rgba(255,255,255,.05) 27px 28px),
var(--dark);color:#fff;padding:54px 0 50px;
position:relative;overflow:hidden;
border-bottom:4px solid {HILITE}}}
header.hero>.wrap{{position:relative;z-index:1}}
.heroflow{{position:absolute;inset:0;width:100%;height:100%;z-index:0;
pointer-events:none}}
.heroflow path{{fill:none;stroke:{HILITE};stroke-width:1.5;opacity:.10;
stroke-linecap:round;stroke-dasharray:130 420;
animation:flowtrail 15s linear infinite}}
.heroflow path:nth-child(2){{opacity:.07;animation-duration:21s;animation-delay:-4s}}
.heroflow path:nth-child(3){{opacity:.08;animation-duration:26s;animation-delay:-9s}}
.heroflow path:nth-child(4){{opacity:.06;animation-duration:18s;animation-delay:-2s}}
.heroflow path:nth-child(5){{opacity:.05;animation-duration:30s;animation-delay:-13s}}
@keyframes flowtrail{{to{{stroke-dashoffset:-1100}}}}
@media (prefers-reduced-motion:reduce){{.heroflow path{{animation:none;opacity:.06}}}}
.brand{{display:flex;align-items:center;justify-content:space-between;
gap:16px;margin:0 0 18px}}
.brandmark{{display:flex;align-items:center;gap:16px}}
.brand .brandmark svg{{flex:0 0 auto}}
.uflogo{{height:38px;width:auto;display:block;
filter:drop-shadow(0 4px 14px rgba(0,0,0,.35))}}
.ghlink{{display:inline-flex;align-items:center;gap:8px;color:#fff;
font-family:'Space Mono',ui-monospace,monospace;
text-decoration:none;font-size:14px;font-weight:700;
border:1px solid rgba(255,255,255,.28);border-radius:9px;padding:8px 14px;
background:rgba(255,255,255,.08)}}
.ghlink:hover{{background:rgba(255,255,255,.18)}}
header.hero h1{{font-size:clamp(30px,6vw,44px);margin:0;letter-spacing:-1px}}
header.hero h1 a{{color:#fff}}
header.hero p{{font-size:18px;max-width:640px;margin:0;color:#e4e4e7}}
header.hero p a{{color:{HILITE};text-decoration:underline}}
header.hero p a:hover{{background:{HILITE};color:#111;text-decoration:none}}
.topnav{{display:flex;flex-wrap:wrap;gap:10px;margin-top:20px}}
.topnav a{{display:inline-flex;align-items:center;gap:7px;color:#e4e4e7;
font-family:'Space Mono',ui-monospace,monospace;
font-size:14px;font-weight:700;padding:7px 14px;
border:1px solid rgba(255,255,255,.18);border-radius:8px;
background:rgba(255,255,255,.06)}}
.topnav a:hover{{background:{HILITE};color:#111;border-color:{HILITE}}}
.stats{{display:flex;gap:40px;margin-top:30px;flex-wrap:wrap}}
.stat .v{{font-size:30px;font-weight:700;
font-family:'Space Mono',ui-monospace,monospace}}
.stat .l{{color:#c7d2fe;font-size:13px;
text-transform:uppercase;letter-spacing:.05em}}
.scoredefs{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr));
gap:14px;margin:12px 0 18px}}
.sdef{{border:1px solid var(--ln);border-radius:14px;background:#fff;
padding:16px 18px}}
.sdefhead{{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;
margin:0 0 9px}}
.sdeftitle{{font-weight:700;color:var(--ink);font-size:14px}}
.sdefformula{{font-size:15px;color:var(--ac);background:var(--soft);
padding:2px 9px;border-radius:7px;white-space:nowrap}}
.sdefbody{{margin:0;color:var(--mut);font-size:13.5px;line-height:1.6}}
.sgloss{{grid-column:1/-1;border:1px solid var(--ln);border-radius:12px;
background:var(--soft);padding:11px 16px;font-size:12.5px;color:var(--mut);
line-height:1.8}}
.sgloss b{{color:var(--ink)}}
.statsbar{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
gap:14px;margin:28px 0 8px}}
.stat-card{{border:1px solid var(--ln);border-radius:14px;padding:18px 20px;
background:var(--soft)}}
.stat-card .v{{font-size:34px;font-weight:700;line-height:1.05;
font-variant-numeric:tabular-nums}}
.stat-card .l{{font-size:13px;color:var(--mut);margin-top:6px}}
.stat-card .sub{{font-size:12.5px;margin-top:5px;color:var(--mut)}}
.stat-card .sub a{{font-family:'Space Mono',ui-monospace,monospace;
color:var(--ink)}}
/* Second tier under the headline cards: the uncapped kd^2/n on the left and
   the board census on the right. Both are outlined rather than filled, so the
   row above stays the one the eye compares across. */
.herosub{{display:grid;grid-template-columns:2fr 3fr;gap:14px;margin:0 0 8px}}
.stat-ghost{{border:1px dashed var(--ln);border-radius:14px;padding:14px 18px}}
.stat-ghost .v{{font-size:25px;font-weight:700;line-height:1.05;
font-variant-numeric:tabular-nums}}
.stat-ghost .l{{font-size:12.5px;color:var(--mut);margin-top:4px}}
.stat-ghost .sub{{font-size:12px;margin-top:4px;color:var(--mut)}}
.stat-ghost .sub a{{font-family:'Space Mono',ui-monospace,monospace;
color:var(--ink)}}
.census{{display:grid;grid-template-columns:repeat(5,1fr);
border:1px solid var(--ln);border-radius:14px;background:var(--soft);
overflow:hidden}}
.census div{{padding:14px 18px;border-right:1px solid var(--ln)}}
.census div:last-child{{border-right:0}}
.census b{{display:block;font-size:22px;line-height:1.1;font-weight:700;
font-variant-numeric:tabular-nums;
font-family:'Space Mono',ui-monospace,monospace}}
.census span{{font-size:12px;color:var(--mut)}}
.lb{{margin:18px 0 8px;border:1px solid var(--ln);border-radius:14px;
background:#fff;overflow:hidden}}
/* A grid, not a wrapping flex row (issue #2723). The hero card's width is
   data: it is as wide as "[[n,k,d]] . d . w . @handle" for whichever code is
   best at the selected weight cap, and flex line-breaking decides on each
   item's max-content size, so moving the weight slider flipped the header
   between one line and two and parked the card under the title. Fixed
   columns for the slider, the toggle, and the card; the title column takes
   the slack and wraps its own text, so the row structure never depends on
   the data. */
.lbhead{{display:grid;grid-template-columns:minmax(0,1fr) auto auto 230px;
grid-template-areas:"title slider toggle hero";align-items:center;
column-gap:16px;row-gap:10px;
padding:16px 20px;background:var(--soft);border-bottom:1px solid var(--ln)}}
.lbhead>.lbwf{{grid-area:slider;justify-self:start}}
.lbhead>.rcgroup{{grid-area:toggle;justify-self:start}}
.lbheroes>.lbscore{{grid-area:hero;justify-self:end;margin-right:0}}
/* below this the four columns leave the title no readable width: two
   deliberate rows instead, title and card, then slider and toggle */
@media(max-width:940px){{
.lbhead{{grid-template-columns:minmax(0,1fr) auto auto;
grid-template-areas:"title title hero" "slider toggle toggle"}}}}
.lbh{{font-size:16px;margin:0;font-family:'Space Mono',ui-monospace,monospace;
text-transform:uppercase;letter-spacing:.03em}}
.lbsub{{margin:4px 0 0;font-size:13px;color:var(--mut);
/* cap the title block so the long geo sentence can't stretch it (issue #666).
   A plain length, deliberately: a percentage arm (min(38ch,100%)) is a cyclic
   reference during intrinsic sizing, so the whole max-width is IGNORED for
   the flex line-breaking decision and the row sees the unwrapped sentence --
   which is exactly the bug. 38ch + the .lbscore cap clear the row at 1024px;
   below 38ch of viewport the block just fills the container. */
max-width:38ch}}
/* the title wrapper is the grid item; min-width:0 lets the 1fr column
   shrink below the subtitle's min-content and wrap it */
.lbhead>div{{grid-area:title;min-width:0}}
/* Phones (issue #3762): the two-row layout above still leaves the title
   about 70px. The hero card's auto column takes its 260px cap out of a
   ~350px row, so the 1fr title column gets the rest, one word per line; and
   the slider, a grid item in that same 1fr column with no min-width:0, keeps
   its own width and paints over the toggle. One column instead: title, the
   card under it, the slider across the whole row (a wider track for a
   finger), then the toggle. */
@media(max-width:680px){{
.lbhead{{grid-template-columns:minmax(0,1fr);
grid-template-areas:"title" "hero" "slider" "toggle"}}
.lbsub{{max-width:none}}
.lbheroes>.lbscore{{justify-self:start;text-align:left;max-width:none}}
.lbhead>.lbwf{{justify-self:stretch}}
.lbhead>.lbwf .wfslider{{flex:1 1 auto;width:auto}}}}
.lbcta{{flex:0 0 auto;font-size:13px;font-weight:700;color:#fff;
font-family:'Space Mono',ui-monospace,monospace;
background:var(--ac);border:none;border-radius:8px;padding:8px 14px;
text-decoration:none;cursor:pointer;transition:background .15s}}
.lbcta:hover{{background:#5b21b6}}
.herocta{{padding:9px 16px;font-size:14px;
box-shadow:0 4px 14px rgba(0,0,0,.35)}}
.modal{{position:relative;border:none;border-radius:14px;padding:22px 24px;
max-width:580px;width:92%;box-shadow:0 20px 60px rgba(17,17,17,.25)}}
.modal::backdrop{{background:rgba(17,17,17,.45)}}
.modalx{{position:absolute;top:10px;right:12px;border:none;background:none;
font-size:24px;line-height:1;color:var(--mut);cursor:pointer}}
.modalh{{margin:0 0 2px;font-size:20px}}
.modalsub{{margin:0 0 14px;color:var(--mut);font-size:14px}}
.codeblock{{background:var(--dark);border-radius:10px;padding:12px 14px 14px}}
/* header row holds the copy button so it never overlaps the commands */
.cbbar{{display:flex;justify-content:flex-end;margin-bottom:6px}}
/* the pre is the horizontal scroller; each command stays on its own line
   (no wrap) so a long clone URL can't bleed into the next command */
.codeblock pre{{margin:0;white-space:pre;overflow-x:auto}}
.codeblock code{{display:block;color:#e4e4e7;font-size:13px;line-height:1.7;
white-space:pre;background:none;padding:0;border:none}}
.codeblock ::selection{{background:#4f46e5;color:#fff}}
.codeblock .cmt{{color:#8a8f98;background:none}}
.copybtn{{border:1px solid #3a3f4a;
background:#1c2230;color:#cbd5e1;font-size:12px;padding:3px 8px;
border-radius:6px;cursor:pointer}}
.modalfoot{{margin:12px 0 0;font-size:13px;color:var(--mut)}}
.modalfoot a{{color:var(--ac)}}
.lblist{{max-height:232px;overflow-y:auto}}
.lbrow{{display:flex;align-items:center;gap:14px;padding:11px 20px;
border-bottom:1px solid var(--ln);text-decoration:none;color:var(--ink)}}
.lbrow:last-child{{border-bottom:none}}.lbrow:hover{{background:#f7f8fc}}
.lbrank{{width:20px;text-align:center;color:var(--mut);font-weight:600;
font-variant-numeric:tabular-nums}}
.lbav{{width:34px;height:34px;border-radius:50%;background:var(--soft);
object-fit:cover;flex:0 0 auto}}
.lbname{{flex:1 1 auto;font-weight:600;min-width:0;color:var(--ac)}}
.lbnamewrap{{flex:1 1 auto;min-width:0;font-weight:600}}
.lbname{{color:var(--ac);text-decoration:none}}
.lbname:hover{{text-decoration:underline}}
.lbcrown{{margin-left:5px}}
.lbm{{display:flex;flex-direction:column;align-items:center;width:82px;
flex:0 0 auto;text-decoration:none;color:var(--ink)}}
a.lbm[href]:hover b{{text-decoration:underline;color:var(--ac)}}
/* a metric with no target (e.g. no eligible g at the active weight cap) is an
   anchor without an href, so it must not read as a link */
a.lbm:not([href]){{cursor:default}}
/* the heroes wrapper exists only so the weight slider can swap all cards at
   once; it must not become a grid item of its own inside .lbhead */
.lbheroes{{display:contents}}
/* One stop per integer weight. 120px is the widest track that still leaves the
   header on one row in BOTH metric modes (the "best g" card is the wider of
   the two); past that the hero wraps to a second line. Fine-grained aiming is
   covered by the arrow keys, which step exactly one weight, and by the value
   label, which always reads the live W. */
.lbwf .wfslider{{width:120px}}
.lbwf .wfval{{min-width:1.6em}}
.lbm b{{font-size:17px;font-variant-numeric:tabular-nums}}
.lbml{{font-size:11px;color:var(--mut);margin-top:1px;white-space:nowrap}}
.lbrow{{cursor:pointer}}
/* Leaderboard metric toggle (issue #356): each row and the hero carry both
   scores; the mode on the section picks which one is on show, and the crown
   follows whoever is rank 1 in the active ranking. */
.lb[data-mode=eff] .lbmgeo,.lb[data-mode=eff] .lbhgeo,
.lb[data-mode=eff] .lbsgeo,.lb[data-mode=eff] .lbhfront,
.lb[data-mode=eff] .lbsfront,.lb[data-mode=geo] .lbmeff,
.lb[data-mode=geo] .lbheff,.lb[data-mode=geo] .lbseff,
.lb[data-mode=geo] .lbhfront,.lb[data-mode=geo] .lbsfront,
.lb[data-mode=front] .lbmgeo,.lb[data-mode=front] .lbheff,
.lb[data-mode=front] .lbseff,.lb[data-mode=front] .lbhgeo,
.lb[data-mode=front] .lbsgeo{{display:none}}
.lbmnone b{{color:var(--mut);font-weight:400}}
.lbcrown{{display:none}}
.lbrow.lbtop .lbcrown{{display:inline}}
.qchip{{margin-left:12px;font:inherit;font-size:12.5px;border:1px solid #f59e0b;
background:#fef3c7;color:#92400e;border-radius:999px;padding:3px 11px;
cursor:pointer;vertical-align:3px}}
.qchip b{{font-weight:700}}
.qchip:hover{{background:#fde68a}}
.lbscore{{text-align:right;margin-right:14px;
/* cap the card: in a wrapping flex row, line-breaking happens at each item's
   hypothetical (max-content) size before flex-shrink ever runs, so the hero
   card's one-line subtitle (~330px) decided the wrap regardless of any title
   cap -- this is what actually pushed "best g" down (issue #666). Capped, the
   subtitle wraps inside the card and the row holds to ~1024px. */
max-width:260px}}
.lbscore .lbsv{{font-size:30px;font-weight:800;line-height:1;
font-variant-numeric:tabular-nums;color:var(--ink)}}
.lbscore .lbsl{{font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;
color:var(--mut)}}
.lbscore .lbsd{{font-size:11.5px;color:var(--mut);margin-top:2px}}
.lbscore .lbsd a{{color:var(--ac);text-decoration:none}}
.lbscore .lbsd a:hover{{text-decoration:underline}}
/* the ranking on screen is not the one the slider asks for */
.lbwait .lblist,.lbwait .lbscore{{opacity:.35}}
.rcbar{{display:flex;gap:14px;flex-wrap:wrap;margin:2px 0 10px}}
.rcgroup{{display:inline-flex;gap:4px;border:1px solid var(--ln);
border-radius:999px;padding:3px}}
.rcbtn,.ptbtn,.lbbtn{{border:0;background:none;font:inherit;font-size:12.5px;
color:var(--mut);padding:4px 11px;border-radius:999px;cursor:pointer}}
.rcbtn.active,.ptbtn.active,.lbbtn.active{{background:var(--ac);color:#fff}}
.rcbtn:hover:not(.active),.ptbtn:hover:not(.active){{background:var(--soft)}}
/* the leaderboard header already sits on --soft, so its pills lift to white */
.lbbtn:hover:not(.active){{background:#fff}}
.cmodal{{border:none;border-radius:14px;padding:0;max-width:520px;width:92vw;
box-shadow:0 24px 70px rgba(20,24,60,.35)}}
.cmodal::backdrop{{background:rgba(18,20,34,.45)}}
.cmhead{{display:flex;align-items:center;gap:12px;padding:16px 20px;
border-bottom:1px solid var(--ln)}}
.cmhead img{{width:40px;height:40px;border-radius:50%}}
.cmhead .cmh{{flex:1;font-weight:700}}
.cmhead a{{color:var(--ac);text-decoration:none}}
.cmhead a:hover{{text-decoration:underline}}
.cmstats{{display:flex;flex-wrap:wrap;gap:10px;padding:14px 20px}}
.cmstat{{flex:1 1 84px;border:1px solid var(--ln);border-radius:9px;
padding:9px 11px}}
.cmstat b{{display:block;font-size:18px;font-variant-numeric:tabular-nums}}
.cmstat span{{font-size:10.5px;color:var(--mut);letter-spacing:.06em;
text-transform:uppercase}}
.cmlist{{max-height:280px;overflow-y:auto;padding:0 20px 16px}}
.cmrow{{display:flex;justify-content:space-between;gap:10px;padding:7px 0;
border-top:1px dashed var(--ln);text-decoration:none;color:var(--ink);
font-size:13.5px}}
.cmrow:hover .cmname{{text-decoration:underline}}
.cmrow .cmname{{color:var(--ac);font-family:var(--mono,monospace)}}
.cmrow .cmeff{{font-variant-numeric:tabular-nums;color:var(--mut)}}
/* Phones: every metric column stays (codes/frontier/exact/kd2n, issue #172),
   on a second line of the row. The earlier form, a 560px row scrolling
   sideways inside the card, showed up as clipped columns on a phone (issue
   #3762). The name takes exactly what is left of the first line after the
   rank and the avatar (20 + 34 and two 14px gaps), so the metrics always
   wrap, and they divide the second line equally, which is wide enough for
   the "on frontier" label at 375px. A long handle breaks inside its line
   instead of painting over a neighbor (issue #2233). */
@media(max-width:680px){{
.lbrow{{flex-wrap:wrap;row-gap:6px;padding:10px 16px}}
.lbnamewrap{{flex:0 0 calc(100% - 82px);overflow-wrap:anywhere}}
.lbm{{flex:1 1 0;width:auto}}
.lblist{{max-height:290px}}}}
.how{{display:grid;grid-template-columns:repeat(3,1fr);gap:20px;margin:40px 0}}
.how .card{{border:1px solid var(--ln);border-radius:12px;padding:20px;
background:var(--soft);display:block;color:inherit;text-decoration:none}}
a.card{{transition:border-color .12s,transform .12s}}
a.card:hover{{border-color:var(--ac);transform:translateY(-2px)}}
a.card .arrow{{color:var(--ac);font-weight:700}}
.how .n{{display:inline-flex;width:26px;height:26px;border-radius:50%;
background:var(--ac);color:#fff;align-items:center;justify-content:center;
font-size:14px;font-weight:700;margin-bottom:10px;
font-family:'Space Mono',ui-monospace,monospace}}
.how h3{{margin:.2rem 0;font-size:14px;
font-family:'Space Mono',ui-monospace,monospace;
text-transform:uppercase;letter-spacing:.03em}}
.how p{{margin:0;color:var(--mut);
font-size:14px}}
.legend{{display:flex;flex-wrap:wrap;gap:18px;margin:28px 0 4px;padding:14px 16px;
background:var(--soft);border:1px solid var(--ln);border-radius:10px;
font-size:13px;color:var(--mut)}}
.legend b{{color:var(--ink)}}
.legbreak{{flex-basis:100%}}
.collegend{{flex-basis:100%;border-top:1px solid var(--ln);padding-top:10px;
line-height:1.7}}
.dot{{display:inline-block;width:11px;height:11px;border-radius:50%;
vertical-align:-1px;margin-right:2px}}
.dot.ex{{background:var(--ex)}}.dot.ac{{background:var(--ac)}}
.dot.ho{{background:#fff;border:2px solid var(--ac)}}
.swatch{{display:inline-block;width:18px;height:11px;vertical-align:-1px;
margin-right:3px;background:#fffbe0;border-left:3px solid var(--ac)}}
h2.track{{font-size:24px;margin:48px 0 4px;padding-top:24px;
border-top:1px solid var(--ln);scroll-margin-top:16px}}
.tcount{{color:var(--mut);font-size:14px;font-weight:400}}
.plot{{min-width:0;border:1px solid var(--ln);border-radius:12px;
background:#fff;padding:8px}}
.chartlegend{{display:flex;flex-wrap:wrap;gap:10px 20px;margin:10px 0 4px;
padding:12px 16px;background:var(--soft);border:1px solid var(--ln);
border-radius:10px;font-size:13px;color:var(--mut)}}
.chartlegend .ci{{display:inline-flex;align-items:center;gap:7px}}
.cdot{{width:12px;height:12px;border-radius:50%;flex:0 0 auto}}
/* Record-progress chart: running best kd^2/n per weight class over record
   events (ecdsa.fail-style). One full-width panel; the SVG scales down. */
.rcwrap{{margin:26px 0 4px}}
.rcwrap .plot{{padding:10px 12px 6px}}
.rcsub{{font-size:13px;color:var(--mut);margin:2px 0 10px;max-width:760px}}
/* frontier map (issue #3346): stacked under the race without JS, swapped in
   by the Frontier mode button with it; points are SVG links */
.rcwrap .frplot{{margin-top:8px}}
.rcwrap .frplot a{{text-decoration:none}}
.rcwrap .frplot circle.hit{{cursor:pointer}}
/* phones: scroll the wide chart instead of scaling its text away */
@media(max-width:680px){{.rcwrap .plot{{overflow-x:auto;
-webkit-overflow-scrolling:touch}}
.rcwrap svg{{min-width:760px}}}}
/* full width (matching the panels above) with fixed, evenly distributed
   columns so the slack isn't dumped into one column as a stray gap. */
table.board{{border-collapse:collapse;width:100%;table-layout:fixed;
font-size:14px;margin:12px 0}}
.board th,.board td{{padding:.55rem .9rem;text-align:left;white-space:nowrap;
border-bottom:1px solid var(--ln)}}
.board th{{font-size:12px;text-transform:uppercase;letter-spacing:.04em;
font-family:'Space Mono',ui-monospace,monospace;
color:var(--mut);cursor:pointer;user-select:none;border-bottom:2px solid var(--ln)}}
/* Header stays visible while the rows scroll inside the bounded board box; it
   pins to the top of that scroll container. box-shadow stands in for the bottom
   border, which a collapsed table drops from a sticky cell. */
.board thead th{{position:sticky;top:0;z-index:3;
background:var(--bg);box-shadow:0 2px 0 var(--ln)}}
.board th:hover{{color:var(--ink)}}.board td.num,.board th.num{{text-align:center;
font-variant-numeric:tabular-nums}}
.board td.auth{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
max-width:220px}}
/* the d cell holds a tier mark and a number; an interval mark ("24 &le; d &le;",
   issue #4230) is wider than the fixed column, and a nowrap cell spills it
   over kd2/n (issue #7117). Let the number drop under the mark instead. */
.board td.col-d{{white-space:normal;line-height:1.6;padding-left:.4rem;
padding-right:.4rem}}
/* a four-digit n makes the code name wider than the code column's content
   box and it ran under the type chips (same issue): tighter side padding
   and a 13% column fit [[1000,200,29]] on one line */
.board td.codecell{{padding-left:.5rem;padding-right:.5rem}}
/* optional routing-cost column (issue #1847): off unless the table is
   filtered to an unrestricted cell with layouts or the swaps toggle is on */
.board .col-route,.board col.colroute{{display:none;width:0}}
.board.showroute .col-route{{display:table-cell}}
.board.showroute col.colroute{{display:table-column;width:6%}}
.etal{{color:var(--mut)}}
.hexwrap{{display:inline-flex;align-items:center;margin-left:8px}}
/* circuit-tier chip (issue #505): gear + min d_circ on rows whose
   entry ships verified memory circuits */
.circchip{{display:inline-flex;align-items:center;margin-left:8px;
font-size:11px;color:var(--mut);border:1px solid var(--ln);
border-radius:999px;padding:0 7px;line-height:16px;
font-variant-numeric:tabular-nums}}
.hexmark{{color:var(--ac);vertical-align:-2px}}
/* (n, k, LER) frontier chip, on rows Pareto-best by measured
   logical error rate; the frontier list above the board reuses .latestlist */
.lerchip{{display:inline-block;margin-left:7px;font-size:10px;line-height:1;
padding:3px 6px;border-radius:5px;background:#ecfdf5;color:#065f46;
border:1px solid #a7f3d0;vertical-align:2px;white-space:nowrap}}
/* circuit-tier frontier chip (issue #7829): rows Pareto-best on
   (n, k, d_circ, w) among the entries that ship circuits */
.circrec{{display:inline-block;margin-left:7px;font-size:10px;line-height:1;
padding:3px 6px;border-radius:5px;background:#eef2ff;color:#3730a3;
border:1px solid #c7d2fe;vertical-align:2px;white-space:nowrap}}
/* an upper bound none of CI's own searches has come down to
   (verify/search_reach.py); "lighter found" when one went below it */
.reachchip{{display:inline-block;margin-left:7px;font-size:10px;line-height:1;
padding:3px 6px;border-radius:5px;background:#fff;color:#92400e;
border:1px dashed #f59e0b;vertical-align:2px;white-space:nowrap}}
.reachchip.refuted{{color:#b91c1c;border:1px solid #fca5a5}}
/* the frontier over exact distances alone (issue #17480) */
.exactrec{{display:inline-block;margin-left:7px;font-size:10px;line-height:1;
padding:3px 6px;border-radius:5px;background:#fff;color:#065f46;
border:1px solid var(--ex);vertical-align:2px;white-space:nowrap}}
.lerv{{font-variant-numeric:tabular-nums;font-weight:600;min-width:5.5em}}
.lercurve{{display:block;max-width:100%;height:auto;margin:6px 0 2px}}
.lercurve .grid{{stroke:var(--line,#ddd);stroke-width:1}}
.lercurve .tick{{font-size:10px;fill:var(--mut)}}
.lercurve polyline{{fill:none;stroke-width:1.5}}
.lercurve .lx{{stroke:#1f77b4}} .lercurve .lz{{stroke:#d62728}}
.lercurve circle.lx{{fill:#1f77b4}} .lercurve circle.lz{{fill:#d62728}}
.lercurve circle.st-pending,.lercurve circle.st-unverifiable{{fill:#fff}}
.lercurve circle.st-failed{{fill:#000}}
.lercurve polyline.alt{{stroke-dasharray:4 3;opacity:.75}} .lercurve circle.alt{{opacity:.75}}
h3.lerdec{{font-size:13px;margin:10px 0 2px}}
table.lerpts{{border-collapse:collapse;font-size:12px;margin:4px 0 8px}}
table.lerpts th,table.lerpts td{{padding:2px 8px;border-bottom:1px solid var(--line,#ddd);text-align:left}}
table.lerpts td.num{{font-variant-numeric:tabular-nums}}
table.lerpts tr.st-pending td,table.lerpts tr.st-unverifiable td{{color:var(--mut)}}
table.lerpts tr.st-failed td{{color:#b00}}
.novelty{{display:inline-block;margin-left:7px;font-size:10px;line-height:1;
padding:3px 6px;border-radius:5px;background:#fef3c7;color:#92400e;
border:1px solid #fde68a;vertical-align:2px;white-space:nowrap}}
.board tbody tr{{cursor:pointer}}.board tbody tr:hover{{background:#f6f3fb}}
.board tr.fr{{background:#fffbe0}}.board tr.fr td:first-child{{
box-shadow:inset 3px 0 0 var(--ac)}}
.board tr.fr:hover{{background:#fff6c4}}
.board tbody tr.xh,.board tbody tr.fr.xh{{background:#fef3c7}}
.board tbody tr.xh td:first-child{{box-shadow:inset 3px 0 0 #f59e0b}}
.typecell{{white-space:normal!important;line-height:1.7}}
.codecell{{white-space:normal!important;line-height:1.7}}
.tchip{{display:inline-block;font-size:11px;line-height:1.25;padding:3px 7px;
margin:2px 4px 2px 0;border-radius:999px;background:var(--soft);color:var(--mut);
border:1px solid var(--ln);white-space:normal;text-decoration:none}}
a.tchip:hover{{border-color:var(--ac);color:var(--ac)}}
.tchip.loc{{background:#eef2ff;color:#3730a3;border-color:#c7d2fe}}
.tchip.mod{{background:#ecfdf5;color:#065f46;border-color:#a7f3d0}}
.tchip.relabel{{background:#fff7ed;color:#9a3412;border-color:#fdba74}}
.tchip.gate{{background:#f0f9ff;color:#075985;border-color:#bae6fd}}
.tchip.stab{{background:#fdf4ff;color:#86198f;border-color:#f0abfc;
vertical-align:middle;font-family:'Manrope',sans-serif}}
.xboard{{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;
font-size:13px;color:var(--mut);margin:18px 0 0;padding:10px 14px;
border:1px solid var(--ln);border-radius:12px;background:var(--soft)}}
.xboard b{{color:var(--ink)}}
.xboard a.lbcta{{margin-left:auto}}
.stabintro{{margin:20px 0 4px}}
.stabintro p{{font-size:14px;color:var(--mut);max-width:760px;margin:6px 0}}
.stabintro table{{border-collapse:collapse;font-size:13px;margin:10px 0 4px}}
.stabintro th,.stabintro td{{text-align:left;padding:4px 14px 4px 0;
vertical-align:top;border-bottom:1px solid var(--ln)}}
.stabintro th{{color:var(--mut);font-weight:600}}
.modtable{{border-collapse:collapse;font-size:13px;margin:8px 0}}
.modtable th,.modtable td{{padding:3px 12px 3px 0;text-align:right;
border-bottom:1px solid var(--ln)}}
.modtable th{{color:var(--mut);font-weight:600}}
/* Primary-tracks grid (locality x weight). */
.ptgrid{{margin:8px 0 4px}}
.ptsub{{font-size:13px;color:var(--mut);margin:2px 0 12px;max-width:760px}}
.ptscroll{{overflow-x:auto;-webkit-overflow-scrolling:touch}}
table.grid{{border-collapse:collapse;font-size:13px;margin:0 auto}}
table.grid th,table.grid td{{border:1px solid var(--ln);padding:8px 12px;
text-align:left;vertical-align:top}}
table.grid thead th,table.grid tr:first-child th{{background:var(--soft);
font-weight:700;color:var(--ink);white-space:nowrap;font-size:12px;
font-family:'Space Mono',ui-monospace,monospace;text-transform:uppercase}}
.grow{{background:var(--soft);font-weight:700;color:var(--ink);
white-space:nowrap;font-size:12px;
font-family:'Space Mono',ui-monospace,monospace;text-transform:uppercase}}
.gcorner{{background:var(--soft)}}
.gcell{{min-width:158px}}
.gcount{{font-size:11px;color:var(--mut);background:none;border:0;padding:0;
margin:0 0 5px;cursor:pointer;font-family:inherit;text-align:left;display:block}}
.gcount:hover{{color:var(--ac);text-decoration:underline}}
.gitem{{display:flex;align-items:center;gap:6px;text-decoration:none;
padding:3px 0;color:var(--ink)}}
.gitem+.gitem{{border-top:1px dashed var(--ln)}}
.gitem:hover .gcode{{text-decoration:underline}}
.gcode{{font-family:'Space Mono',ui-monospace,monospace;font-size:12px;
color:var(--ac);font-weight:700;flex:1 1 auto}}
.gitem .geff{{font-size:11px;color:var(--mut);font-variant-numeric:tabular-nums}}
.gitem.ghide{{display:none}}
/* Reference surface/toric tilings render with the same shading in both the
   kd^2/n and g views; in the g view they are distinguished by sorting last
   (JS) and by their tooltip, not by a colour change, so the two views match. */
.ptbar{{display:flex;justify-content:flex-end;margin:0 0 8px}}
.gempty{{background:repeating-linear-gradient(45deg,#fafafa 0 6px,#fff 6px 12px)}}
.searchbar{{display:flex;align-items:center;gap:12px;margin:14px 0 8px}}
#boardsearch{{flex:1 1 0;min-width:0;font-size:14px;padding:10px 13px;
border:1px solid var(--ln);border-radius:10px;background:#fff;color:var(--ink);
font-family:inherit}}
#boardsearch:focus{{outline:none;border-color:var(--ac);
box-shadow:0 0 0 3px rgba(54,0,108,.15)}}
/* frontier / all codes: what the table lists, whatever else filters it */
.viewpick{{display:inline-flex;flex:0 0 auto;border:1px solid var(--ln);
border-radius:10px;overflow:hidden}}
.viewpick button{{font:inherit;font-size:13px;padding:9px 13px;border:0;
background:#fff;color:var(--mut);cursor:pointer;white-space:nowrap}}
.viewpick button+button{{border-left:1px solid var(--ln)}}
.viewpick button:hover{{color:var(--ac)}}
.viewpick button:focus-visible{{outline:2px solid var(--ac);outline-offset:-3px}}
.viewpick button[aria-pressed=true]{{background:var(--ac);color:#fff}}
.viewpick button[aria-pressed=true]:focus-visible{{outline-color:#fff}}
.viewpick b{{font-weight:600;font-variant-numeric:tabular-nums}}
.searchcount{{font-size:13px;color:var(--mut);white-space:nowrap}}
/* Track tabs (OpenRouter-rankings style): a horizontal strip for picking the
   view; the active tab is filled. Scrolls horizontally on narrow screens. */
.tracktabs{{display:flex;gap:6px;margin:6px 0 10px;overflow-x:auto;
-webkit-overflow-scrolling:touch;scrollbar-width:none}}
.tracktabs::-webkit-scrollbar{{display:none}}
.ttab,.otog{{flex:0 0 auto;font-size:13px;padding:6px 13px;border-radius:999px;
cursor:pointer;border:1px solid var(--ln);background:#fff;color:var(--mut);
font-family:inherit;white-space:nowrap}}
.ttab:hover,.otog:hover{{border-color:var(--ac);color:var(--ac)}}
.ttab.active,.otog.active{{background:var(--ac);border-color:var(--ac);color:#fff}}
.filterrow{{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 8px;align-items:center}}
.searchhelp{{font-size:12px;color:var(--mut);margin:0 0 14px}}
.searchhelp code{{background:var(--soft);padding:1px 5px;border-radius:4px;
font-size:11px}}
/* Weight range slider, styled as a filter pill that sits inline with the type
   pills. Two overlapping range inputs share one visual track; the native track
   is full height and transparent so each 16px thumb stays centred on the line
   (rather than riding above it as a top-aligned thumb would). */
.wfilter{{display:inline-flex;align-items:center;gap:9px;
border:1px solid var(--ln);border-radius:999px;padding:4px 12px;background:#fff;
font-size:12px;color:var(--mut)}}
.wflabel{{font-weight:600;color:var(--ink);white-space:nowrap}}
.wfslider{{position:relative;width:118px;height:16px;flex:0 0 auto}}
.wftrack,.wffill{{position:absolute;top:50%;height:4px;
transform:translateY(-50%);border-radius:3px}}
.wftrack{{left:0;right:0;background:var(--ln)}}
.wffill{{background:var(--ac)}}
.wfrange{{position:absolute;top:0;left:0;width:100%;height:16px;margin:0;
background:none;pointer-events:none;-webkit-appearance:none;appearance:none}}
#whi,#dhi,#nhi,#khi{{z-index:2}}
.wfrange::-webkit-slider-runnable-track{{-webkit-appearance:none;background:none;
height:16px}}
.wfrange::-webkit-slider-thumb{{-webkit-appearance:none;pointer-events:auto;
width:16px;height:16px;border-radius:50%;background:#fff;border:2px solid var(--ac);
cursor:pointer;box-shadow:0 1px 2px rgba(17,17,17,.25)}}
.wfrange::-moz-range-track{{background:none;height:16px}}
.wfrange::-moz-range-thumb{{pointer-events:auto;width:16px;height:16px;
border-radius:50%;background:#fff;border:2px solid var(--ac);cursor:pointer;
box-shadow:0 1px 2px rgba(17,17,17,.25)}}
.wfval{{font-variant-numeric:tabular-nums;white-space:nowrap;font-weight:700;
color:var(--ink);min-width:2.4em;text-align:right}}
.asofinput{{border:0;font:inherit;font-size:12px;padding:2px 4px;
background:transparent;color:var(--ink);cursor:pointer}}
.asofinput:focus-visible{{outline:2px solid var(--ac);outline-offset:1px}}
.plot circle.pt.xh{{stroke:#f59e0b;stroke-width:4;r:7}}
.plot circle.hit{{cursor:pointer}}
.star{{color:var(--ac);width:18px}}
.auth{{color:var(--mut);font-size:13px}}
.board td.date{{color:var(--mut);font-size:13px;white-space:nowrap}}
/* nowrap keeps the row one line; the table is table-layout:fixed, so without
   the clip a name wider than the column paints over the date cell (#407).
   models_compact() already shortens ensembles -- this bounds the single-name
   case too, at any font size. */
.board td.model{{color:var(--mut);font-size:13px;white-space:nowrap;
overflow:hidden;text-overflow:ellipsis}}
.nomodel{{color:#94a3b8;display:inline-flex;vertical-align:middle}}
.modelmark,.modelicon{{display:inline-flex;align-items:center;gap:5px;
vertical-align:middle}}
.board td.model .modelname{{font-size:13px;color:var(--ink);
overflow:hidden;text-overflow:ellipsis;min-width:0}}
.board td.model .modelmark{{max-width:100%}}
/* Let the wide board scroll instead of crushing columns, and progressively
   drop the secondary metadata columns (model, then date) on smaller screens.
   Under the breakpoints the table sizes to content so freed space redistributes
   cleanly. */
/* The table is a bounded, internally scrolling box so the board stays compact
   instead of running the full length of the page. Its header pins to the top of
   this box (thead is position:sticky) while the rows scroll under it. The box
   takes most of a viewport, so the leaderboard is the first thing on screen
   once the page is scrolled to it. overflow:auto also carries the
   horizontal scroll on narrow screens (where the table sets its own min-width). */
.boardscroll{{max-height:82vh;overflow:auto;-webkit-overflow-scrolling:touch;
border:1px solid var(--ln);border-radius:12px}}
/* "Show all" reveal for the collapsed mobile card list (issue #336) and the
   LER frontier list (issue #3931); desktop keeps the bounded scroll box and
   the whole list, and never needs it. */
.showall{{display:none}}
/* The (n, k, LER) frontier lists, the reference decoder's and each other
   decoder's, are bounded boxes that scroll, like the board: a list shorter
   than the box keeps its own height. Phones drop the box below and keep the
   Show-all cap instead, since a scroller inside the page scroll is awkward
   under a thumb. */
.lerfront .latestlist{{max-height:{LER_BOX_HEIGHT};overflow-y:auto;
-webkit-overflow-scrolling:touch}}
/* The explorer (legends, table) is plain flow. It used to be a flex column
   capped at one viewport (#302); once its contents outgrew the viewport the
   board's box overflowed the column and the "how to" cards that follow it
   were laid out over the board's rows. No cap on the column means nothing
   can overflow it; the board box above carries its own height. */
@media(max-width:1000px){{table.board{{table-layout:auto;min-width:820px}}}}
/* Narrow screens: rather than drop columns (and hide g, a headline metric)
   into a horizontal scroll, each row becomes a card so every field stays
   visible (issue #305, PR #312 review). The header is dropped; each cell
   carries its own label via data-label. */
@media(max-width:820px){{
.searchbar{{flex-wrap:wrap}}
#boardsearch{{flex-basis:100%}}
.boardscroll{{max-height:none;overflow:visible;border:0;border-radius:0}}
table.board,.board tbody,.board tr,.board td{{display:block;width:auto}}
table.board{{min-width:0;font-size:13px;margin:12px 0}}
.board thead{{display:none}}
.board tr{{display:flex;flex-wrap:wrap;align-items:baseline;
border:1px solid var(--ln);border-radius:12px;margin:0 0 8px;
padding:9px 12px 8px;background:var(--soft)}}
.board tr.fr{{border-color:var(--ac)}}
/* Cards are added above whatever follows the table. A browser holds what is on
   screen in place when something is added above it, so a reader who had scrolled
   past the last card before the next ones loaded was carried down with the
   content below, which drew more cards, and so on to the end of the list.
   Nothing after the table holds the page; the cards and what is above them do. */
.explorer~*,footer.foot{{overflow-anchor:none}}
.showall{{display:block;width:100%;margin:2px 0 14px;padding:11px;
font:inherit;font-size:14px;font-weight:600;color:var(--ac);
background:var(--soft);border:1px solid var(--ln);border-radius:12px;
cursor:pointer}}
/* the (n, k, LER) frontier: two dozen rows of three lines each on a phone,
   a screenful or more between the primary tracks and the board (issue
   #3931). The first few rows, then the same Show-all reveal as the cards;
   the list is static, so a CSS cap is safe here where the cards' was not. */
.lerfront .latestlist{{max-height:none;overflow:hidden}}
.lerfront:not(.open) .latestlist li:nth-child(n+{LER_PHONE_ROWS + 1}){{display:none}}
.lerfront.open .showall{{display:none}}
.board td{{display:flex;justify-content:space-between;align-items:baseline;
gap:16px;padding:3px 0;border:0;white-space:normal;text-align:right}}
.board td::before{{content:attr(data-label);color:var(--mut);flex:0 0 auto;
font-family:'Space Mono',ui-monospace,monospace;font-size:11px;
text-transform:uppercase;letter-spacing:.04em;text-align:left}}
.board td.num{{text-align:right}}
.board td.codecell{{justify-content:flex-start;flex-wrap:wrap;row-gap:4px;
width:100%;order:0;padding:0 0 6px;margin:0 0 6px;
border-bottom:1px solid var(--ln);font-size:15px}}
.board td.codecell::before{{content:none}}
.board tr.fr td.codecell::after{{content:"\\2605";color:var(--ac);
margin-left:8px}}
.board td.star{{display:none}}
.board td.auth{{max-width:none}}
.board td.typecell{{flex-wrap:wrap}}
/* n, k, d are already printed inside the [[n,k,d]] name: drop their rows */
.board td.col-n,.board td.col-k,.board td.col-d{{display:none}}
.board.showroute td.col-route{{display:flex}}
/* girth and witness diameter are hover-explained diagnostics; the card keeps
   to the headline figures and the code page carries the full block */
.board td.col-diag{{display:none}}
/* date: small, in the card's top-right corner */
.board tr{{position:relative}}
.board td.date{{position:absolute;top:9px;right:12px;width:auto;padding:0;
font-size:11.5px;color:var(--mut)}}
.board td.date::before{{content:none}}
.board td.codecell{{padding-right:92px}}
/* kd2/n, g, w, X/Z: one line, each ::before label beside its own number
   (row-reverse puts the label after the value). Stacking the labels under the
   numbers cost a whole line per card, and a phone shows four or five cards. */
.board td.m3{{display:inline-flex;flex-direction:row-reverse;
align-items:baseline;justify-content:center;gap:4px;width:24.5%;min-width:0;
order:0;padding:2px 0;font-size:clamp(13px,3.6vw,16px);font-weight:700;
font-variant-numeric:tabular-nums;text-align:center;white-space:nowrap}}
.board td.m3::before{{font-size:clamp(9px,2.4vw,10.5px)}}
/* an entry with no verified layout has no g: the cell is a bare middot, so it
   is a quarter of the stat band carrying nothing. Drop it and let the three
   real stats split the width. */
.board td.m3.m3empty{{display:none}}
.board tr:has(td.m3empty) td.m3{{width:32.8%}}
/* the family and locality chips share the byline rather than claiming a row */
.board td.typecell{{position:static;order:1;flex:0 0 auto;width:auto;
padding:0;margin:0}}
/* unlabeled rows: chips and byline speak for themselves */
.board td.typecell::before,.board td.auth::before,
.board td.model::before{{content:none}}
.board td.typecell{{justify-content:flex-start}}
/* bottom line: authors on the left, model on the right, one row */
.board td.auth{{display:inline-flex;order:2;flex:1 1 auto;width:auto;
min-width:0;padding-left:8px;justify-content:flex-start;text-align:left;
overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
/* the model elides rather than wrapping the card onto another line */
.board td.model{{display:inline-flex;order:3;flex:0 1 auto;width:auto;
min-width:0;max-width:60%;padding-left:8px;justify-content:flex-end;
text-align:right;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}}}
/* phones: reclaim horizontal space and shrink oversized headers */
@media(max-width:560px){{.wrap{{padding:0 14px}}
header.hero{{padding:34px 0 30px}}
.statsbar{{grid-template-columns:repeat(2,1fr);gap:10px}}
.herosub{{grid-template-columns:1fr;gap:10px}}
.census{{grid-template-columns:repeat(3,1fr)}}
.census div{{padding:12px 10px;border-bottom:1px solid var(--ln)}}
.census div:nth-child(3n){{border-right:0}}
.census div:nth-last-child(-n+2){{border-bottom:0}}.census b{{font-size:19px}}
.stat-card{{padding:14px 16px}}.stat-card .v{{font-size:27px}}}}
.kv.mut{{color:var(--mut)}}
.claimed{{color:var(--mut);font-size:12px;font-style:italic}}
.b{{display:inline-block;font-size:11px;font-weight:700;padding:1px 6px;
border-radius:5px;font-family:ui-monospace,monospace;white-space:nowrap}}
.b.exact{{background:#d1fae5;color:var(--ex)}}.b.ub{{background:#eef2f7;
color:var(--mut)}}.b.ivl{{background:#fef3c7;color:#92400e}}
footer.foot{{margin-top:72px;border-top:1px solid var(--ln);
background:linear-gradient(180deg,var(--soft),var(--bg));color:var(--mut);
font-size:14px}}
.footmain{{max-width:1080px;margin:0 auto;padding:34px 24px 26px;display:flex;
flex-wrap:wrap;gap:24px;justify-content:space-between;align-items:flex-start}}
.footbrand{{max-width:360px}}
.footbrand .fb{{display:flex;align-items:center;gap:12px;margin-bottom:8px}}
.footbrand .fb span{{font-size:18px;font-weight:700;color:var(--ink)}}
.footbrand p{{margin:0;color:var(--mut)}}
.footlinks{{display:flex;flex-wrap:wrap;gap:8px 22px;align-items:center}}
.footlinks a{{display:inline-flex;align-items:center;gap:7px;color:var(--mut);
font-weight:600}}
.footlinks a:hover{{color:var(--ac);text-decoration:none}}
.footlinks svg{{width:16px;height:16px}}
.footcite{{max-width:1080px;margin:0 auto;padding:30px 24px 0}}
.citebox{{display:flex;flex-wrap:wrap;gap:14px 28px;align-items:center;
justify-content:space-between;padding:18px 20px;border:1px solid var(--ln);
border-radius:12px;background:var(--bg)}}
.citetext{{flex:1 1 420px;min-width:0}}
.footcite h2{{margin:0 0 6px;font-size:16px;color:var(--ink)}}
.footcite p{{margin:0;color:var(--mut)}}
.footcite .citeref{{margin-bottom:6px;color:var(--ink);line-height:1.5}}
.citeacts{{display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center}}
.citeacts a{{font-weight:600}}
.citebtn{{display:inline-block;padding:9px 16px;border-radius:8px;
background:var(--ac);color:#fff}}
.citebtn:hover{{text-decoration:none;opacity:.9}}
.challenges{{max-width:1080px;margin:0 auto;padding:0 24px 24px}}
.challenges ul{{list-style:none;margin:0;padding:0;display:grid;gap:12px 24px;
grid-template-columns:repeat(auto-fit,minmax(240px,1fr))}}
.challenges a{{display:block;font-weight:700}}
.footbar{{border-top:1px solid var(--ln);text-align:center;padding:16px;
color:var(--mut);font-size:13px}}
a{{color:var(--ac);text-decoration:none}}a:hover{{text-decoration:underline}}
code{{background:var(--soft);padding:1px 5px;border-radius:4px;font-size:.9em}}
.faq{{max-width:64ch;margin:22px 0;padding-bottom:18px;
border-bottom:1px solid var(--ln)}}
.faq h3{{font-size:17px;margin:0 0 6px}}
.faq p{{margin:0;color:var(--mut);line-height:1.6}}
.hit{{cursor:pointer}}
#tip{{position:fixed;pointer-events:none;z-index:60;background:#0f172a;
color:#fff;padding:7px 10px;border-radius:7px;font-size:12px;line-height:1.45;
white-space:pre-line;box-shadow:0 6px 20px rgba(2,6,23,.28);opacity:0;
transition:opacity .06s;max-width:300px}}
#tip.show{{opacity:1}}
/* detail page */
.back{{display:inline-block;margin:24px 0 0;font-size:14px}}
.codehead{{margin:8px 0 0}}.codehead .big{{font-size:32px;letter-spacing:-.5px}}
.params{{display:grid;grid-template-columns:repeat(auto-fit,minmax(112px,1fr));
gap:1px;background:var(--ln);border:1px solid var(--ln);border-radius:10px;
overflow:hidden;margin:20px 0}}
.params .cell{{background:#fff;padding:12px 14px}}
.params .l{{font-size:11px;text-transform:uppercase;letter-spacing:.04em;
color:var(--mut)}}.params .v{{font-size:20px;font-weight:700;margin-top:2px}}
section.blk{{margin:28px 0}}section.blk h3{{font-size:16px;margin:0 0 8px;
padding-bottom:6px;border-bottom:1px solid var(--ln)}}
.kv{{font-size:14px;margin:4px 0}}.kv b{{color:var(--mut);font-weight:600;
display:inline-block;min-width:120px}}
.share{{display:flex;flex-wrap:wrap;gap:10px}}
.sharebtn{{cursor:pointer;border:1px solid var(--ln);background:var(--soft);
color:var(--mut);border-radius:9px;width:40px;height:40px;padding:0;
display:inline-flex;align-items:center;justify-content:center;
text-decoration:none;line-height:0}}
.sharebtn:hover{{border-color:var(--ac);color:var(--ac)}}
.sharebtn svg{{display:block}}
.gatewrap{{display:flex;gap:14px;align-items:flex-start;flex-wrap:wrap;margin:6px 0}}
.gatemat text{{font-size:10px;fill:var(--mut)}}
.gatecap{{max-width:32em;font-size:12px;color:var(--mut)}}
.gatelist{{white-space:pre;overflow:auto;max-height:18em}}
.wit{{font-family:ui-monospace,monospace;font-size:12px;background:var(--soft);
border:1px solid var(--ln);border-radius:8px;padding:10px;
white-space:pre-wrap;word-break:break-word}}
.notebody{{font-size:14px;line-height:1.55}}
.logpager{{display:flex;flex-wrap:wrap;gap:6px 18px;margin:18px 0;font-size:14px;
color:var(--mut)}}
.notebody h3,.notebody h4,.notebody h5{{margin:14px 0 6px}}
.notebody pre{{font-family:ui-monospace,monospace;font-size:12px;
background:var(--soft);border:1px solid var(--ln);border-radius:8px;
padding:10px;overflow-x:auto}}
.notebody code{{font-family:ui-monospace,monospace;font-size:12.5px;
background:var(--soft);padding:1px 4px;border-radius:4px}}
.notebody ul{{margin:6px 0 6px 20px}}
.layoutfig svg{{width:100%;max-width:560px;height:auto;display:block;
background:var(--soft);border:1px solid var(--ln);border-radius:10px}}
.lo-chk{{fill-opacity:.15;stroke-width:1.3;stroke-linejoin:round}}
.lo-x{{fill:{ACCENT};stroke:{ACCENT}}}
.lo-z{{fill:{EXACT};stroke:{EXACT};stroke-dasharray:5 3}}
.lo-q{{fill:var(--ink);stroke:#fff;stroke-width:1}}
.lo-q2{{fill:none;stroke:var(--ink);stroke-width:1.4}}
.lo-dense .lo-chk{{fill-opacity:.05;stroke-opacity:.35}}
.lofig .lo-chk{{cursor:pointer}}
.lofig .lo-q,.lofig .lo-q2,.lofig .lo-r,.lofig .lo-rt{{pointer-events:none}}
.lofig.lo-hover .lo-chk:not(.lo-cur){{fill-opacity:.04;stroke-opacity:.12}}
.lofig.lo-hover .lo-r,.lofig.lo-hover .lo-rt{{opacity:.15}}
.lofig .lo-chk.lo-cur{{fill-opacity:.3;stroke-opacity:1;stroke-width:2.2}}
.lofig.lo-hover .lo-q:not(.lo-mem),
.lofig.lo-hover .lo-q2:not(.lo-mem){{opacity:.18}}
.lofig .lo-q.lo-mem{{stroke:{ACCENT};stroke-width:2}}
.lo-r{{stroke:var(--ink);stroke-width:1.6;stroke-dasharray:6 4;fill:none}}
.lo-rt{{fill:var(--ink);font-size:13px;font-family:'Space Mono',monospace;
paint-order:stroke;stroke:var(--soft);stroke-width:3.5px}}
.lolegend{{display:flex;flex-wrap:wrap;gap:14px;font-size:12.5px;
color:var(--mut);margin-top:8px;align-items:center}}
.lolegend .sw{{display:inline-block;width:11px;height:11px;border-radius:3px;
margin-right:5px;vertical-align:-1px;opacity:.55}}
.lolegend .dt{{display:inline-block;width:8px;height:8px;border-radius:50%;
background:var(--ink);margin-right:5px}}
.lolegend .rg{{display:inline-block;width:10px;height:10px;border-radius:50%;
border:1.5px solid var(--ink);margin-right:5px;vertical-align:-1px}}
.lofail{{color:var(--mut);margin-top:8px}}
details{{margin:8px 0}}summary{{cursor:pointer;color:var(--ac);font-size:14px}}
.cert-ok{{color:var(--ex);font-weight:600}}.cert-no{{color:var(--mut)}}
.ref{{display:flex;gap:16px;padding:16px 0;border-bottom:1px solid var(--ln);
font-size:15px;line-height:1.55;scroll-margin-top:16px}}
.ref:target{{background:var(--soft);border-radius:8px;padding:16px 12px}}
.refkey{{flex:0 0 auto;width:170px;font-family:ui-monospace,monospace;
font-size:12px;color:var(--ac);word-break:break-all;text-decoration:none}}
a.refkey:hover{{text-decoration:underline}}
.refbody{{flex:1 1 0;min-width:0}}
.refauth{{color:var(--mut)}}
.reftitle{{font-style:italic}}
.refmeta{{color:var(--mut)}}
.refcited{{font-size:12px;color:var(--mut);margin-top:8px;
display:flex;flex-wrap:wrap;gap:6px;align-items:center}}
.refcited a{{font-family:ui-monospace,monospace;font-size:11px;
color:var(--mut);background:var(--soft);border:1px solid var(--ln);
border-radius:5px;padding:1px 6px;white-space:nowrap;text-decoration:none}}
.refcited a:hover{{color:var(--ac);border-color:var(--ac)}}
@media(max-width:680px){{.ref{{flex-direction:column;gap:4px}}
.refkey{{width:auto}}}}
@media(max-width:880px){{.how{{grid-template-columns:1fr}}}}
.latest{{margin:40px 0 24px}}
.latestlist{{list-style:none;margin:10px 0 0;padding:0;
border:1px solid var(--ln);border-radius:12px;overflow:hidden}}
.latestlist li{{display:flex;align-items:center;gap:12px;flex-wrap:wrap;
padding:9px 14px;border-top:1px solid var(--ln);font-size:13.5px}}
.latestlist li:first-child{{border-top:0}}
.latestlist .lnkd{{font-size:13.5px;white-space:nowrap}}
.latestlist .lstar{{color:var(--ac);margin-left:-6px}}
.latestlist .lfam{{color:var(--mut)}}
.latestlist .lwho{{color:var(--fg);font-variant-numeric:tabular-nums}}
.latestlist .lorig{{font-size:11px;padding:2px 7px;border-radius:999px;
border:1px solid var(--ln);color:var(--mut)}}
.latestlist .lorig.literature{{background:#eef2ff;color:#3730a3;
border-color:#c7d2fe}}
.latestlist .ldate{{margin-left:auto;color:var(--mut);
font-variant-numeric:tabular-nums;white-space:nowrap}}
@media(max-width:560px){{.latestlist .ldate{{margin-left:0}}}}
"""

# The reader of the board's data file (site_board.board_rows_data): one record
# per row, its data attributes and a function that joins its cells' HTML. It
# touches no DOM, so site/test_lazy_board.py runs it under node.
BOARD_ROWS_JS = """
function boardRows(d){
 const at=(c,i)=>c.p+(c.u?c.u[c.i[i]]:c.v[i])+c.s;
 const names=Object.keys(d.attrs);
 return Array.from({length:d.n},(_,i)=>{
  const ds={};names.forEach(k=>{ds[k]=at(d.attrs[k],i);});
  return {ds,cells:()=>d.cells.map(c=>at(c,i)).join('')};});}
"""

JS = (
    BOARD_ROWS_JS
    + """
// Remember where the user was on the board when they open a code, so the
// detail page's "back to the board" link (and the browser back button) return
// to that spot rather than the top of the page.
document.addEventListener('click',e=>{
 if(e.target.closest('a[href^="codes/"],tr[data-href],circle.hit[data-code]'))
  sessionStorage.setItem('boardY', String(window.scrollY));
},true);
(function(){const y=sessionStorage.getItem('boardY');
 if(y!==null){sessionStorage.removeItem('boardY');
  requestAnimationFrame(()=>window.scrollTo(0, parseInt(y,10)));}})();
// Delegated: the board draws its rows as they are needed.
document.addEventListener('click',e=>{
 const r=e.target.closest('tr[data-href]');
 if(r&&!e.target.closest('a,button'))location.href=r.dataset.href;});
// Cross-highlight a code's table row and its chart dot together. Global (not
// scoped to one section) because the charts and the table now live in separate
// parts of the page.
(function(){
 const mark=(code,on)=>document.querySelectorAll('[data-code="'+code+'"]')
  .forEach(el=>el.classList.toggle('xh',on));
 // Hovering a chart point brings its table row into view by scrolling ONLY the
 // bounded table box, never the page, and only when the row is outside the box's
 // visible area, so a sweep over points never jumps the page.
 const reveal=code=>{
  const r=document.querySelector('tr[data-code="'+code+'"]');
  if(!r||r.offsetParent===null)return;
  const box=r.closest('.boardscroll');
  if(!box)return;
  const br=box.getBoundingClientRect(),rr=r.getBoundingClientRect();
  if(rr.top<br.top||rr.bottom>br.bottom)
   box.scrollTop+=(rr.top-br.top)-(box.clientHeight-rr.height)/2;
 };
 // One listener for the page: rows and chart points come and go.
 let cur=null;
 document.addEventListener('mouseover',e=>{
  const el=e.target.closest('[data-code]'),code=el?el.dataset.code:null;
  if(code===cur)return;
  if(cur!==null)mark(cur,false);
  cur=code;
  if(code===null)return;
  mark(code,true);
  if(el.tagName.toLowerCase()==='circle')reveal(code);});
})();
// Delegated so it survives the record chart re-rendering its own circles.
const tip=document.getElementById('tip');
if(tip){
 document.addEventListener('mouseover',e=>{
  const c=e.target.closest('.hit[data-tip]');if(!c)return;
  tip.textContent=c.getAttribute('data-tip');tip.classList.add('show');});
 document.addEventListener('mousemove',e=>{
  if(!tip.classList.contains('show'))return;
  let x=e.clientX+14,y=e.clientY+14;
  if(x+310>innerWidth)x=e.clientX-tip.offsetWidth-14;
  tip.style.left=x+'px';tip.style.top=y+'px';});
 document.addEventListener('mouseout',e=>{
  if(e.target.closest('.hit[data-tip]'))tip.classList.remove('show');});
}
document.addEventListener('click',e=>{
 const c=e.target.closest('.hit[data-code]');
 if(c)location.href='codes/'+c.getAttribute('data-code')+'.html';});
// Smart search over the unified board: space-separated terms, all must match.
// A term is either a comparison (n/k/d/w/eff with >= <= > < =) or free text
// matched against the code name, slug, type, and authors. 'record' keeps
// frontier records.
(function(){
 const board=document.getElementById('mainboard');
 const q=document.getElementById('boardsearch');
 if(!board||!q)return;
 const count=document.getElementById('boardcount');
 const tb=board.tBodies[0],box=board.closest('.boardscroll');
 const PAGE=+board.dataset.page;
 let TOTAL=+board.dataset.total;
 const asof=document.getElementById('asof');
 const clearasof=document.getElementById('clearasof');
 (function(){const p=new URLSearchParams(location.search).get('asof');
  if(p&&asof)asof.value=p;})();
 // Every row of the board, in display order: {ds: its data attributes, cells:
 // a function giving its HTML, rec: whether it is starred now}. A board of one
 // page has them all in the table. A longer one has its first page there and
 // the rest in a data file: rows stays null until something needs them. If the
 // site was deployed again after this page was opened, the file holds a newer
 // board (ahead: true). The table then shows that board alone and never mixes
 // in the served rows.
 let rows=null,ahead=false;
 if(tb.rows.length===TOTAL)rows=[...tb.rows].map(tr=>{
  const h=tr.innerHTML;return row({...tr.dataset},()=>h);});
 function row(ds,cells){return {ds,cells,rec:ds.record==='1'};}
 let waiting=[],queued=false;
 function withRows(then){
  if(rows){then();return;}
  waiting.push(then);
  if(waiting.length>1)return;
  if(count)count.textContent='loading '+TOTAL+' codes\\u2026';
  pageFile('boardrows').then(f=>{
   // a newer deploy may also have changed the columns; this page's header and
   // filters then do not fit its rows
   if(!f.same&&f.data.cols!==board.dataset.cols)return pageData('boardrows');
   rows=boardRows(f.data).map(r=>row(r.ds,r.cells));
   ahead=!f.same;TOTAL=rows.length;
   const run=waiting;waiting=[];run.forEach(f=>f());
  }).catch(err=>{waiting=[];queued=false;console.error(err);
   if(count)count.textContent=pageDataError(err,'the full table');});}
 // Reaching for a control is the first sign the data will be needed.
 ['focusin','pointerdown'].forEach(ev=>document.getElementById('board')
  .addEventListener(ev,()=>{if(!rows)pageFile('boardrows').catch(()=>{});}));
 // Phones render the rows as cards in normal page flow (no bounded scroll
 // box), so the full list buried the leaderboard below it (issue #336): show
 // the first few and a "Show all" button. The cap lives here, not in CSS,
 // because it applies to the unfiltered list only.
 const showall=document.getElementById('showall');
 const cardsmq=matchMedia('(max-width:820px)');
 const CARDCAP=10;
 let allcards=false;
 const wlo=document.getElementById('wlo'),whi=document.getElementById('whi');
 const wfill=document.getElementById('wffill'),wval=document.getElementById('wfval');
 const WMIN=wlo?+wlo.min:0,WMAX=wlo?+wlo.max:0,wspan=(WMAX-WMIN)||1;
 const dlo=document.getElementById('dlo'),dhi=document.getElementById('dhi');
 const dfill=document.getElementById('dffill'),dval=document.getElementById('dfval');
 const DMIN=dlo?+dlo.min:0,DMAX=dlo?+dlo.max:0,dspan=(DMAX-DMIN)||1;
 const nlo=document.getElementById('nlo'),nhi=document.getElementById('nhi');
 const nfill=document.getElementById('nffill'),nval=document.getElementById('nfval');
 const NMIN=nlo?+nlo.min:0,NMAX=nlo?+nlo.max:0,nspan=(NMAX-NMIN)||1;
 const klo=document.getElementById('klo'),khi=document.getElementById('khi');
 const kfill=document.getElementById('kffill'),kval=document.getElementById('kfval');
 const KMIN=klo?+klo.min:0,KMAX=klo?+klo.max:0,kspan=(KMAX-KMIN)||1;
 const lit=document.getElementById('littoggle');
 // swaps toggle (issue #1847): the heuristic routing-cost column is optional.
 // It also comes on by itself when the table is filtered to an unrestricted
 // cell in which some code ships a layout, the case the number was made for.
 const rtog=document.getElementById('routetoggle');
 // The filters as the page loaded them: defaultValue is the markup's value
 // attribute, so a browser restoring form state on reload does not move the
 // baseline. Used by the card cap, and to tell whether the served rows fit.
 function atdefault(){
  const same=el=>!el||el.value===el.defaultValue;
  return !q.value.trim()&&same(wlo)&&same(whi)&&same(dlo)&&same(dhi)
   &&same(nlo)&&same(nhi)&&same(klo)&&same(khi)
   &&!(lit&&lit.classList.contains('active'));}
 // asym: X/Z distance asymmetry, so biased-noise candidates can
 // be pulled out by a threshold of the reader's choosing until the board
 // defines a label for them.
 // What the table lists: the frontier, or all codes (issue #17480). all is the
 // reader's own choice of all codes and lasts until they choose again. once
 // holds for the search in the box only: true when they asked for its frontier,
 // false for a link or a cell count that names a set of codes. With neither,
 // the table is on the frontier, unless a term looks for a particular code or
 // names a set that is not cut from it: searching must not come back empty
 // because of what the page opens on.
 const vfront=document.getElementById('viewfront'),vall=document.getElementById('viewall');
 let all=false,once=null;
 // the terms that narrow a list; every other text is a name, a slug, an author
 const narrows=/^([a-z]+[<>=].*|record|frontier|exact|certified|bounded|partial|upper-bound|unproven|circuit|(with|no)-(circuit|layout)|with-gates|gate-.*|modular|literature|submitted|2d-local|reached|unreached)$/;
 const tabterms=new Set([...document.querySelectorAll('.ttab')].map(t=>t.dataset.q));
 const terms=()=>q.value.toLowerCase().trim().split(/\\s+/).filter(Boolean);
 const others=l=>l.filter(t=>!narrows.test(t)&&!tabterms.has(t));
 function onfront(){
  if(all)return false;
  return once!==null?once:!others(terms()).length;}
 // The loaded weight cap would hide a heavy code from a search for it just the
 // same. The slider opens for such a search and closes after it, unless the
 // reader has moved it.
 let opened=false;
 function openweight(){
  if(!wlo||!whi)return;
  const find=others(terms()).some(t=>!/^(ler|circuit|exact)-record$|^cell:/.test(t));
  if(find&&!opened&&wlo.value===wlo.defaultValue&&whi.value===whi.defaultValue){
   opened=true;whi.value=WMAX;wpaint();}
  else if(!find&&opened){opened=false;whi.value=whi.defaultValue;wpaint();}}
 function viewpaint(){const f=onfront();
  if(vfront)vfront.setAttribute('aria-pressed',f);
  if(vall)vall.setAttribute('aria-pressed',!f);}
 // The choice goes in the URL with the search it was made on, so the link
 // opens on the same view, and leaves it when another search takes its place. A link without it means what it always has: the
 // board as it opens, or with ?q= every code that matches.
 function syncview(){
  try{const u=new URL(location.href),f=q.value.trim();
   if(f)u.searchParams.set('q',f);else u.searchParams.delete('q');
   if(all)u.searchParams.set('view','all');
   else if(f&&once)u.searchParams.set('view','frontier');
   else u.searchParams.delete('view');
   history.replaceState(null,'',u);}catch(e){}}
 // A search typed or picked since is not in the URL, so neither is the one before.
 function unlinkview(){
  try{const u=new URL(location.href);
   if(!u.searchParams.has('q')&&!u.searchParams.has('view'))return;
   u.searchParams.delete('q');u.searchParams.delete('view');
   history.replaceState(null,'',u);}catch(e){}}
 if(vfront)vfront.addEventListener('click',()=>{all=false;once=true;syncview();
  // back on the view the page was served with, and nothing drawn over it yet
  if(pristine&&atdefault()&&!(asof&&asof.value)){viewpaint();served();}else apply();});
 if(vall)vall.addEventListener('click',()=>{all=true;once=null;syncview();apply();});
 const cmp=/^(n|k|d|w|eff|f|g|geo|swaps|route|ler|asym)(>=|<=|>|<|=)(-?\\d+(?:\\.\\d+)?(?:e-?\\d+)?)$/;
 function term(r,t){
  const m=t.match(cmp);
  if(m){const key=(m[1]==='f'||m[1]==='g')?'geo':(m[1]==='swaps'?'route':m[1]);
   const x=parseFloat(r.ds[key]),v=parseFloat(m[3]);
   if((key==='geo'||key==='route'||key==='ler')&&x<0)return false;
   switch(m[2]){case'>=':return x>=v;case'<=':return x<=v;
    case'>':return x>v;case'<':return x<v;default:return x===v;}}
  if(t==='record'||t==='frontier')return r.rec;
  // the (n, k, LER) frontier, separate from the record star
  if(t==='ler-record')return r.ds.lrec==='1';
  // the circuit tier's (n, k, d_circ, w) frontier (issue #7829), separate again
  if(t==='circuit-record')return r.ds.crec==='1';
  // the frontier over exact distances alone (issue #17480): not a subset of
  // the record star, since an upper bound may dominate an exact distance
  if(t==='exact-record')return r.ds.erec==='1';
  // Distance provenance. 'exact' keeps only entries whose distance is proved
  // by a committed certificate; 'upper-bound' keeps the rest, which are the
  // ones a refutation could still move.
  if(t==='exact'||t==='certified')return r.ds.tier==='exact';
  // 'bounded': a proven lower bound below the witness (partial certificate)
  if(t==='bounded'||t==='partial')return r.ds.tier!=='exact'&&+r.ds.dlb>=2;
  if(t==='upper-bound'||t==='unproven')return r.ds.tier!=='exact';
  // Search reach (verify/search_reach.py): whether CI's own searches ever came
  // down to the claimed d. Matched on the row's flag, since 'reached' is a
  // substring of 'unreached'.
  if(t==='unreached')return r.ds.reach==='unreached';
  if(t==='reached')return r.ds.reach==='reached';
  // Circuit tier (issue #731). 'with-circuit' keeps the entries that ship
  // verified syndrome-extraction memory circuits (the gear chip); the plain
  // 'circuit' alias is what people type. Matched on the row's flag rather
  // than the search blob so 'no-circuit' cannot substring-match the rest.
  if(t==='with-circuit'||t==='circuit')return r.ds.circ==='1';
  if(t==='no-circuit')return r.ds.circ!=='1';
  // cell:<locality>~<weight> keeps only the members of one primary-track cell,
  // honoring nesting via the row's precomputed data-cells list.
  if(t.slice(0,5)==='cell:')return (' '+(r.ds.cells||'')+' ').indexOf(' '+t.slice(5)+' ')>=0;
  if(r.hay===undefined)r.hay=(r.ds.name+' '+r.ds.tracks+' '+r.ds.auth+' '+(r.ds.model||'')+' '+(r.ds.date||'')).toLowerCase();
  // a slug is looked for by a term with a digit in it, as every slug has: a few
  // also spell out a family, which the family's own term does not mean
  return r.hay.indexOf(t)>=0||/\\d/.test(t)&&r.ds.code.toLowerCase().indexOf(t)>=0;
 }
 // dual-handle weight slider: bounds are the lower/upper of the two handles
 // (taken symmetrically so the handles may cross without sticking).
 function wbounds(){if(!wlo||!whi)return[-Infinity,Infinity];
  return[Math.min(+wlo.value,+whi.value),Math.max(+wlo.value,+whi.value)];}
 function wpaint(){const b=wbounds();
  if(wfill){wfill.style.left=((b[0]-WMIN)/wspan*100)+'%';
   wfill.style.width=((b[1]-b[0])/wspan*100)+'%';}
  if(wval)wval.textContent=(b[0]===b[1])?(''+b[0]):(b[0]+'\\u2013'+b[1]);}
 function dbounds(){if(!dlo||!dhi)return[-Infinity,Infinity];
  return[Math.min(+dlo.value,+dhi.value),Math.max(+dlo.value,+dhi.value)];}
 function dpaint(){const b=dbounds();
  if(dfill){dfill.style.left=((b[0]-DMIN)/dspan*100)+'%';
   dfill.style.width=((b[1]-b[0])/dspan*100)+'%';}
  if(dval)dval.textContent=(b[0]===b[1])?(''+b[0]):(b[0]+'\\u2013'+b[1]);}
 function nbounds(){if(!nlo||!nhi)return[-Infinity,Infinity];
  return[Math.min(+nlo.value,+nhi.value),Math.max(+nlo.value,+nhi.value)];}
 function npaint(){const b=nbounds();
  if(nfill){nfill.style.left=((b[0]-NMIN)/nspan*100)+'%';
   nfill.style.width=((b[1]-b[0])/nspan*100)+'%';}
  if(nval)nval.textContent=(b[0]===b[1])?(''+b[0]):(b[0]+'\\u2013'+b[1]);}
 function kbounds(){if(!klo||!khi)return[-Infinity,Infinity];
  return[Math.min(+klo.value,+khi.value),Math.max(+klo.value,+khi.value)];}
 function kpaint(){const b=kbounds();
  if(kfill){kfill.style.left=((b[0]-KMIN)/kspan*100)+'%';
   kfill.style.width=((b[1]-b[0])/kspan*100)+'%';}
  if(kval)kval.textContent=(b[0]===b[1])?(''+b[0]):(b[0]+'\\u2013'+b[1]);}
 let view=[],drawn=0,pristine=true;
 // The table row of one entry. It carries the data attributes the server
 // writes, so a drawn row and a served one are the same element.
 function tr(r){
  const el=document.createElement('tr');
  if(r.rec)el.className='fr';
  Object.assign(el.dataset,r.ds);
  el.dataset.record=r.rec?'1':'0';
  el.innerHTML=r.cells();
  const s=starsFor&&el.querySelector('td.star');
  if(s){s.innerHTML=r.rec?'&#9733;':'';
   s.title=r.rec?'record: Pareto-best among codes dated on or before '+starsFor+', using their current parameters (board-relative, not a literature record)':'';}
  return el;}
 function draw(k){
  const f=document.createDocumentFragment();
  view.slice(drawn,drawn+k).forEach(r=>f.appendChild(tr(r)));
  tb.appendChild(f);drawn=tb.rows.length;}
 // Draw the next page of rows when the last one drawn comes within a screen or
 // so of view, in the scrolling box or, for phone cards, in the page itself.
 function more(){
  if(iscapped()||drawn>=view.length&&!pristine)return;
  // what is left below: in the box where it scrolls, else in the page
  const left=box.scrollHeight>box.clientHeight+1?box.scrollHeight-box.scrollTop-box.clientHeight
   :board.getBoundingClientRect().bottom-innerHeight;
  if(left>600)return;
  if(!pristine){draw(PAGE);return;}
  if(tb.rows.length>=+board.dataset.shown)return;
  // still the served rows: they are the head of this very view, unless the
  // file is a newer board's, whose first rows then take their place
  withRows(()=>{if(!pristine)return;
   const n=tb.rows.length,y=box.scrollTop;refilter();pristine=false;
   if(!ahead){drawn=n;draw(PAGE);return;}
   tb.replaceChildren();drawn=0;draw(n+PAGE);box.scrollTop=y;});}
 box.addEventListener('scroll',more,{passive:true});
 addEventListener('scroll',more,{passive:true});
 // Collapse only the unfiltered mobile card list; any narrowing shows every
 // match (some may sit past the cap). Unfiltered is every row shown, or the
 // filters as the page loaded them, on the frontier or on all codes: the
 // weight slider starts at BOARD_DEFAULT_W (#2132), so the loaded view already hides rows and the
 // every-row test alone never held at load, which put every card within
 // the default weight on a phone (issue #3931).
 let shown=+board.dataset.shown;
 function iscapped(){
  return !!showall&&cardsmq.matches&&!allcards&&(shown===TOTAL||atdefault());}
 // Everything around the table that depends on what is shown.
 function labels(){
  const capped=iscapped(),ao=asof?asof.value:'';
  if(showall){showall.style.display=capped?'':'none';
   if(capped)showall.textContent='Show all '+shown+' codes';}
  if(count)count.textContent=shown+(shown===TOTAL?'':' of '+TOTAL)+' codes'
   +(ao?' (as of '+ao+')':'');
  var chip=document.getElementById('qchip');
  if(chip){var f=q.value.trim();
   chip.style.display=f?'':'none';
   if(f)chip.innerHTML='filtered: '+f.replace(/</g,'&lt;')+' <b>&times; clear</b>';}}
 function refilter(){
  const toks=terms(),front=onfront();
  const wb=wbounds(),db=dbounds(),nb=nbounds(),kb=kbounds();
  const litOn=lit&&lit.classList.contains('active');
  const ao=asof?asof.value:'';
  if(ao!==starsFor)starsAsOf(ao);
  // A slider ends at the largest value of the board the page was built from. A
  // handle at its end means no limit, so a newer row past it counts as at it.
  const within=(x,b,lo,hi)=>{const v=Math.min(hi,Math.max(lo,x));return v>=b[0]&&v<=b[1];};
  const match=rows.filter(r=>{
   return within(+r.ds.w,wb,WMIN,WMAX)&&within(+r.ds.d,db,DMIN,DMAX)
    &&within(+r.ds.n,nb,NMIN,NMAX)&&within(+r.ds.k,kb,KMIN,KMAX)
    &&(!litOn||r.ds.origin==='literature')&&toks.every(t=>term(r,t))
    &&(!ao||!!r.ds.date&&r.ds.date<=ao);});
  const best=match.filter(r=>r.rec);
  view=front?best:match;
  shown=view.length;
  // what each side of the control would list, with the other filters as they are
  [['viewfrontn',best],['viewalln',match]].forEach(([id,l])=>{
   const el=document.getElementById(id);if(el)el.textContent=l.length;});
  const cellTok=toks.find(t=>t.slice(0,18)==='cell:unrestricted~');
  const anyRoute=view.some(r=>+r.ds.route>=0);
  board.classList.toggle('showroute',
   (rtog&&rtog.classList.contains('active'))||(!!cellTok&&anyRoute));
  labels();}
 // Show what the controls say. They are read when the rows are in, so whatever
 // changed while the data loaded is part of the same redraw.
 function apply(){
  viewpaint();
  if(queued)return;
  queued=true;
  withRows(()=>{
   queued=false;refilter();pristine=false;
   tb.replaceChildren();drawn=0;box.scrollTop=0;
   draw(iscapped()?CARDCAP:PAGE);});}
 // The table as served, before any control moved: nothing to fetch, only the
 // phone's card cap to apply to the rows that are here.
 function served(){
  const capped=iscapped();
  [...tb.rows].forEach((r,i)=>{r.style.display=capped&&i>=CARDCAP?'none':'';});
  labels();}
 function refresh(){if(pristine)served();else apply();}
 const collate=new Intl.Collator().compare;
 board.querySelectorAll('th[data-c]').forEach(th=>{
  let asc=true;
  th.addEventListener('click',()=>{
   const c=th.dataset.c,up=asc;asc=!asc;
   const num=th.classList.contains('num')||th.hasAttribute('data-num');
   withRows(()=>{
    rows.sort((a,b)=>{let x=a.ds[c],y=b.ds[c];
     if(num){x=parseFloat(x);y=parseFloat(y);return up?x-y:y-x;}
     return up?collate(''+x,''+y):collate(''+y,''+x);});
    apply();});});});
 function syncAsOfUrl(v){
  try{const u=new URL(location.href);
   if(v)u.searchParams.set('asof',v);
   else u.searchParams.delete('asof');
   history.replaceState(null,'',u);}catch(e){}}
 function clearall(){q.value='';
  document.querySelectorAll('.ttab').forEach(t=>
   t.classList.toggle('active',t.dataset.q==='')); resetsliders();
  if(asof)asof.value='';
  once=null;
  syncAsOfUrl('');syncview();
  apply();}
 var chipEl=document.getElementById('qchip');
 if(chipEl)chipEl.addEventListener('click',clearall);
 var clrEl=document.getElementById('clearfilters');
 if(clrEl)clrEl.addEventListener('click',clearall);
 // typing syncs the active tab (the one whose filter term matches, else none).
 q.addEventListener('input',()=>{
  once=null;unlinkview();openweight();
  document.querySelectorAll('.ttab').forEach(t=>
   t.classList.toggle('active', t.dataset.q===q.value.trim()));
  apply();});
 document.querySelectorAll('.ttab').forEach(p=>{
  p.addEventListener('click',()=>{
   document.querySelectorAll('.ttab').forEach(t=>t.classList.remove('active'));
   p.classList.add('active');
   q.value=p.dataset.q;once=null;unlinkview();openweight();
   // the All tab (empty filter) also resets every range slider.
   if(p.dataset.q===''){resetsliders();}
   apply();});});
 function resetsliders(){
  opened=false;
  if(wlo&&whi){wlo.value=WMIN;whi.value=WMAX;wpaint();}
  if(dlo&&dhi){dlo.value=DMIN;dhi.value=DMAX;dpaint();}
  if(nlo&&nhi){nlo.value=NMIN;nhi.value=NMAX;npaint();}
  if(klo&&khi){klo.value=KMIN;khi.value=KMAX;kpaint();}
  if(lit)lit.classList.remove('active');}
 // Historical portal: recompute frontier (record) stars for the board as of a
 // given date. Only codes dated on or before `ao` participate; the Pareto rule
 // mirrors site/build.py's compute_records() (per cell + per code type).
 let starsFor='';
 function dominates(a,b){
  return a.n<=b.n && a.k>=b.k && a.d>=b.d && a.w<=b.w &&
   (a.n<b.n || a.k>b.k || a.d>b.d || a.w<b.w);}
 function histPareto(list){
  const front=new Set();
  for(let i=0;i<list.length;i++){
   let dom=false;
   for(let j=0;j<list.length;j++){
    if(i===j)continue;
    if(dominates(list[j],list[i])){dom=true;break;}
   }
   if(!dom)front.add(list[i].row);
  }
  return front;
 }
 // starsFor is the date the stars are computed for, '' for the board's own.
 function starsAsOf(ao){
  starsFor=ao;
  if(!ao){rows.forEach(r=>{r.rec=r.ds.record==='1';});return;}
  const visible=rows.filter(r=>r.ds.date && r.ds.date<=ao);
  const recordSet=new Set();
  const point=r=>({row:r,n:+r.ds.n,k:+r.ds.k,d:+r.ds.d,w:+r.ds.w});
  const cells=new Set();
  visible.forEach(r=>(r.ds.cells||'').split(/\\s+/).filter(Boolean)
   .forEach(c=>cells.add(c)));
  cells.forEach(cell=>{
   const list=visible.filter(r=>(' '+(r.ds.cells||'')+' ')
     .indexOf(' '+cell+' ')>=0).map(point);
   histPareto(list).forEach(r=>recordSet.add(r));
  });
  const types=new Set(visible.map(r=>r.ds.ct||'CSS'));
  types.forEach(ct=>{
   const list=visible.filter(r=>(r.ds.ct||'CSS')===ct).map(point);
   histPareto(list).forEach(r=>recordSet.add(r));
  });
  rows.forEach(r=>{r.rec=recordSet.has(r);});
 }
 // Primary-tracks grid: a cell's code-count chip filters the table to that
 // (locality x weight) cell and scrolls it into view.
 document.querySelectorAll('[data-cell]').forEach(b=>{
  b.addEventListener('click',()=>{
   document.querySelectorAll('.ttab').forEach(t=>t.classList.remove('active'));
   resetsliders();q.value='cell:'+b.dataset.cell;
   // the button counts every code of the cell, so that is what it lists
   once=false;unlinkview();apply();
   const bd=document.getElementById('board');
   if(bd)bd.scrollIntoView({behavior:'smooth'});});});
 if(lit)lit.addEventListener('click',()=>{lit.classList.toggle('active');apply();});
 if(asof)asof.addEventListener('change',()=>{
   syncAsOfUrl(asof.value);
   apply();});
 if(clearasof){clearasof.addEventListener('click',()=>{
   if(asof)asof.value='';
   syncAsOfUrl('');
   apply();});}
 if(rtog)rtog.addEventListener('click',()=>{rtog.classList.toggle('active');apply();});
 if(wlo&&whi){wlo.addEventListener('input',()=>{opened=false;wpaint();apply();});
  whi.addEventListener('input',()=>{opened=false;wpaint();apply();});wpaint();}
 if(dlo&&dhi){dlo.addEventListener('input',()=>{dpaint();apply();});
  dhi.addEventListener('input',()=>{dpaint();apply();});dpaint();}
 if(nlo&&nhi){nlo.addEventListener('input',()=>{npaint();apply();});
  nhi.addEventListener('input',()=>{npaint();apply();});npaint();}
 if(klo&&khi){klo.addEventListener('input',()=>{kpaint();apply();});
  khi.addEventListener('input',()=>{kpaint();apply();});kpaint();}
 // ?q=... deep-links a search (used by the contributor leaderboard counts).
 // A deep link names a set of codes; the default weight cap must not clip it.
 // Without a view of its own it is over all codes, as before there was one.
 const up=new URLSearchParams(location.search),uq=up.get('q'),uv=up.get('view');
 all=uv==='all';
 if(uq){q.value=uq;resetsliders();once=all?null:uv==='frontier';
  document.querySelectorAll('.ttab').forEach(t=>
   t.classList.toggle('active', t.dataset.q===uq));
  const bd=document.getElementById('board');
  if(bd)bd.scrollIntoView();}
 if(showall)showall.addEventListener('click',()=>{allcards=true;refresh();});
 // Crossing the card-layout breakpoint must re-run the cap: rows hidden by it
 // would otherwise stay hidden as desktop table rows (and vice versa).
 if(cardsmq.addEventListener)cardsmq.addEventListener('change',refresh);
 // Rows already here, or controls that do not say what was served (a deep
 // link, form state the browser restored): draw. Otherwise the page is right.
 if(rows||!atdefault()||!onfront()||(asof&&asof.value))apply();else served();
})();

"""
)


# The script every code page loads, served once as docs/detail.js: the
# copy-link buttons, and the two parts of a code page that are drawn in the
# browser from the code's own JSON (codes/<slug>.json, already served for
# download) instead of being written into every page a second time:
#
#   - the layout figure: `layout_figure` writes an empty <svg class=lofig
#     data-json=...> of the right size, and `layoutGeometry` below computes
#     the marks, the same reading of the layout the page used to carry;
#   - the matrix blocks: `rows_block` writes a collapsed <details data-rows=...>
#     and `rowsText` fills it the first time it is opened.
#
# The JSON is fetched once per page, when a figure is present or a block is
# first opened. Everything read from it reaches the page as a number in an
# attribute or as text content, never as markup.
#
# `layoutGeometry` and `rowsText` touch no DOM, and the script exports them
# when it is loaded as a module, so site/test_detail_js.py runs them under
# node against a Python reference.
DETAIL_JS = r"""(function(){
"use strict";
var numeric=function(a,b){return a-b;};
// a pixel coordinate to one decimal
function num(v){return Math.round(v*10)/10;}
function supp(s){return "["+s.join(",")+"]";}
function pauliString(g,n){
  var xs=new Set(g.X),zs=new Set(g.Z),out="";
  for(var q=0;q<n;q++)out+=xs.has(q)?(zs.has(q)?"Y":"X"):(zs.has(q)?"Z":"I");
  return out;
}
function pauliSparse(g){
  var xs=new Set(g.X),zs=new Set(g.Z);
  var qs=Array.from(new Set(g.X.concat(g.Z))).sort(numeric);
  if(!qs.length)return "I";
  return qs.map(function(q){return (xs.has(q)?(zs.has(q)?"Y":"X"):"Z")+q;}).join(" ");
}
// The text of one matrix block, one row per line: H_X or H_Z as sparse
// supports, or a stabilizer code's generators as Pauli strings, as sparse
// Pauli terms, or as symplectic rows (A | B).
function rowsText(doc,kind){
  var ck=doc.checks;
  if(kind==="X"||kind==="Z")return ck[kind].map(supp).join("\n");
  if(kind==="pauli")return ck.S.map(function(g){return pauliString(g,doc.n);}).join("\n");
  if(kind==="sparse")return ck.S.map(pauliSparse).join("\n");
  if(kind==="symplectic")return ck.S.map(function(g){return "X: "+supp(g.X)+"  Z: "+supp(g.Z);}).join("\n");
  return null;
}
// The marks of the layout figure, or null when the document has no planar
// layout with one point per qubit. Scale and padding repeat layout_figure's
// arithmetic, so the marks land inside the viewBox the page already carries.
function layoutGeometry(doc){
  var loc=doc.locality;
  if(!loc||!Array.isArray(loc.coordinates)||loc.coordinates.length!==doc.n)return null;
  var coords=[],i;
  for(i=0;i<loc.coordinates.length;i++){
    var c=loc.coordinates[i];
    if(!Array.isArray(c)||c.length!==2)return null;
    var px=Number(c[0]),py=Number(c[1]);
    if(!isFinite(px)||!isFinite(py))return null;
    coords.push([px,py]);
  }
  // a stabilizer code has one kind of check: every generator drawn over its
  // qubit support (a Y factor is one qubit), in the style of an X check
  var stab=doc.code_type==="stabilizer",X,Z,selfdual=false;
  if(stab){
    X=doc.checks.S.map(function(g){return Array.from(new Set(g.X.concat(g.Z))).sort(numeric);});
    Z=[];
  }else{
    X=doc.checks.X;Z=doc.checks.Z;
    var canon=function(H){return H.map(function(s){return s.slice().sort(numeric).join(",");}).sort().join(";");};
    selfdual=canon(X)===canon(Z);
  }
  var groups=[["lo-x",X]];
  if(!stab&&!selfdual)groups.push(["lo-z",Z]);
  var all=X.concat(Z);
  for(i=0;i<all.length;i++)for(var j=0;j<all[i].length;j++)if(!coords[all[i][j]])return null;

  // coordinate units -> px, clamped so tiny codes don't balloon and large
  // ones stay legible; y flipped (SVG y grows downward)
  var minx=Infinity,maxx=-Infinity,miny=Infinity,maxy=-Infinity;
  coords.forEach(function(p){
    if(p[0]<minx)minx=p[0];if(p[0]>maxx)maxx=p[0];
    if(p[1]<miny)miny=p[1];if(p[1]>maxy)maxy=p[1];
  });
  var wu=(maxx-minx)||1,hu=(maxy-miny)||1;
  var S=Math.min(84,Math.max(24,560/Math.max(wu,hu))),pad=26;
  var W=wu*S+2*pad,H=hu*S+2*pad;
  var T=function(p){return [num((p[0]-minx)*S+pad),num(H-((p[1]-miny)*S+pad))];};

  // the pair attaining the interaction radius (the verifier's r)
  var rBest=0,rPair=null;
  all.forEach(function(sup){
    for(var a=0;a<sup.length;a++)for(var b=a+1;b<sup.length;b++){
      var p=coords[sup[a]],q=coords[sup[b]],dd=Math.hypot(p[0]-q[0],p[1]-q[1]);
      if(dd>rBest){rBest=dd;rPair=[p,q];}
    }
  });

  // site index for the hover interaction: a check names the sites its qubits
  // occupy and every dot names its own site, so hovering needs no geometry
  var siteId=new Map(),sites=[];
  var key=function(p){return p[0]+","+p[1];};
  coords.forEach(function(p){
    var k=key(p);
    if(!siteId.has(k)){siteId.set(k,sites.length);sites.push({p:p,m:0});}
    sites[siteId.get(k)].m++;
  });

  var shapes=[];
  groups.forEach(function(gr){gr[1].forEach(function(sup){
    if(sup.length<2)return;
    var pts=sup.map(function(q){return coords[q];});
    var ids=Array.from(new Set(pts.map(function(p){return siteId.get(key(p));}))).sort(numeric).join(" ");
    if(pts.length===2){
      var a=T(pts[0]),b=T(pts[1]);
      shapes.push({tag:"line",cls:gr[0],sites:ids,x1:a[0],y1:a[1],x2:b[0],y2:b[1]});
      return;
    }
    var cx=0,cy=0;
    pts.forEach(function(p){cx+=p[0];cy+=p[1];});
    cx/=pts.length;cy/=pts.length;
    var ordered=pts.map(function(p){return [Math.atan2(p[1]-cy,p[0]-cx),p];}).sort(function(u,v){return u[0]-v[0];});
    shapes.push({tag:"polygon",cls:gr[0],sites:ids,
      points:ordered.map(function(u){var t=T(u[1]);return t[0]+","+t[1];}).join(" ")});
  });});

  // a dot per site, a ring where layers stack more than one qubit
  var rq=num(Math.min(6,Math.max(2.6,S*0.11))),dots=[];
  sites.forEach(function(s,sid){
    var t=T(s.p);
    if(s.m>1)dots.push({cls:"lo-q2",s:sid,cx:t[0],cy:t[1],r:num(rq+3.2)});
    dots.push({cls:"lo-q",s:sid,cx:t[0],cy:t[1],r:rq});
  });

  // the radius pair goes on top: on a dense figure it is the one thing the
  // reader must still be able to find
  var rline=null;
  if(rPair){
    var e1=T(rPair[0]),e2=T(rPair[1]),tx=(e1[0]+e2[0])/2,ty=(e1[1]+e2[1])/2,start=tx<W/2;
    rline={x1:e1[0],y1:e1[1],x2:e2[0],y2:e2[1],tx:num(tx+(start?10:-10)),ty:num(ty-8),
      anchor:start?"start":"end",r:rBest,label:"r = "+Number(rBest.toPrecision(4))};
  }
  return {W:W,H:H,shapes:shapes,dots:dots,rline:rline};
}
if(typeof module!=="undefined"&&module.exports)
  module.exports={layoutGeometry:layoutGeometry,rowsText:rowsText};
if(typeof document==="undefined")return;

// the hover texts every code page repeats: served once here, named in the page
var TIPS=__TIPS__;
document.querySelectorAll("[data-t]").forEach(function(el){
  var tip=TIPS[el.dataset.t];
  if(tip)el.title=tip;
});

document.querySelectorAll("[data-copy]").forEach(function(b){
  b.addEventListener("click",function(){
    navigator.clipboard.writeText(b.dataset.copy);
    var o=b.innerHTML;
    plausible("Result Link Copied");
    b.innerHTML="✓";b.title="link copied";
    setTimeout(function(){b.innerHTML=o;b.title="Copy link";},1400);
  });
});

// the code's JSON, fetched once per page however many parts ask for it
var docs={};
function load(url){
  if(!docs[url])docs[url]=fetch(url).then(function(r){
    if(!r.ok)throw new Error("HTTP "+r.status);
    return r.json();
  }).catch(function(err){delete docs[url];throw err;});
  return docs[url];
}

var SVG="http://www.w3.org/2000/svg";
function mark(tag,attrs){
  var el=document.createElementNS(SVG,tag);
  for(var k in attrs)el.setAttribute(k,attrs[k]);
  return el;
}
function draw(svg,g){
  var f=document.createDocumentFragment();
  g.shapes.forEach(function(s){
    f.appendChild(s.tag==="line"
      ?mark("line",{"class":"lo-chk "+s.cls,"data-sites":s.sites,x1:s.x1,y1:s.y1,x2:s.x2,y2:s.y2})
      :mark("polygon",{"class":"lo-chk "+s.cls,"data-sites":s.sites,points:s.points}));
  });
  g.dots.forEach(function(d){
    f.appendChild(mark("circle",{"class":d.cls,"data-s":d.s,cx:d.cx,cy:d.cy,r:d.r}));
  });
  if(g.rline){
    var r=g.rline;
    f.appendChild(mark("line",{"class":"lo-r",x1:r.x1,y1:r.y1,x2:r.x2,y2:r.y2}));
    var t=mark("text",{"class":"lo-rt",x:r.tx,y:r.ty,"text-anchor":r.anchor});
    t.textContent=r.label;
    f.appendChild(t);
  }
  svg.appendChild(f);
}
// hover a check to isolate its member qubits (membership is corner-hood,
// which overlapping polygons obscure); click pins the selection for touch
// devices
function interact(svg){
  var dots={};
  svg.querySelectorAll("[data-s]").forEach(function(d){
    (dots[d.dataset.s]=dots[d.dataset.s]||[]).push(d);
  });
  var pin=null;
  var clear=function(){
    svg.classList.remove("lo-hover");
    svg.querySelectorAll(".lo-cur,.lo-mem").forEach(function(e){e.classList.remove("lo-cur","lo-mem");});
  };
  var show=function(el){
    clear();svg.classList.add("lo-hover");el.classList.add("lo-cur");
    el.dataset.sites.split(" ").forEach(function(s){
      (dots[s]||[]).forEach(function(d){d.classList.add("lo-mem");});
    });
  };
  svg.querySelectorAll(".lo-chk").forEach(function(el){
    el.addEventListener("mouseenter",function(){if(!pin)show(el);});
    el.addEventListener("mouseleave",function(){if(!pin)clear();});
    // click cycles through ALL checks under the cursor (topmost first), so a
    // polygon buried under later-drawn ones is still reachable; click empty
    // space to release
    el.addEventListener("click",function(e){
      e.stopPropagation();
      var stack=document.elementsFromPoint(e.clientX,e.clientY).filter(function(x){
        return x.classList&&x.classList.contains("lo-chk")&&svg.contains(x);
      });
      if(!stack.length)return;
      var i=pin?stack.indexOf(pin):-1;
      pin=stack[(i+1)%stack.length];show(pin);
    });
  });
  svg.addEventListener("click",function(){if(pin){pin=null;clear();}});
}
document.querySelectorAll("svg.lofig[data-json]").forEach(function(svg){
  load(svg.dataset.json).then(function(doc){
    var g=layoutGeometry(doc);
    if(!g)throw new Error("no planar layout");
    draw(svg,g);interact(svg);
  }).catch(function(){
    var note=document.createElement("div");
    note.className="kv lofail";
    note.textContent="The figure could not be drawn from this code’s JSON. "
      +"The download JSON link further down the page has the coordinates and checks.";
    svg.parentNode.insertBefore(note,svg.nextSibling);
  });
});
document.querySelectorAll("details[data-rows]").forEach(function(d){
  var box=d.querySelector(".wit");
  d.addEventListener("toggle",function(){
    if(!d.open||d.dataset.filled)return;
    d.dataset.filled="1";
    box.textContent="loading…";
    load(d.dataset.json).then(function(doc){
      var text=rowsText(doc,d.dataset.rows);
      if(text===null)throw new Error("unknown block");
      box.textContent=text;
    }).catch(function(){
      delete d.dataset.filled;
      box.textContent="The rows did not load. The download JSON link below has them.";
    });
  });
});
})();
"""


# Client-side re-renderer for the record-progress chart: modes (record / all
# submissions / by model), log/lin scale, and time windows. The server-rendered
# SVG stays as the initial view and no-JS fallback. Plain string (no f-string)
# so braces stay literal.
_RC_JS = """<script>(function(){
// one row per code, fetched when a view other than the served one is asked for
var D=null;
var S=JSON.parse(document.getElementById('rcseries').textContent);
var C=JSON.parse(document.getElementById('rccells').textContent);
var plot=document.getElementById('rcplot');if(!plot)return;
var init=plot.innerHTML, leg=document.getElementById('rclegend'), legInit=leg.innerHTML;
var fplot=document.getElementById('frplot'),fleg=document.getElementById('frlegend'),fsub=document.getElementById('frsub');
var MC=['#6d28d9','#0369a1','#b45309','#15803d','#be185d','#475569'];
// frontier map: same ramp / bands / radii as the server render (FR_RAMP, D_BANDS, FR_RADIUS)
var RAMP=C.ramp,BANDS=C.bands,RAD=C.radius;
function band(d){for(var i=0;i<BANDS.length;i++)if(d<=BANDS[i][0])return i;return BANDS.length-1;}
function rad(w){for(var i=0;i<RAD.length;i++)if(w<=RAD[i][0])return RAD[i][1];return RAD[RAD.length-1][1];}
var st={m:'record',s:'log',w:'all',y:'eff',l:C.def[0],c:C.def[1],t:C.def[2]};
function setView(fr){
 plot.style.display=fr?'none':'';leg.style.display=fr?'none':'';
 fplot.style.display=fr?'':'none';fleg.style.display=fr?'':'none';if(fsub)fsub.style.display=fr?'':'none';
 document.querySelectorAll('.rcfr').forEach(function(g){g.style.display=fr?'':'none';});
 var yg=document.getElementById('rcygroup');if(yg)yg.style.display=fr?'none':'';
}
function esc(v){return String(v).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
function mv(r){return st.y==='geo'?r.geo:r.eff;}
function days(t){return Date.parse(t)/864e5;}
function newest(){return Math.max.apply(null,D.filter(function(r){return r.t;}).map(function(r){return days(r.t);}));}
function windowed(){
 // the race is a time series: undated entries (none on the current board, but
 // allowed) have no place on it; the frontier map draws them undimmed
 var R=D.filter(function(r){return r.t;});
 if(st.w==='all')return R;
 var now=newest();
 return R.filter(function(r){return now-days(r.t)<=+st.w;});
}
function runbest(rows){
 rows=rows.slice().sort(function(a,b){return a.t<b.t?-1:a.t>b.t?1:mv(a)-mv(b);});
 var best=0,out=[];
 rows.forEach(function(r){if(mv(r)>best){best=mv(r);out.push(r);}});
 return out;
}
function drawFrontier(){
 var ci=-1;C.cells.forEach(function(c,i){if(c[0]===st.l&&c[1]===st.c&&c[2]===st.t)ci=i;});
 var rows=D.filter(function(r){return r.fr.indexOf(ci)>=0;});
 if(!rows.length){fplot.innerHTML='<div style="padding:40px;color:#64748b">no codes in this cell</div>';fleg.innerHTML='';return;}
 var W=1040,H=400,pl=64,pr=24,pb=34,pt=14,lg=st.s==='log';
 var ns=rows.map(function(r){return r.n;}),nmin=Math.min.apply(null,ns),nmax=Math.max.apply(null,ns);
 var kmax=Math.max.apply(null,rows.map(function(r){return r.k;}));
 var x0=lg?Math.log10(Math.max(1,nmin))-0.05:0,x1=lg?Math.log10(nmax)+0.05:nmax*1.04;
 var y0=lg?-0.06:0,y1=lg?Math.log10(Math.max(2,kmax))+0.06:kmax*1.06;
 if(x1-x0<1e-9)x1=x0+1;if(y1-y0<1e-9)y1=y0+1;
 function fx(n){var v=lg?Math.log10(n):n;return pl+(v-x0)/(x1-x0)*(W-pl-pr);}
 function fy(k){var v=lg?Math.log10(k):k;return H-pb-(v-y0)/(y1-y0)*(H-pt-pb);}
 function ticks(lo,hi,maxv){var o=[];
  if(lg){for(var e=0;e<=Math.ceil(Math.log10(Math.max(maxv,1)));e++)[1,2,5].forEach(function(m){var t=m*Math.pow(10,e),l=Math.log10(t);if(l>=lo&&l<=hi)o.push(t);});}
  else{var s=Math.pow(10,Math.floor(Math.log10(Math.max(maxv,1)/4)));[1,2,5,10].some(function(m){if(maxv/(s*m)<=8){s*=m;return true;}});for(var v=0;v<=maxv;v+=s)o.push(v);}
  return o;}
 var g='';
 ticks(x0,x1,nmax).forEach(function(t){var x=fx(t);g+='<line x1="'+x+'" y1="'+pt+'" x2="'+x+'" y2="'+(H-pb)+'" stroke="#eef2f7"/><text x="'+x+'" y="'+(H-pb+18)+'" font-size="12" fill="#475569" text-anchor="middle">'+t+'</text>';});
 ticks(y0,y1,kmax).forEach(function(t){if(lg&&t<1)return;var y=fy(t);g+='<line x1="'+pl+'" y1="'+y+'" x2="'+(W-pr)+'" y2="'+y+'" stroke="#eef2f7"/><text x="'+(pl-7)+'" y="'+y+'" dy="4" font-size="12" fill="#475569" text-anchor="end">'+t+'</text>';});
 g+='<text transform="translate(14 '+((pt+H-pb)/2)+') rotate(-90)" font-size="12.5" fill="#475569" text-anchor="middle">Logical qubits (k)</text>';
 g+='<text x="'+((pl+W-pr)/2)+'" y="'+(H-2)+'" font-size="12.5" fill="#475569" text-anchor="middle">Physical qubits (n)</text>';
 var now=st.w==='all'?0:newest(),body='';
 // big (cheap-check) dots first so the small ones stay on top
 rows.slice().sort(function(a,b){return rad(b.w)-rad(a.w)||a.d-b.d;}).forEach(function(r){
  var x=fx(r.n),y=fy(r.k),rr=rad(r.w),col=RAMP[band(r.d)];
  var dim=st.w!=='all'&&!(r.t&&now-days(r.t)<=+st.w);
  var tp=esc('[['+r.n+','+r.k+','+r.d+']] · w='+r.w+' · kd²/n='+r.eff+' · '+(r.t||'undated')+' · '+(r.x?'exact':'upper bound'));
  body+='<a href="codes/'+esc(r.slug)+'.html"><circle class=pt data-code="'+esc(r.slug)+'" cx="'+x+'" cy="'+y+'" r="'+rr+'" fill="'+col+'" fill-opacity="'+(dim?0.18:0.92)+'" stroke="#fff" stroke-width="1" pointer-events="none"/>'
   +'<circle class=hit data-code="'+esc(r.slug)+'" data-tip="'+tp+'" cx="'+x+'" cy="'+y+'" r="9" fill="transparent"/></a>';});
 fplot.innerHTML='<svg viewBox="0 0 '+W+' '+H+'" style="width:100%;height:auto" role="img" aria-label="Pareto-frontier records of the selected cell at (n, k), coloured by distance band">'+g+body+'</svg>';
 var L=BANDS.map(function(b,i){return '<span class=ci data-band="'+i+'"><span class=cdot style="background:'+RAMP[i]+'"></span>'+esc(b[1])+'</span>';}).join('');
 L+='<span class=ci title="marker size: the cheaper the check, the bigger the dot">&#9679; size = check weight (w &le; 4 largest)</span>';
 if(st.w!=='all')L+='<span class=ci>dimmed = added more than '+st.w+' days ago</span>';
 var cc=C.conc&&C.conc[ci];
 if(cc)L+='<span class=ci title="'+esc(C.caveat)+'">declared family: '+esc(cc.top)+' '+Math.round(cc.top1*100)+'% of records, top two '+Math.round(cc.top2*100)+'%, HHI '+cc.hhi.toFixed(2)+'</span>';
 fleg.innerHTML=L+'<span class=ci>'+rows.length+' records</span>'+(cc?'':'');
}
function draw(){
 setView(st.m==='frontier');
 if(st.m==='record'&&st.s==='log'&&st.w==='all'&&st.y==='eff'){plot.style.opacity='';plot.innerHTML=init;leg.innerHTML=legInit;return;}
 if(!D){
  // dimmed until the data lands: the map's served copy is only part of it, and
  // st is read again then, so the last button pressed wins
  plot.style.opacity=fplot.style.opacity='.35';
  pageData('rcdata').then(function(d){D=d;plot.style.opacity=fplot.style.opacity='';draw();}).catch(function(err){
   console.error(err);plot.style.opacity=fplot.style.opacity='';
   (st.m==='frontier'?fplot:plot).innerHTML='<div style="padding:40px;color:#64748b">'+pageDataError(err,'the chart data')+'</div>';});
  return;}
 if(st.m==='frontier'){drawFrontier();return;}
 var W=1040,H=300,pl=64,pr=(st.m==='model'?182:118),pb=30,pt=14;
 var data=windowed(); if(st.m!=='record')data=data.filter(function(r){return r.sub;});
 // f view: the seeded surface/toric reference tilings ARE the f=1 ceiling;
 // keeping them in the record race would freeze it at 1997. They become a
 // dashed reference line instead, and the series show everyone else's climb.
 // r.ref is set by geo_reference() -- family AND baseline origin, so a
 // submitted topological code still races (issue #376).
 if(st.y==='geo')data=data.filter(function(r){return r.geo!=null&&!r.ref;});
 var series=[];
 if(st.m==='record'){
  S.forEach(function(s){series.push({lab:s[0],col:s[2],step:true,
   rows:runbest(data.filter(function(r){return r.w<=s[1];}))});});
 }else if(st.m==='model'){
  var by={},disp={};data.forEach(function(r){var k=r.model.toLowerCase();
   if(!disp[k])disp[k]=r.model;(by[k]=by[k]||[]).push(r);});
  var names=Object.keys(by).sort(function(a,b){return by[b].length-by[a].length;}).slice(0,6);
  names.forEach(function(nm,i){series.push({lab:disp[nm],col:MC[i%MC.length],step:true,rows:runbest(by[nm])});});
 }else{series.push({lab:'submissions',col:'#6d28d9',step:false,rows:data.slice()});}
 series=series.filter(function(s){return s.rows.length;});
 if(!series.length){plot.innerHTML='<div style="padding:40px;color:#64748b">no data in this window</div>';leg.innerHTML='';return;}
 var pts=[];series.forEach(function(s){pts=pts.concat(s.rows);});
 var xs={},xn=0;
 if(st.m==='all'){
  var t0=Math.min.apply(null,pts.map(function(r){return days(r.t);}));
  var t1=Math.max.apply(null,pts.map(function(r){return days(r.t);}));
  if(t1-t0<1)t1=t0+1;
  var fx=function(r){return pl+(days(r.t)-t0)/(t1-t0)*(W-pl-pr);};
 }else{
  var seen={},u=[];pts.slice().sort(function(a,b){return a.t<b.t?-1:1;})
   .forEach(function(r){if(!seen[r.slug]){seen[r.slug]=1;u.push(r.slug);}});
  u.forEach(function(sl,i){xs[sl]=i;});xn=u.length;
  var fx=function(r){return pl+(xs[r.slug]/Math.max(1,xn-1))*(W-pl-pr);};
 }
 var ymax=Math.max.apply(null,pts.map(mv));
 var ymin=Math.min.apply(null,pts.map(mv));
 // f view: the y range always includes the f=1 surface-code ceiling
 var yceil=(st.y==='geo')?Math.max(ymax,1):ymax;
 var fy;
 if(st.s==='log'){
  if(st.y==='geo'){
   // f spans decades BELOW 1, so the log floor is the data minimum, not 1
   var glo=Math.log10(Math.max(ymin,1e-6))-0.08,ghi=Math.log10(yceil)+0.08;
   if(ghi-glo<1e-9)ghi=glo+1;
   fy=function(v){return H-pb-((Math.log10(Math.max(v,1e-9))-glo)/(ghi-glo))*(H-pt-pb);};
  }else{var yhi=Math.log10(ymax)*1.06||1;
   fy=function(v){return H-pb-(Math.log10(Math.max(v,1))/yhi)*(H-pt-pb);};}
 }else{fy=function(v){return H-pb-(v/(yceil*1.08))*(H-pt-pb);};}
 var ylab=st.y==='geo'?'Geometric Efficiency (g)':'Code Efficiency (kd&#178;/n)';
 var g='<text transform="translate(14 '+((pt+H-pb)/2)+') rotate(-90)" font-size="12.5" fill="#475569" text-anchor="middle">'+ylab+'</text>';
 var ticks=st.s==='log'?(function(){var lo=st.y==='geo'?Math.floor(Math.log10(Math.max(ymin,1e-6))):0,hi=Math.ceil(Math.log10(Math.max(yceil,1))),o=[];
   for(var e=lo;e<=hi;e++)[1,2,5].forEach(function(m){o.push(m*Math.pow(10,e));});return o;})():
  (function(){var s=Math.pow(10,Math.floor(Math.log10(ymax)))/2,o=[];
   for(var v=0;v<=ymax*1.05;v+=s)if(v>0)o.push(Math.round(v*1000)/1000);return o.slice(0,8);})();
 ticks.forEach(function(t){if(t>yceil*1.15||(st.y==='geo'&&st.s==='log'&&t<ymin/1.15))return;var y=fy(t);
  g+='<line x1="'+pl+'" y1="'+y+'" x2="'+(W-pr)+'" y2="'+y+'" stroke="#eef2f7"/>'
   +'<text x="'+(pl-7)+'" y="'+y+'" font-size="12" fill="#475569" text-anchor="end" dy="4">'+t+'</text>';});
 if(st.y==='geo'){var yr=fy(1);
  g+='<line x1="'+pl+'" y1="'+yr+'" x2="'+(W-pr)+'" y2="'+yr+'" stroke="#94a3b8" stroke-width="1.5" stroke-dasharray="6 5"/>'
   +'<text x="'+(pl+6)+'" y="'+(yr-6)+'" font-size="11.5" fill="#64748b">surface code = 1 (the ceiling to beat)</text>';}
 var srt=pts.slice().sort(function(a,b){return a.t<b.t?-1:1;});
 var span=days(srt[srt.length-1].t)-days(srt[0].t);
 var lseen={},cand=[];
 srt.forEach(function(r){var lab=span>730?r.t.slice(0,4):r.t.slice(0,7);
  if(!lseen[lab]){lseen[lab]=1;cand.push({x:fx(r),lab:lab});}});
 var lastx=-1e9;
 cand.forEach(function(c){if(c.x-lastx<62)return;lastx=c.x;
  g+='<line x1="'+c.x+'" y1="'+(H-pb)+'" x2="'+c.x+'" y2="'+(H-pb+5)+'" stroke="#cbd5e1"/>'
   +'<text x="'+c.x+'" y="'+(H-pb+19)+'" font-size="12" fill="#475569" text-anchor="middle">'+c.lab+'</text>';});
 var body='',ends='',endlist=[];
 series.forEach(function(s){
  var P=s.rows.map(function(r){return[fx(r),fy(mv(r)),r];});
  if(s.step&&P.length){var d='M'+P[0][0]+' '+P[0][1];
   for(var i=1;i<P.length;i++)d+=' H'+P[i][0]+' V'+P[i][1];
   d+=' H'+(W-pr);
   body+='<path d="'+d+'" fill="none" stroke="'+s.col+'" stroke-width="2" stroke-linejoin="round"/>';
   var le=s.rows[s.rows.length-1];
   endlist.push({y:fy(mv(le)),lab:s.lab,eff:mv(le)});}
  P.forEach(function(p){var r=p[2];
   var tp=esc('[['+r.n+','+r.k+','+r.d+']] · w='+r.w+' · kd²/n='+r.eff+(r.geo!=null?' · g='+r.geo:'')+' · '+r.t+' · '+r.model);
   body+='<circle cx="'+p[0]+'" cy="'+p[1]+'" r="'+(s.step?4:3.4)+'" fill="'+(s.step?'#fff':s.col)+'" fill-opacity="'+(s.step?1:0.55)+'" stroke="'+s.col+'" stroke-width="'+(s.step?2:0)+'" pointer-events="none"/>'
    +'<circle class=hit data-code="'+r.slug+'" data-tip="'+tp+'" cx="'+p[0]+'" cy="'+p[1]+'" r="9" fill="transparent"/>';});
 });
 endlist.sort(function(a,b){return a.y-b.y;});
 for(var i=1;i<endlist.length;i++)if(endlist[i].y-endlist[i-1].y<15)endlist[i].y=endlist[i-1].y+15;
 endlist.forEach(function(e){var lab=esc(e.lab.length>18?e.lab.slice(0,17)+'…':e.lab);
  ends+='<text x="'+(W-pr+8)+'" y="'+e.y+'" dy="4" font-size="12" fill="#334155">'+lab+' &#183; <tspan font-weight="700">'+e.eff+'</tspan></text>';});
 plot.innerHTML='<svg viewBox="0 0 '+W+' '+H+'" style="width:100%;height:auto">'+g+body+ends+'</svg>';
 leg.innerHTML=series.map(function(s){return '<span class=ci><span class=cdot style="background:'+s.col+'"></span>'+esc(s.lab)+'</span>';}).join('')
  +(st.y==='geo'?'<span class=ci title="the surface/toric reference codes sit at the conjectured f ceiling and are drawn as the dashed line, not raced">&#8213; surface code = 1</span>':'');
}
document.querySelectorAll('.rcbtn').forEach(function(b){
 b.addEventListener('click',function(){
  // m mode / s scale / y metric / w window / l locality / c weight class / t code type
  var k=['m','s','y','w','l','c','t'].filter(function(q){return b.dataset[q]!==undefined;})[0];
  if(!k)return;
  st[k]=b.dataset[k];
  b.parentElement.querySelectorAll('.rcbtn').forEach(function(x){x.classList.remove('active');});
  b.classList.add('active');draw();});});
setView(false);
})();</script>"""
