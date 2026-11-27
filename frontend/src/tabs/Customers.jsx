import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import Icon from "../components/Icon.jsx";
import Sheet from "../components/Sheet.jsx";
import { daysSince, paiseToInput, quantity, rupees, rupeesToPaise, timeAgo, validMobile } from "../format.js";
import { listenOnce, recognitionSupported } from "../voice.js";

export default function Customers({ refreshKey, refresh, notify }) {
  const [query, setQuery] = useState("");
  const [customers, setCustomers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [doorstep, setDoorstep] = useState(false);
  const [reminderFor, setReminderFor] = useState(null);
  const [phoneFor, setPhoneFor] = useState(null);
  const [historyFor, setHistoryFor] = useState(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      const qs = query.trim() ? `?q=${encodeURIComponent(query.trim())}` : "";
      api(`/api/customers${qs}`)
        .then(setCustomers)
        .catch((e) => notify(errorText(e), "error"))
        .finally(() => setLoading(false));
    }, 220);
    return () => clearTimeout(timer);
  }, [query, refreshKey, notify]);

  const shown = doorstep
    ? customers.filter((c) => c.is_doorstep || !c.phone)
        .sort((a, b) => (a.house || "~").localeCompare(b.house || "~") || a.name.localeCompare(b.name))
    : [...customers].sort((a, b) => b.balance_paise - a.balance_paise);

  return (
    <div className="customers">
      <header className="tab-head">
        <h1>Customers</h1>
        <p className="muted">{customers.length} log khate mein</p>
      </header>

      <label className="search">
        <Icon name="search" size={18} />
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)}
          placeholder="Naam, रमेश, ரமேஷ், B-12…" aria-label="Customer khojiye" />
      </label>

      <label className="toggle">
        <input type="checkbox" checked={doorstep} onChange={(e) => setDoorstep(e.target.checked)} />
        <span className="switch" aria-hidden="true" />
        <span>
          <strong>Doorstep / House-No Collection</strong>
          <small>Ghar jaakar vasooli · bina phone wale customers</small>
        </span>
      </label>

      {loading && <p className="muted">Load ho raha hai…</p>}
      {!loading && shown.length === 0 && <p className="muted">Koi customer nahi mila</p>}

      <ul className="customer-list">
        {shown.map((c) => (
          <li key={c.id} className="customer-card">
            <button type="button" className="customer-main" onClick={() => setHistoryFor(c)}>
              <span className="avatar" aria-hidden="true">{c.name.slice(0, 1)}</span>
              <span className="customer-text">
                <strong>{c.name}</strong>
                <small>
                  {[c.house && `🏠 ${c.house}`, c.tag, c.phone ? `+${c.phone}` : "Phone nahi"].filter(Boolean).join(" · ")}
                </small>
                {c.last_reminded_at && (
                  <span className="chip reminded">
                    {daysSince(c.last_reminded_at) === 0 ? "Reminded today" : `Reminded ${daysSince(c.last_reminded_at)} days ago`}
                  </span>
                )}
              </span>
              <b className={c.balance_paise > 0 ? "out" : c.balance_paise < 0 ? "in" : "muted"}>
                {c.balance_paise < 0 ? `${rupees(-c.balance_paise)} adv` : rupees(c.balance_paise)}
              </b>
            </button>
            <div className="customer-actions">
              {c.phone ? (
                c.balance_paise > 0 && (
                  <button type="button" className="btn small whatsapp" onClick={() => setReminderFor(c)}>
                    <Icon name="whatsapp" size={16} /> Reminder
                  </button>
                )
              ) : (
                <button type="button" className="btn small outline" onClick={() => setPhoneFor(c)}>
                  <Icon name="phone" size={16} /> Phone jodiye
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>

      <ItemRates notify={notify} />

      {reminderFor && (
        <ReminderSheet customer={reminderFor} notify={notify}
          onClose={() => setReminderFor(null)} onSent={() => { setReminderFor(null); refresh(); }} />
      )}
      {phoneFor && (
        <PhoneSheet customer={phoneFor} notify={notify}
          onClose={() => setPhoneFor(null)} onSaved={() => { setPhoneFor(null); refresh(); }} />
      )}
      {historyFor && <HistorySheet customer={historyFor} notify={notify} onClose={() => setHistoryFor(null)} />}
    </div>
  );
}

function ReminderSheet({ customer, notify, onClose, onSent }) {
  const [data, setData] = useState(null);
  useEffect(() => {
    api(`/api/customers/${customer.id}/reminder`).then(setData).catch((e) => {
      notify(errorText(e), "warn");
      onClose();
    });
    // Fetch once per customer; callbacks are stable enough for a one-shot.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [customer.id]);

  async function markSent() {
    try {
      await api(`/api/customers/${customer.id}/reminder/sent`, { method: "POST" });
      notify(`${customer.name}: reminder sent mark kiya`);
      onSent();
    } catch (e) {
      notify(errorText(e), "error");
    }
  }

  return (
    <Sheet title="WhatsApp reminder" onClose={onClose}>
      {!data ? <p className="muted">Bana rahe hain…</p> : (
        <>
          <div className="wa-preview">
            <small>To +{customer.phone}</small>
            <p>{data.message}</p>
          </div>
          <code className="wa-link">{data.wa_link.split("?")[0]}</code>
          <div className="actions">
            <a className="btn whatsapp" href={data.wa_link} target="_blank" rel="noopener noreferrer">
              <Icon name="whatsapp" size={18} /> WhatsApp kholein
            </a>
            <button type="button" className="btn primary" onClick={markSent}>Mark Sent</button>
          </div>
        </>
      )}
    </Sheet>
  );
}

function PhoneSheet({ customer, notify, onClose, onSaved }) {
  const [phone, setPhone] = useState("");
  const [listening, setListening] = useState(false);

  async function listen() {
    setListening(true);
    try {
      const heard = await listenOnce({ lang: "en-IN", maxMs: 8000 }).promise;
      if (heard) setPhone(heard.transcript.replace(/\D/g, ""));
      else notify("Number sunai nahi diya", "warn");
    } catch (e) {
      notify(errorText(e), "error");
    } finally {
      setListening(false);
    }
  }

  async function save(event) {
    event.preventDefault();
    const mobile = validMobile(phone);
    if (!mobile) return notify("10 ank ka mobile number daaliye", "warn");
    try {
      await api(`/api/customers/${customer.id}`, { method: "PATCH", body: { phone: mobile } });
      notify(`${customer.name} ka phone save ho gaya`);
      onSaved();
    } catch (e) {
      notify(errorText(e), "error");
    }
  }

  return (
    <Sheet title={`${customer.name} ka phone`} onClose={onClose}>
      <form className="form" onSubmit={save}>
        <label className="field">
          <span>Mobile number</span>
          <div className="input-row">
            <input inputMode="tel" autoFocus placeholder="98765 43210" value={phone}
              onChange={(e) => setPhone(e.target.value)} />
            {recognitionSupported() && (
              <button type="button" className={`icon-btn mic-mini ${listening ? "on" : ""}`} onClick={listen}
                disabled={listening} aria-label="Number boliye">
                <Icon name="mic" size={20} />
              </button>
            )}
          </div>
        </label>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn primary">Save</button>
        </div>
      </form>
    </Sheet>
  );
}

function HistorySheet({ customer, notify, onClose }) {
  const [detail, setDetail] = useState(null);
  useEffect(() => {
    api(`/api/customers/${customer.id}`).then(setDetail).catch((e) => notify(errorText(e), "error"));
  }, [customer.id, notify]);

  return (
    <Sheet title={customer.name} onClose={onClose} className="tall">
      {!detail ? <p className="muted">Load ho raha hai…</p> : (
        <>
          <div className="history-head">
            <div>
              <small>Balance</small>
              <b className={detail.balance_paise > 0 ? "out" : "in"}>{rupees(detail.balance_paise)}</b>
            </div>
            <div className="aging-mini">
              <span>0–7d <b>{rupees(detail.aging["0_7_days"])}</b></span>
              <span className="amber-text">8–30d <b>{rupees(detail.aging["8_30_days"])}</b></span>
              <span className="crimson-text">30+d <b>{rupees(detail.aging["30_plus_days"])}</b></span>
            </div>
          </div>
          <ul className="feed">
            {detail.entries.map((e) => (
              <li key={e.id} className={e.entry_type === "reversal" ? "reversed" : ""}>
                <div>
                  <strong>
                    {e.entry_type === "credit_sale" ? "Udhaar" : e.entry_type === "payment_received" ? "Jama" : "Undo"}
                  </strong>
                  <span>{e.description || quantity(e.quantity_milli)} · {timeAgo(e.created_at)}</span>
                </div>
                <b className={e.amount_paise < 0 ? "in" : "out"}>
                  {e.amount_paise < 0 ? "−" : "+"}{rupees(Math.abs(e.amount_paise))}
                </b>
              </li>
            ))}
          </ul>
        </>
      )}
    </Sheet>
  );
}

const UNIT_LABEL = { kg: "kg", l: "litre", pc: "pc" };

function ItemRates({ notify }) {
  const [items, setItems] = useState([]);
  const [drafts, setDrafts] = useState({});

  useEffect(() => {
    api("/api/items").then((rows) => {
      setItems(rows);
      setDrafts(Object.fromEntries(rows.map((i) => [i.id, {
        price: paiseToInput(i.unit_price_paise), cost: paiseToInput(i.cost_price_paise),
      }])));
    }).catch(() => {});
  }, []);

  async function save(item) {
    const draft = drafts[item.id];
    const price = draft.price.trim() ? rupeesToPaise(draft.price) : null;
    const cost = draft.cost.trim() ? rupeesToPaise(draft.cost) : null;
    if ((draft.price.trim() && !price) || (draft.cost.trim() && !cost)) {
      return notify("Sahi rate daaliye, jaise 45 ya 45.50", "warn");
    }
    try {
      const updated = await api(`/api/items/${item.id}`, {
        method: "PATCH", body: { unit_price_paise: price, cost_price_paise: cost },
      });
      setItems((list) => list.map((i) => (i.id === item.id ? updated : i)));
      notify(`${item.name} ka rate save ho gaya`);
    } catch (e) {
      notify(errorText(e), "error");
    }
  }

  const setDraft = (id, field, value) => setDrafts((d) => ({ ...d, [id]: { ...d[id], [field]: value } }));

  return (
    <details className="card rates">
      <summary>Item Rates <small>(optional — khaali chhodein to rate poochenge)</small></summary>
      <ul>
        {items.map((item) => (
          <li key={item.id}>
            <strong>{item.name} <small>/ {UNIT_LABEL[item.unit]}</small></strong>
            <label>
              <span>Rate ₹</span>
              <input inputMode="decimal" value={drafts[item.id]?.price ?? ""} placeholder="—"
                onChange={(e) => setDraft(item.id, "price", e.target.value)} />
            </label>
            <label>
              <span>Cost ₹</span>
              <input inputMode="decimal" value={drafts[item.id]?.cost ?? ""} placeholder="—"
                onChange={(e) => setDraft(item.id, "cost", e.target.value)} />
            </label>
            <button type="button" className="btn small outline" onClick={() => save(item)}>Save</button>
          </li>
        ))}
      </ul>
    </details>
  );
}
