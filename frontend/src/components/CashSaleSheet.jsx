import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import { rupees, rupeesToPaise } from "../format.js";
import Sheet from "./Sheet.jsx";

const UNIT_LABEL = { kg: "kg", l: "litre", pc: "pc" };

/** "2", "0.25" -> thousandths as an integer, without floating-point maths. */
function toMilli(text) {
  const match = /^(\d{1,4})(?:\.(\d{1,3}))?$/.exec(text.trim());
  if (!match) return null;
  const milli = Number(match[1]) * 1000 + Number((match[2] || "").padEnd(3, "0"));
  return milli > 0 && milli <= 1_000_000 ? milli : null;
}

/** Tap fallback for a cash sale; builds a draft that goes through the normal confirm pop-up. */
export default function CashSaleSheet({ notify, onDraft, onClose }) {
  const [items, setItems] = useState([]);
  const [itemId, setItemId] = useState("");
  const [qty, setQty] = useState("");
  const [amount, setAmount] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api("/api/items").then(setItems).catch(() => {});
  }, []);
  const item = items.find((i) => String(i.id) === itemId);

  async function submit(event) {
    event.preventDefault();
    const body = {};
    if (item) body.item_id = item.id;
    if (item && qty.trim()) {
      body.quantity_milli = toMilli(qty);
      if (!body.quantity_milli) return notify("Sahi quantity daaliye, jaise 2 ya 0.5", "warn");
    }
    if (amount.trim()) {
      body.amount_paise = rupeesToPaise(amount);
      if (!body.amount_paise) return notify("Sahi rakam daaliye", "warn");
    }
    if (!body.item_id && !body.amount_paise) return notify("Item chuniye ya rakam daaliye", "warn");
    setBusy(true);
    try {
      onDraft(await api("/api/ledger/cash-draft", { method: "POST", body }));
    } catch (error) {
      notify(errorText(error), "error");
      setBusy(false);
    }
    return undefined;
  }

  return (
    <Sheet title="Cash Sale — No Udhaar" onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <label className="field">
          <span>Item (optional)</span>
          <select value={itemId} onChange={(e) => setItemId(e.target.value)}>
            <option value="">Sirf rakam</option>
            {items.map((i) => (
              <option key={i.id} value={i.id}>
                {i.name}{i.unit_price_paise ? ` · ${rupees(i.unit_price_paise)}/${UNIT_LABEL[i.unit]}` : ""}
              </option>
            ))}
          </select>
        </label>
        {item && (
          <label className="field">
            <span>Quantity ({UNIT_LABEL[item.unit]})</span>
            <input inputMode="decimal" placeholder="1" value={qty} onChange={(e) => setQty(e.target.value)} />
          </label>
        )}
        <label className="field">
          <span>{item ? "Rakam ₹ (khaali = saved rate)" : "Rakam ₹"}</span>
          <input inputMode="decimal" placeholder="150" value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn primary" disabled={busy}>Aage</button>
        </div>
      </form>
    </Sheet>
  );
}
