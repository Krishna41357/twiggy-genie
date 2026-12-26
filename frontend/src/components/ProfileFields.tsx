import type { Diet, Profile } from "../types";
import { FoodMark } from "./FoodMark";

const DIETS: [Diet, string][] = [
  ["veg", "Vegetarian"],
  ["jain", "Jain"],
  ["eggetarian", "Vegetarian plus egg"],
  ["nonveg", "Everything"],
];
const ALLERGENS = ["peanut", "tree_nut", "dairy", "gluten", "egg", "soy", "shellfish"];
const CITIES = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];

export const EMPTY_PROFILE: Profile = {
  diet: "veg",
  allergens: [],
  city: "Bengaluru",
  address: "",
  default_budget: 500,
};

type Eats = Pick<Profile, "diet" | "allergens">;

export function DietFields({ value, onChange }: { value: Eats; onChange: (change: Partial<Eats>) => void }) {
  const choice =
    "flex items-center gap-2 rounded-md border-[1.5px] border-steel-dark bg-white px-3 py-1.5 has-checked:border-leaf has-checked:bg-leaf has-checked:text-white has-focus-visible:outline-3 has-focus-visible:outline-turmeric";
  return (
    <>
      <fieldset>
        <legend className="mb-1 font-semibold">I eat</legend>
        <div className="flex flex-wrap gap-2">
          {DIETS.map(([diet, label]) => (
            <label key={diet} className={choice}>
              <input
                type="radio"
                name="diet"
                className="sr-only"
                checked={value.diet === diet}
                onChange={() => onChange({ diet })}
              />
              <FoodMark diet={diet} />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="mb-1 font-semibold">I'm allergic to</legend>
        <div className="flex flex-wrap gap-2">
          {ALLERGENS.map((allergen) => (
            <label key={allergen} className={choice}>
              <input
                type="checkbox"
                className="sr-only"
                checked={value.allergens.includes(allergen)}
                onChange={(e) =>
                  onChange({
                    allergens: e.target.checked
                      ? [...value.allergens, allergen]
                      : value.allergens.filter((a) => a !== allergen),
                  })
                }
              />
              {allergen.replace("_", " ")}
            </label>
          ))}
        </div>
      </fieldset>
    </>
  );
}

export function ProfileFields({ value, onChange }: { value: Profile; onChange: (p: Profile) => void }) {
  const set = (change: Partial<Profile>) => onChange({ ...value, ...change });
  return (
    <div className="space-y-4">
      <DietFields value={value} onChange={set} />
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="font-semibold">
          City
          <select className="field mt-1 font-normal" value={value.city} onChange={(e) => set({ city: e.target.value })}>
            {CITIES.map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
        </label>
        <label className="font-semibold">
          Usual budget (₹)
          <input
            className="field mt-1 font-normal"
            type="number"
            min={1}
            max={100000}
            required
            value={value.default_budget || ""}
            onChange={(e) => set({ default_budget: e.target.valueAsNumber || 0 })}
          />
        </label>
      </div>
      <label className="block font-semibold">
        Delivery address
        <input
          className="field mt-1 font-normal"
          maxLength={300}
          autoComplete="street-address"
          value={value.address ?? ""}
          onChange={(e) => set({ address: e.target.value })}
        />
      </label>
    </div>
  );
}

/** New city, so the old coordinates no longer apply; the server uses the city centre. */
export function toRequest(profile: Profile, saved?: Profile) {
  const { diet, city, address, default_budget } = profile;
  const moved = !saved || saved.city !== city;
  return {
    diet,
    city,
    address,
    default_budget,
    allergens: [...profile.allergens, ...(profile.other_allergens ?? [])],
    lat: moved ? null : saved.lat,
    lng: moved ? null : saved.lng,
  };
}
