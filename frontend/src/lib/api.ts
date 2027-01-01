import { useEffect, useState } from "react";

export type User = {
  id: number;
  email: string;
  bank_id: string;
  role: "officer" | "admin";
  status: string;
  bank_status: string;
};
export const session = "golden-hour";
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const token = sessionStorage.getItem(session);
  const response = await fetch("/api/" + path, {
    method,
    cache: "no-store",
    headers: {
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    if (token && token === sessionStorage.getItem(session)) {
      if (response.status === 401) {
        window.dispatchEvent(new Event("access-change"));
      } else if (response.status === 403 && !path.startsWith("auth/")) {
        window.dispatchEvent(new Event("access-recheck"));
      }
    }
    const error = await response.json().catch(() => null);
    const detail =
      typeof error?.detail === "string"
        ? error.detail
        : Array.isArray(error?.detail) && typeof error.detail[0]?.msg === "string"
          ? error.detail[0].msg
          : "Request failed. Check your input and try again.";
    throw new Error(detail);
  }
  return response.json();
}

export function useRecords<T>(path: string, interval = 15000) {
  const [record, set] = useState<{ path: string; data: T }>();
  const [receivedAt, received] = useState(0);
  const [error, fail] = useState("");
  const [revision, bump] = useState(0);
  useEffect(() => {
    let live = true;
    let timer: number;
    async function load() {
      try {
        const data = await api<T>(path);
        if (live) {
          received(performance.now());
          set({ path, data });
          fail("");
        }
      } catch (e) {
        if (live) {
          fail((e as Error).message);
          set((prev) => (prev?.path === path ? prev : undefined));
        }
      }
      if (live && interval) timer = window.setTimeout(load, interval);
    }
    load();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [path, revision, interval]);
  return {
    data: record?.path === path ? record.data : undefined,
    error,
    receivedAt,
    refresh: () => bump((n) => n + 1),
  };
}
