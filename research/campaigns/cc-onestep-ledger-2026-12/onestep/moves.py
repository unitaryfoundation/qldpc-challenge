"""The two live moves of the calculus, as pure functions of (parent, move, args).

* ``peel``  (E-PEEL): qubit q lies in exactly one row of sector t; delete q and that row.
* ``graft`` (E-GRAFT): qubit q lies in m >= 2 rows of sector t; delete q and replace those m rows by the
  m - 1 sums of neighbours in the chain ``order``; the opposite sector's rows only lose column q.

A child is fully described by ``(parent slug, move, args)`` with ``args = {sector, q, order}``; ``rebuild``
reconstructs it from that and nothing else, so a ledger row is a replayable recipe.
"""

import collections
import itertools
from dataclasses import dataclass

from . import calculus
from .gf2 import bits, drop, rank, refine, support, wt

OTHER = {"X": "Z", "Z": "X"}


def canon_args(args):
    return f"[{args['sector']}{args['q']}]"


@dataclass(frozen=True)
class Parent:
    slug: str
    sha: str
    n: int
    k: int
    d: int
    w: int
    family: str
    locality_class: str
    X: tuple
    Z: tuple
    witness: dict  # sector -> (support bit-vector, weight) when the board entry carries one

    @classmethod
    def from_pool(cls, rec):
        wit = {}
        for s in ("X", "Z"):
            b = (rec.get("distance") or {}).get(s) or {}
            if b.get("witness") is not None:
                wit[s] = (bits(b["witness"]), b["value"])
        return cls(
            rec["slug"],
            rec["checks_sha256"],
            rec["n"],
            rec["k"],
            rec["d"],
            rec["w"],
            rec["family"],
            rec["locality_class"],
            tuple(bits(s) for s in rec["checks"]["X"]),
            tuple(bits(s) for s in rec["checks"]["Z"]),
            wit,
        )

    def rows(self):
        return {"X": list(self.X), "Z": list(self.Z)}

    @classmethod
    def from_child(cls, child, d, family, locality_class, sha):
        """Make a child a parent for a second step; ``d`` is its claimed distance (a witness-backed upper bound).

        Not wired into a stage yet: a depth-2 stage would expand only rung-1 survivors above the board threshold and
        carry the chain of (move, args) back to a board parent, so a depth-2 code is still replayable.
        The child's sector witnesses are not carried, so its ceiling is just ``d``.
        """
        return cls(
            f"{child.parent}>{child.move}{canon_args(child.args)}",
            sha,
            child.n,
            child.k,
            d,
            child.w,
            family,
            locality_class,
            child.X,
            child.Z,
            {},
        )

    def sector_ceiling(self, s):
        """Return the proved upper bound on the distance for sector s: its witness weight when it has one."""
        return self.witness[s][1] if s in self.witness else self.d


@dataclass(frozen=True)
class Child:
    parent: str
    parent_sha: str
    move: str
    args: dict
    n: int
    k: int
    w: int
    X: tuple
    Z: tuple
    ceiling: int  # proved upper bound on the child's distance, from the parent's witnesses


def best_chain_order(chain, q):
    """Return the chain order that minimises the heaviest new row (exhaustive to 7 rows, else as given)."""
    if len(chain) <= 7:
        return list(
            min(
                (max(wt(drop(chain[a] ^ chain[b], q)) for a, b in zip(pm, pm[1:])), list(pm))
                for pm in itertools.permutations(range(len(chain)))
            )[1]
        )
    return list(range(len(chain)))


def rebuild(parent, move, args):
    """Return the child's (X rows, Z rows, n): the move applied by the pinned code calculus. No guards."""
    return calculus.rebuild(parent, move, args)


def rebuild_local(parent, move, args):
    """Return the child's rows with the campaign's own bit arithmetic; the cross-check for ``rebuild``. Pure."""
    t, q, order = args["sector"], args["q"], args["order"]
    rows = parent.rows()
    chain = [g for g in rows[t] if g >> q & 1]
    keep = [drop(g, q) for g in rows[t] if not g >> q & 1]
    opp = [drop(g, q) for g in rows[OTHER[t]]]
    sums = [drop(chain[a] ^ chain[b], q) for a, b in zip(order, order[1:])] if move == "graft" else []
    X2, Z2 = (keep + sums, opp) if t == "X" else (opp, keep + sums)
    return X2, Z2, parent.n - 1


def propose(parent, lanes, w_max, stats=None):
    """One child per Tanner-graph qubit class, per sector and lane, after the calculus's own guards.

    Yields ``Child`` objects. ``stats`` (a Counter) records why a move was dropped. The guards: the graft's
    qubit lies in an opposite row; k is unchanged; for a graft every remaining qubit is still touched by both
    sectors; 1 <= max check weight <= w_max.
    """
    stats = stats if stats is not None else collections.Counter()
    n, k = parent.n, parent.k
    rows = parent.rows()
    qcol, _, _ = refine(n, list(parent.X), list(parent.Z))
    for t in ("X", "Z"):
        o = OTHER[t]
        cnt = collections.Counter(q for g in rows[t] for q in support(g))
        reps = {}
        for q, c in sorted(cnt.items()):
            lane = "peel" if c == 1 else "graft"
            if lane in lanes:
                reps.setdefault((lane, qcol[q]), q)
        for (lane, _), q in reps.items():
            chain = [g for g in rows[t] if g >> q & 1]
            order = best_chain_order(chain, q) if lane == "graft" else list(range(len(chain)))
            if lane == "graft" and not any(g >> q & 1 for g in rows[o]):
                stats["graft guard: q in no opposite row"] += 1
                continue
            args = dict(sector=t, q=q, order=order if lane == "graft" else None)
            try:
                X2, Z2, _ = rebuild(parent, lane, args)
            except calculus.NotDerivable:
                stats[f"{lane} dropped: the calculus does not derive it"] += 1
                continue
            if (n - 1) - rank(X2) - rank(Z2) != k:
                stats[f"{lane} guard: k' != k"] += 1
                continue
            if lane == "graft":
                full = (1 << (n - 1)) - 1
                if _union(X2) != full or _union(Z2) != full:
                    stats["graft guard: coverage"] += 1
                    continue
            w2 = max([wt(v) for v in X2 + Z2] or [0])
            if w2 == 0 or w2 > w_max:
                stats[f"{lane} dropped: w' = {w2} outside 1..{w_max}"] += 1
                continue
            u = parent.sector_ceiling(o)
            if t in parent.witness and not (parent.witness[t][0] >> q & 1):
                u = min(u, parent.witness[t][1])
            yield Child(parent.slug, parent.sha, lane, args, n - 1, k, w2, tuple(X2), tuple(Z2), u)


def _union(rows):
    v = 0
    for r in rows:
        v |= r
    return v
