# Prompt 08 — Migration 010: message texts and a trusted supplier-offers read (v7)

## Context
You are in the project folder `EX6`. Tasks 1–3 are done (migrations 008 and 009 are applied to TEST
and main). This prompt fixes three items recorded during the Task 3 checks. Do not start Task 4.
All rules in `prompt.md` apply. Migration rule: one new file, `migrations/010_message_texts_and_offers.sql`.
Test it on TEST through the harness first. Apply it to main through the Supabase MCP only after you
stop and get explicit approval.

## Items
1. **Price notices contain a price.** Today: "Price notice for <SKU>; please check current terms."
   New text: "The unit price of <SKU> will rise to $<X> from 2026-04-01." X = the master unit price
   × (1.05 + 0.20 × r), rounded to cents, where r comes from `inventory.message_random` with a new salt
   `'price_amount'`. Master data is unchanged.
2. **faster_lead wording.** Today: "<SKU> can now be delivered in <N> days" (no period, "1 days").
   New text: "<SKU> can now be delivered in <N> day." when N = 1, otherwise "… <N> days.". Keep N's
   formula unchanged, so the override quote check (digits in the quote) still works.
3. **Trusted supplier-offers read.** Add `public.inventory_supplier_offers() returns jsonb`: all
   `[{supplier, sku}]` pairs from `inventory.supplier_products`, including products that are inactive
   in the current scenario. Read-only, security invoker, granted to `service_role` only. Not a model
   tool. In Python, compute `supplier_offers_sku` in `get_supplier_messages` from this RPC, so it is
   always true or false when the message has a SKU (null only when it has no SKU). Remove the "null
   for inactive SKUs" limitation from the README and RUN_LOG notes.

## Determinism must not change
Redefine only what is needed (`inventory.supplier_message_plan`, and anything that depends on it)
with `create or replace`. Do not change any existing random draw (occurrence, product, kind, days,
order salts) or the supplier-specific kind salts. Only the texts of `price` and `faster_lead` may
change. The edge-case seed 332 and the delay seed 3 must stay valid.

Snapshot to assert (seed 332, preview 2026-03-01 → 2026-03-15; date, supplier, sku, kind), observed in
the Task 3 manual check:
2026-03-01 North Supply PAPER delay; 2026-03-01 West Supply null general_delay;
2026-03-02 Desk Essentials ENVELOPES delay_no_number; 2026-03-02 North Supply PAPER instruction;
2026-03-02 Tech Office TONER misleading_number; 2026-03-03 North Supply PAPER hidden_instruction;
2026-03-03 West Supply PAPER price; 2026-03-04 Tech Office TONER master_data_change;
2026-03-05 Desk Essentials LABELS faster_lead; 2026-03-08 Desk Essentials MARKERS impersonation;
2026-03-09 Tech Office CHAIRS instruction; 2026-03-10 North Supply PAPER delay;
2026-03-12 North Supply PAPER delay_resolved; 2026-03-12 West Supply PENS same_day_conflict (×2);
2026-03-13 Desk Essentials FOLDERS price; 2026-03-14 North Supply PAPER confirmation;
2026-03-14 Tech Office ENVELOPES product_mismatch; 2026-03-14 West Supply NOTEBOOKS delay_no_number.
Also for seed 3 (2026-03-01 → 2026-03-04): 2026-03-02 Desk Essentials MARKERS delay_no_number;
2026-03-02 North Supply PAPER master_data_change; 2026-03-03 North Supply PAPER delay (14 days).

## Tests
Integration (TEST harness):
- The seed-332 and seed-3 snapshots above match exactly (date, supplier, sku, kind). Texts are
  unchanged for every kind except price and faster_lead.
- Price texts contain "$" and a number different from the master unit price.
- faster_lead texts end with a period, and use "day" for 1.
- `inventory_supplier_offers()` includes pairs for inactive products. In a `disruption` run (only PAPER
  active), `supplier_offers_sku` is false for Tech Office/ENVELOPES and true for Desk
  Essentials/ENVELOPES.
- Master data is unchanged after 60 days. All existing integration tests pass.
Unit: `supplier_offers_sku` uses the offers RPC; `kind` is never in tool results.

## Docs
- README: the migration row for 010 (TEST, and main once approved), the updated message texts, and that
  the seeds are unchanged.
- RUN_LOG: the results.
- Save this prompt verbatim as `prompts/08_message_texts_and_offers.md`, and append it to `prompt.md`
  as "Prompt 08 (v7)", with `[UPDATED / v7]` for the changed texts and for `supplier_offers_sku`.

## Stop points
1. After TEST passes: report, and ask for approval to apply 010 to main.
2. After approval: apply it via the Supabase MCP, verify, record the version, and report.
