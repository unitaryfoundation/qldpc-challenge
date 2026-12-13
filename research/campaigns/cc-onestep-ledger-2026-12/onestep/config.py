"""Every tunable of a run, in one place, saved beside the results.

``Config.load`` reads an optional JSON file of overrides; ``save`` writes the resolved values (plus the
board snapshot) to ``<work>/config.json``, so the directory says exactly how it was produced.
"""

import json
import os
from dataclasses import asdict, dataclass, field

from .calculus import PINNED_COMMIT

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))


@dataclass
class Config:
    pool: str = ""  # parent pool JSON (research/kit/parent_pool.py output); required
    work: str = ""  # results directory; required, kept out of git
    root: str = ROOT  # the qldpc-challenge checkout
    calculus: str = ""  # code-calculus checkout; empty = $CODE_CALCULUS or a sibling of the challenge checkout
    calculus_commit: str = PINNED_COMMIT  # the commit the campaign is pinned to; attach refuses any other
    lanes: tuple = ("peel", "graft")
    n_max: int = 700  # parents above this are skipped
    only_parents: tuple = ()  # restrict screening to these slugs (tests, replays of a slice); empty = every parent
    w_max: int = 8  # children above this check weight are dropped
    min_d: int = 3  # the campaign's floor: below this a code is not worth a PR
    # screening ladder: (stage, trials, seed). Seeds differ per rung so a rung is an independent search.
    screen_trials: int = 2000
    screen_seed: int = 0
    rescreen_trials: int = 20000
    rescreen_seed: int = 1
    rescreen_min_found: int = 9  # witness weight below this skips rung 2 (cheap to search deeply at the gate)
    # deep ladder caps; the kit ladder runs 2,000 -> 20,000 -> 200,000 -> 2,000,000 up to the cap
    deep_cap_low: int = 8000  # claimed d <= 8
    deep_cap_high: int = 200000  # claimed d above 8
    deep_cap_full: int = 2000000  # the final pass on the codes that survive
    low_d: int = 8
    authors: tuple = ("@MathysRennela",)
    models: str = "Claude Sonnet 5.5, Claude Opus 5.5"
    harness: str = "Claude Code"
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path=None, **over):
        d = json.load(open(path)) if path else {}
        d.update({k: v for k, v in over.items() if v is not None})
        c = cls(**{k: (tuple(v) if k in ("lanes", "authors", "only_parents") else v) for k, v in d.items()})
        if not c.pool or not c.work:
            raise SystemExit("config: 'pool' and 'work' are required")
        return c

    def save(self, board=None):
        os.makedirs(self.work, exist_ok=True)
        d = asdict(self)
        if board is not None:
            d["board_commit"], d["board_snapshot"] = board.commit, board.snapshot
        json.dump(d, open(os.path.join(self.work, "config.json"), "w"), indent=1)
