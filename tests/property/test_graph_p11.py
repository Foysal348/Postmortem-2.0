"""
Property-based test for app/graph.py edge inclusion (R3.1, R3.2).

Feature: postmortem, Property 11: Edge inclusion reflects the target environment.
An edge is included iff its marker evaluates true against the fixed target
environment and its extra (if any) was requested. P0 requests no extras, so
extra-guarded edges are always dropped.

**Validates: Requirements 3.1, 3.2**
"""

from datetime import datetime, timezone

from hypothesis import given, settings, strategies as st
from packaging.markers import Marker

from app.graph import TARGET_ENV, build_declared_graph
from app.models import (
    DependencyEdge,
    Evidence,
    EvidenceSource,
    MetadataResult,
    ParsedRequirement,
)

_VERSIONS = ["2.7", "3.0", "3.6", "3.11", "3.12", "3.13", "3.14"]
_OPS = ["<", "<=", ">", ">=", "==", "!="]

_atom = st.one_of(
    st.builds(
        lambda op, v, q: f"python_version {op} {q}{v}{q}",
        st.sampled_from(_OPS),
        st.sampled_from(_VERSIONS),
        st.sampled_from(['"', "'"]),
    ),
    st.builds(
        lambda op, v: f'sys_platform {op} "{v}"',
        st.sampled_from(["==", "!="]),
        st.sampled_from(["linux", "win32", "darwin"]),
    ),
    st.builds(
        lambda op, v: f'platform_machine {op} "{v}"',
        st.sampled_from(["==", "!="]),
        st.sampled_from(["x86_64", "arm64", "aarch64", "AMD64"]),
    ),
    st.builds(
        lambda op, v: f'implementation_name {op} "{v}"',
        st.sampled_from(["==", "!="]),
        st.sampled_from(["cpython", "pypy"]),
    ),
    st.builds(
        lambda op, v: f'os_name {op} "{v}"',
        st.sampled_from(["==", "!="]),
        st.sampled_from(["posix", "nt"]),
    ),
)


@st.composite
def _marker_expr(draw):
    atoms = draw(st.lists(_atom, min_size=1, max_size=4))
    expr = atoms[0]
    for a in atoms[1:]:
        expr = f"({expr}) {draw(st.sampled_from(['and', 'or']))} ({a})"
    return expr


_extra_name = st.sampled_from(["dev", "test", "security", "socks"])


@st.composite
def _edge_marker(draw):
    """Return (marker string or None, guarded_by_extra)."""
    base = draw(st.one_of(st.none(), _marker_expr()))
    if draw(st.booleans()):
        extra = f'extra == "{draw(_extra_name)}"'
        return (f"({base}) and {extra}" if base else extra), True
    return base, False


def _evidence() -> Evidence:
    return Evidence(source=EvidenceSource.PYPI_JSON, url="https://pypi.org/x", fetched_at=datetime.now(timezone.utc))


def _oracle(marker):
    if not marker:
        return True
    return Marker(marker).evaluate({**TARGET_ENV, "extra": ""})


def _build(markers):
    root = ParsedRequirement(
        canonical_name="rootpkg", specifier="==1.0", pinned=True, raw_line="rootpkg==1.0", line_number=0
    )
    ev = _evidence()
    edges = [
        DependencyEdge(
            source="rootpkg",
            target=f"dep{i}",
            specifier=">=1",
            marker=m,
            marker_applies=False,
            evidence=ev,
        )
        for i, m in enumerate(markers)
    ]
    result = MetadataResult(package_name="rootpkg", version="1.0", dependencies=edges, evidence=ev)
    return build_declared_graph([root], lambda _req: result)


@settings(max_examples=200, deadline=None)
@given(st.lists(_edge_marker(), min_size=1, max_size=8))
def test_p11_edge_inclusion_reflects_target_environment(cases):
    markers = [m for m, _ in cases]
    dg = _build(markers)
    for i, (marker, extra_guarded) in enumerate(cases):
        present = dg.graph.has_edge("rootpkg", f"dep{i}")
        if extra_guarded:
            assert not present, f"extra-guarded edge kept: {marker}"
        else:
            assert present == bool(_oracle(marker)), f"marker {marker!r}: present={present}"
        if present:
            assert dg.graph.edges["rootpkg", f"dep{i}"]["edge"].marker == marker


@settings(max_examples=50, deadline=None)
@given(st.sampled_from(["2.7", "3.0", "3.6", "3.11"]), st.sampled_from(["3.13", "3.14", "4.0"]))
def test_p11_result_independent_of_host_interpreter(old, new):
    """Markers are judged against 3.12, whatever Python runs the tests."""
    dg = _build([f'python_version < "{old}"', f'python_version >= "{new}"', 'python_version == "3.12"'])
    assert not dg.graph.has_edge("rootpkg", "dep0")
    assert not dg.graph.has_edge("rootpkg", "dep1")
    assert dg.graph.has_edge("rootpkg", "dep2")
