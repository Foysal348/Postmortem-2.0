"""
Metadata recovery: PyPI JSON → wheel METADATA → Unknown fallback chain.

Implements R2 (Metadata Recovery) with exhaustive error handling and evidence tracking.

The recovery flow for a pinned package@version:
1. Stage 1: Fetch PyPI release JSON, parse requires_dist (R2.1)
2. Stage 2: If empty/missing, read the wheel's .dist-info/METADATA (R2.2): the small
   PEP 658 .metadata file PyPI serves next to the wheel when its sha256 is listed,
   else the wheel itself. The release JSON from Stage 1 is reused, and the parsed
   Requires-Dist lines are cached, so a warm cache makes no network request.
3. Stage 3: If no wheel exists, mark as Unknown (R2.3)

All failures are caught and converted to Unknown results (R2.10). A timeout, connection
error or HTTP 5xx is retried once first (R2.14, retry_once); failures are never cached.
Every edge carries evidence of its source (R2.4).
Unpinned nodes skip all fetching (R2.6).
"""

import asyncio
import hashlib
import io
import json
import re
import weakref
import zipfile
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional, TypeVar
from urllib.parse import urlparse

import httpx
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from app.cache import Cache
from app.models import (
    DependencyEdge,
    Evidence,
    EvidenceSource,
    MetadataResult,
    ParsedRequirement,
)


# PyPI JSON API endpoint
PYPI_API_BASE = "https://pypi.org/pypi"

# HTTP client timeout (seconds)
HTTP_TIMEOUT = 10

# Regex to parse RFC 822 Requires-Dist header
# Format: "Requires-Dist: name[extras] specifier [; marker]"
REQUIRES_DIST_REGEX = re.compile(r"^Requires-Dist:\s*(.+)$", re.IGNORECASE)

# R11.4: wheel and PEP 658 .metadata downloads. Anyone can publish to PyPI, so the
# files are untrusted input: one host only, streamed with byte caps, and a METADATA
# zip entry is size-checked before it is read. Each refusal is an Unknown reason.
ALLOWED_DOWNLOAD_HOST = "files.pythonhosted.org"
MAX_WHEEL_BYTES = 64 * 1024 * 1024  # a whole wheel, as downloaded (decoded bytes)
MAX_METADATA_FILE_BYTES = 2 * 1024 * 1024  # the PEP 658 <wheel url>.metadata file
MAX_METADATA_ENTRY_BYTES = 2 * 1024 * 1024  # the .dist-info/METADATA entry in the zip

# R11.7: full wheel downloads running at once, across the whole app (per event loop;
# the app runs one). graph.py fetches 10 packages at a time and two cold analyses may
# run together, so without this up to 20 bodies of up to 64 MiB could sit in memory on
# a 512 MB instance. PEP 658 .metadata files are not gated: each is capped at 2 MiB
# (MAX_METADATA_FILE_BYTES), so 20 at once stay under 40 MiB, and they are the common
# path, so gating them would only slow cold analyses down.
WHEEL_DOWNLOAD_CONCURRENCY = 3

# R2.14: one retry after a transient failure (timeout, connection error, HTTP 5xx),
# after this pause. Shared by metadata.py, osv.py and surgery/versions.py; read at call
# time, so tests set it to 0. A 4xx answer and a cap refusal (R11.4) are not retried.
RETRY_PAUSE_SECONDS = 0.5
TRANSIENT_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)

_T = TypeVar("_T")


def is_transient(exc: BaseException) -> bool:
    """A timeout, a connection error or an HTTP 5xx status error (R2.14)."""
    if isinstance(exc, TRANSIENT_ERRORS):
        return True
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code >= 500


def is_server_error(response: object) -> bool:
    """An httpx.Response with an HTTP 5xx status."""
    return isinstance(response, httpx.Response) and response.status_code >= 500


async def retry_once(
    call: Callable[[], Awaitable[_T]], retry_if: Optional[Callable[[_T], bool]] = None
) -> _T:
    """
    Run `call`; after a transient exception, or a result `retry_if` marks as failed
    (an HTTP 5xx response), pause RETRY_PAUSE_SECONDS and run it once more (R2.14).
    The second outcome is returned or raised as it is, so callers keep their own
    failure handling (R2.10). Other exceptions propagate at once.
    """
    try:
        result = await call()
    except Exception as exc:
        if not is_transient(exc):
            raise
    else:
        if retry_if is None or not retry_if(result):
            return result
    await asyncio.sleep(RETRY_PAUSE_SECONDS)
    return await call()


_wheel_gates: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = (
    weakref.WeakKeyDictionary()
)


def _wheel_gate() -> asyncio.Semaphore:
    """The semaphore for full wheel downloads on the running event loop (R11.7).

    One per loop: an asyncio.Semaphore is bound to the loop it first waits on, and tests
    run many loops in one process."""
    loop = asyncio.get_running_loop()
    gate = _wheel_gates.get(loop)
    if gate is None:
        gate = _wheel_gates[loop] = asyncio.Semaphore(WHEEL_DOWNLOAD_CONCURRENCY)
    return gate


class _Refused(Exception):
    """A download or zip entry was refused (R11.4); the message is the Unknown reason."""


def _mb(n: int) -> str:
    mb = 1024 * 1024
    return f"{n // mb} MB" if n % mb == 0 else f"{n} bytes"


def _check_download_url(url: str) -> None:
    """Allow only https://files.pythonhosted.org/... (default port, no user info)."""
    try:
        parsed = urlparse(url)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        raise _Refused("Refused download from an unparseable URL")
    if (
        parsed.scheme != "https"
        or host != ALLOWED_DOWNLOAD_HOST
        or port not in (None, 443)
        or parsed.username is not None
        or parsed.password is not None
    ):
        shown = host or "an unparseable URL"
        if host and parsed.scheme != "https":
            shown = f"{host} (not https)"
        raise _Refused(f"Refused download from {shown}")


async def _download_capped(
    http_client: httpx.AsyncClient, url: str, cap: int, what: str, raise_for_status: bool,
    gated: bool = False,
) -> Optional[bytes]:
    """
    Stream one file and stop as soon as it passes `cap` bytes (R11.4).

    Returns the body, or None for a non-200 answer when raise_for_status is False.
    A declared or actual size over the cap raises _Refused (never retried); the rest of
    the body is never read. A timeout, connection error or HTTP 5xx is retried once
    (R2.14). `gated` downloads wait for a WHEEL_DOWNLOAD_CONCURRENCY slot (R11.7); the
    slot is not held during the retry pause.
    """
    _check_download_url(url)

    async def once() -> Optional[bytes]:
        if not gated:
            return await _stream_capped(http_client, url, cap, what)
        async with _wheel_gate():
            return await _stream_capped(http_client, url, cap, what)

    try:
        return await retry_once(once)
    except httpx.HTTPStatusError:
        if raise_for_status:
            raise
        return None


async def _stream_capped(http_client: httpx.AsyncClient, url: str, cap: int, what: str) -> Optional[bytes]:
    """One capped GET. A 3xx/4xx/5xx raises HTTPStatusError; another non-200 2xx is None."""
    too_big = f"Refused {what} over {_mb(cap)}"
    async with http_client.stream("GET", url) as response:
        if response.status_code != 200:
            response.raise_for_status()
            return None
        declared = response.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > cap:
            raise _Refused(too_big)
        chunks: list[bytes] = []
        total = 0
        async for chunk in response.aiter_bytes():
            total += len(chunk)
            if total > cap:
                raise _Refused(too_big)
            chunks.append(chunk)
    return b"".join(chunks)


class _FallThrough:
    """Stage 1 found no requires_dist: carries the release JSON on to Stage 2."""

    def __init__(self, release_data: dict, file_facts: Optional[dict] = None):
        self.release_data = release_data
        self.file_facts = file_facts or {}


def _file_facts(release_data: dict, url: str, fetched_at: Optional[datetime]) -> dict:
    """
    R2.13: target_wheel (and its evidence) from the release JSON's `urls[]`, which
    Stage 1 already holds, so no extra request. The tag rules live in
    app.surgery.versions (imported here because that module imports this one).
    """
    from app.surgery.versions import pinned_target_wheel

    target_wheel = pinned_target_wheel(release_data.get("urls"))
    if target_wheel is None:
        return {}
    evidence = Evidence(
        source=EvidenceSource.PYPI_JSON, url=url, fetched_at=fetched_at or datetime.now(timezone.utc)
    )
    return {"target_wheel": target_wheel, "target_wheel_evidence": evidence}


class MetadataRecoveryError(Exception):
    """Base exception for metadata recovery errors (all caught internally)."""

    pass


async def recover_metadata(
    req: ParsedRequirement, cache: Cache, http_client: Optional[httpx.AsyncClient] = None
) -> MetadataResult:
    """
    Recover dependencies for a package via the fallback chain.

    Implements R2.1 → R2.3 with exhaustive failure handling.

    Args:
        req: Parsed requirement from the manifest
        cache: Cache instance for PyPI and OSV responses
        http_client: Optional httpx.AsyncClient to reuse; created if None

    Returns:
        MetadataResult with dependencies list, evidence source, and error (if any)
    """
    # R2.6: Skip unpinned nodes
    if not req.pinned:
        return MetadataResult(
            package_name=req.canonical_name,
            version="",
            dependencies=[],
            evidence=Evidence(
                source=EvidenceSource.UNKNOWN,
                url=None,
                fetched_at=datetime.now(timezone.utc),
            ),
            error="Unpinned requirement: version not determined",
        )

    # Create HTTP client if not provided
    should_close_client = False
    if http_client is None:
        http_client = httpx.AsyncClient(timeout=HTTP_TIMEOUT)
        should_close_client = True

    # Extract version from the pinned specifier (should be exactly "==X.Y.Z")
    version_str = req.specifier.lstrip("=").strip()
    try:

        # Stage 1: Try PyPI JSON (R2.1)
        stage1 = await _stage1_pypi_json(
            req.canonical_name, version_str, cache, http_client
        )
        if isinstance(stage1, MetadataResult):
            return stage1

        # Stage 2: Try wheel METADATA (R2.2), reusing Stage 1's release JSON
        release_data = stage1.release_data if isinstance(stage1, _FallThrough) else {}
        result = await _stage2_wheel_metadata(
            req.canonical_name, version_str, release_data, cache, http_client
        )
        if result is not None:
            return result.model_copy(update=stage1.file_facts)

        # Stage 3: Unknown (R2.3). No wheel at all: this reason already says so, so
        # target_wheel stays None and the organ does not report it twice (R2.13).
        return MetadataResult(
            package_name=req.canonical_name,
            version=version_str,
            dependencies=[],
            evidence=Evidence(
                source=EvidenceSource.UNKNOWN,
                url=None,
                fetched_at=datetime.now(timezone.utc),
            ),
            error="No wheel found on PyPI",
        )

    except Exception as e:
        # R2.10: Catch all exceptions and return Unknown
        return MetadataResult(
            package_name=req.canonical_name,
            version=version_str,
            dependencies=[],
            evidence=Evidence(
                source=EvidenceSource.UNKNOWN,
                url=None,
                fetched_at=datetime.now(timezone.utc),
            ),
            error=f"Metadata recovery failed: {str(e)}",
        )

    finally:
        if should_close_client:
            await http_client.aclose()


async def _stage1_pypi_json(
    package_name: str,
    version: str,
    cache: Cache,
    http_client: httpx.AsyncClient,
) -> "MetadataResult | _FallThrough":
    """
    Stage 1: Recover dependencies from PyPI release JSON.

    Implements R2.1: fetch PyPI JSON for specific version, parse requires_dist.

    Uses versioned endpoint: https://pypi.org/pypi/{name}/{version}/json
    to get metadata for the pinned version, not the latest.

    Args:
        package_name: Canonical package name
        version: Version string (e.g., "1.2.3")
        cache: Cache instance
        http_client: HTTP client

    Returns:
        MetadataResult (success or Unknown), or _FallThrough carrying the release JSON
        when requires_dist is empty or missing (Stage 2 runs next).
    """
    url = f"{PYPI_API_BASE}/{package_name}/{version}/json"
    try:
        # Try cache first (keyed by package + version)
        cache_key = f"{package_name}@{version}"
        entry = cache.get_pypi_entry(cache_key)
        cached_response, fetched_at = entry if entry is not None else (None, None)

        if cached_response is None:
            # Fetch from PyPI using versioned endpoint (one retry if transient, R2.14)
            response = await retry_once(lambda: http_client.get(url), is_server_error)

            if response.status_code == 404:
                # R2.9: Package or version not found on PyPI
                fetched_at = cache.set_pypi_json(
                    cache_key,
                    {"error": "not_found"},
                    ttl_seconds=86400,  # Cache 404 for 24h
                )
                return MetadataResult(
                    package_name=package_name,
                    version=version,
                    dependencies=[],
                    evidence=Evidence(
                        source=EvidenceSource.UNKNOWN,
                        url=url,
                        fetched_at=fetched_at or datetime.now(timezone.utc),
                    ),
                    error="not found on PyPI",
                )

            response.raise_for_status()
            cached_response = response.json()

            if not isinstance(cached_response, dict):
                return _unknown(package_name, version, url, "invalid response from PyPI")

            # Cache the response
            fetched_at = cache.set_pypi_json(cache_key, cached_response)
        else:
            # Check if this is a cached 404
            if isinstance(cached_response, dict) and cached_response.get("error") == "not_found":
                return MetadataResult(
                    package_name=package_name,
                    version=version,
                    dependencies=[],
                    evidence=Evidence(
                        source=EvidenceSource.UNKNOWN,
                        url=url,
                        fetched_at=fetched_at or datetime.now(timezone.utc),
                    ),
                    error="not found on PyPI",
                )

        # Extract requires_dist from info section
        # (not from files list, which is the downloadable artifacts)
        info = cached_response.get("info") or {}
        requires_dist = info.get("requires_dist") if isinstance(info, dict) else None
        if requires_dist is not None and not isinstance(requires_dist, list):
            return _unknown(package_name, version, url, "invalid response from PyPI")
        if requires_dist:
            requires_dist = [r for r in requires_dist if isinstance(r, str)]

        file_facts = _file_facts(cached_response, url, fetched_at)

        if requires_dist and len(requires_dist) > 0:
            # Stage 1 success: parse requires_dist
            edges = _parse_requires_dist(
                requires_dist,
                package_name,
                EvidenceSource.PYPI_JSON,
                url,
                fetched_at,
            )

            return MetadataResult(
                package_name=package_name,
                version=version,
                dependencies=edges,
                evidence=Evidence(
                    source=EvidenceSource.PYPI_JSON,
                    url=url,
                    fetched_at=fetched_at or datetime.now(timezone.utc),
                ),
                error=None,
                **file_facts,
            )

        # requires_dist is empty or missing; fall through to Stage 2
        # This is intentional: some packages have empty requires_dist in PyPI JSON
        # but have dependencies listed in wheel METADATA (e.g., flask 0.12.2)
        return _FallThrough(cached_response, file_facts)

    except httpx.TimeoutException:
        # R2.7: PyPI timeout
        return _unknown(package_name, version, url, "PyPI timeout")

    except (httpx.RequestError, httpx.HTTPError):
        # R2.7: PyPI unreachable (connection errors, HTTP 5xx, etc.)
        return _unknown(package_name, version, url, "PyPI unreachable")

    except ValueError:
        # Malformed JSON body (json.JSONDecodeError is a ValueError)
        return _unknown(package_name, version, url, "invalid response from PyPI")


def _unknown(
    package_name: str, version: str, url: Optional[str], reason: str
) -> MetadataResult:
    """Build an Unknown MetadataResult carrying the reason (R2.7, R2.9, R2.10, R2.11)."""
    return MetadataResult(
        package_name=package_name,
        version=version,
        dependencies=[],
        evidence=Evidence(
            source=EvidenceSource.UNKNOWN,
            url=url,
            fetched_at=datetime.now(timezone.utc),
        ),
        error=reason,
    )


def _wheel_metadata_cache_key(package_name: str, version: str) -> str:
    return f"wheel-metadata:{package_name}@{version}"


def _pick_wheel(urls: list) -> Optional[dict]:
    """
    Choose which wheel of the release to read METADATA from.

    Only bdist_wheel files listed in the PyPI JSON with an https URL are used (never a
    constructed URL). Pure wheels (*-none-any.whl) come first, then the smallest file:
    wheels of one release share their Requires-Dist (platform differences are carried
    by markers), so reading the smallest one avoids multi-megabyte downloads.
    """
    wheels = [
        u
        for u in urls
        if isinstance(u, dict)
        and u.get("packagetype") == "bdist_wheel"
        and str(u.get("filename") or "").endswith(".whl")
        and str(u.get("url") or "").startswith("https://")
    ]
    if not wheels:
        return None

    def rank(item: dict) -> tuple:
        size = item.get("size")
        return (
            0 if str(item["filename"]).endswith("-none-any.whl") else 1,
            size if isinstance(size, int) else float("inf"),
        )

    return min(wheels, key=rank)


def _core_metadata_sha256(item: dict) -> Optional[str]:
    """sha256 of the PEP 658 metadata file PyPI serves next to the wheel, if any."""
    for key in ("core-metadata", "data-dist-info-metadata"):
        value = item.get(key)
        if isinstance(value, dict) and isinstance(value.get("sha256"), str):
            return value["sha256"]
    return None


async def _read_wheel_metadata(
    item: dict, package_name: str, version: str, http_client: httpx.AsyncClient
) -> tuple[Optional[str], str]:
    """
    Return (METADATA text or None, evidence URL) for one wheel.

    PEP 658/714: PyPI serves the wheel's METADATA file at <wheel url>.metadata and
    lists its sha256 under "core-metadata". That file is a few KB instead of a wheel of
    several MB. It is used only when its sha256 matches; otherwise the wheel itself is
    downloaded and METADATA is read from the zip. Package code is never executed.

    Both downloads go only to files.pythonhosted.org and are streamed with a byte cap
    (R11.4); a refusal raises _Refused, which the caller turns into an Unknown reason.
    """
    wheel_url = str(item["url"])
    _check_download_url(wheel_url)
    expected = _core_metadata_sha256(item)
    if expected:
        meta_url = wheel_url + ".metadata"
        body = await _download_capped(
            http_client, meta_url, MAX_METADATA_FILE_BYTES, "METADATA file", raise_for_status=False
        )
        if body is not None and hashlib.sha256(body).hexdigest() == expected.lower():
            try:
                return body.decode("utf-8"), meta_url
            except UnicodeDecodeError:
                pass
    wheel_bytes = await _download_capped(
        http_client, wheel_url, MAX_WHEEL_BYTES, "wheel download", raise_for_status=True, gated=True
    )
    if wheel_bytes is None:
        return None, wheel_url
    return _extract_metadata_from_wheel(wheel_bytes, package_name, version), wheel_url


async def _stage2_wheel_metadata(
    package_name: str,
    version: str,
    release_data: dict,
    cache: Cache,
    http_client: httpx.AsyncClient,
) -> Optional[MetadataResult]:
    """
    Stage 2: Recover dependencies from wheel .dist-info/METADATA (R2.2).

    Runs when Stage 1 found an empty or missing requires_dist. It reuses the release
    JSON Stage 1 already fetched (or read from the cache), so no second PyPI request is
    made. The parsed Requires-Dist lines are cached, so a warm cache makes no request.

    Returns:
        MetadataResult (a wheel with no Requires-Dist means 0 dependencies, not
        Unknown), an Unknown result for an unreadable wheel or a network failure, or
        None when the release has no wheel (Stage 3: Unknown).
    """
    url = f"{PYPI_API_BASE}/{package_name}/{version}/json"
    cache_key = _wheel_metadata_cache_key(package_name, version)
    try:
        entry = cache.get_pypi_entry(cache_key)
        cached, fetched_at = entry if entry is not None else (None, None)
        if (
            isinstance(cached, dict)
            and isinstance(cached.get("requires_dist"), list)
            and isinstance(cached.get("url"), str)
        ):
            requires_dist_lines = [r for r in cached["requires_dist"] if isinstance(r, str)]
            evidence_url = cached["url"]
        else:
            urls = release_data.get("urls") or []
            if not isinstance(urls, list):
                return None
            item = _pick_wheel(urls)
            if item is None:
                # No wheel (empty urls, or sdist-only): METADATA is not readable
                # without building the package, so it stays Unknown (R2.3).
                return None

            try:
                metadata_text, evidence_url = await _read_wheel_metadata(
                    item, package_name, version, http_client
                )
            except _Refused as refused:
                # R11.4: never cached, so a later fix on PyPI's side is picked up.
                # Evidence is the PyPI JSON that listed the file, not the refused URL.
                return _unknown(package_name, version, url, str(refused))
            if metadata_text is None:
                # A wheel was listed but unreadable / has no METADATA: Unknown, never healthy
                return _unknown(package_name, version, evidence_url, "wheel METADATA unreadable")

            requires_dist_lines = _parse_metadata_requires_dist(metadata_text)
            fetched_at = cache.set_pypi_json(cache_key, {"requires_dist": requires_dist_lines, "url": evidence_url})

        # Even if requires_dist_lines is empty, that means 0 dependencies (not Unknown).
        edges = _parse_requires_dist(
            requires_dist_lines,
            package_name,
            EvidenceSource.WHEEL_METADATA,
            evidence_url,
            fetched_at,
        )
        return MetadataResult(
            package_name=package_name,
            version=version,
            dependencies=edges,
            evidence=Evidence(
                source=EvidenceSource.WHEEL_METADATA,
                url=evidence_url,
                fetched_at=fetched_at or datetime.now(timezone.utc),
            ),
            error=None,
        )

    except httpx.TimeoutException:
        # R2.7: timeout during stage 2 fetch
        return _unknown(package_name, version, url, "PyPI timeout")

    except (httpx.RequestError, httpx.HTTPError):
        # R2.7: network error or HTTP error during stage 2 fetch
        return _unknown(package_name, version, url, "PyPI unreachable")

    except Exception:
        # R2.10: malformed data or any other parse failure
        return _unknown(package_name, version, url, "invalid response from PyPI")

def _extract_metadata_from_wheel(
    wheel_bytes: bytes, package_name: str, version: str
) -> Optional[str]:
    """
    Extract the METADATA file from a wheel zip.

    The wheel filename is {name}-{version}[-{build}]-{python}-{abi}-{platform}.whl
    and contains {name}-{version}.dist-info/METADATA.

    Never executes any package code (R2.2).

    Args:
        wheel_bytes: Raw wheel file bytes
        package_name: Canonical package name
        version: Version string

    Returns:
        METADATA file content as string, or None if not found

    Raises:
        _Refused: the METADATA entry is over MAX_METADATA_ENTRY_BYTES (R11.4)
    """

    def read_capped(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> str:
        # R11.4: check the declared size first, then read at most cap + 1 bytes so a
        # lying header (zip bomb) cannot inflate past the cap either.
        too_big = f"Refused METADATA entry over {_mb(MAX_METADATA_ENTRY_BYTES)}"
        if info.file_size > MAX_METADATA_ENTRY_BYTES:
            raise _Refused(too_big)
        with zf.open(info) as handle:
            data = handle.read(MAX_METADATA_ENTRY_BYTES + 1)
        if len(data) > MAX_METADATA_ENTRY_BYTES:
            raise _Refused(too_big)
        return data.decode("utf-8")

    try:
        with zipfile.ZipFile(io.BytesIO(wheel_bytes)) as zf:
            # Find the .dist-info directory
            # Normalize the name for the dist-info folder (replace - with _)
            normalized_name = canonicalize_name(package_name).replace("-", "_")

            # Try to find METADATA in any .dist-info directory
            for info in zf.infolist():
                if ".dist-info/METADATA" in info.filename:
                    return read_capped(zf, info)

            # Also try with the exact normalized name
            metadata_path = f"{normalized_name}-{version}.dist-info/METADATA"
            if metadata_path in zf.namelist():
                return read_capped(zf, zf.getinfo(metadata_path))

            return None

    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, KeyError, OSError, RuntimeError):
        return None


def _parse_metadata_requires_dist(metadata_text: str) -> list[str]:
    """
    Parse Requires-Dist headers from METADATA file.

    Format: RFC 822 email headers. Multiple Requires-Dist lines are allowed.

    Args:
        metadata_text: Content of METADATA file

    Returns:
        List of requires_dist lines
    """
    requires_dist = []

    for line in metadata_text.split("\n"):
        match = REQUIRES_DIST_REGEX.match(line)
        if match:
            requires_dist.append(match.group(1).strip())

    return requires_dist


def _parse_requires_dist(
    requires_dist_lines: list[str],
    source_package: str,
    evidence_source: EvidenceSource,
    evidence_url: str,
    fetched_at: Optional[datetime] = None,
) -> list[DependencyEdge]:
    """
    Parse a list of requires_dist lines into DependencyEdges.

    Each line is a PEP 508 requirement string.
    Format: "name[extras] specifier [; marker]"

    Args:
        requires_dist_lines: List of requires_dist strings
        source_package: The package that declares these requirements
        evidence_source: Source of this metadata (PYPI_JSON or WHEEL_METADATA)
        evidence_url: URL where this metadata came from

    Returns:
        List of DependencyEdge objects
    """
    edges = []

    for line in requires_dist_lines:
        try:
            # Parse the requirement
            parsed = Requirement(line)

            # Canonicalize the target package name
            target_package = canonicalize_name(parsed.name)

            # Extract specifier (e.g., ">=1.0,<2.0")
            specifier = str(parsed.specifier) if parsed.specifier else ""

            # Extract marker (e.g., 'python_version >= "3.6"')
            marker = str(parsed.marker) if parsed.marker else None

            # Create the edge (marker_applies will be set by graph.py during evaluation)
            edge = DependencyEdge(
                source=source_package,
                target=target_package,
                specifier=specifier,
                marker=marker,
                marker_applies=True,  # Placeholder; will be evaluated by graph.py
                evidence=Evidence(
                    source=evidence_source,
                    url=evidence_url,
                    fetched_at=fetched_at or datetime.now(timezone.utc),
                ),
            )

            edges.append(edge)

        except InvalidRequirement:
            # Malformed requirement line; skip it
            continue

    return edges
