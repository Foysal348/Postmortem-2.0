"""
Task 18.5 in the operating theatre (static/js/theatre.js), on the same Node harness as
test_theatre_js.py, with /operations answered per plan:

- P1-03: Compare puts one line above the cards, computed from the responses (changed
  lines, known OSV findings left, verdict), for two and for three plans.
- P1-04: every surviving card says how many known OSV findings remain, or that the
  number is unknown.
- P1-08: operations are told in words from the operation and the diff, never as the
  server's raw notes; the report link names the surgery it holds, and after Compare
  one link under the cards says which plans the report does not hold.

Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from app.surgery.plans import DEMO_PLANS
from tests.unit.test_banner_state import _elements
from tests.unit.test_theatre_js import JS_DIR, NODE, REQUIREMENTS, RUNNER

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

PRELUDE = RUNNER[:RUNNER.index("(async () => {")]

SCRIPT = r"""
const answers = data.answers;
let planList = data.plansAB;
global.fetch = async (url, init) => {
  const path = url.replace(/^\/api\/patients\/[^/]+/, "");
  const body = init && init.body ? JSON.parse(init.body) : null;
  if (path === "/plans") return reply(200, { plans: planList });
  if (path === "/operations") {
    const key = body.operations.map((o) => o.kind + ":" + o.package).join(" ");
    const hit = Object.keys(answers).find((k) => key.startsWith(k));
    return reply(200, { ...answers[hit], operations: body.operations });
  }
  return reply(404, {});
};
const results = () => {
  const box = byId["theatre-results"];
  return {
    summary: (box.children.find((c) => c.className === "compare-summary") || {}).textContent || null,
    report: (box.children.find((c) => (c.className || "").includes("compare-report")) || {}).textContent || null,
    cards: box.children.filter((c) => c.tagName === "ARTICLE").map((c) => ({
      className: c.className,
      findings: (find(c, (n) => n.className === "verdict-findings")[0] || {}).textContent || null,
      ops: find(c, (n) => n.className === "result-ops").flatMap((n) => n.children.map((li) => li.textContent)),
      text: c.textContent,
    })),
    status: byId["theatre-status"].textContent,
    theatreText: box.textContent + "\n" + byId["theatre-status"].textContent,
    announced: (log.filter((x) => x[0] === "announce").slice(-1)[0] || [])[1] || null,
    compareLabel: byId.compare.textContent,
  };
};
(async () => {
  ev("postmortem:patient-loaded", {}); await settle();
  byId.compare.click(); await settle();
  out.two = results();

  planList = data.plansABC;
  ev("postmortem:patient-loaded", {}); await settle();
  byId.compare.click(); await settle();
  out.three = results();

  planList = data.plansMixed;
  ev("postmortem:patient-loaded", {}); await settle();
  byId.compare.click(); await settle();
  out.mixed = results();

  planList = data.plansShipped;
  ev("postmortem:patient-loaded", {}); await settle();
  byId.compare.click(); await settle();
  out.shipped = results();
  out.shippedPlans = byId["plan-list"].children.length;

  PostMortem.theatre.add({ kind: "remove_pin", package: "flask" });
  PostMortem.theatre.add({ kind: "set_pin", package: "six", new_spec: ">=1.16" });
  byId.operate.click(); await settle();
  out.tray = results();

  // Task 20.1: Operate brings the result card into view (reduced motion: no smooth scroll).
  const scrolls = [];
  El.prototype.scrollIntoView = function (o) { scrolls.push({ cls: this.className, opts: o }); };
  PostMortem.reducedMotion = () => false;
  byId.operate.click(); await settle();
  PostMortem.reducedMotion = () => true;
  byId.operate.click(); await settle();
  byId["clear-tray"].click();
  PostMortem.theatre.add({ kind: "set_pin", package: "werkzeug", new_spec: "==9.9" });
  byId.operate.click(); await settle();
  out.scrolls = scrolls;
  out.focused = document.activeElement && document.activeElement.className;
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

SURVIVES = {"verdict": "The patient survives", "honesty": "Constraints satisfied - runtime not tested"}
OK_RESOLUTION = {"ok": True, "resolved": {"urllib3": "1.23"}, "error": None,
                 "label": "Constraints satisfied - runtime not tested"}
FOG_DIFF = [
    {"type": "removed", "text": "MarkupSafe==1.0", "line": 5},
    {"type": "removed", "text": "itsdangerous==0.24", "line": 6},
    {"type": "added", "text": "MarkupSafe==2.1.5", "line": 5},
    {"type": "added", "text": "itsdangerous==1.1.0", "line": 6},
]
FOG_OPS = [{"kind": "set_pin", "package": "markupsafe", "new_spec": "==2.1.5"},
           {"kind": "set_pin", "package": "itsdangerous", "new_spec": "==1.1.0"}]
# (old line, line number) of the ten lines the shipped Plan C rewrites.
MODERN_PINS = [("Flask==0.12.2", 2), ("Werkzeug==0.14.1", 3), ("Jinja2==2.10", 4), ("MarkupSafe==1.0", 5),
               ("itsdangerous==0.24", 6), ("click==6.7", 7), ("requests==2.19.0", 8), ("urllib3==1.24.1", 9),
               ("certifi==2018.4.16", 10), ("idna==2.6", 12)]


def _osv(**counts):
    return {name: ({"version": "x", "dedup_count": n} if n is not None else {"version": "x", "is_unknown": True})
            for name, n in counts.items()}


def _survives(diff, osv_after):
    return {**SURVIVES, "diff": diff, "resolution": OK_RESOLUTION, "osv_before": _osv(urllib3=13, flask=32),
            "osv_after": osv_after,
            # Raw server notes: the UI must not show them as they are.
            "notes": ["set_pin urllib3==1.23: changed 1 line(s)", "set_pin markupsafe==2.1.5: changed 1 line(s)"]}


ANSWERS = {
    # The shipped Plan C (app/surgery/plans.py): ten rewritten lines, no known finding
    # left (the live run of 3 Dec 2026). First, so it wins over "set_pin:flask" below.
    "set_pin:flask set_pin:werkzeug": _survives(
        [d for o, n in MODERN_PINS for d in (
            {"type": "removed", "text": f"{o}", "line": n}, {"type": "added", "text": f"{o.split('==')[0]}==new", "line": n})],
        _osv(flask=0, werkzeug=0, urllib3=0, requests=0)),
    # Plan A: urllib3 down, 3 changed lines, 44 left.
    "set_pin:urllib3": _survives(FOG_DIFF + [{"type": "removed", "text": "urllib3==1.24.1", "line": 9},
                                             {"type": "added", "text": "urllib3==1.23", "line": 9}],
                                 _osv(urllib3=12, flask=32)),
    # Plan B: requests up, 3 changed lines, 44 left.
    "set_pin:requests": _survives(FOG_DIFF + [{"type": "removed", "text": "requests==2.19.0", "line": 8},
                                              {"type": "added", "text": "requests==2.20.0", "line": 8}],
                                  _osv(requests=4, flask=40)),
    # Plan C: modernise, 5 changed lines, 6 left.
    "set_pin:flask": _survives(FOG_DIFF + [
        {"type": "removed", "text": "Flask==0.12.2", "line": 2}, {"type": "added", "text": "Flask==2.3.3", "line": 2},
        {"type": "removed", "text": "Werkzeug==0.14.1", "line": 3}, {"type": "added", "text": "Werkzeug==2.3.8", "line": 3},
        {"type": "removed", "text": "Jinja2==2.10", "line": 4}, {"type": "added", "text": "Jinja2==3.1.4", "line": 4},
    ], _osv(flask=1, werkzeug=5)),
    # Mixed: a survivor whose after-count has an unchecked package, and a death.
    "set_pin:idna": _survives(FOG_DIFF, _osv(idna=2, certifi=None)),
    "set_pin:werkzeug": {"verdict": "The patient dies on the table",
                         "honesty": "Constraints not satisfied for CPython 3.12 - runtime not tested",
                         "diff": [], "resolution": {"ok": False, "resolved": None, "label": "No installable set",
                                                    "error": "ERROR: ResolutionImpossible"},
                         "osv_before": {}, "osv_after": None, "notes": []},
    # Your plan: a removed line and a pin on a new line.
    "remove_pin:flask": {**SURVIVES, "resolution": OK_RESOLUTION, "osv_before": {}, "osv_after": None,
                         "diff": [{"type": "removed", "text": "Flask==0.12.2", "line": 2},
                                  {"type": "added", "text": "six>=1.16", "line": 10}],
                         "notes": ["remove_pin flask: deleted 1 line(s)"]},
}


def _plan(plan_id, op):
    return {"id": plan_id, "title": f"Plan {plan_id}: test", "description": "test", "operations": [op, *FOG_OPS]}


PLAN_A = _plan("A", {"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"})
PLAN_B = _plan("B", {"kind": "set_pin", "package": "requests", "new_spec": "==2.20.0"})
PLAN_C = _plan("C", {"kind": "set_pin", "package": "flask", "new_spec": "==2.3.3"})
SHIPPED = {p["id"]: p for p in DEMO_PLANS}
PAYLOAD = {"nodes": [{"id": "urllib3", "version": "1.24.1", "is_root": True, "status": "conflict"}],
           "conflicts": [{"requirer": "requests", "required": "urllib3"}]}


@pytest.fixture(scope="module")
def run():
    data = {"elements": _elements(), "payload": PAYLOAD, "requirements": REQUIREMENTS, "answers": ANSWERS,
            "plansAB": [PLAN_A, PLAN_B], "plansABC": [PLAN_A, PLAN_B, PLAN_C], "plansShipped": DEMO_PLANS,
            "plansMixed": [_plan("A", {"kind": "set_pin", "package": "idna", "new_spec": "==2.7"}),
                           _plan("B", {"kind": "set_pin", "package": "werkzeug", "new_spec": "==9.9"})],
            "plans": [], "suggest": {}, "versions": {}, "survives": {}, "dies": {}, "inconclusive": {}}
    done = subprocess.run([NODE, "-e", PRELUDE + SCRIPT, str(JS_DIR)], input=json.dumps(data),
                          capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_two_plans_get_one_comparison_line_from_the_responses(run):
    """**Validates: Requirements 7.5**"""
    two = run["two"]
    assert two["compareLabel"] == "Compare A vs B"
    assert two["summary"] == ("Both close the torn artery with 3 changed lines each; 44 known OSV findings remain "
                              "after each. Closing the conflict is not the same as healing the patient.")
    # Task 20.1: the status line no longer repeats the summary (judge-2 P0 3).
    assert two["status"] == ("Compare finished: see the comparison above the cards. "
                             "Constraint pass only; runtime not tested.")


def test_the_comparison_sentence_is_written_once_and_announced(run):
    """Task 20.1: once in the theatre (results + status line); the screen reader hears it.
    **Validates: Requirements 7.5**"""
    for key in ("two", "three", "mixed", "shipped"):
        r = run[key]
        assert (r["theatreText"].count(r["summary"]), key) == (1, key)
        assert r["announced"] == "Compare finished. " + r["summary"] + " Constraint pass only; runtime not tested."


def test_operate_scrolls_the_result_card_into_view(run):
    """Task 20.1 (judge-1 P1): smooth normally, auto under reduced motion, for a pass and
    a death; focus stays on the card heading. **Validates: Requirements 7.4**"""
    assert run["scrolls"] == [
        {"cls": "result-card result-survives", "opts": {"behavior": "smooth", "block": "start"}},
        {"cls": "result-card result-survives", "opts": {"behavior": "auto", "block": "start"}},
        {"cls": "result-card result-dies", "opts": {"behavior": "auto", "block": "start"}},
    ]
    assert run["focused"] == "result-title"


def test_three_plans_name_the_difference(run):
    """**Validates: Requirements 7.5**"""
    three = run["three"]
    assert three["compareLabel"] == "Compare A, B and C"
    assert len(three["cards"]) == 3
    assert three["summary"] == (
        "All three close the torn artery: Plan A changes 3 lines and leaves 44 known OSV findings; "
        "Plan B changes 3 lines and leaves 44 known OSV findings; Plan C changes 5 lines and leaves 6 known OSV "
        "findings. Fewest changed lines: Plan A and Plan B (3); fewest known OSV findings left: Plan C (6). "
        "Closing the conflict is not the same as healing the patient.")


def test_the_shipped_plans_a_b_and_c_compare_in_one_line(run):
    """The demo's three plans as shipped, answered like the live runs (A, B: 3 lines and
    44 left; C: 10 lines and none left). **Validates: Requirements 7.5**"""
    shipped = run["shipped"]
    assert run["shippedPlans"] == 3 and shipped["compareLabel"] == "Compare A, B and C"
    assert [c["text"].startswith(SHIPPED[k]["title"]) for c, k in zip(shipped["cards"], "ABC")] == [True] * 3
    assert shipped["summary"] == (
        "All three close the torn artery: Plan A changes 3 lines and leaves 44 known OSV findings; "
        "Plan B changes 3 lines and leaves 44 known OSV findings; Plan C changes 10 lines and leaves 0 known OSV "
        "findings. Fewest changed lines: Plan A and Plan B (3); fewest known OSV findings left: Plan C (0). "
        "Closing the conflict is not the same as healing the patient.")
    assert shipped["cards"][2]["findings"] == "No known OSV finding remains; no OSV record does not mean safe."
    assert len(shipped["cards"][2]["ops"]) == 10


def test_a_comparison_with_a_death_lists_each_verdict_and_claims_no_fewest(run):
    mixed = run["mixed"]
    assert mixed["summary"] == ("Plan A survives with 2 changed lines and leaves an unknown number of known OSV "
                                "findings; Plan B does not survive (pip found no installable set).")
    assert "Fewest" not in mixed["summary"] and "healing" not in mixed["summary"]


def test_every_surviving_card_says_how_many_findings_remain(run):
    """**Validates: Requirements 7.4**"""
    assert [c["findings"] for c in run["three"]["cards"]] == [
        "44 known OSV findings remain; not proof of exploitability.",
        "44 known OSV findings remain; not proof of exploitability.",
        "6 known OSV findings remain; not proof of exploitability.",
    ]
    survivor, dead = run["mixed"]["cards"]
    assert survivor["findings"] == ("At least 2 known OSV findings remain; 1 package could not be checked. "
                                    "Not proof of exploitability.")
    assert dead["findings"] is None
    assert run["tray"]["cards"][0]["findings"] == ("Known OSV findings after the surgery are unknown: "
                                                   "they were not computed.")


def test_operations_are_told_in_words_not_as_raw_server_notes(run):
    a = run["two"]["cards"][0]
    assert a["ops"] == ["Pinned urllib3 to 1.23 (line 9).", "Pinned markupsafe to 2.1.5 (line 5).",
                        "Pinned itsdangerous to 1.1.0 (line 6)."]
    for card in run["two"]["cards"] + run["tray"]["cards"]:
        assert "set_pin" not in card["text"] and "remove_pin" not in card["text"]
        assert "line(s)" not in card["text"]
    assert run["tray"]["cards"][0]["ops"] == [
        "Removed the line for flask (line 2); pip may still bring it back as a dependency of another package.",
        "Set six to six>=1.16 on a new line (line 10).",
    ]


def test_report_link_names_the_surgery_it_holds(run):
    """**Validates: Requirements 7.5**"""
    assert run["two"]["report"] == (
        "Download the autopsy report (includes the last rehearsed surgery: Plan B)"
        "The server keeps only the last surgery it rehearsed, so the report holds Plan B; Plan A is not in it.")
    assert run["three"]["report"].endswith("so the report holds Plan C; Plan A and Plan B are not in it.")
    assert not any("Download the autopsy report" in c["text"] for c in run["three"]["cards"])
    assert run["tray"]["report"] is None
    assert "Download the autopsy report (includes the last rehearsed surgery: your plan)" in run["tray"]["cards"][0]["text"]
