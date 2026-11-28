import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import { quantity, rupees } from "../format.js";

const WINDOWS = [
  { id: "today", label: "Aaj" },
  { id: "last_7_days", label: "7 din" },
  { id: "last_30_days", label: "30 din" },
];

/** Shop metrics only — no API cost or accuracy telemetry is ever shown here. */
export default function Analytics({ refreshKey, notify }) {
  const [data, setData] = useState(null);
  const [windowId, setWindowId] = useState("last_30_days");

  useEffect(() => {
    api("/api/analytics/summary").then(setData).catch((e) => notify(errorText(e), "error"));
  }, [refreshKey, notify]);

  if (!data) return <p className="muted pad">Load ho raha hai…</p>;

  const win = data[windowId];
  const flowMax = Math.max(win.credit_sales_paise, win.payments_paise, 1);
  const aging = data.aging;
  const agingTotal = aging["0_7_days"] + aging["8_30_days"] + aging["30_plus_days"] || 1;
  const margin = data.margin_on_sales;
  const marginPct = margin.costed_sales_paise ? Math.round((margin.margin_paise / margin.costed_sales_paise) * 1000) / 10 : null;
  const topItemMax = Math.max(...data.top_items.map((i) => i.sales_paise), 1);

  return (
    <div className="analytics">
      <header className="tab-head">
        <h1>Analytics</h1>
        <p className="muted">Dukaan ka hisaab</p>
      </header>

      <div className="stat-row">
        <div className="stat">
          <small>Kul baaki</small>
          <b className="out">{rupees(data.total_outstanding_paise)}</b>
          <span>{data.customers_with_dues} customers</span>
        </div>
        <div className="stat">
          <small>Advance jama</small>
          <b className="in">{rupees(data.total_advance_paise)}</b>
          <span>{data.active_customers} active</span>
        </div>
      </div>

      <section className="card total-card">
        <h2>Total Sales · {WINDOWS.find((w) => w.id === windowId).label}</h2>
        <strong>{rupees(win.total_sales_paise)}</strong>
        <Meter label="Cash bikri" value={win.cash_sales_paise} max={Math.max(win.total_sales_paise, 1)} tone="in" />
        <Meter label="Udhaar bikri" value={win.credit_sales_paise} max={Math.max(win.total_sales_paise, 1)} tone="green" />
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Udhaar vs Vasooli</h2>
          <div className="seg" role="tablist" aria-label="Samay">
            {WINDOWS.map((w) => (
              <button key={w.id} type="button" role="tab" aria-selected={w.id === windowId}
                className={w.id === windowId ? "on" : ""} onClick={() => setWindowId(w.id)}>{w.label}</button>
            ))}
          </div>
        </div>
        <Meter label="Udhaar diya (Credit)" value={win.credit_sales_paise} max={flowMax} tone="out" />
        <Meter label="Vasooli (Recovery)" value={win.payments_paise} max={flowMax} tone="in" />
        <p className="muted small">
          {win.credit_sales_paise > 0
            ? `Recovery ratio ${Math.round((win.payments_paise / win.credit_sales_paise) * 100)}%`
            : "Is samay mein koi udhaar nahi"}
        </p>
      </section>

      <section className="card margin-card">
        <h2>{margin.label}</h2>
        <strong>{rupees(margin.margin_paise)}</strong>
        <p className="muted small">
          Pichhle {margin.period_days} din · {rupees(margin.costed_sales_paise)} bikri par
          {marginPct !== null ? ` · ${marginPct}%` : ""}
        </p>
        <p className="note">{margin.note}</p>
      </section>

      <section className="card">
        <h2>Purana udhaar (Overdue)</h2>
        <div className="stacked" aria-hidden="true">
          <span className="b0" style={{ flexGrow: aging["0_7_days"] / agingTotal }} />
          <span className="b1" style={{ flexGrow: aging["8_30_days"] / agingTotal }} />
          <span className="b2" style={{ flexGrow: aging["30_plus_days"] / agingTotal }} />
        </div>
        <div className="aging-tiles">
          <div><i className="b0" /><small>0–7d</small><b>{rupees(aging["0_7_days"])}</b></div>
          <div><i className="b1" /><small>8–30d</small><b>{rupees(aging["8_30_days"])}</b></div>
          <div><i className="b2" /><small>30+d</small><b>{rupees(aging["30_plus_days"])}</b></div>
        </div>
      </section>

      <section className="card">
        <h2>Top-selling hero items</h2>
        {data.top_items.length === 0 && <p className="muted small">Abhi item-wise bikri nahi</p>}
        {data.top_items.map((item) => (
          <Meter key={item.item_id} label={`${item.name} · ${quantity(item.quantity_milli, item.unit)}`}
            value={item.sales_paise} max={topItemMax} tone="green" />
        ))}
      </section>

      <section className="card">
        <h2>Top 5 overdue customers</h2>
        {data.top_overdue_customers.length === 0 && <p className="muted small">Koi overdue nahi 🎉</p>}
        <ol className="rank">
          {data.top_overdue_customers.map((c) => (
            <li key={c.id}>
              <span>
                <strong>{c.name}</strong>
                <small>{c.label !== c.name ? c.label.replace(c.name, "").trim() : ""}
                  {c.overdue_30_plus_paise > 0 ? ` · 30+d ${rupees(c.overdue_30_plus_paise)}` : ""}</small>
              </span>
              <b className="out">{rupees(c.overdue_paise)}</b>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

function Meter({ label, value, max, tone }) {
  return (
    <div className="meter">
      <div className="meter-label"><span>{label}</span><b>{rupees(value)}</b></div>
      <div className="meter-track"><span className={`fill ${tone}`} style={{ transform: `scaleX(${value / max})` }} /></div>
    </div>
  );
}
