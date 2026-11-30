import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import Icon from "./components/Icon.jsx";
import PinModal from "./components/PinModal.jsx";
import { useUi } from "./i18n/UiLanguage.jsx";
import Analytics from "./tabs/Analytics.jsx";
import Customers from "./tabs/Customers.jsx";
import Home from "./tabs/Home.jsx";
import Settings from "./tabs/Settings.jsx";

const TABS = [
  { id: "home", icon: "home", Component: Home },
  { id: "customers", icon: "users", Component: Customers },
  { id: "analytics", icon: "chart", Component: Analytics },
  { id: "settings", icon: "settings", Component: Settings },
];
const PIN_TTL_MS = 2 * 60 * 1000; // verified PIN lives in memory only, briefly

export default function App() {
  const { t, applyDeploymentDefault } = useUi();
  const [tab, setTab] = useState("home");
  const [health, setHealth] = useState(null);
  const [settings, setSettings] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [toast, setToast] = useState(null);
  const [pinRequest, setPinRequest] = useState(null);
  const [voiceRequest, setVoiceRequest] = useState(null);
  const clearVoiceRequest = useCallback(() => setVoiceRequest(null), []);
  const [offerRequest, setOfferRequest] = useState(null);
  const clearOfferRequest = useCallback(() => setOfferRequest(null), []);
  const openOffer = useCallback((offer) => {
    setOfferRequest({ ...offer, id: Date.now() });
    setTab("customers");
  }, []);
  const pinCache = useRef(null);

  const notify = useCallback((message, tone = "info") => setToast({ message, tone, id: Date.now() }), []);
  const refresh = useCallback(() => setRefreshKey((key) => key + 1), []);

  useEffect(() => {
    if (!toast) return undefined;
    const timer = setTimeout(() => setToast(null), 3800);
    return () => clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    api("/api/health")
      .then((status) => {
        setHealth(status);
        if (status.default_ui_language) applyDeploymentDefault(status.default_ui_language);
      })
      .catch(() => setHealth({ status: "down" }));
    api("/api/settings").then(setSettings).catch(() => {});
  }, [refreshKey, applyDeploymentDefault]);

  const forgetPin = useCallback(() => {
    pinCache.current = null;
  }, []);

  /** Ask for (or reuse) a server-verified PIN, then run a protected action with it. */
  const withPin = useCallback(async (reason, action) => {
    let pin;
    const cached = pinCache.current;
    if (cached && cached.until > Date.now()) {
      pin = cached.pin;
    } else {
      pin = await new Promise((resolve) => setPinRequest({ reason, resolve }));
      if (!pin) return undefined; // cancelled
    }
    try {
      return await action(pin);
    } catch (error) {
      if (error.status === 401 || error.status === 429) pinCache.current = null;
      throw error;
    }
  }, []);

  const shared = {
    health, settings, refreshKey, refresh, notify, withPin, forgetPin, goTo: setTab,
    voiceRequest, onVoiceRequestHandled: clearVoiceRequest,
    openOffer, offerRequest, onOfferHandled: clearOfferRequest,
  };
  const Active = TABS.find((t) => t.id === tab).Component;

  return (
    <div className="shell">
      {health?.status === "down" && <div className="offline-bar">{t("app.offline")}</div>}
      <main className="screen" key={tab}>
        <Active {...shared} />
      </main>

      {tab !== "home" && (
        <button type="button" className="voice-fab" aria-label={t("app.voiceFab")}
          onClick={() => { setVoiceRequest(Date.now()); setTab("home"); }}>
          <Icon name="mic" size={26} />
        </button>
      )}

      <nav className="tabbar" aria-label="Main">
        {TABS.map(({ id, icon }) => (
          <button key={id} type="button" className={id === tab ? "active" : ""}
            aria-current={id === tab ? "page" : undefined} onClick={() => setTab(id)}>
            <Icon name={icon} />
            <span>{t(`nav.${id}`)}</span>
          </button>
        ))}
      </nav>

      {pinRequest && (
        <PinModal
          reason={pinRequest.reason}
          onVerified={(pin) => {
            pinCache.current = { pin, until: Date.now() + PIN_TTL_MS };
            pinRequest.resolve(pin);
            setPinRequest(null);
          }}
          onCancel={() => {
            pinRequest.resolve(null);
            setPinRequest(null);
          }}
        />
      )}

      {toast && (
        <div key={toast.id} className={`toast toast-${toast.tone}`} role="status">{toast.message}</div>
      )}
    </div>
  );
}
