"""Unit tests for app/surgery/operations.py (R7.1): edits on the uploaded text, exact diff."""

from __future__ import annotations

import pytest

from app.models import Operation
from app.surgery.operations import (
    OperationError,
    apply_diff,
    apply_operation,
    build_edited_manifest,
    compute_diff,
    unified_diff,
)

DEMO = (
    "# Legacy Flask 0.12 requirements - demo patient\n"
    "Flask==0.12.2\n"
    "requests==2.19.0\n"
    "urllib3==1.24.1  # pinned by ops in 2018\n"
    "MarkupSafe==1.0\n"
)


def op(kind, package, new_spec=None):
    return Operation(kind=kind, package=package, new_spec=new_spec)


def test_set_pin_changes_exactly_one_line_and_keeps_its_comment():
    edited = build_edited_manifest(DEMO, [op("set_pin", "urllib3", "==1.23")])
    assert edited.changed
    assert edited.text == DEMO.replace("urllib3==1.24.1  # pinned by ops in 2018", "urllib3==1.23  # pinned by ops in 2018")
    diff = compute_diff(DEMO, edited.text)
    changed = [(d.type, d.text, d.old_line, d.new_line) for d in diff if d.type != "unchanged"]
    assert changed == [
        ("removed", "urllib3==1.24.1  # pinned by ops in 2018", 4, None),
        ("added", "urllib3==1.23  # pinned by ops in 2018", None, 4),
    ]
    assert {r.canonical_name: r.specifier for r in edited.requirements}["urllib3"] == "==1.23"


def test_set_pin_matches_the_canonical_name_and_keeps_the_written_name():
    text = "MarkupSafe==1.0\n"
    assert apply_operation(text, op("set_pin", "markupsafe", ">=2.1"))[0] == "MarkupSafe>=2.1\n"
    assert apply_operation(text, op("set_pin", "MARKUPSAFE", "==2.1.5"))[0] == "MarkupSafe==2.1.5\n"


def test_set_pin_keeps_extras_and_marker():
    text = "requests[socks,security]==2.19.0; python_version >= '3.6'\n"
    out, _ = apply_operation(text, op("set_pin", "requests", "==2.20.0"))
    assert out == 'requests[security,socks]==2.20.0; python_version >= "3.6"\n'


def test_set_pin_on_a_package_not_in_the_manifest_appends_a_pin():
    edited = build_edited_manifest(DEMO, [op("set_pin", "itsdangerous", "==2.0.1")])
    assert edited.text == DEMO + "itsdangerous==2.0.1\n"
    assert [d.type for d in compute_diff(DEMO, edited.text)][-1] == "added"
    assert "was not listed" in edited.notes[0]


def test_remove_pin_deletes_the_line_and_warns_it_may_return():
    edited = build_edited_manifest(DEMO, [op("remove_pin", "markupsafe")])
    assert "MarkupSafe" not in edited.text
    assert "may still bring it back" in edited.notes[0]
    assert [d.text for d in compute_diff(DEMO, edited.text) if d.type == "removed"] == ["MarkupSafe==1.0"]


def test_remove_pin_of_an_unlisted_package_is_refused_with_a_next_step():
    with pytest.raises(OperationError, match="Force remove it instead"):
        build_edited_manifest(DEMO, [op("remove_pin", "certifi")])


def test_force_remove_never_changes_the_manifest():
    edited = build_edited_manifest(DEMO, [op("force_remove", "urllib3")])
    assert edited.text == DEMO and not edited.changed
    assert all(d.type == "unchanged" for d in compute_diff(DEMO, edited.text))


def test_operations_apply_in_order():
    edited = build_edited_manifest(DEMO, [
        op("set_pin", "urllib3", "==1.23"),
        op("remove_pin", "markupsafe"),
        op("set_pin", "urllib3", ">=1.21.1,<1.24"),
    ])
    assert "urllib3<1.24,>=1.21.1  # pinned by ops in 2018" in edited.text
    assert "MarkupSafe" not in edited.text


@pytest.mark.parametrize("spec", [
    "", "   ", None, "1.23", "==1.0 --index-url https://evil.example", "==1;os.system('x')",
    "==1.0\n-r other.txt", "== 1.0 # comment", "@ https://evil.example/x.whl", "===", "===1.0", "x" * 101,
])
def test_set_pin_rejects_anything_but_a_version_specifier(spec):
    with pytest.raises(OperationError):
        build_edited_manifest(DEMO, [op("set_pin", "urllib3", spec)])


def test_lines_the_original_already_refused_do_not_block_an_edit_and_stay_out():
    text = "click==6.7\n-r other.txt\nfoo @ https://example.com/foo.whl\nurllib3==1.24.1\n"
    edited = build_edited_manifest(text, [op("set_pin", "urllib3", "==1.23")])
    assert "-r other.txt" in edited.text
    assert {r.canonical_name for r in edited.requirements} == {"click", "urllib3"}


def test_crlf_and_missing_final_newline_are_preserved():
    text = "a==1\r\nb==2"
    out, _ = apply_operation(text, op("set_pin", "b", "==3"))
    assert out == "a==1\r\nb==3"
    assert apply_diff(text, compute_diff(text, out)) == out


def test_unified_diff_names_the_changed_lines():
    edited = build_edited_manifest(DEMO, [op("set_pin", "urllib3", "==1.23")])
    u = unified_diff(DEMO, edited.text)
    assert u.startswith("--- a/requirements.txt\n+++ b/requirements.txt\n@@")
    assert "\n-urllib3==1.24.1  # pinned by ops in 2018\n+urllib3==1.23  # pinned by ops in 2018" in u


def test_apply_diff_refuses_a_diff_for_another_text():
    diff = compute_diff(DEMO, DEMO.replace("Flask", "flask"))
    with pytest.raises(ValueError):
        apply_diff("something else\n", diff)


def test_removing_every_line_gives_an_empty_manifest():
    out, _ = apply_operation("urllib3==1.24.1\n", op("remove_pin", "urllib3"))
    assert out == ""