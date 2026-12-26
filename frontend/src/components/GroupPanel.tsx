import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api, rupees } from "../api";
import type { Cart, Group } from "../types";

interface Props {
  hasCart: boolean;
  busy: boolean; // Genie is answering, and may be placing the order
}

/** The host's side of a group order, under the bill. */
export function GroupPanel({ hasCart, busy }: Props) {
  const queryClient = useQueryClient();
  const { data: group } = useQuery({
    queryKey: ["group"],
    queryFn: () => api<Group | null>("/group"),
    refetchInterval: (query) => (query.state.data?.status === "OPEN" ? 4000 : false),
  });

  // Placing the order ends the group.
  useEffect(() => {
    if (!busy) queryClient.invalidateQueries({ queryKey: ["group"] });
  }, [busy, queryClient]);

  // `group` only changes identity when its content does, so this follows friends' changes.
  useEffect(() => {
    if (group) queryClient.invalidateQueries({ queryKey: ["cart"] });
  }, [group, queryClient]);

  const show = (next: Group | null) => queryClient.setQueryData(["group"], next);
  const start = useMutation({ mutationFn: () => api<Group>("/group", "POST"), onSuccess: show });
  const close = useMutation({ mutationFn: () => api<Group>("/group/close", "POST"), onSuccess: show });
  const stop = useMutation({
    mutationFn: () => api<Cart>("/group", "DELETE"),
    onSuccess: (cart) => {
      queryClient.setQueryData(["cart"], cart);
      show(null);
    },
  });
  const problem = start.error ?? stop.error ?? close.error;
  const alert = problem && (
    <p role="alert" className="mt-2 font-semibold text-chilli">
      {problem.message}
    </p>
  );

  if (!group) {
    if (!hasCart) return null;
    return (
      <section className="rounded-xl bg-white p-5">
        <h2 className="text-xl font-bold">Ordering together?</h2>
        <p className="text-soft">Friends can add their own dishes from this restaurant. Only you can place the order.</p>
        <button
          className="quiet mt-3 border-[1.5px] border-leaf text-leaf"
          disabled={start.isPending}
          onClick={() => start.mutate()}
        >
          Invite friends
        </button>
        {alert}
      </section>
    );
  }

  const open = group.status === "OPEN";
  return (
    <section className="rounded-xl bg-white p-5" aria-label="Group order">
      <h2 className="text-xl font-bold">Group order from {group.restaurant_name}</h2>
      {open && <ShareLink group={group} />}
      <ul className="mt-3 space-y-2" aria-live="polite">
        {group.people.map((person, index) => (
          <li key={index}>
            <p className="flex justify-between gap-3 font-semibold">
              <span className="min-w-0 break-words">{person.name}</span>
              <span className="tabular-nums">{rupees(person.total)}</span>
            </p>
            <p className="text-soft">
              {person.items.map((item) => `${item.quantity} × ${item.name}`).join(", ") || (open ? "Still choosing" : "Nothing added")}
            </p>
          </li>
        ))}
      </ul>
      {open && group.people.length === 0 && <p className="text-soft">Nobody has joined yet.</p>}
      <p className="mt-3 text-soft">
        {open
          ? "Friends' dishes go straight onto your bill. Tell Genie \"order it\" when everyone is done."
          : "The link is closed, so nobody can change their dishes. Tell Genie \"order it\" when you're ready."}
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        {open && (
          <button
            className="quiet border-[1.5px] border-leaf text-leaf"
            disabled={close.isPending}
            onClick={() => close.mutate()}
          >
            Close the link
          </button>
        )}
        <button className="quiet text-chilli" disabled={stop.isPending} onClick={() => stop.mutate()}>
          Remove friends' dishes
        </button>
      </div>
      {alert}
    </section>
  );
}

function ShareLink({ group }: { group: Group }) {
  const [copied, setCopied] = useState(false);
  const link = `${location.origin}/?group=${group.group_id}`;

  async function share() {
    if (navigator.share) {
      await navigator.share({ title: `Order with me from ${group.restaurant_name}`, url: link }).catch(() => {});
      return;
    }
    await navigator.clipboard.writeText(link).then(() => setCopied(true), () => {});
  }

  return (
    <div className="mt-2 flex gap-2">
      <input
        className="field min-w-0 text-sm"
        aria-label="Link for friends"
        readOnly
        value={link}
        onFocus={(e) => e.target.select()}
      />
      <button className="quiet shrink-0 border-[1.5px] border-leaf text-leaf" onClick={share}>
        {copied ? "Copied" : "Share"}
      </button>
    </div>
  );
}
