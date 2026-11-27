# BolPe

BolPe is a voice-first khata (shop credit ledger) for mobile, built as a PWA with React + Vite, FastAPI, and SQLite.

> **Status:** in active development.

## Quick start (Docker)

```bash
docker compose up --build
```

Then open <http://localhost:8000>.

The default `MOCK_MODE=true` requires **zero API keys**: the voice demo runs without external AI services.

## Configuration

No configuration is needed for the demo. To change settings for local development, copy `.env.example` to `.env`. Never commit `.env`.

| Variable | Purpose |
| --- | --- |
| `MOCK_MODE` | `true` uses the built-in demo voice mode |
| `SARVAM_API_KEY` | Sarvam API key (leave blank for demo mode) |
| `SARVAM_STT_MODEL` | Speech-to-text model ID |
| `SARVAM_TTS_MODEL` | Text-to-speech model ID |
| `LLM_PROVIDER` | LLM provider |
| `LLM_MODEL` | LLM model ID |
| `OPENAI_API_KEY` | OpenAI API key (optional) |
| `DATABASE_PATH` | SQLite database file path |

## Local development

Create a virtual environment:

```bash
python -m venv .venv
```

Activate it:

```powershell
# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
```

```bash
# macOS / Linux
source .venv/bin/activate
```

Install dependencies and start the backend:

```bash
pip install -r backend/requirements.txt
uvicorn app.main:app --reload --app-dir backend --port 8000
```

Run the tests:

```bash
pytest -q
```

To run the frontend dev server, use a second terminal:

```bash
npm --prefix frontend install
npm --prefix frontend run dev
```

## Testing the mic on a phone

Mobile browsers require **HTTPS** for microphone access (`navigator.mediaDevices.getUserMedia`) and for PWA install. A plain `http://<your-LAN-IP>:8000` address will not work for either.

To test on a phone, start the app, then expose port 8000 through an HTTPS tunnel using one of:

```bash
cloudflared tunnel --url http://localhost:8000
```

```bash
ngrok http 8000
```

Open the `https://` URL the tunnel prints on your phone.

> **Note:** a tunnel URL is publicly reachable. Use it only with demo data, and stop the tunnel when you finish testing.

## Security

See [SECURITY.md](SECURITY.md).
