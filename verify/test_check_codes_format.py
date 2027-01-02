"""Tests for verify/check_codes_format.py: canonical compact-row board JSON (with transitional legacy indent=1)."""

import json
import os
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import check_codes_format as ccf  # noqa: E402

DOC = {"schema_version": "0.3", "name": "[[4,1,1]] fixture", "n": 4, "k": 1, "checks": {"X": [[0, 1]], "Z": [[2, 3]]}}


def test_canonical_text_passes_with_or_without_the_trailing_newline():
    canon = ccf.canonical(DOC)
    assert "[0, 1]" in canon and "[2, 3]" in canon
    assert json.loads(canon) == DOC
    assert ccf.check_text(canon) is None
    assert ccf.check_text(json.dumps(DOC, indent=1)) is None
    assert ccf.check_text(json.dumps(DOC, indent=1, ensure_ascii=False) + "\n") is None


@pytest.mark.parametrize(
    "text, why",
    [
        (json.dumps(DOC), "written on one line"),
        (json.dumps(DOC, indent=2) + "\n", "indent 2"),
        (json.dumps(DOC, indent=4) + "\n", "indent 4"),
        (json.dumps(DOC, indent=1, separators=(",", ": ")).replace("\n ", "\n\t") + "\n", "whitespace differs"),
        (ccf.canonical(DOC).replace("[0, 1]", "[0,  1]"), "whitespace differs"),
        (ccf.canonical(DOC).replace("[0, 1]", "[ 0, 1]"), "whitespace differs"),
        (
            ccf.canonical(DOC).replace("[\n   [0, 1]\n  ]", "[[0, 1]]"),
            "whitespace differs",
        ),
        ("{not json", "not valid JSON"),
    ],
)
def test_non_canonical_text_is_named(text, why):
    assert why in ccf.check_text(text)


def test_nested_array_of_arrays_on_one_line_is_refused():
    nested_doc = {
        "schema_version": "0.3",
        "name": "[[4,1,1]] fixture",
        "n": 4,
        "k": 1,
        "checks": {"X": [[0, 1], [2, 3]], "Z": [[0, 2], [1, 3]]},
    }
    canon = ccf.canonical(nested_doc)
    assert ccf.check_text(canon) is None
    assert "[\n   [0, 1],\n   [2, 3]\n  ]" in canon
    collapsed = canon.replace("[\n   [0, 1],\n   [2, 3]\n  ]", "[[0, 1], [2, 3]]")
    assert collapsed != canon
    assert "whitespace differs" in ccf.check_text(collapsed)


def test_every_board_writer_emits_canonical_compact_form(tmp_path, monkeypatch):
    root = os.path.dirname(_HERE)
    for rel in (
        "cli",
        "research",
        os.path.join("research", "kit"),
        os.path.join("research", "local2d"),
        os.path.join("research", "family"),
        os.path.join("research", "audits"),
    ):
        p = os.path.join(root, rel)
        if p not in sys.path:
            sys.path.insert(0, p)

    import circuit_backfill
    import circuit_distance_bounds
    import layout_sweep
    import promote
    import qldpc
    import reclassify
    import revision_harvest
    import submit as kit_submit

    doc = {
        "schema_version": "0.3",
        "name": "[[7,1,3]] Steane fixture",
        "n": 7,
        "k": 1,
        "checks": {
            "X": [[0, 2, 4, 6], [1, 2, 5, 6], [3, 4, 5, 6]],
            "Z": [[0, 2, 4, 6], [1, 2, 5, 6], [3, 4, 5, 6]],
        },
        "distance": {
            "d": 3,
            "X": {"value": 3, "confidence": "upper_bound", "witness": [0, 1, 2]},
            "Z": {"value": 3, "confidence": "upper_bound", "witness": [0, 1, 2]},
        },
        "provenance": {"authors": ["@test"], "construction": "test fixture"},
    }
    want = ccf.canonical(doc)
    assert "[0, 2, 4, 6]" in want and ccf.check_text(want) is None

    # layout_sweep.canonical and revision_harvest.canonical
    assert layout_sweep.canonical(doc) == want
    assert revision_harvest.canonical(doc) == want

    # cli/qldpc.py canonical writer
    assert qldpc.canonical_code_json(doc) == want

    # research/kit/submit.py save_submission
    sub_path = tmp_path / "7-1-3.json"
    kit_submit.save_submission(doc, str(sub_path), preflight=False)
    assert sub_path.read_text(encoding="utf-8") == want

    # research/family/reclassify.py rewrite preserves compact & legacy, normalizes non-canonical
    tagged = reclassify.with_family(doc, "css-other")
    assert reclassify.rewrite(want, doc, tagged) == ccf.canonical(tagged)
    assert reclassify.rewrite(json.dumps(doc, indent=1) + "\n", doc, tagged) == json.dumps(tagged, indent=1) + "\n"
    assert reclassify.rewrite(json.dumps(doc), doc, tagged) == ccf.canonical(tagged)

    # research/circuit_backfill.py writes canonical form
    codes_dir = tmp_path / "codes"
    circuits_dir = tmp_path / "circuits"
    codes_dir.mkdir()
    circuits_dir.mkdir()
    (codes_dir / "7-1-3.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    monkeypatch.setattr(circuit_backfill, "_ROOT", str(tmp_path))

    def _fake_attach(d, args):
        d["circuit"] = {"rounds": 3, "d_circ": {"X": {"value": 3}, "Z": {"value": 3}}}
        return {"memory_x.stim": "R 0\n", "memory_z.stim": "R 0\n"}

    monkeypatch.setattr(circuit_backfill.qldpc, "attach_circuit_tier", _fake_attach)
    rec = circuit_backfill.backfill_one("7-1-3", by=["@test"], method="test", write=True)
    assert rec["status"] == "verified"
    written_cb = (codes_dir / "7-1-3.json").read_text(encoding="utf-8")
    assert written_cb == ccf.canonical(json.loads(written_cb))
    assert ccf.check_text(written_cb) is None

    # Verify promote.py and circuit_distance_bounds.py route board writes through check_codes_format.canonical
    assert promote.check_codes_format.canonical is ccf.canonical
    assert circuit_distance_bounds.check_codes_format.canonical is ccf.canonical


def test_fix_rewrites_in_place(tmp_path):
    p = tmp_path / "codes" / "4-1-1.json"
    p.parent.mkdir()
    p.write_text(json.dumps(DOC))
    assert ccf.check_file(str(p)) == "written on one line"
    ccf.fix_file(str(p))
    assert p.read_text() == ccf.canonical(DOC)
    assert ccf.check_file(str(p)) is None


def test_cli_names_the_file_and_the_fix(tmp_path, capsys):
    (tmp_path / "codes").mkdir()
    (tmp_path / "codes" / "4-1-1.json").write_text(json.dumps(DOC, indent=2) + "\n")
    rc = ccf.main(["--root", str(tmp_path), "--files", "codes/4-1-1.json"])
    out = capsys.readouterr().out
    assert rc == 1 and "codes/4-1-1.json: indent 2" in out and "--fix --files codes/4-1-1.json" in out
    assert ccf.main(["--root", str(tmp_path), "--fix", "--files", "codes/4-1-1.json"]) == 0
    assert ccf.main(["--root", str(tmp_path), "--files", "codes/4-1-1.json"]) == 0


def test_only_changed_codes_files_are_diffed(tmp_path):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base")
    (tmp_path / "codes").mkdir()
    (tmp_path / "notes").mkdir()
    (tmp_path / "codes" / "4-1-1.json").write_text(json.dumps(DOC))
    (tmp_path / "codes" / "README.md").write_text("x\n")
    (tmp_path / "notes" / "4-1-1.md").write_text("# [[4,1,1]]\n")
    git("checkout", "-q", "-b", "pr")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "add")
    assert ccf.changed_codes("main", str(tmp_path)) == ["codes/4-1-1.json"]
    assert ccf.main(["--root", str(tmp_path), "--base", "main"]) == 1
    ccf.fix_file(str(tmp_path / "codes" / "4-1-1.json"))
    assert ccf.main(["--root", str(tmp_path), "--base", "main"]) == 0


def test_a_failed_diff_fails_closed(tmp_path):
    assert ccf.changed_codes("nonexistent-base", str(tmp_path)) is None
    assert ccf.main(["--root", str(tmp_path), "--base", "nonexistent-base"]) == 1


def _entry(n, k, d, stab=False):
    dist = {"d": d, "P": {"value": d}} if stab else {"d": d, "X": {"value": d}, "Z": {"value": d}}
    return {"schema_version": "0.3", "name": f"[[{n},{k},{d}]]", "n": n, "k": k, "distance": dist}


def test_a_file_named_for_another_distance_is_refused(tmp_path, capsys):
    (tmp_path / "codes").mkdir()
    (tmp_path / "codes" / "209-39-23.json").write_text(ccf.canonical(_entry(209, 39, 17)))
    rc = ccf.main(["--root", str(tmp_path), "--files", "codes/209-39-23.json"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "named for [[209,39,23]] but holds n=209, k=39, d=17" in out
    assert "rename the file" in out and "--fix does not rename" in out
    assert "--fix --files" not in out  # nothing here is a formatting fix


def test_matching_slugs_pass_with_suffixes_and_for_stabilizer_entries(tmp_path):
    (tmp_path / "codes").mkdir()
    (tmp_path / "codes" / "209-39-17.json").write_text(ccf.canonical(_entry(209, 39, 17)))
    (tmp_path / "codes" / "209-39-17-b.json").write_text(ccf.canonical(_entry(209, 39, 17)))
    (tmp_path / "codes" / "5-1-3.json").write_text(ccf.canonical(_entry(5, 1, 3, stab=True)))
    assert (
        ccf.main(
            ["--root", str(tmp_path), "--files", "codes/209-39-17.json", "codes/209-39-17-b.json", "codes/5-1-3.json"]
        )
        == 0
    )


def test_a_document_without_a_distance_block_is_left_to_the_schema():
    assert ccf.slug_problem("codes/4-1-1.json", DOC) is None
    assert ccf.slug_problem("codes/not-a-slug.json", _entry(4, 1, 1)) is None
