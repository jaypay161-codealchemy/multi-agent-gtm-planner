# Scope 2 — CrewAI Multi-Agent Market Research & GTM Planner Notes

This document covers **Scope 2** of the Capstone Project (*Multi-Agent Market Research and GTM Planning*): implementing the 4-agent workflow with **CrewAI Flows** inside a `uv`-managed Python project (`crewai_gtm/`), connecting to the existing local FastMCP research server (`http://localhost:8000`) and SerpAPI, exporting publication-ready GTM plans to Google Docs (with PDF option and Post-Write Validation), tracking Scope 1-compatible telemetry, and launching the interactive Streamlit chatbot UI.

---

## 1. Architecture Overview (CrewAI Flows)

```mermaid
flowchart LR
    Brief["Project Brief JSON / Chatbot Input"] --> S1["@start Head Planner (Orchestrator & Documenter)"]
    S1 -- "GTMFlowState.research_plan + 01_research_plan.json" --> S2["@listen Research Agent (Finder)"]
    MCP["Local FastMCP Server (http://localhost:8000/sse & /api/tools)"] -. "serpapi_search, fetch_page_snapshot, verify_links" .-> S2
    S2 -- "EvidenceLedger + CitationAudit + 02_research_evidence.json" --> S3["@listen Analyst Agent (Sense-Maker)"]
    S3 -- "Tables, Pricing Matrix, SWOT/4P/7P (03a/03b/03c_*.md)" --> S4["@listen Strategy Agent (GTM Planner)"]
    S4 -- "9-Section GTM Plan (04_gtm_strategy.md)" --> S5["@listen Head Planner Docs Writer"]
    S5 --> HTML["Semantic HTML (Unicode PUA Sentinels, Zero Raw Markdown)"]
    HTML --> GDocs["Google Drive v3 HTML -> Native Google Doc"]
    GDocs --> ReadBack["Google Docs v1 Read-Back + Post-Write Validation"]
    ReadBack --> PDF["Google Drive Export PDF + 05_telemetry.json + 06_run_summary.json"]
```

### Four Specialist Agents (`src/crewai_gtm/agents.py`)
| Agent | Role | Core Responsibility | Hallucination & Quality Guardrails |
|---|---|---|---|
| **Head Planner** | Orchestrator & Documenter | Decomposes brief into `RQ1..RQN`, generates 5–8 high-signal primary/top-tier queries, sets scope boundaries, and coordinates document export | Enforces strict JSON schema, scope boundaries, and Post-Write Validation |
| **Research Agent** | Finder | Executes desk research via `serpapi_search`, `fetch_page_snapshot`, and `verify_links` against local FastMCP (`http://localhost:8000`) with direct SerpAPI fallback | Mandatory `EV-XXXXXXXX` IDs cross-checked against `EvidenceLedger`, UTC timestamps, `verify_links` 0% broken link enforcement |
| **Analyst Agent** | Sense-Maker | Produces Competitor Comparison Table, Pricing Matrix, SWOT Analysis, and 4P/7P Marketing Mix | Inline `[EV-XXXXXXXX]` citations on every claim; explicit `[DATA GAP]` markers; no conversational closings |
| **Strategy Agent** | GTM Planner | Drafts 9-section GTM Strategy Document (ICPs, value prop, messaging, pricing strategy, channels, 30/60/90-day plan, KPIs/risks, citation appendix) | Exact 9 golden headings, math consistency across launch targets, verified `https://` links in Section 9, no Appendix A duplication |

---

## 2. `uv` Project Structure

```text
crewai_gtm/
├── .python-version               # Pins Python 3.12 for clean wheel resolution
├── pyproject.toml                # uv/hatchling project config, scripts, pytest, ruff
├── uv.lock                       # Locked reproducible dependency graph
├── README.md                     # Quick pointer to this guide
├── outputs/                      # Per-run retained interim & final artifacts
│   └── <run_id>/
│       ├── 00_project_brief.json
│       ├── 01_research_plan.json
│       ├── 02_research_evidence.json
│       ├── 02_mcp_tool_calls.json
│       ├── 03_analyst_full.md
│       ├── 03a_competitor_comparison_table.md
│       ├── 03b_pricing_matrix.md
│       ├── 03c_swot_and_4p7p.md
│       ├── 04_gtm_strategy.md
│       ├── gtm_plan.html
│       ├── gtm_plan.pdf          # When Google Docs + PDF export is enabled
│       ├── 05_telemetry.json
│       ├── 06_run_summary.json
│       ├── 07_golden_scenario_report.json  # Produced by scenario runner
│       └── run_events.jsonl      # Structured machine-readable run logs
├── src/crewai_gtm/
│   ├── __init__.py               # Isolates CrewAI telemetry/storage inside .crewai/
│   ├── config.py                 # Loads root .env + normalizes MCP URL for host runs
│   ├── logging_utils.py          # JSONL logger, EV-ID hashing, sync/async exponential backoff
│   ├── models.py                 # Pydantic models for Flow state, citations, telemetry, audits
│   ├── telemetry.py              # Scope 1-compatible cost/latency tracker & budget cap guard
│   ├── agents.py                 # 4 CrewAI agents + native OpenRouter/OpenAI/Gemini LLM routing
│   ├── flow.py                   # CrewAI Flow (@start / @listen) with explicit state hand-offs
│   ├── cli.py                    # `crewai-gtm` CLI runner
│   ├── scenario_runner.py        # `crewai-gtm-scenario` golden schema verifier
│   ├── app.py                    # Streamlit interactive chatbot UI
│   └── tools/
│       ├── mcp_client.py         # FastMCP SSE -> REST bridge -> direct SerpAPI fallback
│       ├── research_tools.py     # CrewAI BaseTool wrappers for Research Agent
│       └── gdocs_exporter.py     # Unicode PUA HTML converter, Google Docs/PDF & Post-Write Validation
└── tests/
    ├── test_telemetry.py
    ├── test_tools.py
    ├── test_gdocs_exporter.py
    └── test_flow.py
```

---

## 3. Environment Setup & Prerequisites

1. **Ensure Scope 1's FastMCP server is running on `http://localhost:8000`** (optional for `--dry-run`, required for live MCP tool execution):
   ```powershell
   docker compose up -d mcp_server
   curl.exe -s http://localhost:8000/health
   ```
2. **Verify `.env` in repository root** contains:
   - `OPENROUTER_API_KEY` (or `OPENAI_API_KEY` / `GEMINI_API_KEY`)
   - `LLM_MODEL=openai/gpt-4.1-mini` (same model as Scope 1 for apples-to-apples comparison)
   - `SERPAPI_API_KEY`
   - `BUDGET_CAP_USD=1.00`, `MAX_TOKENS_PER_CALL=2048`
   - Optional Google Docs OAuth client secret file at `.client_secret.json` (already ignored by `.gitignore`)
3. **Install dependencies with `uv`**:
   ```powershell
   uv --directory crewai_gtm sync --dev
   ```
   *(If you are behind a Windows corporate/antivirus TLS proxy and see `UnknownIssuer`, add `--system-certs`: `uv --directory crewai_gtm sync --dev --system-certs`.)*

---

## 4. `uv` Run Commands

### 4.1 Run Unit Tests (Mocked MCP, SerpAPI, Google Docs, and Flow)
```powershell
uv --directory crewai_gtm run pytest -v
```

### 4.2 Run the Golden Scenario Test (`n8n/fixtures/scenario_brief_saas.json`)
- **Offline deterministic verification (validates all 12 golden checks & interim outputs):**
  ```powershell
  uv --directory crewai_gtm run crewai-gtm-scenario
  ```
- **Live end-to-end verification (live LLM + local FastMCP + Google Docs & PDF export):**
  ```powershell
  uv --directory crewai_gtm run crewai-gtm-scenario --live --export-gdocs
  ```

### 4.3 Run the CLI on Any Project Brief
- **Offline dry-run:**
  ```powershell
  uv --directory crewai_gtm run crewai-gtm --dry-run --skip-gdocs
  ```
- **Live run with local FastMCP + Google Docs + PDF export:**
  ```powershell
  uv --directory crewai_gtm run crewai-gtm --brief n8n/fixtures/scenario_brief_saas.json
  ```
- **Live run with local HTML validation only (skip Google OAuth):**
  ```powershell
  uv --directory crewai_gtm run crewai-gtm --skip-gdocs
  ```

### 4.4 Launch the Interactive Streamlit Chatbot UI (for Screenshots & Video)
```powershell
uv --directory crewai_gtm run streamlit run src/crewai_gtm/app.py
```
Open **http://localhost:8501** in your browser:
1. Click **Check Local MCP Server (localhost:8000)** in the sidebar to verify MCP connectivity.
2. Review or customize the pre-loaded **PulseOps AI** brief (or toggle Offline Dry-Run Mode for instant demo runs).
3. Click **Run GTM Planning Flow** (or type `Plan GTM for PulseOps AI...` in the chat box) to watch live **CrewAI Flow** stage progress.
4. Capture demo screenshots of:
   - The conversational chatbot transcript + live agent progress panel
   - The **GTM Strategy Plan** and **Analyst Tables & SWOT/4P/7P** tabs
   - The **Verified Citations (`EV-...`)** table
   - The **Telemetry & n8n Comparison** tab and **Exports & Post-Write Audit** tab (with Google Doc link)

---

## 5. Telemetry Schema Parity with Scope 1 (n8n)

Scope 2 emits `05_telemetry.json` and `06_run_summary.json` using the exact same field names and cost estimator (`$0.60 / 1M tokens`, `ceil((in + out) / 4)` fallback when provider token usage is absent) as Scope 1 (`n8n/gtm_multi_agent_workflow.json`), plus a `scope1_baseline_comparison` block comparing every run directly against Scope 1's verified baseline (`1.58 min`, `$0.006354`).

---

## 6. Debugging Notes & Resolutions

1. **`uv sync` or live OpenRouter HTTPS calls fail on Windows with `UnknownIssuer` / `Connection error`**
   - **Cause:** Local Windows TLS inspection / enterprise CA certificates are stored in the Windows system trust store rather than `uv`'s or `certifi`'s bundled roots.
   - **Fix:** Pass `--system-certs` when syncing (`uv --directory crewai_gtm sync --dev --system-certs`). For Python runtime HTTPS clients (`openai`, `httpx`, `google-api-python-client`), `crewai_gtm/__init__.py` automatically calls `truststore.inject_into_ssl()` on startup so OS certificates are trusted cleanly without disabling TLS verification.
2. **`PermissionError` on `%LOCALAPPDATA%\crewai\credentials\secret.key` during `import crewai`**
   - **Cause:** CrewAI 1.x initializes `TokenManager` on import to check CrewAI Cloud tracing credentials.
   - **Fix:** `crewai_gtm/__init__.py` automatically sets `CREWAI_DISABLE_TELEMETRY=true`, `OTEL_SDK_DISABLED=true`, `CREWAI_TRACING_ENABLED=false`, isolates `CREWAI_STORAGE_DIR` inside gitignored `crewai_gtm/.crewai/`, and safely redirects `LOCALAPPDATA` if the host path is read-only.
3. **`MCP_SERVER_URL=http://mcp_server:8000/sse` from root `.env` unreachable on host**
   - **Cause:** `mcp_server` is a Docker Compose service hostname valid inside `capstone_net` (Scope 1 n8n container), not on the Windows host.
   - **Fix:** `config.py` automatically detects non-Docker host execution and maps `http://mcp_server:8000/sse` to `http://localhost:8000` (overridable via `CREWAI_MCP_SERVER_URL`).
4. **OpenRouter routing in CrewAI 1.15+ without installing LiteLLM**
   - **Cause:** CrewAI 1.x uses native providers and does not bundle `litellm` by default.
   - **Fix:** `agents.py` prefixes OpenRouter models as `openrouter/<vendor>/<model>` (e.g., `openrouter/openai/gpt-4.1-mini`), which routes natively through CrewAI's built-in `openrouter` provider with `base_url="https://openrouter.ai/api/v1"`.
5. **Google Docs OAuth `Error 400: redirect_uri_mismatch` on first browser sign-in**
   - **Cause:** `.client_secret.json` reused from Scope 1 (n8n) is a **Web application** OAuth client that only allows explicitly registered Redirect URIs (unlike a **Desktop app** client, which allows any ephemeral `localhost` port).
   - **Fix:** `gdocs_exporter.py` automatically detects `"web"` OAuth clients and binds to a fixed port (`GOOGLE_OAUTH_PORT`, default `8085`). Add **`http://localhost:8085/`** (with the trailing slash) to **Authorized redirect URIs** on your Google Cloud Console OAuth client (or create a **Desktop app** OAuth client and save it as `.client_secret.json`). Once authorized, the refresh token is cached in gitignored `crewai_gtm/cache/google_token.json`. If credentials are absent, `GoogleDocsExporter` gracefully falls back to `local_only` HTML validation.
6. **Preventing raw Markdown / `__CAPSTONE_BR` formatting drift**
   - **Cause:** Naive regex string replacement corrupts underscore-delimited placeholders (`__BR__`) during bold/italic Markdown formatting.
   - **Fix:** `tools/gdocs_exporter.py` ports Scope 1's Unicode Private Use Area sentinels (`\uE000BR\uE001`, `\uE000LINK...`), renders multi-bullet `<br>` cells as native `<ul><li>` lists, deduplicates Appendix A tables, and validates the Google Doc read-back for zero drift violations.
