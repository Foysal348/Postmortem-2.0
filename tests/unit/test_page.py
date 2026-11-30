"""Tests for the autopsy table page (task 12.2 parts 1 and 2a): GET /, legend, scripts, static files."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

import httpx
import pytest

from app.cache import Cache
from app.main import create_app
from app.visual import VISUAL_LANGUAGE

STATIC = Path(__file__).resolve().parents[2] / "app" / "static"
APP_JS = STATIC / "js" / "app.js"
GRAPH_JS = STATIC / "js" / "graph.js"
VISUAL_JS = STATIC / "js" / "visual.js"
OUR_SCRIPTS = (APP_JS, GRAPH_JS, VISUAL_JS)
FORBIDDEN = ("dead", "exploitable", "will run")
TABLE_CLASSES = sorted({c for section in VISUAL_LANGUAGE.values() for e in section.values() for c in e["classes"]})


def _no_network(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"the page must not call the network: {request.url}")


@pytest.fixture
async def client():
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(_no_network))
    app = create_app(cache=Cache(":memory:"), http_client=outbound)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
    await outbound.aclose()


@pytest.fixture
async def page(client):
    res = await client.get("/")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    return res.text


async def test_landing_offers_the_demo_and_an_upload(page):
    assert re.search(r'<button id="summon"[^>]*>Summon the demo patient</button>', page)
    assert re.search(r'<input id="file-input" type="file"', page)
    assert 'id="dropzone"' in page
    assert 'id="choose-file"' in page
    assert "64 KB" in page


async def test_shell_has_top_bar_loading_and_live_region(page):
    for element_id in ("monitor", "ecg-trace", "ecg-label", "patient-name", "status-chips",
                       "loading", "elapsed", "retry", "patient", "graph"):
        assert f'id="{element_id}"' in page, element_id
    assert 'aria-live="polite"' in page
    assert 'class="skip-link" href="#slab"' in page
    assert "CPython 3.12, Linux x86_64" in page


async def test_organ_map_has_zoom_controls_and_an_organ_list(page):
    for element_id in ("zoom-in", "zoom-out", "zoom-fit"):
        assert re.search(rf'<button id="{element_id}"[^>]*type="button"', page), element_id
    assert re.search(r'<nav class="organ-panel" aria-labelledby="organ-list-title">', page)
    assert '<ul id="organ-list" class="organ-list"></ul>' in page
    assert re.search(r'id="graph"[^>]*role="img"[^>]*aria-label=', page)


async def test_scripts_load_in_dependency_order(page):
    scripts = re.findall(r'<script src="([^"]+)" defer></script>', page)
    assert scripts == [
        "/static/vendor/cytoscape.min.js",
        "/static/js/visual.js",
        "/static/js/app.js",
        "/static/js/graph.js",
    ]


async def test_google_fonts_with_swap_and_system_fallback(page):
    assert "https://fonts.googleapis.com/css2?" in page
    assert "display=swap" in page
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    assert re.search(r"--font-display:[^;]*serif;", css)
    assert re.search(r"--font-body:[^;]*Georgia[^;]*serif;", css)


async def test_embedded_visual_language_is_the_python_table(page):
    match = re.search(r'<script id="visual-language" type="application/json">(.*?)</script>', page, re.S)
    assert match
    assert json.loads(match.group(1)) == VISUAL_LANGUAGE


async def test_legend_lists_every_entry_with_its_classes(page):
    text = html.unescape(page)
    for section, entries in VISUAL_LANGUAGE.items():
        for kind, entry in entries.items():
            assert f'data-kind="{section}:{kind}"' in page, (section, kind)
            assert f'class="swatch swatch-{section} {" ".join(entry["classes"])}"' in page, (section, kind)
            assert entry["label"] in text
            assert entry["legend"] in text


@pytest.mark.parametrize(
    "path, content_type",
    [
        ("/static/css/app.css", "text/css"),
        ("/static/js/app.js", "javascript"),
        ("/static/js/visual.js", "javascript"),
        ("/static/js/graph.js", "javascript"),
        ("/static/vendor/cytoscape.min.js", "javascript"),
        ("/static/vendor/cytoscape.LICENSE", ""),
    ],
)
async def test_static_assets_are_served(client, path, content_type):
    res = await client.get(path)
    assert res.status_code == 200
    assert content_type in res.headers["content-type"]


async def test_page_links_only_assets_that_exist(client, page):
    for path in re.findall(r'(?:href|src)="(/static/[^"]+)"', page):
        assert (await client.get(path)).status_code == 200, path


async def test_api_routes_still_answer_beside_the_page(client):
    res = await client.get("/api")
    assert res.status_code == 200
    assert res.json()["name"] == "PostMortem 2.0"


@pytest.mark.parametrize("script", OUR_SCRIPTS, ids=lambda p: p.name)
def test_scripts_never_parse_strings_as_html(script):
    source = script.read_text(encoding="utf-8")
    for api in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert api not in source, api


def test_app_js_reads_class_names_from_the_table():
    source = APP_JS.read_text(encoding="utf-8")
    for css_class in TABLE_CLASSES:
        assert f'"{css_class}"' not in source, css_class


def test_graph_js_never_assigns_data_classes_by_hand():
    """graph.js may style a class (Cytoscape selectors) but must not decide who gets it."""
    source = GRAPH_JS.read_text(encoding="utf-8")
    for css_class in TABLE_CLASSES:
        for pattern in (f'addClass("{css_class}', f'toggleClass("{css_class}', f'classes: "{css_class}'):
            assert pattern not in source, pattern
    assert "V.nodeClasses(VL" in source
    assert "V.edgeClasses(VL" in source


def test_graph_js_motion_respects_reduced_motion():
    source = GRAPH_JS.read_text(encoding="utf-8")
    assert "PM.reducedMotion()" in source
    assert "prefers-reduced-motion: reduce" in source
    assert "document.hidden" in source


async def test_copy_rules_on_page_and_scripts(page):
    texts = [html.unescape(re.sub(r"<[^>]+>", " ", page))] + [s.read_text(encoding="utf-8") for s in OUR_SCRIPTS]
    for text in texts:
        lowered = text.lower()
        for word in FORBIDDEN:
            assert word not in lowered, word
        assert "safe" not in lowered.replace("does not mean safe", "")