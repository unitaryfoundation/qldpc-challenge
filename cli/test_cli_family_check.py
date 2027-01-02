"""submit and submit-batch check --family against provenance.construction (issue #8399).

A candidate whose construction names its family (for example a bivariate-bicycle
or pair-partition CPM code) but is filed as ``--family other`` used to pass
``submit --dry-run`` and the local gate and fail only later in CI's
``verify/test_family_tag_consistency.py``. Both commands now run
``verify/family_rules.contradictions`` up front and infer the unambiguous
family when ``--family`` is omitted.
"""

import json
import os
import sys

import numpy as np
import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "cli"))
import qldpc  # noqa: E402

# Steane [[7,1,3]] check matrices for fast unit tests.
_STEANE = np.array(
    [
        [1, 1, 1, 1, 0, 0, 0],
        [1, 1, 0, 0, 1, 1, 0],
        [1, 0, 1, 0, 1, 0, 1],
    ],
    dtype=np.int8,
)


def _steane_npz(tmp_path, name="steane.npz"):
    path = tmp_path / name
    np.savez(path, HX=_STEANE, HZ=_STEANE)
    return str(path)


def _steane_draft(tmp_path, construction, name="steane.json", family=None, locality=None):
    sup = [[int(q) for q in np.where(r)[0]] for r in _STEANE]
    side = {"value": 3, "confidence": "upper_bound", "witness": [0, 1, 2]}
    doc = {
        "schema_version": "0.1",
        "name": "[[7,1,3]]",
        "code_type": "CSS",
        "n": 7,
        "k": 1,
        "checks": {"X": sup, "Z": sup},
        "distance": {"d": 3, "X": dict(side), "Z": dict(side)},
        "provenance": {
            "authors": ["@me"],
            "construction": construction,
            "origin": "submission",
            "date": "2026-12-08",
            "model": "human",
        },
    }
    if family is not None:
        doc["family"] = family
    if locality is not None:
        doc["locality"] = locality
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path)


def _run_cli(argv):
    parser = qldpc.build_parser()
    args = parser.parse_args(argv)
    rc = args.func(args)
    return rc, getattr(args, "_result", {})


def test_submit_refuses_contradicting_family_on_dry_run_before_search(tmp_path, monkeypatch, capsys):
    code = _steane_npz(tmp_path)
    searched = []
    monkeypatch.setattr(qldpc, "build_submission", lambda *a, **kw: searched.append(1))
    rc, res = _run_cli(
        [
            "submit",
            code,
            "--authors",
            "@me",
            "--model",
            "human",
            "--family",
            "other",
            "--construction",
            "Bivariate bicycle code with l=6, m=6",
            "--fast-trials",
            "0",
            "--dry-run",
            "--out",
            str(tmp_path / "codes"),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert not searched, "family contradiction must refuse before spending the distance search"
    assert res["error"]["stage"] == "family"
    assert res["error"]["expected"] == "bivariate-bicycle"
    assert "bivariate-bicycle" in out
    assert "--family bivariate-bicycle" in out


def test_submit_refuses_contradiction_against_reused_draft_construction(tmp_path, monkeypatch):
    draft = _steane_draft(tmp_path, "Generalized bicycle CSS code (l=15)")
    searched = []
    monkeypatch.setattr(qldpc, "build_submission", lambda *a, **kw: searched.append(1))
    rc, res = _run_cli(
        [
            "submit",
            draft,
            "--authors",
            "@me",
            "--reuse-witnesses",
            "--min-fast-trials",
            "0",
            "--fast-trials",
            "0",
            "--family",
            "other",
            "--dry-run",
            "--out",
            str(tmp_path / "codes"),
        ]
    )
    assert rc == 1
    assert not searched
    assert res["error"]["stage"] == "family"
    assert res["error"]["expected"] == "generalized-bicycle"


def test_submit_infers_unambiguous_family_when_omitted(tmp_path, monkeypatch):
    code = _steane_npz(tmp_path)
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    monkeypatch.setattr(qldpc, "board_dedup", lambda *a, **kw: {"checked": True, "match": None, "kind": None})
    rc, res = _run_cli(
        [
            "submit",
            code,
            "--authors",
            "@me",
            "--model",
            "human",
            "--construction",
            "Bivariate bicycle code with l=6, m=6",
            "--trials",
            "50",
            "--fast-trials",
            "0",
            "--no-structural",
            "--dry-run",
            "--out",
            str(tmp_path / "codes"),
        ]
    )
    assert rc == 0
    assert res["doc"]["family"] == "bivariate-bicycle"


def test_derived_construction_keeps_other_without_contradiction(tmp_path, monkeypatch):
    code = _steane_npz(tmp_path)
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    monkeypatch.setattr(qldpc, "board_dedup", lambda *a, **kw: {"checked": True, "match": None, "kind": None})
    for con in (
        "One amplification of [[126,20,11]] bivariate-bicycle base by flagged [[4,2,2]] amplifier",
        "Genon code: quotient of the [[288,12,18]] bivariate-bicycle code by ZX-duality",
        "Check deletion from codes/72-12-6.json: row 3 removed",
    ):
        rc, res = _run_cli(
            [
                "submit",
                code,
                "--authors",
                "@me",
                "--model",
                "human",
                "--family",
                "other",
                "--construction",
                con,
                "--trials",
                "50",
                "--fast-trials",
                "0",
                "--no-structural",
                "--dry-run",
                "--out",
                str(tmp_path / "codes"),
            ]
            # a construction that names a board entry declares it (verify/check_derived.py, issue #19522)
            + (["--derived-from", "codes/72-12-6.json:other"] if "codes/" in con else [])
        )
        assert rc == 0, con
        assert res["doc"]["family"] == "other"


def test_more_specific_family_is_accepted():
    doc = {"family": "tile", "provenance": {"construction": "Bivariate bicycle open-boundary tile code"}}
    assert qldpc._family_contradiction_error("x", doc) is None


def test_submit_batch_refuses_shared_family_contradiction_up_front(tmp_path):
    code = _steane_npz(tmp_path)
    args = qldpc.build_parser().parse_args(
        [
            "submit-batch",
            code,
            "--authors",
            "@me",
            "--model",
            "Claude Opus 4.8",
            "--family",
            "other",
            "--construction",
            "Pair-partition CPM code (arXiv:2607.14091)",
            "--fast-trials",
            "0",
            "--dry-run",
        ]
    )
    with pytest.raises(SystemExit) as exc:
        qldpc.validate_batch_flags(args)
    assert "pair-partition-cpm" in str(exc.value)


def test_submit_batch_refuses_per_candidate_manifest_contradiction(tmp_path):
    code = _steane_npz(tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            [
                {
                    "path": code,
                    "family": "other",
                    "construction": "Bivariate bicycle code (l=6, m=6)",
                }
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as exc:
        _run_cli(
            [
                "submit-batch",
                "--manifest",
                str(manifest),
                "--authors",
                "@me",
                "--model",
                "Claude Opus 4.8",
                "--fast-trials",
                "0",
                "--dry-run",
                "--out",
                str(tmp_path / "codes"),
            ]
        )
    assert "from --manifest" in str(exc.value)
    assert "bivariate-bicycle" in str(exc.value)


def test_submit_batch_refuses_reused_draft_construction_contradiction(tmp_path, monkeypatch):
    draft = _steane_draft(tmp_path, "Generalized bicycle CSS code (l=15)")
    gated = []
    monkeypatch.setattr(qldpc, "_batch_run_submit", lambda *a, **kw: gated.append(1))
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    rc, res = _run_cli(
        [
            "submit-batch",
            draft,
            "--authors",
            "@me",
            "--model",
            "Claude Opus 4.8",
            "--family",
            "other",
            "--no-deep",
            "--min-fast-trials",
            "0",
            "--fast-trials",
            "0",
            "--dry-run",
            "--out",
            str(tmp_path / "codes"),
        ]
    )
    assert rc == 1
    assert not gated
    assert res["candidates"][0]["status"] == "refused"
    assert res["candidates"][0]["error"]["stage"] == "family"
    assert res["candidates"][0]["error"]["expected"] == "generalized-bicycle"


def test_submit_preserves_the_drafts_family_when_omitted(tmp_path, monkeypatch):
    # A draft that already declares its family (the usual staged-candidate
    # shape) must keep it when --family is omitted and the construction
    # names no family to infer: rebuilding the document used to drop the
    # tag, and CI's vocabulary test then refused every such entry.
    draft = _steane_draft(
        tmp_path,
        "One-term neighbour of codes/72-12-6.json",
        family="bivariate-bicycle",
    )
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    monkeypatch.setattr(qldpc, "board_dedup", lambda *a, **kw: {"checked": True, "match": None, "kind": None})
    rc, res = _run_cli(
        [
            "submit",
            draft,
            "--authors",
            "@me",
            "--trials",
            "50",
            "--fast-trials",
            "0",
            "--no-structural",
            "--dry-run",
            "--out",
            str(tmp_path / "codes"),
        ]
    )
    assert rc == 0
    assert res["doc"]["family"] == "bivariate-bicycle"


def test_submit_refuses_an_entry_with_no_vocabulary_family(tmp_path, monkeypatch):
    # No --family, no draft tag, and a construction that names no family:
    # refuse at submit (stage "family") instead of writing an entry CI's
    # vocabulary test will reject.
    draft = _steane_draft(tmp_path, "One-term neighbour of codes/72-12-6.json")
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    monkeypatch.setattr(qldpc, "board_dedup", lambda *a, **kw: {"checked": True, "match": None, "kind": None})
    rc, res = _run_cli(
        [
            "submit",
            draft,
            "--authors",
            "@me",
            "--trials",
            "50",
            "--fast-trials",
            "0",
            "--no-structural",
            "--dry-run",
            "--out",
            str(tmp_path / "codes"),
        ]
    )
    assert rc == 1
    assert res["error"]["stage"] == "family"
    assert "--family" in res["error"]["hint"]


def test_submit_keeps_the_drafts_locality_layers_when_omitted(tmp_path, monkeypatch):
    # A bilayer draft (two qubits per site) re-emitted without --layers
    # used to come back as layers=1 and fail occupancy at verify.
    locality = {
        "coordinates": [[0, 0], [0, 0], [1, 0], [1, 0], [2, 0], [2, 0], [3, 0]],
        "layers": 2,
    }
    draft = _steane_draft(
        tmp_path,
        "One-term neighbour of codes/72-12-6.json",
        family="bivariate-bicycle",
        locality=locality,
    )
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    monkeypatch.setattr(qldpc, "board_dedup", lambda *a, **kw: {"checked": True, "match": None, "kind": None})
    rc, res = _run_cli(
        [
            "submit",
            draft,
            "--authors",
            "@me",
            "--trials",
            "50",
            "--fast-trials",
            "0",
            "--no-structural",
            "--dry-run",
            "--out",
            str(tmp_path / "codes"),
        ]
    )
    assert rc == 0
    assert res["doc"]["locality"]["layers"] == 2


def test_a_manifest_may_carry_layers_per_candidate(tmp_path):
    code = _steane_npz(tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps([{"path": code, "layers": 2}]))
    assert qldpc._batch_manifest(str(manifest))[0][1]["layers"] == 2
    manifest.write_text(json.dumps([{"path": code, "layers": "3"}]))
    assert qldpc._batch_manifest(str(manifest))[0][1]["layers"] == 3
    manifest.write_text(json.dumps([{"path": code, "layers": 0}]))
    with pytest.raises(SystemExit):
        qldpc._batch_manifest(str(manifest))


def test_provenance_keeps_draft_construction_in_no_deep_mode():
    # --no-deep files the draft's witnesses as-is (the reuse mode
    # _effective_construction already recognised); its construction text
    # is the description of that imported code and must survive, while an
    # ordinary re-submit still does not copy someone else's text.
    draft = {"provenance": {"construction": "One-term neighbour of codes/72-12-6.json"}}
    args = qldpc.build_parser().parse_args(
        ["submit", "x.npz", "--authors", "@me", "--no-deep"]
    )
    assert qldpc._provenance(args, draft)["construction"] == (
        "One-term neighbour of codes/72-12-6.json"
    )
    plain = qldpc.build_parser().parse_args(["submit", "x.npz", "--authors", "@me"])
    assert qldpc._provenance(plain, draft)["construction"] == "contributed via qldpc submit"
