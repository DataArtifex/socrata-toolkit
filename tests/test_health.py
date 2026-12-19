"""Unit tests for SocrataServer.check_health() and is_healthy()."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import requests

from dartfx.socrata.socrata import SocrataServer


def _mock_response(status_code: int = 200, json_data: dict | None = None, text: str = "", url: str = "") -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.url = url or "https://data.example.org/api/catalog/v1"
    if json_data is not None:
        resp.json.return_value = json_data
    else:
        resp.json.side_effect = ValueError("No JSON")
    return resp


def test_socrata_check_health_pass_and_status() -> None:
    server = SocrataServer(host="data.example.org")
    all_resp = _mock_response(200, {"results": [], "resultSetSize": 250})
    ds_resp = _mock_response(200, {"results": [], "resultSetSize": 180})

    with patch("dartfx.socrata.socrata.requests.get", side_effect=[all_resp, ds_resp]) as mock_get:
        report = server.check_health(level="status", timeout=5.0)

    assert mock_get.call_count == 2
    assert report.platform == "socrata"
    assert report.status == "pass"
    assert report.healthy is True
    assert report.reachable is True
    assert report.dataset_count == 180
    assert report.extended["asset_count"] == 250
    assert "discovery_api" in report.checks
    assert "datasets" in report.checks


def test_socrata_check_health_timeout() -> None:
    server = SocrataServer(host="slow.example.org")
    with patch("dartfx.socrata.socrata.requests.get", side_effect=requests.exceptions.ReadTimeout("timed out")):
        report = server.check_health(level="health", timeout=1.0)

    assert report.status == "fail"
    assert report.healthy is False
    assert report.reachable is False
    assert report.error_category == "timeout"


def test_socrata_check_health_auth_required() -> None:
    server = SocrataServer(host="private.example.org")
    with patch("dartfx.socrata.socrata.requests.get", return_value=_mock_response(401, text="Unauthorized")):
        report = server.check_health(level="liveness")

    assert report.status == "warn"
    assert report.healthy is True
    assert report.requires_auth is True
    assert report.error_category == "auth_required"


def test_socrata_is_healthy() -> None:
    server = SocrataServer(host="data.example.org")
    with patch("dartfx.socrata.socrata.requests.get", return_value=_mock_response(200, {"resultSetSize": 1})):
        assert server.is_healthy() is True


def test_socrata_check_health_aia_repair(tmp_path) -> None:
    server = SocrataServer(host="aia.example.org")
    fake_bundle = tmp_path / "aia.example.org.pem"
    fake_bundle.write_text("PEM", encoding="utf-8")
    ok_resp = _mock_response(200, {"results": [], "resultSetSize": 12})

    with (
        patch(
            "dartfx.socrata.socrata.requests.get",
            side_effect=[requests.exceptions.SSLError("unable to get local issuer certificate"), ok_resp],
        ),
        patch("dartfx.socrata.socrata.resolve_aia_intermediate_ca", return_value=fake_bundle),
    ):
        report = server.check_health(level="health")

    assert report.availability == "accessible"
    assert report.healthy is True
    assert report.status == "warn"
    assert report.tls_valid is True
    assert report.tls_status == "repaired_aia"
    assert report.extended["aia_repaired"] is True


def test_socrata_check_health_cloudflare_challenge() -> None:
    server = SocrataServer(host="cf.example.org")
    cf_resp = _mock_response(403, text="<html>Just a moment...</html>")
    cf_resp.headers = {"Server": "cloudflare", "cf-mitigated": "challenge"}

    with patch("dartfx.socrata.socrata.requests.get", return_value=cf_resp):
        report = server.check_health(level="health")

    assert report.availability == "restricted"
    assert report.error_category == "cloudflare_challenge"
    assert report.blocking_provider == "cloudflare"
