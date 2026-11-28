from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

from dartfx.socrata import (
    SkosMappingRelation,
    SocrataDataset,
    SocrataServer,
    app,
    load_concept_scheme,
    load_server_profile,
    scan_server_custom_fields,
)
from dartfx.socrata.custom_fields import (
    ConceptSchemeHeader,
    CustomFieldSpec,
    ServerCustomFieldsProfile,
    save_server_profile,
    suggest_concept_mapping,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_fixture(host: str, dataset_id: str) -> dict[str, Any]:
    path = FIXTURES_DIR / host / f"{dataset_id}.json"
    return dict(json.loads(path.read_text(encoding="utf-8")))


def _make_dataset(host: str, dataset_id: str) -> SocrataDataset:
    payload = _load_fixture(host, dataset_id)
    server = SocrataServer(host=host)
    server.memory_cache[dataset_id] = payload
    return SocrataDataset(server=server, id=dataset_id)


def test_dataset_custom_fields_from_fixtures() -> None:
    nyc = _make_dataset("data.cityofnewyork.us", "vfnx-vebw")
    assert nyc.custom_fields["Update"]["Update Frequency"] == "Historical data"
    assert nyc.get_custom_field("Update", "Date Made Public") == "10/15/2019"
    assert nyc.get_custom_field("Dataset Information", "Agency") == "Other"
    assert nyc.get_custom_field("Missing", "Field") is None

    sf = _make_dataset("data.sf.gov", "vw6y-z8j6")
    assert sf.get_custom_field("Publishing Details", "Publishing frequency") == "Daily"
    assert sf.get_custom_field("Department Metrics", "Publishing Department") == "311"
    assert sf.get_custom_field("Internal Management", "Inventory ID") == "CSC-0004"


def test_load_concept_scheme() -> None:
    scheme = load_concept_scheme()
    assert scheme.concept_scheme.id == "socrata-fair-concepts"
    assert len(scheme.concepts) >= 18
    license_concept = scheme.get_concept("license")
    assert license_concept is not None
    assert license_concept.standard_mappings.dcat == "dct:license"
    assert license_concept.standard_mappings.cdif == "schema:license"
    assert license_concept.standard_mappings.croissant == "license"


def test_suggest_concept_mapping() -> None:
    scheme = load_concept_scheme()

    m_freq = suggest_concept_mapping("Update", "Update Frequency", scheme)
    assert m_freq is not None
    assert m_freq.concept == "update_frequency"
    assert m_freq.relation == SkosMappingRelation.EXACT_MATCH

    m_sf_freq = suggest_concept_mapping("Publishing Details", "Publishing frequency", scheme)
    assert m_sf_freq is not None
    assert m_sf_freq.concept == "update_frequency"

    m_cc_license = suggest_concept_mapping("Common Core", "License", scheme)
    assert m_cc_license is not None
    assert m_cc_license.concept == "license"
    assert m_cc_license.relation == SkosMappingRelation.EXACT_MATCH

    m_cc_temporal = suggest_concept_mapping("Common Core", "Temporal Applicability", scheme)
    assert m_cc_temporal is not None
    assert m_cc_temporal.concept == "temporal_coverage"

    m_inv = suggest_concept_mapping("Internal Management", "Inventory ID", scheme)
    assert m_inv is not None
    assert m_inv.concept == "alternate_identifier"


def test_scan_server_custom_fields_mocked() -> None:
    catalog_payload = {
        "resultSetSize": 2,
        "results": [
            {
                "resource": {"id": "abcd-1234"},
                "classification": {
                    "domain_metadata": [
                        {"key": "Publishing-Details_Publishing-frequency", "value": "Daily"},
                        {"key": "Department-Metrics_Publishing-Department", "value": "311"},
                    ]
                },
            },
            {
                "resource": {"id": "efgh-5678"},
                "classification": {
                    "domain_metadata": [
                        {"key": "Publishing-Details_Publishing-frequency", "value": "Monthly"},
                        {"key": "Common-Core_License", "value": "https://creativecommons.org/licenses/by/4.0/"},
                    ]
                },
            },
        ],
    }
    view_1 = {
        "metadata": {
            "custom_fields": {
                "Publishing Details": {"Publishing frequency": "Daily"},
                "Department Metrics": {"Publishing Department": "311"},
            }
        }
    }
    view_2 = {
        "metadata": {
            "custom_fields": {
                "Publishing Details": {"Publishing frequency": "Monthly"},
                "Common Core": {"License": "https://creativecommons.org/licenses/by/4.0/"},
            }
        }
    }

    def fake_get(url: str, timeout: float = 15.0) -> MagicMock:  # noqa: ARG001
        resp = MagicMock()
        resp.status_code = 200
        if "/api/catalog/v1" in url:
            resp.json.return_value = catalog_payload
        elif "/api/views/abcd-1234.json" in url:
            resp.json.return_value = view_1
        elif "/api/views/efgh-5678.json" in url:
            resp.json.return_value = view_2
        else:
            resp.status_code = 404
        return resp

    with patch("dartfx.socrata.custom_fields.requests.get", side_effect=fake_get):
        profile = scan_server_custom_fields("example.data.gov", sample_limit=10, max_view_fetches=5)

    assert profile.scan_error is None
    assert profile.sampled_datasets == 2
    assert profile.resolved_views == 2
    assert len(profile.custom_fields) == 3
    top_field = profile.custom_fields[0]
    assert top_field.section == "Publishing Details"
    assert top_field.field == "Publishing frequency"
    assert top_field.dataset_count == 2
    assert top_field.coverage_pct == 100.0
    assert top_field.mapping is not None
    assert top_field.mapping.concept == "update_frequency"


def test_scan_server_error_handling() -> None:
    import requests as req

    with patch("dartfx.socrata.custom_fields.requests.get", side_effect=req.ConnectionError("boom")):
        profile = scan_server_custom_fields("offline.example.org")
    assert profile.scan_error is not None
    assert "boom" in profile.scan_error
    assert profile.custom_fields == []


def test_save_and_load_server_profile_round_trip(tmp_path: Path) -> None:
    scheme = load_concept_scheme()
    profile = ServerCustomFieldsProfile(
        hostname="test.portal.org",
        concept_scheme=ConceptSchemeHeader(
            id=scheme.concept_scheme.id,
            uri=scheme.concept_scheme.uri,
            pref_label=scheme.concept_scheme.pref_label,
        ),
        sampled_datasets=10,
        resolved_views=1,
        custom_fields=[
            CustomFieldSpec(
                id="common-core-license",
                section="Common Core",
                field="License",
                catalog_key="Common-Core_License",
                pref_label="Common Core: License",
                dataset_count=10,
                coverage_pct=100.0,
                sample_values=["CC-BY-4.0"],
            )
        ],
    )
    saved = save_server_profile(profile, tmp_path)
    assert saved.is_file()
    loaded = load_server_profile("test.portal.org", profiles_dir=tmp_path)
    assert loaded is not None
    assert loaded.hostname == "test.portal.org"
    assert len(loaded.custom_fields) == 1
    assert loaded.custom_fields[0].field == "License"


def test_cli_custom_fields_concepts_and_show(tmp_path: Path) -> None:
    runner = CliRunner()
    res_concepts = runner.invoke(app, ["custom-fields", "concepts", "--json"])
    assert res_concepts.exit_code == 0
    data = json.loads(res_concepts.stdout)
    assert data["concept_scheme"]["id"] == "socrata-fair-concepts"

    scheme = load_concept_scheme()
    profile = ServerCustomFieldsProfile(
        hostname="cli.portal.org",
        concept_scheme=scheme.concept_scheme,
        sampled_datasets=5,
        resolved_views=1,
        custom_fields=[
            CustomFieldSpec(
                id="update-update-frequency",
                section="Update",
                field="Update Frequency",
                pref_label="Update: Update Frequency",
                dataset_count=5,
                coverage_pct=100.0,
            )
        ],
    )
    save_server_profile(profile, tmp_path)

    res_show = runner.invoke(
        app, ["custom-fields", "show", "cli.portal.org", "--profiles-dir", str(tmp_path), "--json"]
    )
    assert res_show.exit_code == 0
    shown = json.loads(res_show.stdout)
    assert shown["hostname"] == "cli.portal.org"
    assert shown["custom_fields"][0]["field"] == "Update Frequency"
