'use strict';

const assert = require('assert');
const {
  buildRichGtmHtml,
  deduplicateAppendixMarkdown,
  validateWrittenDocText,
} = require('./markdown_to_gdocs_html');

const sampleStrategy = `## 1. Executive Summary
PulseOps AI targets mid-market DevOps teams [EV-9E06C5D2, EV-62FB1CF3].
---
## 2. Ideal Customer Profiles (ICPs) & Buyer Personas
### ICPs
- **Mid-Market B2B SaaS Engineering Organizations**
  - Employee size: 100-1500
  - Geography: North America and Europe
---
## 3. Value Proposition & Differentiation
- **Simplified, Predictable Pricing:** Flat-tier pricing starting at $29/active service/mo [EV-9E06C5D2].
---
## 4. Positioning & Core Messaging Matrix
| Audience | Key Message | Supporting Proof Points |
|---|---|---|
| DevOps Managers | "Simplify your observability costs." | Flat-tier pricing eliminates bill shock. |
---
## 5. Competitive Landscape & Pricing Strategy
### Pricing Strategy
- **Flat-Tier Pricing:** Starting at $29 per active service per month. See Appendix A for the detailed Competitor Comparison Table and Pricing Matrix [EV-A1DB7699, EV-53738E48, EV-FD2545CC, EV-7B202FA0].
---
## 6. Channel Strategy & Demand Generation
*Note: GTM channel conversion data is a current gap.*
---
## 7. 30 / 60 / 90-Day Launch Plan
| Timeframe | Objectives & Milestones | Owners | Targets / Metrics |
|---|---|---|---|
| **Day 0-30** | - Finalize pricing model and SOC 2 Type II roadmap <br>- Build sales enablement materials <br>- Initiate direct sales outreach pilot <br>- Launch SEO/SEM campaigns | Product, Compliance, Sales, Marketing | - Pricing finalized <br>- 10 pilot sales meetings <br>- 5K website visits <br>- 500 webinar signups |
| **Day 31-60** | - Expand direct sales pipeline <br>- Launch free trial program <br>- Participate in KubeCon | Sales, Customer Success, Marketing | - 50 qualified leads <br>- 100 free trial signups <br>- NPS > 60 |
| **Day 61-90** | - Close initial deals and onboard customers <br>- Publish case studies <br>- Optimize GTM channels | Sales, Marketing, Customer Success | - 10 paying customers <br>- $15K MRR (~50 active services/customer) <br>- 20% trial-to-paid conversion |
---
## 8. KPIs, Risks & Mitigations
- **Sales Pipeline Growth:** Qualified leads per month.
---
## 9. Verified Evidence & Citation Appendix
| Evidence ID | Source Description | URL / Source Link |
|---|---|---|
| EV-A1DB7699 | Datadog pricing and feature analysis | [Datadog Pricing](https://www.datadoghq.com/pricing/) |
| EV-9E06C5D2 | Pricing complexity & bill shock comparison | [Vantage Cost Comparison](https://www.vantage.sh/blog/datadog-vs-grafana-cost) |
| EV-62FB1CF3 | Grafana Cloud compliance certifications | [Grafana Compliance](https://grafana.com/docs/grafana-cloud/security/compliance/) |
---
*End of GTM Strategy Document*
If you need me to help fill the data gaps or develop GTM channel strategies, just let me know!`;

const sampleAnalyst = `### 1. Competitor Comparison Table
| Vendor | Core Positioning | Evidence IDs |
|---|---|---|
| Datadog | Cloud monitoring & APM | EV-A1DB7699, EV-9E06C5D2 |
| Dynatrace | AI-powered full-stack monitoring | EV-53738E48, EV-9E06C5D2 |
---
### 2. Pricing Matrix
| Vendor | Pricing Model | Entry Tier | Evidence IDs |
|---|---|---|---|
| Datadog | Per host + container + GB | $15-$23/host/mo | EV-A1DB7699 |
| New Relic | Hybrid user + data ingest | 100 GB free | EV-FD2545CC |
| Grafana Cloud | Usage-based hourly + GB | Free tier | EV-7B202FA0 |
---
### 3. Qualitative Synthesis
#### SWOT Analysis
**Strengths:**
- Comprehensive host/container pricing [EV-A1DB7699].
---
### 4. Key Market Insights & White-Space Opportunities
- Pricing complexity creates buyer confusion [EV-9E06C5D2].`;

const html = buildRichGtmHtml({
  docTitle: 'GTM Strategy — PulseOps AI (GTM-TEST)',
  generatedIso: '2026-12-06T12:46:07.122Z',
  runId: 'GTM-TEST',
  totalLatencyMinutes: 2.06,
  totalCostUsd: 0.006811,
  strategyMarkdown: sampleStrategy,
  analystMarkdown: sampleAnalyst,
});

// 1. Regression test for the Section 7 multi-<br> placeholder bug
assert(!/CAPSTONE_BR|CAPSTONE_LINK|__CAPSTONE|\uE000|\uE001/i.test(html), 'Leaked internal placeholder token found in HTML!');
assert(html.includes('<ul style="margin:0;padding-left:16px;"><li style="margin:0 0 2px 0;">Finalize pricing model'), 'Expected multi-bullet <br> table cell to render as clean <ul><li> list!');

// 2. Verify native HTML structure
assert(html.includes('<h2 '), 'Expected native <h2> headings');
assert(html.includes('<h3 '), 'Expected native <h3> headings');
assert(html.includes('<h4 '), 'Expected native <h4> headings');
assert(html.includes('<table '), 'Expected native <table> elements');
assert(html.includes('<strong>Day 0-30</strong>'), 'Expected bold formatting inside table cell');
assert(html.includes('<a href="https://www.datadoghq.com/pricing/"'), 'Expected native clickable link');
assert(!html.includes('If you need me to help fill'), 'Expected trailing LLM chatter to be stripped');
assert(!html.includes('End of GTM Strategy Document'), 'Expected redundant footer line to be stripped');
assert(!html.includes('Key Market Insights &amp; White-Space'), 'Expected redundant Appendix Key Market Insights to be deduplicated');

// 3. Verify deduplication when Strategy ALSO contains a Competitor table in Section 5
const stratWithDupTable = sampleStrategy.replace(
  '### Pricing Strategy',
  '### Competitive Landscape Summary\n| Vendor | Pricing Model |\n|---|---|\n| Datadog | Per host |\n\n### Pricing Strategy'
);
const deduped = deduplicateAppendixMarkdown(sampleAnalyst, stratWithDupTable);
assert(!deduped.includes('Competitor Comparison Table'), 'Expected duplicate Competitor Comparison Table to be stripped from Appendix A');
assert(deduped.includes('Pricing Matrix'), 'Expected non-duplicate Pricing Matrix to be kept');
assert(deduped.includes('SWOT Analysis'), 'Expected SWOT Analysis to be kept');

// 4. Simulate Google Docs plain text extracted after HTML->Docs conversion & run drift validator
const simulatedPlainText = html
  .replace(/<style[\s\S]*?<\/style>/gi, '')
  .replace(/<br\s*\/?>/gi, '\n')
  .replace(/<\/(p|h1|h2|h3|h4|li|tr|div)>/gi, '\n')
  .replace(/<[^>]+>/g, '')
  .replace(/&amp;/g, '&')
  .replace(/&nbsp;/g, ' ')
  .replace(/&#8226;/g, '•');

const audit = validateWrittenDocText(
  simulatedPlainText,
  ['EV-9E06C5D2', 'EV-62FB1CF3', 'EV-A1DB7699', 'EV-53738E48', 'EV-FD2545CC', 'EV-7B202FA0'],
  [
    'https://www.datadoghq.com/pricing/',
    'https://www.vantage.sh/blog/datadog-vs-grafana-cost',
    'https://grafana.com/docs/grafana-cloud/security/compliance/',
  ],
  ['1. Executive Summary', '2. Ideal Customer Profiles', '7. 30 / 60 / 90-Day Launch Plan', '9. Verified Evidence']
);

assert.strictEqual(audit.zero_raw_markdown_drift, true, `Drift violations: ${audit.drift_violations}`);
assert.strictEqual(audit.all_evidence_ids_intact, true, `Missing EV IDs: ${audit.missing_evidence_ids}`);
assert.strictEqual(audit.all_sections_intact, true, `Missing sections: ${audit.missing_sections}`);

// 5. Verify drift validator CATCHES leaked placeholders & raw pipe rows
const negativeAudit = validateWrittenDocText(
  'Day 0-30 __CAPSTONE_BR something CAPSTONE_BR__\n| Col1 | Col2 |\n| Val1 | Val2 |',
  [],
  [],
  []
);
assert(negativeAudit.drift_violations.includes('leaked_internal_placeholder'), 'Validator must catch leaked placeholder tokens');
assert(negativeAudit.drift_violations.includes('raw_pipe_table_row'), 'Validator must catch raw pipe table rows');

console.log('ALL POLISHED MARKDOWN-TO-GDOCS-HTML, DEDUPE & DRIFT TESTS PASSED!');
console.log('Audit result:', JSON.stringify(audit, null, 2));
