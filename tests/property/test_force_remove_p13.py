"""
Property test P13 for app/graph.py force_remove.

Feature: postmortem, Property 13: force-remove impact is marked incomplete when
Unknown nodes are involved.

For any force-remove of package P, the result is incomplete iff at least one node in
involved(P) is Unknown, where
    involved(P) = direct dependents of P (P excluded on a self-loop)
                  | descendants of P | {P}
P itself counts: an Unknown P has unknown dependencies, so its subtree is unknown.

**Validates: Requirements 6.3**
"""

from __future__ import annotations

from datetime import datetime, timezone

import networkx as nx
from hypothesis import given, settings, strategies as st

from app.graph import DeclaredGraph, force_remove
from app.models import DependencyEdge, Evidence, EvidenceSource, NodeStatus, PackageNode

POOL = [f"pkg-{c}" for c in "abcdefghijkl"]  # already canonical (PEP 503)
_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
_EVIDENCE = Evidence(source=EvidenceSource.PYPI_JSON, url="https://pypi.org/pypi/x/1.0/json", fetched_at=_NOW)

# UNKNOWN is drawn about half the time; the other statuses share the rest.
STATUSES = st.one_of(
    st.just(NodeStatus.UNKNOWN),
    st.sampled_from([NodeStatus.HEALTHY, NodeStatus.CONFLICT, NodeStatus.VULNERABLE, NodeStatus.UNKNOWN]),
)


def _node(name: str, status: NodeStatus, is_root: bool) -> PackageNode:
    return PackageNode(
        id=name,
        canonical_name=name,
        requested_spec="==1.0",
        pinned=True,
        pinned_version="1.0",
        is_root=is_root,
        status=status,
        unknown_reason="no metadata" if status == NodeStatus.UNKNOWN else None,
        evidence=_EVIDENCE,
    )


def _make_graph(names: list[str], edges: list[tuple[str, str]], statuses: dict[str, NodeStatus], roots: list[str]) -> DeclaredGraph:
    dg = DeclaredGraph()
    dg.roots = list(roots)
    for n in names:
        dg.graph.add_node(n, node=_node(n, statuses[n], n in roots))
    for a, b in edges:
        e = DependencyEdge(source=a, target=b, specifier=">=0.1", marker=None, marker_applies=True, evidence=_EVIDENCE)
        dg.graph.add_edge(a, b, edge=e, edges=[e])
    return dg


@st.composite
def scenarios(draw):
    names = draw(st.lists(st.sampled_from(POOL), min_size=1, max_size=12, unique=True))
    pairs = st.tuples(st.sampled_from(names), st.sampled_from(names))  # self-loops and cycles allowed
    edges = draw(st.lists(pairs, max_size=30, unique=True))
    statuses = {n: draw(STATUSES) for n in names}
    roots = draw(st.lists(st.sampled_from(names), max_size=len(names), unique=True))
    p = draw(st.sampled_from(names))
    return names, edges, statuses, roots, p


def _oracle_involved(edges: list[tuple[str, str]], p: str) -> set[str]:
    """Independent computation of involved(P) from the raw edge list (plain BFS)."""
    children: dict[str, set[str]] = {}
    for a, b in edges:
        children.setdefault(a, set()).add(b)
    dependents = {a for a, b in edges if b == p and a != p}
    seen: set[str] = set()
    frontier = list(children.get(p, ()))
    while frontier:
        x = frontier.pop()
        if x in seen:
            continue
        seen.add(x)
        frontier.extend(children.get(x, ()))
    return dependents | seen | {p}


@settings(max_examples=300, deadline=None)
@given(scenarios())
def test_incomplete_iff_unknown_involved(scenario):
    names, edges, statuses, roots, p = scenario
    dg = _make_graph(names, edges, statuses, roots)

    result = force_remove(dg, p)

    involved = _oracle_involved(edges, p)
    oracle_unknown = {n for n in involved if statuses[n] == NodeStatus.UNKNOWN}

    assert result.incomplete == bool(oracle_unknown)
    assert set(result.unknown_involved) == oracle_unknown
    assert result.unknown_involved == sorted(result.unknown_involved)

    # Unknown nodes outside involved(P) never appear and never cause incompleteness.
    outside_unknown = {n for n in names if n not in involved and statuses[n] == NodeStatus.UNKNOWN}
    assert outside_unknown.isdisjoint(result.unknown_involved)
    if not oracle_unknown:
        assert result.incomplete is False

    # Making every outside node Unknown changes nothing.
    flooded = {n: (NodeStatus.UNKNOWN if n not in involved else s) for n, s in statuses.items()}
    flooded_result = force_remove(_make_graph(names, edges, flooded, roots), p)
    assert flooded_result.incomplete == result.incomplete
    assert flooded_result.unknown_involved == result.unknown_involved

    # The input graph is not mutated.
    assert set(dg.graph.nodes) == set(names)


@settings(max_examples=200, deadline=None)
@given(scenarios(), st.data())
def test_unknown_in_impact_set_marks_incomplete(scenario, data):
    """Generator forces at least one Unknown node into involved(P)."""
    names, edges, statuses, roots, p = scenario
    involved = sorted(_oracle_involved(edges, p))
    target = data.draw(st.sampled_from(involved))
    statuses = {**statuses, target: NodeStatus.UNKNOWN}

    result = force_remove(_make_graph(names, edges, statuses, roots), p)

    assert result.incomplete is True
    assert target in result.unknown_involved


def test_unknown_p_alone_is_incomplete():
    """P with no dependents and no dependencies still counts: an Unknown P is incomplete."""
    dg = _make_graph(["pkg-a", "pkg-b"], [], {"pkg-a": NodeStatus.UNKNOWN, "pkg-b": NodeStatus.UNKNOWN}, ["pkg-a", "pkg-b"])
    result = force_remove(dg, "pkg-a")
    assert result.incomplete is True
    assert result.unknown_involved == ["pkg-a"]


def test_networkx_descendants_agree_with_oracle():
    """Sanity check of the oracle on a cycle with a self-loop."""
    edges = [("pkg-a", "pkg-b"), ("pkg-b", "pkg-c"), ("pkg-c", "pkg-a"), ("pkg-a", "pkg-a"), ("pkg-d", "pkg-a")]
    g = nx.DiGraph(edges)
    expected = set(nx.descendants(g, "pkg-a")) | {"pkg-d", "pkg-a"}
    assert _oracle_involved(edges, "pkg-a") == expected
