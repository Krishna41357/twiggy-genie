import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, rupees } from "../api";
import type { Cart, CartLine } from "../types";

export const useCart = () => useQuery({ queryKey: ["cart"], queryFn: () => api<Cart>("/cart") });

export function Bill() {
  const { data: cart } = useCart();
  if (!cart) return null;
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
          <Line key={line.dish_id} line={line} />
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

function Line({ line }: { line: CartLine }) {
  const queryClient = useQueryClient();
  const change = useMutation({
    mutationFn: (quantity: number) => api<Cart>(`/cart/items/${line.dish_id}`, "PUT", { quantity }),
    onSuccess: (cart) => queryClient.setQueryData(["cart"], cart),
  });
  const step = "grid size-8 place-items-center rounded-md border border-carbon-line text-lg font-bold hover:bg-white";
  return (
    <li className="border-b border-dashed border-carbon-line py-2">
      <div className="flex justify-between gap-3">
        <span>{line.name}</span>
        <span className="tabular-nums">{rupees(line.line_total)}</span>
      </div>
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
    </li>
  );
}
