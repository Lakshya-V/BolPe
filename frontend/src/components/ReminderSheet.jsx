import { useEffect, useState } from "react";
import { api, errorText } from "../api.js";
import { useUi } from "../i18n/UiLanguage.jsx";
import DemoNotice from "./DemoNotice.jsx";
import Icon from "./Icon.jsx";
import Sheet from "./Sheet.jsx";

/** WhatsApp reminder preview + "Mark Sent". Shared by the Customers tab and the voice flow. */
export default function ReminderSheet({ customer, demo, notify, onClose, onSent }) {
  const { t } = useUi();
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
    <Sheet title={t("reminder.title")} onClose={onClose}>
      {!data ? <p className="muted">{t("reminder.building")}</p> : (
        <>
          <div className="wa-preview">
            <small>{t("reminder.to", { phone: customer.phone })}</small>
            <p>{data.message}</p>
          </div>
          <code className="wa-link">{data.wa_link.split("?")[0]}</code>
          <DemoNotice demo={demo} phones={[customer.phone]} />
          <div className="actions">
            <a className="btn whatsapp" href={data.wa_link} target="_blank" rel="noopener noreferrer">
              <Icon name="whatsapp" size={18} /> {t("reminder.open")}
            </a>
            <button type="button" className="btn primary" onClick={markSent}>{t("reminder.markSent")}</button>
          </div>
        </>
      )}
    </Sheet>
  );
}
