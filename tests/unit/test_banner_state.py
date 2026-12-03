"""
The what-if banner ("Hypothetical removal - not a resolver run") state machine.

Bug seen in a real browser: the banner showed on a freshly loaded patient because
`.surgery-banner { display: grid }` overrode the `hidden` attribute. These tests check
the CSS rule that keeps `hidden` winning, and run the real static/js/drawer.js under
Node, with a small fake DOM built from the element ids and `hidden` attributes in
templates/index.html, through every transition:

  load patient -> hidden; Force remove -> shown (before the graph re-fits);
  Restore -> hidden; new patient or cleared slab while shown -> hidden.

The Node part is skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.visual import VISUAL_LANGUAGE

APP = Path(__file__).resolve().parents[2] / "app"
HTML = (APP / "templates" / "index.html").read_text(encoding="utf-8")
CSS = (APP / "static" / "css" / "app.css").read_text(encoding="utf-8")
NODE = shutil.which("node")

RUNNER = r"""
const fs = require("fs");
const vm = require("vm");
const [jsDir] = process.argv.slice(1);
const data = JSON.parse(fs.readFileSync(0, "utf8"));

class El {
  constructor(tag, id, hidden) {
    this.tagName = tag; this.id = id || ""; this.hidden = Boolean(hidden);
    this.children = []; this._text = ""; this.attrs = {}; this.listeners = {};
    this.className = ""; this.disabled = false; this.isConnected = true;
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
  click() { (this.listeners.click || []).forEach((f) => f({ type: "click", target: this })); }
  focus() { document.activeElement = this; }
}

const byId = {};
data.elements.forEach(([tag, id, hidden]) => { byId[id] = new El(tag, id, hidden); });
const docListeners = {};
global.window = global;
global.Node = El;
global.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } };
global.document = {
  activeElement: null,
  getElementById(id) {
    if (!(id in byId)) throw new Error("drawer.js asked for #" + id + ", which index.html does not have");
    return byId[id];
  },
  createElement(tag) { return new El(tag); },
  addEventListener(t, f) { (docListeners[t] = docListeners[t] || []).push(f); },
  dispatchEvent(e) { (docListeners[e.type] || []).forEach((f) => f(e)); return true; },
};
const banner = () => byId["surgery-banner"];
const log = [];
global.fetch = async (url, init) => {
  log.push(["fetch", url, JSON.parse(init.body).package]);
  return { status: 200, ok: true, json: async () => data.result };
};
global.PostMortemVisual = require(jsDir + "/visual.js");
global.PostMortem = {
  visualLanguage: data.table,
  current: { patientId: "p1", payload: data.payload, requirements: [] },
  announce(text) { log.push(["announce", text]); },
  graph: {
    applySurgery() { log.push(["applySurgery", "banner hidden=" + banner().hidden]); },
    clearSurgery() { log.push(["clearSurgery", "banner hidden=" + banner().hidden]); },
    focusOrgan() {},
  },
};
vm.runInThisContext(fs.readFileSync(jsDir + "/drawer.js", "utf8"), { filename: "drawer.js" });

const tick = () => new Promise((r) => setTimeout(r, 0));
const states = [];
const snap = (step) => states.push({ step, banner: banner().hidden, drawer: byId.drawer.hidden });
const loaded = () => document.dispatchEvent(new CustomEvent("postmortem:patient-loaded", { detail: {} }));
const cleared = () => document.dispatchEvent(new CustomEvent("postmortem:patient-cleared"));
const open = (id) => document.dispatchEvent(new CustomEvent("postmortem:organ-open", { detail: { id, opener: null } }));
async function cut(id) { open(id); byId["force-remove"].click(); await tick(); await tick(); }

(async () => {
  snap("page");
  loaded(); snap("loaded");
  banner().hidden = false; loaded(); snap("loaded-over-stale-banner");
  open("urllib3"); snap("drawer-open");
  byId["force-remove"].click(); await tick(); await tick(); snap("force-removed");
  byId["surgery-restore"].click(); snap("restored");
  await cut("urllib3"); snap("force-removed-again");
  loaded(); snap("new-patient");
  await cut("urllib3"); snap("force-removed-third");
  cleared(); snap("cleared");
  process.stdout.write(JSON.stringify({ states, log }));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

PAYLOAD = {
    "target_environment_label": "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)",
    "nodes": [
        {"id": "requests", "version": "2.19.0", "requested_spec": "==2.19.0", "is_root": True,
         "status": "conflict", "unknown_reason": None, "metadata": {"status": "recovered"},
         "evidence": {"source": "pypi-json", "url": "https://pypi.org/pypi/requests/2.19.0/json",
                      "fetched_at": "2026-11-30T10:00:00Z"},
         "osv": {"status": "checked"}, "vulnerable": False, "finding_count": 0},
        {"id": "urllib3", "version": "1.24.1", "requested_spec": "==1.24.1", "is_root": True,
         "status": "conflict", "unknown_reason": None, "metadata": {"status": "recovered"},
         "evidence": {"source": "pypi-json", "url": "https://pypi.org/pypi/urllib3/1.24.1/json",
                      "fetched_at": "2026-11-30T10:00:00Z"},
         "osv": {"status": "checked"}, "vulnerable": False, "finding_count": 0},
    ],
    "edges": [{"source": "requests", "target": "urllib3", "specifier": "<1.24,>=1.21.1", "marker": None,
               "conflict": True, "evidence": {"source": "pypi-json"}}],
    "conflicts": [{"requirer": "requests", "required": "urllib3", "specifier": "<1.24,>=1.21.1",
                   "pinned_version": "1.24.1", "evidence": {"source": "pypi-json"}}],
    "vulnerabilities": {
        "requests": {"is_unknown": False, "raw_count": 0, "dedup_count": 0, "findings": []},
        "urllib3": {"is_unknown": False, "raw_count": 0, "dedup_count": 0, "findings": []},
    },
}
RESULT = {
    "package": "urllib3",
    "impacted": [{"package": "requests", "specifier": "<1.24,>=1.21.1"}],
    "retained_shared": [], "orphaned": [], "incomplete": False, "unknown_involved": [],
    "label": "Hypothetical removal from the declared graph - not a resolver run",
}


def _elements():
    """(tag, id, hidden) for every element with an id in index.html."""
    out = []
    for m in re.finditer(r"<([a-z0-9]+)\b([^>]*)>", HTML):
        attrs = m.group(2)
        found = re.search(r'\bid="([^"]+)"', attrs)
        if found:
            out.append((m.group(1), found.group(1), bool(re.search(r"\shidden(\s|$|>)", attrs + " "))))
    return out


def test_hidden_attribute_always_wins_over_display_rules():
    rule = "[hidden] { display: none !important; }"
    assert rule in CSS
    banner_rule = CSS[CSS.index(".surgery-banner {"):]
    assert "display: grid;" in banner_rule[:banner_rule.index("}")], "the case this rule exists for"


def test_banner_starts_hidden_in_the_template():
    assert dict((i, h) for _, i, h in _elements())["surgery-banner"] is True


@pytest.fixture(scope="module")
def run():
    if NODE is None:
        pytest.skip("Node.js is not installed")
    done = subprocess.run(
        [NODE, "-e", RUNNER, str(APP / "static" / "js")],
        input=json.dumps({"elements": _elements(), "payload": PAYLOAD, "result": RESULT, "table": VISUAL_LANGUAGE}),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    return {s["step"]: s for s in out["states"]}, out["log"]


EXPECTED_BANNER_HIDDEN = {
    "page": True,
    "loaded": True,
    "loaded-over-stale-banner": True,
    "drawer-open": True,
    "force-removed": False,
    "restored": True,
    "force-removed-again": False,
    "new-patient": True,
    "force-removed-third": False,
    "cleared": True,
}


@pytest.mark.parametrize("step", list(EXPECTED_BANNER_HIDDEN))
def test_banner_visibility_through_every_transition(run, step):
    states, _ = run
    assert states[step]["banner"] is EXPECTED_BANNER_HIDDEN[step], step


def test_drawer_opens_then_closes_after_force_remove(run):
    states, _ = run
    assert states["drawer-open"]["drawer"] is False
    assert states["force-removed"]["drawer"] is True


def test_only_force_remove_shows_the_banner_and_graph_fits_after_it(run):
    _, log = run
    applies = [entry for entry in log if entry[0] == "applySurgery"]
    assert len(applies) == 3
    assert all(entry[1] == "banner hidden=false" for entry in applies)
    assert [entry[2] for entry in log if entry[0] == "fetch"] == ["urllib3"] * 3


def test_restore_and_new_patients_clear_the_what_if_view(run):
    _, log = run
    clears = [entry for entry in log if entry[0] == "clearSurgery"]
    assert len(clears) == 3
    assert all(entry[1] == "banner hidden=true" for entry in clears)