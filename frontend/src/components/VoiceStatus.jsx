import { useUi } from "../i18n/UiLanguage.jsx";

/** What the hands-free loop is doing right now. */
export default function VoiceStatus({ ear }) {
  const { t } = useUi();
  if (ear === "off") return null;
  return <p className={`ear ear-${ear}`} aria-live="polite">{t(`form.${ear}`)}</p>;
}
