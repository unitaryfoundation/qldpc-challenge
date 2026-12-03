#!/usr/bin/env python3
r"""Dry run of a code-level Sisyphus stage for the refutation gate: what it would catch, and what it would cost.

The gate searches a changed CSS entry for a logical lighter than its claimed
distance with structural stages (stabilizer words, circulant blocks, orbit
folds) and random information sets (gate_changed.py, stages 0 to 2). Sisyphus
(sisyphus-qec, pinned in the `research` extra) is wired into the circuit tier
only. This script measures the same search on code distances outside the
gate, the way sisyphus_circuit_sweep.py did for circuits, on two sets:

    recall   every distance correction on the board since a date, read from
             git history: the entry as it stood before the correction, with
             the d a lighter logical was later found under. Each side the
             correction took below that d is searched for a fixed time on
             several seeds, and the record keeps when the search first held
             a logical below it. The gate's own structural stages, and on
             request its random-information-set battery, can be run on the
             same old entry, so the record says what the gate catches today
             without the new stage.
    sweep    the current board: each open side is searched for the time the
             budget rule gives the entry, stopping only below the entry's d,
             and the record keeps the cost (wall time, set-up, memory),
             whether the search reached the side's recorded value at all,
             and every logical it found below a recorded value.

The budget rule under test gives each side CAP_PER_WEIGHT seconds per unit of
the d it searches below, between CAP_MIN and CAP_MAX seconds. The recall runs
use CAP_MAX for every side, so any rule with a cap up to CAP_MAX can be
scored from the recorded times afterwards.

A search runs in a process group of its own. Its statuses are ok, refuted (a
logical below the target that heuristic_distance._valid_logical accepts),
side (a validated logical below the side's recorded value that does not go
below the entry's d), rejected (a lighter proposal that check refuses), crash
and timeout. Nothing here edits codes/; a refuted entry is corrected through
the usual distance-revision route with the witness the record holds.

    uv run --frozen --extra research python research/audits/sisyphus_code_sweep.py recall-set \
        --since 2026-10-01 --out RECALL.json --docs-dir DOCS
    uv run --frozen --extra research python research/audits/sisyphus_code_sweep.py recall \
        --set RECALL.json --docs-dir DOCS --seeds 0-4 --shard 0/8 --out recall-0.json
    uv run --frozen --extra research python research/audits/sisyphus_code_sweep.py recall \
        --set RECALL.json --docs-dir DOCS --seeds "" --gate-seed 1 [--battery] --out gate.json
    uv run --frozen --extra research python research/audits/sisyphus_code_sweep.py sweep \
        --shard 0/8 --out sweep-0.json
    uv run --frozen python research/audits/sisyphus_code_sweep.py report RECORD.json [RECORD.json ...] \
        [--out MERGED.json]

Records are resumable: what is already in --out is skipped. Timings are those
of the machine in the record's `host`; --cpus pins a run to a set of cores so
that several runs on one machine each see a CI-sized share of it.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "verify"))
sys.path.insert(0, HERE)
import heuristic_distance as H  # noqa: E402
import numpy as np  # noqa: E402
from sisyphus_circuit_sweep import (  # noqa: E402
    KB_PER_GB,
    _quantiles,
    group_memory,
    host,
    kill_group,
    load_record,
    save_record,
    shard,
)

CODES = os.path.join(ROOT, "codes")
SIDES = ("X", "Z")
MARKER = "SISYPHUS_CODE "
# Steps never bind; the wall-clock limit does.
MAX_STEPS = 10**9
# The budget rule under test: seconds per side per unit of the d searched below, and its bounds.
CAP_PER_WEIGHT, CAP_MIN, CAP_MAX = 2.0, 5.0, 120.0
# Rules the recall summary scores next to it: a flat cap in seconds per side.
FLAT_CAPS = (30.0, 60.0, 120.0)
D_BANDS = ((1, 9), (10, 19), (20, 29), (30, 39), (40, 59), (60, 10**6))
N_BANDS = ((0, 99), (100, 249), (250, 499), (500, 10**6))
DROP_BANDS = ((1, 1), (2, 2), (3, 5), (6, 10**6))  # how far below the old d the correction went


def cap_seconds(below):
    """Return the search time the budget rule gives one side of an entry searched below `below`."""
    return min(CAP_MAX, max(CAP_MIN, CAP_PER_WEIGHT * float(below)))


def side_matrices(doc, side):
    """Return (ker, row): logicals of `side` lie in ker(ker) and outside rowspace(row)."""
    n = doc["n"]
    HX, HZ = H._matrix(doc["checks"]["X"], n), H._matrix(doc["checks"]["Z"], n)
    return (HZ, HX) if side == "X" else (HX, HZ)


def is_css(doc):
    """Report whether doc is a CSS entry with both check sets."""
    checks = doc.get("checks") or {}
    return doc.get("code_type", "CSS") == "CSS" and "X" in checks and "Z" in checks


# ---------------------------------------------------------------- the search


def child(doc_path, side, seconds, seed, workers, below):
    """Run Sisyphus on one side of one document in this process and print one result line."""
    from importlib.metadata import version

    from sisyphus_qec import side_distance

    t0 = time.monotonic()
    ker, row = side_matrices(json.load(open(doc_path)), side)
    res = side_distance(
        ker.astype(np.uint8),
        row.astype(np.uint8),
        num_trials=MAX_STEPS,
        num_workers=max(2, int(workers)),  # as verify/sisyphus_propose.py: the limit must not rest on a pool
        time_limit=float(seconds),
        cutoff=max(0, int(below) - 1),
        seed=int(seed),
        collect_codewords=False,
    )
    total = time.monotonic() - t0
    rec = {
        "version": version("sisyphus-qec"),
        "lightest": None,
        "witness": None,
        "steps": int(res.shots),
        "search_seconds": round(float(res.wall_time), 2),
        "setup_seconds": round(max(0.0, total - float(res.wall_time)), 2),
        "t_best": None,
    }
    if res.distance > 0 and res.witness is not None:
        rec["lightest"] = int(res.distance)
        rec["witness"] = sorted(int(q) for q in np.nonzero(res.witness)[0])
        rec["t_best"] = round(float(res.t_best), 2) if res.t_best >= 0 else None
    print(MARKER + json.dumps(rec), flush=True)
    return 0


def child_command(doc_path, side, seconds, seed, workers, below):
    """Return the command that runs `child` under this interpreter."""
    return [
        sys.executable,
        os.path.abspath(__file__),
        "child",
        doc_path,
        side,
        "--seconds",
        f"{float(seconds):.1f}",
        "--seed",
        str(int(seed)),
        "--workers",
        str(int(workers)),
        "--below",
        str(int(below)),
    ]


def valid_witness(doc, side, witness, weight):
    """Report whether `witness` is a nontrivial logical of `side` with exactly `weight` distinct qubits."""
    n = doc["n"]
    if not isinstance(witness, list) or len(witness) != weight or len(set(witness)) != weight:
        return False
    if any(not isinstance(q, int) or not 0 <= q < n for q in witness):
        return False
    ker, row = side_matrices(doc, side)
    v = np.zeros(n, dtype=np.int8)
    v[witness] = 1
    return bool(H._valid_logical(v, ker, row))


def run_side(doc_path, side, value, below, *, seconds, seed=0, workers=4, grace=120.0, command=None, interval=0.25):
    """Search one side for a logical lighter than `below` and return its record; see the module docstring.

    `value` is the side's recorded value and `below` the weight the search stops under: the entry's d
    in the sweep, the target of the correction in the recall.
    """
    doc = json.load(open(doc_path))
    rec = {"value": int(value), "below": int(below), "seconds": float(seconds), "seed": int(seed)}
    cmd = command or child_command(doc_path, side, seconds, seed, workers, below)
    t0 = time.monotonic()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    peak = {"processes": 0, "leader_rss": 0, "rss_sum": 0, "pss_sum": None}
    deadline = t0 + float(seconds) + float(grace)
    timed_out = False
    while proc.poll() is None:
        rows = group_memory(proc.pid)
        if rows:
            peak["processes"] = max(peak["processes"], len(rows))
            peak["leader_rss"] = max(peak["leader_rss"], max((r for p, r, _ in rows if p == proc.pid), default=0))
            peak["rss_sum"] = max(peak["rss_sum"], sum(r for _, r, _ in rows))
            if rows[0][2] is not None:
                peak["pss_sum"] = max(peak["pss_sum"] or 0, sum(s for _, _, s in rows))
        if time.monotonic() > deadline:
            timed_out = True
            kill_group(proc)
            break
        time.sleep(interval)
    out, err = ("", "") if timed_out else proc.communicate()
    rec["wall_seconds"] = round(time.monotonic() - t0, 2)
    rec["peak"] = {
        "processes": peak["processes"],
        "leader_rss_gb": round(peak["leader_rss"] / KB_PER_GB, 3),
        "rss_sum_gb": round(peak["rss_sum"] / KB_PER_GB, 3),
        "pss_sum_gb": None if peak["pss_sum"] is None else round(peak["pss_sum"] / KB_PER_GB, 3),
    }
    if timed_out:
        rec["status"] = "timeout"
        return rec
    lines = [ln for ln in out.splitlines() if ln.startswith(MARKER)]
    if proc.returncode != 0 or len(lines) != 1:
        rec["status"] = "crash"
        rec["returncode"] = proc.returncode
        rec["stderr"] = " | ".join((err or "").strip().splitlines()[-3:])[-400:]
        return rec
    got = json.loads(lines[0][len(MARKER) :])
    witness = got.pop("witness")
    rec.update(got)
    lightest = got["lightest"]
    if lightest is not None and lightest < max(int(value), int(below)):
        if not valid_witness(doc, side, witness, lightest):
            rec["status"] = "rejected"
        else:
            rec["status"] = "refuted" if lightest < below else "side"
            rec["witness"] = witness
    else:
        rec["status"] = "ok"
    return rec


# ------------------------------------------------------- the gate's own stages

STRUCTURAL = ("stabilizer-word", "circulant-GB", "orbit-fold")
BATTERY = ("RIS", "RIS-fast")


def _stage(result, t0):
    """Return the record of one gate stage from its (refuted, found, witness, searched) tuple."""
    return {
        "refuted": bool(result[0]),
        "found": None if result[1] is None else int(result[1]),
        "searched": int(result[3]),
        "seconds": round(time.monotonic() - t0, 1),
    }


def gate_stages(doc, seed, battery=False):
    """Run the gate's stages on doc as gate_changed.main runs them for a deep claim, each on its own.

    The gate stops at the first structural stage that refutes; here all three run, so the record
    says which of them find a logical below doc's d. With `battery` the random-information-set
    stages run too, at the gate's deep budget (minutes to an hour and a half per entry), unless a
    structural stage refuted: the gate does not run them then either.
    """
    import gate_changed as GC

    out = {"seed": int(seed), "accelerator": GC.GF is not None}
    t0 = time.monotonic()
    out["stabilizer-word"] = _stage(H.stabilizer_word_refute(doc), t0)
    if GC.GF is not None:
        t0 = time.monotonic()
        out["circulant-GB"] = _stage(GC._structural_refute(doc, seed + 11, GC.STRUCT_TRIALS_DEEP), t0)
    t0 = time.monotonic()
    out["orbit-fold"] = _stage(
        H.orbit_fold_refute(doc, seed=seed + 13, trials=GC.FOLD_TRIALS_DEEP, max_seconds=GC.FOLD_SECONDS_DEEP), t0
    )
    if battery and not any(out[name]["refuted"] for name in STRUCTURAL if name in out):
        trials, budget, _ = GC._budget(int(doc["n"]), True, fast=GC.GF is not None)
        t0 = time.monotonic()
        out["RIS"] = _stage(H.refute_check(doc, seed=seed, max_seconds=budget, trials=trials, fold_trials=0), t0)
        if GC.GF is not None:
            target = min(8_000_000, 150 * trials)
            t0 = time.monotonic()
            out["RIS-fast"] = _stage(
                GC._fast_refute(doc, seed + 7, target, max_seconds=GC.fast_seconds_for(doc["n"])), t0
            )
            out["RIS-fast"]["target"] = target
    return out


# ------------------------------------------------------------ the recall set


def _git(args, root=ROOT, data=None):
    """Return the stdout bytes of `git args` run in root."""
    return subprocess.run(["git", "-C", root, *args], input=data, capture_output=True, check=True).stdout


def _blobs(specs, root=ROOT, chunk=200):
    """Return {spec: bytes or None} for object names like '<commit>:<path>', read through cat-file."""
    out = {}
    specs = list(dict.fromkeys(specs))
    for i in range(0, len(specs), chunk):
        part = specs[i : i + chunk]
        raw = _git(["cat-file", "--batch"], root, ("\n".join(part) + "\n").encode())
        pos = 0
        for spec in part:
            end = raw.index(b"\n", pos)
            head = raw[pos:end].split()
            pos = end + 1
            if head[-1] == b"missing" or len(head) != 3 or head[1] != b"blob":
                out[spec] = None
                continue
            size = int(head[2])
            out[spec] = raw[pos : pos + size]
            pos += size + 1
    return out


def _changes(rev, since, root=ROOT):
    """Return [(commit, date, subject, [(status, old_path, new_path)])] for commits touching codes/, oldest first."""
    log = _git(
        ["log", "--first-parent", "--reverse", f"--since={since}", "-M", "--name-status", "--date=short"]
        + ["--format=%x00%H%x09%ad%x09%s", rev, "--", "codes/"],
        root,
    ).decode()
    commits = []
    for block in log.split("\x00")[1:]:
        lines = [ln for ln in block.splitlines() if ln.strip()]
        sha, date, subject = lines[0].split("\t", 2)
        rows = []
        for ln in lines[1:]:
            tok = ln.split("\t")
            if not all(p.endswith(".json") for p in tok[1:]):
                continue
            if tok[0].startswith("R") and len(tok) == 3:
                rows.append(("R", tok[1], tok[2]))
            elif tok[0] in ("M", "A", "D") and len(tok) == 2:
                rows.append((tok[0], tok[1], tok[1]))
        if rows:
            commits.append((sha, date, subject, rows))
    return commits


def code_id(doc):
    """Return a short identity of doc's checks: equal for every revision of one code's distance."""
    return hashlib.sha256(json.dumps(doc["checks"], sort_keys=True).encode()).hexdigest()[:16]


def correction(old, new):
    """Return the lowered sides of a correction old -> new, or {} when the pair is not one.

    A correction keeps n and the checks and lowers at least one side's recorded value to the weight of
    a witness the new document carries. A side is entry-level when its new value is below the old d,
    and its target is then the old d: that is the claim the gate tests. Otherwise the target is the
    side's own old value.
    """
    if not (is_css(old) and is_css(new)) or old.get("n") != new.get("n") or old["checks"] != new["checks"]:
        return {}
    d_old = (old.get("distance") or {}).get("d")
    sides = {}
    for side in SIDES:
        a, b = (old.get("distance") or {}).get(side) or {}, (new.get("distance") or {}).get(side) or {}
        va, vb = a.get("value"), b.get("value")
        if not isinstance(va, int) or not isinstance(vb, int) or not isinstance(d_old, int) or vb >= va:
            continue
        if a.get("confidence") == "exact" or not isinstance(b.get("witness"), list) or len(b["witness"]) != vb:
            continue
        entry_level = vb < d_old
        sides[side] = {
            "old": va,
            "new": vb,
            "entry_level": entry_level,
            "target": d_old if entry_level else va,
            "tool": (b.get("witness_provenance") or {}).get("tool"),
        }
    return sides


def recall_set(rev="origin/main", since="2026-10-01", root=ROOT, docs_dir=None):
    """Return the distance corrections on `rev` since `since`, oldest first; see `correction`.

    A renamed or modified file is compared with itself in the parent commit. A file removed and a file
    added by the same commit are compared when their checks are equal, which catches a correction git
    did not report as a rename. With docs_dir, each event's old document is written there as <id>.json.
    """
    events = []
    for sha, date, subject, rows in _changes(rev, since, root):
        pairs = [(o, n) for s, o, n in rows if s in ("R", "M")]
        gone = [o for s, o, _ in rows if s == "D"]
        came = [n for s, _, n in rows if s == "A"]
        loose = gone and came
        specs = [f"{sha}^:{o}" for o, _ in pairs] + [f"{sha}:{n}" for _, n in pairs]
        if loose:
            specs += [f"{sha}^:{o}" for o in gone] + [f"{sha}:{n}" for n in came]
        raw = _blobs(specs, root)

        def doc(spec):
            try:
                return json.loads(raw[spec]) if raw.get(spec) else None
            except ValueError:
                return None

        if loose:
            by_code = {}
            for o in gone:
                d = doc(f"{sha}^:{o}")
                if d and is_css(d):
                    by_code.setdefault(code_id(d), o)
            for n in came:
                d = doc(f"{sha}:{n}")
                if d and is_css(d) and code_id(d) in by_code:
                    pairs.append((by_code[code_id(d)], n))
        pr = re.search(r"\(#(\d+)\)\s*$", subject)
        for o, n in pairs:
            old, new = doc(f"{sha}^:{o}"), doc(f"{sha}:{n}")
            if not old or not new:
                continue
            sides = correction(old, new)
            if not sides:
                continue
            event = {
                "id": f"{os.path.basename(o)[:-5]}@{sha[:10]}",
                "commit": sha,
                "date": date,
                "pr": int(pr.group(1)) if pr else None,
                "old_path": o,
                "new_path": n,
                "n": old["n"],
                "k": old.get("k"),
                "family": old.get("family"),
                "code": code_id(old),
                "d_old": old["distance"]["d"],
                "d_new": new["distance"]["d"],
                "sides": sides,
            }
            events.append(event)
            if docs_dir:
                os.makedirs(docs_dir, exist_ok=True)
                with open(os.path.join(docs_dir, event["id"] + ".json"), "wb") as f:
                    f.write(raw[f"{sha}^:{o}"])
    return events


def event_doc_path(event, docs_dir, root=ROOT):
    """Return the path of the event's old document under docs_dir, reading it from git when it is not there."""
    path = os.path.join(docs_dir, event["id"] + ".json")
    if not os.path.exists(path):
        os.makedirs(docs_dir, exist_ok=True)
        with open(path, "wb") as f:
            f.write(_git(["show", f"{event['commit']}^:{event['old_path']}"], root))
    return path


def recall_event(event, docs_dir, *, seeds, seconds, workers, grace, gate_seed=None, battery=False, all_sides=False):
    """Return the event with its searches: each entry-level side on every seed, and the gate's stages once.

    A side the correction lowered without going below the old d is no refutation at the gate, which
    tests d; it is searched (below its own old value) only with all_sides. The gate's stages likewise
    run only for an event with an entry-level side.
    """
    path = event_doc_path(event, docs_dir)
    out = dict(event)
    out["runs"] = {
        side: [
            run_side(path, side, s["old"], s["target"], seconds=seconds, seed=seed, workers=workers, grace=grace)
            for seed in seeds
        ]
        for side, s in event["sides"].items()
        if s["entry_level"] or all_sides
    }
    if gate_seed is not None and any(s["entry_level"] for s in event["sides"].values()):
        try:
            out["gate"] = gate_stages(json.load(open(path)), gate_seed, battery=battery)
        except Exception as e:  # noqa: BLE001 - an entry the gate's stage cannot read is a finding, not a stop
            out["gate"] = {"error": f"{type(e).__name__}: {e}"}
    return out


# ------------------------------------------------------------------ the sweep


def board_slugs(codes_dir=CODES, min_n=0):
    """Return the CSS entries with at least min_n qubits, largest first."""
    sized = []
    for name in sorted(os.listdir(codes_dir)):
        if not name.endswith(".json"):
            continue
        doc = json.load(open(os.path.join(codes_dir, name)))
        if is_css(doc) and doc["n"] >= min_n and isinstance((doc.get("distance") or {}).get("d"), int):
            sized.append((-doc["n"], name[:-5]))
    return [slug for _, slug in sorted(sized)]


def sweep_entry(slug, *, seed, workers, grace, codes_dir=CODES):
    """Return the record of one board entry: each open side searched for its cap, stopping only below d."""
    path = os.path.join(codes_dir, slug + ".json")
    doc = json.load(open(path))
    d = int(doc["distance"]["d"])
    entry = {"slug": slug, "n": doc["n"], "k": doc.get("k"), "d": d, "family": doc.get("family"), "sides": {}}
    for side in SIDES:
        block = doc["distance"].get(side) or {}
        if block.get("confidence") == "exact" or not isinstance(block.get("value"), int):
            entry["sides"][side] = {"status": "skipped", "confidence": block.get("confidence")}
            continue
        entry["sides"][side] = run_side(
            path, side, int(block["value"]), d, seconds=cap_seconds(d), seed=seed, workers=workers, grace=grace
        )
    return entry


# ------------------------------------------------------------------ summaries


def _band(x, bands):
    """Return the label of the band of `bands` that holds x."""
    for lo, hi in bands:
        if lo <= x <= hi:
            return f"{lo}+" if hi >= 10**6 else f"{lo}-{hi}"
    return "?"


def summarize_sweep(entries):
    """Return what a budget is judged by: statuses, cost per entry, memory, reach by distance, and the finds."""
    sides = [(e, s, b) for e in entries for s, b in e["sides"].items() if b["status"] != "skipped"]
    status = {}
    for _, _, b in sides:
        status[b["status"]] = status.get(b["status"], 0) + 1
    per_entry = [
        sum(b["wall_seconds"] for b in e["sides"].values() if b["status"] != "skipped")
        for e in entries
        if any(b["status"] != "skipped" for b in e["sides"].values())
    ]
    memory_key = "pss_sum_gb" if any(b["peak"]["pss_sum_gb"] is not None for _, _, b in sides) else "rss_sum_gb"
    reach = {}
    for _, _, b in sides:
        if b["status"] in ("crash", "timeout"):
            continue
        row = reach.setdefault(_band(b["value"], D_BANDS), {"sides": 0, "reached": 0})
        row["sides"] += 1
        row["reached"] += int(b.get("lightest") is not None and b["lightest"] <= b["value"])
    cost_by_n = {}
    for e in entries:
        walls = [b["wall_seconds"] for b in e["sides"].values() if b["status"] != "skipped"]
        if walls:
            cost_by_n.setdefault(_band(e["n"], N_BANDS), []).append(sum(walls))
    return {
        "entries": len(entries),
        "sides_searched": len(sides),
        "sides_skipped": sum(1 for e in entries for b in e["sides"].values() if b["status"] == "skipped"),
        "status": status,
        "entry_wall_seconds": _quantiles(per_entry),
        "entry_wall_seconds_mean": round(statistics.mean(per_entry), 1) if per_entry else None,
        "entry_wall_seconds_mean_by_n": {k: round(statistics.mean(v), 1) for k, v in sorted(cost_by_n.items())},
        "total_hours": round(sum(per_entry) / 3600, 2),
        "setup_seconds": _quantiles(b.get("setup_seconds") for _, _, b in sides),
        "peak_memory_gb": _quantiles(b["peak"][memory_key] for _, _, b in sides),
        "peak_memory_measure": memory_key,
        "reached_value_by_d": reach,
        "refuted": sorted(
            [e["slug"], s, e["d"], b["lightest"], b.get("t_best")] for e, s, b in sides if b["status"] == "refuted"
        ),
        "side_lowered": sorted([e["slug"], s, b["value"], b["lightest"]] for e, s, b in sides if b["status"] == "side"),
        "failed": sorted(
            [e["slug"], s, b["status"], b.get("returncode")]
            for e, s, b in sides
            if b["status"] in ("crash", "timeout", "rejected")
        ),
    }


def caught_at(run):
    """Return the search time at which a recall run first held a logical below its target, or None."""
    return run.get("t_best") if run["status"] == "refuted" else None


def _rules():
    """Return {name: cap(target)} for the rule under test and the flat references."""
    rules = {f"clamp({CAP_PER_WEIGHT:g}d,{CAP_MIN:g},{CAP_MAX:g})": cap_seconds}
    for cap in FLAT_CAPS:
        rules[f"flat {cap:g} s"] = lambda below, cap=cap: cap
    return rules


def _gate_hit(event, stages):
    """Report whether one of `stages` refuted the event's old entry in the gate record."""
    gate = event.get("gate") or {}
    return any((gate.get(name) or {}).get("refuted") for name in stages)


def _share(pairs):
    """Return [hits, of] summed over per-seed [hits, of] pairs, with the mean share, or None with nothing run."""
    hits, of = sum(p[0] for p in pairs), sum(p[1] for p in pairs)
    return {"per_seed": pairs, "mean": round(hits / of, 4)} if of else None


def summarize_recall(events):
    """Return the catch rates of each rule, per seed, on sides and on entries, and what the gate's stages catch.

    A side is caught on a seed when its run held a logical below the target within the rule's cap for
    that target. An entry is caught when one of its entry-level sides is. The gate figures cover the
    events its stages were run on; `left_to_search` is those none of the structural stages refuted,
    which is where a new stage adds anything, and the rates on it are the ones to read.
    """
    rows = [
        (e, side, e["sides"][side], {r["seed"]: r for r in runs})
        for e in events
        for side, runs in (e.get("runs") or {}).items()
        if runs
    ]
    seeds = sorted({seed for _, _, _, runs in rows for seed in runs})
    searched = [
        e for e in events if any(s["entry_level"] and (e.get("runs") or {}).get(x) for x, s in e["sides"].items())
    ]
    gated = [e for e in events if "gate" in e and "error" not in e["gate"]]
    left = [e for e in gated if not _gate_hit(e, STRUCTURAL)]
    left_ids = {e["id"] for e in left}
    left_searched = [e for e in searched if e["id"] in left_ids]

    def side_rate(cap, seed):
        sel = [(s, runs) for _, _, s, runs in rows if seed in runs]
        hit = sum(1 for s, runs in sel if (t := caught_at(runs[seed])) is not None and t <= cap(s["target"]))
        return [hit, len(sel)]

    def entry_rate(cap, seed, pool):
        hit = 0
        for e in pool:
            for side, s in e["sides"].items():
                run = {r["seed"]: r for r in e["runs"].get(side, [])}.get(seed)
                if s["entry_level"] and run and (t := caught_at(run)) is not None and t <= cap(s["target"]):
                    hit += 1
                    break
        return [hit, len(pool)]

    rules = {}
    for name, cap in _rules().items():
        rules[name] = {
            "sides": _share([side_rate(cap, s) for s in seeds]),
            "entries": _share([entry_rate(cap, s, searched) for s in seeds]),
            "entries_left_to_search": _share([entry_rate(cap, s, left_searched) for s in seeds]),
        }

    def seeds_hit(e):
        return sum(entry_rate(cap_seconds, s, [e])[0] for s in seeds)

    def spread(pool):
        """Return {seeds that caught it: entries} under the rule: how much of a catch is the seed's luck."""
        counts = [seeds_hit(e) for e in pool]
        return {str(k): counts.count(k) for k in sorted(set(counts))}

    def old_d(e):
        return max(s["target"] for s in e["sides"].values() if s["entry_level"])

    def drop(e):
        return old_d(e) - min(s["new"] for s in e["sides"].values() if s["entry_level"])

    def share(pool):
        return round(sum(seeds_hit(e) for e in pool) / (len(seeds) * len(pool)), 4) if pool and seeds else None

    def split(key):
        """Return the rule's mean share caught per group of the searched events, with what the gate leaves of each."""
        groups = {}
        for e in searched:
            groups.setdefault(key(e), []).append(e)
        gated_ids = {e["id"] for e in gated}
        out = {}
        for name, pool in groups.items():
            rest = [e for e in pool if e["id"] in left_ids]
            out[name] = {
                "events": len(pool),
                "structural": sum(1 for e in pool if e["id"] in gated_ids) - len(rest),
                "left_to_search": len(rest),
                "share": share(pool),
                "share_left_to_search": share(rest),
            }
        return out

    with_battery = [e for e in gated if any(name in e["gate"] for name in BATTERY)]
    searched_ids = {e["id"] for e in searched}
    sample = [e for e in with_battery if e["id"] in searched_ids]
    weights = {"battery_lighter": 0, "equal": 0, "search_lighter": 0}
    for e in sample:
        ris = [e["gate"][name].get("found") for name in BATTERY if (e["gate"].get(name) or {}).get("found")]
        got = [r["lightest"] for rs in e["runs"].values() for r in rs if r.get("lightest")]
        if ris and got:
            key = "equal" if min(ris) == min(got) else "battery_lighter" if min(ris) < min(got) else "search_lighter"
            weights[key] += 1
    battery = {
        "events": len(with_battery),
        "refuted": sorted([e["id"], name] for e in with_battery for name in BATTERY if _gate_hit(e, (name,))),
        "search_share": share(sample),
        "search_caught_on_seeds": spread(sample),
        "refuted_and_no_seed_caught": sorted(e["id"] for e in sample if _gate_hit(e, BATTERY) and not seeds_hit(e)),
        "lightest_found": weights,
        "seconds": {
            name: _quantiles(
                e["gate"][name]["seconds"] for e in with_battery if "seconds" in (e["gate"].get(name) or {})
            )
            for name in BATTERY
        },
    }
    never = sorted(
        [e["id"], side, s["target"], s["new"], min((r.get("lightest") or 10**9) for r in runs.values())]
        for e, side, s, runs in rows
        if s["entry_level"]
        and all(caught_at(r) is None or caught_at(r) > cap_seconds(s["target"]) for r in runs.values())
    )
    status = {}
    for _, _, _, runs in rows:
        for r in runs.values():
            status[r["status"]] = status.get(r["status"], 0) + 1
    return {
        "events": len(events),
        "codes": len({e["code"] for e in events}),
        "entry_level_events": sum(1 for e in events if any(s["entry_level"] for s in e["sides"].values())),
        "events_searched": len(searched),
        "sides_searched": len(rows),
        "seeds": seeds,
        "status": status,
        "rules": rules,
        "t_caught": _quantiles(t for _, _, _, runs in rows for r in runs.values() if (t := caught_at(r)) is not None),
        "never_caught_under_rule": never,
        "caught_on_seeds": {"entries": spread(searched), "entries_left_to_search": spread(left_searched)},
        "by_old_d": split(lambda e: _band(old_d(e), D_BANDS)),
        "by_n": split(lambda e: _band(e["n"], N_BANDS)),
        "by_drop": split(lambda e: _band(drop(e), DROP_BANDS)),
        "battery": battery,
        "gate": {
            "events_run": len(gated),
            "errors": sum(1 for e in events if "error" in (e.get("gate") or {})),
            "refuted_by": {name: sum(1 for e in gated if _gate_hit(e, (name,))) for name in STRUCTURAL + BATTERY},
            "seconds": {
                name: _quantiles(e["gate"][name]["seconds"] for e in gated if "seconds" in (e["gate"].get(name) or {}))
                for name in STRUCTURAL
            },
            "refuted_by_a_structural_stage": len(gated) - len(left),
            "left_to_search": len(left),
            "battery_run": len(with_battery),
            "battery_refuted": sum(1 for e in with_battery if _gate_hit(e, BATTERY)),
        },
    }


def summarize(record):
    """Return the summary of a sweep or a recall record."""
    return summarize_recall(record["entries"]) if record["kind"] == "recall" else summarize_sweep(record["entries"])


def entry_key(entry):
    """Return what identifies an entry of a record: the event id in a recall, the slug in a sweep."""
    return entry.get("id") or entry["slug"]


def _joined(a, b):
    """Return recall entry a with b's searches and gate stages added: one event run in several passes."""
    out = dict(a)
    runs = {side: list(rs) for side, rs in (a.get("runs") or {}).items()}
    for side, rs in (b.get("runs") or {}).items():
        have = {r["seed"] for r in runs.get(side, [])}
        runs[side] = runs.get(side, []) + [r for r in rs if r["seed"] not in have]
    out["runs"] = runs
    if "gate" in a or "gate" in b:
        gate = dict(a.get("gate") or {})
        for name, value in (b.get("gate") or {}).items():
            if name == "error" and gate:
                continue
            gate[name] = value
        if len(gate) > 1:
            gate.pop("error", None)
        out["gate"] = gate
    return out


def merge(records):
    """Return one record with every entry of `records` once, the first record's settings, and a fresh summary.

    A recall event found in several records (its searches in one, the gate's stages in another, or
    further seeds) is joined; a sweep entry found twice keeps the later record's.
    """
    if len({r["kind"] for r in records}) != 1:
        raise ValueError("records of different kinds do not merge")
    out = {k: v for k, v in records[0].items() if k not in ("entries", "summary", "shard", "cpus")}
    entries = {}
    for record in records:
        for e in record["entries"]:
            key = entry_key(e)
            entries[key] = _joined(entries[key], e) if key in entries and record["kind"] == "recall" else e
    if out["kind"] == "recall":
        out["seeds"] = sorted({s for r in records for s in r.get("seeds") or []})
        out["gate_seed"] = next((r["gate_seed"] for r in records if r.get("gate_seed") is not None), None)
        out["battery"] = any(r.get("battery") for r in records)
    out["merged_from"] = len(records)
    out["entries"] = [entries[key] for key in sorted(entries)]
    out["summary"] = summarize(out)
    return out


def save_merged(record, path):
    """Write a merged record with one entry per line: the same JSON as save_record's, in a fraction of the lines."""
    head = json.dumps({k: v for k, v in record.items() if k != "entries"}, indent=1, sort_keys=True)
    rows = ",\n".join("  " + json.dumps(e, sort_keys=True, separators=(",", ":")) for e in record["entries"])
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(head[: head.rindex("}")].rstrip() + ',\n "entries": [\n' + rows + "\n ]\n}\n")
    os.replace(tmp, path)


def parse_seeds(text):
    """Return the seeds named by '0-4' or '0,2,5'; none for an empty string."""
    out = []
    for part in (p for p in text.split(",") if p.strip()):
        lo, _, hi = part.partition("-")
        out.extend(range(int(lo), int(hi or lo) + 1))
    return out


def pin(cpus):
    """Restrict this process and its children to the cores in 'a,b,c'; return the list, or None where unsupported."""
    if not cpus or not hasattr(os, "sched_setaffinity"):
        return None
    cores = sorted(int(c) for c in cpus.split(","))
    os.sched_setaffinity(0, cores)
    return cores


def _new_record(kind, a, **settings):
    """Return an empty record of `kind` with the run's settings."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        sisyphus = version("sisyphus-qec")
    except PackageNotFoundError:
        sisyphus = None
    try:
        commit = _git(["rev-parse", "HEAD"]).decode().strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    record = {
        "kind": kind,
        "tool": "sisyphus-qec",
        "tool_version": sisyphus,
        "date": datetime.date.today().isoformat(),
        "repo_commit": commit,
        "rule": {"seconds_per_weight": CAP_PER_WEIGHT, "min_seconds": CAP_MIN, "max_seconds": CAP_MAX},
        "workers": a.workers,
        "grace": a.grace,
        "shard": a.shard,
        "cpus": None,
        "host": host(),
        "entries": [],
    }
    record.update(settings)
    return record


def main(argv=None):
    """Build the recall set, run the recall or the sweep, report, or run the child search."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("child", help="internal: one search in this process")
    c.add_argument("doc_path")
    c.add_argument("side", choices=SIDES)
    c.add_argument("--seconds", type=float, required=True)
    c.add_argument("--seed", type=int, default=0)
    c.add_argument("--workers", type=int, default=4)
    c.add_argument("--below", type=int, required=True)
    g = sub.add_parser("recall-set", help="list the distance corrections in git history")
    g.add_argument("--out", required=True)
    g.add_argument("--rev", default="origin/main")
    g.add_argument("--since", default="2026-10-01")
    g.add_argument("--docs-dir", default=None, help="also write each event's old document here")
    r = sub.add_parser("recall", help="search the old entries of a recall set")
    r.add_argument("--set", required=True, dest="set_path", help="the file recall-set wrote")
    r.add_argument("--docs-dir", required=True, help="where the old documents are, or are written on first use")
    r.add_argument("--seeds", default="0-4", help="search seeds, '0-4' or '0,2'; '' runs no search")
    r.add_argument("--seconds", type=float, default=CAP_MAX, help="search limit per side and seed (default: the cap)")
    r.add_argument("--all-sides", action="store_true", help="also search sides lowered without going below the old d")
    r.add_argument("--gate-seed", type=int, default=None, help="also run the gate's structural stages, with this seed")
    r.add_argument("--battery", action="store_true", help="with --gate-seed: also the gate's RIS stages, deep budget")
    s = sub.add_parser("sweep", help="search the current board at the rule's cap")
    s.add_argument("--slugs", nargs="*", default=None, help="entries to run (default: every CSS entry)")
    s.add_argument("--min-n", type=int, default=0, help="skip entries with fewer qubits")
    s.add_argument("--seed", type=int, default=0)
    for p in (r, s):
        p.add_argument("--out", required=True)
        p.add_argument("--shard", default=None, help="I/N: run every Nth entry starting at I")
        p.add_argument("--workers", type=int, default=4, help="Sisyphus worker processes (default 4)")
        p.add_argument("--grace", type=float, default=120.0, help="seconds past the limit before the kill")
        p.add_argument("--cpus", default=None, help="a,b,c: pin this run and its searches to these cores (Linux)")
    t = sub.add_parser("report", help="summarize one or more records of one kind")
    t.add_argument("records", nargs="+")
    t.add_argument("--out", default=None, help="also write the records merged into one, each entry once")
    a = ap.parse_args(argv)
    if a.cmd == "child":
        return child(a.doc_path, a.side, a.seconds, a.seed, a.workers, a.below)
    if a.cmd == "report":
        record = merge([json.load(open(path)) for path in a.records])
        if a.out:
            save_merged(record, a.out)
        print(json.dumps(record["summary"], indent=1))
        return 0
    if a.cmd == "recall-set":
        events = recall_set(a.rev, a.since, docs_dir=a.docs_dir)
        rev = _git(["rev-parse", a.rev]).decode().strip()
        save_record({"rev": rev, "since": a.since, "events": events}, a.out)
        level = sum(1 for e in events if any(s["entry_level"] for s in e["sides"].values()))
        print(f"{len(events)} corrections of {len({e['code'] for e in events})} codes, {level} entry-level")
        return 0
    cores = pin(a.cpus)
    if a.cmd == "recall":
        chosen = json.load(open(a.set_path))
        seeds = parse_seeds(a.seeds)
        record = load_record(a.out) or _new_record(
            "recall",
            a,
            recall_rev=chosen["rev"],
            since=chosen["since"],
            seeds=seeds,
            seconds_per_run=a.seconds,
            gate_seed=a.gate_seed,
            battery=bool(a.battery),
        )
        record["cpus"] = cores
        done = {entry_key(e) for e in record["entries"]}
        events = [e for e in chosen["events"] if a.all_sides or any(s["entry_level"] for s in e["sides"].values())]
        for event in shard(events, a.shard):
            if event["id"] in done:
                continue
            entry = recall_event(
                event,
                a.docs_dir,
                seeds=seeds,
                seconds=a.seconds,
                workers=a.workers,
                grace=a.grace,
                gate_seed=a.gate_seed,
                battery=a.battery,
                all_sides=a.all_sides,
            )
            record["entries"].append(entry)
            record["summary"] = summarize(record)
            save_record(record, a.out)
            shown = {
                side: [(x["status"], x.get("lightest"), x.get("t_best")) for x in runs]
                for side, runs in entry["runs"].items()
            }
            stages = {k: v.get("refuted") for k, v in (entry.get("gate") or {}).items() if isinstance(v, dict)}
            print(event["id"], shown, stages, flush=True)
        print(json.dumps(record.get("summary")))
        return 0
    record = load_record(a.out) or _new_record("sweep", a, seed=a.seed, min_n=a.min_n)
    record["cpus"] = cores
    done = {entry_key(e) for e in record["entries"]}
    for slug in shard(a.slugs or board_slugs(min_n=a.min_n), a.shard):
        if slug in done:
            continue
        entry = sweep_entry(slug, seed=a.seed, workers=a.workers, grace=a.grace)
        record["entries"].append(entry)
        record["summary"] = summarize(record)
        save_record(record, a.out)
        shown = {
            x: (b["status"], b.get("value"), b.get("lightest"), b.get("wall_seconds"))
            for x, b in entry["sides"].items()
        }
        print(slug, shown, flush=True)
    print(json.dumps(record.get("summary")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
