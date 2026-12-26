import type { ReactNode } from "react";
import type { Tone } from "@/lib/format";

const TONES: Record<Tone, string> = {
  good: "bg-green-bg text-green",
  warn: "bg-amber-bg text-amber",
  bad: "bg-red-bg text-red",
  info: "bg-blue-bg text-action",
  quiet: "bg-paper text-muted",
};

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center rounded px-1.5 py-0.5 text-xs font-medium whitespace-nowrap ${TONES[tone]}`}>
      {children}
    </span>
  );
}

/** AWB numbers look like the code on a waybill label. */
export function Awb({ children }: { children: ReactNode }) {
  return <span className="font-mono text-[13px] tracking-tight">{children}</span>;
}

export function ErrorNote({ message }: { message: string }) {
  return (
    <p role="alert" className="rounded border border-red/30 bg-red-bg px-3 py-2 text-sm text-red">
      {message}
    </p>
  );
}

export function Button({
  children,
  onClick,
  variant = "primary",
  disabled,
  type = "button",
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: "primary" | "secondary" | "amber";
  disabled?: boolean;
  type?: "button" | "submit";
}) {
  const styles = {
    primary: "bg-action text-white hover:bg-[#1b37a3]",
    secondary: "border border-line bg-surface text-ink hover:bg-paper",
    amber: "bg-amber text-white hover:bg-[#6f4808]",
  }[variant];
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      className={`rounded px-3 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-50 ${styles}`}
    >
      {children}
    </button>
  );
}