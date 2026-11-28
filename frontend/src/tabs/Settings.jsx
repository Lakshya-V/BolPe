import QRCode from "qrcode";
import { useEffect, useMemo, useState } from "react";
import { api, errorText } from "../api.js";
import Icon from "../components/Icon.jsx";
import Sheet from "../components/Sheet.jsx";
import SpeakingWave from "../components/SpeakingWave.jsx";
import { exportCsv } from "../exportCsv.js";
import { rupees } from "../format.js";
import { speak } from "../voice.js";

const GENDERS = [{ id: "female", label: "Female" }, { id: "male", label: "Male" }];
const LANGUAGE_OPTIONS = [
  { id: "auto", label: "Auto (jaisa aap bolein)" },
  { id: "en-IN", label: "English" },
  { id: "hi-IN", label: "Hindi / हिन्दी" },
  { id: "ta-IN", label: "Tamil / தமிழ்" },
];

const UPI_PATTERN = /^[A-Za-z0-9._-]{2,256}@[A-Za-z]{2,64}$/;

export default function Settings({ settings, health, refresh, notify, withPin, forgetPin }) {
  const [upi, setUpi] = useState("");
  const [shopName, setShopName] = useState("");
  const [ownerName, setOwnerName] = useState("");
  const [qr, setQr] = useState(null);
  const [changingPin, setChangingPin] = useState(null); // holds the verified current PIN
  const [customers, setCustomers] = useState([]);
  const [deleteId, setDeleteId] = useState("");
  const [ackBalance, setAckBalance] = useState(false);
  const [resetOpen, setResetOpen] = useState(false);

  useEffect(() => setUpi(settings?.upi_id ?? ""), [settings?.upi_id]);
  useEffect(() => setShopName(settings?.shop_name ?? ""), [settings?.shop_name]);
  useEffect(() => setOwnerName(settings?.owner_name ?? ""), [settings?.owner_name]);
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

  const profileUnchanged = shopName.trim() === (settings?.shop_name ?? "")
    && ownerName.trim() === (settings?.owner_name ?? "");

  const saveProfile = (event) => {
    event.preventDefault();
    if (!shopName.trim() || !ownerName.trim()) return notify("Dukaan aur maalik ka naam daaliye", "warn");
    return guarded("Dukaan ka naam badalne ke liye PIN daaliye", async (pin) => {
      await api("/api/settings/profile", {
        method: "PUT", pin, body: { shop_name: shopName.trim(), owner_name: ownerName.trim() },
      });
      refresh();
      return true;
    }, "Dukaan ki jaankari save ho gayi");
  };

  const startPinChange = () =>
    guarded("PIN badalne ke liye purana PIN daaliye", async (pin) => {
      setChangingPin(pin);
      return true;
    });

  const downloadCsv = () => guarded("CSV backup ke liye PIN daaliye", exportCsv, "CSV backup download ho gaya");

  async function resetShop() {
    setResetOpen(false);
    forgetPin(); // wiping the shop always asks for the PIN again
    await guarded("Dukaan ka poora data mitane ke liye PIN daaliye", async (pin) => {
      await api("/api/settings/reset-demo", { method: "POST", pin });
      setDeleteId("");
      refresh();
      return true;
    }, "Nayi khaali dukaan tayyar hai");
  }

  async function saveVoice(change) {
    try {
      const saved = await api("/api/settings/voice", { method: "PATCH", body: change });
      refresh();
      const hindi = saved.preferred_language === "hi-IN" || saved.preferred_language === "auto";
      speak(hindi ? "Namaste, yeh aapki nayi awaaz hai" : "Hello, this is your new voice", {
        lang: hindi ? "hi-IN" : "en-IN", gender: saved.voice_gender, live: health?.voice_mode === "live",
      });
    } catch (e) {
      notify(errorText(e), "error");
    }
  }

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

      <section className="card settings-group" aria-label="Dukaan Profile">
        <h2>Dukaan Profile</h2>
        <form className="form profile-form" onSubmit={saveProfile}>
          <label className="field">
            <span>Dukaan ka naam</span>
            <input value={shopName} maxLength={60} onChange={(e) => setShopName(e.target.value)} />
          </label>
          <label className="field">
            <span>Maalik ka naam</span>
            <input value={ownerName} maxLength={60} onChange={(e) => setOwnerName(e.target.value)} />
          </label>
          <button type="submit" className="btn primary" disabled={!settings || profileUnchanged}>
            Naam save karein
          </button>
        </form>
        <dl className="kv">
          <dt>Voice</dt><dd>{health?.mock_mode ? "Demo Voice Mode (No API Key Required)" : "Sarvam live"}</dd>
        </dl>
      </section>

      <section className="card settings-group" aria-label="Voice and Language">
        <div className="section-head">
          <h2>Voice &amp; Language</h2>
          <SpeakingWave />
        </div>
        <div className="seg seg-wide" role="radiogroup" aria-label="Awaaz">
          {GENDERS.map((g) => (
            <button key={g.id} type="button" role="radio" aria-checked={settings?.voice_gender === g.id}
              className={settings?.voice_gender === g.id ? "on" : ""} onClick={() => saveVoice({ voice_gender: g.id })}>
              {g.label}
            </button>
          ))}
        </div>
        <label className="field voice-language">
          <span>Bolne ki bhasha</span>
          <select value={settings?.preferred_language ?? "auto"}
            onChange={(e) => saveVoice({ preferred_language: e.target.value })}>
            {LANGUAGE_OPTIONS.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </select>
        </label>
        <p className="muted small">
          Demo mode mein awaaz aapke phone ya browser ki Indian voices par nirbhar hai. Tamil jawab abhi English mein bole jaate hain.
        </p>
      </section>

      <section className="card settings-group" aria-label="UPI and Security">
        <h2>UPI &amp; Security</h2>

        <div className="setting-block">
          <h3>UPI ID</h3>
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
        </div>

        <div className="setting-block">
          <div className="row-between">
            <div>
              <h3>Shop PIN</h3>
              <p className="pin-mask" aria-label="PIN chhupa hua hai">••••</p>
            </div>
            <button type="button" className="btn outline" onClick={startPinChange}>
              <Icon name="lock" size={16} /> PIN badlein
            </button>
          </div>
          <p className="muted small">Export, dukaan ka naam ya UPI badalna aur customer hatana PIN ke bina nahi hoga.</p>
        </div>
      </section>

      <section className="card settings-group" aria-label="Data and Reset">
        <h2>Data &amp; Reset</h2>

        <div className="setting-block">
          <h3>Backup</h3>
          <button type="button" className="btn outline wide" onClick={downloadCsv}>
            <Icon name="download" size={18} /> CSV backup download
          </button>
        </div>

        <div className="setting-block">
          <h3>Customer hatayein</h3>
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
        </div>

        <div className="setting-block danger-zone">
          <h3>Nayi dukaan shuru karein</h3>
          <p className="muted small">Demo data hata kar khaali khata. Yeh wapas nahi ho sakta.</p>
          <button type="button" className="btn danger wide" onClick={() => setResetOpen(true)}>
            Fresh Shop Reset
          </button>
        </div>
      </section>

      {resetOpen && (
        <Sheet title="Sab kuch mitayein?" onClose={() => setResetOpen(false)}>
          <p className="warn-box" role="alert">
            Saare customers, poora ledger aur sales ka hisaab hamesha ke liye mit jayega.
            Stock tracking aur UPI ID bhi hat jayenge.
          </p>
          <p className="muted small">
            Item, rate, dukaan ka naam (baad mein badal sakte hain) aur PIN rahenge. Zaroorat ho to pehle CSV backup lijiye.
          </p>
          <button type="button" className="btn outline wide" onClick={downloadCsv}>
            <Icon name="download" size={18} /> Pehle CSV backup
          </button>
          <div className="actions">
            <button type="button" className="btn ghost" onClick={() => setResetOpen(false)}>Cancel</button>
            <button type="button" className="btn danger reset-confirm" onClick={resetShop}>Haan, sab mitayein</button>
          </div>
        </Sheet>
      )}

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
