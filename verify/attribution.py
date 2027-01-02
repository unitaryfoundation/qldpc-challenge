"""Shared attribution rules for submissions: who authored a code and what model produced it.

``provenance.authors`` names the people and accounts responsible for a code;
``provenance.model`` names the exact AI model (and version) that produced the
search or construction; ``provenance.harness`` names the tool that ran the
model.  Agents regularly put a model or tool name in ``authors``, retype their
own current model when promoting a candidate another model found, or write the
same model under several spellings.  Keeping the normalisation and validation
in one module lets the CLI, the research kit, the PR authorship check and the
merge gate agree on what a canonical attribution is.
"""

from __future__ import annotations

import re

HANDLE = re.compile(r"^@([A-Za-z0-9-]+)$")
MODEL_MAX_LENGTH = 80
HARNESS_MAX_LENGTH = 120

# Canonical spellings of models the board has seen.  Lookup is case- and
# separator-insensitive (see _key), so "Mimo-V2.6-Flash", "MiMo V2.6 Flash"
# and "MiMo-V2.6-Flash" all resolve to the canonical spelling.  A genuinely new
# model is accepted as written by canonical_model() (after whitespace cleanup);
# add it here when its spelling needs guarding.
CANONICAL_MODELS = (
    "Amazon Ergo 1.0",
    "Beam 1.0",
    "Claude Fable 5",
    "Claude Fable 5.1",
    "Claude Fable 5.2",
    "Claude Haiku 5.5",
    "Claude Opus 4.6",
    "Claude Opus 4.8",
    "Claude Opus 5",
    "Claude Opus 5.5",
    "Claude Sonnet 5",
    "Claude Sonnet 5.5",
    "Cursor Composer 2.5",
    "DeepSeek V4 Flash 0731",
    "DeepSeek V4.1 Flash",
    "DeepSeek V4.1 Flash 1017",
    "DeepSeek V4.1 Flash 1214",
    "Gemini 3.1 Pro",
    "Gemini 4",
    "Gemini 4 Argon",
    "Gemini 4 Carbon",
    "Gemini 4 Hydrogen",
    "Gemini 4 Neon",
    "GLM-5.3-Flash",
    "Google Antigravity 2.0",
    "GPT-5",
    "GPT-5 (Codex)",
    "GPT-5.6 Luna",
    "GPT-5.6 Sol",
    "GPT-6",
    "GPT-6 Astra",
    "GPT-6 Luna",
    "GPT-6.1 Sol",
    "GPT-6.1 Terra",
    "GPT-6.2",
    "GPT-6.2 Astra",
    "GPT-6.2 Sol",
    "GPT-6.3 Astra",
    "Hy 4 Flash",
    "Hyra 2.0",
    "Kimi K3 (Amicode)",
    "Magic State Labs (Custom) v0.1",
    "MiMo V2.5",
    "MiMo-V2.6-Flash",
    "MiMo-V2.6-Free",
    "Mistral Vibe / mistral-large-4-0-3 (thinking high)",
    "Muse Ember 1.0",
    "Muse Ember 1.1",
    "Muse Spark 1.2",
    "Omen Alpha 1.0",
    "Ox Alpha 1.0",
    "Solar Pro 4 (Upstage AI)",
    "Space Bunny Alpha 1.0",
    "Tencent Hy3",
    "Union Alpha 1.0",
    "Xiaomi MiMo-V2.5",
)

# Aliases whose loose key does not match a CANONICAL_MODELS entry (vendor
# prefixes, reversed words, product suffixes, or old tool-in-model strings).
MODEL_ALIASES = {
    "antigravity cli gemini 4 neon high": "Gemini 4 Neon",
    "claude code with claude opus 5 5 claude opus 5 5": "Claude Opus 5.5",
    "claude fable 5 1 working for vprusso": "Claude Fable 5.1",
    "gemini argon 4": "Gemini 4 Argon",
    "gemini hydrogen 4": "Gemini 4 Hydrogen",
    "gemini 4 neon cybara": "Gemini 4 Neon",
    "gpt 6 2 astra claude opus 5 5": "GPT-6.2 Astra",
    "mimo v2 5": "Xiaomi MiMo-V2.5",
    "mimo v2 6 flash": "MiMo-V2.6-Flash",
    "muse ember 1 1 free": "Muse Ember 1.1",
    "openai 5 6 sol": "GPT-5.6 Sol",
    "openai codex gpt 5": "GPT-5 (Codex)",
    "openai codex gpt 6": "GPT-6",
    "openai gpt 5 codex": "GPT-5 (Codex)",
    "openai gpt 5 6 luna": "GPT-5.6 Luna",
    "openai gpt 6": "GPT-6",
    "openai gpt 6 1 terra": "GPT-6.1 Terra",
    "openai gpt 6 2 astra": "GPT-6.2 Astra",
    "openai gpt 6 2 sol": "GPT-6.2 Sol",
    "ox alpha 1 0": "Ox Alpha 1.0",
}


def _key(value: str) -> str:
    """Return a loose lookup key: case-folded, separators and punctuation collapsed."""
    s = re.sub(r"(?<=[a-z])(?=\d)", " ", str(value).casefold())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


_CANONICAL_BY_KEY = {}
for _name in CANONICAL_MODELS:
    _CANONICAL_BY_KEY.setdefault(_key(_name), _name)
for _alias, _canonical in MODEL_ALIASES.items():
    _CANONICAL_BY_KEY.setdefault(_key(_alias), _canonical)

# Trailing annotations that name a harness/tool or a service tier rather than
# the model.  The model part is canonicalised and the harness name is recorded
# separately (when the caller does not already give one).
_HARNESS_SUFFIXES = (
    (re.compile(r"\s*\(Claude Code\)\s*$", re.I), "Claude Code"),
    (re.compile(r"\s*\(OpenCode agent harness\)\s*$", re.I), "OpenCode agent harness"),
    (re.compile(r"\s*\(Zed agent\)\s*$", re.I), "Zed agent"),
)
_TRAILING_ANNOTATIONS = (
    re.compile(r"\s+working for\s+@[A-Za-z0-9-]+\s*$", re.I),
    re.compile(r"\s+\(recorded multi-agent configuration\)\s*$", re.I),
)
_TIER_SUFFIXES = (
    re.compile(r"\s+\(free\)\s*$", re.I),
    re.compile(r"\s+Free\s*$", re.I),
)


def _clean_member(member: str) -> str:
    s = " ".join(str(member).strip().split())
    for pattern in _TRAILING_ANNOTATIONS:
        s = pattern.sub("", s).strip()
    return s


def _split_harness_suffix(member: str):
    """Return (model_part, harness_or_None) for a known trailing harness suffix."""
    s = _clean_member(member)
    for pattern, harness in _HARNESS_SUFFIXES:
        new = pattern.sub("", s).strip()
        if new != s:
            return new, harness
    return s, None


def _members(value):
    """Split a model value into its ordered member strings.

    A list is an ensemble already; a string is split on commas or ' + ', the
    separators the schema and the site treat as ensemble separators.
    """
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            out.extend(_members(item))
        return out
    if value is None:
        return []
    text = str(value).strip()
    if not text:
        return []
    return [part.strip() for part in re.split(r"\s*,\s*|\s+\+\s+", text) if part.strip()]


def _canonical_member(member: str) -> str:
    base, _ = _split_harness_suffix(member)
    for pattern in _TIER_SUFFIXES:
        base = pattern.sub("", base).strip()
    if base.lower() == "human":
        return "human"
    key = _key(base)
    if key in _CANONICAL_BY_KEY:
        return _CANONICAL_BY_KEY[key]
    return base


def canonical_model(value):
    """Return the canonical spelling of a model value, preserving string/list shape.

    Recognised aliases and versions are normalised; unknown model names keep
    their spelling (with whitespace collapsed) so new models remain usable.
    An ensemble is comma-separated for a string input and a sorted list for a
    list input, with duplicates removed case-insensitively.
    """
    was_list = isinstance(value, (list, tuple))
    members = []
    seen = set()
    for raw in _members(value):
        name = _canonical_member(raw)
        if not name:
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        members.append(name)
    members.sort(key=str.casefold)
    if was_list:
        return members
    return ", ".join(members)


def model_harness_hint(value):
    """Return the harness named by a trailing model annotation, or None.

    Only unambiguous known suffixes count: ``Claude Opus 5 (Claude Code)``
    yields ``Claude Code``.  A caller with a ``--harness`` already set keeps
    their value.
    """
    hints = []
    for raw in _members(value):
        _, harness = _split_harness_suffix(raw)
        if harness and harness not in hints:
            hints.append(harness)
    return hints[0] if len(hints) == 1 else None


def model_names(value):
    """Return the canonical member names of a model value as a list."""
    return _members(canonical_model(value)) if isinstance(value, str) else list(canonical_model(value))


def model_is_canonical(value) -> bool:
    """Whether ``value`` already has its canonical spelling (ignoring surrounding space)."""
    if isinstance(value, (list, tuple)):
        original = [str(x).strip() for x in value if str(x).strip()]
        return canonical_model(value) == original
    if value is None or not str(value).strip():
        return True
    return canonical_model(value) == str(value).strip()


def model_suggestion(value):
    """Return the canonical spelling when it differs from the given value, else None."""
    if model_is_canonical(value):
        return None
    return canonical_model(value)


def model_versioned(value) -> bool:
    """Whether every model member names a version (a digit); ``human`` is the sentinel."""
    members = _members(value)
    if not members:
        return True
    if len(members) == 1 and members[0].strip().lower() == "human":
        return True
    return all(any(ch.isdigit() for ch in member) for member in members)


_MODEL_ISH = re.compile(
    r"\b(?:claude|gpt|gemini|deepseek|glm|mimo|llama|mistral|qwen|grok|chatgpt|codex|opencode|"
    r"antigravity|autoresearch|beam|human|agent|assistant|model)\b",
    re.I,
)
_TOOL_ONLY = frozenset(
    {
        "agent",
        "ai",
        "antigravity",
        "assistant",
        "autoresearch",
        "chatgpt",
        "claude code",
        "codex",
        "cursor",
        "human",
        "model",
        "opencode",
        "zed",
    }
)


def author_problem(author, model=None):
    """Return why an author value looks like a model/tool, or None if it is plausible.

    GitHub handles are unambiguous.  Plain names are allowed for people (and
    literature baselines), so this rejects model/tool tokens rather than
    forbidding every non-handle name; the full attribution rule still lives in
    SUBMIT.md.
    """
    text = str(author).strip()
    if HANDLE.fullmatch(text):
        return None
    lowered = " ".join(text.casefold().split())
    if not lowered:
        return None
    if lowered in _TOOL_ONLY:
        return (
            f"author {text!r} names a model/tool, not a person; put the model in --model and the harness in --harness"
        )
    if lowered in {"claude", "gpt", "gemini", "deepseek", "beam"}:
        return f"author {text!r} names a model/tool, not a person; put the model in --model"
    if model:
        names = model_names(model)
        if any(lowered == n.casefold() for n in names):
            return f"author {text!r} repeats provenance.model; authors are people and @handles"
    if _MODEL_ISH.search(text):
        return (
            f"author {text!r} looks like a model/tool name, not a person; use @handle or a person's name, "
            "and put the model in --model and the harness in --harness"
        )
    return None


def authors_problems(authors, model=None):
    """Return ``[(author, reason), ...]`` for every author that looks like a model/tool."""
    out = []
    if not isinstance(authors, (list, tuple)):
        return out
    for author in authors:
        if not isinstance(author, str):
            continue
        reason = author_problem(author, model)
        if reason:
            out.append((author, reason))
    return out
