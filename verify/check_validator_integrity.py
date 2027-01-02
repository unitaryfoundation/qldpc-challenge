"""Integrity check for the repo-local production verdict/policy closure (CI).

Validation is only as trustworthy as the entrypoints, local dependencies, schema,
build inputs, and workflow definitions that produce its verdicts. If one of those
could change without appearing in the manifest, a later submission would inherit a
different trusted gate with no re-pin to call attention to the change. This pins the
SHA-256 of the current repo-local production closure and fails if any of it drifts.

Effect: a change to the trusted stack cannot be silent. It must re-pin the manifest
(`--update`), and that manifest diff is a small, reviewable, CODEOWNERS-gatable line
in the PR. Code submissions are still judged by the base branch's trusted checkout;
the manifest is the durable review signal for deliberate changes to that checkout.

  python verify/check_validator_integrity.py             # verify; exit 1 on drift
  python verify/check_validator_integrity.py --update     # re-pin a reviewed change
  python verify/check_validator_integrity.py --root PATH  # check another tree
"""

import argparse
import glob
import hashlib
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)

# Explicit repo-relative production closure. Keep this list readable: it is the
# statement of which local sources and configuration can change a validation,
# refutation, authorship, submission-scope, or prose-policy verdict. Tests,
# submissions, generated binaries, site rendering, and unused offline tools are not
# verdict dependencies. validator_manifest.json cannot hash itself without recursion.
TRUSTED = (
    # CI orchestration: selects the trusted checkout, commands, and arguments.
    # Every workflow is pinned so a permission or trigger change is a reviewable
    # manifest diff, not only the ones that judge submissions.
    ".github/workflows/arxiv-watch-weekly.yml",
    ".github/workflows/certification-queue.yml",
    ".github/workflows/certify-weekly.yml",
    ".github/workflows/emlint-advisory.yml",
    ".github/workflows/erasure-weekly.yml",
    ".github/workflows/formal-replay-job.yml",
    ".github/workflows/formal-replay.yml",
    ".github/workflows/gate-coverage-weekly.yml",
    ".github/workflows/hygiene.yml",
    ".github/workflows/land-on-main.yml",
    ".github/workflows/layouts-weekly.yml",
    ".github/workflows/ler-weekly.yml",
    ".github/workflows/pr-checks.yml",
    ".github/workflows/pr-diagnosis.yml",
    ".github/workflows/proof-replay-report.yml",
    ".github/workflows/proof-replay.yml",
    ".github/workflows/prose-sweep.yml",
    ".github/workflows/provenance-top-up.yml",
    ".github/workflows/refute-weekly.yml",
    ".github/workflows/reproduce.yml",
    ".github/workflows/schedule-watch.yml",
    ".github/workflows/site.yml",
    ".github/workflows/verify.yml",
    # Local git hooks (core.hooksPath=.githooks): executed on every
    # contributor's machine at commit and push time, like the workflows are
    # executed on runners. A change to them is a reviewable manifest diff.
    ".githooks/pre-commit",
    ".githooks/pre-push",
    # Environment definition and the optional C++ accelerator build inputs.
    "Makefile",
    "pyproject.toml",
    "uv.lock",
    "verify/setup_gf2_fast.py",
    "verify/gf2_fast.cpp",
    # Local data/module dependencies outside verify/.
    "decode/distance.py",
    "schema/cert.schema.json",
    "schema/code.schema.json",
    "site/build.py",
    "site/site_assets.py",
    "site/site_board.py",
    "site/site_charts.py",
    "site/site_detail.py",
    "site/site_fonts.py",
    "site/site_og_image.py",
    "site/site_pages.py",
    "site/site_refs.py",
    "site/site_render.py",
    "site/site_rules.py",
    # Outputs and helpers executed by workflows holding write tokens or secrets.
    "cli/diagnose_pr_failure.py",
    "research/arxiv_watch.py",
    "research/literature/watch_report.py",
    "research/certs/certification_queue.py",
    "research/certs/trivial_bound.py",
    "research/certs/certify_sweep.py",
    "research/certs/qedist_certify.py",
    "research/certs/qedist_stabilizer_certify.py",
    "research/certs/routed_certify.py",
    "research/certs/tropidist_certify.py",
    "research/audits/erasure_board.py",
    "research/audits/recapture.py",
    "research/local2d/layout_sweep.py",
    "research/local2d/fold_layout.py",
    "research/local2d/hinge_anneal.py",
    "research/local2d/torus_grid.py",
    "research/local2d/tri_hinge_anneal.py",
    "research/derive_provenance.py",
    # The research/kit modules those scripts import (erasure_board.py and
    # qedist_certify.py). site.yml's multisize table, which replays kit
    # constructors, is computed in a read-only job and committed by a job that
    # runs no repository code, so the rest of research/kit stays outside the
    # closure and outside the critical set.
    "research/kit/erasure.py",
    "research/kit/qedist.py",
    # CI and autoresearch entrypoints plus their in-tree Python dependencies.
    "verify/attribution.py",
    "verify/board_frontier_audit.py",
    "verify/build_receipt.py",
    "verify/check_authorship.py",
    "verify/check_certs.py",
    "verify/check_codes_format.py",
    "verify/check_derived.py",
    "verify/check_claimed_distance.py",
    "verify/check_frontier.py",
    "verify/check_notes.py",
    "verify/check_pr_duplicates.py",
    "verify/check_prose.py",
    "verify/check_size_budget.py",
    "verify/check_submission_scope.py",
    "verify/check_tree_consistency.py",
    "verify/check_validator_integrity.py",
    "verify/ci_deep_needed.py",
    "verify/ci_detect_changes.sh",
    "verify/ci_main_covered.sh",
    "verify/ci_weekly_report.sh",
    "verify/ci_gate_budget.py",
    "verify/ci_replays_needed.py",
    "verify/ci_replay_report.sh",
    "verify/circuit_tools.py",
    "verify/circuit_verify.py",
    "verify/deep_sisyphus.py",
    "verify/family_rules.py",
    "verify/formal_repos.py",
    "verify/fixtures/72-6-6.json",
    "verify/gate_changed.py",
    "verify/gf2.py",
    "verify/heuristic_distance.py",
    "verify/ler_receipts.py",
    "verify/ler_replicate.py",
    "verify/ler_sweep.py",
    "verify/ler_tools.py",
    "verify/ler_tracking_issue.py",
    "verify/ler_verify.py",
    "verify/pr_diagnosis_comment.py",
    "verify/qldpc_verify.py",
    "verify/recapture.py",
    "verify/replay_coverage.py",
    "verify/replay_formal.py",
    "verify/replay_proofs.py",
    "verify/refutation_cache.py",
    "verify/refute_board.py",
    "verify/refute_tracking_issue.py",
    "verify/sat_certify.py",
    "verify/schedule_watch.py",
    "verify/search_reach.py",
    "verify/sisyphus_propose.py",
    "verify/transversal_gates.py",
    "verify/validate_candidate.py",
    "verify/validation_gate.py",
    "verify/verify_all.py",
)

# verify_all.py deliberately validates every JSON fixture in this directory. The
# current fixture is explicit above so deleting it fails closed; discovery here also
# makes a newly added fixture require a manifest update automatically.
TRUSTED_FIXTURES = "verify/fixtures/*.json"
# The validation gate's golden verdicts (issue #4030): the expected outputs a
# changed verifier must reproduce. Pinned so that re-recording them is a
# deliberate, reviewable change like any other change to the closure.
TRUSTED_GOLDEN = "verify/fixtures/validation_gate/golden/*.json"


def trusted_files(root=_ROOT):
    files = list(TRUSTED)
    for pattern in (TRUSTED_FIXTURES, TRUSTED_GOLDEN):
        for path in sorted(glob.glob(os.path.join(root, pattern))):
            relative = os.path.relpath(path, root).replace(os.sep, "/")
            if relative not in files:
                files.append(relative)
    return tuple(files)


def run_validation_gate():
    """Run verify/validation_gate.py on this tree; 0 iff every part passes."""
    sys.path.insert(0, _HERE)
    import validation_gate

    return validation_gate.main(["--quiet"])


def _manifest_path(root):
    return os.path.join(root, "verify", "validator_manifest.json")


def _sha256(root, filename):
    with open(os.path.join(root, filename), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def current_hashes(root=_ROOT):
    return {fn: _sha256(root, fn) for fn in trusted_files(root) if os.path.isfile(os.path.join(root, fn))}


def update(root=_ROOT, gate=run_validation_gate):
    # A re-pin says the changed verifier is the one to trust from now on, so
    # the validation gate (solved cases, broken artifacts with their expected
    # diagnoses, published reproductions; issue #4030) has to pass first. It
    # runs against this checkout, so it is skipped for another --root.
    if root == _ROOT and gate is not None:
        if gate() != 0:
            print(
                "FAIL: the validation gate did not pass; not re-pinning. Fix the verifier, or, "
                "if a verdict changed by design, re-record it with "
                "`python verify/validation_gate.py --update-golden` and review that diff."
            )
            return 1
    expected = trusted_files(root)
    hashes = current_hashes(root)
    missing = [fn for fn in expected if fn not in hashes]
    if missing:
        print("FAIL: cannot re-pin an incomplete trusted validation closure:")
        for fn in missing:
            print(f"  - {fn}: missing from tree")
        return 1
    manifest = {
        "_comment": (
            "Pinned SHA-256 of the repo-local production validation and "
            "policy-gate execution closure. "
            "CI (check_validator_integrity.py) fails if any of these files "
            "drifts from this pin. Re-pin deliberately with "
            "`python verify/check_validator_integrity.py --update` and get "
            "the diff reviewed."
        ),
        "files": hashes,
    }
    manifest_path = _manifest_path(root)
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    print(f"re-pinned {len(expected)} files -> {os.path.relpath(manifest_path, root)}")
    return 0


def check(root=_ROOT):
    manifest_path = _manifest_path(root)
    if not os.path.exists(manifest_path):
        print(f"FAIL: no manifest at {manifest_path}; run --update to create it")
        return 1
    try:
        with open(manifest_path) as f:
            pinned = json.load(f).get("files", {})
    except (OSError, ValueError) as e:
        print(f"FAIL: could not read integrity manifest: {e}")
        return 1
    if not isinstance(pinned, dict):
        print("FAIL: integrity manifest 'files' must be an object")
        return 1
    cur = current_hashes(root)
    expected = trusted_files(root)
    # Checking another tree (--root) means this checker's trusted list is the
    # base branch's and the manifest is the other tree's. A change that grows
    # or shrinks the list re-pins in its own tree, which this list cannot see
    # yet, so the two may differ by exactly that change: a file the other tree
    # pins at its present hash, or a file it neither carries nor pins. Every
    # other mismatch still fails, and the manifest diff is what review reads.
    foreign = os.path.abspath(root) != os.path.abspath(_ROOT)
    drift, notes = [], []
    for fn in expected:
        if fn not in cur:
            if foreign and fn not in pinned:
                notes.append(f"{fn}: removed from the trusted list by this change")
            else:
                drift.append(f"{fn}: missing from tree")
        elif fn not in pinned:
            drift.append(f"{fn}: not pinned (new trusted file)")
        elif pinned[fn] != cur[fn]:
            drift.append(f"{fn}: changed (pinned {pinned[fn][:12]}..., now {cur[fn][:12]}...)")
    stale = [fn for fn in pinned if fn not in expected]
    for fn in stale:
        path = os.path.join(root, fn)
        if foreign and os.path.isfile(path) and _sha256(root, fn) == pinned[fn]:
            notes.append(f"{fn}: added to the trusted list by this change")
        else:
            drift.append(f"{fn}: pinned but no longer in the trusted list")
    for n in notes:
        print(f"note: {n}")
    if drift:
        print("FAIL: the trusted validation stack drifted from its pin:")
        for d in drift:
            print(f"  - {d}")
        print(
            "\nIf this change is intended, re-pin with "
            "`python verify/check_validator_integrity.py --update` and have the "
            "manifest diff reviewed (these files gate what the board accepts)."
        )
        return 1
    print(f"ok: trusted validation stack matches the pin ({len(expected)} files)")
    return 0


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=_ROOT, help="repository tree to check (default: this checkout)")
    ap.add_argument("--update", action="store_true", help="replace the manifest with hashes from the selected tree")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root)
    return update(root) if args.update else check(root)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
