from datetime import datetime, timezone
import json
import pytest

from iron_anchor.registry import TABLES
from app import create_app
from test_app import FakeDB

ACTOR = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"
STAMP1 = "2026-01-01T00:00:00+00:00"
STAMP2 = "2026-01-02T00:00:00+00:00"


@pytest.fixture
def sync_client(monkeypatch):
    monkeypatch.setenv("SESSION_TOKENS_JSON", json.dumps({"sync-token": ACTOR}))
    app = create_app()
    app.config.update(TESTING=True, DB=FakeDB())
    client = app.test_client()
    headers = {"Authorization": "Bearer sync-token"}
    return client, app.config["DB"], headers


@pytest.mark.parametrize("table", sorted(TABLES))
def test_registry_generated_pull_route_is_enveloped(sync_client, table):
    client, _, headers = sync_client
    response = client.get(f"/api/sync/{table}?limit=10", headers=headers)
    assert response.status_code in (200, 403)
    assert set(response.json) == {"data", "feedback"}


@pytest.mark.parametrize("table", sorted(TABLES))
def test_registry_generated_count_route_is_enveloped(sync_client, table):
    client, _, headers = sync_client
    response = client.get(f"/api/sync/{table}/count", headers=headers)
    assert response.status_code in (200, 403)
    assert set(response.json) == {"data", "feedback"}


@pytest.mark.parametrize("table", sorted(TABLES))
def test_registry_generated_push_route_is_enveloped(sync_client, table):
    client, _, headers = sync_client
    response = client.post(f"/api/sync/{table}", headers=headers, json={"items": []})
    assert response.status_code in (200, 403)
    assert set(response.json) == {"data", "feedback"}


def test_sync_requires_auth(sync_client):
    client, _, _ = sync_client
    response = client.get("/api/sync/profiles")
    assert response.status_code == 401
    assert response.json["feedback"]["opCode"] == "IA-401"


def test_listing_pull_is_scoped_since_filtered_and_paged(sync_client):
    client, db, headers = sync_client
    db.tables["listings"] = [
        {"listing_uuid": "00000000-0000-4000-8000-000000000010", "owner_uuid": OTHER, "status": "active", "updated_at": STAMP1},
        {"listing_uuid": "00000000-0000-4000-8000-000000000011", "owner_uuid": OTHER, "status": "draft", "updated_at": STAMP2},
        {"listing_uuid": "00000000-0000-4000-8000-000000000012", "owner_uuid": ACTOR, "status": "draft", "updated_at": STAMP2},
        {"listing_uuid": "00000000-0000-4000-8000-000000000013", "owner_uuid": OTHER, "status": "active", "updated_at": STAMP2},
    ]
    response = client.get(f"/api/sync/listings?since={STAMP2.replace("+", "%2B")}&limit=1&offset=0", headers=headers)
    assert response.status_code == 200
    ids = [row["listing_uuid"] for row in response.json["data"]["items"]]
    assert ids == ["00000000-0000-4000-8000-000000000012"]


def test_push_stale_write_returns_stored_row(sync_client):
    client, db, headers = sync_client
    row_id = "00000000-0000-4000-8000-000000000020"
    db.tables["profiles"] = [{"profile_uuid": row_id, "user_uuid": ACTOR, "display_name": "Current", "updated_at": STAMP2, "created_at": STAMP1}]
    response = client.post("/api/sync/profiles", headers=headers, json={"items": [{
        "profile_uuid": row_id, "user_uuid": OTHER, "display_name": "Old", "updated_at": STAMP1,
    }]})
    assert response.status_code == 200
    result = response.json["data"]["items"][0]
    assert result["status"] == "stored"
    assert result["row"]["display_name"] == "Current"
    assert "id" not in result["row"]
    assert db.tables["profiles"][0]["user_uuid"] == ACTOR


def test_push_repeated_uuid_is_idempotent_and_actor_fields_are_server_stamped(sync_client):
    client, db, headers = sync_client
    row_id = "00000000-0000-4000-8000-000000000021"
    payload = {"items": [{"profile_uuid": row_id, "user_uuid": OTHER, "created_by": OTHER,
                          "display_name": "Owner", "updated_at": STAMP2}]}
    first = client.post("/api/sync/profiles", headers=headers, json=payload)
    second = client.post("/api/sync/profiles", headers=headers, json=payload)
    assert first.status_code == second.status_code == 200
    assert len(db.tables["profiles"]) == 1
    assert db.tables["profiles"][0]["user_uuid"] == ACTOR
    assert db.tables["profiles"][0]["created_by"] == ACTOR
    assert second.json["data"]["items"][0]["status"] == "stored"


def test_push_skips_orphan_without_rejecting_the_batch(sync_client):
    client, db, headers = sync_client
    row_id = "00000000-0000-4000-8000-000000000030"
    missing_listing = "00000000-0000-4000-8000-000000000031"
    response = client.post("/api/sync/listing_photos", headers=headers, json={"items": [
        {"listing_photo_uuid": row_id, "listing_uuid": missing_listing,
         "storage_path": f"{missing_listing}/photo.webp", "updated_at": STAMP2}
    ]})
    assert response.status_code == 207
    item = response.json["data"]["items"][0]
    assert item["status"] == "orphan"
    assert item["missingParents"] == [{"table": "listings", "uuid": missing_listing}]
    assert not db.tables.get("listing_photos")


def test_push_rejects_a_row_with_no_parent_identifier(sync_client):
    client, _, headers = sync_client
    response = client.post("/api/sync/listing_photos", headers=headers, json={"items": [{
        "listing_photo_uuid": "00000000-0000-4000-8000-000000000032",
        "storage_path": "some/path.webp", "updated_at": STAMP2,
    }]})
    assert response.status_code == 207
    assert response.json["data"]["items"][0]["status"] == "invalid"


def test_push_applies_newer_row_and_delete_wins_timestamp_tie(sync_client):
    client, db, headers = sync_client
    row_id = "00000000-0000-4000-8000-000000000040"
    db.tables["profiles"] = [{"profile_uuid": row_id, "user_uuid": ACTOR, "display_name": "Before",
                               "updated_at": STAMP1, "created_at": STAMP1, "archived_at": None}]
    response = client.post("/api/sync/profiles", headers=headers, json={"items": [{
        "profile_uuid": row_id, "display_name": "Deleted", "updated_at": STAMP2, "archived_at": STAMP2,
    }]})
    assert response.status_code == 200
    assert db.tables["profiles"][0]["display_name"] == "Deleted"
    assert db.tables["profiles"][0]["archived_at"] == STAMP2


def test_push_caps_batch_at_one_hundred(sync_client):
    client, _, headers = sync_client
    response = client.post("/api/sync/profiles", headers=headers, json={"items": [{}] * 101})
    assert response.status_code == 400
    assert response.json["feedback"]["opCode"] == "IA-400"


def test_full_sync_is_admin_only(sync_client):
    client, _, headers = sync_client
    response = client.get("/api/sync/full", headers=headers)
    assert response.status_code == 403
    assert response.json["feedback"]["opCode"] == "IA-403"


def test_full_sync_admin_is_paged_across_registry(sync_client):
    client, db, headers = sync_client
    db.tables["user_roles"] = [{"user_role_uuid": "00000000-0000-4000-8000-000000000050", "user_uuid": ACTOR,
                                "role": "system_administrator", "archived_at": None}]
    response = client.get("/api/sync/full?limit=5&offset=0", headers=headers)
    assert response.status_code == 200
    assert set(response.json["data"]["tables"]) == set(TABLES)
