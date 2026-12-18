"""What the distance gate is about to cost, for verify.yml's step summary.

verify.yml's `expected gate budget by n` step (issue #7802) names each code
entry a pull request added or modified, its n, and the band the gate's run
time was measured in for that n, so a long run reads as expected rather than
stuck. Issue #9074 moved it here from an inline heredoc in the workflow.

  python3 verify/ci_gate_budget.py <base sha>

Run from the root of the submitted tree; prints Markdown on stdout. Advisory:
an entry it cannot read is left out, and it never fails the step on one.
verify/test_ci_gate_budget.py runs it.
"""

import json
import subprocess
import sys


def band(n):
    """Return the measured gate run time for an entry of length n (issue #7799)."""
    if n < 300:
        return "about 3 min (n < 300)"
    if n < 600:
        return "about 14 min (300 <= n < 600)"
    return "about 31 min, up to the 90-minute cap of the accelerated pass (n >= 600)"


def changed_entries(base):
    """Return the codes/*.json paths added or modified since `base`; empty if git fails."""
    out = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=AM", f"{base}...HEAD", "--", "codes/*.json"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return out.split()


def report(paths):
    """Return the step-summary Markdown for these entry paths, as a list of lines."""
    rows = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                n = int(json.load(f)["n"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        rows.append(f"| `{path}` | {n} | {band(n)} |")
    if not rows:
        return ["expected gate budget: no changed code entries to estimate"]
    return [
        "### Expected gate budget (issue #7802)",
        "",
        "| entry | n | measured band over the 100 PRs before 2026-11-30 |",
        "|---|---:|---|",
        "\n".join(rows),
        "",
        "The gate's own progress lines below say how far the accelerated pass is; a run past its "
        "band is slow, not stuck, until the job's 130-minute cap (issue #7799).",
    ]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: ci_gate_budget.py <base sha>", file=sys.stderr)
        return 2
    print("\n".join(report(changed_entries(argv[0]))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
