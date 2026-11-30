"""
Metadata recovery: PyPI JSON → wheel METADATA → Unknown fallback chain.

Implements R2 (Metadata Recovery) with exhaustive error handling and evidence tracking.

The recovery flow for a pinned package@version:
1. Stage 1: Fetch PyPI release JSON, parse requires_dist (R2.1)
2. Stage 2: If empty/missing, download wheel and read .dist-info/METADATA (R2.2)
3. Stage 3: If no wheel exists, mark as Unknown (R2.3)

All failures are caught and converted to Unknown results (R2.10).
Every edge carries evidence of its source (R2.4).
Unpinned nodes skip all fetching (R2.6).
"""

import io
import json
import re
import zipfile
from datetime import datetime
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
                fetched_at=datetime.now(),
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
        result = await _stage1_pypi_json(
            req.canonical_name, version_str, cache, http_client
        )
        if result is not None:
            return result

        # Stage 2: Try wheel METADATA (R2.2)
        result = await _stage2_wheel_metadata(
            req.canonical_name, version_str, cache, http_client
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
                fetched_at=datetime.now(),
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
                fetched_at=datetime.now(),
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
) -> Optional[MetadataResult]:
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
        MetadataResult if requires_dist is present and non-empty, else None (falls to Stage 2)
    """
    url = f"{PYPI_API_BASE}/{package_name}/{version}/json"
    try:
        # Try cache first (keyed by package + version)
        cache_key = f"{package_name}@{version}"
        cached_response = cache.get_pypi_json(cache_key)

        if cached_response is None:
            # Fetch from PyPI using versioned endpoint
            response = await http_client.get(url)

            if response.status_code == 404:
                # R2.9: Package or version not found on PyPI
                cache.set_pypi_json(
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
                        fetched_at=datetime.now(),
                    ),
                    error="not found on PyPI",
                )

            response.raise_for_status()
            cached_response = response.json()

            if not isinstance(cached_response, dict):
                return _unknown(package_name, version, url, "invalid response from PyPI")

            # Cache the response
            cache.set_pypi_json(cache_key, cached_response)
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
                        fetched_at=datetime.now(),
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
            )

            return MetadataResult(
                package_name=package_name,
                version=version,
                dependencies=edges,
                evidence=Evidence(
                    source=EvidenceSource.PYPI_JSON,
                    url=url,
                    fetched_at=datetime.now(),
                ),
                error=None,
            )

        # requires_dist is empty or missing; fall through to Stage 2
        # This is intentional: some packages have empty requires_dist in PyPI JSON
        # but have dependencies listed in wheel METADATA (e.g., flask 0.12.2)
        return None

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
            fetched_at=datetime.now(),
        ),
        error=reason,
    )


async def _stage2_wheel_metadata(
    package_name: str,
    version: str,
    cache: Cache,
    http_client: httpx.AsyncClient,
) -> Optional[MetadataResult]:
    """
    Stage 2: Recover dependencies from wheel .dist-info/METADATA.

    Implements R2.2: find bdist_wheel, download, extract METADATA, parse Requires-Dist.

    This stage is triggered when:
    - Stage 1 returned None (empty requires_dist in PyPI JSON), or
    - Stage 1 returned Unknown (network error, 404, etc.)

    Args:
        package_name: Canonical package name
        version: Version string
        cache: Cache instance
        http_client: HTTP client

    Returns:
        MetadataResult with dependencies from wheel METADATA, or None if wheel not found
    """
    try:
        # Fetch PyPI release JSON to find wheel URLs
        url = f"{PYPI_API_BASE}/{package_name}/{version}/json"
        response = await http_client.get(url)

        if response.status_code == 404:
            # Version not found
            return None

        response.raise_for_status()
        release_data = response.json()
        if not isinstance(release_data, dict):
            return _unknown(package_name, version, url, "invalid response from PyPI")

        # Find .whl files in the urls list (prefer bdist_wheel over sdist)
        urls = release_data.get("urls") or []
        if not isinstance(urls, list):
            return None
        urls = [u for u in urls if isinstance(u, dict)]
        
        if not urls:
            # No files found
            return None
        
        # First, try to find a wheel (bdist_wheel)
        wheel_file = None
        for item in urls:
            if item.get("packagetype") == "bdist_wheel":
                wheel_file = item
                break
        
        # If no wheel found, try first sdist as fallback
        if not wheel_file:
            for item in urls:
                if item.get("packagetype") == "sdist":
                    wheel_file = item
                    break
        
        if not wheel_file:
            # No wheel or sdist found
            return None

        # Extract URL and filename
        wheel_url = wheel_file.get("url")
        wheel_filename = wheel_file.get("filename")

        if not wheel_url or not wheel_filename:
            return None

        if not str(wheel_filename).endswith(".whl"):
            # sdist-only: METADATA is not readable without building; stay Unknown (R2.3)
            return None

        # Download wheel
        wheel_response = await http_client.get(wheel_url)
        wheel_response.raise_for_status()

        # Extract METADATA from wheel
        wheel_bytes = wheel_response.content
        metadata_text = _extract_metadata_from_wheel(
            wheel_bytes, package_name, version
        )

        if metadata_text is None:
            # A wheel was listed but unreadable / has no METADATA: Unknown, never healthy
            return _unknown(
                package_name, version, wheel_url, "wheel METADATA unreadable"
            )

        # Parse Requires-Dist headers
        requires_dist_lines = _parse_metadata_requires_dist(metadata_text)

        # Stage 2 success: even if requires_dist_lines is empty, that means 0 dependencies
        # (not Unknown). Only return None if we can't parse the wheel at all.
        edges = _parse_requires_dist(
            requires_dist_lines,
            package_name,
            EvidenceSource.WHEEL_METADATA,
            wheel_url,
        )

        return MetadataResult(
            package_name=package_name,
            version=version,
            dependencies=edges,
            evidence=Evidence(
                source=EvidenceSource.WHEEL_METADATA,
                url=wheel_url,
                fetched_at=datetime.now(),
            ),
            error=None,
        )

    except httpx.TimeoutException:
        # R2.7: timeout during stage 2 fetch
        return _unknown(package_name, version, url, "PyPI timeout")

    except (httpx.RequestError, httpx.HTTPError):
        # R2.7: network error or HTTP 5xx during stage 2 fetch
        return _unknown(package_name, version, url, "PyPI unreachable")

    except Exception:
        # R2.10: malformed JSON or any other parse failure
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
                    fetched_at=datetime.now(),
                ),
            )

            edges.append(edge)

        except InvalidRequirement:
            # Malformed requirement line; skip it
            continue

    return edges
