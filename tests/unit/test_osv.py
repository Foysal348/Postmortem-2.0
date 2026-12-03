"""Unit tests for app/osv.py (R5.1-R5.6, R2.8, R2.10).

Uses recorded-shape fixtures and httpx.MockTransport; no live network.
"""

import json
from datetime import datetime, timezone

import httpx
import pytest

from app.cache import Cache
from app.models import EvidenceSource
from app.osv import (
    NO_OSV_RECORDS_LABEL,
    SEVERITY_UNKNOWN,
    build_advisory,
    cvss3_base_score,
    dedup_advisories,
    derive_severity,
    query_vulnerabilities,
)

# --- Recorded-shape fixtures (trimmed from real OSV records) -----------------

GHSA_REQUESTS = {
    "id": "GHSA-x84v-xcm2-53pg",
    "modified": "2024-02-20T14:30:00.123456789Z",
    "aliases": ["CVE-2018-18074"],
    "summary": "Insufficiently Protected Credentials in Requests",
    "database_specific": {"severity": "HIGH", "github_reviewed": True},
    "severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N"}],
}
PYSEC_REQUESTS = {
    "id": "PYSEC-2018-28",
    "modified": "2021-06-10T06:51:00Z",
    "aliases": ["CVE-2018-18074", "GHSA-x84v-xcm2-53pg"],
    "summary": "Requests sends Authorization header on redirect",
}
GHSA_CVSS_ONLY = {
    "id": "GHSA-j8r2-6x86-q33q",
    "modified": "2023-05-26T00:00:00Z",
    "aliases": ["CVE-2023-32681"],
    "severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:H/PR:N/UI:R/S:C/C:H/I:N/A:N"}],
}
V4_ONLY = {
    "id": "PYSEC-2099-1",
    "modified": "2099-01-01T00:00:00Z",
    "severity": [{"type": "CVSS_V4", "score": "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N"}],
}

DETAILS = {r["id"]: r for r in (GHSA_REQUESTS, PYSEC_REQUESTS, GHSA_CVSS_ONLY, V4_ONLY)}


def _detail_handler(request):
    vid = request.url.path.rsplit("/", 1)[-1]
    if vid in DETAILS:
        return httpx.Response(200, json=DETAILS[vid])
    return httpx.Response(404, json={"code": 5, "message": "Bug not found."})


async def _run(handler, packages, cache=None):
    cache = cache or Cache(db_path=":memory:")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await query_vulnerabilities(packages, cache, client)


def _batch_handler(batch_fn, calls=None):
    """Route querybatch to batch_fn(queries) and vulns/{id} to recorded details."""

    def handler(request):
        if request.url.path == "/v1/querybatch":
            body = json.loads(request.content)
            if calls is not None:
                calls.append(body)
            return httpx.Response(200, json={"results": batch_fn(body["queries"])})
        return _detail_handler(request)

    return handler


# --- R5.1 batch query --------------------------------------------------------


async def test_batch_results_map_positionally_and_empty_result_is_not_safe():
    calls = []

    def batch(queries):
        return [{"vulns": [{"id": "GHSA-j8r2-6x86-q33q", "modified": "x"}]}, {}]

    result = await _run(_batch_handler(batch, calls), [("requests", "2.19.0"), ("six", "1.16.0")])

    assert calls[0]["queries"] == [
        {"package": {"name": "requests", "ecosystem": "PyPI"}, "version": "2.19.0"},
        {"package": {"name": "six", "ecosystem": "PyPI"}, "version": "1.16.0"},
    ]
    assert all("purl" not in q["package"] for q in calls[0]["queries"])

    req = result.per_package[("requests", "2.19.0")]
    assert [a.osv_id for a in req.advisories] == ["GHSA-j8r2-6x86-q33q"]
    assert req.advisories[0].evidence.source == EvidenceSource.OSV
    assert req.advisories[0].url == "https://osv.dev/vulnerability/GHSA-j8r2-6x86-q33q"

    six = result.per_package[("six", "1.16.0")]
    assert (six.raw_count, six.dedup_count, six.unknown_reason) == (0, 0, None)
    assert six.label == NO_OSV_RECORDS_LABEL
    assert six.label.lower() != "safe" and "does not mean safe" in six.label


async def test_pagination_re_requests_only_tokened_queries_and_merges():
    calls = []

    def batch(queries):
        if len(calls) == 1:
            return [
                {"vulns": [{"id": "GHSA-x84v-xcm2-53pg"}], "next_page_token": "tok1"},
                {"vulns": []},
            ]
        return [{"vulns": [{"id": "PYSEC-2018-28"}]}]

    result = await _run(_batch_handler(batch, calls), [("requests", "2.19.0"), ("six", "1.16.0")])

    assert len(calls) == 2
    assert calls[1]["queries"] == [
        {"package": {"name": "requests", "ecosystem": "PyPI"}, "version": "2.19.0", "page_token": "tok1"}
    ]
    req = result.per_package[("requests", "2.19.0")]
    assert [a.osv_id for a in req.advisories] == ["GHSA-x84v-xcm2-53pg", "PYSEC-2018-28"]


async def test_batches_are_chunked_at_1000_queries():
    calls = []
    packages = [(f"pkg{i}", "1.0") for i in range(2500)]

    result = await _run(_batch_handler(lambda qs: [{} for _ in qs], calls), packages)

    assert [len(c["queries"]) for c in calls] == [1000, 1000, 500]
    assert len(result.per_package) == 2500
    assert all(pv.raw_count == 0 and pv.unknown_reason is None for pv in result.per_package.values())


async def test_cached_results_skip_network():
    cache = Cache(db_path=":memory:")
    batch = lambda qs: [{"vulns": [{"id": "GHSA-j8r2-6x86-q33q"}]}]
    first = await _run(_batch_handler(batch), [("requests", "2.19.0")], cache)

    calls = []

    def no_network(request):
        calls.append(request)
        return httpx.Response(500)

    second = await _run(no_network, [("requests", "2.19.0")], cache)
    assert calls == []
    pv1 = first.per_package[("requests", "2.19.0")]
    pv2 = second.per_package[("requests", "2.19.0")]
    assert pv2.raw_count == pv1.raw_count == 1
    assert pv2.findings[0].severity_label == pv1.findings[0].severity_label == "MODERATE"


async def test_unversioned_package_is_not_queried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"results": []})

    result = await _run(handler, [("flask", "")])
    assert calls == []
    assert result.per_package[("flask", "")].unknown_reason is not None


# --- R5.2 alias dedup --------------------------------------------------------


async def test_ghsa_and_pysec_sharing_cve_collapse_into_one_finding():
    batch = lambda qs: [{"vulns": [{"id": "GHSA-x84v-xcm2-53pg"}, {"id": "PYSEC-2018-28"}]}]
    pv = (await _run(_batch_handler(batch), [("requests", "2.19.0")])).per_package[("requests", "2.19.0")]

    assert pv.raw_count == 2
    assert pv.dedup_count == 1
    finding = pv.findings[0]
    assert set(finding.ids) == {"GHSA-x84v-xcm2-53pg", "PYSEC-2018-28", "CVE-2018-18074"}
    assert finding.severity_label == "HIGH"
    assert finding.severity_source == "database_specific.severity"
    assert "1 known OSV finding(s)" in pv.label and "2 raw record(s)" in pv.label


def test_unrelated_records_stay_separate():
    now = datetime.now(timezone.utc)
    advs = [build_advisory(r["id"], r, now) for r in (GHSA_REQUESTS, GHSA_CVSS_ONLY)]
    assert len(dedup_advisories(advs)) == 2


# --- R5.3 / R5.5 / R5.6 severity ----------------------------------------------


def test_severity_from_database_specific_takes_precedence_over_cvss():
    assert derive_severity(GHSA_REQUESTS) == ("HIGH", "database_specific.severity")


def test_severity_from_cvss_vector_when_no_database_specific():
    assert derive_severity(GHSA_CVSS_ONLY) == ("MODERATE", "cvss")


def test_severity_unknown_when_no_fields():
    assert derive_severity(PYSEC_REQUESTS) == (SEVERITY_UNKNOWN, "none")


def test_cvss_v4_only_is_severity_unknown():
    assert derive_severity(V4_ONLY) == (SEVERITY_UNKNOWN, "none")


def test_other_fields_are_never_used_for_severity():
    record = {
        "id": "X-1",
        "summary": "CRITICAL remote code execution",
        "affected": [{"ecosystem_specific": {"severity": "CRITICAL"}, "database_specific": {"severity": "CRITICAL"}}],
    }
    assert derive_severity(record) == (SEVERITY_UNKNOWN, "none")


@pytest.mark.parametrize(
    "vector,score,label",
    [
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", 9.8, "CRITICAL"),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H", 10.0, "CRITICAL"),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N", 7.5, "HIGH"),
        ("CVSS:3.1/AV:N/AC:H/PR:N/UI:R/S:C/C:H/I:N/A:N", 6.1, "MODERATE"),
        ("CVSS:3.0/AV:N/AC:H/PR:N/UI:R/S:U/C:H/I:N/A:N", 5.3, "MODERATE"),
        ("CVSS:3.1/AV:P/AC:H/PR:H/UI:R/S:U/C:L/I:N/A:N", 1.6, "LOW"),
    ],
)
def test_cvss3_vector_to_score_and_band(vector, score, label):
    assert cvss3_base_score(vector) == score
    assert derive_severity({"severity": [{"type": "CVSS_V3", "score": vector}]}) == (label, "cvss")


@pytest.mark.parametrize(
    "vector",
    [
        "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:N",  # 0.0: not usable
        "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H",  # missing A
        "CVSS:3.1/AV:X/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",  # bad value
        "AV:N/AC:L/Au:N/C:P/I:P/A:P",  # CVSS v2
        "9.8",
    ],
)
def test_unusable_cvss_is_severity_unknown(vector):
    assert derive_severity({"severity": [{"type": "CVSS_V3", "score": vector}]}) == (SEVERITY_UNKNOWN, "none")


def test_finding_severity_is_highest_and_unknown_never_critical():
    now = datetime.now(timezone.utc)
    unknown = build_advisory("PYSEC-1", {"aliases": ["CVE-1"]}, now)
    low = build_advisory(
        "GHSA-1", {"aliases": ["CVE-1"], "database_specific": {"severity": "LOW"}}, now
    )
    [finding] = dedup_advisories([unknown, low])
    assert (finding.severity_label, finding.severity_source) == ("LOW", "database_specific.severity")

    [only_unknown] = dedup_advisories([unknown])
    assert only_unknown.severity_label == SEVERITY_UNKNOWN
    assert only_unknown.severity_source == "none"


# --- R2.8 / R2.10 failures ----------------------------------------------------


def _raise(exc):
    def handler(request):
        raise exc

    return handler


@pytest.mark.parametrize(
    "handler,reason",
    [
        (_raise(httpx.ReadTimeout("slow")), "OSV timeout"),
        (_raise(httpx.ConnectError("down")), "OSV unreachable"),
        (lambda r: httpx.Response(503), "OSV unreachable (HTTP 503)"),
        (lambda r: httpx.Response(200, text="<html>not json"), "invalid response from OSV"),
        (lambda r: httpx.Response(200, json={"results": []}), "invalid response from OSV"),
        (lambda r: httpx.Response(200, json=["nope"]), "invalid response from OSV"),
        (lambda r: httpx.Response(200, json={"results": [{"vulns": "bad"}]}), "invalid response from OSV"),
    ],
)
async def test_batch_failures_become_unknown_without_raising(handler, reason):
    result = await _run(handler, [("requests", "2.19.0")])
    pv = result.per_package[("requests", "2.19.0")]
    assert pv.unknown_reason == reason
    assert pv.is_unknown
    assert pv.raw_count is None and pv.dedup_count is None
    assert pv.evidence.source == EvidenceSource.UNKNOWN
    assert pv.label != NO_OSV_RECORDS_LABEL


@pytest.mark.parametrize(
    "detail_response,reason",
    [
        (httpx.ReadTimeout("slow"), "OSV timeout"),
        (httpx.Response(500), "OSV unreachable (HTTP 500)"),
        (httpx.Response(200, text="{broken"), "invalid response from OSV"),
    ],
)
async def test_detail_failures_become_unknown_without_raising(detail_response, reason):
    def handler(request):
        if request.url.path == "/v1/querybatch":
            return httpx.Response(200, json={"results": [{"vulns": [{"id": "GHSA-x84v-xcm2-53pg"}]}, {}]})
        if isinstance(detail_response, Exception):
            raise detail_response
        return detail_response

    result = await _run(handler, [("requests", "2.19.0"), ("six", "1.16.0")])
    pv = result.per_package[("requests", "2.19.0")]
    assert pv.is_unknown and pv.unknown_reason.startswith(reason)
    assert "GHSA-x84v-xcm2-53pg" in pv.unknown_reason
    # The package without records is unaffected by the other package's detail failure.
    assert result.per_package[("six", "1.16.0")].label == NO_OSV_RECORDS_LABEL


async def test_empty_package_list_makes_no_requests():
    result = await _run(_raise(AssertionError("no network expected")), [])
    assert result.per_package == {}

