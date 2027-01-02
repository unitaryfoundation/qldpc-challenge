#!/usr/bin/env python3
"""Generate a deterministic, actionable diagnosis for a failed submission PR.

Reads any combination of:
- verification receipt JSONs written by ``verify/gate_changed.py`` (``--receipt-dir``),
- a ``validate_candidate.py`` / ``coordination.py gate`` verdict JSON (``--verdict-json``),
- raw ``gate_changed.py`` stdout/stderr (``--gate-log``), and
- raw ``pr-checks`` stdout/stderr (``--pr-checks-log``).

Produces either a concise Markdown comment (with an idempotent HTML marker
keyed by the PR head SHA) or compact structured JSON (``--json``). Designed to
run both locally (for contributors) and inside a safe ``workflow_run``
commenter that never executes untrusted PR code.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from typing import Any

MARKER_PREFIX = "<!-- qldpc-pr-diagnosis:head="
MARKER_SUFFIX = " -->"

_CODE_REFUTE_RE = re.compile(
    r"^REFUTED\s+(?P<path>\S+)\s+\[(?P<method>[^\]]+)\]:\s+"
    r"weight-(?P<found>\d+)\s+logical\s+<\s+claimed distance\s+(?P<claimed>\d+)\s*$"
)
_CIRCUIT_REFUTE_RE = re.compile(
    r"^REFUTED\s+(?P<path>\S+)\s+\[circuit-(?P<side>[^\]]+)\]:\s+"
    r"weight-(?P<found>\d+)\s+undetected logical fault set\s+<\s+claimed d_circ\s+(?P<claimed>\d+)\s*$"
)
_WITNESS_RE = re.compile(r"^\s+witness(?:\s+\([^)]+\))?\s*=\s*(?P<wit>.+?)\s*$")
_GATE_FAIL_RE = re.compile(r"^FAIL\s+(?P<path>\S+)\s+\[(?P<stage>[^\]]+)\]:\s+(?P<detail>.+?)\s*$")


def marker_for(head_sha: str) -> str:
    """Return the idempotent HTML comment marker for ``head_sha``."""
    clean = re.sub(r"[^0-9A-Za-z._-]", "", head_sha or "unknown") or "unknown"
    return f"{MARKER_PREFIX}{clean}{MARKER_SUFFIX}"


def _clean_text(text: str, *, max_len: int = 240) -> str:
    """Collapse whitespace, neutralize Markdown/HTML/@mentions and bare URLs, and bound length."""
    s = " ".join(str(text).split())
    s = s.replace("<!--", "").replace("-->", "").replace("<", "&lt;").replace(">", "&gt;")
    # Escape backslashes before adding escapes below, so an untrusted backslash
    # cannot cancel one of them (CommonMark backslash escapes).
    s = s.replace("\\", "\\\\")
    # Strip backticks before the mention pass: an unpaired literal backtick
    # would otherwise let a following @handle resolve as a live mention.
    s = s.replace("`", "")
    # Defuse Markdown links and images from untrusted text.
    s = s.replace("[", "\\[").replace("]", "\\]").replace("!", "\\!")
    # Neutralize every @handle, regardless of what precedes it.
    s = re.sub(r"@([A-Za-z0-9_-]+)", r"`@\1`", s)

    # GitHub turns a bare URL or a www address into a link even when the rest
    # of the line is escaped; a code span renders it as literal text. Trailing
    # punctuation stays outside the span, as GitHub's autolinker leaves it.
    def _literal_url(m):
        found = m.group(0).rstrip(".,;:!?)]}'\"")
        return f"`{found}`{m.group(0)[len(found) :]}"

    s = re.sub(r"https?://[^\s`]+|www\.[^\s`]+", _literal_url, s)
    if len(s) > max_len:
        cut = s[: max_len - 3]
        if cut.count("`") % 2:
            # Never truncate inside a mention code span, leaving its opener
            # dangling and the mention live.
            cut = cut[: cut.rfind("`")]
        s = cut + "..."
    return s


def _clean_path(path: str) -> str:
    return re.sub(r"[`\r\n<>]", "", str(path or "").strip())


def _witness_preview(wit_text: str, *, max_len: int = 120) -> str:
    """Bound a witness preview for rendering inside a Markdown code span.

    Every render site wraps this in backticks, so strip any untrusted backticks
    to keep that span closed and inert.
    """
    s = " ".join(str(wit_text).split()).replace("`", "")
    if len(s) > max_len:
        return s[: max_len - 3] + "..."
    return s


def _add_finding(
    findings: list[dict[str, Any]],
    *,
    category: str,
    severity: str,
    check: str,
    summary: str,
    fix: str,
    path: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    item: dict[str, Any] = {
        "category": category,
        "severity": severity,
        "check": check,
        "path": _clean_path(path) if path else None,
        "summary": summary,
        "fix": fix,
    }
    if details:
        item["details"] = details
    findings.append(item)


def _re_stage_command(path: str | None, found_d: int | None) -> str:
    target = _clean_path(path) if path else "codes/<slug>.json"
    d_hint = f" (new claimed distance `d = {found_d}`)" if found_d is not None else ""
    if found_d is not None and found_d < 2:
        return (
            f"The found logical has weight `{found_d} < 2`, which is below the board's `d >= 2` floor; "
            f"this code cannot be submitted to the leaderboard (`SUBMIT.md`)."
        )
    return (
        f"Update `{target}` with the lighter logical witness{d_hint} — e.g. re-run "
        f"`uv run --extra research python research/kit/coordination.py gate <staged.json> --restage-on-tighten` "
        f"and re-submit via `./qldpc submit <restaged.json> --authors <@handle>`."
    )


def _revise_command(path: str | None, wit_text: str | None) -> str | None:
    """Return the ``./qldpc revise`` line for a refuted board entry, or None when it cannot be built safely.

    The log is untrusted text and the line is one a reader pastes into a
    shell, so it is rebuilt from a path of the entry shape and from integers,
    never quoted from the log.
    """
    m = re.fullmatch(r"codes/([0-9]+-[0-9]+-[0-9]+(?:-[a-z0-9]+)?)\.json", str(path or ""))
    if not m or not wit_text or len(wit_text) > 20_000:
        return None
    ints = r"\[\s*(?:[0-9]{1,6}(?:\s*,\s*[0-9]{1,6})*)?\s*\]"  # not \d, which takes other scripts' digits
    text = wit_text.strip()
    pair = re.fullmatch(rf"\{{\s*['\"]X['\"]\s*:\s*({ints})\s*,\s*['\"]Z['\"]\s*:\s*({ints})\s*\}}", text)
    if pair:
        x, z = (",".join(re.findall(r"[0-9]+", part)) for part in pair.groups())
        witness = f'\'{{"X":[{x}],"Z":[{z}]}}\'' if x or z else None
    elif re.fullmatch(ints, text):
        witness = ",".join(re.findall(r"[0-9]+", text))
    else:
        return None
    return f"./qldpc revise codes/{m.group(1)}.json --witness {witness} --handle YOUR_HANDLE" if witness else None


def _refutation_fix(path: str | None, found_d: int, wit_text: str | None) -> str:
    """Say how to correct a refuted distance: the exact command when the log gave the witness."""
    command = _revise_command(path, wit_text) if found_d >= 2 else None
    if command is None:
        return _re_stage_command(path, found_d)
    return (
        f"On this branch, run `{command}`. It checks the witness, says whether the code still advances the board, "
        f"and refiles the entry at `d <= {found_d}`. The gate stops at the first lighter logical it meets, so the "
        "distance may be lower still: run `./qldpc preflight --gate` before pushing. If you are not a listed author "
        "of the entry, add `--samples N`, the search samples spent: a correction of someone else's entry must record "
        "them."
    )


def parse_gate_log(text: str) -> list[dict[str, Any]]:
    """Extract refutation and gate-failure records from ``gate_changed.py`` output."""
    findings: list[dict[str, Any]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m_code = _CODE_REFUTE_RE.match(line)
        if m_code:
            path = _clean_path(m_code.group("path"))
            method = _clean_path(m_code.group("method"))
            found = int(m_code.group("found"))
            claimed = int(m_code.group("claimed"))
            wit = raw_wit = None
            if i + 1 < len(lines):
                mw = _WITNESS_RE.match(lines[i + 1])
                if mw:
                    raw_wit = mw.group("wit")
                    wit = _witness_preview(raw_wit)
                    i += 1
            summary = (
                f"Distance refuted on `{path}` by `{method}`: found weight-{found} logical < claimed `d = {claimed}`."
            )
            if wit:
                summary += f" Witness: `{wit}`."
            # several searches (the deep stage's jobs) can refute one entry: keep the lightest logical only
            earlier = [
                f for f in findings if f["category"] == "code_distance_refuted" and f["path"] == _clean_path(path)
            ]
            if earlier and earlier[0]["details"]["found_d"] <= found:
                i += 1
                continue
            for f in earlier:
                findings.remove(f)
            _add_finding(
                findings,
                category="code_distance_refuted",
                severity="error",
                check="verify / distance gate",
                path=path,
                summary=summary,
                fix=_refutation_fix(path, found, raw_wit),
                details={"method": method, "found_d": found, "claimed_d": claimed, "witness": wit},
            )
            i += 1
            continue

        m_circ = _CIRCUIT_REFUTE_RE.match(line)
        if m_circ:
            path = _clean_path(m_circ.group("path"))
            side = _clean_path(m_circ.group("side"))
            found = int(m_circ.group("found"))
            claimed = int(m_circ.group("claimed"))
            wit = None
            if i + 1 < len(lines):
                mw = _WITNESS_RE.match(lines[i + 1])
                if mw:
                    wit = _witness_preview(mw.group("wit"))
                    i += 1
            summary = (
                f"Circuit distance refuted on `{path}` (`{side}` memory): "
                f"found weight-{found} undetected fault set < claimed `d_circ = {claimed}`."
            )
            if wit:
                summary += f" DEM witness: `{wit}`."
            _add_finding(
                findings,
                category="circuit_distance_refuted",
                severity="error",
                check="verify / circuit gate",
                path=path,
                summary=summary,
                fix=(
                    f"Lower `circuit.{side}.d_circ` in `{path}` to `{found}` (or fix the syndrome-extraction "
                    f"circuit under `circuits/<slug>/`) and re-verify locally before pushing."
                ),
                details={"side": side, "found_d_circ": found, "claimed_d_circ": claimed, "witness": wit},
            )
            i += 1
            continue

        m_fail = _GATE_FAIL_RE.match(line)
        if m_fail:
            path = _clean_path(m_fail.group("path"))
            stage = _clean_path(m_fail.group("stage"))
            stage_label = _clean_text(m_fail.group("stage"), max_len=60)
            detail = _clean_text(m_fail.group("detail"))
            _add_finding(
                findings,
                category="gate_stage_failed",
                severity="error",
                check=f"verify / {stage_label}",
                path=path,
                summary=f"Gate stage `{stage}` failed closed on `{path}`: {detail}",
                fix=(
                    "Re-run locally with `uv run python verify/gate_changed.py` to inspect the failure; "
                    "if this is an external searcher error (e.g. Sisyphus/DEM), request maintainer review."
                ),
                details={"stage": stage},
            )
        i += 1
    return findings


def analyze_receipt(
    receipt: dict[str, Any], *, seen_code_refutes: set[str], seen_circ_refutes: set[tuple[str, str]]
) -> list[dict[str, Any]]:
    """Extract findings from one receipt JSON produced by ``verify/build_receipt.py``."""
    findings: list[dict[str, Any]] = []
    sub = receipt.get("submission") or {}
    path = _clean_path(sub.get("path") or "")
    tv = receipt.get("trusted_validation") or {}
    gate = tv.get("distance_gate") or {}
    comp = receipt.get("computed") or {}
    dedup = receipt.get("deduplication") or {}
    frontier = receipt.get("frontier") or {}
    prov = receipt.get("provenance") or {}
    routing = receipt.get("routing") or {}
    reasons = [str(r) for r in (routing.get("reasons") or [])]
    reason_text = ", ".join(_clean_text(r, max_len=80) for r in reasons[:6]) or "see log"

    if tv.get("structural_result") == "failed":
        _add_finding(
            findings,
            category="structural_verify_failed",
            severity="error",
            check="verify / structural check",
            path=path or None,
            summary=(f"Structural verification failed for `{path or 'submission'}` (labels: {reason_text})."),
            fix=(
                f"Run `uv run python verify/validate_candidate.py {path or '<path>'}` locally to see the exact "
                "schema/commutation/weight/witness errors and fix them before pushing."
            ),
        )

    claimed_d = comp.get("d")
    if gate.get("refuted") and path not in seen_code_refutes:
        circ = gate.get("circuit") or {}
        circ_hits = circ.get("hits") or {}
        # Emit circuit refutations from receipt if not already extracted from gate log.
        for side, hit in sorted(circ_hits.items()):
            side_label = _clean_path(str(side))
            if (path, side_label) in seen_circ_refutes:
                continue
            found_c = hit.get("found")
            claimed_c = hit.get("claimed")
            found_text = _clean_text(str(found_c), max_len=40)
            claimed_text = _clean_path(str(claimed_c))
            _add_finding(
                findings,
                category="circuit_distance_refuted",
                severity="error",
                check="verify / circuit gate",
                path=path or None,
                summary=(
                    f"Circuit distance refuted on `{path}` (`{side_label}` memory): "
                    f"found weight-{found_text} undetected fault set < claimed `d_circ = {claimed_text}`."
                ),
                fix=(
                    f"Lower `circuit.{side_label}.d_circ` in `{path}` to `{found_text}` (or fix the Stim circuit) "
                    "and re-verify locally."
                ),
                details={"side": side_label, "found_d_circ": found_c, "claimed_d_circ": claimed_c},
            )
            seen_circ_refutes.add((path, side_label))

        # If code-level refutation happened (not solely circuit hits):
        if not circ_hits or gate.get("short_circuited_by"):
            stage = _clean_path(gate.get("short_circuited_by") or "RIS")
            _add_finding(
                findings,
                category="code_distance_refuted",
                severity="error",
                check="verify / distance gate",
                path=path or None,
                summary=(
                    f"Distance refuted on `{path}` by `{stage}` "
                    f"(claimed `d = {claimed_d}` on `[[{comp.get('n')},{comp.get('k')},{claimed_d}]]`)."
                ),
                fix=_re_stage_command(path or None, None),
                details={"stage": stage, "claimed_d": claimed_d},
            )
            if path:
                seen_code_refutes.add(path)

    for key in ("sisyphus", "sisyphus_second"):
        sis = gate.get(key) or {}
        if sis.get("failed"):
            _add_finding(
                findings,
                category="gate_stage_failed",
                severity="error",
                check=f"verify / {key}",
                path=path or None,
                summary=f"Stage `{key}` failed closed on `{path}`: {_clean_text(sis.get('failed'))}",
                fix=(
                    "Check the verify job log for the Sisyphus error; this fails closed "
                    "and requires re-run or maintainer review."
                ),
            )

    if dedup.get("duplicate") or "duplicate" in reasons:
        matches = dedup.get("matches") or dedup.get("exact_match") or []
        match_str = ", ".join(f"`{_clean_path(m)}`" for m in (matches if isinstance(matches, list) else [matches])[:5])
        _add_finding(
            findings,
            category="duplicate_code",
            severity="error",
            check="verify / deduplication",
            path=path or None,
            summary=f"`{path}` is a duplicate of an existing board entry" + (f" ({match_str})." if match_str else "."),
            fix=(
                "Drop this duplicate or verify canonical equivalence with "
                "`uv run python research/kit/dedup_submissions.py`."
            ),
        )

    if dedup.get("wl_equivalent") or any("wl" in r.lower() for r in reasons):
        _add_finding(
            findings,
            category="wl_equivalent_warning",
            severity="warning",
            check="verify / deduplication",
            path=path or None,
            summary=(
                f"`{path}` shares a Weisfeiler-Leman Tanner-graph signature with an existing "
                "board entry (routed to maintainer review)."
            ),
            fix=(
                "Check whether the code is genuinely non-isomorphic; if so, document "
                "the distinction in `notes/<slug>.md`."
            ),
        )

    if frontier.get("board_advancing") is False:
        doms = frontier.get("dominated_by") or []
        dom_str = ", ".join(f"`{_clean_path(d)}`" for d in doms[:5])
        _add_finding(
            findings,
            category="dominated_code",
            severity="warning",
            check="verify / frontier",
            path=path or None,
            summary=(
                f"`{path}` is dominated in cell `{_clean_path(frontier.get('cell'))}`"
                + (f" by {dom_str}." if dom_str else ".")
            ),
            fix=(
                "Dominated codes are not board-advancing (`AGENTS.md`). Only submit as a documented non-frontier "
                "record (`./qldpc submit --allow-non-frontier`) if it adds distinct scientific value."
            ),
        )

    model_val = (prov.get("model") or {}).get("value") if isinstance(prov.get("model"), dict) else prov.get("model")
    if model_val is None or (isinstance(model_val, str) and not model_val.strip()):
        _add_finding(
            findings,
            category="missing_model_provenance",
            severity="warning",
            check="provenance / SUBMIT.md",
            path=path or None,
            summary=f"`{path}` has no `provenance.model` recorded.",
            fix='Set `provenance.model` in the code JSON to the exact model and version that produced the code, or `"human"` only if a person produced it (never `"none"` or a harness name; see `SUBMIT.md`).',
        )

    return findings


def analyze_verdict(verdict: dict[str, Any], *, seen_code_refutes: set[str]) -> list[dict[str, Any]]:
    """Extract findings from a ``validate_candidate.py`` or ``coordination.py gate`` verdict JSON."""
    findings: list[dict[str, Any]] = []
    cand = verdict.get("candidate") or {}
    gates = verdict.get("gates") or {}
    path = _clean_path(verdict.get("path") or cand.get("path") or "")

    v_gate = gates.get("verify") or {}
    if v_gate.get("ok") is False:
        errs = v_gate.get("errors") or []
        err_preview = "; ".join(_clean_text(e, max_len=120) for e in errs[:4])
        _add_finding(
            findings,
            category="structural_verify_failed",
            severity="error",
            check="validate_candidate / verify",
            path=path or None,
            summary=f"Structural validation failed: {err_preview or 'see verdict JSON'}.",
            fix=(
                "Fix the reported check/schema/witness errors and re-run "
                "`uv run python verify/validate_candidate.py <path>`."
            ),
        )

    r_gate = gates.get("refute") or {}
    if r_gate.get("refuted") and path not in seen_code_refutes:
        found = r_gate.get("found_weight") or r_gate.get("found_d")
        claimed = cand.get("d")
        detail = _clean_text(r_gate.get("detail") or "")
        _add_finding(
            findings,
            category="code_distance_refuted",
            severity="error",
            check="validate_candidate / refute",
            path=path or None,
            summary=(
                f"Distance refuted (claimed `d = {claimed}`"
                + (f", found weight-{found}" if found is not None else "")
                + (f"): {detail}" if detail else ").")
            ),
            fix=_re_stage_command(path or None, int(found) if isinstance(found, int) else None),
            details={"found_d": found, "claimed_d": claimed},
        )
        if path:
            seen_code_refutes.add(path)

    return findings


def parse_pr_checks_log(text: str) -> list[dict[str, Any]]:
    """Extract actionable findings from ``pr-checks`` or local preflight stdout/stderr."""
    findings: list[dict[str, Any]] = []
    seen_cats: set[str] = set()

    def _once(category: str, *, check: str, summary: str, fix: str, path: str | None = None) -> None:
        if category in seen_cats:
            return
        seen_cats.add(category)
        _add_finding(findings, category=category, severity="error", check=check, path=path, summary=summary, fix=fix)

    lines = text.splitlines()

    # 1. codes format
    fmt_hits = [
        ln
        for ln in lines
        if "written on one line" in ln or "check_codes_format.py --fix" in ln or "not canonical" in ln
    ]
    if fmt_hits:
        _once(
            "codes_format_failed",
            check="pr-checks / codes format",
            summary=f"Code JSON formatting mismatch: {_clean_text(fmt_hits[0])}",
            fix="Run `python3 verify/check_codes_format.py --fix` and commit the reformatted `codes/*.json`.",
        )

    # 2. added blobs (.dem or oversize). The phrases match check_added_blobs.py's
    # own output (``a .dem file; ...``, ``<n> bytes, over the <cap>-byte cap ...``),
    # which is what CI logs actually contain (issue #9011).
    blob_hits = [
        ln
        for ln in lines
        if (
            ".dem" in ln
            and (
                "banned" in ln.lower()
                or "refused" in ln.lower()
                or "forbidden" in ln.lower()
                or "FAIL" in ln
                or "a .dem file" in ln
            )
        )
        or re.search(r"over the (?:[\d,]+-byte )?cap\b", ln, re.I)
        or ("exceeds" in ln.lower() and "size" in ln.lower())
    ]
    if blob_hits:
        _once(
            "added_blobs_failed",
            check="pr-checks / added blobs",
            summary=f"Disallowed or oversized blob added: {_clean_text(blob_hits[0])}",
            fix=(
                "Remove committed `.dem` files (CI derives DEMs from `.stim`) and keep "
                "every added file under the size cap."
            ),
        )

    # 3. prose / citations / staging dir / model / scaffolding / authorship
    prose_hits = [
        ln
        for ln in lines
        if any(
            tok in ln
            for tok in (
                "research/candidates/",
                "does not resolve",
                "unresolved path",
                "scaffolding",
                "pr-author",
                "provenance.authors",
                "fieldnote",
                "check_prose",
            )
        )
        and (
            "FAIL" in ln
            or "ERROR" in ln
            or "error" in ln.lower()
            or "forbidden" in ln.lower()
            or "missing" in ln.lower()
            or "does not resolve" in ln
        )
    ]
    if prose_hits:
        _once(
            "prose_check_failed",
            check="pr-checks / prose check",
            summary=f"Prose/citation check failed: {_clean_text(prose_hits[0])}",
            fix=(
                "Ensure every cited path exists in this PR's tree, remove any `research/candidates/` references or "
                "drafting scaffolding, and verify locally with `python3 verify/check_prose.py --files notes/<slug>.md`."
            ),
        )

    # 4. tree consistency / orphans
    orphan_hits = [ln for ln in lines if "with no codes/" in ln or "orphan" in ln.lower() and "FAIL" in ln]
    if orphan_hits:
        _once(
            "tree_consistency_failed",
            check="pr-checks / tree consistency",
            summary=f"Orphaned artifact detected: {_clean_text(orphan_hits[0])}",
            fix=(
                "Ensure every note, certificate, LER receipt, and circuit directory matches a "
                "`codes/<slug>.json`, then run `python3 verify/check_tree_consistency.py`."
            ),
        )

    # 5. submission scope / Tier 1 files touched
    scope_hits = [
        ln
        for ln in lines
        if "submission scope" in ln.lower() and ("FAIL" in ln or "refuse" in ln.lower() or "critical" in ln.lower())
    ]
    if scope_hits:
        _once(
            "scope_check_failed",
            check="verify / submission scope",
            summary=f"Submission scope violation: {_clean_text(scope_hits[0])}",
            fix=(
                "Keep code submissions to `codes/`, `circuits/`, `notes/`, `fieldnotes/`, "
                "`repro/`, `certs/` (one concern per PR; do not mix Tier 1 paths)."
            ),
        )

    # 6. family tag
    fam_hits = [
        ln
        for ln in lines
        if "family" in ln.lower()
        and ("mismatch" in ln.lower() or "invalid family" in ln.lower() or "unknown family" in ln.lower())
    ]
    if fam_hits:
        _once(
            "family_tag_failed",
            check="verify / family tags",
            summary=f"Family tag mismatch: {_clean_text(fam_hits[0])}",
            fix=(
                "Use a canonical family tag from `TRACKS.md` / `verify/family_rules.py` "
                "and re-run `python3 verify/check_family_tags.py`."
            ),
        )

    # 7. ruff lint / format on added python files
    ruff_hits = [ln for ln in lines if re.search(r":\d+:\d+:\s+[A-Z]\d{3,4}\b", ln) or "Would reformat:" in ln]
    if ruff_hits:
        _once(
            "ruff_failed",
            check="pr-checks / ruff",
            summary=f"Ruff lint/format check failed on added Python file(s): {_clean_text(ruff_hits[0])}",
            fix=(
                "Run `uv run --only-group dev ruff check --fix <files> && uv run --only-group dev ruff format <files>`."
            ),
        )

    return findings


def diagnose(
    *,
    head_sha: str | None = None,
    receipts: list[dict[str, Any]] | None = None,
    verdict: dict[str, Any] | None = None,
    gate_log: str = "",
    pr_checks_log: str = "",
) -> dict[str, Any]:
    """Build a structured diagnosis dictionary from all supplied CI artifacts."""
    resolved_sha = head_sha
    if not resolved_sha and receipts:
        for r in receipts:
            sha = (r.get("submission") or {}).get("head_sha")
            if sha:
                resolved_sha = str(sha)
                break
    resolved_sha = resolved_sha or "unknown"

    findings: list[dict[str, Any]] = []
    seen_code_refutes: set[str] = set()
    seen_circ_refutes: set[tuple[str, str]] = set()

    if gate_log:
        gate_findings = parse_gate_log(gate_log)
        for item in gate_findings:
            p = item.get("path")
            if item["category"] == "code_distance_refuted" and p:
                seen_code_refutes.add(p)
            elif item["category"] == "circuit_distance_refuted" and p:
                side = (item.get("details") or {}).get("side")
                if side:
                    seen_circ_refutes.add((p, str(side)))
        findings.extend(gate_findings)

    for r in receipts or []:
        findings.extend(analyze_receipt(r, seen_code_refutes=seen_code_refutes, seen_circ_refutes=seen_circ_refutes))

    if verdict:
        findings.extend(analyze_verdict(verdict, seen_code_refutes=seen_code_refutes))

    if pr_checks_log:
        findings.extend(parse_pr_checks_log(pr_checks_log))

    # Stable ordering: errors first, then warnings; preserve discovery order within each tier.
    findings.sort(key=lambda f: 0 if f["severity"] == "error" else 1)

    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings = sum(1 for f in findings if f["severity"] == "warning")
    return {
        "head_sha": resolved_sha,
        "marker": marker_for(resolved_sha),
        "error_count": errors,
        "warning_count": warnings,
        "findings": findings,
    }


def render_markdown(report: dict[str, Any], *, max_items: int = 12) -> str:
    """Render a concise contributor-facing Markdown comment with an idempotent marker."""
    lines = [
        report["marker"],
        "### Submission diagnostic summary",
        "",
    ]
    findings = report.get("findings") or []
    if not findings:
        lines.append(
            "No structured failure pattern was extracted from the provided receipts/logs. "
            "Please inspect the failing check log or run `./qldpc preflight` locally."
        )
        return "\n".join(lines) + "\n"

    err_n = report.get("error_count", 0)
    warn_n = report.get("warning_count", 0)
    head_short = (re.sub(r"[^0-9A-Za-z._-]", "", str(report.get("head_sha") or "")) or "unknown")[:12]
    lines.append(f"Analyzed commit `{head_short}`: **{err_n}** blocking issue(s), **{warn_n}** advisory note(s).")
    lines.append("")

    for idx, f in enumerate(findings[:max_items], 1):
        badge = "Blocking" if f["severity"] == "error" else "Advisory"
        lines.append(f"{idx}. **[{badge}] {f['check']}** — {f['summary']}")
        lines.append(f"   - **How to fix:** {f['fix']}")

    if len(findings) > max_items:
        lines.append("")
        lines.append(
            f"_({len(findings) - max_items} additional finding(s) omitted; "
            "run `./qldpc preflight` locally for the full list.)_"
        )

    lines.extend(
        [
            "",
            "Before pushing your fix, run `./qldpc preflight` locally (and enable `.githooks` via "
            "`git config core.hooksPath .githooks`). See `SUBMIT.md` for submission rules.",
        ]
    )
    return "\n".join(lines) + "\n"


def _load_receipts(receipt_dir: str | None) -> list[dict[str, Any]]:
    if not receipt_dir or not os.path.isdir(receipt_dir):
        return []
    out: list[dict[str, Any]] = []
    for path in sorted(glob.glob(os.path.join(receipt_dir, "**", "*.json"), recursive=True)):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and "receipt_version" in data:
            out.append(data)
    return out


def _read_optional(path: str | None) -> str:
    if not path:
        return ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Diagnose a failed qLDPC submission PR from receipts and logs.")
    ap.add_argument("--head-sha", default=None, help="PR head commit SHA (used for idempotent comment marker).")
    ap.add_argument("--receipt-dir", default=None, help="Directory containing verification receipt JSON files.")
    ap.add_argument(
        "--verdict-json", default=None, help="Path to a validate_candidate / coordination gate verdict JSON."
    )
    ap.add_argument("--gate-log", default=None, help="Path to gate_changed.py stdout/stderr log.")
    ap.add_argument("--pr-checks-log", default=None, help="Path to pr-checks stdout/stderr log.")
    ap.add_argument(
        "--json", action="store_true", dest="as_json", help="Emit compact structured JSON instead of Markdown."
    )
    args = ap.parse_args(argv)

    receipts = _load_receipts(args.receipt_dir)
    verdict = None
    if args.verdict_json:
        with open(args.verdict_json, encoding="utf-8") as fh:
            verdict = json.load(fh)
    report = diagnose(
        head_sha=args.head_sha,
        receipts=receipts,
        verdict=verdict,
        gate_log=_read_optional(args.gate_log),
        pr_checks_log=_read_optional(args.pr_checks_log),
    )
    if args.as_json:
        print(json.dumps(report, indent=1))
    else:
        sys.stdout.write(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
