"""An accelerator built for another Python is named as such, not as "not built".

A worktree that copies verify/gf2_fast.cpython-3XY-*.so from another checkout
gets that checkout's Python's build; when this environment's uv picked another
minor version the import fails, and the refusal used to say the accelerator was
not built, sending the reader to look for a build that was right there.
"""

import argparse
import sysconfig

import pytest
import qldpc


def _args(fast):
    return argparse.Namespace(fast_trials=fast)


def test_a_build_for_another_python_is_named(tmp_path, monkeypatch):
    (tmp_path / "verify").mkdir()
    (tmp_path / "verify" / "gf2_fast.cpython-299-darwin.so").write_bytes(b"")
    monkeypatch.setattr(qldpc, "_ROOT", str(tmp_path))
    monkeypatch.setattr(qldpc.hd, "_fast", None)
    with pytest.raises(SystemExit) as e:
        qldpc._accelerator_requirement(_args(1000))
    assert "gf2_fast.cpython-299-darwin.so, built for another Python" in str(e.value)
    assert "make fast" in str(e.value)


def test_no_build_at_all_says_not_built(tmp_path, monkeypatch):
    (tmp_path / "verify").mkdir()
    monkeypatch.setattr(qldpc, "_ROOT", str(tmp_path))
    monkeypatch.setattr(qldpc.hd, "_fast", None)
    with pytest.raises(SystemExit) as e:
        qldpc._accelerator_requirement(_args(1000))
    assert "is not built" in str(e.value)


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
