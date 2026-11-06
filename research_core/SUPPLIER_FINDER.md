# Research supplier finder

Implemented on `feature/research-supplier-finder`. This is an additive feature on
the existing `/research` page. The materials-document review, research case
history, team drafts, dashboard, Accounts Payable and payment implementations
remain in place. The supplier finder cannot order, pay, negotiate or send email.

## Run

From `G:\contextcon\munim`, use the existing environment:

```powershell
.\.venv\Scripts\python.exe -m uvicorn kanaku_pulla.web:app --host 127.0.0.1 --port 8002
```

Open `http://127.0.0.1:8002/research`. Using a different port allows the already
running app to stay available while this feature branch is tested. A running
server without `--reload` needs restarting to load the new source.

Enter:

> Find 500 g of analytical-grade glucose with at least 99.5% purity, available for delivery to IIT Kanpur within seven days.

The page shows extracted requirements, progress, up to five distinct suppliers,
source quotations, timestamps and credit usage. The recommended section contains
only verified matches. Unknown grade, purity, stock, company identity or requested
delivery conditions keep a listing out of that section. Zero recommendations is
a valid result; public catalogues usually cannot confirm delivery to a particular
institution within seven days.

There is an optional field for up to six direct product URLs. This skips search
and uses Web Fetch, providing a useful fallback for unavailable/noisy search.
Search failures never produce fictional supplier recommendations.

## Configuration and credit controls

Uses the existing `config.crustdata_key()` configuration, including its local
credential-file fallback. No key is printed or embedded in the UI. Existing
`KANAKU_OFFLINE=1` disables live discovery. The legacy research sandbox's
`KANAKU_RESEARCH_MODE=demo` does not make supplier results fictional: the finder
always uses live sources or their dated cache.

The shared model router is used only when its entire configured provider route
is OpenRouter and the selected model ends in `:free`. It never falls through to
Anthropic, Gemini or another separately billed provider. If that free reader is
unavailable, common English requirements and explicit product-title specifications
are parsed conservatively without a model. Missing details remain missing.

Limits are hard-coded in `diligence_core/supplier_sources.py` for the demo:

- At most 3 Web Search requests, 6 product-page fetches, one batched Company
  Identify request and 3 basic company enrichments per search.
- At most 15 reserved Crustdata credits per search and 60 across the feature's
  persistent database. Reservations are written **before** a paid request.
- Account balance is checked using the free account endpoint before discovery;
  fewer than 115 remaining credits stops the search. No billing, subscription or
  top-up endpoint is called.
- Advertised prices come from the account permissions response. Only `basic_info`
  enrichment is allowed; premium fields are not requested. If a response reports
  more credits than its reserved price, processing stops.
- Actual `X-Credits-Used` headers are recorded. Missing headers are reported as
  unknown, with the conservative reservation retained. A reservation is a local
  spending limit, not a claim about the account's remaining balance.
- Responses and failures are persisted in `research_data/suppliers.db` (or the
  configured `KANAKU_RESEARCH_DATA` directory). Successful paid responses are
  reused for 24 hours; stale responses are not automatically repurchased. Account
  permissions are cached for 10 minutes; balance is always checked fresh.
- Requests are paced by the account's returned endpoint rate limits. A timeout,
  429, access failure, server failure or interrupted paid request is **not**
  automatically replayed because its charge may be uncertain. Other collected
  evidence remains available. The result page offers resume from cache.
- Re-submitting an identical request on the same UTC date returns its existing
  completed job without source/model calls. Concurrent cache reservations are
  protected by SQLite transactions.

Google-wrapped search links are resolved using only a public redirect header,
without authentication or following the destination. These resolutions are
cached and capped at 12 per run. Product content is fetched through Crustdata.
Tracking parameters and duplicate locale versions of a Sigma SKU are removed
from discovery candidates. Marketplaces are excluded from automatic discovery
because resolving a platform is not equivalent to verifying its third-party seller.

## Documented API integration

Schemas were checked on 2026-11-06 against the
[official documentation index](https://docs.crustdata.com/llms.txt).
All requests use `x-api-version: 2025-11-01` and the existing Bearer key.

| Endpoint | Purpose / request |
| --- | --- |
| `GET /account/credits` | Free preflight; gate on `account.credits` |
| `GET /account/endpoints?path=...` | Free permissions, rate limits and advertised base credits |
| `POST /web/search/live` | `{"query":"…","sources":["web"]}`; actual product discovery |
| `POST /web/enrich/live` | `{"urls":["https://supplier/product"]}`; Web Fetch, one page per cached request |
| `POST /company/identify` | `{"domains":["supplier.example"],"exact_match":true}`; canonical company IDs |
| `POST /company/enrich` | `{"crustdata_company_ids":[123],"fields":["basic_info"]}`; shortlisted company context |

The enabled account reported 1 base credit for Web Search, 1 for Web Fetch and 2
for basic Company Enrichment during preflight. Company Identify live responses
reported zero credits. These observations are account-specific, not universal
pricing promises. The application reads permissions again rather than assuming
this table is a permanent price list.

References: [Web Search](https://docs.crustdata.com/api-reference/web-apis/web-search),
[Web Fetch](https://docs.crustdata.com/api-reference/web-apis/web-fetch),
[Company Identify](https://docs.crustdata.com/api-reference/company-apis/identify-a-company-from-name-domain-id-or-profile-url),
[Company Enrich](https://docs.crustdata.com/api-reference/company-apis/get-full-company-enrichment),
[Account balance](https://docs.crustdata.com/api-reference/account-apis/get-account-credit-balance).

## Matching and evidence

Model output must contain exact quotations from the supplied source text, with
each value literally present in its quotation. Unverifiable fields are discarded.
The model does not make the final recommendation: deterministic rules compare
material, stated grade, minimum purity, units/quantity, exact requested pack size,
stock when requested, company identity and delivery evidence.

Purity ranges use their lower bound; impurity/water-content figures cannot be
relabeled as purity. ACS, HPLC, analytical standards and analytical reagent grade
are not silently treated as interchangeable. Mass and volume are not converted
into each other. Multiple identical packs can satisfy a quantity; buying excess
requires confirmation. Document links are labeled as linked, not as inspected
certificates. Being listed on Crustdata does not establish authorization,
certification, financial health or the genuineness of an individual shipment.

Company IDs deduplicate aliases; names alone never merge suppliers. A high
confidence identity and matching company website domain are required for the
official-host check. Manufacturer/distributor statements remain sourced claims.
The strongest product per supplier is retained, with at most five suppliers across
recommended, potential and non-compliant sections. Ranking orders technical
compliance, identity, delivery and evidence; price only breaks ties when currency
and normalized quantity units are comparable.

Delivery is `confirmed`, `estimated` or `unknown`. A destination-specific guarantee
and a compatible calendar-day interval are required to confirm the requested
deadline. Dispatch time, generic country shipping and business-day estimates do
not become a seven-calendar-day delivery promise. Absolute-date and other complex
requirements are preserved as additional constraints requiring confirmation.

Blocked product pages can appear only as explicitly labeled **search-listing
potential matches**. Their snippets are not product-page verification. Their
source query and observation date are shown. Non-product pages are filtered before
fetching; failures and source limits are visible, not hidden.

## State and files

`queued -> running -> complete | stopped`. Progress, requirements, source cache,
credit reservations and results are durable. Resume continues using successful
cached requests, skips uncertain requests, and never retries a charge invisibly.
This is not an autonomous retry daemon and does not claim live delivery guarantees.

- `kanaku_pulla/research_bridge.py`: inject existing credentials and safe shared reader.
- `research_core/diligence_core/host_ui.py`: mount routes and add the search panel.
- `supplier_ui.py`: forms, progress, results, citations and existing-shell rendering.
- `supplier_finder.py`: discovery orchestration and saved workflow.
- `supplier_sources.py`: account checks, API calls, credit budget and durable caches.
- `supplier_rules.py`: requirement extraction, quoted facts, matching and ranking.
- `research_core/tests/test_supplier_finder.py`: mocked regression coverage.

No AP/payment source files or existing tests were changed. The pre-existing dirty
root README is preserved. This document describes only the new research feature.

## Verification

Before implementation: **90 existing tests passed**. After implementation:
**132 tests passed**, including all 90 originals and 42 new focused cases. Run the combined suite with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

New tests use `httpx.MockTransport` or local fixtures; they never call live API or
model providers. Coverage includes extraction, lost model constraints, purity,
grade, pack/unit matching, supplier aliases, ranking, missing evidence, delivery,
stock, caching/restarts, uncertain charges, credit limits, source URL handling and
the mounted form-to-result flow. Live smoke checks are separate, use actual API
responses and record their credits in the local feature cache; they are not
automated tests or fabricated demo data.

Live validation on 2026-11-06 used **31 Crustdata credits**, all measured from
`X-Credits-Used`: 30 recorded in the feature database and 1 preliminary search
probe in the ignored checks directory. This includes exploratory query checks,
not just the final example. The final example reused cached searches and shows
two potential suppliers and one non-compliant supplier; **none has verified
evidence for every constraint**, including delivery within seven days. HiMedia
and Sigma product pages blocked automated reading, so their listings are clearly
labeled search-only evidence. Go Green Scientific's product page was readable;
its product specification/pack does not satisfy the full request.

The feature preview is available at `http://127.0.0.1:8002/research`. Its dashboard
and bank databases are isolated copies, so the already-running app on port 8000
and its manual tests remain uninterrupted. The preview uses the existing research
data directory for dated supplier caches and the unchanged research workflow.
HTTP checks confirmed the research form, results, overview and ledger pages
return 200. No browser screenshot/visual automation was available for this check.
