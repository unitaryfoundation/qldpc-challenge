"""Keyed, resumable JSONL records.

One row per (parent, move, args). A stage writes ``<work>/<stage>/shard<i>.jsonl``; reading a stage returns
the rows deduplicated by key, the *last* row winning (a later row is a deliberate re-run), so a resumed or
restarted run can never double-count a child. Shards are assigned by a hash of the key, not by list
position, so changing a filter and restarting does not move a child to another shard (it did once, and
screened about 425 children twice).
"""

import glob
import json
import os
import zlib


def canon(args):
    return json.dumps(args, sort_keys=True)


def key_of(parent, move, args):
    return f"{parent}|{move}|{canon(args)}"


def row_key(r):
    return key_of(r["parent"], r["move"], r["args"])


def shard_of(key, nshards):
    return zlib.crc32(key.encode()) % nshards


class Stage:
    """The rows of one stage directory."""

    def __init__(self, work, name):
        self.dir = os.path.join(work, name)
        os.makedirs(self.dir, exist_ok=True)

    def path(self, shard=0):
        return os.path.join(self.dir, f"shard{shard}.jsonl")

    def read(self):
        """Return every row deduplicated by key (the last wins); rows without a move are keyed by parent."""
        rows = {}
        for f in sorted(glob.glob(os.path.join(self.dir, "shard*.jsonl"))):
            for line in open(f):
                try:
                    r = json.loads(line)
                except ValueError:
                    continue  # a torn last line from a killed run
                rows[row_key(r) if "move" in r else "marker|" + r.get("parent", "")] = r
        return rows

    def done_keys(self):
        return set(self.read())

    def append(self, row, shard=0):
        with open(self.path(shard), "a") as fh:
            fh.write(json.dumps(row) + "\n")
