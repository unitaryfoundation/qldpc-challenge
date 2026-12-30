#!/usr/bin/env python3
"""Re-measure a board entry's distance claim on fresh seeds before targeting it.

A leaderboard distance is a witness-backed *upper* bound, and a claim that is one
or two units soft makes any candidate tuned to beat it wasted budget -- while a
refutation is itself a valid submission.

Verdicts: `refuted` (a lighter logical was exhibited; decisive), `holds` (the
search reached the claim and found nothing lighter; evidence, not proof) and
`inconclusive` (it did not even reach the claim; says nothing about the code, and
must not be read as corroboration).

Search: random information sets on both Pauli sides, via `verify/gf2_fast` when
built (`make fast`), else NumPy. Every witness is re-validated against the raw
matrices before it is recorded; one that fails is discarded.

  ladder  one entry, an escalating budget ladder on fresh seeds each rung
  screen  several entries at one budget, to triage a whole cell's leaders
  pair    a candidate against the board entry it would beat ONLY on d, at one
          matched budget -- the audit a d-only gain owes before it is packaged

Pass `--witness-out` (ladder) or `--witness-dir` (screen, pair): the best support is
written on every new best, so a rung killed by a time limit still leaves the
artifact a revision needs. Set `--pair-depth` to the depth the claim's own ladder
used; the default of 10 under-reads against the 24-80 these affine ladders used,
so a soft claim cannot be refuted and lands on `inconclusive`.

  python research/audits/leader_audit.py ladder codes/360-12-24.json \
      --ladder 1000000:101 5000000:201 --pair-depth 64 --witness-out /tmp/w.json
  python research/audits/leader_audit.py screen --trials 2000000 --seeds 51 52 \
      --pair-depth 64 codes/672-20-32.json codes/922-18-31.json
  python research/audits/leader_audit.py pair research/candidates/<n>-<k>-<d>.json \
      --trials 2000000 --seeds 51 52 --pair-depth 64 --witness-dir /tmp/pair \
      --json-out /tmp/pair/audit.json

A construction fixes n, k and w, so a candidate can only beat its board peer
on d, and d is a bound that can be too high. `pair` decides which of the two
numbers is wrong by measuring both at the SAME budget:

  drop       the candidate's own claim came down -> it was inflated; do not package
  redirect   the board peer came down -> the real submission is the peer's revision
  credible   both held at matched depth -> the gain survives the audit
  inconclusive  neither was reached -> no information; deeper or not at all

`holds` never upgrades a claim to the exact (`d=`) tier; that needs
`verify/certify.py`.
"""

import argparse
import glob
import json
import os
import re
import sys
import tempfile
import time

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.abspath(os.path.join(_HERE, "..", ".."))
_CODES = os.path.join(_REPO, "codes")
for _p in (
    os.path.join(_REPO, "research", "kit"),
    os.path.join(_REPO, "verify"),
    os.path.join(_REPO, "research", "certs"),
):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Verdict tokens: printed and written verbatim, so a script can match the string
# the README documents. Exit 2 is the documented "a claim was refuted" signal a
# gating script keys on, so a usage error or an unusable entry must not reuse it.
VERDICT_REFUTED = "refuted"
VERDICT_HOLDS = "holds"
VERDICT_INCONCLUSIVE = "inconclusive"
EXIT_OK = 0
EXIT_REFUTED = 2
EXIT_INVALID = 3

import peer_audit  # noqa: E402
import gf2  # noqa: E402
import heuristic_distance as hd  # noqa: E402

try:
    import qedist_certify  # noqa: E402
    import qedist_stabilizer_certify  # noqa: E402
except Exception:  # noqa: BLE001
    qedist_certify = None
    qedist_stabilizer_certify = None
import surrogate  # noqa: E402
from css import compute_k, verify_css  # noqa: E402


def load_entry(path):
    """Return (n, k, HX, HZ, doc) for a board JSON entry."""
    with open(path) as fh:
        doc = json.load(fh)
    n = int(doc["n"])
    HX = _rows_to_dense(doc["checks"]["X"], n)
    HZ = _rows_to_dense(doc["checks"]["Z"], n)
    return n, int(doc["k"]), HX, HZ, doc


def _rows_to_dense(rows, n):
    M = np.zeros((len(rows), n), dtype=np.int8)
    for i, row in enumerate(rows):
        for q in row:
            M[i, int(q)] ^= 1
    return M


def _dense_weight(HX, HZ):
    """Max check weight of two already-dense check matrices, 0 if both are empty.

    ONE definition of "the weight" for this file: the row weight of the matrices
    over GF(2), where a check index that appears twice cancels. Every place that
    compares or prints a weight -- the measurement, the candidate in
    ``select_peers`` and its peers -- goes through here, so an equal-w
    comparison cannot end up weighing one side from the matrices and the other
    from the JSON rows.
    """
    w = 0
    for M in (HX, HZ):
        if M.shape[0]:
            w = max(w, int(M.sum(axis=1).max()))
    return w


def ris(HX, HZ, trials, seed, threads=8, pair_depth=10, prepared=None):
    """One RIS search on both sides. Returns (weight, side, support, seconds).

    A thin shell over ``surrogate.distance_rand_witness``: the backend choice,
    the per-side seed streams, and the Python re-check of whatever a backend
    proposes all live in the kit, so this harness and any other caller measure
    the same way. ``prepared`` (from ``surrogate.prepare_distance_search``) is
    built once by the ladder and screen loops and reused, since the GF(2) bases
    depend only on the check matrices.

    A backend proposal that fails validation comes back as the no-logical
    result, exactly like a search that found nothing: neither can move a
    reading or reach a witness file.
    """
    t0 = time.time()
    found = surrogate.distance_rand_witness(
        HX, HZ, trials, seed, backend="auto", threads=threads, pair_depth=pair_depth, prepared=prepared
    )
    if not found:
        return float("inf"), "", [], time.time() - t0
    return found.weight, found.side, found.support, time.time() - t0


def validate_witness(n, HX, HZ, side, weight, support):
    """Re-check a proposed logical against the raw matrices, independently.

    The check itself is ``surrogate.validate_logical``; this keeps the harness's
    argument order, and ``n`` is read from the matrices, so a caller that passes
    a mismatched ``n`` is told rather than silently believed.
    """
    if int(n) != int(np.asarray(HX).shape[1]):
        return False, f"n={n} does not match the matrices ({np.asarray(HX).shape[1]})"
    return surrogate.validate_logical(HX, HZ, side, weight, support)


def describe(n, k_claim, HX, HZ, doc, tag):
    k = compute_k(HX, HZ)
    css_ok = verify_css(HX, HZ)
    w = _dense_weight(HX, HZ)
    print(
        f"{tag}: n={n} k={k} (claimed {k_claim}) w={w} css_ok={css_ok}"
        f" claim d<={doc['distance']['d']}"
        f" (X={doc['distance']['X']['value']}, Z={doc['distance']['Z']['value']})",
        flush=True,
    )
    return k, w, css_ok


def _reject_unusable(entry, k, k_claim, css_ok):
    """Refuse to score an entry that is not the code it claims to be.

    A verdict, an exit code and a witness are all things a gating script acts
    on. Producing them for an entry whose check matrices do not commute, or
    whose recorded ``k`` is not the ``k`` of its matrices, means acting on a
    refutation of something that is not the claimed CSS code.
    """
    if not css_ok:
        print(f"ERROR: {entry}: H_X H_Z^T != 0 over GF(2); not a CSS code", file=sys.stderr, flush=True)
        return True
    if k != k_claim:
        print(
            f"ERROR: {entry}: recomputed k={k} != recorded k={k_claim}; "
            "a verdict here would not be about the claimed code",
            file=sys.stderr,
            flush=True,
        )
        return True
    return False


def _verdict(best_weight, claim):
    if best_weight < claim:
        return VERDICT_REFUTED
    if best_weight == claim:
        return VERDICT_HOLDS
    return VERDICT_INCONCLUSIVE


def _parse_ladder(text):
    """'1000000:101,102 5000000:201' -> [(1000000, [101, 102]), (5000000, [201])].

    A rung with no seeds runs zero searches but still appears in the log, so it
    is rejected rather than silently skipped: a reader would otherwise take the
    deep rung for run, and the verdict would be computed from the rungs that did
    run. A non-positive trial count is the same failure mode and is rejected too.
    """
    out = []
    for rung in text:
        trials, sep, seeds = rung.partition(":")
        if not sep:
            raise argparse.ArgumentTypeError(f"ladder rung {rung!r} has no seeds; expected TRIALS:SEED[,SEED...]")
        try:
            n_trials = int(trials)
            seed_list = [int(s) for s in seeds.split(",") if s]
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"ladder rung {rung!r}: {exc}") from None
        if not seed_list:
            raise argparse.ArgumentTypeError(f"ladder rung {rung!r} has no seeds; expected TRIALS:SEED[,SEED...]")
        if n_trials <= 0:
            raise argparse.ArgumentTypeError(f"ladder rung {rung!r}: trials must be positive")
        out.append((n_trials, seed_list))
    return out


def _write_witness(path, payload):
    """Persist a witness with an atomic replace.

    Called on *every* new best rather than once at the end of a ladder: a rung
    can be killed by a time limit or a scheduler, and the witness behind the
    lightest reading is the artifact a distance revision needs. Losing it costs
    a re-run of the whole rung.

    The scratch file comes from ``tempfile.mkstemp`` rather than a fixed
    ``<path>.tmp``: two processes writing the same path would otherwise race for
    the same scratch name and one would clobber the other's half-written file.
    """
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(payload, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.chmod(tmp, 0o644)  # mkstemp is 0600; keep the usual umask-style default
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _witness_stem(entry):
    """Return a stable, collision-free stem for one entry's screen witness file.

    ``os.path.basename`` alone lets two entries that share a file name -- a board
    entry and a copy of it kept in a scratch directory -- overwrite each other's
    witness. Naming by the path relative to the repo (the convention elsewhere
    in ``verify/``) keeps one file per entry; a path outside the repo falls back
    to the absolute path, which is unique for the same reason.
    """
    absolute = os.path.abspath(entry)
    rel = os.path.relpath(absolute, _REPO)
    if rel.startswith(".."):
        rel = absolute
    if rel.endswith(".json"):
        rel = rel[:-5]
    return re.sub(r"[^A-Za-z0-9._-]+", "_", rel)


def _best_payload(entry, n, k, claim, best, verdict=None):
    payload = {"entry": entry, "n": n, "k": k, "claim": claim, **best}
    if verdict is not None:
        payload["verdict"] = verdict
    return payload


def _measure_qedist(entry, seconds, threads, qedist_root):
    with open(entry, encoding="utf-8") as fh:
        doc = json.load(fh)
    code_type = doc.get("code_type", "CSS")
    if code_type == "stabilizer":
        n = int(doc["n"])
        k = int(doc["k"])
        stabs = (doc.get("checks") or {}).get("S") or []
        if not stabs:
            print(f"ERROR: {entry}: stabilizer entry missing checks.S", file=sys.stderr, flush=True)
            return None
        w = max((len(set(s.get("X") or []) | set(s.get("Z") or [])) for s in stabs), default=0)
        dist = doc.get("distance") or {}
        claim = int(dist["d"]) if "d" in dist else int(dist["P"]["value"])
        print(f"{os.path.basename(entry)}: n={n} k={k} w={w} stabilizer claim d<={claim}", flush=True)
        if qedist_stabilizer_certify is None:
            print("QEDist stabilizer certifier unavailable", file=sys.stderr)
            return None
        cert = qedist_stabilizer_certify.certify(doc, root=qedist_root, tlim=seconds, threads=threads)
    else:
        n, k_claim, HX, HZ, doc = load_entry(entry)
        k, w, css_ok = describe(n, k_claim, HX, HZ, doc, os.path.basename(entry))
        if _reject_unusable(entry, k, k_claim, css_ok):
            return None
        claim = int(doc["distance"]["d"])
        if qedist_certify is None:
            print("QEDist certifier unavailable", file=sys.stderr)
            return None
        cert = qedist_certify.certify(doc, root=qedist_root, tlim=seconds, threads=threads)
    d_exact = bool(cert.get("d_exact"))
    refuted = False
    weight = claim
    lbs = []
    for side, blk in (cert.get("sides") or {}).items():
        if blk.get("lower_bound") is not None:
            lbs.append(int(blk["lower_bound"]))
        if blk.get("status") == "SAT":
            refuted = True
            if blk.get("upper_bound") is not None:
                weight = min(weight, int(blk["upper_bound"]))
        if blk.get("upper_bound") is not None and int(blk["upper_bound"]) < claim:
            refuted = True
            weight = min(weight, int(blk["upper_bound"]))
    if refuted:
        verdict = VERDICT_REFUTED
        lower_bound = min(lbs) if lbs else None
    elif d_exact:
        verdict = VERDICT_HOLDS
        weight = claim
        lower_bound = claim
    else:
        verdict = VERDICT_INCONCLUSIVE
        lower_bound = min(lbs) if lbs else None
        if lower_bound is not None:
            weight = lower_bound
    print(f"  QEDist: d_exact={d_exact} lower_bound={lower_bound} refuted={refuted}", flush=True)
    return {
        "entry": entry,
        "stem": os.path.splitext(os.path.basename(entry))[0],
        "n": n,
        "k": k,
        "w": w,
        "claim": claim,
        "weight": weight,
        "verdict": verdict,
        "d_exact": d_exact,
        "lower_bound": lower_bound,
        "tool": "qedist",
        "seconds": float(seconds),
        "side": None,
        "support": [],
        "seed": None,
        "trials": 0,
    }


def cmd_ladder(args):
    n, k_claim, HX, HZ, doc = load_entry(args.entry)
    k, w, css_ok = describe(n, k_claim, HX, HZ, doc, os.path.basename(args.entry))
    if _reject_unusable(args.entry, k, k_claim, css_ok):
        return EXIT_INVALID
    claim = doc["distance"]["d"]
    if args.witness_out and os.path.exists(args.witness_out):
        # A file left by an earlier run would survive a run in which nothing is
        # found or every proposal is discarded, and then read as this run's
        # artifact -- stale `verdict: refuted` included.
        os.remove(args.witness_out)
    prepared = surrogate.prepare_distance_search(HX, HZ)
    best = {"weight": n + 1, "side": None, "support": [], "seed": None, "trials": None}
    print(f"  pair_depth={args.pair_depth} threads={args.threads}", flush=True)
    for trials, seeds in args.ladder:
        for seed in seeds:
            weight, side, support, dt = ris(HX, HZ, trials, seed, args.threads, args.pair_depth, prepared=prepared)
            ok, why = validate_witness(n, HX, HZ, side, weight, support)
            print(f"  trials={trials:>10,} seed={seed}: d<={weight} side={side} [{dt:.0f}s] witness={why}", flush=True)
            if not ok:
                # A proposal that fails the independent re-check must not move
                # the bar: otherwise the verdict, and the saved witness, could
                # be driven by exactly the accelerator bug this re-check exists
                # to catch.
                print(f"    DISCARDED d<={weight}: {why}", flush=True)
                continue
            if weight < best["weight"]:
                best = {"weight": weight, "side": side, "support": support, "seed": seed, "trials": trials}
                print(f"    NEW BEST d<={weight} side={side} support={support}", flush=True)
                if args.witness_out:
                    _write_witness(args.witness_out, _best_payload(args.entry, n, k, claim, best))
    verdict = _verdict(best["weight"], claim)
    # eff(kd^2/n) is only meaningful once a logical was actually found: when
    # nothing was, the best weight is the n + 1 sentinel, not a distance.
    eff = f"eff(kd^2/n)={k * best['weight'] ** 2 / n:.2f} " if best["weight"] <= n else ""
    print(
        f"VERDICT: n={n} k={k} claim={claim} d_ub={best['weight']} {eff}-> {verdict}",
        flush=True,
    )
    if args.witness_out and best["support"]:
        _write_witness(args.witness_out, _best_payload(args.entry, n, k, claim, best, verdict))
    return EXIT_REFUTED if verdict == VERDICT_REFUTED else EXIT_OK


def _is_stabilizer_doc(doc):
    return isinstance(doc, dict) and doc.get("code_type") == "stabilizer"


def _stabilizer_matrices(doc):
    """Return (A, B) dense GF(2) matrices for a stabilizer entry's checks.S."""
    n = int(doc["n"])
    rows = (doc.get("checks") or {}).get("S")
    if not isinstance(rows, list):
        raise KeyError("S")
    A = np.zeros((len(rows), n), dtype=np.int8)
    B = np.zeros((len(rows), n), dtype=np.int8)
    for i, row in enumerate(rows):
        for q in row.get("X") or []:
            A[i, int(q)] ^= 1
        for q in row.get("Z") or []:
            B[i, int(q)] ^= 1
    return A, B


def _stabilizer_weight(A, B):
    """Max Pauli check weight of symplectic generators (A | B)."""
    if A.shape[0] == 0:
        return 0
    return int((A | B).sum(axis=1).max())


def _stabilizer_claim(doc):
    dist = doc.get("distance") or {}
    return int(dist["d"]) if "d" in dist else int(dist["P"]["value"])


def _load_stabilizer_entry(path, doc=None):
    """Return (n, k_claim, A, B, doc) for a stabilizer JSON entry."""
    if doc is None:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    n = int(doc["n"])
    A, B = _stabilizer_matrices(doc)
    return n, int(doc["k"]), A, B, doc


def _reject_unusable_stabilizer(entry, k, k_claim, comm_ok):
    if not comm_ok:
        print(f"ERROR: {entry}: A B^T + B A^T != 0 over GF(2); generators do not commute", file=sys.stderr, flush=True)
        return True
    if k != k_claim:
        print(
            f"ERROR: {entry}: recomputed k={k} != recorded k={k_claim}; "
            "a verdict here would not be about the claimed code",
            file=sys.stderr,
            flush=True,
        )
        return True
    return False


def _measure_stabilizer(entry, doc, trials, seeds, pair_depth, witness_dir=None):
    """Screen one stabilizer entry using Pauli-weight RIS search."""
    try:
        n, k_claim, A, B, doc = _load_stabilizer_entry(entry, doc)
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        print(f"ERROR: {entry}: invalid stabilizer entry ({exc})", file=sys.stderr, flush=True)
        return None
    comm_ok = not bool(((A @ B.T + B @ A.T) % 2).any())
    S = np.concatenate([A, B], axis=1)
    k = n - gf2.rank(S) if S.shape[0] else n
    w = _stabilizer_weight(A, B)
    claim = _stabilizer_claim(doc)
    print(
        f"{os.path.basename(entry)}: n={n} k={k} (claimed {k_claim}) w={w} stabilizer comm_ok={comm_ok}"
        f" claim d<={claim}",
        flush=True,
    )
    if _reject_unusable_stabilizer(entry, k, k_claim, comm_ok):
        return None
    best = {"weight": n + 1, "side": None, "support": [], "seed": None, "trials": trials}
    for seed in seeds:
        t0 = time.time()
        weight, witness = hd.ris_min_pauli_logical(A, B, trials=trials, seed=seed, pair_depth=pair_depth)
        dt = time.time() - t0
        if weight is None or witness is None:
            print(f"  seed={seed}: d<=inf side=P [{dt:.0f}s] witness=none", flush=True)
            continue
        v = np.asarray(witness, dtype=np.int8) % 2
        if v.shape != (2 * n,):
            print(f"    DISCARDED d<={weight}: invalid witness shape {v.shape}", flush=True)
            continue
        ok = bool(hd.valid_pauli_logical(v, A, B))
        why = "ok" if ok else "not a nontrivial logical operator"
        pweight = int(hd.pauli_weight_rows(v[None, :], n)[0]) if ok else int(weight)
        print(f"  seed={seed}: d<={pweight} side=P [{dt:.0f}s] witness={why}", flush=True)
        if not ok:
            print(f"    DISCARDED d<={weight}: {why}", flush=True)
            continue
        if pweight < best["weight"]:
            pw = hd.pauli_witness(v, n)
            best = {
                "weight": pweight,
                "side": "P",
                "support": pw,
                "seed": seed,
                "trials": trials,
            }
            print(f"    NEW BEST d<={pweight} side=P support={pw}", flush=True)
            if witness_dir:
                _write_witness(
                    os.path.join(witness_dir, f"{_witness_stem(entry)}.json"),
                    _best_payload(entry, n, k, claim, best),
                )
    return {
        "entry": entry,
        "stem": os.path.splitext(os.path.basename(entry))[0],
        "n": n,
        "k": k,
        "w": w,
        "claim": claim,
        "weight": best["weight"],
        "verdict": _verdict(best["weight"], claim),
    }


def _measure(entry, trials, seeds, threads, pair_depth, witness_dir=None):
    """Screen one entry at one budget. Returns its row, or None if unusable.

    Shared by `screen` and `pair`: a comparison between a candidate and a peer
    only means something if both went through the same search, budget, depth and
    witness re-check.
    """
    with open(entry, encoding="utf-8") as fh:
        raw_doc = json.load(fh)
    if _is_stabilizer_doc(raw_doc):
        return _measure_stabilizer(entry, raw_doc, trials, seeds, pair_depth, witness_dir)
    n, k_claim, HX, HZ, doc = load_entry(entry)
    k, w, css_ok = describe(n, k_claim, HX, HZ, doc, os.path.basename(entry))
    if _reject_unusable(entry, k, k_claim, css_ok):
        return None
    claim = doc["distance"]["d"]
    prepared = surrogate.prepare_distance_search(HX, HZ)
    best = {"weight": n + 1, "side": None, "support": [], "seed": None, "trials": trials}
    for seed in seeds:
        weight, side, support, dt = ris(HX, HZ, trials, seed, threads, pair_depth, prepared=prepared)
        ok, why = validate_witness(n, HX, HZ, side, weight, support)
        print(f"  seed={seed}: d<={weight} side={side} [{dt:.0f}s] witness={why}", flush=True)
        if not ok:
            print(f"    DISCARDED d<={weight}: {why}", flush=True)
            continue
        if weight < best["weight"]:
            best = {"weight": weight, "side": side, "support": support, "seed": seed, "trials": trials}
            print(f"    NEW BEST d<={weight} side={side} support={support}", flush=True)
            if witness_dir:
                _write_witness(
                    os.path.join(witness_dir, f"{_witness_stem(entry)}.json"),
                    _best_payload(entry, n, k, claim, best),
                )
    return {
        "entry": entry,
        "stem": os.path.splitext(os.path.basename(entry))[0],
        "n": n,
        "k": k,
        "w": w,
        "claim": claim,
        "weight": best["weight"],
        "verdict": _verdict(best["weight"], claim),
    }


def cmd_screen(args):
    rows = []
    backend = getattr(args, "backend", "ris")
    if backend == "qedist":
        print(f"  backend=qedist seconds={args.seconds} threads={args.threads}", flush=True)
    else:
        print(f"  pair_depth={args.pair_depth} threads={args.threads}", flush=True)
    for entry in args.entries:
        if backend == "qedist":
            m = _measure_qedist(entry, args.seconds, args.threads, args.qedist)
        else:
            m = _measure(entry, args.trials, args.seeds, args.threads, args.pair_depth, args.witness_dir)
        if m is None:
            return EXIT_INVALID
        rows.append((m["stem"], m["n"], m["k"], m["w"], m["claim"], m["weight"], m["verdict"]))
    print("=" * 72)
    print(f"{'entry':>14s} | {'n':>4s} {'k':>4s} {'w':>2s} {'claim':>5s} {'d_ub':>5s}  verdict")
    for name, n, k, w, claim, best, verdict in rows:
        print(f"{name:>14s} | {n:4d} {k:4d} {w:2d} {claim:5d} {best:5d}  {verdict}")
    return EXIT_REFUTED if any(r[-1] == VERDICT_REFUTED for r in rows) else EXIT_OK


def _display(path):
    """Repo-relative path when it is inside the repo, so logs stay copy-pasteable."""
    absolute = os.path.abspath(path)
    rel = os.path.relpath(absolute, _REPO)
    return path if rel.startswith("..") else rel


def _doc_weight(doc):
    """Max check weight of a submission-shaped doc, by the route load_entry takes.

    The rows are turned into the same dense matrices ``load_entry`` builds and
    then weighed by ``_dense_weight``, so a doc and a pair of matrices cannot
    disagree about their own weight.
    """
    if _is_stabilizer_doc(doc):
        A, B = _stabilizer_matrices(doc)
        return _stabilizer_weight(A, B)
    n = int(doc["n"])
    return _dense_weight(_rows_to_dense(doc["checks"]["X"], n), _rows_to_dense(doc["checks"]["Z"], n))


def _doc_claim(doc):
    dist = doc.get("distance") or {}
    return int(dist["d"]) if "d" in dist else int(dist["P"]["value"])


def select_peers(candidate):
    """Board entries the candidate would beat on d and on nothing else.

    A peer has the same code_type, the same n, the same k and the same max check
    weight, and a LOWER claimed d: over such a pair exactly one axis is strict,
    and that axis is d, a witness-backed upper bound and so the one most likely
    to be too high. Re-measuring the peer beside the candidate at one budget is
    what turns a d-only gain from a claim into a comparison. The candidate's own
    file is skipped when it already sits on the board.
    """
    with open(candidate, encoding="utf-8") as fh:
        doc = json.load(fh)
    is_stab = _is_stabilizer_doc(doc)
    n = int(doc["n"])
    k_claim = int(doc["k"])
    w = _doc_weight(doc)
    d_claim = _doc_claim(doc)
    here = os.path.abspath(candidate)
    peers = []
    for path in sorted(glob.glob(os.path.join(_CODES, "*.json"))):
        if os.path.abspath(path) == here:
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                bdoc = json.load(fh)
            if _is_stabilizer_doc(bdoc) != is_stab:
                continue
            if int(bdoc["n"]) != n or int(bdoc["k"]) != k_claim:
                continue
            b_d = _doc_claim(bdoc)
            if _doc_weight(bdoc) != w or b_d >= d_claim:
                continue
            # placeholders (d = 1) are not d-only peers: beating one on d alone
            # is not the suspect inflated-bound pattern.
            if b_d <= 1:
                continue
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            continue  # a broken board file never blocks a candidate
        peers.append(path)
    return peers


DECISION_DROP = "drop: the candidate's d is inflated at this depth -- do not package it"
DECISION_REDIRECT = (
    "redirect: the board peer's d is inflated -- the submission worth making is the peer's distance revision"
)
DECISION_CREDIBLE = "credible: both claims held at matched depth -- the gain survives"
DECISION_INCONCLUSIVE = "inconclusive: neither claim was reached at this depth -- no information"


def decide(candidate, peers):
    """Return the pair audit's decision, from the two measured claims.

    Order is deliberate: a candidate whose own number came down is dropped even
    when the peer is also soft, because packaging it is still the wrong move.
    Only once the candidate holds does a collapsing peer become the finding --
    and a board entry shown to be inflated is a valid submission in itself.
    """
    if candidate["verdict"] == VERDICT_REFUTED:
        return DECISION_DROP, EXIT_REFUTED
    if any(p["verdict"] == VERDICT_REFUTED for p in peers):
        return DECISION_REDIRECT, EXIT_REFUTED
    if candidate["verdict"] == VERDICT_HOLDS and all(p["verdict"] == VERDICT_HOLDS for p in peers):
        return DECISION_CREDIBLE, EXIT_OK
    return DECISION_INCONCLUSIVE, EXIT_OK


def cmd_pair(args):
    peers = list(args.peer) if args.peer else select_peers(args.candidate)
    if not peers:
        print(
            "ERROR: no board entry shares this candidate's (n, k, w) with a lower d, "
            "so there is nothing for a d-only gain to beat. This is not the suspect "
            "pattern -- use `screen` or `ladder`.",
            file=sys.stderr,
            flush=True,
        )
        return EXIT_INVALID
    backend = getattr(args, "backend", "ris")
    if backend == "qedist":
        print(f"pair: backend=qedist seconds={args.seconds} threads={args.threads}", flush=True)
    else:
        print(
            f"pair: trials={args.trials:,} seeds={args.seeds} pair_depth={args.pair_depth} threads={args.threads}",
            flush=True,
        )
    print(f"  candidate: {_display(args.candidate)}", flush=True)
    for p in peers:
        print(f"  peer:      {_display(p)}", flush=True)
    results = []
    for entry in [args.candidate] + peers:
        print("-" * 72, flush=True)
        if getattr(args, "backend", "ris") == "qedist":
            m = _measure_qedist(entry, args.seconds, args.threads, args.qedist)
        else:
            m = _measure(entry, args.trials, args.seeds, args.threads, args.pair_depth, args.witness_dir)
        if m is None:
            return EXIT_INVALID
        results.append(m)
    print("=" * 72)
    print(f"{'entry':>14s} | {'n':>4s} {'k':>4s} {'w':>2s} {'claim':>5s} {'d_ub':>5s}  verdict")
    for m in results:
        print(
            f"{m['stem']:>14s} | {m['n']:4d} {m['k']:4d} {m['w']:2d} {m['claim']:5d} {m['weight']:5d}  {m['verdict']}"
        )
    decision, rc = decide(results[0], results[1:])
    print(f"DECISION: {decision}", flush=True)
    json_out = getattr(args, "json_out", None)
    if json_out:
        # The record the two packaging paths consume (research/kit/peer_audit.py,
        # issue #4236): the budget, the decision, and the peers measured, so a
        # d-only gain can be checked against the depth its claim rests on
        # rather than taken on the word of a note.
        if backend == "qedist":
            rec = peer_audit.record(
                args.candidate,
                peers,
                results,
                decision,
                backend="qedist",
                tool="qedist",
                seconds=args.seconds,
                threads=args.threads,
                exit_code=rc,
            )
        else:
            rec = peer_audit.record(
                args.candidate,
                peers,
                results,
                decision,
                trials=args.trials,
                seeds=args.seeds,
                pair_depth=args.pair_depth,
                threads=args.threads,
                exit_code=rc,
            )
        _write_witness(json_out, rec)
        print(f"wrote {json_out}", flush=True)
    return rc


class _Parser(argparse.ArgumentParser):
    """argparse exits 2 on a usage error, and 2 is also EXIT_REFUTED.

    A gating script keys on 2 meaning "a claim was refuted", so a mistyped
    invocation must not be indistinguishable from one.
    """

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(EXIT_INVALID, f"{self.prog}: error: {message}\n")


def main(argv=None):
    ap = _Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    lad = sub.add_parser("ladder", help="escalating budget ladder on one entry")
    lad.add_argument("entry")
    lad.add_argument(
        "--ladder",
        nargs="+",
        required=True,
        metavar="TRIALS:SEED,SEED",
        type=str,
        help="e.g. 1000000:101,102 20000000:301,302",
    )
    lad.add_argument("--threads", type=int, default=8)
    lad.add_argument(
        "--pair-depth",
        type=int,
        default=10,
        help="how many of the lightest reduced rows are combined pairwise each trial "
        "(larger finds lighter logicals for little extra cost; match the depth the claim's "
        "own ladder used, e.g. 64, or the reading is not comparable)",
    )
    lad.add_argument(
        "--witness-out",
        default=None,
        help="file to write the lightest validated witness to; cleared at the start of a run "
        "and rewritten on every new best",
    )
    lad.set_defaults(func=cmd_ladder)

    scr = sub.add_parser("screen", help="one budget, several entries")
    scr.add_argument("entries", nargs="+")
    scr.add_argument("--trials", type=int, default=2_000_000)
    scr.add_argument("--seeds", type=int, nargs="+", default=[51])
    scr.add_argument("--threads", type=int, default=8)
    scr.add_argument("--pair-depth", type=int, default=10)
    scr.add_argument("--backend", choices=("ris", "qedist"), default="ris")
    scr.add_argument("--qedist", default=None)
    scr.add_argument("--seconds", type=float, default=60.0)
    scr.add_argument(
        "--witness-dir",
        default=None,
        help="directory to drop one witness file per entry, named after the entry's path "
        "within the repo so two same-named entries cannot overwrite each other",
    )
    scr.set_defaults(func=cmd_screen)

    pr = sub.add_parser(
        "pair",
        help="candidate vs the board entry it would beat only on d, at one matched budget",
    )
    pr.add_argument("candidate", help="a submission-shaped JSON: research/candidates/... or codes/...")
    pr.add_argument(
        "--peer",
        nargs="+",
        default=None,
        help="board entry/entries to compare against; default is every codes/ entry with the "
        "same n, k and max check weight and a lower claimed d (the d-only peers; "
        "d = 1 placeholders are never peers)",
    )
    pr.add_argument("--trials", type=int, default=2_000_000)
    pr.add_argument("--seeds", type=int, nargs="+", default=[51])
    pr.add_argument("--threads", type=int, default=8)
    pr.add_argument("--pair-depth", type=int, default=10)
    pr.add_argument("--backend", choices=("ris", "qedist"), default="ris")
    pr.add_argument("--qedist", default=None)
    pr.add_argument("--seconds", type=float, default=60.0)
    pr.add_argument(
        "--witness-dir",
        default=None,
        help="directory to drop one witness file per entry, named after the entry's path "
        "within the repo so the candidate and its peer cannot overwrite each other",
    )
    pr.add_argument(
        "--json-out",
        default=None,
        help="write the audit record (budget, seeds, pair depth, decision, peers) here; "
        "./qldpc submit --peer-audit and promote.py's evidence.peer_audit take this file",
    )
    pr.set_defaults(func=cmd_pair)

    args = ap.parse_args(argv)
    if getattr(args, "ladder", None):
        try:
            args.ladder = _parse_ladder(args.ladder)
        except argparse.ArgumentTypeError as exc:
            ap.error(str(exc))
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
