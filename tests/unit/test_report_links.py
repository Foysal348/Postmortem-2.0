"""
Task 18.3 (R8.1, R11.6): no non-https URL becomes a link in the Markdown report,
including by GitHub-flavoured Markdown's bare-URL autolinking.

No GFM renderer is installed, so `autolinks` models cmark-gfm's autolink extension
(extensions/autolink.c): an http/https/ftp scheme followed by an unescaped '://', a
'www.' host, and 'local@domain' emails. Code spans, fenced blocks and the report's
intentional links (`<https://...>` from `link()`, or `[..](https://...)`) are removed
first, since GFM never autolinks inside them.
"""

from __future__ import annotations

import copy
import re
import string

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.report import export_report, text
from tests.unit.test_report import NOW, make_payload, make_surgery

_PUNCT = set(string.punctuation)
_FENCE = re.compile(r"^(`{3,})")
_INTENTIONAL = re.compile(r"<https://[^<>\s]*>|(?<!\\)\[[^\]]*\]\(https://[^)\s]*\)")
_URL = re.compile(r"(?i)(?:https?|ftp)://")
_WWW = re.compile(r"(?i)(?<![A-Za-z0-9])www\.")
_EMAIL = re.compile(r"[A-Za-z0-9.+_-]@[A-Za-z0-9._-]")
GAP = "\x00"  # stands for a non-text node: the email pass never sees across it


def _strip_code_spans(line: str) -> str:
    out, i, n = [], 0, len(line)
    while i < n:
        c = line[i]
        if c == "\\" and i + 1 < n and line[i + 1] in _PUNCT:
            out.append(line[i:i + 2])
            i += 2
            continue
        if c == "`":
            j = i
            while j < n and line[j] == "`":
                j += 1
            run, k, close = j - i, j, None
            while k < n:
                if line[k] != "`":
                    k += 1
                    continue
                e = k
                while e < n and line[e] == "`":
                    e += 1
                if e - k == run:
                    close = e
                    break
                k = e
            if close is None:
                out.append(line[i:j])
                i = j
            else:
                out.append(GAP)
                i = close
            continue
        out.append(c)
        i += 1
    return "".join(out)


def linkable_text(md: str) -> str:
    """The Markdown with fenced blocks, code spans and intentional https links removed."""
    lines, fence = [], None
    for line in md.split("\n"):
        if fence is not None:
            if line == fence:
                fence = None
            continue
        m = _FENCE.match(line)
        if m:
            fence = m.group(1)
            continue
        lines.append(_INTENTIONAL.sub(GAP, _strip_code_spans(line)))
    return "\n".join(lines)


def autolinks(md: str) -> list[str]:
    rest = linkable_text(md)
    return [m.group(0) for r in (_URL, _WWW, _EMAIL) for m in r.finditer(rest)]


HOSTILE = "see http://evil.example/x, https://evil.example/y, www.evil.example, ftp://x or user@example.com"


def _inject(value: str):
    """Put one free-text value in every free-text field the report renders."""
    payload = copy.deepcopy(make_payload())
    payload["unknowns"][0]["reason"] = value
    payload["vulnerabilities"]["markupsafe"]["unknown_reason"] = value
    payload["vulnerabilities"]["requests"]["label"] = value
    payload["vulnerabilities"]["urllib3"]["findings"][0]["severity_label"] = value
    payload["vulnerabilities"]["urllib3"]["findings"][0]["advisories"][0]["modified_at"] = value
    payload["errors"][0]["message"] = value
    payload["not_applicable"][0]["reason"] = value
    payload["graph_label"] = value
    payload["target_environment_label"] = value
    payload["nodes"][0]["evidence"]["url"] = "http://evil.example/evidence"
    surgery = copy.deepcopy(make_surgery())
    surgery["notes"] = [value]
    surgery["verdict"] = value
    surgery["honesty"] = value
    surgery["resolution"]["label"] = value
    surgery["resolution"]["error"] = value
    surgery["osv_after"]["urllib3"].update(is_unknown=True, unknown_reason=value)
    surgery["timing"] = {value: 1.0}
    return payload, surgery


INTENTIONAL_LINKS = (
    "<https://osv.dev/vulnerability/GHSA-mh33-7rrq-662w>",
    "<https://api.osv.dev/v1/vulns/GHSA-mh33-7rrq-662w>",
    "<https://pypi.org/pypi/urllib3/1.24.1/json>",
    "<https://files.pythonhosted.org/packages/aa/requests-2.19.0-py2.py3-none-any.whl>",
)


def test_the_checker_flags_what_gfm_would_autolink():
    for raw in ("http://evil.example/x", "HTTPS://evil.example/y", "ftp://x", "go www.evil.example",
                "user@example.com", "mailto:a@b.co"):
        assert autolinks(raw), raw
    for safe in ("`http://x`", "<https://ok.example/>", "http\\://x", "www\\.x", "user`@`example.com",
                 "```\nhttp://x\n```"):
        assert not autolinks(safe), safe


def test_bare_urls_www_and_emails_are_broken_in_free_text():
    assert text(HOSTILE) == (
        "see http\\://evil.example/x, https\\://evil.example/y, www\\.evil.example, ftp\\://x "
        "or user`@`example.com"
    )
    assert text("WWW.Evil.example HTTP://x a@@b") == "WWW\\.Evil.example HTTP\\://x a`@@`b"
    # Escaping runs after the backslash/backtick escaping, so nothing pairs up wrongly.
    assert text("\\://") == "\\\\\\://"
    assert text("`@`") == "\\``@`\\`"


def test_report_has_no_autolink_and_keeps_intentional_links():
    payload, surgery = _inject(HOSTILE)
    md, js = export_report(payload, surgery, NOW, patient_name=HOSTILE)
    assert autolinks(md) == []
    for link in INTENTIONAL_LINKS:
        assert link in md
    # A non-https evidence URL stays literal code; the resolver error stays in a fenced block.
    assert "`http://evil.example/evidence`" in md
    assert "```\n" + HOSTILE + "\n```" in md
    # JSON keeps the raw strings.
    assert js.count(HOSTILE) >= 10 and "http\\\\://" not in js


TOKENS = st.sampled_from([
    "http://evil.example/x", "https://evil.example/y", "www.evil.example", "WWW.e.x", "ftp://x",
    "user@example.com", "mailto:a@b.co", "xmpp:a@b.co/r", "@", "@@", "\\", "`", "``", "[", "]", "(", ")",
    "<", ">", ":", "//", "|", "*", "_", "~", " ", ".", "a", "w", "\n",
])
free_text = st.lists(st.one_of(TOKENS, st.text(max_size=4)), max_size=10).map("".join)


@settings(max_examples=80, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(value=free_text)
def test_property_no_bare_autolink_in_any_free_text(value):
    """**Validates: Requirements 8.1, 11.6**"""
    payload, surgery = _inject(value)
    md, _ = export_report(payload, surgery, NOW, patient_name=value)
    assert autolinks(md) == []
    for link in INTENTIONAL_LINKS:
        assert link in md
