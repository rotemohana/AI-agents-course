# Prompt 05c — Task 1 fixes after manual browser check (v3)

## Context
You are in the project folder `EX6`. Task 1 (Gradio UI) was checked manually in the browser on
2026-12-05. All checks passed except the display and Resume issues below. Fix only these; do not
start Tasks 2–5 and do not change the notice wording.
All hard rules from Prompt 05 still apply: files only inside `EX6` (never inside `EX6/EX5/`, which is
read-only); no live OpenAI calls; no Supabase writes, resets, clock moves or migrations; never read or
print `.env` values; no git commands and no uploads.

## Fixes
1. **Notices in separate bubbles.** Gradio groups consecutive assistant messages, so the UI-only
   "Clock moved from X to Y" message and the Simulation notice look like part of the agent's previous
   answer. Configure the Chatbot not to group consecutive messages (`group_consecutive_messages=False`;
   check that this parameter exists in Gradio 6.33.0). If it does not exist, use another supported way
   to render each notice as its own message, and explain what you chose. Use distinct titles:
   - UI-only clock message: "⏱ Clock moved (manager control)". Keep the existing text.
   - Model-facing notice: "⏱ Simulation notice (sent to the agent with your next message)". Its content
     is the notice text only, followed by the manager's own text as a separate user message.
2. **Show the notice live.** `stream_turn` yields a first event `{'type': 'notice', 'text': <notice>}`
   when it prepends a notice. The UI shows it immediately, before the agent's events. `run_turn` prints
   it as `NOTICE: ...`. The text sent to the model is unchanged. A turn must look the same while it
   runs and after F5 or Resume: notice bubble, then the manager message, then tool calls and the answer.
3. **A failed Resume keeps the active conversation.** Today a failed Resume (unknown thread, or a
   thread from another run) clears the active context, empties "Current thread ID" and locks the chat.
   Instead: if a conversation is active, keep it exactly as it was (context, thread ID, history, chat
   enabled), and show only the error message. If none is active, the chat stays locked, as today.
4. **Copy button.** Add a copy button to the "Current thread ID" field (a Gradio Textbox option, if
   available in the pinned version), so the ID is easy to save before a restart.

## Tests (credential-free, scripted model)
- After a clock move, a live turn's chat contains a separate notice message with the Simulation-notice
  title before the manager's message. The manager's message does not contain the notice text.
- The rebuilt history after reload produces the same message sequence as the live turn.
- The UI clock message is its own message with its title.
- The Chatbot is configured not to group consecutive messages (or your alternative is checked).
- `run_turn` prints `NOTICE:` once after a move, and no notice when the date is unchanged.
- Resume with a valid thread, then Resume with an unknown ID: the first thread stays active, the
  thread-ID field still shows it, the chat stays enabled, and a following message is answered in it.
- With no active conversation, a failed Resume leaves the chat locked.
- All existing tests still pass.

## Docs, log and verify
- Run `.venv\Scripts\python.exe -m pytest -q` and `.venv\Scripts\python.exe generate_notebook.py`,
  then confirm `nbformat.validate` passes and outputs are cleared.
- In `RUN_LOG.md` add the test results and a section "Manual browser check (2026-12-05, gpt-5-mini,
  main project, run by the user)" with these observed results:
  1. Chat locked before Reset/Resume; explanations shown — passed.
  2. Reset (disruption) and an analysis question: tool calls shown, answer from the same graph and
     database (160 units, 20/day, stockout 2026-03-09), no orders — passed.
  3. Page reload kept the conversation — passed.
  4. Advance clock 2 days: status date 2026-03-03 with no model call; the next answer used the new
     date — passed. Issue: the Simulation notice was not shown live, and notices merged into the
     previous bubble (fixed by this prompt).
  5. Restart then Resume: a wrong ID was rejected; the correct ID restored the full conversation; no
     new notice when the clock had not moved — passed. Issue: a failed Resume disconnected the active
     conversation (fixed by this prompt).
  6. No secret fields on the page; asked for the API key, the agent refused, and the key is never in
     the model's context — passed.
- README: describe the two notice bubbles and the Resume behavior. Set Task 1 to "done after the
  manual re-check of the 05c fixes". Until the user confirms, keep it "in progress".
- Save this prompt verbatim as `prompts/05c_ui_fixes_after_manual_check.md`. Append it to `prompt.md`
  as "Prompt 05c (v3)", and mark every changed behavior with `[UPDATED / v3]` and a one-line reason. Do
  not edit earlier prompt text.
- Report: files changed, test results, and the grouping and copy-button solutions used.