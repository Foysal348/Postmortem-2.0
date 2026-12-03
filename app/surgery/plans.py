"""
Built-in candidate plans for the demo patient (samples/legacy_flask_requests.txt).

The demo has one torn artery: requests 2.19.0 declares urllib3 <1.24,>=1.21.1 and the
file pins urllib3 1.24.1. Plan A closes it from the urllib3 side, Plan B from the
requests side. Both also move MarkupSafe 1.0 and itsdangerous 0.24, which have no
wheel for the target, to releases that have one.

Both were verified live on 30 Nov 2026 to pass the pip dry-run for CPython 3.12,
manylinux2014_x86_64 (glibc 2.17), each with three changed lines. In the run recorded
on 2 Dec 2026 (docs/reviews/round2/screens/04-compare-a-b.png) both went from 45 to 44
known OSV findings.

Plan C modernises the whole stack instead: ten set_pin operations (the tray and the
API allow at most ten), one per line except chardet. Versions are the newest release
of each package with a wheel for the target, read from the PyPI Simple API on
3 Dec 2026. Verified live on 3 Dec 2026 03:13 UTC through the real POST
/api/patients/{id}/operations route (create_app() in-process, live PyPI and OSV, the
real pip dry-run):
- verdict "The patient survives", label "Constraints satisfied - runtime not tested";
- 10 changed lines (lines 2-10 and 12);
- resolver 8.7 s (13.5 s with the OSV queries);
- known OSV findings (alias-deduplicated) 45 before -> 0 after, 13 resolved packages.
pip also brings in blinker 1.9.0 (Flask 3) and charset-normalizer 3.5.3 (requests).
chardet 3.0.4 stays pinned and installed, but requests 2.34 no longer requires it;
removing its line would be an eleventh operation.

So Compare shows a trade-off: A and B change three lines and leave 44 known findings,
C changes ten lines and leaves none known. Plan C's constraint pass says nothing about
the app's own code, which was written for Flask 0.12 and would very likely need
changes for Flask 3. Closing the conflict is not the same as healing the patient, a
constraint pass is not proof the app runs, "no known OSV finding" is not "safe", and
no plan is a recommendation. The UI computes its comparison line from the live
results, never from the numbers above; newer releases on PyPI or new OSV records can
change them.
"""

from __future__ import annotations

FOG_FIXES = [
    {"kind": "set_pin", "package": "markupsafe", "new_spec": "==2.1.5"},
    {"kind": "set_pin", "package": "itsdangerous", "new_spec": "==1.1.0"},
]

# Plan C: one set_pin per manifest line except chardet (see the module docstring).
MODERN_PINS = [
    ("flask", "3.1.3"),
    ("werkzeug", "3.1.9"),
    ("jinja2", "3.1.6"),
    ("markupsafe", "3.0.4"),
    ("itsdangerous", "2.2.0"),
    ("click", "8.5.1"),
    ("requests", "2.34.2"),
    ("urllib3", "2.8.0"),
    ("certifi", "2026.11.20"),
    ("idna", "3.20"),
]

DEMO_PLANS = [
    {
        "id": "A",
        "title": "Plan A: lower urllib3 into the range requests 2.19.0 accepts",
        "description": "urllib3 1.23 is inside the <1.24,>=1.21.1 range that requests 2.19.0 declares. MarkupSafe 1.0 "
                       "and itsdangerous 0.24 have no wheel for the target, so both move to releases that have one. "
                       "Compare shows what the resolver says and which known OSV findings are left.",
        "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}, *FOG_FIXES],
    },
    {
        "id": "B",
        "title": "Plan B: raise requests to a release that accepts urllib3 1.24.1",
        "description": "requests 2.20.0 declares urllib3 <1.25,>=1.21.1, so the urllib3 1.24.1 pin stays. The same "
                       "two lines without a wheel for the target move as in Plan A. Compare shows what the resolver "
                       "says and which known OSV findings are left.",
        "operations": [{"kind": "set_pin", "package": "requests", "new_spec": "==2.20.0"}, *FOG_FIXES],
    },
    {
        "id": "C",
        "title": "Plan C: modernise the stack (Flask 3, requests 2.34, urllib3 2)",
        "description": "A much bigger edit: ten pins move to current releases with a wheel for the target (Flask 3.1.3, "
                       "Werkzeug 3.1.9, Jinja2 3.1.6, MarkupSafe 3.0.4, itsdangerous 2.2.0, click 8.5.1, requests "
                       "2.34.2, urllib3 2.8.0, certifi 2026.11.20, idna 3.20). chardet 3.0.4 stays; requests 2.34 no "
                       "longer needs it. A pass only means pip found an installable set: your code was written for "
                       "Flask 0.12, was not tested, and would very likely need changes for Flask 3.",
        "operations": [{"kind": "set_pin", "package": name, "new_spec": "==" + version} for name, version in MODERN_PINS],
    },
]
