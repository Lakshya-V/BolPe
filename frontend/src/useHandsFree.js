import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorText } from "./api.js";
import { chime, listenOnce, recognitionSupported, speakText } from "./voice.js";

export const MIN_REPLY_CONFIDENCE = 0.5; // below this a spoken "haan" / "yes" is not trusted
const REPLY_WINDOW_MS = 8000;

/**
 * Ask aloud, then listen once. Spoken replies use the browser's recognition, which stops by
 * itself when the speaker pauses and costs no API calls.
 *
 * `handle(heard)` gets {transcript, confidence}, or null if nothing was heard. A newer `ask`,
 * `stop()` (typing or tapping) or closing the pop-up makes any late reply count for nothing.
 */
export function useHandsFree({ speech, notify }) {
  const [ear, setEar] = useState("off"); // off | speaking | listening | waiting
  const generation = useRef(0);
  const talking = useRef(null);
  const capture = useRef(null);
  const last = useRef(null);
  const latest = useRef({ speech, notify });
  latest.current = { speech, notify };

  const stop = useCallback(() => {
    generation.current += 1;
    talking.current?.cancel();
    talking.current = null;
    capture.current?.abort();
    capture.current = null;
    setEar("off");
  }, []);

  const listen = useCallback(async (turn, handle, lang) => {
    const stale = () => turn !== generation.current;
    try {
      chime("start");
      capture.current = listenOnce({ lang, maxMs: REPLY_WINDOW_MS });
      setEar("listening");
      const heard = await capture.current.promise;
      if (stale()) return;
      capture.current = null;
      setEar("waiting");
      await handle(heard, stale);
    } catch (error) {
      if (stale()) return;
      setEar("waiting");
      latest.current.notify(errorText(error), "warn");
    }
  }, []);

  const ask = useCallback((prompt, handle, { listenLang = "hi-IN" } = {}) => {
    stop();
    const turn = generation.current;
    last.current = { handle, listenLang };
    const utterance = speakText(prompt, latest.current.speech);
    talking.current = utterance;
    if (!recognitionSupported()) return;
    setEar("speaking");
    utterance.done.then((finished) => {
      if (finished && turn === generation.current) listen(turn, handle, listenLang);
    });
  }, [listen, stop]);

  /** The mic button: listen again for the same question, without repeating it. */
  const listenAgain = useCallback(() => {
    if (!last.current || !recognitionSupported()) return;
    stop();
    listen(generation.current, last.current.handle, last.current.listenLang);
  }, [listen, stop]);

  useEffect(() => stop, [stop]);

  return { ear, ask, listenAgain, stop };
}

/**
 * Classify a heard reply: the top guess first, then the browser's other guesses, and take the
 * first clear "confirm" / "cancel". Returns { decision, transcript }.
 */
export async function classifyHeard(heard) {
  const guesses = [...new Set([heard.transcript, ...(heard.alternatives ?? [])].filter(Boolean))];
  for (const guess of guesses) {
    const decision = await classifyReply(guess);
    if (decision !== "unclear") return { decision, transcript: guess };
  }
  return { decision: "unclear", transcript: heard.transcript };
}

/** "confirm" | "cancel" | "unclear", classified by the server, which writes nothing. */
export async function classifyReply(text) {
  // "Yes." / "OK!" -> "yes" / "ok"; the server also normalizes, so this only tidies the request.
  const tidy = text.trim().toLowerCase().replace(/[.!?,।]+$/u, "").trim();
  const { decision } = await api("/api/voice/confirm-reply", { method: "POST", body: { text: tidy } });
  return decision;
}
