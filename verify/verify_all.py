"""Verify every submission under codes/ and the verify/fixtures/ test inputs, and flag possible
duplicates by permutation-invariant signature. Used by CI. Exit 0 only if all
pass and no two codes/ entries share a signature.

This runs the cheap structural checks (schema, n/k/CSS/weight, witness validity,
duplicates) on every entry, plus the circuit-tier fast path (circuit_verify:
determinism, noise recipe, code binding, DEM + d_circ witness -- all
deterministic and cheap) on entries declaring one. Distance refutation is NOT
run here -- it is the per-submission job of gate_changed.py (changed files) and
the weekly job of refute_board.py (whole board, random seed).

The structural reports come from qldpc_verify.board_reports, the same pass
validate_candidate, site/build.py, and board_frontier_audit read (issue
#2613). There used to be a second copy of that pass here, a bare verify() per
entry, so the research gate's notion of a duplicate and CI's notion of a pass
could drift without any test noticing. Now one implementation produces the
report and this file only layers the circuit and measured-rate tiers on top
and accumulates the fingerprint and signature collisions. The pass is still
paid in full by this sweep in CI: no run there starts from a memo another
run wrote, and the collision detection below is inherently a scan of the
submitted tree, which is the untrusted input. The memo only spares a process
that comes after one which has already verified these bytes.

The one expensive thing here is the measured-rate tier: a circuit.ler claim is
re-measured by a sampled replica (ler_verify), ~2 x 120 s per entry at the wall
budget, and on a hosted runner the handful of entries carrying one took ~13 of
the PR job's minutes -- for claims nothing in the PR had touched. With
--ler-base REF the replica runs only for entries whose codes/<slug>.json or
circuits/<slug>/ changed since REF (the same diff principle gate_changed prices
by). PR runs pass the base branch; a push to main passes the last commit a
successful run on main covered, so the run re-measures what changed since then
and nothing else (issues #2614, #14052; it once re-measured every claim on the
board, about 21 CPU-hours per merge). A diff that cannot be computed falls back
to re-measuring everything.

Two things make the skip safe, and one is a cost. Safe: an unchanged claim
can only go stale through the verifier stack (a stim bump in uv.lock, a
ler_tools edit), and check_submission_scope.py keeps such a change out of a
PR that also carries code data. And the claims are re-derived weekly
whatever changed, by two runs. verify.yml's scheduled run re-measures every
claim in its ler-sweep job and fails when one does not replicate; it counts
only when it finishes, and from 2026-11-09 to 2026-12-21, when the claims were
measured in this file one after another, it never did.
ler-weekly.yml replicates every point of a claim with a longer budget and
three seeds, stalest entries first inside a five-hour budget, which on
2026-11-09 was the whole board in about two hours; it commits receipts and
keeps a tracking issue, and fails no check. So a measured rate is normally
re-derived within a week, and that is a property of those two runs finishing,
not of this file. Cost: an entry nobody touches is re-measured weekly rather
than on every merge, and a failing scheduled run reverts nothing on its own;
it is a signal to a maintainer, not a gate.

A run whose diff touches that stack used to re-measure every claim before the
merge, on the pull request and again on the push that merged it. That is the
board's whole measured-rate tier: 26 entries and 55 to 65 minutes on a hosted
runner on 2026-11-12, beside an hour of self-tests, in a job capped at 130
minutes. Three of the five such runs that week were cancelled at the cap, and
none of them had found a failure (issue #5578). With --ler-sample K such a
run re-measures K claims, chosen by --ler-seed, and whatever --ler-base
selects. The sample is a smoke test of the measurement path, not a
re-derivation of the board. A stack change that breaks the path for every
claim, or for most of them, fails on the sample. One that moves the rate of
a few claims usually does not: with 3 of 26 drawn, a change that affects one
claim leaves it undrawn 88 times in 100, and one that affects five leaves all
five undrawn about half the time. Those are found by the weekly runs, up to a
week later, where they used to be found before the merge. That is what this
flag gives up, and it leans on the weekly runs finishing. The full re-measure
of every claim stays one manual dispatch of verify.yml away, for a change
that warrants it (a stim bump). A diff that cannot be computed still
re-measures everything: the sample never narrows a fallback.

--ler-elsewhere measures no claim here, for the runs that must measure every
one of them: 138 claims at about 200 s each did not fit beside this sweep on
2026-12-14, nor would they fit any one job for long. verify.yml's ler-sweep
job measures them in the same run, in shards (ler_sweep.py), and its summary
fails the run unless each claim on the board was measured once. The flag is
only sound beside that job, so no other run may pass it.

The circuit tier is cheap per entry and not cheap in total. On the hosted
runner on 2026-11-10 it took 44.5 minutes of a 48-minute run, 718 entries at
about 4 s each, against 3.4 minutes for the structural pass over all 3,160
entries; with a gate that may use 90 minutes, a pull request that added one
code no longer fit the verify job's 130-minute cap. A week before that 223
entries carried a circuit, so a sweep that re-runs every one of them grows
with the board, and no cap outlasts that. Two flags make the tier cost what a
run changed instead. Neither loses a verdict: circuit_verify is deterministic
and reads the entry, its circuits/<slug>/ directory and the verifier, so on
the same bytes under the same verifier it can only repeat itself. A sampled
rate at least gains statistics from a re-run; this gains nothing.

--circuit-base REF is for pull requests. The tier runs only for entries whose
codes/<slug>.json or circuits/<slug>/ changed since REF, the diff --ler-base
uses, and only while the verifier is the one REF was checked with. That
second condition is checked here rather than left to the caller.
--shard I/K is the compatibility sweep's mode (issue #7252). A pull request
that changes the verifier closure has every entry on the board verified
under the new verifier, which is a compatibility check rather than a safety
check (every entry already passes, so it can only fail where the new rule
rejects an existing entry) and grows with the board. verify.yml runs it as K
parallel jobs: shard I verifies entries I, I+K, I+2K, ... of the board in path
order in full (structure, circuit tier, and whatever --ler-base and
--ler-sample select among them) and scans the rest by their identity keys,
so the K shards together verify every entry once and each one's duplicate
scan still reads the whole tree. The flag is not combined with --board-base
(both decide what is verified in full) or --circuit-record (one shard would
write a part of main's record).

CIRCUIT_STACK below lists every module this file can import, the schema, the
accelerator sources, the dependency pins and the workflow that runs all of
it, and if any of them differs from REF the flag is void and every circuit
is checked. So a pull request that edits the verifier is still run against
every entry before it merges, and one that edits a test, the site or
research/ is not made to repeat the base branch's run. verify.yml used to make this call and could only make it
coarsely: it passed the flag on a data-only pull request and withheld it from
every other. Of the 88 others among the last 1,500 commits on main, counted
on 2026-11-11, 79 had left the stack alone and paid for the whole tier.

--circuit-record PATH is for runs on main, which have no base to lean on:
they are the base. The record maps a slug to a digest of the verifier stack
(the CIRCUIT_STACK bytes and the stim, numpy and Python versions), the
entry's bytes, and every file under its circuits/ directory. An entry whose
digest is in the record passed this tier on these bytes under this verifier
and is not re-run; every other entry is run, and recorded if it passes. Only
a pass is stored, so a failure is re-run every time, and a changed entry, a
new entry, or any edit to the stack falls out of the record by construction.
That is stricter than a diff against an earlier head of main would be.
verify.yml keeps one pending run per branch, so a burst of merges leaves
heads of main that no run checked, and a diff has to reach back past them.
The record does not ask which run saw an entry, only whether one did.

The record is a trusted input, so it is confined to main. verify.yml keeps
it in the Actions cache, restores it only on a push to main, saves it only
from a run on main, and passes this flag on no pull request; GitHub scopes a
cache to the ref that wrote it, so a pull request can neither write the
record main reads nor be answered from one. The weekly scheduled run does
not restore it. It checks every circuit and writes the record afresh, so no
line of it is more than a week from a check made from scratch. A record that
is missing, unreadable, or made under another stack is an empty one: the
failure mode costs time, never coverage. The file is rewritten as the run
goes, so a run that stops early leaves what it had earned on disk.

Those two flags leave the runs that must check every circuit: a pull request
that edits the verifier, the first run on main after such a merge, and the
weekly one. They still grow with the board, so --circuit-jobs N spreads the
tier over N processes (0 means one per CPU). Each check reads one entry and
its own directory, shares nothing with another, and peaks near 330 MB on the
largest circuits on the board, so the verdicts are the serial ones and four
workers fit a hosted runner with room. On a laptop on 2026-11-11 four
workers checked 30 board entries in 43 s where one process took 143 s, with
the same output line for line, and the whole board, 735 circuits, in 21
minutes with the structural pass. The pool runs to completion before the
first entry is reported, so the measured-rate tier,
which samples against a wall-clock budget, never shares the CPUs with it. A
worker that raises or dies ends the run with an error: no verdict is ever
filled in for it. Without the flag nothing changes, and every check runs in
this process as before.

The structural pass and the collision scan are never skipped: they are the
part of this file that needs the whole board, and they are the cheap part.
"""

import argparse
import concurrent.futures
import glob
import hashlib
import importlib.metadata
import json
import multiprocessing
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from circuit_verify import verify_circuit
from gate_changed import changed_codes as changed_code_paths
from gate_changed import renamed_entry_docs
from ler_verify import summary_rate, verify_ler
from qldpc_verify import _board_entry, board_reports, file_size_error, identity_keys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _changed_slugs(base, code_root, fallback):
    """Return the slugs whose codes/<slug>.json or circuits/<slug>/ differ from `base`.

    None when the diff is unavailable, and None means "every entry": the
    failure mode must cost time, never coverage. `fallback` says what the
    caller then does, for the log.
    """
    changed = changed_code_paths(base, code_root)
    if changed is None:
        print(f"note: could not diff vs {base}; {fallback}")
        return None
    return {os.path.splitext(os.path.basename(p))[0] for p in changed}


def board_slugs_to_verify(base, code_root):
    """Return the entries --board-base verifies in full, or None for all."""
    return _changed_slugs(base, code_root, "verifying every entry")


def _identity_entry(path):
    """Identity keys of one unchanged entry, or None when it has to be verified in full.

    None for an oversize, unparseable or otherwise unreadable file: the
    failure mode costs a verification, never a collision scan.
    """
    try:
        if file_size_error(path):
            return None
        with open(path, "rb") as f:
            doc = json.loads(f.read())
        return identity_keys(doc)
    except Exception:  # noqa: BLE001 -- fail closed: verify it
        return None


def board_entries_since(base, code_root, codes_dir, jobs):
    """Return the sweep's entries for --board-base, or None when the flag is void.

    Full structural verification for the entries whose codes/<slug>.json or
    circuits/<slug>/ changed since ``base`` and for every entry whose bytes
    name one of those slugs (a benchmark baseline, an architecture partner,
    a declared relabeling parent: verify() reads such an entry's partner,
    so its verdict can move when the partner does). An entry the change
    renames with its code unchanged counts as on the board under its new name
    for the entries that name it (renamed_entry_docs): the verifier's checkout
    has only the old one. Every other entry keeps
    the base branch's verdict and contributes its identity keys, computed in
    ``jobs`` processes, so the duplicate scan still reads every byte of the
    tree. None when the diff cannot be computed, when the verifier stack
    differs from ``base`` (circuit_stack_changed, the same rule
    --circuit-base rests on: the skip is sound only while the verifier is
    the one that produced the base branch's verdicts), or when an unchanged
    entry's keys cannot be computed, in which case the caller runs the full
    pass. Entries carry ``base_verdict``: True for one whose structural
    verdict is the base branch's.
    """
    if circuit_stack_changed(base):
        print(f"note: the verifier stack differs from {base}, or could not be compared with it; verifying every entry")
        return None
    changed = board_slugs_to_verify(base, code_root)
    if changed is None:
        return None
    paths = sorted(glob.glob(os.path.join(codes_dir, "*.json")))
    raw = {}
    for path in paths:
        if file_size_error(path):
            raw[path] = None
            continue
        with open(path, "rb") as f:
            raw[path] = f.read()
    renamed = renamed_entry_docs(base, code_root)
    needles = [slug.encode() for slug in sorted(changed)]
    full, light = [], []
    for path in paths:
        slug = os.path.splitext(os.path.basename(path))[0]
        data = raw[path]
        if slug in changed or data is None or any(nd in data for nd in needles):
            full.append(path)
        else:
            light.append(path)
    workers = (os.cpu_count() or 1) if jobs == 0 else max(1, int(jobs))
    if workers > 1 and len(light) > 1:
        with concurrent.futures.ProcessPoolExecutor(max_workers=min(workers, len(light))) as pool:
            keys = list(pool.map(_identity_entry, light, chunksize=16))
    else:
        keys = [_identity_entry(path) for path in light]
    entries = {}
    for path, key in zip(light, keys):
        if key is None:
            full.append(path)
            continue
        try:
            doc = json.loads(raw[path])
        except ValueError:
            full.append(path)
            continue
        # report holds the identity keys and nothing else: no "ok", no
        # verdict. Every reader of entries skips a base_verdict entry before
        # it reads a verdict; the doc is kept for the readers that count claims.
        entries[path] = {
            "path": path,
            "slug": os.path.splitext(os.path.basename(path))[0],
            "doc": doc,
            "report": key,
            "size_error": None,
            "load_error": None,
            "base_verdict": True,
        }
    for path in full:
        entry = dict(_board_entry(path, raw[path], renamed))
        entry["base_verdict"] = False
        entries[path] = entry
    print(
        f"structural pass: {len(full)} entries verified ({len(changed)} changed since "
        f"{base}, the rest name one of them); {len(entries) - len(full)} unchanged entries "
        f"keep the base branch's verdict and were scanned for duplicates",
        flush=True,
    )
    return [entries[path] for path in paths]


def parse_shard(spec):
    """Return (i, k) for ``spec="I/K"``: shard I of K, with 0 <= I < K."""
    try:
        i, k = (int(x) for x in spec.split("/"))
    except ValueError:
        raise ValueError(f"bad shard {spec!r}: want I/K") from None
    if k < 1 or not 0 <= i < k:
        raise ValueError(f"bad shard {spec!r}: want 0 <= I < K")
    return i, k


def board_entries_sharded(codes_dir, shard, jobs):
    """Return the sweep's entries for ``--shard I/K``.

    The entries, in path order, are dealt round-robin: shard I verifies
    entries I, I+K, I+2K, ... in full, and the K shards together verify every
    entry exactly once. The other entries contribute their identity keys,
    computed in ``jobs`` processes, so each shard's duplicate scan still reads
    every byte of the tree and a collision between two shards' entries is
    reported by both. An entry whose keys cannot be computed (oversize,
    unparseable) is verified in full by every shard: the failure mode costs
    time, never coverage. Entries outside the shard carry ``other_shard``:
    True, and every reader skips them before it reads a verdict.
    """
    i, k = parse_shard(shard)
    paths = sorted(glob.glob(os.path.join(codes_dir, "*.json")))
    mine = set(paths[i::k])
    raw = {}
    for path in paths:
        if file_size_error(path):
            raw[path] = None
            continue
        with open(path, "rb") as f:
            raw[path] = f.read()
    full = [path for path in paths if path in mine or raw[path] is None]
    light = [path for path in paths if path not in mine and raw[path] is not None]
    workers = (os.cpu_count() or 1) if jobs == 0 else max(1, int(jobs))
    if workers > 1 and len(light) > 1:
        with concurrent.futures.ProcessPoolExecutor(max_workers=min(workers, len(light))) as pool:
            keys = list(pool.map(_identity_entry, light, chunksize=16))
    else:
        keys = [_identity_entry(path) for path in light]
    entries = {}
    for path, key in zip(light, keys):
        if key is None:
            full.append(path)
            continue
        try:
            doc = json.loads(raw[path])
        except ValueError:
            full.append(path)
            continue
        entries[path] = {
            "path": path,
            "slug": os.path.splitext(os.path.basename(path))[0],
            "doc": doc,
            "report": key,
            "size_error": None,
            "load_error": None,
            "other_shard": True,
        }
    for path in full:
        entry = dict(_board_entry(path, raw[path]))
        entry["other_shard"] = False
        entries[path] = entry
    print(
        f"structural pass: shard {i}/{k} verifies {len(full)} of {len(paths)} entries; the other "
        f"{len(entries) - len(full)} entries' identity keys were scanned for duplicates",
        flush=True,
    )
    return [entries[path] for path in paths]


def ler_slugs_to_measure(base, code_root):
    """Return the entries --ler-base re-measures the ler claim of, or None for all."""
    return _changed_slugs(base, code_root, "re-measuring every ler claim")


def circuit_slugs_to_check(base, code_root):
    """Return the entries --circuit-base re-runs the circuit tier of, or None for all."""
    return _changed_slugs(base, code_root, "checking every circuit tier")


def ler_sample(claims, k, seed):
    """Return the `k` of `claims` (slugs) that --ler-sample re-measures under `seed`.

    The claims are ordered by a hash of the seed and the slug and the first k
    are taken. So the choice depends on nothing but its arguments: not the
    Python version, not the order the board was read in. A seed is the pull
    request's number or the run's id, and a re-run of the same pull request
    draws the same claims, so a failing one cannot be re-rolled away.

    The draw is public. Anyone can compute which claims a number selects, so
    this is a spot check against an honest mistake in the stack, not a defence
    against an author who wants a particular claim left alone. What bounds
    that case is the weekly re-measure of every claim, and the review a change
    to the stack gets. Asking for more claims than there are returns them all.
    """
    ranked = sorted(set(claims), key=lambda slug: hashlib.sha256(f"ler-sample\0{seed}\0{slug}".encode()).digest())
    return set(ranked[: max(0, k)])


# Every file a circuit verdict can depend on besides the entry and its
# circuits/<slug>/ directory: this module and everything under verify/ it can
# import, the schema qldpc_verify loads, the optional accelerator's sources
# and build recipe, the dependency pins, and verify.yml, which decides the
# environment all of it runs in (the runner image it names moved once and
# took the default Python with it, PR #4288). It is the whole import closure
# rather than circuit_verify's alone on purpose. The narrower list would need
# an argument that nothing else this file imports can change which entries
# are checked, and among the last 1,500 commits on main on 2026-11-11 the
# same 3 pull requests touched either list, so the argument would buy
# nothing.
# verify/test_verify_all.py pins this list to the imports, so a new import
# fails the suite until the list names it. decode/ is absent because only
# the measured-rate tier reads it (LER_STACK in verify.yml).
CIRCUIT_STACK = (
    "verify/build_receipt.py",
    "verify/circuit_tools.py",
    "verify/circuit_verify.py",
    "verify/family_rules.py",
    "verify/gate_changed.py",
    "verify/gf2.py",
    "verify/heuristic_distance.py",
    "verify/ler_tools.py",
    "verify/ler_verify.py",
    "verify/qldpc_verify.py",
    "verify/refutation_cache.py",
    "verify/transversal_gates.py",
    "verify/validate_candidate.py",
    "verify/verify_all.py",
    "verify/gf2_fast.cpp",
    "verify/setup_gf2_fast.py",
    "schema/code.schema.json",
    "pyproject.toml",
    "uv.lock",
    "Makefile",
    ".github/workflows/verify.yml",
)
RECORD_VERSION = 1
# How many new passes may sit unwritten: a run that is cut off loses at most
# this many checks, and the file is small enough that rewriting it is free.
RECORD_FLUSH_EVERY = 25


def circuit_stack_changed(base, root=ROOT):
    """Return True unless every CIRCUIT_STACK file of this checkout is `base`'s.

    The diff is taken in the verifier's own checkout, which under verify.yml
    is the base branch's tree for a pull request that changes codes/ and the
    pull request's tree otherwise. A diff that cannot be computed counts as a
    change, so the fallback is the whole tier.
    """
    try:
        rc = subprocess.run(
            ["git", "diff", "--quiet", f"{base}...HEAD", "--", *CIRCUIT_STACK],
            cwd=root,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
    except OSError:
        return True
    return rc != 0


def _file_digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.digest()


def circuit_stack_digest(root=ROOT):
    """Digest the verifier a circuit verdict was reached under, as one hex string.

    The bytes of every CIRCUIT_STACK file as they are on disk, which is what
    runs, and the versions of the two libraries and the interpreter the tier
    computes with: uv.lock pins those, and naming them as well means an
    environment that drifted from the lock gets its own records.
    """
    h = hashlib.sha256()
    h.update(f"circuit-record-v{RECORD_VERSION}\0".encode())
    for rel in sorted(CIRCUIT_STACK):
        h.update(rel.encode() + b"\0")
        try:
            h.update(_file_digest(os.path.join(root, rel)))
        except OSError:
            h.update(b"absent")
    for dist in ("stim", "numpy"):
        try:
            version = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            version = "absent"
        h.update(f"{dist}={version}\0".encode())
    h.update(f"python={sys.version_info[0]}.{sys.version_info[1]}\0".encode())
    return h.hexdigest()


def circuit_entry_key(stack, entry_path, circuits_dir):
    """Digest what one circuit verdict was about, or None if it cannot be read.

    The stack digest, the entry file's bytes, and the path and bytes of
    memory_x.stim and memory_z.stim under circuits_dir. None means the entry
    is checked and never recorded.
    """
    h = hashlib.sha256()
    h.update(stack.encode() + b"\0")
    try:
        h.update(_file_digest(entry_path))
        for rel in ("memory_x.stim", "memory_z.stim"):
            h.update(rel.encode() + b"\0")
            try:
                h.update(_file_digest(os.path.join(circuits_dir, rel)))
            except FileNotFoundError:
                h.update(b"absent")
    except OSError:
        return None
    return h.hexdigest()


def load_circuit_record(path, stack):
    """Return {slug: key} for the passes recorded under `stack`, or {} for none.

    Anything short of a well-formed record made under this exact stack is an
    empty record, and the reason is printed, because an empty record means
    the whole tier and that should never be a surprise in a log.
    """
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        print(f"note: no circuit record at {path}; checking every circuit tier")
        return {}
    except (OSError, ValueError) as e:
        print(f"note: circuit record at {path} is unreadable ({type(e).__name__}); checking every circuit tier")
        return {}
    passed = data.get("passed") if isinstance(data, dict) else None
    if not isinstance(passed, dict) or data.get("version") != RECORD_VERSION:
        print(f"note: circuit record at {path} is not a version-{RECORD_VERSION} record; checking every circuit tier")
        return {}
    if data.get("stack") != stack:
        print(f"note: circuit record at {path} was made under another verifier stack; checking every circuit tier")
        return {}
    return {s: k for s, k in passed.items() if isinstance(s, str) and isinstance(k, str)}


def save_circuit_record(path, stack, passed):
    """Write the record atomically. A failed write is reported and costs the next run time."""
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": RECORD_VERSION, "stack": stack, "passed": dict(sorted(passed.items()))}, f, indent=0)
            f.write("\n")
        os.replace(tmp, path)
    except OSError as e:
        print(f"WARNING: could not write the circuit record to {path}: {e}")


def circuit_workers(requested, jobs):
    """Return how many processes check `jobs` circuits: at least 1, at most one per job.

    `requested` is --circuit-jobs, where 0 asks for one per CPU this process
    may use. 1 means no pool at all.
    """
    if requested == 0:
        requested = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    return max(1, min(requested, jobs))


def check_circuits_in_pool(jobs, workers, on_report=None):
    """Run verify_circuit for each (slug, doc, circuits_dir) job in `workers` processes.

    Returns {slug: report}. A worker that raises, or dies and breaks the
    pool, raises here, so a check that did not finish can only end the run.
    Workers are spawned rather than forked: a fork would inherit a parent
    that holds every report on the board. `on_report(slug, report)` is
    called in this process as each check finishes.
    """
    reports = {}
    pool = concurrent.futures.ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"))
    try:
        futures = {pool.submit(verify_circuit, doc, circuits_dir): slug for slug, doc, circuits_dir in jobs}
        for done, future in enumerate(concurrent.futures.as_completed(futures), 1):
            slug = futures[future]
            reports[slug] = future.result()
            if on_report is not None:
                on_report(slug, reports[slug])
            if done % 50 == 0 or done == len(futures):
                print(f"circuit tier: {done}/{len(futures)} checked", flush=True)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    return reports


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--root",
        default=ROOT,
        help="repository tree containing codes/ to verify; verifier code and fixtures still come from this checkout",
    )
    ap.add_argument(
        "--ler-base",
        default=None,
        metavar="REF",
        help="re-measure circuit.ler claims only for entries whose "
        "codes/<slug>.json or circuits/<slug>/ changed since "
        "this git ref (PR runs); omit to re-measure every claim",
    )
    ap.add_argument(
        "--ler-sample",
        default=None,
        type=int,
        metavar="K",
        help="re-measure K circuit.ler claims chosen by --ler-seed, "
        "and those --ler-base selects, in place of every "
        "claim: for a run that changed the stack that "
        "measures them. The rest are left to the weekly runs. "
        "Never narrows a --ler-base whose diff cannot be "
        "computed",
    )
    ap.add_argument(
        "--ler-seed",
        default=0,
        type=int,
        metavar="N",
        help="what --ler-sample draws with (the pull request "
        "number or the run id); the same seed draws the same "
        "claims",
    )
    ap.add_argument(
        "--ler-elsewhere",
        action="store_true",
        help="measure no circuit.ler claim, because the ler-sweep job of the "
        "same run measures every one of them (ler_sweep.py)",
    )
    ap.add_argument(
        "--circuit-base",
        default=None,
        metavar="REF",
        help="run the circuit tier only for entries whose "
        "codes/<slug>.json or circuits/<slug>/ changed since "
        "this git ref. Only sound when the verifier is the "
        "one REF was checked with, so the flag is void when a "
        "CIRCUIT_STACK file differs from REF; omit to check "
        "every circuit tier",
    )
    ap.add_argument(
        "--circuit-record",
        default=None,
        metavar="PATH",
        help="skip the circuit tier for entries this JSON record "
        "says passed it on the same bytes under the same "
        "verifier stack, and write the record back with this "
        "run's passes. A trusted input: for runs on main only",
    )
    ap.add_argument(
        "--board-base",
        default=None,
        metavar="REF",
        help="verify in full only the entries changed since REF and the "
        "entries that name them; the rest keep REF's structural "
        "verdict and contribute identity keys to the duplicate scan. "
        "Void when the verifier stack differs from REF or the diff "
        "fails (every entry is verified). For a sweep no gate follows: "
        "a gate reads the sweep's memo and would pay the pass itself",
    )
    ap.add_argument(
        "--shard",
        default=None,
        metavar="I/K",
        help="verify in full only entries I, I+K, I+2K, ... of the board in "
        "path order and scan the rest for duplicates by their identity "
        "keys; K such runs verify every entry once (the compatibility "
        "sweep of a pull request that changed the verifier, issue #7252). "
        "Not with --board-base or --circuit-record",
    )
    ap.add_argument(
        "--jobs",
        default=1,
        type=int,
        metavar="N",
        help="processes for the structural pass and the identity keys: "
        "1 (default) for this process alone, 0 for one per CPU",
    )
    ap.add_argument(
        "--circuit-jobs",
        default=1,
        type=int,
        metavar="N",
        help="check the circuit tier in N processes, before any "
        "entry is reported; 0 means one per CPU. The default "
        "of 1 checks each entry in this process, in order",
    )
    args = ap.parse_args(argv)
    if args.circuit_jobs < 0:
        ap.error("--circuit-jobs must be 0 (one per CPU) or a positive count")
    if args.jobs < 0:
        ap.error("--jobs must be 0 (one per CPU) or a positive count")
    if args.shard is not None:
        try:
            parse_shard(args.shard)
        except ValueError as e:
            ap.error(str(e))
        if args.board_base:
            ap.error("--shard and --board-base both decide which entries are verified in full; pass one")
        if args.circuit_record:
            ap.error("--shard writes no circuit record: that is a run on main's, and a shard would hold a part")
    if args.ler_sample is not None and args.ler_sample < 1:
        # Zero would be a way to ask for no re-measurement at all. Nothing
        # needs it: leaving the flag out is how a run says "only what
        # --ler-base selects".
        ap.error("--ler-sample must be a positive count")
    if args.ler_elsewhere and (args.ler_base or args.ler_sample is not None):
        ap.error("--ler-elsewhere measures no claim here; it does not go with --ler-base or --ler-sample")
    code_root = os.path.abspath(args.root)
    ler_slugs = ler_slugs_to_measure(args.ler_base, code_root) if args.ler_base else None
    circuit_slugs = None
    if args.circuit_base:
        if circuit_stack_changed(args.circuit_base):
            print(
                f"note: the verifier stack differs from {args.circuit_base}, or could "
                "not be compared with it; checking every circuit tier"
            )
        else:
            circuit_slugs = circuit_slugs_to_check(args.circuit_base, code_root)
    stack = recorded = None
    passed = {}
    unwritten = 0
    if args.circuit_record:
        stack = circuit_stack_digest()
        recorded = load_circuit_record(args.circuit_record, stack)
    # One structural pass per tree, shared with every other consumer. The
    # reports are the memoized objects other callers in this process read, so
    # each is copied before the circuit tier writes a verdict into it.
    codes_dir = os.path.join(code_root, "codes")
    board_base = args.board_base
    if board_base and args.ler_sample is not None:
        # The sample draws from every claim on the board and re-measures
        # what it draws, which an entry left at the base's verdict is not.
        print(
            f"note: --ler-sample re-measures claims across the board, so --board-base "
            f"{board_base} is not applied; verifying every entry"
        )
        board_base = None

    def shared_pass(directory):
        # the keyword only when asked, so a caller's stand-in for the pass
        # that takes the directory alone keeps working
        return board_reports(directory) if args.jobs == 1 else board_reports(directory, jobs=args.jobs)

    board = None
    if board_base:
        board = board_entries_since(board_base, code_root, codes_dir, args.jobs)
    elif args.shard is not None:
        board = board_entries_sharded(codes_dir, args.shard, args.jobs)
    if board is None:
        board = shared_pass(codes_dir)
    entries = [(e, True) for e in board]
    entries += [(e, False) for e in shared_pass(os.path.join(ROOT, "verify", "fixtures"))]
    if not entries:
        print("no submissions found")
        return 0
    # --ler-sample: the claims this run re-measures in place of all of them.
    # ler_slugs is None when no --ler-base was given, and also when one was
    # given and its diff failed. Only the first is the sample's to narrow: a
    # diff that cannot be computed re-measures everything, as it always did.
    ler_skip_note = ", ler unchanged since base (re-measured on main)"
    if args.ler_elsewhere:
        ler_slugs = set()
        ler_skip_note = ", ler not measured here (the ler-sweep job of this run measures it)"
        print("ler tier: no claim is measured here; the ler-sweep job of this run measures every one", flush=True)
    if args.ler_sample is not None and not (args.ler_base and ler_slugs is None):
        # An entry that parses to something other than an object, or whose
        # circuit block is not one, carries no claim to draw. The loop below
        # reports it as the failure it is.
        claims = sorted(
            e["slug"]
            for e, is_code in entries
            if is_code
            and isinstance(e["doc"], dict)
            and isinstance(e["doc"].get("circuit"), dict)
            and e["doc"]["circuit"].get("ler")
        )
        sampled = ler_sample(claims, args.ler_sample, args.ler_seed)
        ler_slugs = (ler_slugs or set()) | sampled
        ler_skip_note = ", ler outside this run's sample (re-measured weekly)"
        print(
            f"ler tier: re-measuring a sample of {len(sampled)} of {len(claims)} "
            f"claims (seed {args.ler_seed}): {', '.join(sorted(sampled)) or 'none'}"
            + (f"; and every entry changed since {args.ler_base}" if args.ler_base else ""),
            flush=True,
        )
    keys = {}

    def entry_key(slug, entry_path, circuits_dir):
        """Return the record key of one entry, computed once; None without a record."""
        if recorded is None:
            return None
        if slug not in keys:
            keys[slug] = circuit_entry_key(stack, entry_path, circuits_dir)
        return keys[slug]

    def record_pass(slug, key):
        """Note a pass and write the record every RECORD_FLUSH_EVERY of them."""
        nonlocal unwritten
        if key is None or passed.get(slug) == key:
            return
        passed[slug] = key
        unwritten += 1
        if unwritten >= RECORD_FLUSH_EVERY:
            # Carry what the old record still vouches for: a run cut off
            # here must not cost the entries it had not reached yet.
            save_circuit_record(args.circuit_record, stack, {**recorded, **passed})
            unwritten = 0

    # --circuit-jobs: the circuits the loop below would check, checked ahead
    # of it in a pool. The selection repeats the loop's own conditions, and
    # if the two ever disagree the cost is time: an entry missing from
    # circuit_reports is checked in the loop as before, and a report nobody
    # asks for is dropped. Passes go into the record as they arrive, so a
    # run cut off inside the pool keeps them.
    circuit_reports = {}
    if args.circuit_jobs != 1:
        jobs = []
        for e, is_code in entries:
            if not is_code or e["size_error"] or e["load_error"] or e.get("base_verdict") or e.get("other_shard"):
                continue
            if not (e["report"]["ok"] and e["doc"].get("circuit")):
                continue
            slug = e["slug"]
            if circuit_slugs is not None and slug not in circuit_slugs:
                continue
            circuits_dir = os.path.join(code_root, "circuits", slug)
            key = entry_key(slug, e["path"], circuits_dir)
            if key is not None and recorded.get(slug) == key:
                continue
            jobs.append((slug, e["doc"], circuits_dir))
        workers = circuit_workers(args.circuit_jobs, len(jobs))
        if workers > 1:
            print(f"circuit tier: checking {len(jobs)} entries in {workers} processes", flush=True)

            def pooled(slug, crep):
                # keys holds every job's key already (None without a record).
                if crep["ok"]:
                    record_pass(slug, keys.get(slug))

            circuit_reports = check_circuits_in_pool(jobs, workers, pooled)

    failed = []
    skipped_circuits = 0
    recorded_circuits = 0
    base_verdicts = 0
    other_shards = 0
    sigs = {}
    fps = {}

    def file_identity(rel, rep):
        """File one entry under its fingerprint and signature and those of its images."""
        if "signature" in rep:
            sigs.setdefault(rep["signature"]["hash"], []).append(rel)
        if "fingerprint" in rep:
            fps.setdefault(rep["fingerprint"], []).append(rel)
        # a CSS entry is also filed under its local-Hadamard images
        # (its X/Z swap, for a connected code), so a relabeled copy
        # collides with it; a stabilizer entry that is CSS up to
        # local Cliffords is rejected outright, so it never reaches
        # this point
        ceq = rep.get("css_equivalent") or {}
        for fp in set(ceq.get("fingerprints") or []):
            fps.setdefault(fp, []).append(rel + " (via local Hadamard)")
        for h in set(ceq.get("signatures") or []):
            sigs.setdefault(h, []).append(rel + " (via local Hadamard)")

    for e, is_code in entries:
        p = e["path"]
        rel = os.path.relpath(p, code_root if is_code else ROOT)
        if e.get("base_verdict"):
            # --board-base: unchanged since the base, so the structural
            # verdict is the base branch's; only the duplicate scan reads it
            print(f"BASE  {rel}  -> unchanged since {board_base}; structural verdict is the base branch's")
            file_identity(rel, e["report"])
            base_verdicts += 1
            continue
        if e.get("other_shard"):
            # --shard: another shard verifies this entry; only the duplicate
            # scan reads it
            print(f"SHARD {rel}  -> verified by another shard of {args.shard}; identity keys scanned")
            file_identity(rel, e["report"])
            other_shards += 1
            continue
        if e["size_error"]:
            failed.append(rel)
            print(f"FAIL  {rel}  -> file_size_within_limit: {e['size_error']}")
            continue
        if e["load_error"]:
            failed.append(rel)
            print(f"FAIL  {rel}  -> {e['load_error']}")
            continue
        doc = e["doc"]
        rep = dict(e["report"])
        rep["checks"] = list(rep["checks"])
        circ = ""
        if rep["ok"] and is_code and doc.get("circuit"):
            slug = e["slug"]
            circuits_dir = os.path.join(code_root, "circuits", slug)
            if circuit_slugs is not None and slug not in circuit_slugs:
                # Not a pass on this run's evidence: the line says so, and
                # prints no d_circ, because none was earned here.
                circ = ", circuit unchanged since base (checked on the base branch)"
                skipped_circuits += 1
            else:
                key = entry_key(slug, p, circuits_dir)
                if key is not None and recorded.get(slug) == key:
                    # The same rule as above: no d_circ is printed, because
                    # this run did not earn one.
                    circ = ", circuit recorded as passing on these bytes (not re-run)"
                    recorded_circuits += 1
                    passed[slug] = key
                    crep = {"ok": True, "skipped": True}
                elif slug in circuit_reports:
                    crep = circuit_reports.pop(slug)
                else:
                    crep = verify_circuit(doc, circuits_dir)
                if crep.get("skipped"):
                    pass
                elif crep["ok"]:
                    circ = f", d_circ<={crep['earned_d_circ']['d_circ']['value']}"
                    record_pass(slug, key)
                else:
                    rep["ok"] = False
                    rep["checks"] += [c for c in crep["checks"] if not c["ok"]]
            # measured-rate tier: an ler claim is re-measured,
            # never trusted; a missing decoder fails the claim rather than
            # skipping it, so an unverifiable number cannot merge.
            if rep["ok"] and (doc["circuit"] or {}).get("ler"):
                if ler_slugs is not None and slug not in ler_slugs:
                    circ += ler_skip_note
                    lrep = {"ok": True, "skipped": True}
                else:
                    lrep = verify_ler(doc, circuits_dir)
                if lrep.get("skipped"):
                    pass
                elif lrep["ok"]:
                    rate = summary_rate(doc)
                    circ += f", ler/round<={rate:.3g} at the gate point" if rate is not None else ", ler verified"
                else:
                    rep["ok"] = False
                    rep["checks"] += [c for c in lrep["checks"] if not c["ok"]]
        if rep["ok"]:
            ed = rep["earned_distance"].get("d", {})
            print(f"PASS  {rel}  -> d{ed.get('value', '?')} ({ed.get('tier', '-')}){circ}")
            if is_code:
                file_identity(rel, rep)
        else:
            failed.append(rel)
            bad = [c["check"] for c in rep["checks"] if not c["ok"]]
            print(f"FAIL  {rel}  -> {', '.join(bad)}")

    # identical codes (same stabilizer group, same labeling): a hard error.
    # A stabilizer entry filed under its own CSS image is one entry twice,
    # not a collision, so count distinct entries per fingerprint.
    fps = {h: v for h, v in fps.items() if len({x.split(" (")[0] for x in v}) > 1}
    sigs = {h: v for h, v in sigs.items() if len({x.split(" (")[0] for x in v}) > 1}
    identical = {h: v for h, v in fps.items() if len(v) > 1}
    if identical:
        print("\nIDENTICAL CODES (same stabilizer group) -- reject:")
        for h, v in identical.items():
            print(f"  {', '.join(v)}")
    # same WL signature but not identical: likely permutation-equivalent, flag
    # for human review (WL is a strong necessary condition, not a proof).
    soft = {h: v for h, v in sigs.items() if len(v) > 1 and not any(set(v) <= set(iv) for iv in identical.values())}
    if soft:
        print("\nPOSSIBLE EQUIVALENT CODES (same Weisfeiler-Leman signature; review):")
        for h, v in soft.items():
            print(f"  {h}: {', '.join(v)}")

    if skipped_circuits:
        print(f"\ncircuit tier not re-run for {skipped_circuits} entries unchanged since {args.circuit_base}")
    if recorded is not None:
        # The finished record holds this run's entries only, so an entry
        # that left the board, or stopped passing, leaves the record.
        save_circuit_record(args.circuit_record, stack, passed)
        print(
            f"\ncircuit tier not re-run for {recorded_circuits} entries recorded as "
            f"passing on these bytes; {len(passed)} passes now in {args.circuit_record}"
        )
    verified = len(entries) - base_verdicts - other_shards
    print(
        f"\n{verified - len(failed)}/{verified} passed"
        + (f"; {base_verdicts} unchanged since {board_base} keep the base branch's verdict" if base_verdicts else "")
        + (f"; {other_shards} entries left to the other shards of {args.shard}" if other_shards else "")
    )
    return 1 if (failed or identical) else 0


if __name__ == "__main__":
    sys.exit(main())
