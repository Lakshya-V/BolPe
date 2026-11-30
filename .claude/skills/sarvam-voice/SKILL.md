---
name: sarvam-voice
description: Voice pipeline conventions. Read before editing STT, TTS, LLM extraction, MOCK_MODE, intents, or quantity parsing.
---

# Sarvam voice pipeline

## Models & limits

- Read `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `LLM_PROVIDER`, and `LLM_MODEL` from env vars. Do not hardcode model IDs.
- Enforce a 15-second maximum recording duration on both frontend and backend.
- Timeouts per upstream call (`app/limits.py`): 7 s for speech-to-text and LLM calls, 4 s for live Sarvam text-to-speech, after which `/api/voice/speak` falls back at once to `edge-tts` (6 s), then the browser; `voice.js` waits 11.5 s for audio. Keep `FETCH_LIMIT_MS` above Sarvam + neural limits. Fall back gracefully to the parser, a template, `edge-tts`, browser `SpeechSynthesis` or text input. Chained calls add up (fast-path entries up to 7 s before an answer, routed commands 14 s, Q&A 21 s).
- Upstream calls share one `httpx` client from `_client()` (keep-alive; pass `timeout=` per request). Speech runs on `_TTS_EXECUTOR`, everything else on `_EXECUTOR`, so abandoned slow calls can't queue replies. Log failures with status, reason phrase and the provider's error code only, never the error message (it can quote the text). Error payloads returned with HTTP 200 (`{"error": {...}}`) count as failures (`_raise_for_provider_error`). An empty transcript is logged with its `request_id` only.
- Sarvam TTS body is `text`, `language_code`, `model`, `speaker` (checked 2026-11-29); `inputs` / `target_language_code` are the old shape and must not come back.
- Live mic (`recordAudio` in `voice.js`): call `unlockAudio()` synchronously in the tap; Web Audio failures must never stop `MediaRecorder` (no silence detection then: `autoStop: false`, tap to send). Map mic errors to readable messages, reject empty recordings, name iOS `audio/mp4` uploads `.m4a`. Home shows Listening → Sending audio (XHR upload, `uploadForm`) → Thinking and keeps errors under the mic.
- All app speech goes through `speakText()` in `frontend/src/voice.js` (`/api/voice/speak` first). No component calls `speechSynthesis` directly.
- Live recording stops after about 1.2 s of silence following at least 400 ms of continuous speech; keep tap-to-stop and the 15-second cap. A pause over 1.2 s mid-sentence ends the recording.
- `recordAudio` asks only for echo cancellation and noise suppression (ideal constraints) and uses the default `MediaRecorder` bitrate; never force `sampleRate` or `audioBitsPerSecond`. On any rejection other than permission it retries with `{audio: true}`. Clips of 1000 bytes or less are rejected before upload.
- `/process-audio` tells failure apart from silence: Sarvam failed or timed out (`transcribe` returns None, e.g. HTTP 402 no credits) -> `stt_error: true` with `STT_ERROR_PROMPT`; an empty transcript (`("", 0.0)`) -> `RETRY_PROMPT` ("Awaaz saaf nahi aayi").
- All reply audio goes through `app/reply_audio.get()` (Sarvam, then `edge-tts`): LRU cache of 128 successful clips keyed by (mode, language, gender, text), shared in-flight synthesis, cleared by Fresh Shop Reset and customer deletion. Never log or persist it.
- `/process` and `/process-audio` take opt-in `speak` (JSON bool / form field): the response then has `audio_base64` / `audio_mime` for the sentence the app will say (`speech_text or prompt`; none for `new_customer`, `add_customer`, undo). It waits at most `INLINE_TTS_WAIT_SECONDS` (2.5 s), else nulls and the app's `/speak` joins the running synthesis. The app passes it to `primeReplyAudio()` so `speakText()` skips `/speak`. Without `speak` the responses are unchanged.
- Live TTS speakers: `female` -> `priya`, `male` -> `shubh`, with the reply `language_code`.

## MOCK_MODE

When `MOCK_MODE=true` or keys are blank, run deterministic rule/mock extraction with **no external network calls** (speech output is the one exception, below). It handles typed or preset Hinglish, Hindi, and Tamil utterances, including:

- mid-sentence corrections
- duplicate names
- unknown customer
- unknown item price
- noisy low-confidence clips

## Live intent routing

`app/intent_router.py`; chat goes to Sarvam `POST /v2/chat/completions` (or OpenAI) in JSON mode.

- Fast path, never sent to the LLM: the parser's app commands (`navigate`, `change_ui_language`, `set_voice`, `add_customer`, `export_csv`, `pin_change_blocked`, `confirm`, `cancel`, `undo`) and every complete reading (`intent_router.complete_reading`: a money intent with lines, or `stock_add` / `stock_set` / `stock_untrack`). Also keep text mentioning the PIN, and low-confidence speech, away from the LLM. Routing uses `max_tokens` 180 with reasoning off.
- Everything else: the LLM routes (`navigate`, `change_ui_language`, `change_voice`, `record_udhaar`, `record_cash`, `record_payment`, `stock_update`, `stock_query`, `send_reminder`, `broadcast_offer`, `business_qa`, `add_customer`, `unknown`).
- Treat its reply as untrusted. Never replace a complete money or stock reading from the parser. Never accept unspoken numbers, or narrow same-name customers. Stock changes come only from the parser. Never let it undo, confirm, export or touch the PIN.
- Every response has `source`: the model name or `deterministic`.

## Live-mode privacy

Main-mic audio (anything said, a PIN included) goes to Sarvam STT. Command text outside the fast path, with names and amounts, goes to the LLM provider. Spoken reply text goes to Sarvam TTS (Microsoft `edge-tts` when Sarvam fails or times out, and after the daily cap, unless `NEURAL_TTS_ENABLED=false`). Pop-up replies, including new-customer names and mobiles, use browser recognition, which may be an online vendor service. Keep `README.md` and `IMPLEMENTATION.md` accurate when this changes. Never log any of it.

## Demo-mode speech output

When live voice is off, or live Sarvam speech fails or times out, `/api/voice/speak` uses `edge-tts` (`app/neural_tts.py`): `en-IN` Neerja / Prabhat, `hi-IN` Swara / Madhur, `ta-IN` Pallavi / Valluvar (female / male). Return base64 MP3 within a hard 6 s, else `{"fallback": "browser"}`; cool down 3 s only after two failures in a row. It sends the spoken text to Microsoft, so keep that disclosed, never log the text, and keep tests offline. The app must boot and work without internet.

## Intents

`credit_sale`, `payment_received`, `mixed_entry`, `cash_sale`, `balance_query`, `summary_query`, `send_reminder`, `undo`, `confirm`, `cancel`, `navigate`, `set_voice`, `export_csv`, `pin_change_blocked`, `stock_add`, `stock_set`, `stock_untrack`, `low_stock_query`, `stock_unclear`, `broadcast_offer`, `change_ui_language`, `add_customer`, `unknown`

## Customer name matching

`_match_customers` compares name words exactly, then, for spoken words outside `_VOCAB`, with `phonetic.same_name` (transliterate Devanagari / Tamil, normalize kh/th/ph/bh/dh/gh/aa/ee/oo, equal keys, or ratio >= 0.80 with identical consonants). Never loosen it to plain fuzzy ratio: "Ramesh" / "Rakesh" are 0.83 similar. `_name_tokens` must keep combining marks (Python's `\w` drops Devanagari vowel signs). Names are stored as spoken.

## Edge statuses

| Status | Trigger | Prompt |
| --- | --- | --- |
| `retry` | confidence < 0.65 | "Awaaz saaf nahi aayi, dobara boliye" |
| `disambiguate` | more than one customer matches | "Ramesh Gupta (B-12) ya Ramesh Yadav (doodh)?" |
| `new_customer` | no customer matches | "\<Name\> list mein nahi hai. Naya customer jodein?" |
| `needs_amount` | item has no saved price | "\<Item\> ka rate save nahi hai—kitne rupaye likhne hain?" |

## Cash sales

Cash or nakad plus sale wording ("Cash mein 2 kilo cheeni biki", "Sold 3 litre milk cash", "Cash sale 150"). Udhaar words, questions and customer payments ("Ramesh ne 500 cash diye") are never cash sales. Confirm with "Cash Sale — No Udhaar".

## App commands

Strict matching: every word must belong to the command's vocabulary.

- Tabs: "Home dikhao", "Customers kholo", "Analytics dikhao", "Settings kholo".
- Voice: "Male voice lagao", "Female voice chuno", "Speak in English", "Switch to Hindi", "Switch to Tamil".
- Screen language: "Screen Hindi mein karo", "Display language English karo", "App Tamil mein dikhao". Needs a screen word; never changes voice settings; confirm aloud in the chosen language.
- "Naya customer jodo" / "Add new customer" only opens the Add Customer form. App words are never customer names.
- "CSV export karo" only opens the PIN pop-up.
- The Shop PIN can never be changed by voice, and Fresh Shop Reset has no voice command.

## Reply voice

`voice_gender` (`female` default, `male`) and `preferred_language` (`auto` default, `en-IN`, `hi-IN`, `ta-IN`). Auto: Tamil script -> `ta-IN`; Devanagari -> `hi-IN`; romanized speech -> `en-IN` when Sarvam's detected `language_code` is `en-IN` or it has an English command word (`voice_commands._ENGLISH_COMMAND`), unless a Hindi grammar word (`_HINDI_GRAMMAR`) was heard; otherwise Hinglish words -> `hi-IN`, else `en-IN`. With Auto, `/process-audio` sends Sarvam `language_code: "unknown"`; an explicit Voice Language is sent as-is and always wins. Responses carry `reply_language`, `voice_gender` and `speech_text`. Demo mode uses browser `en-IN` / `hi-IN` voices; there is no Tamil reply phrasing yet.

## Hands-free confirmation

The reply is heard in `en-IN` whenever `reply_language` is `en-IN` (`voice.js` `replyRecognitionLanguage`), so "yes" is not misheard. With an `en-IN` reply, `summary_query` answers use `template_summary_en` / `_SUMMARY_SYSTEM_PROMPT_EN` (English only, same grounding check). Recognition keeps `maxAlternatives = 1` (one guess). A reply below `MIN_REPLY_CONFIDENCE` saves nothing but is shown in a toast. If the browser voice fails with anything other than `interrupted` / `canceled`, `speakText` still resolves `done` true so the mic opens. Sarvam TTS asks for `output_audio_codec: "mp3"` and `pace: limits.TTS_PACE`; `reply_audio` labels the clip from its bytes. `POST /api/voice/warm` (mic tap, live only) pre-opens the connection; it must stay key-less and data-less. Deployment defaults `DEFAULT_VOICE_LANGUAGE` / `DEFAULT_VOICE_GENDER` are applied once per value (`shops.voice_defaults_applied`); `DEFAULT_UI_LANGUAGE` reaches the app through `/api/health` and is never saved. Tests: 551 pytest, 82 headless browser checks.

A `ready` draft's `speech_text` ends with `voice_commands.YES_NO_HINT[reply_language]` ("Haan ya nahi boliye." / "Say yes or no." / Tamil); the on-screen `prompt` is unchanged. yes, confirm, ok, haan, ji and aam confirm in every language; "ji" is not a strong yes, so "nahi ji" cancels.

Listen only after the prompt finishes. Classify with `/api/voice/confirm-reply` (writes nothing): save only on a clear yes with confidence >= 0.50; unknown words, numbers or mixed signals are `unclear`. Keep tap buttons visible, and ignore late replies after a tap.

## Hands-free forms

`useHandsFree.js`: speak, then listen once; typing, tapping or closing cancels late replies; at most two retries, then wait.

- `AddCustomerSheet.jsx`: name -> mobile or "skip" -> "Save karein?". Save only on a clear yes (confidence >= 0.50) or a tap.
- New customer in a draft: number or "skip" goes on to "Confirm karein?"; "nahi" cancels.
- Which customer: `/api/voice/choose` (writes nothing); ambiguous or negated answers choose nobody.

## Stock commands

Need "stock", a known item, a quantity and exactly one add or set verb; otherwise `stock_unclear` and change nothing. "tracking band karo" stops tracking. "Kya khatam hone wala hai?" is `low_stock_query`. Changes apply immediately, so read back old and new counts. A known customer or udhaar/payment words make it khata speech.

## Offer broadcast

An offer or discount word plus a send or make word, with no customer and no khata words. Extract template, occasion, `item_name` and `discount_text` (percent 1-90 or rupees off) only from what was said; never invent them. An item discount with no festival or weekend word uses the `item` template. Voice prepares links; it never sends.

## Deterministic math

Normalize quantities in Python, not in the LLM:

| Spoken | Quantity (kg) |
| --- | --- |
| aadha kilo | 0.5 |
| paav | 0.25 |
| dedh kilo | 1.5 |
| dhai kilo | 2.5 |
| paanch sau gram | 0.5 |

## Spoken Q&A

For `summary_query`, pass only pre-computed SQL results to the LLM, to phrase concisely. Never let the LLM invent numbers or ungrounded suggestions.
