import { useState, type FormEvent, type ReactNode } from "react";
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

const PDF_META_KEYS = new Set([
  "Reference",
  "Number",
  "Issued",
  "In force from",
  "Replaces",
  "Kept by",
  "To be read with",
  "Effective from",
]);

function inline(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const re = /\*\*([^*]+)\*\*|`([^`]+)`/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let k = 0;
  while ((match = re.exec(text))) {
    if (match.index > last) parts.push(text.slice(last, match.index));
    if (match[1] !== undefined) parts.push(<strong key={k++}>{match[1]}</strong>);
    else if (match[2] !== undefined) parts.push(<code key={k++}>{match[2]}</code>);
    last = re.lastIndex;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

function splitTableRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());
}

function isTableSep(line: string): boolean {
  return /^\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$/.test(line.trim());
}

function renderMarkdown(raw: string, title = ""): ReactNode {
  const lines = raw.replace(/\r\n?/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let key = 0;
  let firstHeading = true;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    if (/^-{3,}$/.test(trimmed)) {
      blocks.push(<hr key={key++} />);
      i++;
      continue;
    }

    const heading = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (heading) {
      const level = heading[1].length;
      const text = heading[2].trim();
      if (
        firstHeading &&
        level === 1 &&
        title &&
        text.toLowerCase() === title.trim().toLowerCase()
      ) {
        firstHeading = false;
        i++;
        continue;
      }
      firstHeading = false;
      const cls = level === 1 ? "doc-h1" : level === 2 ? "doc-h2" : "doc-h3";
      blocks.push(
        <div key={key++} role="heading" aria-level={level + 2} className={cls}>
          {inline(text)}
        </div>,
      );
      i++;
      continue;
    }
    firstHeading = false;

    // Consecutive memo metadata lines like **To:** ... / **From:** ...
    if (/^\*\*([^:*]{1,36}):\*\*\s+(.+)$/.test(trimmed)) {
      const pairs: [string, string][] = [];
      let j = i;
      while (j < lines.length) {
        const m = lines[j].trim().match(/^\*\*([^:*]{1,36}):\*\*\s+(.+)$/);
        if (m) {
          pairs.push([m[1].trim(), m[2].trim()]);
          j++;
        } else {
          break;
        }
      }
      if (pairs.length >= 2) {
        blocks.push(
          <dl className="doc-meta-grid" key={key++}>
            {pairs.map(([k, v], idx) => (
              <div key={idx}>
                <dt>{k}</dt>
                <dd>{inline(v)}</dd>
              </div>
            ))}
          </dl>,
        );
        i = j;
        continue;
      }
    }

    // Blockquote (> ...)
    if (/^>\s+/.test(trimmed)) {
      const quoteLines: string[] = [];
      while (i < lines.length && /^>\s?/.test(lines[i].trim())) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      blocks.push(
        <blockquote className="doc-quote" key={key++}>
          {quoteLines.map((q, qi) => (
            <p key={qi}>{inline(q)}</p>
          ))}
        </blockquote>,
      );
      continue;
    }

    // Standalone bold subheading, e.g. **At the door**
    const boldHeading = trimmed.match(/^\*\*([^*]+)\*\*$/);
    if (
      boldHeading &&
      boldHeading[1].length <= 80 &&
      !/[.।]$/.test(boldHeading[1])
    ) {
      blocks.push(
        <div key={key++} role="heading" aria-level={4} className="doc-h3">
          {boldHeading[1]}
        </div>,
      );
      i++;
      continue;
    }

    // Markdown table
    if (
      trimmed.includes("|") &&
      i + 1 < lines.length &&
      isTableSep(lines[i + 1])
    ) {
      const headers = splitTableRow(trimmed);
      i += 2;
      const rows: string[][] = [];
      while (
        i < lines.length &&
        lines[i].trim().includes("|") &&
        lines[i].trim() !== ""
      ) {
        rows.push(splitTableRow(lines[i]));
        i++;
      }
      blocks.push(
        <div className="doc-table-wrap" key={key++}>
          <table className="doc-table">
            <thead>
              <tr>
                {headers.map((h, ci) => (
                  <th key={ci}>{inline(h)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {headers.map((_, ci) => (
                    <td key={ci}>{inline(r[ci] || "")}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // Bullet list (supporting blank-line-separated bullets and nested indented numbered sub-items)
    if (/^[-*•]\s+/.test(trimmed)) {
      const items: { text: string; sub: string[] }[] = [];
      while (i < lines.length) {
        const rawLine = lines[i];
        const t = rawLine.trim();
        const m = t.match(/^[-*•]\s+(.+)$/);
        if (m) {
          items.push({ text: m[1], sub: [] });
          i++;
          continue;
        }
        if (/^\s{2,}\d+\.\s+/.test(rawLine) && items.length) {
          items[items.length - 1].sub.push(t.replace(/^\d+\.\s+/, ""));
          i++;
          continue;
        }
        if (t && /^\s{2,}/.test(rawLine) && items.length) {
          const cur = items[items.length - 1];
          if (cur.sub.length) cur.sub[cur.sub.length - 1] += " " + t;
          else cur.text += " " + t;
          i++;
          continue;
        }
        if (!t) {
          let peek = i + 1;
          while (peek < lines.length && !lines[peek].trim()) peek++;
          if (peek < lines.length && /^[-*•]\s+/.test(lines[peek].trim())) {
            i = peek;
            continue;
          }
          break;
        }
        break;
      }
      blocks.push(
        <ul className="doc-ul" key={key++}>
          {items.map((item, idx) => (
            <li key={idx}>
              {inline(item.text)}
              {item.sub.length > 0 && (
                <ol className="doc-ol doc-sub-ol">
                  {item.sub.map((s, si) => (
                    <li key={si}>{inline(s)}</li>
                  ))}
                </ol>
              )}
            </li>
          ))}
        </ul>,
      );
      continue;
    }

    // Bangla numbered item (১. ...)
    const bnNum = trimmed.match(/^([০-৯]+)\.\s+(.+)$/);
    if (bnNum) {
      let body = bnNum[2];
      i++;
      while (
        i < lines.length &&
        lines[i].trim() &&
        !/^(#{1,4}\s|[-*•]\s|[০-৯]+\.\s|\d+\.\s|(?:\d+|[০-৯]+)(?:\.(?:\d+|[০-৯]+)){1,2}\s|---|\||>)/.test(
          lines[i].trim(),
        )
      ) {
        body += " " + lines[i].trim();
        i++;
      }
      blocks.push(
        <div className="doc-clause" key={key++}>
          <span className="doc-clause-num">{bnNum[1]}.</span>
          <p>{inline(body)}</p>
        </div>,
      );
      continue;
    }

    // Numbered list (1. ... with optional indented continuation/translation paragraphs)
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: { num: string; paras: string[] }[] = [];
      while (i < lines.length) {
        const t = lines[i].trim();
        const m = t.match(/^(\d+)\.\s+(.+)$/);
        if (m) {
          items.push({ num: m[1], paras: [m[2]] });
          i++;
          continue;
        }
        if (!t) {
          let peek = i + 1;
          while (peek < lines.length && !lines[peek].trim()) peek++;
          if (
            peek < lines.length &&
            /^\s{2,}/.test(lines[peek]) &&
            !/^\s*[-*•]\s/.test(lines[peek]) &&
            !/^\s*\d+\.\s/.test(lines[peek])
          ) {
            i = peek;
            items[items.length - 1].paras.push(lines[i].trim());
            i++;
            continue;
          }
          if (peek < lines.length && /^\d+\.\s+/.test(lines[peek].trim())) {
            i = peek;
            continue;
          }
          break;
        }
        if (/^\s{2,}/.test(lines[i]) && items.length) {
          items[items.length - 1].paras[
            items[items.length - 1].paras.length - 1
          ] += " " + t;
          i++;
          continue;
        }
        break;
      }
      blocks.push(
        <ol className="doc-ol" key={key++}>
          {items.map((item, idx) => (
            <li key={idx} value={Number(item.num)}>
              {item.paras.map((p, pi) => (
                <p key={pi} className={pi > 0 ? "doc-alt" : undefined}>
                  {inline(p)}
                </p>
              ))}
            </li>
          ))}
        </ol>,
      );
      continue;
    }

    // Numbered sub-clause (1.1, 6.4.1, ১.১)
    const clause = trimmed.match(
      /^((?:\d+|[০-৯]+)(?:\.(?:\d+|[০-৯]+)){1,2})\s+(.+)$/,
    );
    if (clause) {
      let body = clause[2];
      i++;
      while (
        i < lines.length &&
        lines[i].trim() &&
        !/^(#{1,4}\s|[-*•]\s|\d+\.\s|[০-৯]+\.\s|(?:\d+|[০-৯]+)(?:\.(?:\d+|[০-৯]+)){1,2}\s|---|\||>)/.test(
          lines[i].trim(),
        )
      ) {
        body += " " + lines[i].trim();
        i++;
      }
      blocks.push(
        <div className="doc-clause" key={key++}>
          <span className="doc-clause-num">{clause[1]}</span>
          <p>{inline(body)}</p>
        </div>,
      );
      continue;
    }

    // Regular paragraph
    const para: string[] = [trimmed];
    i++;
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,4}\s|[-*•]\s|\d+\.\s|[০-৯]+\.\s|(?:\d+|[০-৯]+)(?:\.(?:\d+|[০-৯]+)){1,2}\s|---|>|\*\*[^*]+\*\*$|\*\*[^:*]{1,36}:\*\*\s)/.test(
        lines[i].trim(),
      ) &&
      !(
        lines[i].includes("|") &&
        i + 1 < lines.length &&
        isTableSep(lines[i + 1])
      )
    ) {
      para.push(lines[i].trim());
      i++;
    }
    blocks.push(<p key={key++}>{inline(para.join(" "))}</p>);
  }

  return <div className="doc-prose">{blocks}</div>;
}

const PDF_CLAUSE_RE = /^(\d+\.\d+(?:\.\d+)?|[A-Z]\d+\.?)$/;
const PDF_CLAUSE_INLINE_RE = /^(\d+\.\d+(?:\.\d+)?|[A-Z]\d+\.?)\s+(.+)$/;
const PDF_VALUE_CELL_RE =
  /^(?:\d[\d,.\s]*(?:Tk|%|days?|hours?|months?|years?)\b|Free$|None$|No limit$|No upper limit$|-$|up to \d)/i;

function isPdfHeading(line: string): boolean {
  if (!/^(?:\d+|[A-Z])\.\s+\S/.test(line) || line.length > 75) return false;
  const rest = line.replace(/^(?:\d+|[A-Z])\.\s+/, "");
  return !/\.\s|\.$/.test(rest);
}

function isPdfSpecialLine(line: string): boolean {
  return (
    /^Page\s+\d+\s+of\s+\d+$/i.test(line) ||
    isPdfHeading(line) ||
    /^\d+\.\s+\S/.test(line) ||
    PDF_CLAUSE_RE.test(line) ||
    PDF_CLAUSE_INLINE_RE.test(line) ||
    /^[•\-*]\s+/.test(line) ||
    PDF_VALUE_CELL_RE.test(line)
  );
}

function shouldJoinPdfLine(prev: string, next: string): boolean {
  if (!prev || !next || isPdfSpecialLine(next)) return false;
  if (/^[a-z(,]/.test(next)) return true;
  return prev.length >= 58 && !/[.!?:]$/.test(prev);
}

function renderPdf(doc: Document): ReactNode {
  const rawLines = doc.raw_text
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .map((l) => l.trim());

  const meta: [string, string][] = [];
  const bodyLines: string[] = [];
  const seenMeta = new Set<string>();
  const normTitle = (doc.title || "").trim().toLowerCase();
  const skipHeader = new Set(
    [
      doc.doc_id,
      doc.title,
      "Manual",
      "Circular",
      "Schedule",
      "Byte City Bank",
      "Old Harbour Bank",
    ].filter(Boolean),
  );
  const runningBanner = `${doc.doc_id} ${doc.title}`.trim();

  let inHeader = true;
  for (let i = 0; i < rawLines.length; i++) {
    const line = rawLines[i];
    if (!line) {
      if (!inHeader && bodyLines.length && bodyLines[bodyLines.length - 1] !== "") {
        bodyLines.push("");
      }
      continue;
    }

    // Always strip running page numbers and page headers across the entire PDF
    if (/^Page\s+\d+\s+of\s+\d+$/i.test(line)) {
      if (i + 1 < rawLines.length && /^In force from\s+/i.test(rawLines[i + 1])) i++;
      continue;
    }
    if (
      line === runningBanner ||
      line === "Old Harbour Bank" ||
      line === "Byte City Bank" ||
      /^In force from\s+\d/i.test(line)
    ) {
      continue;
    }

    if (inHeader) {
      if (/^Established\s+\d{4}$/i.test(line) || skipHeader.has(line)) continue;
      // Skip 2-line wrapped cover title matching doc.title
      if (
        normTitle &&
        i + 1 < rawLines.length &&
        `${line} ${rawLines[i + 1]}`.toLowerCase() === normTitle
      ) {
        i++;
        continue;
      }
      // Extract cover letterhead metadata ONLY while inHeader
      if (
        PDF_META_KEYS.has(line) &&
        i + 1 < rawLines.length &&
        rawLines[i + 1] &&
        !PDF_META_KEYS.has(rawLines[i + 1])
      ) {
        const val = rawLines[i + 1];
        const sig = `${line}:${val}`;
        if (!seenMeta.has(sig)) {
          meta.push([line, val]);
          seenMeta.add(sig);
        }
        i++;
        continue;
      }
    }

    inHeader = false;
    bodyLines.push(line);
  }

  const blocks: ReactNode[] = [];
  let key = 0;
  let i = 0;

  while (i < bodyLines.length) {
    const line = bodyLines[i];
    if (!line) {
      i++;
      continue;
    }

    // Skip flattened Table of Contents block (numbered, lettered, or Part entries paired with page digits)
    if (line === "Contents") {
      i++;
      while (
        i + 1 < bodyLines.length &&
        bodyLines[i] &&
        bodyLines[i].length <= 90 &&
        !/\.$/.test(bodyLines[i]) &&
        /^\d+$/.test(bodyLines[i + 1])
      ) {
        i += 2;
      }
      continue;
    }

    // Section heading: "1. Freezing an account" or "A. Accounts"
    if (isPdfHeading(line)) {
      blocks.push(
        <div key={key++} role="heading" aria-level={4} className="doc-h2">
          {line}
        </div>,
      );
      i++;
      continue;
    }

    // Numbered procedural steps (e.g. "1. The customer comes in person with the NID.")
    if (/^\d+\.\s+\S/.test(line)) {
      const items: { num: number; text: string }[] = [];
      while (i < bodyLines.length && /^\d+\.\s+\S/.test(bodyLines[i]) && !isPdfHeading(bodyLines[i])) {
        const m = bodyLines[i].match(/^(\d+)\.\s+(.+)$/)!;
        let text = m[2];
        i++;
        while (i < bodyLines.length && shouldJoinPdfLine(text, bodyLines[i])) {
          text += " " + bodyLines[i];
          i++;
        }
        items.push({ num: Number(m[1]), text });
      }
      blocks.push(
        <ol className="doc-ol" key={key++}>
          {items.map((item, idx) => (
            <li key={idx} value={item.num}>
              {item.text}
            </li>
          ))}
        </ol>,
      );
      continue;
    }

    // Standalone or inline numbered/lettered clause: "1.1", "3.1.1", "A1."
    const soloClause = line.match(PDF_CLAUSE_RE);
    const inlineClause = line.match(PDF_CLAUSE_INLINE_RE);
    if (soloClause || inlineClause) {
      const num = (soloClause || inlineClause)![1];
      let text = inlineClause ? inlineClause[2] : "";
      i++;
      if (!text && i < bodyLines.length && bodyLines[i]) {
        text = bodyLines[i];
        i++;
      }
      while (i < bodyLines.length && shouldJoinPdfLine(text, bodyLines[i])) {
        text += " " + bodyLines[i];
        i++;
      }
      blocks.push(
        <div className="doc-clause" key={key++}>
          <span className="doc-clause-num">{num}</span>
          <p>{text}</p>
        </div>,
      );
      continue;
    }

    // Bullet list ("• ...")
    if (/^[•\-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < bodyLines.length) {
        const m = bodyLines[i].match(/^[•\-*]\s+(.+)$/);
        if (m) {
          let text = m[1];
          i++;
          while (i < bodyLines.length && shouldJoinPdfLine(text, bodyLines[i])) {
            text += " " + bodyLines[i];
            i++;
          }
          items.push(text);
        } else {
          break;
        }
      }
      blocks.push(
        <ul className="doc-ul" key={key++}>
          {items.map((item, idx) => (
            <li key={idx}>{item}</li>
          ))}
        </ul>,
      );
      continue;
    }

    // Compact 2-column key/value table inside PDFs (e.g. "Account" / "Charge for a year" / "Personal" / "250 Tk"...)
    if (
      i + 3 < bodyLines.length &&
      !isPdfSpecialLine(bodyLines[i]) &&
      !isPdfSpecialLine(bodyLines[i + 1]) &&
      !isPdfSpecialLine(bodyLines[i + 2]) &&
      bodyLines[i].length <= 45 &&
      bodyLines[i + 1].length <= 45 &&
      PDF_VALUE_CELL_RE.test(bodyLines[i + 3])
    ) {
      const h1 = bodyLines[i];
      const h2 = bodyLines[i + 1];
      const rows: [string, string][] = [];
      let j = i + 2;
      while (
        j + 1 < bodyLines.length &&
        bodyLines[j] &&
        !isPdfHeading(bodyLines[j]) &&
        !PDF_CLAUSE_RE.test(bodyLines[j]) &&
        PDF_VALUE_CELL_RE.test(bodyLines[j + 1])
      ) {
        rows.push([bodyLines[j], bodyLines[j + 1]]);
        j += 2;
      }
      if (rows.length >= 2) {
        blocks.push(
          <div className="doc-table-wrap" key={key++}>
            <table className="doc-table">
              <thead>
                <tr>
                  <th>{h1}</th>
                  <th>{h2}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(([c1, c2], ri) => (
                  <tr key={ri}>
                    <td>{c1}</td>
                    <td>{c2}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>,
        );
        i = j;
        continue;
      }
    }

    // 3-column ordinary activity table in BC-M04 ("Account type" / "Usual total..." / "Usual largest...")
    if (
      line === "Account type" &&
      i + 5 < bodyLines.length &&
      /^Usual /i.test(bodyLines[i + 1]) &&
      /^Usual /i.test(bodyLines[i + 2])
    ) {
      const headers = [bodyLines[i], bodyLines[i + 1], bodyLines[i + 2]];
      const rows: [string, string, string][] = [];
      let j = i + 3;
      while (j + 2 < bodyLines.length && PDF_VALUE_CELL_RE.test(bodyLines[j + 2])) {
        rows.push([bodyLines[j], bodyLines[j + 1], bodyLines[j + 2]]);
        j += 3;
      }
      if (rows.length >= 2) {
        blocks.push(
          <div className="doc-table-wrap" key={key++}>
            <table className="doc-table">
              <thead>
                <tr>
                  {headers.map((h, ci) => (
                    <th key={ci}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r, ri) => (
                  <tr key={ri}>
                    {r.map((cell, ci) => (
                      <td key={ci}>{cell}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>,
        );
        i = j;
        continue;
      }
    }

    // Paragraph (rejoining soft PDF line wraps without collapsing short table cells)
    let text = line;
    i++;
    while (i < bodyLines.length && shouldJoinPdfLine(text, bodyLines[i])) {
      text += " " + bodyLines[i];
      i++;
    }
    const leadIn = text.match(/^(What [a-z ]{2,24}\.|Note\.|Important\.|Summary\.)\s+(.+)$/);
    if (leadIn) {
      blocks.push(
        <p key={key++}>
          <strong>{leadIn[1]}</strong> {leadIn[2]}
        </p>,
      );
    } else if (/^(What [a-z ]{2,24}|Note|Important|Summary)\.$/.test(text)) {
      blocks.push(
        <div key={key++} role="heading" aria-level={4} className="doc-h3">
          {text.replace(/\.$/, "")}
        </div>,
      );
    } else {
      blocks.push(<p key={key++}>{text}</p>);
    }
  }

  return (
    <div className="doc-prose">
      {meta.length > 0 && (
        <dl className="doc-meta-grid">
          {meta.map(([k, v], idx) => (
            <div key={idx}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      )}
      {blocks}
    </div>
  );
}

function DocBody({ doc }: { doc: Document }) {
  if (!doc.raw_text?.trim()) {
    return <p className="doc-empty">Document text has not been extracted yet.</p>;
  }
  const fmt = (doc.source_format || "").toUpperCase();
  return fmt === "PDF" || fmt === "SCAN"
    ? renderPdf(doc)
    : renderMarkdown(doc.raw_text, doc.title);
}

function languageLabel(lang: string): string {
  if (!lang) return "";
  return lang
    .split(",")
    .map((p) => {
      const t = p.trim().toLowerCase();
      if (t === "en") return "English";
      if (t === "bn") return "Bangla";
      return t.toUpperCase();
    })
    .join(" · ");
}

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
          <div className="doc-tools-right">
            <span className="doc-count">
              {docs.length === state.data.length
                ? `${docs.length} ${docs.length === 1 ? "document" : "documents"}`
                : `${docs.length} of ${state.data.length}`}
            </span>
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
        </div>
        {!docs.length && (
          <Empty>
            {state.data.length
              ? "No matching documents."
              : "Official documents will appear after import."}
          </Empty>
        )}
        {docs.map((d) => (
          <details
            key={d.id}
            className="doc-item"
            open={
              initial.trim() !== "" &&
              d.doc_id.toLowerCase() === initial.trim().toLowerCase()
            }
          >
            <summary className="row doc-summary">
              <FileText size={20} className="doc-icon" />
              <div className="grow min-w-0">
                <div className="doc-title-line">
                  <span className="doc-id">{d.doc_id}</span>
                  <strong>{d.title || d.bank_id}</strong>
                </div>
                <p>
                  {d.bank_id} ·{" "}
                  {d.baseline
                    ? "Baseline"
                    : (d.city_run_id || "Update") +
                      (d.epoch != null ? " · Epoch " + d.epoch : "")}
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
              <ChevronDown size={18} className="doc-chevron" />
            </summary>
            <article className="doc-sheet">
              <div className="doc-pills">
                {d.source_format && (
                  <span className="doc-pill">{d.source_format}</span>
                )}
                {d.language && (
                  <span className="doc-pill">{languageLabel(d.language)}</span>
                )}
                {d.supersedes_doc_id && (
                  <span className="doc-pill">
                    Replaces {d.supersedes_doc_id}
                  </span>
                )}
                {d.withdrawn_at && (
                  <span className="doc-pill warn">
                    Withdrawn {stamp(d.withdrawn_at)}
                  </span>
                )}
              </div>
              <DocBody doc={d} />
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
        <p role="status" className="status-ok mb-4">
          {success}
        </p>
      )}
      {editing !== undefined && (
        <form
          key={editing ? editing.id : "new"}
          className="panel p-6"
          onSubmit={save}
        >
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
