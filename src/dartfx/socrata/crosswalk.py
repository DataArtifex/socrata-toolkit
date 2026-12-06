"""Crosswalk plugin exposing Socrata datasets to ``dartfx-crosswalk``."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dartfx.crosswalk.base import SpecReader
from dartfx.crosswalk.ir.models import (
    AccessAndRightsFacet,
    Agent,
    AgentsFacet,
    DescriptiveFacet,
    DistributionFile,
    DistributionsFacet,
    FairMetadataIR,
    IdentificationFacet,
    ProvenanceFacet,
    StructureFacet,
    TableStructure,
    VariableField,
)


def get_socrata_mapping_path() -> Path:
    """Return the path to Socrata's declarative crosswalk YAML mapping."""
    return Path(__file__).parent / "data" / "socrata_crosswalk.yaml"


def _socrata_dtype(raw: str | None) -> Any:
    mapping = {
        "number": "number",
        "text": "string",
        "calendar_date": "datetime",
        "checkbox": "boolean",
    }
    return mapping.get((raw or "").strip().lower(), "string")


class SocrataCrosswalkReader(SpecReader):
    """Plugin ``SpecReader`` converting a ``SocrataDataset`` or Socrata view JSON dict into ``FairMetadataIR``."""

    spec_id = "socrata"
    supported_versions = ("2.1",)

    def read(self, source: Any, **options: Any) -> FairMetadataIR:
        """Read a ``SocrataDataset`` or Socrata view metadata dict into ``FairMetadataIR``."""
        _ = options
        host: str | None = None
        if hasattr(source, "data") and hasattr(source, "server"):
            raw = dict(source.data)
            host = getattr(source.server, "host", None)
        elif isinstance(source, dict):
            raw = source
            host = raw.get("_host")
        else:
            raise TypeError(f"Unsupported Socrata source type: {type(source).__name__}")

        ds_id = str(raw.get("id") or "dataset")
        landing = f"https://{host}/d/{ds_id}" if host else None
        csv_url = f"https://{host}/api/views/{ds_id}/rows.csv?accessType=DOWNLOAD" if host else None

        lic_obj = raw.get("license") or {}
        lic_url = lic_obj.get("termsLink") if isinstance(lic_obj, dict) else None
        lic_name = lic_obj.get("name") if isinstance(lic_obj, dict) else None

        creators: list[Agent] = []
        if attr := raw.get("attribution"):
            creators.append(Agent(name=str(attr), role="creator", url=raw.get("attributionLink")))

        files = [
            DistributionFile(
                id="F1",
                name=f"{ds_id}.csv",
                download_url=csv_url,
                media_type="text/csv",
            )
        ]
        tables = [TableStructure(id="F1", name=str(raw.get("name") or ds_id), file_id="F1")]

        variables: list[VariableField] = []
        for idx, col in enumerate(raw.get("columns") or []):
            if not isinstance(col, dict):
                continue
            fname = str(col.get("fieldName") or col.get("name") or f"col_{idx + 1}")
            variables.append(
                VariableField(
                    id=str(col.get("id") or fname),
                    name=fname,
                    label=col.get("name"),
                    description=col.get("description"),
                    file_id="F1",
                    data_type=_socrata_dtype(col.get("dataTypeName")),
                )
            )

        def _iso_ts(val: Any) -> str | None:
            if isinstance(val, (int, float)):
                return datetime.fromtimestamp(float(val), tz=UTC).isoformat()
            return None

        return FairMetadataIR(
            identification=IdentificationFacet(id=ds_id, landing_page=landing),
            descriptive=DescriptiveFacet(
                title=raw.get("name") or ds_id,
                abstract=raw.get("description"),
                keywords=[str(t) for t in (raw.get("tags") or []) if t],
                themes=[str(raw["category"])] if raw.get("category") else [],
            ),
            agents=AgentsFacet(creators=creators),
            access_and_rights=AccessAndRightsFacet(
                license=str(lic_url or lic_name) if (lic_url or lic_name) else None,
                license_name=str(lic_name) if lic_name else None,
            ),
            distributions=DistributionsFacet(files=files),
            structure=StructureFacet(tables=tables, variables=variables),
            provenance=ProvenanceFacet(
                source_spec="socrata",
                source_version="2.1",
                date_created=_iso_ts(raw.get("createdAt")),
                date_modified=_iso_ts(raw.get("rowsUpdatedAt") or raw.get("viewLastModified")),
            ),
        )
