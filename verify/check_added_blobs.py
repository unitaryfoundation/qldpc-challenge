#!/usr/bin/env python3
"""Refuse the blobs a pull request must not add: any ``.dem``, and any file over a size cap.

A deleted file never leaves the Git history. 2,818 ``.dem`` files (8.4 GB,
758 MB packed) were committed and removed again, and every clone still
carries them (issue #8062). The derived-error-model file is the one artifact
the verifier regenerates from the committed ``.stim``, so no PR has a reason
to add one anywhere; and a file of several megabytes outside the places that
hold them by design is a mistake (a run directory, an export, a notebook)
until someone says otherwise (issue #8064).

    python verify/check_added_blobs.py --base origin/main
    python verify/check_added_blobs.py --base origin/main --max-bytes 2000000 --allow 'research/audits/*.json'

Checks every file the diff against ``--base`` adds or modifies (a modified
file that grew past the cap counts; a deletion never does):

  1. No path ends in ``.dem``, wherever it is.
  2. No file is larger than ``--max-bytes`` (default MAX_BLOB_BYTES), unless
     its path matches an ``--allow`` glob.
  3. Under ``codes/``, a file the PR adds or grows is at most the larger of
     ``--codes-max-bytes`` (default MAX_CODES_ENTRY_BYTES) and
     CODES_BYTES_PER_QUBIT times the entry's own ``n``, and a file that
     already exists on the base grows by at most ``--codes-growth-bytes``
     (default MAX_CODES_GROWTH_BYTES), unless an ``--allow`` glob matches.
     A file that shrinks or keeps its size is never refused here, so cleaning
     up an oversized entry is always possible. Renames are not detected
     (``--no-renames``): a renamed file is an added file, so renaming an
     entry cannot carry growth past these caps.
  4. No added or modified entry is a symlink (mode 120000) or a gitlink
     (mode 160000, a submodule): the repository takes regular files only.
     The one exception is the repository's own skill mirror,
     ``.claude/skills/<name>`` -> ``../../.agents/skills/<name>``, which points
     inside the tree. A symlink is a tiny blob whose target the checks would
     otherwise follow into a file the PR never added.

The cap is set from the tree: the largest entry under codes/ is 0.3 MB, the
largest circuit file 1.3 MB, and research/ files are held to 200 KB by
verify/check_submission_scope.py, so nothing a PR legitimately adds today
comes near it. The generated site under docs/ is written to main by
site.yml, never by a pull request, and is not exempt here on purpose.

The codes/ caps exist because a 2 MB cap is no bound on a board entry. In
December 2026 one batch of transversal-gate backfills (#11693, #11694,
#11697) grew three entries from 22-46 KB to 0.70-0.93 MB each with dense,
basis-dependent action tables, and two more (#11695, #11696) reached 2.2 and
4.2 MB. They passed this check because each file stayed under 2 MB. Before
that batch the largest entry was 0.3 MB, so a 512 KiB cap on a new or grown
entry leaves room. The largest growth of an existing entry from other kinds
of change since September 2026 was 54 KB (per-side distance witnesses on
[[662,62,89]]), and a first layout added 40 KB, so 128 KiB of growth leaves
room for those and still stops the backfills (285 KB to 4.2 MB). The densest
large entries without gate claims run about 430 bytes per qubit
([[682,182,50]]: 294,801 bytes), so the entry cap scales as 600 bytes per
qubit above n = 874, and a legitimate large code does not need an --allow
glob. The global 2 MB cap still bounds a file whose ``n`` is overstated, and
the verifier refuses an ``n`` that does not match the checks.
Exit status is 0 when nothing is refused, 1 otherwise, and 2 when the diff
could not be computed (fail closed).
"""

import argparse
import fnmatch
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_BLOB_BYTES = 2_000_000
CODES_PREFIX = "codes/"
MAX_CODES_ENTRY_BYTES = 512 * 1024
MAX_CODES_GROWTH_BYTES = 128 * 1024
CODES_BYTES_PER_QUBIT = 600
REGULAR_MODES = ("100644", "100755")
MIRROR_PREFIX = ".claude/skills/"


def changed_paths(base, root):
    """Paths the tree adds, modifies, or changes the type of against ``base``.

    Two-dot, so a shallow fetch of the base works. A type change (T) is a
    regular file replaced by a symlink or a gitlink, or the reverse, so it is
    listed with the additions and modifications.
    """
    try:
        out = subprocess.check_output(
            ["git", "diff", "--name-only", "--no-renames", "--diff-filter=AMT", base, "HEAD"], cwd=root, text=True
        )
    except Exception as e:  # noqa: BLE001 - an uncomputable diff is a refusal, not a pass
        print(f"could not diff against {base}: {e}")
        return None
    return [p for p in out.splitlines() if p.strip()]


def _skill_mirror(rel, target):
    """Return True for the repository's own skill mirror: .claude/skills/<name> -> ../../.agents/skills/<name>."""
    if not rel.startswith(MIRROR_PREFIX):
        return False
    name = rel[len(MIRROR_PREFIX) :]
    return bool(name) and "/" not in name and target == f"../../.agents/skills/{name}"


def non_regular_problems(paths, root):
    """Return (path, reason) pairs for added or modified entries that are not regular files.

    ``git ls-tree`` reports the mode and object of each path at HEAD: 100644
    and 100755 are regular files, 120000 is a symlink and 160000 a gitlink
    (submodule). Only regular files are accepted, plus the repository's skill
    mirror symlinks whose target is inside the tree. Return None when git
    cannot report the entries, so the caller fails closed.
    """
    if not paths:
        return []
    try:
        out = subprocess.check_output(["git", "ls-tree", "-z", "HEAD", "--", *sorted(paths)], cwd=root, text=True)
    except Exception as e:  # noqa: BLE001 - an unreadable tree is a refusal, not a pass
        print(f"could not read entry modes from HEAD: {e}")
        return None
    entries = {}
    for record in out.split("\0"):
        if not record:
            continue
        meta, sep, rel = record.partition("\t")
        parts = meta.split()
        if sep and len(parts) >= 3:
            entries[rel] = (parts[0], parts[2])
    problems = []
    for rel in sorted(paths):
        mode, oid = entries.get(rel, ("", ""))
        if mode in REGULAR_MODES:
            continue
        if mode == "120000":
            try:
                target = subprocess.check_output(["git", "cat-file", "blob", oid], cwd=root, text=True).strip()
            except Exception as e:  # noqa: BLE001 - an unreadable link is a refusal, not a pass
                print(f"could not read symlink {rel} from HEAD: {e}")
                return None
            if _skill_mirror(rel, target):
                continue
            problems.append((rel, f"a symlink to {target!r}; the repository takes regular files only"))
        elif mode == "160000":
            problems.append((rel, "a gitlink (submodule); the repository takes regular files only"))
        else:
            problems.append((rel, f"an entry of mode {mode or 'unknown'}; the repository takes regular files only"))
    return problems


def base_size(base, rel, root):
    """Size of ``rel`` on ``base`` in bytes, 0 when the base has no such file."""
    spec = f"{base}:{rel}"
    if subprocess.run(["git", "cat-file", "-e", spec], cwd=root, capture_output=True, check=False).returncode != 0:
        return 0
    return int(subprocess.check_output(["git", "cat-file", "-s", spec], cwd=root, text=True).strip())


def entry_cap(full, codes_max_bytes):
    """Return the size cap for one codes/ file: the fixed cap, or CODES_BYTES_PER_QUBIT per qubit if larger."""
    try:
        with open(full, encoding="utf-8") as f:
            n = json.load(f).get("n")
    except (OSError, ValueError, AttributeError):
        return codes_max_bytes
    if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
        return codes_max_bytes
    return max(codes_max_bytes, CODES_BYTES_PER_QUBIT * n)


def audit(
    paths,
    root,
    *,
    max_bytes=MAX_BLOB_BYTES,
    allow=(),
    base=None,
    codes_max_bytes=MAX_CODES_ENTRY_BYTES,
    codes_growth_bytes=MAX_CODES_GROWTH_BYTES,
):
    """Return (path, reason) pairs for the paths this check refuses.

    The codes/ caps need the base sizes, so they apply only when ``base`` is given.
    """
    problems = []
    for rel in sorted(paths):
        if rel.endswith(".dem"):
            problems.append((rel, "a .dem file; the verifier derives it from the committed .stim"))
            continue
        full = os.path.join(root, rel)
        if not os.path.isfile(full):
            continue
        size = os.path.getsize(full)
        allowed = any(fnmatch.fnmatch(rel, g) for g in allow)
        if size > max_bytes and not allowed:
            problems.append((rel, f"{size:,} bytes, over the {max_bytes:,}-byte cap for a file a PR adds"))
            continue
        if base is None or allowed or not rel.startswith(CODES_PREFIX):
            continue
        before = base_size(base, rel, root)
        grew = size - before
        if grew <= 0:
            continue
        cap = entry_cap(full, codes_max_bytes)
        if size > cap:
            problems.append((rel, f"{size:,} bytes, over the {cap:,}-byte cap for a codes/ entry a PR adds or grows"))
        elif before and grew > codes_growth_bytes:
            problems.append(
                (
                    rel,
                    f"grew by {grew:,} bytes ({before:,} to {size:,}), over the {codes_growth_bytes:,}-byte cap "
                    "on how much a PR may grow an existing codes/ entry",
                )
            )
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="origin/main", help="the ref the PR is diffed against")
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--max-bytes", type=int, default=MAX_BLOB_BYTES)
    ap.add_argument("--codes-max-bytes", type=int, default=MAX_CODES_ENTRY_BYTES)
    ap.add_argument("--codes-growth-bytes", type=int, default=MAX_CODES_GROWTH_BYTES)
    ap.add_argument("--allow", action="append", default=[], help="a path glob exempt from the size caps (repeatable)")
    a = ap.parse_args(argv)
    paths = changed_paths(a.base, a.root)
    if paths is None:
        return 2
    mode_problems = non_regular_problems(paths, a.root)
    if mode_problems is None:
        return 2
    try:
        problems = audit(
            paths,
            a.root,
            max_bytes=a.max_bytes,
            allow=a.allow,
            base=a.base,
            codes_max_bytes=a.codes_max_bytes,
            codes_growth_bytes=a.codes_growth_bytes,
        )
    except Exception as e:  # noqa: BLE001 - an unreadable base size is a refusal, not a pass
        print(f"could not read base sizes from {a.base}: {e}")
        return 2
    problems = sorted(mode_problems + problems)
    if not problems:
        print(f"added blobs ok ({len(paths)} added or modified file(s) checked against {a.base})")
        return 0
    print("This PR adds files the repository does not take:")
    for rel, why in problems:
        print(f"  {rel}: {why}")
    print(
        "\nA .dem is regenerated by the verifier, so leave it out. A codes/ entry that grew "
        "past its cap is carrying data the board should not store: read the diff before anything "
        "else. A large file that belongs needs an --allow glob in .github/workflows/pr-checks.yml, "
        "with the reason in the PR. A symlink or a gitlink is not a file the repository takes: "
        "add the real file, or for a skill mirror point .claude/skills/<name> at "
        "../../.agents/skills/<name>."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
