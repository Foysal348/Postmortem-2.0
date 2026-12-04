"""
Surgical report export (task 15.1, R8.1): Markdown and JSON from one SurgeryReport.

Hand-made payloads mirror GET /api/patients/{id} and POST /operations; one test runs
the real app on the recorded sample fixtures (no network, fake resolver).
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone

import httpx
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.cache import Cache
from app.main import create_app
from app.models import SurgeryReport
from app.report import NO_SURGERY, OSV_DISCLAIMER, build_report, code, export_report, render_json, render_markdown
from tests.unit.test_api import make_handler
from tests.unit.test_operations_api import FakeResolver

T = "2026-11-23T10:00:00Z"
NOW = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)
OK_LABEL = "Constraints satisfied - runtime not tested"


def ev(source, url):
    return {"source": source, "url": url, "fetched_at": T}


def node(id, status, *, root=True, version=None, reason=None, evidence=None):
    return {"id": id, "canonical_name": id, "version": version, "is_root": root, "status": status,
            "unknown_reason": reason, "evidence": evidence}


def make_payload():
    return {
        "patient_id": "p1",
        "graph_kind": "declared",
        "graph_label": "Declared graph ... Not a resolver result and not proof that the app runs.",
        "target_environment": {"python_version": "3.12", "sys_platform": "linux"},
        "target_environment_label": "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)",
        "nodes": [
            node("requests", "conflict", version="2.19.0",
                 evidence=ev("pypi-json", "https://pypi.org/pypi/requests/2.19.0/json")),
            node("urllib3", "vulnerable", version="1.24.1",
                 evidence=ev("pypi-json", "https://pypi.org/pypi/urllib3/1.24.1/json")),
            node("markupsafe", "unknown", version="1.0", reason="No wheel for 1.0: dependencies unknown",
                 evidence=ev("unknown", "https://pypi.org/pypi/markupsafe/1.0/json")),
            node("chardet", "unknown", root=False, reason="Declared dependency: version not determined"),
        ],
        "edges": [{}, {}, {}],
        "conflicts": [{
            "requirer": "requests", "required": "urllib3", "specifier": "<1.24,>=1.21.1",
            "pinned_version": "1.24.1",
            "evidence": ev("wheel-metadata", "https://files.pythonhosted.org/packages/aa/requests-2.19.0-py2.py3-none-any.whl"),
        }],
        "unknowns": [
            {"id": "markupsafe", "reason": "No wheel for 1.0: dependencies unknown"},
            {"id": "chardet", "reason": "Declared dependency: version not determined"},
        ],
        "not_applicable": [{"id": "pywin32", "marker": 'sys_platform == "win32"', "line_number": 7,
                            "reason": 'Marker does not apply to the analysis target: sys_platform == "win32"'}],
        "vulnerabilities": {
            "urllib3": {
                "version": "1.24.1", "raw_count": 2, "dedup_count": 1, "label": "1 known OSV finding",
                "is_unknown": False, "unknown_reason": None,
                "evidence": ev("osv", "https://api.osv.dev/v1/querybatch"),
                "findings": [{
                    "ids": ["GHSA-mh33-7rrq-662w", "CVE-2019-11324", "PYSEC-2019-133"],
                    "severity_label": "HIGH", "severity_source": "database_specific.severity",
                    "advisories": [
                        {"id": "GHSA-mh33-7rrq-662w", "aliases": ["CVE-2019-11324"],
                         "url": "https://osv.dev/vulnerability/GHSA-mh33-7rrq-662w", "modified_at": T,
                         "severity_label": "HIGH", "severity_source": "database_specific.severity",
                         "evidence": ev("osv", "https://api.osv.dev/v1/vulns/GHSA-mh33-7rrq-662w")},
                        {"id": "PYSEC-2019-133", "aliases": ["CVE-2019-11324"],
                         "url": "https://osv.dev/vulnerability/PYSEC-2019-133", "modified_at": None,
                         "severity_label": "severity unknown", "severity_source": "none",
                         "evidence": ev("osv", "https://api.osv.dev/v1/vulns/PYSEC-2019-133")},
                    ],
                }],
            },
            "requests": {"version": "2.19.0", "raw_count": 0, "dedup_count": 0, "is_unknown": False,
                         "label": "No known OSV records found - no OSV record does not mean safe",
                         "unknown_reason": None, "evidence": ev("osv", "https://api.osv.dev/v1/querybatch"),
                         "findings": []},
            "markupsafe": {"version": "1.0", "raw_count": None, "dedup_count": None, "is_unknown": True,
                           "unknown_reason": "OSV unreachable: timeout", "label": "Vulnerability status unknown",
                           "evidence": ev("osv", "https://api.osv.dev/v1/querybatch"), "findings": []},
            "chardet": {"version": None, "raw_count": None, "dedup_count": None, "is_unknown": True,
                        "unknown_reason": "OSV not queried: no pinned version", "label": "unknown",
                        "evidence": None, "findings": []},
        },
        "errors": [{"line_number": 3, "message": "pip option not allowed: --index-url ht...", "reason": "pip_option"}],
        "summary": {"node_count": 4, "edge_count": 3, "conflict_count": 1, "unknown_count": 2,
                    "status_counts": {"healthy": 0, "conflict": 1, "vulnerable": 1, "unknown": 2}},
    }


UNIFIED = (
    "--- requirements.txt (uploaded)\n+++ requirements.txt (edited)\n"
    "@@ -9 +9 @@\n-urllib3==1.24.1\n+urllib3==1.23\n"
)


def make_surgery():
    return {
        "patient_id": "p1",
        "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}],
        "notes": ["urllib3 pinned to ==1.23"],
        "changed": True,
        "edited_manifest": "...",
        "diff": [],
        "unified_diff": UNIFIED,
        "resolution": {"ok": True, "resolved": {"requests": "2.19.0", "urllib3": "1.23"}, "error": None,
                       "environment": {"python_version": "3.12"}, "raw_report_path": "/tmp/secret/report.json",
                       "label": OK_LABEL},
        "verdict": "The patient survives",
        "honesty": OK_LABEL,
        "osv_before": {"urllib3": {"version": "1.24.1", "raw_count": 2, "dedup_count": 1, "is_unknown": False,
                                   "unknown_reason": None, "label": "1 known OSV finding"}},
        "osv_after": {"urllib3": {"version": "1.23", "raw_count": 0, "dedup_count": 0, "is_unknown": False,
                                  "unknown_reason": None, "label": "No known OSV records found"}},
        "force_remove": [],
        "timing": {"resolver_seconds": 3.2, "total_seconds": 3.9},
    }


def urls(obj):
    """Every string under a 'url' key, anywhere in a JSON-like structure."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "url" and isinstance(v, str):
                yield v
            else:
                yield from urls(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from urls(v)


def json_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from json_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from json_strings(v)


def assert_complete(payload, md, js):
    """R8.1: every conflict, finding id, unknown + reason and evidence URL in both outputs."""
    data = json.loads(js)
    strings = set(json_strings(data))
    for c in payload["conflicts"]:
        for value in (c["requirer"], c["required"], c["specifier"], c["pinned_version"], c["evidence"]["url"]):
            assert value in md
            assert value in strings
    for name, v in payload["vulnerabilities"].items():
        for f in v["findings"]:
            for i in f["ids"]:
                assert code(i) in md and f"https://osv.dev/vulnerability/{i}" in md
                assert i in strings
        if v["is_unknown"]:
            assert v["unknown_reason"] in md and v["unknown_reason"] in strings
    for u in payload["unknowns"]:
        assert code(u["id"]) in md and u["reason"] in md
        assert u["id"] in strings and u["reason"] in strings
    for url in set(urls(payload)):
        if url.startswith("https://"):
            assert f"<{url}>" in md
        assert url in strings


def test_every_conflict_finding_unknown_and_evidence_url_appears_in_both():
    payload = make_payload()
    md, js = export_report(payload, make_surgery(), NOW)
    assert_complete(payload, md, js)
    assert md.startswith("# Autopsy report: p1\n")
    assert OSV_DISCLAIMER in md and "Not a guarantee." in md
    assert "Not a resolver result and not proof that the app runs." in md
    assert "- Line 3: pip option not allowed: --index-url ht... (reason `pip_option`)" in md
    assert "Line 7: `pywin32`" in md
    assert "Generated at: 2026-11-24T12:00:00Z (UTC)" in md


def test_naive_generated_at_is_refused_not_guessed_as_utc():
    """R2.12: build_report no longer stamps UTC onto a naive time; it refuses it."""
    with pytest.raises(ValueError, match="timezone-aware"):
        build_report(make_payload(), None, NOW.replace(tzinfo=None))


def test_json_parses_and_matches_the_model():
    report = build_report(make_payload(), make_surgery(), NOW)
    js = render_json(report)
    assert SurgeryReport.model_validate_json(js) == report
    data = json.loads(js)
    # unpinned-ok is always listed (0 here), so the reader sees the Assumed status exists.
    assert data["summary"]["status_counts"] == {
        "healthy": 0, "unpinned-ok": 0, "conflict": 1, "vulnerable": 1, "unknown": 2,
    }
    assert data["summary"]["requirement_count"] == 4  # 3 root nodes + 1 line not installed on the target
    assert data["summary"]["refused_lines"][0]["line_number"] == 3
    assert data["osv_disclaimer"] == OSV_DISCLAIMER
    assert [u["id"] for u in data["unknowns"]] == ["markupsafe", "chardet"]
    assert data["unknowns"][0]["evidence"]["source"] == "unknown"


def test_without_surgery():
    md, js = export_report(make_payload(), None, NOW)
    assert NO_SURGERY in md
    assert json.loads(js)["surgery"] is None


def test_with_surgery_has_exact_diff_verdict_and_honesty_line():
    md, js = export_report(make_payload(), make_surgery(), NOW)
    assert "```diff\n" + UNIFIED + "```" in md
    assert "Verdict: **The patient survives**" in md
    assert OK_LABEL in md
    assert "the app runs" not in md.replace("not proof that the app runs", "")
    assert "`1.24.1`: 2 raw, 1 after dedup" in md and "`1.23`: 0 raw, 0 after dedup" in md
    data = json.loads(js)
    assert data["surgery"]["unified_diff"] == UNIFIED
    assert data["surgery"]["resolution"]["raw_report_path"] is None
    assert "/tmp/secret" not in md and "/tmp/secret" not in js


def test_failed_surgery_shows_error_and_no_after_set():
    surgery = make_surgery()
    surgery.update(
        operations=[], changed=False, unified_diff="", osv_after=None,
        verdict="The patient dies on the table",
        honesty="Constraints not satisfied for CPython 3.12 - runtime not tested",
        resolution={"ok": False, "resolved": None, "error": "ERROR: ResolutionImpossible\nline two",
                    "environment": {}, "label": "No installable set"},
    )
    md, _ = export_report(make_payload(), surgery, NOW)
    assert "No operations: the manifest as uploaded (baseline)." in md
    assert "No lines changed." in md
    assert "```\nERROR: ResolutionImpossible\nline two\n```" in md
    assert "No after set" in md


def test_markdown_escapes_pipes_backticks_html_and_non_https_links():
    payload = make_payload()
    c = payload["conflicts"][0]
    c["specifier"] = "<1.24|>=1`x"
    c["evidence"]["url"] = "http://insecure.example/x"
    payload["unknowns"][0]["reason"] = "bad `code` [link](javascript:x) <script>\nnext line"
    surgery = make_surgery()
    surgery["unified_diff"] = "-a\n+```\n+````\n"
    md, js = export_report(payload, surgery, NOW)

    row = next(line for line in md.splitlines() if line.startswith("| `requests` | `urllib3`"))
    assert "``<1.24\\|>=1`x``" in row
    assert row.replace("\\|", "").count("|") == 9  # 8 cells (with Assumed), no extra column
    assert "<http://insecure.example/x>" not in md and "`http://insecure.example/x`" in md
    assert "bad \\`code\\` \\[link\\](javascript:x) &lt;script> next line" in md
    assert "<script>" not in md
    assert "`````diff\n-a\n+```\n+````\n`````" in md
    # The JSON keeps the raw values.
    data = json.loads(js)
    assert data["conflicts"][0]["specifier"] == "<1.24|>=1`x"
    assert data["unknowns"][0]["reason"].endswith("<script>\nnext line")


SIMPLE_EV = ev("pypi-json", "https://pypi.org/simple/six/")


def make_assumed_payload():
    """make_payload plus an unpinned-ok organ (six), and urllib3 on an Assumed version."""
    payload = make_payload()
    payload["nodes"].append({
        **node("six", "unpinned-ok", root=False, version="1.17.0",
               evidence=ev("pypi-json", "https://pypi.org/pypi/six/1.17.0/json")),
        "pinned": False, "version_source": "assumed-latest", "assumed_spec": ">=1.10|x",
        "version_evidence": SIMPLE_EV,
    })
    urllib3 = next(n for n in payload["nodes"] if n["id"] == "urllib3")
    urllib3.update(version_source="assumed-latest", assumed_spec="", version_evidence=SIMPLE_EV)
    payload["conflicts"][0]["assumed"] = True
    payload["vulnerabilities"]["six"] = {
        "version": "1.17.0", "raw_count": 0, "dedup_count": 0, "is_unknown": False, "unknown_reason": None,
        "label": "No known OSV records found - no OSV record does not mean safe",
        "evidence": ev("osv", "https://api.osv.dev/v1/querybatch"), "findings": [],
    }
    payload["summary"]["status_counts"]["unpinned-ok"] = 1
    return payload


def _row_of(section, first_cell):
    return next(line for line in section.splitlines() if line.startswith(f"| {first_cell} |"))


def test_assumed_column_in_organs_conflicts_and_osv_tables():
    """R10.2: every table that names a version says whether it is Assumed."""
    md, js = export_report(make_assumed_payload(), None, NOW)
    organs = md[md.index("## Organs"):md.index("## Conflicts")]
    assert "| Package | Version | In manifest | Assumed | Status | Metadata evidence |" in organs
    six = _row_of(organs, "`six`")
    # The specifier is untrusted: a code span, with the table pipe escaped.
    assert "| yes (newest allowed by `>=1.10\\|x`); versions from `pypi-json` <https://pypi.org/simple/six/>" in six
    assert "| unpinned-ok |" in six
    assert "yes (newest allowed by any version)" in _row_of(organs, "`urllib3`")
    assert "| yes | no | conflict |" in _row_of(organs, "`requests`")

    conflicts = md[md.index("## Conflicts"):md.index("## Known OSV findings")]
    assert "| Version (pin or assumed) | Assumed |" in conflicts
    # R4.3: the cell names the assumed side (a record with only assumed=True means "required").
    assert ("| yes: the required package is at an assumed version (urllib3 1.24.1): "
            "pip may pick another urllib3 |") in conflicts

    osv = md[md.index("## Known OSV findings"):md.index("## Unknowns")]
    assert "| Package | Version | Assumed | Raw records |" in osv
    assert "| `six` | `1.17.0` | yes (newest allowed by `>=1.10\\|x`) |" in osv
    assert "| `requests` | `2.19.0` | no |" in osv
    assert "### `urllib3` `1.24.1` (assumed version, not pinned)" in osv

    data = json.loads(js)
    organ = next(o for o in data["organs"] if o["id"] == "six")
    assert organ["version_source"] == "assumed-latest" and organ["assumed_spec"] == ">=1.10|x"
    assert organ["version_evidence"]["url"] == "https://pypi.org/simple/six/"
    assert next(o for o in data["organs"] if o["id"] == "requests")["version_source"] is None
    assert data["conflicts"][0]["assumed"] is True
    assert {p["package"]: p["assumed"] for p in data["osv"]} == {
        "chardet": False, "markupsafe": False, "requests": False, "six": True, "urllib3": True,
    }
    assert data["summary"]["status_counts"]["unpinned-ok"] == 1


def test_summary_explains_assumed_and_unpinned_ok():
    md, js = export_report(make_assumed_payload(), None, NOW)
    summary = md[md.index("## Patient summary"):md.index("### Refused lines")]
    assert "| unpinned-ok | 1 | Assumed version (not pinned)" in summary
    assert "never healthy" in summary and "not pip's resolution" in summary
    assert "never healthy" in json.loads(js)["summary"]["assumed_definition"]


def test_pinned_rows_say_not_assumed():
    md, _ = export_report(make_payload(), None, NOW)
    conflicts = md[md.index("## Conflicts"):md.index("## Known OSV findings")]
    assert "| `1.24.1` | no |" in conflicts
    assert "yes (newest allowed" not in md


def test_code_span_handles_backtick_edges():
    assert code("a`b") == "``a`b``"
    assert code("`a") == "`` `a ``"
    assert code("") == "-" and code(None) == "-"


async def test_report_from_the_real_sample_patient():
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(make_handler()))
    app = create_app(cache=Cache(":memory:"), http_client=outbound, resolver=FakeResolver())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        pid = (await client.post("/api/patients/sample")).json()["patient_id"]
        payload = (await client.get(f"/api/patients/{pid}")).json()
        surgery = (await client.post(f"/api/patients/{pid}/operations",
                                     json={"operations": [{"kind": "set_pin", "package": "urllib3",
                                                           "new_spec": "==1.23"}]})).json()
    await outbound.aclose()

    assert payload["conflicts"] and payload["unknowns"]
    md, js = export_report(payload, surgery, NOW)
    assert_complete(payload, md, js)
    assert "-urllib3==1.24.1\n+urllib3==1.23" in md
    assert SurgeryReport.model_validate_json(js) == build_report(payload, surgery, NOW)


# --- property: completeness holds for arbitrary findings and unknowns (R8.1) ---------

ids_st = st.from_regex(r"\A(GHSA|PYSEC|CVE)-[0-9a-z]{1,8}(-[0-9a-z]{1,6})?\Z")
names_st = st.from_regex(r"\A[a-z0-9]([a-z0-9-]{0,10}[a-z0-9])?\Z")
reason_st = st.text(max_size=40)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    findings=st.lists(st.lists(ids_st, min_size=1, max_size=3, unique=True), max_size=4),
    unknowns=st.dictionaries(names_st, reason_st, max_size=5),
)
def test_property_every_finding_id_and_unknown_appears_in_both(findings, unknowns):
    """**Validates: Requirements 8.1**"""
    payload = copy.deepcopy(make_payload())
    urllib3 = payload["vulnerabilities"]["urllib3"]
    urllib3["findings"] = [
        {"ids": ids, "severity_label": "LOW", "severity_source": "cvss", "advisories": []} for ids in findings
    ]
    payload["unknowns"] = [{"id": n, "reason": r} for n, r in unknowns.items()]
    report = build_report(payload, None, NOW)
    md, js = render_markdown(report), render_json(report)
    strings = set(json_strings(json.loads(js)))
    for ids in findings:
        for i in ids:
            assert code(i) in md and i in strings
    for n, r in unknowns.items():
        assert code(n) in md and n in strings and r in strings
    assert SurgeryReport.model_validate_json(js) == report


GLIBC_LINE = "On newer Linux (glibc 2.28+), pip may pick a newer release with different findings."
TARGET_LABEL = "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)"


def test_report_states_the_explicit_target_and_the_newer_glibc_caveat():
    payload = make_assumed_payload()
    del payload["target_environment_label"]  # the default label is the explicit one too
    md, js = export_report(payload, None, NOW)
    data = json.loads(js)
    assert f"- Target environment: {TARGET_LABEL}" in md
    assert data["summary"]["target_environment_label"] == TARGET_LABEL
    summary = md[md.index("## Patient summary"):md.index("### Refused lines")]
    assert GLIBC_LINE in summary
    assert GLIBC_LINE in data["summary"]["assumed_definition"]
