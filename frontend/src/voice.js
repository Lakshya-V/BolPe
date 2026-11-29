import { api } from "./api.js";

export const MAX_SECONDS = 15;
const SILENCE_MS = 2200; // quiet for this long after speech means the shopkeeper has finished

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
  return { promise, stop: () => recognition.stop(), abort: () => recognition.abort() };
}

/**
 * Decides when speech has ended, from one loudness (RMS) sample at a time.
 * It never fires before speech is heard, and the quiet level adapts to the shop's background noise.
 * If the noise never drops, the 15-second limit or a second tap still ends the recording.
 */
export function createSilenceDetector({ silenceMs = SILENCE_MS, ignoreMs = 500 } = {}) {
  let floor = Infinity;
  let loudFrames = 0;
  let started = false;
  let lastVoice = 0;
  return (rms, elapsedMs) => {
    if (elapsedMs < ignoreMs) return false; // the start chime must not count as speech
    floor = Math.min(rms, floor * 1.01);
    const loud = rms > Math.min(0.06, Math.max(0.015, floor * 3));
    loudFrames = loud ? loudFrames + 1 : 0;
    if (loudFrames >= 3) started = true; // a tap or a click is not speech
    if (loud && started) lastVoice = elapsedMs;
    return started && elapsedMs - lastVoice >= silenceMs;
  };
}

/** Calls `onSilence` once the speaker stops. Returns a cleanup. No Web Audio: tap to stop. */
function watchSilence(stream, onSilence) {
  try {
    audioContext ??= new (window.AudioContext || window.webkitAudioContext)();
    if (audioContext.state === "suspended") audioContext.resume();
    const source = audioContext.createMediaStreamSource(stream);
    const analyser = audioContext.createAnalyser();
    analyser.fftSize = 2048;
    source.connect(analyser); // not connected to the speakers
    const samples = new Float32Array(analyser.fftSize);
    const detect = createSilenceDetector();
    const started = performance.now();
    const timer = setInterval(() => {
      analyser.getFloatTimeDomainData(samples);
      let sum = 0;
      for (const value of samples) sum += value * value;
      if (detect(Math.sqrt(sum / samples.length), performance.now() - started)) onSilence();
    }, 100);
    return () => {
      clearInterval(timer);
      source.disconnect();
    };
  } catch {
    return () => {};
  }
}

/** Raw mic capture (live Sarvam mode). Stops on silence, a tap or `maxMs`. Resolves {blob, durationMs}. */
export async function recordAudio({ maxMs = MAX_SECONDS * 1000 } = {}) {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const recorder = new MediaRecorder(stream);
  const chunks = [];
  const started = performance.now();
  let timer;
  let stopWatching = () => {};
  const stop = () => recorder.state !== "inactive" && recorder.stop();
  const promise = new Promise((resolve) => {
    recorder.ondataavailable = (event) => event.data.size && chunks.push(event.data);
    recorder.onstop = () => {
      clearTimeout(timer);
      stopWatching();
      stream.getTracks().forEach((track) => track.stop());
      resolve({
        blob: new Blob(chunks, { type: recorder.mimeType || "audio/webm" }),
        durationMs: Math.min(Math.round(performance.now() - started), maxMs),
      });
    };
  });
  recorder.start();
  timer = setTimeout(stop, maxMs);
  stopWatching = watchSilence(stream, stop);
  return { promise, stop };
}

/** Recognition needs one concrete language; "auto" listens in Hindi, which also catches Hinglish. */
export function recognitionLanguage(settings) {
  const preferred = settings?.preferred_language;
  return preferred && preferred !== "auto" ? preferred : "hi-IN";
}

// The Web Speech API does not expose gender, so match well-known Indian voice names.
const FEMALE_NAMES = /\b(female|heera|neerja|swara|kalpana|veena|lekha|aditi|raveena|priya|ananya|aashi|kavya)\b/i;
const MALE_NAMES = /\b(male|ravi|prabhat|madhur|hemant|rishi|kunal|aarav|rehaan)\b/i;

const voiceLang = (voice) => voice.lang.replace("_", "-").toLowerCase();

function voiceGender(voice) {
  if (FEMALE_NAMES.test(voice.name)) return "female";
  return MALE_NAMES.test(voice.name) ? "male" : null;
}

/** Choose an Indian voice only (en-IN / hi-IN), preferring the requested language, then gender. */
export function pickVoice(voices, lang, gender) {
  const wanted = lang.toLowerCase();
  const other = wanted === "hi-in" ? "en-in" : "hi-in";
  const inLang = (code) => voices.filter((v) => voiceLang(v) === code);
  for (const code of [wanted, other]) {
    const match = inLang(code).find((v) => voiceGender(v) === gender);
    if (match) return { voice: match, genderMatched: true };
  }
  const fallback = inLang(wanted)[0] || inLang(other)[0] || null;
  return { voice: fallback, genderMatched: false };
}

let voicesPromise;

/** Browsers load voices asynchronously; wait once, briefly, so the first sentence uses the right one. */
function loadVoices() {
  const synth = window.speechSynthesis;
  if (!synth) return Promise.resolve([]);
  if (synth.getVoices().length) return Promise.resolve(synth.getVoices());
  voicesPromise ??= new Promise((resolve) => {
    const finish = () => resolve(synth.getVoices());
    synth.addEventListener?.("voiceschanged", finish, { once: true });
    setTimeout(finish, 700);
  }).finally(() => {
    voicesPromise = undefined;
  });
  return voicesPromise;
}

if (typeof window !== "undefined") window.speechSynthesis?.getVoices(); // warm-up the fallback voice

let sequence = 0; // only the newest utterance may be cancelled by its owner
let player = null; // one shared <audio> element, so two clips can never play at once
const FETCH_LIMIT_MS = 9500; // longer than the server's limits: 8 s (Sarvam) and 3 s (neural)

// "Is the app talking right now?" for the on-screen wave. True only while audio is audible.
let speaking = false;
const speakingListeners = new Set();

function setSpeaking(value) {
  if (speaking === value) return;
  speaking = value;
  speakingListeners.forEach((listener) => listener());
}

export const isSpeaking = () => speaking;

export function subscribeSpeaking(listener) {
  speakingListeners.add(listener);
  return () => speakingListeners.delete(listener);
}

/** Pause and rewind any clip, and silence the browser voice. */
function stopPlayback() {
  setSpeaking(false);
  window.speechSynthesis?.cancel();
  if (!player) return;
  player.onended = null;
  player.onerror = null;
  player.onpause = null;
  player.pause();
  try {
    player.currentTime = 0;
  } catch {
    /* nothing loaded yet */
  }
}

/** Stop whatever is being said, e.g. before the microphone opens. */
export function stopSpeaking() {
  sequence += 1;
  stopPlayback();
}

function fetchSpeech(body) {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error("speech timeout")), FETCH_LIMIT_MS);
  });
  return Promise.race([api("/api/voice/speak", { method: "POST", body }), timeout])
    .finally(() => clearTimeout(timer));
}

/**
 * The one way this app speaks: every pop-up, prompt and answer comes through here.
 * The server returns neural audio (Sarvam bulbul when live, edge-tts in demo mode);
 * only if it can't, a browser Indian voice is used.
 * Returns { done, cancel }. `done` resolves true only if speech finished uninterrupted.
 */
export function speakText(text, { lang = "hi-IN", gender = "female" } = {}) {
  const mine = ++sequence;
  stopPlayback(); // never overlap or queue behind an older sentence
  let resolveDone;
  const done = new Promise((resolve) => {
    resolveDone = resolve;
  });
  const stale = () => mine !== sequence;
  const settle = (finished) => {
    if (!stale()) setSpeaking(false); // a newer utterance owns the indicator otherwise
    resolveDone(finished);
  };
  const cancel = () => {
    if (!stale()) stopSpeaking();
    settle(false);
  };

  (async () => {
    if (!text) return settle(true);
    try {
      const result = await fetchSpeech({ text: text.slice(0, 500), language: lang, voice_gender: gender });
      if (stale()) return settle(false);
      if (result.audio_base64) {
        stopPlayback();
        player ??= new Audio();
        player.src = `data:${result.content_type};base64,${result.audio_base64}`;
        player.onended = () => settle(!stale());
        player.onerror = () => settle(!stale()); // never leave the hands-free mic waiting
        player.onpause = () => !player.ended && settle(false);
        await player.play();
        if (stale()) settle(false);
        else if (!player.ended) setSpeaking(true);
        return undefined;
      }
    } catch {
      /* no server audio, or autoplay was blocked: fall through to the browser voice */
    }
    if (stale()) return settle(false);
    stopPlayback();
    const synth = window.speechSynthesis;
    if (!synth) return settle(true);
    // The browser fallback speaks Hinglish with a Hindi voice, everything else in Indian English.
    // Tamil script (the screen-language confirmation) needs a Tamil voice, or none chosen by us.
    const tamil = /[\u0B80-\u0BFF]/.test(text);
    const target = tamil ? "ta-IN" : lang === "hi-IN" ? "hi-IN" : "en-IN";
    const voices = await loadVoices();
    const { voice, genderMatched } = tamil
      ? { voice: voices.find((v) => voiceLang(v) === "ta-in") ?? null, genderMatched: false }
      : pickVoice(voices, target, gender);
    if (stale()) return settle(false);
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = voice ? voice.lang : target;
    if (voice) utterance.voice = voice;
    utterance.rate = 1.05;
    // No voice of that gender installed: nudge the pitch so the toggle is still audible.
    utterance.pitch = genderMatched ? 1 : gender === "male" ? 0.75 : 1.15;
    utterance.onend = () => settle(!stale());
    utterance.onerror = () => settle(false);
    synth.speak(utterance);
    setSpeaking(true);
    // Some browsers never fire onend; don't leave the hands-free flow waiting.
    const watchdog = () => {
      if (stale()) settle(false);
      else if (synth.speaking) setTimeout(watchdog, 500);
      else settle(true);
    };
    setTimeout(watchdog, 2000 + text.length * 90);
    return undefined;
  })().catch(() => settle(false));

  return { done, cancel };
}
