# Prompt 11b — Fix: order creation fails on a literal key, and misleading tool errors (v10b)

Observed in the recorded-run attempt (2026-12-07, budget, seed 4): the agent called
create_purchase_order with the literal key "scenario:West Supply" instead of "budget:West Supply".
The tool rejected it before any write, but the agent only received the generic EX5 message
"Tool operation could not be confirmed… a write may have completed". It retried, got the same message,
and stopped. The agent also stated $30 shipping on a $1,680 order (free above $600), without calling
order_total_cost. All rules in prompt.md apply. No SQL changes.

1. Derive the key in the tool: make `idempotency_key` optional in create_purchase_order. When it is
   omitted, the tool uses the expected key (scenario:supplier, or scenario:supplier:n after
   cancellations), computed from the current run. When it is given and differs, reject it with the
   expected key in the message: "Rejected before any write: use idempotency key 'budget:West Supply'".
   The same key is still used for retries, so idempotency is preserved.
2. Separate validation errors from uncertain writes: raise a dedicated ToolInputError (or similar)
   for all pre-write validation in the tools (keys, schemas, overrides, caps checked in Python). The
   tool error handler returns "Rejected before any write: <reason>" for those, and keeps the generic
   "could not be confirmed… a write may have completed" only for errors from write RPCs whose outcome
   is unknown.
3. System message: write the key rule concretely, e.g. "Keys are <current scenario>:<supplier name>,
   for example 'budget:West Supply'; after a cancellation use ':2', ':3'. If you omit the key, the
   tool chooses it." Add: "Always use order_total_cost for delivered costs; never compute fees or
   shipping yourself."
4. Tests:
   - A literal "scenario:..." key is rejected with the expected key in the message, and no RPC is
     called.
   - An omitted key uses the expected key, including ':2' after a cancellation.
   - A ToolInputError reaches the model as "Rejected before any write"; an RPC error still gives the
     uncertain-write message.
   - The system instructions contain the concrete key example and the order_total_cost rule.
   - All existing tests pass.
5. Export redaction: the running app may compare export text against the values of OPENAI_API_KEY,
   SUPABASE_KEY, SUPABASE_URL, SUPABASE_DB_URI and TEST_DATABASE_URL from its own environment, and
   redact exact matches (never print or log them). The rule "never read .env values" applies to you
   as the developer, not to the app at runtime. Add a test with fake values in the environment.
6. RUN_LOG: record the failed attempt and the fix. Regenerate and validate the notebook. Save this
   prompt as prompts/11b_order_key_and_tool_errors.md, and append it to prompt.md as
   "Prompt 11b (v10b)", with [UPDATED / v10b] markers.
