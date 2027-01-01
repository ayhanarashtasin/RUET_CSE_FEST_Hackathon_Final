import { useState, type FormEvent } from "react";
import {
  Search,
  Plus,
  FileText,
  ChevronDown,
  Pencil,
  Trash2,
} from "lucide-react";
import { api, useRecords } from "../lib/api";
import { Heading, Loading, Empty, Badge, stamp } from "../ui";

type Document = {
  id: number;
  doc_id: string;
  bank_id: string;
  title: string;
  language: string;
  effective_from: string;
  supersedes_doc_id: string;
  is_active: boolean;
  is_authorized: boolean;
  withdrawn_at: string;
  source_format: string;
  raw_text: string;
  baseline: boolean;
  city_run_id: string;
  epoch: number;
};
export function Documents({ initial = "" }: { initial?: string }) {
  const state = useRecords<Document[]>("portal/documents", 30000);
  const [query, search] = useState(initial);
  const [source, filter] = useState("All");
  if (!state.data) return <Loading {...state} />;
  const docs = state.data.filter(
    (d) =>
      (source === "All" ||
        (source === "Baseline" ? d.baseline : !d.baseline)) &&
      [d.doc_id, d.bank_id, d.title, d.city_run_id, d.raw_text]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  return (
    <>
      <Heading title="Official documents" refresh={state.refresh}>
        Read-only records from your bank and the City. Updates apply within
        their own run.
      </Heading>
      <section className="panel">
        <div className="tools">
          <div className="filters">
            {["All", "Baseline", "Run updates"].map((s) => (
              <button
                key={s}
                aria-pressed={source === s}
                onClick={() => filter(s)}
              >
                {s}
              </button>
            ))}
          </div>
          <div className="field">
            <Search size={17} />
            <input
              type="search"
              aria-label="Search documents"
              placeholder="Search ID, run or text"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          </div>
        </div>
        {!docs.length && (
          <Empty>
            {state.data.length
              ? "No matching documents."
              : "Official documents will appear after import."}
          </Empty>
        )}
        {docs.map((d) => (
          <details key={d.id}>
            <summary className="row">
              <FileText size={20} />
              <div className="grow">
                <strong>
                  {d.doc_id} · {d.title || d.bank_id}
                </strong>
                <p>
                  {d.bank_id} ·{" "}
                  {d.baseline
                    ? "Baseline"
                    : (d.city_run_id || "Update") + " · Epoch " + d.epoch}{" "}
                  {d.effective_from && " · Effective " + d.effective_from}
                </p>
              </div>
              <Badge
                value={
                  d.withdrawn_at
                    ? "Withdrawn"
                    : !d.is_active
                      ? "Inactive"
                      : d.is_authorized
                        ? "Active"
                        : "Unverified"
                }
              />
              <ChevronDown size={18} />
            </summary>
            <article>
              <small>
                {[
                  d.source_format,
                  d.language,
                  d.supersedes_doc_id && "Replaces " + d.supersedes_doc_id,
                  d.withdrawn_at && "Withdrawn " + stamp(d.withdrawn_at),
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
              <div className="whitespace-pre-wrap max-w-prose leading-7 my-4">
                {d.raw_text || "Document text has not been extracted yet."}
              </div>
            </article>
          </details>
        ))}
      </section>
    </>
  );
}

type Notice = {
  id: number;
  title: string;
  content: string;
  updated_at: string;
};
export function Notices() {
  const state = useRecords<Notice[]>("portal/notices");
  const [editing, edit] = useState<Notice | null>();
  const [remove, confirm] = useState<number>();
  const [error, fail] = useState("");
  const [success, report] = useState("");
  const [busy, wait] = useState(false);
  async function save(e?: FormEvent<HTMLFormElement>) {
    e?.preventDefault();
    const body = e
      ? Object.fromEntries(new FormData(e.currentTarget))
      : undefined;
    const id = e ? editing?.id : remove;
    wait(true);
    fail("");
    report("");
    try {
      await api(
        "portal/notices" + (id ? "/" + id : ""),
        e ? (id ? "PUT" : "POST") : "DELETE",
        body,
      );
      report(
        e ? (id ? "Notice replaced." : "Notice added.") : "Notice removed.",
      );
      edit(undefined);
      confirm(undefined);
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
      <Heading title="Bank notices" refresh={state.refresh}>
        For ordinary customer questions only. Notices cannot authorize a freeze.
      </Heading>
      {error && <p role="alert">{error}</p>}
      {success && (
        <p role="status" className="mb-4">
          {success}
        </p>
      )}
      {editing !== undefined && (
        <form className="panel p-6" onSubmit={save}>
          <h3 className="text-xl font-semibold">
            {editing ? "Replace notice" : "New notice"}
          </h3>
          <label>
            Title
            <input
              name="title"
              required
              maxLength={140}
              defaultValue={editing?.title}
            />
          </label>
          <label>
            Notice text
            <textarea
              name="content"
              required
              maxLength={5000}
              rows={5}
              defaultValue={editing?.content}
            />
          </label>
          <div className="flex flex-wrap gap-3 mt-4">
            <button className="primary" disabled={busy}>
              {editing ? "Save replacement" : "Publish notice"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => edit(undefined)}
            >
              Cancel
            </button>
          </div>
        </form>
      )}
      <section className="panel">
        <div className="row">
          <h3 className="font-semibold text-lg">
            Active notices · {state.data.length}
          </h3>
          <button
            className="primary"
            disabled={editing !== undefined || busy}
            onClick={() => {
              edit(null);
              confirm(undefined);
              report("");
              fail("");
            }}
          >
            <Plus size={18} />
            Add notice
          </button>
        </div>
        {!state.data.length && <Empty>Your bank has no active notices.</Empty>}
        {state.data.map((n) => (
          <article key={n.id}>
            <strong>{n.title}</strong>
            <small>Updated {stamp(n.updated_at)} · Dhaka time</small>
            <p className="whitespace-pre-wrap">{n.content}</p>
            <div className="flex flex-wrap gap-3 mt-4 items-center">
              {remove === n.id ? (
                <>
                  <span>Remove this notice?</span>
                  <button
                    disabled={busy}
                    className="danger"
                    onClick={() => save()}
                  >
                    Confirm removal
                  </button>
                  <button disabled={busy} onClick={() => confirm(undefined)}>
                    Cancel
                  </button>
                </>
              ) : (
                <>
                  <button
                    disabled={editing !== undefined || busy}
                    onClick={() => {
                      edit(n);
                      confirm(undefined);
                      report("");
                      fail("");
                      window.scrollTo(0, 0);
                    }}
                  >
                    <Pencil size={16} />
                    Replace
                  </button>
                  <button
                    className="danger"
                    disabled={editing !== undefined || busy}
                    onClick={() => {
                      confirm(n.id);
                      report("");
                      fail("");
                    }}
                  >
                    <Trash2 size={16} />
                    Remove
                  </button>
                </>
              )}
            </div>
          </article>
        ))}
      </section>
    </>
  );
}
