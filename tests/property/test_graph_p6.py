"""
Property test P6 for app/graph.py.

Feature: postmortem, Property 6: an Unknown node never receives a healthy status.

**Validates: Requirements 1.6, 2.11, 3.3**
"""

from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given, settings, strategies as st

from app.graph import build_declared_graph
from app.models import (
    DependencyEdge,
    Evidence,
    EvidenceSource,
    MetadataResult,
    NodeStatus,
    ParsedRequirement,
)

POOL = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta"]
OUTSIDE = ["outside-one", "outside-two", "outside-three"]
FAILURES = [
    "not found on PyPI",
    "PyPI timeout",
    "PyPI unreachable",
    "No wheel found on PyPI",
]

_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _evidence(source: EvidenceSource = EvidenceSource.PYPI_JSON) -> Evidence:
    return Evidence(source=source, url="https://pypi.org/pypi/x/1.0/json", fetched_at=_NOW)


def _req(name: str, pinned: bool) -> ParsedRequirement:
    spec = "==1.0" if pinned else ">=1.0"
    return ParsedRequirement(
        canonical_name=name,
        extras=[],
        specifier=spec,
        marker=None,
        pinned=pinned,
        raw_line=f"{name}{spec}",
        line_number=0,
    )


@st.composite
def scenarios(draw):
    names = draw(st.lists(st.sampled_from(POOL), min_size=1, max_size=len(POOL), unique=True))
    roots = []
    outcomes: dict[str, tuple[str | None, list[str]]] = {}
    for n in names:
        pinned = draw(st.booleans())
        roots.append(_req(n, pinned))
        if pinned:
            failure = draw(st.one_of(st.none(), st.sampled_from(FAILURES)))
            deps = draw(st.lists(st.sampled_from(POOL + OUTSIDE), max_size=5))
            outcomes[n] = (failure, deps)
    return roots, outcomes


@settings(max_examples=200, deadline=None)
@given(scenarios())
def test_unknown_node_never_healthy(scenario):
    roots, outcomes = scenario

    def lookup(req: ParsedRequirement) -> MetadataResult:
        failure, deps = outcomes[req.canonical_name]
        if failure is not None:
            return MetadataResult(
                package_name=req.canonical_name,
                version="1.0",
                dependencies=[],
                evidence=_evidence(EvidenceSource.UNKNOWN),
                error=failure,
            )
        return MetadataResult(
            package_name=req.canonical_name,
            version="1.0",
            dependencies=[
                DependencyEdge(
                    source=req.canonical_name,
                    target=d,
                    specifier=">=0.1",
                    marker=None,
                    marker_applies=True,
                    evidence=_evidence(),
                )
                for d in deps
            ],
            evidence=_evidence(),
        )

    dg = build_declared_graph(roots, lookup)

    root_pinned = {r.canonical_name: r.pinned for r in roots}
    expected_unknown: set[str] = set()
    for name in dg.graph.nodes:
        if name not in root_pinned:
            expected_unknown.add(name)  # unpinned, not-in-manifest transitive
        elif not root_pinned[name]:
            expected_unknown.add(name)  # unpinned root
        elif outcomes[name][0] is not None:
            expected_unknown.add(name)  # failed lookup

    for name in expected_unknown:
        node = dg.node(name)
        assert node.status == NodeStatus.UNKNOWN, (name, node.status)
        assert node.status != NodeStatus.HEALTHY
        assert node.unknown_reason

    # Contrapositive: anything HEALTHY must be a pinned root with recovered metadata.
    for node in dg.nodes():
        if node.status == NodeStatus.HEALTHY:
            assert node.canonical_name not in expected_unknown
