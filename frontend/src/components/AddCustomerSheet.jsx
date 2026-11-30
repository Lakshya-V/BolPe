import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../api.js";
import { validMobile } from "../format.js";
import { useUi } from "../i18n/UiLanguage.jsx";
import { MIN_REPLY_CONFIDENCE, classifyHeard, useHandsFree } from "../useHandsFree.js";
import { recognitionSupported, speakText } from "../voice.js";
import { saidCancel, saidNo, saidSkip, spokenName, spokenPhone, spokenPrompts } from "../voiceForm.js";
import Icon from "./Icon.jsx";
import Sheet from "./Sheet.jsx";
import VoiceStatus from "./VoiceStatus.jsx";

const MAX_RETRIES = 2;

/**
 * New customer, by voice or by hand: name -> mobile (or Skip) -> "Save karein?".
 * Nothing is saved without a clear spoken "haan" or a tap on Save.
 */
export default function AddCustomerSheet({ initialName, voice, listenLang, notify, onSaved, onClose }) {
  const { t } = useUi();
  const [step, setStep] = useState(initialName ? "phone" : "name"); // name | phone | save
  const [name, setName] = useState(initialName || "");
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const saving = useRef(false); // voice and tap can't both save
  const retries = useRef(0);
  const prompts = spokenPrompts(voice.lang);
  const hands = useHandsFree({ speech: voice, notify });
  const current = useRef({});
  current.current = { name, phone };

  async function save() {
    if (saving.current) return;
    const clean = current.current.name.trim();
    if (!clean) {
      notify(t("add.needName"), "warn");
      return;
    }
    let mobile = null;
    if (current.current.phone.trim()) {
      mobile = validMobile(current.current.phone);
      if (!mobile) {
        notify("10 ank ka mobile number daaliye", "warn");
        return;
      }
    }
    saving.current = true;
    hands.stop();
    setBusy(true);
    try {
      const saved = await api("/api/customers", { method: "POST", body: { name: clean, phone: mobile } });
      speakText(prompts.saved(saved.name), voice);
      onSaved(saved);
    } catch (error) {
      saving.current = false;
      setBusy(false);
      notify(errorText(error), "error");
    }
  }

  function close() {
    hands.stop();
    onClose();
  }

  /** Ask the question for `which`; an unclear answer repeats it, at most twice. */
  function askStep(which, prefix = "") {
    const question = which === "save" ? `${current.current.name} — ${prompts.save}` : prompts[which];
    const repeat = () => {
      retries.current += 1;
      if (retries.current <= MAX_RETRIES) askStep(which, `${prompts.again} `);
    };
    const next = (to, changes) => {
      Object.assign(current.current, changes); // the next question may need it before re-rendering
      retries.current = 0;
      setStep(to);
      askStep(to);
    };
    hands.ask(`${prefix}${question}`, async (heard, stale) => {
      if (!heard) return repeat();
      const said = heard.transcript;
      if (saidCancel(said)) return close();
      if (which === "name") {
        const found = spokenName(said);
        if (!found) return repeat();
        setName(found);
        return next("phone", { name: found });
      }
      if (which === "phone") {
        const mobile = spokenPhone(said);
        if (mobile) {
          setPhone(mobile);
          return next("save", { phone: mobile });
        }
        if (saidSkip(said) || saidNo(said)) {
          setPhone("");
          return next("save", { phone: "" });
        }
        return repeat();
      }
      if (heard.confidence < MIN_REPLY_CONFIDENCE) return repeat();
      const { decision } = await classifyHeard(heard);
      if (stale()) return undefined;
      if (decision === "confirm") return save();
      if (decision === "cancel") return close();
      return repeat();
      // Names and numbers come back in Latin letters from en-IN recognition.
    }, { listenLang: which === "save" ? listenLang : "en-IN" });
  }

  useEffect(() => {
    askStep(initialName ? "phone" : "name");
    return hands.stop;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** Typing takes over from the voice flow. */
  const edit = (setter) => (event) => {
    hands.stop();
    setter(event.target.value);
  };

  return (
    <Sheet title={t("confirm.newCustomer")} onClose={close} className="add-customer">
      <form className="form" noValidate onSubmit={(e) => { e.preventDefault(); save(); }}>
        <label className={`field ${step === "name" ? "asking" : ""}`}>
          <span>{t("new.name")}</span>
          <input name="customer-name" value={name} maxLength={60} placeholder={t("new.namePlaceholder")}
            onFocus={hands.stop} onChange={edit(setName)} />
        </label>
        <label className={`field ${step === "phone" ? "asking" : ""}`}>
          <span>{t("new.mobile")}</span>
          <input name="customer-phone" inputMode="tel" value={phone} placeholder={t("new.phonePlaceholder")}
            onFocus={hands.stop} onChange={edit(setPhone)} />
        </label>
        <VoiceStatus ear={hands.ear} />
        <div className="actions">
          <button type="button" className="btn ghost" onClick={close}>{t("common.cancel")}</button>
          {recognitionSupported() && (
            <button type="button" className="btn outline mic-reply" onClick={hands.listenAgain}
              disabled={busy || hands.ear === "listening"} aria-label={t("form.micLabel")}>
              <Icon name="mic" size={18} />
            </button>
          )}
          <button type="submit" className="btn primary" disabled={busy || !name.trim()}>{t("add.save")}</button>
        </div>
      </form>
    </Sheet>
  );
}
