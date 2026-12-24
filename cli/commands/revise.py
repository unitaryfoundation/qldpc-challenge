"""``qldpc revise``: refile an entry at the distance a lighter logical shows.

The filing half of a distance correction, from a witness in hand: the one CI
printed when it refuted the claim, or one from any search. It checks the
witness against the entry's own matrices, then moves the entry, its note, its
partial certificate, its circuits and its reproduction manifest to the new
slug. ``research/revision_harvest.py`` does the same from a search it runs
itself, and the naming, the note fold and the serialization are its functions.

It searches nothing, so the new distance is an upper bound like the old one.
It writes files and never runs git or gh.
"""

import ast
import copy
import datetime
import hashlib
import json
import os
import re

import numpy as np

from . import common

_HANDLE = re.compile(r"^@?[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")


def parse_witness(text):
    """Return the witness in ``text``: a sorted qubit list, or {"X": [...], "Z": [...]} for a Pauli operator.

    ``1,2,3``, ``[1, 2, 3]`` and the ``{'X': [...], 'Z': [...]}`` that the gate
    prints are read; ``@FILE`` reads any of them from a file.
    """
    if text.startswith("@"):
        with open(text[1:], encoding="utf-8") as fh:
            text = fh.read()
    text = text.strip()
    try:
        value = ast.literal_eval(text if text[:1] in "[{(" else f"[{text}]")
    except (SyntaxError, ValueError) as e:
        raise SystemExit(f"--witness is neither a qubit list nor an X/Z pair: {e}") from e

    def qubits(v):
        if not isinstance(v, (list, tuple)) or not all(type(q) is int and q >= 0 for q in v) or len(set(v)) != len(v):
            raise SystemExit("--witness must list distinct qubit indices, 0-based")
        return sorted(v)

    if isinstance(value, dict):
        if set(value) != {"X", "Z"}:
            raise SystemExit('a Pauli witness has exactly the keys "X" and "Z"')
        return {side: qubits(value[side]) for side in ("X", "Z")}
    return qubits(value)


def logical_sides(doc, witness):
    """Return {side: weight} for the sides of ``doc`` on which ``witness`` is a nontrivial logical."""
    import gf2
    import qldpc_verify as Q

    n = doc["n"]
    support = [q for part in witness.values() for q in part] if isinstance(witness, dict) else witness
    if not support or max(support) >= n:
        raise SystemExit(f"--witness must name qubits 0 to {n - 1}")
    if doc.get("code_type", "CSS") == "stabilizer":
        if not isinstance(witness, dict):
            raise SystemExit('a stabilizer code needs a Pauli witness: {"X": [...], "Z": [...]}')
        A, B = Q.stabilizer_matrices(doc)
        x, z = Q.witness_pauli(witness, n)
        if Q.symplectic_commutes(x, z, A, B) and not gf2.in_rowspace(np.concatenate([x, z]), np.hstack([A, B])):
            return {"P": Q.pauli_weight(x, z)}
        return {}
    if isinstance(witness, dict):
        raise SystemExit("a CSS code takes a qubit list; an operator with both X and Z parts is not one side's logical")
    v = np.zeros(n, dtype=np.int8)
    v[witness] = 1
    H = {side: Q._matrix(doc["checks"][side], n) for side in ("X", "Z")}
    return {
        side: len(witness)
        for side, other in (("X", "Z"), ("Z", "X"))
        if gf2.commutes(v, H[other]) and not gf2.in_rowspace(v, H[side])
    }


def certificate_conflict(cert, side, weight):
    """Name the proof in ``cert`` that a logical of this weight on this side would contradict, or None."""
    block = (cert.get("sides") or {}).get(side) or {}
    proved = block.get("value") if block.get("exact") or cert.get("d_exact") else block.get("proved_min")
    proved = proved if proved is not None else cert.get("d_lower")
    return f"it proves {side} >= {proved}" if proved is not None and weight < proved else None


def revised_document(doc, side, witness, weight, *, handle, date, tool, samples):
    """Return ``doc`` with one side lowered: the only edit verify/check_authorship.py lets a non-author make."""
    import revision_harvest as harvest

    new = copy.deepcopy(doc)
    claim = new["distance"]
    old = claim[side]["value"]
    claim[side] = {"value": weight, "confidence": "upper_bound", "witness": witness}
    if samples is not None:  # the schema has no credit without a sample count, and one is not made up here
        credit = {"found_by": [handle], "date": date, "found_at_samples": samples}
        claim[side]["witness_provenance"] = {**credit, **({"tool": tool} if tool else {})}
    claim["d"] = min(claim[s]["value"] for s in ("X", "Z", "P") if s in claim)
    new["name"] = harvest.rename_params(new.get("name"), doc["n"], doc["k"], claim["d"])
    if str(new.get("schema_version", "0.1")) < "0.2":
        new["schema_version"] = "0.2"
    notes = new.setdefault("provenance", {}).get("notes") or ""
    sentence = f"Distance revision {date} (witness by {handle}): {side} side {old} -> {weight}"
    new["provenance"]["notes"] = f"{notes}{' ' if notes else ''}{sentence}{f', {tool}' if tool else ''}."
    return new


def note_header(doc, new, slug, side, weight, *, handle, date, tool):
    """Return the revision record that goes on top of the entry's previous note."""
    n, k, d_old, d_new = doc["n"], doc["k"], doc["distance"]["d"], new["distance"]["d"]
    old = doc["distance"][side]["value"]
    figure = f"kd^2/n goes from {k * d_old**2 / n:.2f} to {k * d_new**2 / n:.2f}."
    return "\n".join(
        [
            f"# [[{n},{k},{d_new}]]: distance revision"
            + (f" of [[{n},{k},{d_old}]]" if d_new < d_old else f", {side} side {old} -> {weight}"),
            "",
            f"## Revision {date}",
            "",
            f"{handle} exhibited a nontrivial logical of weight {weight} on the {side} side, below the claimed {old}"
            + (f" ({tool})" if tool else "")
            + f". It is stored in `codes/{slug}.json` and checks against its matrices: zero syndrome, and outside "
            "the span of the stabilizers.",
            "",
            f"The claim is now d <= {d_new}, an upper bound. "
            + (figure if d_new < d_old else "d itself is unchanged.")
            + " Figures below that rest on the earlier value are superseded.",
            "",
            "",
        ]
    )


def standing(root, old_path, new, slug):
    """Return (holders, advances the circuit tier) for the revised entry against the rest of the checkout's board."""
    import check_frontier as frontier

    row = frontier.row_of(new, slug)
    found = frontier.judge([row], frontier.board_rows(root, {old_path}, [row]))
    if not found:
        return [], False
    _row, holders, advances = found[0]
    return [frontier.describe(h) + (" (tie)" if frontier.is_tie(h, row) else "") for h in holders], advances


def _companions(root, old, new):
    """Return [(old path, new path)] of the entry's files other than its code and note, relative to ``root``."""
    pairs = [
        (f"{d}/{old}{ext}", f"{d}/{new}{ext}") for d, ext in (("certs", ".json"), ("circuits", ""), ("repro", ".json"))
    ]
    return [(a, b) for a, b in pairs if os.path.exists(os.path.join(root, a))]


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _dump_like(text, value):
    """Serialize ``value`` with the indent, key order and escaping of ``text``, so the diff is the edit alone."""
    m = re.match(r"\{\n( +)", text)
    out = json.dumps(value, indent=len(m.group(1)) if m else None, ensure_ascii=text.isascii())
    return out + ("\n" if text.endswith("\n") else "")


def cmd_revise(args):
    """Check the witness, then refile the entry at the distance it shows."""
    import qldpc_verify as Q
    import revision_harvest as harvest

    root = os.path.abspath(args.root or common._ROOT)
    old = re.sub(r"\.json$", "", os.path.basename(args.entry))
    old_path = f"codes/{old}.json"
    if not harvest.SLUG.match(old) or not os.path.isfile(os.path.join(root, old_path)):
        raise SystemExit(f"{old_path} is not in {root}; `revise` corrects an entry of this checkout")
    if not _HANDLE.match(args.handle):
        raise SystemExit("--handle is your GitHub handle: the pull request's author must be credited with the witness")
    handle = "@" + args.handle.lstrip("@")
    code_text = _read(os.path.join(root, old_path))
    doc = json.loads(code_text)
    witness = parse_witness(args.witness)

    sides = logical_sides(doc, witness)
    if args.side:
        sides = {s: w for s, w in sides.items() if s == args.side}
    if not sides:
        raise SystemExit(
            f"the witness is not a nontrivial logical of {old_path}"
            + (f" on side {args.side}" if args.side else "")
            + ": it has a nonzero syndrome or is a product of stabilizers"
        )
    lighter = {s: w for s, w in sides.items() if w < doc["distance"][s]["value"]}
    if not lighter:
        claims = ", ".join(f"{s} <= {doc['distance'][s]['value']}" for s in sides)
        raise SystemExit(f"weight {max(sides.values())} is not below the claim ({claims}); there is nothing to revise")
    side = min(lighter, key=lambda s: (lighter[s] - doc["distance"][s]["value"], s))
    weight = lighter[side]

    cert_text = None
    if os.path.isfile(os.path.join(root, f"certs/{old}.json")):
        cert_text = _read(os.path.join(root, f"certs/{old}.json"))
        conflict = certificate_conflict(json.loads(cert_text), side, weight)
        if conflict:
            raise SystemExit(
                f"certs/{old}.json contradicts this witness: {conflict}, and the witness has weight {weight}. "
                "The certificate is wrong. Report it to a maintainer; nothing was written."
            )

    date = args.date or datetime.date.today().isoformat()
    new = revised_document(doc, side, witness, weight, handle=handle, date=date, tool=args.tool, samples=args.samples)
    slug = harvest.revision_slug(os.path.join(root, "codes"), old, doc["n"], doc["k"], new["distance"]["d"])
    report = Q.verify(new, refute=False)
    failed = [f"{c['check']}: {c['detail']}" for c in report["checks"] if not c["ok"]]
    if failed:
        raise SystemExit("the revised entry fails the verifier; nothing was written:\n  " + "\n  ".join(failed))
    holders, advances = standing(root, old_path, new, slug)

    moves = _companions(root, old, slug) if slug != old else []
    taken = [b for _a, b in moves if os.path.exists(os.path.join(root, b))]
    if taken:
        raise SystemExit(f"already present: {', '.join(taken)}; nothing was written")

    res = common._result(args)
    res.update(
        ok=True,
        old_slug=old,
        slug=slug,
        side=side,
        d_old=doc["distance"]["d"],
        d=new["distance"]["d"],
        held_by=holders,
        advances_circuit_tier=advances,
        written=not args.dry_run,
    )
    print(
        f"witness checked: a nontrivial {side} logical of weight {weight} (claim was {doc['distance'][side]['value']})"
    )
    print(f"{old} -> {slug}: d {doc['distance']['d']} -> {new['distance']['d']}")
    if holders and not advances:
        print("at this distance the entry no longer advances the board; it is held by:")
        for h in holders[:5]:
            print(f"  {h}")
        print("a new submission should be closed; an entry already on the board is still corrected")
    else:
        print("at this distance no entry of its track cell holds its point, so it still advances the board")
    if args.dry_run:
        print("dry run: nothing written")
        return 0

    header = note_header(doc, new, slug, side, weight, handle=handle, date=date, tool=args.tool)
    written = [os.path.relpath(p, root) for p in harvest.apply_revision(root, old, slug, new, header)]
    for a, b in moves:
        os.rename(os.path.join(root, a), os.path.join(root, b))
        written.append(b)
    if cert_text is not None:
        cert = json.loads(cert_text)
        cert["d"] = new["distance"]["d"]
        if cert.get("name"):
            cert["name"] = harvest.rename_params(cert["name"], doc["n"], doc["k"], cert["d"])
        if side in cert.get("sides", {}):
            cert["sides"][side]["value"] = weight
        _write(root, f"certs/{slug}.json", _dump_like(cert_text, cert))
        written += [] if slug != old else [f"certs/{slug}.json"]
    manifest_path = f"repro/{slug}.json"
    if os.path.isfile(os.path.join(root, manifest_path)):
        text = _read(os.path.join(root, manifest_path))
        manifest = json.loads(text)
        manifest["slug"] = slug
        if manifest.get("artifact_sha256") == hashlib.sha256(code_text.encode("utf-8")).hexdigest():
            code = _read(os.path.join(root, f"codes/{slug}.json"))
            manifest["artifact_sha256"] = hashlib.sha256(code.encode("utf-8")).hexdigest()
        _write(root, manifest_path, _dump_like(text, manifest))
        written += [] if slug != old else [manifest_path]
    res["files"] = written
    print("wrote " + ", ".join(written))
    construction = (new.get("provenance") or {}).get("construction") or ""
    if slug != old and _names_other_distance(construction, new):
        print("provenance.construction still names other parameters; only a listed author may edit that field")
    if args.samples is None:
        print(
            "no witness_provenance was written: pass --samples to record the search. Correcting another author's "
            "entry requires it (verify/check_authorship.py)"
        )
    print("next: search below the new claim before pushing, since one lighter logical rarely is the lightest:")
    print("  ./qldpc preflight --gate")
    print("then stage the moves with `git add -A codes notes certs circuits repro`, commit, and push")
    return 0


def _names_other_distance(text, doc):
    """Report whether ``text`` gives this code's n and k with a distance that is not its own."""
    import revision_harvest as harvest

    own = (doc["n"], doc["k"])
    found = [tuple(map(int, m.groups())) for m in harvest.PARAMS.finditer(text)]
    return any((n, k) == own and d != doc["distance"]["d"] for n, k, d in found)


def _write(root, rel, text):
    with open(os.path.join(root, rel), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
