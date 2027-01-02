"""`qldpc submit-batch` (issue #7449): dedup, gate, and file a batch, one PR per code.

The batch runs each survivor through `submit` with the shared flags, so these
tests exercise the real code tier search at a small budget on the board's own
small entries, and stub the board lookups and the PR opener, which are the
two things a test must not do for real: load the whole board, or push.
"""

import json
import os

import numpy as np
import pytest
import qldpc
from commands import submit
from qldpc_verify import _matrix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAST = ["--trials", "300", "--fast-trials", "0", "--family", "other"]


def _draft(tmp, slug, name=None, d=None, layout=True):
    """Write a .json candidate from a board entry: its checks, its declared distance (or ``d``), and its layout."""
    doc = json.load(open(os.path.join(ROOT, "codes", f"{slug}.json")))
    if d is not None:
        doc["distance"]["d"] = d
    if not layout:
        doc.pop("locality", None)
    path = tmp / f"{name or slug}.json"
    path.write_text(json.dumps(doc))
    return str(path)


def _npz(tmp, slug, name=None, perm=None):
    doc = json.load(open(os.path.join(ROOT, "codes", f"{slug}.json")))
    n = doc["n"]
    hx, hz = _matrix(doc["checks"]["X"], n), _matrix(doc["checks"]["Z"], n)
    if perm is not None:
        hx, hz = hx[:, perm], hz[:, perm]
    path = tmp / f"{name or slug}.npz"
    np.savez(path, hx=hx, hz=hz)
    return str(path)


@pytest.fixture(autouse=True)
def _no_board(monkeypatch):
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda: [])
    monkeypatch.setattr(qldpc, "_board_identities", lambda: ([], lambda rep: (set(), set())))
    monkeypatch.setattr(submit, "live_board", lambda root=None: None)  # no network
    monkeypatch.setattr(qldpc, "_batch_index", lambda args: [])


def _record(capsys):
    captured = capsys.readouterr()
    assert captured.out.strip().startswith("{") and captured.out.count("\n{") == 0
    return json.loads(captured.out), captured.err


def _by_path(record):
    return {os.path.basename(row["path"]): row for row in record["candidates"]}


def test_batch_dedups_inside_the_batch_and_writes_the_rest(tmp_path, capsys):
    a = _npz(tmp_path, "12-4-2")
    same = _npz(tmp_path, "12-4-2", name="copy")
    rng = np.random.default_rng(7)
    permuted = _npz(tmp_path, "12-4-2", name="permuted", perm=rng.permutation(12))
    other = _npz(tmp_path, "7-1-3")
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        [
            "submit-batch",
            "--model",
            "Beam 1.0",
            a,
            same,
            permuted,
            other,
            "--authors",
            "@me",
            "--out",
            out,
            "--json",
            *FAST,
        ]
    )
    record, err = _record(capsys)
    rows = _by_path(record)
    assert rows["copy.npz"]["status"] == "duplicate" and rows["copy.npz"]["duplicate_of"]["kind"] == "exact"
    assert rows["permuted.npz"]["status"] == "duplicate" and rows["permuted.npz"]["duplicate_of"]["kind"] == "wl"
    assert rows["permuted.npz"]["duplicate_of"]["audit"] == "equivalent"  # the audit exhibited the permutation
    assert rows["copy.npz"]["duplicate_of"]["path"] == a
    assert rows["12-4-2.npz"]["status"] == "written" and rows["12-4-2.npz"]["slug"] == "12-4-2"
    assert rows["7-1-3.npz"]["status"] == "written" and (rows["7-1-3.npz"]["n"], rows["7-1-3.npz"]["k"]) == (7, 1)
    assert rows["12-4-2.npz"]["w"] == 6 and rows["12-4-2.npz"]["next_steps"]
    assert record["counts"] == {"duplicate": 2, "written": 2}
    assert rc == 0 and record["ok"] and record["stage"] == "done" and not record["stopped_early"]
    assert sorted(os.listdir(out)) == ["12-4-2.json", "7-1-3.json"]
    assert "verifying" in err  # every step's prose went to stderr


def test_keep_wl_matches_files_the_probable_permutation(tmp_path, capsys):
    a = _npz(tmp_path, "12-4-2")
    permuted = _npz(tmp_path, "12-4-2", name="permuted", perm=np.random.default_rng(3).permutation(12))
    out = str(tmp_path / "codes")
    # a dry run: with files written, the second would meet submit's own
    # revision check on codes/12-4-2.json first (the same slug, another code)
    argv = [
        "submit-batch",
        "--model",
        "Beam 1.0",
        a,
        permuted,
        "--authors",
        "@me",
        "--out",
        out,
        "--json",
        "--keep-wl-matches",
        "--dry-run",
    ]
    rc = qldpc.main(argv + FAST)
    record, _ = _record(capsys)
    rows = _by_path(record)
    # gated like any other candidate, then dropped: the same (n, k, d, w) as the first
    assert rows["12-4-2.npz"]["status"] == "dry-run"
    assert rows["permuted.npz"]["status"] == "parameter-tie"
    assert rows["permuted.npz"]["duplicate_of"] == {
        "path": a,
        "kind": "parameters",
        "axes": [12, 4, 2, 6],
        "cell": ["weight-6", "unrestricted"],
    }
    assert rc == 0 and record["counts"] == {"dry-run": 1, "parameter-tie": 1}


def test_dry_run_gates_everything_and_writes_nothing(tmp_path, capsys):
    a = _npz(tmp_path, "12-4-2")
    b = _npz(tmp_path, "7-1-3")
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        ["submit-batch", "--model", "Beam 1.0", a, b, "--authors", "@me", "--out", out, "--json", "--dry-run", *FAST]
    )
    record, _ = _record(capsys)
    assert rc == 0 and record["counts"] == {"dry-run": 2}
    assert all(row["submit"]["would_write"] for row in record["candidates"])
    assert not os.path.exists(out)


def test_a_bad_file_is_one_error_row_and_the_batch_goes_on(tmp_path, capsys):
    bad = tmp_path / "bad.npz"
    bad.write_bytes(b"not an npz")
    a = _npz(tmp_path, "12-4-2")
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        ["submit-batch", "--model", "Beam 1.0", str(bad), a, "--authors", "@me", "--out", out, "--json", *FAST]
    )
    record, _ = _record(capsys)
    rows = _by_path(record)
    assert rows["bad.npz"]["status"] == "error" and rows["bad.npz"]["error"]["stage"] == "load"
    assert rows["12-4-2.npz"]["status"] == "written"
    assert rc == 1 and not record["ok"] and record["error"]["stage"] == "submit"


def test_a_directory_and_a_glob_are_expanded_and_verdict_files_skipped(tmp_path, capsys):
    d = tmp_path / "run"
    d.mkdir()
    _npz(d, "12-4-2")
    (d / "12-4-2.verdict.json").write_text("{}")
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        ["submit-batch", "--model", "Beam 1.0", str(d), "--authors", "@me", "--out", out, "--json", "--dry-run", *FAST]
    )
    record, _ = _record(capsys)
    assert rc == 0 and [os.path.basename(r["path"]) for r in record["candidates"]] == ["12-4-2.npz"]


def test_no_candidates_is_a_usage_error_record(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    rc = qldpc.main(["submit-batch", "--model", "Beam 1.0", str(empty), "--authors", "@me", "--json"])
    record, _ = _record(capsys)
    assert rc == 2 and record["error"]["class"] == "usage" and "no candidate files" in record["error"]["message"]


def test_a_code_main_took_during_the_batch_is_dropped_and_the_rest_are_filed(tmp_path, capsys, monkeypatch):
    def fake_open_pr(slug, out, *args, res=None, **kw):
        if slug == "12-4-2":
            res["error"] = {"stage": "frontier", "message": "on main now, its point is held"}
            return 1
        res["pr_url"] = "https://github.com/o/r/pull/1"
        return 0

    monkeypatch.setattr(submit, "note_problem", lambda args: "")  # its own tests cover it
    monkeypatch.setattr(qldpc, "open_pr", fake_open_pr)
    a, b, out = _npz(tmp_path, "12-4-2"), _npz(tmp_path, "7-1-3"), str(tmp_path / "codes")
    qldpc.main(
        ["submit-batch", "--model", "Beam 1.0", a, b, "--authors", "@me", "--out", out, "--json", "--open-pr", *FAST]
    )
    record, _ = _record(capsys)
    rows = _by_path(record)
    assert rows["12-4-2.npz"]["status"] == "refused" and rows["7-1-3.npz"]["status"] == "filed"
    assert os.listdir(out) == ["7-1-3.json"] and not record["stopped_early"]


def test_a_candidate_without_a_note_is_refused_before_its_gate(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(qldpc, "open_pr", lambda *a, **k: pytest.fail("a pull request was opened"))
    monkeypatch.setattr(qldpc, "build_submission", lambda *a, **k: pytest.fail("a search was spent"))
    out = str(tmp_path / "codes")
    argv = ["submit-batch", "--model", "Beam 1.0", _npz(tmp_path, "7-1-3"), "--authors", "@me", "--out", out, *FAST]
    assert qldpc.main([*argv, "--json", "--open-pr"]) == 1
    row = _by_path(_record(capsys)[0])["7-1-3.npz"]
    assert row["status"] == "refused" and row["error"]["stage"] == "note"


def test_one_candidates_note_does_not_stand_for_the_next(tmp_path, capsys, monkeypatch):
    filed = []

    def fake_open_pr(slug, out, *args, res=None, **kw):
        filed.append(slug)
        res["pr_url"] = "https://github.com/o/r/pull/1"
        return 0

    monkeypatch.setattr(qldpc, "open_pr", fake_open_pr)
    a, b = _npz(tmp_path, "12-4-2"), _npz(tmp_path, "7-1-3")
    notes = tmp_path / "written"
    notes.mkdir()
    (notes / "12-4-2.md").write_text("A written note.\n", encoding="utf-8")  # only the first has one
    out = str(tmp_path / "codes")
    argv = ["submit-batch", "--model", "Beam 1.0", a, b, "--authors", "@me", "--out", out, "--json", *FAST]
    qldpc.main([*argv, "--note-dir", str(notes), "--open-pr"])
    rows = _by_path(_record(capsys)[0])
    assert rows["7-1-3.npz"]["status"] == "refused" and rows["7-1-3.npz"]["error"]["stage"] == "note"
    assert rows["12-4-2.npz"]["status"] != "refused" and "7-1-3" not in filed


def test_open_pr_files_each_code_from_the_base_ref_and_stops_on_a_failure(tmp_path, capsys, monkeypatch):
    calls = []

    def fake_open_pr(slug, out, note_out=None, title=None, body_file=None, *, res=None, **kw):
        calls.append({"slug": slug, "out": out, "base_ref": kw.get("base_ref"), "pr_author": kw.get("pr_author")})
        if len(calls) == 2:
            res["error"] = {"stage": "open-pr", "command": "git push", "returncode": 1, "message": "no remote"}
            return 1
        res["pr_url"] = f"https://github.com/o/r/pull/{len(calls)}"
        res["pr_number"] = len(calls)
        return 0

    monkeypatch.setattr(submit, "note_problem", lambda args: "")  # its own tests cover it
    monkeypatch.setattr(qldpc, "open_pr", fake_open_pr)
    a = _npz(tmp_path, "12-4-2")
    b = _npz(tmp_path, "7-1-3")
    c = _npz(tmp_path, "15-7-3")
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        ["submit-batch", "--model", "Beam 1.0", a, b, c, "--authors", "@me", "--out", out, "--json", "--open-pr", *FAST]
    )
    record, _ = _record(capsys)
    rows = _by_path(record)
    assert rows["12-4-2.npz"]["status"] == "filed" and rows["12-4-2.npz"]["pr_url"].endswith("/pull/1")
    assert rows["7-1-3.npz"]["status"] == "error" and rows["7-1-3.npz"]["unfiled_files"] == [
        os.path.join(out, "7-1-3.json")
    ]
    # the batch gated and wrote every code before filing any, so the row after the failure is unfiled
    assert rows["15-7-3.npz"]["status"] == "unfiled"
    assert rows["15-7-3.npz"]["unfiled_files"] == [os.path.join(out, "15-7-3.json")]
    assert record["stopped_early"] and rc == 1 and record["error"]["stage"] == "open-pr"
    assert record["error"]["unfiled_files"] == [os.path.join(out, "7-1-3.json"), os.path.join(out, "15-7-3.json")]
    assert sorted(os.listdir(out)) == ["12-4-2.json", "15-7-3.json", "7-1-3.json"]
    assert record["filed"] == ["https://github.com/o/r/pull/1"]
    assert [c["base_ref"] for c in calls] == ["origin/main", "origin/main"]  # the default, per code
    assert all(c["pr_author"] == "me" for c in calls)


def test_submit_argv_carries_the_shared_flags_and_a_note_from_the_note_dir(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "cand.md").write_text("# [[12,4,2]] note\n")
    args = qldpc.build_parser().parse_args(
        [
            "submit-batch",
            str(tmp_path / "cand.npz"),
            "--authors",
            "@me",
            "--model",
            "Claude Opus 4.8",
            "--family",
            "bivariate-bicycle",
            "--note-dir",
            str(notes),
            "--circuit",
            "--base-ref",
            "",
        ]
    )
    argv = qldpc._batch_submit_argv(args, str(tmp_path / "cand.npz"))
    assert argv[:2] == ["submit", str(tmp_path / "cand.npz")]
    assert "--no-circuit" not in argv and "--base-ref" not in argv
    assert argv[argv.index("--model") + 1] == "Claude Opus 4.8"
    assert argv[argv.index("--family") + 1] == "bivariate-bicycle"
    assert argv[argv.index("--note-file") + 1] == str(notes / "cand.md")
    assert "--allow-non-frontier" not in argv and "--json" in argv
    assert "--no-deep" not in argv and "--min-fast-trials" not in argv
    default = qldpc.build_parser().parse_args(["submit-batch", "x.npz", "--authors", "@me"])
    argv = qldpc._batch_submit_argv(default, "x.npz")
    assert "--no-circuit" in argv and argv[argv.index("--base-ref") + 1] == "origin/main"
    assert argv[argv.index("--fast-trials") + 1] == "2000000"  # submit's own depth, not a shallow default
    # --no-deep and its floor travel to every candidate's submit (issue #7570)
    deep = qldpc.build_parser().parse_args(
        ["submit-batch", "x.json", "--authors", "@me", "--no-deep", "--min-fast-trials", "500000"]
    )
    argv = qldpc._batch_submit_argv(deep, "x.json")
    assert "--no-deep" in argv and argv[argv.index("--min-fast-trials") + 1] == "500000"


def test_the_top_level_help_lists_submit_batch_as_a_json_subcommand(capsys):
    with pytest.raises(SystemExit):
        qldpc.main(["--help"])
    out = capsys.readouterr().out
    assert "submit-batch" in out


def test_shared_flags_are_validated_before_any_candidate_work(tmp_path, capsys):
    a = _npz(tmp_path, "12-4-2")
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        ["submit-batch", a, "--authors", "@me", "--out", out, "--json", *FAST, "--family", "check-deletion"]
    )
    record, _ = _record(capsys)
    assert rc == 2 and record["error"]["class"] == "usage"
    # a retired tag (issue #7959); pair-partition-cpm, once the example here, is in the vocabulary now
    assert "check-deletion" in record["error"]["message"] and "pair-partition-cpm" in record["error"]["message"]
    assert not os.path.exists(out)  # nothing was searched or written
    for flags, needle in (
        (["--model", "Claude"], "names no version"),
        (["--model", "human"], "a batch files codes a search produced"),
        (["--harness", "  "], "blank"),
    ):
        rc = qldpc.main(
            ["submit-batch", a, "--authors", "@me", "--out", out, "--json", "--model", "Beam 1.0", *flags, *FAST]
        )
        record, _ = _record(capsys)
        assert rc == 2 and needle in record["error"]["message"], flags
    assert (
        qldpc.validate_batch_flags(
            qldpc.build_parser().parse_args(
                ["submit-batch", a, "--authors", "@me", "--model", "Beam 1.0, GLM-5.3-Flash", "--harness", "OpenCode"]
            )
        )
        is None
    )


def test_a_filing_batch_without_a_model_is_refused_before_any_search(tmp_path, capsys):
    a = _npz(tmp_path, "12-4-2")
    out = str(tmp_path / "codes")
    rc = qldpc.main(["submit-batch", a, "--authors", "@me", "--out", out, "--json", *FAST])
    record, _ = _record(capsys)
    assert rc == 2 and record["error"]["class"] == "usage"
    assert "--model is required" in record["error"]["message"]
    assert not os.path.exists(out)  # nothing was searched or written


def test_a_dry_run_batch_does_not_need_the_model(tmp_path, capsys):
    a = _npz(tmp_path, "12-4-2")
    out = str(tmp_path / "codes")
    rc = qldpc.main(["submit-batch", a, "--authors", "@me", "--out", out, "--json", "--dry-run", *FAST])
    record, _ = _record(capsys)
    assert rc == 0 and record["candidates"][0]["status"] == "dry-run"
    assert "--model is required" not in record.get("error", {}).get("message", "")


def test_a_manifest_may_carry_the_model_per_candidate(tmp_path, capsys):
    a = _npz(tmp_path, "12-4-2")
    out = str(tmp_path / "codes")
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([{"path": a, "model": "Beam 1.0"}]))
    qldpc.main(["submit-batch", "--manifest", str(manifest), "--authors", "@me", "--out", out, "--json", *FAST])
    record, _ = _record(capsys)
    # accepted past the flag checks (the candidate itself files or drops on its own merits)
    assert "--model is required" not in record.get("error", {}).get("message", "")
    rows = record["candidates"]
    assert rows and all(row["status"] in ("filed", "written", "dry-run", "error") for row in rows)
    filed = [row for row in rows if row["status"] in ("filed", "written")]
    if filed:
        doc = json.load(open(os.path.join(out, f"{filed[0]['slug']}.json")))
        assert doc["provenance"]["model"] == "Beam 1.0"


def test_a_manifest_candidate_without_a_model_is_refused_by_its_path(tmp_path, capsys):
    a = _npz(tmp_path, "12-4-2")
    out = str(tmp_path / "codes")
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([{"path": a, "note_file": "x.md"}]))
    rc = qldpc.main(["submit-batch", "--manifest", str(manifest), "--authors", "@me", "--out", out, "--json", *FAST])
    record, _ = _record(capsys)
    assert rc == 2 and record["error"]["class"] == "usage"
    assert "--model is required" in record["error"]["message"] and a in record["error"]["message"]


def test_commands_in_messages_are_shell_quoted():
    assert (
        qldpc.shell_words(["./qldpc", "submit", "a b.npz", "--model", "Beam 1.0"])
        == "./qldpc submit 'a b.npz' --model 'Beam 1.0'"
    )
    args = qldpc.build_parser().parse_args(["submit-batch", "x y.npz", "--authors", "@me", "--model", "Beam 1.0"])
    argv = qldpc._batch_submit_argv(args, "x y.npz")
    assert "'x y.npz'" in qldpc.shell_words(argv) and "'Beam 1.0'" in qldpc.shell_words(argv)


# issue #7564: what the batch files is board-advancing, of distance at least 2, and distinct in point and cell


def test_a_declared_d_1_placeholder_is_dropped_before_its_search(tmp_path, capsys):
    placeholder = _draft(tmp_path, "12-4-2", name="placeholder", d=1)
    other = _npz(tmp_path, "7-1-3")
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        ["submit-batch", "--model", "Beam 1.0", placeholder, other, "--authors", "@me", "--out", out, "--json", *FAST]
    )
    record, _ = _record(capsys)
    rows = _by_path(record)
    assert rows["placeholder.json"]["status"] == "placeholder" and "submit" not in rows["placeholder.json"]
    assert "declared distance 1" in rows["placeholder.json"]["detail"]
    assert rows["placeholder.json"]["claimed"] == {"k": 4, "d": 1, "w": 6}  # k and w from the matrices
    assert rows["7-1-3.npz"]["status"] == "written"
    assert rc == 0 and record["ok"] and record["counts"] == {"placeholder": 1, "written": 1}
    assert os.listdir(out) == ["7-1-3.json"]


@pytest.mark.fullboard
def test_a_declared_point_the_board_dominates_is_refused_before_its_search(tmp_path, capsys, monkeypatch):
    better = {"slug": "10-4-2", "n": 10, "k": 4, "d": 2, "w": 5, "code_type": "CSS"}
    better.update(weight_class="weight-6", locality_class="unrestricted")
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda: [better])
    bare = _draft(tmp_path, "12-4-2", name="bare", layout=False)  # declares [[12,4,2]] w=6, no coordinates
    out = str(tmp_path / "codes")
    rc = qldpc.main(["submit-batch", "--model", "Beam 1.0", bare, "--authors", "@me", "--out", out, "--json", *FAST])
    record, err = _record(capsys)
    row = record["candidates"][0]
    assert row["status"] == "refused" and row["error"]["stage"] == "frontier"
    assert "10-4-2" in row["error"]["message"] and "declared distance 2" in row["error"]["message"]
    assert row["novelty"]["decided_at"] == "declared distance" and "submit" not in row
    assert "verifying" not in err and rc == 1 and not os.path.exists(out)  # no search was spent
    # there is no opt-in: the same dominated candidate stays refused, and no flag is accepted
    with pytest.raises(SystemExit):
        qldpc.main(
            ["submit-batch", "--model", "Beam 1.0", bare, "--authors", "@me", "--out", out, "--allow-non-frontier"]
        )
    # a candidate that brings coordinates waits for the verifier's layout: in its own (local) cell the
    # unrestricted [[10,4,2]] is no rival, so it is board-advancing and the pre-screen must not refuse it
    laid_out = _draft(tmp_path, "12-4-2", name="laid-out")
    rc = qldpc.main(
        [
            "submit-batch",
            "--model",
            "Beam 1.0",
            laid_out,
            "--authors",
            "@me",
            "--out",
            str(tmp_path / "c2"),
            "--json",
            *FAST,
        ]
    )
    record, _ = _record(capsys)
    row = record["candidates"][0]
    assert rc == 0 and row["status"] == "written" and row["cell"][1].startswith("local-2d")
    assert row["submit"]["novelty"]["board_advancing"]


def test_a_candidate_another_candidate_of_the_batch_dominates_is_dropped_after_the_gate(tmp_path, capsys):
    worse = _npz(tmp_path, "12-4-2")  # [[12,4,2]] w=6, gated first
    better = _npz(tmp_path, "10-4-2")  # [[10,4,2]] w=5 dominates it in the same cell
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        ["submit-batch", "--model", "Beam 1.0", worse, better, "--authors", "@me", "--out", out, "--json", *FAST]
    )
    record, _ = _record(capsys)
    rows = _by_path(record)
    assert rows["12-4-2.npz"]["status"] == "dominated"
    assert rows["12-4-2.npz"]["dominated_by"] == [{"path": better, "entry": "[[10,4,2]] w=5 10-4-2.json"}]
    assert rows["12-4-2.npz"]["removed"] == [os.path.join(out, "12-4-2.json")]
    assert rows["10-4-2.npz"]["status"] == "written"
    assert rc == 0 and record["ok"] and record["counts"] == {"dominated": 1, "written": 1}
    assert os.listdir(out) == ["10-4-2.json"]


def test_the_same_point_in_a_tighter_cell_is_not_a_parameter_tie(tmp_path, capsys):
    laid_out = _draft(tmp_path, "12-4-2", name="laid-out")  # local-2d cell
    permuted = _npz(tmp_path, "12-4-2", name="permuted", perm=np.random.default_rng(3).permutation(12))
    out = str(tmp_path / "codes")
    argv = [
        "submit-batch",
        "--model",
        "Beam 1.0",
        laid_out,
        permuted,
        "--authors",
        "@me",
        "--out",
        out,
        "--json",
        "--keep-wl-matches",
    ]
    rc = qldpc.main(argv + ["--dry-run", *FAST])
    record, _ = _record(capsys)
    rows = _by_path(record)
    # the same (12, 4, 2, 6), one in a local cell and one unrestricted: two frontier points, so the
    # second is stopped by the slug it shares, not dropped as a tie of the first
    assert rows["laid-out.json"]["status"] == "dry-run" and rows["laid-out.json"]["cell"][1].startswith("local-2d")
    assert rows["permuted.npz"]["cell"] == ["weight-6", "unrestricted"]
    assert rows["permuted.npz"]["status"] == "error" and rows["permuted.npz"]["error"]["stage"] == "slug"
    assert rc == 1
    cell = {"n": 12, "k": 4, "d": 2, "w": 6, "code_type": "CSS", "cell": ["weight-6", "local-2d-single"]}
    assert qldpc._batch_point(cell) != qldpc._batch_point({**cell, "cell": ["weight-6", "unrestricted"]})
    assert qldpc._batch_point(cell) == qldpc._batch_point({**cell, "slug": "other"})


def test_a_code_the_gate_finds_to_have_distance_1_is_dropped_as_a_placeholder(tmp_path, capsys):
    # X on qubit 3 commutes with the lone Z check and is no stabilizer: a weight-1 logical
    path = tmp_path / "trivial.npz"
    np.savez(path, hx=np.array([[1, 1, 1, 1]], dtype=np.int8), hz=np.array([[1, 1, 0, 0]], dtype=np.int8))
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        ["submit-batch", "--model", "Beam 1.0", str(path), "--authors", "@me", "--out", out, "--json", *FAST]
    )
    record, _ = _record(capsys)
    row = record["candidates"][0]
    assert row["status"] == "placeholder" and row["d"] == 1 and "earned distance 1" in row["detail"]
    assert rc == 0 and not os.listdir(out) if os.path.exists(out) else True


def test_open_pr_is_called_with_each_candidates_own_slug(tmp_path, capsys, monkeypatch):
    slugs = []

    def fake_open_pr(slug, out, note_out=None, title=None, body_file=None, *, res=None, **kw):
        slugs.append(slug)
        res["pr_url"] = f"https://github.com/o/r/pull/{len(slugs)}"
        return 0

    monkeypatch.setattr(submit, "note_problem", lambda args: "")  # its own tests cover it
    monkeypatch.setattr(qldpc, "open_pr", fake_open_pr)
    a, b = _npz(tmp_path, "12-4-2"), _npz(tmp_path, "7-1-3")
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        ["submit-batch", "--model", "Beam 1.0", a, b, "--authors", "@me", "--out", out, "--json", "--open-pr", *FAST]
    )
    record, _ = _record(capsys)
    assert rc == 0 and slugs == [r["slug"] for r in record["candidates"]] and len(set(slugs)) == 2


# --- issue #7557: the kit's sidecar files are not candidates ------------------------------------------


def test_recipe_and_other_sidecars_are_skipped_from_a_directory_a_glob_and_the_argument_list(tmp_path, capsys):
    d = tmp_path / "run"
    d.mkdir()
    _draft(d, "12-4-2", layout=False)
    for suffix in qldpc.SIDECAR_SUFFIXES:
        (d / f"12-4-2{suffix}").write_text('{"spec": {}}')
    out = str(tmp_path / "codes")
    for items in ([str(d)], [str(d / "*.json")], [str(d / "12-4-2.json"), str(d / "12-4-2.recipe.json")]):
        rc = qldpc.main(
            [
                "submit-batch",
                "--model",
                "Beam 1.0",
                *items,
                "--authors",
                "@me",
                "--out",
                out,
                "--json",
                "--dry-run",
                *FAST,
            ]
        )
        record, _ = _record(capsys)
        assert rc == 0, record
        assert [os.path.basename(r["path"]) for r in record["candidates"]] == ["12-4-2.json"]
        assert all("sidecar" in s["reason"] for s in record["skipped"])
    assert {os.path.basename(s["path"]) for s in record["skipped"]} == {"12-4-2.recipe.json"}


def test_a_json_that_is_not_a_candidate_is_a_clear_load_error_not_a_key_error(tmp_path, capsys):
    stray = tmp_path / "stray.json"
    stray.write_text('{"constructor": "bb", "params": {}}')
    rc = qldpc.main(
        ["submit-batch", "--model", "Beam 1.0", str(stray), "--authors", "@me", "--out", str(tmp_path / "c"), "--json"]
    )
    record, _ = _record(capsys)
    err = record["candidates"][0]["error"]
    assert rc == 1 and err["stage"] == "load" and "not a candidate document" in err["message"]
    assert "KeyError" not in err["message"]


# --- issue #7571: a candidate manifest ---------------------------------------------------------------


def test_a_manifest_lists_candidates_with_per_candidate_metadata(tmp_path, capsys, monkeypatch):
    run = tmp_path / "run"
    run.mkdir()
    _npz(run, "12-4-2")
    _npz(run, "7-1-3")
    (run / "steane.md").write_text("# [[7,1,3]] note\n")
    manifest = run / "batch.json"
    manifest.write_text(
        json.dumps(
            {
                "defaults": {"construction": "shared construction"},
                "candidates": ["12-4-2.npz", {"path": "7-1-3.npz", "note_file": "steane.md", "family": "other"}],
            }
        )
    )
    seen = {}
    real = qldpc._batch_run_submit

    def spy(args, row):
        seen[os.path.basename(row["path"])] = qldpc._batch_submit_argv(args, row["path"])
        return real(args, row)

    monkeypatch.setattr(qldpc, "_batch_run_submit", spy)
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        [
            "submit-batch",
            "--model",
            "Beam 1.0",
            "--manifest",
            str(manifest),
            "--authors",
            "@me",
            "--out",
            out,
            "--json",
            "--dry-run",
            *FAST,
        ]
    )
    record, _ = _record(capsys)
    assert rc == 0, record
    assert [os.path.basename(r["path"]) for r in record["candidates"]] == ["12-4-2.npz", "7-1-3.npz"]
    a, b = seen["12-4-2.npz"], seen["7-1-3.npz"]
    assert a[a.index("--construction") + 1] == "shared construction" and "--note-file" not in a
    assert b[b.index("--note-file") + 1] == str(run / "steane.md")
    assert b[b.index("--family") + 1] == "other"
    assert _by_path(record)["7-1-3.npz"]["manifest"]["family"] == "other"


def test_a_manifest_entry_is_validated_before_any_search(tmp_path, capsys, monkeypatch):
    _npz(tmp_path, "12-4-2")
    monkeypatch.setattr(qldpc, "_batch_run_submit", lambda *a: pytest.fail("a search ran"))
    cases = [
        ([{"path": "12-4-2.npz", "family": "made-up"}], "is not a family tag"),
        ([{"path": "12-4-2.npz", "model": "human"}], "--model human"),
        ([{"path": "12-4-2.npz", "trials": "5"}], "cannot; allowed"),
        ({"candidates": "12-4-2.npz"}, "carries 'candidates'"),
        ([], "lists no candidates"),
        ([{"note_file": "x.md"}], "must be a path or an object"),
    ]
    for doc, needle in cases:
        manifest = tmp_path / "m.json"
        manifest.write_text(json.dumps(doc))
        rc = qldpc.main(
            ["submit-batch", "--model", "Beam 1.0", "--manifest", str(manifest), "--authors", "@me", "--json"]
        )
        record, _ = _record(capsys)
        assert rc == 2 and needle in record["error"]["message"], (doc, record["error"])


def test_submit_given_a_manifest_points_at_submit_batch(tmp_path, capsys):
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps(["a.npz"]))
    rc = qldpc.main(["submit", str(manifest), "--authors", "@me", "--out", str(tmp_path / "c"), "--json"])
    record, _ = _record(capsys)
    assert rc != 0 and "submit-batch --manifest" in record["error"]["message"]


def test_submit_batch_with_no_candidates_and_no_manifest_is_a_usage_error(capsys):
    rc = qldpc.main(["submit-batch", "--model", "Beam 1.0", "--authors", "@me", "--json"])
    record, _ = _record(capsys)
    assert rc == 2 and "--manifest" in record["error"]["message"]


# --- issue #7559: a failed prose pre-flight names the file, the problem, and the fix ------------------


def test_a_failed_prose_preflight_names_the_offending_file_and_the_note_stub(tmp_path, capsys):
    root = tmp_path / "repo"
    (root / "verify").mkdir(parents=True)
    (root / "codes").mkdir()
    (root / "notes").mkdir()
    (root / "codes" / "7-1-3.json").write_text("{}")
    (root / "notes" / "7-1-3.md").write_text("# [[7,1,3]]\n")
    body = root / "body.md"
    body.write_text("body\n")
    (root / "verify" / "check_prose.py").write_text(
        "print('Prose check failed: the text points at things a reviewer cannot open.\\n')\n"
        "print('  notes/7-1-3.md: cites a local path\\n    /Users/me/run/x.npz')\n"
        "print('  PR body: names research/candidates/ as evidence\\n    research/candidates/x.json')\n"
        "raise SystemExit(1)\n"
    )
    res = {"note_stub": True}
    rc = qldpc.open_pr(
        "7-1-3",
        str(root / "codes" / "7-1-3.json"),
        str(root / "notes" / "7-1-3.md"),
        body_file=str(body),
        root=str(root),
        res=res,
    )
    printed = capsys.readouterr().out
    err = res["error"]
    assert rc == 1 and err["stage"] == "prose-preflight"
    assert err["offending"] == [str(root / "notes" / "7-1-3.md"), str(body)]
    assert err["problems"][0] == {
        "label": "notes/7-1-3.md",
        "problem": "cites a local path",
        "detail": "/Users/me/run/x.npz",
        "file": str(root / "notes" / "7-1-3.md"),
    }
    assert "cites a local path" in err["message"] and "and 1 more" in err["message"]
    assert "stub submit staged" in err["hint"] and "Prose check failed" in err["output"]
    # the checker's report and the per-file summary both reach the reader
    assert "/Users/me/run/x.npz" in printed and f"  {root / 'notes' / '7-1-3.md'}:" in printed
    assert "- cites a local path" in printed


# --- --jobs: gate in parallel as dry runs, write the survivors in order ------------------------------


def _strip_volatile(rec):
    """Drop what differs between two runs of the same batch by construction: paths and timings."""
    rows = []
    for r in rec["candidates"]:
        rows.append(
            {k: r.get(k) for k in ("status", "n", "k", "d", "w", "slug", "cell", "code_type")}
            | {"path": os.path.basename(r["path"])}
        )
    return rows


def test_jobs_gives_the_serial_batch_verdicts(tmp_path, capsys):
    a = _npz(tmp_path, "12-4-2")
    again = _npz(tmp_path, "12-4-2", name="again")  # the same code: dropped as a duplicate before gating
    b = _npz(tmp_path, "7-1-3")
    c = _npz(tmp_path, "15-7-3")
    records = {}
    for jobs in ("1", "3"):
        out = str(tmp_path / f"codes-{jobs}")
        argv = [
            "submit-batch",
            "--model",
            "Beam 1.0",
            a,
            again,
            b,
            c,
            "--authors",
            "@me",
            "--out",
            out,
            "--json",
            "--dry-run",
        ]
        rc = qldpc.main([*argv, "--jobs", jobs, *FAST])
        record, _ = _record(capsys)  # one JSON record on stdout, workers' prose included
        assert rc == 0, record
        records[jobs] = record
    assert _strip_volatile(records["1"]) == _strip_volatile(records["3"])
    assert records["3"]["settings"]["jobs"] == 3 and records["1"]["settings"]["jobs"] == 1


def test_jobs_writes_the_same_files_as_a_serial_batch(tmp_path, capsys):
    paths = [_npz(tmp_path, s) for s in ("12-4-2", "7-1-3", "15-7-3")]
    outs = {}
    for jobs in ("1", "2"):
        out = tmp_path / f"codes-{jobs}"
        rc = qldpc.main(
            [
                "submit-batch",
                "--model",
                "Beam 1.0",
                *paths,
                "--authors",
                "@me",
                "--out",
                str(out),
                "--json",
                "--jobs",
                jobs,
                *FAST,
            ]
        )
        record, _ = _record(capsys)
        assert rc == 0 and all(r["status"] == "written" for r in record["candidates"]), record
        outs[jobs] = {p.name: json.loads(p.read_text()) for p in sorted(out.iterdir())}
    assert sorted(outs["1"]) == sorted(outs["2"]) == ["12-4-2.json", "15-7-3.json", "7-1-3.json"]
    for name in outs["1"]:
        assert outs["1"][name]["checks"] == outs["2"][name]["checks"]
        assert outs["1"][name]["distance"] == outs["2"][name]["distance"]


def test_jobs_reuses_the_gating_ladder_with_no_deep_when_the_floor_is_met(tmp_path, capsys, monkeypatch):
    # --fast-trials 0 is below the default reuse floor, so the write is a full run
    # (the test above); --min-fast-trials 0 lowers the floor and the parallel write
    # reuses the gated ladder with --no-deep instead, landing on the same files
    seen = []
    real = qldpc._batch_write_argv

    def spy(args, path, doc, slug=None):
        argv, draft = real(args, path, doc, slug=slug)
        seen.append((os.path.basename(path), list(argv)))
        return argv, draft

    monkeypatch.setattr(qldpc, "_batch_write_argv", spy)
    paths = [_npz(tmp_path, s) for s in ("12-4-2", "7-1-3", "15-7-3")]
    outs = {}
    for jobs in ("1", "2"):
        out = tmp_path / f"nodeep-codes-{jobs}"
        rc = qldpc.main(
            [
                "submit-batch",
                "--model",
                "Beam 1.0",
                *paths,
                "--authors",
                "@me",
                "--out",
                str(out),
                "--json",
                "--jobs",
                jobs,
                "--min-fast-trials",
                "0",
                *FAST,
            ]
        )
        record, _ = _record(capsys)
        assert rc == 0 and all(r["status"] == "written" for r in record["candidates"]), record
        outs[jobs] = {p.name: json.loads(p.read_text()) for p in sorted(out.iterdir())}
    # the parallel writes reused the gating pass's ladder, and their files are a serial batch's
    assert seen and all("--no-deep" in argv and "--reuse-witnesses" not in argv for _, argv in seen)
    assert sorted(outs["1"]) == sorted(outs["2"]) == ["12-4-2.json", "15-7-3.json", "7-1-3.json"]
    for name in outs["1"]:
        assert outs["1"][name]["checks"] == outs["2"][name]["checks"]
        assert outs["1"][name]["distance"] == outs["2"][name]["distance"]


def test_a_write_on_other_parameters_than_its_gating_run_is_discarded(tmp_path, capsys, monkeypatch):
    a, b = _npz(tmp_path, "12-4-2"), _npz(tmp_path, "7-1-3")
    real = qldpc._batch_write_parallel

    def write(args, live, recs, jobs, board, say):
        out = real(args, live, recs, jobs, board, say)
        for path, (rc, rec) in out.items():
            if path.endswith("7-1-3.npz"):
                rec["d"] = 2  # as if the write had landed on a lighter logical than the gating run
        return out

    monkeypatch.setattr(qldpc, "_batch_write_parallel", write)
    out = tmp_path / "codes"
    rc = qldpc.main(
        [
            "submit-batch",
            "--model",
            "Beam 1.0",
            a,
            b,
            "--authors",
            "@me",
            "--out",
            str(out),
            "--json",
            "--jobs",
            "2",
            *FAST,
        ]
    )
    record, _ = _record(capsys)
    rows = _by_path(record)
    assert rows["12-4-2.npz"]["status"] == "written"
    bad = rows["7-1-3.npz"]
    assert bad["status"] == "error" and bad["error"]["stage"] == "write-mismatch"
    assert bad["removed"] == [str(out / "7-1-3.json")] and not (out / "7-1-3.json").exists()
    assert rc == 1


def test_a_deep_gating_pass_is_reused_at_write_with_no_deep(tmp_path):
    args = qldpc.build_parser().parse_args(
        [
            "submit-batch",
            "--model",
            "Beam 1.0",
            str(tmp_path / "c.npz"),
            "--authors",
            "@me",
            "--fast-trials",
            "2000000",
            "--jobs",
            "2",
        ]
    )
    argv, draft = qldpc._batch_write_argv(args, str(tmp_path / "c.npz"), {"n": 7, "checks": {}})
    os.remove(draft)  # the caller removes the temporary draft once the write is done
    assert argv[1].endswith(".json") and not os.path.exists(argv[1])
    # the gating pass's ladder is at the floor, so the write runs no search of its own
    assert "--no-deep" in argv and "--dry-run" not in argv
    assert "--reuse-witnesses" not in argv  # no second accelerator pass either
    # a shallow batch cannot meet the floor, so its write is a full (seeded, so identical) run
    args.fast_trials = 0
    argv, draft = qldpc._batch_write_argv(args, str(tmp_path / "c.npz"), {"n": 7, "checks": {}})
    os.remove(draft)
    assert "--no-deep" not in argv
    sub = qldpc.build_parser().parse_args(["submit", "x.json", "--authors", "@me", "--no-deep"])
    sub._ladder = {"X": {"survived_samples": 2000000, "found_at_samples": 20000, "tool": None, "seeds": []}}
    assert "no search run by submit" in qldpc._depth_line(sub)


def test_batch_free_slug_takes_the_names_submit_auto_slug_would(tmp_path):
    (tmp_path / "12-4-2.json").write_text("{}")
    taken = set()
    assert qldpc._batch_free_slug("12-4-2", str(tmp_path), taken) == "12-4-2-b"
    taken.add("12-4-2-b")
    assert qldpc._batch_free_slug("12-4-2", str(tmp_path), taken) == "12-4-2-c"
    assert qldpc._batch_free_slug("7-1-3", str(tmp_path), taken) == "7-1-3"


def test_jobs_zero_is_one_per_cpu_and_never_more_than_the_work(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    ns = qldpc.build_parser().parse_args(
        ["submit-batch", "--model", "Beam 1.0", "x.npz", "--authors", "@me", "--jobs", "0"]
    )
    assert qldpc._batch_jobs(ns, 20) == 8 and qldpc._batch_jobs(ns, 3) == 3
    ns.jobs = 1
    assert qldpc._batch_jobs(ns, 20) == 1


def _loaded(tmp_path, *slugs):
    """Batch rows for board entries, as cmd_submit_batch loads them: (row, identity, claim, matrices)."""
    out = []
    for slug in slugs:
        path = _draft(tmp_path, slug)
        HX, HZ, coords, draft = qldpc.load_checks(path)
        out.append(
            (
                {"path": path, "status": None},
                qldpc._batch_identity(HX, HZ, draft),
                qldpc._batch_claim(HX, HZ, coords, draft),
                (HX, HZ),
            )
        )
    return out


def test_a_wl_match_the_audit_separates_is_not_a_duplicate(tmp_path):
    """The batch keeps two distinct CPM-PP codes that share one WL signature.

    320-80-10 and 320-80-13 are distinct; the batch once dropped whichever
    came second as a duplicate of the first, which on the day was the
    dominator (issue #7689). Now the audit separates them and both stay
    live, in either order, for the frontier pass to judge.
    """
    for order in (("320-80-10", "320-80-13"), ("320-80-13", "320-80-10")):
        loaded = _loaded(tmp_path, *order)
        a, b = loaded[0][1], loaded[1][1]
        assert not (a["fingerprints"] & b["fingerprints"]) and (a["signatures"] & b["signatures"])
        live = qldpc._batch_dedup(loaded, keep_wl_matches=False)
        assert [r["status"] for r, *_ in loaded] == [None, None]
        assert len(live) == 2
        assert loaded[1][0]["wl_matches_in_batch"] == [{"path": loaded[0][0]["path"], "audit": "inequivalent"}]


def test_an_audited_equivalent_is_the_duplicate_and_keep_wl_matches_skips_the_audit(tmp_path):
    loaded = _loaded(tmp_path, "320-80-10", "320-80-13")
    live = qldpc._batch_dedup(loaded, keep_wl_matches=False, audit=lambda a, b: "equivalent")
    assert len(live) == 1 and loaded[1][0]["status"] == "duplicate"
    assert loaded[1][0]["duplicate_of"] == {"path": loaded[0][0]["path"], "kind": "wl", "audit": "equivalent"}
    loaded = _loaded(tmp_path, "320-80-10", "320-80-13")
    calls = []
    live = qldpc._batch_dedup(loaded, keep_wl_matches=True, audit=lambda a, b: calls.append(1) or "equivalent")
    assert len(live) == 2 and not calls
    assert loaded[1][0]["wl_matches_in_batch"][0]["audit"] == "skipped"


def test_the_family_choices_are_the_vocabulary():
    import family_rules

    assert set(qldpc.FAMILY_CHOICES) == set(family_rules.FAMILIES)
    assert "pair-partition-cpm" in qldpc.FAMILY_CHOICES


def test_the_prose_preflight_diffs_against_the_base_the_scope_check_uses(tmp_path):
    """--base-ref reaches check_prose.py, not just the scope check (issue #8374)."""
    root = tmp_path / "repo"
    (root / "verify").mkdir(parents=True)
    (root / "codes").mkdir()
    (root / "codes" / "7-1-3.json").write_text("{}")
    body = root / "body.md"
    body.write_text("body\n")
    seen = root / "argv.txt"
    (root / "verify" / "check_prose.py").write_text(
        f"import sys\nopen({str(seen)!r}, 'w').write(' '.join(sys.argv[1:]))\nraise SystemExit(1)\n"
    )
    for base_ref, want in (("upstream/main", "--base upstream/main"), (None, "--base origin/main")):
        res = {}
        rc = qldpc.open_pr(
            "7-1-3", str(root / "codes" / "7-1-3.json"), body_file=str(body), root=str(root), base_ref=base_ref, res=res
        )
        assert rc == 1 and res["error"]["stage"] == "prose-preflight"
        assert want in seen.read_text()


def test_the_search_budget_flags_reach_every_candidates_submit(tmp_path):
    shared = [
        "--budget-candidates-screened",
        "4000",
        "--budget-tool",
        "research/kit/search.py",
        "--budget-json",
        '{"cpu_hours": 2.5, "notes": "one sweep"}',
        "--budget-llm-tokens",
        "Claude Opus 4.8=1200",
    ]
    args = qldpc.build_parser().parse_args(["submit-batch", "x.json", "--authors", "@me", *shared])
    argv = qldpc._batch_submit_argv(args, "x.json")
    assert json.loads(argv[argv.index("--budget-json") + 1]) == {
        "candidates_screened": 4000,
        "tool": "research/kit/search.py",
        "cpu_hours": 2.5,
        "notes": "one sweep",
        "llm_tokens": {"Claude Opus 4.8": 1200},
    }
    # the parallel write path builds its argv from the same place
    argv, draft = qldpc._batch_write_argv(args, "x.json", {"n": 1})
    os.remove(draft)
    assert json.loads(argv[argv.index("--budget-json") + 1])["candidates_screened"] == 4000
    plain = qldpc.build_parser().parse_args(["submit-batch", "x.json", "--authors", "@me"])
    assert "--budget-json" not in qldpc._batch_submit_argv(plain, "x.json")  # nothing given, nothing recorded


def test_a_manifest_budget_overrides_the_shared_one_key_by_key(tmp_path, capsys, monkeypatch):
    _npz(tmp_path, "12-4-2")
    _npz(tmp_path, "7-1-3")
    manifest = tmp_path / "batch.json"
    manifest.write_text(
        json.dumps(
            {
                "defaults": {"budget": {"tool": "manifest tool"}},
                "candidates": [
                    "12-4-2.npz",
                    {"path": "7-1-3.npz", "budget": {"candidates_screened": 17, "ris_trials_per_side": 50000}},
                ],
            }
        )
    )
    seen = {}
    real = qldpc._batch_run_submit

    def spy(args, row):
        argv = qldpc._batch_submit_argv(args, row["path"])
        seen[os.path.basename(row["path"])] = json.loads(argv[argv.index("--budget-json") + 1])
        return real(args, row)

    monkeypatch.setattr(qldpc, "_batch_run_submit", spy)
    out = tmp_path / "codes"
    rc = qldpc.main(
        [
            "submit-batch",
            "--model",
            "Beam 1.0",
            "--manifest",
            str(manifest),
            "--authors",
            "@me",
            "--out",
            str(out),
            "--json",
            "--budget-candidates-screened",
            "900",
            "--budget-cpu-hours",
            "3",
            *FAST,
        ]
    )
    record, _ = _record(capsys)
    assert rc == 0, record
    assert seen["12-4-2.npz"] == {"candidates_screened": 900, "cpu_hours": 3.0, "tool": "manifest tool"}
    assert seen["7-1-3.npz"] == {
        "candidates_screened": 17,
        "ris_trials_per_side": 50000,
        "cpu_hours": 3.0,
        "tool": "manifest tool",
    }
    # the written entry records it, so the note submit generates from it states the numbers
    entry = json.loads((out / "7-1-3.json").read_text())
    assert entry["provenance"]["search_budget"] == seen["7-1-3.npz"]
    args = qldpc.build_parser().parse_args(["submit", "x.npz", "--authors", "@me"])
    report = {"computed": {"max_check_weight": 4, "weight_class": "weight-4", "locality_class": "unrestricted"}}
    note = qldpc.note_stub(entry, report, args, "7-1-3", placeholders=False)
    assert "17 candidates were built and screened" in note and "50,000 RIS trials per side" in note
    assert "Search harness: manifest tool." in note and "recorded no search budget" not in note


def test_a_bad_budget_is_refused_before_any_search_with_the_candidate_named(tmp_path, capsys, monkeypatch):
    _npz(tmp_path, "12-4-2")
    monkeypatch.setattr(qldpc, "_batch_run_submit", lambda *a: pytest.fail("a search ran"))
    cases = [
        ({"candidates_screened": "many"}, "candidates[0] (12-4-2.npz) budget candidates_screened: 'many'"),
        ({"cpu_hours": -1}, "cpu_hours: -1 is less than the minimum"),
        ({"trials": 5}, "unknown key(s) ['trials']"),
        (["tool"], "must be a JSON object"),
        ({"llm_tokens": {"Claude Opus 4.8": 1.5}}, "llm_tokens.Claude Opus 4.8"),
    ]
    for budget, needle in cases:
        manifest = tmp_path / "m.json"
        manifest.write_text(json.dumps([{"path": "12-4-2.npz", "budget": budget}]))
        rc = qldpc.main(
            ["submit-batch", "--model", "Beam 1.0", "--manifest", str(manifest), "--authors", "@me", "--json"]
        )
        record, _ = _record(capsys)
        assert rc == 2 and needle in record["error"]["message"], (budget, record["error"])
    rc = qldpc.main(
        [
            "submit-batch",
            str(tmp_path / "12-4-2.npz"),
            "--model",
            "Beam 1.0",
            "--authors",
            "@me",
            "--json",
            "--budget-json",
            '{"tool": 7}',
        ]
    )
    record, _ = _record(capsys)
    assert (
        rc == 2
        and "the search budget (--budget-json, --budget-*) tool: 7 is not of type 'string'"
        in (record["error"]["message"])
    )


def test_a_budget_in_the_manifest_or_the_flags_gives_the_generated_note_its_search(tmp_path, capsys, monkeypatch):
    """The batch's note check before the gate counts a candidate's manifest budget, as submit counts --budget-*."""
    _npz(tmp_path, "7-1-3")
    _npz(tmp_path, "12-4-2")
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps(["12-4-2.npz", {"path": "7-1-3.npz", "budget": {"candidates_screened": 12}}]))
    filed = []

    def fake_open_pr(slug, out, *a, res=None, **kw):
        filed.append(slug)
        return 0

    monkeypatch.setattr(qldpc, "open_pr", fake_open_pr)
    out = str(tmp_path / "codes")
    argv = ["submit-batch", "--model", "Beam 1.0", "--manifest", str(manifest), "--authors", "@me", "--out", out]
    assert qldpc.main([*argv, *FAST, "--json", "--open-pr"]) == 1
    rows = _by_path(_record(capsys)[0])
    assert rows["12-4-2.npz"]["status"] == "refused" and rows["12-4-2.npz"]["error"]["stage"] == "note"
    assert rows["7-1-3.npz"]["status"] == "filed" and filed == ["7-1-3"]
    filed.clear()
    assert qldpc.main([*argv, *FAST, "--json", "--open-pr", "--budget-cpu-hours", "1", "--force"]) == 0, _record(capsys)
    assert sorted(filed) == ["12-4-2", "7-1-3"]
