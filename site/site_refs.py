"""The bibliography: refs.bib parsed once at import, inline citations, and the references page."""

import html
import os
import re
import urllib.parse

from site_render import MAIN_OPEN, REPO, head, safe_url

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_refs():
    """Parse refs.bib into an ordered list of entries.

    Each entry is a dict of lowercased field -> value plus 'key' and 'type'.
    No external dependency: a BibTeX file is regular enough that a brace-aware
    scan handles it.
    """
    path = os.path.join(ROOT, "refs.bib")
    try:
        text = open(path, encoding="utf-8").read()
    except Exception:
        return []
    entries = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,]+),", text):
        typ, key = m.group(1).lower(), m.group(2).strip()
        # capture the entry body by matching balanced braces from the opening {
        i = text.index("{", m.start())
        depth, j = 0, i
        while j < len(text):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        body = text[i + 1 : j]
        fields = {"key": key, "type": typ}
        for fm in re.finditer(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|[^,\n]+)", body):
            name, val = fm.group(1).lower(), fm.group(2).strip()
            if name == key.split(",")[0]:  # skip the key token itself
                continue
            val = re.sub(r"\s+", " ", val).strip().strip(",").strip()
            # resolve the few LaTeX accents, then drop all BibTeX braces (they
            # are case-protection markup, not part of the displayed text).
            val = val.replace("{\\'e}", "e").replace("\\'e", "e").replace('{\\"o}', "o").replace('\\"o', "o")
            val = val.replace("{", "").replace("}", "")
            fields[name] = val
        entries.append(fields)
    return entries


REFS = load_refs()


def _surnames(author_field):
    """Return the lowercased surnames in a BibTeX 'and'-joined author string.

    Surnames from a BibTeX 'and'-joined author string ('Last, First and ...' or
    'First Last and ...'), lowercased, for loose citation matching.
    """
    out = []
    for raw in author_field.split(" and "):
        a = raw.strip()
        out.append((a.split(",")[0] if "," in a else a.split()[-1]).lower())
    return [s for s in out if s]


def resolve_ref(s):
    """Map a free-text reference string from a submission to a refs.bib key, or None.

    Map a free-text reference string from a submission (e.g. 'arXiv:2504.08887' or
    'Liang, Eberhardt, Chen') to a refs.bib key, or None. Matches by arXiv id or
    DOI when present, else by author-surname subset.
    """
    low = s.lower()
    # modern (2504.08887) or old-style (quant-ph/9707021) arXiv id
    am = re.search(r"(\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})", low)
    aid = am.group(1) if am else None
    for e in REFS:
        if aid and e.get("eprint", "").strip() == aid:
            return e["key"]
        doi = e.get("doi", "").lower()
        if doi and doi in low:
            return e["key"]
    if aid:
        return None
    toks = [t for t in re.split(r"[,\s]+", low) if len(t) > 2]
    for e in REFS:
        sn = set(_surnames(e.get("author", "")))
        if sn and toks and set(toks) <= sn:
            return e["key"]
    return None


_ARXIV_ID_RE = re.compile(r"(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z]{2})?/\d{7})(?:v\d+)?", re.IGNORECASE)


def _safe_href(url):
    """Return an attribute-escaped HTTP(S)/relative URL, or None if rejected."""
    try:
        return safe_url(url)
    except ValueError:
        return None


def cite(s, rel=""):
    """Render a reference string as a link.

    An arXiv reference links straight to the paper on arXiv; any other reference
    that resolves to a bib entry links to its entry on the references page
    (reachable from the footer too).
    """
    if s.lower().startswith("arxiv:"):
        aid = s.split(":", 1)[1].strip()
        # Link only a complete arXiv identifier.  Free-form provenance strings
        # must never be allowed to supply part of an HTML attribute.
        if not _ARXIV_ID_RE.fullmatch(aid):
            return html.escape(s)
        href = safe_url(f"https://arxiv.org/abs/{aid}")
        return f'<a href="{href}">{html.escape(s)}</a>'
    key = resolve_ref(s)
    if key:
        fragment = urllib.parse.quote(key, safe="-._~")
        href = safe_url(f"{rel}references.html#{fragment}")
        return f'<a href="{href}">{html.escape(s)}</a>'
    return html.escape(s)


def ref_target(e):
    """Return the best canonical URL for a reference.

    Best canonical URL for a reference: the journal posting (a real DOI) if
    there is one, else the arXiv abstract, else the arXiv DOI, else whatever
    resource the entry points at (url). None if the entry links nowhere.
    """
    doi = e.get("doi", "")
    is_arxiv_doi = doi.lower().startswith("10.48550/arxiv")
    if doi and not is_arxiv_doi:
        return f"https://doi.org/{doi}"
    if e.get("eprint"):
        eprint = e["eprint"].strip()
        if _ARXIV_ID_RE.fullmatch(eprint):
            return f"https://arxiv.org/abs/{eprint}"
    if doi:
        return f"https://doi.org/{doi}"
    if e.get("url"):
        return e["url"]
    m = re.search(r"https?://[^\s}]+", e.get("howpublished", ""))
    if m:
        return m.group(0)
    return None


def fmt_citation(e, extra=""):
    """Format one reference as HTML.

    One reference, formatted as HTML: bibtag, authors, title, venue/year,
    links, plus an optional trailing block (e.g. the citing codes).
    """
    sn = e.get("author", "")
    authors = " and ".join(a.strip() for a in sn.split(" and ")) if sn else ""
    title = html.escape(e.get("title", e["key"]))
    bits = []
    pages = e.get("pages", "").replace("--", "-")
    if e.get("journal"):
        v = e["journal"]
        if e.get("volume"):
            v += f" {e['volume']}"
        if e.get("number"):
            v += f"({e['number']})"
        if pages:
            v += f":{pages}"
        bits.append(html.escape(v))
    elif e.get("booktitle"):
        v = f"In {e['booktitle']}"
        if pages:
            v += f", pp. {pages}"
        bits.append(html.escape(v))
    if e.get("year"):
        bits.append(html.escape(e["year"]))
    links = []
    if e.get("eprint"):
        eprint = e["eprint"].strip()
        if _ARXIV_ID_RE.fullmatch(eprint):
            href = _safe_href(f"https://arxiv.org/abs/{eprint}")
            if href:
                links.append(f'<a href="{href}">arXiv:{html.escape(eprint)}</a>')
        else:
            links.append(f"arXiv:{html.escape(eprint)}")
    if e.get("doi"):
        href = _safe_href(f"https://doi.org/{e['doi']}")
        if href:
            links.append(f'<a href="{href}">doi</a>')
    if e.get("url") and not e.get("eprint") and not e.get("doi"):
        href = _safe_href(e["url"])
        if href:
            host = re.sub(r"^https?://(www\.)?|/.*$", "", e["url"]) or "link"
            links.append(f'<a href="{href}">{html.escape(host)}</a>')
    out = [f'<div class=ref id="{html.escape(e["key"])}">']
    tgt = _safe_href(ref_target(e)) if ref_target(e) else None
    key_html = html.escape(e["key"])
    if tgt:
        out.append(f'<a class=refkey href="{tgt}">{key_html}</a>')
    else:
        out.append(f"<span class=refkey>{key_html}</span>")
    out.append("<div class=refbody>")
    if authors:
        sep = "" if authors.endswith(".") else "."
        out.append(f"<span class=refauth>{html.escape(authors)}{sep}</span> ")
    out.append(f"<span class=reftitle>{title}.</span>")
    if bits:
        out.append(f" <span class=refmeta>{'. '.join(bits)}.</span>")
    if links:
        out.append(f" {' &middot; '.join(links)}")
    out.append(extra)
    out.append("</div></div>")
    return "".join(out)


def references_page(entries):
    """Page listing every bib entry, with the codes that cite each one."""
    # which on-board codes cite each key
    citers = {e["key"]: [] for e in REFS}
    for ent in entries:
        for r in ent["doc"]["provenance"].get("references", []):
            k = resolve_ref(r)
            if k and ent["slug"] not in [c[0] for c in citers.get(k, [])]:
                citers.setdefault(k, []).append((ent["slug"], ent["n"], ent["k"], ent["d"]))
    P = [
        head(
            "References | QEC Challenge",
            rel="",
            page_properties={"page_type": "references"},
            path="references.html",
            description="The papers QEC Challenge entries cite for their constructions.",
        )
    ]
    P.append(MAIN_OPEN)
    P.append('<a class=back href="./">&larr; back to the board</a>')
    P.append('<h1 style="margin:.4rem 0 0">References</h1>')
    P.append(
        '<p style="color:var(--mut);max-width:60ch">Every paper and tool '
        "the challenge cites. Submissions reference an entry by its arXiv "
        "id or DOI; verified codes that cite each one are listed beneath "
        "it. The machine-readable source is "
        f'<a href="{REPO}/refs.bib">refs.bib</a>.</p>'
    )
    for e in sorted(REFS, key=lambda e: e["key"].lower()):
        cs = citers.get(e["key"], [])
        extra = ""
        if cs:
            links = "".join(
                f'<a href="codes/{s}.html">[[{n},{k},{d}]]</a>'
                for s, n, k, d in sorted(cs, key=lambda c: (c[2], -c[3], c[1]))
            )
            extra = f"<div class=refcited><span>cited by {len(cs)}</span>{links}</div>"
        P.append(fmt_citation(e, extra))
    P.append("</main></body></html>")
    return "\n".join(P)
