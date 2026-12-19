from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import quote

from markdownify import markdownify
from rdflib import Graph, URIRef

from dartfx.cdif import CdifDataDescriptionDataset, CdifDiscoveryDataset, XsdDataType
from dartfx.cdif.models._base import CdifBaseModel, _compact_curie
from dartfx.cdif.models.common import (
    Action,
    AdditionalProperty,
    CatalogRecord,
    Category,
    CategoryStatistics,
    CdifInstanceVariable,
    CdifKey,
    ComponentPosition,
    ContactPoint,
    DataCatalog,
    DataDownload,
    DefinedTerm,
    EntryPoint,
    Identifier,
    LinkRole,
    ObjectReference,
    Organization,
    Place,
    Reference,
    Statistics,
    StatisticsCollection,
    WebAPI,
)
from dartfx.cdif.namespaces import CDIF_PREFIXES

from .custom_fields import ResolvedFairField, resolve_custom_fields
from .socrata import SocrataDataset, SocrataServer, SocrataVariable

CDIF_CORE_PROFILE_URI = "https://w3id.org/cdif/core/2.0"
CDIF_DISCOVERY_PROFILE_URI = "https://w3id.org/cdif/discovery/2.0"
CDIF_DATA_DESCRIPTION_PROFILE_URI = "https://w3id.org/cdif/data_description/2.0"

SOCRATA_GEOMETRY_TYPES: frozenset[str] = frozenset(
    {
        "point",
        "polygon",
        "line",
        "multipolygon",
        "multipoint",
        "multiline",
    }
)

SOCRATA_TO_XSD_TYPE: dict[str, XsdDataType] = {
    "number": XsdDataType.DECIMAL,
    "money": XsdDataType.DECIMAL,
    "percent": XsdDataType.DECIMAL,
    "stars": XsdDataType.DECIMAL,
    "calendar_date": XsdDataType.DATE_TIME,
    "date": XsdDataType.DATE,
    "checkbox": XsdDataType.BOOLEAN,
    "boolean": XsdDataType.BOOLEAN,
    "flag": XsdDataType.BOOLEAN,
    "url": XsdDataType.ANY_URI,
    "text": XsdDataType.STRING,
    "location": XsdDataType.STRING,
    "phone": XsdDataType.STRING,
    "email": XsdDataType.STRING,
    "html": XsdDataType.STRING,
    "document": XsdDataType.STRING,
    "photo": XsdDataType.STRING,
}

_ISO8601_TEMPORAL_RE = re.compile(
    r"^\d{4}(?:-\d{2}(?:-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?)?)?"
    r"(?:/\d{4}(?:-\d{2}(?:-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?)?)?)?$"
)


def _resolve_physical_data_type(socrata_type: str) -> XsdDataType | str:
    """Map a Socrata column ``dataTypeName`` to an XSD datatype or GeoSPARQL WKT literal."""
    normalized = (socrata_type or "").strip().lower()
    if normalized in SOCRATA_GEOMETRY_TYPES:
        return "geosparql:wktLiteral"
    return SOCRATA_TO_XSD_TYPE.get(normalized, XsdDataType.STRING)


_FLAVOR_MAP: dict[str, tuple[str, str]] = {
    "json": ("json", "json"),
    "json-ld": ("json-ld", "jsonld"),
    "jsonld": ("json-ld", "jsonld"),
    "ttl": ("turtle", "ttl"),
    "turtle": ("turtle", "ttl"),
    "xml": ("pretty-xml", "xml"),
    "rdf": ("pretty-xml", "xml"),
    "pretty-xml": ("pretty-xml", "xml"),
    "n3": ("n3", "n3"),
    "nt": ("nt", "nt"),
}


def resolve_serialization_flavor(flavor: str | None, default: str = "json-ld") -> tuple[str, str]:
    """Normalize a CLI/API serialization flavor into ``(target_format, file_extension)``.

    Args:
        flavor: Requested serialization flavor (e.g. ``'json'``, ``'json-ld'``, ``'ttl'``, ``'xml'``, ``'n3'``).
        default: Default flavor when ``flavor`` is ``None``.

    Returns:
        Tuple of ``(target_format, file_extension)``.
    """
    key = (flavor or default).strip().lower()
    if key not in _FLAVOR_MAP:
        supported = ", ".join(["json", "json-ld", "ttl", "xml", "n3"])
        raise ValueError(f"Unsupported serialization flavor '{flavor}'. Supported: {supported}")
    return _FLAVOR_MAP[key]


def _typed[M: CdifBaseModel](model: M) -> M:
    """Populate ``rdf_types_jsonld`` from ``model.rdf_type`` so nested JSON-LD blocks emit ``@type``."""
    raw_type = model.rdf_type
    if raw_type is not None and model.rdf_types_jsonld is None:
        if isinstance(raw_type, (list, tuple, set)):
            model.rdf_types_jsonld = [_compact_curie(t) for t in raw_type]
        elif isinstance(raw_type, (str, URIRef)):
            model.rdf_types_jsonld = [_compact_curie(raw_type)]
    return model


def _clean_description(raw: str | None) -> str | None:
    """Convert Socrata HTML descriptions into clean Markdown text."""
    if not raw:
        return None
    cleaned = markdownify(raw).strip()
    return cleaned or None


def _parse_numeric(value: Any) -> int | float | None:
    """Safely parse numeric strings/numbers from Socrata cachedContents."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            if "." in text or "e" in text.lower():
                return float(text)
            return int(text)
        except ValueError:
            try:
                return float(text)
            except ValueError:
                return None
    return None


def _parse_int(value: Any) -> int | None:
    """Safely parse integer strings/values."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (ValueError, TypeError):
        return None


def _dedupe_strings(values: Sequence[str | None]) -> list[str]:
    """Deduplicate non-empty strings while preserving order."""
    seen: set[str] = set()
    result: list[str] = []
    for item in values:
        if not item:
            continue
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


class CdifGenerator:
    """Generate CDIF Discovery and Data Description metadata for Socrata datasets."""

    server: SocrataServer
    datasets: list[SocrataDataset]

    def __init__(self, server: SocrataServer, datasets: list[SocrataDataset | str] | None = None):
        """Initialize the CDIF generator.

        Args:
            server: The Socrata server to generate metadata for.
            datasets: Optional list of SocrataDataset instances or dataset ID strings.
        """
        self.server = server
        self.datasets = []
        if datasets:
            self.add_datasets(datasets)

    def add_dataset(self, dataset: SocrataDataset | str) -> None:
        """Add a dataset to the generator."""
        self.add_datasets([dataset])

    def add_datasets(self, datasets: list[SocrataDataset | str]) -> None:
        """Add multiple datasets to the generator."""
        for item in datasets:
            if isinstance(item, SocrataDataset):
                self.datasets.append(item)
            elif isinstance(item, str):
                self.datasets.append(SocrataDataset(server=self.server, id=item))
            else:
                raise ValueError(f"Unexpected dataset type: {type(item)}")

    def _build_publisher_org(self, host: str | None = None) -> Organization:
        """Build the publisher/provider schema:Organization from portal registry metadata."""
        target_host = host or self.server.host
        if target_host == self.server.host and self.server.custodian:
            custodian = self.server.custodian
            name = str(custodian.get("name") or self.server.name or target_host)
            ror = custodian.get("ror")
            url = custodian.get("url")
            identifier = f"https://ror.org/{ror}" if ror else None
            return _typed(
                Organization(
                    id=identifier or (str(url) if url else f"https://{target_host}"),
                    name=name,
                    identifier=identifier,
                    same_as=str(url) if url else None,
                )
            )
        if target_host == self.server.host and self.server.publisher:
            pub_name = self.server.publisher[0]
            return _typed(
                Organization(
                    id=f"https://{target_host}",
                    name=pub_name,
                    same_as=f"https://{target_host}",
                )
            )
        return _typed(
            Organization(
                id=f"https://{target_host}",
                name=target_host,
                same_as=f"https://{target_host}",
            )
        )

    def _build_spatial_coverage(self, dataset_places: list[Place] | None = None) -> list[Place] | None:
        """Build schema:spatialCoverage Place entries from dataset and portal geocoverage metadata."""
        places: list[Place] = list(dataset_places or [])
        geocov = self.server.geocoverage
        if not geocov:
            if self.server.spatial:
                places.append(_typed(Place(name=self.server.spatial[0], description="portal-level value")))
            return places or None
        description = geocov.get("description")
        geonames = [str(g) for g in (geocov.get("geonames") or []) if g]
        if description or geonames:
            places.append(
                _typed(
                    Place(
                        name=str(description) if description else None,
                        identifier=geonames if geonames else None,
                        description="portal-level value",
                    )
                )
            )
        return places or None

    def _build_distributions(
        self,
        name: str,
        csv_url: str,
        api_url: str,
        foundry_url: str,
        terms_of_service: str,
    ) -> list[DataDownload | WebAPI]:
        """Build schema:DataDownload (CSV export) and schema:WebAPI (SODA JSON API) distributions."""
        download = _typed(
            DataDownload(
                name=f"{name} (CSV)",
                description="Full dataset download in CSV format via Socrata export endpoint.",
                content_url=csv_url,
                encoding_format=["text/csv"],
            )
        )
        entry_point = _typed(
            EntryPoint(
                name="Socrata Open Data API (SODA) JSON Endpoint",
                url_template=api_url,
                http_method="GET",
                content_type="application/json",
                encoding_format="application/json",
            )
        )
        action = _typed(
            Action(
                name="Query Dataset Records",
                target=entry_point,
            )
        )
        web_api = _typed(
            WebAPI(
                service_type="Socrata Open Data API (SODA)",
                terms_of_service=terms_of_service,
                documentation=foundry_url,
                potential_action=[action],
            )
        )
        return [download, web_api]

    def _build_asset_distributions(
        self,
        dataset: SocrataDataset,
        terms_of_service: str,
    ) -> list[DataDownload | WebAPI]:
        """Build distributions appropriate for tabular datasets, uploaded files, and external hrefs."""
        if dataset.is_tabular:
            return self._build_distributions(
                name=dataset.name,
                csv_url=dataset.csv_download_url,
                api_url=dataset.api_endpoint_url,
                foundry_url=dataset.api_foundry_url,
                terms_of_service=terms_of_service,
            )

        distributions: list[DataDownload | WebAPI] = []
        if dataset.asset_type == "file" and dataset.file_download_url:
            distributions.append(
                _typed(
                    DataDownload(
                        name=dataset.blob_filename or dataset.name,
                        content_url=dataset.file_download_url,
                        encoding_format=[dataset.blob_mime_type] if dataset.blob_mime_type else None,
                        content_size=str(dataset.blob_file_size) if dataset.blob_file_size is not None else None,
                    )
                )
            )
        elif dataset.asset_type == "href":
            for ap in dataset.additional_access_points:
                ap_title = ap.get("title")
                ap_desc = ap.get("description")
                urls = ap.get("urls")
                if not isinstance(urls, dict):
                    continue
                for media_or_label, url in urls.items():
                    if not isinstance(url, str) or not url.strip():
                        continue
                    label_str = str(media_or_label).strip()
                    enc = [label_str] if "/" in label_str else None
                    distributions.append(
                        _typed(
                            DataDownload(
                                name=str(ap_title) if ap_title else (label_str or dataset.name),
                                description=str(ap_desc) if ap_desc else None,
                                content_url=url.strip(),
                                encoding_format=enc,
                            )
                        )
                    )
        return distributions

    def _build_catalog_record(
        self,
        landing_page: str,
        profile_uri: str,
        date_modified: str,
        host: str | None = None,
    ) -> CatalogRecord:
        """Build the required schema:subjectOf dcat:CatalogRecord declaring CDIF conformance."""
        target_host = host or self.server.host
        catalog_name = self.server.name if target_host == self.server.host and self.server.name else target_host
        catalog_url = f"https://{target_host}"
        data_catalog = _typed(
            DataCatalog(
                id=catalog_url,
                name=catalog_name,
                url=catalog_url,
            )
        )
        conforms_uris = _dedupe_strings([CDIF_CORE_PROFILE_URI, profile_uri])
        return _typed(
            CatalogRecord(
                id=f"{landing_page}#metadata",
                additional_type=[ObjectReference(id="dcat:CatalogRecord")],
                about=ObjectReference(id=landing_page),
                conforms_to=[ObjectReference(id=uri) for uri in conforms_uris],
                included_in_data_catalog=[data_catalog],
                sd_date_published=date_modified,
            )
        )

    def _resolve_license_or_access(
        self,
        dataset: SocrataDataset,
        cf_mapped: dict[str, Any] | None = None,
    ) -> tuple[list[Reference | ObjectReference | str] | None, str | None, str]:
        """Resolve schema:license or schema:conditionsOfAccess plus WebAPI termsOfService."""
        if dataset.license_link:
            label = dataset.license_name or dataset.license_id or "Dataset License"
            lic_ref: list[Reference | ObjectReference | str] = [_typed(Reference(name=label, url=dataset.license_link))]
            return lic_ref, None, dataset.license_link
        if dataset.license_name or dataset.license_id:
            label = dataset.license_name or dataset.license_id or "Dataset License"
            return [label], None, label

        cf_license: ResolvedFairField | None = (cf_mapped or {}).get("license_resolved")
        if cf_license is not None:
            if cf_license.normalized_value and cf_license.normalized_value.startswith(("http://", "https://")):
                lic_cf: list[Reference | ObjectReference | str] = [
                    _typed(Reference(name=cf_license.value, url=cf_license.normalized_value))
                ]
                return lic_cf, None, cf_license.normalized_value
            return [cf_license.value], None, cf_license.value

        cf_access: ResolvedFairField | None = (cf_mapped or {}).get("access_resolved")
        if cf_access is not None:
            return None, cf_access.value, self.server.host_url

        grants = dataset.data.get("grants")
        is_public = False
        if isinstance(grants, list):
            for grant in grants:
                if isinstance(grant, dict) and "public" in (grant.get("flags") or []):
                    is_public = True
                    break
        if is_public:
            access_note = f"Public read access via {self.server.host_url}; no explicit license specified."
        else:
            access_note = f"Access conditions governed by portal terms at {self.server.host_url}."
        return None, access_note, self.server.host_url

    def _build_keywords(self, dataset: SocrataDataset) -> list[DefinedTerm | str] | None:
        """Combine Socrata tags, category, and marked portal domains into CDIF schema:keywords."""
        items: list[DefinedTerm | str] = []
        seen: set[str] = set()
        if dataset.category:
            seen.add(dataset.category)
            items.append(_typed(DefinedTerm(name=dataset.category)))
        for kw in _dedupe_strings(list(dataset.tags or [])):
            if kw not in seen:
                seen.add(kw)
                items.append(kw)
        for domain in _dedupe_strings(list(self.server.domains or [])):
            if domain not in seen:
                seen.add(domain)
                items.append(_typed(DefinedTerm(name=domain, about="portal-level value")))
        return items or None

    def _extract_custom_fields(
        self,
        dataset: SocrataDataset,
    ) -> dict[str, Any]:
        """Extract mapped and unmapped metadata from ``metadata.custom_fields`` via SKOS concept resolution."""
        custom_fields = dataset.custom_fields
        if not custom_fields:
            return {}

        resolved, unmapped = resolve_custom_fields(
            custom_fields,
            profile=self.server.custom_fields_profile,
        )

        accrual_periodicity: str | None = None
        for cid in ("update_frequency", "data_change_frequency"):
            if resolved.get(cid):
                accrual_periodicity = resolved[cid][0].value
                break

        temporal_coverage: list[str] = [
            f.value for f in resolved.get("temporal_coverage", []) if _ISO8601_TEMPORAL_RE.match(f.value)
        ]

        contact_name = resolved["contact_name"][0].value if resolved.get("contact_name") else None
        contact_email = resolved["contact_email"][0].value if resolved.get("contact_email") else None
        contact_phone = resolved["contact_phone"][0].value if resolved.get("contact_phone") else None

        publisher_name = resolved["publisher_unit"][0].value if resolved.get("publisher_unit") else None

        dataset_places: list[Place] = []
        seen_places: set[str] = set()
        for cid in ("spatial_coverage", "geographic_unit"):
            for item in resolved.get(cid, []):
                if item.value not in seen_places:
                    seen_places.add(item.value)
                    dataset_places.append(_typed(Place(name=item.value)))

        license_resolved = resolved["license"][0] if resolved.get("license") else None
        access_resolved = (
            resolved["access_rights"][0]
            if resolved.get("access_rights")
            else (resolved["rights_statement"][0] if resolved.get("rights_statement") else None)
        )
        date_issued = (
            resolved["date_issued"][0].normalized_value
            if resolved.get("date_issued") and resolved["date_issued"][0].normalized_value
            else None
        )
        language = resolved["language"][0].value if resolved.get("language") else None
        methodology = resolved["methodology"][0].value if resolved.get("methodology") else None
        alternate_identifiers = [f.value for f in resolved.get("alternate_identifier", [])]

        related_links: list[LinkRole] = []
        for cid, rel in (("program_url", "homepage"), ("documentation_url", "documentation")):
            for item in resolved.get(cid, []):
                if item.value.startswith(("http://", "https://")):
                    related_links.append(
                        _typed(
                            LinkRole(
                                link_relationship=rel,
                                target=_typed(
                                    EntryPoint(
                                        name=item.source_field,
                                        url_template=item.value,
                                    )
                                ),
                            )
                        )
                    )

        additional_properties: list[AdditionalProperty] = [
            _typed(AdditionalProperty(name=f"{sec}: {fld}", value=val)) for sec, fld, val in unmapped
        ]
        # Preserve resolved concepts without a dedicated CDIF target (e.g. bureau_code, program_code, notes, collection)
        for cid in ("bureau_code", "program_code", "collection", "notes"):
            for item in resolved.get(cid, []):
                additional_properties.append(
                    _typed(AdditionalProperty(name=f"{item.source_section}: {item.source_field}", value=item.value))
                )

        contact_point: ContactPoint | None = None
        if contact_email or contact_name or contact_phone:
            cp_kwargs: dict[str, Any] = {}
            if contact_email:
                cp_kwargs["email"] = contact_email
            if contact_name:
                cp_kwargs["schema:name"] = contact_name
            if contact_phone:
                cp_kwargs["schema:telephone"] = contact_phone
            contact_point = _typed(ContactPoint(**cp_kwargs))

        return {
            "accrual_periodicity": accrual_periodicity,
            "temporal_coverage": temporal_coverage or None,
            "contact_point": contact_point,
            "publisher_name": publisher_name,
            "dataset_places": dataset_places,
            "license_resolved": license_resolved,
            "access_resolved": access_resolved,
            "date_issued": date_issued,
            "language": language,
            "methodology": methodology,
            "alternate_identifiers": alternate_identifiers or None,
            "related_links": related_links or None,
            "additional_properties": additional_properties or None,
        }

    def _build_attachments_links(self, dataset: SocrataDataset) -> list[LinkRole] | None:
        """Map ``metadata.attachments`` to ``schema:relatedLink`` ``LinkRole`` entries."""
        links: list[LinkRole] = []
        for att in dataset.attachments:
            filename = att.get("filename") or att.get("name")
            asset_id = att.get("assetId") or att.get("blobId")
            if not asset_id:
                continue
            url = f"https://{self.server.host}/api/views/{dataset.id}/files/{asset_id}"
            if filename:
                url += f"?download=true&filename={quote(str(filename), safe='')}"
            links.append(
                _typed(
                    LinkRole(
                        link_relationship="documentation",
                        target=_typed(
                            EntryPoint(
                                name=str(att.get("name") or filename or asset_id),
                                url_template=url,
                            )
                        ),
                    )
                )
            )
        return links or None

    def _build_dataset_common_kwargs(
        self,
        dataset: SocrataDataset,
        profile_uri: str,
    ) -> dict[str, Any]:
        """Build common Core + Discovery fields shared by Discovery and Data Description models."""
        dt_modified = dataset.rows_updated_at or dataset.view_last_modified or dataset.created_at
        date_modified = dt_modified.isoformat() if dt_modified else datetime.now(UTC).isoformat()
        date_published = dataset.publication_date.isoformat() if dataset.publication_date else None

        cf_mapped = self._extract_custom_fields(dataset)
        if not date_published and cf_mapped.get("date_issued"):
            date_published = cf_mapped["date_issued"]

        license_val, access_val, tos_val = self._resolve_license_or_access(dataset, cf_mapped=cf_mapped)
        portal_org = self._build_publisher_org()

        publisher_org = (
            _typed(Organization(name=cf_mapped["publisher_name"])) if cf_mapped.get("publisher_name") else portal_org
        )

        merged_links: list[LinkRole] = []
        if att_links := self._build_attachments_links(dataset):
            merged_links.extend(att_links)
        if cf_links := cf_mapped.get("related_links"):
            merged_links.extend(cf_links)

        creator_val: list[Organization] | None = None
        if dataset.attribution:
            creator_val = [
                _typed(
                    Organization(
                        name=dataset.attribution,
                        same_as=dataset.attribution_link,
                    )
                )
            ]

        kwargs: dict[str, Any] = {
            "id": dataset.landing_page,
            "name": dataset.name,
            "description": _clean_description(dataset.description),
            "identifier": _typed(
                Identifier(
                    property_id="socrata",
                    value=dataset.id,
                    url=dataset.landing_page,
                )
            ),
            "date_modified": date_modified,
            "date_published": date_published,
            "license": license_val,
            "conditions_of_access": access_val,
            "url": dataset.landing_page,
            "distribution": self._build_asset_distributions(dataset, terms_of_service=tos_val) or None,
            "related_link": merged_links or None,
            "in_language": cf_mapped.get("language"),
            "same_as": cf_mapped.get("alternate_identifiers"),
            "measurement_technique": cf_mapped.get("methodology"),
            "keywords": self._build_keywords(dataset),
            "creator": creator_val,
            "publisher": [publisher_org],
            "provider": [portal_org],
            "spatial_coverage": self._build_spatial_coverage(dataset_places=cf_mapped.get("dataset_places")),
            "temporal_coverage": cf_mapped.get("temporal_coverage"),
            "subject_of": self._build_catalog_record(
                landing_page=dataset.landing_page,
                profile_uri=profile_uri,
                date_modified=date_modified,
            ),
        }
        if cf_mapped.get("accrual_periodicity"):
            kwargs["dcterms:accrualPeriodicity"] = cf_mapped["accrual_periodicity"]
        if cf_mapped.get("contact_point"):
            kwargs["schema:contactPoint"] = cf_mapped["contact_point"]
        if cf_mapped.get("additional_properties"):
            kwargs["schema:additionalProperty"] = cf_mapped["additional_properties"]
        return kwargs

    def build_discovery(
        self,
        dataset: SocrataDataset,
        include_variables: bool = True,
        include_computed: bool = False,
    ) -> CdifDiscoveryDataset:
        """Build a CDIF Discovery profile model (``CdifDiscoveryDataset``) from a SocrataDataset."""
        kwargs = self._build_dataset_common_kwargs(dataset, CDIF_DISCOVERY_PROFILE_URI)
        if include_variables and dataset.is_tabular:
            variables = dataset.get_variables(
                exclude_hidden=not include_computed,
                exclude_deleted=True,
                exclude_computed=not include_computed,
            )
            var_models = [
                _typed(
                    CdifInstanceVariable(
                        id=f"{dataset.landing_page}#var-{var.name}",
                        name=var.name or var.label,
                        alternate_name=var.label if var.label and var.label != var.name else None,
                        description=var.description,
                        physical_data_type=[_resolve_physical_data_type(var.socrata_data_type)],
                    )
                )
                for var in variables
            ]
            if var_models:
                kwargs["variable_measured"] = var_models

        model = CdifDiscoveryDataset(
            **kwargs,
            jsonld_context=CdifDiscoveryDataset.default_jsonld_context(),
        )
        model.validate_conformance(strict=True)
        return model

    def _build_variable_statistics(
        self,
        var: SocrataVariable,
        include_codes: bool,
        max_codes: int,
    ) -> StatisticsCollection | None:
        """Translate Socrata column cachedContents into CDIF StatisticsCollection."""
        if not var.cached_content:
            return None

        stats_list: list[Statistics] = []
        for stat_name, raw_val in [
            ("count", var.count),
            ("nonNullCount", var.non_null),
            ("nullCount", var.null),
            ("cardinality", var.cardinality),
        ]:
            if raw_val is not None:
                stats_list.append(
                    _typed(
                        Statistics(
                            type_of_statistic=stat_name,
                            statistic=[{"@type": "cdi:Statistic", "cdi:value": raw_val}],
                        )
                    )
                )

        if include_codes and var.top:
            cat_stats: list[CategoryStatistics] = []
            for entry in var.top[:max_codes]:
                item_val = str(entry.get("item", ""))
                freq_val = _parse_int(entry.get("count"))
                stat_payload: dict[str, Any] = {
                    "@type": "cdi:Statistic",
                    "cdi:value": freq_val if freq_val is not None else entry.get("count"),
                }
                cat_stats.append(
                    _typed(
                        CategoryStatistics(
                            for_value=_typed(Category(name=item_val, display_label=item_val)),
                            type_of_statistic="frequency",
                            statistic=[stat_payload],
                        )
                    )
                )
            if cat_stats:
                stats_list.append(
                    _typed(
                        Statistics(
                            type_of_statistic="categoryFrequency",
                            statistic=[{"@type": "cdi:Statistic", "cdi:value": len(cat_stats)}],
                            has_category_statistics=cat_stats,
                        )
                    )
                )

        if not stats_list:
            return None
        return _typed(StatisticsCollection(has_statistics=stats_list))

    def build_data_description(
        self,
        dataset: SocrataDataset,
        include_computed: bool = False,
        include_stats: bool = True,
        include_codes: bool = False,
        max_codes: int = 20,
    ) -> CdifDataDescriptionDataset:
        """Build a CDIF Data Description profile model (``CdifDataDescriptionDataset``)."""
        dataset.require_tabular("CDIF Data Description profile")
        kwargs = self._build_dataset_common_kwargs(dataset, CDIF_DATA_DESCRIPTION_PROFILE_URI)
        variables = dataset.get_variables(
            exclude_hidden=not include_computed,
            exclude_deleted=True,
            exclude_computed=not include_computed,
        )

        row_id_col = dataset.row_identifier_column_id
        pk_var_uri: str | None = None
        instance_vars: list[CdifInstanceVariable] = []

        for var in variables:
            var_uri = f"{dataset.landing_page}#var-{var.name}"
            is_pk = row_id_col is not None and var.id == row_id_col
            if is_pk:
                pk_var_uri = var_uri

            phys_type = _resolve_physical_data_type(var.socrata_data_type)
            min_val: int | float | None = None
            max_val: int | float | None = None
            if var.socrata_data_type in ("number", "money", "percent", "stars"):
                min_val = _parse_numeric(var.smallest)
                max_val = _parse_numeric(var.largest)

            stats_coll = (
                self._build_variable_statistics(var, include_codes=include_codes, max_codes=max_codes)
                if include_stats
                else None
            )

            instance_vars.append(
                _typed(
                    CdifInstanceVariable(
                        id=var_uri,
                        name=var.name or var.label,
                        alternate_name=var.label if var.label and var.label != var.name else None,
                        description=var.description,
                        physical_data_type=[phys_type],
                        role="UnitIdentifier" if is_pk else None,
                        min_value=min_val,
                        max_value=max_val,
                        is_described_by_statistics_collection=stats_coll,
                    )
                )
            )

        kwargs["variable_measured"] = instance_vars

        if pk_var_uri:
            kwargs["has_primary_key"] = _typed(
                CdifKey(
                    is_composed_of=[
                        _typed(
                            ComponentPosition(
                                indexes=ObjectReference(id=pk_var_uri),
                                value=1,
                            )
                        )
                    ]
                )
            )

        if include_stats:
            row_count = dataset.get_record_count()
            if row_count is None and dataset.variables:
                row_count = dataset.variables[0].count
            if row_count is not None:
                kwargs["statistics"] = [
                    _typed(
                        Statistics(
                            type_of_statistic="rowCount",
                            statistic=[{"@type": "cdi:Statistic", "cdi:value": row_count}],
                        )
                    )
                ]

        model = CdifDataDescriptionDataset(
            **kwargs,
            jsonld_context=CdifDataDescriptionDataset.default_jsonld_context(),
        )
        model.validate_conformance(strict=True)
        return model

    def build_from_search_result(self, item: dict[str, Any]) -> CdifDiscoveryDataset:
        """Map a single Socrata Discovery API (``/api/catalog/v1``) result item to ``CdifDiscoveryDataset``."""
        res = item.get("resource") or {}
        classification = item.get("classification") or {}
        meta = item.get("metadata") or {}

        ds_id = str(res.get("id") or item.get("id") or "")
        host = str(meta.get("domain") or self.server.host)
        landing_page = str(item.get("permalink") or item.get("link") or f"https://{host}/d/{ds_id}")
        name = str(res.get("name") or res.get("title") or ds_id)
        description = _clean_description(res.get("description"))

        date_modified = str(
            res.get("updatedAt")
            or res.get("data_updated_at")
            or res.get("metadata_updated_at")
            or res.get("createdAt")
            or datetime.now(UTC).isoformat()
        )
        date_published = str(res["createdAt"]) if res.get("createdAt") else None

        raw_license = meta.get("license") or res.get("license")
        license_val: list[Reference | ObjectReference | str] | None = None
        access_val: str | None = None
        if isinstance(raw_license, str) and raw_license.strip():
            license_val = [raw_license.strip()]
            tos_val = raw_license.strip()
        else:
            access_val = f"Access conditions governed by portal terms at https://{host}."
            tos_val = f"https://{host}"

        # Keywords from classification tags & categories
        kw_items: list[DefinedTerm | str] = []
        seen_kw: set[str] = set()
        domain_cat = classification.get("domain_category")
        if isinstance(domain_cat, str) and domain_cat.strip():
            seen_kw.add(domain_cat.strip())
            kw_items.append(_typed(DefinedTerm(name=domain_cat.strip())))
        raw_tags = (
            list(classification.get("domain_tags") or [])
            + list(classification.get("tags") or [])
            + list(classification.get("categories") or [])
        )
        for tag in _dedupe_strings([str(t) for t in raw_tags if t]):
            if tag not in seen_kw:
                seen_kw.add(tag)
                kw_items.append(tag)

        # Lightweight CdifInstanceVariable when Discovery API provides column arrays
        col_fields = res.get("columns_field_name") or []
        col_names = res.get("columns_name") or []
        col_types = res.get("columns_datatype") or []
        col_descs = res.get("columns_description") or []
        var_models: list[CdifInstanceVariable] = []
        for idx, field_name in enumerate(col_fields):
            if not field_name or str(field_name).startswith(":@computed"):
                continue
            label = str(col_names[idx]) if idx < len(col_names) and col_names[idx] else None
            desc = str(col_descs[idx]) if idx < len(col_descs) and col_descs[idx] else None
            dtype = str(col_types[idx]) if idx < len(col_types) and col_types[idx] else None
            field_str = str(field_name)
            var_models.append(
                _typed(
                    CdifInstanceVariable(
                        id=f"{landing_page}#var-{field_str}",
                        name=field_str or label,
                        alternate_name=label if label and label != field_str else None,
                        description=desc,
                        physical_data_type=[_resolve_physical_data_type(dtype)] if dtype else None,
                    )
                )
            )

        publisher_org = self._build_publisher_org(host=host)
        spatial_cov = self._build_spatial_coverage() if host == self.server.host else None

        csv_url = f"https://{host}/api/views/{ds_id}/rows.csv?accessType=DOWNLOAD"
        api_url = f"https://{host}/resource/{ds_id}.json"
        foundry_url = f"https://dev.socrata.com/foundry/{host}/{ds_id}"

        model = CdifDiscoveryDataset(
            id=landing_page,
            name=name,
            description=description,
            identifier=_typed(Identifier(property_id="socrata", value=ds_id, url=landing_page)),
            date_modified=date_modified,
            date_published=date_published,
            license=license_val,
            conditions_of_access=access_val,
            url=landing_page,
            distribution=self._build_distributions(
                name=name,
                csv_url=csv_url,
                api_url=api_url,
                foundry_url=foundry_url,
                terms_of_service=tos_val,
            ),
            keywords=kw_items or None,
            publisher=[publisher_org],
            provider=[publisher_org],
            spatial_coverage=spatial_cov,
            variable_measured=var_models or None,
            subject_of=self._build_catalog_record(
                landing_page=landing_page,
                profile_uri=CDIF_DISCOVERY_PROFILE_URI,
                date_modified=date_modified,
                host=host,
            ),
            jsonld_context=CdifDiscoveryDataset.default_jsonld_context(),
        )
        model.validate_conformance(strict=True)
        return model

    def build_from_search_results(self, results_data: dict[str, Any]) -> list[CdifDiscoveryDataset]:
        """Map a Socrata Discovery API response dictionary into a list of ``CdifDiscoveryDataset`` models."""
        results = results_data.get("results") or []
        return [self.build_from_search_result(item) for item in results]

    def get_models(
        self,
        profile: Literal["discovery", "data_description"] | str = "discovery",
        include_computed: bool = False,
        include_stats: bool = True,
        include_codes: bool = False,
        max_codes: int = 20,
    ) -> list[CdifDiscoveryDataset | CdifDataDescriptionDataset]:
        """Generate CDIF models for all registered datasets."""
        normalized = profile.strip().lower().replace("-", "_")
        models: list[CdifDiscoveryDataset | CdifDataDescriptionDataset] = []
        for ds in self.datasets:
            if normalized in ("discovery", "cdif_discovery"):
                models.append(self.build_discovery(ds, include_computed=include_computed))
            elif normalized in ("data_description", "datadescription", "cdif_data_description"):
                models.append(
                    self.build_data_description(
                        ds,
                        include_computed=include_computed,
                        include_stats=include_stats,
                        include_codes=include_codes,
                        max_codes=max_codes,
                    )
                )
            else:
                raise ValueError(f"Unsupported CDIF profile: {profile}")
        return models

    def to_jsonld(
        self,
        models: CdifBaseModel | Sequence[CdifBaseModel],
        indent: int = 2,
    ) -> str:
        """Serialize one or multiple CDIF models to a framed JSON-LD string."""
        if isinstance(models, CdifBaseModel):
            return models.to_jsonld(indent=indent, include_context=True)

        model_list = list(models)
        if len(model_list) == 1:
            return model_list[0].to_jsonld(indent=indent, include_context=True)

        envelope = {
            "@context": CdifDiscoveryDataset.default_jsonld_context(),
            "@graph": [m.to_jsonld_dict(include_context=False) for m in model_list],
        }
        return json.dumps(envelope, indent=indent)

    def to_rdf_graph(self, models: CdifBaseModel | Sequence[CdifBaseModel]) -> Graph:
        """Convert one or multiple CDIF models into a unified ``rdflib.Graph``."""
        graph = Graph()
        for prefix, ns in CDIF_PREFIXES.items():
            graph.bind(prefix, ns, override=True, replace=True)
        jsonld_str = self.to_jsonld(models)
        if jsonld_str:
            graph.parse(data=jsonld_str, format="json-ld")
        for prefix, ns in CDIF_PREFIXES.items():
            graph.bind(prefix, ns, override=True, replace=True)
        return graph

    def serialize(
        self,
        models: CdifBaseModel | Sequence[CdifBaseModel],
        flavor: str = "json-ld",
        indent: int = 2,
    ) -> str:
        """Serialize one or multiple CDIF models using the requested serialization flavor."""
        target_format, _ = resolve_serialization_flavor(flavor, default="json-ld")
        if target_format in ("json", "json-ld"):
            return self.to_jsonld(models, indent=indent)

        graph = self.to_rdf_graph(models)
        raw = graph.serialize(format=target_format)
        return raw.decode("utf-8") if isinstance(raw, bytes) else raw
