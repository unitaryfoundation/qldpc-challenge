"""A board summary read off the entries' JSON, for read-only triage (issue #9072).

``./qldpc targets`` and the other triage readers need n, k, d, w, the weight
and locality classes, the family and the certificate tier of each entry. The
CLI used to get them from the site loader, which runs the verifier's
structural pass over every file in ``codes/``: about 0.085 s an entry, so a
machine or a worktree whose verifier memo is cold (a fresh clone, a new CI
runner, any change to the validation closure) waits minutes to print a table
of numbers that are already in the files.

This module reads those numbers from the files and does no GF(2) work. The
weight and locality classes come from the verifier's own helpers
(``generator_supports``, ``weight_class_of``, ``layout_measures``,
``locality_class_for``), the same ones ``qldpc_verify.comparison_report``
uses, so they are the values a full report carries. ``d`` is the claimed
distance, which is the earned one for every entry that passes verification,
and every entry on ``main`` did.

It is advisory and never trust-critical. It does not verify anything: an
entry that would fail verification is listed here and left off the site.
Nothing that gates, refuses, or labels novelty may read it; those keep
calling the verifier.

Each row is cached on disk by the sha256 of the entry's bytes and of its
certificate's bytes, under ``$XDG_CACHE_HOME/qldpc/boardindex`` (beside
``board_memo``'s directory), so a changed file is recomputed and the rest are
read back. ``QLDPC_BOARD_INDEX`` overrides the directory and an empty value
turns the disk cache off. The cache is plain JSON.
"""

import hashlib
import json
import math
import os
import sys
import tempfile
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if os.path.join(ROOT, "verify") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "verify"))

import qldpc_verify as qv  # noqa: E402

ENV = "QLDPC_BOARD_INDEX"

# Bump when a row's fields or their derivation change: old rows are then ignored.
VERSION = 1


def cache_dir():
    """Return the index directory, or None when ``QLDPC_BOARD_INDEX`` is set empty."""
    chosen = os.environ.get(ENV)
    if chosen is not None:
        return chosen or None
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "qldpc", "boardindex")


def _cache_path(directory):
    return os.path.join(directory, f"index-v{VERSION}.json")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _cert_tier(cert, doc):
    """'exact' when an exact certificate agrees with the entry's distance, else 'ub' (site/build.py's rule)."""
    if not cert or not cert.get("d_exact"):
        return "ub"
    dist = doc["distance"]
    if cert.get("d") is not None and cert["d"] != dist["d"]:
        return "ub"
    for side in ("X", "Z", "P"):
        cv = ((cert.get("sides") or {}).get(side) or {}).get("value")
        dv = (dist.get(side) or {}).get("value")
        if cv is not None and dv is not None and cv != dv:
            return "ub"
    return "exact"


# locality_class_for's spacing test: two distinct sites closer than this fail it
_SPACING = 1.0 - 1e-9


def _min_spacing(sites):
    """Return the smallest distance under ``_SPACING`` between two distinct sites, else inf.

    ``locality_class_for`` only asks whether the spacing is at least
    ``_SPACING``; the verifier's ``layout_measures`` answers by measuring every
    pair with ``math.dist``, which was most of a cold summary. Numpy keeps the
    pairs whose squared distance is under the bar plus 1e-9, a margin far above
    its rounding, so every failing pair is kept and a lattice's unit spacings
    are not; ``math.dist`` then measures the kept pairs, so the comparison comes
    out as the verifier's does.
    """
    import numpy as np

    pts = np.asarray(sites, dtype=float)
    best = math.inf
    limit = _SPACING**2 + 1e-9
    for start in range(0, len(pts), 512):
        block = pts[start : start + 512]
        d2 = ((block[:, None, :] - pts[None, :, :]) ** 2).sum(axis=2)
        for i, j in zip(*np.nonzero(d2 < limit)):
            if start + i < j:
                best = min(best, math.dist(sites[start + i], sites[j]))
    return best


def _locality_class(doc, supports):
    """Return the locality class ``comparison_report`` computes, deciding the cheap conditions first.

    The verifier measures the whole layout and then classifies it. A layout
    that is not planar, stacks more qubits on a site than it has layers, has
    more layers than any class allows, or has a check wider than the largest
    radius cap is unrestricted whatever else it measures, so those are tested
    first and the measuring stops at the first check over the largest cap.
    """
    loc = doc.get("locality")
    if loc is None:
        return "unrestricted"
    coords = loc["coordinates"]
    dims = {len(c) for c in coords}
    if len(coords) != doc["n"] or len(dims) != 1:
        return "unrestricted"
    dim, layers = next(iter(dims)), loc.get("layers", 1)
    mult = Counter(tuple(c) for c in coords)
    max_mult = max(mult.values())
    if dim != 2 or max_mult > layers or layers > max(m for _, m, _ in qv.LOCALITY_CLASSES):
        return "unrestricted"
    widest = max(cap for _, _, cap in qv.LOCALITY_CLASSES) + 1e-9
    radius = 0.0
    for s in supports:
        ps = [coords[q] for q in s]
        radius = max(radius, max((math.dist(a, b) for a in ps for b in ps), default=0.0))
        if radius > widest:
            return "unrestricted"
    return qv.locality_class_for(dim, layers, radius, max_mult, _min_spacing(sorted(mult)))


def summarize(slug, doc, cert=None):
    """Return one entry's summary row from its document and certificate; no verification."""
    stab = qv.is_stabilizer(doc)
    dist = doc["distance"]
    supports = qv.generator_supports(doc)
    w = max((len(s) for s in supports), default=0)
    n, k, d = doc["n"], doc["k"], dist["d"]
    prov = doc.get("provenance") or {}
    tier = _cert_tier(cert, doc)
    return {
        "slug": slug,
        "name": doc.get("name", slug),
        "n": n,
        "k": k,
        "d": d,
        "d_X": None if stab else (dist.get("X") or {}).get("value"),
        "d_Z": None if stab else (dist.get("Z") or {}).get("value"),
        "code_type": doc.get("code_type", "CSS"),
        "eff": float(f"{k * d * d / n:.6g}"),
        "w": w,
        "weight_class": qv.weight_class_of(w),
        "locality_class": _locality_class(doc, supports),
        "family": doc.get("family", "other"),
        "tier": tier,
        "certified": tier == "exact",
        "date": prov.get("date", ""),
    }


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _load_cache(directory):
    if not directory:
        return {}
    try:
        with open(_cache_path(directory), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    rows = data.get("rows") if isinstance(data, dict) else None
    return rows if isinstance(rows, dict) else {}


def _save_cache(directory, rows):
    """Write the cache atomically, so a concurrent reader never sees half a file."""
    try:
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".index-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION, "rows": rows}, f, separators=(",", ":"))
        os.replace(tmp, _cache_path(directory))
    except OSError:
        pass  # a cache that cannot be written only costs the next run its warm start


def load(code_dir=None, certs_dir=None, stats=None):
    """Return the summary rows of every ``codes/*.json`` entry, sorted by slug.

    Rows whose entry and certificate bytes match the cache are read back; the
    rest are summarized and the cache rewritten. An entry that cannot be read
    or parsed is skipped. ``stats``, a dict, receives ``{"entries", "computed",
    "skipped"}``.
    """
    code_dir = os.path.abspath(code_dir or os.path.join(ROOT, "codes"))
    certs_dir = os.path.abspath(certs_dir or os.path.join(ROOT, "certs"))
    directory = cache_dir()
    cached = _load_cache(directory)
    fresh, rows, computed, skipped = {}, [], 0, 0
    for name in sorted(os.listdir(code_dir)):
        if not name.endswith(".json"):
            continue
        slug = name[: -len(".json")]
        data = _read(os.path.join(code_dir, name))
        if data is None:
            skipped += 1
            continue
        cert_bytes = _read(os.path.join(certs_dir, name))
        file_sha = _sha(data)
        key = f"{slug}:{file_sha}:{_sha(cert_bytes) if cert_bytes is not None else '-'}"
        row = cached.get(key)
        if row is None:
            try:
                doc = json.loads(data)
                cert = json.loads(cert_bytes) if cert_bytes is not None else None
                row = summarize(slug, doc, cert if isinstance(cert, dict) else None)
            except Exception:  # noqa: BLE001 - one unreadable entry must not sink a triage table
                skipped += 1
                continue
            row["file_sha256"] = file_sha
            computed += 1
        fresh[key] = row
        rows.append(row)
    if directory and (computed or len(fresh) != len(cached)):
        _save_cache(directory, fresh)
    if stats is not None:
        stats.update({"entries": len(rows), "computed": computed, "skipped": skipped})
    return rows
