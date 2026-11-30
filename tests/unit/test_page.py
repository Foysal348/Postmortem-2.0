"""Tests for the autopsy table page shell (task 12.2 part 1): GET /, legend, static files."""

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
FORBIDDEN = ("dead", "exploitable", "will run")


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


def test_js_never_parses_strings_as_html():
    source = APP_JS.read_text(encoding="utf-8")
    for api in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert api not in source, api


def test_js_reads_class_names_from_the_table():
    source = APP_JS.read_text(encoding="utf-8")
    for entries in VISUAL_LANGUAGE.values():
        for entry in entries.values():
            for css_class in entry["classes"]:
                assert f'"{css_class}"' not in source, css_class


async def test_copy_rules_on_page_and_script(page):
    texts = [html.unescape(re.sub(r"<[^>]+>", " ", page)), APP_JS.read_text(encoding="utf-8")]
    for text in texts:
        lowered = text.lower()
        for word in FORBIDDEN:
            assert word not in lowered, word
        assert "safe" not in lowered.replace("does not mean safe", "")