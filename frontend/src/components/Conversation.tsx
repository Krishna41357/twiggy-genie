import { type FormEvent, useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";

import { rupees } from "../api";
import type { Card, Item, Preview } from "../types";
import { Trace } from "./Trace";
import { useVoice } from "./useVoice";

const IDEAS = [
  "Something spicy under ₹300 in 30 minutes",
  "A light lunch for two",
  "Kuch meetha chahiye, under ₹150",
];

interface Props {
  items: Item[];
  busy: boolean;
  send: (text: string) => void;
}

export function Conversation({ items, busy, send }: Props) {
  const [draft, setDraft] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const end = useRef<HTMLDivElement>(null);

  const readAloud = useRef(false); // the last message was spoken, so speak the answer too
  const voice = useVoice((text, done) => {
    setDraft(done ? "" : text);
    if (!done) return;
    readAloud.current = true;
    send(text);
  });

  useEffect(() => {
    if (busy || !readAloud.current) return;
    readAloud.current = false;
    const reply = items.slice(items.findLastIndex((item) => item.type === "user") + 1);
    voice.speak(reply.map((item) => (item.type === "tool" ? "" : item.text)).filter(Boolean).join("\n"));
  }, [busy]);

  // Braces matter: scrollIntoView can return a promise, which React would take for a cleanup.
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [items, busy]);

  function submit(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || busy) return;
    setDraft("");
    voice.quiet();
    send(text);
  }

  const lastItem = items.at(-1);
  const waiting = busy && (lastItem?.type === "user" || (lastItem?.type === "tool" && lastItem.ok !== undefined));

  return (
    <section className="flex min-h-0 flex-col" aria-label="Chat with Genie">
      <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-8">
        <div className="mx-auto flex max-w-2xl flex-col gap-3" aria-live="polite">
          {items.length === 0 && (
            <div className="py-10">
              <h1 className="text-4xl font-bold">What would you like to eat?</h1>
              <div className="mt-5 flex flex-col items-start gap-2">
                {IDEAS.map((idea) => (
                  <button
                    key={idea}
                    className="rounded-2xl rounded-br-sm bg-white px-4 py-2 text-left hover:bg-turmeric"
                    onClick={() => send(idea)}
                  >
                    {idea}
                  </button>
                ))}
              </div>
            </div>
          )}
          {items.map((item, index) => (
            <Row
              key={index}
              item={item}
              active={!busy && index === items.length - 1}
              send={send}
              edit={() => input.current?.focus()}
            />
          ))}
          {waiting && <p className="working text-soft">Genie is thinking</p>}
          <div ref={end} />
        </div>
      </div>
      <form onSubmit={submit} className="border-t border-steel-dark bg-white px-4 py-3 sm:px-8">
        <div className="mx-auto flex max-w-2xl gap-2">
          <input
            ref={input}
            className="field"
            aria-label="Message Genie"
            placeholder={voice.listening ? "Listening" : "Ask for a dish, a cuisine or a change"}
            readOnly={voice.listening}
            maxLength={1000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            autoFocus
          />
          {voice.supported && (
            <button
              type="button"
              className={`grid w-11 shrink-0 place-items-center rounded-md border-[1.5px] ${voice.listening ? "working border-chilli bg-chilli text-white" : "border-leaf text-leaf"} disabled:opacity-50`}
              aria-label={voice.listening ? "Stop listening" : "Speak to Genie"}
              disabled={busy}
              onClick={voice.listening ? voice.finish : voice.listen}
            >
              <Microphone />
            </button>
          )}
          <button className="primary" disabled={busy || voice.listening || !draft.trim()}>
            Send
          </button>
        </div>
        {(voice.speaking || voice.problem) && (
          <div className="mx-auto mt-2 max-w-2xl">
            {voice.speaking ? (
              <button type="button" className="quiet -ml-3" onClick={voice.quiet}>
                Stop reading aloud
              </button>
            ) : (
              <p role="alert" className="text-chilli">
                {voice.problem}
              </p>
            )}
          </div>
        )}
      </form>
    </section>
  );
}

function Microphone() {
  return (
    <svg viewBox="0 0 24 24" className="size-6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor" />
      <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
    </svg>
  );
}

interface RowProps {
  item: Item;
  active: boolean; // the newest item, so its buttons still mean something
  send: (text: string) => void;
  edit: () => void;
}

function Row({ item, active, send, edit }: RowProps) {
  if (item.type === "tool") return <Trace step={item} />;
  if (item.type === "user") {
    return (
      <p className="max-w-[85%] self-end rounded-2xl rounded-br-sm bg-leaf px-4 py-2 whitespace-pre-wrap text-white">
        {item.text}
      </p>
    );
  }
  if (item.type === "error") {
    return (
      <p role="alert" className="font-semibold text-chilli">
        {item.text}
      </p>
    );
  }
  if (item.card?.kind === "preview") {
    return <PreviewCard preview={item.card.preview} active={active} send={send} edit={edit} />;
  }
  return (
    <div className="max-w-[85%] self-start">
      <div className="prose rounded-2xl rounded-bl-sm bg-white px-4 py-2">
        <Markdown>{item.text}</Markdown>
      </div>
      {item.card && active && <Choices card={item.card} send={send} />}
    </div>
  );
}

function Choices({ card, send }: { card: Card; send: (text: string) => void }) {
  if (card.kind === "question" && card.options.length > 0) {
    return (
      <div className="mt-2 flex flex-wrap gap-2">
        {card.options.map((option) => (
          <button key={option} className="quiet border-[1.5px] border-leaf bg-white" onClick={() => send(option)}>
            {option}
          </button>
        ))}
      </div>
    );
  }
  if (card.kind === "high_value") {
    return (
      <div className="mt-2 flex gap-2">
        <button className="primary" onClick={() => send("Yes")}>
          Yes, order for {rupees(card.total)}
        </button>
        <button className="quiet" onClick={() => send("No")}>
          Don't order
        </button>
      </div>
    );
  }
  if (card.kind === "cancel") {
    return (
      <div className="mt-2 flex gap-2">
        <button className="quiet border-[1.5px] border-chilli bg-white text-chilli" onClick={() => send("Yes")}>
          Yes, cancel order
        </button>
        <button className="quiet" onClick={() => send("No")}>
          Keep order
        </button>
      </div>
    );
  }
  return null;
}

function PreviewCard({ preview, active, send, edit }: { preview: Preview } & Omit<RowProps, "item">) {
  const { cart } = preview;
  return (
    <article className="max-w-md rounded-xl border-2 border-leaf bg-white p-4">
      <h2 className="text-xl font-bold">Order from {cart.restaurant_name}?</h2>
      <ul className="mt-2">
        {cart.items.map((line) => (
          <li key={line.dish_id} className="flex justify-between gap-4">
            <span>
              {line.quantity} × {line.name}
            </span>
            <span className="tabular-nums">{rupees(line.line_total)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-2 flex justify-between border-t border-steel-dark pt-2 text-lg font-bold">
        <span>Total</span>
        <span className="tabular-nums">{rupees(cart.total)}</span>
      </p>
      <p className="text-soft">
        About {cart.eta_minutes} minutes to {preview.delivery_address}
      </p>
      {preview.warnings.map((warning) => (
        <p key={warning} className="mt-2 font-semibold text-chilli">
          {warning}
        </p>
      ))}
      {active && (
        <div className="mt-3 flex gap-2">
          <button className="primary" onClick={() => send("Yes")}>
            Yes, place order
          </button>
          <button className="quiet" onClick={edit}>
            Change something
          </button>
        </div>
      )}
    </article>
  );
}
