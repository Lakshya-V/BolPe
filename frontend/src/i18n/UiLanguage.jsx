import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { UI_LANGUAGES, readUiLang, saveUiLang, translate } from "./uiStrings.js";

const UiLanguageContext = createContext(null);

/** Holds the Display Language, kept on this device only. It has no link to the voice settings. */
export function UiLanguageProvider({ children }) {
  const [lang, setLang] = useState(readUiLang);

  useEffect(() => {
    document.documentElement.lang = UI_LANGUAGES.find((l) => l.id === lang).htmlLang;
  }, [lang]);

  const choose = useCallback((next) => {
    saveUiLang(next);
    setLang(next);
  }, []);
  const value = useMemo(
    () => ({ lang, setLang: choose, t: (key, values) => translate(lang, key, values) }),
    [lang, choose],
  );

  return <UiLanguageContext.Provider value={value}>{children}</UiLanguageContext.Provider>;
}

export const useUi = () => useContext(UiLanguageContext);
