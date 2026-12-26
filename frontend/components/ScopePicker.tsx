"use client";

export type Scope = "all" | "ours" | "eval";

const OPTIONS: { value: Scope; label: string }[] = [
  { value: "all", label: "All shipments" },
  { value: "ours", label: "Our sandbox" },
  { value: "eval", label: "Evaluator chats" },
];

/** Segmented control: which TMS tenant's shipments to show. */
export function ScopePicker({ value, onChange }: { value: Scope; onChange: (scope: Scope) => void }) {
  return (
    <div role="radiogroup" aria-label="Which shipments" className="inline-flex rounded border border-line bg-surface p-0.5">
      {OPTIONS.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={value === option.value}
          onClick={() => onChange(option.value)}
          className={`rounded px-2.5 py-1 text-sm ${value === option.value ? "bg-ink text-white" : "text-muted hover:text-ink"}`}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}