import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../api.js";
import { rupees, rupeesToPaise, validMobile } from "../format.js";
import { listenOnce, recognitionSupported, speak } from "../voice.js";
import Icon from "./Icon.jsx";
import Sheet from "./Sheet.jsx";

const LOW_CONFIDENCE = 0.8;

/**
 * Unified pop-up state machine for one voice draft:
 * disambiguate / new_customer / needs_amount -> /api/voice/resolve -> ready ("Confirm karein?")
 * -> /api/ledger/commit (idempotency_key). Query answers render as an info sheet.
 */
export default function VoiceFlow({ flow, live, notify, onResult, onCommitted, onClose }) {
  const { result, transcript } = flow;
  const [busy, setBusy] = useState(false);
  const spoken = useRef(null);

  useEffect(() => {
    if (spoken.current === result) return;
    spoken.current = result;
    speak(result.prompt, { live });
  }, [result, live]);

  async function run(task) {
    setBusy(true);
    try {
      await task();
    } catch (error) {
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

  const commit = () =>
    run(async () => {
      const saved = await api("/api/ledger/commit", {
        method: "POST",
        body: { idempotency_key: result.idempotency_key, acknowledge_advance: result.requires_advance_ack },
      });
      onCommitted(saved, result);
    });

  async function cancel() {
    if (result.idempotency_key) {
      api("/api/ledger/cancel", { method: "POST", body: { idempotency_key: result.idempotency_key } }).catch(() => {});
    }
    onClose();
  }

  const voiceReply = () =>
    run(async () => {
      const heard = await listenOnce({ lang: "hi-IN", maxMs: 5000 }).promise;
      if (!heard) return notify("Kuch sunai nahi diya", "warn");
      const reply = await api("/api/voice/process", {
        method: "POST",
        body: { text: heard.transcript, confidence: heard.confidence },
      });
      if (reply.intent === "confirm") await commit();
      else if (reply.intent === "cancel") await cancel();
      else notify(`“${heard.transcript}” — ‘Haan’ ya ‘Nahi’ boliye`, "warn");
    });

  switch (result.status) {
    case "ready":
      return <ConfirmSheet {...{ result, transcript, busy, commit, cancel, voiceReply }} />;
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

function ConfirmSheet({ result, transcript, busy, commit, cancel, voiceReply }) {
  const low = result.confidence < LOW_CONFIDENCE;
  const name = result.customer?.name ?? result.new_customer_name;
  const oldBalance = result.customer?.balance_paise ?? 0;
  return (
    <Sheet title="Confirm karein?" onClose={cancel}>
      <Transcript text={transcript} />
      <div className="who">
        <strong>{name}</strong>
        {result.customer ? <span>{result.customer.label}</span> : <span className="chip amber">Naya customer</span>}
      </div>
      <ul className="lines">
        {result.lines.map((line) => (
          <li key={line.index} className={low ? "low" : ""}>
            <span className={`tag ${line.entry_type === "payment_received" ? "tag-in" : "tag-out"}`}>
              {line.entry_type === "payment_received" ? "Jama" : "Udhaar"}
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
      {result.advance_warning && <p className="warn-box" role="alert">{result.advance_warning}</p>}
      <div className="actions">
        <button type="button" className="btn ghost" onClick={cancel} disabled={busy}>Nahi</button>
        {recognitionSupported() && (
          <button type="button" className="btn outline" onClick={voiceReply} disabled={busy} aria-label="Haan ya nahi boliye">
            <Icon name="mic" size={18} /> Boliye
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
    onResult({ ...result, status: "answer", answer, prompt: answer });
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
  const reminder = result.reminder;
  return (
    <Sheet title="Jawab" onClose={onClose}>
      <p className="answer-text">{result.answer || result.prompt}</p>
      <div className="actions">
        {reminder?.wa_link && (
          <a className="btn whatsapp" href={reminder.wa_link} target="_blank" rel="noopener noreferrer">
            <Icon name="whatsapp" size={18} /> WhatsApp
          </a>
        )}
        <button type="button" className="btn primary" onClick={onClose}>Theek hai</button>
      </div>
    </Sheet>
  );
}
