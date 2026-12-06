# Capstone Project — Multi-Agent Market Research & Go-To-Market (GTM) Planning

An end-to-end, observable **four-agent Market Research and GTM Planning system** implemented twice on top of a shared local **FastMCP** research server (`http://localhost:8000`) for direct architectural, latency, cost, and reliability comparison:

- **Scope 1 (Closed & Verified):** Visual low-code orchestration with **n8n** + **FastMCP** (Docker Compose) + native Google Docs & PDF export.
- **Scope 2 (Implemented & Verified):** Code-first orchestration with **CrewAI Flows** (`crewai_gtm/`, `uv` project structure) + **FastMCP** + SerpAPI + native Google Docs & PDF export + interactive **Streamlit** chatbot UI.

---

## 1. Four-Agent Architecture

Both implementations share the same four specialist roles, deterministic `EV-XXXXXXXX` citation schema, Post-Write Validation rules, and golden scenario fixture (`n8n/fixtures/scenario_brief_saas.json` — **PulseOps AI**):

```mermaid
flowchart LR
    Brief["Project Brief JSON / Chatbot / Webhook"] --> HP["1. Head Planner (Orchestrator & Documenter)"]
    HP -- "RQ1..RQN + Search Queries" --> RA["2. Research Agent (Finder)"]
    MCP["Shared FastMCP Server (localhost:8000)\nserpapi_search | fetch_page_snapshot | verify_links"] -. "SSE / REST + Caching + EV IDs" .-> RA
    RA -- "Verified JSON Citations + Citation Audit" --> AA["3. Analyst Agent (Sense-Maker)"]
    AA -- "Competitor Table + Pricing Matrix + SWOT + 4P/7P" --> SA["4. Strategy Agent (GTM Planner)"]
    SA -- "9-Section GTM Plan" --> DW["Docs Writer (Unicode PUA HTML -> Native Google Doc -> Read-Back Validation -> PDF)"]
```

| Agent | Role | Output Artifacts | Hallucination & Quality Guardrails |
|---|---|---|---|
| **Head Planner** | Orchestrator & Documenter | `01_research_plan.json`, final assembled HTML/Google Doc/PDF | Enforces JSON research plan schema, scope boundaries, and Post-Write Formatting Validation |
| **Research Agent** | Finder | `02_research_evidence.json`, `02_mcp_tool_calls.json` | Mandatory `EV-XXXXXXXX` IDs cross-checked against tool ledger, UTC timestamps, `verify_links` 0% broken links |
| **Analyst Agent** | Sense-Maker | `03a_competitor_comparison_table.md`, `03b_pricing_matrix.md`, `03c_swot_and_4p7p.md` | Inline `[EV-XXXXXXXX]` on every claim; explicit `[DATA GAP]` for missing facts |
| **Strategy Agent** | GTM Planner | `04_gtm_strategy.md` (exact 9 golden sections) | Verified `https://` links in Section 9, mathematically consistent 30/60/90-day targets, no Appendix A duplication |

---

## 2. Repository Structure

```text
Capstone-project/
├── README.md                          # Project overview, setup, testing & n8n vs. CrewAI comparison
├── capstone-project.pdf               # Capstone specification & KPI rubric
├── docker-compose.yml                 # Scope 1 stack (capstone-n8n + capstone-mcp-server)
├── .env.example                       # Environment template (copy to .env; never commit secrets)
├── .gitignore                         # Ignores .env, .client_secret*.json, .venv/, caches, logs
├── docs/
│   ├── n8n-scope1-notes.md            # Scope 1 setup, credential wiring & debugging guide
│   ├── crewai-scope2-notes.md         # Scope 2 uv setup, run commands & debugging guide
│   ├── screenshots/                   # Curated, cropped & merged Scope 1 & Scope 2 UI captures
│   └── video_assets/                  # Final Google Docs PDFs, 1080p visual cards & demo storyboard
├── mcp_server/                        # Shared Python FastMCP server (SSE /sse + REST /api/tools)
│   ├── server.py
│   ├── tools.py
│   ├── cache.py
│   └── tests/test_tools.py
├── n8n/                               # Scope 1 exported workflow, fixtures & HTML converter tests
│   ├── gtm_multi_agent_workflow.json
│   ├── fixtures/
│   │   ├── scenario_brief_saas.json
│   │   ├── golden_expected_schema.json
│   │   └── mock_mcp_outputs.json
│   └── scripts/
│       ├── markdown_to_gdocs_html.js
│       └── test_markdown_to_gdocs.js
├── samples/                           # Publication-ready Scope 1 GTM sample outputs (.md, .html)
└── crewai_gtm/                        # Scope 2 CrewAI Flows project (uv structure)
    ├── pyproject.toml
    ├── uv.lock
    ├── outputs/                       # Per-run retained interim artifacts & telemetry
    ├── src/crewai_gtm/
    │   ├── agents.py                  # 4 CrewAI agents + native OpenRouter/OpenAI/Gemini LLM
    │   ├── flow.py                    # CrewAI Flow (@start / @listen) explicit state hand-offs
    │   ├── telemetry.py               # Scope 1-compatible cost/latency tracker & budget guard
    │   ├── logging_utils.py           # Structured JSONL logging + exponential-backoff retries
    │   ├── cli.py                     # `crewai-gtm` CLI entrypoint
    │   ├── scenario_runner.py         # `crewai-gtm-scenario` golden verifier
    │   ├── app.py                     # Streamlit interactive chatbot UI
    │   └── tools/
    │       ├── mcp_client.py          # FastMCP SSE -> REST -> direct SerpAPI fallback client
    │       ├── research_tools.py      # CrewAI BaseTool wrappers
    │       └── gdocs_exporter.py      # Unicode PUA HTML converter, Google Docs/PDF & validation
    └── tests/                         # Unit & mocked end-to-end Flow tests
```

---

## 3. Quick Setup & Run Commands

### 3.1 Shared Environment & FastMCP Server
```powershell
Copy-Item .env.example .env
# Fill in OPENROUTER_API_KEY, SERPAPI_API_KEY, and N8N_ENCRYPTION_KEY in .env
docker compose up -d --build
curl.exe -s http://localhost:8000/health
```
- **Scope 1 (n8n):** Open `http://localhost:5678`, import `n8n/gtm_multi_agent_workflow.json`, and follow [docs/n8n-scope1-notes.md](docs/n8n-scope1-notes.md).

### 3.2 Scope 2 (CrewAI Flows — `uv` Project)
```powershell
# 1. Install dependencies into crewai_gtm/.venv (add --system-certs on Windows TLS-inspected networks)
uv --directory crewai_gtm sync --dev --system-certs

# 2. Run unit tests (mocked MCP, SerpAPI, Google Docs/Drive, Telemetry & CrewAI Flow)
uv --directory crewai_gtm run pytest -v

# 3. Run the PulseOps AI golden scenario test
# Offline deterministic mode (12/12 golden checks):
uv --directory crewai_gtm run crewai-gtm-scenario

# Live end-to-end against local FastMCP (localhost:8000) + OpenRouter + Google Docs & PDF:
uv --directory crewai_gtm run crewai-gtm-scenario --live --export-gdocs

# 4. Run CLI on any brief JSON
uv --directory crewai_gtm run crewai-gtm --brief n8n/fixtures/scenario_brief_saas.json

# 5. Launch the interactive Streamlit Chatbot UI (http://localhost:8501)
uv --directory crewai_gtm run streamlit run src/crewai_gtm/app.py
```
See [docs/crewai-scope2-notes.md](docs/crewai-scope2-notes.md) for detailed configuration, screenshot walkthrough steps, and debugging resolutions.

---

## 4. Side-by-Side Comparison: Scope 1 (n8n) vs. Scope 2 (CrewAI)

Both implementations were evaluated on the identical **PulseOps AI** scenario brief (`n8n/fixtures/scenario_brief_saas.json`), using `openai/gpt-4.1-mini` via OpenRouter and the shared local FastMCP research server (`http://localhost:8000`).

| Dimension / KPI | Target (Capstone PDF) | Scope 1 — n8n + FastMCP (Verified Run `GTM-20261206132759-77YZ`) | Scope 2 — CrewAI Flows + FastMCP (Verified Live Run `GTM-CREW-20261206152157-055F`) | Scope 2 — Offline Golden Scenario (`GTM-CREW-20261206142522-4EDE`) |
|---|---|---|---|---|
| **Orchestration Pattern** | 4-agent hand-off | Visual DAG (`Trigger -> 4 Agents -> Docs Writer`) | Typed **CrewAI Flow** (`@start` / `@listen` + Pydantic `GTMFlowState`) | Typed **CrewAI Flow** (mock LLM + mock MCP) |
| **End-to-End Latency** | `< 15 min` | **`1.58 min`** (Pass) | **`2.05 min`** (Pass; `+0.47 min` vs. n8n across multi-turn ReAct tool loops) | `< 0.01 min` (Pass) |
| **Per-Run API Cost** | `<= $1.00` | **`$0.006354`** (Pass; estimated from stage I/O char counts) | **`$0.027137`** (Pass; measured from exact CrewAI `token_usage`: `45,229` tokens including all tool turns) | `$0.005589` (Pass) |
| **Source Quality (`primary`/`top_tier`)** | `>= 80%` | **Pass** (`100%` — 5/5 primary sources) | **`88%`** (7/8 primary/top-tier sources — Pass) | **`100%`** (Pass) |
| **Broken Links** | `0%` (`0` broken) | **`0`** (Pass) | **`0`** (Pass; 8/8 verified working links) | **`0`** (Pass) |
| **Research Question Coverage** | `>= 90%` | **75%** (3/4 RQs; `RQ3` channels flagged `[DATA GAP]`) | **`100%`** (4/4 RQs covered with verified `EV-...` IDs — Pass) | **`100%`** (4/4 RQs — Pass) |
| **Uncited / Fabricated Claims** | `0` | **`0`** (Pass) | **`0`** (cross-checked against `EvidenceLedger` — Pass) | **`0`** (Pass) |
| **Post-Write Formatting Drift** | `0` violations | **Pass** (0 raw Markdown or `__CAPSTONE_BR` leaks) | **Pass** (`0` violations on live Google Docs API read-back; `15` native headings, `8` native tables, `8/8` clickable links) | **Pass** (`0` violations) |
| **Google Docs + PDF Export** | Doc + PDF option | Native Google Doc + `.docx`/PDF export | Native Google Doc (`google_docs` mode) + `gtm_plan.pdf` exported & verified | Local semantic HTML |
| **Golden Scenario Suite** | 12/12 checks | Verified end-to-end | **`12/12` Passed** (`passed: true`) | **`12/12` Passed** (`passed: true`) |
| **Interim Output Retention** | Tables, Markdown, JSON | Stored in n8n execution memory & exported Docs/HTML | Persisted per run in `crewai_gtm/outputs/<run_id>/` (14 structured artifacts + `run_events.jsonl`) | Persisted in `crewai_gtm/outputs/<run_id>/` |
| **Testing & CI Ergonomics** | Unit + Scenario + Human | Node-by-node `Execute Node` + JS HTML unit tests + Webhook curl | Native `pytest` (`14/14` passing in ~6s) + `crewai-gtm-scenario` + `ruff` | Native `pytest` + `crewai-gtm-scenario` |
| **Interactive Demo UX** | Chatbot / Export | n8n canvas + Webhook trigger + Google Doc/PDF | **Streamlit Chatbot UI** with live stage tracker, citation table, telemetry diff & downloads | Streamlit Offline Demo Toggle |

### Key Trade-Offs Observed
- **Cost & Token Accounting Transparency:** n8n's Code node estimates cost from stage-boundary prompt/output character lengths (`$0.006354`), whereas CrewAI's `CrewOutput.token_usage` captures every intermediate ReAct tool-call turn (`34,387` tokens in `Research Agent` alone; `45,229` total tokens = `$0.027137`). Keeping `fetch_page_snapshot` excerpts concise (`max_chars=2500`) keeps CrewAI spend under 3 cents per full run.
- **Coverage & Output Quality:** On the same brief, CrewAI achieved **100% RQ coverage (4/4 RQs)**, mathematically consistent 30/60/90-day revenue scaling (`$870 -> $2,320 -> $6,640/mo` at 10 services × `$29`), clean native Google Docs tables, and full Appendix A (Competitor Comparison Table, Pricing Matrix, SWOT Table, 4P/7P table). Scope 1 (n8n) ran slightly faster (`1.58 min` vs `2.05 min`) and excelled at visual workflow inspection and built-in OAuth management, while CrewAI excelled at typed Python state hand-offs, per-run artifact persistence, automated `pytest` CI, and embedding in a Streamlit chatbot UI.

---

## 5. Risk Mitigations Summary

| Risk (`capstone-project.pdf`) | Shared / Scope 1 & Scope 2 Mitigation |
|---|---|
| **Source volatility** | FastMCP + CrewAI local TTL response cache, timestamped page snapshots with SHA-256 hashes, UTC `retrieved_at` timestamps |
| **API rate limits** | Exponential backoff with jitter (`retry_sync_with_backoff` / `retry_async_with_backoff`) across MCP, SerpAPI, LLM stages, and Google APIs + `SERPAPI_FALLBACK_KEYS` rotation |
| **Hallucinations** | Deterministic `EV-XXXXXXXX` IDs, `EvidenceLedger` cross-verification, automated `CitationAudit` flagging uncited claims, `[DATA GAP]` enforcement |
| **Formatting drift** | Unicode PUA sentinel Markdown->HTML converter (`\uE000BR\uE001`), Appendix A deduplication, Google Docs API read-back + `FormattingDriftAudit` verifying zero raw Markdown / `__CAPSTONE_BR` leaks |
| **Cost overruns** | `MAX_TOKENS_PER_CALL` caps, concise snapshot limits (`max_chars=2500`), cumulative `TelemetryTracker` enforcing `BUDGET_CAP_USD` |

---

## 6. Visual Showcase & Final Verified Deliverables

### Final Exported Google Docs PDFs (Source of Truth)
- **Scope 1 (`n8n` + FastMCP, `1.58 min`, `$0.006354`):** [GTM Strategy — PulseOps AI (GTM-N8N-20261206132759-77YZ) - Google Docs.pdf](docs/video_assets/GTM%20Strategy%20%E2%80%94%20PulseOps%20AI%20%28GTM-N8N-20261206132759-77YZ%29%20-%20Google%20Docs.pdf)
- **Scope 2 (`CrewAI Flows` + FastMCP, `2.05 min`, `$0.027137`):** [GTM Strategy — PulseOps AI (GTM-CREW-20261206152157-055F) - Google Docs.pdf](docs/video_assets/GTM%20Strategy%20%E2%80%94%20PulseOps%20AI%20%28GTM-CREW-20261206152157-055F%29%20-%20Google%20Docs.pdf)

### Architecture & Live Execution Captures

![Four-Agent Architecture & Shared FastMCP Server](docs/video_assets/card_1_architecture.png)

![Scope 1 n8n Verified Visual DAG Execution](docs/screenshots/scope1_n8n_workflow_overview.png)

![Scope 2 CrewAI Flows Interactive Streamlit Chatbot UI](docs/screenshots/scope2_crewai_streamlit_ui.png)

![Scope 1 vs Scope 2 Verified Benchmark Comparison](docs/video_assets/card_2_benchmarks.png)

![Evidence Grounding, Link Verification & Formatting Drift Guardrails](docs/video_assets/card_3_guardrails.png)
