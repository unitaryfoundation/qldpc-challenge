#!/usr/bin/env python3
"""Run emlint on the circuits a pull request changes, and report without judging.

Stage 1 of issue #17713. `.github/workflows/emlint-advisory.yml` runs this; it
is not part of the verifier and no verdict reads its output.

    python research/audits/emlint_advisory.py --emlint <emlint executable> \
        [--root .] [--base HEAD^1] [--head HEAD] [--summary FILE]

For the difference between the two trees `--base` and `--head` it runs

* `emlint check --circuit` on every added or modified `circuits/**/*.stim`, and
* `emlint verify-witness` on every `circuit.d_circ` witness of every changed
  entry (its `codes/<slug>.json` or one of its circuits changed).

It writes a Markdown summary to `--summary` (default: `$GITHUB_STEP_SUMMARY`,
else stdout) and prints one `::warning` workflow command per finding.

The exit status is 0 whatever emlint finds, because cli/merge_eligible_prs.py
refuses a head on which any workflow failed. An emlint run that crashes, times
out or prints something unreadable is counted apart from the findings and leads
the summary, and one that saw an empty or partial model is listed as not
checked, so "no findings" is never printed for a circuit nobody checked.

The files are untrusted. They are read as blobs from git, never through the
checkout, so a symlink is not followed, and copied under fixed names into an
empty directory. emlint runs there with no inherited environment, a time limit
and an address-space limit. Every string that came from a file, or from emlint
quoting one, passes `plain` before it is printed.
"""

import argparse
import json
import os
import re
import resource
import subprocess
import sys
import tempfile
import time

CIRCUIT = re.compile(r"circuits/(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+\.stim")
MEMORY = re.compile(r"circuits/([A-Za-z0-9._-]+)/memory_([a-z])\.stim")
ENTRY = re.compile(r"codes/([A-Za-z0-9._-]+)\.json")
BASIS = re.compile(r"[A-Z]")

MAX_BLOB = 16 * 1024 * 1024  # circuits are capped at 2 MB by verify/check_added_blobs.py
MAX_WITNESS = 4096  # indices; keeps the argument far below the kernel's 128 KiB limit
MAX_OUTPUT = 64 * 1024 * 1024
MEMORY_LIMIT = 8 * 1024**3
MAX_ANNOTATIONS = 9  # GitHub shows ten warnings per step; the last one says how many are left

# Warnings that restate a declared d_circ <= 2 (issue #690, Dec 20 measurements):
# correctability failed on exactly the 886 entries that declare one, and
# high_probability_mechanisms on 32 of those and nowhere else.
EXPECTED_AT_2 = ("correctability", "high_probability_mechanisms")

FAILURE, FINDING, EXPECTED, CLEAN, NOT_RUN = "tool failure", "finding", "expected", "clean", "not run"


class ToolFailure(Exception):
    """emlint did not produce a report; says nothing about the circuit."""


def plain(text, limit=300):
    """Return `text` as one inert line: no control characters, code-span or command syntax."""
    text = "".join(c if c.isprintable() else " " for c in str(text))
    text = " ".join(text.replace("`", "'").replace("##[", "## [").replace("::", ": :").split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def annotation(title, message, path=None):
    """Return a `::warning` workflow command with every field escaped."""

    def escape(value, prop):
        value = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        return value.replace(":", "%3A").replace(",", "%2C") if prop else value

    fields = [f"title={escape(plain(title), True)}"]
    if path:
        fields.insert(0, f"file={escape(path, True)}")
    return f"::warning {','.join(fields)}::{escape(plain(message, 600), False)}"


def git(root, *args):
    """Return the standard output of a git command as bytes."""
    return subprocess.run(["git", "-C", root, *args], check=True, capture_output=True).stdout


def read_blob(root, ref, path):
    """Return the bytes of a regular file at `ref`, or None if it is absent.

    Raises ValueError for a symlink, a submodule or a file over MAX_BLOB.
    """
    row = git(root, "ls-tree", "-z", ref, "--", path).split(b"\0")[0]
    if not row:
        return None
    mode, _, oid = row.split(b"\t", 1)[0].decode().split()
    if mode not in ("100644", "100755"):
        raise ValueError("not a regular file")
    if int(git(root, "cat-file", "-s", oid)) > MAX_BLOB:
        raise ValueError(f"larger than {MAX_BLOB} bytes")
    return git(root, "cat-file", "blob", oid)


def changed(root, base, head):
    """Return (circuit paths, entry slugs, unusable paths) the change adds or modifies."""
    names = git(root, "diff", "--name-only", "--no-renames", "--diff-filter=AMT", "-z", base, head, "--")
    circuits, slugs, unusable = [], set(), []
    for raw in names.split(b"\0"):
        path = raw.decode("utf-8", "replace")
        if path.startswith("circuits/") and path.endswith(".stim"):
            if not CIRCUIT.fullmatch(path):
                unusable.append(path)
                continue
            circuits.append(path)
            if match := MEMORY.fullmatch(path):
                slugs.add(match.group(1))
        elif match := ENTRY.fullmatch(path):
            slugs.add(match.group(1))
    return sorted(circuits), sorted(slugs), unusable


def declared(root, head, slug):
    """Return {basis: (value, witness)} for an entry, or raise ValueError if it cannot be read."""
    blob = read_blob(root, head, f"codes/{slug}.json")
    if blob is None:
        return {}
    try:
        doc = json.loads(blob)
    except RecursionError as exc:
        raise ValueError("nested too deeply") from exc
    circuit = doc.get("circuit") if isinstance(doc, dict) else None
    if circuit is None:
        return {}
    sides = circuit.get("d_circ") if isinstance(circuit, dict) else None
    if not isinstance(sides, dict):
        raise ValueError("circuit.d_circ is not an object")
    out = {}
    for basis, side in sorted(sides.items()):
        value = side.get("value") if isinstance(side, dict) else None
        witness = side.get("witness") if isinstance(side, dict) else None
        if (
            not BASIS.fullmatch(basis)
            or type(value) is not int
            or not isinstance(witness, list)
            or not 0 < len(witness) <= MAX_WITNESS
            or any(type(i) is not int or not 0 <= i < 2**63 for i in witness)
        ):
            raise ValueError("a circuit.d_circ side has no usable value and witness")
        out[basis] = (value, witness)
    return out


def _limits():
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT, MAX_OUTPUT))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run_emlint(emlint, args, blob, timeout):
    """Run emlint on `blob` in an empty directory and return (exit code, parsed JSON)."""
    with tempfile.TemporaryDirectory() as tmp:
        work = os.path.join(tmp, "work")
        os.mkdir(work)
        # emlint reads the nearest pyproject.toml at or above its working directory.
        open(os.path.join(work, "pyproject.toml"), "w").close()
        with open(os.path.join(work, "circuit.stim"), "wb") as fh:
            fh.write(blob)
        out, err = os.path.join(tmp, "out"), os.path.join(tmp, "err")
        with open(out, "wb") as fout, open(err, "wb") as ferr:
            try:
                code = subprocess.run(
                    [emlint, *args],
                    cwd=work,
                    env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                    stdin=subprocess.DEVNULL,
                    stdout=fout,
                    stderr=ferr,
                    timeout=timeout,
                    preexec_fn=_limits,
                    check=False,
                ).returncode
            except subprocess.TimeoutExpired:
                raise ToolFailure(f"stopped at the {timeout:.0f} s limit") from None
            except OSError as exc:
                raise ToolFailure(f"could not start emlint: {exc}") from exc
        with open(out, "rb") as fh:
            text = fh.read()
        with open(err, "rb") as fh:
            last = (fh.read().decode("utf-8", "replace").strip().splitlines() or ["no error output"])[-1]
    try:
        report = json.loads(text)
    except (ValueError, RecursionError):
        report = None
    if code not in (0, 1, 2, 3) or not isinstance(report, dict):
        raise ToolFailure(f"exit {code} without a readable report: {last}")
    return code, report


def judge_check(code, report, value):
    """Return [(status, check name, message)] for one `emlint check` report."""
    if code == 3:
        if "error" not in report:
            raise ToolFailure("exit 3 without an error message")
        return [(FINDING, "unreadable circuit", str(report["error"]))]
    results = report.get("results")
    if not isinstance(results, list) or not results or not all(isinstance(r, dict) for r in results):
        raise ToolFailure("the report has no results")
    rows = []
    for r in results:
        name, status = str(r.get("name")), r.get("status")
        if status == "inconclusive":
            rows.append((FINDING, name, f"inconclusive: {r.get('message')}"))
        elif status == "verdict" and r.get("passed") is not True and r.get("severity") in ("error", "warning"):
            if name in EXPECTED_AT_2 and value is not None and value <= 2:
                rows.append((EXPECTED, name, f"the entry declares d_circ = {value}"))
            else:
                claim = ""
                if name == "correctability" and value is not None:
                    claim = f"the entry declares d_circ = {value}; "
                rows.append((FINDING, name, f"{r['severity']}: {claim}{r.get('message')}"))
    if not rows and code != 0:
        raise ToolFailure(f"exit {code}, but the report names no failing check")
    # Every check passes on an empty model, and a partial one hides what emlint did not read.
    if report.get("is_vacuous"):
        rows.append((NOT_RUN, "is_vacuous", "the circuit has no error mechanisms, so there was nothing to check"))
    if unknown := report.get("unknown_instructions"):
        rows.append((NOT_RUN, "unknown_instructions", f"emlint checked only part of the model; not read: {unknown}"))
    return rows


def judge_witness(code, report, value):
    """Return [(status, check name, message)] for one `emlint verify-witness` report."""
    if report.get("status") == "logical_fault" and code == 0:
        weight = report.get("weight")
        if weight == value:
            return []
        return [(FINDING, "witness weight", f"the entry declares d_circ = {value}, emlint counts weight {weight}")]
    if report.get("status") in ("not_a_witness", "invalid_input") and code in (1, 3):
        return [(FINDING, "witness rejected", f"{report['status']}: {report.get('reason') or report.get('error')}")]
    raise ToolFailure(f"exit {code} with status {report.get('status')!r}")


def collect(root, base, head, emlint, timeout, budget):
    """Run every job and return [{what, path, seconds, rows}], rows as the judges return them."""
    circuits, slugs, unusable = changed(root, base, head)
    records, claims = [], {}

    def add(what, path, rows, seconds=0.0):
        records.append({"what": what, "path": path, "rows": rows, "seconds": seconds})

    for path in unusable:
        add("check", None, [(NOT_RUN, "path", f"unexpected characters in {path}")])
    for slug in slugs:
        try:
            claims[slug] = declared(root, head, slug)
        except ValueError as exc:
            add("entry", f"codes/{slug}.json", [(NOT_RUN, "witnesses", str(exc))])

    jobs = []
    for path in circuits:
        match = MEMORY.fullmatch(path)
        value = claims.get(match.group(1), {}).get(match.group(2).upper(), (None,))[0] if match else None
        jobs.append(("check", path, ["check", "--circuit", "--format", "json", "circuit.stim"], judge_check, value))
    for slug, sides in claims.items():
        for basis, (value, witness) in sides.items():
            args = ["verify-witness", "--format", "json", "circuit.stim", ",".join(map(str, witness))]
            jobs.append(("witness", f"circuits/{slug}/memory_{basis.lower()}.stim", args, judge_witness, value))

    start = time.monotonic()
    for what, path, args, judge, value in jobs:
        left = budget - (time.monotonic() - start)
        if left <= 0:
            add(what, path, [(NOT_RUN, "budget", f"the {budget:.0f} s budget was spent before this one")])
            continue
        began = time.monotonic()
        try:
            blob = read_blob(root, head, path)
            if blob is None:
                rows = [(NOT_RUN, "file", "the circuit is not in the tree")]
            else:
                rows = judge(*run_emlint(emlint, args, blob, min(timeout, left)), value)
        except ValueError as exc:
            rows = [(NOT_RUN, "file", str(exc))]
        except ToolFailure as exc:
            rows = [(FAILURE, "emlint", str(exc))]
        add(what, path, rows, time.monotonic() - began)
        print(f"{what} {path}: {outcome(rows)} ({records[-1]['seconds']:.1f} s)", flush=True)
    return records


def outcome(rows):
    """Return the most serious status among a record's rows."""
    present = {status for status, _, _ in rows}
    return next((s for s in (FAILURE, FINDING, NOT_RUN, EXPECTED) if s in present), CLEAN)


def render(records, version):
    """Return the Markdown summary."""
    count = dict.fromkeys((FAILURE, FINDING, NOT_RUN, EXPECTED, CLEAN), 0)
    for r in records:
        count[outcome(r["rows"])] += 1
    lines = [f"## emlint (advisory, `{plain(version)}`)", ""]
    if count[FAILURE]:
        lines += [
            f"**emlint did not complete on {count[FAILURE]} of {len(records)} runs.** Those were not checked.",
            "",
        ]
    if count[NOT_RUN]:
        what = "runs were skipped, or saw an empty or partial model"
        lines += [f"**{count[NOT_RUN]} of {len(records)} {what}.** Those were not checked.", ""]
    if not records:
        lines += ["No circuit or `d_circ` witness changed.", ""]
    lines += [
        "Nothing here blocks a merge or changes a verdict: the `verify` workflow judges the entry.",
        "`expected` means a warning that restates a declared `d_circ` of 2 or less. It is not a defect.",
        "",
    ]
    if records:
        lines += ["| run | circuit | result | time |", "| --- | --- | --- | --- |"]
        for r in records[:200]:
            where = f"`{r['path']}`" if r["path"] else "(see below)"
            lines.append(f"| {r['what']} | {where} | {outcome(r['rows'])} | {r['seconds']:.1f} s |")
        if len(records) > 200:
            lines.append(f"| ... | {len(records) - 200} more | | |")
        lines.append("")
    for status, heading in (
        (FAILURE, "emlint did not complete"),
        (FINDING, "Findings"),
        (NOT_RUN, "Not checked"),
        (EXPECTED, "Expected at the declared `d_circ`"),
    ):
        rows = [(r, name, text) for r in records for s, name, text in r["rows"] if s == status]
        if not rows:
            continue
        lines += [f"### {heading}", ""]
        for r, name, text in rows[:100]:
            where = f"`{r['path']}` " if r["path"] else ""
            lines.append(f"- {where}{r['what']}, `{plain(name, 60)}`: `{plain(text, 600)}`")
        if len(rows) > 100:
            lines.append(f"- {len(rows) - 100} more")
        lines.append("")
    return "\n".join(lines) + "\n"


def annotations(records):
    """Return the workflow commands: tool failures first, then findings, then skipped runs."""
    out = []
    for status in (FAILURE, FINDING, NOT_RUN):
        for r in records:
            for s, name, text in r["rows"]:
                if s == status:
                    out.append(annotation(f"emlint {r['what']}, advisory, {status}: {name}", text, r["path"]))
    if len(out) > MAX_ANNOTATIONS + 1:
        rest = len(out) - MAX_ANNOTATIONS
        out = out[:MAX_ANNOTATIONS] + [annotation("emlint, advisory", f"{rest} more in the job summary")]
    return out


def main(argv=None):
    """Run the job. The exit status does not depend on what emlint reports."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--emlint", required=True, help="path of the emlint executable")
    parser.add_argument("--root", default=".")
    parser.add_argument("--base", default="HEAD^1")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--timeout", type=float, default=180, help="seconds for one emlint run")
    parser.add_argument("--budget", type=float, default=600, help="seconds for all of them")
    parser.add_argument("--summary", default=os.environ.get("GITHUB_STEP_SUMMARY"))
    args = parser.parse_args(argv)
    emlint = os.path.abspath(args.emlint)
    version = subprocess.run([emlint, "--version"], capture_output=True, text=True, timeout=60, check=True).stdout
    records = collect(args.root, args.base, args.head, emlint, args.timeout, args.budget)
    text = render(records, version)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text)
    for line in annotations(records):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
