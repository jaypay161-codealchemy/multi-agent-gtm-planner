"""Unit tests for Markdown->HTML conversion, Google Docs mock export, and Post-Write Validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from crewai_gtm.config import Settings
from crewai_gtm.tools.gdocs_exporter import (
    GoogleDocsExporter,
    build_rich_gtm_html,
    deduplicate_appendix_markdown,
    extract_expected_citations_and_urls,
    validate_html_document,
    validate_written_doc_text,
)

SAMPLE_STRATEGY_MD = """## 1. Executive Summary
PulseOps AI solves observability bill shock [EV-A1DB7699].

## 2. Ideal Customer Profiles (ICPs) & Buyer Personas
- **DevOps Managers** running Kubernetes.

## 3. Value Proposition & Differentiation
Predictable $29/active-service/mo pricing [EV-A1DB7699].

## 4. Positioning & Core Messaging Matrix
| Audience | Core Message |
|---|---|
| DevOps | End bill shock [EV-A1DB7699] |

## 5. Competitive Landscape & Pricing Strategy
See Appendix A for full tables [EV-A1DB7699].

## 6. Channel Strategy & Demand Generation
PLG 14-day trial and CNCF community.

## 7. 30 / 60 / 90-Day Launch Plan
| Timeframe | Milestones | Targets |
|---|---|---|
| **Day 0-30** | - Launch pricing page <br>- Ship Helm chart | - 15 pilot calls <br>- 250 signups |

## 8. KPIs, Risks & Mitigations
Track CAC payback < 12 months.

## 9. Verified Evidence & Citation Appendix
| Evidence ID | Description | Link |
|---|---|---|
| EV-A1DB7699 | Datadog pricing tiers | [Datadog Pricing](https://www.datadoghq.com/pricing/) |

If you need me to expand any section, let me know!
"""

SAMPLE_ANALYST_MD = """### Competitor Comparison Table
| Vendor | Core Positioning | Evidence IDs |
|---|---|---|
| Datadog | Broad telemetry | [EV-A1DB7699] |

### Pricing Matrix
| Vendor | Model | Entry Tier | Evidence IDs |
|---|---|---|
| Datadog | Per-host | $15/host/mo | [EV-A1DB7699] |

### Qualitative Synthesis: SWOT Analysis
- **Strengths:** Flat-tier pricing [EV-A1DB7699].

### Key Market Insights & White-Space Opportunities
Should be deduplicated in Appendix A.
"""


def test_html_conversion_has_zero_raw_markdown_or_capstone_br_leaks() -> None:
    html = build_rich_gtm_html(
        doc_title="GTM Strategy — PulseOps AI (TEST)",
        generated_iso="2026-12-06T12:00:00Z",
        run_id="GTM-CREW-TEST",
        total_latency_minutes=1.12,
        total_cost_usd=0.0052,
        strategy_markdown=SAMPLE_STRATEGY_MD,
        analyst_markdown=SAMPLE_ANALYST_MD,
    )

    # Trailing chatter stripped & Key Market Insights deduplicated from Appendix A
    assert "If you need me to expand" not in html
    assert "Should be deduplicated in Appendix A" not in html

    # No leaked internal sentinels or raw <br> tokens inside cell bullet lists
    assert "__CAPSTONE_BR" not in html
    assert "CAPSTONE_BR" not in html
    assert "\uE000" not in html
    assert "\uE001" not in html
    assert "<ul" in html and "<table" in html

    ev_ids, urls = extract_expected_citations_and_urls(SAMPLE_STRATEGY_MD, SAMPLE_ANALYST_MD)
    audit = validate_html_document(
        html, expected_evidence_ids=ev_ids, expected_urls=urls
    )
    assert audit.zero_raw_markdown_drift is True
    assert audit.drift_violations == []
    assert audit.all_evidence_ids_intact is True
    assert audit.all_links_intact is True
    assert audit.all_sections_intact is True
    assert audit.native_tables_count >= 4
    assert audit.native_headings_count >= 10


def test_deduplicate_appendix_drops_duplicate_competitor_table() -> None:
    strategy_with_table = """## 5. Competitive Landscape & Pricing Strategy
| Vendor | Positioning |
|---|---|
| Datadog | Enterprise |
## 6. Channel Strategy
PLG"""
    deduped = deduplicate_appendix_markdown(SAMPLE_ANALYST_MD, strategy_with_table)
    assert "Competitor Comparison Table" not in deduped
    assert "Pricing Matrix" in deduped


def test_drift_validator_catches_raw_markdown_and_capstone_br() -> None:
    dirty = "## 1. Executive Summary\n**Bold** | a | b |\n|---|---|\n__CAPSTONE_BR__"
    audit = validate_written_doc_text(
        dirty,
        expected_evidence_ids=["EV-A1DB7699"],
        expected_urls=["https://www.datadoghq.com/pricing/"],
    )
    assert audit.zero_raw_markdown_drift is False
    assert "raw_markdown_heading" in audit.drift_violations
    assert "raw_bold_markers" in audit.drift_violations
    assert "raw_markdown_table_separator" in audit.drift_violations
    assert "leaked_internal_placeholder" in audit.drift_violations
    assert audit.all_evidence_ids_intact is False

    # Pipe characters inside titles across separate lines must NOT false-positive as |---|
    clean_pipe_titles = "Pricing | Datadog\n\n\nGrafana Pricing | Free, Pro, Enterprise\nEV-A1DB7699"
    clean_audit = validate_written_doc_text(
        clean_pipe_titles,
        expected_evidence_ids=["EV-A1DB7699"],
        expected_urls=[],
        required_section_titles=[],
    )
    assert "raw_markdown_table_separator" not in clean_audit.drift_violations


class _FakeExecute:
    def __init__(self, payload: Any) -> None:
        self._payload = payload

    def execute(self) -> Any:
        return self._payload


class _FakeDriveFiles:
    def create(self, **kwargs: Any) -> _FakeExecute:
        return _FakeExecute(
            {
                "id": "mock-doc-123",
                "name": kwargs["body"]["name"],
                "mimeType": "application/vnd.google-apps.document",
                "webViewLink": "https://docs.google.com/document/d/mock-doc-123/edit",
            }
        )

    def export_media(self, **_kwargs: Any) -> _FakeExecute:
        return _FakeExecute(b"%PDF-1.4 mock pdf bytes")


class _FakeDriveService:
    def files(self) -> _FakeDriveFiles:
        return _FakeDriveFiles()


class _FakeDocsDocuments:
    def __init__(self, body_elements: list[dict[str, Any]]) -> None:
        self._body_elements = body_elements

    def get(self, documentId: str) -> _FakeExecute:
        return _FakeExecute({"documentId": documentId, "body": {"content": self._body_elements}})


class _FakeDocsService:
    def __init__(self, body_elements: list[dict[str, Any]]) -> None:
        self._body_elements = body_elements

    def documents(self) -> _FakeDocsDocuments:
        return _FakeDocsDocuments(self._body_elements)


def test_google_docs_exporter_with_mocked_drive_and_docs_api(tmp_path: Path) -> None:
    html = build_rich_gtm_html(
        doc_title="GTM Strategy — PulseOps AI (MOCK)",
        generated_iso="2026-12-06T12:00:00Z",
        run_id="GTM-CREW-MOCK",
        total_latency_minutes=1.20,
        total_cost_usd=0.005,
        strategy_markdown=SAMPLE_STRATEGY_MD,
        analyst_markdown=SAMPLE_ANALYST_MD,
    )
    ev_ids, urls = extract_expected_citations_and_urls(SAMPLE_STRATEGY_MD, SAMPLE_ANALYST_MD)

    # Simulate native Google Docs API read-back JSON
    body_elements = [
        {
            "paragraph": {
                "paragraphStyle": {"namedStyleType": "HEADING_2"},
                "elements": [{"textRun": {"content": f"{title}\n"}}],
            }
        }
        for title in [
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
    ]
    body_elements.append(
        {
            "table": {
                "tableRows": [
                    {
                        "tableCells": [
                            {
                                "content": [
                                    {
                                        "paragraph": {
                                            "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                                            "elements": [
                                                {
                                                    "textRun": {
                                                        "content": "EV-A1DB7699 Datadog Pricing",
                                                        "textStyle": {
                                                            "link": {
                                                                "url": "https://www.datadoghq.com/pricing/"
                                                            }
                                                        },
                                                    }
                                                }
                                            ],
                                        }
                                    }
                                ]
                            }
                        ]
                    }
                ]
            }
        }
    )

    settings = Settings(cache_dir=tmp_path / "cache", outputs_dir=tmp_path / "outputs")
    exporter = GoogleDocsExporter(
        settings=settings,
        drive_service=_FakeDriveService(),
        docs_service=_FakeDocsService(body_elements),
    )

    result = exporter.export(
        doc_title="GTM Strategy — PulseOps AI (MOCK)",
        doc_html=html,
        output_dir=tmp_path / "run_out",
        expected_evidence_ids=ev_ids,
        expected_urls=urls,
        export_to_google_docs=True,
        export_pdf=True,
    )

    assert result.mode == "google_docs"
    assert result.document_id == "mock-doc-123"
    assert result.google_doc_url.endswith("mock-doc-123/edit")
    assert result.pdf_exported is True
    assert Path(result.pdf_path).read_bytes().startswith(b"%PDF-1.4")
    assert result.formatting_valid is True
    assert result.formatting_drift_audit.native_headings_count == 9
    assert result.formatting_drift_audit.native_tables_count == 1
    assert result.formatting_drift_audit.zero_raw_markdown_drift is True
