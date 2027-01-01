import { Sunrise, Inbox, RefreshCw } from "lucide-react";
import type { ReactNode } from "react";

export function Brand() {
  return (
    <div className="brand">
      <span>
        <Sunrise size={25} strokeWidth={2.2} />
      </span>
      Golden Hour
    </div>
  );
}
export function Badge({ value }: { value: string }) {
  return (
    <span className={"badge " + value.toLowerCase().replace(/[^a-z_]/g, "")}>
      {value.replaceAll("_", " ")}
    </span>
  );
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="empty">
      <Inbox size={28} />
      {children}
    </div>
  );
}
export function Loading({
  error,
  refresh,
}: {
  error: string;
  refresh: () => void;
}) {
  return (
    <div role="status" className="empty">
      {error || "Loading records…"}
      {error && <button onClick={refresh}>Try again</button>}
    </div>
  );
}
export function Heading({
  title,
  children,
  refresh,
}: {
  title: string;
  children: ReactNode;
  refresh: () => void;
}) {
  return (
    <div className="heading">
      <div>
        <h1>{title}</h1>
        <p>{children}</p>
      </div>
      <button onClick={refresh} aria-label="Refresh records">
        <RefreshCw size={16} />
        <span className="hidden sm:inline">Refresh</span>
      </button>
    </div>
  );
}
export const money = (n: number | null) =>
  n == null ? "—" : "৳" + n.toLocaleString("en-US");
export const usd = (n: number) => "$" + n.toFixed(6);
export const stamp = (value?: string | null) =>
  value
    ? new Date(value).toLocaleString("en-GB", {
        timeZone: "Asia/Dhaka",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
      })
    : "—";
