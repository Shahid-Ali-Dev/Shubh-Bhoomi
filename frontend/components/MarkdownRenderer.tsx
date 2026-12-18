// frontend/components/MarkdownRenderer.tsx
"use client";

import React from "react";
import { ExternalLink } from "lucide-react";

function renderInline(text: string): React.ReactNode[] {
  // Ordered by precedence: markdown links, bare URLs, bold, inline code, strikethrough, italic
  const tokenRegex =
    /(\[[^\]]+\]\((?:https?:\/\/|mailto:)[^)]+\)|https?:\/\/[^\s)<>]+|\*\*[^*\n]+?\*\*|__[^_\n]+?__|`[^`\n]+?`|~~[^~\n]+?~~|\*[^*\n]+?\*|(?<!\w)_[^_\n]+?_(?!\w))/g;

  const nodes: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = tokenRegex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }

    const token = match[0];
    const key = `${match.index}-${token.length}`;

    if (token.startsWith("[")) {
      const m = /^\[([^\]]+)\]\(((?:https?:\/\/|mailto:)[^)]+)\)$/.exec(token);
      if (m) {
        const isMail = m[2].startsWith("mailto:");
        nodes.push(
          <a
            key={key}
            href={m[2]}
            target={isMail ? undefined : "_blank"}
            rel={isMail ? undefined : "noopener noreferrer"}
            className="inline-flex items-center gap-0.5 font-medium text-[#1D4ED8] underline decoration-blue-300 underline-offset-2 hover:text-blue-900"
          >
            {m[1]}
            {!isMail ? <ExternalLink className="inline h-2.5 w-2.5 shrink-0" /> : null}
          </a>
        );
      } else {
        nodes.push(token);
      }
    } else if (token.startsWith("http://") || token.startsWith("https://")) {
      const cleanUrl = token.replace(/[.,;:!?]+$/, "");
      const trailing = token.slice(cleanUrl.length);
      nodes.push(
        <a
          key={key}
          href={cleanUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-0.5 break-all font-medium text-[#1D4ED8] underline decoration-blue-300 underline-offset-2 hover:text-blue-900"
        >
          {cleanUrl}
          <ExternalLink className="inline h-2.5 w-2.5 shrink-0" />
        </a>
      );
      if (trailing) nodes.push(trailing);
    } else if (
      (token.startsWith("**") && token.endsWith("**")) ||
      (token.startsWith("__") && token.endsWith("__"))
    ) {
      nodes.push(
        <strong key={key} className="font-semibold text-slate-900">
          {renderInline(token.slice(2, -2))}
        </strong>
      );
    } else if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={key}
          className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-800"
        >
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith("~~") && token.endsWith("~~")) {
      nodes.push(
        <del key={key} className="text-slate-400">
          {renderInline(token.slice(2, -2))}
        </del>
      );
    } else if (
      (token.startsWith("*") && token.endsWith("*")) ||
      (token.startsWith("_") && token.endsWith("_"))
    ) {
      nodes.push(
        <em key={key} className="italic text-slate-700">
          {renderInline(token.slice(1, -1))}
        </em>
      );
    } else {
      nodes.push(token);
    }

    lastIndex = tokenRegex.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }

  return nodes;
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((cell) => cell.trim());
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes("|") || !trimmed.includes("-")) return false;
  const cells = splitTableRow(trimmed);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function parseAlignments(separatorLine: string): Array<"left" | "center" | "right"> {
  return splitTableRow(separatorLine).map((cell) => {
    if (cell.startsWith(":") && cell.endsWith(":")) return "center";
    if (cell.endsWith(":")) return "right";
    return "left";
  });
}

function isHeading(line: string): boolean {
  return /^#{1,6}\s+/.test(line.trim());
}

function isBulletLine(line: string): boolean {
  return /^[-*•+]\s+/.test(line.trim());
}

function isNumberedLine(line: string): boolean {
  // Supports both "1. Item" and "1.Item"
  return /^\d+\.(?:\s+|\S)/.test(line.trim());
}

export default function MarkdownRenderer({ content }: { content: string }) {
  const lines = content.split(/\r?\n/);
  const blocks: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const line = raw.trim();

    if (!line) {
      i += 1;
      continue;
    }

    // Fenced code block ```
    if (line.startsWith("```")) {
      const lang = line.slice(3).trim();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push(
        <div key={`code-${i}`} className="my-2 overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
          {lang ? (
            <div className="border-b border-slate-800 px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              {lang}
            </div>
          ) : null}
          <pre className="overflow-x-auto p-3 font-mono text-[11px] leading-relaxed text-slate-200">
            <code>{codeLines.join("\n")}</code>
          </pre>
        </div>
      );
      continue;
    }

    // Horizontal rule
    if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(line)) {
      blocks.push(<hr key={`hr-${i}`} className="my-2.5 border-slate-200" />);
      i += 1;
      continue;
    }

    // Headings # .. ######
    const headingMatch = /^(#{1,6})\s+(.*)$/.exec(line);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const text = headingMatch[2];
      const cls =
        level <= 2
          ? "pt-2 text-[13.5px] font-bold text-slate-900"
          : level === 3
            ? "pt-1.5 text-[13px] font-bold text-[#1B365D]"
            : "pt-1.5 text-xs font-bold text-slate-900";
      blocks.push(
        <p key={`h-${i}`} className={cls}>
          {renderInline(text)}
        </p>
      );
      i += 1;
      continue;
    }

    // GFM Table: header line with | followed by separator line
    if (
      line.includes("|") &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1])
    ) {
      const headers = splitTableRow(line);
      const alignments = parseAlignments(lines[i + 1]);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length) {
        const rowTrim = lines[i].trim();
        if (!rowTrim || !rowTrim.includes("|")) break;
        rows.push(splitTableRow(rowTrim));
        i += 1;
      }

      blocks.push(
        <div
          key={`tbl-${i}`}
          className="my-2.5 overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-2xs"
        >
          <table className="w-full min-w-[420px] border-collapse text-left text-[11.5px]">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50">
                {headers.map((h, ci) => (
                  <th
                    key={ci}
                    style={{ textAlign: alignments[ci] || "left" }}
                    className="px-3 py-2 font-semibold text-slate-800 whitespace-nowrap"
                  >
                    {renderInline(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((r, ri) => (
                <tr key={ri} className="align-top transition hover:bg-slate-50/70">
                  {headers.map((_, ci) => (
                    <td
                      key={ci}
                      style={{ textAlign: alignments[ci] || "left" }}
                      className="px-3 py-2 leading-relaxed text-slate-700"
                    >
                      {renderInline(r[ci] || "")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Blockquote >
    if (line.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i += 1;
      }
      blocks.push(
        <blockquote
          key={`bq-${i}`}
          className="my-1.5 border-l-2 border-[#0F766E] bg-teal-50/50 py-1.5 pr-3 pl-3 text-xs italic text-slate-700"
        >
          {renderInline(quoteLines.join(" "))}
        </blockquote>
      );
      continue;
    }

    // Unordered list
    if (isBulletLine(line)) {
      const items: string[] = [];
      while (i < lines.length && isBulletLine(lines[i])) {
        items.push(lines[i].trim().replace(/^[-*•+]\s+/, ""));
        i += 1;
      }
      blocks.push(
        <ul key={`ul-${i}`} className="my-1 space-y-1.5 pl-1">
          {items.map((item, idx) => (
            <li key={idx} className="flex items-start gap-2">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[#0F766E]" />
              <span className="min-w-0 flex-1">{renderInline(item)}</span>
            </li>
          ))}
        </ul>
      );
      continue;
    }

    // Ordered list (handles "1. text" and "1.text")
    if (isNumberedLine(line)) {
      const items: Array<{ num: string; text: string }> = [];
      while (i < lines.length && isNumberedLine(lines[i])) {
        const m = /^(\d+)\.\s*(.*)$/.exec(lines[i].trim());
        if (m) {
          items.push({ num: m[1], text: m[2] });
        }
        i += 1;
      }
      blocks.push(
        <ol key={`ol-${i}`} className="my-1 space-y-1.5 pl-1">
          {items.map((item, idx) => (
            <li key={idx} className="flex items-start gap-2">
              <span className="shrink-0 font-semibold text-[#1B365D] tabular-nums">
                {item.num}.
              </span>
              <span className="min-w-0 flex-1">{renderInline(item.text)}</span>
            </li>
          ))}
        </ol>
      );
      continue;
    }

    // Normal paragraph (consume consecutive non-special lines)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const cur = lines[i].trim();
      if (
        !cur ||
        cur.startsWith("```") ||
        cur.startsWith(">") ||
        isHeading(cur) ||
        isBulletLine(cur) ||
        isNumberedLine(cur) ||
        (cur.includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
      ) {
        break;
      }
      paraLines.push(cur);
      i += 1;
    }

    blocks.push(
      <p key={`p-${i}`} className="leading-relaxed">
        {renderInline(paraLines.join(" "))}
      </p>
    );
  }

  return <div className="space-y-2 text-[12.5px] text-slate-700">{blocks}</div>;
}
