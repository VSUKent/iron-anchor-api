"""Shared, server-side Supabase client configuration."""

from __future__ import annotations

import base64
import json
import os
import threading
from typing import Any

import httpx
from dotenv import load_dotenv
from supabase import Client, ClientOptions, create_client

load_dotenv()

_CLIENTS: dict[tuple[str, str], Client] = {}
_CLIENTS_LOCK = threading.Lock()
_REQUEST_GATE = threading.BoundedSemaphore(6)


def _is_server_key(key: str) -> bool:
    if key.startswith("sb_publishable_"):
        return False
    if key.startswith("sb_secret_"):
        return True
    try:
        payload = key.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims: dict[str, Any] = json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError, TypeError, json.JSONDecodeError):
        return False
    return claims.get("role") == "service_role"


class _GatedHTTPTransport(httpx.BaseTransport):
    """HTTP/1.1 transport with a shared concurrency cap and safe read retry."""

    def __init__(self) -> None:
        self._transport = httpx.HTTPTransport(http2=False)

    def _send(self, request: httpx.Request) -> httpx.Response:
        response = self._transport.handle_request(request)
        try:
            response.read()
        except httpx.TransportError:
            response.close()
            raise
        return response

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        with _REQUEST_GATE:
            try:
                return self._send(request)
            except httpx.TransportError:
                if request.method.upper() != "GET":
                    raise
                return self._send(request)

    def close(self) -> None:
        self._transport.close()


def get_supabase(require_server_key: bool = False) -> Client:
    """Return the cached Supabase client for the configured URL and key."""
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_KEY", "").strip()
    if not url:
        raise RuntimeError("SUPABASE_URL is missing")
    if not key:
        raise RuntimeError("SUPABASE_KEY is missing")
    if require_server_key and not _is_server_key(key):
        raise RuntimeError("SUPABASE_KEY must be a server-side secret or service_role key")

    cache_key = (url, key)
    with _CLIENTS_LOCK:
        client = _CLIENTS.get(cache_key)
        if client is None:
            http_client = httpx.Client(
                transport=_GatedHTTPTransport(),
                http2=False,
                timeout=httpx.Timeout(1.5),
            )
            options = ClientOptions(
                httpx_client=http_client,
                postgrest_client_retry=False,
                postgrest_client_timeout=1.5,
            )
            client = create_client(url, key, options=options)
            _CLIENTS[cache_key] = client
        return client
