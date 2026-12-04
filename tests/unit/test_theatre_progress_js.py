"""
Compare shows each plan as it finishes (task 19.1, judge D round 3), on the Node harness
of test_theatre_js.py. Each /operations answer is held until the test releases it, so
the results column can be read between two runs:

- before the first answer: one progress line, "Rehearsing Plan A (1 of 3): ...", and no card;
- after each answer: that plan's card is in, followed by the line for the next plan;
- at the end: the cards, the comparison line above them and the one report link
  below (task 18.5), and no progress line.

The status line (aria-live) says the same as the progress line, and names "the
target" instead of repeating the platform. Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from tests.unit.test_banner_state import _elements
from tests.unit.test_theatre_js import DIES, INCONCLUSIVE, JS_DIR, NODE, PAYLOAD, REQUIREMENTS, RUNNER, SURVIVES

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

PRELUDE = RUNNER[:RUNNER.index("(async () => {")]

SCRIPT = r"""
const snap = () => {
  const box = byId["theatre-results"];
  return {
    className: box.className,
    children: box.children.map((c) => c.tagName === "ARTICLE"
      ? "card:" + c.children[0].textContent : c.className + ":" + c.textContent),
    status: byId["theatre-status"].textContent,
    focused: document.activeElement && document.activeElement.textContent,
  };
};
(async () => {
  ev("postmortem:patient-loaded", {}); await settle();
  const steps = [];
  let release;
  hold = new Promise((r) => { release = r; });
  byId.compare.click(); await settle();
  steps.push(snap());
  for (let i = 0; i < data.plans.length; i += 1) {
    const done = release;
    const last = i === data.plans.length - 1;
    hold = last ? null : new Promise((r) => { release = r; });
    done(); await settle();
    steps.push(snap());
  }
  process.stdout.write(JSON.stringify({ steps }));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""

PLANS = [
    {"id": "A", "title": "Plan A: lower urllib3", "description": "a",
     "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}]},
    {"id": "B", "title": "Plan B: raise requests", "description": "b",
     "operations": [{"kind": "set_pin", "package": "requests", "new_spec": "==2.20.0"},
                    {"kind": "set_pin", "package": "markupsafe", "new_spec": "==2.1.3"}]},
    {"id": "C", "title": "Plan C: modernise", "description": "c",
     "operations": [{"kind": "set_pin", "package": "flask", "new_spec": "==3.1.0"},
                    {"kind": "set_pin", "package": "werkzeug", "new_spec": "==3.1.0"},
                    {"kind": "set_pin", "package": "jinja2", "new_spec": "==3.1.4"}]},
]


@pytest.fixture(scope="module")
def steps():
    data = {"elements": _elements(), "plans": PLANS, "suggest": {}, "versions": {}, "survives": SURVIVES,
            "dies": DIES, "inconclusive": INCONCLUSIVE, "payload": PAYLOAD, "requirements": REQUIREMENTS}
    done = subprocess.run([NODE, "-e", PRELUDE + SCRIPT, str(JS_DIR)], input=json.dumps(data),
                          capture_output=True, text=True, encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["steps"]


LINE_A = "Rehearsing Plan A (1 of 3): pip rehearses 1 operation for the target\u2026"
LINE_B = "Rehearsing Plan B (2 of 3): pip rehearses 2 operations for the target\u2026"
LINE_C = "Rehearsing Plan C (3 of 3): pip rehearses 3 operations for the target\u2026"


def test_the_first_plan_is_announced_before_any_card(steps):
    first = steps[0]
    assert first["className"] == "theatre-results compare"
    assert first["children"] == ["compare-progress:" + LINE_A]
    assert first["status"] == LINE_A


def test_each_card_appears_as_soon_as_its_plan_finishes(steps):
    """**Validates: Requirements 7.5**"""
    assert steps[1]["children"] == ["card:Plan A: lower urllib3", "compare-progress:" + LINE_B]
    assert steps[1]["status"] == LINE_B
    assert steps[2]["children"] == ["card:Plan A: lower urllib3", "card:Plan B: raise requests",
                                    "compare-progress:" + LINE_C]
    assert steps[2]["status"] == LINE_C
    # Focus does not jump while plans are still in surgery.
    assert steps[1]["focused"] is None and steps[2]["focused"] is None


def test_the_comparison_line_and_report_link_come_once_all_are_in(steps):
    """**Validates: Requirements 7.5**"""
    end = steps[3]
    kinds = [c.split(":", 1)[0] for c in end["children"]]
    assert kinds == ["compare-summary", "card", "card", "card", "result-report compare-report"]
    assert not any(c.startswith("compare-progress") for c in end["children"])
    assert end["children"][0].startswith("compare-summary:All three ")
    assert "so the report holds Plan C; Plan A and Plan B are not in it." in end["children"][-1]
    assert end["status"] == ("Compare finished: see the comparison above the cards. "
                             "Constraint pass only; runtime not tested.")
    assert end["focused"] == "Plan A: lower urllib3"


def test_status_lines_say_the_target_not_the_platform(steps):
    for step in steps:
        assert "manylinux2014" not in step["status"] and "CPython" not in step["status"]
