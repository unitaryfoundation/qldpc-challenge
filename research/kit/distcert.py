#!/usr/bin/env python3
r"""Run Distcert (arXiv:2612.45820) on a board entry, in an environment of its own.

Distcert bounds the distance of a CSS code on one core. Its upper mode returns
a light logical, its lower mode proves d >= L level by level and writes a
certificate that a checker in the same package (sharing no code with the
search) replays, and its exact mode runs both. It is CSS only.

Nothing here imports Distcert: it needs numba 0.67 and is run through the
Python of an environment that has it, named by ``--distcert`` or the
DISTCERT_PYTHON variable. Every vector it returns is re-checked against the
board's own matrices before this module hands it on.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time

import numpy as np

PAPER = "arXiv:2612.45820"
REPO = "github.com/dhqian/distcert"
PIN = "6dedc6f10524b323281f9e9a41284098fa147fda"
ENV_PYTHON = "DISTCERT_PYTHON"
MODES = ("upper", "lower", "exact")
INSTALL = (
    "Install Distcert outside the checkout with:\n"
    "  uv venv --python 3.12 /path/to/venv\n"
    f"  uv pip install --python /path/to/venv/bin/python git+https://{REPO}@{PIN}\n"
    "  /path/to/venv/bin/python -m distcert warmup\n"
    f"and set {ENV_PYTHON}=/path/to/venv/bin/python"
)
# The search stops itself at tlim, but replaying the certificates comes after it
# and is not limited by the tool, so the wrapper allows it this much more.
CHECK_FACTOR = 3.0
FLOOR = 60.0

# Runs under the tool's Python: argv is the input .npz, the output .json and the options.
_RUNNER = r"""
import json, sys, time, resource
import numpy as np
import distcert
src, dst, opt = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
data = np.load(src, allow_pickle=False)
Hx, Hz = data["Hx"], data["Hz"]
kw = {"time_limit": opt["tlim"], "seed": opt["seed"]}
if opt["mode"] == "upper":
    r = distcert.upper_bound(Hx, Hz, sector=opt["side"], target=opt["target"], **kw)
    out = {"lower": None, "check_seconds": 0.0, "notes": [], "timeline": [[t, None, u] for t, u in r.timeline]}
else:
    kw["certificate_dir"] = opt["certificate_dir"]
    if opt["mode"] == "lower":
        r = distcert.lower_bound(Hx, Hz, sector=opt["side"], upper=opt["target"], **kw)
    else:
        r = distcert.compute_distance(Hx, Hz, **kw)
    out = {"lower": int(r.lower), "check_seconds": r.check_seconds, "notes": list(r.notes), "timeline": r.timeline}
dual = [int(q) for q in r.duality] if r.duality is not None else None
out.update(upper=r.upper, seconds=r.seconds, duality=dual, logical=None)
if dual is not None and opt.get("certificate_dir"):
    # verify_certificates needs the permutation to return the bound of a run that proved sector X only
    with open(opt["certificate_dir"] + "/duality.json", "w") as f:
        json.dump(dual, f)
if r.logical is not None:
    out["logical"] = [r.logical[0], [int(q) for q in r.logical[1]]]
u = resource.getrusage(resource.RUSAGE_SELF)
out["cpu_seconds"], out["maxrss"] = round(u.ru_utime + u.ru_stime, 2), u.ru_maxrss
with open(dst, "w") as f:
    json.dump(out, f, default=float)
"""


# Compiles one mode's kernels, and the checker's, into numba's disk cache; seconds when they are cached.
_WARMUP = r"""
import sys
import distcert
distcert.warmup(sys.argv[1])
"""
# Compiling took 35 to 37 minutes under load for the exact and lower modes, so the warm-up gets its own, long limit.
WARMUP_SECONDS = 3 * 3600.0
_warm = set()


class DistcertError(RuntimeError):
    """The tool did not run, its own checker refused a certificate, or the board refused its vector."""


def find_python(path=None):
    """Return the Python that has Distcert: the argument (an interpreter or a venv) or DISTCERT_PYTHON, or None."""
    path = path or os.environ.get(ENV_PYTHON)
    if not path:
        return None
    if os.path.isdir(path):
        path = os.path.join(path, "bin", "python")
    if not os.path.isfile(path):
        raise DistcertError(f"{path} is not a Python interpreter")
    return os.path.abspath(path)


def installed_commit(python):
    """Return the commit Distcert was installed from (a git URL or a local checkout), or None when unrecorded."""
    code = "import importlib.metadata as m; print(m.distribution('distcert').read_text('direct_url.json') or '{}')"
    try:
        r = subprocess.run([python, "-I", "-c", code], capture_output=True, text=True, timeout=60, check=True)
        src = json.loads(r.stdout)
        if "vcs_info" in src:
            return src["vcs_info"]["commit_id"]
        if src.get("url", "").startswith("file://"):
            cmd = ["git", "-C", src["url"][len("file://") :], "rev-parse", "HEAD"]
            return subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=True).stdout.strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def solver_string(python):
    """Return what a certificate records as its solver: the tool and the commit it ran at."""
    commit = installed_commit(python) if python else None
    return f"Distcert {commit[:12] if commit else 'unpinned'} ({PAPER}) branch and bound"


def check_matrices(doc):
    """Return (Hx, Hz) as dense 0/1 arrays; raise ValueError for a stabilizer entry."""
    if doc.get("code_type", "CSS") != "CSS" or not {"X", "Z"} <= set(doc["checks"]):
        raise ValueError("Distcert handles CSS codes only")
    out = []
    for side in ("X", "Z"):
        H = np.zeros((len(doc["checks"][side]), doc["n"]), dtype=np.uint8)
        for i, row in enumerate(doc["checks"][side]):
            H[i, row] = 1
        out.append(H)
    return out


def is_logical(doc, side, support):
    """Whether ``support`` is a nontrivial logical of ``side``, by the board's own validator."""
    import heuristic_distance as HD

    n = doc["n"]
    if len(set(support)) != len(support) or not all(0 <= q < n for q in support):
        return False
    H = {s: HD._matrix(doc["checks"][s], n) for s in ("X", "Z")}
    v = np.zeros(n, dtype=np.int8)
    v[list(support)] = 1
    return bool(HD._valid_logical(v, H["Z" if side == "X" else "X"], H[side]))


def warm(python, mode):
    """Compile ``mode``'s kernels before a timed run, once per interpreter and process.

    A cold numba cache costs tens of minutes, and inside a run's deadline it
    would be killed and read as a timeout. It is done here instead, with its
    own limit, and a failure is an error, not a timeout.
    """
    if (python, mode) in _warm:
        return
    env = {**os.environ, "OMP_NUM_THREADS": "1", "NUMBA_NUM_THREADS": "1"}
    try:
        subprocess.run(
            [python, "-I", "-c", _WARMUP, mode],
            capture_output=True,
            text=True,
            timeout=WARMUP_SECONDS,
            check=True,
            env=env,
        )
    except subprocess.TimeoutExpired:
        raise DistcertError(f"compiling the {mode} mode's kernels took over {WARMUP_SECONDS:g} s") from None
    except subprocess.CalledProcessError as e:
        raise DistcertError(
            f"compiling the {mode} mode's kernels failed: {_error_line(e.stderr or e.stdout)}"
        ) from None
    _warm.add((python, mode))


def pin_problem(python):
    """Return why the installed Distcert is not the evaluated build, or "" when it is."""
    commit = installed_commit(python)
    if commit == PIN:
        return ""
    found = f"commit {commit[:12]}" if commit else "a build whose commit is not recorded"
    return f"Distcert is installed from {found}, not the evaluated {PIN[:12]}. " + INSTALL


def deadline(tlim, mode):
    """Return the wall clock one run may use before the wrapper kills it."""
    return float(tlim) * (1.1 if mode == "upper" else 1.0 + CHECK_FACTOR) + FLOOR


def _error_line(text):
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1][:300] if lines else "no output"


def run(doc, mode, *, python, tlim, side=None, target=None, seed=0, certificate_dir=None):
    """Run one mode on an entry and return the tool's record, its vector re-checked.

    ``side`` restricts the upper and lower modes to d_X or d_Z. ``target`` is
    the weight at which the upper mode stops, and the bound the lower mode
    aims to prove. A run killed at :func:`deadline` returns ``status``
    "killed" with no bounds, since nothing unchecked may count.
    """
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; expected one of {MODES}")
    if python is None:
        raise DistcertError("Distcert is not installed. " + INSTALL)
    if mode == "exact" and (side or target):
        raise ValueError("the exact mode takes neither a side nor a target")
    Hx, Hz = check_matrices(doc)
    warm(python, mode)  # outside the deadline: a cold cache is not a timeout
    opt = {"mode": mode, "side": side, "target": target, "tlim": float(tlim), "seed": int(seed)}
    opt["certificate_dir"] = os.path.abspath(certificate_dir) if certificate_dir else None
    if opt["certificate_dir"]:
        os.makedirs(opt["certificate_dir"], exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="distcert-run-") as tmp:
        src, dst = os.path.join(tmp, "code.npz"), os.path.join(tmp, "out.json")
        np.savez(src, Hx=Hx, Hz=Hz)
        env = {**os.environ, "OMP_NUM_THREADS": "1", "NUMBA_NUM_THREADS": "1", "TMPDIR": tmp}
        t0 = time.time()
        proc = subprocess.Popen(
            [python, "-I", "-c", _RUNNER, src, dst, json.dumps(opt)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
            env=env,
        )
        try:
            out, err = proc.communicate(timeout=deadline(tlim, mode))
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, 9)
            except OSError:
                proc.kill()
            proc.communicate()
            wall = round(time.time() - t0, 2)
            return {"status": "killed", "lower": None, "upper": None, "logical": None, "seconds": wall, "wall": wall}
        if proc.returncode != 0 or not os.path.exists(dst):
            raise DistcertError(f"Distcert failed (exit {proc.returncode}): {_error_line(err or out)}")
        with open(dst, encoding="utf-8") as f:
            rec = json.load(f)
    rec["status"], rec["wall"] = "ok", round(time.time() - t0, 2)
    if rec.get("notes"):
        raise DistcertError("Distcert's own verification refused its output: " + "; ".join(rec["notes"])[:300])
    if rec.get("logical"):
        s, support = rec["logical"]
        if (side and s != side) or len(support) != rec["upper"] or not is_logical(doc, s, support):
            raise DistcertError(
                f"the weight-{rec['upper']} vector is not a nontrivial {s} logical by the board's check"
            )
    elif rec.get("upper") is not None:
        raise DistcertError("Distcert reported an upper bound without a logical")
    return rec
