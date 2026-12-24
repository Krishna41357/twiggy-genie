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

export type Voice = ReturnType<typeof useVoice>;

/** Speech to text, and text to speech. It never sends anything: the caller decides what to do with `text`. */
export function useVoice() {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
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
    const before = text.trim(); // speaking again adds to what is there
    const session = new Recognizer();
    session.lang = LANGUAGE;
    session.interimResults = true;
    session.onresult = ({ results }) => {
      const heard = Array.from(results, (result) => result[0].transcript).join("").trim();
      setText(before ? `${before} ${heard}` : heard);
    };
    session.onerror = ({ error }) => {
      if (error !== "aborted") setProblem(PROBLEMS[error] ?? "I couldn't hear that. Try again, or type instead.");
    };
    session.onend = () => {
      if (recognition.current === session) setListening(false);
    };
    recognition.current = session;
    session.start();
    setListening(true);
  }

  function close() {
    const session = recognition.current;
    recognition.current = undefined;
    if (session) session.onresult = () => {}; // words still on their way are no longer wanted
    session?.abort();
    setListening(false);
    setOpen(false);
    setText("");
  }

  function speak(reply: string) {
    if (!window.speechSynthesis || !reply) return;
    const utterance = new SpeechSynthesisUtterance(speakable(reply));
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
    open,
    text,
    setText,
    listening,
    speaking,
    problem,
    start: () => {
      setOpen(true);
      listen();
    },
    listen,
    close,
    finish: () => recognition.current?.stop(),
    speak,
    quiet,
  };
}
