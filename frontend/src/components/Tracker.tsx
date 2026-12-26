import { useEffect, useState } from "react";

import { rupees, stream } from "../api";
import type { Order, OrderStatus } from "../types";

const STAGES: [OrderStatus, string][] = [
  ["PLACED", "Placed"],
  ["ACCEPTED", "Accepted by the restaurant"],
  ["PREPARING", "In the kitchen"],
  ["OUT_FOR_DELIVERY", "On the way"],
  ["DELIVERED", "Delivered"],
];

const FINISHED: OrderStatus[] = ["DELIVERED", "CANCELLED"];
const SILENCE_MS = 20_000; // the server sends something every 8 seconds

interface Props {
  orderId: string;
  busy: boolean; // Genie is still answering
  onCancel: (orderId: string) => void;
}

/** Follows one order live. The server pushes each status change. */
export function Tracker({ orderId, busy, onCancel }: Props) {
  const [order, setOrder] = useState<Order>();

  useEffect(() => {
    let stopped = false;
    let connection = new AbortController();
    async function follow() {
      let finished = false;
      while (!stopped && !finished) {
        connection = new AbortController();
        const { signal } = connection;
        const giveUp = () => connection.abort();
        let timer = setTimeout(giveUp, SILENCE_MS);
        try {
          for await (const event of stream<{ order: Order }>(`/orders/${orderId}/events`, { signal })) {
            clearTimeout(timer);
            timer = setTimeout(giveUp, SILENCE_MS);
            setOrder(event.order);
            finished = FINISHED.includes(event.order.status);
          }
        } catch {
          // Dropped or silent. Connect again below.
        }
        clearTimeout(timer);
        if (!stopped && !finished) await new Promise((resolve) => setTimeout(resolve, 3000));
      }
    }
    follow();
    return () => {
      stopped = true;
      connection.abort();
    };
  }, [orderId]);

  if (!order) return null;
  const reached = STAGES.findIndex(([status]) => status === order.status);
  return (
    <section className="rounded-xl bg-white p-5" aria-label="Your order">
      <h2 className="text-xl font-bold">Order from {order.restaurant_name}</h2>
      <p className="text-soft">
        {order.items.map((i) => `${i.quantity} × ${i.name}${i.added_by ? ` (${i.added_by})` : ""}`).join(", ")} for {rupees(order.total)}
      </p>
      {order.status === "CANCELLED" ? (
        <p className="mt-3 font-semibold text-chilli">Cancelled</p>
      ) : (
        <ol className="mt-3" aria-live="polite">
          {STAGES.map(([status, label], index) => (
            <li
              key={status}
              aria-current={index === reached ? "step" : undefined}
              className={`relative border-l-4 py-1 pl-4 ${index <= reached ? "border-leaf" : "border-steel-dark text-soft"} ${index === reached ? "text-lg font-bold" : ""}`}
            >
              {label}
            </li>
          ))}
        </ol>
      )}
      {order.can_cancel && <CancelButton key={order.status} order={order} busy={busy} onCancel={onCancel} />}
    </section>
  );
}

/** Counts down to when the kitchen starts. Pressing it only asks Genie, who asks for a yes. */
function CancelButton({ order, busy, onCancel }: { order: Order } & Omit<Props, "orderId">) {
  const [left, setLeft] = useState(order.cancel_seconds_left ?? 0);

  useEffect(() => {
    // Measured from arrival, so neither a wrong clock nor a throttled tab makes it drift.
    const ends = performance.now() + (order.cancel_seconds_left ?? 0) * 1000;
    const timer = setInterval(() => setLeft(Math.max(0, Math.ceil((ends - performance.now()) / 1000))), 250);
    return () => clearInterval(timer);
  }, [order]);

  if (left === 0) return <p className="mt-3 text-soft">The kitchen is starting, so it's too late to cancel.</p>;
  return (
    <div className="mt-4 border-t border-steel-dark pt-3">
      <p>
        You can cancel for another{" "}
        <span role="timer" className="font-bold tabular-nums">
          {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}
        </span>
      </p>
      <button
        className="quiet mt-2 border-[1.5px] border-chilli text-chilli"
        disabled={busy}
        onClick={() => onCancel(order.order_id)}
      >
        Cancel order
      </button>
    </div>
  );
}
