"""
Property tests P9 and P10 for the input validator (app/validate.py, R1).

Feature: postmortem, Property 9: The narrow-grammar parser round-trips.
Feature: postmortem, Property 10: Duplicate detection keys on canonical names.

Lines are generated from the accepted narrow grammar `name[extras] specifier [; marker]`
(R1.1), with random whitespace and an optional trailing comment. The oracle for every
field is `packaging` itself (canonicalize_name, SpecifierSet, Marker), so the test
checks that validate_manifest keeps exactly what was written.

**Validates: Requirements 1.1, 1.4, 1.5**
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st
from packaging.markers import Marker
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

from app.models import ParsedRequirement
from app.validate import validate_manifest

# --- generators -------------------------------------------------------------------

_ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
_segment = st.text(alphabet=_ALNUM, min_size=1, max_size=6)
_separator = st.sampled_from(["-", "_", ".", "--", "_-", "._"])


@st.composite
def names(draw, segments=_segment):
    """A PEP 508 distribution name: alphanumeric segments joined by - _ . runs."""
    parts = draw(st.lists(segments, min_size=1, max_size=3))
    out = parts[0]
    for part in parts[1:]:
        out += draw(_separator) + part
    return out


_extra = st.from_regex(r"[a-z][a-z0-9]{0,5}", fullmatch=True)
_release = st.lists(st.integers(min_value=0, max_value=30), min_size=1, max_size=3)
_suffix = st.sampled_from(["", "", "", "a1", "b2", "rc1", ".post1", ".dev0"])


@st.composite
def clauses(draw):
    """One specifier clause such as `==1.2`, `~=2.0.1`, `<3` (never `===`)."""
    op = draw(st.sampled_from(["==", "!=", ">=", "<=", ">", "<", "~="]))
    release = draw(_release)
    if op == "~=" and len(release) < 2:
        release = release + [0]  # ~= needs at least two release segments
    return f"{op}{'.'.join(map(str, release))}{draw(_suffix)}"


_marker_atom = st.one_of(
    st.builds(lambda op, v: f"python_version {op} '{v}'",
              st.sampled_from(["<", "<=", ">=", ">", "==", "!="]), st.sampled_from(["2.7", "3.8", "3.12", "3.13"])),
    st.builds(lambda op, v: f"sys_platform {op} '{v}'", st.sampled_from(["==", "!="]), st.sampled_from(["linux", "win32", "darwin"])),
    st.builds(lambda v: f"platform_machine == '{v}'", st.sampled_from(["x86_64", "aarch64"])),
    st.builds(lambda v: f"os_name == '{v}'", st.sampled_from(["posix", "nt"])),
    st.builds(lambda v: f"implementation_name == '{v}'", st.sampled_from(["cpython", "pypy"])),
    st.builds(lambda v: f'extra == "{v}"', _extra),
)


@st.composite
def markers(draw):
    atoms = draw(st.lists(_marker_atom, min_size=1, max_size=3))
    text = atoms[0]
    for atom in atoms[1:]:
        text = f"{text} {draw(st.sampled_from(['and', 'or']))} {atom}"
    if draw(st.booleans()):
        text = f"({text})"
    return text


_ws = st.sampled_from(["", "", " ", "  "])


@st.composite
def lines(draw):
    """(line text, written name, written extras, written clauses, written marker or None)."""
    name = draw(names())
    extras = draw(st.lists(_extra, max_size=3, unique=True))
    spec = draw(st.lists(clauses(), max_size=3))
    marker = draw(st.one_of(st.none(), markers()))
    text = name
    if extras:
        text += draw(_ws) + "[" + ",".join(f"{draw(_ws)}{e}{draw(_ws)}" for e in extras) + "]"
    if spec:
        text += draw(_ws) + ",".join(f"{draw(_ws)}{c}{draw(_ws)}" for c in spec)
    if marker is not None:
        text += draw(_ws) + ";" + draw(st.sampled_from([" ", "  "])) + marker
    if draw(st.booleans()):
        text += draw(st.sampled_from(["  # a comment", " #pinned for now", "\t# x"]))
    return draw(_ws) + text, name, extras, spec, marker


def _serialize(req: ParsedRequirement) -> str:
    """Re-serialize a parsed requirement in the narrow grammar."""
    out = req.canonical_name
    if req.extras:
        out += "[" + ",".join(sorted(req.extras)) + "]"
    out += req.specifier
    if req.marker:
        out += "; " + req.marker
    return out


def _parse_one(text: str) -> ParsedRequirement:
    result = validate_manifest(text + "\n")
    assert not result.rejected and result.errors == [], (text, result.errors)
    assert len(result.requirements) == 1, text
    return result.requirements[0]


# --- Property 9 ---------------------------------------------------------------------


@settings(max_examples=300, deadline=None)
@given(lines())
def test_parser_roundtrip(case):
    """Feature: postmortem, Property 9: The narrow-grammar parser round-trips.

    Every generated valid line is accepted; name, extras, specifier and marker are the
    ones written; serializing the parsed structure and parsing it again gives an
    equivalent requirement.

    **Validates: Requirements 1.1**
    """
    text, name, extras, spec, marker = case
    first = _parse_one(text)

    # The parser extracts exactly what was written.
    assert first.canonical_name == canonicalize_name(name)
    assert set(first.extras) == set(extras)
    assert SpecifierSet(first.specifier) == SpecifierSet(",".join(spec))
    if marker is None:
        assert first.marker is None
    else:
        assert first.marker is not None and Marker(first.marker) == Marker(marker)
    assert first.line_number == 1 and first.raw_line == text
    # Pinned iff the written clauses form one `==` clause (`==1,==1` is one clause).
    written = list(SpecifierSet(",".join(spec)))
    assert first.pinned == (len(written) == 1 and written[0].operator == "==")

    # Round trip: serialize, parse again, same requirement.
    second = _parse_one(_serialize(first))
    assert second.canonical_name == first.canonical_name
    assert set(second.extras) == set(first.extras)
    assert SpecifierSet(second.specifier) == SpecifierSet(first.specifier)
    assert second.marker == first.marker
    assert second.pinned == first.pinned
    # The serialized form is a fixed point.
    assert _serialize(second) == _serialize(first)


# --- Property 10 --------------------------------------------------------------------


@st.composite
def spellings(draw):
    """(name, another spelling of it): same segments, new case and separators."""
    parts = draw(st.lists(_segment, min_size=1, max_size=3))

    def spell() -> str:
        out = ""
        for i, part in enumerate(parts):
            if i:
                out += draw(_separator)
            out += "".join(c.upper() if draw(st.booleans()) else c.lower() for c in part)
        return out

    return spell(), spell()


_tail = st.sampled_from(["", "==1.0", ">=2", "[x]==3.1", "; python_version >= '3.8'", "<4  # old"])


@settings(max_examples=300, deadline=None)
@given(spellings(), _tail, _tail)
def test_duplicate_keys_on_canonical_name(pair, tail_a, tail_b):
    """Feature: postmortem, Property 10: two spellings of one PEP 503 name are a duplicate.

    **Validates: Requirements 1.4, 1.5**
    """
    a, b = pair
    assert canonicalize_name(a) == canonicalize_name(b)  # generator sanity
    result = validate_manifest(f"{a}{tail_a}\n{b}{tail_b}\n")

    assert [r.canonical_name for r in result.requirements] == [canonicalize_name(a)]
    assert result.requirements[0].line_number == 1
    dups = [e for e in result.errors if e.reason == "duplicate"]
    assert len(result.errors) == len(dups) == 1
    assert dups[0].line_number == 2
    assert "line 1" in dups[0].message and canonicalize_name(a) in dups[0].message


@settings(max_examples=300, deadline=None)
@given(st.lists(names(segments=st.sampled_from(["a", "B", "c", "Flask", "FLASK", "x1"])), min_size=1, max_size=8),
       st.lists(_tail, min_size=8, max_size=8))
def test_duplicates_are_exactly_the_repeated_canonical_names(written, tails):
    """Feature: postmortem, Property 10: a line is a duplicate iff its canonical name
    appeared on an earlier line; distinct canonical names are never duplicates.

    Names come from a small pool of segments so that collisions are frequent.

    **Validates: Requirements 1.4, 1.5**
    """
    text = "".join(f"{n}{t}\n" for n, t in zip(written, tails))
    result = validate_manifest(text)

    seen: dict[str, int] = {}
    expected_dups: dict[int, int] = {}  # duplicate line -> first line
    for line, name in enumerate(written, start=1):
        key = canonicalize_name(name)
        if key in seen:
            expected_dups[line] = seen[key]
        else:
            seen[key] = line

    assert not result.rejected
    assert all(e.reason == "duplicate" for e in result.errors), result.errors
    assert {e.line_number: e.message for e in result.errors}.keys() == expected_dups.keys()
    for err in result.errors:
        assert f"duplicate of line {expected_dups[err.line_number]}:" in err.message
    accepted = [r.canonical_name for r in result.requirements]
    assert accepted == list(seen)  # one requirement per canonical name, first spelling's line
    assert len(set(accepted)) == len(accepted)
    assert [r.line_number for r in result.requirements] == list(seen.values())


@settings(max_examples=200, deadline=None)
@given(names(), names(), _tail, _tail)
def test_distinct_canonical_names_are_never_duplicates(a, b, tail_a, tail_b):
    """Feature: postmortem, Property 10: two lines with distinct canonical names are both kept.

    **Validates: Requirements 1.4, 1.5**
    """
    if canonicalize_name(a) == canonicalize_name(b):
        b = b + "z9"  # force a distinct canonical name
    assert canonicalize_name(a) != canonicalize_name(b)
    result = validate_manifest(f"{a}{tail_a}\n{b}{tail_b}\n")
    assert result.errors == []
    assert [r.canonical_name for r in result.requirements] == [canonicalize_name(a), canonicalize_name(b)]
