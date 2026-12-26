import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api, rupees, session } from "../api";
import type { Order, Thread } from "../types";
import { Bill, useCart } from "./Bill";
import { Conversation } from "./Conversation";
import { GroupPanel } from "./GroupPanel";
import { ProfileDialog } from "./ProfileDialog";
import { Tracker } from "./Tracker";
import { useChat } from "./useChat";

const FINISHED = ["DELIVERED", "CANCELLED"];

export function Home() {
  const [placedId, setPlacedId] = useState<string>();
  const [showProfile, setShowProfile] = useState(false);
  const [showBill, setShowBill] = useState(false); // phones only; wide screens always show it
  const chat = useChat(setPlacedId);
  const { data: cart } = useCart();
  const { data: threads = [] } = useQuery({ queryKey: ["threads"], queryFn: () => api<Thread[]>("/chat/threads") });
  // After a reload, pick up an order that is still on its way.
  const { data: orders = [] } = useQuery({ queryKey: ["orders"], queryFn: () => api<Order[]>("/orders") });
  const orderId = placedId ?? orders.find((order) => !FINISHED.includes(order.status))?.order_id;

  // An ordered cart is emptied, so keep showing what was ordered until a new cart or group starts.
  const order = orders.find((order) => order.order_id === orderId && order.status !== "CANCELLED");
  const placed = cart && cart.items.length === 0 && !cart.restaurant_id ? order : undefined;

  function askToCancel(id: string) {
    setShowBill(false); // on a phone, so Genie's question is visible
    chat.send(`Cancel my order ${id}`);
  }

  const headerButton = "rounded-md px-2 py-1.5 font-semibold hover:bg-white/15 sm:px-3";
  return (
    <div className="flex h-dvh flex-col">
      <header className="flex flex-wrap items-center gap-x-1 gap-y-1 bg-leaf px-4 py-2 text-white sm:px-6">
        <span className="mr-auto font-display text-2xl font-bold">Twiggy</span>
        {threads.length > 0 && (
          <select
            className="max-w-24 rounded-md bg-leaf-deep px-2 py-1.5 sm:max-w-56"
            aria-label="Past chats"
            value={chat.threadId ?? ""}
            disabled={chat.busy}
            onChange={(e) => (e.target.value ? chat.open(e.target.value) : chat.reset())}
          >
            <option value="">New chat</option>
            {threads.map((thread) => (
              <option key={thread.id} value={thread.id}>
                {thread.title}
              </option>
            ))}
          </select>
        )}
        <button className={headerButton} onClick={() => setShowProfile(true)}>
          Profile
        </button>
        <button
          className={headerButton}
          onClick={() => api("/auth/logout", "POST").finally(() => (session.token = null))}
        >
          Log out
        </button>
      </header>

      <main className="grid min-h-0 flex-1 grid-rows-[auto_minmax(0,1fr)] lg:grid-cols-[minmax(0,1fr)_24rem] lg:grid-rows-1">
        <Conversation items={chat.items} busy={chat.busy} send={chat.send} />
        <aside className="order-first min-h-0 border-steel-dark lg:order-none lg:overflow-y-auto lg:border-l lg:p-5">
          <button
            className="flex w-full justify-between bg-carbon px-4 py-2 font-semibold lg:hidden"
            aria-expanded={showBill}
            onClick={() => setShowBill(!showBill)}
          >
            <span>{showBill ? "Hide bill and group order" : "Show bill and group order"}</span>
            <span className="tabular-nums">{rupees(placed?.total ?? cart?.total ?? 0)}</span>
          </button>
          <div className={`max-h-[55dvh] space-y-5 overflow-y-auto p-4 lg:block lg:max-h-none lg:overflow-visible lg:p-0 ${showBill ? "" : "hidden"}`}>
            <Bill placed={placed} />
            <GroupPanel hasCart={!!cart?.items.length} busy={chat.busy} />
            {orderId && <Tracker key={orderId} orderId={orderId} busy={chat.busy} onCancel={askToCancel} />}
          </div>
        </aside>
      </main>
      {showProfile && <ProfileDialog onClose={() => setShowProfile(false)} />}
    </div>
  );
}
