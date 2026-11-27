# BolPe: master engineering rules

## Product & stack

BolPe is a voice-first mobile PWA:

- Frontend: React + Vite in `frontend/`, built into `backend/static/`
- Backend: Python FastAPI in `backend/`
- Database: SQLite in WAL mode
- Serving: a single port, 8000, via `docker-compose.yml`

Security rules live in `SECURITY.md` and are mandatory.

## Token discipline

- Before editing code, read only the `SKILL.md` relevant to the active layer:
  - `.claude/skills/sqlite-ledger/SKILL.md`: schema, ledger, seed data
  - `.claude/skills/sarvam-voice/SKILL.md`: voice pipeline, intents, models
  - `.claude/skills/khata-pwa-ui/SKILL.md`: frontend UI
- Do not add features outside the agreed spec.

## Core state machine

`listening` -> `parsed` -> (optional `disambiguate` / `new_customer` / `needs_amount`) -> confirmation pop-up ("Confirm karein?") -> atomic group commit -> 10-second reversal undo

## Run & test commands

| Task | Command |
| --- | --- |
| Backend dev | `uvicorn app.main:app --reload --app-dir backend --port 8000` |
| Frontend dev | `npm --prefix frontend run dev` |
| Tests | `pytest -q` |
| Docker judge check | `docker compose up --build` |

## Phased build order & definition of done

Build strictly in this order. Commit after each phase.

1. **Backend core & tests:** SQLite schema + backdated seed ledger + `voice_pipeline.py` (`MOCK_MODE=true` + Sarvam STT/LLM/TTS hooks) + `/api/voice/*`, `/api/ledger/*`, `/api/customers/*`. Done when pytest golden tests pass:
   - `balance_paise == SUM(ledger_entries)`
   - mid-sentence correction
   - group undo
   - PIN enforcement
   - zero-key boot
2. **PWA core UI:**
   - Home
   - Customers: Doorstep filter, optional item rates, WhatsApp `wa.me` reminder pop-up
   - Analytics: shop metrics only
   - Settings: masked `••••` PIN, UPI QR, CSV export
3. **Docker & polish:** hardened multi-stage `Dockerfile` (non-root user, healthcheck, SQLite volume) + `docker-compose.yml` + `README.md`.
4. **Last, only if time remains:** spoken business Q&A (`summary_query` phrases pre-computed SQL results only).
