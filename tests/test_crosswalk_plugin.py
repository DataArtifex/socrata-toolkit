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
        "columns": [
            {"id": "c1", "fieldName": "incident_id", "name": "Incident ID", "dataTypeName": "text"},
            {"id": "c2", "fieldName": "incident_year", "name": "Year", "dataTypeName": "number"},
        ],
    }

    ir = engine.read(view_json, "socrata")
    assert ir.identification.id == "wg3w-h783"
    assert ir.descriptive.title == "SF Police Incidents"
    assert len(ir.structure.variables) == 2

    rep = engine.assess_instance(view_json, "socrata", "croissant@1.1")
    assert rep.fidelity_score > 0.5
