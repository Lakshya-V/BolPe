import { useState } from "react";

/** Demo utterances grouped by feature: tap the text to run it, or Edit to change it first. */
export default function PresetDrawer({ presets, disabled, onRun, onEdit }) {
  const [open, setOpen] = useState(false);
  if (presets.length === 0) return null;
  const categories = [...new Set(presets.map((p) => p.category))];

  return (
    <details className="card preset-drawer" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Quick demo <small>{presets.length} examples</small></summary>
      {categories.map((category) => (
        <section key={category} aria-label={category}>
          <h3>{category}</h3>
          <ul>
            {presets.filter((p) => p.category === category).map((preset) => (
              <li key={preset.id}>
                <button type="button" className="preset-run" disabled={disabled}
                  onClick={() => { setOpen(false); onRun(preset); }}>
                  <small>{preset.label}</small>
                  <span>{preset.text}</span>
                </button>
                <button type="button" className="btn small outline preset-edit" disabled={disabled}
                  aria-label={`Edit: ${preset.label}`} onClick={() => { setOpen(false); onEdit(preset); }}>
                  Edit
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </details>
  );
}
