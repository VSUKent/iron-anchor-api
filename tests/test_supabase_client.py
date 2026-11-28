import pytest

from iron_anchor import supabase_client
from iron_anchor.supabase_client import get_supabase


@pytest.fixture(autouse=True)
def clear_client_cache():
    supabase_client._CLIENTS.clear()
    yield
    supabase_client._CLIENTS.clear()


@pytest.mark.parametrize(
    ("url", "key", "missing"),
    [(None, "sb_secret_test", "SUPABASE_URL"), ("https://db.example", None, "SUPABASE_KEY")],
)
def test_missing_supabase_variable_has_plain_error(monkeypatch, url, key, missing):
    if url is None:
        monkeypatch.delenv("SUPABASE_URL", raising=False)
    else:
        monkeypatch.setenv("SUPABASE_URL", url)
    if key is None:
        monkeypatch.delenv("SUPABASE_KEY", raising=False)
    else:
        monkeypatch.setenv("SUPABASE_KEY", key)

    with pytest.raises(RuntimeError, match=missing):
        get_supabase()


@pytest.mark.parametrize("key", ["sb_publishable_public", "x.eyJyb2xlIjoiYW5vbiJ9.x"])
def test_refuses_non_server_key_for_server_access(monkeypatch, key):
    monkeypatch.setenv("SUPABASE_URL", "https://db.example")
    monkeypatch.setenv("SUPABASE_KEY", key)

    with pytest.raises(RuntimeError, match="server-side"):
        get_supabase(require_server_key=True)


def test_working_connection_uses_mocked_supabase_client(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://db.example")
    monkeypatch.setenv("SUPABASE_KEY", "sb_secret_server")
    fake_client = object()
    created = []

    def create_client(url, key, options):
        created.append((url, key, options))
        return fake_client

    monkeypatch.setattr(supabase_client, "create_client", create_client)

    assert get_supabase(require_server_key=True) is fake_client
    assert get_supabase(require_server_key=True) is fake_client
    assert len(created) == 1
    assert created[0][:2] == ("https://db.example", "sb_secret_server")
    assert created[0][2].postgrest_client_retry is False
    assert created[0][2].postgrest_client_timeout == 1.5
