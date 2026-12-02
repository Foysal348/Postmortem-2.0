"""
UTC timestamps everywhere (task 16.1, R2.12, R8.1).

- New cache rows store an aware UTC fetched_at, and a get returns it aware.
- A legacy row with a naive fetched_at (written in local time by an older build) is a
  cache miss for every getter, never reinterpreted as UTC, and never raises.
- Every fetched_at in the API payload and in the report (JSON and Markdown) is aware
  UTC and not later than the report's generated_at.
- No naive datetime.now() or datetime.utcnow( in app/.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import pytest

from app.cache import Cache
from app.main import create_app
from app.osv import _parse_timestamp
from tests.unit.test_api import make_handler
from tests.unit.test_operations_api import FakeResolver

APP_DIR = Path(__file__).resolve().parents[2] / "app"

# (table, key column, key, setter name, entry getter name, stat prefix)
GETTERS = [
    ("pypi_cache", "package_name", "flask:0.12.2", "set_pypi_json", "get_pypi_entry", "pypi"),
    ("pypi_cache", "package_name", "versions:urllib3", "set_pypi_json", "get_pypi_entry", "pypi"),
    ("osv_cache", "query_hash", "abc123", "set_osv_query", "get_osv_query_entry", "osv_query"),
    ("osv_details_cache", "osv_id", "GHSA-x84v-xcm2-53pg", "set_osv_details", "get_osv_details_entry", "osv_details"),
]


def _is_utc(dt: datetime) -> bool:
    return dt.tzinfo is not None and dt.utcoffset() == timedelta(0)


# --- cache ---------------------------------------------------------------------------


@pytest.mark.parametrize("table,column,key,setter,getter,stat", GETTERS)
def test_new_cache_rows_are_aware_utc(table, column, key, setter, getter, stat):
    with TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "cache.db")
        cache = Cache(db_path=db_path)
        written = getattr(cache, setter)(key, {"k": 1})
        assert _is_utc(written)

        conn = sqlite3.connect(db_path)
        (stored,) = conn.execute(f"SELECT fetched_at FROM {table} WHERE {column} = ?", (key,)).fetchone()
        conn.close()
        assert _is_utc(datetime.fromisoformat(stored))

        entry = getattr(cache, getter)(key)
        assert entry is not None
        data, fetched_at = entry
        assert data == {"k": 1}
        assert _is_utc(fetched_at)
        assert fetched_at == written
        assert fetched_at <= datetime.now(timezone.utc)


@pytest.mark.parametrize("table,column,key,setter,getter,stat", GETTERS)
def test_naive_legacy_row_is_a_cache_miss(table, column, key, setter, getter, stat):
    with TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "cache.db")
        cache = Cache(db_path=db_path)
        # An older build wrote local time without an offset; on a UTC+6 machine that is
        # 6 hours ahead of UTC.
        legacy = (datetime.now(timezone.utc) + timedelta(hours=6)).replace(tzinfo=None).isoformat()
        conn = sqlite3.connect(db_path)
        conn.execute(
            f"INSERT INTO {table} ({column}, response_json, fetched_at, ttl_seconds) VALUES (?, ?, ?, ?)",
            (key, json.dumps({"legacy": True}), legacy, 86400),
        )
        conn.commit()
        conn.close()

        before = cache.cache_stats()
        assert getattr(cache, getter)(key) is None
        after = cache.cache_stats()
        assert getattr(after, f"{stat}_misses") == getattr(before, f"{stat}_misses") + 1
        assert getattr(after, f"{stat}_hits") == getattr(before, f"{stat}_hits")

        # The caller fetches again and overwrites the row; the new row is a hit.
        getattr(cache, setter)(key, {"fresh": True})
        data, fetched_at = getattr(cache, getter)(key)
        assert data == {"fresh": True}
        assert _is_utc(fetched_at)


def test_osv_timestamps_parse_aware_and_naive_ones_are_not_guessed():
    parsed = _parse_timestamp("2021-06-10T06:51:00.123456789Z")
    assert parsed == datetime(2021, 6, 10, 6, 51, 0, 123456, tzinfo=timezone.utc)
    assert _is_utc(parsed)
    assert _is_utc(_parse_timestamp("2024-02-20T20:30:00+06:00"))
    assert _parse_timestamp("2024-02-20T14:30:00") is None


# --- API payload and report ----------------------------------------------------------


def _fetched_at_values(value) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "fetched_at" and v is not None:
                found.append(v)
            else:
                found.extend(_fetched_at_values(v))
    elif isinstance(value, list):
        for item in value:
            found.extend(_fetched_at_values(item))
    return found


ISO = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?"


@pytest.fixture
async def api():
    outbound = httpx.AsyncClient(transport=httpx.MockTransport(make_handler()))
    app = create_app(cache=Cache(":memory:"), http_client=outbound, resolver=FakeResolver())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        pid = (await client.post("/api/patients/sample")).json()["patient_id"]
        yield client, pid
    await outbound.aclose()


async def test_api_payload_fetched_at_carries_an_offset(api):
    client, pid = api
    payload = (await client.get(f"/api/patients/{pid}")).json()
    values = _fetched_at_values(payload)
    assert values
    for raw in values:
        assert _is_utc(datetime.fromisoformat(raw)), raw


async def test_report_fetched_at_is_utc_and_not_after_generated_at(api):
    client, pid = api
    data = json.loads((await client.get(f"/api/patients/{pid}/report.json")).text)
    generated = datetime.fromisoformat(data["summary"]["generated_at"])
    assert _is_utc(generated)
    values = _fetched_at_values(data)
    assert values
    for raw in values:
        fetched = datetime.fromisoformat(raw)
        assert _is_utc(fetched), raw
        assert fetched <= generated, (raw, data["summary"]["generated_at"])

    md = (await client.get(f"/api/patients/{pid}/report.md")).text
    generated_md = datetime.fromisoformat(re.search(rf"Generated at: ({ISO}) \(UTC\)", md).group(1))
    fetched_md = re.findall(rf"fetched ({ISO})", md)
    assert fetched_md
    # Every timestamp in the Markdown (the "fetched" text and the "Fetched at" column).
    for raw in fetched_md + re.findall(ISO, md):
        shown = datetime.fromisoformat(raw)
        assert _is_utc(shown), raw
        assert shown <= generated_md, (raw, generated_md)


# --- guard ---------------------------------------------------------------------------


def test_no_naive_now_or_utcnow_in_app():
    offenders = []
    for path in sorted(APP_DIR.rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if re.search(r"datetime\.now\(\s*\)|\.utcnow\(", line):
                offenders.append(f"{path.relative_to(APP_DIR.parent)}:{number}: {line.strip()}")
    assert offenders == []
