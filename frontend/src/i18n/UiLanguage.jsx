import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { UI_LANGUAGES, hasSavedUiLang, readUiLang, saveUiLang, translate } from "./uiStrings.js";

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
  /** A deployment's default (DEFAULT_UI_LANGUAGE, from /api/health). Used only until the user
   *  picks a language on this device, and never saved, so their own choice always wins. */
  const applyDeploymentDefault = useCallback((next) => {
    if (UI_LANGUAGES.some((l) => l.id === next) && !hasSavedUiLang()) setLang(next);
  }, []);
  const value = useMemo(
    () => ({ lang, setLang: choose, applyDeploymentDefault, t: (key, values) => translate(lang, key, values) }),
    [lang, choose, applyDeploymentDefault],
  );

  return <UiLanguageContext.Provider value={value}>{children}</UiLanguageContext.Provider>;
}

export const useUi = () => useContext(UiLanguageContext);
