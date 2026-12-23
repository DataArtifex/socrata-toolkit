import importlib.resources
import json
import logging
import os
import time
import typing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import mlcroissant as mlc
import requests
import yaml  # type: ignore[import-untyped]
from jinja2 import Environment, FileSystemLoader
from markdownify import markdownify
from pydantic import BaseModel, Field, PrivateAttr

from dartfx.utils.health import (
    ProbeCheck,
    ProbeLevel,
    ServerHealthReport,
    derive_status_from_checks,
)
from dartfx.utils.network import (
    HealthErrorCategory,
    TlsStatus,
    classify_availability,
    classify_exception,
    classify_ssl_error,
    create_uncached_session,
    diagnose_http_response,
    resolve_aia_intermediate_ca,
)
from dartfx.utils.xml import escape

jinja_env = Environment(loader=FileSystemLoader(os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")))

CODE_ENVIRONMENTS: dict[str, tuple[str, str, str]] = {
    "python": ("python-pandas", "python", "py"),
    "python-pandas": ("python-pandas", "python", "py"),
    "pandas": ("python-pandas", "python", "py"),
    "py": ("python-pandas", "python", "py"),
    "polars": ("python-polars", "python", "py"),
    "python-polars": ("python-polars", "python", "py"),
    "pl": ("python-polars", "python", "py"),
    "requests": ("python-requests", "python", "py"),
    "python-requests": ("python-requests", "python", "py"),
    "r": ("r-socrata", "r", "R"),
    "r-socrata": ("r-socrata", "r", "R"),
    "rsocrata": ("r-socrata", "r", "R"),
    "curl": ("curl", "bash", "sh"),
    "sh": ("curl", "bash", "sh"),
    "bash": ("curl", "bash", "sh"),
    "javascript": ("javascript", "javascript", "js"),
    "js": ("javascript", "javascript", "js"),
    "fetch": ("javascript", "javascript", "js"),
    "jquery": ("jquery", "javascript", "js"),
    "duckdb": ("duckdb", "sql", "sql"),
    "sql": ("duckdb", "sql", "sql"),
    "ruby": ("soda-ruby", "ruby", "rb"),
    "soda-ruby": ("soda-ruby", "ruby", "rb"),
    "rb": ("soda-ruby", "ruby", "rb"),
    "dotnet": ("soda-dotnet", "csharp", "cs"),
    "soda-dotnet": ("soda-dotnet", "csharp", "cs"),
    "csharp": ("soda-dotnet", "csharp", "cs"),
    "cs": ("soda-dotnet", "csharp", "cs"),
    ".net": ("soda-dotnet", "csharp", "cs"),
    "stata": ("stata", "stata", "do"),
    "do": ("stata", "stata", "do"),
    "sas": ("sas", "sas", "sas"),
    "powershell": ("powershell", "powershell", "ps1"),
    "ps": ("powershell", "powershell", "ps1"),
    "ps1": ("powershell", "powershell", "ps1"),
}


def resolve_code_environment(environment: str) -> tuple[str, str, str]:
    """Resolve an environment name or alias into ``(template_name, lexer_name, file_extension)``."""
    cleaned = environment.strip().lower()
    if cleaned not in CODE_ENVIRONMENTS:
        supported = ", ".join(sorted({v[0] for v in CODE_ENVIRONMENTS.values()}))
        raise ValueError(f"Unsupported environment: {environment}. Supported: {supported}")
    return CODE_ENVIRONMENTS[cleaned]


def render_code_template(
    host: str,
    dataset_id: str,
    environment: str,
    dataset_name: str | None = None,
    landing_page: str | None = None,
    options: dict[str, Any] | None = None,
) -> str:
    """Render a Jinja2 client code snippet for a Socrata dataset."""
    target_env, _lexer, _ext = resolve_code_environment(environment)
    template_file = f"generate_{target_env}.j2"
    template_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", template_file)
    if not os.path.isfile(template_path):
        raise ValueError(f"Unsupported environment: {environment}.")
    opts = options or {}
    template = jinja_env.get_template(template_file)
    return template.render(
        host=host,
        dataset_id=dataset_id,
        dataset_name=dataset_name,
        landing_page=landing_page,
        limit=opts.get("limit", 5000),
        app_token=opts.get("app_token"),
        where=opts.get("where"),
        select=opts.get("select"),
        options=opts,
    )


class SocrataApiError(Exception):
    """Custom exception for Socrata API errors."""

    def __init__(
        self,
        message: str,
        url: str | None = None,
        status_code: int | None = None,
        response: str | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.url = url
        self.status_code = status_code
        self.response = response

    def __str__(self) -> str:
        base_message = f"SocrataApiError: {self.message}"
        if self.url is not None:
            base_message += f" (URL: {self.url})"
        if self.status_code is not None:
            base_message += f" (Status Code: {self.status_code})"
        if self.response is not None:
            base_message += f" (Response: {self.response})"
        return base_message


def load_bundled_servers_yaml(path: str | Path | None = None) -> list[dict[str, Any]]:
    """Load Socrata servers registry from bundled or local servers.yaml file."""
    # 1. Direct path argument
    if path:
        p = Path(path)
        if p.is_file():
            try:
                with open(p, encoding="utf-8") as f:
                    content = yaml.safe_load(f)
                    if isinstance(content, list):
                        return content
                    if isinstance(content, dict):
                        candidates = content.get("servers") or content.get("portals")
                        if isinstance(candidates, list):
                            return candidates
            except Exception as e:
                logging.debug(f"Failed loading servers from path ({p}): {e}")

    # 2. Environment variable override
    env_path = os.environ.get("SOCRATA_SERVERS_FILE")
    if env_path and Path(env_path).is_file():
        try:
            with open(env_path, encoding="utf-8") as f:
                content = yaml.safe_load(f)
                if isinstance(content, list):
                    return content
                if isinstance(content, dict):
                    candidates = content.get("servers") or content.get("portals")
                    if isinstance(candidates, list):
                        return candidates
        except Exception as e:
            logging.debug(f"Failed loading servers from SOCRATA_SERVERS_FILE ({env_path}): {e}")

    # 3. Package resources (wheel / installed package)
    try:
        pkg_files = importlib.resources.files("dartfx.socrata")
        for rel_loc in [("data", "servers.yaml"), ("data", "data.yaml"), ("servers.yaml",)]:
            pkg_yaml = pkg_files.joinpath(*rel_loc)
            if pkg_yaml.is_file():
                content = yaml.safe_load(pkg_yaml.read_text(encoding="utf-8"))
                if isinstance(content, list):
                    return content
                if isinstance(content, dict):
                    candidates = content.get("servers") or content.get("portals")
                    if isinstance(candidates, list):
                        return candidates
    except Exception as e:
        logging.debug(f"Failed loading packaged servers.yaml: {e}")

    # 4. Source repository root (development checkout)
    for rel_path in [("data", "servers.yaml"), ("data", "data.yaml"), ("servers.yaml",)]:
        try:
            repo_file = Path(__file__).resolve().parents[3].joinpath(*rel_path)
            if repo_file.is_file():
                with open(repo_file, encoding="utf-8") as f:
                    content = yaml.safe_load(f)
                    if isinstance(content, list):
                        return content
                    if isinstance(content, dict):
                        candidates = content.get("servers") or content.get("portals")
                        if isinstance(candidates, list):
                            return candidates
        except Exception as e:
            logging.debug(f"Failed loading repo servers.yaml ({rel_path}): {e}")

    # 5. Current working directory
    for rel_path in [("data", "servers.yaml"), ("data", "data.yaml"), ("servers.yaml",), ("data.yaml",)]:
        try:
            cwd_file = Path.cwd().joinpath(*rel_path)
            if cwd_file.is_file():
                with open(cwd_file, encoding="utf-8") as f:
                    content = yaml.safe_load(f)
                    if isinstance(content, list):
                        return content
                    if isinstance(content, dict):
                        candidates = content.get("servers") or content.get("portals")
                        if isinstance(candidates, list):
                            return candidates
        except Exception as e:
            logging.debug(f"Failed loading cwd servers.yaml ({rel_path}): {e}")

    return []


def get_known_servers(path: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """Return dictionary of known Socrata servers keyed by hostname."""
    items = load_bundled_servers_yaml(path)
    result: dict[str, dict[str, Any]] = {}
    for item in items:
        host = str(item.get("hostname", "")).strip()
        if not host:
            continue
        custodian = item.get("custodian") or {}
        publishers: list[str] = []
        if isinstance(custodian, dict) and custodian.get("name"):
            publishers.append(str(custodian["name"]))
            if custodian.get("url"):
                publishers.append(str(custodian["url"]))
        elif item.get("name"):
            publishers.append(str(item["name"]))

        geocov = item.get("geocoverage") or {}
        spatial: list[str] = []
        if isinstance(geocov, dict):
            if geocov.get("description"):
                spatial.append(str(geocov["description"]))
            for gn in geocov.get("geonames") or []:
                spatial.append(str(gn))

        entry = dict(item)
        entry["publisher"] = publishers
        entry["spatial"] = spatial
        result[host] = entry
    return result


SERVERS: dict[str, dict[str, Any]] = get_known_servers()


class SocrataServer(BaseModel):
    host: str
    name: str | None = Field(default=None)
    disk_cache_root: str | None = Field(default=None)  # a directory will be created here for this server
    _in_memory_cache: dict[str, Any] = PrivateAttr(default_factory=dict)

    # attributes not available in Dataset metadata
    publisher: list[str] = Field(default_factory=list)
    spatial: list[str] = Field(default_factory=list)
    country_code: str | None = Field(default=None)
    custodian: dict[str, Any] = Field(default_factory=dict)
    geocoverage: dict[str, Any] = Field(default_factory=dict)
    domains: list[str] = Field(default_factory=list)
    _custom_fields_profile: Any = PrivateAttr(default=None)
    _custom_fields_profile_loaded: bool = PrivateAttr(default=False)

    def model_post_init(self, __context: Any) -> None:
        # set metadata for known servers
        if self.host in SERVERS:
            known = SERVERS[self.host]
            self.name = str(known.get("name", self.host))
            self.publisher = list(known.get("publisher", []))
            self.spatial = list(known.get("spatial", []))
            self.country_code = known.get("country_code")
            self.custodian = dict(known.get("custodian") or {})
            self.geocoverage = dict(known.get("geocoverage") or {})
            self.domains = list(known.get("domains") or [])
        else:
            self.name = self.host
            self.publisher = [self.host_url]

    @property
    def disk_cache_dir(self) -> str | None:
        if self.disk_cache_root:
            if os.path.isdir(self.disk_cache_root):
                if self.disk_cache_root:
                    path = os.path.join(self.disk_cache_root, self.host)
                    os.makedirs(path, exist_ok=True)
                    return path
            else:
                raise ValueError(f"Cache root directory does not exist: {self.disk_cache_root}")
        return None

    @property
    def memory_cache(self) -> dict[str, Any]:
        return self._in_memory_cache

    @property
    def host_url(self) -> str:
        return f"https://{self.host}"

    @property
    def custom_fields_profile(self) -> Any:
        """Lazily load the extended per-server custom-fields profile if available."""
        if not self._custom_fields_profile_loaded:
            from .custom_fields import load_server_profile

            self._custom_fields_profile = load_server_profile(self.host)
            self._custom_fields_profile_loaded = True
        return self._custom_fields_profile

    def get_dataset_info(self, dataset_id: str, refresh: bool = False) -> dict[str, Any]:
        # check if in memory cache
        if dataset_id in self.memory_cache and not refresh:
            return typing.cast(dict[str, Any], self.memory_cache[dataset_id])
        # init local file if cache is enabled
        file_name = f"{dataset_id}.json"
        file_path = os.path.join(self.disk_cache_dir, file_name) if self.disk_cache_dir else None
        if file_path and os.path.isfile(file_path) and not refresh:
            # load from disk cache
            logging.debug(f"Loading from disk cache {file_path}")
            with open(file_path) as f:
                data = typing.cast(dict[str, Any], json.load(f))
                self.memory_cache[dataset_id] = data
                return data
        else:
            # retrieve from server
            url = f"https://{self.host}/api/views/{file_name}"
            results = requests.get(url)
            if results.status_code == 200:
                data = typing.cast(dict[str, Any], results.json())
                # save to disk cache if enabled
                if file_path:  # save to local cache if enabled
                    with open(file_path, "w") as f:
                        json.dump(data, f, indent=4)
                # save to in memory cache
                self.memory_cache[dataset_id] = data
                return data
            else:
                raise SocrataApiError("Error getting dataset info", url, results.status_code, results.text)
        return {}

    def search_datasets(
        self,
        q: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
        order: str | None = None,
        sort_order: str | None = None,
        categories: str | None = None,
        domains: str | None = None,
    ) -> dict[str, Any]:
        """Calls the Socrata Discovery API.

        See https://dev.socrata.com/docs/other/discovery

        Raises:
            SocrataApiError: Error when calling the API
        """
        # use search_context= , not domain=
        url = f"https://{self.host}/api/catalog/v1?search_context={self.host}&only=datasets"
        if q:
            url += f"&q={quote(q)}"
        if categories:
            url += f"&categories={quote(categories)}"
        if domains:
            url += f"&domains={quote(domains)}"
        if limit:
            url += f"&limit={limit}"
        if offset:
            url += f"&offset={offset}"
        if order:
            valid_order = [
                "name",
                "owner",
                "dataset_id",
                "datatype",
                "domain_category",
                "page_views_total",
                "page_views_last_month",
                "page_views_last_week",
                "updatedAt",
                "createdAt",
            ]
            if order not in valid_order:
                raise SocrataApiError(f"sort must be one of {valid_order}")
            url += f"&order={order}"
            if sort_order:
                sort_order = sort_order.upper()
                if sort_order not in ["ASC", "DESC"]:
                    raise SocrataApiError("sort_order must be 'asc' or 'desc'")
                url += f"+{sort_order}"
        logging.debug(f"Calling {url}")
        results = requests.get(url)
        if results.status_code == 200:
            data = typing.cast(dict[str, Any], results.json())
            return data
        else:
            raise SocrataApiError("Search error", url, results.status_code, results.text)

    def check_health(self, level: ProbeLevel = "health", timeout: float = 10.0) -> ServerHealthReport:
        """Probe this Socrata portal and return a harmonized :class:`ServerHealthReport`.

        Uses ``bypass_requests_cache()`` so probes always hit the live upstream server.
        """
        base_url = self.host_url
        discovery_url = f"{base_url}/api/catalog/v1?search_context={self.host}&limit=0"
        checks: dict[str, ProbeCheck] = {}
        extended: dict[str, Any] = {
            "country_code": self.country_code,
            "domains": list(self.domains),
            "has_custom_fields_profile": self.custom_fields_profile is not None,
        }

        reachable = False
        tls_valid: bool | None = None
        tls_status: TlsStatus = "unknown"
        tls_error: str | None = None
        requires_auth = False
        blocking_provider: str | None = None
        error_category: HealthErrorCategory | None = None
        error: str | None = None
        http_status: int | None = None
        latency_ms: float | None = None
        dataset_count: int | None = None
        asset_count: int | None = None

        with create_uncached_session() as http:
            t0 = time.perf_counter()
            try:
                try:
                    resp = http.get(discovery_url, timeout=timeout)
                    tls_valid = True
                    tls_status = "valid"
                except Exception as ssl_exc:
                    cat, msg, is_ssl = classify_exception(ssl_exc)
                    if is_ssl and classify_ssl_error(ssl_exc) == "incomplete_chain":
                        bundle = resolve_aia_intermediate_ca(self.host, timeout=min(5.0, timeout))
                        if bundle is not None:
                            resp = http.get(discovery_url, timeout=timeout, verify=str(bundle))
                            tls_valid = True
                            tls_status = "repaired_aia"
                            tls_error = msg
                            extended["aia_repaired"] = True
                            checks["tls"] = ProbeCheck(
                                status="warn",
                                endpoint=base_url,
                                message="Incomplete TLS chain repaired via AIA intermediate CA",
                            )
                        else:
                            raise
                    else:
                        raise

                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                http_status = resp.status_code
                reachable = True
                body = resp.text or ""
                final_url = str(getattr(resp, "url", discovery_url))
                resp_headers = getattr(resp, "headers", None) or {}

                diag = diagnose_http_response(self.host, resp.status_code, resp_headers, body, final_url=final_url)
                if diag is not None:
                    error_category = diag.error_category
                    blocking_provider = diag.blocking_provider
                    error = diag.message
                    if diag.error_category == "auth_required":
                        requires_auth = True
                    checks["discovery_api"] = ProbeCheck(
                        status="warn" if diag.error_category == "auth_required" else "fail",
                        endpoint=discovery_url,
                        http_status=resp.status_code,
                        latency_ms=latency_ms,
                        message=error,
                    )
                elif resp.status_code == 200:
                    try:
                        data = resp.json()
                    except Exception:
                        error_category = "invalid_response"
                        error = "Discovery API did not return valid JSON"
                        checks["discovery_api"] = ProbeCheck(
                            status="fail",
                            endpoint=discovery_url,
                            http_status=resp.status_code,
                            latency_ms=latency_ms,
                            message=error,
                        )
                    else:
                        if isinstance(data, dict) and ("results" in data or "resultSetSize" in data):
                            raw_size = data.get("resultSetSize")
                            if isinstance(raw_size, int):
                                asset_count = raw_size
                                extended["asset_count"] = asset_count
                            checks["discovery_api"] = ProbeCheck(
                                status="pass",
                                endpoint=discovery_url,
                                http_status=resp.status_code,
                                latency_ms=latency_ms,
                                observed_value=asset_count,
                                observed_unit="assets" if asset_count is not None else None,
                            )
                        else:
                            error_category = "invalid_response"
                            error = "Discovery API JSON missing expected keys ('results' / 'resultSetSize')"
                            checks["discovery_api"] = ProbeCheck(
                                status="fail",
                                endpoint=discovery_url,
                                http_status=resp.status_code,
                                latency_ms=latency_ms,
                                message=error,
                            )
                else:
                    error_category = "http_error"
                    error = f"HTTP {resp.status_code} from Socrata Discovery API"
                    checks["discovery_api"] = ProbeCheck(
                        status="fail",
                        endpoint=discovery_url,
                        http_status=resp.status_code,
                        latency_ms=latency_ms,
                        message=error,
                    )
            except Exception as exc:
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                cat, msg, is_ssl = classify_exception(exc)
                error_category = cat
                error = msg
                if is_ssl:
                    tls_valid = False
                    tls_status = classify_ssl_error(exc)
                    tls_error = msg
                checks["discovery_api"] = ProbeCheck(
                    status="fail",
                    endpoint=discovery_url,
                    latency_ms=latency_ms,
                    message=msg,
                )

            if level == "status" and reachable and error_category is None:
                ds_url = f"{base_url}/api/catalog/v1?search_context={self.host}&only=datasets&limit=0"
                t_ds = time.perf_counter()
                try:
                    ds_resp = http.get(ds_url, timeout=timeout)
                    ds_latency = round((time.perf_counter() - t_ds) * 1000.0, 2)
                    if ds_resp.status_code == 200:
                        ds_data = ds_resp.json()
                        if isinstance(ds_data, dict) and isinstance(ds_data.get("resultSetSize"), int):
                            dataset_count = ds_data["resultSetSize"]
                            checks["datasets"] = ProbeCheck(
                                status="pass",
                                endpoint=ds_url,
                                http_status=ds_resp.status_code,
                                latency_ms=ds_latency,
                                observed_value=dataset_count,
                                observed_unit="datasets",
                            )
                    else:
                        checks["datasets"] = ProbeCheck(
                            status="warn",
                            endpoint=ds_url,
                            http_status=ds_resp.status_code,
                            latency_ms=ds_latency,
                            message=f"HTTP {ds_resp.status_code}",
                        )
                except Exception as exc:
                    ds_latency = round((time.perf_counter() - t_ds) * 1000.0, 2)
                    checks["datasets"] = ProbeCheck(
                        status="warn",
                        endpoint=ds_url,
                        latency_ms=ds_latency,
                        message=str(exc),
                    )

        status = derive_status_from_checks(
            checks,
            reachable=reachable,
            requires_auth=requires_auth,
            tls_valid=tls_valid,
            tls_status=tls_status,
        )
        availability = classify_availability(
            reachable=reachable,
            status=status,
            error_category=error_category,
            requires_auth=requires_auth,
        )
        return ServerHealthReport(
            server_id=self.host,
            host=self.host,
            url=base_url,
            platform="socrata",
            status=status,
            healthy=status in ("pass", "warn"),
            availability=availability,
            level=level,
            source="live",
            reachable=reachable,
            http_status=http_status,
            latency_ms=latency_ms,
            tls_valid=tls_valid,
            tls_status=tls_status,
            tls_error=tls_error,
            requires_auth=requires_auth,
            blocking_provider=blocking_provider,
            error_category=error_category,
            error=error,
            dataset_count=dataset_count,
            checks=checks,
            extended=extended,
        )

    def is_healthy(self, timeout: float = 5.0) -> bool:
        """Return ``True`` when the Socrata Discovery API responds with a healthy status."""
        return self.check_health(level="liveness", timeout=timeout).healthy


class SocrataDataset(BaseModel):
    server: SocrataServer
    id: str
    _data: dict[str, Any] = PrivateAttr(default_factory=dict)
    _variables: list["SocrataVariable"] = PrivateAttr(default_factory=list)

    def model_post_init(self, __context: Any) -> None:
        self._data = self.server.get_dataset_info(self.id)

    @property
    def is_tabular(self) -> bool:
        """Return True if this asset is a tabular dataset with columns."""
        if self.asset_type == "dataset":
            return True
        return self.asset_type is None and bool(self._data.get("columns"))

    @property
    def api_foundry_url(self) -> str:
        return f"https://dev.socrata.com/foundry/{self.server.host}/{self.id}"

    @property
    def api_endpoint_url(self) -> str:
        return f"https://{self.server.host}/resource/{self.id}.json"

    @property
    def soda_csv_url(self) -> str:
        """Return the SODA query CSV endpoint (supports SoQL parameters like ``$select``)."""
        return f"https://{self.server.host}/resource/{self.id}.csv"

    @property
    def csv_download_url(self) -> str:
        """Return the full-dataset CSV export URL (no 1,000-row SODA paging limit)."""
        return f"https://{self.server.host}/api/views/{self.id}/rows.csv?accessType=DOWNLOAD"

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    @property
    def asset_type(self) -> str | None:
        return self._data.get("assetType")

    @property
    def attribution(self) -> str | None:
        value = self._data.get("attribution")
        return value if isinstance(value, str) else None

    @property
    def attribution_link(self) -> str | None:
        value = self._data.get("attributionLink")
        return value if isinstance(value, str) else None

    @property
    def category(self) -> str | None:
        value = self._data.get("category")
        return value if isinstance(value, str) else None

    @property
    def created_at(self) -> datetime | None:
        timestamp = self._data.get("createdAt")
        if isinstance(timestamp, int | float):
            return datetime.fromtimestamp(float(timestamp), tz=UTC)
        return None

    @property
    def description(self) -> str | None:
        return self._data.get("description")

    @property
    def custom_fields(self) -> dict[str, dict[str, Any]]:
        """Return ``metadata.custom_fields`` as a normalized two-level dictionary."""
        metadata = self._data.get("metadata")
        if not isinstance(metadata, dict):
            return {}
        raw = metadata.get("custom_fields")
        if not isinstance(raw, dict):
            return {}
        result: dict[str, dict[str, Any]] = {}
        for section, fields in raw.items():
            if isinstance(fields, dict):
                result[str(section)] = {str(k): v for k, v in fields.items()}
        return result

    def get_custom_field(self, section: str, field: str) -> Any:
        """Return a specific custom field value by section and field name, or None."""
        sec = self.custom_fields.get(section)
        if not sec:
            return None
        return sec.get(field)

    def get_fair_metadata(self) -> dict[str, list[Any]]:
        """Resolve ``metadata.custom_fields`` into FAIR concepts using the server profile."""
        from .custom_fields import resolve_custom_fields

        resolved, _unmapped = resolve_custom_fields(
            self.custom_fields,
            profile=self.server.custom_fields_profile,
        )
        return dict(resolved)

    @property
    def landing_page(self) -> str:
        # category = self._data.get("category").replace(" ", "-")
        # name = self._data.get("name").replace(" ", "-")
        # return f"https://{self.server.host}/{category}/{name}/{self.id}"
        return f"https://{self.server.host}/d/{self.id}"

    @property
    def license(self) -> str:
        """Combines available license properties or returns Unknown if not available"""
        license_terms = [x for x in [self.license_name, self.license_id, self.license_link] if x is not None]
        if license_terms:
            license_value = ", ".join(license_terms)
        else:
            license_value = "Unknown"
        return license_value

    @property
    def license_id(self) -> str | None:
        value = self._data.get("licenseId")
        if isinstance(value, str):
            return value
        return None

    @property
    def license_name(self) -> str | None:
        license_obj = self._data.get("license")
        if isinstance(license_obj, dict):
            return license_obj.get("name")
        return None

    @property
    def license_link(self) -> str | None:
        license_obj = self._data.get("license")
        if isinstance(license_obj, dict):
            return license_obj.get("termsLink")
        return None

    @property
    def name(self) -> str:
        return str(self._data.get("name") or self.id)

    @property
    def publication_date(self) -> datetime | None:
        timestamp = self._data.get("publicationDate")
        if isinstance(timestamp, int | float):
            return datetime.fromtimestamp(float(timestamp), tz=UTC)
        return None

    @property
    def rows_updated_at(self) -> datetime | None:
        timestamp = self._data.get("rowsUpdatedAt")
        if isinstance(timestamp, int | float):
            return datetime.fromtimestamp(float(timestamp), tz=UTC)
        return None

    @property
    def row_identifier_column_id(self) -> int | None:
        value = self._data.get("rowIdentifierColumnId")
        if value is None:
            metadata = self._data.get("metadata")
            if isinstance(metadata, dict):
                value = metadata.get("rowIdentifier")
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
        return None

    @property
    def tags(self) -> list[str] | None:
        return self._data.get("tags")

    @property
    def variables(self) -> list["SocrataVariable"]:
        if not self._variables:
            self._variables = []
            for index, _column in enumerate(self._data.get("columns") or []):
                self._variables.append(SocrataVariable(dataset=self, index=index))
        return self._variables

    @property
    def view_last_modified(self) -> datetime | None:
        timestamp = self._data.get("viewLastModified")
        if isinstance(timestamp, int | float):
            return datetime.fromtimestamp(float(timestamp), tz=UTC)
        return None

    @property
    def blob_filename(self) -> str | None:
        value = self._data.get("blobFilename")
        return value if isinstance(value, str) and value else None

    @property
    def blob_mime_type(self) -> str | None:
        value = self._data.get("blobMimeType")
        return value if isinstance(value, str) and value else None

    @property
    def blob_file_size(self) -> int | None:
        value = self._data.get("blobFileSize")
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
        return None

    @property
    def file_download_url(self) -> str | None:
        if self.asset_type != "file":
            return None
        if self.blob_mime_type:
            return f"https://{self.server.host}/download/{self.id}/{quote(self.blob_mime_type, safe='')}"
        blob_id = self._data.get("blobId")
        if isinstance(blob_id, str) and blob_id:
            return f"https://{self.server.host}/api/views/{self.id}/files/{blob_id}"
        return None

    @property
    def additional_access_points(self) -> list[dict[str, Any]]:
        metadata = self._data.get("metadata")
        if not isinstance(metadata, dict):
            return []
        points = metadata.get("additionalAccessPoints")
        if isinstance(points, list):
            return [p for p in points if isinstance(p, dict)]
        access_points = metadata.get("accessPoints")
        if isinstance(access_points, dict) and access_points:
            return [{"urls": access_points}]
        return []

    @property
    def attachments(self) -> list[dict[str, Any]]:
        metadata = self._data.get("metadata")
        if not isinstance(metadata, dict):
            return []
        att = metadata.get("attachments")
        if isinstance(att, list):
            return [a for a in att if isinstance(a, dict)]
        return []

    def require_tabular(self, operation: str) -> None:
        """Raise ValueError if this asset is not a tabular dataset."""
        if not self.is_tabular:
            raise ValueError(
                f"{operation} requires a tabular dataset (assetType='dataset'); "
                f"got assetType={self.asset_type!r} for '{self.id}'."
            )

    def get_code(self, environment: str, options: dict[str, Any] | None = None, *_args: Any, **_kwargs: Any) -> str:
        """Generates code/script for a given environment."""
        self.require_tabular("Client code generation")
        return render_code_template(
            host=self.server.host,
            dataset_id=self.id,
            environment=environment,
            dataset_name=self.name,
            landing_page=self.landing_page,
            options=options,
        )

    def get_cdif(
        self,
        profile: str = "discovery",
        include_computed: bool = False,
        include_stats: bool = True,
        include_codes: bool = False,
        max_codes: int = 20,
    ) -> Any:
        """Generate a CDIF metadata model for this dataset.

        Args:
            profile: Target CDIF profile ('discovery' or 'data_description').
            include_computed: Include Socrata computed columns.
            include_stats: Include dataset/variable statistics (Data Description profile).
            include_codes: Include top value frequency categories (Data Description profile).
            max_codes: Maximum number of top categories per variable.

        Returns:
            CdifDiscoveryDataset or CdifDataDescriptionDataset instance.
        """
        from .cdif import CdifGenerator

        generator = CdifGenerator(server=self.server)
        normalized = profile.strip().lower().replace("-", "_")
        if normalized in ("discovery", "cdif_discovery"):
            return generator.build_discovery(self, include_computed=include_computed)
        if normalized in ("data_description", "datadescription", "cdif_data_description"):
            return generator.build_data_description(
                self,
                include_computed=include_computed,
                include_stats=include_stats,
                include_codes=include_codes,
                max_codes=max_codes,
            )
        raise ValueError(f"Unsupported CDIF profile: {profile}. Use 'discovery' or 'data_description'.")

    def get_croissant(
        self,
        include_computed: bool = False,
        include_codes: bool = True,
        max_codes: int = 100,
        include_variables: bool = True,
        max_variables: int | None = None,
    ) -> mlc.Metadata:
        self.require_tabular("Croissant metadata")
        context = mlc.Context()
        context.is_live_dataset = True
        # selected variables
        selected_variables = []
        selected_variables_names = []
        if include_variables:
            for variable in self.variables:
                if variable.is_deleted:
                    continue
                if variable.is_computed and not include_computed:
                    continue
                selected_variables.append(variable)
                selected_variables_names.append(variable.name)
            if max_variables is not None:
                limit = max(0, max_variables)
                selected_variables = selected_variables[:limit]
                selected_variables_names = selected_variables_names[:limit]
        # metadata
        publishers: list[mlc.Organization | mlc.Person] = [
            mlc.Organization(name=pub, url=self.server.host) for pub in self.server.publisher
        ]
        rows_updated_at = self.rows_updated_at
        publication_date = self.publication_date
        fair_meta = self.get_fair_metadata()
        if publication_date is None and fair_meta.get("date_issued") and fair_meta["date_issued"][0].normalized_value:
            try:
                publication_date = datetime.fromisoformat(fair_meta["date_issued"][0].normalized_value)
            except ValueError:
                publication_date = None
        croissant_license: list[Any] | None = None
        if self.license != "Unknown":
            croissant_license = [self.license]
        elif fair_meta.get("license"):
            lic_item = fair_meta["license"][0]
            croissant_license = [lic_item.normalized_value or lic_item.value]
        metadata_version = int(rows_updated_at.timestamp()) if rows_updated_at else int(datetime.now().timestamp())
        # distribution
        content_url = self.soda_csv_url
        if not include_computed:
            content_url += f"?$select={','.join(selected_variables_names)}"
        csv_file = mlc.FileObject(
            ctx=context,
            id=self.id + ".csv",
            name=self.name + ".csv",
            content_url=content_url,
            encoding_formats=[mlc.EncodingFormat.CSV],
        )
        distribution: list[mlc.FileObject | mlc.FileSet] = [csv_file]
        metadata = mlc.Metadata(
            ctx=context,
            id=self.id,
            name=self.name,
            description=markdownify(self.description) if self.description else None,
            cite_as=f"{self.name}, {self.server.name}, {self.landing_page}",
            date_modified=rows_updated_at,
            date_published=publication_date,
            license=croissant_license,
            publisher=publishers,
            version=str(metadata_version),
            distribution=distribution,
        )
        # fields and record set
        fields = []
        classifications_record_sets = []
        for variable in selected_variables:
            croissant_dt = variable.croissant_data_type
            field = mlc.Field(
                ctx=context,
                id=variable.name,
                name=variable.name,
                description=variable.label,
                data_types=[croissant_dt] if croissant_dt else None,
                source=mlc.Source(file_object=csv_file.id, extract=mlc.Extract(ctx=context, column=variable.name)),
            )
            fields.append(field)
            # classifications
            if include_codes:
                if variable.cached_content:  # we have statistics
                    if variable.top:  # we have top codes
                        classification_id = f"{variable.name}_codes"
                        value_field_id = f"{classification_id}/value"
                        freq_field_id = f"{classification_id}/freq"
                        classification_fields = [
                            mlc.Field(ctx=context, id=value_field_id, description="Code value"),
                            mlc.Field(ctx=context, id=freq_field_id, name="freq", description="Code frequency"),
                        ]
                        # codes
                        classification_records = []
                        code_count = 0
                        for code in variable.top:
                            code_count += 1
                            classification_records.append(
                                {value_field_id: str(code.get("item")), freq_field_id: code.get("count")}
                            )
                            if code_count >= max_codes:
                                break
                        # create record set
                        classification_record_set = mlc.RecordSet(id=classification_id, fields=classification_fields)
                        classification_record_set.description = (
                            f"Top {min(len(variable.top), max_codes)} values and frequencies for {field.name}."
                        )
                        if variable.cardinality and variable.cardinality <= max_codes:
                            # complete data
                            classification_record_set.data = classification_records
                        else:
                            # partial data
                            classification_record_set.examples = classification_records
                            if variable.cardinality:
                                classification_record_set.description = (
                                    f"This is partial list. The full list has {variable.cardinality} codes."
                                )
                            else:
                                classification_record_set.description = (
                                    "This may be a partial list. The variable cardinality is unknown."
                                )
                        classifications_record_sets.append(classification_record_set)
                        # add classification reference to the variable
                        field.references = mlc.Source(id=f"{classification_id}/value")
        # create data file record set (only when variables/fields are included)
        if fields:
            data_record_set = mlc.RecordSet(fields=fields)
            record_sets = [data_record_set] + classifications_record_sets
            metadata.record_sets = record_sets

        return metadata

    def get_ddi_codebook(
        self,
        category_count_threshold: int = 500,
        codebook_version: str = "2.5",
        include_variables: bool = True,
        max_variables: int | None = None,
    ) -> str:
        """Generate DDI-Codebook XML for this dataset.

        Returns:
            str: XML codebook
        """
        self.require_tabular("DDI-Codebook metadata")
        uid = f"socrata_{self.server.host}_{self.id}"
        urn = f"urn:socrata:{self.server.host}:{self.id}"
        xml = (
            f'<codeBook ID="{uid}" ddiCodebookUrn="{urn}" version="{codebook_version}" '
            f'xmlns="ddi:codebook:{codebook_version.replace(".", "_")}">'
        )
        # docDscr
        xml += "<docDscr>"
        xml += "<citation>"
        xml += "<titlStmt>"
        xml += f"<titl>{escape(self.name)}</titl>"
        xml += f'<IDNo agency="socrata.com">{self.server.host}-{self.id}</IDNo>'
        xml += "</titlStmt>"
        xml += "<prodStmt>"
        prodDate = datetime.now().isoformat()[:-7]
        xml += f'<prodDate date="{prodDate}">{prodDate}</prodDate>'
        xml += '<software version="0.1.0">Data Artifex - Socrata (dartfx-socrata)</software>'
        xml += "</prodStmt>"
        xml += "</citation>"
        xml += "</docDscr>"
        # stdyDscr
        fair_meta = self.get_fair_metadata()
        xml += "<stdyDscr>"
        xml += "<citation>"
        xml += "<titlStmt>"
        xml += f"<titl>{escape(self.name)}</titl>"
        xml += f'<IDNo agency="socrata.com">{self.server.host}-{self.id}</IDNo>'
        xml += "</titlStmt>"
        xml += "<prodStmt>"
        if fair_meta.get("publisher_unit"):
            xml += f"<producer>{escape(fair_meta['publisher_unit'][0].value)}</producer>"
        xml += "<software>Socrata</software>"
        xml += "</prodStmt>"
        if fair_meta.get("date_issued"):
            date_val = fair_meta["date_issued"][0].normalized_value or fair_meta["date_issued"][0].value
            xml += "<distStmt>"
            xml += f'<distDate date="{escape(date_val)}">{escape(date_val)}</distDate>'
            xml += "</distStmt>"
        xml += "</citation>"
        has_sum_dscr = any(fair_meta.get(k) for k in ("temporal_coverage", "spatial_coverage", "geographic_unit"))
        if self.description or has_sum_dscr:
            xml += "<stdyInfo>"
            if self.description:
                xml += f"<abstract><![CDATA[{escape(self.description)}]]></abstract>"
            if has_sum_dscr:
                xml += "<sumDscr>"
                for item in fair_meta.get("temporal_coverage", []):
                    xml += f"<timePrd>{escape(item.value)}</timePrd>"
                for item in fair_meta.get("spatial_coverage", []):
                    xml += f"<geogCover>{escape(item.value)}</geogCover>"
                for item in fair_meta.get("geographic_unit", []):
                    xml += f"<geogUnit>{escape(item.value)}</geogUnit>"
                xml += "</sumDscr>"
            xml += "</stdyInfo>"
        if freq_list := (fair_meta.get("update_frequency") or fair_meta.get("data_change_frequency")):
            freq_item = freq_list[0]
            xml += "<method><dataColl>"
            xml += f"<frequenc>{escape(freq_item.value)}</frequenc>"
            xml += "</dataColl></method>"
        if any(fair_meta.get(k) for k in ("license", "access_rights", "rights_statement")):
            xml += "<dataAccs><useStmt>"
            for item in fair_meta.get("license", []):
                xml += f"<conditions>{escape(item.value)}</conditions>"
            for item in fair_meta.get("access_rights", []):
                xml += f"<conditions>{escape(item.value)}</conditions>"
            for item in fair_meta.get("rights_statement", []):
                xml += f"<disclaimer>{escape(item.value)}</disclaimer>"
            xml += "</useStmt></dataAccs>"
        xml += "</stdyDscr>"
        # fileDscr
        xml += '<fileDscr ID="F1">'
        xml += "<fileTxt>"
        xml += f"<fileName>{self.name}</fileName>"
        xml += "<dimensns>"
        xml += f"<caseQnty>{self.get_record_count()}</caseQnty>"
        xml += f"<varQnty>{self.get_variable_count()}</varQnty>"
        xml += "</dimensns>"
        xml += "<fileType>socrata</fileType>"
        xml += "</fileTxt>"
        xml += "</fileDscr>"
        # dataDscr
        if include_variables:
            visible_vars = [var for var in self.variables if not var.is_hidden]
            if max_variables is not None:
                visible_vars = visible_vars[: max(0, max_variables)]
            xml += "<dataDscr>"
            for var in visible_vars:
                xml += f'<var ID="V{var.id}" name="{var.name}" files="F1">'
                xml += f"<labl>{escape(var.label)}</labl>"
                if var.socrata_data_type == "number":
                    type = "numeric"
                else:
                    type = "character"
                if var.cached_content:
                    # summary statistics
                    xml += f'<sumStat type="other" otherType="count">{var.count}</sumStat>' if var.count else ""
                    xml += f'<sumStat type="min">{escape(var.smallest)}</sumStat>' if var.smallest else ""
                    xml += f'<sumStat type="max">{escape(var.largest)}</sumStat>' if var.largest else ""
                    xml += (
                        f'<sumStat type="other" otherType="cardinality">{var.cardinality}</sumStat>'
                        if var.cardinality
                        else ""
                    )
                    xml += f'<sumStat type="vald">{var.non_null}</sumStat>' if var.non_null else ""
                    xml += f'<sumStat type="invd">{var.null}</sumStat>' if var.null else ""
                    if var.top and var.cardinality is not None and var.cardinality <= category_count_threshold:
                        for item in var.top:
                            xml += "<catgry>"
                            xml += f"<catValu>{escape(str(item['item']))}</catValu>"
                            xml += f"<labl>{escape(str(item['item']))}</labl>"
                            xml += f'<catStat type="freq">{item["count"]}</catStat>'
                            xml += "</catgry>"
                xml += (
                    f'<varFormat type="{type}" schema="other" formatname="socrata">{var.socrata_data_type}</varFormat>'
                )
                xml += "</var>"
            xml += (
                '<notes type="dartfx" subject="variables">'
                "Be wary that Socrata does not provide category labels and by default "
                "only lists information on the top/most used codes. The DDI var/catgry "
                "sets may therefore be incomplete."
                "</notes>"
            )
            xml += "</dataDscr>"
        xml += "</codeBook>"
        return xml

    def get_variable_count(
        self, exclude_hidden: bool = True, exclude_deleted: bool = True, exclude_computed: bool = True
    ) -> int:
        count = 0
        for variable in self.variables:
            if variable.is_hidden and exclude_hidden:
                continue
            else:
                if variable.is_deleted and exclude_deleted:
                    continue
                if variable.is_computed and exclude_computed:
                    continue
            count += 1
        return count

    def get_variables(
        self, exclude_hidden: bool = True, exclude_deleted: bool = True, exclude_computed: bool = True
    ) -> list["SocrataVariable"]:
        """Helper function for getting a list of variables based on visibility attributes."""
        variables = []
        for variable in self.variables:
            if variable.is_hidden and exclude_hidden:
                continue
            else:
                if variable.is_deleted and exclude_deleted:
                    continue
                if variable.is_computed and exclude_computed:
                    continue
            variables.append(variable)
        return variables

    def get_visible_variables(self) -> list["SocrataVariable"]:
        """Helper to get a list of the visible variables."""
        return self.get_variables()

    def get_visible_variables_names(self) -> list[str]:
        """Helper to get a list of the visible variable names."""
        names = []
        for variable in self.get_visible_variables():
            names.append(variable.name)
        return names

    def get_markdown(self, sections: list[str] | None = None) -> str:
        sections = sections or []
        md = f"# {markdownify(self.name)}\n\n"
        if not sections or "links" in sections:
            md += f"###### [View online]({self.landing_page})\n\n"
        if self.description:
            md += f"{markdownify(self.description)}\n\n"
        if (not sections or "variables" in sections) and self.is_tabular and self.variables:
            md += "\n## Variables\n\n"
            md += "| Name | Label | Type | Info |\n"
            md += "|---|---|---|---|\n"
            for variable in self.variables:
                if variable.is_hidden:
                    continue
                md += f"| {variable.name} | {variable.label} | {variable.socrata_data_type}"
                info = ""
                if variable.cardinality:
                    info += f"Cardinality: {variable.cardinality:,}"
                if variable.top:
                    values = []
                    for entry in variable.top[:3]:
                        values.append(str(entry.get("item")))
                    if info:
                        info += "<br/>"
                    info += f"Examples: {', '.join(values)}"
                if not info:
                    info = "-"
                md += f" | {info} |\n"
        return md

    def get_record_count(self) -> int | None:
        if not self.variables:
            return None
        variable0 = self.variables[0]
        if variable0.cached_content:
            count = variable0.cached_content.get("count")
            if isinstance(count, int | float):
                return int(count)
        return None


class SocrataVariable(BaseModel):
    """Helper class to process/use Socrata dataset variables (columns).

    This uses a standard terminology and hides Socrata proprietary attribute names.

    """

    dataset: SocrataDataset
    index: int

    @property
    def cached_content(self) -> dict[str, Any] | None:
        return self.data.get("cachedContents")

    @property
    def cardinality(self) -> int | None:
        if self.cached_content:
            value = self.cached_content.get("cardinality")
            if value is not None:
                return int(value)
        return None

    @property
    def count(self) -> int | None:
        if self.cached_content:
            value = self.cached_content.get("count")
            if value is not None:
                return int(value)
        return None

    @property
    def croissant_data_type(self) -> Any:
        # https://dev.socrata.com/docs/datatypes
        if self.socrata_data_type == "number":
            return mlc.DataType.FLOAT
        elif self.socrata_data_type == "calendar_date":
            return mlc.DataType.DATE
        elif self.socrata_data_type == "point":
            return mlc.DataType.TEXT
        elif self.socrata_data_type == "url":
            return mlc.DataType.URL
        return mlc.DataType.TEXT

    @property
    def data(self) -> dict[str, Any]:
        result = self.dataset._data["columns"][self.index]
        if isinstance(result, dict):
            return result
        return {}

    @property
    def description(self) -> str | None:
        value = self.data.get("description")
        if isinstance(value, str):
            return value
        return None

    @property
    def id(self) -> int:
        """The variable is which is always a number"""
        value = self.data["id"]
        if isinstance(value, int):
            return value
        return int(value)

    @property
    def is_computed(self) -> bool:
        """The name, which is the 'fieldname' property, starts with ':@computed'"""
        return self.name.startswith(":@computed")

    @property
    def is_deleted(self) -> bool:
        """The label, which is the 'name' property, starts with 'DELETE -'"""
        return self.label.startswith("DELETE -")

    @property
    def is_hidden(self) -> bool:
        """Is either computed or deleted"""
        return self.is_computed or self.is_deleted

    @property
    def is_visible(self) -> bool:
        """Not hdden"""
        return not self.is_hidden

    @property
    def label(self) -> str:
        # Note that the 'name' property is actually the variable label
        # Be aware that variables marked for deletion and hidden from users
        # have a 'name' that starts with 'DELETE -'
        value = self.data["name"]
        if isinstance(value, str):
            return value
        return str(value)

    @property
    def largest(self) -> Any | None:
        if self.cached_content:
            return self.cached_content.get("largest")
        return None

    @property
    def name(self) -> str:
        # Note that the 'filedName' property is actually the variable name
        # Be aware that compute variables, that are hidden from users, start with :@computed
        value = self.data["fieldName"]
        if isinstance(value, str):
            return value
        return str(value)

    @property
    def non_null(self) -> int | None:
        if self.cached_content:
            value = self.cached_content.get("non_null")
            if value is not None:
                return int(value)
        return None

    @property
    def null(self) -> int | None:
        if self.cached_content:
            value = self.cached_content.get("null")
            if value is not None:
                return int(value)
        return None

    @property
    def position(self) -> Any:
        return self.data["position"]

    @property
    def smallest(self) -> Any | None:
        if self.cached_content:
            return self.cached_content.get("smallest")
        return None

    @property
    def socrata_data_type(self) -> str:
        value = self.data["dataTypeName"]
        if isinstance(value, str):
            return value
        return str(value)

    @property
    def generic_data_type(self) -> None:
        # TODO: implement
        return None

    @property
    def socrata_render_type(self) -> str:
        value = self.data["renderTypeName"]
        if isinstance(value, str):
            return value
        return str(value)

    @property
    def top(self) -> list[dict[str, Any]] | None:
        if self.cached_content and self.cached_content.get("top"):
            return self.cached_content.get("top")
        return None
