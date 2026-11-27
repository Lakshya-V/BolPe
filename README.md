# BolPe — बोलिए, खाता लिखिए

A voice-first khata (shop udhaar ledger) for Indian kirana stores. Speak in Hindi, Hinglish or Tamil, check the pop-up, say yes, and it is written. Built as a mobile PWA (React + Vite) on FastAPI + SQLite, served on one port.

## 1. Run it (one command, zero API keys)

```bash
docker compose up --build
```

Open <http://localhost:8000>.

No `.env` file and no API keys are needed: the app starts with `MOCK_MODE=true`, a built-in deterministic voice parser and a seeded demo shop (*Lakshmi Kirana & General Store*, fictional data).

- Stop with `Ctrl+C`. Data persists in the `bolpe-data` Docker volume.
- Reset the demo data with `docker compose down -v` (**this permanently deletes the ledger**).

## 2. Demo guide

**Demo Shop PIN: `1234`.** It protects PIN change, UPI ID update, customer anonymize, CSV export and `/api/metrics`. Five wrong tries lock it for 60 seconds.

On the Home tab, type a command into the text box, tap an example chip, pick from **Quick demo**, or press **बोलिए / Speak**.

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

Nothing is saved until you confirm. After confirming you have **10 seconds** to **Undo**; undo adds reversal entries and never erases history. The **Noisy clip** quick demo shows the "please repeat" path.

Then try **Customers** (Doorstep filter, WhatsApp reminder, item rates), **Analytics** (credit vs. recovery, Margin on Sales, overdue buckets) and **Settings** (UPI QR, CSV backup).

> **About the mic:** in demo mode, **Speak** uses the browser's own speech recognition (try Chrome or Edge). It needs no API key, but the browser may use its vendor's online speech service. If your browser has none, use the text box, chips or Quick demo. Fonts load from Google Fonts and fall back to system fonts offline.

## 3. Test the mic on a phone

Mobile browsers allow the microphone (`navigator.mediaDevices.getUserMedia`) and PWA install only over **HTTPS**, so `http://<your-LAN-IP>:8000` will not work. With the app running, open a tunnel ([cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)):

```bash
cloudflared tunnel --url http://localhost:8000
```

Open the printed `https://…trycloudflare.com` URL on your phone.

> **Warning:** anyone with the tunnel URL can open the app and add ledger entries, and the demo PIN is public. Use demo data only, and stop the tunnel when you are done.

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

Run the tests (they use a temporary database and block external network calls; build the UI first so the static-file tests are not skipped):

```bash
pytest -q
```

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
| `SARVAM_STT_MODEL` | `saarika:v2.5` | Speech-to-text model |
| `SARVAM_TTS_MODEL` | `bulbul:v3` | Text-to-speech model |
| `LLM_PROVIDER` | `sarvam` | `sarvam` or `openai` |
| `LLM_MODEL` | `sarvam-105b` | LLM model ID |
| `OPENAI_API_KEY` | blank | Used when `LLM_PROVIDER=openai` |
| `DATABASE_PATH` | `/app/data/bolpe.db` in Docker, `./data/bolpe.db` locally | SQLite file. In Docker, keep it inside `/app/data` or the data will not persist |

Live mode caps each upstream call at 2.5 seconds and falls back to browser speech or text input on failure.

## 6. Security

Money is stored as integer paise, the PIN is bcrypt-hashed and checked on the server, and deleting a customer anonymizes them while keeping ledger history. This is a single-shop demo without user login, so do not expose it publicly with real data. See [SECURITY.md](SECURITY.md).
