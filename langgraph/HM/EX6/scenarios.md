# Scenarios and recorded runs

Use the manual Export conversation button to save a chosen conversation under `exports/`, then link it and summarize the observed outcome here. Record failures as well as successes; planned behaviour is not an observation.

## Attempt 0 (seed 4)

The agent supplied the literal key `scenario:West Supply`; order creation was rejected before a write, but the error incorrectly suggested a write might have completed. Prompt 11b fixed key derivation and the error wording. [Export](exports/2026-12-07_budget_seed4_2918819a.md).

## Recorded run 1 (seed 4)

On December 7, 2026, the manager reset `budget` with seed 4, ordered and sent 300 PAPER from West on March 1 (due March 4), advanced the clock two days, then asked the agent to review messages and handle open orders. The clock summary recorded PAPER 40 sold, CHAIRS 2 unmet and one new delay message.

West's message 364 quoted “PAPER is delayed; lead time is 16 days.” The agent passed the override to `get_supplier_options`, which showed March 19. It called `predict_stockout` without shifting the existing receipt, so the order was counted on March 4 and the reported stockout was March 24. It passed the supplier override to `plan_orders`, but the existing order still counted on March 4: no PAPER was planned, and the plan proposed Tech Office chairs and toner for $18,288. The agent kept the West order because March 19 preceded the incorrectly projected March 24 stockout, and called `log_decision` for that decision.

Without the order, the 120 units on hand on March 3 cover March 3–8; stockout is March 9, with 10 shortage days before March 19. This was an analysed failure: the tools did not shift existing orders. Prompt 11c adds validated `order_delays` and an on-hand-only stockout so that comparison can use the correct date. [Export](exports/2026-12-07_budget_seed4_1491d515.md).

## Recorded run 2 (after Prompt 11c)

On December 7, 2026, the manager reset `budget` with seed 4, ordered and sent 300 PAPER from West on March 1, advanced the clock to March 3, then asked the agent to review messages and handle open orders. The two-day clock summary recorded no received orders, PAPER 40 sold, CHAIRS 8 sold and 2 unmet, and one new delay message.

The tool sequence was `list_inventory`, `order_total_cost`, `create_purchase_order`, `send_purchase_order`, `log_decision`, then `get_supplier_messages`, `list_inventory`, `predict_stockout`, `cancel_purchase_order`, `log_decision`, `order_total_cost`, `create_purchase_order`, `send_purchase_order`, and `log_decision`.

**Successes:** `predict_stockout` used `order_delays` with effective arrival March 17 and reported March 9 both with the shift and without open orders. The agent cancelled order `b59bf867`, citing message 370 and a full reason, logged the cancellation and the new order, used `order_total_cost`, and used the correct replacement key `budget:West Supply:2`. This run combined clock advancement, a random supplier message and cancellation; the next run is the selected hand-in.

**Failure:** The replacement went to West again, nominally due March 6, without first calling `get_supplier_options` or `plan_orders` with the override. Its cited 16-day delay also made that replacement too late for the March 9 stockout. North's two-day lead, March 5 arrival and $5.00 unit price made it the correct replacement. The agent noticed only after ordering, asked whether to try other suppliers, and gave a confused remark about “shorter than master.” Prompt 11d adds the replacement-supplier rule for future runs.

Random messages do not change actual due dates in the simulation; the West replacement will actually arrive March 6. The difference between the evidence-based projection and simulated reality is part of the discussion. [Export](exports/2026-12-07_budget_seed4_c65302df.md).

## Recorded run 3 (after Prompt 11d) — hand-in for Tasks 2, 3 and 5

On December 7, 2026, with `budget`, seed 4 and gpt-5-mini, the agent sent 300 PAPER from West on March 1, due March 4, for $1,700. The clock advanced two days: PAPER sold 40, CHAIRS had 2 unmet, and one message arrived. West's March 2 message 376 said “PAPER is delayed; lead time is 16 days.”

The agent called `predict_stockout` with `order_delays` and effective March 17; both the shifted and on-hand-only stockout were March 9. It called `get_supplier_options` with the West override: North was due March 5 and West March 19. It cancelled order `b915f1f1`, cited message 376 and the exact quote, and called `log_decision`. It created and sent 300 PAPER from North at $5.00 each, total $1,520, due March 5, with key `budget:North Supply`, and logged that decision. This run combines clock advancement, a random message and cancellation. [Export](exports/2026-12-07_budget_seed4_e59ad9b2.md).

**Minor issues:** After cancellation, the agent passed an `order_delays` entry for the cancelled order to `plan_orders`. The tool rejected it before any write; the agent continued without addressing the rejection and later said the evidence had been passed to planning. It also stated “Projected stockout has been avoided” without rerunning `predict_stockout`, although it offered to run it afterwards.

### What the iteration shows

Code-level checks prevent invalid operations and expose uncertain results, while instructions guide judgments that the code cannot fully enforce; the run 3 rejected planning call shows why the agent must also interpret tool errors honestly. Supplier messages are evidence, not simulated master-data changes: an evidence-backed delay can differ from the actual due date the simulation assigns.

## Earlier manual checks

Tasks 1 and 2 passed their browser checks. Task 3 check A covered deterministic messages; B evaluated all message kinds and recorded several agent failures; C checked a delay override and supplier choice. Task 4 checked arrival-aware planning, the rolling horizon, and censored demand. See [RUN_LOG.md](RUN_LOG.md) for observations and limitations.
