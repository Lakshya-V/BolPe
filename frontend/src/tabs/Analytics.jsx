import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import { quantity, rupees } from "../format.js";
import { useUi } from "../i18n/UiLanguage.jsx";

const WINDOWS = [
  { id: "today", labelKey: "analytics.today" },
  { id: "last_7_days", labelKey: "analytics.week" },
  { id: "last_30_days", labelKey: "analytics.month" },
];

/** Shop metrics only — no API cost or accuracy telemetry is ever shown here. */
export default function Analytics({ refreshKey, notify }) {
  const { t } = useUi();
  const [data, setData] = useState(null);
  const [windowId, setWindowId] = useState("last_30_days");

  useEffect(() => {
    api("/api/analytics/summary").then(setData).catch((e) => notify(errorText(e), "error"));
  }, [refreshKey, notify]);

  if (!data) return <p className="muted pad">{t("common.loading")}</p>;

  const win = data[windowId];
  const flowMax = Math.max(win.cash_sales_paise, win.credit_sales_paise, win.payments_paise, 1);
  const periodLabel = t(WINDOWS.find((w) => w.id === windowId).labelKey);
  const aging = data.aging;
  const agingTotal = aging["0_7_days"] + aging["8_30_days"] + aging["30_plus_days"] || 1;
  const margin = data.margin_on_sales;
  const marginPct = margin.costed_sales_paise ? Math.round((margin.margin_paise / margin.costed_sales_paise) * 1000) / 10 : null;
  const topItemMax = Math.max(...data.top_items.map((i) => i.sales_paise), 1);

  return (
    <div className="analytics">
      <header className="tab-head">
        <h1>{t("nav.analytics")}</h1>
        <p className="muted">{t("analytics.subtitle")}</p>
      </header>

      <div className="seg period-bar" role="tablist" aria-label={t("analytics.periodLabel")}>
        {WINDOWS.map((w) => (
          <button key={w.id} type="button" role="tab" aria-selected={w.id === windowId}
            className={w.id === windowId ? "on" : ""} onClick={() => setWindowId(w.id)}>{t(w.labelKey)}</button>
        ))}
      </div>

      {/* Each tile names its own period: the selector above changes only sales and recovery. */}
      <div className="stat-row kpi-grid">
        <div className="stat total-card">
          <small>{t("analytics.totalSales", { period: periodLabel })}</small>
          <b>{rupees(win.total_sales_paise)}</b>
          <span>{t("analytics.totalSalesHint")}</span>
        </div>
        <div className="stat margin-card">
          <small>{t("analytics.marginTitle", {
            label: t("analytics.marginLabel") ?? margin.label, n: margin.period_days,
          })}</small>
          <b className="in">{rupees(margin.margin_paise)}</b>
          <span>{t("analytics.marginOn", { amount: rupees(margin.costed_sales_paise) })}{marginPct !== null ? ` · ${marginPct}%` : ""}</span>
        </div>
        <div className="stat">
          <small>{t("analytics.dueNow")}</small>
          <b className="out">{rupees(data.total_outstanding_paise)}</b>
          <span>{t("analytics.customersN", { n: data.customers_with_dues })}</span>
        </div>
        <div className="stat">
          <small>{t("analytics.advanceNow")}</small>
          <b className="in">{rupees(data.total_advance_paise)}</b>
          <span>{t("analytics.activeN", { n: data.active_customers })}</span>
        </div>
      </div>
      <p className="kpi-note">{t("analytics.marginNote") ?? margin.note}</p>

      <section className="card">
        <h2>{t("analytics.flowTitle", { period: periodLabel })}</h2>
        <Meter label={t("analytics.cashSales")} value={win.cash_sales_paise} max={flowMax} tone="green" />
        <Meter label={t("analytics.creditGiven")} value={win.credit_sales_paise} max={flowMax} tone="out" />
        <Meter label={t("analytics.recovery")} value={win.payments_paise} max={flowMax} tone="in" />
        <p className="muted small">
          {win.credit_sales_paise > 0
            ? t("analytics.recoveryRatio", { n: Math.round((win.payments_paise / win.credit_sales_paise) * 100) })
            : t("analytics.noCredit")}
        </p>
      </section>

      <section className="card">
        <h2>{t("analytics.overdue")}</h2>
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
        <h2>{t("analytics.topItems")}</h2>
        {data.top_items.length === 0 && <p className="muted small">{t("analytics.noItems")}</p>}
        {data.top_items.map((item) => (
          <Meter key={item.item_id} label={`${item.name} · ${quantity(item.quantity_milli, item.unit)}`}
            value={item.sales_paise} max={topItemMax} tone="green" />
        ))}
      </section>

      <section className="card">
        <h2>{t("analytics.topOverdue")}</h2>
        {data.top_overdue_customers.length === 0 && <p className="muted small">{t("analytics.noOverdue")}</p>}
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
