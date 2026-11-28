# Iron Anchor API

## Commands
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
pytest -q
```

## Environment
- `SUPABASE_URL`: Supabase project URL.
- `SUPABASE_KEY`: server-side Supabase secret (`sb_secret_...`) or legacy `service_role` key; keep secret. `.env.example` lists required local variables.
- `CORS_ORIGINS`: comma-separated exact allowed browser origins.
- `SESSION_TOKENS_JSON`: temporary JSON map of bearer tokens to user UUIDs (example: `{"dev-token":"00000000-0000-4000-8000-000000000001"}`). Stub only until sign-in is specified.
- `PORT`: optional local deployment port.

## Rules
- Routes stay in `app.py`; reusable logic stays in `iron_anchor/`.
- Every result uses `{data, feedback:{opCode,message}}`; opCodes are registered in `iron_anchor/codes.py`.
- Client messages are plain and generic. Log exception details server side only.
- Paginate reads (default 20, maximum 100) and cap batch writes at 50.
- Require `Idempotency-Key` on every mutating API call. Deterministic actor/operation-scoped UUIDs and database conflict-ignore writes make repeats apply once; use a new key for each distinct operation.
- Keep database timeout bounded and avoid unbounded work to fit Vercel Hobby's 10-second limit.
- Guests read only `public_listing_search` and never receive exact location, private details, document paths, or contact data.
- The service role bypasses Supabase RLS; enforce session, ownership and role checks in route logic.
