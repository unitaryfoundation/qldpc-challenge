# The note template below is prose, so long lines are fine.
# ruff: noqa: E501
"""One pull request per final code: draft the note, title and construction, run ``qldpc submit``, open the PR.

The board takes one new code per PR, a note at ``notes/<slug>.md`` and a trivial certificate minted by
``qldpc submit``. The PR title names the rule and the parent. Credits come from the config. A human authorises
the filing; ``dry-run`` drafts everything and opens nothing.

``gh pr create`` needs GraphQL, which can be blocked; the PR is opened through the REST API instead
(``gh api repos/<repo>/pulls``). The PR body gets a generated-with line and is checked with
``verify/prepush_prose_check.sh`` first. It must not link a claude.ai session: the board's prose check rejects
private session links.
"""

import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULE = {"peel": "E-PEEL", "graft": "E-GRAFT"}
FOOT = "\n---\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n"


def draft(cfg, r, outdir):
    """Return the title, construction text, note file and layout for one manifest row."""
    facts = json.load(open(os.path.join(HERE, "facts.json")))
    n, k, d, w = r["n"], r["k"], r["d"], r["w"]
    pn, pk, pd, pw = r["parent_params"]
    par, rule = r["parent"], RULE[r["move"]]
    sector, q, order = r["args"]["sector"], r["args"]["q"], r["args"]["order"]
    words = {
        "peel": f"remove qubit {q}, which lies in exactly one {sector}-check, together with that check",
        "graft": f"remove qubit {q} and replace the {sector}-checks through it by sums of neighbours in the chain order {order}",
    }[r["move"]]
    title = f"[[{n},{k},{d}]] {rule} one-step child of [[{pn},{pk},{pd}]] (parent codes/{par}.json)"
    construction = (
        f"{rule} of the code-calculus ({r['move']}) applied to codes/{par}.json ([[{pn},{pk},{pd}]], check weight {pw}): {words}. "
        f"The child has n={n}, k={k}, check weight {w}. Found by campaign {facts['campaign']} (census of one-step children)."
    )
    ladder = "; ".join(f"{t:,} trials -> weight {x}" for t, x, *_ in r["ladder"])
    other = "Z" if sector == "X" else "X"
    note = f"""# [[{n},{k},{d}]] — {rule} one-step child of [[{pn},{pk},{pd}]] (codes/{par}.json)

## Direction & hypothesis

A one-step child of an existing board code, built by the code-calculus rule {rule}. The aim was a code in a cell
where no board entry has no larger n, no smaller k, no smaller d and no larger check weight, reached by one
small, exactly priced edit of a code that is already on the board.

## What was searched

All one-step children of the {facts["parents"]:,} CSS codes then on the board, by the rules peel and graft, one child per
class of qubits that look alike in the Tanner graph. {facts["children_screened"]:,} children were screened with
{facts["rung1_trials"]:,} random-witness trials; {facts["children_survived_rung1"]:,} survived; survivors clearly above the lowest
distance that is not dominated were searched again with {facts["rung2_trials"]:,} trials on a fresh seed; the survivors
were then checked against the board in their own cell and against each other, and only children not dominated by
another child were taken to the verifier.

## Evidence trail

Confirmation ladder for this child (lightest logical found on either side): {ladder}.
The claim [[{n},{k},{d}]] is a witness-backed upper bound on the distance, not an exact value.

## Dead ends

Most children die at the first screen (a lighter logical operator is found) or are dominated by an existing entry
or by another child.

## Tools

Models: {cfg.models.replace(", ", " and ")}, run in the {cfg.harness} agent harness, with the repository kit
(`research/kit/surrogate.py` random-witness search, `research/kit/frontier.py`, `research/kit/coordination.py`).
About {facts["cpu_hours"]} CPU-hours of search in total, plus the verifier.

## Reproduction

Take `codes/{par}.json` and its checks. Rule {rule}, sector {sector}, qubit {q}{"" if order is None else f", chain order {order}"}:
{words}. Then delete qubit {q} from every {other}-check. The result is this entry's checks. Qubit numbers are those of
`codes/{par}.json`. The campaign's `onestep` package rebuilds any child from (parent, move, args).
"""
    doc = json.load(open(r["path"]))
    loc = doc.get("locality") or {}
    try:
        pl = json.load(open(os.path.join(cfg.root, "codes", f"{par}.json"))).get("locality") or {}
        by = (pl.get("contributed_by") or {}).get("by")
        if loc.get("coordinates") and by:
            note += f"\nThe layout is the parent's layout with qubit {q} removed; the parent's layout was contributed by {', '.join(by)}.\n"
    except OSError:
        pass
    os.makedirs(outdir, exist_ok=True)
    nf = os.path.join(outdir, f"{n}-{k}-{d}.note.md")
    open(nf, "w").write(note)
    return title, construction, nf, loc


def submit_cmd(cfg, r, outdir, mode):
    title, construction, nf, loc = draft(cfg, r, outdir)
    cmd = [
        sys.executable,
        os.path.join(cfg.root, "cli", "qldpc.py"),
        "submit",
        r["path"],
        "--authors",
        ",".join(cfg.authors),
        "--model",
        cfg.models,
        "--harness",
        cfg.harness,
        "--family",
        r["family"],
        "--construction",
        construction,
        "--note-file",
        nf,
        "--pr-title",
        title,
        "--json",
        mode,
    ]
    if loc.get("coordinates"):
        cmd += ["--layers", str(loc.get("layers") or 1)]
    return title, cmd


def file_all(
    cfg,
    manifest,
    outdir,
    mode="--dry-run",
    start=0,
    end=None,
    base_ref="origin/main",
    repo="unitaryfoundation/qldpc-challenge",
):
    """Submit each manifest row not already in ``<outdir>/prs.jsonl`` (resumable); ``mode`` is ``--dry-run`` or ``--open-pr``."""
    rows = json.load(open(manifest))
    end = len(rows) if end is None else end
    os.makedirs(outdir, exist_ok=True)
    ledger = os.path.join(outdir, "prs.jsonl")
    done = {json.loads(line)["idx"] for line in open(ledger)} if os.path.exists(ledger) else set()
    for i in range(start, end):
        if i in done:
            continue
        r = rows[i]
        rec = dict(idx=i, n=r["n"], k=r["k"], d=r["d"], parent=r["parent"], move=r["move"])
        t0 = time.time()
        try:
            if mode == "--open-pr":
                subprocess.run(["git", "fetch", "-q", "origin", "main"], cwd=cfg.root, check=True)
                subprocess.run(["git", "checkout", "-q", "--detach", base_ref], cwd=cfg.root, check=True)
            title, cmd = submit_cmd(cfg, r, outdir, mode)
            p = subprocess.run(cmd, capture_output=True, check=False, text=True, cwd=cfg.root, timeout=3300)
            text = p.stdout + p.stderr
            if mode != "--open-pr":
                rec.update(status="dry-run" if p.returncode == 0 else "dry-run-failed", title=title, tail=text[-400:])
            else:
                slug = f"{r['n']}-{r['k']}-{r['d']}"
                branch = f"submit-{slug}"
                m = re.search(r"drafted PR body is at (\S+\.md)", text)
                pushed = subprocess.run(
                    ["git", "ls-remote", "--heads", "origin", branch],
                    capture_output=True,
                    check=False,
                    text=True,
                    cwd=cfg.root,
                ).stdout.strip()
                if not pushed:
                    rec.update(status="not-pushed", tail=text[-600:])
                elif not m:
                    rec.update(status="no-body", tail=text[-600:])
                else:
                    bp = os.path.join(outdir, f"body-{slug}.md")
                    open(bp, "w").write(open(m.group(1)).read() + FOOT)
                    pc = subprocess.run(
                        ["bash", "verify/prepush_prose_check.sh", bp],
                        capture_output=True,
                        check=False,
                        text=True,
                        cwd=cfg.root,
                    )
                    if pc.returncode != 0:
                        rec.update(status="prose-failed", tail=pc.stdout[-500:] + pc.stderr[-300:])
                    else:
                        g = subprocess.run(
                            [
                                "gh",
                                "api",
                                f"repos/{repo}/pulls",
                                "-f",
                                f"title={title}",
                                "-f",
                                f"head={branch}",
                                "-f",
                                "base=main",
                                "-F",
                                f"body=@{bp}",
                                "--jq",
                                ".number",
                            ],
                            capture_output=True,
                            check=False,
                            text=True,
                            cwd=cfg.root,
                        )
                        rec.update(
                            status="opened" if g.returncode == 0 else "pr-failed",
                            pr=g.stdout.strip(),
                            tail=g.stderr[-300:],
                        )
        except Exception as e:
            rec.update(status="error", tail=f"{type(e).__name__}: {e}"[:300])
        rec["seconds"] = round(time.time() - t0)
        open(ledger, "a").write(json.dumps(rec) + "\n")
        print(rec["idx"], rec["n"], rec["k"], rec["d"], rec["status"], rec.get("pr", ""), flush=True)
