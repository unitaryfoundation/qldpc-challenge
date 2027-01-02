"""--model is required where an entry is filed (the merge gate refuses an empty provenance.model).

Until now the requirement lived only in cli/merge_eligible_prs.py, which runs
at merge triage: a PR opened without model provenance passed the CLI, spent
the refutation gate in CI, and was refused at merge with a request to refile.
The refusal now sits on the filing paths -- `submit --open-pr` and every
non-dry-run `submit-batch` -- and write-mode runs carry a loud warning, so the
staged entry says what filing it will be refused for.
"""

import json
import os

import numpy as np
import pytest
import qldpc
from commands import submit
from qldpc_verify import _matrix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _npz(tmp, name="7-1-3"):
    doc = json.load(open(os.path.join(ROOT, "codes", f"{name}.json")))
    n = doc["n"]
    hx, hz = _matrix(doc["checks"]["X"], n), _matrix(doc["checks"]["Z"], n)
    path = tmp / f"{name}.npz"
    np.savez(path, hx=hx, hz=hz)
    return str(path)


def _submit_argv(npz, out, *extra):
    return [
        "submit",
        npz,
        "--authors",
        "@me",
        "--out",
        out,
        "--no-circuit",
        "--budget-tool",  # what the generated note states as the search, which --open-pr asks for
        "a test",
        "--fast-trials",
        "0",
        "--trials",
        "300",
        "--json",
        *extra,
    ]


def _record(capsys):
    captured = capsys.readouterr()
    assert captured.out.strip().startswith("{") and captured.out.count("\n{") == 0
    return json.loads(captured.out), captured.err


@pytest.fixture(autouse=True)
def _no_board(monkeypatch):
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda: [])
    monkeypatch.setattr(qldpc, "_board_identities", lambda: ([], lambda rep: (set(), set())))
    monkeypatch.setattr(submit, "live_board", lambda root=None: None)  # no network


def test_open_pr_without_a_model_is_refused_before_the_search(tmp_path, capsys):
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    rc = qldpc.main(_submit_argv(npz, out, "--open-pr"))
    record, _ = _record(capsys)
    assert rc == 2 and record["error"]["class"] == "usage"
    assert "--model is required" in record["error"]["message"]
    assert "provenance.model" in record["error"]["message"]
    assert not os.path.exists(out)  # nothing was searched or written


def test_open_pr_with_a_model_passes_the_filing_check(tmp_path, monkeypatch, capsys):
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    reached = []

    def raise_at_build(_hx, _hz, args):
        reached.append(args.model)
        raise RuntimeError("build reached")

    monkeypatch.setattr(qldpc, "build_submission", raise_at_build)
    with pytest.raises(RuntimeError, match="build reached"):
        qldpc.main(_submit_argv(npz, out, "--open-pr", "--model", "Beam 1.0"))
    assert reached == ["Beam 1.0"]
    _, err = capsys.readouterr()
    assert "warning: no --model given" not in err


def test_human_is_a_model_claim_for_a_person_made_code(tmp_path, monkeypatch):
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    reached = []

    def raise_at_build(_hx, _hz, args):
        reached.append(args.model)
        raise RuntimeError("build reached")

    monkeypatch.setattr(qldpc, "build_submission", raise_at_build)
    with pytest.raises(RuntimeError, match="build reached"):
        qldpc.main(_submit_argv(npz, out, "--open-pr", "--model", "human"))
    assert reached == ["human"]


def test_a_write_run_without_a_model_warns_and_writes_an_empty_field(tmp_path, monkeypatch, capsys):
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    reached = []

    def raise_at_build(_hx, _hz, _args):
        reached.append(1)
        raise RuntimeError("build reached")

    monkeypatch.setattr(qldpc, "build_submission", raise_at_build)
    with pytest.raises(RuntimeError, match="build reached"):
        qldpc.main(_submit_argv(npz, out))
    assert reached == [1]  # the run was not refused
    _, err = capsys.readouterr()
    assert "warning: no --model given" in err
    assert "provenance.model" in err


def test_a_bare_model_name_is_refused_even_on_a_dry_run(tmp_path, capsys):
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    rc = qldpc.main(_submit_argv(npz, out, "--dry-run", "--model", "Claude"))
    record, _ = _record(capsys)
    assert rc == 2 and record["error"]["class"] == "usage"
    assert "names no version" in record["error"]["message"]


def test_a_dry_run_never_needs_the_model(tmp_path, monkeypatch, capsys):
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    reached = []

    def raise_at_build(_hx, _hz, _args):
        reached.append(1)
        raise RuntimeError("build reached")

    monkeypatch.setattr(qldpc, "build_submission", raise_at_build)
    with pytest.raises(RuntimeError, match="build reached"):
        qldpc.main(_submit_argv(npz, out, "--dry-run", "--open-pr"))
    assert reached == [1]  # no refusal on a run that writes nothing
    _, err = capsys.readouterr()
    assert "warning: no --model given" not in err


def test_reuse_inherits_the_drafts_model(tmp_path, monkeypatch):
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    draft = {
        "checks": {
            "X": [[0, 1, 2, 3, 4, 5], [3, 4, 5, 6, 7, 8]],
            "Z": [[0, 1], [1, 2], [3, 4], [4, 5], [6, 7], [7, 8]],
        },
        "provenance": {"model": "Beam 1.0"},
    }
    seen = []
    monkeypatch.setattr(qldpc, "load_checks", lambda _path: (None, None, None, draft))
    monkeypatch.setattr(qldpc, "_reuse_accelerator_requirement", lambda _args: None)
    monkeypatch.setattr(qldpc, "_accelerator_requirement", lambda _args: None)

    def raise_at_build(_hx, _hz, args):
        seen.append(args.model)
        raise RuntimeError("build reached")

    monkeypatch.setattr(qldpc, "build_submission", raise_at_build)
    with pytest.raises(RuntimeError, match="build reached"):
        qldpc.main(_submit_argv(npz, out, "--reuse-witnesses", "--open-pr"))
    assert seen == ["Beam 1.0"]  # the draft's attribution, not a refusal


def test_an_ordinary_submit_also_inherits_the_drafts_model(tmp_path, monkeypatch):
    """A promoter filing a draft must not have to retype or accidentally replace its model."""
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    draft = {
        "checks": {
            "X": [[0, 1, 2, 3, 4, 5], [3, 4, 5, 6, 7, 8]],
            "Z": [[0, 1], [1, 2], [3, 4], [4, 5], [6, 7], [7, 8]],
        },
        "provenance": {"model": "Claude Opus 4.8"},
    }
    seen = []
    monkeypatch.setattr(qldpc, "load_checks", lambda _path: (None, None, None, draft))
    monkeypatch.setattr(qldpc, "_reuse_accelerator_requirement", lambda _args: None)
    monkeypatch.setattr(qldpc, "_accelerator_requirement", lambda _args: None)

    def raise_at_build(_hx, _hz, args):
        seen.append(args.model)
        raise RuntimeError("build reached")

    monkeypatch.setattr(qldpc, "build_submission", raise_at_build)
    with pytest.raises(RuntimeError, match="build reached"):
        qldpc.main(_submit_argv(npz, out, "--open-pr"))
    assert seen == ["Claude Opus 4.8"]


def test_model_aliases_are_canonicalized_and_a_harness_suffix_is_split(tmp_path, monkeypatch, capsys):
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    seen = {}

    def raise_at_build(_hx, _hz, args):
        seen.update(model=args.model, harness=args.harness)
        raise RuntimeError("build reached")

    monkeypatch.setattr(qldpc, "build_submission", raise_at_build)
    with pytest.raises(RuntimeError, match="build reached"):
        qldpc.main(_submit_argv(npz, out, "--dry-run", "--model", "Claude Fable 5.2 (Claude Code)"))
    assert seen == {"model": "Claude Fable 5.2", "harness": "Claude Code"}
    err = capsys.readouterr().err
    assert "canonicalized --model" in err and "recorded --harness" in err


def test_placeholder_model_words_are_refused(tmp_path, capsys):
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    rc = qldpc.main(_submit_argv(npz, out, "--dry-run", "--model", "none"))
    record, _ = _record(capsys)
    assert rc == 2 and "not a model claim" in record["error"]["message"]


def test_open_pr_without_a_note_or_a_search_to_state_is_refused_before_the_search(tmp_path, monkeypatch, capsys):
    npz, out = _npz(tmp_path), str(tmp_path / "codes")
    monkeypatch.setattr(qldpc, "build_submission", lambda *_: pytest.fail("a search was spent"))
    argv = ["submit", npz, "--authors", "@me", "--out", out, "--no-circuit", "--json", "--model", "human"]
    rc = qldpc.main([*argv, "--open-pr", "--stub-note"])
    record, _ = _record(capsys)
    assert rc == 2 and "a new entry needs a note" in record["error"]["message"]
