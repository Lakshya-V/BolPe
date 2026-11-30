import time

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app import config, database, ledger_service, limits, metrics, reply_audio, voice_pipeline
from app.auth import current_shop_id
from app.money import normalize_phone
from app.schemas import ChooseRequest, ProcessRequest, ReplyRequest, ResolveRequest, SpeakRequest

router = APIRouter(prefix="/api/voice", tags=["voice"])
_LANGUAGES = {"hi-IN", "ta-IN", "en-IN"}


def _will_speak(result: dict) -> str | None:
    """The sentence the app will read aloud for this result, or None when it says something else
    (its own add-customer questions, the new-customer phone question, the undo banner)."""
    if result.get("status") == "new_customer" or result.get("intent") == "add_customer":
        return None
    if result.get("intent") == "undo" and result.get("undo_group_id"):
        return None
    text = (result.get("speech_text") or result.get("prompt") or "")[:500].strip()
    return text or None


def _with_audio(result: dict, speak: bool) -> dict:
    """Opt-in (`speak`): attach the reply's audio so the app can skip its /speak round trip.
    Waits at most INLINE_TTS_WAIT_SECONDS; if the audio isn't ready, the fields are null and the
    app asks /speak, which picks up the same in-progress synthesis instead of starting another."""
    if not speak:
        return result
    text = _will_speak(result)
    audio = reply_audio.get(text, result.get("reply_language") or "hi-IN", result.get("voice_gender") or "female",
                            wait=limits.INLINE_TTS_WAIT_SECONDS) if text else None
    result["audio_base64"], result["audio_mime"] = audio if audio else (None, None)
    return result


def _record(result: dict, started: float) -> dict:
    metrics.incr("voice_requests")
    metrics.incr(f"voice_status_{result['status']}")
    metrics.incr(f"voice_intent_{result['intent']}")
    metrics.observe_latency((time.perf_counter() - started) * 1000)
    return result


@router.get("/capabilities")
def capabilities() -> dict:
    live = voice_pipeline.live_voice_active()
    return {
        "voice_mode": "live" if live else "demo",
        "demo_badge": None if live else limits.DEMO_BADGE,
        "max_recording_seconds": limits.MAX_RECORDING_SECONDS,
        "upstream_timeout_seconds": limits.UPSTREAM_TIMEOUT_SECONDS,
        "languages": sorted(_LANGUAGES),
        "stt_model": config.SARVAM_STT_MODEL if live else None,
        "tts_model": config.SARVAM_TTS_MODEL if live else None,
    }


@router.get("/presets")
def presets() -> list[dict]:
    return voice_pipeline.DEMO_PRESETS


@router.post("/parse")
@router.post("/process")
def process(body: ProcessRequest, shop_id: int = Depends(current_shop_id)) -> dict:
    started = time.perf_counter()
    with database.connect() as conn:
        result = ledger_service.handle_utterance(conn, shop_id, body.text, body.confidence)
    return _record(_with_audio(result, body.speak), started)


@router.post("/process-audio")
def process_audio(
    file: UploadFile = File(...),
    duration_ms: int | None = Form(default=None, ge=0),
    language: str = Form(default="hi-IN"),
    speak: bool = Form(default=False),
    shop_id: int = Depends(current_shop_id),
) -> dict:
    started = time.perf_counter()
    if language not in _LANGUAGES:
        raise HTTPException(status_code=422, detail="Unsupported language")
    audio = file.file.read(limits.MAX_AUDIO_BYTES + 1)
    if len(audio) > limits.MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio too large")
    seconds = voice_pipeline.audio_duration_seconds(audio, duration_ms)
    if seconds is None:
        raise HTTPException(status_code=422, detail="duration_ms is required for non-WAV audio")
    if seconds > limits.MAX_RECORDING_SECONDS + 0.5:
        raise HTTPException(status_code=413, detail=f"Recording {limits.MAX_RECORDING_SECONDS} second se lambi hai")

    with database.connect() as conn:
        auto = ledger_service.voice_preferences(conn, shop_id)["preferred_language"] == "auto"
    # Auto Voice Language: let Sarvam detect the language, so English speech is written in English.
    stt_language = "unknown" if auto else language
    stt = voice_pipeline.transcribe(audio, file.filename or "voice.webm", file.content_type or "audio/webm",
                                    stt_language)
    if stt is None or not stt[0]:
        live = voice_pipeline.live_voice_enabled()
        result = ledger_service._empty_response("unknown", 0.0)
        result.update(
            status="retry",
            fallback="text",
            prompt=(voice_pipeline.RETRY_PROMPT + " ya text likhiye") if live
            else "Demo Voice Mode: text ya preset chip use karein",
        )
        if live and not voice_pipeline.live_voice_active():
            result.update(live_limit_reached=True,
                          prompt="Aaj ki live voice limit poori ho gayi. Mic dobara dabaiye ya likhiye.")
        elif live and stt is None:
            # Sarvam refused or failed (e.g. HTTP 402 no credits): asking to speak again won't help.
            result.update(stt_error=True, prompt=voice_pipeline.STT_ERROR_PROMPT)
        with database.connect() as conn:
            result = ledger_service.with_voice_fields(conn, shop_id, result, language)
        return _record(_with_audio(result, speak), started)

    transcript, confidence, heard_language = stt
    with database.connect() as conn:
        result = ledger_service.handle_utterance(conn, shop_id, transcript, confidence, heard_language)
    result["transcript"] = transcript
    return _record(_with_audio(result, speak), started)


@router.post("/resolve")
def resolve(body: ResolveRequest, shop_id: int = Depends(current_shop_id)) -> dict:
    phone = None
    if body.customer_phone:
        try:
            phone = normalize_phone(body.customer_phone)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
    with database.connect() as conn:
        return ledger_service.apply_resolution(
            conn, shop_id, body.idempotency_key, customer_id=body.customer_id,
            create_customer=body.create_customer, customer_phone=phone, amounts=body.amounts,
        )


@router.post("/warm")
def warm() -> dict:
    """The mic was tapped: open the connection to Sarvam while the shopkeeper speaks. No data sent."""
    voice_pipeline.warm_up()
    return {"ok": True}


@router.post("/confirm-reply")
def confirm_reply(body: ReplyRequest) -> dict:
    """Hands-free answer to the confirmation pop-up. Classifies only; writes nothing."""
    return {"decision": voice_pipeline.confirm_reply(body.text)}


@router.post("/choose")
def choose(body: ChooseRequest, shop_id: int = Depends(current_shop_id)) -> dict:
    """Hands-free answer to "which customer?". Classifies only; writes nothing."""
    with database.connect() as conn:
        found = [ledger_service.get_customer(conn, shop_id, i) for i in body.customer_ids]
    return voice_pipeline.choose_customer(body.text, [c for c in found if c])


@router.post("/speak")
def speak(body: SpeakRequest, shop_id: int = Depends(current_shop_id)) -> dict:
    gender = body.voice_gender
    if gender is None:
        with database.connect() as conn:
            gender = ledger_service.voice_preferences(conn, shop_id)["voice_gender"]
    # Sarvam when live; on its error or timeout, in demo mode or after the daily cap, the no-key
    # neural voice (unless NEURAL_TTS_ENABLED=false). Repeated sentences come from the cache.
    audio = reply_audio.get(body.text, body.language, gender)
    if audio is None:
        return {"fallback": "browser", "audio_base64": None, "content_type": None}
    return {"fallback": None, "audio_base64": audio[0], "content_type": audio[1]}
