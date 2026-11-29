import { useSyncExternalStore } from "react";
import { useUi } from "../i18n/UiLanguage.jsx";
import { isSpeaking, subscribeSpeaking } from "../voice.js";

/** Three-bar wave, shown only while spoken audio is playing. */
export default function SpeakingWave() {
  const { t } = useUi();
  const speaking = useSyncExternalStore(subscribeSpeaking, isSpeaking, () => false);
  if (!speaking) return null;
  return (
    <span className="voice-wave" role="img" aria-label={t("common.speaking")}>
      <i />
      <i />
      <i />
    </span>
  );
}
