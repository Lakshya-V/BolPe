import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import AddCustomerSheet from "../components/AddCustomerSheet.jsx";
import Icon from "../components/Icon.jsx";
import ItemRates from "../components/ItemRates.jsx";
import OfferCard from "../components/OfferCard.jsx";
import ReminderSheet from "../components/ReminderSheet.jsx";
import Sheet from "../components/Sheet.jsx";
import { useUi } from "../i18n/UiLanguage.jsx";
import { daysSince, quantity, rupees, timeAgo, validMobile } from "../format.js";
import { listenOnce, recognitionLanguage, recognitionSupported, stopSpeaking } from "../voice.js";
import { voiceReplyLanguage } from "../voiceForm.js";

export default function Customers({
  health, settings, refreshKey, refresh, notify, offerRequest, onOfferHandled,
}) {
  const { t } = useUi();
  const [query, setQuery] = useState("");
  const [customers, setCustomers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [doorstep, setDoorstep] = useState(false);
  const [adding, setAdding] = useState(false);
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
        <h1>{t("nav.customers")}</h1>
        <p className="muted">{t("customers.count", { n: customers.length })}</p>
      </header>

      <button type="button" className="btn outline wide add-customer-btn"
        onClick={() => { stopSpeaking(); setAdding(true); }}>
        {t("add.button")}
      </button>

      <section className="card filter-card" aria-label={t("customers.filterRegion")}>
        <label className="search">
          <Icon name="search" size={18} />
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)}
            placeholder={t("customers.search")} aria-label={t("customers.searchLabel")} />
        </label>

        <label className="toggle">
          <input type="checkbox" checked={doorstep} onChange={(e) => setDoorstep(e.target.checked)} />
          <span className="switch" aria-hidden="true" />
          <span>
            <strong>{t("customers.doorstep")}</strong>
            <small>{t("customers.doorstepHint")}</small>
          </span>
        </label>
      </section>

      <OfferCard language={settings?.preferred_language === "en-IN" ? "en-IN" : "hi-IN"} notify={notify}
        request={offerRequest} onRequestHandled={onOfferHandled} refreshKey={refreshKey} />

      <section className="customer-section" aria-label={t("customers.list")}>
        <div className="section-head">
          <h2>{t("customers.list")}</h2>
          {!loading && <small>{shown.length} · {t(doorstep ? "customers.byHouse" : "customers.byDue")}</small>}
        </div>
        {loading && <p className="muted">{t("common.loading")}</p>}
        {!loading && shown.length === 0 && <p className="muted">{t("customers.none")}</p>}

        <ul className="customer-list">
        {shown.map((c) => (
          <li key={c.id} className="customer-card">
            <button type="button" className="customer-main" onClick={() => setHistoryFor(c)}>
              <span className="avatar" aria-hidden="true">{c.name.slice(0, 1)}</span>
              <span className="customer-text">
                <strong>{c.name}</strong>
                <small>
                  {[c.house && `🏠 ${c.house}`, c.tag, c.phone ? `+${c.phone}` : t("customers.noPhone")].filter(Boolean).join(" · ")}
                </small>
                {c.last_reminded_at && (
                  <span className="chip reminded">
                    {daysSince(c.last_reminded_at) === 0
                      ? t("customers.remindedToday")
                      : t("customers.remindedDays", { n: daysSince(c.last_reminded_at) })}
                  </span>
                )}
              </span>
              <b className={c.balance_paise > 0 ? "out" : c.balance_paise < 0 ? "in" : "muted"}>
                {c.balance_paise < 0 ? t("customers.advance", { amount: rupees(-c.balance_paise) }) : rupees(c.balance_paise)}
              </b>
            </button>
            <div className="customer-actions">
              {c.phone ? (
                c.balance_paise > 0 && (
                  <button type="button" className="btn small whatsapp" onClick={() => setReminderFor(c)}>
                    <Icon name="whatsapp" size={16} /> {t("customers.reminder")}
                  </button>
                )
              ) : (
                <button type="button" className="btn small outline" onClick={() => setPhoneFor(c)}>
                  <Icon name="phone" size={16} /> {t("customers.addPhone")}
                </button>
              )}
            </div>
          </li>
        ))}
        </ul>
      </section>

      <ItemRates notify={notify} refreshKey={refreshKey} />

      {adding && (
        <AddCustomerSheet notify={notify} listenLang={recognitionLanguage(settings)}
          voice={{ lang: voiceReplyLanguage(settings), gender: settings?.voice_gender ?? "female" }}
          onClose={() => setAdding(false)}
          onSaved={(saved) => { setAdding(false); notify(t("add.saved", { name: saved.name })); refresh(); }} />
      )}
      {reminderFor && (
        <ReminderSheet customer={reminderFor} notify={notify} demo={Boolean(health?.mock_mode)}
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

function PhoneSheet({ customer, notify, onClose, onSaved }) {
  const { t } = useUi();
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
    <Sheet title={t("phone.title", { name: customer.name })} onClose={onClose}>
      <form className="form" onSubmit={save}>
        <label className="field">
          <span>{t("phone.label")}</span>
          <div className="input-row">
            <input inputMode="tel" autoFocus placeholder={t("new.phonePlaceholder")} value={phone}
              onChange={(e) => setPhone(e.target.value)} />
            {recognitionSupported() && (
              <button type="button" className={`icon-btn mic-mini ${listening ? "on" : ""}`} onClick={listen}
                disabled={listening} aria-label={t("phone.speak")}>
                <Icon name="mic" size={20} />
              </button>
            )}
          </div>
        </label>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={onClose}>{t("common.cancel")}</button>
          <button type="submit" className="btn primary">{t("common.save")}</button>
        </div>
      </form>
    </Sheet>
  );
}

function HistorySheet({ customer, notify, onClose }) {
  const { t } = useUi();
  const [detail, setDetail] = useState(null);
  useEffect(() => {
    api(`/api/customers/${customer.id}`).then(setDetail).catch((e) => notify(errorText(e), "error"));
  }, [customer.id, notify]);

  return (
    <Sheet title={customer.name} onClose={onClose} className="tall">
      {!detail ? <p className="muted">{t("common.loading")}</p> : (
        <>
          <div className="history-head">
            <div>
              <small>{t("history.balance")}</small>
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
                    {t(e.entry_type === "credit_sale" ? "entry.credit"
                      : e.entry_type === "payment_received" ? "entry.payment" : "entry.undo")}
                  </strong>
                  <span>{e.description || quantity(e.quantity_milli)} · {timeAgo(e.created_at, t)}</span>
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

