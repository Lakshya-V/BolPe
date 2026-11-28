import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../api.js";
import DemoNotice from "./DemoNotice.jsx";
import Icon from "./Icon.jsx";

const TEMPLATES = [
  { id: "festival", label: "Festival Offer" },
  { id: "weekend", label: "Weekend Discount" },
  { id: "new_stock", label: "New Stock Arrived" },
];
const EMPTY = { occasion: "", discount: "", item: "" };

/** WhatsApp broadcast: builds one link per customer; the shopkeeper sends each by hand. */
export default function OfferCard({ language, notify, request, onRequestHandled }) {
  const [template, setTemplate] = useState(null);
  const [fields, setFields] = useState(EMPTY);
  const [offerLanguage, setOfferLanguage] = useState(null);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [opened, setOpened] = useState(() => new Set());
  const card = useRef(null);
  const handled = useRef(null);
  const latest = useRef(0);

  const clearResult = () => {
    latest.current += 1; // a slower, older response must not overwrite newer choices
    setResult(null);
    setOpened(new Set());
  };

  async function build(kind, values, lang) {
    const body = { template: kind, language: lang };
    if (values.discount !== "") {
      const percent = Number(values.discount);
      if (!Number.isInteger(percent) || percent < 1 || percent > 90) {
        return notify("Discount 1 se 90 ke beech daaliye", "warn");
      }
      body.discount_percent = percent;
    }
    if (kind === "festival" && values.occasion.trim()) body.occasion = values.occasion.trim();
    if (kind === "new_stock" && values.item.trim()) body.item_name = values.item.trim();
    clearResult();
    const mine = latest.current;
    setBusy(true);
    try {
      const built = await api("/api/customers/offer-links", { method: "POST", body });
      if (mine === latest.current) setResult(built);
    } catch (error) {
      notify(errorText(error), "error");
    } finally {
      setBusy(false);
    }
    return undefined;
  }

  // A spoken offer arrives already filled in.
  useEffect(() => {
    if (!request || handled.current === request.id) return;
    handled.current = request.id;
    const values = {
      occasion: request.occasion ?? "",
      discount: request.discount_percent ? String(request.discount_percent) : "",
      item: request.item_name ?? "",
    };
    setTemplate(request.template);
    setFields(values);
    setOfferLanguage(request.language);
    build(request.template, values, request.language);
    card.current?.scrollIntoView({ block: "start" });
    onRequestHandled();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request]);

  const lang = offerLanguage ?? language;
  const update = (field) => (event) => {
    setFields((f) => ({ ...f, [field]: event.target.value }));
    clearResult();
  };

  return (
    <section ref={card} className="card offer-card">
      <h2>Offers &amp; Festival Broadcast</h2>
      <div className="offer-templates">
        {TEMPLATES.map((t) => (
          <button key={t.id} type="button" aria-pressed={template === t.id} className={template === t.id ? "on" : ""}
            onClick={() => { setTemplate(t.id); setOfferLanguage(null); clearResult(); }}>
            {t.label}
          </button>
        ))}
      </div>

      {template && (
        <form className="offer-form" onSubmit={(e) => { e.preventDefault(); build(template, fields, lang); }}>
          {template === "festival" && (
            <input value={fields.occasion} maxLength={40} onChange={update("occasion")}
              placeholder="Tyohaar (jaise Diwali)" aria-label="Tyohaar" />
          )}
          {template === "new_stock" && (
            <input value={fields.item} maxLength={40} onChange={update("item")}
              placeholder="Naya saman (jaise Basmati Chawal)" aria-label="Naya saman" />
          )}
          <div className="input-row">
            <input value={fields.discount} inputMode="numeric" maxLength={2} onChange={update("discount")}
              placeholder="Discount % (optional)" aria-label="Discount percent" />
            <button type="submit" className="btn primary" disabled={busy}>
              {busy ? "…" : "Links banayein"}
            </button>
          </div>
        </form>
      )}

      {result && (
        <>
          <DemoNotice demo={result.mock_mode} phones={result.recipients.map((r) => r.phone)} />
          {result.recipients.length === 0 ? (
            <p className="muted small">Phone number wale customers abhi nahi hain.</p>
          ) : (
            <>
              <p className="offer-preview">{result.recipients[0].message}</p>
              <p className="muted small">
                {result.recipients.length} customers
                {result.skipped_no_phone ? ` · ${result.skipped_no_phone} bina phone` : ""} · har ek ko alag Send karein
              </p>
              <ul className="offer-list">
                {result.recipients.map((r) => (
                  <li key={r.customer_id}>
                    <span>
                      <strong>{r.name}</strong>
                      <small>+{r.phone}{opened.has(r.customer_id) ? " · WhatsApp khola" : ""}</small>
                    </span>
                    <a className="btn small whatsapp" href={r.wa_link} target="_blank" rel="noopener noreferrer"
                      onClick={() => setOpened((set) => new Set(set).add(r.customer_id))}>
                      <Icon name="whatsapp" size={15} /> Send on WhatsApp
                    </a>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </section>
  );
}
