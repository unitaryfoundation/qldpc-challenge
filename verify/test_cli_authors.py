"""Regression tests for submit-time author validation (issue #636)."""

import check_authorship
import pytest
import qldpc


def _fail_if_code_is_loaded(_path):
    raise AssertionError("author validation must run before loading the code")


def test_submit_rejects_bare_handle_before_loading_code(monkeypatch):
    monkeypatch.setattr(qldpc, "load_checks", _fail_if_code_is_loaded)

    with pytest.raises(SystemExit, match=r"Add @yourhandle.*--anonymous"):
        qldpc.main(["submit", "must-not-be-loaded.npz", "--authors", "vprusso"])


@pytest.mark.parametrize("author", ["@", "@bad!", "@two handles"])
def test_submit_rejects_malformed_at_handle_before_loading_code(monkeypatch, author):
    monkeypatch.setattr(qldpc, "load_checks", _fail_if_code_is_loaded)

    with pytest.raises(SystemExit, match=r"Invalid author.*@yourhandle"):
        qldpc.main(["submit", "must-not-be-loaded.npz", "--authors", author])


def test_submit_checks_every_author_value(monkeypatch):
    monkeypatch.setattr(qldpc, "load_checks", _fail_if_code_is_loaded)

    with pytest.raises(SystemExit, match=r"Invalid author.*@bad!"):
        qldpc.main(
            [
                "submit",
                "must-not-be-loaded.npz",
                "--authors",
                "@vprusso",
                "@bad!",
            ]
        )


def test_submit_rejects_whitespace_only_author_before_loading_code(monkeypatch):
    monkeypatch.setattr(qldpc, "load_checks", _fail_if_code_is_loaded)

    with pytest.raises(SystemExit, match=r"empty or whitespace-only"):
        qldpc.main(
            [
                "submit",
                "must-not-be-loaded.npz",
                "--authors",
                "@vprusso",
                "   ",
            ]
        )


def test_submit_persists_normalized_author_values(monkeypatch):
    captured = []

    monkeypatch.setattr(qldpc, "load_checks", lambda _path: (None, None, None, None))

    def capture_build(_hx, _hz, args):
        captured.extend(args.authors)
        raise RuntimeError("build reached")

    monkeypatch.setattr(qldpc, "build_submission", capture_build)

    with pytest.raises(RuntimeError, match="build reached"):
        qldpc.main(
            [
                "submit",
                "must-not-be-loaded.npz",
                "--authors",
                "  @vprusso  ",
                "  Jane Roe  ",
            ]
        )

    assert captured == ["@vprusso", "Jane Roe"]


def test_valid_handle_and_plain_name_reach_code_loading(monkeypatch):
    reached = []

    def record_load(path):
        reached.append(path)
        raise RuntimeError("load reached")

    monkeypatch.setattr(qldpc, "load_checks", record_load)

    with pytest.raises(RuntimeError, match="load reached"):
        qldpc.main(
            [
                "submit",
                "must-not-be-loaded.npz",
                "--authors",
                "@vprusso",
                "Jane Roe",
            ]
        )

    assert reached == ["must-not-be-loaded.npz"]


def test_anonymous_opt_in_warns_and_reaches_code_loading(monkeypatch, capsys):
    reached = []

    def record_load(path):
        reached.append(path)
        raise RuntimeError("load reached")

    monkeypatch.setattr(qldpc, "load_checks", record_load)

    with pytest.raises(RuntimeError, match="load reached"):
        qldpc.main(
            [
                "submit",
                "must-not-be-loaded.npz",
                "--authors",
                "Jane Roe",
                "--anonymous",
            ]
        )

    assert reached == ["must-not-be-loaded.npz"]
    warning = capsys.readouterr().out
    assert "recorded as anonymous" in warning
    assert "not be bound to a GitHub account" in warning


def test_anonymous_flag_rejects_conflicting_handle(monkeypatch):
    monkeypatch.setattr(qldpc, "load_checks", _fail_if_code_is_loaded)

    with pytest.raises(SystemExit, match=r"--anonymous cannot be combined"):
        qldpc.main(
            [
                "submit",
                "must-not-be-loaded.npz",
                "--authors",
                "@vprusso",
                "--anonymous",
            ]
        )


def test_cli_reuses_authorship_handle_pattern():
    assert qldpc.HANDLE is check_authorship.HANDLE


def test_omitted_authors_defaults_to_the_authenticated_github_login(monkeypatch, capsys):
    reached = []

    def record_load(path):
        reached.append(path)
        raise RuntimeError("load reached")

    monkeypatch.setattr(qldpc, "_github_login", lambda: "@MathysRennela")
    monkeypatch.setattr(qldpc, "load_checks", record_load)
    with pytest.raises(RuntimeError, match="load reached"):
        qldpc.main(["submit", "must-not-be-loaded.npz", "--dry-run", "--model", "Beam 1.0"])
    assert reached == ["must-not-be-loaded.npz"]
    assert "using --authors @MathysRennela" in capsys.readouterr().err


def test_omitted_authors_without_a_login_fails_before_loading_code(monkeypatch):
    monkeypatch.setattr(qldpc, "_github_login", lambda: None)
    monkeypatch.setattr(qldpc, "load_checks", _fail_if_code_is_loaded)
    with pytest.raises(SystemExit, match=r"No --authors given.*--authors @yourhandle"):
        qldpc.main(["submit", "must-not-be-loaded.npz"])


@pytest.mark.parametrize("author", ["Claude Opus 5", "GPT-6 Astra", "autoresearch", "OpenCode"])
def test_submit_rejects_model_or_tool_names_in_authors(monkeypatch, author):
    monkeypatch.setattr(qldpc, "load_checks", _fail_if_code_is_loaded)
    with pytest.raises(SystemExit, match=r"Invalid author.*--model.*--harness"):
        qldpc.main(["submit", "must-not-be-loaded.npz", "--authors", "@vprusso", author])
