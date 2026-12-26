import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { api, rupees } from "../api";
import type { Diet, GroupDish, GroupView } from "../types";
import { FoodMark } from "./FoodMark";
import { DietFields } from "./ProfileFields";

/** What a friend sees after opening a group order link. No account needed. */
export function GroupPage({ id }: { id: string }) {
  const storageKey = `twiggy-group-${id}`;
  const [memberKey, setMemberKey] = useState(() => localStorage.getItem(storageKey));
  const path = `/join/${encodeURIComponent(id)}`;
  const headers: Record<string, string> = memberKey ? { "X-Group-Key": memberKey } : {};
  const { data: view, error } = useQuery({
    queryKey: ["join", id, memberKey],
    queryFn: () => api<GroupView>(path, "GET", undefined, headers),
    refetchInterval: (query) => (query.state.data?.group.status === "OPEN" ? 5000 : false),
  });

  function joined(key: string) {
    localStorage.setItem(storageKey, key);
    setMemberKey(key);
  }

  return (
    <div className="min-h-dvh">
      <header className="bg-leaf px-4 py-2 text-white sm:px-6">
        <span className="font-display text-2xl font-bold">Twiggy</span>
      </header>
      <main className="mx-auto max-w-2xl px-4 py-6">
        {error && !view && (
          <p role="alert" className="font-semibold text-chilli">
            {error.message}
          </p>
        )}
        {view && (
          <>
            <h1 className="text-3xl font-bold">Group order from {view.group.restaurant_name}</h1>
            {view.group.status !== "OPEN" ? (
              <p className="mt-2 text-lg">
                {view.group.status === "CLOSED"
                  ? "This group order is closed. The person who invited you is ordering."
                  : "This group order has ended."}
              </p>
            ) : view.my_name ? (
              <Menu view={view} path={path} headers={headers} queryKey={["join", id, memberKey]} />
            ) : (
              <Join path={path} onJoined={joined} />
            )}
            <Everyone view={view} />
          </>
        )}
      </main>
    </div>
  );
}

function Join({ path, onJoined }: { path: string; onJoined: (key: string) => void }) {
  const [name, setName] = useState("");
  const [eats, setEats] = useState<{ diet: Diet; allergens: string[] }>({ diet: "veg", allergens: [] });
  const [other, setOther] = useState("");
  const join = useMutation({
    mutationFn: () => {
      const more = other.split(",").map((allergy) => allergy.trim()).filter(Boolean);
      const allergens = [...eats.allergens, ...more];
      return api<{ member_key: string }>(path, "POST", { name, diet: eats.diet, allergens });
    },
    onSuccess: (result) => onJoined(result.member_key),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    join.mutate();
  }

  return (
    <form onSubmit={submit} className="mt-4 space-y-4">
      <p>Pick your own dishes. The person who invited you places the order. Everyone in the group sees your name and dishes, but not your allergies.</p>
      <label className="block font-semibold">
        Your name
        <input
          className="field mt-1 font-normal"
          required
          maxLength={20}
          autoComplete="given-name"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <DietFields value={eats} onChange={(change) => setEats({ ...eats, ...change })} />
      <label className="block font-semibold">
        Other allergies
        <input
          className="field mt-1 font-normal"
          maxLength={100}
          placeholder="sesame, mustard"
          value={other}
          onChange={(e) => setOther(e.target.value)}
        />
      </label>
      {join.error && (
        <p role="alert" className="font-semibold text-chilli">
          {join.error.message}
        </p>
      )}
      <button className="primary" disabled={join.isPending}>
        See the menu
      </button>
    </form>
  );
}

interface MenuProps {
  view: GroupView;
  path: string;
  headers: Record<string, string>;
  queryKey: unknown[];
}

function Menu({ view, path, headers, queryKey }: MenuProps) {
  const queryClient = useQueryClient();
  const change = useMutation({
    mutationFn: ({ dish, quantity }: { dish: GroupDish; quantity: number }) =>
      api<GroupView>(`${path}/items/${dish.dish_id}`, "PUT", { quantity }, headers),
    onMutate: () => queryClient.cancelQueries({ queryKey }), // an older refresh must not undo this
    onSuccess: (next) => queryClient.setQueryData(queryKey, next),
  });
  const step = "grid size-9 place-items-center rounded-md border border-steel-dark text-lg font-bold hover:bg-steel";
  return (
    <>
      <p className="mt-1 text-soft">Hi {view.my_name}, your choices are saved as you tap.</p>
      {view.warning && <p className="mt-2 font-semibold text-chilli">{view.warning}</p>}
      {change.error && (
        <p role="alert" className="mt-2 font-semibold text-chilli">
          {change.error.message}
        </p>
      )}
      <ul className="mt-4 divide-y divide-steel-dark rounded-xl bg-white px-4">
        {view.dishes.map((dish) => (
          <li key={dish.dish_id} className="flex items-center justify-between gap-3 py-3">
            <div className={`min-w-0 ${dish.allowed ? "" : "text-soft"}`}>
              <p className="flex items-center gap-2 font-semibold">
                <FoodMark diet={dish.veg_type === "egg" ? "eggetarian" : dish.veg_type} />
                {dish.name}
              </p>
              <p className="text-soft">{dish.allowed ? rupees(dish.price) : dish.blocked_reason}</p>
            </div>
            {dish.allowed && (
              <div className="flex shrink-0 items-center gap-2">
                {dish.quantity > 0 && (
                  <>
                    <button
                      className={step}
                      disabled={change.isPending}
                      aria-label={`One less ${dish.name}`}
                      onClick={() => change.mutate({ dish, quantity: dish.quantity - 1 })}
                    >
                      −
                    </button>
                    <span className="min-w-5 text-center tabular-nums">{dish.quantity}</span>
                  </>
                )}
                <button
                  className={step}
                  disabled={change.isPending}
                  aria-label={dish.quantity ? `One more ${dish.name}` : `Add ${dish.name}`}
                  onClick={() => change.mutate({ dish, quantity: dish.quantity + 1 })}
                >
                  +
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

function Everyone({ view }: { view: GroupView }) {
  const people = view.group.people.filter((person) => person.items.length > 0);
  if (people.length === 0) return null;
  return (
    <section className="bill mt-6 px-5 pt-5 pb-8">
      <h2 className="text-2xl font-bold">Added by the group</h2>
      <ul className="mt-2">
        {people.map((person, index) => (
          <li key={index} className="border-b border-dashed border-carbon-line py-2">
            <p className="flex justify-between gap-3 font-semibold">
              <span className="min-w-0 break-words">{person.name}</span>
              <span className="tabular-nums">{rupees(person.total)}</span>
            </p>
            <p>{person.items.map((item) => `${item.quantity} × ${item.name}`).join(", ")}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
