import { api } from "./api.js";

export const MAX_SECONDS = 15;

let audioContext;

/** Short Web Audio chimes: rising on start, falling on end. */
export function chime(kind) {
  try {
    audioContext ??= new (window.AudioContext || window.webkitAudioContext)();
    if (audioContext.state === "suspended") audioContext.resume();
    const notes = kind === "start" ? [660, 990] : [880, 520];
    notes.forEach((frequency, index) => {
      const oscillator = audioContext.createOscillator();
      const gain = audioContext.createGain();
      const at = audioContext.currentTime + index * 0.12;
      oscillator.type = "sine";
      oscillator.frequency.value = frequency;
      gain.gain.setValueAtTime(0.0001, at);
      gain.gain.exponentialRampToValueAtTime(0.2, at + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.11);
      oscillator.connect(gain).connect(audioContext.destination);
      oscillator.start(at);
      oscillator.stop(at + 0.12);
    });
  } catch {
    /* audio is a nicety; never block the flow */
  }
}

export function recognitionSupported() {
  return Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);
}

export function recordingSupported() {
  return Boolean(navigator.mediaDevices?.getUserMedia && window.MediaRecorder);
}

/** Browser speech-to-text (demo mode). Resolves {transcript, confidence} or null. */
export function listenOnce({ lang = "hi-IN", maxMs = MAX_SECONDS * 1000 } = {}) {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const recognition = new Recognition();
  recognition.lang = lang;
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;
  recognition.continuous = false;
  let heard = null;
  let timer;
  const promise = new Promise((resolve, reject) => {
    recognition.onresult = (event) => {
      const alternative = event.results[0][0];
      // Some browsers report 0 when they do not compute confidence.
      heard = { transcript: alternative.transcript, confidence: alternative.confidence || 0.9 };
    };
    recognition.onerror = (event) => {
      if (["no-speech", "aborted"].includes(event.error)) resolve(null);
      else reject(new Error(event.error === "not-allowed" ? "Mic ki permission nahi mili" : "Mic error"));
    };
    recognition.onend = () => {
      clearTimeout(timer);
      resolve(heard);
    };
  });
  recognition.start();
  timer = setTimeout(() => recognition.stop(), maxMs);
  return { promise, stop: () => recognition.stop() };
}

/** Raw mic capture (live Sarvam mode). Resolves {blob, durationMs}. */
export async function recordAudio({ maxMs = MAX_SECONDS * 1000 } = {}) {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const recorder = new MediaRecorder(stream);
  const chunks = [];
  const started = performance.now();
  let timer;
  const promise = new Promise((resolve) => {
    recorder.ondataavailable = (event) => event.data.size && chunks.push(event.data);
    recorder.onstop = () => {
      clearTimeout(timer);
      stream.getTracks().forEach((track) => track.stop());
      resolve({
        blob: new Blob(chunks, { type: recorder.mimeType || "audio/webm" }),
        durationMs: Math.min(Math.round(performance.now() - started), maxMs),
      });
    };
  });
  recorder.start();
  timer = setTimeout(() => recorder.state !== "inactive" && recorder.stop(), maxMs);
  return { promise, stop: () => recorder.state !== "inactive" && recorder.stop() };
}

/** Speak a prompt: Sarvam TTS when live, otherwise browser SpeechSynthesis. */
export async function speak(text, { lang = "hi-IN", live = false } = {}) {
  if (!text) return;
  if (live) {
    try {
      const result = await api("/api/voice/speak", { method: "POST", body: { text, language: lang } });
      if (result.audio_base64) {
        await new Audio(`data:${result.content_type};base64,${result.audio_base64}`).play();
        return;
      }
    } catch {
      /* fall through to the browser voice */
    }
  }
  const synth = window.speechSynthesis;
  if (!synth) return;
  synth.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = lang;
  const voice = synth.getVoices().find((v) => v.lang === lang);
  if (voice) utterance.voice = voice;
  synth.speak(utterance);
}
