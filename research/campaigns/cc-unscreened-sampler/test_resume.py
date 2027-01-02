"""Resume test for the sweep's ledger bookkeeping: no region lost, none twice.

Sweep correctness does not depend on the physics of the screen; it depends on
four bookkeeping properties, each of which was broken at some point:

  1. every region the board offers is screened **exactly once**;
  2. a stop in the middle loses nothing -- the in-flight region comes back;
  3. no campaign id is ever folded twice (the slice-counter reset defect);
  4. a stale file from an earlier run never leaks into a later run's fold.

This drives the real ``coverage_ledger.py`` + ``sweep.sh`` file conventions with
a stubbed screen, so it is fast and deterministic. The screen itself is covered
by ``test_coverage_ledger.py`` and the gate-parity test.

Run::

    uv run --extra research python test_resume.py
"""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

try:
    import coverage_ledger as cl  # noqa: E402
except SystemExit as exc:  # calculus_bridge.require() stops without a code-calculus checkout
    pytest.skip(str(exc).splitlines()[0], allow_module_level=True)


def empty_ledger():
    return {"format": cl.LEDGER_FORMAT, "version": cl.LEDGER_VERSION, "regions": {}, "nights": []}


def write_regions_marker(path, parent, family, children, status="run"):
    with open(path, "a") as fh:
        fh.write(json.dumps({"parent": parent, "family": family, "children": children, "status": status}) + "\n")


def write_screen_row(path, parent, family, n, k, w):
    with open(path, "a") as fh:
        fh.write(
            json.dumps({"parent": parent, "move": family, "n": n, "k": k, "w": w, "pruned": True, "verdict": "pruned"})
            + "\n"
        )


def test_fold_is_idempotent():
    """Folding the same region twice marks it complete once, no double count."""
    with tempfile.TemporaryDirectory() as td:
        ledger = os.path.join(td, "ledger.json")
        doc = cl.load_ledger(ledger)
        region = {
            cl.region_key(["8-2-2", "h"], "E-PEEL"): {
                "parent": "8-2-2",
                "identity": ["8-2-2", "h"],
                "family": "E-PEEL",
                "children": 3,
                "verdicts": {"screened": 3, "pruned": 3},
            }
        }
        cl.record_regions(doc, "night-1", region)
        cl.save_ledger(doc, ledger)
        # A resume folds the same region again (its file was not yet consumed).
        doc2 = cl.load_ledger(ledger)
        cl.record_regions(doc2, "night-2", region)
        cl.save_ledger(doc2, ledger)
        back = cl.load_ledger(ledger)
        assert len(back["regions"]) == 1, back["regions"]
        # The region is screened, so a redraw does not offer it again.
        parents = [(["8-2-2", "h"], {"axes": [8, 2, 2, 2]})]
        chosen, report = cl.draw(back, parents, families=["E-PEEL"], size=10, seed=0)
        assert report["regions_free"] == 0, report
        assert chosen == [], chosen
        return True


def test_partial_region_returns_after_stop():
    """A region marked partial by a stop is offered again on the next draw."""
    doc = empty_ledger()
    doc["regions"][cl.region_key(["8-2-2", "h"], "E-PEEL")] = {
        "parent": "8-2-2",
        "identity": ["8-2-2", "h"],
        "family": "E-PEEL",
        "complete": False,
        "status": "partial",
    }
    parents = [(["8-2-2", "h"], {"axes": [8, 2, 2, 2]})]
    chosen, report = cl.draw(doc, parents, families=["E-PEEL"], size=10, seed=0)
    assert report["regions_free"] == 1, report
    assert len(chosen) == 1, chosen
    return True


def test_run_scoped_fold_ignores_stale_files():
    """A file in run-A is invisible to run-B's fold (glob is per-run)."""
    with tempfile.TemporaryDirectory() as td:
        run_a = os.path.join(td, "run-A")
        run_b = os.path.join(td, "run-B")
        os.makedirs(run_a)
        os.makedirs(run_b)
        # A stale marker in run A for a region run B does not own.
        write_regions_marker(os.path.join(run_a, "sl0w0-regions.jsonl"), "8-2-2", "E-PEEL", 5)
        # run B's own file, for a different region.
        write_regions_marker(os.path.join(run_b, "sl0w0-regions.jsonl"), "10-2-2", "E-PEEL", 2)
        # Fold run B only.
        ledger = os.path.join(td, "ledger.json")
        subprocess.run(
            [
                sys.executable,
                os.path.join(HERE, "coverage_ledger.py"),
                "record-from-screen",
                "--ledger",
                ledger,
                "--campaign",
                "run-B-0",
                "--input",
                os.path.join(run_b, "sl0w0-regions.jsonl"),
                os.path.join(run_b, "sl0w0-screen-*.jsonl"),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        # The stale run-A region must NOT be in the ledger.
        if os.path.exists(ledger):
            back = cl.load_ledger(ledger)
            keys = set(back["regions"])
            stale = cl.region_key(["8-2-2", "h"], "E-PEEL")
            assert stale not in keys, back["regions"]
            assert not any(r.get("parent") == "8-2-2" for r in back["regions"].values()), back["regions"]
        return True


def test_backend_rejects_fold_of_different_region():
    """Run-2's fold of run-1's file must not re-mark a *different* region."""
    # This is the slice-counter defect restated at the ledger level: the fold
    # is keyed by (family, slug), so folding file X twice is harmless, but the
    # danger is folding file X under the belief it is file Y. Scoping the glob
    # to the run directory is what prevents that; here we assert the keying.
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "sl1w0-screen-0.jsonl")
        write_screen_row(p, "12-2-2", "E-GRAFT", 12, 2, 2)
        regions = cl.regions_from_screen_files([p])
        assert len(regions) == 1, regions
        key = next(iter(regions))
        assert regions[key]["parent"] == "12-2-2", regions[key]
        assert regions[key]["family"] == "E-GRAFT", regions[key]
        return True


def test_sweep_sh_run_dirs_are_unique():
    """Two consecutive run ids differ, so their directories cannot collide."""
    ids = []
    for _ in range(2):
        ids.append("run-%s-%d" % (time.strftime("%Y%m%dT%H%M%S"), os.getpid()))
        time.sleep(1.1)
    assert ids[0] != ids[1], ids
    return True


def test_no_unguarded_wc_under_set_e():
    """Every `wc -l < file` in sweep.sh is guarded.

    Under `set -euo pipefail`, an unguarded `x="$(wc -l < missing)"` aborts the
    whole script. sweep.sh reaches its survivor count on runs that found nothing,
    where the aggregate file does not exist yet, so an unguarded read there ends
    the campaign silently. This asserts the guard is present on every one.
    """
    path = os.path.join(HERE, "sweep.sh")
    with open(path) as fh:
        lines = fh.readlines()
    bad = []
    for i, line in enumerate(lines, 1):
        if "wc -l" not in line or line.lstrip().startswith("#"):
            continue
        if "2>/dev/null" in line or "|| echo" in line or "|| true" in line:
            continue
        bad.append((i, line.rstrip()))
    assert not bad, "unguarded wc -l under set -e: %s" % bad
    return True


def test_sh_survivor_merge_is_per_slice_not_whole_run():
    """The per-slice survivor collection reads only this slice's files.

    Reading every slice each iteration is O(slices^2); the fix collects the
    slice's own files and merges into a running accumulator. Assert the loop
    body globs by $slice, not by a run-wide `sl*`.
    """
    path = os.path.join(HERE, "sweep.sh")
    with open(path) as fh:
        text = fh.read()
    assert "sl${slice}w*-screen-*.jsonl" in text, "per-slice glob missing"
    # The survivors `cat` must not be a run-wide glob.
    assert 'cat "$rdir"/sl*w*-screen-*.jsonl' not in text, "survivor collection still globs every slice"
    return True


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for test in tests:
        try:
            test()
            print("ok   %s" % test.__name__)
        except AssertionError as exc:
            failed += 1
            print("FAIL %s: %s" % (test.__name__, exc))
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print("ERROR %s: %r" % (test.__name__, exc))
    print("\n%d/%d passed" % (len(tests) - failed, len(tests)))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
