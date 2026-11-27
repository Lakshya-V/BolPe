import QRCode from "qrcode";
import { useEffect, useMemo, useState } from "react";
import { api, errorText } from "../api.js";
import Icon from "../components/Icon.jsx";
import Sheet from "../components/Sheet.jsx";
import { rupees } from "../format.js";

const UPI_PATTERN = /^[A-Za-z0-9._-]{2,256}@[A-Za-z]{2,64}$/;

export default function Settings({ settings, health, refresh, notify, withPin, forgetPin }) {
  const [upi, setUpi] = useState("");
  const [qr, setQr] = useState(null);
  const [changingPin, setChangingPin] = useState(null); // holds the verified current PIN
  const [customers, setCustomers] = useState([]);
  const [deleteId, setDeleteId] = useState("");
  const [ackBalance, setAckBalance] = useState(false);

  useEffect(() => setUpi(settings?.upi_id ?? ""), [settings?.upi_id]);
  useEffect(() => {
    api("/api/customers").then(setCustomers).catch(() => {});
  }, [settings]);

  const savedUpi = settings?.upi_id;
  const upiLink = useMemo(() => (savedUpi
    ? `upi://pay?pa=${encodeURIComponent(savedUpi)}&pn=${encodeURIComponent(settings.shop_name)}&cu=INR`
    : null), [savedUpi, settings?.shop_name]);

  useEffect(() => {
    if (!upiLink) return setQr(null);
    QRCode.toDataURL(upiLink, { margin: 1, width: 240, color: { dark: "#30382B", light: "#FFFEFA" } })
      .then(setQr).catch(() => setQr(null));
  }, [upiLink]);

  async function guarded(reason, action, success) {
    try {
      const done = await withPin(reason, action);
      if (done !== undefined && success) notify(success);
    } catch (e) {
      notify(errorText(e), "error");
    }
  }

  const saveUpi = () => {
    if (!UPI_PATTERN.test(upi.trim())) return notify("UPI ID aisa hona chahiye: naam@bank", "warn");
    return guarded("UPI ID badalne ke liye PIN daaliye", async (pin) => {
      await api("/api/settings/upi", { method: "PUT", pin, body: { upi_id: upi.trim() } });
      refresh();
      return true;
    }, "UPI ID save ho gaya");
  };

  const startPinChange = () =>
    guarded("PIN badalne ke liye purana PIN daaliye", async (pin) => {
      setChangingPin(pin);
      return true;
    });

  const downloadCsv = () =>
    guarded("CSV backup ke liye PIN daaliye", async (pin) => {
      const response = await api("/api/export/csv", { pin, raw: true });
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `bolpe-khata-${new Date().toISOString().slice(0, 10)}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      return true;
    }, "CSV backup download ho gaya");

  const target = customers.find((c) => String(c.id) === deleteId);
  const anonymize = () =>
    guarded("Customer hatane ke liye PIN daaliye", async (pin) => {
      const result = await api(`/api/customers/${target.id}?confirm=${target.balance_paise !== 0}`, {
        method: "DELETE", pin,
      });
      setDeleteId("");
      setAckBalance(false);
      refresh();
      return result;
    }, target ? `${target.name} anonymize ho gaya (history surakshit)` : undefined);

  return (
    <div className="settings">
      <header className="tab-head">
        <h1>Settings</h1>
        <p className="muted">{settings?.shop_name}</p>
      </header>

      <section className="card">
        <h2>Dukaan</h2>
        <dl className="kv">
          <dt>Naam</dt><dd>{settings?.shop_name}</dd>
          <dt>Maalik</dt><dd>{settings?.owner_name}</dd>
          <dt>Voice</dt><dd>{health?.mock_mode ? "Demo Voice Mode (No API Key Required)" : "Sarvam live"}</dd>
        </dl>
      </section>

      <section className="card">
        <div className="row-between">
          <div>
            <h2>Shop PIN</h2>
            <p className="pin-mask" aria-label="PIN chhupa hua hai">••••</p>
          </div>
          <button type="button" className="btn outline" onClick={startPinChange}>
            <Icon name="lock" size={16} /> PIN badlein
          </button>
        </div>
        <p className="muted small">Export, UPI badalna aur customer hatana PIN ke bina nahi hoga.</p>
      </section>

      <section className="card">
        <h2>UPI ID</h2>
        <div className="input-row">
          <input value={upi} onChange={(e) => setUpi(e.target.value)} placeholder="dukaan@upi" aria-label="UPI ID" />
          <button type="button" className="btn primary" onClick={saveUpi} disabled={upi.trim() === (savedUpi ?? "")}>
            Save
          </button>
        </div>
        {qr && (
          <figure className="qr">
            <img src={qr} alt={`UPI QR for ${savedUpi}`} width="200" height="200" />
            <figcaption>{savedUpi} · scan karke payment</figcaption>
          </figure>
        )}
      </section>

      <section className="card">
        <h2>Customer hatayein</h2>
        <p className="muted small">Naam aur phone mita diye jaate hain; ledger history surakshit rehti hai.</p>
        <select value={deleteId} onChange={(e) => { setDeleteId(e.target.value); setAckBalance(false); }}
          aria-label="Customer chuniye">
          <option value="">Customer chuniye…</option>
          {customers.map((c) => <option key={c.id} value={c.id}>{c.label} · {rupees(c.balance_paise)}</option>)}
        </select>
        {target && target.balance_paise !== 0 && (
          <div className="warn-box">
            <p>{target.name} ka balance {rupees(target.balance_paise)} abhi baaki hai.</p>
            <label className="check">
              <input type="checkbox" checked={ackBalance} onChange={(e) => setAckBalance(e.target.checked)} />
              Haan, baaki ke saath anonymize karein
            </label>
          </div>
        )}
        <button type="button" className="btn danger" onClick={anonymize}
          disabled={!target || (target.balance_paise !== 0 && !ackBalance)}>
          Anonymize customer
        </button>
      </section>

      <section className="card">
        <h2>Backup</h2>
        <button type="button" className="btn outline wide" onClick={downloadCsv}>
          <Icon name="download" size={18} /> CSV backup download
        </button>
      </section>

      {changingPin && (
        <ChangePinSheet currentPin={changingPin} notify={notify}
          onClose={() => setChangingPin(null)}
          onDone={() => { setChangingPin(null); forgetPin(); notify("Naya PIN save ho gaya"); }} />
      )}
    </div>
  );
}

function ChangePinSheet({ currentPin, notify, onClose, onDone }) {
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const clean = (v) => v.replace(/\D/g, "").slice(0, 4);

  async function submit(event) {
    event.preventDefault();
    if (!/^\d{4}$/.test(pin)) return notify("Naya PIN 4 ank ka hona chahiye", "warn");
    if (pin !== again) return notify("Dono PIN match nahi kar rahe", "warn");
    try {
      await api("/api/settings/pin", { method: "PUT", pin: currentPin, body: { new_pin: pin } });
      onDone();
    } catch (e) {
      notify(errorText(e), "error");
    }
  }

  return (
    <Sheet title="Naya PIN" onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <label className="field">
          <span>Naya 4-ank PIN</span>
          <input type="password" inputMode="numeric" autoComplete="new-password" autoFocus maxLength={4}
            value={pin} onChange={(e) => setPin(clean(e.target.value))} />
        </label>
        <label className="field">
          <span>Dobara daaliye</span>
          <input type="password" inputMode="numeric" autoComplete="new-password" maxLength={4}
            value={again} onChange={(e) => setAgain(clean(e.target.value))} />
        </label>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn primary">Save PIN</button>
        </div>
      </form>
    </Sheet>
  );
}
