"""submit's --auto-slug and --stub-note, and submit-batch passing them (issue #7698).

Six of nine board-advancing codes in one audited batch were refused because
their (n, k, d) was taken by a different code, with a hint naming the suffix
to re-run with; the batch's other stop was the note stub's TODO lines failing
the prose pre-flight.
"""

import json
import subprocess
import sys

import qldpc

SHOR = {"X": [[0, 1, 2, 3, 4, 5], [3, 4, 5, 6, 7, 8]], "Z": [[0, 1], [1, 2], [3, 4], [4, 5], [6, 7], [7, 8]]}
ROTATED = {"X": [[0, 1, 3, 4], [4, 5, 7, 8], [1, 2], [6, 7]], "Z": [[1, 2, 4, 5], [3, 4, 6, 7], [0, 1], [7, 8]]}
THIRD = {"X": [[0, 1, 2], [3, 4, 5], [6, 7, 8]], "Z": [[0, 3], [1, 4], [2, 5]]}


def doc(checks, d=3):
    side = {"value": d, "confidence": "upper_bound", "witness": list(range(d))}
    return {
        "schema_version": "0.7",
        "name": f"[[9,1,{d}]]",
        "n": 9,
        "k": 1,
        "code_type": "CSS",
        "family": "other",
        "checks": checks,
        "distance": {"d": d, "X": dict(side), "Z": dict(side)},
        "provenance": {"authors": ["@someone"], "date": "2026-11-29", "construction": "a nine-qubit test code"},
    }


def args_for(tmp, *extra):
    return qldpc.build_parser().parse_args(["submit", "x.npz", "--authors", "@someone", "--out", str(tmp), *extra])


def test_a_distinct_code_at_a_taken_slug_takes_the_next_free_suffix_when_asked(tmp_path, capsys):
    (tmp_path / "9-1-3.json").write_text(json.dumps(doc(SHOR)), encoding="utf-8")
    res, a = {}, args_for(tmp_path, "--auto-slug")
    assert qldpc._revision_check(doc(ROTATED), {}, a, res, slug="9-1-3") == 0
    assert res["slug"] == "9-1-3-b" and a.slug == "9-1-3-b" and res["revision"]["auto_slug"] == "9-1-3-b"
    assert res["is_revision"] is False and res["is_overwrite"] is False
    assert "filing as 9-1-3-b" in capsys.readouterr().out
    (tmp_path / "9-1-3-b.json").write_text(json.dumps(doc(ROTATED)), encoding="utf-8")
    res, a = {}, args_for(tmp_path, "--auto-slug")
    assert qldpc._revision_check(doc(THIRD), {}, a, res, slug="9-1-3") == 0 and res["slug"] == "9-1-3-c"


def test_without_the_flag_the_collision_is_refused_with_the_suffix_in_the_hint(tmp_path):
    (tmp_path / "9-1-3.json").write_text(json.dumps(doc(SHOR)), encoding="utf-8")
    res, a = {}, args_for(tmp_path)
    assert qldpc._revision_check(doc(ROTATED), {}, a, res, slug="9-1-3") == 1
    assert res["error"]["stage"] == "revision" and "--slug 9-1-3-b" in res["error"]["hint"]


def test_the_same_code_is_a_revision_and_never_a_new_slug(tmp_path):
    (tmp_path / "9-1-3.json").write_text(json.dumps(doc(SHOR)), encoding="utf-8")
    res, a = {}, args_for(tmp_path, "--auto-slug")
    assert qldpc._revision_check(doc(SHOR), {}, a, res, slug="9-1-3") == 0  # the same claim, a no-op revision
    assert "auto_slug" not in res["revision"] and res["revision"]["same_code"] is True
    res, a = {}, args_for(tmp_path, "--auto-slug")
    assert qldpc._revision_check(doc(SHOR, d=4), {}, a, res, slug="9-1-3") == 1  # a higher claim is refused
    assert "auto_slug" not in res["revision"] and res["error"]["stage"] == "revision"


def test_the_generated_note_has_no_placeholders_and_passes_the_prose_check(tmp_path):
    a = args_for(tmp_path)
    report = {"computed": {"max_check_weight": 6, "weight_class": "weight-6", "locality_class": "unrestricted"}}
    generated = qldpc.note_stub(doc(SHOR), report, a, "9-1-3", placeholders=False)
    assert "TODO" not in generated and "not recorded" in generated and generated.startswith("# [[9,1,3]]")
    for heading in (
        "## Direction & hypothesis",
        "## What was searched",
        "## Evidence trail",
        "## Dead ends",
        "## Tools",
    ):
        assert heading in generated
    default = qldpc.note_stub(doc(SHOR), report, a, "9-1-3")
    assert "TODO" in default and default.count("\n## ") == generated.count("\n## ")
    note = tmp_path / "9-1-3.md"
    note.write_text(generated, encoding="utf-8")
    body = tmp_path / "body.md"
    body.write_text("A test body with no paths.\n", encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "verify/check_prose.py", "--body-file", str(body), "--files", str(note)],
        cwd=qldpc._ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_batch_passes_both_flags_unless_told_not_to_or_given_a_slug():
    p = qldpc.build_parser()
    base = ["submit-batch", "x.json", "--authors", "@someone"]
    argv = qldpc._batch_submit_argv(p.parse_args(base), "x.json")
    assert "--auto-slug" in argv and "--stub-note" in argv
    argv = qldpc._batch_submit_argv(p.parse_args([*base, "--no-auto-slug", "--no-stub-note"]), "x.json")
    assert "--auto-slug" not in argv and "--stub-note" not in argv
    import os

    fixed = p.parse_args(base)  # a manifest entry that fixes the slug is the caller's choice
    fixed.manifest_meta = {os.path.abspath("x.json"): {"slug": "9-1-3-z"}}
    argv = qldpc._batch_submit_argv(fixed, "x.json")
    assert "--auto-slug" not in argv and argv[argv.index("--slug") + 1] == "9-1-3-z" and "--stub-note" in argv
