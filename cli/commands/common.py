"""Shared by every subcommand: loading parity checks, and the board the CLI compares against."""

import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time

import board_memo
import frontier
import numpy as np

from build import LOCALITY_LABEL, WEIGHT_LABEL, cells, pareto

from . import _ROOT

CANONICAL = "unitaryfoundation/qldpc-challenge"  # the repository whose main CI judges against


def git_remotes(root):
    """Return {name: fetch URL} of the checkout's git remotes."""
    out = subprocess.run(["git", "remote", "-v"], cwd=root, check=True, capture_output=True, text=True).stdout
    rows = [line.split() for line in out.splitlines()]
    return {name: url for name, url, *kind in rows if kind[:1] == ["(fetch)"]}


# loading parity checks
def _as_dense_gf2(a):
    """Return a dense 0/1 numpy array from a dense or scipy-sparse matrix."""
    if hasattr(a, "toarray"):
        a = a.toarray()
    return (np.asarray(a) % 2).astype(np.uint8)


def _pick(d, names):
    for nm in names:
        if nm in d:
            return d[nm]
    return None


# The files the kit writes beside a staged candidate, which are not candidates
# themselves: the gate's verdict and preflight report, the recipe spec
# (research/kit/submit.py), a peer audit, an exact-first record, an
# equivalence record, a witness, and a distance-search input (issue #7557).
SIDECAR_SUFFIXES = (
    ".verdict.json",
    ".preflight.json",
    ".recipe.json",
    ".peer-audit.json",
    ".exact_first.json",
    ".equivalence.json",
    ".witness.json",
    ".input.json",
)


def _is_manifest(doc):
    """Return True when a parsed JSON document is a candidate manifest rather than a candidate (issue #7571)."""
    return isinstance(doc, list) or (isinstance(doc, dict) and "candidates" in doc and "checks" not in doc)


def load_checks(path):
    """Return (HX, HZ, coords_or_None, draft_or_None).

    Accepts .npz (matrices) or .json (a draft with a checks block). For a
    general stabilizer code the pair is (A, B), the two halves of the
    symplectic matrix S = (A | B), and the returned draft (a dict with
    code_type "stabilizer", or None) tells build_submission which it got.
    """
    if path.endswith(".json"):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except json.JSONDecodeError as e:
            raise SystemExit(f"{path}: not valid JSON ({e})")
        if _is_manifest(doc):
            raise SystemExit(
                f"{path} is a candidate manifest, not a candidate; pass it as "
                f"./qldpc submit-batch --manifest {path} (issue #7571)"
            )
        if not isinstance(doc, dict) or "n" not in doc or "checks" not in doc:
            keys = sorted(doc)[:8] if isinstance(doc, dict) else type(doc).__name__
            raise SystemExit(
                f"{path}: not a candidate document (a candidate carries 'n' and 'checks'; found {keys}); "
                "a gate verdict, recipe, or other sidecar file is not a candidate"
            )
        n = doc["n"]
        coords = None
        if "locality" in doc:
            coords = np.asarray(doc["locality"]["coordinates"], dtype=float)
        if doc.get("code_type") == "stabilizer":
            gens = doc["checks"]["S"]
            A = _matrix_from_supports([g["X"] for g in gens], n)
            B = _matrix_from_supports([g["Z"] for g in gens], n)
            return A, B, coords, doc
        HX = _matrix_from_supports(doc["checks"]["X"], n)
        HZ = _matrix_from_supports(doc["checks"]["Z"], n)
        return HX, HZ, coords, doc
    z = np.load(path, allow_pickle=False)
    coords = _pick(z, ("coords", "coordinates", "xy"))
    if coords is not None:
        coords = np.asarray(coords, dtype=float)
    S = _pick(z, ("s", "S"))
    A = _pick(z, ("a", "A"))
    B = _pick(z, ("b", "B"))
    if S is not None or A is not None or B is not None:
        if S is not None:
            S = _as_dense_gf2(S)
            if S.ndim != 2 or S.shape[1] % 2:
                raise SystemExit(f"{path}: key s must be an m x 2n matrix (A | B); got shape {S.shape}")
            n = S.shape[1] // 2
            A, B = S[:, :n], S[:, n:]
        elif A is None or B is None:
            raise SystemExit(
                f"{path}: a stabilizer code needs both a and b "
                f"(the X and Z halves of S), or s = (A | B); "
                f"found {list(z.keys())}"
            )
        else:
            A, B = _as_dense_gf2(A), _as_dense_gf2(B)
            if A.shape != B.shape:
                raise SystemExit(f"{path}: a has shape {A.shape} but b has shape {B.shape}; both are m x n")
        return A, B, coords, {"code_type": "stabilizer"}
    HX = _pick(z, ("hx", "HX", "H_X", "Hx"))
    HZ = _pick(z, ("hz", "HZ", "H_Z", "Hz"))
    if HX is None or HZ is None:
        raise SystemExit(
            f"{path}: need H_X and H_Z arrays (keys hx/HX/H_X and hz/HZ/H_Z), "
            f"or a stabilizer code's s = (A | B) (or a and b); "
            f"found {list(z.keys())}"
        )
    HX, HZ = _as_dense_gf2(HX), _as_dense_gf2(HZ)
    return HX, HZ, coords, None


def _matrix_from_supports(supports, n):
    H = np.zeros((len(supports), n), dtype=np.uint8)
    for i, s in enumerate(supports):
        H[i, list(s)] = 1
    return H


def _supports(H):
    return [sorted(int(q) for q in np.where(row)[0]) for row in H]


# frontier comparison (reuses the site's own cell + Pareto logic)
# The board memo the CLI reads (issue #7381). verify/qldpc_verify.py memoizes
# the structural pass per entry on disk, keyed on the entry's bytes, its own
# structural files and the bytes of the entries it reads, so a hit is what a
# fresh pass would compute whichever checkout wrote it. The verifier's own
# default directory sits inside the checkout, so every new git worktree starts
# cold: about 44 s over the board before any submission logic, a third of a
# harness's 120 s budget. The CLI therefore points the memo at one per-user
# directory outside any checkout, shared by every checkout and worktree on the
# machine, unless the caller set QLDPC_BOARD_CACHE (an empty value turns the
# memo off, as the test suite does) or CI is set (a runner is answered only by
# a directory its job named; verify.yml does that itself).
BOARD_MEMO_ENV = board_memo.ENV


def _shared_board_memo_dir():
    """Return the per-user memo directory: $XDG_CACHE_HOME/qldpc/boardcache, else ~/.cache/qldpc/boardcache."""
    return board_memo.shared_dir()


def _default_board_memo():
    """Point the verifier's memo at the shared directory, unless a caller or CI already chose.

    Returns the directory it set, or None when it left the environment alone.
    The rule lives in ``research/kit/board_memo.py`` so that the kit's own
    board readers apply the same one (issue #7740).
    """
    return board_memo.apply_default()


# One process, one board (issue #7563). site/build.load_entries() costs about
# 5 s over 3,974 entries even when the verifier's structural pass is memoized
# (0.6 s warm), because the site loader also scores layouts, reads the
# certificates, and parses the circuits, none of which the CLI reads: it
# compares a candidate to the board on n, k, d, w, and the two classes.
# ``submit`` asks for the board three times per candidate (the body's frontier
# section, the peer audit, the frontier check) and ``submit-batch`` runs
# ``submit`` once per candidate, so a batch of thirty re-derived one unchanged
# list ninety times, about 450 s. The memo below keeps the loaded entries by
# the state of codes/ (every entry's name, size, and mtime), so an unchanged
# board is answered from memory and a changed one, such as the entry a
# write-mode batch just filed, is loaded again. The key costs one stat per
# entry and serves this process only; the memo that crosses processes is the
# verifier's, which hashes the bytes.
_BOARD_ENTRIES_MEMO = {}
_BOARD_MEMO_KEEP = 4


def _board_state(code_dir=None):
    """Return a digest of codes/ as a listing (each entry's name, size, and mtime), or None when unreadable."""
    code_dir = code_dir or os.path.join(_ROOT, "codes")
    try:
        names = sorted(os.listdir(code_dir))
    except OSError:
        return None
    h = hashlib.sha256()
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            st = os.stat(os.path.join(code_dir, name))
        except OSError:
            continue
        h.update(f"{name}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def forget_board():
    """Drop the in-process board memo, for a test or a caller that rewrote codes/ without changing a listing."""
    _BOARD_ENTRIES_MEMO.clear()


# What site/build.load_entries computes for the page and the CLI never reads:
# each entry's syndrome-schedule diagnostics, which parse its committed
# memory circuits with stim (twice per entry, about 35 s over the 4,026-entry
# board, 1,260 of them with circuits), and its layout score, about 8 s. The
# CLI's board consumers (the frontier, the peer audit, targets, brief,
# staleness) read n, k, d, w, the classes, eff, family, and provenance, so the
# CLI's load swaps the two for stubs that return what the loader already
# writes for an entry without a layout or a circuit. The swap lasts only for
# the CLI's own call, and site/build.py is untouched (it is Tier 1): the site
# build and anything else in the process see the real functions.
_SITE_ONLY_STUBS = {
    "schedule_diagnostics": lambda doc, slug: {},
    "geo_score": lambda doc, n, k, d, locality_class: (None, None, None),
}


# Seconds per entry of a structural pass with no memo: 0.085 on an idle laptop
# (349 s over 4,107 entries, 2026-11-30) and the same on the hosted runner
# (353 s over 4,068), 0.15 measured with the machine's load average at 16.
# The older figure, 0.066, was measured on the 1,778-entry board (116.9 s);
# the pass grew per entry as the board did, because the dedup scan inside it
# reads the whole tree. The estimate a cold load prints is a floor; it says
# so (issue #7740).
_COLD_SECONDS_PER_ENTRY = 0.085


def _board_memo_misses(code_dir=None):
    """Return how many board entries the verifier's on-disk memo cannot answer, or None.

    The count uses the verifier's own key (``qldpc_verify._memo_path``), so it
    is what the pass is about to find, not an inference from how long it took.
    It reads every entry's bytes, which costs well under a second.

    None means there is no count to report: the memo is off, or counting
    failed (``_memo_path`` is private to the verifier and may change shape).
    The caller then prints a neutral line, so a broken count says nothing
    about warmth rather than announcing a cold load as warm.
    """
    try:
        import qldpc_verify as qv

        memo = qv.board_cache_dir()  # where the pass will look, whoever chose it
        if not memo:
            return None
        code_dir = code_dir or os.path.join(_ROOT, "codes")
        misses = 0
        for path in glob.glob(os.path.join(code_dir, "*.json")):
            with open(path, "rb") as f:
                if not os.path.exists(qv._memo_path(memo, f.read())):
                    misses += 1
        return misses
    except Exception:  # noqa: BLE001 - a progress line must never fail a load
        return None


def _light_load_entries(build):
    """Run ``build.load_entries()`` with the site-only work stubbed out; see _SITE_ONLY_STUBS."""
    saved = {name: getattr(build, name) for name in _SITE_ONLY_STUBS if hasattr(build, name)}
    try:
        for name in saved:
            setattr(build, name, _SITE_ONLY_STUBS[name])
        return build.load_entries()
    finally:
        for name, fn in saved.items():
            setattr(build, name, fn)


def _load_board_entries(quiet=False):
    """Load the board's current entries as the site sees them.

    "As the site sees them" means verified, earned distance. Returns [] if
    the site builder cannot be imported or the board is
    empty, so the frontier section degrades gracefully to a TODO.

    Memoized in this process on the state of codes/ (issue #7563): the first
    call loads, later calls against an unchanged board return the same
    entries without a pass, and a board that changed under the process is
    loaded again. The entries are shared between callers and read-only.

    This runs a structural verification pass over ``codes/`` and is the
    single most expensive thing the CLI does. ``verify/qldpc_verify.py`` already
    memoizes it -- per entry, on disk, keyed by the entry bytes and the
    verifier's STRUCTURAL_CLOSURE pins -- so a warm memo measures ~2 s here while a
    cold one takes about 350 s on 4,100 entries (44 s when the board had
    1,800). The memo is the shared per-user directory _default_board_memo
    names (issue #7381), so only the first run on a machine is cold, not the
    first run in each worktree; a change to one of those files makes it
    cold again everywhere, since the key carries their digest.
    Either way it used to print nothing until it finished, so ``targets``
    looked hung; twice on a harness with a 120 s limit before these lines
    existed. They go to stderr, which keeps stdout clean for ``--json``, and
    report the measured time rather than an estimate, because warm-versus-cold
    is a twentyfold difference and the reader cannot otherwise tell which one
    they are paying; a cold run also says where the memo is being written.

    ``quiet`` suppresses them for library callers that do their own reporting.
    """
    state = _board_state()
    if state is not None and state in _BOARD_ENTRIES_MEMO:
        return list(_BOARD_ENTRIES_MEMO[state])
    try:
        import build
    except Exception as e:
        print(
            f"  note: could not load the current board for frontier "
            f"comparison ({e}); leaving the frontier section as a TODO"
        )
        return []
    # A library caller (`import qldpc; qldpc._load_board_entries()`) never went
    # through main(), so until issue #7918 it read the memo from the
    # checkout-local fallback and paid the cold serial pass, in silence under
    # quiet=True. The default is the same rule main() applies: a caller's own
    # value, including the empty one that turns the memo off, is kept.
    _default_board_memo()
    memo = os.environ.get(BOARD_MEMO_ENV)
    cold = _board_memo_misses()
    if quiet and cold:
        # a quiet caller still hears about a pass that will take minutes
        print(
            f"  loading the board: {cold} entries are not in the memo yet "
            f"(at least {_COLD_SECONDS_PER_ENTRY * cold:.0f} s)...",
            file=sys.stderr,
        )
    if not quiet:
        if cold is None:
            print("  loading the board (structural verification pass over codes/)...", file=sys.stderr)
        elif cold:
            print(
                f"  loading the board: {cold} of the entries are not in the memo yet, so this is a "
                f"structural pass over them (at least {_COLD_SECONDS_PER_ENTRY * cold:.0f} s, "
                "more on a busy machine)...",
                file=sys.stderr,
            )
        else:
            print("  loading the board (memo warm, a few seconds)...", file=sys.stderr)
    t0 = time.time()
    try:
        entries = _light_load_entries(build)
    except Exception as e:
        print(
            f"  note: could not load the current board for frontier "
            f"comparison ({e}); leaving the frontier section as a TODO"
        )
        return []
    if state is not None and entries:
        while len(_BOARD_ENTRIES_MEMO) >= _BOARD_MEMO_KEEP:
            _BOARD_ENTRIES_MEMO.pop(next(iter(_BOARD_ENTRIES_MEMO)))
        _BOARD_ENTRIES_MEMO[state] = list(entries)
    if not quiet:
        took = time.time() - t0
        print(f"  loaded {_plural(len(entries), 'entry', 'entries')} in {took:.1f}s", file=sys.stderr)
        # "cold" is what the memo said before the pass, not a guess from the time it took: a warm
        # load on a busy machine can pass any threshold, and then "the next run is seconds" is false
        if cold and memo:
            print(
                f"  (cold memo: the reports were written to {memo}, which every checkout and "
                "worktree on this machine reads, so the next run here is seconds)",
                file=sys.stderr,
            )
    return entries


def _entry_for(doc, report):
    """Build a board-shaped entry for the candidate.

    Mirrors site/build.load_entries (n, k, d, w, locality/weight class,
    eff). The site's pareto()/cells() only read these keys, so this is
    enough to
    compare against the board.
    """
    comp = report.get("computed", {})
    n, k = doc["n"], doc["k"]
    earned = report.get("earned_distance", {}).get("d")
    d = earned["value"] if isinstance(earned, dict) else (earned or doc["distance"]["d"])
    return {
        "slug": f"{n}-{k}-{d}",
        "n": n,
        "k": k,
        "d": d,
        "code_type": doc.get("code_type", "CSS"),
        "eff": round(k * d * d / n, 3),
        "w": comp.get("max_check_weight"),
        "locality_class": comp.get("locality_class", "unrestricted"),
        "weight_class": comp.get("weight_class", "weight-9plus"),
    }


def frontier_summary(doc, report, exclude=None):
    """Summarize where the candidate lands on the current board.

    Which track cells it belongs to, whether it sits on each cell's Pareto
    frontier, and which existing entries it strictly dominates (and on which
    axis). Returns a list of markdown lines (may be empty if the board is
    unavailable). ``exclude`` is the file name of an entry to leave out of the
    board: the one the caller has just written, which would otherwise be
    reported as a tie with itself (issue #13482).
    """
    entries = _load_board_entries()
    if not entries:
        return []
    entries = [e for e in entries if f"{e['slug']}.json" != exclude]
    cand = _entry_for(doc, report)
    lines = []
    for cell in cells(cand):
        L, W = cell
        # peers share the cell and the board: CSS and stabilizer codes
        # rank separately
        idxs = [i for i, e in enumerate(entries) if cell in cells(e) and e.get("code_type", "CSS") == cand["code_type"]]
        peers = [entries[i] for i in idxs]
        # pareto() returns the set of indices on the frontier; the candidate is
        # appended last, so its index is len(peers).
        on_front = len(peers) in pareto(peers + [cand])
        # existing entries the candidate strictly dominates on (n, k, d, w)
        dominated = [
            e
            for e in peers
            if e["n"] >= cand["n"]
            and e["k"] <= cand["k"]
            and e["d"] <= cand["d"]
            and e["w"] >= cand["w"]
            and (e["n"] > cand["n"] or e["k"] < cand["k"] or e["d"] < cand["d"] or e["w"] > cand["w"])
        ]
        dominated.sort(key=lambda e: (-e["eff"], e["n"]))
        head = (
            f"- **{LOCALITY_LABEL[L]} / {WEIGHT_LABEL[W]}**: "
            f"{'on the Pareto frontier' if on_front else 'not on the frontier (dominated by a cell entry)'}"
        )
        if dominated:
            names = ", ".join(f"[[{e['n']},{e['k']},{e['d']}]]" for e in dominated)
            head += f" — dominates {names}"
        lines.append(head)
    ties = frontier.ties(cand, entries)
    if ties:
        names = ", ".join(f"`{t.split()[-1]}`" for t in ties)
        lines.append(f"- Shares the point [[{cand['n']},{cand['k']},{cand['d']}]] w={cand['w']} with {names}.")
    return lines


def _result(args):
    """Return the result object `--json` prints; a throwaway dict otherwise."""
    if not hasattr(args, "_result"):
        args._result = {}
    return args._result


def shell_words(argv):
    """Return ``argv`` as one shell-quoted command line, so a message a reader copies runs as written (issue #7560)."""
    import shlex

    return shlex.join(str(a) for a in argv)


def _cell_matches(query, L, W):
    """Report whether a ``--cell`` query names the cell (L, W).

    The query is split on slashes, commas, and spaces, and every token must
    occur in the cell's names: the keys (``local-2d-bilayer``, ``weight-6``)
    and the site's labels ("2D-local bilayer", "weight <= 6"), each taken
    both as printed and with its spaces joined by hyphens, so
    ``weight-6/local-2d-bilayer``, ``weight-6/2d-local-bilayer``, and
    ``2d-local bilayer`` name one cell (issue #7918). An empty query matches
    every cell.
    """
    if not query:
        return True
    toks = [x for x in re.split(r"[/, ]+", query.lower()) if x]
    names = (L, W, LOCALITY_LABEL.get(L, L), WEIGHT_LABEL.get(W, W))
    hay = " ".join(str(x).lower() for x in names) + " " + " ".join(str(x).lower().replace(" ", "-") for x in names)
    return all(tok in hay for tok in toks)


def _plural(n, word, plural=None):
    return f"{n} {word}" if n == 1 else f"{n} {plural or word + 's'}"
