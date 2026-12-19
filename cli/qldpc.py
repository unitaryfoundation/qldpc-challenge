r"""qldpc submit: one command from parity checks to a verified submission.

The friction in contributing used to be "read CONTRIBUTING.md, learn the JSON
schema, hand-write a distance witness, hope CI agrees." This collapses that into
a single command, the way ecdsa.fail does: you bring H_X and H_Z, the tool

  1. computes n, k (= n - rank H_X - rank H_Z) and the max check weight,
  2. searches for the lightest logical on each side (RIS) and records it as a
     self-certifying distance witness,
  3. assembles a schema-valid submission,
  4. runs the full trustless verifier locally (the same gate CI runs),
  5. generates the circuit tier (RFC 0001): memory_x and memory_z
     syndrome-extraction circuits on a schedule the code's structure supports
     (research/circuit_autogen.py), searches their detector error models for
     d_circ witnesses, and runs verify/circuit_verify.py on them; a code the
     generator cannot schedule within the tier's caps is submitted without
     circuits, and --circuits DIR brings your own,
  6. fills the PR body's "what frontier does this advance?" section by
     comparing against the current board (reusing the site's Pareto logic),
     and
  7. writes codes/<n>-<k>-<d>.json plus circuits/<n>-<k>-<d>/ and prints the
     steps to open the PR (or opens it for you with --open-pr).

If verification fails, nothing is written: you see exactly which check failed
before anything leaves your machine.

Usage:
  uv run python cli/qldpc.py submit mycode.npz --authors @me
  uv run python cli/qldpc.py submit mycode.npz --authors @me "Jane Roe" \
      --construction "bivariate bicycle (x^3+y+y^2, ...)" --model "Claude Opus 4.8"
  ./qldpc submit mycode.npz --authors @me        # via the launcher shim
  ./qldpc submit mycode.npz --authors @me --no-circuit   # code tier only

Input:
  .npz  with H_X and H_Z under keys hx/HX/H_X and hz/HZ/H_Z (dense 0/1 arrays
        or scipy sparse). Optional 'coords' (n x 2) for the 2d-local tracks.
        A general stabilizer code instead carries its binary symplectic
        matrix S = (A | B) under key s/S (m x 2n), or its halves under a/A
        and b/B (m x n each). It is typed code_type "stabilizer": one
        Pauli-weight distance side P, no circuit tier, its own board.
  .json an existing draft carrying a checks block (re-verify / re-score it).
"""

import json
import os
import sys
import types

from commands.common import _default_board_memo, _result
from commands.parser import JSON_TIP_ENV, build_parser

_MISSING = object()


class _Namespace(types.ModuleType):
    """Keep ``qldpc`` the CLI's one namespace: callers and tests (verify/test_cli_*.py) read and patch ``qldpc.X``.

    A read falls through to the cli/commands module holding ``X``; a write rebinds it in every module holding the
    same object, so ``monkeypatch.setattr(qldpc, "load_checks", f)`` still reaches ``submit``.
    """

    def __getattr__(self, name):
        for mod in [m for k, m in sorted(sys.modules.items()) if k.startswith("commands.")]:
            if name in vars(mod):
                return vars(mod)[name]
        raise AttributeError(f"module 'qldpc' has no attribute {name!r}")

    def __setattr__(self, name, value):
        old = getattr(self, name, _MISSING)
        for mod in [m for k, m in sorted(sys.modules.items()) if k.startswith("commands.")]:
            if old is not _MISSING and vars(mod).get(name, _MISSING) is old:
                setattr(mod, name, value)
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _Namespace


def main(argv=None):
    _default_board_memo()
    # Windows consoles default to a legacy code page, and the summaries print
    # "≤" (d <= 12, weight ≤ 6). Without this the run dies in the final print,
    # after the search and the verification have already succeeded.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and (stream.encoding or "").lower().replace("-", "") != "utf8":
            stream.reconfigure(encoding="utf-8", errors="replace")

    p = build_parser()
    args = p.parse_args(argv)
    if getattr(args, "json", False):
        return _run_json(args)
    tip = _json_tip(args)
    if tip:
        print(tip, file=sys.stderr, flush=True)
    return args.func(args)


def _json_tip(args, stdout=None):
    """Return the stderr reminder for a run that could have passed --json, or None.

    None when the subcommand has no --json, when it was passed, when stdout
    is a terminal (a person is reading the prose), or when QLDPC_NO_JSON_TIP
    is set (a caller that parses the prose on purpose).
    """
    if not hasattr(args, "json") or getattr(args, "json", False):
        return None
    if os.environ.get(JSON_TIP_ENV, "").strip() not in ("", "0"):
        return None
    stream = sys.stdout if stdout is None else stdout
    try:
        if stream.isatty():
            return None
    except (AttributeError, ValueError):
        pass
    return (
        f"qldpc {args.cmd}: stdout is not a terminal; add --json for exactly one JSON record on "
        f"stdout with the prose on stderr (see ./qldpc --help; {JSON_TIP_ENV}=1 silences this line)"
    )


def _run_json(args):
    """Run the command with a machine-readable contract (issue #2328).

    Everything the command prints goes to stderr; stdout receives exactly one
    JSON object, the command's result record, whether it succeeded or not. A
    usage error raised as SystemExit(<message>) becomes
    {"ok": false, "error": {"class": "usage", "message": ...}} with exit code
    2, so a caller never has to parse prose to learn what happened.
    """
    import contextlib

    res = _result(args)
    stdout = sys.stdout
    rc = 1
    try:
        with contextlib.redirect_stdout(sys.stderr):
            rc = args.func(args)
    except SystemExit as e:
        code = e.code
        if isinstance(code, str):
            res["error"] = {"class": "usage", "message": code}
            rc = 2
        else:
            rc = 0 if code is None else int(code)
            if rc:
                res.setdefault("error", {"class": "exit", "message": f"exit {rc}"})
    rc = 0 if rc is None else int(rc)
    res["ok"] = rc == 0
    res["exit_code"] = rc
    if rc and "error" in res and "class" not in res["error"]:
        res["error"]["class"] = res["error"].get("stage", "error")
    stdout.write(json.dumps(res, indent=1, default=str) + "\n")
    stdout.flush()
    return rc


if __name__ == "__main__":
    sys.exit(main())
