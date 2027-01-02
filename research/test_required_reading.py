"""SUBMIT.md is the required read for a code submission, and it stays short (issue #7692).

The reading an agent was pointed at before filing one code grew from 4.4k to
25.9k words in four months. SUBMIT.md is the one page that has to be read;
the budget here is what keeps it one page, and a later addition has to take
something out or move it to CONTRIBUTING.md.
"""

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBMIT = os.path.join(ROOT, "SUBMIT.md")
AGENTS = os.path.join(ROOT, "AGENTS.md")
QUICKSTART = os.path.join(ROOT, "research", "QUICKSTART.md")
BUDGET_WORDS = 1500
SECTIONS = (
    "## Step one",
    "## Happy path",
    "## Attribution",
    "## Bulk submission",
    "## Before pushing",
    "## Common failure modes",
    "## Minimal checklist",
    "## Anti-patterns",
)


def _text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def test_submit_md_stays_under_its_word_budget():
    n = len(_text(SUBMIT).split())
    assert n <= BUDGET_WORDS, (
        f"SUBMIT.md is {n} words against a budget of {BUDGET_WORDS} (issue #7692): take something out, "
        "or move it to CONTRIBUTING.md and leave a pointer"
    )


def test_submit_md_says_it_is_the_required_read_and_keeps_its_sections():
    text = _text(SUBMIT)
    assert "required read" in "\n".join(text.splitlines()[:6])
    for heading in SECTIONS:
        assert heading in text, heading


def test_the_agent_guide_sends_a_submitter_to_submit_md_first():
    head = "\n".join(_text(AGENTS).splitlines()[:14])
    assert "SUBMIT.md" in head and "required read" in head


def test_the_gate_verdict_path_is_named_as_the_gate_writes_it():
    for path in (AGENTS, QUICKSTART, SUBMIT):
        text = _text(path)
        assert "<path>.verdict.json" not in text and "<the path>.verdict.json" not in text, path


def test_submit_md_has_no_repeated_section():
    """A stacked PR squashed onto main once applied a section twice; this names that cause directly."""
    heads = [ln for ln in _text(SUBMIT).splitlines() if ln.startswith("## ")]
    assert len(heads) == len(set(heads)), [h for h in heads if heads.count(h) > 1]
