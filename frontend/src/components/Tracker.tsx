import { useMutation } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api, rupees, stream } from "../api";
import type { Order, OrderStatus } from "../types";

const STAGES: [OrderStatus, string][] = [
  ["PLACED", "Placed"],
  ["ACCEPTED", "Accepted by the restaurant"],
  ["PREPARING", "In the kitchen"],
  ["OUT_FOR_DELIVERY", "On the way"],
  ["DELIVERED", "Delivered"],
];

/** Follows one order live. The server pushes each status change. */
export function Tracker({ orderId }: { orderId: string }) {
  const [order, setOrder] = useState<Order>();
  const [asking, setAsking] = useState(false);
  const cancel = useMutation({
    mutationFn: () => api<Order>(`/orders/${orderId}/cancel`, "POST", {}),
    onSuccess: setOrder,
  });

  useEffect(() => {
    const controller = new AbortController();
    async function follow() {
      while (!controller.signal.aborted) {
        try {
          for await (const event of stream<{ order: Order }>(`/orders/${orderId}/events`, { signal: controller.signal })) {
            setOrder(event.order);
          }
          return; // the server ends the stream when the order is finished
        } catch {
          await new Promise((resolve) => setTimeout(resolve, 3000));
        }
      }
    }
    follow();
    return () => controller.abort();
  }, [orderId]);

  if (!order) return null;
  const reached = STAGES.findIndex(([status]) => status === order.status);
  return (
    <section className="rounded-xl bg-white p-5" aria-label="Your order">
      <h2 className="text-xl font-bold">Order from {order.restaurant_name}</h2>
      <p className="text-soft">
        {order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")} for {rupees(order.total)}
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
      {order.can_cancel && !asking && (
        <button className="quiet mt-3 -ml-3 text-chilli" onClick={() => setAsking(true)}>
          Cancel order
        </button>
      )}
      {order.can_cancel && asking && (
        <div className="mt-3">
          <p>Cancel this order? This can't be undone.</p>
          <div className="mt-1 flex gap-2">
            <button
              className="quiet border-[1.5px] border-chilli text-chilli"
              disabled={cancel.isPending}
              onClick={() => cancel.mutate()}
            >
              Yes, cancel order
            </button>
            <button className="quiet" onClick={() => setAsking(false)}>
              Keep order
            </button>
          </div>
        </div>
      )}
      {cancel.error && <p className="text-chilli">{cancel.error.message}</p>}
    </section>
  );
}
