"""Bind a submission to the person opening the PR.

Author handles in a code's provenance are self-reported, so without a check
anyone could submit a code under someone else's @handle. This asserts that the
GitHub user opening the PR is listed among the @handle authors of every code
they add or change. Literature baselines (no @handle authors) are exempt, and a
maintainer submitting on someone's behalf just adds themselves as a co-author.

It also checks attribution metadata that a change adds or rewrites: a
provenance.model that names no version or is not in its canonical spelling is
refused (with the canonical value in the message), and an author value that
names a model or tool instead of a person/account is refused. Existing legacy
spellings are left alone when an unrelated change does not touch them.

Refutation binding (issue #611): a PR author who is NOT an author of a code may
still tighten its distance claim, provided the change is exactly a refutation
and nothing else. The alternative binding holds when every difference from the
base version is confined to the distance block (plus the name string and an
append to provenance.notes), every witness_provenance the PR adds lists the PR
author in found_by, and at least one side's value strictly decreases. Together
these mean the path can only ever be used to tighten a claim, never to alter a
construction or its authorship -- the witness itself is machine-verified by the
distance checks, so a bogus claim cannot pass regardless.

Relatedly, on a change to an existing code the author list itself may only be
edited by someone already on it: without that, adding (or swapping in) your own
handle would grant edit rights over anyone's entry, which is the hole the
refutation binding exists to avoid. A refuted 'exact' claim must demote to
upper_bound, and no correction may claim 'exact' at the new value without going
through certification. New submissions are unaffected.

Four more bindings exist for contributed artifacts, and they mirror the
refutation binding's credit model exactly: a change that ONLY adds a first
`locality` block, ONLY a first `circuit` block, ONLY a first `benchmark`
block, or ONLY a first `architecture` block (the code had none), binds when
that block's `contributed_by.by` lists the PR author. `provenance`
must be byte-identical apart from an append to notes -- in particular
`authors` and `model` never change, so the credit lives beside the artifact
(like witness_provenance.found_by) and can never widen the contributor's edit
rights over the code: they are still not a listed author on the next PR, and
any later change must itself pass a binding.

One further binding covers verified transversal-gate claims (issue #11082):
a non-author may add claims in the legacy in-circuit `circuit.logicals` /
`circuit.gates` fields on an existing circuit tier, or in the schema-0.8
top-level `transversal_gates` block when a circuit tier is absent, while
keeping every existing gate claim, the logical basis, and every other field
of the gate block (and, for the in-circuit form, every other circuit field --
schedule, d_circ, rounds, notes, ler, `circuit.contributed_by`) unchanged,
provided the appended `provenance.notes` name the PR author. Gate claims are
checked mechanically by `verify/transversal_gates.py` and are non-ranking, so
the binding adds a verified fact without changing the code's standing or
widening edit rights over the rest of the entry. Credit lives in appended
notes, not `circuit.contributed_by`, because that field names who made the
committed memory schedule, not who added non-ranking gate facts.

One more binding covers the one field that carries no claim: a change that
ONLY corrects `family` binds for anyone. The schema says that tag is "used
only as a filterable tag, never for ranking", and the verifier accepts any
well-formed value, so a wrong one changes nothing about what an entry
asserts. What it does is hide the entry from every query by family, including
the queries that set campaign targets, which costs everyone who searches and
costs its author nothing. That is the one case where reserving the fix to the
author protects the wrong party. It is the narrowest form that can work: the
tag and nothing else, not the name, not provenance, not a note.

A binding for a renamed Clifford parent: `provenance.clifford_relabel_of`
names another entry by slug, and a distance revision renames that entry, so
whoever revises a parent has to repoint its children or leave them dangling
(check_submission_scope.py refuses the rename until they do). A change to a
child that ONLY moves that field from a slug this same PR renames to the new
slug binds for anyone, provided the renamed entry's n, k, code_type and checks
are unchanged, so the child still names the code its author named. The rename
itself has to pass a binding of its own.

A binding for measured-rate points (schema 0.5, issue #1278): a change that
ONLY adds points to `circuit.ler`, keeping every point the entry already
carried byte-identical (the pre-0.5 single object counts as one point), binds
for anyone. A point is a claim about the committed circuit at a physical
rate, and the gate re-measures every point it can afford and the weekly run
the rest, so a planted point is caught the way a planted distance is;
removing or altering an existing point, or touching anything else in the
entry, stays with the listed authors. This is what lets a maintainer carry
the board's entries through a schema change in the tier without owning them.
Replacing an existing artifact stays with the code's listed authors, which
matters more for circuits than for layouts: the circuit tier is penalty-only
(d_circ is clamped to <= d), so a donated schedule can lower an entry's score
where a donated layout can only improve its class. Reserving replacement
means a mediocre donated schedule is always the authors' to beat with a
better one.

A binding for a better schedule (PRs #3621 and #3623): a change that
replaces an existing `circuit` block with one whose claimed d_circ is no
lower on either side and higher on at least one, at no fewer rounds, with
the PR author credited in the new block's `contributed_by.by`, binds for
anyone. That is the one replacement the penalty-only argument does not
reach: it cannot lower the entry's standing, and the claim it makes is
checked the way a first donated tier's is (gate_changed.py re-derives the
committed DEMs and re-runs the circuit search whenever the claim surface
changes), so a schedule that does not support its d_circ is refuted there.
The new block may not drop a key the old one carried, and an old block
carrying measured-rate points (`circuit.ler`) stays with the listed
authors: those points measure the schedule being replaced, and discarding
them is their call. A reading that is the same or lower anywhere remains a
replacement, reserved as above.

The artifacts under `circuits/<slug>/` are part of that entry's claim surface,
so a diff there counts as a change to `codes/<slug>.json` -- the same mapping
gate_changed.py prices the circuit search on. Otherwise someone's committed
.stim/.dem files could be swapped with their JSON left untouched, and this
gate, which diffs only `codes/`, would never see it. A binding that describes
a change to the JSON alone (every one but a first circuit tier and a better
schedule) therefore also requires the entry's committed circuits to hold what
they held on the base, and so do a name put right and a move onto the entry's
own slug. Contents are compared across a rename, since a distance revision
moves circuits/<old>/ to circuits/<new>/ along with the entry.

Fails CLOSED only on a definite author/PR-author mismatch. Anything ambiguous
(no author info, git/parse error) fails OPEN with a warning -- a bug here must
not block legitimate contributions, since impersonation is lower-stakes than the
distance checks and is also caught in human review.

Usage:
  python verify/check_authorship.py --author <github-login> [--root PATH] [--base origin/main]
  python verify/check_authorship.py --author <login> codes/a.json codes/b.json
"""

import json
import os
import re
import subprocess
import sys
from fractions import Fraction

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import attribution
from qldpc_verify import is_stabilizer, sides

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HANDLE = attribution.HANDLE


def changed_codes(base, root=ROOT):
    """{path: status} for codes changed vs base; status is A, M, or D.

    --no-renames matters: a refutation renames codes/<n>-<k>-<d>.json to the
    new d while changing only the distance block, which git otherwise folds
    into a single R line (98% similar on a real board file) that used to
    parse as neither added nor modified -- the gate then checked nothing at
    all. Splitting renames back into D + A keeps every path visible; the R
    branch below is belt-and-braces in case the flag is ever lost.
    """
    try:
        out = subprocess.check_output(
            ["git", "diff", "--name-status", "--no-renames", f"{base}...HEAD", "--", "codes", "circuits"],
            cwd=root,
            text=True,
        )
    except Exception as e:
        print(f"(could not diff vs {base}: {e}); skipping authorship check")
        return None
    changes, from_circuits = {}, set()
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0][:1]
        if status == "R" and len(parts) >= 3:
            paths = parts[1:3]
            if parts[1].endswith(".json"):
                changes[parts[1]] = "D"
            if parts[2].endswith(".json"):
                changes[parts[2]] = "A"
        else:
            paths = parts[1:2]
            if parts[1].endswith(".json"):
                changes[parts[1]] = status
        from_circuits.update(p for p in map(code_for_circuit_path, paths) if p)
    # A diff under circuits/<slug>/ is a change to that entry's circuit-tier
    # claim, so bind it to the code even when the JSON is untouched: swapping
    # someone's committed circuits is an edit to their entry. An explicit
    # status on the JSON always wins (a rename's D/A, a real modification).
    for path in from_circuits:
        changes.setdefault(path, "M")
    return changes


def circuits_changed(base, root, slug):
    """Report whether memory_x.stim or memory_z.stim under circuits/<slug>/ changed vs base.

    Fails closed (True) when the diff cannot be computed, as gate_changed.py
    does.
    """
    try:
        out = subprocess.check_output(
            [
                "git",
                "diff",
                "--name-only",
                "--no-renames",
                f"{base}...HEAD",
                "--",
                f"circuits/{slug}/memory_x.stim",
                f"circuits/{slug}/memory_z.stim",
            ],
            cwd=root,
            text=True,
        )
        return bool(out.strip())
    except Exception:
        return True


def circuits_replaced(base, root, base_slug, slug):
    """Report whether the entry's memory circuits differ in content from the base's.

    Unlike `circuits_changed`, a move is not a change: circuits/<base_slug>/
    at the merge base is compared with circuits/<slug>/ at HEAD, file by file,
    on git's mode and blob id. A file added or dropped counts as a change.
    Fails closed (True) when git cannot answer.
    """

    def tree_entry(rev, name):
        out = subprocess.check_output(["git", "ls-tree", rev, "--", name], cwd=root, text=True)
        return out.split("\t")[0]

    try:
        fork = subprocess.check_output(["git", "merge-base", base, "HEAD"], cwd=root, text=True).strip()
        return any(
            tree_entry(fork, f"circuits/{base_slug}/{name}") != tree_entry("HEAD", f"circuits/{slug}/{name}")
            for name in ("memory_x.stim", "memory_z.stim")
        )
    except Exception:
        return True


def code_for_circuit_path(path):
    """codes/<slug>.json for memory_{x,z}.stim under circuits/<slug>/, else None."""
    parts = path.split("/")
    if len(parts) == 3 and parts[0] == "circuits" and parts[2] in ("memory_x.stim", "memory_z.stim"):
        return f"codes/{parts[1]}.json"
    return None


def handles(doc):
    auth = (doc.get("provenance") or {}).get("authors") or []
    out = []
    for a in auth:
        m = HANDLE.match(str(a).strip())
        if m:
            out.append(m.group(1).lower())
    return out


def load_base_doc(base, path, root):
    """The base-revision content of path, or None if unavailable."""
    try:
        out = subprocess.check_output(["git", "show", f"{base}:{path}"], cwd=root, text=True, stderr=subprocess.DEVNULL)
        return json.loads(out)
    except Exception:
        return None


def base_counterpart(path, doc, changes):
    """The base-revision path this file revises: itself when modified, or the
    deleted codes/<n>-<k>-*.json when a refutation renamed the file.
    """
    if changes.get(path) == "M":
        return path
    prefix = os.path.join(os.path.dirname(path), f"{doc.get('n')}-{doc.get('k')}-")
    matches = [p for p, s in changes.items() if s == "D" and p.startswith(prefix)]
    return matches[0] if len(matches) == 1 else None


LEAD_PARAMS = re.compile(r"^\s*\[\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]\]")


def leading_params(name):
    """The (n, k, d) a name states up front, or None when it states none.

    A name whose leading bracket is not three plain integers (a "<=" bound, a
    bare title, no bracket) is making no claim about the parameters.
    """
    m = LEAD_PARAMS.match(name or "")
    return tuple(int(x) for x in m.groups()) if m else None


def own_params(doc):
    return (doc.get("n"), doc.get("k"), (doc.get("distance") or {}).get("d"))


def is_name_correction(base_doc, doc):
    """Does doc differ from base_doc by exactly a name put right?

    The leading [[n,k,d]] of a name restates what the entry already says, so a
    name that has fallen behind a refutation is stale derived data rather than
    a claim of its own. Correcting it to the entry's own parameters, and
    changing nothing else, needs no binding.
    """
    for key in set(base_doc) | set(doc):
        if key != "name" and base_doc.get(key) != doc.get(key):
            return False
    return leading_params(doc.get("name")) == own_params(doc) and leading_params(base_doc.get("name")) != own_params(
        doc
    )


def is_slug_correction(path, base_path, doc):
    """Is this a byte-identical move of an entry onto its own [[n,k,d]] slug?

    The slug is derived data: codes/<n>-<k>-<d>.json restates what the JSON
    already says. A move that makes the path agree with the file it holds
    changes no claim, no witness, and no author, so it is not an edit to the
    entry in the sense the bindings below police. A move to any other name
    would rename the board's canonical slug, and that is not covered here.
    """
    if base_path is None or base_path == path:
        return False
    want = f"{doc.get('n')}-{doc.get('k')}-{doc.get('distance', {}).get('d')}.json"
    return os.path.basename(path) == want


def found_by_handles(side):
    wp = (side or {}).get("witness_provenance") or {}
    out = []
    for a in wp.get("found_by") or []:
        m = HANDLE.match(str(a).strip())
        if m:
            out.append(m.group(1).lower())
    return out


def refutation_binding(author, base_doc, new_doc):
    """Does new_doc differ from base_doc by exactly a refutation credited to
    author? Returns (ok, reason-if-not).
    """
    keys = set(base_doc) | set(new_doc)
    for key in keys - {"distance", "name", "schema_version", "provenance"}:
        if base_doc.get(key) != new_doc.get(key):
            return False, f"field '{key}' changed (only the distance claim may change)"

    bp, np_ = base_doc.get("provenance") or {}, new_doc.get("provenance") or {}
    for key in set(bp) | set(np_):
        if key == "notes":
            continue
        if bp.get(key) != np_.get(key):
            return False, f"provenance.{key} changed (authors and construction are the constructor's)"
    old_notes, new_notes = bp.get("notes", ""), np_.get("notes", "")
    if not new_notes.startswith(old_notes):
        return False, "provenance.notes may only be appended to"

    bd, nd = base_doc.get("distance") or {}, new_doc.get("distance") or {}
    # the sides a document carries: X and Z for a CSS code, the single Pauli
    # side P for a stabilizer code (code_type itself is frozen above)
    for side in sides(new_doc):
        if not (bd.get(side) and nd.get(side)):
            return False, f"distance.{side} is missing"
    tightened = 0
    for side in sides(new_doc):
        bs, ns = bd[side], nd[side]
        if bs == ns:
            continue
        if author not in found_by_handles(ns):
            return False, (f"distance.{side} changed but its witness_provenance.found_by does not list @{author}")
        if ns.get("value", 0) < bs.get("value", 0):
            # A falsified claim can only be an upper bound now: a refuted
            # 'exact' must demote, and nothing may claim 'exact' at the new
            # value without going through certification.
            if ns.get("confidence") != "upper_bound":
                return False, (f"distance.{side}.confidence must become upper_bound when the value is corrected")
            tightened += 1
        elif (
            ns.get("value") == bs.get("value")
            and ns.get("witness") == bs.get("witness")
            and ns.get("confidence") == bs.get("confidence")
        ):
            pass  # survival stamp: witness_provenance recorded, claim untouched
        else:
            return False, (f"distance.{side}.value did not strictly decrease and its witness or confidence changed")
    if tightened == 0:
        return False, "no side's distance strictly decreased"
    if nd.get("d") != min(nd[s].get("value", 0) for s in sides(new_doc)):
        return False, ("distance.d is not P.value" if is_stabilizer(new_doc) else "distance.d is not min(dX, dZ)")
    return True, ""


def contributed_by_handles(block):
    """@handles credited in a contributed artifact's contributed_by block."""
    cb = (block or {}).get("contributed_by") or {}
    out = []
    for a in cb.get("by") or []:
        m = HANDLE.match(str(a).strip())
        if m:
            out.append(m.group(1).lower())
    return out


def addition_binding(author, base_doc, new_doc, field, noun):
    """Does new_doc differ from base_doc by exactly the addition of a first
    `field` artifact credited to author? Returns (ok, reason-if-not).

    Allowed: add `field` where none existed, with the PR author listed in
    <field>.contributed_by.by; append to provenance.notes; change `name` and
    `schema_version`. Everything else -- checks, distance, and ALL other
    provenance including authors and model -- must be byte-identical. Credit
    lives beside the artifact (as witness_provenance.found_by does for
    refutations), so the binding never widens the contributor's edit rights
    over the code (issue #611). The artifact's own validity -- a layout's
    spacing, layers, radius and class; a circuit's noise recipe, parallelism
    and witnesses -- is the verifier's job, not this gate's.
    """
    if field in (base_doc or {}):
        return False, (f"the entry already has {noun}; replacing one is reserved to its listed authors")
    if field not in new_doc:
        return False, f"no {field} block was added"
    for key in (set(base_doc) | set(new_doc)) - {field, "name", "schema_version", "provenance"}:
        if base_doc.get(key) != new_doc.get(key):
            return False, (f"field '{key}' changed (adding {noun} may only add {field})")

    bp, np_ = base_doc.get("provenance") or {}, new_doc.get("provenance") or {}
    for key in (set(bp) | set(np_)) - {"notes"}:
        if bp.get(key) != np_.get(key):
            return False, (
                f"provenance.{key} changed (credit for {noun} lives in {field}.contributed_by, not in provenance)"
            )
    old_notes, new_notes = bp.get("notes", ""), np_.get("notes", "")
    if not new_notes.startswith(old_notes):
        return False, "provenance.notes may only be appended to"

    if author not in contributed_by_handles(new_doc.get(field)):
        return False, (f"{field}.contributed_by.by does not list the PR author @{author}")
    return True, ""


def layout_binding(author, base_doc, new_doc):
    """Exactly a first `locality` block credited to author (addition_binding).
    A contributed layout can only sharpen the entry's locality class.
    """
    return addition_binding(author, base_doc, new_doc, "locality", "a layout")


def circuit_binding(author, base_doc, new_doc):
    """Exactly a first `circuit` block credited to author (addition_binding).

    The tier is penalty-only -- d_circ is clamped to <= d and can only
    discount a score -- so unlike a layout, a donated schedule can lower the
    entry's standing. It is still a true fact about the code (the same
    principle that lets a non-author refute a distance), and reserving
    REPLACEMENT to the listed authors, except the strict rise of
    circuit_improvement_binding, leaves a mediocre donated schedule theirs
    to beat. The committed circuits/<slug>/ artifacts are checked by
    verify/circuit_verify.py and re-gated by gate_changed.py, so a donated
    tier cannot under-claim d_circ without a valid witness at that weight.
    """
    return addition_binding(author, base_doc, new_doc, "circuit", "a circuit tier")


def _gate_claim_block_ok(base_block, new_block, label):
    """Check that new_block only adds genuinely new gate claims to base_block.

    Existing claims must be preserved byte-identically, each added claim must
    be absent from the base claims and from the rest of the new list, and any
    existing logical basis must be preserved unchanged.
    """
    base_gates = base_block.get("gates") or []
    new_gates = new_block.get("gates")
    if not isinstance(base_gates, list):
        return False, f"{label}.gates on the base is not a list"
    if not isinstance(new_gates, list) or not new_gates:
        return False, f"the change adds no {label}.gates claims"
    if len(new_gates) <= len(base_gates):
        return False, (f"gate-claim contributions may only add claims; existing {label}.gates claims must be preserved")
    remaining = list(base_gates)
    added_gates = []
    for gate in new_gates:
        if gate in remaining:
            remaining.remove(gate)
        else:
            added_gates.append(gate)
    if remaining:
        return False, (f"gate-claim contributions may only add claims; existing {label}.gates claims must be preserved")
    if not added_gates:
        return False, f"the change adds no new {label}.gates claims (every new claim was already present)"
    for i, gate in enumerate(added_gates):
        if gate in base_gates:
            return False, f"a new {label}.gates claim must be absent from the existing claims"
        if gate in added_gates[i + 1 :]:
            return False, f"{label}.gates may not add the same claim twice"
    # a basis-free claim (no logical_action) needs no basis; an explicit
    # action is written in one, so the block must carry it
    explicit = any(isinstance(g, dict) and "logical_action" in g for g in new_gates)
    if explicit and not isinstance(new_block.get("logicals"), dict):
        return False, f"{label}.gates with a logical_action requires {label}.logicals"
    if "logicals" in base_block and base_block["logicals"] != new_block["logicals"]:
        return False, (
            f"{label}.logicals changed (the existing logical basis must be preserved when adding gate claims)"
        )
    return True, ""


def _gate_claim_migration_ok(base_doc, new_doc):
    """Check a pure relocation of legacy in-circuit gate claims to the top level.

    The base carries `circuit.logicals` / `circuit.gates` and no top-level
    block; the new doc carries the same `logicals` and `gates` under
    `transversal_gates` and drops them from `circuit`. Nothing else moves: every
    other top-level field (including `provenance`) stays byte-identical except
    `schema_version` (which must become 0.8, the version the top-level block
    requires). Every other `circuit` field (d_circ, rounds, stim_version, notes,
    ler, contributed_by, ...) stays byte-identical. Returns (ok, detail).
    """
    bc, nc = base_doc.get("circuit"), new_doc.get("circuit")
    if not isinstance(bc, dict) or not isinstance(nc, dict):
        return False, "the migration needs a circuit tier on both sides"
    if not ("gates" in bc or "logicals" in bc):
        return False, "the base circuit carries no legacy gate claims to migrate"
    if "gates" in nc or "logicals" in nc:
        return False, "circuit.gates/circuit.logicals were not moved out of the circuit block"
    nt = new_doc.get("transversal_gates")
    if not isinstance(nt, dict):
        return False, "the migration must add a top-level transversal_gates block"
    # the same claims and basis, byte-identically, under the new location
    if bc.get("gates") != nt.get("gates"):
        return False, "the migrated transversal_gates.gates differ from the legacy circuit.gates"
    if bc.get("logicals") != nt.get("logicals"):
        return False, "the migrated transversal_gates.logicals differ from the legacy circuit.logicals"
    if (set(nt) - {"gates", "logicals"}):
        return False, "the migrated transversal_gates block may carry only gates and logicals"
    for key in (set(base_doc) | set(new_doc)) - {"circuit", "transversal_gates", "schema_version"}:
        if base_doc.get(key) != new_doc.get(key):
            return False, f"field '{key}' changed (a gate-claim migration may move only the gate block)"
    for key in (set(bc) | set(nc)) - {"gates", "logicals"}:
        if bc.get(key) != nc.get(key):
            return False, f"circuit.{key} changed (a gate-claim migration leaves the circuit tier unchanged)"
    if new_doc.get("schema_version") != "0.8":
        return False, "the top-level transversal_gates block requires schema_version 0.8"
    return True, ""


def gate_claims_binding(author, base_doc, new_doc):
    """Allow adding only verified gate claims, credited in provenance.notes.

    The claims live in the top-level `transversal_gates` block or the legacy
    in-circuit `circuit.logicals` / `circuit.gates` fields. Allowed: add gate
    claims to the existing gate list (every existing claim
    preserved, and each added claim absent from both the base claims and the
    rest of the new list), add the logical basis if the base had none (or
    keep the existing basis byte-identical), and append @author to
    provenance.notes. In the top-level form every other field stays
    byte-identical; in the legacy circuit form every other circuit field
    (d_circ, rounds, stim_version, notes, ler, contributed_by, ...) stays
    byte-identical. Outside the gate block only name, schema_version, and an
    append to provenance.notes may change. A pure relocation of legacy
    in-circuit claims to the top-level block (the representation cleanup of
    issue #11597) binds for anyone, because no claim changes and provenance
    stays byte-identical. The claims themselves are verified mechanically by
    verify/transversal_gates.py; this binding only decides who may add or
    relocate them.
    """
    migrating = (
        "transversal_gates" not in base_doc
        and isinstance(base_doc.get("circuit"), dict)
        and ("gates" in base_doc["circuit"] or "logicals" in base_doc["circuit"])
        and "transversal_gates" in new_doc
    )
    if migrating:
        # binds for anyone, because a pure relocation changes no claim and
        # leaves provenance byte-identical (same policy as family_binding)
        return _gate_claim_migration_ok(base_doc, new_doc)
    if "transversal_gates" in base_doc or "transversal_gates" in new_doc:
        bc = base_doc.get("transversal_gates")
        nc = new_doc.get("transversal_gates")
        if not isinstance(nc, dict):
            return False, "transversal_gates was removed, not extended with gate claims"
        if bc is not None and not isinstance(bc, dict):
            return False, "transversal_gates on the base is not an object"
        bc = bc or {}
        label = "transversal_gates"
        allowed = {"transversal_gates", "name", "schema_version", "provenance"}
        for key in (set(base_doc) | set(new_doc)) - allowed:
            if base_doc.get(key) != new_doc.get(key):
                return False, (
                    f"field '{key}' changed (adding gate claims may change only the transversal_gates block)"
                )
        for key in (set(bc) | set(nc)) - {"logicals", "gates"}:
            if bc.get(key) != nc.get(key):
                return False, (
                    f"transversal_gates.{key} changed "
                    "(a gate-claim contribution keeps other gate-block fields unchanged)"
                )
    else:
        bc, nc = base_doc.get("circuit"), new_doc.get("circuit")
        if not isinstance(bc, dict):
            return False, "the entry has no circuit tier to add gate claims to"
        if not isinstance(nc, dict):
            return False, "the circuit tier was removed, not extended with gate claims"
        label = "circuit"
        for key in (set(base_doc) | set(new_doc)) - {"circuit", "name", "schema_version", "provenance"}:
            if base_doc.get(key) != new_doc.get(key):
                return False, (f"field '{key}' changed (adding gate claims may change only the circuit block)")
        for key in (set(bc) | set(nc)) - {"logicals", "gates"}:
            if bc.get(key) != nc.get(key):
                return False, (
                    f"circuit.{key} changed (a gate-claim contribution keeps the schedule and claim fields unchanged)"
                )

    bp, np_ = base_doc.get("provenance") or {}, new_doc.get("provenance") or {}
    for key in (set(bp) | set(np_)) - {"notes"}:
        if bp.get(key) != np_.get(key):
            return False, "provenance.%s changed (adding gate claims changes only the gate-claim block)" % key
    old_notes, new_notes = bp.get("notes", ""), np_.get("notes", "")
    if not new_notes.startswith(old_notes):
        return False, "provenance.notes may only be appended to"
    if f"@{author}".lower() not in new_notes[len(old_notes) :].lower():
        return False, (
            "the appended provenance.notes do not name "
            f"@{author}, which is where a gate-claim contribution carries its credit"
        )
    return _gate_claim_block_ok(bc, nc, label)


def benchmark_binding(author, base_doc, new_doc):
    """Exactly a first `benchmark` block credited to author (addition_binding).

    A Tier B comparison against a surface-code baseline (issues #4601, #4603)
    is non-scoring metadata, so a donated one can neither raise nor lower the
    entry's standing; the verifier checks it against the entry and the board.
    Replacing one stays with the listed authors.
    """
    return addition_binding(author, base_doc, new_doc, "benchmark", "a benchmark block")


def architecture_binding(author, base_doc, new_doc):
    """Exactly a first `architecture` block credited to author (addition_binding).

    Tier C metadata (issues #4601, #4674) is non-scoring like the benchmark
    block it builds on, so a donated one moves no standing; the verifier
    checks it against the entry and the board. The schema ties the block to
    an existing benchmark block, so a donor to an entry that has neither adds
    the two in separate PRs. Replacing one stays with the listed authors.
    """
    return addition_binding(author, base_doc, new_doc, "architecture", "an architecture block")


def circuit_schedules(base, root, slug):
    """Depth and width of the entry's memory circuits on ``base`` and in the tree.

    ``{"base": {side: schedule_depth}, "new": {side: schedule_depth},
    "errors": [...]}``: the base files are read from git, the new ones from
    ``root``, each through ``circuit_tools.schedule_depth``. A file that is
    missing or does not parse is an error entry, and the shallower-schedule
    route refuses on any error, so an unreadable circuit cannot read as
    shallower.
    """
    import circuit_tools
    import stim

    out = {"base": {}, "new": {}, "errors": []}
    for side in ("X", "Z"):
        rel = f"circuits/{slug}/memory_{side.lower()}.stim"
        try:
            text = subprocess.check_output(
                ["git", "show", f"{base}:{rel}"], cwd=root, text=True, stderr=subprocess.DEVNULL
            )
            out["base"][side] = circuit_tools.schedule_depth(stim.Circuit(text))
        except Exception as e:  # noqa: BLE001 - reported, and the route refuses
            out["errors"].append(f"{rel} on {base}: {type(e).__name__}")
        try:
            circuit = stim.Circuit.from_file(os.path.join(root, rel))
            out["new"][side] = circuit_tools.schedule_depth(circuit)
        except Exception as e:  # noqa: BLE001 - reported, and the route refuses
            out["errors"].append(f"{rel}: {type(e).__name__}")
    return out


def _per_round(depth, rounds):
    """Layers per round as an exact fraction: (layers - 2) / rounds."""
    return Fraction(max(int(depth["layers"]) - 2, 0), max(int(rounds or 0), 1))


def shallower_schedule(bc, nc, schedules):
    """Decide whether the new schedule is strictly shallower than the committed one on both bases.

    The second way a non-author may replace a circuit tier (issue #6834): at
    equal ``d_circ`` the committed schedule can still be several times
    deeper than another that reads the same fault distance, and every TICK
    layer costs every idle data qubit a depolarizing fault, so the measured
    rate is worse by about the depth ratio while ``d_circ`` cannot see it.
    Strictly shallower means fewer layers per round, (layers - 2) / rounds,
    on both bases, with no basis addressing more qubits than before. Returns
    (ok, reason-if-not); ``schedules`` is :func:`circuit_schedules`'s result,
    and None (a caller without the files) refuses.
    """
    lead = "no side's circuit fault distance rose"
    if schedules is None:
        return False, lead
    if schedules.get("errors"):
        return False, (f"{lead}, and the schedules could not be compared: " + "; ".join(schedules["errors"]))
    for side in ("X", "Z"):
        b, n_ = schedules["base"].get(side), schedules["new"].get(side)
        if b is None or n_ is None:
            return False, f"{lead}, and the {side} memory circuit is missing"
        old, new = _per_round(b, bc.get("rounds")), _per_round(n_, nc.get("rounds"))
        if not new < old:
            return False, (
                f"{lead}, and the {side} memory circuit is not "
                f"shallower ({float(new):g} vs {float(old):g} "
                "layers per round)"
            )
        if n_["qubits"] > b["qubits"]:
            return False, (
                f"{lead}, and the shallower {side} memory circuit "
                f"addresses more qubits ({n_['qubits']} vs "
                f"{b['qubits']})"
            )
    return True, ""


def circuit_improvement_binding(author, base_doc, new_doc, schedules=None):
    """Does new_doc differ from base_doc by exactly a replacement of its
    circuit tier that raises the claimed fault distance, or reads the same
    fault distance from a strictly shallower schedule, credited to author?
    Returns (ok, reason-if-not).

    Replacement is otherwise reserved to the listed authors because the tier
    is penalty-only: a donated schedule that reads lower than the committed
    one lowers the entry's standing. One that reads no lower on either side
    and higher on at least one cannot, and it is a fact about the code in
    the sense a refutation is: gate_changed.py re-derives the committed DEMs
    and re-runs the circuit search on any changed claim surface, so a d_circ
    the new circuits do not support is refuted there, as for a first
    addition. Rounds may not drop (d_circ is non-increasing in rounds, so a
    reading at fewer rounds is a weaker claim, not a higher one), no key the
    old block carried may disappear, and an old block with measured-rate
    points stays with the listed authors, since the points measure the
    schedule being replaced. Outside the circuit block: append to
    provenance.notes, change `name` and `schema_version`, nothing else.
    Credit lives in the new block's contributed_by, as for a first addition,
    so the binding never widens the contributor's rights over the code.

    The second route (issue #6834): when no side rose, the replacement binds
    if every side read the same value and :func:`shallower_schedule` holds
    for ``schedules`` (the depths :func:`circuit_schedules` read from the
    committed files on base and in the tree). The gate still re-derives the
    detector error models and re-runs the circuit search, since the witnesses
    index the new circuits.
    """
    bc, nc = base_doc.get("circuit"), new_doc.get("circuit")
    if not isinstance(bc, dict):
        return False, "the entry has no circuit tier to improve"
    if not isinstance(nc, dict):
        return False, "the circuit tier was removed, not improved"
    for key in (set(base_doc) | set(new_doc)) - {"circuit", "name", "schema_version", "provenance"}:
        if base_doc.get(key) != new_doc.get(key):
            return False, (f"field '{key}' changed (a better schedule may replace the circuit block and nothing else)")

    bp, np_ = base_doc.get("provenance") or {}, new_doc.get("provenance") or {}
    for key in (set(bp) | set(np_)) - {"notes"}:
        if bp.get(key) != np_.get(key):
            return False, (
                f"provenance.{key} changed (credit for a schedule lives in circuit.contributed_by, not in provenance)"
            )
    old_notes, new_notes = bp.get("notes", ""), np_.get("notes", "")
    if not new_notes.startswith(old_notes):
        return False, "provenance.notes may only be appended to"

    if "ler" in bc:
        return False, (
            "the committed circuit carries measured-rate points; "
            "replacing a measured schedule is reserved to its "
            "listed authors"
        )
    missing = sorted(set(bc) - set(nc))
    if missing:
        return False, (f"circuit.{missing[0]} was dropped (a better schedule keeps every field the entry carried)")
    if (nc.get("rounds") or 0) < (bc.get("rounds") or 0):
        return False, (
            "circuit.rounds decreased (a fault distance read at fewer rounds is a weaker claim, not a higher one)"
        )

    bd, nd = bc.get("d_circ") or {}, nc.get("d_circ") or {}
    raised = 0
    for side in ("X", "Z"):
        bv = (bd.get(side) or {}).get("value")
        nv = (nd.get(side) or {}).get("value")
        if not isinstance(bv, int) or not isinstance(nv, int):
            return False, f"circuit.d_circ.{side}.value is missing"
        if nv < bv:
            return False, (
                f"circuit.d_circ.{side} fell from {bv} to {nv} "
                "(a lower reading is a replacement, reserved to "
                "the listed authors)"
            )
        raised += nv > bv
    if raised == 0:
        ok, why = shallower_schedule(bc, nc, schedules)
        if not ok:
            return False, why
    if author not in contributed_by_handles(nc):
        return False, (f"circuit.contributed_by.by does not list the PR author @{author}")
    return True, ""


def circuit_refutation_binding(author, base_doc, new_doc):
    """Decide whether new_doc differs from base_doc by exactly a circuit-tier refutation credited to author.

    Returns (ok, reason-if-not). A claimed d_circ is a witnessed upper bound, and an undetected logical
    fault set lighter than the claim in the committed DEM falsifies it the
    way a lighter logical falsifies a distance (issue #4717: exhaustive
    search found such sets on entries whose schedules claimed d_circ = d).
    The tier is penalty-only, so the correction lowers the entry's standing,
    but it is a fact about the committed schedule, checked by
    circuit_verify.py (the new witness is a fault set of exactly the new
    weight in the committed .dem) and re-gated by gate_changed.py (which
    searches for anything lighter than the new claim), so it binds for
    anyone, as a distance refutation does. Exactly: circuit.d_circ no higher
    on either side and strictly lower on at least one, each lowered side at
    confidence upper_bound with a witness of exactly the new weight, every
    other key of the circuit block unchanged (contributed_by, rounds, notes,
    ler, stim_version), the committed circuits/<slug>/ artifacts untouched
    (main() refuses the binding when they moved, since the witness indexes
    the committed .dem), and outside the block only provenance.notes, which
    may be appended to and must name @author, since circuitSideDistance has
    no witness_provenance to carry the credit.
    """
    bc, nc = base_doc.get("circuit"), new_doc.get("circuit")
    if not isinstance(bc, dict):
        return False, "the entry has no circuit tier to refute"
    if not isinstance(nc, dict):
        return False, "the circuit tier was removed, not refuted"
    for key in (set(base_doc) | set(new_doc)) - {"circuit", "provenance"}:
        if base_doc.get(key) != new_doc.get(key):
            return False, (
                f"field '{key}' changed (a circuit refutation "
                "lowers d_circ and appends to provenance.notes, "
                "nothing else)"
            )
    bp, np_ = base_doc.get("provenance") or {}, new_doc.get("provenance") or {}
    for key in (set(bp) | set(np_)) - {"notes"}:
        if bp.get(key) != np_.get(key):
            return False, (f"provenance.{key} changed (only notes may be appended to)")
    old_notes, new_notes = bp.get("notes", ""), np_.get("notes", "")
    if not new_notes.startswith(old_notes):
        return False, "provenance.notes may only be appended to"
    if f"@{author}".lower() not in new_notes[len(old_notes) :].lower():
        return False, (
            "the appended provenance.notes do not name "
            f"@{author}, which is where a circuit refutation "
            "carries its credit"
        )
    if set(bc) != set(nc):
        return False, ("the circuit block's keys changed (a refutation lowers d_circ and nothing else in the block)")
    for key in set(bc) - {"d_circ"}:
        if bc[key] != nc[key]:
            return False, (f"circuit.{key} changed (a refutation lowers d_circ and nothing else in the block)")
    bd, nd = bc.get("d_circ") or {}, nc.get("d_circ") or {}
    if set(bd) != set(nd):
        return False, "circuit.d_circ gained or lost a side"
    lowered = 0
    for side in sorted(bd):
        bs, ns = bd[side] or {}, nd[side] or {}
        bv, nv = bs.get("value"), ns.get("value")
        if not isinstance(bv, int) or not isinstance(nv, int):
            return False, f"circuit.d_circ.{side}.value is missing"
        if nv > bv:
            return False, (
                f"circuit.d_circ.{side} rose from {bv} to {nv} (a rise is the improvement binding, not a refutation)"
            )
        if nv == bv:
            if bs != ns:
                return False, (f"circuit.d_circ.{side} changed without its value decreasing")
            continue
        if ns.get("confidence") != "upper_bound":
            return False, (f"circuit.d_circ.{side}.confidence must be upper_bound at the corrected value")
        witness = ns.get("witness")
        if not isinstance(witness, list) or len(witness) != nv:
            return False, (f"circuit.d_circ.{side} witness does not have exactly {nv} mechanisms")
        lowered += 1
    if lowered == 0:
        return False, "no side's circuit fault distance strictly decreased"
    return True, ""


# The bindings a PR author who is not a listed author may still pass, with the
# phrase each prints on success. Declaration order is report order, except for
# the one `evident_binding` says the change was aiming for.
def family_binding(author, base_doc, new_doc):
    """Does new_doc differ from base_doc by exactly a corrected family tag?

    The other three bindings all describe adding or correcting a claim, and
    every one of them is reserved narrowly because a claim is what the board
    ranks. `family` is the one field the schema says is "used only as a
    filterable tag, never for ranking", and the verifier accepts any
    well-formed value, so a wrong one changes nothing about what an entry
    asserts. What it does is hide the entry: every query by family misses it.

    That asymmetry is the argument for this binding. A mis-tag costs everyone
    who searches by family and costs its author nothing, so leaving the fix
    to the author alone is the one case where the authorship rule protects
    the wrong party. `904-230-22` sat mis-tagged as the unrestricted x
    weight-8 leader while a campaign was scoped to hunt a target strictly
    worse than the board already held, because the leader was invisible to
    the query that set the target (#2366, #2633).

    Deliberately the narrowest possible form: the tag and nothing else. Not
    the name, not provenance, not a note explaining the change. A re-tag that
    wants to say anything is a re-tag the author should make.
    """
    keys = set(base_doc) | set(new_doc)
    for key in keys - {"family"}:
        if base_doc.get(key) != new_doc.get(key):
            return False, (f"field '{key}' changed (a family re-tag may change the family tag and nothing else)")
    old, new = base_doc.get("family"), new_doc.get("family")
    if old == new:
        return False, "the family tag is unchanged"
    if not new:
        return False, "a family re-tag must set a tag, not remove one"
    return True, None


def novelty_binding(author, base_doc, new_doc):
    """Does new_doc differ from base_doc by exactly a literature match recorded?

    The isomorphism index (research/provenance/) decides that an entry is a
    published code, or that its parameter set is published, by mapping row
    spaces under a recovered qubit permutation. Recording that result is not
    a claim about the code; it withdraws one. `novelty: known_parameters` is
    the schema's own word for "the [[n,k,d]] parameter set exists in the
    literature even if this entry improves weight, layout, or construction
    details", and the reference goes where references already live,
    `provenance.references` (issue #1204).

    The narrowest form: novelty may move to `known_parameters` and
    `provenance.references` may grow, and nothing else may change. Not the
    name, not notes, not the other provenance fields, and never the other
    direction: a `new_parameters` claim is the submitter's to make.
    """
    keys = set(base_doc) | set(new_doc)
    for key in keys - {"provenance"}:
        if base_doc.get(key) != new_doc.get(key):
            return False, (
                f"field '{key}' changed (a literature match may set novelty and add references, nothing else)"
            )
    bp, np_ = base_doc.get("provenance") or {}, new_doc.get("provenance") or {}
    for key in (set(bp) | set(np_)) - {"novelty", "references"}:
        if bp.get(key) != np_.get(key):
            return False, f"provenance.{key} changed (a literature match may not touch it)"
    old_refs, new_refs = list(bp.get("references") or []), list(np_.get("references") or [])
    if new_refs[: len(old_refs)] != old_refs:
        return False, "provenance.references may only be appended to"
    old_nov, new_nov = bp.get("novelty"), np_.get("novelty")
    if new_nov not in (old_nov, "known_parameters"):
        return False, (
            "a literature match may set novelty to known_parameters "
            "only; any other novelty value is the submitter's claim"
        )
    if new_nov == old_nov and new_refs == old_refs:
        return False, "nothing changed"
    if new_nov == "known_parameters" and not new_refs:
        return False, "known_parameters needs a reference in provenance.references"
    return True, None


CODE_JSON_PATH = re.compile(r"^codes/([^/]+)\.json$")


def renamed_entries(base, root, changes):
    """Return {old slug: new slug} for the entries this PR moves with their code unchanged.

    An entry is renamed when its path is deleted and exactly one added path
    holds the same n, k, code_type and checks. Reading the documents rather
    than git's similarity score is the point: a deletion next to some other
    new code is not a rename, however alike the two files look.
    """

    def code_of(doc):
        if not isinstance(doc, dict) or not doc.get("checks"):
            return None
        return [doc.get(key) for key in ("n", "k", "code_type", "checks")]

    gone, added = {}, {}
    for path, status in changes.items():
        m = CODE_JSON_PATH.match(path)
        if m and status == "D":
            gone[m.group(1)] = code_of(load_base_doc(base, path, root))
        elif m and status == "A":
            try:
                with open(os.path.join(root, path), encoding="utf-8") as f:
                    added[m.group(1)] = code_of(json.load(f))
            except (OSError, ValueError):
                continue
    out = {}
    for old, code in gone.items():
        matches = [new for new, new_code in added.items() if code is not None and new_code == code]
        if len(matches) == 1:
            out[old] = matches[0]
    return out


def relabel_parent_binding(author, base_doc, new_doc, renames=None):
    """Decide whether new_doc differs from base_doc by exactly a repointed Clifford parent.

    `provenance.clifford_relabel_of` may move from a slug this PR renames to
    the slug it renames it to (`renames`, from `renamed_entries`), and nothing
    else may change: not the name, not notes, not the other provenance
    fields. It is no claim by whoever makes it. The parent is the code the
    child's author declared, under the name the board now gives it, so the
    binding carries no credit and none is asked for. Adding the field,
    dropping it, or naming any other entry stays with the listed authors.
    """
    for key in (set(base_doc) | set(new_doc)) - {"provenance"}:
        if base_doc.get(key) != new_doc.get(key):
            return False, (
                f"field '{key}' changed (following a renamed parent may change provenance.clifford_relabel_of "
                "and nothing else)"
            )
    bp, np_ = base_doc.get("provenance") or {}, new_doc.get("provenance") or {}
    for key in (set(bp) | set(np_)) - {"clifford_relabel_of"}:
        if bp.get(key) != np_.get(key):
            return False, (
                f"provenance.{key} changed (following a renamed parent may change provenance.clifford_relabel_of "
                "and nothing else)"
            )
    old, new = bp.get("clifford_relabel_of"), np_.get("clifford_relabel_of")
    if old == new:
        return False, "provenance.clifford_relabel_of is unchanged"
    if not isinstance(old, str) or not isinstance(new, str):
        return False, "provenance.clifford_relabel_of may be repointed, not added or removed"
    if (renames or {}).get(old) != new:
        return False, (
            f"provenance.clifford_relabel_of moved from {old} to {new}, but this PR does not rename "
            f"codes/{old}.json to codes/{new}.json with its checks unchanged"
        )
    return True, ""


def _rate_points(claim):
    """A basis's measured-rate claim as a list of points: the pre-0.5 single
    object is one point, a 0.5 list is itself, anything else is None.
    """
    if isinstance(claim, dict):
        return [claim]
    if isinstance(claim, list):
        return claim
    return None


def rate_binding(author, base_doc, new_doc):
    """Does new_doc differ from base_doc by exactly the addition of measured-
    rate points to an existing circuit.ler? Returns (ok, reason-if-not).

    Allowed: points appended to circuit.ler.<basis> (and the pre-0.5 single
    object rewritten as a list that still contains it byte-identical), plus
    a `schema_version` change. Everything else, including every other field
    of the circuit block, the distance, provenance, and the existing points
    themselves, must be byte-identical; no basis may be dropped. A point is a
    measurement of the committed circuit at one physical rate, re-measured by
    ler_verify at PR time where the budget allows and weekly after merge, so
    the binding adds claims the board checks and can take nothing away.
    """
    keys = set(base_doc) | set(new_doc)
    for key in keys - {"circuit", "schema_version"}:
        if base_doc.get(key) != new_doc.get(key):
            return False, (f"field '{key}' changed (adding rate points may change circuit.ler and nothing else)")
    bc, nc = base_doc.get("circuit"), new_doc.get("circuit")
    if not isinstance(bc, dict) or not isinstance(nc, dict):
        return False, "the entry has no circuit tier to carry a measured rate"
    for key in (set(bc) | set(nc)) - {"ler"}:
        if bc.get(key) != nc.get(key):
            return False, (f"circuit.{key} changed (adding rate points may change circuit.ler and nothing else)")
    bl, nl = bc.get("ler") or {}, nc.get("ler") or {}
    if not isinstance(bl, dict) or not isinstance(nl, dict) or not nl:
        return False, "circuit.ler is missing or not an object"
    if set(bl) - set(nl):
        return False, "a basis was removed from circuit.ler"
    added = 0
    for side, claim in nl.items():
        new_pts = _rate_points(claim)
        old_pts = _rate_points(bl.get(side)) or []
        if new_pts is None:
            return False, f"circuit.ler.{side} is neither a point nor a list"
        for q in old_pts:
            if q not in new_pts:
                return False, (
                    f"circuit.ler.{side}: an existing point "
                    f"(p={q.get('p')}) was changed or removed; "
                    "that stays with the listed authors"
                )
        added += len(new_pts) - len(old_pts)
    if added <= 0:
        return False, "no measured-rate point was added"
    return True, ""


BINDINGS = (
    ("refutation", refutation_binding, "witness_provenance credit, refuting"),
    ("layout", layout_binding, "adding a first locality block to"),
    ("circuit", circuit_binding, "adding a first circuit block to"),
    ("gate_claims", gate_claims_binding, "adding verified gate claims credited in provenance.notes to"),
    ("benchmark", benchmark_binding, "adding a first benchmark block to"),
    ("architecture", architecture_binding, "adding a first architecture block to"),
    (
        "circuit_improvement",
        circuit_improvement_binding,
        "replacing the circuit tier (a higher d_circ, or the same from a shallower schedule) of",
    ),
    ("circuit_refutation", circuit_refutation_binding, "refuting the circuit fault distance of"),
    ("family", family_binding, "correcting the family tag of"),
    ("novelty", novelty_binding, "recording a literature match on"),
    ("rate", rate_binding, "adding measured-rate points to"),
    ("relabel_parent", relabel_parent_binding, "following the renamed Clifford parent of"),
)


# The bindings that describe a change to the committed circuits themselves. Any
# other one is a change to the JSON, and a circuits/ diff beside it is a
# replacement riding along.
CIRCUIT_BINDINGS = {"circuit", "circuit_improvement"}


def evident_binding(base_doc, new_doc):
    """Which binding a rejected change was evidently aiming for, so the report
    leads with one relevant rejection instead of three.
    """
    if "circuit" in new_doc and "circuit" not in base_doc:
        return "circuit"
    if ("transversal_gates" in base_doc or "transversal_gates" in new_doc) and base_doc.get(
        "transversal_gates"
    ) != new_doc.get("transversal_gates"):
        return "gate_claims"
    if isinstance(base_doc.get("circuit"), dict) and isinstance(new_doc.get("circuit"), dict):
        bc, nc = base_doc["circuit"], new_doc["circuit"]
        if (bc.get("gates") != nc.get("gates") or bc.get("logicals") != nc.get("logicals")) and all(
            bc.get(k) == nc.get(k) for k in (set(bc) | set(nc)) - {"gates", "logicals"}
        ):
            return "gate_claims"
    if (
        isinstance(base_doc.get("circuit"), dict)
        and isinstance(new_doc.get("circuit"), dict)
        and base_doc["circuit"].get("d_circ") != new_doc["circuit"].get("d_circ")
        and base_doc.get("distance") == new_doc.get("distance")
    ):
        bd = base_doc["circuit"].get("d_circ") or {}
        nd = new_doc["circuit"].get("d_circ") or {}
        if any(
            isinstance((nd.get(s) or {}).get("value"), int)
            and isinstance((bd.get(s) or {}).get("value"), int)
            and nd[s]["value"] < bd[s]["value"]
            for s in bd
        ):
            return "circuit_refutation"
        return "circuit_improvement"
    if (
        isinstance(base_doc.get("circuit"), dict)
        and isinstance(new_doc.get("circuit"), dict)
        and base_doc["circuit"] != new_doc["circuit"]
        and base_doc["circuit"].get("ler") == new_doc["circuit"].get("ler")
        and base_doc.get("distance") == new_doc.get("distance")
    ):
        # the same d_circ from other circuits: a schedule replacement
        return "circuit_improvement"
    if (
        isinstance(base_doc.get("circuit"), dict)
        and isinstance(new_doc.get("circuit"), dict)
        and base_doc["circuit"].get("ler") != new_doc["circuit"].get("ler")
        and base_doc.get("distance") == new_doc.get("distance")
    ):
        return "rate"
    if "locality" in new_doc and "locality" not in base_doc:
        return "layout"
    if "benchmark" in new_doc and "benchmark" not in base_doc:
        return "benchmark"
    if "architecture" in new_doc and "architecture" not in base_doc:
        return "architecture"
    if base_doc.get("family") != new_doc.get("family") and base_doc.get("distance") == new_doc.get("distance"):
        return "family"
    bp, np_ = base_doc.get("provenance") or {}, new_doc.get("provenance") or {}
    if base_doc.get("distance") == new_doc.get("distance") and bp.get("clifford_relabel_of") != np_.get(
        "clifford_relabel_of"
    ):
        return "relabel_parent"
    if base_doc.get("distance") == new_doc.get("distance") and (
        bp.get("novelty") != np_.get("novelty") or bp.get("references") != np_.get("references")
    ):
        return "novelty"
    return "refutation"


def attribution_violation(doc, base_doc=None):
    """Return an attribution metadata violation for a new/changed entry, or None.

    Only fields that the change adds or rewrites are checked, so a legacy
    entry's existing spelling does not block an unrelated author edit.  A new
    submission is checked in full (base_doc is None).
    """
    prov = (doc or {}).get("provenance") or {}
    base_prov = ((base_doc or {}).get("provenance") or {}) if isinstance(base_doc, dict) else {}
    model = prov.get("model")
    base_model = base_prov.get("model") if isinstance(base_prov, dict) else None
    if model and model != base_model:
        suggestion = attribution.model_suggestion(model)
        if suggestion is not None:
            return f"provenance.model {model!r} is not canonical; use {suggestion!r}"
        if not attribution.model_versioned(model):
            return (
                f"provenance.model {model!r} names no version; give the exact model+version "
                "(e.g. 'Claude Opus 4.8'), or 'human' only when a person produced the code"
            )
    old_authors = base_prov.get("authors") if isinstance(base_prov, dict) else []
    old_authors = set(old_authors) if isinstance(old_authors, list) else set()
    for author in prov.get("authors") or []:
        if author in old_authors:
            continue
        why = attribution.author_problem(author, model)
        if why:
            return f"provenance.authors: {why}"
    return None


def main(argv):
    author = None
    if "--author" in argv:
        i = argv.index("--author")
        author = argv[i + 1].lower().lstrip("@")
        argv = argv[:i] + argv[i + 2 :]
    base = "origin/main"
    root = ROOT
    if "--root" in argv:
        i = argv.index("--root")
        root = os.path.abspath(argv[i + 1])
        argv = argv[:i] + argv[i + 2 :]
    if "--base" in argv:
        i = argv.index("--base")
        base = argv[i + 1]
        argv = argv[:i] + argv[i + 2 :]
    if not author:
        print("no --author given; skipping authorship check")  # fail open
        return 0

    explicit = [a for a in argv if a.endswith(".json")]
    changes = changed_codes(base, root)
    if explicit:
        files = explicit
        changes = changes or {}
    else:
        if changes is None:
            # A git failure means the check did not run; exit nonzero so a
            # broken diff cannot silently pass authorship (mirrors
            # gate_changed.py).
            print("failing closed: authorship cannot be checked without the diff")
            return 1
        # Include deletions: removing only the JSON must not leave circuits
        # behind. changed_codes already maps circuit diffs with --no-renames.
        files = list(changes)
    if not files:
        print("no added/changed code submissions to check")
        return 0

    violations = []
    orphaned = False
    for f in files:
        p = f if os.path.isabs(f) else os.path.join(root, f)
        if not os.path.exists(p):
            slug = os.path.splitext(os.path.basename(f))[0]
            circuit_dir = os.path.join(root, "circuits", slug)
            # A complete removal (including a rename's old directory) leaves
            # no claim to check. Remaining files are still orphaned, even if
            # this PR deleted the JSON itself.
            if any(files for _, _, files in os.walk(circuit_dir)):
                print(f"FAIL  {f}: remaining circuits/ artifacts have no corresponding code entry")
                orphaned = True
            continue
        try:
            doc = json.load(open(p))
        except Exception as e:
            print(f"(could not parse {f}: {e}); skipping it")  # fail open
            continue
        base_path = base_counterpart(f, doc, changes)
        base_doc = load_base_doc(base, base_path, root) if base_path else None
        attr_problem = attribution_violation(doc, base_doc)
        if attr_problem:
            violations.append((f, handles(doc), attr_problem))
            continue
        hs = handles(doc)
        if not hs:
            # A new submission with no @handle binds to no account, so it
            # would be exempt from this check forever. Baselines keep the
            # exemption; edits to existing entries keep the binding paths
            # below.
            origin = (doc.get("provenance") or {}).get("origin", "submission")
            if base_counterpart(f, doc, changes) is None and origin != "baseline":
                violations.append(
                    (
                        f,
                        [],
                        "no @handle author (new submissions must bind to "
                        "a GitHub account; provenance.origin 'baseline' is for "
                        "literature codes)",
                    )
                )
                continue
            print(f"ok    {f}: no @handle authors (baseline), exempt")
            continue
        if author in hs:
            # Being listed binds -- but on a change to an existing code, the
            # author list itself may only be edited by an existing author.
            # Otherwise swapping (or first-claiming, on a no-handle baseline)
            # your own handle would grant edit rights (issue #611). A genuine
            # first @handle claim on a baseline needs a maintainer.
            base_hs = handles(base_doc) if base_doc is not None else None
            if base_hs is not None and hs != base_hs and author not in base_hs:
                pass  # fall through to the refutation binding
            else:
                print(f"ok    {f}: PR author @{author} is listed")
                continue
        if base_doc is not None:
            slug, base_slug = (os.path.splitext(os.path.basename(p_))[0] for p_ in (f, base_path))
            swapped = circuits_replaced(base, root, base_slug, slug)
            if doc == base_doc:
                if is_slug_correction(f, base_path, doc) and not swapped:
                    print(f"ok    {f}: renamed from {base_path} onto its own [[n,k,d]] slug, content unchanged")
                    continue
                if base_path != f and not swapped:
                    # A rename to anything else does change the board's
                    # canonical slug for this entry.
                    violations.append(
                        (
                            f,
                            hs,
                            f"renamed from {base_path} without changing "
                            "the JSON, and the new name is not this entry's "
                            f"[[{doc.get('n')},{doc.get('k')},"
                            f"{doc.get('distance', {}).get('d')}]] slug; "
                            "renaming an entry is reserved to its listed "
                            "authors",
                        )
                    )
                    continue
                # Nothing in the JSON moved and the path is the same, so the
                # diff that brought this entry here is in its other committed
                # artifacts (its circuits/<slug>/ files). No binding describes
                # that: every one of them is a change TO the JSON.
                violations.append(
                    (
                        f,
                        hs,
                        "the JSON is unchanged, so the diff is in this "
                        "entry's committed circuits/ artifacts; replacing those "
                        "is reserved to its listed authors",
                    )
                )
                continue
            if is_name_correction(base_doc, doc) and not swapped:
                print(
                    f"ok    {f}: name corrected to this entry's own "
                    f"[[{doc['n']},{doc['k']},"
                    f"{doc['distance']['d']}]], nothing else changed"
                )
                continue
            attempts = []
            for label, bind, phrase in BINDINGS:
                # Renaming an entry is reserved to its listed authors, and the
                # other three bindings enforce that only as a side effect of
                # refusing the claim changes a rename usually comes with. A
                # family-only diff has no claim change to refuse, so without
                # this a non-author could move an entry to an unrelated slug
                # by re-tagging it in the same commit.
                if label == "family" and base_path != f:
                    attempts.append(
                        (
                            f"{label} binding failed: the file was "
                            f"renamed from {base_path}; a family "
                            "re-tag may not move an entry",
                            True,
                        )
                    )
                    continue
                # A circuit refutation indexes the committed .dem, so the
                # artifacts it refutes must be the ones on base; a diff under
                # circuits/<slug>/ in the same change is a replacement,
                # reserved to the listed authors.
                if label == "circuit_refutation" and (base_path != f or circuits_changed(base, root, slug)):
                    attempts.append(
                        (
                            f"{label} binding failed: the entry was "
                            "renamed or its circuits/ artifacts "
                            "changed in the same diff; a circuit "
                            "refutation reads the committed "
                            "artifacts as they are",
                            True,
                        )
                    )
                    continue
                # Gate claims are properties of the committed code, not the
                # schedule: a diff that also moves circuits/<slug>/ is a
                # circuit replacement, reserved to the listed authors.
                if label == "gate_claims" and (base_path != f or circuits_changed(base, root, slug)):
                    attempts.append(
                        (
                            f"{label} binding failed: the entry was "
                            "renamed or its circuits/ artifacts "
                            "changed in the same diff; gate claims "
                            "do not replace the committed memory circuits",
                            True,
                        )
                    )
                    continue
                # Following a renamed parent touches one JSON field of the
                # child, so a move of the child itself or a diff under its
                # circuits/ is some other change riding along.
                if label == "relabel_parent" and (base_path != f or circuits_changed(base, root, slug)):
                    attempts.append(
                        (
                            f"{label} binding failed: the entry was "
                            "renamed or its circuits/ artifacts "
                            "changed in the same diff; following a "
                            "renamed parent changes one field and "
                            "nothing else",
                            label != evident_binding(base_doc, doc),
                        )
                    )
                    continue
                if swapped and label not in CIRCUIT_BINDINGS:
                    attempts.append(
                        (
                            f"{label} binding failed: the entry's committed "
                            "circuits/ artifacts changed in the same diff; "
                            "replacing those is reserved to its listed authors",
                            label != evident_binding(base_doc, doc),
                        )
                    )
                    continue
                extra = {}
                if label == "relabel_parent":
                    extra["renames"] = renamed_entries(base, root, changes)
                if label == "circuit_improvement":
                    # the shallower-schedule route reads the committed
                    # circuits on base and in the tree (issue #6834)
                    extra["schedules"] = circuit_schedules(base, root, slug)
                ok, why = bind(author, base_doc, doc, **extra)
                if ok:
                    print(f"ok    {f}: @{author} binds by {phrase} {base_path}")
                    break
                attempts.append((f"{label} binding failed: {why}", label != evident_binding(base_doc, doc)))
            else:
                attempts.sort(key=lambda a: a[1])  # stable: evident one first
                first, *rest = [why for why, _ in attempts]
                violations.append((f, hs, f"{first} ({'; '.join(rest)})"))
        else:
            violations.append((f, hs, None))

    if violations:
        print(
            "\nAuthorship mismatch: the PR author must be one of a code's "
            "@handle authors, or the change must be exactly a refutation "
            "credited to them in witness_provenance.found_by (issue #611), "
            "or exactly a first-layout addition credited to them in "
            "locality.contributed_by.by, or exactly a first-circuit-tier "
            "addition or a circuit-tier replacement that raises d_circ or "
            "reads the same d_circ from a strictly shallower schedule, "
            "credited to them in circuit.contributed_by.by, or exactly "
            "gate-claim additions to an existing circuit block credited in "
            "appended provenance.notes, or exactly a d_circ refutation "
            "(values down with witnesses of the new weights, credited in "
            "appended provenance.notes), or exactly "
            "provenance.clifford_relabel_of moved from a slug this PR "
            "renames to its new slug."
        )
        for f, hs, extra in violations:
            if isinstance(extra, str) and extra.startswith("provenance."):
                print(f"  {f}: {extra}")
            else:
                print(
                    f"  {f}: authors {['@' + h for h in hs]} do not include @{author}"
                    + (f"; {extra}" if extra else "")
                )
        print("If you are submitting on someone's behalf, add yourself as a co-author, or have them open the PR.")
        return 1
    return 1 if orphaned else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
