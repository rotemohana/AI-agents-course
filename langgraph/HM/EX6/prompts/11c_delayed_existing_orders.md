# Prompt 11c — Delayed existing orders in stockout and planning (v10c)

Observed in recorded run 1 (2026-12-07, budget, seed 4, export
exports/2026-12-07_budget_seed4_1491d515.md): a West PAPER order of 300 was sent on 1 March (due
4 March). On 3 March West reported "PAPER is delayed; lead time is 16 days" (message 364). The agent
passed the delay correctly to get_supplier_options (effective due 19 March). But predict_stockout
still added the 300 units on 4 March and returned 24 March. plan_orders also received the West
override, but applied it only to new orders; it still counted the existing order on 4 March, planned
no paper, and proposed Tech Office chairs and toner for $18,288. The agent kept the order: "arrives
19 March, before the 24 March stockout". It logged that decision (log_decision was called).
Without that order, the 120 units on hand last until 8 March: the real stockout is 9 March, with
10 shortage days. This is a reasoning failure caused by a tool gap: overrides apply only to new
orders, not to orders already sent. All rules in prompt.md apply. No SQL changes.

1. Add an optional `order_delays` parameter to predict_stockout and plan_orders (and to
   reorder_point, for consistency): [{order_id, message_id, evidence, effective_due_on}]. Validate it
   like lead overrides:
   - the order is a current-run sent order of the message's supplier
   - the message is visible
   - supplier_offers_sku is true or null, and the SKU matches
   - the evidence is an exact quote with the number
   - effective_due_on >= the original due_on
   Receipts of that order then count from effective_due_on (or are excluded if after the horizon).
   Return which orders were shifted.
2. predict_stockout also returns `stockout_without_open_orders` (the projection from on-hand stock
   only), so a single call shows both views.
3. System message (Cancellation section): "To judge a delayed existing order, pass its delay as
   order_delays to predict_stockout and plan_orders, or compare its new arrival with
   stockout_without_open_orders. Never compare a delayed order's new arrival with a projection that
   still counts it at its original date."
4. Tests:
   - Seed-like fake: 120 on hand on 3 March, a West order of 300 due 4 March, delay message 16 days
     → with order_delays the stockout is 9 March; without it, 24 March;
     stockout_without_open_orders = 9 March.
   - With order_delays, plan_orders plans PAPER (North, due 5 March) and reports uncoverable days if
     any.
   - Invalid order_delays (wrong supplier, missing quote, earlier date) are rejected before any write.
   - A scripted agent flow cancels when the arrival with the delay is after the stockout.
   - All existing tests pass.
5. scenarios.md:
   - "Attempt 0 (seed 4)": order creation failed on the literal key "scenario:West Supply" with a
     misleading generic error. Export: exports/2026-12-07_budget_seed4_2918819a.md. Fixed in 11b.
   - "Recorded run 1 (seed 4)" as an analysed failure: the steps, the clock summary (2 days: PAPER
     40 sold, CHAIRS 2 unmet, one new delay message), the observed tool calls (get_supplier_options
     with the override, predict_stockout without it, plan_orders counting the order), the decision
     and log entry, the arithmetic above, the export link, and the fix.
   - A placeholder "Recorded run 2 (after Prompt 11c)".
6. RUN_LOG and README: record it. Regenerate and validate the notebook. Save this prompt as
   prompts/11c_delayed_existing_orders.md, and append it to prompt.md as "Prompt 11c (v10c)",
   with [UPDATED / v10c] markers.
