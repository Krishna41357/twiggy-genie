export type Diet = "veg" | "jain" | "eggetarian" | "nonveg";

export interface Profile {
  diet: Diet;
  allergens: string[];
  other_allergens?: string[];
  city: string;
  address: string | null;
  default_budget: number;
  lat?: number | null;
  lng?: number | null;
}

export interface CartLine {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  added_by?: string | null; // a friend in a group order; empty means the user
}

export interface Cart {
  restaurant_id: string | null;
  restaurant_name: string | null;
  items: CartLine[];
  total: number;
  eta_minutes: number | null;
  budget: number;
  over_budget: boolean;
}

export interface Preview {
  confirmation_id: string;
  expires_at: string;
  cart: Cart;
  delivery_address: string;
  warnings: string[];
}

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface Order {
  order_id: string;
  status: OrderStatus;
  restaurant_name: string;
  items: CartLine[];
  total: number;
  eta_minutes: number;
  placed_at: string;
  can_cancel: boolean;
  cancel_seconds_left: number | null;
}

export type Card =
  | { kind: "preview"; preview: Preview }
  | { kind: "high_value"; total: number }
  | { kind: "question"; options: string[] }
  | { kind: "cancel"; order: Order }
  | { kind: "order"; order: Order };

export interface ToolStep {
  type: "tool";
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  ok?: boolean;
  code?: string;
  ms?: number;
  note?: string | null;
}

export type Item =
  | { type: "user"; text: string }
  | { type: "genie"; text: string; card?: Card | null }
  | { type: "error"; text: string }
  | ToolStep;

export type ChatEvent =
  | { type: "thread"; id: string; title: string }
  | { type: "token"; text: string }
  | { type: "message"; text: string; card: Card | null }
  | { type: "tool_start"; id: string; name: string; arguments: Record<string, unknown> }
  | { type: "tool_end"; id: string; ok: boolean; code: string; ms: number; note: string | null }
  | { type: "cart"; cart: Cart }
  | { type: "error"; text: string }
  | { type: "done"; ms: number; input_tokens: number; output_tokens: number; cost_usd: number };

export interface Thread {
  id: string;
  title: string;
  created_at: string;
}

export interface Usual {
  restaurant_id: string;
  restaurant_name: string;
  items: CartLine[];
  total: number;
  times_ordered: number;
  problem: string | null;
}

export interface Group {
  group_id: string;
  restaurant_name: string;
  status: "OPEN" | "CLOSED" | "CANCELLED";
  people: { name: string; items: CartLine[]; total: number }[];
  total: number;
}

export interface GroupDish {
  dish_id: string;
  name: string;
  veg_type: "veg" | "egg" | "nonveg";
  spice_level: number;
  price: number;
  allowed: boolean;
  blocked_reason: string | null;
  quantity: number;
}

export interface GroupView {
  group: Group;
  my_name: string | null;
  dishes: GroupDish[];
  warning: string | null;
}

export type DishLabel = "breakfast" | "lunch" | "snacks" | "dinner" | "late_night" | "rainy" | "hot" | "cold";

export interface Suggestions {
  city: string;
  weather: "rainy" | "hot" | "cold" | null;
  feels_like: number | null; // null when the weather is unknown
  dishes: {
    dish_id: string;
    name: string;
    restaurant_name: string;
    price: number;
    rating: number;
    eta_minutes: number;
    suits: DishLabel[]; // empty means it is only a well-rated safe dish
  }[];
}
