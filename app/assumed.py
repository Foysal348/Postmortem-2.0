"""
Assumed-latest version selection (R10.1). Pure: no I/O.

When a root is Unpinned, or a transitive dependency is not pinned in the manifest,
PostMortem may choose an Assumed version for it: the newest release that
- has a wheel pip could pick for CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17) (`ReleaseInfo.target_wheel`),
- is not yanked,
- satisfies every declared specifier known for the package, and
- is not a pre-release, unless a specifier names a pre-release.

Release data comes from the PyPI Simple API (PEP 691) through
`app.surgery.versions.fetch_versions`; see `.kiro/steering/apis.md`.

An Assumed version is a guess about today's PyPI. It is not pip's resolution: pip's
real choice depends on the whole set of constraints and may differ.

Specifier rules:
- The specifiers are intersected into one `SpecifierSet` (`&`) and each candidate is
  tested with `SpecifierSet.contains(v)` using packaging's default pre-release rule
  (`prereleases=None`). So pre-releases are excluded unless at least one specifier
  names a pre-release (for example `>=2.0b1`); with no specifiers at all they are
  excluded. Final releases are therefore contained by every individual specifier.
- Invalid specifier strings are skipped, not raised: one parent's broken metadata
  must not hide the package. A skipped string never appears in `AssumedChoice.specifier`.
- If no release satisfies all specifiers, the newest eligible release satisfying the
  first valid specifier (the one that introduced the package) is returned with
  `satisfied_all=False`, so the disagreement shows as a conflict instead of fog.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence, Union

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

from app.surgery.versions import ReleaseInfo, VersionIndex

MAX_ASSUMED_DEPTH = 3
MAX_ASSUMED_PACKAGES = 60
# Re-choice passes after the expansion (design: "Re-choosing an unpinned root").
MAX_RECHOICE_ROUNDS = 2
VERSION_SOURCE_ASSUMED = "assumed-latest"
VERSION_SOURCE_PINNED = "pinned"

SpecifierLike = Union[SpecifierSet, str]


@dataclass(frozen=True)
class AssumedChoice:
    """The chosen Assumed version and the evidence behind it."""

    version: Version
    specifier: str  # specifiers used, joined with ", "; "" means any version
    satisfied_all: bool  # False: only the first specifier is satisfied (a conflict follows)
    index_url: Optional[str]  # Simple API URL the release list came from
    fetched_at: Optional[datetime]  # when that release list was fetched


def _parse(specifiers: Sequence[SpecifierLike]) -> list[SpecifierSet]:
    out: list[SpecifierSet] = []
    for spec in specifiers:
        if isinstance(spec, SpecifierSet):
            out.append(spec)
            continue
        if not isinstance(spec, str):
            continue
        try:
            out.append(SpecifierSet(spec))
        except InvalidSpecifier:
            continue
    return out


def _combine(sets: Sequence[SpecifierSet]) -> SpecifierSet:
    combined = SpecifierSet()
    for s in sets:
        combined &= s
    return combined


def _text(sets: Sequence[SpecifierSet]) -> str:
    return ", ".join(str(s) for s in sets if str(s))


def _newest(eligible: Sequence[ReleaseInfo], spec: SpecifierSet) -> Optional[Version]:
    for release in eligible:  # newest first
        if spec.contains(release.version):
            return release.version
    return None


def choose_assumed_version(index: VersionIndex, specifiers: Sequence[SpecifierLike]) -> Optional[AssumedChoice]:
    """Newest eligible release allowed by the specifiers (R10.1), or None if nothing qualifies."""
    sets = _parse(specifiers)
    eligible = [r for r in index.newest_first() if r.target_wheel and not r.yanked]
    url = index.url or None

    version = _newest(eligible, _combine(sets))
    if version is not None:
        return AssumedChoice(version=version, specifier=_text(sets), satisfied_all=True,
                             index_url=url, fetched_at=index.fetched_at)
    if len(sets) > 1:
        version = _newest(eligible, sets[0])
        if version is not None:
            return AssumedChoice(version=version, specifier=_text(sets[:1]), satisfied_all=False,
                                 index_url=url, fetched_at=index.fetched_at)
    return None


def reason_no_choice(name: str, specifiers: Sequence[SpecifierLike]) -> str:
    """Unknown reason shown when `choose_assumed_version` returned None."""
    text = _text(_parse(specifiers)) or "any version"
    return f"No release of {name} with a wheel for CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17) satisfies {text}"
