"""
Accessibility checks for the autopsy table (task 12.3, R9.2, R9.3).

- Contrast: every text colour against the backgrounds it is drawn on, composited the
  way the browser does (translucent layers, element opacity, Cytoscape text-opacity),
  meets WCAG 2.x 4.5:1. Focus rings meet 3:1 (non-text contrast).
- Keyboard: every control is a native button, link or input; no positive tabindex;
  skip links lead to focusable targets; the organ list supports arrow keys; the
  drawer closes on Escape and returns focus; results are announced in live regions.
- Reduced motion: CSS switches off every animation and transition, and each JS
  motion loop or animated pan checks prefers-reduced-motion first.

Translucent backgrounds are written here as they appear in app.css, and each one is
asserted to still be in the stylesheet, so a colour change fails loudly instead of
silently skipping the check.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "app"
CSS = (ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
HTML = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
JS = {name: (ROOT / "static" / "js" / name).read_text(encoding="utf-8")
      for name in ("app.js", "graph.js", "drawer.js", "visual.js", "layout.js")}

ROOT_VARS = dict(re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6});", CSS[CSS.index(":root"):CSS.index("}")]))


def hex_rgb(value):
    value = ROOT_VARS.get(value, value).lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def over(top, alpha, bottom):
    """Composite colour `top` with opacity `alpha` over opaque `bottom`."""
    return tuple(alpha * t + (1 - alpha) * b for t, b in zip(top, bottom))


def luminance(rgb):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def css_has(fragment):
    assert fragment in CSS, f"app.css no longer contains {fragment!r}; update this test"


# --- backgrounds (worst case: the lightest point of each gradient) -------------------

css_has("radial-gradient(ellipse 60% 40% at 50% 0%, rgba(255, 214, 160, 0.08), transparent 70%)")
css_has("linear-gradient(160deg, #262129 0%")
SLAB = over((255, 214, 160), 0.08, hex_rgb("#262129"))
css_has("radial-gradient(ellipse 70% 55% at 50% 40%, rgba(255, 220, 170, 0.06), transparent 70%)")
css_has("#141117;")
STAGE = over((255, 220, 170), 0.06, hex_rgb("#141117"))
TOPBAR = hex_rgb("#1a161c")
DRAWER = hex_rgb("#1f1a21")
LEGEND = hex_rgb("bg-raised")
MONITOR = hex_rgb("#07110b")

css_has("background: rgba(0, 0, 0, 0.32);")
ORGAN = over((0, 0, 0), 0.32, SLAB)   # the organ panel's own darkening only helps
css_has(".organ:hover { background: rgba(236, 228, 212, 0.07); }")
ORGAN_HOVER = over((236, 228, 212), 0.07, ORGAN)
css_has("background: rgba(255, 217, 138, 0.08); }")
ORGAN_PRESSED = over((255, 217, 138), 0.08, ORGAN)
css_has("background: rgba(30, 10, 14, 0.94);")
BANNER = over((30, 10, 14), 0.94, STAGE)
css_has("background: rgba(125, 22, 34, 0.2);")
MESSAGE = over((125, 22, 34), 0.2, SLAB)
css_has("background: rgba(0, 0, 0, 0.28);")
DROPZONE = over((0, 0, 0), 0.28, SLAB)
css_has("background: rgba(155, 227, 122, 0.07);")
DROPZONE_HOT = over((155, 227, 122), 0.07, DROPZONE)
css_has("background: rgba(125, 22, 34, 0.16);")
EV_CARD = over((125, 22, 34), 0.16, DRAWER)
css_has("background: rgba(0, 0, 0, 0.25); color: var(--bone); border-color: var(--bone-dim); }")
BTN_BONE = over((0, 0, 0), 0.25, SLAB)
css_has(".btn-bone:hover { background: rgba(236, 228, 212, 0.1); }")
BTN_BONE_HOVER = over((236, 228, 212), 0.1, BTN_BONE)
css_has("background: rgba(0, 0, 0, 0.35); color: var(--bone);")
CHIP = over((0, 0, 0), 0.35, TOPBAR)
css_has("background: rgba(236, 228, 212, 0.08); padding")
CODE = over((236, 228, 212), 0.08, SLAB)

LIGHT_TEXT = ["bone", "bone-dim", "blood", "ichor", "amber", "ash", "fog", "calm"]
BACKGROUNDS = {
    "bg": hex_rgb("bg"), "slab": SLAB, "stage": STAGE, "topbar": TOPBAR, "drawer": DRAWER,
    "legend": LEGEND, "organ": ORGAN, "organ-hover": ORGAN_HOVER, "organ-pressed": ORGAN_PRESSED,
    "banner": BANNER, "message": MESSAGE, "dropzone": DROPZONE, "dropzone-hot": DROPZONE_HOT,
    "evidence-card": EV_CARD, "button": BTN_BONE, "button-hover": BTN_BONE_HOVER, "chip": CHIP,
    "code": CODE,
}


@pytest.mark.parametrize("bg", sorted(BACKGROUNDS))
@pytest.mark.parametrize("fg", LIGHT_TEXT)
def test_text_colours_reach_4_5_to_1_on_every_background(fg, bg):
    ratio = contrast(hex_rgb(fg), BACKGROUNDS[bg])
    assert ratio >= 4.5, f"--{fg} on {bg}: {ratio:.2f}:1"


@pytest.mark.parametrize("fg, bg", [
    ("#fff4e8", "#7d1622"),   # blood button
    ("#fff4e8", "#962032"),   # blood button, hover
    ("#1a1416", "bone"),      # skip link
    ("bone-dim", "#24202a"),  # healthy legend swatch glyph (dim on dark)
    ("bone-dim", "#2a2731"),  # unpinned-ok legend swatch glyph and organ fill
])
def test_solid_button_and_badge_text(fg, bg):
    ratio = contrast(hex_rgb(fg), hex_rgb(bg))
    assert ratio >= 4.5, f"{fg} on {bg}: {ratio:.2f}:1"


def test_monitor_label_reads_on_the_dark_screen():
    assert contrast(hex_rgb("bone"), MONITOR) >= 4.5


@pytest.mark.parametrize("fg, tint, alpha", [
    ("blood", (255, 122, 122), 0.12),     # badge-critical
    ("#ffa36b", (255, 163, 107), 0.12),   # badge-high
    ("amber", (255, 192, 92), 0.1),       # badge-moderate
    ("bone", (236, 228, 212), 0.08),      # badge-low
    ("ash", None, 0),                     # badge-unknown
])
def test_severity_badges_in_the_drawer(fg, tint, alpha):
    bg = DRAWER if tint is None else over(tint, alpha, DRAWER)
    assert contrast(hex_rgb(fg), bg) >= 4.5


def test_dimmed_organ_buttons_stay_readable():
    """.organ[data-surgery="bystander"] { opacity: 0.7 } fades text and fill together."""
    css_has('.organ[data-surgery="bystander"] { opacity: 0.7; }')
    for fg in ("bone", "bone-dim"):
        text = over(hex_rgb(fg), 0.7, SLAB)
        fill = over(ORGAN, 0.7, SLAB)
        assert contrast(text, fill) >= 4.5, fg


def test_dimmed_graph_labels_stay_readable():
    """Bystander organs during force remove keep their labels via text-opacity."""
    dim = float(re.search(r"var DIM_TEXT_OPACITY = ([0-9.]+);", JS["graph.js"]).group(1))
    for fg in ("bone", "fog"):
        assert contrast(over(hex_rgb(fg), dim, STAGE), STAGE) >= 4.5, fg


def test_graph_never_fades_labels_with_element_opacity():
    """Cytoscape `opacity` would fade labels below 4.5:1; dimming must use fills and lines."""
    assert not re.search(r'[{,]\s*opacity:', JS["graph.js"])


def test_vessel_labels_on_their_dark_plate():
    plate = over(hex_rgb("bg"), 0.92, STAGE)
    assert '"text-background-opacity": 0.92' in JS["graph.js"]
    assert contrast(hex_rgb("blood"), plate) >= 4.5


@pytest.mark.parametrize("bg", ["bg", "slab", "stage", "drawer", "legend", "organ", "button"])
def test_focus_ring_has_3_to_1_non_text_contrast(bg):
    css_has(":focus-visible { outline: 3px solid var(--focus); outline-offset: 3px; }")
    assert contrast(hex_rgb("focus"), BACKGROUNDS[bg]) >= 3


# --- keyboard ---------------------------------------------------------------


def test_no_clickable_non_controls_and_no_positive_tabindex():
    assert "onclick" not in HTML.lower()
    assert not re.search(r'tabindex="[1-9]', HTML)
    for source in JS.values():
        assert not re.search(r'tabIndex\s*=\s*[1-9]|setAttribute\("tabindex",\s*"[1-9]', source)


def test_every_button_declares_its_type():
    buttons = re.findall(r"<button\b[^>]*>", HTML)
    assert buttons
    for b in buttons:
        assert 'type="button"' in b, b
    assert 'button.type = "button";' in JS["graph.js"]


@pytest.mark.parametrize("target", ["slab", "organ-list-title"])
def test_skip_links_lead_to_focusable_targets(target):
    assert f'class="skip-link" href="#{target}"' in HTML
    assert re.search(rf'id="{target}"[^>]*tabindex="-1"', HTML)


def test_organ_list_supports_arrow_keys_home_and_end():
    source = JS["graph.js"]
    assert '"organ-list").addEventListener("keydown", onListKey)' in source
    for key in ("ArrowDown", "ArrowUp", "Home", "End"):
        assert key in source


def test_drawer_is_reachable_and_escapable_by_keyboard():
    source = JS["drawer.js"]
    assert '"drawer-title").focus()' in source
    assert 'e.key === "Escape"' in source
    assert "target.focus()" in source
    assert re.search(r'<h2 id="drawer-title" tabindex="-1">', HTML)


def test_results_are_announced():
    assert re.search(r'id="announcer"[^>]*role="status"[^>]*aria-live="polite"', HTML)
    assert HTML.count('role="alert"') >= 3
    assert "PM.announce(" in JS["drawer.js"] and "announce(" in JS["app.js"]


def test_status_is_never_colour_alone_in_the_organ_list():
    source = JS["graph.js"]
    assert 'status.textContent = statusText(n, vulns);' in source
    assert 'glyph.textContent = VL.nodes[kind].glyph;' in source


# --- reduced motion -----------------------------------------------------------


def test_css_switches_off_all_animation_under_reduced_motion():
    block = CSS[CSS.index("@media (prefers-reduced-motion: reduce)"):]
    block = block[:block.index("html.reduce-motion")]
    assert "*, *::before, *::after" in block
    assert "animation: none !important;" in block
    assert "transition: none !important;" in block
    forced = CSS[CSS.index("html.reduce-motion *"):]
    assert "animation: none !important;" in forced


def test_every_keyframes_animation_is_covered_by_the_global_switch():
    names = set(re.findall(r"@keyframes ([a-z-]+)", CSS))
    used = set(re.findall(r"animation:\s*([a-z-]+)", CSS)) - {"none"}
    assert used <= names
    assert "*, *::before, *::after" in CSS


def test_js_motion_checks_reduced_motion_first():
    graph = JS["graph.js"]
    start = graph[graph.index("function startMotion()"):graph.index("// A short shake")]
    assert "PM.reducedMotion()" in start
    shake = graph[graph.index("function shake("):graph.index("function stopShake(")]
    assert "PM.reducedMotion()" in shake
    assert graph.count("cy.animate(") == 1
    view = graph[graph.index("function bringIntoView("):graph.index("// ---------- organ list")]
    assert "if (PM.reducedMotion()) cy.center(node);" in view


def test_reduced_motion_is_read_in_one_place():
    app = JS["app.js"]
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in app
    assert "reducedMotion: reducedMotion," in app
    assert 'classList.toggle("reduce-motion", reducedMotion())' in app