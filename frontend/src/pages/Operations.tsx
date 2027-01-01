import { useState } from "react";
import { ChevronRight, ChevronLeft } from "lucide-react";
import { useRecords } from "../lib/api";
import { Heading, Loading, Empty, Badge, humanize, stamp, usd } from "../ui";

type Reference = {
  city_run_id: string;
  epoch: number;
  city_case_id: string;
  status: string;
};
type Event = Reference & {
  source: string;
  id: number;
  case_id: number;
  recorded: string;
  label: string;
  code: string;
  bank_id: string;
};
type Spend = Reference & {
  id: number;
  primary_bank_id: string;
  usd: number;
  calls: number;
};
const run = (r: Reference) =>
  r.city_run_id ? r.city_run_id + " · Epoch " + r.epoch : "Shared";

export function Activity({ failures }: { failures: boolean }) {
  const [page, go] = useState(0);
  const state = useRecords<{ items: Event[]; more: boolean }>(
    "admin/activity?failures=" + failures + "&page=" + page,
  );
  function turn(next: number) {
    go(next);
    window.scrollTo(0, 0);
  }
  return (
    <>
      <Heading
        title={failures ? "Failures" : "Activity"}
        refresh={state.refresh}
      >
        {failures
          ? "Failed attempts, rejections and unresolved results"
          : "Events, jobs, actions, decisions and model calls"}{" "}
        · All runs · Dhaka time
      </Heading>
      {!state.data ? (
        <Loading {...state} />
      ) : (
        <section className="panel">
          {!state.data.items.length && (
            <Empty>
              {failures
                ? "No failures recorded on this page."
                : "Activity will appear when events arrive."}
            </Empty>
          )}
          {state.data.items.map((e) => (
            <div className="row" key={e.source + e.id}>
              <div className="grow min-w-0">
                <strong>
                  {e.source} · {humanize(e.label)}
                </strong>
                <p>
                  {[
                    stamp(e.recorded),
                    run(e),
                    e.bank_id,
                    e.code && humanize(e.code),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              </div>
              {e.status && <Badge value={e.status} />}
              {e.case_id && (
                <a
                  className="back"
                  href={
                    "#inspect/" +
                    e.case_id +
                    "/" +
                    (failures ? "failures" : "activity")
                  }
                >
                  {e.city_case_id || "#" + e.case_id}{" "}
                  <ChevronRight size={16} />
                </a>
              )}
            </div>
          ))}
          {(page > 0 || state.data.more) && (
            <div className="row">
              <button disabled={!page} onClick={() => turn(page - 1)}>
                <ChevronLeft size={16} />
                Newer
              </button>
              <span>Page {page + 1}</span>
              <button disabled={!state.data.more} onClick={() => turn(page + 1)}>
                Older
                <ChevronRight size={16} />
              </button>
            </div>
          )}
        </section>
      )}
    </>
  );
}
export function Cost() {
  const state = useRecords<{
    total: number;
    shared: number;
    attributed: number;
    cases: Spend[];
  }>("admin/cost");
  if (!state.data) return <Loading {...state} />;
  const { total, shared, attributed, cases } = state.data;
  return (
    <>
      <Heading title="Model cost" refresh={state.refresh}>
        Estimated USD across all runs, including calls outside a case.
      </Heading>
      <div className="panel summary-grid cols-3">
        <div>
          Total estimate<strong>{usd(total)}</strong>
        </div>
        <div>
          Cases<strong>{usd(attributed)}</strong>
        </div>
        <div>
          Shared spend<strong>{usd(shared)}</strong>
        </div>
      </div>
      <section className="panel">
        <h2>Cost by case</h2>
        {!cases.length && <Empty>No cases recorded yet.</Empty>}
        {cases.map((c) => (
          <a key={c.id} href={"#inspect/" + c.id + "/cost"} className="row">
            <div className="grow min-w-0">
              <strong>
                {c.city_case_id || "#" + c.id}
                {c.primary_bank_id && " · " + c.primary_bank_id}
              </strong>
              <p>
                {run(c)} · {c.calls} {c.calls === 1 ? "call" : "calls"}
              </p>
            </div>
            <Badge value={c.status} />
            <strong>{usd(c.usd)}</strong>
            <ChevronRight size={16} />
          </a>
        ))}
      </section>
    </>
  );
}
