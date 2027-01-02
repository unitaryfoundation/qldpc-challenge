"""Distance-refutation gate for the codes changed in a PR (CI).

Runs independent bounded, fixed-seed refutation searches -- python RIS
(heuristic_distance) and,
for frontier-advancing claims, a ~150x-deeper accelerated RIS pass (gf2_fast,
built via `make fast`; capped at fast_seconds_for(n) wall-clock or its trial target,
whichever binds first, with the completed count in the receipt) whose finds
only count after the pinned python stack
validates the witness -- only on the code/example submissions changed in this
PR, and exits non-zero if ANY finds a logical lighter than the claimed distance
(an over-claim). With the extension built, a deep stabilizer (non-CSS) claim
gets 1 python RIS seed (the audited floor / canary, and the search that scores
Pauli weight) plus the fast pass, and a CSS claim gets the fast pass with no
python seed, a standard one at the python seed's own trial target (audit of
2026-12-04; see the comment above _fast_ris_alone). A deep CSS claim under 12
at 200 qubits or more gets a smaller fast-pass target, 250,000 trials unless a
model of the search asks for more (audit of 2026-12-07; see the comment above
FAST_LOW_D_TRIALS). Without the extension deep
claims get the full pre-accelerator battery of 3 python seeds, so a missing or
broken extension can never leave the gate shallower than it was. Bulk
re-verification of the whole board stays cheap -- only new/changed files pay the
search cost. The RIS budget is ADAPTIVE (see _budget): trials scale with code
size, so a small code gets near-exhaustive coverage and a large one a
proportionate search; frontier-advancing codes get several independent deep
seeds (tens of thousands of trials each) before they earn the record.

Stage 1b (audit of 2026-10-08) is the orbit-fold pass,
heuristic_distance.orbit_fold_refute: symmetries read from the matrices,
and the lightest logical constant on the orbits of each cyclic subgroup
searched in the folded code, then re-validated on the full matrices. The
loop runs in the accelerator when it is built (gf2_fast.fold_rand_witness)
and in python otherwise, so the stage runs on every path; like stage 1, a
validated hit settles the verdict and a miss proves nothing. The in-verifier
quick pass and the weekly sweep run the same fold at a smaller budget
through refute_check. On a stabilizer code the stage also searches the
operators made of one Pauli letter (heuristic_distance.pure_type_min_logical):
all of them, with no seed, where the letter's kernel is small enough to
enumerate, and a sample of them where it is not. The receipt says which.

Stage 0 is the stabilizer-word pass, heuristic_distance.stabilizer_word_refute:
a block-cyclic code with a qubit deleted and the checks through it dropped
has logicals of weight (check weight - 1), the dropped checks themselves.
They are rebuilt from the surviving rows and proposed, without a search or
a seed; like stages 1 and 1b, only a proposal the pinned python stack
confirms counts, a validated hit settles the verdict, and a miss proves
nothing.

Stage 1c (audit of 2026-12-02) is a second searcher on the code distance:
Sisyphus (sisyphus_propose.py --code-side, in its own process), run on each
side of a CSS code of SISYPHUS_CODE_MIN_N qubits or more for a time that
grows with the claimed d (_sisyphus_code_seconds). A stabilizer (non-CSS)
code of that size has one search over its 2n columns (x | z), scored by
Pauli weight, for the time of both sides. The stage comes after the three
structural stages and before the RIS battery. Only a proposal the pinned
python stack confirms counts and a validated hit settles the verdict; a
miss proves nothing. If the search cannot run, the entry fails closed, as
in the circuit tier.

On a CSS code of SISYPHUS_ALONE_MIN_N qubits or more with a claimed d of
SISYPHUS_ALONE_MIN_D or more, the RIS battery is not run, neither its python
seeds nor its accelerated pass (RIS-fast): stage 1c is the general search
there, and a deep claim gets it a second time with another seed (audit of
2026-12-03; see the comment above SISYPHUS_ALONE_MIN_N). Every other claim
keeps the battery as it was.

The gate prices the DIFF, not just the code (issue #654): each changed file
is classified against its base-revision counterpart, because what changed
determines what could newly be over-claimed. A layout-only diff (checks and
distance byte-identical to base) skips refutation entirely -- the claim
already survived the gate when it merged and the weekly board sweep keeps
attacking it; everything a layout adds is recomputed deterministically by the
verifier. A tightening diff (a refutation-shaped correction: values strictly
down, new witnesses of exactly the new weights, upper_bound confidence,
nothing else touched) gets the standard shallow pass -- the entry just became
strictly less wrong, and the weekly sweep provides depth. A diff that adds or
raises witness_provenance.survived_samples gets the deep battery regardless
of record status: a survival stamp claims a deep null result and deters
future refuters, so it is itself the claim being vetted. Anything else --
new codes, edited checks, raised values, unclassifiable diffs -- fails closed
to the full existing behavior. Classification is recomputed from the git
diff, never taken from the PR's framing.

Entries with a circuit block (RFC 0001, issue #505) additionally face the
circuit-tier refutation (_circuit_refute): two bounded searches on each memory
circuit's re-derived DEM, RIS (circuit_tools.ris_dem) and then Sisyphus
(sisyphus_propose.py, in its own process), hunting an undetected logical fault
set lighter than the claimed d_circ; a find from either counts only once
circuit_tools.witness_errors confirms it. The circuit search is priced by the
same diff principle (circuit_gate_needed): it runs when the circuit claim
surface changed -- the
JSON's circuit block, or anything under circuits/<slug>/, whose diffs
map_changed routes here even when the JSON is untouched -- or when the entry
is new; an untouched circuit claim already survived its own gate. In
particular a diff that only adds or edits a circuit block classifies as
layout-only for the CODE tier (checks and distance are unchanged) yet still
pays the circuit search: the code-tier skip must never skip the claim that
actually changed.

Usage:
  python verify/gate_changed.py [--code-root PATH] [BASE] [files...]
    --code-root PATH  repository tree containing the submitted codes
    BASE     git ref to diff against (default origin/main); ignored if files given
    files    explicit code JSONs to gate (otherwise computed from the diff)
"""

import glob
import json
import math
import os
import secrets
import signal
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import circuit_tools as CT
import family_rules
import gf2
import heuristic_distance as H
import refutation_cache as RC
import validate_candidate as _validator
from build_receipt import make_receipt, write_receipt
from circuit_verify import MAX_DEM_MECHANISMS, SIDE_FILES
from qldpc_verify import file_size_error, generator_supports, is_stabilizer, renamed_codes, sides
from validate_candidate import validate_candidate

try:
    import gf2_fast as GF  # optional C++ accelerator (make fast); the
except ImportError:  # gate degrades to the python passes without it
    GF = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Fixed thread count for the fast pass so its verdict is reproducible from the
# printed seed alone (the per-thread RNG streams depend on the split).
FAST_THREADS = 4

# Wall-clock cap on the fast pass alone: it stops at its trial target or after
# this long, whichever comes first, and the receipt records the trials it
# completed. Per-trial cost grows with n, so an uncapped 8M-trial target
# outgrows the CI job at n~900+. 90 min matches the blocklength cap: the hosted
# runner reaches ~8M trials at n=1000 in about that long (CONTRIBUTING.md).
FAST_SECONDS = 90 * 60.0
# Above FAST_LARGE_N the 8M-trial target never completes inside FAST_SECONDS
# on the runner (measured: 2.51M trials in the 90 minutes at n = 978, k = 163
# on #7776; 3.1M at n = 996 on #7626; 3.5M at n = 668, k = 335 on #7436), so
# the pass's depth there is a time budget whatever the constant says, and the
# constant decides how long a large-n pull request waits. The pull-request
# gate bounds it at FAST_SECONDS_LARGE; the depth those entries get comes from
# refute-weekly.yml, which re-refutes every record with a fresh seed in
# 300-minute shards once they land (issue #7799).
FAST_LARGE_N = 600
FAST_SECONDS_LARGE = 30 * 60.0


def fast_seconds_for(n):
    """Return the accelerated pass's wall cap for a code of blocklength ``n``."""
    return FAST_SECONDS_LARGE if int(n) >= FAST_LARGE_N else FAST_SECONDS


# Slices let the deadline be checked between accelerator calls. Sizes depend on
# the target only (10k doubling to 200k, then flat), so the same seed replays
# the same slices on any machine and a trimmed run is a prefix of the full one.
# Overshoot past the deadline is at most one slice.
FAST_SLICE_MIN, FAST_SLICE_MAX = 10_000, 200_000
FAST_PROGRESS_SECONDS = 300.0


def fast_slices(trials):
    """Deterministic slice sizes summing to `trials` (see FAST_SLICE_MIN)."""
    out, size = [], FAST_SLICE_MIN
    while sum(out) < trials:
        out.append(min(size, trials - sum(out)))
        size = min(size * 2, FAST_SLICE_MAX)
    return out


# Structural (circulant generalized-bicycle) pass, issue #942. Trials are cheap
# here because the search space is one circulant block rather than the whole
# kernel -- measured ~50 us/trial at n=682 on 4 threads -- so a budget that
# would be extravagant for the general search costs seconds. Deep claims get the
# larger target; everything else gets enough to catch the gross over-claims.
STRUCT_TRIALS_DEEP = 400_000
STRUCT_TRIALS_STD = 50_000

# Orbit-fold pass (stage 1b; audit of 2026-10-08). The code's symmetries are
# read from the matrices and the lightest logical constant on the orbits of
# each cyclic subgroup is searched in the folded code -- the shape RIS cannot
# sample and the one 54 board entries were over-stated by (see
# heuristic_distance.orbit_fold_min_logical). Trials are per folded code and
# cheap (sub-millisecond: tens to a few hundred columns); the wall-clock cap
# bounds the pass on entries with many partitions. Measured with the C++
# loop on the largest board entries (n = 682, k = 172): 10,000 trials in
# 4-7 s, 50,000 in 15-28 s, and the bound kept tightening with trials (78 ->
# 66 at 300, 60 at 2,000, 58 at 50,000), so the budgets are set where the
# wall-clock is still a rounding error against the RIS battery.
FOLD_TRIALS_DEEP = 50_000
FOLD_TRIALS_STD = 10_000
FOLD_SECONDS_DEEP = 300.0
FOLD_SECONDS_STD = 60.0


def map_changed(paths):
    """Changed paths -> the code JSONs the gate must run on. A change to
    memory_x.stim or memory_z.stim under circuits/<slug>/ is a change to that
    entry's circuit-tier claim surface (the DEM is derived from them), so it
    maps back to codes/<slug>.json -- a schedule swap cannot dodge the gate by
    leaving the JSON untouched. Deleting legacy .dem files is ignored.
    """
    files = []
    for p in paths:
        parts = p.split("/")
        if len(parts) == 3 and parts[0] == "circuits" and parts[2] in ("memory_x.stim", "memory_z.stim"):
            p = f"codes/{parts[1]}.json"
        if p.endswith(".json") and p not in files:
            files.append(p)
    return files


def changed_codes(base, code_root=ROOT):
    try:
        out = subprocess.check_output(
            [
                "git",
                "diff",
                "--name-only",
                "--no-renames",
                f"{base}...HEAD",
                "--",
                "codes",
                "verify/fixtures",
                "circuits",
            ],
            cwd=code_root,
            text=True,
        )
    except Exception as e:
        print(f"could not compute diff vs {base}: {e}; failing closed")
        return None
    return map_changed(out.split())


def changed_codes_status(base: str, code_root: str = ROOT) -> dict | None:
    """{path: status} for codes changed vs base (A/M/D), rename-split like
    check_authorship.changed_codes so a refutation's rename stays visible.
    """
    try:
        out = subprocess.check_output(
            ["git", "diff", "--name-status", "--no-renames", f"{base}...HEAD", "--", "codes"], cwd=code_root, text=True
        )
    except (subprocess.CalledProcessError, OSError):
        return None
    changes = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0][:1]
        if status == "R" and len(parts) >= 3:
            if parts[1].endswith(".json"):
                changes[parts[1]] = "D"
            if parts[2].endswith(".json"):
                changes[parts[2]] = "A"
        elif parts[1].endswith(".json"):
            changes[parts[1]] = status
    return changes


def load_base_doc(base: str, path: str, code_root: str) -> dict | None:
    """Base-revision content of path, or None if unavailable."""
    try:
        out = subprocess.check_output(
            ["git", "show", f"{base}:{path}"], cwd=code_root, text=True, stderr=subprocess.DEVNULL
        )
        return json.loads(out)
    except (subprocess.CalledProcessError, OSError, json.JSONDecodeError):
        return None


def base_doc_for(f: str, doc: dict, base: str, code_root: str) -> dict | None:
    """The base doc this file revises: itself when modified, or the deleted
    codes/<n>-<k>-*.json a refutation renamed away. None for new codes or on
    any ambiguity (which downstream fails closed to the full gate).
    """
    changes = changed_codes_status(base, code_root)
    if changes is None:
        return None
    if changes.get(f) == "M":
        return load_base_doc(base, f, code_root)
    prefix = os.path.join(os.path.dirname(f), f"{doc.get('n')}-{doc.get('k')}-")
    dels = [p for p, s in changes.items() if s == "D" and p.startswith(prefix)]
    if len(dels) == 1:
        return load_base_doc(base, dels[0], code_root)
    return None


def renamed_entry_docs(base: str, code_root: str = ROOT) -> dict:
    """Return {new slug: document} for the entries this change renames with their code unchanged.

    A distance revision moves codes/<old>.json to codes/<new>.json, and
    check_submission_scope.py refuses it unless every entry that names the
    old slug follows to the new one. Those entries are verified from the base
    branch's checkout, which has only the old name, so this is the map
    qldpc_verify.verify() resolves the new one through.

    It holds an entry only when the change deletes codes/<old>.json, the base
    branch has that file, and the change adds exactly one codes/<new>.json
    with the same n, k, code_type and checks (qldpc_verify.renamed_codes). So
    whatever it names is a code the board already holds, and is on the board
    under the new name once the change merges; the change's own run verifies
    the renamed file like any other it adds. A diff or a file that cannot be
    read contributes nothing, and a reference to it fails as a missing entry.
    """
    gone, added = {}, {}
    for path, status in (changed_codes_status(base, code_root) or {}).items():
        folder, name = os.path.split(path)
        if folder != "codes" or status not in ("A", "D"):
            continue
        slug = os.path.splitext(name)[0]
        if status == "D":
            gone[slug] = load_base_doc(base, path, code_root)
            continue
        full = os.path.join(code_root, path)
        try:
            if not file_size_error(full):
                with open(full, encoding="utf-8") as f:
                    added[slug] = json.load(f)
        except (OSError, ValueError):
            continue
    renames = renamed_codes(gone, added)
    for old, new in sorted(renames.items()):
        print(f"note: codes/{new}.json is codes/{old}.json renamed; an entry that names it is checked against it")
    return {new: added[new] for new in renames.values()}


def structural_ok(verdict: dict) -> bool:
    """The structural soundness of a board edit, from a validate_candidate
    verdict. validate_candidate is the NEW-candidate pipeline: its overall
    'passed' includes gates that are meaningless for an in-place edit of a
    file already on the board -- dedup flags the code as an exact duplicate
    of itself, and novelty judges board advancement. What the gate must not
    say ok about is a file the VERIFIER rejects, so only gates.verify.ok is
    authoritative here.
    """
    return bool(((verdict.get("gates") or {}).get("verify") or {}).get("ok"))


def layout_entered_tighter_class(base_doc: dict | None, new_doc: dict) -> bool:
    """True when the diff's layout moves the code into a tighter locality
    class than it had at base. For a layout-only diff this is the only way
    the code can become a NEW record of a 2d-local cell (its n, k, d, w are
    unchanged, so record status in cells it already occupied cannot change);
    such a claim has never faced the deep battery and must not skip it.
    """
    return _locality_rank(new_doc) < _locality_rank(
        base_doc
        or {"n": new_doc.get("n"), "checks": new_doc.get("checks"), "code_type": new_doc.get("code_type", "CSS")}
    )


def _witness_weight(side_block: dict) -> int:
    """Return the weight of a stored witness.

    The support size of a CSS side's list, or the Pauli weight (qubits
    touched, a Y once) of a P side's {"X", "Z"} dict.
    """
    wit = side_block.get("witness") or []
    if isinstance(wit, dict):
        return len(set(wit.get("X") or []) | set(wit.get("Z") or []))
    return len(wit)


def _survival_raised(base_doc: dict | None, new_doc: dict | None) -> bool:
    """True if any side adds or raises witness_provenance.survived_samples."""
    bd = (base_doc or {}).get("distance") or {}
    nd = (new_doc or {}).get("distance") or {}
    for side in sides(new_doc or {}):
        bs = (bd.get(side) or {}).get("witness_provenance") or {}
        ns = (nd.get(side) or {}).get("witness_provenance") or {}
        nv = ns.get("survived_samples")
        if nv is None:
            continue
        bv = bs.get("survived_samples")
        if bv is None or nv > bv:
            return True
    return False


def classify_diff(base_doc: dict | None, new_doc: dict) -> tuple[str, str]:
    """Classify a changed code's diff for refutation pricing. Returns
    (cls, reason) with cls in {'new', 'stamp', 'layout-only', 'tightening',
    'full'}. Structural facts only -- witness validity is the verifier's job
    (verify_all runs before this gate in CI); anything unclassifiable is
    'full' (fail closed).
    """
    try:
        if base_doc is None:
            return "new", "no base counterpart"
        if _survival_raised(base_doc, new_doc):
            return "stamp", (
                "witness_provenance.survived_samples added or raised: the survival claim is what needs vetting"
            )
        frozen = ("checks", "n", "k", "code_type")
        for key in frozen:
            if base_doc.get(key) != new_doc.get(key):
                return "full", f"field '{key}' changed"
        if base_doc.get("distance") == new_doc.get("distance"):
            if base_doc.get("locality") != new_doc.get("locality"):
                return "layout-only", "checks and distance unchanged from base"
            return "layout-only", ("checks and distance unchanged from base (metadata-only diff)")
        if base_doc.get("locality") != new_doc.get("locality"):
            return "full", "distance and locality both changed (mixed diff)"
        bd, nd = base_doc.get("distance") or {}, new_doc.get("distance") or {}
        tightened = 0
        # a CSS code has sides X and Z; a stabilizer code the single Pauli
        # side P (code_type is frozen above, so base and new agree)
        for side in sides(new_doc):
            bs, ns = bd.get(side), nd.get(side)
            if bs is None or ns is None:
                return "full", f"distance.{side} missing"
            if bs == ns:
                continue
            bv, nv = bs.get("value"), ns.get("value")
            if not (isinstance(bv, int) and isinstance(nv, int) and nv < bv):
                return "full", (f"distance.{side}.value did not strictly decrease")
            if _witness_weight(ns) != nv:
                return "full", (f"distance.{side} witness weight does not equal the new value")
            if ns.get("confidence") != "upper_bound":
                return "full", (f"distance.{side}.confidence is not upper_bound at the corrected value")
            tightened += 1
        if tightened == 0:
            return "full", "distance changed without a side strictly decreasing"
        # d = min(dX, dZ) for a CSS code, d = P.value for a stabilizer code
        if nd.get("d") != min(nd[s].get("value") for s in sides(new_doc)):
            return "full", ("distance.d is not P.value" if is_stabilizer(new_doc) else "distance.d is not min(dX, dZ)")
        return "tightening", (f"{tightened} side(s) strictly decreased with matching witnesses")
    except (KeyError, TypeError, AttributeError, ValueError) as e:
        # every malformed-document shape fails closed; a genuine bug in this
        # function should raise and surface in CI, not silently price full
        return "full", f"unclassifiable ({type(e).__name__}: {e})"


def _locality_rank(doc):
    """Home locality class as a tightness rank: 0 = local-2d-single,
    1 = local-2d-bilayer, 2 = unrestricted. Mirrors the verifier's derivation
    (TRACKS.md): an honest layout -- full coverage, planar coordinates, at
    most `layers` qubits per site, distinct sites unit-spaced -- earns a class
    when the measured check radius is within the class cap; anything else is
    unrestricted. The verifier's honesty test and class caps both carry a
    1e-9 float tolerance (qldpc_verify: site_spacing_at_least_one, and
    `radius <= cap + 1e-9`), so this mirror must too: without it a layout
    whose spacing computes to 1.0 - 1e-16 is honest to the verifier (and is
    starred by the site, which reads the verifier's report) but ranks
    unrestricted here, and the budget gate then disagrees with the board
    about who is a record. verify/test_frontier_consistency.py pins this
    mirror to the verifier across all of codes/. Used only to pick the
    refutation BUDGET; the authoritative classification stays in
    qldpc_verify.
    """
    import math
    from collections import Counter

    loc = doc.get("locality")
    n = doc["n"]
    if not loc or len(loc.get("coordinates", [])) != n:
        return 2
    coords = loc["coordinates"]
    if {len(c) for c in coords} != {2}:  # the verifier's local classes are planar
        return 2
    layers = loc.get("layers", 1)

    def diam(sup):
        pts = [coords[q] for q in sup]
        return max((math.dist(a, b) for a in pts for b in pts), default=0.0)

    radius = max((diam(s) for s in generator_supports(doc)), default=0.0)
    mult = Counter(tuple(c) for c in coords)
    sites = sorted(mult)
    min_sp = min((math.dist(a, b) for i, a in enumerate(sites) for b in sites[i + 1 :]), default=float("inf"))
    if max(mult.values()) > layers or min_sp < 1.0 - 1e-9:
        return 2
    for rank, (lay, cap) in enumerate(((1, 4.0), (2, 7.0))):
        if layers <= lay and radius <= cap + 1e-9:
            return rank
    return 2


def _weight_rank(w):
    """Check-weight class as a tightness rank: weight-4 < weight-6 < weight-8
    < any weight.
    """
    return 0 if w <= 4 else 1 if w <= 6 else 2 if w <= 8 else 3


def board_has_entry(code_root, slug):
    """True when ``codes/<slug>.json`` exists under ``code_root`` (the checkout root, not its codes/ directory)."""
    return os.path.exists(os.path.join(code_root, "codes", slug + ".json"))


def board_record_slugs(code_root=ROOT):
    """Slugs that are records of their own primary-track CELL: undominated on
    (n, k, d, w) among board codes whose locality and weight classes are
    stricter or equal (the codes that share the cell under TRACKS.md nesting).
    A code that claims a cell record gets deeper refutation than a dominated
    one, so over-claims pay extra scrutiny exactly where gaming would matter.
    Cell-aware on purpose: a 2D-local record is a record even when a nonlocal
    code beats it globally, and it deserves the deep battery too. The code
    type is a cell dimension: CSS and stabilizer codes sit on
    separate boards, so neither can dominate the other.
    """
    rows = []
    for p in sorted(glob.glob(os.path.join(code_root, "codes", "*.json"))):
        try:
            d = json.load(open(p))
            w = max((len(s) for s in generator_supports(d)), default=0)
            rows.append(
                (
                    os.path.splitext(os.path.basename(p))[0],
                    d["n"],
                    d["k"],
                    d["distance"]["d"],
                    w,
                    _weight_rank(w),
                    _locality_rank(d),
                    d.get("code_type", "CSS"),
                )
            )
        except Exception:
            continue
    # A dominator shares the board and is no longer, so compare each row
    # only with the rows of its own code type at n no larger than its own:
    # the same relation as before, over the pairs that can satisfy it
    # (issue #5578, "compare within a cell").
    rec = set()
    by_type = {}
    for row in rows:
        by_type.setdefault(row[7], []).append(row)
    for group in by_type.values():
        group.sort(key=lambda r: r[1])
        for i, a in enumerate(group):
            dominated = False
            for j, b in enumerate(group):
                if b[1] > a[1]:
                    break  # sorted by n
                if (
                    j != i
                    and b[5] <= a[5]
                    and b[6] <= a[6]  # shares a's home cell
                    and b[2] >= a[2]
                    and b[3] >= a[3]
                    and b[4] <= a[4]
                    and (b[1] < a[1] or b[2] > a[2] or b[3] > a[3] or b[4] < a[4])
                ):
                    dominated = True
                    break
            if not dominated:
                rec.add(a[0])
    return rec


def _budget(n, deep, fast=False):
    """Adaptive refutation depth for a code with n qubits: (trials, seconds, seeds).

    Trials scale with n (the RIS target formula, without the flat 8000 cap the
    quick in-verifier pass uses), so small codes get near-exhaustive coverage and
    large codes a proportionate search instead of whatever fits a flat time box.
    The wall-clock cap scales alongside (per-trial cost measured at ~0.5-1.3+
    ms/trial for n = 72..336, with headroom); whichever binds first ends the
    search. Small codes finish their target early (measured: the deep pass on
    n=72 completes 33.6k trials in ~20 s/seed and stops); large codes fill the
    cap, which is therefore the CI cost ceiling. Either way this strictly
    deepens the old behavior, where the trial target was flat-capped at 8000 --
    reached in ~10 s -- so the deep pass's extra 120 s bought nothing.

    Deep (frontier-advancing) claims get independent seeds at ~60k-scale trial
    targets: the depth that exposed real over-claims which 8k-trial passes let
    through. How many python seeds depends on whether the C++ accelerator is
    available (``fast``): with it, ONE python seed remains as the audited floor
    and in-production canary (it would expose a false-negative bug in the
    extension by finding what the fast pass missed), and the reallocated
    wall-clock goes into a ~150x-deeper fast pass; without it, the pre-
    accelerator battery of 3 seeds runs unchanged, so a missing or broken
    extension can never leave the gate shallower than it was. Worst case per
    record claim is ~4 min of python RIS + the fast pass (or 3 x 240 s python-
    only); dominated rows stay cheap.

    The python seed counted here runs on a stabilizer code, and on a CSS code
    only when the extension is not built: with it, a CSS code's battery is the
    fast pass alone (_fast_ris_alone), and on a standard claim that pass takes
    the trials and seconds returned here.
    """
    per_trial = 0.0005 + 2.5e-6 * n  # seconds/trial, measured (both sides)
    if deep:
        trials = 25000 + 120 * n
        seconds = min(240.0, max(120.0, trials * per_trial * 3))
        return trials, seconds, (1 if fast else 3)
    trials = 2500 + 40 * n
    seconds = min(90.0, max(10.0, trials * per_trial * 4))
    return trials, seconds, 1


# Circuit-tier refutation budget (RFC 0001 step 6). The search reduces the
# r x m DEM check matrix in a random column order each trial (issue #2797;
# before it, a basis of the kernel, at ~2e-13 m^3 s per trial), so per-trial
# cost is ~cost * r^2 * m with r the detector count. Measured 2026-10-06 with
# the in-C++ trial loop on 4 threads: 4.9 ms at (r, m) = (810, 23,940),
# 44 ms at (1,002, 89,381), 132 ms at (1,728, 96,962), 277 ms at
# (2,304, 130,972), a constant of 3e-13 to 5e-13; 8e-13 leaves room for a
# slower runner, and the hard time cap inside ris_dem bounds CI even where
# the fit is off. The trial ceiling is 10x the old one, so a small DEM gets
# the depth the budget can pay for rather than stopping at 20,000. The pure numpy loop measured ~190x slower (922 ms against
# 4.9 ms on the first of those), hence the fallback factor. At the cap with
# r = m / 30 the 120 s target bought about 200 trials per basis (the old cap
# bought 38); at 600 s it buys about 1,000.
CIRCUIT_TRIAL_COST = 8.0e-13  # seconds per trial per (detectors^2 * mechanisms)
CIRCUIT_PY_FACTOR = 200  # numpy-loop fallback slowdown, measured
CIRCUIT_SECONDS = 600.0  # wall-clock target per basis. Was 120: at the
# n = 201-300 band's DEM sizes (113k-205k mechanisms, detectors 1,400-4,000)
# the 120 s target bought only the 12-62-trial floor (the pilot ledger,
# research/audits/pilot-n-cap-2026-12-02/results.jsonl), and the review of
# the n-cap raise (#8170) sized this target so the band is searched rather
# than admitted blind. At ~2.5 s/trial at (r, m) ~ (4,000, 200,000) that is
# ~240 trials per basis against the 12-62 the pilot measured; the 1.5x hard
# cap below bounds the
# worst basis at 15 min, and the deep circuit gate is diff-priced, so an
# unchanged entry pays none of this (verify.yml's 130-minute verify job
# keeps its worst case, one changed entry, inside its window).
CIRCUIT_MAX_TRIALS = 200_000  # raised 10x with the r^2 m search: on
# a small DEM (m ~ 2,000) the 120 s now
# buy ~60,000 trials where 20,000 took
# 15 s before (FarLab on #2811)
CIRCUIT_MIN_TRIALS = 12
CIRCUIT_DETECTORS_PER_MECHANISM = 1 / 30  # the densest ratio seen; used when
# the caller has no detector count


def _circuit_budget(m, fast, detectors=None):
    r = detectors if detectors else max(1, int(m * CIRCUIT_DETECTORS_PER_MECHANISM))
    per = CIRCUIT_TRIAL_COST * r * r * m * (1 if fast else CIRCUIT_PY_FACTOR)
    per = max(per, 0.002)
    trials = int(max(CIRCUIT_MIN_TRIALS if fast else 3, min(CIRCUIT_MAX_TRIALS, CIRCUIT_SECONDS / per)))
    return trials, CIRCUIT_SECONDS * 1.5


def circuit_gate_needed(base_doc, doc, circuits_diffed):
    """Diff-priced circuit gate decision: search only when the circuit claim
    surface changed -- the JSON's circuit block or the artifacts under
    circuits/<slug>/ -- or when there is no base to have gated it. An
    untouched claim already survived its own gate and the code-tier skip
    logic must never be the thing that skips a CHANGED circuit claim.
    """
    if "circuit" not in doc:
        return False
    if base_doc is None:
        return True
    return base_doc.get("circuit") != doc.get("circuit") or circuits_diffed


def _circuits_diffed(base, code_root, slug):
    """Did memory_x.stim or memory_z.stim under circuits/<slug>/ change vs base?
    Fails closed (True) when the diff cannot be computed.
    """
    try:
        out = subprocess.check_output(
            [
                "git",
                "diff",
                "--name-only",
                "--no-renames",
                f"{base}...HEAD",
                "--",
                f"circuits/{slug}/memory_x.stim",
                f"circuits/{slug}/memory_z.stim",
            ],
            cwd=code_root,
            text=True,
        )
        return bool(out.strip())
    except Exception:
        return True


# Second searcher of the circuit tier: Sisyphus (sisyphus-qec, pinned in
# pyproject.toml), run by verify/sisyphus_propose.py in its own process.
#
# Why a second searcher. ris_dem draws independent information sets on the
# whole DEM, and its trial cost grows as detectors^2 * mechanisms. Measured
# 2026-11-23 on 28 board circuits (X memory, 4 threads, one machine, the
# budget above): on the 12 DEMs under 40,000 mechanisms it reached the
# claimed weight within 5 s; on all 16 from 50,000 mechanisms up it ran 12
# to 231 trials and its lightest fault set weighed 19 to 354 against claims
# of 8 to 19, so at that size it could not have refuted any claim. Sisyphus
# (0.2.0) reached the claimed weight on all 28 and went below it on 7, in
# under a second of search each: an over-stated d_circ that ris_dem passes.
# It learns which columns to keep out of the information set and searches
# windows of whole rounds, so its cost does not grow the same way.
#
# What it may decide: nothing. It proposes a fault set; _circuit_refute
# re-derives the DEM itself and counts the proposal only if
# circuit_tools.witness_errors accepts it, the layering gf2_fast sits
# under. A wrong proposal is dropped, so the searcher can miss a refutation
# and cannot invent one.
#
# The budget is added to ris_dem's, which is left as it was. From
# SISYPHUS_LARGE_DEM mechanisms up the search runs SISYPHUS_MAX_SECONDS;
# below that it runs 15 s on the smallest DEMs and rises linearly, at the
# rate that would reach 60 s at the mechanism cap.
#
# What the large-DEM figure rests on: the sweep of 2026-11-25
# (research/audits/sisyphus_circuit_sweep-2026-11-25.json): Sisyphus 0.2.1,
# 60 s per basis, both bases of the 349 entries with 50,000 mechanisms or
# more, on four 4-core 15.6 GB Linux machines. 97 searches on 59 entries
# ended below the claim. The first lighter fault set appeared after a
# median of 0.42 s, 32 s at the 90th percentile, and 59 s at most, and 5 of
# the 97 came later than the linear rule alone would have allowed, which is
# why a large DEM gets the full 60 s. Nothing measures what a search longer
# than 60 s would add, and 5 searches in that sweep ended above a claim
# that is known to be reachable, so surviving this search proves nothing.
# Below SISYPHUS_LARGE_DEM there is no sweep: the linear rule stands on the
# 12 small DEMs of the 2026-11-23 sample, where Sisyphus held a fault set
# at the claimed weight within 5 s of the call.
#
# The limit bounds the search alone. Set-up (matrices, kernels, windows)
# took a median of 12.5 s in the sweep and 68.8 s at most, the largest
# figures being first calls on a machine, which also compile the kernels.
# SISYPHUS_GRACE, 120 s, is the room the hard kill leaves for it. It was
# 240 s, which let a proposer that hangs hold the job for 5 minutes per
# entry (vprusso's review of #7264); a hang fails the entry on the basis
# where it happens, so it is paid once per entry, 3 minutes now. The peak
# memory of the proposer's process group in the sweep was 1.18 GB at the
# median and 3.38 GB at most.
SISYPHUS_MIN_SECONDS = 15.0
# Raised from 60 to 300 with the n-cap raise (#8170): the sweep that set 60
# (2026-11-25) measured first lighter finds at a median of 0.42 s and 59 s
# at most, but the n = 201-300 pilot measured a proposer that spent ~258 s
# of SET-UP alone at 127,000 mechanisms (277-44-7) and so never reached its
# search window, failing the entry closed. 300 s covers that measured set-up
# plus the sweep's whole search range five times over; the campaign under
# research/audits/budget-n300-2026-12-03/ records the band's searches at
# this limit. SISYPHUS_GRACE stays 120 s: it is hang-room, not search time,
# and a hang now holds the job at most 7 minutes, paid once per entry.
SISYPHUS_MAX_SECONDS = 300.0
SISYPHUS_LARGE_DEM = 50_000
# The ramp from the minimum to the maximum below SISYPHUS_LARGE_DEM is a share
# of this many mechanisms. It was the tier cap when the ramp was set, and it
# stays at that value now that the cap is 300,000 (issue #7820), so raising
# the cap released larger memories without shortening the proposer's time
# on the small ones it already had.
SISYPHUS_RAMP_MECHANISMS = 135_000
SISYPHUS_GRACE = 120.0
SISYPHUS_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sisyphus_propose.py")
SISYPHUS_MARKER = "SISYPHUS_RESULT "


def _sisyphus_seconds(m):
    """Return the Sisyphus search limit, in seconds, for a DEM of m mechanisms."""
    if m >= SISYPHUS_LARGE_DEM:
        return SISYPHUS_MAX_SECONDS
    share = max(0.0, m / SISYPHUS_RAMP_MECHANISMS)
    return SISYPHUS_MIN_SECONDS + (SISYPHUS_MAX_SECONDS - SISYPHUS_MIN_SECONDS) * share


def _kill_group(proc):
    """Kill the process group that proc leads, and reap proc.

    proc must have been started with start_new_session=True, so that it leads
    a group of its own holding every process it started: for the Sisyphus
    proposer, its pool of workers. Killing proc alone would leave those
    running, and holding its output pipes open, so the read of those pipes
    is bounded too: if the group could not be signalled and a worker
    survives, this returns after 10 s and does not wait on it.
    """
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    try:
        proc.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                pipe.close()
        proc.wait()


def _sisyphus_propose(path, claim, seconds, seed, code_side=None):
    """Run the Sisyphus proposer on one memory circuit and return its record.

    With code_side ("X" or "Z"), path is a CSS code document instead and the
    proposer searches that side of it for a logical lighter than claim. With
    code_side "P" it is a stabilizer (non-CSS) document, and the witness
    indexes the 2n columns (x | z).

    The record is sisyphus_propose's: `lightest` (None when it found no fault
    set), `witness` (error indices of the flattened DEM, or qubit indices
    for a code side), and the run's own
    figures. Raises RuntimeError when the search cannot be run or does not
    answer: the package is missing, the process exits non-zero, it outlives
    seconds + SISYPHUS_GRACE (the whole process group is then killed, worker
    processes included), or its output is not the one line it promises. The
    caller fails closed on that, as it does on an unreadable circuit: a gate
    that quietly fell back to ris_dem would pass exactly the claims this
    search exists to catch.
    """
    cmd = [
        sys.executable,
        SISYPHUS_SCRIPT,
        path,
        "--below",
        str(int(claim)),
        "--seconds",
        f"{float(seconds):.1f}",
        "--seed",
        str(int(seed)),
    ]
    if code_side is not None:
        cmd += ["--code-side", code_side]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=float(seconds) + SISYPHUS_GRACE)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        raise RuntimeError(f"sisyphus search outlived {float(seconds) + SISYPHUS_GRACE:.0f} s and was killed") from None
    if proc.returncode != 0:
        tail = " | ".join((err or "").strip().splitlines()[-3:])
        hint = ""
        if "No module named 'sisyphus_qec'" in (err or ""):
            hint = " (sisyphus-qec is in the research extra: run the gate with `uv run --extra research`)"
        raise RuntimeError(f"sisyphus search exited {proc.returncode}: {tail}{hint}")
    lines = [ln for ln in out.splitlines() if ln.startswith(SISYPHUS_MARKER)]
    if len(lines) != 1:
        raise RuntimeError(f"sisyphus search printed {len(lines)} result lines, expected 1")
    try:
        rec = json.loads(lines[0][len(SISYPHUS_MARKER) :])
        lightest, wit = rec["lightest"], rec["witness"]
        ok = lightest is None or (
            isinstance(lightest, int)
            and not isinstance(lightest, bool)
            and isinstance(wit, list)
            and all(isinstance(i, int) and not isinstance(i, bool) for i in wit)
        )
    except (ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise RuntimeError("sisyphus search printed a result that is not in its declared shape")
    return rec


def _circuit_refute(doc, circuits_dir, seed, trials_override=None, sisyphus_seconds=None):
    """RFC 0001 step 6: two independent bounded searches on the DEM of each
    committed memory circuit, hunting an undetected logical fault set lighter
    than the claimed d_circ: ris_dem, then Sisyphus when ris_dem found nothing
    lighter (see the comment above _sisyphus_seconds). The DEM is RE-DERIVED
    from the .stim with the pinned stim -- the search substrate is never the
    committed .dem taken on faith -- and a find from either search only
    counts after the pinned witness check confirms it, exactly the layering
    the code-distance gate uses. Returns (hits, notes): hits maps basis ->
    (found_weight, witness, claimed); notes are per-basis "ok" summaries.
    Raises on unreadable artifacts and on a Sisyphus search that could not
    run (caller fails closed).

    sisyphus_seconds is the Sisyphus search limit per basis; None takes it
    from the DEM's size, which is what the gate does. 0 skips that search and
    is for callers that want ris_dem alone, such as the tests of that layer.
    """
    import stim

    hits, notes = {}, []
    for side in ("X", "Z"):
        claim = int(doc["circuit"]["d_circ"][side]["value"])
        base = os.path.join(circuits_dir, SIDE_FILES[side])
        circuit = stim.Circuit(open(base + ".stim").read())
        dem = CT.derive_dem(circuit)
        m = dem.num_errors
        if m > MAX_DEM_MECHANISMS:
            raise ValueError(f"{side}: {m} mechanisms exceeds the tier cap {MAX_DEM_MECHANISMS}")
        Hd, L = CT.dem_matrices(dem)
        # `fast` keys on the DEM entry point specifically: a stale extension
        # without it drops ris_dem to the numpy loop and must be budgeted so.
        trials, cap = _circuit_budget(
            m, CT._GF is not None and hasattr(CT._GF, "dem_rand_witness"), detectors=dem.num_detectors
        )
        if trials_override:
            trials = trials_override
        w, wit = CT.ris_dem(Hd, L, trials, seed=seed, max_seconds=cap)
        del Hd, L  # up to 1.7 GB at the mechanism cap; the proposer builds its own
        if w is not None and w < claim and not CT.witness_errors(dem, wit, w):
            hits[side] = (w, wit, claim)
            continue
        note = f"{side} ok (m={m}, {trials} trials, lightest {w} vs claimed {claim}"
        seconds = _sisyphus_seconds(m) if sisyphus_seconds is None else float(sisyphus_seconds)
        if seconds > 0 and claim > 1:
            rec = _sisyphus_propose(base + ".stim", claim, seconds, seed)
            sw, swit = rec["lightest"], rec["witness"]
            found = f"lightest {sw}"
            if sw is not None and sw < claim:
                if not CT.witness_errors(dem, swit, sw):
                    hits[side] = (sw, swit, claim)
                    continue
                # Say so: "lightest 4 vs claimed 5" beside "ok" would read as a refutation that was let through.
                found = f"a proposal of weight {sw} that witness_errors rejected, so nothing lighter than the claim"
            note += (
                f"; sisyphus {rec.get('version')}: {rec.get('search_seconds')} s of {seconds:.0f}, "
                f"{rec.get('steps')} steps, {found}"
            )
        notes.append(note + ")")
    return hits, notes


def _validated_logical(HX, HZ, n, w, side, support):
    """Confirm an accelerator proposal under the pinned python stack.

    True iff (weight w, side, support) is a genuine nontrivial logical of
    exactly that weight; anything else is never trusted.
    """
    v = np.zeros(n, dtype=np.int8)
    v[list(support)] = 1
    Hcheck = HZ if side == "X" else HX
    L = gf2.logical_basis(HX, HZ) if side == "X" else gf2.logical_basis(HZ, HX)
    return int(v.sum()) == w and not ((Hcheck @ v) % 2).any() and bool(((L @ v) % 2).any())


def _validated_pauli(A, B, n, w, support):
    """Return the Pauli {"X", "Z"} witness of a proposal on a stabilizer code, or None when it does not hold.

    support indexes the 2n columns (x | z). It holds iff the pinned python
    stack confirms a nontrivial logical of Pauli weight exactly w.
    """
    v = np.zeros(2 * n, dtype=np.int8)
    v[list(support)] = 1
    if int(H.pauli_weight_rows(v[None, :], n)[0]) != w or not H.valid_pauli_logical(v, A, B):
        return None
    return H.pauli_witness(v, n)


def _revalidated_hits(doc, hits):
    """Keep only the restored witnesses the pinned stack still confirms.

    A cached refutation is reused, a cached clean result never is, and the
    asymmetry rests entirely on this: a witness is a checkable fact. The
    cache directory is writable by the submitted tree's own build step, so a
    record arriving from it is a proposal exactly like an accelerator
    proposal, and it is confirmed the same way before anything is believed.
    The side is not stored, so both are tried; a refutation is a lighter
    nontrivial logical on either side. A stabilizer code's witness is the
    Pauli {"X", "Z"} dict, checked against (A | B) by its Pauli weight.
    """
    if is_stabilizer(doc):
        return _revalidated_pauli_hits(doc, hits)
    n = int(doc["n"])
    claimed = int(doc["distance"]["d"])
    HX = H._matrix(doc["checks"]["X"], n)
    HZ = H._matrix(doc["checks"]["Z"], n)
    out = {}
    for m, (w, support) in hits.items():
        try:
            w = int(w)
            support = [int(q) for q in support]
        except (TypeError, ValueError):
            continue
        if w >= claimed or not support or max(support) >= n or min(support) < 0:
            continue
        if any(_validated_logical(HX, HZ, n, w, side, support) for side in ("X", "Z")):
            out[m] = (w, support)
    return out


def _revalidated_pauli_hits(doc, hits):
    """_revalidated_hits for a stabilizer code; a malformed record is dropped."""
    n = int(doc["n"])
    claimed = int(doc["distance"]["d"])
    A, B = H.stabilizer_matrices(doc)
    out = {}
    for m, (found, witness) in hits.items():
        try:
            w = int(found)
            x, z = ([int(q) for q in witness[side]] for side in ("X", "Z"))
        except (TypeError, ValueError, KeyError):
            continue
        support = x + z
        if w >= claimed or not support or max(support) >= n or min(support) < 0 or len(set(support)) != w:
            continue
        v = np.zeros(2 * n, dtype=np.int8)
        v[x] = 1
        v[[n + q for q in z]] = 1
        if H.valid_pauli_logical(v, A, B):
            out[m] = (w, H.pauli_witness(v, n))
    return out


def _fast_refute(doc, seed, trials, max_seconds=None):
    """Deep RIS via the optional C++ accelerator, kept SOUND the same way the
    python passes are: the accelerator only proposes (weight, side, support);
    a find counts as a refutation only after the pinned python stack confirms
    the support is a genuine nontrivial logical of that weight, lighter than
    the claim. Invalid proposals are never trusted -- and never allowed to
    hide a valid one: every proposal below the claim is kept and validated in
    ascending weight until one holds, so a bogus lighter proposal from a later
    slice cannot mask a genuine refutation from an earlier one.

    Stops after `trials` permutations or `max_seconds` wall-clock, whichever
    comes first. The accelerator is driven in slices whose sizes depend only on
    `trials` (fast_slices), each with its own derived seed, and the deadline is
    checked between slices; a re-run with the same seed replays the same slices
    in the same order on any machine, so a time-trimmed run is a prefix of the
    full one. Returns the refute_check tuple shape
    (refuted, d, witness, trials_completed) -- the LAST field is the count
    actually searched, which is what the receipt must record.

    A stabilizer code is searched through its symplectic
    doubling H'_X = (A | B), H'_Z = (B | A): the accelerator's Hamming weight
    over 2n bits is an upper bound on the Pauli weight, so each proposal is
    mapped back to a Pauli operator, validated, and RE-SCORED by Pauli weight
    before it is compared with the claim; the witness is then the Pauli
    {"X", "Z"} dict the verifier reads.
    """
    n = doc["n"]
    stab = is_stabilizer(doc)
    if stab:
        A, B = H.stabilizer_matrices(doc)
        HX, HZ = H.doubled_matrices(A, B)
    else:
        HX = H._matrix(doc["checks"]["X"], n)
        HZ = H._matrix(doc["checks"]["Z"], n)
    claimed = int(doc["distance"]["d"])
    t0 = time.monotonic()
    deadline = (t0 + max_seconds) if max_seconds else None
    done, proposals = 0, []  # proposals: (w, side, support)
    last_report = t0
    use_stop_below = not stab
    best_below = claimed
    for i, t in enumerate(fast_slices(trials)):
        if use_stop_below:
            try:
                w, side, support = GF.distance_rand_witness(
                    HX,
                    HZ,
                    trials=t,
                    seed=seed + i * 1_000_003,
                    pair_depth=8,
                    threads=FAST_THREADS,
                    stop_below=best_below,
                )
            except TypeError:
                use_stop_below = False
                w, side, support = GF.distance_rand_witness(
                    HX, HZ, trials=t, seed=seed + i * 1_000_003, pair_depth=8, threads=FAST_THREADS
                )
        else:
            w, side, support = GF.distance_rand_witness(
                HX, HZ, trials=t, seed=seed + i * 1_000_003, pair_depth=8, threads=FAST_THREADS
            )
        done += t
        if side and stab:
            v = np.zeros(2 * n, dtype=np.int8)
            v[list(support)] = 1
            v = H._pauli_from_doubled(v, side, n)
            # Pauli weight, not the accelerator's Hamming weight over 2n bits
            wp = int(H.pauli_weight_rows(v[None, :], n)[0])
            proposals.append((wp, "P", tuple(int(q) for q in np.nonzero(v)[0])))
        elif side:
            wi = int(w)
            sup = tuple(sorted(int(q) for q in support))
            if use_stop_below and wi < best_below:
                if _validated_logical(HX, HZ, n, wi, side, sup):
                    # Tighten stop_below for subsequent slices while continuing to
                    # collect proposals across the full slice schedule so we still
                    # report the lightest validated witness.
                    best_below = wi
                else:
                    # A bogus sub-claim proposal must never stop later slices early.
                    use_stop_below = False
            proposals.append((wi, side, sup))
        now = time.monotonic()
        if deadline and now >= deadline:
            break
        if now - last_report >= FAST_PROGRESS_SECONDS:
            best = min(proposals, default=None)
            print(
                f"  RIS-fast: {done:,}/{trials:,} trials, {now - t0:.0f}s, best w={best[0] if best else None}",
                flush=True,
            )
            last_report = now
    if done < trials:
        best = min(proposals, default=None)
        print(
            f"  RIS-fast: wall-clock cap reached after {done:,}/{trials:,} "
            f"trials ({time.monotonic() - t0:.0f}s); best proposal "
            f"w={best[0] if best else None}",
            flush=True,
        )
    # Lightest first; the first proposal the python stack validates wins.
    for w, side, support in sorted(set(p for p in proposals if p[0] < claimed)):
        if stab:
            v = np.zeros(2 * n, dtype=np.int8)
            v[list(support)] = 1
            if H.valid_pauli_logical(v, A, B):
                return True, w, H.pauli_witness(v, n), done
        elif _validated_logical(HX, HZ, n, w, side, support):
            return True, w, list(support), done
    # No validated refutation. Report the lightest non-improving proposal as
    # the found weight (as before); an invalid sub-claim proposal reports None.
    above = min((p[0] for p in proposals if p[0] >= claimed), default=None)
    return False, above, None, done


def _structural_refute(doc, seed, trials):
    """Structure-aware refutation for circulant generalized-bicycle codes
    (issue #942). A GB code is H_X = [circ(a) | circ(b)]; a logical supported on
    a SINGLE block is constrained only by that block, so hunting one searches
    the kernel of one L x L circulant instead of the full n-column kernel (96
    dimensions instead of 427 on the reported [[682,172]] entry). That is why
    this finds in seconds what millions of general trials miss.

    The structure is detected from H by the accelerator, never read from the
    submission's `family` tag: that tag is self-declared and unverifiable, and a
    mislabelled or untagged entry must not slip past the stronger search. A code
    that is not a circulant GB reports block_size 0 and costs microseconds.

    SOUND on the same terms as _fast_refute: the accelerator only proposes, and
    the find counts only after the pinned python stack confirms the support is a
    genuine nontrivial logical of that weight, lighter than the claim. Returns
    the refute_check tuple shape: (refuted, d, witness, trials).

    CSS only: the circulant-block structure is a property of (H_X, H_Z), so a
    stabilizer code reports nothing searched and goes to the general battery.
    """
    if is_stabilizer(doc):
        return False, None, None, 0
    n = doc["n"]
    HX = H._matrix(doc["checks"]["X"], n)
    HZ = H._matrix(doc["checks"]["Z"], n)
    w, side, support, block = GF.circulant_gb_witness(
        HX, HZ, trials=trials, seed=seed, pair_depth=8, threads=FAST_THREADS
    )
    if not block:
        return False, None, None, 0  # not a circulant GB: nothing searched
    claimed = int(doc["distance"]["d"])
    if not side or w >= claimed:
        return False, (w if side else None), None, trials
    v = np.zeros(n, dtype=np.int8)
    v[list(support)] = 1
    Hcheck = HZ if side == "X" else HX
    L = gf2.logical_basis(HX, HZ) if side == "X" else gf2.logical_basis(HZ, HX)
    valid = int(v.sum()) == w and not ((Hcheck @ v) % 2).any() and bool(((L @ v) % 2).any())
    if not valid:
        return False, None, None, trials
    return True, w, sorted(int(q) for q in support), trials


# Sisyphus on the code distance (stage 1c): the proposer of the circuit tier,
# run on one side of the code at a time (sisyphus_propose.py --code-side).
#
# What it may decide: nothing, as in the circuit tier. It proposes a support;
# _sisyphus_code_refute counts it only if _validated_logical confirms, on the
# submitted matrices, a nontrivial logical of exactly that weight below the
# claim. A wrong proposal is dropped, so the stage can miss a refutation and
# cannot invent one. A validated hit settles the verdict and skips the RIS
# battery, like a hit of stages 0, 1 and 1b; a miss proves nothing and the
# battery runs unchanged (except where SISYPHUS_ALONE_MIN_N below applies).
#
# What the budget rests on: research/audits/sisyphus_code_recall-2026-12-02.json
# and the two sisyphus_code_sweep-2026-12-02 records beside it (Sisyphus
# 0.2.1, 4 workers, four-thread shares of one machine; read in
# research/audits/README.md). The recall record holds the 324 corrections
# since 2026-10-01 that took an entry's d down, each searched below its old d
# for 120 s per side on five seeds. Stages 0 to 1b refute 83 of those old
# entries. Of the other 241, this rule (SISYPHUS_CODE_SECONDS_PER_WEIGHT
# seconds per unit of the claimed d on each side, between the minimum and the
# maximum) catches 91 to 109 depending on the seed, 41.0% on average; half of
# the catching runs had their logical within 11.4 s. On a one-in-four sample
# of the 241 (61 entries) the RIS battery at its deep budget refuted 3, one
# of which no seed of this search caught, so the battery was left as it was
# (SISYPHUS_ALONE_MIN_N below says where the battery has since been replaced,
# and on what evidence).
# The time is what matters, not the number of seeds. Scored from the times
# the record keeps for each seed, two seeds of half the time each, or four
# of a quarter, catch the same share to within a point (41.7% and 41.2%),
# and two seeds of the full time catch 48.5%. One seed at the audited rule
# is the simplest stage with that yield.
#
# Above a claimed d of about 40 the search reaches the claimed weight itself
# on fewer than one side in five (49 of 273 sides at 40 to 59, 10 of 229 from
# 60), so surviving it proves nothing there.
# From a claimed d of 40 (deep_sisyphus.DEEP_MIN_D) a pull request also gets
# the deep stage of verify/deep_sisyphus.py, in CI jobs of its own beside
# this one: several more seeds of this search, each for longer.
#
# Below SISYPHUS_CODE_MIN_N qubits the stage does not run. Every one of the
# 324 corrected entries has 250 qubits or more, and the sweep found no logical
# below d on any of the 2,063 CSS entries under 250. 100 leaves a margin
# under the smallest code the stage has been seen to matter on, at a mean of
# 41 s per entry between 100 and 249 qubits.
#
# Cost in the sweep of the 3,718 CSS entries: a median of 75 s and at most
# 243 s per entry from 250 qubits, 0.18 GB of memory at most, set-up under
# half a second once the kernels are compiled. A first call on a machine
# compiles them, which SISYPHUS_GRACE covers as it does for the circuit tier.
SISYPHUS_CODE_SECONDS_PER_WEIGHT = 2.0
SISYPHUS_CODE_MIN_SECONDS = 5.0
SISYPHUS_CODE_MAX_SECONDS = 120.0
SISYPHUS_CODE_MIN_N = 100
#
# A stabilizer (non-CSS) code is searched once, over the 2n columns (x | z)
# (sisyphus_propose.propose_pauli), so it gets the time of both sides of a CSS
# code. What that rests on: sisyphus_pauli_recall-2026-12-24.json, beside the
# records above. It is a random 40 of the 86 corrections since 2026-09-01 that
# lowered the d of a stabilizer entry of 100 qubits or more, each old claim
# searched on one seed. 25 of the 40 are refuted: 12 of the 14 that claimed 40
# or less, and 13 of the 26 above. The misses are not close calls: a claim of
# 64 whose code has a logical of 26 survived with nothing under 94 found. So
# surviving the search proves nothing, and both RIS passes still run after it.
# Time per side of a stabilizer code, as a multiple of a CSS side's.
SISYPHUS_PAULI_SHARE = 2.0


def _sisyphus_code_seconds(d):
    """Return the Sisyphus search limit, in seconds per side, for a claimed distance d."""
    return min(SISYPHUS_CODE_MAX_SECONDS, max(SISYPHUS_CODE_MIN_SECONDS, SISYPHUS_CODE_SECONDS_PER_WEIGHT * d))


# Where stage 1c stands alone: no RIS battery.
#
# What changes: on a CSS code of SISYPHUS_ALONE_MIN_N qubits or more with a
# claimed d of SISYPHUS_ALONE_MIN_D or more, the RIS battery is not run,
# neither the python seeds nor RIS-fast, with or without the accelerator. A
# deep claim gets the stage 1c search once more instead, with another seed
# and the same limit per side; a standard claim is left with the one run of
# stage 1c it already had. Same soundness terms as stage 1c: a proposal counts
# only after _validated_logical confirms it, and a search that cannot run
# fails the entry closed.
#
# What is given up, and it is a matter of trust more than of yield: such a
# claim faces no random-information-set search at the pull request any more,
# so nothing but the structural stages stands beside one outside package
# (sisyphus-qec, pinned in pyproject.toml). The python seed was the audited
# floor of the battery and the check on the accelerator; with RIS-fast not
# run here it has no accelerator to check, and the records below say what it
# found. The weekly sweep (refute_board.py) still runs the python search on
# every record with a fresh seed.
#
# What it rests on: research/audits/sisyphus_code_pr_refutations-2026-12-03.json
# and the battery record beside it (read in research/audits/README.md). The
# set is every CSS document a RIS stage refuted in a pull-request run whose
# log was still kept on 2026-12-03: 215 documents of 189 codes, 209 to 996
# qubits, claimed d of 12 to 117, 142 of them refuted by RIS-fast alone. It is
# biased towards RIS: a document is in it because RIS caught it.
#   * Stages 0 to 1b as they are today refute 83 of the 215. Of the other
#     132, one run of stage 1c at its rule refutes 121 to 125 depending on
#     the seed (93.0% on average), 116 on all five seeds and 4 on none, at a
#     mean of 26.6 s per document. All 73 documents the python RIS seed
#     caught at the time are caught on every seed.
#   * The 16 of the 132 that some seed misses all claim a d of 36 or more.
#     On those, the battery at today's deep budget, three seeds each: the
#     python seed refuted none of 48 runs and RIS-fast 7 of 48 (10 documents
#     on no seed), in 330 to 1,850 s per run. The search refuted the same 16
#     on 34 of 80 runs.
#   * So, per pass over the 132, RIS-fast after stage 1c is worth about 0.9
#     documents in expectation and a second seed of the search about 2.3
#     (each document's miss rate on the first seed times the other stage's
#     catch rate on it). One document was caught by RIS-fast (one seed of
#     three) and by no seed of the search.
#   * The python seed, then: none of those 48 runs, and none of the sample
#     of 61 in the older recall record, where the battery as a whole refuted
#     3. Nothing in either record is a document the python seed refutes and
#     the search does not. The standard budget of the python search is
#     smaller than the deep one measured here.
# The older recall record agrees on the second seed: there, two seeds of the
# search catch 48.5% against 41.0% for one.
#
# The bounds are the edge of that set, not a measured threshold: it holds no
# document under 209 qubits and none claiming less than 12, so below either
# bound the battery stays. So it does for stabilizer (non-CSS) codes: stage
# 1c searches them, but nothing in either record is one. Under SISYPHUS_CODE_MIN_N qubits the python search is
# the only general search a standard claim gets, and nothing here measures it
# there.
#
# Cost for a deep claim nothing refutes: the second seed adds at most twice
# the stage 1c limit (240 s at a claimed d of 60 or more) where the python
# seed took about 240 s and RIS-fast its trial target or its wall cap (330 to
# 1,850 s on the 16 documents above, 30 minutes from FAST_LARGE_N qubits).
SISYPHUS_ALONE_MIN_N = 200
SISYPHUS_ALONE_MIN_D = 12
SISYPHUS_SECOND_SEED_OFFSET = 19


def _sisyphus_replaces_ris(doc):
    """Report whether doc's claim is searched by stage 1c alone, with no RIS battery."""
    return (
        not is_stabilizer(doc)
        and int(doc["n"]) >= SISYPHUS_ALONE_MIN_N
        and int(doc["distance"]["d"]) >= SISYPHUS_ALONE_MIN_D
    )


# Where the RIS battery is the accelerated pass alone: no python seed.
#
# What changes: on a CSS code, when the accelerator is built, the battery no
# longer runs the python RIS seed. A deep claim keeps RIS-fast at the target
# and wall cap it had. A standard claim, which had the python seed and nothing
# else from the battery, gets RIS-fast instead at the python seed's own trial
# target and time limit (_budget), from the same matrices: both searches take
# their trial count per side, so the depth is the same and the pass takes a
# fraction of the time. Nothing changes without the accelerator (the python
# seeds run as before, three of them on a deep claim), on a stabilizer
# (non-CSS) code, or where stage 1c stands alone (SISYPHUS_ALONE_MIN_N).
#
# What is given up: the python seed was the audited floor of the battery and
# the check on the accelerator, the search that would find what a wrong
# extension missed. On a CSS pull request that check is no longer made. It
# remains in three places: every RIS-fast find still counts only after the
# pinned python stack confirms it (_fast_refute), so a wrong extension can
# miss a logical but cannot invent one; the weekly sweep (refute_board.py)
# runs the python search on every record with a fresh seed; and a build
# without the extension falls back to the python seeds.
#
# What it rests on: research/audits/python_ris_outside_the_cut-2026-12-04.json
# (read in research/audits/README.md), every refutation the gate printed in a
# pull-request run whose log was still kept on 2026-12-03 (273 runs of a
# document, 2026-09-05 onwards), split by whether stage 1c takes the claim
# alone.
#   * Outside those claims, CSS: one refutation, by the orbit fold. Neither
#     the python seed nor RIS-fast refuted a CSS claim under
#     SISYPHUS_ALONE_MIN_N qubits or under a claimed d of SISYPHUS_ALONE_MIN_D
#     in those three months, so there is no catch of the python seed here to
#     lose, and none of RIS-fast to show it finds them.
#   * Across the whole record the python seed refuted 73 CSS documents (74
#     runs, 209 to 684 qubits), and RIS-fast refuted the document in every
#     one of those runs. No CSS document in it is one the python seed caught
#     and the accelerated pass did not.
#   * RIS-fast ran in every run where a RIS search refuted anything, so the
#     record holds no refutation of a standard claim by either search: the
#     standard pass above is a like-for-like replacement, not a measured one.
#
# Why stabilizer codes keep the python seed: 22 of the runs are of stabilizer
# codes (20 documents), and one of them, a claim of 21 on 139 qubits, is the
# python seed's alone. RIS-fast searched that document too: its last progress
# line reads 5.31 million trials of 6.25 million with nothing under 21, and it
# reported no find. The python search scores Pauli weight
# (heuristic_distance.ris_min_pauli_logical); RIS-fast searches the symplectic
# doubling and scores Hamming weight over 2n bits, where a Y counts twice, and
# only re-scores what that search proposes. The witness the python seed found
# has weight 19 with 8 Y, weight 27 in the doubling. On a CSS code the two
# searches score the same thing.
def _fast_ris_alone(doc):
    """Report whether doc's RIS battery is the accelerated pass with no python seed."""
    return GF is not None and not is_stabilizer(doc)


# The trial target of RIS-fast on a deep CSS claim under SISYPHUS_ALONE_MIN_D
# at SISYPHUS_ALONE_MIN_N qubits or more.
#
# What changes: such a claim had the deep target every deep claim has, 150
# times the python trial target and at most 8 million per side (7.35 million
# at 200 qubits, 8 million from 237). It now gets FAST_LOW_D_TRIALS, or what
# the model below asks for when that is more, and never more than before. The
# wall cap, the seed and the validation of a find are unchanged. Nothing
# changes for a standard claim (its target is already smaller), for a
# stabilizer (non-CSS) code, under SISYPHUS_ALONE_MIN_N qubits, or from a
# claimed d of SISYPHUS_ALONE_MIN_D, where stage 1c stands alone.
#
# The model. RIS row-reduces a kernel of dimension r on a random information
# set, and a fixed codeword of weight w is one of the reduced rows exactly
# when one of its w positions falls in that set:
#     p(w) = w * C(n - w, r - 1) / C(n, r)
# The trials that leave a miss probability FAST_LOW_D_MISS for one such
# codeword are ln(1 / FAST_LOW_D_MISS) / p(w). _ris_trials_for_one_codeword
# takes the worst w under the claim on the side with the larger kernel. It
# counts a single codeword and ignores the pair candidates the accelerator
# also scores, so it asks for more trials than a real code needs. It assumes
# the information set is a uniform random set of columns.
#
# What is given up: depth beyond the model on these claims. A logical under
# the claim that RIS reaches less often than the model says (one the random
# information set is biased against) had up to 8 million trials to turn up and
# now has FAST_LOW_D_TRIALS. Stage 1b (the orbit fold) and stage 1c (Sisyphus)
# still run before this pass on every such claim.
#
# What it rests on: research/audits/ris_fast_low_d_target-2026-12-07.json
# (read in research/audits/README.md), over the 727 CSS entries on the board
# at 200 qubits or more with a claimed d of 2 to 11 (200 to 1,000 qubits).
#   * Measured, three seeds each with this pass's own settings: every seed
#     reached a validated logical of the claimed weight within 16,384 trials,
#     720 of the 727 entries within 1,024 on every seed, 666 within the first
#     16. A logical of weight d is what refutes a claim of d + 1 on that code.
#   * The model, at a miss probability of 1 in 1,000: at most 121,411 trials
#     on any of the 727, and under 10,000 on 706 of them. The entries that ask
#     for the most are high-rate codes claiming 10 or 11. FAST_LOW_D_TRIALS is
#     about twice that maximum.
#   * No correction of a CSS entry in this region is on main: of 404 distance
#     revisions read from commit subjects, one lies in it, a stabilizer code
#     corrected by the orbit fold. No pull-request run in the record of
#     research/audits/python_ris_outside_the_cut-2026-12-04.json has a RIS
#     refutation of a CSS claim here either.
# So the record holds no over-claim in this region that RIS caught at any
# depth: the target rests on the model and on how fast the search reaches
# logicals that are there, not on a caught over-claim.
#
# Why the model stays in the rule: a claim of 11 on 1,000 qubits with kernels
# of dimension 800 (a rate of 0.6) needs 1.93 million trials by it, more than
# FAST_LOW_D_TRIALS. The board holds no such entry, and the rule gives one
# those trials when it comes.
FAST_LOW_D_TRIALS = 250_000
FAST_LOW_D_MISS = 1e-3


def _ris_trials_for_one_codeword(n, kernels, d, miss=FAST_LOW_D_MISS):
    """Return the RIS trials that miss one codeword lighter than d with probability `miss`.

    kernels are the dimensions of the two kernels searched (n minus the rank
    of each side's checks). The answer is for the worst weight under d in the
    larger kernel, by the model in the comment above FAST_LOW_D_TRIALS, and is
    infinite when such a codeword cannot be a reduced row at all.
    """
    worst = 1.0
    for r in kernels:
        for w in range(1, d):
            if r < 1 or r - 1 > n - w:
                return math.inf
            log_p = (
                math.log(w)
                + math.lgamma(n - w + 1)
                - math.lgamma(r)
                - math.lgamma(n - w - r + 2)
                - (math.lgamma(n + 1) - math.lgamma(r + 1) - math.lgamma(n - r + 1))
            )
            worst = min(worst, math.exp(log_p) if log_p > -700 else 0.0)
    if worst <= 0.0:
        return math.inf
    return math.log(1 / miss) / worst


def _fast_target(doc, deep, trials):
    """Return the trial target per side of doc's RIS-fast pass.

    trials is the python trial target of _budget. A standard claim gets that;
    a deep claim gets 150 times it, at most 8 million. A deep CSS claim under
    SISYPHUS_ALONE_MIN_D at SISYPHUS_ALONE_MIN_N qubits or more gets
    FAST_LOW_D_TRIALS instead, raised to what _ris_trials_for_one_codeword
    asks for (rounded up to a whole slice) and never above the deep target.
    """
    if not deep:
        return trials
    target = min(8_000_000, 150 * trials)
    n, d = int(doc["n"]), int(doc["distance"]["d"])
    if is_stabilizer(doc) or n < SISYPHUS_ALONE_MIN_N or d >= SISYPHUS_ALONE_MIN_D:
        return target
    kernels = [n - int(gf2.rank(H._matrix(doc["checks"][side], n))) for side in ("X", "Z")]
    need = _ris_trials_for_one_codeword(n, kernels, d)
    if need >= target:
        return target
    return min(target, max(FAST_LOW_D_TRIALS, math.ceil(need / FAST_SLICE_MIN) * FAST_SLICE_MIN))


def _sisyphus_code_refute(doc, doc_path, seed, seconds=None):
    """Search a code with Sisyphus for a logical lighter than the claimed d (stage 1c).

    The search is bounded in time (see the comment above
    _sisyphus_code_seconds). On a CSS code X is searched first, and Z only if
    X gave no validated hit. A stabilizer (non-CSS) code has the one side
    "P", searched for the time of two (SISYPHUS_PAULI_SHARE).

    Returns (result, note). result is the refute_check tuple (refuted,
    lightest, witness, steps); a find counts only after _validated_logical,
    or _validated_pauli on a stabilizer code, confirms it, and the witness of
    a stabilizer code is the Pauli {"X", "Z"} dict. note is the receipt's record of the stage: the sides
    searched, the limit per side, the search time and steps spent, the
    package version, how many proposals below the claim were rejected, and
    the lightest weight it found when it refuted nothing (``lightest``; a
    find at the claimed d counts only after the same validation, None when
    there was none). That weight says whether the search reached the claim
    at all (verify/search_reach.py). note["sides"] is empty when the stage does not apply: fewer
    than SISYPHUS_CODE_MIN_N qubits, or a claim of 1.

    seconds overrides the limit per side; the weekly sweep passes its own
    (refute_board.sisyphus_seconds) and so do tests. Raises
    RuntimeError when the search could not run or did not answer
    (_sisyphus_propose); the caller fails closed.
    """
    n = int(doc["n"])
    claimed = int(doc["distance"]["d"])
    note = {
        "sides": [],
        "seconds_per_side": 0.0,
        "search_seconds": 0.0,
        "steps": 0,
        "version": None,
        "rejected": 0,
        "lightest": None,
    }
    if n < SISYPHUS_CODE_MIN_N or claimed <= 1:
        return (False, None, None, 0), note
    limit = _sisyphus_code_seconds(claimed) if seconds is None else float(seconds)
    stab = is_stabilizer(doc)
    if stab:
        limit *= SISYPHUS_PAULI_SHARE
        A, B = H.stabilizer_matrices(doc)
    else:
        HX = H._matrix(doc["checks"]["X"], n)
        HZ = H._matrix(doc["checks"]["Z"], n)
    note["seconds_per_side"] = limit

    def confirmed(w, side, wit):
        """Return the witness of a proposal in the receipt's form, or None when it does not hold."""
        if not wit or not all(0 <= q < (2 * n if stab else n) for q in wit):
            return None
        if stab:
            return _validated_pauli(A, B, n, w, wit)
        return sorted(wit) if _validated_logical(HX, HZ, n, w, side, wit) else None

    def number(x):
        return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0

    lightest = None
    for side in ("P",) if stab else ("X", "Z"):
        rec = _sisyphus_propose(doc_path, claimed, limit, seed, code_side=side)
        note["sides"].append(side)
        note["steps"] += int(number(rec.get("steps")))
        note["search_seconds"] = round(note["search_seconds"] + float(number(rec.get("search_seconds"))), 3)
        note["version"] = rec.get("version")
        w, wit = rec["lightest"], rec["witness"]
        if w is None:
            continue
        if w < claimed:
            held = confirmed(w, side, wit)
            if held is not None:
                return (True, w, held, note["steps"]), note
            note["rejected"] += 1
            continue
        if w == claimed and confirmed(w, side, wit) is None:
            # a find at the claim counts as reaching it only once it holds
            # on the code's matrices (search_reach.py reads it as "reached")
            continue
        lightest = w if lightest is None else min(lightest, w)
    note["lightest"] = lightest
    return (False, lightest, None, note["steps"]), note


def main(argv):
    rest = [a for a in argv if not a.endswith(".json")]
    seed = None
    code_root = ROOT
    receipt_dir = None
    search_cache = None
    pr_number = None
    pr_author = None
    base_sha = None
    head_sha = None
    if "--receipt-dir" in rest:
        i = rest.index("--receipt-dir")
        receipt_dir = os.path.abspath(rest[i + 1])
        rest = rest[:i] + rest[i + 2 :]
    # A completed search, reusable by a later run on byte-identical code
    # (issue #2633). Absent, every run searches, which is today's behavior.
    if "--search-cache" in rest:
        i = rest.index("--search-cache")
        search_cache = os.path.abspath(rest[i + 1]) if rest[i + 1] else None
        rest = rest[:i] + rest[i + 2 :]
    if "--pr-number" in rest:
        i = rest.index("--pr-number")
        pr_number = int(rest[i + 1])
        rest = rest[:i] + rest[i + 2 :]
    if "--pr-author" in rest:
        i = rest.index("--pr-author")
        pr_author = rest[i + 1]
        rest = rest[:i] + rest[i + 2 :]
    if "--base-sha" in rest:
        i = rest.index("--base-sha")
        base_sha = rest[i + 1]
        rest = rest[:i] + rest[i + 2 :]
    if "--head-sha" in rest:
        i = rest.index("--head-sha")
        head_sha = rest[i + 1]
        rest = rest[:i] + rest[i + 2 :]
    if "--code-root" in rest:
        i = rest.index("--code-root")
        code_root = os.path.abspath(rest[i + 1])
        rest = rest[:i] + rest[i + 2 :]
    if "--seed" in rest:
        i = rest.index("--seed")
        seed = int(rest[i + 1])
        rest = rest[:i] + rest[i + 2 :]
    _validator.BOARD_JOBS = 0
    files = [a for a in argv if a.endswith(".json")]
    base = next((a for a in rest), "origin/main")
    if base_sha is None:
        try:
            base_sha = subprocess.check_output(["git", "rev-parse", base], cwd=code_root, text=True).strip()
        except Exception:
            pass
    if head_sha is None:
        try:
            head_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=code_root, text=True).strip()
        except Exception:
            pass
    if not files:
        files = changed_codes(base, code_root)
    if files is None:
        return 1
    if not files:
        print("no changed code submissions to gate")
        return 0

    # Random seed by design: a re-run draws a new search, so an over-claim cannot
    # reliably evade one fixed seed. The trade-off is that re-running can change the
    # verdict (a merge can fail later) -- the seed is printed so any run reproduces.
    if seed is None:
        seed = secrets.randbelow(2**31)
    print(
        f"refutation seed = {seed}  "
        f"(reproduce: uv run --extra research python verify/gate_changed.py --seed {seed} <files>; "
        f"the fast pass is also wall-clock capped, see fast_trials in the "
        f"receipt)\n"
    )

    refuted = 0
    failed = 0
    records = board_record_slugs(code_root)
    renamed = renamed_entry_docs(base, code_root)
    for f in files:
        p = f if os.path.isabs(f) else os.path.join(code_root, f)
        if not os.path.exists(p):
            # Complete removal or a rename's old path leaves no claim.
            # Reject only artifacts that remain without a matching code,
            # including when this PR deletes only the JSON.
            slug = os.path.splitext(os.path.basename(f))[0]
            circuit_dir = os.path.join(code_root, "circuits", slug)
            if any(files for _, _, files in os.walk(circuit_dir)):
                failed += 1
                print(f"FAIL     {f}: remaining circuits/ artifacts have no corresponding code entry")
            continue
        ferr = file_size_error(p)
        if ferr:
            failed += 1
            print(f"FAIL     {f}: file_size_within_limit: {ferr}")
            continue
        doc = json.load(open(p))
        if "distance" not in doc or "d" not in doc.get("distance", {}):
            continue
        # A code that is a record of its own primary-track cell is checked
        # harder: several independent deep RIS seeds, not one short pass, so an
        # over-claim cannot lean on a single search missing the lighter logical.
        # Trials and wall-clock both scale with code size (see _budget).
        # Dominated codes pay only the standard, size-scaled pass.
        slug = os.path.splitext(os.path.basename(f))[0]
        # Price the diff, not just the code: what changed determines what could
        # newly be over-claimed (see module docstring).
        base_doc = base_doc_for(f, doc, base, code_root)
        if base_doc is None:
            status = changed_codes_status(base, code_root)
            if status is not None and f not in status:
                # The JSON itself is untouched -- this file was mapped in by
                # a circuits/<slug>/ diff. Its base counterpart is simply
                # itself at base, so the code tier classifies as unchanged
                # (and skips) instead of pricing an unchanged claim as a new
                # one. A None status (git failure) stays None: fail closed.
                base_doc = load_base_doc(base, f, code_root)
        cls, why = classify_diff(base_doc, doc)
        if cls == "new":
            # A new entry declares a construction family from the vocabulary,
            # and a derived one says what it came from (issue #7959). Cheap,
            # and before any search: a tag is what the board filters on, and
            # a derived code with no recoverable parent cannot be filed under
            # its family later.
            problems = [family_rules.vocabulary_problem(doc)]
            problems.append(family_rules.lineage_problem(doc, lambda s: board_has_entry(code_root, s)))
            problems = [x for x in problems if x]
            if problems:
                failed += 1
                for msg in problems:
                    print(f"FAIL     {f}: {msg}")
                continue
        run_circuit = circuit_gate_needed(base_doc, doc, _circuits_diffed(base, code_root, slug))

        def run_circuit_gate():
            """The circuit-tier search (RFC 0001 step 6); (hits, notes, err)."""
            if not run_circuit:
                return {}, (["circuit claim unchanged from base; already gated"] if "circuit" in doc else []), None
            cdir = os.path.join(os.path.dirname(p), "..", "circuits", slug)
            try:
                h, nts = _circuit_refute(doc, cdir, seed + 11)
                return h, nts, None
            except Exception as e:
                return {}, [], f"{type(e).__name__}: {e}"

        if cls == "layout-only":
            # The structural verdict (schema, witnesses, layout honesty) is
            # authoritative here even though verify_all also runs it: the
            # gate's stdout and receipt must not say ok about a file the
            # verifier rejects.
            verdict = validate_candidate(doc, seed=seed, refute=False, renamed=renamed)
            if not structural_ok(verdict):
                failed += 1
                print(f"FAIL     {f}: structural checks failed (layout-only diff; see verify_all for details)")
            elif slug in records and layout_entered_tighter_class(base_doc, doc):
                # The layout moves the code into a tighter locality class
                # where it claims a cell record it has never defended: the
                # one layout-only shape that must not skip the deep battery.
                cls, why = (
                    "layout-record",
                    (
                        "layout enters a tighter locality class and claims a "
                        "cell record; deep battery required before it stands"
                    ),
                )
            else:
                print(f"ok       {f} (layout-only diff: {why}; refutation deferred to the weekly board sweep)")
            if cls == "layout-only":
                # The CODE claim is unchanged and skips, but a changed
                # circuit claim in the same diff must still be searched: a
                # circuit-block-only edit classifies exactly here.
                ok_struct = structural_ok(verdict)
                circ_hits, circ_notes, circ_failed = ({}, [], None)
                if ok_struct:
                    circ_hits, circ_notes, circ_failed = run_circuit_gate()
                if circ_failed:
                    failed += 1
                    print(
                        f"FAIL     {f} [circuit]: gate could not search the "
                        f"DEM ({circ_failed}); failing closed -- manual "
                        f"review required"
                    )
                elif circ_hits:
                    refuted += 1
                    for s, (w, wit, c) in circ_hits.items():
                        print(
                            f"REFUTED  {f} [circuit-{s}]: weight-{w} "
                            f"undetected logical fault set < claimed "
                            f"d_circ {c}\n         witness (dem error "
                            f"indices) = {wit}"
                        )
                elif ok_struct and run_circuit:
                    print(f"ok       {f} [circuit]: {'; '.join(circ_notes)}")
                if receipt_dir:
                    # The receipt's headline verdict must reflect structural
                    # soundness of the edit, not the new-candidate gates
                    # (dedup self-matches by construction on an in-place edit).
                    verdict["passed"] = bool(ok_struct and not circ_hits and not circ_failed)
                    verdict["gates"]["refute"] = {
                        "refuted": bool(circ_hits),
                        "seed": seed,
                        "detail": f"skipped: {why}; distance claim identical "
                        f"to base and covered by the weekly refute "
                        f"sweep; dedup self-match is expected for "
                        f"an in-place edit",
                    }
                    gate = {
                        "refuted": bool(circ_hits),
                        "seed": seed,
                        "seeds": [],
                        "trials": 0,
                        "budget_seconds": 0.0,
                        "deep": False,
                        "fast_trials": 0,
                        "methods": [],
                        "diff_class": cls,
                        "diff_reason": why,
                    }
                    if "circuit" in doc:
                        gate["circuit"] = {
                            "searched": run_circuit,
                            "refuted": bool(circ_hits),
                            "failed": circ_failed,
                            "hits": {s: {"found": w, "claimed": c} for s, (w, _, c) in circ_hits.items()},
                            "notes": circ_notes,
                        }
                    receipt = make_receipt(
                        doc,
                        p,
                        verdict,
                        gate=gate,
                        repo_root=code_root,
                        pr_number=pr_number,
                        pr_author=pr_author,
                        base_sha=base_sha,
                        head_sha=head_sha,
                    )
                    write_receipt(receipt, receipt_dir, slug)
                continue
        if cls in ("stamp", "layout-record"):
            deep = True  # the new claim itself is what is being vetted
        elif cls == "tightening":
            deep = False  # strictly-less-wrong claim; weekly sweep has depth
        else:
            deep = slug in records
        trials, budget, nseeds = _budget(int(doc["n"]), deep, fast=GF is not None)
        seeds = [seed, seed + 2, seed + 3][:nseeds]
        results = {}

        # A search this run does not have to repeat (issue #2633). The key is
        # the candidate's bytes plus the pinned closure, so a push that fixed
        # prose reuses it and a push that touched the code or the verifier does
        # not. Only the search; everything board-dependent is recomputed below.
        with open(p, "rb") as _f:
            doc_bytes = _f.read()
        # Load AND confirm before the stages below decide whether to run:
        # a record that does not re-validate has to leave the search in
        # front of us, not behind us.
        cached = RC.load(search_cache, doc_bytes, deep=deep, accelerated=GF is not None)
        if cached is not None:
            _rgate, _rhits = RC.restored(cached)
            _rhits = _revalidated_hits(doc, _rhits)
            if _rhits:
                cached = (_rgate, _rhits)
                print(
                    f"reuse    {f}: refutation from "
                    f"{(_rgate['reused_from'].get('head_sha') or '?')[:8]} "
                    f"(seed {_rgate.get('seed')}), witness re-checked"
                )
            else:
                print(f"note     {f}: a cached record did not re-validate; searching")
                cached = None

        # STAGE 0 -- stabilizer words of a deleted-qubit code
        # (heuristic_distance.stabilizer_word_refute). A block-cyclic code
        # with a qubit deleted and the checks through it dropped has logicals
        # of weight (check weight - 1): each dropped check, cut down to the
        # qubits that remain. No search and no seed: the dropped checks are
        # rebuilt from the surviving rows and each is proposed as a word, in
        # well under a second. Same soundness terms as stages 1 and 1b: a
        # proposal counts only after the pinned python stack confirms it on
        # the submitted matrices, a validated hit settles the verdict, and a
        # miss proves nothing. A code that is not of this shape proposes
        # nothing and is left out of the method list. Pure python, so it runs
        # on every path.
        stab_words = 0
        stab_refuted = False
        if cached is None:
            wres = H.stabilizer_word_refute(doc)
            stab_words = wres[3]
            if stab_words:
                results["stabilizer-word"] = wres
                stab_refuted = wres[0]

        # STAGE 1 -- structure-aware pre-pass (issue #942). Cheapest mechanism
        # in the gate and, on the one family it applies to, by far the
        # strongest: it asks the accelerator whether H_X is [circ(a) | circ(b)]
        # and, if so, hunts the logicals supported on a single block. A code
        # that is not a circulant GB reports zero trials in microseconds and
        # goes straight to stage 2, which is the ordinary path.
        struct_trials = 0
        struct_refuted = False
        if GF is not None and cached is None and not stab_refuted:
            st = STRUCT_TRIALS_DEEP if deep else STRUCT_TRIALS_STD
            sres = _structural_refute(doc, seed + 11, st)
            struct_trials = sres[3]
            if struct_trials:
                results["circulant-GB"] = sres
                struct_refuted = sres[0]

        # A structural hit SETTLES the verdict, so stage 2 is skipped. This is
        # sound, not a shortcut: _structural_refute counts a find only after the
        # pinned python stack has validated the support as a genuine nontrivial
        # logical lighter than the claim, and no further search can turn a
        # validated refutation back into an acceptance. It is also where the
        # time goes -- the accelerated pass costs ~44 min on a high-rate n=674
        # entry against ~17 s for the structural search that already rejected it.
        #
        # The converse is NOT true and must not be read into this: a structural
        # miss proves nothing, because that search only sees single-block
        # logicals (86+96 of 427 kernel dimensions on the [[682,172]] entry).
        # 52 of the board's 56 circulant GB entries have a mixed-support
        # witness, so a code that survives stage 1 still owes the full battery.

        # STAGE 1b -- orbit-fold pass (audit of 2026-10-08). Pure python, no
        # accelerator needed, so it runs on every path. It generalises stage 1:
        # instead of the one restriction "supported on a single block" it
        # restricts to "constant on the orbits of a cyclic subgroup" for every
        # symmetry read from the matrices (block shifts, 2-D shifts, affine
        # multipliers), which is where the lightest logicals of the board's
        # cyclic entries actually sit -- every 14th qubit of each block on the
        # [[700,26,100]] filing, weight 50 against a claim the general battery
        # had passed. Same soundness terms as stage 1: a find counts only after
        # the lifted vector is re-validated on the full matrices, and a
        # validated hit settles the verdict. A code with no detected symmetry
        # reports zero partitions and is left out of the method list.
        fold_searched = 0
        fold_trials = 0
        fold_refuted = False
        pure_type = None
        if not stab_refuted and not struct_refuted and cached is None:
            fold_trials, fold_seconds = (
                (FOLD_TRIALS_DEEP, FOLD_SECONDS_DEEP) if deep else (FOLD_TRIALS_STD, FOLD_SECONDS_STD)
            )
            fres = H.orbit_fold_refute(doc, seed=seed + 13, trials=fold_trials, max_seconds=fold_seconds)
            fold_searched = fres[3]
            # On a stabilizer code the call above also searched the operators
            # of one Pauli letter (heuristic_distance.pure_type_min_logical);
            # this records which letters it enumerated. None for a CSS code.
            pure_type = H.pure_type_coverage(doc)
            if fold_searched:
                results["orbit-fold"] = fres
                fold_refuted = fres[0]
            else:
                fold_trials = 0

        # STAGE 1c -- Sisyphus on the code distance (audit of 2026-12-02; see
        # the comment above _sisyphus_code_seconds). A second searcher, run in
        # its own process on each side for a time that grows with the claimed
        # d. Same soundness terms as the stages above: a proposal counts only
        # after the pinned python stack confirms it on the submitted matrices,
        # a validated hit settles the verdict, and a miss proves nothing, so
        # what follows a miss is the battery below or, where stage 1c stands
        # alone (SISYPHUS_ALONE_MIN_N), a second seed. FAILS CLOSED like the
        # circuit tier's use of the same proposer: if the search cannot run or
        # does not answer, the entry fails and the battery is not spent on it.
        sis_refuted = False
        sis_failed = None
        sis_note = None
        if not (stab_refuted or struct_refuted or fold_refuted) and cached is None:
            try:
                sis_res, sis_note = _sisyphus_code_refute(doc, p, seed + 17)
            except Exception as e:
                sis_failed = f"{type(e).__name__}: {e}"
            else:
                if sis_note["sides"]:
                    results["sisyphus"] = sis_res
                    sis_refuted = sis_res[0]
        sis_ran = bool(sis_note and sis_note["sides"])
        settled = stab_refuted or struct_refuted or fold_refuted or sis_refuted
        ftrials = ftarget = 0
        sis2_failed = None
        sis2_note = None
        # Where stage 1c ran and _sisyphus_replaces_ris holds, the battery
        # below is not run (see the comment above SISYPHUS_ALONE_MIN_N). A
        # deep claim gets the stage 1c search again with another seed; a
        # standard claim has had its one run. FAILS CLOSED like stage 1c: if
        # the second search cannot run, the entry fails.
        ris_replaced = sis_ran and _sisyphus_replaces_ris(doc)
        # On a CSS code with the accelerator built, the battery is RIS-fast
        # with no python seed (see the comment above _fast_ris_alone).
        fast_alone = not ris_replaced and _fast_ris_alone(doc)
        fcap = 0.0
        if not settled and cached is None and not sis_failed and ris_replaced:
            if deep:
                try:
                    sis2_res, sis2_note = _sisyphus_code_refute(doc, p, seed + SISYPHUS_SECOND_SEED_OFFSET)
                except Exception as e:
                    sis2_failed = f"{type(e).__name__}: {e}"
                else:
                    results["sisyphus#2"] = sis2_res
        elif not settled and cached is None and not sis_failed:
            # A hit from ANY search of the battery (any seed) refutes.
            # fold_trials=0: stage 1b already ran the fold at a larger budget.
            # The python seeds run on a stabilizer code and on any code when
            # the extension is not built; a CSS code with the extension has
            # RIS-fast alone (fast_alone).
            if not fast_alone:
                for si, s in enumerate(seeds):
                    results[f"RIS#{si}"] = H.refute_check(doc, seed=s, max_seconds=budget, trials=trials, fold_trials=0)
            # The accelerated search, when the extension is built (CI builds
            # it; see Makefile `fast`). A frontier claim gets ~150x the python
            # trial target under the wall cap for its blocklength, or the
            # smaller target of _fast_target where a CSS claim is under
            # SISYPHUS_ALONE_MIN_D at SISYPHUS_ALONE_MIN_N qubits. A standard
            # CSS claim gets the python seed's own target and time limit, in
            # that seed's place. Without the extension neither runs and the
            # python battery above is the whole search (see _budget: an
            # absent or broken build can never leave the gate shallower than
            # the pre-accelerator battery). A fast hit counts only with a
            # python-validated witness (_fast_refute). On a stabilizer code
            # the python seed stays beside it: it is the search that scores
            # Pauli weight, and it finds what the fast pass missed.
            if GF is not None and (deep or fast_alone):
                ftarget = _fast_target(doc, deep, trials)
                fcap = fast_seconds_for(doc["n"]) if deep else budget
                results["RIS-fast"] = _fast_refute(doc, seed + 7, ftarget, max_seconds=fcap)
                ftrials = results["RIS-fast"][3]  # trials actually searched
        sis2_ran = bool(sis2_note and sis2_note["sides"])
        hits = {m: (dh, wit) for m, (ref, dh, wit, _) in results.items() if ref}
        # Circuit tier (RFC 0001 step 6): entries shipping syndrome circuits
        # additionally face a bounded RIS search on each memory DEM when the
        # circuit claim surface changed (circuit_gate_needed). A validated
        # lighter fault set refutes the d_circ claim the same way a lighter
        # logical refutes d. FAILS CLOSED: unreadable or over-cap artifacts
        # are a gate failure, never a silent pass.
        circ_hits, circ_notes, circ_failed = run_circuit_gate()
        if stab_refuted:
            tag = (
                f"stabilizer-word x {stab_words} candidates (refuted at stage 0; "
                f"the general battery cannot change a validated refutation and "
                f"was skipped)"
            )
        elif struct_refuted:
            tag = (
                f"circulant-GB x {struct_trials} (refuted at stage 1; the "
                f"general battery cannot change a validated refutation and "
                f"was skipped)"
            )
        elif fold_refuted:
            tag = (
                f"orbit-fold x {fold_searched} partitions @ {fold_trials} "
                f"(refuted at stage 1b; the general battery cannot change a "
                f"validated refutation and was skipped)"
            )
            if struct_trials:
                tag = f"circulant-GB x {struct_trials} + " + tag
        elif sis_refuted:
            tag = (
                f"sisyphus x {len(sis_note['sides'])} side(s) @ <={sis_note['seconds_per_side']:.0f}s "
                f"(refuted at stage 1c; the general battery cannot change a "
                f"validated refutation and was skipped)"
            )
            if fold_searched:
                tag = f"orbit-fold x {fold_searched} @ {fold_trials} + " + tag
            if struct_trials:
                tag = f"circulant-GB x {struct_trials} + " + tag
        else:
            fast_run = ""
            if ftrials:
                fast_run = f"fast x {ftrials}"
                if ftrials < ftarget:
                    cap_text = f"{fcap / 60:g} min" if fcap >= 60 else f"{fcap:.0f} s"
                    fast_run += f" of {ftarget} (wall-clock cap {cap_text} reached)"
            fast_tag = f" + {fast_run}" if fast_run else ""
            if ris_replaced:
                tag = (
                    f"deep, sisyphus second seed x {len(sis2_note['sides'])} sides "
                    f"@ <={sis2_note['seconds_per_side']:.0f}s in place of the RIS battery"
                    if sis2_ran
                    else f"{'deep' if deep else 'standard'}, no RIS battery (stage 1c stands alone here)"
                )
            elif fast_alone:
                # The fast pass is the battery here; "no RIS" when it did not
                # run (the Sisyphus stage could not, and the entry failed).
                tag = f"{'deep' if deep else 'standard'}, {fast_run or 'no RIS'} (no python RIS seed)"
            else:
                tag = (
                    f"deep, {len(seeds)} RIS seeds x {trials} trials (<={budget:.0f}s each){fast_tag}"
                    if deep
                    else f"standard, {trials} trials (<={budget:.0f}s)"
                )
            # The structural pass is priced on BOTH paths (it is cheap and does
            # not depend on record status), so its tag is appended outside the
            # deep/standard branch -- a standard-path run must still show it ran.
            if sis_ran:
                tag = f"sisyphus x {len(sis_note['sides'])} sides @ <={sis_note['seconds_per_side']:.0f}s + " + tag
            if fold_searched:
                tag = f"orbit-fold x {fold_searched} @ {fold_trials} + " + tag
            if struct_trials:
                tag = f"circulant-GB x {struct_trials} + " + tag
        # Stage 0 ran first whenever it proposed anything, hit or miss, so a
        # run that went on past it still shows it.
        if stab_words and not stab_refuted:
            tag = f"stabilizer-word x {stab_words} + " + tag
        if pure_type:
            tag += f"; {pure_type['note']}"
        tag += f"; diff: {cls}"
        gate = {
            "refuted": bool(hits or circ_hits),
            "seed": seed,
            # The python seeds, their trial target and their time limit. Empty
            # when no python seed ran: an early stage settled the verdict, the
            # Sisyphus stage could not run and the entry failed, stage 1c
            # stands alone on this entry (ris_replaced below), or the battery
            # was RIS-fast alone (fast_alone below).
            "seeds": [] if settled or sis_failed or ris_replaced or fast_alone else seeds,
            "trials": 0 if settled or sis_failed or ris_replaced or fast_alone else trials,
            "budget_seconds": 0.0 if settled or sis_failed or ris_replaced or fast_alone else budget,
            "deep": deep,
            # Trials the fast pass actually completed; equal to fast_target
            # unless the wall-clock cap (fast_seconds) ended it first.
            "fast_trials": ftrials,
            "fast_target": ftarget,
            "fast_seconds": fcap if ftrials else 0.0,
            # Whether RIS-fast was the whole battery on this entry, with no
            # python seed (a CSS code with the accelerator built).
            "fast_alone": bool(ftrials and fast_alone),
            "structural_trials": struct_trials,
            # Orbit partitions the fold pass searched (0: no symmetry found,
            # nothing ran) and its per-fold trial budget.
            "fold_partitions": fold_searched,
            "fold_trials": fold_trials,
            # Stabilizer codes: the kernel dimension of each pure-Pauli sector
            # and whether it was enumerated or only sampled in stage 1b.
            "pure_type": pure_type,
            # Candidate words the stabilizer-word stage proposed (0: the code
            # is not a deleted-qubit code, nothing ran).
            "stabilizer_words": stab_words,
            # The Sisyphus stage: the sides it searched (none: the stage does
            # not apply to this entry, or an earlier stage settled it), its
            # limit per side, the search time and steps it spent, the package
            # version, proposals below the claim that validation rejected, and
            # why it could not run when it could not.
            "sisyphus": dict(sis_note or {"sides": []}, failed=sis_failed),
            # Whether the RIS battery was left out on this entry because stage
            # 1c stands alone on it, and the record of the second seed a deep
            # claim then gets, in the shape of "sisyphus" above (no sides: the
            # battery was not replaced, the claim is standard, or stage 1c had
            # already refuted the entry).
            "ris_replaced": bool(ris_replaced),
            "sisyphus_second": dict(sis2_note or {"sides": []}, failed=sis2_failed),
            # Names the mechanism that ended the run early, so a receipt with a
            # short method list is self-explaining rather than looking truncated.
            "short_circuited_by": (
                "stabilizer-word"
                if stab_refuted
                else "circulant-GB"
                if struct_refuted
                else "orbit-fold"
                if fold_refuted
                else "sisyphus"
                if sis_refuted
                else None
            ),
            "methods": list(results),
            # The lightest weight each method found (None: it reported none).
            # A search whose lightest find stays above the claimed d never
            # reached it, and "nothing lighter" says little there
            # (verify/search_reach.py).
            "lightest": {m: r[1] for m, r in results.items()},
            "diff_class": cls,
            "diff_reason": why,
        }
        if cached is not None:
            # The search above did not run; take the confirmed record,
            # keeping the seed of the run that searched so the printed seed
            # still reproduces the verdict it belongs to.
            gate, hits = cached
            gate["revalidated"] = sorted(hits)
            tag = (
                "reused refutation from "
                f"{(gate['reused_from'].get('head_sha') or '?')[:8]}"
                f" (seed {gate.get('seed')}, witness re-checked); "
                f"diff: {cls}"
            )
        elif search_cache and not sis_failed and not sis2_failed:
            # A run a Sisyphus search could not finish (stage 1c, or the second
            # seed) did not complete its search, so it leaves nothing for a
            # later run to take.
            RC.store(search_cache, doc_bytes, gate, hits, deep=deep, accelerated=GF is not None, head_sha=head_sha)
        if "circuit" in doc:
            gate["circuit"] = {
                "searched": run_circuit,
                "refuted": bool(circ_hits),
                "failed": circ_failed,
                "hits": {s: {"found": w, "claimed": c} for s, (w, _, c) in circ_hits.items()},
                "notes": circ_notes,
            }
        if receipt_dir:
            # The distance search above is authoritative for this run. Reuse the
            # trusted structural/dedup/frontier checks without running refutation a
            # second time just to produce an artifact.
            verdict = validate_candidate(doc, seed=seed, refute=False, renamed=renamed)
            verdict["gates"]["refute"] = {
                "refuted": bool(hits),
                # the seed of the run that actually searched, so a reused
                # record does not label itself with a seed nothing used
                "seed": gate.get("seed", seed),
                "detail": "distance gate recorded by gate_changed.py",
            }
            verdict["passed"] = bool(
                verdict.get("passed")
                and not hits
                and not circ_hits
                and not circ_failed
                and not sis_failed
                and not sis2_failed
            )
            slug = os.path.splitext(os.path.basename(f))[0]
            receipt = make_receipt(
                doc,
                p,
                verdict,
                gate=gate,
                repo_root=code_root,
                pr_number=pr_number,
                pr_author=pr_author,
                base_sha=base_sha,
                head_sha=head_sha,
            )
            write_receipt(receipt, receipt_dir, slug)
        if hits:
            refuted += 1
            for m, (dh, wit) in hits.items():
                print(
                    f"REFUTED  {f} [{m}]: weight-{dh} logical < claimed distance "
                    f"{doc['distance']['d']}\n         witness = {wit}"
                )
        elif sis_failed:
            failed += 1
            print(
                f"FAIL     {f} [sisyphus]: gate could not run the code-level "
                f"Sisyphus search ({sis_failed}); failing closed -- the RIS "
                f"battery was not run; manual review required"
            )
        elif sis2_failed:
            failed += 1
            print(
                f"FAIL     {f} [sisyphus#2]: gate could not run the second seed "
                f"of the code-level Sisyphus search ({sis2_failed}), which stands "
                f"in for the RIS battery on this entry; failing closed -- manual "
                f"review required"
            )
        else:
            print(f"ok       {f} ({tag}): no logical lighter than {doc['distance']['d']}")
        if circ_failed:
            failed += 1
            print(
                f"FAIL     {f} [circuit]: gate could not search the DEM "
                f"({circ_failed}); failing closed -- manual review required"
            )
        elif circ_hits:
            if not hits:
                refuted += 1
            for s, (w, wit, c) in circ_hits.items():
                print(
                    f"REFUTED  {f} [circuit-{s}]: weight-{w} undetected "
                    f"logical fault set < claimed d_circ {c}\n"
                    f"         witness (dem error indices) = {wit}"
                )
        elif circ_notes:
            print(f"ok       {f} [circuit]: {'; '.join(circ_notes)}")
    if refuted:
        print(
            f"\n{refuted} submission(s) refuted: claimed distance is not supported "
            f"by an independent search. See witnesses above."
        )
    if failed:
        print(f"\n{failed} submission(s) failed preflight checks.")
    return 1 if (refuted or failed) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
