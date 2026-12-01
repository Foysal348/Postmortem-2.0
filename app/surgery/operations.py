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
1-based line numbers, as in a unified diff. apply_diff() rebuilds the edited text from
the original plus the diff; Property 7 checks that this is always exact.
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


def apply_operation(text: str, op: Operation, newline: Optional[str] = None) -> tuple[str, str]:
    """
    Apply one operation to the manifest text. Returns (new text, note).

    `newline` is the line ending of the original upload. build_edited_manifest passes
    it so the style survives a step that empties the text (P7 found this: removing
    the only line of a CRLF file and pinning it again produced LF).
    """
    package = canonicalize_name(op.package or "")
    if not package:
        raise OperationError("Every operation needs a package name")
    if op.kind == "force_remove":
        return text, (
            f"force_remove {package}: graph only (hypothetical removal); the manifest is unchanged"
        )

    newline = newline or _newline(text)
    lines, trailing = _split(text)
    matches = [i for i, line in enumerate(lines) if (r := _requirement_of(line)) and canonicalize_name(r[0].name) == package]

    if op.kind == "remove_pin":
        if not matches:
            raise OperationError(
                f"{package} is not listed in the manifest, so there is no line to remove. "
                "Force remove it instead to see who declares it."
            )
        removed = set(matches)
        kept_idx = [i for i in range(len(lines)) if i not in removed]
        kept = [lines[i] for i in kept_idx]
        if not kept:
            trailing = False
        elif kept_idx[-1] != len(lines) - 1:
            # The old last line went away; the new last line keeps the line break it
            # always had (P7 found '\nrequests' losing its blank first line).
            trailing = True
        return _join(kept, newline, trailing), (
            f"remove_pin {package}: deleted {len(matches)} line(s); the resolver may still bring it back "
            "as a dependency of another package"
        )

    if op.kind == "set_pin":
        spec = _check_spec(op.new_spec, package)
        if matches:
            for i in matches:
                req, lead, comment = _requirement_of(lines[i])
                lines[i] = _render(req, spec, lead, comment)
            return _join(lines, newline, trailing), f"set_pin {package}{spec}: changed {len(matches)} line(s)"
        lines.append(f"{package}{spec}")
        return _join(lines, newline, True), (
            f"set_pin {package}{spec}: {package} was not listed, so a new line pins it"
        )

    raise OperationError(f"Unknown operation kind {op.kind!r}")


def build_edited_manifest(original_text: str, operations: list[Operation]) -> EditedManifest:
    """Apply operations in order and validate the result like an upload."""
    text = original_text
    notes = []
    newline = _newline(original_text)
    for op in operations:
        text, note = apply_operation(text, op, newline)
        notes.append(note)

    before = validate_manifest(original_text)
    after = validate_manifest(text)
    if after.rejected:
        raise OperationError("The edited manifest is over the size or line limit")
    # Lines the original already refused stay refused (and are never sent to the
    # resolver); only refusals the edit itself introduces are errors. Compared by
    # reason and line text, because line numbers shift when a line is removed.
    def refusals(source: str, result) -> set[tuple[str, str]]:
        lines = source.splitlines()
        return {
            (e.reason, lines[e.line_number - 1].strip() if e.line_number and e.line_number <= len(lines) else "")
            for e in result.errors
        }

    known = refusals(original_text, before)
    fresh = [
        e for e in after.errors
        if (e.reason, text.splitlines()[e.line_number - 1].strip() if e.line_number else "") not in known
    ]
    if fresh:
        raise OperationError("The edit would add a refused line: " + "; ".join(e.message for e in fresh))
    return EditedManifest(text=text, requirements=after.requirements, changed=text != original_text, notes=notes)


# --- diff -----------------------------------------------------------------


def compute_diff(original_text: str, edited_text: str) -> list[DiffLine]:
    """Every line of both texts in order, marked unchanged / removed / added."""
    old, _ = _split(original_text)
    new, _ = _split(edited_text)
    out: list[DiffLine] = []
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                out.append(DiffLine(type="unchanged", text=old[i1 + k], old_line=i1 + k + 1, new_line=j1 + k + 1))
            continue
        for i in range(i1, i2):
            out.append(DiffLine(type="removed", text=old[i], old_line=i + 1))
        for j in range(j1, j2):
            out.append(DiffLine(type="added", text=new[j], new_line=j + 1))
    return out


def unified_diff(original_text: str, edited_text: str, name: str = "requirements.txt") -> str:
    old, _ = _split(original_text)
    new, _ = _split(edited_text)
    return "\n".join(difflib.unified_diff(old, new, fromfile=f"a/{name}", tofile=f"b/{name}", lineterm=""))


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