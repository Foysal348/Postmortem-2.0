"""
POST /api/patients/{id}/operations (task 14.4, R7.1-R7.4).

PyPI, wheels and OSV come from the recorded fixtures in test_api.py; the resolver is a
fake that records what it was asked to resolve, so no pip runs and no network is used.
"""

from __future__ import annotations

import httpx
import pytest

from app.cache import Cache
from app.main import SAMPLE_PATH, create_app
from app.models import ResolutionResult
from tests.unit.test_api import make_handler

OK_LABEL = "Constraints satisfied - runtime not tested"


class FakeResolver:
    def __init__(self):
        self.calls = []

    async def __call__(self, requirements):
        pins = {r.canonical_name: r.specifier for r in requirements}
        self.calls.append(pins)
        if pins.get("urllib3") == "==1.24.1":
            return ResolutionResult(ok=False, error="ERROR: Cannot install requests==2.19.0 and urllib3==1.24.1 ...",
                                    environment={"target_python_version": "3.12"}, label="No installable set")
        resolved = {name: spec.lstrip("=") for name, spec in pins.items() if spec.startswith("==")}
        return ResolutionResult(ok=True, resolved=resolved, environment={"target_python_version": "3.12"},
                                label=OK_LABEL)


@pytest.fixture
async def api():
    calls = []
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(make_handler(calls=calls)))
    resolver = FakeResolver()
    app = create_app(cache=Cache(":memory:"), http_client=outbound, resolver=resolver)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        pid = (await client.post("/api/patients/sample")).json()["patient_id"]
        yield client, pid, resolver
    await outbound.aclose()


async def post_ops(client, pid, body):
    return await client.post(f"/api/patients/{pid}/operations", json=body)


async def test_set_pin_urllib3_1_23_survives_with_an_exact_diff(api):
    client, pid, resolver = api
    res = await post_ops(client, pid, {"operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}]})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["changed"] is True
    changed = [(d["type"], d["text"], d["line"]) for d in body["diff"] if d["type"] != "unchanged"]
    assert changed == [("removed", "urllib3==1.24.1", 9), ("added", "urllib3==1.23", 9)]
    assert "-urllib3==1.24.1\n+urllib3==1.23" in body["unified_diff"]
    assert body["edited_manifest"] == SAMPLE_PATH.read_text(encoding="utf-8").replace("urllib3==1.24.1", "urllib3==1.23")
    assert body["resolution"]["ok"] is True and body["resolution"]["label"] == OK_LABEL
    assert body["verdict"] == "The patient survives"
    assert body["honesty"] == "Constraints satisfied - runtime not tested"
    assert resolver.calls[-1]["urllib3"] == "==1.23"


async def test_osv_before_and_after_are_reported(api):
    client, pid, _ = api
    body = (await post_ops(client, pid, {"operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}]})).json()
    assert body["osv_before"]["urllib3"]["version"] == "1.24.1"
    assert body["osv_before"]["urllib3"]["raw_count"] == 1
    assert body["osv_after"]["urllib3"]["version"] == "1.23"
    assert body["osv_after"]["urllib3"]["raw_count"] == 0
    assert "does not mean safe" in body["osv_after"]["urllib3"]["label"]
    assert body["osv_after"]["requests"]["raw_count"] == 2


async def test_osv_counts_carry_the_worst_known_severity(api):
    """The after-surgery overlay names the worst severity from the server, never a
    guess: the findings' worst known label, None when no finding gives one or there
    are none. **Validates: Requirements 7.8**"""
    client, pid, _ = api
    body = (await post_ops(client, pid, {"operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}]})).json()
    assert body["osv_after"]["requests"]["worst_severity"] == "HIGH"
    assert body["osv_after"]["urllib3"]["dedup_count"] == 0 and body["osv_after"]["urllib3"]["worst_severity"] is None
    # urllib3 1.24.1 has one finding whose record gives no severity.
    assert body["osv_before"]["urllib3"]["dedup_count"] == 1 and body["osv_before"]["urllib3"]["worst_severity"] is None
    assert all("worst_severity" in v for v in body["osv_after"].values())


async def test_baseline_keeps_the_conflict_and_returns_pips_message(api):
    client, pid, resolver = api
    body = (await post_ops(client, pid, {"operations": []})).json()
    assert body["changed"] is False and all(d["type"] == "unchanged" for d in body["diff"])
    assert body["resolution"]["ok"] is False
    assert "Cannot install requests==2.19.0 and urllib3==1.24.1" in body["resolution"]["error"]
    assert body["verdict"] == "The patient dies on the table"
    assert body["honesty"].startswith("Constraints not satisfied") and body["honesty"].endswith("runtime not tested")
    assert body["osv_after"] is None
    assert resolver.calls[-1]["urllib3"] == "==1.24.1"


async def test_a_single_operation_object_is_accepted(api):
    client, pid, _ = api
    res = await post_ops(client, pid, {"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"})
    assert res.status_code == 200 and res.json()["resolution"]["ok"] is True


async def test_force_remove_reports_impact_and_leaves_the_manifest(api):
    client, pid, resolver = api
    body = (await post_ops(client, pid, {"operations": [{"kind": "force_remove", "package": "urllib3"}]})).json()
    assert body["changed"] is False
    assert [d["package"] for d in body["force_remove"][0]["impacted"]] == ["requests"]
    assert "not a resolver run" in body["force_remove"][0]["label"]


async def test_remove_pin_sends_the_shorter_manifest(api):
    client, pid, resolver = api
    body = (await post_ops(client, pid, {"operations": [{"kind": "remove_pin", "package": "markupsafe"}]})).json()
    assert [d["text"] for d in body["diff"] if d["type"] == "removed"] == ["MarkupSafe==1.0"]
    assert "markupsafe" not in resolver.calls[-1]
    assert any("may still bring it back" in n for n in body["notes"])


@pytest.mark.parametrize("body, status", [
    ({"operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.0 --index-url https://x"}]}, 422),
    ({"operations": [{"kind": "set_pin", "package": "urllib3"}]}, 422),
    ({"operations": [{"kind": "remove_pin", "package": "pysocks"}]}, 422),
    ({"operations": [{"kind": "explode", "package": "urllib3"}]}, 422),
    ({"operations": [{"kind": "remove_pin", "package": "urllib3"}] * 11}, 422),
    ({"operations": "set_pin"}, 422),
    ({"operations": [{"kind": "force_remove", "package": "django"}]}, 404),
])
async def test_bad_operations_are_refused_without_running_the_resolver(api, body, status):
    client, pid, resolver = api
    res = await post_ops(client, pid, body)
    assert res.status_code == status, res.text
    assert resolver.calls == []


async def test_unknown_patient_is_404(api):
    client, _, _ = api
    assert (await post_ops(client, "nope", {"operations": []})).status_code == 404


async def test_resolver_gets_only_accepted_lines():
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(make_handler()))
    resolver = FakeResolver()
    app = create_app(cache=Cache(":memory:"), http_client=outbound, resolver=resolver)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        created = await client.post("/api/patients", json={"text": "click==6.7\n-r other.txt\nurllib3==1.24.1\n"})
        pid = created.json()["patient_id"]
        body = (await post_ops(client, pid, {"operations": [{"kind": "set_pin", "package": "urllib3", "new_spec": "==1.23"}]})).json()
    await outbound.aclose()
    assert "-r other.txt" in body["edited_manifest"]
    assert resolver.calls == [{"click": "==6.7", "urllib3": "==1.23"}]