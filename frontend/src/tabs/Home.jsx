import { useEffect, useRef, useState } from "react";
import { api, errorText, uploadForm } from "../api.js";
import AddCustomerSheet from "../components/AddCustomerSheet.jsx";
import CashSaleSheet from "../components/CashSaleSheet.jsx";
import PresetDrawer from "../components/PresetDrawer.jsx";
import SpeakingWave from "../components/SpeakingWave.jsx";
import Icon from "../components/Icon.jsx";
import UndoBanner from "../components/UndoBanner.jsx";
import VoiceFlow from "../components/VoiceFlow.jsx";
import { exportCsv } from "../exportCsv.js";
import { useUi } from "../i18n/UiLanguage.jsx";
import { rupees, timeAgo } from "../format.js";
import {
  MAX_SECONDS, chime, listenOnce, micBlockedReason, primeReplyAudio, recognitionLanguage, recognitionSupported,
  recordAudio, recordingSupported, speakText, stopSpeaking, unlockAudio,
} from "../voice.js";

const CHIP_IDS = ["cash_sale", "duplicate_name", "payment"];
const HIGHLIGHT_MS = 1300; // slightly longer than the 1.2 s fade
const POPUP_STATUSES = new Set(["ready", "disambiguate", "new_customer", "needs_amount", "answer"]);

export default function Home({
  health, settings, refreshKey, refresh, notify, goTo, withPin, forgetPin, voiceRequest, onVoiceRequestHandled,
  openOffer,
}) {
  const { t, setLang } = useUi();
  const [summary, setSummary] = useState(null);
  const [recent, setRecent] = useState([]);
  const [freshIds, setFreshIds] = useState(() => new Set()); // rows saved or undone just now
  const seenIds = useRef(null); // null until the first load, which is never highlighted
  const [presets, setPresets] = useState([]);
  const [text, setText] = useState("");
  const [phase, setPhase] = useState("idle"); // idle | listening | sending | thinking
  const [autoStop, setAutoStop] = useState(true); // false: this browser can't detect silence, tap to send
  const [micError, setMicError] = useState(""); // stays under the mic until the next try
  const busy = phase === "sending" || phase === "thinking";
  const [secondsLeft, setSecondsLeft] = useState(MAX_SECONDS);
  const [flow, setFlow] = useState(null);
  const [undo, setUndo] = useState(null);
  const [cashOpen, setCashOpen] = useState(false);
  const [adding, setAdding] = useState(null); // {name, voice} from a spoken "add customer"
  const handledRequest = useRef(null);
  const listenLang = recognitionLanguage(settings);
  const capture = useRef(null);
  const inputRef = useRef(null);
  const live = health?.voice_mode === "live";

  useEffect(() => {
    api("/api/analytics/summary").then(setSummary).catch(() => {});
    api("/api/ledger?limit=12").then((rows) => {
      const seen = seenIds.current;
      if (seen) {
        const added = rows.filter((row) => !seen.has(row.id)).map((row) => row.id);
        if (added.length) setFreshIds(new Set(added));
      }
      seenIds.current = new Set(rows.map((row) => row.id));
      setRecent(rows);
    }).catch(() => {});
  }, [refreshKey]);

  useEffect(() => {
    if (freshIds.size === 0) return undefined;
    const timer = setTimeout(() => setFreshIds(new Set()), HIGHLIGHT_MS);
    return () => clearTimeout(timer);
  }, [freshIds]);

  useEffect(() => {
    api("/api/voice/presets").then(setPresets).catch(() => {});
  }, []);

  // 15-second recording countdown; auto-stops capture at zero.
  useEffect(() => {
    if (phase !== "listening") return undefined;
    const started = Date.now();
    setSecondsLeft(MAX_SECONDS);
    const timer = setInterval(() => {
      const left = Math.max(0, MAX_SECONDS - Math.floor((Date.now() - started) / 1000));
      setSecondsLeft(left);
      if (left === 0) capture.current?.stop();
    }, 250);
    return () => clearInterval(timer);
  }, [phase]);

  const voiceOf = (result) => ({ lang: result.reply_language || "hi-IN", gender: result.voice_gender || "female" });
  const say = (result) => speakText(result.speech_text || result.prompt, voiceOf(result));

  async function voiceExport() {
    forgetPin(); // a spoken export must never reuse a recently typed PIN
    try {
      const done = await withPin(t("pinReason.csv"), exportCsv);
      if (done) notify("CSV backup download ho gaya");
    } catch (error) {
      notify(errorText(error), "error");
    }
  }

  function handleResult(result, transcript) {
    // Reload health so the next mic tap uses the browser's own speech recognition.
    if (result.live_limit_reached) refresh();
    if (POPUP_STATUSES.has(result.status)) {
      setFlow({ result, transcript });
      if (result.stock_updates?.length) refresh();
      return;
    }
    if (result.intent === "add_customer") {
      setAdding({ name: result.new_customer_name, voice: voiceOf(result) }); // the form asks aloud itself
      return;
    }
    if (result.intent === "change_ui_language" && result.ui_language) {
      setLang(result.ui_language);
      notify(result.prompt);
      say(result);
      return;
    }
    if (result.intent === "undo" && result.undo_group_id) {
      undoGroup(result.undo_group_id);
      return;
    }
    const blocked = result.intent === "pin_change_blocked";
    notify(result.prompt, result.status === "action" && !blocked ? "info" : "warn");
    say(result);
    if (result.intent === "navigate") goTo(result.navigate_to);
    else if (result.intent === "set_voice") refresh(); // reload the saved voice settings
    else if (result.export_csv) voiceExport();
    else if (result.offer) openOffer(result.offer);
  }

  async function submitText(utterance, confidence = 1) {
    const clean = utterance.trim();
    if (!clean) return;
    setMicError("");
    setPhase("thinking");
    try {
      // speak: the reply's audio comes back with the result, saving a /speak round trip.
      const result = await api("/api/voice/process", { method: "POST", body: { text: clean, confidence, speak: true } });
      primeReplyAudio(result);
      handleResult(result, clean);
      setText("");
    } catch (error) {
      notify(errorText(error), "error");
    } finally {
      setPhase("idle");
    }
  }

  async function toggleMic() {
    if (phase === "listening") {
      capture.current?.stop();
      return;
    }
    if (busy) return;
    unlockAudio(); // first, while still inside the tap: mobile browsers only start audio from a gesture
    setMicError("");
    const canRecord = live ? recordingSupported() : recognitionSupported();
    if (!canRecord) {
      const reason = micBlockedReason() || "Is browser mein mic typing nahi hai — neeche likhiye ya demo chip dabaiye";
      setMicError(reason);
      notify(reason, "warn");
      inputRef.current?.focus();
      return;
    }
    stopSpeaking(); // the mic must not hear the app's own voice
    // Live: open the connection to Sarvam while the shopkeeper is still speaking.
    if (live) api("/api/voice/warm", { method: "POST" }).catch(() => {});
    chime("start");
    setAutoStop(true);
    setPhase("listening");
    try {
      if (live) {
        capture.current = await recordAudio({ maxMs: MAX_SECONDS * 1000 });
        setAutoStop(capture.current.autoStop);
        const { blob, durationMs, filename } = await capture.current.promise;
        chime("end");
        setPhase("sending");
        const form = new FormData();
        form.append("file", blob, filename);
        form.append("duration_ms", String(durationMs));
        form.append("language", listenLang);
        form.append("speak", "true");
        const result = await uploadForm("/api/voice/process-audio", form, { onUploaded: () => setPhase("thinking") });
        primeReplyAudio(result);
        if (result.status === "retry") setMicError(result.prompt); // speech-to-text failed: say so on screen
        handleResult(result, result.transcript);
        setPhase("idle");
      } else {
        capture.current = listenOnce({ lang: listenLang, maxMs: MAX_SECONDS * 1000 });
        const heard = await capture.current.promise;
        chime("end");
        if (!heard) {
          setPhase("idle");
          setMicError("Awaaz saaf nahi aayi, dobara boliye");
          notify("Awaaz saaf nahi aayi, dobara boliye", "warn");
          return;
        }
        await submitText(heard.transcript, heard.confidence);
      }
    } catch (error) {
      chime("end");
      setPhase("idle");
      setMicError(errorText(error));
      notify(errorText(error), "error");
    } finally {
      capture.current = null;
    }
  }

  // The floating mic on other tabs jumps here and starts listening.
  useEffect(() => {
    if (!voiceRequest || handledRequest.current === voiceRequest) return;
    handledRequest.current = voiceRequest;
    onVoiceRequestHandled();
    toggleMic();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [voiceRequest]);

  function onCommitted(saved, result) {
    setFlow(null);
    const durationMs = Date.parse(saved.undo_expires_at) - Date.parse(saved.entries[0].created_at);
    setUndo({
      groupId: saved.group_id,
      label: saved.customer
        ? t("home.newBalance", { name: saved.customer.name, amount: rupees(saved.balance_paise) })
        : t("home.cashSaved", { amount: rupees(saved.entries.reduce((sum, e) => sum + e.amount_paise, 0)) }),
      deadline: Date.now() + durationMs,
      durationMs,
    });
    const hindi = result.reply_language === "hi-IN";
    const advance = Boolean(result.advance_warning);
    const done = hindi ? (advance ? "Advance ke saath likh diya" : "Likh diya") : advance ? "Saved with advance" : "Saved";
    speakText(done, voiceOf(result));
    refresh();
  }

  async function undoGroup(groupId) {
    setUndo((u) => (u ? { ...u, busy: true } : u));
    try {
      const done = await api(`/api/ledger/undo/${groupId}`, { method: "POST" });
      notify(done.customer
        ? `Undo ho gaya · ${done.customer.name} ka balance ${rupees(done.balance_paise)}`
        : "Undo ho gaya · cash sale hata di");
      refresh();
    } catch (error) {
      notify(errorText(error), "error");
    } finally {
      setUndo(null);
    }
  }

  const chips = CHIP_IDS.map((id) => presets.find((p) => p.id === id)).filter(Boolean);
  const production = health?.mock_mode === false; // live mode keeps the test commands out of the way
  const runPreset = (preset) => submitText(preset.text, preset.confidence);
  function editPreset(preset) {
    setText(preset.text);
    inputRef.current?.focus();
    inputRef.current?.scrollIntoView({ block: "center" });
  }

  const chipRow = (
    <div className="chips" role="list" aria-label={t("home.examples")}>
      {chips.map((preset) => (
        <button key={preset.id} type="button" role="listitem" className="chip-btn"
          disabled={phase !== "idle"} onClick={() => runPreset(preset)}>
          {preset.text}
        </button>
      ))}
    </div>
  );
  const drawer = <PresetDrawer presets={presets} disabled={phase !== "idle"} onRun={runPreset} onEdit={editPreset} />;

  return (
    <div className="home">
      <section className="home-top" aria-label={t("home.region")}>
        <header className="shop-head">
          <div>
            <h1>{settings?.shop_name ?? "BolPe Khata"}</h1>
            <p>{settings?.owner_name ? t("home.ownerLedger", { owner: settings.owner_name }) : t("home.ledger")}</p>
          </div>
        </header>
        <div className="status-row">
          {health?.mock_mode && <span className="demo-badge">{t("home.demoBadge")}</span>}
          {health && !health.mock_mode && health.status === "ok" && (
            <span className="demo-badge">
              {t(health.live_limit_reached ? "home.liveCapped" : "home.liveVoice")}
            </span>
          )}
          <span className="voice-pill">
            <SpeakingWave />
            {settings
              ? `${t(`gender.${settings.voice_gender}`)} · ${t(`voiceLang.${settings.preferred_language}`)}`
              : "…"}
          </span>
        </div>

        <div className="summary-card" aria-label={t("home.totalRegion")}>
          <small>{t("home.outstanding")}</small>
          <strong>{summary ? rupees(summary.total_outstanding_paise) : "…"}</strong>
          <div className="summary-meta">
            <span>{t("home.withDues", { n: summary?.customers_with_dues ?? "–" })}</span>
            <span>{t("home.today", {
              credit: rupees(summary?.today.credit_sales_paise ?? 0),
              paid: rupees(summary?.today.payments_paise ?? 0),
            })}</span>
            <span>{t("home.todayCash", { amount: rupees(summary?.today.cash_sales_paise ?? 0) })}</span>
          </div>
        </div>
      </section>

      {undo && <UndoBanner key={undo.groupId} undo={undo} onUndo={undoGroup} onExpire={() => setUndo(null)} />}

      <section className="hero card" aria-label={t("home.heroRegion")}>
        <div className="mic-zone">
          <button type="button" className={`mic-btn ${busy ? "processing" : phase}`} onClick={toggleMic}
            aria-label={t(phase === "listening" ? "home.micStop" : "home.micStart")}>
            <Icon name={phase === "listening" ? "stop" : "mic"} size={46} strokeWidth={2.2} />
            <span className="mic-label">{phase === "listening" ? `${secondsLeft}s` : busy ? "…" : t("home.micLabel")}</span>
          </button>
          <p className={`mic-hint${busy ? " working" : ""}`} role="status" aria-live="polite">
            {phase === "listening" ? t(live && autoStop ? "home.listeningAuto" : "home.listening")
              : phase === "sending" ? t("home.sending")
                : phase === "thinking" ? t("home.thinking")
                  : t("home.micHint", { n: MAX_SECONDS })}
          </p>
          {micError && phase === "idle" && <p className="mic-error" role="alert">{micError}</p>}
          {phase === "listening" && (
            <div className="timer-track" aria-hidden="true">
              <span style={{ transform: `scaleX(${secondsLeft / MAX_SECONDS})` }} />
            </div>
          )}
        </div>

        {!production && chipRow}

        <form className="text-entry" onSubmit={(e) => { e.preventDefault(); submitText(text); }}>
          <input ref={inputRef} value={text} onChange={(e) => setText(e.target.value)} maxLength={500}
            placeholder={t("home.placeholder")} aria-label={t("home.entryLabel")} />
          <button type="submit" className="icon-btn send" disabled={!text.trim() || phase !== "idle"} aria-label={t("home.send")}>
            <Icon name="send" size={20} />
          </button>
        </form>

        <button type="button" className="btn outline wide cash-btn" disabled={phase !== "idle"}
          onClick={() => setCashOpen(true)}>
          {t("home.cashSale")}
        </button>

        {production ? (
          <details className="samples">
            <summary>{t("home.sampleCommands")}</summary>
            {chipRow}
            {drawer}
          </details>
        ) : drawer}
      </section>

      <section className="recent card" aria-label={t("home.recent")}>
        <div className="section-head">
          <h2>{t("home.recent")}</h2>
          {recent.length > 0 && <small>{t("home.recentCount", { n: recent.length })}</small>}
        </div>
        {recent.length === 0 && <p className="muted">{t("home.empty")}</p>}
        <ul className="feed">
          {recent.map((entry) => (
            <li key={entry.id}
              className={[entry.entry_type === "reversal" && "reversed", freshIds.has(entry.id) && "fresh"]
                .filter(Boolean).join(" ")}>
              <div>
                <strong>{entry.customer_name}</strong>
                <span>
                  {entry.entry_type === "reversal" ? t("home.undoPrefix") : ""}
                  {entry.description
                    || t(entry.entry_type === "payment_received" ? "home.paymentFallback" : "home.goodsFallback")}
                  {" · "}{timeAgo(entry.created_at, t)}
                </span>
              </div>
              <b className={entry.amount_paise < 0 || entry.entry_type === "cash_sale" ? "in" : "out"}>
                {entry.amount_paise < 0 ? "−" : "+"}{rupees(Math.abs(entry.amount_paise))}
              </b>
            </li>
          ))}
        </ul>
      </section>

      {cashOpen && (
        <CashSaleSheet notify={notify} onClose={() => setCashOpen(false)}
          onDraft={(result) => { setCashOpen(false); setFlow({ result, transcript: "" }); }} />
      )}

      {adding && (
        <AddCustomerSheet initialName={adding.name} voice={adding.voice} listenLang={listenLang} notify={notify}
          onClose={() => setAdding(null)}
          onSaved={(saved) => { setAdding(null); notify(t("add.saved", { name: saved.name })); refresh(); }} />
      )}

      {flow && (
        <VoiceFlow flow={flow} live={live} listenLang={listenLang} notify={notify}
          onResult={(next) => setFlow((f) => ({ ...f, result: next }))}
          onCommitted={onCommitted}
          onReminderSent={() => { setFlow(null); refresh(); }}
          onClose={() => setFlow(null)} />
      )}
    </div>
  );
}
