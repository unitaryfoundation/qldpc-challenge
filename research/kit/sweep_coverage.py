#!/usr/bin/env python3
"""Committed evidence for a distributed, screen-only board sweep (Tier 0).

The problem this solves
-----------------------
A sweep of the board's unscreened ``(parent, family)`` frontier runs for days
on machines nobody operates, and its coverage lives in ``research/campaigns/
<id>/ledger.json`` and ``sweep-state/``. Those are *working output*: gitignored,
machine-local, and never the audit trail. So a second volunteer, or the same
one a week later, cannot tell what was already searched without re-paying for
it, and no reviewer can see which regions a claimed sweep actually covered.

The design
----------
A run writes one **coverage record** into ``research/campaigns/<id>/runs/
<run-id>.json``. Volunteer PRs of those files are the distributed evidence;
``research/audits/sweep_coverage_check.py`` is the CI arithmetic over the union
of them; and a winner is re-verified by the trusted gate, unchanged.

Two properties make it compact and checkable rather than a bulk dump:

* **The record pins its parents, and the region space follows.** A sweep's
  parents are the board entries a *constructor* could rebuild from, which is a
  property of ``code-calculus`` (its reconstruction machinery, GAP tables and
  construction-text parsing) and not of the board document. CI has no
  ``code-calculus``, so it cannot recompute eligibility, and a record that made
  CI guess would be unchecked exactly where it matters. The record therefore
  carries the parent **slugs** it drew, and the universe is those slugs x the
  families, in a canonical order CI derives from the board at the pinned
  ``board_commit`` (:func:`universe`). Every pinned slug must resolve to a board
  entry with a usable ``n`` at that commit (:func:`check_record`), so a record
  cannot pin a parent that is not there, or one the universe would silently drop.
* **The covered set is index ranges, with a list fallback.** Within a run's own
  parent set, an easy-first 2,000-region run is a handful of ranges and a
  whole-space run is a few, and :func:`encode_regions` falls back to the list
  whenever ranges would be larger, so the encoding is never worse than the
  plain list. The parents are carried as slugs (unavoidably one line each, and
  the smallest faithful anchor), the covered set as ranges over them.

What a record is *not*
----------------------
It admits nothing. It records that regions were searched and at what depth, and
names the staged candidates a run produced; a candidate becomes a code only when
``verify/validate_candidate.py`` says so, and only a human files a PR. The
checker re-runs that gate on every cited winner and refuses a record whose
winner it cannot reproduce.
"""

import hashlib
import json
import os

__all__ = [
    "RECORD_FORMAT",
    "RECORD_VERSION",
    "canonical_order",
    "universe",
    "encode_regions",
    "decode_regions",
    "coverage_digest",
    "build_record",
    "load_record",
    "save_record",
    "check_record",
]

RECORD_FORMAT = "qldpc/sweep-coverage"
RECORD_VERSION = 1

# The sweep's own families, in the board's vocabulary. A record names its
# families because the universe depends on them: adding one changes every
# index, which is why a record is keyed by the family list it was built under.
DEFAULT_FAMILIES = (
    "C-ADD-CHECK",
    "C-DELETE-CHECK",
    "E-EXTEND",
    "E-GRAFT",
    "E-PEEL",
    "E-PUNCTURE",
    "E-SPLIT",
    "P-REBASE",
)


def _parent_n(entry):
    """Return a board entry's blocklength ``n``, or None when it is not usable as a parent."""
    n = entry.get("n")
    return int(n) if isinstance(n, int) else None


def canonical_order(parents, families=DEFAULT_FAMILIES, slugs=None):
    """Return the deterministic region order a record's indices refer to.

    ``parents`` maps a board slug to its entry document (as read from
    ``codes/<slug>.json`` at ``board_commit``). ``slugs`` restricts the order to
    a record's own parents; ``None`` uses every parent with a usable ``n``. The
    order is ``(n, family, slug)``: blocklength first, because the sweep is
    easy-first so the cheap regions share a prefix and collapse to few ranges,
    then the family, then the slug, both plain string sorts. It is a pure
    function of the pinned board, the family list, and the parent set, so CI
    recomputes it and never trusts a record's own numbering.
    """
    use = sorted(parents) if slugs is None else sorted(set(slugs))
    rows = []
    for slug in use:
        if slug not in parents:
            continue
        n = _parent_n(parents[slug])
        if n is None:
            continue
        for family in sorted(families):
            rows.append((n, family, slug, "%s|%s" % (family, slug)))
    rows.sort(key=lambda r: (r[0], r[1], r[2]))
    return [r[3] for r in rows]


def universe(parents, families=DEFAULT_FAMILIES, slugs=None):
    """Return the region keys and their index map, for a parent set and family list."""
    keys = canonical_order(parents, families=families, slugs=slugs)
    return keys, {k: i for i, k in enumerate(keys)}


def _ranges_from_indices(indices):
    """Collapse sorted indices into half-open ``[lo, hi)`` ranges.

    Duplicates are collapsed first: ``[2, 2]`` is one index, not two, and a
    naive merge would emit the overlapping ``[[2, 3], [2, 3]]``.
    """
    out = []
    for i in sorted(set(indices)):
        if out and i == out[-1][1]:
            out[-1][1] = i + 1
        else:
            out.append([i, i + 1])
    return out


def encode_regions(region_keys, index):
    """Encode covered region keys compactly, as ranges or (when smaller) a list.

    Returns ``{"ranges": [[lo, hi), ...]}`` or ``{"keys": [...]}``: whichever
    serialises smaller. A key not in ``index`` is an error the caller must fix
    (a record can only cover regions of its own pinned universe), so it is
    reported rather than silently dropped. A repeated key is a single region.
    """
    known = set(index)
    region_keys = set(region_keys)
    missing = [k for k in region_keys if k not in known]
    if missing:
        raise ValueError("region not in universe: %s" % (missing[0],))
    ranges = _ranges_from_indices(index[k] for k in region_keys)
    as_ranges = {"ranges": ranges}
    as_keys = {"keys": sorted(region_keys)}
    return (
        as_ranges
        if len(json.dumps(as_ranges, separators=(",", ":"))) <= len(json.dumps(as_keys, separators=(",", ":")))
        else as_keys
    )


def decode_regions(encoded, canon):
    """Return the covered region keys an encoded set stands for, given the canonical order.

    Accepts either form :func:`encode_regions` may emit, but exactly one: a
    document carrying both is ambiguous (the two could disagree) and is refused
    rather than resolved by a pick. An out-of-range index is an error, not a
    quiet truncation: a record that points past its universe is malformed and
    the checker must say so.
    """
    keys = set()
    has_ranges, has_keys = "ranges" in encoded, "keys" in encoded
    if has_ranges and has_keys:
        raise ValueError("encoded regions carry both 'ranges' and 'keys'; exactly one is expected")
    if has_ranges:
        for lo, hi in encoded["ranges"]:
            if not (0 <= lo <= hi <= len(canon)):
                raise ValueError("range [%d,%d) outside universe of %d" % (lo, hi, len(canon)))
            keys.update(canon[lo:hi])
    elif has_keys:
        known = set(canon)
        for k in encoded["keys"]:
            if k not in known:
                raise ValueError("region not in universe: %s" % (k,))
            keys.add(k)
    else:
        raise ValueError("encoded regions carry neither 'ranges' nor 'keys'")
    return keys


def coverage_digest(region_keys):
    """Return a stable sha256 over a covered set, order-independent.

    Carried so two records claiming the same coverage can be seen to agree
    without either being trusted, and so a run's coverage can be quoted in a
    summary by digest.
    """
    h = hashlib.sha256()
    for k in sorted(region_keys):
        h.update(k.encode())
        h.update(b"\n")
    return h.hexdigest()


def build_record(
    run,
    *,
    parents,
    board_commit,
    code_calculus_commit,
    families=DEFAULT_FAMILIES,
    covered,
    winners=(),
    seed=None,
    trials=None,
    max_weight=None,
    max_n=None,
    script_sha256=None,
    trusted_manifest_sha256=None,
    started=None,
    finished=None,
):
    """Assemble a coverage record, substituting the compact region encoding.

    ``parents`` is the ``{slug: doc}`` board read at ``board_commit``. The
    record pins the slugs it drew (the anchor CI re-checks against that board)
    and encodes ``covered`` as ranges over the canonical order of
    ``parents x families``.

    ``covered`` is an iterable of region keys (``family|slug``) this run
    screened to completion. ``winners`` is an iterable of
    ``{candidate, n, k, d, w, verdict}`` rows, each ``candidate`` a path, in
    this PR's tree, to the staged candidate the run produced; the checker
    re-runs the gate on those and refuses a record it cannot reproduce.
    """
    parent_slugs = sorted(s for s in parents if _parent_n(parents[s]) is not None)
    canon, index = universe(parents, families=families, slugs=parent_slugs)
    # Deduplicated: a repeated key is one region, and the recorded count and
    # digest must describe the set the encoding stands for, not the input list.
    covered = sorted(set(covered))
    rec = {
        "format": RECORD_FORMAT,
        "version": RECORD_VERSION,
        "run": run,
        "pins": {
            "board_commit": board_commit,
            "code_calculus_commit": code_calculus_commit,
            "families": list(families),
            # The parent anchor is the one part that cannot be derived: a
            # recorded list of ~1,800 slugs would be ~1,800 lines, which is a
            # bulk dump, so it is carried as one comma-joined string and split
            # back by the checker. It stays self-contained (no shared file and
            # no second artifact to keep in step).
            "parents": ",".join(parent_slugs),
            "parents_count": len(parent_slugs),
        },
        "regions": encode_regions(covered, index),
        "covered_count": len(covered),
        "covered_digest": coverage_digest(covered),
        "winners": [dict(w) for w in winners],
    }
    pins = rec["pins"]
    for name, value in (
        ("seed", seed),
        ("trials", trials),
        ("max_weight", max_weight),
        ("max_n", max_n),
        ("started", started),
        ("finished", finished),
        ("script_sha256", script_sha256),
        ("trusted_manifest_sha256", trusted_manifest_sha256),
    ):
        if value is not None:
            pins[name] = value
    return rec


def pinned_parents(pins):
    """Return the parent slugs a record pins, from either the string or the list form.

    The anchor is written as one comma-joined string (:func:`build_record`) so a
    record is a few lines rather than ~1,800, but a list is read too, so an
    older or hand-written record is not refused for its shape.
    """
    parents = (pins or {}).get("parents")
    if parents is None:
        return None
    if isinstance(parents, str):
        return [s for s in parents.split(",") if s]
    return [str(s) for s in parents]


def load_record(path):
    """Load the record at ``path``; raise ``ValueError`` when it is not one."""
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    if doc.get("format") != RECORD_FORMAT:
        raise ValueError("not a sweep coverage record: %r" % (doc.get("format"),))
    if doc.get("version") != RECORD_VERSION:
        raise ValueError("unsupported record version %r" % (doc.get("version"),))
    return doc


def save_record(doc, path):
    """Write a record atomically, so a kill leaves any older file intact."""
    import tempfile

    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def check_record(doc, *, parents, board_commit, families=None):
    """Return the ways a record fails to hold up, empty when it does.

    This is the record-local half of the CI check: the pins agree with each
    other, every covered index is inside the universe the pins imply, the
    declared count and digest match the decoded set, and no region appears
    twice. Cross-record arithmetic (a region two runs both claim) belongs to
    :func:`check_union`, which sees more than one record.

    ``parents`` is the board as read at ``board_commit``; the caller is
    responsible for having verified that the read actually happened at that
    commit.
    """
    problems = []
    pins = doc.get("pins") or {}
    if pins.get("board_commit") != board_commit:
        problems.append("record pins board_commit %s, checked against %s" % (pins.get("board_commit"), board_commit))
    rec_families = pins.get("families")
    if families is not None and list(families) != list(rec_families or []):
        problems.append("record families %r do not match the checker's %r" % (rec_families, list(families)))
    use_families = rec_families or families or DEFAULT_FAMILIES
    parent_slugs = pinned_parents(pins)
    if parent_slugs is not None:
        missing = [s for s in parent_slugs if s not in parents]
        for slug in missing[:10]:
            problems.append("pinned parent codes/%s.json is not at %s" % (slug, board_commit[:12]))
        # A pinned slug that IS on the board but whose entry has no usable ``n``
        # would be dropped by ``canonical_order`` and quietly shrink the
        # universe, mis-indexing every covered region. Refuse it instead: the
        # universe a record's indices mean must be the one its pins imply.
        unusable = [s for s in parent_slugs if s in parents and _parent_n(parents[s]) is None]
        for slug in unusable[:10]:
            problems.append("pinned parent codes/%s.json at %s has no usable 'n'" % (slug, board_commit[:12]))
    if parent_slugs is not None and pins.get("parents_count") not in (None, len(parent_slugs)):
        problems.append("parents_count %r but %d parents pinned" % (pins.get("parents_count"), len(parent_slugs)))
    canon, _ = universe(parents, families=use_families, slugs=parent_slugs)
    try:
        covered = decode_regions(doc.get("regions") or {}, canon)
    except ValueError as e:
        problems.append("regions do not decode: %s" % (e,))
        return problems
    if doc.get("covered_count") != len(covered):
        problems.append("covered_count %r but %d regions decode" % (doc.get("covered_count"), len(covered)))
    if doc.get("covered_digest") != coverage_digest(covered):
        problems.append("covered_digest does not match the decoded regions")
    return problems


def check_union(records):
    """Cross-record arithmetic over a set of *decoded* runs.

    ``records`` is an iterable of ``(run_id, covered_keys)``. Returns the ways
    the union fails to be arithmetic: a region two runs both claim, or a run id
    seen twice. A shared region is not corruption in the world, but it is for a
    coverage claim, because both runs would have paid for the same screen and a
    reader summing the counts would double it, so the checker refuses rather
    than resolving it silently.
    """
    problems = []
    by_region = {}
    seen_runs = {}
    for run_id, covered in records:
        if run_id in seen_runs:
            problems.append("run id %s appears twice" % (run_id,))
        seen_runs[run_id] = True
        for key in covered:
            if key in by_region:
                problems.append("region %s claimed by both %s and %s" % (key, by_region[key], run_id))
            else:
                by_region[key] = run_id
    return problems
