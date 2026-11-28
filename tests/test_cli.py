import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dartfx.socrata.__about__ import __version__
from dartfx.socrata.cli import app

runner = CliRunner()


def _strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*[mK]", "", text)


def test_cli_no_args_shows_help() -> None:
    result = runner.invoke(app, [], env={"NO_COLOR": "1", "TERM": "dumb"})
    output = _strip_ansi(result.stdout)
    assert "Usage: dartfx-socrata [OPTIONS] COMMAND [ARGS]..." in output
    assert "CLI for discovering, searching, and exporting catalog metadata" in output
    assert "Commands" in output
    assert "servers" in output
    assert "dataset" in output


def test_cli_help() -> None:
    result = runner.invoke(app, ["--help"], env={"NO_COLOR": "1", "TERM": "dumb"})
    assert result.exit_code == 0
    output = _strip_ansi(result.stdout)
    assert "Usage: dartfx-socrata [OPTIONS] COMMAND [ARGS]..." in output
    assert "CLI for discovering, searching, and exporting catalog metadata" in output


def test_cli_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout
    assert "dartfx-socrata version:" in result.stdout


def test_cli_servers_table() -> None:
    result = runner.invoke(app, ["servers"])
    assert result.exit_code == 0
    assert "data.sf.gov" in result.stdout
    assert "San Francisco" in result.stdout


def test_cli_servers_filter() -> None:
    result = runner.invoke(app, ["servers", "-q", "calgary"])
    assert result.exit_code == 0
    assert "data.calgary.ca" in result.stdout
    assert "data.sf.gov" not in result.stdout


def test_cli_servers_json() -> None:
    result = runner.invoke(app, ["servers", "--json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert isinstance(data, list)
    assert len(data) >= 60
    hosts = [item["hostname"] for item in data]
    assert "data.sf.gov" in hosts
    assert "data.cdc.gov" in hosts


def test_cli_servers_custom_file(tmp_path: Path) -> None:
    custom_yaml = tmp_path / "custom.yaml"
    custom_yaml.write_text(
        """- name: Test Portal
  hostname: data.test.org
  url: https://data.test.org
  custodian:
    name: Test Organization
  geocoverage:
    description: Global
""",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["servers", "--file", str(custom_yaml), "--json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert len(data) == 1
    assert data[0]["hostname"] == "data.test.org"


def test_cli_servers_csv() -> None:
    result = runner.invoke(app, ["servers", "--format", "csv"])
    assert result.exit_code == 0
    assert "hostname,name,publisher,spatial,url" in result.stdout
    assert "data.sf.gov" in result.stdout


def test_cli_servers_markdown() -> None:
    result = runner.invoke(app, ["servers", "--markdown"])
    assert result.exit_code == 0
    assert "| Portal Name | Hostname | Publisher | Spatial Coverage |" in result.stdout
    assert "data.sf.gov" in result.stdout


def test_cli_servers_output_file(tmp_path: Path) -> None:
    out_file = tmp_path / "servers.json"
    result = runner.invoke(app, ["servers", "--json", "-o", str(out_file)])
    assert result.exit_code == 0
    assert out_file.exists()
    data = json.loads(out_file.read_text())
    assert isinstance(data, list)


def test_cli_info() -> None:
    result = runner.invoke(app, ["info", "data.sf.gov"])
    assert result.exit_code == 0
    assert "San Francisco" in result.stdout
    assert "Online" in result.stdout


def test_cli_info_json() -> None:
    result = runner.invoke(app, ["info", "data.sf.gov", "--json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["hostname"] == "data.sf.gov"
    assert data["online"] is True
    assert data["total_datasets"] == 1


def test_cli_search_table() -> None:
    result = runner.invoke(app, ["search", "cases", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "vw6y-z8j6" in result.stdout
    assert "311 Cases" in result.stdout


def test_cli_search_json() -> None:
    result = runner.invoke(app, ["search", "cases", "--json", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert "results" in data
    assert data["resultSetSize"] == 1


def test_cli_search_csv() -> None:
    result = runner.invoke(app, ["search", "cases", "--format", "csv", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "id,name,category,views,updated,description,permalink" in result.stdout
    assert "vw6y-z8j6" in result.stdout


def test_cli_search_markdown() -> None:
    result = runner.invoke(app, ["search", "cases", "--md", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "vw6y-z8j6" in result.stdout
    assert "| ID | Title / Dataset | Category | Views | Updated |" in result.stdout


def test_cli_search_cdif_discovery_jsonld() -> None:
    result = runner.invoke(app, ["search", "cases", "-f", "cdif-discovery", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["@id"] == "https://data.sf.gov/d/vw6y-z8j6"
    assert data["schema:name"] == "311 Cases"


def test_cli_search_cdif_discovery_ttl() -> None:
    result = runner.invoke(app, ["search", "cases", "-f", "cdif-discovery", "--flavor", "ttl", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "schema:Dataset" in result.stdout
    assert "311 Cases" in result.stdout


def test_cli_search_cdif_discovery_prefix() -> None:
    result = runner.invoke(app, ["search", "cases", "-f", "cdif-disco", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["@id"] == "https://data.sf.gov/d/vw6y-z8j6"


def test_cli_dataset_table() -> None:
    result = runner.invoke(app, ["dataset", "vw6y-z8j6", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "311 Cases" in result.stdout
    assert "Columns / Variables for vw6y-z8j6" in result.stdout


def test_cli_dataset_json() -> None:
    result = runner.invoke(app, ["dataset", "vw6y-z8j6", "--json", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data.get("id") == "vw6y-z8j6"
    assert "columns" in data


def test_cli_dataset_markdown() -> None:
    result = runner.invoke(app, ["dataset", "vw6y-z8j6", "--markdown", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "# 311 Cases" in result.stdout


def test_cli_dataset_alias_show() -> None:
    result = runner.invoke(app, ["show", "vw6y-z8j6", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "311 Cases" in result.stdout


def test_cli_variables_table() -> None:
    result = runner.invoke(app, ["variables", "vw6y-z8j6", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "CaseID" in result.stdout
    assert "Variables Schema" in result.stdout


def test_cli_variables_json() -> None:
    result = runner.invoke(app, ["variables", "vw6y-z8j6", "--json", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert isinstance(data, list)
    field_names = [v["field_name"] for v in data]
    assert "service_request_id" in field_names


def test_cli_variables_csv() -> None:
    result = runner.invoke(app, ["variables", "vw6y-z8j6", "--format", "csv", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "position,field_name,label,data_type" in result.stdout
    assert "service_request_id" in result.stdout


def test_cli_variables_markdown() -> None:
    result = runner.invoke(app, ["variables", "vw6y-z8j6", "--markdown", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "Variables for Dataset" in result.stdout
    assert "`service_request_id`" in result.stdout


def test_cli_variables_include_hidden() -> None:
    result = runner.invoke(app, ["variables", "vw6y-z8j6", "--include-hidden", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert ":@comp" in result.stdout
    assert "Variables Schema" in result.stdout


def test_cli_metadata_default_native_socrata() -> None:
    result = runner.invoke(app, ["metadata", "vw6y-z8j6", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data.get("id") == "vw6y-z8j6"
    assert "columns" in data or "name" in data


def test_cli_metadata_dcat_turtle() -> None:
    result = runner.invoke(app, ["metadata", "vw6y-z8j6", "-f", "dcat", "-r", "turtle", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "@prefix dcat:" in result.stdout or "dcat:Dataset" in result.stdout or "dcat:Catalog" in result.stdout


def test_cli_metadata_dcat_file(tmp_path: Path) -> None:
    out_file = tmp_path / "catalog.ttl"
    result = runner.invoke(app, ["metadata", "vw6y-z8j6", "-f", "dcat", "-o", str(out_file), "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert out_file.exists()
    content = out_file.read_text()
    assert "dcat:Dataset" in content or "dcat:Catalog" in content


def test_cli_metadata_croissant() -> None:
    result = runner.invoke(app, ["metadata", "vw6y-z8j6", "-f", "croissant", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data.get("@type") == "sc:Dataset" or "recordSet" in data or "name" in data


def test_cli_metadata_ddi() -> None:
    result = runner.invoke(app, ["metadata", "vw6y-z8j6", "-f", "ddi", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "<codeBook" in result.stdout
    assert "</codeBook>" in result.stdout


def test_cli_metadata_markdown() -> None:
    result = runner.invoke(app, ["metadata", "vw6y-z8j6", "-f", "markdown", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "# 311 Cases" in result.stdout


def test_cli_metadata_json() -> None:
    result = runner.invoke(app, ["metadata", "vw6y-z8j6", "-f", "json", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data.get("id") == "vw6y-z8j6"


def test_cli_metadata_dcat_flavor_ttl() -> None:
    result = runner.invoke(app, ["metadata", "vw6y-z8j6", "-f", "dcat", "--flavor", "ttl", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "dcat:Dataset" in result.stdout or "dcat:Catalog" in result.stdout
    assert "dcat-us:accessRestriction" in result.stdout


@pytest.mark.parametrize(
    ("profile", "expected_marker"),
    [
        ("us", "dcat-us:accessRestriction"),
        ("w3c", "dcat:Dataset"),
        ("ap", "dcat:Dataset"),
        ("ap-hvd", "dcatap:applicableLegislation"),
    ],
)
def test_cli_metadata_dcat_profiles(profile: str, expected_marker: str) -> None:
    result = runner.invoke(
        app,
        ["metadata", "vw6y-z8j6", "-f", "dcat", "--profile", profile, "-s", "data.sf.gov"],
    )
    assert result.exit_code == 0
    assert expected_marker in result.stdout


def test_cli_metadata_profile_rejected_for_non_dcat() -> None:
    result = runner.invoke(
        app,
        ["metadata", "vw6y-z8j6", "-f", "cdif-disco", "--profile", "w3c", "-s", "data.sf.gov"],
    )
    assert result.exit_code != 0
    assert "not supported for format" in result.output


@pytest.mark.parametrize("flavor", ["json", "json-ld"])
def test_cli_metadata_cdif_discovery_json_flavors(flavor: str) -> None:
    result = runner.invoke(
        app,
        ["metadata", "vw6y-z8j6", "-f", "cdif-discovery", "--flavor", flavor, "-s", "data.sf.gov"],
    )
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["@id"] == "https://data.sf.gov/d/vw6y-z8j6"
    assert data["schema:name"] == "311 Cases"
    subject_of_json = json.dumps(data["schema:subjectOf"])
    assert "https://w3id.org/cdif/core/2.0" in subject_of_json
    assert "https://w3id.org/cdif/discovery/2.0" in subject_of_json


@pytest.mark.parametrize(
    ("flavor", "expected_marker"),
    [
        ("ttl", "@prefix schema:"),
        ("turtle", "@prefix schema:"),
        ("xml", "<rdf:RDF"),
        ("n3", "@prefix schema:"),
    ],
)
def test_cli_metadata_cdif_discovery_rdf_flavors(flavor: str, expected_marker: str) -> None:
    result = runner.invoke(
        app,
        ["metadata", "vw6y-z8j6", "-f", "cdif-discovery", "--flavor", flavor, "-s", "data.sf.gov"],
    )
    assert result.exit_code == 0
    assert expected_marker in result.stdout
    assert "311 Cases" in result.stdout


def test_cli_metadata_cdif_data_description_file(tmp_path: Path) -> None:
    out_file = tmp_path / "vw6y-z8j6.cdif.jsonld"
    result = runner.invoke(
        app,
        [
            "metadata",
            "vw6y-z8j6",
            "-f",
            "cdif-data-description",
            "-o",
            str(out_file),
            "-s",
            "data.sf.gov",
        ],
    )
    assert result.exit_code == 0
    assert out_file.exists()
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert data["@id"] == "https://data.sf.gov/d/vw6y-z8j6"
    assert "schema:variableMeasured" in data
    assert "cdif:hasPrimaryKey" in data
    subject_of_json = json.dumps(data["schema:subjectOf"])
    assert "https://w3id.org/cdif/core/2.0" in subject_of_json
    assert "https://w3id.org/cdif/data_description/2.0" in subject_of_json


@pytest.mark.parametrize(
    ("short_flag", "expected_profile"),
    [
        ("cdif-disco", "https://w3id.org/cdif/discovery/2.0"),
        ("cdif-data", "https://w3id.org/cdif/data_description/2.0"),
    ],
)
def test_cli_metadata_cdif_prefixes(short_flag: str, expected_profile: str) -> None:
    result = runner.invoke(app, ["metadata", "vw6y-z8j6", "-f", short_flag, "-s", "data.sf.gov"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert expected_profile in json.dumps(data["schema:subjectOf"])


def test_cli_metadata_ambiguous_prefix_fails() -> None:
    result = runner.invoke(app, ["metadata", "vw6y-z8j6", "-f", "cdif-d", "-s", "data.sf.gov"])
    assert result.exit_code != 0
    assert "Ambiguous value" in result.output


def test_cli_export_data(monkeypatch: pytest.MonkeyPatch) -> None:
    class MockResponse:
        status_code = 200
        text = "case_id,opened,status\n1001,2024-01-01,Closed\n1002,2024-01-02,Open\n"

    def mock_get(*_args: object, **_kwargs: object) -> MockResponse:
        return MockResponse()

    monkeypatch.setattr("requests.get", mock_get)
    result = runner.invoke(app, ["export", "vw6y-z8j6", "--limit", "2", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "case_id,opened,status" in result.stdout
    assert "1001" in result.stdout


def test_cli_code_python() -> None:
    result = runner.invoke(app, ["code", "vw6y-z8j6", "-e", "python", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "pandas" in result.stdout
    assert "sodapy" in result.stdout
    assert "vw6y-z8j6" in result.stdout


def test_cli_code_r() -> None:
    result = runner.invoke(app, ["code", "vw6y-z8j6", "-e", "r", "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert "RSocrata" in result.stdout or "read.socrata" in result.stdout


def test_cli_code_polars_with_options() -> None:
    result = runner.invoke(
        app,
        [
            "code",
            "vw6y-z8j6",
            "-e",
            "polars",
            "--limit",
            "250",
            "--where",
            "status='Open'",
            "-s",
            "data.sf.gov",
        ],
    )
    assert result.exit_code == 0
    assert "import polars as pl" in result.stdout
    assert "250" in result.stdout
    assert "status='Open'" in result.stdout


def test_cli_code_file(tmp_path: Path) -> None:
    out_script = tmp_path / "fetch.py"
    result = runner.invoke(app, ["code", "vw6y-z8j6", "-e", "python", "-o", str(out_script), "-s", "data.sf.gov"])
    assert result.exit_code == 0
    assert out_script.exists()
    assert "pandas" in out_script.read_text()


def test_cli_code_invalid_env() -> None:
    result = runner.invoke(app, ["code", "vw6y-z8j6", "-e", "cobol", "-s", "data.sf.gov"])
    assert result.exit_code != 0
    assert "Unsupported environment: cobol" in result.stdout


def test_cli_dataset_not_found() -> None:
    result = runner.invoke(app, ["dataset", "non-existent-id", "-s", "data.sf.gov"])
    assert result.exit_code != 0
    assert "Error fetching dataset" in result.stdout


def test_cli_non_tabular_asset_handling(monkeypatch: pytest.MonkeyPatch) -> None:
    file_view = {
        "id": "file-cli1",
        "assetType": "file",
        "name": "CLI File Asset",
        "blobFilename": "report.pdf",
        "blobMimeType": "application/pdf",
        "grants": [{"type": "viewer", "flags": ["public"]}],
    }

    class MockResponse:
        status_code = 200
        text = json.dumps(file_view)

        @staticmethod
        def json():
            return file_view

    monkeypatch.setattr("requests.get", lambda *_args, **_kwargs: MockResponse())

    # dataset overview works cleanly without variables table
    res_ds = runner.invoke(app, ["dataset", "file-cli1", "-s", "data.sf.gov"])
    assert res_ds.exit_code == 0
    assert "CLI File Asset" in res_ds.stdout
    assert "Columns / Variables" not in res_ds.stdout
    assert "File Download" in res_ds.stdout

    # variables command exits cleanly with message
    res_vars = runner.invoke(app, ["variables", "file-cli1", "-s", "data.sf.gov"])
    assert res_vars.exit_code != 0
    assert "no tabular columns" in res_vars.stdout

    # cdif-discovery works cleanly
    res_cdif = runner.invoke(app, ["metadata", "file-cli1", "-f", "cdif-discovery", "-s", "data.sf.gov"])
    assert res_cdif.exit_code == 0

    # croissant and ddi fail gracefully with a clear tabular-dataset message
    res_croissant = runner.invoke(app, ["metadata", "file-cli1", "-f", "croissant", "-s", "data.sf.gov"])
    assert res_croissant.exit_code != 0
    assert "tabular dataset" in res_croissant.stdout

    res_ddi = runner.invoke(app, ["metadata", "file-cli1", "-f", "ddi", "-s", "data.sf.gov"])
    assert res_ddi.exit_code != 0
    assert "tabular dataset" in res_ddi.stdout

    # code fails gracefully rather than silently generating SODA code for a file asset
    res_code = runner.invoke(app, ["code", "file-cli1", "-e", "python", "-s", "data.sf.gov"])
    assert res_code.exit_code != 0
    assert "tabular dataset" in res_code.stdout
