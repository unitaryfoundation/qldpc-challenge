"""Build the literature index from pinned public sources (issue #10818).

The index is the file ``iso_check.py`` compares board entries with:
``literature_matrices.jsonl``, one published CSS code per line. The matrices
are never committed. This script downloads the files ``index_sources.json``
lists, each pinned to a commit and a SHA-256, rebuilds the codes, and writes
the index to a local directory:

    uv run python research/provenance/build_index.py            # fetch and build
    uv run python research/provenance/build_index.py --offline  # rebuild from the cache

What goes in is published work only. The builder reads the listed files and
the group tables beside it, never ``codes/`` or a campaign's output, and it
refuses a source that ``sources.json`` does not class as literature.

Downloaded files are data. Nothing in them is executed or unpickled, archives
are read in memory with size limits and never extracted, and a file whose
size or hash differs from the pin is refused. A code is written only if its
checks commute and it has the number of logical qubits its source states, and
the build fails if a source yields another number of codes than recorded.
"""

import argparse
import collections
import contextlib
import csv
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SOURCE_LIST = os.path.join(HERE, "index_sources.json")
CLASSES = os.path.join(HERE, "sources.json")
DEFAULT_OUT = os.path.join(ROOT, "research", "out", "literature-index")

HOST = "raw.githubusercontent.com"
MAX_FILE = 32 * 2**20  # one download
MAX_TOTAL = 128 * 2**20  # every download together
MAX_MEMBERS = 10_000  # files in one archive
MAX_UNPACKED = 64 * 2**20  # one archive, uncompressed


class SourceError(Exception):
    """A source is not what its pin or its record says."""


# -- fetching ----------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects, so a download can only come from the pinned address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise SourceError(f"{req.full_url} redirects to {newurl}")


def open_url(url):
    """Open an https address without following redirects."""
    return urllib.request.build_opener(_NoRedirect).open(url, timeout=60)


def file_url(repo, commit, path):
    """Return the address of one file at one commit of a GitHub repository."""
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SourceError(f"not a repository at a full commit: {repo} @ {commit}")
    return f"https://{HOST}/{repo}/{commit}/{urllib.parse.quote(path)}"


def check_pin(data, pin, name):
    """Raise unless the bytes have the pinned size and SHA-256."""
    if len(data) != pin["bytes"] or hashlib.sha256(data).hexdigest() != pin["sha256"]:
        raise SourceError(f"{name}: size or SHA-256 differs from the pin")


def fetch(repo, commit, pin, cache, offline=False):
    """Return the bytes of a pinned file, from the cache or the network.

    The cache is keyed by hash, so no name taken from a source ever becomes a
    path on this machine.
    """
    name = f"{repo}/{pin['path']}"
    if not re.fullmatch(r"[0-9a-f]{64}", pin["sha256"]) or not 0 < pin["bytes"] <= MAX_FILE:
        raise SourceError(f"{name}: bad pin")
    kept = os.path.join(cache, pin["sha256"])
    if os.path.exists(kept):
        with open(kept, "rb") as f:
            data = f.read(pin["bytes"] + 1)
        check_pin(data, pin, name)
        return data
    if offline:
        raise SourceError(f"{name}: not in the cache")
    with open_url(file_url(repo, commit, pin["path"])) as r:
        data = r.read(pin["bytes"] + 1)
    check_pin(data, pin, name)
    os.makedirs(cache, exist_ok=True)
    with _replacing(kept, "wb") as f:
        f.write(data)
    return data


@contextlib.contextmanager
def _replacing(path, mode, **kw):
    """Write to a temporary file that takes the final name only on success."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, mode, **kw) as f:
            yield f
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def archive(data):
    """Open a zip held in memory after checking how much it unpacks to."""
    z = zipfile.ZipFile(io.BytesIO(data))
    members = z.infolist()
    if len(members) > MAX_MEMBERS or sum(m.file_size for m in members) > MAX_UNPACKED:
        raise SourceError("archive is larger than the limit")
    return z


# -- algebra -----------------------------------------------------------------
def rank(rows):
    """Return the GF(2) rank of rows given as supports."""
    basis = {}
    for row in rows:
        v = 0
        for q in row:
            v ^= 1 << q
        while v:
            top = v.bit_length()
            if top not in basis:
                basis[top] = v
                break
            v ^= basis[top]
    return len(basis)


def commute(X, Z, n):
    """Return whether every X check meets every Z check in an even number of qubits."""
    touching = [[] for _ in range(n)]
    for i, row in enumerate(Z):
        for q in row:
            touching[q].append(i)
    for row in X:
        odd = set()
        for q in row:
            odd.symmetric_difference_update(touching[q])
        if odd:
            return False
    return True


def multiplication_table(order, generators):
    """Return t with t[i][j] the index of g_i g_j; element 0 is the identity.

    Each generator s is given as the list of the indices of g_j s.
    """
    columns = {0: list(range(order))}
    todo = [0]
    while todo:
        j = todo.pop()
        for p in generators:
            if p[j] not in columns:
                columns[p[j]] = [p[i] for i in columns[j]]
                todo.append(p[j])
    if len(columns) != order:
        raise SourceError("the generators do not generate the group")
    return [[columns[j][i] for j in range(order)] for i in range(order)]


def two_block(table, a, b):
    """Return (X, Z) of the two-block code H_X = [L(a) | R(b)], H_Z = [R(b)^T | L(a)^T].

    ``a`` and ``b`` are lists of group elements; an element listed twice cancels.
    """
    m = len(table)
    X, Z = [set() for _ in range(m)], [set() for _ in range(m)]
    for j in range(m):
        for s in a:
            X[table[s][j]] ^= {j}
            Z[j] ^= {m + table[s][j]}
        for s in b:
            X[table[j][s]] ^= {m + j}
            Z[j] ^= {table[j][s]}
    return [sorted(r) for r in X], [sorted(r) for r in Z]


def lattice_two_block(v, w, a, b):
    """Return (X, Z) of the two-block code over Z^2 modulo the vectors v and w.

    ``a`` and ``b`` are lists of exponent pairs (i, j) of monomials x^i y^j. An
    l by m torus is v = (l, 0), w = (0, m).
    """
    (p, q), (r, s) = v, w
    while p:
        f = r // p
        p, q, r, s = r - f * p, s - f * q, p, q
    height, width = abs(q), abs(r)
    if not height * width:
        raise SourceError("the two vectors do not span a lattice")
    if r < 0:
        s = -s

    def index(x, y):
        f, x = divmod(x, width)
        return x * height + (y - f * s) % height

    points = [(x, y) for x in range(width) for y in range(height)]
    table = [[index(x + u, y + t) for u, t in points] for x, y in points]
    return two_block(table, [index(*e) for e in a], [index(*e) for e in b])


def polynomial(text):
    """Parse a sum of monomials in x and y, plain or LaTeX, into exponent pairs."""
    out = []
    for term in re.sub(r"[{}$\s]", "", text).split("+"):
        if term != "1" and not re.fullmatch(r"(?:[xy](?:\^-?\d+)?)+", term):
            raise SourceError(f"not a monomial: {term!r}")
        e = {"x": 0, "y": 0}
        for var, power in re.findall(r"([xy])(?:\^(-?\d+))?", term):
            e[var] += int(power or 1)
        out.append((e["x"], e["y"]))
    return out


def supports(matrix):
    """Return the supports of the rows of a 0/1 array."""
    m = np.asarray(matrix)
    if m.ndim != 2 or m.dtype.kind not in "biu" or not np.isin(m, (0, 1)).all():
        raise SourceError("not a 0/1 matrix")
    return [np.flatnonzero(row).tolist() for row in m]


# -- one reader per source ---------------------------------------------------
# A reader gets the downloaded files by path and yields a dict per code: source,
# id, X, Z, n, and k and d as the source states them (None if it does not).
def load_groups():
    """Read the committed group tables (written by ``group_tables.g``)."""
    with gzip.open(os.path.join(HERE, "group_tables.jsonl.gz"), "rt", encoding="utf-8") as f:
        return {tuple(g["gap_id"]): g["generators"] for g in map(json.loads, f)}


def read_lin_pryadko(files):
    """Two-block group-algebra codes: order, group number, k, d and two element lists per row."""
    groups, tables = load_groups(), {}
    line = re.compile(r"\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+\[([\d,\s]*)\]\s+\[([\d,\s]*)\]\s*")
    for kind in ("abelian", "nonabelian"):
        z = archive(files[f"{kind}.zip"])
        for name in sorted(z.namelist()):
            for text in z.read(name).decode("ascii").splitlines():
                if not text.strip():
                    continue
                m = line.fullmatch(text)
                if not m:
                    raise SourceError(f"{name}: unexpected row {text!r}")
                order, number, k, d = map(int, m.groups()[:4])
                a, b = ([int(x) for x in g.split(",") if x.strip()] for g in m.groups()[4:])
                gid = (order, number)
                if gid not in tables:
                    tables[gid] = multiplication_table(order, groups[gid])
                # elements count from 1; the identity is implied, though some rows also list it
                X, Z = two_block(tables[gid], *(sorted({0} | {x - 1 for x in s}) for s in (a, b)))
                spelled = ":".join(f"{v}[{','.join(map(str, s))}]" for v, s in (("a", a), ("b", b)))
                yield {
                    "source": f"lin_pryadko_2bga_{kind}",
                    "id": f"2bga:SmallGroup({order},{number}):{spelled}",
                    **{"X": X, "Z": Z, "n": 2 * order, "k": k, "d": d},
                }


def matrix_market(text):
    """Parse a Matrix Market coordinate file of integers modulo 2 into (supports, columns)."""
    lines = [ln.split() for ln in text.splitlines() if ln.strip() and not ln.startswith("%")]
    rows, cols, _ = map(int, lines[0])
    out = [[] for _ in range(rows)]
    for i, j, *value in lines[1:]:
        if not value or int(value[0]) % 2:
            out[int(i) - 1].append(int(j) - 1)
    return [sorted(r) for r in out], cols


def read_wang_pryadko(files):
    """Generalized bicycle codes, one pair of Matrix Market files each."""
    z = archive(files["gb-codes.zip"])
    for name in sorted(z.namelist()):
        if not name.endswith("_X.mtx"):
            continue
        X, n = matrix_market(z.read(name).decode("ascii"))
        Z, _ = matrix_market(z.read(name[: -len("X.mtx")] + "Z.mtx").decode("ascii"))
        label = os.path.basename(name)[: -len("_X.mtx")]
        yield {"source": "wang_pryadko_gb", "id": f"wangpryadko2022:{label}", **{"X": X, "Z": Z, "n": n}}


# Table 3 of arXiv:2308.07915, and [[784,24,24]] from its text: l, m, the
# exponents of A = x^a + y^b + y^c and B = y^a + x^b + x^c, k, d.
BRAVYI = [
    (6, 6, (3, 1, 2), (3, 1, 2), 12, 6),
    (15, 3, (9, 1, 2), (0, 2, 7), 8, 10),
    (9, 6, (3, 1, 2), (3, 1, 2), 8, 10),
    (12, 6, (3, 1, 2), (3, 1, 2), 12, 12),
    (12, 12, (3, 2, 7), (3, 1, 2), 12, 18),
    (30, 6, (9, 1, 2), (3, 25, 26), 12, 24),
    (21, 18, (3, 10, 17), (5, 3, 19), 16, 34),
    (28, 14, (26, 6, 8), (7, 9, 20), 24, 24),
]


def read_bravyi(_files):
    """Bivariate bicycle codes entered by hand above."""
    for ell, m, a, b, k, d in BRAVYI:
        A = [(a[0], 0), (0, a[1]), (0, a[2])]
        B = [(0, b[0]), (b[1], 0), (b[2], 0)]
        X, Z = lattice_two_block((ell, 0), (0, m), A, B)
        n = 2 * ell * m
        yield {"source": "bravyi2024_bb", "id": f"bravyi2024:[[{n},{k},{d}]]", "X": X, "Z": Z, "n": n, "k": k, "d": d}


def read_qcode(files):
    """Bivariate bicycle codes in the catalogue tables of the paper; no raw campaign output."""
    (tex,) = files.values()
    seen = set()
    for text in tex.decode("utf-8").splitlines():
        cells = [c.strip().strip("$") for c in text.split("&")]
        size = re.fullmatch(r"\((\d+),(\d+)\)", cells[1]) if len(cells) > 5 else None
        if not size:
            continue
        ell, m = map(int, size.groups())
        A, B = (polynomial(c) for c in cells[2:4])
        spelled = ":".join(f"{v}{json.dumps(p, separators=(',', ':'))}" for v, p in (("A", A), ("B", B)))
        code_id = f"qcode:{ell}x{m}:{spelled}"
        if code_id in seen:
            continue
        seen.add(code_id)
        X, Z = lattice_two_block((ell, 0), (0, m), A, B)
        k, d = (int(re.sub(r"\D", "", c)) for c in cells[4:6])
        yield {"source": "qcode_discovery_bb", "id": code_id, "X": X, "Z": Z, "n": 2 * ell * m, "k": k, "d": d}


def _jsonl(data):
    return [json.loads(ln) for ln in data.decode("utf-8").splitlines() if ln.strip()]


def read_bicycle_race(files):
    """Two-block codes; those added after the paper are a source of their own, with a later date."""
    groups = {tuple(g["gap_id"]): g["generators"] for g in _jsonl(files["data/groups.jsonl"])}
    tables = {}
    for r in _jsonl(files["data/codes.jsonl"]):
        gid = tuple(r["group"]["gap_id"])
        if gid not in tables:
            tables[gid] = multiplication_table(gid[0], groups[gid])
        X, Z = two_block(tables[gid], r["a"], r["b"])
        later = r["name"].startswith(("w8kd_", "w9kd_"))
        yield {
            "source": "lee2026_bicycle_race" + ("_update" if later else ""),
            "id": f"bicycle-race:{r['id']}",
            **{"X": X, "Z": Z, "n": r["n"], "k": r["k"], "d": r["d"]},
        }


_POLY = r"([^,;=()]+?)"
_PAIR = r"\((-?\d+), ?(-?\d+)\)"
# How the literature set of Bicycle Race writes the constructions of a paper:
# the paper, the index source it becomes, and the patterns that read them.
LITERATURE_SET = {
    "2604.19481": ("tripier2026_walking_cat", [rf"l=(\d+), m=(\d+), A={_POLY}, B={_POLY} \("]),
    "2511.13560": ("symons2025_bb_covers", [rf"BB on Z_(\d+) x Z_(\d+), .*?: A={_POLY}, B={_POLY};"]),
    "2609.06572": ("lu2026_weight8_bb", [rf"BB on Z_(\d+) x Z_(\d+): A={_POLY}, B={_POLY}$"]),
    "2503.03827": (
        "liang2025_twisted_tori",
        [
            rf"f={_POLY}, g={_POLY}; twisted torus a1={_PAIR}, a2={_PAIR}",
            rf"GB: f\(y\)={_POLY}, g\(y\)={_POLY}, l=(\d+)",
        ],
    ),
}


def _read_construction(text, patterns):
    """Return (v, w, a, b) for ``lattice_two_block``, or None if no pattern reads the text."""
    for i, pattern in enumerate(patterns):
        m = re.search(pattern, text)
        if not m:
            continue
        g = m.groups()
        if len(g) == 6:
            return (int(g[2]), int(g[3])), (int(g[4]), int(g[5])), polynomial(g[0]), polynomial(g[1])
        if i:
            return (1, 0), (0, int(g[2])), polynomial(g[0]), polynomial(g[1])
        return (int(g[0]), 0), (0, int(g[1])), polynomial(g[2]), polynomial(g[3])
    return None


def read_literature_set(files):
    """Codes of other papers that the literature set of Bicycle Race transcribes in a readable form."""
    (data,) = files.values()
    for number, r in enumerate(_jsonl(data), 1):
        paper = (r.get("arxiv") or "").split("v")[0]
        if paper not in LITERATURE_SET or not r["css"]:
            continue
        source, patterns = LITERATURE_SET[paper]
        found = _read_construction(r["construction"], patterns)
        if not found:
            continue
        X, Z = lattice_two_block(*found)
        yield {
            "source": source,
            "id": f"arXiv:{paper}:{r['name']}:literature_v8 line {number}",
            **{"X": X, "Z": Z, "n": r["n"], "k": r["k"], "d": r["d"]},
        }


def read_yarn(files):
    """Lifted-product codes, two .npy files each in a directory named [[n,k,d]]."""
    for path in files:
        if not path.endswith("/Hx.npy"):
            continue
        X, Z = (np.load(io.BytesIO(files[p]), allow_pickle=False) for p in (path, path[: -len("Hx.npy")] + "Hz.npy"))
        label = path.split("/", 1)[1].rsplit("/", 1)[0]
        _, k, d = json.loads(label.rsplit("/", 1)[1])[0]
        n = X.shape[1]
        yield {
            "source": "bhardwaj2026_yarn",
            "id": f"yarn:{label}",
            **{"X": supports(X), "Z": supports(Z), "n": n, "k": k, "d": d},
        }


def read_okada_kasai(files):
    """Pair-partition codes, one .npz each; the catalogue states k."""
    catalogue = csv.DictReader(io.StringIO(files["catalog/codes.csv"].decode("utf-8")))
    k = {r["id"]: int(r["k"]) for r in catalogue}
    for path, data in files.items():
        if not path.endswith(".npz"):
            continue
        name = path.split("/")[1]
        archive(data)  # an .npz is a zip: apply the same limits
        with np.load(io.BytesIO(data), allow_pickle=False) as z:
            X, Z = z["HX"], z["HZ"]
        yield {
            "source": "okada_kasai2026_pp",
            "id": f"okada-kasai-pp:{name}",
            **{"X": supports(X), "Z": supports(Z), "n": X.shape[1], "k": k[name]},
        }


READERS = {
    "lin_pryadko": read_lin_pryadko,
    "wang_pryadko": read_wang_pryadko,
    "bravyi": read_bravyi,
    "qcode": read_qcode,
    "bicycle_race": read_bicycle_race,
    "literature_set": read_literature_set,
    "yarn": read_yarn,
    "okada_kasai": read_okada_kasai,
}


# -- the build ---------------------------------------------------------------
def why_refused(code):
    """Return why a code may not enter the index, or None, and the k of its checks."""
    n, X, Z = code["n"], code["X"], code["Z"]
    if any(not 0 <= q < n for row in X + Z for q in row):
        return "a check leaves the qubits", None
    if not commute(X, Z, n):
        return "the checks do not commute", None
    k = n - rank(X) - rank(Z)
    if code.get("k") not in (None, k):
        return f"the source states k = {code['k']}, the checks give {k}", k
    return None, k


def build(collections_, classes, out, cache, offline=False, log=print):
    """Write the index and its manifest; raise SourceError if a source is not as recorded."""
    total = sum(p["bytes"] for c in collections_ for p in c.get("files", []))
    if total > MAX_TOTAL:
        raise SourceError(f"the sources add up to {total} bytes, over the limit")
    os.makedirs(out, exist_ok=True)
    report = {"sources": {}, "refused": []}
    problems = []
    with _replacing(os.path.join(out, "literature_matrices.jsonl"), "w", encoding="utf-8", newline="\n") as f:
        for c in collections_:
            for source in c["sources"]:
                if source not in classes:
                    raise SourceError(f"{source} is not listed as literature in sources.json")
            files = {p["path"]: fetch(c["repo"], c["commit"], p, cache, offline) for p in c.get("files", [])}
            got, refused = collections.Counter(), collections.Counter()
            for code in READERS[c["reader"]](files):
                source = code["source"]
                if source not in c["sources"]:
                    raise SourceError(f"{c['reader']} yields the undeclared source {source}")
                why, k = why_refused(code)
                if why:
                    refused[source] += 1
                    report["refused"].append({"source": source, "id": code["id"], "why": why})
                    continue
                got[source] += 1
                row = {
                    **{"id": code["id"], "source": source, "n": code["n"], "k": k, "d": code.get("d")},
                    "w": max(map(len, code["X"] + code["Z"])),
                    "checks": {"X": code["X"], "Z": code["Z"]},
                }
                f.write(json.dumps(row, separators=(",", ":")) + "\n")
            for source, want in c["sources"].items():
                have = {"codes": got[source], "refused": refused[source]}
                report["sources"][source] = have
                log(f"{source}: {have['codes']} codes, {have['refused']} refused")
                if have != {"codes": want["codes"], "refused": want.get("refused", 0)}:
                    problems.append(f"{source}: {have}, recorded {want}")
        if problems:
            raise SourceError("; ".join(problems))
    with _replacing(os.path.join(out, "index_manifest.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=1)
        f.write("\n")
    return report


def main(argv=None):
    """Run the command line."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=DEFAULT_OUT, help="directory the index is written to (default: %(default)s)")
    ap.add_argument("--cache", help="directory of downloaded files (default: OUT/downloads)")
    ap.add_argument("--offline", action="store_true", help="use the cache only")
    ap.add_argument("--only", nargs="+", choices=sorted(READERS), help="build an index of these collections only")
    a = ap.parse_args(argv)
    with open(SOURCE_LIST, encoding="utf-8") as f:
        listed = json.load(f)["collections"]
    with open(CLASSES, encoding="utf-8") as f:
        classes = json.load(f)["literature"]
    if a.only:
        listed = [c for c in listed if c["reader"] in a.only]
    try:
        build(listed, classes, a.out, a.cache or os.path.join(a.out, "downloads"), a.offline)
    except (SourceError, OSError) as e:
        print(f"no index written: {e}", file=sys.stderr)
        return 1
    print(f"wrote {os.path.join(a.out, 'literature_matrices.jsonl')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
