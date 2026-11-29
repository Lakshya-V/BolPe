/** Integer paise -> "₹1,315" / "₹1,250.50" with Indian grouping. */
export function rupees(paise) {
  if (paise === null || paise === undefined) return "—";
  const negative = paise < 0;
  const abs = Math.abs(paise);
  const whole = Math.floor(abs / 100);
  const rem = abs % 100;
  return `${negative ? "-" : ""}₹${whole.toLocaleString("en-IN")}${rem ? "." + String(rem).padStart(2, "0") : ""}`;
}

/** "45", "45.5", "₹1,200.50" -> integer paise without floating-point maths. */
export function rupeesToPaise(input) {
  const cleaned = String(input ?? "").trim().replace(/[₹,\s]/g, "");
  const match = /^(\d{1,9})(?:\.(\d{1,2}))?$/.exec(cleaned);
  if (!match) return null;
  const paise = Number(match[1]) * 100 + Number((match[2] || "").padEnd(2, "0"));
  return paise > 0 ? paise : null;
}

export function paiseToInput(paise) {
  if (paise === null || paise === undefined) return "";
  const whole = Math.floor(paise / 100);
  const rem = paise % 100;
  return rem ? `${whole}.${String(rem).padStart(2, "0")}` : String(whole);
}

const UNIT = { kg: "kg", l: "litre", pc: "pc" };
export function quantity(milli, unit) {
  if (milli === null || milli === undefined) return "";
  return `${milli / 1000} ${UNIT[unit] || unit || ""}`.trim();
}

/** "2", "0.25" -> integer thousandths of a unit (max 1,000), without floating-point maths. */
export function quantityToMilli(text) {
  const match = /^(\d{1,4})(?:\.(\d{1,3}))?$/.exec(String(text ?? "").trim());
  if (!match) return null;
  const milli = Number(match[1]) * 1000 + Number((match[2] || "").padEnd(3, "0"));
  return milli > 0 && milli <= 1_000_000 ? milli : null;
}

export function daysSince(iso) {
  return Math.max(0, Math.floor((Date.now() - Date.parse(iso)) / 86_400_000));
}

/** `t` is the Display Language translator. */
export function timeAgo(iso, t) {
  const seconds = Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 1000));
  if (seconds < 60) return t("time.now");
  if (seconds < 3600) return t("time.minutes", { n: Math.floor(seconds / 60) });
  if (seconds < 86_400) return t("time.hours", { n: Math.floor(seconds / 3600) });
  const days = Math.floor(seconds / 86_400);
  return days === 1 ? t("time.yesterday") : t("time.days", { n: days });
}

export function digitsOnly(text) {
  return String(text ?? "").replace(/\D/g, "");
}

/** Accept 10-digit Indian mobiles (optionally +91 / 0 prefixed). */
export function validMobile(text) {
  const digits = digitsOnly(text).replace(/^(91|0)(?=\d{10}$)/, "");
  return /^[6-9]\d{9}$/.test(digits) ? digits : null;
}
