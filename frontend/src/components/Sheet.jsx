import { useEffect, useRef } from "react";
import Icon from "./Icon.jsx";

/** Bottom sheet dialog, constrained to the 390px phone shell. */
export default function Sheet({ title, onClose, children, className = "" }) {
  const ref = useRef(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const onKey = (event) => event.key === "Escape" && closeRef.current?.();
    window.addEventListener("keydown", onKey);
    if (!ref.current?.contains(document.activeElement)) ref.current?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="backdrop" onClick={onClose}>
      <section ref={ref} tabIndex={-1} className={`sheet ${className}`} role="dialog" aria-modal="true"
        aria-label={title} onClick={(event) => event.stopPropagation()}>
        <span className="sheet-grip" aria-hidden="true" />
        <header className="sheet-head">
          <h2>{title}</h2>
          {onClose && (
            <button type="button" className="icon-btn" aria-label="Band karein" onClick={onClose}>
              <Icon name="close" size={20} />
            </button>
          )}
        </header>
        {children}
      </section>
    </div>
  );
}
