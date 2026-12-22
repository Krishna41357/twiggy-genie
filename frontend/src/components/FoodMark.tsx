import type { Diet } from "../types";

const COLOURS: Record<Diet, string> = {
  veg: "#0b7a3b",
  jain: "#0b7a3b",
  eggetarian: "#c98a00",
  nonveg: "#8a2f1b",
};

/** The square mark printed on every packaged food in India. */
export function FoodMark({ diet }: { diet: Diet }) {
  const colour = COLOURS[diet];
  return (
    <svg viewBox="0 0 16 16" className="size-4 shrink-0" aria-hidden="true">
      <rect x="1" y="1" width="14" height="14" rx="1.5" fill="white" stroke={colour} strokeWidth="1.6" />
      {diet === "nonveg" ? (
        <path d="M8 4.2 12 11.4H4Z" fill={colour} />
      ) : (
        <circle cx="8" cy="8" r="3.6" fill={colour} />
      )}
    </svg>
  );
}
