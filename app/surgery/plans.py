"""
Built-in candidate plans for the demo patient (samples/legacy_flask_requests.txt).

Both were verified live on 30 Nov 2026 to pass the pip dry-run for CPython 3.12,
manylinux2014_x86_64 with exactly three changed lines. They fix the same torn artery in
two different ways, so comparing them shows that "fewest edits" and "fewest known OSV
findings" are separate objectives. Neither is a recommendation.
"""

from __future__ import annotations

FOG_FIXES = [
    {"kind": "set_pin", "package": "markupsafe", "new_spec": "==2.1.5"},
    {"kind": "set_pin", "package": "itsdangerous", "new_spec": "==1.1.0"},
]

DEMO_PLANS = [
    {
        "id": "A",
        "title": "Plan A: lower urllib3 into the range requests 2.19.0 accepts",
        "description": "urllib3 1.23 satisfies <1.24,>=1.21.1. MarkupSafe 1.0 and itsdangerous 0.24 have no wheel "
                       "for the target, so both move to the first releases that have one.",
        "operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}, *FOG_FIXES],
    },
    {
        "id": "B",
        "title": "Plan B: raise requests to a release that accepts urllib3 1.24.1",
        "description": "requests 2.20.0 widens its urllib3 range, so urllib3 1.24.1 stays. The same two pins without "
                       "a wheel for the target move as in Plan A.",
        "operations": [{"kind": "set_pin", "package": "requests", "new_spec": "==2.20.0"}, *FOG_FIXES],
    },
]