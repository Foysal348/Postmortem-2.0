"""
Geometry of the organ map (app/static/js/layout.js), checked under Node.

For the demo patient and for generated graphs of 11-50 organs (shallow declared-graph
shapes, and deep graphs with cycles and self loops) the planned layout must:
- give every organ a finite position;
- never overlap two organs (organ + halo + label);
- never put a vessel label on top of an organ or its label;
- after fit, keep every organ, halo and label inside the canvas, below the what-if
  banner when one is showing;
- render labels at >= 12 px (13 px for the demo) at fit on a desktop canvas for
  declared-graph-sized patients (up to 20 organs, a few layers deep), 10 px while the
  what-if banner covers the top of the canvas;
- draw requirers above the packages they require.

Skipped when Node.js is not installed.
"""

from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
JS = Path(__file__).resolve().parents[2] / "app" / "static" / "js"
LAYOUT_JS = JS / "layout.js"
GRAPH_JS = JS / "graph.js"

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

RUNNER = r"""
const fs = require("fs");
const L = require(process.argv[2]);
const cases = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const measure = (text, px) => text.length * px * 0.6;
const out = cases.map((c) => {
  const p = L.plan({ nodes: c.nodes, edges: c.edges, viewport: c.viewport, measure });
  return { positions: p.positions, boxes: p.boxes, view: p.view, nodeFont: p.nodeFont, edgeFont: p.edgeFont };
});
process.stdout.write(JSON.stringify(out));
"""

DEMO_NODES = [
    ("flask", "0.12.2", "\u25cb Healthy"),
    ("werkzeug", "0.14.1", "\u25cb Healthy"),
    ("jinja2", "2.10", "\u2623 Vulnerable: HIGH"),
    ("markupsafe", "1.0", "? Unknown"),
    ("itsdangerous", "0.24", "? Unknown"),
    ("click", "6.7", "\u25cb Healthy"),
    ("requests", "2.19.0", "\u2716 Conflict + \u2623 findings: HIGH"),
    ("urllib3", "1.24.1", "\u2716 Conflict + \u2623 findings: severity unknown"),
    ("certifi", "2018.4.16", "\u25cb Healthy"),
    ("chardet", "3.0.4", "\u25cb Healthy"),
    ("idna", "2.6", "\u25cb Healthy"),
]
DEMO_EDGES = [
    ("flask", "click"), ("flask", "itsdangerous"), ("flask", "jinja2"), ("flask", "werkzeug"),
    ("jinja2", "markupsafe"), ("requests", "certifi"), ("requests", "chardet"), ("requests", "idna"),
]
TORN = ["torn: needs <1.24,>=1.21.1", "pinned 1.24.1"]
# Second label lines as graph.js builds them, one per kind (R9.4: the worst known
# severity is text). The demo cases above carry the longest real line.
STATUS_LINES = ["\u25cb Healthy", "\u2623 Vulnerable: MODERATE", "? Unknown", "\u2716 Conflict + \u2623 findings: HIGH"]

DESKTOP = {"width": 1100, "height": 760}
WIDE = {"width": 1280, "height": 820}
BANNER = {"width": 1100, "height": 760, "topInset": 120}
SMALL = {"width": 820, "height": 600}
SHORT = {"width": 950, "height": 560}


def _edge(i, s, t, label=None):
    return {"id": f"e:{i}", "source": s, "target": t, "label": label}


def _vp_name(vp):
    return f"{vp['width']}x{vp['height']}" + ("-banner" if vp.get("topInset") else "")


def demo_case(vp):
    nodes = [{"id": n, "lines": [f"{n} {v}", status]} for n, v, status in DEMO_NODES]
    edges = [_edge(i, s, t) for i, (s, t) in enumerate(DEMO_EDGES)]
    edges.append(_edge(len(edges), "requests", "urllib3", TORN))
    return {"name": "demo-" + _vp_name(vp), "nodes": nodes, "edges": edges, "viewport": vp,
            "dag": True, "realistic": True}


def generated_case(size, seed, vp, cycles):
    """Random patient. Without cycles: at most 3 layers, like a declared graph."""
    rnd = random.Random(seed * 1000 + size)
    ids = [rnd.choice("abcdefghijklmnop") + f"pkg{i}" + "x" * rnd.randint(0, 12) for i in range(size)]
    nodes = [{"id": n, "lines": [f"{n} {rnd.randint(0, 9)}.{rnd.randint(0, 30)}.{rnd.randint(0, 9)}",
                                 rnd.choice(STATUS_LINES)]} for n in ids]
    depth = None if cycles else 3
    roots = max(1, size // 4)
    level = {i: 0 for i in range(roots)}
    edges, torn = [], 0
    for i in range(roots, size):
        pool = [p for p in range(i) if depth is None or level[p] < depth - 1]
        parents = rnd.sample(pool, k=min(len(pool), rnd.randint(1, 2)))
        level[i] = max(level[p] for p in parents) + 1
        for p in parents:
            label = None
            if torn < 2 and rnd.random() < 0.15:
                label, torn = TORN, torn + 1
            edges.append(_edge(len(edges), ids[p], ids[i], label))
    if cycles:
        for _ in range(max(1, size // 10)):
            a, b = sorted(rnd.sample(range(size), 2))
            edges.append(_edge(len(edges), ids[b], ids[a]))
        edges.append(_edge(len(edges), ids[-1], ids[-1]))
    kind = "cyclic" if cycles else "shallow"
    return {"name": f"gen-{size}-{seed}-{kind}-" + _vp_name(vp), "nodes": nodes, "edges": edges,
            "viewport": vp, "dag": not cycles, "realistic": not cycles}


CASES = [demo_case(vp) for vp in (DESKTOP, WIDE, BANNER, SMALL, SHORT)] + [
    generated_case(size, seed, vp, cycles)
    for size in (11, 20, 35, 50)
    for seed in (1, 2)
    for vp in (DESKTOP, BANNER, SMALL)
    for cycles in (False, True)
]
IDS = [c["name"] for c in CASES]


@pytest.fixture(scope="module")
def plans(tmp_path_factory):
    work = tmp_path_factory.mktemp("layout_js")
    runner = work / "runner.js"
    runner.write_text(RUNNER, encoding="utf-8")
    cases = work / "cases.json"
    cases.write_text(json.dumps(CASES), encoding="utf-8")
    done = subprocess.run([NODE, str(runner), str(LAYOUT_JS), str(cases)],
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _overlap(a, b):
    return a["x1"] < b["x2"] and b["x1"] < a["x2"] and a["y1"] < b["y2"] and b["y1"] < a["y2"]


def _kind(plan, kind):
    return [b for b in plan["boxes"] if b["kind"] == kind]


@pytest.mark.parametrize("index", range(len(CASES)), ids=IDS)
def test_every_organ_has_a_finite_position(plans, index):
    positions = plans[index]["positions"]
    assert set(positions) == {n["id"] for n in CASES[index]["nodes"]}
    for p in positions.values():
        assert all(isinstance(p[k], (int, float)) and abs(p[k]) < 1e7 for k in ("x", "y"))


@pytest.mark.parametrize("index", range(len(CASES)), ids=IDS)
def test_organs_never_overlap(plans, index):
    boxes = _kind(plans[index], "node")
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not _overlap(a, b), (a["id"], b["id"])


@pytest.mark.parametrize("index", range(len(CASES)), ids=IDS)
def test_vessel_labels_never_cover_an_organ(plans, index):
    for label in _kind(plans[index], "edge-label"):
        for organ in _kind(plans[index], "node"):
            assert not _overlap(label, organ), (label["id"], organ["id"])


@pytest.mark.parametrize("index", range(len(CASES)), ids=IDS)
def test_everything_fits_inside_the_canvas_after_fit(plans, index):
    plan, vp = plans[index], CASES[index]["viewport"]
    z, pan = plan["view"]["zoom"], plan["view"]["pan"]
    assert z > 0.1, "fit hit the minimum zoom, so it could not fit"
    top = vp.get("topInset", 0)
    for b in plan["boxes"]:
        x1, x2 = b["x1"] * z + pan["x"], b["x2"] * z + pan["x"]
        y1, y2 = b["y1"] * z + pan["y"], b["y2"] * z + pan["y"]
        assert x1 >= -0.5 and x2 <= vp["width"] + 0.5, (b["kind"], b["id"], x1, x2)
        assert y1 >= top - 0.5 and y2 <= vp["height"] + 0.5, (b["kind"], b["id"], y1, y2)


READABLE = [i for i, c in enumerate(CASES) if c["realistic"] and len(c["nodes"]) <= 20
            and c["viewport"]["width"] >= 1100]


@pytest.mark.parametrize("index", READABLE, ids=lambda i: IDS[i])
def test_labels_render_readable_at_fit(plans, index):
    plan = plans[index]
    z = plan["view"]["zoom"]
    # While the what-if banner covers the top of the canvas the floor drops to 10 px.
    floor = 10 if CASES[index]["viewport"].get("topInset") else 12
    assert plan["nodeFont"] * z >= floor - 0.05
    assert plan["edgeFont"] * z >= floor - 0.05
    if CASES[index]["name"].startswith("demo"):
        assert plan["nodeFont"] * z >= 13 - 0.05


@pytest.mark.parametrize("index", [i for i, c in enumerate(CASES) if c["name"].startswith("demo")],
                         ids=lambda i: IDS[i])
def test_demo_labels_are_at_least_12px_on_every_canvas(plans, index):
    plan = plans[index]
    assert plan["nodeFont"] * plan["view"]["zoom"] >= 12 - 0.05


@pytest.mark.parametrize("index", [i for i, c in enumerate(CASES) if c["dag"]], ids=lambda i: IDS[i])
def test_requirers_sit_above_what_they_require(plans, index):
    positions = plans[index]["positions"]
    for e in CASES[index]["edges"]:
        assert positions[e["source"]]["y"] < positions[e["target"]]["y"], (e["source"], e["target"])


def test_demo_torn_artery_label_sits_between_its_two_organs(plans):
    plan = plans[0]
    label = _kind(plan, "edge-label")[0]
    req, url = plan["positions"]["requests"], plan["positions"]["urllib3"]
    assert req["y"] < label["y1"] and label["y2"] < url["y"]


def test_halo_reserve_covers_every_glow_in_graph_js():
    halo = int(re.search(r"halo: (\d+),", LAYOUT_JS.read_text(encoding="utf-8")).group(1))
    source = GRAPH_JS.read_text(encoding="utf-8")
    static = [int(v) for v in re.findall(r'"underlay-padding": (\d+)', source)]
    fog = re.search(r'"underlay-padding": (\d+) \+ (\d+) \* k', source)
    assert static and fog
    breath = float(re.search(r"var BREATH_DEPTH = ([0-9.]+);", source).group(1)) * 44
    assert max(static) + breath <= halo
    assert int(fog.group(1)) + int(fog.group(2)) + breath <= halo