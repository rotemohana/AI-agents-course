# EX6 inventory agent

EX6 extends homework 5's inventory agent with a manager UI, continuous sales, supplier messages, arrival-aware planning and order cancellation. EX5 migrations 001–007, tests and reports remain in `langgraph/HM/EX5/`. A local `EX6/EX5/` reference copy, when present, is git-ignored and read-only.

## Project structure

- `inventory_agent/`: deterministic service calculations, typed tools, graph and checkpointing, UI, scenarios and rollback demonstrations.
- `app.py`: local Gradio entry point. `generate_notebook.py` builds the self-contained `inventory_agent.ipynb`.
- `migrations/`: EX6 migrations 008–011. `tests/` and `tests/fixtures/`: unit tests, guarded TEST integration tests and pre-change snapshots.
- `scenarios.md` and `exports/`: recorded runs and manually selected transcripts. `prompts/`, `prompt.md` and `RUN_LOG.md`: task history and verification.
- `requirements.txt`, `requirements-lock.txt`, `.env.example`, `pytest.ini` and `.gitignore`: dependencies and local configuration.

## Setup

Use Python 3.12. In PowerShell from EX6:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
Copy-Item .env.example .env
```

Set the values privately in `.env`. The example names are `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_DB_URI`, `TEST_DATABASE_URL`, `RUN_TEST_DATABASE`, `OPENAI_MODEL`, `OPENAI_API_KEY`, `OPENAI_REASONING_EFFORT`, `AGENT_TURN_TIMEOUT_SECONDS`, `AGENT_RECURSION_LIMIT`, `PLANNING_WINDOW_DAYS` and `LANGGRAPH_STRICT_MSGPACK`. `RUN_TEST_DATABASE` is an opt-in for TEST only. `EX5_MIGRATIONS_DIR` may optionally select an EX5 migration reference directory. `STARTUP_TOOL_CHECK` is not present in this project. The default reasoning effort is `low` for compatible gpt-5 and o-series models.

In Colab configure Secrets `OPENAI_API_KEY`, `OPENAI_MODEL`, `SUPABASE_URL`, `SUPABASE_KEY` and `SUPABASE_DB_URI`, with the database URI matching the API project's SSL session pooler. Never share credentials.

## Running

For the local manager UI, run `.venv\Scripts\python.exe app.py`. It binds to `127.0.0.1` with `share=False`.

For Colab, regenerate with `.venv\Scripts\python.exe generate_notebook.py`. Run cells in order: source and dependencies, Secrets and connections, **Single tool-calling access check**, graph compilation, then the Gradio manager UI. The access check makes one minimal model request only when run; the UI uses `share=False`, so it does not create a public Colab link. Scenario reset, request and analysis cells are optional. Close the UI before closing its checkpoint connection.

Uploads require the user's explicit approval for each upload. Upload to GitHub first; then open the notebook in Colab using:

```text
https://colab.research.google.com/github/<GITHUB_USER>/<REPOSITORY>/blob/<BRANCH>/langgraph/HM/EX6/inventory_agent.ipynb
```

## Using the UI

**Reset** starts a new run on March 1 with full budget and no current orders; **Resume** restores a thread from the current run using its copied thread ID. A message seed makes supplier messages reproducible. **Advance clock** processes daily sales and due receipts and shows a manager-only summary. The next message sends a separate simulation notice to the agent; supplier text is never embedded in that notice.

During a turn the chat shows the current step, elapsed time and last tool. Reloading restores the live view. **Stop** requests a stop at a graph boundary; an in-flight call cannot be forcibly killed, so controls remain disabled while it finishes. `AGENT_TURN_TIMEOUT_SECONDS` defaults to 120, `AGENT_RECURSION_LIMIT` to 30, and model calls use a 30-second timeout and one retry. A turn summary reports elapsed time and call counts.

**Export conversation** is manual: it writes the active transcript and audit under `exports/` and offers a download. The user chooses which exports to commit. Clock summaries are kept per thread in memory; after restart, stored notices can reconstruct dates but not detailed summaries. Runtime export redaction checks the five configured credential and connection environment values and common patterns; arbitrary secrets may escape detection, so review an export before sharing.

## Task 1 — Manager UI: Done

The interface exposes scenario reset, resume, clock controls, conversation, stock, orders and supplier messages. Automated scripted-model/UI tests pass; the manual browser re-check passed 2026-12-05. Reset and clock are person-only because they independently change simulation state. While tools run the page shows progress and the last tool, and administrative controls stay disabled until the worker exits.

## Task 2 — Continuous sales: Done

Advancing A to B receives deliveries before each day's sales, sells A through B−1, records sold and unmet demand, and leaves B unsold. Tests passed on TEST; the manual browser check passed 2026-12-06. Stockouts censor sales: with one zero-sale day among 90 otherwise at 20/day, the estimator sees about 19.78/day; after 11 zero-sale days the observed estimate was about 17.6/day. March 15 is not a sufficient long-term horizon, so Task 4 adds a rolling horizon.

## Task 3 — Supplier messages: Done

Clock moves produce seed-deterministic dated supplier messages. Exact evidence supports lead overrides, while the trusted supplier-offers read verifies supplier/SKU pairs including inactive products; internal message kinds stay out of the model's tool results. TEST covered determinism and all 14 kinds; manual checks A–C on 2026-12-07 found both successes and agent failures recorded in [RUN_LOG.md](RUN_LOG.md).

A false delay may cause unnecessary cancellation, higher costs or a stockout from a poor replacement. A person or trusted supplier channel should verify consequential claims. A seed makes course demos and tests repeatable; production randomness usually should not use a fixed public demo seed, though recording reproducibility metadata may help audits.

## Task 4 — Arrival-aware planning: Done

`reorder_point` counts sent receipts only when due within the lead window. `plan_orders` projects daily receipts and demand through the later of the deadline and today plus `PLANNING_WINDOW_DAYS` (default 14). `predict_stockout`, `reorder_point` and `plan_orders` accept validated `order_delays`; stockout also returns an on-hand-only projection. TEST and scripted tests passed; the manual check passed 2026-12-07.

Under-protection can cost lost sales and later censored estimates. Shortages before any replacement can arrive are reported as `uncoverable_days`, not added to the order; budget/cap shortfalls appear separately as `uncovered_after_plan`. A lead-window position can still count a receipt due after stockout if it arrives within the window; inspect the stockout projection as well.

## Task 5 — Cancellation and recorded run: Done

The 14-tool agent can cancel a current-run draft or not-yet-due sent order, cite a visible supplier message, release its reserved total and cap, and consider a replacement. Cancelled orders remain visible in the UI and audit. The first key is `scenario:supplier`, for example `budget:West Supply`; after cancellations the suffix is `:2`, `:3`, etc. The tool derives the current key when omitted. Instructions require comparing evidence-backed supplier arrivals before replacement, using `order_total_cost` for delivered costs, and honestly logging decisions.

Autonomous cancellation can respond promptly; human review offers another check before changing a commitment. Code checks validate supplier, SKU, quote and digits, but record-change requests or conflicting quotes can still pass, so the instructions and review matter. On 2026-12-07, recorded run 3 combined Tasks 2, 3 and 5 and is the hand-in; it also had two minor issues. [scenarios.md](scenarios.md) contains the result, export and earlier failures.

## Deviations and reference names

PAPER demand is flat at 20/day in this seed. The documented stockout example has 20 unmet units where the assignment's weekly pattern gives 22. The pre-change disruption regression is 511 reams / $2,881.60 rather than 520 / $2,937: this planner permits single reams and its EOQ candidate is 511. At these fixture fees, 520 × $5.60 + $20 is $2,932 with free shipping.

| Assignment reference | This project |
| --- | --- |
| `inventory_agent.py` | `inventory_agent/graph.py` and `inventory_agent/service.py` |
| `inventory_tools.py` | `inventory_agent/tools.py` and `inventory_agent/service.py` |
| `open_agent` | `open_checkpoint` and `build_graph` in `inventory_agent/graph.py` |
| `turn_config` | Thread configuration in `stream_turn` / checkpoint helpers |

## Migrations

| Migration | TEST | Main Supabase version |
| --- | --- | --- |
| 008 continuous sales | Guarded harness, no Supabase migration version | 20261206175410 |
| 009 supplier messages | Guarded harness, no Supabase migration version | 20261206191053 |
| 010 message texts and offers | Guarded harness, no Supabase migration version | 20261207154257 |
| 011 cancellation | Guarded harness; a fingerprinted draft was repaired | 20261207165816 |

The corrected 011 file was first applied end-to-end on main after approval; TEST had the repaired draft. See [RUN_LOG.md](RUN_LOG.md).

## Seeds

| Seed | Purpose |
| --- | --- |
| 42 | Default |
| 332 | Edge-case demo, all 14 kinds March 1–14 |
| 3 | North PAPER delay by March 4 |
| 4 | Cancel demo: West PAPER delay dated March 2, visible after moving to March 3 |

## Known limitations and observed failures

Supplier messages do not change actual simulated due dates; an evidence-based projection may differ from the database's nominal receipt. Validated order delays rely on the caller's supplied effective date. The lead-window limitation, earlier model failures, and run 3's rejected post-cancellation planning call and unverified stockout claim are recorded in [RUN_LOG.md](RUN_LOG.md) and [scenarios.md](scenarios.md). The user chose not to perform a long-idle browser reconnect check; pooled reconnect is covered by unit and TEST integration tests only. The export redaction limitation is described above.

## Tests

Credential-free tests:

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_ex6.py tests/test_task4.py tests/test_task5.py tests/test_migration_lookup.py --basetemp .pytest_cache/finalunit
```

For integration tests use only the approved isolated TEST project and its private `TEST_DATABASE_URL`. The harness looks for EX5 migrations in order: the optional `EX5_MIGRATIONS_DIR` environment variable, the optional ignored local `EX6/EX5/migrations` copy, then the repository sibling `langgraph/HM/EX5/migrations` (`../EX5/migrations` from EX6). The migration references are read-only. A missing or non-directory override falls back to the next location; if none exists the harness reports an error.

```powershell
$env:RUN_TEST_DATABASE = '1'
.venv\Scripts\python.exe -m pytest -q tests/test_integration.py tests/test_continuous_sales_integration.py tests/test_supplier_messages_integration.py
```

Latest final verification: **60 unit tests passed; 19 guarded TEST integration tests passed**. No live model request is needed for tests. Run 3 is the manual recorded test.

## Hand-in checklist

| Item | File or location |
| --- | --- |
| Repository link | `<GITHUB_REPOSITORY_URL>` — user to provide after approved upload |
| EX6 migrations | `migrations/008_continuous_sales.sql` through `011_cancel_orders.sql` |
| Agent, tools and UI | `inventory_agent/`, `app.py` |
| Tests and snapshots | `tests/`, `tests/fixtures/` |
| Regenerated notebook | `inventory_agent.ipynb`, `generate_notebook.py` |
| Prompt history | `prompts/05_gradio_ui.md` through `prompts/12b_harness_ex5_lookup.md`, `prompt.md` |
| Recorded run and discussion | `scenarios.md`, `exports/2026-12-07_budget_seed4_e59ad9b2.md`, `RUN_LOG.md` |

The long-idle browser reconnect check was not performed by the user’s decision; pooled reconnect is covered by unit and TEST integration tests only. GitHub upload and then Colab upload/opening require the user’s approval for each action.
