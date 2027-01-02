"""`qldpc submit` mints the trivial lower bound beside a new entry (issue #7632).

The certificate is written only when the entry goes into the repo's own
codes/; a dry run, a custom --out, or --no-trivial-cert leaves certs/ alone.
"""

import json
import os

import numpy as np
import pytest
import qldpc
from qldpc_verify import _matrix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAST = ["--trials", "300", "--fast-trials", "0", "--no-circuit", "--family", "other"]


def _npz(tmp, slug):
    doc = json.load(open(os.path.join(ROOT, "codes", f"{slug}.json")))
    n = doc["n"]
    path = tmp / f"{slug}.npz"
    np.savez(path, hx=_matrix(doc["checks"]["X"], n), hz=_matrix(doc["checks"]["Z"], n))
    return str(path), doc


@pytest.fixture(autouse=True)
def _no_board(monkeypatch):
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda: [])
    monkeypatch.setattr(qldpc, "_board_identities", lambda: ([], lambda rep: (set(), set())))


def _record(capsys):
    out = capsys.readouterr().out
    return json.loads(out)


def test_the_helper_mints_once_and_never_for_d_1(tmp_path):
    doc = json.load(open(os.path.join(ROOT, "codes", "7-1-3.json")))
    certs = tmp_path / "certs"
    path = qldpc._mint_trivial_cert(doc, "7-1-3", certs_dir=str(certs))
    assert path == str(certs / "7-1-3.json")
    cert = json.load(open(path))
    assert cert["d_lower"] == 2 and cert["solver"].startswith("linear algebra")
    assert qldpc._mint_trivial_cert(doc, "7-1-3", certs_dir=str(certs)) is None, "an existing file is kept"
    one = dict(doc, distance=dict(doc["distance"], d=1))
    assert qldpc._mint_trivial_cert(one, "7-1-1", certs_dir=str(certs)) is None


@pytest.mark.fullboard
def test_a_custom_out_dir_and_a_dry_run_write_no_certificate(tmp_path, capsys):
    path, _doc = _npz(tmp_path, "7-1-3")
    out = str(tmp_path / "codes")
    before = sorted(os.listdir(os.path.join(ROOT, "certs")))
    rc = qldpc.main(["submit", path, "--authors", "@me", "--out", out, "--json", *FAST])
    rec = _record(capsys)
    assert rc == 0 and rec.get("cert_path") is None
    assert os.path.exists(rec["code_path"])
    rc = qldpc.main(["submit", path, "--authors", "@me", "--out", out, "--json", "--dry-run", *FAST])
    rec = _record(capsys)
    assert rc == 0 and rec.get("cert_path") is None
    assert sorted(os.listdir(os.path.join(ROOT, "certs"))) == before


def test_the_batch_forwards_the_opt_out():
    import argparse

    args = argparse.Namespace(
        authors=["@me"],
        out="codes",
        trials=300,
        fast_trials=0,
        seed=0,
        circuit=False,
        dry_run=False,
        base_ref="",
        anonymous=False,
        force=False,
        no_trivial_cert=True,
        model="",
        harness="",
        construction="",
        family="",
        slug="",
        name="",
        notes="",
        peer_audit="",
        note_file="",
        note_dir="",
        manifest_meta=None,
    )
    argv = qldpc._batch_submit_argv(args, "x.npz")
    assert "--no-trivial-cert" in argv
    args.no_trivial_cert = False
    assert "--no-trivial-cert" not in qldpc._batch_submit_argv(args, "x.npz")
