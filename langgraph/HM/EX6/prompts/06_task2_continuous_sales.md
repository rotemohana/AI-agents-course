# Prompt 06 — Task 2: sales continue over time (v4)

## Context
You are in the project folder `EX6`. Task 1 (Gradio UI) is complete: the user re-checked the 05c fixes
in the browser on 2026-12-05 and all checks passed. This prompt covers closing Task 1 in the docs and
implementing Task 2 only. Do not implement Tasks 3–5.

Assignment, Task 2: today, moving the clock only receives deliveries; nothing is sold, so stock
never runs out. Make the simulation keep selling: for every day the clock passes, each product
sells on the same weekly pattern as its sales history, before and after March 15.
Day convention: the clock's date is "today, not yet sold". Moving the clock from day A to day B
sells days A to B−1. Deliveries due on a day arrive before that day's sales (as
`predict_stockout` already counts).

## Hard rules
All rules from Prompt 05 still apply (files only inside `EX6`; `./EX5/` is read-only; no live OpenAI
calls; never read or print `.env` values or credentials; no git commands and no uploads; the model
never gets arbitrary SQL; reset and clock are never model tools).
[UPDATED / v4] Migrations are now allowed, under these conditions:
- Every database change is a new file in `EX6/migrations/`. This task adds exactly one:
  `008_continuous_sales.sql`. Never edit EX5 migrations.
- Apply and test it first only on the separate TEST project, through the integration harness.
- Apply it to the main project ("AI Agents Course EX5") through the Supabase MCP only after you stop,
  show the migration and the test results, and receive the user's explicit approval in chat. Verify
  the connected project before applying. Record the Supabase migration version in the README.

## Part A — Close Task 1 in the docs
- README task table: Task 1 "Done (manual browser re-check passed 2026-12-05)".
- RUN_LOG: under the existing manual-check section, add "Re-check of 05c fixes (2026-12-05): notices
  in separate titled bubbles, live and after reload; copy button works; failed Resume keeps the active
  conversation — passed."

## Part B — Database: migration 008
Read `EX5/migrations/001`, `002`, `003`, `004` and `005` first. Key facts:
- `inventory.sales_history` has `unique (product_id, sale_date)` and no run ID.
- `inventory.apply_fixtures()` upserts the seed history with `on conflict (product_id, sale_date)`.
- Seed rule (002): PAPER is exactly 20/day. PENS is `10 + (isodow − 4)`. Every other product is
  `5 + (isodow − 4)`. The 2026-02-14 pen spike (+900, annotated) is a one-off and is not part of
  the rule.
- `advance_inventory_clock` and `receive_due_inventory_orders` (003, 004) exist. Receipt sets
  `received_on` to the current date. All order and clock operations take the
  `inventory.demo_state` row lock first.

Migration 008 must:
1. **Run-scoped sales.** Add `run_id uuid null`, `demand_quantity integer`, `unmet_quantity integer`
   to `inventory.sales_history`. Backfill seed rows with `demand_quantity = quantity` and
   `unmet_quantity = 0`. Then make both columns not null and add checks: `quantity >= 0`,
   `unmet_quantity >= 0`, `demand_quantity = quantity + unmet_quantity`.
   Seed rows keep `run_id null`. Replace the unique constraint with two partial unique indexes:
   `(product_id, sale_date) where run_id is null`, and `(product_id, sale_date, run_id) where run_id
   is not null`.
2. **Keep reset working.** Redefine `inventory.apply_fixtures()` (`create or replace`, identical
   otherwise) so its sales upsert targets the seed index:
   `on conflict (product_id, sale_date) where run_id is null`. Reset must still work any number of
   times. It must not delete simulated rows from earlier runs; they stay for audit.
3. **One demand rule.** Add `inventory.daily_demand(product_id bigint, day date) returns integer`
   (immutable or stable), implementing exactly the seed rule above without the one-off spike.
4. **Sales history per run.** Redefine `public.inventory_sales_history` so it returns seed rows plus
   rows of the current run only (never rows of other runs), and adds `demand_quantity` and
   `unmet_quantity` to each row. Keep its signature, window rule, security settings and grants.
5. **Atomic simulation step.** Add `public.advance_inventory_simulation(days_forward integer) returns
   jsonb`, security invoker, granted only to `service_role`, the same style as the EX5 RPCs:
   - Validate 1 ≤ days_forward ≤ 60. Take the `demo_state` row lock first.
   - For each day D from A (current date) to B−1, in order:
     1. Receive sent orders of the current run with `due_on <= D` and `D > created_on`: add stock and
        set `status = 'received'`, `received_on = D`.
     2. For each **active** product, compute `demand = daily_demand(product, D)`,
        `sold = least(demand, on_hand)` and `unmet = demand − sold`. Subtract `sold` from stock (never
        below zero) and insert one sales row (`run_id` = current run, `sale_date = D`,
        `quantity = sold`, `demand_quantity`, `unmet_quantity`, `annotation` null).
   - Then receive orders due on B itself (`received_on = B`, same rule), set `simulated_date = B`,
     and return
     `{from, to, days:[{date, received_orders, sales:[{sku, demand, sold, unmet}]}],
       totals:{received_orders, by_sku:{sku:{sold, unmet}}}}`.
   - Leave the EX5 functions in place, unchanged. EX6 no longer calls them.
6. Comments at the top: purpose, day convention, and that this does not change the deadline.

## Part C — Python
1. `service.advance_clock_and_receive(days)` calls `advance_inventory_simulation` and returns its
   result. This is the only clock entry point for the notebook and the UI. Keep the name.
2. `get_sales_history` returns the new fields unchanged. `estimate_demand` still uses **sold**
   quantities (`quantity`), as the assignment describes, and also returns
   `unmet_in_window` (the sum of `unmet_quantity` in the window), plus a note: "Demand is
   estimated from units sold; unmet demand in the window means true demand may be higher."
   Exclusion rules are unchanged.
3. **Clock notice wording.** [UPDATED / v4] Replace the second sentence of the model-facing notice
   with: "Deliveries and sales for <A> through <B−1> have been processed; <B> has not been sold yet."
   Keep the rest of the notice and all rules: dates only, no quantities, no supplier text.
4. **UI clock message.** After "Clock moved from A to B", add a short manager-only summary from the
   RPC result: orders received, and per SKU units sold and unmet (only SKUs with unmet > 0 listed
   separately if the list is long). This is shown only in the UI and never sent to the model.
5. Update the notebook's clock cell markdown and output to describe selling. Update
   `demo_checks.py` if it relies on "the clock sells nothing", and its expected values.

## Part D — Tests
1. **Integration harness** (`EX6/tests/test_integration.py`, adapted from
   `EX5/tests/test_integration.py`, with a comment saying so). It keeps all EX5 safety checks:
   only `TEST_DATABASE_URL`, test-ref verification, main-ref rejection, the marker and fingerprint
   rule, no dropping. It applies `EX5/migrations/*.sql` (sorted, read-only), then `EX6/migrations/*.sql`
   (sorted), as one ordered list. The EX5 folder comes from `EX5_MIGRATIONS_DIR`, default `./EX5/migrations`;
   fail clearly if missing. It skips unless `RUN_TEST_DATABASE=1`. It may load `.env` with python-dotenv,
   without printing values. Bring over the EX5 integration tests that still apply, and update any
   that assume the clock sells nothing.
2. **New integration tests** (each resets a scenario first; use a scenario where PAPER is active):
   - 1→8 March, no orders: exactly one sales row per active product per day for 1–7 March, following
     `daily_demand`. PAPER sells 20 each day, 140 in total, and 20 remain on 8 March.
     **Deviation from the assignment, documented:** this project's seed sells PAPER at a flat
     20/day, not the assignment's weekly pattern for paper (20, 22, 20, 20, 22, 24, 12). The weekly
     total and the 20 remaining still match.
   - Then 8→10 March: PAPER sells its last 20 on 8 March, and 9 March records demand 20, sold 0,
     unmet 20 (the assignment's 22 becomes 20 under this seed). Stock never goes below zero.
   - A delivery due on a day is sold that same day: send an order whose `due_on` is D. After moving
     past D, it is `received` with `received_on = D`, and D's sales include its units.
   - Moving past 15 March keeps selling on the same rule.
   - `estimate_demand` (or the history RPC window) on 10 March uses the 90 days before 10 March,
     including the new rows. `unmet_in_window` equals 20.
   - Reset, then move the clock again: no unique-key error, and the history RPC shows no rows from
     the previous run. A non-paper product follows `5 + (isodow − 4)`.
   - Days outside 1–60 are rejected. A second identical move continues from the new date.
3. **Unit tests** (credential-free): the new notice wording (both dates and B−1, no quantities, no
   supplier text); the UI clock summary renders from a fake RPC result; `estimate_demand` returns
   `unmet_in_window` and still divides sold units by 90.
4. Run `.venv\Scripts\python.exe -m pytest -q` (unit tests). Then, with `RUN_TEST_DATABASE=1` set in
   the process environment, run the integration tests against the TEST project. Regenerate the
   notebook and validate it with `nbformat.validate`.

## Part E — Docs and logs
- README: Task 2 section (what moving the clock does now, the day convention, run-scoped sales,
  unmet demand and why estimates can be low after a stockout); the seed deviation (flat paper
  demand; 20 unmet instead of 22); the migrations table with 008 and its Supabase versions (TEST, and
  main once approved); and a note: "Planning horizon: the deadline stays 15 March. After it passes,
  `plan_orders` finds no product to plan for. This is addressed in Task 4 with a rolling planning
  horizon." Task 2 is "in progress — awaiting manual check" until the user confirms.
- RUN_LOG: test results, and which earlier EX5 tests or demonstrations changed and why (for example
  the draft/send/receive demo's expected stock).
- Save this prompt verbatim as `prompts/06_task2_continuous_sales.md`. Append it to `prompt.md` as
  "Prompt 06 (v4)". Keep the `[UPDATED / v4]` markers, and add one for every behavior from earlier
  prompts that this changes (clock behavior, notice wording, migration rule).

## Stop points
1. After the TEST project passes: stop and report (migration summary, test results, the exact SQL
   file), and ask for approval to apply 008 to the main project.
2. After approval: apply via the Supabase MCP, verify, record the version, and report.