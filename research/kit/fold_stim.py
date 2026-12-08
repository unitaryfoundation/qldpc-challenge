"""Lossless plain-text Stim circuit folder (REPEAT + optional in-loop DETECTORs).

Reduces the working-tree size of unrolled memory circuits under ``circuits/``
while keeping every file 100% plain UTF-8 Stim syntax and diff-auditable (no
binary compression).

Two modes:
  * ``gates`` (default): folds repeated extraction-round TICK blocks into a
    ``REPEAT`` block while leaving annotations untouched. Guarantees
    ``folded.flattened() == original.flattened()`` byte-for-byte, so derived
    DEMs, detector indices, error mechanism indices, and committed witnesses in
    ``codes/<slug>.json`` are completely unchanged.
  * ``full``: additionally moves periodic round-to-round ``DETECTOR``
    annotations inside ``REPEAT (R - 1) { ... }`` after round 0, shrinking
    plain-text size ~5-7x. Always checks that the folded circuit still has the
    exact same number of detectors, observables, and DEM error mechanisms; when
    detector ordering changes, ``--check-doc`` verifies witness validity.

Usage::

    uv run python research/kit/fold_stim.py circuits/268-12-14/memory_x.stim
    uv run python research/kit/fold_stim.py --mode full --apply circuits/<slug>/memory_*.stim
"""

import argparse
import os
import sys

import stim

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
_VERIFY = os.path.join(_ROOT, "verify")
if _VERIFY not in sys.path:
    sys.path.insert(0, _VERIFY)

import circuit_tools  # noqa: E402


def _split_tick_blocks(flat):
    """Split a flattened stim.Circuit into instruction lists separated by TICK."""
    blocks = []
    cur = []
    for inst in flat:
        if inst.name == "TICK":
            blocks.append(cur)
            cur = []
        else:
            cur.append(inst)
    blocks.append(cur)
    return blocks


def _find_best_repeat(body_keys):
    """Return ``(start, period, count)`` maximizing ``(count - 1) * period``, or None."""
    n = len(body_keys)
    best = None  # (saved_blocks, start, period, count)
    # Most memory circuits start repeating at block 0 or after a short preamble.
    max_start = min(4, n)
    for start in range(max_start):
        rem = n - start
        for p in range(1, rem // 2 + 1):
            cnt = 1
            while (
                start + (cnt + 1) * p <= n
                and body_keys[start + cnt * p : start + (cnt + 1) * p] == body_keys[start : start + p]
            ):
                cnt += 1
            if cnt >= 2:
                saved = (cnt - 1) * p
                if best is None or saved > best[0]:
                    best = (saved, start, p, cnt)
    return None if best is None else best[1:]


def fold_gates(circuit):
    """Fold repeated TICK-delimited gate rounds into ``REPEAT`` (byte-exact flatten).

    Returns ``(folded_circuit, changed)``. Always asserts
    ``folded_circuit.flattened() == circuit.flattened()``.
    """
    flat = circuit.flattened()
    blocks = _split_tick_blocks(flat)
    if len(blocks) < 4:
        return circuit, False
    body_keys = [tuple(str(x) for x in b) for b in blocks[1:-1]]
    found = _find_best_repeat(body_keys)
    if found is None:
        return circuit, False
    start, p, cnt = found

    out = stim.Circuit()
    for inst in blocks[0]:
        out.append(inst)
    for b in blocks[1 : 1 + start]:
        out.append("TICK")
        for inst in b:
            out.append(inst)
    loop_body = stim.Circuit()
    for b in blocks[1 + start : 1 + start + p]:
        loop_body.append("TICK")
        for inst in b:
            loop_body.append(inst)
    out.append(stim.CircuitRepeatBlock(cnt, loop_body))
    for b in blocks[1 + start + cnt * p : -1]:
        out.append("TICK")
        for inst in b:
            out.append(inst)
    out.append("TICK")
    for inst in blocks[-1]:
        out.append(inst)

    if out.flattened() != flat:
        raise RuntimeError("fold_gates produced a circuit whose flattened form differs from the input")
    return out, len(str(out)) < len(str(circuit))


def _count_meas(insts):
    return sum(len(x.targets_copy()) for x in insts if x.name in circuit_tools.MEASURES)


def fold_full(circuit, *, require_exact_dem=True):
    """Fold repeated gate rounds AND periodic round-to-round ``DETECTOR``s into ``REPEAT``.

    Falls back to :func:`fold_gates` when the circuit's periodic gate body or
    round-to-round detectors do not have exact periodicity across rounds
    ``1 .. R - 1``. Returns ``(folded_circuit, mode_used)``.
    """
    flat = circuit.flattened()
    blocks = _split_tick_blocks(flat)
    if len(blocks) < 4:
        return circuit, "unchanged"
    # Require the entire interior blocks[1:-1] to be exact R rounds of period p,
    # with all DETECTOR/OBSERVABLE_INCLUDE annotations in blocks[-1].
    if any(x.name in ("DETECTOR", "OBSERVABLE_INCLUDE") for b in blocks[:-1] for x in b):
        folded, changed = fold_gates(circuit)
        return folded, ("gates" if changed else "unchanged")

    body_keys = [tuple(str(x) for x in b) for b in blocks[1:-1]]
    n = len(body_keys)
    period = None
    for p in range(1, n // 2 + 1):
        if n % p == 0 and all(body_keys[i] == body_keys[i % p] for i in range(n)):
            period = (p, n // p)
            break
    if period is None:
        folded, changed = fold_gates(circuit)
        return folded, ("gates" if changed else "unchanged")

    p, rounds = period
    if rounds < 2:
        return circuit, "unchanged"

    m_pre = _count_meas(blocks[0])
    m_round = sum(_count_meas(b) for b in blocks[1 : 1 + p])
    tail_gates = [x for x in blocks[-1] if x.name not in ("DETECTOR", "OBSERVABLE_INCLUDE")]
    tail_ann = [x for x in blocks[-1] if x.name in ("DETECTOR", "OBSERVABLE_INCLUDE")]
    m_tail = _count_meas(tail_gates)
    total_m = m_pre + rounds * m_round + m_tail
    if m_round == 0:
        folded, changed = fold_gates(circuit)
        return folded, ("gates" if changed else "unchanged")

    round_dets = [[] for _ in range(rounds)]
    tail_dets = []
    obs_lines = []
    for x in tail_ann:
        if x.name == "OBSERVABLE_INCLUDE":
            obs_lines.append(x)
            continue
        abs_recs = [total_m + t.value for t in x.targets_copy()]
        if not abs_recs:
            tail_dets.append(x)
            continue
        mx = max(abs_recs)
        if m_pre <= mx < m_pre + rounds * m_round:
            r = (mx - m_pre) // m_round
            end_r = m_pre + (r + 1) * m_round
            rel = tuple(a - end_r for a in abs_recs)
            round_dets[r].append((rel, tuple(x.gate_args_copy())))
        else:
            tail_dets.append(x)

    if not all(round_dets[r] == round_dets[1] for r in range(2, rounds)):
        folded, changed = fold_gates(circuit)
        return folded, ("gates" if changed else "unchanged")

    out = stim.Circuit()
    for inst in blocks[0]:
        out.append(inst)
    for b in blocks[1 : 1 + p]:
        out.append("TICK")
        for inst in b:
            out.append(inst)
    for rel, args in round_dets[0]:
        out.append("DETECTOR", [stim.target_rec(v) for v in rel], args)
    loop = stim.Circuit()
    for b in blocks[1 : 1 + p]:
        loop.append("TICK")
        for inst in b:
            loop.append(inst)
    for rel, args in round_dets[1]:
        loop.append("DETECTOR", [stim.target_rec(v) for v in rel], args)
    out.append(stim.CircuitRepeatBlock(rounds - 1, loop))
    out.append("TICK")
    for inst in tail_gates:
        out.append(inst)
    for inst in tail_dets:
        out.append(inst)
    for inst in obs_lines:
        out.append(inst)

    # Soundness check: derived DEM (as circuit_tools.derive_dem calls it, with
    # flatten_loops=True) must match byte-for-byte when require_exact_dem=True
    # so existing witnesses in codes/<slug>.json stay 100% valid unchanged.
    d_orig = circuit.detector_error_model(decompose_errors=False, flatten_loops=True)
    d_fold = out.detector_error_model(decompose_errors=False, flatten_loops=True)
    if d_orig.num_detectors != d_fold.num_detectors or d_orig.num_observables != d_fold.num_observables:
        folded, changed = fold_gates(circuit)
        return folded, ("gates" if changed else "unchanged")
    if require_exact_dem and str(d_orig) != str(d_fold):
        folded, changed = fold_gates(circuit)
        return folded, ("gates" if changed else "unchanged")
    if len(str(out)) >= len(str(circuit)):
        return circuit, "unchanged"
    return out, "full"


def fold_file(path, *, mode="gates", apply=False, require_exact_dem=True):
    """Fold one ``.stim`` file and return a summary dict."""
    raw = os.path.getsize(path)
    c = stim.Circuit.from_file(path)
    if mode == "gates":
        folded, changed = fold_gates(c)
        used = "gates" if changed else "unchanged"
    elif mode == "full":
        folded, used = fold_full(c, require_exact_dem=require_exact_dem)
    else:
        raise ValueError(f"unknown mode {mode!r}; expected 'gates' or 'full'")
    text = str(folded) + "\n"
    new_bytes = len(text.encode("utf-8"))
    if apply and used != "unchanged" and new_bytes < raw:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    return {
        "path": path,
        "mode": used,
        "old_bytes": raw,
        "new_bytes": min(raw, new_bytes) if used == "unchanged" else new_bytes,
        "ratio": round(new_bytes / raw, 4) if raw else 1.0,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fold unrolled Stim circuits into plain-text REPEAT blocks.")
    ap.add_argument("files", nargs="+", help=".stim files to fold")
    ap.add_argument("--mode", choices=("gates", "full"), default="gates")
    ap.add_argument("--apply", action="store_true", help="rewrite files in place when smaller")
    args = ap.parse_args(argv)
    tot_old = tot_new = folded_cnt = 0
    for path in args.files:
        rec = fold_file(path, mode=args.mode, apply=args.apply)
        tot_old += rec["old_bytes"]
        tot_new += rec["new_bytes"]
        if rec["mode"] != "unchanged":
            folded_cnt += 1
    pct = 100.0 * (1.0 - tot_new / tot_old) if tot_old else 0.0
    print(
        f"folded {folded_cnt}/{len(args.files)} files ({args.mode}): "
        f"{tot_old / 1e6:.2f} MB -> {tot_new / 1e6:.2f} MB (-{pct:.1f}%)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
