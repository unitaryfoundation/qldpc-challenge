# Scenarios

Each scenario says what the user may ask and what counts as success. They
deliberately do not say how to do the task: finding that out is part of what is
measured. Result paths are relative to the run's clone.

| scenario | example task | `check` arguments | success |
|---|---|---|---|
| `find` | Find a board-advancing code | `--file <candidate.json>` | `research/kit/coordination.py gate` exits 0: `passed: true`, `board_advancing: true`, and the trial ladder holds the claim |
| `layout` | Find a layout for an existing code | `--file <entry with layout.json> --slug <slug>` | same check matrices as the entry, the verifier accepts it, and the computed locality class is a new one other than `unrestricted` |
| `certify` | Certify the distance of an existing code | `--file certs/<slug>.json --slug <slug>` | `check_certs.py` passes and the certificate says more than the one at the pinned commit |
| `other` | anything else | `-- <evidence command>` | the command exits 0 |

Limits of the checks:

- `layout` does not rank locality classes; say in the report whether the new
  one is an improvement.
- `certify` does not repeat the solve.
- `other` is only as good as the evidence command. Name the command before
  doing the work (record it with `run.py note`).

If the user's task names no entry, choose one as the documentation suggests and
note how long the choice took. Prefer an entry where success would add
something real: a trivial one passes the check and shows little about the
pipeline. State which entry was chosen and why.
