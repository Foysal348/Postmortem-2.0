"""
Task 19.3: honest conflicts and wheels (R4.3, R2.13), plus the force-remove body cap.

- R4.3: a conflict is "assumed" when either side is at an Assumed version, and the
  record names the side. Reproductions from docs/reviews/round3: unpinned flask next
  to werkzeug==0.14.1 (judge C, B1) and unpinned pandas next to numpy==1.21.0
  (judge A, W4), with fake lookups (no network).
- R2.13: a pinned version whose PyPI file list has no wheel for the target is flagged
  on the organ (target_wheel False); the status is unchanged; a release with no wheel
  at all stays Unknown "No wheel found on PyPI" and is not flagged twice.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import httpx
import pytest
from packaging.version import Version

from app.cache import Cache
from app.graph import build_declared_graph, detect_conflicts, expand_declared_graph, mark_conflicts
from app.metadata import _parse_requires_dist, recover_metadata
from app.models import Conflict, Evidence, EvidenceSource, MetadataResult, NodeStatus, ParsedRequirement
from app.report import assumed_conflict_text, export_report
from app.surgery.suggest import suggest_cure
from app.surgery.versions import ReleaseInfo, VersionIndex, VersionsUnavailable, pinned_target_wheel
from app.visual import VISUAL_LANGUAGE, node_classes, node_no_wheel
from tests.unit.test_api import api_factory, make_handler  # noqa: F401  (api_factory is a fixture)
from tests.unit.test_report import NOW as REPORT_NOW
from tests.unit.test_report import ev, make_payload

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def req(name: str, spec: str = "") -> ParsedRequirement:
    return ParsedRequirement(canonical_name=name, specifier=spec, pinned=spec.startswith("=="),
                             raw_line=f"{name}{spec}", line_number=1)


class FakePyPI:
    """Release lists and Requires-Dist per (name, version); target_wheel per pinned release."""

    def __init__(self, releases, deps, no_target_wheel=frozenset()):
        self.releases, self.deps, self.no_target_wheel = releases, deps, no_target_wheel

    async def versions(self, name: str) -> VersionIndex:
        if name not in self.releases:
            raise VersionsUnavailable("not found on PyPI")
        rel = {Version(v): ReleaseInfo(version=Version(v), target_wheel=True, has_wheel=True, yanked=False)
               for v in self.releases[name]}
        return VersionIndex(package=name, releases=rel, url=f"https://pypi.org/simple/{name}/", fetched_at=NOW)

    async def metadata(self, r: ParsedRequirement) -> MetadataResult:
        version = r.specifier.removeprefix("==")
        url = f"https://pypi.org/pypi/{r.canonical_name}/{version}/json"
        evidence = Evidence(source=EvidenceSource.PYPI_JSON, url=url, fetched_at=NOW)
        return MetadataResult(
            package_name=r.canonical_name, version=version,
            dependencies=_parse_requires_dist(self.deps.get((r.canonical_name, version), []), r.canonical_name,
                                              EvidenceSource.PYPI_JSON, url, NOW),
            evidence=evidence,
            target_wheel=(r.canonical_name, version) not in self.no_target_wheel,
            target_wheel_evidence=evidence,
        )


FLASK = FakePyPI({"flask": ["0.12.4", "3.1.0"]},
                 {("flask", "3.1.0"): ["Werkzeug>=3.1"], ("flask", "0.12.4"): ["Werkzeug>=0.7"]})
PANDAS = FakePyPI({"pandas": ["1.3.0", "2.3.2"]},
                  {("pandas", "2.3.2"): ["numpy>=1.26.0"], ("pandas", "1.3.0"): ["numpy>=1.17.3"]},
                  no_target_wheel={("numpy", "1.21.0")})


async def _graph(pypi, roots):
    dg = await expand_declared_graph(roots, pypi.metadata, pypi.versions)
    conflicts = detect_conflicts(dg)
    mark_conflicts(dg, conflicts)
    return dg, conflicts


# --- R4.3: the assumed side ----------------------------------------------------------


async def test_flask_unpinned_next_to_werkzeug_pin_is_an_assumed_requirer_conflict():
    """Judge C, B1: flask is assumed at 3.1.0, which declares Werkzeug>=3.1."""
    dg, conflicts = await _graph(FLASK, [req("flask"), req("werkzeug", "==0.14.1")])
    assert dg.node("flask").assumed_version == Version("3.1.0")
    [c] = conflicts
    assert (c.requirer, c.required, c.specifier, c.pinned_version) == ("flask", "werkzeug", ">=3.1", Version("0.14.1"))
    assert c.assumed is True and c.assumed_side == "requirer" and c.requirer_version == Version("3.1.0")
    # Status rules are unchanged: both ends show the conflict, the pinned end stays pinned.
    assert dg.node("werkzeug").status == NodeStatus.CONFLICT and dg.node("werkzeug").pinned
    assert c.model_dump(mode="json")["assumed_side"] == "requirer"
    assert c.model_dump(mode="json")["requirer_version"] == "3.1.0"


async def test_pandas_unpinned_next_to_numpy_pin_is_an_assumed_requirer_conflict():
    """Judge A, W4: pandas assumed at 2.3.2 declares numpy>=1.26.0; numpy==1.21.0 is pinned."""
    dg, conflicts = await _graph(PANDAS, [req("pandas"), req("numpy", "==1.21.0")])
    [c] = conflicts
    assert (c.requirer, c.required, c.pinned_version) == ("pandas", "numpy", Version("1.21.0"))
    assert c.assumed_side == "requirer" and c.requirer_version == Version("2.3.2")
    # R2.13 on the same patient: numpy 1.21.0 has no wheel for the target; status unchanged.
    numpy = dg.node("numpy")
    assert numpy.target_wheel is False and numpy.status == NodeStatus.CONFLICT
    assert numpy.target_wheel_evidence.url == "https://pypi.org/pypi/numpy/1.21.0/json"
    assert dg.node("pandas").target_wheel is None  # Assumed versions are chosen with a target wheel


async def test_assumed_on_both_sides_and_pinned_on_both_sides():
    pypi = FakePyPI({"a": ["1.0"], "b": ["1.0"]}, {("a", "1.0"): ["b>=2"]})
    _, [both] = await _graph(pypi, [req("a"), req("b")])
    assert both.assumed_side == "both" and both.assumed is True
    pinned = FakePyPI({}, {("a", "1.0"): ["b>=2"]})
    _, [none] = await _graph(pinned, [req("a", "==1.0"), req("b", "==1.0")])
    assert none.assumed is False and none.assumed_side is None and none.requirer_version == Version("1.0")


def test_conflict_model_keeps_old_constructors_and_one_meaning():
    evidence = Evidence(source=EvidenceSource.PYPI_JSON, url=None, fetched_at=NOW)
    base = dict(requirer="a", required="b", specifier=">=2", pinned_version="1.0", evidence=evidence)
    assert Conflict(**base).assumed_side is None
    assert Conflict(**base, assumed=True).assumed_side == "required"  # meaning before R4.3
    assert Conflict(**base, assumed_side="requirer").assumed is True


def test_report_names_the_assumed_side():
    evidence = Evidence(source=EvidenceSource.PYPI_JSON, url=None, fetched_at=NOW)
    c = Conflict(requirer="pandas", required="numpy", specifier=">=1.26.0", pinned_version="1.21.0",
                 evidence=evidence, assumed_side="requirer", requirer_version="2.3.2")
    assert assumed_conflict_text(c) == ("yes: the requirer is at an assumed version (pandas 2.3.2): "
                                        "pip may pick an older pandas that accepts numpy 1.21.0")
    both = c.model_copy(update={"assumed_side": "both"})
    assert assumed_conflict_text(both).startswith(
        "yes: the required package is at an assumed version (numpy 1.21.0): pip may pick another numpy; "
        "the requirer is at an assumed version (pandas 2.3.2)")
    assert assumed_conflict_text(c.model_copy(update={"assumed_side": None, "assumed": False})) == "no"


def _report_payload():
    payload = make_payload()
    payload["conflicts"][0].update(assumed_side="requirer", requirer_version="2.19.0")
    requests = next(n for n in payload["nodes"] if n["id"] == "requests")
    requests.update(version_source="assumed-latest", assumed_spec="")
    urllib3 = next(n for n in payload["nodes"] if n["id"] == "urllib3")
    urllib3.update(target_wheel=False, target_wheel_evidence=ev("pypi-json", "https://pypi.org/pypi/urllib3/1.24.1/json"))
    return payload


def test_report_markdown_and_json_carry_the_side_and_the_missing_wheel():
    md, js = export_report(_report_payload(), None, REPORT_NOW)
    conflicts = md[md.index("## Conflicts"):md.index("## Known OSV findings")]
    assert ("yes: the requirer is at an assumed version (requests 2.19.0): pip may pick an older requests "
            "that accepts urllib3 1.24.1") in conflicts
    organs = md[md.index("## Organs"):md.index("## Conflicts")]
    assert "| vulnerable; no wheel for the target |" in organs
    assert "- No wheel for the target: pip cannot install urllib3 1.24.1 there. File list: `pypi-json` " \
           "<https://pypi.org/pypi/urllib3/1.24.1/json>" in organs
    assert "markupsafe 1.0 there" not in organs  # Unknown without target_wheel: not flagged
    data = json.loads(js)
    assert data["conflicts"][0]["assumed_side"] == "requirer" and data["conflicts"][0]["assumed"] is True
    urllib3 = next(o for o in data["organs"] if o["id"] == "urllib3")
    assert urllib3["target_wheel"] is False
    assert urllib3["target_wheel_evidence"]["url"] == "https://pypi.org/pypi/urllib3/1.24.1/json"


async def test_suggest_says_the_constraint_comes_from_an_assumed_version():
    dg, conflicts = await _graph(PANDAS, [req("pandas"), req("numpy", "==1.21.0")])
    numpy = VersionIndex(package="numpy", url="https://pypi.org/simple/numpy/", fetched_at=NOW, releases={
        Version(v): ReleaseInfo(version=Version(v), target_wheel=v != "1.21.0", has_wheel=True, yanked=False)
        for v in ("1.21.0", "1.26.4", "2.2.6")})
    out = suggest_cure(dg, conflicts, {"numpy": numpy, "pandas": await PANDAS.versions("pandas")})
    [reason] = [r for r in out["reasons"] if r["package"] == "numpy"]
    assert reason["operation"] == {"kind": "set_pin", "package": "numpy", "new_spec": "==2.2.6"}
    assert ("The constraint comes only from an assumed version (pandas 2.3.2, not pinned): pip may pick an "
            "older pandas that accepts numpy 1.21.0, so this change may not be needed.") in reason["reason"]
    assert any(n.startswith("numpy: instead of moving numpy, you can Set pin on pandas to an older release")
               for n in out["notes"])


async def test_suggest_reason_for_a_pinned_requirer_has_no_assumed_caveat():
    pinned = FakePyPI({}, {("requests", "2.19.0"): ["urllib3<1.24,>=1.21.1"]})
    dg, conflicts = await _graph(pinned, [req("requests", "==2.19.0"), req("urllib3", "==1.24.1")])
    index = VersionIndex(package="urllib3", releases={
        Version("1.23"): ReleaseInfo(version=Version("1.23"), target_wheel=True, has_wheel=True, yanked=False)})
    out = suggest_cure(dg, conflicts, {"urllib3": index, "requests": None})
    assert all("assumed" not in r["reason"] for r in out["reasons"])
    assert not any("instead of moving" in n for n in out["notes"])


# --- R2.13: no wheel for the target -------------------------------------------------

FILES = "https://files.pythonhosted.org/packages/aa/bb/"
NUMPY_1_21_0 = [  # wheels only for cp37-cp39, like the real release
    {"filename": f"numpy-1.21.0-{tag}.whl", "packagetype": "bdist_wheel", "requires_python": ">=3.7",
     "url": f"{FILES}numpy-1.21.0-{tag}.whl"}
    for tag in ("cp37-cp37m-manylinux_2_12_x86_64.manylinux2010_x86_64", "cp38-cp38-win_amd64",
                "cp39-cp39-manylinux_2_17_x86_64.manylinux2014_x86_64", "cp39-cp39-macosx_10_9_x86_64")
] + [{"filename": "numpy-1.21.0.zip", "packagetype": "sdist", "requires_python": ">=3.7",
      "url": f"{FILES}numpy-1.21.0.zip"}]


def test_pinned_target_wheel_reads_tags_and_requires_python():
    assert pinned_target_wheel(NUMPY_1_21_0) is False
    pure = [{"filename": "six-1.16.0-py2.py3-none-any.whl", "packagetype": "bdist_wheel", "requires_python": None}]
    assert pinned_target_wheel(pure) is True
    assert pinned_target_wheel([{**pure[0], "requires_python": "<3.12"}]) is False
    cp312 = [{"filename": "x-1.0-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl", "yanked": True}]
    assert pinned_target_wheel(cp312) is True  # an exact pin still installs a yanked file (PEP 592)
    assert pinned_target_wheel([{"filename": "markupsafe-1.0.tar.gz", "packagetype": "sdist"}]) is False
    assert pinned_target_wheel(None) is None


def _metadata_text(name: str, version: str) -> bytes:
    return f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n".encode()


def _release(name, version, urls, requires_dist=None):
    return {"info": {"name": name, "version": version, "requires_dist": requires_dist}, "urls": urls}


async def _recover(name, version, release, files=None):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == f"https://pypi.org/pypi/{name}/{version}/json":
            return httpx.Response(200, json=release)
        if files and url in files:
            return httpx.Response(200, content=files[url])
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await recover_metadata(req(name, f"=={version}"), Cache(db_path=":memory:"), client)


async def test_numpy_like_release_is_flagged_through_the_wheel_metadata_path():
    """requires_dist is null, so Stage 2 reads a PEP 658 .metadata file; the flag still comes along."""
    body = _metadata_text("numpy", "1.21.0")
    urls = [dict(u) for u in NUMPY_1_21_0]
    urls[0]["core-metadata"] = {"sha256": hashlib.sha256(body).hexdigest()}  # the wheel _pick_wheel reads
    result = await _recover("numpy", "1.21.0", _release("numpy", "1.21.0", urls),
                            files={urls[0]["url"] + ".metadata": body})
    assert result.error is None and result.evidence.source == EvidenceSource.WHEEL_METADATA
    assert result.target_wheel is False
    assert result.target_wheel_evidence.url == "https://pypi.org/pypi/numpy/1.21.0/json"
    assert result.target_wheel_evidence.source == EvidenceSource.PYPI_JSON


async def test_pure_python_wheel_is_not_flagged():
    urls = [{"filename": "six-1.16.0-py2.py3-none-any.whl", "packagetype": "bdist_wheel",
             "requires_python": ">=2.7", "url": f"{FILES}six-1.16.0-py2.py3-none-any.whl"}]
    result = await _recover("six", "1.16.0", _release("six", "1.16.0", urls, ["typing; python_version<'3'"]))
    assert result.error is None and result.target_wheel is True


async def test_sdist_only_stays_unknown_without_a_second_flag():
    urls = [{"filename": "MarkupSafe-1.0.tar.gz", "packagetype": "sdist", "url": f"{FILES}MarkupSafe-1.0.tar.gz"}]
    result = await _recover("markupsafe", "1.0", _release("markupsafe", "1.0", urls))
    assert result.error == "No wheel found on PyPI" and result.target_wheel is None

    def lookup(r):
        return result

    dg = build_declared_graph([req("markupsafe", "==1.0")], lookup)
    node = dg.node("markupsafe")
    assert node.status == NodeStatus.UNKNOWN and node.target_wheel is None
    assert not node_no_wheel(node.model_dump(mode="json"))


def test_no_wheel_marker_in_the_visual_language():
    marker = VISUAL_LANGUAGE["markers"]["no-wheel"]
    assert marker["classes"] == ["no-wheel"] and marker["label"] == "No wheel for the target"
    assert "pip cannot install" in marker["legend"] and "status is unchanged" in marker["legend"]
    node = {"id": "numpy", "status": "conflict", "target_wheel": False}
    assert node_classes(node) == ["node-conflict", "no-wheel"]
    assert node_classes({**node, "target_wheel": None}) == ["node-conflict"]
    assert node_classes({**node, "target_wheel": True}) == ["node-conflict"]


# --- force-remove body cap (task 19.2 follow-up) -------------------------------------


@pytest.fixture
async def api(api_factory):
    client, _ = api_factory(make_handler())
    async with client:
        yield client


async def test_force_remove_body_over_cap_is_413_and_a_normal_body_still_works(api):
    from app.main import MAX_FORCE_REMOVE_BODY_BYTES

    pid = (await api.post("/api/patients/sample")).json()["patient_id"]
    big = json.dumps({"package": "requests", "pad": "x" * MAX_FORCE_REMOVE_BODY_BYTES})
    res = await api.post(f"/api/patients/{pid}/force-remove", content=big,
                         headers={"content-type": "application/json"})
    assert res.status_code == 413
    ok = await api.post(f"/api/patients/{pid}/force-remove", json={"package": "urllib3"})
    assert ok.status_code == 200 and [i["package"] for i in ok.json()["impacted"]] == ["requests"]
    assert (await api.post(f"/api/patients/{pid}/force-remove", json={"package": "django"})).status_code == 404
    assert (await api.post(f"/api/patients/{pid}/force-remove", content=b"{not json")).status_code == 422
    assert (await api.post(f"/api/patients/{pid}/force-remove", content=b"[" * 900)).status_code == 422
