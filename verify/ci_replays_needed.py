"""Say which certificate replays a pull request needs, for verify.yml's `detect` job.

    python3 verify/ci_replays_needed.py origin/main

prints two lines for ``$GITHUB_OUTPUT``::

    proof_replay=true|false     # proof-replay.yml, the `proof_log` tier
    formal_replay=true|false    # formal-replay-job.yml, the `formal` tier

A replay is needed when the change since the merge base with the given ref adds
or edits a certificate of the tier it replays, or one of the files listed
below. An edited code whose certificate is at the `proof_log` tier needs the
proof replay too: the formula is regenerated from the code, so the recorded
hash may no longer be its hash. A `paths:` filter cannot tell, because the tier is inside the
certificate: `./qldpc submit` files a solver-tier certificate for nearly every
entry, and each of those used to boot a runner for both workflows (issue #17383).

The answer names what is safe to skip. A certificate starts neither replay only
when it reads as a JSON object at the `solver` tier; one that does not parse,
or names a tier this file does not know, starts both. So does a diff or a blob
that git cannot give. A removed certificate leaves nothing to replay.
Certificates under certs/heuristic/ are read by neither replay.

    python3 verify/ci_replays_needed.py --changed-proofs HEAD^1

prints the slugs of those `proof_log` certificates, one per line, for
proof-replay.yml to replay by name. File names come from the pull request, so
one that is not a plain slug is refused, and here a change that cannot be read
is an error: the replay has started, and must not pass without them.

Standard library only: the job that runs it installs nothing.
"""

import json
import re
import subprocess
import sys

PROOF_FILES = {
    "verify/sat_certify.py",
    "verify/replay_proofs.py",
    "verify/gf2.py",
    "uv.lock",  # python-sat encodes the formula whose hash is recorded
    ".github/workflows/proof-replay.yml",
}
FORMAL_FILES = {
    "verify/replay_formal.py",
    "verify/formal_repos.py",
    ".github/workflows/formal-replay.yml",
    ".github/workflows/formal-replay-job.yml",
}
SELF = "verify/ci_replays_needed.py"  # a change to the decision runs what it decides
UNREPLAYED = "certs/heuristic/"

NEITHER, PROOF, FORMAL, BOTH = (False, False), (True, False), (False, True), (True, True)
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
TIERS = {"solver": NEITHER, "proof_log": PROOF, "formal": FORMAL}


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def _certificates(paths):
    """Return {path: its bytes at HEAD}, None for a blob git cannot give; a path HEAD lacks is left out."""
    if not paths:
        return {}
    oids = {}
    for row in _git("ls-tree", "-r", "-z", "HEAD", "--", "certs").split(b"\0")[:-1]:
        meta, _, path = row.partition(b"\t")
        oids[path.decode("utf-8", "surrogateescape")] = meta.split()[2]
    found = [p for p in paths if p in oids]
    if not found:
        return {}
    # In a clone without blobs, a diff that reads them fetches all of them in
    # one request; cat-file would make a request for each.
    empty = _git("hash-object", "-t", "tree", "/dev/null").decode().strip()
    _git("--literal-pathspecs", "diff", "--no-renames", "--numstat", empty, "HEAD", "--", *found)
    # One process for all of them: a process each took minutes on a change to
    # every certificate, and `detect` is stopped after five.
    asked = b"".join(oids[p] + b"\n" for p in found)
    out = subprocess.run(["git", "cat-file", "--batch"], input=asked, capture_output=True, check=True).stdout
    blobs, at = {}, 0
    for path in found:
        end = out.index(b"\n", at)
        head, at = out[at:end].split(), end + 1
        if head[1] == b"missing":
            blobs[path] = None
            continue
        size = int(head[2])
        blobs[path] = out[at : at + size]
        at += size + 1  # the newline after the contents
    return blobs


def tier_needs(blob):
    """Return (proof, formal) for one certificate's bytes; both when they cannot be read."""
    try:
        level = json.loads(blob)["verification"]["level"]
        return TIERS.get(level, BOTH)
    except (ValueError, KeyError, TypeError, RecursionError):  # TypeError: also a blob git could not give
        return BOTH


def path_needs(path):
    """Return (proof, formal) for a changed path, or None when a certificate has to be read to tell."""
    if path == SELF:
        return BOTH
    if path in PROOF_FILES:
        return PROOF
    if path in FORMAL_FILES:
        return FORMAL
    if not path.startswith("certs/") or path.startswith(UNREPLAYED):
        return NEITHER
    # the other files there: proof_log_batch.jsonl, which proof-replay samples by
    return None if path.endswith(".json") else PROOF


def needs(base):
    """Return (proof, formal, proof_log certificates to replay) for the change from the merge base with `base`."""
    span = f"{base}...HEAD"
    fields = _git("diff", "--no-renames", "--name-status", "-z", span).decode("utf-8", "surrogateescape").split("\0")
    answers, changed, of_codes = [], set(), set()
    for status, path in zip(fields[0::2], fields[1::2]):
        answer = path_needs(path)
        if answer is not None:
            answers.append(answer)
            if status != "D" and re.fullmatch(r"codes/[^/]+\.json", path):
                of_codes.add("certs/" + path.removeprefix("codes/"))
        elif status != "D":
            changed.add(path)
    proofs = []
    for path, blob in _certificates(sorted(changed | of_codes)).items():
        answer = tier_needs(blob)
        if answer == PROOF:
            proofs.append(path)
        # formal-replay-job.yml picks by changed certificate, so for an edited
        # code alone it would find nothing to replay
        if path in changed or answer != FORMAL:
            answers.append(answer)
    return any(p for p, _ in answers), any(f for _, f in answers), proofs


def slugs_of(paths):
    """Return the slug each certificate path names; ValueError on one that is not a plain slug."""
    slugs = [p.removeprefix("certs/").removesuffix(".json") for p in paths]
    bad = [s for s in slugs if not SLUG.fullmatch(s)]
    if bad:
        raise ValueError(f"not a certificate name: {ascii(bad[0])}")
    return slugs


def main(argv):
    """Print the two answers, or the slugs with --changed-proofs."""
    listing = argv[0] == "--changed-proofs"
    try:
        proof, formal, proofs = needs(argv[-1])
        slugs = slugs_of(proofs) if listing else []
    except (subprocess.CalledProcessError, OSError, ValueError, IndexError) as e:
        detail = (getattr(e, "stderr", None) or b"").decode("utf-8", "replace").strip() or e
        if listing:
            print(f"the changed certificates could not be listed: {detail}", file=sys.stderr)
            return 1
        print(f"the change could not be read, so both replays run: {detail}", file=sys.stderr)
        proof = formal = True
    if listing:
        print("".join(s + "\n" for s in slugs), end="")
        return 0
    print(f"proof_replay={str(proof).lower()}")
    print(f"formal_replay={str(formal).lower()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
