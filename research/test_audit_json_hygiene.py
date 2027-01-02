"""Committed audit JSON under research/audits/ stays compact (issue #9075).

AGENTS.md asks for committed machine-read ledgers to be indented by one
space ("Compact by default"). Size is already capped for anything a pull
request adds (``verify/check_added_blobs.py`` and the research/ size guard in
``verify/check_submission_scope.py``), so this test covers the other half:
every JSON file under research/audits/ parses, and its nesting is written
with a one-space indent or on one line. A file written with ``indent=2`` or
wider doubles its leading whitespace for nothing a reader uses.

One file predates the rule and is kept as written: rewriting a committed
ledger adds a second copy of it to the history for a few kilobytes of saving
in the working tree (measured on issue #9075), so the existing file is listed
here rather than reformatted. The list only shrinks.
"""

import glob
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDITS = os.path.join(ROOT, "research", "audits")
# committed before the rule; see the module docstring
GRANDFATHERED = {"annihilator-sweep-2026-10-04.json"}


def _audit_json():
    return sorted(glob.glob(os.path.join(AUDITS, "**", "*.json"), recursive=True))


def indent_of(text):
    """Return the indent of the first nested line, or 0 for a file on one line or with no nesting."""
    m = re.search(r"^[\[{]\s*\n( *)\S", text)
    return len(m.group(1)) if m else 0


def test_every_audit_json_parses_and_is_indented_by_at_most_one_space():
    files = _audit_json()
    assert files, "no JSON under research/audits/"
    wide = []
    for path in files:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        json.loads(text)  # a ledger that does not parse fails here with its name in the traceback
        if indent_of(text) > 1 and os.path.basename(path) not in GRANDFATHERED:
            wide.append(f"{os.path.relpath(path, ROOT)} (indent {indent_of(text)})")
    assert not wide, (
        "research/audits/ JSON is written with a one-space indent, json.dump(doc, f, indent=1) (AGENTS.md, "
        "'Compact by default'; issue #9075):\n" + "\n".join(wide)
    )


def test_the_grandfathered_files_still_exist_and_still_need_the_exemption():
    for name in GRANDFATHERED:
        path = os.path.join(AUDITS, name)
        assert os.path.exists(path), f"{name} is gone; drop it from GRANDFATHERED"
        with open(path, encoding="utf-8") as f:
            assert indent_of(f.read()) > 1, f"{name} is compact now; drop it from GRANDFATHERED"


def test_indent_of_reads_the_first_nested_line():
    assert indent_of('{\n "a": 1\n}') == 1
    assert indent_of('{\n  "a": 1\n}') == 2
    assert indent_of('{"a": 1}') == 0
    assert indent_of("[\n    1,\n    2\n]") == 4
