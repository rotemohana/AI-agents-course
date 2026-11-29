"""Run notebook source in an isolated interpreter with no project imports."""
import json
import os
import sys
import types
from pathlib import Path

notebook = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
os.environ['LANGGRAPH_STRICT_MSGPACK'] = 'true'
module = types.ModuleType('inline_notebook_test')
sys.modules[module.__name__] = module
markers = ('Deterministic inventory calculations backed', 'Typed model-facing tools.', 'Explicit single-agent graph')
for marker in markers:
    cell = next(c for c in notebook['cells'] if c['cell_type'] == 'code' and marker in ''.join(c['source']))
    exec(compile(''.join(cell['source']), '<inline notebook cell>', 'exec'), module.__dict__)

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

class Reply:
    def __init__(self, data): self.data = data
    def execute(self): return self

class Client:
    def rpc(self, name, args):
        if name == 'inventory_status':
            return Reply({'run_id':'run-1','scenario':'disruption','simulated_date':'2026-03-01',
                          'deadline':'2026-03-15','budget':20000,'reserved':0,'products':[]})
        if name == 'inventory_orders': return Reply([])
        raise AssertionError('Unexpected RPC: ' + name)

class ScriptedModel:
    def bind_tools(self, tools):
        self.tool_names = {tool.name for tool in tools}
        return self
    def invoke(self, messages):
        if any(isinstance(m, ToolMessage) for m in messages):
            return AIMessage(content='Inventory inspected.')
        return AIMessage(content='', tool_calls=[{'name':'list_inventory','args':{},'id':'call-1','type':'tool_call'}])

service = module.InventoryService(Client())
model = ScriptedModel()
graph = module.build_graph(model, module.model_tools(service), InMemorySaver())
assert len(model.tool_names) == 13
assert {'create_purchase_order', 'send_purchase_order'} <= model.tool_names
assert not {'reset_scenario', 'receive_due', 'inventory_run_audit'} & model.tool_names
context = {'thread_id':'inline-test','run_id':'run-1','scenario':'disruption','stock_before':{}}
module.run_turn(graph, service, 'inline-test', 'Analyze inventory.', context)
snapshot = graph.get_state({'configurable':{'thread_id':'inline-test'}}).values
assert any(isinstance(m, ToolMessage) for m in snapshot['messages'])
assert any(isinstance(m, AIMessage) and m.content == 'Inventory inspected.' for m in snapshot['messages'])
summary = module.thread_summary(graph, service, 'inline-test')
assert summary['tool_trace'][0]['name'] == 'list_inventory'
assert not any(name.startswith('inventory_agent') for name in sys.modules)
print('Isolated inline scripted graph passed')
