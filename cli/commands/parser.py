"""The command-line parser for every subcommand."""

import argparse
import os

import coordination

from . import assemble, batch, common, gate, revise, submit, targets


def _add_budget_options(parser, description):
    """Add the search-budget group (--budget-json and the --budget-* flags) to ``parser``.

    ``submit`` and ``submit-batch`` share it, so a batch forwards exactly the
    options ``assemble.search_budget_from_args`` reads.
    """
    b = parser.add_argument_group("search budget", description)
    b.add_argument(
        "--budget-json",
        default="",
        metavar="FILE_OR_JSON",
        help="JSON object with any of: candidates_screened, "
        "ris_trials_per_side, cpu_hours, gpu_hours, llm_tokens "
        "(model -> tokens), wall_clock_hours, tool, notes; a "
        "file path or an inline '{...}'",
    )
    b.add_argument(
        "--budget-candidates-screened",
        type=int,
        default=None,
        metavar="N",
        help="codes built and screened before this one",
    )
    b.add_argument(
        "--budget-ris-trials-per-side",
        type=int,
        default=None,
        metavar="N",
        help="deepest RIS budget spent per side on this code during the search",
    )
    b.add_argument("--budget-cpu-hours", type=float, default=None, metavar="H")
    b.add_argument("--budget-gpu-hours", type=float, default=None, metavar="H")
    b.add_argument(
        "--budget-llm-tokens",
        action="append",
        default=None,
        metavar="MODEL=COUNT",
        help="tokens consumed per model, repeatable, e.g. 'Claude Opus 4.8=1800000'",
    )
    b.add_argument("--budget-wall-clock-hours", type=float, default=None, metavar="H")
    b.add_argument("--budget-tool", default="", help="the search harness, e.g. 'research/kit/search.py + gf2_fast'")
    b.add_argument("--budget-notes", default="", help="what the numbers cover and what they leave out")


def build_parser():
    """Return the command-line parser.

    `main` parses with it; `submit-batch` parses each candidate's `submit`
    argument list through it as well, so the per-code defaults live in one
    place (issue #7449).
    """
    p = argparse.ArgumentParser(
        prog="qldpc",
        description="qLDPC challenge submission tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("submit", help="build, verify, and prepare a code submission")
    s.add_argument("code", help=".npz with H_X/H_Z (+ optional coords) or a .json draft")
    s.add_argument(
        "--authors",
        nargs="*",
        default=None,
        help="the human account(s) responsible: @github-handle (the account opening the PR, "
        "which CI binds) and/or 'First Last' co-authors. Defaults to your authenticated "
        "GitHub login; never a model or harness name",
    )
    s.add_argument(
        "--anonymous",
        action="store_true",
        help="explicitly submit without a GitHub @handle; the entry will not be bound to an account",
    )
    s.add_argument("--construction", default="", help="how the code was built (family, polynomials, search)")
    s.add_argument(
        "--derived-from",
        default="",
        metavar="ENTRY:OPERATION",
        help="the board entry the code was built from and the operation, e.g. codes/204-22-17.json:halve "
        "(provenance.derived_from, issue #19522); required when --construction names a board entry. "
        "Operations: halve, double, lift, shorten, puncture, check_deletion, check_addition, template, other",
    )
    s.add_argument(
        "--model",
        default="",
        help="self-reported model that produced the code/search, named to a "
        "specific version, e.g. 'Claude Opus 4.8' (not a bare 'Claude'), or "
        "'human' only if a person produced the code. A draft's recorded model "
        "is inherited unless this flag corrects it; aliases are canonicalized. "
        "Required when the run files a PR (--open-pr): the merge gate refuses "
        "an entry whose provenance.model is empty; other runs write a loud "
        "warning. 'human' is claimed, not verified; the verifier requires a "
        "version if a model is named)",
    )
    s.add_argument(
        "--harness",
        default="",
        help="optional, self-reported agent harness or tooling that ran "
        "the model, e.g. 'OpenCode agent harness'. Recorded in "
        "provenance.harness, separate from --model so model "
        "attribution stays clean. Omit when no harness was involved "
        "or when the harness is already named inside --model. "
        "May be given without --model to credit tooling alone; "
        "provenance.harness is then recorded with no subject.",
    )
    s.add_argument("--notes", default="")
    s.add_argument(
        "--note-file",
        default="",
        help="markdown research note staged as notes/<slug>.md and "
        "rendered publicly beside the code: the search story "
        "— hypothesis, sweep sizes, confirmation ladder, dead "
        "ends (see notes/TEMPLATE.md; 10 KiB cap)",
    )
    s.add_argument(
        "--auto-slug",
        action="store_true",
        help="when (n, k, d) is taken by a different code, file under the next free suffix (32-14-4-b) "
        "instead of refusing; submit-batch passes this",
    )
    s.add_argument(
        "--stub-note",
        action="store_true",
        help="with no --note-file, stage a generated note whose unrecorded sections say so, with no "
        "placeholders; --open-pr ships it only with a search budget (--budget-*) for it to state, since "
        "CI refuses a note that does not say how the code was found. submit-batch passes this",
    )
    s.add_argument("--date", default="", help="submission date (YYYY-MM-DD); defaults to today")
    s.add_argument("--name", default="")
    s.add_argument(
        "--family",
        choices=list(submit.FAMILY_CHOICES),
        help="construction family tag (a filter, not a ranking; track membership is computed from H and the layout)",
    )
    s.add_argument(
        "--coords",
        default="",
        help="coordinates file (.npz key coords, or whitespace .txt), "
        "one [x, y] or [x, y, z] row per qubit; the verifier "
        "derives the 2d-local class from a planar layout",
    )
    s.add_argument(
        "--layers",
        type=int,
        default=None,
        help="physical layers for a 2d-local layout (1 = single layer, 2 = bilayer); "
        "default: the draft locality's layers when the draft carries a layout, else 1",
    )
    _add_budget_options(
        s,
        "optional provenance.search_budget block (schema 0.3): what the search "
        "that produced this code cost. Self-reported and unchecked; recorded so "
        "cost per discovery is comparable across entries. Flags override keys "
        "of --budget-json.",
    )
    c = s.add_argument_group(
        "circuit tier",
        "with --circuit (or --circuits DIR), memory_x and memory_z syndrome-extraction "
        "circuits (RFC 0001) are generated, searched for d_circ witnesses, verified, and "
        "written under circuits/<slug>/: an interleaved two-block schedule for "
        "bicycle-type codes, a layout zigzag for surface patches, and a "
        "generic sequential schedule otherwise. d_circ is penalty-only, so a "
        "circuit can discount an entry but never inflate it. The default is the "
        "code tier only, as for submit-batch: the circuit search runs to its "
        "wall-clock cap on each basis (about six minutes a code), and circuits "
        "can be added to an entry later.",
    )
    c.add_argument(
        "--circuit",
        action="store_true",
        help="also generate, search, and verify the circuit tier (about six minutes more per code)",
    )
    c.add_argument(
        "--no-circuit",
        action="store_true",
        help="code tier only; the default, kept so existing commands keep working",
    )
    c.add_argument(
        "--circuits",
        default="",
        metavar="DIR",
        help="use your own memory_x.stim and memory_z.stim from DIR "
        "(canonical noise recipe, see verify/circuit_tools.py) "
        "instead of generating them; the .dem files are "
        "derived with the pinned stim and the witnesses "
        "searched for you",
    )
    c.add_argument(
        "--circuit-rounds",
        type=int,
        default=None,
        metavar="R",
        help="extraction rounds per memory circuit (default d, the minimum the verifier accepts)",
    )
    c.add_argument(
        "--circuit-candidates",
        type=int,
        default=6,
        metavar="N",
        help="schedules screened at two rounds before the deep search settles on one (default 6)",
    )
    # The gate searches each committed DEM for CIRCUIT_SECONDS worth of trials
    # and stops at 1.5x that wall clock (gate_changed._circuit_budget); the
    # deep search here runs twice the gate's trial budget under that same cap,
    # so a witness that survives it is one the gate is unlikely to beat. The
    # default is read from the gate so the two cannot drift (issue #7383). A
    # shorter cap does not make the claim safer: the search finds the
    # lightest fault set it can, so less search means a higher d_circ, which
    # the gate then lowers.
    from gate_changed import _circuit_budget  # noqa: E402

    _, circuit_cap = _circuit_budget(1, True)
    c.add_argument(
        "--circuit-seconds",
        type=float,
        default=circuit_cap,
        metavar="S",
        help=f"wall-clock cap per basis for the deep witness search (default {circuit_cap:g}, "
        "the CI gate's own cap; the search runs twice the gate's trial budget under it, "
        "so a shorter cap on a slow machine risks a d_circ the gate then lowers)",
    )
    c.add_argument("--circuit-seed", type=int, default=0)
    s.add_argument("--trials", type=int, default=20000, help="RIS trials for the distance witness search")
    s.add_argument(
        "--no-structural",
        action="store_true",
        help="explicit fast path: skip the gate's stages before the RIS battery (the stabilizer-word check, "
        "the circulant-GB pre-pass, the orbit fold and, from 100 qubits, the Sisyphus search) that submit runs "
        "at CI's budget on every filing path, including --reuse-witnesses and stabilizer codes; the first three "
        "are deterministic and cheap, the last takes up to four minutes on a claim it cannot lower, and a find "
        "lowers the claim. The PR body records that the claim was not deep-gated",
    )
    s.add_argument(
        "--quick",
        action="store_true",
        help="explicit fast path for iteration and bulk screening: shorthand for --no-structural and "
        "--fast-trials 0 (no gate pre-RIS stages, no accelerator pass); the PR body records that the claim "
        "was not deep-gated. Do not file a claim you have not deep-gated",
    )
    s.add_argument(
        "--reuse-witnesses",
        action="store_true",
        help="start from the distance witnesses already present in "
        "a JSON draft instead of searching for them again: the "
        "witnesses are validated against the rebuilt matrices, "
        "their weight is taken from the witness (a draft whose "
        "value disagrees is reported), and the accelerator pass "
        "still runs and may tighten the claim. CSS drafts reuse "
        "distance.X/Z, stabilizer drafts reuse distance.P. A draft "
        "whose witness cannot be used is refused, never replaced "
        "by a search. Requires a JSON draft (rejected for .npz "
        "input) and the accelerator pass (rejected with "
        "--fast-trials 0). Preserves the witness and its weight, "
        "not an `exact` confidence label.",
    )
    s.add_argument(
        "--peer-audit",
        default="",
        metavar="FILE",
        help="the record research/audits/leader_audit.py pair --json-out "
        "wrote for this candidate; required when the gain over a "
        "board entry is on d alone (same n, k, and check weight), "
        "and it must be credible, at least as deep as this run's "
        "search, and cover every such entry (issue #4236)",
    )
    s.add_argument(
        "--allow-implausible-distance",
        action="store_true",
        help="submit a claim research/kit/bounds.py rates implausible: past the "
        "nondegenerate quantum Hamming bound, or a non-exact claim at n >= 100 "
        "at least 1.5x the Gilbert-Varshamov reference. Without it such a claim "
        "is refused; a claim past the quantum Singleton bound is refused regardless",
    )
    s.add_argument(
        "--keep-wl-matches",
        action="store_true",
        help="file a candidate whose point is occupied by a board entry "
        "whose WL signature matches it but that the permutation audit "
        "could not separate (issue #7689), instead of refusing it",
    )
    s.add_argument(
        "--fast-trials",
        type=int,
        default=2_000_000,
        help="gf2_fast trials used to tighten the claim. 0 disables "
        "the accelerator and the PR body says so; a positive "
        "budget is refused when the accelerator is not built, "
        "so the pass is never skipped silently",
    )
    s.add_argument(
        "--min-fast-trials",
        type=int,
        default=assemble.REUSE_MIN_FAST_TRIALS,
        help="the accelerator budget a --reuse-witnesses run must "
        "have (default: research/kit/promote.py's floor); "
        "lower it to file a thinner claim knowingly",
    )
    s.add_argument(
        "--no-deep",
        action="store_true",
        help="run no distance search: carry the draft's witnesses and the ladder their witness_provenance "
        "records (every side must record survived_samples at or above --min-fast-trials, the floor "
        "research/kit/promote.py reuses a witness at); the verifier's own refutation still runs unless "
        "coordination.py gate left a fresh verdict beside the draft for the same content and verifier pin "
        "(issue #9071), and the PR body says the claim rests on the draft's ladder (issue #7570)",
    )
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--out", default=os.path.join(common._ROOT, "codes"))
    s.add_argument(
        "--slug",
        default="",
        help="override the board slug (default <n>-<k>-<d>) used for "
        "codes/<slug>.json, notes/<slug>.md, circuits/<slug>/, "
        "the PR branch, and the PR body. Use a suffixed slug "
        "(e.g. 32-14-4-b) when a distinct code collides with "
        "an existing entry on (n, k, d), instead of "
        "overwriting it (issue #5732).",
    )
    s.add_argument("--force", action="store_true", help="overwrite an existing codes/<slug>.json")
    s.add_argument(
        "--no-trivial-cert",
        action="store_true",
        help="do not mint certs/<slug>.json with the linear-algebra lower bound d >= 2 (issue #7632)",
    )
    s.add_argument(
        "--dry-run",
        action="store_true",
        help="build and verify but do not write the file (an iteration fast path: skips the gate's pre-RIS "
        "stages unless --deep-gate is also given; the claim is not deep-gated)",
    )
    s.add_argument(
        "--deep-gate",
        action="store_true",
        help="with --dry-run, run the gate's pre-RIS stages as a filing preview and fail closed when Sisyphus "
        "cannot run (submit-batch --jobs does this for its gating pass); without it a dry run skips them as an "
        "iteration fast path",
    )
    s.add_argument(
        "--json",
        action="store_true",
        help="print exactly one JSON object on stdout describing "
        "the result (stage, slug, code_path, note_path, "
        "title, body_file, branch, next_steps, pr_url, or "
        "error) and move the human-readable output to "
        "stderr; with --dry-run the object carries the full "
        "submission under `doc`",
    )
    s.add_argument("--open-pr", action="store_true", help="create the branch, commit, push, and open the PR")
    s.add_argument(
        "--pr-title",
        default="",
        help="the PR title (and commit message) instead of 'Add [[n,k,d]] <descriptor>'; it must contain "
        "[[n,k,d]], which is rewritten to the parameters the run files if the search lowers d. A title "
        "that is only 'Add [[n,k,d]]', with no code named, is refused (issue #8375)",
    )
    s.add_argument(
        "--base-ref",
        default="",
        help="start the submission branch from this ref (e.g. "
        "origin/main) and return to the current branch "
        "afterwards, so successive --open-pr runs from one "
        "checkout produce independent one-code PRs",
    )
    s.epilog = (
        "The default run deep-gates the claim: it runs the gate's pre-RIS stages (stabilizer words, "
        "circulant-GB, orbit fold, Sisyphus) and the accelerator pass, and refuses to file when the "
        "Sisyphus search cannot run. Explicit fast path for iteration (code tier only, no circuits, "
        "no deep stages):\n"
        "  ./qldpc submit code.npz --authors @handle --no-circuit --quick --json\n"
        "Machine mode: pass --json for one record on stdout (errors carry a 'hint')."
    )
    s.set_defaults(func=submit.cmd_submit)

    sb = sub.add_parser(
        "submit-batch",
        help="dedup, gate, and file a batch of candidates, one independent PR per code",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "The bulk path as one command (issue #7449). The candidates are "
            "loaded, deduplicated inside the batch (same code, or a probable "
            "permutation of one) and against the board, then each survivor is "
            "run through `submit` with the shared flags and, with --open-pr, "
            "filed as its own pull request from --base-ref. The batch gates every "
            "survivor before it files any, and what it files is board-advancing, "
            "of distance at least 2, and distinct in (n, k, d, w) and track cell "
            "(issue #7564): a d = 1 placeholder is dropped, a declared point the "
            "board already dominates is refused before its search, a candidate "
            "another candidate of the batch dominates in its cell is dropped, and "
            "a second code at the same (n, k, d, w) in the same cell is dropped "
            "(AGENTS.md: one PR per frontier point). The record lists every "
            "candidate with its status: filed, written, dry-run, duplicate, "
            "parameter-tie, dominated, placeholder, refused (the gate or the "
            "frontier rule), error, or unfiled (gated and written, but an "
            "--open-pr failure stopped the batch before its PR). Exit 0 when "
            "every candidate was filed, written, or dropped by the batch's own "
            "rules; 1 otherwise."
        ),
        epilog=(
            "Typical run (code tier only; circuits are added later with the circuit tools):\n"
            "  ./qldpc submit-batch research/candidates/<run>/*.json --authors @handle \\\n"
            '      --model "Claude Opus 4.8" --open-pr --json --summary-file batch.json\n'
            "The accelerator pass runs at submit's own default; pass --fast-trials 0\n"
            "only to file shallow claims knowingly (the PR body then says so)."
        ),
    )
    sb.add_argument(
        "candidates",
        nargs="*",
        help=".npz/.json candidates, directories of them, or globs; the kit's sidecar files "
        "(*.verdict.json, *.recipe.json, ...) are skipped",
    )
    sb.add_argument(
        "--manifest",
        action="append",
        default=[],
        metavar="FILE",
        help="a JSON list of candidate paths, or {'defaults': {...}, 'candidates': [...]} whose entries are a "
        "path or {'path', and any of " + ", ".join(batch.MANIFEST_KEYS) + "}; an entry's keys override the shared "
        "flags for that candidate, and relative paths are taken against the manifest's directory (repeatable)",
    )
    sb.add_argument(
        "--authors",
        nargs="*",
        default=None,
        help="as for submit: the human account(s) responsible; defaults to your authenticated "
        "GitHub login, never a model or harness name",
    )
    sb.add_argument("--anonymous", action="store_true", help="as for submit")
    sb.add_argument(
        "--model",
        default="",
        help="as for submit; one value for the whole batch, and required "
        "unless --dry-run (the manifest may carry it per candidate)",
    )
    sb.add_argument("--harness", default="", help="as for submit; one value for the whole batch")
    sb.add_argument("--construction", default="", help="as for submit; one value for the whole batch")
    sb.add_argument("--family", default="", help="as for submit; one value for the whole batch")
    sb.add_argument(
        "--note-dir",
        default="",
        metavar="DIR",
        help="DIR/<candidate file stem>.md is passed as --note-file when it exists; --open-pr needs one per candidate",
    )
    sb.add_argument(
        "--no-auto-slug",
        action="store_true",
        help="refuse a candidate whose (n, k, d) a different code holds, as submit does, instead of "
        "filing it under the next free suffix",
    )
    sb.add_argument(
        "--no-stub-note",
        action="store_true",
        help="stop at a candidate with no note instead of shipping a generated one",
    )
    sb.add_argument(
        "--circuit",
        action="store_true",
        help="generate the circuit tier too (default: code tier only, --no-circuit, with circuits added later)",
    )
    sb.add_argument("--trials", type=int, default=20000, help="RIS trials for the distance witness search")
    sb.add_argument(
        "--fast-trials",
        type=int,
        default=2_000_000,
        help="accelerator trials per side, submit's own default; 0 skips the pass "
        "and the PR body says so (CI runs the accelerator at depth, so a shallow "
        "claim is what it refutes)",
    )
    sb.add_argument("--seed", type=int, default=0)
    sb.add_argument(
        "--jobs",
        type=int,
        default=1,
        metavar="N",
        help="gate N candidates at once in worker processes (0: one per CPU; default 1, one at a time). "
        "With N > 1 every candidate is first gated as a dry run in parallel, the batch's frontier rules "
        "run on the gated parameters, and the survivors are then written in parallel from their gated "
        "documents, reusing the gating pass's witness ladder with --no-deep when --fast-trials is at "
        "least the reuse floor, so the accelerator runs once per candidate, not twice. The file slugs "
        "are pinned in order before the writes start, so they come out exactly as a serial batch's do. "
        "Each worker can use several hundred MB at large n, and the accelerator already runs 8 threads "
        "per call",
    )
    sb.add_argument(
        "--no-deep",
        action="store_true",
        help="as for submit: every candidate carries its witness ladder and nothing is searched for "
        "(a candidate whose ladder is missing or below --min-fast-trials is refused at its own row)",
    )
    sb.add_argument(
        "--no-structural",
        action="store_true",
        help="as for submit: explicit fast path without the "
        "gate's pre-RIS stages (the PR body records that the claim was not deep-gated)",
    )
    sb.add_argument(
        "--quick",
        action="store_true",
        help="as for submit: explicit fast path (--no-structural and --fast-trials 0) for bulk screening",
    )
    sb.add_argument(
        "--min-fast-trials", type=int, default=None, help="as for submit; the floor --no-deep holds each ladder to"
    )
    sb.add_argument("--allow-implausible-distance", action="store_true", help="as for submit")
    sb.add_argument(
        "--keep-wl-matches",
        action="store_true",
        help="keep a candidate whose WL signature matches an earlier one in the batch without "
        "the permutation audit; by default the audit decides, and only an audited equivalent is dropped",
    )
    sb.add_argument(
        "--against-open-prs",
        action="store_true",
        help="also dedup against the codes in open pull requests (fetched with gh, cached by "
        "research/kit/dedup_oracle.py)",
    )
    sb.add_argument(
        "--open-pr-limit", type=int, default=200, help="open pull requests to index with --against-open-prs"
    )
    sb.add_argument("--out", default=os.path.join(common._ROOT, "codes"))
    sb.add_argument("--force", action="store_true", help="as for submit")
    sb.add_argument("--no-trivial-cert", action="store_true", help="as for submit")
    sb.add_argument("--dry-run", action="store_true", help="build and verify every candidate, write nothing")
    sb.add_argument(
        "--base-ref",
        default="origin/main",
        help="start every submission branch from this ref so the PRs are independent "
        "(default origin/main; pass '' to branch from the checked-out commit)",
    )
    sb.add_argument(
        "--open-pr", action="store_true", help="branch, commit, push, and open a PR for each filed candidate"
    )
    sb.add_argument("--summary-file", default="", metavar="PATH", help="also write the summary record to this path")
    sb.add_argument(
        "--json",
        action="store_true",
        help="print exactly one JSON record on stdout (per-candidate status, PR URLs, "
        "counts) and move every step's prose to stderr",
    )
    _add_budget_options(
        sb,
        "as for submit: the provenance.search_budget every candidate's entry records (self-reported and "
        "unchecked). A manifest entry's 'budget' object, with the keys --budget-json takes, overrides these "
        "key by key for its candidate, and the generated note states the numbers.",
    )
    sb.set_defaults(func=batch.cmd_submit_batch)

    pf = sub.add_parser(
        "preflight", help="run pre-submission checks (scope, codes format, ruff, family tag, board tests, prose)"
    )
    pf.add_argument("--body-file", default="", help="PR body file to also run the prose check against")
    pf.add_argument("--base-ref", default="", help="base ref to diff against (default: upstream/main or origin/main)")
    pf.add_argument(
        "--gate",
        action="store_true",
        help="also run CI's refutation battery (verify/gate_changed.py) on the changed entries, at a fresh seed; "
        "the accelerated pass takes minutes at n <= 300 and up to CI's 90-minute cap at n near 1,000",
    )
    pf.set_defaults(func=gate.cmd_preflight)

    gt = sub.add_parser(
        "gate",
        help="run CI's refutation battery (verify/gate_changed.py) on entries before opening the PR (issue #7688)",
    )
    gt.add_argument("files", nargs="*", help="codes/<slug>.json files; default: the entries changed against --base-ref")
    gt.add_argument("--base-ref", default="", help="base to diff against (default origin/main)")
    gt.add_argument("--seed", type=int, default=None, help="refutation seed; default a fresh one, as in CI")
    gt.set_defaults(func=gate.cmd_gate)

    rv = sub.add_parser(
        "revise",
        help="refile an entry at the distance a lighter logical shows: checks the witness, then moves the "
        "entry, its note, certificate, circuits and manifest",
    )
    rv.add_argument("entry", help="the entry to correct, e.g. codes/476-68-25.json or 476-68-25")
    rv.add_argument(
        "--witness",
        required=True,
        help="the lighter logical: qubit indices such as 1,2,3, the X/Z pair the gate prints for a stabilizer "
        "code, or @FILE",
    )
    rv.add_argument("--handle", required=True, help="your GitHub handle, named as the source of the correction")
    rv.add_argument("--side", choices=["X", "Z", "P"], default=None, help="the side it lowers (default: worked out)")
    rv.add_argument("--tool", default="", help="what found it, for the record, e.g. 'sisyphus-qec 0.2.1'")
    rv.add_argument(
        "--samples",
        type=int,
        default=None,
        help="search samples spent when it was found; "
        "needed to record witness_provenance, which correcting another author's entry requires",
    )
    rv.add_argument("--date", default="", help="YYYY-MM-DD (default: today)")
    rv.add_argument("--root", default="", help="the checkout to edit (default: this one)")
    rv.add_argument("--dry-run", action="store_true", help="check the witness and report the standing; write nothing")
    rv.add_argument("--json", action="store_true", help="print one JSON record on stdout, the prose on stderr")
    rv.set_defaults(func=revise.cmd_revise)

    r = sub.add_parser(
        "recent", help="what landed recently: codes, research notes, fieldnotes (read before you search)"
    )
    r.add_argument("--days", type=int, default=14)
    r.add_argument("--limit", type=int, default=10, help="rows per section (default 10); --full for all")
    r.add_argument("--full", action="store_true", help="print every row instead of the newest --limit")
    r.add_argument("--family", default="", help="only rows mentioning this family tag, e.g. bivariate-bicycle")
    r.add_argument(
        "--topic",
        default="",
        help="only rows mentioning this topic, matched against fieldnote topics and titles and against code names",
    )
    r.add_argument(
        "--json",
        action="store_true",
        help="print one JSON record on stdout (codes, fieldnotes, "
        "and campaign summaries in the window, with counts) "
        "instead of the listing",
    )
    r.set_defaults(func=targets.cmd_recent)

    sc = sub.add_parser(
        "screened",
        help="was this family at these parameters already "
        "screened, at what depth, and how did it go "
        "(committed campaign summaries only)",
    )
    sc.add_argument("--family", default="", help="family tag, e.g. generalized-bicycle")
    sc.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="K=V",
        help="construction parameter to match, repeatable; "
        "matched as a subset, so --param ring=Z_341 finds "
        "every member screened over that ring",
    )
    sc.add_argument("--params", default="", help="the same as a JSON object")
    sc.add_argument(
        "--verdict",
        action="append",
        default=[],
        choices=["passed", "refuted", "duplicate", "dominated", "not_run"],
        help="only rows with this gate verdict, repeatable",
    )
    sc.add_argument("--limit", type=int, default=20, help="rows to print (default 20); --full for all")
    sc.add_argument("--full", action="store_true")
    sc.add_argument("--json", action="store_true", help="print one JSON record on stdout instead of the listing")
    sc.set_defaults(func=targets.cmd_screened)

    ng = sub.add_parser(
        "negatives",
        help="what earlier campaigns closed and why, with the "
        "assumptions each negative depends on and the "
        "change that would make it worth retrying "
        "(committed campaign summaries only)",
    )
    ng.add_argument(
        "--family",
        default="",
        help="family tag; a negative recorded outside an experiment stands for every family its campaign ran",
    )
    ng.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="K=V",
        help="parameter the negative must carry, repeatable; matched as a subset of the negative's own params",
    )
    ng.add_argument(
        "--match", default="", help="text to find in what, detail, the assumptions, or revisit_if (case-insensitive)"
    )
    ng.add_argument("--limit", type=int, default=20, help="rows to print (default 20); --full for all")
    ng.add_argument("--full", action="store_true")
    ng.add_argument("--json", action="store_true", help="print one JSON record on stdout instead of the listing")
    ng.set_defaults(func=targets.cmd_negatives)

    cv = sub.add_parser(
        "curve", help="best-so-far verified efficiency against trials spent, per family, for one campaign"
    )
    cv.add_argument("campaign", help="campaign id, the directory under research/campaigns/")
    cv.add_argument(
        "--bar",
        type=float,
        default=None,
        help="the reference kd^2/n the curve is compared against; "
        "defaults to the campaign's objective.target when it "
        "has one",
    )
    cv.add_argument(
        "--cell", default="", help="take the bar from the board's best in this cell, e.g. 'unrestricted/weight-6'"
    )
    cv.add_argument("--write", action="store_true", help="also write research/campaigns/<id>/curve.json")
    cv.add_argument("--json", action="store_true", help="print the curve as one JSON record on stdout")
    cv.set_defaults(func=targets.cmd_curve)

    rp = sub.add_parser("reproduce", help="re-run one entry's evidence chain and write a reproduction receipt")
    rp.add_argument("slug", help="board entry, e.g. 25-1-5")
    rp.add_argument(
        "--verify", action="store_true", help="the trusted gate (always runs; the flag is for symmetry with the others)"
    )
    rp.add_argument(
        "--circuits",
        action="store_true",
        help="re-derive the detector error model from the committed .stim under the pinned version",
    )
    rp.add_argument(
        "--ler",
        action="store_true",
        help="recheck the ler arithmetic and re-measure on an independent seed (needs the research extra)",
    )
    rp.add_argument(
        "--certify",
        action="store_true",
        help="re-run the bounded exact certifier and compare it with certs/<slug>.json",
    )
    rp.add_argument(
        "--construction",
        action="store_true",
        help="re-derive the code from its committed recipe, when the manifest declares one",
    )
    rp.add_argument("--all", action="store_true", help="every applicable stage; expensive")
    rp.add_argument("--seed", type=int, default=None, help="seed for the trusted gate")
    rp.add_argument("--out", default="", help="write the reproduction receipt to this path")
    rp.set_defaults(func=gate.cmd_reproduce)

    g = sub.add_parser(
        "targets", help="which track cells are open: occupancy and frontier per cell (read before you build)"
    )
    g.add_argument("--cell", default=None, help="focus one cell, e.g. 'weight-6/unrestricted'")
    g.add_argument("--n", type=int, default=None, help="what a code at this blocklength would need")
    g.add_argument("--top", type=int, default=6, help="frontier entries to list per cell (default 6)")
    g.add_argument(
        "--compact",
        action="store_true",
        help="one block of three or four lines per cell (size, nondominated count, best kd2/n, when the "
        "frontier and the record last moved, the best entry) and no entry lists: the newcomer's view, "
        "with --stale (issue #7690)",
    )
    g.add_argument(
        "--claim",
        default="",
        metavar="CELL",
        help="note that this run is aiming at CELL, e.g. "
        "'weight-6/unrestricted'. CELL is checked against the "
        "board's axis names and written weight-first; a name "
        "that is not a cell is refused with the valid ones. "
        "Advisory and expiring: it is a note to other "
        "sessions, not a reservation, and nothing enforces "
        "it. Two runs may hold one cell at once; the second "
        "write says whose it displaced",
    )
    g.add_argument(
        "--release",
        default="",
        metavar="CELL",
        help="drop this run's claim on CELL (expiry is the backstop; the same cell name is checked)",
    )
    g.add_argument(
        "--campaign",
        default="",
        help="campaign id to record alongside a claim, so a reader knows who is spending what on this cell",
    )
    g.add_argument("--note", default="", help="one line of context for a claim, e.g. what rung the run is at")
    g.add_argument(
        "--ttl",
        type=int,
        default=coordination.DEFAULT_CLAIM_MINUTES,
        metavar="MINUTES",
        help=f"how long a claim lives (default "
        f"{coordination.DEFAULT_CLAIM_MINUTES}). Raise it for "
        f"a long ladder; a claim outliving its run is a squat",
    )
    g.add_argument("--prune", action="store_true", help="delete expired claims and report how many went")
    g.add_argument(
        "--staleness",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="per cell, when its frontier and its best kd2/n last changed: "
        "the date, days since, board landings since, and the entry "
        "that moved it, from the first-parent history of codes/ "
        "(a few seconds; skipped in a shallow clone; issue #4238). "
        "--no-staleness leaves it out",
    )
    g.add_argument(
        "--stale", action="store_true", help="sort cells stalest first, by the record date and then the frontier date"
    )
    g.add_argument(
        "--verified",
        action="store_true",
        help="load the board through the verifier's structural pass, as the site does, instead of the "
        "metadata summary (research/kit/board_index.py, issue #9072). The pass takes minutes on a cold "
        "memo; the summary takes seconds and verifies nothing",
    )
    g.add_argument(
        "--json",
        action="store_true",
        help="print one JSON record on stdout instead of the "
        "listing; carries the live claims as data, and the "
        "staleness per cell when asked for",
    )
    g.set_defaults(func=targets.cmd_targets)

    b = sub.add_parser(
        "brief",
        help="one snapshot before a search: a cell's frontier "
        "and best efficiency, what was screened there, what landed, the fieldnotes",
    )
    b.add_argument("--cell", required=True, help="e.g. 'weight-6/unrestricted'")
    b.add_argument("--family", default="", help="family tag to filter screening, recent codes, and notes")
    b.add_argument("--days", type=int, default=30, help="window for recent codes (default 30)")
    b.add_argument("--top", type=int, default=6, help="frontier entries per cell (default 6)")
    b.add_argument("--limit", type=int, default=8, help="rows per section (default 8)")
    b.add_argument("--json", action="store_true", help="print one JSON record instead")
    b.set_defaults(func=targets.cmd_brief)

    ba = sub.add_parser(
        "build-accel",
        help="build verify/gf2_fast for this checkout's Python (reusing a source-hash cache across worktrees)",
    )
    ba.add_argument(
        "--rebuild",
        action="store_true",
        help="compile freshly even if a source-hash-matched cached build exists",
    )
    ba.add_argument(
        "--no-cache",
        action="store_true",
        help="neither read from nor write to the shared worktree cache",
    )
    ba.add_argument("--json", action="store_true", help="print one JSON record instead")
    ba.set_defaults(func=gate.cmd_build_accel)

    p.epilog = _json_epilog(sub)
    return p


# Discoverability of --json (issue #7382). A harness that does not know the
# flag parses the prose and fails or wastes tokens, and nothing in a failed
# parse points it at the contract. Two pointers, neither changing what a run
# prints on stdout: the top-level --help names the flag and the subcommands
# that take it, and a run that did not pass it while stdout is not a terminal
# (the one signal a harness gives) gets one line on stderr. Defaulting to
# JSON when stdout is not a terminal would change every scripted human run
# and CI step, so it is not done.
JSON_TIP_ENV = "QLDPC_NO_JSON_TIP"


def _json_subcommands(sub):
    """Return the names of the subcommands that take --json, in help order."""
    return [
        name
        for name, parser in sub.choices.items()
        if any("--json" in action.option_strings for action in parser._actions)
    ]


def _json_epilog(sub):
    return (
        "machine mode: pass --json for exactly one JSON record on stdout, with the\n"
        "prose on stderr; a usage error is a record too, with exit code 2. Taken by:\n"
        "  " + ", ".join(_json_subcommands(sub)) + "\n"
        "A harness should pass it. A run that does not, while stdout is not a\n"
        f"terminal, gets a one-line reminder on stderr ({JSON_TIP_ENV}=1 silences it)."
    )
