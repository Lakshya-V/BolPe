---
name: sarvam-voice
description: Voice pipeline conventions. Read before editing STT, TTS, LLM extraction, MOCK_MODE, intents, or quantity parsing.
---

# Sarvam voice pipeline

## Models & limits

- Read `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `LLM_PROVIDER`, and `LLM_MODEL` from env vars. Do not hardcode model IDs.
- Enforce a 15-second maximum recording duration on both frontend and backend.
- Timeouts per upstream call (`app/limits.py`): 7 s for speech-to-text and LLM calls, 8 s for live text-to-speech; `voice.js` waits 9.5 s for audio. Fall back gracefully to the parser, a template, browser `SpeechSynthesis` or text input. Chained calls add up (up to 14 s before an answer, 21 s for Q&A).
- All app speech goes through `speakText()` in `frontend/src/voice.js` (`/api/voice/speak` first). No component calls `speechSynthesis` directly.
- Live recording stops after about 2.2 s of silence following speech; keep tap-to-stop and the 15-second cap.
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

- The parser's app commands are final and never sent to the LLM: `navigate`, `change_ui_language`, `set_voice`, `add_customer`, `export_csv`, `pin_change_blocked`, `confirm`, `cancel`, `undo`. Also keep text mentioning the PIN, and low-confidence speech, away from the LLM.
- Everything else: the LLM routes (`navigate`, `change_ui_language`, `change_voice`, `record_udhaar`, `record_cash`, `record_payment`, `stock_update`, `stock_query`, `send_reminder`, `broadcast_offer`, `business_qa`, `add_customer`, `unknown`).
- Treat its reply as untrusted. Never replace a complete money or stock reading from the parser. Never accept unspoken numbers, or narrow same-name customers. Stock changes come only from the parser. Never let it undo, confirm, export or touch the PIN.
- Every response has `source`: the model name or `deterministic`.

## Live-mode privacy

Main-mic audio (anything said, a PIN included) goes to Sarvam STT. Most command text, with names and amounts, goes to the LLM provider. Spoken reply text goes to Sarvam TTS (Microsoft `edge-tts` after the daily cap). Pop-up replies, including new-customer names and mobiles, use browser recognition, which may be an online vendor service. Keep `README.md` and `IMPLEMENTATION.md` accurate when this changes. Never log any of it.

## Demo-mode speech output

When live voice is off, `/api/voice/speak` uses `edge-tts` (`app/neural_tts.py`): `en-IN` Neerja / Prabhat, `hi-IN` Swara / Madhur, `ta-IN` Pallavi / Valluvar (female / male). Return base64 MP3 within a hard 3 s, else `{"fallback": "browser"}`; cool down 30 s only after two failures in a row. It sends the spoken text to Microsoft, so keep that disclosed, never log the text, and keep tests offline. The app must boot and work without internet.

## Intents

`credit_sale`, `payment_received`, `mixed_entry`, `cash_sale`, `balance_query`, `summary_query`, `send_reminder`, `undo`, `confirm`, `cancel`, `navigate`, `set_voice`, `export_csv`, `pin_change_blocked`, `stock_add`, `stock_set`, `stock_untrack`, `low_stock_query`, `stock_unclear`, `broadcast_offer`, `change_ui_language`, `add_customer`, `unknown`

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

`voice_gender` (`female` default, `male`) and `preferred_language` (`auto` default, `en-IN`, `hi-IN`, `ta-IN`). Auto: Tamil script -> `ta-IN`; Devanagari or Hinglish -> `hi-IN`; otherwise `en-IN`. Responses carry `reply_language`, `voice_gender` and `speech_text`. Demo mode uses browser `en-IN` / `hi-IN` voices; there is no Tamil reply phrasing yet.

## Hands-free confirmation

Listen only after the prompt finishes. Classify with `/api/voice/confirm-reply` (writes nothing): save only on a clear yes with confidence >= 0.65; unknown words, numbers or mixed signals are `unclear`. Keep tap buttons visible, and ignore late replies after a tap.

## Hands-free forms

`useHandsFree.js`: speak, then listen once; typing, tapping or closing cancels late replies; at most two retries, then wait.

- `AddCustomerSheet.jsx`: name -> mobile or "skip" -> "Save karein?". Save only on a clear yes (confidence >= 0.65) or a tap.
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
