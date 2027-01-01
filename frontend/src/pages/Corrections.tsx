import { useState, type FormEvent } from "react";
import { Flag, ClipboardCheck } from "lucide-react";
import { api } from "../lib/api";
import type { Detail } from "./Cases";

export function Corrections({
  data,
  refresh,
}: {
  data: Detail;
  refresh: () => void;
}) {
  const [step, choose] = useState<number>();
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const [saved, report] = useState<number>();
  const options = data.steps.filter(
    (s) =>
      s.bank_id === data.viewer_bank &&
      !data.submitted?.some((item) =>
        item.wrong_decision.startsWith("Step " + s.id + " /"),
      ),
  );
  if (
    data.case.status !== "closed" ||
    !data.patterns?.length ||
    (!options.length && !data.submitted?.length)
  )
    return null;
  async function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    wait(true);
    fail("");
    try {
      const body = {
        ...Object.fromEntries(new FormData(e.currentTarget)),
        step_id: step,
      };
      const result = await api<{ id: number }>(
        "portal/cases/" + data.case.id + "/corrections",
        "POST",
        body,
      );
      report(result.id);
      choose(undefined);
      refresh();
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <section className="panel">
      <h2>Officer corrections</h2>
      <article>
        <p>
          Flag a past decision for a later review. Feedback cannot change this
          case or authorize a bank action.
        </p>
        {data.submitted?.map((item) => (
          <p key={item.id}>
            #{item.id} · {item.wrong_decision} ·{" "}
            {item.pattern_tags.join(" / ").replaceAll("_", " ")}
            <br />
            {item.correction_note}
          </p>
        ))}
        {saved && <p role="status">Correction #{saved} recorded.</p>}
        {step === undefined ? (
          options.length > 0 && (
            <button
              className="mt-4"
              onClick={() => {
                choose(options[0].id);
                report(undefined);
              }}
            >
              <Flag size={16} />
              Mark decision wrong
            </button>
          )
        ) : (
          <form onSubmit={send}>
            <label>
              Decision
              <select
                value={step}
                onChange={(e) => choose(Number(e.target.value))}
              >
                {options.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.seq} · {s.title || s.step_type}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Observed pattern
              <select name="pattern" required defaultValue="">
                <option disabled value="">
                  Choose a pattern
                </option>
                {data.patterns.map((tag) => (
                  <option value={tag} key={tag}>
                    {tag.replaceAll("_", " ")}
                  </option>
                ))}
              </select>
            </label>
            <label>
              What should be checked again?
              <select name="category" required defaultValue="">
                <option disabled value="">
                  Choose a check
                </option>
                {data.checks?.map((tag) => (
                  <option key={tag} value={tag}>
                    {tag.replaceAll("_", " ")}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Why was this wrong?
              <textarea
                rows={4}
                name="note"
                required
                minLength={5}
                maxLength={1000}
                placeholder="Explain the error without customer details."
              />
            </label>
            {error && <p role="alert">{error}</p>}
            <div className="flex flex-wrap gap-3 mt-4">
              <button disabled={busy} className="primary">
                Record correction
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => choose(undefined)}
              >
                Cancel
              </button>
            </div>
          </form>
        )}
      </article>
    </section>
  );
}

export function Applied({ items }: { items: Detail["applied"] }) {
  return (
    <>
      {items?.map((item) => (
        <li key={item.id} className="step">
          <small>
            <ClipboardCheck size={15} />
            Decision review
          </small>
          <strong>Applied officer correction #{item.id}</strong>
          <p>{item.how_applied}</p>
        </li>
      ))}
    </>
  );
}
