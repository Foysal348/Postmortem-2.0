"""
Task 19.3 in the UI (R4.3, R2.13): the evidence drawer (static/js/drawer.js), the organ
list and the canvas elements (static/js/graph.js), under Node on the fake DOM of
tests/unit/test_assumed_ui_js.py. A stub `cytoscape` records the elements graph.js
builds (torn-artery labels, node labels and classes) and then stops the draw.
Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from app.visual import VISUAL_LANGUAGE
from tests.unit.test_assumed_ui_js import JS_DIR, NODE, RUNNER as BASE_RUNNER, _node
from tests.unit.test_banner_state import _elements

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

STUBS = r"""
global.PostMortemLayout = {};
global.getComputedStyle = () => ({ getPropertyValue: () => "" });
document.documentElement = {};
global.cytoscape = (opts) => { global.__elements = opts.elements; throw new Error("stub: elements recorded"); };
process.on("unhandledRejection", () => {});
"""
ANCHOR = 'global.PostMortemVisual = require(jsDir + "/visual.js");'
OUTPUT = "process.stdout.write(JSON.stringify({ organs, drawers }));"
assert ANCHOR in BASE_RUNNER and OUTPUT in BASE_RUNNER
RUNNER = BASE_RUNNER.replace(ANCHOR, ANCHOR + STUBS).replace(
    OUTPUT, "process.stdout.write(JSON.stringify({ organs, drawers, elements: global.__elements }));")

FETCHED = "2026-12-03T10:00:00Z"
A = "assumed-latest"
NUMPY_JSON = "https://pypi.org/pypi/numpy/1.21.0/json"


def _conflict(requirer, required, spec, version, requirer_version):
    return {"requirer": requirer, "required": required, "specifier": spec,
            "pinned_version": version, "assumed": True, "assumed_side": "requirer",
            "requirer_version": requirer_version,
            "evidence": {"source": "pypi-json", "url": f"https://pypi.org/pypi/{requirer}/{requirer_version}/json",
                         "fetched_at": FETCHED}}


def _edge(source, target, spec):
    return {"source": source, "target": target, "specifier": spec, "marker": None, "conflict": True,
            "evidence": {"source": "pypi-json"}}


NUMPY = {**_node("numpy", "conflict", "1.21.0"), "target_wheel": False,
         "target_wheel_evidence": {"source": "pypi-json", "url": NUMPY_JSON, "fetched_at": FETCHED}}
PAYLOAD = {
    "target_environment_label": "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)",
    "nodes": [
        _node("flask", "conflict", "3.1.0", source=A, spec="", version_url="https://pypi.org/simple/flask/"),
        {**_node("werkzeug", "conflict", "0.14.1"), "target_wheel": True},
        _node("pandas", "conflict", "2.3.2", source=A, spec="", version_url="https://pypi.org/simple/pandas/"),
        NUMPY,
    ],
    "edges": [_edge("flask", "werkzeug", ">=3.1"), _edge("pandas", "numpy", ">=1.26.0")],
    "conflicts": [_conflict("flask", "werkzeug", ">=3.1", "0.14.1", "3.1.0"),
                  _conflict("pandas", "numpy", ">=1.26.0", "1.21.0", "2.3.2")],
    "vulnerabilities": {n: {"is_unknown": False, "raw_count": 0, "dedup_count": 0, "findings": []}
                        for n in ("flask", "werkzeug", "pandas", "numpy")},
}
OPEN = ["werkzeug", "flask", "numpy"]


@pytest.fixture(scope="module")
def ui():
    done = subprocess.run(
        [NODE, "-e", RUNNER, str(JS_DIR)],
        input=json.dumps({"elements": _elements(), "payload": PAYLOAD, "table": VISUAL_LANGUAGE, "open": OPEN}),
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


REQUIRER_LINE = ("The requirer is at an assumed version (flask 3.1.0, not pinned): pip may pick an older flask "
                 "that accepts werkzeug 0.14.1, so this conflict may not exist for pip.")


def test_drawer_names_the_assumed_requirer_on_both_organs(ui):
    """R4.3, judge C B1: unpinned flask next to werkzeug==0.14.1."""
    for organ in ("werkzeug", "flask"):
        d = ui["drawers"][organ]
        assert "The manifest pins werkzeug 0.14.1, which that specifier excludes." in d["body"]
        assert REQUIRER_LINE in d["assumedLines"]
        # werkzeug itself is pinned: no "another version of werkzeug" line.
        assert "pip may pick another version of werkzeug" not in d["body"]


def test_torn_artery_label_and_text_say_the_requirer_is_assumed(ui):
    edges = {(e["data"]["source"], e["data"]["target"]): e["data"] for e in ui["elements"] if e["group"] == "edges"}
    torn = edges[("flask", "werkzeug")]
    assert torn["label"] == "torn: needs >=3.1\npinned 0.14.1 (flask assumed)"
    assert torn["text"] == ("flask requires werkzeug >=3.1, but the manifest pins 0.14.1; flask is at an assumed "
                            "version (3.1.0, not pinned): pip may pick another flask")
    assert edges[("pandas", "numpy")]["label"] == "torn: needs >=1.26.0\npinned 1.21.0 (pandas assumed)"


def test_no_wheel_is_shown_in_the_organ_list_drawer_and_canvas(ui):
    """R2.13, judge A N2: numpy 1.21.0 has wheels only for cp37-cp39."""
    organs = {o["id"]: o for o in ui["organs"]}
    assert organs["numpy"]["status"] == "Conflict. No wheel for the target: pip cannot install numpy 1.21.0 there"
    assert "No wheel" not in organs["werkzeug"]["status"]

    numpy = ui["drawers"]["numpy"]
    assert numpy["status"].endswith("\u00b7 \u2298 No wheel for the target")
    assert "No wheel for the target: pip cannot install numpy 1.21.0 there." in numpy["body"]
    assert "The status above is unchanged." in numpy["body"]
    assert NUMPY_JSON in numpy["links"]
    assert "pip cannot install" not in ui["drawers"]["werkzeug"]["body"]

    nodes = {e["data"]["id"]: e for e in ui["elements"] if e["group"] == "nodes"}
    assert nodes["numpy"]["data"]["label"].split("\n")[0] == "numpy 1.21.0 \u2298 no wheel"
    assert "no-wheel" in nodes["numpy"]["classes"].split()
    assert "no-wheel" not in nodes["werkzeug"]["classes"].split()
