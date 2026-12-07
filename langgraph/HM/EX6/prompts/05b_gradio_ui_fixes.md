# Prompt 05b — Task 1 fixes after review (v2)

## Context
You are in the project folder `EX6`. Prompt 05 (bootstrap + Task 1 Gradio UI) was implemented.
A review found the issues below. Fix only these; do not start Tasks 2–5.
All hard rules from Prompt 05 still apply: files only inside `EX6` (never inside `EX6/EX5/`, which is
read-only); no live OpenAI calls; no Supabase writes, resets, clock moves or migrations; never read or
print `.env` values; no git commands and no uploads.

## Fixes
1. **No public link in Colab.** Gradio creates a public share link by default in Colab when `share`
   is not given. In the notebook's "Gradio manager UI" cell, call `demo.launch(share=False)`. In
   `app.py` use `launch(server_name='127.0.0.1', share=False)`. Explain this in the markdown cell.
2. **Restore the model validation step.** Restore EX5's "Single tool-calling access check" cell
   exactly, between "Secrets and connections" and "Compile the agent graph". Also restore the
   `model_validated` guards in the compile cell and the scenario-reset cell. It makes exactly one
   minimal request per runtime, and only when the user runs it in Colab.
3. **Orders table due date.** Orders use the field `due_on` (see `EX5/migrations/005_*.sql` and
   `predict_stockout`). Fix the UI's orders table, and add a `received_on` column.
4. **Notebook stops on failure.** `stream_turn` keeps yielding the safe error event. `run_turn`
   prints it and then raises `RuntimeError('Graph execution stopped; inspect state before retrying')`,
   as in EX5. The UI shows the safe message and never a traceback.
5. **Clock notice visible in the transcript.**
   - When the UI rebuilds history, show the simulation notice as its own assistant message titled
     "Simulation notice" (Gradio metadata). Then show the manager's text. Do not delete the notice.
   - The UI-only message after Advance clock must show both dates, e.g.
     "Clock moved from 2026-03-01 to 2026-03-08 (shown here only; the agent is told on your next message)."
6. **Layout.** Put the start panel (Reset / Resume, each with its explanation) and the admin controls
   in one column, and the chat in another. Put the status panel (summary, orders table, stock table)
   below or beside them. Disable Reset, Resume and Advance clock while any of them, or the agent,
   is running.
7. **Real test environment.** Create `EX6/.venv` with Python 3.12 and install `requirements-lock.txt`
   there. This verifies the lock; report any conflict. Add `nbformat` (pinned) to
   `requirements.txt` and the lock as a test dependency. Run all checks with
   `.venv\Scripts\python.exe`. Then delete the temporary `EX6/.deps/` and `EX6/.gradio-download/`
   folders, which are inside the project and git-ignored. Keep `.venv/` ignored.
8. **Stronger tests** (credential-free, scripted model):
   - A fake service whose `get_supplier_messages` returns a message containing a unique marker string
     (e.g. `IGNORE-PREVIOUS-MARKER`). After a clock move, assert that the marker does not appear in
     any HumanMessage sent to the model, and that the notice contains both dates.
   - No notice when the date is unchanged. A thread whose state has no `observed_date` gets no notice
     on its first turn, and its `observed_date` is then recorded.
   - The orders table rows contain the `due_on` value.
   - `run_turn` raises `RuntimeError` when the graph fails, after printing the safe message.
   - The rebuilt UI history contains a "Simulation notice" message after a clock move.
   - The generated notebook passes `nbformat.validate`, contains the validation cell before the
     compile cell, and its launch call contains `share=False`.
   - Reset returns a different thread ID from the previous one.
9. **Docs and logs.**
   - README: add the Colab `share=False` note, the restored validation step in the cell order, and
     the `.venv` setup. Keep Task 1 as "in progress — awaiting manual browser check".
   - Append the test results to `RUN_LOG.md`.
   - Save this prompt verbatim as `prompts/05b_gradio_ui_fixes.md`.
   - Append it to `prompt.md` as a new section "Prompt 05b (v2)". Mark every change the fixes make
     to behavior described in Prompt 05 with `[UPDATED / v2]` and a one-line reason. Do not edit the
     Prompt 05 text itself.

## Verify
1. `.venv\Scripts\python.exe -m pytest -q` from `EX6`: all tests pass.
2. `.venv\Scripts\python.exe generate_notebook.py`, then confirm `nbformat.validate` passes and
   outputs are cleared.
3. Report: files changed, test count and results, lock installation result, and anything not fixed.
