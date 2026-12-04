"""
Release versions of a package and whether each has a wheel for the target.

Source: PyPI's Simple API in JSON (PEP 691), GET https://pypi.org/simple/{name}/
with Accept: application/vnd.pypi.simple.v1+json. Its `files` list carries each
file's filename, `requires-python` and `yanked`.

"Wheel for the target" means a wheel pip could pick for CPython 3.12 on
manylinux2014_x86_64 with --only-binary=:all:. A wheel qualifies when:
- one of its filename tags matches (cp312 / abi3 / none ABIs, manylinux2014 and older
  x86_64 platform aliases, or "any"), and
- its Requires-Python allows 3.12.
This is read from filenames, not from running pip, so the resolver keeps the last
word (Operate).

Only a compact summary is cached, under "versions:{name}" in the PyPI table, together
with the real fetch time.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from typing import Optional

import httpx
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.tags import compatible_tags, cpython_tags
from packaging.utils import InvalidSdistFilename, InvalidWheelFilename, canonicalize_name, parse_sdist_filename, parse_wheel_filename
from packaging.version import InvalidVersion, Version

from app.cache import Cache
from app.metadata import is_server_error, retry_once

SIMPLE_URL = "https://pypi.org/simple/{name}/"
SIMPLE_ACCEPT = "application/vnd.pypi.simple.v1+json"
CACHE_TTL_SECONDS = 6 * 3600
MAX_VERSIONS_SHOWN = 300
TARGET_LABEL = "a wheel pip may pick for CPython 3.12, manylinux2014_x86_64 (from file names and Requires-Python)"

_PLATFORMS = ["manylinux2014_x86_64", "manylinux2010_x86_64", "manylinux1_x86_64"] + [
    f"manylinux_2_{minor}_x86_64" for minor in range(17, 4, -1)
]
TARGET_TAGS = frozenset(cpython_tags(python_version=(3, 12), abis=["cp312", "abi3", "none"], platforms=_PLATFORMS)) | frozenset(
    compatible_tags(python_version=(3, 12), interpreter="cp312", platforms=_PLATFORMS)
)


class VersionsUnavailable(Exception):
    """PyPI could not list the versions (not found, unreachable, bad response)."""


@dataclass
class ReleaseInfo:
    version: Version
    target_wheel: bool = False
    has_wheel: bool = False
    has_sdist: bool = False
    yanked: bool = True  # stays True only if every file of the release is yanked

    def as_json(self) -> dict:
        return {
            "version": str(self.version),
            "target_wheel": self.target_wheel,
            "has_wheel": self.has_wheel,
            "sdist_only": self.has_sdist and not self.has_wheel,
            "yanked": self.yanked,
            "prerelease": self.version.is_prerelease,
        }


@dataclass
class VersionIndex:
    package: str
    releases: dict[Version, ReleaseInfo] = field(default_factory=dict)
    url: str = ""
    fetched_at: Optional[datetime] = None

    def newest_first(self) -> list[ReleaseInfo]:
        return sorted(self.releases.values(), key=lambda r: r.version, reverse=True)

    def info(self, version: Version) -> Optional[ReleaseInfo]:
        return self.releases.get(version)

    def as_json(self) -> dict:
        return {
            "package": self.package,
            "versions": [r.as_json() for r in self.newest_first()[:MAX_VERSIONS_SHOWN]],
            "url": self.url,
            "fetched_at": self.fetched_at.isoformat() if self.fetched_at else None,
            "target_wheel_means": TARGET_LABEL,
        }


def _requires_python_ok(spec: object) -> bool:
    if not isinstance(spec, str) or not spec.strip():
        return True
    return _requires_python_text_ok(spec)


# Pure and called once per wheel file with few distinct strings: parsing a
# SpecifierSet each time dominated summarize() on large projects (boto3, sqlalchemy).
@lru_cache(maxsize=1024)
def _requires_python_text_ok(spec: str) -> bool:
    try:
        return SpecifierSet(spec).contains("3.12", prereleases=True)
    except InvalidSpecifier:
        return True  # unparseable metadata: let the resolver decide


def summarize(files: list) -> dict[Version, ReleaseInfo]:
    """Fold the Simple API file list into one ReleaseInfo per version (pure)."""
    out: dict[Version, ReleaseInfo] = {}
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("filename"), str):
            continue
        filename = item["filename"]
        try:
            if filename.endswith(".whl"):
                _, version, _, tags = parse_wheel_filename(filename)
                kind = "wheel"
            elif filename.endswith((".tar.gz", ".zip")):
                _, version = parse_sdist_filename(filename)
                kind = "sdist"
            else:
                continue
        except (InvalidWheelFilename, InvalidSdistFilename, InvalidVersion):
            continue
        info = out.setdefault(version, ReleaseInfo(version=version))
        yanked = item.get("yanked") not in (None, False)
        info.yanked = info.yanked and yanked
        if kind == "wheel":
            info.has_wheel = True
            if not yanked and tags & TARGET_TAGS and _requires_python_ok(item.get("requires-python")):
                info.target_wheel = True
        else:
            info.has_sdist = True
    return out


def pinned_target_wheel(urls: object) -> Optional[bool]:
    """
    Whether a pinned release has a wheel for the target (R2.13), from the `urls[]`
    file list of the versioned PyPI JSON (/pypi/{name}/{version}/json). Pure.

    The same filename tag and Requires-Python rules as summarize() (one code path).
    The JSON names the field `requires_python`, the Simple API `requires-python`.
    Yanked files count here: pip still installs a yanked file for an exact == pin
    (PEP 592). None when there is no file list to read.
    """
    if not isinstance(urls, list):
        return None
    files = [
        {"filename": u.get("filename"), "requires-python": u.get("requires_python"), "yanked": False}
        for u in urls
        if isinstance(u, dict)
    ]
    return any(r.target_wheel for r in summarize(files).values())


def _parse_simple(response: httpx.Response) -> dict[Version, ReleaseInfo]:
    """Simple API JSON body -> ReleaseInfo per version. Raises VersionsUnavailable."""
    try:
        body = response.json()
    except ValueError as exc:
        raise VersionsUnavailable("invalid response from PyPI") from exc
    if not isinstance(body, dict) or not isinstance(body.get("files"), list):
        raise VersionsUnavailable("invalid response from PyPI")
    return summarize(body["files"])


def _from_cache(name: str, data: dict, url: str, fetched_at: datetime) -> VersionIndex:
    releases = {}
    for row in data.get("versions") or []:
        try:
            v = Version(row["version"])
        except (KeyError, TypeError, InvalidVersion):
            continue
        releases[v] = ReleaseInfo(version=v, target_wheel=bool(row.get("target_wheel")), has_wheel=bool(row.get("has_wheel")),
                                  has_sdist=bool(row.get("has_sdist")), yanked=bool(row.get("yanked")))
    return VersionIndex(package=name, releases=releases, url=url, fetched_at=fetched_at)


async def fetch_versions(package: str, cache: Cache, client: httpx.AsyncClient) -> VersionIndex:
    """Version index for a package (cache first). Raises VersionsUnavailable."""
    name = canonicalize_name(package)
    url = SIMPLE_URL.format(name=name)
    key = f"versions:{name}"
    entry = cache.get_pypi_entry(key)
    if entry is not None and isinstance(entry[0], dict):
        return _from_cache(name, entry[0], url, entry[1])
    try:
        # One retry after a timeout, connection error or HTTP 5xx (R2.14).
        response = await retry_once(lambda: client.get(url, headers={"Accept": SIMPLE_ACCEPT}), is_server_error)
    except httpx.TimeoutException as exc:
        raise VersionsUnavailable("PyPI timeout") from exc
    except httpx.HTTPError as exc:
        raise VersionsUnavailable("PyPI unreachable") from exc
    if response.status_code == 404:
        raise VersionsUnavailable("not found on PyPI")
    if response.status_code != 200:
        raise VersionsUnavailable(f"PyPI answered HTTP {response.status_code}")
    # Large projects list thousands of files (several MB of JSON): parse and fold them
    # in a worker thread so the event loop keeps reading the other responses.
    releases = await asyncio.to_thread(_parse_simple, response)
    compact = {"versions": [{"version": str(r.version), "target_wheel": r.target_wheel, "has_wheel": r.has_wheel,
                             "has_sdist": r.has_sdist, "yanked": r.yanked} for r in releases.values()]}
    fetched_at = cache.set_pypi_json(key, compact, ttl_seconds=CACHE_TTL_SECONDS)
    return VersionIndex(package=name, releases=releases, url=url, fetched_at=fetched_at)