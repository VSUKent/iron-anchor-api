import json
import pytest
from app import create_app
from test_app import FakeDB

ACTOR = "00000000-0000-4000-8000-000000000001"
ADMIN = "00000000-0000-4000-8000-000000000002"
STAMP = "2026-01-02T00:00:00+00:00"

@pytest.fixture
def feature_client(monkeypatch):
    monkeypatch.setenv("SESSION_TOKENS_JSON", json.dumps({"user-token": ACTOR, "admin-token": ADMIN}))
    app = create_app(); db = FakeDB(); app.config.update(TESTING=True, DB=db)
    return app.test_client(), db


def test_profile_upsert_is_scoped_and_replay_safe(feature_client):
    client, db = feature_client
    headers = {"Authorization": "Bearer user-token", "Idempotency-Key": "profile-create"}
    first = client.put("/api/profile", headers=headers, json={"display_name": "A User"})
    second = client.put("/api/profile", headers=headers, json={"display_name": "A User"})
    assert first.status_code in (200, 201) and second.status_code == 200
    assert len(db.tables["profiles"]) == 1
    assert db.tables["profiles"][0]["user_uuid"] == ACTOR
    assert client.get("/api/profile", headers={"Authorization": "Bearer user-token"}).json["data"]["display_name"] == "A User"


def test_profile_rejects_client_actor_fields(feature_client):
    client, _ = feature_client
    response = client.put("/api/profile", headers={"Authorization": "Bearer user-token", "Idempotency-Key": "p"},
                          json={"user_uuid": ADMIN})
    assert response.status_code == 400


def test_comparison_limits_to_public_listing_view(feature_client):
    client, _ = feature_client
    ids = ["00000000-0000-4000-8000-000000000010", "00000000-0000-4000-8000-000000000011"]
    response = client.get("/api/listings/compare?listing_uuid=" + "&listing_uuid=".join(ids))
    assert response.status_code == 200
    assert set(response.json) == {"data", "feedback"}


def test_new_listing_alerts_require_sign_in_and_only_use_subscriptions(feature_client):
    client, db = feature_client
    db.tables["barangay_alerts"] = [{"barangay_alert_uuid":"00000000-0000-4000-8000-000000000020",
                                     "user_uuid":ACTOR,"barangay_uuid":"00000000-0000-4000-8000-000000000021",
                                     "is_enabled":True,"archived_at":None}]
    response = client.get("/api/alerts/new-listings", headers={"Authorization":"Bearer user-token"})
    assert response.status_code == 200
    assert response.json["data"]["items"]
    assert client.get("/api/alerts/new-listings").status_code == 401


def test_analytics_requires_admin_role(feature_client):
    client, db = feature_client
    denied = client.get("/api/admin/metrics", headers={"Authorization":"Bearer user-token"})
    assert denied.status_code == 403
    db.tables["user_roles"] = [{"user_role_uuid":"00000000-0000-4000-8000-000000000030",
                                "user_uuid":ADMIN,"role":"administrator","archived_at":None}]
    allowed = client.get("/api/admin/metrics", headers={"Authorization":"Bearer admin-token"})
    assert allowed.status_code == 200
    assert allowed.json["feedback"]["opCode"] == "IA-000"


def test_system_admin_can_assign_roles_idempotently(feature_client):
    client, db = feature_client
    db.tables["user_roles"] = [{"user_role_uuid":"00000000-0000-4000-8000-000000000031",
                                "user_uuid":ADMIN,"role":"system_administrator","archived_at":None}]
    headers = {"Authorization":"Bearer admin-token", "Idempotency-Key":"assign-role"}
    path = f"/api/admin/users/{ACTOR}/roles/moderator"
    first = client.put(path, headers=headers)
    second = client.put(path, headers=headers)
    assert first.status_code == 201 and second.status_code == 200
    assert len([r for r in db.tables["user_roles"] if r.get("user_uuid") == ACTOR and r.get("role") == "moderator"]) == 1


def test_owner_can_read_and_soft_delete_listing_documents(feature_client):
    client, db = feature_client
    listing_id = "00000000-0000-4000-8000-000000000040"
    document_id = "00000000-0000-4000-8000-000000000041"
    db.tables["listings"] = [{"listing_uuid": listing_id, "owner_uuid": ACTOR, "archived_at": None}]
    db.tables["listing_documents"] = [{"listing_document_uuid": document_id, "listing_uuid": listing_id,
                                       "submitted_by_uuid": ACTOR, "document_type": "title",
                                       "storage_path": listing_id + "/title.pdf", "archived_at": None}]
    headers = {"Authorization": "Bearer user-token"}
    listed = client.get(f"/api/listings/{listing_id}/documents", headers=headers)
    assert listed.status_code == 200 and listed.json["data"][0]["listing_document_uuid"] == document_id
    deleted = client.delete(f"/api/listings/{listing_id}/documents/{document_id}",
                            headers={**headers, "Idempotency-Key": "archive-doc"})
    assert deleted.status_code == 200
    assert db.tables["listing_documents"][0]["archived_at"]
    assert db.tables["listing_documents"][0]["updated_at"]


def test_document_submitter_can_read_only_their_document(feature_client):
    client, db = feature_client
    listing_id = "00000000-0000-4000-8000-000000000042"
    db.tables["listings"] = [{"listing_uuid": listing_id, "owner_uuid": ADMIN, "archived_at": None}]
    db.tables["listing_documents"] = [
        {"listing_document_uuid": "00000000-0000-4000-8000-000000000043", "listing_uuid": listing_id,
         "submitted_by_uuid": ACTOR, "archived_at": None},
        {"listing_document_uuid": "00000000-0000-4000-8000-000000000044", "listing_uuid": listing_id,
         "submitted_by_uuid": ADMIN, "archived_at": None},
    ]
    response = client.get(f"/api/listings/{listing_id}/documents", headers={"Authorization": "Bearer user-token"})
    assert response.status_code == 200
    assert [row["listing_document_uuid"] for row in response.json["data"]] == ["00000000-0000-4000-8000-000000000043"]


def test_inquiry_participant_can_close_thread_idempotently(feature_client):
    client, db = feature_client
    inquiry_id = "00000000-0000-4000-8000-000000000050"
    db.tables["inquiries"] = [{"inquiry_uuid": inquiry_id, "sender_uuid": ACTOR, "recipient_uuid": ADMIN,
                               "status": "open", "archived_at": None, "updated_at": STAMP}]
    headers = {"Authorization": "Bearer user-token", "Idempotency-Key": "close-inquiry"}
    path = f"/api/inquiries/{inquiry_id}"
    assert client.patch(path, headers=headers, json={"status": "closed"}).status_code == 200
    stamp = db.tables["inquiries"][0]["updated_at"]
    assert client.patch(path, headers=headers, json={"status": "closed"}).status_code == 200
    assert db.tables["inquiries"][0]["updated_at"] == stamp


def test_closed_inquiry_rejects_new_messages(feature_client):
    client, db = feature_client
    inquiry_id = "00000000-0000-4000-8000-000000000051"
    db.tables["inquiries"] = [{"inquiry_uuid": inquiry_id, "sender_uuid": ACTOR, "recipient_uuid": ADMIN,
                               "status": "closed", "archived_at": None}]
    response = client.post(f"/api/inquiries/{inquiry_id}/messages",
                           headers={"Authorization": "Bearer user-token", "Idempotency-Key": "closed-thread"},
                           json={"body": "Should be rejected"})
    assert response.status_code == 409
    assert response.json["feedback"]["opCode"] == "IA-409"


def test_owner_patch_rejects_moderation_statuses_and_incomplete_active(feature_client):
    client, db = feature_client
    lid = "00000000-0000-4000-8000-000000000060"
    db.tables["listings"] = [{
        "listing_uuid": lid,
        "owner_uuid": ACTOR,
        "title": "Draft Parcel",
        "transaction_type": "sale",
        "price": 500000,
        "area_value": 1.0,
        "area_unit": "hectare",
        "barangay_uuid": "00000000-0000-4000-8000-000000000021",
        "land_type_uuid": "00000000-0000-4000-8000-000000000022",
        "public_latitude": 10.678,
        "public_longitude": 124.801,
        "status": "draft",
        "archived_at": None,
    }]
    headers = {"Authorization": "Bearer user-token", "Idempotency-Key": "owner-status-check"}
    # Moderation status must be rejected for owner PATCH
    assert client.patch(f"/api/listings/{lid}", headers=headers, json={"status": "hidden"}).status_code == 400
    # Active transition without photos must be rejected with 400
    assert client.patch(f"/api/listings/{lid}", headers=headers, json={"status": "active"}).status_code == 400
    # With a photo present, active transition succeeds
    db.tables["listing_photos"] = [{"listing_photo_uuid": "00000000-0000-4000-8000-000000000061", "listing_uuid": lid, "archived_at": None}]
    assert client.patch(f"/api/listings/{lid}", headers=headers, json={"status": "active"}).status_code == 200


def test_favorites_alerts_and_reports_require_active_parents(feature_client):
    client, db = feature_client
    active_lid = "00000000-0000-4000-8000-000000000070"
    draft_lid = "00000000-0000-4000-8000-000000000071"
    active_bid = "00000000-0000-4000-8000-000000000072"
    inactive_bid = "00000000-0000-4000-8000-000000000073"
    db.tables["listings"] = [
        {"listing_uuid": active_lid, "status": "active", "archived_at": None},
        {"listing_uuid": draft_lid, "status": "draft", "archived_at": None},
    ]
    db.tables["barangays"] = [
        {"barangay_uuid": active_bid, "is_active": True, "archived_at": None},
        {"barangay_uuid": inactive_bid, "is_active": False, "archived_at": None},
    ]
    headers = {"Authorization": "Bearer user-token", "Idempotency-Key": "parent-validation"}

    assert client.post("/api/favorites", headers=headers, json={"items": [{"listing_uuid": draft_lid}]}).status_code == 400
    assert client.post("/api/favorites", headers=headers, json={"items": [{"listing_uuid": active_lid}]}).status_code == 201

    assert client.post("/api/alerts", headers=headers, json={"items": [{"barangay_uuid": inactive_bid}]}).status_code == 400
    assert client.post("/api/alerts", headers=headers, json={"items": [{"barangay_uuid": active_bid}]}).status_code == 201

    assert client.post("/api/reports", headers=headers, json={"listing_uuid": draft_lid, "reason": "Spam"}).status_code == 400
    assert client.post("/api/reports", headers=headers, json={"listing_uuid": active_lid, "reason": "Spam"}).status_code == 201


def test_listings_combined_price_area_and_q_filters(feature_client):
    client, db = feature_client
    captured = {}
    orig_select = db.select

    def spy_select(table, filters=None, *a, **kw):
        if table == "public_listing_search":
            captured.update(filters or {})
        return orig_select(table, filters, *a, **kw)

    db.select = spy_select
    res = client.get("/api/listings?q=Coconut&min_price=100000&max_price=2000000&min_area=1&max_area=5")
    assert res.status_code == 200
    assert captured.get("title") == "ilike.*Coconut*"
    assert "price.gte.100000" in captured.get("and", "")
    assert "price.lte.2000000" in captured.get("and", "")
    assert "area_value.gte.1" in captured.get("and", "")
    assert "area_value.lte.5" in captured.get("and", "")


def test_supabase_jwt_verification_fallback(monkeypatch, feature_client):
    client, db = feature_client
    import iron_anchor.auth as auth_mod

    monkeypatch.setattr(auth_mod, "_verify_supabase_jwt", lambda tok: ACTOR if tok == "eyJ.real.jwt" else None)
    db.tables["profiles"] = [{"profile_uuid": "00000000-0000-4000-8000-000000000099", "user_uuid": ACTOR, "display_name": "JWT User", "archived_at": None}]
    res = client.get("/api/profile", headers={"Authorization": "Bearer eyJ.real.jwt"})
    assert res.status_code == 200
    assert res.json["data"]["display_name"] == "JWT User"

