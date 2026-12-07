# Prompt 09 — Task 4: orders count from the day they arrive (v8)

## Context
You are in the project folder `EX6`. Tasks 1–3 and migration 010 are done (applied to TEST and main).
This prompt implements Task 4 only (Python; no SQL, no migration). Do not start Task 5.
All rules in `prompt.md` apply.

Assignment, Task 4: two tools decide whether stock is short by adding the stock on hand to every
order already sent, whatever its arrival date: `reorder_point` (is an order needed?) and
`plan_orders` (how much must be protected for the deadline?). An order that arrives after the shelf
is empty counts as if it were already there. Change both so that an order counts only from the day it
arrives (as `predict_stockout` already does).
Done when:
- Test A: paper with 80 on hand and a sent order of 200 arriving on 12 March. Paper runs out on
  5 March. `reorder_point` with a 3-day lead time reports paper below its reorder point. Today it
  reports an inventory position of 280 and says it is not.
- Test B: paper with its usual 160, a sent order of 200 arriving on 12 March, and $300 of budget
  left. `plan_orders` warns that its quantity covers less than the deadline needs. Today it gives no
  warning; remove the sent order and it does.
- Test C: the same warning appears when the order arrives after 15 March.
- Regression: with nothing on order, the results are unchanged. In the disruption scenario with
  North's reported delay, the plan still proposes 520 reams from West for $2,937.
- All earlier tests still pass.
This project's seed sells PAPER at a flat 20/day, so the numbers above hold as written.

## Approved design decisions
1. `reorder_point`: an order counts in the inventory position only if it arrives within the lead-time
   window: status `sent` and `due_on <= today + lead_days`. Return:
   - `reorder_point` and `inventory_position` (counted, as today)
   - `below_reorder_point` (bool)
   - `on_order_total` (all sent units)
   - `excluded_late_orders` ([{order_id, due_on, quantity}])
   - `stockout_date` (from `predict_stockout`)
   Test A: position 80, reorder point 3×20+40 = 100, below = true, the 200-unit order is excluded.
2. `plan_orders`: replace
   `needed = daily × (deadline − today + 1) + safety − (on_hand + on_order)` with a day-by-day
   projection per supplier option.
   - Let `due` = today + effective lead and `H` = the planning horizon (item 4). Let receipts(≤t)
     be the units of existing sent orders with `due_on <= t`.
   - required(t) = safety + daily × (number of days from today through t, inclusive) − on_hand −
     receipts(≤t).
   - `needed` = max(0, max of required(t) for t in [due, H]). With nothing on order this equals
     the old formula (the max is at t = H), so the regression result must not change.
   - Candidate selection, budget shrinking and the urgency ranking keep working as today, with this
     `needed`.
3. Two separate reports per planned SKU (approved: report separately, never inflate the quantity):
   - `uncoverable_days`: days from today up to `due − 1` on which the projected stock (on hand +
     receipts by that day − demand) cannot meet that day's demand. These are days that no new order
     can reach. Report {from, to, units_short}.
   - `uncovered_after_plan`: when the final planned quantity (after budget/cap shrinking) is below
     `needed`: {needed, planned, units_short}, plus a note "Planned quantity covers less than the
     planning horizon needs."
   Also per line: `needed`, `planned`, and `covers_horizon` (bool).
4. Rolling planning horizon (approved earlier): `H = max(deadline, today + PLANNING_WINDOW_DAYS)`,
   env var, default 14. On 1 March, H = 15 March, so no assignment number changes. After the deadline,
   planning continues 14 days ahead instead of returning an empty plan. Products are ranked and
   skipped using H instead of the deadline. Return `planning_horizon` in the `plan_orders` result,
   and show it in the UI status panel. The `deadline` field itself stays 15 March.
5. System instructions, one short addition: "Report `uncoverable_days` as a shortage no order can
   prevent, and `uncovered_after_plan` as a budget or cap shortfall. Never enlarge an order to
   'fix' uncoverable days."

## Tests (credential-free; a fake service reproducing the seed: PAPER 20/day, safety 40, North
5.00 / 2 days / break 4.80 at 500, West 5.60 / 3 days, fees 20, shipping 30 below 600, cap 1200)
- Test A exactly as above (`reorder_point`), plus: the same order due within the window (e.g. 3 March)
  counts.
- Test B: 160 on hand, a sent 200 due 12 March, budget left $300 → `covers_horizon` false and the
  warning note, `needed` = 100 (max at 11 March: 40 + 220 − 160), `planned` ≤ what $300 buys. Without
  the sent order → `needed` = 180 and the warning also appears (as today).
- Test C: the same order due 18 March → `needed` = 180 and the warning.
- Uncoverable days: 40 on hand, nothing on order, only West (3 days, due 4 March) →
  `uncoverable_days` = 3 March, 20 units short. The planned quantity does not include those 20.
- Regression:
  1. Before changing the code, capture the current `plan_orders` output for the disruption scenario
     with North's evidence-backed 21-day override and nothing on order. Store it as a snapshot test.
  2. Assert that the new code returns the same supplier, quantity and total.
  3. Report whether it equals the assignment's 520 reams from West for $2,937. If this project's fees
     give a different total (520 × 5.60 = 2,912 + 20 order fee, free shipping = 2,932), do not force
     it: record the deviation and its arithmetic in the README and RUN_LOG.
- Horizon: on 1 March H = 15 March; on 20 March H = 3 April, and `plan_orders` is not empty when a
  shortage is projected. `PLANNING_WINDOW_DAYS` is respected.
- All existing unit and integration tests pass (run the integration suite once, because `plan_orders`
  and `reorder_point` are used by notebook demos).

## Docs
- README Task 4 section: the rule for each tool, the two shortage reports, the rolling horizon and
  `PLANNING_WINDOW_DAYS`, and short answers to the discussion questions:
  - Under-protection costs more here: lost sales, and censored demand estimates later.
  - Uncoverable days cannot be bought away, so they are reported, not added to the order.
  - Add `PLANNING_WINDOW_DAYS` to `.env.example`.
- RUN_LOG: the results, the regression snapshot, and any deviation from $2,937.
- Regenerate and validate the notebook.
- Save this prompt verbatim as `prompts/09_task4_arrival_aware_orders.md`, and append it to
  `prompt.md` as "Prompt 09 (v8)", with `[UPDATED / v8]` for each changed behavior (`reorder_point`
  position, `plan_orders` needed and reports, planning horizon, system instructions).