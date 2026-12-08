"""Re-tag the board's ``family`` field as a construction family (issue #7959).

``family`` is the Layer-2 construction-family tag (TRACKS.md): a filter, never
a rank. On the board it drifted three ways: tags that name a track or a method
(``local-2d-single``, ``local-sat-css``), tags that name a transformation of
some other family's code (``check-deletion``, ``distance-amplified``,
``code-calculus``), and entries with no tag at all, which the site renders as
``other`` beside entries whose construction text names a canonical family.
This script proposes one construction-family tag per entry and, with
``--apply``, writes it, changing nothing else in the file.

The rules, in the order they are tried. An entry that already carries a
canonical tag other than ``other`` keeps it; this script never re-judges a
construction family a submitter declared.

1. A fold, halving, or mirror fold of a pair-partition CPM code stays
   ``pair-partition-cpm``: the family's own paper (arXiv:2609.30069) defines
   those variants, and the verifier's consistency test files them there.
2. A construction built from a base code by a product, an amplification, a
   quotient, a halving of another family, a hyperplane, or a subgroup is a
   new construction: ``other``, with the base left where it is, in
   ``provenance.construction``.
3. A construction that removes rows or qubits from a parent (check deletion,
   puncture, peel, weight shed, graft, reduction, the code-calculus moves)
   inherits the parent's tag when the parent is on the board, following the
   chain to its root. A parent that is not on the board leaves the entry at
   whatever its own text names, else ``other``.
4. Otherwise the construction text is matched against the family names
   (``KEYWORDS``); an untagged entry may also be matched on its notes, since
   several hundred entries carry ``construction: "search"`` and name the
   family in the notes. No match is ``other``.
5. Last, the verifier's own consistency rule
   (``verify/test_family_tag_consistency.py``) is applied to the result, so
   no re-tag can introduce a contradiction that CI would refuse.

Usage::

    uv run --extra research python research/family/reclassify.py            # report only
    uv run --extra research python research/family/reclassify.py --out r.json
    uv run --extra research python research/family/reclassify.py --apply

A rewritten file keeps its own JSON form (``json.dumps(doc, indent=1)``, with
or without the trailing newline it had); a file that was not in that form is
written canonically, as ``verify/check_codes_format.py --fix`` would, because
the format check runs on every changed file. A new ``family`` key goes right
after ``provenance``, where the writers put it.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "verify"))

import check_codes_format  # noqa: E402
import test_family_tag_consistency as consistency  # noqa: E402
from qldpc_verify import _FAMILIES  # noqa: E402

# The vocabulary this re-tag writes: the verifier's, plus the three tags the
# issue adds for families already on the board. Once the vocabulary PR lands
# the second set is inside the first.
ADDED = {"2bga-nonabelian", "cyclic-stabilizer", "multivariate-bicycle"}
CANON = set(_FAMILIES) | ADDED

SLUG = r"\d+-\d+-\d+(?:-[a-z0-9]+)*"
_SLUG_FILE = re.compile(r"(?:codes/)?\b(" + SLUG + r")\.json\b")
_SLUG_BARE = re.compile(r"\b(?:from|over (?:CSS |stabilizer )?parent|child of|parent)\s+(" + SLUG + r")\b(?!\.json)")

# Rule 1: variants the pair-partition paper defines.
PP_VARIANT = re.compile(
    r"fold of (?:a|the) pair-partition|mirror-fold cpm|halved (?:cpm )?pair-partition|"
    r"pair-partition cpm|symplectic(?:ally)?[- ]halved pair-partition|halving of .*pair-partition",
    re.I,
)
# Rule 2: a new construction from a base.
NEW_CONSTRUCTION = re.compile(
    r"amplif|tensor[- ]product|quotient of|genon|halving|hyperplane|subgroup of|concatenat",
    re.I,
)
# Rule 3: rows or qubits removed from a parent.
INHERIT = re.compile(
    r"check[- ]deletion|deleted the|deleting|E-PEEL|\bpeel|punctur|weight-shed|calculus|"
    r"reduction of|\bgraft|rebase|\bdeletion\b|subcode|removed\b|drop(?:ped|ping) .*generators|"
    r"census point|move sequence|deletion chain|k-gap fill|C-DELETE-CHECK|C-ADD-CHECK",
    re.I,
)
# Rule 4: the family a construction names. Ordered: the first match wins.
KEYWORDS = (
    ("pair-partition-cpm", re.compile(r"pair[- ]partition|2607\.14091|2609\.30069", re.I)),
    ("multivariate-bicycle", re.compile(r"multivariate[- ]bicycle|trivariate bicycle|quadricycle|2406\.19151", re.I)),
    (
        "tile",
        re.compile(r"open-boundary (?:planar )?(?:bb|bivariate[- ]bicycle)|\btile codes?\b|open-boundary tile", re.I),
    ),
    ("bivariate-bicycle", re.compile(r"\bbivariate[- ]bicycle\b(?![- ]base)|\bgross code\b", re.I)),
    ("2bga-coset", re.compile(r"2bga coset|coset two-block|coset-based two-block|coset 2bga", re.I)),
    ("lifted-product", re.compile(r"coset lifted product|\bclp\b", re.I)),
    ("generalized-bicycle", re.compile(r"generali[sz]ed[- ]bicycle|\bcyclic gb\b|\bgb code\b|\bgb on z_", re.I)),
    (
        "2bga-nonabelian",
        re.compile(
            r"(?:two-block group[- ]algebra|\b2bga\b)(?=.*(?:non-?abelian|dihedral|\bD\d+\b|\bS[34]\b|\bA[45]\b|\bQ8\b|"
            r"semidirect|\bC\d+ x D\d+|\(C\d+ : C\d+\)|C\d+:C\d+|metacyclic|\|x))",
            re.I | re.S,
        ),
    ),
    (
        "generalized-bicycle",
        re.compile(
            r"(?:two-block group[- ]algebra|\b2bga\b)(?=.*(?:abelian|\bab\(|Z_\d+ x Z_\d+|cyclic group))", re.I | re.S
        ),
    ),
    (
        "cyclic-stabilizer",
        re.compile(r"one-block (?:palindromic )?cyclic|one-block cyclic stabilizer|quant-ph/0502086", re.I),
    ),
    ("balanced-product", re.compile(r"balanced[- /]product|balanced/lifted", re.I)),
    ("lifted-product", re.compile(r"lifted[- ]product|\blp\(a,b\)|mitten lifted", re.I)),
    ("hypergraph-product", re.compile(r"hypergraph[- ]product|\bhgp\b", re.I)),
    ("quantum-tanner", re.compile(r"quantum tanner", re.I)),
    (
        "topological",
        re.compile(
            r"surface code|toric code|colou?r code|\bsteane code\b|rotated surface|planar code|\bxzzx\b|dense-packed",
            re.I,
        ),
    ),
)


def keyword_family(text):
    """Return the first family ``KEYWORDS`` finds in ``text``, else None."""
    for family, pat in KEYWORDS:
        if pat.search(text):
            return family
    return None


def parent_slug(text):
    """Return the board slug a derived construction names as its parent, else None."""
    m = _SLUG_FILE.search(text) or _SLUG_BARE.search(text)
    return m.group(1) if m else None


def _texts(doc):
    p = doc.get("provenance") or {}
    return str(p.get("construction") or ""), str(p.get("notes") or "")


def classify(slug, doc, board, memo=None, depth=0):
    """Return ``(family, how)`` for one entry; ``how`` names the rule that decided."""
    memo = {} if memo is None else memo
    if slug in memo:
        return memo[slug]
    memo[slug] = ("other", "cycle")  # a lineage loop resolves to other
    con, notes = _texts(doc)
    cur = doc.get("family")
    if cur in CANON and cur != "other":
        out = (cur, "keep")
    elif PP_VARIANT.search(con) or (cur is None and PP_VARIANT.search(notes)):
        out = ("pair-partition-cpm", "pp-variant")
    elif NEW_CONSTRUCTION.search(con):
        out = ("other", "new-construction")
    elif INHERIT.search(con) or cur in ("check-deletion", "code-calculus"):
        par = parent_slug(con) or parent_slug(notes)
        if par and par in board and par != slug and depth < 16:
            out = (classify(par, board[par], board, memo, depth + 1)[0], f"inherit:{par}")
        else:
            kf = keyword_family(con)
            out = (kf, "keyword-in-derived") if kf else ("other", "lineage-unrecoverable")
    else:
        kf = keyword_family(con)
        if kf:
            out = (kf, "keyword")
        elif cur is None and keyword_family(notes):
            out = (keyword_family(notes), "keyword-notes")
        else:
            out = ("other", "no-signal")
    out = _consistent(slug, doc, out)
    memo[slug] = out
    return out


def _consistent(slug, doc, out):
    """Apply the verifier's consistency rule to a proposed tag (rule 5)."""
    family, how = out
    probe = dict(doc, family=family)
    if not consistency._contradictions(slug, probe):
        return out
    con = str((doc.get("provenance") or {}).get("construction") or "")[: consistency.OPENING]
    for rule_family, pat in consistency.RULES:
        m = pat.search(con)
        if m and not consistency._DERIVED_FROM.search(con[: m.start()]):
            if not consistency._contradictions(slug, dict(doc, family=rule_family)):
                return rule_family, f"consistency:{rule_family}"
    return out  # left for the report; `apply` refuses it


def load_board(codes_dir):
    board, bodies = {}, {}
    for fname in sorted(os.listdir(codes_dir)):
        if not fname.endswith(".json"):
            continue
        with open(os.path.join(codes_dir, fname), encoding="utf-8") as f:
            body = f.read()
        try:
            board[fname[:-5]] = json.loads(body)
        except json.JSONDecodeError:
            continue
        bodies[fname[:-5]] = body
    return board, bodies


def propose(board):
    """Return ``{slug: {"old", "new", "how"}}`` for every entry whose tag would change."""
    memo = {}
    out = {}
    for slug in sorted(board):
        new, how = classify(slug, board[slug], board, memo)
        old = board[slug].get("family")
        if new != old:
            out[slug] = {"old": old, "new": new, "how": how}
    return out


def with_family(doc, family):
    """Return ``doc`` with ``family`` set, a new key placed right after ``provenance``."""
    if "family" in doc:
        return {k: (family if k == "family" else v) for k, v in doc.items()}
    out = {}
    for k, v in doc.items():
        out[k] = v
        if k == "provenance":
            out["family"] = family
    if "family" not in out:
        out["family"] = family
    return out


def rewrite(body, old_doc, new_doc):
    """Return ``body`` with ``new_doc`` in the file's own JSON form."""
    stripped = body[:-1] if body.endswith("\n") else body
    nl = "\n" if body.endswith("\n") else ""
    if stripped == check_codes_format.canonical(old_doc, ensure_ascii=True)[:-1]:
        return check_codes_format.canonical(new_doc, ensure_ascii=True)[:-1] + nl
    if stripped == check_codes_format.canonical(old_doc, ensure_ascii=False)[:-1]:
        return check_codes_format.canonical(new_doc, ensure_ascii=False)[:-1] + nl
    if stripped == json.dumps(old_doc, indent=1):
        return json.dumps(new_doc, indent=1) + nl
    if stripped == json.dumps(old_doc, indent=1, ensure_ascii=False):
        return json.dumps(new_doc, indent=1, ensure_ascii=False) + nl
    return check_codes_format.canonical(new_doc)


def apply(codes_dir, board, bodies, proposed):
    """Write every proposed tag; return the slugs written."""
    written = []
    for slug, rec in proposed.items():
        if slug not in bodies:
            continue
        new_doc = with_family(board[slug], rec["new"])
        if consistency._contradictions(slug, new_doc):
            raise SystemExit(f"{slug}: the proposed tag {rec['new']!r} contradicts the construction; not written")
        text = rewrite(bodies[slug], board[slug], new_doc)
        assert json.loads(text) == new_doc
        with open(os.path.join(codes_dir, slug + ".json"), "w", encoding="utf-8") as f:
            f.write(text)
        written.append(slug)
    return written


def summary(board, proposed):
    trans = collections.Counter((r["old"], r["new"]) for r in proposed.values())
    rules = collections.Counter(r["how"].split(":")[0] for r in proposed.values())
    final = collections.Counter(proposed[s]["new"] if s in proposed else board[s].get("family") for s in board)
    lines = [f"{len(proposed)} of {len(board)} entries change tag", "", "| old | new | entries |", "|---|---|---:|"]
    for (o, n), c in sorted(trans.items(), key=lambda kv: -kv[1]):
        lines.append(f"| `{o}` | `{n}` | {c} |")
    lines += ["", "| rule | entries |", "|---|---:|"]
    lines += [f"| {k} | {v} |" for k, v in rules.most_common()]
    lines += ["", "| family after | entries |", "|---|---:|"]
    lines += [f"| `{k}` | {v} |" for k, v in final.most_common()]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--codes", default=os.path.join(ROOT, "codes"))
    ap.add_argument("--out", help="write the per-entry proposal as JSON here")
    ap.add_argument("--apply", action="store_true", help="rewrite the entries whose tag changes")
    a = ap.parse_args(argv)
    board, bodies = load_board(a.codes)
    proposed = propose(board)
    print(summary(board, proposed))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(proposed, f, indent=1, sort_keys=True)
        print(f"\nproposal -> {a.out}")
    if a.apply:
        written = apply(a.codes, board, bodies, proposed)
        print(f"\nwrote {len(written)} files under {a.codes}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
