import { useState } from "react";
import { ChevronRight, GitBranch, Link2 } from "lucide-react";
import { Badge, Empty, datePart, money, timePart } from "../ui";
import type { Detail, Hold } from "./Cases";

export function LinkedCases({
  items,
}: {
  items: NonNullable<Detail["linked"]>;
}) {
  return (
    <section className="panel">
      <h2 className="flex items-center gap-2">
        <Link2 size={19} />
        Linked cases
      </h2>
      {items.length === 0 ? (
        <Empty>No shared traced destination in your visible cases.</Empty>
      ) : (
        <>
          <p className="linked-note">
            These cases share a traced destination. Each loss is assessed
            separately.
          </p>
          {items.map((c) => (
            <a
              className="row"
              key={c.id + "-" + c.to_bank}
              href={"#cases/" + c.id}
            >
              <div className="grow min-w-0">
                <strong>{c.city_case_id || "#" + c.id}</strong>
                <p>Shared destination at {c.to_bank}</p>
              </div>
              <Badge value={c.status} />
              <ChevronRight size={17} />
            </a>
          ))}
        </>
      )}
    </section>
  );
}

type Transfer = Detail["transfers"][number];
const from = (t: Transfer) => t.from_bank || "Unknown";
const to = (t: Transfer) => t.to_bank || "Unknown";

export function MoneyMap({
  transfers,
  holds,
}: {
  transfers: Transfer[];
  holds: Hold[];
}) {
  const [onlyTraced, filter] = useState(false);
  const rows = transfers.filter((t) => !onlyTraced || t.attributed_amount > 0);
  const banks = Array.from(
    new Set([
      ...rows.flatMap((t) => [from(t), to(t)]),
      ...holds.map((h) => h.bank_id),
    ]),
  );
  const width = Math.max(540, 175 * banks.length + 112);
  const x = (b: string) =>
    112 + ((banks.indexOf(b) + 0.5) * (width - 112)) / banks.length;
  const pitch = 94;
  const height = 74 + rows.length * pitch;
  return (
    <section className="panel money-map">
      <div className="row">
        <div>
          <h3 className="flex gap-2 items-center text-lg font-semibold">
            <GitBranch size={19} />
            Money map
          </h3>
          <p>
            City time · Arrows follow transfers. Traced amounts can pass through
            several banks.
          </p>
        </div>
        <div className="filters">
          <button aria-pressed={!onlyTraced} onClick={() => filter(false)}>
            All transfers
          </button>
          <button aria-pressed={onlyTraced} onClick={() => filter(true)}>
            Traced only
          </button>
        </div>
      </div>
      {!rows.length ? (
        <Empty>No attributed transfers yet.</Empty>
      ) : (
        <div
          className="diagram"
          tabIndex={0}
          role="region"
          aria-label="Transfer paths in city time order"
        >
          <svg
            role="img"
            aria-label="Bank by bank money flow. The Transfers section lists the same records."
            viewBox={"0 0 " + width + " " + height}
            width={width}
            height={height}
          >
            <defs>
              {["traced", "other", "cash"].map((kind) => (
                <marker
                  id={"head-" + kind}
                  key={kind}
                  markerWidth="9"
                  markerHeight="9"
                  refX="8"
                  refY="4.5"
                  orient="auto"
                  markerUnits="userSpaceOnUse"
                >
                  <path className={kind} d="M0 0L9 4.5L0 9Z" />
                </marker>
              ))}
            </defs>
            {banks.map((bank) => (
              <g key={bank}>
                <line
                  x1={x(bank)}
                  y1="46"
                  x2={x(bank)}
                  y2={height - 10}
                  stroke="#cdd6de"
                  strokeDasharray="4 4"
                />
                <rect
                  x={x(bank) - 52}
                  width="104"
                  y="10"
                  height="35"
                  rx="8"
                  fill={bank === "CASH" ? "#8c3125" : "#10243a"}
                />
                <text x={x(bank)} y="33" fill="white" fontWeight="600">
                  {bank}
                </text>
              </g>
            ))}
            {rows.map((t, i) => {
              const start = x(from(t)),
                end = x(to(t)),
                y = i * pitch + 104;
              const sign = Math.sign(end - start);
              const kind =
                to(t) === "CASH"
                  ? "cash"
                  : t.attributed_amount > 0
                    ? "traced"
                    : "other";
              const mid = (start + end) / 2;
              const path = sign
                ? "M" + start + " " + y + " H" + (end - sign * 8)
                : "M" +
                  (start - 8) +
                  " " +
                  y +
                  "C" +
                  (start - 64) +
                  " " +
                  (y + 34) +
                  " " +
                  (start + 64) +
                  " " +
                  (y + 34) +
                  " " +
                  (end + 10) +
                  " " +
                  y;
              const portionLabel =
                t.attributed_amount > 0
                  ? money(t.attributed_amount) + " traced"
                  : "Not traced";
              return (
                <g key={i}>
                  <title>
                    {from(t)} → {to(t)} · {money(t.amount)} · {portionLabel}
                  </title>
                  <text x="56" y={y - 3} fill="#566577">
                    {datePart(t.city_time)}
                  </text>
                  <text x="56" y={y + 14} fill="#10243a">
                    {timePart(t.city_time)}
                  </text>
                  <path
                    className={"flow " + kind}
                    d={path}
                    markerEnd={"url(#head-" + kind + ")"}
                  />
                  <circle
                    cx={sign ? start : start - 8}
                    cy={y}
                    r="5"
                    className={kind}
                  />
                  <circle
                    cx={sign ? end : end + 8}
                    cy={y}
                    r="4"
                    fill="white"
                    stroke="#526070"
                    strokeWidth="2"
                  />
                  <text className="amount" x={mid} y={y - 26}>
                    {money(t.amount)}
                  </text>
                  <text className={"portion " + kind} x={mid} y={y - 8}>
                    {portionLabel}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      )}
      {!!holds.length && (
        <div className="map-holds">
          {holds.map((h, i) => (
            <div key={i}>
              <strong>
                {h.bank_id} · {money(h.amount)}
              </strong>{" "}
              <Badge value={h.status} />
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
