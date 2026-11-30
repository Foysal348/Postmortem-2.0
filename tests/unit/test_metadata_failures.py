"""Failure-handling tests for app/metadata.py (R2.6, R2.7, R2.9, R2.10, R2.11).

Uses httpx.MockTransport; no live network.
"""

import io
import zipfile

import httpx
import pytest

from app.cache import Cache
from app.metadata import recover_metadata
from app.models import EvidenceSource, ParsedRequirement


def _req(name="flask", spec="==0.12.2", pinned=True):
    return ParsedRequirement(
        canonical_name=name,
        extras=[],
        specifier=spec,
        marker=None,
        pinned=pinned,
        raw_line=f"{name}{spec}",
        line_number=0,
    )


def _release(wheel=True):
    return {
        "info": {"name": "flask", "version": "0.12.2", "requires_dist": []},
        "urls": [
            {
                "filename": "flask-0.12.2-py2.py3-none-any.whl" if wheel else "flask-0.12.2.tar.gz",
                "url": "https://files.pythonhosted.org/flask.whl" if wheel else "https://files.pythonhosted.org/flask.tar.gz",
                "packagetype": "bdist_wheel" if wheel else "sdist",
            }
        ],
    }


def _wheel(metadata_lines=None, with_metadata=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("flask-0.12.2.dist-info/wheel", "Wheel-Version: 1.0\n")
        if with_metadata:
            zf.writestr(
                "flask-0.12.2.dist-info/METADATA",
                "\n".join(metadata_lines or ["Metadata-Version: 2.0", "Name: flask"]) + "\n",
            )
    return buf.getvalue()


async def _run(handler, req=None):
    cache = Cache(db_path=":memory:")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await recover_metadata(req or _req(), cache, client)


@pytest.mark.asyncio
async def test_unpinned_makes_no_requests():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={})

    result = await _run(handler, _req(spec=">=1.0", pinned=False))
    assert calls == []
    assert result.is_unknown and result.evidence.source == EvidenceSource.UNKNOWN


@pytest.mark.asyncio
async def test_http_500_is_unreachable():
    result = await _run(lambda r: httpx.Response(500))
    assert result.unknown_reason == "PyPI unreachable"
    assert result.dependencies == []


@pytest.mark.asyncio
async def test_connect_error_is_unreachable():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    result = await _run(handler)
    assert result.unknown_reason == "PyPI unreachable"


@pytest.mark.asyncio
async def test_malformed_json_is_unknown_not_exception():
    result = await _run(lambda r: httpx.Response(200, content=b"<html>not json"))
    assert result.is_unknown
    assert result.unknown_reason == "invalid response from PyPI"


@pytest.mark.asyncio
async def test_non_object_json_is_unknown():
    result = await _run(lambda r: httpx.Response(200, json=["x"]))
    assert result.unknown_reason == "invalid response from PyPI"


@pytest.mark.asyncio
async def test_bad_requires_dist_type_is_unknown():
    body = {"info": {"requires_dist": "oops"}, "urls": []}
    result = await _run(lambda r: httpx.Response(200, json=body))
    assert result.is_unknown


@pytest.mark.asyncio
async def test_stage2_wheel_timeout_is_timeout_not_no_wheel():
    def handler(request):
        if request.url.path.endswith("/json"):
            return httpx.Response(200, json=_release())
        raise httpx.ReadTimeout("slow", request=request)

    result = await _run(handler)
    assert result.unknown_reason == "PyPI timeout"


@pytest.mark.asyncio
async def test_stage2_wheel_download_404_is_unknown():
    def handler(request):
        if request.url.path.endswith("/json"):
            return httpx.Response(200, json=_release())
        return httpx.Response(404)

    result = await _run(handler)
    assert result.is_unknown and result.evidence.source == EvidenceSource.UNKNOWN


@pytest.mark.asyncio
async def test_stage2_corrupt_zip_is_unknown():
    def handler(request):
        if request.url.path.endswith("/json"):
            return httpx.Response(200, json=_release())
        return httpx.Response(200, content=b"not a zip")

    result = await _run(handler)
    assert result.unknown_reason == "wheel METADATA unreadable"


@pytest.mark.asyncio
async def test_stage2_missing_metadata_is_unknown():
    def handler(request):
        if request.url.path.endswith("/json"):
            return httpx.Response(200, json=_release())
        return httpx.Response(200, content=_wheel(with_metadata=False))

    result = await _run(handler)
    assert result.unknown_reason == "wheel METADATA unreadable"


@pytest.mark.asyncio
async def test_wheel_without_requires_dist_is_zero_deps_not_unknown():
    def handler(request):
        if request.url.path.endswith("/json"):
            return httpx.Response(200, json=_release())
        return httpx.Response(200, content=_wheel())

    result = await _run(handler)
    assert not result.is_unknown
    assert result.dependencies == []
    assert result.evidence.source == EvidenceSource.WHEEL_METADATA


@pytest.mark.asyncio
async def test_404_reason_exact():
    result = await _run(lambda r: httpx.Response(404))
    assert result.unknown_reason == "not found on PyPI"
