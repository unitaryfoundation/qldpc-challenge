"""Read-only advice from the board and the log: targets, brief, recent, screened, negatives, curve."""

import datetime
import glob
import json
import math
import os
import re
import subprocess
import sys
import time

import board_index
import coordination
import frontier_history
from campaign import curve_from_summary, write_curve

from build import LOCALITY_LABEL, WEIGHT_LABEL, cells, pareto

from . import common


def _history_is_shallow(root):
    """Return True when the clone's history is truncated, so a replay would misdate it."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--is-shallow-repository"], cwd=root, capture_output=True, text=True, check=False
        )
    except OSError:
        return True
    return out.returncode != 0 or out.stdout.strip() != "false"


def _history_is_partial(root):
    """Return True when the clone lacks the blobs of codes/ history (a blobless promisor clone).

    A `--filter=blob:none` clone, which is what the hosted CI checks out,
    fetches each missing blob from the remote on first read. The staleness
    replay reads one blob per landing of codes/, 4,580 of them, through one
    `git cat-file --batch`, so there it is one round trip per landing: 1,243 s
    on the runner for what a full clone replays in 5 s (issue #7801). A
    promisor clone whose codes/ history has been backfilled (``git backfill
    --sparse`` with ``/codes/`` as the sparse pattern, which is what the
    self-tests job does) has the blobs and replays at full speed, so the
    answer is read from the objects, not from the clone's configuration.
    """
    try:
        cfg = subprocess.run(
            ["git", "config", "--get-regexp", r"^remote\..*\.promisor$"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        if cfg.returncode != 0 or "true" not in cfg.stdout.lower():
            return False
        missing = subprocess.run(
            ["git", "rev-list", "--objects", "--missing=print", "--first-parent", "HEAD", "--", "codes/"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return True
    return missing.returncode != 0 or any(line.startswith("?") for line in missing.stdout.splitlines())


def _cell_staleness(entries, today=None):
    """Return ``({(L, W): {"frontier", "record"}}, landings)``, or ``(None, 0)``.

    When each cell last moved, from the first-parent replay of ``codes/`` that
    ``research/audits/frontier_history.py`` already does, with each entry's
    cells read from the board as loaded here (issue #4238). ``frontier`` is
    the last landing that changed the cell's nondominated set and ``record``
    the last that changed its best kd^2/n; each carries ``days`` since and
    ``landings_ago``, the number of board landings since, because a busy
    fortnight moves every cell's day count at once and the landing count is
    the one that says whether a cell is being worked. A shallow clone cannot
    be replayed, so the answer there is None rather than a wrong date; a
    partial (blobless) clone could, one remote fetch per landing, so the
    answer there is None rather than twenty minutes.
    """
    if _history_is_shallow(common._ROOT):
        print("  history is shallow (a truncated clone); cell staleness not computed", file=sys.stderr)
        return None, 0
    if _history_is_partial(common._ROOT):
        print(
            "  history is partial (a blobless clone would fetch each landing of codes/ one at a time); "
            "cell staleness not computed. `git backfill --sparse` with /codes/ in .git/info/sparse-checkout "
            "fetches them in bulk",
            file=sys.stderr,
        )
        return None, 0
    classes = {
        f"codes/{e['slug']}.json": (e["locality_class"], e["weight_class"], e.get("w"), e.get("code_type", "CSS"))
        for e in entries
        if e.get("slug")
    }
    print("  replaying codes/ history for cell staleness...", file=sys.stderr)
    t0 = time.time()
    moves, landed = frontier_history.cell_moves(common._ROOT, classes)
    print(f"  replayed {common._plural(landed, 'landing')} in {time.time() - t0:.1f}s", file=sys.stderr)
    today = today or datetime.date.today()
    for cell in moves.values():
        for move in cell.values():
            if move:
                move["days"] = (today - datetime.date.fromisoformat(move["date"])).days
                move["landings_ago"] = landed - move["landing"]
    return moves, landed


def _staleness_lines(cell):
    """Two lines per cell: when its frontier and its record last moved, or that neither did."""
    if not cell or not (cell.get("frontier") or cell.get("record")):
        return [
            "never moved on record (no landing in codes/ history changed this "
            "cell; entries no longer on the board are not classified)"
        ]

    def when(move):
        return (
            f"{move['date']} ({common._plural(move['days'], 'day')} ago, "
            f"{common._plural(move['landings_ago'], 'landing')} ago): {move['what']} "
            f"{move['kind']}"
        )

    lines = []
    f, r = cell.get("frontier"), cell.get("record")
    lines.append("frontier last moved " + when(f) if f else "frontier never moved on record")
    lines.append(
        "record kd2/n last moved " + when(r) + (f" to {r['kd2_over_n']}" if r and "kd2_over_n" in r else "")
        if r
        else "record kd2/n never moved on record"
    )
    return lines


def _load_board_summary(quiet=False):
    """Load the board from the entries' metadata, for read-only triage (issue #9072).

    ``research/kit/board_index.py`` reads n, k, d, w, the classes and the family
    from each ``codes/*.json`` with no structural pass, cached per file by its
    sha256, so a cold machine answers in seconds instead of minutes. It
    verifies nothing, so only commands that print a table read it (``targets``
    by default, ``targets --verified`` for the site's own verified load);
    nothing that gates or labels novelty does. Returns [] when the summary
    cannot be built.
    """
    t0 = time.time()
    stats = {}
    try:
        rows = board_index.load(os.path.join(common._ROOT, "codes"), os.path.join(common._ROOT, "certs"), stats=stats)
    except Exception as e:  # noqa: BLE001 - a triage table falls back to nothing, not a traceback
        print(f"  note: could not read the board summary ({e})", file=sys.stderr)
        return []
    if not quiet:
        print(
            f"  read {common._plural(len(rows), 'entry', 'entries')} from their metadata in {time.time() - t0:.1f}s "
            f"({stats.get('computed', 0)} summarized, the rest cached; not verified, "
            "--verified runs the structural pass)",
            file=sys.stderr,
        )
    return rows


def cmd_targets(args):
    """Print per-cell occupancy and frontier, so a newcomer can see what to aim at.

    Reuses the site's own cells() and pareto(), the pair that decides records on
    the published board, so these are the board's numbers rather than a second
    opinion about them.

    Claims are the one thing here that is not a fact about the board. They are
    notes from concurrent sessions about where they are aiming, they expire, and
    nothing enforces them -- see coordination.claim. They are handled before the
    board is loaded so that taking or dropping one costs nothing, and so an empty
    cell can be claimed, which is the case worth claiming. The cell name is the
    one thing validated on that path, against the axis labels, which are module
    constants -- see _claim_cell.
    """
    res = common._result(args)
    if args.claim or args.release:
        return _claim_action(args)
    if args.prune:
        gone = coordination.prune_claims()
        res["pruned"] = gone
        print(f"pruned {gone} expired claim(s)")
        return 0

    entries = common._load_board_entries() if getattr(args, "verified", False) else _load_board_summary()
    if not entries:
        raise SystemExit("could not load the board; run this from a checkout")

    by_cell = {}
    for e in entries:
        for cell in cells(e):
            by_cell.setdefault(cell, []).append(e)

    def matches(L, W):
        return common._cell_matches(args.cell, L, W)

    def eff(e):
        return e["k"] * e["d"] ** 2 / e["n"]

    claims = coordination.live_claims()
    by_cell_name = {c["cell"]: c for c in claims}
    res["claims"] = claims

    rows = [(c, v) for c, v in sorted(by_cell.items()) if matches(*c)]
    if not rows:
        raise SystemExit(
            f"no cell matched {args.cell!r}. A cell is named weight/locality, e.g. "
            f"weight-6/local-2d-bilayer. Weight classes: "
            f"{sorted({c[1] for c in by_cell})}; locality classes: "
            f"{sorted({c[0] for c in by_cell})}"
        )

    stale = None
    if getattr(args, "staleness", True) or getattr(args, "stale", False):
        stale, landed = _cell_staleness(entries)
        if stale is not None:
            res["staleness"] = {f"{W}/{L}": stale[(L, W)] for (L, W) in by_cell if (L, W) in stale}
            res["landings"] = landed
            if getattr(args, "stale", False):
                # stalest first by the record, then the frontier: a cell with no
                # dated move on record sorts before any dated one
                def age(cv):
                    moves = stale.get(cv[0]) or {}
                    return (
                        (moves.get("record") or {}).get("date", ""),
                        (moves.get("frontier") or {}).get("date", ""),
                        cv[0],
                    )

                rows.sort(key=age)

    res["cells"] = []
    for (L, W), peers in rows:
        front = [peers[i] for i in sorted(pareto(peers))]
        res["cells"].append(
            {
                "cell": f"{W}/{L}",  # the --cell key, as brief and claim take it
                "weight_class": W,
                "locality_class": L,
                "codes": len(peers),
                "nondominated": len(front),
                "best_kd2_over_n": round(max(eff(e) for e in peers), 3),
            }
        )
        print(f"\n{LOCALITY_LABEL.get(L, L)} / {WEIGHT_LABEL.get(W, W)}")
        print(
            f"  {len(peers)} codes, {len(front)} nondominated, best kd2/n {max(eff(e) for e in peers):.2f}"
            f"; --cell {W}/{L}"
        )
        if stale is not None:
            for line in _staleness_lines(stale.get((L, W))):
                print(f"  {line}")
        held = by_cell_name.get(f"{W}/{L}")
        if held:
            who = held["session_id"]
            if held.get("campaign"):
                who += f" ({held['campaign']})"
            print(f"  claimed by {who}, expires {held['expires_at']} -- advisory, not enforced")
        if getattr(args, "compact", False):
            best = max(front, key=eff)
            print(f"  best [[{best['n']},{best['k']},{best['d']}]] w={best['w']} kd2/n={eff(best):.2f}")
            continue
        if args.n:
            near = [e for e in front if e["n"] <= args.n]
            if not near:
                print(f"  nothing at n <= {args.n}: any verified code here lands on the frontier")
            else:
                print(f"  at n <= {args.n}, {len(near)} frontier entries:")
                for e in sorted(near, key=eff, reverse=True)[: args.top]:
                    print(f"    [[{e['n']},{e['k']},{e['d']}]] w={e['w']} kd2/n={eff(e):.2f}")
                continue
        for e in sorted(front, key=eff, reverse=True)[: args.top]:
            print(f"    [[{e['n']},{e['k']},{e['d']}]] w={e['w']} kd2/n={eff(e):.2f}")
        if len(front) > args.top:
            print(f"    ... {len(front) - args.top} more nondominated")

    print(
        f"\n{len(entries)} codes across {len(by_cell)} populated cells. "
        f"A code counts in every cell it qualifies for (the classes nest), "
        f"so these counts overlap by design."
    )
    print(
        "Nondominated means no other code in the cell beats it on all of "
        "n, k, d and check weight at once. That is the whole bar for a "
        "submission: a nondominated code extends the frontier whether or not "
        "it beats any particular entry, so there is no single rank to top."
    )
    if claims:
        print(
            f"\n{common._plural(len(claims), 'live claim')}, advisory and expiring "
            f"(nothing enforces them; see `qldpc targets --help`):"
        )
        for c in claims:
            what = f"  {c['cell']}: {c['session_id']}"
            if c.get("campaign"):
                what += f" ({c['campaign']})"
            print(f"{what}, expires {c['expires_at']}")
    return 0


def _recent_code_rows(days, family):
    """Find codes added to codes/ in the last `days` days.

    Keeps the rows whose slug, family, or name mentions `family`.
    """
    r = subprocess.run(
        [
            "git",
            "log",
            "--diff-filter=A",
            f"--since={days} days ago",
            "--name-only",
            "--pretty=format:%as",
            "--",
            "codes/",
        ],
        cwd=common._ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    rows, date = [], ""
    for raw in r.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        if len(line) == 10 and line[4] == line[7] == "-":
            date = line
            continue
        if not line.endswith(".json"):
            continue
        slug = os.path.splitext(os.path.basename(line))[0]
        fam = name = ""
        try:
            with open(os.path.join(common._ROOT, line), encoding="utf-8") as fh:
                doc = json.load(fh)
            fam, name = doc.get("family") or "", doc.get("name") or ""
        except (OSError, ValueError):
            pass
        if family and family.lower() not in f"{slug} {fam} {name}".lower():
            continue
        rows.append({"date": date, "slug": slug, "family": fam, "name": name})
    return rows


def cmd_brief(args):
    """Take one bounded snapshot before a search.

    The cell's frontier and best efficiency, what was screened there, what
    landed for the family, and the fieldnotes that touch it (#2955, item 4).
    Composes targets, screened, recent.
    """
    res = common._result(args)
    entries = common._load_board_entries()
    if not entries:
        raise SystemExit("could not load the board; run this from a checkout")
    by_cell = {}
    for e in entries:
        for cell in cells(e):
            by_cell.setdefault(cell, []).append(e)

    def matches(L, W):
        return common._cell_matches(args.cell, L, W)

    def eff(e):
        return e["k"] * e["d"] ** 2 / e["n"]

    picked = [(c, v) for c, v in sorted(by_cell.items()) if matches(*c)]
    if not picked:
        raise SystemExit(
            f"no cell matched {args.cell!r}. Weight classes: "
            f"{sorted({c[1] for c in by_cell})}; locality classes: "
            f"{sorted({c[0] for c in by_cell})}"
        )
    fam = args.family.lower()
    toks = [x for x in re.split(r"[/, ]+", args.cell.lower()) if x]  # the fieldnote match below reads them
    cells_out = []
    for (L, W), peers in picked:
        front = sorted((peers[i] for i in pareto(peers)), key=eff, reverse=True)
        members = [e for e in peers if fam and fam in (e.get("family") or "").lower()]
        cells_out.append(
            {
                "cell": f"{W}/{L}",
                "codes": len(peers),
                "nondominated": len(front),
                "bar_kd2_over_n": round(max(eff(e) for e in peers), 3),
                "frontier": [
                    {
                        "n": e["n"],
                        "k": e["k"],
                        "d": e["d"],
                        "w": e["w"],
                        "kd2_over_n": round(eff(e), 3),
                        "slug": e.get("slug"),
                    }
                    for e in front[: args.top]
                ],
                "family_codes": len(members),
                "family_best_kd2_over_n": round(max((eff(e) for e in members), default=0.0), 3),
            }
        )
    screened, quality, summaries = ([], [], 0)
    if args.family:
        screened, quality, summaries = screening_rows(family=args.family)
    recent = _recent_code_rows(args.days, args.family)
    notes = []
    for f in sorted(glob.glob(os.path.join(common._ROOT, "fieldnotes", "*.md"))):
        if f.endswith("README.md"):
            continue
        title, topics = _fieldnote_meta(f)
        hay = f"{os.path.basename(f)} {title} {' '.join(topics)}".lower()
        if (fam and fam in hay) or any(tok in hay for tok in toks):
            notes.append({"path": os.path.relpath(f, common._ROOT), "title": title, "topics": topics})
    claims = []
    if hasattr(coordination, "live_claims"):
        claims = [c for c in coordination.live_claims() if any(c.get("cell") == x["cell"] for x in cells_out)]
    res.update(
        query={"cell": args.cell, "family": args.family, "days": args.days},
        cells=cells_out,
        screened=screened[: args.limit],
        screened_total=len(screened),
        summaries_read=summaries,
        screen_quality=quality,
        recent=recent[: args.limit],
        recent_total=len(recent),
        fieldnotes=notes[: args.limit],
        fieldnotes_total=len(notes),
        claims=claims,
    )

    for c in cells_out:
        print(
            f"{c['cell']}: {c['codes']} codes, {c['nondominated']} nondominated, "
            f"best kd2/n {c['bar_kd2_over_n']}"
            + (f"; {c['family_codes']} from {args.family}, best {c['family_best_kd2_over_n']}" if args.family else "")
        )
        for e in c["frontier"]:
            print(f"    [[{e['n']},{e['k']},{e['d']}]] w={e['w']} kd2/n={e['kd2_over_n']}")
        if c["nondominated"] > args.top:
            print(f"    ... {c['nondominated'] - args.top} more nondominated")
    for cl in claims:
        print(
            f"  claimed by {cl['session_id']}"
            + (f" ({cl['campaign']})" if cl.get("campaign") else "")
            + f", expires {cl['expires_at']} (advisory)"
        )
    if args.family:
        print(
            f"\nscreened, {args.family}: {len(screened)} record(s) across {summaries} "
            f"campaign summaries" + ("" if screened else " (nothing recorded: screen before you ladder)")
        )
        for r in screened[: args.limit]:
            depth = (
                f"d<={r['screened_d']} at {r['trials']} trials" if r["screened_d"] is not None else "depth not recorded"
            )
            pretty = ", ".join(f"{k}={v}" for k, v in sorted(r["params"].items()))
            print(
                f"    {r['campaign_id']}  {pretty or '(no params)'}  {depth}"
                + (f"  {r['verdict']}" if r.get("verdict") else "")
            )
    print(f"\nlanded in {args.days} days" + (f" for {args.family}" if args.family else "") + f": {len(recent)} code(s)")
    for r in recent[: args.limit]:
        print(f"    {r['date']}  {r['slug']}  {r['family']}")
    print(f"\nfieldnotes touching this: {len(notes)}")
    for nrow in notes[: args.limit]:
        print(f"    {nrow['path']}  {nrow['title'][:70]}")
    return 0


def _claim_action(args):
    """``--claim`` / ``--release``, kept off the board path deliberately.

    The cell name is checked here, against the axis labels the listing itself
    uses. They are module constants, so checking costs no board load and an
    empty cell stays claimable; it is the pair that is checked, and written
    weight-first, because the listing matches a claim by exactly
    ``f"{W}/{L}"`` -- a typo or the reverse order writes a note no reader can
    find, and a claim nobody can see is worse than a refused one. This is the
    CLI declining to write, not ``verify/`` declining to pass: nothing here
    enforces anything.
    """
    cell = _claim_cell(args.claim or args.release)
    res = common._result(args)
    if args.claim:
        rec = coordination.claim(cell, campaign=args.campaign, note=args.note, minutes=args.ttl)
        res["claim"] = rec
        print(f"claimed {rec['cell']} for {rec['expires_at']} ({rec['session_id']})")
        gone = rec.get("displaced")
        if gone:
            print(
                f"  note: {gone['session_id']} had a live claim on this cell"
                + (f" ({gone['campaign']})" if gone.get("campaign") else "")
                + ". Nothing blocks either of you; it is your call whether "
                "two ladders on one cell are worth paying for."
            )
        return 0
    dropped = coordination.release(cell)
    res["released"] = {"cell": cell, "by_this_session": dropped}
    if dropped:
        print(f"released {cell}")
    else:
        print(f"no live claim of this session's on {cell} (already expired, held by another session, or never made)")
    return 0


def _claim_cell(name):
    """Return ``name`` as the canonical ``<weight>/<locality>`` cell, or exit.

    Both parts have to be names the board's own axes use, and the pair comes
    out weight-first whatever order it was typed in: ``unrestricted/weight-6``
    is the same cell as ``weight-6/unrestricted`` to a reader and not to a
    string match, so writing it as typed would be a second, silent claim on a
    cell somebody else is already holding. Anything else is refused with the
    valid names, which is the difference between a note and a note on nothing.
    """
    parts = [p for p in re.split(r"[/,\s]+", (name or "").strip().lower()) if p]
    weight = [p for p in parts if p in WEIGHT_LABEL]
    local = [p for p in parts if p in LOCALITY_LABEL]
    if len(parts) != 2 or len(weight) != 1 or len(local) != 1:
        raise SystemExit(
            f"{name!r} is not a cell. A cell is <weight>/<locality>:\n"
            f"  weight:   {', '.join(WEIGHT_LABEL)}\n"
            f"  locality: {', '.join(LOCALITY_LABEL)}"
        )
    return f"{weight[0]}/{local[0]}"


def _fieldnote_meta(path):
    """Read a fieldnote's title and topics.

    Taken from its YAML frontmatter, falling back to the first heading and no
    topics. Only the frontmatter is read.
    """
    title, topics = "", []
    try:
        with open(path, encoding="utf-8") as f:
            if f.readline().strip() != "---":
                f.seek(0)
                for line in f:
                    if line.startswith("#"):
                        return line.lstrip("#").strip(), []
                return "", []
            for line in f:
                head = line.rstrip("\n")
                if head.strip() == "---":
                    break
                if head.startswith("title:"):
                    title = head[6:].strip().strip('"')
                elif head.startswith("topics:"):
                    topics = [t.strip().strip('"') for t in head[7:].strip().strip("[]").split(",") if t.strip()]
    except OSError:
        pass
    return title, topics


def cmd_recent(args):
    """Report what moved on the board recently, from git history.

    Codes merged, research notes, fieldnotes. The 'stay current' step —
    read this (and
    the linked notes) before spending compute, so a new search starts from
    the community's frontier of knowledge, not just the frontier of scores.

    Bounded by default: a count line plus the newest --limit rows per section,
    because a busy fortnight is hundreds of codes and printing all of them
    buries the reader (and fills an agent's context). --full prints every row;
    --family / --topic narrow both sections to what a given search cares
    about.
    """
    since = f"--since={args.days} days ago"
    want = [t.lower() for t in (args.family, args.topic) if t]

    def added(path):
        r = subprocess.run(
            ["git", "log", "--diff-filter=A", since, "--name-only", "--pretty=format:%as", "--", path],
            cwd=common._ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        out, date = [], ""
        for line in r.stdout.splitlines():
            if not line.strip():
                continue
            if len(line) == 10 and line[4] == line[7] == "-":
                date = line
            else:
                out.append((date, line.strip()))
        return out

    def code_row(date, f):
        """Build one code row, reading its JSON for the family tag.

        Called only for rows that are printed or filtered on, never for the
        whole history.
        """
        slug = os.path.splitext(os.path.basename(f))[0]
        fam, name = "", ""
        try:
            with open(os.path.join(common._ROOT, f), encoding="utf-8") as fh:
                doc = json.load(fh)
            fam, name = doc.get("family") or "", doc.get("name") or ""
        except (OSError, ValueError):
            pass
        has_note = os.path.exists(os.path.join(common._ROOT, "notes", slug + ".md"))
        return {
            "date": date,
            "slug": slug,
            "family": fam,
            "name": name,
            "note": has_note,
            "hay": f"{slug} {fam} {name}".lower(),
        }

    codes = [code_row(d, f) for d, f in added("codes/") if f.endswith(".json")]
    camps = campaign_rows(since)
    fnotes = []
    for d, f in added("fieldnotes/"):
        if not f.endswith(".md") or f.endswith("README.md"):
            continue
        title, topics = _fieldnote_meta(os.path.join(common._ROOT, f))
        fnotes.append(
            {"date": d, "path": f, "title": title, "topics": topics, "hay": f"{f} {title} {' '.join(topics)}".lower()}
        )

    n_codes, n_fnotes, n_camps = len(codes), len(fnotes), len(camps)
    if want:
        codes = [c for c in codes if any(w in c["hay"] for w in want)]
        fnotes = [f for f in fnotes if any(w in f["hay"] for w in want)]
        camps = [c for c in camps if any(w in c["hay"] for w in want)]
    n_note = sum(1 for c in codes if c["note"])

    def public(rows):
        return [{k: v for k, v in r.items() if k != "hay"} for r in rows]

    common._result(args).update(
        days=args.days,
        filters=want,
        counts={"codes": n_codes, "fieldnotes": n_fnotes, "campaigns": n_camps, "codes_with_note": n_note},
        codes=public(codes),
        fieldnotes=public(fnotes),
        campaigns=public(camps),
    )

    lim = None if args.full else max(1, args.limit)
    filt = f" matching {' + '.join(want)}" if want else ""
    print(
        f"board activity, last {args.days} days{filt}: "
        f"{common._plural(len(codes), 'code')} ({n_note} with a research note), "
        f"{common._plural(len(fnotes), 'fieldnote')}, "
        f"{common._plural(len(camps), 'campaign summary', 'campaign summaries')}"
    )
    if want:
        print(
            f"  (of {common._plural(n_codes, 'code')}, "
            f"{common._plural(n_fnotes, 'fieldnote')}, and "
            f"{common._plural(n_camps, 'campaign summary', 'campaign summaries')} "
            f"in the window)"
        )

    shown = codes if lim is None else codes[:lim]
    if shown:
        print("codes:")
    for c in shown:
        tag = f"notes/{c['slug']}.md" if c["note"] else "no research note"
        fam = f"  {c['family']}" if c["family"] else ""
        print(f"  {c['date']}  [[{c['slug'].replace('-', ',')}]]{fam}  ({tag})")
    if lim is not None and len(codes) > lim:
        print(f"  ... {len(codes) - lim} more (--limit N, --full)")

    shown = fnotes if lim is None else fnotes[:lim]
    if shown:
        print("fieldnotes (negative results / calibration):")
    for f in shown:
        print(f"  {f['date']}  {f['path']}")
        if f["title"]:
            topics = f"  [{', '.join(f['topics'])}]" if f["topics"] else ""
            print(f"      {f['title']}{topics}")
    if lim is not None and len(fnotes) > lim:
        print(f"  ... {len(fnotes) - lim} more (--limit N, --full)")

    shown = camps if lim is None else camps[:lim]
    if shown:
        print("campaign summaries (committed research/campaigns/*/summary.json):")
    for c in shown:
        fams = f"  [{', '.join(c['families'])}]" if c["families"] else ""
        # A crash is not a result, so it is shown apart from the negatives
        # and only when there is one to show.
        aborted = f", {c['aborted_experiments']} aborted" if c["aborted_experiments"] else ""
        print(f"  {c['date']}  {c['path']}")
        print(
            f"      {c['campaign_id']}: {c['status']}, "
            f"{common._plural(c['experiments'], 'experiment')}, "
            f"{common._plural(c['survivors'], 'survivor')}, "
            f"{common._plural(c['frontier_advances'], 'frontier advance')}, "
            f"{common._plural(c['negative_results'], 'negative result')}"
            f"{aborted}{fams}"
        )
    if lim is not None and len(camps) > lim:
        print(f"  ... {len(camps) - lim} more (--limit N, --full)")

    print("full log: docs research-log page, or ls notes/ fieldnotes/ research/campaigns/")
    return 0


def campaign_rows(since):
    """Return the committed campaign summaries touched in the window, as data.

    Item 4 of issue #2314: a campaign that commits
    research/campaigns/<id>/summary.json (schema/campaign.schema.json, written
    by research/kit/campaign.py) is consumable here without reading its
    report, so the next session learns what was screened, what survived, and
    what did not, from the summary rather than from prose. Summaries are
    rewritten in place as a campaign runs, so the date is the file's last
    commit in the window, not its first.
    """
    root = os.path.join(common._ROOT, "research", "campaigns")
    rows = []
    if not os.path.isdir(root):
        return rows
    for cid in sorted(os.listdir(root)):
        path = os.path.join(root, cid, "summary.json")
        if not os.path.exists(path):
            continue
        rel = os.path.relpath(path, common._ROOT)
        r = subprocess.run(
            ["git", "log", "-1", since, "--pretty=format:%as", "--", rel],
            cwd=common._ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        date = r.stdout.strip()
        if not date:
            continue  # not committed, or not in the window
        try:
            with open(path, encoding="utf-8") as fh:
                summ = json.load(fh)
        except (OSError, ValueError):
            continue
        exps = summ.get("experiments") or []
        fams = sorted({e.get("family") for e in exps if e.get("family")})
        stopped = summ.get("stopped_by") or {}
        row = {
            "date": date,
            "path": rel,
            "campaign_id": summ.get("campaign_id") or cid,
            "campaign_name": summ.get("campaign_name") or "",
            "status": summ.get("status") or "",
            "stopped_by": stopped.get("type"),
            "families": fams,
            "experiments": len(exps),
            "survivors": len(summ.get("survivors") or []),
            "frontier_advances": summ.get("frontier_advances") or 0,
            "negative_results": len(summ.get("negative_results") or []),
            "aborted_experiments": summ.get("aborted_experiments") or 0,
            "budget_consumed": (summ.get("budget") or {}).get("consumed") or {},
            "report": summ.get("report") or "",
        }
        row["hay"] = (f"{row['campaign_id']} {row['campaign_name']} {' '.join(fams)} {row['report']}").lower()
        rows.append(row)
    rows.sort(key=lambda r: r["date"], reverse=True)
    return rows


# screened: the shared screening registry, read across committed summaries
# Issue #2726. research/candidates/ is gitignored working output, so a family
# screened and discarded leaves nothing behind and the next session pays for
# it again. The committed record is research/campaigns/<id>/summary.json, and
# this is the reader over all of them: one call answers whether a family
# member was screened, at what depth, and how it went. Advisory only -- the
# gate remains the only thing that admits a code.


def committed_summaries():
    """Yield (campaign id, repo-relative path, summary) per research/campaigns/<id>/summary.json.

    The shared reader behind `screened` and `negatives`: a summary that does
    not parse is skipped, so one broken file never hides the rest.
    """
    root = os.path.join(common._ROOT, "research", "campaigns")
    if not os.path.isdir(root):
        return
    for cid in sorted(os.listdir(root)):
        path = os.path.join(root, cid, "summary.json")
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                summ = json.load(fh)
        except (OSError, ValueError):
            continue
        yield summ.get("campaign_id") or cid, os.path.relpath(path, common._ROOT), summ


def screening_rows(family="", params=None, verdicts=()):
    """Experiment rows across committed summaries, filtered.

    ``params`` matches as a subset: a row matches when every queried key is
    present on it and compares equal, so a query on the ring alone finds
    every member screened over that ring. Values compare as strings, since a
    campaign that wrote l as "6" and one that wrote 6 screened the same
    member.
    """
    want = {str(k): str(v) for k, v in (params or {}).items()}
    rows, quality, summaries = [], [], 0
    for ident, rel, summ in committed_summaries():
        summaries += 1
        backfilled = bool(summ.get("backfilled"))
        for q in summ.get("screen_quality") or []:
            if family and q.get("family") != family:
                continue
            quality.append(dict(q, campaign_id=ident, path=rel))
        for exp in summ.get("experiments") or []:
            if family and exp.get("family") != family:
                continue
            if verdicts and exp.get("verdict") not in verdicts:
                continue
            got = {str(k): str(v) for k, v in (exp.get("params") or {}).items()}
            if any(got.get(k) != v for k, v in want.items()):
                continue
            screened = exp.get("screened") or {}
            rows.append(
                {
                    "campaign_id": ident,
                    "path": rel,
                    "backfilled": backfilled,
                    "family": exp.get("family") or "",
                    "seed": exp.get("seed"),
                    "params": exp.get("params") or {},
                    "screened_d": screened.get("d"),
                    "trials": screened.get("trials"),
                    "backend": screened.get("tool") or screened.get("backend") or "",
                    "rung": screened.get("rung"),
                    "verdict": exp.get("verdict") or "",
                    "mode": exp.get("mode") or "",
                    "survivors": exp.get("survivors") or 0,
                    "note": exp.get("note") or "",
                }
            )
    return rows, quality, summaries


def _kv_pairs(items):
    """Parse repeated --param k=v into pairs, rejecting a bare token."""
    for item in items or []:
        if "=" not in item:
            raise SystemExit(f"--param wants key=value, got {item!r}")
        k, v = item.split("=", 1)
        yield k.strip(), v.strip()


def _print_registry_coverage(rows, quality):
    """Say how much of the registry is actually usable, once, at the end.

    The per-row lines above are honest one at a time -- each says "depth not
    recorded" rather than inventing a number -- but a reader who stops after the
    first screenful cannot tell a well-populated registry from an empty one, and
    the rows are printed campaign by campaign, so one large structural campaign
    can fill the whole visible window with its depth-less rows. The aggregate is
    the thing that answers "can I trust this to tell me what was already tried".

    A row without a depth is not necessarily a gap: a structural or solver
    reading has no trial count by nature, and a backfilled summary records why.
    So this reports coverage and says what a depth-less row costs, rather than
    calling the registry incomplete.
    """
    if not rows:
        return
    with_depth = sum(1 for r in rows if r["screened_d"] is not None)
    with_trials = sum(1 for r in rows if r["trials"])
    with_verdict = sum(1 for r in rows if r["verdict"])
    print(
        f"  registry coverage: {with_depth} of {len(rows)} rows carry a screened "
        f"weight ({with_trials} a trial count), {with_verdict} a verdict."
    )
    if len(rows) - with_depth:
        print(
            "    a row with no depth cannot tell you whether the member is worth "
            "retrying deeper or was screened hard and dropped; check that "
            "campaign's backfilled note before paying for it again."
        )
    if not quality:
        print(
            "    no screen-quality rows: nothing committed yet pairs a screened "
            "distance with a gate verdict, so the screen's ordering is uncalibrated "
            "against the gate for every family."
        )


def negative_rows(family="", params=None, match=""):
    """Negative results across committed summaries, filtered (issue #4233).

    A negative recorded inside an experiment carries that experiment's
    family and params; one recorded outside any, the usual "closed family"
    at the end of a run, carries neither, so under a family filter it stands
    for every family its campaign ran, read off the experiments and the
    direction card. A parameter query matches as a subset of the negative's
    own params, as `screened` does, and a negative that recorded none does
    not match one: the record does not say, and the query does not guess.
    ``match`` is a case-insensitive substring over what, detail, the
    assumptions, and revisit_if.
    """
    want = {str(k): str(v) for k, v in (params or {}).items()}
    needle = (match or "").lower()
    rows, summaries = [], 0
    for ident, rel, summ in committed_summaries():
        summaries += 1
        card = summ.get("direction") or {}
        ran = {e.get("family") for e in summ.get("experiments") or [] if e.get("family")}
        if card.get("family"):
            ran.add(card["family"])
        for neg in summ.get("negative_results") or []:
            if not isinstance(neg, dict):
                continue
            own = neg.get("family") or ""
            if family and (own != family if own else family not in ran):
                continue
            got = {str(k): str(v) for k, v in (neg.get("params") or {}).items()}
            if want and (not got or any(got.get(k) != v for k, v in want.items())):
                continue
            assumptions = [a for a in (neg.get("assumptions") or []) if isinstance(a, str)]
            hay = " ".join(
                [neg.get("what") or "", neg.get("detail") or "", " ".join(assumptions), neg.get("revisit_if") or ""]
            ).lower()
            if needle and needle not in hay:
                continue
            rows.append(
                {
                    "campaign_id": ident,
                    "path": rel,
                    "status": summ.get("status") or "",
                    "what": neg.get("what") or "",
                    "detail": neg.get("detail") or "",
                    "assumptions": assumptions,
                    "revisit_if": neg.get("revisit_if") or "",
                    "family": own,
                    "campaign_families": sorted(ran),
                    "params": neg.get("params") or {},
                    "what_a_negative_would_teach": card.get("what_a_negative_would_teach") or "",
                }
            )
    return rows, summaries


def cmd_negatives(args):
    """List what earlier campaigns closed, with what each closure assumed.

    The cross-campaign memory of issue #4233: `screened` says a member was
    tried; this says why a route was closed, under which assumptions, and
    what change would make it worth retrying, so a later session can tell
    whether the reason still applies. Reads only committed summaries.
    """
    params = dict(_kv_pairs(args.param))
    rows, summaries = negative_rows(family=args.family, params=params, match=args.match)
    common._result(args).update(
        query={"family": args.family, "params": params, "match": args.match},
        summaries_read=summaries,
        matches=len(rows),
        rows=rows,
    )

    what = args.family or "any family"
    if params:
        what += " at " + ", ".join(f"{k}={v}" for k, v in sorted(params.items()))
    if args.match:
        what += f" matching {args.match!r}"
    if not rows:
        print(f"{what}: no committed campaign summary records a negative result for it ({summaries} read)")
        return
    typed = sum(1 for r in rows if r["assumptions"] or r["revisit_if"])
    print(
        f"{what}: {common._plural(len(rows), 'negative result')} across "
        f"{common._plural(summaries, 'campaign summary', 'campaign summaries')}, "
        f"{typed} with assumptions or a revisit condition"
    )
    lim = None if args.full else max(1, args.limit)
    for r in rows if lim is None else rows[:lim]:
        fam = r["family"] or ("/".join(r["campaign_families"]) + " (the campaign's)" if r["campaign_families"] else "")
        pretty = ", ".join(f"{k}={v}" for k, v in sorted(r["params"].items()))
        head = f"  {r['campaign_id']}  {r['what']}"
        if fam:
            head += f"  [{fam}]"
        if pretty:
            head += f"  {pretty}"
        print(head)
        if r["detail"]:
            print(f"    {r['detail']}")
        if r["assumptions"]:
            print("    assumes: " + "; ".join(r["assumptions"]))
        if r["revisit_if"]:
            print(f"    revisit if: {r['revisit_if']}")
        if not r["assumptions"] and not r["revisit_if"]:
            tail = (
                f"; its direction card says a negative would teach: {r['what_a_negative_would_teach']}"
                if r["what_a_negative_would_teach"]
                else ""
            )
            print(f"    no assumptions or revisit condition recorded{tail}")
    if lim is not None and len(rows) > lim:
        print(f"  ... {len(rows) - lim} more (--limit N, --full)")


def cmd_screened(args):
    """Report whether this family at these parameters was already screened.

    The question to ask before paying for a ladder. Reads only committed
    campaign summaries, so a row here is a record someone left deliberately,
    not a reading of one machine's working directory.
    """
    params = dict(_kv_pairs(args.param))
    if args.params:
        try:
            params.update(json.loads(args.params))
        except ValueError as e:
            raise SystemExit(f"--params is not JSON: {e}") from None
    rows, quality, summaries = screening_rows(
        family=args.family, params=params, verdicts=tuple(args.verdict) if args.verdict else ()
    )

    common._result(args).update(
        query={"family": args.family, "params": params, "verdict": list(args.verdict or [])},
        summaries_read=summaries,
        matches=len(rows),
        rows=rows,
        screen_quality=quality,
    )

    what = args.family or "any family"
    if params:
        what += " at " + ", ".join(f"{k}={v}" for k, v in sorted(params.items()))
    if not rows:
        print(f"{what}: no committed campaign summary records screening it ({summaries} read)")
        return
    print(
        f"{what}: {common._plural(len(rows), 'screening record')} across "
        f"{common._plural(summaries, 'campaign summary', 'campaign summaries')}"
    )
    lim = None if args.full else max(1, args.limit)
    for r in rows if lim is None else rows[:lim]:
        depth = (
            f"d<={r['screened_d']} at {r['trials']} trials"
            if r["screened_d"] is not None
            else (f"{r['trials']} trials, no weight recorded" if r["trials"] else "depth not recorded")
        )
        if r["backend"]:
            depth += f" ({r['backend']})"
        tail = f"  {r['verdict']}" if r["verdict"] else "  verdict not recorded"
        if r["backfilled"]:
            tail += ", backfilled"
        pretty = ", ".join(f"{k}={v}" for k, v in sorted(r["params"].items()))
        shown = pretty or "(no construction parameters recorded)"
        print(f"  {r['campaign_id']}  {r['family']}  {shown}")
        print(f"    {depth}{tail}")
    if lim is not None and len(rows) > lim:
        print(f"  ... {len(rows) - lim} more (--limit N, --full)")
    _print_registry_coverage(rows, quality)
    for q in quality:
        if q.get("spearman") is None:
            print(
                f"screen quality, {q['family']}: undefined over "
                f"{common._plural(q.get('pairs') or 0, 'pair')} ({q['campaign_id']})"
            )
        else:
            print(
                f"screen quality, {q['family']}: Spearman "
                f"{q['spearman']:+.2f} over "
                f"{common._plural(q.get('pairs') or 0, 'pair')} ({q['campaign_id']})"
            )


# curve: best-so-far verified efficiency against trials spent (issue #2735)
# Two series on one axis, because the failure this exists to show is the
# disagreement between them. A screen that inflates at low depth reads above
# the cell bar while the gate admits nothing near it, which is the 2026-09-20
# shape: 5.3M trials on a ladder whose deep rungs had already settled below
# the bar. Derived from the rows a campaign already commits; it measures
# nothing.


def _cell_bar(cell_query):
    """Best kd^2/n on the board in the named cell, using the site's own cells."""
    entries = common._load_board_entries()
    if not entries:
        return None, None
    best, label = None, None
    for e in entries:
        for L, W in cells(e):
            if not common._cell_matches(cell_query, L, W):
                continue
            if best is None or (e.get("eff") or 0) > best:
                best, label = e.get("eff") or 0, f"{L}/{W}"
    return best, label


def _plot(curve, width=58, height=14):
    """Render the curve as text: '#' verified best-so-far, 'o' screened."""
    pts = [
        (p["trials_cumulative"], p["screened_kd2_over_n"], p["verified_best_kd2_over_n"])
        for f in curve["families"]
        for p in f["points"]
    ]
    ys = [v for _, s, v in pts for v in (s, v) if v is not None]
    bar = (curve.get("bar") or {}).get("kd2_over_n")
    if bar is not None:
        ys.append(bar)
    xs = [x for x, _, _ in pts if x > 0]
    if not ys or not xs:
        return ["  (nothing to plot: no row carries both a reading and a trial count)"]
    lo_y, hi_y = min(ys), max(ys)
    if hi_y == lo_y:
        hi_y = lo_y + 1.0
    lo_x, hi_x = math.log10(min(xs)), math.log10(max(xs))
    if hi_x == lo_x:
        hi_x += 1.0

    grid = [[" "] * width for _ in range(height)]

    def cell(x, y):
        col = int(round((math.log10(x) - lo_x) / (hi_x - lo_x) * (width - 1)))
        row = int(round((hi_y - y) / (hi_y - lo_y) * (height - 1)))
        return max(0, min(height - 1, row)), max(0, min(width - 1, col))

    if bar is not None:
        r, _ = cell(max(xs), bar)
        grid[r] = ["-"] * width
    for x, s, v in pts:
        if x <= 0:
            continue
        if s is not None:
            r, c = cell(x, s)
            grid[r][c] = "o"
    for x, s, v in pts:
        if x > 0 and v is not None:
            r, c = cell(x, v)
            grid[r][c] = "#"

    out = []
    for i, row in enumerate(grid):
        label = f"{hi_y:8.2f}" if i == 0 else (f"{lo_y:8.2f}" if i == height - 1 else " " * 8)
        out.append(f"  {label} |{''.join(row)}")
    out.append(" " * 10 + f"  +{'-' * width}")
    out.append(" " * 10 + f"   {_si(min(xs)):<{width - 10}}{_si(max(xs)):>10}")
    out.append(" " * 10 + "   cumulative trials (log scale)")
    return out


def _si(v):
    """Shorten a trial count so a reader takes it in at a glance."""
    for cut, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if v >= cut:
            return f"{v / cut:g}{suffix}"
    return f"{v:g}"


def cmd_curve(args):
    """Plot best-so-far verified efficiency against trials spent, per family."""
    path = os.path.join(common._ROOT, "research", "campaigns", args.campaign, "summary.json")
    if not os.path.exists(path):
        raise SystemExit(f"no committed summary at {os.path.relpath(path, common._ROOT)}")
    with open(path, encoding="utf-8") as fh:
        summary = json.load(fh)

    bar, source = args.bar, "--bar"
    if bar is None:
        camp = os.path.join(os.path.dirname(path), "campaign.json")
        if os.path.exists(camp):
            with open(camp, encoding="utf-8") as fh:
                obj = (json.load(fh).get("campaign") or {}).get("objective")
            if (obj or {}).get("target") is not None:
                bar, source = obj["target"], "the campaign's objective.target"
    if bar is None and args.cell:
        bar, label = _cell_bar(args.cell)
        source = f"the board's best in {label}" if label else None
    if bar is None:
        source = None

    curve = curve_from_summary(summary, bar=bar, bar_source=source)
    common._result(args).update(curve=curve)

    if args.write:
        out = os.path.join(os.path.dirname(path), "curve.json")
        write_curve(curve, out)
        print(f"wrote {os.path.relpath(out, common._ROOT)}")

    h = curve["headline"]
    print(
        f"{curve['campaign_id']}: best verified kd^2/n "
        f"{_fmt(h['best_verified_kd2_over_n'])} over "
        f"{_si(h['trials_spent'])} trials"
    )
    if bar is None:
        print(
            "  no bar: pass --bar, or --cell to take the board's best in a "
            "cell, or give the campaign an objective.target"
        )
    else:
        print(f"  bar {bar:g} ({source})")
        if h["reached_bar"]:
            print(f"  reached it after {_si(h['trials_to_bar'])} trials")
        elif h["screened_reached_bar_but_gate_did_not"]:
            print(
                "  never reached it, and the screen did: the ladder read "
                "above the bar and the gate admitted nothing there"
            )
        else:
            print("  never reached it, and neither did the screen")
    for line in _plot(curve):
        print(line)
    print("  # best verified so far, o each screened reading, - the bar")
    for f in curve["families"]:
        print(
            f"  {f['family']}: {_fmt(f['best_verified_kd2_over_n'])} "
            f"verified over {_si(f['trials_spent'])} trials"
            + (f", bar at {_si(f['trials_to_bar'])}" if f["trials_to_bar"] is not None else "")
        )


def _fmt(v):
    """Format an efficiency, or say it is absent."""
    return "none" if v is None else f"{v:.2f}"
