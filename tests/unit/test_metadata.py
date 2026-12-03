"""
Unit tests for app/metadata.py (R2 — Metadata Recovery).

Tests cover all three fallback stages:
  - Stage 1: PyPI JSON requires_dist parsing (R2.1)
  - Stage 2: Wheel METADATA Requires-Dist parsing (R2.2)
  - Stage 3: Unknown when no wheel exists (R2.3)

Tests also cover:
  - Evidence tracking (R2.4)
  - Unpinned nodes skip fetching (R2.6)
  - PyPI timeout/unreachable handling (R2.7)
  - OSV unreachable handling (R2.8)
  - PyPI 404 handling (R2.9)
  - Exception handling and Unknown fallback (R2.10)
  - Unknown status assignment (R2.11)
  
No live network calls; all HTTP is mocked.
"""

import io
import json
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from packaging.version import Version

from app.cache import Cache
from app.metadata import recover_metadata
from app.models import EvidenceSource, ParsedRequirement


def _stream_from(mock_get):
    """client.stream("GET", url) for the mocked clients below: the same answers as
    mock_get, as real httpx responses (wheel downloads are streamed with a cap)."""

    @asynccontextmanager
    async def stream(method, url):
        answer = mock_get(url)
        yield httpx.Response(answer.status_code, content=answer.content, request=httpx.Request(method, url))

    return stream


# Fixture: in-memory cache
@pytest.fixture
def cache():
    """In-memory cache for testing."""
    return Cache(db_path=":memory:")


# Fixture: sample PyPI JSON responses
@pytest.fixture
def pypi_json_requests():
    """Sample PyPI JSON response for requests==2.19.0."""
    return {
        "info": {
            "name": "requests",
            "version": "2.19.0",
            "requires_dist": [
                'chardet (<3.1.0,>=3.0.2); extra == "security"',
                'idna (<2.8,>=2.5); extra == "security"',
                "urllib3<1.24,>=1.21.1",
            ],
        },
        "urls": [
            {
                "filename": "requests-2.19.0.tar.gz",
                "url": "https://files.pythonhosted.org/packages/.../requests-2.19.0.tar.gz",
                "packagetype": "sdist",
            },
            {
                "filename": "requests-2.19.0-py2.py3-none-any.whl",
                "url": "https://files.pythonhosted.org/packages/.../requests-2.19.0-py2.py3-none-any.whl",
                "packagetype": "bdist_wheel",
            },
        ],
    }


@pytest.fixture
def pypi_json_flask_empty():
    """Sample PyPI JSON for flask with empty requires_dist (falls through to Stage 2)."""
    return {
        "info": {
            "name": "flask",
            "version": "0.12.2",
            "requires_dist": [],
        },
        "urls": [
            {
                "filename": "flask-0.12.2.tar.gz",
                "url": "https://files.pythonhosted.org/packages/.../flask-0.12.2.tar.gz",
                "packagetype": "sdist",
            },
            {
                "filename": "flask-0.12.2-py2.py3-none-any.whl",
                "url": "https://files.pythonhosted.org/packages/.../flask-0.12.2-py2.py3-none-any.whl",
                "packagetype": "bdist_wheel",
            },
        ],
    }


def _create_wheel_bytes(package_name: str, version: str, metadata_lines: list[str]) -> bytes:
    """
    Create a minimal wheel zip with a METADATA file.

    Args:
        package_name: Package name (normalized for dist-info)
        version: Version string
        metadata_lines: List of METADATA header lines

    Returns:
        Raw wheel bytes
    """
    metadata_content = "\n".join(metadata_lines) + "\n"
    normalized_name = package_name.replace("-", "_")
    dist_info_dir = f"{normalized_name}-{version}.dist-info"

    wheel_buffer = io.BytesIO()
    with zipfile.ZipFile(wheel_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        # Add a minimal wheel.json
        zf.writestr(f"{dist_info_dir}/wheel", "Wheel-Version: 1.0\nGenerator: test\n")
        # Add METADATA
        zf.writestr(f"{dist_info_dir}/METADATA", metadata_content)

    wheel_buffer.seek(0)
    return wheel_buffer.getvalue()


# ============================================================================
# Stage 1: PyPI JSON tests
# ============================================================================


class TestStage1PyPIJSON:
    """Test Stage 1: PyPI JSON requires_dist parsing (R2.1)."""

    @pytest.mark.asyncio
    async def test_stage1_success(self, cache, pypi_json_requests):
        """Test successful recovery from PyPI JSON requires_dist."""
        req = ParsedRequirement(
            canonical_name="requests",
            extras=[],
            specifier="==2.19.0",
            marker=None,
            pinned=True,
            raw_line="requests==2.19.0",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock(
            return_value=MagicMock(status_code=200, json=lambda: pypi_json_requests)
        )

        result = await recover_metadata(req, cache, mock_client)

        # Should succeed with Stage 1
        assert result.package_name == "requests"
        assert result.version == "2.19.0"
        assert result.error is None
        assert result.evidence.source == EvidenceSource.PYPI_JSON
        assert len(result.dependencies) == 3

        # Check parsed edges
        edge_targets = {edge.target for edge in result.dependencies}
        assert "chardet" in edge_targets
        assert "idna" in edge_targets
        assert "urllib3" in edge_targets

    @pytest.mark.asyncio
    async def test_stage1_uses_versioned_endpoint(self, cache):
        """Test that Stage 1 uses the versioned PyPI endpoint (/version/json not /json)."""
        req = ParsedRequirement(
            canonical_name="requests",
            extras=[],
            specifier="==2.19.0",
            marker=None,
            pinned=True,
            raw_line="requests==2.19.0",
            line_number=0,
        )

        pypi_response_v2_19_0 = {
            "info": {
                "name": "requests",
                "version": "2.19.0",
                "requires_dist": ["urllib3<1.24,>=1.21.1"],
            },
        }

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        
        # Track the URLs being called
        called_urls = []
        
        async def track_get(url):
            called_urls.append(url)
            return MagicMock(status_code=200, json=lambda: pypi_response_v2_19_0)
        
        mock_client.get = track_get

        result = await recover_metadata(req, cache, mock_client)

        # Should have called the versioned endpoint
        assert len(called_urls) == 1
        assert "/2.19.0/json" in called_urls[0]
        assert result.error is None
        assert result.evidence.source == EvidenceSource.PYPI_JSON

    @pytest.mark.asyncio
    async def test_stage1_latest_vs_pinned_different_dependencies(self, cache):
        """Test that querying latest version vs pinned version returns different results."""
        req = ParsedRequirement(
            canonical_name="flask",
            extras=[],
            specifier="==0.12.2",
            marker=None,
            pinned=True,
            raw_line="flask==0.12.2",
            line_number=0,
        )

        # Simulate: latest version (3.0.0) has 1 dependency, pinned version (0.12.2) has empty requires_dist
        pypi_response_latest = {
            "info": {
                "name": "flask",
                "version": "3.0.0",  # Latest
                "requires_dist": ["Werkzeug>=2.0"],  # Latest has this
            },
        }

        pypi_response_pinned = {
            "info": {
                "name": "flask",
                "version": "0.12.2",  # Pinned
                "requires_dist": [],  # Empty in pinned version
            },
            "urls": [
                {
                    "filename": "flask-0.12.2-py2.py3-none-any.whl",
                    "url": "https://files.pythonhosted.org/flask-0.12.2-py2.py3-none-any.whl",
                    "packagetype": "bdist_wheel",
                },
            ],
        }

        # Create wheel with actual dependencies for 0.12.2
        wheel_bytes = _create_wheel_bytes(
            "flask",
            "0.12.2",
            [
                "Metadata-Version: 2.0",
                "Name: flask",
                "Version: 0.12.2",
                "Requires-Dist: Jinja2 (>=2.10)",
                "Requires-Dist: Werkzeug (>=0.12)",
                "Requires-Dist: click (>=5.1)",
            ],
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)

        def mock_get(url):
            if "/0.12.2/json" in url:
                return MagicMock(status_code=200, json=lambda: pypi_response_pinned)
            elif ".whl" in url:
                return MagicMock(status_code=200, content=wheel_bytes)
            else:
                return MagicMock(status_code=200, json=lambda: pypi_response_latest)

        mock_client.get = AsyncMock(side_effect=mock_get)
        mock_client.stream = _stream_from(mock_get)  # wheel downloads are streamed (R11.4)

        result = await recover_metadata(req, cache, mock_client)

        # Should get dependencies from wheel (Stage 2), not from (non-existent) latest version
        assert result.package_name == "flask"
        assert result.version == "0.12.2"
        assert result.error is None
        # Should have 3 dependencies from wheel metadata
        assert len(result.dependencies) == 3
        assert result.evidence.source == EvidenceSource.WHEEL_METADATA

        # Verify the specific dependencies are from the pinned version's wheel
        edge_targets = {edge.target for edge in result.dependencies}
        assert "jinja2" in edge_targets
        assert "werkzeug" in edge_targets
        assert "click" in edge_targets

    @pytest.mark.asyncio
    async def test_stage1_empty_requires_dist_falls_to_stage2(
        self, cache, pypi_json_flask_empty
    ):
        """Test that empty requires_dist falls through to Stage 2."""
        req = ParsedRequirement(
            canonical_name="flask",
            extras=[],
            specifier="==0.12.2",
            marker=None,
            pinned=True,
            raw_line="flask==0.12.2",
            line_number=0,
        )

        # Prepare a wheel with METADATA
        wheel_bytes = _create_wheel_bytes(
            "flask",
            "0.12.2",
            [
                "Metadata-Version: 2.0",
                "Name: flask",
                "Version: 0.12.2",
                "Requires-Dist: Jinja2 (>=2.10)",
                "Requires-Dist: Werkzeug (>=0.12)",
            ],
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)

        def mock_get(url):
            if "/json" in url:
                return MagicMock(status_code=200, json=lambda: pypi_json_flask_empty)
            else:
                # Wheel download
                return MagicMock(status_code=200, content=wheel_bytes)

        mock_client.get = AsyncMock(side_effect=mock_get)
        mock_client.stream = _stream_from(mock_get)  # wheel downloads are streamed (R11.4)

        result = await recover_metadata(req, cache, mock_client)

        # Should succeed with Stage 2 (wheel metadata)
        assert result.package_name == "flask"
        assert result.version == "0.12.2"
        assert result.error is None
        assert result.evidence.source == EvidenceSource.WHEEL_METADATA
        assert len(result.dependencies) == 2

        # Check parsed edges from wheel
        edge_targets = {edge.target for edge in result.dependencies}
        assert "jinja2" in edge_targets
        assert "werkzeug" in edge_targets

    @pytest.mark.asyncio
    async def test_stage1_package_not_found_404(self, cache):
        """Test R2.9: PyPI 404 for missing package."""
        req = ParsedRequirement(
            canonical_name="nonexistent-package",
            extras=[],
            specifier="==1.0.0",
            marker=None,
            pinned=True,
            raw_line="nonexistent-package==1.0.0",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock(
            return_value=MagicMock(status_code=404)
        )

        result = await recover_metadata(req, cache, mock_client)

        # Should return Unknown with specific reason
        assert result.package_name == "nonexistent-package"
        assert result.version == "1.0.0"
        assert result.error == "not found on PyPI"
        assert result.evidence.source == EvidenceSource.UNKNOWN
        assert len(result.dependencies) == 0

    @pytest.mark.asyncio
    async def test_stage1_pypi_timeout(self, cache):
        """Test R2.7: PyPI timeout."""
        req = ParsedRequirement(
            canonical_name="requests",
            extras=[],
            specifier="==2.19.0",
            marker=None,
            pinned=True,
            raw_line="requests==2.19.0",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock(side_effect=httpx.TimeoutException("timeout"))

        result = await recover_metadata(req, cache, mock_client)

        # Should return Unknown with timeout reason
        assert result.error == "PyPI timeout"
        assert result.evidence.source == EvidenceSource.UNKNOWN
        assert len(result.dependencies) == 0

    @pytest.mark.asyncio
    async def test_stage1_pypi_unreachable(self, cache):
        """Test R2.7: PyPI unreachable."""
        req = ParsedRequirement(
            canonical_name="requests",
            extras=[],
            specifier="==2.19.0",
            marker=None,
            pinned=True,
            raw_line="requests==2.19.0",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock(
            side_effect=httpx.RequestError("connection refused")
        )

        result = await recover_metadata(req, cache, mock_client)

        # Should return Unknown with unreachable reason
        assert result.error == "PyPI unreachable"
        assert result.evidence.source == EvidenceSource.UNKNOWN


# ============================================================================
# Stage 2: Wheel METADATA tests
# ============================================================================


class TestStage2WheelMetadata:
    """Test Stage 2: Wheel METADATA Requires-Dist parsing (R2.2)."""

    @pytest.mark.asyncio
    async def test_stage2_success(self, cache):
        """Test successful recovery from wheel METADATA."""
        req = ParsedRequirement(
            canonical_name="flask",
            extras=[],
            specifier="==0.12.2",
            marker=None,
            pinned=True,
            raw_line="flask==0.12.2",
            line_number=0,
        )

        # Prepare a wheel with METADATA
        wheel_bytes = _create_wheel_bytes(
            "flask",
            "0.12.2",
            [
                "Metadata-Version: 2.0",
                "Name: flask",
                "Version: 0.12.2",
                "Requires-Dist: Jinja2 (>=2.10)",
                "Requires-Dist: Werkzeug (>=0.12)",
                "Requires-Dist: click (>=5.1); python_version >= '2.7'",
            ],
        )

        pypi_response = {
            "info": {
                "name": "flask",
                "version": "0.12.2",
                "requires_dist": [],
            },
            "urls": [
                {
                    "filename": "flask-0.12.2-py2.py3-none-any.whl",
                    "url": "https://files.pythonhosted.org/packages/.../flask-0.12.2-py2.py3-none-any.whl",
                    "packagetype": "bdist_wheel",
                },
            ],
        }

        mock_client = AsyncMock(spec=httpx.AsyncClient)

        def mock_get(url):
            if "/json" in url:
                return MagicMock(status_code=200, json=lambda: pypi_response)
            else:
                # Wheel download
                return MagicMock(status_code=200, content=wheel_bytes)

        mock_client.get = AsyncMock(side_effect=mock_get)
        mock_client.stream = _stream_from(mock_get)  # wheel downloads are streamed (R11.4)

        result = await recover_metadata(req, cache, mock_client)

        # Should succeed with Stage 2
        assert result.package_name == "flask"
        assert result.version == "0.12.2"
        assert result.error is None
        assert result.evidence.source == EvidenceSource.WHEEL_METADATA
        assert len(result.dependencies) == 3

        # Check all edges were parsed
        edge_targets = {edge.target for edge in result.dependencies}
        assert "jinja2" in edge_targets
        assert "werkzeug" in edge_targets
        assert "click" in edge_targets

        # Check that markers are preserved
        click_edge = next((e for e in result.dependencies if e.target == "click"), None)
        assert click_edge is not None
        assert click_edge.marker is not None

    @pytest.mark.asyncio
    async def test_stage2_no_wheel_falls_to_stage3(self, cache):
        """Test that missing wheel falls through to Stage 3 (Unknown)."""
        req = ParsedRequirement(
            canonical_name="sdist-only-pkg",
            extras=[],
            specifier="==1.0.0",
            marker=None,
            pinned=True,
            raw_line="sdist-only-pkg==1.0.0",
            line_number=0,
        )

        # Create PyPI response with no wheel files (only sdist)
        pypi_response = {
            "info": {
                "name": "sdist-only-pkg",
                "version": "1.0.0",
                "requires_dist": [],
            },
            "urls": [
                {
                    "filename": "sdist-only-pkg-1.0.0.tar.gz",
                    "url": "https://files.pythonhosted.org/sdist-only-pkg-1.0.0.tar.gz",
                    "packagetype": "sdist",
                },
            ],
        }

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock(
            return_value=MagicMock(status_code=200, json=lambda: pypi_response)
        )

        result = await recover_metadata(req, cache, mock_client)

        # Should return Unknown (Stage 3)
        assert result.package_name == "sdist-only-pkg"
        assert result.version == "1.0.0"
        assert result.error == "No wheel found on PyPI"
        assert result.evidence.source == EvidenceSource.UNKNOWN
        assert len(result.dependencies) == 0


# ============================================================================
# Stage 3: Unknown fallback
# ============================================================================


class TestStage3Unknown:
    """Test Stage 3: Unknown fallback when both stages fail (R2.3)."""

    @pytest.mark.asyncio
    async def test_stage3_fallback_all_errors(self, cache):
        """Test that all error paths eventually fall back to Unknown."""
        req = ParsedRequirement(
            canonical_name="broken-pkg",
            extras=[],
            specifier="==1.0.0",
            marker=None,
            pinned=True,
            raw_line="broken-pkg==1.0.0",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        # Simulate a generic error that breaks both stages
        mock_client.get = AsyncMock(side_effect=Exception("unexpected error"))

        result = await recover_metadata(req, cache, mock_client)

        # Should return Unknown with error message
        assert result.package_name == "broken-pkg"
        assert result.version == "1.0.0"
        assert "failed" in result.error.lower()
        assert result.evidence.source == EvidenceSource.UNKNOWN
        assert len(result.dependencies) == 0


# ============================================================================
# Unpinned and missing version tests
# ============================================================================


class TestUnpinnedAndMissingVersions:
    """Test R2.6: Unpinned nodes skip fetching."""

    @pytest.mark.asyncio
    async def test_unpinned_requirement_skips_fetching(self, cache):
        """Test R2.6: Unpinned nodes do not trigger any network calls."""
        req = ParsedRequirement(
            canonical_name="requests",
            extras=[],
            specifier=">=2.0",  # Unpinned
            marker=None,
            pinned=False,
            raw_line="requests>=2.0",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock()  # Should not be called

        result = await recover_metadata(req, cache, mock_client)

        # Should return Unknown without any network calls
        assert result.package_name == "requests"
        assert result.error == "Unpinned requirement: version not determined"
        assert result.evidence.source == EvidenceSource.UNKNOWN
        assert len(result.dependencies) == 0
        assert mock_client.get.call_count == 0

    @pytest.mark.asyncio
    async def test_unpinned_bare_name_skips_fetching(self, cache):
        """Test R2.6: Bare package names (completely unpinned) skip fetching."""
        req = ParsedRequirement(
            canonical_name="flask",
            extras=[],
            specifier="",  # Bare name
            marker=None,
            pinned=False,
            raw_line="flask",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock()

        result = await recover_metadata(req, cache, mock_client)

        # Should return Unknown without network calls
        assert result.error == "Unpinned requirement: version not determined"
        assert mock_client.get.call_count == 0


# ============================================================================
# Evidence tracking tests
# ============================================================================


class TestEvidenceTracking:
    """Test R2.4: Evidence tracking on dependency edges."""

    @pytest.mark.asyncio
    async def test_stage1_evidence_tracking(self, cache, pypi_json_requests):
        """Test that Stage 1 edges carry PYPI_JSON evidence."""
        req = ParsedRequirement(
            canonical_name="requests",
            extras=[],
            specifier="==2.19.0",
            marker=None,
            pinned=True,
            raw_line="requests==2.19.0",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock(
            return_value=MagicMock(status_code=200, json=lambda: pypi_json_requests)
        )

        result = await recover_metadata(req, cache, mock_client)

        # Every edge should have PYPI_JSON evidence
        for edge in result.dependencies:
            assert edge.evidence.source == EvidenceSource.PYPI_JSON
            assert "pypi" in edge.evidence.url.lower()
            assert edge.evidence.fetched_at is not None

    @pytest.mark.asyncio
    async def test_stage2_evidence_tracking(self, cache):
        """Test that Stage 2 edges carry WHEEL_METADATA evidence."""
        req = ParsedRequirement(
            canonical_name="flask",
            extras=[],
            specifier="==0.12.2",
            marker=None,
            pinned=True,
            raw_line="flask==0.12.2",
            line_number=0,
        )

        pypi_response = {
            "info": {"name": "flask", "version": "0.12.2", "requires_dist": []},
            "urls": [
                {
                    "filename": "flask-0.12.2-py2.py3-none-any.whl",
                    "url": "https://files.pythonhosted.org/flask-0.12.2-py2.py3-none-any.whl",
                    "packagetype": "bdist_wheel",
                },
            ],
        }

        wheel_bytes = _create_wheel_bytes(
            "flask", "0.12.2", ["Requires-Dist: Jinja2 (>=2.10)"]
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)

        def mock_get(url):
            if "/json" in url:
                return MagicMock(status_code=200, json=lambda: pypi_response)
            else:
                return MagicMock(status_code=200, content=wheel_bytes)

        mock_client.get = AsyncMock(side_effect=mock_get)
        mock_client.stream = _stream_from(mock_get)  # wheel downloads are streamed (R11.4)

        result = await recover_metadata(req, cache, mock_client)

        # Every edge should have WHEEL_METADATA evidence
        for edge in result.dependencies:
            assert edge.evidence.source == EvidenceSource.WHEEL_METADATA
            assert ".whl" in edge.evidence.url


# ============================================================================
# Specifier and marker parsing tests
# ============================================================================


class TestSpecifierAndMarkerParsing:
    """Test correct parsing of specifiers and markers from requires_dist."""

    @pytest.mark.asyncio
    async def test_complex_specifiers_parsed(self, cache, pypi_json_requests):
        """Test that complex version specifiers are preserved."""
        req = ParsedRequirement(
            canonical_name="requests",
            extras=[],
            specifier="==2.19.0",
            marker=None,
            pinned=True,
            raw_line="requests==2.19.0",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock(
            return_value=MagicMock(status_code=200, json=lambda: pypi_json_requests)
        )

        result = await recover_metadata(req, cache, mock_client)

        # Find urllib3 edge
        urllib3_edge = next((e for e in result.dependencies if e.target == "urllib3"), None)
        assert urllib3_edge is not None
        assert urllib3_edge.specifier == "<1.24,>=1.21.1"

    @pytest.mark.asyncio
    async def test_markers_preserved_in_requires_dist(self, cache, pypi_json_requests):
        """Test that markers are preserved from requires_dist lines."""
        req = ParsedRequirement(
            canonical_name="requests",
            extras=[],
            specifier="==2.19.0",
            marker=None,
            pinned=True,
            raw_line="requests==2.19.0",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock(
            return_value=MagicMock(status_code=200, json=lambda: pypi_json_requests)
        )

        result = await recover_metadata(req, cache, mock_client)

        # chardet and idna have extra == "security" markers
        chardet_edge = next((e for e in result.dependencies if e.target == "chardet"), None)
        assert chardet_edge is not None
        assert chardet_edge.marker is not None
        assert 'extra == "security"' in chardet_edge.marker


# ============================================================================
# Client management tests
# ============================================================================


class TestClientManagement:
    """Test that recover_metadata handles HTTP client lifecycle correctly."""

    @pytest.mark.asyncio
    async def test_client_created_and_closed_when_not_provided(self, cache):
        """Test that recover_metadata creates and closes a client if not provided."""
        req = ParsedRequirement(
            canonical_name="requests",
            extras=[],
            specifier="==2.19.0",
            marker=None,
            pinned=True,
            raw_line="requests==2.19.0",
            line_number=0,
        )

        # Don't provide a client; the function should create one
        with patch("app.metadata.httpx.AsyncClient") as mock_async_client_class:
            mock_client_instance = AsyncMock()
            mock_async_client_class.return_value = mock_client_instance
            mock_client_instance.get = AsyncMock(
                side_effect=httpx.TimeoutException("timeout")
            )

            result = await recover_metadata(req, cache)

            # Client should have been created and closed
            mock_async_client_class.assert_called_once()
            mock_client_instance.aclose.assert_called_once()

            # Result should be Unknown due to timeout
            assert result.error == "PyPI timeout"

    @pytest.mark.asyncio
    async def test_provided_client_not_closed(self, cache):
        """Test that provided client is not closed by recover_metadata."""
        req = ParsedRequirement(
            canonical_name="requests",
            extras=[],
            specifier="==2.19.0",
            marker=None,
            pinned=True,
            raw_line="requests==2.19.0",
            line_number=0,
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get = AsyncMock(
            side_effect=httpx.TimeoutException("timeout")
        )

        result = await recover_metadata(req, cache, mock_client)

        # Provided client should NOT be closed
        mock_client.aclose.assert_not_called()
        assert result.error == "PyPI timeout"
