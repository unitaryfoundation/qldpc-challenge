"""The board snapshot a run is measured against.

The pool (``research/kit/parent_pool.py``) is the snapshot: its parents are the board entries, and the same
records give both the parents to expand and the entries a child must beat. Its ``board_commit`` and a hash of
every (slug, checks hash) pair are stored with the results, so a rerun can say whether the board moved.
"""

import hashlib
import json
import os

import numpy as np

WORD = {"weight-4": 0, "weight-6": 1, "weight-8": 2, "weight-9plus": 3}
LORD = {"local-2d-single": 0, "local-2d-bilayer": 1, "unrestricted": 2}


def weight_class(w):
    return "weight-4" if w <= 4 else "weight-6" if w <= 6 else "weight-8" if w <= 8 else "weight-9plus"


class Board:
    def __init__(self, pool_path, root):
        doc = json.load(open(pool_path))
        self.root = root
        self.parents = doc["parents"]
        self.commit = doc.get("board_commit")
        self.entries = [
            dict(
                n=p["n"],
                k=p["k"],
                d=p["d"],
                w=p["w"],
                code_type=p["code_type"],
                weight_class=p["weight_class"],
                locality_class=p["locality_class"],
                name=p["slug"],
                slug=p["slug"],
            )
            for p in self.parents
            if p.get("w") is not None
        ]
        self.snapshot = hashlib.sha256(
            json.dumps(sorted((p["slug"], p["checks_sha256"]) for p in self.parents)).encode()
        ).hexdigest()[:16]
        a = np.array(
            [
                (e["n"], e["k"], e["d"], e["w"], WORD.get(e["weight_class"], 9), LORD.get(e["locality_class"], 9))
                for e in self.entries
            ]
        )
        self._n, self._k, self._d, self._w, self._wc, self._lc = a.T
        self._layout = {}

    def d_star(self, n, k, w, locality_class):
        """Return the least claimed d at which a child with these (n, k, w) and cell is not dominated.

        Dominance (research/kit/frontier.py): in the cell, an entry dominates when n_e <= n, k_e >= k, d_e >= d,
        w_e <= w and at least one of the four is strict, so the child needs d above the best dominating entry's
        d when it is strictly better elsewhere, and equal to it when it is a tie in n, k and w.
        """
        lc = LORD.get(locality_class, 2)
        m = (self._wc <= WORD[weight_class(w)]) & (self._lc <= lc) & (self._n <= n) & (self._k >= k) & (self._w <= w)
        if not m.any():
            return 1
        strict = (self._n < n) | (self._k > k) | (self._w < w)
        return int(np.where(strict, self._d + 1, self._d)[m].max())

    def parent_layout(self, slug):
        """Return the parent's stored layout (coordinates, layers), or None."""
        if slug not in self._layout:
            try:
                loc = json.load(open(os.path.join(self.root, "codes", f"{slug}.json"))).get("locality") or {}
            except OSError:
                loc = {}
            self._layout[slug] = loc if loc.get("coordinates") else None
        return self._layout[slug]

    def child_locality(self, child, qldpc_verify):
        """Return the class the verifier gives the child: the parent's layout minus qubit q, on the child's checks.

        It can be looser than the parent's class (a removed qubit can widen a check's reach), so thresholds must
        use this class, not the parent's. A parent with no layout gives ``unrestricted``.
        """
        loc = self.parent_layout(child.parent)
        if loc is None:
            return "unrestricted"
        q = child.args["q"]
        coords = [c for i, c in enumerate(loc["coordinates"]) if i != q]
        dims = {len(c) for c in coords}
        if len(dims) != 1:
            return "unrestricted"
        sup = [[i for i in range(child.n) if v >> i & 1] for v in child.X + child.Z]
        radius, mult, spacing = qldpc_verify.layout_measures(coords, sup)
        return qldpc_verify.locality_class_for(
            next(iter(dims)), loc.get("layers", 1), radius, max(mult.values()), spacing
        )

    def point(self, child, d, qldpc_verify):
        """Return the child's claimed point as a frontier entry, in its real cell."""
        return dict(
            n=child.n,
            k=child.k,
            d=d,
            w=child.w,
            code_type="CSS",
            weight_class=weight_class(child.w),
            locality_class=self.child_locality(child, qldpc_verify),
        )
