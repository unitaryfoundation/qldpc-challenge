"""A new entry derived from a board entry names it, and its n and k fit the operation (issue #19522).

Half the entries added in the last week of December 2026 were built from an
entry already on the board: halved, doubled, lifted, shortened, punctured, a
check added or removed, or a template reused at a new period. Their
provenance.construction said so in prose, but nothing a tool could read, and
nothing checked that the parent existed or that the numbers fit. This check
reads `provenance.derived_from`:

    "derived_from": {"entry": "codes/<slug>.json", "operation": "<name>"}

and applies two rules to the entries a PR adds:

  required  an entry whose provenance.construction names a board entry
            (codes/<slug>.json, other than its own) carries derived_from, or
            provenance.clifford_relabel_of, which the verifier already checks
            (issue #2802). A construction that names an entry only to compare
            with it or to credit it moves that path to the note or to
            provenance.references.
  fits      the named parent is on the board (the base branch, or added by the
            same PR), is not the entry itself, and the entry's n and k fit the
            operation as OPERATIONS states it. Where the operation fixes
            nothing (template, other) only the parent is checked.

What this cannot do: tell a derived code from an independent one. An entry
whose construction names no board entry is not asked for a parent, and a
declared operation is taken at its word beyond its n and k. So `required` is a
floor, set where the claim is checkable: the construction text itself points at
the entry.

Entries already on the board are not judged, and neither is an edit or a
distance correction of one: an added document with the stabilizer group of an
entry the PR changes or removes is a revision (check_frontier.revisions_of). A
parent renamed after its child was filed is not followed: derived_from names
the parent as it was when the child was filed, and is checked only then.

Usage:
  python verify/check_derived.py --root PATH --base origin/main [--enforce]
  python verify/check_derived.py --enforce --fetch --base upstream/main   # as the pre-push hook runs it

CI passes --enforce. Without it every finding is a warning and the exit status is 0.
"""

import argparse
import json
import os
import re
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)  # trusted verify/ only
import check_frontier as frontier  # noqa: E402

SLUG = r"[0-9]+-[0-9]+-[0-9]+[a-z0-9-]*"
ENTRY = re.compile(rf"^codes/({SLUG})\.json$")
NAMED = re.compile(rf"codes/({SLUG})\.json")


def _halve(n, k, pn, pk):
    return 2 * n == pn and 2 * k == pk, f"n = {pn}/2 and k = {pk}/2"


def _double(n, k, pn, pk):
    return n == 2 * pn and k == 2 * pk, f"n = 2 x {pn} and k = 2 x {pk}"


def _lift(n, k, pn, pk):
    return n % pn == 0 and n >= 2 * pn, f"n a multiple m x {pn} with m >= 2"


def _fewer_qubits(n, k, pn, pk):
    return n < pn, f"n < {pn}"


def _check_deletion(n, k, pn, pk):
    return n == pn and k >= pk, f"n = {pn} and k >= {pk}"


def _check_addition(n, k, pn, pk):
    return n == pn and k <= pk, f"n = {pn} and k <= {pk}"


def _unchecked(n, k, pn, pk):
    return True, "nothing about n and k"


# name -> (rule, what the rule is). The schema's enum lists the same names
# (test_check_derived.py holds the two together).
OPERATIONS = {
    "halve": (_halve, "a symplectic halving or mirror fold (X-SYMPLECTIC-HALVE): n = parent n / 2, k = parent k / 2"),
    "double": (_double, "a symplectic doubling (X-SYMPLECTIC-DOUBLE): n = 2 parent n, k = 2 parent k"),
    "lift": (
        _lift,
        "a cover or lift of the parent code itself by a group of order m >= 2 (A-COVER): "
        "n = m parent n; k is not fixed",
    ),
    "shorten": (
        _fewer_qubits,
        "qubits removed (shortening, contraction, site projection), checks added to repair or not: "
        "n < parent n; k is not fixed",
    ),
    "puncture": (
        _fewer_qubits,
        "qubits removed by puncturing, checks added to repair or not: n < parent n; k is not fixed",
    ),
    "check_deletion": (_check_deletion, "checks removed, qubits kept: n = parent n, k >= parent k"),
    "check_addition": (_check_addition, "checks added, qubits kept: n = parent n, k <= parent k"),
    "template": (
        _unchecked,
        "the parent's base matrix, template, pairing or support pattern reused at new parameters "
        "(a new lift period, new shifts, a new fold); n and k are not fixed by the parent's",
    ),
    "other": (
        _unchecked,
        "an operation not listed (copies glued, a concatenation, a check split, a deformation); "
        "n and k are not checked",
    ),
}


def _slug(path):
    m = ENTRY.match(path or "")
    return m[1] if m else None


def named_entries(construction, own=None):
    """Return the slugs `construction` names as codes/<slug>.json, in order, less `own`."""
    seen = dict.fromkeys(NAMED.findall(construction if isinstance(construction, str) else ""))
    seen.pop(own, None)
    return list(seen)


def _fix():
    return (
        'add provenance.derived_from: {"entry": "codes/<parent>.json", "operation": "<name>"} with one of '
        + ", ".join(OPERATIONS)
        + " (schema/SCHEMA.md)"
    )


def findings(path, doc, read):
    """Return [(what is wrong, how to fix it)] for the new entry `doc` at `path`.

    `read(slug)` returns the board's document for codes/<slug>.json, or None
    when there is none.
    """
    own = _slug(path)
    prov = doc.get("provenance") if isinstance(doc, dict) else None
    prov = prov if isinstance(prov, dict) else {}
    declared = prov.get("derived_from")
    if declared is None:
        if prov.get("clifford_relabel_of") is not None:
            return []  # the verifier checks that parent (same n and k, on the board)
        named = [s for s in named_entries(prov.get("construction"), own) if read(s) is not None]
        if not named:
            return []
        listed = ", ".join(f"codes/{s}.json" for s in named)
        return [
            (
                f"provenance.construction names the board entr{'y' if len(named) == 1 else 'ies'} {listed} "
                "but the entry declares no parent",
                f"if the code was built from {'it' if len(named) == 1 else 'one of them'}, {_fix()}; if the "
                "construction only compares with or credits it, move the path to the note or provenance.references",
            )
        ]
    if not isinstance(declared, dict) or not isinstance(declared.get("entry"), str):
        return [("provenance.derived_from is not an object with an entry path", _fix())]
    entry, op = declared["entry"], declared.get("operation")
    out = []
    parent_slug = _slug(entry)
    if parent_slug is None:
        out.append((f"provenance.derived_from.entry {entry!r} is not a codes/<slug>.json path", _fix()))
    if op not in OPERATIONS:
        out.append((f"provenance.derived_from.operation {op!r} is not a known operation", _fix()))
    if out:
        return out
    if parent_slug == own:
        return [(f"provenance.derived_from names {entry}, the entry itself", "name the entry it was built from")]
    parent = read(parent_slug)
    if parent is None:
        return [
            (
                f"provenance.derived_from names {entry}, which is not on the board",
                "name the parent as the board has it now (a revision may have renamed it), or add it in the same PR",
            )
        ]
    rule, says = OPERATIONS[op]
    n, k, pn, pk = doc.get("n"), doc.get("k"), parent.get("n"), parent.get("k")
    if not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in (n, k, pn, pk)):
        return []  # the verifier reports the entry's own defects, and the parent is a board entry
    ok, wanted = rule(n, k, pn, pk)
    if ok:
        return []
    return [
        (
            f"[[{n},{k}]] does not fit operation {op!r} of the parent {entry} [[{pn},{pk}]], which gives {wanted}",
            f"{op}: {says}. Name the right parent or operation ('other' checks only the parent)",
        )
    ]


def new_entries(root, base):
    """Return ({path: document} of the entries the PR adds, less revisions, {path: text} the base moved)."""
    touched = frontier.changes(root, base)
    fork = frontier._git(root, "merge-base", base, "HEAD").strip()
    new, old = {}, {}
    for path, status in touched.items():
        if status != "D":
            try:
                with open(os.path.join(root, path), encoding="utf-8") as f:
                    doc = json.load(f)
                if not (isinstance(doc, dict) and isinstance(doc.get("n"), int) and isinstance(doc.get("k"), int)):
                    raise ValueError("no integer n and k")
                new[path] = doc
            except ValueError as e:  # verify_all reports the entry's own defects
                print(f"note: {path} is not read ({type(e).__name__}: {e})")
        if status != "A":
            old[path] = json.loads(frontier._git(root, "show", f"{fork}:{path}"))
    revisions = frontier.revisions_of(new, old)
    for path in sorted(revisions):
        print(f"{path}: an edit or a correction of an existing entry, not a new one")
    return {p: d for p, d in new.items() if p not in revisions}, frontier.moved_on_base(root, base)


def check(root, base):
    """Return the messages of the entries this PR may not add as they are."""
    added, moved = new_entries(root, base)

    def read(slug):
        try:
            doc = frontier._read(root, f"codes/{slug}.json", moved)
        except (OSError, ValueError):
            return None
        return doc if isinstance(doc, dict) else None

    messages = []
    for path in sorted(added):
        messages += [f"{path}: {what}; {fix}" for what, fix in findings(path, added[path], read)]
    if not messages:
        print(f"{len(added)} new entr{'y' if len(added) == 1 else 'ies'}: each names its parent, or names none")
    return messages


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=os.path.dirname(_HERE), help="the submitted checkout (default: this repository)")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--fetch", action="store_true", help="fetch the base first, for a local run")
    ap.add_argument("--enforce", action="store_true", help="fail on a finding instead of warning")
    args = ap.parse_args(argv)
    kind = "error" if args.enforce else "warning"
    try:
        if args.fetch:
            frontier.fetch_base(args.root, args.base)
        messages = check(args.root, args.base)
    except (subprocess.CalledProcessError, OSError, ValueError) as e:
        detail = str(getattr(e, "stderr", None) or e).strip()
        messages = [f"the derived-from check could not run: {detail}"]
    for m in messages:
        print(f"::{kind}::{m} (schema/SCHEMA.md, provenance.derived_from)")
    return 1 if messages and args.enforce else 0


if __name__ == "__main__":
    sys.exit(main())
