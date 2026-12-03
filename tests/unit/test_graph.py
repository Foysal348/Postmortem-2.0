"""Unit tests for app/graph.py declared graph builder (R3.1-R3.3, R2.11). No network."""

from datetime import datetime, timezone

from packaging.markers import default_environment

from app.graph import (
    TARGET_ENV,
    build_declared_graph,
    detect_conflicts,
    marker_applies,
    mark_conflicts,
)
from app.models import (
    DependencyEdge,
    Evidence,
    EvidenceSource,
    MetadataResult,
    NodeStatus,
    ParsedRequirement,
)


def req(name: str, spec: str = "", pinned: bool = True) -> ParsedRequirement:
    return ParsedRequirement(
        canonical_name=name, specifier=spec, pinned=pinned, raw_line=f"{name}{spec}", line_number=0
    )


def ev(src=EvidenceSource.PYPI_JSON) -> Evidence:
    return Evidence(source=src, url="https://pypi.org/x", fetched_at=datetime.now(timezone.utc))


def edge(src: str, tgt: str, spec: str = "", marker=None) -> DependencyEdge:
    return DependencyEdge(
        source=src, target=tgt, specifier=spec, marker=marker, marker_applies=True, evidence=ev()
    )


def ok(name: str, version: str, deps=()) -> MetadataResult:
    return MetadataResult(package_name=name, version=version, dependencies=list(deps), evidence=ev())


def unknown(name: str, version: str, reason: str) -> MetadataResult:
    return MetadataResult(
        package_name=name,
        version=version,
        dependencies=[],
        evidence=ev(EvidenceSource.UNKNOWN),
        error=reason,
    )


def lookup_from(table):
    calls = []

    def lookup(r):
        calls.append(r.canonical_name)
        return table[r.canonical_name]

    lookup.calls = calls
    return lookup


def test_target_env_is_cpython_312_linux():
    assert TARGET_ENV["python_version"] == "3.12"
    assert TARGET_ENV["sys_platform"] == "linux"
    assert TARGET_ENV["platform_machine"] == "x86_64"
    assert TARGET_ENV["implementation_name"] == "cpython"
    assert set(default_environment()) <= set(TARGET_ENV)  # nothing falls back to host


def test_markers_use_target_not_host():
    assert marker_applies("python_version >= '3.12'")
    assert not marker_applies("python_version < '3'")
    assert marker_applies("sys_platform == 'linux'")
    assert not marker_applies("sys_platform == 'win32'")
    assert marker_applies(None)


def test_extra_guarded_edges_dropped():
    assert not marker_applies("extra == 'security'")


def test_marker_edges_filtered_and_kept():
    roots = [req("a", "==1.0"), req("b", "==2.0")]
    table = {
        "a": ok(
            "a",
            "1.0",
            [
                edge("a", "b", ">=1"),
                edge("a", "six", ">=1", "python_version < '3'"),
                edge("a", "pytest", "", "extra == 'test'"),
                edge("a", "uvloop", "", "sys_platform == 'linux'"),
            ],
        ),
        "b": ok("b", "2.0"),
    }
    dg = build_declared_graph(roots, lookup_from(table))
    assert set(dg.graph.successors("a")) == {"b", "uvloop"}
    assert "six" not in dg.graph and "pytest" not in dg.graph
    assert all(e.marker_applies for e in dg.edges())


def test_status_assignment_and_unknown_never_healthy():
    roots = [req("ok", "==1.0"), req("bad", "==1.0"), req("loose", ">=1", pinned=False)]
    lk = lookup_from({"ok": ok("ok", "1.0", [edge("ok", "dep", ">=1")]), "bad": unknown("bad", "1.0", "not found on PyPI")})
    dg = build_declared_graph(roots, lk)
    assert dg.node("ok").status == NodeStatus.HEALTHY
    assert dg.node("ok").is_root
    assert str(dg.node("ok").pinned_version) == "1.0"
    assert dg.node("bad").status == NodeStatus.UNKNOWN
    assert dg.node("bad").unknown_reason == "not found on PyPI"
    assert dg.node("loose").status == NodeStatus.UNKNOWN
    assert dg.node("dep").status == NodeStatus.UNKNOWN
    assert not dg.node("dep").is_root
    assert dg.node("dep").unknown_reason
    assert "loose" not in lk.calls  # R2.6: no lookup for unpinned


def test_unknown_root_contributes_no_edges():
    dg = build_declared_graph([req("bad", "==1.0")], lookup_from({"bad": unknown("bad", "1.0", "no wheel")}))
    assert dg.graph.number_of_edges() == 0


def test_pinned_transitive_links_to_manifest_node():
    roots = [req("requests", "==2.19.0"), req("urllib3", "==1.24.1")]
    table = {
        "requests": ok("requests", "2.19.0", [edge("requests", "urllib3", "<1.24,>=1.21.1")]),
        "urllib3": ok("urllib3", "1.24.1"),
    }
    dg = build_declared_graph(roots, lookup_from(table))
    n = dg.node("urllib3")
    assert n.is_root and n.status == NodeStatus.HEALTHY and str(n.pinned_version) == "1.24.1"
    assert dg.graph.edges["requests", "urllib3"]["edge"].specifier == "<1.24,>=1.21.1"


def test_cycle_terminates():
    roots = [req("a", "==1"), req("b", "==1")]
    table = {"a": ok("a", "1", [edge("a", "b")]), "b": ok("b", "1", [edge("b", "a")])}
    dg = build_declared_graph(roots, lookup_from(table))
    assert dg.graph.has_edge("a", "b") and dg.graph.has_edge("b", "a")


def test_parallel_requirement_lines_preserved():
    roots = [req("a", "==1")]
    table = {"a": ok("a", "1", [edge("a", "x", ">=1"), edge("a", "x", "<3", "sys_platform == 'linux'")])}
    dg = build_declared_graph(roots, lookup_from(table))
    assert len(dg.graph.edges["a", "x"]["edges"]) == 2


# ---- Task 6.4: conflict detector (R4.1) ----

def _conflict_graph(table, roots):
    return build_declared_graph(roots, lookup_from(table))


def test_demo_conflict_requests_urllib3():
    roots = [req("requests", "==2.19.0"), req("urllib3", "==1.24.1")]
    table = {
        "requests": ok("requests", "2.19.0", [edge("requests", "urllib3", "<1.24,>=1.21.1")]),
        "urllib3": ok("urllib3", "1.24.1"),
    }
    dg = _conflict_graph(table, roots)
    conflicts = detect_conflicts(dg)
    assert len(conflicts) == 1
    c = conflicts[0]
    assert (c.requirer, c.required, c.specifier) == ("requests", "urllib3", "<1.24,>=1.21.1")
    assert str(c.pinned_version) == "1.24.1"
    assert c.evidence.source == EvidenceSource.PYPI_JSON
    mark_conflicts(dg, conflicts)
    assert dg.node("requests").status == NodeStatus.CONFLICT
    assert dg.node("urllib3").status == NodeStatus.CONFLICT


def test_satisfied_pin_no_conflict():
    roots = [req("a", "==1.0"), req("b", "==1.5")]
    table = {"a": ok("a", "1.0", [edge("a", "b", ">=1,<2")]), "b": ok("b", "1.5")}
    assert detect_conflicts(_conflict_graph(table, roots)) == []


def test_unpinned_and_unknown_targets_no_conflict():
    roots = [req("a", "==1.0"), req("c", ">=1", pinned=False)]
    table = {
        "a": ok("a", "1.0", [edge("a", "b", "<1"), edge("a", "c", "<1")]),
    }
    dg = _conflict_graph(table, roots)
    assert detect_conflicts(dg) == []


def test_every_parallel_edge_is_checked():
    roots = [req("a", "==1.0"), req("b", "==3.0")]
    table = {
        "a": ok("a", "1.0", [edge("a", "b", ">=1", None), edge("a", "b", "<2", "sys_platform == 'linux'")]),
        "b": ok("b", "3.0"),
    }
    conflicts = detect_conflicts(_conflict_graph(table, roots))
    assert [c.specifier for c in conflicts] == ["<2"]


def test_pinned_prerelease_judged_by_specifier():
    roots = [req("a", "==1.0"), req("b", "==2.0rc1")]
    table = {"a": ok("a", "1.0", [edge("a", "b", ">=1")]), "b": ok("b", "2.0rc1")}
    assert detect_conflicts(_conflict_graph(table, roots)) == []


def test_mark_conflicts_never_changes_unknown():
    roots = [req("a", "==1.0"), req("b", "==3.0")]
    table = {"a": ok("a", "1.0", [edge("a", "b", "<2")]), "b": unknown("b", "3.0", "sdist only")}
    dg = _conflict_graph(table, roots)
    conflicts = detect_conflicts(dg)
    assert len(conflicts) == 1
    mark_conflicts(dg, conflicts)
    assert dg.node("b").status == NodeStatus.UNKNOWN
    assert dg.node("a").status == NodeStatus.CONFLICT
