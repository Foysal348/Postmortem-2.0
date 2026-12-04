"""
Task 20.1 (judge-1 P0 4): while the after-surgery overlay is on, the header chips still
count the patient as uploaded, so a note beside them says so and the list's accessible
name says "as uploaded". static/js/app.js, graph.js and theatre.js run together on the
patient-view harness (test_patient_view_js.py) with a MutationObserver stand-in that
reports changes of #after-banner's hidden flag, as a browser does for the attribute.

Checks the note appears with the overlay and goes on every way the overlay goes:
"Show the patient as uploaded", Clear the tray, another surgery, a force remove and a
new patient. Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from app.visual import VISUAL_LANGUAGE
from tests.unit.test_banner_state import HTML, _elements
from tests.unit.test_patient_view_js import JS_DIR, NODE, PAYLOAD, RUNNER

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

# Reports a change of the observed element's hidden flag, asynchronously like the DOM.
OBSERVER = r"""
global.MutationObserver = class {
  constructor(cb) { this.cb = cb; }
  observe(target, opts) {
    if (!opts || !opts.attributes || !(opts.attributeFilter || []).includes("hidden")) return;
    const cb = this.cb;
    let value = target.hidden;
    Object.defineProperty(target, "hidden", {
      configurable: true,
      get() { return value; },
      set(v) {
        const was = value; value = Boolean(v);
        if (was !== value) queueMicrotask(() => cb([{ type: "attributes", attributeName: "hidden", target }]));
      },
    });
  }
  disconnect() {}
};
"""

SCRIPT = r"""
vm.runInThisContext(fs.readFileSync(jsDir + "/theatre.js", "utf8"), { filename: "theatre.js" });
const tick = () => new Promise((r) => setTimeout(r, 0));
const settle = async () => { for (let i = 0; i < 8; i += 1) await tick(); };
const baseFetch = global.fetch;
let answer = data.pass;
global.fetch = async (url, init) => {
  if (url.endsWith("/operations")) {
    const ops = JSON.parse(init.body).operations;
    return { ok: true, status: 200, json: async () => ({ ...answer, operations: ops }) };
  }
  if (url.endsWith("/plans")) return { ok: true, status: 200, json: async () => ({ plans: [] }) };
  return baseFetch(url, init);
};
const snap = () => ({ note: !byId["chips-as-uploaded"].hidden, banner: !byId["after-banner"].hidden,
                      name: byId["status-chips"].getAttribute("aria-label") });
const pin = { kind: "set_pin", package: "urllib3", new_spec: "==1.23" };
const operate = async (body) => { answer = body; PostMortem.theatre.add(pin); byId.operate.fire("click"); await settle(); };
const out = {};
(async () => {
  byId.summon.fire("click"); await settle();
  out.loaded = snap();
  await operate(data.pass);
  out.shown = snap();
  byId["after-hide"].fire("click"); await settle();
  out.hideButton = snap();

  await operate(data.pass);
  byId["clear-tray"].fire("click"); await settle();
  out.clearTray = snap();

  await operate(data.pass);
  out.shownAgain = snap();
  await operate(data.dies);
  out.anotherSurgery = snap();

  await operate(data.pass);
  PostMortem.graph.applySurgery(data.forceRemove); await settle();   // what drawer.js calls on Force remove
  out.forceRemove = snap();

  await operate(data.pass);
  byId["new-patient"].fire("click"); await settle();
  out.newPatient = snap();
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

RESOLVED = {n["id"]: n["version"] for n in PAYLOAD["nodes"]} | {"urllib3": "1.23"}
PASS = {"verdict": "The patient survives", "honesty": "Constraints satisfied - runtime not tested",
        "diff": [{"type": "removed", "text": "urllib3==1.24.1", "line": 9},
                 {"type": "added", "text": "urllib3==1.23", "line": 9}],
        "resolution": {"ok": True, "resolved": RESOLVED, "error": None},
        "osv_before": {}, "osv_after": {k: {"version": v, "dedup_count": 0, "is_unknown": False}
                                        for k, v in RESOLVED.items()}}
DIES = {"verdict": "The patient dies on the table", "honesty": "Constraints not satisfied - runtime not tested",
        "diff": [], "resolution": {"ok": False, "resolved": None, "error": "ERROR: ResolutionImpossible"},
        "osv_before": {}, "osv_after": None}
FORCE_REMOVE = {"package": "urllib3", "impacted": [{"package": "requests", "specifier": "<1.24,>=1.21.1"}],
                "retained_shared": [], "orphaned": [], "incomplete": False, "unknown_involved": [],
                "label": "Hypothetical removal from the declared graph - not a resolver run"}

OFF = {"note": False, "banner": False, "name": "Organs by status"}
ON = {"note": True, "banner": True, "name": "Organs by status, as uploaded"}


@pytest.fixture(scope="module")
def run():
    runner = RUNNER[:RUNNER.index("const tick")]
    data = {"elements": _elements(), "payload": PAYLOAD, "table": VISUAL_LANGUAGE, "calm": PAYLOAD,
            "legendOpenInTemplate": False, "pass": PASS, "dies": DIES, "forceRemove": FORCE_REMOVE}
    done = subprocess.run([NODE, "-e", OBSERVER + runner + SCRIPT, str(JS_DIR)], input=json.dumps(data),
                          capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_note_is_in_the_header_next_to_the_chips_and_hidden_at_first():
    card = HTML[HTML.index('<div class="patient-card">'):HTML.index('<p class="target">')]
    assert card.index('id="status-chips"') < card.index('id="chips-as-uploaded"')
    assert '<p class="chips-note" id="chips-as-uploaded" hidden>' in card


def test_the_header_says_as_uploaded_while_the_overlay_is_on(run):
    """**Validates: Requirements 7.7, 9.4**"""
    assert run["loaded"] == OFF
    assert run["shown"] == ON and run["shownAgain"] == ON
    # The fake DOM holds ids only; the note's text is the template's.
    assert 'id="chips-as-uploaded" hidden>Counts as uploaded, before the rehearsed surgery</p>' in HTML


@pytest.mark.parametrize("path", ["hideButton", "clearTray", "anotherSurgery", "forceRemove", "newPatient"])
def test_every_way_the_overlay_goes_takes_the_note_away(run, path):
    """**Validates: Requirements 7.7**"""
    assert run[path] == OFF
