/**
 * Markdown -> Publication-Ready HTML converter for Google Drive HTML-to-Google-Docs import,
 * plus Post-Write Formatting Drift validator.
 *
 * Mirror of the logic embedded inside n8n/gtm_multi_agent_workflow.json so it can be
 * unit-tested directly against real or fixture GTM Markdown outputs.
 */

'use strict';

// Use Unicode Private Use Area sentinels with ZERO Markdown/HTML syntax characters
// so bold (__...__), italic (_..._), and HTML escaping can NEVER corrupt placeholders.
const BR_SENTINEL = '\uE000BR\uE001';
const LINK_SENTINEL_PREFIX = '\uE000LINK';
const LINK_SENTINEL_SUFFIX = '\uE001';

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function stripTrailingChatter(md) {
  const lines = String(md || '').replace(/\r\n/g, '\n').split('\n');
  while (lines.length > 0) {
    const last = lines[lines.length - 1].trim();
    if (
      last === '' ||
      /^---+$/.test(last) ||
      /^\*end of gtm strategy document\*$/i.test(last) ||
      /^if you (?:need|want|would like) me to\b/i.test(last) ||
      /^let me know if you\b/i.test(last) ||
      /^please let me know\b/i.test(last)
    ) {
      lines.pop();
    } else {
      break;
    }
  }
  return lines.join('\n').trim();
}

function formatInline(rawText, options = {}) {
  const { inTableCell = false } = options;

  // Normalize raw or already-escaped <br> tags into a safe non-Markdown sentinel
  let text = String(rawText || '')
    .replace(/&lt;\s*br\s*\/?\s*&gt;/gi, BR_SENTINEL)
    .replace(/<\s*br\s*\/?\s*>/gi, BR_SENTINEL);

  text = escapeHtml(text);

  // Protect Markdown links [label](url) using PUA sentinels
  const links = [];
  text = text.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_m, label, url) => {
    const idx = links.length;
    links.push(`<a href="${url}" style="color:#1a56db;text-decoration:underline;">${label}</a>`);
    return `${LINK_SENTINEL_PREFIX}${idx}${LINK_SENTINEL_SUFFIX}`;
  });

  // Inline code
  text = text.replace(
    /`([^`]+)`/g,
    '<code style="background:#f1f5f9;padding:1px 4px;font-family:monospace;font-size:9.5pt;">$1</code>'
  );

  // Bold (**text** or __text__)
  text = text.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  text = text.replace(/(^|[\s(>])__([^_\n]+)__(?=[\s.,;:!?)<]|$)/g, '$1<strong>$2</strong>');

  // Italic (*text* or _text_) — avoid matching inside words/URLs
  text = text.replace(/(^|[\s(>])\*([^*\n]+)\*(?=[\s.,;:!?)<]|$)/g, '$1<em>$2</em>');
  text = text.replace(/(^|[\s(>])_([^_\n]+)_(?=[\s.,;:!?)<]|$)/g, '$1<em>$2</em>');

  // Linkify bare URLs (not already replaced)
  text = text.replace(
    /(https?:\/\/[^\s<)]+)/g,
    '<a href="$1" style="color:#1a56db;text-decoration:underline;">$1</a>'
  );

  // Restore protected links
  text = text.replace(
    new RegExp(`${LINK_SENTINEL_PREFIX}(\\d+)${LINK_SENTINEL_SUFFIX}`, 'g'),
    (_m, idx) => links[Number(idx)] || ''
  );

  // Render line breaks inside table cells as clean stacked paragraphs/bullets so
  // Google Docs, .docx, and PDF exports never show raw markers or awkward wrapping.
  if (inTableCell && text.includes(BR_SENTINEL)) {
    const parts = text
      .split(BR_SENTINEL)
      .map((p) => p.trim())
      .filter(Boolean);
    const isBulletList = parts.every((p) => /^[-*•]\s+/.test(p));
    if (isBulletList) {
      const lis = parts
        .map((p) => `<li style="margin:0 0 2px 0;">${p.replace(/^[-*•]\s+/, '')}</li>`)
        .join('');
      return `<ul style="margin:0;padding-left:16px;">${lis}</ul>`;
    }
    return parts
      .map((p) => {
        const cleaned = p.replace(/^[-*]\s+/, '&#8226; ');
        return `<p style="margin:0 0 3px 0;">${cleaned}</p>`;
      })
      .join('');
  }

  // Fallback for inline <br> outside table cells
  return text.replace(new RegExp(BR_SENTINEL, 'g'), '<br/>');
}

function isTableSeparator(line) {
  return /^\s*\|?\s*:?[-–—]{1,}:?\s*(\|\s*:?[-–—]{1,}:?\s*)+\|?\s*$/.test(line);
}

function isPipeRow(line) {
  const t = String(line || '').trim();
  if (!t || !t.includes('|')) return false;
  // Require at least 2 pipes or outer pipes so plain text like "A | B" in metadata isn't misread
  const pipeCount = (t.match(/\|/g) || []).length;
  return pipeCount >= 2 && (t.startsWith('|') || t.endsWith('|') || pipeCount >= 3);
}

function splitTableRow(line) {
  let trimmed = String(line || '').trim();
  if (trimmed.startsWith('|')) trimmed = trimmed.slice(1);
  if (trimmed.endsWith('|')) trimmed = trimmed.slice(0, -1);
  return trimmed.split('|').map((cell) => cell.trim());
}

function renderHtmlTable(headers, rows) {
  const thead =
    '<thead><tr>' +
    headers
      .map(
        (h) =>
          `<th style="background-color:#e2e8f0;color:#0f172a;font-weight:bold;text-align:left;padding:6px 8px;border:1px solid #cbd5e1;font-size:9.5pt;">${formatInline(h, { inTableCell: true })}</th>`
      )
      .join('') +
    '</tr></thead>';

  const tbody =
    '<tbody>' +
    rows
      .map((row, rIdx) => {
        const bg = rIdx % 2 === 1 ? '#f8fafc' : '#ffffff';
        const cells = headers
          .map((_h, cIdx) => {
            const cellVal = row[cIdx] !== undefined ? row[cIdx] : '';
            return `<td style="background-color:${bg};padding:6px 8px;border:1px solid #cbd5e1;vertical-align:top;font-size:9.5pt;">${formatInline(cellVal, { inTableCell: true })}</td>`;
          })
          .join('');
        return `<tr>${cells}</tr>`;
      })
      .join('') +
    '</tbody>';

  return `<table style="border-collapse:collapse;width:100%;margin:10px 0 14px 0;">${thead}${tbody}</table>`;
}

function markdownToHtmlBody(markdown) {
  const lines = stripTrailingChatter(markdown).split('\n');
  const html = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Horizontal rules / ASCII bars (---, ***, ===)
    if (/^(-{3,}|\*{3,}|_{3,}|={5,})$/.test(trimmed)) {
      html.push('<hr style="border:none;border-top:1px solid #d0d7de;margin:14px 0;"/>');
      i += 1;
      continue;
    }

    // Headings (# .. ####)
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.*)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const content = formatInline(headingMatch[2].replace(/\s+#+\s*$/, ''));
      const styles = {
        1: 'font-size:18pt;color:#0f172a;margin:20px 0 8px 0;border-bottom:2px solid #1e3a8a;padding-bottom:4px;',
        2: 'font-size:14pt;color:#1e3a8a;margin:18px 0 6px 0;',
        3: 'font-size:11.5pt;color:#334155;margin:12px 0 4px 0;',
        4: 'font-size:10.5pt;color:#475569;margin:10px 0 4px 0;',
      };
      html.push(`<h${level} style="${styles[level]}">${content}</h${level}>`);
      i += 1;
      continue;
    }

    // Standard pipe table (header row + optional blank line + separator row)
    let sepIdx = -1;
    if (trimmed.includes('|')) {
      if (i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
        sepIdx = i + 1;
      } else if (
        i + 2 < lines.length &&
        lines[i + 1].trim() === '' &&
        isTableSeparator(lines[i + 2])
      ) {
        sepIdx = i + 2;
      }
    }
    if (sepIdx !== -1) {
      const headers = splitTableRow(trimmed);
      i = sepIdx + 1;
      const rows = [];
      while (i < lines.length && lines[i].trim().includes('|') && !isTableSeparator(lines[i])) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      html.push(renderHtmlTable(headers, rows));
      continue;
    }

    // Fallback: consecutive pipe-delimited rows even if LLM omitted the separator row
    if (isPipeRow(trimmed) && i + 1 < lines.length && isPipeRow(lines[i + 1])) {
      const headers = splitTableRow(trimmed);
      i += 1;
      const rows = [];
      while (i < lines.length && isPipeRow(lines[i])) {
        if (!isTableSeparator(lines[i])) {
          rows.push(splitTableRow(lines[i]));
        }
        i += 1;
      }
      html.push(renderHtmlTable(headers, rows));
      continue;
    }

    // Bulleted list (with nested sub-bullets)
    if (/^\s*[-*•]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
        const m = lines[i].match(/^(\s*)[-*•]\s+(.*)$/);
        const indent = m[1].replace(/\t/g, '  ').length;
        const text = formatInline(m[2]);
        if (indent >= 2 && items.length > 0) {
          items[items.length - 1].children.push(text);
        } else {
          items.push({ text, children: [] });
        }
        i += 1;
      }
      const listHtml = items
        .map((item) => {
          const sub =
            item.children.length > 0
              ? '<ul style="margin:3px 0 4px 18px;">' +
                item.children.map((c) => `<li style="margin:2px 0;">${c}</li>`).join('') +
                '</ul>'
              : '';
          return `<li style="margin:3px 0;">${item.text}${sub}</li>`;
        })
        .join('');
      html.push(`<ul style="margin:6px 0 10px 18px;">${listHtml}</ul>`);
      continue;
    }

    // Numbered list
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        const m = lines[i].match(/^\s*\d+\.\s+(.*)$/);
        items.push(`<li style="margin:3px 0;">${formatInline(m[1])}</li>`);
        i += 1;
      }
      html.push(`<ol style="margin:6px 0 10px 18px;">${items.join('')}</ol>`);
      continue;
    }

    // Paragraph (collect consecutive plain lines)
    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() !== '' &&
      !/^(#{1,4})\s+/.test(lines[i].trim()) &&
      !/^(-{3,}|\*{3,}|_{3,}|={5,})$/.test(lines[i].trim()) &&
      !/^\s*[-*•]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i]) &&
      !(lines[i].trim().includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1])) &&
      !(isPipeRow(lines[i]) && i + 1 < lines.length && isPipeRow(lines[i + 1]))
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    html.push(
      `<p style="margin:6px 0 10px 0;line-height:1.45;">${formatInline(paraLines.join(' '))}</p>`
    );
  }

  return html.join('\n');
}

/**
 * Removes sections from Analyst output that are already covered in the Strategy document
 * (for example, duplicate Competitor Comparison tables if Strategy already rendered one,
 * or trailing "Key Market Insights" summaries that restate Sections 3-8).
 */
function deduplicateAppendixMarkdown(analystMarkdown, strategyMarkdown) {
  const cleaned = stripTrailingChatter(analystMarkdown);
  const sec5Match = String(strategyMarkdown || '').match(
    /##\s*5\.[^\n]*\n([\s\S]*?)(?=\n##\s+\d+\.|$)/i
  );
  const sec5Body = sec5Match ? sec5Match[1] : '';
  const strategyHasCompTable = /\|[^\n]+\|\r?\n\|[\s:-]+\|/.test(sec5Body);
  const strategyHasPricingTable =
    strategyHasCompTable && /entry tier|pricing model/i.test(sec5Body);
  const sec5Lower = sec5Body.toLowerCase();

  // Split Analyst output into subsections by ### headings
  const sections = cleaned.split(/(?=^###\s+)/m).filter((s) => s.trim());
  const kept = sections.filter((sec) => {
    const firstLine = (sec.split('\n')[0] || '').toLowerCase();
    // Always skip Key Market Insights / White-Space section in Appendix A since Strategy synthesizes it
    if (firstLine.includes('key market insights') || firstLine.includes('white-space')) {
      return false;
    }
    // If Strategy Section 5 already included a full Competitor table, skip duplicate Competitor Comparison Table
    if (strategyHasCompTable && firstLine.includes('competitor comparison table')) {
      return false;
    }
    // Keep Pricing Matrix unless Strategy Section 5 already includes identical full tier matrix
    if (strategyHasPricingTable && firstLine.includes('pricing matrix') && sec5Lower.includes('entry tier')) {
      return false;
    }
    return true;
  });

  return kept.join('\n\n').trim();
}

function buildRichGtmHtml({
  docTitle,
  generatedIso,
  runId,
  totalLatencyMinutes,
  totalCostUsd,
  strategyMarkdown,
  analystMarkdown,
}) {
  const strategyHtml = markdownToHtmlBody(strategyMarkdown);
  const dedupedAnalyst = deduplicateAppendixMarkdown(analystMarkdown, strategyMarkdown);
  const analystHtml = dedupedAnalyst ? markdownToHtmlBody(dedupedAnalyst) : '';

  const parts = [
    '<!DOCTYPE html>',
    '<html lang="en">',
    '<head>',
    '<meta charset="utf-8"/>',
    `<title>${escapeHtml(docTitle)}</title>`,
    '</head>',
    '<body style="font-family:Arial,Helvetica,sans-serif;font-size:10.5pt;color:#1e293b;line-height:1.45;">',
    `<h1 style="font-size:20pt;color:#0f172a;margin:0 0 6px 0;">${escapeHtml(docTitle)}</h1>`,
    `<p style="font-size:9.5pt;color:#475569;margin:0 0 14px 0;"><strong>Generated:</strong> ${escapeHtml(generatedIso)} &nbsp;|&nbsp; <strong>Run ID:</strong> ${escapeHtml(runId)} &nbsp;|&nbsp; <strong>Total Latency:</strong> ${escapeHtml(totalLatencyMinutes)} min &nbsp;|&nbsp; <strong>Est. Cost:</strong> $${escapeHtml(totalCostUsd)}</p>`,
    '<hr style="border:none;border-top:2px solid #1e3a8a;margin:0 0 16px 0;"/>',
    strategyHtml,
  ];

  if (analystHtml) {
    parts.push(
      '<hr style="border:none;border-top:2px solid #1e3a8a;margin:24px 0 12px 0;"/>',
      '<h1 style="font-size:16pt;color:#0f172a;margin:8px 0 10px 0;">Appendix A — Analyst Competitive Tables &amp; Frameworks</h1>',
      analystHtml
    );
  }

  parts.push('</body>', '</html>');
  return parts.join('\n');
}

function validateWrittenDocText(plainText, expectedEvidenceIds, expectedUrls, requiredSectionTitles) {
  const driftPatterns = [
    { name: 'raw_markdown_heading', regex: /(^|\n)\s*#{1,6}\s+\S/ },
    { name: 'raw_markdown_table_separator', regex: /\|[\s:-]{3,}\|/ },
    { name: 'raw_pipe_table_row', regex: /(^|\n)\s*\|[^|\n]+\|[^|\n]+\|/ },
    { name: 'raw_ascii_divider', regex: /={5,}/ },
    { name: 'raw_bold_markers', regex: /\*\*[^*\n]+\*\*/ },
    { name: 'raw_html_br_tag', regex: /<br\s*\/?>/i },
    { name: 'raw_markdown_link', regex: /\[[^\]]+\]\(https?:\/\/[^\s)]+\)/ },
    { name: 'leaked_internal_placeholder', regex: /(CAPSTONE_BR|CAPSTONE_LINK|__CAPSTONE|\uE000|\uE001)/i },
  ];

  const driftViolations = driftPatterns
    .filter((p) => p.regex.test(plainText))
    .map((p) => p.name);

  const upperText = String(plainText || '').toUpperCase();
  const missingEvidenceIds = (expectedEvidenceIds || []).filter(
    (id) => !upperText.includes(String(id).toUpperCase())
  );
  const missingSections = (requiredSectionTitles || []).filter((title) => !plainText.includes(title));

  return {
    drift_violations: driftViolations,
    zero_raw_markdown_drift: driftViolations.length === 0,
    expected_evidence_ids_count: (expectedEvidenceIds || []).length,
    missing_evidence_ids: missingEvidenceIds,
    all_evidence_ids_intact: missingEvidenceIds.length === 0,
    missing_sections: missingSections,
    all_sections_intact: missingSections.length === 0,
    expected_urls_count: (expectedUrls || []).length,
  };
}

module.exports = {
  stripTrailingChatter,
  formatInline,
  markdownToHtmlBody,
  deduplicateAppendixMarkdown,
  buildRichGtmHtml,
  validateWrittenDocText,
};
