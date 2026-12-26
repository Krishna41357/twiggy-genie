import { useQuery } from "@tanstack/react-query";

import { api, rupees } from "../api";
import type { DishLabel, Suggestions as Data } from "../types";

const MOMENTS: Record<DishLabel, string> = {
  breakfast: "breakfast",
  lunch: "lunch",
  snacks: "an evening snack",
  dinner: "dinner",
  late_night: "a late-night bite",
  rainy: "rainy weather",
  hot: "hot weather",
  cold: "cold weather",
};

// Shown when there is nothing to suggest, so a new user still sees how to ask.
const IDEAS = [
  "Something spicy under ₹300 in 30 minutes",
  "A light lunch for two",
  "Kuch meetha chahiye, under ₹150",
];

const bubble = "rounded-2xl rounded-br-sm bg-white px-4 py-2 text-left hover:bg-turmeric";

/** Dishes for this time and weather. Shown only before the first message of a chat. */
export function Suggestions({ send }: { send: (text: string) => void }) {
  const { data, isPending } = useQuery({
    queryKey: ["suggestions"],
    queryFn: () => api<Data>("/suggestions"),
  });
  if (isPending) return null;
  if (!data?.dishes.length) {
    return (
      <div className="mt-5 flex flex-col items-start gap-2">
        {IDEAS.map((idea) => (
          <button key={idea} className={bubble} onClick={() => send(idea)}>
            {idea}
          </button>
        ))}
      </div>
    );
  }
  return (
    <section className="mt-6" aria-labelledby="suggestions-title">
      <h2 id="suggestions-title" className="text-xl font-bold">
        Right now in {data.city}
      </h2>
      {data.feels_like !== null && (
        <p className="text-soft">
          Feels like {data.feels_like}°C{data.weather === "rainy" && ", with rain"}.{" "}
          <a className="underline" href="https://open-meteo.com/" target="_blank" rel="noreferrer">
            Weather data by Open-Meteo.com
          </a>
        </p>
      )}
      <ul className="mt-3 flex flex-col items-start gap-2">
        {data.dishes.map((dish) => (
          <li key={dish.dish_id}>
            <button className={bubble} onClick={() => send(`Order ${dish.name} from ${dish.restaurant_name}`)}>
              <span className="block font-bold">
                {dish.name}, {rupees(dish.price)}
              </span>
              <span className="block">
                {dish.restaurant_name}, about {dish.eta_minutes} minutes
              </span>
              <span className="block text-sm text-soft">
                {dish.suits.length > 0
                  ? `Good for ${dish.suits.map((label) => MOMENTS[label]).join(" and ")}`
                  : `Rated ${dish.rating}`}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
