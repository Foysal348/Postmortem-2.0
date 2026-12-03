"""
Operating theatre API (P1): version lists, "Suggest a cure", demo plans.

PyPI JSON, wheels and OSV come from the recorded fixtures in test_api.py; the PyPI
Simple API (PEP 691) is answered from SIMPLE below. No live network.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.cache import Cache
from app.main import MAX_OPERATIONS, MAX_OPERATIONS_BODY_BYTES, SAMPLE_PATH, create_app
from app.models import Operation
from app.surgery import plans
from app.surgery.operations import build_edited_manifest
from app.surgery.versions import TARGET_TAGS, summarize
from tests.unit.test_api import make_handler

F = "https://files.pythonhosted.org/packages/x/"
ANY = "py2.py3-none-any.whl"
CP312 = "cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"

SIMPLE = {
    "flask": ["Flask-0.12.2-" + ANY, "Flask-0.12.2.tar.gz"],
    "werkzeug": ["Werkzeug-0.14.1-" + ANY],
    "jinja2": ["Jinja2-2.10-" + ANY],
    "markupsafe": ["MarkupSafe-1.0.tar.gz", "MarkupSafe-2.0.1-cp36-cp36m-manylinux2010_x86_64.whl",
                   "MarkupSafe-2.1.3-" + CP312, "MarkupSafe-2.1.4-cp312-cp312-win_amd64.whl",
                   "MarkupSafe-2.1.5-" + CP312, "MarkupSafe-3.0.0rc1-" + CP312],
    "itsdangerous": ["itsdangerous-0.24.tar.gz", "itsdangerous-1.1.0-" + ANY, "itsdangerous-2.0.0a1-py3-none-any.whl"],
    "click": ["click-6.7-" + ANY],
    "requests": ["requests-2.19.0-" + ANY, "requests-2.20.0-" + ANY],
    "urllib3": ["urllib3-1.21.1-" + ANY, "urllib3-1.22-" + ANY, "urllib3-1.23-" + ANY,
                ("urllib3-1.23.1-" + ANY, None, "broken upload"), "urllib3-1.24.1-" + ANY],
    "certifi": ["certifi-2018.4.16-" + ANY],
    "chardet": ["chardet-3.0.4-" + ANY],
    "idna": ["idna-2.6-" + ANY],
    "oldpkg": ["oldpkg-1.0.tar.gz", "oldpkg-2.0.tar.gz"],
}


def simple_body(name):
    files = []
    for entry in SIMPLE[name]:
        filename, requires, yanked = entry if isinstance(entry, tuple) else (entry, None, False)
        files.append({"filename": filename, "url": F + filename, "requires-python": requires, "yanked": yanked})
    return {"meta": {"api-version": "1.4"}, "name": name, "files": files}


def handler_with_simple(calls=None, missing=()):
    base = make_handler(calls=calls)

    def handler(request):
        if request.url.host == "pypi.org" and request.url.path.startswith("/simple/"):
            if calls is not None:
                calls.append(f"GET {request.url}")
            name = request.url.path.split("/")[2]
            if name in SIMPLE and name not in missing:
                assert request.headers["accept"] == "application/vnd.pypi.simple.v1+json"
                return httpx.Response(200, json=simple_body(name))
            return httpx.Response(404)
        return base(request)

    return handler


@pytest.fixture
async def make_client():
    opened = []

    async def _make(text=None, missing=(), calls=None):
        outbound = httpx.AsyncClient(transport=httpx.MockTransport(handler_with_simple(calls, missing)))
        app = create_app(cache=Cache(":memory:"), http_client=outbound)
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        opened.extend([client, outbound])
        if text is None:
            pid = (await client.post("/api/patients/sample")).json()["patient_id"]
        else:
            pid = (await client.post("/api/patients", json={"text": text})).json()["patient_id"]
        return client, pid

    yield _make
    for c in opened:
        await c.aclose()


# --- target wheel detection (pure) ----------------------------------------------


def test_target_wheel_is_read_from_tags_requires_python_and_yanked():
    files = [
        {"filename": "a-1.0-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"},
        {"filename": "a-1.1-cp37-abi3-manylinux2014_x86_64.whl"},
        {"filename": "a-1.2-cp36-cp36m-manylinux1_x86_64.whl"},
        {"filename": "a-1.3-cp312-cp312-win_amd64.whl"},
        {"filename": "a-1.4-py3-none-any.whl", "requires-python": ">=3.13"},
        {"filename": "a-1.5-py3-none-any.whl", "yanked": "oops"},
        {"filename": "a-1.6.tar.gz"},
        {"filename": "a-1.7-cp312-cp312-manylinux_2_28_x86_64.whl"},
        {"filename": "a-1.8-py2.py3-none-any.whl", "requires-python": ">=2.7, !=3.0.*"},
        {"filename": "not a wheel.whl"},
    ]
    got = {str(v): r for v, r in summarize(files).items()}
    assert {k for k, r in got.items() if r.target_wheel} == {"1.0", "1.1", "1.8"}
    assert got["1.5"].yanked and not got["1.0"].yanked
    assert got["1.6"].has_sdist and not got["1.6"].has_wheel
    assert "not a wheel" not in " ".join(got)


def test_target_tags_cover_pure_abi3_and_cp312_manylinux_only():
    from packaging.tags import Tag
    assert Tag("py3", "none", "any") in TARGET_TAGS
    assert Tag("cp312", "cp312", "manylinux2014_x86_64") in TARGET_TAGS
    assert Tag("cp38", "abi3", "manylinux_2_17_x86_64") in TARGET_TAGS
    assert Tag("cp312", "cp312", "manylinux_2_28_x86_64") not in TARGET_TAGS
    assert Tag("cp312", "cp312", "win_amd64") not in TARGET_TAGS
    assert Tag("cp313", "cp313", "manylinux2014_x86_64") not in TARGET_TAGS


# --- versions endpoint ------------------------------------------------------------


async def test_versions_newest_first_with_target_wheel_marks(make_client):
    client, pid = await make_client()
    body = (await client.get(f"/api/patients/{pid}/versions/urllib3")).json()
    assert [v["version"] for v in body["versions"]] == ["1.24.1", "1.23.1", "1.23", "1.22", "1.21.1"]
    by = {v["version"]: v for v in body["versions"]}
    assert by["1.23"]["target_wheel"] is True
    assert by["1.23.1"]["yanked"] is True and by["1.23.1"]["target_wheel"] is False
    assert body["url"] == "https://pypi.org/simple/urllib3/"
    assert body["fetched_at"]
    md = (await client.get(f"/api/patients/{pid}/versions/MarkupSafe")).json()
    by = {v["version"]: v for v in md["versions"]}
    assert by["1.0"]["sdist_only"] is True and by["2.1.4"]["target_wheel"] is False
    assert by["3.0.0rc1"]["prerelease"] is True


async def test_versions_only_for_organs_of_the_patient(make_client):
    client, pid = await make_client()
    assert (await client.get(f"/api/patients/{pid}/versions/django")).status_code == 404
    assert (await client.get("/api/patients/nope/versions/urllib3")).status_code == 404


async def test_versions_failure_is_a_502_with_the_reason(make_client):
    client, pid = await make_client(missing=("urllib3",))
    res = await client.get(f"/api/patients/{pid}/versions/urllib3")
    assert res.status_code == 502 and "not found on PyPI" in res.json()["detail"]


async def test_versions_are_cached(make_client):
    calls = []
    client, pid = await make_client(calls=calls)
    await client.get(f"/api/patients/{pid}/versions/urllib3")
    await client.get(f"/api/patients/{pid}/versions/urllib3")
    assert sum("/simple/urllib3/" in c for c in calls) == 1


# --- suggest a cure ---------------------------------------------------------------


async def test_suggest_a_cure_for_the_demo(make_client):
    client, pid = await make_client()
    body = (await client.post(f"/api/patients/{pid}/suggest")).json()
    assert body["operations"] == [
        {"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"},
        {"kind": "set_pin", "package": "markupsafe", "new_spec": "==2.1.3"},
        {"kind": "set_pin", "package": "itsdangerous", "new_spec": "==1.1.0"},
    ]
    reasons = {r["package"]: r["reason"] for r in body["reasons"]}
    assert "Highest release that every requirer allows" in reasons["urllib3"]
    assert "<1.24,>=1.21.1" in reasons["urllib3"] and "requests" in reasons["urllib3"]
    assert "sdist-only" in reasons["markupsafe"] and "lowest later release" in reasons["markupsafe"]
    assert "that jinja2 allows (>=0.23)" in reasons["markupsafe"]
    assert all(r["evidence_url"].startswith("https://pypi.org/simple/") for r in body["reasons"])
    assert "not a verdict" in body["label"]
    assert body["notes"] == []


async def test_suggest_removes_a_pin_when_no_later_wheel_exists(make_client):
    client, pid = await make_client(text="click==6.7\noldpkg==1.0\n")
    body = (await client.post(f"/api/patients/{pid}/suggest")).json()
    assert body["operations"] == [{"kind": "remove_pin", "package": "oldpkg", "new_spec": None}]
    assert "may bring the package back" in body["reasons"][0]["reason"]


async def test_suggest_notes_packages_whose_versions_could_not_be_listed(make_client):
    client, pid = await make_client(missing=("markupsafe",))
    body = (await client.post(f"/api/patients/{pid}/suggest")).json()
    assert "markupsafe" not in [o["package"] for o in body["operations"]]
    assert any(n.startswith("markupsafe: versions could not be listed (not found on PyPI)") for n in body["notes"])


# --- plans ------------------------------------------------------------------------


async def test_demo_patient_gets_plans_a_b_and_c(make_client):
    """The candidate operations offered for side-by-side comparison (at most three).

    **Validates: Requirements 7.5**
    """
    client, pid = await make_client()
    body = (await client.get(f"/api/patients/{pid}/plans")).json()
    assert body["demo"] is True
    assert [p["id"] for p in body["plans"]] == ["A", "B", "C"]
    a, b, _ = body["plans"]
    assert a["operations"][0] == {"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}
    assert b["operations"][0] == {"kind": "set_pin", "package": "requests", "new_spec": "==2.20.0"}
    assert a["operations"][1:] == b["operations"][1:] == [
        {"kind": "set_pin", "package": "markupsafe", "new_spec": "==2.1.5"},
        {"kind": "set_pin", "package": "itsdangerous", "new_spec": "==1.1.0"},
    ]


async def test_plan_c_modernises_every_line_but_chardet_within_the_limits(make_client):
    """Plan C: set_pin only, one per manifest line except chardet, within MAX_OPERATIONS
    and the body cap, and honest about what a constraint pass does not cover.

    **Validates: Requirements 7.1, 7.5**
    """
    client, pid = await make_client()
    c = (await client.get(f"/api/patients/{pid}/plans")).json()["plans"][2]
    ops = c["operations"]
    assert c["id"] == "C" and len(ops) == MAX_OPERATIONS
    assert all(op["kind"] == "set_pin" and op["new_spec"].startswith("==") for op in ops)
    assert {op["package"] for op in ops} == {"flask", "werkzeug", "jinja2", "markupsafe", "itsdangerous", "click",
                                             "requests", "urllib3", "certifi", "idna"}
    assert len(json.dumps({"operations": ops})) < MAX_OPERATIONS_BODY_BYTES
    assert "Flask 0.12" in c["description"] and "not tested" in c["description"]
    assert "very likely need changes" in c["description"]
    # The exact edit: ten rewritten lines, chardet and the comment untouched (R7.1).
    edited = build_edited_manifest(SAMPLE_PATH.read_text(encoding="utf-8"), [Operation.model_validate(o) for o in ops])
    lines = edited.text.splitlines()
    assert lines[0].startswith("#") and lines[10] == "chardet==3.0.4"
    assert lines[1] == "Flask==3.1.3" and lines[8] == "urllib3==2.8.0" and lines[11] == "idna==3.20"
    # The live evidence is recorded with the plan.
    for fact in ("3 Dec 2026", "The patient survives", "Constraints satisfied - runtime not tested",
                 "10 changed lines", "45 before -> 0 after", "resolver 8.7 s"):
        assert fact in plans.__doc__, fact


async def test_other_patients_get_no_plans(make_client):
    """No recorded plans to compare outside the demo patient.

    **Validates: Requirements 7.5**
    """
    client, pid = await make_client(text="click==6.7\n")
    assert (await client.get(f"/api/patients/{pid}/plans")).json() == {"patient_id": pid, "demo": False, "plans": []}