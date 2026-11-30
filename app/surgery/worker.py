"""
Isolated resolver: `pip install --dry-run --report` for a fixed target (R7.2-R7.4).

What it answers: can pip pick one set of binary wheels that satisfies every
constraint, for CPython 3.12 on manylinux2014_x86_64? A success means only
"Constraints satisfied - runtime not tested", never that the app runs.

Isolation (tech.md Security):
- The argument list is built here from constants. The requirement file is written
  from parsed, validated ParsedRequirement objects (name, extras, specifier, marker as
  re-serialized by `packaging`), never from uploaded text, and every line is checked
  again before use, so no pip option can reach pip.
- --only-binary=:all: (no sdist, so no setup.py or build hook runs), --dry-run (nothing
  installed), --ignore-installed, --target in a private temp dir, fixed
  --python-version 3.12 / --platform manylinux2014_x86_64 / --implementation cp, a fixed
  --index-url, --isolated (pip ignores environment variables and user config).
- shell=False, stdin closed, a cleared environment (only the variables Windows needs to
  start Python and open sockets, plus proxy settings), and a hard timeout (60 s). The
  temp dir is deleted afterwards. At most two resolver runs at a time.
- This is a separate process, not a sandbox: it can reach the network like the app.
  Strong isolation needs a container; see design.md.

pip evaluates environment markers for the machine running it, not for the target
(its report says which). The result's `environment` states both, so nobody mistakes
the marker environment for the target.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from app.models import ParsedRequirement, ResolutionResult

TIMEOUT_SECONDS = 60
INDEX_URL = "https://pypi.org/simple"
TARGET = {
    "python_version": "3.12",
    "platform": "manylinux2014_x86_64",
    "implementation": "cp",
}
TARGET_LABEL = "CPython 3.12, manylinux2014_x86_64 (binary wheels only)"
OK_LABEL = "Constraints satisfied - runtime not tested"
FAIL_LABEL = f"No installable set of wheels found for {TARGET_LABEL}"
MAX_ERROR_CHARS = 3000
MAX_REPORTS_KEPT = 50
REPORTS_DIR = Path(tempfile.gettempdir()) / "postmortem-reports"
# pip's own HTTP/wheel-metadata cache, kept apart from the user's pip cache.
PIP_CACHE_DIR = Path(tempfile.gettempdir()) / "postmortem-pip-cache"
# Environment variables passed to pip. Windows needs SYSTEMROOT/WINDIR to start Python
# and open sockets, and TEMP/TMP for temp files; proxies are kept so pip can reach PyPI
# where the machine needs one. Nothing else is inherited.
PASSTHROUGH_ENV = ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY",
                   "https_proxy", "http_proxy", "no_proxy")

_slots = threading.BoundedSemaphore(2)

Runner = Callable[[list[str], dict[str, str], str, int], subprocess.CompletedProcess]


class UnsafeRequirement(ValueError):
    """A requirement that cannot be written for pip safely; it never reaches pip."""


# --- inputs ---------------------------------------------------------------------


def requirement_lines(requirements: list[ParsedRequirement]) -> list[str]:
    """Re-serialize validated requirements, one PEP 508 line each, checked again."""
    lines = []
    for r in requirements:
        name = canonicalize_name(r.canonical_name)
        extras = "[" + ",".join(sorted(canonicalize_name(e) for e in r.extras)) + "]" if r.extras else ""
        line = f"{name}{extras}{r.specifier or ''}" + (f"; {r.marker}" if r.marker else "")
        if any(c in line for c in "\r\n\x00#\\") or line.lstrip().startswith("-"):
            raise UnsafeRequirement(f"refusing to pass {name!r} to pip")
        try:
            parsed = Requirement(line)
        except InvalidRequirement:
            raise UnsafeRequirement(f"refusing to pass {name!r} to pip") from None
        if parsed.url is not None or canonicalize_name(parsed.name) != name:
            raise UnsafeRequirement(f"refusing to pass {name!r} to pip")
        lines.append(line)
    return lines


def pip_arguments(requirements_file: str, report_file: str, target_dir: str) -> list[str]:
    """The full pip command line. Only constants and paths this module created."""
    return [
        sys.executable, "-m", "pip",
        "--isolated", "--no-input", "--disable-pip-version-check", "--no-color",
        "install",
        "--dry-run",
        "--ignore-installed",
        "--only-binary=:all:",
        "--python-version", TARGET["python_version"],
        "--platform", TARGET["platform"],
        "--implementation", TARGET["implementation"],
        "--target", target_dir,
        "--index-url", INDEX_URL,
        "--cache-dir", str(PIP_CACHE_DIR),
        "--progress-bar", "off",
        "--report", report_file,
        "-r", requirements_file,
    ]


def clean_environment() -> dict[str, str]:
    env = {k: os.environ[k] for k in PASSTHROUGH_ENV if k in os.environ}
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _run_pip(args: list[str], env: dict[str, str], cwd: str, timeout: int) -> subprocess.CompletedProcess:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        args, cwd=cwd, env=env, shell=False, stdin=subprocess.DEVNULL, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=flags,
    )


# --- outputs --------------------------------------------------------------------


_LINE_REF = re.compile(r"-r \S*?requirements\.txt \(line (\d+)\)")
_NO_MATCH = re.compile(r"No matching distribution found for (\S+)")


def conflict_message(stderr: str, stdout: str, lines: list[str], tmp: str) -> str:
    """
    The resolver's own explanation (R7.3): its ERROR lines plus the "conflict is caused
    by" block, with references to the temp requirement file replaced by the line itself
    and temp paths removed.
    """
    text = (stdout or "") + "\n" + (stderr or "")

    def by_line(m: re.Match) -> str:
        i = int(m.group(1)) - 1
        return lines[i] if 0 <= i < len(lines) else "a requirement"

    text = _LINE_REF.sub(by_line, text).replace(tmp, "<temp>")
    keep: list[str] = []
    block = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("ERROR:"):
            keep.append(line)
            block = False
        elif line.strip().startswith("The conflict is caused by"):
            keep.append(line.strip())
            block = True
        elif block and raw.startswith((" ", "\t")) and line.strip():
            keep.append("    " + line.strip())
        elif block and not line.strip():
            block = False
    missing = sorted(set(_NO_MATCH.findall(text)))
    for spec in missing:
        keep.append(
            f"Hint: no wheel of {spec} exists for {TARGET_LABEL}; it is sdist-only or built for "
            "older Pythons. Building from source is not allowed here. Remove the pin, or set a "
            "version that has a wheel (pip lists the candidates above)."
        )
    message = "\n".join(keep) or (stderr or "").strip()[-MAX_ERROR_CHARS:] or "pip failed without a message"
    return message[:MAX_ERROR_CHARS]


def _environment(report: Optional[dict]) -> dict[str, str]:
    env = {f"target_{k}": v for k, v in TARGET.items()}
    env["target"] = TARGET_LABEL
    markers = (report or {}).get("environment") if isinstance(report, dict) else None
    if isinstance(markers, dict):
        for key in ("sys_platform", "platform_system", "platform_machine", "python_full_version"):
            if isinstance(markers.get(key), str):
                env[f"marker_{key}"] = markers[key]
        env["note"] = ("Wheels were chosen for the target; pip evaluated environment markers for the "
                       "machine running it (marker_* values).")
    return env


def _keep_report(report_file: Path) -> Optional[str]:
    """Copy the raw report out of the temp dir; keep only the newest few."""
    try:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        dest = REPORTS_DIR / f"report-{uuid.uuid4().hex}.json"
        shutil.copyfile(report_file, dest)
        old = sorted(REPORTS_DIR.glob("report-*.json"), key=lambda p: p.stat().st_mtime)
        for stale in old[:-MAX_REPORTS_KEPT]:
            stale.unlink(missing_ok=True)
        return str(dest)
    except OSError:
        return None


def _fail(error: str, report: Optional[dict] = None) -> ResolutionResult:
    return ResolutionResult(ok=False, resolved=None, error=error, environment=_environment(report),
                            raw_report_path=None, label=FAIL_LABEL)


# --- the resolver ------------------------------------------------------------------


def resolve(requirements: list[ParsedRequirement], timeout: int = TIMEOUT_SECONDS,
            runner: Optional[Runner] = None) -> ResolutionResult:
    """Blocking resolver run; never raises. Use run_resolver from async code."""
    try:
        lines = requirement_lines(requirements)
    except UnsafeRequirement as exc:
        return _fail(str(exc))
    if not lines:
        return _fail("There are no requirements to resolve")

    run = runner or _run_pip
    with _slots, tempfile.TemporaryDirectory(prefix="postmortem-resolve-") as tmp:
        req_file = Path(tmp, "requirements.txt")
        report_file = Path(tmp, "report.json")
        req_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        args = pip_arguments(str(req_file), str(report_file), str(Path(tmp, "target")))
        try:
            proc = run(args, clean_environment(), tmp, timeout)
        except subprocess.TimeoutExpired:
            return _fail(f"The resolver ran past {timeout} s and was stopped. PyPI may be slow; try again.")
        except OSError as exc:
            return _fail(f"The resolver could not start: {exc.__class__.__name__}")

        report = None
        if report_file.exists():
            try:
                report = json.loads(report_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                report = None

        if proc.returncode != 0 or not isinstance(report, dict):
            return _fail(conflict_message(proc.stderr, proc.stdout, lines, tmp), report)

        resolved: dict[str, str] = {}
        for item in report.get("install") or []:
            meta = item.get("metadata") if isinstance(item, dict) else None
            if isinstance(meta, dict) and isinstance(meta.get("name"), str) and isinstance(meta.get("version"), str):
                resolved[canonicalize_name(meta["name"])] = meta["version"]
        return ResolutionResult(ok=True, resolved=dict(sorted(resolved.items())), error=None,
                                environment=_environment(report), raw_report_path=_keep_report(report_file),
                                label=OK_LABEL)


_memo: dict[tuple[str, ...], tuple[float, ResolutionResult]] = {}
_memo_lock = threading.Lock()
MEMO_SECONDS = 3600
MEMO_SIZE = 64


async def run_resolver(requirements: list[ParsedRequirement], timeout: int = TIMEOUT_SECONDS,
                       runner: Optional[Runner] = None) -> ResolutionResult:
    """
    Run the resolver in a worker thread (any event loop works). Successful and conflict
    outcomes for the same requirement lines are remembered for an hour in this process,
    so comparing candidate operations does not repeat identical pip runs. Timeouts and
    start failures are not remembered.
    """
    import asyncio

    try:
        key = tuple(requirement_lines(requirements))
    except UnsafeRequirement:
        key = None
    if key is not None and runner is None:
        with _memo_lock:
            hit = _memo.get(key)
            if hit and time.monotonic() - hit[0] < MEMO_SECONDS:
                return hit[1]
    result = await asyncio.to_thread(resolve, requirements, timeout, runner)
    transient = (result.error or "").startswith(("The resolver ran past", "The resolver could not start"))
    if key is not None and runner is None and not transient:
        with _memo_lock:
            _memo[key] = (time.monotonic(), result)
            while len(_memo) > MEMO_SIZE:
                _memo.pop(next(iter(_memo)))
    return result