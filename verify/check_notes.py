"""Every new entry ships a note, and the note says enough to learn from (issue #19522).

A code is cheap to produce and says nothing about how it was found. Until this
check a note was only requested: of the 1,013 entries added from 28 December 2026
to 2 January 2027, 124 had none, and about 170 carried text our own tool had
generated, which said that no search had been recorded.

`verify/check_prose.py` calls this for the entries a PR adds, so CI, the pre-push
hook, `./qldpc submit` and `research/kit/promote.py` all ask the same question.
The minimum is about content. Headings, their order and their names are free.

  note      `notes/<slug>.md` exists.
  words     at least MIN_WORDS words of its own. Headings, comments, repeated
            sentences and generated "not recorded" lines do not count.
  built     it gives something concrete to rebuild the code from: the
            parameters (a list, a polynomial, a code block; those in the entry's
            provenance.construction count), a parent entry, a committed script or manifest, or a paper or pinned source.
  found     it says what was searched, or where the code came from when nothing
            was. A cited fieldnote that is in the tree can hold the search, so a
            batch writes it once.
  distance  it says what the distance rests on: a proof or certificate, or an
            upper bound and the search behind it.

Saying that something was not recorded is fine anywhere else, such as for dead
ends. What is refused is the generated line that stands in for the whole search.

This reads words, so it cannot tell a true account from an invented one, and a
note can pass it and still be poor. That part stays with the reviewer. Notes on
the board already are not judged, and neither is a distance revision, whose note
check_prose.py makes carry the old text. A revision is an
entry with the checks of one the PR removes, each removal standing for one addition.
"""

import json
import os
import re
import subprocess

MIN_WORDS = 60
CODE = re.compile(r"^codes/((\d+)-(\d+)-(\d+)(?:-[a-z0-9-]+)?)\.json$")

COMMENT = re.compile(r"<!--.*?-->", re.S)
# What cli/commands/submit.py::note_stub writes for a section the run knows nothing about.
GENERATED = re.compile(
    r"not recorded by the submitting run|recorded no search budget|same ladder were not recorded|"
    r"collapsed were not recorded|not recorded beyond what provenance says|No committed script rebuilds H_X",
    re.I,
)
NO_SEARCH_LINE = re.compile(r"recorded no search budget", re.I)
FOUND = re.compile(
    r"\b(search|swe(?:ep|pt)|screen|sampl|enumerat|candidat|scan|exhaust|tried|drew|drawn|random|optimi[sz]|"
    r"deriv|obtain|taken from|halv|doubl|lift|punctur|cover|specializ|by hand|transcri|publish|paper)",
    re.I,
)
DISTANCE = re.compile(
    r"upper[ _-]?bound|lower[ _-]?bound|\bexact|certif|\bprove[dns]?\b|\bproof|witness|lightest|refut|"
    r"verified|exhaustive|minimum distance",
    re.I,
)
CONCRETE = re.compile(
    r"```|"  # a block of parameters
    r"[\[({]\s*-?\d+\s*(?:,\s*-?\d+\s*)+|"  # a list of numbers, [[n,k,d]] removed first
    r"\b[xyz]\s*(?:\^|\*\*)\s*\{?-?\d|"  # a polynomial
    r"\bcodes/\d+-\d+-\d+|\b(?:repro|research)/[\w./-]+\.\w+|"  # a parent entry, a script, a manifest
    r"arxiv|doi\.org|https?://|github\.com/",
    re.I,
)
NKD = re.compile(r"\[\[[^\[\]]*\]\]")
FIELDNOTE = re.compile(r"fieldnotes/[\w.-]+\.md")


def own_sentences(text):
    """Return the note's distinct sentences, without headings, comments and generated filler."""
    seen = {}
    for line in COMMENT.sub("", text).splitlines():
        if line.lstrip().startswith("#"):
            continue
        for sentence in re.split(r"(?<=[.;!?])\s+", line.strip()):
            if sentence and not GENERATED.search(sentence):
                seen.setdefault(sentence)
    return list(seen)


def shortfalls(text, slug, fieldnotes="", construction=""):
    """Return [(what is missing, how to fix it)] for a note.

    `fieldnotes` is the text of the fieldnotes it cites, and `construction` the
    entry's own provenance.construction: parameters recorded there count as
    given, so a note may point at them.
    """
    own = own_sentences(text)
    body = "\n".join(own)
    found = []
    words = sum(len(re.findall(r"[^\W\d_]{2,}", s)) for s in own)
    if words < MIN_WORDS:
        found.append(
            (
                "the note is too short to explain the code",
                f"{words} words of its own, and the minimum is {MIN_WORDS}; headings, repeated sentences and "
                "generated lines do not count",
            )
        )
    # the entry's own file and its [[n,k,d]] say nothing about how to rebuild it
    if not CONCRETE.search(NKD.sub("", re.sub(rf"codes/{re.escape(slug)}\.json", "", f"{body}\n{construction}"))):
        found.append(
            (
                "the note does not say how to rebuild the code",
                "give its parameters, its parent entry, a committed script or manifest, or the paper it comes from",
            )
        )
    told = FIELDNOTE.sub("", body)  # the name of a fieldnote, such as "...-sweep.md", is not an account of one
    if not (FOUND.search(told) or FOUND.search(fieldnotes)) or (NO_SEARCH_LINE.search(text) and not fieldnotes):
        found.append(
            (
                "the note does not say how the code was found",
                "say what was searched and how much of it, or where the code came from if nothing was searched; "
                "one fieldnote can hold this for a batch, cited from each note",
            )
        )
    if not DISTANCE.search(body):
        found.append(
            (
                "the note does not say what the distance rests on",
                "name the proof or certificate, or call it an upper bound and say what search failed to lower it",
            )
        )
    return found


def _checks_at(root, rev, path):
    """Return the `checks` of `path` at git revision `rev`, or of the working tree file when rev is None."""
    try:
        if rev is None:
            with open(os.path.join(root, path), encoding="utf-8") as f:
                return json.load(f).get("checks")
        out = subprocess.check_output(["git", "show", f"{rev}:{path}"], cwd=root, text=True, stderr=subprocess.DEVNULL)
        return json.loads(out).get("checks")
    except (subprocess.CalledProcessError, OSError, ValueError, AttributeError):
        return None


def _less_revisions(added, gone, root, base):
    """Return the slugs of `added` that are not distance revisions of an entry in `gone`.

    A revision lowers a distance and leaves the matrices as they were, so an
    added entry is one only when its checks are the same as those of a removed
    entry with its n and k (or both have none, which the verifier refuses).
    Each removed entry stands for at most one added one, so a correction does
    not exempt new codes filed beside it.
    """
    left = [(m, _checks_at(root, base, f"codes/{m[1]}.json")) for m in gone]
    out = []
    for m in added:
        mine = _checks_at(root, None, f"codes/{m[1]}.json")
        i = next((i for i, (g, c) in enumerate(left) if g.group(2, 3) == m.group(2, 3) and c == mine), None)
        if i is None:
            out.append(m[1])
        else:
            left.pop(i)
    return out


def new_entries(base, root):
    """Return the slugs of the entries added since `base`, less distance revisions; None if git failed."""
    try:
        out = subprocess.check_output(
            ["git", "diff", "--name-status", "--no-renames", f"{base}...HEAD", "--", "codes/"], cwd=root, text=True
        )
    except (subprocess.CalledProcessError, OSError) as e:
        print(f"could not diff vs {base}: {e}")
        return None
    added, gone = [], []
    for row in out.splitlines():
        status, _, path = row.partition("\t")
        m = CODE.match(path)
        if m and status == "A":
            added.append(m)
        elif m and status == "D":
            gone.append(m)
    return _less_revisions(added, gone, root, base)


def staged_entries(files, base, root):
    """Return the slugs among `files` that have no commit yet: what a packaging tool is about to add.

    An entry with the checks of one that is missing from the working tree is a revision of it.
    """
    added = [m for m in map(CODE.match, files or []) if m]
    if not added:
        return []
    try:
        out = subprocess.check_output(["git", "ls-tree", "--name-only", base, "codes/"], cwd=root, text=True)
    except (subprocess.CalledProcessError, OSError):
        return []
    there = [m for m in map(CODE.match, out.splitlines()) if m]
    names = {m[1] for m in there}
    gone = [m for m in there if not os.path.exists(os.path.join(root, "codes", f"{m[1]}.json"))]
    return _less_revisions([m for m in added if m[1] not in names], gone, root, base)


def check_new_entries(base, root, problems, files=None):
    """Append a problem for each new entry without a sufficient note. False only if git failed."""
    added = new_entries(base, root)
    if added is None:
        return False
    for slug in sorted({*added, *staged_entries(files, base, root)}):
        rel = f"notes/{slug}.md"
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            problems.append((f"codes/{slug}.json", "new entry without a note", f"add {rel} (notes/README.md)"))
            continue
        cited = ""
        for path in sorted(set(FIELDNOTE.findall(text))):
            if os.path.exists(os.path.join(root, path)):
                with open(os.path.join(root, path), encoding="utf-8") as f:
                    cited += f.read()
        try:
            with open(os.path.join(root, "codes", f"{slug}.json"), encoding="utf-8") as f:
                construction = str(json.load(f)["provenance"]["construction"])
        except (OSError, ValueError, KeyError, TypeError):
            construction = ""  # the verifier reports the entry's own defects
        problems.extend((rel, why, detail) for why, detail in shortfalls(text, slug, cited, construction))
    return True
