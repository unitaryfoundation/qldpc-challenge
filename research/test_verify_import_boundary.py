"""The trusted verifier imports nothing from research/ or cli/ (issue #9015).

``verify/`` is the hash-pinned trust anchor: CI runs it from the base branch to
judge a pull request's data, and AGENTS.md treats any change to it as Tier 1.
``research/`` and ``cli/`` are Tier 0, changed freely and reviewed as tooling.
If a verifier module imported a kit or CLI module, a Tier 0 pull request could
change what the gate computes without touching a pinned file. This test reads
every non-test module under ``verify/`` and refuses two ways that could happen:
a top-level import of a module that exists only under ``research/`` or
``cli/``, and a ``sys.path`` edit or ``spec_from_file_location`` whose path
names either tree. A module that also exists under ``verify/`` or ``decode/``
(the trusted decoder pin) is the trusted one and is allowed; so is
``site/build.py``, which is pinned as critical in its own right. Mentions of
research/ paths as data (the prose checker's forbidden prefixes, the scope
check's size guard) are strings, not imports, and are not read here.

The test lives under research/ so that adding it is a Tier 0 change, as the
issue asks; moving it under verify/ with the pinned closure is the Tier 1 step.
"""

import ast
import glob
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNTRUSTED = ("research", "cli")


def _module_names(top):
    names = set()
    for path in glob.glob(os.path.join(ROOT, top, "**", "*.py"), recursive=True):
        if os.sep + "candidates" + os.sep in path:
            continue
        names.add(os.path.splitext(os.path.basename(path))[0])
    for path in glob.glob(os.path.join(ROOT, top, "**", "__init__.py"), recursive=True):
        names.add(os.path.basename(os.path.dirname(path)))
    return names


def _trusted_modules():
    out = []
    for path in sorted(glob.glob(os.path.join(ROOT, "verify", "*.py"))):
        name = os.path.basename(path)
        if name.startswith("test_") or name == "conftest.py":
            continue
        out.append(path)
    return out


def _names_untrusted_tree(node):
    """Return True when a call's arguments carry a string constant naming research/ or cli/ as a path part."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            parts = sub.value.replace("\\", "/").strip("/").split("/")
            if parts and parts[0] in UNTRUSTED:
                return True
    return False


def boundary_violations():
    trusted = _module_names("verify") | _module_names("decode") | {"build"}
    untrusted = (_module_names("research") | _module_names("cli")) - trusted
    found = []
    for path in _trusted_modules():
        rel = os.path.relpath(path, ROOT)
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in untrusted:
                        found.append(f"{rel}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".")[0]
                if top in untrusted:
                    found.append(f"{rel}:{node.lineno}: from {node.module} import ...")
            elif isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                target = ast.unparse(func)
                if (
                    target.startswith("sys.path.") and name in ("insert", "append")
                ) or name == "spec_from_file_location":
                    if _names_untrusted_tree(node):
                        found.append(f"{rel}:{node.lineno}: {target}(...) names research/ or cli/")
    return found


def test_the_trusted_verifier_imports_nothing_from_research_or_cli():
    found = boundary_violations()
    assert not found, (
        "verify/ must not import from research/ or cli/ (issue #9015); move the code into verify/ "
        "or call it from the untrusted side:\n" + "\n".join(found)
    )


def test_the_scan_sees_the_trusted_modules_and_would_catch_a_violation(tmp_path, monkeypatch):
    assert len(_trusted_modules()) > 20  # the scan is reading the verifier, not an empty glob
    fake = tmp_path / "repo"
    for d in ("verify", "decode", "research/kit", "cli"):
        (fake / d).mkdir(parents=True)
    (fake / "research" / "kit" / "submit.py").write_text("")
    (fake / "cli" / "qldpc.py").write_text("")
    (fake / "decode" / "distance.py").write_text("")
    (fake / "research" / "kit" / "distance.py").write_text("")  # same name as the trusted decoder
    (fake / "verify" / "bad.py").write_text(
        "import os, sys\n"
        "import submit\n"
        "from qldpc import main\n"
        "import distance  # decode/distance.py, the trusted one\n"
        "sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'research', 'kit'))\n"
        "sys.path.insert(0, os.path.join('research', 'kit'))\n"
    )
    (fake / "verify" / "test_ok.py").write_text("import submit\n")  # tests may import anything
    monkeypatch.setattr(__import__(__name__), "ROOT", str(fake))
    found = boundary_violations()
    assert any("import submit" in f for f in found)
    assert any("from qldpc import" in f for f in found)
    assert not any("import distance" in f for f in found)
    assert sum("sys.path.insert" in f for f in found) == 2  # both spellings of a path into research/kit
    assert not any("test_ok.py" in f for f in found)
