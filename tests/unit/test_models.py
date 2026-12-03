"""
Unit tests for app/models.py (task 1.3): every model imports and validates a minimal
example, the closed enums have exactly the documented members, the status invariants
hold (R2.11, R3.3, R10.4), and a populated SurgeryReport survives a JSON round trip
with its UTC timestamps intact (R8.1, R2.12).
"""

from datetime import datetime, timedelta, timezone
from typing import get_args

import pydantic
import pytest
from packaging.version import Version

from app.models import (
    Advisory,
    CacheStats,
    Conflict,
    DependencyEdge,
    Evidence,
    EvidenceSource,
    Finding,
    ForceRemoveResult,
    ImpactedDependent,
    MetadataResult,
    NodeStatus,
    Operation,
    OSVResult,
    PackageNode,
    PackageVulns,
    ParsedRequirement,
    ReportAdvisory,
    ReportFinding,
    ReportNotApplicable,
    ReportOrgan,
    ReportOSVCount,
    ReportPackageOSV,
    ReportSummary,
    ReportSurgery,
    ReportUnknown,
    ResolutionResult,
    SurgeryReport,
    ValidationError,
    ValidationResult,
)

T0 = datetime(2026, 11, 23, 12, 30, 0, tzinfo=timezone.utc)
PYPI_URL = "https://pypi.org/pypi/requests/2.19.0/json"


def _evidence(source: EvidenceSource = EvidenceSource.PYPI_JSON, url: str | None = PYPI_URL) -> Evidence:
    return Evidence(source=source, url=url, fetched_at=T0)


def _node(**overrides) -> PackageNode:
    fields = dict(
        id="requests",
        canonical_name="requests",
        requested_spec="==2.19.0",
        pinned=True,
        pinned_version="2.19.0",
        is_root=True,
        status=NodeStatus.HEALTHY,
        evidence=_evidence(),
        version_source="pinned",
    )
    fields.update(overrides)
    return PackageNode(**fields)


def _assumed_node(status: NodeStatus = NodeStatus.UNPINNED_OK) -> PackageNode:
    return _node(
        id="six",
        canonical_name="six",
        requested_spec="",
        pinned=False,
        pinned_version=None,
        is_root=False,
        status=status,
        version_source="assumed-latest",
        assumed_version="1.16.0",
        assumed_spec="",
        version_evidence=_evidence(url="https://pypi.org/simple/six/"),
    )


def _advisory() -> Advisory:
    return Advisory(
        osv_id="GHSA-x84v-xcm2-53pg",
        aliases=["CVE-2018-18074", "PYSEC-2018-28"],
        modified_at=T0,
        severity_label="HIGH",
        severity_source="database_specific.severity",
        url="https://osv.dev/vulnerability/GHSA-x84v-xcm2-53pg",
        evidence=_evidence(EvidenceSource.OSV, "https://api.osv.dev/v1/vulns/GHSA-x84v-xcm2-53pg"),
    )


# --- imports and minimal valid examples -------------------------------------------


def test_every_model_validates_a_minimal_example():
    """Each model in app/models.py accepts a minimal valid example (R2.4, R3.3, R7.1, R8.1)."""
    edge = DependencyEdge(
        source="requests", target="urllib3", specifier="<1.24,>=1.21.1",
        marker=None, marker_applies=True, evidence=_evidence(),
    )
    assert edge.evidence.source is EvidenceSource.PYPI_JSON

    node = _node()
    assert node.version == Version("2.19.0") and not node.is_assumed

    conflict = Conflict(
        requirer="requests", required="urllib3", specifier="<1.24,>=1.21.1",
        pinned_version="1.24.1", evidence=_evidence(),
    )
    assert conflict.pinned_version == Version("1.24.1") and conflict.assumed is False

    advisory = _advisory()
    finding = Finding(
        ids=["GHSA-x84v-xcm2-53pg", "CVE-2018-18074", "PYSEC-2018-28"],
        advisories=[advisory], severity_label="HIGH", severity_source="database_specific.severity",
    )
    assert finding.advisories[0].osv_id == "GHSA-x84v-xcm2-53pg"

    vulns = PackageVulns(
        package_name="requests", version="2.19.0", raw_count=1, dedup_count=1,
        advisories=[advisory], findings=[finding], label="1 known OSV record",
        evidence=_evidence(EvidenceSource.OSV, "https://api.osv.dev/v1/querybatch"),
    )
    assert not vulns.is_unknown
    assert OSVResult(per_package={("requests", "2.19.0"): vulns}).per_package

    meta = MetadataResult(package_name="requests", version="2.19.0", dependencies=[edge], evidence=_evidence())
    assert not meta.is_unknown and meta.unknown_reason is None

    impact = ForceRemoveResult(
        package="urllib3", impacted=[ImpactedDependent(package="requests", specifier="<1.24", evidence=_evidence())],
    )
    assert impact.impacted[0].package == "requests"

    op = Operation(kind="set_pin", package="urllib3", new_spec="==1.23")
    assert op.new_spec == "==1.23"

    ok = ResolutionResult(ok=True, resolved={"urllib3": "1.23"}, label="Constraints satisfied - runtime not tested")
    assert ok.inconclusive is False

    err = ValidationError(line_number=3, message="Line 3: pip options are not allowed", reason="pip_option")
    req = ParsedRequirement(
        canonical_name="flask", extras=["dotenv"], specifier="==0.12.2", marker=None,
        pinned=True, raw_line="Flask[dotenv]==0.12.2", line_number=1,
    )
    result = ValidationResult(requirements=[req], errors=[err])
    assert result.rejected is False and result.errors[0].reason == "pip_option"
    assert CacheStats().pypi_hits == 0


def test_resolution_result_inconclusive_is_not_a_conflict():
    """R7.6: a resolver that did not finish is ok=False with inconclusive=True."""
    result = ResolutionResult(ok=False, error="resolver timed out after 60 s", label="Inconclusive", inconclusive=True)
    assert result.ok is False and result.inconclusive is True and result.resolved is None


# --- closed enums -------------------------------------------------------------------


def test_evidence_source_is_exactly_the_five_sources():
    """R2.4: Evidence.source is one of exactly five values (tech.md)."""
    assert {s.value for s in EvidenceSource} == {"pypi-json", "wheel-metadata", "osv", "pip-report", "unknown"}
    with pytest.raises(pydantic.ValidationError):
        Evidence(source="guess", url=None, fetched_at=T0)


def test_node_status_is_exactly_the_current_set():
    """R3.3, R2.11, R10.4: NodeStatus is a closed set; Unknown and unpinned-ok are distinct from healthy."""
    assert {s.value for s in NodeStatus} == {"healthy", "conflict", "vulnerable", "unknown", "unpinned-ok"}
    assert NodeStatus.UNKNOWN != NodeStatus.HEALTHY
    assert NodeStatus.UNPINNED_OK != NodeStatus.HEALTHY
    with pytest.raises(pydantic.ValidationError):
        _node(status="probably-fine")


def test_operation_kinds_are_exactly_three():
    """R7.1: an Operation is remove_pin, force_remove or set_pin; anything else is rejected."""
    assert set(get_args(Operation.model_fields["kind"].annotation)) == {"remove_pin", "force_remove", "set_pin"}
    with pytest.raises(pydantic.ValidationError):
        Operation(kind="upgrade", package="urllib3")


def test_set_pin_without_new_spec_is_accepted_by_the_model():
    """R7.1: the model does not require new_spec for set_pin; app/surgery/operations.py
    (_check_spec) refuses it when the edit is built. This test records that split."""
    assert Operation(kind="set_pin", package="urllib3").new_spec is None


# --- Unknown and Assumed are never healthy ----------------------------------------


def test_unknown_node_is_not_healthy():
    """R2.11, R3.3: an Unknown node carries the UNKNOWN status, which is not HEALTHY."""
    node = _node(status=NodeStatus.UNKNOWN, unknown_reason="no wheel", evidence=_evidence(EvidenceSource.UNKNOWN, None))
    assert node.status is NodeStatus.UNKNOWN
    assert node.status != NodeStatus.HEALTHY


def test_node_with_unknown_reason_cannot_be_constructed_healthy():
    """R2.11, R3.3: a node with an unknown_reason is never HEALTHY at construction."""
    with pytest.raises(pydantic.ValidationError, match="never be healthy"):
        _node(status=NodeStatus.HEALTHY, unknown_reason="no wheel")


def test_node_with_unknown_reason_cannot_be_assigned_healthy():
    """R2.11, R3.3: assigning HEALTHY to a node with an unknown_reason raises; the status is unchanged."""
    node = _node(status=NodeStatus.UNKNOWN, unknown_reason="no wheel")
    with pytest.raises(pydantic.ValidationError, match="never be healthy"):
        node.status = NodeStatus.HEALTHY
    assert node.status is NodeStatus.UNKNOWN and node.unknown_reason == "no wheel"


def test_healthy_node_cannot_be_given_an_unknown_reason_and_keeps_none():
    """R2.11: setting an unknown_reason on a HEALTHY node raises; the reason stays None."""
    node = _node()
    with pytest.raises(pydantic.ValidationError, match="never be healthy"):
        node.unknown_reason = "PyPI timeout"
    assert node.unknown_reason is None and node.status is NodeStatus.HEALTHY


def test_recovered_node_becomes_healthy_once_the_reason_is_cleared():
    """R2.11: a stage that recovers an Unknown node clears the reason first, then may assign HEALTHY;
    a HEALTHY node turns Unknown by changing the status first, then setting the reason."""
    node = _node(status=NodeStatus.UNKNOWN, unknown_reason="no wheel")
    node.unknown_reason = None
    node.status = NodeStatus.HEALTHY
    assert node.status is NodeStatus.HEALTHY
    node.status = NodeStatus.UNKNOWN
    node.unknown_reason = "Vulnerability status unknown: OSV timeout"
    assert node.status is NodeStatus.UNKNOWN


def test_assumed_node_cannot_be_constructed_healthy():
    """R10.4: an assumed-latest node is never HEALTHY at construction."""
    with pytest.raises(pydantic.ValidationError, match="never be healthy"):
        _assumed_node(status=NodeStatus.HEALTHY)


def test_assumed_node_cannot_be_assigned_healthy_and_keeps_its_status():
    """R10.4: assigning HEALTHY to an assumed-latest node raises; the status is unchanged."""
    node = _assumed_node(status=NodeStatus.UNPINNED_OK)
    with pytest.raises(pydantic.ValidationError, match="never be healthy"):
        node.status = NodeStatus.HEALTHY
    assert node.status is NodeStatus.UNPINNED_OK


def test_healthy_node_cannot_be_assigned_assumed_and_keeps_its_source():
    """R10.4: turning a HEALTHY node into an assumed-latest one raises; version_source is unchanged."""
    node = _node()
    with pytest.raises(pydantic.ValidationError, match="never be healthy"):
        node.version_source = "assumed-latest"
    assert node.version_source == "pinned" and node.status is NodeStatus.HEALTHY


def test_assumed_node_may_be_downgraded():
    """R10.4: the non-healthy statuses stay assignable on an assumed-latest node."""
    node = _assumed_node()
    for status in (NodeStatus.CONFLICT, NodeStatus.VULNERABLE, NodeStatus.UNKNOWN, NodeStatus.UNPINNED_OK):
        node.status = status
        assert node.status is status


# --- JSON round trip and UTC --------------------------------------------------------


def _populated_report() -> SurgeryReport:
    osv_ev = _evidence(EvidenceSource.OSV, "https://api.osv.dev/v1/querybatch")
    resolution = ResolutionResult(
        ok=False, error="ResolutionImpossible: requests 2.19.0 depends on urllib3<1.24,>=1.21.1",
        environment={"python_version": "3.12", "platform_system": "Linux", "platform_machine": "x86_64"},
        label="The resolver found the constraints unsatisfiable", inconclusive=False,
    )
    return SurgeryReport(
        title="Surgical report: legacy_flask_requests.txt",
        summary=ReportSummary(
            patient_id="p-1", patient_name="legacy_flask_requests.txt", generated_at=T0 + timedelta(minutes=5),
            target_environment_label="CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)",
            target_environment={"python_version": "3.12", "sys_platform": "linux"},
            graph_label="Declared graph - not a resolver result, not proof the app runs",
            healthy_definition="Pinned, metadata recovered, no conflict, no known OSV record",
            unknown_definition="No reliable metadata - never healthy",
            assumed_definition="Newest version allowed by the specifier, not pinned",
            status_counts={"conflict": 2, "unknown": 1, "unpinned-ok": 1}, node_count=4, edge_count=3,
            requirement_count=3,
            refused_lines=[ValidationError(line_number=4, message="Line 4: pip option", reason="pip_option")],
            not_applicable=[ReportNotApplicable(id="pywin32", marker='sys_platform == "win32"', line_number=5)],
        ),
        organs=[
            ReportOrgan(id="requests", version="2.19.0", is_root=True, status=NodeStatus.CONFLICT,
                        evidence=_evidence(), version_source="pinned"),
            ReportOrgan(id="markupsafe", version="1.0", status=NodeStatus.UNKNOWN, unknown_reason="no wheel",
                        evidence=_evidence(EvidenceSource.UNKNOWN, None)),
            ReportOrgan(id="six", version="1.16.0", status=NodeStatus.UNPINNED_OK, version_source="assumed-latest",
                        assumed_spec="", version_evidence=_evidence(url="https://pypi.org/simple/six/")),
        ],
        conflicts=[Conflict(requirer="requests", required="urllib3", specifier="<1.24,>=1.21.1",
                            pinned_version="1.24.1", evidence=_evidence(EvidenceSource.WHEEL_METADATA))],
        osv=[ReportPackageOSV(
            package="requests", version="2.19.0", raw_count=2, dedup_count=1, label="1 known OSV finding",
            evidence=osv_ev,
            findings=[ReportFinding(
                ids=["GHSA-x84v-xcm2-53pg", "PYSEC-2018-28"], severity_label="HIGH",
                severity_source="database_specific.severity",
                links=["https://osv.dev/vulnerability/GHSA-x84v-xcm2-53pg"],
                advisories=[ReportAdvisory(id="GHSA-x84v-xcm2-53pg", aliases=["PYSEC-2018-28"],
                                           modified_at="2024-02-20T14:30:00Z", severity_label="HIGH",
                                           severity_source="database_specific.severity", evidence=osv_ev)],
            )],
        )],
        osv_disclaimer="A known OSV finding is not proof of exploitability; no OSV record does not mean safe",
        unknowns=[ReportUnknown(id="markupsafe", reason="no wheel", evidence=_evidence(EvidenceSource.UNKNOWN, None))],
        surgery=ReportSurgery(
            operations=[Operation(kind="set_pin", package="urllib3", new_spec="==1.23")],
            verdict="The patient dies on the table", honesty="Constraint check only - runtime not tested",
            changed=True, unified_diff="-urllib3==1.24.1\n+urllib3==1.23\n", resolution=resolution,
            osv_before={"urllib3": ReportOSVCount(version="1.24.1", raw_count=1, dedup_count=1, label="1 finding")},
            osv_after=None,
            force_remove=[ForceRemoveResult(package="urllib3", impacted=[ImpactedDependent(package="requests")])],
            timing={"resolver_seconds": 4.2, "total_seconds": 5.0},
        ),
    )


def test_surgery_report_json_round_trip_is_equal():
    """R8.1: model_dump_json then model_validate_json gives an equal SurgeryReport."""
    report = _populated_report()
    text = report.model_dump_json()
    again = SurgeryReport.model_validate_json(text)
    assert again == report
    assert again.model_dump_json() == text
    assert again.conflicts[0].pinned_version == Version("1.24.1")
    assert again.organs[2].status is NodeStatus.UNPINNED_OK


def test_timestamps_keep_their_utc_offset_through_the_round_trip():
    """R2.12: aware UTC timestamps stay aware and at offset zero after a JSON round trip."""
    again = SurgeryReport.model_validate_json(_populated_report().model_dump_json())
    stamps = [
        again.summary.generated_at,
        again.organs[0].evidence.fetched_at,
        again.conflicts[0].evidence.fetched_at,
        again.osv[0].evidence.fetched_at,
    ]
    for stamp in stamps:
        assert stamp.tzinfo is not None
        assert stamp.utcoffset() == timedelta(0)
    assert again.summary.generated_at == T0 + timedelta(minutes=5)

    advisory = Advisory.model_validate_json(_advisory().model_dump_json())
    assert advisory.modified_at == T0 and advisory.modified_at.utcoffset() == timedelta(0)


# --- recorded timestamps are aware UTC (R2.12) --------------------------------------

NAIVE = datetime(2026, 11, 23, 12, 30, 0)


def _summary(generated_at) -> ReportSummary:
    return ReportSummary(
        patient_id="p-1", generated_at=generated_at, target_environment_label="CPython 3.12, Linux x86_64",
        graph_label="Declared graph", healthy_definition="h", unknown_definition="u",
    )


@pytest.mark.parametrize(
    "build",
    [
        lambda ts: Evidence(source=EvidenceSource.PYPI_JSON, url=PYPI_URL, fetched_at=ts),
        _summary,
        lambda ts: Advisory.model_validate({**_advisory().model_dump(), "modified_at": ts}),
    ],
    ids=["Evidence.fetched_at", "ReportSummary.generated_at", "Advisory.modified_at"],
)
@pytest.mark.parametrize("naive", [NAIVE, "2026-11-23T12:30:00"], ids=["datetime", "iso-string"])
def test_naive_timestamps_are_rejected(build, naive):
    """R2.12: a naive datetime or an ISO string without an offset is refused, never guessed as UTC."""
    with pytest.raises(pydantic.ValidationError, match="timezone-aware"):
        build(naive)


def test_aware_timestamps_are_normalized_to_utc():
    """R2.12: an aware time with a known non-zero offset is kept as the same instant, stored in UTC."""
    plus_six = datetime(2026, 11, 23, 18, 30, 0, tzinfo=timezone(timedelta(hours=6)))
    stamps = [
        Evidence(source=EvidenceSource.OSV, url=None, fetched_at=plus_six).fetched_at,
        Evidence.model_validate({"source": "osv", "fetched_at": "2026-11-23T18:30:00+06:00"}).fetched_at,
        _summary(plus_six).generated_at,
        Advisory.model_validate({**_advisory().model_dump(), "modified_at": plus_six}).modified_at,
    ]
    for stamp in stamps:
        assert stamp == T0
        assert stamp.utcoffset() == timedelta(0)


def test_advisory_without_modified_at_is_still_accepted():
    """OSV may omit `modified`; app/osv.py then passes None, which the model accepts."""
    assert Advisory.model_validate({**_advisory().model_dump(), "modified_at": None}).modified_at is None
