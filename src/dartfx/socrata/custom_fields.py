from __future__ import annotations

import importlib.resources
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import requests
import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel, Field
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF, SKOS


class SkosMappingRelation(StrEnum):
    """SKOS mapping relation predicates between a portal custom field and a FAIR concept."""

    EXACT_MATCH = "exactMatch"
    CLOSE_MATCH = "closeMatch"
    BROAD_MATCH = "broadMatch"
    NARROW_MATCH = "narrowMatch"
    RELATED_MATCH = "relatedMatch"


class StandardMappings(BaseModel):
    """Crosswalk targets in supported FAIR metadata standards."""

    dcat: str | None = Field(default=None)
    cdif: str | None = Field(default=None)
    croissant: str | None = Field(default=None)
    ddi: str | None = Field(default=None)


class MatchPatterns(BaseModel):
    """Heuristic lowercase match patterns for custom field sections and field names."""

    sections: list[str] = Field(default_factory=list)
    fields: list[str] = Field(default_factory=list)


class FairConcept(BaseModel):
    """A single SKOS-style concept in the top-level Socrata FAIR ConceptScheme."""

    id: str
    uri: str
    pref_label: str
    alt_labels: list[str] = Field(default_factory=list)
    definition: str = ""
    broader: str | None = Field(default=None)
    standard_mappings: StandardMappings = Field(default_factory=StandardMappings)
    match_patterns: MatchPatterns = Field(default_factory=MatchPatterns)


class ConceptSchemeHeader(BaseModel):
    """Metadata header for a SKOS ConceptScheme."""

    id: str
    uri: str
    pref_label: str
    description: str | None = Field(default=None)
    version: str | None = Field(default=None)


class ConceptScheme(BaseModel):
    """Top-level SKOS-style ConceptScheme for Socrata custom fields."""

    concept_scheme: ConceptSchemeHeader
    concepts: list[FairConcept] = Field(default_factory=list)

    def get_concept(self, concept_id: str) -> FairConcept | None:
        """Return a concept by its ID, or None if not found."""
        for concept in self.concepts:
            if concept.id == concept_id:
                return concept
        return None


class ConceptMapping(BaseModel):
    """Mapping from a portal-specific custom field to a top-level FAIR concept."""

    concept: str
    relation: SkosMappingRelation = Field(default=SkosMappingRelation.CLOSE_MATCH)
    confidence: str = Field(default="medium")
    source: str = Field(default="heuristic")


class CustomFieldSpec(BaseModel):
    """Documented Socrata custom field within a server profile."""

    id: str
    section: str
    field: str
    catalog_key: str | None = Field(default=None)
    pref_label: str
    dataset_count: int = 0
    coverage_pct: float = 0.0
    sample_values: list[str] = Field(default_factory=list)
    mapping: ConceptMapping | None = Field(default=None)


class ServerCustomFieldsProfile(BaseModel):
    """Extended per-server custom-fields profile and SKOS concept mappings."""

    hostname: str
    concept_scheme: ConceptSchemeHeader
    scanned_at: str | None = Field(default=None)
    catalog_dataset_count: int | None = Field(default=None)
    sampled_datasets: int = 0
    resolved_views: int = 0
    scan_error: str | None = Field(default=None)
    custom_fields: list[CustomFieldSpec] = Field(default_factory=list)


def _normalize_text(value: str) -> str:
    """Normalize text for case-insensitive pattern matching."""
    return re.sub(r"\s+", " ", re.sub(r"[_-]+", " ", value)).strip().lower()


def _slugify(value: str) -> str:
    """Create a stable slug identifier from section/field strings."""
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _normalize_catalog_key(section: str, field: str) -> str:
    """Compute Socrata Discovery API domain_metadata key encoding from (section, field)."""
    sec_part = re.sub(r"[^A-Za-z0-9]+", "-", section).strip("-")
    fld_part = re.sub(r"[^A-Za-z0-9]+", "-", field).strip("-")
    return f"{sec_part}_{fld_part}".lower()


def _load_yaml_file(path: Path) -> Any:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_concept_scheme(path: str | Path | None = None) -> ConceptScheme:
    """Load the top-level SKOS ConceptScheme from YAML."""
    # 1. Explicit path
    if path:
        p = Path(path)
        if p.is_file():
            return ConceptScheme.model_validate(_load_yaml_file(p))
        raise FileNotFoundError(f"Concept scheme file not found: {p}")

    # 2. Environment variable override
    env_path = os.environ.get("SOCRATA_CONCEPTS_FILE")
    if env_path and Path(env_path).is_file():
        return ConceptScheme.model_validate(_load_yaml_file(Path(env_path)))

    # 3. Package resources
    try:
        pkg_yaml = importlib.resources.files("dartfx.socrata").joinpath("data", "custom_concepts.yaml")
        if pkg_yaml.is_file():
            data = yaml.safe_load(pkg_yaml.read_text(encoding="utf-8"))
            return ConceptScheme.model_validate(data)
    except Exception as e:
        logging.debug(f"Failed loading packaged custom_concepts.yaml: {e}")

    # 4. Source repository root
    repo_file = Path(__file__).resolve().parents[3].joinpath("data", "custom_concepts.yaml")
    if repo_file.is_file():
        return ConceptScheme.model_validate(_load_yaml_file(repo_file))

    # 5. Current working directory
    for rel in [("data", "custom_concepts.yaml"), ("custom_concepts.yaml",)]:
        cwd_file = Path.cwd().joinpath(*rel)
        if cwd_file.is_file():
            return ConceptScheme.model_validate(_load_yaml_file(cwd_file))

    raise FileNotFoundError("Could not locate custom_concepts.yaml in package data, repository data/, or cwd.")


def load_server_profile(hostname: str, profiles_dir: str | Path | None = None) -> ServerCustomFieldsProfile | None:
    """Load a per-server custom-fields profile YAML if it exists."""
    filename = f"{hostname}.yaml"

    # 1. Explicit profiles_dir
    if profiles_dir:
        p = Path(profiles_dir) / filename
        if p.is_file():
            return ServerCustomFieldsProfile.model_validate(_load_yaml_file(p))
        return None

    # 2. Environment variable override
    env_dir = os.environ.get("SOCRATA_PROFILES_DIR")
    if env_dir:
        p = Path(env_dir) / filename
        if p.is_file():
            return ServerCustomFieldsProfile.model_validate(_load_yaml_file(p))

    # 3. Package resources
    try:
        pkg_yaml = importlib.resources.files("dartfx.socrata").joinpath("data", "servers", filename)
        if pkg_yaml.is_file():
            data = yaml.safe_load(pkg_yaml.read_text(encoding="utf-8"))
            return ServerCustomFieldsProfile.model_validate(data)
    except Exception as e:
        logging.debug(f"Failed loading packaged server profile {filename}: {e}")

    # 4. Source repository root
    repo_file = Path(__file__).resolve().parents[3].joinpath("data", "servers", filename)
    if repo_file.is_file():
        return ServerCustomFieldsProfile.model_validate(_load_yaml_file(repo_file))

    # 5. Current working directory
    cwd_file = Path.cwd().joinpath("data", "servers", filename)
    if cwd_file.is_file():
        return ServerCustomFieldsProfile.model_validate(_load_yaml_file(cwd_file))

    return None


def save_server_profile(profile: ServerCustomFieldsProfile, profiles_dir: str | Path) -> Path:
    """Save a ServerCustomFieldsProfile to `<profiles_dir>/<hostname>.yaml`."""
    out_dir = Path(profiles_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{profile.hostname}.yaml"
    payload = profile.model_dump(mode="json")
    with open(out_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, sort_keys=False, allow_unicode=True, default_flow_style=False)
    return out_path


def suggest_concept_mapping(section: str, field: str, scheme: ConceptScheme) -> ConceptMapping | None:
    """Heuristically match a Socrata (section, field) pair to a FAIR concept in `scheme`."""
    norm_section = _normalize_text(section)
    norm_field = _normalize_text(field)
    if not norm_field:
        return None

    # Pass 1: exact field-name match
    for concept in scheme.concepts:
        patterns = [_normalize_text(p) for p in concept.match_patterns.fields]
        if norm_field in patterns:
            return ConceptMapping(
                concept=concept.id,
                relation=SkosMappingRelation.EXACT_MATCH,
                confidence="high",
                source="heuristic",
            )

    # Pass 2: substring / token match
    for concept in scheme.concepts:
        sec_patterns = [_normalize_text(p) for p in concept.match_patterns.sections]
        fld_patterns = [_normalize_text(p) for p in concept.match_patterns.fields]
        section_boost = any(sp and sp in norm_section for sp in sec_patterns)
        for fp in fld_patterns:
            if not fp:
                continue
            if len(fp) >= 5 and (fp in norm_field or norm_field in fp):
                return ConceptMapping(
                    concept=concept.id,
                    relation=SkosMappingRelation.CLOSE_MATCH,
                    confidence="medium" if not section_boost else "high",
                    source="heuristic",
                )

    return None


def _fallback_section_field(catalog_key: str) -> tuple[str, str]:
    """Derive a readable (section, field) fallback from a flattened domain_metadata key."""
    if "_" in catalog_key:
        sec_raw, fld_raw = catalog_key.split("_", 1)
    else:
        sec_raw, fld_raw = "General", catalog_key
    section = sec_raw.replace("-", " ").strip() or "General"
    field = fld_raw.replace("-", " ").strip() or catalog_key
    return section, field


def scan_server_custom_fields(
    host: str,
    sample_limit: int = 100,
    max_view_fetches: int = 8,
    timeout: float = 15.0,
    scheme: ConceptScheme | None = None,
) -> ServerCustomFieldsProfile:
    """Scan a Socrata portal for custom fields using Discovery API + greedy View API resolution."""
    active_scheme = scheme or load_concept_scheme()
    scanned_at = datetime.now(UTC).replace(microsecond=0).isoformat()

    base_url = f"https://{host}/api/catalog/v1?search_context={host}&only=datasets&limit={sample_limit}"
    try:
        resp = requests.get(f"{base_url}&order=updatedAt+DESC", timeout=timeout)
        if resp.status_code >= 400:
            resp = requests.get(base_url, timeout=timeout)
        if resp.status_code >= 400:
            return ServerCustomFieldsProfile(
                hostname=host,
                concept_scheme=active_scheme.concept_scheme,
                scanned_at=scanned_at,
                scan_error=f"HTTP {resp.status_code} from catalog API",
            )
        catalog_data = resp.json()
    except (requests.RequestException, ValueError) as e:
        return ServerCustomFieldsProfile(
            hostname=host,
            concept_scheme=active_scheme.concept_scheme,
            scanned_at=scanned_at,
            scan_error=str(e),
        )

    results = catalog_data.get("results") or []
    catalog_dataset_count = catalog_data.get("resultSetSize")
    sampled_datasets = len(results)

    key_counts: dict[str, int] = {}
    key_samples: dict[str, list[str]] = {}
    key_datasets: dict[str, set[str]] = {}
    dataset_keys: dict[str, set[str]] = {}

    for hit in results:
        if not isinstance(hit, dict):
            continue
        resource = hit.get("resource") or {}
        ds_id = resource.get("id")
        classification = hit.get("classification") or {}
        domain_meta = classification.get("domain_metadata") or []
        if not isinstance(domain_meta, list):
            continue

        seen_in_hit: set[str] = set()
        for entry in domain_meta:
            if not isinstance(entry, dict):
                continue
            key = str(entry.get("key") or "").strip()
            if not key:
                continue
            raw_val = entry.get("value")
            val_str = str(raw_val).strip() if raw_val is not None else ""
            if not val_str:
                continue

            if key not in seen_in_hit:
                key_counts[key] = key_counts.get(key, 0) + 1
                seen_in_hit.add(key)

            samples = key_samples.setdefault(key, [])
            truncated = val_str[:120]
            if truncated not in samples and len(samples) < 5:
                samples.append(truncated)

            if isinstance(ds_id, str) and ds_id:
                key_datasets.setdefault(key, set()).add(ds_id)
                dataset_keys.setdefault(ds_id, set()).add(key)

    # Stage 2: greedy set cover to resolve exact (section, field) labels via /api/views/{id}.json
    uncovered = set(key_counts.keys())
    selected_ids: list[str] = []
    while uncovered and len(selected_ids) < max_view_fetches:
        best_id: str | None = None
        best_gain = 0
        for ds_id, keys in dataset_keys.items():
            if ds_id in selected_ids:
                continue
            gain = len(keys & uncovered)
            if gain > best_gain:
                best_gain = gain
                best_id = ds_id
        if best_id is None or best_gain == 0:
            break
        selected_ids.append(best_id)
        uncovered -= dataset_keys[best_id]

    resolved_labels: dict[str, tuple[str, str]] = {}
    extra_view_fields: dict[tuple[str, str], list[str]] = {}
    resolved_views = 0

    for ds_id in selected_ids:
        try:
            view_resp = requests.get(f"https://{host}/api/views/{ds_id}.json", timeout=timeout)
            if view_resp.status_code != 200:
                continue
            view_data = view_resp.json()
            resolved_views += 1
        except (requests.RequestException, ValueError):
            continue

        metadata = view_data.get("metadata")
        if not isinstance(metadata, dict):
            continue
        custom_fields = metadata.get("custom_fields")
        if not isinstance(custom_fields, dict):
            continue

        norm_map: dict[str, tuple[str, str]] = {}
        for section, fields in custom_fields.items():
            if not isinstance(fields, dict):
                continue
            for field_name, field_val in fields.items():
                sec_str = str(section)
                fld_str = str(field_name)
                norm_key = _normalize_catalog_key(sec_str, fld_str)
                norm_map[norm_key] = (sec_str, fld_str)
                val_str = str(field_val).strip() if field_val is not None else ""
                if val_str:
                    samples = extra_view_fields.setdefault((sec_str, fld_str), [])
                    truncated = val_str[:120]
                    if truncated not in samples and len(samples) < 5:
                        samples.append(truncated)

        for cat_key in dataset_keys.get(ds_id, set()):
            if cat_key in resolved_labels:
                continue
            norm_cat = cat_key.lower()
            if norm_cat in norm_map:
                resolved_labels[cat_key] = norm_map[norm_cat]

    specs: list[CustomFieldSpec] = []
    seen_pairs: set[tuple[str, str]] = set()

    for cat_key, count in key_counts.items():
        section, field = resolved_labels.get(cat_key) or _fallback_section_field(cat_key)
        seen_pairs.add((section, field))
        coverage = round((count / sampled_datasets) * 100.0, 1) if sampled_datasets > 0 else 0.0
        mapping = suggest_concept_mapping(section, field, active_scheme)
        specs.append(
            CustomFieldSpec(
                id=_slugify(f"{section}-{field}") or _slugify(cat_key),
                section=section,
                field=field,
                catalog_key=cat_key,
                pref_label=f"{section}: {field}",
                dataset_count=count,
                coverage_pct=coverage,
                sample_values=key_samples.get(cat_key, []),
                mapping=mapping,
            )
        )

    # Add any extra view custom fields that were not present in domain_metadata
    for (section, field), samples in extra_view_fields.items():
        if (section, field) in seen_pairs:
            continue
        mapping = suggest_concept_mapping(section, field, active_scheme)
        specs.append(
            CustomFieldSpec(
                id=_slugify(f"{section}-{field}"),
                section=section,
                field=field,
                catalog_key=None,
                pref_label=f"{section}: {field}",
                dataset_count=0,
                coverage_pct=0.0,
                sample_values=samples,
                mapping=mapping,
            )
        )

    specs.sort(key=lambda s: (-s.dataset_count, s.section.lower(), s.field.lower()))

    return ServerCustomFieldsProfile(
        hostname=host,
        concept_scheme=active_scheme.concept_scheme,
        scanned_at=scanned_at,
        catalog_dataset_count=int(catalog_dataset_count) if isinstance(catalog_dataset_count, int) else None,
        sampled_datasets=sampled_datasets,
        resolved_views=resolved_views,
        custom_fields=specs,
    )


def scan_known_servers(
    hosts: list[str] | None = None,
    sample_limit: int = 100,
    max_view_fetches: int = 8,
    max_workers: int = 8,
    timeout: float = 15.0,
    scheme: ConceptScheme | None = None,
) -> list[ServerCustomFieldsProfile]:
    """Scan multiple Socrata servers in parallel and return profiles in host order."""
    from .socrata import SERVERS

    target_hosts = list(hosts) if hosts is not None else list(SERVERS.keys())
    active_scheme = scheme or load_concept_scheme()
    results_by_host: dict[str, ServerCustomFieldsProfile] = {}

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(
                scan_server_custom_fields,
                host,
                sample_limit,
                max_view_fetches,
                timeout,
                active_scheme,
            ): host
            for host in target_hosts
        }
        for future in as_completed(futures):
            host = futures[future]
            try:
                results_by_host[host] = future.result()
            except Exception as e:
                results_by_host[host] = ServerCustomFieldsProfile(
                    hostname=host,
                    concept_scheme=active_scheme.concept_scheme,
                    scanned_at=datetime.now(UTC).replace(microsecond=0).isoformat(),
                    scan_error=str(e),
                )

    return [results_by_host[h] for h in target_hosts]


def render_custom_fields_markdown(profiles: list[ServerCustomFieldsProfile], scheme: ConceptScheme) -> str:
    """Render an empirical Markdown summary report for scanned server custom fields."""
    total_servers = len(profiles)
    reachable = sum(1 for p in profiles if not p.scan_error)
    with_fields = sum(1 for p in profiles if p.custom_fields)
    total_fields = sum(len(p.custom_fields) for p in profiles)
    mapped_fields = sum(1 for p in profiles for f in p.custom_fields if f.mapping is not None)

    concept_servers: dict[str, set[str]] = {c.id: set() for c in scheme.concepts}
    unmapped_counts: dict[tuple[str, str], int] = {}

    for profile in profiles:
        for cf in profile.custom_fields:
            if cf.mapping is not None:
                concept_servers.setdefault(cf.mapping.concept, set()).add(profile.hostname)
            else:
                key = (cf.section, cf.field)
                unmapped_counts[key] = unmapped_counts.get(key, 0) + 1

    pct_mapped = round((mapped_fields / total_fields) * 100, 1) if total_fields else 0.0

    lines: list[str] = [
        "# Socrata Custom Fields Inventory & FAIR Concept Crosswalk",
        "",
        f"> **ConceptScheme**: `{scheme.concept_scheme.id}` (v{scheme.concept_scheme.version or '0.1.0'})  ",
        "> **Per-Server Profiles**: [`data/servers/`](servers/)",
        "",
        "## Summary",
        "",
        f"- **Servers Scanned**: {total_servers}",
        f"- **Reachable Servers**: {reachable}",
        f"- **Servers Using Custom Fields**: {with_fields}",
        f"- **Total Discovered Custom Fields**: {total_fields}",
        f"- **Heuristically Mapped to FAIR Concepts**: {mapped_fields} ({pct_mapped}%)",
        "",
        "## FAIR Concept Coverage",
        "",
        "| Concept ID | Preferred Label | Servers | DCAT | CDIF | Croissant | DDI |",
        "|---|---|---:|---|---|---|---|",
    ]

    for concept in scheme.concepts:
        srv_count = len(concept_servers.get(concept.id, set()))
        sm = concept.standard_mappings
        lines.append(
            f"| `{concept.id}` | {concept.pref_label} | {srv_count} | "
            f"`{sm.dcat or '-'}` | `{sm.cdif or '-'}` | `{sm.croissant or '-'}` | `{sm.ddi or '-'}` |"
        )

    lines.extend(
        [
            "",
            "## Per-Server Summary",
            "",
            "| Hostname | Status | Sampled | Custom Fields | Mapped | Profile |",
            "|---|---|---:|---:|---:|---|",
        ]
    )

    for p in profiles:
        status = "OK" if not p.scan_error else f"Error: {p.scan_error[:40]}"
        mapped_cnt = sum(1 for f in p.custom_fields if f.mapping is not None)
        lines.append(
            f"| `{p.hostname}` | {status} | {p.sampled_datasets} | {len(p.custom_fields)} | {mapped_cnt} | "
            f"[{p.hostname}.yaml](servers/{p.hostname}.yaml) |"
        )

    top_unmapped = sorted(unmapped_counts.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))[:40]
    if top_unmapped:
        lines.extend(
            [
                "",
                "## Top Unmapped Custom Fields Across Portals",
                "",
                "| Section | Field | Portals |",
                "|---|---|---:|",
            ]
        )
        for (sec, fld), cnt in top_unmapped:
            lines.append(f"| {sec.replace('|', '\\|')} | {fld.replace('|', '\\|')} | {cnt} |")

    lines.append("")
    return "\n".join(lines)


class ResolvedFairField(BaseModel):
    """A resolved dataset custom-field value mapped to a FAIR concept."""

    concept: str
    value: str
    normalized_value: str | None = Field(default=None)
    source_section: str
    source_field: str
    relation: SkosMappingRelation = Field(default=SkosMappingRelation.CLOSE_MATCH)
    mapping_source: str = Field(default="heuristic")


_ISO_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
_US_DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def normalize_iso_date(value: str) -> str | None:
    """Normalize common date strings (ISO-8601, MM/DD/YYYY) to ``YYYY-MM-DD``."""
    text = value.strip()
    if not text:
        return None
    m_iso = _ISO_DATE_RE.match(text)
    if m_iso:
        return m_iso.group(1)
    m_us = _US_DATE_RE.match(text)
    if m_us:
        month, day, year = int(m_us.group(1)), int(m_us.group(2)), int(m_us.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    return None


_FREQ_URIS: dict[str, str] = {
    "continuous": "http://purl.org/cld/freq/continuous",
    "continuously": "http://purl.org/cld/freq/continuous",
    "hourly": "http://purl.org/cld/freq/continuous",
    "multiple times per hour": "http://purl.org/cld/freq/continuous",
    "daily": "http://purl.org/cld/freq/daily",
    "r/p1d": "http://purl.org/cld/freq/daily",
    "weekly": "http://purl.org/cld/freq/weekly",
    "r/p1w": "http://purl.org/cld/freq/weekly",
    "biweekly": "http://purl.org/cld/freq/biweekly",
    "semimonthly": "http://purl.org/cld/freq/semimonthly",
    "monthly": "http://purl.org/cld/freq/monthly",
    "r/p1m": "http://purl.org/cld/freq/monthly",
    "bimonthly": "http://purl.org/cld/freq/bimonthly",
    "quarterly": "http://purl.org/cld/freq/quarterly",
    "r/p3m": "http://purl.org/cld/freq/quarterly",
    "semiannual": "http://purl.org/cld/freq/semiannual",
    "semi-annual": "http://purl.org/cld/freq/semiannual",
    "biannual": "http://purl.org/cld/freq/semiannual",
    "annual": "http://purl.org/cld/freq/annual",
    "annually": "http://purl.org/cld/freq/annual",
    "yearly": "http://purl.org/cld/freq/annual",
    "r/p1y": "http://purl.org/cld/freq/annual",
    "as needed": "http://purl.org/cld/freq/irregular",
    "irregular": "http://purl.org/cld/freq/irregular",
    "ad hoc": "http://purl.org/cld/freq/irregular",
    "historical": "http://purl.org/cld/freq/completelyIrregular",
    "historical data": "http://purl.org/cld/freq/completelyIrregular",
    "static": "http://purl.org/cld/freq/completelyIrregular",
    "never": "http://purl.org/cld/freq/completelyIrregular",
}


def normalize_frequency(value: str) -> str | None:
    """Map common update/accrual frequency strings to Dublin Core frequency URIs."""
    text = re.sub(r"\s+", " ", value.strip().lower())
    if not text:
        return None
    if text in _FREQ_URIS:
        return _FREQ_URIS[text]
    if text.startswith("http://") or text.startswith("https://"):
        return value.strip()
    return None


_LICENSE_URIS: dict[str, str] = {
    "public domain": "https://creativecommons.org/publicdomain/mark/1.0/",
    "us government work": "https://www.usa.gov/government-works",
    "cc0": "https://creativecommons.org/publicdomain/zero/1.0/",
    "cc0 1.0": "https://creativecommons.org/publicdomain/zero/1.0/",
    "cc-by": "https://creativecommons.org/licenses/by/4.0/",
    "cc by": "https://creativecommons.org/licenses/by/4.0/",
    "cc-by-4.0": "https://creativecommons.org/licenses/by/4.0/",
    "cc by 4.0": "https://creativecommons.org/licenses/by/4.0/",
    "mit": "https://opensource.org/licenses/MIT",
}


def normalize_license_uri(value: str) -> str | None:
    """Normalize a license string or URL to a canonical URI when known."""
    text = value.strip()
    if not text:
        return None
    if text.startswith("http://") or text.startswith("https://"):
        return text
    key = re.sub(r"\s+", " ", text.lower())
    return _LICENSE_URIS.get(key)


def _normalize_concept_value(concept_id: str, value: str) -> str | None:
    if concept_id == "date_issued":
        return normalize_iso_date(value)
    if concept_id in ("update_frequency", "data_change_frequency"):
        return normalize_frequency(value)
    if concept_id == "license":
        return normalize_license_uri(value)
    return None


def resolve_custom_fields(
    custom_fields: dict[str, dict[str, Any]],
    profile: ServerCustomFieldsProfile | None = None,
    scheme: ConceptScheme | None = None,
) -> tuple[dict[str, list[ResolvedFairField]], list[tuple[str, str, str]]]:
    """Resolve ``metadata.custom_fields`` into FAIR concepts plus unmapped triples.

    Uses explicit/profiled mappings from ``profile`` first, falling back to
    ``suggest_concept_mapping`` against ``scheme``.
    """
    if not custom_fields:
        return {}, []

    active_scheme = scheme or load_concept_scheme()
    profile_lookup: dict[tuple[str, str], ConceptMapping] = {}
    if profile is not None:
        for spec in profile.custom_fields:
            if spec.mapping is not None:
                profile_lookup[(spec.section.strip().lower(), spec.field.strip().lower())] = spec.mapping

    resolved: dict[str, list[ResolvedFairField]] = {}
    unmapped: list[tuple[str, str, str]] = []

    for section, fields in custom_fields.items():
        if not isinstance(fields, dict):
            continue
        sec_str = str(section)
        for field_name, raw_val in fields.items():
            if raw_val is None:
                continue
            val_str = str(raw_val).strip()
            if not val_str:
                continue
            fld_str = str(field_name)
            mapping = profile_lookup.get((sec_str.strip().lower(), fld_str.strip().lower()))
            if mapping is None:
                mapping = suggest_concept_mapping(sec_str, fld_str, active_scheme)
            if mapping is None:
                unmapped.append((sec_str, fld_str, val_str))
                continue

            resolved.setdefault(mapping.concept, []).append(
                ResolvedFairField(
                    concept=mapping.concept,
                    value=val_str,
                    normalized_value=_normalize_concept_value(mapping.concept, val_str),
                    source_section=sec_str,
                    source_field=fld_str,
                    relation=mapping.relation,
                    mapping_source=mapping.source,
                )
            )

    return resolved, unmapped


def remap_saved_profiles(
    profiles_dir: str | Path,
    scheme: ConceptScheme | None = None,
    mirror_dir: str | Path | None = None,
    markdown_path: str | Path | None = None,
) -> list[ServerCustomFieldsProfile]:
    """Re-run heuristic mapping on saved server YAML profiles without network calls."""
    active_scheme = scheme or load_concept_scheme()
    in_dir = Path(profiles_dir)
    profiles: list[ServerCustomFieldsProfile] = []

    for yaml_path in sorted(in_dir.glob("*.yaml")):
        profile = ServerCustomFieldsProfile.model_validate(_load_yaml_file(yaml_path))
        profile.concept_scheme = active_scheme.concept_scheme
        for spec in profile.custom_fields:
            if spec.mapping is not None and spec.mapping.source == "curated":
                continue
            spec.mapping = suggest_concept_mapping(spec.section, spec.field, active_scheme)
        save_server_profile(profile, in_dir)
        if mirror_dir is not None:
            save_server_profile(profile, mirror_dir)
        profiles.append(profile)

    if markdown_path is not None:
        md_path = Path(markdown_path)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_custom_fields_markdown(profiles, active_scheme), encoding="utf-8")

    return profiles


_BROADER_LABELS: dict[str, str] = {
    "rights_and_access": "Rights and Access",
    "maintenance": "Maintenance and Updates",
    "provenance": "Provenance and Attribution",
    "identification": "Identification and Documentation",
    "coverage": "Spatial and Temporal Coverage",
}


def _load_extra_vocabularies(path: str | Path | None = None) -> list[dict[str, Any]]:
    """Load additional Socrata SKOS ConceptSchemes from data/vocabularies.yaml."""
    candidates: list[Path] = []
    if path:
        candidates.append(Path(path))
    try:
        pkg_yaml = importlib.resources.files("dartfx.socrata").joinpath("data", "vocabularies.yaml")
        if pkg_yaml.is_file():
            data = yaml.safe_load(pkg_yaml.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("concept_schemes"), list):
                return list(data["concept_schemes"])
    except Exception as e:
        logging.debug(f"Failed loading packaged vocabularies.yaml: {e}")

    candidates.append(Path(__file__).resolve().parents[3].joinpath("data", "vocabularies.yaml"))
    candidates.append(Path.cwd().joinpath("data", "vocabularies.yaml"))
    for cand in candidates:
        if cand.is_file():
            data = _load_yaml_file(cand)
            if isinstance(data, dict) and isinstance(data.get("concept_schemes"), list):
                return list(data["concept_schemes"])
    return []


def render_concept_scheme_turtle(
    scheme: ConceptScheme | None = None,
    include_vocabularies: bool = True,
) -> str:
    """Serialize the Socrata FAIR ConceptScheme (and optionally all Socrata vocabularies) as Skosmos-ready Turtle."""
    active_scheme = scheme or load_concept_scheme()
    base_uri = active_scheme.concept_scheme.uri.rstrip("/") + "/"
    vocab = Namespace(base_uri)

    g = Graph()
    g.bind("skos", SKOS)
    g.bind("dct", DCTERMS)
    g.bind("owl", OWL)
    g.bind("socrata", vocab)
    g.bind("socrata-dt", Namespace("https://w3id.org/hvdnet/socrata/datatypes/"))
    g.bind("socrata-at", Namespace("https://w3id.org/hvdnet/socrata/asset-types/"))
    g.bind("socrata-fld", Namespace("https://w3id.org/hvdnet/socrata/fields/"))

    scheme_uri = URIRef(base_uri)
    g.add((scheme_uri, RDF.type, SKOS.ConceptScheme))
    g.add((scheme_uri, DCTERMS.title, Literal(active_scheme.concept_scheme.pref_label, lang="en")))
    g.add((scheme_uri, SKOS.prefLabel, Literal(active_scheme.concept_scheme.pref_label, lang="en")))
    if active_scheme.concept_scheme.description:
        g.add((scheme_uri, DCTERMS.description, Literal(active_scheme.concept_scheme.description, lang="en")))
    if active_scheme.concept_scheme.version:
        g.add((scheme_uri, OWL.versionInfo, Literal(active_scheme.concept_scheme.version)))

    # Emit broader grouping concepts as SKOS topConcepts
    broader_ids: list[str] = []
    for c in active_scheme.concepts:
        if c.broader and c.broader not in broader_ids:
            broader_ids.append(c.broader)

    for b_id in broader_ids:
        b_uri = URIRef(f"{base_uri}{b_id}")
        b_label = _BROADER_LABELS.get(b_id, b_id.replace("_", " ").title())
        g.add((b_uri, RDF.type, SKOS.Concept))
        g.add((b_uri, SKOS.inScheme, scheme_uri))
        g.add((b_uri, SKOS.topConceptOf, scheme_uri))
        g.add((scheme_uri, SKOS.hasTopConcept, b_uri))
        g.add((b_uri, SKOS.notation, Literal(b_id)))
        g.add((b_uri, SKOS.prefLabel, Literal(b_label, lang="en")))

    for c in active_scheme.concepts:
        c_uri = URIRef(c.uri)
        g.add((c_uri, RDF.type, SKOS.Concept))
        g.add((c_uri, SKOS.inScheme, scheme_uri))
        g.add((c_uri, SKOS.notation, Literal(c.id)))
        g.add((c_uri, SKOS.prefLabel, Literal(c.pref_label, lang="en")))
        for alt in c.alt_labels:
            g.add((c_uri, SKOS.altLabel, Literal(alt, lang="en")))
        if c.definition:
            g.add((c_uri, SKOS.definition, Literal(c.definition, lang="en")))
        if c.broader:
            b_uri = URIRef(f"{base_uri}{c.broader}")
            g.add((c_uri, SKOS.broader, b_uri))
            g.add((b_uri, SKOS.narrower, c_uri))
        else:
            g.add((c_uri, SKOS.topConceptOf, scheme_uri))
            g.add((scheme_uri, SKOS.hasTopConcept, c_uri))

        sm = c.standard_mappings
        mapping_notes: list[str] = []
        if sm.dcat:
            mapping_notes.append(f"DCAT: {sm.dcat}")
        if sm.cdif:
            mapping_notes.append(f"CDIF: {sm.cdif}")
        if sm.croissant:
            mapping_notes.append(f"Croissant: {sm.croissant}")
        if sm.ddi:
            mapping_notes.append(f"DDI-Codebook: {sm.ddi}")
        if mapping_notes:
            g.add((c_uri, SKOS.scopeNote, Literal("; ".join(mapping_notes), lang="en")))

    if include_vocabularies:
        for extra in _load_extra_vocabularies():
            ex_base = str(extra["uri"]).rstrip("/") + "/"
            ex_scheme = URIRef(ex_base)
            g.add((ex_scheme, RDF.type, SKOS.ConceptScheme))
            g.add((ex_scheme, DCTERMS.title, Literal(str(extra["pref_label"]), lang="en")))
            g.add((ex_scheme, SKOS.prefLabel, Literal(str(extra["pref_label"]), lang="en")))
            if extra.get("description"):
                g.add((ex_scheme, DCTERMS.description, Literal(str(extra["description"]), lang="en")))
            if extra.get("version"):
                g.add((ex_scheme, OWL.versionInfo, Literal(str(extra["version"]))))

            for tc in extra.get("top_concepts") or []:
                tc_id = str(tc["id"])
                tc_uri = URIRef(f"{ex_base}{tc_id}")
                g.add((tc_uri, RDF.type, SKOS.Concept))
                g.add((tc_uri, SKOS.inScheme, ex_scheme))
                g.add((tc_uri, SKOS.topConceptOf, ex_scheme))
                g.add((ex_scheme, SKOS.hasTopConcept, tc_uri))
                g.add((tc_uri, SKOS.notation, Literal(tc_id)))
                g.add((tc_uri, SKOS.prefLabel, Literal(str(tc["pref_label"]), lang="en")))

            for item in extra.get("concepts") or []:
                item_id = str(item["id"])
                item_uri = URIRef(f"{ex_base}{item_id}")
                g.add((item_uri, RDF.type, SKOS.Concept))
                g.add((item_uri, SKOS.inScheme, ex_scheme))
                g.add((item_uri, SKOS.notation, Literal(item_id)))
                g.add((item_uri, SKOS.prefLabel, Literal(str(item["pref_label"]), lang="en")))
                for alt in item.get("alt_labels") or []:
                    g.add((item_uri, SKOS.altLabel, Literal(str(alt), lang="en")))
                if item.get("definition"):
                    g.add((item_uri, SKOS.definition, Literal(str(item["definition"]), lang="en")))
                if item.get("scope_note"):
                    g.add((item_uri, SKOS.scopeNote, Literal(str(item["scope_note"]), lang="en")))
                if item.get("close_match"):
                    g.add((item_uri, SKOS.closeMatch, URIRef(str(item["close_match"]))))
                if item.get("broader"):
                    b_uri = URIRef(f"{ex_base}{item['broader']}")
                    g.add((item_uri, SKOS.broader, b_uri))
                    g.add((b_uri, SKOS.narrower, item_uri))
                else:
                    g.add((item_uri, SKOS.topConceptOf, ex_scheme))
                    g.add((ex_scheme, SKOS.hasTopConcept, item_uri))

    return g.serialize(format="turtle")
