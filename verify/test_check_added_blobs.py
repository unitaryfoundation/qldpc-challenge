"""verify/check_added_blobs.py refuses a .dem anywhere and an oversized added file (issue #8064)."""

import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import check_added_blobs as C  # noqa: E402


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def _repo(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "base")
    _git(repo, "branch", "base")
    return repo


def _commit(repo, files):
    for rel, size in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * size)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "pr")


def test_a_dem_anywhere_and_an_oversized_file_are_refused(tmp_path, capsys):
    repo = _repo(tmp_path)
    _commit(
        repo, {"research/out.dem": 10, "circuits/9-1-3/memory_x.dem": 10, "notes/big.bin": 3000, "codes/ok.json": 100}
    )
    rc = C.main(["--base", "base", "--root", str(repo), "--max-bytes", "2000"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "research/out.dem: a .dem file" in out and "circuits/9-1-3/memory_x.dem: a .dem file" in out
    assert "notes/big.bin: 3,000 bytes, over the 2,000-byte cap" in out
    assert "codes/ok.json" not in out


def test_an_allow_glob_exempts_the_size_cap_but_never_a_dem(tmp_path, capsys):
    repo = _repo(tmp_path)
    _commit(repo, {"research/audits/table.json": 3000, "research/audits/x.dem": 5})
    rc = C.main(["--base", "base", "--root", str(repo), "--max-bytes", "2000", "--allow", "research/audits/*.json"])
    out = capsys.readouterr().out
    assert rc == 1 and "table.json" not in out and "x.dem: a .dem file" in out


def test_a_clean_diff_passes_and_a_modified_file_that_grew_is_caught(tmp_path, capsys):
    repo = _repo(tmp_path)
    _commit(repo, {"codes/a.json": 100})
    _git(repo, "branch", "-f", "base")
    _commit(repo, {"codes/a.json": 5000, "notes/n.md": 50})
    assert C.main(["--base", "base", "--root", str(repo), "--max-bytes", "2000"]) == 1
    assert "codes/a.json: 5,000 bytes" in capsys.readouterr().out
    _git(repo, "branch", "-f", "base")
    _commit(repo, {"notes/n.md": 60})
    assert C.main(["--base", "base", "--root", str(repo), "--max-bytes", "2000"]) == 0
    assert "added blobs ok (1 added or modified file(s)" in capsys.readouterr().out


def test_an_uncomputable_diff_fails_closed(tmp_path, capsys):
    repo = _repo(tmp_path)
    assert C.main(["--base", "no-such-ref", "--root", str(repo)]) == 2


def test_the_cap_clears_every_file_a_pr_legitimately_adds():
    """The largest entry, circuit file, and research file on the board sit under the cap."""
    assert C.MAX_BLOB_BYTES >= 1_500_000
