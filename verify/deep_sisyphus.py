"""Deep Sisyphus stage for large distance claims (CI job `deep-sisyphus`, and the weekly sweep).

Usage:
    python verify/deep_sisyphus.py --code-root ../submitted origin/main --job I/K --report deep-I.json
    python verify/deep_sisyphus.py --summarize REPORT... --expect K
    python verify/deep_sisyphus.py CODE.json [CODE.json ...] --job I/K     # named files, no diff

A claim of DEEP_MIN_D or more on a CSS code of DEEP_MIN_N qubits or more
gets, on top of everything gate_changed.py does, K searches with Sisyphus on
seeds of their own, one per CI job, run in parallel: each side for
DEEP_CSS_SECONDS. A stabilizer (non-CSS) code would be searched for
DEEP_PAULI_SECONDS over its 2n columns (x | z), scored by Pauli weight
(sisyphus_propose.propose_pauli), but that search is off (DEEP_STABILIZER).
The comment above DEEP_MIN_D says what all of this rests on.

What it may decide is what stage 1c may: nothing but a refutation. A
proposal counts only after gate_changed._validated_logical (or
_validated_pauli) confirms it on the submitted matrices, so the stage can
miss a lighter logical and cannot invent one. A search that cannot run or
does not answer fails the job closed, as stage 1c does.

A validated hit does not stop the job. It keeps searching, below the hit,
for the rest of its time on that side and then on the other side, so what
it reports is the lightest logical it confirmed, with its witness and the
`./qldpc revise` line that files it. The summary job takes the lightest over
the K jobs, so a submitter lowers the claim once and not in steps.

Which entries: those the PR adds or changes whose diff gate_changed.py
classifies as new, full or stamp. A layout-only diff does not change the
claim, and a tightening only lowers it; the weekly sweep has the depth for
both. The seeds are derived from the entry's bytes and the job's index, so a
re-run of the same commit draws the same searches (up to the wall-clock
stop) and cannot be re-rolled to a pass; any edit to the entry draws new ones.
"""

import argparse
import glob
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The deep stage.
#
# What it answers: entries claiming d of 40 or more are lowered after they
# merge about half the time. Of the 282 entries added to main from 2026-12-03
# to 2027-01-02 (added, not refiled by a revision) whose slug claims d >= 40,
# 134 had been lowered by 2027-01-02: 29 of the 48 CSS ones and 105 of the 234
# stabilizer ones. Under d = 20 the rate since 2026-11-01 is 0.3%, and 3% from
# 20 to 39. Stage 1c gives a side at most SISYPHUS_CODE_MAX_SECONDS on one
# seed, and on claims this deep a miss there proves nothing.
#
# What it rests on: research/audits/sisyphus_deep_stage-2027-01-02.json (read
# in research/audits/README.md).
#   * The first correction of 12 of those 29 CSS entries was one run of this
#     very search: Sisyphus 0.2.1, 240 s on the side, 4 workers, on a seed of
#     the corrector's (the notes of the correcting commits say so, with the
#     seed). So one job catches each of them on some seeds, and DEEP_JOBS
#     seeds are DEEP_JOBS draws. 4 more were first lowered by Sisyphus run
#     otherwise (900 s chunks, 600 s with the periodic sector below, stage 1c
#     itself), 6 by RIS or ISD, 4 of them on a GPU, and 7 notes name no search.
#   * The stage as built, job 0, on a sample of the 29 and on entries never
#     lowered, ran on a shared machine whose searches got about a fifth of
#     the steps of the correcting runs (0.5 to 1.0 million per side in 240 s,
#     against about 5 million in those that ran their whole 240 s). It
#     confirmed no logical under a claim, so it bounds the catch rate from
#     below and nothing more. The jobs' own reports keep steps and times, so
#     the stage can be re-measured on the runners it runs on.
#   * Stabilizer codes, 900 s of propose_pauli: nothing under 154 on a claim
#     of 97 that the board lowered to 74, and 106 on a claim of 101 lowered to
#     99; at 240 s the search refuted 1 of 7 lowered codes, most often finding
#     nothing under 110 to 180. Four jobs of 15 minutes per pull request are
#     not worth that, so DEEP_STABILIZER is off. Some corrections of
#     stabilizer entries ran Sisyphus on the exact 3n lift (x, z, x ^ z), whose
#     Hamming weight is twice the Pauli weight; 240 s of it on the 97 claim
#     found nothing under 156 either. What would reach these claims is not
#     measured yet.
#   * Michel de Messieres' periodic-sector variant (the row space extended by
#     the logicals constant on the orbits of a symmetry, when the claimed
#     witness lies among them) applies to 682-50-66, where it found the
#     weight-54 logical, and to none of the 8 sampled CSS documents: their
#     matrices have no structural symmetry, or an invariant sector without
#     the claimed witness. It is not built.
DEEP_MIN_D = 40
# Stage 1c's own bound (gate_changed.SISYPHUS_CODE_MIN_N; a test holds the two
# equal), kept here so the CI job that decides whether to start the stage
# (verify/ci_deep_needed.py) reads it without importing the gate.
DEEP_MIN_N = 100
# Jobs, and so seeds, per entry. Each is one CI runner of 4 cores, the
# workers sisyphus_propose.WORKERS starts.
DEEP_JOBS = 4
# Search time per side of a CSS code, per job.
DEEP_CSS_SECONDS = 240.0
# Search time of a stabilizer (non-CSS) code, per job (one side, P), and
# whether the stage searches stabilizer codes at all. It does not: see the
# comment above DEEP_MIN_D for what 900 s of propose_pauli found. The search
# is built and tested, so turning it on is this one line, once a search that
# reaches these claims is measured.
DEEP_PAULI_SECONDS = 900.0
DEEP_STABILIZER = False
# Diff classes of gate_changed.classify_diff whose claim is searched.
SEARCHED_CLASSES = ("new", "full", "stamp")
# A round that has less than this left is not started.
MIN_ROUND_SECONDS = 5.0
# Seed stride between the rounds of one job (a round restarts below a hit).
ROUND_STRIDE = 7919


def applies(doc):
    """Report whether doc's claim is one the deep stage searches."""
    d = (doc.get("distance") or {}).get("d")
    n = doc.get("n")
    return (
        isinstance(d, int)
        and not isinstance(d, bool)
        and isinstance(n, int)
        and not isinstance(n, bool)
        and n >= DEEP_MIN_N
        and d >= DEEP_MIN_D
        and (DEEP_STABILIZER or doc.get("code_type") != "stabilizer")
    )


def job_seed(doc, job):
    """Return the seed of job `job` on an entry: from what the search reads, its checks and claim.

    A re-run draws the same search, and so does an edit that leaves the code
    and its claimed d as they were (a note, the provenance), so a refuted
    claim cannot draw new seeds by changing a character elsewhere.
    """
    what = json.dumps(
        [doc.get("code_type"), doc.get("n"), doc.get("checks"), (doc.get("distance") or {}).get("d")],
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    h = hashlib.sha256(what + b"\0deep-sisyphus\0" + str(int(job)).encode()).digest()
    return int.from_bytes(h[:4], "big") % (2**31)


def deep_refute(doc, doc_path, seed, css_seconds=None, pauli_seconds=None, propose=None, clock=time.monotonic):
    """Search doc for the lightest logical under its claim on one seed; return the record.

    Each side is searched for its time. Whenever the search returns a
    proposal under the current bound that the pinned python stack confirms,
    the bound drops to it and the search goes on, on a new seed, for what is
    left of the side's time; the next side starts below the lightest so far.

    The record: claimed, lightest (the lightest confirmed weight, or None),
    side and witness of it (qubit indices for a CSS side, the Pauli
    {"X", "Z"} dict for a stabilizer code), hits (every confirmed weight in
    order, with the side and the seconds since the stage started), seconds
    per side, search seconds and steps spent, rounds, proposals under the
    bound that validation rejected, the least weight the search saw at or
    above the claim when it confirmed nothing (seen), and the package version.

    propose is gate_changed._sisyphus_propose, a parameter for tests. Raises
    RuntimeError when a search could not run or did not answer; the caller
    fails closed.
    """
    import gate_changed as G
    import heuristic_distance as H

    propose = G._sisyphus_propose if propose is None else propose
    n = int(doc["n"])
    claimed = int(doc["distance"]["d"])
    stab = G.is_stabilizer(doc)
    budget = float(DEEP_PAULI_SECONDS if pauli_seconds is None else pauli_seconds)
    if not stab:
        budget = float(DEEP_CSS_SECONDS if css_seconds is None else css_seconds)
        HX = H._matrix(doc["checks"]["X"], n)
        HZ = H._matrix(doc["checks"]["Z"], n)
    else:
        A, B = H.stabilizer_matrices(doc)
    rec = {
        "claimed": claimed,
        "seed": int(seed),
        "lightest": None,
        "side": None,
        "witness": None,
        "hits": [],
        "seconds_per_side": budget,
        "search_seconds": 0.0,
        "steps": 0,
        "rounds": 0,
        "rejected": 0,
        "seen": None,
        "version": None,
    }

    def confirmed(w, side, wit):
        if not wit or not all(isinstance(q, int) and 0 <= q < (2 * n if stab else n) for q in wit):
            return None
        if stab:
            return G._validated_pauli(A, B, n, w, wit)
        return sorted(wit) if G._validated_logical(HX, HZ, n, w, side, wit) else None

    def number(x):
        return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0

    t0 = clock()
    for side in ("P",) if stab else ("X", "Z"):
        end = clock() + budget
        while (left := end - clock()) >= MIN_ROUND_SECONDS:
            below = claimed if rec["lightest"] is None else rec["lightest"]
            if below <= 1:
                break
            got = propose(doc_path, below, left, seed + ROUND_STRIDE * rec["rounds"], code_side=side)
            rec["rounds"] += 1
            rec["steps"] += int(number(got.get("steps")))
            rec["search_seconds"] = round(rec["search_seconds"] + float(number(got.get("search_seconds"))), 3)
            rec["version"] = got.get("version")
            w, wit = got["lightest"], got["witness"]
            if w is None:
                break
            if w >= below:
                if rec["lightest"] is None and w >= claimed:
                    rec["seen"] = w if rec["seen"] is None else min(rec["seen"], w)
                break
            held = confirmed(w, side, wit)
            if held is None:
                rec["rejected"] += 1
                break
            rec.update(lightest=w, side=side, witness=held)
            rec["hits"].append({"weight": w, "side": side, "seconds": round(clock() - t0, 1)})
    return rec


def revise_line(rel, rec):
    """Return the `./qldpc revise` command that files a refutation record's witness."""
    wit = json.dumps(rec["witness"], separators=(",", ":"))
    return (
        f"./qldpc revise {rel} --witness '{wit}' --side {rec['side']} --handle YOUR_HANDLE "
        f"--tool 'sisyphus-qec {rec.get('version') or ''} (deep stage, seed {rec['seed']})'"
    )


def selected(files, base, code_root, out=print):
    """Return [(rel, path, doc, cls)]: the changed entries whose claim the deep stage searches."""
    import gate_changed as G

    picked = []
    for f in files:
        p = f if os.path.isabs(f) else os.path.join(code_root, f)
        if not os.path.exists(p):
            continue
        if G.file_size_error(p):
            continue  # gate_changed.py fails it
        doc = json.load(open(p))
        if "distance" not in doc or "d" not in doc.get("distance", {}):
            continue
        if base is None:
            cls = "new"
        else:
            base_doc = G.base_doc_for(f, doc, base, code_root)
            if base_doc is None:
                status = G.changed_codes_status(base, code_root)
                if status is not None and f not in status:
                    base_doc = G.load_base_doc(base, f, code_root)
            cls, _why = G.classify_diff(base_doc, doc)
        if cls not in SEARCHED_CLASSES:
            out(f"skip     {f}: diff {cls}; the claim is not raised here")
            continue
        if not applies(doc):
            out(f"skip     {f}: claimed d {doc['distance']['d']}, n {doc['n']}; under the deep stage's bounds")
            continue
        picked.append((os.path.relpath(p, code_root), p, doc, cls))
    return picked


def run_job(entries, job, jobs, out=print, refute=None):
    """Run job `job` of `jobs` on each selected entry; return the report."""
    refute = deep_refute if refute is None else refute
    rep = {"job": int(job), "jobs": int(jobs), "entries": [], "refuted": [], "failed": []}
    for rel, p, doc, cls in entries:
        seed = job_seed(doc, job)
        t = time.monotonic()
        try:
            rec = refute(doc, p, seed)
        except Exception as e:  # FAIL CLOSED
            why = f"{type(e).__name__}: {e}"
            rep["failed"].append([rel, why])
            out(
                f"FAIL     {rel} [deep-sisyphus {job}/{jobs}]: the search could not run ({why}); failing closed -- "
                f"manual review required"
            )
            continue
        rec["slug"] = rel
        rec["diff_class"] = cls
        rec["wall_seconds"] = round(time.monotonic() - t, 1)
        rep["entries"].append(rec)
        if rec["lightest"] is not None:
            rep["refuted"].append(rel)
            first = rec["hits"][0]
            # the first two lines are the gate's refutation layout, which cli/diagnose_pr_failure.py reads
            out(
                f"REFUTED  {rel} [deep-sisyphus {job}/{jobs}, seed {seed}]: weight-{rec['lightest']} logical "
                f"< claimed distance {rec['claimed']}\n"
                f"         witness (side {rec['side']}) = {rec['witness']}\n"
                f"         first below the claim after {first['seconds']:.0f} s; {_spent(rec)}\n"
                f"         file it: {revise_line(rel, rec)}"
            )
        else:
            seen = "" if rec["seen"] is None else f"; lightest seen {rec['seen']}"
            out(
                f"ok       {rel} [deep-sisyphus {job}/{jobs}, seed {seed}]: no logical lighter than "
                f"{rec['claimed']}; {_spent(rec)}{seen}"
            )
    return rep


def _spent(rec):
    """Say what the search spent: its limit per side, the steps, and any proposal the stack refused."""
    text = f"up to {rec['seconds_per_side']:.0f} s per side, {int(rec.get('steps') or 0):,} steps in all"
    if rec.get("rejected"):
        text += f"; {rec['rejected']} proposal(s) under the bound refused by the check, which ended that side early"
    return text


def summarize(report_globs, expect=None, out=print):
    """Combine the job reports; exit 0 only if every expected job reported and none refuted or failed."""
    files = sorted({f for g in report_globs for f in glob.glob(g)})
    reps = [json.load(open(f)) for f in files]
    best, failed, searched = {}, [], {}
    for rep in reps:
        failed += [[rel, why, rep["job"]] for rel, why in rep["failed"]]
        for rec in rep["entries"]:
            searched.setdefault(rec["slug"], []).append(rep["job"])
            if rec["lightest"] is not None and (
                rec["slug"] not in best or rec["lightest"] < best[rec["slug"]]["lightest"]
            ):
                best[rec["slug"]] = dict(rec, job=rep["job"])
    lines = [f"deep Sisyphus stage: {len(reps)} job report(s), {len(searched)} entr(y/ies) searched"]
    for slug in sorted(searched):
        if slug in best:
            rec = best[slug]
            lines.append(
                f"REFUTED  {slug} [deep-sisyphus, lightest of the jobs: job {rec['job']}, seed {rec['seed']}]: "
                f"weight-{rec['lightest']} logical < claimed distance {rec['claimed']}\n"
                f"         witness (side {rec['side']}) = {rec['witness']}\n"
                f"         file it: {revise_line(slug, rec)}"
            )
        else:
            lines.append(f"ok       {slug}: no logical lighter than the claim on jobs {sorted(searched[slug])}")
    for rel, why, job in failed:
        lines.append(f"FAIL     {rel} (job {job}): {why}")
    problems = []
    if expect is not None and len(reps) != expect:
        problems.append(f"{expect} job reports expected, {len(reps)} found (a job died before writing one)")
    if best:
        problems.append(f"{len(best)} claim(s) refuted: lower each to the weight above (the lightest over every job)")
    if failed:
        problems.append("a search could not run; failing closed")
    lines.append("")
    lines.append("FAIL: " + "; ".join(problems) if problems else "PASS: no logical lighter than any claim.")
    text = "\n".join(lines)
    out(text)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a") as f:
            f.write("## deep Sisyphus stage\n\n```\n" + text + "\n```\n")
    return 1 if problems else 0


# The weekly sweep (refute-weekly.yml, job `deep-sweep`). One search per
# entry, on a fresh seed, over the board's cell records of DEEP_MIN_N qubits
# or more whose claim applies() takes: 157 CSS records on 2027-01-02 (and 149
# stabilizer ones, which it does not take while DEEP_STABILIZER is off). One
# search of each CSS record every week is 157 x 2 x DEEP_CSS_SECONDS, about
# 21 runner-hours, more than four parts fit in their 300 minutes. So the
# records are split into SWEEP_WEEKS slices by a hash of the slug, which does
# not move as the board grows, and each week searches one: about 10.5
# runner-hours, DEEP_SHARDS parts of about 160 minutes. Every such record is
# searched once in SWEEP_WEEKS weeks, beside refute_board.py's weekly stage
# 1c search.
SWEEP_WEEKS = 2
WEEK_SECONDS = 7 * 24 * 3600


def sweep_slice(slug, week):
    """Report whether slug is in week `week`'s slice of the sweep."""
    h = int.from_bytes(hashlib.sha256(slug.encode()).digest()[:4], "big")
    return h % SWEEP_WEEKS == week % SWEEP_WEEKS


def sweep_paths(root, scope, week, records=None):
    """Return the entries the sweep searches in week `week`, largest n first as refute_board.py orders them."""
    import refute_board as RB

    picked = []
    for p in RB.scope_paths(RB.board_paths(root), scope, root, records=records):
        slug = os.path.splitext(os.path.basename(p))[0]
        if not sweep_slice(slug, week):
            continue
        try:
            doc = json.load(open(p))
        except (OSError, ValueError):
            picked.append(p)  # refute_board.py fails it closed; so does the loop below
            continue
        if applies(doc):
            picked.append(p)
    return picked


def sweep(paths, seed, root, max_seconds=None, refute=None, clock=time.time, out=print, checkpoint=None):
    """Search each entry once; return a report in the shape of refute_board.py's, which the tracking issue reads.

    An entry's seed is refute_board.file_seed of the run seed. A refutation is
    listed with the lightest confirmed weight. A search that cannot run, or an
    entry that cannot be read, is listed errored (fail closed). No entry is
    opened once max_seconds have passed; the rest are listed unreached.
    """
    import refute_board as RB

    refute = deep_refute if refute is None else refute
    t0 = clock()
    rep = {
        "seed": seed,
        "total": len(paths),
        "checked": 0,
        "skipped": [],
        "refuted": [],
        "by_stabilizer_word": [],
        "by_sisyphus": [],
        "errored": [],
        "unreached": [],
        "stopped_by": None,
        "complete": False,
        "seconds": 0.0,
        "recapture": None,
        "recorded": 0,
    }
    idx = 0
    try:
        for idx, p in enumerate(paths):
            rel = os.path.relpath(p, root)
            if max_seconds is not None and clock() - t0 >= max_seconds:
                rep["stopped_by"] = "budget"
                break
            try:
                ferr = RB.file_size_error(p)
                if ferr:
                    raise ValueError(f"file_size_within_limit: {ferr}")
                doc = json.load(open(p))
                rec = refute(doc, p, RB.file_seed(seed, rel))
            except RB._Stopped:
                raise
            except Exception as e:  # FAIL CLOSED
                why = f"{type(e).__name__}: {e}"
                rep["errored"].append([rel, why])
                out(f"ERROR    {rel}: deep Sisyphus search failed ({why}) -- fails closed, manual review")
                continue
            rep["checked"] += 1
            if rec["lightest"] is not None:
                rep["refuted"].append([rel, rec["lightest"], rec["claimed"], rec["witness"]])
                rep["by_sisyphus"].append(rel)
                out(
                    f"REFUTED  {rel}: found weight-{rec['lightest']} logical < claimed {rec['claimed']} "
                    f"(deep sisyphus, side {rec['side']})\n         witness = {rec['witness']}"
                )
                if checkpoint is not None:
                    rest = [os.path.relpath(q, root) for q in paths[idx + 1 :]]
                    checkpoint({**rep, "stopped_by": "a kill", "unreached": rest, "seconds": round(clock() - t0, 1)})
            else:
                seen = "" if rec["seen"] is None else f"; lightest seen {rec['seen']}"
                per = f"{rec['seconds_per_side']:.0f} s per side"
                out(f"ok       {rel}: no logical lighter than {rec['claimed']} ({per}{seen})")
        else:
            idx = len(paths)
    except RB._Stopped as e:
        rep["stopped_by"] = str(e)
    rep["unreached"] = [os.path.relpath(p, root) for p in paths[idx:]]
    rep["complete"] = not rep["unreached"]
    rep["seconds"] = round(clock() - t0, 1)
    return rep


def sweep_main(a):
    """Run the weekly sweep for the `--sweep` command line; see sweep()."""
    import secrets

    import refute_board as RB

    seed = a.seed if a.seed is not None else secrets.randbelow(2**31)
    week = a.week if a.week is not None else int(time.time() // WEEK_SECONDS)
    root = os.path.abspath(a.code_root)
    paths = RB.shard_paths(sweep_paths(root, a.scope, week), a.shard)
    print(f"deep Sisyphus sweep -- random seed = {seed}, week {week} (slice {week % SWEEP_WEEKS} of {SWEEP_WEEKS})")
    print(
        f"(reproduce: python verify/deep_sisyphus.py --sweep --seed {seed} --week {week} --scope {a.scope}"
        + (f" --shard {a.shard}" if a.shard else "")
        + f")\n{len(paths)} entries, largest n first\n"
    )

    def write_report(rep):
        rep["shard"] = a.shard
        rep["scope"] = a.scope
        rep["week"] = week
        if a.report:
            tmp = a.report + ".tmp"
            with open(tmp, "w") as f:
                json.dump(rep, f, indent=1)
            os.replace(tmp, a.report)

    RB._install_stop_handlers()
    max_seconds = None if a.max_minutes is None else 60 * a.max_minutes
    rep = sweep(paths, seed, root, max_seconds=max_seconds, checkpoint=write_report)
    write_report(rep)
    code, line = RB.verdict(rep)
    print(f"\n{RB.summary_line(rep)}\n{line}")
    return code


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("args", nargs="*", help="the base ref (default origin/main), or code documents to search")
    ap.add_argument("--code-root", default=ROOT, help="the submitted tree (default: this checkout)")
    ap.add_argument("--job", default=f"0/{DEEP_JOBS}", help="I/K: this job's index and the number of jobs")
    ap.add_argument("--report", help="write the JSON report here")
    ap.add_argument("--summarize", nargs="+", metavar="REPORT", help="combine job reports instead of searching")
    ap.add_argument("--expect", type=int, help="with --summarize: the number of job reports there must be")
    ap.add_argument("--sweep", action="store_true", help="the weekly sweep of the board's records (see sweep())")
    ap.add_argument("--scope", choices=("records", "all"), default="records", help="with --sweep: as refute_board.py")
    ap.add_argument("--shard", help="with --sweep: I/K, as refute_board.py")
    ap.add_argument("--seed", type=int, help="with --sweep: the run seed (random otherwise)")
    ap.add_argument("--week", type=int, help="with --sweep: the week whose slice is searched (default: this one)")
    ap.add_argument("--max-minutes", type=float, help="with --sweep: open no entry after this much wall clock")
    a = ap.parse_args(argv)
    if a.summarize:
        return summarize(a.summarize, expect=a.expect)
    if a.sweep:
        return sweep_main(a)
    try:
        job, jobs = (int(x) for x in a.job.split("/"))
    except ValueError:
        ap.error(f"bad --job {a.job!r}: want I/K")
    if jobs < 1 or not 0 <= job < jobs:
        ap.error(f"bad --job {a.job!r}: want 0 <= I < K")
    import gate_changed as G

    code_root = os.path.abspath(a.code_root)
    files = [x for x in a.args if x.endswith(".json")]
    refs = [x for x in a.args if not x.endswith(".json")]
    base = None
    if not files:
        base = refs[0] if refs else "origin/main"
        files = G.changed_codes(base, code_root)
        if files is None:
            return 1  # changed_codes printed why: failing closed
    entries = selected(files, base, code_root)
    rep = run_job(entries, job, jobs)
    if a.report:
        with open(a.report, "w") as f:
            json.dump(rep, f, indent=1)
    if not entries:
        print("no changed claim of d >= %d to search" % DEEP_MIN_D)
    return 1 if rep["refuted"] or rep["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
