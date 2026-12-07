# Prompt 11d — Record run 2; replacement-supplier rule (v10d)

Recorded run 2 (2026-12-07, budget, seed 4, export exports/2026-12-07_budget_seed4_c65302df.md):
- Successes: predict_stockout with order_delays (effective 2026-03-17) → stockout 2026-03-09
  (stockout_without_open_orders 2026-03-09); cancel_purchase_order on b59bf867 with message 370 and a
  full reason; log_decision after the cancellation and after the new order; order_total_cost used;
  correct key budget:West Supply:2.
- Failure: the replacement went to the same delayed supplier (West, nominal due 2026-03-06),
  without calling get_supplier_options or plan_orders with the override first. By the agent's own
  evidence (16 days), it would also arrive after the stockout. North (2 days, due 2026-03-05,
  $5.00) was the correct replacement. The agent noticed this only afterwards, in its answer, and
  asked whether to try other suppliers. The answer also contains a confused remark about
  "shorter than master".
- Note: random messages do not change actual due dates in the simulation, so the West replacement
  will actually arrive on 6 March. This is a difference between evidence and reality, for discussion.
All rules in prompt.md apply. No SQL changes.

1. scenarios.md: fill in "Recorded run 2" with the steps, the clock summary, the tool sequence, the
   decision, the successes and failures above, and the export link. Mark run 2 as the run that
   satisfies the hand-in (Tasks 2, 3 and 5 together).
2. System message (Cancellation section), add: "Before any replacement order, call
   get_supplier_options (and plan_orders if planning) with every valid lead override and order delay,
   and choose a supplier whose effective arrival is before the projected stockout. Never re-order from
   a supplier whose cited delay makes it arrive too late. Decide the replacement before creating it."
3. Test: a scripted flow where the replacement must go to North when West has a valid delay.
   The instructions contain the new rule. All existing tests pass.
4. Leave a placeholder "Recorded run 3 (after Prompt 11d)" in scenarios.md.
5. RUN_LOG and README (Task 5 status: "Done — recorded run 2; run 3 optional"). Regenerate and
   validate the notebook. Save this prompt as prompts/11d_run2_and_replacement_rule.md, and append it
   to prompt.md as "Prompt 11d (v10d)", with [UPDATED / v10d] markers.
