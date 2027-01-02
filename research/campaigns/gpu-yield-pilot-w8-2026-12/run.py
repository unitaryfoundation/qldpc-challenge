r"""Runner for gpu-yield-pilot-w8-2026-12: a GPU yield pilot over five kit samplers, then budget by yield.

Three kinds of worker share one queue on a shared filesystem, so CPU and GPU
nodes work side by side and any of them can be killed and restarted:

    screen   (CPU)  draw a batch from one arm's sampler, keep the draws inside the cell,
                    screen them at 400 trials (research/kit/search.py, ``screen``), and queue
                    each survivor the board does not dominate at its screened distance
    confirm  (GPU)  take a queued candidate through the confirmation rungs, one
                    ``verify/ris_gpu.py`` call per rung and side, and drop it as soon as a
                    found logical makes the board dominate it
    gate     (CPU)  package a confirmed candidate with its GPU witnesses
                    (``submit.make_submission``), stage it, and run
                    ``research/kit/coordination.py gate`` on it

An arm's *yield* is its gate-passed, board-advancing, submittable candidates per
GPU-hour. The allocation in ``allocation.json`` caps what each arm may spend.
It starts as the pilot (the same slice for every arm). When every arm has spent
its slice or run out of work, ``allocate`` closes the arms with no advance and
splits the next tranche over the rest in proportion to (advances + 1) / GPU-hours,
closing any arm below ``close_ratio`` of the best. The arms, the cell and
every depth are in ``arms.json``.

Subcommands, in the order a run uses them::

    run.py init                     # write the pilot allocation
    run.py screen-worker            # one per CPU core on the CPU nodes
    run.py confirm-worker           # one per GPU, CUDA_VISIBLE_DEVICES set
    run.py gate-worker --handle @you   # a few, on CPU nodes
    run.py status                   # per-arm yield table and allocation
    run.py allocate [--dry-run]     # also run by idle workers; safe to run by hand
    run.py budget <path or fingerprint>   # provenance.search_budget for ./qldpc submit --budget-json
    run.py summarize                # merge the worker journals into summary.json and yield.json

Touch ``STOP`` in the work directory to drain: every worker finishes its unit and exits.

Every distance here is a witness-backed upper bound. A drop is sound: the
dropped candidate is dominated at a distance some found logical proves, so it
is dominated at its true distance. A survivor is only a candidate until the
gate passes it. Nothing here touches ``verify/``, runs git, or opens a PR;
staged candidates go to the gitignored staging directory for a human to file.
"""

import argparse
import datetime
import glob
import json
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
for _p in (os.path.join(ROOT, "verify"), os.path.join(ROOT, "research", "kit"), os.path.join(ROOT, "research")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

CAMPAIGN_ID = "gpu-yield-pilot-w8-2026-12"
SIDES = ("X", "Z")
SCREEN_SEED_BASE = 26121801
MAX_ATTEMPTS = 3
BOARD_TTL_SECONDS = 3600
# How long a worker reuses its scan of the queue before reading every result again. The caps are
# soft: workers sharing a stale scan may overshoot a cap by what they start in this window.
SCAN_TTL_SECONDS = 180


# --- small helpers -------------------------------------------------------------------
def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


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


def screen_seed(arm_index, batch):
    """Return a batch seed no other batch uses: Ledger.merge treats (family, seed) as one piece of work."""
    return SCREEN_SEED_BASE * 10**7 + arm_index * 10**6 + batch


def gpu_seed(fingerprint, rung, side):
    """Return a seed for one confirmation step, fixed by the code, the rung and the side, and below 2**63."""
    return (int(fingerprint[:14], 16) * 8 + rung * 2 + SIDES.index(side)) % 2**63


def max_check_weight(HX, HZ):
    return int(max(max((int(r.sum()) for r in HX), default=0), max((int(r.sum()) for r in HZ), default=0)))


class Paths:
    def __init__(self, args):
        self.work = os.path.abspath(args.work_dir)
        self.codes = os.path.abspath(args.codes_dir)
        self.campaign = os.path.abspath(args.campaign)
        self.arms = os.path.abspath(args.arms)
        self.stage = os.path.abspath(args.stage_dir)

    def allocation(self):
        return os.path.join(self.work, "allocation.json")

    def batches(self, arm):
        return os.path.join(self.work, "arms", arm, "batches")

    def arm_candidates(self, arm):
        return os.path.join(self.work, "candidates", arm)

    def journals(self):
        return os.path.join(self.work, "journals")

    def stop_file(self):
        return os.path.join(self.work, "STOP")


def load_config(paths):
    cfg = read_json(paths.arms)
    if not cfg:
        raise SystemExit(f"cannot read the arm settings {paths.arms}")
    return cfg


def load_campaign_obj(paths):
    from campaign import load_campaign

    return load_campaign(paths.campaign)


def campaign_budget(paths):
    with open(paths.campaign) as f:
        budget = json.load(f)["campaign"]["budget"]
    return float(budget["gpu_hours"]), float(budget["cpu_hours"])


def journal_ledger(paths, role):
    from campaign import Ledger

    os.makedirs(paths.journals(), exist_ok=True)
    tag = "-".join(
        str(x)
        for x in (
            role,
            os.environ.get("SLURM_JOB_ID", "local"),
            os.environ.get("SLURM_PROCID", socket.gethostname()),
            os.getpid(),
        )
    )
    return Ledger(load_campaign_obj(paths), journal=os.path.join(paths.journals(), f"{tag}.jsonl")), tag


class BoardRows:
    """The board's points (search.board_points), re-read once an hour: the board moves during a weeks-long run."""

    def __init__(self, codes_dir):
        self.codes_dir = codes_dir
        self._rows, self._at = None, 0.0

    def get(self):
        if self._rows is None or time.monotonic() - self._at > BOARD_TTL_SECONDS:
            import search

            self._rows, self._at = search.board_points(self.codes_dir), time.monotonic()
        return self._rows


def dominators_at(cand, d, rows):
    import search

    return search.dominated_by({"n": cand["n"], "k": cand["k"], "d": int(d), "w": cand["w"]}, rows)


# --- claims (the same protocol as the board-deep-refute runner) ------------------------------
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


def claim_owner():
    return {
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "job": os.environ.get("SLURM_JOB_ID"),
        "task": os.environ.get("SLURM_PROCID"),
        "gpu": os.environ.get("CUDA_VISIBLE_DEVICES"),
        "at": now(),
    }


def try_claim(unit_dir, stale_minutes, name="claim"):
    """Claim a unit with an atomic mkdir; take over a claim whose heartbeat stopped."""
    os.makedirs(unit_dir, exist_ok=True)
    claim = os.path.join(unit_dir, name)
    try:
        os.mkdir(claim)
    except FileExistsError:
        if not claim_is_stale(claim, stale_minutes):
            return None
        graveyard = os.path.join(unit_dir, f"{name}.stale.{int(time.time())}.{os.getpid()}")
        try:
            os.rename(claim, graveyard)  # one taker wins the rename
            os.mkdir(claim)
        except OSError:
            return None
    write_json(os.path.join(claim, "owner.json"), claim_owner())
    return claim


def claim_is_stale(claim, stale_minutes):
    hb = os.path.join(claim, "heartbeat")
    try:
        age = time.time() - os.path.getmtime(hb if os.path.exists(hb) else claim)
    except OSError:
        return False
    return age >= stale_minutes * 60


def release(claim):
    shutil.rmtree(claim, ignore_errors=True)


class Draining:
    """SIGTERM ends the worker after releasing its claim; the previous handler comes back on exit.

    Restored on return: a handler left behind would outlive the worker in its process, and a
    child forked later (a multiprocessing pool, say) would inherit it and survive its own
    terminate().
    """

    def __init__(self):
        self.claim = None
        self._previous = None

    def _on_term(self, signum, frame):
        if self.claim:
            release(self.claim)
        raise SystemExit(128 + signum)

    def __enter__(self):
        self._previous = signal.signal(signal.SIGTERM, self._on_term)
        return self

    def __exit__(self, *exc):
        signal.signal(signal.SIGTERM, self._previous)


# --- the state on disk --------------------------------------------------------------------
def candidate_state(cdir):
    """Where a queued candidate stands.

    pending -> confirming -> dropped | failed | confirmed -> gating -> gated.
    """
    if os.path.exists(os.path.join(cdir, "gate.json")):
        return "gated"
    confirm = read_json(os.path.join(cdir, "confirm.json"))
    if confirm:
        if confirm["outcome"] != "confirmed":
            return confirm["outcome"]  # dropped or failed
        return "gating" if os.path.isdir(os.path.join(cdir, "gate-claim")) else "confirmed"
    return "confirming" if os.path.isdir(os.path.join(cdir, "claim")) else "pending"


def step_seconds(cdir):
    """Seconds of GPU time a candidate has used: its finished steps and its failed attempts."""
    secs = 0.0
    for p in glob.glob(os.path.join(cdir, "gpu", "*.json")):
        secs += (read_json(p) or {}).get("seconds", 0)
    return secs


def scan(paths, cfg):
    """Per arm: counts at every stage, CPU-hours and GPU-hours spent, and the candidates by state."""
    out = {}
    for arm in cfg["arms"]:
        row = {
            "batches": 0,
            "drawn": 0,
            "in_cell": 0,
            "screened": 0,
            "queued": 0,
            "pending": 0,
            "confirming": 0,
            "dropped": 0,
            "failed": 0,
            "confirmed": 0,
            "gating": 0,
            "gated": 0,
            "gate_passed": 0,
            "advances": 0,
            "cpu_hours": 0.0,
            "gpu_hours": 0.0,
            "advancing": [],
        }
        for b in glob.glob(os.path.join(paths.batches(arm), "*", "result.json")):
            r = read_json(b) or {}
            row["batches"] += 1
            row["drawn"] += r.get("drawn", 0)
            row["in_cell"] += r.get("in_cell", 0)
            row["screened"] += r.get("screened", 0)
            row["cpu_hours"] += r.get("seconds", 0) / 3600
        for cdir in sorted(glob.glob(os.path.join(paths.arm_candidates(arm), "*"))):
            if not os.path.exists(os.path.join(cdir, "candidate.json")):
                continue
            row["queued"] += 1
            state = candidate_state(cdir)
            row[state] += 1
            row["gpu_hours"] += step_seconds(cdir) / 3600
            gate = read_json(os.path.join(cdir, "gate.json"))
            if gate:
                row["cpu_hours"] += gate.get("seconds", 0) / 3600
                row["gate_passed"] += bool(gate.get("passed"))
                if gate.get("advance"):
                    row["advances"] += 1
                    row["advancing"].append(gate.get("staged"))
        row["gpu_hours"] = round(row["gpu_hours"], 4)
        row["cpu_hours"] = round(row["cpu_hours"], 4)
        row["in_flight"] = row["confirming"] + row["confirmed"] + row["gating"]
        out[arm] = row
    return out


class CachedScan:
    """A worker's view of ``scan``, re-read once it is SCAN_TTL_SECONDS old; the allocator always scans afresh."""

    def __init__(self, paths, ttl=None):
        self.paths, self.ttl = paths, SCAN_TTL_SECONDS if ttl is None else ttl
        self._usage, self._at = None, 0.0

    def get(self):
        if self._usage is None or time.monotonic() - self._at > self.ttl:
            self._usage, self._at = scan(self.paths, load_config(self.paths)), time.monotonic()
        return self._usage


# --- allocation -----------------------------------------------------------------------------
def smoothed_yield(row):
    """(advances + 1) / GPU-hours: the card's yield, with a floor of one GPU-hour so an idle arm is not infinite."""
    return (row["advances"] + 1) / max(row["gpu_hours"], 1.0)


def arm_settled(row, cap):
    """Return True when an arm can spend nothing more under its cap and nothing of it is still in flight."""
    if row["in_flight"]:
        return False
    gpu_spent = row["gpu_hours"] >= cap["gpu_hours_cap"]
    cpu_spent = row["cpu_hours"] >= cap["cpu_hours_cap"]
    return gpu_spent or (cpu_spent and row["pending"] == 0)


def initial_allocation(cfg):
    a = cfg["allocation"]
    return {
        "campaign": CAMPAIGN_ID,
        "phase": "pilot",
        "tranche": 0,
        "created_at": now(),
        "arms": {
            arm: {"state": "open", "gpu_hours_cap": a["pilot_gpu_hours"], "cpu_hours_cap": a["pilot_cpu_hours"]}
            for arm in cfg["arms"]
        },
        "history": [],
    }


def close_arm(alloc, arm, row, reason):
    gh = row["gpu_hours"]
    alloc["arms"][arm].update(
        state="closed",
        closed_at=now(),
        closed_in=f"{alloc['phase']} {alloc['tranche']}",
        reason=reason,
        at_close={
            k: row[k] for k in ("gpu_hours", "cpu_hours", "screened", "queued", "dropped", "gate_passed", "advances")
        },
        rate_upper_95=round(3 / gh, 6) if row["advances"] == 0 and gh > 0 else None,
    )


def decide(alloc, usage, cfg, budget):
    """Return the next allocation, or None when nothing changes yet.

    Pure: the same allocation and usage give the same answer, so a worker and an operator
    running it together agree. Arms are judged only once every open arm is settled.
    """
    open_arms = [a for a, s in alloc["arms"].items() if s["state"] == "open"]
    if alloc["phase"] == "done":
        return None
    if open_arms and not all(arm_settled(usage[a], alloc["arms"][a]) for a in open_arms):
        return None
    new = json.loads(json.dumps(alloc))
    a_cfg = cfg["allocation"]
    if new["phase"] == "pilot":
        for arm in open_arms:
            if usage[arm]["advances"] == 0:
                close_arm(new, arm, usage[arm], "no board-advancing candidate in its pilot slice")
    else:
        best = max((smoothed_yield(usage[a]) for a in open_arms), default=0.0)
        for arm in open_arms:
            y = smoothed_yield(usage[arm])
            if y < a_cfg["close_ratio"] * best:
                close_arm(
                    new,
                    arm,
                    usage[arm],
                    f"smoothed yield {y:.4g} per GPU-hour, below {a_cfg['close_ratio']} of the best ({best:.4g})",
                )
    still = [a for a, s in new["arms"].items() if s["state"] == "open"]
    gpu_budget, cpu_budget = budget
    gpu_left = gpu_budget - sum(u["gpu_hours"] for u in usage.values())
    cpu_left = cpu_budget - sum(u["cpu_hours"] for u in usage.values())
    entry = {"at": now(), "from": f"{alloc['phase']} {alloc['tranche']}", "gpu_left": round(gpu_left, 2)}
    if not still or gpu_left <= 0 or cpu_left <= 0:
        new["phase"] = "done"
        entry["to"] = "done"
        entry["why"] = "no open arm" if not still else "budget spent"
        new["history"].append(entry)
        return new
    tranche = min(a_cfg["tranche_gpu_hours"], gpu_left)
    cpu_per_gpu = cpu_left / gpu_left
    weights = {a: smoothed_yield(usage[a]) for a in still}
    total = sum(weights.values())
    new["phase"] = "commit"
    new["tranche"] = alloc["tranche"] + 1
    shares = {}
    for arm in still:
        share = tranche * weights[arm] / total
        shares[arm] = round(share, 2)
        new["arms"][arm].update(
            gpu_hours_cap=round(usage[arm]["gpu_hours"] + share, 4),
            cpu_hours_cap=round(usage[arm]["cpu_hours"] + share * cpu_per_gpu, 4),
            smoothed_yield=round(weights[arm], 6),
        )
    entry.update(to=f"commit {new['tranche']}", gpu_hours=round(tranche, 2), shares=shares)
    new["history"].append(entry)
    return new


def allocate(paths, cfg, *, dry_run=False, log=print):
    """Apply ``decide`` under a lock directory, so two idle workers do not both move the allocation."""
    alloc = read_json(paths.allocation())
    if alloc is None:
        raise SystemExit("no allocation.json; run.py init first")
    lock = os.path.join(paths.work, "allocation.lock")
    if not dry_run:
        try:
            os.mkdir(lock)
        except FileExistsError:
            if not claim_is_stale(lock, 10):
                return None
            shutil.rmtree(lock, ignore_errors=True)
            try:
                os.mkdir(lock)
            except FileExistsError:
                return None
    try:
        alloc = read_json(paths.allocation())
        new = decide(alloc, scan(paths, cfg), cfg, campaign_budget(paths))
        if new is None:
            log("allocation unchanged: an open arm still has budget or work in flight")
            return None
        last = new["history"][-1]
        log(
            f"allocation: {last['from']} -> {last['to']}"
            + (f", shares {last.get('shares')}" if "shares" in last else "")
        )
        for arm, s in new["arms"].items():
            if s["state"] == "closed" and alloc["arms"][arm]["state"] == "open":
                log(f"  closed {arm}: {s['reason']}")
        if not dry_run:
            write_json(paths.allocation(), new)
        return new
    finally:
        if not dry_run:
            shutil.rmtree(lock, ignore_errors=True)


def init(paths, cfg, *, force=False, log=print):
    if os.path.exists(paths.allocation()) and not force:
        raise SystemExit(f"{paths.allocation()} exists; pass --force to restart the allocation (work done is kept)")
    os.makedirs(paths.work, exist_ok=True)
    alloc = initial_allocation(cfg)
    write_json(paths.allocation(), alloc)
    a = cfg["allocation"]
    log(f"pilot: {len(alloc['arms'])} arms, {a['pilot_gpu_hours']} GPU-hours and {a['pilot_cpu_hours']} CPU-hours each")
    return alloc


# --- the screen ------------------------------------------------------------------------------
def draws_in_cell(gen, cfg, tally):
    """Pass on only the draws inside the cell (n range and check weight), counting the rest."""
    lo, hi = cfg["cell"]["n"]
    wmax = cfg["cell"]["max_weight"]
    for spec, HX, HZ in gen:
        tally["drawn"] += 1
        n = int(HX.shape[1])
        if not lo <= n <= hi:
            tally["outside_n"] += 1
            continue
        if max_check_weight(HX, HZ) > wmax:
            tally["outside_w"] += 1
            continue
        tally["in_cell"] += 1
        yield spec, HX, HZ


def claim_batch(paths, arm):
    """Claim the next batch number of an arm with mkdir; returns (index, dir). A dead batch keeps its number."""
    root = paths.batches(arm)
    os.makedirs(root, exist_ok=True)
    i = len(os.listdir(root))
    while True:
        d = os.path.join(root, f"{i:06d}")
        try:
            os.mkdir(d)
            return i, d
        except FileExistsError:
            i += 1


def run_batch(paths, cfg, arm, board, ledger, log=print):
    import search

    spec_cfg, scr = cfg["arms"][arm], cfg["screen"]
    batch, bdir = claim_batch(paths, arm)
    seed = screen_seed(spec_cfg["index"], batch)
    sampler = getattr(search, spec_cfg["sampler"])
    kwargs = {k: tuple(v) if isinstance(v, list) else v for k, v in spec_cfg["kwargs"].items()}
    tally = {"drawn": 0, "outside_n": 0, "outside_w": 0, "in_cell": 0}
    audit = {}
    t0, started = time.monotonic(), now()
    params = {"arm": arm, "batch": batch, "sampler": spec_cfg["sampler"], "screen_trials": scr["trials"]}
    ledger.start_experiment(spec_cfg["family"], seed=seed, params=params, note=f"{arm} batch {batch}")
    try:
        gen = draws_in_cell(sampler(scr["batch_draws"], seed=seed, **kwargs), cfg, tally)
        recs = search.screen(
            gen,
            min_k=scr["min_k"],
            trials=scr["trials"],
            seed=seed,
            backend=scr["backend"],
            # the gate's dedup index over the repository's board; "drop" unless the arm settings say otherwise
            board=scr.get("board", "drop"),
            dominated="drop",
            board_rows=board.get(),
            keep_matrices=True,
            audit=audit,
        )
    except Exception as e:  # noqa: BLE001 - a crashed batch is an error row, never a negative
        seconds = time.monotonic() - t0
        write_json(
            os.path.join(bdir, "result.json"),
            {
                "arm": arm,
                "batch": batch,
                "seed": seed,
                "status": "error",
                "error": f"{type(e).__name__}: {e}",
                "seconds": seconds,
                **tally,
            },
        )
        ledger.spend(cpu_hours=seconds / 3600)
        ledger.record_error(
            f"{arm} batch {batch} ({socket.gethostname()} pid {os.getpid()})", f"{type(e).__name__}: {e}"
        )
        ledger.end_experiment()
        log(f"{arm} batch {batch}: ERROR {type(e).__name__}: {e}")
        return None
    queued, repeats = [], 0
    for rec in recs:
        cdir = os.path.join(paths.arm_candidates(arm), rec["fingerprint"])
        try:
            os.makedirs(cdir)
        except FileExistsError:
            repeats += 1  # an earlier batch queued the same code
            continue
        cand = {
            "arm": arm,
            "family": spec_cfg["family"],
            "batch": batch,
            "batch_seed": seed,
            "fingerprint": rec["fingerprint"],
            "spec": rec["spec"],
            "n": rec["n"],
            "k": rec["k"],
            "d_screen": rec["d"],
            "w": rec["w"],
            "efficiency": rec["efficiency"],
            "screen_trials": scr["trials"],
            "witness": rec.get("witness"),
            "checks": rec["checks"],
            "queued_at": now(),
        }
        write_json(os.path.join(cdir, "candidate.json"), cand)
        queued.append(rec["fingerprint"])
        log(f"{arm} batch {batch}: queued [[{rec['n']},{rec['k']},{rec['d']}]] w={rec['w']} {rec['fingerprint'][:12]}")
    seconds = time.monotonic() - t0
    screened = int(audit.get("screened", 0))
    result = {
        "arm": arm,
        "batch": batch,
        "seed": seed,
        "status": "ok",
        "started": started,
        "finished": now(),
        "seconds": round(seconds, 2),
        "host": socket.gethostname(),
        **tally,
        "screened": screened,
        "prepass": {k: v for k, v in audit.items() if isinstance(v, int)},
        "queued": queued,
        "repeats": repeats,
    }
    write_json(os.path.join(bdir, "result.json"), result)
    ledger.spend(cpu_hours=seconds / 3600, candidates_screened=screened)
    best = recs[0] if recs else None
    if screened:
        ledger.record_screen(
            trials=scr["trials"],
            d=best["d"] if best else None,
            backend=scr["backend"],
            n=best["n"] if best else None,
            k=best["k"] if best else None,
        )
        ledger.record_verdict("not_run")
    ledger.end_experiment(empty_ok=True)
    log(
        f"{arm} batch {batch}: {tally['drawn']} drawn, {tally['in_cell']} in cell, {screened} screened, "
        f"{len(queued)} queued, {seconds:.0f}s"
    )
    return result


def screen_choice(paths, cfg, alloc, usage):
    """Return the open arm with the most CPU left in proportion, among those with budget and a short GPU queue."""
    best, best_frac = None, None
    for arm, cap in alloc["arms"].items():
        if cap["state"] != "open":
            continue
        u = usage[arm]
        if u["cpu_hours"] >= cap["cpu_hours_cap"] or u["gpu_hours"] >= cap["gpu_hours_cap"]:
            continue
        if u["pending"] >= cfg["screen"]["max_backlog"]:
            continue
        frac = u["cpu_hours"] / max(cap["cpu_hours_cap"], 1e-9)
        if best is None or frac < best_frac:
            best, best_frac = arm, frac
    return best


# --- the GPU confirmation ----------------------------------------------------------------------
def gpu_input(cdir, cand, d):
    """Write the document ris_gpu.py reads: the checks, and a claim per side (only reported back, never searched)."""
    path = os.path.join(cdir, "gpu-input.json")
    if not os.path.exists(path):
        write_json(
            path,
            {
                "n": cand["n"],
                "k": cand["k"],
                "checks": cand["checks"],
                "distance": {"X": {"value": int(d)}, "Z": {"value": int(d)}, "d": int(d)},
            },
        )
    return path


def run_ris(code_file, side, trials, seed, pair_depth, out_dir, proc_timeout, binary):
    """One ris_gpu.py call on one side. Returns (request entry or None, ok, error text)."""
    import ris_gpu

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
    if not receipt.get("ok") or not req.get("cpu_verified"):
        return req, False, "receipt not ok: missing output or an operator failed CPU verification"
    return req, True, None


def lightest(cand, cdir):
    """Return the lightest verified logical per side so far: the screen's witness and every finished GPU step."""
    best = {}
    w = cand.get("witness")
    if w and w.get("side") in SIDES:
        best[w["side"]] = {
            "weight": int(w["weight"]),
            "support": sorted(int(q) for q in w["support"]),
            "source": "screen",
        }
    for p in sorted(glob.glob(os.path.join(cdir, "gpu", "R*.json"))):
        s = read_json(p) or {}
        if s.get("status") != "ok" or s.get("found") is None:
            continue
        cur = best.get(s["side"])
        if cur is None or s["found"] < cur["weight"]:
            best[s["side"]] = {"weight": s["found"], "support": s["support"], "source": os.path.basename(p)[:-5]}
    return best


def current_d(cand, best):
    return min([cand["d_screen"]] + [b["weight"] for b in best.values()])


def confirm_candidate(paths, cfg, cdir, *, binary, board, ledger, log=print):
    """Run the rungs on one claimed candidate; write confirm.json when it is decided or has failed."""
    cand = read_json(os.path.join(cdir, "candidate.json"))
    conf = cfg["confirm"]
    os.makedirs(os.path.join(cdir, "gpu"), exist_ok=True)
    for r, rung in enumerate(conf["rungs"], start=1):
        for side in SIDES:
            step = os.path.join(cdir, "gpu", f"R{r}{side}.json")
            if os.path.exists(step):
                continue
            best = lightest(cand, cdir)
            d_now = current_d(cand, best)
            fails = sorted(glob.glob(os.path.join(cdir, "gpu", f"attempt-R{r}{side}-*.json")))
            if len(fails) >= MAX_ATTEMPTS:
                write_json(
                    os.path.join(cdir, "confirm.json"),
                    {
                        "outcome": "failed",
                        "at": now(),
                        "step": f"R{r}{side}",
                        "reason": (read_json(fails[-1]) or {}).get("error"),
                    },
                )
                return "failed"
            seed = gpu_seed(cand["fingerprint"], r, side)
            t0, started = time.monotonic(), now()
            req, ok, err = run_ris(
                gpu_input(cdir, cand, d_now),
                side,
                rung["trials"],
                seed,
                rung["pair_depth"],
                os.path.join(cdir, "gpu", f"try-R{r}{side}-{len(fails) + 1}"),
                int(conf["proc_timeout_hours"] * 3600),
                binary,
            )
            seconds = time.monotonic() - t0
            row = {
                "rung": r,
                "side": side,
                "seed": seed,
                "trials": rung["trials"],
                "pair_depth": rung["pair_depth"],
                "started": started,
                "finished": now(),
                "seconds": round(seconds, 2),
                "host": socket.gethostname(),
                "gpu": os.environ.get("CUDA_VISIBLE_DEVICES"),
            }
            params = {
                "arm": cand["arm"],
                "fingerprint": cand["fingerprint"],
                "rung": r,
                "side": side,
                "trials": rung["trials"],
            }
            ledger.start_experiment(
                cand["family"],
                seed=seed if ok else None,
                params=params,
                note=f"{cand['arm']} {cand['fingerprint'][:12]} R{r}{side}",
            )
            ledger.spend(gpu_hours=seconds / 3600)
            if not ok:
                row.update(status="error", error=err, attempt=len(fails) + 1)
                write_json(os.path.join(cdir, "gpu", f"attempt-R{r}{side}-{len(fails) + 1}.json"), row)
                ledger.record_error(
                    f"{cand['fingerprint'][:12]} R{r}{side} attempt {row['attempt']} "
                    f"({row['host']} pid {os.getpid()} at {row['finished']})",
                    err,
                )
                ledger.end_experiment()
                log(f"{cand['arm']} {cand['fingerprint'][:12]} R{r}{side}: ERROR {err}")
                return "error"
            row.update(
                status="ok",
                trials_run=int(req.get("trials") or 0),
                found=req["witness_weight"],
                support=sorted(int(q) for q in req["operator_support"]),
            )
            write_json(step, row)
            d_after = current_d(cand, lightest(cand, cdir))
            doms = dominators_at(cand, d_after, board.get())
            ledger.record_screen(
                trials=max(1, row["trials_run"]), d=row["found"], backend="gpu", rung=r, n=cand["n"], k=cand["k"]
            )
            ledger.record_verdict("dominated" if doms else "not_run")
            ledger.end_experiment()
            log(
                f"{cand['arm']} {cand['fingerprint'][:12]} R{r}{side}: found {row['found']}, "
                f"d now {d_after}, {seconds:.0f}s" + (" DOMINATED" if doms else "")
            )
            if doms:
                write_json(
                    os.path.join(cdir, "confirm.json"),
                    {"outcome": "dropped", "at": now(), "d": d_after, "after": f"R{r}{side}", "dominated_by": doms},
                )
                return "dropped"
    best = lightest(cand, cdir)
    per_rung = []
    for r in range(1, len(conf["rungs"]) + 1):
        found = [(read_json(os.path.join(cdir, "gpu", f"R{r}{s}.json")) or {}).get("found") for s in SIDES]
        per_rung.append(min(f for f in found if f is not None))
    write_json(
        os.path.join(cdir, "confirm.json"),
        {
            "outcome": "confirmed",
            "at": now(),
            "d": current_d(cand, best),
            "sides": best,
            "per_rung_d": per_rung,
            "flat": len(set(per_rung)) == 1,
        },
    )
    return "confirmed"


def confirm_choice(paths, alloc, usage):
    """Pending candidates of arms with GPU budget left: the arm furthest under its cap first, then by efficiency."""
    order = []
    for arm, cap in alloc["arms"].items():
        if cap["state"] != "open" or usage[arm]["gpu_hours"] >= cap["gpu_hours_cap"]:
            continue
        frac = usage[arm]["gpu_hours"] / max(cap["gpu_hours_cap"], 1e-9)
        for cdir in glob.glob(os.path.join(paths.arm_candidates(arm), "*")):
            if candidate_state(cdir) not in ("pending", "confirming"):
                continue
            cand = read_json(os.path.join(cdir, "candidate.json"))
            if cand:
                order.append((frac, -cand["efficiency"], cand["fingerprint"], cdir))
    return [c[-1] for c in sorted(order)]


# --- the gate ------------------------------------------------------------------------------------
def gate_candidate(paths, cfg, cdir, *, handle, model, ledger, log=print):
    """Package a confirmed candidate with its witnesses, stage it, gate it, and write gate.json."""
    import numpy as np
    import submit
    from coordination import PreflightFailure, unique_path, verdict_path

    cand = read_json(os.path.join(cdir, "candidate.json"))
    conf = read_json(os.path.join(cdir, "confirm.json"))
    n = cand["n"]
    HX = np.zeros((len(cand["checks"]["X"]), n), dtype=np.int8)
    HZ = np.zeros((len(cand["checks"]["Z"]), n), dtype=np.int8)
    for i, row in enumerate(cand["checks"]["X"]):
        HX[i, row] = 1
    for i, row in enumerate(cand["checks"]["Z"]):
        HZ[i, row] = 1
    sx, sz = conf["sides"]["X"], conf["sides"]["Z"]
    gpu_trials = sum(r["trials"] for r in cfg["confirm"]["rungs"])
    t0 = time.monotonic()
    result = {"at": now(), "host": socket.gethostname(), "arm": cand["arm"], "passed": False, "advance": False}
    params = {"arm": cand["arm"], "fingerprint": cand["fingerprint"], "step": "gate"}
    ledger.start_experiment(cand["family"], params=params, note=f"{cand['arm']} {cand['fingerprint'][:12]} gate")
    try:
        doc = submit.make_submission(
            HX,
            HZ,
            name=f"{cand['arm']} candidate [[{n},{cand['k']},{min(sx['weight'], sz['weight'])}]]",
            construction=(
                f"research/kit/search.py::{cfg['arms'][cand['arm']]['sampler']} draw, "
                f"spec {json.dumps(cand['spec'], sort_keys=True)}"
            )[:2000],
            authors=[handle],
            family=cand["family"],
            witnesses=(sx["weight"], sx["support"], sz["weight"], sz["support"]),
            trials=gpu_trials,
            model=model,
        )
        os.makedirs(paths.stage, exist_ok=True)
        path = unique_path(os.path.join(paths.stage, f"{n}-{doc['k']}-{doc['distance']['d']}.json"), doc)
        submit.save_submission(doc, path, spec=cand["spec"])
    except PreflightFailure as e:
        result.update(outcome="preflight_failed", reason=str(e))
        doc, path = None, None
    except Exception as e:  # noqa: BLE001 - recorded, never silently dropped
        result.update(outcome="error", reason=f"{type(e).__name__}: {e}")
        doc, path = None, None
    if path:
        # gate.command replaces the gate only in the runner's own tests; a run leaves it out
        cmd = list(
            cfg["gate"].get("command")
            or [sys.executable, os.path.join(ROOT, "research", "kit", "coordination.py"), "gate"]
        )
        cmd.append(path)
        if cfg["gate"].get("trials"):
            cmd += ["--trials", str(int(cfg["gate"]["trials"]))]
        try:
            proc = subprocess.run(  # noqa: PLW1510 - the exit code is one of several things read below
                cmd, capture_output=True, text=True, timeout=int(cfg["gate"]["timeout_hours"] * 3600), cwd=ROOT
            )
            rc, tail = proc.returncode, (proc.stderr or "")[-2000:]
        except subprocess.TimeoutExpired:
            rc, tail = None, "gate exceeded its timeout"
        record = read_json(verdict_path(path))
        result.update(staged=path, gate_exit=rc, gate_log_tail=tail)
        if record is None:
            result.update(outcome="no_verdict")
        else:
            novelty = (record.get("gates") or {}).get("novelty") or {}
            deep = record.get("deep_verify") or {}
            result.update(
                outcome="gated",
                passed=bool(record.get("passed")),
                submittable=bool(record.get("submittable")),
                board_advancing=bool(novelty.get("board_advancing")),
                dominated_by=list(novelty.get("dominated_by") or []),
                corrected_d=deep.get("corrected_d"),
                verdict=verdict_path(path),
            )
            result["advance"] = result["passed"] and result["submittable"] and result["board_advancing"]
            if result["passed"]:
                ledger.record_candidate(doc, record, advanced_frontier=result["advance"])
    seconds = time.monotonic() - t0
    result["seconds"] = round(seconds, 2)
    ledger.spend(cpu_hours=seconds / 3600)
    if result["outcome"] == "gated":
        word = (
            "passed"
            if result["advance"]
            else ("dominated" if result["passed"] and result["submittable"] else "refuted")
        )
        ledger.record_verdict(word)
    else:
        ledger.record_error(
            f"{cand['fingerprint'][:12]} gate ({socket.gethostname()} pid {os.getpid()} at {now()})",
            result.get("reason") or result["outcome"],
        )
    ledger.end_experiment()
    write_json(os.path.join(cdir, "gate.json"), result)
    log(
        f"{cand['arm']} {cand['fingerprint'][:12]} gate: {result['outcome']}"
        + (
            f", passed {result['passed']}, advancing {result.get('board_advancing')}, "
            f"submittable {result.get('submittable')}"
            if result["outcome"] == "gated"
            else ""
        )
        + (f" -> {path}" if path else "")
    )
    return result


def gate_choice(paths, cfg):
    out = []
    for arm in cfg["arms"]:
        for cdir in glob.glob(os.path.join(paths.arm_candidates(arm), "*")):
            if candidate_state(cdir) in ("confirmed", "gating"):
                out.append(cdir)
    return sorted(out)


# --- workers -----------------------------------------------------------------------------------
def worker_loop(paths, role, step, *, idle_exit_minutes, poll_seconds, max_units, log=print):
    """Run ``step`` until STOP, ``max_units`` units, or ``idle_exit_minutes`` without work.

    ``step`` returns True when it did a unit and False when it found none. An idle worker
    tries ``allocate`` before it sleeps, so a phase ends without an operator.
    """
    cfg = load_config(paths)
    done, idle_since = 0, None
    while True:
        if os.path.exists(paths.stop_file()):
            log("STOP present; draining")
            break
        if max_units is not None and done >= max_units:
            break
        alloc = read_json(paths.allocation())
        if alloc is None:
            raise SystemExit("no allocation.json; run.py init first")
        if alloc["phase"] == "done" and role != "gate":
            log("allocation phase is done; nothing more to spend")
            break
        if step(cfg, alloc):
            done, idle_since = done + 1, None
            continue
        if role != "gate":
            allocate(paths, cfg, log=lambda *_: None)
        idle_since = idle_since or time.monotonic()
        if time.monotonic() - idle_since >= idle_exit_minutes * 60:
            log(f"idle for {idle_exit_minutes} min; exiting")
            break
        time.sleep(poll_seconds)
    log(f"{role} worker: {done} units")
    return done


def screen_worker(paths, *, idle_exit_minutes=30, poll_seconds=60, max_units=None, log=print):
    ledger, _ = journal_ledger(paths, "screen")
    board = BoardRows(paths.codes)
    usage = CachedScan(paths)

    def step(cfg, alloc):
        arm = screen_choice(paths, cfg, alloc, usage.get())
        if arm is None:
            return False
        run_batch(paths, cfg, arm, board, ledger, log=log)
        return True

    with Draining():
        return worker_loop(
            paths,
            "screen",
            step,
            idle_exit_minutes=idle_exit_minutes,
            poll_seconds=poll_seconds,
            max_units=max_units,
            log=log,
        )


def confirm_worker(
    paths, *, binary=None, stale_minutes=15, idle_exit_minutes=30, poll_seconds=60, max_units=None, log=print
):
    import ris_gpu

    binary = ris_gpu.find_binary(binary)
    ledger, _ = journal_ledger(paths, "confirm")
    board = BoardRows(paths.codes)
    usage = CachedScan(paths)

    with Draining() as drain:

        def step(cfg, alloc):
            for cdir in confirm_choice(paths, alloc, usage.get()):
                claim = try_claim(cdir, stale_minutes)
                if not claim:
                    continue
                drain.claim = claim
                try:
                    if candidate_state(cdir) != "confirming":
                        continue  # decided by a stale owner after all
                    with Heartbeat(claim):
                        confirm_candidate(paths, cfg, cdir, binary=binary, board=board, ledger=ledger, log=log)
                    return True
                finally:
                    release(claim)
                    drain.claim = None
            return False

        return worker_loop(
            paths,
            "confirm",
            step,
            idle_exit_minutes=idle_exit_minutes,
            poll_seconds=poll_seconds,
            max_units=max_units,
            log=log,
        )


def gate_worker(
    paths, *, handle, model=None, stale_minutes=30, idle_exit_minutes=30, poll_seconds=60, max_units=None, log=print
):
    ledger, _ = journal_ledger(paths, "gate")

    with Draining() as drain:

        def step(cfg, alloc):
            for cdir in gate_choice(paths, cfg):
                claim = try_claim(cdir, stale_minutes, name="gate-claim")
                if not claim:
                    continue
                drain.claim = claim
                try:
                    if os.path.exists(os.path.join(cdir, "gate.json")):
                        continue
                    with Heartbeat(claim):
                        gate_candidate(paths, cfg, cdir, handle=handle, model=model, ledger=ledger, log=log)
                    return True
                finally:
                    release(claim)
                    drain.claim = None
            return False

        return worker_loop(
            paths,
            "gate",
            step,
            idle_exit_minutes=idle_exit_minutes,
            poll_seconds=poll_seconds,
            max_units=max_units,
            log=log,
        )


# --- reading the run ------------------------------------------------------------------------------
def yield_table(paths, cfg):
    alloc = read_json(paths.allocation()) or initial_allocation(cfg)
    usage = scan(paths, cfg)
    rows = {}
    for arm, u in usage.items():
        cap = alloc["arms"].get(arm, {})
        rows[arm] = {
            **{k: v for k, v in u.items() if k != "advancing"},
            "state": cap.get("state"),
            "gpu_hours_cap": cap.get("gpu_hours_cap"),
            "cpu_hours_cap": cap.get("cpu_hours_cap"),
            "smoothed_yield": round(smoothed_yield(u), 6),
            "gpu_hours_per_advance": round(u["gpu_hours"] / u["advances"], 3) if u["advances"] else None,
            "advancing": u["advancing"],
        }
    return {
        "campaign": CAMPAIGN_ID,
        "at": now(),
        "phase": alloc["phase"],
        "tranche": alloc["tranche"],
        "arms": rows,
        "history": alloc["history"],
    }


def status(paths, log=print):
    cfg = load_config(paths)
    table = yield_table(paths, cfg)
    log(f"phase {table['phase']} {table['tranche']}")
    cols = (
        "state",
        "screened",
        "queued",
        "pending",
        "dropped",
        "confirmed",
        "gated",
        "advances",
        "gpu_hours",
        "gpu_hours_cap",
        "cpu_hours",
        "cpu_hours_cap",
    )
    log("arm".ljust(14) + "".join(c[:12].rjust(13) for c in cols))
    for arm, r in table["arms"].items():
        cells = []
        for c in cols:
            v = r.get(c)
            cells.append((f"{v:.1f}" if isinstance(v, float) else str(v)).rjust(13))
        log(arm.ljust(14) + "".join(cells))
    if os.path.exists(paths.stop_file()):
        log("STOP is present: workers are draining")
    return table


def find_candidate(paths, cfg, ref):
    """Return a candidate's directory, found by fingerprint prefix or by its staged path."""
    for arm in cfg["arms"]:
        for cdir in glob.glob(os.path.join(paths.arm_candidates(arm), "*")):
            gate = read_json(os.path.join(cdir, "gate.json")) or {}
            if os.path.basename(cdir).startswith(ref) or (
                gate.get("staged") and os.path.abspath(ref) == gate["staged"]
            ):
                return cdir
    raise SystemExit(f"no candidate matches {ref!r}")


def search_budget(paths, ref):
    """provenance.search_budget for a staged candidate: its arm's spend so far, amortized over the arm's advances."""
    cfg = load_config(paths)
    cdir = find_candidate(paths, cfg, ref)
    cand = read_json(os.path.join(cdir, "candidate.json"))
    u = scan(paths, cfg)[cand["arm"]]
    per = max(1, u["advances"])
    return {
        "candidates_screened": int(round(u["screened"] / per)),
        "ris_trials_per_side": int(sum(r["trials"] for r in cfg["confirm"]["rungs"])),
        "cpu_hours": round(u["cpu_hours"] / per, 2),
        "gpu_hours": round(u["gpu_hours"] / per, 2),
        "tool": "research/kit/search.py screen + verify/ris_gpu.py (campaign gpu-yield-pilot-w8-2026-12)",
        "notes": (
            f"the {cand['arm']} arm's spend up to this code, divided by its {u['advances']} board-advancing "
            f"code(s): {u['screened']} screened, {u['gpu_hours']:.1f} GPU-hours, {u['cpu_hours']:.1f} CPU-hours"
        )[:1000],
    }


def summarize(paths, *, status_word=None, out=None, log=print):
    from campaign import Ledger, write_summary

    cfg = load_config(paths)
    journals = sorted(glob.glob(os.path.join(paths.journals(), "*.jsonl")))
    if not journals:
        raise SystemExit("no journals yet")
    led = Ledger.from_journal(load_campaign_obj(paths), journals)
    table = yield_table(paths, cfg)
    alloc = read_json(paths.allocation()) or {}
    scr, conf = cfg["screen"], cfg["confirm"]
    lo, hi = cfg["cell"]["n"]
    for arm, cap in alloc.get("arms", {}).items():
        if cap.get("state") != "closed":
            continue
        at = cap.get("at_close", {})
        bound = cap.get("rate_upper_95")
        led.record_negative(
            f"{arm} arm closed: {cap['reason']}",
            f"{at.get('screened', 0)} screened, {at.get('queued', 0)} sent to the GPU, "
            f"{at.get('dropped', 0)} dropped there, "
            f"{at.get('gate_passed', 0)} gate-passed, {at.get('advances', 0)} board-advancing, "
            f"{at.get('gpu_hours', 0):.1f} GPU-hours, {at.get('cpu_hours', 0):.1f} CPU-hours"
            + (f"; rate below {bound:.4g} board-advancing codes per GPU-hour at 95% (rule of three)" if bound else ""),
            assumptions=[
                f"research/kit/search.py::{cfg['arms'][arm]['sampler']} with "
                + json.dumps(cfg["arms"][arm]["kwargs"], sort_keys=True),
                f"cell {cfg['cell']['name']}, n {lo} to {hi}, check weight <= {cfg['cell']['max_weight']}",
                f"CPU screen at {scr['trials']} trials, min k {scr['min_k']}; only candidates the board "
                "did not dominate at the screened d went on",
                "GPU confirmation with verify/ris_gpu.py recover mode: "
                + ", ".join(f"{r['trials']:,} trials per side at pair depth {r['pair_depth']}" for r in conf["rungs"]),
            ],
            revisit_if="a change to the sampler (larger groups, designed k, another weight split) "
            "or a cheaper confirmation at this n",
            family=cfg["arms"][arm]["family"],
            params={"arm": arm},
        )
    summary = led.summary(status=status_word)
    path = out or os.path.join(HERE, "summary.json")
    write_summary(summary, path)
    write_json(os.path.join(os.path.dirname(path), "yield.json"), table)
    log(f"{path}: {len(led.experiments)} experiments, spent {led.consumed()}, stop: {led.stop_reason()}")
    return summary


# --- CLI ----------------------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--work-dir",
        default=os.environ.get("YIELD_WORK_DIR", os.path.join(HERE, "work")),
        help="shared-filesystem directory for the queue, allocation and journals (env YIELD_WORK_DIR)",
    )
    ap.add_argument(
        "--codes-dir", default=os.path.join(ROOT, "codes"), help="the board the screen and the GPU drop against"
    )
    ap.add_argument("--campaign", default=os.path.join(HERE, "campaign.json"))
    ap.add_argument("--arms", default=os.path.join(HERE, "arms.json"))
    ap.add_argument("--stage-dir", default=os.path.join(ROOT, "research", "candidates", CAMPAIGN_ID))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="write the pilot allocation")
    p.add_argument("--force", action="store_true")

    def loop_args(p, stale=None):
        p.add_argument("--idle-exit-minutes", type=float, default=30)
        p.add_argument("--poll-seconds", type=float, default=60)
        p.add_argument("--max-units", type=int)
        if stale is not None:
            p.add_argument("--stale-minutes", type=float, default=stale)

    loop_args(sub.add_parser("screen-worker", help="CPU: draw, screen and queue batches"))
    p = sub.add_parser("confirm-worker", help="GPU: confirm queued candidates")
    p.add_argument("--binary")
    loop_args(p, stale=15)
    p = sub.add_parser("gate-worker", help="CPU: package, stage and gate confirmed candidates")
    p.add_argument(
        "--handle",
        default=os.environ.get("YIELD_HANDLE"),
        help="the @handle the staged candidates are authored under (env YIELD_HANDLE)",
    )
    p.add_argument(
        "--model",
        default=os.environ.get("YIELD_MODEL"),
        help="provenance.model, named to a version (env YIELD_MODEL); omitted when not given",
    )
    loop_args(p, stale=30)

    sub.add_parser("status", help="per-arm yield table and allocation")
    p = sub.add_parser("allocate", help="close arms and split the next tranche, when every open arm is settled")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("budget", help="print provenance.search_budget for a staged candidate")
    p.add_argument("ref", help="the staged candidate's path, or a fingerprint prefix")
    p = sub.add_parser("summarize", help="merge the journals into summary.json and yield.json")
    p.add_argument("--status", choices=["completed", "paused", "abandoned", "failed", "active"])
    p.add_argument("--out")

    args = ap.parse_args(argv)
    paths = Paths(args)
    os.makedirs(paths.work, exist_ok=True)
    loop = {k: getattr(args, k) for k in ("idle_exit_minutes", "poll_seconds", "max_units") if hasattr(args, k)}
    if args.cmd == "init":
        init(paths, load_config(paths), force=args.force)
    elif args.cmd == "screen-worker":
        screen_worker(paths, **loop)
    elif args.cmd == "confirm-worker":
        confirm_worker(paths, binary=args.binary, stale_minutes=args.stale_minutes, **loop)
    elif args.cmd == "gate-worker":
        if not args.handle:
            raise SystemExit(
                "gate-worker needs --handle @you (or YIELD_HANDLE): staged candidates are authored under it"
            )
        gate_worker(paths, handle=args.handle, model=args.model, stale_minutes=args.stale_minutes, **loop)
    elif args.cmd == "status":
        status(paths)
    elif args.cmd == "allocate":
        allocate(paths, load_config(paths), dry_run=args.dry_run)
    elif args.cmd == "budget":
        print(json.dumps(search_budget(paths, args.ref), indent=1))
    elif args.cmd == "summarize":
        summarize(paths, status_word=args.status, out=args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
