"""
Feature: postmortem, Property 7: operation diff application is exact.

For any manifest (requirements, comments, blank lines, lines the validator refuses,
LF or CRLF, with or without a final newline) and any sequence of operations, applying
the computed line diff to the original yields the edited manifest exactly; the diff
covers every line of both versions in order; and lines of packages that no operation
names are never touched.

**Validates: Requirements 7.1**
"""

from __future__ import annotations

from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from packaging.utils import canonicalize_name

from app.models import Operation
from app.surgery.operations import OperationError, apply_diff, build_edited_manifest, compute_diff

NAMES = ["Flask", "requests", "urllib3", "MarkupSafe", "zope.interface", "Django", "six"]
SPECS = ["==1.0", "==2.19.0", ">=1.21.1,<1.24", "~=1.4", "!=1.5.7,>=1.5.6", ">=0.23", "<3"]

requirement = st.builds(
    lambda name, spec, extras, marker, comment: (
        f"{name}{extras}{spec}{marker}" + (f"  # {comment}" if comment else "")
    ),
    st.sampled_from(NAMES),
    st.sampled_from(["", *SPECS]),
    st.sampled_from(["", "[security]", "[socks,security]"]),
    st.sampled_from(["", "; python_version >= '3.6'", '; sys_platform == "win32"']),
    st.sampled_from(["", "pinned in 2018", "see ticket #42"]),
)
other = st.sampled_from([
    "", "   ", "# a comment", "-r other.txt", "--index-url https://example.com/simple",
    "foo @ https://example.com/foo.whl", "not a requirement !!", "  # indented comment",
])
manifest = st.builds(
    lambda lines, crlf, trailing: ("\r\n" if crlf else "\n").join(lines) + (("\r\n" if crlf else "\n") if trailing and lines else ""),
    st.lists(st.one_of(requirement, requirement, other), max_size=14),
    st.booleans(),
    st.booleans(),
)
operation = st.one_of(
    st.builds(lambda n, s: Operation(kind="set_pin", package=n, new_spec=s), st.sampled_from(NAMES + ["certifi"]), st.sampled_from(SPECS)),
    st.builds(lambda n: Operation(kind="remove_pin", package=n), st.sampled_from(NAMES)),
    st.builds(lambda n: Operation(kind="force_remove", package=n), st.sampled_from(NAMES)),
)


FLASK = "Flask; python_version >= '3.6'  # pinned in 2018"
REQUESTS = 'requests[socks,security]; sys_platform == "win32"  # see ticket #42'


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(original=manifest, ops=st.lists(operation, max_size=4))
# Round-2 counterexample (judge-C B1): difflib anchored on the repeated block and
# reported the untouched Flask and requests lines as removed and re-added.
@example(original="\n".join([FLASK, REQUESTS, "urllib3", FLASK, REQUESTS, FLASK]),
         ops=[Operation(kind="remove_pin", package="urllib3")])
def test_applying_the_diff_yields_the_edited_manifest_exactly(original, ops):
    try:
        edited = build_edited_manifest(original, ops)
    except OperationError:
        return  # e.g. remove_pin of an unlisted package: refused, nothing to diff

    diff = compute_diff(original, edited)
    assert apply_diff(original, diff, trailing=edited.text.endswith(("\n", "\r"))) == edited.text

    old_lines, new_lines = original.splitlines(), edited.text.splitlines()
    assert [d.text for d in diff if d.type != "added"] == old_lines
    assert [d.text for d in diff if d.type != "removed"] == new_lines
    assert [d.old_line for d in diff if d.type != "added"] == list(range(1, len(old_lines) + 1))
    assert [d.new_line for d in diff if d.type != "removed"] == list(range(1, len(new_lines) + 1))

    named = {canonicalize_name(o.package) for o in ops if o.kind != "force_remove"}
    for d in diff:
        if d.type == "removed":
            body = d.text.split("#", 1)[0].strip()
            assert any(canonicalize_name(n) in named for n in NAMES if body.startswith(n)), d.text

    if all(o.kind == "force_remove" for o in ops):
        assert edited.text == original and not edited.changed