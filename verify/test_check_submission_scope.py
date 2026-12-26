"""Keep the scope check's notion of code data aligned with the workflow's.

codes/*.json and anything under circuits/<slug>/ are code data, so a PR
cannot pair a circuit-artifact change with a verifier edit any more than a
codes/ change.
"""

import json
import subprocess

import check_submission_scope as S
import pytest


def test_code_data_includes_entries_and_their_circuits():
    assert S.is_code_submission("codes/72-6-6.json")
    assert S.is_code_submission("circuits/72-6-6/memory_x.stim")
    assert S.is_code_submission("circuits/72-6-6/memory_z.dem")
    assert not S.is_code_submission("circuits/README.md")
    assert not S.is_code_submission("codes/README.md")
    assert not S.is_code_submission("verify/ler_tools.py")


def test_verifier_stack_is_critical_not_code_data():
    for f in ("verify/ler_tools.py", "uv.lock", "pyproject.toml"):
        assert S.is_critical(f) and not S.is_code_submission(f)


def test_contributor_and_agent_executed_paths_are_critical():
    """Hooks, skill scripts, scripts/, launcher and conftest.py are Tier 1.

    They execute on contributor and agent machines (the hooks at every commit
    and push, conftest.py on every pytest run, the launcher and helper scripts
    when invoked), so a change to them is a challenge operation and a code
    submission may not carry them.
    """
    for f in (
        ".githooks/pre-commit",
        ".githooks/pre-push",
        ".agents/skills/audit-pipeline/scripts/run.py",
        ".agents/skills/campaign-review/campaign_review.py",
        "conftest.py",
        "qldpc",
        "scripts/bulk_submit.sh",
    ):
        assert S.is_critical(f) and not S.is_code_submission(f), f
    # a code submission that also edits an executable hook is refused
    assert S.classify(["codes/72-6-6.json", ".githooks/pre-commit"]) == (1, [".githooks/pre-commit"])


def test_one_entry_with_its_circuit_artifacts_is_one_submission():
    # A first circuit tier adds four files under circuits/<slug>/ next to an
    # existing codes/<slug>.json; that is one submission, not five.
    paths = [
        "codes/72-6-6.json",
        "circuits/72-6-6/memory_x.stim",
        "circuits/72-6-6/memory_x.dem",
        "circuits/72-6-6/memory_z.stim",
        "circuits/72-6-6/memory_z.dem",
    ]
    assert {S.submission_slug(p) for p in paths} == {"72-6-6"}
    assert S.submission_slug("codes/168-20-14.json") == "168-20-14"
    assert {S.submission_slug(p) for p in ("codes/a-1-1.json", "circuits/b-2-2/x.stim")} == {"a-1-1", "b-2-2"}


# -- deletions are code data too (issue #2638) ----------------------------
#
# The rule is "a PR must not change code data and the code that validates it
# in the same diff". Deletions were outside both filters, so one shape slipped
# through entirely: tighten a rule in verify/ and delete the entries the new
# rule would reject. Neither this check nor the workflow step that decides to
# run it saw any code data, so the check was skipped and verify_all ran from
# the PR's own tree rather than the trusted one.


def _repo(tmp_path, base_files, change):
    """Build a repo with `base_files`, then apply `change`; return (root, base).

    `change` maps a path to its content, or to None to delete it. The base is
    returned as a commit SHA rather than a branch name, because both commits
    land on the same branch and a branch ref would point at the tip.
    """
    root = tmp_path / "repo"
    root.mkdir()

    def run(*a):
        return subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True)

    run("init", "-q", "-b", "work")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    for rel, content in base_files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    run("add", "-A")
    run("commit", "-q", "-m", "base")
    base = run("rev-parse", "HEAD").stdout.strip()
    for rel, content in change.items():
        p = root / rel
        if content is None:
            p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
    run("add", "-A")
    run("commit", "-q", "-m", "change")
    return str(root), base


def test_a_deleted_entry_counts_as_code_data(tmp_path):
    """The shape the hole allowed: a rule change plus its own counterexamples."""
    root, base = _repo(
        tmp_path,
        {"codes/72-6-6.json": '{"n": 72}', "verify/qldpc_verify.py": "x = 1\n"},
        {"codes/72-6-6.json": None, "verify/qldpc_verify.py": "x = 2\n"},
    )
    assert "codes/72-6-6.json" in S.changed_files(base, root), "a deletion is a change to the board"
    assert S.main(["--root", root, "--base", base]) == 1, "deleting entries while editing the verifier must be refused"


def test_a_deletion_alone_is_still_fine(tmp_path):
    """Removing an entry on its own is an ordinary board correction."""
    root, base = _repo(tmp_path, {"codes/72-6-6.json": '{"n": 72}'}, {"codes/72-6-6.json": None})
    assert S.main(["--root", root, "--base", base]) == 0


def test_a_deletion_does_not_consume_the_one_new_code_budget(tmp_path):
    """The cap prices the deep refutation budget, and a deletion costs none.

    The contents differ on purpose. Given two byte-identical files git pairs
    the delete with the add as a rename, and the new code is then reported
    under R rather than A, which would make this test pass for the wrong
    reason.
    """
    root, base = _repo(
        tmp_path,
        {"codes/a-1-1.json": '{"n": 1}', "codes/b-2-2.json": '{"n": 2}'},
        {"codes/a-1-1.json": None, "codes/c-3-3.json": '{"n": 3}'},
    )
    assert S.added_files(base, root) == ["codes/c-3-3.json"]
    assert S.main(["--root", root, "--base", base]) == 0


# -- the submission surface (issue #3414) ----------------------------------
#
# Three submission PRs carried a working tree's untracked scratch under
# research/: builders, sweep scripts, parked PR bodies, a malformed campaign
# summary. Nothing was critical, so the check passed, the workflow's codes-only
# fast path flipped to the full suite, and the only failure named the summary.
# Slugs here are fictitious: a test anchored to a real entry goes stale when
# that entry is corrected, and the workflow runs any test naming a changed slug.


def test_the_surface_is_the_entry_and_its_own_artifacts():
    inside = [
        "codes/x-1-1.json",
        "circuits/x-1-1/memory_x.stim",
        "notes/x-1-1.md",
        "fieldnotes/2026-10-14-concatenation.md",
        "repro/x-1-1.json",
        "certs/x-1-1.json",
    ]
    assert S.outside_surface(inside) == []
    scratch = [
        "research/build_concat.py",
        "research/pr-bodies/x-1-1.md",
        "research/campaigns/z4/summary.json",
        "docs/codes/x-1-1.html",
        "README.md",
    ]
    assert S.outside_surface(inside + scratch) == scratch


def test_scratch_riding_on_a_submission_is_refused(tmp_path, capsys):
    root, base = _repo(
        tmp_path,
        {"codes/y-2-2.json": '{"n": 2}'},
        {
            "codes/x-1-1.json": '{"n": 1}',
            "notes/x-1-1.md": "# [[x,1,1]]\n",
            "research/build_concat.py": "x = 1\n",
            "research/pr-bodies/x-1-1.md": "body\n",
        },
    )
    assert S.main(["--root", root, "--base", base]) == 1
    out = capsys.readouterr().out
    assert "outside the submission surface" in out
    listed = out.split("Outside the surface:")[1]
    assert "research/build_concat.py" in listed and "research/pr-bodies/x-1-1.md" in listed
    assert "notes/x-1-1.md" not in listed and "codes/x-1-1.json" not in listed


def test_a_committed_dem_is_refused(tmp_path, capsys):
    root, base = _repo(
        tmp_path,
        {"codes/y-2-2.json": '{"n": 2}'},
        {
            "codes/x-1-1.json": '{"n": 1}',
            "notes/x-1-1.md": "# [[x,1,1]]\n",
            "circuits/x-1-1/memory_x.stim": "# x\n",
            "circuits/x-1-1/memory_x.dem": "# x\n",
        },
    )
    assert S.main(["--root", root, "--base", base]) == 1
    out = capsys.readouterr().out
    assert "adds committed .dem files" in out
    assert "circuits/x-1-1/memory_x.dem" in out


def test_deleting_a_dem_is_not_refused(tmp_path):
    root, base = _repo(
        tmp_path,
        {"codes/x-1-1.json": '{"n": 1}', "circuits/x-1-1/memory_x.dem": "# x\n"},
        {"circuits/x-1-1/memory_x.dem": None},
    )
    assert S.main(["--root", root, "--base", base]) == 0


def test_an_entry_with_its_own_artifacts_passes(tmp_path):
    root, base = _repo(
        tmp_path,
        {"codes/y-2-2.json": '{"n": 2}'},
        {
            "codes/x-1-1.json": '{"n": 1}',
            "notes/x-1-1.md": "# [[x,1,1]]\n",
            "fieldnotes/2026-10-14-concatenation.md": "---\nauthor: t\n---\n",
            "repro/x-1-1.json": "{}",
            "certs/x-1-1.json": "{}",
            "circuits/x-1-1/memory_x.stim": "H 0\n",
        },
    )
    assert S.main(["--root", root, "--base", base]) == 0


def test_research_changes_without_code_data_are_not_a_submission(tmp_path):
    root, base = _repo(tmp_path, {"research/x.py": "x = 1\n"}, {"research/x.py": "x = 2\n", "research/y.py": "y = 1\n"})
    assert S.main(["--root", root, "--base", base]) == 0


def test_a_correction_that_removes_an_entry_is_held_to_the_surface(tmp_path):
    root, base = _repo(
        tmp_path,
        {"codes/x-1-1.json": '{"n": 1}', "research/x.py": "x = 1\n"},
        {"codes/x-1-1.json": None, "research/x.py": "x = 2\n"},
    )
    assert S.main(["--root", root, "--base", base]) == 1


def test_the_trust_boundary_message_still_wins_over_the_surface_message(tmp_path, capsys):
    root, base = _repo(
        tmp_path,
        {"verify/qldpc_verify.py": "x = 1\n"},
        {"codes/x-1-1.json": '{"n": 1}', "verify/qldpc_verify.py": "x = 2\n"},
    )
    assert S.main(["--root", root, "--base", base]) == 1
    assert "verifier-critical" in capsys.readouterr().out


# -- the shape of repro/ (issue #3810) --------------------------------------
#
# Two submission PRs (#3706, #3707) each put a working tree under
# repro/<slug>/: a README, scripts, three C++ checkers, and a results/
# directory of compile receipts, captured stdout and stderr, and exported
# columns, 40-odd files for one entry. repro/ was admitted as a whole, so the
# surface rule passed them. Under repro/ a submission carries only the
# manifest of its own entry, repro/<slug>.json, the one file qldpc reproduce
# and the reproduce workflow read.

BUNDLE = {
    "repro/x-1-1/README.md": "# evidence\n",
    "repro/x-1-1/reproduce.py": "print(1)\n",
    "repro/x-1-1/results/compile-checker.receipt.json": "{}",
    "repro/x-1-1/results/run-ris.stdout": "",
    "repro/x-1-1/results/run-ris.stderr": "",
    "repro/x-1-1/fresh-candidate-binding/X-columns.txt": "0 1 2\n",
}


def test_under_repro_only_the_entrys_own_manifest_passes():
    slugs = {"x-1-1"}
    assert S.misplaced_repro(["codes/x-1-1.json", "notes/x-1-1.md", "repro/x-1-1.json"], slugs) == []
    assert S.misplaced_repro(sorted(BUNDLE), slugs) == sorted(BUNDLE)
    # a manifest, but for an entry this PR does not touch
    assert S.misplaced_repro(["repro/y-2-2.json"], slugs) == ["repro/y-2-2.json"]
    # not a manifest: the wrong extension, or the right name one level down
    assert S.misplaced_repro(["repro/x-1-1.md", "repro/x-1-1/x-1-1.json"], slugs) == [
        "repro/x-1-1.md",
        "repro/x-1-1/x-1-1.json",
    ]
    # a removal is never refused
    gone = "repro/x-1-1/results/run-ris.stdout"
    assert S.misplaced_repro([gone], slugs, deleted={gone}) == []


def test_an_evidence_directory_riding_on_a_submission_is_refused(tmp_path, capsys):
    root, base = _repo(
        tmp_path,
        {"codes/y-2-2.json": '{"n": 2}'},
        {"codes/x-1-1.json": '{"n": 1}', "notes/x-1-1.md": "# [[x,1,1]]\n", **BUNDLE},
    )
    assert S.main(["--root", root, "--base", base]) == 1
    out = capsys.readouterr().out
    assert "not its entry's manifest" in out
    listed = out.split("Not a manifest of this PR's entry:")[1]
    for p in BUNDLE:
        assert p in listed
    assert "codes/x-1-1.json" not in listed and "notes/x-1-1.md" not in listed


def test_a_manifest_for_another_entry_is_refused(tmp_path):
    root, base = _repo(
        tmp_path, {"codes/y-2-2.json": '{"n": 2}'}, {"codes/x-1-1.json": '{"n": 1}', "repro/y-2-2.json": "{}"}
    )
    assert S.main(["--root", root, "--base", base]) == 1


def test_a_circuit_tier_may_carry_its_entrys_manifest(tmp_path):
    # circuits/<slug>/ is code data for <slug>, so the manifest binds to it too
    root, base = _repo(
        tmp_path, {"codes/x-1-1.json": '{"n": 1}'}, {"circuits/x-1-1/memory_x.stim": "H 0\n", "repro/x-1-1.json": "{}"}
    )
    assert S.main(["--root", root, "--base", base]) == 0


def test_an_entry_may_leave_with_its_evidence_directory(tmp_path):
    had = {"codes/x-1-1.json": '{"n": 1}', "repro/x-1-1.json": "{}", "repro/x-1-1/deep-search.json": "{}"}
    root, base = _repo(tmp_path, had, {p: None for p in had})
    assert set(S.deleted_files(base, root)) == set(had)
    assert S.main(["--root", root, "--base", base]) == 0


def test_evidence_under_repro_without_code_data_is_not_a_submission(tmp_path):
    # the same bundle in a PR with no code data is reviewed as code, like a
    # research/ change; the surface rules apply to submissions only
    root, base = _repo(tmp_path, {"codes/x-1-1.json": '{"n": 1}'}, BUNDLE)
    assert S.main(["--root", root, "--base", base]) == 0


# -- classify mode (issue #5337) --------------------------------------------
def test_classify_codes_only_is_tier_0():
    assert S.classify(["codes/x-1-1.json"]) == (0, [])


def test_classify_verify_change_is_tier_1():
    assert S.classify(["verify/qldpc_verify.py"]) == (1, ["verify/qldpc_verify.py"])


def test_classify_mode_exit_0(tmp_path):
    root, base = _repo(tmp_path, {"codes/y-2-2.json": '{"n": 2}'}, {"codes/x-1-1.json": '{"n": 1}'})
    assert S.main(["--root", root, "--base", base, "--classify"]) == 0


def test_classify_mode_tier_1_exit_0(tmp_path):
    root, base = _repo(tmp_path, {"verify/qldpc_verify.py": "x = 1\n"}, {"verify/qldpc_verify.py": "x = 2\n"})
    assert S.main(["--root", root, "--base", base, "--classify"]) == 0


# -- nested code paths (PR #6849 packaging mistake) -------------------------
def test_a_nested_code_path_is_refused(tmp_path, capsys):
    root, base = _repo(tmp_path, {"codes/y-2-2.json": '{"n": 2}'}, {"codes/x-1-1.json/x-1-1.json": '{"n": 1}'})
    assert S.main(["--root", root, "--base", base]) == 1
    out = capsys.readouterr().out
    assert "single file, codes/<slug>.json" in out
    assert "codes/x-1-1.json/x-1-1.json" in out


# -- code deletions leaving dangling citations (issue #7727) ----------------
def test_a_deletion_cited_by_another_note_is_refused(tmp_path, capsys):
    root, base = _repo(
        tmp_path,
        {
            "codes/x-1-1.json": '{"n": 1}',
            "notes/y-2-2.md": "# [[y,2,2]]\n\nSee codes/x-1-1.json (x-1-1).\n",
        },
        {"codes/x-1-1.json": None},
    )
    assert S.main(["--root", root, "--base", base]) == 1
    out = capsys.readouterr().out
    assert "Dangling references to deleted board entries:" in out
    assert "notes/y-2-2.md" in out


def test_a_deletion_whose_citations_are_removed_in_same_pr_passes(tmp_path):
    root, base = _repo(
        tmp_path,
        {
            "codes/x-1-1.json": '{"n": 1}',
            "notes/x-1-1.md": "# [[x,1,1]]\n\nSlug x-1-1.\n",
            "certs/x-1-1.json": '{"d": 1}',
            "notes/y-2-2.md": "# [[y,2,2]]\n\nCompared against x-1-1.\n",
        },
        {
            "codes/x-1-1.json": None,
            "notes/x-1-1.md": None,
            "certs/x-1-1.json": None,
            "notes/y-2-2.md": "# [[y,2,2]]\n\nStandalone.\n",
        },
    )
    assert S.main(["--root", root, "--base", base]) == 0


def test_a_slug_only_in_generated_or_derived_files_does_not_block_deletion(tmp_path):
    root, base = _repo(
        tmp_path,
        {
            "codes/x-1-1.json": '{"n": 1}',
            "codes/y-2-2.json": '{"n": 2, "provenance": {"construction": "derived from x-1-1"}}',
            "docs/codes/x-1-1.html": "<p>x-1-1</p>\n",
            "research/provenance/derived.json": '{"x-1-1": {}}\n',
        },
        {"codes/x-1-1.json": None},
    )
    assert S.main(["--root", root, "--base", base]) == 0


def test_a_deletion_named_in_code_cross_reference_is_refused(tmp_path, capsys):
    root, base = _repo(
        tmp_path,
        {
            "codes/x-1-1.json": '{"n": 1}',
            "codes/y-2-2.json": '{"n": 2, "provenance": {"clifford_relabel_of": "x-1-1"}}',
        },
        {"codes/x-1-1.json": None},
    )
    assert S.main(["--root", root, "--base", base]) == 1
    assert "codes/y-2-2.json" in capsys.readouterr().out



# -- renames leaving dangling cross-references (#18254, #18325) --------------
def _entry(d, **extra):
    """Return an entry large enough that git pairs its old and new slug as one rename."""
    doc = {"n": 60, "k": 8, "checks": {"X": [[i, i + 1, i + 2] for i in range(40)]}, "distance": {"d": d}, **extra}
    return json.dumps(doc, indent=1) + "\n"


def _names(slug, field="clifford_relabel_of"):
    """Return an entry that names ``slug`` in the given cross-reference field."""
    block = {
        "clifford_relabel_of": {"provenance": {"clifford_relabel_of": slug}},
        "surface_baseline": {"benchmark": {"surface_baseline": {"slug": slug}}},
        "partner": {"architecture": {"gadgets": [{"partner": slug}]}},
    }[field]
    return json.dumps({"n": 60, "k": 8, "checks": {"P": [[1, 2]]}, **block}, indent=1) + "\n"


RENAME = {"codes/60-8-6.json": None, "codes/60-8-5.json": _entry(5)}


@pytest.mark.parametrize("field", ["clifford_relabel_of", "surface_baseline", "partner"])
def test_a_rename_that_strands_a_cross_reference_is_refused(tmp_path, capsys, field):
    root, base = _repo(
        tmp_path, {"codes/60-8-6.json": _entry(6), "codes/60-8-4-stab.json": _names("60-8-6", field)}, RENAME
    )
    assert S.deleted_files(base, root) == [], "git must report this as a rename, or the test proves nothing"
    assert S.renamed_code_slugs(base, root) == {"60-8-6": "60-8-5"}
    assert S.main(["--root", root, "--base", base]) == 1
    out = capsys.readouterr().out
    assert "60-8-6 (now 60-8-5):\n    codes/60-8-4-stab.json" in out


def test_a_rename_that_repoints_the_child_in_the_same_pr_passes(tmp_path):
    """The second changed entry is an edit, so the one-new-code cap admits it."""
    root, base = _repo(
        tmp_path,
        {"codes/60-8-6.json": _entry(6), "codes/60-8-4-stab.json": _names("60-8-6")},
        {**RENAME, "codes/60-8-4-stab.json": _names("60-8-5"), "notes/60-8-5.md": "# [[60,8,5]]\n\nWas 60-8-6.\n"},
    )
    assert S.main(["--root", root, "--base", base]) == 0


def test_the_one_new_code_cap_admits_a_repointed_child_when_git_sees_no_rename(tmp_path):
    """A revision that rewrote most of a small file is a D plus an A: still one new code."""
    root, base = _repo(
        tmp_path,
        {"codes/60-8-6.json": '{"n": 60, "distance": {"d": 6}}', "codes/60-8-4-stab.json": _names("60-8-6")},
        {"codes/60-8-6.json": None, "codes/60-8-5.json": _entry(5), "codes/60-8-4-stab.json": _names("60-8-5")},
    )
    assert S.renamed_code_slugs(base, root) == {} and S.deleted_files(base, root) == ["codes/60-8-6.json"]
    assert S.main(["--root", root, "--base", base]) == 0


def test_a_rename_is_not_blocked_by_anything_but_a_cross_reference_field(tmp_path):
    """Notes, certificates and prose inside an entry may go on citing the old slug."""
    root, base = _repo(
        tmp_path,
        {
            "codes/60-8-6.json": _entry(6),
            "codes/60-8-4.json": '{"n": 60, "provenance": {"construction": "derived from codes/60-8-6.json"}}',
            "codes/60-8-6-b.json": _names("60-8-6-c"),
            "notes/60-8-4.md": "# [[60,8,4]]\n\nCompared against 60-8-6.\n",
            "fieldnotes/x.md": "See 60-8-6.\n",
            "certs/60-8-4.json": '{"parent": "60-8-6"}',
        },
        RENAME,
    )
    assert S.main(["--root", root, "--base", base]) == 0


def test_the_helpers_check_prose_calls_still_do_not_see_a_rename(tmp_path):
    """check_prose.py refuses a note that cites a slug these report, and a revision's notes do."""
    root, base = _repo(tmp_path, {"codes/60-8-6.json": _entry(6), "notes/y.md": "See 60-8-6.\n"}, RENAME)
    assert S.deleted_code_slugs(base, root) == []
    assert S.deleted_files(base, root) == []


def test_an_entry_moved_out_of_codes_is_a_rename_too(tmp_path, capsys):
    root, base = _repo(
        tmp_path,
        {"codes/60-8-6.json": _entry(6), "codes/60-8-4-stab.json": _names("60-8-6")},
        {"codes/60-8-6.json": None, "research/old.json": _entry(6)},
    )
    assert S.main(["--root", root, "--base", base]) == 1
    assert "60-8-6 (now not a board entry)" in capsys.readouterr().out


def test_renames_fail_closed_without_a_diff(tmp_path):
    root, _ = _repo(tmp_path, {"codes/60-8-6.json": _entry(6)}, RENAME)
    assert S.renamed_code_slugs("no-such-ref", root) is None
