"""Unit tests for assumed-latest version selection (R10.1)."""

from datetime import datetime, timezone

from packaging.specifiers import SpecifierSet
from packaging.version import Version

from app import assumed
from app.assumed import AssumedChoice, choose_assumed_version, reason_no_choice
from app.surgery.versions import ReleaseInfo, VersionIndex

URL = "https://pypi.org/simple/demo/"
FETCHED = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def _index(*releases: tuple[str, bool, bool]) -> VersionIndex:
    """releases: (version, target_wheel, yanked)."""
    rel = {}
    for text, target, yanked in releases:
        v = Version(text)
        rel[v] = ReleaseInfo(version=v, target_wheel=target, has_wheel=target, yanked=yanked)
    return VersionIndex(package="demo", releases=rel, url=URL, fetched_at=FETCHED)


def _ok(*versions: str) -> VersionIndex:
    return _index(*[(v, True, False) for v in versions])


def test_constants():
    assert assumed.MAX_ASSUMED_DEPTH == 3
    assert assumed.MAX_ASSUMED_PACKAGES == 60
    assert assumed.VERSION_SOURCE_ASSUMED == "assumed-latest"
    assert assumed.VERSION_SOURCE_PINNED == "pinned"


def test_newest_eligible_chosen_with_evidence():
    choice = choose_assumed_version(_ok("1.0", "2.1", "2.0"), [])
    assert choice == AssumedChoice(version=Version("2.1"), specifier="", satisfied_all=True,
                                   index_url=URL, fetched_at=FETCHED)


def test_specifier_limits_choice():
    choice = choose_assumed_version(_ok("1.0", "1.5", "2.0"), [">=1.0,<2"])
    assert choice.version == Version("1.5")
    assert choice.specifier == "<2,>=1.0"
    assert choice.satisfied_all


def test_yanked_skipped():
    index = _index(("1.0", True, False), ("2.0", True, True))
    assert choose_assumed_version(index, []).version == Version("1.0")


def test_non_target_wheel_skipped():
    index = _index(("1.0", True, False), ("2.0", False, False))
    assert choose_assumed_version(index, []).version == Version("1.0")


def test_prerelease_excluded_by_default():
    index = _ok("1.0", "2.0b2")
    assert choose_assumed_version(index, []).version == Version("1.0")
    assert choose_assumed_version(index, [">=1.0"]).version == Version("1.0")


def test_prerelease_included_when_specifier_names_one():
    index = _ok("1.0", "2.0b2")
    assert choose_assumed_version(index, [">=2.0b1"]).version == Version("2.0b2")
    # A pre-release named by one specifier opens pre-releases for the intersection.
    assert choose_assumed_version(index, [">=2.0b1", "<3"]).version == Version("2.0b2")


def test_multiple_specifiers_intersected():
    index = _ok("1.0", "1.4", "1.8", "2.0")
    choice = choose_assumed_version(index, [">=1.0", SpecifierSet("<1.5")])
    assert choice.version == Version("1.4")
    assert choice.specifier == ">=1.0, <1.5"
    assert choice.satisfied_all


def test_fallback_to_first_specifier_when_intersection_empty():
    index = _ok("1.0", "2.0", "3.0")
    choice = choose_assumed_version(index, [">=2", "<2"])
    assert choice.version == Version("3.0")
    assert choice.specifier == ">=2"
    assert choice.satisfied_all is False


def test_none_when_nothing_qualifies():
    assert choose_assumed_version(_ok(), []) is None
    assert choose_assumed_version(_index(("1.0", False, False), ("2.0", True, True)), []) is None
    assert choose_assumed_version(_ok("1.0"), [">=2"]) is None
    assert choose_assumed_version(_ok("1.0"), [">=2", "<1"]) is None


def test_invalid_specifier_skipped():
    index = _ok("1.0", "2.0")
    choice = choose_assumed_version(index, ["not a specifier", "<2"])
    assert choice.version == Version("1.0")
    assert choice.specifier == "<2"
    assert choose_assumed_version(index, ["~~~"]).version == Version("2.0")


def test_missing_index_url_becomes_none():
    index = VersionIndex(package="demo", releases=_ok("1.0").releases)
    choice = choose_assumed_version(index, [])
    assert choice.index_url is None
    assert choice.fetched_at is None


def test_reason_no_choice_text():
    assert reason_no_choice("demo", []) == "No release of demo with a wheel for CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17) satisfies any version"
    assert reason_no_choice("demo", [">=2", "bad!!"]) == "No release of demo with a wheel for CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17) satisfies >=2"
