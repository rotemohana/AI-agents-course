# LangSmith trace answers

All three traces are from the first notebook run (prompt v1, before the v3 changes), in the LangSmith project `library-scout`.

## A. A full review

Public LangSmith Share link: https://smith.langchain.com/public/4e3a5c6c-f115-49b0-85e5-dff8a1706d25/r/01a274fa-b4a1-7597-9154-7f2a3f115510

### Which tools were called, from which server, and in what order? Did any run in parallel? Which step was the slowest, and how long did it take? How many tokens did the whole run use, and what did it cost?

Answer:
Input: `Review langchain-ai/langgraph.` The graph looped 4 times through `agent → tools` before the final answer (6 tool calls: 1 DeepWiki, 5 Tavily):

| # | Step | Tools (server) | Duration |
|---|---|---|---|
| 1 | agent (ChatOpenAI) | – | 3.94 s |
| 2 | tools | `ask_wiki_question` (DeepWiki) 13.18 s, `tavily_search` (Tavily) 5.17 s, `tavily_search` (Tavily) 5.18 s | 13.18 s |
| 3 | agent (ChatOpenAI) | – | 4.37 s |
| 4 | tools | `tavily_search` (Tavily) 4.13 s, `tavily_search` (Tavily) 4.71 s | 4.72 s |
| 5 | agent (ChatOpenAI) | – | 2.28 s |
| 6 | tools | `tavily_extract` (Tavily) 3.90 s | 3.90 s |
| 7 | agent (ChatOpenAI, final review) | – | 7.00 s |

Parallel: yes. In step 2 the model requested three tools in one AI message (`ask_wiki_question` + two `tavily_search`), and in the waterfall they start together; the `tools` step lasts as long as the slowest of them (13.18 s), not their sum (23.5 s). Step 4 also ran two `tavily_search` calls in parallel (4.72 s instead of 8.84 s).
Slowest step: the DeepWiki call `ask_wiki_question`, 13.18 s (about a third of the run). The slowest model call was the last ChatOpenAI call that wrote the review, 6.99 s.
Whole run: 39.43 s, 41.86K tokens, $0.0031.

## B. A follow-up question

Public LangSmith Share link: https://smith.langchain.com/public/67da3426-3b10-4418-8dea-defa753ab816/r/01a274fb-4ead-7166-ad08-0ba5851d26b4

### What did the model receive as input in its first call of this run? Where in LangSmith can you see that this run and the review before it belong to the same conversation?

Answer:
In its first call the model received the system message (rules + today's date), then the whole previous conversation loaded from the checkpointer: the user's review request, the AI message with the tool calls, all the tool results (ToolMessages) and the final review, and only then the new question "And how does it compare to CrewAI?". That is why it could answer the follow-up without being told again what "it" is. It is also visible in the numbers: the follow-up run used 85.42K tokens, about twice the review (41.86K), because every model call in it re-sends the whole earlier conversation, including the long tool results. The model did not need tools to understand the question, only to learn about CrewAI: the trace shows 4 model calls and 5 tool calls (`tavily_search` to find the CrewAI repository, then `ask_wiki_question` + 2 `tavily_search` in parallel, then `tavily_extract`), 32.69 s in total.
Both runs carry the same `thread_id` (`review-langgraph`) in their metadata. In LangSmith, the **Threads** tab of the project groups them as one conversation: thread `review-langgraph` is the only thread with **2 turns** (first input "Review langchain-ai/langgraph.", last output the CrewAI comparison, 16:35:17 → 16:35:56), while each of the other five test threads has 1 turn. The metadata of each trace also shows `thread_id: review-langgraph`.

## C. A private or nonexistent repository

Public LangSmith Share link: https://smith.langchain.com/public/007e03b7-8a4d-4b0f-9870-48da290e67df/r/01a274fc-c5f0-723f-9dce-d4a9a5389e82

### What did the tool return? Is that step marked as an error in LangSmith? Explain why or why not. What did the model do next?

Answer:
DeepWiki did not raise an error; both tools returned normal text content: `read_wiki_structure` → "Error fetching wiki for pita-labs/internal-billing-service: Repository not found…", and `ask_wiki_question` → "Error processing question: Repository not found…". The steps are not marked as errors in LangSmith (green): LangSmith marks a run as an error only when an exception is raised. The MCP server returned the failure as a regular tool result, so ToolNode passed it to the model as an ordinary ToolMessage. Only the model "understands" it is a failure. In the same turn the model had also called `tavily_search` twice (in parallel); those returned unrelated billing repositories and CVEs. The model then ignored the Tavily results and answered that it cannot see the repository and does not know, with no verdict.

## D. Your improvement

### Describe one change you made to your prompt because of something you saw in a trace, not in the final answer.

Answer:
In the trace of the private-repo run (C) I saw that the model's first AI message contained all four tool calls at once (2 DeepWiki + 2 Tavily, run in parallel), before any DeepWiki result came back. The final answer only listed the calls, so it looked as if the model "kept searching after a failure"; the trace showed it never waited. Two advanced Tavily searches (10 results each) returned unrelated repositories and were fed back as input tokens for nothing, and they could have led to a confident wrong review. Change (prompt v3): the system prompt now requires calling DeepWiki alone first; Tavily may be called only after DeepWiki confirms the repository exists; if DeepWiki reports "not found / not indexed / private", stop and answer "I can't see it". I also set `search_depth` to `basic`.
Result after the change (second notebook run, prompt v3): the same test made a single tool call, `read_wiki_structure` (DeepWiki), got "Repository not found", made no Tavily calls, and answered that it cannot see the repository, with no verdict (4 tool calls before → 1 after).
