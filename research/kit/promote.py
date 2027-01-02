r"""promote -- assemble the submission bundle for a candidate the gate has passed.

The gate is fast and the search is the interesting part, but the stretch between
``validate_candidate.py`` returning ``passed: true`` and an open PR is neither:
it is a fixed list of mechanical steps (copy the validated document into
``codes/``, retype the ladder into ``notes/<slug>.md``, fill the PR body's
checklist and frontier section, write the ``repro/<slug>.json`` manifest from
the recipe the candidate was staged with, run the prose check) that has been
rewritten as throwaway shell once per campaign. Issue #2328 measures what that costs and
where it fails: glue that scrapes the CLI's human-oriented output, fails to
parse it, and fails silently.

This module is the same tail with a machine-readable contract. It takes a
validated candidate plus an *evidence record* holding the ladder, the sweep
counts, and the dead ends the campaign already produced, and returns one JSON
report:

    {"schema": "qldpc-promote/1", "ok": true, "slug": "...", "title": "...",
     "branch": "...", "files": {...}, "body_file": "...", "gates": {...},
     "blocked_by": [...], "needs_human": [...], "commands": [...]}

``ok`` is the verdict. Nothing has to be read out of printed prose, so a
batch driver is a loop over ``promote_all`` and a check of one boolean.

What it does NOT do, on purpose:

* **It never weakens a gate.** ``verify/`` is read, never written. Every bundle
  runs the trusted gate (``validate_candidate``, full refutation on a fresh
  seed) on the FINAL document, and then ``verify/check_prose.py`` on the body
  and the files, in that order. A failure is a blocker, and the checker's own
  output is carried into the report verbatim. The one exception is the
  refutation: a fresh verdict ``coordination.py gate`` kept beside the
  candidate, for the same content under the same verifier pin, stands in
  for that search (issue #9071); the board-dependent gates still run, and CI
  runs the whole gate again.
* **It never re-searches for a witness.** The candidate arrives validated and
  its witnesses are already checked by the verifier; searching again is the
  45 minutes issue #2328 measures. Because skipping that search also removes
  the deep pass ``qldpc submit`` would have run, the bundle is refused unless
  the evidence record shows the ladder already spent at least
  ``DEFAULT_MIN_DEEP_TRIALS`` trials per side on a fresh seed and settled
  there: the depth is required, not the repetition. A ladder rung reading
  BELOW the claimed distance is a blocker, not a rounding difference.
* **It never files a dominated code as a frontier claim.** The gate labels
  novelty and never refuses on it: ``passed`` certifies a valid code, and
  ``gates.novelty.board_advancing`` says whether any entry in its track cell
  dominates it. The bundle is refused when that label is false, with the
  dominators named, and there is no opt-in: a dominated code is not packaged
  here. The rule is ``research/kit/frontier.py``'s, shared with
  ``./qldpc submit`` (issue #5700).
* **It never files a distance counting rules out.** Before the gate runs, the
  claim is held against the quantum Singleton and nondegenerate Hamming
  bounds and the Gilbert-Varshamov reference (``research/kit/bounds.py``,
  shared with ``./qldpc submit``). A Singleton violation is refused outright;
  an implausible claim is refused unless ``allow_implausible_distance``
  (``--allow-implausible-distance``); a suspect one is listed under
  ``needs_human``.
* **It never runs git or gh.** Publication authorization is a human's, per
  ``AGENTS.md``; the report carries the exact command sequence and
  ``--script`` writes it out, so no campaign has to invent one again.
* **It does not generate the circuit tier.** ``./qldpc submit`` does that, and
  a candidate that should carry circuits is reported as needing one rather
  than quietly shipped without.

Usage::

    uv run --frozen python research/kit/promote.py plan.json [plan2.json ...] \
        --authors @handle --json bundles.json --script open-prs.sh

A *plan* is ``{"candidate": "<path to the validated JSON>", "evidence": {...}}``
or a list of those. ``EVIDENCE_REQUIRED`` names the fields the note cannot be
written without; they are the research judgment the tool has no way to derive.
"""

import argparse
import copy
import datetime
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import types

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
for _rel in ("verify", "site", "cli", os.path.join("research", "kit")):
    _p = os.path.join(_ROOT, _rel)
    if _p not in sys.path:
        sys.path.insert(0, _p)

import attribution  # noqa: E402
import board_memo  # noqa: E402
import bounds  # noqa: E402
import check_codes_format  # noqa: E402
import check_derived  # noqa: E402
import check_prose  # noqa: E402
import coordination  # noqa: E402
import equivalence  # noqa: E402
import escalation  # noqa: E402
import frontier  # noqa: E402
import peer_audit  # noqa: E402
import prescreen  # noqa: E402
import qldpc as cli  # noqa: E402
import qldpc_verify  # noqa: E402
import rebuild  # noqa: E402
import side_depth  # noqa: E402
import validate_candidate as gate  # noqa: E402
from submit import (  # noqa: E402
    construction_stage,
    external_source,
    read_recipe,
    recipe_from_spec,
    write_repro_manifest,
)

try:
    import jsonschema
except ImportError:  # pragma: no cover
    jsonschema = None

REPORT_SCHEMA = "qldpc-promote/1"

# cli/qldpc.py's --fast-trials default is 2,000,000 accelerator trials shared
# across the two sides, on top of 20,000 RIS trials per side. Reusing the
# validated witness skips that pass, so the ladder has to have already paid for
# it: half the shared budget is the matching per-side depth.
SUBMIT_FAST_TRIALS = 2_000_000
DEFAULT_MIN_DEEP_TRIALS = SUBMIT_FAST_TRIALS // 2

# notes/<slug>.md is capped by cli/qldpc.py at the same size.
NOTE_CAP_BYTES = 10 * 1024

# The evidence a note cannot be written without. Each is research judgment or a
# measurement only the campaign has; nothing here is derivable from the
# document, which is exactly why these stay inputs.
EVIDENCE_REQUIRED = ("headline", "direction", "searched", "ladder", "frontier", "reproduction")

EVIDENCE_KEYS = EVIDENCE_REQUIRED + (
    "ladder_note",
    "dead_ends",
    "tools",
    "peer_audit",
    "construction",
    "derived_from",
    "references",
    "equivalence",
    "budget",
)

# provenance.construction as cli/qldpc.py defaults it: present, and says nothing.
_CLI_DEFAULT_CONSTRUCTION = "contributed via qldpc submit"


class PromoteError(ValueError):
    """An input this module will not build a bundle from."""


# ----------------------------------------------------------------------------
# inputs
# ----------------------------------------------------------------------------
def load_plan(path):
    """Read a plan file and return its list of ``(candidate_doc, evidence, recipe, candidate_path)``.

    ``recipe`` is the plan's own ``recipe`` key when it has one, else the spec
    ``submit.save_submission`` kept beside a candidate given by path
    (``<stem>.recipe.json``), else None; it becomes ``repro/<slug>.json`` in
    the bundle (issue #2955, item 3). ``candidate_path`` is None for a
    candidate given inline; with one, a fresh verdict ``coordination.py gate``
    kept beside it can spare the gate's refutation (issue #9071).
    """
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    plans = raw if isinstance(raw, list) else [raw]
    out = []
    for i, plan in enumerate(plans):
        if not isinstance(plan, dict) or "candidate" not in plan:
            raise PromoteError(f"{path}[{i}]: a plan needs a 'candidate' key")
        cand = plan["candidate"]
        recipe = plan.get("recipe")
        cand_path = None
        if isinstance(cand, str):
            cand_path = cand if os.path.isabs(cand) else os.path.join(os.path.dirname(os.path.abspath(path)), cand)
            if not os.path.exists(cand_path):
                cand_path = os.path.join(_ROOT, cand)
            with open(cand_path, encoding="utf-8") as f:
                cand = json.load(f)
            if recipe is None:
                recipe = read_recipe(cand_path)
        out.append((cand, plan.get("evidence") or {}, recipe, cand_path))
    return out


def check_evidence(evidence):
    """Return the list of evidence problems ([] means usable)."""
    problems = []
    unknown = sorted(set(evidence) - set(EVIDENCE_KEYS))
    if unknown:
        problems.append(f"unknown evidence key(s) {unknown}; allowed: {list(EVIDENCE_KEYS)}")
    for key in EVIDENCE_REQUIRED:
        value = evidence.get(key)
        if value is None or (isinstance(value, str) and not value.strip()) or (isinstance(value, list) and not value):
            problems.append(f"evidence.{key} is required and is empty")
    return problems


# ----------------------------------------------------------------------------
# the confirmation ladder
# ----------------------------------------------------------------------------
def ladder_facts(rungs, claimed_d):
    """Summarize a confirmation ladder against the distance the document claims.

    ``rungs`` is the ladder oldest first, in the form ``escalation.norm_rung``
    accepts. ``flat_fresh_rungs_at_best`` counts the trailing fresh-seed rungs
    that agree with the cumulative best bound, the same way
    ``escalation.rung_brief`` does, so the escalation gate and this one read one
    ladder the same way.
    """
    rungs = [escalation.norm_rung(r) for r in rungs]
    if not rungs:
        raise PromoteError("evidence.ladder needs at least one rung")
    best = min(r["d"] for r in rungs)
    fresh = [r for r in rungs if r["fresh"]]
    flat = 0
    for r in reversed(fresh):
        if r["d"] == best:
            flat += 1
        else:
            break
    return {
        "rungs": rungs,
        "cumulative_best_bound": best,
        "claimed_d": int(claimed_d),
        "reads_below_claim": best < int(claimed_d),
        "flat_fresh_rungs_at_best": flat,
        "deepest_fresh_trials": max((r["trials"] for r in fresh), default=0),
        "trials_spent": sum(r["trials"] for r in rungs),
        "fresh_rungs_total": len(fresh),
    }


def ladder_blockers(facts, min_deep_trials):
    """Return the reasons this ladder cannot stand in for the skipped re-search."""
    out = []
    if facts["reads_below_claim"]:
        out.append(
            f"the ladder's best reading is d <= {facts['cumulative_best_bound']} "
            f"but the document claims d = {facts['claimed_d']}: repackage the "
            f"candidate at the reading the ladder actually reached"
        )
    if facts["deepest_fresh_trials"] < min_deep_trials:
        out.append(
            f"deepest fresh-seed rung is {facts['deepest_fresh_trials']:,} "
            f"trials per side, below the {min_deep_trials:,} this module "
            f"requires before it will reuse a witness instead of re-searching; "
            f"run a deeper rung, or package with ./qldpc submit, which searches "
            f"again itself"
        )
    if facts["flat_fresh_rungs_at_best"] < escalation.MIN_FLAT_RUNGS:
        out.append(
            f"only {facts['flat_fresh_rungs_at_best']} fresh-seed rung(s) agree "
            f"at d <= {facts['cumulative_best_bound']}; "
            f"{escalation.MIN_FLAT_RUNGS} are required before the bound counts "
            f"as settled (research/kit/escalation.py)"
        )
    return out


# ----------------------------------------------------------------------------
# the document
# ----------------------------------------------------------------------------
def candidate_slug(doc):
    """Return the board slug ``n-k-d`` for a submission document."""
    return f"{doc['n']}-{doc['k']}-{doc['distance']['d']}"


# The revision rules (axes, same code, strict improvement, the next free
# suffix) are ``./qldpc submit``'s, called here so the two cannot drift.


def _revision_info(new, old, code_rel):
    status = cli._compare_status_doc(new, old)
    n_n, k_n, d_n, w_n = cli._code_axes_doc(new)
    n_o, k_o, d_o, w_o = cli._code_axes_doc(old)
    same = cli._same_code_doc(new, old)
    if same and n_n == n_o and k_n == k_o and w_n == w_o and d_n <= d_o and d_n != d_o:
        status = "strictly better"
    return {
        "is_revision": True,
        "existing": code_rel,
        "same_code": same,
        "comparison": status,
        "old_axes": [n_o, k_o, d_o, w_o],
        "new_axes": [n_n, k_n, d_n, w_n],
    }


_LANE_PLACEHOLDER = re.compile(r"(?i)@lane[-_][\w-]*")


def _lane_placeholders(node, path="doc"):
    """Return every '@lane-*' placeholder handle under ``node``.

    Each is given as ``"<handle> at <path>"``. A campaign's lane handle is not a GitHub
    login and must not reach provenance.authors or witness found_by; CI's
    authorship check rejects the whole PR for it, so refuse here instead.
    """
    found = []
    if isinstance(node, dict):
        for key, value in node.items():
            found += _lane_placeholders(value, f"{path}.{key}")
    elif isinstance(node, (list, tuple)):
        for i, value in enumerate(node):
            found += _lane_placeholders(value, f"{path}[{i}]")
    elif isinstance(node, str):
        m = _LANE_PLACEHOLDER.search(node)
        if m:
            found.append(f"{m.group(0)} at {path}")
    return found


def _board_entry(root, slug):
    """Return ``root``'s codes/<slug>.json, or None when it has none."""
    try:
        with open(os.path.join(root, "codes", f"{slug}.json"), encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def build_doc(candidate, evidence, facts, *, authors=None, date=None):
    """Return the document to submit: the validated candidate plus its provenance.

    Nothing about the code changes. What is filled in is the provenance the note
    states anyway (construction, references, the deepest per-side RIS budget, the
    equivalence finding), so the two cannot disagree and neither is retyped.
    """
    doc = copy.deepcopy(candidate)
    prov = dict(doc.get("provenance") or {})
    if authors:
        prov["authors"] = list(authors)
    if not prov.get("authors"):
        raise PromoteError("no authors: pass --authors or set provenance.authors")
    _placeholders = _lane_placeholders(prov["authors"])
    if _placeholders:
        raise PromoteError(
            "provenance.authors carries a lane placeholder ("
            + ", ".join(_placeholders)
            + "); pass --authors @handle with the submitter's GitHub login"
        )
    author_problems = attribution.authors_problems(prov.get("authors"), prov.get("model"))
    if author_problems:
        author, why = author_problems[0]
        raise PromoteError(f"provenance.authors: {why} (offending value {author!r})")
    construction = (evidence.get("construction") or "").strip() or (prov.get("construction") or "").strip()
    if not construction or construction == _CLI_DEFAULT_CONSTRUCTION:
        raise PromoteError(
            "provenance.construction is the schema's own required field and is "
            "empty or still the CLI placeholder; set evidence.construction to "
            "how the code was actually built (family, polynomials, search)"
        )
    prov["construction"] = construction
    if evidence.get("references"):
        prov["references"] = list(evidence["references"])
    if evidence.get("derived_from"):
        prov["derived_from"] = dict(evidence["derived_from"])  # the parent and operation (issue #19522)
    tools = evidence.get("tools") or {}
    candidate_model = prov.get("model")
    tools_model = tools.get("model")
    if candidate_model:
        # The candidate's own provenance is the authority on what produced the
        # code; a promoter's evidence record must not replace it. A genuine
        # disagreement is refused before writing (see promote()).
        canonical = attribution.canonical_model(candidate_model)
        if canonical:
            prov["model"] = canonical
    elif tools_model:
        canonical = attribution.canonical_model(tools_model)
        if canonical:
            prov["model"] = canonical
    hint = attribution.model_harness_hint(candidate_model if candidate_model else tools_model)
    if tools.get("harness"):
        prov["harness"] = tools["harness"]
    elif hint and not str(prov.get("harness") or "").strip():
        prov["harness"] = hint
    if evidence.get("equivalence"):
        prov["notes"] = evidence["equivalence"]
    prov.setdefault("origin", "submission")
    prov["date"] = date or prov.get("date") or datetime.date.today().isoformat()

    budget = dict(evidence.get("budget") or {})
    budget["ris_trials_per_side"] = facts["deepest_fresh_trials"]
    prov["search_budget"] = budget
    doc["provenance"] = prov
    _placeholders = _lane_placeholders(doc)
    if _placeholders:
        raise PromoteError(
            "lane placeholder in the submission document: "
            + "; ".join(_placeholders[:6])
            + "; replace it with the submitter's @handle"
        )
    # search_budget is a schema 0.3 field; an older declared version would make
    # the document invalid against its own schema.
    if str(doc.get("schema_version", "0.1")) < "0.3":
        doc["schema_version"] = "0.3"
    return doc


# ----------------------------------------------------------------------------
# the research note
# ----------------------------------------------------------------------------
NOTE_WIDTH = 78


def _wrap(text, width=NOTE_WIDTH):
    """Hard-wrap prose, leaving fenced code, tables, and indented blocks alone.

    The notes on the board are wrapped; one paragraph on one very long line is
    the same markdown but is not reviewable in a diff.
    """
    out, buf, fenced = [], [], False

    def flush():
        if buf:
            out.extend(textwrap.wrap(" ".join(buf), width=width, break_long_words=False, break_on_hyphens=False))
            buf.clear()

    for ln in text.strip().split("\n"):
        if ln.strip().startswith("```"):
            flush()
            fenced = not fenced
            out.append(ln)
        elif (
            fenced
            or not ln.strip()
            or ln.startswith(("|", "    ", "\t"))
            or ln.lstrip().startswith(("- ", "* ", "> ", "#"))
        ):
            flush()
            out.append(ln)
        else:
            buf.append(ln.strip())
    flush()
    return "\n".join(out)


def _bullets(items):
    # A plan may carry one dead end as a bare string; iterating it would render
    # one bullet per character (the note reads as a vertical word). Treat a
    # string as a one-item list, and any other non-iterable as its str().
    if isinstance(items, str):
        items = [items]
    elif not isinstance(items, (list, tuple)):
        items = [str(items)]
    return "\n".join(
        textwrap.fill(
            f"- {str(x).strip()}",
            width=NOTE_WIDTH,
            subsequent_indent="  ",
            break_long_words=False,
            break_on_hyphens=False,
        )
        for x in items
    )


def _confidence_line(doc):
    dist = doc["distance"]
    sides = [s for s in ("X", "Z", "P") if s in dist]
    claims = []
    for s in sides:
        conf = dist[s].get("confidence", "upper_bound")
        rel = "d =" if conf == "exact" else "d <="
        claims.append(f"{s}: {rel} {dist[s]['value']} ({conf})")
    return ", ".join(claims)


def _tools_paragraph(doc, evidence):
    tools = evidence.get("tools") or {}
    prov = doc.get("provenance") or {}
    parts = []
    model = prov.get("model") or tools.get("model")
    harness = tools.get("harness") or prov.get("harness")
    if model:
        parts.append(f"Model: {model}" + (f" ({harness})" if harness else "") + ".")
    elif harness:
        parts.append(f"Harness: {harness}.")
    if tools.get("modules"):
        parts.append("Repo tooling: " + ", ".join(f"`{m}`" for m in tools["modules"]) + ".")
    parts.append(
        "The local verdict is `verify/validate_candidate.py`; the bundle was assembled by `research/kit/promote.py`."
    )
    if tools.get("compute"):
        parts.append(f"Compute: {tools['compute']}.")
    return " ".join(parts)


def note_markdown(doc, evidence, facts):
    """Render ``notes/<slug>.md`` in the ``notes/TEMPLATE.md`` section order.

    The ladder table, the distance claim, the model line, and the header's
    ``[[n,k,d]]`` are all read off the document and the evidence record, so the
    three things that used to be retyped per candidate (and that
    ``verify/check_prose.py`` rejects when they drift) cannot drift.
    """
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
    lines = [
        f"# [[{n},{k},{d}]] {evidence['headline'].strip()}",
        "",
        "## Direction & hypothesis",
        "",
        _wrap(evidence["direction"]),
        "",
        "## What was searched",
        "",
        _wrap(evidence["searched"]),
        "",
        "## Evidence trail",
        "",
        _wrap(
            "Confirmation ladder for the submitted code, each rung a "
            "fresh seed unless marked otherwise, reading the lightest "
            "logical found:"
        ),
        "",
        "| budget (trials/side) | lightest logical |",
        "| ---: | ---: |",
    ]
    for r in facts["rungs"]:
        label = f" ({r['label']})" if r["label"] else ""
        held = "" if r["fresh"] else " (same seed)"
        lines.append(f"| {r['trials']:,}{label}{held} | {r['d']} |")
    lines += [
        "",
        _wrap(
            f"{facts['flat_fresh_rungs_at_best']} fresh-seed rung(s) "
            f"agree at the best bound, the deepest of them at "
            f"{facts['deepest_fresh_trials']:,} trials per side. The "
            f"submitted witness reproduces it: "
            f"{_confidence_line(doc)}."
        ),
    ]
    if evidence.get("peer_audit"):
        audit = evidence["peer_audit"]
        if isinstance(audit, dict):
            detail = audit.get("decision", "")
            if audit.get("trials"):
                detail += f" (matched depth: {int(audit['trials']):,} trials, seeds {audit.get('seeds', 'unrecorded')})"
        else:
            detail = str(audit)
        lines += ["", _wrap(f"Matched-depth peer audit (`research/audits/leader_audit.py` pair): {detail.strip()}")]
    if evidence.get("ladder_note"):
        lines += ["", _wrap(evidence["ladder_note"])]
    lines += ["", "## Dead ends", ""]
    lines.append(_bullets(evidence["dead_ends"]) if evidence.get("dead_ends") else "None recorded for this candidate.")
    lines += [
        "",
        "## Tools",
        "",
        _wrap(_tools_paragraph(doc, evidence)),
        "",
        "## Reproduction",
        "",
        _wrap(evidence["reproduction"]),
        "",
    ]
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# the pull request body
# ----------------------------------------------------------------------------
def _descriptor_args(doc, evidence):
    return types.SimpleNamespace(
        construction=(doc.get("provenance") or {}).get("construction", "") or evidence.get("headline", ""),
        family=doc.get("family"),
    )


def bundle_title(doc, evidence):
    """Return the PR title: ``Add [[n,k,d]] <one-line description>``.

    The description is the evidence record's headline, the same string the note
    header carries, so the title and the note cannot disagree. It falls back to
    ``cli/qldpc.py``'s own descriptor (the construction, then the family tag)
    when there is no headline or it is too long to be a title.
    """
    head = (evidence.get("headline") or "").strip(" ,.")
    if not head or len(head) > 60:
        head = cli._descriptor(_descriptor_args(doc, evidence))
    return cli.pr_title(doc["n"], doc["k"], doc["distance"]["d"], head)


def equivalence_finding(verdict, doc, *, audit=None, root=_ROOT):
    """Return ``(ticked, text_or_reason)`` for the equivalence checklist box.

    ``cli/qldpc.py`` always emits this box unticked, and
    ``verify/check_prose.py`` rejects an unticked box as scaffolding, so a
    freshly drafted body can never pass its own pre-flight (issue #2328, R2).
    The finding is not a matter of taste: the gate's dedup already compared the
    candidate against every board entry by fingerprint and by WL signature. When
    it found nothing, that IS the answer and the box is ticked with the gate as
    its reason. When it found a WL-equivalent peer, the permutation audit
    decides it where it can (issue #6186): an exhibited permutation refuses the
    candidate as that entry, a separating invariant ticks the box with the
    reason, and only an undecided pair is left to ``provenance.notes``.
    ``audit`` is a record :func:`equivalence.decide_pair` already produced for
    this candidate; without one the pair is decided here against ``root``.
    """
    dedup = (verdict.get("gates") or {}).get("dedup") or {}
    exact, wl = dedup.get("exact_duplicate_of"), dedup.get("wl_equivalent_of")
    if exact:
        return False, (f"the gate reports this code is already on the board as {exact}")
    notes = ((doc.get("provenance") or {}).get("notes") or "").strip()
    if wl:
        if audit is None:
            audit = equivalence.decide_pair(doc, wl, root=root)
        decided, text = equivalence.finding(audit)
        if decided is not None:
            return decided, text
        if notes:
            return True, (
                f"`verify/validate_candidate.py` flags the same "
                f"Weisfeiler-Leman signature as board entry {wl}; "
                f"`provenance.notes` records the comparison"
            )
        return False, (
            f"the gate flags board entry {wl} as possibly equivalent "
            f"(same WL signature) and `provenance.notes` says nothing "
            f"about it; record the comparison there, or withdraw the "
            f"candidate"
        )
    return True, (
        "`verify/validate_candidate.py` found no board entry sharing "
        "this code's fingerprint or Weisfeiler-Leman signature"
    )


def pr_body(
    doc,
    report,
    verdict,
    evidence,
    facts,
    *,
    code_rel,
    note_rel,
    repro_rel=None,
    reproducible=False,
    repro_reason=None,
    equivalence_record=None,
):
    """Render the PR body from the verified document and the gate's own verdict.

    Same sections as ``.github/pull_request_template.md`` and the same frontier
    prose as ``cli/qldpc.py`` (its ``frontier_summary`` is called directly, so
    the two cannot drift). The differences are the ones issue #2328 asks for:
    every box is decided from evidence rather than left for a human to tick, and
    the search depth behind the distance is stated where a reviewer sees it.
    """
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
    comp = report.get("computed", {})
    wmax = comp.get("max_check_weight")
    track = " / ".join(x for x in (comp.get("locality_class"), comp.get("weight_class")) if x)
    stab = doc.get("code_type") == "stabilizer"
    lines = [
        "## Code submission",
        "",
        f"- Parameters: [[n, k, d]] = [[{n},{k},{d}]]",
        f"- Tracks: {track} (computed by the verifier from H and the layout)"
        + ("; general stabilizer code, ranked on the stabilizer board" if stab else ""),
        f"- Distance confidence: {_confidence_line(doc)}" + (" (Pauli weight, one side)" if stab else ""),
        f"- Search behind the claim: {facts['deepest_fresh_trials']:,} RIS "
        f"trials per side at the deepest fresh-seed rung, "
        f"{facts['flat_fresh_rungs_at_best']} fresh rung(s) flat there, "
        f"{facts['trials_spent']:,} trials over the whole ladder",
        "",
    ]
    if doc.get("family"):
        lines += [f"Family tag: {doc['family']} (a self-declared filter, never used for ranking).", ""]
    ticked, reason = equivalence_finding(verdict, doc, audit=equivalence_record)
    construction = ((doc.get("provenance") or {}).get("construction") or "").strip()
    lines += [
        "### Checklist",
        "- [x] One JSON file under `codes/`, conforming to `schema/code.schema.json`",
        "- [x] Distance witness(es) included for each reported side",
        f"- [x] `python verify/qldpc_verify.py {code_rel}` passes locally",
    ]
    if construction:
        lines.append("- [x] Construction and references filled in under `provenance`")
    if ticked:
        lines.append(f"- [x] If this may be equivalent to an existing entry, noted in `provenance.notes`: {reason}")
    lines += ["", "### What frontier does this advance?", "", evidence["frontier"].strip()]
    front = cli.frontier_summary(doc, report)
    if front:
        lines += [""] + front
    # the gate's own search-depth comparison, read from its verdict block so
    # this body cannot disagree with the gate record (issue #8884)
    depth = ((verdict.get("gates") or {}).get("novelty") or {}).get("search_depth")
    if depth:
        text = gate.depth_sentence(depth)
        lines.append(f"- {text[0].upper()}{text[1:]}")
    lines += [
        "",
        f"Score kd^2/n = {round(k * d * d / n, 3)}, max check weight "
        f"{wmax}, locality class {comp.get('locality_class', 'unknown')}. "
        f"Board-relative, and literature novelty is unverified: the gate "
        f"deduplicates against this board only.",
        "",
    ]
    if construction:
        lines += [f"Construction: {construction}", ""]
    lines += [f"Research note: `{note_rel}`", ""]
    if repro_rel:
        lines += [
            f"Reproduction manifest: `{repro_rel}`"
            + (
                f"; `./qldpc reproduce {n}-{k}-{d} --construction` rebuilds the code "
                "from its recipe with `research/kit/rebuild.py` and compares "
                "fingerprints."
                if reproducible
                else "; its construction stage is declared not reproducible: "
                + (
                    repro_reason
                    or "the recorded spec carries no constructor and params for `research/kit/rebuild.py` to run"
                )
                + "."
            ),
            "",
        ]
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# the recipe round trip (issue #7443)
#
# A recipe becomes repro/<slug>.json, and that manifest is what a reviewer and
# `qldpc reproduce --construction` run. A constructor the kit cannot import, a
# parameter naming a file under gitignored staging output, or a commit this
# repository does not have would be committed as evidence nobody can replay,
# and the prose check would fail the note that cites it in CI. So before the
# gate runs, the recipe is resolved the way the reproduction would resolve it,
# the constructor is actually run and its fingerprint compared, and the written
# manifest is validated against schema/reproduction.schema.json.

RECIPE_ROUNDTRIP_SECONDS = 120
REPRO_SCHEMA_PATH = os.path.join(_ROOT, "schema", "reproduction.schema.json")
_COMMIT_KEY = re.compile(r"(^|_)commit$")
_HEX_COMMIT = re.compile(r"^[0-9a-f]{7,64}$")


def _recipe_strings(value, path=""):
    """Yield ``(key path, string)`` for every string inside a nested recipe value."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _recipe_strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            yield from _recipe_strings(v, f"{path}[{i}]")


def _git(root, *args):
    """Return ``(returncode, stdout)`` of a git command in ``root``, or ``(None, "")`` when git is unavailable."""
    try:
        run = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    except (OSError, ValueError):
        return None, ""
    return run.returncode, run.stdout


def _tracked(root, rel):
    """Return True/False when git can say whether ``rel`` is committed in ``root``, None when it cannot."""
    code, _ = _git(root, "rev-parse", "--is-inside-work-tree")
    if code != 0:
        return None
    code, _ = _git(root, "ls-files", "--error-unmatch", "--", rel)
    return code == 0


def _commit_known(root, sha):
    """Return True/False when git can say whether ``sha`` is in ``root``'s history, None when it cannot."""
    code, _ = _git(root, "rev-parse", "--is-inside-work-tree")
    if code != 0:
        return None
    code, _ = _git(root, "cat-file", "-e", f"{sha}^{{commit}}")
    return code == 0


def recipe_roundtrip(recipe, doc, *, root=_ROOT, budget_seconds=RECIPE_ROUNDTRIP_SECONDS):
    """Rebuild the code from ``recipe`` the way ``qldpc reproduce`` does and return ``(ok, detail)``.

    Runs ``research/kit/rebuild.py`` in a subprocess with the recipe's own
    arguments and compares the fingerprint it prints with the fingerprint the
    verifier computes for ``doc``, which is the comparison the reproduction
    stage makes (row order is not part of it).
    """
    script = os.path.join(root, "research", "kit", "rebuild.py")
    cmd = [
        sys.executable,
        script,
        "--constructor",
        recipe["constructor"],
        "--params",
        json.dumps(recipe["params"], separators=(",", ":")),
    ]
    try:
        run = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=budget_seconds, check=False)
    except subprocess.TimeoutExpired:
        return False, f"research/kit/rebuild.py did not finish within {budget_seconds} s"
    if run.returncode != 0:
        return False, f"research/kit/rebuild.py exited {run.returncode}: {run.stderr.strip()[:300]}"
    got = None
    for line in (run.stdout or "").splitlines():
        if line.strip().startswith("fingerprint="):
            got = line.strip().split("=", 1)[1].strip()
    want = (qldpc_verify.verify(doc, refute=False) or {}).get("fingerprint")
    if got is None:
        return False, "research/kit/rebuild.py printed no fingerprint= line"
    if got != want:
        return (
            False,
            f"the recipe rebuilt a different code (fingerprint {got[:16]} against the candidate's {str(want)[:16]})",
        )
    return True, "the recipe rebuilt the candidate's stabilizer code"


def recipe_blockers(recipe, doc, *, root=_ROOT, budget_seconds=RECIPE_ROUNDTRIP_SECONDS):
    """Return why ``recipe`` cannot become a committed manifest, empty when it can (issue #7443).

    No recipe, or a spec without a constructor, is not a blocker: the manifest
    then says ``not_reproducible``, which is honest. A spec that names a
    constructor the kit cannot import is refused unless it pins the external
    code under ``source`` (``{repo, commit}``), in which case the manifest
    records that pin as the reproduction. A parameter naming a repository
    path must exist in the tree, outside the gitignored directories, and be
    committed (a submission PR carries only its own files, issue #3810). A
    parameter or spec field named ``commit`` must be a hex commit, and one
    with no repository named for it must be in this repository's history.
    When the constructor resolves, the recipe is run and must rebuild the
    candidate's code.
    """
    if not isinstance(recipe, dict):
        return []
    out = []
    rec = recipe_from_spec(recipe)
    pin = external_source(recipe)
    constructor = recipe.get("constructor")
    if constructor is not None and rec is None:
        out.append(
            f"the recipe's constructor {constructor!r} is not '<module>.<function>' with a params object; "
            "fix the spec or drop the constructor so the manifest says not_reproducible"
        )
    if rec and pin is None:
        try:
            rebuild.resolve(rec["constructor"])
        except (ValueError, ImportError, AttributeError) as e:
            out.append(
                f"the recipe's constructor {rec['constructor']!r} does not resolve under research/kit ({e}); "
                "a manifest the kit cannot replay is not committed as applicable. If the code was built "
                "by a tool outside this repository, pin it under the spec's source as {repo, commit} and "
                "the manifest records that pin as the reproduction"
            )
    if "source" in recipe and pin is None:
        out.append("the spec's source must be {repo, commit} with a hex commit of 7 to 64 characters")
    for key, text in _recipe_strings(recipe.get("params") or {}):
        if not check_prose.is_repo_pathish(text):
            continue
        bare = check_prose.strip_rel_prefix(text)
        if bare.startswith(check_prose.GITIGNORED):
            out.append(
                f"params.{key} names {text}, gitignored working output nobody can open; commit what it "
                "names under research/ in its own PR first, or put the data in the recipe itself"
            )
        elif not os.path.exists(os.path.join(root, bare)):
            out.append(f"params.{key} names {text}, which does not exist in the tree")
        elif _tracked(root, bare) is False:
            out.append(
                f"params.{key} names {text}, which exists but is not committed; a submission PR carries "
                "only its own entry, note, manifest, and certificate (issue #3810), so commit it in its "
                "own PR first"
            )
    for key, text in _recipe_strings(recipe):
        leaf = key.rsplit(".", 1)[-1]
        if not _COMMIT_KEY.search(leaf):
            continue
        if not _HEX_COMMIT.match(text):
            out.append(f"{key} is {text!r}, not a hex commit")
        elif pin is None and _commit_known(root, text) is False:
            out.append(
                f"{key} names commit {text[:12]}, which is not in this repository's history and names no "
                "repository of its own; pin the repository under the spec's source as {repo, commit}"
            )
    if rec and pin is None and not out:
        ok, detail = recipe_roundtrip(rec, doc, root=root, budget_seconds=budget_seconds)
        if not ok:
            out.append(f"the recipe does not round-trip: {detail}")
    return out


def validate_repro_manifest(path):
    """Return the problems ``schema/reproduction.schema.json`` finds with the manifest at ``path``; empty when none."""
    if jsonschema is None:  # pragma: no cover
        return ["jsonschema is not installed, so the manifest could not be validated"]
    with open(path, encoding="utf-8") as f:
        manifest = json.load(f)
    with open(REPRO_SCHEMA_PATH, encoding="utf-8") as f:
        schema = json.load(f)
    problems = []
    for e in sorted(jsonschema.Draft202012Validator(schema).iter_errors(manifest), key=lambda e: list(e.path)):
        where = "/".join(str(x) for x in e.absolute_path) or "(root)"
        problems.append(f"{where}: {e.message}")
    return problems


# ----------------------------------------------------------------------------
# the bundle
# ----------------------------------------------------------------------------
def _git_commands(slug, title, code_rel, note_rel, body_file, base="main", extra=()):
    """Return the branch/commit/push/PR sequence for one bundle.

    Quoted with ``shlex`` because the title carries the construction string,
    which is free text and reaches a shell here. ``extra`` lists further
    files the bundle wrote (the ``repro/`` manifest).
    """
    q = shlex.quote
    return [
        f"git checkout -b submit-{slug} {base}",
        "git add " + " ".join(q(f) for f in (code_rel, note_rel, *extra)),
        f"git commit -m {q(title)}",
        f"verify/prepush_prose_check.sh {q(body_file)}",
        f"git push -u origin submit-{slug}",
        f"gh pr create --title {q(title)} --body-file {q(body_file)}",
        f"git checkout {base}",
    ]


# The checker's command line is ``./qldpc submit``'s, so the two packaging
# paths run it the same way (``--pr-author`` whenever the handle is known).
check_prose_cmd = cli.prose_check_cmd


def _run_check_prose(root, body_file, files, pr_author=None):
    cmd = check_prose_cmd(root, body_file, files, pr_author)
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=False)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "output": (proc.stdout + proc.stderr).strip(),
        "command": " ".join(cmd[1:]),
    }


# The base check_prose.py diffs against when no --base is given; the files it
# reads beyond the bundle are the prose and code files changed since then.
_PROSE_BASE = "origin/main"


def _fill_clean_tree(root, dest):
    """Fill ``dest`` with the tree a commit of HEAD would hold; False if git fails.

    Every path tracked at HEAD gets an empty placeholder, because
    ``check_prose.resolves`` only asks whether a path exists. The notes,
    fieldnotes and codes changed since ``_PROSE_BASE`` get their real HEAD
    contents, because the checker also reads those (rename and revision checks).
    Nothing untracked in the working tree reaches ``dest``.
    """
    try:
        names = subprocess.check_output(
            ["git", "ls-tree", "-r", "--name-only", "-z", "HEAD"], cwd=root, text=True, stderr=subprocess.DEVNULL
        ).split("\0")
    except (OSError, subprocess.CalledProcessError):
        return False
    for name in names:
        if not name:
            continue
        path = os.path.join(dest, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8"):
            pass
    try:
        changed = subprocess.check_output(
            ["git", "diff", "--name-only", "--diff-filter=AMR", f"{_PROSE_BASE}...HEAD", "--"]
            + ["notes", "fieldnotes", "codes"],
            cwd=root,
            text=True,
            stderr=subprocess.DEVNULL,
        ).splitlines()
    except (OSError, subprocess.CalledProcessError):
        changed = []
    for name in changed:
        try:
            blob = subprocess.check_output(["git", "show", f"HEAD:{name}"], cwd=root, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.CalledProcessError):
            continue
        with open(os.path.join(dest, name), "wb") as f:
            f.write(blob)
    return True


def _run_check_prose_clean(root, body_file, files, pr_author=None):
    """Run the prose gate against HEAD plus this bundle, the tree CI sees.

    The working-tree run resolves a citation against any untracked file on
    disk -- a kit module from a sibling branch, for instance -- so it can pass
    a note that a clean checkout rejects. This run builds the tree of HEAD in a
    temporary directory, copies the bundle into it, asks the same checker
    again, and removes the tree.
    """
    with tempfile.TemporaryDirectory(prefix="promote-head-tree-") as clean:
        if not _fill_clean_tree(root, clean):
            return {"ok": True, "skipped": "no git HEAD to build a clean tree from"}
        for rel in files:
            dst = os.path.join(clean, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(root, rel), dst)
        # Run the real checker (its path in ``root``) with --root pointed at the
        # clean tree, and git's work tree pointed there too.
        cmd = check_prose_cmd(root, body_file, files, pr_author)
        cmd[cmd.index("--root") + 1] = clean
        env = dict(os.environ)
        try:
            env["GIT_DIR"] = subprocess.check_output(
                ["git", "rev-parse", "--absolute-git-dir"], cwd=root, text=True, stderr=subprocess.DEVNULL
            ).strip()
            env["GIT_WORK_TREE"] = clean
        except (OSError, subprocess.CalledProcessError):
            pass
        proc = subprocess.run(cmd, cwd=clean, capture_output=True, text=True, check=False, env=env)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "output": (proc.stdout + proc.stderr).strip(),
        "command": " ".join(cmd[1:]),
        "clean_tree": True,
    }


def promote(
    candidate,
    evidence,
    *,
    root=_ROOT,
    authors=None,
    date=None,
    min_deep_trials=DEFAULT_MIN_DEEP_TRIALS,
    pr_author=None,
    body_dir=None,
    write=True,
    force=False,
    seed=None,
    base="main",
    recipe=None,
    allow_implausible_distance=False,
    slug=None,
    candidate_path=None,
):
    """Build one submission bundle and return its report.

    The order is fixed and is the point: evidence, then the trusted gate on the
    final document, then the files, then ``verify/check_prose.py`` on what was
    written. A blocker stops the bundle and is reported; nothing is skipped to
    get past one.

    ``recipe`` is the screening spec the candidate was staged with
    (``load_plan`` reads it from ``<stem>.recipe.json`` beside the candidate).
    With one, the bundle also carries ``repro/<slug>.json``, written from the
    final document so its ``artifact_sha256`` is the committed file's; a spec
    without a ``{constructor, params}`` recipe gives a manifest whose
    construction stage says ``not_reproducible`` (issue #2955, item 3).

    A candidate the gate labels dominated (``board_advancing: false``) is
    refused with its dominators named (issue #5700), and one at an occupied
    (n, k, d, w) point with the entry holding it named (issue #13536); there is
    no opt-in, and ``frontier.circuit_exemption`` is the one exception.

    ``allow_implausible_distance`` packages a claim ``research/kit/bounds.py``
    rates implausible (past the nondegenerate Hamming bound, or far above the
    Gilbert-Varshamov reference); ``report["bounds"]`` carries the record. A
    claim past the quantum Singleton bound is refused whatever is passed.

    ``candidate_path`` is the file ``candidate`` was read from. When a fresh
    verdict ``coordination.py gate`` recorded beside it passes
    ``coordination.reusable_refutation``, the gate runs with ``refute=False``
    and that search is spliced back in, which can only clear ``passed``;
    ``report["gate_reused"]`` names the record. A stale or mismatched record is
    ignored, with the reason in ``report["gate_reuse_ignored"]``.
    """
    report = {
        "schema": REPORT_SCHEMA,
        "ok": False,
        "slug": None,
        "title": None,
        "branch": None,
        "files": {},
        "body_file": None,
        "gates": {},
        "blocked_by": [],
        "needs_human": [],
        "commands": [],
        "ladder": None,
        "frontier": None,
        "revision": None,
        "bounds": None,
        "gate_reused": None,
    }
    blocked = report["blocked_by"]

    problems = check_evidence(evidence)
    if problems:
        blocked.extend(problems)
        return report
    if "d" not in ((candidate or {}).get("distance") or {}):
        blocked.append(
            "the candidate carries no distance block, so there is no validated "
            "witness to reuse; package it with "
            "research/kit/submit.make_submission and pass it through "
            "verify/validate_candidate.py first"
        )
        return report
    try:
        facts = ladder_facts(evidence["ladder"], candidate["distance"]["d"])
    except (KeyError, TypeError, ValueError) as e:
        blocked.append(f"evidence.ladder is unusable: {e}")
        return report
    report["ladder"] = dict(facts)
    blocked.extend(ladder_blockers(facts, min_deep_trials))

    try:
        doc = build_doc(candidate, evidence, facts, authors=authors, date=date)
    except PromoteError as e:
        blocked.append(str(e))
        return report
    # witness_provenance is carried as it stands, so a depth the heavier side
    # may not have survived is refused, as ./qldpc submit --no-deep does (issue #18059).
    unbacked = side_depth.problem(doc.get("distance"))
    if unbacked:
        blocked.append(unbacked)
    tools_model = (evidence.get("tools") or {}).get("model")
    prov_model = (candidate.get("provenance") or {}).get("model")
    if (
        tools_model
        and prov_model
        and attribution.canonical_model(tools_model) != attribution.canonical_model(prov_model)
    ):
        blocked.append(
            f"evidence.tools.model ({tools_model!r}) and the "
            f"candidate's provenance.model ({prov_model!r}) "
            f"disagree; notes/TEMPLATE.md requires them to match, and the "
            "candidate's recorded model is never replaced by a promoter's"
        )
    # The recipe round trip (issue #7443): the manifest this bundle would
    # commit must resolve and rebuild the code before anything is written.
    recipe_problems = recipe_blockers(recipe, candidate, root=root)
    if recipe is not None:
        report["recipe"] = {"ok": not recipe_problems, "construction": construction_stage(recipe)}
    blocked.extend(recipe_problems)
    # Counting bounds on the claim (research/kit/bounds.py), before the gate is
    # spent: they need only n, k, d and the code type.
    bound_rec = bounds.screen_doc(doc)
    report["bounds"] = bound_rec
    blocked.extend(
        bounds.blockers(
            bound_rec,
            allowed=allow_implausible_distance,
            attach=f"pass allow_implausible_distance=True ({bounds.FLAG}) to package it anyway",
        )
    )
    # The parent rule the verify job applies to a new entry (verify/check_derived.py, issue #19522).
    own = slug or candidate_slug(doc)
    blocked.extend(
        f"{what}; {fix} (in the candidate's provenance or evidence.derived_from)"
        for what, fix in check_derived.findings(f"codes/{own}.json", doc, lambda s: _board_entry(root, s))
    )
    if blocked:
        return report

    # 1. the trusted gate, on the document that will be committed.
    ref, reuse = coordination.reusable_refutation(candidate_path, candidate, doc) if candidate_path else (None, None)
    if ref is not None:
        verdict = coordination._with_refutation(gate.validate_candidate(doc, seed=seed, refute=False), ref)
        report["gate_reused"] = reuse
    else:
        if reuse:
            report["gate_reuse_ignored"] = reuse
        verdict = gate.validate_candidate(doc, seed=seed)
    report["gates"]["validate_candidate"] = verdict
    if not verdict.get("passed"):
        blocked.append(
            "verify/validate_candidate.py did not pass this document: " + "; ".join(verdict.get("labels") or [])
        )
        return report
    novelty = (verdict.get("gates") or {}).get("novelty") or {}
    # A d-only gain owes the matched-depth audit (issue #4236). The rule lives
    # in research/kit/peer_audit.py, shared with ./qldpc submit; the depth the
    # claim rests on is the ladder's deepest fresh rung.
    blocked.extend(
        peer_audit.blockers(
            novelty.get("d_only_peers") or [],
            evidence.get("peer_audit"),
            required_trials=facts["deepest_fresh_trials"],
            attach="put the record it writes in evidence.peer_audit",
        )
    )
    # A dominated code is a valid code and a non-frontier result (AGENTS.md,
    # The motto). The gate labels it and never refuses on it; this is where a
    # frontier claim gets written into a PR body, so this is where the label
    # becomes a condition (issue #5700). The rule is research/kit/frontier.py's,
    # shared with ./qldpc submit.
    advancing = novelty.get("board_advancing")
    dominated_by = list(novelty.get("dominated_by") or [])
    # the gate's verdict carries no ``computed`` block, so the row is measured from the document
    _cand_row = prescreen.candidate_row(doc, prescreen.qldpc_verify.comparison_report(doc))
    _cand_row["geometry"] = frontier.geometry_of(doc)
    _ties = frontier.ties(_cand_row, prescreen._board_rows()) if _cand_row.get("w") is not None else []
    report["frontier"] = {
        "board_advancing": advancing,
        "dominated_by": dominated_by,
        "advances_by": list(novelty.get("advances_by") or []),
        "ties": list(_ties),
    }
    _pieces = () if dominated_by or _ties else frontier.side_by_side(_cand_row, prescreen._board_rows(), root)
    report["frontier"]["side_by_side"] = [p["slug"] for p in _pieces]
    frontier_problems = frontier.blockers(dominated_by, advancing, _ties, _pieces)
    if frontier_problems and _cand_row.get("w") is not None:
        # a code whose circuits advance the circuit frontier is the one exception (issue #13536)
        exempt, why = frontier.circuit_exemption(
            _cand_row,
            prescreen._board_rows(),
            frontier.effective_d_circ(doc),
            os.path.join(root, "codes"),
            pieces=_pieces,
        )
        report["frontier"]["circuit_exemption"] = {"exempt": exempt, "reason": why}
        if exempt:
            frontier_problems = []
    blocked.extend(frontier_problems)
    wl_peer = ((verdict.get("gates") or {}).get("dedup") or {}).get("wl_equivalent_of")
    audit = equivalence.decide_pair(doc, wl_peer, root=root) if wl_peer else None
    if audit is not None:
        report["equivalence"] = audit
    ticked, reason = equivalence_finding(verdict, doc, audit=audit, root=root)
    if not ticked:
        blocked.append(reason)
    if blocked:
        return report

    slug = slug or candidate_slug(doc)
    report["slug"] = slug
    report["branch"] = f"submit-{slug}"
    code_rel = os.path.join("codes", f"{slug}.json")
    note_rel = os.path.join("notes", f"{slug}.md")
    code_path, note_path = os.path.join(root, code_rel), os.path.join(root, note_rel)
    repro_rel = os.path.join("repro", f"{slug}.json") if recipe is not None else None
    written = [(code_path, code_rel), (note_path, note_rel)]
    if repro_rel:
        written.append((os.path.join(root, repro_rel), repro_rel))
    old_doc = None
    if os.path.exists(code_path):
        try:
            with open(code_path, encoding="utf-8") as fh:
                old_doc = json.load(fh)
        except (OSError, ValueError):
            old_doc = None
    if old_doc is not None:
        report["revision"] = _revision_info(doc, old_doc, code_rel)
        same = cli._same_code_doc(doc, old_doc)
        if not cli._may_overwrite(doc, old_doc):
            status = cli._compare_status_doc(doc, old_doc)
            if not same:
                suggested = cli._suggested_slug_doc(slug, os.path.join(root, "codes"))
                blocked.append(
                    f"{code_rel} overwrites existing entry "
                    f"{os.path.basename(code_path)}; new version is "
                    f"{status}; does not advance over the version it replaces; "
                    f"distinct code collides with the existing entry; file it "
                    f"as a suffixed slug ({suggested}) instead of overwriting"
                )
            else:
                blocked.append(
                    f"{code_rel} overwrites existing entry "
                    f"{os.path.basename(code_path)}; new version is "
                    f"{status}; does not advance over the version it replaces"
                )
    if not force and not blocked:
        for p, rel in written:
            if os.path.exists(p):
                blocked.append(f"{rel} already exists; pass force=True to overwrite or pick another candidate")
    if blocked:
        return report

    # 2. the files, from the validated document and the evidence record.
    report_verify = qldpc_verify.verify(doc, refute=False)
    note_md = note_markdown(doc, evidence, facts)
    if len(note_md.encode()) > NOTE_CAP_BYTES:
        blocked.append(
            f"{note_rel} is {len(note_md.encode())} bytes, over the "
            f"{NOTE_CAP_BYTES}-byte note cap; trim the evidence record"
        )
        return report
    body = pr_body(
        doc,
        report_verify,
        verdict,
        evidence,
        facts,
        code_rel=code_rel,
        note_rel=note_rel,
        repro_rel=repro_rel,
        reproducible=construction_stage(recipe)["status"] == "applicable" if recipe is not None else False,
        repro_reason=construction_stage(recipe).get("reason") if recipe is not None else None,
        equivalence_record=audit,
    )
    report["title"] = bundle_title(doc, evidence)
    report["files"] = {"code": code_rel, "note": note_rel}
    if repro_rel:
        report["files"]["repro"] = repro_rel

    body_dir = body_dir or os.path.join(root, "research", "candidates")
    body_file = os.path.join(body_dir, f"pr-body-{slug}.md")
    if write:
        os.makedirs(os.path.dirname(code_path), exist_ok=True)
        os.makedirs(os.path.dirname(note_path), exist_ok=True)
        os.makedirs(body_dir, exist_ok=True)
        with open(code_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(check_codes_format.canonical(doc))
        with open(note_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(note_md)
        if repro_rel:
            manifest_path = write_repro_manifest(
                doc, slug, recipe, repro_dir=os.path.join(root, "repro"), artifact_path=code_path
            )
            manifest_problems = validate_repro_manifest(manifest_path)
            report["gates"]["repro_manifest"] = {"ok": not manifest_problems, "problems": manifest_problems}
            if manifest_problems:
                blocked.append(
                    f"{repro_rel} does not validate against schema/reproduction.schema.json: "
                    + "; ".join(manifest_problems)
                )
        with open(body_file, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
        report["body_file"] = body_file
        # 3. the prose gate, on what is actually on disk.
        prose = _run_check_prose(root, body_file, [rel for _, rel in written], pr_author=pr_author)
        report["gates"]["check_prose"] = prose
        if not prose["ok"]:
            blocked.append("verify/check_prose.py rejected the bundle; its output is in gates.check_prose.output")
        # The same gate against the tree a commit would make: HEAD plus this
        # bundle. An untracked file in the working tree (a kit module waiting
        # on its own PR) must not be what makes a citation resolve.
        prose_clean = _run_check_prose_clean(root, body_file, [rel for _, rel in written], pr_author=pr_author)
        report["gates"]["check_prose_clean_tree"] = prose_clean
        if not prose_clean["ok"]:
            blocked.append(
                "verify/check_prose.py rejected the bundle against the committed tree "
                "(HEAD + bundle); its output is in gates.check_prose_clean_tree.output"
            )
    else:
        report["note_markdown"], report["body_markdown"] = note_md, body
        report["gates"]["check_prose"] = {"ok": None, "skipped": "dry run: nothing was written for the checker to read"}

    report["needs_human"] = needs_human(
        doc,
        verdict,
        body_file if write else None,
        evidence=evidence,
        equivalence_record=audit,
    )
    for line in bounds.warnings(bound_rec):
        report["needs_human"].append({"item": "the claimed distance", "why": line})
    report["commands"] = _git_commands(
        slug, report["title"], code_rel, note_rel, body_file, base=base, extra=[repro_rel] if repro_rel else ()
    )
    report["ok"] = not blocked
    return report


def needs_human(doc, verdict, body_file, evidence=None, equivalence_record=None):
    """List what this bundle still needs a person for, and why."""
    items = [
        {
            "item": "literature novelty",
            "why": "the gate deduplicates against this board only and labels "
            "literature novelty unverified; nothing here checks the "
            "wider literature",
        },
        {
            "item": "the frontier claim in the PR body",
            "why": "it is board-relative and was supplied as evidence, not "
            "derived; read it against the board before requesting "
            "review",
        },
        {
            "item": "opening the PR",
            "why": "publication authorization is the contributor's per "
            "AGENTS.md; this module writes files and never runs git "
            "or gh",
        },
    ]
    wl = ((verdict.get("gates") or {}).get("dedup") or {}).get("wl_equivalent_of")
    audit = equivalence_record
    if wl and (audit is None or equivalence.finding(audit)[0] is None):
        items.append(
            {
                "item": f"the equivalence comparison against {wl}",
                "why": "the gate found the same Weisfeiler-Leman "
                "signature and the permutation audit did not "
                "decide the pair; provenance.notes records a "
                "judgment that only a person can make",
            }
        )
    gates = verdict.get("gates") or {}
    peers = (gates.get("novelty") or {}).get("d_only_peers") or []
    audit = (evidence or {}).get("peer_audit")
    if peers and audit and not peer_audit.is_checkable(audit):
        items.append(
            {
                "item": f"the matched-depth peer audit over {', '.join(peers)}",
                "why": "evidence.peer_audit is prose, so its depth, seeds, "
                "and decision were not checked; "
                "research/audits/leader_audit.py pair --json-out "
                "writes a record that is",
            }
        )
    if doc.get("code_type", "CSS") == "CSS" and "circuit" not in doc:
        items.append(
            {
                "item": "the circuit tier",
                "why": "this module does not generate memory circuits; "
                "./qldpc submit does, and d_circ is penalty-only, "
                "so the entry is submitted without one",
            }
        )
    if body_file:
        items.append(
            {
                "item": "the clean-worktree prose gate",
                "why": f"verify/prepush_prose_check.sh {body_file} runs "
                f"against committed content and refuses a dirty "
                f"tree, so it can only run after the commit; it "
                f"is in commands",
            }
        )
    return items


def promote_all(plans, **kwargs):
    """Promote each ``(candidate, evidence[, recipe[, candidate_path]])`` plan and return the reports."""
    out = []
    for plan in plans:
        cand, ev, *rest = plan
        extra = {"candidate_path": rest[1]} if len(rest) > 1 and rest[1] else {}
        out.append(promote(cand, ev, recipe=rest[0] if rest else None, **kwargs, **extra))
    return out


def script_for(reports, *, shell="#!/bin/sh\nset -eu\n"):
    """Render the command sequence for every ready bundle as one runnable script."""
    out = [
        shell,
        "# Generated by research/kit/promote.py. One code per branch and per",
        "# PR, as verify/check_submission_scope.py requires. Review each body",
        "# before running this.",
        "",
    ]
    for rep in reports:
        if not rep.get("ok") or not rep.get("body_file"):
            out.append(
                f"# skipped {rep.get('slug') or 'candidate'}: " + "; ".join(rep.get("blocked_by") or ["not ready"])
            )
            continue
        out.append(f"# {rep['title']}")
        out.extend(rep["commands"])
        out.append("")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="promote", description="assemble submission bundles for validated candidates")
    ap.add_argument("plans", nargs="+", help="plan file(s): {candidate, evidence}")
    ap.add_argument("--root", default=_ROOT)
    ap.add_argument(
        "--authors", nargs="*", default=None, help="override provenance.authors (@handle and/or 'First Last')"
    )
    ap.add_argument(
        "--pr-author",
        default=None,
        help="GitHub login the PR will be opened by; passed to check_prose.py exactly as CI passes it",
    )
    ap.add_argument("--date", default=None)
    ap.add_argument("--min-deep-trials", type=int, default=DEFAULT_MIN_DEEP_TRIALS)
    ap.add_argument("--seed", type=int, default=None, help="seed for the trusted gate (default: fresh and random)")
    ap.add_argument("--base", default="main")
    ap.add_argument("--force", action="store_true", help="overwrite an existing codes/<slug>.json or note")
    ap.add_argument(
        bounds.FLAG,
        action="store_true",
        help="package a claim research/kit/bounds.py rates implausible (past the "
        "nondegenerate Hamming bound, or far above the Gilbert-Varshamov "
        "reference); a claim past the quantum Singleton bound is refused regardless",
    )
    ap.add_argument("--dry-run", action="store_true", help="render and gate without writing any file")
    ap.add_argument("--json", default=None, metavar="FILE", help="write the reports here as well as to stdout")
    ap.add_argument("--script", default=None, metavar="FILE", help="write the branch/commit/push/PR commands here")
    args = ap.parse_args(argv)
    # the per-user structural-pass memo the CLI and coordination.py gate use,
    # so the gate here does not pay a cold pass over the board (issue #7740)
    board_memo.apply_default()

    plans = []
    for path in args.plans:
        plans.extend(load_plan(path))
    reports = promote_all(
        plans,
        root=os.path.abspath(args.root),
        authors=args.authors,
        date=args.date,
        min_deep_trials=args.min_deep_trials,
        pr_author=args.pr_author,
        write=not args.dry_run,
        force=args.force,
        seed=args.seed,
        base=args.base,
        allow_implausible_distance=args.allow_implausible_distance,
    )
    text = json.dumps(reports, indent=1)
    print(text)
    if args.json:
        with open(args.json, "w", encoding="utf-8", newline="\n") as f:
            f.write(text + "\n")
    if args.script:
        with open(args.script, "w", encoding="utf-8", newline="\n") as f:
            f.write(script_for(reports))
        os.chmod(args.script, 0o755)
    return 0 if all(r["ok"] for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
