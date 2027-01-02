"""Run the test suite. A thin wrapper over pytest, kept as the documented entry
point so CI and the README command do not change.

Discovery is still by convention -- pytest collects test_*.py under verify/,
research/, site/, and cli/ -- so a new test joins the suite the moment it exists and
cannot be silently left out of CI the way a hand-listed step can (which is how
two of five tests once went unrun).

  uv run --frozen python run_tests.py              # everything (what CI runs on main)
  uv run --frozen python run_tests.py --skip-slow  # quick local iteration
  uv run --frozen python run_tests.py --shard 0/4  # one of four file shards (what CI runs on a PR)
  uv run --frozen python run_tests.py --data-part marked  # a data-only push to main, with the other DATA_PARTS

To run or debug one test, call pytest directly; it replaces running a test file
as a standalone script:

  uv run pytest verify/test_verifier.py            # one file
  uv run pytest verify/test_verifier.py::test_main # one test
  uv run pytest -k refute -x --pdb                 # match, stop, drop into pdb
"""

import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DIRECTORIES = ["verify", "research", "site", "cli"]

# The suite's heavy hitters, as pytest node ids or a whole path. --skip-slow is a
# local-iteration flag: CI never passes it, so what it skips is the same set CI runs.
SLOW = [
    "verify/test_refute_gate.py::test_structural_stage_ordering",
    "verify/test_refute_gate.py::test_orbit_fold_stage_ordering",
    "verify/test_validate_candidate.py::test_validate_candidate",
    "verify/test_stabilizer_codes.py::test_hadamard_copy_of_a_board_code_is_a_duplicate",
    "verify/test_verifier.py::test_adversarial",
    "verify/test_verifier.py::test_main",
    "cli/test_reproduce.py::test_the_cheap_core_reproduces_and_writes_a_receipt",
    # a whole file, because its module-scoped board load costs more than its tests
    "verify/test_cli_targets.py",
]

# Sharding (issue #7801). verify.yml runs the suite on a pull request as K
# jobs of `--shard I/K`, each collecting a disjoint set of the test files, so
# the suite's wall time is the heaviest shard's rather than the sum. Files are
# the unit, not tests: a module-scoped fixture (test_cli_targets.py's board
# load) is paid once in one shard, and pytest's collection order inside a file
# is kept. The assignment is the same on every runner because it reads only
# the tree: the files are weighted, sorted heaviest first, and each goes to
# the lightest shard so far (longest-processing-time first). A file's weight
# is its own seconds on the hosted runner when WEIGHTS names it and otherwise
# SECONDS_PER_TEST times its test functions, which is what the light files
# average. Refresh WEIGHTS from a run of `--durations=0` (the laptop
# and the runner agree within a few percent on this suite) when a shard runs
# long: `python run_tests.py --shard-plan` prints the plan with its weights.
#
# The files under BOARD_READERS load the committed board (site/build.py's
# load_entries, the gate's _board_entries, the prescreen index), and the
# first of them in a process pays the one cold structural pass over it,
# COLD_PASS seconds on the runner (353 s over 4,068 entries on 2026-11-30;
# 357 s over 6,027 on 2026-12-18, with conftest.py's warm-up on every core),
# which the rest then read from the in-process snapshot and the session's
# board memo (conftest.py's `board_memo`). The plan charges a shard the pass
# once when it holds any of them and packs them into as few shards as the
# balance allows; a reader left off the list would cost its shard a second
# pass unannounced, and a file listed that reads the board only through a
# fixture costs nothing, so when in doubt list it. A new test that reads the
# whole board belongs here; to find the readers again, run every test file
# alone in its own process and list the ones that take minutes.
SECONDS_PER_TEST = 0.15  # the 119 files under 10 s took 193 s between them
COLD_PASS = 360.0
MIN_GAIN = 60.0  # a further shard paying the pass must take at least this off the heaviest shard
WEIGHTS = {
    # a file's own seconds, without the cold pass: the hosted runner's per-file
    # times in verify.yml run 50347520812 on main (2026-12-18, 6,027 entries),
    # every file of 5 s or more and every BOARD_READERS file
    "verify/test_refute_gate.py": 344.0,
    "verify/test_transversal_gates.py": 117.0,
    "research/audits/test_frontier_history.py": 75.0,
    "research/test_campaign_reconcile.py": 63.0,
    "verify/test_cli_targets.py": 62.0,
    "research/test_promote.py": 55.0,
    "research/test_documented_examples.py": 55.0,
    "research/test_circuit_autogen.py": 47.0,
    "verify/test_ler.py": 46.0,
    "cli/test_cli_batch.py": 44.0,
    "verify/test_heuristic_distance.py": 37.0,
    "verify/test_validate_candidate.py": 36.0,
    "cli/test_cli_circuits.py": 33.0,
    "research/audits/test_sisyphus_circuit_sweep.py": 31.0,
    "verify/test_sisyphus_code_gate.py": 31.0,
    "research/certs/test_certify_sweep.py": 19.0,
    "verify/test_recapture.py": 18.0,
    "research/audits/test_sisyphus_code_sweep.py": 12.0,
    "research/test_campaign.py": 12.0,
    "research/test_proximity.py": 12.0,
    "verify/test_verifier.py": 12.0,
    "verify/test_circuit_gate.py": 12.0,
    "research/test_circuit_search.py": 11.0,
    "research/test_layer_code.py": 11.0,
    "verify/test_circuit_verify.py": 11.0,
    "cli/test_cli_json.py": 10.0,
    "cli/test_cli_peer_audit.py": 9.0,
    "research/audits/test_recapture_census.py": 9.0,
    "research/test_sat_rungs.py": 8.0,
    "verify/test_cli_reuse_witnesses.py": 7.0,
    "verify/test_replay_formal.py": 6.0,
    "research/certs/test_certification_queue.py": 6.0,
    "research/test_screen_adaptive.py": 6.0,
    "research/test_multisize.py": 5.0,
    "verify/test_stabilizer_codes.py": 5.0,
    "verify/test_board_pass_contract.py": 5.0,
    "verify/test_cli_dry_run.py": 3.0,
    "research/test_prescreen.py": 3.0,
    "cli/test_reproduce.py": 2.0,
    "cli/test_cli_budget.py": 2.0,
    "verify/test_frontier_summary.py": 1.0,
    "verify/test_receipt.py": 1.0,
}
BOARD_READERS = [
    # Each of these, run alone in a process with the memo off, took 500 s or
    # more on 2026-11-30 where the rest of the suite took seconds: it loads
    # the committed board, through the site loader, the gate, the prescreen
    # index, or a CLI command, and pays the pass when nothing in its process
    # has. test_cli_targets loads it in a module fixture.
    "cli/test_cli_budget.py",
    "cli/test_reproduce.py",
    "research/test_documented_examples.py",
    "research/test_prescreen.py",
    "research/test_screen_adaptive.py",
    "verify/test_board_pass_contract.py",
    "verify/test_cli_dry_run.py",
    "verify/test_cli_reuse_witnesses.py",
    "verify/test_cli_targets.py",
    "verify/test_frontier_summary.py",
    "verify/test_receipt.py",
    "verify/test_refute_gate.py",
    "verify/test_validate_candidate.py",
    "verify/test_verifier.py",
]

# The tests that read the committed data, in three parts (issue #17381).
# verify.yml runs them on a push to main when only data changed since main was
# last covered: no other test's code or input changed. `readers` is every test
# of the BOARD_READERS files, which share the one cold pass over the board.
# `marked` is the tests marked `board` or `fullboard` in every other file
# (conftest.py says which tests carry the marks, and fails one that should and
# does not). `named` is the files given on the command line, the ones
# verify/ci_detect_changes.sh finds to name a changed entry, without those
# `readers` runs.
DATA_PARTS = ("readers", "marked", "named")
DATA_MARKS = "board or fullboard"

# Test files that read blobs from codes/ history: a replay of past board
# states, or the board at a pinned past commit. CI's checkout is blobless, and
# verify.yml backfills those blobs only in the self-test shard that holds one of
# these files ("fetch the blobs of codes/ history"), so a reader left off the
# list fails with `git cat-file` exiting 128 as soon as the shard plan moves it
# away from a listed one. A new test that reads past board states belongs here.
HISTORY_READERS = [
    "research/audits/test_frontier_history.py",
    "research/test_floor_audit.py",
    "verify/test_cli_targets.py",
]


def test_files(root=ROOT):
    """Every test_*.py pytest collects under DIRECTORIES, repo-relative and sorted.

    research/candidates/ is gitignored staging output and conftest.py tells
    pytest to ignore it, so it is left out here too.
    """
    out = []
    for directory in DIRECTORIES:
        for dirpath, dirnames, filenames in os.walk(os.path.join(root, directory)):
            rel_dir = os.path.relpath(dirpath, root)
            if rel_dir == os.path.join("research", "candidates"):
                dirnames[:] = []
                continue
            dirnames.sort()
            for name in sorted(filenames):
                if name.startswith("test_") and name.endswith(".py"):
                    out.append(os.path.join(rel_dir, name).replace(os.sep, "/"))
    return sorted(out)


def data_part(part, root=ROOT):
    """Return the pytest arguments for `readers` or `marked` of DATA_PARTS."""
    if part == "readers":
        return sorted(BOARD_READERS)
    return [f for f in test_files(root) if f not in BOARD_READERS] + ["-m", DATA_MARKS]


def weight(path, root=ROOT):
    """Estimated seconds for one test file: WEIGHTS, else SECONDS_PER_TEST per test function."""
    if path in WEIGHTS:
        return WEIGHTS[path]
    try:
        with open(os.path.join(root, path), encoding="utf-8") as f:
            tests = len(re.findall(r"^\s*(?:async\s+)?def\s+test_", f.read(), re.M))
    except OSError:
        tests = 0
    return SECONDS_PER_TEST * max(tests, 1)


def shard_plan(shards, root=ROOT, files=None):
    """Return ``[(files, seconds)]`` for each of ``shards`` shards, the files sorted within each.

    Files go heaviest first to the lightest shard. A shard that holds any of
    BOARD_READERS is charged COLD_PASS once, so the readers are first packed
    into g shards, for every g from one up, the other files are spread over
    all the shards after them, and the g with the lowest heaviest shard
    wins, a larger g only when it takes MIN_GAIN seconds off the heaviest
    shard: one pass while the readers fit beside the rest, a second only
    when spreading them is clearly cheaper than the pass.
    """
    if shards < 1:
        raise ValueError("shards must be at least 1")
    files = test_files(root) if files is None else list(files)
    readers = sorted((f for f in files if f in BOARD_READERS), key=lambda f: (-weight(f, root), f))
    others = sorted((f for f in files if f not in BOARD_READERS), key=lambda f: (-weight(f, root), f))
    best = None
    for groups in range(0 if not readers else 1, min(shards, len(readers)) + 1):
        bins = [([], COLD_PASS if j < groups else 0.0) for j in range(shards)]
        for path in readers:
            i = min(range(groups), key=lambda j: (bins[j][1], j))
            bins[i] = (bins[i][0] + [path], bins[i][1] + weight(path, root))
        for path in others:
            i = min(range(shards), key=lambda j: (bins[j][1], j))
            bins[i] = (bins[i][0] + [path], bins[i][1] + weight(path, root))
        worst = max(seconds for _, seconds in bins)
        if best is None or worst <= best[0] - MIN_GAIN:
            best = (worst, bins)
    return [(sorted(paths), seconds) for paths, seconds in best[1]]


def parse_shard(spec):
    """Return ``(index, count)`` for ``I/K`` with ``0 <= I < K``; raise ValueError otherwise."""
    m = re.fullmatch(r"(\d+)/(\d+)", spec or "")
    if not m:
        raise ValueError(f"--shard takes I/K, got {spec!r}")
    index, count = int(m.group(1)), int(m.group(2))
    if count < 1 or index >= count:
        raise ValueError(f"--shard {spec}: the index must be below the count")
    return index, count


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-slow", action="store_true", help="skip the tests listed in SLOW")
    ap.add_argument("--shard", metavar="I/K", help="run shard I of K (0-based), a disjoint set of the test files")
    ap.add_argument(
        "--data-part", choices=DATA_PARTS, help="run one part of the tests that read the committed data"
    )
    ap.add_argument(
        "--shard-plan", action="store_true", help="print the shard plan for --shard's K (default 4) and exit"
    )
    args, extra = ap.parse_known_args(argv)

    if args.shard_plan:
        count = parse_shard(args.shard)[1] if args.shard else 4
        for i, (paths, seconds) in enumerate(shard_plan(count)):
            print(f"shard {i}/{count}: {len(paths)} files, about {seconds:.0f} s")
            for path in paths:
                print(f"  {weight(path):7.1f}  {path}")
        return 0

    cmd = [sys.executable, "-m", "pytest"]
    if args.data_part:
        if args.shard:
            ap.error("--data-part is not combined with --shard")
        if args.data_part == "named":
            extra = [a for a in extra if a not in BOARD_READERS]
            if not any(a.endswith(".py") for a in extra):
                print("no test file outside BOARD_READERS was named")
                return 0
        else:
            cmd += data_part(args.data_part)
    elif args.shard:
        try:
            index, count = parse_shard(args.shard)
        except ValueError as e:
            print(f"run_tests.py: {e}", file=sys.stderr)
            return 2
        paths, seconds = shard_plan(count)[index]
        print(
            f"shard {index}/{count}: {len(paths)} files, about {seconds:.0f} s by the weights in run_tests.py",
            flush=True,
        )
        cmd += paths
    else:
        cmd += DIRECTORIES
    if args.skip_slow and SLOW:
        for s in SLOW:
            # --deselect takes its id as a separate argv entry; a bare
            # "--deselect" is a pytest usage error.
            if "::" in s:
                cmd += ["--deselect", s]
            else:
                cmd += ["--ignore=" + s]
    cmd += extra
    return subprocess.run(cmd, cwd=ROOT).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
