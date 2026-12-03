"""
Manifest surgery: apply operations to a requirements.txt and show the exact diff (R7.1).

The edit is made on the uploaded text itself, so the diff names exactly which lines
change; every other line (comments, blank lines, refused lines) is kept byte for byte.

Operations (app.models.Operation):
- remove_pin(package):   delete every requirement line for the package. The package may
                         come back transitively when the resolver runs (that is a Remove
                         Pin, not a Force Remove).
- set_pin(package, new_spec): replace the specifier of the package's line, keeping the
                         name as written, its extras, its marker and its inline comment. A
                         package that is not listed (a transitive) gets a new line appended.
- force_remove(package): no manifest change. It is a hypothetical removal from the
                         declared graph (see graph.force_remove), not something to resolve.

After all operations the edited text is validated again with the same strict
validator as an upload; an operation that would introduce a line the validator refuses
raises OperationError. Nothing here touches the network or the filesystem.

The diff lists every line of both versions in order (unchanged, removed, added) with
1-based line numbers, as in a unified diff. It is built from what the operations did:
build_edited_manifest records, for every output line, the original line it came from
(None for an appended line), so a repeated line can never be matched to the wrong copy
(P7 found difflib doing that). apply_diff() rebuilds the edited text from the original
plus the diff; Property 7 checks that this is always exact.

A package listed twice: set_pin rewrites every line of it (the later one stays the
refused duplicate it already was), and remove_pin deletes every line of it.
"""

from __future__ import annotations

import difflib
import re
from typing import Literal, Optional

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from pydantic import BaseModel, Field

from app.models import Operation, ParsedRequirement
from app.validate import validate_manifest

MAX_SPEC_LENGTH = 100
_SPEC_CHARS = re.compile(r"^[A-Za-z0-9.*+!<>=~, _-]+$")


class OperationError(ValueError):
    """An operation that cannot be applied; the message says why and what to do."""


class DiffLine(BaseModel):
    type: Literal["unchanged", "removed", "added"]
    text: str
    old_line: Optional[int] = Field(default=None, description="1-based line in the original")
    new_line: Optional[int] = Field(default=None, description="1-based line in the edited text")


class EditedManifest(BaseModel):
    text: str
    requirements: list[ParsedRequirement]
    changed: bool
    notes: list[str] = Field(default_factory=list)
    # For every line of `text`: the 0-based index of the original line it came from
    # (kept, or rewritten in place by set_pin), or None for an appended line.
    origin: Optional[list[Optional[int]]] = None


# --- lines ----------------------------------------------------------------


def _newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _split(text: str) -> tuple[list[str], bool]:
    """Lines without their endings, and whether the text ended with a newline."""
    return text.splitlines(), text.endswith(("\n", "\r"))


def _join(lines: list[str], newline: str, trailing: bool) -> str:
    if not lines:
        return ""
    return newline.join(lines) + (newline if trailing else "")


def _requirement_of(line: str) -> Optional[tuple[Requirement, str, str]]:
    """
    (requirement, leading whitespace, inline comment) for a line the validator accepts
    as a requirement, else None. Mirrors validate.py: comments start at the first '#',
    lines starting with '-' and URL/VCS/path requirements are not requirements.
    """
    body = line.strip()
    if not body or body.startswith("#"):
        return None
    comment = ""
    idx = line.find("#")
    if idx != -1:
        comment = line[idx:]
        body = line[:idx].strip()
    if not body or body.startswith("-"):
        return None
    try:
        req = Requirement(body)
    except InvalidRequirement:
        return None
    if req.url is not None:
        return None
    lead = line[: len(line) - len(line.lstrip())]
    return req, lead, comment


def _render(req: Requirement, specifier: str, lead: str, comment: str) -> str:
    extras = "[" + ",".join(sorted(req.extras)) + "]" if req.extras else ""
    marker = f"; {req.marker}" if req.marker is not None else ""
    text = f"{lead}{req.name}{extras}{specifier}{marker}"
    return f"{text}  {comment.strip()}" if comment.strip() else text


def _check_spec(new_spec: Optional[str], package: str) -> str:
    if not isinstance(new_spec, str) or not new_spec.strip():
        raise OperationError(f"set_pin needs a new specifier for {package}, for example ==1.23")
    spec = new_spec.strip()
    if len(spec) > MAX_SPEC_LENGTH or not _SPEC_CHARS.match(spec):
        raise OperationError(
            f"{spec[:40]!r} is not a version specifier. Use something like ==1.23 or >=1.21,<1.24"
        )
    try:
        parsed = SpecifierSet(spec)
    except InvalidSpecifier:
        raise OperationError(
            f"{spec!r} is not a valid PEP 440 specifier. Use something like ==1.23 or >=1.21,<1.24"
        ) from None
    if len(parsed) == 0:
        raise OperationError(f"set_pin needs a new specifier for {package}, for example ==1.23")
    for clause in parsed:
        # '===' (arbitrary string equality) bypasses version semantics; refuse it.
        if clause.operator == "===" or not clause.version:
            raise OperationError(f"{spec!r} is not supported. Use ==, !=, <, <=, >, >= or ~= with a version")
    return str(parsed)


# --- operations -----------------------------------------------------------


def _apply(lines: list[str], origin: list[Optional[int]], trailing: bool, op: Operation,
           newline: str) -> tuple[list[str], list[Optional[int]], bool, str, bool]:
    """
    Apply one operation to the lines. Returns (lines, origin, trailing, note, touched).

    `origin[k]` is the 0-based index of the original line that output line k came
    from (kept or rewritten in place), or None for a line the edit appended. The diff
    is built from it, so it states what the operations did instead of guessing.
    `touched` is False only for force_remove, which leaves the text byte for byte.
    """
    package = canonicalize_name(op.package or "")
    if not package:
        raise OperationError("Every operation needs a package name")
    if op.kind == "force_remove":
        return lines, origin, trailing, (
            f"force_remove {package}: graph only (hypothetical removal); the manifest is unchanged"
        ), False

    matches = [i for i, line in enumerate(lines) if (r := _requirement_of(line)) and canonicalize_name(r[0].name) == package]

    if op.kind == "remove_pin":
        if not matches:
            raise OperationError(
                f"{package} is not listed in the manifest, so there is no line to remove. "
                "Force remove it instead to see who declares it."
            )
        removed = set(matches)
        kept_idx = [i for i in range(len(lines)) if i not in removed]
        if not kept_idx:
            trailing = False
        elif kept_idx[-1] != len(lines) - 1:
            # The old last line went away; the new last line keeps the line break it
            # always had (P7 found '\nrequests' losing its blank first line).
            trailing = True
        return [lines[i] for i in kept_idx], [origin[i] for i in kept_idx], trailing, (
            f"remove_pin {package}: deleted {len(matches)} line(s); the resolver may still bring it back "
            "as a dependency of another package"
        ), True

    if op.kind == "set_pin":
        spec = _check_spec(op.new_spec, package)
        lines = list(lines)
        if matches:
            for i in matches:
                req, lead, comment = _requirement_of(lines[i])
                lines[i] = _render(req, spec, lead, comment)  # rewritten in place: same origin
            return lines, list(origin), trailing, f"set_pin {package}{spec}: changed {len(matches)} line(s)", True
        return lines + [f"{package}{spec}"], list(origin) + [None], True, (
            f"set_pin {package}{spec}: {package} was not listed, so a new line pins it"
        ), True

    raise OperationError(f"Unknown operation kind {op.kind!r}")


def apply_operation(text: str, op: Operation, newline: Optional[str] = None) -> tuple[str, str]:
    """
    Apply one operation to the manifest text. Returns (new text, note).

    `newline` is the line ending of the original upload. build_edited_manifest passes
    it so the style survives a step that empties the text (P7 found this: removing
    the only line of a CRLF file and pinning it again produced LF).
    """
    lines, trailing = _split(text)
    lines, _, trailing, note, touched = _apply(lines, list(range(len(lines))), trailing, op,
                                               newline or _newline(text))
    return (_join(lines, newline or _newline(text), trailing) if touched else text), note


def _refusal_key(reason: str, line: Optional[str], index: Optional[int]) -> tuple:
    """
    Who a refusal is about: its reason, the canonical name on the line (None if the
    line is not a requirement) and the original line index it came from. Line text is
    not used, so rewriting a line that was already a refused duplicate is not new.
    """
    parsed = _requirement_of(line) if line is not None else None
    return reason, canonicalize_name(parsed[0].name) if parsed else None, index


def build_edited_manifest(original_text: str, operations: list[Operation]) -> EditedManifest:
    """Apply operations in order and validate the result like an upload."""
    newline = _newline(original_text)
    lines, trailing = _split(original_text)
    origin: list[Optional[int]] = list(range(len(lines)))
    original_lines = list(lines)
    notes = []
    touched = False
    for op in operations:
        lines, origin, trailing, note, did = _apply(lines, origin, trailing, op, newline)
        touched = touched or did
        notes.append(note)
    # Only force_remove: the text stays byte for byte (mixed line endings included).
    text = _join(lines, newline, trailing) if touched else original_text

    before = validate_manifest(original_text)
    after = validate_manifest(text)
    if after.rejected:
        raise OperationError("The edited manifest is over the size or line limit")
    # Lines the original already refused stay refused (and are never sent to the
    # resolver); only refusals the edit itself introduces are errors. Keyed by reason,
    # canonical name and the original line each edited line came from (origin), because
    # line numbers shift when a line is removed and set_pin rewrites the text.
    def at(seq: list, number: Optional[int]):
        return seq[number - 1] if number and 0 < number <= len(seq) else None

    known = {_refusal_key(e.reason, at(original_lines, e.line_number),
                          e.line_number - 1 if e.line_number else None) for e in before.errors}
    fresh = [e for e in after.errors
             if _refusal_key(e.reason, at(lines, e.line_number), at(origin, e.line_number)) not in known]
    if fresh:
        raise OperationError("The edit would add a refused line: " + "; ".join(e.message for e in fresh))
    return EditedManifest(text=text, requirements=after.requirements, changed=text != original_text,
                          notes=notes, origin=origin)


# --- diff -----------------------------------------------------------------


def _diff_from_origin(old: list[str], new: list[str], origin: list[Optional[int]]) -> list[DiffLine]:
    """
    The diff the operations made. A new line with an origin is unchanged if its text
    is the original's, else that original line is removed and the new one added right
    after it. Original lines no new line comes from are removed, in place. New lines
    without an origin are added, after the removals that precede them.
    """
    out: list[DiffLine] = []
    cursor = 0  # next original line not yet emitted

    def flush(upto: int) -> None:
        nonlocal cursor
        while cursor < upto:
            out.append(DiffLine(type="removed", text=old[cursor], old_line=cursor + 1))
            cursor += 1

    # The next origin at or after each position, so removals come before additions.
    following: list[Optional[int]] = [None] * (len(new) + 1)
    for j in range(len(new) - 1, -1, -1):
        following[j] = origin[j] if origin[j] is not None else following[j + 1]
    for j, line in enumerate(new):
        k = origin[j]
        if k is None:
            flush(following[j] if following[j] is not None else len(old))
            out.append(DiffLine(type="added", text=line, new_line=j + 1))
            continue
        flush(k)
        if line == old[k]:
            out.append(DiffLine(type="unchanged", text=line, old_line=k + 1, new_line=j + 1))
        else:
            out.append(DiffLine(type="removed", text=old[k], old_line=k + 1))
            out.append(DiffLine(type="added", text=line, new_line=j + 1))
        cursor = k + 1
    flush(len(old))
    return out


def _valid_origin(old: list[str], new: list[str], origin: Optional[list[Optional[int]]]) -> bool:
    if origin is None or len(origin) != len(new):
        return False
    seen = [k for k in origin if k is not None]
    return all(0 <= k < len(old) for k in seen) and all(a < b for a, b in zip(seen, seen[1:]))


def _diff_from_texts(old: list[str], new: list[str]) -> list[DiffLine]:
    """
    Text-only fallback (no origin mapping): strip the common head and tail, then let
    difflib align the middle. Exact for any single contiguous change; for anything
    else pass the EditedManifest, whose origin mapping is exact by construction.
    """
    head = 0
    while head < min(len(old), len(new)) and old[head] == new[head]:
        head += 1
    tail = 0
    while tail < min(len(old), len(new)) - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    out = [DiffLine(type="unchanged", text=old[i], old_line=i + 1, new_line=i + 1) for i in range(head)]
    a, b = old[head:len(old) - tail], new[head:len(new) - tail]
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag == "equal":
            out += [DiffLine(type="unchanged", text=a[i1 + k], old_line=head + i1 + k + 1, new_line=head + j1 + k + 1)
                    for k in range(i2 - i1)]
            continue
        out += [DiffLine(type="removed", text=a[i], old_line=head + i + 1) for i in range(i1, i2)]
        out += [DiffLine(type="added", text=b[j], new_line=head + j + 1) for j in range(j1, j2)]
    out += [DiffLine(type="unchanged", text=old[len(old) - tail + k], old_line=len(old) - tail + k + 1,
                     new_line=len(new) - tail + k + 1) for k in range(tail)]
    return out


def compute_diff(original_text: str, edited: "EditedManifest | str") -> list[DiffLine]:
    """
    Every line of both versions in order, marked unchanged / removed / added.

    Pass the EditedManifest from build_edited_manifest: the diff then comes from its
    origin mapping (what the operations actually did), so repeated lines can never be
    mis-aligned. A plain edited text is still accepted (see _diff_from_texts).
    """
    old, _ = _split(original_text)
    if isinstance(edited, EditedManifest):
        new, _ = _split(edited.text)
        if _valid_origin(old, new, edited.origin):
            return _diff_from_origin(old, new, edited.origin)
    else:
        new, _ = _split(edited)
    return _diff_from_texts(old, new)


def _range(start: int, length: int) -> str:
    """A unified-diff range as difflib writes it (1-based start, ',0' after the line before)."""
    if length == 1:
        return str(start + 1)
    return f"{start + 1 if length else start},{length}"


def unified_diff(original_text: str, edited: "EditedManifest | str", name: str = "requirements.txt",
                 context: int = 3) -> str:
    """The same diff as compute_diff, written as a unified diff with `context` lines around each hunk."""
    diff = compute_diff(original_text, edited)
    changed = [i for i, d in enumerate(diff) if d.type != "unchanged"]
    if not changed:
        return ""
    # Group changes whose unchanged gap is at most 2 * context lines (as difflib does).
    hunks: list[tuple[int, int]] = []
    for i in changed:
        if hunks and i - hunks[-1][1] - 1 <= 2 * context:
            hunks[-1] = (hunks[-1][0], i)
        else:
            hunks.append((i, i))
    out = [f"--- a/{name}", f"+++ b/{name}"]
    for first, last in hunks:
        lo, hi = max(0, first - context), min(len(diff), last + context + 1)
        old_start = sum(1 for d in diff[:lo] if d.type != "added")
        new_start = sum(1 for d in diff[:lo] if d.type != "removed")
        part = diff[lo:hi]
        old_len = sum(1 for d in part if d.type != "added")
        new_len = sum(1 for d in part if d.type != "removed")
        out.append(f"@@ -{_range(old_start, old_len)} +{_range(new_start, new_len)} @@")
        out += [{"unchanged": " ", "removed": "-", "added": "+"}[d.type] + d.text for d in part]
    return "\n".join(out)


def apply_diff(original_text: str, diff: list[DiffLine], newline: Optional[str] = None,
               trailing: Optional[bool] = None) -> str:
    """
    Rebuild the edited text from the original and its diff. Raises ValueError if the
    diff does not fit the original (an unchanged or removed line that differs).
    """
    old, old_trailing = _split(original_text)
    new: list[str] = []
    cursor = 0
    for d in diff:
        if d.type == "added":
            new.append(d.text)
            continue
        if cursor >= len(old) or old[cursor] != d.text or d.old_line != cursor + 1:
            raise ValueError(f"diff does not match the original at line {cursor + 1}")
        if d.type == "unchanged":
            new.append(d.text)
        cursor += 1
    if cursor != len(old):
        raise ValueError("diff does not cover the whole original")
    return _join(new, newline or _newline(original_text), old_trailing if trailing is None else trailing)