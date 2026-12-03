"""
The operating theatre front end (static/js/theatre.js), run under Node on a fake DOM
built from templates/index.html, with a scripted fetch. Checks the full journey:
plans appear for the demo, the drawer lists versions and adds Set pin / Remove pin to
the tray, Suggest a cure fills the tray, Operate shows the verdict with its honesty
line, an exact red/green diff, OSV before vs after and resolved versions, the monitor
turns "survives" only on a pass, Compare shows two cards side by side, a dying patient
shows pip's message, 429 shows the ghost message, stale answers are ignored, and Clear
hands the monitor back. Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.unit.test_banner_state import _elements

NODE = shutil.which("node")
JS_DIR = Path(__file__).resolve().parents[2] / "app" / "static" / "js"

DIFF = [
    {"type": "unchanged", "text": "Flask==0.12.2", "line": 2},
    {"type": "removed", "text": "MarkupSafe==1.0", "line": 5},
    {"type": "removed", "text": "itsdangerous==0.24", "line": 6},
    {"type": "added", "text": "MarkupSafe==2.1.3", "line": 5},
    {"type": "added", "text": "itsdangerous==1.1.0", "line": 6},
    {"type": "removed", "text": "urllib3==1.24.1", "line": 9},
    {"type": "added", "text": "urllib3==1.23", "line": 9},
]
SURVIVES = {
    "verdict": "The patient survives",
    "honesty": "Constraints satisfied - runtime not tested",
    "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}],
    "diff": DIFF,
    "resolution": {"ok": True, "resolved": {"urllib3": "1.23", "flask": "0.12.2", "markupsafe": "2.1.3"}, "error": None,
                   "label": "Constraints satisfied - runtime not tested"},
    "osv_before": {"urllib3": {"version": "1.24.1", "dedup_count": 13}, "flask": {"version": "0.12.2", "dedup_count": 4},
                   "markupsafe": {"version": "1.0", "dedup_count": 0}},
    "osv_after": {"urllib3": {"version": "1.23", "dedup_count": 12}, "flask": {"version": "0.12.2", "dedup_count": 4},
                  "markupsafe": {"version": "2.1.3", "dedup_count": 0}},
    "notes": [],
}
DIES = {
    "verdict": "The patient dies on the table",
    "honesty": "Constraints not satisfied for CPython 3.12 - runtime not tested",
    "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.24.1"}],
    "diff": [{"type": "unchanged", "text": "urllib3==1.24.1", "line": 9}],
    "resolution": {"ok": False, "resolved": None, "label": "No installable set",
                   "error": "ERROR: Cannot install requests==2.19.0 and urllib3==1.24.1\nHint: no wheel of markupsafe==1.0"},
    "osv_before": {"urllib3": {"version": "1.24.1", "dedup_count": 13}}, "osv_after": None, "notes": [],
}
INCONCLUSIVE = {
    "verdict": "The surgery was inconclusive",
    "honesty": "The resolver did not finish for CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17): "
               "nothing is known about these constraints",
    "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.22"}],
    "diff": [{"type": "removed", "text": "urllib3==1.24.1", "line": 9}, {"type": "added", "text": "urllib3==1.22", "line": 9}],
    "resolution": {"ok": False, "inconclusive": True, "resolved": None, "label": "Inconclusive: the resolver did not finish",
                   "error": "Inconclusive: pip could not reach the package index. pip says:\nERROR: Max retries exceeded"},
    "osv_before": {"urllib3": {"version": "1.24.1", "dedup_count": 13}}, "osv_after": None, "notes": [],
}
PLANS = [
    {"id": "A", "title": "Plan A", "description": "lower urllib3", "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}]},
    {"id": "B", "title": "Plan B", "description": "raise requests", "operations": [{"kind": "set_pin", "package": "requests", "new_spec": "==2.20.0"}]},
]
SUGGEST = {
    "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"},
                   {"kind": "set_pin", "package": "markupsafe", "new_spec": "==2.1.3"},
                   {"kind": "set_pin", "package": "itsdangerous", "new_spec": "==1.1.0"}],
    "reasons": [{"package": "urllib3", "reason": "Highest release that every requirer allows"}],
    "notes": [], "label": "A suggestion, not a verdict. Click Operate to check it with the resolver.",
}
VERSIONS = {"package": "urllib3", "versions": [
    {"version": "2.0.0a1", "target_wheel": True, "prerelease": True, "yanked": False, "sdist_only": False},
    {"version": "1.24.1", "target_wheel": True, "prerelease": False, "yanked": False, "sdist_only": False},
    {"version": "1.23", "target_wheel": True, "prerelease": False, "yanked": False, "sdist_only": False},
    {"version": "1.0", "target_wheel": False, "prerelease": False, "yanked": False, "sdist_only": True},
]}
PAYLOAD = {"nodes": [{"id": "urllib3", "version": "1.24.1", "is_root": True, "status": "conflict"},
                     {"id": "certifi", "version": None, "is_root": False, "status": "unknown"}]}
REQUIREMENTS = [{"canonical_name": "urllib3", "specifier": "==1.24.1"}, {"canonical_name": "flask", "specifier": "==0.12.2"},
                {"canonical_name": "markupsafe", "specifier": "==1.0"}]

RUNNER = r"""
const fs = require("fs");
const vm = require("vm");
const [jsDir] = process.argv.slice(1);
const data = JSON.parse(fs.readFileSync(0, "utf8"));

class El {
  constructor(tag, id, hidden) {
    this.tagName = (tag || "").toUpperCase(); this.id = id || ""; this.hidden = Boolean(hidden);
    this.children = []; this._text = ""; this.attrs = {}; this.listeners = {};
    this.className = ""; this.disabled = false; this.value = ""; this.tabIndex = 0; this.type = "";
  }
  get textContent() { return this._text + this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join(""); }
  set textContent(v) { this._text = String(v); this.children = []; }
  append(...xs) { this.children.push(...xs); }
  replaceChildren(...xs) { this._text = ""; this.children = [...xs]; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  click() { if (!this.disabled) (this.listeners.click || []).forEach((f) => f({ type: "click", target: this })); }
  dispatch(t) { (this.listeners[t] || []).forEach((f) => f({ type: t, target: this })); }
  focus() { document.activeElement = this; }
}
const walk = (n, out = []) => { if (n && typeof n === "object") { out.push(n); n.children.forEach((c) => walk(c, out)); } return out; };
const find = (root, pred) => walk(root).filter((n) => n !== root && pred(n));

const byId = {};
data.elements.forEach(([tag, id, hidden]) => { byId[id] = new El(tag, id, hidden); });
const docListeners = {};
global.window = global;
global.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init && init.detail; } };
global.document = {
  activeElement: null,
  getElementById(id) { if (!(id in byId)) throw new Error("no #" + id); return byId[id]; },
  createElement(tag) { return new El(tag); },
  addEventListener(t, f) { (docListeners[t] = docListeners[t] || []).push(f); },
  dispatchEvent(e) { (docListeners[e.type] || []).forEach((f) => f(e)); return true; },
};

const log = [];
let mode = "ok";
let hold = null;
const reply = (status, body) => ({ status, ok: status >= 200 && status < 300, json: async () => body });
global.fetch = async (url, init) => {
  const path = url.replace(/^\/api\/patients\/[^/]+/, "");
  const body = init && init.body ? JSON.parse(init.body) : null;
  log.push(["fetch", path, body]);
  if (hold) await hold;
  if (path === "/plans") return reply(200, { plans: data.plans });
  if (path.startsWith("/versions/")) return reply(200, data.versions);
  if (path === "/suggest") return reply(200, data.suggest);
  if (path === "/operations") {
    if (mode === "busy") return reply(429, { detail: "The operating theatre is occupied: wait a few seconds." });
    const pins = (body.operations || []).map((o) => o.package + (o.new_spec || "")).join(" ");
    if (pins.includes("urllib3==1.22")) return reply(200, data.inconclusive);
    return reply(200, pins.includes("urllib3==1.24.1") ? data.dies : { ...data.survives, operations: body.operations });
  }
  return reply(404, {});
};
global.PostMortem = {
  visualLanguage: {},
  current: { patientId: "p1", payload: data.payload, requirements: data.requirements },
  announce(t) { log.push(["announce", t]); },
  setMonitor(k, d) { log.push(["setMonitor", k, d]); },
  restoreMonitor() { log.push(["restoreMonitor"]); },
};
vm.runInThisContext(fs.readFileSync(jsDir + "/theatre.js", "utf8"), { filename: "theatre.js" });

const settle = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setTimeout(r, 0)); };
const ev = (type, detail) => document.dispatchEvent(new CustomEvent(type, { detail }));
const cards = () => byId["theatre-results"].children.filter((c) => c.tagName === "ARTICLE");
const extras = () => byId["theatre-results"].children.filter((c) => c.tagName !== "ARTICLE").map((c) => ({ className: c.className, text: c.textContent }));
const describe = (c) => ({
  className: c.className,
  verdict: (find(c, (n) => n.className === "verdict")[0] || {}).textContent,
  honesty: (find(c, (n) => n.className === "honesty")[0] || {}).textContent,
  dels: find(c, (n) => n.tagName === "DEL").map((n) => n.textContent),
  inss: find(c, (n) => n.tagName === "INS").map((n) => n.textContent),
  h5: find(c, (n) => n.tagName === "H5").map((n) => n.textContent),
  osv: (find(c, (n) => n.className === "osv-totals")[0] || {}).textContent,
  coroner: (find(c, (n) => n.tagName === "PRE")[0] || {}).textContent,
  text: c.textContent,
});
const trayOps = () => find(byId["tray-list"], (n) => n.className === "tray-op").map((n) => n.textContent);
const out = {};

(async () => {
  out.initial = { operate: byId.operate.disabled, empty: byId["tray-empty"].hidden };
  ev("postmortem:patient-loaded", {}); await settle();
  out.plans = { hidden: byId.plans.hidden, count: byId["plan-list"].children.length };

  ev("postmortem:organ-open", { id: "urllib3" }); await settle();
  const options = byId["pin-version"].children;
  out.drawer = { options: options.map((o) => o.textContent), preselected: byId["pin-version"].value,
                 removable: byId["add-remove-pin"].disabled === false, setEnabled: byId["add-set-pin"].disabled === false };
  byId["pin-version"].value = "1.23"; byId["pin-version"].dispatch("change");
  byId["add-set-pin"].click();
  byId["add-remove-pin"].click();
  out.trayAfterDrawer = trayOps();
  ev("postmortem:organ-open", { id: "certifi" }); await settle();
  out.transitiveRemovable = byId["add-remove-pin"].disabled === false;
  out.transitiveNote = byId["pin-note"].textContent;

  byId.suggest.click(); await settle();
  out.suggested = { tray: trayOps(), label: byId["tray-label"].hidden ? null : byId["tray-label"].textContent,
                    reasons: find(byId["tray-list"], (n) => n.className === "tray-reason").map((n) => n.textContent) };

  byId.operate.click(); await settle();
  out.operate = { cards: cards().length, card: describe(cards()[0]), focusedHeading: document.activeElement && document.activeElement.textContent,
                  monitor: log.filter((x) => x[0].endsWith("Monitor")).slice(-1)[0],
                  sent: log.filter((x) => x[1] === "/operations").slice(-1)[0][2] };

  byId.compare.click(); await settle();
  out.compare = { cards: cards().length, className: byId["theatre-results"].className, cards2: cards().map(describe),
                  extras: extras(), monitor: log.filter((x) => x[0].endsWith("Monitor")).slice(-1)[0] };

  PostMortem.theatre.add({ kind: "set_pin", package: "urllib3", new_spec: "==1.24.1" });
  out.replaced = trayOps().filter((t) => t.includes("urllib3"));
  byId.operate.click(); await settle();
  out.dies = { card: describe(cards()[0]), monitor: log.filter((x) => x[0].endsWith("Monitor")).slice(-1)[0] };

  PostMortem.theatre.add({ kind: "set_pin", package: "urllib3", new_spec: "==1.22" });
  byId.operate.click(); await settle();
  out.inconclusive = { card: describe(cards()[0]), monitor: log.filter((x) => x[0].endsWith("Monitor")).slice(-1)[0],
                       status: byId["theatre-status"].textContent };

  mode = "busy"; byId.operate.click(); await settle(); mode = "ok";
  out.busy = { status: byId["theatre-status"].textContent, card: describe(cards()[0]) };

  let release; hold = new Promise((r) => { release = r; });
  byId.operate.click(); await settle();
  out.inFlight = { operate: byId.operate.disabled, busy: byId.theatre.getAttribute("aria-busy") };
  ev("postmortem:patient-cleared"); release(); hold = null; await settle();
  out.stale = { cards: cards().length, tray: trayOps(), operate: byId.operate.disabled };

  PostMortem.theatre.add({ kind: "remove_pin", package: "markupsafe" });
  byId["clear-tray"].click();
  out.cleared = { tray: trayOps(), monitor: log.filter((x) => x[0].endsWith("Monitor")).slice(-1)[0] };
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


@pytest.fixture(scope="module")
def run():
    if NODE is None:
        pytest.skip("Node.js is not installed")
    data = {"elements": _elements(), "plans": PLANS, "suggest": SUGGEST, "versions": VERSIONS, "survives": SURVIVES,
            "dies": DIES, "inconclusive": INCONCLUSIVE, "payload": PAYLOAD, "requirements": REQUIREMENTS}
    done = subprocess.run([NODE, "-e", RUNNER, str(JS_DIR)], input=json.dumps(data),
                          capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_operate_starts_disabled_with_an_empty_tray(run):
    assert run["initial"] == {"operate": True, "empty": False}


def test_demo_plans_appear(run):
    """The demo's candidate plans are listed for comparison. **Validates: Requirements 7.5**"""
    assert run["plans"] == {"hidden": False, "count": 2}


def test_drawer_lists_versions_and_marks_target_wheels(run):
    d = run["drawer"]
    assert d["options"][1] == "1.24.1 \u2014 wheel for the target (current pin)"
    assert d["options"][3] == "1.0 \u2014 sdist only, the resolver will refuse it"
    assert "prerelease" in d["options"][0]
    assert d["preselected"] == "1.24.1"
    assert d["removable"] and d["setEnabled"]


def test_drawer_buttons_add_to_the_tray_one_operation_per_package(run):
    assert run["trayAfterDrawer"] == ["Remove the pin on urllib3"]


def test_transitive_organs_cannot_remove_a_pin(run):
    assert run["transitiveRemovable"] is False
    assert "Not listed in your manifest" in run["transitiveNote"]


def test_suggest_fills_the_tray_with_reasons_and_label(run):
    s = run["suggested"]
    assert s["tray"] == ["Set urllib3==1.23", "Set markupsafe==2.1.3", "Set itsdangerous==1.1.0"]
    assert s["reasons"] == ["Highest release that every requirer allows"]
    assert "not a verdict" in s["label"]


def test_operate_shows_verdict_honesty_exact_diff_osv_and_resolved(run):
    o = run["operate"]
    c = o["card"]
    assert o["cards"] == 1 and "result-survives" in c["className"]
    assert c["verdict"].endswith("The patient survives")
    assert c["honesty"] == "Constraints satisfied - runtime not tested"
    assert c["h5"][0] == "3 lines changed"
    assert c["dels"] == ["\u2212 line 5: MarkupSafe==1.0", "\u2212 line 6: itsdangerous==0.24", "\u2212 line 9: urllib3==1.24.1"]
    assert c["inss"] == ["+ line 5: MarkupSafe==2.1.3", "+ line 6: itsdangerous==1.1.0", "+ line 9: urllib3==1.23"]
    assert c["osv"] == "17 before \u2192 16 after"
    assert "urllib3==1.23 (was 1.24.1)" in c["text"] and "markupsafe==2.1.3 (was 1.0)" in c["text"]
    assert "no OSV record does not mean safe" in c["text"]
    assert o["focusedHeading"] == "Your plan"
    assert o["monitor"][:2] == ["setMonitor", "survives"] and "runtime not tested" in o["monitor"][2]
    assert [op["package"] for op in o["sent"]["operations"]] == ["urllib3", "markupsafe", "itsdangerous"]
    assert "Download the autopsy report (includes the last rehearsed surgery: your plan)" in c["text"]


def test_compare_runs_both_plans_side_by_side(run):
    """Compare shows the candidate operations side by side. **Validates: Requirements 7.5**"""
    c = run["compare"]
    assert c["cards"] == 2 and c["className"] == "theatre-results compare"
    assert all("result-survives" in x["className"] for x in c["cards2"])
    assert c["monitor"][:2] == ["setMonitor", "survives"]
    # One report link under all the cards names the plan the server stored last (Plan B).
    assert not any("Download the autopsy report" in x["text"] for x in c["cards2"])
    assert [x["className"] for x in c["extras"]] == ["compare-summary", "result-report compare-report"]
    assert c["extras"][1]["text"].startswith("Download the autopsy report (includes the last rehearsed surgery: Plan B)")


def test_a_dying_patient_shows_pips_message_and_keeps_its_own_rhythm(run):
    assert run["replaced"] == ["Set urllib3==1.24.1"]
    c = run["dies"]["card"]
    assert "result-dies" in c["className"] and c["verdict"].endswith("The patient dies on the table")
    assert c["honesty"].endswith("runtime not tested")
    assert "Cannot install requests==2.19.0 and urllib3==1.24.1" in c["coroner"]
    assert "Hint:" in c["coroner"]
    assert "not computed" in c["text"]
    assert run["dies"]["monitor"] == ["restoreMonitor"]


def test_an_inconclusive_surgery_is_neutral_never_dies_never_survives(run):
    """**Validates: Requirements 7.6**"""
    i = run["inconclusive"]
    c = i["card"]
    assert "result-error" in c["className"]
    assert "result-dies" not in c["className"] and "result-survives" not in c["className"]
    assert c["verdict"].endswith("The surgery was inconclusive") and "\u2620" not in c["verdict"]
    assert c["honesty"].endswith("nothing is known about these constraints")
    assert "dies" not in c["text"] and "Coroner" not in c["text"]
    assert "Max retries exceeded" in c["coroner"]
    assert "the resolver did not finish" in c["text"] and "no installable set" not in c["text"]
    assert i["monitor"] == ["restoreMonitor"]
    assert i["status"].startswith("The surgery was inconclusive") and "dies" not in i["status"]


def test_a_busy_theatre_shows_the_ghost_message(run):
    assert run["busy"]["status"].startswith("The operating theatre is occupied")
    assert "result-error" in run["busy"]["card"]["className"]
    assert "Download the autopsy report" not in run["busy"]["card"]["text"]


def test_answers_after_the_patient_left_are_ignored(run):
    assert run["inFlight"] == {"operate": True, "busy": "true"}
    assert run["stale"] == {"cards": 0, "tray": [], "operate": True}


def test_clearing_the_tray_hands_the_monitor_back(run):
    assert run["cleared"]["tray"] == []
    assert run["cleared"]["monitor"] == ["restoreMonitor"]