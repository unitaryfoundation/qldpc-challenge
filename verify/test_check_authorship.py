"""Tests for check_authorship.py and its bindings (#611).

Builds a throwaway git repo, commits a code owned by @alice, then checks which
edits @bob can and cannot land: a clean refutation (rename + strictly lighter
witness credited to him in witness_provenance) binds, as does a first layout
or a first circuit tier credited to him in contributed_by; anything that also
touches the construction, authorship, or credit does not. The gate does no
code or circuit math, so the fixtures are synthetic.
"""

import copy
import json
import os
import subprocess
import sys
import tempfile

import check_authorship
import pytest

BASE_DOC = {
    "schema_version": "0.1",
    "name": "[[60,8,6]] synthetic test code",
    "code_type": "CSS",
    "n": 60,
    "k": 8,
    "checks": {"X": [[0, 1, 2]], "Z": [[3, 4, 5]]},
    "distance": {
        "d": 6,
        "X": {"value": 6, "confidence": "upper_bound", "witness": [0, 1, 2, 3, 4, 5]},
        "Z": {"value": 7, "confidence": "upper_bound", "witness": [0, 1, 2, 3, 4, 5, 6]},
    },
    "provenance": {"authors": ["@alice"], "construction": "synthetic", "notes": "original."},
}

_fail = []


def check(name, cond):
    print(f"  {'ok  ' if cond else 'FAIL'}  {name}")
    if not cond:
        _fail.append(name)


def git(td, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=td, check=True, capture_output=True)


def write_file(td, rel, content):
    path = os.path.join(td, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(content)


def write_code(td, fname, doc):
    os.makedirs(os.path.join(td, "codes"), exist_ok=True)
    with open(os.path.join(td, "codes", fname), "w") as f:
        json.dump(doc, f, indent=1)  # multi-line, like real board files


def make_repo(td, base_doc=None, extra=()):
    git(td, "init", "-q", "-b", "main")
    write_code(td, "60-8-6.json", base_doc or BASE_DOC)
    for rel, content in extra:
        write_file(td, rel, content)
    git(td, "add", "-A")
    git(td, "commit", "-q", "-m", "base")
    git(td, "checkout", "-q", "-b", "change")


def refuted(with_wp=True, found_by="@bob"):
    doc = copy.deepcopy(BASE_DOC)
    doc["name"] = "[[60,8,5]] synthetic test code"
    doc["schema_version"] = "0.2"
    doc["distance"]["X"] = {"value": 5, "confidence": "upper_bound", "witness": [0, 1, 2, 3, 4]}
    if with_wp:
        doc["distance"]["X"]["witness_provenance"] = {
            "found_by": [found_by],
            "date": "2026-08-19",
            "found_at_samples": 10**9,
        }
    doc["distance"]["d"] = 5
    doc["provenance"]["notes"] += " Refuted."
    return doc


def run_rename(name, base_fname, new_fname, expect_ok, author="bob"):
    """Move codes/<base_fname> to <new_fname>, content byte-identical."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        git(td, "init", "-q", "-b", "main")
        write_code(td, base_fname, BASE_DOC)
        git(td, "add", "-A")
        git(td, "commit", "-q", "-m", "base")
        git(td, "checkout", "-q", "-b", "change")
        git(td, "mv", f"codes/{base_fname}", f"codes/{new_fname}")
        git(td, "add", "-A")
        git(td, "commit", "-q", "-m", "rename")
        rc = check_authorship.main(["--author", author, "--root", td, "--base", "main"])
        check(name, (rc == 0) == expect_ok)


def run_case(name, edit, expect_ok, author="bob", rename=True, base_doc=None, base_files=(), files=()):
    """edit() returns the new doc, or None to leave codes/ untouched -- which
    is the interesting shape for circuits/, where the claim surface moves
    outside the JSON. base_files/files are (relpath, content) written on the
    base commit and on the change.
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        make_repo(td, base_doc=base_doc, extra=base_files)
        doc = edit() if edit is not None else None
        if doc is None:
            pass
        elif rename:
            git(td, "rm", "-q", "codes/60-8-6.json")
            write_code(td, "60-8-5.json", doc)
        else:
            write_code(td, "60-8-6.json", doc)
        for rel, content in files:
            write_file(td, rel, content)
        git(td, "add", "-A")
        git(td, "commit", "-q", "-m", "change")
        rc = check_authorship.main(["--author", author, "--root", td, "--base", "main"])
        check(name, (rc == 0) == expect_ok)


def main():
    print("refutation binding (issue #611):")
    run_case("clean refutation by @bob binds", refuted, True)
    run_case("in-place (no rename) refutation binds", refuted, True, rename=False)
    run_case("owner @alice still binds via authors", refuted, True, author="alice")

    def no_wp():
        return refuted(with_wp=False)

    run_case("lighter witness without witness_provenance rejected", no_wp, False)

    def wrong_credit():
        return refuted(found_by="@carol")

    run_case("witness_provenance crediting someone else rejected", wrong_credit, False)

    def touches_checks():
        doc = refuted()
        doc["checks"]["X"] = [[0, 1, 3]]
        return doc

    run_case("refutation that also edits checks rejected", touches_checks, False)

    def appends_author():
        doc = refuted()
        doc["provenance"]["authors"].append("@bob")
        return doc

    run_case("refutation that also appends to authors rejected", appends_author, False)

    def swaps_author():
        doc = copy.deepcopy(BASE_DOC)
        doc["provenance"]["authors"] = ["@bob"]
        return doc

    run_case("author swap on someone else's code rejected", swaps_author, False, rename=False)

    def owner_adds_coauthor():
        doc = copy.deepcopy(BASE_DOC)
        doc["provenance"]["authors"] = ["@alice", "@carol"]
        return doc

    run_case("existing author may edit the author list", owner_adds_coauthor, True, author="alice", rename=False)

    def rewrites_notes():
        doc = refuted()
        doc["provenance"]["notes"] = "Mine now."
        return doc

    run_case("refutation that rewrites notes rejected", rewrites_notes, False)

    def loosens():
        doc = refuted()
        doc["distance"]["X"]["value"] = 8
        doc["distance"]["X"]["witness"] = list(range(8))
        doc["distance"]["d"] = 7
        doc["name"] = BASE_DOC["name"]
        return doc

    run_case("loosened bound rejected (no strict decrease)", loosens, False)

    def stamp_only():
        doc = copy.deepcopy(BASE_DOC)
        doc["schema_version"] = "0.2"
        doc["distance"]["X"]["witness_provenance"] = {
            "found_by": ["@bob"],
            "date": "2026-08-19",
            "found_at_samples": 10**9,
        }
        return doc

    run_case("survival stamp alone does not grant edit rights", stamp_only, False, rename=False)

    def stamp_riding_along():
        doc = refuted()
        doc["distance"]["Z"]["witness_provenance"] = {
            "found_by": ["@bob"],
            "date": "2026-08-19",
            "found_at_samples": 10**9,
        }
        return doc

    run_case("survival stamp riding on a real refutation binds", stamp_riding_along, True)

    print("\nexact-claim corrections (PR review round 2):")
    EXACT_BASE = copy.deepcopy(BASE_DOC)
    EXACT_BASE["distance"]["X"]["confidence"] = "exact"

    def demotes_exact():
        doc = refuted()
        doc["distance"]["X"]["confidence"] = "upper_bound"
        return doc

    run_case("refuted exact claim demoting to upper_bound binds", demotes_exact, True, base_doc=EXACT_BASE)

    def keeps_exact():
        doc = refuted()
        doc["distance"]["X"]["confidence"] = "exact"
        return doc

    run_case("refuted exact claim keeping 'exact' rejected", keeps_exact, False, base_doc=EXACT_BASE)

    def upgrades_to_exact():
        doc = refuted()
        doc["distance"]["X"]["confidence"] = "exact"
        return doc

    run_case("correction claiming 'exact' at the new value rejected", upgrades_to_exact, False)

    def stamp_upgrades_conf():
        doc = refuted()
        doc["distance"]["Z"]["confidence"] = "exact"
        doc["distance"]["Z"]["witness_provenance"] = {
            "found_by": ["@bob"],
            "date": "2026-08-19",
            "found_at_samples": 10**9,
        }
        return doc

    run_case("survival stamp that upgrades confidence rejected", stamp_upgrades_conf, False)

    print("\nbaselines (no @handle authors):")
    BASELINE = copy.deepcopy(BASE_DOC)
    BASELINE["provenance"]["authors"] = ["Kitaev"]

    def claims_baseline():
        doc = copy.deepcopy(BASELINE)
        doc["provenance"]["authors"] = ["Kitaev", "@bob"]
        doc["n"] = 61
        return doc

    run_case("first @handle claim on a baseline rejected", claims_baseline, False, rename=False, base_doc=BASELINE)

    def refutes_baseline():
        doc = refuted()
        doc["provenance"]["authors"] = ["Kitaev"]
        return doc

    run_case("pure refutation of a baseline still accepted (exempt)", refutes_baseline, True, base_doc=BASELINE)

    print(
        "\nrename detection (a real refutation is ~98% similar, which git "
        "folds\ninto an R line unless the gate splits renames):"
    )
    BIG = copy.deepcopy(BASE_DOC)
    BIG["checks"]["X"] = [[i, i + 1, i + 2] for i in range(500)]

    def refuted_big():
        doc = copy.deepcopy(BIG)
        doc["name"] = "[[60,8,5]] synthetic test code"
        doc["schema_version"] = "0.2"
        doc["distance"]["X"] = {
            "value": 5,
            "confidence": "upper_bound",
            "witness": [0, 1, 2, 3, 4],
            "witness_provenance": {"found_by": ["@bob"], "date": "2026-08-19", "found_at_samples": 10**9},
        }
        doc["distance"]["d"] = 5
        doc["provenance"]["notes"] += " Refuted."
        return doc

    run_case("high-similarity rename: clean refutation still binds", refuted_big, True, base_doc=BIG)

    def refuted_big_tampered():
        doc = refuted_big()
        doc["provenance"]["authors"] = ["@bob"]
        return doc

    run_case("high-similarity rename: tampered refutation still caught", refuted_big_tampered, False, base_doc=BIG)

    print("\nlayout binding (first locality block):")
    LAYOUT = {
        "coordinates": [[float(i), 0.0] for i in range(60)],
        "layers": 2,
        "contributed_by": {"by": ["@bob"], "date": "2026-08-20"},
    }

    def adds_layout(base=BASE_DOC, credit=True):
        doc = copy.deepcopy(base)
        doc["locality"] = copy.deepcopy(LAYOUT)
        if not credit:
            del doc["locality"]["contributed_by"]
        doc["schema_version"] = "0.2"
        doc["name"] += ", two-layer layout"
        doc["provenance"]["notes"] += " Layout added."
        return doc

    run_case("layout addition credited in contributed_by binds", adds_layout, True, rename=False)
    run_case(
        "layout addition on a no-handle baseline binds",
        lambda: adds_layout(base=BASELINE),
        True,
        rename=False,
        base_doc=BASELINE,
    )

    def layout_no_credit():
        return adds_layout(credit=False)

    run_case("layout addition without contributed_by credit rejected", layout_no_credit, False, rename=False)

    def layout_wrong_credit():
        doc = adds_layout()
        doc["locality"]["contributed_by"]["by"] = ["@carol"]
        return doc

    run_case("layout addition crediting someone else rejected", layout_wrong_credit, False, rename=False)

    def layout_appends_author():
        doc = adds_layout()
        doc["provenance"]["authors"] = list(doc["provenance"]["authors"]) + ["@bob"]
        return doc

    run_case("layout addition that also appends to authors rejected", layout_appends_author, False, rename=False)

    def layout_sets_model():
        doc = adds_layout()
        doc["provenance"]["model"] = "TestModel 1.0"
        return doc

    run_case("layout addition that also sets model rejected", layout_sets_model, False, rename=False)

    def layout_touches_checks():
        doc = adds_layout()
        doc["checks"]["X"] = [[0, 1, 3]]
        return doc

    run_case("layout addition that also edits checks rejected", layout_touches_checks, False, rename=False)

    def layout_touches_distance():
        doc = adds_layout()
        doc["distance"]["X"]["value"] = 5
        doc["distance"]["X"]["witness"] = [0, 1, 2, 3, 4]
        doc["distance"]["d"] = 5
        return doc

    run_case("layout addition that also edits distance rejected", layout_touches_distance, False, rename=False)

    def layout_rewrites_notes():
        doc = adds_layout()
        doc["provenance"]["notes"] = "Mine now."
        return doc

    run_case("layout addition that rewrites notes rejected", layout_rewrites_notes, False, rename=False)

    HAS_LAYOUT = copy.deepcopy(BASE_DOC)
    HAS_LAYOUT["locality"] = {"coordinates": LAYOUT["coordinates"], "layers": 2}

    def layout_replaces():
        doc = copy.deepcopy(HAS_LAYOUT)
        doc["schema_version"] = "0.2"
        doc["locality"] = copy.deepcopy(LAYOUT)
        doc["locality"]["layers"] = 1
        doc["provenance"]["notes"] += " Better layout."
        return doc

    run_case("replacing an existing layout rejected", layout_replaces, False, rename=False, base_doc=HAS_LAYOUT)

    print("\ncircuit binding (first circuit block):")
    CIRCUIT = {
        "d_circ": {
            "X": {"value": 6, "confidence": "upper_bound", "witness": [0, 1, 2, 3, 4, 5]},
            "Z": {"value": 6, "confidence": "upper_bound", "witness": [1, 2, 3, 4, 5, 6]},
        },
        "rounds": 6,
        "stim_version": "1.16.0",
        "contributed_by": {"by": ["@bob"], "date": "2026-09-11", "method": "hand-scheduled, depth 7"},
    }
    STIM = [("circuits/60-8-6/memory_x.stim", "# synthetic\n"), ("circuits/60-8-6/memory_z.stim", "# synthetic\n")]

    def adds_circuit(base=BASE_DOC, credit=True):
        doc = copy.deepcopy(base)
        doc["circuit"] = copy.deepcopy(CIRCUIT)
        if not credit:
            del doc["circuit"]["contributed_by"]
        doc["schema_version"] = "0.2"
        doc["name"] += ", d_circ = 6"
        doc["provenance"]["notes"] += " Circuit tier added."
        return doc

    run_case("circuit addition credited in contributed_by binds", adds_circuit, True, rename=False, files=STIM)
    run_case(
        "circuit addition on a no-handle baseline binds",
        lambda: adds_circuit(base=BASELINE),
        True,
        rename=False,
        base_doc=BASELINE,
        files=STIM,
    )

    def circuit_no_credit():
        return adds_circuit(credit=False)

    run_case(
        "circuit addition without contributed_by credit rejected", circuit_no_credit, False, rename=False, files=STIM
    )

    def circuit_wrong_credit():
        doc = adds_circuit()
        doc["circuit"]["contributed_by"]["by"] = ["@carol"]
        return doc

    run_case("circuit addition crediting someone else rejected", circuit_wrong_credit, False, rename=False, files=STIM)

    def circuit_appends_author():
        doc = adds_circuit()
        doc["provenance"]["authors"] = list(doc["provenance"]["authors"]) + ["@bob"]
        return doc

    run_case(
        "circuit addition that also appends to authors rejected",
        circuit_appends_author,
        False,
        rename=False,
        files=STIM,
    )

    def circuit_sets_model():
        doc = adds_circuit()
        doc["provenance"]["model"] = "TestModel 1.0"
        return doc

    run_case("circuit addition that also sets model rejected", circuit_sets_model, False, rename=False, files=STIM)

    def circuit_touches_checks():
        doc = adds_circuit()
        doc["checks"]["X"] = [[0, 1, 3]]
        return doc

    run_case(
        "circuit addition that also edits checks rejected", circuit_touches_checks, False, rename=False, files=STIM
    )

    def circuit_touches_distance():
        doc = adds_circuit()
        doc["distance"]["X"]["value"] = 5
        doc["distance"]["X"]["witness"] = [0, 1, 2, 3, 4]
        doc["distance"]["d"] = 5
        return doc

    run_case(
        "circuit addition that also edits distance rejected", circuit_touches_distance, False, rename=False, files=STIM
    )

    def circuit_rewrites_notes():
        doc = adds_circuit()
        doc["provenance"]["notes"] = "Mine now."
        return doc

    run_case("circuit addition that rewrites notes rejected", circuit_rewrites_notes, False, rename=False, files=STIM)

    def circuit_and_layout():
        doc = adds_circuit()
        doc["locality"] = copy.deepcopy(LAYOUT)
        return doc

    run_case(
        "circuit addition that also adds a layout rejected (one artifact per binding)",
        circuit_and_layout,
        False,
        rename=False,
        files=STIM,
    )

    HAS_CIRCUIT = copy.deepcopy(BASE_DOC)
    HAS_CIRCUIT["schema_version"] = "0.2"
    HAS_CIRCUIT["circuit"] = {k: v for k, v in CIRCUIT.items() if k != "contributed_by"}

    def circuit_replaces():
        doc = copy.deepcopy(HAS_CIRCUIT)
        doc["circuit"] = copy.deepcopy(CIRCUIT)
        doc["circuit"]["rounds"] = 8
        doc["provenance"]["notes"] += " Better schedule."
        return doc

    run_case(
        "replacing an existing circuit tier rejected",
        circuit_replaces,
        False,
        rename=False,
        base_doc=HAS_CIRCUIT,
        files=STIM,
    )
    run_case(
        "a listed author may replace the circuit tier",
        circuit_replaces,
        True,
        author="alice",
        rename=False,
        base_doc=HAS_CIRCUIT,
        files=STIM,
    )

    print("\ngate claims on an existing circuit tier (issue #11082):")
    GATE_LOGICALS = {"X": [[0, 1], [2, 3]], "Z": [[0, 1], [2, 3]]}
    GATE_H = {"gate": "H", "logical_action": {"X0": ["Z0"]}}
    GATE_S = {"gate": "S", "logical_action": {"X0": ["X0", "Z0"]}}
    GATE_CIRCUIT_BASE = copy.deepcopy(HAS_CIRCUIT)
    GATE_CIRCUIT_BASE["circuit"]["contributed_by"] = {"by": ["@dan"], "date": "2026-10-01"}

    def adds_gates(base=HAS_CIRCUIT, gates=None, logicals=GATE_LOGICALS, note=" Gates added by @bob.", edit=None):
        doc = copy.deepcopy(base)
        c = doc["circuit"]
        if logicals is not None:
            c["logicals"] = copy.deepcopy(logicals)
        c["gates"] = copy.deepcopy(gates) if gates is not None else [copy.deepcopy(GATE_H)]
        doc["provenance"]["notes"] += note
        if edit is not None:
            edit(doc)
        return doc

    run_case(
        "gate claims credited in appended provenance.notes bind",
        adds_gates,
        True,
        rename=False,
        base_doc=HAS_CIRCUIT,
    )
    run_case(
        "gate claims keep an existing circuit.contributed_by unchanged",
        lambda: adds_gates(base=GATE_CIRCUIT_BASE),
        True,
        rename=False,
        base_doc=GATE_CIRCUIT_BASE,
    )
    run_case(
        "gate claims with no author credit in provenance.notes rejected",
        lambda: adds_gates(note=" Gates added."),
        False,
        rename=False,
        base_doc=HAS_CIRCUIT,
    )
    run_case(
        "gate claims crediting someone else in provenance.notes rejected",
        lambda: adds_gates(note=" Gates added by @carol."),
        False,
        rename=False,
        base_doc=HAS_CIRCUIT,
    )
    run_case(
        "gate claims that also edit circuit.contributed_by rejected",
        lambda: adds_gates(
            base=GATE_CIRCUIT_BASE,
            edit=lambda d: d["circuit"]["contributed_by"]["by"].append("@bob"),
        ),
        False,
        rename=False,
        base_doc=GATE_CIRCUIT_BASE,
    )

    def gates_edit_rounds():
        return adds_gates(edit=lambda d: d["circuit"].__setitem__("rounds", 8))

    run_case(
        "gate claims that also edit circuit rounds rejected",
        gates_edit_rounds,
        False,
        rename=False,
        base_doc=HAS_CIRCUIT,
    )

    def gates_edit_distance():
        def edit(d):
            d["distance"]["X"]["value"] = 5
            d["distance"]["X"]["witness"] = [0, 1, 2, 3, 4]
            d["distance"]["d"] = 5

        return adds_gates(edit=edit)

    run_case(
        "gate claims that also edit distance rejected",
        gates_edit_distance,
        False,
        rename=False,
        base_doc=HAS_CIRCUIT,
    )

    def gates_append_provenance_author():
        return adds_gates(edit=lambda d: d["provenance"]["authors"].append("@bob"))

    run_case(
        "gate claims that also append to provenance authors rejected",
        gates_append_provenance_author,
        False,
        rename=False,
        base_doc=HAS_CIRCUIT,
    )

    def gates_rewrite_notes():
        return adds_gates(edit=lambda d: d["provenance"].__setitem__("notes", "Mine now, @bob."))

    run_case(
        "gate claims that rewrite provenance.notes rejected",
        gates_rewrite_notes,
        False,
        rename=False,
        base_doc=HAS_CIRCUIT,
    )

    GATE_H_BASE = adds_gates()
    run_case(
        "adding a second gate claim while preserving the first binds",
        lambda: adds_gates(base=GATE_H_BASE, gates=[GATE_H, GATE_S]),
        True,
        rename=False,
        base_doc=GATE_H_BASE,
    )
    run_case(
        "replacing an existing gate claim rejected",
        lambda: adds_gates(base=GATE_H_BASE, gates=[GATE_S]),
        False,
        rename=False,
        base_doc=GATE_H_BASE,
    )
    run_case(
        "adding the same new gate claim twice rejected",
        lambda: adds_gates(gates=[GATE_H, GATE_H]),
        False,
        rename=False,
        base_doc=HAS_CIRCUIT,
    )
    run_case(
        "adding a duplicate copy of an existing gate claim rejected",
        lambda: adds_gates(base=GATE_H_BASE, gates=[GATE_H, GATE_H]),
        False,
        rename=False,
        base_doc=GATE_H_BASE,
    )
    run_case(
        "changing the logical basis while adding gate claims rejected",
        lambda: adds_gates(
            base=GATE_H_BASE,
            gates=[GATE_H, GATE_S],
            logicals={"X": [[0, 2], [1, 3]], "Z": [[0, 2], [1, 3]]},
        ),
        False,
        rename=False,
        base_doc=GATE_H_BASE,
    )
    run_case(
        "gate claims that also move the committed circuits rejected",
        adds_gates,
        False,
        rename=False,
        base_doc=HAS_CIRCUIT,
        base_files=STIM,
        files=[("circuits/60-8-6/memory_x.stim", "# tampered\n")],
    )

    print("\nmigrating legacy in-circuit gate claims to transversal_gates (issue #11597):")
    GATE_MIG_BASE = adds_gates()  # legacy form: circuit.logicals + circuit.gates, credited to @bob

    def migrates(base=GATE_MIG_BASE, note="", edit=None):
        doc = copy.deepcopy(base)
        c = doc["circuit"]
        tg = {}
        if "logicals" in c:
            tg["logicals"] = c.pop("logicals")
        tg["gates"] = c.pop("gates")
        doc["transversal_gates"] = tg
        doc["schema_version"] = "0.8"
        doc["provenance"]["notes"] += note
        if edit is not None:
            edit(doc)
        return doc

    run_case(
        "a pure relocation of in-circuit claims to the top level binds",
        migrates,
        True,
        rename=False,
        base_doc=GATE_MIG_BASE,
    )
    run_case(
        "a relocation that appends provenance.notes is rejected",
        lambda: migrates(note=" Migrated by @bob."),
        False,
        rename=False,
        base_doc=GATE_MIG_BASE,
    )

    # a relocation that changes the basis or drops a claim is rejected directly
    # by _gate_claim_migration_ok
    run_case(
        "a relocation that changes the basis is rejected",
        lambda: migrates(edit=lambda d: d["transversal_gates"].__setitem__("logicals", {"X": [[0]], "Z": [[0]]})),
        False,
        rename=False,
        base_doc=GATE_MIG_BASE,
    )
    run_case(
        "a relocation that drops a claim is rejected",
        lambda: migrates(edit=lambda d: d["transversal_gates"].__setitem__("gates", [])),
        False,
        rename=False,
        base_doc=GATE_MIG_BASE,
    )
    run_case(
        "a relocation that also edits the circuit tier is rejected",
        lambda: migrates(edit=lambda d: d["circuit"].__setitem__("rounds", 99)),
        False,
        rename=False,
        base_doc=GATE_MIG_BASE,
    )
    run_case(
        "a relocation that leaves the legacy fields in place is rejected",
        lambda: migrates(edit=lambda d: d["circuit"].__setitem__("gates", [GATE_H])),
        False,
        rename=False,
        base_doc=GATE_MIG_BASE,
    )
    run_case(
        "a relocation that drops the schema bump is rejected",
        lambda: migrates(edit=lambda d: d.__setitem__("schema_version", "0.7")),
        False,
        rename=False,
        base_doc=GATE_MIG_BASE,
    )
    run_case(
        "a relocation that also edits distance is rejected",
        lambda: migrates(edit=lambda d: d["distance"].__setitem__("d", 5)),
        False,
        rename=False,
        base_doc=GATE_MIG_BASE,
    )

    print("\ngate claims in top-level transversal_gates (schema 0.8):")
    GATE_TOP_BASE = copy.deepcopy(BASE_DOC)
    GATE_TOP_BASE["schema_version"] = "0.7"

    def adds_top_gates(base=GATE_TOP_BASE, gates=None, logicals=GATE_LOGICALS, note=" Gates added by @bob.", edit=None):
        doc = copy.deepcopy(base)
        if "transversal_gates" not in doc:
            doc["transversal_gates"] = {"logicals": copy.deepcopy(logicals)}
        tg = doc["transversal_gates"]
        if logicals is not None:
            tg["logicals"] = copy.deepcopy(logicals)
        tg["gates"] = copy.deepcopy(gates) if gates is not None else [copy.deepcopy(GATE_H)]
        doc["schema_version"] = "0.8"
        doc["provenance"]["notes"] += note
        if edit is not None:
            edit(doc)
        return doc

    run_case(
        "top-level gate claims credited in appended provenance.notes bind",
        adds_top_gates,
        True,
        rename=False,
        base_doc=GATE_TOP_BASE,
    )
    run_case(
        "top-level gate claims with no author credit rejected",
        lambda: adds_top_gates(note=" Gates added."),
        False,
        rename=False,
        base_doc=GATE_TOP_BASE,
    )
    run_case(
        "top-level gate claims crediting someone else rejected",
        lambda: adds_top_gates(note=" Gates added by @carol."),
        False,
        rename=False,
        base_doc=GATE_TOP_BASE,
    )
    run_case(
        "top-level gate claims on an entry with a circuit schedule bind when circuit unchanged",
        lambda: adds_top_gates(base=HAS_CIRCUIT),
        True,
        rename=False,
        base_doc=HAS_CIRCUIT,
    )
    run_case(
        "top-level gate claims that also edit the circuit schedule rejected",
        lambda: adds_top_gates(base=HAS_CIRCUIT, edit=lambda d: d["circuit"].__setitem__("rounds", 8)),
        False,
        rename=False,
        base_doc=HAS_CIRCUIT,
    )
    run_case(
        "top-level gate claims that also edit checks rejected",
        lambda: adds_top_gates(edit=lambda d: d["checks"]["X"].__setitem__(0, [0, 1, 3])),
        False,
        rename=False,
        base_doc=GATE_TOP_BASE,
    )
    GATE_TOP_H_BASE = adds_top_gates()
    run_case(
        "adding a second top-level gate claim while preserving the first binds",
        lambda: adds_top_gates(base=GATE_TOP_H_BASE, gates=[GATE_H, GATE_S]),
        True,
        rename=False,
        base_doc=GATE_TOP_H_BASE,
    )
    run_case(
        "replacing an existing top-level gate claim rejected",
        lambda: adds_top_gates(base=GATE_TOP_H_BASE, gates=[GATE_S]),
        False,
        rename=False,
        base_doc=GATE_TOP_H_BASE,
    )
    run_case(
        "adding a duplicate top-level gate claim rejected",
        lambda: adds_top_gates(gates=[GATE_H, GATE_H]),
        False,
        rename=False,
        base_doc=GATE_TOP_BASE,
    )
    run_case(
        "changing the top-level logical basis while adding claims rejected",
        lambda: adds_top_gates(
            base=GATE_TOP_H_BASE,
            gates=[GATE_H, GATE_S],
            logicals={"X": [[0, 2], [1, 3]], "Z": [[0, 2], [1, 3]]},
        ),
        False,
        rename=False,
        base_doc=GATE_TOP_H_BASE,
    )

    def no_basis(d):
        d["transversal_gates"].pop("logicals", None)

    run_case(
        "basis-free top-level gate claims bind without a logical basis",
        lambda: adds_top_gates(gates=[{"gate": "H"}, {"gate": "CX"}], edit=no_basis),
        True,
        rename=False,
        base_doc=GATE_TOP_BASE,
    )
    run_case(
        "a top-level logical_action without a logical basis rejected",
        lambda: adds_top_gates(edit=no_basis),
        False,
        rename=False,
        base_doc=GATE_TOP_BASE,
    )
    run_case(
        "dropping the existing basis while adding a basis-free claim rejected",
        lambda: adds_top_gates(base=GATE_TOP_H_BASE, gates=[GATE_H, {"gate": "S"}], edit=no_basis),
        False,
        rename=False,
        base_doc=GATE_TOP_H_BASE,
    )

    print("\ncircuits/<slug>/ is part of the entry's claim surface:")
    run_case(
        "swapping committed circuits with the JSON untouched rejected",
        None,
        False,
        base_files=STIM,
        files=[("circuits/60-8-6/memory_x.stim", "# tampered\n")],
        base_doc=HAS_CIRCUIT,
    )
    run_case(
        "a listed author may swap the committed circuits",
        None,
        True,
        author="alice",
        base_files=STIM,
        files=[("circuits/60-8-6/memory_x.stim", "# rescheduled\n")],
        base_doc=HAS_CIRCUIT,
    )
    run_case(
        "orphaned circuits fail closed when no code entry exists",
        None,
        False,
        base_files=[("circuits/70-4-8/memory_x.stim", "# orphan\n")],
        files=[("circuits/70-4-8/memory_x.stim", "# changed\n")],
        base_doc=HAS_CIRCUIT,
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        make_repo(td, base_doc=HAS_CIRCUIT, extra=STIM)
        git(td, "rm", "-q", "codes/60-8-6.json", *[path for path, _ in STIM])
        git(td, "commit", "-q", "-m", "delete code and all circuits")
        rc = check_authorship.main(["--author", "bob", "--root", td, "--base", "main"])
        check("deleting a code and all its circuits together passes", rc == 0)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        dems = [("circuits/60-8-6/memory_x.dem", "# dem\n"), ("circuits/60-8-6/memory_z.dem", "# dem\n")]
        make_repo(td, base_doc=HAS_CIRCUIT, extra=STIM + dems)
        git(td, "rm", "-q", *[path for path, _ in dems])
        git(td, "commit", "-q", "-m", "drop legacy .dem files")
        rc = check_authorship.main(["--author", "bob", "--root", td, "--base", "main"])
        check(
            "deleting legacy .dem files by a non-author passes",
            rc == 0 and not check_authorship.circuits_changed("main", td, "60-8-6"),
        )

    OTHER = copy.deepcopy(BASE_DOC)
    OTHER["n"], OTHER["k"] = 70, 4
    OTHER["schema_version"] = "0.2"
    OTHER["provenance"] = {"authors": ["@carol"], "construction": "synthetic", "notes": "carol's."}
    OTHER["circuit"] = {k: v for k, v in CIRCUIT.items() if k != "contributed_by"}
    run_case(
        "a bound circuit addition may not also touch another entry's circuits",
        adds_circuit,
        False,
        rename=False,
        base_files=STIM + [("codes/70-4-8.json", json.dumps(OTHER)), ("circuits/70-4-8/memory_x.stim", "# c\n")],
        files=[("circuits/70-4-8/memory_x.stim", "# tampered\n")],
    )

    print(
        "\nmerged-state escalation (the author list is the privilege "
        "boundary;\na merged binding must not widen the contributor's "
        "rights on the next PR):"
    )

    def merged_state_case(name, followup_edit, expect_ok, merged_doc=None):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            make_repo(td)  # base on main, branch 'change'
            git(td, "checkout", "-q", "main")  # merge the binding into main
            write_code(td, "60-8-6.json", merged_doc or adds_layout())
            git(td, "add", "codes")
            git(td, "commit", "-q", "-m", "layout binding merged")
            git(td, "checkout", "-q", "-b", "followup")
            write_code(td, "60-8-6.json", followup_edit())
            git(td, "add", "codes")
            git(td, "commit", "-q", "-m", "followup")
            rc = check_authorship.main(["--author", "bob", "--root", td, "--base", "main"])
            check(name, (rc == 0) == expect_ok)

    def bob_rewrites_after_merge():
        doc = adds_layout()
        doc["checks"]["X"] = [[0, 1, 3]]
        doc["distance"]["X"]["value"] = 9
        doc["distance"]["d"] = 7
        doc["provenance"]["construction"] = "bob's construction"
        return doc

    merged_state_case("after a merged layout binding, @bob still cannot edit the code", bob_rewrites_after_merge, False)

    def bob_refutes_after_merge():
        doc = adds_layout()
        doc["name"] = "[[60,8,5]] synthetic test code, two-layer layout"
        doc["distance"]["X"] = {
            "value": 5,
            "confidence": "upper_bound",
            "witness": [0, 1, 2, 3, 4],
            "witness_provenance": {"found_by": ["@bob"], "date": "2026-08-20", "found_at_samples": 10**9},
        }
        doc["distance"]["d"] = 5
        doc["provenance"]["notes"] += " Refuted."
        return doc

    merged_state_case(
        "after a merged layout binding, a clean refutation by @bob still binds", bob_refutes_after_merge, True
    )

    def bob_rewrites_after_circuit_merge():
        doc = adds_circuit()
        doc["checks"]["Z"] = [[3, 4, 6]]
        doc["provenance"]["construction"] = "bob's construction"
        return doc

    merged_state_case(
        "after a merged circuit binding, @bob still cannot edit the code",
        bob_rewrites_after_circuit_merge,
        False,
        merged_doc=adds_circuit(),
    )

    print("\nmalformed input:")
    missing_side = copy.deepcopy(BASE_DOC)
    del missing_side["distance"]["Z"]
    ok, why = check_authorship.refutation_binding("bob", BASE_DOC, missing_side)
    check("missing side named in the rejection reason", not ok and "distance.Z is missing" in why)

    print("\nplain submissions (original binding):")

    def new_code():
        return copy.deepcopy(BASE_DOC)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        make_repo(td)
        write_code(td, "61-9-6.json", new_code())
        git(td, "add", "codes")
        git(td, "commit", "-q", "-m", "new")
        rc = check_authorship.main(["--author", "bob", "--root", td, "--base", "main"])
        check("new code by non-author still rejected", rc == 1)
        rc = check_authorship.main(["--author", "alice", "--root", td, "--base", "main"])
        check("new code by its author still accepted", rc == 0)

    print("fail closed on git failure:")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        make_repo(td)
        # a base ref that cannot resolve makes the diff fail; the check must
        # exit nonzero rather than silently passing
        rc = check_authorship.main(["--author", "alice", "--root", td, "--base", "no-such-ref"])
        check("unresolvable base ref exits nonzero", rc == 1)
    print("\nnew submissions must bind to a @handle:")

    # a genuinely new file (the base code stays, so nothing pairs it with a
    # base counterpart the way a rename would)
    def submit_new(td, authors, origin=None):
        doc = copy.deepcopy(BASE_DOC)
        doc["provenance"]["authors"] = authors
        if origin:
            doc["provenance"]["origin"] = origin
        write_code(td, "60-8-7.json", doc)
        git(td, "add", "codes")
        git(td, "commit", "-q", "-m", "new")
        return check_authorship.main(["--author", "bob", "--root", td, "--base", "main"])

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        make_repo(td)
        check("new submission with no @handle rejected", submit_new(td, ["Jane Roe"]) == 1)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        make_repo(td)
        check("new baseline submission with no @handle exempt", submit_new(td, ["Jane Roe"], origin="baseline") == 0)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        make_repo(td)
        check("new submission with only a malformed handle rejected", submit_new(td, ["@bad!handle"]) == 1)

    # A stale slug is a path that disagrees with the file it holds, and the
    # slug is derived from the JSON, so correcting it changes no claim and
    # needs no binding (#1657). Renaming to anything else does move the
    # board's canonical slug and stays the authors' to make.
    # Same argument for the name's leading [[n,k,d]]: derived data, so putting
    # it right binds nobody; writing anything else there is an edit.
    def renamed_title():
        doc = copy.deepcopy(BASE_DOC)
        doc["name"] = "[[60,8,6]] synthetic test code"
        return doc

    def retitled():
        doc = copy.deepcopy(BASE_DOC)
        doc["name"] = "[[60,8,4]] synthetic test code"
        return doc

    stale = copy.deepcopy(BASE_DOC)
    stale["name"] = "[[60,8,9]] synthetic test code"
    run_case(
        "non-author may correct a stale name to the entry's parameters",
        renamed_title,
        True,
        rename=False,
        base_doc=stale,
    )
    run_case("non-author may not write other parameters into the name", retitled, False, rename=False, base_doc=stale)

    run_rename("non-author may move an entry onto its own [[n,k,d]] slug", "60-8-9.json", "60-8-6.json", True)
    run_rename("non-author may not rename an entry to an unrelated slug", "60-8-6.json", "60-8-4.json", False)
    run_rename("author may rename an entry to an unrelated slug", "60-8-6.json", "60-8-4.json", True, author="alice")

    # The family tag carries no claim, and a mis-tag costs everyone who
    # searches by family while costing its author nothing, so correcting it
    # alone binds for anyone (#2633). Everything else about the entry still
    # does not.
    def retag(family="pair-partition-cpm", **also):
        def edit():
            d = copy.deepcopy(BASE_DOC)
            d["family"] = "other"
            d.update(also)
            return d

        base = copy.deepcopy(BASE_DOC)
        base["family"] = family
        return edit, base

    def tagged(base_family, new_family, **also):
        base = copy.deepcopy(BASE_DOC)
        if base_family is not None:
            base["family"] = base_family

        def edit():
            d = copy.deepcopy(base)
            if new_family is None:
                d.pop("family", None)
            else:
                d["family"] = new_family
            for k, v in also.items():
                d[k] = v
            return d

        return edit, base

    e, b = tagged("other", "pair-partition-cpm")
    run_case("non-author may correct a family tag", e, True, rename=False, base_doc=b)

    e, b = tagged(None, "pair-partition-cpm")
    run_case("non-author may add a missing family tag", e, True, rename=False, base_doc=b)

    e, b = tagged("other", None)
    run_case("non-author may not remove a family tag", e, False, rename=False, base_doc=b)

    e, b = tagged("other", "pair-partition-cpm", n=61)
    run_case("a family re-tag may not carry another field", e, False, rename=False, base_doc=b)

    def retag_plus_note():
        d = copy.deepcopy(BASE_DOC)
        d["family"] = "pair-partition-cpm"
        d["provenance"] = dict(d["provenance"], notes="original. and a word from me")
        return d

    base = copy.deepcopy(BASE_DOC)
    base["family"] = "other"
    run_case("a family re-tag may not append to provenance.notes", retag_plus_note, False, rename=False, base_doc=base)

    e, b = tagged("other", "pair-partition-cpm")
    run_case("a family re-tag plus a rename is not a family re-tag", e, False, rename=True, base_doc=b)

    # Not through run_case: an unchanged tag with nothing else changed is not
    # a diff, so there is no commit to make. Asserted against the binding.
    same = copy.deepcopy(BASE_DOC)
    same["family"] = "other"
    ok, why = check_authorship.family_binding("bob", same, copy.deepcopy(same))
    check("an unchanged family tag binds nothing", not ok and "unchanged" in why)

    e, b = tagged("other", "pair-partition-cpm")
    run_case("an author may re-tag their own entry", e, True, rename=False, base_doc=b, author="alice")

    # A literature match withdraws a novelty claim rather than making one, so
    # recording it binds for anyone (#1204): novelty to known_parameters, a
    # reference appended, nothing else.
    def matched(novelty="known_parameters", refs=("arXiv:2306.16400",), **also):
        def edit():
            d = copy.deepcopy(BASE_DOC)
            if novelty is not None:
                d["provenance"]["novelty"] = novelty
            d["provenance"]["references"] = list(BASE_DOC["provenance"].get("references") or []) + list(refs)
            for k, v in also.items():
                d[k] = v
            return d

        return edit

    run_case("non-author may record a literature match", matched(), True, rename=False)
    run_case("non-author may add a reference alone", matched(novelty=None), True, rename=False)
    claimed = copy.deepcopy(BASE_DOC)
    claimed["provenance"]["novelty"] = "new_parameters"
    run_case("a literature match may withdraw a new_parameters claim", matched(), True, rename=False, base_doc=claimed)
    run_case("non-author may not assert new_parameters", matched(novelty="new_parameters"), False, rename=False)
    run_case("known_parameters without a reference does not bind", matched(refs=()), False, rename=False)

    def dropped_ref():
        d = copy.deepcopy(BASE_DOC)
        d["provenance"]["novelty"] = "known_parameters"
        d["provenance"]["references"] = ["arXiv:2306.16400"]
        return d

    with_ref = copy.deepcopy(BASE_DOC)
    with_ref["provenance"]["references"] = ["arXiv:0000.00001"]
    run_case("a literature match may not remove a reference", dropped_ref, False, rename=False, base_doc=with_ref)
    run_case("a literature match may not carry another field", matched(family="other"), False, rename=False)
    same = copy.deepcopy(BASE_DOC)
    ok, why = check_authorship.novelty_binding("bob", same, copy.deepcopy(BASE_DOC))
    check("an unchanged novelty binds nothing", not ok and "nothing" in why)

    _rate_cases()
    _circuit_improvement_cases()
    _circuit_refutation_cases()

    print()
    if _fail:
        print(f"FAILED: {_fail}")
        return 1
    print("ok")
    return 0


def _rate_cases():
    """Measured-rate points (schema 0.5, #1278): adding points to an existing
    circuit.ler binds for anyone, since the gate re-measures them; changing
    or removing an existing point, or anything else, does not.
    """
    legacy = {
        "p": 0.001,
        "shots": 10000,
        "failures": 154,
        "seed": 7,
        "decoder": "bposd-cs-10",
        "ler_per_round": 0.0052,
        "ci95": [0.0044, 0.006],
    }
    higher = {
        "p": 0.005,
        "shots": 10000,
        "failures": 1250,
        "seed": 7,
        "decoder": "bposd-cs-10",
        "ler_per_round": 0.045,
        "ci95": [0.042, 0.048],
    }
    base = copy.deepcopy(BASE_DOC)
    base["circuit"] = {
        "rounds": 3,
        "stim_version": "1.16.0",
        "d_circ": {"X": {"value": 3, "witness": [0, 1, 2]}, "Z": {"value": 3, "witness": [3, 4, 5]}},
        "ler": {"X": dict(legacy), "Z": dict(legacy)},
    }

    def migrated(**also):
        def edit():
            d = copy.deepcopy(base)
            d["schema_version"] = "0.5"
            d["circuit"]["ler"] = {"X": [dict(higher), dict(legacy)], "Z": [dict(higher), dict(legacy)]}
            for k, v in also.items():
                d[k] = v
            return d

        return edit

    run_case(
        "non-author may add measured-rate points to an existing ler", migrated(), True, rename=False, base_doc=base
    )

    def altered():
        d = migrated()()
        d["circuit"]["ler"]["X"][1]["failures"] = 100  # the old point moved
        return d

    run_case("non-author may not alter an existing rate point", altered, False, rename=False, base_doc=base)

    def dropped_basis():
        d = migrated()()
        del d["circuit"]["ler"]["Z"]
        return d

    run_case("non-author may not drop a basis while adding points", dropped_basis, False, rename=False, base_doc=base)

    def nothing_added():
        d = copy.deepcopy(base)
        d["schema_version"] = "0.5"
        d["circuit"]["ler"] = {"X": [dict(legacy)], "Z": [dict(legacy)]}
        return d

    run_case(
        "rewriting the legacy object as a one-point list adds nothing",
        nothing_added,
        False,
        rename=False,
        base_doc=base,
    )

    def other_circuit_field():
        d = migrated()()
        d["circuit"]["rounds"] = 4
        return d

    run_case(
        "adding rate points may not touch the rest of the circuit block",
        other_circuit_field,
        False,
        rename=False,
        base_doc=base,
    )

    run_case("adding rate points may not carry another field", migrated(n=61), False, rename=False, base_doc=base)

    run_case("the listed author may add rate points too", migrated(), True, author="alice", rename=False, base_doc=base)


def _memory_text(per_round, rounds, qubits=4, flip=False):
    """Return a memory circuit of `rounds` rounds at `per_round` single-gate layers each.

    A preparation layer and a readout layer bracket the rounds, so
    (layers - 2) / rounds is exactly `per_round`. `flip` swaps the gate so
    two texts differ at the same depth.
    """
    gate = "X" if flip else "H"
    qs = " ".join(str(q) for q in range(qubits))
    lines = [f"R {qs}", "TICK"]
    for _ in range(rounds):
        for j in range(per_round):
            lines += [f"{gate} {j % qubits}", "TICK"]
    lines.append(f"M {qs}")
    return "\n".join(lines) + "\n"


def _circuit_improvement_cases():
    """A better schedule (PRs #3621, #3623): replacing an existing circuit
    tier binds for anyone when the claimed d_circ is no lower on either side
    and higher on at least one, at no fewer rounds, credited in the new
    block's contributed_by. A reading that is lower anywhere, fewer rounds, a
    dropped field, a schedule with measured-rate points, or any change
    outside the circuit block stays with the listed authors.
    """
    print("\ncircuit improvement binding (a better schedule):")
    base = copy.deepcopy(BASE_DOC)
    base["schema_version"] = "0.2"
    base["circuit"] = {
        "d_circ": {
            "X": {"value": 4, "confidence": "upper_bound", "witness": [0, 1, 2, 3]},
            "Z": {"value": 5, "confidence": "upper_bound", "witness": [1, 2, 3, 4, 5]},
        },
        "rounds": 6,
        "stim_version": "1.16.0",
        "notes": "edge-coloring schedule.",
    }
    stim = [("circuits/60-8-6/memory_x.stim", "# baseline\n"), ("circuits/60-8-6/memory_z.stim", "# baseline\n")]
    better = [
        ("circuits/60-8-6/memory_x.stim", "# rescheduled\n"),
        ("circuits/60-8-6/memory_z.stim", "# rescheduled\n"),
    ]

    def improved(x=6, z=5, rounds=6, credit="@bob", **also):
        def edit():
            d = copy.deepcopy(base)
            d["circuit"]["d_circ"]["X"] = {"value": x, "confidence": "upper_bound", "witness": list(range(x))}
            d["circuit"]["d_circ"]["Z"] = {"value": z, "confidence": "upper_bound", "witness": list(range(1, z + 1))}
            d["circuit"]["rounds"] = rounds
            d["circuit"]["notes"] = "PPO-chosen schedule."
            d["circuit"]["contributed_by"] = {"by": [credit], "date": "2026-10-16", "method": "schedule synthesis"}
            d["provenance"]["notes"] += " Schedule improved."
            for k, v in also.items():
                d[k] = v
            return d

        return edit

    def case(name, edit, ok, base_doc=base, base_files=stim, files=better, **kw):
        run_case(name, edit, ok, rename=False, base_doc=base_doc, base_files=base_files, files=files, **kw)

    case("non-author may replace the circuit tier when d_circ rises on one side", improved(), True)
    case("a rise on both sides binds", improved(x=6, z=6), True)
    case("a rise at more rounds binds", improved(rounds=7), True)
    case("the same d_circ on both sides is a replacement, not a rise", improved(x=4, z=5), False)
    case("a lower reading on one side is rejected even when the other rises", improved(x=6, z=4), False)
    case("a rise read at fewer rounds is rejected", improved(rounds=5), False)

    def uncredited():
        d = improved()()
        del d["circuit"]["contributed_by"]
        return d

    case("a rise without contributed_by credit is rejected", uncredited, False)
    case("a rise crediting someone else is rejected", improved(credit="@carol"), False)

    def drops_notes():
        d = improved()()
        del d["circuit"]["notes"]
        return d

    case("a rise that drops a field the block carried is rejected", drops_notes, False)

    def appends_author():
        d = improved()()
        d["provenance"]["authors"].append("@bob")
        return d

    case("a rise that also appends to authors is rejected", appends_author, False)

    def rewrites_notes():
        d = improved()()
        d["provenance"]["notes"] = "rewritten."
        return d

    case("a rise that rewrites provenance.notes is rejected", rewrites_notes, False)
    case("a rise may not carry another field", improved(n=61), False)

    def touches_distance():
        d = improved()()
        d["distance"]["X"] = {"value": 5, "confidence": "upper_bound", "witness": [0, 1, 2, 3, 4]}
        d["distance"]["d"] = 5
        return d

    case("a rise that also edits the distance is rejected", touches_distance, False)

    measured = copy.deepcopy(base)
    measured["circuit"]["ler"] = {
        "X": [{"p": 0.001, "shots": 1000, "failures": 5}],
        "Z": [{"p": 0.001, "shots": 1000, "failures": 7}],
    }

    def improved_measured():
        d = improved()()
        d["circuit"]["ler"] = copy.deepcopy(measured["circuit"]["ler"])
        return d

    case(
        "replacing a schedule that carries measured-rate points is reserved to the listed authors",
        improved_measured,
        False,
        base_doc=measured,
    )
    case(
        "the listed author may replace a measured schedule", improved_measured, True, base_doc=measured, author="alice"
    )
    case("the listed author may still replace the tier without a rise", improved(x=4, z=5), True, author="alice")

    # the shallower-schedule route (issue #6834): the same d_circ on both
    # sides binds when the new circuits have strictly fewer layers per round
    # on both bases and no more qubits; memory files are real stim text so
    # check_authorship.circuit_schedules can read their depth
    def pair(x_text, z_text):
        return [("circuits/60-8-6/memory_x.stim", x_text), ("circuits/60-8-6/memory_z.stim", z_text)]

    deep = pair(_memory_text(12, 6), _memory_text(12, 6))
    shallow = pair(_memory_text(6, 6), _memory_text(6, 6))
    half = pair(_memory_text(6, 6), _memory_text(12, 6))
    same_depth = pair(_memory_text(12, 6, flip=True), _memory_text(12, 6, flip=True))
    wide = pair(_memory_text(6, 6, qubits=6), _memory_text(6, 6, qubits=6))
    case(
        "the same d_circ from a schedule strictly shallower on both bases binds",
        improved(x=4, z=5),
        True,
        base_files=deep,
        files=shallow,
    )
    case(
        "a schedule shallower on one basis and as deep on the other is a replacement",
        improved(x=4, z=5),
        False,
        base_files=deep,
        files=half,
    )
    case(
        "other circuits at the same depth are a replacement, not an improvement",
        improved(x=4, z=5),
        False,
        base_files=deep,
        files=same_depth,
    )
    case(
        "a shallower schedule that addresses more qubits is a replacement",
        improved(x=4, z=5),
        False,
        base_files=deep,
        files=wide,
    )
    case(
        "a shallower schedule read at fewer rounds is rejected",
        improved(x=4, z=5, rounds=5),
        False,
        base_files=deep,
        files=shallow,
    )
    case("a shallower schedule that also raises a side binds", improved(x=6, z=5), True, base_files=deep, files=shallow)

    def uncredited_same():
        d = improved(x=4, z=5)()
        del d["circuit"]["contributed_by"]
        return d

    case(
        "a shallower schedule without contributed_by credit is rejected",
        uncredited_same,
        False,
        base_files=deep,
        files=shallow,
    )

    def shallower_measured():
        d = improved(x=4, z=5)()
        d["circuit"]["ler"] = copy.deepcopy(measured["circuit"]["ler"])
        return d

    case(
        "a shallower schedule over a measured one is reserved to the listed authors",
        shallower_measured,
        False,
        base_doc=measured,
        base_files=deep,
        files=shallow,
    )
    case(
        "a shallower schedule binds when the base circuits are unreadable only for the listed author",
        improved(x=4, z=5),
        False,
        base_files=pair("not a circuit\n", "not a circuit\n"),
        files=shallow,
    )

    check(
        "the evident binding for the same d_circ from other circuits is the improvement",
        check_authorship.evident_binding(base, improved(x=4, z=5)()) == "circuit_improvement",
    )
    depth = lambda layers, qubits=4: {"layers": layers, "qubits": qubits}  # noqa: E731
    bc, nc = {"rounds": 6}, {"rounds": 6}
    ok, why = check_authorship.shallower_schedule(bc, nc, None)
    check("no schedules means no rise and nothing else", not ok and why == "no side's circuit fault distance rose")
    ok, why = check_authorship.shallower_schedule(bc, nc, {"base": {}, "new": {}, "errors": ["circuits/x: ValueError"]})
    check(
        "an unreadable circuit refuses with the file named",
        not ok and "could not be compared" in why and "circuits/x" in why,
    )
    ok, why = check_authorship.shallower_schedule(
        bc, nc, {"base": {"X": depth(74), "Z": depth(74)}, "new": {"X": depth(38), "Z": depth(74)}, "errors": []}
    )
    check(
        "a basis that is not shallower is named with both depths",
        not ok and "Z memory circuit is not shallower (12 vs 12" in why,
    )
    ok, why = check_authorship.shallower_schedule(
        bc,
        nc,
        {"base": {"X": depth(74), "Z": depth(74)}, "new": {"X": depth(38), "Z": depth(38, qubits=5)}, "errors": []},
    )
    check("more qubits on a shallower basis is named", not ok and "addresses more qubits (5 vs 4)" in why)
    ok, why = check_authorship.shallower_schedule(
        bc,
        {"rounds": 7},
        {"base": {"X": depth(74), "Z": depth(74)}, "new": {"X": depth(79), "Z": depth(79)}, "errors": []},
    )
    check("depth is compared per round, so more rounds at the same total layers is shallower", ok and why == "")

    check(
        "the evident binding for a d_circ change is the improvement",
        check_authorship.evident_binding(base, improved()()) == "circuit_improvement",
    )
    ok, why = check_authorship.circuit_improvement_binding("bob", base, improved(x=4, z=5)())
    check("a no-rise replacement names the reason", not ok and "no side" in why)
    ok, why = check_authorship.circuit_improvement_binding("bob", base, improved(x=6, z=4)())
    check("a fall on one side names the side", not ok and "d_circ.Z fell" in why)

    def bob_rewrites_after_improvement():
        d = improved()()
        d["checks"]["Z"] = [[3, 4, 6]]
        d["provenance"]["construction"] = "bob's construction"
        return d

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        make_repo(td, base_doc=base, extra=stim)
        git(td, "checkout", "-q", "main")
        write_code(td, "60-8-6.json", improved()())
        for rel, content in better:
            write_file(td, rel, content)
        git(td, "add", "-A")
        git(td, "commit", "-q", "-m", "improvement merged")
        git(td, "checkout", "-q", "-b", "followup")
        write_code(td, "60-8-6.json", bob_rewrites_after_improvement())
        git(td, "add", "-A")
        git(td, "commit", "-q", "-m", "followup")
        rc = check_authorship.main(["--author", "bob", "--root", td, "--base", "main"])
        check("after a merged improvement, @bob still cannot edit the code", rc != 0)


def _circuit_refutation_cases():
    """Exercise the circuit refutation binding (issue #4717).

    Lowering a committed d_circ binds for anyone when the values go down
    with witnesses of exactly the new weights at upper_bound, the block is
    otherwise untouched, the committed circuits/ artifacts stay as they are,
    and the appended provenance.notes name the refuter. A rise, a changed
    witness without a lower value, a changed block key, moved artifacts, or
    an edit outside the block stays with the listed authors (or is the
    improvement binding's business).
    """
    print("\ncircuit refutation binding (issue #4717):")
    base = copy.deepcopy(BASE_DOC)
    base["schema_version"] = "0.2"
    base["circuit"] = {
        "d_circ": {
            "X": {"value": 6, "confidence": "upper_bound", "witness": [0, 1, 2, 3, 4, 5]},
            "Z": {"value": 6, "confidence": "upper_bound", "witness": [1, 2, 3, 4, 5, 6]},
        },
        "rounds": 6,
        "stim_version": "1.16.0",
        "notes": "edge-coloring schedule.",
        "contributed_by": {"by": ["@alice"], "date": "2026-10-01", "method": "edge coloring"},
    }
    stim = [("circuits/60-8-6/memory_x.stim", "# baseline\n"), ("circuits/60-8-6/memory_z.stim", "# baseline\n")]

    def refuted(
        x=3,
        z=6,
        credit="@bob",
        confidence="upper_bound",
        witness_len=None,
        note=" Circuit distance refuted by {credit}: "
        "an undetected logical fault set of weight 3 in the committed "
        "X-memory DEM.",
    ):
        def edit():
            d = copy.deepcopy(base)
            for side, v in (("X", x), ("Z", z)):
                if v != base["circuit"]["d_circ"][side]["value"]:
                    w = v if witness_len is None else witness_len
                    d["circuit"]["d_circ"][side] = {"value": v, "confidence": confidence, "witness": list(range(w))}
            d["provenance"]["notes"] += note.format(credit=credit)
            return d

        return edit

    def case(name, edit, ok, base_doc=base, files=(), **kw):
        run_case(name, edit, ok, rename=False, base_doc=base_doc, base_files=stim, files=files, **kw)

    case("non-author may lower one side's d_circ with a witness of the new weight", refuted(), True)
    case("lowering both sides binds", refuted(x=3, z=4), True)
    case("the listed author binds as before", refuted(), True, author="alice")

    def restamped():
        d = refuted(x=6, note=" Re-stamped by {credit}.")()
        d["circuit"]["d_circ"]["X"]["witness"] = [0, 1, 2, 3, 4, 7]
        return d

    case("the same d_circ with a changed witness is not a refutation", restamped, False)
    case("a rise on one side with a fall on the other is rejected", refuted(x=3, z=7), False)
    case("a witness that is not exactly the new weight is rejected", refuted(witness_len=4), False)
    case("a corrected value may not claim exact", refuted(confidence="exact"), False)
    case(
        "appended notes that do not name the refuter are rejected", refuted(note=" Circuit distance corrected."), False
    )
    case("notes crediting someone else are rejected", refuted(credit="@carol"), False)

    def touches_contributed_by():
        d = refuted()()
        d["circuit"]["contributed_by"]["by"].append("@bob")
        return d

    case("a refutation that edits contributed_by is rejected", touches_contributed_by, False)

    def drops_rounds():
        d = refuted()()
        d["circuit"]["rounds"] = 5
        return d

    case("a refutation that changes rounds is rejected", drops_rounds, False)

    def rewrites_notes():
        d = refuted()()
        d["provenance"]["notes"] = "rewritten by @bob."
        return d

    case("a refutation that rewrites provenance.notes is rejected", rewrites_notes, False)

    def touches_distance():
        d = refuted()()
        d["distance"]["X"] = {"value": 5, "confidence": "upper_bound", "witness": [0, 1, 2, 3, 4]}
        d["distance"]["d"] = 5
        return d

    case("a refutation that also edits the distance is rejected", touches_distance, False)
    case(
        "a refutation that also replaces the committed circuits is rejected",
        refuted(),
        False,
        files=[("circuits/60-8-6/memory_x.stim", "# rescheduled\n")],
    )

    check(
        "the evident binding for a lowered d_circ is the refutation",
        check_authorship.evident_binding(base, refuted()()) == "circuit_refutation",
    )
    ok, why = check_authorship.circuit_refutation_binding("bob", base, restamped())
    check("a no-fall change names the reason", not ok and "without its value decreasing" in why)
    ok, why = check_authorship.circuit_refutation_binding("bob", base, refuted(x=3, z=7)())
    check("a rise names the side", not ok and "d_circ.Z rose" in why)


# -- following a renamed Clifford parent (#18254, #18325) ----------------------
CHILD = {
    "schema_version": "0.6",
    "name": "[[60,8,4]] relabeling",
    "code_type": "stabilizer",
    "n": 60,
    "k": 8,
    "checks": {"P": [[[0, 1], [2]]]},
    "distance": {"d": 4, "P": {"value": 4, "confidence": "upper_bound", "witness": [[0, 1], [2, 3]]}},
    "provenance": {
        "authors": ["@carol"],
        "construction": "Derived from codes/60-8-6.json.",
        "notes": "child.",
        "clifford_relabel_of": "60-8-6",
        "clifford_block_size": 2,
    },
}


def _child(parent="60-8-5", **provenance):
    doc = copy.deepcopy(CHILD)
    doc["provenance"].update(clifford_relabel_of=parent, **provenance)
    return doc


def _follow(tmp_path, child, parent=None, author="bob", child_name="60-8-4-stab.json", base_extra=(), extra=()):
    """Run the check on a PR by ``author`` that writes ``child`` and, with ``parent``, renames 60-8-6 to 60-8-5."""
    td = str(tmp_path)
    git(td, "init", "-q", "-b", "main")
    write_code(td, "60-8-6.json", BASE_DOC)
    write_code(td, "60-8-4-stab.json", CHILD)
    for rel, content in base_extra:
        write_file(td, rel, content)
    git(td, "add", "-A")
    git(td, "commit", "-q", "-m", "base")
    git(td, "checkout", "-q", "-b", "change")
    if parent is not None:
        git(td, "rm", "-q", "codes/60-8-6.json")
        write_code(td, "60-8-5.json", parent)
    if child_name != "60-8-4-stab.json":
        git(td, "rm", "-q", "codes/60-8-4-stab.json")
    write_code(td, child_name, child)
    for rel, content in extra:
        write_file(td, rel, content)
    git(td, "add", "-A")
    git(td, "commit", "-q", "-m", "change")
    return check_authorship.main(["--author", author, "--root", td, "--base", "main"])


def test_a_non_author_revising_a_parent_may_repoint_its_child(tmp_path, capsys):
    assert _follow(tmp_path, _child(), refuted()) == 0
    assert "following the renamed Clifford parent of codes/60-8-4-stab.json" in capsys.readouterr().out


def test_a_repoint_needs_the_rename_in_the_same_pr(tmp_path, capsys):
    assert _follow(tmp_path, _child()) == 1
    assert "does not rename codes/60-8-6.json to codes/60-8-5.json" in capsys.readouterr().out


def test_a_repoint_to_any_other_slug_is_refused(tmp_path):
    assert _follow(tmp_path, _child("60-8-3"), refuted()) == 1


def test_a_repoint_to_a_code_with_other_checks_is_refused(tmp_path, capsys):
    """Deleting a parent and adding someone's own code beside it is not a rename."""
    other = refuted()
    other["checks"]["X"] = [[0, 1, 3]]
    other["provenance"]["authors"] = ["@bob"]
    assert _follow(tmp_path, _child(), other) == 1
    assert "with its checks unchanged" in capsys.readouterr().out


def test_dropping_the_declaration_is_refused(tmp_path):
    doc = _child()
    del doc["provenance"]["clifford_relabel_of"]
    assert _follow(tmp_path, doc, refuted()) == 1


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d["provenance"].update(notes="child. Repointed by @bob."),
        lambda d: d["provenance"].update(authors=["@carol", "@bob"]),
        lambda d: d["provenance"].update(clifford_block_size=3),
        lambda d: d["provenance"].update(construction="Derived from codes/60-8-5.json."),
        lambda d: d.update(name="[[60,8,4]] renamed"),
        lambda d: d.update(family="other"),
        lambda d: d["checks"].update(P=[[[0, 1], [3]]]),
        lambda d: d["distance"].update(d=3),
    ],
    ids=["notes", "authors", "block-size", "construction", "name", "family", "checks", "distance"],
)
def test_a_repoint_that_changes_anything_else_is_refused(tmp_path, edit):
    doc = _child()
    edit(doc)
    assert _follow(tmp_path, doc, refuted()) == 1


def test_a_repoint_that_also_moves_the_child_is_refused(tmp_path):
    assert _follow(tmp_path, _child(), refuted(), child_name="60-8-4.json") == 1


def test_a_repoint_that_also_swaps_the_childs_circuits_is_refused(tmp_path, capsys):
    stim = "circuits/60-8-4-stab/memory_x.stim"
    assert _follow(tmp_path, _child(), refuted(), base_extra=[(stim, "H 0\n")], extra=[(stim, "H 1\n")]) == 1
    assert "changes one field and nothing else" in capsys.readouterr().out


def test_a_repoint_does_not_excuse_the_parents_own_binding(tmp_path, capsys):
    """The rename is still judged: an uncredited revision fails although its child follows."""
    assert _follow(tmp_path, _child(), refuted(with_wp=False)) == 1
    out = capsys.readouterr().out
    assert "following the renamed Clifford parent" in out
    assert "  codes/60-8-5.json: authors ['@alice'] do not include @bob" in out


def test_the_childs_own_author_is_not_held_to_the_one_field(tmp_path):
    assert _follow(tmp_path, _child(notes="child. More."), author="carol") == 0


# -- a circuit swap riding on a JSON-only change --------------------------------
WITH_CIRCUIT = copy.deepcopy(BASE_DOC)
WITH_CIRCUIT["circuit"] = {
    "rounds": 6,
    "d_circ": {"X": {"value": 4}, "Z": {"value": 4}},
    "ler": {"X": [{"p": 0.001, "rate": 1}]},
}
STALE_NAME = {**copy.deepcopy(WITH_CIRCUIT), "name": "[[60,8,7]] synthetic test code"}
STALE_SLUG = copy.deepcopy(WITH_CIRCUIT)
STALE_SLUG["distance"]["d"] = 5


def _edited(edit):
    doc = copy.deepcopy(WITH_CIRCUIT)
    edit(doc)
    return doc


def _donated(field):
    return _edited(lambda d: d.update({field: {"contributed_by": {"by": ["@bob"]}}}))


REFUTED = {**refuted(), "circuit": WITH_CIRCUIT["circuit"]}
# (base document, new document, new file name), each of which binds for @bob
JSON_ONLY = {
    "refutation": (WITH_CIRCUIT, REFUTED, "60-8-6.json"),
    "refutation-renamed": (WITH_CIRCUIT, REFUTED, "60-8-5.json"),
    "layout": (WITH_CIRCUIT, _donated("locality"), "60-8-6.json"),
    "benchmark": (WITH_CIRCUIT, _donated("benchmark"), "60-8-6.json"),
    "architecture": (WITH_CIRCUIT, _donated("architecture"), "60-8-6.json"),
    "family": (WITH_CIRCUIT, _edited(lambda d: d.update(family="other")), "60-8-6.json"),
    "novelty": (
        WITH_CIRCUIT,
        _edited(lambda d: d["provenance"].update(novelty="known_parameters", references=["arXiv:1"])),
        "60-8-6.json",
    ),
    "rate": (
        WITH_CIRCUIT,
        _edited(lambda d: d["circuit"]["ler"]["X"].append({"p": 0.002, "rate": 2})),
        "60-8-6.json",
    ),
    "name-correction": (STALE_NAME, WITH_CIRCUIT, "60-8-6.json"),
    "slug-correction": (STALE_SLUG, STALE_SLUG, "60-8-5.json"),
}


def _with_circuits(tmp_path, case, circuits_edit=None, author="bob"):
    """Run the check on the PR in ``case``, its circuits moved with the entry and then edited."""
    base_doc, doc, fname = case
    td, slug = str(tmp_path), fname[: -len(".json")]
    make_repo(td, base_doc=base_doc, extra=[(f"circuits/60-8-6/memory_{s}.stim", f"# {s}\n" * 20) for s in "xz"])
    if slug != "60-8-6":
        git(td, "mv", "codes/60-8-6.json", f"codes/{fname}")
        git(td, "mv", "circuits/60-8-6", f"circuits/{slug}")
    write_code(td, fname, doc)
    if circuits_edit is not None:
        circuits_edit(os.path.join(td, "circuits", slug, "memory_x.stim"))
    git(td, "add", "-A")
    git(td, "commit", "-q", "-m", "change")
    return check_authorship.main(["--author", author, "--root", td, "--base", "main"])


def _swap(path):
    with open(path, "a") as f:
        f.write("# someone else's schedule\n")


@pytest.mark.parametrize("case", JSON_ONLY.values(), ids=JSON_ONLY.keys())
def test_a_json_only_change_still_binds_with_the_circuits_untouched_or_moved(tmp_path, case):
    assert _with_circuits(tmp_path, case) == 0


@pytest.mark.parametrize("edit", [_swap, os.remove], ids=["edited", "dropped"])
@pytest.mark.parametrize("case", JSON_ONLY.values(), ids=JSON_ONLY.keys())
def test_a_json_only_change_may_not_carry_a_circuit_swap(tmp_path, capsys, case, edit):
    assert _with_circuits(tmp_path, case, edit) == 1
    assert "is reserved to its listed authors" in capsys.readouterr().out


def test_a_listed_author_may_change_both(tmp_path):
    assert _with_circuits(tmp_path, JSON_ONLY["family"], _swap, author="alice") == 0


def test_the_circuit_comparison_fails_closed(tmp_path):
    assert _with_circuits(tmp_path, JSON_ONLY["family"]) == 0
    assert not check_authorship.circuits_replaced("main", str(tmp_path), "60-8-6", "60-8-6")
    assert check_authorship.circuits_replaced("no-such-ref", str(tmp_path), "60-8-6", "60-8-6")


def test_main():
    """Pytest entry point; the suite body lives in main()."""
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
