"""Generate the self-contained Colab notebook from the canonical Python sources."""
from __future__ import annotations
import ast
import json
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def source(path: str) -> str:
    text = (ROOT / path).read_text(encoding='utf-8')
    # The notebook contains these modules inline; it imports no project-local package.
    return (text.replace('from .service import InventoryService, ToolInputError\n', '')
            .replace('from .service import ToolInputError, ToolWriteError\n', '')
            .replace('from .service import InventoryService\n', '')
            .replace('from .service import planning_horizon\n', '')
            .replace('from .graph import new_scenario, start_turn, turn_timeout, checkpoint_state, log_failure\n', '')
            .replace('from .scenarios import SCENARIOS\n', ''))


def build() -> dict:
    cells = []
    def pair(markdown: str, code: str):
        ast.parse(code) if not code.startswith('%') else None
        for kind, text in (('markdown',markdown),('code',code)):
            cell = {'cell_type':kind,'id':str(uuid.uuid5(uuid.NAMESPACE_URL, kind + str(len(cells)) + text))[:8],
                    'metadata':{},'source':text.splitlines(keepends=True)}
            if kind == 'code': cell.update({'execution_count':None,'outputs':[]})
            cells.append(cell)

    lock = (ROOT/'requirements-lock.txt').read_text(encoding='utf-8-sig').splitlines()
    packages = [s for s in lock if s and not s.startswith('#')]
    pair('# Inventory agent — Colab\n\nThis notebook contains the complete source for a single LangGraph inventory agent. Each section explains its role. Run scenarios only after the required upload and execution approvals.',
         '%pip install -q ' + ' '.join(packages))
    pair('## Checkpoint deserialization safety\n\nEnable strict checkpoint decoding before importing LangGraph so stored state is deserialized with restricted types.', "import os\nos.environ['LANGGRAPH_STRICT_MSGPACK'] = 'true'\n")
    pair('## Deterministic calculations and service\n\nThe service uses Decimal arithmetic and narrow database RPCs. The model never receives a client key or arbitrary SQL.', source('inventory_agent/service.py'))
    pair('## Typed tools\n\nStructuredTool schemas constrain agent actions. Reset, clock advancement, and receipt are intentionally not model tools.', source('inventory_agent/tools.py'))
    pair('## Agent loop and checkpointing\n\nMessagesState carries the conversation through the agent and ToolNode. The checkpoint connection persists it under an explicit thread ID.', source('inventory_agent/graph.py'))
    pair('## Scenario requests, checks, and discussion\n\nThe scenario definitions distinguish observable checks from interpretive review. Expected results are never recorded as observed results.', source('inventory_agent/scenarios.py'))
    pair('## Administrative rollback demonstrations\n\nThis fixed, notebook-only code demonstrates database enforcement and simulated transitions inside a rolled-back transaction. It is never exposed to the model.', source('inventory_agent/demo_checks.py'))
    pair('## Gradio UI source', source('inventory_agent/ui.py'))
    pair('## Secrets and connections\n\nRead the five named Colab Secrets without displaying them. The database connection stays alive for this graph session; its pre-applied migration version is checked without upgrading.', '''from google.colab import userdata
from supabase import create_client, ClientOptions
from langchain_openai import ChatOpenAI
import os

_api_key = userdata.get('OPENAI_API_KEY')
_model_name = userdata.get('OPENAI_MODEL')
_supabase_url = userdata.get('SUPABASE_URL')
_supabase_key = userdata.get('SUPABASE_KEY')
_db_uri = userdata.get('SUPABASE_DB_URI')
if not all((_api_key, _model_name, _supabase_url, _supabase_key, _db_uri)):
    raise RuntimeError('All five named Colab Secrets are required')
service = InventoryService(create_client(_supabase_url, _supabase_key, options=ClientOptions(postgrest_client_timeout=30)))
checkpoint_connection, saver = open_checkpoint(_db_uri, _supabase_url)
tools = model_tools(service)
model = ChatOpenAI(model=_model_name, api_key=_api_key, **model_options(_model_name))
print('Connections initialized; checkpoint version verified.')
''')
    pair('## Single tool-calling access check\n\nThis cell makes exactly one minimal model request, with no retries. Run it before scenarios; it fails clearly if the configured model cannot call tools.', '''from langchain_core.tools import tool
@tool
def verify_tool_access() -> str:
    """A no-side-effect tool used to verify model tool-calling support."""
    return 'ok'
probe = ChatOpenAI(model=_model_name, api_key=_api_key, timeout=30, max_retries=0)
model_validated = False
try:
    result = probe.bind_tools([verify_tool_access], tool_choice='verify_tool_access').invoke('Call verify_tool_access once.')
    if len(result.tool_calls) != 1 or result.tool_calls[0]['name'] != 'verify_tool_access':
        raise ValueError('No valid tool call returned')
except Exception:
    raise RuntimeError('Model access or tool calling could not be verified; check the configured model and secret privately.') from None
model_validated = True
print('Model tool calling verified with one request.')
''')
    pair('## Compile the agent graph\n\nOne graph binds all 14 model-facing tools. System instructions prohibit order writes for analysis-only requests; the database independently enforces caps and budget.', '''if not globals().get('model_validated', False):
    raise RuntimeError('Run the model-validation cell first')
graph = build_graph(model, tools, saver)
print('Graph ready with 14 tools.')
''')
    pair('## Gradio manager UI\n\nLaunch inline with share=False to prevent a public share link in Colab. The UI-only Export conversation button writes a chosen transcript for download; the agent has a cancel_purchase_order tool.', "demo = build_ui(graph, service, _model_name)\ndemo.launch(share=False)\n")
    pair('## Scenario selection overview\n\nEvery live scenario is OUTSTANDING until you run it. Use one notebook against the project at a time and run each scenario once unless a rerun is requested.', '''for name in SCENARIOS:
    print(name, ': OUTSTANDING until observed')
print('Fixture note: the pen SKU is PENS; PEN-BLU is not present in the applied fixtures.')
''')
    pair('## Explicit scenario reset\n\nA reset starts a new simulated run and a new thread. Set MESSAGE_SEED to reproduce supplier messages; select a scenario explicitly before running this cell.', '''if not globals().get('model_validated', False):
    raise RuntimeError('Run the model-validation cell successfully before resetting a scenario')
SCENARIO = None  # Set explicitly to one of the five keys above.
if SCENARIO not in SCENARIOS:
    raise ValueError('Choose SCENARIO explicitly before resetting')
MESSAGE_SEED = 42
context = new_scenario(service, SCENARIO, MESSAGE_SEED)
thread_id = context['thread_id']
''')
    pair('## Run the selected request\n\nThe agent loop displays each message, tool call and result. The single graph exposes all 14 tools for analysis and replenishment requests.', '''run_turn(graph, service, thread_id, SCENARIOS[SCENARIO]['request'], context)
''')
    pair('## Follow up in the same thread\n\nAfter a runtime restart, recreate the connection and graph, then provide the original thread ID to restore its state. The same graph is used for analysis and replenishment.', '''THREAD_ID_TO_RESTORE = ''  # Set only when resuming a thread after a runtime restart.
FOLLOW_UP = ''
if FOLLOW_UP.strip():
    selected_thread = THREAD_ID_TO_RESTORE or globals().get('thread_id')
    if not selected_thread: raise ValueError('Provide the original thread ID')
    run_turn(graph, service, selected_thread, FOLLOW_UP)
else:
    print('No follow-up requested.')
''')
    pair('## Copy-ready outcome check\n\nRun this before the next reset. It prints the ordered tool trace, orders and costs, initial/current stock, reserved budget, and decision logs, including the database audit when available.', '''import json
selected_thread = globals().get('THREAD_ID_TO_RESTORE') or globals().get('thread_id')
if not selected_thread: raise ValueError('Provide the original thread ID')
summary = thread_summary(graph, service, selected_thread, _model_name)
print(json.dumps(summary, indent=2, default=str))
print('Acceptance checks (REVIEW means human assessment is still needed):')
for check in scenario_checks(summary, service):
    print(check['result'] + ': ' + check['check'])
print('Discussion questions:')
for question in SCENARIOS[summary['scenario']]['discussion']:
    print('-', question)
''')
    pair('## Optional historical audit\n\nThis service-role-only notebook utility is not a model tool. It retrieves historical orders and decisions for the selected run.', '''AUDIT_RUN_ID = ''
if AUDIT_RUN_ID:
    try:
        print(json.dumps(audit_run(service, AUDIT_RUN_ID), indent=2, default=str))
    except Exception:
        print('Audit unavailable; verify the connection and applied migration privately.')
else:
    print('No historical run selected.')
''')
    pair('## Explicit clock advancement, sales and receipt\n\nThese administrative controls are separate from the agent. Advancing from A to B sells days A through B−1 and receives due orders before each day’s sales; B has not been sold yet.', '''DAYS_FORWARD = 0
if DAYS_FORWARD > 0:
    try:
        print('Clock, sales and receipt result:', service.advance_clock_and_receive(DAYS_FORWARD))
    except Exception:
        raise RuntimeError('Clock advancement or receipt may have completed; inspect current state before retrying.') from None
else:
    print('Clock and stock unchanged.')
''')
    pair('## Optional rollback-only cap and transition demonstrations\n\nAfter copying scenario summaries, explicitly enable this separate administrative cell. It tests the 10,000-unit and split-order caps and draft/send/receive retries inside one rolled-back transaction. PostgreSQL identity sequences may advance. Use one notebook per project.', '''RUN_ROLLBACK_DEMOS = False
if RUN_ROLLBACK_DEMOS:
    try:
        with checkpoint_connection.connection() as demo_connection:
            print(json.dumps(run_rollback_demonstrations(demo_connection, confirmed=True), indent=2))
    except Exception:
        raise RuntimeError('Demonstrations could not be confirmed; inspect the project state before retrying.') from None
else:
    print('Rollback demonstrations not run.')
''')
    pair('## Close the manager UI', "if 'demo' in globals():\n    demo.close()\n")
    pair('## Close the session\n\nClose the live checkpoint connection when the graph session is finished. Conversation state remains in PostgreSQL for the same thread ID.', '''close_checkpoint(checkpoint_connection)
print('Checkpoint connection closed.')
''')
    return {'cells':cells,'metadata':{'kernelspec':{'display_name':'Python 3','language':'python','name':'python3'},
            'language_info':{'name':'python'},'colab':{'name':'inventory_agent.ipynb'}},'nbformat':4,'nbformat_minor':5}


if __name__ == '__main__':
    (ROOT/'inventory_agent.ipynb').write_text(json.dumps(build(),ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
