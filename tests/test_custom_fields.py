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
    if not path.is_file():
        path = FIXTURES_DIR / f"{dataset_id}.json"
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


def test_normalizers() -> None:
    from dartfx.socrata import normalize_frequency, normalize_iso_date, normalize_license_uri

    assert normalize_iso_date("10/15/2019") == "2019-10-15"
    assert normalize_iso_date("2024-03-01T12:00:00Z") == "2024-03-01"
    assert normalize_iso_date("not-a-date") is None

    assert normalize_frequency("Daily") == "http://purl.org/cld/freq/daily"
    assert normalize_frequency("R/P1M") == "http://purl.org/cld/freq/monthly"
    assert normalize_frequency("Historical data") == "http://purl.org/cld/freq/completelyIrregular"
    assert normalize_frequency("unknown-cadence") is None

    assert normalize_license_uri("https://creativecommons.org/licenses/by/4.0/") == (
        "https://creativecommons.org/licenses/by/4.0/"
    )
    assert normalize_license_uri("CC BY 4.0") == "https://creativecommons.org/licenses/by/4.0/"
    assert normalize_license_uri("Public Domain") == "https://creativecommons.org/publicdomain/mark/1.0/"
    assert normalize_license_uri("Custom Portal Terms") is None


def test_resolve_custom_fields_and_fair_metadata() -> None:
    nyc = _make_dataset("data.cityofnewyork.us", "vfnx-vebw")
    fair_nyc = nyc.get_fair_metadata()
    assert fair_nyc["update_frequency"][0].value == "Historical data"
    assert fair_nyc["update_frequency"][0].normalized_value == "http://purl.org/cld/freq/completelyIrregular"
    assert fair_nyc["date_issued"][0].normalized_value == "2019-10-15"
    assert fair_nyc["publisher_unit"][0].value == "Other"
    assert fair_nyc["methodology"][0].value == "2018 Central Park Squirrel Census"

    sf = _make_dataset("data.sfgov.org", "vw6y-z8j6")
    fair_sf = sf.get_fair_metadata()
    assert fair_sf["update_frequency"][0].value == "Daily"
    assert fair_sf["update_frequency"][0].normalized_value == "http://purl.org/cld/freq/daily"
    assert fair_sf["data_change_frequency"][0].value == "Multiple times per hour"
    assert fair_sf["publisher_unit"][0].value == "311"
    assert fair_sf["alternate_identifier"][0].value == "CSC-0004"


def _make_common_core_dataset() -> SocrataDataset:
    server = SocrataServer(host="data.cdc.gov")
    server.memory_cache["cc-test1"] = {
        "id": "cc-test1",
        "assetType": "dataset",
        "name": "Common Core Test Dataset",
        "description": "Synthetic dataset with DCAT-US Common Core custom fields.",
        "columns": [
            {
                "id": 1,
                "name": "ID",
                "fieldName": "id",
                "dataTypeName": "text",
                "renderTypeName": "text",
            }
        ],
        "metadata": {
            "custom_fields": {
                "Common Core": {
                    "License": "https://creativecommons.org/publicdomain/zero/1.0/",
                    "Access Level": "public",
                    "Contact Name": "Data Steward",
                    "Contact Email": "steward@example.gov",
                    "Publisher": "Example Health Agency",
                    "Update Frequency": "R/P1M",
                    "Temporal Applicability": "2020-01-01/2024-12-31",
                    "Spatial": "United States",
                    "Issued": "2024-05-01",
                    "Language": "en-US",
                    "Homepage": "https://example.gov/program",
                    "Described By": "https://example.gov/dictionary.pdf",
                    "Program Code": "009:020",
                },
                "Internal": {"Custom Tag": "alpha"},
            }
        },
    }
    return SocrataDataset(server=server, id="cc-test1")


def test_fair_exporters_enrichment(tests_dir: Path) -> None:
    from lxml import etree as ET

    from dartfx.socrata import CdifGenerator, DcatGenerator, DcatProfile

    ds = _make_common_core_dataset()

    # 1. CDIF Discovery
    cdif_gen = CdifGenerator(server=ds.server, datasets=[ds])
    cdif_model = cdif_gen.build_discovery(ds)
    assert cdif_model.validate_conformance() == []
    cdif_json = json.loads(cdif_model.to_jsonld())
    lic_val = cdif_json["schema:license"]
    lic_obj = lic_val[0] if isinstance(lic_val, list) else lic_val
    assert lic_obj["schema:url"] == "https://creativecommons.org/publicdomain/zero/1.0/"
    assert cdif_json["schema:datePublished"] == "2024-05-01"
    assert cdif_json["schema:inLanguage"] == "en-US"
    assert cdif_json["schema:temporalCoverage"] == ["2020-01-01/2024-12-31"]
    assert cdif_json["dcterms:accrualPeriodicity"] == "R/P1M"
    assert any(p.get("schema:name") == "Internal: Custom Tag" for p in cdif_json.get("schema:additionalProperty", []))

    # 2. DCAT (W3C / US)
    dcat_gen = DcatGenerator(server=ds.server, datasets=[ds], profile=DcatProfile.US)
    ttl = dcat_gen.get_graph().serialize(format="turtle")
    assert "https://creativecommons.org/publicdomain/zero/1.0/" in ttl
    assert "http://purl.org/cld/freq/monthly" in ttl
    assert "Example Health Agency" in ttl
    assert "2024-05-01" in ttl

    # 3. ML Croissant
    croissant = ds.get_croissant()
    assert croissant.license == ["https://creativecommons.org/publicdomain/zero/1.0/"]
    assert croissant.date_published is not None
    assert croissant.date_published.strftime("%Y-%m-%d") == "2024-05-01"

    # 4. DDI-Codebook 2.5 (including XSD schema validation)
    ddi_xml = ds.get_ddi_codebook()
    xml_schema = ET.XMLSchema(ET.parse(str(tests_dir / "ddi_2_5_1/schemas/codebook.xsd")))
    xml_doc = ET.fromstring(ddi_xml.encode("utf-8"))
    xml_schema.assertValid(xml_doc)
    assert "<producer>Example Health Agency</producer>" in ddi_xml
    assert '<distDate date="2024-05-01">2024-05-01</distDate>' in ddi_xml
    assert "<frequenc>R/P1M</frequenc>" in ddi_xml
    assert "<conditions>https://creativecommons.org/publicdomain/zero/1.0/</conditions>" in ddi_xml


def test_render_concept_scheme_turtle() -> None:
    from rdflib import Graph, Namespace, URIRef
    from rdflib.namespace import RDF, SKOS

    from dartfx.socrata import render_concept_scheme_turtle

    ttl = render_concept_scheme_turtle()
    g = Graph().parse(data=ttl, format="turtle")
    scheme_uri = URIRef("https://w3id.org/hvdnet/socrata/concepts/")
    assert (scheme_uri, RDF.type, SKOS.ConceptScheme) in g
    assert (URIRef("https://w3id.org/hvdnet/socrata/datatypes/"), RDF.type, SKOS.ConceptScheme) in g
    assert (URIRef("https://w3id.org/hvdnet/socrata/asset-types/"), RDF.type, SKOS.ConceptScheme) in g
    assert (URIRef("https://w3id.org/hvdnet/socrata/fields/"), RDF.type, SKOS.ConceptScheme) in g
    assert (URIRef("https://w3id.org/hvdnet/socrata/concepts/license"), RDF.type, SKOS.Concept) in g
    assert (URIRef("https://w3id.org/hvdnet/socrata/datatypes/calendar_date"), RDF.type, SKOS.Concept) in g
    assert (URIRef("https://w3id.org/hvdnet/socrata/asset-types/dataset"), RDF.type, SKOS.Concept) in g
    assert (
        URIRef("https://w3id.org/hvdnet/socrata/fields/license"),
        SKOS.closeMatch,
        URIRef("https://w3id.org/hvdnet/socrata/concepts/license"),
    ) in g
    assert (URIRef("https://w3id.org/hvdnet/socrata/concepts/rights_and_access"), SKOS.topConceptOf, scheme_uri) in g

    runner = CliRunner()
    res = runner.invoke(app, ["custom-fields", "concepts", "--ttl"])
    assert res.exit_code == 0
    assert "skos:ConceptScheme" in res.stdout
    assert Namespace("https://w3id.org/hvdnet/socrata/concepts/").license in g.subjects()
