"""
Task 18.5 in the evidence drawer (static/js/drawer.js), run under Node on a fake DOM
from templates/index.html with a controllable matchMedia:

- P1-06: a conflict organ's lede points to the cure (Set pin here, Suggest a cure in
  the theatre), never to Force remove; evidence comes before the action block; the
  drawer's "Go to the operating theatre" closes it and hands over to the theatre.
- P2-13: below 900 px the drawer is modal (aria-modal="true", the rest of <body>
  inert except the live region, Tab and Shift+Tab wrap inside, focus that escapes is
  pulled back); Escape closes it, lifts inert and returns focus. On wide screens it
  stays non-modal.

Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.visual import VISUAL_LANGUAGE
from tests.unit.test_banner_state import HTML, PAYLOAD, RESULT, _elements

NODE = shutil.which("node")
JS_DIR = Path(__file__).resolve().parents[2] / "app" / "static" / "js"
DRAWER_HTML = HTML[HTML.index('<aside id="drawer"'):]
DRAWER_HTML = DRAWER_HTML[:DRAWER_HTML.index("</aside>")]
DRAWER_IDS = re.findall(r'\bid="([^"]+)"', DRAWER_HTML)

RUNNER = r"""
const fs = require("fs");
const vm = require("vm");
const [jsDir] = process.argv.slice(1);
const data = JSON.parse(fs.readFileSync(0, "utf8"));
class El {
  constructor(tag, id, hidden) {
    this.tagName = tag; this.id = id || ""; this.hidden = Boolean(hidden);
    this.children = []; this._text = ""; this.attrs = {}; this.listeners = {};
    this.className = ""; this.disabled = false; this.isConnected = true; this.scrollTop = 0;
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
const inDrawer = new Set(data.drawerIds);
const drawer = byId.drawer;
drawer.contains = (n) => n === drawer || inDrawer.has(n.id);
drawer.querySelectorAll = () => ["drawer-close", "force-remove", "pin-version", "add-set-pin", "add-remove-pin",
                                 "drawer-go-theatre"].map((id) => byId[id]);
const skip = new El("a"); const topbar = new El("header"); const legend = new El("aside"); const footer = new El("footer");
const bodyKids = [skip, topbar, byId.slab, legend, drawer, byId.announcer, footer];
const docListeners = {};
let narrow = false;
const mqListeners = [];
global.window = global;
global.Node = El;
global.matchMedia = (q) => ({ get matches() { return q.includes("max-width: 899.98px") && narrow; },
                              addEventListener(t, f) { mqListeners.push(f); } });
global.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } };
global.document = {
  activeElement: null, body: { children: bodyKids },
  getElementById(id) { if (!(id in byId)) throw new Error("no #" + id); return byId[id]; },
  createElement(tag) { return new El(tag); },
  addEventListener(t, f) { (docListeners[t] = docListeners[t] || []).push(f); },
  dispatchEvent(e) { (docListeners[e.type] || []).forEach((f) => f(e)); return true; },
};
global.fetch = async () => ({ status: 200, ok: true, json: async () => data.result });
const calls = [];
global.PostMortemVisual = require(jsDir + "/visual.js");
global.PostMortem = {
  visualLanguage: data.table,
  current: { patientId: "p1", payload: data.payload, requirements: [] },
  announce() {},
  goToTheatre() { calls.push("goToTheatre"); },
  graph: { applySurgery() {}, clearSurgery() {}, focusOrgan() {} },
};
vm.runInThisContext(fs.readFileSync(jsDir + "/drawer.js", "utf8"), { filename: "drawer.js" });

const opener = byId["organ-list-title"];
const open = (id) => document.dispatchEvent(new CustomEvent("postmortem:organ-open", { detail: { id, opener } }));
const key = (k, shift) => {
  const e = { key: k, shiftKey: Boolean(shift), prevented: false, preventDefault() { this.prevented = true; } };
  (docListeners.keydown || []).forEach((f) => f(e));
  return e.prevented;
};
const focusin = (target) => (docListeners.focusin || []).forEach((f) => f({ target }));
const inert = () => bodyKids.map((n) => n.getAttribute("inert") !== null);
const active = () => document.activeElement && document.activeElement.id;
const out = {};

opener.focus();
open("requests");
out.wide = { modal: drawer.getAttribute("aria-modal"), inert: inert(), lede: byId["drawer-lede"].textContent,
             tabWraps: (byId["drawer-go-theatre"].focus(), key("Tab")) };
key("Escape");
out.wideClosed = { hidden: drawer.hidden, focus: active() };

narrow = true;
opener.focus();
open("requests");
out.narrow = { modal: drawer.getAttribute("aria-modal"), inert: inert(), focus: active() };
byId["drawer-go-theatre"].focus(); out.narrow.tabFromLast = [key("Tab"), active()];
byId["drawer-title"].focus(); out.narrow.shiftTabFromTitle = [key("Tab", true), active()];
byId["force-remove"].focus(); out.narrow.tabInMiddle = [key("Tab"), active()];
focusin(byId["summon"]); out.narrow.pulledBack = active();
key("Escape");
out.narrowClosed = { hidden: drawer.hidden, modal: drawer.getAttribute("aria-modal"), inert: inert(), focus: active() };

// Crossing 900 px with the drawer open switches its mode.
narrow = false; open("urllib3"); narrow = true; mqListeners.forEach((f) => f());
out.resized = { modal: drawer.getAttribute("aria-modal"), inert: inert() };

byId["drawer-go-theatre"].click();
out.goTheatre = { hidden: drawer.hidden, calls, inert: inert() };
process.stdout.write(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def run():
    if NODE is None:
        pytest.skip("Node.js is not installed")
    data = {"elements": _elements(), "payload": PAYLOAD, "result": RESULT, "table": VISUAL_LANGUAGE,
            "drawerIds": DRAWER_IDS}
    done = subprocess.run([NODE, "-e", RUNNER, str(JS_DIR)], input=json.dumps(data),
                          capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


# body children in the harness: skip link, topbar, slab, legend, drawer, announcer, footer
NOTHING_INERT = [False] * 7
BACKGROUND_INERT = [True, True, True, True, False, False, True]


def test_conflict_lede_points_to_set_pin_and_the_theatre_not_force_remove(run):
    lede = run["wide"]["lede"]
    assert "Set pin" in lede and "Suggest a cure" in lede and "operating theatre" in lede
    assert "Force remove" not in lede and "bleed" not in lede


def test_evidence_comes_before_the_action_block():
    assert DRAWER_HTML.index('id="drawer-lede"') < DRAWER_HTML.index('id="drawer-body"') \
        < DRAWER_HTML.index('id="drawer-actions"')
    actions = DRAWER_HTML[DRAWER_HTML.index('id="drawer-actions"'):]
    for control in ("force-remove", "pin-version", "add-set-pin", "drawer-go-theatre"):
        assert f'id="{control}"' in actions, control


def test_wide_screens_keep_the_non_modal_drawer(run):
    """**Validates: Requirements 9.3**"""
    assert run["wide"]["modal"] == "false" and run["wide"]["inert"] == NOTHING_INERT
    assert run["wide"]["tabWraps"] is False
    assert run["wideClosed"] == {"hidden": True, "focus": "organ-list-title"}


def test_narrow_screens_make_the_drawer_modal_and_trap_focus(run):
    """**Validates: Requirements 9.3**"""
    n = run["narrow"]
    assert n["modal"] == "true" and n["inert"] == BACKGROUND_INERT
    assert n["focus"] == "drawer-title"
    assert n["tabFromLast"] == [True, "drawer-close"]
    assert n["shiftTabFromTitle"] == [True, "drawer-go-theatre"]
    assert n["tabInMiddle"] == [False, "force-remove"]
    assert n["pulledBack"] == "drawer-title"


def test_escape_closes_the_modal_drawer_lifts_inert_and_returns_focus(run):
    """**Validates: Requirements 9.3**"""
    assert run["narrowClosed"] == {"hidden": True, "modal": "false", "inert": NOTHING_INERT,
                                   "focus": "organ-list-title"}


def test_crossing_900px_switches_an_open_drawer_to_modal(run):
    assert run["resized"] == {"modal": "true", "inert": BACKGROUND_INERT}


def test_go_to_the_theatre_closes_the_drawer_and_hands_over(run):
    assert run["goTheatre"] == {"hidden": True, "calls": ["goToTheatre"], "inert": NOTHING_INERT}
