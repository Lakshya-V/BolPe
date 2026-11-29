import { useEffect, useState } from "react";
import Icon from "./Icon.jsx";
import { useUi } from "../i18n/UiLanguage.jsx";

/** Live countdown for the 10-second group undo window. */
export default function UndoBanner({ undo, onUndo, onExpire }) {
  const { t } = useUi();
  const [now, setNow] = useState(Date.now());
  // If the banner mounts late, the CSS animation starts part-way through.
  const [elapsedAtMount] = useState(() => Math.max(0, undo.durationMs - (undo.deadline - Date.now())));
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 200);
    return () => clearInterval(timer);
  }, []);
  const remainingMs = Math.max(0, undo.deadline - now);
  useEffect(() => {
    if (remainingMs === 0) onExpire();
  }, [remainingMs, onExpire]);

  const seconds = Math.ceil(remainingMs / 1000);
  return (
    <div className="undo-banner" role="status">
      <div className="undo-text">
        <strong>{t("undo.saved")}</strong>
        <span>{undo.label}</span>
      </div>
      <button type="button" className="btn undo-btn" onClick={() => onUndo(undo.groupId)} disabled={undo.busy}>
        <Icon name="undo" size={18} /> {t("undo.button", { n: seconds })}
      </button>
      {/* The animation drives the bar; with reduced motion it is off and the transform steps instead. */}
      <span className="undo-progress" aria-hidden="true" style={{
        transform: `scaleX(${remainingMs / undo.durationMs})`,
        animationDuration: `${undo.durationMs}ms`,
        animationDelay: `-${elapsedAtMount}ms`,
      }} />
    </div>
  );
}
