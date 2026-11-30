import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../api.js";
import { rupees, rupeesToPaise, validMobile } from "../format.js";
import { useUi } from "../i18n/UiLanguage.jsx";
import { MIN_REPLY_CONFIDENCE, classifyHeard, useHandsFree } from "../useHandsFree.js";
import { chime, listenOnce, recognitionSupported, replyRecognitionLanguage, speakText } from "../voice.js";
import { saidCancel, saidNo, saidSkip, spokenPhone, spokenPrompts } from "../voiceForm.js";
import Icon from "./Icon.jsx";
import ReminderSheet from "./ReminderSheet.jsx";
import Sheet from "./Sheet.jsx";
import VoiceStatus from "./VoiceStatus.jsx";

const LOW_CONFIDENCE = 0.8;
const REPLY_WINDOW_MS = 7000;
const OWN_VOICE_LOOP = new Set(["disambiguate", "new_customer"]); // these pop-ups ask and listen themselves
const MAX_RETRIES = 2;
// Must match RATE_CHANGED_DETAIL in backend/app/ledger_service.py
const RATE_CHANGED = "Item rate changed — please preview and confirm again";

/**
 * Unified pop-up state machine for one voice draft:
 * disambiguate / new_customer / needs_amount -> /api/voice/resolve -> ready ("Confirm karein?")
 * -> /api/ledger/commit (idempotency_key). Query answers render as an info sheet.
 */
export default function VoiceFlow({
  flow, live, listenLang: settingsListenLang, notify, onResult, onCommitted, onReminderSent, onClose,
}) {
  const { result, transcript } = flow;
  const listenLang = replyRecognitionLanguage(result.reply_language, settingsListenLang);
  const { t } = useUi();
  const [busy, setBusy] = useState(false);
  const [ear, setEar] = useState("off"); // off | speaking | listening | waiting
  const generation = useRef(0); // bumps whenever pending speech / listening must be ignored
  const speech = useRef(null);
  const capture = useRef(null);
  const settled = useRef(false); // one decision per pop-up: voice and tap can't both act
  const actions = useRef({});

  function stopHandsFree() {
    generation.current += 1;
    speech.current?.cancel();
    speech.current = null;
    capture.current?.abort();
    capture.current = null;
    setEar("off");
  }

  /** Listen once for "haan" / "nahi". The server classifies the reply and writes nothing. */
  async function listenForReply() {
    if (settled.current || !recognitionSupported()) return;
    stopHandsFree();
    const turn = generation.current;
    const stale = () => turn !== generation.current || settled.current;
    try {
      chime("start");
      capture.current = listenOnce({ lang: listenLang, maxMs: REPLY_WINDOW_MS });
      setEar("listening");
      const heard = await capture.current.promise;
      if (stale()) return;
      capture.current = null;
      if (!heard) {
        setEar("waiting");
        return;
      }
      if (heard.confidence < MIN_REPLY_CONFIDENCE) {
        // Too faint to save money on, but never silent: show what was heard and how to answer.
        setEar("waiting");
        notify(`“${heard.transcript}” — ${t("confirm.replyLabel")}`, "warn");
        return;
      }
      const { decision } = await classifyHeard(heard);
      if (stale()) return;
      if (decision === "confirm") actions.current.commit();
      else if (decision === "cancel") actions.current.cancel();
      else {
        setEar("waiting");
        notify(`“${heard.transcript}” — ${t("confirm.replyLabel")}`, "warn"); // in the Display Language
      }
    } catch (error) {
      if (!stale()) {
        setEar("waiting");
        notify(errorText(error), "warn");
      }
    }
  }

  // Read each new state aloud; once "Confirm karein?" has finished, start listening by itself.
  useEffect(() => {
    stopHandsFree();
    settled.current = false;
    if (OWN_VOICE_LOOP.has(result.status)) return stopHandsFree;
    const turn = generation.current;
    const utterance = speakText(result.speech_text || result.prompt, voiceOf(result));
    speech.current = utterance;
    if (result.status === "ready") {
      setEar("speaking");
      utterance.done.then((finished) => {
        if (finished && turn === generation.current) listenForReply();
      });
    }
    return stopHandsFree; // speakText() only cancels if this is still the newest sentence
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result]);

  async function run(task) {
    setBusy(true);
    try {
      await task();
    } catch (error) {
      settled.current = false;
      notify(errorText(error), "error");
    } finally {
      setBusy(false);
    }
  }

  const resolve = (body) =>
    run(async () => {
      const next = await api("/api/voice/resolve", {
        method: "POST",
        body: { idempotency_key: result.idempotency_key, ...body },
      });
      onResult(next);
    });

  const commit = () => {
    if (settled.current) return undefined;
    settled.current = true;
    stopHandsFree();
    return run(async () => {
      let saved;
      try {
        saved = await api("/api/ledger/commit", {
          method: "POST",
          body: { idempotency_key: result.idempotency_key, acknowledge_advance: result.requires_advance_ack },
        });
      } catch (error) {
        if (error.status !== 409 || error.detail !== RATE_CHANGED) throw error;
        // Nothing was saved. Re-preview at the new rate and ask for confirmation again.
        const next = await api("/api/voice/resolve", {
          method: "POST",
          body: { idempotency_key: result.idempotency_key },
        });
        onResult(next);
        notify("Rate badal gaya — nayi rakam dekhkar dobara confirm karein", "warn");
        return;
      }
      onCommitted(saved, result);
    });
  };

  async function cancel() {
    if (settled.current) return;
    settled.current = true;
    stopHandsFree();
    if (result.idempotency_key) {
      api("/api/ledger/cancel", { method: "POST", body: { idempotency_key: result.idempotency_key } }).catch(() => {});
    }
    onClose();
  }

  actions.current = { commit, cancel };

  // A sendable reminder (direct, or after disambiguation) opens the WhatsApp preview.
  if (result.intent === "send_reminder" && result.status === "answer" && result.reminder?.wa_link) {
    return (
      <ReminderSheet customer={result.customer} demo={!live} notify={notify} onClose={onClose}
        onSent={onReminderSent} />
    );
  }

  switch (result.status) {
    case "ready":
      return <ConfirmSheet {...{ result, transcript, busy, commit, cancel, ear }} voiceReply={listenForReply} />;
    case "disambiguate":
      return <DisambiguateSheet {...{ result, listenLang, busy, resolve, cancel, notify, onResult }} />;
    case "new_customer":
      return <NewCustomerSheet {...{ result, listenLang, busy, resolve, cancel, notify }} />;
    case "needs_amount":
      return <NeedsAmountSheet {...{ result, busy, resolve, cancel, notify }} />;
    default:
      return <AnswerSheet result={result} onClose={onClose} />;
  }
}

const voiceOf = (result) => ({ lang: result.reply_language || "hi-IN", gender: result.voice_gender || "female" });

function Transcript({ text }) {
  return text ? <p className="transcript">“{text}”</p> : null;
}

function ConfirmSheet({ result, transcript, busy, commit, cancel, voiceReply, ear }) {
  const { t } = useUi();
  const low = result.confidence < LOW_CONFIDENCE;
  const cash = result.intent === "cash_sale";
  const name = result.customer?.name ?? result.new_customer_name;
  const oldBalance = result.customer?.balance_paise ?? 0;
  return (
    <Sheet title={t("confirm.title")} onClose={cancel}>
      <Transcript text={transcript} />
      {cash ? (
        <div className="who cash-who"><strong>{t("confirm.cashTitle")}</strong></div>
      ) : (
        <div className="who">
          <strong>{name}</strong>
          {result.customer ? <span>{result.customer.label}</span> : <span className="chip amber">{t("confirm.newCustomer")}</span>}
        </div>
      )}
      <ul className="lines">
        {result.lines.map((line) => (
          <li key={line.index} className={low ? "low" : ""}>
            <span className={`tag ${line.entry_type === "credit_sale" ? "tag-out" : "tag-in"}`}>
              {t(line.entry_type === "payment_received" ? "entry.payment"
                : line.entry_type === "cash_sale" ? "entry.cash" : "entry.credit")}
            </span>
            <span className="line-desc">{line.description}</span>
            <b className={low ? "amber-text" : ""}>{rupees(line.amount_paise)}</b>
          </li>
        ))}
      </ul>
      {low && (
        <p className="hint amber-box">
          {t("confirm.lowConfidence", { n: Math.round(result.confidence * 100) })}
        </p>
      )}
      {cash ? (
        <div className="balance-move">
          <div><small>{t("confirm.cashReceived")}</small><b>{rupees(result.totals.cash_sale_paise)}</b></div>
          <div><small>{t("confirm.noLedger")}</small></div>
        </div>
      ) : (
        <div className="balance-move">
          <div><small>{t("confirm.oldBalance")}</small><b>{rupees(oldBalance)}</b></div>
          <span aria-hidden="true">→</span>
          <div>
            <small>{t("confirm.newBalance")}</small>
            <b className={result.projected_balance_paise < 0 ? "crimson-text" : ""}>
              {rupees(result.projected_balance_paise)}
            </b>
          </div>
        </div>
      )}
      {result.advance_warning && <p className="warn-box" role="alert">{result.advance_warning}</p>}
      {ear !== "off" && <p className={`ear ear-${ear}`} aria-live="polite">{t(`ear.${ear}`)}</p>}
      <div className="actions">
        <button type="button" className="btn ghost" onClick={cancel} disabled={busy}>{t("common.cancel")}</button>
        {recognitionSupported() && (
          <button type="button" className="btn outline mic-reply" onClick={voiceReply}
            disabled={busy || ear === "listening"} aria-label={t("confirm.replyLabel")}>
            <Icon name="mic" size={18} />
          </button>
        )}
        <button type="button" className="btn primary" onClick={commit} disabled={busy}>
          {t(busy ? "confirm.saving" : "confirm.yes")}
        </button>
      </div>
    </Sheet>
  );
}

function DisambiguateSheet({ result, listenLang, busy, resolve, cancel, notify, onResult }) {
  const { t } = useUi();
  const hands = useHandsFree({ speech: voiceOf(result), notify });
  const retries = useRef(0);

  function ask(question) {
    hands.ask(question, async (heard, stale) => {
      let reply = { decision: "unclear" };
      if (heard && heard.confidence >= MIN_REPLY_CONFIDENCE) {
        reply = await api("/api/voice/choose", {
          method: "POST", body: { text: heard.transcript, customer_ids: result.options.map((o) => o.id) },
        });
      }
      if (stale()) return;
      const option = result.options.find((o) => o.id === reply.customer_id);
      if (reply.decision === "chosen" && option) pick(option);
      else if (reply.decision === "cancel") cancel();
      else if ((retries.current += 1) <= MAX_RETRIES) {
        ask(`${spokenPrompts(result.reply_language).again} ${result.speech_text || result.prompt}`);
      }
    }, { listenLang });
  }

  useEffect(() => {
    retries.current = 0;
    ask(result.speech_text || result.prompt);
    return hands.stop;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result]);

  function pick(option) {
    hands.stop();
    if (result.idempotency_key) return resolve({ customer_id: option.id });
    // Balance question: answer locally from the option's balance.
    const balance = option.balance_paise;
    const name = option.label.replace(/\s*\(.*\)$/, "");
    const answer = balance > 0 ? `${name} ka ${rupees(balance)} baaki hai.`
      : balance < 0 ? `${name} ka ${rupees(-balance)} advance hai.` : `${name} ka koi baaki nahi hai.`;
    onResult({ ...result, status: "answer", answer, prompt: answer, speech_text: answer });
  }
  return (
    <Sheet title={t("pick.title")} onClose={cancel}>
      <p className="prompt-text">{result.prompt}</p>
      <div className="option-list">
        {result.options.map((option) => (
          <button key={option.id} type="button" className="option" disabled={busy} onClick={() => pick(option)}>
            <span>{option.label}</span>
            <small>{rupees(option.balance_paise)}</small>
          </button>
        ))}
      </div>
      <VoiceStatus ear={hands.ear} />
      {recognitionSupported() && (
        <button type="button" className="btn outline wide voice-again" onClick={hands.listenAgain}
          disabled={busy || hands.ear === "listening"} aria-label={t("form.micLabel")}>
          <Icon name="mic" size={18} />
        </button>
      )}
    </Sheet>
  );
}

function NewCustomerSheet({ result, listenLang, busy, resolve, cancel, notify }) {
  const { t } = useUi();
  const [phone, setPhone] = useState("");
  const hands = useHandsFree({ speech: voiceOf(result), notify });
  const retries = useRef(0);
  const prompts = spokenPrompts(result.reply_language);

  /** "X is new. Add?" -> mobile or Skip. Resolving saves nothing: "Confirm karein?" comes next. */
  function ask(question) {
    hands.ask(question, async (heard, stale) => {
      const said = heard?.transcript ?? "";
      const mobile = spokenPhone(said);
      if (mobile || saidSkip(said)) {
        hands.stop();
        setPhone(mobile ?? "");
        return resolve({ create_customer: true, customer_phone: mobile });
      }
      if (saidCancel(said) || saidNo(said)) return cancel(); // "nahi" answers "add them?"
      const yes = heard && (await classifyHeard(heard)).decision === "confirm";
      if (stale()) return undefined;
      if ((retries.current += 1) <= MAX_RETRIES) ask(yes ? prompts.phone : `${prompts.again} ${prompts.phone}`);
      return undefined;
    }, { listenLang: listenLang === "ta-IN" ? "en-IN" : listenLang });
  }

  useEffect(() => {
    retries.current = 0;
    ask(`${result.speech_text || result.prompt} ${prompts.phone}`);
    return hands.stop;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result]);

  function submit(event) {
    event.preventDefault();
    hands.stop();
    let mobile = null;
    if (phone.trim()) {
      mobile = validMobile(phone);
      if (!mobile) return notify("10 ank ka mobile number daaliye", "warn");
    }
    resolve({ create_customer: true, customer_phone: mobile });
  }
  return (
    <Sheet title={t("confirm.newCustomer")} onClose={cancel}>
      <form onSubmit={submit} className="form">
        <p className="prompt-text">{result.prompt}</p>
        <label className="field">
          <span>{t("new.name")}</span>
          <input value={result.new_customer_name} readOnly />
        </label>
        <label className="field">
          <span>{t("new.mobile")}</span>
          <input inputMode="tel" placeholder={t("new.phonePlaceholder")} value={phone} onFocus={hands.stop}
            onChange={(e) => { hands.stop(); setPhone(e.target.value); }} />
        </label>
        <VoiceStatus ear={hands.ear} />
        <div className="actions">
          <button type="button" className="btn ghost" onClick={cancel}>{t("new.no")}</button>
          {recognitionSupported() && (
            <button type="button" className="btn outline mic-reply" onClick={hands.listenAgain}
              disabled={busy || hands.ear === "listening"} aria-label={t("form.micLabel")}>
              <Icon name="mic" size={18} />
            </button>
          )}
          <button type="submit" className="btn primary" disabled={busy}>{t("new.yes")}</button>
        </div>
      </form>
    </Sheet>
  );
}

function NeedsAmountSheet({ result, busy, resolve, cancel, notify }) {
  const { t } = useUi();
  const [amount, setAmount] = useState("");
  const index = result.missing_amount_lines[0];
  const line = result.lines[index];
  function submit(event) {
    event.preventDefault();
    const paise = rupeesToPaise(amount);
    if (!paise) return notify("Sahi rakam daaliye, jaise 220", "warn");
    resolve({ amounts: { [index]: paise } });
  }
  return (
    <Sheet title={t("amount.title")} onClose={cancel}>
      <form onSubmit={submit} className="form">
        <p className="prompt-text">{result.prompt}</p>
        <label className="field rupee-field">
          <span>{line?.description}</span>
          <div className="rupee-input">
            <b>₹</b>
            <input inputMode="decimal" autoFocus placeholder={t("amount.placeholder")} value={amount} onChange={(e) => setAmount(e.target.value)} />
          </div>
        </label>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={cancel}>{t("common.cancel")}</button>
          <button type="submit" className="btn primary" disabled={busy}>{t("common.next")}</button>
        </div>
      </form>
    </Sheet>
  );
}

function AnswerSheet({ result, onClose }) {
  const { t } = useUi();
  return (
    <Sheet title={t("answer.title")} onClose={onClose}>
      <p className="answer-text">{result.answer || result.prompt}</p>
      <div className="actions">
        <button type="button" className="btn primary" onClick={onClose}>{t("answer.ok")}</button>
      </div>
    </Sheet>
  );
}
