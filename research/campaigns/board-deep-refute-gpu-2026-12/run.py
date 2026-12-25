r"""Runner for board-deep-refute-gpu-2026-12: deep GPU refutation of uncertified CSS frontier entries.

The work is cut into *units*: one entry, one side, one chunk of trials, with a
seed no other unit uses. Each unit is one ``verify/ris_gpu.py`` call and one
ledger experiment, so a job that is killed loses one unit, not a batch (the
batch mode of ``ris_gpu.py`` parses the binary's output only at the end, and a
timeout there loses every witness in the batch). Units are handed out from a
queue on the shared filesystem: a worker claims a unit with an atomic
``mkdir``, keeps a heartbeat while it runs, and writes ``result.json`` by
rename. A claim whose heartbeat stops is taken over after ``--stale-minutes``.

Subcommands, in the order a run uses them::

    run.py calibrate              # one GPU: seconds per trial against n, both kernels
    run.py plan --rung A          # write the rung's unit list (B, C after the rung before is collected)
    run.py worker --rung A        # one per GPU, CUDA_VISIBLE_DEVICES set; see launch/rung.sbatch or launch/workers.sh
    run.py status                 # units done / claimed / failed and GPU-hours, per rung
    run.py collect --rung A       # per-entry, per-side readings: refuted / holds / inconclusive
    run.py stage --handle you     # every side that came down -> a revision candidate (gitignored)
    run.py summarize              # merge the worker journals into summary.json

Touch ``STOP`` in the work directory to drain: workers finish their unit and
exit without claiming another.

Every operator a unit reports was verified on the CPU by ``ris_gpu.py``; ``stage``
re-checks it with ``research/audits/leader_audit.validate_witness`` against the
entry's own matrices before it builds anything. Nothing here touches
``verify/``, runs git, or opens a PR.
"""

import argparse
import datetime
import glob
import hashlib
import json
import math
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
for _p in (
    os.path.join(ROOT, "verify"),
    os.path.join(ROOT, "research", "kit"),
    os.path.join(ROOT, "research", "audits"),
    os.path.join(ROOT, "research"),
):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ris_gpu  # noqa: E402

CAMPAIGN_ID = "board-deep-refute-gpu-2026-12"
FAMILY = "other"
SIDES = ("X", "Z")

# The ladder. trials are per side; seeds are rung bases, spread per unit by unit_seed().
RUNGS = {
    "A": {"index": 1, "trials": 10_000_000, "pair_depth": 0, "base_seed": 26121601},
    "B": {"index": 2, "trials": 100_000_000, "pair_depth": 0, "base_seed": 26121602},
    "C": {"index": 3, "trials": 1_000_000_000, "pair_depth": 32, "base_seed": 26121603},
}
CALIBRATION_SEED = 26121600
DEFAULT_CHUNK = 100_000_000  # without a calibration, no unit runs more trials than this
MAX_ATTEMPTS = 3


# --- small helpers -------------------------------------------------------------------
def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def sha256_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def write_json(path, obj):
    """Write by rename, so a reader on another node never sees half a file."""
    tmp = f"{path}.tmp.{socket.gethostname()}.{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def unit_seed(base, target_index, side, chunk):
    """Return a seed no other unit uses: Ledger.merge treats (family, seed) as one piece of work."""
    return base * 10**7 + target_index * 1000 + (0 if side == "X" else 500) + chunk


class Paths:
    def __init__(self, args):
        self.work = os.path.abspath(args.work_dir)
        self.codes = os.path.abspath(args.codes_dir)
        self.targets = os.path.abspath(args.targets)
        self.campaign = os.path.abspath(args.campaign)
        self.stage = os.path.abspath(args.stage_dir)

    def rung(self, rung):
        return os.path.join(self.work, f"rung-{rung}")

    def plan(self, rung):
        return os.path.join(self.rung(rung), "plan.json")

    def unit(self, rung, uid):
        return os.path.join(self.rung(rung), "units", uid)

    def readings(self, rung):
        return os.path.join(self.rung(rung), "readings.json")

    def journals(self):
        return os.path.join(self.work, "journals")

    def stop_file(self):
        return os.path.join(self.work, "STOP")


def load_targets(paths):
    return read_json(paths.targets)["targets"]


def code_path(paths, slug):
    return os.path.join(paths.codes, f"{slug}.json")


def stale_targets(paths, targets):
    """Return ``{slug: "gone" | "exact" | "dominated"}`` for the targets the board has moved past.

    The target list is a snapshot and the board changes daily. This is the rule of
    ``make_targets.py`` read through ``research/kit/board_index.py``, which takes the numbers
    from the files without re-verifying them: about a minute instead of the site loader's
    many. It only decides what is worth GPU time; it certifies nothing.
    """
    import board_index
    from frontier import novelty

    rows = board_index.load(code_dir=paths.codes)
    by_slug = {r["slug"]: r for r in rows}
    stale = {}
    for t in targets:
        r = by_slug.get(t["slug"])
        if r is None:
            stale[t["slug"]] = "gone"
        elif r["tier"] == "exact":
            stale[t["slug"]] = "exact"
        elif novelty(r, [x for x in rows if x is not r])["dominated_by"]:
            stale[t["slug"]] = "dominated"
    return stale


def describe_stale(stale):
    """Return the skipped count by reason: ``112 (2 gone, 54 exact, 56 dominated)``."""
    words = list(stale.values())
    return f"{len(words)} ({', '.join(f'{words.count(w)} {w}' for w in ('gone', 'exact', 'dominated'))})"


def load_campaign_obj(paths):
    from campaign import load_campaign

    return load_campaign(paths.campaign)


# --- calibration -----------------------------------------------------------------------
def fit_power_law(points):
    """Least squares of log(seconds per trial) on log(n): returns (a, b) with s/trial = a * n**b."""
    pts = [(math.log(n), math.log(s / t)) for n, t, s in points if s > 0 and t > 0]
    if len(pts) < 2:
        raise ValueError("calibration needs at least two timed points")
    mx = sum(x for x, _ in pts) / len(pts)
    my = sum(y for _, y in pts) / len(pts)
    sxx = sum((x - mx) ** 2 for x, _ in pts)
    b = sum((x - mx) * (y - my) for x, y in pts) / sxx if sxx else 0.0
    a = math.exp(my - b * mx)
    return a, b


def predict_seconds(cal, kernel, n, trials):
    if not cal or kernel not in cal.get("fits", {}):
        return None
    a, b = cal["fits"][kernel]["a"], cal["fits"][kernel]["b"]
    return a * n**b * trials


def kernel_of(pair_depth):
    return "deep" if pair_depth else "plain"


# --- planning ----------------------------------------------------------------------------
def rung_selection(paths, rung, targets):
    """Return the entries a rung runs: all for A and B; for C the base set plus what B left inconclusive."""
    if rung in ("A", "B"):
        return [t for t in targets], {}
    chosen = {t["slug"] for t in targets if t.get("rung_C")}
    added = {}
    readings = read_json(paths.readings("B"))
    if readings is None:
        raise SystemExit("plan --rung C needs rung B collected first (run.py collect --rung B)")
    for slug, entry in readings["entries"].items():
        if slug in chosen:
            continue
        inconclusive = [s for s, r in entry["sides"].items() if r["reading"] == "inconclusive"]
        if inconclusive:
            chosen.add(slug)
            added[slug] = f"rung B inconclusive on {', '.join(inconclusive)}"
    return [t for t in targets if t["slug"] in chosen], added


def plan_rung(paths, rung, *, chunk_trials=None, max_unit_hours=1.5, proc_timeout=None, force=False):
    spec = RUNGS[rung]
    if os.path.exists(paths.plan(rung)) and not force:
        raise SystemExit(f"{paths.plan(rung)} exists; pass --force to replace it (units already run are kept)")
    targets = load_targets(paths)
    index_of = {t["slug"]: i for i, t in enumerate(targets)}
    chosen, added = rung_selection(paths, rung, targets)
    # Filtered here, never in the list: seeds depend on an entry's position in it. An entry that
    # already has a result in this rung stays, so that collect still reads its logicals.
    stale = {
        slug: why
        for slug, why in stale_targets(paths, chosen).items()
        if why == "gone" or not glob.glob(os.path.join(paths.unit(rung, f"{slug}.[XZ].c*"), "result.json"))
    }
    chosen = [t for t in chosen if t["slug"] not in stale]
    added = {slug: why for slug, why in added.items() if slug not in stale}
    cal = read_json(os.path.join(paths.work, "calibration.json"))
    kernel = kernel_of(spec["pair_depth"])
    units, est_seconds = [], 0.0
    for t in chosen:
        cp = code_path(paths, t["slug"])
        with open(cp) as f:
            doc = json.load(f)
        n = int(doc["n"])
        per_trial = predict_seconds(cal, kernel, n, 1)
        if chunk_trials:
            chunk = int(chunk_trials)
        elif per_trial:
            chunk = max(1, int(max_unit_hours * 3600 / per_trial))
        else:
            chunk = DEFAULT_CHUNK
        chunk = min(chunk, spec["trials"])
        n_chunks = math.ceil(spec["trials"] / chunk)
        if n_chunks > 499:
            raise SystemExit(f"{t['slug']}: {n_chunks} chunks; raise --chunk-trials or --max-unit-hours")
        sha = sha256_file(cp)
        for side in SIDES:
            left = spec["trials"]
            for c in range(n_chunks):
                trials = min(chunk, left)
                left -= trials
                pred = predict_seconds(cal, kernel, n, trials)
                est_seconds += pred or 0.0
                timeout = proc_timeout or (int(max(3600, 4 * pred + 600)) if pred else 6 * 3600)
                units.append(
                    {
                        "id": f"{t['slug']}.{side}.c{c:02d}",
                        "slug": t["slug"],
                        "side": side,
                        "chunk": c,
                        "n": n,
                        "k": int(doc["k"]),
                        "claim": int(doc["distance"][side]["value"]),
                        "trials": trials,
                        "pair_depth": spec["pair_depth"],
                        "seed": unit_seed(spec["base_seed"], index_of[t["slug"]], side, c),
                        "code_sha256": sha,
                        "proc_timeout": timeout,
                        "predicted_seconds": None if pred is None else round(pred, 1),
                    }
                )
    os.makedirs(os.path.join(paths.rung(rung), "units"), exist_ok=True)
    # A unit given up because its entry changed may run again under the new plan.
    for u in units:
        marker = os.path.join(paths.unit(rung, u["id"]), "gave_up.json")
        if os.path.exists(marker):
            os.remove(marker)
            for a in attempts(paths.unit(rung, u["id"])):
                os.rename(a, a.replace("attempt-", "superseded-attempt-"))
    plan = {
        "campaign": CAMPAIGN_ID,
        "rung": rung,
        "created_at": now(),
        "trials_per_side": spec["trials"],
        "pair_depth": spec["pair_depth"],
        "calibrated": bool(cal),
        "entries": len(chosen),
        "added": added,
        "skipped": stale,
        "estimated_gpu_hours": round(est_seconds / 3600, 1) if cal else None,
        "units": units,
    }
    write_json(paths.plan(rung), plan)
    total = update_planned_experiments(paths)
    print(
        f"rung {rung}: {plan['entries']} entries, {len(units)} units"
        + (f", about {plan['estimated_gpu_hours']:,} GPU-hours" if cal else ", uncalibrated")
        + (f"; {len(added)} added as inconclusive after B" if added else "")
    )
    if stale:
        print(f"skipped, no longer targets on this checkout's board: {describe_stale(stale)}; slugs in plan.json")
    print(f"campaign.json: stopping.planned_complete.experiments = {total}")
    return plan


def update_planned_experiments(paths):
    """Keep the planned_complete count equal to the units planned so far (calibration included)."""
    from campaign import load_campaign

    total = 0
    for rung in RUNGS:
        plan = read_json(paths.plan(rung))
        if plan:
            total += len(plan["units"])
    cal = read_json(os.path.join(paths.work, "calibration.json"))
    if cal:
        total += len(cal.get("points", []))
    total = max(total, 1)
    with open(paths.campaign) as f:
        obj = json.load(f)
    for cond in obj["campaign"]["stopping"]:
        if cond["type"] == "planned_complete":
            cond["experiments"] = total
    tmp = paths.campaign + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, paths.campaign)
    load_campaign(paths.campaign)
    return total


# --- running one unit -------------------------------------------------------------------
def run_ris(code_file, side, trials, seed, pair_depth, out_dir, proc_timeout, binary):
    """One ris_gpu.py call on one side. Returns (request entry or None, receipt ok, error text)."""
    os.makedirs(out_dir, exist_ok=True)
    manifest = {
        "defaults": {
            "mode": "recover",
            "trials": int(trials),
            "seed": int(seed),
            "batch": 50_000,
            "pair_depth": int(pair_depth),
        },
        "codes": [{"code": os.path.abspath(code_file), "id": os.path.basename(out_dir), "sides": [side]}],
        "output_dir": ".",
        "proc_timeout": int(proc_timeout),
        "receipt": "receipt.json",
    }
    mpath = os.path.join(out_dir, "manifest.json")
    write_json(mpath, manifest)
    try:
        rc = ris_gpu.run_campaign(mpath, binary)
    except subprocess.TimeoutExpired:
        return None, False, f"ris_gpu binary exceeded proc_timeout {proc_timeout}s"
    except Exception as e:  # noqa: BLE001 - a crash is an error row, never a reading
        return None, False, f"{type(e).__name__}: {e}"
    receipt = read_json(os.path.join(out_dir, "receipt.json"))
    if not receipt or not receipt.get("requests"):
        return None, False, f"no receipt (exit {rc})"
    req = receipt["requests"][0]
    if not receipt.get("ok"):
        return req, False, "receipt not ok: missing output or an operator failed CPU verification"
    return req, True, None


class Heartbeat:
    def __init__(self, claim_dir, every=60):
        self.path = os.path.join(claim_dir, "heartbeat")
        self.every = every
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.wait(self.every):
            try:
                with open(self.path, "w") as f:
                    f.write(now())
            except OSError:
                pass

    def __enter__(self):
        with open(self.path, "w") as f:
            f.write(now())
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()


def try_claim(unit_dir, stale_minutes):
    """Claim a unit with an atomic mkdir; take over a claim whose heartbeat stopped."""
    os.makedirs(unit_dir, exist_ok=True)
    claim = os.path.join(unit_dir, "claim")
    owner = {
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "job": os.environ.get("SLURM_JOB_ID"),
        "task": os.environ.get("SLURM_PROCID"),
        "gpu": os.environ.get("CUDA_VISIBLE_DEVICES"),
        "at": now(),
    }
    try:
        os.mkdir(claim)
    except FileExistsError:
        hb = os.path.join(claim, "heartbeat")
        try:
            age = time.time() - os.path.getmtime(hb if os.path.exists(hb) else claim)
        except OSError:
            return None
        if age < stale_minutes * 60:
            return None
        graveyard = os.path.join(unit_dir, f"claim.stale.{int(time.time())}.{os.getpid()}")
        try:
            os.rename(claim, graveyard)  # one taker wins the rename
            os.mkdir(claim)
        except OSError:
            return None
    write_json(os.path.join(claim, "owner.json"), owner)
    return claim


def release(claim):
    shutil.rmtree(claim, ignore_errors=True)


def attempts(unit_dir):
    return sorted(glob.glob(os.path.join(unit_dir, "attempt-*.json")))


def unit_state(unit_dir):
    if os.path.exists(os.path.join(unit_dir, "result.json")):
        return "done"
    if os.path.exists(os.path.join(unit_dir, "gave_up.json")) or len(attempts(unit_dir)) >= MAX_ATTEMPTS:
        return "failed"
    if os.path.isdir(os.path.join(unit_dir, "claim")):
        return "claimed"
    return "open"


def execute_unit(paths, rung, unit, unit_dir, binary, ledger):
    """Run one claimed unit, write its result or an attempt record, and journal one experiment."""
    cp = code_path(paths, unit["slug"])
    params = {k: unit[k] for k in ("slug", "side", "chunk", "trials", "pair_depth")}
    params["rung"] = rung
    started, t0 = now(), time.monotonic()
    if not os.path.exists(cp) or sha256_file(cp) != unit["code_sha256"]:
        req, ok, err = None, False, "the entry changed or left codes/ since the plan; re-plan before running it"
        hard = True
    else:
        n_try = len(attempts(unit_dir)) + 1
        out = os.path.join(unit_dir, f"try-{n_try}")
        req, ok, err = run_ris(
            cp, unit["side"], unit["trials"], unit["seed"], unit["pair_depth"], out, unit["proc_timeout"], binary
        )
        hard = False
    seconds = time.monotonic() - t0
    gpu_hours = seconds / 3600
    row = {
        "unit": unit,
        "rung": rung,
        "started": started,
        "finished": now(),
        "seconds": round(seconds, 1),
        "host": socket.gethostname(),
        "gpu": os.environ.get("CUDA_VISIBLE_DEVICES"),
        "job": os.environ.get("SLURM_JOB_ID"),
    }
    if ok:
        found = req["witness_weight"] if req.get("cpu_verified") else None
        row.update(
            status="ok",
            trials_run=int(req.get("trials") or 0),
            found=found,
            support=req.get("operator_support") if found is not None else None,
            gpu_best_weight=req.get("gpu_best_weight"),
        )
        write_json(os.path.join(unit_dir, "result.json"), row)
    else:
        row.update(status="error", error=err, request=req)
        attempt_no = len(attempts(unit_dir)) + 1
        row["attempt"] = attempt_no
        write_json(os.path.join(unit_dir, f"attempt-{attempt_no}.json"), row)
        if hard:  # no retry can succeed; the unit waits for a re-plan
            write_json(os.path.join(unit_dir, "gave_up.json"), {"reason": err, "at": now()})

    # Ledger.merge drops an error equal to one it already holds, so each names its attempt and executor:
    # three failures of one unit on three workers are three errors, not one.
    where = f"{row['host']} pid {os.getpid()} at {row['finished']}"
    # One ledger experiment per unit. A failed attempt carries no seed, so a later
    # successful retry at that seed is not dropped by Ledger.merge as the same work.
    ledger.start_experiment(
        FAMILY, seed=unit["seed"] if ok else None, params=params, note=f"{unit['id']} claim {unit['claim']}"
    )
    if gpu_hours > 0:
        ledger.spend(gpu_hours=gpu_hours)
    if ok and row["trials_run"] >= 1:
        ledger.record_screen(
            trials=row["trials_run"], d=row["found"], backend="gpu", rung=RUNGS[rung]["index"], n=unit["n"], k=unit["k"]
        )
        ledger.record_verdict("not_run")
        ledger.end_experiment()
    elif ok:
        ledger.record_error(f"{unit['id']} ({where})", "ris_gpu reported zero trials")
        ledger.end_experiment()
    else:
        ledger.record_error(f"{unit['id']} attempt {row['attempt']} ({where})", err)
        ledger.end_experiment()
    return row


def worker(paths, rung, *, binary, stale_minutes=15, max_units=None, log=print):
    from campaign import Ledger

    plan = read_json(paths.plan(rung))
    if plan is None:
        raise SystemExit(f"no plan for rung {rung}; run.py plan --rung {rung}")
    binary = ris_gpu.find_binary(binary)
    os.makedirs(paths.journals(), exist_ok=True)
    tag = "-".join(
        str(x)
        for x in (
            rung,
            os.environ.get("SLURM_JOB_ID", "local"),
            os.environ.get("SLURM_PROCID", socket.gethostname()),
            os.getpid(),
        )
    )
    ledger = Ledger(load_campaign_obj(paths), journal=os.path.join(paths.journals(), f"{tag}.jsonl"))

    current = {"claim": None}
    stopping = {"flag": False}

    def on_term(signum, frame):
        stopping["flag"] = True
        if current["claim"]:
            release(current["claim"])
        raise SystemExit(128 + signum)

    # Restored on return: a handler left behind would outlive this call in its process, and a child
    # forked later (a multiprocessing pool, say) would inherit it and survive its own terminate().
    previous = signal.signal(signal.SIGTERM, on_term)
    done_here = 0
    try:
        for unit in plan["units"]:
            if stopping["flag"] or os.path.exists(paths.stop_file()):
                log("STOP present; draining")
                break
            if max_units is not None and done_here >= max_units:
                break
            unit_dir = paths.unit(rung, unit["id"])
            if unit_state(unit_dir) in ("done", "failed"):
                continue
            claim = try_claim(unit_dir, stale_minutes)
            if not claim:
                continue
            current["claim"] = claim
            try:
                if unit_state(unit_dir) in ("done", "failed"):  # finished by the stale owner after all
                    continue
                with Heartbeat(claim):
                    row = execute_unit(paths, rung, unit, unit_dir, binary, ledger)
                mark = "" if row["status"] == "ok" else f" ERROR {row['error']}"
                found = row.get("found")
                flag = " LIGHTER" if found is not None and found < unit["claim"] else ""
                log(f"{unit['id']}: claim {unit['claim']}, found {found}, {row['seconds']:.0f}s{flag}{mark}")
                done_here += 1
            finally:
                release(claim)
                current["claim"] = None
    finally:
        signal.signal(signal.SIGTERM, previous)
    log(f"worker {tag}: {done_here} units")
    return done_here


# --- calibration run -----------------------------------------------------------------------
def calibrate(paths, *, binary, sample=10, plain_trials=1_000_000, deep_trials=100_000, deep_pair=32, log=print):
    from campaign import Ledger

    binary = ris_gpu.find_binary(binary)
    targets = [t for t in load_targets(paths) if os.path.exists(code_path(paths, t["slug"]))]
    targets.sort(key=lambda t: t["n"])
    picks = [targets[round(i * (len(targets) - 1) / max(1, sample - 1))] for i in range(min(sample, len(targets)))]
    os.makedirs(paths.journals(), exist_ok=True)
    ledger = Ledger(load_campaign_obj(paths), journal=os.path.join(paths.journals(), f"calibrate-{os.getpid()}.jsonl"))
    points = []
    for i, t in enumerate(picks):
        for kernel, trials, pd in (("plain", plain_trials, 0), ("deep", deep_trials, deep_pair)):
            seed = CALIBRATION_SEED * 10**7 + i * 10 + (0 if kernel == "plain" else 1)
            out = os.path.join(paths.work, "calibration", f"{t['slug']}.{kernel}")
            t0 = time.monotonic()
            req, ok, err = run_ris(code_path(paths, t["slug"]), "X", trials, seed, pd, out, 6 * 3600, binary)
            secs = time.monotonic() - t0
            ledger.start_experiment(
                FAMILY,
                seed=seed if ok else None,
                params={"slug": t["slug"], "side": "X", "trials": trials, "pair_depth": pd, "rung": "calibration"},
            )
            ledger.spend(gpu_hours=secs / 3600)
            if ok and int(req.get("trials") or 0) >= 1:
                ledger.record_screen(
                    trials=int(req["trials"]), d=req.get("witness_weight"), backend="gpu", n=t["n"], k=t["k"]
                )
                ledger.record_verdict("not_run")
                points.append(
                    {
                        "slug": t["slug"],
                        "n": t["n"],
                        "kernel": kernel,
                        "trials": int(req["trials"]),
                        "seconds": round(secs, 2),
                        "found": req.get("witness_weight"),
                        "claim": t["d_X"],
                    }
                )
                log(f"{t['slug']} n={t['n']} {kernel}: {trials:,} trials in {secs:.1f}s")
            else:
                ledger.record_error(f"calibrate {t['slug']} {kernel}", err or "zero trials")
                log(f"{t['slug']} {kernel}: ERROR {err}")
            ledger.end_experiment()
    fits = {}
    for kernel in ("plain", "deep"):
        pts = [(p["n"], p["trials"], p["seconds"]) for p in points if p["kernel"] == kernel]
        if len(pts) >= 2:
            a, b = fit_power_law(pts)
            fits[kernel] = {"a": a, "b": b}
    cal = {
        "created_at": now(),
        "host": socket.gethostname(),
        "gpu": os.environ.get("CUDA_VISIBLE_DEVICES"),
        "points": points,
        "fits": fits,
    }
    # what each rung would cost at these fits, over every target it could run
    est = {}
    stale = stale_targets(paths, targets)
    if stale:
        log(f"estimates leave out {describe_stale(stale)} entries that are no longer targets; plan skips them")
    current = [t for t in targets if t["slug"] not in stale]
    for rung, spec in RUNGS.items():
        k = kernel_of(spec["pair_depth"])
        if k not in fits:
            continue
        sel = current if rung != "C" else [t for t in current if t.get("rung_C")]
        secs = [predict_seconds(cal, k, t["n"], spec["trials"]) * 2 for t in sel]
        est[rung] = {
            "entries": len(sel),
            "gpu_hours": round(sum(secs) / 3600, 1),
            "largest_entry_hours": round(max(secs) / 3600, 2) if secs else 0,
        }
    cal["estimates"] = est
    write_json(os.path.join(paths.work, "calibration.json"), cal)
    for rung, e in est.items():
        log(
            f"rung {rung}: {e['entries']} entries, about {e['gpu_hours']:,} GPU-hours "
            f"(largest entry {e['largest_entry_hours']} h over both sides)"
        )
    return cal


# --- reading the results ----------------------------------------------------------------------
def reading_word(found, claim):
    """leader_audit's verdict words: below the claim, at it, or above it (which says nothing)."""
    if found is None or found > claim:
        return "inconclusive"
    return "refuted" if found < claim else "holds"


def collect(paths, rung, log=print):
    plan = read_json(paths.plan(rung))
    if plan is None:
        raise SystemExit(f"no plan for rung {rung}")
    entries, counts = {}, {"done": 0, "failed": 0, "claimed": 0, "open": 0}
    gpu_seconds = 0.0
    for unit in plan["units"]:
        unit_dir = paths.unit(rung, unit["id"])
        state = unit_state(unit_dir)
        counts[state] += 1
        e = entries.setdefault(unit["slug"], {"n": unit["n"], "k": unit["k"], "sides": {}})
        s = e["sides"].setdefault(
            unit["side"],
            {
                "claim": unit["claim"],
                "found": None,
                "support": None,
                "seed": None,
                "trials_at": None,
                "trials_run": 0,
                "units": 0,
                "units_done": 0,
            },
        )
        s["units"] += 1
        for a in attempts(unit_dir):
            gpu_seconds += (read_json(a) or {}).get("seconds", 0)
        if state != "done":
            continue
        r = read_json(os.path.join(unit_dir, "result.json"))
        gpu_seconds += r.get("seconds", 0)
        s["units_done"] += 1
        s["trials_run"] += r.get("trials_run", 0)
        if r.get("found") is not None and (s["found"] is None or r["found"] < s["found"]):
            s.update(
                found=r["found"],
                support=r["support"],
                seed=unit["seed"],
                trials_at=r["trials_run"],
                pair_depth=unit["pair_depth"],
                unit=unit["id"],
            )
    tally = {"refuted": 0, "holds": 0, "inconclusive": 0, "incomplete": 0}
    for slug, e in entries.items():
        complete = all(s["units_done"] == s["units"] for s in e["sides"].values())
        for s in e["sides"].values():
            s["reading"] = reading_word(s["found"], s["claim"])
        words = {s["reading"] for s in e["sides"].values()}
        e["complete"] = complete
        e["reading"] = "refuted" if "refuted" in words else ("inconclusive" if "inconclusive" in words else "holds")
        tally[e["reading"] if complete else "incomplete"] += 1
    out = {
        "campaign": CAMPAIGN_ID,
        "rung": rung,
        "collected_at": now(),
        "units": counts,
        "gpu_hours": round(gpu_seconds / 3600, 2),
        "entries_by_reading": tally,
        "entries": entries,
    }
    write_json(paths.readings(rung), out)
    log(f"rung {rung}: units {counts}; entries {tally}; {out['gpu_hours']:,} GPU-hours")
    for slug, e in sorted(entries.items(), key=lambda kv: -kv[1]["n"]):
        for side, s in e["sides"].items():
            if s["reading"] == "refuted":
                log(f"  {slug} {side}: claim {s['claim']} -> {s['found']} ({s['unit']})")
    return out


def status(paths, log=print):
    rows = {}
    for rung in RUNGS:
        plan = read_json(paths.plan(rung))
        if not plan:
            continue
        counts = {"done": 0, "failed": 0, "claimed": 0, "open": 0}
        secs, lighter = 0.0, 0
        for unit in plan["units"]:
            unit_dir = paths.unit(rung, unit["id"])
            counts[unit_state(unit_dir)] += 1
            r = read_json(os.path.join(unit_dir, "result.json"))
            if r:
                secs += r.get("seconds", 0)
                if r.get("found") is not None and r["found"] < unit["claim"]:
                    lighter += 1
            for a in attempts(unit_dir):
                secs += (read_json(a) or {}).get("seconds", 0)
        rows[rung] = {
            **counts,
            "units": len(plan["units"]),
            "gpu_hours": round(secs / 3600, 1),
            "units_below_claim": lighter,
        }
        log(f"rung {rung}: {rows[rung]}")
    if os.path.exists(paths.stop_file()):
        log("STOP is present: workers are draining")
    return rows


# --- staging revisions -------------------------------------------------------------------------
def best_per_side(paths):
    """Over every collected rung, the lightest CPU-verified logical per entry and side, where below the claim."""
    best = {}
    for rung in RUNGS:
        readings = read_json(paths.readings(rung))
        if not readings:
            continue
        for slug, e in readings["entries"].items():
            for side, s in e["sides"].items():
                if s["found"] is None or s["found"] >= s["claim"]:
                    continue
                cur = best.setdefault(slug, {}).get(side)
                if cur is None or s["found"] < cur["weight"]:
                    best[slug][side] = {
                        "weight": s["found"],
                        "support": sorted(int(q) for q in s["support"]),
                        "seed": s["seed"],
                        "trials_at": s["trials_at"],
                        "pair_depth": s.get("pair_depth", 0),
                        "rung": rung,
                        "backend": "GPU (verify/ris_gpu.py)",
                    }
    return best


def stage(paths, *, handle, date=None, apply_to=None, log=print):
    import leader_audit as la
    import revision_harvest as rh

    date = date or datetime.date.today().isoformat()
    targets = {t["slug"]: t for t in load_targets(paths)}
    rev_dir = os.path.join(paths.stage, "revisions")
    os.makedirs(rev_dir, exist_ok=True)
    rows = []
    for slug, best in sorted(best_per_side(paths).items()):
        cp = code_path(paths, slug)
        row = {
            "slug": slug,
            "sides": {s: {k: b[k] for k in ("weight", "seed", "trials_at", "rung")} for s, b in best.items()},
        }
        if not os.path.exists(cp):
            row["error"] = "entry no longer in codes/; check whether it was revised or removed since the plan"
            rows.append(row)
            log(f"{slug}: SKIPPED, {row['error']}")
            continue
        with open(cp) as f:
            doc = json.load(f)
        n = int(doc["n"])
        HX = la._rows_to_dense(doc["checks"]["X"], n)
        HZ = la._rows_to_dense(doc["checks"]["Z"], n)
        claims = rh.claims_of(doc)
        kept = {}
        for side, b in best.items():
            ok, why = la.validate_witness(n, HX, HZ, side, b["weight"], b["support"])
            if not ok:
                row.setdefault("discarded", {})[side] = why
                log(f"{slug} {side}: DISCARDED weight {b['weight']}: {why}")
                continue
            if b["weight"] >= claims.get(side, 0):
                row.setdefault("discarded", {})[side] = f"the entry now claims {claims.get(side)}; nothing to lower"
                continue
            kept[side] = b
        if not kept:
            rows.append(row)
            continue
        depths = sorted({b["pair_depth"] for b in kept.values()})
        if len(depths) == 1:
            depth_label = str(depths[0])
        else:
            depth_label = ", ".join(f"{b['pair_depth']} ({s})" for s, b in kept.items())
        new_doc = rh.revise_doc(
            doc,
            kept,
            handle=handle,
            date=date,
            trials=max(b["trials_at"] for b in kept.values()),
            pair_depth=depth_label,
            backend="GPU (verify/ris_gpu.py)",
        )
        for side, b in kept.items():
            new_doc["distance"][side]["witness_provenance"]["tool"] = (
                f"verify/ris_gpu.py recover, pair depth {b['pair_depth']}"[:80]
            )
        notes = new_doc.get("provenance", {}).get("notes", "")
        new_doc["provenance"]["notes"] = notes.replace("research/revision_harvest.py", "verify/ris_gpu.py")
        old_slug = slug
        new_slug = rh.revision_slug(paths.codes, old_slug, n, int(doc["k"]), new_doc["distance"]["d"])
        title, body, header = rh.pr_text(
            old_slug, new_slug, doc, new_doc, kept, backend="GPU (verify/ris_gpu.py)", pair_depth=depth_label
        )
        body = body.replace("research/revision_harvest.py", "verify/ris_gpu.py")
        header = header.replace("research/revision_harvest.py", "verify/ris_gpu.py")
        stem = os.path.join(rev_dir, new_slug)
        with open(stem + ".json", "w", encoding="utf-8") as f:
            f.write(rh.canonical(new_doc))
        with open(stem + ".body.md", "w", encoding="utf-8") as f:
            f.write(body)
        record = {
            "campaign": CAMPAIGN_ID,
            "old_slug": old_slug,
            "new_slug": new_slug,
            "n": n,
            "k": int(doc["k"]),
            "d_old": int(doc["distance"]["d"]),
            "d_new": int(new_doc["distance"]["d"]),
            "sides": row["sides"],
            "title": title,
            "note_header": header,
            "candidate": stem + ".json",
            "body": stem + ".body.md",
            "in_targets": slug in targets,
        }
        write_json(stem + ".revision.json", record)
        row.update(new_slug=new_slug, d_old=record["d_old"], d_new=record["d_new"], title=title)
        log(f"{slug}: {title} -> {stem}.json")
        if apply_to:
            written = rh.apply_revision(apply_to, old_slug, new_slug, new_doc, header)
            row["applied"] = [os.path.relpath(w, apply_to) for w in written]
            log("  applied: " + ", ".join(row["applied"]))
        rows.append(row)
    write_json(os.path.join(paths.stage, "stage.json"), {"campaign": CAMPAIGN_ID, "date": date, "rows": rows})
    return rows


# --- summary ----------------------------------------------------------------------------------
def summarize(paths, *, status_word=None, out=None, log=print):
    from campaign import Ledger, write_summary

    journals = sorted(glob.glob(os.path.join(paths.journals(), "*.jsonl")))
    if not journals:
        raise SystemExit("no journals yet")
    camp = load_campaign_obj(paths)
    led = Ledger.from_journal(camp, journals)
    for rung, spec in RUNGS.items():
        readings = read_json(paths.readings(rung))
        if not readings:
            continue
        held = [s for s, e in readings["entries"].items() if e["complete"] and e["reading"] == "holds"]
        if held:
            led.record_negative(
                f"rung {rung}: {len(held)} entries hold at {spec['trials']:,} trials per side",
                "the search reached the claim on both sides and found nothing lighter: "
                + ", ".join(sorted(held)[:40])
                + (" ..." if len(held) > 40 else ""),
                assumptions=[
                    f"verify/ris_gpu.py recover mode, pair depth {spec['pair_depth']}",
                    f"{spec['trials']:,} trials per side on fresh seeds",
                    "CSS entries only",
                ],
                revisit_if="a stronger searcher (a larger pair depth, an annihilator, an exact certifier) is available "
                "for these sizes",
                family=FAMILY,
            )
    summary = led.summary(status=status_word)
    path = out or os.path.join(HERE, "summary.json")
    write_summary(summary, path)
    log(f"{path}: {len(led.experiments)} experiments, spent {led.consumed()}, stop: {led.stop_reason()}")
    return summary


# --- CLI --------------------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--work-dir",
        default=os.environ.get("REFUTE_WORK_DIR", os.path.join(HERE, "work")),
        help="shared-filesystem directory for plans, units and journals (env REFUTE_WORK_DIR)",
    )
    ap.add_argument("--codes-dir", default=os.path.join(ROOT, "codes"))
    ap.add_argument("--targets", default=os.path.join(HERE, "targets.json"))
    ap.add_argument("--campaign", default=os.path.join(HERE, "campaign.json"))
    ap.add_argument("--stage-dir", default=os.path.join(ROOT, "research", "candidates", CAMPAIGN_ID))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("calibrate", help="time both kernels against n on this GPU")
    p.add_argument("--binary")
    p.add_argument("--sample", type=int, default=10)
    p.add_argument("--plain-trials", type=int, default=1_000_000)
    p.add_argument("--deep-trials", type=int, default=100_000)

    p = sub.add_parser("plan", help="write a rung's unit list")
    p.add_argument("--rung", choices=sorted(RUNGS), required=True)
    p.add_argument("--chunk-trials", type=int, help="trials per unit (default: from calibration, else 1e8)")
    p.add_argument("--max-unit-hours", type=float, default=1.5, help="target length of one unit when calibrated")
    p.add_argument("--proc-timeout", type=int, help="seconds before a unit's binary is killed (default: 4x predicted)")
    p.add_argument("--force", action="store_true")

    p = sub.add_parser("worker", help="claim and run units until none is left")
    p.add_argument("--rung", choices=sorted(RUNGS), required=True)
    p.add_argument("--binary")
    p.add_argument("--stale-minutes", type=float, default=15)
    p.add_argument("--max-units", type=int)

    sub.add_parser("status", help="progress per rung")

    p = sub.add_parser("collect", help="fold a rung's results into per-entry readings")
    p.add_argument("--rung", choices=sorted(RUNGS), required=True)

    p = sub.add_parser("stage", help="build revision candidates for every side that came down")
    p.add_argument("--handle", required=True)
    p.add_argument("--date")
    p.add_argument("--apply", dest="apply_to", help="checkout to perform the filing steps in (moves files; no git)")

    p = sub.add_parser("summarize", help="merge the journals into summary.json")
    p.add_argument("--status", choices=["completed", "paused", "abandoned", "failed", "active"])
    p.add_argument("--out")

    args = ap.parse_args(argv)
    paths = Paths(args)
    os.makedirs(paths.work, exist_ok=True)
    if args.cmd == "calibrate":
        calibrate(
            paths, binary=args.binary, sample=args.sample, plain_trials=args.plain_trials, deep_trials=args.deep_trials
        )
        update_planned_experiments(paths)
    elif args.cmd == "plan":
        plan_rung(
            paths,
            args.rung,
            chunk_trials=args.chunk_trials,
            max_unit_hours=args.max_unit_hours,
            proc_timeout=args.proc_timeout,
            force=args.force,
        )
    elif args.cmd == "worker":
        worker(paths, args.rung, binary=args.binary, stale_minutes=args.stale_minutes, max_units=args.max_units)
    elif args.cmd == "status":
        status(paths)
    elif args.cmd == "collect":
        collect(paths, args.rung)
    elif args.cmd == "stage":
        stage(paths, handle=args.handle, date=args.date, apply_to=args.apply_to)
    elif args.cmd == "summarize":
        summarize(paths, status_word=args.status, out=args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
