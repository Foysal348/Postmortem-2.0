"""
Assumed versions in the UI (task 17.6, R10.2, R10.4, R9.1): the organ list
(static/js/graph.js) and the evidence drawer (static/js/drawer.js), run under Node on
a fake DOM built from the element ids in templates/index.html, with the real
VISUAL_LANGUAGE table and static/js/visual.js. Cytoscape is not loaded, so graph.js
draws only the organ list (its documented fallback). Skipped when Node.js is not
installed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.visual import VISUAL_LANGUAGE
from tests.unit.test_banner_state import _elements

NODE = shutil.which("node")
JS_DIR = Path(__file__).resolve().parents[2] / "app" / "static" / "js"

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

RUNNER = r"""
const fs = require("fs");
const vm = require("vm");
const [jsDir] = process.argv.slice(1);
const data = JSON.parse(fs.readFileSync(0, "utf8"));
class El {
  constructor(tag, id, hidden) {
    this.tagName = (tag || "").toUpperCase(); this.id = id || ""; this.hidden = Boolean(hidden);
    this.children = []; this._text = ""; this.attrs = {}; this.listeners = {};
    this.className = ""; this.disabled = false; this.isConnected = true;
    this.dataset = {}; this.offsetHeight = 0; this.scrollTop = 0; this.href = ""; this.type = "";
  }
  get textContent() { return this._text + this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join(""); }
  set textContent(v) { this._text = String(v); this.children = []; }
  append(...xs) { this.children.push(...xs); }
  replaceChildren(...xs) { this._text = ""; this.children = [...xs]; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  focus() { document.activeElement = this; }
}
const walk = (n, out = []) => { if (n && typeof n === "object") { out.push(n); n.children.forEach((c) => walk(c, out)); } return out; };
const byId = {};
data.elements.forEach(([tag, id, hidden]) => { byId[id] = new El(tag, id, hidden); });
const docListeners = {};
global.window = global;
global.addEventListener = () => {};
global.requestAnimationFrame = () => 0;
global.cancelAnimationFrame = () => {};
global.Node = El;
global.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } };
global.document = {
  activeElement: null,
  getElementById(id) { if (!(id in byId)) throw new Error("no #" + id + " in index.html"); return byId[id]; },
  createElement(tag) { return new El(tag); },
  addEventListener(t, f) { (docListeners[t] = docListeners[t] || []).push(f); },
  dispatchEvent(e) { (docListeners[e.type] || []).forEach((f) => f(e)); return true; },
};
global.PostMortemVisual = require(jsDir + "/visual.js");
const detail = { patientId: "p1", patientName: "x", payload: data.payload, requirements: [], errors: [] };
global.PostMortem = {
  visualLanguage: data.table,
  current: detail,
  reducedMotion() { return true; },
  announce() {},
};
vm.runInThisContext(fs.readFileSync(jsDir + "/graph.js", "utf8"), { filename: "graph.js" });
vm.runInThisContext(fs.readFileSync(jsDir + "/drawer.js", "utf8"), { filename: "drawer.js" });
const tick = () => new Promise((r) => setTimeout(r, 0));
const ev = (type, d) => document.dispatchEvent(new CustomEvent(type, { detail: d }));
(async () => {
  ev("postmortem:patient-loaded", detail); await tick(); await tick();
  const organs = byId["organ-list"].children.map((li) => {
    const b = li.children[0];
    return { id: b.dataset.organ, kind: b.getAttribute("data-kind"), assumed: b.getAttribute("data-assumed"),
             version: b.children[2].textContent, status: b.children[3].textContent };
  });
  const drawers = {};
  for (const id of data.open) {
    ev("postmortem:organ-open", { id });
    drawers[id] = {
      kind: byId.drawer.getAttribute("data-kind"), title: byId["drawer-title"].textContent,
      status: byId["drawer-status"].textContent, lede: byId["drawer-lede"].textContent,
      body: byId["drawer-body"].textContent,
      links: walk(byId["drawer-body"]).filter((n) => n.tagName === "A").map((n) => n.href),
      assumedLines: walk(byId["drawer-body"]).filter((n) => n.className === "ev-assumed").map((n) => n.textContent),
      times: walk(byId["drawer-body"]).filter((n) => n.tagName === "TIME")
        .map((n) => [n.textContent, n.getAttribute("datetime"), n.getAttribute("title")]),
    };
  }
  process.stdout.write(JSON.stringify({ organs, drawers }));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

FETCHED = "2026-12-01T10:00:00Z"


def _node(node_id, status, version, *, source="pinned", spec=None, version_url=None, root=True):
    return {
        "id": node_id, "version": version, "requested_spec": None, "is_root": root, "status": status,
        "pinned": source == "pinned", "unknown_reason": None, "metadata": {"status": "recovered"},
        "evidence": {"source": "pypi-json", "url": f"https://pypi.org/pypi/{node_id}/{version}/json",
                     "fetched_at": FETCHED},
        "version_source": source, "assumed_spec": spec,
        "version_evidence": None if version_url is None else {
            "source": "pypi-json", "url": version_url, "fetched_at": FETCHED},
        "osv": {"status": "checked"}, "vulnerable": False, "finding_count": 0,
    }


A = "assumed-latest"
PAYLOAD = {
    "target_environment_label": "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)",
    "nodes": [
        _node("flask", "healthy", "0.12.2"),
        _node("six", "unpinned-ok", "1.17.0", source=A, spec=">=1.10", version_url="https://pypi.org/simple/six/",
              root=False),
        _node("idna", "unpinned-ok", "3.10", source=A, spec="", version_url="javascript:alert(1)", root=False),
        _node("urllib3", "conflict", "2.2.3", source=A, spec="<3", version_url="https://pypi.org/simple/urllib3/",
              root=False),
        _node("requests", "conflict", "2.19.0"),
    ],
    "edges": [{"source": "requests", "target": "urllib3", "specifier": "<1.24,>=1.21.1", "marker": None,
               "conflict": True, "evidence": {"source": "pypi-json"}}],
    "conflicts": [{"requirer": "requests", "required": "urllib3", "specifier": "<1.24,>=1.21.1",
                   "pinned_version": "2.2.3", "assumed": True,
                   "evidence": {"source": "pypi-json", "url": "https://pypi.org/pypi/requests/2.19.0/json",
                                "fetched_at": FETCHED}}],
    "vulnerabilities": {n: {"is_unknown": False, "raw_count": 0, "dedup_count": 0, "findings": []}
                        for n in ("flask", "six", "idna", "urllib3", "requests")},
}
OPEN = ["six", "idna", "urllib3", "requests", "flask"]


@pytest.fixture(scope="module")
def ui():
    done = subprocess.run(
        [NODE, "-e", RUNNER, str(JS_DIR)],
        input=json.dumps({"elements": _elements(), "payload": PAYLOAD, "table": VISUAL_LANGUAGE, "open": OPEN}),
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_organ_list_sorts_unpinned_ok_between_conflicts_and_healthy(ui):
    assert [o["id"] for o in ui["organs"]] == ["requests", "urllib3", "idna", "six", "flask"]
    assert {o["id"]: o["kind"] for o in ui["organs"]}["six"] == "unpinned-ok"


def test_organ_list_says_assumed_with_the_specifier(ui):
    organs = {o["id"]: o for o in ui["organs"]}
    assert organs["six"]["status"] == "Unpinned, assumed OK. Assumed 1.17.0 (newest allowed by >=1.10)"
    assert organs["idna"]["status"] == "Unpinned, assumed OK. Assumed 3.10 (newest allowed by any version)"
    assert organs["urllib3"]["status"] == "Conflict. Assumed 2.2.3 (newest allowed by <3)"
    assert organs["six"]["version"] == "assumed 1.17.0"
    assert organs["six"]["assumed"] == "true" and organs["urllib3"]["assumed"] == "true"
    assert organs["flask"]["assumed"] is None and organs["flask"]["version"] == "0.12.2"
    assert organs["flask"]["status"] == "Healthy"


def test_drawer_shows_the_assumed_line_with_its_evidence(ui):
    six = ui["drawers"]["six"]
    assert six["kind"] == "unpinned-ok"
    assert six["title"] == "six 1.17.0 (assumed)"
    assert six["assumedLines"] == ["Assumed: newest version allowed by >=1.10, not pinned."]
    assert "https://pypi.org/simple/six/" in six["links"]
    # Task 19.1: shown as "2026-12-01 10:00 UTC"; the exact value stays in the <time> element.
    assert "Fetched at2026-12-01 10:00 UTC" in six["body"] and FETCHED not in six["body"]
    assert six["times"] and all(t == ["2026-12-01 10:00 UTC", "2026-12-01T10:00:00.000Z", FETCHED]
                                for t in six["times"])
    assert "1.17.0 (assumed, not pinned)" in six["body"]
    assert "pip may pick another version" in six["lede"] and "not healthy" in six["lede"]


def test_drawer_uses_any_version_and_never_links_a_non_https_url(ui):
    idna = ui["drawers"]["idna"]
    assert idna["assumedLines"] == ["Assumed: newest version allowed by any version, not pinned."]
    assert not any(link.startswith("javascript:") for link in idna["links"])
    assert "javascript:alert(1)" in idna["body"]


def test_conflict_on_an_assumed_version_says_pip_may_pick_another(ui):
    for organ in ("urllib3", "requests"):
        body = ui["drawers"][organ]["body"]
        assert "The assumed version of urllib3 is 2.2.3 (not pinned), which that specifier excludes." in body
        assert "This conflict is on an assumed version: pip may pick another version of urllib3." in body
        assert "The manifest pins urllib3" not in body
    assert ui["drawers"]["urllib3"]["status"].endswith("\u00b7 Assumed version")
    assert "Assumed: newest version allowed by <3, not pinned." in ui["drawers"]["urllib3"]["assumedLines"]
    # requests itself is pinned: no Assumed section for it.
    assert not any(line.startswith("Assumed:") for line in ui["drawers"]["requests"]["assumedLines"])


def test_pinned_organ_has_no_assumed_text(ui):
    flask = ui["drawers"]["flask"]
    assert flask["title"] == "flask 0.12.2"
    assert flask["assumedLines"] == [] and "Assumed" not in flask["body"]


GLIBC_LINE = "On newer Linux (glibc 2.28+), pip may pick a newer release with different findings."


def test_assumed_drawer_warns_about_newer_glibc_and_pinned_drawer_does_not(ui):
    assert GLIBC_LINE in ui["drawers"]["six"]["body"]
    assert GLIBC_LINE in ui["drawers"]["idna"]["body"]
    assert GLIBC_LINE not in ui["drawers"]["flask"]["body"]
