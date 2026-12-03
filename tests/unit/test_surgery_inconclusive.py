"""
An inconclusive surgery through the API and the report (task 18.2, R7.6).

The app runs on the recorded fixtures from test_api.py (no network). The resolver is
the real worker (app.surgery.worker.run_resolver) with a fake pip runner whose output
shows a network failure, so the whole chain from pip output to verdict is exercised.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.cache import Cache
from app.main import HONESTY_INCONCLUSIVE, INCONCLUSIVE, create_app
from app.surgery.worker import run_resolver
from tests.unit.test_api import make_handler
from tests.unit.test_worker import NETWORK_STDERR, FakePip

SET_PIN_1_23 = {"operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}]}


@pytest.fixture
async def api():
    pip = FakePip(returncode=1, stderr=NETWORK_STDERR)

    async def resolver(requirements):
        return await run_resolver(requirements, runner=pip)

    outbound = httpx.AsyncClient(transport=httpx.MockTransport(make_handler()))
    app = create_app(cache=Cache(":memory:"), http_client=outbound, resolver=resolver)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        pid = (await client.post("/api/patients/sample")).json()["patient_id"]
        yield client, pid, pip
    await outbound.aclose()


async def test_a_network_failure_is_inconclusive_never_dies(api):
    client, pid, pip = api
    res = await client.post(f"/api/patients/{pid}/operations", json=SET_PIN_1_23)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["verdict"] == INCONCLUSIVE == "The surgery was inconclusive"
    assert body["honesty"] == HONESTY_INCONCLUSIVE == (
        "The resolver did not finish for CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17): "
        "nothing is known about these constraints")
    assert body["resolution"]["ok"] is False and body["resolution"]["inconclusive"] is True
    assert "Hint:" not in body["resolution"]["error"]
    assert body["osv_after"] is None
    # The exact diff is still shown: the edit was built, only the resolver did not finish.
    assert [(d["type"], d["text"]) for d in body["diff"] if d["type"] != "unchanged"] == [
        ("removed", "urllib3==1.24.1"), ("added", "urllib3==1.23")]
    assert len(pip.calls) == 1


async def test_the_report_states_the_inconclusive_surgery(api):
    client, pid, _ = api
    await client.post(f"/api/patients/{pid}/operations", json=SET_PIN_1_23)
    md = (await client.get(f"/api/patients/{pid}/report.md")).text
    assert "Verdict: **The surgery was inconclusive**" in md
    assert "nothing is known about these constraints" in md
    assert "Constraints satisfied: unknown (the resolver did not finish)" in md
    assert "dies on the table" not in md
    data = json.loads((await client.get(f"/api/patients/{pid}/report.json")).text)
    assert data["surgery"]["verdict"] == "The surgery was inconclusive"
    assert data["surgery"]["resolution"]["inconclusive"] is True
