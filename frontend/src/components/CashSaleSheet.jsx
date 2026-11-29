import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import { quantityToMilli, rupees, rupeesToPaise } from "../format.js";
import { useUi } from "../i18n/UiLanguage.jsx";
import Sheet from "./Sheet.jsx";

const UNIT_LABEL = { kg: "kg", l: "litre", pc: "pc" };

/** Tap fallback for a cash sale; builds a draft that goes through the normal confirm pop-up. */
export default function CashSaleSheet({ notify, onDraft, onClose }) {
  const { t } = useUi();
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
      body.quantity_milli = quantityToMilli(qty);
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
    <Sheet title={t("confirm.cashTitle")} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <label className="field">
          <span>{t("cash.item")}</span>
          <select value={itemId} onChange={(e) => setItemId(e.target.value)}>
            <option value="">{t("cash.amountOnly")}</option>
            {items.map((i) => (
              <option key={i.id} value={i.id}>
                {i.name}{i.unit_price_paise ? ` · ${rupees(i.unit_price_paise)}/${UNIT_LABEL[i.unit]}` : ""}
              </option>
            ))}
          </select>
        </label>
        {item && (
          <label className="field">
            <span>{t("cash.quantity", { unit: UNIT_LABEL[item.unit] })}</span>
            <input inputMode="decimal" placeholder={t("cash.qtyPlaceholder")} value={qty} onChange={(e) => setQty(e.target.value)} />
          </label>
        )}
        <label className="field">
          <span>{t(item ? "cash.amountOrRate" : "cash.amount")}</span>
          <input inputMode="decimal" placeholder={t("cash.amountPlaceholder")} value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={onClose}>{t("common.cancel")}</button>
          <button type="submit" className="btn primary" disabled={busy}>{t("common.next")}</button>
        </div>
      </form>
    </Sheet>
  );
}
