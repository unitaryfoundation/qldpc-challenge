"""The ./qldpc launcher installs the research extra, which holds the search CI refutes distances with.

Without it a fresh clone files claims that were never searched the way CI
searches them. A machine that cannot build the extra keeps the other
subcommands.
"""

import os
import subprocess

LAUNCHER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qldpc")


def _run(tmp_path, extra_installs):
    """Run the launcher against a stand-in `uv` that records its arguments; return (result, recorded calls)."""
    log = tmp_path / "calls"
    uv = tmp_path / "uv"
    fail = "" if extra_installs else 'case "$*" in *"--extra research"*) exit 1;; esac\n'
    uv.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\n{fail}exit 0\n', encoding="utf-8")
    uv.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    proc = subprocess.run([LAUNCHER, "targets", "a b"], env=env, capture_output=True, text=True, check=False)
    return proc, log.read_text(encoding="utf-8").splitlines()


def test_the_launcher_runs_the_cli_with_the_research_extra(tmp_path):
    proc, calls = _run(tmp_path, extra_installs=True)
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert calls[-1].startswith("run --quiet --extra research python ")
    assert calls[-1].endswith("cli/qldpc.py targets a b")


def test_a_failed_install_is_reported_and_the_cli_still_runs(tmp_path):
    proc, calls = _run(tmp_path, extra_installs=False)
    assert proc.returncode == 0
    assert "research extra could not be installed" in proc.stderr
    assert "--extra" not in calls[-1]
    assert calls[-1].endswith("cli/qldpc.py targets a b")
