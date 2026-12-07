# Prompt 12 — Final documentation, verification and hand-in checklist (v11)

## Context
You are in the project folder `EX6`. All five tasks are implemented. Migrations 008–011 are applied to
TEST and main. Recorded run 3 succeeded. This prompt records run 3, finalizes the documentation and
verifies the project before the user uploads it (she uploads herself, after her own approval).
All rules in `prompt.md` apply. No SQL, migration or behavior changes. Do not run git or upload anything.

## Part A — Recorded run 3 (the hand-in run)
Export: `exports/2026-12-07_budget_seed4_e59ad9b2.md` (budget, seed 4, gpt-5-mini).
Observed:
1. A West PAPER order of 300 was sent on 1 March (due 4 March, $1,700).
2. The clock moved 2 days (PAPER 40 sold, CHAIRS 2 unmet), and one new message arrived: West, 2 March,
   "PAPER is delayed; lead time is 16 days." (id 376).
3. The agent called predict_stockout with order_delays (effective 17 March) → stockout 9 March.
4. It called get_supplier_options with the West override → North due 5 March, West 19 March.
5. It cancelled b915f1f1 with message 376 and an exact quote, and called log_decision.
6. It created and sent a replacement from North: 300 at $5.00, total $1,520, due 5 March, key
   `budget:North Supply`, and called log_decision.

Minor issues:
- After cancelling, it called plan_orders with order_delays for the cancelled order. The tool
  rejected it ("Rejected before any write…"); the agent continued without addressing it, and later
  wrote that the evidence was passed to plan_orders.
- It stated "Projected stockout has been avoided" without re-running predict_stockout (it offered
  to run it afterwards).

In `scenarios.md`: fill in "Recorded run 3" with these facts and the export link, and mark **run 3 as
the hand-in run** for Tasks 2, 3 and 5. Keep attempt 0 and runs 1–2 as the documented iteration:
- attempt 0: literal key bug, fixed in 11b
- run 1: the tool gap for delayed existing orders, fixed in 11c
- run 2: cancelled correctly but re-ordered from the delayed supplier, fixed in 11d
- run 3: success, with the minor issues above

Add a short "What the iteration shows" paragraph: code-level checks vs instructions, and
evidence vs simulated reality.

## Part B — README (final, clean, complete; keep it readable)
Structure:
1. **Purpose:** EX6 extends homework 5's inventory agent. EX5's migrations 001–007, tests and reports
   stay in `langgraph/HM/EX5/`. The local `EX5/` reference copy is git-ignored.
2. **Project structure** (actual files).
3. **Setup:** Python 3.12 `.venv`, `requirements-lock.txt`, `.env` variable names from `.env.example`
   (including `OPENAI_REASONING_EFFORT`, `AGENT_TURN_TIMEOUT_SECONDS`, `AGENT_RECURSION_LIMIT`,
   `PLANNING_WINDOW_DAYS`, `STARTUP_TOOL_CHECK` if present), and Colab Secrets.
4. **Running:** the local UI (`python app.py`), the notebook (generate, then the cell order including
   the UI cell with `share=False`), and the upload order (GitHub first, then Colab), only after the
   user's explicit approval for each upload. Colab URL pattern with placeholders, for path
   `langgraph/HM/EX6/inventory_agent.ipynb`.
5. **Using the UI:**
   - Reset vs Resume, the message seed, Advance clock, the notices
   - progress, Stop and the limits, the turn summary
   - export (manual only; exports are committed by choice)
6. **Tasks 1–5:** one section each, with what was built, how it was verified (automated and manual,
   with dates), the status "Done", and short answers to **every** "Think about" question in the
   assignment:
   - Task 1: why reset and clock are person-only; what the page shows while tools run.
   - Task 2: censored demand after a stockout (the 19.78 vs 20/day example, and about 17.6/day after
     11 zero-sale days); whether 15 March is the right horizon (the rolling horizon in Task 4).
   - Task 3: the cost of a false delay message, and who should verify supplier claims; why a seed in
     a course exercise, and whether production should have one.
   - Task 4: which mistake costs more (under-protection); how uncoverable days are reported; the
     lead-window rule's limitation.
   - Task 5: autonomous vs human-in-the-loop cancellation; why code checks cannot catch every bad
     override (record-change and conflict quotes pass validation).
7. **Deviations from the assignment's numbers:**
   - PAPER is a flat 20/day in this seed (20 unmet instead of 22).
   - The disruption regression is 511 reams / $2,881.60 instead of 520 / $2,937, because this
     planner allows single reams and its EOQ candidate is 511.
   - The names of the files and functions differ from the assignment's reference solution (mapping
     table: assignment name → this project).
8. **Migrations table:** 008–011, with main-project versions, and notes on how TEST was applied.
9. **Seeds:** 42 default, 332 edge cases (all 14 kinds), 3 PAPER delay by 4 March, 4 cancel-demo.
10. **Known limitations and observed agent failures**, briefly, linking to RUN_LOG and scenarios.md.
11. **Tests:** the commands (unit; integration with `RUN_TEST_DATABASE=1` against TEST only), and the
    latest counts.
12. **Hand-in checklist** mapping each assignment hand-in item to files: repository link
    (placeholder), migrations, tools, tests, regenerated notebook, `prompts/05…`, `scenarios.md`.

## Part C — prompt.md and prompts/
- Check that `prompts/` contains every prompt used (05, 05b, 05c, 06, 06b, 07, 07b, 08, 09, 10, 11,
  11b, 11c, 11d, 12) and that `prompt.md` contains all of them in order, with the
  `[UPDATED / vN]` markers.
- Add a short index at the top of `prompt.md` (prompt → task → version), and the follow-up messages
  sent between prompts if they are not already recorded (e.g. the v4b dotenv change, the v5b runner
  design, the v5c notebook output correction), marked as such.
- Save this prompt as `prompts/12_final_docs_and_checks.md`, and append it as "Prompt 12 (v11)".

## Part D — Final verification (report each result)
1. Run the full unit suite, and the integration suite once against TEST. Record the counts in RUN_LOG.
2. Regenerate the notebook. Run `nbformat.validate`; outputs must be cleared; it must contain the UI
   cell with `share=False`, the single tool-calling check, and 14 tools.
3. Secret scan of every file that would be committed (everything in EX6 except ignored paths): no API
   keys (e.g. `sk-`), JWTs (`eyJ`), passwords, `postgres://` / `postgresql://` URLs with credentials,
   or `.env` content. List any project refs found, and state that they are identifiers, not secrets.
4. `.gitignore`:
   - ignored: `EX5/`, `.env`, `.env.*` (except `.env.example`), `.venv/`, caches and
     `__pycache__`
   - not ignored: `exports/`, `scenarios.md`, `prompts/`, `migrations/`
   - check with `git check-ignore -v` only if git is usable in your sandbox; otherwise reason from
     the rules, and say so.
5. Confirm that nothing outside `EX6` (and nothing inside `EX6/EX5/`) was changed by you.
6. Produce the **list of files to commit**, relative to `EX6`, grouped (code, migrations, tests,
   notebook, docs, prompts, exports). Flag anything unexpected: large files, temporary files,
   duplicate exports the user may want to keep or delete (`exports/` has four files: attempt 0, runs
   1–3; recommend keeping all four as the documented iteration).
7. State what remains manual: the long-idle reconnect check in the browser (pending), and the
   uploads (GitHub, then Colab) after the user's approval.