"""
Property test P5 for app/graph.py.

Feature: postmortem, Property 5: Conflict detection agrees with the reference specifier semantics

**Validates: Requirements 4.1**
"""

from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given, settings, strategies as st
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

from app.graph import build_declared_graph, detect_conflicts
from app.models import (
    DependencyEdge,
    Evidence,
    EvidenceSource,
    MetadataResult,
    ParsedRequirement,
)

_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@st.composite
def versions(draw) -> str:
    release = draw(st.lists(st.integers(0, 4), min_size=1, max_size=4))
    s = ".".join(map(str, release))
    if draw(st.integers(0, 9)) == 0:
        s = f"{draw(st.integers(1, 2))}!{s}"
    if draw(st.integers(0, 4)) == 0:
        s += draw(st.sampled_from(["a", "b", "rc"])) + str(draw(st.integers(0, 2)))
    if draw(st.integers(0, 5)) == 0:
        s += f".post{draw(st.integers(0, 2))}"
    if draw(st.integers(0, 5)) == 0:
        s += f".dev{draw(st.integers(0, 2))}"
    return s


@st.composite
def clauses(draw) -> str:
    op = draw(st.sampled_from(["==", "!=", "<", "<=", ">", ">=", "~=", "==*", "!=*"]))
    if op in ("==*", "!=*"):
        release = draw(st.lists(st.integers(0, 4), min_size=1, max_size=3))
        return op[:2] + ".".join(map(str, release)) + ".*"
    return op + draw(versions())


@st.composite
def specifier_sets(draw) -> str:
    parts = draw(st.lists(clauses(), min_size=1, max_size=3))
    spec = ",".join(parts)
    try:
        SpecifierSet(spec)
    except InvalidSpecifier:
        return draw(st.just(">=0"))  # fallback keeps the strategy total
    return spec


def _evidence() -> Evidence:
    return Evidence(source=EvidenceSource.PYPI_JSON, url="https://pypi.org/pypi/a/1.0/json", fetched_at=_NOW)


def _req(name: str, spec: str) -> ParsedRequirement:
    return ParsedRequirement(
        canonical_name=name,
        extras=[],
        specifier=spec,
        marker=None,
        pinned=True,
        raw_line=f"{name}{spec}",
        line_number=0,
    )


@settings(max_examples=300, deadline=None)
@given(spec=specifier_sets(), version=versions())
def test_conflict_iff_specifier_rejects_pinned_version(spec: str, version: str) -> None:
    ev = _evidence()
    metadata = {
        "a": MetadataResult(
            package_name="a",
            version="1.0",
            dependencies=[
                DependencyEdge(
                    source="a", target="b", specifier=spec, marker=None, marker_applies=True, evidence=ev
                )
            ],
            evidence=ev,
        ),
        "b": MetadataResult(package_name="b", version=version, dependencies=[], evidence=ev),
    }
    roots = [_req("a", "==1.0"), _req("b", f"=={version}")]
    graph = build_declared_graph(roots, lambda r: metadata[r.canonical_name])
    conflicts = detect_conflicts(graph)

    satisfied = SpecifierSet(spec).contains(Version(version), prereleases=True)
    if satisfied:
        assert conflicts == []
    else:
        assert len(conflicts) == 1
        c = conflicts[0]
        assert c.requirer == "a"
        assert c.required == "b"
        assert c.specifier == spec
        assert c.pinned_version == Version(version)
        assert c.evidence == ev
