# Security rules

Every rule here is mandatory.

## 1. Zero-key judge boot

- The app must start via `docker compose up` and run the full voice-to-ledger demo when API keys are blank (`MOCK_MODE=true`).
- Never crash on missing keys.
- Show a subtle "Demo Voice Mode (No API Key Required)" badge.

## 2. Secret hygiene

- Never commit `.env`, keys, or credentials.
- Keep `README.md` clean and public-ready.
- Never log PINs, tokens, API keys, or raw customer audio/transcripts in production logs.

## 3. Money & group idempotency

- Store all money in integer paise (₹1 = 100 paise).
- Put a unique `idempotency_key` on `pending_entries` / the commit request.
- Assign a shared `group_id` to all `ledger_entries` rows created in one commit (e.g. a mixed sale + payment).
- Undo must reverse the entire `group_id` atomically, using compensating reversal rows (`reversal_of_id`).

## 4. Shop PIN & server-side verification

- Hash the 4-digit Shop PIN (default `1234`, for the demo) with bcrypt and store it as `pin_hash`.
- Lock out for 60 seconds after 5 failed attempts.
- Verify the `X-Shop-Pin` header server-side on every protected endpoint:
  - PIN change
  - shop profile update (shop and owner name, `PUT /api/settings/profile`)
  - UPI ID update
  - customer anonymize / delete
  - CSV export
  - `/api/metrics`
  - Fresh Shop Reset (`POST /api/settings/reset-demo`; see the retention exception in section 5)
- Mask the PIN as `••••` in the UI.

## 5. Soft-delete / anonymize customers

- Never hard-delete a customer with ledger history; foreign keys must remain intact.
- Instead, set the name to "Deleted Customer", set `phone = null`, and set `is_deleted = 1`.
- Warn if `balance_paise != 0`.

**Only exception: Fresh Shop Reset** (`POST /api/settings/reset-demo`)

- It permanently deletes all of the shop's customers together with all of their ledger history, so foreign keys remain intact. It also deletes saved drafts and sales rollups.
- It is for wiping demo/test data only. Never use it on real customer records. The server cannot tell demo data from real data, so this is a usage rule, not an automatic check.
- It requires `X-Shop-Pin`, and the UI shows a warning and asks for the PIN again. It must never be triggered by voice.
- No other path may hard-delete a customer with ledger history.

## 6. Multi-tenancy & SQLite hardening

- Filter every SQL query by `shop_id`.
- Set these on every connection:

  ```sql
  PRAGMA journal_mode=WAL;
  PRAGMA foreign_keys=ON;
  PRAGMA busy_timeout=5000;
  ```

- Use Pydantic v2.
- Use parameterized `?` queries only.
