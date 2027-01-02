"""No page is wider than a phone screen, measured in headless Chrome (issue #14056).

Only a browser knows how wide a page lays out. The test serves a built site,
loads every page in a frame 375 px wide and reads the width of its content. It
is skipped where Chrome is not installed, except on GitHub's runners, whose
image has it.
"""

import contextlib
import copy
import functools
import http.server
import importlib.util
import json
import os
import pathlib
import queue
import shutil
import subprocess
import threading

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PHONE = 375
HARNESS = """<body><script>
(async()=>{const widths={};for(const page of PAGES){const f=document.createElement('iframe');
f.style='width:WIDTHpx;height:800px;border:0';f.src='/'+page;
await new Promise(done=>{f.onload=done;document.body.append(f);});
const d=f.contentDocument;d.querySelectorAll('details').forEach(e=>e.open=true);
widths[page]=d.documentElement.scrollWidth;f.remove();}
await fetch('/result',{method:'POST',body:JSON.stringify(widths)});})();
</script>"""


# A harness that breaks says so at once, instead of running into the time limit.
REPORT_ERRORS = """<!doctype html><script>
for(const type of ['error','unhandledrejection'])addEventListener(type,e=>
  fetch('/result',{method:'POST',body:JSON.stringify({harness_error:String(e.message||e.reason)})}));
</script>"""


def chrome():
    names = ("google-chrome", "google-chrome-stable", "chromium", "chrome")
    found = next((path for name in names if (path := shutil.which(name))), None)
    if not found:
        if os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("Chrome is missing from the runner, so no page width was checked")
        pytest.skip("Chrome is not installed")
    return found


@contextlib.contextmanager
def served(folder, results):
    """Serve ``folder``; put the body of every POST to /result in the queue ``results``."""

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(204 if self.path == "/result" else 404)
            self.end_headers()
            if self.path == "/result":
                results.put(body.decode("utf-8"))

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=folder)) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()


def measure(browser, site, profile, harness, seconds=180):
    """Open ``harness`` as a page of ``site`` in headless Chrome; return the JSON it posts to /result.

    The page says when it is done. Chrome's --virtual-time-budget does not: on a busy
    machine the budget could run out while a page was still loading.
    """
    (site / "harness.html").write_text(REPORT_ERRORS + harness, encoding="utf-8")
    command = [browser, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run"]
    # No page may wait on another server: the analytics script is the one it asks for.
    command += ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", f"--user-data-dir={profile}"]
    results = queue.Queue()
    log = site.parent / "chrome.log"
    with served(site, results) as url, log.open("wb") as out:
        process = subprocess.Popen([*command, f"{url}/harness.html"], stdout=out, stderr=out)
        try:
            found = json.loads(results.get(timeout=seconds))
        except queue.Empty:
            tail = log.read_text(encoding="utf-8", errors="replace")[-500:]
            pytest.fail(f"Chrome gave no result in {seconds} s (exit code {process.poll()}): {tail}")
        finally:
            process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    assert "harness_error" not in found, found
    return found


def widths(browser, site, profile, screen=PHONE):
    """Return {page: width of its content}, every page of ``site`` in a frame ``screen`` px wide."""
    pages = sorted(p.relative_to(site).as_posix() for p in site.rglob("*.html"))
    found = measure(browser, site, profile, HARNESS.replace("PAGES", json.dumps(pages)).replace("WIDTH", str(screen)))
    assert sorted(found) == pages
    return found


def _fixture(name):
    return json.loads((ROOT / "verify" / "fixtures" / name).read_text(encoding="utf-8"))


def _site(tmp_path):
    """Build both boards, code pages, a note and a fieldnote, with the longest text people submit."""
    spec = importlib.util.spec_from_file_location("site_build_width", ROOT / "site" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    wide = copy.deepcopy(_fixture("72-6-6.json"))
    wide["provenance"].update(
        authors=["@someone-with-a-rather-long-handle", "@another-contributor-with-a-long-handle"],
        construction="A construction naming codes/72-6-6.json and an unbreakable word: " + "x" * 90,
    )
    for folder in ("codes", "notes", "fieldnotes"):
        (tmp_path / folder).mkdir()
    for slug, doc in {"72-6-6": _fixture("72-6-6.json"), "72-6-6-b": wide, "5-1-3": _fixture("5-1-3.json")}.items():
        (tmp_path / "codes" / f"{slug}.json").write_text(json.dumps(doc), encoding="utf-8")
    table = "| parameter | value |\n|---|---|\n| polynomial | `" + "x^3 + y + y^2 + " * 8 + "1` |\n"
    prose = f"\n\nA paragraph.\n\n{table}\n```text\n{'x' * 120}\n```\n"
    (tmp_path / "notes" / "72-6-6-b.md").write_text("# A note" + prose, encoding="utf-8")
    (tmp_path / "fieldnotes" / "2026-12-22-a-long-fieldnote.md").write_text("# A fieldnote" + prose, encoding="utf-8")
    build.ROOT = str(tmp_path)
    build.DOCS = str(tmp_path / "docs")
    build.CERTS = str(tmp_path / "certs")
    build.build()
    return tmp_path / "docs"


def test_no_page_is_wider_than_a_phone_screen(tmp_path):
    browser = chrome()
    docs = _site(tmp_path)
    (docs / "too-wide.html").write_text(
        "<!doctype html><body style='margin:0'><div style='width:400px'>x</div>", encoding="utf-8"
    )
    found = widths(browser, docs, tmp_path / "profile")
    assert found.pop("too-wide.html") == 400  # the measurement can fail
    assert {page: w for page, w in found.items() if w > PHONE} == {}
