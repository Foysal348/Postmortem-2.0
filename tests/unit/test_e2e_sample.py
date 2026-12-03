"""
End-to-end test with the demo patient (task 12.4).

Uploads samples/legacy_flask_requests.txt through the real app, with PyPI, wheel and
OSV answered from the recorded fixtures in test_api.py (no live network), then checks:
- validation: 11 pinned requirements, no errors;
- the declared graph: the known conflict (requests 2.19.0 requires urllib3<1.24 while
  the manifest pins urllib3 1.24.1), the Unknown organs, the extras that are dropped;
- the evidence the drawer shows: sources, URLs, OSV ids, severity and its source, the
  "no OSV record does not mean safe" label;
- the visual classes the page renders, from app/visual.py and, under Node, from the
  JS mirror static/js/visual.js on the very same payload;
- force remove of urllib3 and its what-if classes;
- the organ-map geometry (static/js/layout.js under Node) for this payload.

Requirements: R1.1-R1.6, R2.1-R2.4, R3.1-R3.3, R4.1-R4.2, R9.1.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from app.cache import Cache
from app.main import SAMPLE_PATH, create_app
from app.visual import (
    VISUAL_LANGUAGE,
    ecg_state,
    edge_classes,
    node_classes,
    node_assumed,
    node_kind,
    node_marker,
    severity_text,
    surgery_edge_classes,
    surgery_node_classes,
)
from tests.unit.test_api import make_handler

NODE = shutil.which("node")
JS = Path(__file__).resolve().parents[2] / "app" / "static" / "js"
needs_node = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

EXPECTED_NODE_CLASSES = {
    "requests": ["node-conflict", "has-findings"],
    "urllib3": ["node-conflict", "has-findings", "sev-unknown"],
    "jinja2": ["node-vuln"],
    "markupsafe": ["node-unknown"],
    "itsdangerous": ["node-unknown"],
    "flask": ["node-healthy"],
    "werkzeug": ["node-healthy"],
    "click": ["node-healthy"],
    "certifi": ["node-healthy"],
    "chardet": ["node-healthy"],
    "idna": ["node-healthy"],
}
EXPECTED_EDGES = {
    ("flask", "click"): "edge-normal",
    ("flask", "itsdangerous"): "edge-unknown",
    ("flask", "jinja2"): "edge-normal",
    ("flask", "werkzeug"): "edge-normal",
    ("jinja2", "markupsafe"): "edge-unknown",
    ("requests", "certifi"): "edge-normal",
    ("requests", "chardet"): "edge-normal",
    ("requests", "idna"): "edge-normal",
    ("requests", "urllib3"): "edge-conflict",
}


@pytest.fixture
async def patient():
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(make_handler()))
    app = create_app(cache=Cache(":memory:"), http_client=outbound)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        upload = await client.post(
            "/api/patients",
            files={"file": ("legacy_flask_requests.txt", SAMPLE_PATH.read_bytes(), "text/plain")},
        )
        assert upload.status_code == 200, upload.text
        created = upload.json()
        res = await client.get(f"/api/patients/{created['patient_id']}")
        assert res.status_code == 200, res.text
        yield client, created, res.json()
    await outbound.aclose()


def _nodes(payload):
    return {n["id"]: n for n in payload["nodes"]}


def _run_node(script: str, data) -> dict:
    done = subprocess.run([NODE, "-e", script, str(JS)], input=json.dumps(data),
                          capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


# --- upload and validation -------------------------------------------------------


async def test_upload_validates_the_sample(patient):
    _, created, _ = patient
    assert created["rejected"] is False
    assert created["errors"] == []
    reqs = {r["canonical_name"]: r for r in created["requirements"]}
    assert set(reqs) == set(EXPECTED_NODE_CLASSES)
    assert all(r["pinned"] for r in reqs.values())
    assert reqs["flask"]["specifier"] == "==0.12.2"
    assert reqs["markupsafe"]["specifier"] == "==1.0"


# --- declared graph and conflict -------------------------------------------------


async def test_the_known_conflict_is_detected_with_evidence(patient):
    _, _, payload = patient
    assert payload["target_environment_label"] == "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)"
    assert payload["graph_kind"] == "declared"
    assert "Not a resolver result" in payload["graph_label"]
    assert len(payload["conflicts"]) == 1
    c = payload["conflicts"][0]
    assert (c["requirer"], c["required"], c["pinned_version"]) == ("requests", "urllib3", "1.24.1")
    assert c["specifier"] in ("<1.24,>=1.21.1", ">=1.21.1,<1.24")
    assert c["evidence"]["source"] == "pypi-json"
    assert c["evidence"]["url"] == "https://pypi.org/pypi/requests/2.19.0/json"


async def test_graph_has_exactly_the_declared_edges(patient):
    _, _, payload = patient
    edges = {(e["source"], e["target"]) for e in payload["edges"]}
    assert edges == set(EXPECTED_EDGES)
    # extras are dropped for the target environment: no PySocks, Babel, coverage, pyOpenSSL
    names = {n["id"] for n in payload["nodes"]}
    assert not names & {"pysocks", "babel", "coverage", "watchdog", "pyopenssl"}


async def test_unknown_organs_explain_themselves(patient):
    _, _, payload = patient
    nodes = _nodes(payload)
    for name in ("markupsafe", "itsdangerous"):
        assert nodes[name]["status"] == "unknown"
        assert nodes[name]["unknown_reason"] == "No wheel found on PyPI"
    assert {u["id"] for u in payload["unknowns"]} == {"markupsafe", "itsdangerous"}


# --- evidence shown in the drawer ------------------------------------------------


async def test_metadata_evidence_records_its_source(patient):
    _, _, payload = patient
    nodes = _nodes(payload)
    assert nodes["flask"]["evidence"]["source"] == "wheel-metadata"
    assert nodes["requests"]["evidence"]["source"] == "pypi-json"
    for e in payload["edges"]:
        assert e["evidence"]["source"] in ("pypi-json", "wheel-metadata")
        assert e["evidence"]["url"].startswith("https://")
        assert e["evidence"]["fetched_at"]


async def test_osv_findings_carry_ids_severity_and_source(patient):
    _, _, payload = patient
    vulns = payload["vulnerabilities"]
    req = vulns["requests"]
    assert (req["raw_count"], req["dedup_count"]) == (2, 1)
    finding = req["findings"][0]
    assert {"GHSA-x84v-xcm2-53pg", "PYSEC-2018-28", "CVE-2018-18074"} <= set(finding["ids"])
    assert finding["severity_label"] == "HIGH"
    assert finding["severity_source"] == "database_specific.severity"
    for a in finding["advisories"]:
        assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", a["id"])
        assert a["evidence"]["source"] == "osv"
    url = vulns["urllib3"]["findings"][0]
    assert url["severity_label"] == "severity unknown" and url["severity_source"] == "none"


async def test_empty_osv_result_is_never_called_safe(patient):
    _, _, payload = patient
    flask = payload["vulnerabilities"]["flask"]
    assert flask["is_unknown"] is False and flask["raw_count"] == 0
    assert "no OSV record does not mean safe" in flask["label"]
    for entry in payload["vulnerabilities"].values():
        label = (entry["label"] or "").lower().replace("does not mean safe", "")
        assert "safe" not in label


# --- visual classes the page renders ---------------------------------------------


async def test_python_visual_classes_for_every_organ_and_vessel(patient):
    _, _, payload = patient
    nodes, vulns = _nodes(payload), payload["vulnerabilities"]
    assert {i: node_classes(n, vulns) for i, n in nodes.items()} == EXPECTED_NODE_CLASSES
    assert {(e["source"], e["target"]): edge_classes(e, nodes)[0] for e in payload["edges"]} == EXPECTED_EDGES
    assert ecg_state(payload) == "arrhythmia"
    assert all(node_kind(nodes[n], vulns) != "healthy" for n in ("markupsafe", "itsdangerous"))


async def test_page_embeds_the_same_visual_language(patient):
    client, _, _ = patient
    page = (await client.get("/")).text
    match = re.search(r'<script id="visual-language" type="application/json">(.*?)</script>', page, re.S)
    assert json.loads(match.group(1)) == VISUAL_LANGUAGE


@needs_node
async def test_js_mirror_renders_the_same_classes_on_this_payload(patient):
    _, _, payload = patient
    script = r"""
const v = require(process.argv[1] + "/visual.js");
const data = JSON.parse(require("fs").readFileSync(0, "utf8"));
const p = data.payload, t = data.table;
const byId = Object.fromEntries(p.nodes.map((n) => [n.id, n]));
process.stdout.write(JSON.stringify({
  nodes: Object.fromEntries(p.nodes.map((n) => [n.id, v.nodeClasses(t, n, p.vulnerabilities)])),
  edges: p.edges.map((e) => [e.source, e.target, v.edgeClasses(t, e, byId)[0]]),
  ecg: v.ecgState(p),
}));
"""
    out = _run_node(script, {"payload": payload, "table": VISUAL_LANGUAGE})
    assert out["nodes"] == EXPECTED_NODE_CLASSES
    assert {(s, t): c for s, t, c in out["edges"]} == EXPECTED_EDGES
    assert out["ecg"] == "arrhythmia"


# --- force remove -------------------------------------------------------------


async def test_force_remove_urllib3_impacts_only_requests(patient):
    client, created, payload = patient
    res = await client.post(f"/api/patients/{created['patient_id']}/force-remove", json={"package": "urllib3"})
    assert res.status_code == 200
    result = res.json()
    assert [d["package"] for d in result["impacted"]] == ["requests"]
    assert result["incomplete"] is False
    assert "not a resolver run" in result["label"]
    assert surgery_node_classes("urllib3", result) == ["fr-removed"]
    assert surgery_node_classes("requests", result) == ["fr-impacted"]
    assert surgery_node_classes("flask", result) == ["fr-dimmed"]
    torn = next(e for e in payload["edges"] if e["target"] == "urllib3")
    assert surgery_edge_classes(torn, result) == ["fr-severed"]


# --- organ map geometry ---------------------------------------------------------


def _layout_input(payload):
    """Labels exactly as graph.js builds them (nodeLabel and the torn-artery label)."""
    nodes, vulns = _nodes(payload), payload["vulnerabilities"]
    out_nodes = []
    for n in payload["nodes"]:
        kind = node_kind(n, vulns)
        entry = VISUAL_LANGUAGE["nodes"][kind]
        severity = severity_text(n, vulns)
        second = f"{entry['glyph']} {entry['label']}"
        if kind == "vulnerable" and severity:
            second += f": {severity}"
        if node_marker(n, vulns):
            second += f" + {VISUAL_LANGUAGE['nodes']['vulnerable']['glyph']} findings" + (f": {severity}" if severity else "")
        first = n["id"] + (f" {n['version']}" if n["version"] else "") + (" (assumed)" if node_assumed(n) else "")
        out_nodes.append({"id": n["id"], "lines": [first, second]})
    out_edges = []
    for i, e in enumerate(payload["edges"]):
        label = None
        if e.get("conflict") is True:
            target = nodes[e["target"]]
            label = [f"torn: needs {e['specifier']}",
                     f"{'assumed' if node_assumed(target) else 'pinned'} {target['version']}"]
        out_edges.append({"id": f"e:{i}", "source": e["source"], "target": e["target"], "label": label})
    return out_nodes, out_edges


@needs_node
@pytest.mark.parametrize("viewport", [
    {"width": 1100, "height": 760},
    {"width": 1100, "height": 760, "topInset": 120},
    {"width": 1440, "height": 900},
])
async def test_organ_map_fits_without_overlap(patient, viewport):
    _, _, payload = patient
    nodes, edges = _layout_input(payload)
    script = r"""
const L = require(process.argv[1] + "/layout.js");
const d = JSON.parse(require("fs").readFileSync(0, "utf8"));
const p = L.plan({ nodes: d.nodes, edges: d.edges, viewport: d.viewport, measure: (t, px) => t.length * px * 0.6 });
process.stdout.write(JSON.stringify({ boxes: p.boxes, view: p.view, nodeFont: p.nodeFont, edgeFont: p.edgeFont }));
"""
    plan = _run_node(script, {"nodes": nodes, "edges": edges, "viewport": viewport})
    z, pan = plan["view"]["zoom"], plan["view"]["pan"]
    organs = [b for b in plan["boxes"] if b["kind"] == "node"]
    labels = [b for b in plan["boxes"] if b["kind"] == "edge-label"]
    assert len(labels) == 1

    def hit(a, b):
        return a["x1"] < b["x2"] and b["x1"] < a["x2"] and a["y1"] < b["y2"] and b["y1"] < a["y2"]

    assert not any(hit(a, b) for i, a in enumerate(organs) for b in organs[i + 1:])
    assert not any(hit(label, o) for label in labels for o in organs)
    top = viewport.get("topInset", 0)
    for b in organs + labels:
        assert b["x1"] * z + pan["x"] >= -0.5 and b["x2"] * z + pan["x"] <= viewport["width"] + 0.5
        assert b["y1"] * z + pan["y"] >= top - 0.5 and b["y2"] * z + pan["y"] <= viewport["height"] + 0.5
    assert plan["nodeFont"] * z >= 13 - 0.05
    assert plan["edgeFont"] * z >= 12 - 0.05