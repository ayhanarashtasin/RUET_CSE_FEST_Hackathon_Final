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
};
export function Access() {
  const state = useRecords<Entry[]>("admin/people");
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  async function change(row: Entry) {
    wait(true);
    fail("");
    try {
      await api("admin/people/" + row.id, "PATCH", {
        status: row.status === "approved" ? "suspended" : "approved",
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
      <Heading title="People" refresh={state.refresh}>
        Each officer needs individual approval and an approved bank.
      </Heading>
      {error && <p role="alert">{error}</p>}
      <section className="panel">
        <h2>
          Bank officers ·{" "}
          {state.data.filter((r) => r.status === "pending").length} pending
        </h2>
        {!state.data.length && <Empty>No officer requests yet.</Empty>}
        {state.data.map((row) => (
          <div key={row.id} className="row">
            <div className="grow min-w-0">
              <strong>{row.email}</strong>
              <p>
                {row.bank_id} · Bank {row.bank_status} · Registered{" "}
                {stamp(row.created_at)}
              </p>
            </div>
            <Badge value={row.status} />
            <button
              disabled={busy}
              className={row.status === "approved" ? "danger" : "primary"}
              onClick={() => change(row)}
            >
              {row.status === "approved" ? "Suspend" : "Approve"}
            </button>
          </div>
        ))}
      </section>
    </>
  );
}
