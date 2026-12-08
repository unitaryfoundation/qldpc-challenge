"""Lossless plain-text Stim circuit folder (byte-exact ``REPEAT`` blocks).

Reduces the working-tree size of unrolled memory circuits under ``circuits/``
while keeping every file 100% plain UTF-8 Stim syntax and diff-auditable (no
binary compression).

Folds repeated extraction-round ``TICK`` blocks into a native Stim ``REPEAT``
block while leaving ``DETECTOR`` and ``OBSERVABLE_INCLUDE`` annotations
untouched. Always verifies ``folded.flattened() == original.flattened()``
instruction-for-instruction, so ``verify/circuit_verify.py`` (including the
canonical noise recipe check), derived DEMs, detector indices, error mechanism
indices, and committed witnesses in ``codes/<slug>.json`` are completely
unchanged.

Note: moving ``DETECTOR`` instructions into ``REPEAT`` loops is deliberately
not offered because ``verify/circuit_verify.py`` checks the flattened circuit
against the canonical noise recipe instruction-by-instruction and rejects
reordered detectors even when the derived DEM matches.

Usage::

    uv run python research/kit/fold_stim.py circuits/72-12-6/memory_x.stim
    uv run python research/kit/fold_stim.py --apply circuits/<slug>/memory_*.stim
"""

import argparse
import sys
import zlib

import stim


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


def fold_file(path, *, apply=False):
    """Fold one ``.stim`` file with :func:`fold_gates` and return a summary dict."""
    with open(path, "rb") as f:
        raw_bytes = f.read()
    raw = len(raw_bytes)
    raw_z = len(zlib.compress(raw_bytes, level=6))
    c = stim.Circuit(raw_bytes.decode("utf-8"))
    folded, changed = fold_gates(c)
    text = str(folded) + "\n"
    out_bytes = text.encode("utf-8")
    new_len = len(out_bytes)
    will_shrink = changed and new_len < raw
    used = "gates" if will_shrink else "unchanged"
    if apply and will_shrink:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    final_bytes = out_bytes if will_shrink else raw_bytes
    final_len = len(final_bytes)
    final_z = len(zlib.compress(final_bytes, level=6))
    return {
        "path": path,
        "mode": used,
        "old_bytes": raw,
        "new_bytes": final_len,
        "old_zlib_bytes": raw_z,
        "new_zlib_bytes": final_z,
        "ratio": round(final_len / raw, 4) if raw else 1.0,
        "zlib_ratio": round(final_z / raw_z, 4) if raw_z else 1.0,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fold unrolled Stim circuits into plain-text REPEAT blocks.")
    ap.add_argument("files", nargs="+", help=".stim files to fold")
    ap.add_argument("--apply", action="store_true", help="rewrite files in place when smaller")
    args = ap.parse_args(argv)
    tot_old = tot_new = tot_old_z = tot_new_z = folded_cnt = 0
    for path in args.files:
        rec = fold_file(path, apply=args.apply)
        tot_old += rec["old_bytes"]
        tot_new += rec["new_bytes"]
        tot_old_z += rec["old_zlib_bytes"]
        tot_new_z += rec["new_zlib_bytes"]
        if rec["mode"] != "unchanged":
            folded_cnt += 1
    pct = 100.0 * (1.0 - tot_new / tot_old) if tot_old else 0.0
    z_pct = 100.0 * (1.0 - tot_new_z / tot_old_z) if tot_old_z else 0.0
    print(
        f"folded {folded_cnt}/{len(args.files)} files: "
        f"raw {tot_old / 1e6:.2f} MB -> {tot_new / 1e6:.2f} MB (-{pct:.1f}%), "
        f"zlib-6 {tot_old_z / 1e6:.2f} MB -> {tot_new_z / 1e6:.2f} MB (-{z_pct:.1f}%)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
