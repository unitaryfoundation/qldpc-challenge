"""``submit``: one code from parity checks to a verified submission, its note, and its pull request."""

import json
import os
import re
import subprocess
import sys
import tempfile

import attribution
import bounds
import check_frontier
import coordination
import equivalence
import family_rules
import frontier
import heuristic_distance as hd
import numpy as np
import peer_audit
from check_authorship import HANDLE
from check_codes_format import canonical as canonical_code_json
from qldpc_verify import verify

from build import LOCALITY_LABEL, WEIGHT_LABEL, cells

from . import assemble, common, gate

# the pull request
# `gh pr create --fill` copies the commit message, so a one-line commit gives a
# PR with an empty body and the reviewer learns nothing about the code (#404).
# We build the title and body ourselves from what submit() already knows: the
# computed track membership, the distance confidence, the construction, and the
# note pointer. Everything stated here is data the verifier just produced or
# text the contributor supplied; the one thing the tool cannot know — which
# board entry this beats — is left as an explicit TODO rather than invented.
# What `assemble` writes when the contributor gave no construction: present, and
# says nothing about the code. It must not become a title's descriptor.
_PLACEHOLDER_CONSTRUCTION = "contributed via qldpc submit"


def _descriptor(args, doc=None):
    """Short human tag for the PR title, e.g. 'bivariate-bicycle code'.

    The command-line flags win. When neither is given the assembled document's
    own construction and family are read instead, so a candidate filed from a
    staged draft -- which carries them, and whose body and entry already show
    them -- is named the same way in the title rather than coming out as a bare
    ``Add [[n,k,d]]`` (issue #8375).
    """
    con = (args.construction or "").strip()
    if not con and isinstance(doc, dict):
        con = str((doc.get("provenance") or {}).get("construction") or "").strip()
    if con and con != _PLACEHOLDER_CONSTRUCTION:
        head = con.split("(")[0].split(";")[0].strip(" ,.")
        if 0 < len(head) <= 60:
            return head
    family = args.family or (doc.get("family") if isinstance(doc, dict) else None)
    if family:
        return f"{family} code"
    return ""


def _box(ticked, text):
    return f"- [{'x' if ticked else ' '}] {text}"


def _board_identities():
    """Return the board's identity sets as verify/validate_candidate.py reads them.

    One memoized structural pass (qldpc_verify.board_reports) serves this, the
    frontier comparison, and the site build alike, so after the first caller
    in a process it is free.
    """
    import validate_candidate as vc

    return vc._board_entries(), vc._identity_sets


def _board_codes_dir():
    """Return the directory `verify/validate_candidate.py` reads the board from."""
    import validate_candidate as vc

    return vc._CODES


def _self_entry_name(out_dir, out_file):
    """Return the board entry name this run is about to create, or None.

    A candidate can only match *itself* when it is being written into the
    directory the board is read from -- then the entry it is about to add and
    the entry the dedup finds are the same file. With `--out` pointing
    elsewhere (a scratch directory, as the CLI tests use) an entry of the same
    basename is a *different* file on purpose, and must keep being reported as
    a possible equivalent.

    Matching on the basename alone conflates the two cases, and quietly stops
    the equivalence box from doing its job.
    """
    try:
        if os.path.abspath(out_dir) != os.path.abspath(_board_codes_dir()):
            return None
    except Exception:
        return None
    return os.path.basename(out_file)


def board_dedup(report, *, exclude=None):
    """Compare a verified candidate against the board the way the validator does.

    Returns {"checked", "match", "kind"}: exact fingerprint first, then WL
    signature, each through the local-Hadamard images on both sides. This is
    the validator's own dedup verdict (verify/validate_candidate.py), computed
    here so the drafted PR body can tick the equivalence box with evidence
    instead of leaving a prompt a human has to answer by hand (issue #2328).

    `exclude` is the candidate's own file name once it is on disk, and it is
    what makes the comparison mean what the box says. The candidate is being
    compared against the board *as it will be once this PR lands*, so its own
    freshly written entry is not a match -- it is the entry this PR adds. A
    genuinely equivalent entry under a *different* name still matches, which is
    the case the box is for.

    Without this the comparison was made after `codes/<slug>.json` had been
    written, so the candidate was in the board it compared against, matched
    itself on its own fingerprint, and the equivalence box stayed unticked on
    every run -- which `verify/check_prose.py` then refuses, making
    `--open-pr` unable to complete on an unedited draft.
    """
    try:
        board, identity_sets = _board_identities()
        fps, sigs = identity_sets(report)
    except Exception as e:
        print(f"  note: board dedup skipped ({e}); the equivalence box stays unticked for a human to answer")
        return {"checked": False, "match": None, "kind": None}

    others = [b for b in board if b["name"] != exclude]

    def fps_of(b):
        return {b["fingerprint"]} | set(b.get("css_fingerprints") or [])

    def sigs_of(b):
        return {b["sig"]} | set(b.get("css_sigs") or [])

    exact = next((b["name"] for b in others if fps & fps_of(b)), None)
    if exact:
        return {"checked": True, "match": exact, "kind": "exact fingerprint"}
    wl = next((b["name"] for b in others if sigs & sigs_of(b)), None)
    if wl:
        return {"checked": True, "match": wl, "kind": "WL signature"}
    return {"checked": True, "match": None, "kind": None}


def audit_wl_match(doc, dedup, *, root=None):
    """Decide a WL-signature match with the permutation audit (issue #6186).

    A dedup whose kind is a shared WL signature is handed to
    ``equivalence.decide_pair`` against the entry it names; the record is
    attached as ``dedup["audit"]`` and written under
    ``research/candidates/equivalence/<slug>.equivalence.json`` (gitignored
    working output, never part of the PR). When the audit cannot run (missing
    optional dependency, unsupported stabilizer code, or runtime error), the
    reason is recorded on ``dedup["audit_error"]`` so refusal messages say
    why it did not run (issue #8476). Any other dedup is returned as is.
    """
    if not (dedup and dedup.get("match") and dedup.get("kind") == "WL signature"):
        return dedup
    if doc.get("code_type") == "stabilizer":
        reason = "unsupported code type (stabilizer; permutation audit supports CSS codes only)"
        print(f"  note: permutation audit against {dedup['match']} skipped ({reason})")
        return dict(dedup, audit_error=reason)
    root = root or common._ROOT
    try:
        record = equivalence.decide_pair(doc, dedup["match"], root=root)
    except ModuleNotFoundError as e:
        pkg = e.name or str(e)
        reason = f"missing optional dependency {pkg!r} (run under `uv run --extra research`)"
        print(f"  note: permutation audit against {dedup['match']} skipped ({reason})")
        return dict(dedup, audit_error=reason)
    except Exception as e:  # noqa: BLE001 - the box falls back to the human rule
        reason = f"{type(e).__name__}: {e}"
        print(f"  note: permutation audit against {dedup['match']} skipped ({reason})")
        return dict(dedup, audit_error=reason)
    dedup = dict(dedup, audit=record)
    try:
        out_dir = os.path.join(root, "research", "candidates", "equivalence")
        os.makedirs(out_dir, exist_ok=True)
        slug = os.path.splitext(os.path.basename(str(dedup["match"])))[0]
        path = equivalence.save_record(record, os.path.join(out_dir, f"candidate-vs-{slug}{equivalence.RECORD_SUFFIX}"))
        print(
            f"  permutation audit against {dedup['match']}: {record.get('verdict')} "
            f"({record.get('reason') or record.get('found_by')}); record -> {path}"
        )
    except OSError as e:
        print(f"  note: equivalence record not written ({e})")
    return dedup


def _wl_tie_refusal_detail(entry, dedup, code_path=None):
    """Build the refusal message and pair-audit command for an occupied WL tie (issue #8476)."""
    pt = f"[[{entry['n']},{entry['k']},{entry['d']}]] w={entry['w']}"
    match = str(dedup["match"])
    match_file = match if match.endswith(".json") else f"{match}.json"
    match_path = match_file if os.path.dirname(match_file) else os.path.join("codes", match_file)
    cand_arg = str(code_path) if code_path else "<candidate.json>"
    audit = dedup.get("audit") or {}
    verdict = audit.get("verdict")
    audit_cmd = common.shell_words(
        [
            "uv",
            "run",
            "--extra",
            "research",
            "python",
            "research/audits/permutation_audit.py",
            "pair",
            cand_arg,
            match_path,
        ]
    )
    if verdict == "equivalent":
        how = audit.get("found_by") or "permutation audit"
        reason = (
            f"the permutation audit exhibited an equivalence with {match} ({how}); "
            "this is a duplicate to withdraw (last resort: --keep-wl-matches skips the equivalence check)"
        )
        return f"occupied point with a probable equivalent: ties {pt}; {reason}", audit_cmd
    if verdict == "undecided":
        why = audit.get("reason") or "budget exhausted"
        full_cmd = f"{audit_cmd} --enum-budget 1000000000"
        reason = (
            f"WL match {match} could not be separated by the permutation audit ({why}); "
            f"run `{full_cmd}` to decide the pair at full budget "
            "(last resort: explain why it is distinct in provenance.notes and pass "
            "--keep-wl-matches, which skips the equivalence check)"
        )
        return f"occupied point with a probable equivalent: ties {pt}; {reason}", full_cmd
    if verdict == "gb_family_no":
        why = audit.get("reason") or "no cyclic two-block map found"
        full_cmd = f"{audit_cmd} --enum-budget 1000000000"
        reason = (
            f"WL match {match} was not separated for general permutations ({why}); "
            f"run `{full_cmd}` to test general permutations "
            "(last resort: explain why it is distinct in provenance.notes and pass "
            "--keep-wl-matches, which skips the equivalence check)"
        )
        return f"occupied point with a probable equivalent: ties {pt}; {reason}", full_cmd
    why = dedup.get("audit_error") or "unknown reason"
    reason = (
        f"the permutation audit against WL match {match} did not run ({why}); "
        f"run `{audit_cmd}` to decide whether the pair is equivalent or distinct "
        "(last resort: --keep-wl-matches skips the equivalence check and files without auditing)"
    )
    return f"occupied point with a probable equivalent: ties {pt}; {reason}", audit_cmd


def _equivalence_box(dedup):
    """Return the equivalence checklist line, ticked only on evidence.

    No match on a checked board: ticked, and it says what was checked, so an
    unedited draft passes the prose gate and --open-pr can succeed. A WL match
    the permutation audit decided (issue #6186): ticked with the separating
    invariant, or unticked naming the exhibited permutation, which is a
    duplicate to withdraw. A match the audit did not decide, or no board to
    check against: unticked, naming the entry, so the gate holds the PR until
    a human has said in `provenance.notes` why this is a different code.
    """
    if dedup and dedup.get("checked") and not dedup.get("match"):
        return _box(
            True,
            "Checked against the current board by exact "
            "fingerprint and WL signature, local-Hadamard images "
            "included: no equivalent entry",
        )
    if dedup and dedup.get("audit"):
        decided, text = equivalence.finding(dedup["audit"])
        if decided is not None:
            return _box(decided, text[0].upper() + text[1:])
    if dedup and dedup.get("match"):
        return _box(
            False,
            f"Possibly equivalent to `{dedup['match']}` "
            f"({dedup['kind']}): say in `provenance.notes` why "
            f"this is a different code, or withdraw",
        )
    return _box(
        False,
        "If this may be equivalent to an existing entry, noted "
        "in `provenance.notes` (the board could not be loaded "
        "for the automatic check)",
    )


def _repo_path(path):
    """Return a repo-relative path when the file is inside the repo.

    Absolute otherwise. Keeps the body readable when --out points somewhere
    else entirely.
    """
    rel = os.path.relpath(path, common._ROOT)
    return os.path.abspath(path) if rel.startswith(os.pardir) else rel


def pr_title(n, k, d, descriptor):
    head = f"Add [[{n},{k},{d}]]"
    return f"{head} {descriptor}" if descriptor else head


_TITLE_PARAMS = re.compile(r"\[\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]\]")


def pr_title_problem(title):
    """Return why a --pr-title is refused, or None (issue #8375).

    The title must carry the code's parameters as [[n,k,d]], so a search by
    parameters still finds the PR; the rest is free, for the rule and the
    parents a reviewer reads first.
    """
    if not str(title or "").strip():
        return "--pr-title is empty"
    if not _TITLE_PARAMS.search(title):
        return f"--pr-title {title!r} does not name the code as [[n,k,d]]; the PR is found by its parameters"
    return None


def custom_pr_title(title, n, k, d):
    """Return ``title`` with its [[n,k,d]] set to the parameters the run filed.

    The search can lower the claimed d after the title was written, so the
    bracket is rewritten to what the entry carries rather than refused; any
    other text is kept as given.
    """
    return _TITLE_PARAMS.sub(f"[[{n},{k},{d}]]", title.strip(), count=1)


# A title that is nothing but the parameters and an optional colon: what a search
# finds the PR by, not what a reviewer reads to learn what the code is.
_TITLE_BARE = re.compile(r"^add\s*\[\[\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\]\]\s*:?\s*$", re.IGNORECASE)


def title_descriptor_problem(title, doc=None):
    """Return why a title names no descriptor, or None (issue #8375).

    ``Add [[n,k,d]]`` alone is a lookup key, not a description: the reviewer
    opening the PR learns nothing about the code. When the document can name
    the family or the construction -- a filed entry always carries a family tag
    -- the title should carry it too, and a bare one is the gap that let staged
    candidates land as ``Add [[n,k,d]]`` while their body and entry named a
    family.
    """
    if not _TITLE_BARE.match(str(title or "").strip()):
        return None
    family, con = "", ""
    if isinstance(doc, dict):
        family = str(doc.get("family") or "").strip()
        con = str((doc.get("provenance") or {}).get("construction") or "").strip()
    what = family or (con if con and con != _PLACEHOLDER_CONSTRUCTION else "")
    if not what:
        return None
    return (
        f"the title {title!r} names the code only by its parameters; "
        f"append what it is ({what}) so a reviewer knows before opening it"
    )


def reconcile_note_distance(text, n, k, d):
    """Rewrite a note's first ``[[n,k,d]]`` to measured ``d`` when ``(n, k)`` matches (issue #8475).

    ``verify/check_prose.py`` checks the note's first ``[[n,k,d]]`` against
    its filename ``notes/<n>-<k>-<d>*.md``. A note drafted before the gate
    often carries the shallow screen's ``d``, which the gate or accelerator
    then lowers. When ``--note-file`` is paired with ``--auto-slug``, updating
    only that first bracket keeps the filename and header in agreement without
    touching later mentions of the screened distance in the body. If ``n`` or
    ``k`` disagrees (a note written for another code), nothing is rewritten.

    Returns ``(new_text, change)`` where ``change`` is ``None`` when no edit
    was made, or ``{"old", "new", "line", "old_line", "new_line"}``.
    """
    m = _TITLE_PARAMS.search(text)
    if m is None:
        return text, None
    fn, fk, fd = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if (fn, fk) != (int(n), int(k)) or fd == int(d):
        return text, None
    replacement = f"[[{n},{k},{d}]]"
    new_text = text[: m.start()] + replacement + text[m.end() :]
    line_start = text.rfind("\n", 0, m.start()) + 1
    old_end = text.find("\n", m.end())
    old_line = text[line_start:] if old_end == -1 else text[line_start:old_end]
    new_end = new_text.find("\n", line_start)
    new_line = new_text[line_start:] if new_end == -1 else new_text[line_start:new_end]
    line_no = text.count("\n", 0, m.start()) + 1
    return new_text, {
        "old": m.group(0),
        "new": replacement,
        "line": line_no,
        "old_line": old_line,
        "new_line": new_line,
    }


_SLUG_PREFIX = re.compile(r"^(\d+)-(\d+)-(\d+)((?:-[0-9A-Za-z]+)*)$")


def reconcile_slug(slug, n, k, d):
    """Rewrite ``slug``'s ``n-k-d`` prefix to the measured ``d`` when ``(n, k)`` matches (issue #7108).

    A driver that computes ``--slug`` from a shallow screen before the gate or
    the accelerator lowers ``distance.d`` asks the run to write a board file
    named for one distance and holding another, which
    ``verify/check_codes_format.py::slug_problem`` refuses. This sets the
    prefix to the measured ``d`` and keeps any collision suffix
    (``252-84-16-b`` -> ``252-84-15-b``), exactly as ``custom_pr_title``
    rewrites the title and ``reconcile_note_distance`` the note's header. A
    slug whose ``n`` or ``k`` disagrees names a different code and is left
    alone.

    Returns ``(new_slug, change)`` where ``change`` is ``None`` when nothing
    was rewritten, else ``{"old", "new"}``.
    """
    m = _SLUG_PREFIX.match(str(slug))
    if m is None:
        return slug, None
    fn, fk, fd = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if (fn, fk) != (int(n), int(k)) or fd == int(d):
        return slug, None
    new_slug = f"{n}-{k}-{d}{m.group(4)}"
    return new_slug, {"old": slug, "new": new_slug}


def pr_body(doc, report, args, out, note_out=None, repro=None):
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
    comp = report.get("computed", {})
    wmax = comp.get("max_check_weight")
    track = " / ".join(x for x in (comp.get("locality_class"), comp.get("weight_class")) if x)
    stab = doc.get("code_type") == "stabilizer"
    conf = {
        side: doc["distance"][side]["confidence"]
        for side in (("P",) if stab else ("X", "Z"))
        if side in doc["distance"]
    }
    conf_line = ", ".join(f"{s}: {c}" for s, c in conf.items())
    rel_out = _repo_path(out)

    def box(checked, text):
        return f"- [{'x' if checked else ' '}] {text}"

    lines = [
        "## Code submission",
        "",
        f"- Parameters: [[n, k, d]] = [[{n},{k},{d}]]",
        f"- Tracks: {track} (computed by the verifier from H and the layout)"
        + ("; general stabilizer code, ranked on the stabilizer board" if stab else ""),
        f"- Distance confidence: {conf_line}" + (" (Pauli weight, one side)" if stab else ""),
        f"- Local search depth: {assemble._depth_line(args)}",
    ]
    circ = doc.get("circuit")
    if circ:
        dc = circ["d_circ"]
        slug = os.path.splitext(os.path.basename(out))[0]
        lines.append(
            f"- Circuit tier: d_circ <= {min(dc['X']['value'], dc['Z']['value'])} "
            f"(X {dc['X']['value']}, Z {dc['Z']['value']}) at rounds "
            f"{circ['rounds']}, witness-backed, memory circuits under "
            f"`circuits/{slug}/`"
        )
    lines.append("")
    family_tag = doc.get("family") or args.family
    if family_tag:
        lines += [f"Family tag: {family_tag} (a self-declared filter, never used for ranking).", ""]
    # Checklist boxes are ticked only when the tool can vouch for them. The
    # construction box reflects whether --construction was given; the
    # equivalence box reflects the board dedup `qldpc submit` ran (see
    # _equivalence_box): ticked with the evidence when nothing matched,
    # otherwise left for a human, which the prose gate enforces.
    lines += [
        "### Checklist",
        box(True, "One JSON file under `codes/`, conforming to `schema/code.schema.json`"),
        box(True, "Distance witness(es) included for each reported side"),
        box(True, f"`python verify/qldpc_verify.py {rel_out}` passes locally"),
        box(True, f"`python verify/circuit_verify.py {rel_out}` passes locally") if circ else None,
        box(bool((args.construction or "").strip()), "Construction and references filled in under `provenance`")
        if (args.construction or "").strip()
        else None,
        _equivalence_box(getattr(args, "_dedup", None)),
        "",
        "### What frontier does this advance?",
        "(Computed by `qldpc submit` against the current board; review and edit.)",
    ]
    front = common.frontier_summary(doc, report, exclude=_self_entry_name(args.out, out))
    if front:
        lines += front
    else:
        lines += ["(Name the track and the cell it lands in, any entry it dominates, and on which axis.)"]
    if getattr(args, "_circuit_exemption", None):
        lines.append(
            f"- Circuit-frontier exception (issue #13536): an entry of its cell is at least as good on "
            f"(n, k, d, w), and {args._circuit_exemption}."
        )
    peers = getattr(args, "_d_only_peers", None) or []
    audit = getattr(args, "_peer_audit", None)
    if peers and audit:
        lines.append(
            f"- Gain over {', '.join(peers)} is on d alone; matched-depth "
            f"peer audit (`research/audits/leader_audit.py pair`): "
            f"{peer_audit.summary(audit)}"
        )
    depth = getattr(args, "_search_depth", None)
    if depth:
        import validate_candidate as vc

        text = vc.depth_sentence(depth)
        lines.append(f"- {text[0].upper()}{text[1:]}.")
    lines += [
        f"Score kd^2/n = {round(k * d * d / n, 3)}, max check weight {wmax}, "
        f"locality class {comp.get('locality_class', 'unknown')}.",
        "",
    ]
    if (args.construction or "").strip():
        lines += [f"Construction: {args.construction.strip()}", ""]
    if note_out:
        lines += [f"Research note: `{_repo_path(note_out)}`", ""]
    else:
        lines += ["(Optionally add a research note; see notes/TEMPLATE.md.)", ""]
    if repro and repro.get("written"):
        rel = _repo_path(repro["path"])
        lines.append(f"Reproduction manifest: `{rel}`, written from the recipe the candidate was staged with.")
        if repro.get("construction") == "applicable":
            slug = os.path.splitext(os.path.basename(rel))[0]
            lines.append(f"`./qldpc reproduce {slug} --construction` rebuilds the code from it.")
        lines.append("")
    # No draft footer: 'edit before requesting review' is itself a scaffolding
    # marker the prose check rejects. The reminder lives in the CLI output.
    return "\n".join(ln for ln in lines if ln is not None)


def write_pr_body(slug, body):
    """Stage the body where --open-pr and the manual path can both use it."""
    fd, path = tempfile.mkstemp(prefix=f"qldpc-pr-{slug}-", suffix=".md")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(body + "\n")
    return path


# submit command
AUTHOR_ENV = "QLDPC_AUTHOR"


def _github_login():
    """Return the authenticated GitHub login as ``@handle``, or None.

    ``QLDPC_AUTHOR`` lets a harness pin who it files for without relying on a
    local ``gh`` session; otherwise ask ``gh api user``.  This is only used
    when --authors was omitted, so an explicit co-author list is never
    rewritten by the environment.
    """
    env = os.environ.get(AUTHOR_ENV, "").strip()
    if env:
        return env if env.startswith("@") else f"@{env}"
    try:
        done = subprocess.run(
            ["gh", "api", "user", "--jq", ".login"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    login = (done.stdout or "").strip()
    if done.returncode == 0 and re.fullmatch(r"[A-Za-z0-9-]+", login):
        return f"@{login}"
    return None


def resolve_authors(authors, anonymous=False):
    """Resolve --authors, defaulting to the authenticated GitHub login.

    The author is the human/account responsible for the PR, not the model or
    harness that ran it.  A caller with no --authors gets its own GitHub
    login when one is available; otherwise the error names both ways forward.
    """
    values = list(authors or [])
    if not values and not anonymous:
        login = _github_login()
        if login:
            values = [login]
            print(f"  note: using --authors {login} from the authenticated GitHub login", file=sys.stderr, flush=True)
        else:
            raise SystemExit(
                "No --authors given and no authenticated GitHub login found. "
                "Pass --authors @yourhandle (or set QLDPC_AUTHOR), or --anonymous "
                "to submit without binding a GitHub account."
            )
    if not values:
        raise SystemExit(
            "--anonymous needs at least one author name in --authors; it only waives the @handle requirement."
        )
    return validate_authors(values, anonymous)


def validate_authors(authors, anonymous=False):
    """Return normalized authors or fail before producing an unbound record."""
    normalized = [str(author).strip() for author in authors]
    if any(not author for author in normalized):
        raise SystemExit(
            "Author values must not be empty or whitespace-only. Remove the "
            "empty value or replace it with a name or @handle."
        )
    malformed = [author for author in normalized if author.startswith("@") and HANDLE.fullmatch(author) is None]
    if malformed:
        values = ", ".join(repr(author) for author in malformed)
        raise SystemExit(
            f"Invalid author {values}. GitHub authors must use @yourhandle with letters, numbers, or hyphens only."
        )
    author_problems = attribution.authors_problems(normalized)
    if author_problems:
        author, why = author_problems[0]
        raise SystemExit(
            f"Invalid author {author!r}: {why}. Authors are the human account(s) "
            "responsible for the code; put the model in --model and the harness in --harness."
        )

    has_handle = any(HANDLE.fullmatch(author) for author in normalized)
    if has_handle and anonymous:
        raise SystemExit(
            "--anonymous cannot be combined with a GitHub @handle; remove "
            "--anonymous to keep the submission bound to that account."
        )
    if has_handle:
        return normalized

    if not anonymous:
        raise SystemExit(
            "No GitHub @handle found in --authors. Add @yourhandle (the @ is "
            "required), or pass --anonymous to confirm that the submission "
            "will not be bound to a GitHub account."
        )

    print(
        "  WARNING: no GitHub @handle was provided. This submission will be "
        "recorded as anonymous and will not be bound to a GitHub account.",
        flush=True,
    )
    return normalized


def dry_run_summary(doc, report, out, novelty=None):
    """Print a screen-sized preview of what submit would write.

    The parameters and score, the distance claim per side, the computed track
    cells, the frontier verdict, and the provenance the contributor chose.
    Replaces the old truncated JSON prefix, which never reached the fields a
    contributor actually wants to confirm (issue #637). ``novelty`` is what
    ``_frontier_check`` recorded: a dominated code is shown as one here, so a
    dry run read by eye says what the real run would refuse (issue #5700).
    """
    comp = report.get("computed", {})
    entry = common._entry_for(doc, report)
    dist = doc["distance"]
    per_side = []
    stab = doc.get("code_type") == "stabilizer"
    for side in ("P",) if stab else ("X", "Z"):
        s = dist.get(side, {})
        witness = "witness found" if s.get("witness") else "no witness"
        per_side.append(f"{side}: <= {s.get('value')} ({s.get('confidence')}, {witness})")
    track_cells = ", ".join(f"{LOCALITY_LABEL.get(L, L)} / {WEIGHT_LABEL.get(W, W)}" for L, W in cells(entry))
    lines = [
        f"  code         [[{doc['n']},{doc['k']},{dist['d']}]]"
        + ("  (general stabilizer code, stabilizer board)" if stab else ""),
        f"  score        kd^2/n = {entry['eff']}",
        f"  checks       max weight {entry['w']} ({comp.get('weight_class', '?')})",
        f"  locality     {comp.get('locality_class', 'unrestricted')}",
        f"  track cells  {track_cells or '(none computed)'}",
        f"  distance     d <= {dist['d']} (upper_bound)",
        "               " + "  |  ".join(per_side),
    ]
    if novelty is not None:
        doms, held = novelty.get("dominated_by") or [], novelty.get("ties") or []
        exemption = novelty.get("circuit_exemption") or {}
        if not doms and not held:
            where = "board-advancing: no entry in its track cell dominates or ties it"
        else:
            where = f"dominated by {', '.join(doms)}" if doms else f"its point is held by {', '.join(held)}"
            if novelty.get("revises_own_entry"):
                where = "revises its own entry; adds none to the board"
            elif exemption.get("exempt"):
                where += f"; filed because {exemption['reason']}"
            else:
                where = f"NOT board-advancing: {where}; the real run refuses this"
        lines.append(f"  frontier     {where}")
    circ = doc.get("circuit")
    if circ:
        dc = circ["d_circ"]
        slug = os.path.splitext(os.path.basename(out))[0]
        lines.append(
            f"  circuit      d_circ <= {min(dc['X']['value'], dc['Z']['value'])} "
            f"(X {dc['X']['value']}, Z {dc['Z']['value']}), rounds "
            f"{circ['rounds']} -> circuits/{slug}/memory_{{x,z}}.{{stim,dem}}"
        )
    prov = doc.get("provenance", {})
    for label, value in (
        ("authors", ", ".join(prov.get("authors", []))),
        ("family", doc.get("family")),
        ("model", prov.get("model")),
        ("construction", prov.get("construction")),
        ("notes", prov.get("notes")),
    ):
        if value:
            lines.append(f"  {label:<12} {value}")
    lines.append("  next         --json prints the full document; drop --dry-run to write")
    return "\n".join(lines)


def _claim_depth(args):
    """Return (trials, pair_depth) the submitted distance claim rests on.

    The RIS pass runs ``--trials`` per side; when the accelerator is built and
    ``--fast-trials`` is positive its pass is the deeper one, at pair depth 8
    (``build_submission``). A peer audit read shallower than this is an
    instrument artifact, not a distance difference (AUTORESEARCH.md 5b).
    """
    ladder = getattr(args, "_ladder", None) if getattr(args, "no_deep", False) else None
    if ladder:
        # the claim rests on the draft's ladder; its pair depth is not recorded
        return min(rec["survived_samples"] for rec in ladder.values()), None
    trials = int(getattr(args, "trials", 0) or 0)
    fast = int(getattr(args, "fast_trials", 0) or 0)
    if hd._fast is not None and fast > 0:
        return max(trials, fast), 8
    return trials, None


def _run_depth(args):
    """Return the samples this run's own search spent on every side, or None.

    The RIS pass runs ``--trials`` per side unless the witnesses are reused
    from the draft; the accelerator pass runs ``--fast-trials`` on both
    sides when it is built. ``--no-deep`` runs no search. Every witness the
    document keeps survived this whole search: one the search found itself
    is the lightest it saw, and one it kept from the draft was not beaten.
    """
    if args is None or getattr(args, "no_deep", False):
        return None
    ran = []
    if not getattr(args, "reuse_witnesses", False):
        ran.append(int(getattr(args, "trials", 0) or 0))
    fast = int(getattr(args, "fast_trials", 0) or 0)
    if hd._fast is not None and fast > 0:
        ran.append(fast)
    return max(ran) if ran and max(ran) > 0 else None


def _candidate_depth(doc, args):
    """Return the claim's search depth for the submit comparison, or None.

    The gate's rule (``validate_candidate.search_depth``) reads only the
    document, and the document cannot always carry what this run searched:
    ``witness_provenance`` requires an @handle in ``found_by``, so a run
    whose authors are all plain names writes no block, and a draft witness
    whose block was dropped as schema-invalid has none for the accelerator
    pass to raise. Reading the document alone then labels a claim
    "shallow" right after a run of millions of trials (review of #10759).
    So each side counts the larger of what its block records and what this
    run searched, and the claim is the least over the sides. With a block
    on every side and an accelerator pass this is the gate's reading, since
    that pass already raises each block to its budget (``_bump_survived``).
    """
    import validate_candidate as vc

    run = _run_depth(args)
    if run is None:
        return vc.search_depth(doc)
    dist = (doc or {}).get("distance") or {}
    depths = []
    for side in ("X", "Z", "P"):
        block = dist.get(side)
        if not isinstance(block, dict):
            continue
        wp = block.get("witness_provenance")
        rec = wp.get("survived_samples") if isinstance(wp, dict) else None
        rec = rec if isinstance(rec, int) and not isinstance(rec, bool) else 0
        depths.append(max(rec, run))
    return min(depths) if depths else None


def _search_depth_comparison(doc, report, args=None):
    """Return the gate's search-depth comparison for this claim, or None.

    One implementation, the gate's (``verify/validate_candidate.py``, issue
    #8884 point 4): the covered peers are the entries this claim beats on
    more than d alone -- a tie on d, or an exceeded d, with a gain elsewhere
    (point 1) -- selected by ``frontier.novelty``'s beaten list, the mirror
    of the gate's novelty block over the board rows this CLI already loads,
    and read through ``validate_candidate.depth_peer_rows``. The candidate
    depth is ``_candidate_depth``: the document's own record, the gate's
    rule, except that a side whose block cannot record this run's search
    (no @handle author, or a dropped draft block) counts what the run
    searched, so the body does not call a deep run shallow. A peer whose
    file cannot be read counts as recording no depth rather than vanishing.
    ``submit`` never runs the gate itself, so there is no verdict to read
    the block from; feeding the gate's helpers the same-shaped rows is what
    keeps one implementation without a second board scan.
    """
    import validate_candidate as vc

    me = common._entry_for(doc, report)
    if me.get("w") is None or me["d"] <= 1:
        return None
    board = common._load_board_entries()
    novelty = frontier.novelty(me, board)
    if not novelty["board_advancing"]:
        return None
    # novelty's beaten list names entries by descriptor; the rows themselves
    # are the board rows above, recovered by slug (peer_audit.peer_slug is
    # the descriptor parser the audit blockers already read them with)
    by_slug = {b.get("slug"): b for b in board if b.get("slug")}
    beaten = []
    for desc, gains in novelty["beaten"]:
        entry = by_slug.get(peer_audit.peer_slug(desc))
        if entry is None:
            continue
        row = dict(entry)  # board rows are shared and read-only; never annotate them
        row["search_depth"] = None
        if gains != ["d"] and row.get("d", 0) > 1:
            try:
                with open(os.path.join(common._ROOT, "codes", row["slug"] + ".json"), encoding="utf-8") as f:
                    row["search_depth"] = vc.search_depth(json.load(f))
            except (OSError, ValueError, KeyError, TypeError):
                pass
        beaten.append((row, gains))
    return vc.depth_comparison(_candidate_depth(doc, args), vc.depth_peer_rows(beaten))


def _peer_audit_check(doc, report, args, res, slug):
    """Refuse a d-only gain that carries no matched-depth peer audit (issue #4236).

    The rule and the record are ``research/kit/peer_audit.py``'s, shared with
    ``research/kit/promote.py`` so the two packaging paths cannot drift. The
    peers are the board entries the gate would name as ``d_only_peers``: same
    board, a cell no looser than the candidate's, the same n, k, and max check
    weight, and a lower claimed d. Returns an exit code; 0 means proceed. A dry
    run reports what the real run would refuse and proceeds, since the dry
    run is how the document to audit is obtained.
    """
    args._search_depth = res["search_depth"] = _search_depth_comparison(doc, report, args)
    if args._search_depth:
        import validate_candidate as vc

        print(f"  {vc.depth_sentence(args._search_depth)}")
    peers = peer_audit.d_only_peers(common._entry_for(doc, report), common._load_board_entries())
    audit = None
    path = getattr(args, "peer_audit", "") or ""
    if path:
        try:
            audit = peer_audit.load_audit(path)
        except peer_audit.PeerAuditError as e:
            print(f"\n{e}")
            res["error"] = {"stage": "peer-audit", "message": str(e)}
            return 1
    args._d_only_peers, args._peer_audit = peers, audit
    res["d_only_peers"] = list(peers)
    res["peer_audit"] = (
        None
        if audit is None
        else {
            "path": path,
            "decision": audit.get("decision"),
            "trials": audit.get("trials"),
            "seeds": audit.get("seeds"),
            "pair_depth": audit.get("pair_depth"),
            "peers": audit.get("peers"),
        }
    )
    if not peers:
        if audit is not None:
            print(
                "  note: --peer-audit given, but no board entry is beaten on d "
                "alone; the audit is recorded in the result and not required"
            )
        return 0
    trials, pair_depth = _claim_depth(args)
    staged = None
    if audit is None and not args.dry_run:
        # the pair command needs a submission-shaped file; stage the verified
        # document where the kit stages candidates (gitignored), so the
        # refusal names a path that exists
        staged = coordination.unique_path(os.path.join(coordination.staging_dir(), f"{slug}.json"), doc)
        with open(staged, "w", encoding="utf-8", newline="\n") as f:
            f.write(canonical_code_json(doc))
    problems = peer_audit.blockers(
        peers,
        audit,
        required_trials=trials,
        required_pair_depth=pair_depth,
        candidate_path=staged or "<the verified document; --dry-run --json prints it under doc>",
        attach="re-run submit with --peer-audit <that file>",
    )
    if not problems:
        print(
            f"  OK  gain over {', '.join(peers)} is on d alone and the "
            f"matched-depth peer audit covers it: {peer_audit.summary(audit)}"
        )
        return 0
    if args.dry_run:
        res["would_refuse"] = problems
        print("\n--dry-run: the real run would be refused on the peer audit:")
        for p in problems:
            print(f"  {p}")
        return 0
    print("\nsubmission refused; nothing written to the board:")
    for p in problems:
        print(f"  {p}")
    if staged:
        print(f"  the verified document was staged at {staged} for the audit")
        res["staged"] = staged
    hint = (
        f"Run: {peer_audit.pair_command(staged or '<candidate>.json', trials=trials, pair_depth=pair_depth)}, "
        f"then re-run submit with --peer-audit peer-audit.json"
    )
    res["error"] = {"stage": "peer-audit", "message": "; ".join(problems), "hint": hint}
    return 1


def _code_axes_doc(doc):
    n, k = doc["n"], doc["k"]
    dist = doc.get("distance") or {}
    d = dist.get("d")
    if d is None and isinstance(dist.get("X"), dict):
        d = dist["X"].get("value")
    d = int(d)
    checks = doc.get("checks") or {}
    if "S" in checks:
        w = max(len(set(s.get("X", [])) | set(s.get("Z", []))) for s in checks["S"])
    elif "X" in checks:
        w = max({*(len(r) for r in checks["X"]), *(len(r) for r in checks["Z"])})
    else:
        w = None
    return n, k, d, int(w) if w is not None else None


def _same_code_doc(new, old):
    return new.get("checks") == old.get("checks")


def _strictly_improves_doc(new, old):
    n_n, k_n, d_n, w_n = _code_axes_doc(new)
    n_o, k_o, d_o, w_o = _code_axes_doc(old)
    if w_n is None or w_o is None:
        return False
    return (
        n_n <= n_o and k_n >= k_o and d_n >= d_o and w_n <= w_o and (n_n < n_o or k_n > k_o or d_n > d_o or w_n < w_o)
    )


def _compare_status_doc(new, old):
    if _strictly_improves_doc(new, old):
        return "strictly better"
    if _strictly_improves_doc(old, new):
        return "strictly worse"
    return "lateral"


def _may_overwrite(new, old):
    """Report whether ``new`` may replace ``old`` in place: the same checks, n, k and w, at d no higher."""
    if not _same_code_doc(new, old):
        return False
    (n_n, k_n, d_n, w_n), (n_o, k_o, d_o, w_o) = _code_axes_doc(new), _code_axes_doc(old)
    return (n_n, k_n, w_n) == (n_o, k_o, w_o) and d_n <= d_o


def _suggested_slug_doc(slug, out_dir):
    for letter in "bcdefghijklmnopqrstuvwxyz":
        cand = f"{slug}-{letter}.json"
        if not os.path.exists(os.path.join(out_dir, cand)):
            return f"{slug}-{letter}"
    i = 2
    while os.path.exists(os.path.join(out_dir, f"{slug}-{i}.json")):
        i += 1
    return f"{slug}-{i}"


def _revision_check(doc, report, args, res, slug=None):
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
    if slug is None:
        slug = getattr(args, "slug", "") or f"{n}-{k}-{d}"
    out_dir = args.out
    code_path = os.path.join(out_dir, f"{slug}.json")
    if not os.path.exists(code_path):
        res["revision"] = {"is_revision": False, "is_overwrite": False}
        res["is_revision"] = False
        res["is_overwrite"] = False
        return 0
    try:
        with open(code_path, encoding="utf-8") as fh:
            old_doc = json.load(fh)
    except (OSError, ValueError):
        res["revision"] = {"is_revision": True, "is_overwrite": True, "unreadable": True}
        return 0
    old_slug = os.path.basename(code_path)
    same = _same_code_doc(doc, old_doc)
    allowed = _may_overwrite(doc, old_doc)
    status = _compare_status_doc(doc, old_doc)
    res["revision"] = {
        "is_revision": True,
        "is_overwrite": True,
        "existing": code_path,
        "same_code": same,
        "comparison": status if same else "distinct code",
        "strictly_better": allowed,
    }
    res["is_revision"] = True
    res["is_overwrite"] = True
    res["overwrites"] = code_path
    res["overwritten_entry"] = code_path
    res["revision_status"] = status if same else "distinct code collides"
    res["comparison"] = status if same else "distinct code collides"
    if allowed:
        return 0
    if not same and getattr(args, "auto_slug", False):
        # A distinct code whose (n, k, d) an entry already holds is a new entry
        # under the next free suffix, the convention the board already uses
        # (32-14-4-b); refusing it only to be re-run with the suffix the
        # refusal itself names cost a batch six of nine codes (issue #7698).
        suggested = _suggested_slug_doc(slug, out_dir)
        args.slug = suggested
        res["slug"] = suggested
        res["revision"]["auto_slug"] = suggested
        res["is_revision"] = False
        res["is_overwrite"] = False
        print(f"  slug {slug} is taken by a different code; filing as {suggested}")
        return 0
    if not same:
        suggested = _suggested_slug_doc(slug, out_dir)
        problems = [
            f"{code_path} overwrites existing entry {old_slug}; "
            f"new version is {status}; does not advance over the "
            f"version it replaces; distinct code collides with the "
            f"existing entry; file it as a suffixed slug "
            f"({suggested}) instead of overwriting (re-run with "
            f"--slug {suggested})"
        ]
    else:
        problems = [
            f"{code_path} overwrites existing entry {old_slug}; "
            f"new version is {status}; does not advance over the "
            f"version it replaces (re-run with --slug "
            f"{_suggested_slug_doc(slug, out_dir)} to file it as a "
            f"new entry)"
        ]
    if args.dry_run:
        res.setdefault("would_refuse", []).extend(problems)
        print("\n--dry-run: the real run would be refused as a revision/overwrite:")
        for p in problems:
            print(f"  {p}")
        return 0
    print("\nsubmission refused; nothing written to the board:")
    for p in problems:
        print(f"  {p}")
    res["error"] = {
        "stage": "revision",
        "class": "revision",
        "message": "; ".join(problems),
        "hint": "re-run with --slug %s" % _suggested_slug_doc(slug, out_dir),
    }
    return 1


def _bounds_check(doc, report, args, res):
    """Refuse a distance claim counting rules out or makes implausible.

    The rule is ``research/kit/bounds.py``'s, shared with
    ``research/kit/promote.py``: a claim past the quantum Singleton bound is
    refuted and refused whatever is passed; one past the nondegenerate Hamming
    bound, or a non-exact one far above the Gilbert-Varshamov reference, is
    refused unless ``--allow-implausible-distance``; a suspect one is printed as
    a note. The claim read is the distance this run earned, the one the entry
    will carry. Returns an exit code; 0 means proceed. A dry run reports what
    the real run would refuse and proceeds.
    """
    entry = common._entry_for(doc, report)
    claim = bounds.claim_of(doc)
    exact = bool(claim and claim[4])
    try:
        rec = bounds.screen(entry["n"], entry["k"], entry["d"], entry.get("code_type"), exact=exact)
    except ValueError:
        return 0
    res["bounds"] = rec
    allowed = bool(getattr(args, "allow_implausible_distance", False))
    problems = bounds.blockers(rec, allowed=allowed, attach=f"re-run submit with {bounds.FLAG} to file it anyway")
    if not problems:
        for line in bounds.warnings(rec):
            print(f"  note: {line}")
        return 0
    if args.dry_run:
        res.setdefault("would_refuse", []).extend(problems)
        print("\n--dry-run: the real run would be refused on its claimed distance:")
        for p in problems:
            print(f"  {p}")
        return 0
    print("\nsubmission refused; nothing written to the board:")
    for p in problems:
        print(f"  {p}")
    res["error"] = {
        "stage": "bounds",
        "message": "; ".join(problems),
        "hint": "re-measure the distance deeper"
        + ("" if rec["status"] == "refuted" else f", or re-run submit with {bounds.FLAG}"),
    }
    return 1


def _frontier_check(doc, report, args, res):
    """Refuse a code an entry in its track cell dominates or ties (AGENTS.md, The motto).

    The gate labels novelty and never refuses on it: ``passed`` certifies a
    valid code and ``board_advancing`` a frontier one. This path writes the
    frontier claim into a PR body, so this is where the label is a condition
    (issue #5700). The rule is ``research/kit/frontier.py``'s, shared with
    ``research/kit/promote.py``; the board is the one the site sees, the same
    rows the peer audit and the body's frontier section read. A tie on all of
    (n, k, d, w) is refused as a dominated code is (issue #13536), and so is a
    code that smaller entries match side by side. There is no
    opt-in: filing either as a non-frontier record is a maintainer's decision
    made outside this path. Two cases are not refused: the same code written
    over its own entry, which adds nothing to the board, and a code whose
    circuits advance the circuit frontier (``frontier.circuit_exemption``).
    The circuits do not exist yet here, so a run that asked for them and could
    qualify proceeds, and ``_circuit_exemption_check`` decides once they do.
    Returns an exit code; 0 means proceed. A dry run reports what the real run
    would refuse and proceeds, as the peer audit's does.
    """
    entry = {**common._entry_for(doc, report), "geometry": frontier.geometry_of(doc)}
    res["entry"] = entry  # the row the rule read: n, k, d, w, and the cell (submit-batch reads it back)
    board = common._load_board_entries()
    doms = frontier.dominators(entry, board)
    ties_list = frontier.ties(entry, board)
    args._ties = list(ties_list)
    pieces = () if doms or ties_list else frontier.side_by_side(entry, board, common._ROOT)
    args._pieces = pieces
    res["novelty"] = {
        "board_advancing": not doms,
        "dominated_by": list(doms),
        "ties": list(ties_list),
        "side_by_side": [p["slug"] for p in pieces],
    }
    problems = frontier.blockers(doms, not doms, ties_list, pieces)
    if not problems and getattr(args, "open_pr", False) and not (res.get("revision") or {}).get("same_code"):
        # nothing in this checkout holds it; main may have moved since (its pull request is judged there)
        problems = live_problems(entry, live_board(), may_have_circuits=not args.no_circuit)
        return _refuse_frontier(problems, args, res) if problems else 0
    if not problems:
        return 0
    if _revises_own_entry(args, res):
        res["novelty"]["revises_own_entry"] = True
        return 0
    if not args.no_circuit and frontier.circuit_exemption(entry, board, entry["d"], pieces=pieces)[0]:
        args._frontier_problems = problems
        return 0
    return _refuse_frontier(problems, args, res)


_LIVE = {}  # root -> the last live_board, whose reads the next one keeps if main has not moved


def live_board(root=None):
    """Return main's board as it is now (``check_frontier.BaseBoard``), or None with a warning when it cannot be read.

    CI judges a pull request against the canonical repository's main, so that
    is what is fetched, whatever ``--base-ref`` names and however old the
    checkout is. A fork cloned without an upstream remote is served by URL.
    """
    root = root or common._ROOT
    try:
        remotes = common.git_remotes(root)
        named = [name for name, url in remotes.items() if common.CANONICAL in url]
        if named:
            base = f"{'upstream' if 'upstream' in named else named[0]}/main"
            check_frontier.fetch_base(root, base)
        elif any("qldpc-challenge" in url for url in remotes.values()):
            base = "refs/qldpc/main"
            check_frontier.fetch_ref(root, f"https://github.com/{common.CANONICAL}.git", "main", base)
        else:
            return None  # not a clone of the challenge: there is no main to ask
        _LIVE[root] = check_frontier.BaseBoard(root, base, _LIVE.get(root))
        return _LIVE[root]
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        detail = str(getattr(e, "stderr", None) or e).strip()
        print(f"  warning: main's board could not be read ({detail}); CI will compare this code with it")
        return None


def live_problems(row, board, *, doc=None, may_have_circuits=False):
    """Return why CI would refuse this code on main's board now; none when the board could not be read.

    A run that will still attach circuits is judged as if they were the best
    possible, and again with the real ones when its pull request is opened.
    """
    if board is None:
        return []
    row = {**row, "d_circ": row["d"] if may_have_circuits else row.get("d_circ")}
    return [f"on main now, {m}" for m in board.refusals(row, doc)]


def note_problem(args):
    """Return why CI would refuse the note this run ships with a new entry, or "" when it can pass.

    Asked before a search is spent. With no --note-file the note is generated
    from what the run records, and without a search budget that says nothing
    about how the code was found, which verify/check_notes.py refuses. A
    written note is read by the prose pre-flight, where the slug is known.
    """
    if getattr(args, "note_file", "") or assemble.search_budget_from_args(args):
        return ""
    return (
        "a new entry needs a note that says how the code was found (verify/check_notes.py): pass "
        "--note-file (--note-dir in a batch), or to submit, record the search with the --budget-* flags "
        "for the generated note to state"
    )


def _declared_frontier_check(coords, draft, args, res):
    """Ask main's board about the declared distance, before a search is spent; returns an exit code.

    Only for a run that opens a pull request, and only when the draft declares
    a distance and any layout is in it: the search can lower the distance but
    never raise it, so a code refused here is refused after the search too.
    """
    if not args.open_pr or args.dry_run or args.coords or not isinstance(draft, dict) or not draft.get("checks"):
        return 0
    if not (draft.get("distance") or {}).get("d") or (coords is not None and "locality" not in draft):
        return 0
    try:
        row = check_frontier.row_of(draft, f"{draft['n']}-{draft['k']}-{draft['distance']['d']}")
        problems = live_problems(row, live_board(), doc=draft, may_have_circuits=not args.no_circuit)
    except (KeyError, TypeError, ValueError, IndexError):
        return 0  # a draft that cannot be read here is judged once it is built
    return _refuse_frontier(problems, args, res) if problems else 0


def _revises_own_entry(args, res):
    """Report whether this run writes the same code over its own board entry, which adds no entry."""
    revision = res.get("revision") or {}
    existing = revision.get("existing")
    return bool(
        existing
        and revision.get("same_code")
        and revision.get("strictly_better")
        and _self_entry_name(args.out, existing)
    )


def _circuit_exemption_check(doc, args, res):
    """Settle a frontier refusal that waited for the circuits; returns an exit code, 0 to proceed."""
    problems = getattr(args, "_frontier_problems", None)
    if not problems:
        return 0
    exempt, reason = frontier.circuit_exemption(
        res["entry"], common._load_board_entries(), frontier.effective_d_circ(doc), pieces=args._pieces
    )
    res["novelty"]["circuit_exemption"] = {"exempt": exempt, "reason": reason}
    if exempt:
        args._circuit_exemption = reason
        print(f"  frontier: held on (n, k, d, w), filed because {reason}")
        return 0
    return _refuse_frontier([f"{p}; no circuit-frontier exception: {reason}" for p in problems], args, res)


def _refuse_frontier(problems, args, res):
    """Print and record a frontier refusal; a dry run records it under ``would_refuse`` and returns 0."""
    if args.dry_run:
        res.setdefault("would_refuse", []).extend(problems)
        print("\n--dry-run: the real run would be refused as not board-advancing:")
        for p in problems:
            print(f"  {p}")
        return 0
    print("\nsubmission refused; nothing written to the board:")
    for p in problems:
        print(f"  {p}")
    res["error"] = {
        "stage": "frontier",
        "message": "; ".join(problems),
        "hint": "a dominated code, or one at an occupied point, is refused; there is no opt-in",
    }
    return 1


def _fmt_hours(h):
    """Format a number of hours for the note: 2 significant figures, no trailing zeros."""
    return f"{float(h):.2g}" if float(h) < 10 else f"{float(h):.0f}"


def note_stub(doc, report, args, slug, *, placeholders=True, repro_manifest=None):
    """Return the Markdown of the note stub ``qldpc submit`` stages without --note-file.

    Every section of notes/TEMPLATE.md is present, seeded from what the run
    already knows (issue #7384): the header's one-line description from
    --name, then the construction text; the track cell the verifier computed;
    the search budget the --budget-* flags or --budget-json recorded under
    provenance.search_budget (candidates screened, RIS trials per side, the
    harness, compute, model tokens) in "What was searched"; and the witness
    ladder of each side (the found weight, the samples it was found at and
    survived, the tool and seeds) in "Evidence trail". What the run cannot
    know stays a TODO line, so the author edits measured numbers instead of
    writing them from scratch, and a TODO left in is visible at review.

    ``repro_manifest`` is the record of the ``repro/<slug>.json`` this run
    wrote from the candidate's recipe (``res["repro"]``); when its
    construction stage replays the recipe, "Reproduction" names it in place
    of the line that says nothing rebuilds the code.

    With ``placeholders=False`` (``--stub-note``) each of those lines says
    instead that the run did not record it, so the note is honest, carries no
    scaffolding the prose check refuses, and a batch submission with no
    written note can file (issue #7698). The data lines are the same either
    way.
    """
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]

    def todo(text, unrecorded):
        return f"TODO: {text}" if placeholders else unrecorded

    prov = doc.get("provenance") or {}
    comp = (report or {}).get("computed") or {}
    construction = (prov.get("construction") or getattr(args, "construction", "") or "").strip()
    name = (getattr(args, "name", "") or "").strip()
    if name and name != f"[[{n},{k},{d}]]":
        headline = name
    elif construction and construction != "contributed via qldpc submit":
        headline = construction.split(". ")[0].split("; ")[0][:90].rstrip(" .")
    else:
        headline = "submitted via qldpc submit"
    blank = "TODO" if placeholders else "not recorded"
    family = doc.get("family") or (getattr(args, "family", "") or "").strip() or blank
    model = (prov.get("model") or "").strip() or blank
    harness = (prov.get("harness") or "").strip() or blank
    authors = " ".join(prov.get("authors") or getattr(args, "authors", []) or []) or blank
    w = comp.get("max_check_weight")
    if w is None:
        rows = [r for side in ("X", "Z") for r in ((doc.get("checks") or {}).get(side) or [])]
        w = max((len(r) for r in rows), default=blank)
    cell = ""
    if comp.get("weight_class") and comp.get("locality_class"):
        cell = f"Track cell as the verifier computed it: {comp['weight_class']} x {comp['locality_class']}.\n"

    # What was searched: the recorded budget, one sentence per figure.
    budget = prov.get("search_budget") or {}
    searched = []
    if budget.get("candidates_screened") is not None:
        searched.append(f"{int(budget['candidates_screened']):,} candidates were built and screened before this one.")
    if budget.get("ris_trials_per_side") is not None:
        searched.append(f"Screening ran to {int(budget['ris_trials_per_side']):,} RIS trials per side at the deepest.")
    if budget.get("tool"):
        searched.append(f"Search harness: {budget['tool']}.")
    compute = []
    if budget.get("cpu_hours") is not None:
        compute.append(f"{_fmt_hours(budget['cpu_hours'])} CPU core-hours")
    if budget.get("gpu_hours") is not None:
        compute.append(f"{_fmt_hours(budget['gpu_hours'])} GPU-hours")
    if budget.get("wall_clock_hours") is not None:
        compute.append(f"{_fmt_hours(budget['wall_clock_hours'])} h of wall clock")
    if compute:
        searched.append("Compute: " + ", ".join(compute) + ".")
    if budget.get("llm_tokens"):
        toks = ", ".join(f"{m} {int(t):,}" for m, t in sorted(budget["llm_tokens"].items()))
        searched.append(f"Model tokens: {toks}.")
    if budget.get("notes"):
        searched.append(f"Budget notes: {budget['notes']}")
    searched.append(
        todo(
            "the constructions tried, the sweep's parameter ranges, the screening method, and the seeds.",
            "The constructions tried, the sweep's parameter ranges, the screening method, and the seeds were "
            "not recorded by the submitting run.",
        )
        if searched
        else todo(
            "constructions, sweep sizes, screening method, trial counts, seeds.",
            "The submitting run recorded no search budget: constructions, sweep sizes, screening method, trial "
            "counts, and seeds are not available.",
        )
    )

    # Evidence trail: the witness ladder per side, from the document itself.
    evidence = []
    exact = False
    for side, rec in (doc.get("distance") or {}).items():
        if not isinstance(rec, dict) or "value" not in rec:
            continue
        conf = rec.get("confidence", "upper_bound")
        exact = exact or conf == "exact"
        line = f"{side} side: d_{side} {'=' if conf == 'exact' else '<='} {rec['value']} ({conf})"
        wit = rec.get("witness")
        if isinstance(wit, list) and wit:
            line += f"; lightest logical found has weight {len(wit)}"
        wp = rec.get("witness_provenance") or {}
        found, survived = wp.get("found_at_samples"), wp.get("survived_samples")
        if found is not None:
            line += f", found at {int(found):,} samples"
            if survived is not None:
                line += f" and survived {int(survived):,}"
        if wp.get("tool"):
            seeds = f", seeds {', '.join(str(x) for x in wp['seeds'])}" if wp.get("seeds") else ""
            line += f" ({wp['tool']}{seeds})"
        evidence.append(line + ".")
    evidence.append(
        f"The claim d = {d} is certified exact."
        if exact
        else f"The claim d = {d} is a witness-backed upper bound, not an exact value."
    )
    evidence.append(
        todo(
            "near-miss candidates that collapsed under the same ladder, with their trial counts.",
            "Near-miss candidates that collapsed under the same ladder were not recorded.",
        )
    )

    tools = f"Authors: {authors}. Model: {model}. Harness: {harness}. Max check weight: {w}."
    if budget.get("tool"):
        tools += f" Search harness: {budget['tool']}."
    else:
        tools += "\n" + todo(
            "tooling used (kit modules, accelerators, decoders).",
            "The tooling used (kit modules, accelerators, decoders) was not recorded beyond what provenance says.",
        )
    repro = (
        f"Construction: {construction}.\n" if construction and construction != "contributed via qldpc submit" else ""
    )
    if repro_manifest and repro_manifest.get("construction") == "applicable":
        # the manifest submit wrote from the candidate's kit recipe: its construction stage replays the recipe
        repro += (
            f"`repro/{slug}.json` records the recipe the code was built from; "
            f"`./qldpc reproduce {slug} --construction` rebuilds H_X and H_Z from it with research/kit/rebuild.py "
            "and compares fingerprints.\n"
        )
    else:
        repro += todo(
            "exact parameters or a committed script path to rebuild H_X and H_Z.",
            "No committed script rebuilds H_X and H_Z beyond the construction text and the matrices in the entry.",
        )

    return (
        f"# [[{n},{k},{d}]] \u2014 {headline}\n\n"
        "## Direction & hypothesis\n\n"
        f"Family: {family}. Construction: {construction or blank}.\n"
        f"{cell}"
        + todo(
            "why this cell and this construction looked like an opening.",
            "Why this cell and this construction looked like an opening was not recorded by the submitting run.",
        )
        + "\n\n"
        "## What was searched\n\n" + "\n".join(searched) + "\n\n"
        "## Evidence trail\n\n" + "\n".join(evidence) + "\n\n"
        "## Dead ends\n\n"
        + todo(
            "families or approaches that screened well and collapsed, with numbers.",
            "Families or approaches that screened well and collapsed were not recorded.",
        )
        + "\n\n"
        "## Tools\n\n" + tools + "\n\n"
        "## Reproduction\n\n" + repro + "\n"
    )


def _mint_trivial_cert(doc, slug, certs_dir=None):
    """Write certs/<slug>.json with the trivial lower bound d >= 2 and return its path, or None.

    The bound is exact linear algebra (no weight-1 logical exists), minted by
    research/certs/trivial_bound.py in the shape the certification tier
    already commits, so every new d > 1 entry lands as an interval rather
    than fully unbounded (issue #7632). An entry at d = 1, an existing
    certificate, or a weight-1 logical (which contradicts the claim and is
    reported) each leave the certificate unwritten.
    """
    if int(doc["distance"]["d"]) < 2:
        return None
    certs_dir = certs_dir or os.path.join(common._ROOT, "certs")
    path = os.path.join(certs_dir, f"{slug}.json")
    if os.path.exists(path):
        return None
    here = os.path.join(common._ROOT, "research", "certs")
    if here not in sys.path:
        sys.path.insert(0, here)
    import trivial_bound

    try:
        cert = trivial_bound.trivial_certificate(doc)
    except trivial_bound.Contradiction as found:
        print(f"  note: no trivial certificate: {found}; the claimed distance is contradicted")
        return None
    trivial_bound.write_certificate(cert, path)
    print(f"  wrote {path} (d >= 2 by exact linear algebra, issue #7632)")
    return path


def _recipe_manifest(doc, slug, args, out, res, *, write=True):
    """Write ``repro/<slug>.json`` from the candidate's kit recipe, as research/kit/promote.py does; return its path.

    A candidate staged by ``research/kit/submit.save_submission(..., spec=...)``
    carries its spec in the ``<stem>.recipe.json`` sidecar. With one, the
    manifest is written by the kit's own ``write_repro_manifest`` into the
    ``repro/`` beside the ``--out`` directory (the repository's ``repro/`` for
    its ``codes/``), bound to the entry just written by ``artifact_sha256``;
    its construction stage replays the recipe with research/kit/rebuild.py,
    which is what ``./qldpc reproduce --construction`` runs. The recipe is
    first held to promote.py's ``recipe_blockers`` (the constructor resolves,
    no parameter names gitignored or uncommitted files, the recipe rebuilds
    this code) and the written manifest to ``schema/reproduction.schema.json``.
    A recipe either refuses writes no manifest: the entry is filed as one with
    no recipe is, and ``res["repro"]`` says why. With no sidecar nothing
    happens and None is returned. ``write=False`` (--dry-run) makes the same
    checks and returns the path it would write.
    """
    code = str(getattr(args, "code", "") or "")
    if not code.endswith(".json"):
        return None
    import promote  # research/kit; loaded only for a candidate that may carry a recipe
    import submit as kit_submit  # research/kit/submit.py, the module that writes the sidecar

    spec = promote.read_recipe(code)
    if spec is None:
        return None
    path = os.path.join(os.path.dirname(os.path.abspath(args.out)), "repro", f"{slug}.json")
    info = {
        "path": path,
        "recipe": kit_submit.recipe_path(code),
        "construction": promote.construction_stage(spec)["status"],
        "written": False,
    }
    res["repro"] = info
    problems = promote.recipe_blockers(spec, doc, root=common._ROOT)
    if problems:
        info["problems"] = problems
        print(f"  note: no {_repo_path(path)} written; the candidate's recipe cannot be committed as one:")
        for problem in problems:
            print(f"    - {problem}")
        return None
    if not write:
        print(f"  --dry-run: would write {path} from the candidate's recipe ({info['construction']})")
        return path
    promote.write_repro_manifest(doc, slug, spec, repro_dir=os.path.dirname(path), artifact_path=out)
    problems = promote.validate_repro_manifest(path)
    if problems:
        os.remove(path)
        info["problems"] = problems
        print(f"  note: {_repo_path(path)} did not validate against schema/reproduction.schema.json; not written:")
        for problem in problems:
            print(f"    - {problem}")
        return None
    info["written"] = True
    print(f"  wrote {path} from the candidate's recipe (construction stage {info['construction']})")
    return path


def _verify_reusing_gate(doc, args, draft, res):
    """Return ``verify(doc, refute=True)``, reusing a fresh gate verdict's refutation (issue #9071).

    Only under ``--no-deep`` with a JSON draft whose ``coordination.py gate``
    verdict ``coordination.reusable_refutation`` accepts; every other check
    still runs on ``doc``. ``res["gate_reused"]`` names the record used.
    """
    res["gate_reused"] = None
    ref = None
    if getattr(args, "no_deep", False) and isinstance(draft, dict) and str(args.code).endswith(".json"):
        ref, reuse = coordination.reusable_refutation(args.code, draft, doc)
        if reuse and ref is None:
            res["gate_reuse_ignored"] = reuse
            print(f"  recorded gate verdict not reused: {reuse}", flush=True)
    if ref is None:
        return verify(doc, refute=True)
    report = verify(doc, refute=False)
    if "d" in report["earned_distance"]:
        detail = f"{ref['detail']}; reused from {os.path.basename(reuse['verdict'])}"
        report["checks"].append({"check": "distance_not_refuted", "ok": True, "detail": detail})
        res["gate_reused"] = reuse
        print(f"  refutation reused from {reuse['verdict']} (same content and verifier pin)", flush=True)
    return report


def cmd_submit(args):
    # refused before anything is read or searched (issue #8375)
    title_error = pr_title_problem(args.pr_title) if getattr(args, "pr_title", "") else None
    if title_error:
        raise SystemExit(title_error)
    if getattr(args, "quick", False):
        # The explicit fast path: no gate pre-RIS stages and no accelerator
        # pass. The depth line in the PR body records that the claim was not
        # deep-gated; --no-deep is the other explicit reuse mode.
        args.no_structural = True
        args.fast_trials = 0
        print(
            "  --quick: explicit fast path; skipping the gate's deep pre-RIS stages and the accelerator "
            "pass (the claim is not deep-gated)",
            flush=True,
        )
    elif getattr(args, "no_structural", False):
        print(
            "  --no-structural: explicit fast path; skipping the gate's pre-RIS stages (the claim is not deep-gated)",
            flush=True,
        )
    elif (
        getattr(args, "dry_run", False)
        and not getattr(args, "deep_gate", False)
        and not getattr(args, "no_deep", False)
    ):
        print(
            "  --dry-run: skipping the gate's pre-RIS stages for iteration (pass --deep-gate for the gated "
            "preview); the claim is not deep-gated",
            flush=True,
        )
    res = common._result(args)
    res["stage"] = "build"
    args.authors = resolve_authors(args.authors, args.anonymous)
    if args.no_circuit and (args.circuits or getattr(args, "circuit", False)):
        raise SystemExit(f"--no-circuit and {'--circuits' if args.circuits else '--circuit'} contradict each other")
    # Code tier only unless asked: the circuit search runs to its cap on each basis, about six
    # minutes a code whatever the code, and most of a default run's wall clock went to it
    args.no_circuit = not (getattr(args, "circuit", False) or args.circuits)
    HX, HZ, coords, _draft = common.load_checks(args.code)
    if getattr(args, "reuse_witnesses", False) and not (isinstance(_draft, dict) and "checks" in _draft):
        raise SystemExit(
            "--reuse-witnesses: the input carries no JSON draft "
            "to take witnesses from (only a .json draft carries "
            "distance witnesses); drop the flag"
        )
    # The draft's provenance.model names the model that produced the code, so
    # a re-import or promotion inherits it unless --model explicitly replaces
    # it.  This applies to every draft submit, not only the witness-reuse
    # modes: otherwise a promoter retypes its own current model.
    draft_model = (_draft.get("provenance") or {}).get("model") if isinstance(_draft, dict) else None
    inherited = attribution.canonical_model(draft_model) if draft_model else ""
    inherited_text = ", ".join(inherited) if isinstance(inherited, list) else inherited
    if not args.model and inherited_text:
        args.model = inherited_text
        print(
            f"  note: using the draft's provenance.model {inherited_text!r}; "
            "pass --model only to correct the attribution",
            file=sys.stderr,
            flush=True,
        )
    elif args.model and inherited_text:
        given = attribution.canonical_model(args.model)
        given_text = ", ".join(given) if isinstance(given, list) else given
        if given_text != inherited_text:
            print(
                f"  note: overriding the draft's provenance.model {inherited_text!r} with --model {given_text!r}",
                file=sys.stderr,
                flush=True,
            )
    _normalize_model_args(args)
    model_error = _model_flag_error(args.model)
    if model_error:
        raise SystemExit(model_error)
    clash = attribution.authors_problems(args.authors, args.model)
    if clash:
        author, why = clash[0]
        raise SystemExit(f"Invalid author {author!r}: {why}")
    if args.open_pr and not args.dry_run:
        # The refusal sits on the filing path: a PR opened here is what CI
        # spends the refutation gate on, and the merge gate would refuse it
        # for an empty provenance.model only after that gate had run.
        required_error = _model_required_error(args)
        if required_error:
            raise SystemExit(required_error)
        note_error = note_problem(args)
        if note_error:
            raise SystemExit(note_error)
    elif not args.dry_run and not (args.model or "").strip():
        print(
            "  warning: no --model given; the entry is written with an empty "
            "provenance.model, which the merge gate refuses when it is filed "
            '(rerun with e.g. --model "Claude Opus 4.8"; use --model human only '
            "if a person produced the code)",
            file=sys.stderr,
            flush=True,
        )
    if args.family:
        fam_probe = {
            "family": args.family,
            "provenance": {"construction": assemble._effective_construction(args, _draft)},
        }
        fam_err = assemble._family_contradiction_error(
            getattr(args, "slug", "") or os.path.basename(args.code), fam_probe
        )
        if fam_err:
            print(f"\n{fam_err['message']}\n  {fam_err['hint']}")
            res["error"] = fam_err
            return 1
    if getattr(args, "no_deep", False):
        sides = ("P",) if (_draft or {}).get("code_type") == "stabilizer" else ("X", "Z")
        assemble._no_deep_requirement(args, _draft, sides)
        res["ladder"] = args._ladder
    else:
        assemble._reuse_accelerator_requirement(args)
        gate._accelerator_requirement(args)
    if args.coords:  # explicit coords file overrides
        cz = np.load(args.coords) if args.coords.endswith(".npz") else None
        coords = common._pick(cz, ("coords", "coordinates", "xy")) if cz is not None else np.loadtxt(args.coords)
        coords = np.asarray(coords, dtype=float)
    args._coords = coords
    args._draft = _draft
    rc = _declared_frontier_check(coords, _draft, args, res)
    if rc:
        return rc

    stabilizer = (_draft or {}).get("code_type") == "stabilizer"
    if stabilizer:
        doc = assemble.build_stabilizer_submission(HX, HZ, args)
        print("  verifying (isotropy / k / weight / Pauli witness / locality)...", flush=True)
    else:
        doc = assemble.build_submission(HX, HZ, args)
        print("  verifying (CSS / k / weight / witnesses / locality)...", flush=True)
    _fam_label = getattr(args, "slug", "") or f"{doc['n']}-{doc['k']}-{doc['distance']['d']}"
    fam_err = assemble._family_contradiction_error(_fam_label, doc) or assemble._family_vocabulary_error(
        _fam_label, doc
    )
    if fam_err:
        print(f"\n{fam_err['message']}\n  {fam_err['hint']}")
        res["error"] = fam_err
        return 1
    res["stage"] = "verify"
    report = _verify_reusing_gate(doc, args, _draft, res)
    for c in report["checks"]:
        if not c["ok"]:
            print(f"    FAIL  {c['check']}: {c['detail']}")
    if not report["ok"]:
        print("\nverification FAILED; nothing written. Fix the issues above.")
        res["error"] = {
            "stage": "verify",
            "message": "verification failed",
            "failed_checks": [{"check": c["check"], "detail": c["detail"]} for c in report["checks"] if not c["ok"]],
            "hint": "fix the failed checks above, then re-run submit",
        }
        return 1
    n, k, d = doc["n"], doc["k"], doc["distance"]["d"]
    print(f"  OK  verified. score kd^2/n = {round(k * d * d / n, 3)}")

    given_slug = getattr(args, "slug", "") or ""
    slug = given_slug or f"{n}-{k}-{d}"
    if given_slug:
        # A driver can compute --slug from a distance a later pass tightened
        # (issue #7108): the entry, its note, its certificate and the branch are
        # named after what the run actually files, so reconcile it to the measured d.
        slug, slug_change = reconcile_slug(slug, n, k, d)
        if slug_change is not None:
            args.slug = slug
            res["slug_reconciled"] = slug_change
            print(
                f"  slug: reconciled {slug_change['old']} to the measured d={d} "
                f"({slug_change['new']}); the entry, its note, its certificate and the "
                f"PR branch are named after it"
            )
    res.update(
        slug=slug,
        n=n,
        k=k,
        d=d,
        code_type=doc.get("code_type", "CSS"),
        score=round(k * d * d / n, 3),
        earned_distance=report.get("earned_distance"),
    )
    # The PR title (and the commit message): named here, before anything is
    # written, so a bare one is refused while the fix is a flag rather than a
    # rewrite. The descriptor is the command-line construction/family when
    # given, else the document's own, so a staged draft cannot file as
    # ``Add [[n,k,d]]`` while its body and entry name a family (issue #8375).
    given_title = getattr(args, "pr_title", "") or ""
    title = custom_pr_title(given_title, n, k, d) if given_title else pr_title(n, k, d, _descriptor(args, doc))
    res["title"] = title
    descriptor_problem = title_descriptor_problem(title, doc)
    if descriptor_problem:
        print(f"\n{descriptor_problem}")
        hint = (
            "drop --pr-title to let submit name it from the family or the construction"
            if given_title
            else "pass --construction or --family so the title can name the code"
        )
        res["error"] = {"stage": "pr-title", "message": descriptor_problem, "hint": hint}
        return 1
    rc = _revision_check(doc, report, args, res, slug=slug)
    if rc:
        return rc
    slug = res["slug"]  # --auto-slug may have moved it to the next free suffix
    rc = _bounds_check(doc, report, args, res)
    if rc:
        return rc
    rc = _peer_audit_check(doc, report, args, res, slug)
    if rc:
        return rc
    rc = _frontier_check(doc, report, args, res)
    if rc:
        return rc
    # --open-pr ships the note with the entry, so a note that still carries TODO
    # placeholders must stop the run before anything is written: drafting
    # scaffolding is replaced before review (AGENTS.md). The auto-staged stub is
    # all placeholders, so --open-pr needs a finished --note-file.
    if args.open_pr and not args.dry_run and not (getattr(args, "stub_note", False) and not args.note_file):
        stub_here = not args.note_file and os.path.abspath(args.out) == os.path.join(
            os.path.abspath(common._ROOT), "codes"
        )
        if args.note_file:
            with open(args.note_file, encoding="utf-8") as f:
                todos = [i + 1 for i, line in enumerate(f) if re.search(r"\bTODO\b", line)]
            where = (
                f"{args.note_file} still has TODO placeholders (lines {', '.join(map(str, todos[:10]))})"
                if todos
                else ""
            )
        elif stub_here:
            where = "no --note-file given, and --open-pr would ship the auto-staged TODO stub"
        else:
            where = ""
        if where:
            msg = f"{where}; write the note (see notes/TEMPLATE.md) and re-run with --open-pr"
            print(f"\n{msg}")
            res["error"] = {"stage": "note", "message": msg}
            return 1
    out = os.path.join(args.out, f"{slug}.json")
    circuits_dir = os.path.join(os.path.dirname(os.path.abspath(args.out)), "circuits", slug)
    if not args.dry_run and not args.force:
        for p in [out] if args.no_circuit else [out, circuits_dir]:
            if os.path.exists(p):
                print(f"\n{p} already exists. Use --force to overwrite, or rename.")
                res["error"] = {"stage": "write", "message": f"{p} already exists; use --force to overwrite, or rename"}
                return 1

    circuit_files = None if args.no_circuit else assemble.attach_circuit_tier(doc, args)
    rc = _circuit_exemption_check(doc, args, res)
    if rc:
        return rc

    if not getattr(args, "keep_wl_matches", False):
        _dedup_now = audit_wl_match(doc, board_dedup(report, exclude=_self_entry_name(args.out, out)))
        args._dedup = _dedup_now
        if _dedup_now.get("kind") == "WL signature" and _dedup_now.get("match"):
            _audit = _dedup_now.get("audit")
            _verdict = (_audit or {}).get("verdict")
            if _verdict not in ("inequivalent",):
                _entry = res.get("entry") or common._entry_for(doc, report)
                _ties = frontier.ties(_entry, common._load_board_entries())
                if _ties and any(_dedup_now["match"] in t for t in _ties):
                    _msg, _audit_cmd = _wl_tie_refusal_detail(_entry, _dedup_now, code_path=args.code)
                    if args.dry_run:
                        res.setdefault("would_refuse", []).append(_msg)
                        print(f"\n--dry-run: would be refused: {_msg}")
                    else:
                        print(f"\nsubmission refused; nothing written to the board:\n  {_msg}")
                        _err = {"stage": "wl-tie", "message": _msg, "audit_command": _audit_cmd}
                        if _dedup_now.get("audit_error"):
                            _err["audit_error"] = _dedup_now["audit_error"]
                        res["error"] = _err
                        return 1

    if args.dry_run:
        if args.note_file and getattr(args, "auto_slug", False):
            with open(args.note_file, encoding="utf-8") as f:
                _, note_change = reconcile_note_distance(f.read(), n, k, d)
            if note_change is not None:
                res["note_reconciled"] = note_change
                print(
                    f"  note (--dry-run): would reconcile first [[n,k,d]] to measured d={d} "
                    f"({note_change['old']} -> {note_change['new']} on line {note_change['line']}):\n"
                    f"    - {note_change['old_line']}\n"
                    f"    + {note_change['new_line']}"
                )
        print(f"\n--dry-run: would write {out}" + (f" and {circuits_dir}/" if circuit_files else ""))
        res.update(
            stage="dry-run",
            dry_run=True,
            would_write=out,
            would_write_circuits=circuits_dir if circuit_files else None,
            would_write_repro=_recipe_manifest(doc, slug, args, out, res, write=False),
            doc=doc,
        )
        if not args.json:
            print(dry_run_summary(doc, report, out, novelty=res.get("novelty")))
        return 0
    res["stage"] = "write"
    os.makedirs(args.out, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(canonical_code_json(doc))
    print(f"  wrote {out}")
    res["code_path"] = out
    res["cert_path"] = None
    if not getattr(args, "no_trivial_cert", False) and os.path.abspath(args.out) == os.path.join(
        os.path.abspath(common._ROOT), "codes"
    ):
        res["cert_path"] = _mint_trivial_cert(doc, slug)
    if circuit_files:
        os.makedirs(circuits_dir, exist_ok=True)
        for name, text in circuit_files.items():
            with open(os.path.join(circuits_dir, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        print(f"  wrote {circuits_dir}/memory_{{x,z}}.{{stim,dem}}")
    else:
        circuits_dir = None
    res["circuits_dir"] = circuits_dir
    repro_out = _recipe_manifest(doc, slug, args, out, res)
    res["repro_path"] = repro_out

    # the public research note (notes/<slug>.md): how the code was found —
    # search narrative, sweep sizes, confirmation ladder, dead ends. Required
    # for a new entry (verify/check_notes.py); rendered on the code's site page and in the
    # research log. See notes/README.md and notes/TEMPLATE.md.
    note_out = None
    if args.note_file:
        with open(args.note_file, encoding="utf-8") as f:
            note_md = f.read()
        if getattr(args, "auto_slug", False):
            note_md, note_change = reconcile_note_distance(note_md, n, k, d)
            if note_change is not None:
                res["note_reconciled"] = note_change
                print(
                    f"  note: reconciled first [[n,k,d]] to measured d={d} "
                    f"({note_change['old']} -> {note_change['new']} on line {note_change['line']}):\n"
                    f"    - {note_change['old_line']}\n"
                    f"    + {note_change['new_line']}"
                )
        if len(note_md.encode()) > 10 * 1024:
            print(f"\n{args.note_file} exceeds the 10 KiB note cap; trim it.")
            res["error"] = {"stage": "note", "message": f"{args.note_file} exceeds the 10 KiB note cap"}
            return 1
        note_out = os.path.join(common._ROOT, "notes", f"{slug}.md")
        os.makedirs(os.path.dirname(note_out), exist_ok=True)
        with open(note_out, "w", encoding="utf-8", newline="\n") as f:
            f.write(note_md)
        print(f"  wrote {note_out}")
    # Auto-stage a minimal note stub so a one-command submission still
    # ships a notes/<slug>.md (makes submission simple for models/harnesses).
    # The stub carries the required [[n,k,d]] header and placeholder
    # sections; the author replaces them before review. Only write into the
    # repo's notes/ when submitting to the repo's own codes/ (a real
    # submission); otherwise just warn, so tests and custom --out runs do
    # not pollute the tree.
    elif os.path.abspath(args.out) == os.path.join(os.path.abspath(common._ROOT), "codes"):
        note_out = os.path.join(common._ROOT, "notes", f"{slug}.md")
        os.makedirs(os.path.dirname(note_out), exist_ok=True)
        generated = bool(getattr(args, "stub_note", False))
        written = res.get("repro") if repro_out else None
        stub = note_stub(doc, report, args, slug, placeholders=not generated, repro_manifest=written)
        with open(note_out, "w", encoding="utf-8", newline="\n") as f:
            f.write(stub)
        if generated:
            print(
                "\n  note: no --note-file given; staged a generated note at "
                "{}\n  (what the run recorded, with the unrecorded sections "
                "saying so; --note-file replaces it).".format(note_out)
            )
            res["note_stub"] = "generated"
        else:
            print(
                "\n  note: no --note-file given; staged a minimal stub at "
                "{}\n  (replace the TODO sections before review; see "
                "notes/TEMPLATE.md).".format(note_out)
            )
            res["note_stub"] = True
    else:
        print(
            "\n  note: no --note-file given. Submissions should ship a "
            "research note\n  (notes/{}.md) — the search story, sweep "
            "sizes, ladder, dead ends.\n  See notes/TEMPLATE.md; the site "
            "renders it beside your code.".format(slug)
        )

    res["note_path"] = note_out
    res["stage"] = "draft"
    # The candidate's own file is on disk by now (written above), so when this
    # run is writing into the board's own directory the dedup is told to skip it:
    # the question the equivalence box asks is whether some OTHER entry already
    # carries this code, and the file this run just added is not an answer to it.
    if getattr(args, "_dedup", None) is None:
        args._dedup = audit_wl_match(doc, board_dedup(report, exclude=_self_entry_name(args.out, out)))
    body_file = write_pr_body(slug, pr_body(doc, report, args, out, note_out, repro=res.get("repro")))
    branch = f"submit-{slug}"
    pr_author = next((a.lstrip("@") for a in args.authors if isinstance(a, str) and a.startswith("@")), None)
    res.update(
        title=title,
        body_file=body_file,
        branch=branch,
        pr_author=pr_author,
        dedup=args._dedup,
        base_ref=args.base_ref or None,
    )
    files = [out] + [p for p in (note_out, circuits_dir, repro_out) if p]
    steps = [
        f"git checkout -b {branch}" + (f" {args.base_ref}" if args.base_ref else ""),
        "git add " + " ".join(files),
        f"git commit -m {title!r}",
        f"git push -u origin {branch}",
        f"gh pr create --title {title!r} --body-file {body_file}",
    ]
    res["next_steps"] = steps

    if args.open_pr:
        res["stage"] = "open-pr"
        return open_pr(
            slug,
            out,
            note_out,
            title,
            body_file,
            root=common._ROOT,
            circuits_dir=circuits_dir,
            pr_author=pr_author,
            base_ref=args.base_ref or None,
            res=res,
            cert_path=res.get("cert_path"),
            repro_path=repro_out,
        )
    print("\nnext: open a PR with " + ("these files" if note_out or circuits_dir else "this file"))
    for step in steps:
        print(f"  {step}")
    print(
        f"\nthe PR body was drafted for you from the verified submission:"
        f"\n  {body_file}"
        f"\nit follows .github/pull_request_template.md — read it and fill"
        f"\nin the 'what frontier does this advance?' section before review."
    )
    print("\nor re-run with --open-pr to do this automatically.")
    return 0


_PROSE_PROBLEM = re.compile(r"^  (?! )(.+?): (.+)$")
_PROSE_OUTPUT_CAP = 4000  # characters of the checker's report kept in the record


def _prose_preflight_error(returncode, output, files, body_file, note_out, note_stub, root):
    """Return the error record for a failed prose pre-flight: which file failed, why, and where to fix it.

    ``verify/check_prose.py`` reports each problem as ``  <label>: <why>``
    over ``    <detail>``, the label being the file's path or ``PR body``.
    Those are read back into ``problems``, and ``offending`` names the file
    each label stands for, so a caller learns which of the note, the code, or
    the drafted body to edit without parsing prose (issue #7559). The
    checker's own report rides along as ``output`` either way, in case a
    future format reads back as no problems at all.
    """
    problems, lines = [], output.splitlines()
    for i, line in enumerate(lines):
        m = _PROSE_PROBLEM.match(line)
        if not m or line.startswith("  could not"):
            continue
        detail = lines[i + 1].strip() if i + 1 < len(lines) and lines[i + 1].startswith("    ") else ""
        problems.append({"label": m.group(1), "problem": m.group(2), "detail": detail})
    by_label = {rel: os.path.join(root, rel) for rel in files}
    offending = []
    for p in problems:
        path = body_file if p["label"] == "PR body" else by_label.get(p["label"], p["label"])
        p["file"] = path
        if path not in offending:
            offending.append(path)
    if not offending:
        hint = "read the checker's output above"
    else:
        hint = "edit " + ", ".join(offending)
    if note_out and note_stub:
        hint += (
            f"; {note_out} is the stub submit staged: replace its TODO sections (notes/TEMPLATE.md) before re-running"
        )
    hint += ", then re-run with --open-pr"
    text = output.strip()
    if len(text) > _PROSE_OUTPUT_CAP:
        text = text[:_PROSE_OUTPUT_CAP] + "\n... (truncated)"
    return {
        "stage": "prose-preflight",
        "returncode": returncode,
        "message": (
            "verify/check_prose.py refused "
            + (", ".join(offending) if offending else "the drafted body or staged files")
            + (f": {problems[0]['problem']}" if problems else "")
            + (f" (and {len(problems) - 1} more)" if len(problems) > 1 else "")
            + "; no PR was opened"
        ),
        "offending": offending,
        "problems": problems,
        "body_file": body_file,
        "note_path": note_out,
        "note_stub": bool(note_stub),
        "output": text,
        "hint": hint,
    }


def _prose_preflight_text(err):
    """Return a failed prose pre-flight as the lines a person reads: each offending file, its problems, the fix."""
    lines = [f"prose pre-flight FAILED ({err['returncode']}); no PR was opened."]
    for path in err["offending"]:
        lines.append(f"  {path}:")
        for p in err["problems"]:
            if p["file"] == path:
                lines.append(f"    - {p['problem']}" + (f" ({p['detail']})" if p["detail"] else ""))
    lines.append(f"  fix: {err['hint']}")
    return "\n".join(lines)


def prose_check_cmd(root, body_file, files, pr_author=None, base=None):
    """Return the ``verify/check_prose.py`` command line for a body and its files.

    ``--pr-author`` is included whenever the handle is known: CI always passes
    it, so a local run without it proves nothing about the attribution gate
    (issue #2328, R2). ``research/kit/promote.py`` builds its command here
    too, so the two packaging paths ask the checker the same question.
    """
    cmd = [sys.executable, os.path.join(root, "verify", "check_prose.py"), "--root", root]
    cmd += ["--body-file", body_file, "--files", *files]
    if pr_author:
        cmd += ["--pr-author", pr_author.lstrip("@")]
    if base:
        cmd += ["--base", base]
    return cmd


def open_pr(
    slug,
    out,
    note_out=None,
    title=None,
    body_file=None,
    root=None,
    circuits_dir=None,
    pr_author=None,
    base_ref=None,
    res=None,
    cert_path=None,
    repro_path=None,
):
    """Branch, commit, push, and open the PR; the result goes into `res`.

    `repro_path` is the ``repro/<slug>.json`` manifest written from the
    candidate's recipe, staged with the entry when there is one.

    `pr_author` feeds the prose pre-flight the same handle CI passes, so a
    green pre-flight means what a green CI run means. `base_ref` starts the
    branch from that ref (say origin/main) and returns to the branch that was
    checked out afterwards, so successive --open-pr runs from one checkout
    yield independent one-code PRs, which is what the scope check requires.
    """
    res = res if res is not None else {}
    n_k_d = slug.replace("-", ",")
    branch = f"submit-{slug}"
    title = title or f"Add [[{n_k_d}]]"
    # Pre-flight: run the same prose check CI runs, on the drafted body and
    # the staged files, BEFORE any git command touches the working tree. A
    # body the gate would reject stops here with the checker's own output.
    root = root or common._ROOT
    board = None if (res.get("revision") or {}).get("same_code") else live_board(root)
    if board is not None:
        with open(out, encoding="utf-8") as fh:
            problems = live_problems(check_frontier.row_of(json.load(fh), slug), board)
        if problems:
            print("\nno pull request opened; CI would refuse it:")
            for p in problems:
                print(f"  {p}")
            res["error"] = {
                "stage": "frontier",
                "message": "; ".join(problems),
                "hint": f"nothing was committed; the files written for {slug} are still in the working tree",
            }
            return 1
    if body_file:
        if os.path.exists(os.path.join(root, "verify", "check_prose.py")):
            files = [os.path.relpath(out, root)] + ([os.path.relpath(note_out, root)] if note_out else [])
            # The base the scope check below diffs against, so both read one
            # base: check_prose.py defaults to origin/main, which in an unsynced
            # fork is behind upstream, and every fieldnote added upstream since
            # then read as added by this PR with an author mismatch (issue #8374).
            cmd = prose_check_cmd(root, body_file, files, pr_author, base=base_ref or "origin/main")
            # Captured, not inherited: the checker's report goes where this
            # process's prose goes (stderr under --json, so the one record on
            # stdout stays parseable) and into the error record (issue #7559).
            pre = subprocess.run(cmd, cwd=root, check=False, capture_output=True, text=True)
            output = (pre.stdout or "") + (pre.stderr or "")
            if output.strip():
                print(output.rstrip())
            if pre.returncode != 0:
                res["error"] = _prose_preflight_error(
                    pre.returncode, output, files, body_file, note_out, bool(res.get("note_stub")), root
                )
                print("\n" + _prose_preflight_text(res["error"]))
                return 1
    add = (
        ["git", "add", out]
        + ([note_out] if note_out else [])
        + ([circuits_dir] if circuits_dir else [])
        + ([cert_path] if cert_path else [])
        + ([repro_path] if repro_path else [])
    )
    # --title/--body-file rather than --fill: the body is the filled-in
    # pull request template, which the commit message does not carry (#404).
    create = ["gh", "pr", "create", "--title", title]
    create += ["--body-file", body_file] if body_file else ["--fill"]
    checkout = ["git", "checkout", "-b", branch] + ([base_ref] if base_ref else [])
    # The scope check CI runs, on the commit and before the push: a branch
    # started from an earlier submit branch rather than from main carries that
    # branch's entry too, and the PR it opens is the multi-code PR issue #5700
    # saw (#5653). Caught here it costs a `git checkout`, not a review.
    scope = [sys.executable, os.path.join("verify", "check_submission_scope.py"), "--base", base_ref or "origin/main"]
    cmds = [
        checkout,
        add,
        ["git", "commit", "-m", title],
        scope,
        ["git", "push", "-u", "origin", branch],
        create,
    ]
    previous = None
    if base_ref:
        head = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=common._ROOT, capture_output=True, text=True, check=False
        )
        previous = head.stdout.strip() if head.returncode == 0 else None
    res["commands"] = [" ".join(c) for c in cmds]
    for c in cmds:
        print(f"  $ {' '.join(c)}", flush=True)
        r = subprocess.run(c, cwd=common._ROOT, capture_output=True, text=True, check=False)
        if r.stdout:
            print(r.stdout, end="" if r.stdout.endswith("\n") else "\n")
        if r.stderr:
            print(r.stderr, end="" if r.stderr.endswith("\n") else "\n", file=sys.stderr)
        if r.returncode != 0:
            print(f"  command failed ({r.returncode}); finish the remaining steps by hand.")
            if body_file:
                print(f"  the drafted PR body is at {body_file}")
            res["error"] = {
                "stage": "open-pr",
                "command": " ".join(c),
                "returncode": r.returncode,
                "message": (r.stderr or r.stdout or "").strip()[-2000:],
            }
            return r.returncode
        if c is create:
            m = re.search(r"https://\S+/pull/\d+", r.stdout or "")
            res["pr_url"] = m.group(0) if m else None
            res["pr_number"] = int(res["pr_url"].rsplit("/", 1)[1]) if m else None
    if previous and previous != "HEAD":
        back = subprocess.run(
            ["git", "checkout", previous], cwd=common._ROOT, capture_output=True, text=True, check=False
        )
        res["returned_to"] = previous if back.returncode == 0 else None
        if back.returncode != 0:
            print(f"  note: could not return to {previous} ({back.stderr.strip()})")
    print(
        "\nthe PR body was drafted from the verified submission; fill in the"
        "\n'what frontier does this advance?' section before review "
        "(gh pr edit)."
    )
    return 0


FAMILY_CHOICES = tuple(sorted(family_rules.FAMILIES))  # the vocabulary, one source (issue #7959)
MODEL_MAX_LENGTH = 80  # schema/code.schema.json provenance.model
HARNESS_MAX_LENGTH = 120  # schema/code.schema.json provenance.harness


def _normalize_model_args(args):
    """Canonicalize --model in place and split a known harness suffix.

    Aliases and case/separator variants are mapped to the board's canonical
    spelling (verify/attribution.py) so the model chart does not fragment; a
    trailing ``(Claude Code)``-style suffix is moved to --harness when no
    harness was given.  The change is announced on stderr so a typed value
    never silently becomes another.
    """
    raw = getattr(args, "model", "") or ""
    canonical = attribution.canonical_model(raw)
    canonical_text = ", ".join(canonical) if isinstance(canonical, list) else canonical
    hint = attribution.model_harness_hint(raw)
    if hint and not (getattr(args, "harness", "") or "").strip():
        args.harness = hint
        print(
            f"  note: recorded --harness {hint!r} from the --model suffix",
            file=sys.stderr,
            flush=True,
        )
    if raw and isinstance(raw, str) and canonical_text != raw.strip():
        print(
            f"  note: canonicalized --model {raw!r} -> {canonical_text!r}",
            file=sys.stderr,
            flush=True,
        )
    args.model = canonical_text
    return canonical_text


def _model_flag_error(model, batch=False):
    """Refuse a malformed ``--model`` value, or return None when it is well formed.

    A named model must carry a version (a digit in every comma-separated
    member, the verifier's ``model_version_specified`` rule) and fit the
    schema's 80 characters. ``human`` claims a person produced the code; a
    batch refuses it because a batch files codes a search produced. An empty
    value is not this function's concern: the required check is
    :func:`_model_required_error`, which fires where an entry is filed.
    """
    model = ", ".join(model) if isinstance(model, (list, tuple)) else (model or "")
    model = model.strip()
    if not model:
        return None
    if model.lower() == "human":
        # a person, not a model, produced the code: sanctioned for submit,
        # refused in a batch, which files codes a search produced
        if batch:
            return "--model human: a batch files codes a search produced; name the model and version"
        return None
    if model.lower() in {"none", "unspecified", "unknown", "n/a"}:
        return (
            f"--model {model!r} is not a model claim; give the exact model and version "
            "(e.g. 'Claude Opus 4.8'), or 'human' only if a person produced the code"
        )
    if len(model) > MODEL_MAX_LENGTH:
        return f"--model is longer than {MODEL_MAX_LENGTH} characters, the schema's limit"
    if not attribution.model_versioned(model):
        return (
            f"--model {model!r} names no version; the verifier refuses a bare model name (give e.g. 'Claude Opus 4.8')"
        )
    return None


def _model_required_error(args):
    """Refuse a filing run with no ``--model``, or return None when attribution is present.

    Every entry the board files must declare what produced it: the merge gate
    (cli/merge_eligible_prs.py) refuses a PR whose ``provenance.model`` is
    empty, and until now that refusal came after CI had spent the refutation
    gate on the entry. ``--dry-run`` writes nothing, so it is exempt here and
    in ``submit``'s filing check; a manifest may carry the model per candidate
    (MANIFEST_KEYS), so the batch's shared check steps aside and the
    per-candidate loop below judges each candidate's effective value.
    """
    if (getattr(args, "model", "") or "").strip():
        return None
    if getattr(args, "dry_run", False):
        return None
    return (
        "--model is required: name the model and version that produced "
        'this code, e.g. --model "Claude Opus 4.8" (a draft\'s recorded model is '
        "inherited automatically; use --model human only if a person produced it); "
        "the merge gate refuses an entry whose provenance.model is empty"
    )


def validate_batch_flags(args):
    """Refuse a shared flag every candidate would fail on, before any search is paid for (issue #7558).

    ``--family`` must be one of the vocabulary ``submit`` accepts; ``--model``
    must name a version (a digit in every comma-separated member, the
    verifier's ``model_version_specified`` rule) and never ``human``, which
    claims a person produced a code the batch is filing from a search, and
    must be present unless ``--dry-run`` (the manifest may carry it per
    candidate, so the per-candidate loop judges each candidate's effective
    value); ``--harness`` is a free string within the schema's length. Raises
    SystemExit with the allowed set so the failure is a usage record.
    """
    if args.family and args.family not in FAMILY_CHOICES:
        raise SystemExit(
            f"--family {args.family!r} is not a family tag submit accepts; allowed: {', '.join(FAMILY_CHOICES)}"
        )
    if args.family and (getattr(args, "construction", "") or "").strip():
        fam_err = assemble._family_contradiction_error(
            "submit-batch",
            {"family": args.family, "provenance": {"construction": args.construction}},
        )
        if fam_err:
            raise SystemExit(f"{fam_err['message']}\n  {fam_err['hint']}")
    _normalize_model_args(args)
    model_error = _model_flag_error(args.model, batch=True)
    if model_error:
        raise SystemExit(model_error)
    clash = attribution.authors_problems(getattr(args, "authors", None), args.model)
    if clash:
        author, why = clash[0]
        raise SystemExit(f"Invalid author {author!r}: {why}")
    if not getattr(args, "manifest", None):
        required_error = _model_required_error(args)
        if required_error:
            raise SystemExit(required_error)
    harness = (args.harness or "").strip()
    if args.harness and not harness:
        raise SystemExit("--harness is blank; omit it or name the harness")
    if len(harness) > HARNESS_MAX_LENGTH:
        raise SystemExit(f"--harness is longer than {HARNESS_MAX_LENGTH} characters, the schema's limit")
