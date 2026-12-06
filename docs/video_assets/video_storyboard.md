# Capstone Demo Video Storyboard & Editing Guide (~3m 15s / 195s)

**Project:** Multi-Agent Market Research & Go-To-Market (GTM) Planning (`n8n` Scope 1 vs. `CrewAI Flows` Scope 2 on Shared FastMCP)  
**Target Resolution:** `1920x1080` (16:9, 30 fps)  
**Visual Theme:** Dark-mode engineering aesthetic (`#0D1117` slate canvas) matching the existing n8n dark canvas, Streamlit dark UI, and `slides_cards.html` visual cards.  
**Veo Credit Budget:** **3 × 8-second clips (24s total)** — strictly abstract, text-free dark-mode motion slots so zero credits are wasted on garbled text retries. All legible metrics, tables, and code stay on real captures and 1080p HTML/PNG cards.

---

## 0. Pre-Flight Privacy & Visual Hygiene Checklist

Before importing or recording any footage:
- **Never capture or display:** `.env`, `.client_secret.json`, `crewai_gtm/cache/google_token.json`, browser address bars showing personal Google Doc URLs/IDs, or local user profile paths.
- **Existing screenshot & final PDF hygiene check (ALL CLEAN & SANITIZED):**
  - Curated, cropped, and merged showcase PNGs live in `docs/screenshots/` (`scope1_n8n_workflow_overview.png`, `scope1_n8n_research_mcp.png`, `scope2_crewai_streamlit_ui.png`, `scope2_crewai_gtm_plan_spread.png`) — zero clipped toolbars, zero `localhost` hover links, zero personal info, and zero raw `<br>` preview artifacts.
  - Both final Google Docs PDFs in `docs/video_assets/` (`GTM Strategy — PulseOps AI (GTM-N8N-20261206132759-77YZ) - Google Docs.pdf` and `GTM Strategy — PulseOps AI (GTM-CREW-20261206152157-055F) - Google Docs.pdf`) are verified clean (zero emails, zero Google Doc URLs, zero personal metadata) and match every benchmark figure across the repo.

---

## 1. Master Shot-by-Shot Timeline (195 Seconds Total)

| Timecode | Dur | Scene | Primary Visual Asset(s) | Motion / Overlay | Voiceover Focus |
|---|---|---|---|---|---|
| `0:00 – 0:08` | 8s | **1. Hook (Veo Slot 1)** | **Veo Clip 1** (`veo_01_intro_nodes.mp4`, 8s) | Overlay title lower-third at `0:03`: *"Multi-Agent GTM Planning — n8n vs. CrewAI"* | Problem hook: turning raw market briefs into verified GTM plans without hallucinations or formatting drift. |
| `0:08 – 0:28` | 20s | **2. Architecture & Scenario** | `card_1_architecture.png` (from `slides_cards.html`) + PiP inset of `n8n/fixtures/scenario_brief_saas.json` | Slow zoom 100%→104%; highlight 4 agents & shared FastMCP box | Introduce the 4 specialist agents, shared FastMCP server (`localhost:8000`), and the identical **PulseOps AI** SaaS brief. |
| `0:28 – 0:48` | 20s | **3. Shared FastMCP Engine** | `mcp_server/server.py` (lines 36–91) + optional 6s terminal clip (`curl /health`) + `crewai_gtm/outputs/GTM-CREW-20261206152157-055F/02_mcp_tool_calls.json` | Callout badges: `serpapi_search`, `fetch_page_snapshot`, `verify_links`, `24h TTL cache` | Explain how both scopes reuse one Python FastMCP server with deterministic `EV-XXXXXXXX` IDs, SHA-256 snapshots, and concurrent link checks. |
| `0:48 – 1:18` | 30s | **4. Scope 1: n8n Visual DAG** | `docs/screenshots/scope1_n8n_workflow_overview.png` (12s) → `docs/screenshots/scope1_n8n_research_mcp.png` (10s) → `GTM Strategy — PulseOps AI (GTM-N8N-20261206132759-77YZ) - Google Docs.pdf` (8s) | Zoom across the 4 green-checked n8n segments and highlight `16` MCP tool calls + final Google Doc PDF | Walk through Scope 1 (`GTM-20261206132759-77YZ`): Webhook/Brief → Head Planner → Research Agent (`16` MCP tool calls) → Analyst → Strategy → Google Docs read-back & PDF export (`1.58 min`, `$0.0064`). |
| `1:18 – 1:26` | 8s | **5. Transition (Veo Slot 2)** | **Veo Clip 2** (`veo_02_code_transition.mp4`, 8s) | Text title wipe at `1:21`: *"Scope 2: Code-First CrewAI Flows + Streamlit UI"* | Pivot from low-code visual orchestration to typed Python state hand-offs in Scope 2. |
| `1:26 – 1:56` | 30s | **6. Scope 2: CrewAI Flow & Chatbot UI** | `crewai_gtm/src/crewai_gtm/flow.py` (`@start`/`@listen` snippet, 7s) → `docs/screenshots/scope2_crewai_streamlit_ui.png` (8s) → `docs/screenshots/scope2_crewai_gtm_plan_spread.png` (8s) → `07_golden_scenario_report.json` (`12/12 passed`, 7s) | Highlight KPI strip (`2.05 min`, `$0.0271`, `88% quality`, `0 broken`, `PASS`) + Positioning Matrix | Show typed Pydantic `GTMFlowState`, per-run artifact retention (14 files + `run_events.jsonl`), 14/14 unit tests, 12/12 golden checks, and the interactive Streamlit chatbot UX. |
| `1:56 – 2:26` | 30s | **7. Evidence, Drift Guardrails & Final Export** | `card_3_guardrails.png` (12s) → split-screen `02_research_evidence.json` + sanitized `06_run_summary.json` (`formatting_drift_audit`, 8s) → scroll/flip through `GTM Strategy — PulseOps AI (GTM-CREW-20261206152157-055F) - Google Docs.pdf` (10s) | Highlight callouts: `17 checked → 5 broken dropped → 0 broken`, `PUA \uE000BR\uE001`, `15 headings · 8 tables · 0 drift` | Prove hallucination & formatting-drift guardrails end-to-end: `EV-XXXXXXXX` ledger cross-checks, Unicode PUA HTML conversion, and Google Docs API v1 read-back validation. |
| `2:26 – 2:56` | 30s | **8. Side-by-Side Benchmark & Trade-Offs** | `card_2_benchmarks.png` (22s) → quick inset of `05_telemetry.json` (`scope1_baseline_comparison`, 8s) | Animated callout boxes highlighting `1.58m vs 2.05m`, `$0.0064 vs $0.0271`, `75% vs 100% RQ coverage` | Compare Scope 1 vs. Scope 2 honestly: explain token accounting differences (stage char estimate vs. exact 45,229 ReAct tokens), latency vs. RQ coverage, and when to pick n8n vs. CrewAI. |
| `2:56 – 3:07` | 11s | **9. Risk Mitigations & Production Readiness** | Quick montage: `README.md` Section 5 Risk Table (5s) + `crewai_gtm/outputs/GTM-CREW-20261206152157-055F/` artifact folder view (6s) | Badges: `TTL Cache`, `Backoff + Jitter`, `EV Ledger`, `PUA Sentinels`, `$1.00 Cap` | Summarize all 5 capstone risk mitigations and reproducible `uv` + Docker Compose packaging. |
| `3:07 – 3:15` | 8s | **10. Closing (Veo Slot 3)** | **Veo Clip 3** (`veo_03_outro_pulse.mp4`, 8s) | Clean end-card overlay: *"4 Agents · 1 Shared FastMCP Server · 2 Orchestrators · 12/12 Golden Checks Passed"* | Crisp wrap-up and thank-you sign-off. |

---

## 2. Detailed Voiceover & Visual Direction Notes

### Scene 1 (`0:00–0:08`) — Hook *(Veo Slot 1)*
- **Visual:** `veo_01_intro_nodes.mp4` with clean fade-in title overlay.
- **Voiceover (~20 words):**  
  > *"Most multi-agent market research demos hallucinate citations and break document formatting. Here is how we engineered one—twice—with zero broken links and zero formatting drift."*

### Scene 2 (`0:08–0:28`) — Architecture & Golden Scenario
- **Visual:** Full-screen `card_1_architecture.png`, briefly overlaying a cropped view of `n8n/fixtures/scenario_brief_saas.json` (lines 1–19) at `0:20`.
- **Voiceover (~50 words):**  
  > *"We built a four-agent GTM planning pipeline—Head Planner, Research Agent, Analyst Agent, and Strategy Agent—running on one shared Python FastMCP research server. To make an apples-to-apples benchmark, both Scope 1 in n8n and Scope 2 in CrewAI Flows execute the exact same PulseOps AI mid-market Kubernetes observability brief against Datadog, Dynatrace, New Relic, and Grafana Cloud."*

### Scene 3 (`0:28–0:48`) — Shared FastMCP Server (`mcp_server/`)
- **Visual:** Code highlight of `mcp_server/server.py` (showing `@mcp.tool()` definitions for `serpapi_search`, `fetch_page_snapshot`, `verify_links`), cutting to `02_mcp_tool_calls.json` showing sub-millisecond cache hits (`0.21 ms`) and concurrent `verify_links` on 17 candidate URLs.
- **Voiceover (~50 words):**  
  > *"Rather than duplicating tool logic, both orchestrators talk to our local FastMCP server over SSE and REST. Every search query is TTL-cached and stamped with deterministic `EV-XXXXXXXX` SHA-256 IDs. Page snapshots are bounded to 2,500 characters to cap token spend, and `verify_links` concurrently audits every URL before a single claim reaches the analyst."*

### Scene 4 (`0:48–1:18`) — Scope 1: n8n Visual DAG
- **Visual:** Sequence of the four verified n8n execution screenshots:
  1. `n8n/1.png`: Manual/Webhook Trigger → `Init Run & Telemetry` → `Head Planner`
  2. `n8n/2.png`: `Research Agent` (`4` LLM turns, `16` MCP tool calls) → `Validate Citations & Log Research` → `Analyst Agent`
  3. `n8n/3.png`: `Strategy Agent` → `Assemble GTM Document & Final Telemetry` → `Docs Writer: Create Google Doc` → `Read Back Google Doc` → `Post-Write Validation`
  4. `n8n/4.png`: `Export PDF` → `Finalize & Return Summary` → `Respond to Webhook`
- **Voiceover (~75 words):**  
  > *"In Scope 1, n8n orchestrates all 23 nodes visually inside Docker Compose. Every green check here is a verified run for PulseOps AI. The Head Planner decomposes the brief into four research questions. The Research Agent invokes our MCP server 16 times, followed by an automated citation-audit code node. The Analyst builds competitor, pricing, SWOT, and 4P/7P tables, the Strategy Agent drafts nine GTM sections, and our Docs Writer uploads native HTML to Google Docs, reads it back to check for drift, and exports a PDF—completing in 1.58 minutes."*

### Scene 5 (`1:18–1:26`) — Mid-Video Transition *(Veo Slot 2)*
- **Visual:** `veo_02_code_transition.mp4` with clean chapter wipe.
- **Voiceover (~18 words):**  
  > *"Next, we rebuilt the exact same four-agent architecture code-first using CrewAI Flows, `uv`, and an interactive Streamlit UI."*

### Scene 6 (`1:26–1:56`) — Scope 2: CrewAI Flows & Streamlit Chatbot UI
- **Visual:**
  - `1:26–1:34`: `crewai_gtm/src/crewai_gtm/flow.py` highlighting `@start() initialize_and_plan_research`, `@listen` state hand-offs, and Pydantic `GTMFlowState`.
  - `1:34–1:48`: `CrewAI-GTM-Multi-Agent-Planner-Scope-2--12-06-2026_09_20_PM.png` — zoom on the top KPI bar (`2.05 min`, `$0.0271`, `8` verified citations, `88%` primary/top-tier quality, `PASS` drift) and slow pan over Sections 1–5.
  - `1:48–1:56`: `crewai_gtm/outputs/GTM-CREW-20261206152157-055F/07_golden_scenario_report.json` (`12/12` checks `"passed": true`) or live `pytest` (`14/14 passed`).
- **Voiceover (~75 words):**  
  > *"In Scope 2, `GTMPlanningFlow` replaces canvas wires with typed `@start` and `@listen` Python methods backed by Pydantic state. Every run persists 14 structured interim artifacts plus machine-readable JSONL logs, backed by 14 passing `pytest` tests and a 12-for-12 golden scenario verifier. Wrapping the Flow in Streamlit gives stakeholders a live chatbot workspace with stage progress, citation audit tables, real-time telemetry deltas against our n8n baseline, and one-click HTML and PDF exports."*

### Scene 7 (`1:56–2:26`) — Evidence Grounding, PUA Sentinels & Final Export
- **Visual:**
  - `1:56–2:08`: Full-screen `card_3_guardrails.png`.
  - `2:08–2:16`: Split view of `02_research_evidence.json` (`EV-A1DB7699`, `EV-53738E48`, `17` checked / `5` broken dropped) and `06_run_summary.json` (`formatting_drift_audit`: `15` native headings, `8` native tables, `8/8` links, `0` violations).
  - `2:16–2:26`: Rendered pages of `crewai_gtm/outputs/GTM-CREW-20261206152157-055F/gtm_plan.pdf` and `samples/sample_gtm_pulseops_ai.html` showing crisp native tables, clickable links, and Appendix A.
- **Voiceover (~75 words):**  
  > *"Reliability comes from two strict guardrails. First, evidence grounding: during the live CrewAI run, `verify_links` caught and dropped 5 broken candidate URLs out of 17, cross-checking every retained `EV-XXXXXXXX` ID against our tool ledger for zero uncited claims. Second, formatting drift: naive regex replaces corrupt underscore placeholders during bold/italic conversion. Our Unicode Private Use Area sentinel converter eliminates raw Markdown leaks, and Google Docs API read-back confirms 15 native headings, 8 native tables, 8 clickable links, and zero violations."*

### Scene 8 (`2:26–2:56`) — Side-by-Side Benchmark & Trade-Offs
- **Visual:** Full-screen `card_2_benchmarks.png` (22s) with subtle animated highlights on latency, cost, and RQ coverage rows, followed by an 8s zoom onto `05_telemetry.json`'s `scope1_baseline_comparison` JSON block.
- **Voiceover (~80 words):**  
  > *"Side by side on `gpt-4.1-mini`, both scopes crush our capstone targets of under 15 minutes and under one dollar per run. n8n finished faster at 1.58 minutes with a stage-estimated cost of 0.6 cents. CrewAI ran 2.05 minutes at 2.7 cents—because `CrewOutput.token_usage` counts every single ReAct tool turn, 45,229 tokens total, while achieving 100% research question coverage across all four RQs versus 75% in n8n. In short: pick n8n for visual ops and quick OAuth wiring; pick CrewAI Flows for typed state, automated CI, and custom app embedding."*

### Scene 9 (`2:56–3:07`) — Risk Mitigations & Reproducibility
- **Visual:** Brief shot of `README.md` Section 5 (Risk Mitigations table) + folder tree of `crewai_gtm/outputs/GTM-CREW-20261206152157-055F/` showing all 15 persisted files (`00` through `07`, HTML, PDF, JSONL).
- **Voiceover (~30 words):**  
  > *"Every capstone risk—source volatility, rate limits, hallucinations, formatting drift, and cost overruns—is mitigated in code with TTL caching, exponential backoff, budget caps, and full artifact retention."*

### Scene 10 (`3:07–3:15`) — Closing *(Veo Slot 3)*
- **Visual:** `veo_03_outro_pulse.mp4` with crisp white/emerald end-card overlay.
- **Voiceover (~20 words):**  
  > *"Four specialist agents, one shared FastMCP server, two production-ready orchestrators, and 12 out of 12 golden checks passed. Thanks for watching."*

---

## 3. Exact 8-Second Veo Clip Prompts (Zero-Retry Design)

> **Why these prompts save credits:** Each prompt avoids requesting readable text, UI screens, or logos (the #1 cause of Veo regeneration). Every clip uses `#0D1117` dark slate lighting with cyan (`#38BDF8`), emerald (`#10B981`), and indigo (`#818CF8`) accents so cuts into n8n, Streamlit, and `slides_cards.html` look seamless.

### Veo Slot 1 — `veo_01_intro_nodes.mp4` (`0:00–0:08`, 8 seconds)
- **Role:** Cold open hook background behind title lower-third.
- **Prompt:**
  > `Sleek minimal 3D motion graphics on a deep dark slate background (#0D1117). Four glowing translucent glass spheres arranged horizontally connected by crisp luminous cyan and emerald light beams pulsing steadily from left to right, sending fine streams of golden data particles into a clean crystalline document prism on the right. Subtle shallow depth of field, slow smooth camera push-in, modern enterprise developer keynote aesthetic, ultra-sharp, no text, no letters, no watermarks.`

### Veo Slot 2 — `veo_02_code_transition.mp4` (`1:18–1:26`, 8 seconds)
- **Role:** Visual bridge from Scope 1 (visual DAG) to Scope 2 (typed Python CrewAI Flows).
- **Prompt:**
  > `Abstract dark-mode technology transition on deep charcoal slate (#0D1117). Glowing geometric flowchart nodes smoothly morph and dissolve into sleek parallel strands of glowing indigo and emerald geometric light ribbons flowing through a minimalist glass pipeline. Smooth lateral camera glide left to right, crisp specular reflections, restrained enterprise keynote lighting, no text, no numbers, no logos.`

### Veo Slot 3 — `veo_03_outro_pulse.mp4` (`3:07–3:15`, 8 seconds)
- **Role:** Clean closing background behind final summary end-card overlay.
- **Prompt:**
  > `Minimalist dark slate studio backdrop (#0D1117) with a subtle radial grid and four softly glowing emerald and cyan orbital rings gently converging into a balanced symmetrical halo in the center. Slow calm pull-back camera motion, high-end software engineering keynote closing aesthetic, soft ambient glow, plenty of clean dark negative space for overlay graphics, no text, no letters.`

---

## 4. Optional Live Terminal Recording Snippets (15–20s Total)

If you want a few seconds of live motion instead of purely static code/JSON shots, run these exact safe commands (none print secrets):

```powershell
# 1. Verify shared FastMCP server health (Scene 3 — ~4s clip)
curl.exe -s http://localhost:8000/health

# 2. Run Scope 2 unit test suite: 14/14 passing in ~6s (Scene 6 — ~6s clip)
uv --directory crewai_gtm run pytest -v

# 3. Run offline deterministic golden scenario check: 12/12 passed (Scene 6 — ~5s clip)
uv --directory crewai_gtm run crewai-gtm-scenario
```

---

## 5. Video Editor Setup & Pacing Tips

- **Timeline settings:** `1920x1080`, `30 fps`, background fill `#0D1117`.
- **Transitions:** `0.25s–0.35s` cross-dissolve between cards/screenshots; hard cut or dip-to-dark into Veo clips.
- **Motion on stills:** Apply a subtle `100% -> 104%` Ken Burns scale over 8–12s on `card_1_architecture.png`, `card_2_benchmarks.png`, `card_3_guardrails.png`, and `n8n/1.png`–`4.png` so no frame feels frozen.
- **Audio:** Record voiceover cleanly at `-14 LUFS` with subtle low-volume (`-26 dB`) ambient synth bed underneath.
