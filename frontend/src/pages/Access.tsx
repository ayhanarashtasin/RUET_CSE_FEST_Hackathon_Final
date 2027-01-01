import { useState } from "react";
import { api, useRecords } from "../lib/api";
import { Heading, Loading, Empty, Badge, stamp } from "../ui";

type Entry = {
  id?: number;
  email?: string;
  bank_id: string;
  status: string;
  bank_status?: string;
  created_at?: string;
  approved?: number;
  pending?: number;
  suspended?: number;
};
export function Access({ banks = false }: { banks?: boolean }) {
  const path = banks ? "admin/banks" : "admin/people";
  const state = useRecords<Entry[]>(path);
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  async function change(row: Entry, status: "approved" | "suspended") {
    wait(true);
    fail("");
    try {
      await api(path + "/" + (banks ? row.bank_id : row.id), "PATCH", {
        status,
      });
      state.refresh();
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  if (!state.data) return <Loading {...state} />;
  return (
    <>
      <Heading title={banks ? "Banks" : "People"} refresh={state.refresh}>
        {banks
          ? "Suspending portal access leaves City connections and investigations running."
          : "Each officer needs individual approval and an approved bank."}
      </Heading>
      {error && <p role="alert">{error}</p>}
      <section className="panel">
        <h2>
          {banks ? "Bank access" : "Bank officers"} ·{" "}
          {state.data.filter((r) => r.status === "pending").length} pending
        </h2>
        {!state.data.length && (
          <Empty>
            {banks ? "No banks configured yet." : "No officer requests yet."}
          </Empty>
        )}
        {state.data.map((row) => (
          <div key={row.id || row.bank_id} className="row">
            <div className="grow min-w-0">
              <strong>{banks ? row.bank_id : row.email}</strong>
              {banks ? (
                <p>
                  Officers · {row.pending} pending · {row.approved} approved ·{" "}
                  {row.suspended} suspended
                </p>
              ) : (
                <p>
                  {row.bank_id} ·{" "}
                  <span
                    className={
                      row.bank_status !== "approved" ? "warn" : undefined
                    }
                  >
                    Bank {row.bank_status}
                  </span>{" "}
                  · Registered {stamp(row.created_at)}
                </p>
              )}
            </div>
            <Badge value={row.status} />
            {row.status !== "suspended" && (
              <button
                disabled={busy}
                className="danger"
                onClick={() => change(row, "suspended")}
              >
                Suspend
              </button>
            )}
            {row.status !== "approved" && (
              <button
                disabled={busy}
                className="primary"
                onClick={() => change(row, "approved")}
              >
                Approve
              </button>
            )}
          </div>
        ))}
      </section>
    </>
  );
}
