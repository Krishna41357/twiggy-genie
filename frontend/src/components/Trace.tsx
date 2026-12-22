import type { ToolStep } from "../types";

const LABELS: Record<string, [string, string]> = {
  search_restaurants: ["Searching restaurants", "Searched restaurants"],
  get_menu: ["Reading the menu", "Read the menu"],
  add_to_cart: ["Adding to the cart", "Added to the cart"],
  update_cart_item: ["Changing the cart", "Changed the cart"],
  view_cart: ["Checking the cart", "Checked the cart"],
  preview_order: ["Preparing the preview", "Prepared the preview"],
  place_order: ["Placing the order", "Placed the order"],
  track_order: ["Checking the order", "Checked the order"],
  cancel_order: ["Cancelling the order", "Cancelled the order"],
};

/** Not a failure: the server is asking for the second yes. */
const isPause = (step: ToolStep) => step.code === "HIGH_VALUE_CONFIRMATION_REQUIRED";

function describe(step: ToolStep) {
  const [doing, done] = LABELS[step.name] ?? [step.name, step.name];
  if (step.ok === undefined) return doing;
  if (step.ok) return done;
  if (isPause(step)) return "Paused to ask again: large order";
  return `${doing}: blocked`;
}

export function Trace({ step }: { step: ToolStep }) {
  const failed = step.ok === false && !isPause(step);
  return (
    <details className={`text-[0.95rem] ${failed ? "text-chilli" : "text-soft"}`}>
      <summary className={`w-fit rounded px-1 ${step.ok === undefined ? "working" : ""}`}>
        {describe(step)}
        {failed && step.note ? `. ${step.note}` : ""}
      </summary>
      <dl className="mt-1 ml-5 grid grid-cols-[auto_1fr] gap-x-4 rounded-md bg-white/70 px-3 py-2 text-sm break-words text-ink">
        <dt>Tool</dt>
        <dd>{step.name}</dd>
        {Object.entries(step.arguments).map(([name, value]) => (
          <div key={name} className="contents">
            <dt>{name}</dt>
            <dd className="min-w-0">{typeof value === "string" ? value : JSON.stringify(value)}</dd>
          </div>
        ))}
        {step.code && (
          <>
            <dt>Result</dt>
            <dd>
              {step.code} in {step.ms} ms
            </dd>
          </>
        )}
      </dl>
    </details>
  );
}
