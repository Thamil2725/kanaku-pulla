# Kanaku Pulla

**An accounts-payable and research-procurement agent with sourced decisions, recoverable workflows and sandbox actions.**

Built as a team at ContextCon 04, the on-the-spot overnight Agentic Services Hackathon at IIT Kanpur (5–6 November 2026, Crustdata with Y Combinator, hosted by Techkriti), under the **Services, Replaced** theme. Kanaku Pulla handles routine payables work and academic materials-request preparation, with human review for unresolved exceptions.

**Status: 6 November 2026.** Both workflows are implemented in one FastAPI app. The combined suite passes **132 tests** (re-run 8 December 2026 with models disabled). A live OpenRouter research extraction completed a local team draft with source-quote validation. Payments and messages remain sandboxed; this is not a production banking or email system.

Repository: [Thamil2725/kanaku-pulla](https://github.com/Thamil2725/kanaku-pulla)

## What is built

| Area | Current behavior | Outcome |
| --- | --- | --- |
| Accounts payable | Read invoices, resolve vendors, check source evidence and trusted purchasing records, apply payment rules | Sandbox payment, duplicate result, evidence hold or rejection |
| Research procurement | Read materials lists, check suppliers separately from authors, inspect affiliation and location evidence | Team-only materials/code request draft with unresolved checks stated |
| Buying history | Read completed purchases from the AP ledger | Latest ten paid purchases with vendor, PO, invoice, amount, date and case links |
| Audit and recovery | Save workflow progress, evidence, actions and events | Inspectable cases and recovery without repeating a committed sandbox effect |
| Shared model access | Reuse configured Gemini, OpenRouter or Claude readers | No separate Anthropic key required for research |
| Theme | Crustdata-inspired typography and violet/neutral light and dark palettes | Updated appearance with existing layouts preserved |

## Accounts-payable workflow

The invoice desk accepts pasted vendor email/invoice text and `.txt` or `.eml` uploads. It is not connected to a live mailbox.

1. **Extract claims.** A configured model reads the document into structured fields. A strict rule-based reader provides fallback extraction and an independent check of the payable amount. Conflicting totals or missing fields do not authorize payment.
2. **Resolve the vendor.** Compare names and domains with the approved vendor register and Crustdata company records. Recognized aliases map to the same vendor; ambiguous matches remain unresolved.
3. **Inspect sender-profile evidence.** Check what public profiles list about the named person's role and affiliation. A match does not authenticate the sender or prove employment today.
4. **Gather vendor context.** The Vendor tab shows available company, headcount, funding, finance-contact and web/news observations. This context does not authorize payment or establish fraud.
5. **Check the obligation.** Match an approved purchase order and team-recorded delivery receipt. Check INR currency, exact account and IFSC, PO capacity, receipt allocation and the payment limit.
6. **Apply fixed rules.** Code decides whether to pay, hold, reject or identify a duplicate. The model cannot waive a rule.
7. **Reserve, pay and settle.** Recheck and reserve the obligation under a database transaction, call the idempotent sandbox bank, then record the result.
8. **Record the handoff.** Complete the audit and local team outbox entry. A hold asks for specific evidence. Supplying evidence or choosing **Re-check now** runs the policy again; there is no “approve anyway” path.

### Payment controls

- Canonical vendor matching and duplicate invoice checks across recognized name variants.
- Lookalike-domain checks and handling for changed bank details.
- Amount, currency, bank account and IFSC consistency checks.
- Exact integer paise parsed using `Decimal`.
- Atomic purchase-order capacity and delivery-receipt reservations.
- One receipt cannot back two payments.
- A reused payment key with changed immutable details is refused.
- New payments pause while the AP ledger and sandbox bank disagree.
- PO spending accounts for bank payouts: lowering a ledger amount does not free purchasing capacity.
- Renamed reminders can be held as suspected resends even when invoice numbers differ.
- Database upgrades preserve history and record detected migration conflicts.

**Payment authority comes from internal records.** Pasted sender details, profiles, company size and model prose cannot provide it.

## Research procurement

**Lab procurement** at `/research` accepts materials lists and bills of materials through pasted text, `.txt`, `.md`, or text-based PDFs.

The agent extracts the paper reference, suppliers, materials and supplied author details; resolves supplier and institution candidates separately; inspects affiliation and geographic evidence; then creates a **local team-only request draft**. The **Review, Evidence, Location, Team draft and Activity** tabs expose the result and supporting records.

### Reading documents

- Research reuses the invoice model router, including `OPENROUTER_API_KEY` or the existing ignored `open-router-key.txt`.
- The academic extraction schema excludes payment fields. No additional Anthropic key is required.
- Extracted string values must have verbatim supporting quotes. Failed quote validation gets one repair attempt; unsupported output is held.
- Missing supplier/institution websites remain unverified rather than being invented.
- **Retry document reading** reopens a failed read on the same case, including the old Anthropic-only error. Reuploading the same failed text also retries it.
- Retry is allowed only before extraction completed and before actions exist. It cannot reopen payment holds or completed drafts/payments.
- A [no-key text template](http://127.0.0.1:8000/research/template) and labelled examples work without model calls.
- Text-PDF support is bounded to 8 MiB, 30 pages and supported text-size limits. Encrypted, malformed and image-only PDFs need a readable alternative. OCR is not implemented.

### Geodesic evidence

Coordinates are validated, and distances use GeographicLib's **WGS84 ellipsoidal geodesic**, in meters. The audit retains result/reference coordinates, precision, sources, dates, tolerance and comparison results.

Only sufficiently precise, non-partial results can support a location discrepancy. Missing references, approximate locations and failed geocoding stay unverified.

**A discrepancy is not proof of fraud.** Residential addresses and PO boxes do not establish shell companies. An author's changed affiliation is a contact lead, not evidence against a reagent supplier.

### Integration boundary

The engine is included in `research_core/`, connected through `kanaku_pulla/research_bridge.py`. It shares the site's shell, model router and Crustdata credential loader; its workflow and databases remain separate from AP.

The embedded research engine receives **no corporate payment authorizations**. It cannot pay suppliers or consume AP purchase orders. Its standalone corporate-payment demonstration requires explicit grants and is separate from the site's AP payment pipeline.

A pure corporate handoff adapter exists, but automatic import of Core evidence into AP invoice cases is not implemented. See [integration details](research_core/INTEGRATION.md).

## Dashboard and interface

| Route | Purpose |
| --- | --- |
| `/` | Overview, totals, reconciliation, recent invoices, exceptions and Buying history |
| `/new` | Paste/upload invoice text or run a sample |
| `/cases` | Browse and filter invoices |
| `/exceptions` | Held invoices and the evidence each needs |
| `/ledger` | AP ledger beside sandbox-bank payouts |
| `/rules` | Payment-policy checklist |
| `/demo` | Resume interrupted work and access demo controls |
| `/research` | Academic procurement intake and case history |
| `/docs` | FastAPI endpoint documentation |

Invoice cases have **Decision, Vendor, Evidence, Activity and Email** views, plus a live progress page while processing.

**Buying history** uses settled AP ledger rows, not submitted claims. Reservations, held/rejected invoices, duplicate submissions and research drafts are excluded from completed purchases.

### Theme

The theme uses violet accents, neutral surfaces, **Stack Sans Headline** headings, **Inter** body text and **JetBrains Mono** for code and ledger figures. Light/dark switching, distinct status colors, keyboard focus indicators and responsive layouts are retained. See [theme notes](docs/theme.md).

The app runs locally; there is no hosted public deployment.

## Architecture and recovery

```mermaid
flowchart TD
    I[Invoice text or email] --> AP[AP pipeline]
    R[Materials list or text PDF] --> RC[Research pipeline]
    AP <--> L[Shared Gemini / OpenRouter / Claude reader]
    RC <--> L
    AP <--> C[Crustdata evidence]
    RC <--> C
    AP --> P[Trusted vendor, PO and receipt policy]
    P --> A[(AP state and reservations)]
    A --> B[(Idempotent sandbox bank)]
    AP --> T[Local team outbox and audit]
    RC --> G[Location evidence and review findings]
    G --> D[(Research state and action reservation)]
    D --> S[(Idempotent team-draft sink)]
```

AP checkpoints:

```text
extract -> resolve -> verify_sender -> profile -> decide -> explain -> act -> notify -> done
```

Research/Core checkpoints:

```text
extract -> identify -> geocode -> decide -> act -> done
```

| Storage | Contents |
| --- | --- |
| `kanaku.db` | AP cases, evidence, events, ledger, receipts, allocations, outbox and API cache |
| `sandbox_bank.db` | Independent sandbox-bank payout records |
| `research_data/core.db` | Research cases, entities/aliases, evidence state, cache, actions and events |
| `research_data/sandbox_effects.db` | Independent research action receiver |

Actions are reserved before execution. Each receiver enforces a stable idempotency key and compares immutable payload details. If the receiver commits and the workflow crashes before acknowledgement, recovery retries the same key and receives the existing result.

AP also reserves PO capacity and the receipt under a write transaction. Core has a unique obligation reservation for its standalone corporate demo.

Actual subprocess tests cover a crash **after a payout or draft commits**. This guarantee depends on the implemented sandbox receivers, stable identities and preserved databases. It is not a guarantee about an arbitrary real bank or SMTP service.

## Evidence and verification principles

- Records preserve sources and retrieval dates, plus source observation dates when available. Unknown dates are not invented.
- Input claims, source observations, policy reasoning and unavailable checks are distinguished.
- AP “verified facts” come from evidence records; optional model summaries are labelled separately. An existing citation alone does not verify a model-written claim.
- Profiles describe what their sources list, not authenticated sender identity, current employment or billing authority.
- Recognized aliases resolve through canonical IDs and/or the vendor register. Ambiguous identities remain unresolved.
- API adapters use caching, timeouts and bounded retries. Research coordinates per-endpoint request pacing.
- Missing search results do not mean a person or company is fake.
- Outbound actions are restricted to configured team recipients and remain in local sandbox outboxes.

## Install and run

Use **Python 3.11+**. Local verification used Python **3.14.3**. Run these PowerShell commands from a fresh checkout:

```powershell
git clone https://github.com/Thamil2725/kanaku-pulla.git
Set-Location kanaku-pulla
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn kanaku_pulla.web:app --host 127.0.0.1 --port 8000
```

For an existing checkout, use its environment and preserve its `.env`. Main requirements install the included research module; no sibling checkout is needed. On macOS/Linux, replace `.venv\Scripts\python.exe` with `.venv/bin/python`.

### Configuration

| Setting | Purpose |
| --- | --- |
| `CRUSTDATA_API_KEY` | Live company/person/vendor-context queries; the existing local Crustdata credential loader is also supported |
| `OPENROUTER_API_KEY` | Reader shared by invoices and research |
| `GEMINI_API_KEY` or `GOOGLE_API_KEY` | Optional Gemini reader |
| `ANTHROPIC_API_KEY` | Optional Claude reader; not mandatory |
| `KANAKU_LLM` | Provider order, e.g. `openrouter,gemini`; `none` disables models |
| `KANAKU_OPENROUTER_MODEL`, `KANAKU_GEMINI_MODEL`, `KANAKU_MODEL` | Model choices; configured defaults are in `.env.example` |
| `KANAKU_TEAM_EMAILS` | Allowed local team recipients |
| `KANAKU_AUTO_PAY_LIMIT_INR` | Payment ceiling in addition to other rules |
| `KANAKU_CACHE_MAX_AGE_HOURS` | AP source-cache freshness limit |
| `KANAKU_RESEARCH_MODE` | `demo` by default; `live` enables research source calls |
| `GOOGLE_MAPS_API_KEY` | Optional live research geocoding |
| `KANAKU_RESEARCH_REGISTRY` | Operator-owned trusted coordinate register |
| `KANAKU_DB`, `KANAKU_BANK_DB`, `KANAKU_RESEARCH_DATA` | Separate storage paths for isolated runs |

OpenRouter also accepts a one-line key in the ignored `open-router-key.txt`. **Never commit keys, `.env`, or runtime databases.**

Configured providers are tried by default in the order Gemini, OpenRouter, Claude. AP falls back to its rule-based reader if no model succeeds. Research labelled inputs work without a model; unstructured inputs need a working reader and otherwise produce an explicit hold.

Research `demo` mode supplies fictional verification records. It does not disable a configured external reader for unstructured text. Use labelled samples or `KANAKU_NO_LLM=1` for no-model operation. Live research mode never loads the synthetic trusted-coordinate register.

Without live Crustdata access or usable cached evidence, checks remain unavailable and invoices can be held. Missing credentials are never counted as successful verification.

## Demo and manual testing

Use the samples on **New invoice**, beginning with sample 01. Results depend on available evidence and the existing ledger; a repeated settled invoice is a duplicate.

| Sample | Expected behavior with the demo's required evidence |
| --- | --- |
| Genuine invoice with approved PO and receipt | One sandbox payment |
| Lookalike-domain/bank-change request | Rejection for blocking inconsistencies |
| Same invoice under a recognized vendor alias | Duplicate; no second payment |
| Valid invoice missing delivery confirmation | Hold; a valid team receipt allows the full policy to run again |
| Changed amount on an already paid invoice | Rejection; no replacement payout |
| Invoice renamed as a reminder | Hold as a suspected resend; requires evidence of a separate obligation |

[manual_tests/](manual_tests/) contains 15 additional emails and expected results.

CLI examples (`CASE_ID` means an actual case identifier):

```powershell
.\.venv\Scripts\python.exe -m kanaku_pulla run fixtures/01_razorpay_invoice.txt
.\.venv\Scripts\python.exe -m kanaku_pulla show CASE_ID
.\.venv\Scripts\python.exe -m kanaku_pulla provide CASE_ID --receipt "Delivery confirmed" --by ops-lead@kanaku.local
.\.venv\Scripts\python.exe -m kanaku_pulla recheck CASE_ID
.\.venv\Scripts\python.exe -m kanaku_pulla resume
.\.venv\Scripts\python.exe -m kanaku_pulla ledger
```

The CLI `reset` and web reset control erase demo history; neither is needed to start or upgrade the app.

For research, try **Author changed institution** or **Supplier address differs**, inspect all five tabs and the local team draft, then resubmit the same sample to observe deduplication. Previously held reads can use **Retry document reading** after the shared reader is configured. No research draft pays a vendor or emails an external author.

## Verification completed

| Check | Result and scope |
| --- | --- |
| Combined regression suite | **132 passed:** 50 host/AP integration tests and 82 Core tests (8 December 2026, models disabled) |
| AP process death after bank commit | Restart completed the case without another payout |
| Core death after payment or draft commit | Restart reused the committed effect |
| Concurrent/overlapping reservations | Receipt, PO and obligation controls exercised with isolated data |
| Changed amounts, account, IFSC or currency | No unauthorized replacement payout |
| Research reader | Shared credentials, academic schema, safe read retry and source-quote rejection tested |
| Live OpenRouter research check | Fictional prose became one local draft with quote validation |
| Buying history | Ledger amounts used; duplicates and reservations excluded |
| Running-site HTTP checks | Existing pages/research tabs loaded; research replay preserved the AP ledger |
| Theme update | Four existing page-rendering checks passed; non-theme logic and layout declarations matched the previous version |
| Theme contrast | Checked text pairs: at least 5.52:1 light and 7.94:1 dark; input borders above 3:1 |

Automated tests use isolated databases and synthetic or recorded/mocked responses. These are not production load-test results. Live research Crustdata/Google requests were not exercised in the latest integration verification. Theme checks were not a full visual-browser accessibility audit.

Run all tests:

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest
```

Optional live-reader check with fictional input and separate local storage:

```powershell
.\.venv\Scripts\python.exe scripts/verify_research_reader.py
```

This command calls the configured model provider. [Core demo instructions](research_core/DEMO.md) explain the standalone crash/recovery demonstration; the regression suite already includes real subprocess crash tests.

## Repository map

```text
kanaku_pulla/                 AP pipeline, policy, model router, UI and research bridge
research_core/diligence_core/ Reusable Core engine, providers and sandbox actions
research_core/tests/          Core regression tests
tests/                       AP, shared-reader and Buying history tests
data/                        Vendor and purchase-order demo registers
fixtures/                    AP demo emails
manual_tests/                Manual test inputs and expected results
scripts/                     Opt-in live-reader verification
docs/                        Architecture and theme notes
research_data/               Ignored local state, checks and preview data
```

Related documents:

- [Team progress](KANAKU_PULLA_EXPLAINED.md)
- [Claude handoff and historical review](CLAUDE_HANDOFF.md)
- [AP architecture diagrams](docs/ARCHITECTURE.md) — earlier diagrams label the model as Claude; current routing supports the configured providers above.
- [Research engine README](research_core/README.md)
- [Research integration contract](research_core/INTEGRATION.md)
- [Research progress](research_core/CORE_EXPLAINED.md)
- [Theme reference and checks](docs/theme.md)

## Deliberate choices and remaining work

Payment policy is fixed code, not a model decision. Company-size fraud scores, shell-company labels from geocodes and inferred hidden admission criteria were excluded because the available evidence does not establish those conclusions.

The implemented product covers **AP and academic procurement**. The earlier admissions-consulting vision is not implemented: no applicant ranking, admission-bar prediction, grant allocation, lab-culture scoring or LOR authentication.

Remaining limits and possible follow-ups:

- Real inbox ingestion, authenticated sender/team identities, real payout rails and external email delivery.
- Verified bank-change confirmation and new-vendor onboarding.
- Partial allocation of a single delivery receipt across several invoices; AP currently reserves each receipt for one payment.
- Broader simultaneous-process and sustained-load testing.
- OCR and stronger isolation for hostile document parsing.
- Live research-provider validation beyond mocked contracts and broader model/provider evaluation.
- Automatic research-to-AP evidence import while retaining one payment authority.
- Watchers and ongoing vendor/contact monitoring.

Some AP fixtures refer to public companies and profiles for lookup demonstrations. Their emails, bank details, purchasing records and attack scenarios are synthetic; impersonated people are not accused of misconduct. Research sample organizations, people and coordinates are explicitly fictional.

This is a local sandbox without production authentication or deployment hardening. Its supported claims are the implemented controls, sourced audit records and checks described above.
