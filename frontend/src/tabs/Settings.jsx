import QRCode from "qrcode";
import { useEffect, useMemo, useState } from "react";
import { api, errorText } from "../api.js";
import Icon from "../components/Icon.jsx";
import Sheet from "../components/Sheet.jsx";
import SpeakingWave from "../components/SpeakingWave.jsx";
import { exportCsv } from "../exportCsv.js";
import { useUi } from "../i18n/UiLanguage.jsx";
import { UI_LANGUAGES } from "../i18n/uiStrings.js";
import { rupees } from "../format.js";
import { speakText } from "../voice.js";

const GENDERS = ["female", "male"];
// Spoken-language choices keep their own names; only "Auto" follows the Display Language.
const LANGUAGE_OPTIONS = [
  { id: "auto" },
  { id: "en-IN", label: "English" },
  { id: "hi-IN", label: "Hindi / हिन्दी" },
  { id: "ta-IN", label: "Tamil / தமிழ்" },
];

const UPI_PATTERN = /^[A-Za-z0-9._-]{2,256}@[A-Za-z]{2,64}$/;

export default function Settings({ settings, health, refresh, notify, withPin, forgetPin }) {
  const { t, lang, setLang } = useUi();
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
    return guarded(t("pinReason.upi"), async (pin) => {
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
    return guarded(t("pinReason.profile"), async (pin) => {
      await api("/api/settings/profile", {
        method: "PUT", pin, body: { shop_name: shopName.trim(), owner_name: ownerName.trim() },
      });
      refresh();
      return true;
    }, "Dukaan ki jaankari save ho gayi");
  };

  const startPinChange = () =>
    guarded(t("pinReason.pin"), async (pin) => {
      setChangingPin(pin);
      return true;
    });

  const downloadCsv = () => guarded(t("pinReason.csv"), exportCsv, "CSV backup download ho gaya");

  async function resetShop() {
    setResetOpen(false);
    forgetPin(); // wiping the shop always asks for the PIN again
    await guarded(t("pinReason.reset"), async (pin) => {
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
      speakText(hindi ? "Namaste, yeh aapki nayi awaaz hai" : "Hello, this is your new voice", {
        lang: hindi ? "hi-IN" : "en-IN", gender: saved.voice_gender, live: health?.voice_mode === "live",
      });
    } catch (e) {
      notify(errorText(e), "error");
    }
  }

  const target = customers.find((c) => String(c.id) === deleteId);
  const anonymize = () =>
    guarded(t("pinReason.remove"), async (pin) => {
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
        <h1>{t("nav.settings")}</h1>
        <p className="muted">{settings?.shop_name}</p>
      </header>

      <section className="card settings-group" aria-label={t("settings.profile")}>
        <h2>{t("settings.profile")}</h2>
        <form className="form profile-form" onSubmit={saveProfile}>
          <label className="field">
            <span>{t("settings.shopName")}</span>
            <input value={shopName} maxLength={60} onChange={(e) => setShopName(e.target.value)} />
          </label>
          <label className="field">
            <span>{t("settings.ownerName")}</span>
            <input value={ownerName} maxLength={60} onChange={(e) => setOwnerName(e.target.value)} />
          </label>
          <button type="submit" className="btn primary" disabled={!settings || profileUnchanged}>
            {t("settings.saveName")}
          </button>
        </form>
        <dl className="kv">
          <dt>{t("settings.voiceStatus")}</dt><dd>{t(health?.mock_mode ? "home.demoBadge" : "settings.sarvamLive")}</dd>
        </dl>
      </section>

      <section className="card settings-group" aria-label={t("settings.languageCard")}>
        <div className="section-head">
          <h2>{t("settings.languageCard")}</h2>
          <SpeakingWave />
        </div>

        {/* Screen text only: saved on this device, never sent to the server. */}
        <div className="setting-block display-language">
          <h3>{t("settings.displayTitle")}</h3>
          <div className="seg display-seg" role="group" aria-label={t("settings.displayTitle")}>
            {UI_LANGUAGES.map((option) => (
              <button key={option.id} type="button" lang={option.htmlLang} aria-pressed={lang === option.id}
                className={lang === option.id ? "on" : ""} onClick={() => setLang(option.id)}>
                {option.label}
              </button>
            ))}
          </div>
          <p className="muted small">{t("settings.displayHint")}</p>
        </div>

        <div className="setting-block voice-settings">
          <h3>{t("settings.voiceTitle")}</h3>
          <div className="seg seg-wide" role="radiogroup" aria-label={t("settings.speaker")}>
            {GENDERS.map((g) => (
              <button key={g} type="button" role="radio" aria-checked={settings?.voice_gender === g}
                className={settings?.voice_gender === g ? "on" : ""} onClick={() => saveVoice({ voice_gender: g })}>
                {t(`gender.${g}`)}
              </button>
            ))}
          </div>
          <label className="field voice-language">
            <span>{t("settings.voiceLanguage")}</span>
            <select value={settings?.preferred_language ?? "auto"}
              onChange={(e) => saveVoice({ preferred_language: e.target.value })}>
              {LANGUAGE_OPTIONS.map((o) => (
                <option key={o.id} value={o.id}>{o.label ?? t("settings.autoOption")}</option>
              ))}
            </select>
          </label>
          <p className="muted small">{t("settings.voiceNote")}</p>
        </div>
      </section>

      <section className="card settings-group" aria-label={t("settings.upiCard")}>
        <h2>{t("settings.upiCard")}</h2>

        <div className="setting-block">
          <h3>{t("settings.upiId")}</h3>
          <div className="input-row">
            <input value={upi} onChange={(e) => setUpi(e.target.value)} placeholder={t("settings.upiPlaceholder")} aria-label={t("settings.upiId")} />
            <button type="button" className="btn primary" onClick={saveUpi} disabled={upi.trim() === (savedUpi ?? "")}>
              {t("common.save")}
            </button>
          </div>
          {qr && (
            <figure className="qr">
              <img src={qr} alt={t("settings.qrAlt", { upi: savedUpi })} width="200" height="200" />
              <figcaption>{t("settings.qrCaption", { upi: savedUpi })}</figcaption>
            </figure>
          )}
        </div>

        <div className="setting-block">
          <div className="row-between">
            <div>
              <h3>{t("settings.shopPin")}</h3>
              <p className="pin-mask" aria-label={t("settings.pinHidden")}>••••</p>
            </div>
            <button type="button" className="btn outline" onClick={startPinChange}>
              <Icon name="lock" size={16} /> {t("settings.changePin")}
            </button>
          </div>
          <p className="muted small">{t("settings.pinNote")}</p>
        </div>
      </section>

      <section className="card settings-group" aria-label={t("settings.dataCard")}>
        <h2>{t("settings.dataCard")}</h2>

        <div className="setting-block">
          <h3>{t("settings.backup")}</h3>
          <button type="button" className="btn outline wide" onClick={downloadCsv}>
            <Icon name="download" size={18} /> {t("settings.csv")}
          </button>
        </div>

        <div className="setting-block">
          <h3>{t("settings.removeCustomer")}</h3>
          <p className="muted small">{t("settings.removeNote")}</p>
          <select value={deleteId} onChange={(e) => { setDeleteId(e.target.value); setAckBalance(false); }}
            aria-label={t("settings.chooseCustomer")}>
            <option value="">{t("settings.chooseCustomerOption")}</option>
            {customers.map((c) => <option key={c.id} value={c.id}>{c.label} · {rupees(c.balance_paise)}</option>)}
          </select>
          {target && target.balance_paise !== 0 && (
            <div className="warn-box">
              <p>{t("settings.balanceDue", { name: target.name, amount: rupees(target.balance_paise) })}</p>
              <label className="check">
                <input type="checkbox" checked={ackBalance} onChange={(e) => setAckBalance(e.target.checked)} />
                {t("settings.ackBalance")}
              </label>
            </div>
          )}
          <button type="button" className="btn danger" onClick={anonymize}
            disabled={!target || (target.balance_paise !== 0 && !ackBalance)}>
            {t("settings.anonymize")}
          </button>
        </div>

        <div className="setting-block danger-zone">
          <h3>{t("settings.newShop")}</h3>
          <p className="muted small">{t("settings.newShopNote")}</p>
          <button type="button" className="btn danger wide" onClick={() => setResetOpen(true)}>
            {t("settings.reset")}
          </button>
        </div>
      </section>

      {resetOpen && (
        <Sheet title={t("reset.title")} onClose={() => setResetOpen(false)}>
          <p className="warn-box" role="alert">
            {t("reset.warning")}
          </p>
          <p className="muted small">
            {t("reset.kept")}
          </p>
          <button type="button" className="btn outline wide" onClick={downloadCsv}>
            <Icon name="download" size={18} /> {t("reset.backupFirst")}
          </button>
          <div className="actions">
            <button type="button" className="btn ghost" onClick={() => setResetOpen(false)}>{t("common.cancel")}</button>
            <button type="button" className="btn danger reset-confirm" onClick={resetShop}>{t("reset.confirm")}</button>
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
  const { t } = useUi();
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
    <Sheet title={t("pin.newTitle")} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <label className="field">
          <span>{t("pin.newLabel")}</span>
          <input type="password" inputMode="numeric" autoComplete="new-password" autoFocus maxLength={4}
            value={pin} onChange={(e) => setPin(clean(e.target.value))} />
        </label>
        <label className="field">
          <span>{t("pin.again")}</span>
          <input type="password" inputMode="numeric" autoComplete="new-password" maxLength={4}
            value={again} onChange={(e) => setAgain(clean(e.target.value))} />
        </label>
        <div className="actions">
          <button type="button" className="btn ghost" onClick={onClose}>{t("common.cancel")}</button>
          <button type="submit" className="btn primary">{t("pin.savePin")}</button>
        </div>
      </form>
    </Sheet>
  );
}
