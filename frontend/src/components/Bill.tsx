import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, rupees } from "../api";
import type { Cart, CartLine, Order } from "../types";
import { AddedBy } from "./AddedBy";

export const useCart = () => useQuery({ queryKey: ["cart"], queryFn: () => api<Cart>("/cart") });

/** The cart or, once it has been ordered and emptied, what was ordered. */
export function Bill({ placed }: { placed?: Order }) {
  const { data: cart } = useCart();
  if (!cart) return null;
  if (placed) return <PlacedBill order={placed} />;
  if (cart.items.length === 0) {
    return (
      <div className="bill px-5 pt-5 pb-8">
        <h2 className="text-2xl font-bold">Your bill</h2>
        <p className="mt-1">Nothing here yet. Tell Genie what you want and it fills up.</p>
      </div>
    );
  }
  return (
    <div className="bill px-5 pt-5 pb-8">
      <h2 className="text-2xl font-bold">{cart.restaurant_name}</h2>
      <ul className="mt-3">
        {cart.items.map((line) => (
          <Line key={`${line.dish_id} ${line.added_by ?? ""}`} line={line} shared={cart.items.some((i) => i.added_by)} />
        ))}
      </ul>
      <p className="mt-3 flex items-baseline justify-between font-display text-3xl font-bold">
        <span>Total</span>
        <span className="tabular-nums">{rupees(cart.total)}</span>
      </p>
      <p>Arrives about {cart.eta_minutes} minutes after you order</p>
      {cart.over_budget && (
        <p className="mt-1 font-semibold text-chilli">
          {rupees(cart.total - cart.budget)} over your usual {rupees(cart.budget)}
        </p>
      )}
    </div>
  );
}

function PlacedBill({ order }: { order: Order }) {
  const shared = order.items.some((item) => item.added_by);
  return (
    <div className="bill px-5 pt-5 pb-8">
      <p className="font-semibold text-leaf">Order placed</p>
      <h2 className="text-2xl font-bold">{order.restaurant_name}</h2>
      <ul className="mt-3">
        {order.items.map((line) => (
          <li
            key={`${line.dish_id} ${line.added_by ?? ""}`}
            className="flex justify-between gap-3 border-b border-dashed border-carbon-line py-2"
          >
            <span>
              {line.quantity} × {line.name} {shared && <AddedBy name={line.added_by} />}
            </span>
            <span className="tabular-nums">{rupees(line.line_total)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 flex items-baseline justify-between font-display text-3xl font-bold">
        <span>Total</span>
        <span className="tabular-nums">{rupees(order.total)}</span>
      </p>
      <p>The next dish you add starts a new bill.</p>
    </div>
  );
}

function Line({ line, shared }: { line: CartLine; shared: boolean }) {
  const queryClient = useQueryClient();
  const change = useMutation({
    mutationFn: (quantity: number) => api<Cart>(`/cart/items/${line.dish_id}`, "PUT", { quantity }),
    onSuccess: (cart) => queryClient.setQueryData(["cart"], cart),
  });
  const remove = useMutation({
    mutationFn: () =>
      api<Cart>(`/group/items/${line.dish_id}?name=${encodeURIComponent(line.added_by!)}`, "DELETE"),
    onSuccess: (cart) => {
      queryClient.setQueryData(["cart"], cart);
      queryClient.invalidateQueries({ queryKey: ["group"] });
    },
  });
  const step = "grid size-8 place-items-center rounded-md border border-carbon-line text-lg font-bold hover:bg-white";
  return (
    <li className="border-b border-dashed border-carbon-line py-2">
      <div className="flex justify-between gap-3">
        <span>
          {line.name} {shared && <AddedBy name={line.added_by} />}
        </span>
        <span className="tabular-nums">{rupees(line.line_total)}</span>
      </div>
      {line.added_by ? (
        <div className="mt-1 flex items-center gap-2">
          <span className="tabular-nums">{line.quantity} ×</span>
          <button
            className="rounded-md border border-carbon-line px-2 py-0.5 font-semibold hover:bg-white"
            disabled={remove.isPending}
            onClick={() => remove.mutate()}
            aria-label={`Remove ${line.added_by}'s ${line.name}`}
          >
            Remove
          </button>
          {remove.error && <span className="text-sm text-chilli">{remove.error.message}</span>}
        </div>
      ) : (
        <div className="mt-1 flex items-center gap-2">
          <button
            className={step}
            disabled={change.isPending}
            onClick={() => change.mutate(line.quantity - 1)}
            aria-label={line.quantity === 1 ? `Remove ${line.name}` : `One less ${line.name}`}
          >
            −
          </button>
          <span className="min-w-5 text-center tabular-nums">{line.quantity}</span>
          <button
            className={step}
            disabled={change.isPending}
            onClick={() => change.mutate(line.quantity + 1)}
            aria-label={`One more ${line.name}`}
          >
            +
          </button>
          {change.error && <span className="text-sm text-chilli">{change.error.message}</span>}
        </div>
      )}
    </li>
  );
}
