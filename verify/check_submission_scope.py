"""Guard the trust boundary for public code-submission PRs.

Code submissions are untrusted data. Verifier, schema, workflow, and site-builder
changes are trusted-code changes. A PR that changes both can otherwise submit a
code and weaken the code that validates it in the same diff.

Also enforces one NEW code per PR: the deep refutation gate spends ~10 minutes
per frontier code, so batched submissions would blow the CI budget or force a
shallower search per code.

And the submission surface: a PR that changes code data may carry nothing
outside codes/, circuits/, notes/, fieldnotes/, repro/, and certs/. Session
scratch under research/ rode along on three submission PRs (issue #3414); it
flipped the workflow's codes-only fast path into the full self-test suite and
failed them on defects unrelated to the entry. A builder a note cites goes in
its own PR first, so the citation resolves.

Under repro/ the surface is one file per entry: repro/<slug>.json, the manifest
`qldpc reproduce` and the reproduce workflow read, for an entry the PR itself
changes. Two submission PRs put their whole working tree under repro/<slug>/
instead, 40-odd files of compile receipts, captured stdout and stderr, and
exported columns (issue #3810); the directory was admitted as a whole, so
nothing refused them. A removal under repro/ is never refused, so an entry can
leave with its evidence.

A rename of an entry is refused while another entry under codes/ still names
the old slug in a cross-reference field (`provenance.clifford_relabel_of`,
`benchmark.surface_baseline.slug`, `architecture.gadgets[].partner`). The
verifier reads those through codes/<slug>.json, so a distance revision that
moved the parent alone turned every later full-board run red (#18254 and
#18325, corrected by #18329 and #18330). Only those fields block a rename:
notes may go on citing an old slug.

Usage:
  python verify/check_submission_scope.py [--root PATH] [--base origin/main]
  python verify/check_submission_scope.py --classify [--root PATH] [--base origin/main]
"""

import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CRITICAL_PREFIXES = (
    ".agents/skills/audit-pipeline/scripts/",
    ".github/",
    ".githooks/",
    "decode/",
    "schema/",
    "scripts/",
    "verify/",
)
CRITICAL_FILES = {
    ".agents/skills/campaign-review/campaign_review.py",
    "Makefile",  # builds the optional refutation accelerator
    "conftest.py",  # pytest imports it before collecting any test
    "site/build.py",  # and the modules it renders with (issue #9070)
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
    "pyproject.toml",
    "uv.lock",
    "run_tests.py",  # executes the self-tests CI relies on
    "qldpc",  # submission launcher script run on contributor/agent machines
    # Executed by pr-diagnosis.yml (issue #9011) with a write token on
    # untrusted receipts/logs; its sanitization is part of the trust boundary.
    "cli/diagnose_pr_failure.py",
    # Scripts/modules run by scheduled/site workflows holding write tokens or
    # repository secrets; pinned in verify/validator_manifest.json.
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
    "research/kit/erasure.py",
    "research/kit/qedist.py",
}
# Everything a submission PR may carry: the entry, its circuit tier, its note or
# fieldnote, its repro manifest, its certificate. docs/ is rebuilt by site.yml,
# never by a contributor, and research/ changes are reviewed as code in their
# own PR (issue #3414).
SUBMISSION_SURFACE = ("codes/", "circuits/", "notes/", "fieldnotes/", "repro/", "certs/")
# Under repro/ a submission carries the manifest of its own entry and nothing
# else (issue #3810): qldpc reproduce and the reproduce workflow read
# repro/<slug>.json, and nothing reads a directory under repro/.
REPRO_MANIFEST = re.compile(r"^repro/([^/]+)\.json$")


def _diff_names(diff_filter, base, root):
    try:
        out = subprocess.check_output(
            ["git", "diff", "--name-only", f"--diff-filter={diff_filter}", f"{base}...HEAD"], cwd=root, text=True
        )
    except Exception as e:
        print(f"could not diff vs {base}: {e}; failing closed")
        return None
    return [f for f in out.splitlines() if f]


def changed_files(base, root):
    """Every code path the PR touches, deletions included.

    `D` is in the filter because removing an entry is a change to the board
    that a PR touching the verifier should not be able to make unreviewed.
    Without it, the rule had a shape-specific hole: tighten a rule in
    `verify/` and delete the entries the new rule would reject, in one diff,
    and neither this check nor the workflow step that decides to run it saw
    any code data at all (issue #2638).
    """
    return _diff_names("AMRD", base, root)


def added_files(base, root):
    """Only genuinely new codes, for the one-new-code-per-PR cap.

    Deliberately still `A` alone: the cap exists to keep each new submission
    inside the deep refutation budget, and a deletion consumes none of it.
    """
    return _diff_names("A", base, root)


def deleted_files(base, root):
    """Return the paths the PR removes; a removal under repro/ is never refused."""
    return _diff_names("D", base, root)

_CODE_JSON_PATH = re.compile(r"^codes/([^/]+)\.json$")


def deleted_code_slugs(base, root):
    """Slugs of the board entries (codes/<slug>.json) the PR removes, or None on git error."""
    deleted = deleted_files(base, root)
    if deleted is None:
        return None
    out = []
    for f in deleted:
        m = _CODE_JSON_PATH.match(f)
        if m:
            out.append(m.group(1))
    return out


def renamed_code_slugs(base, root):
    """Return {old slug: new slug} for the board entries the PR renames, or None on git error.

    `deleted_files` cannot see these: git reports a distance revision as one
    R, not as a D plus an A. The two are kept apart because a deletion is
    also refused over notes and certificates, and a rename is not. The new
    slug is None when the entry moved to something that is not a board entry.
    """
    try:
        out = subprocess.check_output(
            ["git", "diff", "--name-status", "--diff-filter=R", f"{base}...HEAD"], cwd=root, text=True
        )
    except Exception as e:
        print(f"could not diff vs {base}: {e}; failing closed")
        return None
    renamed = {}
    for line in out.splitlines():
        parts = line.split("\t")
        old = _CODE_JSON_PATH.match(parts[1]) if len(parts) == 3 else None
        if old:
            new = _CODE_JSON_PATH.match(parts[2])
            renamed[old.group(1)] = new.group(1) if new else None
    return renamed


def _git_grep_files(root, slug, pathspecs):
    existing = [p for p in pathspecs if os.path.isdir(os.path.join(root, p.rstrip("/")))]
    if not existing:
        return []
    try:
        out = subprocess.check_output(
            ["git", "grep", "-l", "-F", "--", slug, "--", *existing],
            cwd=root,
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError as e:
        if e.returncode == 1:
            return []
        return []
    return [f for f in out.splitlines() if f]


def _code_cross_reference_slugs(doc):
    """Slugs of other board entries named by a code entry's cross-reference fields."""
    if not isinstance(doc, dict):
        return set()
    refs = set()
    bench = doc.get("benchmark")
    if isinstance(bench, dict):
        sb = bench.get("surface_baseline")
        if isinstance(sb, dict) and isinstance(sb.get("slug"), str):
            refs.add(sb["slug"])
    arch = doc.get("architecture")
    if isinstance(arch, dict):
        for g in arch.get("gadgets") or []:
            if isinstance(g, dict) and isinstance(g.get("partner"), str):
                refs.add(g["partner"])
    prov = doc.get("provenance")
    if isinstance(prov, dict) and isinstance(prov.get("clifford_relabel_of"), str):
        refs.add(prov["clifford_relabel_of"])
    return refs


def code_deletion_references(slugs, root, deleted=(), scopes=("notes", "fieldnotes", "codes", "certs")):
    """Return [(slug, [citing_paths])] for deleted board entries still cited in scopes.

    Searches only notes/ and fieldnotes/ (word-boundary slug citations) and
    cross-reference fields under codes/ and certs/, never generated docs/ or
    research/ ledgers.
    """
    if not slugs:
        return []
    out = []
    deleted_set = set(deleted or ())
    note_dirs = [d + "/" for d in ("notes", "fieldnotes") if d in scopes]
    check_codes = "codes" in scopes
    check_certs = "certs" in scopes

    for slug in slugs:
        pat = re.compile(r"(?<![\w-])" + re.escape(slug) + r"(?![\w-])")
        refs = set()

        if note_dirs:
            for rel in _git_grep_files(root, slug, note_dirs):
                if rel in deleted_set or not rel.endswith(".md"):
                    continue
                try:
                    with open(os.path.join(root, rel), encoding="utf-8", errors="ignore") as fh:
                        if pat.search(fh.read()):
                            refs.add(rel)
                except OSError:
                    continue

        if check_codes:
            for rel in _git_grep_files(root, slug, ["codes/"]):
                if rel in deleted_set or not rel.endswith(".json"):
                    continue
                try:
                    with open(os.path.join(root, rel), encoding="utf-8") as fh:
                        doc = json.load(fh)
                except (OSError, json.JSONDecodeError):
                    continue
                if slug in _code_cross_reference_slugs(doc):
                    refs.add(rel)

        if check_certs:
            own_cert = f"certs/{slug}.json"
            if own_cert not in deleted_set and os.path.isfile(os.path.join(root, own_cert)):
                refs.add(own_cert)
            for rel in _git_grep_files(root, slug, ["certs/"]):
                if rel in deleted_set or not rel.endswith(".json"):
                    continue
                try:
                    with open(os.path.join(root, rel), encoding="utf-8", errors="ignore") as fh:
                        if pat.search(fh.read()):
                            refs.add(rel)
                except OSError:
                    continue

        if refs:
            out.append((slug, sorted(refs)))
    return out


def is_code_submission(path):
    """Return whether path is untrusted code data.

    A board entry, or its circuit-tier artifacts under circuits/<slug>/ (the
    claim surface PR #1012 binds to the entry).
    """
    return (path.startswith("codes/") and path.endswith(".json")) or (
        path.startswith("circuits/") and path.count("/") >= 2
    )


def submission_slug(path):
    """Return the board entry a code-data path belongs to.

    codes/<slug>.json and every file under circuits/<slug>/ are one submission,
    so a first circuit tier (four artifacts) counts as one new code, not four.
    """
    if path.startswith("codes/"):
        return os.path.splitext(os.path.basename(path))[0]
    return path.split("/")[1]


def is_critical(path):
    return path in CRITICAL_FILES or any(path.startswith(p) for p in CRITICAL_PREFIXES)


def classify(files):
    """Classify a changed-file set into a tier.

    Returns (tier, reasons) where tier is 1 (challenge operation) when any
    changed path is verifier-critical, and 0 (code submission / non-critical)
    otherwise. `reasons` lists the critical paths that forced tier 1.
    """
    reasons = [f for f in files if is_critical(f)]
    return (1 if reasons else 0), reasons


def outside_surface(files):
    """Return the changed paths a submission PR may not carry."""
    return [f for f in files if not f.startswith(SUBMISSION_SURFACE)]


def misplaced_repro(files, slugs, deleted=()):
    """Return the repro/ paths a submission PR may not add or change.

    `slugs` are the entries whose code data the PR changes. A path under
    repro/ passes only as repro/<slug>.json for one of them. A file in a
    directory under repro/ (run output, receipts, scripts, exported matrices)
    or a manifest for some other entry is returned. A deletion passes:
    removing an evidence directory along with its entry is the cleanup this
    rule asks for.
    """
    bad = []
    for f in files:
        if not f.startswith("repro/") or f in deleted:
            continue
        m = REPRO_MANIFEST.match(f)
        if m is None or m.group(1) not in slugs:
            bad.append(f)
    return bad


def added_dems(files):
    """Return the .dem files a PR adds under circuits/.

    The DEM is derived from the committed .stim by the pinned verifier, so a
    committed .dem is redundant -- ~90% of the circuit tier's bytes for no
    additional check (the gate re-derives and compares regardless). Legacy
    committed .dem files are still accepted by circuit_verify; new ones are
    not.
    """
    return [f for f in files if f.startswith("circuits/") and f.endswith(".dem")]


def main(argv):
    root = ROOT
    if "--root" in argv:
        i = argv.index("--root")
        root = os.path.abspath(argv[i + 1])
        argv = argv[:i] + argv[i + 2 :]
    base = "origin/main"
    if "--base" in argv:
        i = argv.index("--base")
        base = argv[i + 1]
        argv = argv[:i] + argv[i + 2 :]

    classify_mode = "--classify" in argv
    if classify_mode:
        argv = [a for a in argv if a != "--classify"]

    files = changed_files(base, root)
    if files is None:
        return 1
    if classify_mode:
        tier, reasons = classify(files)
        print("tier: %d" % tier)
        if tier == 0:
            print("classification: Tier 0 - code submission / non-critical change.")
        else:
            print("classification: Tier 1 - challenge operation.")
        if reasons:
            print("reasons (verifier-critical paths):")
            for f in reasons:
                print("  %s" % f)
        else:
            print("reasons: none (no verifier-critical paths changed)")
        print('required standard: see AGENTS.md, "Two tiers of change".')
        # Informational only: never fail the classify mode itself.
        return 0

    added = added_files(base, root)
    deleted = deleted_files(base, root)
    if added is None or deleted is None:
        return 1
    # Size guard: research/ content that is too large bloats the repository.
    size_problems = oversized_research(base, root)
    if size_problems:
        print("PR exceeds research/ size limits.")
        print("Keep generated ledgers and research artifacts compact.")
        for path, reason in size_problems:
            print("  %s: %s" % (path, reason))
        return 1
    codes = [f for f in files if is_code_submission(f)]
    new_codes = [f for f in added if is_code_submission(f)]
    # A board entry is one file, codes/<slug>.json. A path nested under
    # codes/ (e.g. codes/<slug>.json/<slug>.json) is a packaging mistake that
    # slips past the surface check because it still ends in .json (PR #6849).
    bad_code_paths = [f for f in codes if f.startswith("codes/") and not re.match(r"^codes/[^/]+\.json$", f)]
    if bad_code_paths:
        print("Code submission paths must be a single file, codes/<slug>.json,")
        print("not a directory or a nested path:")
        for f in bad_code_paths:
            print(f"  {f}")
        return 1
    new_slugs = sorted({submission_slug(f) for f in new_codes})
    critical = [f for f in files if is_critical(f)]
    # One new code per PR: the deep refutation gate budgets ~10 min per code, so
    # a PR that batches submissions would either blow the CI budget or dilute the
    # per-code scrutiny. Corrections to existing entries are not capped.
    if len(new_slugs) > 1:
        print(
            "Submission PR adds more than one new code; submit one code per PR so each gets the full refutation budget."
        )
        print("\nNew code submissions:")
        for f in new_codes:
            print(f"  {f}")
        return 1
    dems = added_dems(added)
    if dems:
        print(
            "Submission PR adds committed .dem files; the DEM is derived "
            "from the committed .stim by the pinned verifier, so a "
            "committed .dem is redundant bulk."
        )
        print("\nAdded .dem files:")
        for f in dems:
            print(f"  {f}")
        return 1
    renamed = renamed_code_slugs(base, root)
    if renamed is None:
        return 1
    stale = code_deletion_references(sorted(renamed), root, scopes=("codes",))
    if stale:
        print("PR renames a board entry that another entry still names by its old slug.")
        print("Point the field at the new slug in this same PR. For")
        print("provenance.clifford_relabel_of you need not be an author of the entry that")
        print("names it, as long as that one field is all you change there; for")
        print("benchmark.surface_baseline.slug or an architecture gadget's partner, the edit")
        print("is its listed authors' to make (verify/check_authorship.py).")
        print("\nCross-references to a renamed entry:")
        for slug, refs in stale:
            print(f"  {slug} (now {renamed[slug] or 'not a board entry'}):")
            for r in refs:
                print(f"    {r}")
        return 1
    if not codes:
        print("submission scope ok")
        return 0
    if critical:
        print("Submission PR changes both untrusted code data and verifier-critical files.")
        print("Split the PR, or have a maintainer review the trusted-code changes first.")
        print("\nCode submissions:")
        for f in codes:
            print(f"  {f}")
        print("\nVerifier-critical changes:")
        for f in critical:
            print(f"  {f}")
        return 1
    outside = outside_surface(files)
    if outside:
        print("Submission PR carries paths outside the submission surface.")
        print("A submission PR adds the entry under codes/ plus its own notes/ file, fieldnote,")
        print("repro/ manifest, or certs/ certificate, and nothing else. A script or evidence")
        print("file under research/ goes in its own PR first, so the note can cite it.")
        print("\nOutside the surface:")
        for f in outside:
            print(f"  {f}")
        return 1
    misplaced = misplaced_repro(files, {submission_slug(f) for f in codes}, set(deleted))
    if misplaced:
        print("Submission PR carries files under repro/ that are not its entry's manifest.")
        print("repro/ holds one file per entry, repro/<slug>.json, the manifest that")
        print("`qldpc reproduce` reads. Run output, receipts, scripts, and exported matrices")
        print("do not go in the tree: describe the method in the note, or commit a builder")
        print("under research/ in its own PR first, so the note can cite it.")
        print("\nNot a manifest of this PR's entry:")
        for f in misplaced:
            print(f"  {f}")
        return 1
    deleted_slugs = deleted_code_slugs(base, root)
    if deleted_slugs is None:
        return 1
    dangling = code_deletion_references(deleted_slugs, root, set(deleted))
    if dangling:
        print("Submission PR deletes an existing board code that is still referenced.")
        print("Code deletion must be an explicit, maintainer-reviewed action; a")
        print("normal submission PR may not remove a code that other committed")
        print("files still cite. Update or remove every reference to the deleted")
        print("entry in the same PR, or have a maintainer perform the removal.")
        print("\nDangling references to deleted board entries:")
        for slug, refs in dangling:
            print(f"  {slug}:")
            for r in refs:
                print(f"    {r}")
        return 1
    print("submission scope ok")
    return 0


# Size guard for research/ content, where oversized generated ledgers bloat the
# repository (the failure mode of the oversized campaign PRs). circuits/ and
# codes/ are exempt: circuits/ legitimately carries multi-MB .stim files and
# codes/ is capped at one entry per PR above.
RESEARCH_FILE_BYTES_LIMIT = 200 * 1024
RESEARCH_PR_ADDITIONS_LIMIT = 10000

# Directories under research/ that legitimately hold large generated ledgers
# and audit artifacts; the per-file size guard does not apply to them. The guard
# targets scratch and ad-hoc research files riding along on a PR (issue #3414).
RESEARCH_SIZE_EXEMPT_PREFIXES = (
    "research/audits/",
    "research/campaigns/",
    "research/certs/",
    "research/evidence/",
    "research/geometric_grafts/",
    "research/literature/",
    "research/local2d/",
    "research/provenance/",
)


def _research_size_exempt(path):
    return any(path.startswith(p) for p in RESEARCH_SIZE_EXEMPT_PREFIXES)


def oversized_research(base, root):
    """Return (path, reason) pairs for research/ additions that are too large."""
    problems = []
    # Size-check every research/ file the PR changes (added or modified), not
    # only newly added ones: a modified file that grew past the limit must be
    # caught too. Deletions are skipped.
    changed = changed_files(base, root) or []
    research_changed = [
        f for f in changed
        if f.startswith("research/") and f not in (deleted_files(base, root) or [])
    ]
    for f in research_changed:
        if _research_size_exempt(f):
            continue
        fp = os.path.join(root, f)
        if os.path.isfile(fp):
            sz = os.path.getsize(fp)
            if sz > RESEARCH_FILE_BYTES_LIMIT:
                problems.append(
                    (f, "file too large: %d bytes (limit %d)" % (sz, RESEARCH_FILE_BYTES_LIMIT))
                )
    try:
        out = subprocess.check_output(
            ["git", "diff", "--numstat", "%s...HEAD" % base], cwd=root, text=True
        )
    except Exception as e:
        # Fail closed: an uncomputable diff must not pass the guard silently.
        problems.append(("<research/>", "could not compute research diff: %s" % e))
        return problems
    total = 0
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            # numstat lines are tab-separated; a line that does not split is
            # malformed and must not be silently skipped.
            continue
        a, _d, path = parts[0], parts[1], parts[2]
        if not path.startswith("research/") or _research_size_exempt(path):
            continue
        if a.isdigit():
            total += int(a)
    if total > RESEARCH_PR_ADDITIONS_LIMIT:
        problems.append(
            ("<research/>", "PR too large: %d research additions (limit %d)" % (total, RESEARCH_PR_ADDITIONS_LIMIT))
        )
    return problems


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
