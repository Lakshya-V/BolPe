import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../api.js";
import DemoNotice from "./DemoNotice.jsx";
import Icon from "./Icon.jsx";

const TEMPLATES = [
  { id: "festival", label: "Festival Offer" },
  { id: "weekend", label: "Weekend Discount" },
  { id: "new_stock", label: "New Stock Arrived" },
];
const BARE_NUMBER = /^\d+(\.\d+)?$/;
const EMPTY = { occasion: "", discount: "", item: "" };

/** WhatsApp broadcast: builds one link per customer; the shopkeeper sends each by hand. */
export default function OfferCard({ language, notify, request, onRequestHandled, refreshKey }) {
  const [template, setTemplate] = useState(null);
  const [fields, setFields] = useState(EMPTY);
  const [offerLanguage, setOfferLanguage] = useState(null);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [shopItems, setShopItems] = useState([]);
  const [opened, setOpened] = useState(() => new Set());
  const card = useRef(null);
  const handled = useRef(null);
  const latest = useRef(0);

  const clearResult = () => {
    latest.current += 1; // a slower, older response must not overwrite newer choices
    setResult(null);
    setOpened(new Set());
  };

  useEffect(() => {
    api("/api/items").then(setShopItems).catch(() => {});
  }, [refreshKey]);

  /** `kind` null means a plain item offer, with no festival or weekend wording. */
  async function build(kind, values, lang) {
    const body = { template: kind ?? "item", language: lang };
    const discount = values.discount.trim();
    if (BARE_NUMBER.test(discount)) {
      return notify("Likhiye kya matlab hai, jaise 10% ya ₹5 off", "warn");
    }
    if (discount) body.discount_text = discount;
    if (values.item.trim()) body.item_name = values.item.trim();
    if (kind === "festival" && values.occasion.trim()) body.occasion = values.occasion.trim();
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
      discount: request.discount_text ?? "",
      item: request.item_name ?? "",
    };
    const kind = request.template === "item" ? null : request.template;
    setTemplate(kind);
    setFields(values);
    setOfferLanguage(request.language);
    build(kind, values, request.language);
    card.current?.scrollIntoView({ block: "start" });
    onRequestHandled();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request]);

  const lang = offerLanguage ?? language;
  const setField = (field, value) => {
    setFields((f) => ({ ...f, [field]: value }));
    clearResult();
  };
  const update = (field) => (event) => setField(field, event.target.value);
  const ready = Boolean(template || fields.item.trim() || fields.discount.trim());

  return (
    <section ref={card} className="card offer-card">
      <h2>Offers &amp; Festival Broadcast</h2>
      <div className="offer-templates">
        {TEMPLATES.map((t) => (
          <button key={t.id} type="button" aria-pressed={template === t.id} className={template === t.id ? "on" : ""}
            onClick={() => { setTemplate(template === t.id ? null : t.id); setOfferLanguage(null); clearResult(); }}>
            {t.label}
          </button>
        ))}
      </div>

      <form className="offer-form" onSubmit={(e) => { e.preventDefault(); if (ready) build(template, fields, lang); }}>
        {template === "festival" && (
          <input value={fields.occasion} maxLength={40} onChange={update("occasion")}
            placeholder="Tyohaar (jaise Diwali)" aria-label="Tyohaar" />
        )}
        <input value={fields.item} maxLength={40} onChange={update("item")}
          placeholder="Item Name (optional)" aria-label="Item Name" />
        {shopItems.length > 0 && (
          <div className="item-picks" role="group" aria-label="Dukaan ke item">
            {shopItems.map((i) => (
              <button key={i.id} type="button" className={fields.item === i.name ? "on" : ""}
                aria-pressed={fields.item === i.name}
                onClick={() => setField("item", fields.item === i.name ? "" : i.name)}>
                {i.name}
              </button>
            ))}
          </div>
        )}
        <div className="input-row">
          <input value={fields.discount} maxLength={40} onChange={update("discount")}
            placeholder="Discount / Offer: 10% ya ₹5 off" aria-label="Discount or offer" />
          <button type="submit" className="btn primary" disabled={busy || !ready}>
            {busy ? "…" : "Links banayein"}
          </button>
        </div>
      </form>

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
