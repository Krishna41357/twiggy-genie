/** Who a dish is for, in a group order. */
export function AddedBy({ name }: { name?: string | null }) {
  return (
    <span className="rounded-full bg-leaf px-2 py-0.5 align-middle text-xs font-semibold whitespace-nowrap text-white">
      {name || "You"}
    </span>
  );
}
