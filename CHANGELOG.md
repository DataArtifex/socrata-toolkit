# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.6.1] - 2026-12-19

### Fixed
- Switched `SocrataServer.check_health()` to thread-safe `create_uncached_session()` (avoiding global `requests_cache.disabled()` monkey-patching races under concurrent polling).

## [0.6.0] - 2026-12-19

### Added
- Added `SocrataServer.check_health(level="health", timeout=10.0) -> ServerHealthReport` and `is_healthy()` backed by `dartfx-utils` (`dartfx.utils.health` and `dartfx.utils.network`) with `requests-cache` bypass, AIA intermediate CA repair, WAF/bot/parked-domain diagnostics, and TLS/availability reporting.
- Added `dartfx-utils` dependency to `pyproject.toml` and unit tests in `tests/test_health.py`.

### Changed
- Propagated dataset licenses to DCAT CSV/file/href distributions and SODA `DataService` in `DcatGenerator`.
- Aligned CDIF `CdifInstanceVariable` `name` to field name (`var.name`) and `alternate_name` to display label (`var.label`).

## [0.5.0] - 2026-12-06

### Added
- `SocrataCrosswalkReader` and declarative `socrata_crosswalk.yaml` mapping registered via `dartfx.crosswalk.readers` / `dartfx.crosswalk.mappings` entry points for `dartfx-crosswalk` (`socrata@2.1`).
- Extraction of SKOS custom-field FAIR metadata (`publisher_unit`, `contact_name`/`contact_email`, `spatial_coverage`, `temporal_coverage`, `license`, `access_rights`, `language`, `methodology`, `program_url`/`documentation_url`, `date_issued`, `alternate_identifier`) and column `cachedContents` statistics & `top` value code lists in `SocrataCrosswalkReader`.

## [0.4.0] - 2026-11-28

### Added
- SKOS-based FAIR ConceptScheme (`data/custom_concepts.yaml`) and additional Socrata vocabularies (`data/vocabularies.yaml`: column data types, asset types, native metadata fields) under `https://w3id.org/hvdnet/socrata/`, plus Skosmos-ready combined Turtle bundle (`data/socrata.ttl` via `render_concept_scheme_turtle()` / `socrata custom-fields concepts --ttl`).
- Extended per-server custom-field profiles (`data/servers/<hostname>.yaml`) scanned across all 62 known Socrata portals and summarized in `data/custom_fields.md` (`551` discovered custom fields, `370` mapped).
- `custom_fields.py` module with two-stage portal scanner (`scan_server_custom_fields()`, `scan_known_servers()`), offline profile remapper (`remap_saved_profiles()`), value normalizers (`normalize_iso_date()`, `normalize_frequency()`, `normalize_license_uri()`), and `resolve_custom_fields()`.
- `SocrataDataset.custom_fields`, `SocrataDataset.get_custom_field()`, `SocrataDataset.get_fair_metadata()`, and `SocrataServer.custom_fields_profile`.
- CLI `socrata custom-fields` subcommands (`concepts`, `show`, `scan`) and custom-field summary counts in `socrata info`.
- Graceful handling of non-tabular Socrata assets (`file`, `href`) across `SocrataDataset` (`require_tabular()` guards on `get_croissant()`, `get_ddi_codebook()`, `get_code()`, and `CdifGenerator.build_data_description()`, plus clean `get_markdown()`), `DcatGenerator` (file/href `dcat:Distribution`s without SODA `DataService`), and CLI (`dataset`, `variables`, `code`).
- Support for non-tabular Socrata assets (`file` and `href`) in `SocrataDataset` and `CdifGenerator.build_discovery()`, mapping `blobFilename`/`blobMimeType`/`blobFileSize` and `metadata.additionalAccessPoints` to `schema:DataDownload` distributions.
- Mapping of `metadata.custom_fields` (update frequency to `dcterms:accrualPeriodicity`, ISO 8601 temporal applicability to `schema:temporalCoverage`, contact name/email to `schema:contactPoint`, publisher/agency to `schema:publisher`, and unmapped fields to `schema:additionalProperty`) and `metadata.attachments` to `schema:relatedLink`.
- `SocrataDataset.soda_csv_url` for SoQL CSV queries (used by `get_croissant()`).

### Changed
- Wired `SocrataDataset.get_fair_metadata()` / `resolve_custom_fields()` into `CdifGenerator`, `DcatGenerator`, `SocrataDataset.get_croissant()`, and `SocrataDataset.get_ddi_codebook()` for unified FAIR crosswalk enrichment.
- Updated `SocrataDataset.csv_download_url` to `/api/views/{id}/rows.csv?accessType=DOWNLOAD` for full-dataset exports and aligned CDIF variable `schema:name` to the display label (`var.label`) with `fieldName` in `schema:alternateName`.
- Aligned CDIF conformance declarations to CDIF 2.0 (`https://w3id.org/cdif/core/2.0` + `discovery/2.0` or `data_description/2.0`).
- Emitted `CdifInstanceVariable` (`["schema:PropertyValue", "cdi:InstanceVariable"]`) with `cdif:physicalDataType` (including `geosparql:wktLiteral` for geometry columns) in both Discovery and Data Description profiles, removing Socrata datatypes from `schema:propertyID`.
- Marked portal-level `domains` (`DefinedTerm` with `schema:about="portal-level value"`) and portal-level `geocoverage` (`Place` with `schema:description="portal-level value"`).
- Updated San Francisco portal references from `data.sfgov.org` to `data.sf.gov`.

### Fixed
- Made Socrata timestamp properties (`created_at`, `publication_date`, `rows_updated_at`, `view_last_modified`) timezone-aware in UTC.

## [0.3.0] - 2026-11-23

### Added
- Rich interactive CLI (`dartfx-socrata`, `socrata`) built with Typer and Rich (`servers`/`list`, `info`, `search`/`catalog`, `dataset`/`show`/`inspect`, `variables`/`columns`, `metadata`, `export`, `code`/`codegen`, `version`), displaying `--help` automatically when invoked without arguments.
- Community-maintained Socrata portals registry (`data/servers.yaml`, bundled as package data) with 62 verified worldwide portals, custodian ROR identifiers, GeoNames coverage, and domain tags (`load_bundled_servers_yaml()`, `get_known_servers()`).
- CDIF metadata export via `dartfx-cdif` (`CdifGenerator`, `SocrataDataset.get_cdif()`), supporting **CDIF Discovery** (`cdif-discovery` / `cdif`) and **CDIF Data Description** (`cdif-data-description`) profiles, plus `cdif-discovery` output in `search`.
- Multi-profile DCAT support (`us`, `w3c`, `ap`, `ap-hvd`) in `DcatGenerator` and `--flavor` CLI option (`json`, `json-ld`, `ttl`, `xml`, `n3`) for metadata serialization.
- Dedicated `export` command for dataset data records (CSV/JSON) with SoQL query options (`--limit`, `--where`, `--select`, `--order`).
- Crosswalk documentation (`docs/source/cdif.md`), technical architecture guide (`IMPLEMENTATION.md`), and expanded test suites (`tests/test_cli.py`, `tests/test_cdif.py`).

### Changed
- Made `metadata` the canonical command for metadata export with the native Socrata JSON format (`socrata`) as default; reserved `export` for data records.
- Replaced hardcoded `SERVERS` constant with dynamic loading from `data/servers.yaml` (preserving `SERVERS` for backward compatibility).
- Replaced `mypy` with `pyrefly` for static type checking across source, tests, pre-commit, and CI workflows.

### Fixed
- Resolved `pyrefly` type-checking errors and warnings across `cdif.py`, `cli.py`, `dcat.py`, and `socrata.py`, and added `types-PyYAML` dev dependency.
- Normalized ANSI color codes in CLI help tests for reliable execution in CI environments.
- Updated `.pre-commit-config.yaml` fixture exclusions and executable permissions on `scripts/precommit_uv_run.sh`.

## [0.0.1] - 2026-11-23

### Added
- CDIF metadata export via `dartfx-cdif` (`CdifGenerator` and `SocrataDataset.get_cdif()`), supporting both **CDIF Discovery** (`cdif-discovery` / `cdif`) and **CDIF Data Description** (`cdif-data-description`) profiles.
- `--flavor` CLI option (`json`, `json-ld`, `ttl`, `xml`, `n3`) for multi-serialization metadata outputs (`metadata` and `search`).
- `cdif-discovery` output format in `socrata search --format`.
- Comprehensive Socrata-to-CDIF crosswalk documentation (`docs/source/cdif.md`) and unit/CLI tests (`tests/test_cdif.py`).
- Rich interactive Command-Line Interface (`dartfx-socrata`, `socrata`) built with Typer and Rich.
- `servers` (`list`): Command to list and filter known worldwide Socrata open data portals.
- `info`: Command to inspect portal status, metadata, and probe catalog dataset volume.
- `search` (`catalog`): Command to query the Socrata Discovery API with free-text keyword search, domain categories, sorting, and pagination.
- `dataset` (`show`, `inspect`): Command to display dataset metadata overview, licensing, URLs, and column summaries.
- `variables` (`columns`): Command to inspect detailed variable schema, data types, render types, cardinality, and top value distributions.
- `export` (`metadata`): Command to export dataset metadata to W3C DCAT (Turtle, JSON-LD, XML, N-Triples), ML Croissant, DDI-Codebook 2.5, Markdown, or JSON.
- `code` (`codegen`): Command to generate client access scripts in Python (pandas/sodapy), R (RSocrata), Stata, SAS, Ruby, .NET, PowerShell, and jQuery.
- Multi-format output support (`table`, `json`, `csv`, `markdown`) and file export (`--output / -o`).
- Comprehensive CLI test suite (`tests/test_cli.py`) with 33 test cases.
- Dedicated `IMPLEMENTATION.md` detailing technical architecture.
- Package entry points in `pyproject.toml` for `dartfx-socrata` and `socrata`.
