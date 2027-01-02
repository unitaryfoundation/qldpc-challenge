"""Warn when a claimed distance is far above what a random code of that size reaches (issue #18508).

Above the exact certifiers' reach a distance is an upper bound that a randomized
search failed to lower, and at several hundred qubits that search stops long
before the true distance. [[678,113,166]] passed every blind search and was 61:
its checks were a light code's under an invertible change of variables. Nothing
in the verdict said that 166 was unusual.

The Gilbert-Varshamov distance does. It is the largest d with

    sum_{1 <= j < d} 3^j C(n, j) < 2^(n-k)                 non-CSS, all Paulis
    sum_{1 <= j < d} C(n, j)     < 2^((n-k)/2)             CSS, each side alone

(written below as sums from j = 0 against <=, the same integers), which is about
where a random code of that size sits. It is NOT a bound: a structured code can
beat it, so a claim above it is a question for a person and never a refusal.
This prints one warning per entry whose claim is more than RATIO times it, and
always exits 0 unless it cannot run.

What is judged: entries the PR adds or changes, n >= MIN_N (below that the
reference is too coarse), unless a certificate proves the whole claimed d.
An entry changed without raising d, n or k, such as a layout or a correction, is
left alone: its claim was there before.

research/kit/bounds.py applies the same reference when a submission is packaged,
and refuses from 1.5 up. A PR assembled by hand does not pass through it, which
is why this runs in CI. That file is not part of the trusted stack, so the
formula is repeated here; test_check_claimed_distance.py holds the two together.

Usage:
  python verify/check_claimed_distance.py --root PATH --base origin/main
  python verify/check_claimed_distance.py --root PATH --all     # list the standing entries
"""

import argparse
import functools
import json
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)  # trusted verify/ only
import check_frontier as frontier  # noqa: E402

RATIO = 1.25
MIN_N = 100
MAX_N = 5000  # the sums are exact integers of n bits; a larger n is not read


@functools.lru_cache(maxsize=None)
def gv_distance(n, k, css):
    """Return the Gilbert-Varshamov distance of an [[n,k]] code, at least 1."""
    cap, total, term, d = 1 << (n - k), 0, 1, 0
    while d < n:
        total += term
        if (total * total if css else total) > cap:
            break
        term = term * (n - d) * (1 if css else 3) // (d + 1)
        d += 1
    return max(1, d)


def excess(doc, cert=None):
    """Return (d, reference) when the document claims more than RATIO times the reference, else None."""
    n, k, d, code_type = frontier.axes(doc)
    if not all(type(x) is int for x in (n, k, d)) or not (MIN_N <= n <= MAX_N and 1 <= k <= n):
        return None
    ref = gv_distance(n, k, code_type == "CSS")
    if d <= RATIO * ref:
        return None
    if cert is not None and frontier.proved_distance(doc, cert) >= d:
        return None
    return d, ref


def describe(path, doc, found):
    """Return the warning for one entry."""
    d, ref = found
    return (
        f"{path} claims d = {d} for [[{doc['n']},{doc['k']}]], {d / ref:.2f} times the Gilbert-Varshamov distance "
        f"{ref}, which is about what a random code of that size has. A structured code can exceed it, but a search "
        f"that stopped too early looks the same. Before merging, look for structure the searches miss: undo any "
        f"invertible change of variables on the blocks and map the parent code's light logicals forward"
    )


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def claims_more(new, old):
    """Report whether `new` claims something `old` did not: a larger d or k, or other checks."""
    return (
        new["distance"]["d"] > old["distance"]["d"]
        or new["k"] > old["k"]
        or any(new.get(key) != old.get(key) for key in ("n", "checks", "code_type"))
    )


def check(root, base=None):
    """Return the warnings for the entries changed since `base`, or for the whole board without one."""
    if base is None:
        paths = {f"codes/{name}": "A" for name in os.listdir(os.path.join(root, "codes")) if name.endswith(".json")}
    else:
        paths = frontier.changes(root, base)
        fork = frontier._git(root, "merge-base", base, "HEAD").strip()
    found = []
    for path, status in sorted(paths.items()):
        if status == "D":
            continue
        try:
            doc = _load(os.path.join(root, path))
            if status != "A" and not claims_more(doc, json.loads(frontier._git(root, "show", f"{fork}:{path}"))):
                continue
            over = excess(doc, _load(os.path.join(root, "certs", os.path.basename(path))))
        except Exception as e:  # verify_all and check_certs report the files' own defects
            print(f"note: {path} is not readable here ({type(e).__name__}: {e})")
            continue
        if over:
            found.append((over[0] / over[1], describe(path, doc, over)))
    return [text for _, text in sorted(found, reverse=True)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=os.path.dirname(_HERE), help="the submitted checkout (default: this repository)")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--all", action="store_true", help="judge every entry on the board, not only the changed ones")
    args = ap.parse_args(argv)
    try:
        found = check(args.root, None if args.all else args.base)
    except (subprocess.CalledProcessError, OSError, ValueError) as e:
        print(f"::error::the claimed-distance check could not run: {str(getattr(e, 'stderr', None) or e).strip()}")
        return 1
    for text in found:
        print(f"::warning title=Distance claim to look at::{text} (issue #18508)")
    if not found:
        print(f"no claimed distance above {RATIO} times the Gilbert-Varshamov distance")
    return 0


if __name__ == "__main__":
    sys.exit(main())
