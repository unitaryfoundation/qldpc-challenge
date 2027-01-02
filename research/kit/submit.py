"""Package a CSS code (HX, HZ) into a schema-valid qldpc-challenge submission.

Given the two parity-check matrices and a little provenance, this:
  * recomputes n and k and asserts CSS commutation (the same facts the verifier
    checks), so a doc it returns will not fail those gates;
  * refuses a direct sum, a stabilizer group that splits into independent
    blocks on disjoint qubits, with the verifier's own block count
    (``prescreen.block_structure``), since the gate refuses one before any
    distance work (issue #3620);
  * extracts the lightest X- and Z-logical *witnesses* with ``surrogate`` and
    asserts each one passes the verifier's witness test (in ker of the opposite
    checks, outside the rowspace of its own checks, weight == claimed value);
  * fills an optional ``locality`` block (computing the true interaction radius
    as the max check diameter) when you pass per-qubit coordinates;
  * validates the whole document against ``schema/code.schema.json``.

``save_submission`` then runs the verifier's structural half on the document
(``prescreen.preflight``, issue #3616) and refuses to stage one the gate's
verify step would refuse; the document and the failed checks are kept under
``rejected/`` beside the path instead. Pass it ``spec=`` when the code came
out of a recipe (a screening spec with ``constructor`` and ``params``): the
spec is kept as ``<stem>.recipe.json`` beside the candidate, and
``promote.py`` turns it into the ``repro/<slug>.json`` that ``qldpc
reproduce --construction`` re-derives the entry from (issue #2955).

The result is a dict you can write to ``codes/your-code.json`` and submit.

    from submit import make_submission, save_submission
    doc = make_submission(HX, HZ, name="...", construction="...",
                          authors=["@yourhandle"], model="Claude Opus 4.8")
    save_submission(doc, "codes/my-code.json")
    # then: uv run python verify/qldpc_verify.py codes/my-code.json
"""

import datetime
import json
import math
import os
import re
import sys

import numpy as np
from coordination import CandidateCollision, PreflightFailure, holds_same_candidate, is_staged, quarantine
from css import commutes, compute_k, in_rowspace, verify_css
from prescreen import block_structure, describe_structure
from prescreen import preflight as run_preflight
from surrogate import lightest_logical

_HERE = os.path.dirname(os.path.abspath(__file__))
_VERIFY = os.path.abspath(os.path.join(_HERE, "..", "..", "verify"))
if _VERIFY not in sys.path:
    sys.path.insert(0, _VERIFY)
import attribution  # noqa: E402
import check_codes_format  # noqa: E402

_SCHEMA_PATH = os.path.join(_HERE, "..", "..", "schema", "code.schema.json")


def _supports(H):
    return [sorted(int(j) for j in np.nonzero(row % 2)[0]) for row in H]


def _vec(support, n):
    v = np.zeros(n, dtype=np.int8)
    v[support] = 1
    return v


def _interaction_radius(checks, coordinates):
    """Return the max check diameter under the given 2D or 3D coordinates.

    The quantity the verifier recomputes for the locality tracks.
    """

    def diam(sup):
        pts = [coordinates[q] for q in sup]
        return max((math.dist(a, b) for a in pts for b in pts), default=0.0)

    return max((diam(s) for s in checks), default=0.0)


def validate(doc):
    """Return the list of schema violations in ``doc``; ``[]`` means valid.

    Raises ``RuntimeError`` when ``jsonschema`` cannot be imported, rather
    than returning ``[]``: the return value cannot tell "valid" from "not
    checked", and ``campaign.validate_summary`` already raises in the same
    case, so that is the kit's one convention (issue #3616). ``jsonschema``
    is a core dependency, so under ``uv run`` this does not fire.
    """
    try:
        import jsonschema
    except ImportError as e:
        raise RuntimeError(
            "jsonschema is required to validate a submission and is a core dependency; run under `uv run`"
        ) from e
    with open(_SCHEMA_PATH, encoding="utf-8") as f:
        schema = json.load(f)
    v = jsonschema.Draft202012Validator(schema)
    return [
        f"{'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}"
        for e in sorted(v.iter_errors(doc), key=lambda e: list(e.path))
    ]


_HANDLE = re.compile(r"^@[A-Za-z0-9-]+$")


def _handles(names):
    """Return ``names`` as schema-valid ``@handles``, dropping what cannot be one."""
    out = []
    for name in names or ():
        h = "@" + str(name).strip().lstrip("@")
        if _HANDLE.match(h) and h not in out:
            out.append(h)
    return out


# The kit's default family for a submission that declares none is the
# verifier's own inference (verify/family_rules.py, issue #7959). prescreen
# put verify/ on sys.path when it was imported above.
import family_rules  # noqa: E402

infer_family = family_rules.infer_family


def _screen_witness(witness):
    """Return ``{"side", "weight", "support", "trials", "tool"}`` for a screen witness, or None.

    Accepts the dict ``search.screen`` writes on a record and a
    ``surrogate.LogicalWitness``; a no-logical result (no side) is None.
    """
    if witness is None:
        return None
    if hasattr(witness, "side") and hasattr(witness, "support"):
        side, weight, support, trials, tool = witness.side, witness.weight, witness.support, None, None
    else:
        side, weight, support = witness.get("side"), witness.get("weight"), witness.get("support")
        trials, tool = witness.get("trials"), witness.get("tool")
    if side not in ("X", "Z") or not support:
        return None
    support = [int(q) for q in support]
    return {
        "side": side,
        "weight": int(weight if weight is not None else len(set(support))),
        "support": support,
        "trials": trials,
        "tool": tool,
    }


def make_submission(
    HX,
    HZ,
    *,
    name,
    construction,
    authors,
    family=None,
    references=None,
    notes=None,
    date=None,
    tracks=(),
    confidence="upper_bound",
    coordinates=None,
    layers=None,
    modules=None,
    trials=8000,
    seed=0,
    found_by=None,
    witnesses=None,
    witness_depth=None,
    witness=None,
    model=None,
    harness=None,
):
    """Build a submission dict for the CSS code (HX, HZ).

    Parameters
    ----------
    HX, HZ : int arrays (num_checks, n)
        The CSS parity checks. CSS commutation is asserted.
    name, construction : str
        Human-readable name and how the code was built (provenance).
    authors : list of str
        Your author handle(s).
    family : optional str
        The Layer-2 construction-family tag (e.g. "bivariate-bicycle"; see the
        schema enum / TRACKS.md). A filterable tag only -- it is never ranked,
        and the primary track membership (locality + weight class) is computed by
        the verifier from H and the layout, not declared here.
    confidence : {"upper_bound", "exact"}
        Distance confidence. ``distance_rand``-derived witnesses are honest
        upper bounds; mark ``"exact"`` only if you intend server certification.
    coordinates : optional list of [x, y] or [x, y, z], length n
        Per-qubit layout; enables the locality block, from which the verifier
        derives the 2d-local track membership.
    layers : optional int
        Physical layers for the locality block (e.g. 2 for a flip-chip bilayer).
    modules : optional list of int, length n
        One hardware-module id per qubit for the locality block (issue
        #5836); needs ``coordinates``. The verifier reports the cross-module
        checks and the ports per module from it and awards the ``modular``
        flag; the schema asks for version 0.3 or later when it is present.
    tracks : optional list of str
        DEPRECATED and ignored for ranking; retained only for backward
        compatibility. Track membership is computed by the verifier. Leave unset.
    trials, seed : int
        Budget/seed for the witness search. Both are recorded on each searched
        side's ``witness_provenance`` (issue #2779): ``found_at_samples`` and
        ``survived_samples`` are ``trials``, since the search runs its whole
        budget and keeps the lightest operator it saw, so nothing lighter was
        found in ``trials`` samples; ``seeds`` are the X and Z seeds.
    found_by : optional list of str
        ``@``-handles credited with the witnesses. Defaults to ``authors``,
        which is right when this call ran the search, as it does: the budget
        was spent under the caller's name. Pass it explicitly when the
        operators came from somewhere else. Credit lives on the witness and
        not in ``provenance.authors`` because refutation credit is per
        operator (issue #611), and ``verify/check_authorship.py`` reads it
        there. Handles that do not fit the schema's ``@name`` pattern are
        dropped; with none left the block is omitted rather than invented.
    witnesses : optional (wx, xwit, wz, zwit)
        Precomputed witnesses, to skip the NumPy search. The ``gf2_fast``
        backend finds lighter logicals than ``lightest_logical`` does at a
        comparable budget once ``n`` is a few hundred, so a caller screening
        with the accelerator already holds the data this would spend a long
        time rediscovering -- and the witness is the expensive artifact. They
        are re-checked here against the same two conditions the search
        validated them with (commutes with the opposite checks, outside the
        row space of its own), so a caller cannot hand in an operator the
        verifier will reject. This call searches neither side then, so neither
        gets a ``witness_provenance`` unless ``witness_depth`` states its depth
        (issue #18059).
    witness_depth : optional dict
        ``{"X": {"trials", "tool"}, "Z": {...}}``, only with ``witnesses``: the
        search behind each precomputed witness. State a side's ``trials`` only
        when that many samples found nothing lighter on that side; a two-sided
        pass that returned one word does not show that for the heavier side.
    witness : optional dict or ``surrogate.LogicalWitness``
        One side's lightest logical, as ``search.screen`` keeps it on each
        record (``{"side", "weight", "support"}``, with ``trials`` and
        ``backend`` when the screen recorded them). That side is taken as
        given and re-checked like ``witnesses``; only the other side is
        searched here, so a survivor the accelerator bounded at ``d`` is not
        re-staged above it by a shorter NumPy search (issue #7740). Its
        ``witness_provenance`` records the screen's trials and tool, and is
        left out when the dict carries no trials.
    model : optional str or list of str
        The model that produced the code, written to ``provenance.model``
        when given. A single name or a list (an ensemble of models). Name it
        to a version (``"Claude Opus 4.8"``): the verifier's
        ``model_version_specified`` refuses a name with no version, so a
        placeholder such as ``"unspecified"`` fails the gate. ``"human"``
        only for a code a person produced. Empty/whitespace values are
        dropped. Recognised aliases and known harness suffixes are
        canonicalised by :mod:`verify.attribution`; a suffix such as
        ``(Claude Code)`` is recorded in ``harness`` when ``harness`` is not
        given. A candidate staged under ``research/candidates/`` must carry
        a model (``save_submission`` refuses a missing value or ``"human"``,
        issues #451 and #7554).
    harness : optional str
        The agent harness or tooling that ran the model, written to
        ``provenance.harness``. Kept separate from ``model`` so the board's
        model attribution stays clean.

    Returns
    -------
    dict : a schema-valid submission. Witnesses are pre-checked against the
    verifier's own criteria, so the doc passes the trustless distance gate.
    """
    HX = np.asarray(HX, dtype=np.int8) % 2
    HZ = np.asarray(HZ, dtype=np.int8) % 2
    assert verify_css(HX, HZ), "CSS commutation H_X H_Z^T = 0 fails"
    structure = block_structure(HX, HZ)
    if not structure["connected"]:
        raise ValueError(
            "not one code: " + describe_structure(structure) + ". The gate "
            "refuses a direct sum (its tanner_connected and "
            "stabilizer_group_connected checks), so it is not packaged. Build "
            "each block as its own candidate, or filter the generator with "
            "prescreen.block_structure (issue #3620)"
        )
    n = HX.shape[1]
    k = compute_k(HX, HZ)

    screened = {}  # side -> (trials, tool) for a witness the screen found
    searched = set()  # sides this call searched
    if witnesses is not None:
        wx, xwit, wz, zwit = witnesses
        wx, wz = int(wx), int(wz)
        xwit = [int(q) for q in xwit]
        zwit = [int(q) for q in zwit]
        for side, said in (witness_depth or {}).items():
            screened[side] = (said.get("trials"), said.get("tool") or "unrecorded")
    elif witness_depth is not None:
        raise ValueError("witness_depth describes precomputed witnesses; pass it with witnesses=")
    else:
        known = _screen_witness(witness)
        if known is not None and known["side"] == "X":
            wx, xwit = known["weight"], known["support"]
        else:
            wx, xwit = lightest_logical(HX, HZ, trials=trials, seed=seed)
            searched.add("X")
        if known is not None and known["side"] == "Z":
            wz, zwit = known["weight"], known["support"]
        else:
            wz, zwit = lightest_logical(HZ, HX, trials=trials, seed=seed + 1)
            searched.add("Z")
        if known is not None:
            screened[known["side"]] = (known.get("trials"), known.get("tool"))
    if not xwit or not zwit:
        raise ValueError(f"no nontrivial logical found on some side (k={k}); is this a valid encoding code?")
    # Mirror the verifier's witness criteria so the doc is guaranteed to pass.
    xv, zv = _vec(xwit, n), _vec(zwit, n)
    assert wx == len(set(xwit)), "X witness weight mismatch"
    assert wz == len(set(zwit)), "Z witness weight mismatch"
    assert commutes(xv, HZ) and not in_rowspace(xv, HX), "X witness invalid"
    assert commutes(zv, HX) and not in_rowspace(zv, HZ), "Z witness invalid"
    dval = min(wx, wz)

    today = date or datetime.date.today().isoformat()
    handles = _handles(found_by if found_by is not None else authors)

    def _provenance(side, side_seed):
        # Record a depth only for a side this call searched, or for a witness
        # that came with its own trial count (issue #18059).
        if side in screened:
            spent, tool = screened[side]
            if not isinstance(spent, (int, np.integer)) or isinstance(spent, bool) or spent < 1:
                return None
            block = {
                "found_by": handles,
                "date": today,
                "found_at_samples": int(spent),
                "survived_samples": int(spent),
                "tool": tool or "research/kit/surrogate.lightest_logical",
            }
            # `seed` is this call's; it says nothing about a search made before it
            return block if witnesses is not None else {**block, "seeds": [int(side_seed)]}
        if side in searched:
            samples = int(trials)
            return {
                "found_by": handles,
                "date": today,
                "found_at_samples": samples,
                "survived_samples": samples,
                "tool": "research/kit/surrogate.lightest_logical",
                "seeds": [int(side_seed)],
            }
        return None

    prov_by_side = {}
    if handles:
        for side, side_seed in (("X", seed), ("Z", seed + 1)):
            wp = _provenance(side, side_seed)
            if wp is not None:
                prov_by_side[side] = wp

    doc = {
        # 0.2 is the version that introduced witness_provenance; the schema
        # refuses the block under 0.1 so the version stays meaningful.
        "schema_version": "0.2" if prov_by_side else "0.1",
        "name": name,
        "code_type": "CSS",
        "n": int(n),
        "k": int(k),
        "checks": {"X": _supports(HX), "Z": _supports(HZ)},
        "distance": {
            "d": int(dval),
            "X": {"value": int(wx), "confidence": confidence, "witness": xwit},
            "Z": {"value": int(wz), "confidence": confidence, "witness": zwit},
        },
        "provenance": {
            "authors": list(authors),
            "construction": construction,
            "references": list(references) if references else [],
            "date": today,
            "notes": notes or "",
        },
    }
    for side, wp in prov_by_side.items():
        doc["distance"][side]["witness_provenance"] = wp
    if model is not None:
        canonical = attribution.canonical_model(model)
        if canonical:
            doc["provenance"]["model"] = canonical
        hint = attribution.model_harness_hint(model)
        chosen_harness = str(harness).strip() if harness is not None else ""
        if chosen_harness:
            doc["provenance"]["harness"] = chosen_harness
        elif hint:
            doc["provenance"]["harness"] = hint
    elif harness is not None and str(harness).strip():
        doc["provenance"]["harness"] = str(harness).strip()
    if family is None or family == "other":
        inferred = infer_family(construction)
        if inferred is not None:
            family = inferred
    # The gate refuses a new entry with no family (issue #7959); a construction
    # that names none is filed under `other`, which is a tag, not a gap.
    doc["family"] = family or "other"  # Layer-2 tag (filterable, never ranked)
    if tracks:
        doc["tracks"] = list(tracks)  # deprecated; only if explicitly passed
    if coordinates is not None:
        coords = [[float(v) for v in row] for row in coordinates]
        assert len(coords) == n, f"need {n} coordinates, got {len(coords)}"
        assert all(len(row) in (2, 3) for row in coords), "coordinates must be [x, y] or [x, y, z]"
        radius = _interaction_radius(doc["checks"]["X"] + doc["checks"]["Z"], coords)
        doc["locality"] = {"coordinates": coords, "interaction_radius": radius}
        if layers is not None:
            doc["locality"]["layers"] = int(layers)
        if modules is not None:
            mods = [int(m) for m in modules]
            assert len(mods) == n, f"need {n} module ids, got {len(mods)}"
            assert min(mods) >= 0, "module ids are non-negative integers"
            doc["locality"]["modules"] = mods
            if doc["schema_version"] in ("0.1", "0.2"):
                doc["schema_version"] = "0.3"
    elif modules is not None:
        raise ValueError("modules need coordinates: a module assignment is part of a layout")
    return doc


def save_submission(doc, path, *, on_collision="error", preflight=True, spec=None):
    """Write ``doc`` to ``path`` as pretty JSON, after the verifier's structural half.

    Returns the list of schema violations (empty on success).

    ``spec`` is the screening spec the code was built from, when there is
    one. It is kept beside the candidate as ``<stem>.recipe.json``
    (:func:`write_recipe`) so that ``promote.py`` can emit the reproduction
    manifest for the committed entry; the issue #2955 record is that an
    agent-found entry otherwise lands ``not_reproducible`` by omission. The
    document is written first, since the witness in it is the expensive
    part, and a spec that is not a JSON object raises ``TypeError`` after
    that write.

    Before writing, a present ``provenance.model`` is canonicalized and a
    known harness suffix such as ``(Claude Code)`` is moved to
    ``provenance.harness``; a candidate under ``research/candidates/`` must
    carry a model (the model that ran the search) and may not claim ``human``
    (issues #451, #7554).

    With ``preflight`` (the default) the document is first run through
    ``prescreen.preflight``, which is ``qldpc_verify.verify(doc,
    refute=False)``: the checks the gate makes before its random distance
    search, decided by the same function. A document that fails any of them
    is not written to ``path``. It is kept, with the report, under
    ``rejected/`` beside ``path`` (``coordination.quarantine``), and
    :class:`coordination.PreflightFailure` is raised naming the failed
    checks in the verifier's words and which kind of fix there is: a
    ``construction`` or ``weight`` failure is the code's and no edit fixes
    it, the rest are the document's and the code may be fine. Of 355 gate
    runs staged in the ten days before issue #3616, 41 were refused on these
    checks, most after the search had been spent. ``preflight=False``
    writes the document regardless.

    A found low-weight logical is the most expensive data this kit produces, so
    this refuses by default to write over a *different* candidate already at
    ``path``. Several sessions now stage into ``research/candidates/`` at once
    and the flat ``<n>-<k>-<d>.json`` convention gives two of them that find the
    same parameters the same filename; before this the second write simply
    deleted the first one's witness. Re-writing the same candidate is not a
    collision and still succeeds, so re-running a search is unaffected.

    ``on_collision`` is ``"error"`` (raise
    :class:`coordination.CandidateCollision`) or ``"overwrite"`` (the old
    behavior, for a caller that means to replace the file). To keep both
    candidates instead, stage under ``coordination.staging_dir()`` or pass the
    path through ``coordination.unique_path(path, doc)`` first.
    """
    if on_collision not in ("error", "overwrite"):
        raise ValueError(f"on_collision: unknown mode {on_collision!r}; use 'error' or 'overwrite'")
    # A submission is one file, codes/<slug>.json. A directory or a nested path
    # is a packaging mistake (issue #3810 / PR 6849) and must never be written.
    if os.path.isdir(path):
        raise ValueError(f"{path} is a directory; a code submission must be a single file codes/<slug>.json")
    if not str(path).endswith(".json"):
        raise ValueError(f"{path} must end in .json; a code submission is a single file codes/<slug>.json")
    prov = doc.get("provenance") if isinstance(doc, dict) else None
    if isinstance(prov, dict) and prov.get("model"):
        raw_model = prov["model"]
        canonical = attribution.canonical_model(raw_model)
        if canonical:
            prov["model"] = canonical
        hint = attribution.model_harness_hint(raw_model)
        if hint and not str(prov.get("harness") or "").strip():
            prov["harness"] = hint
    if on_collision == "error" and os.path.exists(path) and not holds_same_candidate(path, doc):
        raise CandidateCollision(
            f"{path} already holds a different candidate. Overwriting it would "
            "destroy a witness no one can recompute cheaply. Stage under "
            "coordination.staging_dir(), or pass "
            "coordination.unique_path(path, doc), or pass "
            "on_collision='overwrite' if replacing it is what you mean."
        )
    if preflight:
        result = run_preflight(doc, staged=is_staged(path))
        if not result["ok"]:
            raise PreflightFailure(result, quarantine(path, doc, result), path=path)
    errs = validate(doc)
    # The form the board keeps and verify/check_codes_format.py enforces.
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(check_codes_format.canonical(doc))
    if spec is not None:
        write_recipe(doc, path, spec)
    return errs


if __name__ == "__main__":
    print("submit.py is a library; see research/test_smoke.py for end-to-end usage.", file=sys.stderr)


# -- reproduction manifests for `qldpc reproduce` (#2955, item 3) --------------

REPRO_MANIFEST_VERSION = "1"
RECIPE_SUFFIX = ".recipe.json"
RECIPE_VERSION = "1"


def recipe_path(path):
    """``<stem>.recipe.json`` beside the candidate at ``path``: where its spec is kept.

    Two extensions deep and without a ``checks`` field, like ``.verdict.json``
    and ``.preflight.json``, so a ``*.json`` glob for candidates skips it.
    """
    base = path[: -len(".json")] if path.endswith(".json") else path
    return base + RECIPE_SUFFIX


def write_recipe(doc, path, spec):
    """Keep ``spec`` beside the candidate at ``path``; return the sidecar's path.

    The spec rather than a manifest: a manifest binds the committed
    document's hash, and the document ``promote.py`` commits is not the
    staged one (it rewrites authors, date, and notes), so the manifest is
    emitted there, from this spec and the final document. ``reproducible``
    records whether the spec carries a ``{constructor, params}`` recipe that
    ``rebuild.py`` can run; a spec without one is kept all the same, and the
    manifest will then say ``not_reproducible``.
    """
    if not isinstance(spec, dict):
        raise TypeError(
            f"spec must be a JSON object (the screening spec the code was built from), not {type(spec).__name__}"
        )
    rec = {
        "recipe_version": RECIPE_VERSION,
        "slug": f"{doc.get('n')}-{doc.get('k')}-{(doc.get('distance') or {}).get('d')}",
        "candidate": os.path.basename(path),
        "reproducible": recipe_from_spec(spec) is not None,
        "spec": spec,
    }
    out = recipe_path(path)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    return out


def read_recipe(path):
    """Return the spec kept beside the candidate at ``path``, or None.

    None for a missing, unreadable, or malformed sidecar, so a caller that
    finds no recipe does not mistake that for one that says
    ``not_reproducible``.
    """
    try:
        with open(recipe_path(path), encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or not isinstance(rec.get("spec"), dict):
        return None
    return rec["spec"]


def recipe_from_spec(spec):
    """The `{constructor, params}` recipe inside a screening spec, or None."""
    if not isinstance(spec, dict):
        return None
    c, p = spec.get("constructor"), spec.get("params")
    if not isinstance(c, str) or "." not in c or not isinstance(p, dict):
        return None
    return {"constructor": c, "params": p}


def external_source(spec):
    """Return the ``{repo, commit}`` pin a spec records for code outside this repository, or None.

    A spec whose constructor lives elsewhere (a planner in another repository,
    a solver) names it under ``source``; the manifest then says the
    construction is not replayable by the kit and says by what it was built.
    """
    src = (spec or {}).get("source") if isinstance(spec, dict) else None
    if not isinstance(src, dict):
        return None
    repo, commit = src.get("repo"), src.get("commit")
    if not isinstance(repo, str) or not repo or not isinstance(commit, str):
        return None
    if not re.fullmatch(r"[0-9a-f]{7,64}", commit):
        return None
    return {"repo": repo, "commit": commit}


def construction_stage(spec, *, budget_seconds=300):
    """Return the manifest's construction stage for a spec.

    ``applicable`` with the rebuild.py arguments when the spec carries a
    ``{constructor, params}`` recipe the kit can replay; otherwise
    ``not_reproducible`` with the reason: the external source the spec pins,
    or the absence of a recipe. Whether a named constructor actually resolves
    under research/kit is promote.py's refusal (issue #7443); this writes
    what the spec says.
    """
    recipe = recipe_from_spec(spec)
    pin = external_source(spec)
    if recipe and pin is None:
        return {
            "status": "applicable",
            "script": "research/kit/rebuild.py",
            "args": [
                "--constructor",
                recipe["constructor"],
                "--params",
                json.dumps(recipe["params"], separators=(",", ":")),
            ],
            "budget_seconds": int(budget_seconds),
        }
    if pin is not None:
        what = f"{recipe['constructor']} of " if recipe else ""
        return {
            "status": "not_reproducible",
            "reason": f"built by {what}{pin['repo']} @ {pin['commit']}, which the kit has no replay for; "
            "the pin is the reproduction",
        }
    return {
        "status": "not_reproducible",
        "reason": "the spec recorded for this entry carries no {constructor, params} recipe the kit can replay",
    }


def write_repro_manifest(doc, slug, spec, *, repro_dir, artifact_path=None, budget_seconds=300, notes=""):
    """Write <repro_dir>/<slug>.json. Construction stage runs rebuild.py with
    the recipe from spec, or is declared not_reproducible; other stages follow
    what the entry carries. Returns the path.
    """
    import hashlib

    construction = construction_stage(spec, budget_seconds=budget_seconds)
    circ = doc.get("circuit") or {}
    stages = {
        "verify": {"status": "applicable"},
        "construction": construction,
        "certify": {"status": "applicable", "tlim_seconds": 600}
        if doc.get("n", 10**9) <= 144
        else {"status": "not_applicable", "reason": "above the certifier's demonstrated range"},
        "circuits": {"status": "applicable"}
        if circ.get("d_circ")
        else {"status": "not_applicable", "reason": "the entry has no circuit block"},
        "ler": {"status": "applicable", "tolerance": "ci95"}
        if circ.get("ler")
        else {"status": "not_applicable", "reason": "the entry has no measured rate"},
    }
    manifest = {
        "manifest_version": REPRO_MANIFEST_VERSION,
        "slug": slug,
        "stages": stages,
        "environment": {"extras": ["research"]},
        "notes": notes
        or (
            "Emitted by research/kit/submit.write_repro_manifest from the "
            "screening spec; the construction stage replays the recipe with "
            "research/kit/rebuild.py and compares fingerprints."
        ),
    }
    if spec is not None:
        extra = (
            {k: v for k, v in spec.items() if k not in ("constructor", "params")} if isinstance(spec, dict) else None
        )
        if extra:
            manifest["spec_context"] = extra
    if artifact_path and os.path.exists(artifact_path):
        with open(artifact_path, "rb") as f:
            manifest["artifact_sha256"] = hashlib.sha256(f.read()).hexdigest()
    os.makedirs(repro_dir, exist_ok=True)
    out = os.path.join(repro_dir, f"{slug}.json")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    return out
