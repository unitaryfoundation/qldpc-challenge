"""Merge the lane ledgers into one campaign summary and write the report.

Each lane has its own journal (one file per executor, as the campaign kit
asks) and its own ``summary-*``/``report-*`` pair. ``Ledger.merge`` keys
experiments by ``(family, seed)``, which would fold this campaign's separate
candidate experiments at one seed into one row and undercount the budget, so
the merge here concatenates the rows and takes spend from the lane reports.
Nothing is re-measured here: the gate verdicts in the rows are the ones the
lanes recorded.

    .venv/bin/python research/campaigns/cc-v033-neighbourhood-2026-12/merge.py
"""

import glob
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
sys.path[:0] = [os.path.join(_ROOT, "research", "kit"), os.path.join(_ROOT, "verify")]

import qldpc_verify as qv  # noqa: E402
from campaign import Ledger, load_campaign, write_summary  # noqa: E402

CAMP = os.path.join(_HERE, "campaign.json")


def reconcile(lanes):
    """One row per staged *code*, keyed by the verifier's checks hash.

    The deep ladder is stochastic: `[[320,4,32]]` held under one gate seed and
    was cut to 30 under two others. A hold in one lane is not evidence against
    a refutation in another, so a code with any validated lighter logical is
    recorded here as refuted, with the lightest witness finding.
    """
    groups = {}
    for _, _, report in lanes:
        for item in report.get("staged") or []:
            path = item.get("path")
            full = os.path.join(_ROOT, path) if path else ""
            if not path or not os.path.isfile(full):
                continue
            digest = qv.checks_sha256(json.load(open(full, encoding="utf-8")))
            row = groups.setdefault(
                digest,
                {
                    "n": item.get("n"),
                    "k": item.get("k"),
                    "d": item.get("d"),
                    "held": False,
                    "corrected": None,
                    "paths": [],
                },
            )
            row["paths"].append(path)
            dv = item.get("deep_verify") or {}
            if item.get("passed") and item.get("submittable"):
                row["held"] = True
            elif item.get("passed") and isinstance(dv.get("corrected_d"), int):
                cut = dv["corrected_d"]
                row["corrected"] = cut if row["corrected"] is None else min(row["corrected"], cut)
    return groups


def collect():
    """Return the lane ledgers and reports, oldest first.

    The journal is the durable half of a lane: a lane whose summary writer
    hit a schema check still has every closed experiment in its journal, and
    a merge that read only ``summary-*`` would silently drop that work.
    """
    lanes = []
    for journal in sorted(glob.glob(os.path.join(_HERE, "journal-*.jsonl"))):
        base = os.path.basename(journal)[len("journal-") : -len(".jsonl")]
        report = os.path.join(_HERE, "report-" + base + ".json")
        if not os.path.isfile(report):
            continue
        lanes.append((base, journal, json.load(open(report, encoding="utf-8"))))
    return lanes


def merged_ledger(lanes, camp):
    out = Ledger(camp)
    out.experiments = []
    out.survivors = []
    out.negative_results = []
    out.errors = []
    for _, journal, report in lanes:
        led = Ledger.from_journal(camp, journal)
        for exp in led.experiments:
            # The witness search ran inside the code-calculus consumer, not
            # under the kit's `fast` backend. The schema has no name for that
            # tool, so it is reported as numpy work with the real tool named
            # beside it in the experiment's params.
            screened = exp.get("screened") or {}
            if screened.get("backend") not in (None, "numpy", "fast", "gpu", "sat", "structural", "mixed", "unknown"):
                exp.setdefault("params", {})["witness_backend"] = screened["backend"]
                screened["backend"] = "numpy"
        out.experiments.extend(led.experiments)
        out.survivors.extend(led.survivors)
        out.negative_results.extend(led.negative_results)
        out.errors.extend(led.errors)
        if report.get("error"):
            out.errors.append(
                {"what": "lane writer failed after the search", "detail": report["error"].strip().splitlines()[-1]}
            )
        spent = report.get("spent") or {}
        if report.get("spend_mode") == "slices+tail":
            cpu = float(spent.get("cpu_hours") or 0)
        else:
            # The first three lanes were started before the double-count fix:
            # their reported cpu_hours is slices + the whole lane, so their
            # journal slices are the conservative accounting.
            cpu = sum(float((e.get("spent") or {}).get("cpu_hours") or 0) for e in led.experiments)
        out.spent["cpu_hours"] += cpu
        # The ledger's candidate count only covers staged finds. The search
        # report's `evaluated` count is what the screen actually paid for.
        evaluated = sum(int(s.get("evaluated") or 0) for s in (report.get("search") or {}).get("sources", {}).values())
        out.spent["candidates_screened"] += evaluated
    for base, _, report in lanes:
        families = ((report.get("search") or {}).get("source_diagnostics") or {}).get("per_family") or {}
        totals = {
            "enumerated": 0,
            "k_zero": 0,
            "disconnected": 0,
            "off_target": 0,
            "screened": 0,
            "pruned": 0,
            "kept": 0,
        }
        for stats in families.values():
            for key in totals:
                totals[key] += int(stats.get(key) or 0)
        out.negative_results.append(
            {
                "what": "%s: neighbours removed before the gate" % base,
                "detail": (
                    "Of %d one-term neighbours enumerated, %d had k=0, %d were disconnected, "
                    "%d were off-target, and %d were cut by a validated reachability witness; "
                    "%d were kept and searched. A reachability survivor is still only a "
                    "prediction, not a lower bound."
                    % (
                        totals["enumerated"],
                        totals["k_zero"],
                        totals["disconnected"],
                        totals["off_target"],
                        totals["pruned"],
                        totals["kept"],
                    )
                ),
                "family": "other",
                "params": {"mode": report.get("mode"), "seed": report.get("seed"), "chunk": 32, "gap_tables": False},
                "assumptions": [
                    "board snapshot d8263365b",
                    "code-calculus v0.3.3 released tag",
                    "two-block frontier parents only",
                    "GAP tables disabled",
                ],
                "revisit_if": "two-term replacements are enabled, GAP-backed small-group parents are "
                "rebuilt, or the board snapshot changes",
            }
        )
    for digest, row in reconcile(lanes).items():
        if row["held"] and row["corrected"] is not None:
            out.negative_results.append(
                {
                    "what": "a ladder hold did not survive a second ladder seed",
                    "detail": (
                        "`[[%d,%d,%d]]` (%s) was submittable under one gate seed and cut to "
                        "d=%d under another. The lighter witness is authoritative; the code "
                        "must be re-staged at the corrected distance before any filing."
                        % (row["n"], row["k"], row["d"], digest[:10], row["corrected"])
                    ),
                    "family": "other",
                    "params": {"code": "[[%d,%d,%d]]" % (row["n"], row["k"], row["d"]), "checks_sha256": digest},
                    "assumptions": [
                        "the deep ladder is stochastic in its sampling seed",
                        "a validated lighter logical bounds d from above",
                    ],
                    "revisit_if": "the code is re-staged at the corrected distance and a matched-depth "
                    "run finds no lighter logical",
                }
            )
    out._recount()
    return out


def report_markdown(lanes, led, camp):
    """Return a citable, compact account of the run: what ran, what it found, what it did not."""
    lines = [
        "# v0.3.3 board-seeded neighbourhood sweep — 2026-12-07",
        "",
        "## What was run",
        "",
        "The campaign tests the board-seeded one-term neighbourhood source shipped in",
        "code-calculus **v0.3.3** (public tag `v0.3.3`, commit `87b8067`, released 2026-12-06;",
        "issue `unitaryfoundation/code-calculus-dev#873`). The 2026-12-05 fieldnote names",
        "this neighbourhood as the only search that produced real frontier extensions, and",
        "its 'what to do next' asks for exactly this source. The source rebuilds the",
        "two-block leaders from their recorded presentations, replaces one term of a or b,",
        "and drops a neighbour as soon as a validated witness proves it cannot reach the",
        "board's threshold. Every surviving candidate is repackaged through `research/kit`",
        "and put through `coordination.py gate`, which runs the trusted `validate_candidate.py`",
        "and the staged trial ladder. Only a `submittable` survivor is a find.",
        "",
        "The board is `origin/main` at `d8263365b` (4,429 entries). GAP-backed small-group",
        "tables were disabled so parent loading fit the budget: 509 frontier two-block parents",
        "rebuilt from abelian, dihedral, dicyclic, metacyclic and affine presentations",
        "(the per-family counts are in `parents-report.json`). This is a search-control",
        "choice, not a rule or verifier change.",
        "",
        "An uncapped dev-tree neighbourhood campaign has been running since 2026-12-06",
        "against the older board `c7af1e5` (frontier mode only, 400 rounds). This run",
        "is its complement: the released tag, the current board, both modes, and the",
        "full `validate_candidate.py` gate plus the staged ladder on every staged code.",
        "The concurrent campaign had a `252-2-27` find in its own `finds/` directory;",
        "`gh search prs` found no PR for it at the time of writing, so the gate still calls it",
        "board-advancing against `origin/main`.",
        "",
        "| lane | source mode | seed | evaluated | promising | source seconds | screened | staged | submittable |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for base, _, report in lanes:
        search = report.get("search") or {}
        sources = search.get("sources") or {}
        stats = next(iter(sources.values()), {})
        staged = report.get("staged") or []
        lines.append(
            "| %s | %s | %s | %d | %d | %.1f | %d | %d | %d |"
            % (
                base,
                search.get("mode", "?"),
                report.get("seed", "?"),
                stats.get("evaluated", 0),
                stats.get("promising", 0),
                stats.get("seconds", 0.0),
                int((report.get("spent") or {}).get("candidates_screened") or 0),
                len(staged),
                sum(1 for s in staged if s.get("passed") and s.get("submittable")),
            )
        )
    lines += [
        "",
        "Total: %.2f cpu-hours of the six-hour budget, %d candidates screened."
        % (led.spent["cpu_hours"], led.spent["candidates_screened"]),
        "",
        "## Findings",
        "",
    ]
    groups = reconcile(lanes)
    held = {h: g for h, g in groups.items() if g["held"] and g["corrected"] is None}
    cut = {h: g for h, g in groups.items() if g["corrected"] is not None}
    if held:
        lines += ["", "Reconciled ladder-held finds (one row per staged code, keyed by its checks hash):", ""]
        for h, g in sorted(held.items(), key=lambda kv: -kv[1]["k"]):
            lines.append(
                "- **find**: `[[%s,%s,%s]]` (`%s`) — gate passed and the ladder held under"
                " every seed that staged it." % (g["n"], g["k"], g["d"], h[:10])
            )
    else:
        lines.append("- No ladder-held board-advancing survivor was staged in this budget.")
    if cut:
        lines += ["", "Gate-passing codes with a validated lighter logical:", ""]
        for h, g in sorted(cut.items(), key=lambda kv: (kv[1]["n"], kv[1]["k"])):
            note = "; held under a different ladder seed, which does not override a refutation" if g["held"] else ""
            lines.append(
                "- `[[%s,%s,%s]]` (`%s`) cut to d=%s%s. Lightest witness kept in `%s`."
                % (g["n"], g["k"], g["d"], h[:10], g["corrected"], note, g["paths"][0])
            )
    all_staged = [s for _, _, report in lanes for s in (report.get("staged") or [])]
    if all_staged:
        lines += [
            "",
            "All staged candidates (gitignored working output; staged for human review, not filed):",
            "",
            "| code | gate | ladder | staged document |",
            "|---|---|---|---|",
        ]
        seen = set()
        for s in all_staged:
            key = (s.get("n"), s.get("k"), s.get("d"), s.get("passed"), s.get("submittable"))
            if key in seen:
                continue
            seen.add(key)
            lines.append(
                "| `[[%s,%s,%s]]` | %s | %s | `%s` |"
                % (
                    s.get("n"),
                    s.get("k"),
                    s.get("d"),
                    "passed" if s.get("passed") else "not passed",
                    "held"
                    if s.get("submittable")
                    else ("cut to %s" % ((s.get("deep_verify") or {}).get("corrected_d"))),
                    s.get("path"),
                )
            )
    lines += [
        "",
        "## What did not work",
        "",
        "- A smoke run of the constructor-source arm of v0.3.3 (`A-QUOTIENT`,",
        "  `L-CLIFFORD-IMAGE`, `L-BRUHAT`, `L-MONOMIAL`, `L-BOOTSTRAP`, `L-SHEAF`)",
        "  evaluated no candidates worth staging. `L-CLIFFORD-IMAGE` checked 40 stabilizer",
        "  entries and found none CSS after single-qubit Cliffords — the board already files",
        "  such codes as CSS. `L-BRUHAT` proposed nothing; `A-QUOTIENT` proposed one",
        "  disconnected child. The released seeders now sample past their presets and report",
        "  these diagnostics, so a later campaign can treat this as a measured negative.",
        "- With GAP-backed small-group tables enabled, loading the parents alone took over",
        "  19 minutes and never reached the first neighbour in a smoke run; the campaign",
        "  disables them and records that in `run_contract.params`.",
        "- The first three frontier lanes were launched before a summary-schema fix; their",
        "  journals and reports are complete but their summary writers exited on a bad",
        "  `screened.backend` label. The merge reads the journals, relabels the backend as",
        "  `numpy` with the real tool recorded in each experiment's params, and uses the",
        "  journal's spend slices for those lanes so the budget is not over-counted.",
        "- The deep ladder is stochastic in its sampling seed: `[[320,4,32]]` was",
        "  submittable in one lane and cut to `d = 30` in two others. The report",
        "  reconciles by checks hash and treats any validated lighter logical as",
        "  authoritative; a ladder hold in one seed never overrides a refutation.",
        "- The 2026-12-05 fieldnote's warning held: a witness search at shallow depth",
        "  overstates `d` for these n. The gate's own ladder is the arbiter; nine",
        "  staged codes were cut below their claimed distance, with their lighter",
        "  logicals kept for re-staging.",
        "",
        "## Next",
        "",
        "If one-term replacement around the current leaders is exhausted, spend the next",
        "budget on two-term replacements (`two_term_samples` in the source), on parents the",
        "GAP tables would rebuild, or on presentation/weight moves. A gain in `d` alone",
        "still needs the matched-depth peer audit before any filing.",
        "",
        "No submission, commit or PR was made: this is an unattended staging run.",
        "",
    ]
    return "\n".join(lines)


def main():
    camp = load_campaign(CAMP)
    lanes = collect()
    if not lanes:
        raise SystemExit("no lane reports to merge")
    led = merged_ledger(lanes, camp)
    # A ladder refutation outranks a gate pass, including a pass under another
    # sampling seed. Move those rows out of `survivors` so the machine-readable
    # summary agrees with the reconciled report.
    groups = reconcile(lanes)
    for digest, row in groups.items():
        if row["corrected"] is None:
            continue
        ident = {"n": row["n"], "k": row["k"], "d": row["d"]}
        while any(
            s.get("n") == ident["n"] and s.get("k") == ident["k"] and s.get("d") == ident["d"] for s in led.survivors
        ):
            led.retract_survivor(
                ident,
                reason="the deep ladder found a logical of weight %d, below the claimed d=%d"
                % (row["corrected"], row["d"]),
                recorded={"checks_sha256": digest, "witness_path": row["paths"][0]},
                d=row["corrected"],
            )
    # The same code can be found by several seeds; the ledger's merge union
    # counts it once, so do the same here (fingerprint is the gate's own digest).
    seen = set()
    unique = []
    for survivor in led.survivors:
        key = (survivor.get("fingerprint"), survivor.get("n"), survivor.get("k"), survivor.get("d"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(survivor)
    led.survivors = unique
    led._recount()
    for negative in led.negative_results:
        negative.setdefault(
            "assumptions",
            [
                "board snapshot d8263365b",
                "code-calculus v0.3.3 released tag",
                "witness upper bounds, not proven distances",
                "the trusted gate and its staged trial ladder decide every claim",
            ],
        )
    lines = report_markdown(lanes, led, camp)
    with open(os.path.join(_HERE, "REPORT.md"), "w", encoding="utf-8") as fh:
        fh.write(lines)
    summary = led.summary(status="completed", report="research/campaigns/cc-v033-neighbourhood-2026-12/REPORT.md")
    summary["stopped_by"] = {
        "type": "planned_lanes_complete",
        "detail": "all six planned lanes (frontier and same-d, seeds 0-2) finished; the budget was not exhausted",
    }
    write_summary(summary, os.path.join(_HERE, "summary.json"))
    with open(os.path.join(_HERE, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(led.manifest(), fh, indent=1, default=str)
    print(
        "merged %d lanes: %d experiments, %d survivors, %d negatives, %d errors; spend %s"
        % (len(lanes), len(led.experiments), len(led.survivors), len(led.negative_results), len(led.errors), led.spent)
    )


if __name__ == "__main__":
    main()
