"""Running the trusted checks locally: ``build-accel``, ``gate``, ``preflight``, ``reproduce``."""

import glob
import hashlib
import json
import math
import os
import subprocess
import sys

import heuristic_distance as hd

from . import common

_ACCEL_SOURCES = ("verify/gf2_fast.cpp", "verify/setup_gf2_fast.py")
_ACCEL_BUILD_ARGV = (
    "uv",
    "run",
    "--frozen",
    "--with",
    "pybind11",
    "--with",
    "setuptools",
    "python",
    "verify/setup_gf2_fast.py",
    "build_ext",
    "--build-lib",
    "verify",
    "--build-temp",
    "build/gf2_fast",
)


def _accel_source_hash(root=None):
    """Return a SHA-256 hex digest of the accelerator C++ and setup sources, or None."""
    root = root or common._ROOT
    h = hashlib.sha256()
    for rel in _ACCEL_SOURCES:
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            return None
        h.update(rel.encode("utf-8") + b"\0")
        with open(path, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()


def _accel_cache_dir(root=None):
    """Return the shared cache directory for compiled gf2_fast binaries across worktrees."""
    override = os.environ.get("QLDPC_ACCEL_CACHE", "").strip()
    if override:
        return override
    root = root or common._ROOT
    proc = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        common = proc.stdout.strip()
        if not os.path.isabs(common):
            common = os.path.abspath(os.path.join(root, common))
        return os.path.join(common, "gf2_fast-cache")
    return os.path.join(os.path.expanduser("~"), ".cache", "qldpc", "gf2_fast-cache")


def _accel_cache_path(root=None):
    """Return the source-hash- and ABI-keyed cache path for ``verify/gf2_fast``, or None."""
    import sysconfig

    src_hash = _accel_source_hash(root)
    if not src_hash:
        return None
    here = sysconfig.get_config_var("EXT_SUFFIX") or ".so"
    return os.path.join(_accel_cache_dir(root), src_hash[:16], f"gf2_fast{here}")


def _accelerator_stale_source(root=None):
    """Return the relative path of an accelerator source newer than the built ``.so``, or ""."""
    import sysconfig

    root = root or common._ROOT
    here = sysconfig.get_config_var("EXT_SUFFIX") or ""
    so_path = os.path.join(root, "verify", f"gf2_fast{here}")
    if not here or not os.path.isfile(so_path):
        return ""
    so_mtime = os.path.getmtime(so_path)
    newer = ""
    for rel in _ACCEL_SOURCES:
        src = os.path.join(root, rel)
        if os.path.isfile(src) and os.path.getmtime(src) > so_mtime + 1e-6:
            newer = rel
            break
    if not newer:
        return ""
    # A git checkout can touch gf2_fast.cpp's mtime without changing its bytes;
    # if the built .so matches the hash-keyed cache for the current source, it is fresh.
    cached = _accel_cache_path(root)
    if cached and os.path.isfile(cached):
        try:
            with open(so_path, "rb") as a, open(cached, "rb") as b:
                if a.read() == b.read():
                    return ""
        except OSError:
            pass
    return newer


def _accelerator_build_hint():
    """Return the exact local build commands for ``verify/gf2_fast`` (issue #8477)."""
    return f"`./qldpc build-accel` or `make fast` (`{common.shell_words(_ACCEL_BUILD_ARGV)}`)"


def _accelerator_requirement(args):
    """Refuse to skip the accelerator pass silently.

    ``--fast-trials N`` with N > 0 names the depth the claim is supposed to
    have. When the C++ accelerator is not built the pass used to be skipped
    without a word and the entry filed at RIS depth alone, which is how the
    generalized-bicycle filings of 2026-11-17 reached CI with claims its own
    pass refuted by a factor of two or three. Filing without the pass is
    still possible, but only by asking for it with ``--fast-trials 0``, which
    the PR body then records.
    """
    fast = int(getattr(args, "fast_trials", 0) or 0)
    if fast <= 0:
        return
    if hd._fast is None:
        mismatch = _accelerator_abi_mismatch()
        raise SystemExit(
            "the C++ accelerator (verify/gf2_fast) is not "
            + ("loadable here: " + mismatch if mismatch else "built")
            + f", so the --fast-trials {fast:,} pass would not run and the claim would "
            f"rest on the RIS pass alone; build it with {_accelerator_build_hint()}, or pass "
            "--fast-trials 0 to file without it, which the PR body then says"
        )
    stale = _accelerator_stale_source(common._ROOT)
    if stale:
        raise SystemExit(
            f"the C++ accelerator (verify/gf2_fast) is stale ({stale} is newer than the built extension); "
            f"rebuild it with {_accelerator_build_hint()}, or pass --fast-trials 0 to file without it"
        )


def cmd_build_accel(args):
    """Build (or reuse from the worktree cache) ``verify/gf2_fast`` for this Python (issue #8477)."""
    import shutil
    import sysconfig

    res = common._result(args)
    here = sysconfig.get_config_var("EXT_SUFFIX") or ".so"
    so_path = os.path.join(common._ROOT, "verify", f"gf2_fast{here}")
    src_hash = _accel_source_hash(common._ROOT)
    cache_path = None if args.no_cache else _accel_cache_path(common._ROOT)
    res.update(
        path=so_path,
        source_hash=src_hash,
        cache_path=cache_path,
        command=common.shell_words(_ACCEL_BUILD_ARGV),
    )

    if cache_path and not args.rebuild and os.path.isfile(cache_path):
        os.makedirs(os.path.dirname(so_path), exist_ok=True)
        shutil.copyfile(cache_path, so_path)
        res["reused_cache"] = True
        print(f"reused cached {os.path.relpath(so_path, common._ROOT)} (source hash {src_hash[:16]})", flush=True)
        return 0

    print(f"$ {common.shell_words(_ACCEL_BUILD_ARGV)}", flush=True)
    proc = subprocess.run(list(_ACCEL_BUILD_ARGV), cwd=common._ROOT, check=False)
    if proc.returncode != 0:
        res["error"] = {
            "stage": "build-accel",
            "returncode": proc.returncode,
            "message": f"accelerator build failed (exit {proc.returncode})",
        }
        return proc.returncode
    res["reused_cache"] = False
    if cache_path and os.path.isfile(so_path):
        try:
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            shutil.copyfile(so_path, cache_path)
            res["cached"] = True
        except OSError:
            res["cached"] = False
    print(f"built {os.path.relpath(so_path, common._ROOT)}", flush=True)
    return 0


def _accelerator_abi_mismatch():
    """Name a built accelerator this Python cannot import, or return "".

    A worktree that copies ``verify/gf2_fast.cpython-3XY-*.so`` from another
    checkout gets the build for that checkout's Python. When this
    environment's ``uv`` picked another minor version the import fails, and
    "not built" would send the reader looking for a build that is right there.
    """
    import sysconfig

    here = sysconfig.get_config_var("EXT_SUFFIX") or ""
    built = sorted(glob.glob(os.path.join(common._ROOT, "verify", "gf2_fast.*.so")))
    others = [os.path.basename(p) for p in built if not p.endswith(here)]
    if not others or any(p.endswith(here) for p in built):
        return ""
    return (
        f"found {', '.join(others)}, built for another Python, and this environment runs "
        f"Python {sys.version_info.major}.{sys.version_info.minor} (it imports gf2_fast{here})"
    )


# The accelerator's RIS throughput on an idle laptop, trials per second per
# side at 4 threads, measured 2026-11-29 (issue #7688); the n = 1000 point is
# CI's own 4-core runner (3.1M trials in 1,770 s on #7626). Log-log
# interpolation between the points; the estimate is a floor on a busy machine.
_FAST_RATE_POINTS = ((50, 580_000), (100, 270_000), (150, 92_000), (300, 19_000), (600, 3_700), (1000, 1_750))
CI_FAST_TRIALS = 8_000_000
CI_FAST_SECONDS = 90 * 60.0


def _fast_rate(n):
    """Return the accelerator's trials per second at blocklength ``n``, interpolated log-log."""
    pts = _FAST_RATE_POINTS
    if n <= pts[0][0]:
        return float(pts[0][1])
    if n >= pts[-1][0]:
        return float(pts[-1][1]) * (pts[-1][0] / n) ** 2
    for (n0, r0), (n1, r1) in zip(pts, pts[1:]):
        if n0 <= n <= n1:
            t = (math.log(n) - math.log(n0)) / (math.log(n1) - math.log(n0))
            return math.exp(math.log(r0) + t * (math.log(r1) - math.log(r0)))
    return float(pts[-1][1])


def ci_fast_pass_estimate(n, trials=CI_FAST_TRIALS):
    """Return (seconds, trials reached) for CI's accelerated pass at ``n``, whichever of target and cap comes first."""
    rate = _fast_rate(n)
    seconds = trials / rate
    if seconds > CI_FAST_SECONDS:
        return CI_FAST_SECONDS, int(CI_FAST_SECONDS * rate)
    return seconds, int(trials)


def cmd_gate(args):
    """Run CI's refutation battery on changed or named entries, as the verify job does."""
    import subprocess as _sp

    base = args.base_ref or "origin/main"
    files = list(args.files or [])
    for path in files:
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            n = int(doc["n"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        secs, reached = ci_fast_pass_estimate(n)
        print(
            f"  {path}: n = {n}; CI's accelerated pass is {CI_FAST_TRIALS:,} trials per side or "
            f"{CI_FAST_SECONDS / 60:g} min, "
            f"about {secs / 60:.0f} min here"
            + ("" if reached >= CI_FAST_TRIALS else f" (reaching about {reached:,} trials)"),
            file=sys.stderr,
            flush=True,
        )
    cmd = ["uv", "run", "--frozen", "--extra", "research", "python", "verify/gate_changed.py"]
    if args.seed is not None:
        cmd += ["--seed", str(args.seed)]
    cmd += [base, *files]
    print("  running: " + common.shell_words(cmd), file=sys.stderr, flush=True)
    r = _sp.run(cmd, cwd=common._ROOT, check=False)
    return int(r.returncode)


# reproduce: one command that re-runs an entry's evidence chain (issue #2220)
# Orchestration only. Every stage below calls the trusted module that already
# owns it -- validate_candidate, circuit_verify, ler_verify, certify -- so
# there is no second implementation of any check here, and verify/ is imported
# read-only. The receipt this produces is NON-AUTHORITATIVE: running it never
# changes whether an entry passes, what tier it holds, or where it ranks.

REPRO_STAGES = ("verify", "circuits", "ler", "certify", "construction")

# What a stage can come back as. Kept apart on purpose: "the claim re-derived
# bit for bit" and "a Monte Carlo re-measurement landed inside the declared
# interval" are different evidence, and collapsing them would overstate the
# weaker one.
ST_SKIPPED = "skipped"  # flag not requested
ST_NOT_APPLICABLE = "not_applicable"  # the entry makes no such claim
ST_NOT_REPRODUCIBLE = "not_reproducible"  # the claim exists, nothing can re-derive it
ST_BUDGET = "budget_exceeded"  # hit its declared bound
ST_VERIFIED = "verified"  # trusted gate passed at the declared seed
ST_RECONSTRUCTED = "reconstructed"  # code object rebuilt and fingerprint matched
ST_CERTIFIED = "certified"  # certify.py re-run and agreed with certs/
ST_BENCH = "benchmark_reproduced"  # circuits bit-exact / ler within its interval
ST_FAILED = "failed"  # ran, and disagreed


def _repro_root():
    return common._ROOT


def _sha256_file(path):

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _repro_manifest(slug):
    """Read the committed manifest for an entry, or None.

    A manifest is optional because everything except the construction status is
    derivable from the entry itself. It exists to declare the one thing the
    entry cannot: whether the search that found the code was committed.
    """
    path = os.path.join(_repro_root(), "repro", f"{slug}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _stage_decl(manifest, stage):
    return ((manifest or {}).get("stages") or {}).get(stage) or {}


def _repro_environment():
    """Record what this reproduction is actually running under."""
    env = {"python": sys.version.split()[0]}
    try:
        import stim

        env["stim"] = stim.__version__
    except Exception:
        env["stim"] = None
    lock = os.path.join(_repro_root(), "uv.lock")
    env["uv_lock_sha256"] = _sha256_file(lock) if os.path.exists(lock) else None
    try:
        import validate_candidate as _vc

        env["validator_source_sha256"] = _vc.source_sha256()
    except Exception:
        env["validator_source_sha256"] = None
    env["commit"] = _git_head()
    return env


def _git_head():
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=_repro_root(), capture_output=True, text=True, check=False
        )
        return out.stdout.strip() or None
    except OSError:
        return None


def _repro_verify(doc, decl, seed):
    """Stage 1: the trusted gate, at the declared seed."""
    import validate_candidate as vc

    verdict = vc.validate_candidate(doc, seed=seed, refute=False)
    gates = verdict.get("gates", {})
    cand = verdict.get("candidate", {})
    ok = bool(gates.get("verify", {}).get("ok"))
    return {
        "status": ST_VERIFIED if ok else ST_FAILED,
        "seed": verdict.get("validator", {}).get("seed", seed),
        "computed": {
            "n": cand.get("n"),
            "k": cand.get("k"),
            "d": cand.get("d"),
            "fingerprint": cand.get("fingerprint"),
            "signature": cand.get("signature"),
        },
        "detail": "structural checks and both witnesses re-checked"
        if ok
        else "; ".join(c["detail"] for c in gates.get("verify", {}).get("checks", []) if not c.get("ok"))[:400],
    }


def _repro_circuits(doc, slug, decl):
    """Stage 2: re-derive the .dem from the committed .stim, bit for bit."""
    if not doc.get("circuit"):
        return {"status": ST_NOT_APPLICABLE, "detail": "no circuit block"}
    from circuit_verify import verify_circuit

    cdir = os.path.join(_repro_root(), "circuits", slug)
    if not os.path.isdir(cdir):
        return {"status": ST_NOT_REPRODUCIBLE, "detail": f"circuits/{slug}/ is not in the tree"}
    rep = verify_circuit(doc, cdir)
    bad = [c["detail"] for c in rep.get("checks", []) if not c.get("ok")]
    return {
        "status": ST_BENCH if rep.get("ok") else ST_FAILED,
        "determinism": "bit_exact_under_pin",
        "stim_version": (doc.get("circuit") or {}).get("stim_version"),
        "detail": "detector error model re-derived from the committed .stim" if rep.get("ok") else "; ".join(bad)[:400],
    }


def _repro_ler(doc, slug, decl):
    """Stage 3: the LER arithmetic exactly, then a seeded re-measurement.

    ``verify_ler`` owns both halves. Agreement here is agreement inside the
    entry's own ci95, which is what a Monte Carlo claim can offer and is
    reported as such rather than as a match.
    """
    circ = doc.get("circuit") or {}
    if not circ.get("ler"):
        return {"status": ST_NOT_APPLICABLE, "detail": "no circuit.ler block"}
    from ler_verify import verify_ler

    cdir = os.path.join(_repro_root(), "circuits", slug)
    if not os.path.isdir(cdir):
        return {"status": ST_NOT_REPRODUCIBLE, "detail": f"circuits/{slug}/ is not in the tree"}
    rep = verify_ler(doc, cdir)
    bad = [c["detail"] for c in rep.get("checks", []) if not c.get("ok")]
    if any("ldpc is not installed" in b for b in bad):
        return {"status": ST_NOT_REPRODUCIBLE, "detail": "the decoder is missing; install the research extra"}
    return {
        "status": ST_BENCH if rep.get("ok") else ST_FAILED,
        "determinism": "arithmetic_exact_remeasurement_within_ci95",
        "detail": "ler_per_round and ci95 recomputed, and re-measured on an "
        "independent seed inside the declared interval"
        if rep.get("ok")
        else "; ".join(bad)[:400],
    }


def _repro_certify(doc, slug, decl):
    """Stage 4: re-run the bounded exact certifier and compare to certs/."""
    cert_path = os.path.join(_repro_root(), "certs", f"{slug}.json")
    if not os.path.exists(cert_path):
        return {"status": ST_NOT_APPLICABLE, "detail": "no committed cert"}
    with open(cert_path, encoding="utf-8") as f:
        committed = json.load(f)
    tlim = decl.get("tlim_seconds", 600)
    try:
        from certify import certify
    except ImportError as e:
        return {"status": ST_NOT_REPRODUCIBLE, "detail": f"the certifier is unavailable: {e}"}
    got = certify(doc, tlim=tlim)
    if not got.get("d_exact") and committed.get("d_exact"):
        return {
            "status": ST_BUDGET,
            "detail": f"the solver did not close both sides within {tlim}s; the committed cert claims exact",
        }
    same = got.get("d_exact") == committed.get("d_exact") and all(
        got.get("sides", {}).get(s, {}).get("value") == committed.get("sides", {}).get(s, {}).get("value")
        for s in ("X", "Z")
    )
    return {
        "status": ST_CERTIFIED if same else ST_FAILED,
        "tlim_seconds": tlim,
        "solver": got.get("solver"),
        "detail": "re-certified and agreed with certs/" + slug + ".json"
        if same
        else f"disagrees with the committed cert: {got.get('sides')}",
    }


def _repro_construction(doc, slug, decl):
    """Stage 5: re-derive H_X and H_Z from a committed recipe, if there is one.

    The code object always reconstructs, because the matrices are in the entry.
    What usually does not is the SEARCH that found it. An entry with no
    committed recipe says not_reproducible and says why, which is a first-class
    answer rather than a gap.
    """
    status = decl.get("status")
    if status in (None, "not_reproducible"):
        return {
            "status": ST_NOT_REPRODUCIBLE,
            "detail": decl.get("reason") or "no constructor recipe is declared for this entry",
        }
    if status == "not_applicable":
        return {"status": ST_NOT_APPLICABLE, "detail": decl.get("reason", "")}
    script = decl.get("script")
    if not script:
        return {
            "status": ST_NOT_REPRODUCIBLE,
            "detail": "the manifest declares the stage applicable but names no script",
        }
    path = os.path.join(_repro_root(), script)
    if not os.path.exists(path):
        return {"status": ST_NOT_REPRODUCIBLE, "detail": f"{script} is not in this tree"}
    cmd = [sys.executable, path] + [str(a) for a in decl.get("args", [])]
    budget = decl.get("budget_seconds", 900)
    try:
        run = subprocess.run(cmd, cwd=_repro_root(), capture_output=True, text=True, timeout=budget, check=False)
    except subprocess.TimeoutExpired:
        return {"status": ST_BUDGET, "detail": f"{script} exceeded {budget}s"}
    if run.returncode != 0:
        return {"status": ST_FAILED, "detail": f"{script} exited {run.returncode}: {run.stderr.strip()[:300]}"}
    # The recipe is matched by the fingerprint the verifier computes, not by
    # the bytes of a rebuilt file: two runs may order rows differently and
    # still be the same stabilizer code.
    from qldpc_verify import verify as _verify

    want = (_verify(doc) or {}).get("fingerprint")
    got = None
    for line in (run.stdout or "").splitlines():
        if line.strip().startswith("fingerprint="):
            got = line.strip().split("=", 1)[1].strip()
    if got is None:
        return {"status": ST_FAILED, "detail": f"{script} printed no 'fingerprint=' line to compare"}
    return {
        "status": ST_RECONSTRUCTED if got == want else ST_FAILED,
        "script": script,
        "detail": "the recipe rebuilt this entry's stabilizer code"
        if got == want
        else f"rebuilt a different code ({got} != {want})",
    }


def cmd_reproduce(args):
    """Re-run one board entry's evidence chain and write a receipt.

    The cheap deterministic core (the trusted gate) runs by default; every
    expensive stage is opt-in behind its own flag, because an exact
    certification or an LER re-measurement is minutes to hours and CI is not
    where they belong.
    """
    slug = args.slug[:-5] if args.slug.endswith(".json") else args.slug
    slug = os.path.basename(slug)
    path = os.path.join(_repro_root(), "codes", f"{slug}.json")
    if not os.path.exists(path):
        print(f"no such board entry: codes/{slug}.json", file=sys.stderr)
        return 2
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    manifest = _repro_manifest(slug)
    digest = _sha256_file(path)

    want = {s: getattr(args, s) for s in REPRO_STAGES}
    if args.all:
        want = {s: True for s in REPRO_STAGES}
    want["verify"] = True  # the core is never skipped

    print(f"reproduce {slug}  sha256={digest[:16]}...")
    if manifest:
        print(f"  manifest: repro/{slug}.json (version {manifest.get('manifest_version')})")
        declared = manifest.get("artifact_sha256")
        if declared and declared != digest:
            print("  note: the entry has changed since the manifest was written; both digests are in the receipt")
    else:
        print("  manifest: none committed; stages derived from the entry")

    runners = {
        "verify": lambda d: _repro_verify(doc, d, args.seed),
        "circuits": lambda d: _repro_circuits(doc, slug, d),
        "ler": lambda d: _repro_ler(doc, slug, d),
        "certify": lambda d: _repro_certify(doc, slug, d),
        "construction": lambda d: _repro_construction(doc, slug, d),
    }
    stages = {}
    for name in REPRO_STAGES:
        decl = _stage_decl(manifest, name)
        if not want[name]:
            stages[name] = {"status": ST_SKIPPED, "detail": f"--{name} not requested"}
        elif decl.get("status") == "not_applicable":
            stages[name] = {"status": ST_NOT_APPLICABLE, "detail": decl.get("reason", "declared not applicable")}
        else:
            stages[name] = runners[name](decl)
        st = stages[name]
        print(f"  {name:<13} {st['status']:<22} {st.get('detail', '')[:90]}")

    failed = [n for n, s in stages.items() if s["status"] == ST_FAILED]
    overall = "disagreed" if failed else "reproduced"
    receipt = {
        "receipt_version": "1",
        "receipt_kind": "reproduction",
        "artifact": {
            "slug": slug,
            "path": f"codes/{slug}.json",
            "sha256": digest,
            "manifest_sha256": (
                _sha256_file(os.path.join(_repro_root(), "repro", f"{slug}.json")) if manifest else None
            ),
            "manifest_artifact_sha256": (manifest or {}).get("artifact_sha256"),
        },
        "environment": _repro_environment(),
        "stages": stages,
        "overall": overall,
        "authority": "non-authoritative: this receipt records a reproduction "
        "attempt and never changes an entry's verdict, tier, or "
        "ranking",
    }
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(receipt, f, indent=2, sort_keys=True)
            f.write("\n")
        print(f"  receipt -> {args.out}")
    print(f"  overall: {overall}")
    return 1 if failed else 0


def _warn_if_hooks_unset(root=common._ROOT, stream=None):
    """Emit a one-line warning when local .githooks are not configured for this clone."""
    import subprocess as _sp

    stream = sys.stderr if stream is None else stream
    try:
        r = _sp.run(
            ["git", "config", "--get", "core.hooksPath"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return False
    val = (r.stdout or "").strip() if r.returncode == 0 else ""
    if val != ".githooks":
        print(
            "warning: local git hooks are not enabled (run: git config core.hooksPath .githooks)",
            file=stream,
        )
        return True
    return False


def cmd_preflight(args):
    """Run the cheap pre-submission checks and exit non-zero on the first failure.

    The checks are: submission scope, codes format, ruff, family tag, board
    tests, prose.
    """
    import subprocess as _sp

    _warn_if_hooks_unset(common._ROOT)

    base = args.base_ref or ""
    if not base:
        # prefer upstream/main when available, fall back to origin/main
        # (mirroring verify/prepush_prose_check.sh). Refuse, rather than
        # silently diff against a fork's stale main, when there is no
        # upstream remote and origin is not the canonical repository.
        try:
            _sp.run(["git", "remote", "get-url", "upstream"], check=True, capture_output=True, cwd=common._ROOT)
            base = "upstream/main"
        except Exception:
            origin_url = ""
            try:
                r = _sp.run(
                    ["git", "remote", "get-url", "origin"],
                    check=True,
                    capture_output=True,
                    text=True,
                    cwd=common._ROOT,
                )
                origin_url = (r.stdout or "").strip()
            except Exception:
                origin_url = ""
            canonical = "unitaryfoundation/qldpc-challenge"
            if canonical not in origin_url:
                print("ERROR: no upstream remote, and origin is not the canonical repository:", file=sys.stderr)
                print("       %s" % (origin_url or "(none)"), file=sys.stderr)
                print("       Add the canonical repository as a remote and fetch it:", file=sys.stderr)
                print(
                    "         git remote add upstream https://github.com/unitaryfoundation/qldpc-challenge.git",
                    file=sys.stderr,
                )
                print("         git fetch upstream", file=sys.stderr)
                print("       or pass --base-ref <remote>/main explicitly.", file=sys.stderr)
                raise SystemExit(2)
            base = "origin/main"
    # verify the base ref exists before degrading behavior on it
    if (
        not _sp.run(
            ["git", "rev-parse", "--verify", "--quiet", base],
            cwd=common._ROOT,
            capture_output=True,
            check=False,
        ).returncode
        == 0
    ):
        print("ERROR: base ref '%s' not found; fetch or pass --base-ref <ref>." % base, file=sys.stderr)
        raise SystemExit(2)

    def run(label, cmd):
        print(f"== {label} ==")
        r = _sp.run(cmd, cwd=common._ROOT, check=False)
        if r.returncode != 0:
            print(f"preflight: FAILED at {label}", file=sys.stderr)
            raise SystemExit(r.returncode)

    run(
        "submission scope",
        ["uv", "run", "--frozen", "python", "verify/check_submission_scope.py", "--root", common._ROOT, "--base", base],
    )
    # ties, dominance and codes that smaller entries give side by side, as
    # verify judges them; CI also reads the open PRs and the maintainer's label
    run(
        "frontier",
        [
            "uv",
            "run",
            "--frozen",
            "python",
            "verify/check_frontier.py",
            "--enforce",
            "--fetch",
            "--root",
            common._ROOT,
            "--base",
            base,
        ],
    )
    # canonical JSON and <n>-<k>-<d> naming of changed codes/ entries, as
    # pr-checks runs it: a hand-written indent-2 file passes every other
    # local check and is refused only in CI.
    run(
        "codes format",
        ["uv", "run", "--frozen", "python", "verify/check_codes_format.py", "--root", common._ROOT, "--base", base],
    )

    # ruff on added Python files
    out = _sp.run(
        ["git", "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", f"{base}...HEAD", "--", "*.py"],
        cwd=common._ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    added = [f for f in out.stdout.split("\x00") if f]
    if added:
        run("ruff check", ["uv", "run", "--frozen", "--only-group", "dev", "ruff", "check", *added])
        run("ruff format", ["uv", "run", "--frozen", "--only-group", "dev", "ruff", "format", "--check", *added])

    run(
        "family-tag consistency",
        [
            "uv",
            "run",
            "--frozen",
            "--extra",
            "research",
            "python",
            "-m",
            "pytest",
            "-q",
            "verify/test_family_tag_consistency.py",
        ],
    )
    run(
        "board-marked tests",
        ["uv", "run", "--frozen", "--extra", "research", "python", "run_tests.py", "-m", "board"],
    )

    body = getattr(args, "body_file", "") or "/dev/null"
    run("prose", ["verify/prepush_prose_check.sh", body])

    if getattr(args, "gate", False):
        # CI's refutation battery on the changed entries (issue #7688): the
        # same script the verify job runs, at a fresh seed, so a claim that
        # falls here falls before the PR is opened rather than after.
        run(
            "gate (CI's refutation battery on the changed entries)",
            ["uv", "run", "--frozen", "--extra", "research", "python", "verify/gate_changed.py", base],
        )

    print("preflight: OK")
