"""Derived provenance has to be honest about what it does not know.

The failure this guards against is not a wrong bucket, it is a confident one:
an index match against our own search reported as literature, or a no-match
read as proof that a code is new.
"""

import csv
import json
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import derive_provenance as dp  # noqa: E402

# derive_provenance lists codes/ in most tests here.
pytestmark = pytest.mark.fullboard

COLS = ["board_slug", "other_id", "other_source", "xz_swapped", "permutation_verified"]


def matches(tmp_path, rows):
    p = tmp_path / "m.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow({**{c: "" for c in COLS}, **r})
    return str(p)


def css_slugs():
    """Board entries the checker can decide; it has no verdict on the others."""
    outside = dp.stabilizer_slugs()
    return [s for s in dp.board_slugs() if s not in outside]


def a_board_slug():
    return css_slugs()[0]


def test_a_match_against_our_own_search_is_not_literature(tmp_path):
    """The index carries this project's deep-search output as well as papers.

    Tagging one of those as literature would report a code we found as a code
    someone published, which is the exact claim the tag exists to make.
    """
    slug = a_board_slug()
    csvp = matches(
        tmp_path,
        [
            {
                "board_slug": slug,
                "other_id": "deepsearch:x",
                "other_source": "deep_search_2026-09",
                "permutation_verified": "True",
            }
        ],
    )
    table, unknown = dp.derive(csvp)
    assert table[slug]["bucket"] == "no_match"
    assert not unknown, "a classified non-literature source is not 'unknown'"


def test_an_unclassified_source_is_never_promoted(tmp_path):
    """A source nobody has classified must not default to literature.

    Adding an index source should be a deliberate act, not something that
    silently reclassifies board entries on the next run.
    """
    slug = a_board_slug()
    csvp = matches(
        tmp_path,
        [{"board_slug": slug, "other_id": "z", "other_source": "brand_new_index", "permutation_verified": "True"}],
    )
    table, unknown = dp.derive(csvp)
    assert table[slug]["bucket"] == "no_match"
    assert unknown["brand_new_index"] == 1, "the source must be reported"


def test_an_unverified_permutation_does_not_count(tmp_path):
    """Equivalence is the verified permutation, not the canonical form alone."""
    slug = a_board_slug()
    csvp = matches(
        tmp_path,
        [
            {
                "board_slug": slug,
                "other_id": "2bga:x",
                "other_source": "lin_pryadko_2bga_abelian",
                "permutation_verified": "False",
            }
        ],
    )
    table, _ = dp.derive(csvp)
    assert table[slug]["bucket"] == "no_match"


def test_a_published_match_carries_its_reference(tmp_path):
    slug = a_board_slug()
    csvp = matches(
        tmp_path,
        [
            {
                "board_slug": slug,
                "other_id": "2bga:x",
                "other_source": "lin_pryadko_2bga_abelian",
                "permutation_verified": "True",
            }
        ],
    )
    table, _ = dp.derive(csvp)
    assert table[slug]["bucket"] == "literature"
    m = table[slug]["matches"][0]
    assert m["ref"] == "arXiv:2306.16400" and m["id"] == "2bga:x"


def test_a_bounds_only_source_lands_in_parameters_only(tmp_path):
    """codetables.de gives bounds and no construction, so nothing is decided."""
    slug = a_board_slug()
    csvp = matches(
        tmp_path,
        [
            {
                "board_slug": slug,
                "other_id": "ct:[[64,8,4]]",
                "other_source": "codetables",
                "permutation_verified": "True",
            }
        ],
    )
    table, _ = dp.derive(csvp)
    assert table[slug]["bucket"] == "parameters_only"


@pytest.mark.board
def test_every_board_slug_is_bucketed(tmp_path):
    """No entry may be missing from the table; absence would read as zero."""
    table, _ = dp.derive(matches(tmp_path, []))
    assert set(table) == set(dp.board_slugs())
    assert all(v["bucket"] in dp.BUCKETS for v in table.values())


@pytest.mark.board
def test_the_committed_table_matches_the_board():
    """The shipped table must describe today's codes/, or say so loudly."""
    assert dp.check() == 0


def test_the_committed_table_states_its_own_limits():
    """no_match must not be readable as a novelty claim."""
    with open(dp.DERIVED, encoding="utf-8") as f:
        payload = json.load(f)
    assert "not a proof" in payload["caveat"] or "not that the code is unpublished" in payload["caveat"]
    assert payload["counts"] == dp.counts(payload["entries"])


def test_literature_entries_all_carry_evidence():
    with open(dp.DERIVED, encoding="utf-8") as f:
        table = json.load(f)["entries"]
    lit = [(s, v) for s, v in table.items() if v["bucket"] == "literature"]
    assert lit, "the board has published reproductions on it"
    for slug, v in lit:
        assert v["matches"], f"{slug}: literature with no match"
        for m in v["matches"]:
            assert m["ref"] and m["source"] and m["id"], f"{slug}: thin evidence"


def test_no_entry_is_literature_via_an_excluded_source():
    """The exclusion list is load-bearing; nothing may slip past it."""
    _, not_lit, _ = dp.load_sources()
    with open(dp.DERIVED, encoding="utf-8") as f:
        table = json.load(f)["entries"]
    for slug, v in table.items():
        for m in v["matches"]:
            assert m["source"] not in not_lit, f"{slug}: bucketed from an excluded source {m['source']}"


# -- staleness is a state, not a failure (issue #2391) --------------------
def _payload():
    with open(dp.DERIVED, encoding="utf-8") as f:
        return json.load(f)


def _write(payload, tmp_path, monkeypatch):
    p = tmp_path / "derived.json"
    with open(p, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    monkeypatch.setattr(dp, "DERIVED", str(p))
    return p


def test_a_table_missing_new_board_entries_does_not_fail(tmp_path, monkeypatch, capsys):
    """The table cannot be regenerated in CI, so it must not gate on coverage.

    Regenerating needs the literature index, which is deliberately not
    shipped. Failing on coverage meant the first code PR merged after the
    check landed turned main red, and the people blocked were exactly the
    ones who could not fix it.
    """
    payload = _payload()
    dropped = sorted(payload["entries"])[0]
    del payload["entries"][dropped]
    payload["counts"] = dp.counts(payload["entries"])
    _write(payload, tmp_path, monkeypatch)
    assert dp.check() == 0
    out = capsys.readouterr().out
    assert "STALE" in out and dropped in out, "staleness must be reported"


def test_a_broken_table_still_fails(tmp_path, monkeypatch):
    """Integrity is not relaxed: only coverage is."""
    payload = _payload()
    slug = next(s for s, v in payload["entries"].items() if v["bucket"] == "literature")
    payload["entries"][slug]["matches"] = []
    _write(payload, tmp_path, monkeypatch)
    assert dp.check() == 1, "literature with no evidence must fail"

    payload = _payload()
    slug = sorted(payload["entries"])[0]
    payload["entries"][slug]["bucket"] = "definitely_new"
    _write(payload, tmp_path, monkeypatch)
    assert dp.check() == 1, "an unknown bucket must fail"


def test_a_bucket_added_later_is_not_read_as_corruption(tmp_path, monkeypatch):
    """A table written before a bucket existed omits it rather than lying."""
    payload = _payload()
    # the shape a table written before the bucket existed actually has:
    # no not_derived rows and no not_derived key
    payload["entries"] = {s: v for s, v in payload["entries"].items() if v["bucket"] != "not_derived"}
    payload["counts"] = {b: v for b, v in dp.counts(payload["entries"]).items() if b != "not_derived"}
    _write(payload, tmp_path, monkeypatch)
    assert dp.check() == 0, "omitting a later bucket is not corruption"


def test_top_up_records_new_entries_without_the_index(tmp_path, monkeypatch):
    """Anyone merging a code PR can reconcile coverage; no index needed."""
    payload = _payload()
    # an entry that is on the board today: the committed table lags the board
    # between weekly top-ups (the dedup of #6296 removed the entry that sorted
    # first and this test failed on every PR), and a departed slug is dropped
    # by design, so it cannot be the row this checks
    on_board = set(dp.board_slugs())
    dropped = next(s for s in sorted(payload["entries"]) if s in on_board)
    del payload["entries"][dropped]
    payload["entries"]["9999-0-0"] = {"bucket": "no_match", "matches": []}
    payload["counts"] = dp.counts(payload["entries"])
    _write(payload, tmp_path, monkeypatch)

    assert dp.top_up() == 0
    after = json.load(open(dp.DERIVED, encoding="utf-8"))["entries"]
    assert after[dropped]["bucket"] == "not_derived", "a board entry the index has not seen is not_derived"
    assert "9999-0-0" not in after, "a departed entry is dropped"
    assert dp.check() == 0


def test_root_option_checks_and_tops_up_another_tree_without_mutating_the_globals(tmp_path, capsys):
    """CI runs the base branch's script with --root ../submitted.

    The trusted code must not be replaced by the PR, and the global paths must
    be restored after the one-shot CLI call so tests and callers keep reading
    this checkout.
    """
    root = tmp_path / "pr"
    (root / "codes").mkdir(parents=True)
    (root / "research" / "provenance").mkdir(parents=True)
    (root / "codes" / "x-1-1.json").write_text("{}", encoding="utf-8")
    payload = {
        "derivation_version": 1,
        "counts": dp.counts({"x-1-1": {"bucket": "no_match", "matches": []}}),
        "entries": {"x-1-1": {"bucket": "no_match", "matches": []}},
    }
    (root / "research" / "provenance" / "derived.json").write_text(json.dumps(payload), encoding="utf-8")
    (root / "research" / "provenance" / "sources.json").write_text(
        json.dumps({"literature": {}, "not_literature": {}}), encoding="utf-8"
    )
    before = (dp.ROOT, dp.PROV, dp.SOURCES, dp.DERIVED)

    assert dp.main(["--root", str(root), "--check"]) == 0
    assert "ok: derived provenance covers 1 entries" in capsys.readouterr().out
    assert (dp.ROOT, dp.PROV, dp.SOURCES, dp.DERIVED) == before

    (root / "codes" / "y-2-2.json").write_text("{}", encoding="utf-8")
    assert dp.main(["--root", str(root), "--top-up"]) == 0
    after = json.loads((root / "research" / "provenance" / "derived.json").read_text(encoding="utf-8"))
    assert set(after["entries"]) == {"x-1-1", "y-2-2"}
    assert after["entries"]["y-2-2"]["bucket"] == "not_derived"
    assert (dp.ROOT, dp.PROV, dp.SOURCES, dp.DERIVED) == before


def test_top_up_never_promotes_an_underived_entry(tmp_path, monkeypatch):
    """It records what is unknown; it must not launder it into a verdict."""
    payload = _payload()
    on_board = set(dp.board_slugs())
    slug = next(s for s, v in sorted(payload["entries"].items()) if v["bucket"] == "literature" and s in on_board)
    before = dict(payload["entries"][slug])
    _write(payload, tmp_path, monkeypatch)
    dp.top_up()
    after = json.load(open(dp.DERIVED, encoding="utf-8"))["entries"][slug]
    assert after.pop("checks_sha256") == dp.checks_sha256(slug), "the row records which checks it is about"
    before.pop("checks_sha256", None)
    assert after == before, "an already-derived row must not change"


def test_not_derived_is_distinct_from_no_match(tmp_path):
    """The distinction is the point: unchecked is not the same as cleared."""
    assert "not_derived" in dp.BUCKETS
    csvp = matches(tmp_path, [])
    covered = set(css_slugs()[:5])
    table, _ = dp.derive(csvp, covered=covered)
    buckets = {s: v["bucket"] for s, v in table.items()}
    assert all(buckets[s] == "no_match" for s in covered)
    assert any(v == "not_derived" for v in buckets.values())


@pytest.mark.board
def test_the_residual_body_lists_every_unchecked_entry(tmp_path, capsys):
    """The tracking issue is the published remainder (issue #4023).

    Every not_derived entry must appear, nothing the index has seen may, and
    the count the workflow reads has to match the list it publishes.
    """
    out = tmp_path / "body.md"
    assert dp.residual(str(out), "https://example.invalid/runs/1") == 0
    body = out.read_text(encoding="utf-8")
    with open(dp.DERIVED, encoding="utf-8") as f:
        table = json.load(f)["entries"]
    stab = dp.stabilizer_slugs()
    pending = {s for s, v in table.items() if v["bucket"] == "not_derived" and s not in stab}
    outside = {s for s, v in table.items() if v["bucket"] == "not_derived" and s in stab}
    seen = {s for s, v in table.items() if v["bucket"] != "not_derived"}
    blocks = body.split("<details>")[1:]
    listed = set(blocks[0].split("</details>", 1)[0].split())
    assert pending <= listed and not ((seen | outside) & listed)
    if outside:
        # the entries no index run can settle are listed apart and left out of the count
        apart = set(blocks[1].split("</details>", 1)[0].split())
        assert outside <= apart and not (pending & apart) and "does not wait on them" in body
    assert f"{len(pending):,} of the board's {len(table):,} entries" in body
    assert "https://example.invalid/runs/1" in body
    assert (
        capsys.readouterr().out.strip()
        == f"not_derived={len(pending)} stabilizer_outside_method={len(outside)} entries={len(table)}"
    )


# -- a run is merged into the table, never substituted for it (issue #10818) --
def _tree(tmp_path, entries, payload_extra=None, stabilizer=()):
    """Build a small checkout: codes/, sources.json and a committed table."""
    (tmp_path / "codes").mkdir()
    prov = tmp_path / "research" / "provenance"
    prov.mkdir(parents=True)
    for slug in entries:
        doc = {"code_type": "stabilizer"} if slug in stabilizer else {}
        (tmp_path / "codes" / f"{slug}.json").write_text(json.dumps(doc), encoding="utf-8")
    sources = {
        "literature": {"paper": "arXiv:1", "old": "arXiv:0"},
        "not_literature": {},
        "published": {"paper": "2026-10-09"},
    }
    (prov / "sources.json").write_text(json.dumps(sources), encoding="utf-8")
    table = {s: v for s, v in entries.items() if v is not None}
    payload = {"derivation_version": 1, "counts": dp.counts(table), "entries": table, **(payload_extra or {})}
    (prov / "derived.json").write_text(json.dumps(payload), encoding="utf-8")
    return prov / "derived.json"


def _row(bucket, source="old"):
    return {"bucket": bucket, "matches": [{"source": source, "ref": "r", "id": "i"}] if source else []}


def _run(tmp_path, matched, covered):
    csvp = matches(
        tmp_path,
        [
            {"board_slug": s, "other_id": "p:1", "other_source": "paper", "permutation_verified": "True"}
            for s in matched
        ],
    )
    cov = tmp_path / "covered.json"
    cov.write_text(json.dumps(covered), encoding="utf-8")
    return dp.main(["--root", str(tmp_path), "--from-matches", csvp, "--covered", str(cov)])


def test_a_run_keeps_the_verdicts_it_cannot_reproduce(tmp_path, capsys):
    """The defect: --from-matches rebuilt the table and lost every such verdict."""
    table = _tree(
        tmp_path,
        {
            "lit": _row("literature"),
            "lit-again": _row("literature"),
            "par": _row("parameters_only"),
            "par-hit": _row("parameters_only"),
            "none": _row("no_match", None),
            "none-hit": _row("no_match", None),
            "none-unseen": _row("no_match", None),
            "todo": _row("not_derived", None),
            "new": None,
            "new-unseen": None,
        },
    )
    seen = ["lit", "lit-again", "par", "par-hit", "none", "none-hit", "todo", "new"]
    assert _run(tmp_path, ["lit-again", "par-hit", "none-hit"], seen) == 0
    after = json.loads(table.read_text(encoding="utf-8"))
    got = {s: (v["bucket"], v.get("index")) for s, v in after["entries"].items()}
    assert got == {
        "lit": ("literature", "retired"),
        "lit-again": ("literature", None),
        "par": ("parameters_only", "retired"),
        "par-hit": ("literature", None),
        "none": ("no_match", None),
        "none-hit": ("literature", None),
        "none-unseen": ("no_match", "retired"),
        "todo": ("no_match", None),
        "new": ("no_match", None),
        "new-unseen": ("not_derived", None),
    }
    assert after["entries"]["lit"]["matches"] == _row("literature")["matches"], "the old evidence is kept as it was"
    assert [m["source"] for m in after["entries"]["lit-again"]["matches"]] == ["paper"], "a new match replaces the old"
    assert after["counts"] == dp.counts(after["entries"])
    assert "2 verdicts this run did not reproduce, kept: lit par" in capsys.readouterr().out
    assert dp.main(["--root", str(tmp_path), "--check"]) == 0


def test_a_second_run_does_not_call_the_current_index_retired(tmp_path):
    table = _tree(
        tmp_path,
        {"a": _row("literature"), "b": {**_row("literature"), "index": "retired"}, "c": _row("no_match", None)},
        {"index": dp.INDEX},
    )
    assert _run(tmp_path, [], ["a", "b"]) == 0
    after = json.loads(table.read_text(encoding="utf-8"))["entries"]
    assert {s: (v["bucket"], v.get("index")) for s, v in after.items()} == {
        "a": ("literature", None),
        "b": ("literature", "retired"),
        "c": ("no_match", None),
    }


def test_a_run_never_clears_a_stabilizer_entry(tmp_path):
    """The checker decides CSS pairs only, so even a covered list cannot clear one."""
    table = _tree(
        tmp_path,
        {"s": _row("not_derived", None), "s-new": None, "s-par": _row("parameters_only")},
        stabilizer=("s", "s-new", "s-par"),
    )
    assert _run(tmp_path, [], ["s", "s-new", "s-par"]) == 0
    after = json.loads(table.read_text(encoding="utf-8"))["entries"]
    assert {s: v["bucket"] for s, v in after.items()} == {
        "s": "not_derived",
        "s-new": "not_derived",
        "s-par": "parameters_only",
    }


def test_from_matches_refuses_to_run_without_the_covered_list(tmp_path):
    table = _tree(tmp_path, {"a": _row("not_derived", None)})
    before = table.read_bytes()
    with pytest.raises(SystemExit):
        dp.main(["--root", str(tmp_path), "--from-matches", matches(tmp_path, [])])
    assert table.read_bytes() == before


def test_a_match_carries_the_date_its_source_was_published(tmp_path):
    """A match does not say who was first; the date lets a reader decide."""
    table = _tree(tmp_path, {"a": None})
    assert _run(tmp_path, ["a"], ["a"]) == 0
    after = json.loads(table.read_text(encoding="utf-8"))["entries"]
    assert after["a"]["matches"][0]["published"] == "2026-10-09"


def test_a_top_up_keeps_the_retired_marks(tmp_path):
    table = _tree(tmp_path, {"a": {**_row("literature"), "index": "retired"}, "b": None}, {"index": dp.INDEX})
    assert dp.main(["--root", str(tmp_path), "--top-up"]) == 0
    after = json.loads(table.read_text(encoding="utf-8"))
    assert after["index"] == dp.INDEX and after["entries"]["a"]["index"] == "retired"
    assert after["entries"]["b"]["bucket"] == "not_derived"


@pytest.mark.board
def test_an_empty_run_loses_nothing_from_the_committed_table():
    """The real table, merged with a run that saw everything and matched nothing."""
    payload = _payload()
    fresh = {s: {"bucket": "no_match", "matches": []} for s in payload["entries"]}
    after, _ = dp.merge(payload, fresh)
    for bucket in ("literature", "parameters_only"):
        kept = {s for s, v in after.items() if v["bucket"] == bucket}
        assert kept == {s for s, v in payload["entries"].items() if v["bucket"] == bucket}


# -- a kept match counts only while its source is listed as published ----------
def _reclassify(tmp_path, source, to):
    p = tmp_path / "research" / "provenance" / "sources.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    ref = doc["literature"].pop(source)
    doc.setdefault(to, {})[source] = ref
    p.write_text(json.dumps(doc), encoding="utf-8")


def test_a_source_moved_to_not_literature_demotes_its_kept_rows(tmp_path, capsys):
    """The move is how the table stays honest; a merge must not undo it."""
    both = {"bucket": "literature", "matches": _row("literature")["matches"] + _row("literature", "paper")["matches"]}
    table = _tree(
        tmp_path,
        {
            "lit": _row("literature"),
            "lit-unseen": _row("literature"),
            "par": _row("parameters_only"),
            "both": both,
            "other": _row("literature", "paper"),
        },
    )
    assert dp.main(["--root", str(tmp_path), "--check"]) == 0
    _reclassify(tmp_path, "old", "not_literature")
    capsys.readouterr()
    assert dp.main(["--root", str(tmp_path), "--check"]) == 1, "the table still calls the source literature"
    out = capsys.readouterr().out
    assert "BROKEN (2 problems)" in out and "lit: literature, but" in out and "both:" not in out

    assert _run(tmp_path, [], ["lit", "par", "both", "other"]) == 0
    after = json.loads(table.read_text(encoding="utf-8"))["entries"]
    assert {s: v["bucket"] for s, v in after.items()} == {
        "lit": "no_match",
        "lit-unseen": "not_derived",
        "par": "no_match",
        "both": "literature",
        "other": "literature",
    }
    assert [m["source"] for m in after["both"]["matches"]] == ["paper"]
    assert "3 verdicts lost because sources.json no longer lists their source: " in capsys.readouterr().out
    assert dp.main(["--root", str(tmp_path), "--check"]) == 0


def test_a_source_moved_to_parameters_only_keeps_the_weaker_verdict(tmp_path):
    table = _tree(tmp_path, {"lit": _row("literature")})
    _reclassify(tmp_path, "old", "parameters_only")
    assert dp.main(["--root", str(tmp_path), "--check"]) == 1
    assert _run(tmp_path, [], ["lit"]) == 0
    assert json.loads(table.read_text(encoding="utf-8"))["entries"]["lit"]["bucket"] == "parameters_only"


# -- a distance revision renames the entry, not the code ------------------------
CHECKS = {"X": [[0, 1, 2, 3]], "Z": [[0, 1, 2, 3]]}
OTHER = {"X": [[0, 1, 2, 3]], "Z": [[0, 1]]}


def _code(tmp_path, slug, checks):
    (tmp_path / "codes" / f"{slug}.json").write_text(json.dumps({"checks": checks}), encoding="utf-8")


def _reconcile(tmp_path, how):
    """Run the top-up, or a merge of a run that saw every entry and matched none; return the rows."""
    if how == "top-up":
        assert dp.main(["--root", str(tmp_path), "--top-up"]) == 0
    else:
        assert _run(tmp_path, [], sorted(p.stem for p in (tmp_path / "codes").iterdir())) == 0
    assert dp.main(["--root", str(tmp_path), "--check"]) == 0
    text = (tmp_path / "research" / "provenance" / "derived.json").read_text(encoding="utf-8")
    return json.loads(text)["entries"]


def _revisable(tmp_path, bucket="literature", checks=CHECKS):
    _tree(tmp_path, {"4-2-3": _row(bucket)})
    _code(tmp_path, "4-2-3", checks)
    return dp.main(["--root", str(tmp_path), "--top-up"])


HOW = pytest.mark.parametrize("how, unseen", [("top-up", "not_derived"), ("merge", "no_match")])


@HOW
def test_a_literature_row_follows_a_distance_revision(tmp_path, capsys, how, unseen):
    assert _revisable(tmp_path) == 0
    (tmp_path / "codes" / "4-2-3.json").unlink()
    # row order is formatting; the checks are the same
    _code(tmp_path, "4-2-2", {side: [row[::-1] for row in rows] for side, rows in CHECKS.items()})
    capsys.readouterr()
    after = _reconcile(tmp_path, how)
    assert set(after) == {"4-2-2"}
    assert after["4-2-2"]["bucket"] == "literature"
    assert after["4-2-2"]["matches"] == _row("literature")["matches"]
    assert "4-2-3->4-2-2" in capsys.readouterr().out


@HOW
def test_a_literature_row_never_moves_to_different_checks(tmp_path, how, unseen):
    assert _revisable(tmp_path) == 0
    (tmp_path / "codes" / "4-2-3.json").unlink()
    _code(tmp_path, "4-2-2", OTHER)
    assert {s: v["bucket"] for s, v in _reconcile(tmp_path, how).items()} == {"4-2-2": unseen}


@HOW
def test_a_parameters_only_row_does_not_follow_a_revision(tmp_path, how, unseen):
    """Its (n, k, d) is the whole verdict, and d is what changed."""
    assert _revisable(tmp_path, "parameters_only") == 0
    (tmp_path / "codes" / "4-2-3.json").unlink()
    _code(tmp_path, "4-2-2", CHECKS)
    assert {s: v["bucket"] for s, v in _reconcile(tmp_path, how).items()} == {"4-2-2": unseen}


@HOW
def test_a_row_moves_off_a_slug_that_another_code_took(tmp_path, how, unseen):
    """Two revisions in one week: the first lands on the slug the second left."""
    _tree(tmp_path, {"4-2-4": _row("literature"), "4-2-3": _row("literature", "paper")})
    _code(tmp_path, "4-2-4", CHECKS)
    _code(tmp_path, "4-2-3", OTHER)
    assert dp.main(["--root", str(tmp_path), "--top-up"]) == 0
    _code(tmp_path, "4-2-4", {"X": [[0, 1]], "Z": [[2, 3]]})
    _code(tmp_path, "4-2-3", CHECKS)
    _code(tmp_path, "4-2-2", OTHER)
    after = _reconcile(tmp_path, how)
    assert {s: (v["bucket"], [m["source"] for m in v["matches"]]) for s, v in after.items()} == {
        "4-2-4": (unseen, []),
        "4-2-3": ("literature", ["old"]),
        "4-2-2": ("literature", ["paper"]),
    }


def test_a_row_without_a_checks_hash_does_not_move(tmp_path):
    """Nothing says which checks it was about, so the renamed entry is unchecked."""
    _tree(tmp_path, {"4-2-3": _row("literature")})
    (tmp_path / "codes" / "4-2-3.json").unlink()
    _code(tmp_path, "4-2-2", CHECKS)
    assert _reconcile(tmp_path, "top-up")["4-2-2"]["bucket"] == "not_derived"


def test_the_checks_hash_is_the_one_certificates_use():
    sys.path.insert(0, os.path.join(os.path.dirname(_HERE), "verify"))
    from qldpc_verify import checks_sha256

    for slug in css_slugs()[:20]:
        with open(os.path.join(dp.ROOT, "codes", f"{slug}.json"), encoding="utf-8") as f:
            assert dp.checks_sha256(slug) == checks_sha256(json.load(f))


def test_the_tracking_issue_names_the_file_the_run_wrote(tmp_path):
    _tree(tmp_path, {"a": _row("not_derived", None)})
    body = tmp_path / "body.md"
    assert dp.main(["--root", str(tmp_path), "--residual", str(body)]) == 0
    assert "--covered covered.json`" in body.read_text(encoding="utf-8")
