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
    CodeCategory,
    CodeList,
    CoverageFacet,
    DescriptiveFacet,
    DistributionFile,
    DistributionsFacet,
    ExternalResource,
    FairMetadataIR,
    IdentificationFacet,
    Identifier,
    MethodologyFacet,
    ProvenanceFacet,
    StructureFacet,
    TableStructure,
    TemporalRange,
    VariableField,
    VariableStats,
)
from dartfx.socrata.custom_fields import resolve_custom_fields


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


def _parse_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _parse_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        try:
            fval = float(val)
            return int(fval) if fval.is_integer() else None
        except (TypeError, ValueError):
            return None


def _iso_ts(val: Any) -> str | None:
    if isinstance(val, (int, float)):
        return datetime.fromtimestamp(float(val), tz=UTC).isoformat()
    return None


class SocrataCrosswalkReader(SpecReader):
    """Plugin ``SpecReader`` converting a ``SocrataDataset`` or Socrata view JSON dict into ``FairMetadataIR``."""

    spec_id = "socrata"
    supported_versions = ("2.1",)

    def read(self, source: Any, **options: Any) -> FairMetadataIR:
        """Read a ``SocrataDataset`` or Socrata view metadata dict into ``FairMetadataIR``.

        Supported options:
            - ``include_computed`` (bool, default ``False``): Include Socrata hidden/computed system columns.
            - ``include_stats`` (bool, default ``True``): Extract column ``cachedContents`` statistics.
            - ``include_codes`` (bool, default ``True``): Extract ``cachedContents.top`` entries as code lists.
            - ``max_codes`` (int, default ``20``): Maximum ``top`` categories per variable.
        """
        include_computed = bool(options.get("include_computed", False))
        include_stats = bool(options.get("include_stats", True))
        include_codes = bool(options.get("include_codes", True))
        max_codes = int(options.get("max_codes", 20))

        host: str | None = None
        server_publishers: list[str] = []
        server_spatial: list[str] = []
        fair_meta: dict[str, list[Any]] = {}

        if hasattr(source, "data") and hasattr(source, "server"):
            raw = dict(source.data)
            host = getattr(source.server, "host", None)
            server_publishers = list(getattr(source.server, "publisher", None) or [])
            server_spatial = list(getattr(source.server, "spatial", None) or [])
            if hasattr(source, "get_fair_metadata"):
                fair_meta = source.get_fair_metadata()
        elif isinstance(source, dict):
            raw = source
            host = raw.get("_host")
            custom_fields = (raw.get("metadata") or {}).get("custom_fields")
            if isinstance(custom_fields, dict) and custom_fields:
                resolved, _unmapped = resolve_custom_fields(custom_fields)
                fair_meta = dict(resolved)
        else:
            raise TypeError(f"Unsupported Socrata source type: {type(source).__name__}")

        ds_id = str(raw.get("id") or "dataset")
        landing = f"https://{host}/d/{ds_id}" if host else None
        csv_url = f"https://{host}/api/views/{ds_id}/rows.csv?accessType=DOWNLOAD" if host else None

        # Identifiers
        identifiers: list[Identifier] = [
            Identifier(value=str(item.value), scheme="alternate")
            for item in fair_meta.get("alternate_identifier", [])
            if getattr(item, "value", None)
        ]

        # License & access rights (native first, SKOS custom fields fallback)
        lic_obj = raw.get("license") or {}
        lic_url = lic_obj.get("termsLink") if isinstance(lic_obj, dict) else None
        lic_name = lic_obj.get("name") if isinstance(lic_obj, dict) else None
        license_val: str | None = str(lic_url or lic_name) if (lic_url or lic_name) else None
        if not license_val and fair_meta.get("license"):
            lic_item = fair_meta["license"][0]
            license_val = str(lic_item.normalized_value or lic_item.value)

        access_rights: str | None = None
        if fair_meta.get("access_rights"):
            access_rights = str(fair_meta["access_rights"][0].value)
        elif fair_meta.get("rights_statement"):
            access_rights = str(fair_meta["rights_statement"][0].value)

        # Agents: creators, publishers, contact points
        creators: list[Agent] = []
        if attr := raw.get("attribution"):
            creators.append(Agent(name=str(attr), role="creator", url=raw.get("attributionLink")))
        elif isinstance(raw.get("owner"), dict) and raw["owner"].get("displayName"):
            creators.append(Agent(name=str(raw["owner"]["displayName"]), role="creator"))

        publishers: list[Agent] = []
        seen_pub: set[str] = set()
        for pub_item in fair_meta.get("publisher_unit", []):
            name = str(pub_item.value)
            if name not in seen_pub:
                seen_pub.add(name)
                publishers.append(Agent(name=name, role="publisher"))
        for pub_name in server_publishers:
            if pub_name not in seen_pub:
                seen_pub.add(pub_name)
                publishers.append(Agent(name=str(pub_name), role="publisher"))
        if not publishers and host:
            publishers.append(Agent(name=host, role="publisher", url=f"https://{host}"))

        contact_points: list[Agent] = []
        contact_name = str(fair_meta["contact_name"][0].value) if fair_meta.get("contact_name") else None
        contact_email = str(fair_meta["contact_email"][0].value) if fair_meta.get("contact_email") else None
        if contact_name or contact_email:
            contact_points.append(
                Agent(
                    name=contact_name or contact_email or "Contact",
                    email=contact_email,
                    role="contact",
                )
            )

        # Coverage: spatial & temporal
        spatial_names: list[str] = []
        seen_spatial: set[str] = set()
        for sp in server_spatial:
            if sp not in seen_spatial:
                seen_spatial.add(sp)
                spatial_names.append(str(sp))
        for cid in ("spatial_coverage", "geographic_unit"):
            for item in fair_meta.get(cid, []):
                val = str(item.value)
                if val not in seen_spatial:
                    seen_spatial.add(val)
                    spatial_names.append(val)

        temporal: list[TemporalRange] = []
        for item in fair_meta.get("temporal_coverage", []):
            val = str(item.value).strip()
            if not val:
                continue
            if "/" in val:
                start_s, end_s = val.split("/", 1)
                temporal.append(TemporalRange(start=start_s.strip() or None, end=end_s.strip() or None))
            else:
                temporal.append(TemporalRange(start=val))

        # Languages, methodology, external resources
        languages = [str(item.value) for item in fair_meta.get("language", []) if getattr(item, "value", None)]
        methodology_text = str(fair_meta["methodology"][0].value) if fair_meta.get("methodology") else None

        external_resources: list[ExternalResource] = []
        for cid, rtype in (("program_url", "homepage"), ("documentation_url", "documentation")):
            for item in fair_meta.get(cid, []):
                url = str(item.value)
                if url.startswith(("http://", "https://")):
                    external_resources.append(
                        ExternalResource(
                            title=str(getattr(item, "source_field", rtype)),
                            resource_type=rtype,
                            url=url,
                        )
                    )

        # Distributions & structure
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
        codelists: dict[str, CodeList] = {}
        for idx, col in enumerate(raw.get("columns") or []):
            if not isinstance(col, dict):
                continue
            fname = str(col.get("fieldName") or col.get("name") or f"col_{idx + 1}")
            flags = col.get("flags") or []
            if not include_computed and (fname.startswith(":") or "hidden" in flags):
                continue

            stats: VariableStats | None = None
            codelist_id: str | None = None
            cc = col.get("cachedContents")
            if isinstance(cc, dict):
                if include_stats:
                    min_val = _parse_float(cc.get("smallest"))
                    max_val = _parse_float(cc.get("largest"))
                    mean_val = _parse_float(cc.get("average"))
                    valid_cnt = _parse_int(cc.get("non_null"))
                    null_cnt = _parse_int(cc.get("null"))
                    if any(x is not None for x in (min_val, max_val, mean_val, valid_cnt, null_cnt)):
                        stats = VariableStats(
                            min_val=min_val,
                            max_val=max_val,
                            mean=mean_val,
                            valid_count=valid_cnt,
                            missing_count=null_cnt,
                        )

                top_entries = cc.get("top")
                if include_codes and isinstance(top_entries, list) and top_entries:
                    cats: list[CodeCategory] = []
                    for entry in top_entries[:max_codes]:
                        if not isinstance(entry, dict) or "item" not in entry:
                            continue
                        item_val = str(entry["item"])
                        cats.append(
                            CodeCategory(
                                value=item_val,
                                label=item_val,
                                frequency=_parse_int(entry.get("count")),
                            )
                        )
                    if cats:
                        cl_id = f"CL_{fname}"
                        codelists[cl_id] = CodeList(id=cl_id, name=fname, categories=cats)
                        codelist_id = cl_id

            variables.append(
                VariableField(
                    id=str(col.get("id") or fname),
                    name=fname,
                    label=col.get("name"),
                    description=col.get("description"),
                    file_id="F1",
                    data_type=_socrata_dtype(col.get("dataTypeName")),
                    codelist_id=codelist_id,
                    stats=stats,
                )
            )

        date_created = _iso_ts(raw.get("createdAt"))
        if not date_created and fair_meta.get("date_issued"):
            issued = fair_meta["date_issued"][0]
            date_created = str(issued.normalized_value or issued.value)

        return FairMetadataIR(
            identification=IdentificationFacet(
                id=ds_id,
                identifiers=identifiers,
                landing_page=landing,
            ),
            descriptive=DescriptiveFacet(
                title=raw.get("name") or ds_id,
                abstract=raw.get("description"),
                keywords=[str(t) for t in (raw.get("tags") or []) if t],
                themes=[str(raw["category"])] if raw.get("category") else [],
                languages=languages,
            ),
            agents=AgentsFacet(
                creators=creators,
                publishers=publishers,
                contact_points=contact_points,
            ),
            coverage=CoverageFacet(
                temporal=temporal,
                spatial_names=spatial_names,
            ),
            access_and_rights=AccessAndRightsFacet(
                license=license_val,
                license_name=str(lic_name) if lic_name else None,
                access_rights=access_rights,
            ),
            methodology=MethodologyFacet(sampling=methodology_text),
            distributions=DistributionsFacet(
                files=files,
                external_resources=external_resources,
            ),
            structure=StructureFacet(tables=tables, variables=variables),
            codelists=codelists,
            provenance=ProvenanceFacet(
                source_spec="socrata",
                source_version="2.1",
                date_created=date_created,
                date_modified=_iso_ts(raw.get("rowsUpdatedAt") or raw.get("viewLastModified")),
            ),
        )
