"""
Round-2 regressions for surgery/operations.py (task 18.2, R7.1).

- The diff comes from the origin mapping build_edited_manifest records, so repeated
  lines are never matched to the wrong copy (judge-C B1, the P7 counterexample).
- set_pin on a package listed twice rewrites both lines instead of refusing the edit
  (judge-C B4); remove_pin on it deletes both lines.
"""

from __future__ import annotations

from app.models import Operation
from app.surgery.operations import apply_diff, build_edited_manifest, compute_diff, unified_diff

FLASK = "Flask; python_version >= '3.6'  # pinned in 2018"
REQUESTS = 'requests[socks,security]; sys_platform == "win32"  # see ticket #42'


def op(kind, package, new_spec=None):
    return Operation(kind=kind, package=package, new_spec=new_spec)


def changes(diff):
    return [(d.type, d.text, d.old_line, d.new_line) for d in diff if d.type != "unchanged"]


def test_p7_counterexample_removes_only_the_urllib3_line():
    original = "\n".join([FLASK, REQUESTS, "urllib3", FLASK, REQUESTS, FLASK])
    edited = build_edited_manifest(original, [op("remove_pin", "urllib3")])
    assert edited.text == "\n".join([FLASK, REQUESTS, FLASK, REQUESTS, FLASK])
    diff = compute_diff(original, edited)
    assert changes(diff) == [("removed", "urllib3", 3, None)]
    assert apply_diff(original, diff, trailing=False) == edited.text
    u = unified_diff(original, edited)
    assert [line for line in u.splitlines() if line[:1] in "+-" and not line.startswith(("---", "+++"))] == ["-urllib3"]
    assert "@@ -1,6 +1,5 @@" in u


def test_two_identical_blocks_change_only_the_lines_of_the_named_package():
    block = "# --- shared block ---\n# pinned in 2018\nflask==0.12.2\n"
    original = block + "urllib3==1.24.1\n" + block + "requests==2.19.0\n"
    edited = build_edited_manifest(original, [op("set_pin", "urllib3", "==1.23")])
    diff = compute_diff(original, edited)
    assert changes(diff) == [("removed", "urllib3==1.24.1", 4, None), ("added", "urllib3==1.23", None, 4)]
    edited = build_edited_manifest(original, [op("remove_pin", "urllib3")])
    assert changes(compute_diff(original, edited)) == [("removed", "urllib3==1.24.1", 4, None)]


def test_the_text_only_path_still_works_for_a_single_change():
    original = "\n".join([FLASK, REQUESTS, "urllib3", FLASK, REQUESTS, FLASK])
    edited = build_edited_manifest(original, [op("remove_pin", "urllib3")])
    assert changes(compute_diff(original, edited.text)) == [("removed", "urllib3", 3, None)]


def test_crlf_emptied_and_pinned_again_keeps_crlf_and_an_exact_diff():
    original = "Flask\r\n"
    edited = build_edited_manifest(original, [op("remove_pin", "flask"), op("set_pin", "flask", "==1.0")])
    assert edited.text == "flask==1.0\r\n"
    diff = compute_diff(original, edited)
    assert changes(diff) == [("removed", "Flask", 1, None), ("added", "flask==1.0", None, 1)]
    assert apply_diff(original, diff, trailing=True) == edited.text


def test_removing_the_last_line_keeps_the_previous_line_break():
    original = "\nrequests\r\nsix"
    edited = build_edited_manifest(original, [op("remove_pin", "six")])
    assert edited.text == "\r\nrequests\r\n"
    assert changes(compute_diff(original, edited)) == [("removed", "six", 3, None)]


def test_no_change_gives_an_empty_unified_diff():
    original = "a==1\nb==2\n"
    edited = build_edited_manifest(original, [op("force_remove", "a")])
    assert unified_diff(original, edited) == ""
    assert all(d.type == "unchanged" for d in compute_diff(original, edited))


# --- a package listed twice (B4) -------------------------------------------------

TWICE = "flask==0.12.2\nrequests==2.19.0\nurllib3==1.24.1\n\nflask==0.12.2\nrequests==2.19.0\n"


def test_set_pin_on_a_package_listed_twice_rewrites_both_lines():
    edited = build_edited_manifest(TWICE, [op("set_pin", "requests", "==2.20.0")])
    assert edited.text == TWICE.replace("requests==2.19.0", "requests==2.20.0")
    assert "changed 2 line(s)" in edited.notes[0]
    # The second copy stays the refused duplicate it was; pip gets one requests line.
    assert [(r.canonical_name, r.specifier) for r in edited.requirements if r.canonical_name == "requests"] == [
        ("requests", "==2.20.0")]
    assert changes(compute_diff(TWICE, edited)) == [
        ("removed", "requests==2.19.0", 2, None), ("added", "requests==2.20.0", None, 2),
        ("removed", "requests==2.19.0", 6, None), ("added", "requests==2.20.0", None, 6),
    ]


def test_remove_pin_on_a_package_listed_twice_deletes_both_lines():
    edited = build_edited_manifest(TWICE, [op("remove_pin", "requests")])
    assert edited.text == "flask==0.12.2\nurllib3==1.24.1\n\nflask==0.12.2\n"
    assert "deleted 2 line(s)" in edited.notes[0]
    assert changes(compute_diff(TWICE, edited)) == [
        ("removed", "requests==2.19.0", 2, None), ("removed", "requests==2.19.0", 6, None)]
