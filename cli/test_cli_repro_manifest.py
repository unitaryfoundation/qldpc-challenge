"""`qldpc submit` writes repro/<slug>.json from a kit recipe, as research/kit/promote.py does.

A candidate staged by ``research/kit/submit.save_submission(..., spec=...)``
carries its spec in a ``<stem>.recipe.json`` sidecar. ``submit`` turns it into
the reproduction manifest with the kit's own writer, and stages it with the
entry; a candidate without one gets no manifest and nothing changes. The
board lookups are stubbed, as in cli/test_cli_batch.py.
"""

import hashlib
import json
import os
import subprocess
import sys

import pytest
import qldpc
from commands import submit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "research", "kit"))

import promote  # noqa: E402
from bb import build_bb  # noqa: E402
from submit import make_submission, save_submission  # noqa: E402  (research/kit/submit.py)

RECIPE_72 = {
    "constructor": "bb.build_bb",
    "params": {"l": 6, "m": 6, "A_terms": [[3, 0], [0, 1], [0, 2]], "B_terms": [[0, 3], [1, 0], [2, 0]]},
    "family": "bivariate-bicycle",
}
FAST = ["--quick", "--trials", "300", "--family", "bivariate-bicycle", "--model", "Beam 1.0"]


@pytest.fixture(autouse=True)
def _no_board(monkeypatch):
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda: [])
    monkeypatch.setattr(qldpc, "_board_identities", lambda: ([], lambda rep: (set(), set())))
    monkeypatch.setattr(submit, "live_board", lambda root=None: None)  # no network
    monkeypatch.setattr(qldpc, "_batch_index", lambda args: [])


def _candidate(tmp_path, spec=RECIPE_72, name="72-12-6.json"):
    """Stage the [[72,12,6]] bivariate bicycle code the way the kit does, with ``spec`` as its recipe."""
    HX, HZ = build_bb(6, 6, [(3, 0), (0, 1), (0, 2)], [(0, 3), (1, 0), (2, 0)])
    doc = make_submission(
        HX, HZ, name="[[72,12,6]] test", authors=["@me"], construction="Bivariate bicycle on Z_6 x Z_6.", trials=500
    )
    path = str(tmp_path / "staged" / name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    assert save_submission(doc, path, spec=spec) == []
    return path


def _record(capsys):
    out = capsys.readouterr().out
    return json.loads(out)


def _submit(cand, out, *extra):
    return qldpc.main(["submit", cand, "--authors", "@me", "--out", str(out), "--json", "--no-circuit", *FAST, *extra])


def test_a_recipe_becomes_a_manifest_that_reproduce_rebuilds(tmp_path, capsys, monkeypatch):
    cand = _candidate(tmp_path)
    assert os.path.exists(cand[: -len(".json")] + ".recipe.json")
    codes = tmp_path / "tree" / "codes"
    rc = _submit(cand, codes)
    rec = _record(capsys)
    assert rc == 0, rec
    manifest_path = tmp_path / "tree" / "repro" / "72-12-6.json"
    assert rec["repro_path"] == str(manifest_path) and rec["repro"]["written"] is True
    assert rec["repro"]["construction"] == "applicable" and "problems" not in rec["repro"]
    assert str(manifest_path) in " ".join(rec["next_steps"])  # the git add it prints stages the manifest
    assert promote.validate_repro_manifest(str(manifest_path)) == []
    manifest = json.loads(manifest_path.read_text())
    assert manifest["artifact_sha256"] == hashlib.sha256((codes / "72-12-6.json").read_bytes()).hexdigest()
    assert manifest["stages"]["construction"]["args"][:2] == ["--constructor", "bb.build_bb"]
    assert manifest["spec_context"] == {"family": "bivariate-bicycle"}  # the kit's own format, not a copy of it
    body = open(rec["body_file"], encoding="utf-8").read()
    assert "Reproduction manifest: `" in body and "./qldpc reproduce 72-12-6 --construction" in body
    # the note submit generates names the manifest, which check_notes.py counts as a way to rebuild the code
    import check_notes

    entry = json.loads((codes / "72-12-6.json").read_text())
    args = qldpc.build_parser().parse_args(["submit", cand, "--authors", "@me"])
    report = {"computed": {"max_check_weight": 6, "weight_class": "weight-6", "locality_class": "unrestricted"}}
    note = qldpc.note_stub(entry, report, args, "72-12-6", placeholders=False, repro_manifest=rec["repro"])
    assert "`repro/72-12-6.json` records the recipe" in note and "No committed script rebuilds" not in note
    assert not any("rebuild" in what for what, _ in check_notes.shortfalls(note, "72-12-6"))
    plain = qldpc.note_stub(entry, report, args, "72-12-6", placeholders=False)
    assert "No committed script rebuilds" in plain

    # `./qldpc reproduce --construction`'s construction stage, on that tree, rebuilds the same code
    tree = tmp_path / "tree"
    for rel in ("research", "verify"):
        (tree / rel).symlink_to(os.path.join(ROOT, rel))
    monkeypatch.setattr(qldpc, "_repro_root", lambda: str(tree))
    assert qldpc._repro_manifest("72-12-6") == manifest
    entry = json.loads((codes / "72-12-6.json").read_text())
    stage = qldpc._repro_construction(entry, "72-12-6", qldpc._stage_decl(manifest, "construction"))
    assert stage["status"] == qldpc.ST_RECONSTRUCTED, stage


def test_without_a_recipe_no_manifest_is_written(tmp_path, capsys):
    cand = _candidate(tmp_path, spec=None)
    codes = tmp_path / "tree" / "codes"
    rc = _submit(cand, codes)
    rec = _record(capsys)
    assert rc == 0, rec
    assert rec["repro_path"] is None and "repro" not in rec
    assert not (tmp_path / "tree" / "repro").exists()
    assert "Reproduction manifest" not in open(rec["body_file"], encoding="utf-8").read()


def test_a_recipe_that_builds_another_code_writes_no_manifest_and_says_why(tmp_path, capsys):
    wrong = {**RECIPE_72, "params": {**RECIPE_72["params"], "B_terms": [[0, 1], [1, 0], [2, 0]]}}
    cand = _candidate(tmp_path, spec=wrong)
    codes = tmp_path / "tree" / "codes"
    rc = _submit(cand, codes)
    rec = _record(capsys)
    assert rc == 0, rec  # the entry is filed as one with no recipe is
    assert rec["repro_path"] is None and rec["repro"]["written"] is False
    assert any("does not round-trip" in p or "rebuilt a different code" in p for p in rec["repro"]["problems"])
    assert not (tmp_path / "tree" / "repro").exists()


def test_a_dry_run_says_it_would_write_the_manifest(tmp_path, capsys):
    cand = _candidate(tmp_path)
    rc = _submit(cand, tmp_path / "tree" / "codes", "--dry-run")
    rec = _record(capsys)
    assert rc == 0 and rec["would_write_repro"] == str(tmp_path / "tree" / "repro" / "72-12-6.json")
    assert not (tmp_path / "tree" / "repro").exists()


def test_open_pr_stages_the_manifest_with_the_entry(tmp_path, monkeypatch):
    ran = []

    def fake_run(cmd, **kw):
        ran.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/o/r/pull/1\n", stderr="")

    monkeypatch.setattr(submit.subprocess, "run", fake_run)
    code, repro = str(tmp_path / "codes" / "72-12-6.json"), str(tmp_path / "repro" / "72-12-6.json")
    assert qldpc.open_pr("72-12-6", code, root=str(tmp_path), res={}, repro_path=repro) == 0
    add = next(c for c in ran if c[:2] == ["git", "add"])
    assert add == ["git", "add", code, repro]


def test_the_batch_write_path_carries_the_recipe_beside_its_draft(tmp_path):
    cand = _candidate(tmp_path)
    args = qldpc.build_parser().parse_args(["submit-batch", cand, "--authors", "@me"])
    argv, draft = qldpc._batch_write_argv(args, cand, json.load(open(cand)))
    side = draft[: -len(".json")] + ".recipe.json"
    assert argv[1] == draft and promote.read_recipe(draft) == RECIPE_72
    qldpc._batch_remove_draft(draft)
    assert not os.path.exists(draft) and not os.path.exists(side)
    plain = _candidate(tmp_path, spec=None, name="plain.json")
    argv, draft = qldpc._batch_write_argv(args, plain, json.load(open(plain)))
    assert promote.read_recipe(draft) is None
    qldpc._batch_remove_draft(draft)


def test_a_one_code_pr_with_its_manifest_passes_the_scope_check(tmp_path, capsys):
    cand = _candidate(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*a):
        subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (repo / "README.md").write_text("base\n")
    git("add", ".")
    git("commit", "-qm", "base")
    git("checkout", "-qb", "submit-72-12-6")
    assert _submit(cand, repo / "codes") == 0
    rec = _record(capsys)
    (repo / "notes").mkdir()
    (repo / "notes" / "72-12-6.md").write_text("# [[72,12,6]] test\n")
    git("add", "codes", "notes", "repro")
    git("commit", "-qm", "Add [[72,12,6]]")
    assert rec["repro_path"] == str(repo / "repro" / "72-12-6.json")
    done = subprocess.run(
        [
            sys.executable,
            os.path.join(ROOT, "verify", "check_submission_scope.py"),
            "--root",
            str(repo),
            "--base",
            "main",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    # and a manifest for some other entry is still refused
    (repo / "repro" / "7-1-3.json").write_text("{}\n")
    git("add", "repro")
    git("commit", "-qm", "stray")
    done = subprocess.run(
        [
            sys.executable,
            os.path.join(ROOT, "verify", "check_submission_scope.py"),
            "--root",
            str(repo),
            "--base",
            "main",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1 and "repro/7-1-3.json" in done.stdout
