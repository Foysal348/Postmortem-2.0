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
    ecg_state,
    edge_classes,
    edge_kind,
    node_classes,
    node_kind,
    node_assumed,
    node_breath_ms,
    node_marker,
    node_urgent,
    surgery_edge_classes,
    surgery_edge_kind,
    surgery_node_classes,
    surgery_node_kind,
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
  })),
  edges: c.edges.map(([e, byId]) => ({ kind: v.edgeKind(e, byId), classes: v.edgeClasses(c.table, e, byId) })),
  ecg: c.payloads.map((p) => v.ecgState(p)),
  surgeryNodes: c.surgeryNodes.map(([id, r]) => ({
    kind: v.surgeryNodeKind(id, r), classes: v.surgeryNodeClasses(c.table, id, r),
  })),
  surgeryEdges: c.surgeryEdges.map(([e, r]) => ({
    kind: v.surgeryEdgeKind(e, r), classes: v.surgeryEdgeClasses(c.table, e, r),
  })),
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
    }), encoding="utf-8")
    done = subprocess.run(
        [NODE, str(runner), str(VISUAL_JS), str(cases)],
        capture_output=True, text=True, timeout=60, check=False,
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
