"""
Kiro hook (.kiro/hooks/run-related-tests.json): run the tests related to a saved file.

Kiro passes the hook event as JSON on STDIN; it includes the saved file's path. This
script finds every app/**/*.py or tests/**/*.py path in that JSON (or takes paths as
arguments when run by hand) and runs:
- a saved test file: that file;
- a saved app module: tests named after it, plus every test that imports it directly
  or through other app modules (suggest.py -> app.main -> test_api.py);
- the whole suite if no related test is found.

Exit code 0 (stdout goes to the agent's context) when the tests pass; 1 with the
failures on stderr (sent to the agent as a hook error) when they fail.

Run by hand: python -m uv run python scripts/hooks/run_related_tests.py app/osv.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
SAVED = re.compile(r"(?:^|[\\/])((?:app|tests)[\\/][^\"'\s]*\.py)$")


def saved_paths(event: object) -> list[Path]:
    """Every app/ or tests/ .py path in the hook event, relative to the repo root."""
    found: list[Path] = []

    def walk(value: object) -> None:
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, str):
            m = SAVED.search(value.strip())
            if m:
                path = Path(m.group(1).replace("\\", "/"))
                if (ROOT / path).is_file() and path not in found:
                    found.append(path)

    walk(event)
    return found


def module_name(path: Path) -> str:
    return ".".join(path.with_suffix("").parts)


def imports(source: str, dotted: str) -> bool:
    """Whether Python source imports module `dotted` (import a.b, from a.b import, from a import b)."""
    parent, _, leaf = dotted.rpartition(".")
    pattern = rf"^\s*(?:import\s+{re.escape(dotted)}\b|from\s+{re.escape(dotted)}\s+import\b"
    if parent:
        pattern += rf"|from\s+{re.escape(parent)}\s+import\s+[^\n]*\b{re.escape(leaf)}\b"
    return re.search(pattern + ")", source, re.M) is not None


def sources(folder: str) -> dict[str, str]:
    out = {}
    for f in (ROOT / folder).rglob("*.py"):
        try:
            out[module_name(f.relative_to(ROOT))] = f.read_text(encoding="utf-8")
        except OSError:
            continue
    return out


def related_tests(path: Path) -> list[Path]:
    """Test files to run for one saved file (relative paths, sorted)."""
    if path.parts[0] == "tests":
        return [path] if path.name.startswith("test_") else []
    app = sources("app")
    affected = {module_name(path)}
    changed = True
    while changed:  # an app module that imports an affected module is affected too
        changed = False
        for mod, src in app.items():
            if mod not in affected and any(imports(src, a) for a in affected):
                affected.add(mod)
                changed = True
    out = set()
    for test in TESTS.rglob("test_*.py"):
        rel = test.relative_to(ROOT)
        if test.stem == f"test_{path.stem}" or test.stem.startswith(f"test_{path.stem}_"):
            out.add(rel)
            continue
        try:
            src = test.read_text(encoding="utf-8")
        except OSError:
            continue
        if any(imports(src, a) for a in affected):
            out.add(rel)
    return sorted(out)


def main(argv: list[str]) -> int:
    event: object = argv
    if not argv and not sys.stdin.isatty():
        raw = sys.stdin.read()
        try:
            event = json.loads(raw) if raw.strip() else []
        except ValueError:
            event = [raw]
    paths = saved_paths(event)
    tests = sorted({t for p in paths for t in related_tests(p)})
    target = [str(t) for t in tests]
    label = ", ".join(str(p) for p in paths) or "no app/ or tests/ file in the event"
    scope = f"{len(tests)} related test file(s)" if tests else "the whole suite"
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *target]
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-25:])
    report = f"Saved: {label}\nRan {scope}: {' '.join(target) or 'tests/'}\n{tail}\n"
    if done.returncode == 0:
        sys.stdout.write(report)
        return 0
    sys.stderr.write(report + "Some tests failed: explain the failure and propose a fix.\n")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))