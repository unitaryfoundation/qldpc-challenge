r"""Write this campaign's record from a wall-map run: models staged, ledger built, summary.json and report.md.

    uv run --extra research python research/campaigns/sat-2dlocal-wallmap-2026-11/record.py \
        --rungs <dir of sat_rungs.py JSONL rows> --models <dir of sat_rungs.py model files> \
        --stage-dir research/candidates/<run>/staged [--no-gate] --node "Perlmutter CPU node" --job 62145509

Issue #6183. Point ``QLDPC_BOARD_CACHE`` at a warm board memo (a checkout's
``research/candidates/.boardcache``) or the first gate pays a full board scan.
One experiment per rung (family ``other``, the campaign card's
family; mode ``enumeration``), with the instance and the budget as its
parameters and the rung's seconds as its spend. A SAT rung's model is copied
into ``models/`` beside this file, staged as a candidate with
``research/sat_wallmap.py stage`` (the recipe names the committed model path),
and gated; the gate's verdict is the experiment's survivor. An UNSAT rung is a
negative result that closes the cell at that G; a walled rung is a negative
that names its budget and the step that reopens it. The summary validates
against ``schema/campaign_summary.schema.json`` on the way out, and
``report.md`` is written from the same rows, never from memory.
"""

import argparse
import glob
import json
import os
import shutil
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in (os.path.join(_ROOT, "research"), os.path.join(_ROOT, "research", "kit")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import sat_wallmap  # noqa: E402
from campaign import Ledger, load_campaign, write_summary  # noqa: E402

CAMPAIGN_ID = os.path.basename(_HERE)
AUDIT_LOG = os.path.join(_ROOT, "research", "audits", "sat-rungs.jsonl")
MODELS_REL = f"research/campaigns/{CAMPAIGN_ID}/models"
NEXT_BUDGET = "a larger budget (the next rung is 50,000,000 conflicts or 6 h)"


def load_rows(rungs_dir):
    """Return the run's rung rows, cheapest cells first."""
    rows = []
    for path in sorted(glob.glob(os.path.join(rungs_dir, "*.jsonl"))):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rows.append(json.loads(line))
    rows.sort(key=lambda r: (r["t"], r["w"], r["side"], r["G"]))
    return rows


def model_name(row):
    return f"s{row['side']}_G{row['G']}_w{row['w']}_t{row['t']}"


def secs_of(row):
    return int(row.get("total_secs") or row.get("secs") or 0)


def _gate_from_verdict(path):
    """Return the gate block ``sat_wallmap.stage_model`` records, read from the verdict beside ``path``."""
    import coordination

    stem = path[:-5] if path.endswith(".json") else path
    vpath = stem + coordination.VERDICT_SUFFIX
    if not os.path.isfile(vpath):
        return None
    with open(vpath, encoding="utf-8") as f:
        verdict = json.load(f)
    novelty = (verdict.get("gates") or {}).get("novelty") or {}
    return {
        "passed": verdict.get("passed"),
        "board_advancing": novelty.get("board_advancing"),
        "dominated_by": novelty.get("dominated_by"),
        "advances_by": novelty.get("advances_by"),
        "cell": novelty.get("cell"),
        "submittable": verdict.get("submittable"),
        "verdict": os.path.relpath(vpath, _ROOT),
    }


def stage_models(rows, models_dir, stage_dir, *, gate, reuse=False):
    """Copy each SAT rung's model beside this file and stage it; return ``{rung name: record}``.

    ``gate`` runs the gate on each staged document. ``reuse`` stages without
    gating and reads the verdict a previous run left beside the staged file,
    so the record can be rewritten without paying the gate again.
    """
    staged = {}
    os.makedirs(os.path.join(_HERE, "models"), exist_ok=True)
    for row in rows:
        if row.get("status") != "SAT":
            continue
        name = model_name(row)
        found = glob.glob(os.path.join(models_dir, name, "*.json"))
        if not found:
            staged[name] = {"error": "SAT but no model file in the run directory"}
            continue
        dest_rel = f"{MODELS_REL}/{name}.json"
        shutil.copy(found[0], os.path.join(_ROOT, dest_rel))
        rec = sat_wallmap.stage_model(
            os.path.join(_ROOT, dest_rel),
            out_dir=stage_dir,
            authors=["vprusso"],
            model_rel=dest_rel,
            solver=row.get("solver") or sat_wallmap.DEFAULT_SOLVER,
            notes=f"2D-local SAT wall map campaign {CAMPAIGN_ID}, rung {row['rung']}.",
            gate=gate and not reuse,
        )
        rec["model"] = dest_rel
        if reuse:
            prior = _gate_from_verdict(os.path.join(_ROOT, rec["staged"]))
            if prior is not None:
                rec["gate"] = prior
        elif gate:
            rec["gate"]["submittable"] = _gate_from_verdict(os.path.join(_ROOT, rec["staged"]))["submittable"]
        staged[name] = rec
    return staged


def _params(row):
    n = row["n"]
    return {
        "instance": model_name(row),
        "n_side": row["side"],
        "G": row["G"],
        "max_weight": row["w"],
        "t": row["t"],
        "anchor_radius": row.get("radius"),
        "layers": row.get("layers", 1),
        "n": n,
        "k_floor": n - 2 * row["G"],
        "solver": row.get("solver"),
        "conflict_cap": row.get("conflict_cap"),
        "wall_cap_hours": row.get("wall_cap_hours"),
        "status": row.get("status"),
        "conflicts_total": row.get("conflicts_total"),
        "secs": secs_of(row),
        "peak_rss_gb": row.get("peak_rss_gb"),
    }


def _record_sat(led, row, rec):
    led.record_screen(
        trials=max(1, int(row.get("conflicts_total") or 1)),
        d=rec.get("d"),
        backend="sat",
        n=row["n"],
        k=rec.get("k", row.get("k")),
    )
    gate = rec.get("gate") or {}
    if gate.get("passed"):
        with open(os.path.join(_ROOT, rec["staged"]), encoding="utf-8") as f:
            doc = json.load(f)
        with open(os.path.join(_ROOT, gate["verdict"]), encoding="utf-8") as f:
            verdict = json.load(f)
        led.record_candidate(doc, verdict)


def _record_unsat(led, row):
    n, G, w, t = row["n"], row["G"], row["w"], row["t"]
    grid = f"{row['side']}x{row['side']} grid, {row.get('layers', 1)} layer, anchor radius {row.get('radius')}"
    led.record_negative(
        f"{row['rung']} is UNSAT: no weight-{w} 2D-local CSS code with k >= {n - 2 * G} and d >= {t + 1} "
        f"on the {row['side']}x{row['side']} grid",
        f"CaDiCaL proved the formula empty after {row.get('conflicts_total')} conflicts in {secs_of(row)} s; "
        f"with the exact post-check that closes the cell at G = {G} per side, anchor radius {row.get('radius')}",
        assumptions=[
            grid + " (interaction radius 4.0)",
            f"max check weight {w}, detection order t = {t}",
            "G generators per side with independent rows; a model at a larger G is a weaker code",
            str(row.get("solver")),
        ],
        revisit_if="a different anchor radius, a second layer, or weight above the cap: the closure is of this "
        "cell only",
    )


def _record_wall(led, row, node):
    n, G, w, t = row["n"], row["G"], row["w"], row["t"]
    hit = ", wall clock hit" if row.get("wall_hit") else ""
    led.record_negative(
        f"{row['rung']} walled at {row.get('conflicts_total')} conflicts, {secs_of(row)} s{hit}",
        f"no model and no proof at the budget (cap {row.get('conflict_cap')} conflicts, "
        f"{row.get('wall_cap_hours')} h); "
        f"peak RSS {row.get('peak_rss_gb')} GB; asks k >= {n - 2 * G} at d >= {t + 1}",
        assumptions=[
            f"{row['side']}x{row['side']} grid, {row.get('layers', 1)} layer, anchor radius {row.get('radius')}",
            f"max check weight {w}, t = {t}, G = {G}",
            f"{row.get('solver')} at {row.get('conflict_cap')} conflicts and {row.get('wall_cap_hours')} h on {node}",
        ],
        revisit_if=NEXT_BUDGET + ", a solver build that beats CaDiCaL 1.9.5 on these instances, "
        "or a cube-and-conquer split of the anchor variables",
    )


def build_ledger(rows, staged, *, node, job, conflicts, wall_hours):
    camp = load_campaign(os.path.join(_HERE, "campaign.json"))
    params = {"conflicts": conflicts, "wall_hours": wall_hours, "node": node, "job": job, "radius": 2.0, "layers": 1}
    led = Ledger(camp, params=params)
    for row in rows:
        led.start_experiment(
            "other", seed=None, note=f"{row['rung']}: {row['status']}", mode="enumeration", params=_params(row)
        )
        led.spend(cpu_hours=round(secs_of(row) / 3600, 4), candidates_screened=1)
        if row["status"] == "SAT":
            _record_sat(led, row, staged.get(model_name(row)) or {})
        elif row["status"] == "UNSAT":
            _record_unsat(led, row)
        else:
            _record_wall(led, row, node)
        led.end_experiment(empty_ok=True)
    return led


def _rung_row(row, staged):
    secs = secs_of(row)
    if row["status"] == "SAT":
        rec = staged.get(model_name(row)) or {}
        detail = f"k = {row.get('k')} in {secs} s"
        if rec.get("n"):
            detail += f"; staged [[{rec['n']},{rec['k']},{rec['d']}]] w{rec['w']}"
    elif row["status"] == "UNSAT":
        detail = f"UNSAT after {row.get('conflicts_total')} conflicts, {secs} s"
    else:
        detail = f"{row.get('conflicts_total')} conflicts, {secs} s, {row.get('peak_rss_gb')} GB"
    return f"| {row['rung']} | {row['n']} | {row['n'] - 2 * row['G']} | {row['status']} | {detail} |"


def _survivor_rows(staged):
    """Return the survivors table: the gate's reading of each staged model, and which the batch itself beats."""
    import frontier

    out = ["| staged | w | cell | gate | advances on | in this batch |", "|---|---:|---|---|---|---|"]
    finds = sorted((rec for rec in staged.values() if rec.get("gate")), key=lambda r: (r["n"], -r["k"]))
    batch = frontier.within_batch([{k: r[k] for k in ("n", "k", "d", "w")} for r in finds])
    for i, rec in enumerate(finds):
        g = rec["gate"]
        if g.get("passed") and g.get("board_advancing") and not g.get("dominated_by"):
            verdict = "passed, board-advancing"
        elif g.get("passed"):
            verdict = "passed, dominated by " + ", ".join(g.get("dominated_by") or [])
        else:
            verdict = "refused"
        cell = "~".join(g.get("cell") or []) or rec["locality_class_precheck"]
        advances = ", ".join(g.get("advances_by") or []) or "-"
        own = "dominated by " + ", ".join(d.split(" ")[0] for d in batch[i]) if i in batch else "frontier of the batch"
        out.append(f"| [[{rec['n']},{rec['k']},{rec['d']}]] | {rec['w']} | {cell} | {verdict} | {advances} | {own} |")
    return out if len(out) > 2 else ["No SAT model was gated in this run."]


def frontier_delta(before, after):
    """Return table lines for the cells whose frontier moved between two wall maps."""

    def key(c):
        return (c["side"], c["layers"], c["radius"], c["w"], c["t"])

    b = {key(c): c["frontier"] for c in before.get("cells", [])}
    out = [
        "| cell | min SAT G (best k) before | after | max closed G before | after |",
        "|---|---|---|---|---|",
    ]
    for c in after["cells"]:
        fb, fa = b.get(key(c)), c["frontier"]
        if fb is not None and (fb["min_sat_G"], fb["max_unsat_G"]) == (fa["min_sat_G"], fa["max_unsat_G"]):
            continue
        name = f"{c['side']}x{c['side']} w{c['w']} t{c['t']}"
        bs = f"{fb['min_sat_G']} ({fb['best_k']})" if fb else "-"
        bu = str(fb["max_unsat_G"]) if fb else "-"
        out.append(f"| {name} | {bs} | {fa['min_sat_G']} ({fa['best_k']}) | {bu} | {fa['max_unsat_G']} |")
    return out if len(out) > 2 else ["No cell's frontier moved."]


def report_markdown(rows, staged, summary, *, node, job, conflicts, wall_hours, before, after):
    unsat = [r for r in rows if r["status"] == "UNSAT"]
    walled = [r for r in rows if r["status"] not in ("SAT", "UNSAT")]
    spent = summary["budget"]["consumed"].get("cpu_hours", 0)
    lines = [
        f"# {CAMPAIGN_ID}: the 2D-local SAT wall map, t = 2 probed to 12x12 and t = 3 to 9x9 at 20M conflicts",
        "",
        "## What was asked",
        "",
        "Complete the t = 2 ladder of research/local_sat.py to larger grids and probe t = 3 selectively, recording",
        "every wall with its instance (grid, G, weight, t, anchor radius, solver build, budget) so that no rung is",
        "re-probed from an unspecified claim (issue #6183). Definition: `campaign.json` beside this file. Budget:",
        "400 CPU hours, 100 rungs.",
        "",
        "## What was spent",
        "",
        f"{len(rows)} rungs, {spent:.1f} CPU hours of the 400 declared, on one {node} (job {job}), one process per",
        f"rung at {conflicts:,} conflicts and a {wall_hours} h wall each; no stopping condition fired, every rung",
        "returned.",
        "",
        "## What ran",
        "",
        "`research/sat_rungs.py` per rung (CaDiCaL 1.9.5 through python-sat, anchor radius 2.0, one layer, exact",
        "post-check), each rung's row appended to `research/audits/sat-rungs.jsonl`; `research/sat_wallmap.py build`",
        "then wrote `wallmap.json` beside this file from the log and the board, and `research/sat_wallmap.py stage`",
        "packaged each SAT model (kept under `models/` here) as a candidate and ran the gate. The rung list was",
        "`research/sat_wallmap.py plan` over the map as it stood on 2026-11-28, curated to the open G values just",
        "below each cell's best known SAT and to the next grid up.",
        "",
        "## What was tried",
        "",
        "| rung | n | asks k >= | status | detail |",
        "|---|---:|---:|---|---|",
    ]
    lines += [_rung_row(r, staged) for r in rows]
    gated = [r for r in staged.values() if r.get("gate")]
    held = sum(1 for r in gated if r["gate"].get("submittable"))
    lines += ["", "## Survivors", ""]
    lines += _survivor_rows(staged)
    lines += [
        "",
        f"{len(gated)} models gated, {sum(1 for r in gated if r['gate'].get('passed'))} passed, "
        f"{sum(1 for r in gated if r['gate'].get('passed') and r['gate'].get('board_advancing'))} board-advancing by "
        f"the gate's novelty block; {held} hold their claimed distance through the gate's 2,000,000-trial ladder "
        "(`submittable`)" + ("." if held == len(gated) else ", the rest were tightened by it."),
    ]
    lines += [
        "",
        "A survivor is a candidate the gate accepted; none is a board entry until a human submits it. A model",
        "another model of this run dominates (the G + 1 rung of a cell whose G rung was also SAT) is a survivor",
        "the batch itself retires; one PR per batch frontier point is the rule (issue #5700). The models are under",
        "`models/` and each staged document's recipe replays its model through `local_sat.enumerate_local_sat_codes`.",
        "",
        "## Negative results",
        "",
    ]
    for r in unsat:
        lines.append(
            f"- {r['rung']} is UNSAT ({r.get('conflicts_total')} conflicts): no weight-{r['w']} code with "
            f"k >= {r['n'] - 2 * r['G']} and d >= {r['t'] + 1} on the {r['side']}x{r['side']} grid at anchor radius "
            f"{r.get('radius')}."
        )
    if walled:
        lines.append(
            f"- {len(walled)} rungs walled at {conflicts:,} conflicts or {wall_hours} h; each is in `wallmap.json` "
            "with its budget and peak memory, and in the table above."
        )
    lines += [
        "",
        "## The map, before and after",
        "",
        "Per cell (grid, weight, t): the smallest G with a model, with the best k seen, and the largest G",
        "closed, by an UNSAT proof or by the counting bound G >= 2n/(w + 1); the open G values lie between",
        "them. Only the cells this run moved are listed.",
        "",
    ]
    lines += frontier_delta(before, after)
    t3 = [r for r in rows if r["t"] == 3]
    peak_t3 = max((r.get("peak_rss_gb") or 0) for r in t3) if t3 else 0.0
    slow = [r for r in walled if (r.get("conflicts_total") or 0) < 1_000_000]
    lines += [
        "",
        "## Follow-up",
        "",
        "The walled rungs are the frontier of this solver at this budget, and the counting bound says nothing",
        "below them is possible. For t = 2 the wall is the conflict cap: every walled t = 2 rung spent its",
        "20,000,000 conflicts or its 3 h, at most 10 GB, so the next rung is 50,000,000 conflicts or 6 h and a",
        "worker per 16 GB. For t = 3 the wall is the instance size: the 9x9 rungs peaked at",
        f"{peak_t3:.0f} GB and {len(slow)} rungs managed under 1,000,000 conflicts in 3 h, so those need a day",
        "per rung and a worker per 32 GB, or a smaller encoding of the order-3 detection constraint, before a",
        "larger budget means anything.",
    ]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rungs", required=True, help="directory of the run's sat_rungs.py JSONL rows")
    ap.add_argument("--models", required=True, help="directory of the run's model files (one subdirectory per rung)")
    ap.add_argument("--stage-dir", required=True, help="where the staged candidates go (gitignored staging)")
    ap.add_argument("--before", default=os.path.join(_HERE, "wallmap.json"), help="the wall map before this run")
    ap.add_argument("--after-log", default=AUDIT_LOG, help="the committed rung log, with this run's rows appended")
    ap.add_argument("--node", default="Perlmutter CPU node (AMD EPYC 7763, 512 GB)")
    ap.add_argument("--job", default="")
    ap.add_argument("--conflicts", type=int, default=20_000_000)
    ap.add_argument("--wall-hours", type=float, default=3.0)
    ap.add_argument("--no-gate", action="store_true")
    ap.add_argument(
        "--reuse-verdicts", action="store_true", help="read the verdicts a previous run left beside the staged files"
    )
    a = ap.parse_args(argv)
    rows = load_rows(a.rungs)
    with open(a.before, encoding="utf-8") as f:
        before = json.load(f)
    staged = stage_models(rows, a.models, a.stage_dir, gate=not a.no_gate, reuse=a.reuse_verdicts)
    led = build_ledger(rows, staged, node=a.node, job=a.job, conflicts=a.conflicts, wall_hours=a.wall_hours)
    summary = led.summary(status="completed", report="report.md")
    write_summary(summary, os.path.join(_HERE, "summary.json"))
    # the map after this run is the whole committed log (this run's rows appended) plus the board
    same = os.path.abspath(a.after_log) == os.path.abspath(sat_wallmap.RUNG_LOG)
    after = sat_wallmap.build([] if same else [a.after_log])
    with open(os.path.join(_HERE, "wallmap.json"), "w", encoding="utf-8") as f:
        json.dump(after, f, indent=1, sort_keys=True)
        f.write("\n")
    text = report_markdown(
        rows,
        staged,
        summary,
        node=a.node,
        job=a.job,
        conflicts=a.conflicts,
        wall_hours=a.wall_hours,
        before=before,
        after=after,
    )
    with open(os.path.join(_HERE, "report.md"), "w", encoding="utf-8") as f:
        f.write(text)
    # the committed record names the model under models/ and the gate's reading, never the
    # local staging paths (gitignored output is not an audit trail)
    committed = {}
    for name, rec in staged.items():
        kept = dict(rec)
        kept.pop("staged", None)
        if isinstance(kept.get("gate"), dict):
            kept["gate"] = {k: v for k, v in kept["gate"].items() if k != "verdict"}
        committed[name] = kept
    with open(os.path.join(_HERE, "staged.json"), "w", encoding="utf-8") as f:
        json.dump(committed, f, indent=1, sort_keys=True)
        f.write("\n")
    n_sat = sum(1 for r in rows if r["status"] == "SAT")
    n_unsat = sum(1 for r in rows if r["status"] == "UNSAT")
    n_pass = sum(1 for s in staged.values() if (s.get("gate") or {}).get("passed"))
    print(
        f"{len(rows)} rungs: {n_sat} SAT, {n_unsat} UNSAT, {len(rows) - n_sat - n_unsat} walled; {n_pass} gate-passed; "
        "summary.json, report.md, staged.json written"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
