"""Say whether a pull request needs the deep Sisyphus stage, for verify.yml's `detect` job.

    python3 verify/ci_deep_needed.py origin/main

prints one line for ``$GITHUB_OUTPUT``::

    deep_sisyphus=true|false

It is true when the change since the merge base with the given ref adds or
edits an entry under codes/ whose claim verify/deep_sisyphus.py searches
(deep_sisyphus.applies: d of DEEP_MIN_D or more on DEEP_MIN_N qubits or
more), or edits the stage itself or this file. The jobs of the stage then
boot, and verify/deep_sisyphus.py decides, from the diff class, which of
those entries it searches; without this, every code pull request would boot
DEEP_JOBS runners to find nothing to do.

The answer names what is safe to skip. An entry that does not parse as a JSON
object, or a diff or a blob that git cannot give, answers true. A removed
entry leaves nothing to search.

Standard library only: the job that runs it installs nothing.
"""

import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deep_sisyphus as D  # standard library only at import

SELF = {"verify/ci_deep_needed.py", "verify/deep_sisyphus.py"}


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def needed(base):
    """Return True when the change since the merge base with base needs the deep stage."""
    try:
        names = _git("diff", "--name-only", "--no-renames", "--diff-filter=AMR", f"{base}...HEAD").split("\n")
    except (subprocess.CalledProcessError, OSError):
        return True
    for path in filter(None, names):
        if path in SELF:
            return True
        if not (path.startswith("codes/") and path.endswith(".json")):
            continue
        try:
            doc = json.loads(_git("show", f"HEAD:{path}"))
        except (subprocess.CalledProcessError, OSError, ValueError):
            return True
        if not isinstance(doc, dict):
            return True
        try:
            if D.applies(doc):
                return True
        except Exception:
            return True
    return False


def main(argv):
    if len(argv) != 1:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    print(f"deep_sisyphus={'true' if needed(argv[0]) else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
