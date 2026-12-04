"""
Data models for PostMortem 2.0.

This module defines the typed Pydantic models that represent every data structure
in the system: dependency graphs, conflicts, advisories, evidence, and operations.

The NodeStatus enum is the linchpin for the "Unknown is never green" principle (R2.11, R3.3):
it is a closed enum, making "Unknown and healthy" unrepresentable at the type level.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Annotated, Literal, Optional, Union

from packaging.version import Version
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationInfo,
    field_serializer,
    field_validator,
    model_validator,
)


def parse_version(v: Any) -> Version:
    """Parse a version from string or Version object."""
    if isinstance(v, Version):
        return v
    return Version(str(v))


# Annotated type for Version that handles both serialization and deserialization
VersionField = Annotated[Version, BeforeValidator(parse_version)]


NAIVE_TIMESTAMP_ERROR = "timestamp must be timezone-aware (R2.12); a naive time is never guessed as UTC"


def require_aware_utc(value: datetime) -> datetime:
    """Reject a naive datetime; convert an aware one to UTC (its offset is known)."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(NAIVE_TIMESTAMP_ERROR)
    return value.astimezone(timezone.utc)


# A recorded timestamp (R2.12, tech.md): timezone-aware, stored in UTC. A naive value
# (no offset, e.g. a local now() or "2026-01-01T00:00:00") is rejected, never guessed.
UTCDateTime = Annotated[datetime, AfterValidator(require_aware_utc)]


class EvidenceSource(str, Enum):
    """
    Enum of valid sources for evidence.

    Every dependency edge, finding, and operation carries an Evidence record
    identifying where the data came from, ensuring traceability (R2.4, R5).
    """

    PYPI_JSON = "pypi-json"
    """The package metadata came from PyPI's release JSON /info.requires_dist field."""

    WHEEL_METADATA = "wheel-metadata"
    """The package metadata came from reading the wheel's .dist-info/METADATA file."""

    OSV = "osv"
    """The finding came from an OSV record."""

    PIP_REPORT = "pip-report"
    """The resolver outcome came from a pip install --report JSON."""

    UNKNOWN = "unknown"
    """The metadata could not be recovered (no wheel, unreachable, not found, etc)."""


class NodeStatus(str, Enum):
    """
    Closed enum of package node statuses.

    This is a closed enum (all members are listed; no new members can be added)
    to enforce R2.11 and R3.3: an Unknown node is structurally distinct from a
    healthy node. The type system prevents "Unknown and healthy" from existing.

    - UNKNOWN: metadata not recovered (unpinned, not found, unreachable, no wheel, etc.)
    - HEALTHY: pinned, metadata recovered, no conflicts, no known vulnerabilities
    - UNPINNED_OK: Assumed version (R10), metadata recovered, no conflict, no known
      OSV record. The best status an Assumed organ can reach; never HEALTHY (R10.4).
    - CONFLICT: involved in a version conflict
    - VULNERABLE: has known OSV findings
    """

    UNKNOWN = "unknown"
    """
    Metadata not recovered or node is unpinned (R1.6, R2.3, R2.7, R2.8, R2.9).
    Never assigned HEALTHY status (R2.11, R3.3, P6).
    """

    HEALTHY = "healthy"
    """Pinned, metadata recovered, no conflicts, no OSV findings."""

    UNPINNED_OK = "unpinned-ok"
    """
    Assumed-latest version (R10): metadata recovered, no conflict, no known OSV record
    for the assumed version. Not pinned, so never HEALTHY (R10.4, P15).
    """

    CONFLICT = "conflict"
    """Involved in a detected version conflict (R4.1)."""

    VULNERABLE = "vulnerable"
    """Has one or more known OSV findings (R5)."""


class Evidence(BaseModel):
    """
    Record of the source and fetch time for a dependency edge, finding, or node.

    Satisfies R2.4: every edge and finding carries evidence identifying its source,
    URL, and fetch timestamp. The source enum ensures traceability and prevents
    invalid sources from being created.
    """

    source: EvidenceSource = Field(
        ..., description="Source of this data: pypi-json, wheel-metadata, osv, pip-report, or unknown"
    )
    url: Optional[str] = Field(
        default=None,
        description="URL from which this data was fetched (None for synthetic/unknown sources)",
    )
    fetched_at: UTCDateTime = Field(
        ...,
        description="When this data was fetched (or generated): timezone-aware, stored in UTC; naive is rejected (R2.12)",
    )


_ASSUMED_HEALTHY_ERROR = "a node with an assumed-latest version can never be healthy (R10.4)"
_UNKNOWN_HEALTHY_ERROR = "a node with an unknown_reason can never be healthy (R2.11, R3.3)"


class PackageNode(BaseModel):
    """
    A node in the declared dependency graph (a package).

    Represents a single package in the manifest or discovered transitively.
    Carries its canonical name, version pinning status, metadata recovery status,
    and evidence source.

    Satisfies R1.4 (normalized names), R1.6 (unpinned marking), R2.11 (Unknown ≠ Healthy),
    and R3.3 (status assignment).
    """

    # validate_assignment: the "Assumed is never healthy" and "Unknown is never healthy"
    # checks below also run when a later stage assigns a field, not only at construction.
    model_config = ConfigDict(arbitrary_types_allowed=True, validate_assignment=True)

    id: str = Field(
        ...,
        description="Unique identifier for this node: the canonical PEP 503 normalized name",
    )
    canonical_name: str = Field(
        ..., description="PEP 503 normalized package name (e.g. 'Flask' normalizes to 'flask')"
    )
    requested_spec: str = Field(
        ...,
        description="The original specifier text from the manifest or declared dependency edge",
    )
    pinned: bool = Field(
        ...,
        description="True iff the requirement is an exact pin (single == clause); R1.6",
    )
    pinned_version: Optional[VersionField] = Field(
        default=None,
        description="The pinned version if pinned=True, else None. Used for conflict checking.",
    )
    is_root: bool = Field(
        ..., description="True if this package was listed in the original manifest (a root)"
    )
    status: NodeStatus = Field(
        ...,
        description="The package's overall status: healthy, conflict, vulnerable, or unknown (R3.3, R2.11)",
    )
    unknown_reason: Optional[str] = Field(
        default=None,
        description="If status=unknown, a human-readable reason (e.g. 'not found on PyPI', 'PyPI timeout', 'no wheel')",
    )
    evidence: Optional[Evidence] = Field(
        default=None,
        description="Evidence for this node's metadata (source, URL, fetch time). None if synthetic or never fetched.",
    )
    version_source: Optional[Literal["pinned", "assumed-latest"]] = Field(
        default=None,
        description=(
            "Where the node's version comes from: 'pinned' (exact pin in the manifest), "
            "'assumed-latest' (chosen by R10.1, not pinned), or None (no version)"
        ),
    )
    assumed_version: Optional[VersionField] = Field(
        default=None,
        description="The Assumed version when version_source == 'assumed-latest' (R10.1), else None",
    )
    assumed_spec: Optional[str] = Field(
        default=None,
        description="Specifiers the Assumed version was chosen for, joined with ', '; '' means any version",
    )
    version_evidence: Optional[Evidence] = Field(
        default=None,
        description=(
            "Evidence for the Assumed version: the PyPI Simple API URL (https://pypi.org/simple/<name>/) "
            "and its fetch time. The source is 'pypi-json' (PyPI's JSON API, PEP 691 form); the URL "
            "shows it is the Simple API, not the release JSON."
        ),
    )
    target_wheel: Optional[bool] = Field(
        default=None,
        description=(
            "R2.13, pinned nodes only: False when PyPI's file list for the pinned version has no "
            "wheel for the target, so pip cannot install that version there; True when it has one; "
            "None when not known. An extra fact: it does not change `status`"
        ),
    )
    target_wheel_evidence: Optional[Evidence] = Field(
        default=None,
        description="The versioned PyPI JSON whose file list target_wheel was read from",
    )

    @property
    def version(self) -> Optional[Version]:
        """The version this node is judged at: the pin, else the Assumed version, else None."""
        return self.pinned_version if self.pinned_version is not None else self.assumed_version

    @property
    def is_assumed(self) -> bool:
        return self.version_source == "assumed-latest"

    # R10.4 / P15: an Assumed version is a guess, so the organ is never healthy.
    # The field validators reject a bad assignment before it is applied (an "after"
    # model validator alone would raise but leave the assigned value in place); the
    # model validator covers construction, where `status` is validated first.
    @field_validator("status")
    @classmethod
    def _status_not_healthy_if_assumed(cls, value: NodeStatus, info: ValidationInfo) -> NodeStatus:
        if value == NodeStatus.HEALTHY and info.data.get("version_source") == "assumed-latest":
            raise ValueError(_ASSUMED_HEALTHY_ERROR)
        return value

    @field_validator("version_source")
    @classmethod
    def _source_not_assumed_if_healthy(cls, value: Optional[str], info: ValidationInfo) -> Optional[str]:
        if value == "assumed-latest" and info.data.get("status") == NodeStatus.HEALTHY:
            raise ValueError(_ASSUMED_HEALTHY_ERROR)
        return value

    # R2.11 / R3.3: a node with a (non-empty) unknown_reason lacks reliable evidence, so
    # it is never HEALTHY. Same pattern as above: the field validators refuse a bad
    # assignment before it is applied, so the old values stay. A stage that recovers an
    # Unknown node must clear unknown_reason before it assigns HEALTHY.
    @field_validator("status")
    @classmethod
    def _status_not_healthy_if_unknown_reason(cls, value: NodeStatus, info: ValidationInfo) -> NodeStatus:
        if value == NodeStatus.HEALTHY and info.data.get("unknown_reason"):
            raise ValueError(_UNKNOWN_HEALTHY_ERROR)
        return value

    @field_validator("unknown_reason")
    @classmethod
    def _no_unknown_reason_if_healthy(cls, value: Optional[str], info: ValidationInfo) -> Optional[str]:
        if value and info.data.get("status") == NodeStatus.HEALTHY:
            raise ValueError(_UNKNOWN_HEALTHY_ERROR)
        return value

    @model_validator(mode="after")
    def _assumed_or_unknown_never_healthy(self) -> "PackageNode":
        if self.status == NodeStatus.HEALTHY:
            if self.version_source == "assumed-latest":
                raise ValueError(_ASSUMED_HEALTHY_ERROR)
            if self.unknown_reason:
                raise ValueError(_UNKNOWN_HEALTHY_ERROR)
        return self

    @field_serializer("pinned_version", "assumed_version", when_used="json")
    def serialize_version(self, value: Optional[Version]) -> Optional[str]:
        """Serialize Version to string for JSON output."""
        return str(value) if value else None


class DependencyEdge(BaseModel):
    """
    An edge in the declared dependency graph: 'source package requires target package'.

    Represents a single dependency requirement. Carries the specifier that the source
    package declares, the marker guarding the requirement, whether the marker applied
    in the target environment, and the evidence source.

    Satisfies R2.1-R2.4 (metadata edges with evidence), R3.1 (marker evaluation),
    and R4.1 (specifier for conflict detection).
    """

    source: str = Field(
        ..., description="Canonical name of the package that declares this requirement"
    )
    target: str = Field(
        ...,
        description="Canonical name of the package required by source",
    )
    specifier: str = Field(
        ...,
        description="The version specifier declared by source (e.g. '<1.24,>=1.21.1')",
    )
    marker: Optional[str] = Field(
        default=None,
        description="PEP 508 marker guarding this requirement (e.g. 'python_version>=\"3.6\"'), or None if unconditional",
    )
    marker_applies: bool = Field(
        ...,
        description="Whether the marker evaluated true in the target environment (CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17))",
    )
    evidence: Evidence = Field(
        ...,
        description="Evidence for this edge's source (pypi-json, wheel-metadata, etc.)",
    )


class MetadataResult(BaseModel):
    """
    Result of metadata recovery for a single package.

    Returned by recover_metadata() (R2). Carries the list of recovered dependencies,
    the evidence source, and any error that occurred (if the recovery failed).

    Satisfies R2.1-R2.11: recovery with fallback chain, evidence tracking, and
    exhaustive error handling (R2.10).
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    package_name: str = Field(
        ...,
        description="Canonical package name",
    )
    version: str = Field(
        ...,
        description="Version string (e.g. '1.2.3')",
    )
    dependencies: list[DependencyEdge] = Field(
        default_factory=list,
        description="List of recovered dependency edges",
    )
    evidence: Evidence = Field(
        ...,
        description="Evidence of where this metadata came from (pypi-json, wheel-metadata, unknown)",
    )
    error: Optional[str] = Field(
        default=None,
        description="If recovery failed or was skipped, a human-readable reason",
    )
    target_wheel: Optional[bool] = Field(
        default=None,
        description=(
            "R2.13: whether the release's PyPI file list has a wheel pip may pick for the target "
            "(CPython 3.12, manylinux2014_x86_64). None when not checked: no file list was read, "
            "or the release has no wheel at all and the Unknown reason already says so"
        ),
    )
    target_wheel_evidence: Optional[Evidence] = Field(
        default=None,
        description="The versioned PyPI JSON whose `urls[]` file list target_wheel was read from",
    )

    @property
    def is_unknown(self) -> bool:
        """True when recovery failed or was skipped; graph.py must map this to NodeStatus.UNKNOWN (R2.11)."""
        return self.error is not None

    @property
    def unknown_reason(self) -> Optional[str]:
        """Reason shown for an Unknown node (R2.7, R2.9), or None if recovered."""
        return self.error


class Conflict(BaseModel):
    """
    A version conflict: requirer declares a specifier that the pinned version violates.

    When package A requires B with specifier S, and B is pinned to version V,
    but V does not satisfy S, a Conflict record is created. Used to highlight
    torn arteries in the UI and to identify problematic version choices.

    Satisfies R4.1: conflict with requirer, required, specifier, pinned version, and evidence.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    requirer: str = Field(
        ...,
        description="Canonical name of the package that declares the requirement (source of edge)",
    )
    required: str = Field(
        ..., description="Canonical name of the required package (target of edge)"
    )
    specifier: str = Field(
        ...,
        description="The specifier declared by requirer (e.g. '<1.24,>=1.21.1')",
    )
    pinned_version: VersionField = Field(
        ...,
        description=(
            "The version of required that violates the specifier: the manifest pin, or the "
            "Assumed version when `assumed` is True"
        ),
    )
    evidence: Evidence = Field(
        ...,
        description="Evidence for this conflict (source of the edge's requirement)",
    )
    assumed: bool = Field(
        default=False,
        description=(
            "R4.3: True when either side's version is Assumed (R10.3), not pinned: pip may pick "
            "another version of that side, so the conflict may not exist for pip. `assumed_side` "
            "says which side"
        ),
    )
    assumed_side: Optional[Literal["required", "requirer", "both"]] = Field(
        default=None,
        description=(
            "Which side is at an Assumed version: 'required' (pinned_version is Assumed), "
            "'requirer' (the requirement was read from an Assumed release of the requirer), "
            "'both', or None when neither is"
        ),
    )
    requirer_version: Optional[VersionField] = Field(
        default=None,
        description="Version of the requirer whose metadata declared the specifier (pin or Assumed), if known",
    )

    @model_validator(mode="after")
    def _assumed_matches_side(self) -> "Conflict":
        # One fact, two fields: a side implies assumed=True. A record built with only
        # assumed=True (before R4.3 named the side) meant the required side.
        if self.assumed_side is not None:
            self.assumed = True
        elif self.assumed:
            self.assumed_side = "required"
        return self

    @field_serializer("pinned_version", when_used="json")
    def serialize_version(self, value: Version) -> str:
        """Serialize Version to string for JSON output."""
        return str(value)

    @field_serializer("requirer_version", when_used="json")
    def serialize_requirer_version(self, value: Optional[Version]) -> Optional[str]:
        return str(value) if value is not None else None


class Advisory(BaseModel):
    """
    A single advisory from OSV: a vulnerability record with aliases and severity.

    Represents one OSV record (identified by osv_id) and its metadata: aliases
    (CVE, GHSA, PYSEC identifiers for the same underlying vulnerability),
    modification time, and severity.

    Satisfies R5.1 (OSV id + aliases), R5.3/R5.5 (severity label), R5.6 (severity source).
    """

    osv_id: str = Field(
        ..., description="The primary OSV ID for this advisory (e.g. 'PYSEC-2024-123')"
    )
    aliases: list[str] = Field(
        default_factory=list,
        description="Alias IDs for the same vulnerability (CVE, GHSA, PYSEC identifiers)",
    )
    # OSV's own RFC 3339 time, which always carries an offset. app/osv.py maps a naive or
    # unparseable value to None before building the model, so the same aware-UTC rule
    # applies here without ever guessing a zone (R2.12).
    modified_at: Optional[UTCDateTime] = Field(
        default=None,
        description=(
            "Timestamp of the last modification to this record, in UTC (None if OSV did not "
            "report a parseable one with an offset)"
        ),
    )
    severity_label: str = Field(
        ...,
        description="Severity label derived from database_specific.severity or CVSS score (LOW, MODERATE, HIGH, CRITICAL, or 'severity unknown')",
    )
    severity_source: Literal["database_specific.severity", "cvss", "none"] = Field(
        ...,
        description="Which field provided the severity: 'database_specific.severity', 'cvss', or 'none'",
    )
    url: str = Field(..., description="URL to the full advisory record on the OSV site")
    evidence: Evidence = Field(
        ..., description="Evidence for this record (source 'osv', the detail API URL, fetch time)"
    )


class Finding(BaseModel):
    """
    A deduplicated OSV finding: groups all records that alias to the same vulnerability.

    After OSV deduplication, records sharing any alias ID are collapsed into one finding.
    The finding preserves all raw IDs in the equivalence class and stores the advisory
    records (which should be treated as equivalent).

    Satisfies R5.2: raw vs dedup count, and P8 (alias deduplication).
    """

    ids: list[str] = Field(
        ...,
        description="All raw OSV IDs in this equivalence class (the finding's id plus all its aliases)",
    )
    advisories: list[Advisory] = Field(
        ...,
        description="Advisory records for this finding (usually one; multiple if multiple APIs returned data)",
    )
    severity_label: str = Field(
        ...,
        description="Severity label (from the dedup'd advisories)",
    )
    severity_source: Literal["database_specific.severity", "cvss", "none"] = Field(
        ...,
        description="Which field provided the severity (from the dedup'd advisories)",
    )


class PackageVulns(BaseModel):
    """
    OSV outcome for one (package, version) pair.

    Either a successful lookup (unknown_reason is None; counts are set; an empty
    result carries the "no OSV record does not mean safe" label, R5.4) or an
    Unknown outcome (unknown_reason set, counts None) when OSV was unreachable,
    timed out, or returned something unusable (R2.8, R2.10).

    Satisfies R5.1-R5.6 and R2.8.
    """

    package_name: str = Field(..., description="Canonical package name that was queried")
    version: str = Field(..., description="Exact version that was queried")
    raw_count: Optional[int] = Field(
        default=None, description="Number of OSV records returned (R5.2); None if Unknown"
    )
    dedup_count: Optional[int] = Field(
        default=None, description="Number of findings after alias dedup (R5.2); None if Unknown"
    )
    advisories: list[Advisory] = Field(default_factory=list, description="Raw OSV records")
    findings: list[Finding] = Field(default_factory=list, description="Deduplicated findings")
    unknown_reason: Optional[str] = Field(
        default=None, description="Why the vulnerability status is Unknown (R2.8), else None"
    )
    label: str = Field(..., description="Human-readable status label shown in the UI (R5.4)")
    evidence: Evidence = Field(..., description="Evidence for the batch lookup itself")

    @property
    def is_unknown(self) -> bool:
        """True when the OSV status could not be determined (R2.8)."""
        return self.unknown_reason is not None


class OSVResult(BaseModel):
    """Result of query_vulnerabilities: one PackageVulns per (canonical_name, version)."""

    per_package: dict[tuple[str, str], PackageVulns] = Field(default_factory=dict)


class ImpactedDependent(BaseModel):
    """
    A package that declares the force-removed package P as a requirement (R6.1).

    Carries the declared specifier and the evidence of that declaration so the UI can
    show *why* the package is highlighted (evidence over assumptions).
    """

    package: str = Field(..., description="Canonical name of the dependent (has an edge to P)")
    specifier: str = Field(
        default="", description="Specifier the dependent declares for P (first applicable edge)"
    )
    evidence: Optional[Evidence] = Field(
        default=None, description="Evidence of the edge dependent -> P (pypi-json, wheel-metadata, ...)"
    )


class ForceRemoveResult(BaseModel):
    """
    Blast radius of a hypothetical Force Remove of package P from the declared graph (R6).

    This is NOT Remove Pin and NOT a resolver run: nothing is re-resolved and the
    manifest is untouched. See app.graph.force_remove for the exact definitions.

    Satisfies R6.1 (impacted), R6.2 (retained_shared / orphaned), R6.3 (incomplete,
    unknown_involved).
    """

    package: str = Field(..., description="Canonical name of the force-removed package P")
    impacted: list[ImpactedDependent] = Field(
        default_factory=list, description="Exactly the nodes with a direct edge to P (R6.1)"
    )
    retained_shared: list[str] = Field(
        default_factory=list,
        description="P's dependencies still reachable from a remaining root after removing P (R6.2)",
    )
    orphaned: list[str] = Field(
        default_factory=list,
        description="P's dependencies no longer reachable from any remaining root: what may die",
    )
    remaining: list[str] = Field(
        default_factory=list, description="Every node of the graph except P (only P is removed)"
    )
    incomplete: bool = Field(
        default=False, description="True when Unknown nodes are involved, so the blast radius is partial (R6.3)"
    )
    unknown_involved: list[str] = Field(
        default_factory=list, description="The Unknown nodes that make the impact incomplete (R6.3)"
    )
    label: str = Field(
        default="Hypothetical removal from the declared graph - not a resolver run",
        description="Honest label: this is a graph hypothesis, not proof of runtime behaviour",
    )


class Operation(BaseModel):
    """
    A dependency modification operation to be simulated: remove_pin, force_remove, or set_pin.

    Represents a single change the user wishes to test before modifying their repo.
    Used by the simulation worker (R7, P1 — deferred).

    Satisfies R7.1: operation kinds.
    """

    kind: Literal["remove_pin", "force_remove", "set_pin"] = Field(
        ...,
        description="The type of operation: 'remove_pin' (delete the line), 'force_remove' (remove from graph), or 'set_pin' (change the specifier)",
    )
    package: str = Field(
        ..., description="Canonical name of the package to operate on"
    )
    new_spec: Optional[str] = Field(
        default=None,
        description="For set_pin, the new specifier to use (e.g. '==1.21.1'); None for other kinds",
    )


class ResolutionResult(BaseModel):
    """
    Outcome of a simulated resolver run: success or failure with error message.

    Returned by the pip dry-run worker (R7, P1 — deferred). Carries the resolver's
    determination of whether the constraints are satisfiable, the resolved versions,
    the target environment, and an honest label about what was tested.

    Satisfies R7.2-R7.4: isolation, resolved versions, error message, label.
    """

    ok: bool = Field(
        ...,
        description="True iff the resolver succeeded (constraints are satisfiable)",
    )
    resolved: Optional[dict[str, str]] = Field(
        default=None,
        description="If ok=True: map of canonical package names to resolved versions. If ok=False: None.",
    )
    error: Optional[str] = Field(
        default=None,
        description="If ok=False: the resolver's conflict message describing why resolution failed",
    )
    environment: dict[str, str] = Field(
        default_factory=dict,
        description="PEP 508 marker environment that was used for resolution (Python version, platform, etc.)",
    )
    raw_report_path: Optional[str] = Field(
        default=None,
        description="Path to the raw pip install --report JSON (for detailed investigation)",
    )
    label: str = Field(
        ...,
        description="Human-readable label: 'Constraints satisfied - runtime not tested' on success; error message on failure",
    )
    inconclusive: bool = Field(
        default=False,
        description=(
            "R7.6: True if the resolver did not finish (timeout, could not start, network or index "
            "error). Then ok is False but nothing is known about the constraints: not a conflict."
        ),
    )


class ValidationError(BaseModel):
    """
    A validation error raised during manifest parsing.

    Recorded per-line during validation (R1). Carries the line number where the error
    occurred (or None for file-level errors like size/line count), a human-readable
    message, and a reason code for programmatic handling.

    Satisfies R1.1-R1.6: rejection reasons include byte_size_exceeded, line_count_exceeded,
    pip_option, url_not_allowed, parse_error, and duplicate.
    """

    line_number: Optional[int] = Field(
        default=None,
        description="1-based line number where the error occurred, or None for file-level errors",
    )
    message: str = Field(
        ...,
        description="Human-readable error message (e.g. 'Line 3: invalid requirement: unexpected character')",
    )
    reason: str = Field(
        ...,
        description="Machine-readable reason code: byte_size_exceeded, line_count_exceeded, pip_option, url_not_allowed, parse_error, or duplicate",
    )


class ParsedRequirement(BaseModel):
    """
    A successfully parsed requirement from the manifest.

    Represents a single requirement line after validation and normalization,
    carrying the canonical name, extras, specifier, marker, and pinning status.
    Used as input to the metadata recovery and graph-building stages.

    Satisfies R1.1-R1.6: normalized name (R1.4), pinning check (R1.6), duplicate
    detection input (R1.5), and preservation of raw line and line number for error reporting.
    """

    canonical_name: str = Field(
        ...,
        description="PEP 503 normalized package name (e.g. 'Flask' normalizes to 'flask')",
    )
    extras: list[str] = Field(
        default_factory=list,
        description="List of requested extras (e.g. ['dev', 'security'])",
    )
    specifier: str = Field(
        ...,
        description="Version specifier string (e.g. '==1.2.3', '>=1.0,<2', or empty string for bare name)",
    )
    marker: Optional[str] = Field(
        default=None,
        description="PEP 508 environment marker (e.g. 'python_version>=\"3.6\"'), or None if unconditional",
    )
    pinned: bool = Field(
        ...,
        description="True iff the specifier is an exact pin (single '==' clause), per R1.6",
    )
    raw_line: str = Field(
        ..., description="The original requirement line from the manifest (for display/error reporting)"
    )
    line_number: int = Field(
        ..., description="1-based line number in the manifest"
    )


class ValidationResult(BaseModel):
    """
    Result of validating a requirements manifest.

    Produced by validate_manifest() (R1). Contains the list of successfully parsed
    requirements, any validation errors encountered, and a flag indicating whether
    the file was rejected entirely (size/line count limits).

    Satisfies R1.1-R1.6: acceptance criteria for input validation.
    """

    requirements: list[ParsedRequirement] = Field(
        default_factory=list,
        description="Successfully parsed and validated requirements",
    )
    errors: list[ValidationError] = Field(
        default_factory=list,
        description="Validation errors encountered during parsing (parse errors, duplicates, dangerous constructs)",
    )
    rejected: bool = Field(
        default=False,
        description="True if the file was rejected entirely (exceeds byte size or line count limits)",
    )


class CacheStats(BaseModel):
    """
    Statistics about cache performance and size.

    Tracks hit/miss counts for PyPI metadata, OSV queries, and OSV details,
    plus the total cache size on disk.

    Used to monitor cache effectiveness and decide on eviction policies.
    """

    pypi_hits: int = Field(
        default=0,
        description="Number of successful PyPI cache hits",
    )
    pypi_misses: int = Field(
        default=0,
        description="Number of PyPI cache misses",
    )
    osv_query_hits: int = Field(
        default=0,
        description="Number of successful OSV query cache hits",
    )
    osv_query_misses: int = Field(
        default=0,
        description="Number of OSV query cache misses",
    )
    osv_details_hits: int = Field(
        default=0,
        description="Number of successful OSV details cache hits",
    )
    osv_details_misses: int = Field(
        default=0,
        description="Number of OSV details cache misses",
    )
    cache_size_bytes: int = Field(
        default=0,
        description="Total size of the SQLite cache file in bytes",
    )


# --- surgical report (R8.1, P1) ---------------------------------------------------
#
# The report is built from the data the API already serialized (GET /api/patients/{id}
# and the last POST /operations), so these models mirror those JSON shapes. Markdown
# and JSON are both rendered from one SurgeryReport instance (app/report.py), so the
# two forms cannot diverge.


class ReportNotApplicable(BaseModel):
    """A manifest line whose marker does not apply to the target, so it is not installed there (R3.1)."""

    id: str = Field(..., description="Canonical package name of the line")
    marker: Optional[str] = Field(default=None, description="The marker as written")
    line_number: Optional[int] = Field(default=None, description="1-based manifest line number")
    reason: str = Field(default="", description="Why the line is not in the graph")


class ReportSummary(BaseModel):
    """Patient summary: what was analysed, for which target, and how the organs are labelled."""

    patient_id: str = Field(..., description="Session id of the patient")
    patient_name: Optional[str] = Field(default=None, description="Display name, if any")
    generated_at: UTCDateTime = Field(
        ..., description="When the report was generated: timezone-aware UTC; naive is rejected (R2.12)"
    )
    target_environment_label: str = Field(..., description="e.g. 'CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)'")
    target_environment: dict[str, str] = Field(default_factory=dict, description="PEP 508 marker values used")
    graph_kind: str = Field(default="declared", description="Always 'declared' for the analysis graph")
    graph_label: str = Field(..., description="Honest label: not a resolver result, not proof the app runs")
    healthy_definition: str = Field(..., description="What 'healthy' means here (not a guarantee)")
    unknown_definition: str = Field(..., description="What 'unknown' means here (never healthy)")
    assumed_definition: str = Field(
        default="", description="What 'Assumed' and 'unpinned-ok' mean here (R10.2, R10.4)"
    )
    status_counts: dict[str, int] = Field(default_factory=dict, description="Node count per status")
    node_count: int = Field(default=0, description="Nodes in the declared graph")
    edge_count: int = Field(default=0, description="Edges in the declared graph")
    requirement_count: int = Field(default=0, description="Accepted requirement lines")
    refused_lines: list[ValidationError] = Field(default_factory=list, description="Lines the validator refused")
    not_applicable: list[ReportNotApplicable] = Field(
        default_factory=list, description="Lines not installed on the target (marker false)"
    )


class ReportAdvisory(BaseModel):
    """One OSV record inside a deduplicated finding, with its evidence."""

    id: str = Field(..., description="OSV record id")
    aliases: list[str] = Field(default_factory=list, description="Alias ids of the record")
    url: Optional[str] = Field(default=None, description="Human-facing OSV page")
    modified_at: Optional[str] = Field(default=None, description="Record modification time as reported")
    severity_label: str = Field(..., description="LOW, MODERATE, HIGH, CRITICAL or 'severity unknown'")
    severity_source: str = Field(..., description="database_specific.severity, cvss or none")
    evidence: Optional[Evidence] = Field(default=None, description="Where the record was fetched")


class ReportFinding(BaseModel):
    """A deduplicated OSV finding (records sharing an alias collapsed into one)."""

    ids: list[str] = Field(..., description="Every record id and alias in the finding")
    severity_label: str = Field(..., description="Severity label of the finding")
    severity_source: str = Field(..., description="Which field provided the severity")
    links: list[str] = Field(default_factory=list, description="https://osv.dev/vulnerability/{id} per id")
    advisories: list[ReportAdvisory] = Field(default_factory=list, description="The underlying records")


class ReportPackageOSV(BaseModel):
    """OSV outcome for one organ: counts and findings, or an Unknown status with its reason."""

    package: str = Field(..., description="Canonical package name (node id)")
    version: Optional[str] = Field(default=None, description="Version queried: the pin or the Assumed version")
    assumed: bool = Field(
        default=False, description="True when the version queried is Assumed (R10.3), not pinned"
    )
    assumed_spec: Optional[str] = Field(
        default=None, description="Specifier the Assumed version was chosen for; '' = any version"
    )
    raw_count: Optional[int] = Field(default=None, description="OSV records returned; None if Unknown")
    dedup_count: Optional[int] = Field(default=None, description="Findings after alias dedup; None if Unknown")
    label: str = Field(default="", description="Status label as shown in the UI")
    is_unknown: bool = Field(default=False, description="True when the OSV status could not be determined")
    unknown_reason: Optional[str] = Field(default=None, description="Why the OSV status is Unknown")
    evidence: Optional[Evidence] = Field(default=None, description="Evidence of the batch lookup")
    findings: list[ReportFinding] = Field(default_factory=list, description="Deduplicated findings")


class ReportOrgan(BaseModel):
    """One node of the declared graph with its status and metadata evidence."""

    id: str = Field(..., description="Canonical package name (node id)")
    version: Optional[str] = Field(
        default=None, description="Pinned version, or the Assumed version when version_source is 'assumed-latest'"
    )
    is_root: bool = Field(default=False, description="Listed in the manifest")
    status: NodeStatus = Field(..., description="healthy, unpinned-ok, conflict, vulnerable or unknown")
    unknown_reason: Optional[str] = Field(default=None, description="Why the node is Unknown")
    evidence: Optional[Evidence] = Field(default=None, description="Metadata evidence of the node")
    version_source: Optional[Literal["pinned", "assumed-latest"]] = Field(
        default=None, description="'pinned', 'assumed-latest' (R10.2) or None (no version)"
    )
    assumed_spec: Optional[str] = Field(
        default=None, description="Specifier the Assumed version was chosen for; '' = any version"
    )
    version_evidence: Optional[Evidence] = Field(
        default=None, description="Where the Assumed version's release list came from (PyPI Simple API)"
    )
    target_wheel: Optional[bool] = Field(
        default=None,
        description="R2.13: False when the pinned version has no wheel for the target; None when not known",
    )
    target_wheel_evidence: Optional[Evidence] = Field(
        default=None, description="The versioned PyPI JSON whose file list target_wheel was read from"
    )

    @property
    def assumed(self) -> bool:
        return self.version_source == "assumed-latest"


class ReportUnknown(BaseModel):
    """A node whose status is Unknown, with the reason and the evidence it carries."""

    id: str = Field(..., description="Canonical package name (node id)")
    reason: Optional[str] = Field(default=None, description="unknown_reason of the node")
    evidence: Optional[Evidence] = Field(default=None, description="Evidence attached to the node, if any")


class ReportOSVCount(BaseModel):
    """OSV counts for one package in the before/after comparison of a surgery."""

    version: Optional[str] = Field(default=None, description="Version that was looked up")
    raw_count: Optional[int] = Field(default=None, description="Raw OSV records; None if Unknown")
    dedup_count: Optional[int] = Field(default=None, description="After alias dedup; None if Unknown")
    is_unknown: bool = Field(default=False, description="True when the OSV status is Unknown")
    unknown_reason: Optional[str] = Field(default=None, description="Why it is Unknown")
    label: str = Field(default="", description="Status label")


class ReportSurgery(BaseModel):
    """The last rehearsed surgery (POST /operations result)."""

    operations: list[Operation] = Field(default_factory=list, description="Operations applied (empty = baseline)")
    verdict: str = Field(..., description="'The patient survives', 'The patient dies on the table' or 'The surgery was inconclusive'")
    honesty: str = Field(..., description="What the verdict does and does not mean (runtime not tested)")
    changed: bool = Field(..., description="Whether the manifest text changed")
    unified_diff: str = Field(default="", description="Exact unified diff of the manifest")
    notes: list[str] = Field(default_factory=list, description="Notes from building the edited manifest")
    resolution: ResolutionResult = Field(..., description="Resolver outcome (raw_report_path omitted)")
    osv_before: dict[str, ReportOSVCount] = Field(default_factory=dict, description="OSV counts before")
    osv_after: Optional[dict[str, ReportOSVCount]] = Field(
        default=None, description="OSV counts for the resolved set; None when the resolver failed"
    )
    force_remove: list[ForceRemoveResult] = Field(default_factory=list, description="Force Remove impacts")
    timing: dict[str, float] = Field(default_factory=dict, description="resolver_seconds, total_seconds")


class SurgeryReport(BaseModel):
    """
    Exported surgical report (R8.1): every conflict, every OSV finding with its
    evidence, every Unknown with its reason, and the last surgery if one was rehearsed.

    app/report.py renders both the Markdown and the JSON form from one instance.
    """

    title: str = Field(..., description="Report title")
    summary: ReportSummary = Field(..., description="Patient summary")
    organs: list[ReportOrgan] = Field(default_factory=list, description="Every node with its metadata evidence")
    conflicts: list[Conflict] = Field(default_factory=list, description="Declared conflicts with evidence")
    osv: list[ReportPackageOSV] = Field(default_factory=list, description="OSV outcome per organ")
    osv_disclaimer: str = Field(..., description="Known OSV finding is not exploitability; none is not safe")
    unknowns: list[ReportUnknown] = Field(default_factory=list, description="Every Unknown node and its reason")
    surgery: Optional[ReportSurgery] = Field(default=None, description="Last surgery, or None if none rehearsed")
