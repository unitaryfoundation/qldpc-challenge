"""The advisory emlint job reports everything and blocks nothing (issue #17713).

emlint is not installed where the suite runs, so these tests drive the script
with a stand-in executable that replays emlint's documented exit codes and JSON.

    uv run pytest research/audits/test_emlint_advisory.py
"""

import json
import os
import re
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import emlint_advisory as ea  # noqa: E402

# The circuit's first line tells the stand-in what to do.
FAKE = f"""#!{sys.executable}
import json, os, sys, time
if "--version" in sys.argv:
    print("emlint 0.0-fake"); sys.exit(0)
mode, _, rest = open("circuit.stim").read().partition("\\n")
def res(name, severity, passed=False, status="verdict", message="m"):
    return dict(name=name, severity=severity, passed=passed, status=status, message=message)
if mode == "env":
    print(json.dumps(dict(error=" ".join(sorted(os.environ)) + " " + " ".join(sorted(os.listdir("."))))))
    sys.exit(3)
if mode == "crash":
    print("Traceback", file=sys.stderr); print("Boom: `x` ::error::y", file=sys.stderr); sys.exit(1)
if mode == "hang":
    time.sleep(60)
if sys.argv[1] == "verify-witness":
    ids = [int(i) for i in sys.argv[-1].split(",")]
    if mode == "unreadable":
        print(json.dumps(dict(status="invalid_input", error="cannot load model"))); sys.exit(3)
    if ids[0] == 99:
        print(json.dumps(dict(status="not_a_witness", reason="detector XOR is non-empty"))); sys.exit(1)
    print(json.dumps(dict(status="logical_fault", weight=len(ids)))); sys.exit(0)
if mode == "unreadable":
    print(json.dumps(dict(exit_code=3, error=rest))); sys.exit(3)
if mode == "correctability":
    print(json.dumps(dict(results=[res("correctability", "warning")]))); sys.exit(2)
if mode == "error":
    print(json.dumps(dict(results=[res("detectability", "error", message=rest)]))); sys.exit(1)
flags = dict(is_vacuous=mode.startswith("vacuous"), unknown_instructions=rest.split() if "partial" in mode else [])
rows = [res("a", "error", True), res("distance", "info", False, "skipped")]
if mode.endswith("error"):
    print(json.dumps(dict(results=[*rows, res("b", "error")], **flags))); sys.exit(1)
print(json.dumps(dict(results=rows, **flags)))
"""


def _entry(x=(2, [1, 2]), z=(2, [3, 4])):
    sides = {b: {"value": v, "confidence": "upper_bound", "witness": w} for b, (v, w) in (("X", x), ("Z", z))}
    return json.dumps({"circuit": {"d_circ": sides}})


@pytest.fixture
def run(tmp_path, capsys):
    """Commit `files` on top of an empty tree and return (records, summary, log) of a run on them."""
    fake = tmp_path / "emlint"
    fake.write_text(FAKE)
    fake.chmod(0o755)

    def go(files, links=(), before=None, **options):
        repo = tmp_path / "repo"
        repo.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

        def git(*args):
            cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args]
            subprocess.run(cmd, cwd=repo, env=env, check=True, capture_output=True)

        def commit(contents):
            for name, text in contents.items():
                (repo / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / name).write_text(text)
            git("add", ".")
            git("commit", "-qm", "c")

        git("init", "-q")
        commit({"seed": "x", **(before or {})})
        for name, target in dict(links).items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).symlink_to(target)
        commit(files)
        summary = tmp_path / "summary.md"
        argv = ["--emlint", str(fake), "--root", str(repo), "--summary", str(summary)]
        for key, value in options.items():
            argv += [f"--{key}", str(value)]
        assert ea.main(argv) == 0, "the job must stay green whatever emlint reports"
        return summary.read_text(), capsys.readouterr().out

    return go


def test_a_clean_entry_reports_two_checks_and_two_witnesses(run):
    summary, log = run(
        {"codes/a.json": _entry(), "circuits/a/memory_x.stim": "ok", "circuits/a/memory_z.stim": "ok"},
    )
    assert summary.count("| clean |") == 4
    assert "::warning" not in log and "###" not in summary


def test_correctability_is_expected_only_at_a_declared_d_circ_of_two_or_less(run):
    summary, log = run(
        {
            "codes/a.json": _entry(x=(2, [1, 2]), z=(3, [3, 4, 5])),
            "circuits/a/memory_x.stim": "correctability",
            "circuits/a/memory_z.stim": "correctability",
        }
    )
    assert "| check | `circuits/a/memory_x.stim` | expected |" in summary
    assert "| check | `circuits/a/memory_z.stim` | finding |" in summary
    assert "the entry declares d_circ = 3" in summary
    warnings = [line for line in log.splitlines() if line.startswith("::")]
    assert len(warnings) == 1 and "memory_z" in warnings[0], "an expected warning must not be annotated"


def test_a_changed_witness_is_checked_against_the_unchanged_circuit(run):
    circuits = {"circuits/a/memory_x.stim": "ok", "circuits/a/memory_z.stim": "ok"}
    summary, _ = run(
        {"codes/a.json": _entry(x=(2, [99, 5]), z=(3, [3, 4]))}, before={"codes/a.json": _entry(), **circuits}
    )
    assert "| check |" not in summary
    assert "not_a_witness: detector XOR is non-empty" in summary
    assert "declares d_circ = 3, emlint counts weight 2" in summary


@pytest.mark.parametrize("mode, text", [("crash", "exit 1 without a readable report"), ("hang", "stopped at the 1 s")])
def test_a_crash_or_timeout_leads_the_summary_and_is_not_a_finding(run, mode, text):
    summary, log = run({"circuits/a/memory_x.stim": mode}, timeout=1)
    assert "**emlint did not complete on 1 of 1 runs.**" in summary
    assert text in summary and "### Findings" not in summary
    assert "tool failure" in log


def test_a_witness_on_an_unreadable_circuit_says_why(run):
    summary, _ = run({"codes/a.json": _entry(), "circuits/a/memory_x.stim": "unreadable\nFOO"})
    assert "invalid_input: cannot load model" in summary
    assert "the circuit is not in the tree" in summary, "memory_z is claimed but not committed"


def test_a_run_past_the_budget_is_named_as_not_checked(run):
    summary, _ = run({"circuits/a/memory_x.stim": "ok"}, budget=0)
    assert (
        "**1 of 1 runs were skipped, or saw an empty or partial model.**" in summary and "budget was spent" in summary
    )


def test_an_empty_or_partial_model_is_not_clean(run):
    summary, log = run(
        {
            "circuits/a/memory_x.stim": "vacuous",
            "circuits/b/memory_x.stim": "partial\nFOO BAR",
            "circuits/c/memory_x.stim": "partial error\nFOO",
        }
    )
    assert "| clean |" not in summary and summary.count("| not run |") == 2
    assert "no error mechanisms" in summary and "'FOO', 'BAR'" in summary
    # a finding on the part emlint did read is still a finding, and the gap is listed beside it
    assert "| check | `circuits/c/memory_x.stim` | finding |" in summary
    assert log.count("not run%3A unknown_instructions") == 2 and log.count("not run%3A is_vacuous") == 1


def test_untrusted_text_cannot_issue_commands_or_markup(run):
    hostile = "x`](https://e.example) @all <img src=x>\n::error::pwned\n##[error]pwned\r::set-output name=a::b%0A"
    summary, log = run({"circuits/a/memory_x.stim": "error\n" + hostile, "circuits/b/m.stim": "unreadable\n" + hostile})
    for line in log.splitlines():
        assert "##[" not in line
        assert not line.lstrip().startswith("::") or line.startswith("::warning file=circuits/")
    bullets = [line for line in summary.splitlines() if "pwned" in line]
    assert len(bullets) == 2
    for line in bullets:
        outside = "".join(line.split("`")[::2])
        assert line.count("`") % 2 == 0
        assert not re.search(r"[<@\[]", outside), outside


def test_emlint_gets_no_inherited_environment_and_an_empty_directory(run, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    summary, _ = run({"circuits/a/memory_x.stim": "env"})
    assert "circuit.stim pyproject.toml" in summary and "GITHUB" not in summary


def test_symlinks_and_odd_paths_are_not_read(run):
    summary, _ = run({"circuits/a|b/memory_x.stim": "ok"}, links={"circuits/a/memory_x.stim": "/etc/hostname"})
    assert "not a regular file" in summary and "unexpected characters" in summary
    assert "| clean |" not in summary


@pytest.mark.parametrize(
    "doc",
    ["{", "[]", '{"circuit": 3}', '{"circuit": {"d_circ": {"X": {"value": 1, "witness": ["--x"]}}}}', "[" * 200000],
    ids=["truncated", "list", "scalar", "option-like", "deep"],
)
def test_a_malformed_entry_does_not_stop_the_circuit_check(run, doc):
    summary, _ = run({"codes/a.json": doc, "circuits/a/memory_x.stim": "ok"})
    assert "| check | `circuits/a/memory_x.stim` | clean |" in summary


def test_annotations_are_capped_with_the_rest_counted():
    row = {"what": "check", "path": "circuits/a/memory_x.stim", "rows": [(ea.FINDING, "c", "m")] * 30, "seconds": 0}
    out = ea.annotations([row])
    assert len(out) == 10 and "21 more" in out[-1]


def test_the_pins_are_exact_hashed_and_the_ones_uv_lock_holds():
    with open(os.path.join(_HERE, "emlint-requirements.txt"), encoding="utf-8") as fh:
        blocks = re.split(r"^(?=\w)", "".join(line for line in fh if not line.startswith("#")), flags=re.M)[1:]
    pins = {b.split("==")[0]: (b.split()[0].split("==")[1], re.findall(r"sha256:[0-9a-f]{64}", b)) for b in blocks}
    assert set(pins) == {"emlint", "numpy", "stim"} and all(hashes for _, hashes in pins.values())
    with open(os.path.join(_ROOT, "uv.lock"), encoding="utf-8") as fh:
        lock = fh.read()
    assert 'name = "emlint"' not in lock
    for name in ("numpy", "stim"):
        version, hashes = pins[name]
        assert f'name = "{name}"\nversion = "{version}"' in lock, f"{name} {version} is not the board's version"
        assert all(h in lock for h in hashes)


def test_the_workflow_is_read_only_and_cannot_turn_red():
    with open(os.path.join(_ROOT, ".github", "workflows", "emlint-advisory.yml"), encoding="utf-8") as fh:
        text = "\n".join(line for line in fh.read().splitlines() if not line.lstrip().startswith("#"))
    assert "\npermissions:\n  contents: read\n\non:\n  pull_request:\n" in text
    assert "secrets." not in text and "cache:" not in text and "persist-credentials: false" in text
    assert "    continue-on-error: true\n    steps:" in text
    assert re.findall(r"\$\{\{(.*?)\}\}", text) == [" github.event.pull_request.number "]
    job = int(re.search(r"^    timeout-minutes: (\d+)$", text, re.M).group(1))
    assert sum(int(m) for m in re.findall(r"^        timeout-minutes: (\d+)$", text, re.M)) < job
