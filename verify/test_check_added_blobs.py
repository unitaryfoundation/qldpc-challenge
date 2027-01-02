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


def _caps(repo, *extra):
    return ["--base", "base", "--root", str(repo), "--codes-max-bytes", "5000", "--codes-growth-bytes", "1000", *extra]


def test_an_existing_codes_entry_may_not_grow_past_the_growth_cap(tmp_path, capsys):
    repo = _repo(tmp_path)
    _commit(repo, {"codes/a.json": 1000, "codes/b.json": 1000})
    _git(repo, "branch", "-f", "base")
    _commit(repo, {"codes/a.json": 2500, "codes/b.json": 1900})
    assert C.main(_caps(repo)) == 1
    out = capsys.readouterr().out
    assert "codes/a.json: grew by 1,500 bytes (1,000 to 2,500), over the 1,000-byte cap" in out
    assert "codes/b.json" not in out


def test_a_new_or_grown_codes_entry_is_held_to_the_entry_cap(tmp_path, capsys):
    repo = _repo(tmp_path)
    _commit(repo, {"codes/new.json": 6000, "notes/new.md": 6000})
    assert C.main(_caps(repo)) == 1
    out = capsys.readouterr().out
    assert "codes/new.json: 6,000 bytes, over the 5,000-byte cap for a codes/ entry" in out
    assert "notes/new.md" not in out


def test_shrinking_an_oversized_codes_entry_is_never_refused(tmp_path, capsys):
    """Cleaning up a bloated entry must stay possible: only growth is capped."""
    repo = _repo(tmp_path)
    _commit(repo, {"codes/fat.json": 9000})
    _git(repo, "branch", "-f", "base")
    _commit(repo, {"codes/fat.json": 8000})
    assert C.main(_caps(repo)) == 0


def test_an_allow_glob_exempts_the_codes_caps(tmp_path, capsys):
    repo = _repo(tmp_path)
    _commit(repo, {"codes/a.json": 1000})
    _git(repo, "branch", "-f", "base")
    _commit(repo, {"codes/a.json": 9000})
    assert C.main(_caps(repo, "--allow", "codes/a.json")) == 0


def test_the_codes_caps_stop_the_gate_backfills_and_clear_ordinary_growth():
    """Keep the codes/ caps between ordinary growth and the gate backfills.

    The December 2026 gate backfills grew entries by 285 KB to 4.2 MB; ordinary
    changes (distance witnesses, layouts) by at most 54 KB; the largest entry
    added before them was 0.3 MB.
    """
    assert 54_273 < C.MAX_CODES_GROWTH_BYTES < 285_186
    assert 294_801 < C.MAX_CODES_ENTRY_BYTES < 929_292


def test_a_rename_that_grows_an_entry_is_held_to_the_entry_cap(tmp_path, capsys):
    """Rename detection would report R and skip every cap; --no-renames makes it an add."""
    repo = _repo(tmp_path)
    (repo / "codes").mkdir()
    (repo / "codes" / "old.json").write_text("a\n" * 2000)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "x")
    _git(repo, "branch", "-f", "base")
    _git(repo, "mv", "codes/old.json", "codes/new.json")
    (repo / "codes" / "new.json").write_text("a\n" * 3000)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "mv")
    assert C.main(_caps(repo)) == 1
    assert "codes/new.json: 6,000 bytes, over the 5,000-byte cap" in capsys.readouterr().out


def test_the_entry_cap_scales_with_the_entry_n(tmp_path):
    small = tmp_path / "small.json"
    small.write_text('{"n": 100}')
    big = tmp_path / "big.json"
    big.write_text('{"n": 2000}')
    junk = tmp_path / "junk.json"
    junk.write_text("not json")
    assert C.entry_cap(str(small), 524_288) == 524_288
    assert C.entry_cap(str(big), 524_288) == 2000 * C.CODES_BYTES_PER_QUBIT
    assert C.entry_cap(str(junk), 524_288) == 524_288
    # the densest large entry without gate claims (682-182-50, 432 B/qubit) clears it
    assert 432 < C.CODES_BYTES_PER_QUBIT


def test_an_added_symlink_is_refused(tmp_path, capsys):
    repo = _repo(tmp_path)
    (repo / "notes").mkdir()
    (repo / "notes" / "real.md").write_text("ok\n")
    (repo / "notes" / "link.md").symlink_to("real.md")
    (repo / "notes" / "outside.md").symlink_to("/etc/passwd")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "links")
    assert C.main(["--base", "base", "--root", str(repo)]) == 1
    out = capsys.readouterr().out
    assert "notes/link.md: a symlink to 'real.md'; the repository takes regular files only" in out
    assert "notes/outside.md: a symlink to '/etc/passwd'; the repository takes regular files only" in out
    assert "notes/real.md" not in out


def test_an_added_gitlink_is_refused(tmp_path, capsys):
    repo = _repo(tmp_path)
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{'a' * 40},vendor/sub")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "gitlink")
    assert C.main(["--base", "base", "--root", str(repo)]) == 1
    assert "vendor/sub: a gitlink (submodule); the repository takes regular files only" in capsys.readouterr().out


def test_a_skill_mirror_symlink_is_allowed_but_another_target_is_not(tmp_path, capsys):
    repo = _repo(tmp_path)
    (repo / ".agents" / "skills" / "new-skill").mkdir(parents=True)
    (repo / ".agents" / "skills" / "new-skill" / "SKILL.md").write_text("# new\n")
    (repo / ".claude" / "skills").mkdir(parents=True)
    (repo / ".claude" / "skills" / "new-skill").symlink_to("../../.agents/skills/new-skill")
    (repo / ".claude" / "skills" / "elsewhere").symlink_to("/etc/passwd")
    (repo / ".claude" / "skills" / "wrong-link").symlink_to("../../.agents/skills/other")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "skills")
    assert C.main(["--base", "base", "--root", str(repo)]) == 1
    out = capsys.readouterr().out
    assert ".claude/skills/new-skill" not in out
    assert ".claude/skills/elsewhere: a symlink to '/etc/passwd'" in out
    assert ".claude/skills/wrong-link: a symlink to '../../.agents/skills/other'" in out
    assert ".agents/skills/new-skill/SKILL.md" not in out


def test_a_modified_regular_file_is_still_checked_when_the_mode_is_regular(tmp_path, capsys):
    repo = _repo(tmp_path)
    (repo / "qldpc").write_text("#!/bin/sh\n")
    (repo / "qldpc").chmod(0o755)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "exec")
    _git(repo, "branch", "-f", "base")
    (repo / "qldpc").write_text("#!/bin/sh\necho hi\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "exec2")
    assert C.main(["--base", "base", "--root", str(repo)]) == 0
    assert "added blobs ok (1 added or modified file(s)" in capsys.readouterr().out


def test_replacing_a_file_with_a_symlink_is_refused(tmp_path, capsys):
    """A regular file turned into a symlink is a type change (T), not a modification."""
    repo = _repo(tmp_path)
    (repo / "notes").mkdir()
    (repo / "notes" / "a.md").write_text("ok\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "a")
    _git(repo, "branch", "-f", "base")
    (repo / "notes" / "a.md").unlink()
    (repo / "notes" / "a.md").symlink_to("/etc/passwd")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "link")
    assert C.main(["--base", "base", "--root", str(repo)]) == 1
    assert "notes/a.md: a symlink to '/etc/passwd'" in capsys.readouterr().out
