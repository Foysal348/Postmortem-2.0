"""
Unit tests for app/surgery/worker.py (R7.2-R7.4), with a fake pip: no subprocess, no
network. They check the exact pip command line and environment, that only validated
requirement lines reach pip, and how results, conflicts and timeouts are reported.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.models import ParsedRequirement
from app.surgery import worker
from app.surgery.worker import OK_LABEL, pip_arguments, requirement_lines, resolve, run_resolver
from app.validate import validate_manifest

DEMO = Path(__file__).resolve().parents[2] / "samples" / "legacy_flask_requests.txt"

# Real pip 26.3 output for the demo patient without the two sdist-only pins.
CONFLICT_STDERR = (
    "ERROR: Cannot install -r C:\\Temp\\postmortem-resolve-abc\\requirements.txt (line 5) and urllib3==1.24.1 "
    "because these package versions have conflicting dependencies.\n"
    "\n"
    "The conflict is caused by:\n"
    "    The user requested urllib3==1.24.1\n"
    "    requests 2.19.0 depends on urllib3<1.24 and >=1.21.1\n"
    "\n"
    "Additionally, some packages in these conflicts have no matching distributions available for your "
    "environment:\n"
    "    urllib3\n"
    "\n"
    "To fix this you could try to:\n"
    "1. loosen the range of package versions you've specified\n"
    "\n"
    "ERROR: ResolutionImpossible: for help visit https://pip.pypa.io/en/latest/topics/dependency-resolution/"
    "#dealing-with-dependency-conflicts\n"
)
NO_WHEEL_STDERR = (
    "ERROR: Could not find a version that satisfies the requirement MarkupSafe==1.0 (from versions: 2.1.3, 3.0.4)\n"
    "ERROR: No matching distribution found for MarkupSafe==1.0\n"
)


def reqs(text):
    return validate_manifest(text).requirements


class FakePip:
    def __init__(self, returncode=0, stderr="", report=None, raise_exc=None):
        self.returncode, self.stderr, self.report, self.raise_exc = returncode, stderr, report, raise_exc
        self.calls = []

    def __call__(self, args, env, cwd, timeout):
        req_file = args[args.index("-r") + 1]
        self.calls.append({"args": args, "env": env, "cwd": cwd, "timeout": timeout,
                           "requirements": Path(req_file).read_text(encoding="utf-8")})
        if self.raise_exc:
            raise self.raise_exc
        if self.report is not None:
            Path(args[args.index("--report") + 1]).write_text(json.dumps(self.report), encoding="utf-8")
        return subprocess.CompletedProcess(args, self.returncode, "", self.stderr)


REPORT = {
    "version": "1",
    "pip_version": "26.3",
    "install": [
        {"metadata": {"name": "requests", "version": "2.19.0"}, "requested": True},
        {"metadata": {"name": "urllib3", "version": "1.23"}, "requested": True},
        {"metadata": {"name": "MarkupSafe", "version": "3.0.4"}, "requested": False},
    ],
    "environment": {"sys_platform": "win32", "platform_system": "Windows", "platform_machine": "AMD64",
                    "python_full_version": "3.12.7"},
}


# --- the command line ------------------------------------------------------------


def test_pip_arguments_are_the_fixed_isolated_dry_run():
    args = pip_arguments("REQ", "REPORT", "TARGET")
    assert args[:3] == [sys.executable, "-m", "pip"]
    for flag in ("--isolated", "--no-input", "--dry-run", "--ignore-installed", "--only-binary=:all:"):
        assert flag in args
    pairs = {args[i]: args[i + 1] for i in range(len(args) - 1) if args[i].startswith("--") and "=" not in args[i]}
    assert pairs["--python-version"] == "3.12"
    assert pairs["--platform"] == "manylinux2014_x86_64"
    assert pairs["--implementation"] == "cp"
    assert pairs["--target"] == "TARGET"
    assert pairs["--index-url"] == "https://pypi.org/simple"
    assert pairs["--report"] == "REPORT"
    assert args[-2:] == ["-r", "REQ"]
    assert args.index("--isolated") < args.index("install") < args.index("--dry-run")


def test_environment_is_cleared(monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "do-not-leak")
    monkeypatch.setenv("PIP_INDEX_URL", "https://evil.example/simple")
    monkeypatch.setenv("PIP_CONFIG_FILE", "evil.conf")
    env = worker.clean_environment()
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert not any(k.startswith("PIP_") for k in env)
    assert set(env) <= set(worker.PASSTHROUGH_ENV) | {"PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "PYTHONIOENCODING"}


def test_only_reserialized_validated_lines_reach_pip():
    pip = FakePip(report=REPORT)
    text = "# comment\nFlask==0.12.2  # inline\n-r evil.txt\nrequests[security]==2.19.0 ; python_version>='3'\n"
    resolve(reqs(text), runner=pip)
    sent = pip.calls[0]["requirements"].splitlines()
    assert sent == ["flask==0.12.2", 'requests[security]==2.19.0; python_version >= "3"']
    assert pip.calls[0]["timeout"] == 60
    assert pip.calls[0]["cwd"] in pip.calls[0]["args"][pip.calls[0]["args"].index("--target") + 1]


@pytest.mark.parametrize("bad", [
    {"canonical_name": "x\n--index-url https://evil.example/simple"},
    {"canonical_name": "-e"},
    {"canonical_name": "x", "specifier": "==1.0 --hash=sha256:abc"},
    {"canonical_name": "x", "specifier": "==1.0\n-r other.txt"},
    {"canonical_name": "x", "marker": 'python_version >= "3" # sneaky'},
    {"canonical_name": "x", "specifier": "@ https://evil.example/x.whl"},
])
def test_hand_crafted_requirements_never_reach_pip(bad):
    fields = {"canonical_name": "x", "extras": [], "specifier": "==1.0", "marker": None, "pinned": True,
              "raw_line": "x", "line_number": 0, **bad}
    pip = FakePip(report=REPORT)
    result = resolve([ParsedRequirement(**fields)], runner=pip)
    assert not result.ok and pip.calls == []
    assert "refusing" in result.error
    with pytest.raises(worker.UnsafeRequirement):
        requirement_lines([ParsedRequirement(**fields)])


# --- outcomes -------------------------------------------------------------------


def test_success_reports_resolved_versions_and_the_honest_label():
    result = resolve(reqs("requests==2.19.0\nurllib3==1.23\n"), runner=FakePip(report=REPORT))
    assert result.ok and result.label == OK_LABEL == "Constraints satisfied - runtime not tested"
    assert result.resolved == {"markupsafe": "3.0.4", "requests": "2.19.0", "urllib3": "1.23"}
    assert result.environment["target_python_version"] == "3.12"
    assert result.environment["target_platform"] == "manylinux2014_x86_64"
    assert result.environment["marker_sys_platform"] == "win32"
    assert "markers" in result.environment["note"]
    assert result.raw_report_path and json.loads(Path(result.raw_report_path).read_text())["version"] == "1"


def test_conflict_returns_pips_own_message_with_the_line_not_the_temp_path():
    text = DEMO.read_text(encoding="utf-8").replace("MarkupSafe==1.0\n", "").replace("itsdangerous==0.24\n", "")
    result = resolve(reqs(text), runner=FakePip(returncode=1, stderr=CONFLICT_STDERR))
    assert not result.ok and result.resolved is None
    assert "Cannot install requests==2.19.0 and urllib3==1.24.1" in result.error
    assert "The user requested urllib3==1.24.1" in result.error
    assert "requests 2.19.0 depends on urllib3<1.24 and >=1.21.1" in result.error
    assert "ResolutionImpossible" in result.error
    assert "postmortem-resolve" not in result.error and "To fix this" not in result.error
    assert result.label != OK_LABEL


def test_missing_wheel_gets_a_hint_about_sdists():
    result = resolve(reqs("MarkupSafe==1.0\n"), runner=FakePip(returncode=1, stderr=NO_WHEEL_STDERR))
    assert "No matching distribution found for MarkupSafe==1.0" in result.error
    assert "Hint: no wheel of MarkupSafe==1.0" in result.error


def test_timeout_is_reported_and_not_remembered():
    pip = FakePip(raise_exc=subprocess.TimeoutExpired(cmd="pip", timeout=60))
    result = resolve(reqs("requests==2.19.0\n"), runner=pip)
    assert not result.ok and "ran past 60 s" in result.error


def test_start_failure_is_reported():
    result = resolve(reqs("requests==2.19.0\n"), runner=FakePip(raise_exc=FileNotFoundError("python")))
    assert not result.ok and "could not start" in result.error


def test_zero_exit_without_report_is_a_failure_not_a_success():
    result = resolve(reqs("requests==2.19.0\n"), runner=FakePip(returncode=0, stderr="something odd"))
    assert not result.ok


def test_empty_manifest_is_not_resolved():
    pip = FakePip(report=REPORT)
    result = resolve([], runner=pip)
    assert not result.ok and pip.calls == []


async def test_run_resolver_runs_in_a_thread_with_the_injected_runner():
    pip = FakePip(report=REPORT)
    result = await run_resolver(reqs("requests==2.19.0\n"), runner=pip)
    assert result.ok and len(pip.calls) == 1


# --- inconclusive outcomes (R7.6) -------------------------------------------------

# pip 26 output when the index cannot be reached: retries, then "no matching distribution".
NETWORK_STDERR = (
    "WARNING: Retrying (Retry(total=4, connect=None, read=None, redirect=None, status=None)) after connection "
    "broken by 'NewConnectionError('<pip._vendor.urllib3.connection.HTTPSConnection object>: Failed to "
    "establish a new connection: [Errno -3] Temporary failure in name resolution')': /simple/markupsafe/\n"
    "ERROR: Could not find a version that satisfies the requirement MarkupSafe==1.0 (from versions: none)\n"
    "ERROR: No matching distribution found for MarkupSafe==1.0\n"
)
INDEX_503_STDERR = (
    "ERROR: HTTP error 503 while getting https://pypi.org/simple/markupsafe/\n"
    "ERROR: No matching distribution found for MarkupSafe==1.0\n"
)


def test_timeout_is_inconclusive():
    result = resolve(reqs("requests==2.19.0\n"), runner=FakePip(raise_exc=subprocess.TimeoutExpired(cmd="pip", timeout=60)))
    assert not result.ok and result.inconclusive and result.label.startswith("Inconclusive")


def test_start_failure_is_inconclusive():
    result = resolve(reqs("requests==2.19.0\n"), runner=FakePip(raise_exc=FileNotFoundError("python")))
    assert not result.ok and result.inconclusive


@pytest.mark.parametrize("stderr", [NETWORK_STDERR, INDEX_503_STDERR])
def test_network_or_index_failure_is_inconclusive_without_the_sdist_hint(stderr):
    result = resolve(reqs("MarkupSafe==1.0\n"), runner=FakePip(returncode=1, stderr=stderr))
    assert not result.ok and result.inconclusive
    assert result.error.startswith("Inconclusive: pip could not reach the package index")
    assert "No matching distribution found for MarkupSafe==1.0" in result.error  # pip's own words are kept
    assert "Hint:" not in result.error


def test_a_real_conflict_and_a_missing_wheel_are_not_inconclusive():
    conflict = resolve(reqs("requests==2.19.0\nurllib3==1.24.1\n"), runner=FakePip(returncode=1, stderr=CONFLICT_STDERR))
    missing = resolve(reqs("MarkupSafe==1.0\n"), runner=FakePip(returncode=1, stderr=NO_WHEEL_STDERR))
    assert not conflict.inconclusive and not missing.inconclusive
    assert "Hint: no wheel of MarkupSafe==1.0" in missing.error


def test_retry_warnings_on_a_run_that_succeeded_do_not_count():
    result = resolve(reqs("requests==2.19.0\n"), runner=FakePip(report=REPORT, stderr=NETWORK_STDERR.split("\n")[0]))
    assert result.ok and not result.inconclusive


def test_conflict_message_adds_the_hint_only_with_evidence():
    assert "Hint:" in worker.conflict_message(NO_WHEEL_STDERR, "", [], "<tmp>")
    assert "Hint:" not in worker.conflict_message(NETWORK_STDERR, "", [], "<tmp>")


async def test_inconclusive_results_are_never_remembered(monkeypatch):
    pip = FakePip(returncode=1, stderr=NETWORK_STDERR)
    monkeypatch.setattr(worker, "_run_pip", pip)
    monkeypatch.setattr(worker, "_memo", {})
    first = await run_resolver(reqs("MarkupSafe==1.0\n"))
    second = await run_resolver(reqs("MarkupSafe==1.0\n"))
    assert first.inconclusive and second.inconclusive
    assert len(pip.calls) == 2  # the second call ran pip again


async def test_a_conflict_is_remembered(monkeypatch):
    pip = FakePip(returncode=1, stderr=CONFLICT_STDERR)
    monkeypatch.setattr(worker, "_run_pip", pip)
    monkeypatch.setattr(worker, "_memo", {})
    await run_resolver(reqs("requests==2.19.0\nurllib3==1.24.1\n"))
    await run_resolver(reqs("requests==2.19.0\nurllib3==1.24.1\n"))
    assert len(pip.calls) == 1
