import { useCallback, useEffect, useRef, useState } from "react";

const API_BASE = import.meta.env.VITE_API_BASE || "";
const LANGUAGES = [
  { code: "hi-IN", label: "Hindi / Hinglish" },
  { code: "ta-IN", label: "Tamil" },
  { code: "en-IN", label: "English" },
];

async function request(path, { token, ...options } = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options?.headers,
    },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || "Something went wrong. Please try again.");
  return body;
}

function rupees(paise) {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(paise / 100);
}

export default function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem("bolpe-token") || "");
  const [accountName, setAccountName] = useState("");
  const [configured, setConfigured] = useState(null);
  const [summary, setSummary] = useState(null);
  const [entries, setEntries] = useState([]);
  const [transcript, setTranscript] = useState("");
  const [proposal, setProposal] = useState(null);
  const [language, setLanguage] = useState("hi-IN");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [message, setMessage] = useState("");
  const recognition = useRef(null);

  const refresh = useCallback(async (activeToken = token) => {
    if (!activeToken) return;
    try {
      const [nextSummary, nextEntries] = await Promise.all([
        request("/api/analytics/summary", { token: activeToken }),
        request("/api/ledger", { token: activeToken }),
      ]);
      setSummary(nextSummary);
      setEntries(nextEntries);
    } catch (error) {
      setMessage(error.message);
    }
  }, [token]);

  useEffect(() => {
    request("/api/auth/status")
      .then((result) => setConfigured(result.configured))
      .catch((error) => setMessage(error.message));
  }, []);

  useEffect(() => {
    if (token) refresh(token);
  }, [token, refresh]);

  function saveSession(result) {
    sessionStorage.setItem("bolpe-token", result.access_token);
    setAccountName(result.name);
    setToken(result.access_token);
    setMessage("");
  }

  async function submitAuth(event) {
    event.preventDefault();
    setBusy(true);
    const form = new FormData(event.currentTarget);
    const body = { pin: form.get("pin") };
    if (!configured) body.name = form.get("name");
    try {
      const result = await request(configured ? "/api/auth/login" : "/api/auth/setup", {
        method: "POST",
        body: JSON.stringify(body),
      });
      saveSession(result);
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function interpret(text = transcript) {
    if (!text.trim()) return setMessage("Please type or say a khata entry first.");
    setBusy(true);
    setProposal(null);
    try {
      const result = await request("/api/voice/interpret", {
        method: "POST",
        token,
        body: JSON.stringify({ transcript: text }),
      });
      setProposal(result);
      setTranscript(result.transcript);
      setMessage(result.needs_clarification ? "Please clarify the amount or whether this is money in or out." : "");
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function confirmEntry() {
    if (!proposal || proposal.needs_clarification || !proposal.amount_paise || !proposal.direction) return;
    setBusy(true);
    try {
      await request("/api/ledger", {
        method: "POST",
        token,
        body: JSON.stringify({
          direction: proposal.direction,
          amount_paise: proposal.amount_paise,
          description: proposal.description || "Voice khata entry",
        }),
      });
      setProposal(null);
      setTranscript("");
      setMessage("Entry added to your khata.");
      await refresh();
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function undoEntry(entry) {
    if (!window.confirm("Undo this entry? BolPe will add a reversal; history will stay intact.")) return;
    try {
      await request(`/api/ledger/${entry.id}/undo`, { method: "POST", token });
      setMessage("Reversal added. Your history is preserved.");
      await refresh();
    } catch (error) {
      setMessage(error.message);
    }
  }

  function startListening() {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) {
      setMessage("Voice capture is not available in this browser. You can type the entry instead.");
      return;
    }
    const instance = new Recognition();
    instance.lang = language;
    instance.interimResults = false;
    instance.maxAlternatives = 1;
    instance.onresult = (event) => {
      const text = event.results[0][0].transcript;
      setTranscript(text);
      setListening(false);
      interpret(text);
    };
    instance.onerror = () => {
      setListening(false);
      setMessage("Could not capture speech. Please try again or type the entry.");
    };
    instance.onend = () => setListening(false);
    recognition.current = instance;
    setListening(true);
    instance.start();
  }

  function signOut() {
    sessionStorage.removeItem("bolpe-token");
    setToken("");
    setSummary(null);
    setEntries([]);
    setProposal(null);
  }

  if (configured === null && !token) {
    return <main className="loading">Opening your khata…</main>;
  }

  if (!token) {
    return (
      <main className="auth-page">
        <section className="auth-card">
          <div className="brand-mark">बोल</div>
          <p className="eyebrow">YOUR EVERYDAY KHATA</p>
          <h1>{configured ? "Welcome back" : "Start your khata"}</h1>
          <p className="muted">{configured ? "Enter your PIN to continue." : "A simple, private place for your daily hisaab."}</p>
          <form onSubmit={submitAuth}>
            {!configured && <label>Your name<input name="name" autoComplete="name" required maxLength="80" /></label>}
            <label>4–12 digit PIN<input name="pin" type="password" inputMode="numeric" pattern="[0-9]{4,12}" autoComplete="current-password" required /></label>
            <button className="primary full" disabled={busy}>{busy ? "Please wait…" : configured ? "Open my khata" : "Create my khata"}</button>
          </form>
          {message && <p className="notice" role="status">{message}</p>}
          <p className="privacy-note">Your PIN is never stored in plain text.</p>
        </section>
      </main>
    );
  }

  return (
    <main className="page-shell">
      <header className="topbar">
        <a className="wordmark" href="/" aria-label="BolPe home"><span className="brand-mark small">बोल</span><span>BolPe</span></a>
        <div className="account-actions"><span>Namaste, {accountName || "friend"}</span><button className="text-button" onClick={signOut}>Lock khata</button></div>
      </header>

      <section className="balance-card">
        <div><p className="eyebrow light">YOUR KHATA BALANCE</p><h1>{rupees(summary?.balance_paise || 0)}</h1><p className="balance-subtitle">A little clarity, every day.</p></div>
        <div className="balance-stats">
          <span><i className="dot income" />Aaya <strong>{rupees(summary?.money_in_paise || 0)}</strong></span>
          <span><i className="dot expense" />Gaya <strong>{rupees(summary?.money_out_paise || 0)}</strong></span>
        </div>
      </section>

      <section className="voice-card">
        <div className="section-heading">
          <div><p className="eyebrow">SAY IT, BOLPE GETS IT</p><h2>Add an entry</h2></div>
          <select aria-label="Speech language" value={language} onChange={(event) => setLanguage(event.target.value)}>
            {LANGUAGES.map((item) => <option key={item.code} value={item.code}>{item.label}</option>)}
          </select>
        </div>
        <p className="muted">Try “Ramesh ko 500 rupaye diye” or “250 rupaye mile”.</p>
        <textarea value={transcript} onChange={(event) => { setTranscript(event.target.value); setProposal(null); }} placeholder="Type a khata entry, or use the mic…" rows="3" />
        <div className="voice-actions">
          <button className={`mic-button ${listening ? "listening" : ""}`} onClick={listening ? () => recognition.current?.stop() : startListening} aria-label={listening ? "Stop recording" : "Start voice input"}>
            {listening ? "■ Stop listening" : "🎙 Speak"}
          </button>
          <button className="primary" onClick={() => interpret()} disabled={busy}>{busy ? "Checking…" : "Understand entry"}</button>
        </div>
        {proposal && (
          <div className="proposal" aria-live="polite">
            <div><p className="eyebrow">PLEASE CHECK</p><h3>{proposal.direction === "in" ? "Money in" : proposal.direction === "out" ? "Money out" : "Direction needed"} · {proposal.amount_paise ? rupees(proposal.amount_paise) : "Amount needed"}</h3><p className="muted">{proposal.description}</p></div>
            <p className="confirm-prompt">Confirm karein?</p>
            <button className="primary" onClick={confirmEntry} disabled={busy || proposal.needs_clarification}>Confirm and add</button>
          </div>
        )}
        {message && <p className="notice" role="status">{message}</p>}
      </section>

      <section className="history-section">
        <div className="section-heading"><div><p className="eyebrow">YOUR RECENT HISAB</p><h2>Khata entries</h2></div><span className="entry-count">{summary?.entry_count || 0} entries</span></div>
        {entries.length === 0 ? <div className="empty-state"><span>✦</span><h3>Your khata starts here</h3><p>Add your first entry above. Your history stays on this device.</p></div> : (
          <div className="entry-list">
            {entries.map((entry) => (
              <article className="entry-row" key={entry.id}>
                <span className={`entry-icon ${entry.direction}`}>{entry.direction === "in" ? "↙" : "↗"}</span>
                <div className="entry-description"><strong>{entry.description}</strong><span>{new Date(entry.created_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}{entry.reverses_id ? " · Reversal" : ""}</span></div>
                <strong className={`entry-amount ${entry.direction}`}>{entry.direction === "in" ? "+" : "−"}{rupees(entry.amount_paise)}</strong>
                {!entry.reverses_id && <button className="undo-button" onClick={() => undoEntry(entry)} title="Add a reversal">Undo</button>}
              </article>
            ))}
          </div>
        )}
      </section>
      <footer>BolPe · Built for everyday hisaab</footer>
    </main>
  );
}
