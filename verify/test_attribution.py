"""Attribution rules: authors are humans/accounts, model is the producing model."""

import attribution
import check_authorship


def test_model_aliases_are_canonicalised_by_case_and_separator():
    assert attribution.canonical_model("Mimo-V2.6-Flash") == "MiMo-V2.6-Flash"
    assert attribution.canonical_model("MiMo v2.6 flash") == "MiMo-V2.6-Flash"
    assert attribution.canonical_model("GLM 5.3 Flash") == "GLM-5.3-Flash"
    assert attribution.canonical_model("Deepseek V4 Flash 0731") == "DeepSeek V4 Flash 0731"
    assert attribution.canonical_model("OpenAI 5.6 Sol") == "GPT-5.6 Sol"
    assert attribution.canonical_model("Xiaomi Mimo-V2.5") == "Xiaomi MiMo-V2.5"
    assert attribution.canonical_model("human") == "human"


def test_ensemble_is_normalised_and_deduplicated():
    assert attribution.canonical_model("Claude Sonnet 5.5, Claude Opus 5.5") == "Claude Opus 5.5, Claude Sonnet 5.5"
    assert attribution.canonical_model(["Mimo-V2.6-Flash", "Claude Opus 5.5"]) == [
        "Claude Opus 5.5",
        "MiMo-V2.6-Flash",
    ]
    assert attribution.canonical_model("Beam 1.0 + Beam 1.0") == "Beam 1.0"


def test_harness_suffix_moves_to_a_hint_not_the_model():
    assert attribution.canonical_model("Claude Fable 5.2 (Claude Code)") == "Claude Fable 5.2"
    assert attribution.model_harness_hint("Claude Fable 5.2 (Claude Code)") == "Claude Code"
    assert attribution.model_harness_hint("MiMo-V2.6-Flash (OpenCode agent harness)") == "OpenCode agent harness"
    assert attribution.model_harness_hint("Claude Fable 5.2") is None
    assert attribution.canonical_model("Claude Fable 5.1 (Claude Code) working for @vprusso") == "Claude Fable 5.1"


def test_model_canonicality_and_version_checks():
    assert attribution.model_is_canonical("Claude Opus 4.8")
    assert attribution.model_is_canonical(["Claude Opus 5.5", "GPT-6"])
    assert not attribution.model_is_canonical("Claude Opus 4.8 (Claude Code)")
    assert attribution.model_suggestion("Mimo-V2.6-Flash") == "MiMo-V2.6-Flash"
    assert attribution.model_versioned("Claude Opus 4.8")
    assert not attribution.model_versioned("Claude")
    assert attribution.model_versioned("human")


def test_author_problem_rejects_model_and_tool_names():
    assert attribution.author_problem("@vprusso") is None
    assert attribution.author_problem("Kasai, Kenta") is None
    assert attribution.author_problem("Claude Opus 5") is not None
    assert attribution.author_problem("GPT-6 Astra") is not None
    assert attribution.author_problem("autoresearch") is not None
    assert attribution.author_problem("Antigravity CLI") is not None
    assert attribution.author_problem("Beam 1.0") is not None


def test_check_authorship_main_refuses_bad_model_and_model_author(tmp_path):
    import json

    doc = {
        "n": 4,
        "k": 2,
        "provenance": {"authors": ["@alice", "Claude Opus 5"], "model": "Mimo-V2.6-Flash"},
    }
    path = tmp_path / "4-2-2.json"
    path.write_text(json.dumps(doc))
    assert check_authorship.main(["--author", "alice", str(path)]) == 1
    doc["provenance"]["model"] = "MiMo-V2.6-Flash"
    path.write_text(json.dumps(doc))
    assert check_authorship.main(["--author", "alice", str(path)]) == 1
    doc["provenance"]["authors"] = ["@alice"]
    path.write_text(json.dumps(doc))
    assert check_authorship.main(["--author", "alice", str(path)]) == 0


def test_check_authorship_attribution_violation_only_checks_changed_fields():
    base = {"provenance": {"authors": ["@alice", "autoresearch"], "model": "Mimo-V2.6-Flash"}}
    unchanged = {"provenance": {"authors": ["@alice", "autoresearch"], "model": "Mimo-V2.6-Flash"}}
    assert check_authorship.attribution_violation(unchanged, base) is None
    changed = {"provenance": {"authors": ["@alice"], "model": "Claude Opus 4.8"}}
    assert check_authorship.attribution_violation(changed, base) is None
    base_canonical = {"provenance": {"authors": ["@alice"], "model": "Claude Opus 4.8"}}
    bad_model = {"provenance": {"authors": ["@alice"], "model": "Mimo-V2.6-Flash"}}
    assert "not canonical" in check_authorship.attribution_violation(bad_model, base_canonical)
    bad_author = {"provenance": {"authors": ["@alice", "Claude Opus 5"], "model": "Claude Opus 5"}}
    assert "provenance.authors" in check_authorship.attribution_violation(bad_author, None)
