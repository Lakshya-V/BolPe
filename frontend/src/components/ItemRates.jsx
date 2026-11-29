import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import { paiseToInput, quantity, quantityToMilli, rupeesToPaise } from "../format.js";
import { useUi } from "../i18n/UiLanguage.jsx";

const UNIT_LABEL = { kg: "kg", l: "litre", pc: "pc" };
const draftFor = (item) => ({
  price: paiseToInput(item.unit_price_paise), cost: paiseToInput(item.cost_price_paise), add: "",
});

/** Collapsible drawer: selling / cost rates and opt-in stock tracking per item. */
export default function ItemRates({ notify, refreshKey }) {
  const { t } = useUi();
  const [items, setItems] = useState([]);
  const [drafts, setDrafts] = useState({});
  const [busyId, setBusyId] = useState(null);

  useEffect(() => {
    api("/api/items").then((rows) => {
      setItems(rows);
      setDrafts(Object.fromEntries(rows.map((i) => [i.id, draftFor(i)])));
    }).catch(() => {});
  }, [refreshKey]);

  const setDraft = (id, field, value) => setDrafts((d) => ({ ...d, [id]: { ...d[id], [field]: value } }));

  async function patch(item, body, message) {
    setBusyId(item.id);
    try {
      const updated = await api(`/api/items/${item.id}`, { method: "PATCH", body });
      setItems((list) => list.map((i) => (i.id === item.id ? updated : i)));
      notify(message);
      return true;
    } catch (e) {
      notify(errorText(e), "error");
      return false;
    } finally {
      setBusyId(null);
    }
  }

  function saveRates(item) {
    const draft = drafts[item.id];
    const price = draft.price.trim() ? rupeesToPaise(draft.price) : null;
    const cost = draft.cost.trim() ? rupeesToPaise(draft.cost) : null;
    if ((draft.price.trim() && !price) || (draft.cost.trim() && !cost)) {
      return notify("Sahi rate daaliye, jaise 45 ya 45.50", "warn");
    }
    return patch(item, { unit_price_paise: price, cost_price_paise: cost }, `${item.name} ka rate save ho gaya`);
  }

  async function addStock(event, item) {
    event.preventDefault();
    const milli = quantityToMilli(drafts[item.id].add);
    if (!milli) return notify("Sahi quantity daaliye, jaise 10 ya 2.5", "warn");
    if (await patch(item, { add_stock_milli: milli }, `${item.name} ka stock jud gaya`)) setDraft(item.id, "add", "");
    return undefined;
  }

  const toggleTracking = (item) => patch(
    item,
    { stock_milli: item.is_tracked ? null : 0 },
    item.is_tracked ? `${item.name}: stock tracking band` : `${item.name}: tracking chalu — + Stock se maal jodiye`,
  );

  const lowCount = items.filter((i) => i.is_low_stock).length;

  return (
    <details className="card rates">
      <summary>
        {t("rates.title")} <small>{t("rates.subtitle")}</small>
        {lowCount > 0 && <span className="chip amber">{t("rates.lowCount", { n: lowCount })}</span>}
      </summary>
      <ul>
        {items.map((item) => (
          <li key={item.id}>
            <strong>{item.name} <small>/ {UNIT_LABEL[item.unit]}</small></strong>
            <label>
              <span>{t("rates.rate")}</span>
              <input inputMode="decimal" value={drafts[item.id]?.price ?? ""} placeholder="—"
                onChange={(e) => setDraft(item.id, "price", e.target.value)} />
            </label>
            <label>
              <span>{t("rates.cost")}</span>
              <input inputMode="decimal" value={drafts[item.id]?.cost ?? ""} placeholder="—"
                onChange={(e) => setDraft(item.id, "cost", e.target.value)} />
            </label>
            <button type="button" className="btn small outline" onClick={() => saveRates(item)}>{t("common.save")}</button>

            <div className="stock-row">
              <label className="toggle compact">
                <input type="checkbox" checked={item.is_tracked} disabled={busyId === item.id}
                  onChange={() => toggleTracking(item)} aria-label={t("rates.trackLabel", { name: item.name })} />
                <span className="switch" aria-hidden="true" />
                <span>{t("rates.track")}</span>
              </label>
              {item.is_tracked && (
                <span className="stock-badges">
                  <span className="chip stock-count">{t("rates.stock", { amount: quantity(item.stock_milli, item.unit) })}</span>
                  {item.is_low_stock && <span className="chip amber">{t("rates.low")}</span>}
                </span>
              )}
            </div>
            {item.is_tracked && (
              <form className="stock-add" onSubmit={(e) => addStock(e, item)}>
                <input inputMode="decimal" value={drafts[item.id]?.add ?? ""} aria-label={t("rates.addLabel", { name: item.name })}
                  placeholder={t("rates.addPlaceholder", { unit: UNIT_LABEL[item.unit] })}
                  onChange={(e) => setDraft(item.id, "add", e.target.value)} />
                <button type="submit" className="btn small primary" disabled={busyId === item.id}>{t("rates.addButton")}</button>
              </form>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}
