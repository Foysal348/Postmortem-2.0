"""
The after-state overlay on the graph (task 18.6, P3-06, R7.7).

Part 1 runs static/js/graph.js and drawer.js under Node on a fake DOM built from the
element ids in templates/index.html, with the real VISUAL_LANGUAGE table, visual.js
and layout.js. Cytoscape is replaced by a recorder that keeps classes and data per
element, so the overlay is checked as graph.js really applies it: organs whose
version pip picked differently, organs pip would not install, healed torn arteries,
the "simulation" banner, and every way the overlay goes away.

Part 2 runs static/js/theatre.js on the theatre harness (test_theatre_js.py) with a
fake window.PostMortem.graph, and checks when the theatre turns the overlay on and
off. Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from app.visual import VISUAL_LANGUAGE
from tests.unit.test_banner_state import CSS, HTML, _elements
from tests.unit.test_theatre_compare_js import PRELUDE, SURVIVES as SURVIVES_TEXT
from tests.unit.test_theatre_js import DIES, JS_DIR, NODE, REQUIREMENTS, SURVIVES

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

GRAPH_RUNNER = r"""
const fs = require("fs");
const vm = require("vm");
const [jsDir] = process.argv.slice(1);
const data = JSON.parse(fs.readFileSync(0, "utf8"));
class El {
  constructor(tag, id, hidden) {
    this.tagName = (tag || "").toUpperCase(); this.id = id || ""; this.hidden = Boolean(hidden);
    this.children = []; this._text = ""; this.attrs = {}; this.listeners = {};
    this.className = ""; this.disabled = false; this.isConnected = true; this.type = "";
    this.dataset = {}; this.offsetHeight = 0; this.scrollTop = 0;
  }
  get textContent() { return this._text + this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join(""); }
  set textContent(v) { this._text = String(v); this.children = []; }
  append(...xs) { this.children.push(...xs); }
  replaceChildren(...xs) { this._text = ""; this.children = [...xs]; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  click() { (this.listeners.click || []).forEach((f) => f({ type: "click", target: this, preventDefault() {} })); }
  focus() { document.activeElement = this; }
  getContext() { return { font: "", measureText: (t) => ({ width: t.length * 9 }) }; }
}
const byId = {};
data.elements.forEach(([tag, id, hidden]) => { byId[id] = new El(tag, id, hidden); });
const docListeners = {};
const events = [];
global.window = global;
global.Node = El;
global.addEventListener = () => {};
global.requestAnimationFrame = () => 0;
global.cancelAnimationFrame = () => {};
global.getComputedStyle = () => ({ getPropertyValue: () => "" });
global.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } };
global.document = {
  activeElement: null, hidden: false,
  getElementById(id) { if (!(id in byId)) throw new Error("no #" + id + " in index.html"); return byId[id]; },
  createElement(tag) { return new El(tag); },
  addEventListener(t, f) { (docListeners[t] = docListeners[t] || []).push(f); },
  dispatchEvent(e) { events.push(e.type); (docListeners[e.type] || []).forEach((f) => f(e)); return true; },
};
// Cytoscape recorder with real class sets and data per element.
class Coll extends Array {
  empty() { return this.length === 0; } nonempty() { return this.length > 0; }
  filter(f) { return Coll.from(Array.prototype.filter.call(this, f)); }
  removeStyle() { return this; } unselect() { return this; }
  addClass(c) { this.forEach((e) => e.addClass(c)); return this; }
  removeClass(c) { this.forEach((e) => e.removeClass(c)); return this; }
}
let els = [];
global.cytoscape = (opts) => {
  els = opts.elements.map((def) => {
    const d = Object.assign({}, def.data);
    const classes = new Set(String(def.classes || "").split(/\s+/).filter(Boolean));
    return {
      group: def.group, classes,
      id() { return d.id; },
      data(k, v) { if (typeof k === "object") { Object.assign(d, k); return undefined; } if (v === undefined) return d[k]; d[k] = v; return undefined; },
      position() {}, style() {}, removeStyle() {},
      addClass(c) { String(c).split(/\s+/).filter(Boolean).forEach((x) => classes.add(x)); },
      removeClass(c) { String(c).split(/\s+/).filter(Boolean).forEach((x) => classes.delete(x)); },
      hasClass(c) { return classes.has(c); },
    };
  });
  const nodes = () => Coll.from(els.filter((e) => e.group === "nodes"));
  const edges = () => Coll.from(els.filter((e) => e.group === "edges"));
  return {
    nodes, edges, elements: () => Coll.from(els),
    on() {}, resize() {}, width: () => 1100, height: () => 760, batch(f) { f(); }, viewport() {}, destroy() {},
    getElementById: (id) => Coll.from(els.filter((e) => e.id() === id)),
  };
};
global.fetch = async () => ({ status: 200, ok: true, json: async () => data.forceRemove });
global.PostMortemVisual = require(jsDir + "/visual.js");
global.PostMortemLayout = require(jsDir + "/layout.js");
const detail = { patientId: "p1", patientName: "x", payload: data.payload, requirements: [], errors: [] };
global.PostMortem = {
  visualLanguage: data.table, current: detail,
  reducedMotion() { return true; }, announce(t) { events.push("announce: " + t); },
};
vm.runInThisContext(fs.readFileSync(jsDir + "/graph.js", "utf8"), { filename: "graph.js" });
vm.runInThisContext(fs.readFileSync(jsDir + "/drawer.js", "utf8"), { filename: "drawer.js" });
const tick = () => new Promise((r) => setTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 6; i += 1) await tick(); };
const ev = (type, d) => document.dispatchEvent(new CustomEvent(type, { detail: d }));
const G = () => PostMortem.graph;
const snap = () => ({
  banner: byId["after-banner"].hidden, whatIf: byId["surgery-banner"].hidden,
  text: byId["after-text"].textContent,
  nodes: Object.fromEntries(els.filter((e) => e.group === "nodes").map((e) => [e.id(), {
    classes: [...e.classes].filter((c) => c.startsWith("after-")).sort(), label: e.data("label") }])),
  edges: Object.fromEntries(els.filter((e) => e.group === "edges").map((e) => [e.data("source") + ">" + e.data("target"), {
    classes: [...e.classes].filter((c) => c.startsWith("after-")).sort(), label: e.data("label") }])),
  organs: Object.fromEntries(byId["organ-list"].children.map((li) => {
    const b = li.children[0];
    return [b.dataset.organ, { after: b.getAttribute("data-after"), note: b.children[4].hidden ? null : b.children[4].textContent }];
  })),
});
const out = {};
(async () => {
  ev("postmortem:patient-loaded", detail); await settle();
  out.before = snap();
  out.shown = G().showAfter(data.pass, "Your plan");
  out.on = snap();
  out.afterShownEvent = events.includes("postmortem:after-shown");
  G().clearAfter();
  out.cleared = snap();

  out.failedShown = G().showAfter(data.dies, "Your plan");
  out.inconclusiveShown = G().showAfter(data.inconclusive, "Your plan");
  out.failed = snap();

  // A force remove (another surgery) takes the overlay off.
  G().showAfter(data.pass, "Your plan");
  ev("postmortem:organ-open", { id: "urllib3", opener: null });
  byId["force-remove"].click(); await settle();
  out.forceRemoved = snap();
  // And the overlay puts a what-if view back first.
  G().showAfter(data.pass, "Your plan");
  out.overWhatIf = snap();

  byId["after-hide"].click();
  out.hidden = snap();
  out.hideAnnounced = events.filter((e) => e.startsWith("announce: The slab shows")).length;

  G().showAfter(data.pass, "Your plan");
  ev("postmortem:patient-cleared"); await settle();
  out.patientCleared = { banner: byId["after-banner"].hidden };
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


def _node(node_id, status, version, findings=0):
    return {"id": node_id, "version": version, "status": status, "pinned": True, "is_root": True,
            "version_source": "pinned", "finding_count": findings, "vulnerable": findings > 0,
            "unknown_reason": None, "metadata": {"status": "recovered"}, "osv": {"status": "checked"}}


PAYLOAD = {
    "target_environment_label": "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)",
    "nodes": [_node("requests", "conflict", "2.19.0"), _node("urllib3", "conflict", "1.24.1"),
              _node("flask", "vulnerable", "0.12.2", 1), _node("click", "healthy", "6.7")],
    "edges": [{"source": "requests", "target": "urllib3", "specifier": "<1.24,>=1.21.1", "conflict": True},
              {"source": "flask", "target": "click", "specifier": ">=2.0", "conflict": False}],
    "conflicts": [{"requirer": "requests", "required": "urllib3", "specifier": "<1.24,>=1.21.1", "pinned_version": "1.24.1"}],
    "vulnerabilities": {"flask": {"is_unknown": False, "raw_count": 1, "dedup_count": 1,
                                  "findings": [{"ids": ["GHSA-1"], "severity_label": "HIGH"}]}},
}
# A fake passing Operate: urllib3 lowered, the flask line removed (pip installs no flask).
PASS = {
    "verdict": "The patient survives", "honesty": "Constraints satisfied - runtime not tested",
    "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"},
                   {"kind": "remove_pin", "package": "flask", "new_spec": None}],
    "diff": [{"type": "removed", "text": "Flask==0.12.2", "line": 2},
             {"type": "removed", "text": "urllib3==1.24.1", "line": 9}, {"type": "added", "text": "urllib3==1.23", "line": 8}],
    "resolution": {"ok": True, "resolved": {"requests": "2.19.0", "urllib3": "1.23", "click": "6.7"}},
}
INCONCLUSIVE = {"verdict": "The surgery was inconclusive",
                "resolution": {"ok": False, "inconclusive": True, "resolved": None}}
FORCE_REMOVE = {"package": "urllib3", "impacted": [{"package": "requests", "specifier": "<1.24,>=1.21.1"}],
                "retained_shared": [], "orphaned": [], "incomplete": False, "unknown_involved": [],
                "label": "Hypothetical removal from the declared graph - not a resolver run"}


@pytest.fixture(scope="module")
def graph():
    data = {"elements": _elements(), "table": VISUAL_LANGUAGE, "payload": PAYLOAD, "pass": PASS, "dies": DIES,
            "inconclusive": INCONCLUSIVE, "forceRemove": FORCE_REMOVE}
    done = subprocess.run([NODE, "-e", GRAPH_RUNNER, str(JS_DIR)], input=json.dumps(data),
                          capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_banner_is_in_the_graph_frame_and_says_simulation():
    """**Validates: Requirements 7.7**"""
    frame = HTML[HTML.index('<div class="graph-frame">'):HTML.index('<p class="graph-hint">')]
    assert frame.index('id="after-banner"') < frame.index('id="graph"')
    assert '<div id="after-banner" class="surgery-banner after-banner" hidden>' in frame
    assert "After the surgery (simulation)" in frame
    assert "Constraints satisfied - runtime not tested. Your manifest is unchanged." in frame
    assert '<button id="after-hide" class="btn btn-bone btn-small" type="button">' in frame
    assert ".after-banner { border: 2px solid var(--calm); background: rgba(8, 22, 26, 0.94); }" in CSS


def test_overlay_marks_changed_removed_and_healed_from_the_response(graph):
    """**Validates: Requirements 7.7**"""
    assert graph["shown"] is True and graph["afterShownEvent"] is True
    on = graph["on"]
    assert on["banner"] is False
    assert on["text"].startswith("Your plan: 1 organ changes version, 1 torn artery closed, 1 organ not installed.")
    assert "still describe the uploaded patient" in on["text"]
    nodes, before = on["nodes"], graph["before"]["nodes"]
    assert nodes["urllib3"]["classes"] == ["after-changed"]
    assert nodes["urllib3"]["label"] == before["urllib3"]["label"].replace("urllib3 1.24.1", "urllib3 1.24.1 \u2192 1.23", 1)
    assert nodes["flask"]["classes"] == ["after-removed"]
    assert nodes["flask"]["label"].split("\n")[0] == "flask 0.12.2 \u2192 not installed"
    assert nodes["requests"] == before["requests"] and nodes["click"] == before["click"]
    assert on["edges"]["requests>urllib3"] == {"classes": ["after-healed"], "label": "closed (simulation)"}
    assert on["edges"]["flask>click"]["classes"] == ["after-removed"]
    assert on["organs"]["urllib3"] == {"after": "changed", "note": "After the surgery (simulation): 1.24.1 \u2192 1.23"}
    assert on["organs"]["flask"] == {"after": "removed", "note": "After the surgery (simulation): not installed"}
    assert on["organs"]["requests"] == {"after": None, "note": None}


def test_clear_puts_the_patient_back_as_uploaded(graph):
    """**Validates: Requirements 7.7**"""
    assert graph["cleared"]["banner"] is True
    assert graph["cleared"]["nodes"] == graph["before"]["nodes"]
    assert graph["cleared"]["edges"] == graph["before"]["edges"]
    assert graph["cleared"]["organs"] == graph["before"]["organs"]


def test_no_overlay_after_a_failed_or_inconclusive_surgery(graph):
    """**Validates: Requirements 7.6, 7.7**"""
    assert graph["failedShown"] is False and graph["inconclusiveShown"] is False
    assert graph["failed"]["banner"] is True and graph["failed"]["nodes"] == graph["before"]["nodes"]


def test_overlay_and_what_if_view_never_show_together(graph):
    assert graph["forceRemoved"]["banner"] is True and graph["forceRemoved"]["whatIf"] is False
    assert all(n["classes"] == [] for n in graph["forceRemoved"]["nodes"].values())
    assert graph["overWhatIf"]["banner"] is False and graph["overWhatIf"]["whatIf"] is True


def test_hide_button_and_a_new_patient_take_the_overlay_off(graph):
    assert graph["hidden"]["banner"] is True and graph["hidden"]["nodes"] == graph["before"]["nodes"]
    assert graph["hideAnnounced"] == 1
    assert graph["patientCleared"] == {"banner": True}


def test_overlay_colours_keep_contrast_and_motion_stops():
    """Labels in --calm on the stage and on the dark vessel plate; the banner text on
    its own background. **Validates: Requirements 9.2**"""
    from tests.unit.test_accessibility import JS, STAGE, contrast, hex_rgb, over

    plate = over(hex_rgb("bg"), 0.92, STAGE)
    banner = over((8, 22, 26), 0.94, STAGE)
    for fg in ("calm", "bone", "bone-dim"):
        assert contrast(hex_rgb(fg), STAGE) >= 4.5, fg
        assert contrast(hex_rgb(fg), plate) >= 4.5, fg
        assert contrast(hex_rgb(fg), banner) >= 4.5, fg
    graph_js = JS["graph.js"]
    assert "el.hasClass(AFTER_REMOVED_CLASS) || el.hasClass(HEALED_CLASS)" in graph_js


# --- part 2: when the theatre turns the overlay on and off ----------------------------

THEATRE_SCRIPT = r"""
const calls = [];
PostMortem.graph = {
  showAfter(r, title) { calls.push(["show", title, r.resolution.ok]); return true; },
  clearAfter() { calls.push(["clear"]); },
};
let next = data.survives;
global.fetch = async (url, init) => {
  const path = url.replace(/^\/api\/patients\/[^/]+/, "");
  if (path === "/plans") return reply(200, { plans: data.plans });
  if (path === "/operations") return reply(200, { ...next, operations: JSON.parse(init.body).operations });
  return reply(404, {});
};
const mark = (step) => { out[step] = { calls: calls.splice(0), status: byId["theatre-status"].textContent }; };
(async () => {
  ev("postmortem:patient-loaded", {}); await settle();
  mark("loaded");
  PostMortem.theatre.add({ kind: "set_pin", package: "urllib3", new_spec: "==1.23" });
  byId.operate.click(); await settle();
  mark("survives");
  next = data.dies;
  byId.operate.click(); await settle();
  mark("dies");
  next = data.survives;
  byId.compare.click(); await settle();
  mark("compare");
  byId["clear-tray"].click();   // the tray still holds the urllib3 pin
  mark("clearTray");
  ev("postmortem:patient-cleared"); await settle();
  mark("cleared");
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

PLANS = [{"id": k, "title": f"Plan {k}", "description": "test",
          "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}]} for k in "ABC"]


@pytest.fixture(scope="module")
def theatre():
    data = {"elements": _elements(), "payload": {"nodes": [], "conflicts": []}, "requirements": REQUIREMENTS,
            "plans": PLANS, "survives": {**SURVIVES, **SURVIVES_TEXT}, "dies": DIES,
            "suggest": {}, "versions": {}, "inconclusive": {}}
    done = subprocess.run([NODE, "-e", PRELUDE + THEATRE_SCRIPT, str(JS_DIR)], input=json.dumps(data),
                          capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_passing_operate_shows_the_overlay_and_says_so(theatre):
    """**Validates: Requirements 7.7**"""
    assert theatre["survives"]["calls"] == [["clear"], ["show", "Your plan", True]]
    assert theatre["survives"]["status"] == (
        "The patient survives: constraints satisfied, runtime not tested. The slab shows the after state as a "
        "simulation; your manifest is unchanged.")


def test_a_failed_operate_clears_and_shows_no_overlay(theatre):
    """**Validates: Requirements 7.7**"""
    assert theatre["dies"]["calls"] == [["clear"]]


def test_compare_shows_no_overlay(theatre):
    """One graph holds one after-state; Compare would seem to pick the last plan."""
    assert theatre["compare"]["calls"] == [["clear"]] * 3


def test_clear_the_tray_and_a_new_patient_take_the_overlay_off(theatre):
    """**Validates: Requirements 7.7**"""
    assert theatre["clearTray"]["calls"] == [["clear"]]
    assert theatre["loaded"]["calls"] == [["clear"]]
    assert theatre["cleared"]["calls"] == [["clear"]]
