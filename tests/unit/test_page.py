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
DRAWER_JS = STATIC / "js" / "drawer.js"
LAYOUT_JS = STATIC / "js" / "layout.js"
THEATRE_JS = STATIC / "js" / "theatre.js"
OUR_SCRIPTS = (APP_JS, GRAPH_JS, VISUAL_JS, DRAWER_JS, LAYOUT_JS, THEATRE_JS)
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
    assert "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)" in page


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
        "/static/js/layout.js",
        "/static/js/app.js",
        "/static/js/graph.js",
        "/static/js/drawer.js",
        "/static/js/theatre.js",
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
        ("/static/js/drawer.js", "javascript"),
        ("/static/js/layout.js", "javascript"),
        ("/static/js/theatre.js", "javascript"),
        ("/static/vendor/cytoscape.min.js", "javascript"),
        ("/static/vendor/cytoscape.LICENSE", ""),
    ],
)
async def test_static_assets_are_served(client, path, content_type):
    res = await client.get(path)
    assert res.status_code == 200
    assert content_type in res.headers["content-type"]


async def test_page_has_a_favicon_served_from_self(client, page):
    """P2-02: an SVG coffin from /static, allowed by the CSP's default-src 'self'."""
    assert '<link rel="icon" type="image/svg+xml" href="/static/favicon.svg">' in page
    res = await client.get("/static/favicon.svg")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("image/svg+xml")
    svg = res.text
    assert "<script" not in svg and not re.search(r"\son[a-z]+\s*=", svg) and "style" not in svg


async def test_favicon_ico_answers_with_the_svg_so_the_console_has_no_404(client):
    """Browsers ask for /favicon.ico on their own; the route serves app/static/favicon.svg."""
    res = await client.get("/favicon.ico")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("image/svg+xml")
    assert res.content == (STATIC / "favicon.svg").read_bytes()
    assert "default-src 'self'" in res.headers["content-security-policy"]


async def test_legend_folds_to_a_one_line_key(page):
    """P1-07, task 19.1: folded on every screen, including the cold slab (only the user
    opens it, test_patient_view_js.py), and the folded key says what each colour means."""
    assert '<details id="legend-details">' in page
    gist = re.search(r'<summary id="legend-summary"><h2 id="legend-title">Legend</h2>'
                     r'<span class="legend-gist">((?:<span>[^<]+</span> ?)+)</span></summary>', page)
    assert gist
    lines = re.findall(r"<span>([^<]+)</span>", gist.group(1))
    assert lines == ["Red diamond: conflict.", "Green hexagon: known OSV findings (infected, not healthy).",
                     "Grey square in fog: Unknown.", "Dim circle: healthy.",
                     "Dashed border: assumed version, not pinned.", "Open for the full key."]
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    assert ".legend details[open] .legend-gist { display: none; }" in css
    assert ".legend-gist > span { display: block; margin: 0.15rem 0; }" in css
    assert "body.legend-collapsed { grid-template-columns: minmax(0, 1fr) auto; }" in css
    assert "height: max(480px, calc(100vh - 20rem));" in css


async def test_vulnerable_legend_says_green_is_not_healthy(page):
    assert "green means infected here, never healthy" in html.unescape(page)


async def test_header_shows_the_coffin_logo_before_the_title(client, page):
    """Task 19.1: the favicon coffin, decorative (the h1 text is the accessible name), from 'self'."""
    assert ('<h1><img class="brand-logo" src="/static/favicon.svg" alt="" aria-hidden="true" '
            'width="40" height="40">PostMortem 2.0</h1>') in page
    assert (await client.get("/static/favicon.svg")).status_code == 200
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    assert ".brand h1 { display: flex; align-items: center; gap: 0.3em; }" in css
    assert "width: 1.05em; height: 1.05em;" in css


async def test_json_report_link_names_itself(page):
    """Task 19.1: the visible text says what the file is; the aria-label contains it."""
    assert re.search(r'<a class="btn btn-bone" id="report-json" download href="#" '
                     r'aria-label="Download the autopsy report \(JSON\)">Report \(JSON\)</a>', page)


def test_banners_stack_to_one_column_on_phones():
    """Task 19.1: below 600 px the title, the button and the text share one column."""
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    block = css[css.index("@media (max-width: 600px) {"):]
    block = block[:block.index("\n}\n")]
    assert ".surgery-banner { grid-template-columns: minmax(0, 1fr); }" in block
    assert ".surgery-banner > #surgery-restore," in block and ".surgery-banner > #after-hide" in block
    assert "grid-column: 1; grid-row: auto; justify-self: start;" in block
    # The phone rule comes after the two-column rules it overrides (same specificity).
    assert css.index("@media (max-width: 600px) {") > css.index(".surgery-banner > #after-hide { grid-column: 2;")


def test_theatre_uses_the_full_width():
    """Task 19.1 (judge D): no empty right column; plans side by side, results below."""
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    assert ".theatre-grid { display: grid; grid-template-columns: minmax(0, 1fr);" in css
    assert "grid-template-columns: repeat(auto-fit, minmax(16rem, 1fr)); gap: 0.75rem;" in css
    assert ".theatre-results:empty { display: none; }" in css
    assert ".theatre-results.compare { grid-template-columns: repeat(auto-fit, minmax(18rem, 1fr)); }" in css


async def test_target_is_named_in_the_header_and_where_the_resolver_is_explained(page):
    """Task 19.1: the explicit target appears twice on the page (header, theatre lede);
    the scripts say "the target" instead of repeating it."""
    target = "CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)"
    body = page[page.index("<body"):]
    assert body.count(target) == 2
    assert target not in json.dumps(VISUAL_LANGUAGE, ensure_ascii=False)  # the legend says "the analysis target"
    assert f'<p class="target">Analysed for {target}</p>' in body
    assert f"let pip rehearse it for {target}." in body
    for script in (APP_JS, THEATRE_JS, DRAWER_JS):
        assert "manylinux2014" not in script.read_text(encoding="utf-8"), script.name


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


@pytest.mark.parametrize("script", (GRAPH_JS, DRAWER_JS, THEATRE_JS), ids=lambda p: p.name)
def test_scripts_never_assign_data_classes_by_hand(script):
    """Scripts may style a class but must not decide who gets it: that comes from visual.js."""
    source = script.read_text(encoding="utf-8")
    for css_class in TABLE_CLASSES:
        for pattern in (f'addClass("{css_class}', f'toggleClass("{css_class}', f'classes: "{css_class}',
                        f'"{css_class}"'):
            assert pattern not in source, (script.name, pattern)


def test_graph_js_uses_the_shared_rules():
    source = GRAPH_JS.read_text(encoding="utf-8")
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

async def test_drawer_is_a_labelled_dialog_with_close_and_force_remove(page):
    assert re.search(r'<aside id="drawer" class="drawer" role="dialog" aria-modal="false" '
                     r'aria-labelledby="drawer-title"[^>]*hidden>', page)
    assert re.search(r'<h2 id="drawer-title" tabindex="-1">', page)
    assert re.search(r'<button id="drawer-close"[^>]*type="button">Close', page)
    assert re.search(r'<button id="force-remove"[^>]*type="button">Force remove \(hypothetical\)</button>', page)
    assert 'id="force-remove-error"' in page and 'role="alert"' in page


async def test_surgery_banner_says_it_is_not_a_resolver_run(page):
    assert re.search(r'<div id="surgery-banner" class="surgery-banner" hidden>', page)
    assert "Hypothetical removal - not a resolver run" in page
    assert re.search(r'<button id="surgery-restore"[^>]*type="button">Restore</button>', page)


def test_drawer_js_carries_the_honesty_labels():
    source = DRAWER_JS.read_text(encoding="utf-8")
    assert "No known OSV records found \\u2014 no OSV record does not mean safe" in source
    assert "Known OSV finding \\u2014 not proof of exploitability" in source
    assert "Unknown: no evidence" in source


def test_drawer_js_links_only_https_and_isolates_new_tabs():
    source = DRAWER_JS.read_text(encoding="utf-8")
    assert 'parsed.protocol === "https:"' in source
    assert 'rel = "noopener noreferrer"' in source
    assert "https://osv.dev/vulnerability/" in source
    assert "encodeURIComponent(id)" in source


def test_drawer_js_closes_on_escape_and_returns_focus():
    source = DRAWER_JS.read_text(encoding="utf-8")
    assert 'e.key === "Escape"' in source
    assert "target.focus()" in source
    assert "/force-remove" in source


def test_shake_is_skipped_under_reduced_motion():
    source = GRAPH_JS.read_text(encoding="utf-8")
    shake = source[source.index("function shake("):source.index("function stopShake(")]
    assert "PM.reducedMotion()" in shake


def test_organs_are_large_and_layout_comes_from_layout_js():
    source = GRAPH_JS.read_text(encoding="utf-8")
    assert "var NODE_SIZE = 88;" in source
    assert "L.plan(" in source
    assert "cy.viewport({ zoom: plan.view.zoom, pan: plan.view.pan })" in source
    layout = LAYOUT_JS.read_text(encoding="utf-8")
    assert "minNodePx: 13," in layout and "minEdgePx: 12," in layout


async def test_banner_is_an_overlay_inside_the_graph_frame(page):
    frame = page[page.index('<div class="graph-frame">'):page.index('<p class="graph-hint">')]
    assert frame.index('id="surgery-banner"') < frame.index('id="graph"')
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    assert ".graph-frame { position: relative; }" in css
    rule = css[css.index(".surgery-banner {"):]
    rule = rule[:rule.index("}")]
    assert "position: absolute;" in rule and "max-height: 42%;" in rule


def test_graph_fits_below_the_banner():
    source = GRAPH_JS.read_text(encoding="utf-8")
    assert "topInset: bannerInset()" in source
    drawer = DRAWER_JS.read_text(encoding="utf-8")
    shown = drawer.index('("surgery-banner").hidden = false;')
    assert shown < drawer.index("PM.graph.applySurgery(result);")
    hidden = drawer.index('("surgery-banner").hidden = true;')
    assert hidden < drawer.index("PM.graph.clearSurgery();")
