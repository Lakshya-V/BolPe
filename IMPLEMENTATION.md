# BolPe — Implementation Guide

BolPe is a voice-first khata (shop udhaar ledger) for Indian kirana stores. This document describes how the current code works. For setup see [README.md](README.md); for the security rules see [SECURITY.md](SECURITY.md).

1. [System architecture & stack](#1-system-architecture--stack-overview)
2. [Implemented features](#2-implemented-features-current-status)
3. [Workflows & state machines](#3-end-to-end-workflows--state-machines)
4. [Under-the-hood mechanics](#4-under-the-hood-mechanics)
5. [API reference & test coverage](#5-api-reference--test-coverage)

---

## 1. System Architecture & Stack Overview

| Layer | Technology | Location |
| --- | --- | --- |
| PWA | React 18, Vite 6, plain CSS, `qrcode` | `frontend/` |
| API | Python (3.12 in Docker), FastAPI, Pydantic v2, `httpx`, `bcrypt` | `backend/app/` |
| Database | SQLite in WAL mode, accessed with the standard `sqlite3` module (no ORM) | `DATABASE_PATH` |
| Packaging | Multi-stage Dockerfile and Docker Compose | repo root |

```
 Browser (PWA)                       FastAPI on :8000                      SQLite (WAL)
┌──────────────────────┐   /api/*   ┌─────────────────────────────┐       ┌──────────────┐
│ 4 tabs, voice pop-up │ ─────────► │ routers/  -> ledger_service │ ────► │ bolpe.db     │
│ Web Speech / Audio   │            │ voice_pipeline  ledger_store│       │ -wal / -shm  │
│ service worker       │ ◄───────── │ static files + SPA fallback │       └──────────────┘
└──────────────────────┘  HTML/JS   └──────────────┬──────────────┘
                                                   │ live mode only
                                                   ▼
                                    Sarvam AI (STT, chat, TTS) or OpenAI (chat only)
```

### Backend modules

| Module | Responsibility |
| --- | --- |
| `main.py` | App setup, database initialization on startup, `/api/health`, static file serving |
| `routers/` | HTTP endpoints: `voice`, `ledger`, `customers` (also items), `analytics`, `settings` (also export and metrics) |
| `voice_pipeline.py` | Deterministic parser, business-answer phrasing, upstream AI calls, spoken customer choice |
| `intent_router.py` | Live-mode intent routing by the LLM, with guards on what it may decide |
| `voice_commands.py` | Language detection, app voice commands, stock and offer phrases, yes/no replies, spoken phrasing |
| `stock.py` | Opt-in stock reads and manual changes |
| `offers.py` | WhatsApp offer messages and links |
| `neural_tts.py` | Demo-mode Indian neural voices via `edge-tts` |
| `phonetic.py` | Devanagari / Tamil to Latin transliteration and phonetic keys for matching spoken customer names |
| `reply_audio.py` | Reply audio for `/speak` and inline `/process` audio: Sarvam, then `edge-tts`, with an in-memory LRU cache |
| `api_usage.py` | Daily cap on Sarvam / OpenAI requests |
| `ledger_service.py` | Drafts, edge statuses, commit, undo, reminders, analytics |
| `ledger_store.py` | Low-level ledger writes, reversals, balance and rollup updates |
| `database.py`, `seed.py` | Schema, connection settings, startup migrations, demo data |
| `auth.py` | PIN hashing, verification, lockout |
| `schemas.py`, `money.py`, `limits.py`, `config.py`, `timeutil.py`, `metrics.py` | Validation, integer money helpers, fixed limits, environment settings, clock, in-memory counters |

### Frontend voice modules

| File (in `frontend/src/`) | Responsibility |
| --- | --- |
| `voice.js` | Chimes, recording with silence auto-stop, browser recognition, and `speakText()`, the only way the app speaks |
| `useHandsFree.js` | Ask aloud, then listen once; late replies are ignored |
| `voiceForm.js` | Reads spoken names, mobile numbers, skip and cancel |
| `components/AddCustomerSheet.jsx` | Voice-filled Add Customer form |
| `components/VoiceFlow.jsx` | Confirmation, which-customer, new-customer, amount and answer pop-ups |
| `i18n/uiStrings.js`, `i18n/UiLanguage.jsx` | Display Language strings (Hinglish, English, Hindi, Tamil) |

### Single-port serving

In both setups the API lives under `/api/*`, and FastAPI serves the built PWA from `backend/static/` (`/app/static` in the container).

- `/assets` and `/icons` are static mounts. `manifest.json`, `sw.js` and the SVG icons have explicit routes.
- The SPA fallback is registered last. It returns `index.html` only for extension-less paths outside `/api`, `/assets` and `/icons`, so a missing file is a 404 and never an HTML page.
- Vite builds with `base: "./"`. A `<base href="/">` tag in `index.html` keeps those relative URLs valid on nested paths.
- FastAPI's generated API docs are enabled at `/docs` and `/redoc`.

### Local development vs. Docker

| | Local development | Docker |
| --- | --- | --- |
| Backend | `uvicorn app.main:app --reload --app-dir backend --port 8000` | `uvicorn` on `0.0.0.0:8000` inside the container |
| UI | Either build once (`npm --prefix frontend run build`) and use :8000, or run `npm --prefix frontend run dev`, which proxies `/api` to :8000 | Built in a Node 20 stage and copied into the Python 3.12 slim image |
| Database | `./data/bolpe.db` by default, or `DATABASE_PATH` | `/app/data/bolpe.db` on the `bolpe-data` volume. Compose sets this path itself |
| Configuration | `.env` is loaded if present | Compose reads `.env` for substitution and has zero-key defaults. `.env` is not copied into the image |
| Exposure | uvicorn's default, `127.0.0.1` | Compose publishes `127.0.0.1:8000` only |

The container runs as the unprivileged `bolpe` user, with all Linux capabilities dropped, `no-new-privileges`, and a healthcheck on `/api/health`. Application code is root-owned; the data directory is the application's writable location. The automated tests do not build or run the container.

### Configuration

| Variable | Default |
| --- | --- |
| `MOCK_MODE` | `true` |
| `SARVAM_API_KEY` | blank |
| `SARVAM_STT_MODEL` | `saaras:v3` |
| `SARVAM_TTS_MODEL` | `bulbul:v3` |
| `LLM_PROVIDER` | `sarvam` (or `openai`) |
| `LLM_MODEL` | `sarvam-105b` (set an OpenAI model ID if the provider is `openai`) |
| `OPENAI_API_KEY` | blank |
| `NEURAL_TTS_ENABLED` | `true` |
| `LIVE_API_DAILY_LIMIT` | `150` (`0` = unlimited) |
| `DATABASE_PATH` | `./data/bolpe.db` |

---

## 2. Implemented Features (Current Status)

"Tested" means covered by the `pytest` suite, which exercises the backend and the serving of built files. **The repository has no automated UI tests** (see [Test coverage](#test-coverage) for the browser checks run outside it). Live AI integration is tested only against a mocked HTTP server, **not against the real Sarvam or OpenAI services**.

### Demo mode vs. live mode

| Capability | `MOCK_MODE=true` or blank keys | `MOCK_MODE=false` with keys |
| --- | --- | --- |
| Understanding a command | Built-in deterministic parser | The parser acts at once on app commands and complete money or stock entries. Otherwise the LLM routes the intent, within [guards](#310-live-intent-routing) |
| Speech-to-text | Browser speech recognition, where supported | Audio uploaded to Sarvam STT |
| Spoken prompts | `edge-tts` Indian neural voices (online, MP3), falling back to the browser voice | Sarvam TTS (`priya` female, `shubh` male). On a Sarvam error or 4-second timeout, and after the daily limit, `edge-tts`; then the browser voice |
| Business answers | Hinglish template filled from SQL results | LLM phrasing of SQL results, falling back to the template |
| Money and quantity math | Python | Python |

Voice is "live" (STT and TTS) only when `MOCK_MODE=false` **and** `SARVAM_API_KEY` is set. LLM features need `MOCK_MODE=false` and the key for the chosen `LLM_PROVIDER`. In demo mode the backend calls no language or speech-recognition AI, but **it does send spoken reply text to Microsoft** for audio (see [section 4.7](#47-upstream-calls-and-logging)). The browser's own speech recognition may use its vendor's online service.

### Voice processing

- Intents: `credit_sale`, `payment_received`, `mixed_entry`, `cash_sale`, `balance_query`, `summary_query`, `send_reminder`, `undo`, `confirm`, `cancel`, `navigate`, `set_voice`, `export_csv`, `pin_change_blocked`, `stock_add`, `stock_set`, `stock_untrack`, `low_stock_query`, `stock_unclear`, `broadcast_offer`, `change_ui_language`, `add_customer`, `unknown`.
- Hinglish, plus Hindi and Tamil script **for words in the built-in lexicon**, including Devanagari and Tamil digits.
- Mid-sentence corrections ("nahi", "matlab" and similar).
- Customer matching by name, house number or tag ("doodh wale").
- Edge statuses: `retry`, `disambiguate`, `new_customer`, `needs_amount`, plus the overpayment (advance) warning.
- Voice stock updates and low-stock questions; voice offer preparation.
- Thirteen categorized demo utterances from `/api/voice/presets` (Udhaar, Cash & Jama, Stock, Offers & Reminders, Q&A), run with a tap or loaded into the text box to edit. The simple, itemized and correction examples go straight to confirmation; separate examples show duplicate names and a new customer. A correction spoken without a customer reads back what was understood, asks whose khata it is and saves nothing.
- Voice reply settings: female or male voice, and reply language Auto, English, Hindi or Tamil.
- Hands-free yes/no on the confirmation pop-up, and hands-free Add Customer, new-customer and which-customer pop-ups, with tap buttons as fallback.
- Every response carries `source`: `deterministic`, or the LLM model name when its route was used.
- Voice commands for tabs, voice settings, screen language, adding a customer and CSV export. The PIN can never be changed by voice.
- UI: start and end chimes, a 15-second recording timer, three tappable example chips, a demo selector, a text input, and a floating mic on the other tabs. When `mock_mode` is `false`, the chips and demo selector sit behind a collapsed **Sample commands** link.
- **Display Language** (Hinglish, English, Hindi, Tamil): screen labels, hints and input placeholders, stored in the browser (`bolpe_ui_lang`) and independent of the voice settings. Customer and item names, ledger descriptions, server messages and most pop-up notices are not translated.

### Ledger & accounting

- Integer-paise ledger with a cached per-customer balance.
- Cash sales with no customer, by voice or the **+ Cash Sale** button. They never change a balance.
- Draft, confirm, then commit. Interpreting a command never writes a ledger entry.
- Idempotent commit, shared `group_id`, and 10-second group undo through reversal rows.
- Previewed amounts are locked: a rate edit that affects a draft blocks the commit until it is previewed again.
- Daily and per-item rollups updated in the same transaction as the entries.

### Stock (opt-in per item)

- An item is tracked only when it has a stock count; otherwise it is untracked and sales ignore it.
- Credit and cash sales deduct tracked stock at commit, never below zero. Undo gives back what was deducted.
- Item Rates drawer: **Track Stock** switch, stock count, amber **Low Stock** badge and **+ Stock**.
- Voice: add, set, stop tracking, and "what is running out?".

### Offers & festival broadcast

- Templates on the Customers tab: **Festival Offer**, **Weekend Discount**, **New Stock Arrived**, or none for a plain item offer.
- **Item Name** (with shop-item quick picks) and free-text **Discount / Offer** fields, highlighted in the message.
- One WhatsApp link per active customer with a phone, and a **Send on WhatsApp** button for each. BolPe sends nothing automatically.
- Voice can prepare an offer.

### Customer management

- List and search by name, house number or tag, including lexicon words typed in Hindi or Tamil.
- History drawer with per-customer aging.
- Doorstep collection view and phone entry by typing or browser voice input.
- WhatsApp reminder preview (from the list or by voice, including after choosing between matching names), "Mark Sent" and a "Reminded X days ago" badge.
- Item rate and cost editor.
- Create and update APIs. In the UI, new customers are created through an udhaar entry or the **Add Customer** form (button or voice), and the only profile edit is adding a missing phone number. House number and doorstep flag have no UI editor. The form does not warn about a duplicate name.

### Analytics

- Total sales, split into cash and udhaar, plus credit vs. recovery, for today, 7 days and 30 days.
- "Margin on Sales" (30 days).
- Outstanding and advance totals.
- Aging buckets: 0–7, 8–30 and 30+ days.
- Top 5 items by sales value (all time) and top 5 overdue customers.
- No API cost or accuracy figures are shown in the UI.

### Security & settings

- bcrypt PIN with lockout, verified on the server for eight protected endpoints.
- **Fresh Shop Reset:** PIN-protected, irreversible removal of all customers and ledger data.
- PIN change, shop and owner name update, UPI ID update with a `upi://pay` QR code, customer anonymization and CSV export.
- CSV text cells are guarded against spreadsheet formula injection.
- Strict request validation (unknown fields are rejected) and parameterized SQL values.
- Installable PWA with SVG and PNG icons. The service worker activates immediately, refreshes `/` network-first, never intercepts or caches `/api/*`, and caches versioned build assets. The ledger still needs a reachable server. Fonts load from Google Fonts with system fallbacks.

### Demo data

Seeded on first start, when no shop exists: the fictional *Lakshmi Kirana & General Store*, 6 items (Sunflower Oil deliberately has no rate) and 12 customers with backdated entries. Opening stock is tracked for Cheeni (25 kg), Milk (4 L, already low) and Rice (15 kg); Atta, Toor Dal and Sunflower Oil are untracked. Backdated seed sales do not deduct it. Customer phones use the test series `9190000000NN` (one customer has none). BolPe does not know of any officially reserved fictitious range for Indian mobiles, so **do not press send** on a demo WhatsApp message. Seeding runs only on an empty database: a database created earlier keeps its old numbers until it is reset. Initially ₹7,490 is outstanding across 10 customers, and one customer holds a ₹300 advance. The demo PIN is `1234`.

### Current limitations

**Access and privacy**

- There is no user login. Only the eight PIN endpoints in [section 5](#5-api-reference--test-coverage) are protected. Anyone who can reach the server can read customer names and phone numbers, edit customers, item rates and stock, build offer links, and commit or undo entries. Do not expose it publicly with real data, including through a tunnel.
- The PIN lockout is shared by the whole shop, so anyone who can reach the server can trigger it.
- The demo PIN `1234` is public. Until it is changed, anyone who can reach the server can use **Fresh Shop Reset** to erase the shop.
- Fresh Shop Reset keeps the shop name, owner name and PIN. Change them in Settings afterwards.
- Offer messages have no opt-in or opt-out list. The shopkeeper is responsible for whom they message.
- In demo mode, `edge-tts` sends each spoken sentence, which can include customer names and balances, to Microsoft. `NEURAL_TTS_ENABLED=false` stops it; the browser's voice is used, which for some browser voices is itself an online vendor service. `/api/voice/speak` is unauthenticated, so anyone who can reach the server can use it to synthesize text.
- The API endpoints that trigger Sarvam or OpenAI calls are unauthenticated too: anyone who can reach the server can use up the day's allowance. The cap limits request count, not money, and a single request's cost varies.
- When the cap is reached in live mode, or a Sarvam speech call fails or takes over 4 seconds, spoken text goes to Microsoft via `edge-tts` instead, unless `NEURAL_TTS_ENABLED=false`.
- In live mode, command text the parser can't fully read, with the names and amounts in it, goes to the LLM provider, and all main-mic audio goes to Sarvam. See [Live-mode privacy](#48-live-mode-privacy).

**Voice**

- With the language on Auto, live Sarvam speech-to-text is sent `language_code: "unknown"` and detects the language itself; browser recognition (demo mode and pop-up replies) listens in `hi-IN`. Choose English or Tamil to fix recognition to one language. `/api/voice/process` accepts a `language` field but the parser does not use it.
- Tamil input is understood, but there is no Tamil reply phrasing: with Tamil replies, most prompts are spoken in English. Business Q&A answers stay in Hinglish in every language.
- `edge-tts` relies on an unofficial online service that may change or become unavailable. A slow response (over 6 seconds) falls back to the browser voice for that sentence; with the 3-second cooldown, an offline server makes most prompts wait those 6 seconds first. Spoken prompts typically start about 1–2 seconds later than a browser voice would, which also delays hands-free listening. If the browser blocks audio playback, its own voice is used.
- For the browser fallback, which voices exist depends on the device. Gender is guessed from the voice's name; if no matching voice is installed, the pitch is adjusted instead. With no Indian voice installed, the browser's default is used.
- Starting a command still needs a tap. In a listening pop-up, a clear yes saves immediately, so a bystander saying "haan" or "ok" would confirm it. Ledger entries can be undone for 10 seconds; a customer added by voice has no undo.
- Pop-up replies use the browser's recognition in both modes, not Sarvam. A spoken name or number can be misheard; check the fields. The amount pop-up ("Rate save nahi hai") is still filled by hand.
- Silence auto-stop works from loudness alone and has only been tested with simulated levels. In loud or changing noise it may stop late, early or not at all; tapping and the 15-second limit still work.
- The parser is rule-based with a limited vocabulary. Check the confirmation pop-up.
- Live STT results are assigned a fixed confidence of 0.9, so the low-confidence `retry` and amber highlighting do not trigger from live audio quality.
- Highlighting is per utterance: below 0.8 confidence, all amounts turn amber.
- Live limits apply to **each** upstream call: 7 s for speech-to-text and LLM calls, 4 s for Sarvam speech (then up to 6 s for the `edge-tts` fallback). In the worst case a money entry waits 7 s for its answer, other commands 14 s and a business question 21 s, plus up to 7 s for audio. The screen shows *Sending audio…* and then *Thinking…* meanwhile. Eight speech-to-text / LLM calls and, separately, four speech calls can be in flight at once; a call that times out keeps its thread until `httpx` gives up.
- `/v2/chat/completions` and these timeouts have not been tried against the real service. Sarvam documents `reasoning_effort: null` for `sarvam-105b` on `/v1` only; if `/v2` ignores it, reasoning can use up the 180-token limit and the reply comes back empty, so the parser's reading is used.
- The mic recorder has only been exercised with a simulated microphone in headless Chrome, not on real phones. Phones need HTTPS or `localhost` for the microphone.
- Saying "undo" runs the undo immediately, without a second confirmation.

**Stock**

- Only a sale with a known quantity deducts stock. An amount-only sale ("50 rupaye ki cheeni") does not.
- Units are not converted between types, for example packets of an item counted in kg.
- Selling more than the count leaves 0; the shortfall is not recorded, and there is no warning in the confirmation pop-up.
- There is no stock history. Voice stock changes apply immediately, without a confirmation pop-up or undo; the reply reads back the old and new counts.
- The business-answer restock tip is still based on past sales, not on stock counts.

**Accuracy guards**

- When the parser cannot read a money command, an accepted LLM rewrite has its amounts and quantities checked against spoken numbers, but **not** the item or whether it is udhaar or jama. For speech in Hindi or Tamil script, a new or matched customer name from the rewrite is not checked either. The confirmation pop-up, which shows the original words, is the safeguard.
- A tab switch or voice-setting change chosen by the LLM applies without confirmation.
- The business-answer check only requires that every **digit sequence** in the LLM's reply appears somewhere in the supplied facts. It does not detect values attached to the wrong label, numbers written as words, or advice without numbers. Treat live LLM phrasing as unverified. Demo-mode template answers do not have this risk.

---

## 3. End-to-End Workflows & State Machines

### 3.1 Voice utterance to ledger entry

```
idle ─► listening ─► POST /api/voice/process (or /parse, /process-audio)
                         │
        ┌────────────────┼──────────────┬────────────────┬──────────────────┐
      retry        disambiguate    new_customer     needs_amount          ready
   (say again)          └──────────────┴── POST /api/voice/resolve ─────►   │
                                                                            ▼
                                                  confirmation pop-up "Confirm karein?"
                                                  (+ advance warning if overpaying)
                                                     │ no                  │ yes
                                                     ▼                     ▼
                                            /api/ledger/cancel     /api/ledger/commit
                                                                           │
                                                              "Likh diya" + 10 s Undo
                                                                           │
                                                          /api/ledger/undo/{group_id}
```

**1. Capture.** Tapping **बोलिए / Speak** plays a chime and starts a 15-second countdown.
- *Demo:* browser speech recognition produces text and a confidence value, which go to `/api/voice/process`.
- *Live:* recording stops after about 1.2 s of quiet once at least 400 ms of continuous speech has been heard (Web Audio loudness detection), on a second tap, or at 15 s; a longer mid-sentence pause also ends it. The mic is requested with echo cancellation and noise suppression only (retried with `{audio: true}` if refused), and `MediaRecorder` uses the browser's own bitrate. Recordings of 1000 bytes or less are rejected before upload. `MediaRecorder` audio goes to `/api/voice/process-audio`. The server rejects clips over 2 MB or longer than 15 seconds (with 0.5 s tolerance). WAV length is measured from the file; for other formats the client's declared duration is used. If STT fails, the response is `retry` with a text fallback.
- Typed text, chips and presets skip straight to `/api/voice/process`.

**2. Parse.** In live mode the [intent router](#310-live-intent-routing) then decides whether to use the LLM's reading. The parser normalizes the text, splits it into segments, applies corrections, converts quantities and finds matching customers. Intent comes from keywords and the extracted lines.

**3. Draft.** For the four ledger intents (including `cash_sale`), a `pending_entries` row is stored with a new server-generated `idempotency_key`. A low-confidence command returns `retry` before any draft is created. Drafts expire after 30 minutes. Whenever a draft becomes `ready`, the previewed line amounts, and the saved rate behind any rate-derived amount, are snapshotted in its `draft_json`. A reminder that needs disambiguation also stores a draft; it holds only the intent and candidate IDs and can never be committed. Spoken transcripts are not stored.

**4. Resolve the status.**

| Status | When | How it is resolved |
| --- | --- | --- |
| `retry` | Confidence below 0.65, empty input, or no customer can be identified | Speak or type again |
| `disambiguate` | Several customers match, e.g. "Ramesh Gupta (B-12) ya Ramesh Yadav (doodh)?" | Say or tap a name; `/resolve` with `customer_id` |
| `new_customer` | A name that matches nobody | `/resolve` with `create_customer` and an optional phone |
| `needs_amount` | An item has no saved rate and no amount was said | Enter rupees; `/resolve` with `amounts` |
| `ready` | Customer and all amounts are known | Confirmation pop-up |

One draft can pass through more than one of these, for example `new_customer` followed by `needs_amount`.

Overpayment is not a separate status. A `ready` response with `requires_advance_ack: true` carries "Advance balance ₹X banega — Confirm karein?".

**5. Confirm.** The pop-up shows what was heard, each line, and old → new balance (or **Cash Sale — No Udhaar**). **The prompt is read aloud here, before anything is saved.** When speech finishes without interruption, the browser listens once for up to 7 seconds, if it supports speech recognition (this also applies in live mode).
- The reply goes to `/api/voice/confirm-reply`, which writes nothing and returns `confirm`, `cancel` or `unclear`.
- `confirm` needs recognition confidence of at least 0.50 (short words such as "yes" often score low) and only known yes-words, such as "haan", "yes" or "likho". Numbers, unknown words or mixed yes and no are `unclear`.
- After silence or an unclear reply, nothing happens. The mic button listens again.
- **Haan, likho** and **Cancel** stay visible. A tap stops listening, and a late spoken reply is ignored.
- Confirming an overpayment sends `acknowledge_advance: true`.

**6. Commit.** `/api/ledger/commit` runs in one `BEGIN IMMEDIATE` transaction:
1. Load the draft by key. If already committed, return the original group with `replayed: true` and write nothing.
2. Reject cancelled or expired drafts.
3. If a saved rate behind a previewed amount was edited or removed, return 409 `Item rate changed — please preview and confirm again`. Recalculate the draft, and return 409 if it is not `ready`, if any amount differs from the preview, or if an advance is not acknowledged. Calling `/api/voice/resolve` with only the key creates a new preview; the UI does this automatically and asks for confirmation again. Amounts that were spoken or typed are not affected by rate edits.
4. Create the new customer, if requested.
5. Insert all lines under one `group_id`, then update the balance and rollups.
6. Mark the draft committed.

**7. Read-back and undo.** The UI says "Likh diya" in Hindi or "Saved" in English (with an advance note if relevant) and shows a countdown. Undo reverses the whole group. The server enforces the 10-second limit. It also refuses a second undo and undoing a reversal (409). A customer created by the commit remains after undo, with that entry netted out.

### 3.2 Cash sales

- **Recognised** when the speech says cash or nakad and describes a sale: "Cash mein 2 kilo cheeni biki", "Sold 3 litre milk cash", "Cash sale 150".
- **Not a cash sale:** udhaar or khata words, questions, or a customer paying ("Ramesh Gupta ne 500 cash diye" stays a payment).
- **Manual:** **+ Cash Sale** on Home sends an item, quantity and/or amount to `/api/ledger/cash-draft`.
- Both paths use the same preview, rate lock, idempotent commit and 10-second undo. There is no customer step; `needs_amount` still applies.
- If a sale mentions a known customer with an explicit sold word ("Ramesh Gupta ko cash mein 1 kilo atta becha"), it is recorded as a cash sale and is not linked to that customer.

### 3.3 Voice commands

A command is recognised only if every word belongs to that command's vocabulary, so ledger speech is not mistaken for one.

| Say | Effect |
| --- | --- |
| "Home dikhao", "Customers kholo", "Analytics dikhao", "Settings kholo" | Switch tab |
| "Male voice lagao", "Female voice chuno" | Save the reply voice |
| "Speak in English", "Switch to Hindi", "Switch to Tamil" | Save the reply language |
| "CSV export karo" | Open the PIN pop-up, then download. A recently entered PIN is not reused, and `/api/export/csv` still verifies it |
| "Screen Hindi mein karo", "Display language English karo", "App Tamil mein dikhao" | `change_ui_language`: switch the screen text and confirm aloud in that language. Voice settings are not changed. A screen word (screen, display, app, UI) is required, so "Switch to Hindi" stays a voice setting |
| "Naya customer jodo", "Add new customer" | `add_customer`: open the Add Customer form. The command itself saves nothing |
| Anything asking to change the PIN | Refused. No draft is created and no digits are repeated back |

Low-confidence commands return `retry` and change nothing. Voice settings are not PIN-protected. On tabs other than Home, the floating mic returns to Home and starts listening.

**Reply language.** Each voice response carries `reply_language`, `voice_gender` and `speech_text`. With Auto, Tamil script gives `ta-IN` and Devanagari gives `hi-IN`. Romanized speech gives `en-IN` when Sarvam detected English or it contains an English command word (add, credit, paid, payment, show, open, settings, analytics, what, how much, balance), as long as no Hindi grammar word (ko, ka, ki, ne, se, mein, hai, kitna, udhaar, jama, likho, dikhao, ...) was said; otherwise recognised Hinglish words give `hi-IN` and anything else `en-IN`. Hindi item words alone ("Add 2 kilo cheeni to Karthik") do not make a reply Hindi. The on-screen `prompt` stays in Hinglish, except business answers: with an `en-IN` reply they are written in English (template and Sarvam phrasing, same grounded numbers). A spoken answer to a pop-up is heard with `en-IN` recognition whenever the pop-up spoke in English, including in Auto. A reply below the confidence limit saves nothing and is shown on screen.

**Yes / no prompt.** Before the confirmation pop-up listens, the spoken prompt ends with a hint in the reply language: "Haan ya nahi boliye." (Hindi), "Say yes or no." (English) or "ஆம் அல்லது இல்லை சொல்லுங்கள்." (Tamil). An unclear answer shows the same hint on screen in the Display Language. In every language, yes, confirm, ok, haan, ji and aam (ஆம்) confirm; "nahi ji" is still a no.

**Customer names in any script.** Speech-to-text may write a name as "कार्तिक", "Kartik" or "Karthik". `phonetic.py` transliterates Devanagari and Tamil to Latin and builds a spelling-independent key (kh→k, th→t, ph→f, bh→b, dh→d, gh→g, aa→a, ee→i, oo→u, doubled letters collapsed), so all three find "Karthik Raman", and a customer saved in Devanagari is found from Latin speech and back. Keys also match at a similarity of 0.80 or more, but only when both keys have the same consonants in the same order, so "Ramesh" never matches "Rakesh". Only spoken words that are not app vocabulary are compared this way. Names are stored as spoken; nothing extra is saved.

**Hands-free forms.** Each question is spoken through `speakText()`, and listening starts only after it ends. Typing, tapping or closing the pop-up cancels any pending reply. An unclear answer repeats the question at most twice, then waits.

| Pop-up | Flow |
| --- | --- |
| Add Customer (`AddCustomerSheet.jsx`) | Name → mobile or "skip" → "Save karein?". Saves with `POST /api/customers` only after a spoken yes (confidence 0.50 or more, classified by `/api/voice/confirm-reply`) or a tap. Names and numbers are heard with `en-IN` recognition |
| New customer in a ledger draft | "…Naya customer jodein?" with the mobile question: a number or "skip" calls `/resolve`, which leads to the usual "Confirm karein?"; "nahi" or "cancel" drops the draft |
| Which customer? | `/api/voice/choose` matches surname, tag, house number or position. It writes nothing; an ambiguous or negated answer chooses nobody |

Spoken form questions are Hinglish, or English when the reply language is English or Tamil.

### 3.4 Stock

| Say | Effect |
| --- | --- |
| "20 kilo cheeni stock mein add karo", "Add 10 litre milk stock" | Adds to the count; starts tracking if needed |
| "Atta ka stock 30 kilo set karo" | Overwrites the count; starts tracking if needed |
| "Cheeni ka stock tracking band karo" | Stops tracking |
| "Kya khatam hone wala hai?", "Low stock items dikhao" | Lists tracked items at or below their threshold (default 5 units) |

A change needs the word "stock", a known item, a quantity, and exactly one of an add or set verb. If any part is missing or conflicting, the response is `stock_unclear` and nothing changes. Speech with a known customer, or udhaar or payment words, is treated as khata speech.

### 3.5 Offer broadcast

1. Tap a template, or say for example "Diwali 10% discount offer sabko bhejo" or "Naya basmati chawal aaya hai offer banao".
2. By voice, `/api/voice/process` returns the offer details (`broadcast_offer`) and the app opens the Customers tab. It writes nothing.
3. `POST /api/customers/offer-links` returns one `https://wa.me/<digits>?text=...` link per active customer with a phone, plus the number skipped. Messages include the customer's name and shop name, never their balance.
4. Everyone is selected at first. **Select all** ticks or clears every customer, each row has its own tick box, and the count shows how many are chosen (for example "2 of 11 selected"). **Send next** opens the next chosen customer's WhatsApp chat, one per tap, because browsers allow only one new window per tap; it then reads "Sent to everyone selected". Each row keeps its own Send button. Changing the offer clears the list and the selection. The selection is not saved and nothing is sent automatically.
5. The shopkeeper sends each message in WhatsApp.

**Item offers.** The request takes `item_name` and `discount_text` (up to 40 characters each; `discount_text` wins over `discount_percent`). `10%` becomes "10% discount" (or "10% off" in English); other text is used as written, and a bare number is rejected. The `item` template has no festival or weekend wording and needs an item or a discount. By voice, shop items are matched by their aliases (several are joined with "aur"), an unknown word before "par" is taken as the item, and percentages or "N rupaye off" become `10%` or `₹5 off`. Saved shelf prices are never added.

A discount or product name appears only if the shopkeeper supplied it. Discounts outside 1–90% are rejected by the API and left out of a spoken offer, so check the preview. Messages are Hinglish or English.

**Demo notice.** In demo mode, the reminder pop-up and offer card show "Demo preview — test numbers only" when every number shown is in the test series. If any number is not, they warn instead that WhatsApp will message a real person.

### 3.6 Fresh Shop Reset

Settings → **Fresh Shop Reset** shows a warning and offers a CSV backup. It then always asks for the PIN, and calls `POST /api/settings/reset-demo`. In one transaction it:

- **Deletes** customers, ledger entries, saved drafts, daily summaries and item statistics.
- **Clears** all stock tracking and the UPI ID, so a new shop shows no demo stock and does not collect payments to the demo UPI ID.
- **Keeps** items and rates, shop and owner name, voice settings and the PIN.

It cannot be undone or triggered by voice, and the demo data is not re-seeded on restart. It is the one exception to the "never hard-delete customers with history" rule, recorded in [SECURITY.md](SECURITY.md) for wiping demo/test data only (the server does not check that the data is demo data): customers and their whole history are removed together. It does not securely erase old bytes from database files or backups.

### 3.7 WhatsApp reminder

1. On the Customers tab, **Reminder** appears for customers with a phone and a positive balance.
2. `GET /api/customers/{id}/reminder` builds a message with the customer name, shop name, balance and shop UPI ID. It returns a link in the form `https://wa.me/<digits only>?text=<URL-encoded message>`. Without a phone or a due balance it returns 409.
3. The pop-up previews the message. **WhatsApp kholein** opens the link. The shopkeeper sends it in WhatsApp; BolPe sends nothing itself.
4. **Mark Sent** calls `POST /api/customers/{id}/reminder/sent`, which stores `last_reminded_at`. This records the shopkeeper's confirmation, not delivery.
5. The list then shows "Reminded today" or "Reminded X days ago".

**By voice** ("Ramesh Gupta ko reminder bhejo"), a single match opens the same preview with **Mark Sent**. If several customers match, the response is `disambiguate` with intent `send_reminder`. Choosing one calls `/api/voice/resolve`, which keeps the intent and returns the reminder, so the preview opens. If a reminder cannot be sent (no phone or no due balance), the pop-up shows the reason instead.

### 3.8 Doorstep / house-number collection

1. The **Doorstep / House-No Collection** toggle filters the loaded list in the browser to customers who are **flagged `is_doorstep` or have no phone**.
2. They are sorted by house number, with customers without one last.
3. Customers without a phone get **Phone jodiye**: type or dictate a 10-digit mobile, which is validated and saved with `PATCH /api/customers/{id}` (stored as `91XXXXXXXXXX`).

The API's `?doorstep=true` parameter is narrower: it filters on the `is_doorstep` flag only.

### 3.9 Spoken business Q&A (`summary_query`)

Example questions: *"Aaj ka hisaab kya hai?"*, *"Pichle hafte ki sale aur margin?"*, *"Kaunsa item sabse zyada bikta hai?"*, *"Koi restock suggestion?"*

```
question ─► parser: period + topics ─► SQL metrics ─► formatted facts + one tip
                                                             │
                        demo / no LLM key ─► Hinglish template
                        live ─► LLM (facts only) ─► digit check ─► answer
                                       └─ error, timeout, failed check ─► template
```

1. **Focus.** Keywords pick the period (today by default, 7 days or 30 days) and topics: sales, margin, top item, restock, outstanding.
2. **SQL first.** Period totals come from `daily_summaries`, item figures from `item_stats`, and dues from customer balances and ledger aging.
3. **Facts.** Python formats the values into JSON and picks one tip: a restock check for the item with the highest recorded quantity, or a reminder for the most overdue customer. The quantity comparison is across mixed units, and the tip does not read stock counts, so it is a prompt to check, not an inventory forecast.
4. **Phrasing.** In live mode the LLM receives a fixed system prompt and the facts JSON, not the question. The system prompt forbids inventing or changing numbers. Replies over 400 characters, or containing a digit sequence not in the facts, are discarded. See the limits of this check under [Accuracy guards](#current-limitations).
5. Item figures are all-time, and the answer says "ab tak" ("so far"). When the period has cash sales, a sales answer also gives cash and total sales.

Balance questions ("Ramesh Gupta ka kitna baaki hai") are a separate `balance_query` answered directly from the stored balance, without an LLM phrasing call.

### 3.10 Live intent routing

`intent_router.py` runs only when `MOCK_MODE=false` and the chosen LLM provider has a key.

1. **Fast path: the parser goes first.** `navigate`, `change_ui_language`, `set_voice`, `add_customer`, `export_csv`, `pin_change_blocked`, `confirm`, `cancel` and `undo` are final, and so is any complete money entry (`credit_sale`, `payment_received`, `mixed_entry`, `cash_sale` with lines) or stock change (`stock_add`, `stock_set`, `stock_untrack`). The LLM is not called for these, for text in which the parser finds the word "pin", or for empty or low-confidence speech. Before this fast path the LLM was asked about complete entries too, but the guards always kept the parser's reading, so the call only added latency.
2. **The LLM routes the rest** with JSON mode (`max_tokens` 180, reasoning off). Its intents are `navigate`, `change_ui_language`, `change_voice`, `record_udhaar`, `record_cash`, `record_payment`, `stock_update`, `stock_query`, `send_reminder`, `broadcast_offer`, `business_qa`, `add_customer` and `unknown`, with an optional Hinglish rewrite that the same parser reads.
3. **Guards:**
   - Amounts and quantities are computed by the parser. In an accepted rewrite, each must match its own spoken number.
   - If the parser matched customers, a rewrite cannot narrow or replace them, so "Ramesh" still asks which Ramesh.
   - Stock changes come only from the parser's reading of the original words; an LLM `stock_update` otherwise returns `stock_unclear`.
   - It cannot trigger undo, confirm, export or PIN actions. A customer name it supplies must have been heard (not checked for Hindi or Tamil script) and cannot be an app word such as "Analytics".
   - Invalid or unknown replies, errors and timeouts keep the parser's result.
4. **`source`** in the response is the model name when the LLM's route was used, and `deterministic` otherwise (including every fast-path command). The counters `llm_rescues` and `llm_routes_overruled` appear in `/api/metrics`.

---

## 4. Under-the-Hood Mechanics

### 4.1 Integer paise, signed amounts

Stored money is an integer number of paise (₹1 = 100). Quantities are integer thousandths (`quantity_milli`). Calculations use `Decimal` with half-up rounding, which avoids binary floating-point drift.

| `entry_type` | `amount_paise` | Effect |
| --- | --- | --- |
| `credit_sale` | positive | Customer owes more |
| `payment_received` | negative | Customer owes less |
| `cash_sale` | positive | No customer (`customer_id` is NULL); no balance changes |
| `reversal` | negative of the original | Cancels the row named in `reversal_of_id` |

**Invariant:** for each customer, `customers.balance_paise == SUM(ledger_entries.amount_paise)` over that customer's rows. A negative balance is an advance.

`balance_paise` is a cached total, updated in the same transaction as the rows. `CHECK` constraints enforce the sign rules, require a customer for udhaar and payments, and forbid one on cash sales. The invariant itself is maintained by application code and verified by tests, not by a database constraint.

### 4.2 Append-only ledger and group reversal

In normal operation, application code never updates or deletes `ledger_entries` rows; Fresh Shop Reset is the one exception (this is a code convention; there is no database trigger). A correction adds rows, which keeps history auditable.

- All lines of one confirmation, such as a sale plus a payment, share a `group_id`, so they succeed or are undone together.
- Undo inserts one reversal per original under a new `group_id`, atomically.
- `reversal_of_id` is `UNIQUE`, so a row can be reversed only once, even if two requests race.

Tables: `shops`, `customers`, `items`, `pending_entries`, `ledger_entries`, `daily_summaries`, `item_stats`, `api_usage`. Every connection sets `journal_mode=WAL`, `foreign_keys=ON` and `busy_timeout=5000`. Writes use `BEGIN IMMEDIATE`. The app serves a single shop (`shop_id = 1`), and its queries are scoped by shop.

**Migrations** run at startup. New columns are added in place. Because SQLite cannot change `NOT NULL` or `CHECK` rules, an older `ledger_entries` table is copied into the new shape in one transaction, keeping every row and ID, with a foreign-key check before commit. Back up a database you care about before upgrading.

### 4.3 Rollups

- `daily_summaries` (per shop per **IST** day): credit sales, cash sales, payments, sales that have a cost, estimated cost, entry count.
- `item_stats` (per item, all time): quantity, sales, costed sales, cost, sale count.

Both are updated with each write, so period totals do not rescan the ledger. A reversal subtracts from the **original entry's day**, so that day's totals are corrected.

- **Total sales** = credit sales + cash sales. Credit vs. recovery excludes cash.
- **Margin on Sales** = costed sales − estimated cost, over 30 days, including cash sales. Only lines with a saved cost and a known quantity count. It is not cash profit, because udhaar is unpaid.
- **Calendar windows:** "7 days" is today plus the previous six IST days.
- **Aging** is computed from the ledger when requested. For each positive balance, the debt is assigned to the newest unreversed sales first, which means payments clear the **oldest** sales first (FIFO). Age is counted in elapsed whole days.
- **Top overdue** counts only debt older than 7 days, ranked by the 30+ day amount, then the total overdue.

**Stock deduction** happens in the same transaction as the ledger rows. Each sale row stores `stock_deducted_milli`, the amount actually removed after clamping at zero, so undo never returns more than was taken (selling 10 L from a 4 L shelf and undoing gives 4 L). Each item also has a `stock_epoch` that increases when the count is overwritten or tracking is switched off. Undo restores stock only if the epoch is unchanged, so an old deduction is never added to a fresh count. A **+ Stock** delivery does not change the epoch.

### 4.4 Deterministic Indian unit math

Quantities are converted in Python, never by the LLM.

| Spoken | Value |
| --- | --- |
| `aadha` | 0.5 |
| `paav` | 0.25 |
| `dedh` | 1.5 |
| `dhai` | 2.5 |
| `sawa N` / `paune N` | N + 0.25 / N − 0.25 |
| `paanch sau gram` | 500 g = 0.5 kg |

Number words combine with `sau` and `hazaar`; grams and millilitres convert to kg and litres. The ambiguous words "do" and "ek" count as numbers only next to context such as a unit, currency or item, so "kar do" is not read as 2. Line amount = rate × quantity, rounded to whole paise. A line is capped at ₹1 crore and 1,000 units.

### 4.5 PIN security

- The 4-digit PIN is stored only as a bcrypt hash (cost 12).
- Each protected request must send `X-Shop-Pin`, which is checked on the server. The UI pop-up is a convenience, not the security boundary.
- A wrong PIN returns 401. The fifth consecutive failure returns 429 and starts a 60-second cooldown with `Retry-After`. During it, even the correct PIN is refused. A correct PIN resets the counter.
- Lockout state is stored in SQLite, so it survives a restart.
- The UI masks the PIN as `••••`. After verification it keeps the PIN in memory for up to 2 minutes, never in browser storage.
- PIN security depends on HTTPS whenever the app is accessed over a network. The app itself serves plain HTTP.

### 4.6 Soft delete and anonymization

Hard-deleting a customer would break the ledger's foreign keys and history. Instead, the PIN-protected delete:

1. Returns 409 with a warning if the balance is not zero, unless `confirm=true`.
2. Sets the name to "Deleted Customer"; clears phone, house and tag; turns off the doorstep flag; sets `is_deleted = 1`.

3. In the same transaction, replaces the customer's new-customer name and phone in saved drafts (`pending_entries.draft_json`) with `[deleted]`. A draft matches if it targets the customer's ID, committed their entries, or holds the same name or phone as new-customer details. Matching pending drafts are cancelled, so they cannot recreate the customer. Another unsaved person's draft with the same name is treated the same way.

This updates database rows; it does not securely erase old bytes from SQLite files, backups or earlier CSV exports.

Ledger rows and the balance stay. The customer disappears from lists, search and voice matching, but amounts still count in shop totals and can appear in exports and overdue rankings as "Deleted Customer".

### 4.7 Upstream calls and logging

| Call | Endpoint | Request |
| --- | --- | --- |
| Speech-to-text | `POST https://api.sarvam.ai/speech-to-text` | Multipart `file`, `model`, `language_code` |
| Chat (routing and phrasing) | `POST https://api.sarvam.ai/v2/chat/completions` | JSON mode, `temperature: 0`, `reasoning_effort: null`, `max_tokens: 180` for routing |
| Text-to-speech | `POST https://api.sarvam.ai/text-to-speech` | `text`, `language_code`, `model`, `speaker` (`priya` or `shubh`) |
| Demo text-to-speech | Microsoft's online service, via `edge-tts` | Text and a neural voice name |

Sarvam calls use the `api-subscription-key` header. With `LLM_PROVIDER=openai`, chat goes to OpenAI with a Bearer token and without `reasoning_effort`. Speech-to-text and LLM calls have a 7-second deadline each and Sarvam text-to-speech has 4 seconds, after which `edge-tts` gets 6 seconds; the app waits up to 11.5 seconds for audio. Reply audio goes through `reply_audio.py`: an in-memory LRU cache of 128 successful clips keyed by (mode, language, gender, text), with identical in-flight requests sharing one upstream call. Cache hits use no daily-cap request. The cache is never written to disk or logged and is cleared on restart, Fresh Shop Reset and customer deletion. With `speak: true`, `/process` and `/process-audio` add `audio_base64` and `audio_mime` for the sentence the app will read (not for `new_customer`, `add_customer` or undo), waiting at most 2.5 seconds; if the audio is not ready they are `null`, and the app's `/speak` call joins the synthesis already running. Timeouts and errors fall back to the parser, the template, `edge-tts`, browser speech or text input. All calls share one `httpx` client, so they reuse an open HTTPS connection (kept for 5 minutes); when the mic is tapped in live mode, `POST /api/voice/warm` opens that connection with a key-less `HEAD` (at most every 20 s) so the recording's speech-to-text call skips the handshake; speech runs in its own thread pool so slow recognition or LLM calls cannot delay it. The text-to-speech body (`text`, `language_code`, `model`, `speaker`) matches Sarvam's reference as checked on 2026-11-29, plus `output_audio_codec: "mp3"` (about 4x smaller than WAV for the same speech) and `pace: 1.1` (`edge-tts` uses `rate="+10%"`), so replies download and finish sooner; the content type is read from the audio itself (`RIFF` = WAV, otherwise MP3); `priya` and `shubh` are listed bulbul:v3 speakers. A browser recording's codec suffix is removed from its content type before upload.

**Daily cap.** Every Sarvam or OpenAI request first reserves a slot in `api_usage` (one row per shop per IST day) inside a `BEGIN IMMEDIATE` transaction, so concurrent requests cannot exceed `LIVE_API_DAILY_LIMIT`. Reservations count even if the request then fails; blocked ones are not counted. If the count cannot be recorded, a capped request is not made. The count survives restarts and Fresh Shop Reset. One warning per day is logged when the limit is reached.

| Once capped | Behaviour |
| --- | --- |
| Intent routing | Skipped; the deterministic parser's result stands |
| Business answer | SQL template |
| Speech-to-text | No upload; `retry` with `live_limit_reached: true` |
| Text-to-speech | `edge-tts` (or browser fallback if disabled or unavailable) |
| `/api/health`, `/api/voice/capabilities` | `voice_mode: "demo"`, so the app listens with the browser. Health also adds `live_limit_reached: true`; `mock_mode` stays `false` |

The UI reloads health when a response carries `live_limit_reached`. If it has not reloaded yet, the next mic tap may get that response once, then switches to browser recognition. If the browser has no speech recognition, type instead.

**Demo voices.** When live voice is off, `/api/voice/speak` uses `en-IN-NeerjaNeural` / `PrabhatNeural`, `hi-IN-SwaraNeural` / `MadhurNeural` or `ta-IN-PallaviNeural` / `ValluvarNeural` (female / male) and returns base64 MP3 in the same shape as Sarvam. It has a hard 6-second limit and returns `{"fallback": "browser"}` on any failure; after two failures in a row it returns that at once for 3 seconds. Logs record only the failure type. In live mode, a Sarvam speech error or 4-second timeout falls back to it at once. With `NEURAL_TTS_ENABLED=false`, `edge-tts` is never called and the response is the browser fallback; any value other than `true`, `1`, `yes` or `on` counts as false. The switch is read at startup and does not affect Sarvam or LLM calls. `edge-tts` is also used in live mode once the daily cap below is reached. The UI reuses one audio element, stops any clip and browser speech before the next, and silences itself before opening the mic.

The voice pipeline's failure logs record the operation, the HTTP status and reason phrase plus the provider's short error code, or the error type, and the time limit for timeouts. They never record keys, transcripts or response bodies (an error message can quote the request text, so it is not logged). uvicorn's access log records request URLs, which includes customer search text (`?q=`).

`/api/metrics` returns in-memory counters and average voice latency. They reset on restart.

### 4.8 Live-mode privacy

| Data | Recipient | When |
| --- | --- | --- |
| Main-mic audio, including anything said in it (a PIN or phone number too) | Sarvam speech-to-text | Every live recording, before the words are known |
| Command text, typed or transcribed | LLM provider (Sarvam or OpenAI) | Every command except the fast-path ones in step 1 of [routing](#310-live-intent-routing). Names, amounts and any numbers in the text are included |
| Pre-computed business figures; the tip can name an overdue customer | LLM provider | `summary_query` phrasing |
| Text of spoken replies and questions: names, amounts, balances (the app does not read mobile numbers back) | Sarvam text-to-speech; Microsoft through `edge-tts` when Sarvam speech fails or times out, and after the daily limit (unless `NEURAL_TTS_ENABLED=false`) | Whenever the app speaks |
| Pop-up replies: yes / no, which customer, a new customer's name and mobile | The browser's speech recognition, which may use its vendor's online service. The text then goes only to the BolPe server | Both live and demo mode |

The PIN exclusion covers the LLM only, and relies on the word "pin" being recognised: four digits said without that word are treated as ordinary speech. The server stores no transcripts and does not log speech.

`MOCK_MODE=true` stops all Sarvam and OpenAI calls. `LLM_PROVIDER=openai` with a blank `OPENAI_API_KEY` keeps Sarvam voice while sending nothing to a language model.

---

## 5. API Reference & Test Coverage

### Endpoints

**PIN** means the request needs the `X-Shop-Pin` header. All other endpoints are unauthenticated.

| Method | Path | PIN | Purpose |
| --- | --- | :---: | --- |
| GET | `/api/health` | | Status, `voice_mode`, `mock_mode`; `live_limit_reached` when capped |
| GET | `/api/voice/capabilities` | | Voice mode, limits, languages, live model IDs |
| GET | `/api/voice/presets` | | Demo utterances |
| POST | `/api/voice/process` | | Interpret text; may create a draft. The response includes `source` and, for screen language, `ui_language` |
| POST | `/api/voice/parse` | | Same as `/api/voice/process` |
| POST | `/api/voice/process-audio` | | Check audio, transcribe (live), interpret |
| POST | `/api/voice/resolve` | | Supply a customer, new-customer details or amounts; refresh a preview; resolve a reminder choice |
| POST | `/api/voice/speak` | | Sarvam (live) or `edge-tts` (demo) audio, or a browser-fallback signal |
| POST | `/api/voice/confirm-reply` | | Classify a spoken yes/no; writes nothing |
| POST | `/api/voice/choose` | | Match a spoken answer to one of the offered customers; writes nothing |
| GET | `/api/ledger` | | Recent entries (`customer_id`, `limit`) |
| POST | `/api/ledger/cash-draft` | | Preview a manual cash sale |
| POST | `/api/ledger/commit` | | Commit a draft (idempotent) |
| POST | `/api/ledger/cancel` | | Cancel an uncommitted draft |
| POST | `/api/ledger/undo/{group_id}` | | Reverse a group within 10 seconds |
| GET | `/api/customers` | | List and search (`q`, `doorstep`) |
| POST | `/api/customers` | | Create a customer |
| GET | `/api/customers/{id}` | | Details, up to 100 entries, aging |
| PATCH | `/api/customers/{id}` | | Update name, phone, house, tag or doorstep flag |
| DELETE | `/api/customers/{id}` | **PIN** | Anonymize (`confirm=true` if the balance is not zero) |
| GET | `/api/customers/{id}/reminder` | | WhatsApp message and link |
| POST | `/api/customers/{id}/reminder/sent` | | Record a sent reminder |
| POST | `/api/customers/offer-links` | | Build WhatsApp offer links |
| GET | `/api/items` | | Items with rates and costs |
| PATCH | `/api/items/{id}` | | Update rate, cost, stock (`stock_milli`, `null` stops tracking), `add_stock_milli` or low-stock threshold |
| GET | `/api/analytics/summary` | | Shop metrics |
| GET | `/api/settings` | | Shop name, owner, UPI ID, masked PIN, voice mode and preferences |
| PATCH | `/api/settings/voice` | | Change reply voice or language |
| POST | `/api/settings/verify-pin` | **PIN** | Verify the PIN |
| POST | `/api/settings/reset-demo` | **PIN** | Fresh Shop Reset |
| PUT | `/api/settings/pin` | **PIN** | Change the PIN |
| PUT | `/api/settings/profile` | **PIN** | Change the shop and owner name |
| PUT | `/api/settings/upi` | **PIN** | Change the UPI ID |
| GET | `/api/export/csv` | **PIN** | Download the ledger as CSV |
| GET | `/api/metrics` | **PIN** | Operational counters |

### Test coverage

```bash
npm --prefix frontend run build   # otherwise the static-file tests are skipped
pytest -q
```

The suite has **551 tests** (counting parameterized cases) in `tests/test_bolpe.py`. Database tests use a fresh temporary SQLite file, guards block real `httpx` and `aiohttp` calls, and the neural voice is simulated. Tests lower the bcrypt cost for speed.

| Area | Tests | What is verified |
| --- | :---: | --- |
| Boot and seed | 3 | Zero-key voice-to-commit run; seed balances equal ledger sums; aging buckets; mock defaults in `.env.example` and Compose |
| Parser | 10 | Mid-sentence correction (parse and commit); six unit-math phrases; Hindi and Tamil; low-confidence retry |
| Edge statuses | 3 | Duplicate-name disambiguation; new customer and missing rate; overpayment acknowledgement |
| Commit and undo | 3 | Idempotent replay; atomic group reversal and repeat-undo refusal; expiry after 10 seconds |
| PIN and export | 7 | bcrypt storage; 401 for missing or wrong PIN; PIN change, lockout and recovery; CSV output |
| Customers, reminders, analytics | 11 | Anonymization with history kept; WhatsApp link and basic queries; Doorstep API filter; Mark Sent; search across scripts and house numbers; overdue ranking |
| PWA and routing | 15 | Built SPA and PWA files; real PNG sizes; 404 for missing files; SPA fallback |
| Business Q&A (demo) | 6 | Four sample questions; answers reflect new entries; template numbers come from the facts |
| Business Q&A (live, mocked) | 9 | Facts-only LLM payload; three replies with unsupplied numbers rejected; fallback on HTTP 500, timeout, bad JSON, empty content and network error |
| STT, TTS, router rescue (live, mocked) | 6 | Request format; STT and TTS fallback; 15-second rejection before upload; `/v2` routing of a command the parser cannot read |
| Preview amount lock | 6 | Raising, lowering or removing a rate blocks commit until re-previewed, including drafts made ready through `/resolve`; unrelated and explicit amounts still commit; replay is unaffected |
| Draft scrubbing | 2 | Committed, pending, cancelled and targeted drafts are scrubbed; unrelated drafts are kept; scrubbed drafts cannot recreate a customer; refused deletes change nothing |
| Voice reminder disambiguation | 2 | Intent survives `/resolve`; no-phone case; invalid choices rejected; a reminder draft cannot be committed |
| Demo phone numbers | 1 | Seed phones use only the test series |
| Cash sales | 22 | Commands and manual path; payments mentioning cash stay payments; sales, margin and top items update while balances and aging do not; undo, CSV, rate lock and schema constraints |
| Database migration | 1 | An old-shape ledger upgrades with all rows, foreign keys and indexes intact |
| Voice settings and language | 12 | Defaults and validation; language detection and override; spoken phrasing; Sarvam speaker mapping |
| Yes/no replies | 19 | Confirm, cancel and unclear cases; no drafts written |
| Voice commands | 24 | Tabs, voice and language changes, low-confidence refusal, PIN-gated export, PIN change blocked, ledger phrases not treated as commands |
| Stock seed and migration | 2 | Tracked, low and untracked seed items; the previous build's database gains columns with history unchanged |
| Stock deduction and undo | 11 | Deduct on commit only; replay and repeat undo; multi-line; clamp at zero; untracked stays NULL; changes between sale and undo |
| Stock API | 10 | Toggle, + Stock, threshold, rejected values |
| Voice stock | 24 | Add, set, stop tracking, low-stock answers, unclear and low-confidence speech changes nothing |
| Stock and offer word safety | 6 | Khata, cash, reminder and Q&A speech is not captured |
| Offer broadcast | 19 | Recipients, encoding, no invented details or balances, validation, test-number flag, voice parameters |
| Fresh Shop Reset | 5 | PIN and lockout, full wipe with no re-seed, empty shop usable, not reachable by voice |
| Shop profile | 9 | PIN required; new names used after reset and restart in settings, reminders and offers; line breaks flattened; blank, long, partial and extra fields rejected |
| Neural demo voices | 34 | All six voice mappings; fallback on errors, empty audio and the time limit; cooldown; no text in logs; it answers at once when live Sarvam speech returns an error, times out, has no network or no audio (status, reason and code logged, not the message), and the browser voice is used if it is switched off; `NEURAL_TTS_ENABLED` off switch, its parsing and shipped defaults; pinned package |
| Demo presets | 19 | Exact order and categories; each preset's result; direct udhaar and corrected sales commit for the right customer; a correction without a customer saves nothing; advance amount |
| Item discount offers | 23 | Voice item and discount extraction; messages for every template; validation; single-customer speech is not broadcast |
| Live API daily cap | 21 | Fallback for each kind of call with nothing sent upstream; one warning without secrets; restart and reset persistence; IST midnight; failed calls count; unlimited; concurrency; OpenAI; privacy switch; setting parsing and shipped defaults |

| Screen language and app commands | 21 | `change_ui_language` in Hinglish, English and native script without touching voice settings; voice-language commands stay separate; navigation is never a new customer; add-customer commands write nothing; native-script placeholder examples parse |
| Live intent router (mocked) | 52 | App commands, complete udhaar / payment / cash / corrected entries and stock changes take the fast path with no LLM call; routing asks for 180 tokens with reasoning off; `source` attribution and `/parse`; changed, invented or reused numbers refused; same-name customers not narrowed; no stock, undo, confirm or export from the LLM; malformed replies; PIN speech not sent to the LLM |
| Live speech and audio | 5 | 4 s speech and 7 s other limits; the app waits longer than Sarvam plus the fallback; busy recognition / LLM threads cannot hold up speech; only `voice.js` uses browser speech; bare audio content type |
| Reply audio cache and inline audio | 11 | Repeated live and demo sentences served from the cache with no upstream call or cap request; keyed by language and gender; failures not cached; 128-clip limit; cleared by reset and customer deletion; `/process` and `/process-audio` with `speak` return the audio, without it the response is unchanged; no audio for sentences the app doesn't read; slow audio doesn't delay the reply and `/speak` joins the running synthesis |
| Spoken customer choice | 13 | Surname, tag, house, native script and position; ambiguous or negated answers choose nobody; writes nothing |

Several live-mode tests also check that a fake API key, and where relevant the spoken or generated text, do not appear in captured logs.

**Browser checks (not in the repository).** During development, 82 headless Chrome checks passed against a temporary database, with speech recognition, speech output, the microphone and its loudness simulated, and live mode faked by intercepting requests. They covered the main UI flows, Display Language layout at 390 and 360 px, hands-free forms, screen language by voice, the Sample commands link, silence auto-stop, the *Listening / Sending audio / Thinking* status, recording without Web Audio, a refused mic permission shown on screen, iPhone-style `audio/mp4` uploads named `.m4a`, inline reply audio played without a `/speak` request, the echo-cancellation / noise-suppression mic request at the default bitrate with its fallback, recordings of 1000 bytes or less never uploaded, a Sarvam failure shown instead of "speak again", a Devanagari name finding a Latin customer with the unclear-answer hint in the Display Language, in Auto mode an English command heard back in `en-IN` with a spoken "Yes." saving once, and a spoken "yes" ("Yes.", "यस", "एस") saving once in demo and live mode while a faint "yes" saves nothing but is shown on screen, the pop-up still listening when the browser voice fails, offer Select all / per-customer ticks / Send next (one chosen chat per tap) at 390 and 360 px in every Display Language, and a deployment's default Display Language shown until the user picks one, without being saved. The harness is not committed, so they cannot be rerun from this repository.

**Not covered by the suite:** React UI behaviour (including the hands-free timing), real microphones, installed voices and browsers, the Docker build and runtime, and real Sarvam or OpenAI responses. Tests for the accuracy check cover unsupplied digits only, not the gaps described under [Accuracy guards](#current-limitations).
