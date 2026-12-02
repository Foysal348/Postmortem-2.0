"""
Property-based tests for app/assumed.py Assumed version selection (R10.1).

Feature: postmortem, Property 16: An Assumed version satisfies its specifiers and is the newest eligible.
An Assumed version satisfies every specifier it was chosen for, has a target wheel,
is not yanked, and no newer eligible release exists. "Eligible" means
`target_wheel` is True and `yanked` is False. The valid specifiers are combined
with `&` and tested with `SpecifierSet.contains` (default pre-release rule). If no
eligible release satisfies the combined set, the newest eligible release allowed
by the first valid specifier is chosen with `satisfied_all=False`.

**Validates: Requirements 10.1**
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from hypothesis import given, settings, strategies as st
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

from app.assumed import AssumedChoice, choose_assumed_version
from app.surgery.versions import ReleaseInfo, VersionIndex

_SETTINGS = settings(max_examples=300, deadline=None)
_OPS = ["==", "!=", ">=", "<=", ">", "<", "~="]
_INVALID = ["not-a-spec", ">=", "=>1.0", "~=1", "==1.0.*.*"]
_FETCHED = datetime(2026, 12, 1, tzinfo=timezone.utc)

_release = st.lists(st.integers(min_value=0, max_value=3), min_size=1, max_size=3)
_pre_suffix = st.one_of(
    st.builds(lambda tag, n: f"{tag}{n}", st.sampled_from(["a", "b", "rc"]), st.integers(0, 3)),
    st.builds(lambda n: f".dev{n}", st.integers(0, 3)),
)
_final_suffix = st.one_of(st.just(""), st.builds(lambda n: f".post{n}", st.integers(0, 2)))


def _version_text(parts: list[int], suffix: str) -> str:
    return ".".join(str(p) for p in parts) + suffix


_any_version = st.builds(_version_text, _release, st.one_of(_final_suffix, _pre_suffix))
_final_version = st.builds(_version_text, _release, _final_suffix)


@st.composite
def _index(draw) -> VersionIndex:
    texts = draw(st.lists(_any_version, min_size=0, max_size=10))
    releases: dict[Version, ReleaseInfo] = {}
    for text in texts:
        v = Version(text)
        releases[v] = ReleaseInfo(
            version=v,
            target_wheel=draw(st.booleans()),
            has_wheel=True,
            has_sdist=draw(st.booleans()),
            yanked=draw(st.booleans()),
        )
    return VersionIndex(package="corpse", releases=releases,
                        url="https://pypi.org/simple/corpse/", fetched_at=_FETCHED)


@st.composite
def _spec(draw, versions: list[str], finals_only: bool) -> str:
    """One specifier string near the index versions; sometimes invalid or a wildcard.

    With finals_only, the specifier names no pre-release (and is always valid).
    """
    kind = draw(st.integers(min_value=0, max_value=9))
    if kind == 0 and not finals_only:
        return draw(st.sampled_from(_INVALID))
    if finals_only:
        versions = [v for v in versions if not Version(v).is_prerelease]
    fresh = _final_version if finals_only else _any_version
    text = draw(st.one_of(st.sampled_from(versions), fresh) if versions else fresh)
    if kind == 1:
        base = ".".join(str(p) for p in Version(text).release)
        return f"{draw(st.sampled_from(['==', '!=']))}{base}.*"
    return f"{draw(st.sampled_from(_OPS))}{text}"


@st.composite
def _case(draw, finals_only: bool = False):
    index = draw(_index())
    versions = [str(v) for v in index.releases]
    specs = draw(st.lists(_spec(versions, finals_only), min_size=0, max_size=3))
    return index, specs


def _valid_sets(specs: list[str]) -> list[SpecifierSet]:
    out = []
    for s in specs:
        try:
            out.append(SpecifierSet(s))
        except InvalidSpecifier:
            continue
    return out


def _combined(sets: list[SpecifierSet]) -> SpecifierSet:
    combined = SpecifierSet()
    for s in sets:
        combined &= s
    return combined


def _eligible(index: VersionIndex) -> list[ReleaseInfo]:
    return [r for r in index.releases.values() if r.target_wheel and not r.yanked]


def _chosen_set(choice: AssumedChoice, sets: list[SpecifierSet]) -> SpecifierSet:
    return _combined(sets) if choice.satisfied_all else sets[0]


@given(_case())
@_SETTINGS
def test_p16_choice_is_eligible_and_satisfies_its_specifiers(case):
    """Feature: postmortem, Property 16: soundness of the Assumed choice.

    **Validates: Requirements 10.1**
    """
    index, specs = case
    choice: Optional[AssumedChoice] = choose_assumed_version(index, specs)
    if choice is None:
        return
    sets = _valid_sets(specs)
    release = index.releases.get(choice.version)
    assert release is not None
    assert release.target_wheel is True
    assert release.yanked is False
    assert choice.index_url == index.url
    assert choice.fetched_at == index.fetched_at
    combined = _combined(sets)
    if choice.satisfied_all:
        assert combined.contains(choice.version)
        for s in sets:  # every individual specifier holds for the combined choice
            assert s.contains(choice.version, prereleases=True)
    else:
        assert sets, "fallback needs a first valid specifier"
        assert sets[0].contains(choice.version)
        assert choice.specifier == str(sets[0])
        assert not any(combined.contains(r.version) for r in _eligible(index))


@given(_case())
@_SETTINGS
def test_p16_no_newer_eligible_release_satisfies_the_chosen_set(case):
    """Feature: postmortem, Property 16: the Assumed choice is the newest eligible release.

    **Validates: Requirements 10.1**
    """
    index, specs = case
    choice = choose_assumed_version(index, specs)
    if choice is None:
        return
    chosen = _chosen_set(choice, _valid_sets(specs))
    newer = [r.version for r in _eligible(index) if r.version > choice.version and chosen.contains(r.version)]
    assert newer == []


@given(_case())
@_SETTINGS
def test_p16_none_only_when_nothing_qualifies(case):
    """Feature: postmortem, Property 16: None is returned only when no eligible release qualifies.

    **Validates: Requirements 10.1**
    """
    index, specs = case
    choice = choose_assumed_version(index, specs)
    sets = _valid_sets(specs)
    eligible = _eligible(index)
    combined = _combined(sets)
    expected_some = any(combined.contains(r.version) for r in eligible) or (
        bool(sets) and any(sets[0].contains(r.version) for r in eligible)
    )
    if not sets:
        assert expected_some == any(not r.version.is_prerelease for r in eligible)
    assert (choice is not None) == expected_some


@given(_case(finals_only=True))
@_SETTINGS
def test_p16_no_prerelease_unless_a_specifier_names_one(case):
    """Feature: postmortem, Property 16: specifiers naming no pre-release never yield a pre-release.

    **Validates: Requirements 10.1**
    """
    index, specs = case
    assert not any(Version(s.lstrip("=!<>~").rstrip(".*")).is_prerelease for s in specs)
    choice = choose_assumed_version(index, specs)
    if choice is not None:
        assert not choice.version.is_prerelease
