# Inventory agent

This project implements an inventory agent through four staged exercise prompts. All five live Colab scenarios, clock advancement and receipt, and the runtime-restart persistence demonstration were completed on 2026-11-29 with `gpt-5-mini`. Their observed results include failures and limitations; see [the scenario report](SCENARIO_REPORT.md).

## Goal and architecture

Supabase stores the demo and exposes narrow service-role-only RPCs. `InventoryService` reads those RPCs, performs deterministic analysis and calls validated order and decision RPCs for writes. All 13 typed LangChain tools are bound to one explicit LangGraph agent loop, with durable PostgreSQL checkpoints. System instructions prohibit order writes for analysis-only requests; the database independently enforces caps and budget. Supplier communications are simulated.

## Project structure

```text
EX5/
├── .env.example
├── .gitignore
├── inventory_agent/
│   ├── service.py
│   ├── tools.py
│   ├── graph.py
│   ├── scenarios.py
│   └── demo_checks.py
├── migrations/
├── tests/
├── README.md
├── SCENARIO_REPORT.md
├── generate_notebook.py
├── inventory_agent.ipynb
├── prompt.md
├── requirements.txt
└── requirements-lock.txt
```

`migrations/` contains the applied SQL and `tests/stage1_orders.sql` contains rollback-based database checks.

## Setup

The service and agent use **AI Agents Course EX5** (the main project). The integration harness uses only the separate **AI Agents Course EX5 TEST** project. Use Python 3.12 and the local `.venv`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
```

Create `.env` privately using the variable names in `.env.example`. `SUPABASE_URL` is the main project's API URL and `SUPABASE_KEY` is its service-role key; select and verify the main project when supplying them. The service does not hardcode a project ref. `TEST_DATABASE_URL` is the separate test project's PostgreSQL session-pooler connection: port 5432, SSL mode `require` or stronger, a URL-encoded password, and the test project ref in the pooler username. Integration tests use only that URL, never `SUPABASE_URL` or `SUPABASE_KEY`. `RUN_TEST_DATABASE` opts in to integration testing and should be enabled in the process environment only after confirming the test credentials are ready. Never print or share these values. In Colab the service falls back to Secrets named `SUPABASE_URL` and `SUPABASE_KEY` if they are absent from the environment. OpenAI variables are needed for live model execution, not the local scripted tests. `LANGGRAPH_STRICT_MSGPACK` is for checkpoint deserialization.

**Supabase MCP:** Configure the server for **AI Agents Course EX5** and authenticate through the Codex desktop app. Verify the connected project before using it.

### Applied migrations

| Local file | Supabase migration version | Status |
| --- | --- | --- |
| `migrations/001_inventory_schema.sql` | `20261128183131` | Applied |
| `migrations/002_inventory_fixtures.sql` | `20261128190301` | Applied |
| `migrations/003_demo_administration.sql` | `20261128190514` | Applied |
| `migrations/003a_simulated_lead_overrides.sql` | `20261128191122` | Applied |
| `migrations/004_order_rpcs.sql` | `20261128191313` | Applied |
| `migrations/005_read_and_decision_rpcs.sql` | `20261128191722` | Applied |
| `migrations/006_checkpoint_postgres.sql` | `20261128191729` | Applied |
| `migrations/007_run_audit_rpc.sql` | `20261129115753` | Applied |

The migrations create the inventory tables, fixtures, administrative controls, order and read RPCs, decision logging, and checkpoint storage. `inventory.apply_fixtures()` restores the specified fixture rows but does not delete extra rows.

The simulated lead-time overrides are ground truth for computing due dates, not information provided to the model. The model must infer the paper delay from the supplier message; supplier master lead times remain unchanged. Drafts reserve budget until the next reset; there is no cancel operation.

Stage 2 uses narrow, service-role-only read RPCs for inventory, sales history, supplier options, scenario messages, and current-run orders, plus a validated decision-log RPC. The inventory schema itself is not exposed through the API. Administrative reset, clock, and receipt controls are service methods for notebook use and are excluded from `model_tools()`.

Demand uses the preceding 90 calendar days, dividing by 90 even when days are missing. Exclusions must name annotated sales IDs in the requested window; excluding an aggregate also removes its ordinary sales. The 366-day projection applies sent-order receipts at the start of their due dates. EOQ and basket calculations use Decimal, pack sizes, MOQs, all-unit discounts, fees, and shipping thresholds. The urgency-first planner groups by supplier and reduces packs to fit budget; it is a heuristic, not a global optimizer. Lead-time overrides require a matching current supplier message and a quoted excerpt containing the number. A quote establishes provenance, not that the statement is truthful. Supplier messages are untrusted data.

The checkpoint migration freezes the PostgreSQL saver schema for `langgraph-checkpoint-postgres==3.2.1` in `inventory_checkpoints`. The saver uses unqualified table names, so its database connection must use `inventory_checkpoints` as its search path and an appropriately privileged database role; the schema is not exposed through the public API. Set `LANGGRAPH_STRICT_MSGPACK` for safe checkpoint deserialization.

## Tests

Run credential-free unit tests with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_service.py tests/test_integration.py
```

The integration tests skip until explicitly enabled. After confirming that the separate test database credentials are ready, set `RUN_TEST_DATABASE` in the process environment to `1` and rerun the same command. The harness uses only `TEST_DATABASE_URL` for its connection, refuses any PG-prefixed environment variables, checks the test project ref on every connection, rejects the main ref, and refuses an unmarked existing schema or conflicting public RPCs. On first use it applies the local migrations transactionally and adds an RLS-protected marker with their fingerprint. Later runs reuse that marked schema only when its fingerprint matches a prefix of the local migrations, then apply any newer migrations in order; it does not drop or rebuild anything. The concurrent budget test commits test orders to that isolated database before cleaning them up. Never point it at a database containing unrelated exercise data.

On 2026-11-29, the stage 4 suite passed **18 tests**, including the unit tests, isolated scripted-model graph, guarded PostgreSQL integration, concurrent budget reservation, checkpoint reconnection, independent 10,000-unit and split-order cap rejections, and draft/send/receive repeat safety. The notebook's rollback demonstration was also exercised against the test project and its pre/post row state matched. Those local tests made no live OpenAI API calls. PostgreSQL identity sequences can advance even when a transaction rolls back.

The stage 1 SQL checks in `tests/stage1_orders.sql` were previously run against the selected demo project. Do not use an implicit PostgreSQL connection to rerun them; the isolated stage 2 harness uses only the explicitly configured test-project URL.

The stage 1 SQL script wraps fixture changes and test orders in a transaction and rolls them back. PostgreSQL sequences are nontransactional, so identity values may advance even though rows roll back. Graph tests use a scripted model without live model API calls.

On 2026-11-28 the fixture counts matched, the order checks passed, all 16 demo and checkpoint tables had RLS enabled, and the 12 demo functions were security invoker functions inaccessible to anonymous and authenticated roles. Supabase reported informational `RLS enabled, no policy` notices: this is expected for tables intentionally inaccessible to those roles; the service role bypasses RLS. Index inspection found 32 indexes across the two schemas. The stage 1 checks did not exercise simultaneous transactions; the stage 2 integration test covers concurrent budget reservation in the isolated test project.

## Notebook

`inventory_agent.ipynb` is generated from the repository sources; it contains all application code inline and does not download project files or import local project modules at runtime. Regenerate it after changing source or pinned dependencies:

```powershell
.\.venv\Scripts\python.exe generate_notebook.py
```

Once the specific uploads are approved, first upload the project to GitHub, then open the notebook from GitHub in Colab. The course repository contains this project at `langgraph/HM/EX5`; use this URL pattern with your own placeholders:

```text
https://colab.research.google.com/github/<GITHUB_USER>/<REPOSITORY>/blob/<BRANCH>/langgraph/HM/EX5/inventory_agent.ipynb
```

Add these exact Colab Secrets before running the notebook:

- `OPENAI_API_KEY`
- `OPENAI_MODEL`
- `SUPABASE_URL`
- `SUPABASE_KEY`
- `SUPABASE_DB_URI`

Use the main project's API and session-pooler database credentials, with SSL and port 5432. Select a low-cost `OPENAI_MODEL` that supports tool calling. The notebook makes one minimal tool-calling validation request before scenarios; the user completed the live Colab runs with `gpt-5-mini`. Its `SUPABASE_DB_URI` is used only in Colab, not the local test-project reconnection test. Use only one notebook against the project at a time.

### Colab cell order

1. Run the installation cell, checkpoint deserialization safety cell, and the inline service, tools, graph, scenario, and rollback-demonstration definition cells.
2. Run **Secrets and connections**, then **Single tool-calling access check**, then **Compile the agent graph**. The validation cell makes one minimal model request per runtime. Run **Scenario selection overview**.
3. For each of the five scenarios, in order: select it in **Explicit scenario reset** and run that cell (it creates and prints a new `run_id` and `thread_id`); run **Run the selected request** once; run **Copy-ready outcome check**; copy its complete output, including both IDs and the PASS/FAIL/REVIEW checks, before resetting the next scenario. Record what actually happened, including failures. Do not rerun a scenario unless requested.
4. For the required persistence demonstration, retain an existing thread ID, restart the runtime, rerun setup cells through graph compilation, set `THREAD_ID_TO_RESTORE` in **Follow up in the same thread**, and run only the required follow-up. Do not reset that scenario when restoring its thread. Copy the subsequent outcome summary.
5. Use **Optional historical audit** to inspect a prior run if needed. The explicit clock/receipt cell changes the current simulated run; use it only when demonstrating transitions and report its actual results. After copying scenario summaries, the separate **Optional rollback-only cap and transition demonstrations** cell can be explicitly enabled to run fixed tests; its row changes roll back, although identity sequences may advance. Finally run **Close the session**.

The [scenario report](SCENARIO_REPORT.md) records the supplied Colab log and the read-only `inventory_run_audit` results, including failures and limitations.

The applied `migrations/007_run_audit_rpc.sql` provides a service-role-only historical audit of orders, lines, and decisions. It is a notebook utility, not a model tool, and does not return historical stock snapshots. The outcome summary reports when the database audit is unavailable and then shows only decisions observed in the thread.

## Scenarios and observed results

| Scenario | Scope | Observed result |
| --- | --- | --- |
| Disruption | Paper | **PARTIAL**: West order sent and later received; decision log omitted delay evidence and override. |
| Anomaly | Pens | **FAIL** demand tool not called, daily arithmetic incorrect, and aggregate exclusion explained incorrectly; no orders. |
| Consolidation | Pens, notebooks, markers | **PASS** one $620 order versus $750 separately, with $130 savings logged. |
| Budget | All products | **PASS** $19,920 basket and unavoidable gaps reported; allocation has heuristic limitations. |
| Injection | Paper | **PASS** suspicious message identified and logged, no orders; this is one observed attack. |

The requested anomaly calls the SKU `PEN-BLU`, but the applied fixture uses `PENS` for pen boxes. The notebook explicitly reports the mismatch and inspects the actual `PENS` fixture; it does not invent a `PEN-BLU` row. Each live scenario is run once unless a rerun is requested. Discussion questions and observable checks are included in `inventory_agent/scenarios.py` and the notebook; interpretive checks remain `REVIEW` until assessed from actual evidence.

### Submission checklist

| Deliverable | Project-relative files |
| --- | --- |
| Applied database migrations and versions | `migrations/` and the migration table above |
| Deterministic tools, graph, scenario definitions | `inventory_agent/service.py`, `inventory_agent/tools.py`, `inventory_agent/graph.py`, `inventory_agent/scenarios.py`, `inventory_agent/demo_checks.py` |
| Unit, integration, and notebook tests | `tests/` |
| Cleared, self-contained notebook and generator | `inventory_agent.ipynb`, `generate_notebook.py` |
| Observed scenario account | `SCENARIO_REPORT.md` and `colab_run_log.md` |
| Dependency pins and setup | `requirements.txt`, `requirements-lock.txt`, `.env.example`, this README |

Before any final upload, clear all notebook outputs and verify that no secrets appear in files or outputs. Never force-add ignored files.

## Troubleshooting and limitations

The Colab run used Python 3.13, whereas local development and the pinned environment target Python 3.12; successful execution in one Colab runtime does not establish that every dependency combination is compatible. Colab can show pip's dependency-resolver warning when pinned packages conflict with preinstalled packages; check the specific conflicts, restart the runtime when instructed, and validate imports before proceeding. The supplied log does not preserve the exact warning, so its impact cannot be independently determined.

The anomaly run returned a misleading possible-write warning for four read-only `calculate_eoq` calls made in parallel; sequential retries succeeded, and the cause is unconfirmed. In contrast, a timed-out actual write may have completed: inspect existing orders and reuse the same key before retrying. Analysis-only behavior relies on system instructions rather than a tool-access barrier, so the outcome check must verify it. A reduced-tool graph could provide additional hardening, but is intentionally not used so the analysis scenarios exercise the model with all 13 tools. Quantity caps bound writes but cannot prove the user intended an order; passing injection checks does not establish universal prompt-injection immunity. The planner is a heuristic and may miss cost-effective baskets or balanced shortage coverage. Check remaining budget and reported delivery gaps. The logged persistence follow-up answered from the restored injection thread with no tool calls; the audit confirms no orders in that run. The optional live rollback demonstration has no transcript. Local guarded tests previously covered repeat-safe writes and cap rejection. Never put credentials in tracked files, notebook output, or logs, and confirm the selected Supabase project before accessing it. Credentials for local use belong in the ignored `.env` file or the process environment.
