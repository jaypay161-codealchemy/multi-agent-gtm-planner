"""Publication-ready Markdown->HTML converter, Google Docs/PDF exporter, and Post-Write Validator.

Ports Scope 1's battle-tested Unicode PUA sentinel HTML pipeline so Google Docs native conversion
never leaks raw Markdown tokens (`##`, `|---|`, `**`, `<br>`) or internal markers (`__CAPSTONE_BR`).
"""

from __future__ import annotations

import html as html_lib
import io
import logging
import re
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from crewai_gtm.config import Settings
from crewai_gtm.logging_utils import log_event, retry_sync_with_backoff
from crewai_gtm.models import DocsExportResult, FormattingDriftAudit

# Unicode Private Use Area sentinels with ZERO Markdown/HTML syntax characters
BR_SENTINEL = "\uE000BR\uE001"
LINK_SENTINEL_PREFIX = "\uE000LINK"
LINK_SENTINEL_SUFFIX = "\uE001"

GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/documents",
]

REQUIRED_SECTION_TITLES = [
    "1. Executive Summary",
    "2. Ideal Customer Profiles",
    "3. Value Proposition",
    "4. Positioning",
    "5. Competitive Landscape",
    "6. Channel Strategy",
    "7. 30 / 60 / 90-Day Launch Plan",
    "8. KPIs, Risks & Mitigations",
    "9. Verified Evidence",
]

DRIFT_CHECKS: list[tuple[str, re.Pattern[str]]] = [
    ("raw_markdown_heading", re.compile(r"(^|\n)\s*#{1,6}\s+\S")),
    ("raw_markdown_table_separator", re.compile(r"\|[ \t]*:?-{2,}:?[ \t]*\|")),
    ("raw_pipe_table_row", re.compile(r"(^|\n)\s*\|[^|\n]+\|[^|\n]+\|")),
    ("raw_ascii_divider", re.compile(r"={5,}")),
    ("raw_bold_markers", re.compile(r"\*\*[^*\n]+\*\*")),
    ("raw_html_br_tag", re.compile(r"<br\s*/?>", re.IGNORECASE)),
    ("raw_markdown_link", re.compile(r"\[[^\]]+\]\(https?://[^\s)]+\)")),
    (
        "leaked_internal_placeholder",
        re.compile(r"(CAPSTONE_BR|CAPSTONE_LINK|__CAPSTONE|\uE000|\uE001)", re.IGNORECASE),
    ),
]


def escape_html(value: Any) -> str:
    return html_lib.escape(str(value), quote=True)


def strip_trailing_chatter(markdown: str) -> str:
    """Remove trailing LLM conversational closings or dangling dividers."""
    lines = str(markdown or "").replace("\r\n", "\n").split("\n")
    chatter_patterns = (
        re.compile(r"^---+$"),
        re.compile(r"^\*end of gtm strategy document\*$", re.IGNORECASE),
        re.compile(r"^if you (?:need|want|would like) me to\b", re.IGNORECASE),
        re.compile(r"^let me know if you\b", re.IGNORECASE),
        re.compile(r"^please let me know\b", re.IGNORECASE),
    )
    while lines:
        last = lines[-1].strip()
        if last == "" or any(pat.match(last) for pat in chatter_patterns):
            lines.pop()
        else:
            break
    return "\n".join(lines).strip()


def format_inline(raw_text: str, *, in_table_cell: bool = False) -> str:
    """Format inline Markdown into clean HTML using PUA sentinels (zero placeholder corruption)."""
    text = str(raw_text or "")
    text = re.sub(r"&lt;\s*br\s*/?\s*&gt;", BR_SENTINEL, text, flags=re.IGNORECASE)
    text = re.sub(r"<\s*br\s*/?\s*>", BR_SENTINEL, text, flags=re.IGNORECASE)
    text = escape_html(text)

    links: list[str] = []

    def _stash_link(match: re.Match[str]) -> str:
        label, url = match.group(1), match.group(2)
        idx = len(links)
        links.append(f'<a href="{url}" style="color:#1a56db;text-decoration:underline;">{label}</a>')
        return f"{LINK_SENTINEL_PREFIX}{idx}{LINK_SENTINEL_SUFFIX}"

    text = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", _stash_link, text)
    text = re.sub(
        r"`([^`]+)`",
        r'<code style="background:#f1f5f9;padding:1px 4px;font-family:monospace;font-size:9.5pt;">\1</code>',
        text,
    )
    text = re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(
        r"(^|[\s(>])__([^_\n]+)__(?=[\s.,;:!?)<]|$)",
        r"\1<strong>\2</strong>",
        text,
    )
    text = re.sub(
        r"(^|[\s(>])\*([^*\n]+)\*(?=[\s.,;:!?)<]|$)",
        r"\1<em>\2</em>",
        text,
    )
    text = re.sub(
        r"(^|[\s(>])_([^_\n]+)_(?=[\s.,;:!?)<]|$)",
        r"\1<em>\2</em>",
        text,
    )
    text = re.sub(
        r"(https?://[^\s<)]+)",
        r'<a href="\1" style="color:#1a56db;text-decoration:underline;">\1</a>',
        text,
    )
    text = re.sub(
        rf"{LINK_SENTINEL_PREFIX}(\d+){LINK_SENTINEL_SUFFIX}",
        lambda m: links[int(m.group(1))] if int(m.group(1)) < len(links) else "",
        text,
    )

    if in_table_cell and BR_SENTINEL in text:
        parts = [p.strip() for p in text.split(BR_SENTINEL) if p.strip()]
        if parts and all(re.match(r"^[-*•]\s+", p) for p in parts):
            lis = "".join(
                f'<li style="margin:0 0 2px 0;">{re.sub(r"^[-*•]\\s+", "", p)}</li>' for p in parts
            )
            return f'<ul style="margin:0;padding-left:16px;">{lis}</ul>'
        return "".join(
            f'<p style="margin:0 0 3px 0;">{re.sub(r"^[-*]\\s+", "&#8226; ", p)}</p>' for p in parts
        )

    return text.replace(BR_SENTINEL, "<br/>")


def _is_table_separator(line: str) -> bool:
    return bool(re.match(r"^\s*\|?\s*:?[-–—]{1,}:?\s*(\|\s*:?[-–—]{1,}:?\s*)+\|?\s*$", line))


def _is_pipe_row(line: str) -> bool:
    trimmed = str(line or "").strip()
    if not trimmed or "|" not in trimmed:
        return False
    pipe_count = trimmed.count("|")
    return pipe_count >= 2 and (
        trimmed.startswith("|") or trimmed.endswith("|") or pipe_count >= 3
    )


def _split_table_row(line: str) -> list[str]:
    trimmed = str(line or "").strip()
    if trimmed.startswith("|"):
        trimmed = trimmed[1:]
    if trimmed.endswith("|"):
        trimmed = trimmed[:-1]
    return [cell.strip() for cell in trimmed.split("|")]


def _render_html_table(headers: list[str], rows: list[list[str]]) -> str:
    thead = (
        "<thead><tr>"
        + "".join(
            '<th style="background-color:#e2e8f0;color:#0f172a;font-weight:bold;text-align:left;'
            f'padding:6px 8px;border:1px solid #cbd5e1;font-size:9.5pt;">{format_inline(h, in_table_cell=True)}</th>'
            for h in headers
        )
        + "</tr></thead>"
    )
    body_rows = []
    for r_idx, row in enumerate(rows):
        bg = "#f8fafc" if r_idx % 2 == 1 else "#ffffff"
        cells = []
        for c_idx in range(len(headers)):
            val = row[c_idx] if c_idx < len(row) else ""
            cells.append(
                f'<td style="background-color:{bg};padding:6px 8px;border:1px solid #cbd5e1;'
                f'vertical-align:top;font-size:9.5pt;">{format_inline(val, in_table_cell=True)}</td>'
            )
        body_rows.append("<tr>" + "".join(cells) + "</tr>")
    tbody = "<tbody>" + "".join(body_rows) + "</tbody>"
    return f'<table style="border-collapse:collapse;width:100%;margin:10px 0 14px 0;">{thead}{tbody}</table>'


def markdown_to_html_body(markdown: str) -> str:
    """Convert GTM/Analyst Markdown into clean semantic HTML for native Google Docs import."""
    lines = strip_trailing_chatter(markdown).split("\n")
    html_blocks: list[str] = []
    i = 0
    heading_styles = {
        1: "font-size:18pt;color:#0f172a;margin:20px 0 8px 0;border-bottom:2px solid #1e3a8a;padding-bottom:4px;",
        2: "font-size:14pt;color:#1e3a8a;margin:18px 0 6px 0;",
        3: "font-size:11.5pt;color:#334155;margin:12px 0 4px 0;",
        4: "font-size:10.5pt;color:#475569;margin:10px 0 4px 0;",
    }

    while i < len(lines):
        line = lines[i]
        trimmed = line.strip()
        if not trimmed:
            i += 1
            continue

        if re.match(r"^(-{3,}|\*{3,}|_{3,}|={5,})$", trimmed):
            html_blocks.append('<hr style="border:none;border-top:1px solid #d0d7de;margin:14px 0;"/>')
            i += 1
            continue

        heading_match = re.match(r"^(#{1,4})\s+(.*)$", trimmed)
        if heading_match:
            level = len(heading_match.group(1))
            content = format_inline(re.sub(r"\s+#+\s*$", "", heading_match.group(2)))
            html_blocks.append(f'<h{level} style="{heading_styles[level]}">{content}</h{level}>')
            i += 1
            continue

        sep_idx = -1
        if "|" in trimmed:
            if i + 1 < len(lines) and _is_table_separator(lines[i + 1]):
                sep_idx = i + 1
            elif (
                i + 2 < len(lines)
                and lines[i + 1].strip() == ""
                and _is_table_separator(lines[i + 2])
            ):
                sep_idx = i + 2

        if sep_idx != -1:
            headers = _split_table_row(trimmed)
            i = sep_idx + 1
            rows: list[list[str]] = []
            while i < len(lines) and "|" in lines[i].strip() and not _is_table_separator(lines[i]):
                rows.append(_split_table_row(lines[i]))
                i += 1
            html_blocks.append(_render_html_table(headers, rows))
            continue

        if _is_pipe_row(trimmed) and i + 1 < len(lines) and _is_pipe_row(lines[i + 1]):
            headers = _split_table_row(trimmed)
            i += 1
            rows = []
            while i < len(lines) and _is_pipe_row(lines[i]):
                if not _is_table_separator(lines[i]):
                    rows.append(_split_table_row(lines[i]))
                i += 1
            html_blocks.append(_render_html_table(headers, rows))
            continue

        if re.match(r"^\s*[-*•]\s+", line):
            items: list[dict[str, Any]] = []
            while i < len(lines) and re.match(r"^\s*[-*•]\s+", lines[i]):
                m = re.match(r"^(\s*)[-*•]\s+(.*)$", lines[i])
                assert m is not None
                indent = len(m.group(1).replace("\t", "  "))
                text = format_inline(m.group(2))
                if indent >= 2 and items:
                    items[-1]["children"].append(text)
                else:
                    items.append({"text": text, "children": []})
                i += 1
            list_html = []
            for item in items:
                sub = ""
                if item["children"]:
                    sub_lis = "".join(f'<li style="margin:2px 0;">{c}</li>' for c in item["children"])
                    sub = f'<ul style="margin:3px 0 4px 18px;">{sub_lis}</ul>'
                list_html.append(f'<li style="margin:3px 0;">{item["text"]}{sub}</li>')
            html_blocks.append(f'<ul style="margin:6px 0 10px 18px;">{"".join(list_html)}</ul>')
            continue

        if re.match(r"^\s*\d+\.\s+", line):
            ol_items = []
            while i < len(lines) and re.match(r"^\s*\d+\.\s+", lines[i]):
                m = re.match(r"^\s*\d+\.\s+(.*)$", lines[i])
                assert m is not None
                ol_items.append(f'<li style="margin:3px 0;">{format_inline(m.group(1))}</li>')
                i += 1
            html_blocks.append(f'<ol style="margin:6px 0 10px 18px;">{"".join(ol_items)}</ol>')
            continue

        para_lines = []
        while (
            i < len(lines)
            and lines[i].strip() != ""
            and not re.match(r"^(#{1,4})\s+", lines[i].strip())
            and not re.match(r"^(-{3,}|\*{3,}|_{3,}|={5,})$", lines[i].strip())
            and not re.match(r"^\s*[-*•]\s+", lines[i])
            and not re.match(r"^\s*\d+\.\s+", lines[i])
            and not ("|" in lines[i].strip() and i + 1 < len(lines) and _is_table_separator(lines[i + 1]))
            and not (_is_pipe_row(lines[i]) and i + 1 < len(lines) and _is_pipe_row(lines[i + 1]))
        ):
            para_lines.append(lines[i].strip())
            i += 1
        html_blocks.append(
            f'<p style="margin:6px 0 10px 0;line-height:1.45;">{format_inline(" ".join(para_lines))}</p>'
        )

    return "\n".join(html_blocks)


def deduplicate_appendix_markdown(analyst_markdown: str, strategy_markdown: str) -> str:
    """Skip Analyst sections already duplicated in Strategy Section 5 or trailing white-space summaries."""
    cleaned = strip_trailing_chatter(analyst_markdown)
    sec5_match = re.search(
        r"##\s*5\.[^\n]*\n([\s\S]*?)(?=\n##\s+\d+\.|$)",
        str(strategy_markdown or ""),
        flags=re.IGNORECASE,
    )
    sec5_body = sec5_match.group(1) if sec5_match else ""
    sec5_lower = sec5_body.lower()
    strategy_has_comp_table = bool(re.search(r"\|[^\n]+\|\r?\n\|[\s:-]+\|", sec5_body))
    strategy_has_pricing_table = strategy_has_comp_table and bool(
        re.search(r"entry tier|pricing model", sec5_body, flags=re.IGNORECASE)
    )

    sections = [s for s in re.split(r"(?=^###\s+)", cleaned, flags=re.MULTILINE) if s.strip()]
    kept = []
    for sec in sections:
        first_line = (sec.splitlines()[0] if sec.splitlines() else "").lower()
        if "key market insights" in first_line or "white-space" in first_line:
            continue
        if strategy_has_comp_table and "competitor comparison table" in first_line:
            continue
        if (
            strategy_has_pricing_table
            and "pricing matrix" in first_line
            and "entry tier" in sec5_lower
        ):
            continue
        kept.append(sec)
    return "\n\n".join(kept).strip()


def build_rich_gtm_html(
    *,
    doc_title: str,
    generated_iso: str,
    run_id: str,
    total_latency_minutes: float,
    total_cost_usd: float,
    strategy_markdown: str,
    analyst_markdown: str,
) -> str:
    """Assemble full publication-ready HTML for Google Drive HTML->Google Docs conversion."""
    strategy_html = markdown_to_html_body(strategy_markdown)
    deduped_analyst = deduplicate_appendix_markdown(analyst_markdown, strategy_markdown)
    analyst_html = markdown_to_html_body(deduped_analyst) if deduped_analyst else ""

    parts = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8"/>',
        f"<title>{escape_html(doc_title)}</title>",
        "</head>",
        '<body style="font-family:Arial,Helvetica,sans-serif;font-size:10.5pt;color:#1e293b;line-height:1.45;">',
        f'<h1 style="font-size:20pt;color:#0f172a;margin:0 0 6px 0;">{escape_html(doc_title)}</h1>',
        (
            '<p style="font-size:9.5pt;color:#475569;margin:0 0 14px 0;">'
            f"<strong>Generated:</strong> {escape_html(generated_iso)} &nbsp;|&nbsp; "
            f"<strong>Run ID:</strong> {escape_html(run_id)} &nbsp;|&nbsp; "
            f"<strong>Total Latency:</strong> {escape_html(total_latency_minutes)} min &nbsp;|&nbsp; "
            f"<strong>Est. Cost:</strong> ${escape_html(total_cost_usd)}</p>"
        ),
        '<hr style="border:none;border-top:2px solid #1e3a8a;margin:0 0 16px 0;"/>',
        strategy_html,
    ]
    if analyst_html:
        parts.extend(
            [
                '<hr style="border:none;border-top:2px solid #1e3a8a;margin:24px 0 12px 0;"/>',
                '<h1 style="font-size:16pt;color:#0f172a;margin:8px 0 10px 0;">'
                "Appendix A — Analyst Competitive Tables &amp; Frameworks</h1>",
                analyst_html,
            ]
        )
    parts.extend(["</body>", "</html>"])
    return "\n".join(parts)


def extract_expected_citations_and_urls(
    strategy_markdown: str, analyst_markdown: str
) -> tuple[list[str], list[str]]:
    """Extract unique EV-XXXXXXXX IDs and URLs expected to survive document export."""
    deduped = deduplicate_appendix_markdown(analyst_markdown, strategy_markdown)
    combined = f"{strategy_markdown}\n{deduped}"
    ev_ids = sorted({m.upper() for m in re.findall(r"EV-[A-F0-9]{8}", combined, flags=re.IGNORECASE)})
    urls = sorted(
        {
            re.sub(r"[.,;:]+$", "", u)
            for u in re.findall(r'https?://[^\s)\]>"]+', combined)
        }
    )
    return ev_ids, urls


def validate_written_doc_text(
    plain_text: str,
    *,
    expected_evidence_ids: list[str],
    expected_urls: list[str],
    required_section_titles: list[str] | None = None,
    native_headings_count: int = 0,
    native_tables_count: int = 0,
    native_links: set[str] | None = None,
) -> FormattingDriftAudit:
    """Validate rendered plain text + native structure against Scope 1 drift checks."""
    text = str(plain_text or "")
    required_sections = required_section_titles or REQUIRED_SECTION_TITLES
    links_set = native_links or set()

    drift_violations = [name for name, pattern in DRIFT_CHECKS if pattern.search(text)]
    upper_text = text.upper()
    missing_ev = [ev for ev in expected_evidence_ids if ev.upper() not in upper_text]
    missing_sections = [title for title in required_sections if title not in text]
    missing_links = [
        url for url in expected_urls if url not in links_set and url not in text
    ]

    return FormattingDriftAudit(
        zero_raw_markdown_drift=len(drift_violations) == 0,
        drift_violations=drift_violations,
        native_headings_count=native_headings_count,
        native_tables_count=native_tables_count,
        native_links_count=len(links_set),
        expected_evidence_ids_count=len(expected_evidence_ids),
        missing_evidence_ids=missing_ev,
        all_evidence_ids_intact=len(missing_ev) == 0,
        expected_urls_count=len(expected_urls),
        missing_links=missing_links,
        all_links_intact=len(missing_links) == 0,
        missing_sections=missing_sections,
        all_sections_intact=len(missing_sections) == 0,
    )


def validate_html_document(
    doc_html: str,
    *,
    expected_evidence_ids: list[str],
    expected_urls: list[str],
    required_section_titles: list[str] | None = None,
) -> FormattingDriftAudit:
    """Run post-write drift validation directly on the generated semantic HTML."""
    soup = BeautifulSoup(doc_html, "html.parser")
    native_headings_count = len(soup.find_all(["h1", "h2", "h3", "h4"]))
    native_tables_count = len(soup.find_all("table"))
    native_links = {
        re.sub(r"[.,;:]+$", "", str(a.get("href", "")).strip())
        for a in soup.find_all("a")
        if a.get("href")
    }
    plain_text = soup.get_text("\n")
    return validate_written_doc_text(
        plain_text,
        expected_evidence_ids=expected_evidence_ids,
        expected_urls=expected_urls,
        required_section_titles=required_section_titles,
        native_headings_count=native_headings_count,
        native_tables_count=native_tables_count,
        native_links=native_links,
    )


def extract_google_doc_structure(fetched_doc: dict[str, Any]) -> tuple[str, int, int, set[str]]:
    """Walk Google Docs API `documents.get` JSON and extract text, headings, tables, and links."""
    text_chunks: list[str] = []
    native_headings = 0
    native_tables = 0
    native_links: set[str] = set()

    def _walk(elements: list[dict[str, Any]]) -> None:
        nonlocal native_headings, native_tables
        for el in elements or []:
            if "paragraph" in el:
                para = el["paragraph"]
                style = (para.get("paragraphStyle") or {}).get("namedStyleType", "")
                if re.match(r"^HEADING_\d+$", style) or style == "TITLE":
                    native_headings += 1
                for pe in para.get("elements") or []:
                    text_run = pe.get("textRun") or {}
                    content = text_run.get("content")
                    if content:
                        text_chunks.append(content)
                    link_url = ((text_run.get("textStyle") or {}).get("link") or {}).get("url")
                    if link_url:
                        native_links.add(re.sub(r"[.,;:]+$", "", str(link_url)))
            elif "table" in el:
                native_tables += 1
                for row in el["table"].get("tableRows") or []:
                    for cell in row.get("tableCells") or []:
                        _walk(cell.get("content") or [])

    body = fetched_doc.get("body") or {}
    if isinstance(body.get("content"), list):
        _walk(body["content"])
    elif isinstance(fetched_doc.get("content"), str):
        text_chunks.append(fetched_doc["content"])

    return "".join(text_chunks), native_headings, native_tables, native_links


class GoogleDocsExporter:
    """Exports rich GTM HTML to Google Docs (with PDF option) and runs post-write validation."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        drive_service: Any = None,
        docs_service: Any = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self._drive_service = drive_service
        self._docs_service = docs_service
        self.logger = logger or logging.getLogger("crewai_gtm.gdocs_exporter")

    def _authenticate(self) -> tuple[Any, Any]:
        """Build authenticated Google Drive v3 and Google Docs v1 API clients via OAuth2."""
        if self._drive_service is not None and self._docs_service is not None:
            return self._drive_service, self._docs_service

        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        token_path = self.settings.google_token_path
        secret_path = self.settings.google_client_secret_path
        creds: Credentials | None = None

        if token_path.exists():
            creds = Credentials.from_authorized_user_file(str(token_path), GOOGLE_SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if secret_path is None or not secret_path.exists():
                    raise FileNotFoundError(
                        "Google OAuth client secret JSON not found. Place `.client_secret.json` in "
                        "the repository root or set GOOGLE_CLIENT_SECRET_PATH in `.env`."
                    )
                import json

                client_config = json.loads(secret_path.read_text(encoding="utf-8"))
                is_web_client = "web" in client_config and "installed" not in client_config
                oauth_port = self.settings.google_oauth_port if is_web_client else 0
                if is_web_client:
                    log_event(
                        self.logger,
                        f"Using Web OAuth client on fixed redirect URI http://localhost:{oauth_port}/ "
                        "(ensure this URI is listed under Authorized redirect URIs in Google Cloud Console)",
                        oauth_port=oauth_port,
                    )
                flow = InstalledAppFlow.from_client_secrets_file(str(secret_path), GOOGLE_SCOPES)
                creds = flow.run_local_server(port=oauth_port)

            token_path.parent.mkdir(parents=True, exist_ok=True)
            token_path.write_text(creds.to_json(), encoding="utf-8")

        self._drive_service = build("drive", "v3", credentials=creds, cache_discovery=False)
        self._docs_service = build("docs", "v1", credentials=creds, cache_discovery=False)
        return self._drive_service, self._docs_service

    def export(
        self,
        *,
        doc_title: str,
        doc_html: str,
        output_dir: Path,
        expected_evidence_ids: list[str],
        expected_urls: list[str],
        export_to_google_docs: bool = True,
        export_pdf: bool = True,
    ) -> DocsExportResult:
        """Persist HTML locally, optionally upload to Google Docs + PDF, and run Post-Write Validation."""
        output_dir.mkdir(parents=True, exist_ok=True)
        html_path = output_dir / "gtm_plan.html"
        html_path.write_text(doc_html, encoding="utf-8")

        if not export_to_google_docs:
            audit = validate_html_document(
                doc_html,
                expected_evidence_ids=expected_evidence_ids,
                expected_urls=expected_urls,
            )
            formatting_valid = (
                audit.zero_raw_markdown_drift
                and audit.all_evidence_ids_intact
                and audit.all_links_intact
                and audit.all_sections_intact
            )
            return DocsExportResult(
                mode="local_only",
                doc_title=doc_title,
                html_path=str(html_path),
                pdf_exported=False,
                formatting_valid=formatting_valid,
                formatting_drift_audit=audit,
            )

        try:
            drive_service, docs_service = self._authenticate()
        except Exception as exc:
            log_event(
                self.logger,
                f"Google Docs authentication unavailable ({exc}); falling back to local HTML validation",
                level=logging.WARNING,
                error=str(exc),
            )
            audit = validate_html_document(
                doc_html,
                expected_evidence_ids=expected_evidence_ids,
                expected_urls=expected_urls,
            )
            formatting_valid = (
                audit.zero_raw_markdown_drift
                and audit.all_evidence_ids_intact
                and audit.all_links_intact
                and audit.all_sections_intact
            )
            return DocsExportResult(
                mode="local_only",
                doc_title=doc_title,
                html_path=str(html_path),
                pdf_exported=False,
                formatting_valid=formatting_valid,
                formatting_drift_audit=audit,
                warning=f"Google Docs export skipped: {exc}",
            )

        from googleapiclient.http import MediaIoBaseUpload

        file_metadata: dict[str, Any] = {
            "name": doc_title,
            "mimeType": "application/vnd.google-apps.document",
        }
        folder_id = self.settings.google_drive_folder_id
        if folder_id and folder_id != "root":
            file_metadata["parents"] = [folder_id]

        def _create_doc() -> dict[str, Any]:
            media = MediaIoBaseUpload(
                io.BytesIO(doc_html.encode("utf-8")),
                mimetype="text/html",
                resumable=False,
            )
            return (
                drive_service.files()
                .create(
                    body=file_metadata,
                    media_body=media,
                    fields="id,name,mimeType,webViewLink",
                )
                .execute()
            )

        created = retry_sync_with_backoff(
            _create_doc,
            operation="gdocs_create",
            max_retries=self.settings.max_retries,
            base_delay=self.settings.retry_base_delay_seconds,
            logger=self.logger,
        )
        document_id = str(created.get("id") or "")
        if not document_id:
            raise RuntimeError("Post-Write Validation failed: Google Drive did not return a document ID.")
        google_doc_url = str(
            created.get("webViewLink") or f"https://docs.google.com/document/d/{document_id}/edit"
        )

        # Post-write read-back via Google Docs API
        fetched_doc = retry_sync_with_backoff(
            lambda: docs_service.documents().get(documentId=document_id).execute(),
            operation="gdocs_readback",
            max_retries=self.settings.max_retries,
            base_delay=self.settings.retry_base_delay_seconds,
            logger=self.logger,
        )
        written_text, native_headings, native_tables, native_links = extract_google_doc_structure(
            fetched_doc
        )
        if not written_text.strip():
            raise RuntimeError(f"Post-Write Validation failed: Google Doc {document_id} is empty.")

        audit = validate_written_doc_text(
            written_text,
            expected_evidence_ids=expected_evidence_ids,
            expected_urls=expected_urls,
            native_headings_count=native_headings,
            native_tables_count=native_tables,
            native_links=native_links,
        )
        formatting_valid = (
            audit.zero_raw_markdown_drift
            and audit.all_evidence_ids_intact
            and audit.all_links_intact
            and audit.all_sections_intact
        )

        pdf_exported = False
        pdf_path_str = ""
        if export_pdf:
            pdf_bytes = retry_sync_with_backoff(
                lambda: drive_service.files()
                .export_media(fileId=document_id, mimeType="application/pdf")
                .execute(),
                operation="gdocs_export_pdf",
                max_retries=self.settings.max_retries,
                base_delay=self.settings.retry_base_delay_seconds,
                logger=self.logger,
            )
            if pdf_bytes:
                pdf_file = output_dir / "gtm_plan.pdf"
                pdf_file.write_bytes(pdf_bytes)
                pdf_exported = True
                pdf_path_str = str(pdf_file)

        log_event(
            self.logger,
            f"Google Docs export complete | valid={formatting_valid} | tables={native_tables} | headings={native_headings}",
            document_id=document_id,
            google_doc_url=google_doc_url,
            pdf_exported=pdf_exported,
            formatting_valid=formatting_valid,
            drift_violations=audit.drift_violations,
        )

        return DocsExportResult(
            mode="google_docs",
            doc_title=doc_title,
            document_id=document_id,
            google_doc_url=google_doc_url,
            html_path=str(html_path),
            pdf_exported=pdf_exported,
            pdf_path=pdf_path_str,
            formatting_valid=formatting_valid,
            formatting_drift_audit=audit,
        )
