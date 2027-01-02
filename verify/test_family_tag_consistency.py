"""A construction that names its family must carry that family's tag.

`family` is self-declared and used to filter, never to rank, so a wrong tag
never invalidates a claim. What it does is hide the entry: every query by
family misses it, including the ones that set campaign targets.

That is not hypothetical. 21 pair-partition CPM codes were tagged
`lifted-product` while their own construction text named the family and cited
its paper. One of them, `904-230-22`, is the `unrestricted x weight-8` leader
at kd^2/n 123.14, and a campaign was scoped to hunt d=21 in that family for a
target near 112, i.e. to look for something strictly worse than the board
already held, because the leader was invisible to the query that set the
target.

This checks the direction that costs something: if the construction names a
family unambiguously, the tag has to agree. It deliberately does not check the
converse, because a construction is free not to mention its family, so a
missing tag is a gap rather than a contradiction.
"""

import json
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)

import family_rules as FR  # noqa: E402
from qldpc_verify import _FAMILIES  # noqa: E402

# The rule lives in verify/family_rules.py, one module for the verifier, the
# site, the kit, and this test (issue #7959); these names are kept for the
# kit and the scripts that import them from here.
OPENING = FR.OPENING
RULES = list(FR.RULES)
MORE_SPECIFIC = FR.MORE_SPECIFIC
_NOT_BASE = FR._NOT_BASE
_DERIVED_FROM = FR.DERIVED_FROM
_excused = FR.excused
_contradictions = FR.contradictions


def _entries():
    root = os.path.join(_ROOT, "codes")
    for fname in sorted(os.listdir(root)):
        if not fname.endswith(".json"):
            continue
        with open(os.path.join(root, fname), encoding="utf-8") as f:
            yield fname[:-5], json.load(f)


@pytest.mark.board
def test_a_construction_that_names_its_family_carries_that_tag():
    problems = []
    for slug, doc in _entries():
        problems.extend(_contradictions(slug, doc))
    assert not problems, (
        f"{len(problems)} entries whose family tag contradicts their own "
        "construction text; a filter by family will not find them:\n" + "\n".join(problems[:20])
    )


def test_a_derived_code_naming_its_base_family_is_not_a_contradiction():
    def doc(family, construction):
        return {"family": family, "provenance": {"construction": construction}}

    derived = (
        "One amplification of [[126,20,11]] bivariate-bicycle base by flagged [[4,2,2]] amplifier (arXiv:2609.37231)."
    )
    assert _contradictions("x", doc("other", derived)) == []
    assert _contradictions("x", doc("other", "Generalized-bicycle base, amplified once")) == []
    genon = (
        "Genon code: quotient of the [[288,12,18]] bivariate-bicycle code "
        "by the ZX-duality D_{(0,1)}: g -> (0,1)-g (arXiv:2611.09538v1)."
    )
    assert _contradictions("x", doc("other", genon)) == []
    assert _contradictions("x", doc("other", "Bivariate-bicycle code, quotient by D_{(0,1)}"))
    # the entry's own family is still checked, including the word "based"
    assert _contradictions("x", doc("other", "Bivariate-bicycle code (A = x^3 + y + y^2)"))
    assert _contradictions("x", doc("other", "Bivariate-bicycle based CSS code, l=6 m=6"))


def test_every_family_has_a_site_label():
    """A tag the site cannot label or filter hides the entry a different way.

    The 21 codes this test exists for were tagged `lifted-product`, and the
    correct tag was outside the verifier's vocabulary, so fixing the data
    alone would have traded a wrong filter for a missing one.
    """
    sys.path.insert(0, os.path.join(_ROOT, "site"))
    from build import FAMILY_LABEL, FAMILY_TERM

    assert set(FAMILY_LABEL) == set(_FAMILIES), "site labels and the vocabulary differ"
    assert set(FAMILY_TERM) == set(_FAMILIES), "site filter pills and the vocabulary differ"
    assert len(set(FAMILY_TERM.values())) == len(FAMILY_TERM), "two families share a filter token"
    for family, _ in RULES:
        assert family in _FAMILIES, f"{family} missing from _FAMILIES"


def test_the_schemas_carry_the_same_vocabulary():
    """Hold both schemas to the vocabulary.

    schema/code.schema.json lists it as examples (a new tag is allowed, with
    an issue); the campaign and campaign-summary schemas enumerate it, so a
    campaign can only target a family the site can filter on (issue #7959).
    """
    with open(os.path.join(_ROOT, "schema", "code.schema.json"), encoding="utf-8") as f:
        code = json.load(f)
    assert set(code["properties"]["family"]["examples"]) == set(_FAMILIES)
    for name in ("campaign.schema.json", "campaign_summary.schema.json"):
        with open(os.path.join(_ROOT, "schema", name), encoding="utf-8") as f:
            schema = json.load(f)
        enums = [
            node["enum"]
            for node in _walk(schema)
            if isinstance(node, dict)
            and node.get("type") == "string"
            and "enum" in node
            and "other" in node["enum"]
            and "bivariate-bicycle" in node["enum"]
        ]
        assert enums, f"{name} has no family enum"
        for enum in enums:
            assert set(enum) == set(_FAMILIES), (name, sorted(set(enum) ^ set(_FAMILIES)))


def test_more_specific_names_only_vocabulary_tags():
    for tag, families in MORE_SPECIFIC.items():
        assert tag in _FAMILIES, tag
        assert families <= set(_FAMILIES), (tag, families - set(_FAMILIES))


def _walk(node):
    yield node
    if isinstance(node, dict):
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


@pytest.mark.board
def test_every_entry_carries_a_tag_from_the_vocabulary():
    """After the re-tag of issue #7959 the board carries no missing tag and no
    tag outside verify/family_rules.FAMILIES; the gate holds new entries to
    the same rule, so this test is what keeps the filter complete."""
    outside = [(slug, doc.get("family")) for slug, doc in _entries() if doc.get("family") not in _FAMILIES]
    assert not outside, f"{len(outside)} entries outside the vocabulary: {outside[:12]}"


def test_a_new_entry_needs_a_vocabulary_tag():
    assert FR.vocabulary_problem({}) and "declares its construction family" in FR.vocabulary_problem({})
    assert "outside the vocabulary" in FR.vocabulary_problem({"family": "check-deletion"})
    assert FR.vocabulary_problem({"family": "cyclic-stabilizer"}) is None


def test_a_derived_new_entry_names_its_parent_or_base():
    board = {"72-12-6"}
    has = board.__contains__

    def doc(construction):
        return {"provenance": {"construction": construction}}

    assert FR.lineage_problem(doc("Bivariate bicycle code, orders (6, 6)"), has) is None  # not derived
    assert FR.lineage_problem(doc("Check deletion from codes/72-12-6.json: row 3 of H_X removed"), has) is None
    assert FR.lineage_problem(doc("E-PEEL q=4 from 72-12-6.json"), has) is None
    assert (
        FR.lineage_problem(doc("One amplification of the [[72,12,6]] bivariate-bicycle base by [[4,2,2]]"), has) is None
    )
    assert FR.lineage_problem(
        doc("priced calculus E-PEEL transform of codes/70-10-4.json"), has
    )  # parent not on the board
    assert FR.lineage_problem(doc("code-calculus v0.2rc greedy gated"), has)  # derived, nothing named
    assert FR.lineage_problem(doc("Reduction of the [[90,21,11]] code of arXiv:2609.30069 by one qubit"), has) is None
