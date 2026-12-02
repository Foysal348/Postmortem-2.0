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

All failures are caught and converted to Unknown results (R2.10).
Every edge carries evidence of its source (R2.4).
Unpinned nodes skip all fetching (R2.6).
"""

import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from typing import Optional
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


class _FallThrough:
    """Stage 1 found no requires_dist: carries the release JSON on to Stage 2."""

    def __init__(self, release_data: dict):
        self.release_data = release_data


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
            return result

        # Stage 3: Unknown (R2.3)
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
            # Fetch from PyPI using versioned endpoint
            response = await http_client.get(url)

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
            )

        # requires_dist is empty or missing; fall through to Stage 2
        # This is intentional: some packages have empty requires_dist in PyPI JSON
        # but have dependencies listed in wheel METADATA (e.g., flask 0.12.2)
        return _FallThrough(cached_response)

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
    """
    wheel_url = str(item["url"])
    expected = _core_metadata_sha256(item)
    if expected:
        meta_url = wheel_url + ".metadata"
        response = await http_client.get(meta_url)
        if response.status_code == 200:
            body = response.content
            if hashlib.sha256(body).hexdigest() == expected.lower():
                try:
                    return body.decode("utf-8"), meta_url
                except UnicodeDecodeError:
                    pass
    wheel_response = await http_client.get(wheel_url)
    wheel_response.raise_for_status()
    return _extract_metadata_from_wheel(wheel_response.content, package_name, version), wheel_url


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

            metadata_text, evidence_url = await _read_wheel_metadata(
                item, package_name, version, http_client
            )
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
    """
    try:
        with zipfile.ZipFile(io.BytesIO(wheel_bytes)) as zf:
            # Find the .dist-info directory
            # Normalize the name for the dist-info folder (replace - with _)
            normalized_name = canonicalize_name(package_name).replace("-", "_")

            # Try to find METADATA in any .dist-info directory
            for name in zf.namelist():
                if ".dist-info/METADATA" in name:
                    return zf.read(name).decode("utf-8")

            # Also try with the exact normalized name
            metadata_path = f"{normalized_name}-{version}.dist-info/METADATA"
            if metadata_path in zf.namelist():
                return zf.read(metadata_path).decode("utf-8")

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
