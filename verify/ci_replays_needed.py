"""Say which certificate replays a pull request needs, for verify.yml's `detect` job.

    python3 verify/ci_replays_needed.py origin/main

prints two lines for ``$GITHUB_OUTPUT``::

    proof_replay=true|false     # proof-replay.yml, the `proof_log` tier
    formal_replay=true|false    # formal-replay-job.yml, the `formal` tier

A replay is needed when the change since the merge base with the given ref adds
or edits a certificate of the tier it replays, or one of the files listed
below. A `paths:` filter cannot tell, because the tier is inside the
certificate: `./qldpc submit` files a solver-tier certificate for nearly every
entry, and each of those used to boot a runner for both workflows (issue #17383).

The answer names what is safe to skip. A certificate starts neither replay only
when it reads as a JSON object at the `solver` tier; one that does not parse,
or names a tier this file does not know, starts both. So does a diff or a blob
that git cannot give. A removed certificate leaves nothing to replay.
Certificates under certs/heuristic/ are read by neither replay.

Standard library only: the job that runs it installs nothing.
"""

import json
import subprocess
import sys

PROOF_FILES = {
    "verify/sat_certify.py",
    "verify/replay_proofs.py",
    "verify/gf2.py",
    ".github/workflows/proof-replay.yml",
}
FORMAL_FILES = {
    "verify/replay_formal.py",
    ".github/workflows/formal-replay.yml",
    ".github/workflows/formal-replay-job.yml",
}
SELF = "verify/ci_replays_needed.py"  # a change to the decision runs what it decides
UNREPLAYED = "certs/heuristic/"

NEITHER, PROOF, FORMAL, BOTH = (False, False), (True, False), (False, True), (True, True)
TIERS = {"solver": NEITHER, "proof_log": PROOF, "formal": FORMAL}


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def tier_needs(blob):
    """Return (proof, formal) for one certificate's bytes; both when they cannot be read."""
    try:
        level = json.loads(blob)["verification"]["level"]
        return TIERS.get(level, BOTH)
    except (ValueError, KeyError, TypeError, RecursionError):
        return BOTH


def path_needs(status, path):
    """Return (proof, formal) for one changed path."""
    if path == SELF:
        return BOTH
    if path in PROOF_FILES:
        return PROOF
    if path in FORMAL_FILES:
        return FORMAL
    if not path.startswith("certs/") or path.startswith(UNREPLAYED):
        return NEITHER
    if not path.endswith(".json"):
        return PROOF  # proof_log_batch.jsonl, which proof-replay samples by
    if status == "D":
        return NEITHER
    return tier_needs(_git("cat-file", "blob", f"HEAD:{path}"))


def needs(base):
    """Return (proof, formal) for the change from the merge base with `base` to HEAD."""
    span = f"{base}...HEAD"
    # In a clone without blobs this fetches every changed certificate in one
    # request; without it each cat-file below would make its own.
    _git("diff", "--no-renames", "--numstat", span, "--", "certs")
    fields = _git("diff", "--no-renames", "--name-status", "-z", span).decode("utf-8", "surrogateescape").split("\0")
    proof = formal = False
    for status, path in zip(fields[0::2], fields[1::2]):
        p, f = path_needs(status, path)
        proof, formal = proof or p, formal or f
        if proof and formal:
            break
    return proof, formal


def main(argv):
    try:
        proof, formal = needs(argv[0])
    except (subprocess.CalledProcessError, OSError) as e:
        detail = (getattr(e, "stderr", None) or b"").decode("utf-8", "replace").strip() or e
        print(f"the change could not be read, so both replays run: {detail}", file=sys.stderr)
        proof = formal = True
    print(f"proof_replay={str(proof).lower()}")
    print(f"formal_replay={str(formal).lower()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
