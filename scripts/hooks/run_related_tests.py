"""
Kiro hooks: run the tests related to changed files.

Used by .kiro/hooks/run-related-tests.json (PostFileSave: the Kiro agent saved a file)
and .kiro/hooks/spec-task-tests.json (PostTaskExec: a spec task finished).

Where the paths come from:
- arguments: the paths given; run-related-tests.json passes the saved file as
  "{{filePath}}" (the documented template variable for file triggers), and by hand
  you pass them yourself;
- STDIN (hook event JSON), only when the arguments hold no app/ or tests/ path (none
  given, or a template the IDE left unfilled) and stdin is not a terminal: every
  app/**/*.py or tests/**/*.py path in the event;
- --changed: files changed since the last commit (`git diff --name-only HEAD`) plus
  untracked files under app/ and tests/ (`git ls-files --others --exclude-standard`).
  This is a superset of one task's changes when earlier work is still uncommitted.

What runs, per path (the union over all paths is run in one pytest call):
- a test file (tests/**/test_*.py): just that file;
- another file under tests/ (__init__.py, helpers): the tests in its directory;
- an app module: tests named after it (test_<stem>.py, test_<stem>_*.py), plus every
  test that imports it directly or through other app modules (suggest.py -> app.main
  -> test_api.py);
- an app module with no related test (faster fallback, instead of the whole suite):
  the unit tests that import any module of its package (app/surgery/new.py -> unit
  tests importing app.surgery.*); for a top-level app/ module, or when that finds
  nothing, the smoke test tests/unit/test_api.py (it imports app.main, so the app
  must still import and serve the demo patient).
- the whole suite only when there is no app/ or tests/ path at all (for --changed:
  nothing changed under app/ or tests/).

Exit code 0 (stdout goes to the agent's context) when the tests pass; 1 with the
failures on stderr (sent to the agent as a hook error) when they fail.

Run by hand:
  python -m uv run python scripts/hooks/run_related_tests.py app/osv.py
  python -m uv run python scripts/hooks/run_related_tests.py --changed
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
UNIT = TESTS / "unit"
SMOKE = Path("tests/unit/test_api.py")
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


def git_changed() -> list[str] | None:
    """Paths changed since HEAD plus untracked app/ and tests/ files; None if git fails."""
    out: list[str] = []
    for args in (
        ["diff", "--name-only", "HEAD", "--"],
        ["ls-files", "--others", "--exclude-standard", "--", "app", "tests"],
    ):
        try:
            done = subprocess.run(
                ["git", "-c", "core.quotepath=off", *args], cwd=ROOT, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if done.returncode != 0:
            return None
        out.extend(line.strip() for line in done.stdout.splitlines() if line.strip())
    return out


def module_name(path: Path) -> str:
    return ".".join(path.with_suffix("").parts)


def imports(source: str, dotted: str) -> bool:
    """Whether Python source imports module `dotted` (import a.b, from a.b import, from a import b)."""
    parent, _, leaf = dotted.rpartition(".")
    pattern = rf"^\s*(?:import\s+{re.escape(dotted)}\b|from\s+{re.escape(dotted)}\s+import\b"
    if parent:
        pattern += rf"|from\s+{re.escape(parent)}\s+import\s+[^\n]*\b{re.escape(leaf)}\b"
    return re.search(pattern + ")", source, re.M) is not None


def sources(folder: Path) -> dict[str, str]:
    out = {}
    for f in folder.rglob("*.py"):
        try:
            out[module_name(f.relative_to(ROOT))] = f.read_text(encoding="utf-8")
        except OSError:
            continue
    return out


def tests_importing(modules: set[str], folder: Path = TESTS) -> set[Path]:
    out = set()
    for test in folder.rglob("test_*.py"):
        try:
            src = test.read_text(encoding="utf-8")
        except OSError:
            continue
        if any(imports(src, m) for m in modules):
            out.add(test.relative_to(ROOT))
    return out


def related_tests(path: Path) -> list[Path]:
    """Test files that exercise one changed file (relative paths, sorted); may be empty."""
    if path.parts[0] == "tests":
        return [path] if path.name.startswith("test_") else []
    app = sources(ROOT / "app")
    affected = {module_name(path)}
    changed = True
    while changed:  # an app module that imports an affected module is affected too
        changed = False
        for mod, src in app.items():
            if mod not in affected and any(imports(src, a) for a in affected):
                affected.add(mod)
                changed = True
    out = tests_importing(affected)
    for test in TESTS.rglob("test_*.py"):
        if test.stem == f"test_{path.stem}" or test.stem.startswith(f"test_{path.stem}_"):
            out.add(test.relative_to(ROOT))
    return sorted(out)


def fallback_tests(path: Path) -> tuple[list[Path], str]:
    """The faster fallback for a file with no related test: its package, else the smoke test."""
    if path.parts[0] == "tests":
        return [path.parent], f"tests in {path.parent.as_posix()}/"
    package = path.parent
    if package != Path("app"):
        pkg = module_name(package)
        modules = {m for m in sources(ROOT / package) if m != module_name(path)} | {pkg}
        found = sorted(tests_importing(modules, UNIT))
        if found:
            return found, f"unit tests of {pkg}"
    if (ROOT / SMOKE).is_file():
        return [SMOKE], "smoke test"
    return [], "whole suite (no smoke test found)"


def plan(paths: list[Path]) -> tuple[list[Path], list[str]]:
    """Targets for pytest (empty = whole suite) and one line per path saying why."""
    targets: set[Path] = set()
    lines: list[str] = []
    for p in paths:
        tests = related_tests(p)
        if tests:
            why = "itself" if tests == [p] else f"{len(tests)} related test file(s)"
        else:
            tests, why = fallback_tests(p)
            why = f"no related test, fallback: {why}"
            if not tests:
                return [], lines + [f"{p.as_posix()} -> {why}"]
        targets.update(tests)
        lines.append(f"{p.as_posix()} -> {why}")
    # A directory target already covers the files inside it.
    dirs = {t for t in targets if (ROOT / t).is_dir()}
    kept = {t for t in targets if not any(d in t.parents for d in dirs)}
    return sorted(kept), lines


def main(argv: list[str]) -> int:
    mode = "Saved"
    event: object = argv
    if "--changed" in argv:
        mode = "Changed since HEAD"
        changed = git_changed()
        if changed is None:
            sys.stderr.write("git failed; running the whole suite.\n")
            changed = []
        event = changed + [a for a in argv if a != "--changed"]
    elif not saved_paths(argv) and not sys.stdin.isatty():
        raw = sys.stdin.read()
        try:
            event = json.loads(raw) if raw.strip() else []
        except ValueError:
            event = [raw]
    paths = saved_paths(event)
    targets, why = plan(paths) if paths else ([], [])
    target = [t.as_posix() for t in targets]
    label = ", ".join(p.as_posix() for p in paths) or "no app/ or tests/ file"
    scope = f"{len(target)} target(s)" if target else "the whole suite"
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *target]
    start = time.monotonic()
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    seconds = time.monotonic() - start
    tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-25:])
    reasons = "".join(f"  {line}\n" for line in why)
    report = (
        f"{mode}: {label}\n{reasons}"
        f"Ran {scope} in {seconds:.1f} s: {' '.join(target) or 'tests/'}\n{tail}\n"
    )
    if done.returncode == 0:
        sys.stdout.write(report)
        return 0
    sys.stderr.write(report + "Some tests failed: explain the failure and propose a fix.\n")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
