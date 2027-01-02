"""``submit-batch``: the bulk path, one ``submit`` per candidate."""

import argparse
import glob
import json
import os
import sys
import tempfile
import time

import frontier
import gf2
import numpy as np

from . import assemble, common, submit

# submit-batch (issue #7449): the bulk path as one command. Each candidate is
# run through `submit` with the shared flags (the argument list is parsed by
# the real parser, so the defaults are submit's). The batch gates every
# survivor before it opens any PR, so the frontier it files is decided on the
# gated parameters of the whole batch (issue #7564): a d = 1 placeholder, a
# candidate another candidate of the batch dominates in its cell, and a second
# code at the same (n, k, d, w) in the same cell are dropped first, and a
# candidate whose declared distance the board already dominates is refused
# before its search is spent. Only then does `open_pr` file what is left. A
# dropped or refused candidate costs nothing beyond its own search; an
# --open-pr failure stops the batch, because the files it wrote are then in
# the working tree unfiled and the next PR must not carry them.


BATCH_DROPPED = ("duplicate", "parameter-tie", "placeholder", "dominated")
BATCH_OK = ("filed", "written", "dry-run") + BATCH_DROPPED
_BATCH_REFUSAL_STAGES = ("verify", "frontier", "peer-audit", "revision", "structure", "family")
_BATCH_SUBMIT_KEYS = (
    "stage",
    "slug",
    "n",
    "k",
    "d",
    "code_type",
    "score",
    "earned_distance",
    "code_path",
    "note_path",
    "note_reconciled",
    "slug_reconciled",
    "note_stub",
    "circuits_dir",
    "body_file",
    "title",
    "branch",
    "novelty",
    "dedup",
    "revision",
    "next_steps",
    "would_write",
    "would_refuse",
)


def _batch_paths(items, skipped=None):
    """Expand files, directories, and globs into candidate paths, in the order given, without repeats.

    A sidecar the kit writes beside a candidate (:data:`SIDECAR_SUFFIXES`) is
    not a candidate, whether a directory, a glob, or the argument list named
    it, and is left out; with ``skipped`` a list, each one left out is
    appended to it as ``{"path", "reason"}`` so the record says so (issue #7557).
    """
    out = []
    for item in items:
        hits = sorted(glob.glob(item)) if any(ch in item for ch in "*?[") else [item]
        for hit in hits:
            if os.path.isdir(hit):
                out += [os.path.join(hit, name) for name in sorted(os.listdir(hit)) if name.endswith((".json", ".npz"))]
            else:
                out.append(hit)
    seen, uniq = set(), []
    for path in out:
        key = os.path.abspath(path)
        if key in seen:
            continue
        seen.add(key)
        suffix = next((s for s in common.SIDECAR_SUFFIXES if os.path.basename(path).endswith(s)), None)
        if suffix is not None:
            if skipped is not None:
                skipped.append({"path": path, "reason": f"a {suffix} sidecar, not a candidate"})
            continue
        uniq.append(path)
    return uniq


# What a manifest entry may set for its own candidate (issue #7571): the
# submit flags that describe one code rather than the run. Anything the batch
# shares (authors, trials, --open-pr, --base-ref) stays a command-line flag.
MANIFEST_KEYS = (
    "note_file",
    "slug",
    "name",
    "notes",
    "construction",
    "derived_from",
    "family",
    "model",
    "harness",
    "peer_audit",
    "pr_title",
    "layers",
    "budget",
)
_MANIFEST_FILE_KEYS = ("note_file", "peer_audit")  # resolved against the manifest's own directory


def _budget_error(budget):
    """Return why ``budget`` is not a provenance.search_budget the schema accepts, or ``""``.

    The keys are the ones --budget-json takes and the types are the schema's own
    (``schema/code.schema.json``), so a batch refuses a bad budget before any
    search rather than at the write of each candidate. The numbers stay
    self-reported: only their shape is checked.
    """
    if not isinstance(budget, dict):
        return f"must be a JSON object with any of {', '.join(assemble.BUDGET_KEYS)}"
    unknown = sorted(set(budget) - set(assemble.BUDGET_KEYS))
    if unknown:
        return f"has unknown key(s) {unknown}; allowed: {', '.join(assemble.BUDGET_KEYS)}"
    import jsonschema

    with open(os.path.join(common._ROOT, "schema", "code.schema.json"), encoding="utf-8") as f:
        sub = json.load(f)["properties"]["provenance"]["properties"]["search_budget"]
    errors = sorted(jsonschema.Draft202012Validator(sub).iter_errors(budget), key=lambda e: list(e.path))
    if errors:
        where = ".".join(str(p) for p in errors[0].path)
        return f"{where or 'the object'}: {errors[0].message}"
    return ""


def _batch_budget(args):
    """Return the search budget one candidate's entry records: the shared flags, its manifest ``budget`` on top."""
    return {**assemble.search_budget_from_args(args), **(getattr(args, "budget", None) or {})}


def _batch_manifest(path):
    """Read a candidate manifest; return ``[(candidate path, metadata), ...]`` in its order.

    The manifest is a JSON list, or an object ``{"defaults": {...},
    "candidates": [...]}``. Each entry is a candidate path, or an object with
    ``path`` and any of :data:`MANIFEST_KEYS`; ``defaults`` applies to every
    entry that does not set the key itself. A relative path (the candidate's,
    ``note_file``, ``peer_audit``) is taken against the manifest's directory,
    so a manifest staged beside its candidates works from any directory.
    Raises SystemExit, a usage error, on any shape the batch could misread.
    """
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except OSError as e:
        raise SystemExit(f"--manifest {path}: {e.strerror or e}")
    except json.JSONDecodeError as e:
        raise SystemExit(f"--manifest {path}: not valid JSON ({e})")
    if isinstance(doc, dict):
        unknown = sorted(set(doc) - {"defaults", "candidates"})
        if unknown or not isinstance(doc.get("candidates"), list):
            raise SystemExit(
                f"--manifest {path}: an object manifest carries 'candidates' (a list) and optionally 'defaults'"
                + (f"; unknown key(s) {unknown}" if unknown else "")
            )
        defaults, entries = doc.get("defaults") or {}, doc["candidates"]
    elif isinstance(doc, list):
        defaults, entries = {}, doc
    else:
        raise SystemExit(f"--manifest {path}: expected a JSON list of candidates or an object with 'candidates'")
    if not isinstance(defaults, dict):
        raise SystemExit(f"--manifest {path}: 'defaults' must be an object")
    base = os.path.dirname(os.path.abspath(path))

    def check(meta, where):
        bad = sorted(set(meta) - set(MANIFEST_KEYS))
        if bad:
            raise SystemExit(
                f"--manifest {path}: {where} sets {bad}, which a manifest entry cannot; "
                f"allowed: {', '.join(MANIFEST_KEYS)}"
            )
        out_meta = {}
        for key, value in meta.items():
            if key == "budget":
                why = _budget_error(value)
                if why:
                    raise SystemExit(f"--manifest {path}: {where} budget {why}")
                out_meta[key] = dict(value)
                continue
            if key == "layers":
                if isinstance(value, bool) or not isinstance(value, (int, str)):
                    raise SystemExit(
                        f"--manifest {path}: {where} layers must be an integer, got {type(value).__name__}"
                    )
                try:
                    layers = int(value)
                except ValueError:
                    raise SystemExit(f"--manifest {path}: {where} layers must be an integer, got {value!r}") from None
                if layers < 1:
                    raise SystemExit(f"--manifest {path}: {where} layers must be at least 1, got {layers}")
                out_meta[key] = layers
                continue
            if not isinstance(value, str):
                raise SystemExit(f"--manifest {path}: {where} {key} must be a string, got {type(value).__name__}")
            out_meta[key] = os.path.join(base, value) if key in _MANIFEST_FILE_KEYS and value else value
        return out_meta

    defaults = check(defaults, "defaults")
    out = []
    for i, item in enumerate(entries):
        entry = {"path": item} if isinstance(item, str) else item
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not entry["path"]:
            raise SystemExit(f"--manifest {path}: candidates[{i}] must be a path or an object with a 'path'")
        meta = check({k: v for k, v in entry.items() if k != "path"}, f"candidates[{i}] ({entry['path']})")
        merged = {**defaults, **meta}
        if "budget" in defaults and "budget" in meta:  # an entry's budget overrides the defaults' key by key
            merged["budget"] = {**defaults["budget"], **meta["budget"]}
        out.append((os.path.join(base, entry["path"]), merged))
    if not out:
        raise SystemExit(f"--manifest {path}: lists no candidates")
    return out


def _batch_args_for(args, path):
    """Return the batch's flags as one candidate sees them: the shared flags with its manifest entry on top."""
    meta = (getattr(args, "manifest_meta", None) or {}).get(os.path.abspath(path))
    if not meta:
        return args
    merged = argparse.Namespace(**vars(args))
    for key, value in meta.items():
        setattr(merged, key, value)
    return merged


def _batch_identity(HX, HZ, draft):
    """Return the fingerprint and WL-signature sets the gate recognizes a candidate by.

    A CSS candidate gets the oracle's matrix identity. A stabilizer draft gets
    the identity of its packaged document when it passes the structural
    checks, and otherwise its symplectic fingerprint alone (the WL signature
    is a CSS object), so a draft the batch will rebuild is still deduplicated.
    """
    import dedup_oracle

    if isinstance(draft, dict) and draft.get("code_type") == "stabilizer":
        ident, _fails = dedup_oracle.identity_doc(draft)
        if ident is not None:
            return ident
        import hashlib

        S = np.concatenate([np.asarray(HX, dtype=np.int8) % 2, np.asarray(HZ, dtype=np.int8) % 2], axis=1)
        fp = hashlib.sha256(gf2.rref(S)[0].tobytes()).hexdigest()[:16]
        return {
            "n": int(S.shape[1] // 2),
            "fingerprint": fp,
            "signature": None,
            "fingerprints": {fp},
            "signatures": set(),
        }
    return dedup_oracle.identity_matrices(HX, HZ)


def _batch_claim(HX, HZ, coords, draft):
    """Return what a candidate declares about itself, as a board-shaped row.

    ``n`` and the check weight come from the matrices and ``k`` from their
    ranks, so a wrong declared ``k`` cannot put a wrong row in front of the
    frontier rule. ``d`` is the draft's declared distance, an upper bound the
    gate can only lower, or None for bare matrices. The locality class is
    ``unrestricted`` when no coordinates came with the candidate (the verifier
    lays out only a candidate that brings some) and None otherwise, since the
    class is then the verifier's to decide.
    """
    HX = np.asarray(HX, dtype=np.int8) % 2
    HZ = np.asarray(HZ, dtype=np.int8) % 2
    stabilizer = isinstance(draft, dict) and draft.get("code_type") == "stabilizer"
    n = int(HX.shape[1])
    if stabilizer:
        k = n - gf2.rank(np.concatenate([HX, HZ], axis=1))
        w = int(max(((HX[i] | HZ[i]).sum() for i in range(HX.shape[0])), default=0))
    else:
        k = n - gf2.rank(HX) - gf2.rank(HZ)
        w = int(max((row.sum() for row in np.vstack([HX, HZ])), default=0))
    d = (draft.get("distance") or {}).get("d") if isinstance(draft, dict) else None
    d = int(d) if isinstance(d, (int, float)) and not isinstance(d, bool) else None
    return {
        "n": n,
        "k": int(k),
        "d": d,
        "w": w,
        "code_type": "stabilizer" if stabilizer else "CSS",
        "weight_class": frontier.weight_class(w),
        "locality_class": "unrestricted" if coords is None else None,
    }


def _batch_prescreen(row, claim, args, board, live=None):
    """Settle a candidate on its declared parameters when the gate could only agree.

    Returns True when the row got its status here. A declared distance below
    2 is a placeholder: the gate can only lower a distance, so the code
    cannot end up one the board ranks. A declared point an entry in the
    candidate's cell dominates is refused as ``submit`` would refuse the
    gated code, because n, k, and w are the matrices' own and a lower earned
    d only widens the dominance; there is no opt-in for dominated codes. A candidate
    whose cell is not yet known (one that brings coordinates) waits for the
    verifier's layout (issue #7564). ``live`` is main's board as it is now
    (``submit.live_board``), asked when this checkout's board has no objection.
    """
    d = claim["d"]
    if d is None:
        return False
    if d < 2:
        row.update(
            status="placeholder",
            detail=f"declared distance {d}: a d = 1 placeholder is not a code the board ranks, "
            "and the gate can only lower a distance",
        )
        return True
    if claim["locality_class"] is None or claim["k"] < 1 or not board:
        return False
    doms, held = frontier.dominators(claim, board), frontier.ties(claim, board)
    pieces = () if doms or held else frontier.side_by_side(claim, board, common._ROOT)
    problems = frontier.blockers(doms, not doms, held, pieces)
    if problems and args.circuit and frontier.circuit_exemption(claim, board, d, pieces=pieces)[0]:
        return False  # submit decides it once the circuits exist
    if not problems:
        named = {**claim, "slug": f"{claim['n']}-{claim['k']}-{d}"}
        problems = submit.live_problems(named, live, may_have_circuits=args.circuit)
    if not problems:
        return False
    hint = "a dominated code, or one at an occupied point, is refused; there is no opt-in"
    row.update(
        status="refused",
        error={
            "stage": "frontier",
            "message": "; ".join(problems)
            + f" (decided at the declared distance {d}, an upper bound the gate can only lower; no search was spent)",
            "hint": hint,
        },
        novelty={
            "board_advancing": not doms,
            "dominated_by": list(doms),
            "ties": list(held),
            "side_by_side": [p["slug"] for p in pieces],
            "decided_at": "declared distance",
        },
    )
    return True


def _batch_entry(row):
    """Return a gated candidate as the row `research/kit/frontier.py` compares: its point and its cell."""
    wc, lc = row.get("cell") or (frontier.weight_class(row["w"]), "unrestricted")
    return {
        "slug": row.get("slug"),
        "n": row["n"],
        "k": row["k"],
        "d": row["d"],
        "w": row["w"],
        "code_type": row.get("code_type", "CSS"),
        "weight_class": wc,
        "locality_class": lc,
    }


def _batch_point(row):
    """Return the frontier point a gated candidate occupies: (n, k, d, w), its board, and its locality class.

    Two codes at the same point in the same cell make one frontier claim, so
    the batch files one of them. The weight class is a function of w and the
    board is the code type, so the locality class is what the cell adds: a
    laid-out code at the parameters of an unrestricted one is a record in a
    tighter cell, not a tie (issue #7564).
    """
    return (row["n"], row["k"], row["d"], row["w"], row.get("code_type", "CSS"), (row.get("cell") or [None, None])[1])


def _batch_index(args):
    """Return the board (and with --against-open-prs the open pull requests) as the dedup oracle indexes them."""
    import dedup_oracle

    return dedup_oracle.combined_index(
        include_board=True, include_open_prs=bool(args.against_open_prs), open_pr_limit=args.open_pr_limit
    )


def _batch_submit_argv(args, path, slug=None):
    """Return the `submit` argument list for one candidate of the batch, its manifest entry applied.

    ``slug`` pins this candidate's file name (phase C of ``--jobs`` does, so a
    parallel write never races for a name and the names come out in batch
    order, as a serial batch's would); ``None`` leaves ``submit``'s own
    ``--slug`` and ``--auto-slug`` in charge.
    """
    args = _batch_args_for(args, path)
    if slug is not None:
        args = argparse.Namespace(**vars(args))
        args.slug = slug
    argv = [
        "submit",
        path,
        "--out",
        args.out,
        "--trials",
        str(args.trials),
        "--fast-trials",
        str(args.fast_trials),
        "--seed",
        str(args.seed),
        "--json",
    ]
    if getattr(args, "authors", None):
        argv[2:2] = ["--authors", *args.authors]
    argv.append("--circuit" if args.circuit else "--no-circuit")
    if args.dry_run:
        argv.append("--dry-run")
    if args.base_ref:
        argv += ["--base-ref", args.base_ref]
    for flag in (
        "anonymous",
        "allow_implausible_distance",
        "force",
        "no_trivial_cert",
        "no_deep",
        "no_structural",
        "quick",
    ):
        if getattr(args, flag, False):
            argv.append("--" + flag.replace("_", "-"))
    # A batch is the machine path: a distinct code at a taken (n, k, d) takes the
    # next suffix (issue #7698), and a candidate with no written note ships a
    # generated one, if the search budget gives it something to say (issue #19522). --no-auto-slug and
    # --no-stub-note restore submit's own behavior.
    if not getattr(args, "no_auto_slug", False) and not getattr(args, "slug", ""):
        argv.append("--auto-slug")
    if not getattr(args, "no_stub_note", False):
        argv.append("--stub-note")
    if getattr(args, "min_fast_trials", None) is not None:
        argv += ["--min-fast-trials", str(args.min_fast_trials)]
    if getattr(args, "layers", None) is not None:
        argv += ["--layers", str(args.layers)]
    for flag in (
        "model",
        "harness",
        "construction",
        "derived_from",
        "family",
        "slug",
        "name",
        "notes",
        "peer_audit",
        "pr_title",
    ):
        value = getattr(args, flag, "")
        if isinstance(value, (list, tuple)):
            value = ", ".join(str(v) for v in value)
        if value:
            argv += ["--" + flag.replace("_", "-"), str(value)]
    budget = _batch_budget(args)
    if budget:  # one inline object, so the shared flags and the manifest's budget reach submit as one record
        argv += ["--budget-json", json.dumps(budget, sort_keys=True)]
    note = _batch_note(args, path)
    if note:
        argv += ["--note-file", note]
    return argv


def _batch_note(args, path):
    """Return the note a candidate ships: its manifest's, the one --note-dir holds for it, or ""."""
    if getattr(args, "note_file", ""):
        return args.note_file
    if getattr(args, "note_dir", ""):
        note = os.path.join(args.note_dir, os.path.splitext(os.path.basename(path))[0] + ".md")
        if os.path.exists(note):
            return note
    return ""


def _batch_weight(record):
    """Return the check weight of the code a submit run produced, from its document or its written file."""
    doc = record.get("doc")
    if doc is None and record.get("code_path"):
        try:
            with open(record["code_path"], encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            return None
    if not isinstance(doc, dict):
        return None
    checks = doc.get("checks") or {}
    if doc.get("code_type") == "stabilizer":
        weights = [len(set(g.get("X", [])) | set(g.get("Z", []))) for g in checks.get("S", [])]
    else:
        weights = [len(r) for r in list(checks.get("X", [])) + list(checks.get("Z", []))]
    return max(weights) if weights else None


def _batch_discard(record):
    """Remove what a submit run wrote for a candidate the batch then dropped."""
    import shutil

    removed = []
    for key in ("code_path", "note_path", "cert_path"):
        path = record.get(key)
        if path and os.path.isfile(path):
            os.remove(path)
            removed.append(path)
    circuits = record.get("circuits_dir")
    if circuits and os.path.isdir(circuits):
        shutil.rmtree(circuits)
        removed.append(circuits)
    return removed


def _batch_run_submit(args, row):
    """Run `submit` for one candidate; return (exit code, its result record)."""
    return _batch_run_submit_argv(_batch_submit_argv(args, row["path"]))


# submit-batch --jobs N (N > 1): the three phases.
#
#   A. gate every live candidate as `submit --dry-run` in a pool of worker
#      processes, which writes nothing, so workers cannot race on a slug. The
#      dry run is a full search (RIS + accelerator) and its document carries
#      the witness ladder;
#   B. the batch's own frontier rules, unchanged, on the gated parameters;
#   C. write the survivors from their gated documents, in a pool of worker
#      processes. Each write reuses the gating pass's witness ladder with
#      --no-deep, so it runs no accelerator pass of its own: the accelerator
#      runs once per candidate, in phase A, not twice. The file slugs are
#      pinned in the order given before the pool starts, so the names are the
#      ones a serial batch would take and two workers never race for one.
#
# A write whose (n, k, d, w) differs from its gating run is discarded as an
# error: the frontier decision of phase B was made on parameters that no longer
# hold. The workers get the parent's board in their initializer rather than
# loading it, which costs each one a few seconds warm and, with the memo off,
# a full structural pass.

_BATCH_WORKER_BOARD = {}


def _batch_worker_init(entries, identity_rows):
    """Give a gating worker the parent's board, so it neither loads nor re-verifies it."""
    import validate_candidate as vc

    _BATCH_WORKER_BOARD.update(entries=list(entries), identities=list(identity_rows))
    common._load_board_entries = lambda quiet=False: list(_BATCH_WORKER_BOARD["entries"])
    submit._board_identities = lambda: (list(_BATCH_WORKER_BOARD["identities"]), vc._identity_sets)


def _batch_worker_gate(argv):
    """Run one `submit` in a worker process; return (exit code, its record as plain JSON data)."""
    import contextlib

    with contextlib.redirect_stdout(sys.stderr):  # the parent's stdout carries the one --json record
        rc, rec = _batch_run_submit_argv(argv)
    return rc, json.loads(json.dumps(rec, default=str))


def _batch_run_submit_argv(argv):
    """Run `submit` on an argument list; return (exit code, its result record)."""
    from .parser import build_parser  # the parser imports this module

    try:
        sub_args = build_parser().parse_args(argv)
    except SystemExit as e:
        return 2, {"error": {"stage": "usage", "message": f"./qldpc {common.shell_words(argv)}: exit {e.code}"}}
    try:
        rc = submit.cmd_submit(sub_args)
    except SystemExit as e:
        code = e.code
        if isinstance(code, str):
            common._result(sub_args)["error"] = {"stage": "usage", "message": code}
            rc = 2
        else:
            rc = 0 if code is None else int(code)
    return (0 if rc is None else int(rc)), common._result(sub_args)


def _batch_jobs(args, todo):
    """Return the gating pass's worker count: --jobs, 0 meaning one per CPU, never more than the work."""
    jobs = int(getattr(args, "jobs", 1) or 0)
    if jobs <= 0:
        jobs = os.cpu_count() or 1
    return max(1, min(jobs, todo))


def _batch_gate_parallel(args, rows, jobs, board, say):
    """Phase A: gate ``rows`` as dry runs in ``jobs`` worker processes; return {path: (rc, record)}.

    ``board`` is the batch's own load (step 2b), handed to every worker.
    """
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor, as_completed

    identity_rows = submit._board_identities()[0]
    argvs = {}
    for row in rows:
        argv = _batch_submit_argv(args, row["path"])
        if "--dry-run" not in argv:
            argv.append("--dry-run")
        if "--deep-gate" not in argv:
            argv.append("--deep-gate")
        argvs[row["path"]] = argv
    say(f"\n  gating {common._plural(len(rows), 'candidate')} as dry runs in {jobs} worker processes")
    out = {}
    ctx = multiprocessing.get_context("spawn")  # fork is unsafe under the accelerator's threads and macOS
    with ProcessPoolExecutor(
        max_workers=jobs, mp_context=ctx, initializer=_batch_worker_init, initargs=(board, identity_rows)
    ) as pool:
        futures = {pool.submit(_batch_worker_gate, argv): path for path, argv in argvs.items()}
        for fut in as_completed(futures):
            path = futures[fut]
            try:
                out[path] = fut.result()
            except Exception as e:  # noqa: BLE001 - a crashed worker is one error row, not a dead batch
                out[path] = (1, {"error": {"stage": "worker", "message": f"{type(e).__name__}: {e}"}})
            say(f"  gated {path}: exit {out[path][0]}")
    return out


def _batch_write_floor(args):
    """Return the floor a --no-deep write holds the gated ladder to (submit's --min-fast-trials)."""
    floor = getattr(args, "min_fast_trials", None)
    return assemble.REUSE_MIN_FAST_TRIALS if floor is None else int(floor)


def _batch_write_argv(args, path, doc, slug=None):
    """Return (the `submit` argv that writes one gated candidate from `doc`, its temporary draft).

    The document goes to a temporary draft the caller removes once the write
    is done. When the gating pass's accelerator depth meets the floor the write
    reuses the gated witness ladder with --no-deep, so it runs no accelerator
    pass of its own; otherwise it is a full run, which repeats the seeded
    search and so lands on the same witnesses. The note lookup (--note-dir) and
    every flag are the candidate's own, from its original path.
    """
    cand = _batch_args_for(args, path)  # the candidate's own --fast-trials/--min-fast-trials, manifest applied
    fd, draft = tempfile.mkstemp(prefix="submit-batch-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    argv = _batch_submit_argv(args, path, slug=slug)
    argv[1] = draft
    quick = bool(getattr(cand, "quick", False))
    if "--no-deep" not in argv and not quick and int(getattr(cand, "fast_trials", 0) or 0) >= _batch_write_floor(cand):
        argv.append("--no-deep")
    return argv, draft


def _batch_free_slug(base, out_dir, taken):
    """Return the next free name for a point, as submit's --auto-slug takes it.

    ``base`` first, then ``-b``..``-z``, then ``-2``, ``-3``, ... — the suffix
    order ``submit._suggested_slug_doc`` uses — skipping any name already in
    ``taken`` or on disk in ``out_dir``, so pinning several slugs in batch order
    gives the names a serial batch would take.
    """

    def used(name):
        return name in taken or os.path.exists(os.path.join(out_dir, name + ".json"))

    if not used(base):
        return base
    for letter in "bcdefghijklmnopqrstuvwxyz":
        if not used(f"{base}-{letter}"):
            return f"{base}-{letter}"
    i = 2
    while used(f"{base}-{i}"):
        i += 1
    return f"{base}-{i}"


def _batch_write_parallel(args, live, recs, jobs, board, say):
    """Phase C of --jobs: write the survivors in ``jobs`` worker processes; return {path: (rc, record)}.

    The slugs are pinned in the order given before the pool starts, so a
    parallel write never races for a name and the names match a serial batch's.
    Each worker gets the parent's board, as the gating pool does.
    """
    import contextlib
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor, as_completed

    identity_rows = submit._board_identities()[0]
    argvs, drafts, taken = {}, [], set()
    for row in live:
        if row["status"] is not None:
            continue
        doc = recs[row["path"]].get("doc")
        if not isinstance(doc, dict):
            continue
        slug = _batch_free_slug(f"{row['n']}-{row['k']}-{row['d']}", args.out, taken)
        taken.add(slug)
        argv, draft = _batch_write_argv(args, row["path"], doc, slug=slug)
        argvs[row["path"]] = argv
        drafts.append(draft)
    say(f"\n  writing {common._plural(len(argvs), 'candidate')} in {jobs} worker processes")
    out = {}
    ctx = multiprocessing.get_context("spawn")  # fork is unsafe under the accelerator's threads and macOS
    try:
        with ProcessPoolExecutor(
            max_workers=jobs, mp_context=ctx, initializer=_batch_worker_init, initargs=(board, identity_rows)
        ) as pool:
            futures = {pool.submit(_batch_worker_gate, argv): path for path, argv in argvs.items()}
            for fut in as_completed(futures):
                path = futures[fut]
                try:
                    out[path] = fut.result()
                except Exception as e:  # noqa: BLE001 - a crashed worker is one error row, not a dead batch
                    out[path] = (1, {"error": {"stage": "worker", "message": f"{type(e).__name__}: {e}"}})
                say(f"  wrote {path}: exit {out[path][0]}")
    finally:
        for draft in drafts:
            with contextlib.suppress(OSError):
                os.remove(draft)
    return out


def _batch_table(rows):
    """Return the human summary, one line per candidate."""
    lines = []
    for row in rows:
        what = row.get("pr_url") or row.get("slug") or ""
        if row["status"] in ("duplicate", "parameter-tie"):
            dup = row.get("duplicate_of") or {}
            what = "same as " + str(dup.get("path") or dup.get("name") or "?")
            if dup.get("kind") == "wl":
                what += " (probable permutation)"
            elif dup.get("kind") == "parameters":
                what += " on (n, k, d, w) in the same cell"
        elif row["status"] == "dominated":
            what = "dominated by " + ", ".join(
                str(d.get("path") or d.get("entry")) for d in row.get("dominated_by", [])
            )
        elif row["status"] == "placeholder":
            what = row.get("detail", "d = 1")
        elif row["status"] == "unfiled":
            what = "gated and written; the batch stopped before its PR"
        elif row["status"] in ("refused", "error"):
            err = row.get("error") or {}
            what = f"{err.get('stage', 'error')}: {err.get('message', '')}"[:160]
        lines.append(f"  {row['status']:<14} {row['path']}  {what}")
        err = row.get("error") or {}
        if err.get("stage") == "prose-preflight":  # the file, the problem, and the fix, not just "fix them"
            lines += ["      " + line for line in submit._prose_preflight_text(err).splitlines()[1:]]
    return "\n".join(lines)


def _batch_wl_verdict(first, second):
    """Return the permutation audit's verdict on two batch candidates with one WL signature.

    ``first`` and ``second`` are ``(HX, HZ)`` pairs. A WL signature is a
    necessary condition for equivalence, not a proof of it: two distinct codes
    of one family can share it (the 320-80-10 and 320-80-13 CPM-PP entries
    do, issue #7689), so the audit that `submit` runs against a board match
    decides here too. Anything the audit cannot read is ``undecided``, which
    keeps both candidates; only ``equivalent`` makes a duplicate.
    """
    try:
        import permutation_audit as PA

        def doc(mats):
            HX, HZ = (np.asarray(M, dtype=np.int8) % 2 for M in mats)
            rows = lambda H: [[int(q) for q in np.nonzero(r)[0]] for r in H]  # noqa: E731
            return {"n": int(HX.shape[1]), "code_type": "CSS", "checks": {"X": rows(HX), "Z": rows(HZ)}}

        da, db = doc(first), doc(second)
        rec = PA.decide(PA.code_from_doc("first", da), PA.code_from_doc("second", db), da, db)
        return str(rec.get("verdict") or "undecided")
    except Exception:  # noqa: BLE001 - an audit that cannot run never deletes a candidate
        return "undecided"


def _batch_dedup(loaded, *, keep_wl_matches, audit=_batch_wl_verdict):
    """Mark the batch's in-batch duplicates on their rows; return the live rows.

    The same code (one fingerprint) is a duplicate of the first copy. A WL
    match is audited: ``equivalent`` is a duplicate of kind ``wl``, anything
    else keeps the candidate with ``wl_matches_in_batch`` naming the match
    and the verdict, so a distinct code that shares a signature with a sibling
    reaches the gate and the batch's frontier pass, which drops the worse of
    the two as ``dominated`` rather than the later one as a duplicate (issue
    #7689). ``keep_wl_matches`` skips the audit and keeps every WL match.
    ``loaded`` holds ``(row, ident, claim, (HX, HZ))`` tuples.
    """
    by_fp, by_sig = {}, {}
    live = []
    for row, ident, _claim, mats in loaded:
        first = next((by_fp[fp] for fp in ident["fingerprints"] if fp in by_fp), None)
        if first is not None:
            row.update(status="duplicate", duplicate_of={"path": first["row"]["path"], "kind": "exact"})
            continue
        match = next((by_sig[sg] for sg in ident["signatures"] if sg in by_sig), None)
        if match is not None:
            verdict = "skipped" if keep_wl_matches else audit(match["mats"], mats)
            if verdict == "equivalent":
                row.update(
                    status="duplicate",
                    duplicate_of={"path": match["row"]["path"], "kind": "wl", "audit": verdict},
                )
                continue
            row["wl_matches_in_batch"] = [{"path": match["row"]["path"], "audit": verdict}]
        entry = {"row": row, "mats": mats}
        for fp in ident["fingerprints"]:
            by_fp.setdefault(fp, entry)
        for sg in ident["signatures"]:
            by_sig.setdefault(sg, entry)
        live.append(row)
    return live


def cmd_submit_batch(args):
    import contextlib
    from collections import Counter

    res = common._result(args)
    res["stage"] = "load"
    args.authors = submit.resolve_authors(args.authors, args.anonymous)
    submit.validate_batch_flags(args)
    why = _budget_error(assemble.search_budget_from_args(args))
    if why:
        raise SystemExit(f"submit-batch: the search budget (--budget-json, --budget-*) {why}")
    items, args.manifest_meta = list(args.candidates), {}
    for manifest in args.manifest:
        for path, meta in _batch_manifest(manifest):
            items.append(path)
            if meta:
                args.manifest_meta[os.path.abspath(path)] = meta
    if not items:
        raise SystemExit("submit-batch: name candidates (files, directories, globs) or pass --manifest FILE")
    skipped = []
    paths = _batch_paths(items, skipped)
    res["skipped"] = skipped
    if not paths:
        where = ", ".join(list(args.candidates) + [f"--manifest {m}" for m in args.manifest])
        raise SystemExit("submit-batch: no candidate files (.npz or .json) found in " + where)
    for path in paths:  # a manifest's per-candidate flags are refused up front, as the shared ones are
        merged = _batch_args_for(args, path)
        if os.path.abspath(path) in args.manifest_meta:
            try:
                submit.validate_batch_flags(merged)
            except SystemExit as e:
                raise SystemExit(f"{path} (from --manifest): {e.code}")
        # the shared check above steps aside when a manifest may carry the
        # model per candidate; each candidate's effective value is judged here
        required_error = submit._model_required_error(merged)
        if required_error:
            raise SystemExit(f"{path}: {required_error}")
    quiet = contextlib.redirect_stdout(sys.stderr) if args.json else contextlib.nullcontext()
    say = (lambda msg: print(msg, file=sys.stderr, flush=True)) if args.json else (lambda msg: print(msg, flush=True))

    # 1. load every candidate and compute the identity the gate would see
    rows, loaded = [], []
    for path in paths:
        row = {"path": path, "status": None}
        if os.path.abspath(path) in args.manifest_meta:
            row["manifest"] = args.manifest_meta[os.path.abspath(path)]
        rows.append(row)
        try:
            HX, HZ, coords, draft = common.load_checks(path)
            ident = _batch_identity(HX, HZ, draft)
            claim = _batch_claim(HX, HZ, coords, draft)
        except SystemExit as e:
            row.update(status="error", error={"stage": "load", "message": str(e)})
            continue
        except Exception as e:  # noqa: BLE001 - one bad file must not end the batch
            row.update(status="error", error={"stage": "load", "message": f"{type(e).__name__}: {e}"})
            continue
        row["n"] = ident.get("n")
        row["fingerprint"] = ident.get("fingerprint")
        if isinstance(draft, dict):
            row["claimed"] = {"k": claim["k"], "d": claim["d"], "w": claim["w"]}
        merged = _batch_args_for(args, path)
        if merged.family:
            fam_err = assemble._family_contradiction_error(
                os.path.basename(path),
                {
                    "family": merged.family,
                    "provenance": {"construction": assemble._effective_construction(merged, draft)},
                },
            )
            if fam_err:
                row.update(status="refused", error=fam_err)
                continue
        if args.open_pr and not args.dry_run:
            # the note as submit would receive it: the candidate's own file from --note-dir, or none
            # a copy: without a manifest entry, merged is the batch's own args, shared by every candidate
            probe = argparse.Namespace(**vars(merged))
            probe.note_file = _batch_note(merged, path)
            # a manifest budget is the candidate's own search record, as --budget-* is the shared one
            note_error = "" if _batch_budget(merged) else submit.note_problem(probe)
            if note_error:
                row.update(status="refused", error={"stage": "note", "message": note_error})
                continue
        loaded.append((row, ident, claim, (HX, HZ)))
    say(
        f"submit-batch: {len(paths)} candidate(s), {len(loaded)} loaded"
        + (f", {len(skipped)} sidecar file(s) skipped" if skipped else "")
    )

    # 2. dedup inside the batch (the same code, then a WL match the permutation audit confirms), then
    # against the board
    res["stage"] = "dedup"
    _batch_dedup(loaded, keep_wl_matches=args.keep_wl_matches)
    survivors = [(row, ident) for row, ident, _claim, _mats in loaded if row["status"] is None]
    if survivors:
        import dedup_oracle

        with quiet:
            index = _batch_index(args)
        for row, ident in survivors:
            hit = dedup_oracle.check(ident, index)
            if hit["exact"]:
                e = hit["exact"][0]
                row.update(
                    status="duplicate",
                    duplicate_of={"name": e["name"], "source": e["source"], "pr": e.get("pr"), "kind": "exact"},
                )
            elif hit["wl"]:
                row["wl_matches"] = [{"name": e["name"], "source": e["source"], "pr": e.get("pr")} for e in hit["wl"]]
    dropped = sum(1 for row in rows if row["status"] == "duplicate")
    say(f"  dedup: {dropped} duplicate(s) dropped, {sum(1 for r in rows if r['status'] is None)} to screen")

    # 2b. one board for the batch: its one full load, which each candidate's submit then reads from the
    # memo until a filed entry changes codes/ (issue #7563). The declared parameters settle what they can
    # before a search is spent (issue #7564): a d = 1 placeholder, or a declared point an entry in the
    # candidate's cell already dominates
    res["stage"] = "prescreen"
    board, live = [], None
    if any(row["status"] is None for row in rows):
        t0 = time.time()
        with quiet:
            board = common._load_board_entries()
        loaded_in = f"loaded once in {time.time() - t0:.1f}s for the batch"
        say(f"  board: {common._plural(len(board), 'entry', 'entries')} {loaded_in}")
        if args.open_pr and not args.dry_run:
            with quiet:
                live = submit.live_board()  # main as CI will read it, which this checkout may be behind
    for row, _ident, claim, _mats in loaded:
        if row["status"] is None and claim["d"] is not None:
            with quiet:
                _batch_prescreen(row, claim, args, board, live)
    settled = sum(1 for row in rows if row["status"] in ("placeholder", "refused"))
    say(f"  prescreen: {settled} settled on declared parameters, {sum(1 for r in rows if r['status'] is None)} to gate")

    # 3. gate every survivor through `submit`, one at a time, writing its files and opening no PR yet
    res["stage"] = "submit"
    recs = {}
    todo = [row for row, _ident, _claim, _mats in loaded if row["status"] is None]
    jobs = _batch_jobs(args, len(todo))
    gated = {}
    if jobs > 1:  # phase A of --jobs: every candidate gated as a dry run, in parallel, nothing written
        with quiet:
            gated = _batch_gate_parallel(args, todo, jobs, board, say)
    for row in todo:
        if jobs > 1:
            rc, rec = gated[row["path"]]
        else:
            say(f"\n== {row['path']}")
            with quiet:
                rc, rec = _batch_run_submit(args, row)
        row["submit"] = {key: rec.get(key) for key in _BATCH_SUBMIT_KEYS if key in rec}
        if rc != 0:
            err = rec.get("error") or {"stage": rec.get("stage"), "message": f"exit {rc}"}
            row["error"] = err
            row["status"] = "refused" if err.get("stage") in _BATCH_REFUSAL_STAGES else "error"
            continue
        recs[row["path"]] = rec
        entry = rec.get("entry") or {}
        row.update(
            slug=rec.get("slug"),
            n=rec.get("n"),
            k=rec.get("k"),
            d=rec.get("d"),
            w=_batch_weight(rec),
            code_type=rec.get("code_type", "CSS"),
        )
        row["cell"] = [
            entry.get("weight_class") or (frontier.weight_class(row["w"]) if row["w"] is not None else None),
            entry.get("locality_class", "unrestricted"),
        ]
        if row["d"] is not None and row["d"] < 2:
            row["removed"] = [] if args.dry_run else _batch_discard(rec)
            row.update(
                status="placeholder",
                detail=f"the gate earned distance {row['d']}: a d = 1 placeholder is not a code the board ranks",
            )

    # 4. the batch's own frontier, on the gated parameters: a candidate another candidate dominates in its
    # cell is dropped, then a second code at the same point in the same cell, then a slug used twice
    res["stage"] = "frontier"
    live = [row for row in rows if row["status"] is None]
    entries = [_batch_entry(row) for row in live]
    by_desc = {frontier.describe(e): row["path"] for e, row in zip(entries, live)}
    for i, doms in frontier.within_batch(entries).items():
        row = live[i]
        row["removed"] = [] if args.dry_run else _batch_discard(recs[row["path"]])
        row.update(status="dominated", dominated_by=[{"path": by_desc.get(desc), "entry": desc} for desc in doms])
    filed_points, filed_slugs = {}, {}
    for row in live:
        if row["status"] is not None:
            continue
        slug, point = row["slug"], _batch_point(row)
        if point in filed_points:
            row["removed"] = [] if args.dry_run else _batch_discard(recs[row["path"]])
            row.update(
                status="parameter-tie",
                duplicate_of={
                    "path": filed_points[point],
                    "kind": "parameters",
                    "axes": list(point[:4]),
                    "cell": row["cell"],
                },
            )
            continue
        if slug in filed_slugs:
            row["removed"] = [] if args.dry_run else _batch_discard(recs[row["path"]])
            row.update(
                status="error",
                error={
                    "stage": "slug",
                    "message": f"slug {slug} was already used in this batch by {filed_slugs[slug]} "
                    "(a distinct code with the same n, k, d)",
                    "hint": common.shell_words(
                        ["./qldpc"] + _batch_submit_argv(args, row["path"])[:2] + ["...", "--slug", f"{slug}-b"]
                    ),
                },
            )
            continue
        filed_points.setdefault(point, row["path"])
        filed_slugs.setdefault(slug, row["path"])
    pruned = sum(1 for row in live if row["status"] in ("dominated", "parameter-tie"))
    say(f"\n  frontier: {pruned} dropped inside the batch, {sum(1 for r in live if r['status'] is None)} to file")

    # 4b. phase C of --jobs: write the survivors from their gated documents in a pool, with the slugs
    # pinned in the order given before the pool starts, so they come out as a serial batch's would; a
    # write that lands on other parameters than its gating run is discarded, since the frontier
    # decision above was made on the gated ones
    if jobs > 1 and not args.dry_run:
        res["stage"] = "write"
        with quiet:
            wrote = _batch_write_parallel(args, live, recs, jobs, board, say)
        for row in live:
            if row["status"] is not None:
                continue
            rc, rec = wrote.get(row["path"], (1, {"error": {"stage": "write", "message": "no write result"}}))
            row["submit"] = {key: rec.get(key) for key in _BATCH_SUBMIT_KEYS if key in rec}
            if rc != 0:
                err = rec.get("error") or {"stage": rec.get("stage"), "message": f"exit {rc}"}
                row["error"] = err
                row["status"] = "refused" if err.get("stage") in _BATCH_REFUSAL_STAGES else "error"
                row["removed"] = _batch_discard(rec)
                continue
            point = (rec.get("n"), rec.get("k"), rec.get("d"), _batch_weight(rec))
            if point != (row["n"], row["k"], row["d"], row["w"]):
                row["removed"] = _batch_discard(rec)
                row.update(
                    status="error",
                    error={
                        "stage": "write-mismatch",
                        "message": f"the write run gave (n, k, d, w) = {point}, the gating run "
                        f"{(row['n'], row['k'], row['d'], row['w'])}; the batch's frontier decision was made "
                        "on the gated parameters, so this candidate was discarded",
                        "hint": "re-run it on its own with ./qldpc submit",
                    },
                )
                continue
            recs[row["path"]] = rec
            row["slug"] = rec.get("slug")

    # 5. file what is left, in the order given
    stopped = False
    for row in live:
        if row["status"] is not None:
            continue
        rec = recs[row["path"]]
        if stopped:
            written = (rec.get("code_path"), rec.get("note_path"), rec.get("circuits_dir"))
            row["status"] = "unfiled"
            row["unfiled_files"] = [path for path in written if path]
            continue
        if args.dry_run:
            row["status"] = "dry-run"
            continue
        if not args.open_pr:
            row["status"] = "written"
            row["next_steps"] = rec.get("next_steps")
            continue
        with quiet:
            rc = submit.open_pr(
                row["slug"],
                rec["code_path"],
                rec.get("note_path"),
                rec.get("title"),
                rec.get("body_file"),
                root=common._ROOT,
                circuits_dir=rec.get("circuits_dir"),
                pr_author=rec.get("pr_author"),
                base_ref=rec.get("base_ref"),
                res=rec,
                cert_path=rec.get("cert_path"),
            )
        if rc != 0 and (rec.get("error") or {}).get("stage") == "frontier":
            # main took the point while the batch ran: nothing is wrong with the checkout, so the rest go on
            row["removed"] = _batch_discard(rec)
            row.update(status="refused", error=rec["error"])
            continue
        if rc != 0:
            row["status"] = "error"
            row["error"] = rec.get("error") or {"stage": "open-pr", "message": f"exit {rc}"}
            written = (rec.get("code_path"), rec.get("note_path"), rec.get("circuits_dir"), rec.get("cert_path"))
            row["unfiled_files"] = [path for path in written if path]
            stopped = True
            continue
        row.update(status="filed", pr_url=rec.get("pr_url"), pr_number=rec.get("pr_number"), branch=rec.get("branch"))

    # 4. the summary
    counts = Counter(row["status"] for row in rows)
    res.update(
        stage="done",
        candidates=rows,
        counts=dict(sorted(counts.items())),
        filed=[row["pr_url"] for row in rows if row.get("pr_url")],
        stopped_early=stopped,
        settings={
            "circuit": bool(args.circuit),
            "trials": args.trials,
            "fast_trials": args.fast_trials,
            "base_ref": args.base_ref or None,
            "open_pr": bool(args.open_pr),
            "dry_run": bool(args.dry_run),
            "against_open_prs": bool(args.against_open_prs),
            "jobs": jobs,
        },
    )
    bad = [row for row in rows if row["status"] not in BATCH_OK]
    if stopped:
        unfiled = [p for row in rows for p in row.get("unfiled_files", [])]
        failed = next(row for row in rows if row["status"] == "error" and row.get("unfiled_files"))
        cause = failed.get("error") or {}
        res["error"] = {
            "stage": "open-pr",
            "message": f"a pull request could not be opened for {failed['path']} "
            f"({cause.get('stage', 'open-pr')}: {cause.get('message', '')}); the batch stopped so the next PR "
            "would not carry the files already written",
            "candidate": failed["path"],
            "cause": cause,
            "unfiled_files": unfiled,
            "hint": (
                f"{failed['path']}: {cause['hint']}; "
                if cause.get("hint")
                else "finish that candidate's steps by hand (its error names the command); "
            )
            + "then re-run the batch on the candidates marked unfiled: they are gated and written, and the same "
            "code re-gates as a revision of its own file",
        }
    elif bad:
        res["error"] = {
            "stage": "submit",
            "message": f"{len(bad)} of {len(rows)} candidate(s) were refused or failed; see candidates[].error",
        }
    rc = 1 if (bad or stopped) else 0
    res.update(ok=rc == 0, exit_code=rc)  # what _run_json would add; the summary file carries it in either mode
    if args.summary_file:
        with open(args.summary_file, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, default=str)
            f.write("\n")
        say(f"  summary written to {args.summary_file}")
    summary = ", ".join(f"{v} {k}" for k, v in sorted(counts.items()))
    say(f"\nsubmit-batch: {len(rows)} candidate(s): {summary}")
    if not args.json:
        print(_batch_table(rows))
    return rc
