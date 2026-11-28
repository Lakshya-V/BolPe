import { useSyncExternalStore } from "react";
import { isSpeaking, subscribeSpeaking } from "../voice.js";

/** Three-bar wave, shown only while spoken audio is playing. */
export default function SpeakingWave() {
  const speaking = useSyncExternalStore(subscribeSpeaking, isSpeaking, () => false);
  if (!speaking) return null;
  return (
    <span className="voice-wave" role="img" aria-label="BolPe bol raha hai">
      <i />
      <i />
      <i />
    </span>
  );
}
