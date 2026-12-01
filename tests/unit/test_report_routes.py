"""
GET /api/patients/{id}/report.md and /report.json (task 15.2, R8.1).

The app runs on the recorded sample fixtures from test_api.py (no network) with the
fake resolver from test_operations_api.py (no pip).
"""

from __future__ import annotations

import json
import re

import httpx
import pytest

from app.cache import Cache
from app.main import create_app
from app.models import SurgeryReport
from app.report import NO_SURGERY
from tests.unit.test_api import make_handler
from tests.unit.test_operations_api import FakeResolver

SET_PIN_1_23 = {"operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}]}
DIFF = "-urllib3==1.24.1\n+urllib3==1.23"


class TempPathResolver(FakeResolver):
    """Like FakeResolver, but reports a server temp file path, as the real worker does."""

    async def __call__(self, requirements):
        result = await super().__call__(requirements)
        return result.model_copy(update={"raw_report_path": "/tmp/postmortem-secret/report.json"})


@pytest.fixture
async def api():
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(make_handler()))
    app = create_app(cache=Cache(":memory:"), http_client=outbound, resolver=TempPathResolver(),
                     operations_per_minute=2)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        pid = (await client.post("/api/patients/sample")).json()["patient_id"]
        yield app, client, pid
    await outbound.aclose()


@pytest.mark.parametrize("ext", ["md", "json"])
async def test_unknown_patient_is_404(api, ext):
    _, client, _ = api
    assert (await client.get(f"/api/patients/nope/report.{ext}")).status_code == 404


async def test_markdown_report_before_any_surgery(api):
    _, client, pid = api
    res = await client.get(f"/api/patients/{pid}/report.md")
    assert res.status_code == 200
    assert res.headers["content-type"] == "text/markdown; charset=utf-8"
    assert res.headers["content-disposition"] == f'attachment; filename="postmortem-report-{pid[:8]}.md"'
    md = res.text
    assert md.startswith("# Autopsy report: legacy_flask_requests.txt (demo patient)\n")
    conflicts = md[md.index("## Conflicts (torn arteries)"):md.index("## Known OSV findings")]
    assert "`requests`" in conflicts and "`urllib3`" in conflicts and "`<1.24,>=1.21.1`" in conflicts
    assert NO_SURGERY in md


async def test_json_report_parses_and_matches_the_model(api):
    _, client, pid = api
    res = await client.get(f"/api/patients/{pid}/report.json")
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/json"
    assert res.headers["content-disposition"] == f'attachment; filename="postmortem-report-{pid[:8]}.json"'
    data = json.loads(res.text)
    report = SurgeryReport.model_validate(data)
    assert report.surgery is None
    assert report.summary.patient_name == "legacy_flask_requests.txt (demo patient)"
    assert [(c.requirer, c.required) for c in report.conflicts] == [("requests", "urllib3")]


async def test_reports_include_the_last_successful_surgery(api):
    app, client, pid = api
    surgery = (await client.post(f"/api/patients/{pid}/operations", json=SET_PIN_1_23)).json()
    assert surgery["resolution"]["raw_report_path"] == "/tmp/postmortem-secret/report.json"  # response unchanged

    md = (await client.get(f"/api/patients/{pid}/report.md")).text
    assert NO_SURGERY not in md
    assert DIFF in md
    assert "Verdict: **The patient survives**" in md
    assert "Constraints satisfied - runtime not tested" in md

    data = json.loads((await client.get(f"/api/patients/{pid}/report.json")).text)
    assert DIFF in data["surgery"]["unified_diff"]
    assert data["surgery"]["verdict"] == "The patient survives"
    assert data["surgery"]["honesty"] == "Constraints satisfied - runtime not tested"
    assert data["surgery"]["resolution"]["raw_report_path"] is None

    stored = app.state.patients.get(pid).last_surgery
    assert stored["resolution"]["raw_report_path"] is None
    assert "postmortem-secret" not in md and "postmortem-secret" not in json.dumps(data)


async def test_refused_operations_leave_the_stored_surgery_unchanged(api):
    app, client, pid = api
    assert (await client.post(f"/api/patients/{pid}/operations", json=SET_PIN_1_23)).status_code == 200
    stored = json.dumps(app.state.patients.get(pid).last_surgery, sort_keys=True)

    bad = {"operations": [{"kind": "set_pin", "package": "urllib3"}]}
    assert (await client.post(f"/api/patients/{pid}/operations", json=bad)).status_code == 422
    assert (await client.post(f"/api/patients/{pid}/operations", json={"operations": []})).status_code == 429

    assert json.dumps(app.state.patients.get(pid).last_surgery, sort_keys=True) == stored
    md = (await client.get(f"/api/patients/{pid}/report.md")).text
    assert DIFF in md and "Verdict: **The patient survives**" in md


async def test_an_uploaded_patient_has_no_demo_name(api):
    _, client, _ = api
    pid = (await client.post("/api/patients", json={"text": "click==6.7\n"})).json()["patient_id"]
    md = (await client.get(f"/api/patients/{pid}/report.md")).text
    assert md.startswith(f"# Autopsy report: {pid}\n")
    assert "Requirement lines accepted: 1" in md


async def test_index_page_has_the_report_links_and_api_lists_the_routes(api):
    _, client, _ = api
    page = (await client.get("/")).text
    for element_id in ("report", "report-md", "report-json", "report-hint"):
        assert f'id="{element_id}"' in page, element_id
    assert re.search(r'<a class="btn btn-bone" id="report-md" download href="#">'
                     r'Download the autopsy report \(Markdown\)</a>', page)
    assert "Includes the declared graph, conflicts with evidence, known OSV findings, unknowns and the last rehearsed surgery." in page
    endpoints = (await client.get("/api")).json()["endpoints"]
    assert "GET /api/patients/{id}/report.md" in endpoints
    assert "GET /api/patients/{id}/report.json" in endpoints
