"""
The patient view after a load (task 18.4, R9.1, R9.2, R9.4): static/js/app.js and
static/js/graph.js run under Node on a fake DOM built from the element ids in
templates/index.html, with the real VISUAL_LANGUAGE table, visual.js and layout.js.
fetch answers the two calls of the demo journey; Cytoscape is replaced by a recorder
that keeps the elements and the stylesheet graph.js hands it, so the canvas labels
and the style order are checked as graph.js really builds them.

Checks: worst severity as text on canvas labels and in the organ list; infected
conflicts keep the red glow; zero chips hidden except Conflict and Unknown; the
graph's accessible name from the payload; the legend folds after a load, opens on
the cold slab, and stays as the user set it; the call to action under the graph
(task 18.5, P1-05) and its button to the operating theatre. Skipped when Node.js is
not installed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.visual import VISUAL_LANGUAGE
from tests.unit.test_banner_state import HTML, _elements

NODE = shutil.which("node")
JS_DIR = Path(__file__).resolve().parents[2] / "app" / "static" / "js"

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

RUNNER = r"""
const fs = require("fs");
const vm = require("vm");
const [jsDir] = process.argv.slice(1);
const data = JSON.parse(fs.readFileSync(0, "utf8"));
class Classes {
  constructor() { this.set = new Set(); }
  add(c) { this.set.add(c); } remove(c) { this.set.delete(c); } contains(c) { return this.set.has(c); }
  toggle(c, force) { const on = force === undefined ? !this.set.has(c) : Boolean(force); if (on) this.set.add(c); else this.set.delete(c); return on; }
}
class El {
  constructor(tag, id, hidden) {
    this.tagName = (tag || "").toUpperCase(); this.id = id || ""; this.hidden = Boolean(hidden);
    this.children = []; this._text = ""; this.attrs = {}; this.listeners = {}; this.classList = new Classes();
    this.className = ""; this.disabled = false; this.dataset = {}; this.offsetHeight = 0; this.type = "";
  }
  get textContent() { return this._text + this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join(""); }
  set textContent(v) { this._text = String(v); this.children = []; }
  append(...xs) { this.children.push(...xs); }
  replaceChildren(...xs) { this._text = ""; this.children = [...xs]; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  fire(t) { (this.listeners[t] || []).forEach((f) => f({ target: this, preventDefault() {} })); }
  focus(opts) { document.activeElement = this; this.focusOpts = opts || null; }
  scrollIntoView(opts) { this.scrolled = opts || null; }
  getContext() { return { font: "", measureText: (t) => ({ width: t.length * 9 }) }; }
}
const byId = {};
data.elements.forEach(([tag, id, hidden]) => { byId[id] = new El(tag, id, hidden); });
byId["visual-language"].textContent = JSON.stringify(data.table);
byId["legend-details"].open = data.legendOpenInTemplate;
const docListeners = {};
global.window = global;
global.addEventListener = () => {};
global.requestAnimationFrame = () => 0;
global.cancelAnimationFrame = () => {};
global.matchMedia = () => ({ matches: true, addEventListener() {} });
global.getComputedStyle = () => ({ getPropertyValue: () => "" });
global.sessionStorage = { setItem() {} };
global.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } };
global.document = {
  activeElement: null, hidden: false,
  documentElement: new El("html"), body: new El("body"),
  getElementById(id) { if (!(id in byId)) throw new Error("no #" + id + " in index.html"); return byId[id]; },
  createElement(tag) { return new El(tag); },
  addEventListener(t, f) { (docListeners[t] = docListeners[t] || []).push(f); },
  dispatchEvent(e) { (docListeners[e.type] || []).forEach((f) => f(e)); return true; },
};
let served = data.payload;
global.fetch = async (url) => {
  const body = url === "/api/patients/sample" ? { patient_id: "p1", requirements: [], errors: [] } : served;
  return { ok: true, status: 200, json: async () => body };
};
// Cytoscape recorder: keeps what graph.js passes in, answers the calls draw() makes.
class Coll extends Array {
  empty() { return this.length === 0; } nonempty() { return this.length > 0; }
  removeStyle() {} addClass() {} removeClass() {} unselect() {}
}
let drawn = null;
global.cytoscape = (opts) => {
  const els = opts.elements.map((def) => {
    const d = Object.assign({}, def.data);
    return {
      group: def.group, classes: def.classes,
      id() { return d.id; },
      data(k, v) { if (typeof k === "object") { Object.assign(d, k); return undefined; } if (v === undefined) return d[k]; d[k] = v; return undefined; },
      position() {}, style() {}, removeStyle() {}, addClass() {}, removeClass() {},
      hasClass(c) { return (" " + def.classes + " ").includes(" " + c + " "); },
    };
  });
  const nodes = Coll.from(els.filter((e) => e.group === "nodes"));
  const edges = Coll.from(els.filter((e) => e.group === "edges"));
  drawn = { elements: opts.elements, style: opts.style.map((s) => ({ selector: s.selector, style: s.style })) };
  return {
    nodes: () => nodes, edges: () => edges, elements: () => Coll.from(els),
    on() {}, resize() {}, width: () => 1100, height: () => 760, batch(f) { f(); }, viewport() {}, destroy() {},
    getElementById: (id) => Coll.from(els.filter((e) => e.id() === id)),
  };
};
global.PostMortemVisual = require(jsDir + "/visual.js");
global.PostMortemLayout = require(jsDir + "/layout.js");
vm.runInThisContext(fs.readFileSync(jsDir + "/app.js", "utf8"), { filename: "app.js" });
vm.runInThisContext(fs.readFileSync(jsDir + "/graph.js", "utf8"), { filename: "graph.js" });
const tick = () => new Promise((r) => setTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 8; i += 1) await tick(); };
const legend = () => ({ open: byId["legend-details"].open, collapsed: document.body.classList.contains("legend-collapsed") });
const steps = [];
(async () => {
  steps.push(["landing", legend()]);
  byId.summon.fire("click"); await settle();
  steps.push(["first load", legend()]);
  const chips = byId["status-chips"].children.map((li) => ({ cls: li.className, text: li.textContent,
                                                             title: li.getAttribute("title") }));
  const summary = byId["patient-summary"].textContent;
  const organs = byId["organ-list"].children.map((li) => {
    const b = li.children[0];
    return { id: b.dataset.organ, status: b.children[3].textContent };
  });
  const graphName = byId.graph.getAttribute("aria-label");
  const recorded = drawn;
  const cta = () => ({ hidden: byId["journey-next"].hidden, text: byId["journey-next-text"].textContent,
                       button: !byId["go-theatre"].hidden });
  const next = { loaded: cta() };
  byId["go-theatre"].fire("click");
  next.focused = document.activeElement && document.activeElement.id;
  next.scrolled = byId["theatre-title"].scrolled;
  next.focusOpts = byId["theatre-title"].focusOpts;
  byId["new-patient"].fire("click"); await settle();
  steps.push(["back to the cold slab", legend()]);
  byId.summon.fire("click"); await settle();
  steps.push(["second load", legend()]);
  // The user opens the legend: the browser flips the state and fires "toggle".
  byId["legend-summary"].fire("click");
  byId["legend-details"].open = true;
  byId["legend-details"].fire("toggle");
  steps.push(["user opens it", legend()]);
  byId["new-patient"].fire("click"); await settle();
  byId.summon.fire("click"); await settle();
  steps.push(["third load", legend()]);
  byId["new-patient"].fire("click"); await settle();
  next.cleared = cta();
  served = data.calm;
  byId.summon.fire("click"); await settle();
  next.calm = cta();
  process.stdout.write(JSON.stringify({ steps, chips, summary, organs, graphName, drawn: recorded, next }));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


def _node(node_id, status, version, findings=0):
    return {"id": node_id, "version": version, "status": status, "pinned": True, "is_root": True,
            "version_source": "pinned", "finding_count": findings, "vulnerable": findings > 0,
            "unknown_reason": None}


def _findings(*labels):
    return {"is_unknown": False, "raw_count": len(labels), "dedup_count": len(labels),
            "findings": [{"ids": [f"GHSA-{i}"], "severity_label": s} for i, s in enumerate(labels)]}


PAYLOAD = {
    "graph_label": "Declared graph",
    "target_environment_label": "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)",
    "summary": {"node_count": 6, "edge_count": 1, "conflict_count": 1, "unknown_count": 0,
                "status_counts": {"conflict": 2, "vulnerable": 3, "unknown": 0, "unpinned-ok": 0, "healthy": 1}},
    "nodes": [
        _node("requests", "conflict", "2.19.0", 1),
        _node("urllib3", "conflict", "1.24.1", 1),
        _node("jinja2", "vulnerable", "2.10", 1),
        _node("flask", "vulnerable", "0.12.2", 2),
        _node("werkzeug", "vulnerable", "0.14.1", 1),
        _node("click", "healthy", "6.7"),
    ],
    "edges": [{"source": "requests", "target": "urllib3", "specifier": "<1.24,>=1.21.1", "conflict": True}],
    "conflicts": [{"requirer": "requests", "required": "urllib3", "specifier": "<1.24,>=1.21.1",
                   "pinned_version": "1.24.1"}],
    "vulnerabilities": {
        "requests": _findings("HIGH"),
        "urllib3": _findings("severity unknown"),
        "jinja2": _findings("HIGH"),
        "flask": _findings("LOW", "MODERATE"),
        "werkzeug": _findings("severity unknown"),
        "click": _findings(),
    },
}


CALM = {
    "graph_label": "Declared graph",
    "summary": {"node_count": 2, "edge_count": 0, "conflict_count": 0, "unknown_count": 1,
                "status_counts": {"conflict": 0, "vulnerable": 0, "unknown": 1, "unpinned-ok": 0, "healthy": 1}},
    "nodes": [_node("click", "healthy", "6.7"), {**_node("markupsafe", "unknown", "1.0"), "unknown_reason": "no wheel"}],
    "edges": [], "conflicts": [],
    "vulnerabilities": {"click": _findings(), "markupsafe": {"is_unknown": True, "findings": []}},
}


@pytest.fixture(scope="module")
def ui():
    done = subprocess.run(
        [NODE, "-e", RUNNER, str(JS_DIR)],
        input=json.dumps({"elements": _elements(), "payload": PAYLOAD, "table": VISUAL_LANGUAGE, "calm": CALM,
                          "legendOpenInTemplate": '<details id="legend-details" open>' in HTML}),
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _labels(ui):
    return {e["data"]["id"]: e["data"]["label"] for e in ui["drawn"]["elements"] if e["group"] == "nodes"}


def test_canvas_labels_name_the_worst_known_severity(ui):
    labels = _labels(ui)
    assert labels["jinja2"] == "jinja2 2.10\n\u2623 Vulnerable: HIGH"
    assert labels["flask"] == "flask 0.12.2\n\u2623 Vulnerable: MODERATE"
    assert labels["werkzeug"] == "werkzeug 0.14.1\n\u2623 Vulnerable (severity unknown)"
    assert labels["requests"] == "requests 2.19.0\n\u2716 Conflict + \u2623 findings: HIGH"
    assert labels["urllib3"] == "urllib3 1.24.1\n\u2716 Conflict + \u2623 findings: severity unknown"
    assert labels["click"] == "click 6.7\n\u25cb Healthy"


def test_organ_list_names_the_worst_known_severity(ui):
    status = {o["id"]: o["status"] for o in ui["organs"]}
    assert status["jinja2"] == "Vulnerable: HIGH"
    assert status["flask"] == "Vulnerable: MODERATE"
    assert status["werkzeug"] == "Vulnerable (severity unknown)"
    assert status["requests"] == "Conflict, also infected (HIGH)"
    assert status["urllib3"] == "Conflict, also infected (severity unknown)"
    assert status["click"] == "Healthy"


def test_infected_conflicts_keep_the_red_glow(ui):
    style = ui["drawn"]["style"]
    order = [s["selector"] for s in style]
    red = order.index(".node-conflict.has-findings")
    assert order.index(".has-findings") < red and order.index(".has-findings.sev-unknown") < red
    blood = style[order.index(".node-conflict")]["style"]["underlay-color"]
    assert style[red]["style"] == {"underlay-color": blood}
    infected = {e["data"]["id"]: e["classes"].split() for e in ui["drawn"]["elements"] if e["group"] == "nodes"}
    assert {"node-conflict", "has-findings"} <= set(infected["urllib3"])


def test_only_conflicts_and_critical_or_high_keep_the_loud_halo(ui):
    style = {s["selector"]: s["style"] for s in ui["drawn"]["style"]}
    soft, loud = style[".node-vuln"], style["node[?urgent]"]
    assert soft["underlay-opacity"] <= 0.2 and soft["underlay-padding"] <= 12
    assert loud["underlay-opacity"] > soft["underlay-opacity"] and loud["underlay-padding"] > soft["underlay-padding"]
    urgent = {e["data"]["id"]: e["data"]["urgent"] for e in ui["drawn"]["elements"] if e["group"] == "nodes"}
    assert urgent == {"requests": True, "urllib3": True, "jinja2": True,
                      "flask": False, "werkzeug": False, "click": False}


def test_zero_chips_are_hidden_except_conflict_and_unknown(ui):
    chips = {c["cls"]: c["text"] for c in ui["chips"]}
    assert set(chips) == {"chip chip-conflict", "chip chip-vulnerable", "chip chip-unknown", "chip chip-healthy"}
    assert chips["chip chip-unknown"] == "?0Unknown"
    # Task 20.1: the Conflict chip ends with its hint in visually-hidden text.
    assert chips["chip chip-conflict"] == "\u27162Conflict (" + CONFLICT_HINT + ")"


def test_graph_accessible_name_comes_from_the_payload(ui):
    assert ui["graphName"] == ("Dependency graph: 6 organs, 1 torn artery, 5 with known OSV findings, "
                               "0 Unknown. Use the organ list to explore it by keyboard.")


def test_legend_starts_folded_and_only_the_user_opens_it(ui):
    """Task 19.1: folded on the cold slab too (its key names the colours); loads and the
    way back never open or close it."""
    assert ui["steps"] == [
        ["landing", {"open": False, "collapsed": True}],
        ["first load", {"open": False, "collapsed": True}],
        ["back to the cold slab", {"open": False, "collapsed": True}],
        ["second load", {"open": False, "collapsed": True}],
        ["user opens it", {"open": True, "collapsed": False}],
        ["third load", {"open": True, "collapsed": False}],
    ]


def test_vulnerable_chip_title_explains_the_infected_conflicts(ui):
    """Task 19.1: the chip counts status Vulnerable; its title says where the other
    infected organs are counted, matching the call to action."""
    titles = {c["cls"]: c["title"] for c in ui["chips"]}
    assert titles["chip chip-vulnerable"] == ("3 organs whose status is Vulnerable. 2 Conflict organs also have "
                                              "known OSV findings and are counted under Conflict.")
    assert titles["chip chip-conflict"] == CONFLICT_HINT


CONFLICT_HINT = ("2 organs in conflict, 1 torn artery: each torn artery joins two organs (the one that requires "
                 "and the one required), and one organ can be in several, so the two counts can differ.")


def test_conflict_chip_explains_organs_versus_torn_arteries(ui):
    """Task 20.1 (judge-2 P1): "2 Conflict" counts organs, "1 torn artery" counts conflict
    records; the chip's tooltip and hidden text say so. **Validates: Requirements 9.2, 9.4**"""
    chip = next(c for c in ui["chips"] if c["cls"] == "chip chip-conflict")
    assert chip["title"] == CONFLICT_HINT
    assert chip["text"].endswith("(" + CONFLICT_HINT + ")")


# --- P1-05: the next step after a load ------------------------------------------------


def test_a_sick_patient_gets_a_call_to_action_to_the_theatre(ui):
    """**Validates: Requirements 9.3**"""
    loaded = ui["next"]["loaded"]
    assert loaded["hidden"] is False and loaded["button"] is True
    # Task 19.1: the total (5) is split the way the chips count it (3 Vulnerable, 2 Conflict).
    assert loaded["text"] == ("1 torn artery (requests \u2192 urllib3) and 5 organs with known OSV findings "
                              "(3 Vulnerable; also infected: 2 Conflict). "
                              "Next: open a torn artery\u2019s organ to read the evidence, then plan a cure in "
                              "the operating theatre below.")


def test_summary_says_the_target_instead_of_repeating_it(ui):
    """Task 19.1: the header names the target; the summary under the graph does not repeat it."""
    assert ui["summary"] == ("6 organs and 1 vessel, analysed for the target: 1 torn artery, 0 in the fog, "
                             "0 on an assumed version (not pinned).")


def test_the_call_to_action_focuses_the_theatre_without_smooth_scroll_under_reduced_motion(ui):
    """The harness reports prefers-reduced-motion. **Validates: Requirements 9.3**"""
    assert ui["next"]["focused"] == "theatre-title"
    assert ui["next"]["scrolled"] == {"behavior": "auto", "block": "start"}
    assert ui["next"]["focusOpts"] == {"preventScroll": True}
    assert re.search(r'<h3 id="theatre-title" tabindex="-1">', HTML)
    assert re.search(r'<button id="go-theatre" class="btn btn-blood btn-small" type="button" hidden>', HTML)


def test_a_calm_patient_gets_a_calm_line_without_a_button(ui):
    calm = ui["next"]["calm"]
    assert calm["hidden"] is False and calm["button"] is False
    assert calm["text"] == ("No torn artery and no known OSV finding in the declared graph; 1 organ is in the fog "
                            "and cannot be judged. That is not a guarantee. The operating theatre below can still "
                            "rehearse a change.")
    assert ui["next"]["cleared"]["hidden"] is True
