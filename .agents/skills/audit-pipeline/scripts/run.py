#!/usr/bin/env python3
"""Record one audited run of a challenge task.

    run.py start  --task "..." --scenario find --agent "..." --model "..."
    run.py exec   --run ID --label search -- <command>
    run.py read   --run ID <path>...
    run.py note   --run ID --text "..."
    run.py check  --run ID [--file PATH] [--slug SLUG] [-- <command>]

Standard library only. State lives in .audit-runs/<ID>/ at the repository
root, which ignores itself. The task runs in a private clone with no remote.
"""

import argparse
import datetime
import fcntl
import glob
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time

SPARSE = "codes notes fieldnotes repro certs research verify schema cli site receipts decode scripts .github".split()
TRUSTED = ["verify", "schema", "pyproject.toml", "uv.lock", "Makefile", "site/build.py"]
SCENARIOS = ("find", "layout", "certify", "other")
# A guard against slips, not a sandbox: the agent can still run commands directly.
PUBLISHING = re.compile(r"\bgit\b[^;&|]*\bpush\b|(^|[;&|\s])gh\s|--open-pr\b|\bgit\s+remote\s+(add|set-url)\b")
TAIL = 4000
# Where uv's installer puts it when it is not on the harness's PATH (issues #7693, #7698):
# a non-interactive shell often lacks the login shell's additions.
TOOL_DIRS = ("~/.local/bin", "~/.cargo/bin")


def tool_dirs():
    return [d for d in (os.path.expanduser(x) for x in TOOL_DIRS) if os.path.isdir(d)]


def uv_path():
    """Return the uv executable: the one on PATH, else the installer's usual places, else the bare name."""
    found = shutil.which("uv")
    if found:
        return found
    for d in tool_dirs():
        cand = os.path.join(d, "uv")
        if os.access(cand, os.X_OK):
            return cand
    return "uv"


def child_env():
    """Return the environment a logged command runs in.

    Tokens are stripped so nothing can publish; git never prompts; Python
    children are unbuffered, so a command killed at its timeout leaves its
    last completed stage in ``out-*.txt`` instead of nothing (issue #7695);
    and the tool directories are on PATH so ``./qldpc``, which execs ``uv``,
    finds it under a harness whose PATH lacks them (issues #7693, #7698).
    """
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN", "VIRTUAL_ENV")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["PYTHONUNBUFFERED"] = "1"
    path = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    env["PATH"] = os.pathsep.join([d for d in tool_dirs() if d not in path] + path)
    return env


def uv(*args):
    """Return a uv command line, the executable resolved by :func:`uv_path`."""
    return [uv_path(), *args]


def die(message):
    print(f"audit: {message}", file=sys.stderr)
    raise SystemExit(2)


def now():
    return time.time()


def git(cwd, *args, check=True):
    done = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=False)
    if check and done.returncode:
        die(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def repo_root():
    return git(os.path.dirname(os.path.realpath(__file__)), "rev-parse", "--show-toplevel")


def runs_dir():
    path = os.path.join(repo_root(), ".audit-runs")
    os.makedirs(path, exist_ok=True)
    ignore = os.path.join(path, ".gitignore")
    if not os.path.exists(ignore):
        with open(ignore, "w") as f:
            f.write("*\n")
    return path


def load_run(run_id):
    run = os.path.join(runs_dir(), run_id)
    meta = os.path.join(run, "meta.json")
    if not os.path.isfile(meta):
        die(f"no run {run_id!r}")
    with open(meta) as f:
        return run, json.load(f)


def read_json(path):
    """Return the JSON document at ``path``, or None when it is missing or not JSON."""
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_json(path, doc):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def events(run):
    path = os.path.join(run, "events.jsonl")
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def add_event(run, event):
    # Background commands log concurrently, so numbering is done under a lock.
    with open(os.path.join(run, "events.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        event = {"id": len(events(run)) + 1, "t": round(now(), 3), **event}
        if "output_file" in event:
            name = f"out-{event['id']}.txt"
            os.replace(os.path.join(run, event["output_file"]), os.path.join(run, name))
            event["output_file"] = name
        with open(os.path.join(run, "events.jsonl"), "a") as f:
            f.write(json.dumps(event) + "\n")
    return event


def start(args):
    root = repo_root()
    commit = git(root, "rev-parse", "--verify", f"{args.ref}^{{commit}}")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_id = f"{stamp}-{args.scenario}-{os.getpid()}"
    run = os.path.join(runs_dir(), run_id)
    checkout = os.path.join(run, "checkout")
    os.makedirs(run)
    began = now()
    # --local hardlinks the objects, which fails across filesystems ("Invalid
    # cross-device link", issue #7693); a worktree elsewhere then clones by copy.
    cloned = subprocess.run(
        ["git", "clone", "--quiet", "--local", "--no-checkout", root, checkout],
        capture_output=True,
        text=True,
        check=False,
    )
    if cloned.returncode:
        shutil.rmtree(checkout, ignore_errors=True)
        git(root, "clone", "--quiet", "--local", "--no-hardlinks", "--no-checkout", root, checkout)
    git(checkout, "remote", "remove", "origin")
    # A commit reachable only through a remote-tracking ref is not copied by the
    # clone's refs, so fetch it by id from the source repository.
    git(checkout, "fetch", "--quiet", root, commit)
    git(checkout, "sparse-checkout", "set", "--cone", *SPARSE)
    git(checkout, "checkout", "--quiet", "-B", "audit", commit)
    # Several repo scripts diff against upstream/main. A local ref satisfies them
    # without giving the clone anywhere to push.
    git(checkout, "update-ref", "refs/remotes/upstream/main", commit)

    accelerator = "absent"
    source = os.path.join(root, "verify", "gf2_fast.cpp")
    pinned = os.path.join(checkout, "verify", "gf2_fast.cpp")
    built = glob.glob(os.path.join(root, "verify", "gf2_fast*.so"))
    if built and os.path.isfile(source) and os.path.isfile(pinned):
        with open(source, "rb") as a, open(pinned, "rb") as b:
            same = a.read() == b.read()
        if same:
            for so in built:
                shutil.copy2(so, os.path.join(checkout, "verify"))
            accelerator = "copied"
        else:
            accelerator = "absent"

    if accelerator != "copied" and os.path.isfile(pinned):
        # Without it the gate's refutation runs a handful of trials, so a pass
        # would not mean what it means on a set-up machine.
        build = uv(
            *"run --frozen --with pybind11 --with setuptools python verify/setup_gf2_fast.py".split(),
            *"build_ext --build-lib verify --build-temp build/gf2_fast".split(),
        )
        made = subprocess.run(build, cwd=checkout, env=child_env(), capture_output=True, text=True, check=False)
        if made.returncode == 0:
            accelerator = "built"
        else:
            accelerator = "absent (build failed, see accelerator-build.log)"
            with open(os.path.join(run, "accelerator-build.log"), "w") as f:
                f.write(made.stdout + made.stderr)

    meta = {
        "id": run_id,
        "task": args.task,
        "scenario": args.scenario,
        "agent": args.agent,
        "model": args.model,
        "commit": commit,
        "commit_date": git(checkout, "log", "-1", "--format=%cI"),
        "accelerator": accelerator,
        "budget_minutes": args.budget_minutes,
        "setup_seconds": round(now() - began, 1),
        "started": round(now(), 3),
    }
    write_json(os.path.join(run, "meta.json"), meta)
    print(json.dumps({**meta, "run_dir": run, "checkout": checkout}, indent=2))


def run_logged(run, meta, command, label, timeout=None):
    """Run a command in the clone, echo its output, and log it. Returns the event and full output."""
    checkout = os.path.join(run, "checkout")
    text = command[0] if len(command) == 1 else shlex.join(command)
    if PUBLISHING.search(text):
        add_event(run, {"type": "refused", "label": label, "command": text})
        die(f"refused, an audited run publishes nothing: {text}")
    left = meta["started"] + meta["budget_minutes"] * 60 - now()
    if label != "check":
        if left <= 0:
            die("the run's time budget is spent; check the outcome and write the report")
        timeout = min(timeout or left, left)
    env = child_env()
    out_path = os.path.join(run, f"running-{os.getpid()}.txt")
    began = now()
    timed_out = False
    with open(out_path, "wb") as sink:
        shell = len(command) == 1
        try:
            proc = subprocess.Popen(
                command[0] if shell else command,
                shell=shell,
                cwd=checkout,
                env=env,
                stdout=sink,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except FileNotFoundError as missing:
            # A binary that is not there is an exit-127 event like the shell's,
            # not a traceback that leaves no record (issue #7693).
            sink.write(f"audit: {missing.filename or command[0]}: command not found\n".encode())
            proc, code = None, 127
        if proc is not None:
            try:
                code = proc.wait(timeout=timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt) as stop:
                timed_out = isinstance(stop, subprocess.TimeoutExpired)
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                code = 124 if timed_out else 130
    seconds = round(now() - began, 2)
    with open(out_path, errors="replace") as f:
        output = f.read()
    event = add_event(
        run,
        {
            "type": "command",
            "label": label,
            "command": text,
            "exit": code,
            "seconds": seconds,
            "timed_out": timed_out,
            "output_file": os.path.basename(out_path),
            "output_bytes": len(output.encode()),
            "tail": output[-TAIL:] if code else "",
        },
    )
    return event, output


def execute(args):
    run, meta = load_run(args.run)
    if not args.command:
        die("give a command after --")
    event, output = run_logged(run, meta, args.command, args.label, args.timeout)
    sys.stdout.write(output)
    if output and not output.endswith("\n"):
        sys.stdout.write("\n")
    print(f"[audit #{event['id']}: exit {event['exit']}, {event['seconds']} s]", file=sys.stderr)
    raise SystemExit(event["exit"] if 0 <= event["exit"] < 256 else 1)


def read(args):
    run, _ = load_run(args.run)
    checkout = os.path.join(run, "checkout")
    for rel in args.paths:
        path = os.path.join(checkout, rel)
        if not os.path.isfile(path):
            add_event(run, {"type": "read", "path": rel, "missing": True})
            print(f"{rel}: not found in the checkout")
            continue
        with open(path, errors="replace") as f:
            body = f.read()
        event = add_event(run, {"type": "read", "path": rel, "lines": body.count("\n"), "bytes": len(body.encode())})
        print(f"[audit #{event['id']}: {rel}, {event['lines']} lines]")


def note(args):
    run, _ = load_run(args.run)
    event = add_event(run, {"type": "note", "text": args.text})
    print(f"[audit #{event['id']}]")


def last_json(output):
    """Return the last top-level JSON object printed, ignoring log lines around it."""
    decoder = json.JSONDecoder()
    found, i = None, output.find("{")
    while i != -1:
        try:
            doc, end = decoder.raw_decode(output, i)
            found = doc
            i = output.find("{", end)
        except json.JSONDecodeError:
            i = output.find("{", i + 1)
    return found


def locality_class(report):
    for item in report.get("checks", []):
        if item.get("check") == "locality_class_computed":
            return str(item.get("detail", "")).split()[0] if item.get("detail") else None
    return None


def result_path(checkout, given):
    """Resolve ``check --file`` to a file inside the run's clone, or die without recording an outcome.

    The documented form is a path relative to the clone. An absolute path
    inside the clone, or a path relative to the working directory that lands
    inside it, is accepted too. A path that resolves nowhere is a usage error
    (exit 2) rather than the run's outcome: a run is checked once, and a
    mistyped path must not spend that check (issue #7720).
    """
    clone = os.path.realpath(checkout)
    tried = []
    for candidate in (os.path.join(checkout, given), given, os.path.join(os.getcwd(), given)):
        full = os.path.realpath(candidate)
        if full in tried:
            continue
        tried.append(full)
        if os.path.isfile(full):
            if full == clone or full.startswith(clone + os.sep):
                return full
            die(f"{given} resolves to {full}, outside the run's clone {checkout}; the result must be in the clone")
    die(
        f"no such file: {given} (looked under the run's clone {checkout}, then as given; --file is relative "
        "to the clone, not to the repository root). Nothing was recorded; fix the path and run check again"
    )


def _reusable_verdict(checkout, path, verdict_file):
    """Return a persisted verdict record only if its content, validator, and deep_verify match."""
    record = read_json(verdict_file)
    if not isinstance(record, dict):
        return None
    if (record.get("deep_verify") or {}).get("status") != "ran":
        return None
    kit_dir = os.path.join(checkout, "research", "kit")
    try:
        if kit_dir not in sys.path:
            sys.path.insert(0, kit_dir)
        import coordination

        with open(path) as f:
            doc = json.load(f)
        if (record.get("recorded") or {}).get("content_digest") != coordination.content_digest(doc):
            return None
        if (record.get("validator") or {}).get("source_sha256") != coordination.validator_sha256():
            return None
    except Exception:
        return None
    return record


def check(args):
    run, meta = load_run(args.run)
    checkout = os.path.join(run, "checkout")
    scenario = meta["scenario"]
    changed = git(checkout, "status", "--porcelain", "--untracked-files=all", "--", *TRUSTED)
    changed = [line for line in changed.splitlines() if not line.endswith((".so", ".pyc"))]
    moved = git(checkout, "diff", "--name-only", meta["commit"], "--", *TRUSTED)
    ids = []
    if os.path.exists(os.path.join(run, "outcome.json")):
        die("this run already has an outcome; a run is checked once")

    def logged(command):
        event, output = run_logged(run, meta, command, "check", args.timeout)
        ids.append(event["id"])
        return event, output

    def finish(status, detail):
        if changed or moved:
            status, detail = "invalid", f"trusted files were modified: {changed or moved}"
        outcome = {"status": status, "detail": detail, "events": ids}
        write_json(os.path.join(run, "outcome.json"), {**outcome, "t": round(now(), 3)})
        print(json.dumps(outcome, indent=2))
        raise SystemExit(0 if status == "success" else 1)

    if args.blocked:
        finish("blocked", args.blocked)
    if args.none:
        finish("failure", args.none)

    if scenario == "other":
        if not args.command:
            die("scenario 'other' needs an evidence command after --")
        event, _ = logged(args.command)
        finish("success" if event["exit"] == 0 else "failure", f"evidence command exit {event['exit']}")

    if not args.file:
        die(f"scenario {scenario!r} needs --file (or --none 'why' if nothing was produced)")
    path = result_path(checkout, args.file)

    if scenario == "find":
        # The find is what the repository's own rule names (QUICKSTART.md,
        # AUTORESEARCH.md): `coordination.py gate` exit 0, which runs
        # verify/validate_candidate.py unchanged and then the trial ladder
        # (2,000 to 2,000,000 trials) against the claim. The validator alone
        # refutes only at its own default depth, and a run was scored a
        # success on it two minutes after the ladder had already read the
        # staged [[684,12,118]] as 114 (issue #7740). The gate writes its
        # record beside the candidate as <stem>.verdict.json (the verdict plus
        # `deep_verify` and `submittable`); a copy goes in the run directory.
        stem = path[:-5] if path.endswith(".json") else path
        verdict_file = stem + ".verdict.json"
        record = _reusable_verdict(checkout, path, verdict_file)
        reused_verdict = record is not None
        if not reused_verdict:
            event, output = logged(
                uv("run", "--extra", "research", "python", "research/kit/coordination.py", "gate", path)
            )
            verdict = last_json(output) or {}
            record = read_json(verdict_file) or verdict
            exit_code = event["exit"]
        else:
            verdict = record
            exit_code = 0 if record.get("submittable", record.get("passed")) else 1
        if record:
            write_json(os.path.join(run, "verdict.json"), record)
        passed = verdict.get("passed") is True
        advancing = verdict.get("gates", {}).get("novelty", {}).get("board_advancing") is True
        held = exit_code == 0 and record.get("submittable", passed) is True
        ladder = record.get("deep_verify") or {}
        detail = f"gate passed={passed}, board_advancing={advancing}, ladder held={held}"
        if reused_verdict:
            detail += ", verdict reused"
        if ladder.get("status") == "ran":
            detail += f" (claimed d = {ladder.get('screened_d')}, corrected d = {ladder.get('corrected_d')})"
        elif ladder.get("status") == "skipped":
            detail += " (ladder skipped)"
        finish("success" if passed and advancing and held else "failure", detail)

    if not args.slug:
        die(f"scenario {scenario!r} needs --slug, the board entry the task was about")
    base_text = git(checkout, "show", f"{meta['commit']}:codes/{args.slug}.json", check=False)
    if not base_text:
        die(f"codes/{args.slug}.json is not on the board at the pinned commit")
    base = json.loads(base_text)
    with open(path) as f:
        doc = json.load(f)

    if scenario == "layout":
        if doc.get("checks") != base.get("checks"):
            finish("failure", "the file's check matrices differ from the board entry")
        if doc.get("locality") == base.get("locality"):
            finish("failure", "the layout is the one the entry already has")
        base_path = os.path.join(run, "baseline.json")
        with open(base_path, "w") as f:
            f.write(base_text)
        _, before = logged(uv("run", "python", "verify/qldpc_verify.py", base_path))
        event, after = logged(uv("run", "python", "verify/qldpc_verify.py", path))
        old = locality_class(last_json(before) or {})
        report = last_json(after) or {}
        new = locality_class(report)
        good = event["exit"] == 0 and report.get("ok") is True and new not in (None, "unrestricted") and new != old
        finish(
            "success" if good else "failure",
            f"verifier ok={report.get('ok')}, locality {old} -> {new} (whether the new class is better is not ranked)",
        )

    # certify: the certificate is checked for consistency, not solved again.
    target = os.path.join(checkout, "certs", f"{args.slug}.json")
    if os.path.realpath(path) != os.path.realpath(target):
        finish("failure", f"the certificate must be at certs/{args.slug}.json")
    event, _ = logged(uv("run", "python", "verify/check_certs.py"))
    previous = git(checkout, "show", f"{meta['commit']}:certs/{args.slug}.json", check=False)
    previous = json.loads(previous) if previous else {}

    def strength(cert):
        if cert.get("d_exact"):
            return (2, 0)
        return (1, cert.get("d_lower") or 0)

    stronger = strength(doc) > (strength(previous) if previous else (1, 0))
    finish(
        "success" if event["exit"] == 0 and stronger else "failure",
        f"check_certs exit {event['exit']}, d_exact={doc.get('d_exact')}, d_lower={doc.get('d_lower')}, "
        f"stronger than the pinned certificate={stronger}; the solve was not repeated",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="verb", required=True)

    p = sub.add_parser("start")
    p.add_argument("--task", required=True)
    p.add_argument("--scenario", choices=SCENARIOS, required=True)
    p.add_argument("--agent", required=True, help="harness name, or 'unspecified'")
    p.add_argument("--model", required=True, help="exact model, or 'unspecified'")
    p.add_argument("--ref", default="upstream/main")
    p.add_argument("--budget-minutes", type=float, default=30)
    p.set_defaults(func=start)

    p = sub.add_parser("exec")
    p.add_argument("--run", required=True)
    p.add_argument("--label", default="work", help="setup, explore, search, verify, ...")
    p.add_argument("--timeout", type=float, help="seconds")
    p.add_argument("command", nargs="*")
    p.set_defaults(func=execute)

    p = sub.add_parser("read")
    p.add_argument("--run", required=True)
    p.add_argument("paths", nargs="+")
    p.set_defaults(func=read)

    p = sub.add_parser("note")
    p.add_argument("--run", required=True)
    p.add_argument("--text", required=True)
    p.set_defaults(func=note)

    p = sub.add_parser("check")
    p.add_argument("--run", required=True)
    p.add_argument("--file", help="result file, relative to the checkout")
    p.add_argument("--slug")
    p.add_argument("--none", metavar="WHY", help="record that the task produced nothing")
    p.add_argument("--blocked", metavar="WHY", help="record that the harness or a permission stopped the task")
    p.add_argument("--timeout", type=float, default=1800)
    p.add_argument("command", nargs="*")
    p.set_defaults(func=check)

    argv = sys.argv[1:]
    command = []
    if "--" in argv:
        cut = argv.index("--")
        argv, command = argv[:cut], argv[cut + 1 :]
    args = parser.parse_args(argv)
    if hasattr(args, "command"):
        args.command = command
    elif command:
        die(f"{args.verb} takes no command")
    args.func(args)


if __name__ == "__main__":
    main()
