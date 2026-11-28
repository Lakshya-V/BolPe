import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../api.js";
import { rupees, rupeesToPaise, validMobile } from "../format.js";
import { chime, listenOnce, recognitionSupported, speak } from "../voice.js";
import Icon from "./Icon.jsx";
import ReminderSheet from "./ReminderSheet.jsx";
import Sheet from "./Sheet.jsx";

const LOW_CONFIDENCE = 0.8;
const MIN_REPLY_CONFIDENCE = 0.65; // below this a spoken "haan" is not trusted to save money
const REPLY_WINDOW_MS = 7000;
// Must match RATE_CHANGED_DETAIL in backend/app/ledger_service.py
const RATE_CHANGED = "Item rate changed — please preview and confirm again";

/**
 * Unified pop-up state machine for one voice draft:
 * disambiguate / new_customer / needs_amount -> /api/voice/resolve -> ready ("Confirm karein?")
 * -> /api/ledger/commit (idempotency_key). Query answers render as an info sheet.
 */
export default function VoiceFlow({
  flow, live, listenLang, notify, onResult, onCommitted, onReminderSent, onClose,
}) {
  const { result, transcript } = flow;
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
      if (!heard || heard.confidence < MIN_REPLY_CONFIDENCE) {
        setEar("waiting");
        return;
      }
      const { decision } = await api("/api/voice/confirm-reply", { method: "POST", body: { text: heard.transcript } });
      if (stale()) return;
      if (decision === "confirm") actions.current.commit();
      else if (decision === "cancel") actions.current.cancel();
      else {
        setEar("waiting");
        notify(`“${heard.transcript}” — ‘Haan’ ya ‘Cancel’ boliye`, "warn");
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
    const turn = generation.current;
    const utterance = speak(result.speech_text || result.prompt, {
      lang: result.reply_language || "hi-IN", gender: result.voice_gender || "female", live,
    });
    speech.current = utterance;
    if (result.status === "ready") {
      setEar("speaking");
      utterance.done.then((finished) => {
        if (finished && turn === generation.current) listenForReply();
      });
    }
    return stopHandsFree; // speak() only cancels if this is still the newest sentence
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
      return <DisambiguateSheet {...{ result, busy, resolve, cancel, onResult }} />;
    case "new_customer":
      return <NewCustomerSheet {...{ result, busy, resolve, cancel, notify }} />;
    case "needs_amount":
      return <NeedsAmountSheet {...{ result, busy, resolve, cancel, notify }} />;
    default:
      return <AnswerSheet result={result} onClose={onClose} />;
  }
}

function Transcript({ text }) {
  return text ? <p className="transcript">“{text}”</p> : null;
}

const EAR_TEXT = {
  speaking: "🔊 Sunaa rahe hain… uske baad ‘Haan’ ya ‘Cancel’ boliye",
  listening: "🎙 Sun rahe hain — ‘Haan / Likho’ ya ‘Nahi / Cancel’ boliye",
  waiting: "Mic button dabakar dobara boliye, ya neeche tap kijiye",
};

function ConfirmSheet({ result, transcript, busy, commit, cancel, voiceReply, ear }) {
  const low = result.confidence < LOW_CONFIDENCE;
  const cash = result.intent === "cash_sale";
  const name = result.customer?.name ?? result.new_customer_name;
  const oldBalance = result.customer?.balance_paise ?? 0;
  return (
    <Sheet title="Confirm karein?" onClose={cancel}>
      <Transcript text={transcript} />
      {cash ? (
        <div className="who cash-who"><strong>Cash Sale — No Udhaar</strong></div>
      ) : (
        <div className="who">
          <strong>{name}</strong>
          {result.customer ? <span>{result.customer.label}</span> : <span className="chip amber">Naya customer</span>}
        </div>
      )}
      <ul className="lines">
        {result.lines.map((line) => (
          <li key={line.index} className={low ? "low" : ""}>
            <span className={`tag ${line.entry_type === "credit_sale" ? "tag-out" : "tag-in"}`}>
              {line.entry_type === "payment_received" ? "Jama" : line.entry_type === "cash_sale" ? "Cash" : "Udhaar"}
            </span>
            <span className="line-desc">{line.description}</span>
            <b className={low ? "amber-text" : ""}>{rupees(line.amount_paise)}</b>
          </li>
        ))}
      </ul>
      {low && (
        <p className="hint amber-box">
          Awaaz thodi saaf nahi thi ({Math.round(result.confidence * 100)}%) — amber rakam dhyaan se dekhiye.
        </p>
      )}
      {cash ? (
        <div className="balance-move">
          <div><small>Cash mila</small><b>{rupees(result.totals.cash_sale_paise)}</b></div>
          <div><small>Kisi ka khata nahi badlega</small></div>
        </div>
      ) : (
        <div className="balance-move">
          <div><small>Purana balance</small><b>{rupees(oldBalance)}</b></div>
          <span aria-hidden="true">→</span>
          <div>
            <small>Naya balance</small>
            <b className={result.projected_balance_paise < 0 ? "crimson-text" : ""}>
              {rupees(result.projected_balance_paise)}
            </b>
          </div>
        </div>
      )}
      {result.advance_warning && <p className="warn-box" role="alert">{result.advance_warning}</p>}
      {EAR_TEXT[ear] && <p className={`ear ear-${ear}`} aria-live="polite">{EAR_TEXT[ear]}</p>}
      <div className="actions">
        <button type="button" className="btn ghost" onClick={cancel} disabled={busy}>Cancel</button>
        {recognitionSupported() && (
          <button type="button" className="btn outline mic-reply" onClick={voiceReply}
            disabled={busy || ear === "listening"} aria-label="Haan ya nahi boliye">
            <Icon name="mic" size={18} />
          </button>
        )}
        <button type="button" className="btn primary" onClick={commit} disabled={busy}>
          {busy ? "Likh rahe hain…" : "Haan, likho"}
        </button>
      </div>
    </Sheet>
  );
}

function DisambiguateSheet({ result, busy, resolve, cancel, onResult }) {
  function pick(option) {
    if (result.idempotency_key) return resolve({ customer_id: option.id });
    // Balance question: answer locally from the option's balance.
    const balance = option.balance_paise;
    const name = option.label.replace(/\s*\(.*\)$/, "");
    const answer = balance > 0 ? `${name} ka ${rupees(balance)} baaki hai.`
      : balance < 0 ? `${name} ka ${rupees(-balance)} advance hai.` : `${name} ka koi baaki nahi hai.`;
    onResult({ ...result, status: "answer", answer, prompt: answer, speech_text: answer });
  }
  return (
    <Sheet title="Kaun sa customer?" onClose={cancel}>
      <p className="prompt-text">{result.prompt}</p>
      <div className="option-list">
        {result.options.map((option) => (
          <button key={option.id} type="button" className="option" disabled={busy} onClick={() => pick(option)}>
            <span>{option.label}</span>
            <small>{rupees(option.balance_paise)}</small>
          </button>
        ))}
      </div>
    </Sheet>
  );
}

function NewCustomerSheet({ result, busy, resolve, cancel, notify }) {
  const [phone, setPhone] = useState("");
  function submit(event) {
    event.preventDefault();
    let mobile = null;
    if (phone.trim()) {
      mobile = validMobile(phone);
      if (!mobile) return notify("10 ank ka mobile number daaliye", "warn");
    }
    resolve({ create_customer: true, customer_phone: mobile });
  }
  return (
    <Sheet title="Naya customer" onClose={cancel}>
      <form onSubmit={submit} className="form">
        <p className="prompt-text">{result.prompt}</p>
        <label className="field">
          <span>Naam</span>
          <input value={result.new_customer_name} readOnly />
        </label>
        <label className="field">
          <span>Mobile (optional)</span>
          <input inputMode="tel" placeholder="98765 43210" value={phone} onChange={(e) => setPhone(e.target.value)} />
        </label>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={cancel}>Nahi</button>
          <button type="submit" className="btn primary" disabled={busy}>Haan, jodiye</button>
        </div>
      </form>
    </Sheet>
  );
}

function NeedsAmountSheet({ result, busy, resolve, cancel, notify }) {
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
    <Sheet title="Rate save nahi hai" onClose={cancel}>
      <form onSubmit={submit} className="form">
        <p className="prompt-text">{result.prompt}</p>
        <label className="field rupee-field">
          <span>{line?.description}</span>
          <div className="rupee-input">
            <b>₹</b>
            <input inputMode="decimal" autoFocus placeholder="0" value={amount} onChange={(e) => setAmount(e.target.value)} />
          </div>
        </label>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={cancel}>Cancel</button>
          <button type="submit" className="btn primary" disabled={busy}>Aage</button>
        </div>
      </form>
    </Sheet>
  );
}

function AnswerSheet({ result, onClose }) {
  return (
    <Sheet title="Jawab" onClose={onClose}>
      <p className="answer-text">{result.answer || result.prompt}</p>
      <div className="actions">
        <button type="button" className="btn primary" onClick={onClose}>Theek hai</button>
      </div>
    </Sheet>
  );
}
