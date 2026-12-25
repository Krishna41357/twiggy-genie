import { useEffect, useRef } from "react";

import { type Language, LANGUAGES, type Voice } from "./useVoice";

const RINGS = 4;
const LAG = 7; // frames before a sound reaches the next ring

/** Full-screen listening view. Nothing is sent until the user presses Send. */
export function VoiceOverlay({ voice, send }: { voice: Voice; send: (text: string) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const text = voice.text.trim();

  useEffect(() => dialog.current?.showModal(), []);

  function submit() {
    dialog.current?.close();
    send(text);
  }

  return (
    <dialog
      ref={dialog}
      onClose={voice.close}
      aria-label="Speak to Genie"
      className="voice fixed inset-0 m-0 h-dvh max-h-none w-screen max-w-none overflow-hidden bg-leaf-deep text-white"
    >
      <div className="mx-auto flex h-full max-w-2xl flex-col items-center justify-between gap-6 px-6 py-8">
        <div className="flex flex-col items-center gap-4">
          <div role="group" aria-label="Language you speak" className="flex gap-1 rounded-full bg-white/10 p-1">
            {(Object.keys(LANGUAGES) as Language[]).map((language) => (
              <button
                key={language}
                type="button"
                aria-pressed={voice.language === language}
                className="rounded-full px-4 py-1.5 font-semibold aria-pressed:bg-white aria-pressed:text-leaf-deep"
                onClick={() => voice.choose(language)}
              >
                {LANGUAGES[language]}
              </button>
            ))}
          </div>
          <p role="status" className="text-xl font-semibold">
            {voice.listening ? "Listening" : text ? "Check your message, then send it" : "Not listening"}
          </p>
        </div>
        <div className="relative grid size-28 shrink-0 place-items-center">
          {voice.listening && <Ripples heard={voice.text} />}
          <button
            type="button"
            autoFocus
            className="relative grid size-28 place-items-center rounded-full bg-turmeric text-leaf-deep"
            aria-label={voice.listening ? "Stop listening" : text ? "Add more" : "Speak again"}
            onClick={voice.listening ? voice.finish : voice.listen}
          >
            <Microphone className="size-12" />
          </button>
        </div>
        <div className="relative w-full">
          <textarea
            className="h-32 w-full resize-none bg-transparent text-center font-display text-3xl leading-tight placeholder:text-white/60"
            aria-label="Your message"
            placeholder={voice.language === "hi-IN" ? "बोलिए, क्या खाना है?" : "Say what you'd like to eat"}
            readOnly={voice.listening}
            maxLength={1000}
            value={voice.text}
            onChange={(e) => voice.setText(e.target.value)}
          />
          <p role="alert" className="min-h-7 text-center text-turmeric">
            {voice.problem}
          </p>
          <div className="mt-4 flex justify-center gap-3">
            <button type="button" className="voice-quiet" onClick={() => dialog.current?.close()}>
              Close
            </button>
            <button type="button" className="primary text-ink" disabled={!text} onClick={submit}>
              Send
            </button>
          </div>
        </div>
      </div>
    </dialog>
  );
}

/** Rings that carry the loudness of the voice outwards, like a drop in water. */
function Ripples({ heard }: { heard: string }) {
  const rings = useRef<HTMLDivElement>(null);
  const push = useRef(0);

  // Each new word also makes a wave, for devices where the loudness can't be measured.
  useEffect(() => {
    if (heard) push.current = 0.7;
  }, [heard]);

  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let frame = 0;
    let level = 0;
    let meter: Awaited<ReturnType<typeof openMeter>>;
    let closed = false;
    const past: number[] = Array(RINGS * LAG).fill(0);

    openMeter().then((opened) => {
      if (closed) opened?.close();
      else meter = opened;
    });

    function draw() {
      push.current *= 0.93;
      const loud = Math.max(meter?.read() ?? 0, push.current);
      level += (loud - level) * (loud > level ? 0.4 : 0.12); // rise fast, settle slowly
      past.unshift(level);
      past.pop();
      Array.from(rings.current?.children ?? []).forEach((ring, i) => {
        const wave = past[i * LAG];
        const { style } = ring as HTMLElement;
        style.transform = `scale(${1.15 + i * 0.4 + wave * (0.5 + i * 0.35)})`;
        style.opacity = String((0.1 + wave * 0.6) * (1 - i / (RINGS + 1)));
      });
      frame = requestAnimationFrame(draw);
    }
    draw();

    return () => {
      closed = true;
      cancelAnimationFrame(frame);
      meter?.close();
    };
  }, []);

  return (
    <div ref={rings} className="pointer-events-none absolute inset-0" aria-hidden="true">
      {Array.from({ length: RINGS }, (_, i) => (
        <span
          key={i}
          className="absolute inset-0 rounded-full bg-turmeric"
          style={{ transform: `scale(${1.15 + i * 0.4})`, opacity: 0.1 }}
        />
      ))}
    </div>
  );
}

/** Read the microphone's loudness, 0 to 1. The sound is measured here and never stored or sent. */
async function openMeter() {
  // Phones let one listener use the microphone at a time, and speech recognition needs it more.
  if (!matchMedia("(pointer: fine)").matches || !navigator.mediaDevices) return;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const context = new AudioContext();
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    context.createMediaStreamSource(stream).connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    return {
      read() {
        analyser.getFloatTimeDomainData(samples);
        const rms = Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length);
        return Math.min(1, Math.max(0, rms - 0.01) * 8);
      },
      close() {
        stream.getTracks().forEach((track) => track.stop());
        void context.close();
      },
    };
  } catch {
    return; // speech recognition reports a blocked microphone itself
  }
}

export function Microphone({ className = "size-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor" />
      <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
    </svg>
  );
}
