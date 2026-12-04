"""
The JS mirror (app/static/js/visual.js) must give the same answers as app/visual.py.

Runs visual.js under Node on the same payload-shaped cases and compares the output
with the Python helpers. Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.visual import (
    SEVERITY_UNKNOWN,
    VISUAL_LANGUAGE,
    after_conflict_state,
    after_edge_classes,
    after_edge_kind,
    after_node_classes,
    after_node_kind,
    after_osv_kind,
    after_osv_text,
    after_overlay_classes,
    after_status_lines,
    after_version,
    ecg_state,
    edge_classes,
    edge_kind,
    node_classes,
    node_kind,
    node_assumed,
    node_breath_ms,
    node_no_wheel,
    node_marker,
    node_urgent,
    severity_text,
    surgery_edge_classes,
    surgery_edge_kind,
    surgery_node_classes,
    surgery_node_kind,
    worst_severity,
)

NODE = shutil.which("node")
VISUAL_JS = Path(__file__).resolve().parents[2] / "app" / "static" / "js" / "visual.js"

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

RUNNER = r"""
const fs = require("fs");
const v = require(process.argv[2]);
const c = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const out = {
  nodes: c.nodes.map(([n, vul]) => ({
    kind: v.nodeKind(n, vul), marker: v.nodeMarker(n, vul), classes: v.nodeClasses(c.table, n, vul),
    breath: v.nodeBreathMs(c.table, n, vul), urgent: v.nodeUrgent(n, vul), assumed: v.nodeAssumed(n),
    noWheel: v.nodeNoWheel(n),
    worst: v.worstSeverity(n, vul), severity: v.severityText(n, vul),
  })),
  edges: c.edges.map(([e, byId]) => ({ kind: v.edgeKind(e, byId), classes: v.edgeClasses(c.table, e, byId) })),
  ecg: c.payloads.map((p) => v.ecgState(p)),
  surgeryNodes: c.surgeryNodes.map(([id, r]) => ({
    kind: v.surgeryNodeKind(id, r), classes: v.surgeryNodeClasses(c.table, id, r),
  })),
  surgeryEdges: c.surgeryEdges.map(([e, r]) => ({
    kind: v.surgeryEdgeKind(e, r), classes: v.surgeryEdgeClasses(c.table, e, r),
  })),
  afterNodes: c.afterNodes.map(([n, r]) => ({
    kind: v.afterNodeKind(n, r), classes: v.afterNodeClasses(c.table, n, r), version: v.afterVersion(n.id, r),
  })),
  afterEdges: c.afterEdges.map(([e, r]) => ({
    kind: v.afterEdgeKind(e, r), classes: v.afterEdgeClasses(c.table, e, r),
  })),
  afterStates: c.afterStates.map(([n, edges, r]) => ({
    conflict: v.afterConflictState(n, edges, r), lines: v.afterStatusLines(c.table, n, edges, r),
    classes: v.afterOverlayClasses(c.table, n, edges, r),
  })),
  afterOsv: c.afterOsv.map((entry) => ({ kind: v.afterOsvKind(entry), text: v.afterOsvText(c.table, entry) })),
};
process.stdout.write(JSON.stringify(out));
"""


def _node(node_id, status, finding_count=0, vulnerable=None):
    return {
        "id": node_id,
        "status": status,
        "finding_count": finding_count,
        "vulnerable": finding_count > 0 if vulnerable is None else vulnerable,
    }


def _vulns(node_id, *labels):
    return {node_id: {"findings": [{"ids": [f"X-{i}"], "severity_label": s} for i, s in enumerate(labels)]}}


def _assumed(node_id, status, finding_count=0, source="assumed-latest"):
    node = _node(node_id, status, finding_count)
    node.update(version_source=source, assumed_spec="")
    return node


NODE_CASES = [
    (_node("a", "healthy"), {}),
    (_node("a", "conflict"), {}),
    (_node("a", "unknown"), {}),
    (_node("a", "vulnerable", 2), _vulns("a", "HIGH", SEVERITY_UNKNOWN)),
    (_node("a", "vulnerable", 2), _vulns("a", SEVERITY_UNKNOWN, SEVERITY_UNKNOWN)),
    (_node("a", "vulnerable", 1), {}),
    (_node("a", "vulnerable", 1), _vulns("a", None)),
    (_node("a", "vulnerable", 1), _vulns("a", "")),
    (_node("a", "vulnerable", 1), _vulns("b", "CRITICAL")),
    (_node("a", "conflict", 13), _vulns("a", "HIGH")),
    (_node("a", "conflict", 1), _vulns("a", SEVERITY_UNKNOWN)),
    (_node("a", "conflict", 0, vulnerable=True), {}),
    (_node("a", "unknown", 2), _vulns("a", "LOW")),
    (_node("a", "unknown", 2), {}),
    (_node("a", "healthy", 3), _vulns("a", "HIGH")),
    (_node("a", "pending"), {}),
    (_node("a", "HEALTHY"), {}),
    (_node("a", ""), {}),
    ({"id": "a"}, {}),
    (_node("constructor", "vulnerable", 1), {}),
    (_node("constructor", "conflict", 1), _vulns("constructor", "HIGH")),
    (_node("a", "vulnerable", 3), _vulns("a", "LOW", "CRITICAL", SEVERITY_UNKNOWN)),
    (_node("a", "vulnerable", 1), _vulns("a", "MODERATE")),
    (_node("a", "vulnerable", 1), _vulns("a", "MEDIUM")),
    (_node("a", "vulnerable", 1), _vulns("a", "LOW")),
    (_node("a", "vulnerable", 1), _vulns("a", "weird")),
    (_node("a", "conflict", 1), _vulns("a", "CRITICAL")),
    (_node("a", "conflict", 1), _vulns("a", "LOW")),
    (_node("a", "unknown", 1), _vulns("a", "CRITICAL")),
    # Assumed versions (R10.2, R10.4)
    (_node("a", "unpinned-ok"), {}),
    (_assumed("a", "unpinned-ok"), {}),
    (_assumed("a", "vulnerable", 1), _vulns("a", "HIGH")),
    (_assumed("a", "vulnerable", 1), _vulns("a", SEVERITY_UNKNOWN)),
    (_assumed("a", "conflict"), {}),
    (_assumed("a", "conflict", 2), _vulns("a", "CRITICAL")),
    (_assumed("a", "unknown"), {}),
    (_assumed("a", "unknown", 1), _vulns("a", "LOW")),
    (_assumed("a", "unpinned-ok", source="pinned"), {}),
    (_assumed("a", "unpinned-ok", source=None), {}),
    # No wheel for the target (R2.13): only an exact false gives the marker.
    ({**_node("a", "conflict"), "target_wheel": False}, {}),
    ({**_node("a", "healthy"), "target_wheel": False}, {}),
    ({**_node("a", "vulnerable", 1), "target_wheel": False}, _vulns("a", "HIGH")),
    ({**_node("a", "unknown", 1), "target_wheel": False}, _vulns("a", "LOW")),
    ({**_node("a", "healthy"), "target_wheel": True}, {}),
    ({**_node("a", "healthy"), "target_wheel": None}, {}),
    ({**_node("a", "healthy"), "target_wheel": 0}, {}),
    ({**_node("a", "healthy"), "target_wheel": "false"}, {}),
]


def _edge(target="b", conflict=None):
    edge = {"source": "a", "target": target, "specifier": ">=1"}
    if conflict is not None:
        edge["conflict"] = conflict
    return edge


EDGE_CASES = [
    (_edge(conflict=True), {}),
    (_edge(conflict=False), {}),
    (_edge(), {}),
    (_edge(conflict="true"), {}),
    (_edge(conflict=1), {}),
    (_edge(conflict=False), {"b": _node("b", "unknown")}),
    (_edge(conflict=True), {"b": _node("b", "unknown")}),
    (_edge(conflict=False), {"b": _node("b", "pending")}),
    (_edge(conflict=False), {"b": _node("b", "vulnerable", 1)}),
    (_edge(target="ghost", conflict=False), {}),
    (_edge(target="constructor", conflict=False), {}),
    (_edge(target="tostring", conflict=False), {"b": _node("b", "unknown")}),
    (_edge(conflict=False), {"b": _assumed("b", "unpinned-ok")}),
    (_edge(conflict=False), {"b": _assumed("b", "unknown")}),
]

PAYLOAD_CASES = [
    None,
    {},
    {"nodes": []},
    {"nodes": [_node("a", "healthy"), _node("b", "healthy")], "conflicts": []},
    {"nodes": [_node("a", "healthy"), _node("b", "unknown")], "conflicts": []},
    {"nodes": [_node("a", "unknown", 2)], "conflicts": []},
    {"nodes": [_node("a", "vulnerable", 1), _node("b", "unknown")], "conflicts": []},
    {"nodes": [_node("a", "healthy")], "conflicts": [{"requirer": "a", "required": "b"}]},
    {"nodes": [_node("a", "conflict")], "conflicts": []},
    {"nodes": [_node("a", "pending")], "conflicts": []},
    {"nodes": [_node("a", "healthy"), _assumed("b", "unpinned-ok")], "conflicts": []},
    {"nodes": [_assumed("a", "unpinned-ok"), _assumed("b", "vulnerable", 1)], "conflicts": []},
    {"nodes": [_assumed("a", "conflict")], "conflicts": []},
]


RESULT = {
    "package": "p",
    "impacted": [{"package": "both"}, {"package": "dep"}, None, {"package": 5}],
    "orphaned": ["both", "lonely", "p"],
}
SURGERY_NODE_CASES = [
    ("p", RESULT), ("both", RESULT), ("dep", RESULT), ("lonely", RESULT), ("x", RESULT),
    ("p", None), ("p", {}), ("p", {"package": None}),
    ("requests", {"package": "p", "impacted": "requests", "orphaned": "lonely"}),
    ("lonely", {"package": "p", "impacted": "requests", "orphaned": "lonely"}),
]
SURGERY_EDGE_CASES = [
    ({"source": "p", "target": "q"}, RESULT),
    ({"source": "q", "target": "p"}, RESULT),
    ({"source": "p", "target": "p"}, RESULT),
    ({"source": "a", "target": "b"}, RESULT),
    ({"source": "a", "target": "b"}, None),
]

# Shaped like POST /api/patients/{id}/operations responses (R7.7).
PASS = {"resolution": {"ok": True, "resolved": {"requests": "2.19.0", "urllib3": "1.23", "constructor": "1.0"}}}
NO_OVERLAY = [None, {}, {"resolution": None}, {"resolution": {"ok": False, "resolved": None}},
              {"resolution": {"ok": False, "inconclusive": True, "resolved": None}},
              {"resolution": {"ok": "true", "resolved": {"urllib3": "1.23"}}},
              {"resolution": {"ok": True, "resolved": {}}}, {"resolution": {"ok": True, "resolved": ["urllib3"]}},
              {"resolution": {"ok": True, "resolved": {"urllib3": 1.23}}}]
AFTER_NODE_CASES = [
    ({"id": "urllib3", "version": "1.24.1"}, PASS),
    ({"id": "urllib3", "version": "1.23"}, PASS),
    ({"id": "urllib3"}, PASS),
    ({"id": "flask", "version": "0.12.2"}, PASS),
    ({"id": "constructor", "version": "1.0"}, PASS),
    ({"id": "tostring", "version": "1.0"}, PASS),
    ({"id": None, "version": "1.0"}, PASS),
] + [({"id": "urllib3", "version": "1.24.1"}, r) for r in NO_OVERLAY]
AFTER_EDGE_CASES = [
    ({"source": "requests", "target": "urllib3", "conflict": True}, PASS),
    ({"source": "requests", "target": "urllib3", "conflict": False}, PASS),
    ({"source": "requests", "target": "urllib3"}, PASS),
    ({"source": "requests", "target": "urllib3", "conflict": "true"}, PASS),
    ({"source": "flask", "target": "urllib3", "conflict": True}, PASS),
    ({"source": "requests", "target": "chardet", "conflict": False}, PASS),
] + [({"source": "requests", "target": "urllib3", "conflict": True}, r) for r in NO_OVERLAY]

# R7.8: the after state of an organ, from a Plan C-like passing response with osv_after.
OSV_AFTER_CASES = [
    {"dedup_count": 2, "is_unknown": False, "worst_severity": "HIGH"},
    {"dedup_count": 1, "is_unknown": False, "worst_severity": "MODERATE"},
    {"dedup_count": 3, "is_unknown": False, "worst_severity": None},
    {"dedup_count": 3, "is_unknown": False},
    {"dedup_count": 2, "is_unknown": False, "worst_severity": "BOGUS"},
    {"dedup_count": 0, "is_unknown": False, "worst_severity": None},
    {"dedup_count": None, "is_unknown": True, "worst_severity": None},
    {"dedup_count": 2, "is_unknown": True},
    {"dedup_count": -1},
    {"dedup_count": True},
    {"dedup_count": "2"},
    {},
    None,
]
PASS_C = {"resolution": {"ok": True, "resolved": {"requests": "2.34.2", "urllib3": "2.8.0", "flask": "3.1.3",
                                                  "chardet": "3.0.4", "markupsafe": "3.0.4", "solo": "1.0"}},
          "osv_after": {"requests": {"dedup_count": 2, "is_unknown": False, "worst_severity": "HIGH"},
                        "urllib3": {"dedup_count": 0, "is_unknown": False, "worst_severity": None},
                        "flask": {"dedup_count": 0, "is_unknown": False, "worst_severity": None},
                        "chardet": {"dedup_count": 0, "is_unknown": False, "worst_severity": None},
                        "markupsafe": {"dedup_count": None, "is_unknown": True, "worst_severity": None},
                        "solo": {"dedup_count": 0, "is_unknown": False, "worst_severity": None}}}
EDGES_C = [{"source": "requests", "target": "urllib3", "conflict": True},
           {"source": "requests", "target": "chardet", "conflict": False},
           {"source": "gone", "target": "solo", "conflict": True}]
AFTER_STATE_CASES = [
    (_node("requests", "conflict") | {"version": "2.19.0"}, EDGES_C, PASS_C),
    (_node("urllib3", "conflict") | {"version": "1.24.1"}, EDGES_C, PASS_C),
    (_node("urllib3", "conflict") | {"version": "2.8.0"}, EDGES_C, PASS_C),
    (_node("solo", "conflict") | {"version": "1.0"}, EDGES_C, PASS_C),
    (_node("solo", "conflict") | {"version": "0.9"}, EDGES_C, PASS_C),
    (_node("urllib3", "conflict") | {"version": "1.24.1"}, [], PASS_C),
    (_node("flask", "vulnerable", 4) | {"version": "0.12.2"}, EDGES_C, PASS_C),
    (_node("markupsafe", "unknown") | {"version": "1.0"}, EDGES_C, PASS_C),
    (_node("chardet", "healthy") | {"version": "3.0.4"}, EDGES_C, PASS_C),
    (_node("gone", "vulnerable", 1) | {"version": "1.0"}, EDGES_C, PASS_C),
    (_node("flask", "vulnerable", 4) | {"version": "0.12.2"}, EDGES_C, {**PASS_C, "osv_after": None}),
    (_node("flask", "vulnerable", 4) | {"version": "0.12.2"}, EDGES_C, {**PASS_C, "osv_after": ["flask"]}),
    (_node("constructor", "healthy") | {"version": "0.1"}, None, {**PASS, "osv_after": {}}),
] + [(_node("urllib3", "conflict") | {"version": "1.24.1"}, EDGES_C, r) for r in NO_OVERLAY]


@pytest.fixture(scope="module")
def js_results(tmp_path_factory):
    work = tmp_path_factory.mktemp("visual_js")
    runner = work / "runner.js"
    runner.write_text(RUNNER, encoding="utf-8")
    cases = work / "cases.json"
    cases.write_text(json.dumps({
        "table": VISUAL_LANGUAGE,
        "nodes": [list(c) for c in NODE_CASES],
        "edges": [list(c) for c in EDGE_CASES],
        "payloads": PAYLOAD_CASES,
        "surgeryNodes": [list(c) for c in SURGERY_NODE_CASES],
        "surgeryEdges": [list(c) for c in SURGERY_EDGE_CASES],
        "afterNodes": [list(c) for c in AFTER_NODE_CASES],
        "afterEdges": [list(c) for c in AFTER_EDGE_CASES],
        "afterStates": [list(c) for c in AFTER_STATE_CASES],
        "afterOsv": OSV_AFTER_CASES,
    }), encoding="utf-8")
    done = subprocess.run(
        [NODE, str(runner), str(VISUAL_JS), str(cases)],
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("index", range(len(NODE_CASES)))
def test_node_rules_match_python(js_results, index):
    node, vulns = NODE_CASES[index]
    assert js_results["nodes"][index] == {
        "kind": node_kind(node, vulns),
        "marker": node_marker(node, vulns),
        "classes": node_classes(node, vulns),
        "breath": node_breath_ms(node, vulns),
        "urgent": node_urgent(node, vulns),
        "assumed": node_assumed(node),
        "noWheel": node_no_wheel(node),
        "worst": worst_severity(node, vulns),
        "severity": severity_text(node, vulns),
    }


@pytest.mark.parametrize("index", range(len(EDGE_CASES)))
def test_edge_rules_match_python(js_results, index):
    edge, nodes_by_id = EDGE_CASES[index]
    assert js_results["edges"][index] == {
        "kind": edge_kind(edge, nodes_by_id),
        "classes": edge_classes(edge, nodes_by_id),
    }


@pytest.mark.parametrize("index", range(len(PAYLOAD_CASES)))
def test_ecg_rules_match_python(js_results, index):
    assert js_results["ecg"][index] == ecg_state(PAYLOAD_CASES[index])

@pytest.mark.parametrize("index", range(len(SURGERY_NODE_CASES)))
def test_surgery_node_rules_match_python(js_results, index):
    node_id, result = SURGERY_NODE_CASES[index]
    assert js_results["surgeryNodes"][index] == {
        "kind": surgery_node_kind(node_id, result),
        "classes": surgery_node_classes(node_id, result),
    }


@pytest.mark.parametrize("index", range(len(SURGERY_EDGE_CASES)))
def test_surgery_edge_rules_match_python(js_results, index):
    edge, result = SURGERY_EDGE_CASES[index]
    assert js_results["surgeryEdges"][index] == {
        "kind": surgery_edge_kind(edge, result),
        "classes": surgery_edge_classes(edge, result),
    }


@pytest.mark.parametrize("index", range(len(AFTER_NODE_CASES)))
def test_after_node_rules_match_python(js_results, index):
    """**Validates: Requirements 7.7**"""
    node, response = AFTER_NODE_CASES[index]
    assert js_results["afterNodes"][index] == {
        "kind": after_node_kind(node, response),
        "classes": after_node_classes(node, response),
        "version": after_version(node["id"], response),
    }


@pytest.mark.parametrize("index", range(len(AFTER_EDGE_CASES)))
def test_after_edge_rules_match_python(js_results, index):
    """**Validates: Requirements 7.7**"""
    edge, response = AFTER_EDGE_CASES[index]
    assert js_results["afterEdges"][index] == {
        "kind": after_edge_kind(edge, response),
        "classes": after_edge_classes(edge, response),
    }


@pytest.mark.parametrize("index", range(len(AFTER_STATE_CASES)))
def test_after_state_rules_match_python(js_results, index):
    """**Validates: Requirements 7.8**"""
    node, edges, response = AFTER_STATE_CASES[index]
    assert js_results["afterStates"][index] == {
        "conflict": after_conflict_state(node, edges, response),
        "lines": after_status_lines(node, edges, response),
        "classes": after_overlay_classes(node, edges, response),
    }


@pytest.mark.parametrize("index", range(len(OSV_AFTER_CASES)))
def test_after_osv_text_matches_python(js_results, index):
    """**Validates: Requirements 7.8**"""
    entry = OSV_AFTER_CASES[index]
    assert js_results["afterOsv"][index] == {"kind": after_osv_kind(entry), "text": after_osv_text(entry)}
