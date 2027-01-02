"""``python -m onestep <stage> --config CFG.json [--shard I --nshards N]``  (run from the campaign directory).

Stages in order: screen, rescreen, plan, gate, deep, deep --full, finalize, submit, status.
"""

import argparse
import json
import sys

from . import calculus, stages
from .board import Board
from .config import Config
from .ledger import Stage


def main(argv=None):
    ap = argparse.ArgumentParser(prog="onestep", description=__doc__)
    ap.add_argument("stage", choices=["screen", "rescreen", "plan", "gate", "deep", "finalize", "submit", "status"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--nshards", type=int, default=1)
    ap.add_argument(
        "--full", action="store_true", help="deep: the final trial cap on codes that already passed the ladder"
    )
    ap.add_argument("--open-pr", action="store_true", help="submit: open the PRs (default is a dry run)")
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int, default=None)
    a = ap.parse_args(argv)
    cfg = Config.load(a.config)
    board = Board(cfg.pool, cfg.root)
    if a.stage != "status":
        calculus.attach(cfg.calculus or calculus.default_path(cfg.root), cfg.calculus_commit)
    cfg.save(board)
    if a.stage == "status":
        for s in ("screen", "rescreen", "gate", "deep", "deepfull"):
            print(s, len(Stage(cfg.work, s).read()))
        return
    if a.stage == "submit":
        from . import submit

        submit.file_all(
            cfg,
            f"{cfg.work}/final_manifest.json",
            f"{cfg.work}/submit",
            "--open-pr" if a.open_pr else "--dry-run",
            a.start,
            a.end,
        )
        return
    fn = getattr(stages, a.stage)
    args = (cfg, board) if a.stage in ("plan", "finalize") else (cfg, board, a.shard, a.nshards)
    kw = dict(full=a.full) if a.stage == "deep" else {}
    print(json.dumps(fn(*args, **kw), default=str))


if __name__ == "__main__":
    sys.exit(main())
