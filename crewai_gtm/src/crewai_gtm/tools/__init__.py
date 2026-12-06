"""Research and document export tools for CrewAI Scope 2."""

from crewai_gtm.tools.gdocs_exporter import (
    REQUIRED_SECTION_TITLES,
    GoogleDocsExporter,
    build_rich_gtm_html,
    deduplicate_appendix_markdown,
    markdown_to_html_body,
    validate_html_document,
    validate_written_doc_text,
)
from crewai_gtm.tools.mcp_client import EvidenceLedger, MCPResearchClient
from crewai_gtm.tools.research_tools import (
    MCPFetchPageSnapshotTool,
    MCPSerpApiSearchTool,
    MCPVerifyLinksTool,
    build_research_tools,
)

__all__ = [
    "EvidenceLedger",
    "GoogleDocsExporter",
    "MCPFetchPageSnapshotTool",
    "MCPResearchClient",
    "MCPSerpApiSearchTool",
    "MCPVerifyLinksTool",
    "REQUIRED_SECTION_TITLES",
    "build_research_tools",
    "build_rich_gtm_html",
    "deduplicate_appendix_markdown",
    "markdown_to_html_body",
    "validate_html_document",
    "validate_written_doc_text",
]
