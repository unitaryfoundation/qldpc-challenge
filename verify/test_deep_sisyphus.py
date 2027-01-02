"""The deep Sisyphus stage for large distance claims (verify/deep_sisyphus.py).

What is pinned here:

  * the stage takes a claim of DEEP_MIN_D or more on DEEP_MIN_N qubits or
    more, and DEEP_MIN_N is stage 1c's own bound;
  * a proposal counts only after the pinned python stack confirms it; a
    confirmed hit lowers the bound and the search goes on below it, on both
    sides, so the record holds the lightest confirmed logical;
  * a job that cannot search fails closed, and a refutation names the
    witness and the `./qldpc revise` line that files it;
  * the summary takes the lightest over every job, and fails on a missing
    job report, a refutation or a failed search;
  * seeds come from the entry's bytes and the job, so a re-run draws the
    same searches;
  * a diff that only lowers the claim, or leaves it alone, is not searched;
  * the weekly sweep's slices partition the records, and its report is read
    by refute_board.py's summary and by the tracking issue;
  * verify/ci_deep_needed.py starts the stage for a claim it searches and for
    anything it cannot read, and the workflows run the jobs the constants name.

The fixtures are the synthetic toric and mixed codes of
test_sisyphus_code_gate.py.
"""

import json
import os
import re
import subprocess
import sys

import deep_sisyphus as D
import gate_changed as gc
import pytest
import refute_board as RB
import refute_tracking_issue as RTI
from test_sisyphus_code_gate import L, N, _doc, _mixed_doc, _toric, _write

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Clock:
    """A clock that moves only when the stand-in proposer spends time."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _proposer(clock, answers, calls):
    """Return a stand-in for _sisyphus_propose: answers[side] is a list of (weight, support) or None, one per call."""

    def propose(path, below, seconds, seed, code_side=None):
        calls.append((code_side, below, round(seconds, 3), seed))
        queue = answers.get(code_side, [])
        got = queue.pop(0) if queue else None
        clock.t += 10.0 if got else seconds
        w, wit = got if got else (None, None)
        return {"lightest": w, "witness": wit, "steps": 7, "search_seconds": 1.0, "version": "stand-in"}

    return propose


def test_bounds():
    assert D.DEEP_MIN_N == gc.SISYPHUS_CODE_MIN_N
    doc = {"n": D.DEEP_MIN_N, "distance": {"d": D.DEEP_MIN_D}}
    assert D.applies(doc)
    assert not D.applies(dict(doc, n=D.DEEP_MIN_N - 1))
    assert not D.applies(dict(doc, distance={"d": D.DEEP_MIN_D - 1}))
    assert not D.applies(dict(doc, distance={"d": True}))
    assert not D.applies({"n": 500})
    # a stabilizer (non-CSS) claim only when the stage is turned on for them
    stab = dict(doc, code_type="stabilizer")
    assert D.applies(stab) is D.DEEP_STABILIZER and D.applies(dict(doc, code_type="CSS"))


def test_a_stabilizer_claim_is_searched_once_turned_on(monkeypatch):
    stab = {"n": D.DEEP_MIN_N, "code_type": "stabilizer", "distance": {"d": D.DEEP_MIN_D}}
    monkeypatch.setattr(D, "DEEP_STABILIZER", True)
    assert D.applies(stab)
    monkeypatch.setattr(D, "DEEP_STABILIZER", False)
    assert not D.applies(stab)


def test_a_hit_lowers_the_bound_and_the_search_goes_on_on_both_sides():
    doc = _doc(12)
    _HX, _HZ, lg = _toric()
    clock, calls = _Clock(), []
    answers = {"X": [(L + 2, lg["X+"]), (L, lg["X"])], "Z": [(L, lg["Z"])]}
    rec = D.deep_refute(doc, "doc.json", 5, css_seconds=60, propose=_proposer(clock, answers, calls), clock=clock)
    assert rec["lightest"] == L and rec["side"] == "X" and rec["witness"] == lg["X"]
    assert [h["weight"] for h in rec["hits"]] == [L + 2, L] and rec["hits"][0]["seconds"] == 10.0
    # X: below the claim, then below each hit on a new seed; Z starts below the lightest
    assert [(s, b) for s, b, _, _ in calls] == [("X", 12), ("X", L + 2), ("X", L), ("Z", L)]
    assert [c[3] for c in calls[:3]] == [5, 5 + D.ROUND_STRIDE, 5 + 2 * D.ROUND_STRIDE]
    assert calls[1][2] == 50.0 and calls[3][2] == 60.0
    assert rec["rejected"] == 0 and rec["rounds"] == 4 and rec["steps"] == 28


def test_a_proposal_counts_only_if_the_pinned_check_accepts_it():
    doc = _doc(12)
    _HX, _HZ, lg = _toric()
    clock, calls = _Clock(), []
    bad = {"X": [(L - 1, lg["X"])], "Z": [(L, lg["X"])]}  # wrong weight; an X logical offered as Z
    rec = D.deep_refute(doc, "doc.json", 0, css_seconds=60, propose=_proposer(clock, bad, calls), clock=clock)
    assert rec["lightest"] is None and rec["witness"] is None and rec["rejected"] == 2


def test_a_miss_records_the_lightest_word_seen():
    doc = _doc(L)
    _HX, _HZ, lg = _toric()
    clock, calls = _Clock(), []
    rec = D.deep_refute(
        doc, "doc.json", 0, css_seconds=60, propose=_proposer(clock, {"X": [(L, lg["X"])]}, calls), clock=clock
    )
    assert rec["lightest"] is None and rec["seen"] == L and rec["hits"] == []


def test_a_stabilizer_code_has_one_side_for_its_own_time():
    doc, word = _mixed_doc(10)
    clock, calls = _Clock(), []
    rec = D.deep_refute(
        doc, "doc.json", 1, pauli_seconds=90, propose=_proposer(clock, {"P": [(L, word)]}, calls), clock=clock
    )
    assert rec["lightest"] == L and rec["side"] == "P" and rec["witness"] == doc["distance"]["witness"]
    assert [(s, b, t) for s, b, t, _ in calls] == [("P", 10, 90.0), ("P", L, 80.0)]


def test_seeds_come_from_the_code_the_claim_and_the_job():
    a = {"n": 4, "code_type": "CSS", "checks": {"X": [[0, 1]], "Z": [[2, 3]]}, "distance": {"d": 2}}
    b = {**a, "distance": {"d": 3}}
    assert D.job_seed(a, 0) == D.job_seed(
        dict(a, provenance={"notes": "edited"}), 0
    )  # an edit elsewhere draws no new seeds
    assert len({D.job_seed(a, j) for j in range(D.DEEP_JOBS)} | {D.job_seed(b, 0)}) == D.DEEP_JOBS + 1
    c = dict(a, checks={"X": [[0, 2]], "Z": [[1, 3]]})
    assert D.job_seed(c, 0) != D.job_seed(a, 0)


def _rec(slug, lightest, side="X", wit=(1, 2)):
    return {
        "slug": slug,
        "claimed": 50,
        "seed": 9,
        "lightest": lightest,
        "side": side if lightest else None,
        "witness": list(wit) if lightest else None,
        "hits": [{"weight": lightest, "side": side, "seconds": 3.0}] if lightest else [],
        "seconds_per_side": 240.0,
        "seen": None if lightest else 55,
        "version": "0.2.1",
    }


def test_run_job_reports_the_witness_and_fails_closed(tmp_path):
    p = tmp_path / "600-10-50.json"
    p.write_text("{}")
    entries = [("codes/600-10-50.json", str(p), {}, "new")] * 2
    out = []
    answers = iter([_rec("x", 44), RuntimeError("no sisyphus")])

    def refute(doc, path, seed):
        got = next(answers)
        if isinstance(got, Exception):
            raise got
        return dict(got, seed=seed)

    rep = D.run_job(entries, 1, 4, out=out.append, refute=refute)
    assert rep["refuted"] == ["codes/600-10-50.json"] and rep["entries"][0]["diff_class"] == "new"
    assert rep["failed"] == [["codes/600-10-50.json", "RuntimeError: no sisyphus"]]
    assert "weight-44 logical < claimed distance 50" in out[0] and "./qldpc revise codes/600-10-50.json" in out[0]
    assert "--witness '[1,2]' --side X" in out[0] and out[1].startswith("FAIL")


def test_summarize_takes_the_lightest_over_the_jobs(tmp_path):
    def write(job, entries, failed=()):
        rep = {"job": job, "jobs": 4, "entries": entries, "refuted": [], "failed": list(failed)}
        (tmp_path / f"deep-sisyphus-{job}.json").write_text(json.dumps(rep))

    pattern = str(tmp_path / "deep-sisyphus-*.json")
    for j in range(4):
        write(j, [_rec("codes/a.json", None)])
    out = []
    assert D.summarize([pattern], expect=4, out=out.append) == 0 and "PASS" in out[-1]
    assert D.summarize([pattern], expect=5, out=lambda s: None) == 1
    write(1, [_rec("codes/a.json", 47)])
    write(2, [_rec("codes/a.json", 45, side="Z", wit=(3,))])
    out = []
    assert D.summarize([pattern], expect=4, out=out.append) == 1
    assert "weight-45 logical < claimed distance 50" in out[-1] and "--witness '[3]' --side Z" in out[-1]
    assert "YOUR_HANDLE" in out[-1] and "<you>" not in out[-1]
    write(1, [], failed=[["codes/a.json", "RuntimeError: x"]])
    write(2, [_rec("codes/a.json", None)])
    assert D.summarize([pattern], expect=4, out=lambda s: None) == 1


def test_the_diagnosis_bot_reads_the_stage_and_keeps_the_lightest(tmp_path):
    sys.path.insert(0, os.path.join(_ROOT, "cli"))
    import diagnose_pr_failure as bot

    p = tmp_path / "600-10-50.json"
    p.write_text("{}")
    entries = [("codes/600-10-50.json", str(p), {}, "new")]
    log = []
    for job, w in ((0, 47), (1, 44), (2, 46)):
        D.run_job(entries, job, 4, out=log.append, refute=lambda doc, path, seed, w=w: dict(_rec("x", w), seed=seed))
    found = bot.parse_gate_log("\n".join(log))
    assert [(f["category"], f["path"], f["details"]["found_d"]) for f in found] == [
        ("code_distance_refuted", "codes/600-10-50.json", 44)
    ]
    assert found[0]["details"]["witness"] and found[0]["details"]["claimed_d"] == 50
    rep = {
        "job": 1,
        "jobs": 4,
        "entries": [dict(_rec("codes/600-10-50.json", 44), steps=123)],
        "refuted": [],
        "failed": [],
    }
    (tmp_path / "deep-sisyphus-1.json").write_text(json.dumps(rep))
    out = []
    D.summarize([str(tmp_path / "deep-sisyphus-*.json")], out=out.append)
    summary = bot.parse_gate_log(out[-1])
    assert [(f["path"], f["details"]["found_d"]) for f in summary] == [("codes/600-10-50.json", 44)]


def test_the_log_says_what_was_spent_and_when_a_proposal_was_refused():
    rec = dict(_rec("x", None), steps=1234567, rejected=1)
    out = []
    p = "codes/600-10-50.json"
    D.run_job([(p, p, {}, "new")], 0, 4, out=out.append, refute=lambda doc, path, seed: dict(rec, seed=seed))
    assert "1,234,567 steps" in out[0] and "refused by the check" in out[0]


def test_only_a_raised_or_new_claim_is_searched(tmp_path, monkeypatch):
    doc = _doc(D.DEEP_MIN_D)
    path = _write(tmp_path, doc)
    monkeypatch.setattr(gc, "base_doc_for", lambda f, d, b, r: doc)
    out = []
    for cls, taken in [("new", True), ("full", True), ("stamp", True), ("tightening", False), ("layout-only", False)]:
        monkeypatch.setattr(gc, "classify_diff", lambda b, d, cls=cls: (cls, "test"))
        assert bool(D.selected([path], "origin/main", str(tmp_path), out=out.append)) == taken, cls
    low = _write(tmp_path, _doc(D.DEEP_MIN_D - 1))
    monkeypatch.setattr(gc, "classify_diff", lambda b, d: ("new", "test"))
    assert D.selected([low], "origin/main", str(tmp_path), out=out.append) == []


def test_real_search_refutes_a_synthetic_overclaim_and_reaches_the_lightest(tmp_path):
    pytest.importorskip("sisyphus_qec")
    doc = _doc(L + 4)
    rec = D.deep_refute(doc, _write(tmp_path, doc), seed=1, css_seconds=8)
    HX, HZ, _ = _toric()
    assert rec["lightest"] == L and gc._validated_logical(HX, HZ, N, L, rec["side"], rec["witness"])


# -- the weekly sweep ---------------------------------------------------------


def test_the_slices_partition_the_records():
    slugs = [f"{n}-10-{d}" for n in range(100, 160) for d in range(40, 50)]
    for s in slugs:
        assert sum(D.sweep_slice(s, w) for w in range(D.SWEEP_WEEKS)) == 1
    assert D.sweep_slice(slugs[0], 3) == D.sweep_slice(slugs[0], 3 + D.SWEEP_WEEKS)


def test_the_sweep_report_is_read_by_the_summary_and_the_tracking_issue(tmp_path):
    codes = tmp_path / "codes"
    codes.mkdir()
    paths = []
    for name in ("300-2-50", "200-2-45", "150-2-41"):
        p = codes / f"{name}.json"
        p.write_text(json.dumps({"n": 1}))
        paths.append(str(p))
    answers = {"300-2-50": dict(_rec("", 48, wit=range(48)), claimed=50), "200-2-45": dict(_rec("", None), claimed=45)}

    def refute(doc, path, seed):
        slug = os.path.splitext(os.path.basename(path))[0]
        if slug not in answers:
            raise RuntimeError("could not run")
        return answers[slug]

    rep = D.sweep(paths, 3, str(tmp_path), refute=refute, out=lambda s: None)
    assert rep["complete"] and rep["checked"] == 2
    assert rep["refuted"] == [["codes/300-2-50.json", 48, 50, list(range(48))]]
    assert rep["errored"] == [["codes/150-2-41.json", "RuntimeError: could not run"]]
    rep["shard"] = "0/1"
    (tmp_path / "refute-deep-0.json").write_text(json.dumps(rep))
    out = []
    assert RB.summarize([str(tmp_path / "refute-deep-*.json")], expect=1, out=out.append) == 1
    assert "REFUTED codes/300-2-50.json: weight-48" in out[-1]
    rows, clean, count = RTI.read_reports([str(tmp_path / "refute-deep-*.json")], 1, "2027-01-04")
    assert count == 1 and not clean and [r["slug"] for r in rows] == ["300-2-50"]
    # a budget stops it, and the rest are unreached
    ticks = iter(range(0, 10**6, 100))
    rep = D.sweep(
        paths, 3, str(tmp_path), max_seconds=150, refute=refute, clock=lambda: next(ticks), out=lambda s: None
    )
    assert rep["stopped_by"] == "budget" and not rep["complete"] and len(rep["unreached"]) == 2


# -- CI --------------------------------------------------------------------------


def _workflow(name):
    with open(os.path.join(_ROOT, ".github", "workflows", name), encoding="utf-8") as f:
        return f.read()


def test_the_pull_request_jobs_are_the_constants():
    text = _workflow("verify.yml")
    job = text.split("\n  deep-sisyphus:\n", 1)[1].split("\n  deep-sisyphus-summary:\n", 1)[0]
    assert re.findall(r"^        job: \[([\d, ]+)\]$", job, re.M) == [", ".join(map(str, range(D.DEEP_JOBS)))]
    assert re.findall(r"^      DEEP_JOBS: (\d+)$", text, re.M) == [str(D.DEEP_JOBS)] * 2
    # the trusted copy searches, without a uv cache
    assert "working-directory: trusted" in job and "enable-cache: false" in job and "enable-cache: true" not in job
    assert "needs.detect.outputs.deep_sisyphus == 'true'" in job


def test_the_weekly_parts_are_the_constant():
    text = _workflow("refute-weekly.yml")
    shards = re.findall(r"^  DEEP_SHARDS: (\d+)$", text, re.M)
    parts = re.findall(r"^        part: \[([\d, ]+)\]$", text, re.M)
    assert len(shards) == 1 and parts == [", ".join(map(str, range(int(shards[0]))))]
    assert '"reports/refute-deep-*.json" --expect ${{ env.DEEP_SHARDS }}' in text
    assert '--expect "$((SHARDS + DEEP_SHARDS))"' in text


def test_the_summary_and_the_decision_need_no_third_party_package():
    code = (
        "import sys; sys.path.insert(0, 'verify'); import deep_sisyphus, ci_deep_needed; "
        "bad = [m for m in ('numpy', 'gate_changed', 'sisyphus_qec') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    subprocess.run([sys.executable, "-I", "-c", code], cwd=_ROOT, check=True)


def _repo(tmp_path, files):
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
            cwd=repo,
            env=env,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    (repo / "seed").write_text("x")
    git("add", ".")
    git("commit", "-qm", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    git("add", ".")
    git("commit", "-qm", "change")
    return repo, env


@pytest.mark.parametrize(
    "files, expected",
    [
        ({"codes/600-2-40.json": json.dumps({"n": 600, "distance": {"d": 40}})}, "true"),
        ({"codes/600-2-39.json": json.dumps({"n": 600, "distance": {"d": 39}})}, "false"),
        ({"codes/99-2-60.json": json.dumps({"n": 99, "distance": {"d": 60}})}, "false"),
        (
            {"codes/600-2-60.json": json.dumps({"n": 600, "code_type": "stabilizer", "distance": {"d": 60}})},
            "true" if D.DEEP_STABILIZER else "false",
        ),
        ({"codes/600-2-40.json": "{not json"}, "true"),
        ({"notes/600-2-40.md": "a note"}, "false"),
        ({"verify/deep_sisyphus.py": "# edited"}, "true"),
    ],
)
def test_ci_deep_needed(tmp_path, files, expected):
    repo, env = _repo(tmp_path, files)
    script = os.path.join(_ROOT, "verify", "ci_deep_needed.py")
    out = subprocess.run(
        [sys.executable, script, "origin/main"], cwd=repo, env=env, capture_output=True, text=True, check=False
    )
    assert out.returncode == 0 and out.stdout.strip() == f"deep_sisyphus={expected}", out.stderr


def test_ci_deep_needed_fails_closed_on_a_diff_it_cannot_compute(tmp_path):
    repo, env = _repo(tmp_path, {"notes/x.md": "x"})
    script = os.path.join(_ROOT, "verify", "ci_deep_needed.py")
    out = subprocess.run(
        [sys.executable, script, "origin/nothing"], cwd=repo, env=env, capture_output=True, text=True, check=False
    )
    assert out.stdout.strip() == "deep_sisyphus=true"
