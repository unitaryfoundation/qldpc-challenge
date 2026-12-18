#!/usr/bin/env python3
"""Tests for committed sweep-coverage evidence (research/kit/sweep_coverage.py).

The point of these tests is that the record is *compact and checkable*, not a
bulk dump: the region space is derived from the pinned board and never
enumerated in the file, the covered set is index ranges with a list fallback,
and the checker refuses a count, a digest, a duplicate region, or a winner that
does not re-verify. The gate is never touched; winner checks use a stub.

These run under ``run_tests.py``, which collects ``research/test_*.py``, so the
arithmetic is enforced on every PR that adds or edits a record.
"""

import json
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_HERE, "kit"))
sys.path.insert(0, os.path.join(_HERE, "audits"))

import sweep_coverage as sc  # noqa: E402
import sweep_coverage_check as scc  # noqa: E402


def _board(*slugs_n):
    """Build a synthetic ``{slug: doc}`` board; ``slugs_n`` is ``(slug, n)`` pairs."""
    return {slug: {"n": n, "schema_version": 1} for slug, n in slugs_n}


FAM = ("C-ADD-CHECK", "E-GRAFT")


# --- the universe is derived, and ordered (n, family, slug) -------------------


def test_canonical_order_is_n_then_family_then_slug():
    parents = _board(("b-8", 8), ("a-8", 8), ("c-4", 4))
    canon = sc.canonical_order(parents, families=FAM)
    # Sorted by (n, family, slug): n=4 first, then n=8; within n=8 the family is
    # the primary key, so both C-ADD-CHECK rows precede both E-GRAFT rows.
    assert canon == [
        "C-ADD-CHECK|c-4",
        "E-GRAFT|c-4",
        "C-ADD-CHECK|a-8",
        "C-ADD-CHECK|b-8",
        "E-GRAFT|a-8",
        "E-GRAFT|b-8",
    ]


def test_a_record_pins_its_own_parents_and_the_universe_follows():
    # A record that drew only some parents indexes into those, not the whole board.
    allparents = _board(("p1", 1), ("p2", 2), ("p3", 3))
    doc = sc.build_record(
        "r1",
        parents=allparents,
        board_commit="a" * 40,
        code_calculus_commit="c" * 40,
        families=FAM,
        covered=["C-ADD-CHECK|p2", "E-GRAFT|p3"],
    )
    # The anchor is one line, not one line per parent.
    assert doc["pins"]["parents"] == "p1,p2,p3"
    assert doc["pins"]["parents_count"] == 3
    assert sc.pinned_parents(doc["pins"]) == ["p1", "p2", "p3"]
    # Restricting the universe to a subset changes the indices but keeps the keys.
    keys, index = sc.universe(allparents, families=FAM, slugs=["p2", "p3"])
    assert keys == ["C-ADD-CHECK|p2", "E-GRAFT|p2", "C-ADD-CHECK|p3", "E-GRAFT|p3"]


def test_pinned_parents_accepts_the_list_form_too():
    assert sc.pinned_parents({"parents": ["a", "b"]}) == ["a", "b"]
    assert sc.pinned_parents({"parents": "a,b"}) == ["a", "b"]
    assert sc.pinned_parents({}) is None


def test_universe_size_is_parents_times_families():
    parents = _board(*[("p%d" % i, i) for i in range(1, 20)])
    keys, index = sc.universe(parents, families=FAM)
    assert len(keys) == 19 * 2
    assert index[keys[0]] == 0 and index[keys[-1]] == len(keys) - 1


def test_a_parent_without_n_is_excluded_from_the_universe():
    parents = {"ok-8": {"n": 8}, "no-n": {"k": 2}}
    keys, _ = sc.universe(parents, families=FAM)
    assert all("no-n" not in k for k in keys)
    assert len(keys) == 2


# --- the encoding is the min of ranges and list -------------------------------


def test_a_contiguous_set_encodes_as_one_range():
    parents = _board(*[("p%d" % i, i) for i in range(40)])
    keys, index = sc.universe(parents, families=FAM)
    enc = sc.encode_regions(keys, index)  # the whole universe
    assert enc == {"ranges": [[0, len(keys)]]}


def test_a_scattered_set_with_real_keys_still_prefers_ranges():
    parents = _board(*[("p%d" % i, i) for i in range(40)])
    keys, index = sc.universe(parents, families=FAM)
    # Every other index. A range is ~6 bytes against a key of ~16, so ranges win
    # even though the set is maximally fragmented: this is the property that a
    # board sweep's index encoding is compact, not merely correct.
    scattered = keys[::2]
    enc = sc.encode_regions(scattered, index)
    assert "ranges" in enc and len(enc["ranges"]) == len(scattered)
    assert len(json.dumps(enc, separators=(",", ":"))) < len(
        json.dumps({"keys": sorted(scattered)}, separators=(",", ":"))
    )


def test_the_list_fallback_wins_for_keys_shorter_than_a_range():
    # Real region keys are long enough that ranges always win; the fallback is a
    # guarantee, not the common path. A single one-character key is where the
    # list is strictly smaller, so it exercises the branch.
    enc = sc.encode_regions(["a"], {"a": 0})
    assert enc == {"keys": ["a"]}


def test_a_duplicate_region_is_one_region_not_two():
    parents = _board(*[("p%d" % i, i) for i in range(10)])
    keys, index = sc.universe(parents, families=FAM)
    # A repeated key must not emit overlapping ranges or inflate the count.
    enc = sc.encode_regions([keys[3], keys[3]], index)
    assert enc == {"ranges": [[3, 4]]}
    assert sc.decode_regions(enc, keys) == {keys[3]}


def test_build_record_dedups_so_the_count_matches_the_encoding():
    parents = _board(("p1", 1))
    doc = sc.build_record(
        "r",
        parents=parents,
        board_commit="a" * 40,
        code_calculus_commit="c" * 40,
        families=FAM,
        covered=["C-ADD-CHECK|p1", "C-ADD-CHECK|p1"],
    )
    assert doc["covered_count"] == 1
    assert sc.check_record(doc, parents=parents, board_commit="a" * 40) == []


def test_decode_refuses_a_document_carrying_both_forms():
    # Both present is ambiguous: refuse rather than silently pick 'ranges'.
    with pytest.raises(ValueError):
        sc.decode_regions({"ranges": [[0, 1]], "keys": ["C-ADD-CHECK|p1"]}, ["C-ADD-CHECK|p1"])


def test_check_record_refuses_a_pinned_parent_with_no_usable_n():
    # A pinned slug present on the board but without an integer 'n' would be
    # dropped by canonical_order and shrink the universe; the record must be
    # refused instead of mis-indexed.
    parents = {"good-8": {"n": 8}, "weird": {"k": 2}}
    doc = sc.build_record(
        "r",
        parents={"good-8": {"n": 8}},
        board_commit="a" * 40,
        code_calculus_commit="c" * 40,
        families=FAM,
        covered=["C-ADD-CHECK|good-8"],
    )
    doc["pins"]["parents"] = "good-8,weird"
    doc["pins"]["parents_count"] = 2
    problems = sc.check_record(doc, parents=parents, board_commit="a" * 40)
    assert any("no usable 'n'" in p for p in problems)


def test_encode_never_exceeds_the_equivalent_list_form():
    parents = _board(*[("p%d" % i, i) for i in range(60)])
    keys, index = sc.universe(parents, families=FAM)
    for cov in (keys, keys[::2], keys[3::5], keys[:1], []):
        enc = sc.encode_regions(cov, index)
        enc_bytes = len(json.dumps(enc, separators=(",", ":")))
        # The comparable thing is the list *in its wrapped record form*.
        list_bytes = len(json.dumps({"keys": sorted(cov)}, separators=(",", ":")))
        assert enc_bytes <= list_bytes, (cov[:3], enc_bytes, list_bytes)


def test_encode_refuses_a_region_outside_the_universe():
    parents = _board(("p-8", 8))
    _, index = sc.universe(parents, families=FAM)
    with pytest.raises(ValueError):
        sc.encode_regions(["E-GRAFT|not-a-parent"], index)


def test_round_trip_ranges_and_list_agree():
    parents = _board(*[("p%d" % i, i) for i in range(40)])
    keys, index = sc.universe(parents, families=FAM)
    canon = keys
    for cov in (keys, keys[::3], keys[5:9], []):
        enc = sc.encode_regions(cov, index)
        assert sc.decode_regions(enc, canon) == set(cov)


def test_decode_refuses_a_range_past_the_universe():
    canon = ["a", "b"]
    with pytest.raises(ValueError):
        sc.decode_regions({"ranges": [[0, 3]]}, canon)


def test_depth_digest_is_order_independent():
    assert sc.coverage_digest(["b", "a"]) == sc.coverage_digest(["a", "b"])
    assert sc.coverage_digest(["a"]) != sc.coverage_digest(["a", "b"])


# --- a record holds up or is refused -----------------------------------------


def _record(parents, *, run="r1", covered=(), commit="deadbeef" * 5, families=FAM, winners=(), **extra):
    return sc.build_record(
        run,
        parents=parents,
        board_commit=commit,
        code_calculus_commit="c0ffee" * 6,
        families=families,
        covered=covered,
        winners=winners,
        **extra,
    )


def test_a_sound_record_checks_clean():
    parents = _board(*[("p%d" % i, i) for i in range(10)])
    keys, _ = sc.universe(parents, families=FAM)
    doc = _record(parents, covered=keys, commit="a" * 40)
    assert sc.check_record(doc, parents=parents, board_commit="a" * 40) == []


def test_a_count_that_disagrees_with_the_regions_is_reported():
    parents = _board(*[("p%d" % i, i) for i in range(10)])
    keys, _ = sc.universe(parents, families=FAM)
    doc = _record(parents, covered=keys, commit="a" * 40)
    doc["covered_count"] = len(keys) + 1
    problems = sc.check_record(doc, parents=parents, board_commit="a" * 40)
    assert any("covered_count" in p for p in problems)


def test_a_digest_that_disagrees_with_the_regions_is_reported():
    parents = _board(*[("p%d" % i, i) for i in range(10)])
    keys, _ = sc.universe(parents, families=FAM)
    doc = _record(parents, covered=keys, commit="a" * 40)
    doc["covered_digest"] = "0" * 64
    problems = sc.check_record(doc, parents=parents, board_commit="a" * 40)
    assert any("covered_digest" in p for p in problems)


def test_a_record_pinned_to_another_board_is_reported():
    parents = _board(("p-8", 8))
    keys, _ = sc.universe(parents, families=FAM)
    doc = _record(parents, covered=keys, commit="a" * 40)
    problems = sc.check_record(doc, parents=parents, board_commit="b" * 40)
    assert any("board_commit" in p for p in problems)


def test_a_region_two_runs_claim_is_reported():
    parents = _board(*[("p%d" % i, i) for i in range(10)])
    keys, _ = sc.universe(parents, families=FAM)
    problems = sc.check_union([("r1", set(keys)), ("r2", {keys[0]})])
    assert any("both r1 and r2" in p for p in problems)


def test_two_runs_with_disjoint_regions_are_fine():
    parents = _board(*[("p%d" % i, i) for i in range(10)])
    keys, _ = sc.universe(parents, families=FAM)
    assert sc.check_union([("r1", set(keys[:5])), ("r2", set(keys[5:]))]) == []


def test_a_duplicated_run_id_is_reported():
    assert sc.check_union([("r1", {"a"}), ("r1", {"b"})]) != []


# --- the campaign-level checker: arithmetic + winner re-verification ---------


def test_check_campaign_measures_the_union_and_passes(monkeypatch, tmp_path):
    parents = _board(*[("p%d" % i, i) for i in range(10)])
    commit = "a" * 40
    keys, index = sc.universe(parents, families=FAM)
    monkeypatch.setattr(scc, "board_at", lambda commit, slugs=None, root=scc.ROOT: parents)

    camp = tmp_path / "camp"
    (camp / "runs").mkdir(parents=True)
    for run_id, cov in (("r1", keys[:5]), ("r2", keys[5:])):
        doc = sc.build_record(
            run_id, parents=parents, board_commit=commit, code_calculus_commit="c0ffee" * 6, families=FAM, covered=cov
        )
        sc.save_record(doc, str(camp / "runs" / ("%s.json" % run_id)))

    rep = scc.check_campaign(str(camp), verify_winners=False, root=scc.ROOT)
    assert rep["ok"], rep["problems"]
    assert rep["records"] == 2
    ((label, cov),) = rep["coverage"].items()
    assert label.startswith(commit) and "+".join(FAM) in label and "10 parents" in label
    assert cov["frontier"] == len(keys)  # 10 parents x 2 families
    assert cov["union"] == len(keys) and cov["fraction"] == 1.0


def test_check_campaign_catches_a_region_two_records_share(monkeypatch, tmp_path):
    parents = _board(*[("p%d" % i, i) for i in range(10)])
    commit = "a" * 40
    keys, _ = sc.universe(parents, families=FAM)
    monkeypatch.setattr(scc, "board_at", lambda commit, slugs=None, root=scc.ROOT: parents)
    camp = tmp_path / "camp"
    (camp / "runs").mkdir(parents=True)
    for run_id, cov in (("r1", keys), ("r2", keys)):  # identical coverage
        doc = sc.build_record(
            run_id, parents=parents, board_commit=commit, code_calculus_commit="c0ffee" * 6, families=FAM, covered=cov
        )
        sc.save_record(doc, str(camp / "runs" / ("%s.json" % run_id)))
    rep = scc.check_campaign(str(camp), verify_winners=False, root=scc.ROOT)
    assert not rep["ok"]
    assert any("claimed by both" in p for p in rep["problems"])


def test_check_campaign_fails_a_winner_that_does_not_re_verify(monkeypatch, tmp_path):
    parents = _board(("p-8", 8))
    commit = "a" * 40
    keys, _ = sc.universe(parents, families=FAM)
    monkeypatch.setattr(scc, "board_at", lambda commit, slugs=None, root=scc.ROOT: parents)
    camp = tmp_path / "camp"
    (camp / "runs").mkdir(parents=True)
    staged = camp / "candidates" / "cand.json"
    staged.parent.mkdir(parents=True)
    staged.write_text(json.dumps({"n": 8}))
    doc = sc.build_record(
        "r1",
        parents=parents,
        board_commit=commit,
        code_calculus_commit="c0ffee" * 6,
        families=FAM,
        covered=keys,
        winners=[{"candidate": str(staged), "n": 8, "k": 1, "d": 2}],
    )
    sc.save_record(doc, str(camp / "runs" / "r1.json"))

    def fake_validator(_doc, refute=False):
        return {"passed": False}

    rep = scc.check_campaign(str(camp), verify_winners=fake_validator, root=scc.ROOT)
    assert not rep["ok"] and rep["winners_failed"]


def test_check_campaign_accepts_a_winner_the_gate_passes(monkeypatch, tmp_path):
    parents = _board(("p-8", 8))
    commit = "a" * 40
    keys, _ = sc.universe(parents, families=FAM)
    monkeypatch.setattr(scc, "board_at", lambda commit, slugs=None, root=scc.ROOT: parents)
    camp = tmp_path / "camp"
    (camp / "runs").mkdir(parents=True)
    staged = camp / "candidates" / "cand.json"
    staged.parent.mkdir(parents=True)
    staged.write_text(json.dumps({"n": 8}))
    doc = sc.build_record(
        "r1",
        parents=parents,
        board_commit=commit,
        code_calculus_commit="c0ffee" * 6,
        families=FAM,
        covered=keys,
        winners=[{"candidate": str(staged), "n": 8, "k": 1, "d": 2}],
    )
    sc.save_record(doc, str(camp / "runs" / "r1.json"))
    rep = scc.check_campaign(str(camp), verify_winners=lambda d, refute=False: {"passed": True}, root=scc.ROOT)
    assert rep["ok"] and rep["winners_checked"] == 1


def test_check_campaign_reports_a_missing_candidate_path(monkeypatch, tmp_path):
    parents = _board(("p-8", 8))
    commit = "a" * 40
    keys, _ = sc.universe(parents, families=FAM)
    monkeypatch.setattr(scc, "board_at", lambda commit, slugs=None, root=scc.ROOT: parents)
    camp = tmp_path / "camp"
    (camp / "runs").mkdir(parents=True)
    doc = sc.build_record(
        "r1",
        parents=parents,
        board_commit=commit,
        code_calculus_commit="c0ffee" * 6,
        families=FAM,
        covered=keys,
        winners=[{"candidate": "does/not/exist.json", "n": 8}],
    )
    sc.save_record(doc, str(camp / "runs" / "r1.json"))
    rep = scc.check_campaign(str(camp), verify_winners=lambda d, refute=False: {"passed": True}, root=tmp_path)
    assert not rep["ok"]
    assert rep["winners_failed"][0]["reason"].startswith("candidate path does not resolve")


def test_a_record_round_trips_through_disk(tmp_path):
    parents = _board(*[("p%d" % i, i) for i in range(6)])
    keys, _ = sc.universe(parents, families=FAM)
    doc = _record(parents, covered=keys, commit="a" * 40)
    path = tmp_path / "runs" / "r1.json"
    sc.save_record(doc, str(path))
    assert sc.load_record(str(path)) == doc


def test_parse_batch_matches_records_to_slugs_by_order():
    out = b'aa blob 8\n{"n": 8}\nbv1 missing\nbb blob 8\n{"n": 4}\n'
    assert scc._parse_batch(out, ["p1", "p2", "p3"]) == {"p1": {"n": 8}, "p3": {"n": 4}}


def test_parse_batch_returns_none_on_a_malformed_stream():
    # A header that is not "<sha> <type> <size>" or "<name> missing" means the
    # stream is not what this parser assumes: return None so board_at falls back
    # to `git show`, rather than accepting a silently truncated board.
    assert scc._parse_batch(b"garbage header\n", ["p1"]) is None
    assert scc._parse_batch(b"aa blob notanumber\n", ["p1"]) is None
    assert scc._parse_batch(b"aa blob 999\nshort\n", ["p1"]) is None


def test_load_record_refuses_a_foreign_format(tmp_path):
    path = tmp_path / "x.json"
    path.write_text(json.dumps({"format": "something-else"}))
    with pytest.raises(ValueError):
        sc.load_record(str(path))


# --- the emitter turns a run's ledger slice into a record ---------------------

sys.path.insert(0, os.path.join(_HERE, "campaigns", "cc-unscreened-sampler"))
import emit_coverage as ec  # noqa: E402


def _ledger_row(family, slug, campaigns, *, complete=True):
    return "%s|%s" % (family, slug), {
        "family": family,
        "parent": slug,
        "complete": complete,
        "runs": [{"campaign": c, "verdicts": {"screened": 3}} for c in campaigns],
    }


def test_regions_of_run_takes_only_this_runs_slices():
    regions = dict(
        [
            _ledger_row("E-GRAFT", "p-8", ["sweep-runA-0"]),
            _ledger_row("E-PEEL", "p-8", ["sweep-runA-1"]),
            _ledger_row("E-SPLIT", "p-8", ["sweep-runB-0"]),  # another run
        ]
    )
    led = {"regions": regions}
    assert ec.regions_of_run(led, "runA") == {"E-GRAFT|p-8", "E-PEEL|p-8"}


def test_regions_of_run_accepts_the_bare_run_id_too():
    regions = dict([_ledger_row("E-GRAFT", "p-8", ["runA"])])
    assert ec.regions_of_run({"regions": regions}, "runA") == {"E-GRAFT|p-8"}


def test_regions_of_run_excludes_a_partial_region():
    regions = dict(
        [
            _ledger_row("E-GRAFT", "p-8", ["sweep-runA-0"], complete=False),
            _ledger_row("E-PEEL", "p-8", ["sweep-runA-0"]),
        ]
    )
    assert ec.regions_of_run({"regions": regions}, "runA") == {"E-PEEL|p-8"}


def test_winners_from_remeasure_keeps_only_survivors_and_dedups(tmp_path):
    path = tmp_path / "remeasure.jsonl"
    path.write_text(
        "\n".join(
            json.dumps(r)
            for r in [
                {"status": "pruned", "parent": "p-8", "n": 8, "k": 1, "w": 6},
                {"status": "survivor", "parent": "p-8", "n": 8, "k": 1, "w": 7, "depth": 26000},
                {"status": "survivor", "parent": "p-8", "n": 8, "k": 1, "w": 7, "depth": 26000},
            ]
        )
        + "\n"
    )
    rows = ec.winners_from_remeasure(str(path), root="/")
    assert len(rows) == 1 and rows[0]["verdict"] == "not_run" and rows[0]["parent"] == "p-8"


def test_winners_from_remeasure_marks_a_named_candidate_passed(tmp_path):
    path = tmp_path / "remeasure.jsonl"
    path.write_text(
        json.dumps(
            {
                "status": "survivor",
                "parent": "p-8",
                "n": 8,
                "k": 1,
                "w": 7,
                "candidate": "cands/x.json",
                "verdict": "passed",
            }
        )
        + "\n"
    )
    rows = ec.winners_from_remeasure(str(path), root="/repo")
    assert rows[0]["candidate"] == "/repo/cands/x.json" and rows[0]["verdict"] == "passed"


# --- the CI test must actually check the committed records --------------------


def _committed_records():
    import glob

    return sorted(glob.glob(os.path.join(_HERE, "campaigns", "*", "runs", "*.json")))


def test_every_committed_record_passes_the_arithmetic():
    """Whatever is committed under a campaign's runs/ must hold up.

    This is the point of putting the checker in ``research/test_*.py``: it is
    collected by ``run_tests.py`` and so runs on every PR. Skipped, with a
    reason, when a record pins a board_commit this checkout cannot resolve, so a
    shallow clone fails loudly rather than passing vacuously.
    """
    records = _committed_records()
    if not records:
        pytest.skip("no committed coverage records yet")
    for path in records:
        doc = sc.load_record(path)
        commit = (doc.get("pins") or {}).get("board_commit")
        try:
            parents = scc.board_at(commit, root=_ROOT)
        except RuntimeError as e:
            pytest.fail("%s: %s" % (path, e))
        families = (doc.get("pins") or {}).get("families")
        problems = sc.check_record(doc, parents=parents, board_commit=commit, families=families)
        assert problems == [], (path, problems)
