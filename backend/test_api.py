from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from main import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_MODE", "mock")
    with TestClient(create_app(tmp_path / "test.sqlite3")) as test_client:
        yield test_client


def test_original_dataset_import(client):
    assert client.get("/api/summary").json()["total"] == 300
    assert client.get("/api/devices/AD-1003").json()["country"] == "DE"


def test_filters_sort_and_pagination(client):
    params = {"country": "Germany", "device_type": "laptop", "sort": "cost", "direction": "desc", "page_size": 2}
    first = client.get("/api/devices", params=params).json()
    second = client.get("/api/devices", params=params | {"page": 2}).json()
    items = first["items"] + second["items"]
    assert first["total"] > len(items)
    assert len({item["asset_tag"] for item in items}) == 4
    assert [item["cost"] for item in items] == sorted((item["cost"] for item in items), reverse=True)
    assert all(item["device_type"] == "laptop" and item["country"] == "Germany" for item in items)


def test_literal_search_and_bad_sort(client):
    assert client.get("/api/devices", params={"q": "%"}).json()["total"] == 0
    assert client.get("/api/devices", params={"q": "ad-1001"}).json()["items"][0]["asset_tag"] == "AD-1001"
    assert client.get("/api/devices", params={"sort": "asset_tag;"}).status_code == 422


def test_patch_validation_and_revision(client):
    url = "/api/devices/AD-1001"
    assert client.get("/api/devices/nope").status_code == 404
    for invalid in ({"cost": -1}, {"country": None}, {"warranty_end": "2020-01-01"}):
        assert client.patch(url, json={"revision": 1, **invalid}).status_code == 422
    saved = client.patch(url, json={"revision": 1, "assigned_to": None})
    assert saved.json()["revision"] == 2 and saved.json()["assigned_to"] is None
    assert client.patch(url, json={"revision": 1, "status": "Retired"}).status_code == 409


def suggestion(client):
    response = client.post("/api/quality/AD-1003/country/suggest")
    assert response.status_code == 200
    return response.json()


def test_suggestion_approval_changes_inventory(client):
    suggested = suggestion(client)
    assert suggested["proposed_value"] == "Germany"
    assert suggestion(client)["id"] == suggested["id"]
    issues = client.get("/api/quality/issues").json()
    assert any((item["suggestion"] or {}).get("id") == suggested["id"] for item in issues)
    assert {"missing", "duplicate", "before_purchase"} <= {item["issue"] for item in issues}
    assert client.get("/api/devices/AD-1003").json()["country"] == "DE"
    path = f"/api/quality/suggestions/{suggested['id']}/decision"
    assert client.post(path, json={"action": "approve"}).json()["state"] == "approved"
    assert client.post(path, json={"action": "approve"}).status_code == 200
    assert client.get("/api/devices/AD-1003").json()["country"] == "Germany"


def test_reject_leaves_device_unchanged(client):
    suggested = suggestion(client)
    path = f"/api/quality/suggestions/{suggested['id']}/decision"
    assert client.post(path, json={"action": "reject"}).json()["state"] == "rejected"
    assert client.post(path, json={"action": "approve"}).status_code == 409
    assert client.get("/api/devices/AD-1003").json()["country"] == "DE"


def test_stale_suggestion_cannot_overwrite_a_manual_edit(client):
    suggested = suggestion(client)
    client.patch("/api/devices/AD-1003", json={"revision": 1, "country": "India"})
    path = f"/api/quality/suggestions/{suggested['id']}/decision"
    assert client.post(path, json={"action": "approve"}).status_code == 409
    assert client.get("/api/devices/AD-1003").json()["country"] == "India"


@pytest.mark.parametrize(("reply", "status"), [
    ({"proposed_value": "India", "reason": "Wrong region", "confidence": 0.9}, 502),
    ({"proposed_value": "Germany", "reason": "DE is the country code", "confidence": 1.5}, 502),
    (None, 504),
    ({"proposed_value": "Germany", "reason": "DE is the country code", "confidence": 0.9}, 200),
])
def test_live_model_contract(client, monkeypatch, reply, status):
    import json
    from assistant import httpx as provider_httpx

    for proxy in ("ALL_PROXY", "HTTPS_PROXY", "HTTP_PROXY", "all_proxy", "https_proxy", "http_proxy"):
        monkeypatch.delenv(proxy, raising=False)
    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")

    def model(self, url, **kwargs):
        assert "assigned_to" not in str(kwargs["json"])
        if reply is None:
            raise httpx.ReadTimeout("test timeout")
        return httpx.Response(
            200, request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": json.dumps(reply)}}]},
        )

    monkeypatch.setattr(provider_httpx.Client, "post", model)
    response = client.request("POST", "/api/quality/AD-1003/country/suggest")
    assert response.status_code == status
    assert client.get("/api/devices/AD-1003").json()["country"] == "DE"


def test_restart_preserves_edits(tmp_path):
    db = tmp_path / "persistent.sqlite3"
    source = Path(__file__).resolve().parent.parent / "data" / "devices.csv"
    with TestClient(create_app(db, source)) as client:
        assert client.patch("/api/devices/AD-1001", json={"revision": 1, "status": "Retired"}).status_code == 200
    with TestClient(create_app(db, source)) as client:
        assert client.get("/api/devices/AD-1001").json()["status"] == "Retired"
        assert client.get("/api/summary").json()["total"] == 300


def test_quality_normalization_handles_missing_and_mixed_case():
    from quality import canonical, COUNTRIES, STATUSES
    assert canonical(None, COUNTRIES) is None
    assert canonical(" U.S.A. ", COUNTRIES) == "United States"
    assert canonical("DEUTSCHLAND", COUNTRIES) == "Germany"
    assert canonical("Under-Repair", STATUSES) == "In Repair"
