"""Campaign definitions: bounded, reproducible search tasks (issue #2219).

A campaign is the INPUT to the autoresearch loop, not a replacement for it and
not a submission mechanism. It says what to look for, where to look, how much
may be spent and when to stop, so that two executors handed the same file are
running the same task and their results can be compared. What comes out is a
ledger and a summary; what does or does not reach the board is still decided by
``verify/validate_candidate.py`` and then by a human.

Two invariants this module will not let a caller break, because both have cost
the board real entries before:

* **Constraints filter a search, they never make a claim.** ``constraints``
  narrows where to look. Which track cell a finished code lands in is computed
  by the verifier from ``(H_X, H_Z)`` and the layout. :meth:`Campaign.in_scope`
  is therefore named for what it does, and its result never reaches a document.
* **A survivor is a validated survivor.** :meth:`Ledger.record_candidate`
  refuses anything whose verdict does not carry ``passed: true``, and
  :meth:`Ledger.best_score` reads the objective off the recorded survivors, so
  neither a summary nor a stopping condition can report a find, or a target
  reached, that the gate did not accept.

    from campaign import load_campaign, Ledger
    c = load_campaign("research/campaigns/<id>/campaign.json")
    led = Ledger(c)
    led.start_experiment("lifted-product", seed=7)
    led.spend(cpu_hours=1.5, candidates_screened=250)
    led.record_candidate(doc, verdict)          # only if verdict["passed"]
    led.end_experiment()
    if led.stop_reason():                        # which condition fired
        json.dump(led.summary(), open(out, "w"), indent=2)
"""

import copy
import hashlib
import json
import os
import shutil
import string
import subprocess
import tempfile
import time
import warnings
from datetime import datetime, timezone

import numpy as np

try:
    import jsonschema
except ImportError:  # pragma: no cover
    jsonschema = None

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
SCHEMA_PATH = os.path.join(_ROOT, "schema", "campaign.schema.json")
SUMMARY_SCHEMA_PATH = os.path.join(_ROOT, "schema", "campaign_summary.schema.json")
CODE_SCHEMA_PATH = os.path.join(_ROOT, "schema", "code.schema.json")
SUMMARY_VERSION = 1
CURVE_VERSION = 1
JOURNAL_VERSION = 2
CONTRACT_VERSION = 1
MANIFEST_VERSION = 1

# What a manifest will carry verbatim from a log. A claim that rests on a
# witness or a trial count needs the lines that produced it, and *.log is
# gitignored, so the excerpt is promoted into the manifest rather than cited
# where no reviewer can open it.
MAX_LOG_EXCERPT = 16384

# The metrics :meth:`Campaign.score` computes from a survivor's (n, k, d), and
# therefore the only ones a target_reached condition can ever fire on.
SCORABLE_METRICS = ("kd2_over_n", "distance", "logical_qubits")


class CampaignError(ValueError):
    """A campaign definition that cannot be run as written."""


def placeholders(template):
    """List the {name} fields in an invocation template, in order."""
    return [f for _, f, _, _ in string.Formatter().parse(template) if f]


def contract_hash(run_contract):
    """Hash a run contract so two runs can be compared in one field.

    The point of the contract is that "these two lanes screened at the same
    depth" is a string comparison on the committed summary rather than a
    reconstruction from two shell histories. Keyed on the template and the
    resolved parameters together, since either one changing changes what ran.
    """
    if not run_contract:
        return None
    blob = json.dumps(
        {"v": CONTRACT_VERSION, "template": run_contract["template"], "parameters": run_contract["parameters"]},
        sort_keys=True,
    )
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _git(root, *args):
    """Run one git command under ``root``; None if git or the repo is absent."""
    try:
        out = subprocess.run(("git", "-C", root) + args, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):  # pragma: no cover
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def repo_snapshot(root=_ROOT):
    """Identify the code a run executed, precisely enough to get it back.

    ``head`` alone is not that identification. A campaign is usually run from
    a tree with edits in it, which is the normal way a search gets tuned, and
    two runs from the same commit with different edits produce different
    numbers. So the working-tree diff against HEAD is hashed alongside, and
    ``dirty`` says plainly whether there was one. A reviewer who wants the
    exact code checks out ``head`` and asks the runner for the diff; a
    reviewer who only wants to know whether two runs used the same code
    compares the pair.

    Everything is best-effort: a run outside a checkout still gets a manifest,
    with the fields it cannot fill set to None, because a manifest that
    refuses to be written teaches a runner to skip manifests.
    """
    head = _git(root, "rev-parse", "HEAD")
    if head is None:
        return {
            "head": None,
            "branch": None,
            "dirty": None,
            "diff_sha256": None,
            "note": "not a git checkout, or git unavailable",
        }
    diff = _git(root, "diff", "HEAD") or ""
    untracked = _git(root, "ls-files", "--others", "--exclude-standard") or ""
    return {
        "head": head,
        "branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": bool(diff),
        "diff_sha256": hashlib.sha256(diff.encode()).hexdigest() if diff else None,
        "untracked_count": len([x for x in untracked.splitlines() if x]),
    }


def board_tree(root=_ROOT):
    """Return the git tree id of ``codes/`` as it is on disk under ``root``, or None.

    This is the board a run actually reads: every novelty, domination and
    peer-audit judgment a driver makes loads ``codes/`` from the working tree,
    not from whichever commit the notes later name. Hashing that view as a git
    tree (through a throwaway index, so the checkout's own index is untouched)
    makes it directly comparable with ``git rev-parse <commit>:codes``: equal
    ids mean the same board, entry for entry, and an edited or untracked entry
    makes them differ (issue #10055).
    """
    head = _git(root, "rev-parse", "HEAD")
    if head is None:
        return None
    fd, index = tempfile.mkstemp(prefix="board-index-")
    os.close(fd)
    # A copy of the checkout's own index keeps git's stat cache, so only the
    # entries edited since the last `git add` are rehashed; without one (a
    # fresh clone), the codes/ tree of HEAD is the starting point.
    own = _git(root, "rev-parse", "--path-format=absolute", "--git-path", "index")
    try:
        shutil.copyfile(own, index)
        steps = ()
    except (OSError, TypeError):
        os.unlink(index)  # git wants to create the index itself
        steps = (("read-tree", "--prefix=codes/", f"{head}:codes"),)
    env = dict(os.environ, GIT_INDEX_FILE=index)
    try:
        for args in steps + (("add", "-A", "--", "codes"), ("write-tree", "--prefix=codes/")):
            out = subprocess.run(
                ("git", "-C", root) + args, capture_output=True, text=True, env=env, timeout=300, check=False
            )
            if out.returncode:
                return None
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):  # pragma: no cover
        return None
    finally:
        if os.path.exists(index):
            os.unlink(index)


def commit_board_tree(commit, root=_ROOT):
    """Return the git tree id of ``codes/`` at ``commit``, or None when git cannot resolve it."""
    return _git(root, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}:codes")


def board_snapshot(root=_ROOT):
    """Identify the board (``codes/``) a run reads, for the summary and the manifest.

    ``codes_tree`` is :func:`board_tree`; ``head`` the commit checked out;
    ``matches_head`` whether the on-disk board is exactly ``head``'s. When it
    is not, no commit names the board this run judged against, and a note that
    asserts one is wrong (the frontier-pilot campaign judged against a board
    419 entries behind the commit its notes named). :func:`board_claim_problems`
    is the check.
    """
    head = _git(root, "rev-parse", "HEAD")
    tree = board_tree(root) if head else None
    return {
        "head": head,
        "codes_tree": tree,
        "matches_head": (tree is not None and tree == commit_board_tree(head, root)) if head else None,
    }


def board_claim_problems(board, commit, *, root=_ROOT):
    """Return why ``commit`` is not the board recorded in ``board``, empty when it is.

    ``board`` is a :func:`board_snapshot` record (or just its ``codes_tree``).
    The comparison is on the ``codes/`` tree, not the commit id: a claim of any
    commit whose board is byte-identical to the one the run read is true.
    """
    tree = board.get("codes_tree") if isinstance(board, dict) else board
    if not tree:
        return ["no board tree was recorded for this run"]
    claimed = commit_board_tree(commit, root)
    if claimed is None:
        return [f"board commit {str(commit)[:12]} is not in this checkout's history (fetch it to check the claim)"]
    if claimed != tree:
        return [
            f"board commit {str(commit)[:12]} has codes/ tree {claimed[:12]}, but the run read codes/ tree "
            f"{tree[:12]}: the judgments were made against a different board than the one claimed"
        ]
    return []


def _git_bytes(root, *args):
    """Return a git command's raw stdout, or None when git or the object is unavailable."""
    try:
        out = subprocess.run(["git", *args], cwd=root, capture_output=True, check=False)
    except (OSError, ValueError):
        return None
    return out.stdout if out.returncode == 0 else None


def parent_bytes(slug, board_commit, *, root=_ROOT):
    """Return ``codes/<slug>.json`` as it is at ``board_commit``, or None when git cannot produce it."""
    return _git_bytes(root, "show", f"{board_commit}:codes/{slug}.json")


def discovery_block(
    parents,
    *,
    board_commit=None,
    root=_ROOT,
    selection="",
    tools=(),
    counts=None,
    corrections=(),
    collisions=(),
    refusals=(),
):
    """Return the summary's ``discovery`` block for a code-discovery campaign (issue #7445).

    ``parents`` are board slugs; ``board_commit`` is the commit whose codes/
    they were read from (HEAD of ``root`` when omitted), and every parent's
    bytes at that commit are hashed into ``parents.sha256`` so the pin is
    checkable with or without the git history (:func:`check_parent_snapshot`).
    ``tools`` are ``{name, commit, repo?, role?}`` rows for code outside this
    repository; ``counts`` the funnel ``children_planned, prefiltered_dominated,
    screened, gate_passed, board_advancing, new_slugs``; ``corrections``,
    ``collisions`` and ``refusals`` the rows schema/campaign_summary.schema.json
    types under ``$defs/discovery``. The block is validated against that
    definition before it is returned, so a malformed one fails here and not
    at the end of the run.
    """
    slugs = [str(x) for x in parents]
    commit = board_commit or _git(root, "rev-parse", "HEAD")
    if not commit:
        raise CampaignError("discovery_block: no board_commit given and root is not a git checkout")
    hashes = {}
    for slug in slugs:
        data = parent_bytes(slug, commit, root=root)
        if data is None:
            raise CampaignError(f"discovery_block: codes/{slug}.json is not at {commit[:12]} in {root}")
        hashes[slug] = hashlib.sha256(data).hexdigest()
    block = {
        "board_commit": commit,
        "parents": {"count": len(slugs), "slugs": slugs, "sha256": hashes},
        "counts": dict(counts or {"screened": 0, "gate_passed": 0, "board_advancing": 0}),
    }
    if selection:
        block["parents"]["selection"] = selection
    if tools:
        block["tools"] = [dict(t) for t in tools]
    if corrections:
        block["corrections"] = [dict(r) for r in corrections]
    if collisions:
        block["collisions"] = [dict(r) for r in collisions]
    if refusals:
        block["refusals"] = [dict(r) for r in refusals]
    validate_discovery(block)
    return block


def validate_discovery(block):
    """Validate a ``discovery`` block against its definition in the summary schema."""
    if jsonschema is None:  # pragma: no cover
        raise CampaignError("jsonschema is required to validate a discovery block")
    schema = _schema(SUMMARY_SCHEMA_PATH)
    sub = {"$schema": schema.get("$schema"), "$defs": schema["$defs"], "$ref": "#/$defs/discovery"}
    try:
        jsonschema.Draft202012Validator(sub).validate(block)
    except jsonschema.ValidationError as e:
        where = "/".join(str(x) for x in e.absolute_path) or "(root)"
        raise CampaignError(f"discovery/{where}: {e.message}") from None
    return block


def check_parent_snapshot(discovery, *, root=_ROOT):
    """Return the ways the recorded parent snapshot fails to reproduce, empty when it does.

    Each parent is read back as ``codes/<slug>.json`` at ``board_commit`` and
    hashed; a commit git cannot see, a parent missing at it, and a hash that
    differs from the recorded one are each one line. The acceptance criterion
    of issue #7445 in a function: the parents a campaign started from are
    recoverable from the summary alone.
    """
    problems = []
    commit = (discovery or {}).get("board_commit")
    if not commit:
        return ["no board_commit recorded"]
    if _git_bytes(root, "cat-file", "-e", f"{commit}^{{commit}}") is None:
        return [
            f"board_commit {commit[:12]} is not in this checkout's history "
            "(fetch it, or the snapshot cannot be checked here)"
        ]
    parents = (discovery or {}).get("parents") or {}
    want = parents.get("sha256") or {}
    for slug in parents.get("slugs") or []:
        data = parent_bytes(slug, commit, root=root)
        if data is None:
            problems.append(f"codes/{slug}.json is not at {commit[:12]}")
            continue
        got = hashlib.sha256(data).hexdigest()
        if slug in want and want[slug] != got:
            problems.append(
                f"codes/{slug}.json at {commit[:12]} hashes to {got[:12]}, the summary recorded {want[slug][:12]}"
            )
    return problems


def read_log_excerpt(path, *, limit=MAX_LOG_EXCERPT):
    """Read a log tail for promotion into a manifest.

    ``*.log`` is gitignored, so a note claiming "5.3M trials" or quoting a
    ladder trace points at a file no reviewer can open. Promoting the lines
    the claim rests on into the committed manifest is the cheap half of
    fixing that: it does not preserve the whole run, it preserves the
    evidence for what was written down.
    """
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError as e:
        return {"path": path, "error": str(e)}
    body = text[-limit:]
    return {
        "path": path,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "bytes": len(text.encode()),
        "truncated": len(body) < len(text),
        "excerpt": body,
    }


def _schema(path=SCHEMA_PATH):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# The submission-side hard caps, read from schema/code.schema.json at call
# time so the two schemas cannot drift apart: what a code may be at all,
# regardless of which track cell its campaign was pointed at.
def submission_caps():
    """(max blocklength, max check weight) the submission schema enforces."""
    code = _schema(CODE_SCHEMA_PATH)
    n_spec = code["properties"]["n"]
    weight = code["$defs"]["supportList"]["items"]["maxItems"]
    return n_spec["maximum"], weight


# Declared weights and blocklengths in a card's prose, for the write-time
# warning. Deliberately narrow: it must catch "w<=48" and "check weight 48"
# declarations without crying wolf on the board's own cell vocabulary
# ("weight-6", "weight-8"), where the numbers are class names under the cap.
_WEIGHT_DECL = r"(?:\bw\b|check[- ]weight|weight)\s*(?:<=|=<|≥|>=|=>|≤|=|:)?\s*(\d+)"
_N_DECL = r"\bn\b\s*(?:<=|=<|≥|>=|=>|≤|=|:)?\s*(\d+)"
_PROSE_FIELDS = (
    ("direction", ("hypothesis", "feasibility", "expected_value",
                   "what_a_negative_would_teach")),
    ("direction/bar", ("note",)),
    ("direction/novelty", ("claim", "against")),
    ("direction/abandon_criterion", ("note",)),
    ("notes", None),
)


def card_weight_warnings(obj):
    """Warnings for a card whose prose declares sizes the schema refuses.

    The campaign schema caps ``constraints.max_check_weight`` at 32 and the
    card's ``cell`` says which board the campaign aims at, but neither sees a
    weight declared in prose (issue: the hurwitz-cubical-192 card declared
    ``w<=48`` and nothing flagged it until a built code was refused at
    staging). This reads the hard caps from schema/code.schema.json at call
    time, so the two schemas cannot drift. A warning, not a refusal: prose
    matching is heuristic, and a card legitimately discussing the cap should
    still write.
    """
    import re

    max_n, max_weight = submission_caps()
    c = obj["campaign"]
    out = []
    if (c.get("constraints") or {}).get("max_check_weight", 0) > max_weight:
        out.append(
            f"constraints.max_check_weight {c['constraints']['max_check_weight']} "
            f"exceeds the submission schema's check-weight cap {max_weight}"
        )
    texts = []
    for key, fields in _PROSE_FIELDS:
        src = c.get(key)
        if src is None:
            continue
        for field in fields or (None,):
            text = src if field is None else src.get(field)
            if isinstance(text, str):
                texts.append((f"{key}" + (f"/{field}" if field else ""), text))
    for where, text in texts:
        for pattern, cap, unit in ((_WEIGHT_DECL, max_weight, "check weight"),
                                   (_N_DECL, max_n, "blocklength")):
            for match in re.finditer(pattern, text):
                value = int(match.group(1))
                if value > cap:
                    out.append(
                        f"{where}: declares {unit} {value} over the submission "
                        f"schema's cap of {cap}; no such code can be packaged"
                    )
    return out


# The outcomes an experiment row may record, and the ones that say anything
# about whether the screen ranked the member correctly. A duplicate or a
# dominated code is a fact about the board, not about the screen, so it is
# carried on the row and left out of the correlation. held is the refutation
# pass's outcome: the claim survived at the recorded depth.
VERDICTS = ("passed", "refuted", "held", "duplicate", "dominated", "not_run")
RANKING_VERDICTS = {"passed": 1, "held": 1, "refuted": 0}

# How a candidate was arrived at. The kit's samplers are rejection sampling
# with no memory between candidates, so anything driven by search.py is
# novel_generation unless its caller says otherwise.
MODES = ("novel_generation", "cross_pollination", "refinement", "repair", "enumeration", "hand_built")


def validate_summary(obj):
    """Validate a campaign summary against schema/campaign_summary.schema.json.

    Separate from :func:`validate_campaign` because the two documents answer
    different questions: the campaign file is what may be spent, the summary
    is what was. A summary that does not validate is a reporting bug and not
    a verdict bug, so this raises rather than warns and nothing downstream
    treats a summary as authoritative either way.
    """
    if jsonschema is None:  # pragma: no cover
        raise CampaignError("jsonschema is required to validate a summary")
    try:
        jsonschema.Draft202012Validator(_schema(SUMMARY_SCHEMA_PATH)).validate(obj)
    except jsonschema.ValidationError as e:
        where = "/".join(str(p) for p in e.absolute_path) or "(root)"
        raise CampaignError(f"{where}: {e.message}") from None


def spearman(xs, ys):
    """Spearman rank correlation, ties averaged; None when it is undefined.

    Undefined rather than zero when either side is constant: a screen whose
    readings are all equal, or a lane whose verdicts are all the same, has
    produced no evidence about ordering, and reporting 0.0 there would read
    as "the screen is uninformative" when the truth is "nothing was tested".
    """
    if len(xs) != len(ys) or len(xs) < 2:
        return None

    def ranks(vs):
        order = sorted(range(len(vs)), key=lambda i: vs[i])
        out = [0.0] * len(vs)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and vs[order[j + 1]] == vs[order[i]]:
                j += 1
            shared = (i + j) / 2 + 1
            for t in range(i, j + 1):
                out[order[t]] = shared
            i = j + 1
        return out

    rx, ry = ranks(xs), ranks(ys)
    n = len(rx)
    mx, my = sum(rx) / n, sum(ry) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx == 0 or syy == 0:
        return None
    return sxy / (sxx * syy) ** 0.5


def validate_campaign(obj):
    """Validate a campaign object against the schema; raise CampaignError.

    The schema does the structural work (unknown fields, malformed budgets,
    unknown stopping types, unknown family tags). What is checked here is the
    handful of things JSON Schema cannot say about one field in terms of
    another.
    """
    if jsonschema is None:  # pragma: no cover
        raise CampaignError("jsonschema is required to validate a campaign")
    if isinstance(obj, dict) and "campaign" not in obj and "id" in obj:
        # The common slip (issue #2780): the fields handed over bare. The
        # schema's own message names a missing property rather than the
        # mistake, so say what the shape is.
        raise CampaignError(
            'a campaign definition wraps its fields as {"campaign": {...}}; '
            "this object has them at the top level. scaffold_campaign(...) "
            "builds the wrapped form"
        )
    try:
        jsonschema.Draft202012Validator(_schema()).validate(obj)
    except jsonschema.ValidationError as e:
        where = "/".join(str(p) for p in e.absolute_path) or "(root)"
        raise CampaignError(f"{where}: {e.message}") from None

    c = obj["campaign"]
    for field in ("n", "k"):
        rng = (c.get("constraints") or {}).get(field)
        if rng and rng[0] > rng[1]:
            raise CampaignError(
                f"constraints.{field}: [{rng[0]}, {rng[1]}] is empty; the low bound is above the high one"
            )
    rc = c.get("run_contract")
    if rc is not None:
        holes = set(placeholders(rc["template"]))
        given = set(rc["parameters"])
        if holes - given:
            raise CampaignError(
                "run_contract: template uses "
                f"{', '.join(sorted(holes - given))} with no value in "
                "parameters, so the recorded invocation is not resolvable"
            )
        if given - holes:
            raise CampaignError(
                "run_contract: parameters declares "
                f"{', '.join(sorted(given - holes))} which the template "
                "never uses, so the recorded depth is not the depth that ran"
            )
    for cond in c["stopping"]:
        if cond["type"] == "candidates_found" and not cond.get("count"):
            raise CampaignError(
                "stopping candidates_found: needs a count, otherwise nothing says how many survivors is enough"
            )
        if cond["type"] == "no_progress" and not cond.get("experiments"):
            raise CampaignError(
                "stopping no_progress: needs experiments, otherwise nothing says how long a dry spell has to be"
            )
        if cond["type"] == "planned_complete" and not cond.get("experiments"):
            raise CampaignError(
                "stopping planned_complete: needs experiments, the number the plan runs, "
                "otherwise nothing says when it is done"
            )
        if cond["type"] == "target_reached":
            if "target" not in c["objective"]:
                raise CampaignError(
                    "stopping target_reached: objective.target is not set, so there is no target to reach"
                )
            metric = c["objective"]["metric"]
            if metric not in SCORABLE_METRICS:
                raise CampaignError(
                    f"stopping target_reached: objective.metric {metric!r} is "
                    "not computed from a survivor's (n, k, d), so the "
                    "condition could never fire; use one of "
                    f"{', '.join(SCORABLE_METRICS)}"
                )
    return obj


def load_campaign(path):
    """Load and validate a campaign definition from disk."""
    try:
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
    except json.JSONDecodeError as e:
        raise CampaignError(f"{path}: not valid JSON ({e})") from None
    camp = Campaign(validate_campaign(obj), path=path)
    home = os.path.dirname(os.path.abspath(path))
    if os.path.basename(os.path.dirname(home)) == "campaigns" and os.path.basename(home) != camp.id:
        raise CampaignError(
            f"{path}: campaign id {camp.id!r} is not the directory name "
            f"{os.path.basename(home)!r}; a copied definition would file its "
            "ledger under the campaign it was copied from"
        )
    return camp


def scaffold_campaign(
    id,
    name,
    *,
    budget,
    metric="kd2_over_n",
    direction="maximize",
    stopping=None,
    families=None,
    status="draft",
    card=None,
    **fields,
):
    """Return a validated campaign definition with the required fields filled.

    ``card`` is the direction card (issue #4028): why this campaign, where it
    is aimed, what it must beat, what it may spend, when it is dropped, and
    what a negative result would teach, as the ``direction`` block the schema
    describes. A new campaign has to state it, so ``card=None`` is refused
    here; ``direction: null`` in a committed file is reserved for the
    campaigns defined before the card existed. (``direction`` on this
    function is still the objective's maximize or minimize.) A campaign that
    enters a route knowing its first candidates are worse than the bar adds
    ``non_monotonic`` to the card, the statement of what made the route worth
    starting (issue #4237, research/AUTORESEARCH.md section 3e); the stop stays
    ``abandon_criterion``.

    The seven required fields are ``schema_version``, ``id``, ``name``,
    ``objective`` (``metric`` and ``direction``), ``budget``, and
    ``stopping``. Everything but the budget has a default worth having:
    the board's headline metric maximized, ``budget_exhausted`` as the one
    stopping rule, status ``draft``. The budget has no default on purpose,
    since a campaign with no budget is unbounded and that is the thing the
    object exists to prevent; pass at least one of ``cpu_hours``,
    ``gpu_hours``, ``walltime_hours``, ``candidates_screened``.

    ``families`` fills ``methods.families``; any other top-level campaign
    field (``constraints``, ``methods``, ``run_contract``, ``required_outputs``,
    ``notes``, ``objective`` extras such as ``target``) is passed through
    ``fields`` and validated with the rest, so a typo is rejected here rather
    than when the file is first loaded.

        spec = scaffold_campaign("gb-z341-probe", "GB over Z_341, one night",
                                 budget={"cpu_hours": 8},
                                 families=["generalized-bicycle"])
        write_campaign(spec, "research/campaigns/gb-z341-probe/campaign.json")
    """
    if card is None:
        raise CampaignError(
            "a new campaign states its direction card (issue #4028): pass "
            "card={hypothesis, cell, family, bar, budget, feasibility, "
            "novelty, expected_value, abandon_criterion, "
            "what_a_negative_would_teach}; a null direction is reserved for "
            "the campaigns defined before the card existed"
        )
    c = {
        "schema_version": 1,
        "id": id,
        "name": name,
        "status": status,
        "objective": {"metric": metric, "direction": direction},
        "direction": copy.deepcopy(card),
        "budget": dict(budget),
        "stopping": list(stopping) if stopping is not None else [{"type": "budget_exhausted"}],
    }
    if families is not None:
        c["methods"] = {"families": list(families)}
    for key, value in fields.items():
        if key == "objective":
            c["objective"].update(value)
        elif key == "methods" and "methods" in c:
            c["methods"].update(value)
        else:
            c[key] = value
    return validate_campaign({"campaign": c})


def write_campaign(campaign, path, *, overwrite=False):
    """Write a campaign definition, validated, creating its directory.

    ``campaign`` is a :class:`Campaign` or the wrapped dict
    :func:`scaffold_campaign` returns. The file is the input side of the run
    contract and other things key on it, so an existing one is refused
    unless ``overwrite=True``: editing a committed definition is a decision,
    not a side effect of re-running a scaffold. The directory name is held
    to the campaign id the way :func:`load_campaign` holds it on the way in.
    """
    obj = campaign.to_dict() if isinstance(campaign, Campaign) else campaign
    validate_campaign(obj)
    for warning in card_weight_warnings(obj):
        warnings.warn(f"{obj['campaign']['id']}: {warning}")
    path = os.path.abspath(path)
    home = os.path.dirname(path)
    if os.path.basename(os.path.dirname(home)) == "campaigns" and os.path.basename(home) != obj["campaign"]["id"]:
        raise CampaignError(
            f"{path}: campaign id {obj['campaign']['id']!r} is not the "
            f"directory name {os.path.basename(home)!r}; load_campaign would "
            "refuse this file for the same reason"
        )
    if os.path.exists(path) and not overwrite:
        raise CampaignError(f"{path} exists; pass overwrite=True to replace a committed campaign definition")
    os.makedirs(home, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
        f.write("\n")
    return path


class Campaign:
    """A validated campaign definition.

    ``path`` is where the definition was read from, and None for one built
    in memory; a ledger works either way, since nothing in it reads the file
    again. The in-memory route is for a run that does not yet want a
    directory under ``research/campaigns/``: build the spec with
    :func:`scaffold_campaign`, drive a :class:`Ledger` from it, and write the
    summary; :func:`write_campaign` commits the definition when it is worth
    keeping.
    """

    def __init__(self, obj, path=None):
        self.obj = obj
        self.path = path
        self.c = obj["campaign"]

    def to_dict(self):
        """Return a copy of the wrapped definition, as it would be on disk."""
        return copy.deepcopy(self.obj)

    # -- identity ---------------------------------------------------------
    @property
    def id(self):
        return self.c["id"]

    @property
    def name(self):
        return self.c["name"]

    @property
    def status(self):
        return self.c.get("status", "draft")

    @property
    def direction(self):
        """The direction card (issue #4028), or None for a campaign defined before it."""
        return self.c.get("direction")

    @property
    def run_contract(self):
        """The declared invocation, or None when the campaign does not fix one."""
        return self.c.get("run_contract")

    @property
    def contract_hash(self):
        """Short hash of this campaign's run contract, or None."""
        return contract_hash(self.run_contract)

    def resolved_params(self, **overrides):
        """Merge argv overrides onto the contract, and say which ones deviate.

        Returns ``(params, deviations)``. The contract supplies the values;
        an explicit override is applied, because a campaign file that cannot
        be departed from is a campaign file people stop passing, but it is
        returned separately so the experiment row records the departure. An
        override equal to the contract value is not a deviation.
        """
        base = dict((self.run_contract or {}).get("parameters") or {})
        deviations = {}
        for key, value in overrides.items():
            if value is None:
                continue
            if key in base and base[key] != value:
                deviations[key] = {"contract": base[key], "used": value}
            base[key] = value
        return base, deviations

    @property
    def families(self):
        return list((self.c.get("methods") or {}).get("families") or [])

    @property
    def required_outputs(self):
        return list(self.c.get("required_outputs") or [])

    # -- the search space -------------------------------------------------
    def in_scope(self, *, n=None, k=None, d=None, w=None, locality=None):
        """Report whether a candidate is inside the campaign search space.

        A screening filter, and only that. It answers "is this worth spending
        the next rung on", never "which cell does this belong to": the cell is
        the verifier's to compute, from the matrices and the layout.
        """
        con = self.c.get("constraints") or {}
        if n is not None and con.get("n") and not con["n"][0] <= n <= con["n"][1]:
            return False
        if k is not None and con.get("k") and not con["k"][0] <= k <= con["k"][1]:
            return False
        if d is not None and con.get("min_distance") and d < con["min_distance"]:
            return False
        if w is not None and con.get("max_check_weight") and w > con["max_check_weight"]:
            return False
        if locality is not None and con.get("locality"):
            want, order = con["locality"], ("local-2d-single", "local-2d-bilayer", "unrestricted")
            if locality not in order:
                raise CampaignError(f"unknown locality class {locality!r}; the schema's classes are {', '.join(order)}")
            # the classes nest: a single-layer code satisfies a bilayer ask
            if order.index(locality) > order.index(want):
                return False
        return True

    def score(self, *, n, k, d, geo=None):
        """Compute the objective metric for a candidate, or None."""
        metric = self.c["objective"]["metric"]
        if metric == "kd2_over_n":
            return k * d * d / n
        if metric == "geometric_efficiency":
            return geo
        if metric == "distance":
            return d
        if metric == "logical_qubits":
            return k
        return None


BUDGET_FIELDS = ("cpu_hours", "gpu_hours", "walltime_hours", "candidates_screened")


def stamp_shelf(journal, campaign_id):
    """Name the campaign in the run marker of the staging shelf ``journal`` sits on.

    A journal under ``research/candidates/<run>/`` (at any depth) stamps
    ``<run>/run.json`` with the campaign id, so the staging index can say
    which campaign each shelf served (issue #7552). A journal anywhere else
    (a test's temporary directory, a path outside the staging root) stamps
    nothing. Returns the marker written, or None.
    """
    try:
        import coordination
    except ImportError:
        return None
    root = os.path.abspath(coordination.CANDIDATES)
    rel = os.path.relpath(os.path.dirname(os.path.abspath(journal)), root)
    top = rel.split(os.sep)[0]
    if not top or top in (".", ".."):
        return None
    try:
        return coordination.register_run(os.path.join(root, top), campaign_id=campaign_id)
    except OSError:
        return None


class Ledger:
    """The running record of one campaign: what was spent, tried and found.

    It is the committed half of the evidence trail, so it names only things a
    reviewer can open: staged candidates live in the gitignored
    ``research/candidates/`` and are recorded by their parameters and verdict,
    never cited as files.

    Pass ``journal=<path>`` and each experiment is appended to a JSONL file as
    it closes, so a kill costs the current experiment rather than the run.
    :meth:`from_journal` reads one back, and :meth:`merge` folds two ledgers of
    the same campaign into one. That last part is what turns "two executors
    handed the same file" from a human comparison exercise into a campaign
    several sessions can run between them.

    One journal per executor. Two processes appending to the same file would
    interleave partial lines once a record outgrows the atomic write size, and
    separate files merge cleanly anyway.
    """

    def __init__(self, campaign, *, journal=None, manifest=None, params=None, board_root=None):
        self.campaign = campaign
        self.journal = journal
        if journal:
            stamp_shelf(journal, campaign.id)
        self.manifest_path = manifest
        # Resolved run parameters: trials, ladder depth, seeds, workers, and
        # whatever else the executor actually invoked with. Recorded as given
        # rather than re-derived, because the point is what ran, not what the
        # campaign file asked for.
        self.params = dict(params or {})
        # The checkout the board is read from. A campaign may judge against a
        # board other than the one its own code lives in (a pinned worktree),
        # so the board snapshot and every board-claim check resolve against
        # this root. Left to default, the ledger would record -- and accept --
        # the board of its own working directory, which is not the board it
        # actually read when ``--board-root`` names another checkout.
        self.board_root = os.path.abspath(board_root) if board_root else _ROOT
        self.snapshot = repo_snapshot()
        # The board the run's judgments read, as a codes/ tree id, so a note
        # or a discovery block that names a board commit can be checked
        # against what was actually read (issue #10055).
        board = board_snapshot(root=self.board_root)
        board["root"] = self.board_root
        self.snapshot["board"] = board
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.log_excerpts = []
        self.spent = dict.fromkeys(BUDGET_FIELDS, 0)
        self._t0 = time.monotonic()
        self._walltime_base = 0.0
        self.experiments = []
        self.survivors = []
        self.retracted = []
        self.negative_results = []
        # Crashes, kept apart from negatives. A sweep that ran and found
        # nothing and a sweep whose generator raised produce the same
        # survivor count, and a summary that cannot tell them apart reports
        # a clean double negative while having measured nothing (#2761).
        self.errors = []
        self.frontier_advances = 0
        # The discovery block (issue #7445): what a code-discovery campaign
        # started from and what became of it, set once by record_discovery
        # and written into the summary and the manifest when present.
        self.discovery = None
        self._current = None
        self._exp_t0 = None
        self._mark = (0, 0, 0)
        self._dry_streak = 0

    # -- experiments ------------------------------------------------------
    def start_experiment(self, family, *, seed=None, note="", mode=None, params=None, **overrides):
        """Begin one run: a family, a budget slice, a seed, and its depth.

        Any further keyword is an argv-style override of the campaign's run
        contract. The resolved parameters and the contract hash are stamped
        on the experiment row, so the depth a lane ran at is readable off
        the committed summary rather than reconstructed from a shell
        history, and an override is recorded as a deviation rather than
        silently applied.
        """
        if family not in self.campaign.families and self.campaign.families:
            raise CampaignError(
                f"family {family!r} is not one of this campaign's families ({', '.join(self.campaign.families)})"
            )
        if mode is not None and mode not in MODES:
            raise CampaignError(f"mode {mode!r} is not one of {', '.join(MODES)}")
        resolved, deviations = self.campaign.resolved_params(**overrides)
        # The construction parameters that identify this family member sit
        # beside the resolved run parameters, because a later session matches
        # on both: "was this member screened" and "at what depth".
        resolved.update(params or {})
        self._current = {
            "family": family,
            "seed": seed,
            "note": note,
            "spent": dict.fromkeys(BUDGET_FIELDS, 0),
            "survivors": 0,
        }
        if mode is not None:
            self._current["mode"] = mode
        if self.campaign.run_contract or resolved:
            self._current["params"] = resolved
            self._current["contract_hash"] = self.campaign.contract_hash
        if deviations:
            self._current["contract_deviations"] = deviations
        self._exp_t0 = time.monotonic()
        self._mark = (len(self.survivors), len(self.negative_results), len(self.errors))
        return self._current

    def record_screen(self, *, trials, d=None, backend=None, rung=None, n=None, k=None, tool=None):
        """Record what the cheap screen read on the open experiment.

        ``d`` is the lightest logical weight the screen found, which is an
        upper bound and never a claim: the gate is the only thing that
        decides. ``trials`` is required because the reading is meaningless
        without the depth it was read at, and ``backend`` because NumPy
        iterations and fast-RIS samples are not comparable budgets
        (AUTORESEARCH.md section 3), so the count alone does not identify
        the depth.

        A reading from a search outside this repository is ``backend="external"``
        with ``tool`` naming it (issue #8508). Pass ``trials=None`` when the tool
        has no trial count.
        """
        if self._current is None:
            raise CampaignError("record_screen without start_experiment")
        if (backend == "external") != bool(tool):
            raise CampaignError('record_screen: backend="external" and tool= go together')
        if not (trials is None and backend == "external") and (trials is None or int(trials) < 1):
            raise CampaignError("record_screen: trials must be at least 1")
        screened = {"d": None if d is None else int(d)}
        if trials is not None:
            screened = {"trials": int(trials), **screened}
        if tool:
            screened["tool"] = str(tool)
        # The efficiency the reading implies, carried rather than left to be
        # recomputed: a later session plotting the campaign should not have
        # to guess which n the screen was reading against.
        if d is not None and n and k:
            screened["kd2_over_n"] = k * d * d / n
        if backend is not None:
            screened["backend"] = backend
        if rung is not None:
            screened["rung"] = int(rung)
        self._current["screened"] = screened
        return screened

    def record_verdict(self, verdict):
        """Record what the gate said about the open experiment's member.

        ``not_run`` is the ordinary case and the one worth recording: it
        says the member was screened and discarded before the gate, which is
        what stops the next session paying for it again.
        """
        if self._current is None:
            raise CampaignError("record_verdict without start_experiment")
        if verdict not in VERDICTS:
            raise CampaignError(f"verdict {verdict!r} is not one of {', '.join(VERDICTS)}")
        self._current["verdict"] = verdict
        return verdict

    def screen_quality(self):
        """Per family, how well the screen's ordering matched the gate's.

        Over the rows that carry both a screened distance and a gate verdict
        that says something about ordering (passed or refuted). Reported with
        the pair count beside it: a correlation over three rows is noise, and
        folding the two into one number would hide that.
        """
        by_family = {}
        for exp in self.experiments:
            d = (exp.get("screened") or {}).get("d")
            rank = RANKING_VERDICTS.get(exp.get("verdict"))
            if d is None or rank is None:
                continue
            by_family.setdefault(exp["family"], ([], []))
            xs, ys = by_family[exp["family"]]
            xs.append(d)
            ys.append(rank)
        out = []
        for family in sorted(by_family):
            xs, ys = by_family[family]
            row = {"family": family, "pairs": len(xs), "spearman": spearman(xs, ys)}
            if row["spearman"] is None:
                row["note"] = "undefined: the rows carry no spread in the screen or in the verdict"
            out.append(row)
        return out

    def end_experiment(self, *, empty_ok=False):
        """Close the current run, fold it into the ledger, and journal it.

        The experiment's own wall time is measured here rather than reported,
        for the same reason the campaign's is: it is the only number a merged
        or replayed ledger can add up, and a cap nothing observes is advisory.

        An experiment that screened nothing has to say which kind of nothing
        it was. A generator that raised and a sampler that yields nothing at
        these parameters both close with zero screened, and only one of them
        measured anything, so a zero closes only through
        :meth:`record_error` or an explicit ``empty_ok=True``. Filing the
        crash as a negative and closing normally, which is what a driver
        reaches for first, is exactly the path that is refused.
        """
        if self._current is None:
            raise CampaignError("end_experiment without start_experiment")
        exp = self._current
        # Evidence that something ran: budget spent, a recorded screen
        # reading, a gate verdict, or a survivor. A negative result is not
        # on that list on purpose, because filing the crash as a negative is
        # the pattern that hid both failures.
        measured = (
            any(v > 0 for k, v in exp["spent"].items() if k != "walltime_hours")
            or exp.get("screened")
            or exp.get("verdict")
            or exp.get("survivors")
        )
        if not exp.get("aborted") and not empty_ok and not measured:
            raise CampaignError(
                "end_experiment: this experiment screened zero candidates and "
                "did not say why. If the generator failed, call "
                "record_error(what, detail) so the summary separates it from "
                "a result; if the sampler legitimately yields nothing at these "
                "parameters, close with end_experiment(empty_ok=True). A zero "
                "filed as a negative is indistinguishable from a search that "
                "ran, which is how two broken sweeps read as clean negatives"
            )
        elapsed = (time.monotonic() - self._exp_t0) / 3600
        exp["spent"]["walltime_hours"] = max(exp["spent"]["walltime_hours"], elapsed)
        self.experiments.append(exp)
        # An aborted experiment measured nothing, so it neither resets nor
        # advances the no-progress streak: a campaign cannot stop for lack of
        # progress on the strength of a crash.
        if exp.get("aborted"):
            pass
        elif exp["survivors"]:
            self._dry_streak = 0
        else:
            self._dry_streak += 1
        si, ni, ei = self._mark
        self._append_journal(exp, self.survivors[si:], self.negative_results[ni:], self.errors[ei:])
        self._current = None
        self._exp_t0 = None
        # The boundary is where a manifest is worth writing: it is the point
        # at which the numbers a note would quote become final, and a run
        # killed after it still leaves a manifest covering what closed.
        if self.manifest_path:
            write_manifest(self.manifest(), self.manifest_path)
        return exp

    # -- the journal ------------------------------------------------------
    def _append_journal(self, exp, survivors, negatives, errors=()):
        """Append one experiment and what it produced, then force it to disk."""
        if not self.journal:
            return None
        record = {
            "record_version": JOURNAL_VERSION,
            "campaign_id": self.campaign.id,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "experiment": exp,
            "survivors": list(survivors),
            "negative_results": list(negatives),
            "errors": list(errors),
        }
        parent = os.path.dirname(os.path.abspath(self.journal))
        os.makedirs(parent, exist_ok=True)
        with open(self.journal, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return self.journal

    @classmethod
    def from_journal(cls, campaign, path):
        """Rebuild a ledger from one journal, or several merged.

        What a journal cannot restore is spend recorded outside any
        experiment, since nothing closes to carry it, and the in-flight
        experiment the kill interrupted. Everything that closed is here.
        """
        paths = [path] if isinstance(path, (str, os.PathLike)) else list(path)
        if not paths:
            raise CampaignError("from_journal: no journal given")
        out = None
        for one in paths:
            led = cls(campaign)
            led._replay(one)
            out = led if out is None else out.merge(led)
        return out

    def _replay(self, path):
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                if i == len(lines) - 1:
                    break  # the tail a kill truncated
                raise CampaignError(
                    f"{path}: line {i + 1} is not valid JSON, and it is not "
                    "the last line, so this is corruption rather than an "
                    "interrupted write"
                ) from None
            if rec.get("campaign_id") != self.campaign.id:
                raise CampaignError(
                    f"{path}: journal is for campaign {rec.get('campaign_id')!r}, not {self.campaign.id!r}"
                )
            exp = rec.get("experiment") or {}
            exp.setdefault("spent", dict.fromkeys(BUDGET_FIELDS, 0))
            self.experiments.append(exp)
            self.survivors.extend(rec.get("survivors") or [])
            self.negative_results.extend(rec.get("negative_results") or [])
            self.retracted.extend(rec.get("retracted") or [])
            # A version-1 record has no errors field; it predates the
            # distinction and is read as having recorded none.
            self.errors.extend(rec.get("errors") or [])
        self.spent = {f: sum(e["spent"].get(f, 0) for e in self.experiments) for f in BUDGET_FIELDS}
        self._recount()
        return self

    def merge(self, other):
        """Fold another executor's ledger for the same campaign into a new one.

        Experiments are keyed by ``(family, seed)``: the same family at the
        same seed is the same deterministic work, so it is counted once and
        its budget is not charged twice. An experiment with no seed cannot be
        told apart from another, so both copies are kept; that over-counts the
        budget rather than silently discarding work someone paid for.

        Survivors are unioned on the verifier's fingerprint, so one code found
        by two executors is one survivor rather than two. Wall time is the sum
        of the merged experiments' own measured wall times, because two
        executors that ran in parallel each consumed theirs. Neither input
        ledger is modified.
        """
        if other.campaign.id != self.campaign.id:
            raise CampaignError(
                f"merge: {other.campaign.id!r} is a different campaign from "
                f"{self.campaign.id!r}; their budgets and objectives are not "
                "the same task and adding them up would say nothing"
            )
        out = Ledger(self.campaign)
        # the discovery block is campaign-level: whichever executor recorded it
        out.discovery = self.discovery if self.discovery is not None else other.discovery
        seen, dropped = set(), []
        for src in (self, other):
            for exp in src.experiments:
                key = (exp.get("family"), exp.get("seed"))
                if exp.get("seed") is not None and key in seen:
                    dropped.append(exp)
                    continue
                seen.add(key)
                out.experiments.append(exp)
        out.spent = {
            f: self.spent.get(f, 0) + other.spent.get(f, 0) - sum(d["spent"].get(f, 0) for d in dropped)
            for f in BUDGET_FIELDS
        }
        keys = set()
        for src in (self, other):
            for row in src.survivors:
                key = row.get("fingerprint") or (row.get("n"), row.get("k"), row.get("d"), tuple(row.get("cell") or ()))
                if key in keys:
                    continue
                keys.add(key)
                out.survivors.append(row)
        for src in (self, other):
            for neg in src.negative_results:
                if neg not in out.negative_results:
                    out.negative_results.append(neg)
        for src in (self, other):
            for ret in getattr(src, "retracted", []):
                if ret not in out.retracted:
                    out.retracted.append(ret)
        for src in (self, other):
            for err in src.errors:
                if err not in out.errors:
                    out.errors.append(err)
        out._recount()
        return out

    def _recount(self):
        """Recompute the derived counters from the rows now held."""
        self.frontier_advances = sum(1 for r in self.survivors if r.get("advanced_frontier"))
        self._walltime_base = sum(e.get("spent", {}).get("walltime_hours", 0) for e in self.experiments)
        streak = 0
        for exp in reversed(self.experiments):
            if exp.get("aborted"):
                continue
            if exp.get("survivors"):
                break
            streak += 1
        self._dry_streak = streak

    def spend(self, **amounts):
        """Record consumption against the budget."""
        for field, amount in amounts.items():
            if field not in BUDGET_FIELDS:
                raise CampaignError(f"unknown budget field {field!r}")
            if amount < 0:
                raise CampaignError(f"{field}: cannot spend a negative amount")
            self.spent[field] += amount
            if self._current is not None:
                self._current["spent"][field] += amount

    def record_candidate(self, doc, verdict, *, advanced_frontier=None):
        """Record a validated survivor.

        ``verdict`` is what ``validate_candidate`` returned. Anything without
        ``passed: true`` is refused rather than recorded, so no summary can
        report a find the gate did not accept.
        """
        if not (verdict or {}).get("passed"):
            raise CampaignError(
                "record_candidate: the verdict does not say passed: true. A "
                "candidate is not a find until the gate accepts it"
            )
        if self._current is None:
            raise CampaignError(
                "record_candidate without start_experiment: a survivor no "
                "experiment accounts for leaves the ledger contradicting "
                "itself about what the budget bought"
            )
        gates = verdict.get("gates") or {}
        novelty = gates.get("novelty") or {}
        if advanced_frontier is None:
            advanced_frontier = bool(novelty.get("board_advancing"))
        row = {
            "n": doc["n"],
            "k": doc["k"],
            "d": doc["distance"]["d"],
            # the weight class the verifier computed; the gate does not put a
            # raw max check weight in its verdict
            "weight_class": (verdict.get("candidate") or {}).get("weight_class")
            or (gates.get("verify") or {}).get("weight_class"),
            "cell": novelty.get("cell"),
            "board_advancing": novelty.get("board_advancing"),
            # the entries that beat it, in the gate's words, so a survivor
            # that did not advance the frontier says who holds it (issue #5700)
            "dominated_by": list(novelty.get("dominated_by") or []),
            "fingerprint": (verdict.get("candidate") or {}).get("fingerprint"),
            "advanced_frontier": bool(advanced_frontier),
            "labels": list(verdict.get("labels") or []),
            # the manifest's record of the whole verdict, which the row does
            # not keep
            "verdict_fingerprint": _verdict_fingerprint(verdict),
            # the code's own identity, independent of which gate run saw it:
            # what a later reconciliation across ladder seeds keys on (issue #8509)
            "checks_sha256": _checks_sha256(doc),
        }
        self.survivors.append(row)
        self._current["survivors"] += 1
        # The best verified efficiency this row bought, beside the screen's
        # reading of the same member. The two disagree exactly when it
        # matters, which is what the curve is for.
        if row["n"]:
            eff = row["k"] * row["d"] * row["d"] / row["n"]
            prev = self._current.get("verified_kd2_over_n")
            self._current["verified_kd2_over_n"] = eff if prev is None else max(prev, eff)
        if advanced_frontier:
            self.frontier_advances += 1
        return row

    def frontier_survivors(self):
        """Return the survivor rows the gate labeled board-advancing.

        These are the rows a driver may promote. ``survivors`` is every
        validated code; promoting all of them is how the greedy campaign of
        issue #5700 filed dominated codes as frontier submissions.
        """
        return [r for r in self.survivors if r.get("advanced_frontier")]

    def non_frontier_survivors(self):
        """Return the survivor rows the gate labeled dominated.

        Valid codes and non-frontier results (AGENTS.md, The motto): each row
        carries ``dominated_by`` in the gate's words. They belong in the
        summary and the fieldnote, never in a PR; ``kit/promote.py`` and
        ``./qldpc submit`` refuse them, with no opt-in.
        """
        return [r for r in self.survivors if not r.get("advanced_frontier")]

    def _find_survivor(self, key):
        """Locate a recorded survivor by fingerprint, identity tuple, or index."""
        if isinstance(key, int):
            if 0 <= key < len(self.survivors):
                return key
            return None
        if isinstance(key, dict):
            digest = key.get("checks_sha256")
            if digest is not None:
                for i, row in enumerate(self.survivors):
                    if row.get("checks_sha256") == digest:
                        return i
            fp = key.get("fingerprint")
            ident = (key.get("n"), key.get("k"), key.get("d"))
            if digest is not None and fp is None:
                # a code named by its checks is that code; (n, k, d) would
                # match any other code with the same parameters
                ident = None
        else:
            fp = key
            ident = None
        if fp is not None:
            for i, row in enumerate(self.survivors):
                if row.get("fingerprint") == fp:
                    return i
        if ident is not None and all(v is not None for v in ident):
            for i, row in enumerate(self.survivors):
                if (row.get("n"), row.get("k"), row.get("d")) == ident:
                    return i
        return None

    def restate_survivor(self, key, *, d, reason="", recorded=None, **kw):
        """Rewrite a survivor's distance in place to a later, lighter reading.

        The originally recorded values are kept under ``recorded`` so the
        history of the claim is not lost (issue #3617). ``frontier_advances``
        is left as-is: a restate is still a survivor, only at a different bound.
        """
        i = self._find_survivor(key)
        if i is None:
            raise CampaignError(f"restate_survivor: no survivor matching {key!r}")
        row = self.survivors[i]
        if recorded is None:
            recorded = {"n": row.get("n"), "k": row.get("k"), "d": row.get("d")}
        row["recorded"] = recorded
        row["d"] = int(d)
        if reason:
            row["restate_reason"] = reason
        return row

    def retract_survivor(self, key, *, reason="", recorded=None, d=None, **kw):
        """Move a survivor whose claim no longer stands into ``retracted``.

        Loses no information: the original row (and the reason) travel with
        it. ``frontier_advances`` is decremented when the retracted row had
        advanced the frontier, so a retracted claim stops counting.
        """
        i = self._find_survivor(key)
        if i is None:
            raise CampaignError(f"retract_survivor: no survivor matching {key!r}")
        row = self.survivors.pop(i)
        entry = dict(row)
        entry["reason"] = reason
        if recorded is None:
            recorded = {"n": row.get("n"), "k": row.get("k"), "d": row.get("d")}
        entry["recorded"] = recorded
        if d is not None:
            entry["d"] = int(d)
        self.retracted.append(entry)
        if row.get("advanced_frontier"):
            self.frontier_advances = max(0, self.frontier_advances - 1)
        return entry

    def retract_refuted(self, staged, *, reason=None):
        """Retract every survivor whose code a deep ladder refuted under any seed (issue #8509).

        ``staged`` is an iterable of ``(doc, record)`` pairs: a staged
        candidate document and the gate record ``coordination.py gate`` wrote
        beside it (``<stem>.verdict.json``: the verdict plus ``deep_verify``
        and ``submittable``). The ladder is stochastic in its sampling seed, so
        one code can hold under one seed and be cut under another; a validated
        lighter logical under any seed bounds d from above, so the code is
        refuted whatever the other seeds read. Records are grouped by
        :func:`reconcile_ladder` on the code's checks hash, and every survivor
        row of a refuted code is moved to ``retracted`` at the lightest
        corrected distance: rows recorded with ``checks_sha256`` match on it,
        and older rows without it match on the gate fingerprint the record
        carries, never on ``(n, k, d)`` alone, which another code can share.
        ``frontier_advances`` is recounted. Returns the retracted rows.
        """
        out = []
        for digest, row in reconcile_ladder(staged).items():
            if row["corrected"] is None:
                continue
            why = reason or (
                f"the deep ladder found a logical of weight {row['corrected']} below the claimed "
                f"d={row['d']} under at least one sampling seed" + (" (another seed held it)" if row["held"] else "")
            )
            for i in reversed(range(len(self.survivors))):
                r = self.survivors[i]
                same = r.get("checks_sha256") == digest or (
                    r.get("checks_sha256") is None and r.get("fingerprint") in row["fingerprints"]
                )
                if not same:
                    continue
                out.append(
                    self.retract_survivor(
                        i,
                        reason=why,
                        recorded={"n": r.get("n"), "k": r.get("k"), "d": r.get("d"), "checks_sha256": digest},
                        d=row["corrected"],
                    )
                )
        self._recount()
        return out

    def dedup_survivors(self):
        """Keep one survivor row per code (by checks hash, else gate fingerprint); returns the rows dropped."""
        seen, keep, dropped = set(), [], []
        for r in self.survivors:
            key = r.get("checks_sha256") or ("fp", r.get("fingerprint"), r.get("n"), r.get("k"), r.get("d"))
            if key in seen:
                dropped.append(r)
                continue
            seen.add(key)
            keep.append(r)
        self.survivors = keep
        self._recount()
        return dropped

    # Aliases covering the vocabulary the issue and readers use.
    restated_survivor = restate_survivor
    retracted_survivor = retract_survivor
    restate = restate_survivor
    retract = retract_survivor
    record_retraction = retract_survivor
    mark_retracted = retract_survivor
    record_restate = restate_survivor

    def record_discovery(self, block):
        """Attach the ``discovery`` block (:func:`discovery_block`) to this campaign's summary.

        The block's ``board_commit`` is the board the campaign says it worked
        from; it is refused when its ``codes/`` differs from the board this
        run reads, because every survivor, novelty and peer-audit judgment the
        run makes is against the latter (issue #10055). Run from a checkout of
        the board you mean to claim, or claim the board you are on.
        """
        block = validate_discovery(dict(block))
        board = (self.snapshot or {}).get("board") or {}
        if board.get("codes_tree"):
            problems = board_claim_problems(board, block["board_commit"], root=self.board_root)
            if problems:
                raise CampaignError("record_discovery: " + "; ".join(problems))
        self.discovery = block
        return self.discovery

    def record_negative(self, what, detail, *, assumptions=None, revisit_if=None, family=None, params=None):
        """Record something that did not work, and why.

        A closed family, a wall, a ladder that collapsed. This is the half of a
        campaign that survives a zero-submission run, and the next searcher
        pays for it twice if it is not written down.

        ``assumptions`` and ``revisit_if`` (issue #4233) are what let a later
        session reuse the negative rather than only find it: the
        preconditions it depends on (the family and check weight, the n
        range, the backend and trial depth, how the gate behaved), and the
        one concrete change that would make the route worth retrying. Both
        are optional; a negative with neither is still a record, only one
        that cannot say whether its reason still applies. ``family`` and
        ``params`` default to the open experiment's, so ``./qldpc negatives``
        can answer by family and parameter.
        """
        item = {"what": what, "detail": detail}
        if assumptions is not None:
            if (
                isinstance(assumptions, str)
                or not isinstance(assumptions, (list, tuple))
                or not assumptions
                or not all(isinstance(a, str) and a.strip() for a in assumptions)
            ):
                raise CampaignError(
                    "record_negative: assumptions is a non-empty list of strings, one precondition each"
                )
            item["assumptions"] = list(assumptions)
        if revisit_if is not None:
            if not isinstance(revisit_if, str) or not revisit_if.strip():
                raise CampaignError(
                    "record_negative: revisit_if is a sentence naming the change that would make this worth retrying"
                )
            item["revisit_if"] = revisit_if
        current = self._current or {}
        family = current.get("family") if family is None else family
        params = current.get("params") if params is None else params
        if family:
            item["family"] = family
        if params:
            item["params"] = dict(params)
        self.negative_results.append(item)

    def record_error(self, what, detail):
        """Record that the open experiment crashed, as distinct from losing.

        Marks the experiment aborted and files the failure under ``errors``
        rather than ``negative_results``. The difference is the whole point:
        a negative is a measurement, an error is the absence of one, and a
        summary that reports them under one heading reads a broken generator
        as a closed family.
        """
        if self._current is None:
            raise CampaignError("record_error without start_experiment")
        self._current["aborted"] = True
        self.errors.append({"what": what, "detail": detail, "experiment": len(self.experiments)})

    # -- stopping ---------------------------------------------------------
    def consumed(self):
        """Report what has been spent, with wall time read off the clock.

        ``walltime_hours`` is measured rather than reported: a cap nothing
        observes is advisory, and the budget object exists to be enforceable.
        """
        out = dict(self.spent)
        measured = self._walltime_base + (time.monotonic() - self._t0) / 3600
        out["walltime_hours"] = max(out["walltime_hours"], measured)
        return out

    def budget_exhausted(self):
        """Name the first budget field that has been reached, or None."""
        budget, spent = self.campaign.c["budget"], self.consumed()
        for field, cap in budget.items():
            if spent.get(field, 0) >= cap:
                return field
        return None

    def best_score(self):
        """Return the best objective over the validated survivors, or None.

        Read off the recorded survivor rows and nowhere else, so a stopping
        condition on the objective cannot fire on a screening number for a
        candidate the gate went on to refuse.
        """
        scores = [
            s for s in (self.campaign.score(n=r["n"], k=r["k"], d=r["d"]) for r in self.survivors) if s is not None
        ]
        if not scores:
            return None
        up = self.campaign.c["objective"]["direction"] == "maximize"
        return max(scores) if up else min(scores)

    def stop_reason(self):
        """Which stopping condition has fired, as (type, detail), or None."""
        for cond in self.campaign.c["stopping"]:
            kind = cond["type"]
            if kind == "budget_exhausted":
                field = self.budget_exhausted()
                if field:
                    cap = self.campaign.c["budget"][field]
                    spent = self.consumed()[field]
                    return kind, f"{field} reached {spent:g} of {cap:g}"
            elif kind == "frontier_advance" and self.frontier_advances:
                return kind, f"{self.frontier_advances} validated frontier advance(s)"
            elif kind == "candidates_found" and len(self.survivors) >= cond["count"]:
                return kind, f"{len(self.survivors)} validated survivors"
            elif kind == "no_progress" and self._dry_streak >= cond["experiments"]:
                return kind, f"{self._dry_streak} experiments with no survivor"
            elif kind == "planned_complete":
                # The plan is done when every experiment it declared has run
                # to the end; an aborted one measured nothing and does not
                # count (issue #8510). A campaign that finishes its planned
                # lanes with budget left is closed, not paused.
                done = sum(1 for e in self.experiments if not e.get("aborted"))
                if done >= cond["experiments"]:
                    left = ", ".join(
                        f"{f} {self.campaign.c['budget'][f] - self.consumed().get(f, 0):g} unspent"
                        for f in self.campaign.c["budget"]
                        if self.campaign.c["budget"][f] - self.consumed().get(f, 0) > 0
                    )
                    return kind, f"all {cond['experiments']} planned experiments ran" + (f"; {left}" if left else "")
            elif kind == "target_reached":
                best = self.best_score()
                if best is None:
                    continue
                target = self.campaign.c["objective"]["target"]
                up = self.campaign.c["objective"]["direction"] == "maximize"
                if (best >= target) if up else (best <= target):
                    return kind, f"objective reached {best:g} against {target:g}"
        return None

    # -- provenance -------------------------------------------------------
    def attach_log(self, path, *, why=""):
        """Promote a log, or its tail, into the manifest.

        Call it for the log a written claim rests on, and say in ``why``
        which claim. An excerpt nobody can connect to an assertion is
        weight without evidence.
        """
        rec = read_log_excerpt(path)
        rec["why"] = why
        self.log_excerpts.append(rec)
        return rec

    def manifest(self):
        """Build the citable record of what this run was and what it ran on.

        ``summary.json`` says what a campaign found. This says what produced
        it: the code snapshot, the parameters actually invoked, the seeds,
        the spend, and the gate verdict fingerprints of every survivor. The
        two are separate files because they answer to different readers. A
        reviewer checking a claim needs this one, and it has to be committed
        next to the note for that to be worth anything.

        Verdicts are fingerprinted rather than copied: the manifest owes only
        enough to tell whether a saved verdict is the one the run recorded.
        The gate refutes with a random seed unless given one, so a rerun does
        not reproduce the fingerprint.
        """
        return {
            "manifest_version": MANIFEST_VERSION,
            "campaign_id": self.campaign.id,
            "started_at": self.started_at,
            "written_at": datetime.now(timezone.utc).isoformat(),
            "snapshot": self.snapshot,
            **({"discovery": self.discovery} if self.discovery is not None else {}),
            "params": self.params,
            "seeds": [e.get("seed") for e in self.experiments if e.get("seed") is not None],
            "experiments": len(self.experiments),
            "consumed": {f: round(v, 3) for f, v in self.consumed().items() if v},
            # Dead ends travel with the run, not only with the summary. A
            # stage-only run that is never promoted writes no note, and
            # AUTORESEARCH.md counts collapsed ladders and closed routes as
            # required content, so the manifest has to carry them or they are
            # lost with the staging directory.
            "negative_results": list(self.negative_results),
            "errors": list(self.errors),
            "aborted_experiments": sum(1 for e in self.experiments if e.get("aborted")),
            "survivor_verdicts": [
                {"n": s.get("n"), "k": s.get("k"), "d": s.get("d"), "fingerprint": s.get("verdict_fingerprint")}
                for s in self.survivors
            ],
            "logs": self.log_excerpts,
            "authority": "this manifest records what ran; what a run is "
            "allowed to claim is still decided by "
            "verify/validate_candidate.py",
        }

    # -- output -----------------------------------------------------------
    def summary(self, *, status=None, report=None):
        """Build the machine-readable campaign summary.

        Written beside the definition when a campaign ends. Zero survivors is a
        complete, reportable outcome: the ledger and the negative results are
        the finding in that case. ``status`` defaults to what happened, so an
        interrupted run does not file itself as completed.
        """
        fired = self.stop_reason()
        budget = self.campaign.c["budget"]
        spent = self.consumed()
        shown = [f for f in BUDGET_FIELDS if spent[f] and (f != "walltime_hours" or f in budget)]
        if status is None:
            status = "completed" if fired else "paused"
        return {
            "summary_version": SUMMARY_VERSION,
            "campaign_id": self.campaign.id,
            "campaign_name": self.campaign.name,
            "status": status,
            # A summary without these is not reproducible from itself: it
            # reports what was found and leaves what produced it in a shell
            # history. The manifest holds the same two fields, so a summary
            # separated from its manifest still identifies its own run.
            "snapshot": self.snapshot,
            **({"discovery": self.discovery} if self.discovery is not None else {}),
            "params": self.params,
            "objective": self.campaign.c["objective"],
            # Why this campaign at all: the direction card (issue #4028),
            # copied so a later session reading summaries alone can tell a
            # direction abandoned for a reason from one nobody came back to.
            # None for the campaigns defined before the card existed.
            "direction": self.campaign.direction,
            # What the lanes were supposed to run at, beside what each one
            # did. Two summaries carrying the same contract_hash screened at
            # the same depth; that is the comparison AUTORESEARCH.md 5b
            # currently reconstructs after the fact.
            "run_contract": self.campaign.run_contract,
            "contract_hash": self.campaign.contract_hash,
            "stopped_by": {"type": fired[0], "detail": fired[1]}
            if fired
            else {"type": None, "detail": "still running"},
            "budget": {
                "declared": budget,
                "consumed": {f: round(spent[f], 3) for f in shown},
                "remaining": {f: round(budget[f] - spent.get(f, 0), 3) for f in budget},
            },
            "experiments": [
                {k: v for k, v in e.items() if k not in ("spent", "contract_hash")} for e in self.experiments
            ],
            # How well the cheap screen ordered this campaign's candidates
            # against the gate, per family. Rank correlation, not error: the
            # screen is a ranking instrument, and the only question a later
            # session can act on is whether its ordering can be trusted to
            # spend a ladder budget, or only to discard.
            "screen_quality": self.screen_quality(),
            "survivors": self.survivors,
            "retracted": self.retracted,
            "frontier_advances": self.frontier_advances,
            # The split a reader needs before trusting a find count: the
            # survivors that advanced the frontier are the finds, and these
            # passed the gate and are dominated, each row naming by whom.
            "non_frontier_survivors": len(self.non_frontier_survivors()),
            "negative_results": self.negative_results,
            # Crashes beside, not among, the negatives. An experiment that
            # aborted is counted here and flagged on its row, so "N
            # experiments, 0 survivors" can be read as what was measured
            # rather than what was attempted.
            "errors": self.errors,
            "aborted_experiments": sum(1 for e in self.experiments if e.get("aborted")),
            "required_outputs": self.campaign.required_outputs,
            "report": report,
            "authority": "candidates listed here passed "
            "verify/validate_candidate.py; nothing here is a "
            "board entry until a human reviews and submits it",
        }


def _checks_sha256(doc):
    """Return the verifier's checks hash of ``doc``, or None when it cannot be computed.

    ``qldpc_verify.checks_sha256`` is the hash certificates bind to: it names
    the check rows on the labeled qubits and nothing about formatting or row
    order, so two gate runs on one staged code agree on it whatever seed they
    used. Imported lazily, so the module stays importable without verify/.
    """
    try:
        import sys

        vdir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "verify")
        if vdir not in sys.path:
            sys.path.insert(0, vdir)
        import qldpc_verify

        return qldpc_verify.checks_sha256(doc)
    except Exception:  # noqa: BLE001 - a row without the hash still records; reconciliation falls back
        return None


def reconcile_ladder(staged):
    """Group gate records by code and read the strictest verdict (issue #8509).

    ``staged`` is an iterable of ``(doc, record)`` pairs, ``record`` the gate
    record ``coordination.py gate`` writes beside a staged candidate. Returns
    ``{checks_sha256: {"n", "k", "d", "held", "corrected", "fingerprints",
    "records"}}``: ``held`` is True when some record was passed and
    submittable, ``corrected`` the lightest ``deep_verify.corrected_d`` over
    the records that passed the gate and were cut by the ladder (None when
    none were), ``fingerprints`` the gate fingerprints seen for the code, and
    ``records`` how many records were read. A code with any ``corrected``
    value is refuted: a validated lighter logical under one seed is not
    undone by a hold under another.
    """
    groups = {}
    for doc, record in staged:
        digest = _checks_sha256(doc)
        if digest is None:
            continue
        rec = record or {}
        row = groups.setdefault(
            digest,
            {
                "n": doc.get("n"),
                "k": doc.get("k"),
                "d": (doc.get("distance") or {}).get("d"),
                "held": False,
                "corrected": None,
                "fingerprints": set(),
                "records": 0,
            },
        )
        row["records"] += 1
        fp = (rec.get("candidate") or {}).get("fingerprint")
        if fp:
            row["fingerprints"].add(fp)
        dv = rec.get("deep_verify") or {}
        if rec.get("passed") and rec.get("submittable") is True:
            row["held"] = True
        elif rec.get("passed") and isinstance(dv.get("corrected_d"), int) and dv.get("submittable") is False:
            cut = dv["corrected_d"]
            row["corrected"] = cut if row["corrected"] is None else min(row["corrected"], cut)
    return groups


def _verdict_fingerprint(v):
    """Hash one gate verdict, short and independent of key order."""
    return hashlib.sha256(json.dumps(v, sort_keys=True, default=str).encode()).hexdigest()[:16]


def write_manifest(manifest, path):
    """Write a run manifest, creating its directory."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    return path


def _row_efficiency(exp):
    """Return the screened and verified efficiencies a row implies.

    Both are read off the row when it carries them, and derived from the
    member's own parameters when it does not, so a summary backfilled from a
    run that predates the field still plots. The verified value is derived
    only for a row the gate passed: a screened reading is an upper bound on
    the distance, and treating one as verified would put a number on the
    curve that no gate ever accepted.
    """
    screened = exp.get("screened") or {}
    params = exp.get("params") or {}

    def _num(key):
        v = params.get(key)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    n, k, d = _num("n"), _num("k"), screened.get("d")
    derived = (k * d * d / n) if (n and k and d) else None
    screened_eff = screened.get("kd2_over_n")
    if screened_eff is None:
        screened_eff = derived
    verified = exp.get("verified_kd2_over_n")
    if verified is None and exp.get("verdict") == "passed":
        verified = derived
    return screened_eff, verified


def curve_from_summary(summary, *, bar=None, bar_source=None):
    """Best-so-far verified efficiency against cumulative trials, per family.

    Two series, because the failure this is for is the disagreement between
    them: a screen that inflates at low depth reads above the bar while the
    gate admits nothing near it. The verified series is best-so-far and
    therefore monotone; the screened series is each row's own reading at the
    depth it was taken, so a ladder settling downward shows as a descent
    rather than being hidden by a running maximum.

    Derived from committed rows. It measures nothing and runs nothing.
    """
    families, order = {}, []
    for exp in summary.get("experiments") or []:
        family = exp.get("family") or "other"
        if family not in families:
            families[family] = {
                "family": family,
                "points": [],
                "trials": 0,
                "best_verified": None,
                "trials_to_bar": None,
            }
            order.append(family)
        f = families[family]
        screened_eff, verified = _row_efficiency(exp)
        f["trials"] += int((exp.get("screened") or {}).get("trials") or 0)
        if verified is not None:
            f["best_verified"] = verified if f["best_verified"] is None else max(f["best_verified"], verified)
        if (
            bar is not None
            and f["trials_to_bar"] is None
            and f["best_verified"] is not None
            and f["best_verified"] >= bar
        ):
            f["trials_to_bar"] = f["trials"]
        f["points"].append(
            {
                "trials_cumulative": f["trials"],
                "screened_kd2_over_n": screened_eff,
                "verified_best_kd2_over_n": f["best_verified"],
                "verdict": exp.get("verdict"),
            }
        )

    out = []
    for family in order:
        f = families[family]
        out.append(
            {
                "family": family,
                "points": f["points"],
                "trials_spent": f["trials"],
                "best_verified_kd2_over_n": f["best_verified"],
                "trials_to_bar": f["trials_to_bar"],
                "reached_bar": f["trials_to_bar"] is not None,
            }
        )

    best = [f["best_verified_kd2_over_n"] for f in out if f["best_verified_kd2_over_n"] is not None]
    reached = [f["trials_to_bar"] for f in out if f["trials_to_bar"] is not None]
    screened_over_bar = bar is not None and any(
        p["screened_kd2_over_n"] is not None and p["screened_kd2_over_n"] >= bar for f in out for p in f["points"]
    )
    return {
        "curve_version": CURVE_VERSION,
        "campaign_id": summary.get("campaign_id"),
        "bar": {"kd2_over_n": bar, "source": bar_source},
        "families": out,
        "headline": {
            "best_verified_kd2_over_n": max(best) if best else None,
            "trials_spent": sum(f["trials_spent"] for f in out),
            "trials_to_bar": min(reached) if reached else None,
            "reached_bar": bool(reached),
            # The 2026-09-20 shape: the screen read above the bar and the
            # gate never did. Distinguishes a ladder that collapsed from one
            # that never climbed.
            "screened_reached_bar_but_gate_did_not": bool(screened_over_bar and not reached),
        },
    }


def write_curve(curve, path):
    """Write a campaign curve, creating its directory."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(curve, f, indent=2, sort_keys=True)
        f.write("\n")
    return path


def write_summary(summary, path, *, validate=True):
    """Write a campaign summary, creating its directory.

    Validated on the way out by default, so a reporting bug surfaces where
    the summary is produced rather than when a later session tries to read
    the registry. ``validate=False`` exists for a deliberately partial
    document under test.
    """
    if validate:
        validate_summary(summary)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        # One-space indent: these files are committed, so they stay small
        # but keep one value per line for review diffs and merge conflicts.
        # sort_keys keeps diffs stable.
        json.dump(summary, f, indent=1, sort_keys=True)
        f.write("\n")
    return path


def _json_default(obj):
    """Coerce the sweep's numpy values so a point table never loses a row.

    numpy scalars become their Python value, arrays become lists; anything
    else falls back to str, which is honest about being a rendering and
    keeps the write from dying on the row that mattered.
    """
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    return str(obj)


def write_points(path, rows, *, params=None):
    """Persist a sweep's full evaluated-point table as JSONL beside the journal.

    A two-pass campaign ranks the second pass over the first pass's points, so
    the full table has to outlive the first pass's process; writing only the
    top records forces pass two to copy the enumeration loop (seen in a
    layer-code campaign whose second pass duplicated ~40 lines to re-rank a
    different point set). The table lives under ``research/candidates/`` next
    to the journal: gitignored working output, never citable, but enough for
    the campaign's own passes to compose.

    The first line is a header ``{"record_type": "points", "count": N,
    "params": {...}}``; each following line is one evaluated point.
    ``params`` should carry whatever identifies the sweep (family, depth,
    seeds) so a later pass can tell which table it is reading. numpy scalars
    and arrays are coerced; non-serializable values are rendered with ``str``.
    """
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    rows = list(rows)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        header = {"record_type": "points", "count": len(rows)}
        if params is not None:
            header["params"] = params
        f.write(json.dumps(header, default=_json_default, sort_keys=True) + "\n")
        for row in rows:
            f.write(json.dumps(row, default=_json_default, sort_keys=True) + "\n")
    return path


def read_points(path):
    """Read back a table written by :func:`write_points`; returns (params, rows)."""
    params, rows = {}, []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if i == 0 and obj.get("record_type") == "points":
                params = obj.get("params") or {}
                continue
            rows.append(obj)
    return params, rows
