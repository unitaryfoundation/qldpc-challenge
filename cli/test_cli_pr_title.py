"""`./qldpc submit --pr-title` (issue #8375)."""

import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import qldpc  # noqa: E402


def test_a_title_must_name_the_code_by_its_parameters():
    assert qldpc.pr_title_problem("Add [[50,34,3]]: C-DELETE-CHECK of 51-34-4 and 52-34-4") is None
    assert qldpc.pr_title_problem("Add [[ 50, 34, 3 ]] by a rule") is None
    assert "does not name the code" in qldpc.pr_title_problem("Add a code from the deletion rule")
    assert "empty" in qldpc.pr_title_problem("   ")


def test_the_bracket_follows_the_distance_the_run_files():
    """The search can lower d after the title was written; the rest of the title is kept."""
    title = "Add [[50,34,4]]: C-DELETE-CHECK of codes/51-34-4.json"
    assert qldpc.custom_pr_title(title, 50, 34, 3) == "Add [[50,34,3]]: C-DELETE-CHECK of codes/51-34-4.json"
    assert qldpc.custom_pr_title("  " + title + "  ", 50, 34, 4) == title


def test_submit_refuses_a_title_without_parameters_before_any_work(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        qldpc.main(["submit", str(tmp_path / "missing.npz"), "--authors", "@me", "--pr-title", "a code"])
    assert e.value.code not in (0, None)


def test_the_flag_reaches_a_batch_candidate_through_its_manifest():
    assert "pr_title" in qldpc.MANIFEST_KEYS
    args = qldpc.build_parser().parse_args(["submit", "x.npz", "--authors", "@me", "--pr-title", "Add [[7,1,3]] x"])
    assert args.pr_title == "Add [[7,1,3]] x"
