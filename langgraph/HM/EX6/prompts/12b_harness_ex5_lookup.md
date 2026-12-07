# Prompt 12b — Integration harness: find EX5 migrations in the repository layout (v11b)

The reference copy EX6/EX5/migrations is git-ignored, so it will not be in the repository. The harness
only accepts EX5_MIGRATIONS_DIR inside EX6, so anyone who clones the repository cannot run the
integration tests, even though EX5's migrations are in the repository at
langgraph/HM/EX5/migrations (../EX5/migrations from EX6). All rules in prompt.md apply; read-only
access to EX5 files.

1. In tests/test_integration.py, resolve the EX5 migrations directory in this order: the
   EX5_MIGRATIONS_DIR env var; EX6/EX5/migrations; ../EX5/migrations (the repository layout). Accept a
   path outside EX6 only if it is exactly the sibling EX5/migrations folder, or the env var. Keep it
   read-only: never write there. Fail with a clear message if none exists. Keep every other safeguard.
2. Remove the temporary migration reference from .pytest_cache if it is no longer needed.
3. Unit test the resolution order with temporary directories (no database).
4. README Tests section: explain the lookup order, and that in the repository the tests use
   langgraph/HM/EX5/migrations automatically; EX6/EX5 is an optional, ignored local copy.
5. The local reference copy EX6/EX5/migrations was restored by the user (identical to
   langgraph/HM/EX5/migrations). Run the unit tests and the integration suite once against TEST.
6. RUN_LOG: record that the user deleted the original EX6/EX5 copy to save space, restored only
   migrations/, and the harness fix.
7. README/RUN_LOG: the long-idle reconnect check in the browser was not performed by the user's
   decision; the pooled reconnect is covered by unit and TEST integration tests only.
8. Save this prompt as prompts/12b_harness_ex5_lookup.md, and append it to prompt.md as
   "Prompt 12b (v11b)".
