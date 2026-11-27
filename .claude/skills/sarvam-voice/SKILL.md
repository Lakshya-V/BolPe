---
name: sarvam-voice
description: Voice pipeline conventions. Read before editing STT, TTS, LLM extraction, MOCK_MODE, intents, or quantity parsing.
---

# Sarvam voice pipeline

## Models & limits

- Read `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL`, `LLM_PROVIDER`, and `LLM_MODEL` from env vars. Do not hardcode model IDs.
- Enforce a 15-second maximum recording duration on both frontend and backend.
- Enforce a 2.5-second upstream API timeout, with graceful fallback to browser `SpeechSynthesis` / text input, so end-to-end latency stays under 3 seconds.

## MOCK_MODE

When `MOCK_MODE=true` or keys are blank, run deterministic rule/mock extraction with **no external network calls**. It handles typed or preset Hinglish, Hindi, and Tamil utterances, including:

- mid-sentence corrections
- duplicate names
- unknown customer
- unknown item price
- noisy low-confidence clips

## Intents

`credit_sale`, `payment_received`, `mixed_entry`, `balance_query`, `summary_query`, `send_reminder`, `undo`, `confirm`, `cancel`, `unknown`

## Edge statuses

| Status | Trigger | Prompt |
| --- | --- | --- |
| `retry` | confidence < 0.65 | "Awaaz saaf nahi aayi, dobara boliye" |
| `disambiguate` | more than one customer matches | "Ramesh Gupta (B-12) ya Ramesh Yadav (doodh)?" |
| `new_customer` | no customer matches | "\<Name\> list mein nahi hai. Naya customer jodein?" |
| `needs_amount` | item has no saved price | "\<Item\> ka rate save nahi hai—kitne rupaye likhne hain?" |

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
