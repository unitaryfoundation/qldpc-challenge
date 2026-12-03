"""The construction-family vocabulary and the rule that a tag must agree with the text.

``family`` is the Layer-2 tag of TRACKS.md: the algebraic or topological
construction a code comes from, self-declared, filterable, never ranked. One
module holds the vocabulary, the site's labels for it, and the consistency
rule, so the verifier, the schema tests, the site, the kit, and CI read one
definition (issue #7959). Nothing here decides a claim: a wrong tag hides an
entry from a filter, and that is the whole cost it guards against.
"""

import re

# The vocabulary. Every tag names a construction family; a locality class is a
# track, a search method is provenance, and a transformation of some other
# family's code (a check deletion, an amplification) is not a family: such an
# entry carries the family of the construction it is a variant of, or `other`.
FAMILIES = frozenset(
    {
        "bivariate-bicycle",
        "generalized-bicycle",
        "multivariate-bicycle",
        "2bga-coset",
        "2bga-nonabelian",
        "cyclic-stabilizer",
        "hypergraph-product",
        "lifted-product",
        "balanced-product",
        "quantum-tanner",
        "tile",
        "pair-partition-cpm",
        "topological",
        "other",
    }
)

# What the site prints for a tag, and the one-word search token its filter
# pills use. Both cover the whole vocabulary; a test holds them to it.
LABEL = {
    "bivariate-bicycle": "bivariate bicycle",
    "generalized-bicycle": "generalized bicycle",
    "multivariate-bicycle": "multivariate bicycle",
    "2bga-coset": "2BGA coset",
    "2bga-nonabelian": "2BGA non-abelian",
    "cyclic-stabilizer": "cyclic stabilizer",
    "hypergraph-product": "hypergraph product",
    "lifted-product": "lifted product",
    "balanced-product": "balanced product",
    "quantum-tanner": "quantum Tanner",
    "tile": "tile",
    "pair-partition-cpm": "pair-partition CPM",
    "topological": "topological",
    "other": "other",
}
TERM = {
    "bivariate-bicycle": "bivariate",
    "generalized-bicycle": "generalized",
    "multivariate-bicycle": "multivariate",
    "2bga-coset": "2bga",
    "2bga-nonabelian": "nonabelian",
    "cyclic-stabilizer": "cyclic",
    "hypergraph-product": "hypergraph",
    "lifted-product": "lifted",
    "balanced-product": "balanced",
    "quantum-tanner": "tanner",
    "tile": "tile",
    "pair-partition-cpm": "pair-partition",
    "topological": "topological",
    "other": "other",
}

# How far into the construction counts as naming the family. Long enough for
# the usual "<family> CSS code (<paper>)" lead, short enough that a mechanism
# mentioned later in the sentence does not trip the rule. The window is
# measured in characters and can cut mid-token, so every pattern below is
# written to match on its own rather than to rely on where the cut lands.
OPENING = 90

# "<family> base" names the family of the code an entry was derived from, not
# the entry's own: "One amplification of [[126,20,11]] bivariate-bicycle base
# by flagged [[4,2,2]] amplifier" is not a bivariate-bicycle code. The two
# bicycle patterns skip that phrasing.
_NOT_BASE = r"(?![- ]base\b)"
# "quotient of ... <family>" names the base family the same way: a family
# named after "quotient of" in the opening is the operand of the quotient, so
# it does not have to agree with the tag.
DERIVED_FROM = re.compile(r"\bquotient of\b", re.I)
# (tag, how a construction names that family). Anchored on the citation as
# well as the prose, because one family is written several ways:
# "Pair-partition CPM", "Cyclic all-one pair-partition CPM" and "Okada-Kasai
# pair-partition CPM" are one thing. The pair-partition pattern also matches
# the symplectic-halved variant of arXiv:2609.30069 on purpose: it is a
# pair-partition CPM code built by a different recipe and belongs in the same
# filter.
RULES = (
    ("pair-partition-cpm", re.compile(r"pair[- ]partition|2607\.14091|2609\.30069", re.I)),
    ("bivariate-bicycle", re.compile(r"\bbivariate[- ]bicycle\b" + _NOT_BASE, re.I)),
    ("generalized-bicycle", re.compile(r"\bgenerali[sz]ed[- ]bicycle\b" + _NOT_BASE, re.I)),
)
assert all(f in FAMILIES for f, _ in RULES), "a rule names a family outside the vocabulary"

# Two families can both be true of one code, and then the more specific tag is
# the right one. A construction naming F excuses tag T only when T is at least
# as specific as F: the open-boundary tile codes keep `tile` over
# `bivariate-bicycle`, a multivariate bicycle code may say "generalized
# bicycle" in its opening, and a non-abelian 2BGA code may too. Checking
# instead that the construction merely mentions T anywhere lets a method note
# excuse a wrong tag ("Pair-partition CPM CSS code (lifted product of a 3x8
# base matrix)" would pass under `lifted-product`), which is why specificity
# is explicit here rather than inferred from the text.
MORE_SPECIFIC = {
    "pair-partition-cpm": {"lifted-product", "hypergraph-product", "other"},
    "tile": {"bivariate-bicycle", "generalized-bicycle", "topological", "other"},
    "2bga-coset": {"generalized-bicycle", "other"},
    "2bga-nonabelian": {"generalized-bicycle", "other"},
    "multivariate-bicycle": {"bivariate-bicycle", "generalized-bicycle", "other"},
}


def excused(tag, family):
    """Report whether ``tag`` describes the code at least as specifically as ``family``."""
    return tag == family or family in MORE_SPECIFIC.get(tag, ())


def contradictions(slug, doc):
    """Return one line per family the construction names that the tag contradicts.

    Empty for an entry with no tag or no construction text: a missing tag is a
    gap, not a contradiction, and the converse direction is not checked
    because a construction is free not to name its family.
    """
    con = str((doc.get("provenance") or {}).get("construction") or "")
    tag = doc.get("family")
    if not con or not tag:
        return []
    out = []
    for family, pat in RULES:
        if excused(tag, family):
            continue  # `continue`, not `break`: later rules apply too
        m = pat.search(con[:OPENING])
        if m and DERIVED_FROM.search(con[: m.start()]):
            continue  # the family is the quotient's operand
        if m:
            out.append(
                f"  {slug}: construction names {family!r} "
                f"(matched {m.group(0)!r}) but family={tag!r}\n"
                f"      {con[:OPENING].strip()}"
            )
    return out


def infer_family(construction):
    """Return the family a construction's opening names under ``RULES``, else None.

    The kit's default for a submission that declares no family: the first rule
    whose pattern matches the opening, unless the match is a quotient's operand.
    """
    con = str(construction or "")
    opening = con[:OPENING]
    for family, pat in RULES:
        m = pat.search(opening)
        if m and not DERIVED_FROM.search(opening[: m.start()]):
            return family
    return None


# A new entry declares its construction family, and a derived one says what it
# came from (issue #7959). The gate applies these to entries a PR adds; what is
# already on the board was re-tagged once and is held by the board test.
DERIVED = re.compile(
    r"check[- ]deletion|deleted the|deleting|E-PEEL|\bpeel|punctur|weight-shed|calculus|"
    r"reduction of|\bgraft|rebase|\bdeletion\b|subcode|hyperplane|amplif|quotient of|halving|"
    r"\bfold of\b|C-DELETE-CHECK|C-ADD-CHECK|E-PUNCTURE",
    re.I,
)
_SLUG = r"\d+-\d+-\d+(?:-[a-z0-9]+)*"
PARENT = re.compile(r"(?:codes/)?\b(" + _SLUG + r")\.json\b|\b(?:from|parent|child of)\s+(" + _SLUG + r")\b", re.I)
_BASE_WORDS = re.compile(
    r"pair[- ]partition|bicycle|group[- ]algebra|\b2bga\b|hypergraph|lifted[- ]product|balanced[- ]product|"
    r"tanner|\btile\b|surface code|toric|colou?r code|cyclic|arXiv:\d{4}\.\d{4,5}",
    re.I,
)


def vocabulary_problem(doc):
    """Return why a new entry's ``family`` is not acceptable, or None."""
    family = doc.get("family")
    if not family:
        return "a new entry declares its construction family; the vocabulary is verify/family_rules.FAMILIES"
    if family not in FAMILIES:
        return f"family {family!r} is outside the vocabulary {sorted(FAMILIES)}; open an issue to add a family"
    return None


def parent_slug(text):
    """Return the board slug a derived construction names as its parent, else None."""
    m = PARENT.search(text or "")
    return (m.group(1) or m.group(2)) if m else None


def lineage_problem(doc, has_entry):
    """Return why a derived new entry's lineage is missing, or None.

    ``has_entry(slug)`` says whether a slug is on the board the entry joins. A
    construction that names a transformation (DERIVED) must name its parent
    entry as ``codes/<slug>.json`` (and that entry must exist) or, when the
    base is not a board entry, name the base family or cite the paper it came
    from, so the construction family of a derived code is recoverable.
    """
    con = str((doc.get("provenance") or {}).get("construction") or "")
    if not DERIVED.search(con):
        return None
    parent = parent_slug(con)
    if parent:
        if has_entry(parent):
            return None
        if _BASE_WORDS.search(con):
            return None
        return (
            f"derived from {parent!r}, which is not on the board; name the base family "
            "or its paper in provenance.construction"
        )
    if _BASE_WORDS.search(con):
        return None
    return (
        "a derived construction names its parent entry (codes/<slug>.json) or the base family or paper "
        "it came from, in provenance.construction"
    )
