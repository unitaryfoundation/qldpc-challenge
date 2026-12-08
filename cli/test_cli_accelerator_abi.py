"""An accelerator built for another Python is named as such, not as "not built".

A worktree that copies verify/gf2_fast.cpython-3XY-*.so from another checkout
gets that checkout's Python's build; when this environment's uv picked another
minor version the import fails, and the refusal used to say the accelerator was
not built, sending the reader to look for a build that was right there.
"""

import argparse
import os
import subprocess
import sysconfig

import pytest
import qldpc


def _args(fast):
    return argparse.Namespace(fast_trials=fast)


def _seed_sources(root, cpp=b"// cpp v1\n", setup=b"# setup v1\n"):
    (root / "verify").mkdir(parents=True, exist_ok=True)
    (root / "verify" / "gf2_fast.cpp").write_bytes(cpp)
    (root / "verify" / "setup_gf2_fast.py").write_bytes(setup)


def test_a_build_for_another_python_is_named(tmp_path, monkeypatch):
    (tmp_path / "verify").mkdir()
    (tmp_path / "verify" / "gf2_fast.cpython-299-darwin.so").write_bytes(b"")
    monkeypatch.setattr(qldpc, "_ROOT", str(tmp_path))
    monkeypatch.setattr(qldpc.hd, "_fast", None)
    with pytest.raises(SystemExit) as e:
        qldpc._accelerator_requirement(_args(1000))
    msg = str(e.value)
    assert "gf2_fast.cpython-299-darwin.so, built for another Python" in msg
    assert "make fast" in msg
    assert "./qldpc build-accel" in msg
    assert "verify/setup_gf2_fast.py build_ext" in msg


def test_no_build_at_all_says_not_built_and_prints_exact_build_command(tmp_path, monkeypatch):
    (tmp_path / "verify").mkdir()
    monkeypatch.setattr(qldpc, "_ROOT", str(tmp_path))
    monkeypatch.setattr(qldpc.hd, "_fast", None)
    with pytest.raises(SystemExit) as e:
        qldpc._accelerator_requirement(_args(1000))
    msg = str(e.value)
    assert "is not built" in msg
    assert "./qldpc build-accel" in msg
    assert "uv run --frozen --with pybind11 --with setuptools python verify/setup_gf2_fast.py" in msg


def test_a_build_for_this_python_is_not_called_a_mismatch(tmp_path, monkeypatch):
    (tmp_path / "verify").mkdir()
    here = sysconfig.get_config_var("EXT_SUFFIX")
    (tmp_path / "verify" / f"gf2_fast{here}").write_bytes(b"")
    (tmp_path / "verify" / "gf2_fast.cpython-299-darwin.so").write_bytes(b"")
    monkeypatch.setattr(qldpc, "_ROOT", str(tmp_path))
    assert qldpc._accelerator_abi_mismatch() == ""


def test_fast_trials_zero_needs_no_accelerator(monkeypatch):
    monkeypatch.setattr(qldpc.hd, "_fast", None)
    qldpc._accelerator_requirement(_args(0))


def test_stale_accelerator_is_refused_with_rebuild_command(tmp_path, monkeypatch):
    _seed_sources(tmp_path)
    here = sysconfig.get_config_var("EXT_SUFFIX")
    so = tmp_path / "verify" / f"gf2_fast{here}"
    so.write_bytes(b"old-binary")
    os.utime(so, (1000, 1000))
    os.utime(tmp_path / "verify" / "gf2_fast.cpp", (2000, 2000))
    monkeypatch.setattr(qldpc, "_ROOT", str(tmp_path))
    monkeypatch.setattr(qldpc.hd, "_fast", object())
    monkeypatch.setenv("QLDPC_ACCEL_CACHE", str(tmp_path / "cache"))
    with pytest.raises(SystemExit) as e:
        qldpc._accelerator_requirement(_args(1000))
    msg = str(e.value)
    assert "is stale" in msg
    assert "verify/gf2_fast.cpp" in msg
    assert "./qldpc build-accel" in msg
    assert "make fast" in msg


def test_build_accel_populates_and_reuses_source_hash_cache_across_worktrees(tmp_path, monkeypatch):
    wt1 = tmp_path / "wt1"
    wt2 = tmp_path / "wt2"
    cache = tmp_path / "shared-cache"
    _seed_sources(wt1)
    _seed_sources(wt2)
    here = sysconfig.get_config_var("EXT_SUFFIX")
    monkeypatch.setenv("QLDPC_ACCEL_CACHE", str(cache))

    calls = []

    def fake_run(cmd, cwd=None, check=False):
        calls.append((cmd, cwd))
        (tmp_path / os.path.relpath(cwd, tmp_path) / "verify" / f"gf2_fast{here}").write_bytes(b"compiled-so")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(qldpc.subprocess, "run", fake_run)

    # First worktree compiles and populates cache.
    monkeypatch.setattr(qldpc, "_ROOT", str(wt1))
    args1 = qldpc.build_parser().parse_args(["build-accel"])
    assert args1.func(args1) == 0
    assert len(calls) == 1
    assert args1._result["reused_cache"] is False
    assert (wt1 / "verify" / f"gf2_fast{here}").read_bytes() == b"compiled-so"

    # Second worktree with identical source hash reuses cache without invoking compiler.
    monkeypatch.setattr(qldpc, "_ROOT", str(wt2))
    args2 = qldpc.build_parser().parse_args(["build-accel"])
    assert args2.func(args2) == 0
    assert len(calls) == 1
    assert args2._result["reused_cache"] is True
    assert (wt2 / "verify" / f"gf2_fast{here}").read_bytes() == b"compiled-so"

    # Even if git checkout touches gf2_fast.cpp mtime later, cache-matched .so is not stale.
    os.utime(wt2 / "verify" / f"gf2_fast{here}", (1000, 1000))
    os.utime(wt2 / "verify" / "gf2_fast.cpp", (2000, 2000))
    assert qldpc._accelerator_stale_source(str(wt2)) == ""

    # --rebuild forces a fresh compile.
    args3 = qldpc.build_parser().parse_args(["build-accel", "--rebuild"])
    assert args3.func(args3) == 0
    assert len(calls) == 2
    assert args3._result["reused_cache"] is False
