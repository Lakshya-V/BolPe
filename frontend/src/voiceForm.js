/** Reading spoken answers into form fields, and the questions asked aloud. */
import { validMobile } from "./format.js";

/** Spoken questions follow the voice reply language: Hinglish, or English for English and Tamil. */
export function spokenPrompts(replyLanguage) {
  return replyLanguage === "hi-IN"
    ? {
      name: "Customer ka naam boliye",
      phone: "Mobile number boliye ya Skip boliye",
      save: "Save karein?",
      again: "Samajh nahi aaya, dobara boliye.",
      saved: (name) => `${name} ko jod diya`,
    }
    : {
      name: "Say the customer's name",
      phone: "Say the mobile number, or say Skip",
      save: "Save?",
      again: "Sorry, please say that again.",
      saved: (name) => `${name} added`,
    };
}

export const voiceReplyLanguage = (settings) =>
  (["en-IN", "ta-IN"].includes(settings?.preferred_language) ? "en-IN" : "hi-IN");

const CANCEL = /^(cancel|cancel karo|cancel kar do|band karo|rehne do|रद्द करो|कैंसल|कैंसिल)$/i;
const SKIP = /^(skip|skip karo|skip kar do|chhodo|chodo|chhod do|rehne do number|no number|स्किप|स्किप करो|छोड़ो|छोड़ दो)$/i;
const NO = /^(no|nahi|nahin|nai|नहीं|नही)( (ji|hai))?$/i;

const clean = (text) => String(text ?? "").replace(/[.,!?।]+/g, " ").replace(/\s+/g, " ").trim();

export const saidCancel = (text) => CANCEL.test(clean(text));
export const saidSkip = (text) => SKIP.test(clean(text));
export const saidNo = (text) => NO.test(clean(text));

// A reply that answers a question is not a name.
const NOT_NAMES = new Set(["haan", "han", "yes", "no", "nahi", "ok", "okay", "skip", "save", "cancel",
  "customer", "customers", "naam", "name", "home", "analytics", "settings"]);

/** "Customer ka naam Mahesh Kumar hai" -> "Mahesh Kumar"; null if it isn't a usable name. */
export function spokenName(text) {
  const name = clean(text)
    .replace(/^(?:(?:customer|grahak|unka|unki|mera)\s+)?(?:(?:ka|ke|ki)\s+)?(?:naam|name)(?:\s+(?:hai|is))?\s+/i, "")
    .replace(/\s+(?:hai|ji hai)$/i, "")
    .trim();
  const words = name.split(" ");
  if (name.length < 2 || name.length > 60 || words.length > 5 || /\p{Nd}/u.test(name)) return null;
  if (words.every((word) => NOT_NAMES.has(word.toLowerCase()))) return null;
  return words.map((word) => word.charAt(0).toUpperCase() + word.slice(1)).join(" ");
}

const DIGIT_WORDS = {
  zero: 0, oh: 0, shunya: 0, sifar: 0, one: 1, ek: 1, two: 2, do: 2, three: 3, teen: 3, four: 4, char: 4, chaar: 4,
  five: 5, paanch: 5, panch: 5, six: 6, chhe: 6, chah: 6, seven: 7, saat: 7, eight: 8, aath: 8, nine: 9, nau: 9,
  "शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9,
};
const REPEATS = { double: 2, "डबल": 2, triple: 3, "ट्रिपल": 3 };

/** Digits or digit words ("double nine eight...") -> a valid 10-digit mobile, else null. */
export function spokenPhone(text) {
  const ascii = clean(text).toLowerCase()
    .replace(/[०-९]/g, (d) => String(d.charCodeAt(0) - 0x0966))
    .replace(/[௦-௯]/g, (d) => String(d.charCodeAt(0) - 0x0BE6));
  let digits = "";
  let times = 1;
  for (const word of ascii.split(/[\s+-]+/)) {
    if (word in REPEATS) {
      times = REPEATS[word];
      continue;
    }
    const part = /^\d+$/.test(word) ? word : word in DIGIT_WORDS ? String(DIGIT_WORDS[word]) : "";
    if (!part) continue;
    digits += part[0].repeat(times - 1) + part;
    times = 1;
  }
  return validMobile(digits);
}
