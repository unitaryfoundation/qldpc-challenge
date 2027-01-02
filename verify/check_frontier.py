"""Refuse a new entry that no axis of the board gains from (issue #13536).

The gate labels novelty and never refuses on it (validate_candidate.py,
section 4): `passed` certifies a valid code. The packaging tools refuse a code
its track cell dominates, but a PR assembled by hand does not go through them,
and an exact (n, k, d, w) tie was refused nowhere. Inequivalent codes at one
point are unlimited, so an equivalence check cannot bound them.

This applies one rule to the entries a PR adds:

    an entry is held when some entry of its track cell is at least as good on
    all of n, k, d and w.

Equality on all four is the tie; anything else is dominance. The cell is the
gate's: the same code type, and a weight class and a locality class each no
looser than the candidate's. So a tighter locality class is not a tie, and a
new trade-off that beats no entry passes.

A second rule refuses what smaller entries already give together:

    an entry is held when entries of its track cell, placed side by side and
    repeated as needed, use no more qubits and no heavier checks, encode at
    least as many logical qubits, and are each PROVED to have at least its d.

Codes side by side have the sum of the n and of the k, the least d and the
greatest w, and a layout of side-by-side patches stays in its class. The
verifier refuses such a direct sum as an entry; this refuses a code that does
no better. A distance counts only as far as a certificate on the base branch
proves it (qldpc_verify.apply_certificate), never as claimed, so an inflated
claim holds nobody. A match that needs unproved distances is printed as a note
and holds nothing. Entries already on the board are not judged. The entries and
certificates a PR touches are read as the base has them, so an edit does not
switch the rule off; one the PR corrects to a lower d counts at that d, with no
proof.

It is a verdict of its own, apart from `passed`, and reads the claimed d. The
distance search can only lower d, and a code held at its claimed d is held at
any lower one, so this can run before the search.

What is not a new entry, and so is never held:

* an entry edited in place (a layout, circuits, a certificate, a lower d) with
  the same stabilizer group;
* a distance correction that renames its file: an added entry with the
  stabilizer group of one the same PR deletes. The group decides it, not the
  PR's title or git's rename detection. An entry replaced by a DIFFERENT code
  still holds its point.

Two exceptions, to both rules:

* a code that advances the circuit tier's frontier (n, k, d_circ, w), when
  every entry holding it ships circuits as well. An entry without circuits
  needs circuits, not a second code at its point. Entries side by side have the
  least of their d_circ, so no placement of them may reach the code's either;
* a PR carrying the label `non-frontier-record`, which only an account with
  triage rights can set: a maintainer's decision to record the code. It is
  read live, so re-running the job after labeling is enough.

A third exception, to the side-by-side rule alone:

* a code whose layout the smaller entries do not match. For a code in a local-2d
  class at d >= 3, the geometric efficiency g = 4 k d^2 / (n rho^2 r^4)
  (TRACKS.md, "Two efficiency scores") is a fifth number to match: it is held
  only when some placement is as good on n, k, d and w and reaches its g as
  well. Side by side, layouts have the greatest radius r and the most layers
  rho. As above, the code counts at the distance it claims, to be corrected like
  any other claim, and the pieces at the distance proved. In the unrestricted class entries need no layout, so there
  is no g to compare and no exception. A code that one entry ties or dominates
  is held whatever its g.

A correction that lowers a distance is judged as well, and never held (issue
#19937). At its lower d an entry can be one the rules above would refuse, and
nothing else says so. Each entry a PR corrects to a lower d is compared, by the
same rules and exceptions, with the board as it is now, and a finding is printed
as a warning even with --enforce: refusing would keep the wrong, higher distance
on the board. What becomes of the entry is a maintainer's decision. Corrections
merged before this rule are not looked at.

A tie with an entry of a lower-numbered open PR holds this one too, because
each passes alone and both could merge, but only once the earlier PR's latest
`verify` job has passed. Otherwise it is a warning: a PR that is refuted or
broken would hold its point for as long as it stays open. Two tied PRs whose
jobs overlap can therefore both pass; the later one fails on its next run.
Dominance by an open PR never holds: one PR with an inflated d would then hold
every later PR of its cell.

A fourth rule holds a large distance-only claim until what it beats has stood
for three days ("no stacking on unverified"):

    a new entry claiming d >= 40 that is a distance-only claim over an entry
    of the base board (distance_only_over: the same n, k and code type, a max
    check weight no better than the entry's, a lower d above 1) is held while
    some such entry, whose d no certificate on the base proves, has stood at
    its current distance and checks for less than 72 hours (STACK_HOURS).

An entry has stood since the base commit that created it or last changed its
checks or distance.d (stood_since); a distance correction, which files a new
slug or edits d, starts the clock again. The time is measured when the check
runs, so a held claim passes on a re-run once the entry is old enough, and
the message says when that is. Where the base's history cannot say (a
shallow clone), the claim is held and the message says how to fetch it.

The case for the rule is not that distance-only claims are more often wrong:
at d >= 40 other claims are lowered at least as often. It is that these claims
arrive in races at a few (n, k) points, each stacked on one nobody has had
time to check, so one inflated bound breeds the next. Three days give a search
by anyone the time to land first. The relation is wider than the gate's
d_only_peers (d_only_peer, the same check weight, which the peer audit of
./qldpc submit keeps): most such claims beat an entry with lighter checks.
The rule applies to CSS and non-CSS codes alike and to new entries only, with
no circuit exception. cli/merge_eligible_prs.py applies it again at merge
time, so that two open claims stacked on each other do not both get through.
The override is the label `stacked-claim-ok`, read live like
`non-frontier-record`, which it does not replace: each clears the refusals of
its own rule.

CI passes --enforce. Without it every finding is a warning and the exit status is 0.

Usage:
  python verify/check_frontier.py --root PATH --base origin/main [--repo OWNER/NAME --pr-number N] [--enforce]
  python verify/check_frontier.py --enforce --fetch --base upstream/main   # as the pre-push hook and preflight run it

The branch is judged on the board as it is on the base: a file of codes/ or
certs/ that the base changed since the branch left it is read from the base.
"""

import argparse
import concurrent.futures
import datetime
import json
import os
import re
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)  # trusted verify/ only
import check_pr_duplicates as prs_api  # noqa: E402
import qldpc_verify as Q  # noqa: E402
from validate_candidate import _LOCAL_ORDER, _WEIGHT_ORDER  # noqa: E402

LABEL = "non-frontier-record"
STACK_LABEL = "stacked-claim-ok"  # the maintainers' override of the rule on stacked claims
STACK_MIN_D = 40  # a distance-only claim from here on waits until what it beats has stood STACK_HOURS
STACK_HOURS = 72
GEO_MIN_D = 3  # the site's headline asks the same: a d = 2 tiling scores high and encodes nothing asymptotic
GEO_MARGIN = 1e-6  # relative; a gain in g below this is the rounding the verifier's 1e-9 tolerance lets into r^4
_SLUG = re.compile(r"^codes/(\d+)-(\d+)-(\d+)(?:-[^/]*)?\.json$")


def axes(doc):
    """Return the (n, k, d) a document claims and its code type: what is free to read."""
    return doc["n"], doc["k"], doc["distance"]["d"], doc.get("code_type", "CSS")


def row_of(doc, slug, layout=True):
    """Return a document as a frontier row; without `layout` its layout is not measured and reads as none.

    The weight and the two classes are qldpc_verify.comparison_report's,
    without the identity keys it also computes; test_check_frontier.py pins
    the two together.
    """
    n, k, d, code_type = axes(doc)
    supports = Q.generator_supports(doc)
    w = max((len(s) for s in supports), default=0)
    locality, geometry = "unrestricted", None
    loc = doc.get("locality") if layout else None
    if loc is not None:
        coords = loc["coordinates"]
        dims = {len(c) for c in coords}
        if len(coords) == n and len(dims) == 1:
            radius, mult, spacing = Q.layout_measures(coords, supports)
            layers, most = loc.get("layers", 1), max(mult.values())
            locality = Q.locality_class_for(next(iter(dims)), layers, radius, most, spacing)
            if locality != "unrestricted":
                geometry = (radius, layers)
    sides = ((doc.get("circuit") or {}).get("d_circ") or {}).values()
    return {
        "slug": slug,
        "n": n,
        "k": k,
        "d": d,
        "w": w,
        "code_type": code_type,
        "weight_class": Q.weight_class_of(w),
        "locality_class": locality,
        "d_circ": min((s["value"] for s in sides), default=None),
        "geometry": geometry,
    }


def describe(row):
    """Return a row as the gate's novelty block names an entry."""
    return f"[[{row['n']},{row['k']},{row['d']}]] w={row['w']} {row['slug']}.json"


def is_tie(a, b):
    """Report whether two rows sit at one (n, k, d, w) point."""
    return all(a[x] == b[x] for x in ("n", "k", "d", "w"))


def holds(entry, cand):
    """Report whether `entry` is in the candidate's cell and at least as good on n, k, d and w."""
    return (
        entry["code_type"] == cand["code_type"]
        and _WEIGHT_ORDER[entry["weight_class"]] <= _WEIGHT_ORDER[cand["weight_class"]]
        and _LOCAL_ORDER[entry["locality_class"]] <= _LOCAL_ORDER[cand["locality_class"]]
        and entry["n"] <= cand["n"]
        and entry["k"] >= cand["k"]
        and entry["d"] >= cand["d"]
        and entry["w"] <= cand["w"]
    )


def proved_distance(doc, cert):
    """Return the lower bound on d that a certificate proves for this entry: 1 when it proves none."""
    claims = {side: doc["distance"][side] for side in ("X", "Z", "P") if side in doc["distance"]}
    sector = Q.apply_certificate(Q.sector_distances(doc, claims), doc, cert)
    return sector["d"]["lower"] or 1


def moved_on_base(root, base):
    """Return {path: text} of the codes/ and certs/ files the base changed since this branch left it.

    CI judges the branch merged with the base, and the board moves by the
    minute, so a local run reads the base's version of these files. The text is
    None for a file the base removed. In CI's merged checkout there is usually
    nothing to list.
    """
    out = _git(root, "diff", "--name-status", "--no-renames", f"HEAD...{base}", "--", "codes", "certs")
    pairs = [line.split("\t", 1) for line in out.splitlines() if line.strip()]
    return _at_base(root, base, {path: status != "D" for status, path in pairs})


def local_changes(root, base):
    """Return {path: text} that turns the working tree's codes/ and certs/ into the base's, uncommitted files too."""
    out = _git(root, "diff", "--name-status", "--no-renames", base, "--", "codes", "certs")
    pairs = [line.split("\t", 1) for line in out.splitlines() if line.strip()]
    loose = _git(root, "ls-files", "--others", "--exclude-standard", "--", "codes", "certs").splitlines()
    return _at_base(root, base, {**dict.fromkeys(loose, False), **{path: status != "A" for status, path in pairs}})


def _at_base(root, base, paths):
    """Return {path: its text on the base} for {path: whether the base has it}; None where it has not."""
    named = [path for path, there in paths.items() if there]
    moved = dict.fromkeys(paths)
    if named:
        proc = subprocess.run(
            ["git", "cat-file", "--batch"],
            cwd=root,
            input="".join(f"{base}:{path}\n" for path in named).encode(),
            capture_output=True,
            check=True,
        )
        data, at = proc.stdout, 0
        for path in named:
            end = data.index(b"\n", at)
            size = int(data[at:end].split()[-1])
            moved[path] = data[end + 1 : end + 1 + size].decode()
            at = end + size + 2
    return moved


def _names(root, moved):
    """Return the names of the board's entry files once the base's changes are in."""
    names = {n for n in os.listdir(os.path.join(root, "codes")) if n.endswith(".json")}
    for path, text in moved.items():
        if prs_api.is_entry(path):
            (names.discard if text is None else names.add)(os.path.basename(path))
    return sorted(names)


def _read(root, path, moved):
    """Return the JSON at `path`, the base's version when the base changed it, or None when it is absent."""
    if path in moved:
        return None if moved[path] is None else json.loads(moved[path])
    if not os.path.exists(os.path.join(root, path)):
        return None
    with open(os.path.join(root, path), encoding="utf-8") as f:
        return json.load(f)


class SmallEntries:
    """The board's entries as pieces of a side-by-side placement, each read once and only when a search needs it."""

    def __init__(self, root, moved=None, lowered=None):
        """Read entries and certificates from `root`, `moved` holding the texts to read instead.

        `lowered` maps the path of an entry to the smaller d the PR corrects it
        to: the entry counts at that d, and its certificate, made for the old
        one, proves nothing.
        """
        self.root, self.moved, self.lowered, self.rows = root, moved or {}, lowered or {}, {}

    def _row(self, slug):
        """Return the entry's row with `proved`, its proved distance, or None when it cannot be read."""
        if slug not in self.rows:
            path = f"codes/{slug}.json"
            try:
                doc = _read(self.root, path, self.moved)
                row = {**row_of(doc, slug), "proved": 1}
                if self.lowered.get(path, row["d"]) < row["d"]:
                    row["d"] = self.lowered[path]
                else:
                    row["proved"] = proved_distance(doc, _read(self.root, f"certs/{slug}.json", self.moved))
                self.rows[slug] = row
            except Exception as e:  # verify_all and check_certs report the file's own defects
                print(f"note: {path} is not comparable ({type(e).__name__}: {e})")
                self.rows[slug] = None
        return self.rows[slug]

    def placement(self, cand, distance="proved", *, d_circ=None, known=None, layouts=False):
        """Return `side_by_side` over the smaller entries of the board, or None.

        With `layouts`, the answer is `side_by_side_laid_out`'s: a placement
        that reaches the candidate's geometric efficiency as well.

        With `d_circ`, only entries whose circuits reach it count. `known`,
        {slug: row}, limits the entries to its own and overrides what the files
        say of them.

        The slug gives n, k and the claimed d (pr-checks binds them), so an
        unread entry stands in as the best it could be. A placement of entries
        that were all read is then the best there is, and no placement at all
        settles it too. Only what is still in play is read, the densest first,
        in batches that double: reading the whole board took 20 s.
        """
        listed = []
        for name in _names(self.root, self.moved):
            m = _SLUG.match(f"codes/{name}")
            if m and int(m[1]) < cand["n"] and int(m[3]) >= cand["d"] and (known is None or name[:-5] in known):
                listed.append({**cand, "slug": name[:-5], "n": int(m[1]), "k": int(m[2]), "d": int(m[3])})
        listed.sort(key=lambda r: (-r["k"] / r["n"], r["n"], r["slug"]))
        rows, unread, batch = [], [{**r, "proved": r["d"], "w": 0, "geometry": (1.0, 1)} for r in listed], 16
        while True:
            entries = rows + unread
            pieces = side_by_side_laid_out(cand, entries) if layouts else side_by_side(cand, entries, distance)
            wanted = {p["slug"] for p in pieces or ()} & {r["slug"] for r in unread}
            if not wanted:
                return pieces
            wanted |= {r["slug"] for r in unread[:batch]}
            batch *= 2
            read = [{**r, **(known or {}).get(r["slug"], {})} for r in map(self._row, sorted(wanted)) if r is not None]
            rows += [r for r in read if d_circ is None or (r["d_circ"] or 0) >= d_circ]
            unread = [r for r in unread if r["slug"] not in wanted]

    def layout_exception(self, cand, *, known=None):
        """Return (whether the candidate's layout gives what no placement does, why or why not).

        It is asked about a code that a placement matches on n, k, d and w.
        """
        if cand.get("geometry") is None:
            return False, "it has no layout in a local-2d class"
        if cand["d"] < GEO_MIN_D:
            return False, f"that needs d >= {GEO_MIN_D}"
        g = geometric_efficiency([cand], "d")
        pieces = self.placement(cand, known=known, layouts=True)
        if pieces is not None:
            theirs = geometric_efficiency(pieces)
            return False, f"its g = {g:.4g} is matched too, by {describe_sum(pieces)} and g = {theirs:.4g}"
        return True, f"no placement that matches it reaches its geometric efficiency, g = {g:.4g}"


def geometric_efficiency(rows, distance="proved"):
    """Return g = 4 k d^2 / (n rho^2 r^4) of planar entries side by side, or of one: site_rules.geo_score."""
    n, k, d = sum(r["n"] for r in rows), sum(r["k"] for r in rows), min(r[distance] for r in rows)
    radius, layers = (max(r["geometry"][i] for r in rows) for i in (0, 1))
    return 4.0 * k * d * d / (n * layers**2 * max(radius, 1.0) ** 4)  # sites are a unit apart


def side_by_side_laid_out(cand, rows):
    """Return entries that, side by side, are at least as good as `cand` on n, k, d, w and g, or None.

    The least distance, the most layers and the greatest radius of a placement
    are those of some entries. For each choice of the three, the search is the
    knapsack of `side_by_side` over the entries within them, read at every size:
    a placement on fewer qubits can have the higher g.
    """
    np = Q.np
    want = geometric_efficiency([cand], "d") * (1 - GEO_MARGIN)
    usable = []
    for r in sorted(rows, key=lambda r: (r["n"], -r["k"], r["slug"])):
        in_cell = holds({**r, "n": cand["n"], "k": cand["k"], "d": cand["d"]}, cand)
        if in_cell and r["geometry"] and r["n"] < cand["n"] and r["proved"] >= cand["d"]:
            usable.append(r)
    sizes = np.arange(1, cand["n"] + 1)
    for d in sorted({r["proved"] for r in usable}):
        for layers in sorted({r["geometry"][1] for r in usable}):
            within = [r for r in usable if r["proved"] >= d and r["geometry"][1] <= layers]
            for radius in sorted({r["geometry"][0] for r in within}, reverse=True):
                within = [r for r in within if r["geometry"][0] <= radius]
                density = max(r["k"] / r["n"] for r in within)
                if density * cand["n"] < cand["k"] * (1 - 1e-12):
                    break  # fewer entries will not reach its k either
                scale = 4.0 * d * d / (layers**2 * max(radius, 1.0) ** 4)
                if density * scale < want:
                    continue
                best = {}
                for r in within:
                    best.setdefault(r["n"], r)
                ns, ks = np.array(list(best)), np.array([r["k"] for r in best.values()])
                top = np.zeros(cand["n"] + 1, dtype=int)
                for size in range(1, cand["n"] + 1):
                    fit = ns <= size
                    top[size] = max(top[size - 1], (top[size - ns[fit]] + ks[fit]).max(initial=0))
                hits = sizes[(top[1:] >= max(cand["k"], 1)) & (top[1:] * scale / sizes >= want)]
                if len(hits):
                    return _pieces(top, best, int(hits[0]))
    return None


def _pieces(top, best, size):
    """Return the entries of the placement behind `top[size]`, the most logical qubits on `size` qubits."""
    pieces = []
    while top[size]:
        last = next((r for n, r in best.items() if n <= size and top[size - n] + r["k"] == top[size]), None)
        if last is None:
            size -= 1
        else:
            pieces.append(last)
            size -= last["n"]
    return pieces


def side_by_side(cand, rows, distance="proved"):
    """Return the entries that, side by side, are at least as good as `cand`, or None.

    An exact knapsack: the most logical qubits that fit in cand's n, from
    entries of its cell whose `distance` reaches its d, each usable any number
    of times. Of the best fits it returns one on the fewest qubits, and the
    order of `rows` does not matter.
    """
    best = {}
    for r in sorted(rows, key=lambda r: (-r["n"], -r["k"], r["slug"])):
        in_cell = holds({**r, "n": cand["n"], "k": cand["k"], "d": cand["d"]}, cand)
        if in_cell and r["n"] < cand["n"] and r[distance] >= cand["d"]:
            best.setdefault(r["n"], r)
    top, last = [0] * (cand["n"] + 1), [None] * (cand["n"] + 1)
    for size in range(1, cand["n"] + 1):
        top[size] = top[size - 1]
        for n, r in best.items():
            if n <= size and top[size - n] + r["k"] > top[size]:
                top[size], last[size] = top[size - n] + r["k"], r
    if top[-1] < max(cand["k"], 1):  # an invalid entry with k = 0 is not matched by nothing at all
        return None
    pieces, size = [], cand["n"]
    while top[size]:
        if last[size] is None:
            size -= 1
        else:
            pieces.append(last[size])
            size -= last[size]["n"]
    return pieces


def describe_sum(pieces, distance="proved"):
    """Name a side-by-side placement: its parts, and the code they make."""
    counts = {}
    for r in sorted(pieces, key=lambda r: (-r["n"], r["slug"])):
        counts[r["slug"]] = counts.get(r["slug"], 0) + 1
    parts = " + ".join(f"{c} x {slug}.json" if c > 1 else f"{slug}.json" for slug, c in counts.items())
    n, k = sum(r["n"] for r in pieces), sum(r["k"] for r in pieces)
    d, w = min(r[distance] for r in pieces), max(r["w"] for r in pieces)
    return f"{parts}, side by side, which give [[{n},{k},{d}]] w={w}"


def advances_circuit_frontier(cand, holders, board):
    """Report whether a held candidate is still a record of the circuit tier.

    The site ranks that tier on (n, k, d_circ, w) with no cells. Every holder
    must ship circuits, and no entry with circuits may be at least as good.
    """
    if cand["d_circ"] is None or any(h["d_circ"] is None for h in holders):
        return False
    return not any(
        b["d_circ"] is not None
        and b["code_type"] == cand["code_type"]
        and b["n"] <= cand["n"]
        and b["k"] >= cand["k"]
        and b["w"] <= cand["w"]
        and b["d_circ"] >= cand["d_circ"]
        for b in board
    )


def d_only_peer(entry, cand):
    """Report whether `cand` beats `entry` on distance alone: the gate's d_only_peers relation.

    ``verify/validate_candidate.py`` (novelty) names these peers and
    ``research/kit/peer_audit.d_only_peers``, which ``./qldpc submit`` and
    ``promote.py`` refuse on, calls this: an entry of the same code type, in a
    cell no looser than the candidate's, with the same n, k and max check weight
    and a lower d. A d = 1 entry is a placeholder and never a peer. A row with
    no weight cannot be compared.
    """
    if entry.get("code_type", "CSS") != cand.get("code_type", "CSS"):
        return False
    if entry.get("w") is None or cand.get("w") is None:
        return False
    if _WEIGHT_ORDER.get(entry.get("weight_class"), 9) > _WEIGHT_ORDER.get(cand.get("weight_class"), 9):
        return False
    if _LOCAL_ORDER.get(entry.get("locality_class"), 9) > _LOCAL_ORDER.get(cand.get("locality_class"), 9):
        return False
    same = (entry["n"], entry["k"], entry["w"]) == (cand["n"], cand["k"], cand["w"])
    return same and 1 < entry["d"] < cand["d"]


def distance_only_over(entry, cand):
    """Report whether `cand` is a distance-only claim over `entry`, as the rule on unsearched peers reads it.

    The same n, k and code type, a max check weight no better (the entry's at
    most the candidate's) and a lower d: the candidate is better on d and on
    nothing else. Wider than d_only_peer, which asks for the same weight and
    a cell no looser; locality is not read. A d = 1 entry is a placeholder and
    never counts, as there.
    """
    if entry.get("code_type", "CSS") != cand.get("code_type", "CSS"):
        return False
    if entry.get("w") is None or cand.get("w") is None:
        return False
    same = (entry["n"], entry["k"]) == (cand["n"], cand["k"])
    return same and entry["w"] <= cand["w"] and 1 < entry["d"] < cand["d"]


def _now():
    """Return the time the rule on stacked claims measures against: now, in UTC."""
    return datetime.datetime.now(datetime.timezone.utc)


def _blobs(root, names):
    """Return {name: text} for git object names (blobs, or rev:path), None for one git does not have."""
    names = sorted(set(names))
    if not names:
        return {}
    proc = subprocess.run(
        ["git", "cat-file", "--batch"],
        cwd=root,
        input="".join(f"{n}\n" for n in names).encode(),
        capture_output=True,
        check=True,
    )
    data, at, out = proc.stdout, 0, {}
    for name in names:
        end = data.index(b"\n", at)
        head = data[at:end].split()
        if head[-1] == b"missing":
            out[name], at = None, end + 1
            continue
        size = int(head[-1])
        out[name] = data[end + 1 : end + 1 + size].decode()
        at = end + size + 2
    return out


def _shallow_commits(root):
    """Return the boundary commits of a shallow clone; none in a clone with its whole history."""
    path = _git(root, "rev-parse", "--git-path", "shallow").strip()
    path = path if os.path.isabs(path) else os.path.join(root, path)
    try:
        with open(path, encoding="utf-8") as f:
            return set(f.read().split())
    except FileNotFoundError:
        return set()


def _claim(text):
    """Return what a change to an entry is judged on: its checks and its claimed distance."""
    doc = json.loads(text)
    return doc.get("checks"), int(doc["distance"]["d"])


EARLIER = datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)  # stood_since: since before `after`


def stood_since(root, base, slugs, after=None):
    """Return {slug: the time the entry has stood at its current distance and checks since, or None}.

    The time is that of the commit on the base's first-parent line that last
    changed the entry's checks or distance.d, or created it: an edit that keeps
    both (a layout, a note, circuits) does not restart the clock, and a
    distance correction, which files a new slug or edits d, does. None when the
    commit cannot be found: the entry is not on the base, or the clone is
    shallow and the history stops before it.

    With `after`, only the commits since then are read (the whole history
    takes about 10 s), and an entry of the base that none of them changed
    stands since EARLIER.
    """
    paths = {f"codes/{slug}.json": slug for slug in slugs}
    out = dict.fromkeys(slugs)
    if not paths:
        return out
    window = [f"--since={int(after.timestamp())}"] if after is not None else []
    log = _git(
        root,
        "log",
        "--first-parent",
        "--raw",
        "--no-renames",
        "--no-abbrev",
        "--format=%x00%H %ct",
        *window,
        base,
        "--",
        *paths,
    )
    touches = {}  # path -> [(commit, time, status, old blob, new blob)], newest first
    commit = when = None
    for line in log.splitlines():
        if line.startswith("\0"):
            commit, stamp = line[1:].split()
            when = datetime.datetime.fromtimestamp(int(stamp), datetime.timezone.utc)
        elif line.startswith(":") and commit:
            meta, path = line.split("\t", 1)
            parts = meta.split()
            touches.setdefault(path, []).append((commit, when, parts[4][0], parts[2], parts[3]))
    shallow = _shallow_commits(root)
    wanted = {b for seq in touches.values() for _, _, st, old, new in seq if st == "M" for b in (old, new)}
    texts = _blobs(root, wanted)
    if after is not None:
        listed = set(_git(root, "ls-tree", "--name-only", base, "--", *paths).split())
        out.update({slug: EARLIER for path, slug in paths.items() if path in listed})
    for path, slug in paths.items():
        for commit, when, status, old, new in touches.get(path, []):
            if status == "D":
                out[slug] = None
                break  # deleted on the base since: the entry is not there now
            if status == "M" and (texts[old] is None or texts[new] is None):
                out[slug] = None
                break  # a version git cannot read: unknown
            if status == "A" or _claim(texts[old]) != _claim(texts[new]):
                out[slug] = None if commit in shallow else when
                break
    return out


class Stacking:
    """The rule on stacked claims, over the base's board, its certificates and its history."""

    def __init__(self, root, base, doc, cert, since=None):
        """Read an entry's base document with `doc(slug)` and certificate with `cert(slug)`.

        `since(slugs, after)`, {slug: time or None}, says how long each has
        stood, reading no further back than `after`; the default reads the
        base's history (stood_since).
        """
        self.root, self.base, self.doc, self.cert = root, base, doc, cert
        self.since = since or (lambda slugs, after: stood_since(root, base, slugs, after))

    def refusals(self, cands, board, now=None):
        """Return the messages for the `cands` stacked on an entry of `board` too young to have been checked.

        `board` is the base's board and must hold every base entry of each
        candidate's n, k and code type. Only candidates of d >= STACK_MIN_D
        are asked about.
        """
        now = now or _now()
        messages = []
        for cand in cands:
            if cand["d"] < STACK_MIN_D:
                continue
            peers = []
            for peer in (b for b in board if distance_only_over(b, cand)):
                doc = self.doc(peer["slug"])
                if doc is not None and proved_distance(doc, self.cert(peer["slug"])) >= peer["d"]:
                    print(
                        f"note: {describe(cand)} is a distance-only claim over {describe(peer)}, whose d is certified"
                    )
                    continue
                peers.append(peer)
            after = now - datetime.timedelta(hours=STACK_HOURS)
            since = self.since([p["slug"] for p in peers], after) if peers else {}
            young, unknown = [], []
            for peer in peers:
                at = since.get(peer["slug"])
                if at is None:
                    unknown.append(peer)
                elif now - at < datetime.timedelta(hours=STACK_HOURS):
                    young.append((peer, at))
            if not young and not unknown:
                continue
            parts = []
            if young:
                parts += [
                    f"{describe(p)} has stood at its distance and checks only since {at:%Y-%m-%d %H:%M} UTC"
                    for p, at in young
                ]
            if unknown:
                parts += [
                    f"the base's history does not say since when {describe(p)} has stood at its distance and checks "
                    "(a shallow clone? run git fetch --unshallow)"
                    for p in unknown
                ]
            text = (
                f"codes/{cand['slug']}.json claims d = {cand['d']} and gains on distance alone "
                f"(check weight no better) over {'; '.join(parts)}. A distance-only claim of d >= {STACK_MIN_D} "
                f"waits until every entry it beats that way has stood for {STACK_HOURS} hours, so that it is not "
                "stacked on a claim nobody has had time to check"
            )
            if young and not unknown:
                release = max(at for _, at in young) + datetime.timedelta(hours=STACK_HOURS)
                text += f". It can be filed from {release:%Y-%m-%d %H:%M} UTC: re-run this check then and it passes"
            messages.append(text)
        return messages


def _git(root, *args):
    return prs_api._run(["git", *args], cwd=root)


def changes(root, base):
    """Return {path: status} (A, M or D) of the board entries the PR touches, renames split in two."""
    out = _git(root, "diff", "--name-status", "--no-renames", f"{base}...HEAD", "--", "codes")
    pairs = (line.split("\t", 1) for line in out.splitlines() if line.strip())
    return {path: status[0] for status, path in pairs if prs_api.is_entry(path)}


def revisions_of(new, old):
    """Return {path: old path} for the documents of `new` that revise an entry of `old`.

    `new` maps each added or modified path to its document, `old` each deleted
    or modified path to the base's. A new document is a revision when an old
    one has its stabilizer group: unchanged checks at the same path, or a
    shared fingerprint.
    """
    revisions, idents = {}, {}

    def fingerprints(side, path, doc):
        if (side, path) not in idents:
            idents[side, path] = prs_api.identities(doc)[0]
        return idents[side, path]

    for path, doc in sorted(new.items()):
        prior = old.get(path)
        if prior is not None and all(prior.get(key) == doc.get(key) for key in ("n", "k", "checks", "code_type")):
            revisions[path] = path
    for path, doc in sorted(new.items()):
        if path in revisions:
            continue
        for old_path, prior in sorted(old.items()):
            if old_path in revisions.values() or (prior["n"], prior["k"]) != (doc["n"], doc["k"]):
                continue
            if fingerprints("new", path, doc) & fingerprints("old", old_path, prior):
                revisions[path] = old_path
                break
    return revisions


def split_new_and_revised(new, old):
    """Split the PR's documents into (candidates, revisions, replaced).

    `replaced` are the old paths no revision accounts for; see revisions_of.
    """
    revisions = revisions_of(new, old)
    return sorted(set(new) - set(revisions)), sorted(revisions), sorted(set(old) - set(revisions.values()))


def board_rows(root, skip, cands, moved=None):
    """Return the rows of root/codes that could hold or out-circuit one of `cands`, leaving out `skip`.

    An entry worse than every candidate on n or k can do neither, and most of
    the board is, so the weight is measured for the rest only. The layout, whose
    cost grows with n squared, decides nothing for a candidate without one, so
    it is measured only for an entry that could hold a candidate laid out.
    """
    rows, moved = [], moved or {}
    for name in _names(root, moved):
        m = _SLUG.match(f"codes/{name}")
        if f"codes/{name}" in skip or (m and not any(int(m[1]) <= c["n"] and int(m[2]) >= c["k"] for c in cands)):
            continue
        try:
            doc = _read(root, f"codes/{name}", moved)
            n, k, d, code_type = axes(doc)
            near = [c for c in cands if n <= c["n"] and k >= c["k"] and code_type == c["code_type"]]
            if near:
                laid_out = any(d >= c["d"] and c["locality_class"] != "unrestricted" for c in near)
                rows.append(row_of(doc, name[:-5], layout=laid_out))
        except Exception as e:  # verify_all reports the entry's own defects
            print(f"note: codes/{name} is not comparable ({type(e).__name__}: {e})")
    return rows


def judge(cands, board):
    """Return [(candidate, holders, advances_circuits)] for every candidate something holds.

    The candidates are compared with each other as well: a dominated one is
    held, and of two at one point the first by name keeps it.
    """
    found = []
    for i, cand in enumerate(cands):
        siblings = [c for j, c in enumerate(cands) if j != i and not (is_tie(c, cand) and j > i)]
        holders = [b for b in board + siblings if holds(b, cand)]
        if holders:
            found.append((cand, holders, advances_circuit_frontier(cand, holders, board + siblings)))
    return found


def refusals(cands, board, smaller):
    """Return (messages, slugs held) for the candidates `board` holds, singly or side by side.

    `smaller`, a SmallEntries, is asked only about those that no single entry
    holds. The circuit exception needs more there than an advance over every
    single entry: the entries side by side have the least of their d_circ, and
    a placement that reaches the candidate's gives as much on that tier too.
    A code matched side by side passes too when no placement reaches its g.
    """
    found, messages = judge(cands, board), []
    for cand, holders, advances in found:
        ties = [h for h in holders if is_tie(h, cand)]
        named = ", ".join(describe(h) for h in (ties or holders)[:3])
        more = len(ties or holders) - 3
        named += f" and {more} more" if more > 0 else ""
        if advances:
            print(f"{describe(cand)}: held by {named}, but it advances the circuit frontier")
            continue
        why = "its (n, k, d, w) point is already held by" if ties else "it is dominated by"
        messages.append(f"codes/{cand['slug']}.json does not advance its track cell: {why} {named}")
    held = {cand["slug"] for cand, _, _ in found}
    apart = [c for c in cands if c["slug"] not in held]
    for cand in apart:
        pieces = smaller.placement(cand)
        if pieces is None:
            pieces = smaller.placement(cand, "d")
            if pieces is not None:
                print(
                    f"note: {describe(cand)} is matched by {describe_sum(pieces, 'd')}, on claimed distances that "
                    "no certificate proves; this holds nothing"
                )
            continue
        held.add(cand["slug"])
        if advances_circuit_frontier(cand, pieces, board):
            rivals = smaller.placement(cand, d_circ=cand["d_circ"])
            if rivals is None:
                print(f"{describe(cand)}: matched by {describe_sum(pieces)}, but it advances the circuit frontier")
                continue
            pieces = rivals
        exempt, why = smaller.layout_exception(cand)
        if exempt:
            print(f"{describe(cand)}: matched by {describe_sum(pieces)}, but {why}")
            continue
        messages.append(
            f"codes/{cand['slug']}.json does no better than smaller entries of its track cell: "
            f"{describe_sum(pieces)}, with that distance proved"
            + (f"; no layout exception: {why}" if cand.get("geometry") else "")
        )
    return messages, held


def report_corrected(path, row, before, board, smaller):
    """Warn when the correction from d = `before` to row's d costs an entry the point it held.

    The warning is an annotation on the entry, so that whoever merges sees it in
    the diff. A finding that was already true at `before` needs no decision here
    and is only logged. Nothing is held, and a fault here must not hold anything
    either: the correction is right whatever this finds, and the entries a PR
    adds are judged apart from it.
    """
    try:
        messages, _ = refusals([row], board, smaller)
        already = bool(messages and refusals([{**row, "d": before}], board, smaller)[0])
    except Exception as e:
        _warn_correction(path, f"could not be compared at its lower distance ({type(e).__name__}: {e})")
        return
    for m in messages:
        if already:
            print(f"{path}: at d = {row['d']}, {m}. It was already so at d = {before}, before this correction")
            continue
        text = (
            f"at its corrected distance (d = {before} -> {row['d']}), {m}. The correction stands; "
            "whether the entry stays on the board is a maintainer's decision (issue #19937)"
        )
        _warn_correction(path, text)


def _warn_correction(path, text):
    print(f"::warning file={path},title=Entry corrected to a lower distance::{text}")


class BaseBoard:
    """The board as it is on `base`, whatever the working tree holds, to judge a code before it is filed."""

    def __init__(self, root, base, earlier=None):
        """Read the board at `base`, keeping what an `earlier` BaseBoard of the same commit has read."""
        self.root, self.base, self.moved = root, base, local_changes(root, base)
        self.commit = _git(root, "rev-parse", f"{base}^{{commit}}").strip()
        self.small = SmallEntries(root, self.moved)
        if earlier is not None and earlier.commit == self.commit:
            self.small.rows = earlier.small.rows

    def stacking(self):
        """Return the rule on stacked claims over this base."""
        return Stacking(
            self.root,
            self.base,
            lambda slug: _read(self.root, f"codes/{slug}.json", self.moved),
            lambda slug: _read(self.root, f"certs/{slug}.json", self.moved),
        )

    def refusals(self, cand, doc=None):
        """Return why CI would refuse this row as a new entry.

        With `doc`, the candidate's document, an entry that is the same code
        neither holds it nor is a peer it gains over on d alone: that is a
        revision or a duplicate, which other checks decide. The labels that
        clear a refusal are read only in CI.
        """
        board = board_rows(self.root, set(), [cand], self.moved)
        if doc is not None and any(holds(b, cand) or distance_only_over(b, cand) for b in board):
            ours = prs_api.identities(doc)[0]
            read = lambda b: _read(self.root, f"codes/{b['slug']}.json", self.moved)  # noqa: E731
            board = [
                b
                for b in board
                if not ((holds(b, cand) or distance_only_over(b, cand)) and ours & prs_api.identities(read(b))[0])
            ]
        messages, held = refusals([cand], board, self.small)
        if not held:
            messages += self.stacking().refusals([cand], board)
        return messages


def verify_passed(root, repo, number):
    """Report whether the latest `verify` job on the fetched head of PR `number` succeeded.

    A skipped job judged nothing, so the run before it is read. A job that is
    still running, or an answer that cannot be read, is not a pass.
    """
    try:
        sha = _git(root, "rev-parse", f"{prs_api._REF_PREFIX}{number}").strip()
        runs = f"repos/{repo}/actions/workflows/verify.yml/runs?head_sha={sha}&event=pull_request&per_page=20"
        ids = prs_api._run(["gh", "api", runs, "--jq", ".workflow_runs | sort_by(.created_at) | reverse | .[].id"])
        for run in ids.split():
            jobs = f"repos/{repo}/actions/runs/{run}/jobs?per_page=100"
            query = '.jobs[] | select(.name == "verify") | .conclusion // "pending"'
            conclusions = set(prs_api._run(["gh", "api", jobs, "--jq", query]).split()) - {"skipped"}
            if conclusions:
                return conclusions == {"success"}
    except (subprocess.CalledProcessError, OSError) as e:
        detail = str(getattr(e, "stderr", None) or e).strip()
        print(f"note: could not read the verify result of #{number} ({detail})")
    return False


def open_pr_ties(root, repo, pr_number, cands):
    """Return [(candidate, number, row, passed)] for ties with an entry of a lower-numbered open PR."""
    numbers = sorted(n for n in prs_api.open_prs(repo, pr_number) if n < pr_number)
    points = {(c["n"], c["k"], c["d"]) for c in cands}

    def paths_of(number):
        try:
            paths = prs_api.pr_entries(repo, number)
        except subprocess.CalledProcessError as e:
            print(f"note: could not list the files of #{number} ({e.stderr.strip()}); skipped")
            return []
        # a file named after another point is not at this one; a file named after none is read
        named = ((p, _SLUG.match(p)) for p in paths)
        return [p for p, m in named if m is None or tuple(map(int, m.groups())) in points]

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        files = {n: paths for n, paths in zip(numbers, pool.map(paths_of, numbers)) if paths}
    print(f"{len(numbers)} earlier open PR(s), {len(files)} with an entry that may share a point")
    ties = []
    if not files:
        return ties
    prs_api.fetch_heads(root, sorted(files))
    try:
        for number, paths in sorted(files.items()):
            for path in paths:
                try:
                    row = row_of(prs_api.pr_doc(root, number, path), os.path.basename(path)[:-5])
                except Exception as e:
                    print(f"note: #{number} {path} is not comparable ({type(e).__name__}: {e})")
                    continue
                tied = [
                    c
                    for c in cands
                    if is_tie(row, c) and holds(row, c) and not advances_circuit_frontier(c, [row], [row])
                ]
                if tied:
                    passed = verify_passed(root, repo, number)
                    ties += [(c, number, row, passed) for c in tied]
    finally:
        prs_api.drop_heads(root, sorted(files))
    return ties


def has_label(repo, pr_number, label=LABEL):
    """Report whether the PR carries the maintainer's `label` now."""
    out = prs_api._run(["gh", "api", f"repos/{repo}/issues/{pr_number}/labels?per_page=100", "--jq", ".[].name"])
    return label in out.splitlines()


def check(root, base, repo=None, pr_number=None):
    """Return the messages of the entries this PR may not add."""
    touched = changes(root, base)
    fork = _git(root, "merge-base", base, "HEAD").strip()
    new, old = {}, {}
    for path, status in touched.items():
        if status != "D":
            try:
                with open(os.path.join(root, path), encoding="utf-8") as f:
                    doc = json.load(f)
                row_of(doc, path)
                new[path] = doc
            except Exception as e:  # verify_all reports the entry's own defects
                print(f"note: {path} is not comparable ({type(e).__name__}: {e})")
        if status != "A":
            old[path] = json.loads(_git(root, "show", f"{fork}:{path}"))
    revisions = revisions_of(new, old)
    added, revised = sorted(set(new) - set(revisions)), sorted(revisions)
    replaced = sorted(set(old) - set(revisions.values()))
    for path in revised:
        print(f"{path}: an edit or a correction of an existing entry, not a new one")
    d_of = {path: (new[path]["distance"]["d"], old[was]["distance"]["d"]) for path, was in revisions.items()}
    corrected = [path for path in revised if d_of[path][0] < d_of[path][1]]
    if not added and not corrected:
        print("no new board entry and no lowered distance; nothing to compare")
        return []

    def rows(docs, paths):
        return [row_of(docs[p], os.path.basename(p)[:-5]) for p in paths]

    cands = rows(new, added)
    now = dict(zip(revised, rows(new, revised)))
    try:
        moved = moved_on_base(root, base)
        base_rows = board_rows(root, set(touched), cands + [now[path] for path in corrected], moved)
        # the pieces and their proofs are the base's, so that editing a piece's files does not switch the rule off
        small = SmallEntries(root, local_changes(root, base), {revisions[path]: d_of[path][0] for path in corrected})
    except Exception as e:
        if added:
            raise
        for path in corrected:  # a correction is never held, not by a board that cannot be read either
            _warn_correction(path, f"could not be compared at its lower distance ({type(e).__name__}: {e})")
        return []
    for path in corrected:
        others = [row for p, row in now.items() if p != path]
        report_corrected(path, now[path], d_of[path][1], base_rows + others, small)
    if not added:
        return []
    board = base_rows + list(now.values()) + rows(old, replaced)
    messages, held = refusals(cands, board, small)
    # the base's own board: what the PR edits or deletes counts as the base has it
    stacking = Stacking(
        root,
        base,
        lambda slug: _read(root, f"codes/{slug}.json", small.moved),
        lambda slug: _read(root, f"certs/{slug}.json", small.moved),
    )
    stacked = stacking.refusals([c for c in cands if c["slug"] not in held], base_rows + rows(old, sorted(old)))
    if repo and pr_number:
        free = [c for c in cands if c["slug"] not in held]
        try:
            for cand, number, row, passed in open_pr_ties(root, repo, pr_number, free) if free else ():
                shared = (
                    f"codes/{cand['slug']}.json shares its (n, k, d, w) point with {row['slug']}.json of the "
                    f"earlier open PR #{number}"
                )
                if passed:
                    messages.append(f"{shared}; re-run this check once #{number} is merged or closed")
                else:
                    print(f"::warning::{shared}, whose verify job has not passed; the first to merge takes the point")
        except (subprocess.CalledProcessError, OSError, ValueError) as e:
            detail = str(getattr(e, "stderr", None) or e).strip()
            print(f"::warning::could not compare with the open PRs ({detail}); that part is skipped")
        if messages and has_label(repo, pr_number):
            print(f"label {LABEL} is set: a maintainer records these as non-frontier entries")
            for m in messages:
                print(f"  {m}")
            messages = []
        if stacked and has_label(repo, pr_number, STACK_LABEL):
            print(
                f"label {STACK_LABEL} is set: a maintainer files these before what they beat is {STACK_HOURS} hours old"
            )
            for m in stacked:
                print(f"  {m}")
            stacked = []
    if not messages and not stacked:
        print(f"{len(cands)} new entr{'y' if len(cands) == 1 else 'ies'}: each holds a point of its own")
    return messages + stacked


def fetch_ref(root, source, branch, ref):
    """Fetch `branch` of a remote or URL into `ref`, raising when it cannot be reached."""
    cmd = ["git", "fetch", "--quiet", "--no-tags", source, f"+refs/heads/{branch}:{ref}"]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    subprocess.run(cmd, cwd=root, check=True, capture_output=True, text=True, timeout=60, env=env)


def fetch_base(root, base):
    """Bring a <remote>/<branch> base up to date, so that a local run reads the board CI will read.

    A fetch that fails leaves the last fetched base, with a warning: a local
    run without a network still answers.
    """
    remote, _, branch = base.partition("/")
    if not branch or remote not in _git(root, "remote").split():
        return
    try:
        fetch_ref(root, remote, branch, f"refs/remotes/{base}")
    except (subprocess.SubprocessError, OSError) as e:
        detail = str(getattr(e, "stderr", None) or e).strip()
        print(f"::warning::could not fetch {base} ({detail}); the board is read as last fetched")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=os.path.dirname(_HERE), help="the submitted checkout (default: this repository)")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--repo", default=None, help="OWNER/NAME; with --pr-number, also read the open PRs and the label")
    ap.add_argument("--pr-number", type=int, default=None)
    ap.add_argument("--fetch", action="store_true", help="fetch the base first, for a local run")
    ap.add_argument("--enforce", action="store_true", help="fail on a finding instead of warning")
    args = ap.parse_args(argv)
    kind = "error" if args.enforce else "warning"
    try:
        if args.fetch:
            fetch_base(args.root, args.base)
        messages = check(args.root, args.base, args.repo, args.pr_number)
    except (subprocess.CalledProcessError, OSError, ValueError) as e:
        detail = str(getattr(e, "stderr", None) or e).strip()
        messages = [f"the frontier check could not run: {detail}"]
    for m in messages:
        print(f"::{kind}::{m} (CONTRIBUTING.md, 'What makes a submission interesting')")
    return 1 if messages and args.enforce else 0


if __name__ == "__main__":
    sys.exit(main())
