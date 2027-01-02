"""`qldpc submit` never skips the accelerator pass silently, and the PR body states the depth.

The generalized-bicycle filings of 2026-11-17 reached CI with claims its own
pass refuted by a factor of two or three: the entries carried 2,000-sample
surrogate witnesses and nothing deeper, because a positive --fast-trials
budget was skipped without a word when the C++ accelerator was not built,
and a --reuse-witnesses budget below the floor only printed a warning.
"""

import argparse
import json
import os
import sys

import numpy as np
import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "cli"))
import qldpc  # noqa: E402
from commands import assemble  # noqa: E402


def _ns(**over):
    base = dict(trials=20000, fast_trials=2_000_000, reuse_witnesses=False, min_fast_trials=qldpc.REUSE_MIN_FAST_TRIALS)
    base.update(over)
    return argparse.Namespace(**base)


def test_a_positive_budget_is_refused_without_the_accelerator(monkeypatch):
    monkeypatch.setattr(qldpc.hd, "_fast", None)
    with pytest.raises(SystemExit, match="not built"):
        qldpc._accelerator_requirement(_ns())
    qldpc._accelerator_requirement(_ns(fast_trials=0))  # the explicit opt-out


def test_the_requirement_is_silent_when_the_accelerator_is_present(monkeypatch):
    monkeypatch.setattr(qldpc.hd, "_fast", object())
    qldpc._accelerator_requirement(_ns())


def test_reuse_below_the_floor_is_refused_unless_the_floor_is_lowered(monkeypatch):
    monkeypatch.setattr(qldpc.hd, "_fast", object())
    with pytest.raises(SystemExit, match="below the"):
        qldpc._reuse_accelerator_requirement(_ns(reuse_witnesses=True, fast_trials=2000))
    qldpc._reuse_accelerator_requirement(_ns(reuse_witnesses=True, fast_trials=2000, min_fast_trials=1000))
    qldpc._reuse_accelerator_requirement(_ns(reuse_witnesses=False, fast_trials=2000))


def test_the_depth_line_says_what_ran(monkeypatch):
    monkeypatch.setattr(qldpc.hd, "_fast", object())
    assert qldpc._depth_line(_ns()) == (
        "RIS 20,000 trials per side; accelerator 2,000,000 trials per side at pair depth 8"
    )
    assert qldpc._depth_line(_ns(fast_trials=0)) == (
        "RIS 20,000 trials per side; no accelerator pass (--fast-trials 0)"
    )
    assert qldpc._depth_line(_ns(reuse_witnesses=True)).startswith(
        "witnesses reused from the draft; accelerator 2,000,000"
    )
    monkeypatch.setattr(qldpc.hd, "_fast", None)
    assert qldpc._depth_line(_ns(fast_trials=0)).endswith("no accelerator pass (--fast-trials 0)")


# --no-deep (issue #7570): the draft's own ladder stands in for the search, or the run is refused


def _draft(tmp_path, survived=1_000_000, provenance=True, name="cand"):
    doc = json.load(open(os.path.join(_ROOT, "codes", "12-4-2.json")))
    for side in ("X", "Z"):
        doc["distance"][side].pop("witness_provenance", None)
        if provenance:
            wp = {"found_by": ["@me"], "date": "2026-11-28", "found_at_samples": 7, "tool": "a deep ladder"}
            if survived is not None:
                wp["survived_samples"] = survived
            doc["distance"][side]["witness_provenance"] = wp
    doc["schema_version"] = "0.2"
    doc.pop("locality", None)
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(doc))
    return str(path), doc


def test_no_deep_takes_the_ladder_the_draft_records_or_refuses(tmp_path):
    _, doc = _draft(tmp_path)
    args = _ns(no_deep=True)
    qldpc._no_deep_requirement(args, doc, ("X", "Z"))
    assert args.reuse_witnesses and args._ladder["X"]["survived_samples"] == 1_000_000
    assert args._ladder["Z"]["tool"] == "a deep ladder"
    # the floor is promote.py's, and --min-fast-trials lowers it knowingly
    _, thin = _draft(tmp_path, survived=2000)
    with pytest.raises(SystemExit, match="below the 1,000,000"):
        qldpc._no_deep_requirement(_ns(no_deep=True), thin, ("X", "Z"))
    qldpc._no_deep_requirement(_ns(no_deep=True, min_fast_trials=1000), thin, ("X", "Z"))
    # a ladder with no recorded survival depth, or no provenance at all, is unknown rather than deep
    _, unknown = _draft(tmp_path, survived=None)
    with pytest.raises(SystemExit, match="records no survived_samples"):
        qldpc._no_deep_requirement(_ns(no_deep=True), unknown, ("X", "Z"))
    _, bare = _draft(tmp_path, provenance=False)
    with pytest.raises(SystemExit, match="no usable witness_provenance"):
        qldpc._no_deep_requirement(_ns(no_deep=True), bare, ("X", "Z"))
    with pytest.raises(SystemExit, match="no JSON draft"):
        qldpc._no_deep_requirement(_ns(no_deep=True), None, ("X", "Z"))
    # without the flag the requirement is a no-op
    plain = _ns()
    qldpc._no_deep_requirement(plain, None, ("X", "Z"))
    assert not getattr(plain, "_ladder", None)


def test_no_deep_refuses_asymmetric_draft_whose_heavier_side_used_two_sided_pass(tmp_path):
    """A pre-#17030 draft with X != Z whose heavier side records gf2_fast must re-search (#18059)."""
    _, doc = _draft(tmp_path)
    doc["distance"]["X"]["value"] = 4
    doc["distance"]["Z"]["value"] = 2
    doc["distance"]["X"]["witness_provenance"]["tool"] = "gf2_fast"
    doc["distance"]["Z"]["witness_provenance"]["tool"] = "gf2_fast"
    with pytest.raises(SystemExit, match="heavier side \\(X=4 > Z=2\\).*two-sided pass"):
        qldpc._no_deep_requirement(_ns(no_deep=True), doc, ("X", "Z"))
    # once the heavier side carries a one-sided search, --no-deep accepts it
    doc["distance"]["X"]["witness_provenance"]["tool"] = "gf2_fast.dem_rand_witness"
    args = _ns(no_deep=True)
    qldpc._no_deep_requirement(args, doc, ("X", "Z"))
    assert args.reuse_witnesses
    # when both sides tie, neither side is strictly heavier than the reported word
    doc["distance"]["X"]["value"] = 2
    doc["distance"]["X"]["witness_provenance"]["tool"] = "gf2_fast"
    args_tie = _ns(no_deep=True)
    qldpc._no_deep_requirement(args_tie, doc, ("X", "Z"))
    assert args_tie.reuse_witnesses


def test_the_depth_line_and_the_claim_depth_say_the_ladder_carried_the_claim(monkeypatch):
    monkeypatch.setattr(qldpc.hd, "_fast", object())
    ladder = {
        "X": {"survived_samples": 2_000_000, "found_at_samples": 3, "tool": "gf2_fast", "seeds": [1]},
        "Z": {"survived_samples": 1_500_000, "found_at_samples": 9, "tool": "gf2_fast", "seeds": [2]},
    }
    args = _ns(no_deep=True, _ladder=ladder)
    assert qldpc._depth_line(args) == (
        "witnesses carried from the draft's own ladder (X survived 2,000,000 samples (gf2_fast); "
        "Z survived 1,500,000 samples (gf2_fast)); no search run by submit (--no-deep)"
    )
    assert qldpc._claim_depth(args) == (1_500_000, None)
    # the flag without a ladder (nothing was checked) falls back to what the budget flags say
    assert qldpc._claim_depth(_ns(no_deep=True)) == (2_000_000, 8)


@pytest.fixture
def _no_board(monkeypatch):
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda: [])
    monkeypatch.setattr(qldpc, "_board_identities", lambda: ([], lambda rep: (set(), set())))


def _record(capsys):
    captured = capsys.readouterr()
    assert captured.out.strip().startswith("{") and captured.out.count("\n{") == 0
    return json.loads(captured.out), captured.err


def test_no_deep_submits_the_draft_without_a_search(tmp_path, capsys, _no_board):
    path, _ = _draft(tmp_path)
    out = str(tmp_path / "codes")
    rc = qldpc.main(
        ["submit", path, "--authors", "@me", "--out", out, "--no-circuit", "--no-deep", "--dry-run", "--json"]
    )
    record, err = _record(capsys)
    assert rc == 0 and record["ok"], record.get("error")
    assert record["ladder"] == {
        "X": {"survived_samples": 1_000_000, "found_at_samples": 7, "tool": "a deep ladder", "seeds": []},
        "Z": {"survived_samples": 1_000_000, "found_at_samples": 7, "tool": "a deep ladder", "seeds": []},
    }
    doc = record["doc"]
    assert doc["distance"]["d"] == 2 and doc["distance"]["X"]["witness_provenance"]["survived_samples"] == 1_000_000
    assert "no search run by submit" in err
    assert "accelerator pass" not in err and "searching for distance witnesses" not in err
    assert "verifying" in err  # the verifier's own refutation still ran
    # the thin ladder is refused before anything is searched, as a usage error the record carries
    thin, _ = _draft(tmp_path, survived=2000, name="thin")
    rc = qldpc.main(
        ["submit", thin, "--authors", "@me", "--out", out, "--no-circuit", "--no-deep", "--dry-run", "--json"]
    )
    record, err = _record(capsys)
    assert rc == 2 and record["error"]["class"] == "usage" and "below the 1,000,000" in record["error"]["message"]
    assert "building submission" not in err
    # bare matrices carry no ladder
    npz = tmp_path / "bare.npz"
    import numpy as np
    from qldpc_verify import _matrix

    board = json.load(open(os.path.join(_ROOT, "codes", "12-4-2.json")))
    np.savez(npz, hx=_matrix(board["checks"]["X"], 12), hz=_matrix(board["checks"]["Z"], 12))
    rc = qldpc.main(
        ["submit", str(npz), "--authors", "@me", "--out", out, "--no-circuit", "--no-deep", "--dry-run", "--json"]
    )
    record, _ = _record(capsys)
    assert rc == 2 and "no JSON draft" in record["error"]["message"]


def test_no_deep_reuses_a_fresh_gate_verdict_and_ignores_a_stale_one(tmp_path, capsys, monkeypatch, _no_board):
    """The refutation coordination.py gate recorded beside the draft is not run again (issue #9071)."""
    import coordination

    path, _ = _draft(tmp_path)
    ran = {"refuted": False, "seed": 3, "detail": "no lighter logical in 2500 RIS trials (seed 3)"}
    verdict = {"passed": True, "gates": {"refute": ran}, "labels": [], "validator": {"seed": 3}}
    verdict["validator"]["source_sha256"] = coordination.validator_sha256()
    cache = coordination.VerdictCache(root=str(tmp_path / "cache"))
    coordination.gate_and_record(path, cache=cache, validator=lambda d, *, seed=None, refute=True: verdict, deep=False)
    real, refutes = qldpc.verify, []

    def spy(doc, refute=False, **kw):
        refutes.append(refute)
        return real(doc, refute=refute, **kw)

    monkeypatch.setattr(qldpc, "verify", spy)
    argv = ["submit", path, "--authors", "@me", "--out", str(tmp_path / "codes"), "--no-circuit", "--no-deep"]
    rc = qldpc.main(argv + ["--dry-run", "--json"])
    record, err = _record(capsys)
    assert rc == 0 and record["ok"], record.get("error")
    assert refutes == [False] and record["gate_reused"]["verdict"] == coordination.verdict_path(path)
    assert "refutation reused" in err
    # a record from another verifier pin is ignored and the refutation runs
    with open(coordination.verdict_path(path), encoding="utf-8") as f:
        rec = json.load(f)
    rec["recorded"]["verifier_pin"] = "0" * 64
    with open(coordination.verdict_path(path), "w", encoding="utf-8") as f:
        json.dump(rec, f)
    rc = qldpc.main(argv + ["--dry-run", "--json"])
    record, err = _record(capsys)
    assert rc == 0 and refutes[-1] is True and record["gate_reused"] is None
    assert "different verifier pin" in record["gate_reuse_ignored"]


# -- the search-depth comparison against dominated peers (issue #8884):
# submit reads it through the gate's own helpers (validate_candidate
# .depth_peer_rows/.depth_comparison) over frontier.novelty's beaten list,
# with the document's recorded depth as the candidate depth -- no fallback
# to this run's trial budget, which is _claim_depth's separate job.


def _depth_doc():
    return {
        "n": 12,
        "k": 5,
        "distance": {
            "d": 6,
            "X": {"value": 6, "witness_provenance": {"survived_samples": 1000}},
            "Z": {"value": 7, "witness_provenance": {"survived_samples": 2000}},
        },
    }


def _depth_report():
    return {
        "computed": {"max_check_weight": 6, "weight_class": "weight-6", "locality_class": "unrestricted"},
        "earned_distance": {"d": 6},
    }


def _board_row(slug, n, k, d):
    return {
        "slug": slug,
        "n": n,
        "k": k,
        "d": d,
        "w": 6,
        "code_type": "CSS",
        "eff": 0.0,
        "weight_class": "weight-6",
        "locality_class": "unrestricted",
    }


def _peer_file(root, slug, depths):
    codes = root / "codes"
    codes.mkdir(parents=True, exist_ok=True)
    sides = {}
    for name, depth in zip(("X", "Z"), depths):
        sides[name] = {"value": 6}
        if depth is not None:
            sides[name]["witness_provenance"] = {"survived_samples": depth}
    (codes / f"{slug}.json").write_text(json.dumps({"distance": {"d": 6, **sides}}))


def test_search_depth_comparison_covers_ties_and_exceedances(tmp_path, monkeypatch):
    board = [
        _board_row("tie-deep", 12, 4, 6),  # ties d, candidate wins k
        _board_row("low-deep", 13, 5, 5),  # candidate exceeds d and wins n
        _board_row("d-only-deep", 12, 5, 5),  # candidate wins d alone: the audit's job
        _board_row("tie-nodepth", 13, 5, 6),  # ties d, wins n, records no depth
        _board_row("placeholder", 13, 5, 1),  # d = 1 placeholder: never covered
    ]
    _peer_file(tmp_path, "tie-deep", (300_000, 300_000))
    _peer_file(tmp_path, "low-deep", (200_000, 200_000))
    _peer_file(tmp_path, "d-only-deep", (900_000, 900_000))
    _peer_file(tmp_path, "tie-nodepth", (None, None))
    _peer_file(tmp_path, "placeholder", (900_000, 900_000))
    monkeypatch.setattr(qldpc, "_ROOT", str(tmp_path))
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda quiet=False: board)

    out = qldpc._search_depth_comparison(_depth_doc(), _depth_report())
    # the candidate depth is the shallowest side's record (1000, not the Z
    # side's 2000 and not any trial budget): every side bounds the claim
    assert out["candidate_samples"] == 1000
    assert out["peers"] == [
        {"entry": "tie-deep", "survived_samples": 300_000, "d": 6},
        {"entry": "low-deep", "survived_samples": 200_000, "d": 5},
    ]
    assert out["peers_without_depth"] == 1
    assert out["shallow_relative_to_peer"]


def test_search_depth_comparison_counts_a_peer_whose_file_is_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(qldpc, "_ROOT", str(tmp_path))
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda quiet=False: [_board_row("gone", 12, 4, 6)])
    out = qldpc._search_depth_comparison(_depth_doc(), _depth_report())
    assert out["peers"] == [] and out["peers_without_depth"] == 1
    assert not out["shallow_relative_to_peer"]
    import validate_candidate as vc

    assert "nothing was compared" in vc.depth_sentence(out)


def test_search_depth_comparison_is_none_when_the_candidate_is_dominated(tmp_path, monkeypatch):
    board = [_board_row("tie-deep", 12, 4, 6), _board_row("dominator", 12, 6, 6)]
    _peer_file(tmp_path, "tie-deep", (300_000, 300_000))
    monkeypatch.setattr(qldpc, "_ROOT", str(tmp_path))
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda quiet=False: board)
    assert qldpc._search_depth_comparison(_depth_doc(), _depth_report()) is None


def _bare_depth_doc():
    """Return a document whose sides record no survived_samples (plain-name authors, dropped draft block)."""
    doc = _depth_doc()
    for side in ("X", "Z"):
        doc["distance"][side].pop("witness_provenance")
    return doc


def test_a_deep_run_whose_document_records_no_depth_is_not_called_shallow(tmp_path, monkeypatch):
    # review of #10759: witness_provenance needs an @handle, so a run whose
    # authors are plain names, or that keeps a draft witness whose block was
    # dropped, files sides with no survived_samples; the depth this run
    # searched stands in for them rather than reading as unrecorded
    board = [_board_row("tie-deep", 12, 4, 6)]
    _peer_file(tmp_path, "tie-deep", (300_000, 300_000))
    monkeypatch.setattr(qldpc, "_ROOT", str(tmp_path))
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda quiet=False: board)
    monkeypatch.setattr(qldpc.hd, "_fast", object())

    out = qldpc._search_depth_comparison(_bare_depth_doc(), _depth_report(), _ns())
    assert out["candidate_samples"] == 2_000_000
    assert not out["shallow_relative_to_peer"]

    # no accelerator pass: the RIS budget is all this run searched
    monkeypatch.setattr(qldpc.hd, "_fast", None)
    out = qldpc._search_depth_comparison(_bare_depth_doc(), _depth_report(), _ns(fast_trials=0))
    assert out["candidate_samples"] == 20_000 and out["shallow_relative_to_peer"]

    # --no-deep runs no search: the document alone, as the gate reads it
    out = qldpc._search_depth_comparison(_bare_depth_doc(), _depth_report(), _ns(no_deep=True))
    assert out["candidate_samples"] is None and out["shallow_relative_to_peer"]


def test_a_recorded_side_deeper_than_the_run_keeps_its_record(tmp_path, monkeypatch):
    # one side carries a deep draft ladder, the other was found by this run
    # with no block: the claim is the least side, each at its deeper figure
    doc = _depth_doc()
    doc["distance"]["X"]["witness_provenance"]["survived_samples"] = 50_000_000
    doc["distance"]["Z"].pop("witness_provenance")
    monkeypatch.setattr(qldpc.hd, "_fast", object())
    assert qldpc._candidate_depth(doc, _ns()) == 2_000_000
    assert qldpc._candidate_depth(doc, None) is None  # the gate's reading
    monkeypatch.setattr(qldpc.hd, "_fast", None)
    assert qldpc._run_depth(_ns(reuse_witnesses=True)) is None


# the accelerator returns one word, for the lighter side; the heavier side is searched on its own (issue #15667)


def _surface(l1, l2):
    """Return (HX, HZ) of the l1 x l2 planar surface code: d_Z = l1, d_X = l2."""

    def rep(m):
        h = np.zeros((m - 1, m), dtype=np.int8)
        for i in range(m - 1):
            h[i, i] = h[i, i + 1] = 1
        return h

    a, b = rep(l1), rep(l2)
    eye = lambda m: np.eye(m, dtype=np.int8)  # noqa: E731
    HX = np.hstack([np.kron(a, eye(l2)), np.kron(eye(l1 - 1), b.T)])
    HZ = np.hstack([np.kron(eye(l1), b), np.kron(a.T, eye(l2 - 1))])
    return HX.astype(np.int8), HZ.astype(np.int8)


class _OneWordFast:
    """An accelerator that reports ``word`` on ``side``, and ``other`` when asked for one side alone."""

    def __init__(self, side, word, other=None):
        self.side, self.word, self.other, self.calls = side, word, other, []

    def distance_rand_witness(self, HX, HZ, trials, seed, pair_depth, threads):
        return len(self.word), self.side, self.word

    def dem_rand_witness(self, H, L, trials, seed, pair_depth, threads):
        self.calls.append((H, trials))
        return (len(self.other), self.other) if self.other else (None, None)


def _light_and_heavy(HX, HZ):
    """Return the lightest Z word, and a light and a heavier X word, of a surface code."""
    z = qldpc.hd.ris_min_logical(HZ, HX, trials=50, seed=0)[1]
    x = qldpc.hd.ris_min_logical(HX, HZ, trials=50, seed=0)[1]
    heavy = next(h for h in ((x + row) % 2 for row in HX) if h.sum() > x.sum()).astype(np.int8)
    return z, x, heavy


def _tighten(monkeypatch, fast, HX, HZ, witX, witZ, trials=1000):
    """Run the pass on a claim whose witnesses came from a 5-sample seed."""
    monkeypatch.setattr(qldpc.hd, "_fast", fast)
    args = argparse.Namespace(authors=["@me"], fast_trials=trials, seed=0)
    seed = {"found_by": ["@me"], "date": "2026-12-24", "found_at_samples": 5, "survived_samples": 5, "tool": "seed"}
    dX, witX, dZ, witZ, wp_x, wp_z = assemble._accelerator_tighten(
        args, HX, HZ, int(witX.sum()), witX, int(witZ.sum()), witZ, dict(seed), dict(seed)
    )
    assert (int(witX.sum()), int(witZ.sum())) == (dX, dZ)
    return dX, dZ, wp_x, wp_z


def _support(v):
    return [int(q) for q in np.nonzero(v)[0]]


def test_the_heavier_side_is_searched_on_its_own_and_tightened(monkeypatch):
    HX, HZ = _surface(3, 5)
    z, x, heavy = _light_and_heavy(HX, HZ)
    fast = _OneWordFast("Z", _support(z), other=_support(x))
    dX, dZ, wp_x, wp_z = _tighten(monkeypatch, fast, HX, HZ, heavy, z)
    assert (dX, dZ) == (5, 3)
    assert [(H is HZ, trials) for H, trials in fast.calls] == [(True, 1000)]  # the X side only
    assert wp_x["tool"] == "gf2_fast.dem_rand_witness"
    assert wp_x["found_at_samples"] == wp_x["survived_samples"] == 1000
    assert (wp_z["tool"], wp_z["survived_samples"]) == ("seed", 1000)  # recorded at the word's weight: it survived


def test_a_heavier_side_nothing_beats_earns_the_depth_and_keeps_its_witness(monkeypatch):
    HX, HZ = _surface(3, 5)
    z, x, _ = _light_and_heavy(HX, HZ)
    for other in (_support(x), None):
        dX, _, wp_x, _ = _tighten(monkeypatch, _OneWordFast("Z", _support(z), other=other), HX, HZ, x, z)
        assert (dX, wp_x["tool"], wp_x["found_at_samples"], wp_x["survived_samples"]) == (5, "seed", 5, 1000)


def test_a_heavier_side_that_was_not_searched_alone_earns_no_depth(monkeypatch):
    HX, HZ = _surface(3, 5)
    z, x, heavy = _light_and_heavy(HX, HZ)
    # an accelerator without the one-sided kernel
    fast = _OneWordFast("Z", _support(z))
    bare = argparse.Namespace(distance_rand_witness=fast.distance_rand_witness)
    dX, _, wp_x, wp_z = _tighten(monkeypatch, bare, HX, HZ, heavy, z)
    assert (dX, wp_x["survived_samples"], wp_z["survived_samples"]) == (int(heavy.sum()), 5, 1000)
    # a lighter word that is no logical of that side is not kept, and is not a null result either
    dX, _, wp_x, _ = _tighten(monkeypatch, _OneWordFast("Z", _support(z), other=[0]), HX, HZ, heavy, z)
    assert (dX, wp_x["survived_samples"]) == (int(heavy.sum()), 5)


def test_sides_at_the_reported_weight_are_not_searched_again(monkeypatch):
    HX, HZ = _surface(4, 4)
    z, x, _ = _light_and_heavy(HX, HZ)
    fast = _OneWordFast("X", _support(x))
    dX, dZ, wp_x, wp_z = _tighten(monkeypatch, fast, HX, HZ, x, z)
    assert (dX, dZ, fast.calls) == (4, 4, [])
    assert wp_x["survived_samples"] == wp_z["survived_samples"] == 1000


@pytest.mark.skipif(qldpc.hd._fast is None, reason="the accelerator is not built")
@pytest.mark.parametrize("l1,l2", [(3, 7), (7, 3)])
def test_the_built_accelerator_finds_both_sides_of_an_asymmetric_code(monkeypatch, l1, l2):
    # d_Z = l1 and d_X = l2 are the surface code's exact distances, so a swapped
    # kernel or logical basis cannot pass in both orientations
    HX, HZ = _surface(l1, l2)
    z, x, _ = _light_and_heavy(HX, HZ)
    ones = lambda v, H: next(h for h in ((v + r) % 2 for r in H) if h.sum() > v.sum()).astype(np.int8)  # noqa: E731
    dX, dZ, wp_x, wp_z = _tighten(monkeypatch, qldpc.hd._fast, HX, HZ, ones(x, HX), ones(z, HZ))
    assert (dX, dZ) == (l2, l1)
    assert wp_x["survived_samples"] == wp_z["survived_samples"] == 1000


# a depth the heavier side never survived is neither accepted nor carried over (issue #18059)


def _submit_args(draft=None, **over):
    args = qldpc.build_parser().parse_args(["submit", "x.json", "--authors", "@me", "--quick"])
    over = {"trials": 50, "fast_trials": 1000, "_draft": draft, "_coords": None, **over}
    vars(args).update(over)
    return args


def _pre_17030(doc, heavier, found=20_000, survived=2_000_000):
    """Give a document the blocks the two-sided pass used to leave: the seed's tool, the pass's depth on both sides."""
    for side in ("X", "Z"):
        doc["distance"][side]["witness_provenance"] = {
            "found_by": ["@me"],
            "date": "2026-12-20",
            "found_at_samples": found,
            "survived_samples": survived,
            "tool": "verify/heuristic_distance.ris_min_logical",
            "seeds": [0],
        }
    lighter = "Z" if heavier == "X" else "X"
    assert doc["distance"][heavier]["value"] > doc["distance"][lighter]["value"]
    return doc


@pytest.mark.parametrize("heavier", ["X", "Z"])
def test_no_deep_refuses_a_seed_witness_raised_by_the_two_sided_pass(tmp_path, heavier):
    _, doc = _draft(tmp_path)
    doc["distance"][heavier]["value"] = 4
    _pre_17030(doc, heavier)
    with pytest.raises(SystemExit, match=f"heavier side \\({heavier}=4 > .*two-sided pass"):
        qldpc._no_deep_requirement(_ns(no_deep=True), doc, ("X", "Z"))
    # a search that recorded its own budget claims no more than it ran
    wp = doc["distance"][heavier]["witness_provenance"]
    wp["found_at_samples"] = wp["survived_samples"]
    qldpc._no_deep_requirement(_ns(no_deep=True), doc, ("X", "Z"))
    # so does a side whose block names the search that settled it
    wp["found_at_samples"] = 7
    wp["tool"] += "; settled by my search"
    qldpc._no_deep_requirement(_ns(no_deep=True), doc, ("X", "Z"))


@pytest.mark.skipif(qldpc.hd._fast is None, reason="the accelerator is not built")
@pytest.mark.parametrize("l1,l2,heavier", [(3, 7, "X"), (7, 3, "Z")])
def test_a_fresh_one_sided_search_makes_the_draft_acceptable_again(monkeypatch, l1, l2, heavier):
    HX, HZ = _surface(l1, l2)
    draft = _pre_17030(assemble.build_submission(HX, HZ, _submit_args()), heavier)
    # without an accelerator pass the draft's depth is dropped, not carried
    thin = assemble.build_submission(HX, HZ, _submit_args(draft, reuse_witnesses=True, fast_trials=0))
    assert thin["distance"][heavier]["witness_provenance"]["survived_samples"] == 20_000
    # with one, the depth is what the pass ran, and the next --no-deep accepts it
    doc = assemble.build_submission(HX, HZ, _submit_args(draft, reuse_witnesses=True, fast_trials=30_000))
    wp = doc["distance"][heavier]["witness_provenance"]
    assert (wp["found_at_samples"], wp["survived_samples"]) == (20_000, 30_000)
    assert wp["tool"].endswith("; settled by gf2_fast.dem_rand_witness") and len(wp["tool"]) <= 80
    args = _ns(no_deep=True, min_fast_trials=20_000)
    qldpc._no_deep_requirement(args, doc, ("X", "Z"))
    assert args.reuse_witnesses


# a non-CSS claim is searched by Pauli weight: a Y is one qubit, not two (issue #18059)

# how a letter relabelling acts on (x, z): the image of X and the image of Z
_LETTERS = {"X": (1, 0), "Y": (1, 1), "Z": (0, 1)}


def _relabelled_surface(x_to, z_to):
    """Return (A, B, Pauli map) of the 3 x 5 surface code with its X and Z relabelled; d = 3 in letter ``z_to``."""
    (a, b), (c, d) = _LETTERS[x_to], _LETTERS[z_to]
    HX, HZ = _surface(3, 5)
    n = HX.shape[1]

    def relabel(M):
        x, z = M[:, :n], M[:, n:]
        return np.hstack([(a * x + c * z) % 2, (b * x + d * z) % 2]).astype(np.int8)

    S = relabel(np.vstack([np.hstack([HX, 0 * HX]), np.hstack([0 * HZ, HZ])]))
    return S[:, :n], S[:, n:], relabel


def _pauli_draft(A, B, v, depth=5):
    wp = {"found_by": ["@me"], "date": "2026-12-24", "found_at_samples": 5, "survived_samples": depth, "tool": "seed"}
    w = int(qldpc.hd.pauli_weight_rows(v[None, :], A.shape[1])[0])
    side = {"value": w, "witness": qldpc.hd.pauli_witness(v, A.shape[1]), "witness_provenance": wp}
    return {"code_type": "stabilizer", "checks": {}, "distance": {"d": w, "P": side}}


def _weight_five_x_draft(A, B, relabel):
    HX, HZ = _surface(3, 5)
    x = _light_and_heavy(HX, HZ)[1]
    return _pauli_draft(A, B, relabel(np.hstack([x, 0 * x])[None, :])[0])


@pytest.mark.skipif(qldpc.hd._fast is None, reason="the accelerator is not built")
def test_a_lighter_pure_y_logical_is_not_hidden_by_a_heavier_x_one(monkeypatch):
    # XXXXX is 5 bits of (x | z) and YYY is 6, so a search by bits reports d = 5
    A, B, relabel = _relabelled_surface("X", "Y")
    draft = _weight_five_x_draft(A, B, relabel)
    assert draft["distance"]["d"] == 5
    # the relabelled surface code is CSS up to a local Clifford, which submit refuses; the search is what is tested
    monkeypatch.setattr(assemble, "is_css_up_to_local_clifford", lambda A, B: None)
    doc = assemble.build_stabilizer_submission(A, B, _submit_args(draft, reuse_witnesses=True))
    side = doc["distance"]["P"]
    assert doc["distance"]["d"] == side["value"] == 3
    assert side["witness"]["X"] == side["witness"]["Z"] and len(side["witness"]["X"]) == 3  # YYY
    assert side["witness_provenance"]["survived_samples"] == 1000


@pytest.mark.skipif(qldpc.hd._fast is None, reason="the accelerator is not built")
@pytest.mark.parametrize("x_to,z_to", [(a, b) for a in "XYZ" for b in "XYZ" if a != b])
def test_the_pauli_search_finds_the_distance_in_every_letter(monkeypatch, x_to, z_to):
    A, B, _ = _relabelled_surface(x_to, z_to)
    n = A.shape[1]
    fast, words = qldpc.hd._fast, []

    def one_frame(*a, **kw):
        # let one frame at a time answer, so that each frame's map back to (x | z) is checked
        words.append(None)
        return fast.fold_rand_witness(*a, **kw) if (len(words) - 1) % 3 == frame else (None, [])

    monkeypatch.setattr(qldpc.hd, "_fast", argparse.Namespace(fold_rand_witness=one_frame))
    for frame in range(3):
        w, v = assemble._pauli_search(A, B, 1000, 0)
        assert w == 3 == int(qldpc.hd.pauli_weight_rows(v[None, :], n)[0])
        assert qldpc.hd.valid_pauli_logical(v, A, B)
    assert len(words) == 9


def test_a_pauli_claim_earns_a_depth_only_from_a_null_result_by_pauli_weight(monkeypatch):
    A, B, relabel = _relabelled_surface("X", "Y")
    n = A.shape[1]
    P = _weight_five_x_draft(A, B, relabel)["distance"]["P"]
    v = np.zeros(2 * n, dtype=np.int8)
    v[P["witness"]["X"] + [n + q for q in P["witness"]["Z"]]] = 1

    def run(fast):
        monkeypatch.setattr(qldpc.hd, "_fast", fast)
        dP, _, wp = assemble._accelerator_tighten_pauli(_submit_args(), A, B, 5, v, dict(P["witness_provenance"]))
        return dP, wp["survived_samples"]

    def answers(w, sup):
        return argparse.Namespace(fold_rand_witness=lambda *a, **kw: (w, sup))

    assert run(answers(None, [])) == (5, 1000)  # nothing seen
    assert run(answers(7, [0])) == (5, 1000)  # nothing lighter seen
    assert run(answers(1, [0])) == (5, 5)  # lighter, but no logical: dropped, and not a null result
    # an accelerator that can only count bits settles nothing
    assert run(argparse.Namespace(distance_rand_witness=lambda *a: (5, "X", [0]))) == (5, 5)
