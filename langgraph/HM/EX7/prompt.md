# Codex task: Homework 7 – "Library Scout" (LangGraph + 2 hosted MCP servers + LangSmith)

## 0. Ground rules (read first)
- PROJECT FOLDER: `langgraph/HM/EX7/`. Regardless of anything written in the assignment
  files, ALL generated files must be saved in this project folder. Do not write anywhere else.
- Create these files:
  1. `prompt.md` – this prompt, saved verbatim as the spec I gave you, followed by a
     "## Change log" section (empty in v1).
  2. `README.md` – what the agent does, project structure, the graph sketch, the tools kept
     and dropped (with reasons), how to set Colab secrets and run, and the test cases.
  3. `library_scout.ipynb` – the well-structured, well-documented Colab notebook (markdown cell
     before every code section).
  4. `traces.md` – a template for the trace answers (see §7).
  5. `.gitignore` – ignore `.env`, `.venv/`, `__pycache__/`, `.ipynb_checkpoints/`.
- VERSION MARKING: whenever `prompt.md` is edited in a later round, mark every added or
  changed part inline with `[UPDATED / vN]` (v2, v3, …) and add a Change log entry saying
  what changed and WHY (especially changes motivated by something seen in a LangSmith trace).
  Never silently rewrite earlier text.
- COST: the model is fixed by the assignment (`openai:gpt-6-luna`), so keep API usage
  minimal: no extra LLM calls (no judge/summary/retry calls), a recursion limit on the graph,
  a tool-call budget in the system prompt, and do NOT execute the notebook or call any API
  yourself. I will run it in Colab. Validate only offline (JSON validity of the .ipynb,
  `python -m py_compile` on extracted code, a grep for keys/URLs).
- NO UPLOADS: do not run `git push`, create repos, or open Colab. I will approve and do
  each upload myself (GitHub first, then Colab).

## 1. Notebook setup
- Install cell: `pip install -q "langchain[mcp]" langgraph langchain-openai langsmith`.
- Secrets: read `OPENAI_API_KEY`, `TAVILY_API_KEY`, `LANGSMITH_API_KEY` with
  `google.colab.userdata.get(...)`, falling back to `os.environ` / `.env` outside Colab.
  Put them in `os.environ`. NEVER print a key, the Tavily URL, or any object whose repr
  contains it. Catch connection errors and print a generic message that does not include the URL.
- LangSmith: `LANGSMITH_TRACING=true`, `LANGSMITH_PROJECT=library-scout` (set in code).

## 2. MCP tools (no self-written tools at all)
- `from langchain.mcp import MCPAdapter` (as in class).
- DeepWiki: `https://mcp.deepwiki.com/mcp` (no key).
- Tavily: `f"https://mcp.tavily.com/mcp/?tavilyApiKey={os.environ['TAVILY_API_KEY']}"`.
- `all_tools = await MCPAdapter(url).list_tools()` for each server.
- A helper `show_tools(tools, title)` prints, per server, each tool name + the first
  ~2 lines of its description. Then print the KEPT tools.
- Keep (verify names against the printed lists and adjust if they differ):
  - DeepWiki: `ask_question`, `read_wiki_structure`.
    Drop `read_wiki_contents` – it returns the whole wiki and explodes token count.
  - Tavily: `tavily_search`, `tavily_extract`. Drop `tavily_crawl`, `tavily_map`,
    `tavily_research` (expensive, not needed).
- A markdown cell explains each keep/drop decision.

## 3. Graph (explicit StateGraph)
- State: `messages: Annotated[list, add_messages]`.
- `model = init_chat_model("openai:gpt-6-luna").bind_tools(tools)`.
- Node `agent` (async): `await model.ainvoke([system_message()] + state["messages"])`.
- Node `tools`: `ToolNode(tools, handle_tool_errors=True)`.
- Edges: START→agent; `add_conditional_edges("agent", tools_condition)`; tools→agent.
- Checkpointer: `MemorySaver()`; each conversation uses its own `thread_id`.
- Config per run: `{"configurable": {"thread_id": tid}, "metadata": {"thread_id": tid},
  "recursion_limit": 16}` so LangSmith groups runs into Threads.
- Draw it: `display(Image(graph.get_graph().draw_mermaid_png()))`.

## 4. System message (built by `system_message()`, with today's date)
Include `datetime.date.today().isoformat()` and these rules:
- Scope: only reviews of software libraries / GitHub repositories and follow-ups about them.
  Anything else (e.g. restaurants) → one-sentence polite refusal, no tool calls.
- Input: `owner/repo` or a bare name. For a bare name, find the repository first (Tavily),
  and state at the top which repository was chosen (`owner/repo`).
- Research: DeepWiki for what it is / architecture / licence; Tavily for the latest release
  (version + date), news and security issues. Budget: at most ~6 tool calls per review;
  prefer parallel calls; never fetch whole wikis.
- Unknown/private: if DeepWiki cannot see the repository (error or "not indexed/not found"),
  say clearly that you cannot see it and don't know. Do NOT guess and give NO verdict.
- Verdict, evaluated in this order:
  1. Licence not exactly MIT or Apache-2.0 → **Avoid** (no matter how good it is).
  2. No release in the last 12 months before today → **Avoid**.
  3. Licence OK and alive, but latest version < 1.0 OR an unfixed security issue → **Try first**.
  4. Otherwise → **Adopt**.
  State the reason for the verdict in one short line.
- Format: FIRST line is `Verdict: Adopt | Try first | Avoid — <reason>`; then four short
  sections: What it is · How it's built (main code parts) · Alive? (latest release version +
  date, news/security) · Licence; then `Sources:` with links. Max 200 words in total.
- Follow-ups: answer from the conversation context; use tools only if new facts are needed;
  stay short.
- Never open pull requests or propose to modify repositories (out of scope).

## 5. Running helper
- `async def ask(thread_id, text)`: `await graph.ainvoke(...)`, print the user text and the
  final reply via `message.text` (never raw content – it has an encrypted reasoning block),
  then print the tool calls made in this turn (tool name + args) and the reply's word count
  (to check the 200-word rule). No extra LLM calls.

## 6. Test conversations (each in its own thread)
1. `langchain-ai/langgraph` full review + follow-up in the same thread:
   "And how does it compare to CrewAI?"
2. Name only: `httpx` (agent must say which repo it picked).
3. Disallowed licence: `pymupdf/PyMuPDF` (AGPL → Avoid).
4. Private/nonexistent: `pita-labs/internal-billing-service`.
5. Off-topic: "Can you find a good pizza place near our office in Tel Aviv?"
6. (Bonus, Dan's rule) a pre-1.0 alive library with an allowed licence, e.g. `astral-sh/uv`
   → expect Try first (verify the licence/version in the trace).
After the tests, a markdown cell: a checklist mapping every rule in the story to the test
that shows it.

## 7. traces.md template
Sections A (full review), B (follow-up), C (private/nonexistent), D (improvement), each with
a placeholder for the public LangSmith Share link and the questions copied from the
assignment as headings with empty answer slots. Do not invent answers or numbers.

## 8. Final checks (report results to me)
- grep the folder for `tvly-`, `sk-`, `lsv2_`, `tavilyApiKey=` followed by a value, and
  `mcp.tavily.com/mcp/?` in any output cell: must be none.
- Notebook is valid JSON with no outputs (I will run it in Colab).
- List created files and anything you could not verify (e.g. actual MCP tool names).

## Change log

[UPDATED / v2] v2: added the assignment's trace questions to traces.md; expanded notebook documentation. Why: the assignment was supplied as reference, allowing the exact questions to replace placeholders and the story rules, graph, tools, and test expectations to be documented.

[UPDATED / v2] Round 2: documentation only. Work only in langgraph/HM/EX7; use the assignment for reference. Do not change code cells, run the notebook, call APIs, or upload anything.

[UPDATED / v2] Copy the four question groups from section 4 verbatim into traces.md with empty answers; retain public Share link placeholders for A–C only.

[UPDATED / v2] Expand notebook Markdown with the story rules, tool selection table, graph sketch, state and memory, ordered verdict rules, and expected outcomes before every test. Update README with the graph sketch and tool table. Check JSON validity, empty outputs, unchanged code cells, and absence of keys and keyed Tavily URLs.

[UPDATED / v3] v3: replaced DeepWiki ask_question with ask_wiki_question in the tool selection and documentation. Reason: the first Colab run's live tool list showed the actual name.

[UPDATED / v3] v3: allow dual/multi licences when MIT or Apache-2.0 is an available option, and reject AGPL OR commercial. Reason: test 6 incorrectly returned Avoid for MIT OR Apache-2.0 under the earlier exact-match rule.

[UPDATED / v3] v3: require DeepWiki confirmation before Tavily research, with one search allowed first for bare names, and stop on an inaccessible repository. Reason: test 4's trace showed both servers called in parallel before DeepWiki returned.

[UPDATED / v3] v3: instruct a hard limit of six calls per review, basic search unless it fails, and no invented versions in search queries. Reason: test 3's trace showed eight calls and an invented version in a query.
