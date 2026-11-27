import { useEffect, useState } from "react";
import Icon from "./Icon.jsx";

/** Live countdown for the 10-second group undo window. */
export default function UndoBanner({ undo, onUndo, onExpire }) {
  const [now, setNow] = useState(Date.now());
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
        <strong>Entry likh di ✓</strong>
        <span>{undo.label}</span>
      </div>
      <button type="button" className="btn undo-btn" onClick={() => onUndo(undo.groupId)} disabled={undo.busy}>
        <Icon name="undo" size={18} /> Undo ({seconds}s)
      </button>
      <span className="undo-progress" style={{ transform: `scaleX(${remainingMs / undo.durationMs})` }} />
    </div>
  );
}
