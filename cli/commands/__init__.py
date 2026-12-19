"""The subcommands behind cli/qldpc.py, one module per concern; importing it sets up sys.path as qldpc.py did."""

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _rel in ("verify", "site", "research", os.path.join("research", "kit"), os.path.join("research", "audits")):
    sys.path.insert(0, os.path.join(_ROOT, _rel))
