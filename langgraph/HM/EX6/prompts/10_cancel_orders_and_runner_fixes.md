# Prompt 10 — Migration 011: cancel orders; runner fixes (v9)

## Context
You are in the project folder `EX6`. Tasks 1–4 are done (migrations 008–010 applied to TEST and main).
This prompt implements the database and tool part of Task 5, plus three fixes found during the Task 4
check. The system message update, the recorded run and the remaining items come in Prompt 11.
All rules in `prompt.md` apply. Migration rule: one new file, `migrations/011_cancel_orders.sql`.
Test it on TEST through the harness first. Apply it to main through the Supabase MCP only after you
stop and get explicit approval.

Assignment, Task 5: add a tool that cancels orders, and update the system message. Done when: in a
run where a supplier reports a delay after an order was sent, the agent can cancel that order with
the new tool.

## Approved decisions
1. The agent may cancel by itself (no manager confirmation step). The rules for when it may cancel go
   into the system message in Prompt 11.
2. The idempotency key after a cancellation is `scenario:supplier:n`, where n = 1 + the number of
   cancelled orders for that supplier in the current run. The first order keeps `scenario:supplier`.
3. Only `draft` and not-yet-received `sent` orders can be cancelled. The full order total is
   released from the budget (no cancellation fee).
4. No manager cancel button in the UI; cancelling goes through the agent.

## Part A — Migration 011
Read `EX5/migrations/001`, `004`, `005`, `007` and `EX6/migrations/008`–`010` first, and find
**every** function that reads `inventory.purchase_orders` or `inventory.po_lines`.
1. **Schema.** Add to `purchase_orders`: `cancelled_on date`, `cancel_reason text`,
   `cancel_message_id bigint` (nullable, FK to `supplier_messages`). Extend the status check to
   include `cancelled`. Replace the status/date check so that `cancelled` requires
   `cancelled_on not null`, `received_on null` and a non-empty `cancel_reason`, while `due_on` may be
   null (cancelled draft) or set (cancelled sent order). Other statuses keep their rules and require the
   cancel columns to be null.
2. **`public.cancel_inventory_order(order_id uuid, reason text, message_id bigint default null)
   returns jsonb`**, security invoker, granted to `service_role` only. It:
   - takes the `demo_state` lock first
   - requires the order to belong to the current run
   - requires status `draft`, or `sent` with `due_on > simulated_date`
   - validates the reason (1–500 chars)
   - if `message_id` is given, requires it to be visible in the current run (the scenario's fixed
     message, or a run message with `message_date <= simulated_date`)
   - sets `status='cancelled'`, `cancelled_on = simulated_date`, the reason and the message
   - returns `{order_id, supplier, status, cancelled_on, released_budget}`

   Cancelling an already-cancelled order returns the same result with `already_cancelled: true`.
   Received orders and orders from other runs raise clear errors.
3. **Cancelled orders count nowhere.** Redefine (`create or replace`, otherwise identical to the
   latest version) every function that sums or checks orders, so that `cancelled` is excluded from:
   - the reserved budget and the budget check in `create_inventory_draft`
   - the cumulative caps
   - `on_order` and `reserved_units` in `inventory_status`
   - sending (`send_inventory_order` rejects cancelled orders)
   - receipt in `advance_inventory_simulation` and in the old `receive_due_inventory_orders`

   `inventory_orders()` and `inventory_run_audit()` still list cancelled orders, with
   `cancelled_on`, `cancel_reason` and `cancel_message_id`.
4. **Idempotency.** In `create_inventory_draft`, if the key belongs to a cancelled order, raise:
   "This key belongs to a cancelled order; use the next key scenario:supplier:n". Existing keys of
   active orders keep returning the existing order, as today.

## Part B — Python
1. `service.cancel_purchase_order(order_id, reason, message_id=None)` calls the RPC.
2. New model tool `cancel_purchase_order`, with a typed schema: `order_id` str, `reason` str 1–500,
   optional `message_id` int > 0. Description: "Cancel a current-run draft or not-yet-received sent
   order; cite the supplier message that justifies it; repeated calls are safe." There are now
   **14 tools**: update the check in `build_graph`, the notebook text, the README and the tests.
3. The key policy in `create_purchase_order`: compute the expected key (`scenario:supplier`, or
   `scenario:supplier:n` after cancellations, from the current-run orders) and require it.
4. `predict_stockout`, `reorder_point` and `plan_orders` already use only `sent` orders. Verify that
   cancelled orders are excluded, and add a test.
5. UI orders table: add a "Cancelled on" column. Cancelled orders stay visible with their status.

## Part C — Fixes from the Task 4 check
1. **Step limit.** `recursion_limit` comes from `AGENT_RECURSION_LIMIT` (default 30, as in EX5), in
   the UI runner and in `run_turn`. A 15-step order flow (8 model calls, 7 tool calls) hit the old
   limit of 15. Add it to `.env.example` and the README.
2. **Completed turn is not a failure.** If the turn already produced a final AI message without tool
   calls, treat it as completed even if the graph raises a recursion/limit error afterwards. Do not
   show "Execution could not be confirmed…" or "stopped at the time/step limit" in that case.
3. **Rounding.** In `plan_orders` results, round `needed`, `units_short` and similar quantities to 2
   decimals (Decimal, ROUND_HALF_UP). Keep internal calculations exact.

## Tests
Integration (TEST harness, rollback):
- Cancel a sent order: its status becomes cancelled; `reserved` and `on_order` drop by its total and
  units; the budget is available again; moving the clock past its `due_on` does not receive it.
- A repeated cancel returns `already_cancelled`. A received order and another run's order cannot be
  cancelled. A cancelled draft cannot be sent.
- An invalid or not-yet-visible `message_id` is rejected, and a visible one is stored.
- After cancelling, the old key raises the cancelled-key error, and `scenario:supplier:2` creates a
  new order. Caps and budget checks ignore cancelled orders.
- Audit and orders RPCs list cancelled orders with their fields. All existing integration tests pass.
Unit:
- The tool schema and the 14-tool check.
- The expected-key computation.
- Cancelled orders are excluded from `predict_stockout`, `reorder_point` and `plan_orders`.
- `AGENT_RECURSION_LIMIT` is respected.
- A turn whose final answer arrived and is then followed by a limit error is shown as completed.
- The rounding.

## Docs
- README: the migration 011 row (TEST, and main once approved), the cancellation rules, the key
  policy, 14 tools, and `AGENT_RECURSION_LIMIT`.
- RUN_LOG: the Task 4 manual check results:
  - A. North order of 200 sent in disruption, due 2026-03-22. The turn hit the step limit of 15
    after completing, and showed a misleading warning (fixed here).
  - B. `reorder_point` with lead 21 counted the order (it is inside the window: position 360,
    below 460). With lead 3 it was excluded (position 160, `excluded_late_orders` listed it).
    `plan_orders` on 1 March: needed 180, West 511 for $2,881.60, horizon 2026-03-15 (the bug is
    fixed: before, the late order made needed −20).
  - C. On 2026-03-20: horizon 2026-04-03, plan not empty, `uncoverable_days` 20–21 March. Censored
    demand is visible (about 17.6/day instead of 20, after 11 zero-sale days).
  - Agent failure: no North override was passed to `plan_orders`, so it planned North with the master
    2-day lead.
  - Limitation (for discussion): the lead-window rule counts an order arriving inside the window even
    if it arrives after the projected stockout.
- README Task 4: mark it "Done (manual check 2026-12-07)", and add the window-rule limitation and the
  censored-demand example.
- Regenerate and validate the notebook.
- Save this prompt verbatim as `prompts/10_cancel_orders_and_runner_fixes.md`, and append it to
  `prompt.md` as "Prompt 10 (v9)", with `[UPDATED / v9]` markers (order statuses, key policy,
  14 tools, recursion limit, completed-turn handling, rounding).

## Stop points
1. After TEST passes: report (migration summary, every function redefined, test results), and ask for
   approval to apply 011 to main.
2. After approval: apply it via the Supabase MCP, verify, record the version, and report.