# Library Scout

A LangGraph agent reviews GitHub libraries using hosted DeepWiki and Tavily MCP tools and traces runs in LangSmith. Conversation history persists in memory during the runtime.

## Files and graph

The notebook contains implementation and tests; prompt.md records the specification; traces.md holds the three public LangSmith trace links and the answers to questions A–D. The graph is `START → agent → tools_condition → tools → agent … → END`: the condition routes to tools when requested, otherwise to END. State holds messages only. MemorySaver and a shared thread_id preserve context for follow-ups; separate thread IDs isolate conversations in the runtime. Each run has a recursion limit of 16.

## Verdict rules

A licence is allowed if MIT or Apache-2.0 is an available option, including a dual/multi licence such as MIT OR Apache-2.0. AGPL OR commercial is not allowed. If DeepWiki cannot see a repository, the agent gives no verdict. Otherwise, a disallowed licence or no release in 12 months means Avoid; an allowed, recently released project that is pre-1.0 or has an unfixed security issue is Try first; otherwise it is Adopt.

## Tools

| Server | Tool | Kept/dropped | Reason |
| --- | --- | --- | --- |
| DeepWiki | ask_wiki_question | Kept | Targeted repository questions. |
| DeepWiki | read_wiki_structure | Kept | Inspect main architecture and structure. |
| DeepWiki | read_wiki_contents | Dropped | Fetches an entire wiki and can consume too many tokens. |
| Tavily | tavily_search | Kept | Find recent releases, news and security information. |
| Tavily | tavily_extract | Kept | Read targeted source pages. |
| Tavily | tavily_crawl | Dropped | Broad crawling is unnecessary and potentially expensive. |
| Tavily | tavily_map | Dropped | Site mapping is unnecessary for targeted reviews. |
| Tavily | tavily_research | Dropped | Research is unnecessary and potentially expensive. |

The notebook lists discovered tools and stops if expected names differ. Inspect and adjust them if needed. No custom tools are defined.

## Run

Upload the notebook to Colab. Add OPENAI_API_KEY, TAVILY_API_KEY, and LANGSMITH_API_KEY in Colab Secrets and grant notebook access; run cells in order. Outside Colab, set environment variables or use a local .env with simple KEY=value lines. Tracing uses project library-scout. Runs use paid APIs; restarting the runtime clears conversation memory.

## Tests

1. langchain-ai/langgraph and a CrewAI follow-up in the same thread.
2. httpx: discover and identify the repository.
3. pymupdf/PyMuPDF: verify its licence and the Avoid rule.
4. pita-labs/internal-billing-service: inaccessible repository and no verdict.
5. Pizza request: refuse without tool calls.
6. astral-sh/uv: expect Try first only if its current licence, version and release date still qualify.

Inspect LangSmith traces and complete traces.md. Review traces before sharing public links.

## Results and known limitations

Results of the final run (prompt v3): every test follows the story's rules. Each review starts with its verdict and stays under 200 words. httpx and PyMuPDF are Avoid (licence), uv is Try first (pre-1.0, dual MIT/Apache-2.0 licence accepted), the private repository gets "I can't see it" with a single DeepWiki call and no verdict, and the pizza request is refused with no tool calls.

- **Tool-call budget is not enforced.** The limit of 6 tool calls per review is an instruction in the system prompt, not a check in the graph. In the final run it held for langgraph (6) and PyMuPDF (6) but not for httpx (8) or uv (9). The cap is a cost rule of ours, not one of Maya's rules, so the reviews are still correct. A reliable fix belongs in the harness: count the tool calls since the last user message in the `agent` node and, after 6, call the model without tools so it must answer.
- **Verdicts depend on live search results.** langgraph was Try first in the first run (an advisory with no confirmed fix) and Adopt in the final run (newer release 1.3.2, no unfixed issue found). Both follow the rules for the facts found at the time.
- **Memory lasts for the runtime only.** MemorySaver keeps threads in memory; restarting the Colab runtime clears them.
