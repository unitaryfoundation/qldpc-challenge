"""Every code-calculus campaign script goes through the bridge's version gate (issue #7551).

A script that imports ``machine`` must locate code-calculus through
``calculus_bridge.require`` with the release line it was checked against,
and carry no personal checkout path. With a checkout present, every such
script answers ``--help`` (so its imports resolve on the current library),
and against a checkout of another release line the gate stops it before
the first ``machine`` import.
"""

import glob
import os
import re
import subprocess
import sys

import calculus_bridge as CB
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def scripts():
    out = []
    for path in sorted(glob.glob(os.path.join(ROOT, "research", "campaigns", "cc-*", "*.py"))) + [
        os.path.join(ROOT, "research", "reachability_campaign.py")
    ]:
        text = open(path, encoding="utf-8").read()
        if '__name__ == "__main__"' not in text:
            continue  # a helper module is gated by the script that imports it
        if "from machine" in text or "import machine" in text or "from machine." in text:
            out.append(path)
    return out


def test_every_calculus_script_declares_its_release_and_calls_the_gate():
    found = scripts()
    assert found, "no code-calculus scripts found"
    for path in found:
        text = open(path, encoding="utf-8").read()
        rel = os.path.relpath(path, ROOT)
        assert re.search(r'^CODE_CALCULUS_RELEASE = "\d+\.\d+"', text, re.M), f"{rel}: no CODE_CALCULUS_RELEASE"
        assert "calculus_bridge.require(CODE_CALCULUS_RELEASE)" in text, f"{rel}: does not call the version gate"
        assert "/Users/" not in text and "/home/" not in text, f"{rel}: carries a personal checkout path"
        gate_at = text.index("calculus_bridge.require(")
        top_level = [i for i in (text.find("\nfrom machine"), text.find("\nimport machine")) if i >= 0]
        if top_level:  # a script that imports machine inside its functions is gated at module load anyway
            assert gate_at < min(top_level), f"{rel}: the gate must run before the first machine import"


def test_the_greedy_campaign_no_longer_asks_for_a_deep_verify_it_cannot_run():
    text = open(
        os.path.join(ROOT, "research", "campaigns", "cc-run-campaign-greedy-2026-11-11", "run.py"), encoding="utf-8"
    ).read()
    assert "deep_verify=True" not in text and "deep_verify=False" in text


@pytest.mark.skipif(not CB.available(), reason=f"code-calculus not found (set {CB.ENV} to a checkout)")
def test_every_script_imports_cleanly_on_the_checkout_and_refuses_another_line(tmp_path):
    calculus = CB.load()
    env = dict(os.environ, CODE_CALCULUS_PATH=calculus.root)
    for path in scripts():
        if "argparse" not in open(path, encoding="utf-8").read():
            continue
        proc = subprocess.run(
            [sys.executable, path, "--help"], capture_output=True, text=True, env=env, cwd=ROOT, check=False
        )
        assert proc.returncode == 0, f"{os.path.relpath(path, ROOT)} --help failed:\n{proc.stderr[-800:]}"
    # a checkout of another release line stops the first script at the gate
    fake = tmp_path / "cc"
    (fake / "machine").mkdir(parents=True)
    (fake / "machine" / "__init__.py").write_text("")
    for name in ("priced_calculus", "ingestion", "intervals"):
        (fake / "machine" / f"{name}.py").write_text(
            "CodeState = DistanceLedger = Malformed = NoDerivation = object\n"
            "def ingest(d): pass\ndef checks_sha256(d): pass\n"
        )
    (fake / "CHANGELOG.md").write_text("# Changelog\n\n## [0.9.0] - 2027-01-01\n")
    script = os.path.join(ROOT, "research", "campaigns", "cc-run-campaign-greedy-2026-11-11", "run.py")
    proc = subprocess.run(
        [sys.executable, script, "--help"],
        capture_output=True,
        text=True,
        env=dict(os.environ, CODE_CALCULUS_PATH=str(fake)),
        cwd=ROOT,
        check=False,
    )
    assert proc.returncode != 0 and "release 0.9.0" in proc.stderr
