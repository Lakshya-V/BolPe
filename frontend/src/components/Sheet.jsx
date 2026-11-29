import { useEffect, useRef } from "react";
import Icon from "./Icon.jsx";
import SpeakingWave from "./SpeakingWave.jsx";
import { useUi } from "../i18n/UiLanguage.jsx";

/** Bottom sheet dialog, constrained to the 390px phone shell. */
export default function Sheet({ title, onClose, children, className = "" }) {
  const { t } = useUi();
  const ref = useRef(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const onKey = (event) => event.key === "Escape" && closeRef.current?.();
    window.addEventListener("keydown", onKey);
    // preventScroll: the sheet is still sliding up when it takes focus
    if (!ref.current?.contains(document.activeElement)) ref.current?.focus({ preventScroll: true });
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="backdrop" onClick={onClose}>
      <section ref={ref} tabIndex={-1} className={`sheet ${className}`} role="dialog" aria-modal="true"
        aria-label={title} onClick={(event) => event.stopPropagation()}>
        <span className="sheet-grip" aria-hidden="true" />
        <header className="sheet-head">
          <h2>{title}</h2>
          <SpeakingWave />
          {onClose && (
            <button type="button" className="icon-btn" aria-label={t("common.close")} onClick={onClose}>
              <Icon name="close" size={20} />
            </button>
          )}
        </header>
        {children}
      </section>
    </div>
  );
}
