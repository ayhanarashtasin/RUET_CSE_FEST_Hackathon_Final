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
export function Badge({ value }: { value?: string | null }) {
  if (!value) return null;
  const clean = value.trim().toLowerCase();
  const text = clean.replaceAll("_", " ");
  return (
    <span className={"badge " + clean.replace(/[^a-z_]/g, "")}>
      {text.charAt(0).toUpperCase() + text.slice(1)}
    </span>
  );
}

const LABELS: Record<string, string> = {
  REQUEST_FREEZE: "Freeze request",
  CONFIRM_FREEZE: "Confirm freeze",
  RELEASE_FREEZE: "Release freeze",
  WATCH_ACCOUNT: "Watch account",
  ASK_CALLER: "Ask caller",
  SEND_CODE: "Send verification code",
  ESCALATE: "Manager approval",
  LIST_REQUESTS: "Check bank requests",
  CHECK_PERSON: "Authority check",
  JUDGE_CLAIM: "Claim assessment",
  JUDGE_ACCOUNT: "Account assessment",
  BANK_REPORT: "Bank report",
  BANK_JOINED: "Bank connected",
  RUN_STARTED: "Run started",
  RUN_ENDED: "Run ended",
  RULE_CHANGE: "Rule update",
  CALLER_UPDATE: "Caller update",
  TRANSFER_SEEN: "Transfer observed",
  ACTION_RESULT: "Action result",
  RELEASE_REFUSED: "Release refused",
  RECOVERED: "Funds protected",
  PARTIAL: "Partially protected",
  LOST: "Not recoverable",
  REJECTED: "Refused",
  DUPLICATE: "Duplicate report",
  RELEASED: "Freeze released",
  TEMPORARY: "Temporary",
  PERMANENT: "Permanent",
  STATEMENT: "Caller statement",
  FILE: "Attachment",
  APPROVAL: "Manager approval",
};

export function humanize(value?: string | null): string {
  if (!value) return "";
  const trimmed = value.trim();
  if (LABELS[trimmed]) return LABELS[trimmed];
  if (/^[A-Z][A-Z0-9_]+$/.test(trimmed)) {
    const s = trimmed.toLowerCase().replaceAll("_", " ");
    return s.charAt(0).toUpperCase() + s.slice(1);
  }
  return trimmed;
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
export const money = (n: number | null | undefined) =>
  n == null || Number.isNaN(n) ? "—" : "৳" + n.toLocaleString("en-US");
export const usd = (n: number | null | undefined) =>
  n == null || Number.isNaN(n) ? "—" : "$" + n.toFixed(6);
export const stamp = (value?: string | null) => {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("en-GB", {
    timeZone: "Asia/Dhaka",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
};
export const datePart = (value?: string | null) => {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString("en-GB", {
    timeZone: "Asia/Dhaka",
    day: "numeric",
    month: "short",
  });
};
export const timePart = (value?: string | null) => {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString("en-GB", {
    timeZone: "Asia/Dhaka",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
};
