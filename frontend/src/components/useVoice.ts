import { useEffect, useRef, useState } from "react";

// The browser's own speech recognition. TypeScript has no types for it yet.
interface Recognition {
  lang: string;
  interimResults: boolean;
  onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void;
  onerror: (event: { error: string }) => void;
  onend: () => void;
  start: () => void;
  abort: () => void;
  stop: () => void;
}
type Browser = { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };

const { SpeechRecognition, webkitSpeechRecognition } = window as Browser;
const Recognizer = SpeechRecognition ?? webkitSpeechRecognition;

// Indian English writes Hinglish in Latin letters, which Genie's yes/no and price checks can read.
const LANGUAGE = "en-IN";

const PROBLEMS: Record<string, string> = {
  "not-allowed": "Your browser is blocking the microphone. Allow it for this site, or type instead.",
  "audio-capture": "No microphone was found. You can type instead.",
  "no-speech": "I didn't hear anything. Press the microphone and try again.",
  network: "Speech recognition needs the internet. Try again, or type instead.",
};

/** Turn a chat reply into something that sounds right when read out. */
function speakable(text: string) {
  return text
    .replace(/₹\s?([\d,]*\d)/g, "$1 rupees")
    .replace(/×/g, "")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/^\s*[-*]\s+/gm, "")
    .replace(/[*_#`]/g, "");
}

export function useVoice(onHeard: (text: string, done: boolean) => void) {
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [problem, setProblem] = useState<string>();
  const recognition = useRef<Recognition>(undefined);

  function quiet() {
    window.speechSynthesis?.cancel();
    setSpeaking(false);
    setProblem(undefined);
  }

  function listen() {
    if (!Recognizer) return;
    quiet(); // or it would hear Genie's own "Shall I place it?"
    let heard = "";
    const session = new Recognizer();
    session.lang = LANGUAGE;
    session.interimResults = true;
    session.onresult = ({ results }) => {
      heard = Array.from(results, (result) => result[0].transcript).join("").trim();
      onHeard(heard, false);
    };
    session.onerror = ({ error }) => {
      heard = "";
      if (error !== "aborted") setProblem(PROBLEMS[error] ?? "I couldn't hear that. Try again, or type instead.");
    };
    session.onend = () => {
      setListening(false);
      if (heard) onHeard(heard, true);
    };
    recognition.current = session;
    session.start();
    setListening(true);
  }

  function speak(text: string) {
    if (!window.speechSynthesis || !text) return;
    const utterance = new SpeechSynthesisUtterance(speakable(text));
    utterance.lang = LANGUAGE;
    utterance.onend = utterance.onerror = () => setSpeaking(false);
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    setSpeaking(true);
  }

  useEffect(
    () => () => {
      recognition.current?.abort();
      window.speechSynthesis?.cancel();
    },
    [],
  );

  return {
    supported: Boolean(Recognizer),
    listening,
    speaking,
    problem,
    listen,
    finish: () => recognition.current?.stop(),
    speak,
    quiet,
  };
}
