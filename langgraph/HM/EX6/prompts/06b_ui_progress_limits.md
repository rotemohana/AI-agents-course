# Prompt 06b — Close Task 2; UI progress, limits and speed (v5)

## Context
You are in the project folder `EX6`. Migration 008 is applied to TEST and to the main project
(version 20261206175410). The user checked Task 2 manually in the browser on 2026-12-06:
- 1→8 March showed PAPER 140 sold, 20 left; 8→10 March showed 20 sold, 20 unmet, stock 0.
- The new notice wording appeared ("…2026-03-01 through 2026-03-09… 2026-03-10 has not been sold yet").
- Asked to estimate demand, the agent reported 19.78/day from units sold, used `unmet_in_window = 20`,
  and explained that true demand is about 20/day. The answer took under a minute.
Issues found: one turn hung for more than 200 seconds with no tool call (the first model call never
returned). Ctrl+C took a long time. A page reload during the run was queued behind the run and
showed an empty chat. The "Agent running…" status appears above the chat box, not inside it.
Fix only the items below. Do not start Tasks 3–5. All hard rules in `prompt.md` still apply, and no
migration is needed.

## Part A — Close Task 2
- README task table: Task 2 "Done (manual browser check passed 2026-12-06)".
- RUN_LOG: add a "Manual browser check — Task 2 (2026-12-06)" section with the observed results above,
  including the hang and the reload issue (fixed by this prompt).

## Part B — UI and agent fixes
1. **Progress inside the chat.** Remove the "Agent running…" line above the chat. While a turn runs,
   show a temporary assistant message at the bottom of the chat, titled "⏳ Agent running". Update it
   live with the step number, the elapsed seconds and the last tool called. Remove it when the turn ends.
   Keep the short status line for idle messages ("Ready.", errors).
2. **Reload during a run.**
   - The page-load event must not wait in the queue behind a running turn (run it with `queue=False`,
     or another supported way).
   - Keep a server-side live transcript of the current turn (the same message list the UI shows).
     On load, show the saved history plus the live transcript and the progress message.
   - Use `gr.Timer` (every 2–3 seconds, active only while a turn runs) to refresh the chat and status
     from the server-side transcript. The refreshed view must match what the original tab would show.
   - The message input stays disabled until the turn ends, with a short explanation.
   - When the turn ends, the final view equals the rebuilt history after F5.
3. **Limits.**
   - Add a per-turn time limit (`AGENT_TURN_TIMEOUT_SECONDS`, default 120) and a lower step limit
     (`recursion_limit` 15 instead of 30).
   - On either limit, stop the turn, show the existing safe message plus "stopped at the time/step
     limit", and leave the thread usable.
   - Model calls keep `timeout=30` and `max_retries=1`.
4. **Stop button.** Add a "Stop" button, enabled only while a turn runs. It ends the current turn
   safely at the next step boundary, or by cancelling the Gradio event. It shows "Stopped by the
   manager; inspect orders before retrying", and the thread stays usable. It is a person-only
   control and never a model tool.
5. **Dangling tool calls.** If a thread's last AI message has tool calls with no matching tool results
   (for example after a forced stop), the next turn first adds a ToolMessage for each, with a safe
   error ("Not executed: the previous turn was interrupted; re-read state before retrying"). It must
   not fail. Resume shows these clearly.
6. **Terminal log.**
   - For each turn, print one line per step to the terminal: time, step number, tool name or
     "model", and duration. Print no arguments, tool results, message text or secrets.
   - Print a final line with the total time and the number of model calls.
   - The notebook shows the same summary line after `run_turn`.
7. **Faster, cheaper model calls.** Read `OPENAI_REASONING_EFFORT` (default `low`). Pass it as
   `reasoning_effort` to `ChatOpenAI` when the model name starts with `gpt-5` or `o`. Otherwise
   ignore it. Apply this in `app.py` and in the notebook. Add the variable to `.env.example` and
   the README.
8. **Fewer status reads.** Refresh the status panel only after tools that can change state
   (`create_purchase_order`, `send_purchase_order`), and at the end of the turn. Do not refresh it
   after every event.
9. **Turn summary.** After each answer, add a small message titled "ℹ Turn summary": elapsed seconds,
   model calls, tool calls.

## Tests (credential-free, scripted or slow fake model)
- The progress message appears during a turn, updates, and is removed at the end.
- A page load during a running turn returns immediately with the live transcript. After the turn
  ends, the view equals the rebuilt history.
- A fake model that sleeps past the time limit stops with the limit message, and the thread is usable.
  A model that loops on tool calls stops at the step limit.
- Stop ends a running turn with the stopped message, and the next turn works.
- A thread with a dangling tool call: the next turn adds the safe ToolMessages and completes.
- `reasoning_effort` is passed for gpt-5 models and not for others.
- The status panel is refreshed only after state-changing tools and at the end.
- The terminal log contains no arguments or message text.
- All existing unit tests pass. Integration tests are unaffected; run them only if you change SQL
  (you should not).

## Docs and verify
- Run `.venv\Scripts\python.exe -m pytest -q`. Regenerate the notebook and run `nbformat.validate`.
  Record the results in RUN_LOG.
- README "Using the UI": the progress message, Stop, limits, reload during a run, turn summary,
  `OPENAI_REASONING_EFFORT`.
- Save this prompt verbatim as `prompts/06b_ui_progress_limits.md`. Append it to `prompt.md` as
  "Prompt 06b (v5)", and mark every changed behavior with `[UPDATED / v5]` and a one-line reason.