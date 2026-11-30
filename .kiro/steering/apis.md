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
- If no wheel exists, fall back to first sdist in `urls` list
- `urls` may be empty for some old/abandoned releases

**Edge cases:**
- Some old packages (markupsafe 1.0, itsdangerous 0.24) are sdist-only → dependencies may be Unknown
- Flask 0.12.2 has empty `requires_dist` in PyPI JSON but actual dependencies in wheel METADATA
- Empty `urls` list is valid (no release files available)

---

## OSV (Open Source Vulnerabilities) API

### Batch Query Endpoint

**Endpoint:** `POST https://api.osv.dev/v1/querybatch`

Queries multiple packages for known vulnerabilities in a single request.

**Request shape:**
```json
{
  "queries": [
    {"package": {"purl": "pkg:pypi/package@1.2.3"}},
    {"package": {"purl": "pkg:pypi/other@2.0"}}
  ]
}
```

**Response shape:**
```json
{
  "results": [
    {
      "query": {"package": {"purl": "pkg:pypi/package@1.2.3"}},
      "vulns": [
        {
          "id": "GHSA-xxxx-yyyy-zzzz",
          "severity": "HIGH",
          "summary": "Brief description"
        },
        {
          "id": "CVE-2024-12345",
          "severity": "CRITICAL"
        }
      ]
    },
    {
      "query": {"package": {"purl": "pkg:pypi/other@2.0"}},
      "vulns": []
    }
  ]
}
```

**Key fields for PostMortem:**

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `results` | array | yes | One entry per query |
| `results[].query` | object | yes | Echo of the input query |
| `results[].vulns` | array | yes | Vulnerability records; may be empty |
| `vulns[].id` | string | yes | Unique ID (CVE, GHSA, etc.) |
| `vulns[].severity` | string | no | One of: `"CRITICAL"`, `"HIGH"`, `"MEDIUM"`, `"LOW"`, `"UNKNOWN"` |
| `vulns[].summary` | string | no | Human-readable description |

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
  ]
}
```

**Key fields for PostMortem:**

| Field | Type | Notes |
|-------|------|-------|
| `id` | string | Same as requested ID |
| `aliases` | array | Alternate IDs (e.g., CVE if original was GHSA) |
| `affected[].package.purl` | string | PURL of affected package |
| `affected[].ranges[].events` | array | `introduced` and `fixed` versions |
| `references` | array | Links to advisories, patches, etc. |

**Implementation notes:**
- OSV IDs can be `CVE-XXXX-XXXXX` or `GHSA-xxxx-yyyy-zzzz` or other schemes
- `aliases` list captures cross-references (e.g., CVE linking to GHSA)
- Batch query is **efficient** for checking many packages at once
- Detail endpoint provides vulnerability history and patch information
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
2. Wheel downloads only use URLs from PyPI JSON (never constructed)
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
