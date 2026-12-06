"""Tests for Socrata crosswalk plugin reader and mapping registration."""

from __future__ import annotations

from dartfx.crosswalk import CrosswalkEngine


def test_socrata_crosswalk_plugin_discovery_and_read() -> None:
    engine = CrosswalkEngine(load_plugins=True)
    assert "socrata" in engine.list_readers()

    view_json = {
        "_host": "data.sfgov.org",
        "id": "wg3w-h783",
        "name": "SF Police Incidents",
        "description": "Police incident reports.",
        "category": "Public Safety",
        "tags": ["crime", "police"],
        "attribution": "SFPD",
        "createdAt": 1700000000,
        "rowsUpdatedAt": 1705000000,
        "metadata": {
            "custom_fields": {
                "Department Metrics": {
                    "Publishing Department": "San Francisco Police Department",
                    "Contact Email": "open.data@sfpd.org",
                    "Geographic Coverage": "San Francisco, CA",
                    "Time Period": "2018-01-01/2025-12-31",
                    "Language": "en",
                    "Documentation URL": "https://data.sfgov.org/docs/police",
                }
            }
        },
        "columns": [
            {
                "id": "c1",
                "fieldName": "incident_id",
                "name": "Incident ID",
                "dataTypeName": "text",
                "cachedContents": {
                    "non_null": "1200",
                    "null": "5",
                    "top": [
                        {"item": "INC-001", "count": "10"},
                        {"item": "INC-002", "count": "8"},
                    ],
                },
            },
            {
                "id": "c2",
                "fieldName": "incident_year",
                "name": "Year",
                "dataTypeName": "number",
                "cachedContents": {
                    "smallest": "2018",
                    "largest": "2025",
                    "average": "2021.5",
                    "non_null": "1205",
                    "null": "0",
                },
            },
            {
                "id": "c_sys",
                "fieldName": ":@computed_region_jwn9_ihcz",
                "name": "Computed Region",
                "dataTypeName": "number",
                "flags": ["hidden"],
            },
        ],
    }

    ir = engine.read(view_json, "socrata")
    assert ir.identification.id == "wg3w-h783"
    assert ir.descriptive.title == "SF Police Incidents"
    # Hidden/computed column excluded by default
    assert [v.name for v in ir.structure.variables] == ["incident_id", "incident_year"]

    # SKOS custom fields extracted
    assert any(p.name == "San Francisco Police Department" for p in ir.agents.publishers)
    assert any(cp.email == "open.data@sfpd.org" for cp in ir.agents.contact_points)
    assert "San Francisco, CA" in ir.coverage.spatial_names
    assert ir.coverage.temporal
    assert ir.coverage.temporal[0].start == "2018-01-01"
    assert ir.coverage.temporal[0].end == "2025-12-31"
    assert "en" in ir.descriptive.languages
    assert any(r.url == "https://data.sfgov.org/docs/police" for r in ir.distributions.external_resources)

    # cachedContents statistics & top categories extracted
    v_id, v_year = ir.structure.variables
    assert v_id.stats is not None
    assert v_id.stats.valid_count == 1200
    assert v_id.stats.missing_count == 5
    assert v_id.codelist_id == "CL_incident_id"
    assert [c.value for c in ir.codelists["CL_incident_id"].categories] == ["INC-001", "INC-002"]
    assert ir.codelists["CL_incident_id"].categories[0].frequency == 10

    assert v_year.stats is not None
    assert v_year.stats.min_val == 2018.0
    assert v_year.stats.max_val == 2025.0
    assert v_year.stats.mean == 2021.5

    # Opt-in to computed columns
    ir_with_computed = engine.read(view_json, "socrata", include_computed=True)
    assert len(ir_with_computed.structure.variables) == 3

    # End-to-end conversions & assessment
    rep = engine.assess_instance(view_json, "socrata", "croissant@1.1")
    assert rep.fidelity_score > 0.5

    import importlib.util

    dcat_res = engine.convert(view_json, "socrata", "dcat")
    dcat_ttl = dcat_res.output.serialize(format="turtle")
    assert "SF Police Incidents" in dcat_ttl

    if importlib.util.find_spec("dartfx.croissant") is not None:
        cr_res = engine.convert(view_json, "socrata", "croissant@1.1")
        assert cr_res.output["conformsTo"] == "http://mlcommons.org/croissant/1.1"
        assert cr_res.output["rai:dataCollectionTimeFrame"] == "2018-01-01/2025-12-31"

    if importlib.util.find_spec("dartfx.fairschema") is not None:
        fs_res = engine.convert(view_json, "socrata", "fairschema", as_dict=True)
        assert fs_res.output["properties"]["incident_year"]["fair:statistics"]["max"] == 2025.0
        assert len(fs_res.output["properties"]["incident_id"]["oneOf"]) == 2
