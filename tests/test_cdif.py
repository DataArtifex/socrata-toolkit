import json

import pytest
from rdflib import Graph

from dartfx.cdif import (
    CdifDataDescriptionDataset,
    CdifDiscoveryDataset,
    XsdDataType,
    detect_profiles,
    load_cdif,
)
from dartfx.cdif.models.common import (
    CdifInstanceVariable,
    CdifKey,
    DataDownload,
    Statistics,
    WebAPI,
)
from dartfx.socrata import CdifGenerator, SocrataDataset, SocrataServer
from dartfx.socrata.cdif import resolve_serialization_flavor


def test_discovery_single_datasets(
    sfo_server: SocrataServer,
    sfo_dataset_311: SocrataDataset,
    sfo_dataset_police: SocrataDataset,
    nyc_server: SocrataServer,
    nyc_dataset_311: SocrataDataset,
) -> None:
    for srv, ds in [
        (sfo_server, sfo_dataset_311),
        (sfo_server, sfo_dataset_police),
        (nyc_server, nyc_dataset_311),
    ]:
        gen = CdifGenerator(server=srv)
        model = gen.build_discovery(ds)
        assert isinstance(model, CdifDiscoveryDataset)
        assert model.validate_conformance() == []
        assert model.id == ds.landing_page
        assert model.name == ds.name
        assert model.url == ds.landing_page
        assert model.subject_of is not None
        assert model.distribution is not None
        assert any(isinstance(d, DataDownload) for d in model.distribution)
        assert any(isinstance(d, WebAPI) for d in model.distribution)
        assert model.spatial_coverage is not None

        profiles = [p.key for p in detect_profiles(model)]
        assert "discovery" in profiles


def test_dataset_get_cdif_convenience(sfo_dataset_311: SocrataDataset) -> None:
    disc = sfo_dataset_311.get_cdif(profile="discovery")
    assert isinstance(disc, CdifDiscoveryDataset)
    assert disc.validate_conformance() == []

    dd = sfo_dataset_311.get_cdif(profile="data_description")
    assert isinstance(dd, CdifDataDescriptionDataset)
    assert dd.validate_conformance() == []

    with pytest.raises(ValueError, match="Unsupported CDIF profile"):
        sfo_dataset_311.get_cdif(profile="unknown")


def test_data_description_variables_pk_and_stats(
    sfo_server: SocrataServer,
    sfo_dataset_311: SocrataDataset,
) -> None:
    gen = CdifGenerator(server=sfo_server)
    model = gen.build_data_description(
        sfo_dataset_311,
        include_stats=True,
        include_codes=True,
        max_codes=5,
    )
    assert isinstance(model, CdifDataDescriptionDataset)
    assert model.validate_conformance() == []

    profiles = [p.key for p in detect_profiles(model)]
    assert "data_description" in profiles

    # Variables are CdifInstanceVariable instances with mapped physicalDataType
    assert isinstance(model.variable_measured, list)
    assert len(model.variable_measured) == sfo_dataset_311.get_variable_count()
    first_var = model.variable_measured[0]
    assert isinstance(first_var, CdifInstanceVariable)
    assert first_var.name == "CaseID"
    assert first_var.alternate_name == "service_request_id"
    assert first_var.property_id is None
    assert first_var.physical_data_type == [XsdDataType.DECIMAL]
    assert first_var.min_value == 240215
    assert first_var.max_value == 101001690764
    assert first_var.role == "UnitIdentifier"
    assert first_var.is_described_by_statistics_collection is not None

    # Primary key derived from rowIdentifierColumnId
    assert isinstance(model.has_primary_key, CdifKey)
    assert isinstance(model.has_primary_key.is_composed_of, list)
    assert len(model.has_primary_key.is_composed_of) == 1
    assert model.has_primary_key.is_composed_of[0].indexes is not None

    # Dataset-level rowCount statistic
    assert isinstance(model.statistics, list)
    assert len(model.statistics) == 1
    assert isinstance(model.statistics[0], Statistics)
    assert model.statistics[0].type_of_statistic == "rowCount"


@pytest.mark.parametrize(
    ("flavor", "expected_rdf_fmt"),
    [
        ("json", None),
        ("json-ld", None),
        ("ttl", "turtle"),
        ("turtle", "turtle"),
        ("xml", "xml"),
        ("n3", "n3"),
    ],
)
def test_serialization_flavors_single_and_multi(
    sfo_server: SocrataServer,
    sfo_dataset_311: SocrataDataset,
    sfo_dataset_police: SocrataDataset,
    flavor: str,
    expected_rdf_fmt: str | None,
) -> None:
    gen = CdifGenerator(server=sfo_server, datasets=[sfo_dataset_311, sfo_dataset_police])

    single_model = gen.build_discovery(sfo_dataset_311)
    single_out = gen.serialize(single_model, flavor=flavor)
    assert single_out.strip()

    multi_models = gen.get_models(profile="data_description", include_stats=True)
    multi_out = gen.serialize(multi_models, flavor=flavor)
    assert multi_out.strip()

    if expected_rdf_fmt is None:
        parsed_single = json.loads(single_out)
        assert parsed_single["@id"] == sfo_dataset_311.landing_page
        loaded = load_cdif(single_out)
        assert isinstance(loaded, CdifDiscoveryDataset)

        parsed_multi = json.loads(multi_out)
        assert "@graph" in parsed_multi
        assert len(parsed_multi["@graph"]) == 2
    else:
        g_single = Graph()
        g_single.parse(data=single_out, format=expected_rdf_fmt)
        assert len(g_single) > 0

        g_multi = Graph()
        g_multi.parse(data=multi_out, format=expected_rdf_fmt)
        assert len(g_multi) > 0


def test_search_results_to_cdif_discovery(sfo_server: SocrataServer) -> None:
    raw_search = sfo_server.search_datasets(q="cases", limit=5)
    gen = CdifGenerator(server=sfo_server)
    models = gen.build_from_search_results(raw_search)
    assert len(models) == 1
    model = models[0]
    assert isinstance(model, CdifDiscoveryDataset)
    assert model.validate_conformance() == []
    assert model.name == "311 Cases"
    assert model.id == "https://data.sf.gov/d/vw6y-z8j6"


def test_missing_license_falls_back_to_conditions_of_access(
    sfo_server: SocrataServer,
    sfo_dataset_311: SocrataDataset,
) -> None:
    no_license_data = dict(sfo_dataset_311.data)
    no_license_data.pop("license", None)
    no_license_data.pop("licenseId", None)

    ds_copy = SocrataDataset.model_construct(server=sfo_server, id=sfo_dataset_311.id)
    ds_copy._data = no_license_data

    gen = CdifGenerator(server=sfo_server)
    model = gen.build_discovery(ds_copy)
    assert model.license is None
    assert model.conditions_of_access is not None
    assert model.validate_conformance() == []


def test_invalid_flavor_raises() -> None:
    with pytest.raises(ValueError, match="Unsupported serialization flavor"):
        resolve_serialization_flavor("yaml")


def test_cdif_issue1_variables_timestamps_wkt_and_conforms_to(
    sfo_server: SocrataServer,
    sfo_dataset_311: SocrataDataset,
) -> None:
    """Verify Issue #1 fixes: variable @type, no bogus propertyID, UTC timestamps, WKT, and core+profile conformsTo."""
    gen = CdifGenerator(server=sfo_server)
    disc = gen.build_discovery(sfo_dataset_311)
    disc_dict = disc.to_jsonld_dict()

    # conformsTo includes both core/2.0 and discovery/2.0
    conforms = [c["@id"] for c in disc_dict["schema:subjectOf"]["dcterms:conformsTo"]]
    assert conforms == [
        "https://w3id.org/cdif/core/2.0",
        "https://w3id.org/cdif/discovery/2.0",
    ]

    # dateModified and datePublished include UTC timezone
    assert disc.date_modified is not None
    assert str(disc.date_modified).endswith("+00:00") or str(disc.date_modified).endswith("Z")
    if disc.date_published:
        assert str(disc.date_published).endswith("+00:00") or str(disc.date_published).endswith("Z")

    # Variables in Discovery use CdifInstanceVariable (PropertyValue + InstanceVariable), no propertyID
    assert isinstance(disc.variable_measured, list)
    first_var = disc_dict["schema:variableMeasured"][0]
    assert set(first_var["@type"]) == {"schema:PropertyValue", "cdi:InstanceVariable"}
    assert "schema:propertyID" not in first_var
    assert first_var["schema:name"] == "CaseID"
    assert first_var["schema:alternateName"] == "service_request_id"

    # Geometry column (point) uses geosparql:wktLiteral
    geom_vars = [
        v for v in disc.variable_measured if isinstance(v, CdifInstanceVariable) and v.alternate_name == "point_geom"
    ]
    if geom_vars:
        assert geom_vars[0].physical_data_type == ["geosparql:wktLiteral"]


def test_cdif_issue1_custom_fields_and_attachments(sfo_server: SocrataServer) -> None:
    """Verify custom_fields mapping (mapped targets + additionalProperty) and metadata.attachments -> relatedLink."""
    sfo_server.memory_cache["test-cf1"] = {
        "id": "test-cf1",
        "assetType": "dataset",
        "name": "Custom Fields Test",
        "rowsUpdatedAt": 1695825811,
        "grants": [{"type": "viewer", "flags": ["public"]}],
        "columns": [
            {
                "id": 1,
                "name": "Geom",
                "fieldName": "the_geom",
                "dataTypeName": "multipolygon",
                "renderTypeName": "multipolygon",
            },
        ],
        "metadata": {
            "custom_fields": {
                "Common Core": {
                    "Contact Name": "Jane Doe",
                    "Contact Email": "jane@example.org",
                    "Update Frequency": "Daily",
                    "Temporal Applicability": "2020-01-01/2023-07-29",
                    "Publisher": "Department of Health",
                    "Bureau Code": "009:00",
                }
            },
            "attachments": [
                {"assetId": "att-123", "filename": "data_dictionary.pdf", "name": "Data Dictionary"},
            ],
        },
    }
    ds = SocrataDataset(server=sfo_server, id="test-cf1")

    gen = CdifGenerator(server=sfo_server)
    disc = gen.build_discovery(ds)
    assert disc.date_modified == "2023-09-27T14:43:31+00:00"
    assert disc.temporal_coverage == ["2020-01-01/2023-07-29"]
    assert disc.publisher is not None
    assert isinstance(disc.publisher, list)
    assert getattr(disc.publisher[0], "name", None) == "Department of Health"
    assert disc.provider is not None
    assert disc.related_link is not None
    assert isinstance(disc.related_link, list)
    target = disc.related_link[0].target
    assert target is not None
    assert not isinstance(target, list)
    assert "att-123" in str(target.url_template)

    disc_dict = disc.to_jsonld_dict()
    assert disc_dict["dcterms:accrualPeriodicity"] == "Daily"
    assert disc_dict["schema:contactPoint"]["schema:email"] == "jane@example.org"
    assert disc_dict["schema:contactPoint"]["schema:name"] == "Jane Doe"
    assert disc_dict["schema:additionalProperty"] == [
        {
            "@type": ["schema:PropertyValue"],
            "schema:name": "Common Core: Bureau Code",
            "schema:value": "009:00",
        }
    ]
    assert disc_dict["schema:variableMeasured"][0]["cdif:physicalDataType"] == ["geosparql:wktLiteral"]


def test_cdif_issue2_csv_export_url_and_non_tabular_assets(
    sfo_server: SocrataServer,
    sfo_dataset_311: SocrataDataset,
) -> None:
    """Verify Issue #2: rows.csv?accessType=DOWNLOAD, soda_csv_url, and file/href assets."""
    assert sfo_dataset_311.csv_download_url == "https://data.sf.gov/api/views/vw6y-z8j6/rows.csv?accessType=DOWNLOAD"
    assert sfo_dataset_311.soda_csv_url == "https://data.sf.gov/resource/vw6y-z8j6.csv"

    # file asset
    sfo_server.memory_cache["22bv-uv6r"] = {
        "id": "22bv-uv6r",
        "assetType": "file",
        "name": "Chicago XML File",
        "rowsUpdatedAt": 1695825811,
        "grants": [{"type": "viewer", "flags": ["public"]}],
        "blobFilename": "export.xml",
        "blobMimeType": "application/xml",
        "blobFileSize": 1024,
    }
    file_ds = SocrataDataset(server=sfo_server, id="22bv-uv6r")
    gen = CdifGenerator(server=sfo_server)
    file_disc = gen.build_discovery(file_ds)
    assert file_disc.variable_measured is None
    assert isinstance(file_disc.distribution, list)
    assert len(file_disc.distribution) == 1
    assert isinstance(file_disc.distribution[0], DataDownload)
    assert file_disc.distribution[0].content_url == "https://data.sf.gov/download/22bv-uv6r/application%2Fxml"
    assert file_disc.distribution[0].encoding_format == ["application/xml"]
    assert file_disc.distribution[0].content_size == "1024"

    with pytest.raises(ValueError, match="tabular dataset"):
        gen.build_data_description(file_ds)

    # href asset
    sfo_server.memory_cache["9s6b-5q8a"] = {
        "id": "9s6b-5q8a",
        "assetType": "href",
        "name": "External Link Asset",
        "rowsUpdatedAt": 1695825811,
        "grants": [{"type": "viewer", "flags": ["public"]}],
        "metadata": {
            "additionalAccessPoints": [
                {
                    "title": "External GeoJSON",
                    "description": "Hosted externally",
                    "urls": {"application/geo+json": "https://example.org/data.geojson"},
                }
            ]
        },
    }
    href_ds = SocrataDataset(server=sfo_server, id="9s6b-5q8a")
    href_disc = gen.build_discovery(href_ds)
    assert href_disc.variable_measured is None
    assert isinstance(href_disc.distribution, list)
    assert len(href_disc.distribution) == 1
    assert isinstance(href_disc.distribution[0], DataDownload)
    assert href_disc.distribution[0].content_url == "https://example.org/data.geojson"
    assert href_disc.distribution[0].encoding_format == ["application/geo+json"]


def test_cdif_issue3_portal_level_keywords_and_spatial_marked(
    sfo_server: SocrataServer,
    sfo_dataset_311: SocrataDataset,
) -> None:
    """Verify Issue #3: portal-level domains and geocoverage are explicitly marked."""
    gen = CdifGenerator(server=sfo_server)
    disc = gen.build_discovery(sfo_dataset_311)
    disc_dict = disc.to_jsonld_dict()

    # Portal domains are DefinedTerm with schema:about == "portal-level value"
    portal_kws = [
        kw
        for kw in disc_dict["schema:keywords"]
        if isinstance(kw, dict) and kw.get("schema:about") == "portal-level value"
    ]
    assert {kw["schema:name"] for kw in portal_kws} == set(sfo_server.domains)

    # Dataset category and tags remain unmarked
    unmarked_strings = [kw for kw in disc_dict["schema:keywords"] if isinstance(kw, str)]
    assert len(unmarked_strings) > 0

    # Portal spatialCoverage Place carries schema:description == "portal-level value"
    assert disc_dict["schema:spatialCoverage"][0]["schema:description"] == "portal-level value"
