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
  temp dir is deleted afterwards. The effective limit is one resolver run at a time:
  the app's resolver_slot (app/main.py) admits one /operations run and answers 429 to
  the next, and this module's semaphore (two slots) is only a backstop for other callers.
- Resource limits (R11.7): on Linux the child gets RLIMIT_AS (address space,
  CHILD_MEMORY_LIMIT_BYTES) and RLIMIT_CPU (CHILD_CPU_LIMIT_SECONDS) through
  resource.prlimit right after it starts. prlimit is used instead of preexec_fn because
  preexec_fn is not safe in a threaded process (pip runs from asyncio.to_thread), and
  pip starts in well under the time it would need to use a gigabyte. Where `resource`
  or `prlimit` is missing (Windows, macOS) no limit is set; the 60 s wall-clock timeout
  still applies everywhere.
- This is a separate process, not a sandbox: it can reach the network like the app.
  Strong isolation needs a container; see design.md.

Inconclusive (R7.6): a timeout, a resolver that could not start, a refused requirement,
a clean exit without a readable report, or a failed pip run whose output shows a network
or index error means nothing is known about the constraints. Such a result has
inconclusive=True, carries no sdist hint and is never remembered.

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
from typing import Any, Callable, Optional

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from app.models import ParsedRequirement, ResolutionResult

try:  # POSIX only; Windows has no `resource` module
    import resource as _resource
except ImportError:
    _resource = None

TIMEOUT_SECONDS = 60
# R11.7: limits on the pip child where the OS allows them (see child_limits).
CHILD_MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024  # RLIMIT_AS, 1 GiB of address space
CHILD_CPU_LIMIT_SECONDS = 60  # RLIMIT_CPU, a backstop behind the 60 s wall-clock timeout
INDEX_URL = "https://pypi.org/simple"
TARGET = {
    "python_version": "3.12",
    "platform": "manylinux2014_x86_64",
    "implementation": "cp",
}
TARGET_LABEL = "CPython 3.12, manylinux2014_x86_64 (binary wheels only)"
OK_LABEL = "Constraints satisfied - runtime not tested"
FAIL_LABEL = f"No installable set of wheels found for {TARGET_LABEL}"
INCONCLUSIVE_LABEL = f"Inconclusive: the resolver did not finish for {TARGET_LABEL}"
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

# Backstop only: app/main.py's resolver_slot already admits one run at a time.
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


def child_limits(module: Any) -> list[tuple[int, int]]:
    """
    (resource id, limit) pairs to set on the pip child (R11.7), built from constants.
    Empty when `module` (the `resource` module) is None or has no prlimit: Windows has
    no `resource`, and macOS has no prlimit; then no limit is set.
    """
    if module is None or not callable(getattr(module, "prlimit", None)):
        return []
    limits = []
    for name, value in (("RLIMIT_AS", CHILD_MEMORY_LIMIT_BYTES), ("RLIMIT_CPU", CHILD_CPU_LIMIT_SECONDS)):
        rid = getattr(module, name, None)
        if isinstance(rid, int):
            limits.append((rid, value))
    return limits


def limit_child(pid: int, module: Any) -> list[tuple[int, int]]:
    """
    Set child_limits on a running process with module.prlimit; return what was set.
    A limit never goes above the hard limit the process already has. Best effort: a
    child that already exited, or a refused call, is skipped.
    """
    applied = []
    infinity = getattr(module, "RLIM_INFINITY", -1)
    for rid, value in child_limits(module):
        try:
            _, hard = module.prlimit(pid, rid)
            if hard != infinity:
                value = min(value, hard)
            module.prlimit(pid, rid, (value, value))
        except (OSError, ValueError):
            continue
        applied.append((rid, value))
    return applied


def _run_pip(args: list[str], env: dict[str, str], cwd: str, timeout: int) -> subprocess.CompletedProcess:
    """subprocess.run, spelled out so the child's limits can be set right after it starts."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with subprocess.Popen(
        args, cwd=cwd, env=env, shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=flags,
    ) as proc:
        limit_child(proc.pid, _resource)
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        except BaseException:
            proc.kill()
            raise
        return subprocess.CompletedProcess(args, proc.poll(), stdout, stderr)


# --- outputs --------------------------------------------------------------------


_LINE_REF = re.compile(r"-r \S*?requirements\.txt \(line (\d+)\)")
_NO_MATCH = re.compile(r"No matching distribution found for (\S+)")
# pip output that means the index could not be reached or answered with a server
# error, so "no matching distribution" says nothing about the package (R7.6).
_NETWORK_FAILURE = re.compile(
    r"Could not fetch URL|Max retries exceeded|NewConnectionError|ConnectionError|ConnectTimeout"
    r"|ReadTimeout|Read timed out|Temporary failure in name resolution|Name or service not known"
    r"|getaddrinfo failed|SSLError"
    r"|HTTP error 5\d\d|\b5\d\d Server Error|status(?: code)?:? 5\d\d",
    re.IGNORECASE,
)
NETWORK_PREFIX = ("Inconclusive: pip could not reach the package index or it answered with a server "
                  "error, so the resolver did not finish. Try again later. pip says:")


def network_failure(stderr: str, stdout: str) -> bool:
    """True if pip's output shows a network or index failure."""
    return bool(_NETWORK_FAILURE.search((stdout or "") + "\n" + (stderr or "")))


def conflict_message(stderr: str, stdout: str, lines: list[str], tmp: str, hint: Optional[bool] = None) -> str:
    """
    The resolver's own explanation (R7.3): its ERROR lines plus the "conflict is caused
    by" block, with references to the temp requirement file replaced by the line itself
    and temp paths removed.

    The "no wheel" hint is added only when the evidence supports it: pip said "No
    matching distribution found" and its output shows no network or index failure
    (`hint=None` decides that here; True/False forces it).
    """
    if hint is None:
        hint = not network_failure(stderr, stdout)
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
    missing = sorted(set(_NO_MATCH.findall(text))) if hint else []
    for spec in missing:
        keep.append(
            f"Hint: no wheel of {spec} for {TARGET_LABEL} was found on the index: that version "
            "may have only an sdist, wheels for other Pythons or platforms, or not exist. Building "
            "from source is not allowed here. Remove the pin, or set a version that has a wheel "
            "(pip lists the candidates above)."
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


def _fail(error: str, report: Optional[dict] = None, inconclusive: bool = False) -> ResolutionResult:
    return ResolutionResult(ok=False, resolved=None, error=error, environment=_environment(report),
                            raw_report_path=None, label=INCONCLUSIVE_LABEL if inconclusive else FAIL_LABEL,
                            inconclusive=inconclusive)


# --- the resolver ------------------------------------------------------------------


def resolve(requirements: list[ParsedRequirement], timeout: int = TIMEOUT_SECONDS,
            runner: Optional[Runner] = None) -> ResolutionResult:
    """Blocking resolver run; never raises. Use run_resolver from async code."""
    try:
        lines = requirement_lines(requirements)
    except UnsafeRequirement as exc:
        # pip never ran, so nothing is known about the constraints.
        return _fail(str(exc), inconclusive=True)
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
            return _fail(f"The resolver ran past {timeout} s and was stopped. PyPI may be slow; try again.",
                         inconclusive=True)
        except OSError as exc:
            return _fail(f"The resolver could not start: {exc.__class__.__name__}", inconclusive=True)

        report = None
        if report_file.exists():
            try:
                report = json.loads(report_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                report = None

        if proc.returncode != 0 or not isinstance(report, dict):
            # Retry warnings on a run that still succeeded do not count: only a failed
            # run with network or index errors in its output is inconclusive.
            if network_failure(proc.stderr, proc.stdout):
                message = conflict_message(proc.stderr, proc.stdout, lines, tmp, hint=False)
                return _fail((NETWORK_PREFIX + "\n" + message)[:MAX_ERROR_CHARS], report, inconclusive=True)
            if proc.returncode == 0:
                # pip exited cleanly but wrote no readable report: no evidence either way.
                return _fail("The resolver finished without a readable report, so its outcome is unknown. "
                             "Try again.", inconclusive=True)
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
    so comparing candidate operations does not repeat identical pip runs. Inconclusive
    results (timeouts, start failures, network or index errors) are never remembered.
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
    if key is not None and runner is None and not result.inconclusive:
        with _memo_lock:
            _memo[key] = (time.monotonic(), result)
            while len(_memo) > MEMO_SIZE:
                _memo.pop(next(iter(_memo)))
    return result