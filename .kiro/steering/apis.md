---
inclusion: fileMatch
fileMatchPattern: ["app/metadata.py", "app/osv.py", "app/surgery/versions.py", "app/graph.py"]
---

# External APIs - Real Shapes

This document defines the actual shapes and responses from external APIs used by PostMortem 2.0.
These are the **canonical** shapes; implementations must match them exactly.

## PyPI JSON API

**Endpoint:** `GET https://pypi.org/pypi/{package}/{version}/json`

Returns package metadata and all available release files for a specific version.

**Response shape:**
```json
{
  "info": {
    "name": "package",
    "version": "1.2.3",
    "requires_dist": [
      "dep1>=1.0",
      "dep2; python_version>='3.8'",
      "optional-dep>=2.0; extra == 'dev'"
    ]
  },
  "urls": [
    {
      "filename": "package-1.2.3-py3-none-any.whl",
      "url": "https://files.pythonhosted.org/packages/xx/yy/package-1.2.3-py3-none-any.whl",
      "packagetype": "bdist_wheel"
    },
    {
      "filename": "package-1.2.3.tar.gz",
      "url": "https://files.pythonhosted.org/packages/xx/yy/package-1.2.3.tar.gz",
      "packagetype": "sdist"
    }
  ]
}
```

**Key fields for PostMortem:**

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `info.name` | string | yes | Package name (canonical) |
| `info.version` | string | yes | Exact version matching requested |
| `info.requires_dist` | array\|null | no | PEP 508 requirement strings; `null` or `[]` if no dependencies |
| `urls` | array | yes | File list; may be empty if release has no files |
| `urls[].filename` | string | yes | Wheel or sdist filename |
| `urls[].url` | string | yes | Download URL (absolute, starts with `https://`) |
| `urls[].packagetype` | string | yes | One of: `"bdist_wheel"`, `"sdist"`, `"bdist_egg"`, etc. |

**Implementation notes:**
- PostMortem queries the **versioned endpoint** (`/package/version/json`), not `/json` or `/latest/json`
- `requires_dist` **may be `null` or empty** even if the package has dependencies (see Stage 2 fallback)
- Prefer `bdist_wheel` over `sdist` for metadata extraction (Stage 2 lookup)
- An sdist cannot be read without building it, so an sdist-only release stays Unknown
- Wheel choice: pure (`*-none-any.whl`) first, then the smallest `size`; wheels of one release share Requires-Dist
- PEP 658/714: when a `urls[]` item has `core-metadata: {"sha256": ...}`, PyPI serves that wheel's METADATA at `<url>.metadata` (a few KB instead of a multi-MB wheel). It is used only if its sha256 matches; otherwise the wheel is downloaded
- `urls` may be empty for some old/abandoned releases

**Edge cases:**
- Some old packages (markupsafe 1.0, itsdangerous 0.24) are sdist-only → dependencies may be Unknown
- Flask 0.12.2 has empty `requires_dist` in PyPI JSON but actual dependencies in wheel METADATA
- Empty `urls` list is valid (no release files available)

---

## PyPI Simple API (JSON, PEP 691)

**Endpoint:** `GET https://pypi.org/simple/{normalized-name}/` with header `Accept: application/vnd.pypi.simple.v1+json`

`{normalized-name}` is the PEP 503 normalized name (`packaging.utils.canonicalize_name`, e.g. `Silly_Walk` -> `silly-walk`). Lists every file of every release of one project. Used by `app/surgery/versions.py` (`fetch_versions`) to pick versions (Operate version picker, R10 Assumed versions).

Verified against [PEP 691](https://peps.python.org/pep-0691/) (JSON form), [PEP 700](https://peps.python.org/pep-0700/) (`versions`, `size`, `upload-time`; api-version 1.1+), [PEP 714](https://peps.python.org/pep-0714/) (`core-metadata` rename) and a live request to `https://pypi.org/simple/requests/` (1 Dec 2026: `Content-Type: application/vnd.pypi.simple.v1+json`, `meta.api-version` `"1.4"`).

**Response shape:**
```json
{
  "meta": {"api-version": "1.4"},
  "name": "holygrail",
  "versions": ["1.0", "1.1"],
  "files": [
    {
      "filename": "holygrail-1.0.tar.gz",
      "url": "https://files.pythonhosted.org/packages/xx/yy/holygrail-1.0.tar.gz",
      "hashes": {"sha256": "..."},
      "requires-python": ">=3.7",
      "size": 1234,
      "upload-time": "2026-05-14T19:25:26.443000Z",
      "yanked": "Had a vulnerability"
    },
    {
      "filename": "holygrail-1.1-py3-none-any.whl",
      "url": "https://files.pythonhosted.org/packages/xx/yy/holygrail-1.1-py3-none-any.whl",
      "hashes": {"sha256": "..."},
      "requires-python": null,
      "size": 5678,
      "upload-time": "2026-05-14T19:25:26.443000Z",
      "core-metadata": {"sha256": "..."},
      "yanked": false
    }
  ]
}
```

**Fields:**

| Field | Type | Required | Read by PostMortem | Notes |
|-------|------|----------|--------------------|-------|
| `meta.api-version` | string | yes | no | `"1.0"` in PEP 691; 1.1+ once PEP 700 fields are present |
| `name` | string | yes | no | Normalized project name |
| `versions` | array of strings | yes (PEP 700) | no | All uploaded versions, a set (order not significant); may include versions with no files; strings are not guaranteed valid PEP 440 |
| `files` | array | yes | yes | One item per file; order not significant |
| `files[].filename` | string | yes | **yes** | Source of the version and the wheel tags (see below) |
| `files[].url` | string | yes | no | Download URL |
| `files[].hashes` | object | yes | no | Hash name -> hex digest; always present, may be `{}` |
| `files[].requires-python` | string \| null | no | **yes** | Requires-Python of that file; missing, `null` or empty means no restriction |
| `files[].yanked` | `false` \| `true` \| string | no | **yes** | A non-empty string is a yank reason; `true` or a string means yanked (PEP 592); missing means not yanked |
| `files[].core-metadata` | `true`/`false` \| object | no | no | PEP 658 metadata at `{url}.metadata`; object = hash name -> digest. PEP 714 name |
| `files[].dist-info-metadata` | same as above | no | no | PEP 691 original name of `core-metadata`; PEP 714 lets clients read it only when `core-metadata` is absent |
| `files[].size` | integer | yes (PEP 700) | no | File size in bytes |
| `files[].upload-time` | string | no | no | ISO 8601 UTC, `yyyy-mm-ddThh:mm:ss.ffffffZ` |

**Implementation notes:**
- PostMortem reads only `filename`, `requires-python` and `yanked`. The release version and wheel tags are parsed from `filename` with `packaging.utils.parse_wheel_filename` (`*.whl`) and `parse_sdist_filename` (`*.tar.gz`, `*.zip`); other extensions and unparseable names are skipped. The top-level `versions` list is not used, so a version with no files never becomes a choice
- A release is yanked only when every one of its files is yanked
- "Target wheel": a non-yanked wheel with a tag in CPython 3.12 / manylinux x86_64 (or `any`) and a Requires-Python that allows 3.12; an unparseable Requires-Python does not exclude the file
- Live PyPI (1 Dec 2026) sends `core-metadata` together with `data-dist-info-metadata` (same value; the HTML attribute name), not `dist-info-metadata`; it also sends `provenance` per file and a top-level `project-status`, and keys with a leading `_` (e.g. `meta._last-serial`, private per PEP 700). PostMortem reads none of these
- Only a compact per-version summary is cached (`versions:{name}`), with the real fetch time

**Not used:** the unversioned `GET https://pypi.org/pypi/{name}/json` (and `/latest/json`) is still not queried. Versions come from the Simple API; metadata for a chosen version comes from the versioned JSON endpoint above, then wheel METADATA.

---

## OSV (Open Source Vulnerabilities) API

### Batch Query Endpoint

**Endpoint:** `POST https://api.osv.dev/v1/querybatch`

Queries multiple packages for known vulnerabilities in a single request.
Verified against the [OSV querybatch docs](https://google.github.io/osv.dev/post-v1-querybatch/).

**Request shape:** (at most 1000 queries per request)
```json
{
  "queries": [
    {"package": {"name": "requests", "ecosystem": "PyPI"}, "version": "2.19.0"},
    {"package": {"name": "six", "ecosystem": "PyPI"}, "version": "1.16.0"}
  ]
}
```
Do **not** send both `version` and a versioned `purl` in one query. PostMortem uses `name` + `ecosystem` + `version`.

**Response shape:**
```json
{
  "results": [
    {
      "vulns": [
        {"id": "GHSA-x84v-xcm2-53pg", "modified": "2024-02-20T14:30:00Z"},
        {"id": "PYSEC-2018-28", "modified": "2021-06-10T06:51:00Z"}
      ],
      "next_page_token": "opaque-token"
    },
    {}
  ]
}
```

**Key fields for PostMortem:**

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `results` | array | yes | One entry per query, **aligned positionally** with `queries`. There is no query echo. |
| `results[].vulns` | array | no | `{id, modified}` only. A result with no vulns may be `{}` (missing key); treat as empty. |
| `results[].next_page_token` | string | no | Present when that query has more results |
| `vulns[].id` | string | yes | OSV record ID (GHSA, PYSEC, CVE, ...) |
| `vulns[].modified` | string | yes | RFC 3339 timestamp |

Batch results contain **no severity, summary or aliases**. Fetch each id from the detail endpoint for those.

**Pagination:** re-send only the queries whose result had `next_page_token`, adding `"page_token": "<token>"` to those query items, and merge the returned vulns into the same positions. Repeat until no tokens remain.

### Detail Endpoint

**Endpoint:** `GET https://api.osv.dev/v1/vulns/{id}`

Retrieves full vulnerability details for a specific ID.

**Response shape:**
```json
{
  "id": "GHSA-xxxx-yyyy-zzzz",
  "published": "2024-01-15T10:00:00Z",
  "modified": "2024-02-20T14:30:00Z",
  "aliases": ["CVE-2024-12345"],
  "summary": "Full vulnerability summary",
  "details": "Detailed explanation...",
  "affected": [
    {
      "package": {"purl": "pkg:pypi/package"},
      "ranges": [
        {
          "type": "SEMVER",
          "events": [
            {"introduced": "1.0.0"},
            {"fixed": "1.2.4"}
          ]
        }
      ]
    }
  ],
  "references": [
    {"type": "WEB", "url": "https://github.com/..."},
    {"type": "ADVISORY", "url": "https://..."}
  ],
  "severity": [
    {"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N"}
  ],
  "database_specific": {"severity": "MODERATE", "github_reviewed": true}
}
```

**Key fields for PostMortem:**

| Field | Type | Notes |
|-------|------|-------|
| `id` | string | Same as requested ID |
| `aliases` | array | Optional. Alternate IDs (e.g., CVE if original was GHSA) |
| `modified` | string | RFC 3339; may carry more than 6 fractional digits |
| `affected[].package.purl` | string | PURL of affected package |
| `affected[].ranges[].events` | array | `introduced` and `fixed` versions |
| `references` | array | Links to advisories, patches, etc. |
| `severity[]` | array | Optional. Items `{"type": "CVSS_V2" \| "CVSS_V3" \| "CVSS_V4", "score": "<vector>"}`. `score` is a **vector string**, not a number. |
| `database_specific.severity` | string | Optional. GHSA records use `"LOW"`, `"MODERATE"`, `"HIGH"`, `"CRITICAL"`. |

**Severity rules (R5.3, R5.5, R5.6):**
1. `database_specific.severity` if present → source `database_specific.severity`.
2. Else compute the CVSS v3.x base score from a `CVSS_V3` vector (standard formula, Roundup to 1 decimal) and band it: 0.1–3.9 LOW, 4.0–6.9 MODERATE, 7.0–8.9 HIGH, 9.0–10.0 CRITICAL. 0.0 is not usable → source `cvss`.
3. Else `"severity unknown"`, source `none`. CVSS_V2/CVSS_V4-only records and unparseable vectors land here; never guess, never label them critical.
No other field (summary, `affected[].ecosystem_specific`, etc.) is consulted.

**Implementation notes:**
- OSV IDs can be `CVE-XXXX-XXXXX` or `GHSA-xxxx-yyyy-zzzz` or other schemes
- `aliases` list captures cross-references (e.g., CVE linking to GHSA); dedup is union-find over record ids + aliases
- Human-facing link for a record: `https://osv.dev/vulnerability/{id}`
- An empty result means "No known OSV records found — no OSV record does not mean safe", never "safe"
- OSV records may not perfectly match pip-report findings due to different data sources

---

## Shared Patterns

### Evidence Tracking

Every dependency edge discovered must carry Evidence metadata:

```python
Evidence(
    source: Literal["pypi-json", "wheel-metadata", "osv", "pip-report", "unknown"],
    url: str,                           # Where the data came from
    fetched_at: datetime                # When it was fetched
)
```

### PEP 508 Requirement Strings

Parsed from `requires_dist` and wheel METADATA `Requires-Dist` headers:

```
# Format: name [extras] specifier [; marker]
django>=3.0                            # Simple version specifier
requests[security]<3,>=2.20            # With extras and complex specifier
six>=1.10; python_version < '3'        # With environment marker
pytest>=5.0; extra == 'test'           # Conditional on extra
```

**Parser must:**
- Handle PEP 508 syntax strictly
- Preserve specifiers exactly as written
- Preserve markers exactly as written
- Normalize package names (lowercase, hyphens to underscores)

---

## API Contract Guarantees

### What PostMortem guarantees

1. All PyPI queries use **versioned endpoints** (not `/latest`)
2. Wheel downloads only use URLs from PyPI JSON (never constructed). The one derived URL is the PEP 658 `<wheel url>.metadata`, fetched only when PyPI lists `core-metadata` for that wheel and checked against its sha256
3. No pip install simulation until OSV data is available
4. All network operations are **timeouts after 60 seconds**
5. All downloaded wheels are verified (`.dist-info/METADATA` exists before parsing)

### What is NOT guaranteed

1. **Network availability:** PyPI, OSV may timeout or be unreachable
2. **Metadata completeness:** Old packages may have sparse or missing metadata
3. **Vulnerability coverage:** OSV finds *known* OSV records, not all vulnerabilities
4. **Resolver correctness:** pip solver may fail even if manifest is syntactically valid

---

## References

- [PyPI JSON API](https://warehouse.pypa.io/api-reference/json.html)
- [PEP 508 – Dependency specification](https://peps.python.org/pep-0508/)
- [PEP 566 – Metadata format](https://peps.python.org/pep-0566/)
- [OSV API documentation](https://google.github.io/osv.dev/api/)
