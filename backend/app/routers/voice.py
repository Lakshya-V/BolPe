import base64

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app import config
from app.auth import require_account
from app.schemas import SpeakRequest, TranscriptRequest
from app.voice_pipeline import parse_transaction

router = APIRouter(prefix="/api/voice", tags=["voice"])
_SARVAM_BASE = "https://api.sarvam.ai"
_MAX_AUDIO_BYTES = 10 * 1024 * 1024


@router.get("/capabilities")
def capabilities() -> dict[str, bool]:
    sarvam_enabled = not config.MOCK_MODE and bool(config.SARVAM_API_KEY)
    return {"browser_voice": True, "sarvam_voice": sarvam_enabled}


@router.post("/interpret")
def interpret(
    body: TranscriptRequest,
    _account=Depends(require_account),
) -> dict[str, object]:
    return parse_transaction(body.transcript)


@router.post("/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    language: str = "hi-IN",
    _account=Depends(require_account),
) -> dict[str, str]:
    if config.MOCK_MODE or not config.SARVAM_API_KEY:
        raise HTTPException(
            status_code=503,
            detail="Server transcription is disabled; use browser voice input or type the entry.",
        )
    if language not in {"hi-IN", "ta-IN", "en-IN"}:
        raise HTTPException(status_code=422, detail="Unsupported language")
    audio = await file.read(_MAX_AUDIO_BYTES + 1)
    if len(audio) > _MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio file exceeds 10 MB")
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(
                f"{_SARVAM_BASE}/speech-to-text",
                headers={"api-subscription-key": config.SARVAM_API_KEY},
                data={"model": "saaras:v2", "language_code": language},
                files={"file": (file.filename or "voice.webm", audio, file.content_type or "audio/webm")},
            )
            response.raise_for_status()
            result = response.json()
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail="Sarvam transcription request failed") from error
    transcript = result.get("transcript")
    if not isinstance(transcript, str) or not transcript.strip():
        raise HTTPException(status_code=502, detail="Sarvam returned no transcript")
    return {"transcript": transcript}


@router.post("/speak")
async def speak(body: SpeakRequest, _account=Depends(require_account)) -> dict[str, str]:
    if config.MOCK_MODE or not config.SARVAM_API_KEY:
        raise HTTPException(
            status_code=503,
            detail="Server speech is disabled; use browser speech synthesis.",
        )
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(
                f"{_SARVAM_BASE}/text-to-speech",
                headers={
                    "api-subscription-key": config.SARVAM_API_KEY,
                    "Content-Type": "application/json",
                },
                json={
                    "inputs": [body.text],
                    "target_language_code": body.language,
                    "speaker": "meera",
                    "model": "bulbul:v2",
                    "speech_sample_rate": 22050,
                },
            )
            response.raise_for_status()
            result = response.json()
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail="Sarvam speech request failed") from error
    audios = result.get("audios")
    if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
        raise HTTPException(status_code=502, detail="Sarvam returned no audio")
    try:
        base64.b64decode(audios[0], validate=True)
    except ValueError as error:
        raise HTTPException(status_code=502, detail="Sarvam returned invalid audio data") from error
    return {"audio_base64": audios[0], "content_type": "audio/wav"}
