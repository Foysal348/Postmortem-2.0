"""
Force-remove races and the torn-artery drawer, run on the real static/js/drawer.js
under Node with a fake DOM (from templates/index.html) and a fetch whose answers the
test releases by hand.

- A force remove still in flight when another organ opens is cancelled; its answer, if
  it arrives anyway, is ignored (no banner, no what-if view, button usable again).
- An answer that arrives after a new patient loaded is ignored.
- A normal force remove still shows the banner (control).
- Opened from a torn artery (section "conflict"), the drawer shows the conflict first.

Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.visual import VISUAL_LANGUAGE
from tests.unit.test_banner_state import PAYLOAD, RESULT, _elements

NODE = shutil.which("node")
JS_DIR = Path(__file__).resolve().parents[2] / "app" / "static" / "js"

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
  getElementById(id) { if (!(id in byId)) throw new Error("no #" + id); return byId[id]; },
  createElement(tag) { return new El(tag); },
  addEventListener(t, f) { (docListeners[t] = docListeners[t] || []).push(f); },
  dispatchEvent(e) { (docListeners[e.type] || []).forEach((f) => f(e)); return true; },
};

const log = [];
const pending = [];
let ignoreAbort = false;
global.fetch = (url, init) => new Promise((resolve, reject) => {
  const entry = { pkg: JSON.parse(init.body).package, ignoreAbort,
                  answer: () => resolve({ status: 200, ok: true, json: async () => data.result }) };
  if (init.signal) init.signal.addEventListener("abort", () => {
    if (entry.ignoreAbort) return;
    const e = new Error("aborted"); e.name = "AbortError"; reject(e);
  });
  pending.push(entry);
  log.push(["fetch", entry.pkg]);
});
global.PostMortemVisual = require(jsDir + "/visual.js");
global.PostMortem = {
  visualLanguage: data.table,
  current: { patientId: "p1", payload: data.payload, requirements: [] },
  announce() {},
  graph: { applySurgery() { log.push(["applySurgery"]); }, clearSurgery() { log.push(["clearSurgery"]); }, focusOrgan() {} },
};
vm.runInThisContext(fs.readFileSync(jsDir + "/drawer.js", "utf8"), { filename: "drawer.js" });

const tick = () => new Promise((r) => setTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 5; i++) await tick(); };
const open = (id, section) => document.dispatchEvent(new CustomEvent("postmortem:organ-open", { detail: { id, opener: null, section } }));
const loaded = () => document.dispatchEvent(new CustomEvent("postmortem:patient-loaded", { detail: {} }));
const out = {};
const snap = () => ({ banner: byId["surgery-banner"].hidden, button: byId["force-remove"].disabled,
                      label: byId["force-remove"].textContent, applies: log.filter((x) => x[0] === "applySurgery").length });

(async () => {
  loaded();
  // 1. Another organ opens while a force remove is in flight; the late answer is ignored.
  open("urllib3"); byId["force-remove"].click(); await settle();
  out.inFlight = snap();
  ignoreAbort = true;               // pretend the network ignores the abort and answers anyway
  open("urllib3"); ignoreAbort = false;
  open("requests");
  out.afterSwitch = snap();
  pending.forEach((p) => p.answer()); pending.length = 0; await settle();
  out.lateAnswer = snap();

  // 2. A new patient arrives while a force remove is in flight.
  open("urllib3"); ignoreAbort = true; byId["force-remove"].click(); ignoreAbort = false; await settle();
  PostMortem.current = { patientId: "p2", payload: data.payload, requirements: [] };
  loaded();
  pending.forEach((p) => p.answer()); pending.length = 0; await settle();
  out.newPatient = snap();

  // 3. Control: an undisturbed force remove shows the banner.
  open("urllib3"); byId["force-remove"].click(); await settle();
  pending.forEach((p) => p.answer()); pending.length = 0; await settle();
  out.control = snap();

  // 4. Torn artery: conflict section first; a plain open keeps the chart first.
  open("requests", "conflict");
  out.conflictFirst = byId["drawer-body"].children.map((s) => s.children[0] && s.children[0].textContent);
  open("requests");
  out.plainFirst = byId["drawer-body"].children.map((s) => s.children[0] && s.children[0].textContent);

  out.fetches = log.filter((x) => x[0] === "fetch").length;
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


@pytest.fixture(scope="module")
def run():
    if NODE is None:
        pytest.skip("Node.js is not installed")
    done = subprocess.run(
        [NODE, "-e", RUNNER, str(JS_DIR)],
        input=json.dumps({"elements": _elements(), "payload": PAYLOAD, "result": RESULT, "table": VISUAL_LANGUAGE}),
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_button_is_busy_while_a_cut_is_in_flight(run):
    assert run["inFlight"]["button"] is True
    assert run["inFlight"]["banner"] is True


def test_opening_another_organ_cancels_and_rearms_the_button(run):
    assert run["afterSwitch"]["button"] is False
    assert run["afterSwitch"]["label"] == "Force remove (hypothetical)"


def test_a_late_answer_for_a_cancelled_cut_is_ignored(run):
    assert run["lateAnswer"]["banner"] is True
    assert run["lateAnswer"]["applies"] == 0


def test_an_answer_for_the_previous_patient_is_ignored(run):
    assert run["newPatient"]["banner"] is True
    assert run["newPatient"]["applies"] == 0


def test_an_undisturbed_cut_still_shows_the_banner(run):
    assert run["control"]["banner"] is False
    assert run["control"]["applies"] == 1


def test_torn_artery_opens_the_drawer_with_the_conflict_first(run):
    assert run["conflictFirst"][0] == "Torn arteries"
    assert run["plainFirst"][0] == "The chart"
    assert "Torn arteries" in run["plainFirst"]