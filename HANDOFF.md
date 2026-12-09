# Iron Anchor API Handoff

Status: Planning artifact  
Date: 2026-12-09

## Implementation baseline

The Flask API is implemented in `app.py` and `iron_anchor/`. It uses the Supabase service key through `SupabaseDatabase`, because the API service-role client bypasses RLS. Route, ownership, role, and participant checks are therefore security-critical application behavior.

The API uses the standard envelope:

```json
{
  "data": {},
  "feedback": {
    "opCode": "IA-000",
    "message": "..."
  }
}
```

## Contract locations

- Route and proxy setup: `app.py`
- Session bearer stub: `iron_anchor/auth.py`
- Supabase adapter: `iron_anchor/database.py`
- Supabase configuration: `iron_anchor/supabase_client.py`
- Sole table/access registry: `iron_anchor/registry.py`
- Sync implementation: `iron_anchor/sync.py`
- Feature routes: `iron_anchor/features/*.py`
- Schema: `../iron-anchor-specs/design/db-schema/v1.0.0.sql`
- Forward sync migration: `../iron-anchor-specs/development/migration/v1.0.1_sync_merge_rows.sql`
- API contract: `../iron-anchor-specs/design/api/reference.md`

## Security and operational facts

- Feature mutations require bearer authentication and `Idempotency-Key`, except the system-administrator role revoke route documented below.
- Generic `/api/sync/<table>` writes do not use `Idempotency-Key`. They identify rows by table-specific UUID and use `updated_at` last-write-wins behavior.
- Role revoke `DELETE /api/admin/users/<user_uuid>/roles/<role>` does not require `Idempotency-Key`. Repeating it is safe: the first request archives matching live role rows; later requests find no live rows and update nothing, returning `IA-003` with an empty data list.
- Browser requests with `Origin` require the web proxy key only on Vercel.
- CORS is granted only for exact `CORS_ORIGINS` entries.
- Native clients do not require the browser proxy key but must pass bearer authentication and role checks.
- The API strips surrogate `id` fields in database reads.
- Unknown sync columns are discarded; actor and ownership fields are stamped.
- Sync writes are last-write-wins and return stale or orphan status per row.
- Public listing photos and listings use public views in the schema.
- Storage objects are private in the schema except for public listing-photo reads allowed by storage RLS.

## Environment

Required or used variables:

- `SUPABASE_URL`
- `SUPABASE_KEY`
- `CORS_ORIGINS`
- `CODE_NAME_WEB_PROXY_KEY`
- `CODE_NAME_API_PROXY_KEY`
- `SESSION_TOKENS_JSON`
- `LOG_LEVEL`
- `PORT`
- `VERCEL_ENV`

The current `.env.example` lists all API variables used by this implementation. Future secrets or provider integrations must be documented before use.

## Existing tests

- `tests/test_app.py`
- `tests/test_features.py`
- `tests/test_route_contracts.py`
- `tests/test_sync.py`
- `tests/test_supabase_client.py`

Run:

```powershell
pytest -q
```

Tests cover the Flask/FakeDB behavior and route registration, but do not prove live Supabase RLS or PostgreSQL migrations.

## Drift and missing work

- Authentication is a temporary token map; Google/Supabase verification is missing.
- Storage metadata endpoints exist, but object upload/download lifecycle endpoints are missing.
- Push notifications are absent; only `GET /api/alerts/new-listings` pull data is implemented.
- Owner listing PATCH accepts a broad status field and does not restrict it to `draft|active`; moderation statuses are only intended for moderator routes.
- Favorite and alert feature routes do not apply the active-parent checks that generic sync validation applies.
- Report feature creation does not verify that a listing is active before inserting a report.
- Role revocation lacks an idempotency key, but repeating it is soft-delete-safe: only live matching rows are archived; later calls find none. Role assignment still requires an idempotency key.
- Real live-Supabase and migration tests are missing.
- Public and private route behavior must be retained when Android calls native endpoints directly.
- The migration must be deployed after the schema snapshot and before sync deployment.
- Metrics below threshold 10 are represented as null in the schema contract; live database verification is required.

## Later Android/API acceptance

- Bearer and role checks are repeatable across every route.
- Idempotency replay does not duplicate listings, locations, documents, favorites, alerts, inquiries, messages, or reports.
- Public routes never expose exact coordinates or private document fields.
- Sync results remain per-row: `synced`, `stored`, `orphan`, `invalid`, or `forbidden`.
- Batches reject more than 100 rows and preserve the one result per input row contract.
- Server actor and owner fields cannot be overridden by clients.
- Real PostgreSQL tests demonstrate RLS and API policy alignment.

