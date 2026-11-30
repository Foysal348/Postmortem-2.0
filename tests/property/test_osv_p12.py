"""
Property-based test for app/osv.py severity derivation (R5.3, R5.5, R5.6).

Feature: postmortem, Property 12: Severity is derived only from documented
fields with documented precedence. database_specific.severity if present, else
the CVSS v3 base score band, else "severity unknown" (never "critical"). The
severity source is exactly one of "database_specific.severity", "cvss", "none".
Noise in other fields (summary, details, affected[].ecosystem_specific, ...)
never changes the result.

The CVSS oracle below is an independent Decimal implementation of the CVSS v3.1
base score formula (spec section 7.1 and Appendix A Roundup), checked against
hand-verified vectors before it is trusted.

**Validates: Requirements 5.3, 5.5, 5.6**
"""

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Optional

import pytest
from hypothesis import given, settings, strategies as st

from app.osv import derive_severity

D = Decimal

# --- Independent CVSS v3.1 oracle -------------------------------------------

_AV = {"N": D("0.85"), "A": D("0.62"), "L": D("0.55"), "P": D("0.2")}
_AC = {"L": D("0.77"), "H": D("0.44")}
_PR_U = {"N": D("0.85"), "L": D("0.62"), "H": D("0.27")}
_PR_C = {"N": D("0.85"), "L": D("0.68"), "H": D("0.5")}
_UI = {"N": D("0.85"), "R": D("0.62")}
_CIA = {"H": D("0.56"), "L": D("0.22"), "N": D("0")}

_METRIC_VALUES = {
    "AV": list(_AV),
    "AC": list(_AC),
    "PR": list(_PR_U),
    "UI": list(_UI),
    "S": ["U", "C"],
    "C": list(_CIA),
    "I": list(_CIA),
    "A": list(_CIA),
}
_METRIC_ORDER = ["AV", "AC", "PR", "UI", "S", "C", "I", "A"]


def _oracle_roundup(value: Decimal) -> Decimal:
    five = value.quantize(D("0.00001"), rounding=ROUND_HALF_UP)
    return (five * 10).to_integral_value(rounding=ROUND_CEILING) / 10


def oracle_score(m: dict[str, str]) -> Decimal:
    changed = m["S"] == "C"
    iss = 1 - (1 - _CIA[m["C"]]) * (1 - _CIA[m["I"]]) * (1 - _CIA[m["A"]])
    if changed:
        impact = D("7.52") * (iss - D("0.029")) - D("3.25") * (iss - D("0.02")) ** 15
    else:
        impact = D("6.42") * iss
    pr = (_PR_C if changed else _PR_U)[m["PR"]]
    exploitability = D("8.22") * _AV[m["AV"]] * _AC[m["AC"]] * pr * _UI[m["UI"]]
    if impact <= 0:
        return D("0")
    total = impact + exploitability
    if changed:
        total = D("1.08") * total
    return _oracle_roundup(min(total, D("10")))


def oracle_band(score: Decimal) -> Optional[str]:
    if score < D("0.1"):
        return None
    if score <= D("3.9"):
        return "LOW"
    if score <= D("6.9"):
        return "MODERATE"
    if score <= D("8.9"):
        return "HIGH"
    return "CRITICAL"


def _vector(m: dict[str, str], prefix: str = "CVSS:3.1") -> str:
    return prefix + "".join(f"/{k}:{m[k]}" for k in _METRIC_ORDER)


def _parse(vector: str) -> dict[str, str]:
    return dict(p.split(":") for p in vector.split("/")[1:])


# Hand-checked against the FIRST CVSS v3.1 calculator / NVD.
_KNOWN = [
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", "9.8"),
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N", "7.5"),
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H", "10.0"),
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:C/C:L/I:L/A:N", "6.1"),
    ("CVSS:3.1/AV:L/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H", "7.8"),
    ("CVSS:3.1/AV:P/AC:H/PR:H/UI:R/S:U/C:L/I:N/A:N", "1.6"),
    ("CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:N/I:N/A:N", "0.0"),
]


@pytest.mark.parametrize("vector,expected", _KNOWN)
def test_oracle_matches_hand_checked_vectors(vector, expected):
    assert oracle_score(_parse(vector)) == D(expected)


# --- Generators --------------------------------------------------------------

_DB_LABELS = ["LOW", "MODERATE", "HIGH", "CRITICAL"]

_metrics = st.fixed_dictionaries(
    {k: st.sampled_from(v) for k, v in _METRIC_VALUES.items()}
)

# Each generated severity entry is (entry_dict, metrics_or_None). Metrics are
# set only for well-formed CVSS_V3 entries, which the oracle scores.
_valid_v3 = st.builds(
    lambda m, prefix: ({"type": "CVSS_V3", "score": _vector(m, prefix)}, m),
    _metrics,
    st.sampled_from(["CVSS:3.1", "CVSS:3.0"]),
)
_truncated_v3 = st.builds(
    lambda m, n: ({"type": "CVSS_V3", "score": _vector(m).rsplit("/", n)[0]}, None),
    _metrics,
    st.integers(min_value=1, max_value=8),
)
_bad_value_v3 = st.builds(
    lambda m, k: (
        {"type": "CVSS_V3", "score": _vector({**m, k: "X"})},
        None,
    ),
    _metrics,
    st.sampled_from(_METRIC_ORDER),
)
_garbage_v3 = st.builds(
    lambda s: ({"type": "CVSS_V3", "score": s}, None),
    st.one_of(
        st.text(max_size=40).filter(lambda s: not s.strip().startswith("CVSS:3")),
        st.sampled_from(["9.8", "critical", "CRITICAL", "", "HIGH"]),
        st.just(9.8),
        st.none(),
    ),
)
_v2 = st.builds(
    lambda av, c: ({"type": "CVSS_V2", "score": f"AV:{av}/AC:L/Au:N/C:{c}/I:C/A:C"}, None),
    st.sampled_from(["N", "A", "L"]),
    st.sampled_from(["N", "P", "C"]),
)
_v4 = st.builds(
    lambda av, vc: (
        {
            "type": "CVSS_V4",
            "score": f"CVSS:4.0/AV:{av}/AC:L/AT:N/PR:N/UI:N/VC:{vc}/VI:H/VA:H/SC:N/SI:N/SA:N",
        },
        None,
    ),
    st.sampled_from(["N", "A", "L", "P"]),
    st.sampled_from(["H", "L", "N"]),
)
_entry = st.one_of(_valid_v3, _truncated_v3, _bad_value_v3, _garbage_v3, _v2, _v4)

_db_specific = st.one_of(
    st.none(),  # key absent
    st.just({}),  # present but no severity
    st.sampled_from(_DB_LABELS).map(lambda s: {"severity": s}),
)

_noise_text = st.lists(
    st.sampled_from(["critical", "CRITICAL", "high", "severe", "low", "RCE", "safe", "x"]),
    max_size=6,
).map(" ".join)

_noise = st.fixed_dictionaries(
    {},
    optional={
        "summary": _noise_text,
        "details": _noise_text,
        "aliases": st.lists(st.sampled_from(["CVE-2018-1", "GHSA-aaaa-bbbb-cccc"]), max_size=2),
        "affected": st.lists(
            st.fixed_dictionaries(
                {
                    "package": st.just({"name": "requests", "ecosystem": "PyPI"}),
                    "ecosystem_specific": st.sampled_from(_DB_LABELS).map(
                        lambda s: {"severity": s}
                    ),
                    "database_specific": st.sampled_from(_DB_LABELS).map(
                        lambda s: {"severity": s, "cvss": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}
                    ),
                }
            ),
            max_size=2,
        ),
        "db_extra": st.fixed_dictionaries(
            {},
            optional={
                "github_reviewed": st.booleans(),
                "cwe_ids": st.lists(st.sampled_from(["CWE-79", "CWE-20"]), max_size=2),
                "nvd_severity": st.sampled_from(_DB_LABELS),
            },
        ),
    },
)


def _build(db: Optional[dict], entries: Optional[list], noise: dict) -> dict:
    record: dict = {"id": "GHSA-test-test-test"}
    for key in ("summary", "details", "aliases", "affected"):
        if key in noise:
            record[key] = noise[key]
    extra = noise.get("db_extra")
    if db is not None or extra:
        record["database_specific"] = {**(extra or {}), **(db or {})}
    if entries is not None:
        record["severity"] = [e for e, _ in entries]
    return record


def _expected(db: Optional[dict], entries: Optional[list]) -> tuple[str, str]:
    if db and "severity" in db:
        return db["severity"], "database_specific.severity"
    scores = [oracle_score(m) for _, m in (entries or []) if m is not None]
    if scores:
        band = oracle_band(max(scores))
        if band is not None:
            return band, "cvss"
    return "severity unknown", "none"


# --- Property ----------------------------------------------------------------

@settings(max_examples=500)
@given(
    db=_db_specific,
    entries=st.one_of(st.none(), st.lists(_entry, max_size=4)),
    noise_a=_noise,
    noise_b=_noise,
)
def test_p12_severity_from_documented_fields_only(db, entries, noise_a, noise_b):
    """Feature: postmortem, Property 12. **Validates: Requirements 5.3, 5.5, 5.6**"""
    expected = _expected(db, entries)
    got_a = derive_severity(_build(db, entries, noise_a))
    got_b = derive_severity(_build(db, entries, noise_b))

    # Documented precedence, oracle-checked (R5.3).
    assert got_a == expected
    # Noise fields never change the output (R5.6).
    assert got_b == got_a

    label, source = got_a
    assert source in {"database_specific.severity", "cvss", "none"}
    if source == "cvss":
        assert label in {"LOW", "MODERATE", "HIGH", "CRITICAL"}
    if source == "none":
        # R5.5: unknown is labelled as such, never critical.
        assert label == "severity unknown"
        assert label.upper() != "CRITICAL"
