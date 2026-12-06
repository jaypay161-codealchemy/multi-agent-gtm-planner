# Scope 1 — n8n + MCP Server Setup, Credential Wiring & Debugging Notes

This document covers **Scope 1** of the Capstone Project (*Multi-Agent Market Research and GTM Planning*): running the Python FastMCP research server and n8n together via Docker Compose, importing and wiring the 4-agent + Docs Writer workflow, testing MCP tools and n8n nodes, and resolving common issues.

---

## 1. Architecture Overview

```mermaid
flowchart LR
    Trigger["Manual / Webhook Trigger"] --> Init["Init Run & Telemetry"]
    Init --> HP["Head Planner Agent"]
    HP --> LogHP["Log Latency & Cost"]
    LogHP --> RA["Research Agent"]
    MCP["MCP Client Tool (SSE: http://mcp_server:8000/sse)"] -. "serpapi_search, fetch_page_snapshot, verify_links" .-> RA
    RA --> Val["Validate Citations & KPI Audit"]
    Val --> AA["Analyst Agent (Tables, Pricing, SWOT/4P/7P)"]
    AA --> LogAA["Log Latency & Cost"]
    LogAA --> SA["Strategy Agent (GTM Plan)"]
    SA --> Assm["Assemble Rich HTML & Final Telemetry"]
    Assm --> GDoc1["Docs Writer: Create Google Doc (HTML→Docs)"]
    GDoc1 --> GDoc2["Docs Writer: Read Back Google Doc"]
    GDoc2 --> PWV["Post-Write Validation (Drift, EV IDs, Links)"]
    PWV --> GPdf["Docs Writer: Export PDF (Google Drive)"]
    GPdf --> End["Finalize & Return Summary"]
```

### Pre-Flight Conflict Isolation (Windows / Docker)
Prior Docker inspection found a stopped legacy container named `n8n` (`8d4282a3f732`) and an existing volume `n8n_n8n_data`. To avoid conflicts without touching or deleting any existing container or volume:
- Our Compose stack uses isolated names: `capstone-n8n`, `capstone-mcp-server`, network `capstone_net`, and fresh volumes `capstone_n8n_data` and `capstone_mcp_cache`.
- Port `5678` (n8n) and port `8000` (MCP server) are bound on `localhost`.

---

## 2. Environment Setup & Starting the Stack

### Step 1: Create `.env` from `.env.example` (PowerShell)
```powershell
Copy-Item .env.example .env
```

Generate a strong `N8N_ENCRYPTION_KEY`:
```powershell
-join ((1..32) | ForEach-Object { "{0:x2}" -f (Get-Random -Maximum 256) })
```

Open `.env` and fill in:
- `N8N_ENCRYPTION_KEY`: the 64-character hex string generated above
- `SERPAPI_API_KEY`: your SerpAPI key (or set `MCP_MOCK_MODE=true` for offline testing)
- `OPENROUTER_API_KEY`: your OpenRouter API key (also added inside n8n Credentials UI)

### Step 2: Build and Start Services with Docker Compose
```powershell
docker compose up -d --build
docker compose ps
docker compose logs -f mcp_server n8n
```

Wait until `capstone-mcp-server` reports `(healthy)` and `capstone-n8n` logs `Editor is now accessible via: http://localhost:5678/`.

---

## 3. Direct `curl` Tests for the MCP Server

> Note: On Windows PowerShell 5.1, use `curl.exe` (not the PowerShell `curl` alias for `Invoke-WebRequest`).

### 3.1 Health Check
```powershell
curl.exe -s http://localhost:8000/health
```
Expected: JSON with `"status": "ok"` and `"tools": ["serpapi_search", "fetch_page_snapshot", "verify_links"]`.

### 3.2 Verify MCP SSE Stream Endpoint
```powershell
curl.exe -N --max-time 3 http://localhost:8000/sse
```
Expected: `event: endpoint` followed by `data: /messages/?session_id=...`.

### 3.3 Test `serpapi_search` (Caching + Evidence IDs + Timestamps)
```powershell
'{"query":"Datadog vs Grafana Cloud APM pricing","num_results":3}' | curl.exe -s -X POST http://localhost:8000/api/tools/serpapi_search -H "Content-Type: application/json" --data-binary "@-"
```
Run the same command a second time and verify `"cache_hit": true` and deterministic `"evidence_id": "EV-..."` values.

### 3.4 Test `fetch_page_snapshot` (Snapshot Persistence + SHA-256)
```powershell
'{"url":"https://example.com","max_chars":2000}' | curl.exe -s -X POST http://localhost:8000/api/tools/fetch_page_snapshot -H "Content-Type: application/json" --data-binary "@-"
```
Expected: `evidence_id`, `status_code: 200`, `snapshot_path` under `/app/cache/snapshots/`, and `content_sha256`.

### 3.5 Test `verify_links` (0% Broken Links KPI Check)
```powershell
'{"urls":["https://example.com","https://www.iana.org/domains/reserved"]}' | curl.exe -s -X POST http://localhost:8000/api/tools/verify_links -H "Content-Type: application/json" --data-binary "@-"
```
Expected: `"broken_count": 0`, `"kpi_zero_broken_links_passed": true`.

---

## 4. Importing the Workflow & Credential Wiring in n8n

1. Open **http://localhost:5678** in your browser and complete the initial local owner account setup.
2. Click **Workflows → Add Workflow → (⋯) Import from File** and select:
   `n8n/gtm_multi_agent_workflow.json`
3. Wire the **3 credentials** in n8n:
   - **OpenRouter API** (`OpenRouter Chat Model` nodes for Head Planner, Research Agent, Analyst Agent, Strategy Agent):
     - Go to **Credentials → Add Credential → OpenRouter API**, paste your `OPENROUTER_API_KEY`, save, and select it on all four `OpenRouter Chat Model (...)` sub-nodes.
   - **MCP Client Tool (Research Tools)**:
     - Verify `SSE Endpoint` is `={{ $env.MCP_SERVER_URL || 'http://mcp_server:8000/sse' }}`.
     - Click **Test Step** on the MCP Client Tool node to confirm it discovers `serpapi_search`, `fetch_page_snapshot`, and `verify_links`.
   - **Google Drive OAuth2 & Google Docs OAuth2** (`Docs Writer: Create Google Doc`, `Docs Writer: Read Back Google Doc`, `Docs Writer: Export PDF`):
     - In Google Cloud Console, enable **Google Docs API** and **Google Drive API**.
     - Create an OAuth 2.0 Web Application Client with Redirect URI:
       `http://localhost:5678/rest/oauth2-credential/callback`
     - Create both **Google Drive OAuth2 API** and **Google Docs OAuth2 API** credentials in n8n and complete OAuth sign-in.
     - Select **Google Drive OAuth2** on `Docs Writer: Create Google Doc` (HTTP Request node using Predefined Credential Type `Google Drive OAuth2 API`) and `Docs Writer: Export PDF`, and **Google Docs OAuth2** on `Docs Writer: Read Back Google Doc`.

---

## 5. Node-by-Node & Scenario Testing

### 5.1 Unit / Node-by-Node Testing (`Execute Node`)
Test nodes sequentially in the n8n editor:
1. **Load Sample Brief → Init Run & Telemetry**: Click **Execute step** and verify `run_id`, `started_at_ms`, and `budget_cap_usd` are populated.
2. **Head Planner → Log Head Planner Telemetry**: Execute and verify valid JSON with `research_questions` and `search_queries`.
3. **Research Agent → Validate Citations & Log Research**: Execute and verify:
   - Tool calls fired to `mcp_server` (visible in `docker compose logs mcp_server`).
   - `citation_audit.uncited_claims_flagged === 0`.
   - `citation_audit.broken_links === 0`.
   - `citation_audit.source_quality_ratio >= 0.8`.
4. **Analyst Agent → Log Analyst Telemetry**: Execute and verify Competitor Comparison Table, Pricing Matrix, SWOT, and 4P/7P sections all cite `[EV-XXXXXXXX]`.
5. **Strategy Agent → Assemble GTM Document & Final Telemetry**: Execute and verify `doc_html` and `drive_multipart_body` are generated with native `<h2>`, `<h3>`, `<table>`, `<ul>`, `<strong>`, `<em>`, and `<a>` elements (no raw `##`, `|---|`, `===`, or trailing conversational chatter).
6. **Docs Writer (Create Google Doc → Read Back Google Doc → Post-Write Validation → Export PDF)**:
   - Execute `Docs Writer: Create Google Doc` (uploads the HTML via Google Drive v3 multipart upload with `mimeType: application/vnd.google-apps.document` so Google converts it into a native Google Doc with real headings, tables, lists, and clickable links).
   - Execute `Docs Writer: Read Back Google Doc` and `Post-Write Validation`, and verify `formatting_drift_audit` reports:
     - `zero_raw_markdown_drift: true` (`drift_violations: []`)
     - `native_tables_count > 0` and `native_headings_count > 0`
     - `all_evidence_ids_intact: true` and `all_links_intact: true`
     - `all_sections_intact: true`
   - Execute `Docs Writer: Export PDF` and open the Google Doc URL to visually inspect the rendered headings, tables, and PDF output.

### 5.1.1 Offline Unit Test for Markdown-to-Google-Docs Converter
You can verify the converter and drift validator locally with Node.js:
```powershell
node n8n/scripts/test_markdown_to_gdocs.js
```

### 5.2 Scenario Test via Webhook (`n8n/fixtures/scenario_brief_saas.json`)
Activate the workflow (or click **Listen for test event** on `Webhook Trigger`) and run:
```powershell
curl.exe -s -X POST http://localhost:5678/webhook-test/gtm-research `
  -H "Content-Type: application/json" `
  --data-binary "@n8n/fixtures/scenario_brief_saas.json"
```
Validate the response against `n8n/fixtures/golden_expected_schema.json`.

### 5.3 Exporting Updated Workflow JSON
After any edits in the n8n UI, export via **Workflow Menu (⋯) → Download** and overwrite `n8n/gtm_multi_agent_workflow.json` (or use `docker exec capstone-n8n n8n export:workflow --all --output=/files/n8n/exported_workflows.json`).

---

## 6. Risk Mitigations Mapped to Implementation

| Risk (from `capstone-project.pdf`) | Scope 1 Mitigation Implemented |
| --- | --- |
| **Source volatility** | `mcp_server/cache.py` caches JSON responses with TTL, persists timestamped page snapshots in `/app/cache/snapshots/` with SHA-256 hashes, and attaches `retrieved_at` UTC timestamps. |
| **API rate limits** | `mcp_server/tools.py` implements exponential backoff + jitter on HTTP 429/5xx and supports `SERPAPI_FALLBACK_KEYS` rotation; n8n Agent & Google nodes enable `retryOnFail` (3 tries, 2–3s backoff). |
| **Hallucinations** | Deterministic Evidence IDs (`EV-XXXXXXXX`) assigned by MCP tools; `Validate Citations & Log Research` node audits every claim and flags uncited claims. |
| **Formatting drift** | Strategy/Analyst prompts suppress conversational closings, prevent duplicate Competitor/Pricing tables between Section 5 and Appendix A, and enforce real verified URLs; `Assemble GTM Document & Final Telemetry` converts Markdown into semantic HTML using Unicode PUA sentinels (preventing `__CAPSTONE_BR__` corruption), renders multi-bullet `<br>` table cells as clean `<ul><li>` lists, handles pipe tables cleanly, and deduplicates overlapping appendix sections; `Docs Writer: Read Back Google Doc` + `Post-Write Validation` audit the actual Google Doc for zero raw Markdown/pipe/placeholder tokens (`##`, `|---|`, `\| ... \|`, `===`, `**`, `<br>`, `CAPSTONE_BR`), intact `EV-...` IDs, intact links, and native tables/headings. |
| **Cost overruns** | `maxTokens` caps set on every LLM node; cumulative token/cost tracking in telemetry nodes aborts the run if `total_estimated_cost_usd > BUDGET_CAP_USD`. |

---

## 7. Debugging Playbook

1. **n8n cannot reach MCP Server (`ECONNREFUSED` on `localhost:8000`)**
   - Inside Docker, `localhost` refers to the `n8n` container itself. Always use `http://mcp_server:8000/sse` (service name on `capstone_net`).
2. **MCP Client Tool shows empty tool list**
   - Confirm `mcp_server` is healthy (`docker compose ps`) and test `curl.exe -N --max-time 3 http://localhost:8000/sse`.
   - Ensure `N8N_COMMUNITY_PACKAGES_ALLOW_TOOL_USAGE=true` is set in `docker-compose.yml`.
3. **SerpAPI returns HTTP 429 / 401**
   - Check `SERPAPI_API_KEY` in `.env`, add optional `SERPAPI_FALLBACK_KEYS`, or switch to `MCP_MOCK_MODE=true` for offline testing, then run `docker compose up -d --force-recreate mcp_server`.
4. **Google Docs / Drive OAuth `redirect_uri_mismatch`**
   - Verify Google Cloud OAuth Redirect URI exactly matches `http://localhost:5678/rest/oauth2-credential/callback` and `WEBHOOK_URL=http://localhost:5678/`.
5. **n8n fails to decrypt credentials after restart**
   - Never change `N8N_ENCRYPTION_KEY` once credentials are saved in `capstone_n8n_data`. Keep `.env` backed up safely outside git.
6. **Budget cap exceeded during testing**
   - Use `LLM_MODEL=gpt-4o-mini`, reduce `num_results` in Research Agent queries, or raise `BUDGET_CAP_USD` in `.env`.
7. **`Error: access to env vars denied` in Code or Expression nodes**
   - Recent n8n versions default `N8N_BLOCK_ENV_ACCESS_IN_NODE=true`. Ensure `N8N_BLOCK_ENV_ACCESS_IN_NODE: "false"` is set in `docker-compose.yml` and recreate the `n8n` container (`docker compose up -d n8n`).

---

## 8. Repository Layout & Public GitHub Readiness

```text
Capstone-project/
├── .env.example                 # Safe template (committed); keep .env untracked
├── .gitignore                   # Excludes .env, .client_secret*.json, caches, venvs, logs
├── docker-compose.yml           # Isolated Scope 1 stack (capstone-n8n + capstone-mcp-server)
├── docs/
│   └── n8n-scope1-notes.md      # Architecture, setup, credential wiring & debugging guide
├── mcp_server/                  # Reusable Python FastMCP research server (SSE + REST)
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── cache.py
│   ├── tools.py
│   ├── server.py
│   └── tests/test_tools.py
├── n8n/
│   ├── gtm_multi_agent_workflow.json   # Exported Scope 1 workflow (v3 polished Docs export)
│   ├── fixtures/                       # Scenario brief, golden schema, mock MCP outputs
│   └── scripts/                        # Standalone Markdown->HTML converter & unit tests
└── samples/                     # Clean, public-ready GTM sample outputs (.md + .html)
```

> **Security check before `git push`:** Verify `.env` and any local Google OAuth JSON files (e.g., `.client_secret_.json`) are ignored via `git status --ignored` and never committed.
