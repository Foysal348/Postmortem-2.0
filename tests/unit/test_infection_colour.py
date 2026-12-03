"""
The infection colour (--ichor) decision (task 18.4, P3-05; judge C A5, judge D).

Judges noted that developers read green as OK and suggested a sickly yellow-green.
Every yellow-green we tried (#c8e05a, #bcdc48, #b4d94a, #c2e070, #ade05c, #b5e35a,
#a6dc52) passes 4.5:1 on every background, but it moves towards --amber, which
already means a fogged vessel, an orphaned organ, the "Fever" monitor and the
MODERATE badge. Under simulated deuteranopia (Machado et al. 2009, severity 1) the
CIEDE2000 distance to amber falls from 5.5 (#9be37a) to 0.6-1.8, below the ~2.3
just-noticeable difference, so two data values would share one colour for a common
colour-vision deficiency. --ichor therefore stays #9be37a; the "green means OK"
reading is answered with text (the biohazard glyph and the worst severity in every
label, R9.4) instead of a colour change.

These tests pin that decision: the infection colour stays readable, apart from
amber, focus and the pale-cyan "steady / survives" colour, also under deuteranopia,
and is never the only carrier of the infection.
"""

from __future__ import annotations

import math
import re

from app.visual import VISUAL_LANGUAGE
from tests.unit.test_accessibility import BACKGROUNDS, CSS, ROOT_VARS, contrast, hex_rgb

# Machado, Oliveira and Fernandes (2009), deuteranopia, severity 1.0, linear RGB.
DEUTAN = ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881))


def _lin(c):
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _unlin(c):
    c = min(1.0, max(0.0, c))
    return 255 * (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055)


def _deutan(rgb):
    v = [_lin(c) for c in rgb]
    return tuple(_unlin(sum(m * x for m, x in zip(row, v))) for row in DEUTAN)


def _lab(rgb):
    r, g, b = (_lin(c) for c in rgb)
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116

    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def delta_e2000(c1, c2):
    """CIEDE2000 colour difference (Sharma, Wu and Dalal 2005)."""
    l1, a1, b1 = _lab(c1)
    l2, a2, b2 = _lab(c2)
    cm = (math.hypot(a1, b1) + math.hypot(a2, b2)) / 2
    g = 0.5 * (1 - math.sqrt(cm ** 7 / (cm ** 7 + 25 ** 7)))
    a1, a2 = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = math.hypot(a1, b1), math.hypot(a2, b2)
    h1 = math.degrees(math.atan2(b1, a1)) % 360
    h2 = math.degrees(math.atan2(b2, a2)) % 360
    dh = h2 - h1
    if abs(dh) > 180:
        dh -= math.copysign(360, dh)
    dl, dc = l2 - l1, c2p - c1p
    dhh = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dh / 2))
    lm, cmp_ = (l1 + l2) / 2, (c1p + c2p) / 2
    hm = (h1 + h2) / 2 if abs(h1 - h2) <= 180 else (h1 + h2 + 360) / 2
    t = (1 - 0.17 * math.cos(math.radians(hm - 30)) + 0.24 * math.cos(math.radians(2 * hm))
         + 0.32 * math.cos(math.radians(3 * hm + 6)) - 0.2 * math.cos(math.radians(4 * hm - 63)))
    sl = 1 + 0.015 * (lm - 50) ** 2 / math.sqrt(20 + (lm - 50) ** 2)
    sc, sh = 1 + 0.045 * cmp_, 1 + 0.015 * cmp_ * t
    rt = (-2 * math.sqrt(cmp_ ** 7 / (cmp_ ** 7 + 25 ** 7))
          * math.sin(math.radians(60 * math.exp(-(((hm - 275) / 25) ** 2)))))
    return math.sqrt((dl / sl) ** 2 + (dc / sc) ** 2 + (dhh / sh) ** 2 + rt * (dc / sc) * (dhh / sh))


ICHOR = hex_rgb("ichor")


def test_delta_e2000_sanity():
    assert delta_e2000((10, 20, 30), (10, 20, 30)) == 0
    assert delta_e2000((0, 0, 0), (255, 255, 255)) > 99


def test_infection_colour_is_the_decided_green_and_its_glow_matches():
    assert ROOT_VARS["ichor"] == "#9be37a"
    assert "--ichor-glow: rgba(155, 227, 122, 0.45);" in CSS
    assert ROOT_VARS["calm"] == "#9fe6f2"   # steady / survives stays pale cyan


def test_infection_colour_reads_on_every_background():
    for name, bg in BACKGROUNDS.items():
        assert contrast(ICHOR, bg) >= 4.5, name


def test_infection_colour_stays_apart_from_amber_focus_and_calm():
    for other, normal, deutan in (("amber", 30, 4), ("focus", 22, 3.5), ("calm", 30, 30)):
        colour = hex_rgb(other)
        assert delta_e2000(ICHOR, colour) >= normal, other
        assert delta_e2000(_deutan(ICHOR), _deutan(colour)) >= deutan, other


def test_a_yellow_green_would_merge_with_amber_for_deuteranopes():
    """The evidence behind keeping #9be37a: the suggested bilious tone loses amber."""
    amber = hex_rgb("amber")
    candidate = hex_rgb("#c8e05a")
    assert contrast(candidate, BACKGROUNDS["code"]) >= 4.5
    assert delta_e2000(_deutan(candidate), _deutan(amber)) < 2.3
    assert delta_e2000(_deutan(ICHOR), _deutan(amber)) > 2 * 2.3


def test_infection_is_never_colour_alone():
    nodes = VISUAL_LANGUAGE["nodes"]
    assert nodes["vulnerable"]["glyph"] == nodes["vulnerable-unknown-severity"]["glyph"] == "\u2623"
    assert re.search(r'\.organ\[data-marker\] \.organ-name::after \{ content: " \\2623";', CSS)
