"""The circuit tier's record axis (issue #7829).

Among the entries that ship a verified circuit tier, the site computes the
Pareto frontier over (n, k, d_circ, w), the record star's axes with the code
distance replaced by the effective circuit-level distance, and marks its
members with a chip the board can filter on. The tier stays penalty-only and
the chip moves nothing else, so the checks here are the set itself, on
synthetic entries, and the markup on a built board.
"""

import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_site_build():
    spec = importlib.util.spec_from_file_location("site_build_circuit_frontier", os.path.join(ROOT, "site", "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _e(n, k, d_circ, w):
    return {"n": n, "k": k, "d_circ": d_circ, "w": w}


def test_the_frontier_is_pareto_over_n_k_dcirc_w_among_entries_with_a_circuit():
    build = load_site_build()
    entries = [
        _e(72, 12, 6, 6),  # a
        _e(72, 12, 4, 6),  # b: same code size, lower d_circ, beaten by a
        _e(90, 8, 8, 6),  # c: more qubits, fewer logicals, higher d_circ: not beaten
        _e(72, 12, 6, 8),  # d: a at a heavier weight, beaten by a
        _e(72, 12, None, 6),  # e: no circuit tier, never on the frontier
        _e(144, 12, 6, 6),  # f: a with more qubits, beaten by a
        _e(60, 4, 6, 6),  # g: fewer qubits, fewer logicals: not beaten
    ]
    assert build.circuit_frontier(entries) == {0, 2, 6}
    # ties on every axis are both kept, as on the (n, k, d, w) frontier
    tied = [_e(72, 12, 6, 6), _e(72, 12, 6, 6)]
    assert build.circuit_frontier(tied) == {0, 1}
    assert build.circuit_frontier([]) == set()
    # d_circ, not d, is the axis: a lower d with a higher d_circ wins its slot
    assert build.circuit_frontier([dict(_e(72, 12, 6, 6), d=10), dict(_e(72, 12, 4, 6), d=12)]) == {0}


def _board_doc(slug, d_circ=None):
    """Return a committed entry for the test board, with its circuit block set or removed."""
    with open(os.path.join(ROOT, "codes", f"{slug}.json")) as f:
        doc = json.load(f)
    doc.pop("circuit", None)
    doc.pop("transversal_gates", None)
    if d_circ is not None:
        doc["schema_version"] = "0.5"
        side = {"value": d_circ, "confidence": "upper_bound", "witness": list(range(d_circ))}
        doc["circuit"] = {
            "d_circ": {"X": side, "Z": dict(side)},
            "rounds": doc["distance"]["d"],
            "stim_version": "1.16.0",
        }
    return doc


def test_the_board_marks_the_frontier_and_only_it(tmp_path):
    build = load_site_build()
    codes = tmp_path / "codes"
    codes.mkdir()
    docs = {
        "7-1-3": _board_doc("7-1-3", d_circ=3),  # n 7, k 1, w 4: the record among the two schedules
        "9-1-3": _board_doc("9-1-3", d_circ=3),  # n 9, k 1, w 5: beaten on n and w at equal d_circ
        "72-6-6": _board_doc("72-6-6"),  # no circuit tier
    }
    for slug, doc in docs.items():
        with open(codes / f"{slug}.json", "w") as f:
            json.dump(doc, f)
    build.ROOT = str(tmp_path)
    build.DOCS = str(tmp_path / "docs")
    build.CERTS = str(tmp_path / "certs")
    build.build()
    page = open(tmp_path / "docs" / "index.html", encoding="utf-8").read()

    def row(slug):
        # the board row, not the frontier chart's circle, which carries data-code too
        i = page.index(f'data-code="{slug}" data-name=')
        return page[i : page.index("</tr>", i)]

    assert 'data-crec="1"' in row("7-1-3") and "circuit record" in row("7-1-3")
    assert 'data-crec="0"' in row("9-1-3") and "circuit record" not in row("9-1-3")
    assert 'data-crec="0"' in row("72-6-6") and "circuit record" not in row("72-6-6")
    # the gear chip is on both schedules, the record chip on one; the star is the code's own
    assert "&#9881;3" in row("9-1-3") and "&#9881;3" in row("7-1-3")
    assert "circuit-record" in page  # the search token the legend and the filter read
    assert "circuit record</span> Pareto-best on (n, k, d_circ, w)" in page
