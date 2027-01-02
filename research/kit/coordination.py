"""Coordination primitives for concurrent agentic sessions (issue #2314).

Several independent sessions now run campaigns against this repository at the
same time, and the kit was written for one executor. ``save_submission`` takes
a caller-chosen path and overwrites whatever is already there, so two sessions
that find the same parameters silently clobber each other's staged candidate,
and nothing stops both of them from paying separately to confirm an identical
code through the slowest step in the loop.

This module is outside the trust spine and cannot reach into it:

* It never produces a verdict. :func:`validate_cached` calls
  ``verify/validate_candidate.py`` exactly as a session would, and all it adds
  is not paying twice for the one step of that call that does not depend on
  the board.
* The cache holds the refutation and nothing else. ``dedup`` and ``novelty``
  are statements about ``codes/`` at a point in time, so they are recomputed
  on every call, always, and a cache hit still runs the gate. What it skips is
  the random search, which reads only the candidate.
* Every cached entry carries the sha256 of the validator source that produced
  it, and is served only while that still matches: the gate changed, so its
  old answer is an opinion from a previous version of the rules.
* A served refutation can only subtract. ``passed`` is the gate's own value
  for this board ANDed with "not refuted", so reusing an entry can turn a pass
  into a failure and never the other way around.
* The cache lives under the gitignored ``research/candidates/``. Nothing in it
  can be cited as evidence, and deleting it costs compute, never correctness.
* :func:`claim` writes a note that this session is aiming at a board cell, and
  it is not a lock: nothing in ``verify/`` reads it, two sessions may hold one
  cell at once, and the write that displaces an incumbent reports it rather than
  refusing. Claims live under the gitignored ``research/claims/`` and expire, so
  a session that was killed cannot squat on a cell. The holder is
  :func:`session_id` -- the shell that typed, not the process that wrote -- so
  ``--claim`` and ``--release`` from one terminal agree while two do not.

    from coordination import run_id, staging_dir, unique_path, validate_cached
    out = staging_dir()                        # research/candidates/<run_id>/
    path = unique_path(os.path.join(out, "72-12-6.json"), doc)
    save_submission(doc, path)
    verdict, reused = validate_cached(doc)     # gate now, refutation reused
    verdict, kept = gate_and_record(path)      # the same, verdict written beside the candidate
    claim("weight-6/unrestricted", campaign="bb-1155")   # advisory, not enforced

* The verdict is kept beside the candidate. :func:`gate_and_record` writes
  what the gate returned to ``<path>.verdict.json`` (issue #2781); the cache
  above is a cache and that file is the record. A refutation in that record
  is fed back into the cache when the cache has lost it, so a lighter
  logical found on one run of a document is never searched for again on
  the same document (issue #3616).
* A preflight refusal subtracts too. :func:`gate_and_record` and
  ``submit.save_submission`` first run ``prescreen.preflight``, which is
  ``qldpc_verify.verify(doc, refute=False)``, the function the gate calls
  with the search turned off, and refuse the document only on a check the
  gate's verify step would fail it on. A document that passes goes to the
  gate unchanged; one that fails is kept, with the verifier's report, and
  gets no verdict, because the gate was never run on it (issue #3616).
"""

import errno
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
CANDIDATES = os.path.join(_ROOT, "research", "candidates")
VALIDATOR_SOURCE = os.path.join(_ROOT, "verify", "validate_candidate.py")
CACHE_DIRNAME = ".verdicts"
RUN_ID_ENV = "QLDPC_RUN_ID"
SESSION_ENV = "QLDPC_SESSION"
ENTRY_VERSION = 2

# Document fields the gate reads only for their schema validity and never by
# value, so two sessions that build the same matrices on different days under
# different handles land on the same cache key. Everything outside this list
# stays in the key, including ``provenance.model`` and ``provenance.novelty``,
# which the verifier does check by value. The rest of the guarantee is in
# :meth:`VerdictCache.entry`, which refuses to serve anything not itself
# schema-valid, so a malformed date cannot borrow a well-formed doc's verdict.
UNKEYED_TOP = ("name",)
UNKEYED_PROVENANCE = ("authors", "construction", "references", "date", "notes")


class CandidateCollision(RuntimeError):
    """A staging write that would have destroyed another session's candidate."""


class PreflightFailure(RuntimeError):
    """A document the gate's verify step would refuse, caught before the gate ran.

    ``result`` is ``prescreen.preflight``'s report; ``kept`` the files that
    were written instead (the document under ``rejected/`` and the report,
    or the report alone beside a staged candidate); ``path`` what the caller
    asked for.
    """

    def __init__(self, result, kept=(), *, path=None, what="not staged"):
        self.result = result
        self.kept = tuple(kept)
        self.path = path
        lines = [f"{path or 'candidate'}: {what}; the gate's verify step would refuse this document"]
        for f in result.get("failed") or ():
            lines.append(f"  {f['check']} ({f['kind']}): {f['detail']}")
        lines.append(
            "the code is inadmissible; no edit to the document fixes it"
            if result.get("code_at_fault")
            else "the document is wrong and the code may be fine; fix the document and save it again"
        )
        if self.kept:
            lines.append("kept: " + ", ".join(self.kept))
        super().__init__("\n".join(lines))


# -- identity and staging -------------------------------------------------


_DEFAULT_RUN_ID = {}  # {"id": ...} once this process has one


def run_id():
    """Identify this executor: ``$QLDPC_RUN_ID`` if set, else time-host-pid.

    A session that wants two runs to share a staging directory, or a harness
    that wants a readable name in the tree, sets the environment variable. The
    fallback is unique per process on one machine and close enough to unique
    across machines that two sessions do not collide by accident. Its time
    part is taken once, at the first call, so one process has one id for its
    whole life: a record written early and a reader asking later agree even
    when a second boundary passed between them (the deep-verify ladder made
    that window long enough to see, issue #7441).
    """
    forced = os.environ.get(RUN_ID_ENV)
    if forced and forced.strip():
        return _slug(forced.strip())
    if "id" not in _DEFAULT_RUN_ID:
        host = _slug(socket.gethostname().split(".")[0] or "host")
        _DEFAULT_RUN_ID["id"] = f"{time.strftime('%Y%m%d-%H%M%S')}-{host}-{os.getpid()}"
    return _DEFAULT_RUN_ID["id"]


def _slug(text):
    keep = [c if (c.isalnum() or c in "-_.") else "-" for c in str(text)]
    return "".join(keep).strip("-") or "run"


def stable_seed(name):
    """A process-stable integer seed derived from a run parameter's name.

    ``hash(str)`` is salted per process (PYTHONHASHSEED, on by default), so a
    sweep that seeds its RNGs with ``abs(hash(name))`` draws a different
    candidate set on every rerun of the same command: two passes over one
    campaign silently enumerate different points, and their rows, journals and
    summaries do not compose (seen in a layer-code campaign whose two passes
    ranked different point sets, so pass two had to copy pass one's
    enumeration loop to re-rank consistently). This returns a nonnegative
    31-bit seed from the name's sha256, identical across processes, machines
    and Python versions. Use it for any seed derived from a label::

        rng = np.random.default_rng(coordination.stable_seed(f"{base}-{order}-{s}"))
    """
    digest = hashlib.sha256(str(name).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") >> 1


def session_id():
    """Identify the session a claim belongs to: a shell, not a process.

    A claim is taken by one ``./qldpc`` process and dropped by the next one a
    human types, so its identity has to survive the process boundary that
    :func:`run_id` deliberately does not cross: two ladders started from one
    shell must not share a staging directory, while two commands from one
    terminal must be the same session or ``release`` finds nothing to release.

    The order of preference says who knows the answer:

    1. ``$QLDPC_SESSION``, exported by the ``./qldpc`` launcher from the shell
       that started it -- the process cannot ask for that shell itself, because
       ``uv run`` forks python rather than replacing itself.
    2. ``$QLDPC_RUN_ID``, so a harness that pins one id for everything pins
       claims and staging together.
    3. The POSIX login session: one terminal, one session, across every
       process it starts. Coarser than a shell (two panes of one login can
       share it), and never wrong in the direction that loses a claim.
    """
    for key in (SESSION_ENV, RUN_ID_ENV):
        forced = os.environ.get(key)
        if forced and forced.strip():
            return _slug(forced.strip())
    host = _slug(socket.gethostname().split(".")[0] or "host")
    try:
        sid = os.getsid(0)
    except (AttributeError, OSError):  # not POSIX: per-process, as run_id
        sid = os.getpid()
    return f"{host}-{sid}"


def staging_dir(rid=None, *, root=None, create=True):
    """Return ``research/candidates/<run_id>/``, this executor's own shelf.

    Namespacing staging output by run is the whole of the collision fix: two
    sessions writing ``<n>-<k>-<d>.json`` into separate directories cannot
    overwrite each other, and the directory name says which session to ask.
    Still gitignored working state, exactly as the flat layout was.

    A shelf this creates gets a ``run.json`` marker (:func:`register_run`):
    who made it, when, from which commit, and for which campaign once a
    :class:`campaign.Ledger` journals into it. ``research/kit/staging.py``
    reads the markers back as the index of the staging root (issue #7552).
    """
    path = os.path.join(root or CANDIDATES, rid or run_id())
    if create:
        os.makedirs(path, exist_ok=True)
        if not os.path.exists(os.path.join(path, RUN_MARKER)):
            try:
                register_run(path)
            except OSError:
                pass  # the marker is bookkeeping; staging must not fail on it
    return path


# -- the run marker ---------------------------------------------------------
#
# ``research/candidates/`` is gitignored, so nothing in git history says which
# session made a shelf, from which commit, or for which campaign; after a few
# months the root is a hundred directories named by hand (issue #7552). The
# marker is the one file per shelf that answers those questions, written when
# the shelf is created and stamped with the campaign id when a Ledger journals
# into it. It is not the evidence trail (the committed campaign summary is);
# it is what lets ``research/kit/staging.py`` index, dedup, and prune the root.

RUN_MARKER = "run.json"
RUN_MARKER_VERSION = 1
CAMPAIGN_ENV = "QLDPC_CAMPAIGN"


def _git_head(root=None):
    try:
        out = subprocess.run(
            ["git", "-C", root or _ROOT, "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return (out.stdout.strip() or None) if out.returncode == 0 else None


def read_run(path):
    """Return the ``run.json`` marker of the shelf at ``path``, or None."""
    try:
        with open(os.path.join(os.fspath(path), RUN_MARKER), encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def register_run(path, *, campaign_id=None, note=None):
    """Write or update the ``run.json`` marker of the shelf at ``path``; return it.

    The first write records who created the shelf (host, pid, the command
    line's head, the checkout's commit) and when; later writes keep
    ``created_at`` and refresh the rest. ``campaign_id`` (or
    ``$QLDPC_CAMPAIGN`` when it is unset) names the campaign the shelf serves;
    a shelf stamped for a second campaign keeps the earlier ids under
    ``other_campaigns`` rather than losing them.
    """
    path = os.fspath(path)
    rec = read_run(path) or {}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rec.setdefault("version", RUN_MARKER_VERSION)
    rec.setdefault("run_id", os.path.basename(os.path.normpath(path)))
    rec.setdefault("created_at", now)
    rec["updated_at"] = now
    rec["host"] = _slug(socket.gethostname().split(".")[0] or "host")
    rec["pid"] = os.getpid()
    rec["argv"] = [os.path.basename(sys.argv[0]) if sys.argv and sys.argv[0] else "python"] + list(sys.argv[1:6])
    head = _git_head()
    if head:
        rec["git_head"] = head
    cid = campaign_id or (os.environ.get(CAMPAIGN_ENV) or "").strip() or None
    if cid:
        prior = rec.get("campaign_id")
        if prior and prior != cid:
            others = rec.setdefault("other_campaigns", [])
            if prior not in others:
                others.append(prior)
        rec["campaign_id"] = cid
    if note:
        rec["note"] = str(note)
    os.makedirs(path, exist_ok=True)
    marker = os.path.join(path, RUN_MARKER)
    tmp = f"{marker}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, marker)
    return rec


# -- advisory cell claims -------------------------------------------------
#
# A claim is a note from one session to the next that it is aiming at a cell.
# It is deliberately not a lock. Nothing here is consulted by ``verify/``,
# nothing reads it but the ``qldpc targets`` listing, and two sessions may
# hold the same cell at once without either being stopped: the second write
# wins and records what it displaced, so both can see the collision rather
# than have one of them silently blocked. A mechanism that refused would be
# enforcing something, and the only thing worth enforcing here is the gate.
#
# That is why the directory is gitignored, like staging. The state is
# per-second, so committing it would guarantee a merge conflict on every
# branch that claims anything, and a file that churns is not an audit trail.
# What is worth keeping across sessions is a screening outcome, and that is
# the campaign summary (issue #2726), not a claim that expired an hour ago.

CLAIMS = os.path.join(_ROOT, "research", "claims")
CLAIM_VERSION = 1
DEFAULT_CLAIM_MINUTES = 120
CLAIM_FIELDS = ("cell", "cell_key", "session_id", "run_id", "campaign", "note", "claimed_at", "expires_at")


def cell_slug(cell):
    """Return a filesystem-safe name for a ``(locality, weight)`` cell pair.

    The two axis names are joined by ``__`` rather than the ``/`` a reader
    types, because ``/`` would make the claim a path that resolves to nothing
    under ``research/claims/``.
    """
    if isinstance(cell, str):
        parts = [p for p in re.split(r"[/,]+", cell.strip()) if p]
    else:
        parts = [str(p).strip() for p in cell]
    parts = [p for p in parts if p]
    if not parts:
        raise ValueError("a claim needs a cell, e.g. 'weight-6/unrestricted'")
    return "__".join(_slug(p) for p in parts)


def claim_path(cell, *, root=None):
    """Where the claim on ``cell`` lives: ``research/claims/<cell>.json``."""
    return os.path.join(root or CLAIMS, cell_slug(cell) + ".json")


def _now(now=None):
    return now or datetime.now(timezone.utc)


def _parse(stamp):
    try:
        dt = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def read_claim(cell, *, root=None, now=None):
    """Return the live claim on ``cell``, or ``None``.

    An expired claim reads as absent rather than as a stale fact: a session
    that was killed an hour ago must not squat on a cell by never releasing
    it, so expiry is checked here and not only where it is written.
    """
    path = claim_path(cell, root=root)
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or rec.get("claim_version") != CLAIM_VERSION:
        return None
    expires = _parse(rec.get("expires_at"))
    if expires is None or expires <= _now(now):
        return None
    return rec


def claim(cell, *, campaign="", note="", minutes=DEFAULT_CLAIM_MINUTES, rid=None, root=None, now=None):
    """Record that this session is aiming at ``cell``; return the record.

    Never raises because someone else holds the cell. The displaced claim,
    when there was a live one, comes back under ``displaced`` so the caller
    can print it: the point is that both sessions learn a collision is
    happening, which is what stops a second one from paying for a ladder the
    first is already building.

    The holder is :func:`session_id`, not :func:`run_id`: the process writing
    the note and the process dropping it are different processes of one
    session, and the record says which run wrote it under ``run_id``.
    """
    minutes = int(minutes)
    if minutes < 1:
        raise ValueError("a claim needs a positive lifetime; 0 would make it invisible to the session that wrote it")
    here = _now(now)
    mine = rid or session_id()
    # Read the incumbent before writing, so it can be reported back. This is
    # not a check: nothing below refuses, because a claim that could block a
    # session would be enforcing something the gate is the only thing
    # entitled to enforce.
    prior = read_claim(cell, root=root, now=here)
    rec = {
        "claim_version": CLAIM_VERSION,
        "cell": "/".join(cell_slug(cell).split("__")),
        "cell_key": ([p for p in re.split(r"[/,]+", cell) if p] if isinstance(cell, str) else list(cell)),
        "session_id": mine,
        "run_id": run_id(),
        "campaign": campaign,
        "note": note,
        "claimed_at": here.isoformat(),
        "expires_at": (here + timedelta(minutes=minutes)).isoformat(),
    }
    if prior is not None and prior["session_id"] != mine:
        rec["displaced"] = {k: prior[k] for k in CLAIM_FIELDS if k in prior and k != "cell_key"}
    _write_atomic(claim_path(cell, root=root), rec)
    return rec


def release(cell, *, rid=None, root=None, now=None):
    """Drop this session's claim on ``cell``.

    Returns True when a live claim was removed. A claim held by another
    session is left alone: releasing is how a session says it is done, and
    it has no standing to say that about somebody else. The holder is
    :func:`session_id`, so it defaults to this session rather than to this
    process -- a caller that forgets to pass ``rid`` does not get the
    permissive behaviour, and a second ``./qldpc`` process of the same shell
    still finds what the first one wrote. Expiry remains the backstop for a
    session that never got to run this at all.
    """
    path = claim_path(cell, root=root)
    here = _now(now)
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(rec, dict):
        return False
    expires = _parse(rec.get("expires_at"))
    if expires is None or expires <= here:
        return False
    if rec.get("session_id") != (rid or session_id()):
        return False
    try:
        os.unlink(path)
    except FileNotFoundError:  # pragma: no cover
        return False
    return True


def live_claims(*, root=None, now=None):
    """Every unexpired claim, newest first.

    A file that cannot be parsed is skipped, not fatal: claims are advisory
    and a listing command must not fall over because one session was killed
    mid-write.
    """
    here = _now(now)
    out = []
    try:
        names = sorted(os.listdir(root or CLAIMS))
    except OSError:
        return out
    for name in names:
        if not name.endswith(".json"):
            continue
        path = os.path.join(root or CLAIMS, name)
        try:
            with open(path, encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or rec.get("claim_version") != CLAIM_VERSION:
            continue
        expires = _parse(rec.get("expires_at"))
        if expires is None or expires <= here:
            continue
        out.append(rec)
    out.sort(key=lambda r: r.get("claimed_at") or "", reverse=True)
    return out


def prune_claims(*, root=None, now=None):
    """Delete claims whose lifetime has run out; return how many went.

    Reading already ignores them, so this is housekeeping rather than
    correctness. It is exposed because a directory that only ever grows is
    how a coordination aid becomes something a later reader has to reason
    about.
    """
    here, gone = _now(now), 0
    base = root or CLAIMS
    try:
        names = os.listdir(base)
    except OSError:
        return 0
    for name in names:
        if not name.endswith(".json"):
            continue
        path = os.path.join(base, name)
        try:
            with open(path, encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            rec = None
        expires = _parse(rec.get("expires_at")) if isinstance(rec, dict) else None
        if expires is not None and expires <= here:
            try:
                os.unlink(path)
                gone += 1
            except OSError:  # pragma: no cover
                pass
    return gone


# -- content addressing ---------------------------------------------------


def _canonical(doc):
    """Reduce a submission to the part the gate's verdict depends on."""
    keyed = {k: v for k, v in doc.items() if k not in UNKEYED_TOP}
    prov = keyed.get("provenance")
    if isinstance(prov, dict):
        keyed["provenance"] = {k: v for k, v in prov.items() if k not in UNKEYED_PROVENANCE}
    return json.dumps(keyed, sort_keys=True, separators=(",", ":"), default=str)


def content_digest(doc):
    """SHA-256 of a candidate's verdict-relevant content, as hex.

    Two documents with the same digest describe the same code, the same
    claimed distance and the same witnesses, and differ at most in who
    packaged it, when, and what they called it.
    """
    return hashlib.sha256(_canonical(doc).encode("utf-8")).hexdigest()


def unique_path(path, doc=None):
    """Return a path next to ``path`` that no other candidate occupies.

    ``path`` itself when it is free, or when ``doc`` is given and the file
    already there holds the same content (re-running a search must not need a
    new filename). Otherwise the name grows a short content digest, which is
    the suffix convention sessions were already applying by hand, and then a
    counter if even that is taken.
    """
    path = os.fspath(path)
    if not os.path.exists(path):
        return path
    if doc is not None and holds_same_candidate(path, doc):
        return path
    stem, ext = os.path.splitext(path)
    tag = content_digest(doc)[:16] if doc is not None else _file_digest(path)[:16]
    nth = f"{stem}-{tag}{ext}"
    if not os.path.exists(nth) or (doc is not None and holds_same_candidate(nth, doc)):
        return nth
    i = 2
    while os.path.exists(f"{stem}-{tag}-{i}{ext}"):
        i += 1
    return f"{stem}-{tag}-{i}{ext}"


def _file_digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def holds_same_candidate(path, doc):
    """Report whether the file at ``path`` already holds this same candidate.

    False for a missing, unreadable or malformed file, so a caller deciding
    whether it is safe to overwrite errs toward keeping what is there.
    """
    try:
        with open(path, encoding="utf-8") as f:
            return content_digest(json.load(f)) == content_digest(doc)
    except (OSError, ValueError, AttributeError, TypeError):
        return False


# -- the verifier's structural half, before anything is spent -------------
#
# ``prescreen.preflight`` is ``qldpc_verify.verify(doc, refute=False)`` read
# for its failed checks, so what it refuses is exactly what the gate's
# verify step refuses (issue #3616). Imported lazily, like the gate, so
# importing this module stays cheap.

PREFLIGHT_SUFFIX = ".preflight.json"
REJECTED_DIRNAME = "rejected"


def _preflight(doc, staged=False):
    if _HERE not in sys.path:
        sys.path.insert(0, _HERE)
    import prescreen

    return prescreen.preflight(doc, staged=staged)


def is_staged(path, *, root=None):
    """Return whether ``path`` is inside ``research/candidates/``, the staging tree.

    A candidate there was produced by a campaign or an agent run, which is
    what the preflight's ``provenance.model`` rule reads (issue #7554).
    ``CANDIDATES`` is read at call time, so a test can point it elsewhere.
    """
    base = os.path.realpath(root or CANDIDATES)
    return os.path.commonpath([base, os.path.realpath(path)]) == base


def preflight_path(path):
    """Where the preflight report for the candidate at ``path`` is kept.

    ``<stem>.preflight.json`` beside it, the convention of :func:`verdict_path`,
    and for the same reason: two extensions deep, no ``checks`` field, so a
    ``*.json`` glob for candidates cannot mistake it for one.
    """
    base = path[: -len(".json")] if path.endswith(".json") else path
    return base + PREFLIGHT_SUFFIX


def rejected_path(path):
    """Where a document refused by the preflight is kept: ``<dir>/rejected/<name>``.

    A subdirectory rather than a suffix because a refused document still has
    ``checks`` and would pass for a candidate under a ``*.json`` glob of the
    staging directory; the listing of a run directory shows only what may
    be gated.
    """
    head, name = os.path.split(os.fspath(path))
    return os.path.join(head, REJECTED_DIRNAME, name)


def record_preflight(path, result, doc=None):
    """Write the preflight report for the candidate at ``path`` beside it.

    Returns the report's path. The report is the verifier's own failed
    checks with their detail strings, which the gate's verdict does not
    carry (it keeps check names only), plus the run and time it was taken.
    """
    report = dict(result)
    report["recorded"] = {
        "candidate": os.path.basename(path),
        "content_digest": content_digest(doc) if doc is not None else None,
        "run_id": run_id(),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    out = preflight_path(path)
    _write_atomic(out, report)
    return out


def quarantine(path, doc, result):
    """Keep a refused document and its report under ``rejected/`` beside ``path``.

    Returns ``(document_path, report_path)``. The document goes through
    :func:`unique_path`, so two different refused documents of one name
    both survive, and re-saving the same one reuses its file. Nothing is
    lost: a witness in a document that only needs a field fixed is still
    the most expensive thing in the loop.
    """
    kept = unique_path(rejected_path(path), doc)
    _write_atomic(kept, doc)
    return kept, record_preflight(kept, result, doc)


# -- what a cached verdict is allowed to outlive --------------------------


def validator_sha256(path=None):
    """SHA-256 of ``verify/validate_candidate.py``, read and never written.

    The same number the gate stamps into every verdict it issues. A cached
    entry whose stamp no longer matches the validator on disk is discarded
    rather than served: the gate changed, so its old answer is an opinion from
    a previous version of the rules.
    """
    return _file_digest(path or VALIDATOR_SOURCE)


def _refutation(verdict):
    """Return the board-independent half of a verdict, the random search.

    ``gates.refute`` is produced by reading the candidate and nothing else, so
    it is the only part of a verdict that survives a board that has moved on.
    Absent when the candidate failed the structural checks, because the gate
    returns before the search in that case and there is nothing to keep.
    """
    if not isinstance(verdict, dict):
        return None
    ref = (verdict.get("gates") or {}).get("refute")
    return ref if isinstance(ref, dict) and "refuted" in ref else None


def _schema_errors(doc):
    """Return schema violations in ``doc``, or None without jsonschema."""
    try:
        import jsonschema
    except ImportError:  # pragma: no cover
        return None
    schema_path = os.path.join(_ROOT, "schema", "code.schema.json")
    with open(schema_path, encoding="utf-8") as f:
        schema = json.load(f)
    return list(jsonschema.Draft202012Validator(schema).iter_errors(doc))


class VerdictCache:
    """Reuse of the one gate step that does not depend on the board.

    The first version of this cache keyed on the board as well as the
    candidate, because ``dedup`` and ``novelty`` are claims about ``codes/``
    at a point in time and serving a stale ``board_advancing`` would be
    worse than paying again. That reasoning is right and it is also what
    defeated the cache: on an active board the key went stale faster than
    candidates arrived, and the measured hit count was 7 against 366
    validations (#2314).

    So the layers are separated. ``gates.refute`` reads the candidate and
    nothing else, and on this board costs 8.3 s of the 8.4 s a warm
    validation takes; ``dedup`` and ``novelty`` read the board and cost
    0.11 s once its structural pass is memoized. Only the refutation is
    stored, every call still runs the gate, and the recomputed half is
    always current.

    What it stores is what ``verify/validate_candidate.py`` returned,
    sliced, never anything assembled here. It refuses an entry that does not
    carry the gate's own source stamp, so a hand-written dict cannot be
    planted in it, and it refuses to serve one produced by a validator that
    is no longer the validator on disk.

    Refutation is one-sided, and the entry records it that way. A refutation
    is a witness and keeps: once any attempt has found a lighter logical
    operator, every later read says refuted. "Not refuted" is only the
    absence of one, so the entry also counts the attempts behind it, and
    reusing it is a decision to trust that search rather than re-roll it.
    """

    def __init__(self, root=None):
        self.root = root or os.path.join(CANDIDATES, CACHE_DIRNAME)
        self._validator = None

    # -- the staleness condition -----------------------------------------
    def validator(self):
        """Return the validator source hash, computed once per cache object."""
        if self._validator is None:
            self._validator = validator_sha256()
        return self._validator

    def path_for(self, doc):
        """Where the entry for ``doc`` lives."""
        return os.path.join(self.root, f"{content_digest(doc)}.json")

    # -- read and write ---------------------------------------------------
    def entry(self, doc):
        """Return the stored entry for ``doc``, or None.

        None whenever anything is uncertain: no entry, a torn or unreadable
        one, one from a different validator, or a document that does not
        validate against the schema. The last case is the one that earns the
        key's freedom to ignore who packaged a candidate: the fields it drops
        are read by the gate only for their schema validity, which is
        re-checked here on the document in hand.
        """
        errs = _schema_errors(doc)
        if errs is None or errs:
            return None
        try:
            with open(self.path_for(doc), encoding="utf-8") as f:
                entry = json.load(f)
        except (OSError, ValueError):
            return None
        if entry.get("entry_version") != ENTRY_VERSION:
            return None
        if entry.get("validator_sha256") != self.validator():
            return None
        ref = entry.get("refute")
        return entry if isinstance(ref, dict) and "refuted" in ref else None

    def get(self, doc):
        """Return a reusable ``gates.refute`` block for ``doc``, or None."""
        entry = self.entry(doc)
        return entry["refute"] if entry else None

    def put(self, doc, verdict, *, refuted=True):
        """Store the refutation in ``verdict``; return its path, or None.

        Refused unless the verdict carries the source stamp of the validator
        on disk, which is what makes this a cache of the gate rather than a
        place to put a claim. Also refused for a verdict produced with
        ``refute=False``: that is the half this cache exists for, and a later
        reader would mistake the placeholder block for a real search.

        A stored refutation is never downgraded. ``attempts`` counts the
        searches behind a "not refuted", so a reader can tell one 8-second
        run from twenty.
        """
        if not refuted:
            return None
        ref = _refutation(verdict)
        if ref is None:
            return None
        stamp = (verdict.get("validator") or {}).get("source_sha256")
        if stamp != self.validator():
            return None
        prior = self.entry(doc)
        attempts = (prior or {}).get("attempts", 0) + 1
        if prior and prior["refute"].get("refuted") and not ref.get("refuted"):
            ref = prior["refute"]  # a witness found once stays found
        entry = {
            "entry_version": ENTRY_VERSION,
            "content_digest": content_digest(doc),
            "validator_sha256": self.validator(),
            "attempts": attempts,
            "run_id": run_id(),
            "stored_at": datetime.now(timezone.utc).isoformat(),
            "refute": ref,
        }
        return _write_atomic(self.path_for(doc), entry)


def _write_atomic(path, obj):
    """Write JSON so a concurrent reader sees the old file or the new one.

    Sessions read this directory while other sessions write it, and a reader
    that catches a half-written entry would either crash or, worse, parse a
    truncated verdict.
    """
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{time.monotonic_ns()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
        f.write("\n")
    try:
        os.replace(tmp, path)
    except OSError:  # pragma: no cover
        os.unlink(tmp)
        raise
    return path


def _gate():
    """Import the trusted gate, read-only, the way a session would.

    A session has the board memo pointed at the per-user directory by the
    CLI; this path is the kit's, so it applies the same default itself
    (``board_memo.apply_default``, issue #7740), and a gate in a fresh
    worktree reads the memo ``./qldpc targets`` filled instead of paying the
    structural pass again. A caller's ``QLDPC_BOARD_CACHE`` and CI are left
    alone.
    """
    import board_memo

    board_memo.apply_default()
    vdir = os.path.join(_ROOT, "verify")
    if vdir not in sys.path:
        sys.path.insert(0, vdir)
    import validate_candidate

    return validate_candidate.validate_candidate


def _with_refutation(verdict, ref):
    """Return ``verdict`` with its refutation replaced by ``ref``.

    The composition is subtractive by construction. ``verdict`` is the gate's
    own answer for the board as it is right now, computed with the search
    skipped, so its ``passed`` already carries every structural and dedup
    condition; ANDing "not refuted" on top can only clear it. There is no
    path here that turns a refusal into a pass.
    """
    out = dict(verdict)
    gates = dict(out.get("gates") or {})
    if "refute" not in gates:
        return out  # structural failure: nothing to splice
    gates["refute"] = ref
    out["gates"] = gates
    if ref.get("refuted"):
        label = f"refuted (over-claimed distance): {ref.get('detail')}"
        if label not in (out.get("labels") or []):
            out["labels"] = [label] + list(out.get("labels") or [])
        out["passed"] = False
    else:
        out["passed"] = bool(out.get("passed"))
    return out


def validate_cached(doc, *, cache=None, validator=None, seed=None, refute=True):
    """Run the gate on ``doc``, reusing an existing refutation when one applies.

    Returns ``(verdict, reused)``. The gate runs either way: ``reused`` is
    True when the random distance search was served from the cache and the
    rest of the verdict was recomputed against the board as it is now, so
    ``dedup`` and ``novelty`` are never stale and ``board_advancing`` is
    never older than this call.

    ``validator`` exists so a test can drive this without paying for a real
    confirmation; leaving it unset calls ``verify/validate_candidate.py``.
    """
    cache = VerdictCache() if cache is None else cache
    gate = validator or _gate()
    ref = cache.get(doc) if refute else None
    if ref is not None and ref.get("refuted"):
        # Refused at the door: a cached refutation stays refuted, so there is
        # nothing to re-run (issue #3619). The gate is not invoked.
        verdict = {
            "passed": False,
            "candidate": None,
            "gates": {"refute": ref},
            "labels": [f"refuted (over-claimed distance): {ref.get('detail')}"],
            "validator": {"source_sha256": cache.validator()},
        }
        return verdict, True
    if ref is not None:
        return _with_refutation(gate(doc, seed=seed, refute=False), ref), True
    verdict = gate(doc, seed=seed, refute=refute)
    try:
        cache.put(doc, verdict, refuted=refute)
    except OSError as e:  # pragma: no cover
        if e.errno not in (errno.EACCES, errno.EROFS, errno.ENOSPC):
            raise
    return verdict, False


VERDICT_SUFFIX = ".verdict.json"


def verdict_path(path):
    """Return where the gate's verdict for the candidate at ``path`` is kept.

    ``<stem>.verdict.json`` beside the candidate, so the two travel together
    and a listing of a staging directory shows which candidates have been
    gated. The suffix is two extensions deep so nothing that globs
    ``*.json`` for candidates can mistake a verdict for one: a verdict has
    no ``checks`` and fails the schema, and the name says what it is first.
    """
    base = path[: -len(".json")] if path.endswith(".json") else path
    return base + VERDICT_SUFFIX


def verifier_pin():
    """Return the trusted verifier's pin: ``qldpc_verify.validator_closure_digest()``.

    A digest of ``verify/validator_manifest.json``'s file map, the reviewed
    list of every file the gate's behaviour depends on, so it moves whenever
    the closure is re-pinned. The board memo keys on fewer pins, those of
    ``qldpc_verify.STRUCTURAL_CLOSURE``.
    """
    vdir = os.path.join(_ROOT, "verify")
    if vdir not in sys.path:
        sys.path.insert(0, vdir)
    import qldpc_verify

    return qldpc_verify.validator_closure_digest()


# What the refutation reads of a document (``heuristic_distance.estimate``:
# the code type, n, the checks and the claimed distance). A packaging path
# that rewrites provenance but leaves these alone asks the same question.
REFUTATION_KEYS = ("code_type", "n", "k", "checks", "distance")


def reusable_refutation(path, candidate, final=None):
    """Return ``(refute, info)`` from a fresh verdict beside ``path``, or ``(None, why)``.

    Lets ``./qldpc submit --no-deep`` and ``promote.py`` reuse the refutation
    search ``coordination.py gate`` already ran, and nothing else (issue
    #9071). The record at :func:`verdict_path` is used only when all of these
    hold, and is otherwise ignored so the caller runs the search:

    * its ``recorded.content_digest`` is ``content_digest(candidate)``, the
      document read from ``path`` now;
    * its ``recorded.verifier_pin`` is :func:`verifier_pin` and its
      ``validator.source_sha256`` is :func:`validator_sha256`, so the same
      pinned verifier produced it;
    * it passed and is ``submittable``, and its ``gates.refute`` is a search
      that ran (not the ``refute=False`` placeholder) and found nothing;
    * ``final``, the document the caller will file, agrees with ``candidate``
      on :data:`REFUTATION_KEYS`.

    ``why`` is None when there is no record, else the reason it was refused.
    The caller still runs the verifier's structural checks and the
    board-dependent gates on ``final``; CI runs the full gate regardless.
    """
    out = verdict_path(os.fspath(path))
    try:
        with open(out, encoding="utf-8") as f:
            rec = json.load(f)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as e:
        return None, f"{out}: unreadable ({e})"
    if not isinstance(rec, dict):
        return None, f"{out}: not a verdict record"
    recorded = rec.get("recorded") or {}
    digest = content_digest(candidate)
    ref = _refutation(rec) or {}
    problems = [
        (recorded.get("content_digest") != digest, "recorded for different candidate content"),
        (recorded.get("verifier_pin") != verifier_pin(), "recorded under a different verifier pin, or none"),
        ((rec.get("validator") or {}).get("source_sha256") != validator_sha256(), "validator source changed"),
        (rec.get("passed") is not True, "the gate did not pass it"),
        (rec.get("submittable") is not True, "not submittable"),
        (
            ref.get("refuted") is not False or not str(ref.get("detail", "")).startswith("no lighter logical in "),
            "no completed refutation search in it",
        ),
        (
            final is not None and any(final.get(k) != candidate.get(k) for k in REFUTATION_KEYS),
            "the document to file differs from the candidate in what the refutation reads",
        ),
    ]
    why = [text for bad, text in problems if bad]
    if why:
        return None, f"{out}: " + "; ".join(why)
    return ref, {"verdict": out, "digest": digest, "verifier_pin": recorded["verifier_pin"], "refute": ref}


def seed_cache_from_record(cache, doc, record_path):
    """Feed a refutation recorded beside a candidate back into the cache.

    Returns True when the cache took it. Only a refutation is fed back: a
    lighter logical found for this document is a witness and stays true,
    while a clean search in the record may have been a shallow run, which
    the record does not say. The record must be for this document (its
    ``recorded.content_digest`` matches) and ``VerdictCache.put`` still
    refuses it when the validator has changed since.
    """
    if cache.get(doc) is not None:
        return False
    try:
        with open(record_path, encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return False
    ref = _refutation(rec)
    if not ref or not ref.get("refuted"):
        return False
    if (rec.get("recorded") or {}).get("content_digest") != content_digest(doc):
        return False
    return cache.put(doc, rec) is not None


# -- the deep-verify ladder (issue #7441) ------------------------------------
#
# A screen at a thousand trials overstates the distance, and the gate's own
# refutation pass is sized for CI rather than for the depth a submission is
# held to, so a staged candidate could pass the gate and still be over-claimed
# ([[389,96,30]] tightened to d_X <= 15 under the submission pass). The gate
# command therefore runs the staged trial ladder on the candidate after the
# gate, records every rung and the lightest logical found beside the verdict,
# and marks a candidate whose corrected distance is below its claim as not
# submittable. The gate's own verdict is not touched: the ladder is the kit's
# reading, written in the same record, and a lighter logical it finds is kept
# with its support so the candidate can be re-staged at the corrected distance
# (AGENTS.md: a found witness is never lost). A CSS document is searched per
# Pauli type (the kit's ``surrogate``); a stabilizer document, which the ladder
# used to skip (the gap issue #12200 reports), is now searched by Pauli weight
# with the CI gate's own Sisyphus stage (``verify/gate_changed.py`` stage 1c),
# since minimizing one Pauli type is not the distance of a general stabilizer
# code.

DEEP_LADDER = (2_000, 20_000, 200_000, 2_000_000)
DEEP_THREADS = 4
# Without the accelerator the NumPy search is some hundred times slower, so
# the ladder stops here and the record says so rather than running for hours.
NUMPY_LADDER_CAP = 20_000


def deep_ladder(top=None):
    """Return the ladder's rungs up to ``top`` trials; ``top`` itself becomes the last rung when it is not one."""
    if top is None:
        return list(DEEP_LADDER)
    top = int(top)
    if top < 1:
        raise ValueError("--trials must be at least 1")
    rungs = [t for t in DEEP_LADDER if t <= top]
    if not rungs or rungs[-1] != top:
        rungs.append(top)
    return rungs


def _deep_search(HX, HZ, trials, seed, threads):
    """One rung: the kit's witness search on both sides (gf2_fast when built, NumPy otherwise)."""
    if _HERE not in sys.path:
        sys.path.insert(0, _HERE)
    import surrogate

    return surrogate.distance_rand_witness(HX, HZ, trials=trials, seed=seed, backend="auto", threads=threads)


def _deep_backend():
    if _HERE not in sys.path:
        sys.path.insert(0, _HERE)
    import surrogate

    return "fast" if surrogate._fast is not None else "numpy"


# The stabilizer ladder's search is the CI gate's own Sisyphus stage
# (verify/gate_changed.py stage 1c): the CSS ladder's ``surrogate`` search
# minimizes the Hamming weight of one Pauli type, which is not the distance of
# a general stabilizer code, so the ladder used to skip such a document
# (the gap issue #12200 reports). Its budget is wall-clock, not trials, so the
# rungs are multiples of the gate's stabilizer limit for the claimed d
# (gate_changed._sisyphus_code_seconds times SISYPHUS_PAULI_SHARE), each on a
# fresh seed, stopping at the first rung that finds a lighter logical as the CSS
# ladder does. The kit is the depth a submission is held to, so it runs deeper
# than CI's single search.
STAB_LADDER_MULTIPLES = (1, 2)


def _deep_stab_setup(claimed):
    """(min_n, base_seconds): the gate's stabilizer Sisyphus stage at this claimed d."""
    vdir = os.path.join(_ROOT, "verify")
    if vdir not in sys.path:
        sys.path.insert(0, vdir)
    import gate_changed as G

    return int(G.SISYPHUS_CODE_MIN_N), float(G._sisyphus_code_seconds(claimed)) * float(G.SISYPHUS_PAULI_SHARE)


def _deep_stab_propose(doc_path, claimed, seconds, seed):
    """One Sisyphus rung: ``verify/sisyphus_propose.py --code-side P``, through the gate's wrapper."""
    vdir = os.path.join(_ROOT, "verify")
    if vdir not in sys.path:
        sys.path.insert(0, vdir)
    import gate_changed as G

    return G._sisyphus_propose(doc_path, claimed, seconds, seed, code_side="P")


def _deep_stab_confirm(doc, weight, support):
    """Check a proposal the way the gate does, as its Pauli ``{"X", "Z"}`` witness, or None."""
    vdir = os.path.join(_ROOT, "verify")
    if vdir not in sys.path:
        sys.path.insert(0, vdir)
    import gate_changed as G

    n = int(doc["n"])
    A, B = G.H.stabilizer_matrices(doc)
    return G._validated_pauli(A, B, n, weight, support)


def _deep_verify_stabilizer(doc, *, claimed, trials, seed):
    """Run the staged ladder on a stabilizer document with the CI gate's own Sisyphus search.

    The CSS ladder's ``surrogate`` search minimizes the Hamming weight of one
    Pauli type, which is not the distance of a general stabilizer code, so a
    stabilizer document is searched by Pauli weight with the same Sisyphus
    stage the gate runs in CI (``verify/gate_changed.py`` stage 1c, the gap
    issue #12200 reports): a candidate the local ladder passes is one CI's own
    search passed.
    The budget is wall-clock, not trials, so the rungs are multiples of the
    gate's stabilizer limit for the claimed d and ``trials`` does not apply.
    The witness is the Pauli ``{"X", "Z"}`` dict the gate keeps.
    """
    n = int(doc["n"])
    min_n, base = _deep_stab_setup(claimed)
    if n < min_n or claimed <= 1:
        return {
            "status": "skipped",
            "reason": (
                f"the Sisyphus stage does not run below {min_n} qubits or at a claimed d of 1, "
                "as in CI (verify/gate_changed.py stage 1c)"
            ),
            "screened_d": claimed,
            "corrected_d": claimed,
            "rungs": [],
            "witness": None,
            "submittable": True,
        }
    rungs = [base * m for m in STAB_LADDER_MULTIPLES]
    base_seed = int(seed) if seed is not None else 0
    best, witness, rows = claimed, None, []
    with tempfile.TemporaryDirectory() as td:
        doc_path = os.path.join(td, f"{n}-{int(doc['k'])}-{claimed}.json")
        with open(doc_path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        for i, secs in enumerate(rungs):
            t0 = time.monotonic()
            rung_seed = base_seed + 1_000_003 * i
            rec = _deep_stab_propose(doc_path, claimed, secs, rung_seed)
            lightest = rec.get("lightest")
            weight = int(lightest) if lightest is not None else None
            rows.append(
                {
                    "seconds": round(float(secs), 1),
                    "weight": weight,
                    "side": "P" if weight is not None else "",
                    "steps": int(rec.get("steps") or 0),
                    "elapsed": round(time.monotonic() - t0, 2),
                }
            )
            if weight is not None and weight < best:
                held = _deep_stab_confirm(doc, weight, rec.get("witness"))
                if held is None:
                    continue  # a proposal the pinned stack refuses is not a find
                best = weight
                # The rung's budget, seed and tool travel with the witness, so a
                # re-staged candidate can record the depth it was found at
                # (issue #11938). Sisyphus reports the shots it spent (``steps``)
                # and the wall clock it was given, so the witness carries both:
                # ``trials`` is the sample budget ``witness_provenance`` reads,
                # ``seconds`` is the wall-clock rung. A stabilizer logical is one
                # Pauli, kept as its two blocks, under the entry's single side "P".
                witness = {
                    "side": "P",
                    "weight": weight,
                    "support": held,
                    "trials": int(rec.get("steps") or 0),
                    "seconds": round(float(secs), 1),
                    "seed": rung_seed,
                    "tool": f"verify/sisyphus_propose.py --code-side P (sisyphus-qec {rec.get('version')})",
                }
                break
    out = {
        "status": "ran",
        "backend": "sisyphus",
        "screened_d": claimed,
        "corrected_d": best,
        "rungs": rows,
        "witness": witness,
        "submittable": best >= claimed,
    }
    if not out["submittable"]:
        out["reason"] = (
            f"the Sisyphus ladder found a weight-{best} Pauli logical at {rows[-1]['seconds']:.0f} s, "
            f"below the claimed d = {claimed}; re-stage the candidate at the corrected distance with this witness"
        )
    return out


def deep_verify(doc, *, trials=None, seed=None, threads=DEEP_THREADS):
    """Run the staged trial ladder on a candidate and return the kit's reading of its distance.

    The record carries ``screened_d`` (the claim), ``corrected_d`` (the
    lightest logical any rung found, or the claim), one row per rung run
    (``trials``, ``weight`` or None, ``side``, ``seconds``), the lighter
    witness when there is one (``side``, ``weight``, ``support``), and
    ``submittable``: False exactly when a rung found a logical lighter than
    the claim. The ladder stops at the first such rung; nothing deeper could
    make the claim true again. A CSS document is searched per Pauli type with
    the kit's ``surrogate`` search; a stabilizer document by Pauli weight with
    the CI gate's own Sisyphus stage (the gap issue #12200 reports), whose
    budget is wall-clock
    rather than trials (``trials`` does not apply there), since the CSS search
    minimizes one type and would count a Y twice. On a CSS document ``trials``
    caps the ladder (:func:`deep_ladder`); without the accelerator it is capped
    at ``NUMPY_LADDER_CAP`` and the record says so.
    """
    claimed = int((doc.get("distance") or {}).get("d"))
    checks = doc.get("checks") or {}
    if "S" in checks or "X" not in checks:
        return _deep_verify_stabilizer(doc, claimed=claimed, trials=trials, seed=seed)
    vdir = os.path.join(_ROOT, "verify")
    if vdir not in sys.path:
        sys.path.insert(0, vdir)
    from qldpc_verify import _matrix

    n = int(doc["n"])
    HX, HZ = _matrix(checks["X"], n), _matrix(checks["Z"], n)
    backend = _deep_backend()
    rungs = deep_ladder(trials)
    capped = False
    if backend == "numpy" and rungs[-1] > NUMPY_LADDER_CAP:
        rungs = [t for t in rungs if t <= NUMPY_LADDER_CAP] or [NUMPY_LADDER_CAP]
        capped = True
    base_seed = int(seed) if seed is not None else 0
    best, witness, rows = claimed, None, []
    for i, t in enumerate(rungs):
        t0 = time.monotonic()
        rung_seed = base_seed + 1_000_003 * i
        found = _deep_search(HX, HZ, t, rung_seed, threads)
        weight = int(found.weight) if found and found.weight != float("inf") else None
        rows.append(
            {
                "trials": t,
                "weight": weight,
                "side": found.side if found else "",
                "seconds": round(time.monotonic() - t0, 2),
            }
        )
        if weight is not None and weight < best:
            best = weight
            # The rung's budget, seed and tool travel with the witness, so a
            # re-staged candidate can record the depth it was found at
            # (issue #11938).
            witness = {
                "side": found.side,
                "weight": weight,
                "support": [int(q) for q in found.support],
                "trials": t,
                "seed": rung_seed,
                "tool": f"research/kit/surrogate.distance_rand_witness ({backend})",
            }
            break
    out = {
        "status": "ran",
        "backend": backend,
        "screened_d": claimed,
        "corrected_d": best,
        "rungs": rows,
        "witness": witness,
        "submittable": best >= claimed,
    }
    if capped:
        out["note"] = (
            f"verify/gf2_fast is not built, so the ladder stopped at {NUMPY_LADDER_CAP:,} trials; "
            "build it (make fast) for the full ladder"
        )
    if not out["submittable"]:
        out["reason"] = (
            f"the ladder found a weight-{best} {witness['side']} logical at {rows[-1]['trials']:,} trials, "
            f"below the claimed d = {claimed}; re-stage the candidate at the corrected distance with this witness"
        )
    return out


def _restage_provenance(dist, side, other, other_val, old_d, wit, reading):
    """Bring ``witness_provenance`` in line with what the ladder showed (issue #11938).

    The tightened side's witness was found at the rung's budget, and that
    rung kept the lightest logical it saw, so nothing lighter turned up in
    those trials: ``found_at_samples`` and ``survived_samples`` are both the
    rung's trials, whatever the old witness had survived. The other side is
    raised only as far as the ladder proves: each rung reports the lighter of
    the two sides, so the rungs before the tightening one found nothing below
    the old claim on either side, which bounds the other side only when its
    value is that claim. A side with no provenance block is left without one,
    since ``found_by`` cannot be invented here.
    """
    trials = wit.get("trials")
    prov = dist[side].get("witness_provenance")
    if trials and isinstance(prov, dict):
        prov = dict(prov)
        prov["found_at_samples"] = int(trials)
        prov["survived_samples"] = int(trials)
        prov["date"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if wit.get("tool"):
            prov["tool"] = str(wit["tool"])[:80]
        if wit.get("seed") is not None:
            prov["seeds"] = [int(wit["seed"])]
        dist[side]["witness_provenance"] = prov
    if other is None:
        return  # a stabilizer entry has one side ("P"), so no other side to bound
    other_prov = (dist.get(other) or {}).get("witness_provenance")
    rungs = list((reading or {}).get("rungs") or [])[:-1]
    earlier = [int(r["trials"]) for r in rungs if r.get("weight") is None or int(r["weight"]) >= old_d]
    if other_val == old_d and earlier and isinstance(other_prov, dict):
        other_prov = dict(other_prov)
        before = int(other_prov.get("survived_samples") or 0)
        other_prov["survived_samples"] = max(before, *earlier)
        if other_prov["survived_samples"] > before:
            if _HERE not in sys.path:
                sys.path.insert(0, _HERE)
            import side_depth

            side_depth.mark_settled(other_prov, "the kit's deep ladder")
        dist[other]["witness_provenance"] = other_prov


def restage_tightened(path, doc, reading):
    """Build and stage a tightened candidate document when the ladder beat ``doc``'s claim.

    Preserves the lighter witness, updates ``distance[side]`` and ``distance.d``
    (and updates a leading ``[[n,k,old_d]]`` prefix in ``name``), saves to a
    non-colliding path beside ``path`` via :func:`unique_path`, and returns the
    written path (or None when ``reading`` holds no lighter witness).
    """
    wit = (reading or {}).get("witness")
    if not wit or not wit.get("side") or not wit.get("support"):
        return None
    side = str(wit["side"])
    weight = int(wit["weight"])
    support = wit["support"]
    updated = json.loads(json.dumps(doc))
    dist = updated.get("distance") or {}
    if side not in dist or not isinstance(dist[side], dict):
        return None
    old_d = int(dist.get("d", weight))
    if isinstance(support, dict):
        # A stabilizer logical is one Pauli (both blocks) under the entry's
        # single side, as the verifier reads it; a CSS side is a flat support.
        dist[side]["witness"] = {
            "X": sorted(int(q) for q in support.get("X") or []),
            "Z": sorted(int(q) for q in support.get("Z") or []),
        }
    else:
        dist[side]["witness"] = sorted(int(q) for q in support)
    dist[side]["value"] = weight
    dist[side]["confidence"] = "upper_bound"
    if side == "P":
        _restage_provenance(dist, side, None, None, old_d, wit, reading)
        new_d = weight
    else:
        other = "Z" if side == "X" else "X"
        other_val = int((dist.get(other) or {}).get("value", weight))
        _restage_provenance(dist, side, other, other_val, old_d, wit, reading)
        new_d = min(weight, other_val)
    dist["d"] = new_d
    updated["distance"] = dist
    name = str(updated.get("name") or "")
    prefix = f"[[{updated['n']},{updated['k']},{old_d}]]"
    if name.startswith(prefix):
        updated["name"] = f"[[{updated['n']},{updated['k']},{new_d}]]" + name[len(prefix) :]
    stem = f"{updated['n']}-{updated['k']}-{new_d}.json"
    dest = unique_path(os.path.join(os.path.dirname(os.path.abspath(path)), stem), updated)
    _write_atomic(dest, updated)
    # Preserve sibling recipe manifest if one traveled with the candidate.
    src_recipe = os.path.splitext(path)[0] + ".recipe.json"
    if os.path.isfile(src_recipe):
        dst_recipe = os.path.splitext(dest)[0] + ".recipe.json"
        if not os.path.exists(dst_recipe):
            with open(src_recipe, encoding="utf-8") as rf:
                _write_atomic(dst_recipe, json.load(rf))
    return dest


def gate_and_record(
    path,
    *,
    seed=None,
    refute=True,
    cache=None,
    validator=None,
    preflight=True,
    deep=True,
    trials=None,
    threads=DEEP_THREADS,
    restage_on_tighten=False,
):
    """Run the gate on the candidate at ``path`` and keep the verdict beside it.

    Returns ``(verdict, out_path)``. The verdict is the gate's own, obtained
    through :func:`validate_cached` so a refutation already found for this
    candidate is reused, and it is written in full to :func:`verdict_path`
    with the run id and time stamped on. That file is the artifact
    ``AUTORESEARCH.md`` asks for next to every staged candidate (issue
    #2781): the documented ``python verify/validate_candidate.py <path>``
    prints the verdict and writes nothing, so a verdict that was only ever
    on stdout is gone when the session is, which is the same loss as a
    dropped witness. The cache under ``.verdicts/`` is not that artifact:
    it keeps one slice, by digest, and may be emptied at any time.

    ``verify/`` is untouched. This is a caller that persists what the gate
    returned, not a change to what it returns.

    Two things happen before the gate (issue #3616). With ``preflight``
    (the default) the document is run through ``prescreen.preflight``, the
    verifier's structural half, and a document it fails is not gated:
    the report is written to :func:`preflight_path`, no verdict is written
    because none was produced, and :class:`PreflightFailure` is raised with
    the failed checks in the verifier's words. The gate would have refused
    the document on the same checks, after spending the random search on
    it whenever its witnesses verify. Then a refutation already recorded in
    the verdict file beside the candidate is fed back into the cache when
    the cache has lost it, so the search is not run again for a lighter
    logical that an earlier run already found.

    With ``deep`` (the default) the staged trial ladder runs after the gate
    (:func:`deep_verify`, issue #7441) and its reading is written into the
    record as ``deep_verify``; ``submittable`` in the record is the gate's
    ``passed`` and the ladder's verdict together. ``trials`` caps the ladder.
    Without ``deep`` the record carries ``deep_verify: {"status": "skipped"}``
    so the skipped ladder is visible (issue #7720), and ``submittable`` is
    the gate's ``passed`` alone. The returned verdict is the gate's own
    either way.
    """
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if preflight:
        result = _preflight(doc, staged=is_staged(path))
        if not result["ok"]:
            report = record_preflight(path, result, doc)
            raise PreflightFailure(result, (report,), path=path, what="not gated")
    cache = VerdictCache() if cache is None else cache
    seed_cache_from_record(cache, doc, verdict_path(path))
    verdict, reused = validate_cached(doc, cache=cache, validator=validator, seed=seed, refute=refute)
    out = verdict_path(path)
    record = dict(verdict)
    record["recorded"] = {
        "candidate": os.path.basename(path),
        "content_digest": content_digest(doc),
        "refutation_reused": bool(reused),
        "verifier_pin": verifier_pin(),
        "run_id": run_id(),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    submittable = bool(verdict.get("passed"))
    if deep and submittable:
        reading = deep_verify(doc, trials=trials, seed=seed, threads=threads)
        if restage_on_tighten and not reading.get("submittable", True):
            restaged = restage_tightened(path, doc, reading)
            if restaged is not None:
                reading["restaged_path"] = restaged
                if int(reading["corrected_d"]) >= 2:
                    t_verdict, t_out = gate_and_record(
                        restaged,
                        seed=seed,
                        refute=refute,
                        cache=cache,
                        validator=validator,
                        preflight=preflight,
                        deep=False,
                        restage_on_tighten=False,
                    )
                    reading["restaged_verdict_path"] = t_out
                    reading["restaged_board_advancing"] = bool(
                        (t_verdict.get("gates") or {}).get("novelty", {}).get("board_advancing")
                    )
        record["deep_verify"] = reading
        submittable = submittable and bool(reading.get("submittable", True))
    elif submittable:
        # The ladder was asked for and not run: say so in the record, or the
        # verdict reads as if the candidate had been checked at depth
        # (issue #7720). submittable is then the gate's passed alone.
        record["deep_verify"] = {
            "status": "skipped",
            "reason": "deep=False (--no-deep): the deep-verify ladder was not run; "
            "submittable is the gate's passed alone",
            "submittable": True,
        }
    record["submittable"] = submittable
    _write_atomic(out, record)
    return verdict, out


def _main(argv):
    """Run the module as a command.

    With no arguments it prints this run's identity. ``gate <path>`` gates a
    staged candidate and writes the verdict beside it, exit 0 iff passed. A
    candidate the gate's verify step would refuse is not gated: the
    verifier's report is printed and written to ``<path>.preflight.json``
    instead of a verdict, exit 1.
    """
    if argv and argv[0] == "gate":
        import argparse

        ap = argparse.ArgumentParser(prog="python research/kit/coordination.py gate")
        ap.add_argument("candidate")
        ap.add_argument("--trials", type=int, default=None, help="cap the deep-verify ladder at this many trials")
        ap.add_argument("--no-deep", action="store_true", help="skip the deep-verify ladder")
        ap.add_argument(
            "--restage-on-tighten",
            action="store_true",
            help="if the deep ladder finds a lighter logical, auto-stage the tightened candidate and re-check novelty",
        )
        ap.add_argument("--seed", type=int, default=None)
        try:
            a = ap.parse_args(argv[1:])
        except SystemExit:
            return 2
        try:
            verdict, out = gate_and_record(
                a.candidate,
                seed=a.seed,
                deep=not a.no_deep,
                trials=a.trials,
                restage_on_tighten=a.restage_on_tighten,
            )
        except PreflightFailure as e:
            print(json.dumps(e.result, indent=2))
            print(e, file=sys.stderr)
            return 1
        print(json.dumps(verdict, indent=2))
        print(f"verdict written to {out}", file=sys.stderr)
        with open(out, encoding="utf-8") as f:
            record = json.load(f)
        reading = record.get("deep_verify")
        if reading and reading.get("status") == "skipped":
            print(
                "deep verify: SKIPPED (--no-deep); the verdict is the gate's alone and the claim was not "
                "checked at depth; run without --no-deep, or ./qldpc submit, before filing",
                file=sys.stderr,
            )
        if reading and reading.get("status") == "ran":
            print(
                f"deep verify: claimed d = {reading['screened_d']}, ladder "
                + ", ".join(
                    f"{r['trials']:,} -> {r['weight'] if r['weight'] is not None else 'none'}" for r in reading["rungs"]
                )
                + f"; corrected d = {reading['corrected_d']}; "
                + ("submittable" if reading["submittable"] else "NOT submittable: " + reading["reason"]),
                file=sys.stderr,
            )
            if reading.get("note"):
                print(f"deep verify: {reading['note']}", file=sys.stderr)
        return 0 if record.get("submittable") else 1
    _cache = VerdictCache()
    print(f"run_id       {run_id()}")
    print(f"staging      {staging_dir(create=False)}")
    print(f"verdicts     {_cache.root}")
    print(f"validator    {_cache.validator()[:16]}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
