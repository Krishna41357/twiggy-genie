import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, stream } from "../api";
import type { ChatEvent, Item, Order } from "../types";

/** Fold one server event into the list of things on screen. */
function apply(items: Item[], event: ChatEvent): Item[] {
  const last = items.at(-1);
  switch (event.type) {
    case "token":
      return last?.type === "genie" && !last.card
        ? [...items.slice(0, -1), { ...last, text: last.text + event.text }]
        : [...items, { type: "genie", text: event.text }];
    case "message":
      return [...items, { type: "genie", text: event.text, card: event.card }];
    case "tool_start":
      return [...items, { ...event, type: "tool" }];
    case "tool_end":
      return items.map((item) =>
        item.type === "tool" && item.id === event.id ? { ...item, ...event, type: "tool" } : item,
      );
    case "error":
      return [...items, { type: "error", text: event.text }];
    default:
      return items;
  }
}

export function useChat(onOrder: (orderId: string) => void) {
  const queryClient = useQueryClient();
  const [threadId, setThreadId] = useState<string>();
  const [items, setItems] = useState<Item[]>([]);
  const [busy, setBusy] = useState(false);

  async function send(text: string) {
    setBusy(true);
    setItems((now) => [...now, { type: "user", text }]);
    try {
      const body = { message: text, thread_id: threadId };
      for await (const event of stream<ChatEvent>("/chat", { method: "POST", body })) {
        if (event.type === "thread") setThreadId(event.id);
        else if (event.type === "cart") queryClient.setQueryData(["cart"], event.cart);
        else setItems((now) => apply(now, event));
        if (event.type === "message" && event.card?.kind === "order") {
          const { order } = event.card;
          queryClient.setQueryData<Order[]>(["orders"], (old = []) => [order, ...old]);
          onOrder(order.order_id);
        }
      }
    } catch (error) {
      setItems((now) => [...now, { type: "error", text: (error as Error).message }]);
    } finally {
      setBusy(false);
      queryClient.invalidateQueries({ queryKey: ["threads"] });
      queryClient.invalidateQueries({ queryKey: ["usuals"] });
      queryClient.invalidateQueries({ queryKey: ["orders"] }); // one may have been cancelled
    }
  }

  async function open(id: string) {
    const saved = await api<{ items: Item[] }>(`/chat/threads/${id}`);
    setThreadId(id);
    setItems(saved.items);
  }

  function reset() {
    setThreadId(undefined);
    setItems([]);
  }

  return { threadId, items, busy, send, open, reset };
}
