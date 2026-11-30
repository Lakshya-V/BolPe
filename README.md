# BolPe — बोलिए, खाता लिखिए

A voice-first khata (shop udhaar ledger) for Indian kirana stores. Speak in Hindi, Hinglish, English or Tamil, check the pop-up, say yes, and it is written. It also records cash sales, tracks stock for the items you choose, and prepares WhatsApp reminders and offers. Built as a mobile PWA (React + Vite) on FastAPI + SQLite, served on one port.

## 1. Run it (one command, zero API keys)

```bash
docker compose up --build
```

Open <http://localhost:8000>.

No `.env` file and no API keys are needed: the app starts with `MOCK_MODE=true`, a built-in deterministic voice parser and a seeded demo shop (*Lakshmi Kirana & General Store*, fictional data). Spoken replies use online Indian neural voices when there is internet; see [Voices](#voices-in-demo-mode) for what that sends.

- Stop with `Ctrl+C`. Data persists in the `bolpe-data` Docker volume.
- Reset the demo data with `docker compose down -v` (**this permanently deletes the ledger**).
- Docker starts in English with a male reply voice (`DEFAULT_VOICE_LANGUAGE=en-IN`, `DEFAULT_VOICE_GENDER=male`, `DEFAULT_UI_LANGUAGE=en` in `docker-compose.yml`). This is applied once, also to existing data; change it in Settings at any time.

## 2. Demo guide

**Demo Shop PIN: `1234`.** It protects PIN change, shop name and UPI ID updates, customer anonymize, CSV export, Fresh Shop Reset and `/api/metrics`. Five wrong tries lock it for 60 seconds.

On the Home tab, type a command into the text box, tap an example chip, open **Quick demo**, or press **बोलिए / Speak**. (In live mode, the chips and Quick demo are tucked behind a **Sample commands** link.)

### Quick demo presets

**Quick demo** has 13 examples grouped by feature. Tap one to run it, or **Edit** to put it in the text box first.

| Group | Example | What happens |
| --- | --- | --- |
| Udhaar | `Ramesh Gupta ka 20 rupaye udhaar likho` | ₹20 udhaar, straight to confirmation |
| Udhaar | `Karthik ko 2 kilo cheeni udhaar do` | 2 kg at the saved rate (₹90 on fresh demo data) |
| Udhaar | `Ramesh Gupta ko 2 kilo cheeni, nahi, 5 kilo kar do` | Mid-sentence correction: 5 kg (₹225), not 2 |
| Udhaar | `Ramesh ko 100 rupaye udhaar` | Gupta (B-12) or Yadav (doodh)? |
| Udhaar | `Suresh ko 2 kilo cheeni udhaar do` | Not a customer yet, so offers to add Suresh |
| Cash & Jama | `Cash mein 3 litre doodh bika` | Cash sale, no customer |
| Cash & Jama | `Ramesh Gupta ne 500 jama kiye` | Payment received |
| Cash & Jama | `Ramesh Gupta ne 5000 jama kiye` | Warns of a ₹3,685 advance (on fresh demo data) |
| Stock | `20 kilo cheeni stock mein add karo` | Adds stock immediately |
| Stock | `Kya khatam hone wala hai?` | Lists low stock |
| Offers & Reminders | `Cheeni par 10% discount offer sabko bhejo` | Prepares item-discount WhatsApp links |
| Offers & Reminders | `Ramesh Gupta ko reminder bhejo` | WhatsApp reminder preview |
| Q&A | `Aaj ka hisaab kya hai?` | Spoken business summary |

### More commands to try

| Say or type | What it shows |
| --- | --- |
| `Ramesh Gupta ko 2 kilo cheeni, nahi, 5 kilo kar do, aur 300 kaat lo` | Mid-sentence correction: 5 kg udhaar (₹225) and ₹300 jama in one entry |
| `Ramesh ko aadha kilo toor dal likh do` | Two Rameshes: choose Gupta (B-12) or Yadav (doodh) |
| `Mahesh ko dedh kilo atta likh do` | Unknown name: add as a new customer |
| `Priya Nair ko 1 litre sunflower oil` | No saved rate: asks for the amount |
| `Anjali Verma ne 500 rupaye diye` | Overpayment: warns about the advance balance |
| `रमेश गुप्ता ने ५०० रुपये जमा किए` | Hindi payment |
| `கார்த்திக் இரண்டு கிலோ சர்க்கரை` | Tamil sale |
| `Ramesh Gupta ka kitna baaki hai` | Balance question |

No khata or cash entry is saved until you confirm. After confirming you have **10 seconds** to **Undo**; undo adds reversal entries and never erases history.

### Hands-free confirmation and forms

When the pop-up finishes reading the entry, it listens by itself. It ends with "Haan ya nahi boliye" / "Say yes or no" / the Tamil equivalent, in the reply language. Say **haan**, **ji**, **yes**, **ok**, **aam** or **likho** to save, or **nahi** or **cancel** to drop it. Anything unclear saves nothing, and the **Haan, likho** and **Cancel** buttons stay on screen. Starting a command still takes a tap on the mic.

The same loop fills forms:

- **Add Customer** (say `Naya customer jodo`, or tap **+ Naya customer** on Customers): it asks for the name, then the mobile number (or say **skip**), then **Save karein?** Only a clear yes, or a tap on Save, saves.
- **Which customer?** Say the surname, tag or house number ("Gupta", "doodh wale", "B-12"), or "pehla" / "doosra".
- **New customer inside an udhaar entry:** say a mobile number or **skip**, then confirm the entry as usual. "Nahi" drops it.

After two unclear answers it stops listening and waits for the mic button or a tap. Typing in a field stops the voice loop. Replies in pop-ups use the browser's speech recognition, so they need a browser that has it.

### Cash sales

| Say or type | What it does |
| --- | --- |
| `Cash mein 2 kilo cheeni biki` | Cash sale of 2 kg sugar, no customer |
| `Sold 3 litre milk cash` | The same, in English |
| `Cash sale 150` | Amount-only cash sale |

Or tap **+ Cash Sale**. Cash sales count in total sales, Margin on Sales and top items, and never change anyone's balance.

### Voice control

| Say or type | What it does |
| --- | --- |
| `Home dikhao`, `Customers kholo`, `Analytics dikhao`, `Settings kholo` | Switch tabs (use the floating mic on other tabs) |
| `Male voice lagao`, `Female voice chuno` | Change the reply voice |
| `Speak in English`, `Switch to Hindi`, `Switch to Tamil` | Change the reply language |
| `Screen Hindi mein karo`, `Display language English karo`, `App Tamil mein dikhao` | Change the language of the text on screen |
| `Naya customer jodo`, `Add new customer` | Open the voice-filled Add Customer form |
| `CSV export karo` | Opens the PIN pop-up, then downloads |

The Shop PIN cannot be changed by voice. Most Tamil-mode replies are currently spoken in English.

**Settings → Voice & Language** has two separate controls: **Display Language** (screen text: Hinglish, English, हिन्दी or தமிழ், saved on the device) and the **Voice Language and Female / Male voice** (what BolPe listens for and speaks). Changing one never changes the other. Names, item names and most server messages are shown as they are.

### Stock (only for items you choose)

The demo tracks sugar (25 kg), milk (4 L, already **Low Stock**) and rice (15 kg). Other items are untracked.

| Say or type | What it does |
| --- | --- |
| `Kya khatam hone wala hai?` | Lists low-stock items |
| `20 kilo cheeni stock mein add karo` | Adds a delivery |
| `Atta ka stock 30 kilo set karo` | Sets the count and starts tracking |
| `Cheeni ka stock tracking band karo` | Stops tracking |

Sales deduct tracked stock and undo restores it. Voice stock changes apply immediately. In **Customers → Item Rates** you can also switch **Track Stock** on or off and use **+ Stock**.

### Offers and festival broadcasts

On **Customers**, pick **Festival Offer**, **Weekend Discount** or **New Stock Arrived**, or say `Diwali 10% discount offer sabko bhejo` or `Naya basmati chawal aaya hai offer banao`. BolPe prepares one WhatsApp link per customer with a phone; you send each one yourself.

**Discount on a particular item:** fill **Item Name** (or tap a shop item) and **Discount / Offer** (`10%`, `₹5 off`, `Buy 2 get 1 free`), with or without a template. A bare number is rejected because it could mean percent or rupees. By voice: `Cheeni par 10% discount offer sabko bhejo` or `Atta par 5 rupaye off offer banao`. Spoken percentages above 90 are left out, so always check the preview.

> **Demo phone numbers** use the series `9190000000NN`. We know of no officially reserved fictitious range for Indian mobiles, so **do not press send** while using demo data.

### More to try

**Customers** (Doorstep filter, WhatsApp reminder), **Analytics** (total sales, credit vs. recovery, Margin on Sales, overdue buckets) and **Settings** (UPI QR, CSV backup).

### Starting your own shop

**Settings → Fresh Shop Reset** (PIN required) **permanently deletes** all customers and ledger data, and clears stock tracking and the UPI ID. Items, rates, shop name and PIN stay. It is meant for wiping demo or test data. Afterwards, set your shop and owner name in **Settings → Dukaan**, change the PIN, and set your UPI ID.

> **About the mic:** in demo mode, **Speak** uses the browser's own speech recognition (try Chrome or Edge). It needs no API key, but the browser may use its vendor's online speech service. If your browser has none, use the text box, chips or Quick demo. Fonts load from Google Fonts and fall back to system fonts offline.

### Voices in demo mode

With `MOCK_MODE=true` (or no Sarvam key), spoken replies use Indian neural voices through the [`edge-tts`](https://pypi.org/project/edge-tts/) package. It is installed by `pip install -r backend/requirements.txt` (and in the Docker image) and needs no API key.

| Language | Female | Male |
| --- | --- | --- |
| English | `en-IN-NeerjaNeural` | `en-IN-PrabhatNeural` |
| Hindi / Hinglish | `hi-IN-SwaraNeural` | `hi-IN-MadhurNeural` |
| Tamil | `ta-IN-PallaviNeural` | `ta-IN-ValluvarNeural` |

> **Privacy:** to make the audio, **the text being spoken is sent to Microsoft's online speech service**. It can include customer names, amounts and balances. Understanding commands and all money maths stay on your server. `edge-tts` uses the service behind Edge's "Read aloud"; it is not an officially supported API and could stop working. Do not use it with real customer data unless that is acceptable to you.
>
> **To turn it off,** set `NEURAL_TTS_ENABLED=false` in `.env` and restart (`docker compose up -d`, or restart `uvicorn`). BolPe then sends nothing to Microsoft's `edge-tts` service and speaks with the browser's voice. This does not make the app fully offline: some browsers' own voices and speech recognition use their vendor's online services, and fonts load from Google Fonts.

Audio usually starts after about 1–2 seconds. If it takes more than 6 seconds, or there is no internet, that sentence uses the browser's voice. After two failures in a row the browser voice is used for 3 seconds without waiting; offline, most prompts therefore still wait up to 6 seconds before the browser voice speaks. In live mode these voices also stand in whenever Sarvam speech fails or takes over 4 seconds.

Repeated sentences ("Likh diya", "Haan ya nahi boliye") are kept in a small in-memory cache (128 clips, cleared on restart, Fresh Shop Reset and customer deletion), so they play without contacting any speech service. For typed and spoken commands the server sends the reply's audio together with the answer, so the app doesn't need a second request before speaking.

## 3. Test the mic on a phone

Mobile browsers allow the microphone (`navigator.mediaDevices.getUserMedia`) and PWA install only over **HTTPS**, so `http://<your-LAN-IP>:8000` will not work. With the app running, open a tunnel ([cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)):

```bash
cloudflared tunnel --url http://localhost:8000
```

Open the printed `https://…trycloudflare.com` URL on your phone.

> **Warning:** anyone with the tunnel URL can open the app and add ledger entries, and with the public demo PIN they can erase the shop. Use demo data only, and stop the tunnel when you are done.

## 4. Local development

Needs Python 3.12 and Node.js 20+.

```bash
python -m venv .venv
```

Activate it:

```powershell
.\.venv\Scripts\Activate.ps1      # Windows PowerShell
```

```bash
source .venv/bin/activate         # macOS / Linux
```

Install, build the UI once, and start the server:

```bash
pip install -r backend/requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build   # writes backend/static/
uvicorn app.main:app --reload --app-dir backend --port 8000
```

Run the tests (**551 tests**; they use a temporary database and block external network calls; build the UI first so the static-file tests are not skipped):

```bash
pytest -q
```

During development, **82 headless browser checks** also passed, with speech, the microphone and audio simulated and live mode faked. That harness is not part of this repository, so `pytest` does not run them.

For live UI reload, keep the backend running and start Vite in a second terminal (it proxies `/api` to port 8000):

```bash
npm --prefix frontend run dev
```

To regenerate the PNG app icons: `python frontend/scripts/make_icons.py`.

## 5. Configuration

Everything is optional. To change a setting, copy `.env.example` to `.env`. Never commit `.env`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `MOCK_MODE` | `true` | Built-in demo voice mode |
| `SARVAM_API_KEY` | blank | Needed for live Sarvam voice (with `MOCK_MODE=false`) |
| `SARVAM_STT_MODEL` | `saaras:v3` | Speech-to-text model |
| `SARVAM_TTS_MODEL` | `bulbul:v3` | Text-to-speech model |
| `LLM_PROVIDER` | `sarvam` | `sarvam` or `openai` |
| `LLM_MODEL` | `sarvam-105b` | LLM model ID |
| `OPENAI_API_KEY` | blank | Used when `LLM_PROVIDER=openai` |
| `NEURAL_TTS_ENABLED` | `true` | Demo-mode `edge-tts` voices. `false` (or any value other than `true`, `1`, `yes`, `on`) uses the browser voice only |
| `LIVE_API_DAILY_LIMIT` | `150` | Maximum Sarvam / OpenAI requests per day (IST) in live mode. `0` = unlimited; blank or invalid values mean 150 |
| `DEFAULT_VOICE_LANGUAGE` | `auto` (`en-IN` in Docker / Render) | Voice Language to start with: `auto`, `en-IN`, `hi-IN` or `ta-IN`. Applied once to the shop, also to existing data; a later choice in Settings is kept |
| `DEFAULT_VOICE_GENDER` | `female` (`male` in Docker / Render) | Reply voice to start with: `female` or `male` (Sarvam `priya` / `shubh`). Applied with `DEFAULT_VOICE_LANGUAGE` |
| `DEFAULT_UI_LANGUAGE` | `hinglish` (`en` in Docker / Render) | Display Language until a user picks one on their device: `hinglish`, `en`, `hi` or `ta` |
| `DATABASE_PATH` | `/app/data/bolpe.db` in Docker, `./data/bolpe.db` locally | SQLite file. In Docker, keep it inside `/app/data` or the data will not persist |

### Live mode (Sarvam)

Set `MOCK_MODE=false` and `SARVAM_API_KEY`, then restart. **Live mode has only been tested against a mock server, not the real Sarvam or OpenAI services.**

- **Fast path, no model call:** the built-in parser acts at once on everything it reads completely: udhaar, payment and cash-sale entries with their amounts or quantities, stock changes, and app commands (navigation, screen language, voice settings, add customer, CSV export, PIN, yes / no and undo). The model could only agree with these, so skipping it saves seconds and API calls.
- **Understanding the rest:** `sarvam-105b`, through `POST /v2/chat/completions` (reasoning off, `max_tokens` 180), chooses what other speech means: business questions, reminders, offers, and anything unclear or incomplete ([`intent_router.py`](backend/app/intent_router.py)).
- **Money stays in Python:** a model rewrite is refused if it adds a number that wasn't said, or picks between customers with the same name. The model cannot change stock, undo or confirm. Every entry still needs your confirmation.
- **Checking it:** each voice response has a `source` field: the model name (`sarvam-105b`) or `deterministic`.
- **Timeouts:** 7 seconds each for speech-to-text and each model call. Sarvam speech gets 4 seconds; if it times out or fails, the `edge-tts` voice answers instead (6 seconds), then the browser voice, so replies are not silent. A money entry waits at most 7 seconds for its answer (14 for other commands, 21 for a business question). The reply's audio rides along with the answer if it is ready within 2.5 more seconds; otherwise the answer appears and the voice follows, up to 10 seconds in the worst case. On failure BolPe uses the built-in parser or template, or asks you to type. Failures are logged with the HTTP status, reason and the provider's error code, never keys or text.
- **Recording** stops by itself after about 1.2 seconds of silence (once at least 0.4 seconds of speech is heard), or at 15 seconds, or when you tap. A longer pause in the middle of a sentence also ends it, so speak the command in one go. In a noisy shop it may not detect the silence. Audio is recorded at the browser's default quality, with echo cancellation and noise suppression; a clip of 1000 bytes or less is treated as empty and not sent. If the browser can't measure loudness, the hint says to tap again to send. The screen shows *Listening… → Sending audio… → Thinking…*, and microphone, upload or speech-to-text errors stay visible under the mic.
- **Phones need HTTPS** (or `localhost`) for the microphone. Opened as `http://<computer's IP>:8000`, browsers turn the mic off and BolPe says so.

> A possible issue to check with a real key: Sarvam documents how to turn model reasoning off for `sarvam-105b` on `/v1` only. If `/v2` ignores the setting, replies may be empty within the 180-token limit, and those commands will show `source: deterministic`.

### Privacy in live mode

| What | Sent to | When |
| --- | --- | --- |
| Main mic **audio**, with everything said in it | Sarvam speech-to-text | Every recording. This includes PINs or phone numbers if you say them |
| **Command text**, typed or transcribed, with any names, amounts or numbers in it | The LLM provider (Sarvam, or OpenAI) | Commands the parser can't fully read: business questions, reminders, offers, unclear speech. Not sent: the fast-path commands above, text in which the parser hears the word "PIN", and empty or low-confidence speech |
| Business figures, which can include an overdue customer's name | The LLM provider | Business questions |
| **Text of spoken replies**: names, amounts, balances | Sarvam text-to-speech; **Microsoft** (`edge-tts`) when Sarvam speech fails or takes over 4 seconds, and after the daily limit. `NEURAL_TTS_ENABLED=false` prevents the Microsoft fallback | Whenever BolPe speaks |
| **Spoken answers in pop-ups**, including a new customer's name and mobile | The browser's speech recognition, which may use its vendor's online service | In both live and demo mode |

Typing instead of speaking avoids sending audio, but the typed command can still go to the LLM. `MOCK_MODE=true` stops all Sarvam and OpenAI calls (the demo voices and browser services above still apply). To keep Sarvam voice but use no language model, set `LLM_PROVIDER=openai` and leave `OPENAI_API_KEY` blank. Tell your customers, and get any consent you need, before using real data.

### Live API daily limit

`LIVE_API_DAILY_LIMIT` guards against unexpected cost. It counts **each request**, not each spoken command: a money entry or app command typically uses two (speech-to-text and speech), other commands three (plus routing), and a business question four. Extra prompts and retries use more, so 150 is roughly 50–75 spoken commands. Requests that fail or time out also count. The count is saved in the database, so restarting does not reset it, and neither does Fresh Shop Reset. It starts again at midnight IST. (Deleting the database, for example with `docker compose down -v`, also deletes the count.)

When the limit is reached, the app keeps working with built-in features:

- **Understanding commands:** the built-in parser, with no LLM routing.
- **Business answers:** the template built from your own figures.
- **Listening:** the browser's speech recognition, or typing. The first mic tap after the limit may ask you to tap again.
- **Speaking:** the `edge-tts` voice, or the browser voice if `NEURAL_TTS_ENABLED=false`.

> **Privacy:** after the limit, spoken text that would have gone to Sarvam goes to **Microsoft** through `edge-tts`. Set `NEURAL_TTS_ENABLED=false` to prevent that.

The server logs one warning on the day the limit is reached, without keys or customer data. This is a limit on requests, not a spending limit, so also set budget controls with your AI provider.

## 6. Security

Money is stored as integer paise, the PIN is bcrypt-hashed and checked on the server, and deleting a customer anonymizes them while keeping ledger history (Fresh Shop Reset, which erases everything, is the exception). This is a single-shop demo without user login, so do not expose it publicly with real data. See [SECURITY.md](SECURITY.md).
