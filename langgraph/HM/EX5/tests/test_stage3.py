"""Notebook structure and test-only Postgres reconnection; no live model calls."""
import ast
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row

from inventory_agent.graph import build_graph, validate_checkpoint_schema
from inventory_agent.service import InventoryService
from inventory_agent.tools import model_tools
from tests.test_service import FakeClient
from tests.test_integration import connect_test_database, test_database

ROOT = Path(__file__).resolve().parents[1]


def test_notebook_structure_and_inline_scripted_graph():
    notebook = json.loads((ROOT/'inventory_agent.ipynb').read_text(encoding='utf-8'))
    assert notebook['nbformat'] == 4
    for index, cell in enumerate(notebook['cells']):
        if cell['cell_type'] == 'code':
            assert index > 0 and notebook['cells'][index-1]['cell_type'] == 'markdown'
            assert cell['execution_count'] is None and cell['outputs'] == []
            text = ''.join(cell['source'])
            if not text.startswith('%'): ast.parse(text)
    source = [''.join(cell['source']) for cell in notebook['cells'] if cell['cell_type'] == 'code']
    validation = next(i for i,s in enumerate(source) if 'def verify_tool_access' in s)
    reset = next(i for i,s in enumerate(source) if 'context = new_scenario' in s)
    assert validation < reset
    assert "globals().get('model_validated', False)" in source[reset]
    env = dict(os.environ)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    result = subprocess.run([sys.executable, '-I', str(ROOT/'tests'/'inline_graph_runner.py'),
                             str(ROOT/'inventory_agent.ipynb')], cwd=ROOT/'.venv', env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert 'Isolated inline scripted graph passed' in result.stdout


class ScriptedModel:
    def bind_tools(self, tools): return self
    def invoke(self, messages): return AIMessage(content='Scripted response; no model call.')


def checkpoint_connection(url):
    conn = connect_test_database(url)
    conn.autocommit = True
    conn.row_factory = dict_row
    conn.execute('set search_path to inventory_checkpoints, public')
    validate_checkpoint_schema(conn)
    return conn


def test_checkpoint_reconnect(test_database):
    thread = 'stage3-test-' + str(uuid.uuid4())
    cfg = {'configurable':{'thread_id':thread}, 'recursion_limit':30}
    first = checkpoint_connection(test_database)
    try:
        graph = build_graph(ScriptedModel(), model_tools(InventoryService(FakeClient())), PostgresSaver(first))
        graph.invoke({'messages':[HumanMessage(content='Persist this test conversation')],
                      'run_id':'test-run','scenario':'disruption','stock_before':{}}, cfg)
    finally:
        first.close()
    second = checkpoint_connection(test_database)
    try:
        graph = build_graph(ScriptedModel(), model_tools(InventoryService(FakeClient())), PostgresSaver(second))
        state = graph.get_state(cfg).values
        assert state['run_id'] == 'test-run'
        assert any('Persist this test conversation' in str(m.content) for m in state['messages'])
        assert any('Scripted response' in str(m.content) for m in state['messages'])
        graph.invoke({'messages':[HumanMessage(content='Follow up after reconnect')]}, cfg)
        resumed = graph.get_state(cfg).values
        assert any('Persist this test conversation' in str(m.content) for m in resumed['messages'])
        assert any('Follow up after reconnect' in str(m.content) for m in resumed['messages'])
    finally:
        for table in ('checkpoint_writes','checkpoint_blobs','checkpoints'):
            second.execute('delete from inventory_checkpoints.' + table + ' where thread_id=%s', (thread,))
        second.close()
