"""Unit tests for app/graph.py force_remove (R6.1-R6.3). No network."""

from datetime import datetime, timezone

import networkx as nx
import pytest

from app.graph import (
    DeclaredGraph,
    PackageNotInGraph,
    build_declared_graph,
    detect_conflicts,
    force_remove,
    mark_conflicts,
)
from app.models import (
    DependencyEdge,
    Evidence,
    EvidenceSource,
    MetadataResult,
    NodeStatus,
    PackageNode,
    ParsedRequirement,
)

_NOW = datetime(2026, 11, 23, tzinfo=timezone.utc)


def req(name: str, spec: str) -> ParsedRequirement:
    return ParsedRequirement(
        canonical_name=name, specifier=spec, pinned=spec.startswith("=="), raw_line=f"{name}{spec}", line_number=0
    )


def ev(src=EvidenceSource.PYPI_JSON, url="https://pypi.org/x") -> Evidence:
    return Evidence(source=src, url=url, fetched_at=_NOW)


def edge(src: str, tgt: str, spec: str = "", marker=None, src_kind=EvidenceSource.PYPI_JSON) -> DependencyEdge:
    return DependencyEdge(
        source=src, target=tgt, specifier=spec, marker=marker, marker_applies=True, evidence=ev(src_kind)
    )


def ok(name, version, deps=(), src=EvidenceSource.PYPI_JSON) -> MetadataResult:
    return MetadataResult(package_name=name, version=version, dependencies=list(deps), evidence=ev(src))


def unknown(name, version, reason) -> MetadataResult:
    return MetadataResult(
        package_name=name, version=version, dependencies=[], evidence=ev(EvidenceSource.UNKNOWN, None), error=reason
    )


def demo_graph() -> DeclaredGraph:
    """samples/legacy_flask_requests.txt with metadata shaped like the 23 Nov 2026 probe."""
    W = EvidenceSource.WHEEL_METADATA
    roots = [
        req("flask", "==0.12.2"),
        req("werkzeug", "==0.14.1"),
        req("jinja2", "==2.10"),
        req("markupsafe", "==1.0"),
        req("itsdangerous", "==0.24"),
        req("click", "==6.7"),
        req("requests", "==2.19.0"),
        req("urllib3", "==1.24.1"),
        req("certifi", "==2018.4.16"),
        req("chardet", "==3.0.4"),
        req("idna", "==2.6"),
    ]
    table = {
        # flask 0.12.2: empty requires_dist in PyPI JSON, recovered from wheel METADATA
        "flask": ok(
            "flask",
            "0.12.2",
            [
                edge("flask", "werkzeug", ">=0.7", src_kind=W),
                edge("flask", "jinja2", ">=2.4", src_kind=W),
                edge("flask", "itsdangerous", ">=0.21", src_kind=W),
                edge("flask", "click", ">=2.0", src_kind=W),
            ],
            src=W,
        ),
        "werkzeug": ok("werkzeug", "0.14.1", [edge("werkzeug", "pytest", "", "extra == 'dev'")]),
        "jinja2": ok(
            "jinja2",
            "2.10",
            [edge("jinja2", "markupsafe", ">=0.23"), edge("jinja2", "babel", ">=0.8", "extra == 'i18n'")],
        ),
        "markupsafe": unknown("markupsafe", "1.0", "no wheel (sdist only)"),
        "itsdangerous": unknown("itsdangerous", "0.24", "no wheel (sdist only)"),
        "click": ok("click", "6.7"),
        "requests": ok(
            "requests",
            "2.19.0",
            [
                edge("requests", "chardet", "<3.1.0,>=3.0.2"),
                edge("requests", "idna", "<2.8,>=2.5"),
                edge("requests", "urllib3", "<1.24,>=1.21.1"),
                edge("requests", "certifi", ">=2017.4.17"),
                edge("requests", "pyopenssl", ">=0.14", "extra == 'security'"),
            ],
        ),
        "urllib3": ok("urllib3", "1.24.1", [edge("urllib3", "pysocks", "", "extra == 'socks'")]),
        "certifi": ok("certifi", "2018.4.16"),
        "chardet": ok("chardet", "3.0.4"),
        "idna": ok("idna", "2.6"),
    }
    dg = build_declared_graph(roots, lambda r: table[r.canonical_name])
    mark_conflicts(dg, detect_conflicts(dg))
    return dg


def _snapshot(dg: DeclaredGraph):
    return (
        sorted(dg.graph.nodes),
        sorted(dg.graph.edges),
        list(dg.roots),
        {n.id: n.status for n in dg.nodes()},
    )


def test_demo_urllib3_impacts_exactly_requests():
    dg = demo_graph()
    res = force_remove(dg, "urllib3")
    assert res.package == "urllib3"
    assert [i.package for i in res.impacted] == ["requests"]
    hit = res.impacted[0]
    assert hit.specifier == "<1.24,>=1.21.1"
    assert hit.evidence.source == EvidenceSource.PYPI_JSON
    assert res.retained_shared == [] and res.orphaned == []
    assert "urllib3" not in res.remaining and len(res.remaining) == dg.graph.number_of_nodes() - 1
    # requests is CONFLICT (not Unknown), urllib3 has no applicable deps: impact is complete.
    assert res.incomplete is False and res.unknown_involved == []
    assert "not a resolver run" in res.label


def test_force_remove_does_not_mutate_graph():
    dg = demo_graph()
    before = _snapshot(dg)
    force_remove(dg, "flask")
    force_remove(dg, "urllib3")
    assert _snapshot(dg) == before


def test_shared_dep_markupsafe_via_jinja2_is_incomplete():
    dg = demo_graph()
    res = force_remove(dg, "MarkupSafe")  # canonicalized
    assert res.package == "markupsafe"
    assert [i.package for i in res.impacted] == ["jinja2"]
    assert res.impacted[0].specifier == ">=0.23"
    # markupsafe 1.0 is sdist-only: its own dependencies are Unknown (R6.3)
    assert res.incomplete is True
    assert res.unknown_involved == ["markupsafe"]


def test_demo_flask_retains_shared_roots_and_flags_unknowns():
    dg = demo_graph()
    res = force_remove(dg, "Flask")
    assert res.impacted == []  # nothing declares flask
    # every flask dependency is also a manifest root, so nothing is orphaned (R6.2)
    assert res.retained_shared == ["click", "itsdangerous", "jinja2", "markupsafe", "werkzeug"]
    assert res.orphaned == []
    assert res.incomplete is True
    assert res.unknown_involved == ["itsdangerous", "markupsafe"]


def _manual_graph(nodes: dict[str, NodeStatus], edges: list[tuple[str, str]], roots: list[str]) -> DeclaredGraph:
    g = nx.DiGraph()
    for name, status in nodes.items():
        g.add_node(
            name,
            node=PackageNode(
                id=name,
                canonical_name=name,
                requested_spec="",
                pinned=False,
                is_root=name in roots,
                status=status,
                unknown_reason="x" if status == NodeStatus.UNKNOWN else None,
            ),
        )
    for a, b in edges:
        e = edge(a, b, ">=1")
        g.add_edge(a, b, edge=e, edges=[e])
    return DeclaredGraph(graph=g, roots=list(roots))


H, U = NodeStatus.HEALTHY, NodeStatus.UNKNOWN


def test_removing_root_keeps_shared_and_reports_orphans():
    dg = _manual_graph(
        {"a": H, "b": H, "s": H, "x": H, "y": H},
        [("a", "s"), ("b", "s"), ("a", "x"), ("x", "y"), ("s", "y")],
        ["a", "b"],
    )
    res = force_remove(dg, "a")
    assert res.impacted == []
    assert res.retained_shared == ["s", "y"]  # y still reached via b -> s -> y
    assert res.orphaned == ["x"]
    assert res.remaining == ["b", "s", "x", "y"]  # only P is removed
    assert res.incomplete is False


def test_unknown_dependent_or_subtree_marks_incomplete():
    dg = _manual_graph(
        {"a": U, "p": H, "d": H, "leaf": U},
        [("a", "p"), ("p", "d"), ("d", "leaf")],
        ["a"],
    )
    res = force_remove(dg, "p")
    assert [i.package for i in res.impacted] == ["a"]
    assert res.incomplete is True
    assert res.unknown_involved == ["a", "leaf"]
    assert res.orphaned == ["d", "leaf"]


def test_unknown_outside_impact_does_not_mark_incomplete():
    dg = _manual_graph({"a": H, "p": H, "other": U}, [("a", "p")], ["a", "other"])
    res = force_remove(dg, "p")
    assert res.incomplete is False and res.unknown_involved == []


def test_cycles_and_self_loops_terminate():
    dg = _manual_graph(
        {"r": H, "p": H, "q": H},
        [("r", "p"), ("p", "q"), ("q", "p"), ("p", "p")],
        ["r"],
    )
    res = force_remove(dg, "p")
    assert [i.package for i in res.impacted] == ["q", "r"]  # p's self-loop does not impact p
    assert res.orphaned == ["q"]
    assert res.retained_shared == []


def test_unknown_package_raises_not_in_graph():
    dg = demo_graph()
    with pytest.raises(PackageNotInGraph) as exc:
        force_remove(dg, "Not_A-Package")
    assert isinstance(exc.value, KeyError)
    assert exc.value.package == "not-a-package"
