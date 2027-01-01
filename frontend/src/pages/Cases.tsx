import { useState, useEffect } from "react";
import {
  ArrowLeft,
  ChevronRight,
  Clock3,
  Search,
  FolderOpen,
  TriangleAlert,
  ShieldCheck,
  CircleHelp,
} from "lucide-react";
import { MoneyMap, LinkedCases } from "./MoneyMap";
import { Corrections, Applied } from "./Corrections";
import { useRecords } from "../lib/api";
import { Badge, Heading, Loading, Empty, humanize, money, stamp, usd } from "../ui";

type Run = {
  city_run_id: string;
  epoch: number;
  city_now: string | null;
  seconds_per_minute: number | null;
  ends_at: string | null;
  run_status: string;
};
type Case = Run & {
  id: number;
  city_case_id: string;
  primary_bank_id: string;
  status: string;
  outcome: string;
  is_urgent: boolean;
  has_uncertainty: boolean;
  disputed_amount: number;
  pending: number;
  cost_usd: number;
  last_time: string;
  last_step: string;
};
export type Hold = Run & {
  case_id: number | null;
  bank_id: string;
  freeze_id: string;
  kind: string;
  status: string;
  amount: number;
  expires_city_at: string;
  account_id: string;
  basis_doc_id: string;
};
type Step = {
  id: number;
  seq: number;
  city_time: string;
  step_type: string;
  bank_id: string;
  title: string;
  reason: string;
  uncertainty: string;
  result_status: string;
  amount: number;
  doc_refs: unknown[];
  evidence_refs: unknown[];
};
export type Detail = {
  viewer_bank?: string;
  patterns?: string[];
  checks?: string[];
  applied?: { id: number; how_applied: string }[];
  submitted?: {
    id: number;
    wrong_decision: string;
    correction_note: string;
    pattern_tags: string[];
  }[];
  case: Case;
  holds: Hold[];
  steps: Step[];
  linked?: {
    id: number;
    city_case_id: string;
    status: string;
    to_bank: string;
  }[];
  messages: {
    message_id: string;
    city_time: string;
    raw_text: string;
    attachments: { name: string; id: string; content_type: string }[];
  }[];
  evidence: {
    evidence_id: string;
    file_name: string;
    kind: string;
    text: string;
    message_id: string;
  }[];
  transfers: {
    from_bank: string;
    to_bank: string;
    from_account: string;
    to_account: string;
    amount: number;
    attributed_amount: number;
    city_time: string;
  }[];
  actions: {
    bank_id: string;
    amount: number;
    account_id: string;
    action_type: string;
    status: string;
    city_action_id: string;
    started_city_at: string;
    ready_city_at: string;
  }[];
};

// Anchor to the last database snapshot, never the laptop wall clock.
function useElapsed(receivedAt: number) {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setTick(performance.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return Math.max(0, tick - receivedAt);
}
function advance<T extends Run>(row: T, elapsedMs: number): T {
  if (row.run_status !== "running" || !row.city_now || !row.seconds_per_minute)
    return row;
  const now =
    Date.parse(row.city_now) + (elapsedMs * 60) / row.seconds_per_minute;
  return {
    ...row,
    city_now: new Date(
      Math.min(now, row.ends_at ? Date.parse(row.ends_at) : Infinity),
    ).toISOString(),
  };
}

const run = (r: Run) =>
  r.city_run_id + " · " + "Epoch " + r.epoch + " / " + r.run_status;
const active = (h: Hold) =>
  h.status === "ACTIVE" &&
  !elapsed(h) &&
  !(
    (h.kind === "TEMPORARY" || (!h.kind && !!h.expires_city_at)) &&
    h.run_status === "ended"
  );
const elapsed = (h: Hold) =>
  !!h.expires_city_at &&
  !!h.city_now &&
  Date.parse(h.expires_city_at) <= Date.parse(h.city_now);
const urgent = (h: Hold) =>
  h.run_status !== "ended" &&
  (h.status === "UNDER_REVIEW" ||
    ((h.kind === "TEMPORARY" || (!h.kind && !!h.expires_city_at)) &&
      ["STARTING", "ACTIVE"].includes(h.status)));
function deadline(h: Run, at: string) {
  const remaining = h.city_now
    ? (Date.parse(at) - Date.parse(h.city_now)) / 60000
    : null;
  return (
    stamp(at) +
    (remaining === null
      ? ""
      : remaining <= 0
        ? " · deadline passed"
        : " · " + Math.ceil(remaining) + " city min left")
  );
}
function Flags({ c, holds }: { c: Case; holds: Hold[] }) {
  return (
    <div className="flex gap-1 flex-wrap">
      <Badge value={c.status} />
      {(c.is_urgent || holds.some(urgent)) && <Badge value="Urgent" />}
      {c.has_uncertainty && <Badge value="Unsure" />}
      {c.pending > 0 && <Badge value="Pending" />}
    </div>
  );
}
function Holds({ holds, cases }: { holds: Hold[]; cases?: Map<number, Case> }) {
  return (
    <section className="panel">
      <h2>Freezes</h2>
      {!holds.length ? (
        <Empty>No freezes recorded.</Empty>
      ) : (
        holds.map((h, i) => {
          const meta = [
            h.freeze_id,
            h.account_id,
            h.kind && humanize(h.kind),
            h.basis_doc_id,
          ]
            .filter(Boolean)
            .join(" · ");
          return (
            <div className="row" key={i}>
              <div className="grow min-w-0">
                <strong>
                  {h.bank_id} · {money(h.amount)}
                </strong>{" "}
                <Badge value={h.status} />
                {meta && <p>{meta}</p>}
                {cases && h.case_id != null && (
                  <a className="back mt-2" href={"#cases/" + h.case_id}>
                    {cases.get(h.case_id)?.city_case_id || "#" + h.case_id}{" "}
                    <ChevronRight size={15} />
                  </a>
                )}
                {h.case_id == null && <small>{run(h)} · Earlier shift</small>}
              </div>
              {h.expires_city_at && (
                <span className={urgent(h) ? "warn" : ""}>
                  {["RELEASED", "LAPSED"].includes(h.status)
                    ? stamp(h.expires_city_at)
                    : deadline(h, h.expires_city_at)}
                </span>
              )}
            </div>
          );
        })
      )}
    </section>
  );
}
export function Worklist() {
  const state = useRecords<{ cases: Case[]; holds: Hold[] }>(
    "portal/cases",
    7000,
  );
  const [filter, choose] = useState("All");
  const [query, search] = useState("");
  const { data } = state;
  const elapsedMs = useElapsed(state.receivedAt);
  if (!data) return <Loading {...state} />;
  const cases = data.cases.map((c) => advance(c, elapsedMs));
  const holds = data.holds.map((h) => advance(h, elapsedMs));
  const grouped = new Map<number, Hold[]>();
  for (const h of holds) {
    if (h.case_id == null) continue;
    if (!grouped.has(h.case_id)) grouped.set(h.case_id, []);
    grouped.get(h.case_id)!.push(h);
  }
  const byCase = (c: Case) => grouped.get(c.id) ?? [];
  const hot = (c: Case) => c.is_urgent || byCase(c).some(urgent);
  const results = cases.filter(
    (c) =>
      (filter === "All" ||
        (filter === "Urgent"
          ? hot(c)
          : filter === "Unsure"
            ? c.has_uncertainty
            : c.status === filter.toLowerCase())) &&
      [
        c.city_case_id,
        "#" + c.id,
        c.city_run_id,
        c.primary_bank_id,
        c.outcome,
        humanize(c.outcome),
      ]
        .join(" ")
        .toLowerCase()
        .includes(query.toLowerCase().trim()),
  );
  const nearest = holds
    .filter((h) => urgent(h) && h.expires_city_at && h.city_now)
    .sort(
      (a, b) =>
        Date.parse(a.expires_city_at) -
        Date.parse(a.city_now!) -
        (Date.parse(b.expires_city_at) - Date.parse(b.city_now!)),
    )[0];
  const matching = new Map(results.map((c) => [c.id, c]));
  return (
    <>
      <Heading title="Case worklist" refresh={state.refresh}>
        All runs · Newest first · Deadlines in city time
      </Heading>
      <div className="metrics">
        <div>
          <FolderOpen />
          Open cases<b>{cases.filter((c) => c.status === "open").length}</b>
        </div>
        <div>
          <TriangleAlert />
          Urgent cases<b>{cases.filter(hot).length}</b>
        </div>
        <div>
          <CircleHelp />
          Unsure<b>{cases.filter((c) => c.has_uncertainty).length}</b>
        </div>
        <div>
          <ShieldCheck />
          Active freezes<b>{holds.filter(active).length}</b>
        </div>
      </div>
      {nearest && (
        <div className="priority">
          <Clock3 size={21} />
          <div>
            <strong>
              {nearest.bank_id} {money(nearest.amount)}
            </strong>{" "}
            <Badge value={nearest.status} />
            <p>{deadline(nearest, nearest.expires_city_at)}</p>
          </div>
          {nearest.case_id && (
            <a href={"#cases/" + nearest.case_id}>
              View case <ChevronRight size={16} />
            </a>
          )}
        </div>
      )}
      <section className="panel">
        <div className="tools">
          <div className="filters">
            {["All", "Open", "Urgent", "Unsure", "Closed"].map((f) => (
              <button
                key={f}
                aria-pressed={filter === f}
                onClick={() => choose(f)}
              >
                {f}
              </button>
            ))}
          </div>
          <div className="field">
            <Search size={17} />
            <input
              aria-label="Search cases"
              placeholder="Search case, bank or run"
              value={query}
              onChange={(e) => search(e.target.value)}
            />
          </div>
        </div>
        <div className="casegrid labels">
          <span>Case / Run</span>
          <span>Outcome</span>
          <span>Last event</span>
          <span>Disputed / Active</span>
          <span>Next deadline</span>
        </div>
        {!results.length && (
          <Empty>
            {cases.length
              ? "No cases match these filters."
              : "Cases will appear when your bank joins an investigation."}
          </Empty>
        )}
        {results.map((c) => {
          const local = byCase(c);
          const next = local
            .filter((h) => urgent(h) && h.expires_city_at)
            .sort(
              (a, b) =>
                Date.parse(a.expires_city_at) - Date.parse(b.expires_city_at),
            )[0];
          const end =
            c.run_status === "running" && c.status === "open"
              ? c.ends_at
              : null;
          const runFirst =
            end &&
            (!next || Date.parse(end) < Date.parse(next.expires_city_at));
          return (
            <a key={c.id} className="casegrid" href={"#cases/" + c.id}>
              <div>
                <strong>
                  {c.city_case_id || "#" + c.id} · {c.primary_bank_id}
                </strong>
                <p>{run(c)}</p>
              </div>
              <div>
                <Flags c={c} holds={local} />
                {c.outcome && <p>{humanize(c.outcome)}</p>}
              </div>
              <div>
                {c.last_step ? humanize(c.last_step) : "Awaiting first step"}
                <p>{stamp(c.last_time)}</p>
              </div>
              <div>
                {money(c.disputed_amount)}
                <p>
                  {money(
                    local.filter(active).reduce((s, h) => s + h.amount, 0),
                  )}{" "}
                  active
                </p>
              </div>
              <div>
                {runFirst && end ? (
                  <span>Run ends {deadline(c, end)}</span>
                ) : next ? (
                  <span className="warn">
                    {deadline(next, next.expires_city_at)}
                  </span>
                ) : local.some(
                    (h) =>
                      h.run_status !== "ended" && h.status === "UNDER_REVIEW",
                  ) ? (
                  "Under review"
                ) : (
                  <span className="no-deadline">—</span>
                )}
              </div>
              <ChevronRight size={17} />
            </a>
          );
        })}
      </section>
      <Holds
        cases={matching}
        holds={holds.filter(
          (h) => h.case_id == null || matching.has(h.case_id),
        )}
      />
    </>
  );
}

function refs(items: unknown[] | null) {
  return (items || [])
    .map((x) => (typeof x === "string" ? x : JSON.stringify(x)))
    .join(", ");
}
const ORIGIN_LABEL: Record<string, string> = {
  cost: "Model cost",
  activity: "Activity",
  failures: "Failures",
};
const ACTIVE_ACTION = new Set(["queued", "sent", "pending", "unknown"]);

export function CasePage({
  id,
  admin = false,
  from = "cost",
}: {
  id: string;
  admin?: boolean;
  from?: string;
}) {
  const state = useRecords<Detail>(
    (admin ? "admin" : "portal") + "/cases/" + id,
    7000,
  );
  const { data } = state;
  const elapsedMs = useElapsed(state.receivedAt);
  const origin = ORIGIN_LABEL[from] ? from : "cost";
  const back = (
    <a href={admin ? "#" + origin : "#cases"} className="back">
      <ArrowLeft size={16} />
      {admin ? ORIGIN_LABEL[origin] : "Case worklist"}
    </a>
  );
  if (!data)
    return (
      <>
        {back}
        <Loading {...state} />
      </>
    );
  const {
    case: snapshot,
    holds: initialHolds,
    steps: rawSteps,
    transfers,
    actions,
    messages,
    evidence,
  } = data;
  // Admin query returns both the acting bank row and the cross-bank ':others' copy; drop redundant null-bank mirrors.
  const bankStepKeys = admin
    ? new Set(
        rawSteps
          .filter((s) => s.bank_id)
          .map((s) => `${s.city_time}|${s.step_type}`),
      )
    : null;
  const steps = bankStepKeys
    ? rawSteps.filter(
        (s) =>
          s.bank_id ||
          s.result_status ||
          !bankStepKeys.has(`${s.city_time}|${s.step_type}`),
      )
    : rawSteps;
  const c = advance(snapshot, elapsedMs);
  const holds = initialHolds.map((h) => advance(h, elapsedMs));
  const subtitle = [
    run(c),
    c.primary_bank_id,
    c.city_now
      ? "City time " + stamp(c.city_now)
      : c.ends_at
        ? "Run ended " + stamp(c.ends_at)
        : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const outcomeText = c.outcome
    ? humanize(c.outcome)
    : c.status === "closed"
      ? "Unresolved"
      : "Awaiting outcome";
  return (
    <>
      {back}
      <Heading title={c.city_case_id || "Case #" + id} refresh={state.refresh}>
        {subtitle}
      </Heading>
      <div className="panel summary-grid">
        <div>
          <Flags c={c} holds={holds} />
          <strong>{outcomeText}</strong>
        </div>
        <div>
          Disputed<strong>{money(c.disputed_amount)}</strong>
        </div>
        <div>
          Active freezes
          <strong>
            {money(holds.filter(active).reduce((s, h) => s + h.amount, 0))}
          </strong>
        </div>
        <div>
          Estimated model cost<strong>{usd(c.cost_usd)}</strong>
        </div>
      </div>
      {!admin && transfers.length > 0 && (
        <MoneyMap transfers={transfers} holds={holds} />
      )}
      <div className="columns">
        <div>
          <section className="panel">
            <h2>Case timeline</h2>
            {!steps.length && <Empty>No visible steps yet.</Empty>}
            <ol>
              {steps.map((s, i) => {
                const heading = s.title || humanize(s.step_type);
                const showAmount =
                  s.amount != null &&
                  !heading.includes(s.amount.toLocaleString("en-US"));
                const docItems = (s.doc_refs || [])
                  .map((x) => (typeof x === "string" ? x : String(x)))
                  .filter(Boolean);
                return (
                  <li
                    className={"step" + (s.uncertainty ? " uncertain" : "")}
                    key={i}
                  >
                    <small>
                      <Clock3 size={14} />
                      {[
                        stamp(s.city_time),
                        s.bank_id || "Case",
                        s.title ? humanize(s.step_type) : "",
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </small>
                    <div className="step-head">
                      <strong>{heading}</strong>
                      {s.result_status && <Badge value={s.result_status} />}
                      {showAmount && (
                        <span className="step-amt">{money(s.amount)}</span>
                      )}
                    </div>
                    {s.reason && <p>{s.reason}</p>}
                    {s.uncertainty && (
                      <p className="warn">Unsure · {s.uncertainty}</p>
                    )}
                    {!!docItems.length && (
                      <p className="step-refs">
                        Documents ·{" "}
                        {docItems.map((docId, di) => (
                          <span key={docId + di}>
                            {di > 0 && " · "}
                            {admin ? (
                              docId
                            ) : (
                              <a
                                href={
                                  "#documents/" + encodeURIComponent(docId)
                                }
                              >
                                {docId}
                              </a>
                            )}
                          </span>
                        ))}
                      </p>
                    )}
                    {!!s.evidence_refs?.length && (
                      <p className="step-refs">
                        Evidence · {refs(s.evidence_refs)}
                      </p>
                    )}
                  </li>
                );
              })}
              <Applied items={data.applied} />
            </ol>
          </section>
          {!!messages.length && (
            <section className="panel">
              <h2>Bank messages</h2>
              {messages.map((m) => (
                <article key={m.message_id}>
                  <small>
                    {[m.message_id, m.city_time && stamp(m.city_time)]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                  <p className="whitespace-pre-wrap">{m.raw_text}</p>
                  {!!m.attachments.length && (
                    <div className="attach-list">
                      {m.attachments.map((a, i) => (
                        <span className="attach-pill" key={i}>
                          {[a.id, a.name, a.content_type]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                      ))}
                    </div>
                  )}
                </article>
              ))}
            </section>
          )}
          {!!evidence.length && (
            <section className="panel">
              <h2>Evidence</h2>
              {evidence.map((e) => (
                <article key={e.evidence_id}>
                  <strong>
                    {[e.evidence_id, e.kind && humanize(e.kind)]
                      .filter(Boolean)
                      .join(" · ")}
                  </strong>
                  <small>
                    {[e.message_id, e.file_name].filter(Boolean).join(" · ")}
                  </small>
                  <p className="whitespace-pre-wrap">
                    {e.text || "Text has not been extracted yet."}
                  </p>
                </article>
              ))}
            </section>
          )}
        </div>
        <div>
          <Holds holds={holds} />
          {!admin && <Corrections data={data} refresh={state.refresh} />}
          {!admin && <LinkedCases items={data.linked || []} />}
          <section className="panel">
            <h2>Actions</h2>
            {!actions.length && <Empty>No actions requested yet.</Empty>}
            {actions.map((a, i) => {
              const title = [
                a.bank_id,
                a.action_type ? humanize(a.action_type) : "Bank action",
                a.amount != null ? money(a.amount) : "",
              ]
                .filter(Boolean)
                .join(" · ");
              const meta = [
                a.city_action_id,
                a.account_id,
                a.started_city_at && stamp(a.started_city_at),
              ]
                .filter(Boolean)
                .join(" · ");
              return (
                <article key={i}>
                  <div className="step-head">
                    <strong>{title}</strong>
                    <Badge value={a.status} />
                  </div>
                  {meta && <p>{meta}</p>}
                  {a.ready_city_at &&
                    ACTIVE_ACTION.has((a.status || "").toLowerCase()) && (
                      <p>Result due {stamp(a.ready_city_at)}</p>
                    )}
                </article>
              );
            })}
          </section>
          <section className="panel">
            <h2>Transfers</h2>
            {!transfers.length && <Empty>No transfers traced yet.</Empty>}
            {transfers.map((t, i) => (
              <article key={i}>
                <small>{stamp(t.city_time)}</small>
                <strong>
                  {[t.from_bank || "Unknown", t.from_account]
                    .filter(Boolean)
                    .join(" ")}{" "}
                  →{" "}
                  {[t.to_bank || "Unknown", t.to_account]
                    .filter(Boolean)
                    .join(" ")}
                </strong>
                <p>
                  {money(t.amount)} ·{" "}
                  {t.attributed_amount > 0
                    ? money(t.attributed_amount) + " traced"
                    : "Not traced"}
                </p>
              </article>
            ))}
          </section>
        </div>
      </div>
    </>
  );
}
