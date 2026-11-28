import pytest

from app import create_app
from test_app import FakeDB


@pytest.fixture
def route_client(monkeypatch):
    monkeypatch.delenv("SESSION_TOKENS_JSON", raising=False)
    app = create_app()
    app.config.update(TESTING=True, DB=FakeDB())
    return app.test_client()


@pytest.mark.parametrize(("method", "path", "expected"), [
    ("GET", "/api/health", 200),
    ("GET", "/api/listings", 200),
    ("GET", "/api/listings/00000000-0000-4000-8000-000000000001", 200),
    ("POST", "/api/listings", 401),
    ("PATCH", "/api/listings/00000000-0000-4000-8000-000000000001", 401),
    ("DELETE", "/api/listings/00000000-0000-4000-8000-000000000001", 401),
    ("GET", "/api/barangays", 200),
    ("GET", "/api/land-types", 200),
    ("GET", "/api/listings/compare", 400),
    ("GET", "/api/favorites", 401),
    ("POST", "/api/favorites", 401),
    ("DELETE", "/api/favorites/00000000-0000-4000-8000-000000000001", 401),
    ("POST", "/api/listings/00000000-0000-4000-8000-000000000001/documents", 401),
    ("GET", "/api/listings/00000000-0000-4000-8000-000000000001/documents", 401),
    ("DELETE", "/api/listings/00000000-0000-4000-8000-000000000001/documents/00000000-0000-4000-8000-000000000002", 401),
    ("POST", "/api/reports", 401),
    ("GET", "/api/reports", 401),
    ("POST", "/api/inquiries", 401),
    ("GET", "/api/inquiries", 401),
    ("PATCH", "/api/inquiries/00000000-0000-4000-8000-000000000001", 401),
    ("POST", "/api/inquiries/00000000-0000-4000-8000-000000000001/messages", 401),
    ("GET", "/api/inquiries/00000000-0000-4000-8000-000000000001/messages", 401),
    ("GET", "/api/moderation/listings", 401),
    ("PATCH", "/api/moderation/listings/00000000-0000-4000-8000-000000000001", 401),
    ("PATCH", "/api/moderation/listings/00000000-0000-4000-8000-000000000001/verification", 401),
    ("PATCH", "/api/moderation/reports/00000000-0000-4000-8000-000000000001", 401),
    ("POST", "/api/admin/barangays", 401),
    ("POST", "/api/admin/land-types", 401),
    ("PATCH", "/api/admin/barangays/00000000-0000-4000-8000-000000000001", 401),
    ("PATCH", "/api/admin/land-types/00000000-0000-4000-8000-000000000001", 401),
    ("GET", "/api/admin/settings", 401),
    ("PUT", "/api/admin/settings/example", 401),
    ("GET", "/api/alerts", 401),
    ("POST", "/api/alerts", 401),
    ("DELETE", "/api/alerts/00000000-0000-4000-8000-000000000001", 401),
    ("GET", "/api/profile", 401),
    ("PUT", "/api/profile", 401),
    ("GET", "/api/alerts/new-listings", 401),
    ("GET", "/api/admin/metrics", 401),
    ("GET", "/api/admin/users/00000000-0000-4000-8000-000000000001/roles", 401),
    ("PUT", "/api/admin/users/00000000-0000-4000-8000-000000000001/roles/moderator", 401),
    ("DELETE", "/api/admin/users/00000000-0000-4000-8000-000000000001/roles/moderator", 401),
])
def test_endpoint_registered_with_envelope_and_server_access_check(route_client, method, path, expected):
    response = route_client.open(path, method=method)
    assert response.status_code == expected
    assert set(response.json) == {"data", "feedback"}
    assert response.json["feedback"]["opCode"].startswith("IA-")
