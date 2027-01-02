"""A --cell query matches in every spelling the CLI prints (issue #7918)."""

import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import qldpc  # noqa: E402


@pytest.mark.parametrize(
    "query",
    [
        "weight-6/local-2d-bilayer",
        "weight-6/2d-local-bilayer",
        "2d-local-bilayer",
        "2d-local bilayer",
        "local-2d-bilayer weight-6",
        "bilayer, weight-6",
        "WEIGHT-6/LOCAL-2D-BILAYER",
    ],
)
def test_every_spelling_of_a_cell_matches_it(query):
    assert qldpc._cell_matches(query, "local-2d-bilayer", "weight-6")


def test_a_query_names_one_cell_not_its_neighbours():
    assert not qldpc._cell_matches("weight-6/local-2d-bilayer", "local-2d-single", "weight-6")
    assert not qldpc._cell_matches("weight-6/local-2d-bilayer", "local-2d-bilayer", "weight-8")
    assert not qldpc._cell_matches("weight-6", "unrestricted", "weight-16")
    assert qldpc._cell_matches("", "unrestricted", "weight-9plus")
