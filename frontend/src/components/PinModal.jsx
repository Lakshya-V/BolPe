import { useState } from "react";
import { api, errorText } from "../api.js";
import { useUi } from "../i18n/UiLanguage.jsx";
import Sheet from "./Sheet.jsx";

/** Server-verified Shop PIN gate (X-Shop-Pin -> /api/settings/verify-pin). */
export default function PinModal({ reason, onVerified, onCancel }) {
  const { t } = useUi();
  const [pin, setPin] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    if (!/^\d{4}$/.test(pin)) return setError("4 ank ka PIN daaliye");
    setBusy(true);
    setError("");
    try {
      await api("/api/settings/verify-pin", { method: "POST", pin });
      onVerified(pin);
    } catch (err) {
      setError(errorText(err));
      setPin("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Sheet title={t("pin.title")} onClose={onCancel}>
      <form className="pin-form" onSubmit={submit}>
        <p className="muted">{reason}</p>
        <label className="pin-input">
          <span className="sr-only">{t("pin.inputLabel")}</span>
          <input type="password" inputMode="numeric" autoComplete="off" maxLength={4} autoFocus
            value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 4))} />
          <span className="pin-dots" aria-hidden="true">
            {[0, 1, 2, 3].map((i) => <i key={i} className={i < pin.length ? "on" : ""} />)}
          </span>
        </label>
        {error && <p className="error-text" role="alert">{error}</p>}
        <div className="actions">
          <button type="button" className="btn ghost" onClick={onCancel}>{t("common.cancel")}</button>
          <button type="submit" className="btn primary" disabled={busy || pin.length !== 4}>
            {t(busy ? "pin.checking" : "pin.unlock")}
          </button>
        </div>
      </form>
    </Sheet>
  );
}
